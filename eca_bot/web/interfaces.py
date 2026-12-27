"""What the web server uses of the rest of the bot."""

from dataclasses import dataclass
from typing import Protocol

from aiohttp import web

from eca_bot.core.commands import Commands
from eca_bot.core.settings import Settings
from eca_bot.web.catalog import Catalog
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.health import Health


@dataclass(frozen=True, slots=True)
class Guild:
    id: int
    name: str
    icon: str  # an address, or empty


class Discord(Protocol):
    @property
    def connected(self) -> bool: ...

    def guilds(self) -> list[Guild]:
        """Those of the last connection while there is none, and none before the first."""
        ...


@dataclass(frozen=True, slots=True)
class Parts:
    commands: Commands
    settings: Settings
    discord: Discord
    catalog: Catalog
    youtube: YouTube
    health: Health


# Here and not in server.py, which imports the modules that need them.
PARTS = web.AppKey("parts", Parts)
BUILD = web.AppKey("build", str)  # tells one version of the panel from another; empty: none
