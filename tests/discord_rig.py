"""A guild with a text channel, two voice channels and real Commands and Player behind the cog."""

import asyncio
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
from fakes import MemoryStore, Rig, settle
from test_commands import FakeYouTube

from eca_bot.core.commands import Commands
from eca_bot.core.settings import Settings
from eca_bot.discord_ui.cog import MusicCog


class FakeRecorder:
    def __init__(self):
        self.events = []

    async def recent_events(self, guild_id, limit=15, min_level="info"):
        return self.events[:limit]


class DiscordRig(Rig):
    def __init__(self):
        super().__init__()
        self.youtube = self.player._loads._resolver = self.resolver = FakeYouTube()
        self.store = MemoryStore()
        self.settings = Settings(self.store, self.bus)
        self.commands = Commands(
            self.youtube, self.bus, lambda guild_id: self.player, self.settings
        )
        self.commands.player(GUILD)
        self.guild = FakeGuild()
        self.voice = FakeVoiceChannel(self.guild)
        self.other_voice = FakeVoiceChannel(self.guild, "Oyun", 71)
        self.text = FakeTextChannel()
        self.ali = FakeMember(self.guild, 1, "Ali").enter(self.voice)
        self.veli = FakeMember(self.guild, 7, "Veli")
        self.recorder = FakeRecorder()
        self.views = []
        self.inters = []
        self.cog = MusicCog(
            SimpleNamespace(add_view=self.views.append), self.commands, self.recorder
        )

    def inter(self, author=None, channel=None, **options):
        self.inters.append(FakeInteraction(author or self.ali, channel or self.text, **options))
        return self.inters[-1]

    async def run(self, name, author=None, channel=None, inter=None, **args):
        """Use a slash command the way disnake does."""
        inter = inter or self.inter(author, channel)
        await self.cog.cog_before_slash_command_invoke(inter)
        try:
            await getattr(self.cog, name).callback(self.cog, inter, **args)
        except Exception as error:
            await self.cog.cog_slash_command_error(inter, ext.CommandInvokeError(error))
        await settle()
        return inter

    async def press(self, view, button, author=None):
        """Press a button by its number the way disnake does."""
        inter = self.inter(author, component=True)
        await view._scheduled_task(view.children[button], inter)
        await settle()
        return inter

    async def close(self):
        await self.cog.close()
        self.cog.cog_unload()
        await self.commands.close()
        await self.player.detach()
        await settle()


async def until(condition, timeout=3.0):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.002)


__all__ = ["GUILD", "DiscordRig", "until"]
