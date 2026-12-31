import asyncio
from collections import deque
from collections.abc import Callable

from eca_bot.model import Priority, QueueItem, Requester, Track
from eca_bot.player.interfaces import Resolver

REQUESTER = Requester(0, "Autoplay")
POOL_SIZE = 25
REMEMBERED = 100  # songs played this recently are not picked again
_YOUTUBE = "yt:"


class Autoplay:
    """Finds songs that go with the last one. Whether one is needed, the player knows.

    What was found for a user's song lasts until a user queues or plays another one, or until
    no song is left.
    """

    def __init__(self, resolver: Resolver, on_result: Callable[[Exception | None], None]) -> None:
        """`on_result` is called when a search is over; take() has what it found."""
        self._resolver = resolver
        self._on_result = on_result
        self._played: deque[str] = deque(maxlen=REMEMBERED)
        self._pool: deque[Track] = deque()
        self._seed: QueueItem | None = None  # a YouTube song: the last one of a user or a pick
        self._fruitless: QueueItem | None = None  # a seed whose search gave nothing
        self._worth_repeating = False  # that was because of an error
        self._search: asyncio.Task | None = None
        self._urgent = False  # nothing plays until that search is over

    @property
    def searching(self) -> bool:
        return self._search is not None

    def note_current(self, item: QueueItem) -> None:
        """`item` is the current song now. A search for the one before is pointless."""
        self.cancel()
        self._played.append(item.track.key)
        # The last song that a user queued stays the seed, even if others play before it.
        if item.autoplay or self._seed is None or self._seed.autoplay:
            self._set_seed(item)
        if not item.autoplay:
            self._pool.clear()

    def follow(self, item: QueueItem) -> None:
        """A user queued `item`: forget what was found and go on from there."""
        self.reset()
        self._set_seed(item)

    def _set_seed(self, item: QueueItem) -> None:
        if item.track.key.startswith(_YOUTUBE):
            self._seed = item

    def take(self, queued: set[str], is_blocked: Callable[[str], bool]) -> QueueItem | None:
        """The next song that was found and is neither in `queued`, played recently nor blocked."""
        while self._pool:
            track = self._pool.popleft()
            if track.key in queued or track.key in self._played:
                continue
            if not is_blocked(track.key):
                return QueueItem(track, REQUESTER, autoplay=True)
        return None

    @property
    def gave_up(self) -> bool:
        """The last search did not help, and none is going on."""
        return self._search is None and self._seed is not None and self._seed is self._fruitless

    def search(self, *, repeat: bool = False) -> None:
        """Look for more songs, unless that is going on or did not help for this seed.

        `repeat`: after an error, try that seed again.
        """
        if self._search is not None or self._seed is None:
            return
        if self._seed is not self._fruitless or (repeat and self._worth_repeating):
            self._urgent = False
            self._search = asyncio.get_running_loop().create_task(self._find(self._seed))

    def hurry(self) -> None:
        """The music stopped, so what a search finds is needed at once."""
        if self._search is not None:
            self._urgent = True  # in case it has not asked yet
            self._resolver.hurry_related(_video_id(self._seed))

    def note_failure(self, error: Exception | None) -> None:
        """The search for this seed found nothing useful, or broke with `error`."""
        self._fruitless, self._worth_repeating = self._seed, error is not None

    def cancel(self) -> None:
        if self._search is not None:
            self._search.cancel()
            self._search = None

    def reset(self) -> None:
        """Forget what was found, and what was not."""
        self.cancel()
        self._pool.clear()
        self._fruitless = None

    async def _find(self, seed: QueueItem) -> None:
        this = asyncio.current_task()
        tracks, failure = [], None
        try:
            priority = Priority.USER if self._urgent else Priority.PREFETCH
            tracks = await self._resolver.related(_video_id(seed), POOL_SIZE, priority)
        except Exception as error:
            failure = error
        if self._search is this:
            self._search = None
            self._pool = deque(tracks)
            self._on_result(failure)


def _video_id(seed: QueueItem) -> str:
    return seed.track.key.removeprefix(_YOUTUBE)
