import disnake
from disnake.ext import commands as ext

from eca_bot.discord_ui.panel import PanelDiscord
from eca_bot.web.interfaces import Guild


async def test_guilds_and_connection():
    flags = ext.CommandSyncFlags.none()
    bot = ext.InteractionBot(intents=disnake.Intents.none(), command_sync_flags=flags)
    ready = False
    panel = PanelDiscord(bot, lambda: ready)
    assert panel.guilds() == [] and not panel.connected

    ready = True
    for data in ({"id": "5", "name": "Ev", "icon": "abc"}, {"id": "6", "unavailable": True}):
        bot._connection._add_guild_from_data(data)
    home, unknown = panel.guilds()
    assert panel.connected
    assert (home.id, home.name) == (5, "Ev")
    assert home.icon.startswith("https://cdn.discordapp.com/icons/5/abc.")
    assert unknown == Guild(6, "6", "")  # Discord has not sent its name yet
    await bot.close()
