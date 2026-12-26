"""What the bot remembers of the music: /history and /stats."""

from functools import partial
from time import time

import disnake
from disnake.ext import commands as ext

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.settings import Settings
from eca_bot.discord_ui.card_manager import CardManager
from eca_bot.discord_ui.channels import ensure_voice
from eca_bot.discord_ui.notices import Notices
from eca_bot.discord_ui.pages import PAGE, added_text, history_embed, stats_embed
from eca_bot.discord_ui.pickers import TracksPage, TracksView
from eca_bot.discord_ui.replies import NO_MENTIONS, actor_of, answer, report_error
from eca_bot.discord_ui.text import safe
from eca_bot.model import Track
from eca_bot.storage.history import History
from eca_bot.storage.stats import Stats

# How many days, and the title.
_PERIODS = {
    "week": (7, "📊 Son 7 gün"),
    "month": (30, "📊 Son 30 gün"),
    "all": (None, "📊 Tüm zamanlar"),
}


class LibraryCog(
    ext.Cog, slash_command_attrs={"contexts": disnake.InteractionContextTypes(guild=True)}
):
    def __init__(
        self,
        commands: Commands,
        settings: Settings,
        history: History,
        stats: Stats,
        cards: CardManager,
        notices: Notices,
    ) -> None:
        self._commands = commands
        self._settings = settings
        self._history = history
        self._stats = stats
        self._cards = cards
        self._notices = notices

    # Card and notices follow these commands as they do those of the MusicCog.

    async def cog_before_slash_command_invoke(
        self, inter: disnake.ApplicationCommandInteraction
    ) -> None:
        self._notices.use(inter.guild_id, inter.channel)

    async def cog_after_slash_command_invoke(
        self, inter: disnake.ApplicationCommandInteraction
    ) -> None:
        self._cards.offer(inter.guild_id, inter.channel)

    async def cog_slash_command_error(
        self, inter: disnake.ApplicationCommandInteraction, error: Exception
    ) -> None:
        await report_error(inter, error)

    @ext.slash_command(description="Çalınan şarkıları göster ve istediğini tekrar ekle")
    async def history(
        self,
        inter: disnake.ApplicationCommandInteraction,
        query: str = ext.Param(
            default="", description="Şarkı adı veya sanatçı. Boş bırakırsan hepsini gösterir"
        ),
    ):
        await inter.response.defer()
        query = query.strip()
        load = partial(self._history_page, inter.guild_id, query)
        first = await load(0)
        if not first.tracks:
            if query:
                raise UserError(f"🔍 Geçmişte bulunamadı: {safe(query, 200)}")
            raise UserError("📭 Henüz hiçbir şarkı çalınmadı!")
        view = TracksView(inter, first, load, self._choose)
        await answer(inter, embed=first.embed, view=view)

    async def _history_page(self, guild_id: int, query: str, number: int) -> TracksPage:
        songs, pages = await self._history.page(guild_id, query, number, PAGE)
        number = min(number, pages - 1)
        embed = history_embed(songs, query, number, pages)
        return TracksPage(embed, [heard.track for heard in songs], number, pages)

    async def _choose(self, inter: disnake.MessageInteraction, track: Track) -> None:
        actor = actor_of(inter)
        with self._commands.recorded("add_track", inter.guild_id, actor, only_failure=True):
            await ensure_voice(inter, self._commands)
            self._cards.use(inter.guild_id, inter.channel)
        added = await self._commands.add_track(inter.guild_id, track, actor)
        await inter.followup.send(added_text(added), allowed_mentions=NO_MENTIONS)

    @ext.slash_command(
        description="Dinleme istatistikleri: en çok çalınanlar, en çok şarkı açanlar…"
    )
    async def stats(
        self,
        inter: disnake.ApplicationCommandInteraction,
        period: str = ext.Param(
            default="week",
            choices={"son 7 gün": "week", "son 30 gün": "month", "tüm zamanlar": "all"},
            description="Dönem (varsayılan: son 7 gün)",
        ),
    ):
        await inter.response.defer()
        days, title = _PERIODS[period]
        now = time()
        since = 0 if days is None else now - days * 86400
        timezone = self._settings.get(inter.guild_id, "timezone")
        summary = await self._stats.summary(inter.guild_id, since, now, timezone)
        await answer(inter, embed=stats_embed(summary, title))
