"""Messages about playback that no command is waiting for."""

import asyncio
import logging

import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.events import Event
from eca_bot.discord_ui.replies import DISCORD_ERRORS, NO_MENTIONS

logger = logging.getLogger(__name__)

KINDS = ("playback_halted", "voice_lost")


class Notices:
    """Posts them where the last command of the guild was written."""

    def __init__(self, commands: Commands) -> None:
        self._commands = commands
        self._channels: dict[int, disnake.abc.Messageable] = {}
        self._running = False
        self._subscribed = False
        self._posts: set[asyncio.Task] = set()

    def start(self) -> None:
        self._running = True
        if not self._subscribed:  # there is no way to unsubscribe
            self._subscribed = True
            self._commands.bus.subscribe(self._on_event)

    def stop(self) -> None:
        self._running = False

    def use(self, guild_id: int, channel: disnake.abc.Messageable) -> None:
        self._channels[guild_id] = channel

    def _on_event(self, event: Event) -> None:
        channel = self._channels.get(event.guild_id)
        if self._running and event.kind in KINDS and channel is not None:
            task = asyncio.create_task(self._post(channel, event.message))
            self._posts.add(task)
            task.add_done_callback(self._posts.discard)

    async def _post(self, channel: disnake.abc.Messageable, text: str) -> None:
        try:
            await channel.send(text, allowed_mentions=NO_MENTIONS)
        except DISCORD_ERRORS as error:
            logger.warning("could not post a notice: %s", error)
