"""Playlists: saved ones, whose songs the bot keeps, and linked ones, which YouTube keeps."""

import asyncio
from contextlib import AbstractContextManager
from dataclasses import dataclass

from eca_bot.core.commands import COLLECTION_LIMIT, Added, Commands
from eca_bot.core.errors import UserError
from eca_bot.core.redact import redact
from eca_bot.model import Actor, Track
from eca_bot.storage.library import KEY_PREFIX, Library
from eca_bot.storage.playlists import Playlist, PlaylistStore, folded
from eca_bot.youtube import links
from eca_bot.youtube.client import YouTube

LIMIT = COLLECTION_LIMIT  # songs of one list
MAX_NAME = 60

_BAD_NAME = f"❌ Liste adı 1-{MAX_NAME} karakter olmalı!"
_TAKEN = "❌ Bu adda bir liste zaten var!"
_UNKNOWN = "🔍 Bu adda bir liste yok! Var olanları `/playlist list` gösterir."
EMPTY = "📭 Bu liste boş! `/playlist add` ya da `/playlist import` ile şarkı ekleyebilirsin."
_FULL = f"❌ Bu liste dolu, bir listede en fazla {LIMIT} şarkı olabilir!"
_KNOWN = "❌ Bu şarkı zaten listede!"
_ONE_SONG = "❌ `add` tek şarkı ekler. Bütün bir listeyi `/playlist import` ile aktarabilirsin."
_FILES_GONE = "📁 Bu listedeki şarkıların dosyaları artık kütüphanede yok."
_NO_LIST_LINK = (
    "❌ Bu bir liste ya da albüm linki değil! Listenin kendi linkini yapıştır, örnek: "
    "`https://music.youtube.com/playlist?list=...`"
)
_MIX = (
    "📻 Radyo ve mix linkleri bağlanamaz, içerikleri her seferinde değişir. "
    "Şu anki şarkılarını `/playlist import` ile alabilirsin."
)
_NOTHING_THERE = "📭 Bu linkte çalınabilecek şarkı yok!"
_LINKED = (
    "🔗 Bu bağlı bir liste, şarkıları YouTube'dan gelir ve burada değiştirilemez. "
    "Düzenleyebileceğin bir kopya için `/playlist import` ile başka bir ada aktar: <{}>"
)

# How the log calls each change.
_CHANGES = {
    "create": "Liste oluşturuldu",
    "link": "Liste bağlandı",
    "import": "Listeye aktarıldı",
    "add": "Listeye eklendi",
    "remove": "Listeden çıkarıldı",
    "delete": "Liste silindi",
}


@dataclass(frozen=True, slots=True)
class Imported:
    count: int  # of the songs that are new in the list
    repeated: int  # songs left out because the list has them
    cut: bool  # there were more than fit


@dataclass(frozen=True, slots=True)
class Played:
    added: Added
    missing: int  # local songs left out because their files are gone
    cut: bool  # the linked list has more songs than are taken


