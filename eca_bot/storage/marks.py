"""The tables of the songs that people mark: favorites, and those that autoplay leaves out."""

import sqlite3
import time

from eca_bot.core.plain import storable
from eca_bot.core.tracks import public_key
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.recorder import upsert_track

SHARED = 0  # the owner of the favorites that belong to nobody

_FAVORITES = """SELECT key, title, artist, duration, url, thumbnail, source
    FROM favorites JOIN tracks ON key = track_key WHERE guild_id = ? AND owner_id = ?
    ORDER BY added_at DESC, favorites.rowid DESC"""
_BLOCKS = """SELECT key, title, artist, duration, url, thumbnail, source
    FROM autoplay_blocks JOIN tracks ON key = track_key WHERE guild_id = ?
    ORDER BY added_at DESC, autoplay_blocks.rowid DESC"""


class MarkStore:
    """Every change is one transaction."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def favorites(self, guild_id: int, owner_id: int) -> list[Track]:
        """The newest first."""
        return await self._db.run(lambda con: _favorites(con, guild_id, owner_id))

    async def add_favorite(
        self, guild_id: int, owner_id: int, track: Track, limit: int
    ) -> bool | None:
        """False: it was there already. None: there are `limit` songs."""

        def write(connection: sqlite3.Connection) -> bool | None:
            query = "SELECT track_key FROM favorites WHERE guild_id = ? AND owner_id = ?"
            known = {key for (key,) in connection.execute(query, (guild_id, owner_id))}
            if (key := storable(track.key)) in known:
                return False
            if len(known) >= limit:
                return None
            upsert_track(connection, track)
            connection.execute(
                "INSERT INTO favorites (guild_id, owner_id, track_key, added_at) "
                "VALUES (?, ?, ?, ?)",
                (guild_id, owner_id, key, time.time()),
            )
            return True

        return await self._db.run(write)

    async def remove_favorite(self, guild_id: int, owner_id: int, key: str) -> Track | None:
        """Gives the song if it was there. `key` may also be the one that everybody may see."""

        def write(connection: sqlite3.Connection) -> Track | None:
            for track in _favorites(connection, guild_id, owner_id):
                if public_key(track.key) == public_key(storable(key)):
                    connection.execute(
                        "DELETE FROM favorites "
                        "WHERE guild_id = ? AND owner_id = ? AND track_key = ?",
                        (guild_id, owner_id, track.key),
                    )
                    return track
            return None

        return await self._db.run(write)

    async def blocks(self, guild_id: int) -> list[Track]:
        """The newest first."""
        rows = await self._db.run(lambda con: con.execute(_BLOCKS, (guild_id,)).fetchall())
        return [Track(*row) for row in rows]

    async def all_blocks(self) -> dict[int, set[str]]:
        """The keys as they are stored, by guild."""
        query = "SELECT guild_id, track_key FROM autoplay_blocks"
        blocks: dict[int, set[str]] = {}
        for guild_id, key in await self._db.run(lambda con: con.execute(query).fetchall()):
            blocks.setdefault(guild_id, set()).add(key)
        return blocks

    async def set_block(self, guild_id: int, track: Track, on: bool) -> bool:
        """Gives whether that changed anything."""
        key = storable(track.key)

        def write(connection: sqlite3.Connection) -> bool:
            if on:
                upsert_track(connection, track)
                done = connection.execute(
                    "INSERT INTO autoplay_blocks (guild_id, track_key, added_at) "
                    "VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                    (guild_id, key, time.time()),
                )
            else:
                done = connection.execute(
                    "DELETE FROM autoplay_blocks WHERE guild_id = ? AND track_key = ?",
                    (guild_id, key),
                )
            return done.rowcount > 0

        return await self._db.run(write)


def _favorites(connection: sqlite3.Connection, guild_id: int, owner_id: int) -> list[Track]:
    return [Track(*row) for row in connection.execute(_FAVORITES, (guild_id, owner_id))]
