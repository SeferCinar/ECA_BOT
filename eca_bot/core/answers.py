"""Remembers what other sites answered."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Hashable
from typing import Any


class Answers:
    """The last answers to some questions, so that other sites are asked rarely.

    The same question at the same time is asked once, and goes on if nobody waits for it any more.
    Failures are not kept.
    """

    def __init__(self, seconds: float | Callable[[Any], float], most: int) -> None:
        """`seconds` is how long each of the `most` answers is kept. It can depend on the answer."""
        self._seconds = seconds
        self._most = most
        self._kept: dict[Hashable, tuple[float, Any]] = {}  # with their end, the oldest first
        self._asking: dict[Hashable, asyncio.Task] = {}

    async def get(self, question: Hashable, ask: Callable[[], Awaitable[Any]]) -> Any:
        end, answer = self._kept.get(question, (0.0, None))
        if time.monotonic() < end:
            return answer
        task = self._asking.get(question)
        if task is None:
            task = self._asking[question] = asyncio.create_task(self._ask(question, ask))
            # A failure is no news if nobody waits for it any more.
            task.add_done_callback(lambda task: task.cancelled() or task.exception())
        return await asyncio.shield(task)

    async def _ask(self, question: Hashable, ask: Callable[[], Awaitable[Any]]) -> Any:
        try:
            answer = await ask()
        finally:
            del self._asking[question]
        now = time.monotonic()
        self._kept.pop(question, None)
        self._kept = {key: kept for key, kept in self._kept.items() if now < kept[0]}
        while len(self._kept) >= self._most:
            del self._kept[next(iter(self._kept))]
        seconds = self._seconds(answer) if callable(self._seconds) else self._seconds
        self._kept[question] = now + seconds, answer
        return answer
