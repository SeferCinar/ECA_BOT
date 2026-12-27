"""What the web panel sees of Discord, and does there."""

import asyncio
from collections.abc import Callable

import disnake
from disnake.ext import commands as ext

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.discord_ui import channels
from eca_bot.web.interfaces import Guild, TextChannel, VoiceChannel

ICON_SIZE = 64  # pixels

_AWAY = "🔌 Discord'a şu anda ulaşılamıyor, birazdan tekrar dene."
_NO_VOICE = "❌ Böyle bir ses kanalı artık yok!"
_NO_TEXT = "❌ Böyle bir yazı kanalı artık yok!"


class PanelDiscord:
    """The `Discord` of web/interfaces.py."""

    def __init__(
        self,
        bot: ext.InteractionBot,
        commands: Commands,
        is_connected: Callable[[], bool],
        on_counted: Callable[[int], None],
    ) -> None:
        """`on_counted` is told each guild in which voice_channels() may count others now."""
        self._bot = bot
        self._commands = commands
        self._is_connected = is_connected
        self._on_counted = on_counted
        self._counting: dict[int, asyncio.Task] = {}  # by guild

    @property
    def connected(self) -> bool:
        return self._is_connected()

    def guilds(self) -> list[Guild]:
        return [
            Guild(
                guild.id,
                guild.name or str(guild.id),  # early in a new session there is no name yet
                guild.icon.with_size(ICON_SIZE).url if guild.icon else "",
            )
            for guild in self._bot.guilds
        ]

    # --- Voice channels ---

    def voice_channels(self, guild_id: int) -> list[VoiceChannel]:
        guild = self._bot.get_guild(guild_id)
        if guild is None:
            return []
        # Not bot_channel(): nobody tells when disnake gives up a connection.
        shown, here = channels.voice_channels(guild), channels.shown_channel(guild)
        if self.connected and guild_id not in self._counting:
            if any(channels.strangers_in(channel) for channel in shown):
                self._counting[guild_id] = asyncio.create_task(self._count(guild_id, shown))
        return [
            VoiceChannel(channel.id, channel.name, channels.people_in(channel), channel == here)
            for channel in shown
        ]

    async def join(self, guild_id: int, channel_id: int) -> None:
        guild = self._reachable(guild_id)
        await channels.go_to(
            _find(channels.voice_channels(guild), channel_id, _NO_VOICE), self._commands
        )

    async def leave(self, guild_id: int) -> None:
        # Also without Discord, so that the bot does not come back when it is there again.
        await channels.leave_voice(self._guild(guild_id), self._commands)

    async def come(self, guild_id: int) -> bool:
        if await channels.has_joined(self._guild(guild_id), self._commands):
            return True
        places = _places_to_play(self._reachable(guild_id))
        await asyncio.gather(*(channels.look_up_strangers(channel) for channel in places))
        places = _places_to_play(self._reachable(guild_id))  # that took time
        # Somebody unknown came only just now, and may be a human.
        full = [channel for channel in places if channels.has_listeners(channel) is not False]
        if len(full) != 1:
            return False
        await channels.return_to(full[0], self._commands)  # does not move the bot
        return True

    async def _count(self, guild_id: int, shown: list[disnake.abc.GuildChannel]) -> None:
        """Find out which of those that nobody knows are bots."""

        def unknown() -> set[int]:
            return {user_id for channel in shown for user_id in channels.strangers_in(channel)}

        before = unknown()
        try:
            for channel in shown:
                if self.connected:
                    await channels.look_up_strangers(channel, everybody=True)
        finally:
            del self._counting[guild_id]
        if before - unknown():  # else all failed, and the next change is soon enough to try again
            self._on_counted(guild_id)

    # --- Text channels ---

    def text_channels(self, guild_id: int) -> list[TextChannel]:
        guild = self._bot.get_guild(guild_id)
        if guild is None:
            return []
        return [
            TextChannel(
                channel.id,
                channel.name,
                writable=channels.is_writable(channel),
                embeds=channels.is_writable(channel, embeds=True),
            )
            for channel in channels.text_channels(guild)
        ]

    def require_writable(self, guild_id: int, channel_id: int, *, embeds: bool) -> None:
        guild = self._reachable(guild_id)
        channel = _find(channels.text_channels(guild), channel_id, _NO_TEXT)
        channels.require_writable(channel, embeds=embeds)

    # --- Guilds ---

    def _guild(self, guild_id: int) -> disnake.Guild:
        guild = self._bot.get_guild(guild_id)
        if guild is None:
            raise UserError(_AWAY)
        return guild

    def _reachable(self, guild_id: int) -> disnake.Guild:
        """The guild, if Discord can be asked for something there."""
        guild = self._guild(guild_id)
        if not self.connected or guild.unavailable:
            raise UserError(_AWAY)
        return guild


def _places_to_play(guild: disnake.Guild) -> list[disnake.abc.GuildChannel]:
    """The voice channels without that for people who are away."""
    return [c for c in channels.voice_channels(guild) if c != guild.afk_channel]


def _find[C: disnake.abc.GuildChannel](shown: list[C], channel_id: int, missing: str) -> C:
    for channel in shown:
        if channel.id == channel_id:
            return channel
    raise UserError(missing)
