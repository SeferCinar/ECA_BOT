import asyncio
import logging
import math
import time
from collections.abc import Callable

from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.redact import redact
from eca_bot.model import Priority, QueueItem, Requester, Stream
from eca_bot.player.announcer import VOICE_LOST, Announcer
from eca_bot.player.audio import FILTERS, Deck, DeckError, open_deck
from eca_bot.player.autoplay import Autoplay
from eca_bot.player.interfaces import Output, Resolver, State
from eca_bot.player.mixer import Mixer
from eca_bot.player.queue import Queue
from eca_bot.player.records import Load, Play, Streak, Swap, is_gone, usable
from eca_bot.player.watch import Watch
from eca_bot.youtube.errors import YouTubeError

logger = logging.getLogger(__name__)

RESTART_SECONDS = 5  # previous() restarts a song that is further in than this
CLOSE_TIMEOUT = 5.0

EARLY_END = 10  # a song that ends more than this before its duration was cut off
STALL_TIMEOUT = 15
RECONNECT_TIMEOUT = 60
MAX_FAILURES = 3  # in a row, then playback stops
PROVEN_SECONDS = 30  # heard this long, a song has shown that playing works
REST_SECONDS = 1  # a reload that gives no more than this had nothing left to play

# Seconds before the moment the next song should start.
ADDRESS_LEAD = 45
DECK_LEAD = 10
DECK_SLACK = 15  # a deck that is ready this much too early is not kept
MIN_CROSSFADE_SONG = 30

_NOTHING_PLAYING = "❌ Şu anda hiçbir şarkı çalmıyor!"
_NOT_CONNECTED = "❌ Ses kanalına bağlı değilim!"


