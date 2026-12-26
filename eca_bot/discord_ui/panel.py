"""What the web panel sees of Discord."""

from collections.abc import Callable

from disnake.ext import commands as ext

from eca_bot.web.interfaces import Guild

ICON_SIZE = 64  # pixels


class PanelDiscord:
    """The `Discord` of web/interfaces.py."""

    def __init__(self, bot: ext.InteractionBot, is_connected: Callable[[], bool]) -> None:
        self._bot = bot
        self._is_connected = is_connected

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
