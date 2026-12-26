import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.redact import redact
from eca_bot.model import Priority, QueueItem, Requester, Stream, Track
from eca_bot.player.audio import FILTERS, Deck, DeckError, open_deck
from eca_bot.player.mixer import Mixer
from eca_bot.player.queue import Queue
from eca_bot.youtube.errors import TEXTS, YouTubeError

logger = logging.getLogger(__name__)

RESTART_SECONDS = 5  # previous() restarts a song that is further in than this
STREAM_MARGIN = 600  # seconds a stored address must still be valid to be used
CLOSE_TIMEOUT = 5.0

_NOTHING_PLAYING = "❌ Şu anda hiçbir şarkı çalmıyor!"
_NOT_CONNECTED = "❌ Ses kanalına bağlı değilim!"
_VOICE_LOST = "🔌 Ses bağlantısı koptu, çalma durdu. Kuyruk duruyor."
_NO_AUDIO = "🔇 Şarkının sesi alınamadı."
_UNEXPECTED = "❌ Şarkı beklenmeyen bir hata yüzünden çalınamadı."
_END_TEXTS = {
    "ended": "✅ Şarkı bitti: {}",
    "skipped": "⏭️ Şarkı geçildi: {}",
    "failed": "⚠️ Şarkı çalınamadı: {}",
    "stopped": "⏹️ Şarkı durduruldu: {}",
    "back": "⏮️ Önceki şarkıya dönüldü, bırakılan: {}",
}


class State(StrEnum):
    IDLE = "idle"
    PREPARING = "preparing"
    PLAYING = "playing"
    PAUSED = "paused"
    RECONNECTING = "reconnecting"


class Output(Protocol):
    """Where the sound goes: a voice connection.

    If start(), pause() or resume() raises, the player takes the connection for lost.
    """

    connected: bool  # sound can flow right now
    alive: bool  # False: the bot was removed from the channel

    def start(self, mixer: Mixer) -> None: ...
    def stop(self) -> None: ...
    def pause(self) -> None: ...
    def resume(self) -> None: ...
    async def close(self) -> None: ...


class Resolver(Protocol):
    async def resolve(self, track: Track, priority: Priority, op: str | None) -> Stream: ...
    async def related(self, video_id: str, limit: int) -> list[Track]: ...


@dataclass(eq=False, slots=True)
class _Play:
    """One time an item is current. A repeated song is a new play of the same item."""

    item: QueueItem
    filter: str | None = None  # of the deck being heard
    heard: float = 0.0  # seconds from decks that were already replaced


@dataclass(eq=False, slots=True)
class _Swap:
    """A new deck for the playing song is loading, because of a seek or another filter."""

    start: float
    # True: the new deck took over or is no longer needed. False: it failed.
    done: asyncio.Future[bool] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )


