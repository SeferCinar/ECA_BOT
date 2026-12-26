import asyncio
import logging
import time
from collections.abc import Callable, Iterable

from eca_bot.core.events import Event, EventBus
from eca_bot.player.interfaces import State
from eca_bot.player.player import Player

logger = logging.getLogger(__name__)

INTERVAL = 0.5
REPEAT_SECONDS = 60.0  # the same error is logged once in this time


class Ticker:
    """Calls tick() of every player that is not idle, and sleeps while all are."""

    def __init__(self, players: Callable[[], Iterable[Player]], bus: EventBus) -> None:
        self._players = players
        self._stirred = asyncio.Event()
        self._logged: dict[tuple, float] = {}
        bus.subscribe(self._on_event)

    def _on_event(self, event: Event) -> None:
        self._stirred.set()  # no player leaves IDLE without an event

    async def run(self) -> None:
        while True:
            self._stirred.clear()  # before looking, so that no change gets lost
            if any([self._tick(player) for player in self._players()]):
                await asyncio.sleep(INTERVAL)
            else:
                await self._stirred.wait()

    def _tick(self, player: Player) -> bool:
        """False if the player is idle."""
        try:
            if player.state is State.IDLE:
                return False
            player.tick()
        except Exception as error:
            self._log(player.guild_id, error)
        return True

    def _log(self, guild_id: int, error: Exception) -> None:
        trace = error.__traceback__
        while trace.tb_next is not None:
            trace = trace.tb_next
        place = (guild_id, type(error), trace.tb_frame.f_code, trace.tb_lineno)
        now = time.monotonic()
        if place not in self._logged or now - self._logged[place] >= REPEAT_SECONDS:
            self._logged[place] = now
            logger.error("the tick of a player failed", exc_info=error)
