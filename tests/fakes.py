"""Stand-ins for everything the player talks to. Nothing here is slow or real."""

import asyncio
from dataclasses import replace

from eca_bot.core.events import EventBus
from eca_bot.model import QueueItem, Requester, Stream, Track
from eca_bot.player.audio import FILTERS, FRAME
from eca_bot.player.player import Player


def song(name, duration=200, *, requester=None, autoplay=False, stream=None):
    track = Track(f"yt:{name}", name, duration=duration)
    return QueueItem(track, requester or Requester(1, "Ali"), autoplay=autoplay, stream=stream)


def stream_of(track, expires_at=None):
    return Stream(f"https://audio/{track.key}", {}, track, expires_at)


async def settle(rounds=20):
    """Let the event loop work off everything that is ready."""
    for _ in range(rounds):
        await asyncio.sleep(0)


class FakeOutput:
    """The methods named in `broken` raise. pump() is one turn of the audio thread."""

    def __init__(self, *broken):
        self.connected = True
        self.alive = True
        self.mixer = None
        self.paused = False
        self.closed = False
        self.calls = []
        self.fails = lambda method: method in broken

    def _try(self, method):
        if self.fails(method):
            raise RuntimeError(f"{method} failed")

    def start(self, mixer):
        self._try("start")
        assert self.mixer is None and not self.closed
        self.mixer, self.paused = mixer, False
        self.calls.append("start")

    def stop(self):
        assert self.mixer is not None
        self.mixer = None
        self.calls.append("stop")
        self._try("stop")

    def pause(self):
        self._try("pause")
        assert self.mixer is not None and not self.paused
        self.paused = True
        self.calls.append("pause")

    def resume(self):
        self._try("resume")
        assert self.mixer is not None and self.paused
        self.paused = False
        self.calls.append("resume")

    async def close(self):
        self.closed = True
        self.calls.append("close")
        self._try("close")

    def pump(self):
        return self.mixer.read() if self.mixer and not self.paused else None


class FakeDeck:
    """A deck whose song only moves on when told to, with play() or finish()."""

    def __init__(self, stream, *, start=0.0, filter=None, normalize=True, outcome=None):
        self.stream, self.start, self.filter, self.normalize = stream, start, filter, normalize
        self.speed = FILTERS[filter][2] if filter else 1.0
        self.position = start
        self.heard = 0.0
        self.closed = False
        self.ended = False
        self.ended_cleanly = False
        self.error_tail = ""
        self._outcome = outcome

    @property
    def key(self):
        return self.stream.track.key

    async def prime(self, timeout=15.0):
        outcome = self._outcome
        if isinstance(outcome, asyncio.Future):
            outcome = await outcome
        if isinstance(outcome, Exception):
            self.close()
            raise outcome

    def read(self):
        return b"" if self.ended or self.closed else bytes(FRAME)

    def play(self, seconds):
        """Hear `seconds` of real time."""
        self.heard += seconds
        self.position += seconds * self.speed

    def finish(self, at=None, clean=True):
        """The song runs out: at the track's full duration, or early `at` a position."""
        end = self.stream.track.duration if at is None else at
        if end is not None:
            self.play(max(0.0, end - self.position) / self.speed)
            self.position = end
        self.ended, self.ended_cleanly = True, clean

    def close(self):
        self.closed = True


class FakeResolver:
    """`results[key]` is a Stream, an exception, or a Future that gives one of them.

    `radios[video_id]` is the same for related(), with a list of tracks.
    """

    def __init__(self):
        self.results = {}
        self.calls = []
        self.hurried = []
        self.radios = {}
        self.searches = []
        self.search_priorities = []

    async def resolve(self, track, priority, op):
        self.calls.append((track.key, priority, op))
        result = self.results.get(track.key)
        if isinstance(result, asyncio.Future):
            result = await result
        if isinstance(result, Exception):
            raise result
        return result or stream_of(track)

    def hurry(self, track):
        self.hurried.append(track.key)

    def hurry_related(self, video_id):
        self.hurried.append(video_id)

    async def related(self, video_id, limit, priority):
        self.searches.append((video_id, limit))
        self.search_priorities.append(priority)
        result = self.radios.get(video_id, [])
        if isinstance(result, asyncio.Future):
            result = await result
        if isinstance(result, Exception):
            raise result
        return list(result)


