"""Shows the playing song as the status of the bot."""

import asyncio
import logging
import time
from collections import deque

import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.events import Event
from eca_bot.core.tracks import raw_title
from eca_bot.discord_ui.replies import DISCORD_ERRORS
from eca_bot.discord_ui.text import clip
from eca_bot.player.player import Player

logger = logging.getLogger(__name__)

UPDATE_DELAY = 2.0  # after a change, so that those that follow are part of the same update
# Discord takes 5 updates in 20 seconds.
WINDOW = 20.0
UPDATES_IN_WINDOW = 4
TEXT_LIMIT = 128

_UNKNOWN = object()


def presence_text(players: list[Player]) -> str | None:
    """What the first of them plays that has a song. Those that are paused come last."""
    snapshots = [(player.current, player.snapshot().active) for player in players]
    playing = [each for each in snapshots if each[0] is not None]
    if not playing:
        return None
    item, active = next((each for each in playing if each[1]), playing[0])
    text = " - ".join(filter(None, (raw_title(item.track), item.track.artist.strip())))
    return clip(text if active else f"⏸ {text}", TEXT_LIMIT)


class Presence:
    """Discord has one status for all guilds, and forgets it with every session.

    There is a task only from a change until the status is up to date.
    """

    def __init__(self, bot: disnake.Client, commands: Commands) -> None:
        self._bot = bot
        self._commands = commands
        self._shown: str | object | None = None  # what Discord has, None: nothing
        self._sent: deque[float] = deque(maxlen=UPDATES_IN_WINDOW)  # when the last ones were
        self._changed = False
        self._task: asyncio.Task | None = None
        self._offline = False
        self._stopped = False

    def start(self) -> None:
        self._commands.bus.subscribe(self._on_event)

    def stop(self) -> None:
        self._stopped = True
        if self._task is not None:
            self._task.cancel()

    def on_disconnect(self) -> None:
        self._offline = True

    def on_ready(self) -> None:
        """A new session, which has no status yet."""
        self._offline, self._shown = False, None
        self._refresh()

    def on_resumed(self) -> None:
        """What was sent shortly before the outage may not have arrived."""
        self._offline, self._shown = False, _UNKNOWN
        self._refresh()

    def _on_event(self, event: Event) -> None:
        if event.kind == "player_changed":
            self._refresh()

    def _refresh(self) -> None:
        if self._stopped:
            return
        self._changed = True
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._update())

    async def _update(self) -> None:
        while self._changed:
            await asyncio.sleep(max(UPDATE_DELAY, self._seconds_to_wait()))
            self._changed = False
            try:
                await self._send()
            except Exception as error:
                self._shown = _UNKNOWN  # so the next change sends it, whatever it is
                known = isinstance(error, DISCORD_ERRORS)
                logger.warning("could not update the status: %r", error, exc_info=not known)

    def _seconds_to_wait(self) -> float:
        if len(self._sent) < UPDATES_IN_WINDOW:
            return 0.0
        return self._sent[0] + WINDOW - time.monotonic()

    async def _send(self) -> None:
        text = presence_text(self._commands.players)
        if self._offline or text == self._shown:
            return
        activity = None
        if text is not None:
            activity = disnake.Activity(type=disnake.ActivityType.listening, name=text)
        self._shown = text  # now: a new session can begin while it is sent
        self._sent.append(time.monotonic())
        await self._bot.change_presence(activity=activity)
