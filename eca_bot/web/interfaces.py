"""What the web server uses of the rest of the bot."""

from dataclasses import dataclass
from typing import Protocol

from aiohttp import web

from eca_bot.core.blocks import Blocks
from eca_bot.core.commands import Commands
from eca_bot.core.favorites import Favorites
from eca_bot.core.lyrics import LyricsFinder
from eca_bot.core.picks import Picks
from eca_bot.core.playlists import Playlists
from eca_bot.core.recaps import Recaps
from eca_bot.core.settings import Settings
from eca_bot.storage.events import Events
from eca_bot.storage.history import History
from eca_bot.storage.library import Library
from eca_bot.storage.stats import Stats
from eca_bot.web.catalog import Catalog
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.health import Health


@dataclass(frozen=True, slots=True)
class Guild:
    id: int
    name: str
    icon: str  # an address, or empty


@dataclass(frozen=True, slots=True)
class VoiceChannel:
    id: int
    name: str
    people: int  # without bots
    here: bool  # the bot is


@dataclass(frozen=True, slots=True)
class TextChannel:
    id: int
    name: str
    writable: bool
    embeds: bool  # it also may write those, as the card needs it


class Discord(Protocol):
    """Whatever cannot be done raises a UserError."""

    @property
    def connected(self) -> bool: ...

    def guilds(self) -> list[Guild]:
        """Those of the last connection while there is none, and none before the first."""
        ...

    def voice_channels(self, guild_id: int) -> list[VoiceChannel]:
        """In the order in which Discord shows them, like text_channels()."""
        ...

    def text_channels(self, guild_id: int) -> list[TextChannel]: ...

    async def join(self, guild_id: int, channel_id: int) -> None:
        """Play in this voice channel, also if somebody listens where the bot is now."""
        ...

    async def leave(self, guild_id: int) -> None:
        """Leave the voice channel, and do not come back by itself."""
        ...

    async def come(self, guild_id: int) -> bool:
        """If the bot is in no voice channel, join the only one with people in it, those in
        the AFK channel aside. Returns whether the bot is in one now."""
        ...

    def require_writable(self, guild_id: int, channel_id: int, *, embeds: bool) -> None:
        """Raise a UserError if the bot may not write in this text channel."""
        ...


@dataclass(frozen=True, slots=True)
class Parts:
    commands: Commands
    settings: Settings
    discord: Discord
    catalog: Catalog
    youtube: YouTube
    health: Health
    events: Events
    playlists: Playlists
    history: History
    library: Library
    favorites: Favorites
    blocks: Blocks
    stats: Stats
    recaps: Recaps
    lyrics: LyricsFinder
    picks: Picks


# Here and not in server.py, which imports the modules that need them.
PARTS = web.AppKey("parts", Parts)
BUILD = web.AppKey("build", str)  # tells one version of the panel from another; empty: none
