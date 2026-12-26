"""Messages about playback that no command is waiting for."""

import asyncio
import logging
import time
from dataclasses import dataclass

import aiohttp
import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.events import Event
from eca_bot.discord_ui.replies import DISCORD_ERRORS, NO_MENTIONS

logger = logging.getLogger(__name__)

KINDS = ("playback_halted", "voice_lost", "autoplay_failed")
RETRY_SECONDS = 5.0
RETRY_LIMIT = 300.0  # an older notice helps nobody
_NETWORK_ERRORS = (OSError, aiohttp.ClientError)


@dataclass(eq=False, slots=True)
class _Notice:
    guild_id: int
    channel: disnake.abc.Messageable
    text: str
    created: float


class Notices:
    """Posts them where the last command of the guild was written.

    The outage that a notice is about often keeps it from being sent as well. The latest one of
    each guild is then sent once Discord can be reached again.
    """

    def __init__(self, commands: Commands) -> None:
        self._commands = commands
        self._channels: dict[int, disnake.abc.Messageable] = {}
        self._running = False
        self._subscribed = False
        self._posts: set[asyncio.Task] = set()
        self._unsent: dict[int, _Notice] = {}  # by guild
        self._retrying: asyncio.Task | None = None

    def start(self) -> None:
        self._running = True
        if not self._subscribed:  # there is no way to unsubscribe
            self._subscribed = True
            self._commands.bus.subscribe(self._on_event)

    def stop(self) -> None:
        self._running = False
        self._unsent.clear()
        if self._retrying is not None:
            self._retrying.cancel()

    def use(self, guild_id: int, channel: disnake.abc.Messageable) -> None:
        self._channels[guild_id] = channel

    def _on_event(self, event: Event) -> None:
        channel = self._channels.get(event.guild_id)
        if self._running and event.kind in KINDS and channel is not None:
            self._unsent.pop(event.guild_id, None)
            notice = _Notice(event.guild_id, channel, event.message, time.monotonic())
            task = asyncio.create_task(self._post(notice))
            self._posts.add(task)
            task.add_done_callback(self._posts.discard)

    async def _post(self, notice: _Notice) -> None:
        try:
            await self._send(notice)
        except _NETWORK_ERRORS as error:
            logger.warning("could not post a notice yet: %r", error)
            waiting = self._unsent.get(notice.guild_id)
            if not self._running or (waiting and waiting.created > notice.created):
                return
            self._unsent[notice.guild_id] = notice
            if self._retrying is None or self._retrying.done():
                self._retrying = asyncio.create_task(self._retry())

    async def _retry(self) -> None:
        while self._unsent:
            await asyncio.sleep(RETRY_SECONDS)
            for guild_id, notice in list(self._unsent.items()):
                if time.monotonic() - notice.created < RETRY_LIMIT:
                    try:
                        await self._send(notice)
                    except _NETWORK_ERRORS:
                        continue
                if self._unsent.get(guild_id) is notice:  # else there is a newer one
                    del self._unsent[guild_id]

    async def _send(self, notice: _Notice) -> None:
        """Raises only what a later attempt may not run into."""
        try:
            await notice.channel.send(notice.text, allowed_mentions=NO_MENTIONS)
        except _NETWORK_ERRORS:
            raise
        except DISCORD_ERRORS as error:
            logger.warning("could not post a notice: %s", error)
