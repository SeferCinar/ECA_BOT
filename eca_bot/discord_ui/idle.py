"""Leaves a voice channel in which the bot has been alone for a while."""

import asyncio
import logging
import re
import time
from dataclasses import dataclass

import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.events import Event
from eca_bot.core.settings import Settings
from eca_bot.discord_ui.channels import (
    bot_channel,
    channel_name,
    has_listeners,
    leave_if,
    look_up_strangers,
    shown_channel,
)
from eca_bot.discord_ui.notices import Notices

logger = logging.getLogger(__name__)

RECHECK_SECONDS = 5.0  # while the bot is out of its channel: reconnecting, or gone for good
MESSAGE_LIMIT = 2000  # characters that Discord takes

_LEFT = "👋 {} kanalında {} dakika kimse yoktu, ayrıldım."
_PLACEHOLDER = re.compile(r"\{(channel|minutes)\}")


@dataclass(frozen=True, slots=True)
class _Alone:
    channel_id: int
    since: float  # time.monotonic()


class IdleWatcher:
    """Knows since when the bot is alone in its channel, and leaves once that is too long.

    Alone means that nobody is there but bots. A guild has a task only while there is something
    to wait for.
    """

    def __init__(
        self,
        bot: disnake.Client,
        commands: Commands,
        settings: Settings,
        notices: Notices,
        *,
        minute: float = 60.0,
    ) -> None:
        self._bot = bot
        self._commands = commands
        self._settings = settings
        self._notices = notices
        self._minute = minute
        self._alone: dict[int, _Alone] = {}  # by guild
        self._watches: dict[int, tuple[asyncio.Task, asyncio.Event]] = {}  # by guild
        self._offline = False
        self._stopped = False
        commands.bus.subscribe(self._on_event)

    def update(self, guild: disnake.Guild) -> None:
        """Somebody, perhaps the bot, came, left or was moved, or Discord has sent the guild."""
        self._look_at(guild.id)

    def on_disconnect(self) -> None:
        """Until on_connected() nobody knows who comes, so the bot stays."""
        self._offline = True

    def on_connected(self) -> None:
        """The old session goes on, or there is a new one."""
        self._offline = False
        for guild_id in {guild.id for guild in self._bot.guilds} | self._alone.keys():
            self._look_at(guild_id)

    def stop(self) -> None:
        self._stopped = True
        for task, _ in self._watches.values():
            task.cancel()

    def _on_event(self, event: Event) -> None:
        if event.kind == "setting_changed" and event.data["key"] == "leave_after":
            self._look_at(event.guild_id)

    def _look_at(self, guild_id: int) -> None:
        if self._stopped:
            return
        self._take_note(guild_id)  # now: the task may be busy, and miss a short visit
        if guild_id in self._watches:
            self._watches[guild_id][1].set()
        else:
            stirred = asyncio.Event()
            self._watches[guild_id] = asyncio.create_task(self._watch(guild_id, stirred)), stirred

    # --- Since when ---

    def _take_note(self, guild_id: int) -> None:
        guild = self._bot.get_guild(guild_id)
        if guild is not None and guild.unavailable:
            return  # what was true before is still the best guess
        channel = bot_channel(guild) if guild is not None else None
        if channel is None or has_listeners(channel):
            self._alone.pop(guild_id, None)
            return
        # Also if there is somebody unknown: whether that is a person is found out in time.
        known = self._alone.get(guild_id)
        if known is None or known.channel_id != channel.id:
            self._alone[guild_id] = _Alone(channel.id, time.monotonic())

    def _seconds_left(self, guild_id: int) -> float | None:
        """None: the bot is not alone, or may stay for ever."""
        alone, minutes = self._alone.get(guild_id), self._settings.get(guild_id, "leave_after")
        if alone is None or not minutes:
            return None
        return alone.since + minutes * self._minute - time.monotonic()

    def _is_time(self, guild: disnake.Guild) -> bool:
        """Must the bot leave right now?"""
        self._take_note(guild.id)
        # A new session has other guild objects, and at first they are empty.
        if self._offline or guild.unavailable or self._bot.get_guild(guild.id) is not guild:
            return False
        channel, left = shown_channel(guild), self._seconds_left(guild.id)
        if channel is None or has_listeners(channel) is not False:
            return False
        return left is not None and left <= 0

    # --- Waiting and leaving ---

    async def _watch(self, guild_id: int, stirred: asyncio.Event) -> None:
        try:
            while True:
                stirred.clear()
                try:
                    seconds = await self._look(guild_id)
                except Exception:
                    logger.exception("watching a voice channel failed unexpectedly")
                    seconds = self._minute
                if seconds is None and not stirred.is_set():
                    return
                try:
                    async with asyncio.timeout(seconds):
                        await stirred.wait()
                except TimeoutError:
                    pass
        finally:
            del self._watches[guild_id]

    async def _look(self, guild_id: int) -> float | None:
        """Leave if it is time. Returns the seconds until the next look; None: only a change
        makes one necessary."""
        guild = self._bot.get_guild(guild_id)
        if guild is None or guild.unavailable or self._offline:
            return None
        channel = bot_channel(guild)
        if channel is not None and self._settings.get(guild_id, "leave_after"):
            await look_up_strangers(channel)
        if self._is_time(guild):
            return await self._leave(guild)
        left = self._seconds_left(guild_id)
        if left is not None and shown_channel(guild) is None:
            return RECHECK_SECONDS  # nobody tells when disnake gives up its connection
        return None if left is None or self._offline else max(0.0, left)

    async def _leave(self, guild: disnake.Guild) -> float | None:
        """Returns the same as _look()."""
        channel, minutes = shown_channel(guild), 0

        def is_time() -> bool:
            nonlocal minutes  # as they are when the bot leaves; it may have to wait for that
            minutes = self._settings.get(guild.id, "leave_after")
            return self._is_time(guild)

        try:
            if not await leave_if(guild, self._commands, is_time):
                return 0.0  # something has changed while others had their turn
        except UserError:  # the log has the reason
            return self._minute
        self._alone.pop(guild.id, None)
        self._commands.bus.emit(
            "left_idle",
            _LEFT.format(channel.name, minutes),
            guild_id=guild.id,
            channel=channel.name,
            minutes=minutes,
        )
        if self._notices.has_place(guild.id, "leave_channel"):
            text = _fill(self._settings.get(guild.id, "leave_message"), channel, minutes)
            self._notices.post(guild.id, text, setting="leave_channel")
        return None


def _fill(message: str, channel: disnake.abc.GuildChannel, minutes: int) -> str:
    """Not str.format(): whoever wrote the message may use other braces as well."""
    values = {"channel": channel_name(channel), "minutes": str(minutes)}
    text = _PLACEHOLDER.sub(lambda match: values[match[1]], message)
    return text if len(text) <= MESSAGE_LIMIT else text[: MESSAGE_LIMIT - 1] + "…"
