"""What the bot remembers of the music: /history, /stats and /playlist."""

import asyncio
import logging
from functools import partial
from time import time

import disnake
from disnake.ext import commands as ext

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.playlists import EMPTY, MAX_NAME, Playlist, Playlists
from eca_bot.core.settings import Settings
from eca_bot.discord_ui.adding import queue_songs
from eca_bot.discord_ui.card_manager import CardManager
from eca_bot.discord_ui.notices import Notices
from eca_bot.discord_ui.pages import (
    PAGE,
    added_text,
    history_embed,
    imported_text,
    played_text,
    playlist_embed,
    playlists_embed,
    stats_embed,
)
from eca_bot.discord_ui.pickers import TracksPage, TracksView
from eca_bot.discord_ui.replies import NO_MENTIONS, actor_of, answer, report_error
from eca_bot.discord_ui.settings_cog import SUGGESTIONS
from eca_bot.discord_ui.text import safe, title_of
from eca_bot.model import Track
from eca_bot.storage.history import History
from eca_bot.storage.playlists import folded
from eca_bot.storage.stats import Stats

logger = logging.getLogger(__name__)

SUGGEST_SECONDS = 2.0  # Discord waits for 3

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
        playlists: Playlists,
        cards: CardManager,
        notices: Notices,
    ) -> None:
        self._commands = commands
        self._settings = settings
        self._history = history
        self._stats = stats
        self._playlists = playlists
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
            default="",
            max_length=200,
            description="Şarkı adı veya sanatçı. Boş bırakırsan hepsini gösterir",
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
        add = partial(self._commands.add_track, inter.guild_id, track)
        added = await queue_songs(inter, self._commands, self._cards, "add_track", add)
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

    # --- Playlists ---

    async def _suggest_names(
        self, inter: disnake.ApplicationCommandInteraction, typed: str
    ) -> list[str]:
        """The names as they are: what is chosen comes back as the name of the list."""
        try:
            async with asyncio.timeout(SUGGEST_SECONDS):
                playlists = await self._playlists.all(inter.guild_id)
        except TimeoutError:
            logger.warning("the database is too slow to suggest playlists")
            return []
        wanted = folded(typed)
        names = [playlist.name for playlist in playlists]
        return [name for name in names if wanted in folded(name)][:SUGGESTIONS]

    _LIST_NAME = ext.Param(name="name", description="Listenin adı", autocomplete=_suggest_names)
    _NEW_NAME = ext.Param(name="name", description="Yeni listenin adı", max_length=MAX_NAME)

    @ext.slash_command(description="Çalma listeleri")
    async def playlist(self, inter: disnake.ApplicationCommandInteraction):
        await inter.response.defer()  # then the sub command goes on

    @playlist.sub_command(name="list", description="Bütün listeleri göster")
    async def playlist_list(self, inter: disnake.ApplicationCommandInteraction):
        playlists = await self._playlists.all(inter.guild_id)
        if not playlists:
            raise UserError("📭 Henüz hiç liste yok! `/playlist create` ile başlayabilirsin.")
        await answer(inter, embed=playlists_embed(playlists))

    @playlist.sub_command(name="create", description="Boş bir liste oluştur")
    async def playlist_create(
        self, inter: disnake.ApplicationCommandInteraction, name: str = _NEW_NAME
    ):
        name = await self._playlists.create(inter.guild_id, name, actor_of(inter))
        text = f"✅ **{safe(name, 200)}** listesi oluşturuldu! `/playlist add` ile şarkı ekle."
        await answer(inter, text)

    @playlist.sub_command(name="show", description="Listedeki şarkıları göster")
    async def playlist_show(
        self, inter: disnake.ApplicationCommandInteraction, name: str = _LIST_NAME
    ):
        opened = None

        async def load(number: int) -> TracksPage:
            nonlocal opened
            # YouTube is asked only once for a linked list. A saved one is read again: its places
            # are for /playlist remove, so they have to be right.
            if opened is None or opened[0].kind == "saved":
                opened = await self._songs_of(inter, name if opened is None else opened[0])
            playlist, tracks, cut = opened
            pages = -(-len(tracks) // PAGE)
            number = min(number, pages - 1)
            shown = tracks[number * PAGE : (number + 1) * PAGE]
            embed = playlist_embed(playlist, tracks, cut, number, pages)
            return TracksPage(embed, shown, number, pages)

        first = await load(0)
        await answer(inter, embed=first.embed, view=TracksView(inter, first, load, self._choose))

    async def _songs_of(
        self, inter: disnake.ApplicationCommandInteraction, name: str | Playlist
    ) -> tuple[Playlist, list[Track], bool]:
        """What Playlists.content() gives, with at least one song, or a UserError."""
        guild_id, actor = inter.guild_id, actor_of(inter)
        with self._commands.recorded("playlist_show", guild_id, actor, only_failure=True):
            playlist, tracks, cut = await self._playlists.content(guild_id, name)
            if not tracks:
                raise UserError(EMPTY)
            return playlist, tracks, cut

    @playlist.sub_command(name="play", description="Listedeki bütün şarkıları kuyruğa ekle")
    async def playlist_play(
        self, inter: disnake.ApplicationCommandInteraction, name: str = _LIST_NAME
    ):
        play = partial(self._playlists.play, inter.guild_id, name)
        played = await queue_songs(inter, self._commands, self._cards, "playlist_play", play)
        await answer(inter, played_text(played))

    @playlist.sub_command(name="add", description="Listeye bir şarkı ekle")
    async def playlist_add(
        self,
        inter: disnake.ApplicationCommandInteraction,
        name: str = _LIST_NAME,
        song: str = ext.Param(description="Şarkı adı, linki ya da kütüphanedeki dosyanın adı"),
    ):
        name, track = await self._playlists.add(inter.guild_id, name, song, actor_of(inter))
        await answer(inter, f"✅ **{title_of(track)}**, **{safe(name, 200)}** listesine eklendi!")

    @playlist.sub_command(name="remove", description="Listeden bir şarkı çıkar")
    async def playlist_remove(
        self,
        inter: disnake.ApplicationCommandInteraction,
        name: str = _LIST_NAME,
        position: int = ext.Param(
            ge=1, description="Şarkının sırası (/playlist show listesindeki numara)"
        ),
    ):
        name, track = await self._playlists.remove(inter.guild_id, name, position, actor_of(inter))
        text = f"🗑️ **{title_of(track)}**, **{safe(name, 200)}** listesinden çıkarıldı!"
        await answer(inter, text)

    @playlist.sub_command(
        name="link", description="YouTube listesi bağla: çalınca hep güncel hâli gelir"
    )
    async def playlist_link(
        self,
        inter: disnake.ApplicationCommandInteraction,
        name: str = _NEW_NAME,
        url: str = ext.Param(description="YouTube ya da YT Music'teki listenin veya albümün linki"),
    ):
        name = await self._playlists.link(inter.guild_id, name, url, actor_of(inter))
        text = f"🔗 **{safe(name, 200)}** bağlandı! Çalınca YouTube'daki güncel şarkılar gelir."
        await answer(inter, text)

    @playlist.sub_command(
        name="import", description="YouTube'daki bir listenin şarkılarını kayıtlı listeye kopyala"
    )
    async def playlist_import(
        self,
        inter: disnake.ApplicationCommandInteraction,
        name: str = ext.Param(
            description="Var olan ya da yeni bir listenin adı",
            max_length=MAX_NAME,
            autocomplete=_suggest_names,
        ),
        url: str = ext.Param(description="YouTube ya da YT Music'teki listenin veya albümün linki"),
    ):
        imported = await self._playlists.import_(inter.guild_id, name, url, actor_of(inter))
        await answer(inter, imported_text(imported))

    @playlist.sub_command(name="delete", description="Bir listeyi sil")
    async def playlist_delete(
        self, inter: disnake.ApplicationCommandInteraction, name: str = _LIST_NAME
    ):
        deleted = await self._playlists.delete(inter.guild_id, name, actor_of(inter))
        about = "bağlı liste" if deleted.count is None else f"{deleted.count} şarkı"
        await answer(inter, f"🗑️ **{safe(deleted.name, 200)}** listesi silindi ({about}).")