class FakeLibrary:
    """A music folder with the tracks in `files`, by the name that finds them.

    `saving` is how saving ends: None (well), an exception, or a Future to hold it.
    """

    def __init__(self):
        self.files = {}
        self.saving = None
        self.saved = []

    async def find(self, name):
        return self.files.get(name)

    async def check(self, track):
        await asyncio.sleep(0)

    def paths(self, tracks):
        return {track.key: track.title for track in tracks if track in self.files.values()}

    async def save(self, stream):
        outcome = self.saving
        if isinstance(outcome, asyncio.Future):
            outcome = await outcome
        if isinstance(outcome, Exception):
            raise outcome
        track = stream.track
        self.saved.append(track)
        name = f"{track.artist} - {track.title}".replace("*", "_")
        return replace(track, key=f"file:{name}.mp3", source="file")


class MemoryStore:
    """A SettingsStore without a database. `writes` has all that was saved, in order.

    With `error` everything fails; `hold` is a Future that the next writes wait for.
    """

    def __init__(self):
        self.saved = {}
        self.writes = []
        self.error = None
        self.hold = None

    async def load(self):
        if self.error:
            raise self.error
        return {guild_id: dict(values) for guild_id, values in self.saved.items()}

    async def save(self, settings):
        if self.hold:
            await self.hold
        if self.error:
            raise self.error
        for guild_id, values in settings.items():
            self.saved.setdefault(guild_id, {}).update(values)
            self.writes += [(guild_id, key, value) for key, value in values.items()]


class Rig:
    """A player with fakes all around. `outcomes` are used up by the decks, in order.

    An outcome is None (audio at once), an exception, or a Future to hold prime().
    `blocked` has the keys of the songs that autoplay leaves out.
    """

    def __init__(self, make_deck=None):
        self.bus = EventBus()
        self.events = []
        self.bus.subscribe(self.events.append)
        self.resolver = FakeResolver()
        self.decks = []
        self.outcomes = []
        self.clock = 0.0
        self.blocked = set()
        self.player = Player(
            5,
            self.resolver,
            self.bus,
            make_deck=make_deck or self.make_deck,
            clock=lambda: self.clock,
            is_blocked=lambda key: key in self.blocked,
        )
        self.output = FakeOutput()

    def make_deck(self, stream, **options):
        outcome = self.outcomes.pop(0) if self.outcomes else None
        self.decks.append(FakeDeck(stream, outcome=outcome, **options))
        return self.decks[-1]

    @property
    def deck(self):
        """The deck being heard."""
        return self.player._mixer.current

    @property
    def open_decks(self):
        return [deck for deck in self.decks if not deck.closed]

    async def play(self, *items):
        """Attach, add and wait until the first one plays."""
        await self.player.attach(self.output)
        self.player.add(list(items))
        await settle()

    async def finish(self, at=None, clean=True):
        self.deck.finish(at, clean)
        self.output.pump()
        await settle()

    async def tick(self, seconds=0.5):
        self.clock += seconds
        self.player.tick()
        await settle()

    async def listen(self, seconds):
        """Hear the current song for a while; the player looks at the end of it."""
        self.deck.play(seconds)
        self.output.pump()
        await self.tick(seconds)

    async def reach(self, remaining):
        """Hear the current song until so many seconds are left."""
        deck = self.deck
        left = (self.player.current.track.duration - deck.position) / deck.speed
        await self.listen(left - remaining)

    @property
    def title(self):
        current = self.player.current
        return current.track.title if current else None

    @property
    def queued(self):
        return [item.track.title for item in self.player.queue.items]

    def of_kind(self, kind):
        return [event for event in self.events if event.kind == kind]

    @property
    def ends(self):
        """(title, reason) of every play that is over."""
        return [(e.data["track"].title, e.data["reason"]) for e in self.of_kind("play_ended")]
