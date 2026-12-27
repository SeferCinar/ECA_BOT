"""Playlists: saved ones, whose songs the bot keeps, and linked ones, which YouTube keeps."""

import asyncio
import logging
from contextlib import AbstractContextManager
from dataclasses import dataclass

from eca_bot.core.commands import COLLECTION_LIMIT, Added, Commands
from eca_bot.core.errors import UserError
from eca_bot.core.plain import storable
from eca_bot.core.redact import redact
from eca_bot.core.texts import without_unseen
from eca_bot.core.tracks import raw_title
from eca_bot.model import Actor, Track
from eca_bot.storage.library import KEY_PREFIX, Library
from eca_bot.storage.playlists import Playlist, PlaylistStore, folded
from eca_bot.youtube import links
from eca_bot.youtube.client import YouTube

logger = logging.getLogger(__name__)

LIMIT = COLLECTION_LIMIT  # songs of one list
MAX_NAME = 60

# Discord and the panel both show these, so they name no command.
_BAD_NAME = f"❌ Liste adı 1-{MAX_NAME} karakter olmalı!"
_TAKEN = "❌ Bu adda bir liste zaten var!"
_UNKNOWN = "🔍 Bu adda bir liste yok!"
EMPTY = "📭 Bu liste boş! Önce şarkı ekle ya da bir YouTube listesi aktar."
_FULL = f"❌ Bu liste dolu, bir listede en fazla {LIMIT} şarkı olabilir!"
_KNOWN = "❌ Bu şarkı zaten listede!"
_NOT_IN_LIST = "❌ Bu şarkı artık listede değil!"
_NO_PLACE = "❌ Önüne taşınacak şarkı artık listede değil!"
_ONE_SONG = "❌ Böyle yalnızca tek şarkı eklenir! Bütün bir liste için şarkılarını aktar."
_FILES_GONE = "📁 Bu listedeki şarkıların dosyaları artık kütüphanede yok."
_NO_LIST_LINK = (
    "❌ Bu bir liste ya da albüm linki değil! Listenin kendi linkini yapıştır, örnek: "
    "`https://music.youtube.com/playlist?list=...`"
)
_MIX = (
    "📻 Radyo ve mix linkleri bağlanamaz, içerikleri her seferinde değişir. "
    "Şu anki şarkılarını kayıtlı bir listeye aktarabilirsin."
)
_NOTHING_THERE = "📭 Bu linkte çalınabilecek şarkı yok!"
_LINKED = (
    "🔗 Bu bağlı bir liste, şarkıları YouTube'dan gelir ve burada değiştirilemez. "
    "Düzenleyebileceğin bir kopya için bu linki başka bir ada aktar: <{}>"
)

# How the log calls each change.
_CHANGES = {
    "create": "Liste oluşturuldu",
    "link": "Liste bağlandı",
    "import": "Listeye aktarıldı",
    "add": "Listeye eklendi",
    "remove": "Listeden çıkarıldı",
    "move": "Listede taşındı",
    "rename": "Liste yeniden adlandırıldı",
    "delete": "Liste silindi",
}


