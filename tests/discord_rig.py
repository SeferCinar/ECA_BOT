"""A guild with a text channel, two voice channels and real Commands and Player behind the cog."""

import asyncio
from functools import partial
from pathlib import Path
from types import SimpleNamespace

from discord_fakes import (
    GUILD,
    FakeGuild,
    FakeInteraction,
    FakeMember,
    FakeTextChannel,
    FakeVoiceChannel,
)
from disnake.ext import commands as ext
from disnake.ext.commands.params import call_param_func
from fakes import FakeLibrary, MemoryStore, Rig, settle
from test_commands import FakeYouTube

from eca_bot.core.blocks import Blocks
from eca_bot.core.commands import Commands
from eca_bot.core.favorites import Favorites
from eca_bot.core.playlists import Playlists
from eca_bot.core.recaps import Recaps
from eca_bot.core.settings import Settings
from eca_bot.core.suggestions import Suggestions
from eca_bot.discord_ui import channels
from eca_bot.discord_ui.cog import MusicCog
from eca_bot.discord_ui.fun_cog import FunCog
from eca_bot.discord_ui.library_cog import LibraryCog
from eca_bot.discord_ui.settings_cog import SettingsCog
from eca_bot.storage.db import Database
from eca_bot.storage.events import Stored
from eca_bot.storage.history import History
from eca_bot.storage.marks import MarkStore
from eca_bot.storage.playlists import PlaylistStore


class FakeLog:
    def __init__(self):
        self.events = []

    async def page(self, guild_id, *, limit):
        return [Stored(1, event) for event in self.events[:limit]]


class DiscordRig(Rig):
    def __init__(self):
        super().__init__()
        self.youtube = self.player._loads._resolver = self.resolver = FakeYouTube()
        self.store = MemoryStore()
        self.library = FakeLibrary()
        self.settings = Settings(self.store, self.bus)
        self.commands = Commands(
            self.youtube, self.bus, lambda guild_id: self.player, self.settings, self.library, None
        )
        self.commands.player(GUILD)
        self.guild = FakeGuild()
        self.voice = FakeVoiceChannel(self.guild)
        self.other_voice = FakeVoiceChannel(self.guild, "Oyun", 71)
        self.text = FakeTextChannel(80, self.guild)
        channels._unusable.clear()  # the ids are the same in every test
        channels._are_bots.clear()
        self.ali = FakeMember(self.guild, 1, "Ali").enter(self.voice)
        self.veli = FakeMember(self.guild, 7, "Veli")
        self.log = FakeLog()
        self.db = None  # see with_marks()
        self.views = []
        self.inters = []
        self.bot = SimpleNamespace(
            guilds=[self.guild],
            add_view=self.views.append,
            get_guild={GUILD: self.guild}.get,
            all_slash_commands={},
        )
        self.favorites = Favorites(self.commands, None, self.library)
        self.lists = Playlists(self.commands, None, self.youtube, self.library)
        self.suggestions = Suggestions(self.favorites, None, self.lists, self.library)
        self.cog = MusicCog(
            self.bot,
            self.commands,
            self.settings,
            self.log,
            self.favorites,
            self.lists,
            self.suggestions,
        )
        self.health = SimpleNamespace(problem=None, since=None)
        self.recaps = Recaps(self.commands, None, self.settings, None, None, lambda: [GUILD])
        self.settings_cog = SettingsCog(self.commands, self.settings, self.health, self.recaps)
        self.library_cog = LibraryCog(
            self.commands, self.settings, None, None, None, self.cog.cards, self.cog.notices
        )
        self.fun_cog = FunCog(self.commands, self.favorites, None, self.cog.cards, self.cog.notices)
        for cog in (self.cog, self.library_cog, self.settings_cog, self.fun_cog):
            self.bot.all_slash_commands |= {c.name: c for c in cog.get_slash_commands()}

    def inter(self, author=None, channel=None, **options):
        self.inters.append(FakeInteraction(author or self.ali, channel or self.text, **options))
        return self.inters[-1]

    async def run(self, name, author=None, channel=None, inter=None, **args):
        """Use a slash command the way disnake does."""
        inter = inter or self.inter(author, channel)
        cogs = (self.cog, self.library_cog, self.fun_cog)
        cog = next(cog for cog in cogs if hasattr(cog, name))
        await cog.cog_before_slash_command_invoke(inter)
        try:
            await getattr(cog, name).callback(cog, inter, **args)
        except Exception as error:
            await cog.cog_slash_command_error(inter, ext.CommandInvokeError(error))
        await cog.cog_after_slash_command_invoke(inter)
        await settle()
        return inter

    async def configure(self, sub_command, /, inter=None, **options):
        """Use a sub command of /settings the way disnake does, with the defaults of options."""
        cog, inter = self.settings_cog, inter or self.inter()
        try:
            await cog.settings.callback(cog, inter)
            await call_param_func(getattr(cog, sub_command).callback, inter, cog, **options)
        except Exception as error:
            await cog.cog_slash_command_error(inter, ext.CommandInvokeError(error))
        await settle()
        return inter

    async def press(self, view, button, author=None):
        """Press a button by its number the way disnake does."""
        inter = self.inter(author, component=True)
        await view._scheduled_task(view.children[button], inter)
        await settle()
        return inter

    async def choose(self, view, menu, choice, author=None):
        """Choose from a menu by its number, an option by its number or value."""
        item, inter = view.children[menu], self.inter(author, component=True)
        inter.values = [item.options[choice].value if isinstance(choice, int) else choice]
        await view._scheduled_task(item, inter)
        await settle()
        return inter

    async def with_marks(self):
        """Give favorites, blocks, lists and history a database, which close() closes."""
        self.db = await Database.open(Path(":memory:"))
        marks = MarkStore(self.db)
        self.favorites._store = marks
        self.lists._store = PlaylistStore(self.db)
        self.suggestions._history = History(self.db)
        self.blocks = self.commands._blocks = Blocks(marks)
        self.player.is_blocked = partial(self.blocks.has, GUILD)

    async def favorite(self, sub_command, /, author=None, **options):
        """Use a sub command of /favorites the way disnake does, with the defaults of options."""
        cog, inter = self.fun_cog, self.inter(author)
        await cog.cog_before_slash_command_invoke(inter)
        try:
            await cog.favorites.callback(cog, inter)
            child = cog.favorites.children[sub_command]
            await call_param_func(child.callback, inter, cog, **options)
        except Exception as error:
            await cog.cog_slash_command_error(inter, ext.CommandInvokeError(error))
        await cog.cog_after_slash_command_invoke(inter)
        await settle()
        return inter

    async def close(self):
        await self.cog.close()
        self.cog.cog_unload()
        await self.commands.close()
        await self.player.detach()
        if self.db is not None:
            await self.db.close()
        await settle()


async def until(condition, timeout=3.0):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.002)


__all__ = ["GUILD", "DiscordRig", "until"]