class Player:
    """Plays the queue of one guild. The only owner of its state.

    State changes only in synchronous methods on the event loop. The one thing that takes
    time, getting audio, is done by at most one loader for the current song. Whoever changes
    what should be heard replaces `_loader`, so a load that finds another one there drops its
    result. Near the end of a song `_next` gets the following one ready in the same way; if
    that song's turn comes earlier, `_next` becomes the loader.

    `_play` is set in every state but IDLE; the mixer has a deck exactly while there is
    something to hear. Events are sent after the state changed.
    """

    def __init__(
        self,
        guild_id: int,
        resolver: Resolver,
        bus: EventBus,
        *,
        make_deck: Callable[..., Deck] = open_deck,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.guild_id = guild_id
        self.queue = Queue()
        self.volume = 50
        self.crossfade = 6
        self.filter: str | None = None
        self.normalize = True
        self.autoplay = False
        self._resolver = resolver
        self._announce = Announcer(bus, guild_id)
        self._make_deck = make_deck
        self._watch = Watch(clock)
        self._mixer = Mixer(self._on_end)
        self._mixer.volume = self.volume / 100
        self._state = State.IDLE
        self._play: Play | None = None
        self._loader: Load | None = None
        self._next: Load | None = None
        self._swap: Swap | None = None
        self._output: Output | None = None
        self._output_started = False
        self._failures = Streak()
        self._autoplay = Autoplay(resolver, self._autoplay_searched)
        self._closing: set[asyncio.Task] = set()  # outputs closed in the background
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def state(self) -> State:
        if self._state is not State.IDLE and not self._output.connected:
            return State.RECONNECTING
        return self._state

    @property
    def current(self) -> QueueItem | None:
        return self._play.item if self._play else None

    @property
    def position(self) -> float:
        """Seconds into the current song."""
        deck = self._mixer.current
        if deck is not None:
            return deck.position
        return self._play.position if self._play else 0.0

    @property
    def target_position(self) -> float:
        """Where the song will be once a pending seek is done."""
        return self._swap.start if self._swap else self.position

    # --- Output ---

    @property
    def output(self) -> Output | None:
        """What it plays to. None once it let go of that."""
        return self._output

    async def attach(self, output: Output) -> None:
        """Play to `output` from now on, and start if songs of users are waiting.

        Autoplay songs alone wait for resume(): with add() they would only be in the way.
        """
        self._loop = asyncio.get_running_loop()
        old, self._output = self._output, output
        replaced = old is not None and old is not output
        if replaced:
            self._watch.reset()
            if self._output_started:
                self._stop_output(old)
        try:
            self._start_output()
        except UserError:
            pass  # voice_lost was sent and the queue is kept
        else:
            if self._state is State.IDLE and self.queue.has_user_songs:
                self._failures.reset()
                self._start_next()
            else:
                self._announce.changed()
        if replaced:
            await self._close(old)

    async def detach(self) -> None:
        """Let go of the output. The current song goes back to the queue, see put_back()."""
        output = self._drop_output()
        if output is not None:
            await self._close(output)

    def _lose_output(self, details: str) -> None:
        """detach() for a connection that is gone; `details` says why, for the logs."""
        output = self._drop_output()
        if output is None:
            return
        self._announce.voice_lost(details)
        task = asyncio.get_running_loop().create_task(self._close(output))
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    def _drop_output(self) -> Output | None:
        """The state change of detach(). The caller has to close the output."""
        output = self._output
        if output is None:
            return None
        if self._output_started:
            self._stop_output(output)
        self._output = None  # before any event: a subscriber may add songs
        self._watch.reset()
        self._autoplay.cancel()
        if self._play is not None:
            self.queue.put_back([self._play.item])
        self._switch(None, "stopped")
        return output

    def _start_output(self) -> None:
        """Let the output read the mixer, once there is something to hear and a connection.

        Raises UserError like _operate().
        """
        output = self._output
        if self._output_started or self._mixer.current is None or not output.connected:
            return
        self._operate(lambda: output.start(self._mixer))
        self._output_started = True
        if self._state is State.PAUSED:
            self._operate(output.pause)

    def _operate(self, action: Callable[[], None]) -> None:
        """Start, pause or resume the output. If that fails the connection is unusable: the
        player lets go of it and a UserError says so."""
        try:
            action()
        except Exception as error:
            logger.exception("the voice output failed")
            self._lose_output(str(error) or type(error).__name__)
            raise UserError(VOICE_LOST) from error

    def _stop_output(self, output: Output) -> None:
        self._output_started = False
        try:
            output.stop()
        except Exception:
            logger.exception("stopping the output failed")

    @staticmethod
    async def _close(output: Output) -> None:
        try:
            async with asyncio.timeout(CLOSE_TIMEOUT):
                await output.close()
        except TimeoutError:
            logger.warning("the output did not close within %g s", CLOSE_TIMEOUT)
        except Exception:
            logger.exception("closing the output failed")

    # --- Commands ---

    def add(self, items: list[QueueItem]) -> None:
        """Queue songs and start if nothing plays. Songs of users replace waiting autoplay
        songs, and autoplay goes on from the last of them."""
        users = [item for item in items if not item.autoplay]
        if users:
            self._drop_autoplay_items()
            for item in users:
                self._autoplay.follow(item)
        self.queue.add(items)
        self._discard_stale_next()
        self._announce.added(items)
        if self._state is State.IDLE and self._output is not None and self.queue.items:
            self._failures.reset()
            self._start_next()
        else:
            self._announce.changed()

    def remove(self, item_id: str) -> QueueItem | None:
        item = self.queue.remove(item_id)
        if item is not None:
            self._queue_changed()
        return item

    def clear(self) -> int:
        """Empty the queue. The current song plays on."""
        self._failures.songs.clear()
        count = self.queue.clear()
        if count:
            self._queue_changed()
        return count

    def shuffle(self) -> None:
        self.queue.shuffle()
        self._queue_changed()

    def reorder(self, ids: list[str]) -> None:
        self.queue.reorder(ids)
        self._queue_changed()

    def _queue_changed(self) -> None:
        self._discard_stale_next()
        self._announce.changed()

    def learn(self, item: QueueItem, stream: Stream) -> None:
        """Keep an address and details that were found elsewhere, if `item` still matters."""
        if item is self.current or item in self.queue.items:
            self._store_stream(item, stream)

    def skip(self, by: Requester) -> QueueItem:
        """Go to the next song. Returns the skipped one."""
        if self._play is None:
            raise UserError(_NOTHING_PLAYING)
        skipped = self._play.item
        self._advance("skipped", by=by)
        return skipped

    def previous(self) -> QueueItem:
        """Restart the song, or go back if it has only just begun. Returns what plays then."""
        if self._output is None:
            raise UserError(_NOT_CONNECTED)
        # A restart that is still loading counts, so pressing twice always goes back.
        if self._play is not None and self.target_position > RESTART_SECONDS:
            self._reload(0.0)
            return self._play.item
        item = self.queue.back(self.current)
        if item is None:
            raise UserError("❌ Önceki şarkı yok!")
        if self._play is None:
            self._failures.reset()
        self._switch(item, "back")
        return item

    def stop(self) -> None:
        """End the song and clear the queue."""
        if self._play is None and not self.queue.items and not self._autoplay.searching:
            raise UserError(_NOTHING_PLAYING)
        self._autoplay.cancel()
        self.queue.clear()  # first, or advance() would hand out the next song
        if self._play is not None:
            self._advance("stopped")
        else:
            self._announce.changed()

    def pause(self) -> None:
        self._require_audio()
        if self._state is State.PAUSED:
            raise UserError("❌ Müzik zaten duraklatılmış!")
        if self._output_started:  # else it is paused when it starts
            self._operate(self._output.pause)
        self._state = State.PAUSED
        self._announce.changed()

    def resume(self) -> None:
        """Continue after a pause, or start the queue."""
        if self._state is State.PAUSED:
            self._unpause()
            self._announce.changed()
        elif self._state is not State.IDLE:
            raise UserError("❌ Müzik duraklatılmamış!")
        elif not self.queue.items:
            raise UserError("📭 Kuyruk boş!")
        elif self._output is None:
            raise UserError(_NOT_CONNECTED)
        else:
            self._failures.reset()
            self._start_next()

    def _unpause(self) -> None:
        if self._output_started:
            self._operate(self._output.resume)
        self._state = State.PLAYING

    async def seek(self, seconds: float) -> None:
        """Jump within the song. Returns when the new position is heard."""
        self._require_audio()
        duration = self._play.item.track.duration
        if duration is None:
            raise UserError("❌ Bu şarkının süresi bilinmiyor, ileri veya geri sarılamaz!")
        if not seconds < duration:
            raise UserError(f"❌ Şarkı {_format_time(duration)} uzunluğunda!")
        self._start_swap(max(0.0, seconds))
        if not await self._swapped():
            raise UserError("❌ Atlanamadı, şarkı kaldığı yerden devam ediyor.")

    async def set_filter(self, name: str | None) -> None:
        """Use a filter from FILTERS, or None. Returns when the playing song has it."""
        if name is not None and name not in FILTERS:
            raise ValueError(f"unknown filter: {name!r}")
        if name != self.filter:
            self.filter = name
            if self._play is not None:
                known = self._play.item.track.duration is not None
                self._reload(self.target_position if known else 0.0)
            self._announce.changed()
        if self._swap is None or self._play.filter == name:
            return
        if not await self._swapped():
            raise UserError("❌ Filtre uygulanamadı, şarkı eskisi gibi devam ediyor.")

    def set_volume(self, v: int) -> None:
        if not 0 <= v <= 100:
            raise ValueError(f"volume out of range: {v!r}")
        self.volume = v
        self._mixer.volume = v / 100
        self._announce.changed()

    def set_loop(self, m: str) -> None:
        self.queue.loop = m
        self._announce.changed()

    def set_crossfade(self, s: int) -> None:
        if not 0 <= s <= 12:
            raise ValueError(f"crossfade out of range: {s!r}")
        self.crossfade = s
        self._announce.changed()

    def set_autoplay(self, on: bool) -> None:
        self.autoplay = on
        if not on:
            self._autoplay.reset()
            self._drop_autoplay_items()
            self._discard_stale_next()
        self._announce.changed()

    def tick(self) -> None:
        """Called every 0.5 s. The place for every rule that depends on time."""
        if self._output is None or not self._check_connection():
            return
        try:
            self._start_output()  # a song that got ready during an outage
        except UserError:
            return  # voice_lost was sent
        self._discard_stale_next()
        if self._state is not State.PLAYING:
            self._watch.silent()
        elif self._check_progress() and self._swap is None:
            self._prepare_transition()

    def _require_audio(self) -> None:
        if self._play is None:
            raise UserError(_NOTHING_PLAYING)
        if self._mixer.current is None:
            raise UserError("⏳ Şarkı hazırlanıyor, birazdan tekrar dene.")

    # --- Watching the sound ---

    def _check_connection(self) -> bool:
        """Can sound flow? Lets go of an output that is gone for good."""
        if not self._output.alive:
            self._lose_output("the voice connection has ended")
            return False
        if self._output.connected:
            if self._watch.outage_over():
                self._announce.changed()
            return self._output is not None  # a subscriber may have detached
        seconds = self._watch.outage()
        if seconds is None:
            self._announce.reconnecting()
            self._announce.changed()
        elif seconds > RECONNECT_TIMEOUT:
            self._lose_output(f"no connection for {RECONNECT_TIMEOUT} s")
        return False

    def _check_progress(self) -> bool:
        """Is the song moving? Acts if it has not for STALL_TIMEOUT."""
        seconds, was_read = self._watch.stall(self._mixer)
        if seconds < STALL_TIMEOUT:
            return True
        self._watch.silent()
        if was_read:
            self._cut_off(DeckError(f"no audio for {STALL_TIMEOUT} s"), at=None)
        else:
            self._lose_output(f"the audio was not read for {STALL_TIMEOUT} s")
        return False

    # --- From song to song ---

    def _start_next(self) -> None:
        self._switch(self.queue.advance(None, "ended"))

    def _advance(self, reason: str, **options) -> None:
        item = self.queue.advance(self.current, reason)
        if item is None and reason != "stopped":
            item = self._pick_autoplay(repeat=True)
        self._switch(item, reason, **options)
        if reason != "stopped" and self.autoplay and self._autoplay.gave_up:
            if self._state is State.IDLE and self._output is not None:
                self._announce.autoplay_failed(None)

    def _fail(self, error: Exception) -> None:
        """Give up on the current song, and on playing after too many in a row."""
        if self._play.heard >= PROVEN_SECONDS:
            self._failures.reset()
        self._failures.add(self._play.item, error)
        if self._failures.count < MAX_FAILURES:
            self._advance("failed", error=error)
            return
        self._autoplay.cancel()
        self.queue.put_back(self._failures.songs)
        self._switch(None, "failed", error=error)
        self._announce.halted(MAX_FAILURES)

    def _switch(
        self,
        item: QueueItem | None,
        reason: str = "",
        *,
        by: Requester | None = None,
        error: Exception | None = None,
        fade: float = 0.0,
    ) -> None:
        """End the current play, if any, for `reason` and prepare `item`; None goes idle.

        If `item` is ready it plays at once, fading over `fade` seconds. After a pause the
        output must be resumed, and one that waited for a song be started. If that fails,
        `item` waits in the queue and a UserError is raised.
        """
        ended, old = self._play, self._mixer.current
        resume = item is not None and self._state is State.PAUSED
        load = self._claim_next(item)
        ready = load is not None and load.deck is not None
        self._cancel_loader()
        self._settle_swap(True)
        if ready:
            self._mixer.load(load.deck, fade)
        else:
            self._mixer.clear()
        if old is not None:
            ended.heard += old.heard
        if ended is not None and error is None:
            if reason == "ended" or ended.heard >= PROVEN_SECONDS:
                self._failures.reset()

        play = self._play = Play(item) if item is not None else None
        if item is None:
            self._state = State.IDLE
            if self._output_started:
                self._stop_output(self._output)
        else:
            if item in self._failures.songs:  # somebody went back to it
                self._failures.songs.remove(item)
            self._autoplay.note_current(item)
            if ready:
                play.filter, play.started = load.filter, True
                self._state = State.PLAYING
            else:
                self._state = State.PREPARING
                if load is not None:
                    self._loader = load
                else:
                    self._start_loader(0.0)

        if ended is not None:
            if error is not None:
                self._announce.failed(ended, error)
            self._announce.ended(ended, reason, by)
        if play is not None and play is self._play:  # else a subscriber went on already
            if ready:
                self._announce.started(item)
            else:
                self._announce.preparing(item)
        self._announce.changed()
        if resume and self._output_started:  # else a subscriber stopped it
            self._operate(self._output.resume)
        else:
            self._start_output()  # attached while there was nothing to hear

    def _on_end(self, deck: Deck) -> None:
        """Called by the mixer on the audio thread."""
        try:
            self._loop.call_soon_threadsafe(self._deck_ended, deck)
        except RuntimeError:
            pass  # the event loop is closed, the bot is shutting down

    def _deck_ended(self, deck: Deck) -> None:
        if deck is not self._mixer.current:
            return  # it was replaced in the meantime
        duration, clean = self._play.item.track.duration, deck.ended_cleanly
        text = f"the audio ended at {deck.position:.0f} of {duration or 'unknown'} s"
        if tail := deck.error_tail:
            text += f": {tail}"
        try:
            early = duration is not None and duration - deck.position > EARLY_END
            if early and not (clean and self._was_whole(deck.position)):
                self._cut_off(DeckError(text), at=deck.position)
                return
            if duration is None and not clean:
                logger.warning("a song may not have been over: %s", text)
            self._advance("ended")
        except UserError:
            pass  # voice_lost was sent

    # --- The next song in advance ---

    def _prepare_transition(self) -> None:
        """Near the end of a song: get the next one ready, then fade over to it."""
        current, remaining = self._play.item, self._remaining
        if remaining > self.crossfade + ADDRESS_LEAD:
            return
        item = self.queue.upcoming(current)
        if item is None:
            item = self._pick_autoplay()
            if item is not None:  # the next tick prepares it
                self.queue.add([item])
                self._announce.changed()
            return

        load = self._next
        if load is None:
            load = self._next = Load(item, wants_deck=False)
            if not usable(item.stream):
                self._begin(load)
        if load.failed:
            return
        if remaining <= self.crossfade + DECK_LEAD and not load.wants_deck:
            load.wants_deck = True
            if not load.running:
                self._begin(load)
        if load.deck is not None and 0 < remaining <= self.crossfade:
            lengths = (current.track.duration, item.track.duration)
            if all(length is None or length >= MIN_CROSSFADE_SONG for length in lengths):
                self._advance("ended", fade=remaining)

    @property
    def _remaining(self) -> float:
        """Seconds until the current song is over, at the speed of its filter."""
        duration = self._play.item.track.duration
        if duration is None:
            return math.inf
        return (duration - self.position) / self._play.speed

    def _discard_stale_next(self) -> None:
        load = self._next
        if load is None:
            return
        latest = self.crossfade + DECK_LEAD + DECK_SLACK
        too_early = load.wants_deck and not load.failed and self._remaining > latest
        changed = load.item is not self.queue.upcoming(self._play.item)
        if changed or too_early or not self._fits(load):
            self._next = None
            self._discard(load)

    def _claim_next(self, item: QueueItem | None) -> Load | None:
        """The work already done or going on for `item`. Any other is dropped."""
        load, self._next = self._next, None
        if load is None:
            return None
        if load.item is item and self._fits(load) and (load.deck is not None or load.running):
            return load
        self._discard(load)
        return None

    def _fits(self, load: Load) -> bool:
        """Would its deck sound as the settings say?"""
        return not load.opened or (load.filter, load.normalize) == (self.filter, self.normalize)

    # --- Autoplay ---

    def _pick_autoplay(self, *, repeat: bool = False) -> QueueItem | None:
        """A song to go on with. If none is at hand, a search starts, see Autoplay.search()."""
        if not self.autoplay or self._output is None:
            return None
        item = self._take_autoplay()
        if item is None:
            self._autoplay.search(repeat=repeat)
        return item

    def _take_autoplay(self) -> QueueItem | None:
        return self._autoplay.take({item.track.key for item in self.queue.items})

    def _drop_autoplay_items(self) -> None:
        self.queue.items = [item for item in self.queue.items if not item.autoplay]

    def _autoplay_searched(self, error: Exception | None) -> None:
        if error is not None and not isinstance(error, YouTubeError):
            logger.error("the autoplay search failed unexpectedly", exc_info=error)
        if self.queue.upcoming(self.current) is not None:
            return  # there is a song now, for example because of another loop mode
        item = self._take_autoplay()
        if item is None:
            self._autoplay.note_failure(error)
            if self._state is State.IDLE:
                self._announce.autoplay_failed(error)
            else:  # it is announced if the music really stops
                logger.warning("autoplay found no song yet: %s", redact(str(error or "none fits")))
            return
        self.queue.add([item])
        if self._state is State.IDLE:
            self._start_next()
        else:
            self._announce.changed()

    # --- Loading audio ---

    def _start_loader(self, start: float) -> None:
        """Load the current song from `start`, instead of any load going on for it."""
        self._cancel_loader()
        self._loader = Load(self._play.item, start)
        self._begin(self._loader)

    def _begin(self, load: Load) -> None:
        load.task = asyncio.get_running_loop().create_task(self._load(load))

    def _cancel_loader(self) -> None:
        load, self._loader = self._loader, None
        if load is not None:
            self._discard(load)

    @staticmethod
    def _discard(load: Load) -> None:
        """For a load that is neither `_loader` nor `_next` any more."""
        if load.running and load.task is not asyncio.current_task():  # it can end up here itself
            load.task.cancel()
        if load.deck is not None:
            load.deck.close()

    def _wanted(self, load: Load) -> bool:
        return load is self._loader or load is self._next

    async def _load(self, load: Load) -> None:
        """Get the address of `load.item` and open a deck that has audio.

        A load in advance can become the loader whenever this waits.
        """
        item, deck = load.item, None
        try:
            stream = item.stream
            if not usable(stream):
                priority = Priority.NOW if load is self._loader else Priority.PREFETCH
                stream = await self._resolver.resolve(item.track, priority, item.id)
            if not self._wanted(load):
                return
            self._store_stream(item, stream)
            if not self._wanted(load):  # a subscriber stopped or skipped the song
                return
            if load is self._next and not load.wants_deck:
                return
            load.opened, load.filter, load.normalize = True, self.filter, self.normalize
            deck = self._make_deck(
                stream, start=load.start, filter=load.filter, normalize=load.normalize
            )
            await deck.prime()
            if load is self._loader:
                self._take_over(load, deck)
                deck = None  # the mixer's now
            elif load is self._next:
                load.deck, deck = deck, None
        except Exception as error:
            if self._wanted(load) and not isinstance(error, (YouTubeError, DeckError)):
                logger.error("loading a song failed unexpectedly", exc_info=error)
            if load is self._loader:
                self._loader = None
                try:
                    self._load_failed(load, error)
                except UserError:
                    pass  # voice_lost was sent
            elif load is self._next:
                load.failed = True
                item.stream = None  # the song's turn starts with a fresh one
                logger.warning("could not prepare the next song: %s", redact(str(error)))
        finally:
            if deck is not None:
                deck.close()

    def _store_stream(self, item: QueueItem, stream: Stream) -> None:
        if stream is item.stream:
            return
        item.stream = stream
        if item.track != stream.track:
            item.track = stream.track
            self._announce.changed()

    def _take_over(self, load: Load, deck: Deck) -> None:
        """`deck` has audio: let it be heard."""
        play, old = self._play, self._mixer.current
        self._mixer.load(deck)
        if old is not None:
            play.heard += old.heard
        play.filter = load.filter
        self._loader = None
        self._start_output()  # if it raises, `play` is over and nobody is told again
        swapped = self._swap is not None
        self._settle_swap(True)
        if self._state is State.PREPARING:
            self._state = State.PLAYING
            if not play.started:
                play.started = True
                self._announce.started(play.item)
            elif not swapped:
                self._announce.resumed(play.item, load.start)
        self._announce.changed()

    # --- When audio fails ---

    def _load_failed(self, load: Load, error: Exception) -> None:
        play = self._play
        if self._swap is not None:
            logger.warning("could not reload the playing song: %s", redact(str(error)))
            self.filter = play.filter
            play.item.stream = None
            self._settle_swap(False)
            if self._mixer.current is None:  # it was cut off in the meantime
                self._recover(error)
            else:
                self._announce.changed()
            return
        if isinstance(error, DeckError) and error.empty and self._was_whole(load.start):
            self._advance("ended")
            return
        if play.started or play.retried or is_gone(error):
            self._fail(error)
            return
        play.retried = True
        play.item.stream = None
        self._start_loader(play.position)
        self._announce.retry(play.item, error)

    def _was_whole(self, position: float) -> bool:
        """The audio is over at `position` too. Is that because the known duration is wrong?

        It is if a reload from the end just before found nothing more.
        """
        play = self._play
        if play.cut_at is None or play.heard < PROVEN_SECONDS:
            return False
        if not 0 <= position - play.cut_at <= REST_SECONDS:
            return False
        logger.info("the song is over at %.0f s, before its known duration", position)
        return True

    def _cut_off(self, error: DeckError, *, at: float | None) -> None:
        """The song broke off in the middle, or no audio comes any more (`at` is None)."""
        logger.warning("a song was cut off: %s", error)
        if self._state is State.PAUSED:  # its last frame was read just before the pause
            self._unpause()
        play, deck = self._play, self._mixer.current
        self._mixer.clear()
        play.heard += deck.heard
        play.position = deck.position
        play.cut_at = at
        self._state = State.PREPARING
        if self._swap is None:
            self._recover(error)
        else:
            self._announce.changed()  # the deck that is loading already will do

    def _recover(self, error: Exception) -> None:
        """Load a song that was cut off again, from where it was, unless that was just done."""
        play = self._play
        if play.resumed_at is not None and play.heard - play.resumed_at < PROVEN_SECONDS:
            self._fail(error)
            return
        play.resumed_at = play.heard
        play.item.stream = None
        self._start_loader(play.position if play.item.track.duration is not None else 0.0)
        self._announce.changed()

    # --- Another deck for the same song ---

    def _reload(self, start: float) -> None:
        """Play the current song from `start` on, with the filter as it is set now."""
        if self._mixer.current is None and self._swap is None:
            self._play.position = start
            self._start_loader(start)
        else:
            self._start_swap(start)

    def _start_swap(self, start: float) -> None:
        """Load the playing song again at `start`; until that is ready the old deck plays."""
        if self._swap is None:
            self._swap = Swap(start)
        else:
            self._swap.start = start  # who waits for the earlier one now waits for this one
        self._start_loader(start)

    async def _swapped(self) -> bool:
        """Wait for the pending swap. The shield keeps it alive if this caller is cancelled."""
        return await asyncio.shield(self._swap.done)

    def _settle_swap(self, ok: bool) -> None:
        if self._swap is not None:
            self._swap.done.set_result(ok)
            self._swap = None


def _format_time(seconds: float) -> str:
    """90 -> "1:30", 3723 -> "1:02:03"."""
    hours, rest = divmod(int(seconds), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"