class Playlists:
    """What users can do with the lists of their server. Nobody owns one.

    Every change sends one event: that it was made, or else that of the refused command.
    """

    def __init__(
        self, commands: Commands, store: PlaylistStore, youtube: YouTube, library: Library
    ) -> None:
        self._commands = commands
        self._store = store
        self._youtube = youtube
        self._library = library

    async def all(self, guild_id: int) -> list[Playlist]:
        """By name. Never asks YouTube."""
        return await self._store.all(guild_id)

    async def tracks(self, guild_id: int, name: str) -> tuple[Playlist, list[Track]]:
        """The songs, perhaps none; those of a linked list as YouTube has them now.

        Sends no event and lets a YouTubeError through: see Commands.recorded().
        """
        playlist, tracks, _ = await self._content(guild_id, name)
        return playlist, tracks

    async def create(self, guild_id: int, name: str, actor: Actor) -> None:
        with self._checking("create", guild_id, actor):
            name = _new_name(name)
            if not await self._store.create(guild_id, name):
                raise UserError(_TAKEN)
            self._tell("create", guild_id, name, actor, 0)

    async def link(self, guild_id: int, name: str, url: str, actor: Actor) -> None:
        """Make a list that has the songs `url` has whenever it is used. It is tried now."""
        with self._checking("link", guild_id, actor):
            name, list_id = _new_name(name), _list_id(url)
            if list_id.startswith("RD") and not list_id.startswith("RDCLAK"):
                raise UserError(_MIX)
            if await self._store.find(guild_id, name) is not None:
                raise UserError(_TAKEN)
            tracks, _ = await self._fetch(list_id)
            if not await self._store.create(guild_id, name, _address(list_id)):
                raise UserError(_TAKEN)
            self._tell("link", guild_id, name, actor, len(tracks))

    async def import_(self, guild_id: int, name: str, url: str, actor: Actor) -> Imported:
        """Copy the songs of `url` to the end of a saved list, which is made if it is missing."""
        with self._checking("import", guild_id, actor):
            name, list_id = _new_name(name), _list_id(url)
            if (found := await self._store.find(guild_id, name)) is not None:
                _require_room(found)
            tracks, longer = await self._fetch(list_id)
            done = await self._store.append(guild_id, name, tracks, LIMIT, create=True)
            _require_saved(done.playlist)
            if done.cut and not done.added:
                raise UserError(_FULL)
            self._tell("import", guild_id, done.playlist.name, actor, len(done.added))
            return Imported(len(done.added), done.repeated, done.cut or longer)

    async def add(self, guild_id: int, name: str, text: str, actor: Actor) -> Track:
        """Put the song that `text` stands for at the end: a link, a file or the first result."""
        with self._checking("add", guild_id, actor):
            if isinstance(links.parse(text), links.Collection):
                raise UserError(_ONE_SONG)
            _require_room(await self._store.find(guild_id, name))
            _, tracks = await self._commands.find(text)
            # Anything can have happened to the list meanwhile.
            done = await self._store.append(guild_id, name, tracks[:1], LIMIT)
            playlist = _require_saved(done.playlist if done is not None else None)
            if not done.added:
                raise UserError(_FULL if done.cut else _KNOWN)
            self._tell("add", guild_id, playlist.name, actor, 1, tracks[0])
            return tracks[0]

    async def remove(self, guild_id: int, name: str, position: int, actor: Actor) -> Track:
        """Take out the song at `position`, from 1."""
        with self._checking("remove", guild_id, actor):
            found, track = await self._store.remove(guild_id, name, position) or (None, None)
            playlist = _require_saved(found)
            if not playlist.count:
                raise UserError(EMPTY)
            if track is None:
                raise UserError(f"❌ Geçersiz sıra! 1-{playlist.count} arasında olmalı.")
            self._tell("remove", guild_id, playlist.name, actor, 1, track)
            return track

    async def play(self, guild_id: int, name: str, actor: Actor) -> Played:
        """Queue all songs of the list."""
        with self._checking("play", guild_id, actor):
            playlist, tracks, cut = await self._content(guild_id, name)
            if not tracks:
                raise UserError(EMPTY)
            there = await asyncio.to_thread(self._without_missing_files, tracks)
            if not there:
                raise UserError(_FILES_GONE)
        added = await self._commands.add_tracks(
            guild_id, there, actor, title=playlist.name, action="playlist_play"
        )
        return Played(added, len(tracks) - len(there), cut)

    async def delete(self, guild_id: int, name: str, actor: Actor) -> Playlist:
        """Gives the list as it was."""
        with self._checking("delete", guild_id, actor):
            playlist = await self._store.delete(guild_id, name)
            if playlist is None:
                raise UserError(_UNKNOWN)
            self._tell("delete", guild_id, playlist.name, actor, playlist.count)
            return playlist

    async def _content(self, guild_id: int, name: str) -> tuple[Playlist, list[Track], bool]:
        """The list, its songs and whether there are more than that."""
        found = await self._store.tracks(guild_id, name)
        if found is None:
            raise UserError(_UNKNOWN)
        playlist, tracks = found
        if playlist.kind == "saved":
            return playlist, tracks, False
        return playlist, *await self._fetch(_list_id(playlist.ref))

    async def _fetch(self, list_id: str) -> tuple[list[Track], bool]:
        """The first songs YouTube has there, at least one, and whether there are more."""
        _, tracks = await self._youtube.collection(list_id, LIMIT + 1)
        if not tracks:
            raise UserError(_NOTHING_THERE)
        return tracks[:LIMIT], len(tracks) > LIMIT

    def _without_missing_files(self, tracks: list[Track]) -> list[Track]:
        """Reads the music folder, so not for the event loop."""
        return [
            track
            for track in tracks
            if not track.key.startswith(KEY_PREFIX) or self._library.path(track) is not None
        ]

    def _checking(self, action: str, guild_id: int, actor: Actor) -> AbstractContextManager[None]:
        """Only a failure sends the event of the command: all else is told by what follows."""
        return self._commands.recorded(f"playlist_{action}", guild_id, actor, only_failure=True)

    def _tell(
        self,
        change: str,
        guild_id: int,
        name: str,
        actor: Actor,
        count: int | None,
        track: Track | None = None,
    ) -> None:
        """`count` is that of the songs added, removed or deleted with the list."""
        message = f"📃 {_CHANGES[change]}: {name}"
        if track is not None:
            message += f": {track.title}"
        elif count is not None:
            message += f", {count} şarkı"
        self._commands.bus.emit(
            "playlist_changed",
            redact(f"{message} ({actor.requester.name})"),
            guild_id=guild_id,
            change=change,
            playlist=name,
            count=count,
            via=actor.via,
            user_id=actor.requester.id,
            user_name=actor.requester.name,
        )


def _new_name(name: str) -> str:
    """`name` as a list can be called, or a UserError."""
    name = " ".join(name.split())
    # Some characters show nothing at all, and some are nothing without another one.
    if len(name) > MAX_NAME or not any(map(str.isprintable, folded(name))):
        raise UserError(_BAD_NAME)
    return name


def _require_saved(playlist: Playlist | None) -> Playlist:
    if playlist is None:
        raise UserError(_UNKNOWN)
    if playlist.kind == "linked":
        raise UserError(_LINKED.format(playlist.ref))
    return playlist


def _require_room(playlist: Playlist | None) -> None:
    if _require_saved(playlist).count >= LIMIT:
        raise UserError(_FULL)


def _list_id(url: str) -> str:
    match links.parse(url):
        case links.Collection(list_id):
            return list_id.removeprefix("VL")  # the page of a list has this in front of its id
    raise UserError(_NO_LIST_LINK)


def _address(list_id: str) -> str:
    """The one address that is stored for a list or album, however it was pasted."""
    if list_id.startswith("MPRE"):
        return f"https://music.youtube.com/browse/{list_id}"
    return f"https://www.youtube.com/playlist?list={list_id}"
