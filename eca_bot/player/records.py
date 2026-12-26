"""What the player remembers about the current song and about audio that is on its way."""

import asyncio
import time
from dataclasses import dataclass, field

from eca_bot.model import QueueItem, Stream
from eca_bot.player.audio import FILTERS, Deck
from eca_bot.youtube.errors import YouTubeError

STREAM_MARGIN = 600  # seconds a stored address must still be valid to be used


@dataclass(eq=False, slots=True)
class Play:
    """One time an item is current. A repeated song is a new play of the same item."""

    item: QueueItem
    filter: str | None = None  # of the deck being heard
    heard: float = 0.0  # seconds from decks that were already replaced
    position: float = 0.0  # where the song is while it has no deck
    started: bool = False  # its first audio was there
    retried: bool = False  # the second attempt to get its first audio was used
    resumed_at: float | None = None  # `heard` when it was last cut off and loaded again
    cut_at: float | None = None  # position where its audio ended too early; None after a stall

    @property
    def speed(self) -> float:
        return FILTERS[self.filter][2] if self.filter else 1.0


@dataclass(eq=False, slots=True)
class Streak:
    """Songs that failed one after the other."""

    count: int = 0
    songs: list[QueueItem] = field(default_factory=list)  # those worth another try

    def add(self, item: QueueItem, error: Exception) -> None:
        self.count += 1
        if not is_gone(error):
            item.stream = None  # that try starts with a fresh address
            self.songs.append(item)

    def reset(self) -> None:
        self.count = 0
        self.songs.clear()


def is_gone(error: Exception) -> bool:
    """Would another try be pointless?"""
    return isinstance(error, YouTubeError) and error.kind == "unavailable"


@dataclass(eq=False, slots=True)
class Load:
    """Getting audio for an item: as `_loader` for the current song, as `_next` in advance.

    One that is neither any more drops its result.
    """

    item: QueueItem
    start: float = 0.0
    task: asyncio.Task | None = None
    wants_deck: bool = True  # False: in advance, get only the address for now
    opened: bool = False  # the two settings below are those of its deck
    filter: str | None = None
    normalize: bool = True
    deck: Deck | None = None  # has audio and waits for its turn
    failed: bool = False  # in advance; not repeated

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()


@dataclass(eq=False, slots=True)
class Swap:
    """A new deck for the playing song is loading, because of a seek or another filter."""

    start: float
    # True: the new deck took over or is no longer needed. False: it failed.
    done: asyncio.Future[bool] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )


def usable(stream: Stream | None) -> bool:
    """Is this address still good for a whole song?"""
    if stream is None:
        return False
    return stream.expires_at is None or stream.expires_at - time.time() > STREAM_MARGIN
