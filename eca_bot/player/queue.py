import random
from collections import deque
from collections.abc import Iterable

from eca_bot.model import QueueItem

LOOP_MODES = ("off", "song", "queue")
_REASONS = ("ended", "skipped", "failed", "stopped", "back")


class Queue:
    """Waiting items and play history. The item being played is not in `items`."""

    def __init__(self) -> None:
        self.items: list[QueueItem] = []
        self.history: deque[QueueItem] = deque(maxlen=50)
        self._loop = "off"

    @property
    def loop(self) -> str:
        return self._loop

    @loop.setter
    def loop(self, mode: str) -> None:
        if mode not in LOOP_MODES:
            raise ValueError(f"unknown loop mode: {mode!r}")
        self._loop = mode

    def add(self, items: Iterable[QueueItem]) -> None:
        self.items.extend(items)

    def add_front(self, item: QueueItem) -> None:
        self.items.insert(0, item)

    def put_back(self, items: list[QueueItem]) -> None:
        """Items that were current go to the front, in this order. Autoplay songs among them
        are dropped if a user has a song there or waiting."""
        if self.has_user_songs or not all(item.autoplay for item in items):
            items = [item for item in items if not item.autoplay]
        self.items[:0] = items

    @property
    def has_user_songs(self) -> bool:
        return not all(item.autoplay for item in self.items)

    def remove(self, item_id: str) -> QueueItem | None:
        for index, item in enumerate(self.items):
            if item.id == item_id:
                return self.items.pop(index)
        return None

    def reorder(self, ids: list[str]) -> None:
        by_id = {item.id: item for item in self.items}
        # Comparing sorted lists also rejects duplicate ids, which sets would hide.
        if sorted(ids) != sorted(by_id):
            raise ValueError("ids do not match the queue")
        self.items = [by_id[item_id] for item_id in ids]

    def clear(self) -> int:
        count = len(self.items)
        self.items.clear()
        return count

    def shuffle(self) -> None:
        random.shuffle(self.items)

    def upcoming(self, current: QueueItem | None) -> QueueItem | None:
        """What would play if `current` ended normally now. Changes nothing."""
        if current is not None and self.loop == "song":
            return current
        if self.items:
            return self.items[0]
        if current is not None and self._requeues(current):
            return current
        return None

    def advance(self, current: QueueItem | None, reason: str) -> QueueItem | None:
        """Finish `current` for `reason` and take the item to play next."""
        if reason not in _REASONS:
            raise ValueError(f"unknown reason: {reason!r}")
        if current is not None:
            if reason == "ended" and self.loop == "song":
                return current
            if reason in ("ended", "skipped", "stopped"):
                self.history.append(current)
            if reason in ("ended", "skipped") and self._requeues(current):
                self.items.append(current)
        return self.items.pop(0) if self.items else None

    def back(self, current: QueueItem | None) -> QueueItem | None:
        """Take the last played item again; `current` becomes the next one."""
        if not self.history:
            return None
        previous = self.history.pop()
        # The queue loop may have put it back in line already.
        if previous in self.items:
            self.items.remove(previous)
        if current is not None and current is not previous:
            self.add_front(current)
        return previous

    def _requeues(self, item: QueueItem) -> bool:
        # Looping autoplay picks would make the queue grow forever.
        return self.loop == "queue" and not item.autoplay
