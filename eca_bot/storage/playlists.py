"""The tables of the playlists. Every change is one transaction, so that two at the same time
neither lose a song nor give two the same place."""

import sqlite3
import time
from dataclasses import dataclass

from eca_bot.core.plain import storable
from eca_bot.core.texts import fold, without_unseen
from eca_bot.core.tracks import public_key
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.recorder import upsert_track

_LISTS = """SELECT id, name, kind, ref, CASE kind WHEN 'saved' THEN
        (SELECT count(*) FROM playlist_items WHERE playlist_id = playlists.id) END, created_at
    FROM playlists WHERE guild_id = ?"""
_CREATE = """INSERT INTO playlists (guild_id, name, folded, kind, ref, created_at)
    VALUES (?, ?, ?, ?, ?, ?)"""
_TRACKS = """SELECT key, title, artist, duration, url, thumbnail, source
    FROM playlist_items JOIN tracks ON key = track_key WHERE playlist_id = ?"""


@dataclass(frozen=True, slots=True)
class Playlist:
    id: int
    name: str
    kind: str  # "saved" or "linked"
    ref: str | None  # the address of a linked list
    count: int | None  # of its songs; None for a linked list
    created_at: float  # with the id, tells it from one that took the place of a deleted one


@dataclass(frozen=True, slots=True)
class Appended:
    playlist: Playlist  # as it was before
    added: list[Track]
    repeated: int  # songs that were in the list already, or came twice
    cut: bool  # not all of the others fitted


@dataclass(frozen=True, slots=True)
class Moved:
    playlist: Playlist
    track: Track | None  # None: it is not in the list
    has_before: bool  # False: the song it should be put in front of is not in the list
    changed: bool


