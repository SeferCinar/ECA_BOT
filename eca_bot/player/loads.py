import asyncio
import logging
from collections.abc import Callable
from typing import Protocol

from eca_bot.core.errors import UserError
from eca_bot.core.redact import redact
from eca_bot.model import Priority, QueueItem, Stream
from eca_bot.player.audio import Deck, DeckError
from eca_bot.player.interfaces import Resolver
from eca_bot.player.records import Load, usable
from eca_bot.youtube.errors import YouTubeError

logger = logging.getLogger(__name__)


class LoadEvents(Protocol):
    """What the loads need from the player."""

    def sound(self) -> tuple[str | None, bool]:
        """The filter and whether to normalize, as they are set now."""

    def store_stream(self, item: QueueItem, stream: Stream) -> None:
        """The address of `item` is known."""

    def loaded(self, load: Load, deck: Deck) -> None:
        """`deck` has audio for the current song. Takes the deck and clears `current`."""

    def load_failed(self, load: Load, error: Exception) -> None:
        """There is no audio for the current song. `current` is None already."""


class Loads:
    """Gets audio, in tasks: at most one for the current song and one for the song after it.

    Whoever changes what should be heard replaces `current`, so a load that finds another one
    there drops its result. The same goes for `next`. If the turn of that song comes early,
    its load becomes `current` while it runs.
    """

    def __init__(
        self, resolver: Resolver, make_deck: Callable[..., Deck], events: LoadEvents
    ) -> None:
        self.current: Load | None = None
        self.next: Load | None = None
        self._resolver = resolver
        self._make_deck = make_deck
        self._events = events

    def start(self, item: QueueItem, start: float) -> None:
        """Load the current song from `start`, instead of any load going on for it."""
        self.cancel_current()
        self.current = Load(item, start)
        self.begin(self.current)

    def go_on_with(self, load: Load) -> None:
        """The song that `load` was started for in advance is the current one now."""
        self.current = load
        self._resolver.hurry(load.item.track)  # it may still wait for its address

    def begin(self, load: Load) -> None:
        load.task = asyncio.get_running_loop().create_task(self._load(load))

    def cancel_current(self) -> None:
        load, self.current = self.current, None
        if load is not None:
            self.discard(load)

    def claim_next(self, item: QueueItem | None) -> Load | None:
        """The work already done or going on for `item`. Any other is dropped."""
        load, self.next = self.next, None
        if load is None:
            return None
        if load.item is item and self.fits(load) and (load.deck is not None or load.running):
            return load
        self.discard(load)
        return None

    def fits(self, load: Load) -> bool:
        """Would its deck sound as the settings say?"""
        return not load.opened or (load.filter, load.normalize) == self._events.sound()

    def discard(self, load: Load) -> None:
        """For a load that is neither `current` nor `next` any more."""
        if load.running and load.task is not asyncio.current_task():  # it can end up here itself
            load.task.cancel()
        if load.deck is not None:
            load.deck.close()

    def _wanted(self, load: Load) -> bool:
        return load is self.current or load is self.next

    async def _load(self, load: Load) -> None:
        """Get the address of `load.item` and open a deck that has audio.

        A load in advance can become the current one whenever this waits.
        """
        item, deck = load.item, None
        try:
            stream = item.stream
            if not usable(stream):
                priority = Priority.NOW if load is self.current else Priority.PREFETCH
                stream = await self._resolver.resolve(item.track, priority, item.id)
            if not self._wanted(load):
                return
            self._events.store_stream(item, stream)
            if not self._wanted(load):  # a subscriber stopped or skipped the song
                return
            if load is self.next and not load.wants_deck:
                return
            load.opened = True
            load.filter, load.normalize = self._events.sound()
            deck = self._make_deck(
                stream, start=load.start, filter=load.filter, normalize=load.normalize
            )
            await deck.prime()
            if load is self.current:
                self._events.loaded(load, deck)
                deck = None  # the mixer's now
            elif load is self.next:
                load.deck, deck = deck, None
        except Exception as error:
            if self._wanted(load) and not isinstance(error, (YouTubeError, DeckError)):
                logger.error("loading a song failed unexpectedly", exc_info=error)
            if load is self.current:
                self.current = None
                try:
                    self._events.load_failed(load, error)
                except UserError:
                    pass  # voice_lost was sent
            elif load is self.next:
                load.failed = True
                item.stream = None  # the song's turn starts with a fresh one
                logger.warning("could not prepare the next song: %s", redact(str(error)))
        finally:
            if deck is not None:
                deck.close()
