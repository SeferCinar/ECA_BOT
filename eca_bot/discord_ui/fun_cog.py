"""Favorites and lyrics: /favorites and /lyrics."""

import asyncio
import hashlib
import logging
from functools import partial

import disnake
from disnake.ext import commands as ext

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.favorites import NO_FAVORITES, NO_SHARED, Favorites
from eca_bot.core.lyrics import LyricsFinder
from eca_bot.core.texts import NOTHING_PLAYING
from eca_bot.core.tracks import public_key, raw_title
from eca_bot.discord_ui.adding import queue_songs
from eca_bot.discord_ui.card_manager import CardManager
from eca_bot.discord_ui.library_cog import SUGGEST_SECONDS
from eca_bot.discord_ui.notices import Notices
from eca_bot.discord_ui.pages import (
    PAGE,
    added_text,
    favorites_embed,
    lyrics_embed,
    lyrics_pages,
    played_text,
)
from eca_bot.discord_ui.pickers import FixedPagesView, TracksPage, TracksView
from eca_bot.discord_ui.replies import NO_MENTIONS, actor_of, answer, report_error
from eca_bot.discord_ui.settings_cog import SUGGESTIONS
from eca_bot.discord_ui.text import clip, title_of
from eca_bot.model import Track
from eca_bot.storage.marks import SHARED
from eca_bot.storage.playlists import folded

logger = logging.getLogger(__name__)

_MAX_CHOICE = 100  # characters, a limit of Discord

_WHOSE = ext.Param(
    default="own",
    choices={"benim": "own", "ortak": "shared"},
    description="Kimin favorileri (varsayılan: benim)",
)


class FunCog(
    ext.Cog, slash_command_attrs={"contexts": disnake.InteractionContextTypes(guild=True)}
):
    def __init__(
        self,
        commands: Commands,
        favorites: Favorites,
        lyrics: LyricsFinder,
        cards: CardManager,
        notices: Notices,
    ) -> None:
        self._commands = commands
        self._favorites = favorites
        self._lyrics = lyrics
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

    @ext.slash_command(description="Favori şarkılar")
    async def favorites(self, inter: disnake.ApplicationCommandInteraction):
        pass  # the sub commands answer: some of them only to the one who asked

    @favorites.sub_command(name="show", description="Favorileri yalnızca sana göster")
    async def favorites_show(
        self, inter: disnake.ApplicationCommandInteraction, whose: str = _WHOSE
    ):
        await inter.response.defer(ephemeral=True)
        owner_id = _owner(inter, whose)

        async def load(number: int) -> TracksPage:
            tracks = await self._favorites.tracks(inter.guild_id, owner_id)
            if not tracks:
                raise UserError(NO_SHARED if owner_id == SHARED else NO_FAVORITES)
            pages = -(-len(tracks) // PAGE)
            number = min(number, pages - 1)
            embed = favorites_embed(tracks, owner_id == SHARED, number, pages)
            shown = tracks[number * PAGE : (number + 1) * PAGE]
            return TracksPage(embed, shown, number, pages)

        first = await load(0)
        await answer(inter, embed=first.embed, view=TracksView(inter, first, load, self._choose))

    async def _choose(self, inter: disnake.MessageInteraction, track: Track) -> None:
        add = partial(self._commands.add_track, inter.guild_id, track)
        added = await queue_songs(inter, self._commands, self._cards, "add_track", add)
        await inter.followup.send(added_text(added), allowed_mentions=NO_MENTIONS)

    @favorites.sub_command(name="play", description="Bütün favorileri kuyruğa ekle")
    async def favorites_play(
        self, inter: disnake.ApplicationCommandInteraction, whose: str = _WHOSE
    ):
        await inter.response.defer()
        play = partial(self._favorites.play, inter.guild_id, _owner(inter, whose))
        played = await queue_songs(inter, self._commands, self._cards, "favorites_play", play)
        await answer(inter, played_text(played))

    async def _suggest_songs(
        self, inter: disnake.ApplicationCommandInteraction, typed: str
    ) -> list[disnake.OptionChoice]:
        try:
            async with asyncio.timeout(SUGGEST_SECONDS):
                tracks = await self._favorites.tracks(inter.guild_id, inter.author.id)
        except TimeoutError:
            logger.warning("the database is too slow to suggest favorites")
            return []
        wanted = folded(typed)
        names = [(_name(track), _choice(track)) for track in tracks]
        found = [
            disnake.OptionChoice(name, choice) for name, choice in names if wanted in folded(name)
        ]
        return found[:SUGGESTIONS]

    @favorites.sub_command(name="remove", description="Kendi favorilerinden bir şarkı çıkar")
    async def favorites_remove(
        self,
        inter: disnake.ApplicationCommandInteraction,
        song: str = ext.Param(
            description="Yazmaya başla ve önerilerden seç", autocomplete=_suggest_songs
        ),
    ):
        await inter.response.defer(ephemeral=True)
        owner_id = inter.author.id
        key = song
        # What was typed without choosing a suggestion can be the name of a song.
        for track in await self._favorites.tracks(inter.guild_id, owner_id):
            if song == _choice(track):
                key = track.key
                break
            if key == song and folded(song) in (folded(raw_title(track)), folded(_name(track))):
                key = track.key
        track = await self._favorites.remove(inter.guild_id, owner_id, key, actor_of(inter))
        await answer(inter, f"💔 **{title_of(track)}** favorilerinden çıkarıldı.")

    # --- Lyrics ---

    @ext.slash_command(description="Çalan şarkının ya da istediğin bir şarkının sözleri")
    async def lyrics(
        self,
        inter: disnake.ApplicationCommandInteraction,
        song: str = ext.Param(
            default="",
            max_length=200,
            description="Şarkı adı. Boş bırakırsan çalan şarkının sözleri gelir",
        ),
    ):
        await inter.response.defer()
        guild_id, actor = inter.guild_id, actor_of(inter)
        if song.strip():
            track = (await self._commands.search(song, actor, guild_id))[0]
        else:
            track = None
        with self._commands.recorded("lyrics", guild_id, actor, only_failure=True):
            if track is None:
                current = self._commands.player(guild_id).current
                if current is None:
                    raise UserError(NOTHING_PLAYING)
                track = current.track
            lyrics = await self._lyrics.of(track)
        texts = lyrics_pages(lyrics.text)
        pages = [
            lyrics_embed(track, text, lyrics.source, number, len(texts))
            for number, text in enumerate(texts)
        ]
        view = FixedPagesView(inter, pages) if len(pages) > 1 else None
        await answer(inter, embed=pages[0], view=view)


def _owner(inter: disnake.Interaction, whose: str) -> int:
    return SHARED if whose == "shared" else inter.author.id


def _name(track: Track) -> str:
    title, artist = raw_title(track), track.artist.strip()
    return clip(f"{title} · {artist}" if artist else title, _MAX_CHOICE)


def _choice(track: Track) -> str:
    """What Discord sends back for the song. The key of a file can be too long for that."""
    key = public_key(track.key)
    if len(key) <= _MAX_CHOICE:
        return key
    return "#" + hashlib.sha256(key.encode(errors="replace")).hexdigest()