@dataclass(frozen=True, slots=True)
class Imported:
    name: str  # of the list, as it is stored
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

    Every change sends one event: that it was made, or else that of the refused command. A `key`
    is that of a song as everybody may see it, see public_key().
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
        """The first two of what content() gives."""
        playlist, tracks, _ = await self.content(guild_id, name)
        return playlist, tracks

    async def content(
        self, guild_id: int, name: str | Playlist
    ) -> tuple[Playlist, list[Track], bool]:
        """The list, its songs, perhaps none, and whether it has more than these. A Playlist that
        was given before is found even if it has another name by now.

        Those of a linked list are the ones YouTube has now. Sends no event and lets a
        YouTubeError through: see Commands.recorded().
        """
        found = await self._store.tracks(guild_id, name)
        if found is None:
            raise UserError(_UNKNOWN)
        playlist, tracks = found
        if playlist.kind == "saved":
            return playlist, tracks, False
        return playlist, *await self._fetch(_list_id(playlist.ref))

    # Those that change a list give its name as it is stored, which can differ from the typed one.

    async def create(self, guild_id: int, name: str, actor: Actor) -> str:
        with self._checking("create", guild_id, actor):
            name = _new_name(name)
            if not await self._store.create(guild_id, name):
                raise UserError(_TAKEN)
            self._tell("create", guild_id, name, actor, 0)
            return name

    async def link(self, guild_id: int, name: str, url: str, actor: Actor) -> str:
        """Make a list that has the songs `url` has whenever it is used. It is tried now."""
        with self._checking("link", guild_id, actor):
            name, list_id = _new_name(name), _list_id(url)
            if list_id.startswith("RD") and not list_id.startswith("RDCLAK"):
                raise UserError(_MIX)
            if await self._store.find(guild_id, name) is not None:
                raise UserError(_TAKEN)
            tracks, _ = await self._fetch(list_id)
            if not await self._store.create(guild_id, name, list_address(list_id)):
                raise UserError(_TAKEN)
            self._tell("link", guild_id, name, actor, len(tracks))
            return name

    async def import_(self, guild_id: int, name: str, url: str, actor: Actor) -> Imported:
        """Copy the songs of `url` to the end of a saved list, which is made if it is missing."""
        with self._checking("import", guild_id, actor):
            name, list_id = _new_name(name), _list_id(url)
            if (found := await self._store.find(guild_id, name)) is not None:
                _require_room(found)
            tracks, longer = await self._fetch(list_id)
            done = await self._store.append(guild_id, found or name, tracks, LIMIT, create=True)
            name = _require_saved(done.playlist).name
            if done.cut and not done.added:
                raise UserError(_FULL)
            self._tell("import", guild_id, name, actor, len(done.added))
            return Imported(name, len(done.added), done.repeated, done.cut or longer)

    async def add(
        self, guild_id: int, name: str, text: str, actor: Actor, *, create: bool = False
    ) -> tuple[str, Track]:
        """Put the song that `text` stands for at the end: a link, a file or the first result.

        With `create`, the list is made for it, and only if there is a song.
        """
        with self._checking("add", guild_id, actor):
            if isinstance(links.parse(text), links.Collection):
                raise UserError(_ONE_SONG)
            found = await self._store.find(guild_id, _new_name(name) if create else name)
            if create and found is not None:
                raise UserError(_TAKEN)
            playlist = name if create else _require_room(found)
            _, tracks = await self._commands.find(text)
            # Anything can have happened to the list meanwhile.
            return await self._append(guild_id, playlist, tracks[0], actor, create), tracks[0]

    async def add_track(
        self, guild_id: int, name: str, track: Track, actor: Actor, *, create: bool = False
    ) -> str:
        """Like add(), for a song that is known already: its address is not checked."""
        with self._checking("add", guild_id, actor):
            return await self._append(guild_id, name, track, actor, create)

    async def _append(
        self, guild_id: int, name: str | Playlist, track: Track, actor: Actor, create: bool
    ) -> str:
        if create:
            name = _new_name(name)
        # In one transaction, so that there is never a new list without its song.
        done = await self._store.append(
            guild_id, name, [track], LIMIT, create=create, only_new=create
        )
        if create and done is None:
            raise UserError(_TAKEN)
        playlist = _require_saved(done.playlist if done is not None else None)
        if not done.added:
            raise UserError(_FULL if done.cut else _KNOWN)
        self._tell("add", guild_id, playlist.name, actor, 1, track)
        return playlist.name

    async def remove(
        self, guild_id: int, name: str, position: int, actor: Actor
    ) -> tuple[str, Track]:
        """Take out the song at `position`, from 1."""
        with self._checking("remove", guild_id, actor):
            found, track = await self._store.remove(guild_id, name, position) or (None, None)
            playlist = _require_saved(found)
            if not playlist.count:
                raise UserError(EMPTY)
            if track is None:
                raise UserError(f"❌ Geçersiz sıra! 1-{playlist.count} arasında olmalı.")
            self._tell("remove", guild_id, playlist.name, actor, 1, track)
            return playlist.name, track

    async def remove_key(
        self, guild_id: int, name: str, key: str, actor: Actor
    ) -> tuple[str, Track]:
        """Take out this song, wherever in the list it is by now."""
        with self._checking("remove", guild_id, actor):
            found, track = await self._store.remove_key(guild_id, name, key) or (None, None)
            playlist = _require_saved(found)
            if track is None:
                raise UserError(_NOT_IN_LIST)
            self._tell("remove", guild_id, playlist.name, actor, 1, track)
            return playlist.name, track

    async def move(
        self, guild_id: int, name: str, key: str, before: str | None, actor: Actor
    ) -> None:
        """Put a song in front of another one, or at the end if `before` is None. Tells nothing if
        it is there already."""
        with self._checking("move", guild_id, actor):
            done = await self._store.move(guild_id, name, key, before)
            playlist = _require_saved(done.playlist if done is not None else None)
            if done.track is None:
                raise UserError(_NOT_IN_LIST)
            if not done.has_before:
                raise UserError(_NO_PLACE)
            if done.changed:
                self._tell("move", guild_id, playlist.name, actor, 1, done.track)

    async def rename(self, guild_id: int, name: str, new_name: str, actor: Actor) -> str:
        """Also for a linked list, and if only the spelling of the name changes."""
        with self._checking("rename", guild_id, actor):
            new_name = _new_name(new_name)
            found, renamed = await self._store.rename(guild_id, name, new_name) or (None, False)
            if found is None:
                raise UserError(_UNKNOWN)
            if not renamed:
                raise UserError(_TAKEN)
            if found.name != new_name:
                self._tell("rename", guild_id, new_name, actor, None, old_name=found.name)
            return new_name

    async def play(self, guild_id: int, name: str, actor: Actor) -> Played:
        """Queue all songs of the list."""
        missing, cut = 0, False

        async def fetch() -> tuple[str, list[Track]]:
            nonlocal missing, cut
            playlist, tracks, cut = await self.content(guild_id, name)
            if not tracks:
                raise UserError(EMPTY)
            there = await asyncio.to_thread(self._without_missing_files, tracks)
            if not there:
                raise UserError(_FILES_GONE)
            missing = len(tracks) - len(there)
            return playlist.name, there

        added = await self._commands.add_tracks(guild_id, fetch, actor, action="playlist_play")
        return Played(added, missing, cut)

    async def delete(self, guild_id: int, name: str, actor: Actor) -> Playlist:
        """Gives the list as it was."""
        with self._checking("delete", guild_id, actor):
            playlist = await self._store.delete(guild_id, name)
            if playlist is None:
                raise UserError(_UNKNOWN)
            self._tell("delete", guild_id, playlist.name, actor, playlist.count)
            return playlist

    async def _fetch(self, list_id: str) -> tuple[list[Track], bool]:
        """The first songs YouTube has there, at least one, and whether there are more."""
        _, tracks = await self._youtube.collection(list_id, LIMIT + 1)
        if not tracks:
            raise UserError(_NOTHING_THERE)
        return tracks[:LIMIT], len(tracks) > LIMIT

    def _without_missing_files(self, tracks: list[Track]) -> list[Track]:
        """Reads the music folder, so not for the event loop."""
        try:
            files = self._library.paths(tracks)
        except OSError as error:  # then none is known to be missing
            logger.warning("could not look for the songs of a playlist: %s", error)
            return tracks
        return [
            track for track in tracks if not track.key.startswith(KEY_PREFIX) or track.key in files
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
        old_name: str | None = None,
    ) -> None:
        """`count` is that of the songs added, removed, moved or deleted with the list."""
        message = f"📃 {_CHANGES[change]}: {name}"
        if track is not None:
            message += f": {raw_title(track)}"
        elif old_name is not None:
            message += f", eski adı: {old_name}"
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
            **({"old_name": old_name} if old_name is not None else {}),
        )


def _new_name(name: str) -> str:
    """`name` as a list can be called, or a UserError."""
    name = " ".join(without_unseen(storable(name), keep_looks=True).split())
    # An accent alone, for example, leaves nothing to compare.
    if len(name) > MAX_NAME or not any(map(str.isprintable, folded(name))):
        raise UserError(_BAD_NAME)
    return name


def _require_saved(playlist: Playlist | None) -> Playlist:
    if playlist is None:
        raise UserError(_UNKNOWN)
    if playlist.kind == "linked":
        raise UserError(_LINKED.format(playlist.ref))
    return playlist


def _require_room(playlist: Playlist | None) -> Playlist:
    if _require_saved(playlist).count >= LIMIT:
        raise UserError(_FULL)
    return playlist


def _list_id(url: str) -> str:
    match links.parse(url):
        case links.Collection(list_id):
            return list_id.removeprefix("VL")  # the page of a list has this in front of its id
    raise UserError(_NO_LIST_LINK)


def list_address(list_id: str) -> str:
    """The one address that is stored for a list or album, however it was pasted."""
    if list_id.startswith("MPRE"):
        return f"https://music.youtube.com/browse/{list_id}"
    return f"https://www.youtube.com/playlist?list={list_id}"
