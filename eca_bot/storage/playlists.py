"""The tables of the playlists. Every change is one transaction, so that two at the same time
neither lose a song nor give two the same place."""

import sqlite3
import time
from dataclasses import dataclass

from eca_bot.core.plain import storable
from eca_bot.core.texts import fold, without_unseen
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.recorder import upsert_track

_LISTS = """SELECT id, name, kind, ref, CASE kind WHEN 'saved' THEN
        (SELECT count(*) FROM playlist_items WHERE playlist_id = playlists.id) END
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


@dataclass(frozen=True, slots=True)
class Appended:
    playlist: Playlist  # as it was before
    added: list[Track]
    repeated: int  # songs that were in the list already, or came twice
    cut: bool  # not all of the others fitted


class PlaylistStore:
    """Finds a list by its name, however that is typed: see folded().

    Each method that needs a list gives None if there is none with this name.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    async def all(self, guild_id: int) -> list[Playlist]:
        query = f"{_LISTS} ORDER BY folded"
        rows = await self._db.run(lambda con: con.execute(query, (guild_id,)).fetchall())
        return [Playlist(*row) for row in rows]

    async def find(self, guild_id: int, name: str) -> Playlist | None:
        return await self._db.run(lambda con: _find(con, guild_id, name))

    async def tracks(self, guild_id: int, name: str) -> tuple[Playlist, list[Track]] | None:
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

    async def append(
        self, guild_id: int, name: str, tracks: list[Track], limit: int, *, create: bool = False
    ) -> Appended | None:
        """Put those `tracks` at the end that are not in the list, until it has `limit` songs.

        With `create`, a list that does not exist is made. A linked list is left as it is.
        """

        def write(connection: sqlite3.Connection) -> Appended | None:
            found = _find(connection, guild_id, name)
            if found is None and create:
                _create(connection, guild_id, name, None)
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
            here = (found.id, place)
            row = connection.execute(f"{_TRACKS} AND place = ?", here).fetchone()
            if row is None:
                return found, None
            connection.execute(
                "DELETE FROM playlist_items WHERE playlist_id = ? AND place = ?", here
            )
            # In two steps: SQLite checks after each row that no place is there twice.
            connection.execute(
                "UPDATE playlist_items SET place = 1 - place WHERE playlist_id = ? AND place > ?",
                here,
            )
            connection.execute(
                "UPDATE playlist_items SET place = -place WHERE playlist_id = ? AND place < 0",
                (found.id,),
            )
            return found, Track(*row)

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
    return fold(" ".join(without_unseen(name).split()))


def _find(connection: sqlite3.Connection, guild_id: int, name: str) -> Playlist | None:
    row = connection.execute(f"{_LISTS} AND folded = ?", (guild_id, folded(name))).fetchone()
    return None if row is None else Playlist(*row)


def _create(connection: sqlite3.Connection, guild_id: int, name: str, ref: str | None) -> None:
    kind = "saved" if ref is None else "linked"
    connection.execute(_CREATE, (guild_id, name, folded(name), kind, ref, time.time()))