class PlaylistStore:
    """Finds a list by its name, however that is typed: see folded(). Where also a Playlist can be
    given, that is found even if somebody has renamed it since.

    Each method that needs a list gives None if there is none like that. A `key` is the one that
    everybody may see, see public_key().
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    async def all(self, guild_id: int) -> list[Playlist]:
        query = f"{_LISTS} ORDER BY folded"
        rows = await self._db.run(lambda con: con.execute(query, (guild_id,)).fetchall())
        return [Playlist(*row) for row in rows]

    async def find(self, guild_id: int, name: str) -> Playlist | None:
        return await self._db.run(lambda con: _find(con, guild_id, name))

    async def tracks(
        self, guild_id: int, name: str | Playlist
    ) -> tuple[Playlist, list[Track]] | None:
        """The songs that are stored: none for a linked list."""

        def read(connection: sqlite3.Connection) -> tuple[Playlist, list[Track]] | None:
            if (found := _find(connection, guild_id, name)) is None:
                return None
            rows = connection.execute(f"{_TRACKS} ORDER BY place", (found.id,))
            return found, [Track(*row) for row in rows]

        return await self._db.run(read)

    async def create(self, guild_id: int, name: str, ref: str | None = None) -> bool:
        """An empty list, or with `ref` a linked one. False: the name is taken."""

        def write(connection: sqlite3.Connection) -> bool:
            if _find(connection, guild_id, name) is not None:
                return False
            _create(connection, guild_id, name, ref)
            return True

        return await self._db.run(write)

    async def rename(self, guild_id: int, name: str, new_name: str) -> tuple[Playlist, bool] | None:
        """Gives the list as it was, and False if another one has the new name."""

        def write(connection: sqlite3.Connection) -> tuple[Playlist, bool] | None:
            if (found := _find(connection, guild_id, name)) is None:
                return None
            other = _find(connection, guild_id, new_name)
            if other is not None and other.id != found.id:
                return found, False
            connection.execute(
                "UPDATE playlists SET name = ?, folded = ? WHERE id = ?",
                (new_name, folded(new_name), found.id),
            )
            return found, True

        return await self._db.run(write)

    async def append(
        self,
        guild_id: int,
        name: str | Playlist,
        tracks: list[Track],
        limit: int,
        *,
        create: bool = False,
        only_new: bool = False,
    ) -> Appended | None:
        """Put those `tracks` at the end that are not in the list, until it has `limit` songs.

        With `create`, a list that does not exist is made; with `only_new` too, one that does
        exist gives None. A linked list is left as it is.
        """

        def write(connection: sqlite3.Connection) -> Appended | None:
            found = _find(connection, guild_id, name)
            if found is not None and only_new:
                return None
            if found is None and create:
                new_name = name.name if isinstance(name, Playlist) else name
                _create(connection, guild_id, new_name, None)
                found = _find(connection, guild_id, name)
            if found is None:
                return None
            if found.kind == "linked":
                return Appended(found, [], 0, False)
            query = "SELECT track_key FROM playlist_items WHERE playlist_id = ?"
            known = {key for (key,) in connection.execute(query, (found.id,))}
            new: dict[str, Track] = {}
            for track in tracks:
                if (key := storable(track.key)) not in known:
                    new.setdefault(key, track)
            added = list(new.items())[: max(0, limit - len(known))]
            for place, (key, track) in enumerate(added, len(known) + 1):
                upsert_track(connection, track)
                connection.execute(
                    "INSERT INTO playlist_items (playlist_id, place, track_key) VALUES (?, ?, ?)",
                    (found.id, place, key),
                )
            songs = [track for _, track in added]
            return Appended(found, songs, len(tracks) - len(new), len(added) < len(new))

        return await self._db.run(write)

    async def remove(
        self, guild_id: int, name: str, place: int
    ) -> tuple[Playlist, Track | None] | None:
        """Take out the song at `place`, from 1. Gives the list as it was before, and the song if
        there was one."""

        def write(connection: sqlite3.Connection) -> tuple[Playlist, Track | None] | None:
            if (found := _find(connection, guild_id, name)) is None:
                return None
            return found, _take_out(connection, found, place)

        return await self._db.run(write)

    async def remove_key(
        self, guild_id: int, name: str, key: str
    ) -> tuple[Playlist, Track | None] | None:
        """Like remove(), wherever in the list the song is now."""

        def write(connection: sqlite3.Connection) -> tuple[Playlist, Track | None] | None:
            if (found := _find(connection, guild_id, name)) is None:
                return None
            place = _places(connection, found).get(key)
            return found, None if place is None else _take_out(connection, found, place)

        return await self._db.run(write)

    async def move(self, guild_id: int, name: str, key: str, before: str | None) -> Moved | None:
        """Put a song in front of another one, or at the end if `before` is None."""

        def write(connection: sqlite3.Connection) -> Moved | None:
            if (found := _find(connection, guild_id, name)) is None:
                return None
            places = _places(connection, found)
            has_before = before is None or before in places
            if key not in places:
                return Moved(found, None, has_before, False)
            track = _track_at(connection, found, places[key])
            if not has_before or before == key:
                return Moved(found, track, has_before, False)
            order = [other for other in places if other != key]
            order.insert(len(order) if before is None else order.index(before), key)
            changes = [
                (-place, found.id, places[other])
                for place, other in enumerate(order, 1)
                if places[other] != place
            ]
            connection.executemany(
                "UPDATE playlist_items SET place = ? WHERE playlist_id = ? AND place = ?", changes
            )
            _settle_places(connection, found)
            return Moved(found, track, True, bool(changes))

        return await self._db.run(write)

    async def delete(self, guild_id: int, name: str) -> Playlist | None:
        """Gives the list as it was."""

        def write(connection: sqlite3.Connection) -> Playlist | None:
            if (found := _find(connection, guild_id, name)) is not None:
                connection.execute("DELETE FROM playlists WHERE id = ?", (found.id,))
            return found  # its songs went with it

        return await self._db.run(write)


def folded(name: str) -> str:
    """What two names have in common if they are the same for users. Empty if nothing of the name
    can be seen."""
    return fold(" ".join(without_unseen(storable(name)).split()))


def _find(connection: sqlite3.Connection, guild_id: int, name: str | Playlist) -> Playlist | None:
    """If a given Playlist is gone, another one with its name takes its place."""
    row = None
    if isinstance(name, Playlist):
        query = f"{_LISTS} AND id = ? AND created_at = ?"
        row = connection.execute(query, (guild_id, name.id, name.created_at)).fetchone()
        name = name.name
    if row is None:
        row = connection.execute(f"{_LISTS} AND folded = ?", (guild_id, folded(name))).fetchone()
    return None if row is None else Playlist(*row)


def _places(connection: sqlite3.Connection, playlist: Playlist) -> dict[str, int]:
    """Where its songs are, by public key, in their order."""
    query = "SELECT track_key, place FROM playlist_items WHERE playlist_id = ? ORDER BY place"
    return {public_key(key): place for key, place in connection.execute(query, (playlist.id,))}


def _track_at(connection: sqlite3.Connection, playlist: Playlist, place: int) -> Track | None:
    row = connection.execute(f"{_TRACKS} AND place = ?", (playlist.id, place)).fetchone()
    return None if row is None else Track(*row)


def _take_out(connection: sqlite3.Connection, playlist: Playlist, place: int) -> Track | None:
    """The song that was there, if there was one."""
    if (track := _track_at(connection, playlist, place)) is None:
        return None
    here = (playlist.id, place)
    connection.execute("DELETE FROM playlist_items WHERE playlist_id = ? AND place = ?", here)
    connection.execute(
        "UPDATE playlist_items SET place = 1 - place WHERE playlist_id = ? AND place > ?", here
    )
    _settle_places(connection, playlist)
    return track


def _settle_places(connection: sqlite3.Connection, playlist: Playlist) -> None:
    """The second step of changing places. The first makes the new ones negative: SQLite checks
    after each row that no place is there twice."""
    connection.execute(
        "UPDATE playlist_items SET place = -place WHERE playlist_id = ? AND place < 0",
        (playlist.id,),
    )


def _create(connection: sqlite3.Connection, guild_id: int, name: str, ref: str | None) -> None:
    kind = "saved" if ref is None else "linked"
    connection.execute(_CREATE, (guild_id, name, folded(name), kind, ref, time.time()))