class Player:
    """Plays the queue of one guild. The only owner of its state.

    State changes only in synchronous methods on the event loop. The one thing that takes
    time, getting audio, is done by at most one loader task. Whoever changes what should be
    heard replaces `_loader`, so a loader that finds another task there drops its result.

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
        self._bus = bus
        self._make_deck = make_deck
        self._clock = clock  # for the time-based rules in tick()
        self._mixer = Mixer(self._on_end)
        self._mixer.volume = self.volume / 100
        self._state = State.IDLE
        self._play: _Play | None = None
        self._loader: asyncio.Task | None = None
        self._swap: _Swap | None = None
        self._output: Output | None = None
        self._output_started = False
        self._closing: set[asyncio.Task] = set()  # outputs closed in the background
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def state(self) -> State:
        return self._state

    @property
    def current(self) -> QueueItem | None:
        return self._play.item if self._play else None

    @property
    def position(self) -> float:
        """Seconds into the current song."""
        deck = self._mixer.current
        return deck.position if deck else 0.0

    # --- Output ---

    async def attach(self, output: Output) -> None:
        """Play to `output` from now on, and start if songs are waiting."""
        self._loop = asyncio.get_running_loop()
        old, self._output = self._output, output
        replaced = old is not None and old is not output
        try:
            if replaced and self._output_started:
                self._stop_output(old)
                self._start_output()
                if self._state is State.PAUSED:
                    self._operate(output.pause)
        except UserError:
            pass  # voice_lost was sent and the queue is kept
        else:
            if self._state is State.IDLE and self.queue.items:
                self._start_next()
            else:
                self._changed()
        if replaced:
            await self._close(old)

    async def detach(self) -> None:
        """Let go of the output. The current song goes back to the front of the queue."""
        output = self._drop_output()
        if output is not None:
            await self._close(output)

    def _lose_output(self, details: str) -> None:
        """detach() for a connection that is gone; `details` says why, for the logs."""
        output = self._drop_output()
        if output is None:
            return
        self._bus.emit(
            "voice_lost",
            _VOICE_LOST,
            level="warning",
            guild_id=self.guild_id,
            error=redact(details),
        )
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
        if self._play is not None:
            self.queue.add_front(self._play.item)
        self._switch(None, "stopped")
        return output

    def _start_output(self) -> None:
        """Let the output read the mixer. Raises UserError like _operate()."""
        self._output_started = False
        self._operate(lambda: self._output.start(self._mixer))
        self._output_started = True

    def _operate(self, action: Callable[[], None]) -> None:
        """Start, pause or resume the output. If that fails the connection is unusable: the
        player lets go of it and a UserError says so."""
        try:
            action()
        except Exception as error:
            logger.exception("the voice output failed")
            self._lose_output(str(error) or type(error).__name__)
            raise UserError(_VOICE_LOST) from error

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
        self.queue.add(items)
        if self._state is State.IDLE and self._output is not None and self.queue.items:
            self._start_next()
        else:
            self._changed()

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
        if self._play is not None and self._target_position > RESTART_SECONDS:
            self._start_swap(0.0)
            return self._play.item
        item = self.queue.back(self.current)
        if item is None:
            raise UserError("❌ Önceki şarkı yok!")
        self._switch(item, "back")
        return item

    def stop(self) -> None:
        """End the song and clear the queue."""
        if self._play is None and not self.queue.items:
            raise UserError(_NOTHING_PLAYING)
        self.queue.clear()  # first, or advance() would hand out the next song
        if self._play is not None:
            self._advance("stopped")
        else:
            self._changed()

    def pause(self) -> None:
        self._require_audio()
        if self._state is State.PAUSED:
            raise UserError("❌ Müzik zaten duraklatılmış!")
        self._operate(self._output.pause)
        self._state = State.PAUSED
        self._changed()

    def resume(self) -> None:
        """Continue after a pause, or start the queue."""
        if self._state is State.PAUSED:
            self._operate(self._output.resume)
            self._state = State.PLAYING
            self._changed()
        elif self._state is not State.IDLE:
            raise UserError("❌ Müzik duraklatılmamış!")
        elif not self.queue.items:
            raise UserError("📭 Kuyruk boş!")
        elif self._output is None:
            raise UserError(_NOT_CONNECTED)
        else:
            self._start_next()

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
            if self._state is State.PREPARING:
                self._start_loader(0.0)
            elif self._play is not None:
                known = self._play.item.track.duration is not None
                self._start_swap(self._target_position if known else 0.0)
            self._changed()
        if self._swap is None or self._play.filter == name:
            return
        if not await self._swapped():
            raise UserError("❌ Filtre uygulanamadı, şarkı eskisi gibi devam ediyor.")

    def set_volume(self, v: int) -> None:
        if not 0 <= v <= 100:
            raise ValueError(f"volume out of range: {v!r}")
        self.volume = v
        self._mixer.volume = v / 100
        self._changed()

    def set_loop(self, m: str) -> None:
        self.queue.loop = m
        self._changed()

    def set_crossfade(self, s: int) -> None:
        if not 0 <= s <= 12:
            raise ValueError(f"crossfade out of range: {s!r}")
        self.crossfade = s
        self._changed()

    def set_autoplay(self, on: bool) -> None:
        self.autoplay = on
        self._changed()

    def tick(self) -> None:
        """Called every 0.5 s. The place for every rule that depends on time."""

    def _require_audio(self) -> None:
        if self._play is None:
            raise UserError(_NOTHING_PLAYING)
        if self._state is State.PREPARING:
            raise UserError("⏳ Şarkı hazırlanıyor, birazdan tekrar dene.")

    # --- From song to song ---

    def _start_next(self) -> None:
        self._switch(self.queue.advance(None, "ended"))

    def _advance(
        self, reason: str, *, by: Requester | None = None, error: Exception | None = None
    ) -> None:
        self._switch(self.queue.advance(self.current, reason), reason, by=by, error=error)

    def _switch(
        self,
        item: QueueItem | None,
        reason: str = "",
        *,
        by: Requester | None = None,
        error: Exception | None = None,
    ) -> None:
        """End the current play, if any, for `reason` and prepare `item`; None goes idle.

        After a pause the output must be resumed. If that fails, `item` waits in the queue
        and a UserError is raised.
        """
        ended, deck = self._play, self._mixer.current
        resume = item is not None and self._state is State.PAUSED
        self._cancel_loader()
        self._settle_swap(True)
        self._mixer.clear()
        if deck is not None:
            ended.heard += deck.heard

        if item is None:
            self._play = None
            self._state = State.IDLE
            if self._output_started:
                self._stop_output(self._output)
        else:
            self._play = _Play(item)
            self._state = State.PREPARING
            self._start_loader(0.0)

        if ended is not None:
            if error is not None:
                self._announce_failure(ended.item, error)
            self._announce_end(ended, reason, by)
        if item is not None:
            text = f"⏳ Şarkı hazırlanıyor: {item.track.title}"
            self._emit("track_preparing", text, item, track=item.track)
        self._changed()
        if resume and self._output_started:  # else a subscriber stopped it
            self._operate(self._output.resume)

    def _on_end(self, deck: Deck) -> None:
        """Called by the mixer on the audio thread."""
        try:
            self._loop.call_soon_threadsafe(self._deck_ended, deck)
        except RuntimeError:
            pass  # the event loop is closed, the bot is shutting down

    def _deck_ended(self, deck: Deck) -> None:
        if deck is not self._mixer.current:
            return  # it was replaced in the meantime
        try:
            self._advance("ended")
        except UserError:
            pass  # voice_lost was sent

    # --- Loading audio ---

    def _start_loader(self, start: float) -> None:
        self._cancel_loader()
        self._loader = asyncio.get_running_loop().create_task(self._load(self._play, start))

    def _cancel_loader(self) -> None:
        if self._loader is not None:
            if self._loader is not asyncio.current_task():  # it can end up here itself
                self._loader.cancel()
            self._loader = None

    async def _load(self, play: _Play, start: float) -> None:
        """Open a deck for `play` and hand it to the mixer once it has audio."""
        this = asyncio.current_task()
        filter = self.filter
        deck = None
        try:
            stream = await self._get_stream(play.item)
            if self._loader is not this:
                return
            self._store_stream(play.item, stream)
            if self._loader is not this:  # a subscriber stopped or skipped the song
                return
            deck = self._make_deck(stream, start=start, filter=filter, normalize=self.normalize)
            await deck.prime()
            if self._loader is this:
                self._take_over(play, deck, filter)
                deck = None  # the mixer's now
        except Exception as error:
            if self._loader is this:
                self._loader = None
                self._load_failed(play, error)
        finally:
            if deck is not None:
                deck.close()

    async def _get_stream(self, item: QueueItem) -> Stream:
        stream = item.stream
        if stream is not None and (
            stream.expires_at is None or stream.expires_at - time.time() > STREAM_MARGIN
        ):
            return stream
        return await self._resolver.resolve(item.track, Priority.NOW, item.id)

    def _store_stream(self, item: QueueItem, stream: Stream) -> None:
        if stream is item.stream:
            return
        item.stream = stream
        if item.track != stream.track:
            item.track = stream.track
            self._changed()

    def _take_over(self, play: _Play, deck: Deck, filter: str | None) -> None:
        """`deck` has audio: let it be heard."""
        if not self._output_started:
            self._start_output()  # if it raises, `play` is over and nobody is told again
        old = self._mixer.current
        self._mixer.load(deck)
        if old is not None:
            play.heard += old.heard
        play.filter = filter
        self._loader = None
        self._settle_swap(True)
        if self._state is State.PREPARING:
            self._state = State.PLAYING
            track = play.item.track
            self._emit("track_started", f"🎵 Şimdi çalıyor: {track.title}", play.item, track=track)
        self._changed()

    def _load_failed(self, play: _Play, error: Exception) -> None:
        if not isinstance(error, (YouTubeError, DeckError)):
            logger.error("loading a song failed unexpectedly", exc_info=error)
        if self._swap is None:
            self._advance("failed", error=error)
            return
        logger.warning("could not reload the playing song: %s", redact(str(error)))
        self.filter = play.filter
        self._settle_swap(False)
        self._changed()

    # --- Another deck for the same song ---

    @property
    def _target_position(self) -> float:
        """Where the song will be once a pending seek is done."""
        return self._swap.start if self._swap else self.position

    def _start_swap(self, start: float) -> None:
        """Load the playing song again at `start`; until that is ready the old deck plays."""
        if self._swap is None:
            self._swap = _Swap(start)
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

    # --- Events ---

    def _emit(
        self, kind: str, message: str, item: QueueItem, *, level: str = "info", **data
    ) -> None:
        self._bus.emit(kind, message, level=level, guild_id=self.guild_id, op=item.id, **data)

    def _changed(self) -> None:
        self._bus.emit(
            "player_changed", "🔄 Çalar güncellendi.", level="debug", guild_id=self.guild_id
        )

    def _announce_failure(self, item: QueueItem, error: Exception) -> None:
        if isinstance(error, YouTubeError):
            reason = TEXTS.get(error.kind, TEXTS["other"])
        else:
            reason = _NO_AUDIO if isinstance(error, DeckError) else _UNEXPECTED
        details = redact(str(error))
        self._emit("track_failed", reason, item, level="warning", track=item.track, error=details)

    def _announce_end(self, play: _Play, reason: str, by: Requester | None) -> None:
        item = play.item
        self._emit(
            "play_ended",
            _END_TEXTS[reason].format(item.track.title),
            item,
            track=item.track,
            requester_id=item.requester.id,
            requester_name=item.requester.name,
            autoplay=item.autoplay,
            by_id=by.id if by else None,
            by_name=by.name if by else None,
            listened=round(play.heard, 2),
            reason=reason,
        )


def _format_time(seconds: float) -> str:
    """90 -> "1:30", 3723 -> "1:02:03"."""
    hours, rest = divmod(int(seconds), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"
