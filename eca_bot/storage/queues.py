"""The tables of the queues: what every player needs to go on after a restart."""

import time
from dataclasses import dataclass

from eca_bot.core.plain import storable
from eca_bot.model import QueueItem, Requester, Track
from eca_bot.player.player import Snapshot
from eca_bot.storage.db import Database
from eca_bot.storage.recorder import upsert_track

_SAVE_STATE = """INSERT OR REPLACE INTO player_state (guild_id, channel_id, active, saved_at)
    VALUES (?, ?, ?, ?)"""
_SAVE_ITEM = """INSERT INTO queue_items (guild_id, place, item_id, track_key, requester_id,
        requester_name, autoplay, position)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)"""
_LOAD_ITEMS = """SELECT guild_id, item_id, requester_id, requester_name, autoplay, position,
        key, title, artist, duration, url, thumbnail, source
    FROM queue_items JOIN tracks ON key = track_key ORDER BY guild_id, place"""


@dataclass(frozen=True, slots=True)
class Saved:
    guild_id: int
    items: list[QueueItem]  # each with its `resume_at`
    channel_id: int | None  # the voice channel the bot was in
    active: bool  # see Snapshot
    saved_at: float  # wall-clock time


class QueueStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def save(
        self,
        guild_id: int,
        snapshot: Snapshot,
        channel_id: int | None,
        saved_at: float | None = None,
    ) -> None:
        """Replace all that is stored for this guild. Without `saved_at` it is from now."""
        saved_at = time.time() if saved_at is None else saved_at
        state = (guild_id, channel_id, snapshot.active, saved_at)
        tracks = dict.fromkeys(item.track for item in snapshot.items)
        # Made here: the items must not be read on the thread of the database.
        rows = [
            (
                guild_id,
                place,
                item.id,
                storable(item.track.key),
                item.requester.id,
                storable(item.requester.name),
                item.autoplay,
                item.resume_at if place else snapshot.position,
            )
            for place, item in enumerate(snapshot.items)
        ]

        def write(connection) -> None:
            connection.execute(_SAVE_STATE, state)
            connection.execute("DELETE FROM queue_items WHERE guild_id = ?", (guild_id,))
            for track in tracks:
                upsert_track(connection, track)
            connection.executemany(_SAVE_ITEM, rows)

        await self._db.run(write)

    async def save_position(self, guild_id: int, snapshot: Snapshot) -> None:
        """For a queue that save() has stored already: only the position and the time."""
        now, position, current = time.time(), snapshot.position, snapshot.items[0].id

        def write(connection) -> None:
            connection.execute(
                "UPDATE player_state SET saved_at = ? WHERE guild_id = ?", (now, guild_id)
            )
            connection.execute(
                "UPDATE queue_items SET position = ? "
                "WHERE guild_id = ? AND place = 0 AND item_id = ?",
                (position, guild_id, current),
            )

        await self._db.run(write)

    async def load(self) -> list[Saved]:
        def read(connection) -> tuple[list[tuple], list[tuple]]:
            states = "SELECT guild_id, channel_id, active, saved_at FROM player_state"
            return connection.execute(states).fetchall(), connection.execute(_LOAD_ITEMS).fetchall()

        states, rows = await self._db.run(read)
        items: dict[int, list[QueueItem]] = {}
        for guild_id, item_id, user_id, user_name, autoplay, position, *track in rows:
            item = QueueItem(
                Track(*track),
                Requester(user_id, user_name),
                autoplay=bool(autoplay),
                id=item_id,
                resume_at=position,
            )
            items.setdefault(guild_id, []).append(item)
        return [
            Saved(guild_id, items.get(guild_id, []), channel_id, bool(active), saved_at)
            for guild_id, channel_id, active, saved_at in states
        ]
