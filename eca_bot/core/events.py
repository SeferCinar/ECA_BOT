import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Event:
    ts: float
    level: str
    kind: str
    message: str
    guild_id: int | None
    op: str | None  # QueueItem.id, ties together all events of one song
    data: dict


class EventBus:
    """Synchronous publish/subscribe. Call it from the event loop only; there is no locking."""

    def __init__(self) -> None:
        self._subscribers: list[Callable[[Event], None]] = []

    def subscribe(self, callback: Callable[[Event], None]) -> None:
        self._subscribers.append(callback)

    def emit(
        self,
        kind: str,
        message: str,
        /,  # so that data may have keys with these names
        *,
        level: str = "info",
        guild_id: int | None = None,
        op: str | None = None,
        **data,
    ) -> Event:
        event = Event(time.time(), level, kind, message, guild_id, op, data)
        for callback in self._subscribers:
            try:
                callback(event)
            except Exception:
                logger.exception("event subscriber failed on %s", kind)
        return event
