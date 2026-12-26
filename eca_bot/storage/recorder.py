"""Writes the events of the bus and the plays among them into the database."""

import asyncio
import dataclasses
import json
import logging
import math
import sqlite3
import time

from eca_bot.core.events import Event, EventBus
from eca_bot.core.redact import redact
from eca_bot.model import Track
from eca_bot.storage.db import Database

FLUSH_INTERVAL = 2.0  # seconds
PRUNE_INTERVAL = 6 * 3600.0
PENDING_LIMIT = 5000  # events kept while they cannot be written
LEVELS = ("debug", "info", "warning", "error")

logger = logging.getLogger(__name__)

_INSERT_EVENT = """INSERT INTO events (ts, level, kind, guild_id, op, message, data)
    VALUES (?, ?, ?, ?, ?, ?, ?)"""
# An empty value never replaces a known one, nor does a title that is only the address.
_UPSERT_TRACK = """INSERT INTO tracks (key, title, artist, duration, url, thumbnail, source)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (key) DO UPDATE SET
        title = coalesce(nullif(nullif(excluded.title, ''), excluded.url), title),
        artist = coalesce(nullif(excluded.artist, ''), artist),
        duration = coalesce(excluded.duration, duration),
        url = coalesce(nullif(excluded.url, ''), url),
        thumbnail = coalesce(nullif(excluded.thumbnail, ''), thumbnail),
        source = coalesce(nullif(excluded.source, ''), source)"""
_INSERT_PLAY = """INSERT INTO plays (guild_id, track_key, requester_id, requester_name, autoplay,
        skipped_by_id, skipped_by_name, listened, reason, ended_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""

# The database can never take a row that raises one of these. Any other error, such as an
# OperationalError for a full disk, is about the database and passes.
_BAD_ROW = (
    OverflowError,
    UnicodeEncodeError,
    sqlite3.ProgrammingError,
    sqlite3.IntegrityError,
    sqlite3.DataError,
)

# Fields whose value is never stored, whatever it looks like.
_SECRET_NAMES = frozenset(
    "cookie cookies authorization token password secret signature headers".split()
)


class Recorder:
    """Events are collected and written in batches; a failing database never reaches the player."""

    def __init__(
        self, db: Database, bus: EventBus, *, keep_days: int = 14, keep_rows: int = 50_000
    ) -> None:
        self._db = db
        self._keep_days = keep_days
        self._keep_rows = keep_rows
        self._pending: list[Event] = []
        self._dropped = 0  # since the last successful write
        self._failing = False
        self._closing = False
        self._closed = False  # collects nothing any more
        self._writing = asyncio.Lock()
        self._loops: list[asyncio.Task] = []
        self._flushes: set[asyncio.Task] = set()
        bus.subscribe(self._collect)

    async def start(self) -> None:
        if self._loops or self._closing:
            return
        # Before the first wait, so that close() finds them whenever it is called.
        self._loops = [
            asyncio.create_task(self._every(FLUSH_INTERVAL, self.flush)),
            asyncio.create_task(self._every(PRUNE_INTERVAL, self.prune)),
        ]
        await self.prune()

    async def close(self) -> None:
        if self._closed:
            return
        self._closing = True
        for task in self._loops:
            task.cancel()
        await asyncio.gather(*self._loops, return_exceptions=True)
        self._start_write()
        while self._flushes:
            await asyncio.wait(self._flushes)  # does not cancel them if we are cancelled
            # Events may have arrived in the meantime.
            if self._pending and not self._flushes and not self._failing:
                self._start_write()
        self._closed = True
        if lost := self._dropped + len(self._pending):
            logger.error("%d events could not be written and are lost", lost)
            self._pending.clear()
            self._dropped = 0

    async def flush(self) -> None:
        # Shielded: a cancelled caller must not leave us unsure whether the rows were written.
        await asyncio.shield(self._start_write())

    async def prune(self) -> None:
        oldest = time.time() - self._keep_days * 86400

        def delete(connection: sqlite3.Connection) -> None:
            connection.execute("DELETE FROM events WHERE ts < ?", (oldest,))
            connection.execute(
                "DELETE FROM events WHERE id <= "
                "(SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)",
                (self._keep_rows,),
            )

        try:
            await self._db.run(delete)
        except Exception:
            logger.exception("could not prune old events")

    async def recent_events(
        self, guild_id: int, limit: int = 15, min_level: str = "info"
    ) -> list[Event]:
        """Newest first, together with the events that belong to no guild."""
        levels = LEVELS[LEVELS.index(min_level) :]
        await self.flush()
        query = (
            "SELECT ts, level, kind, message, guild_id, op, data FROM events "
            "WHERE (guild_id = ? OR guild_id IS NULL) "
            f"AND level IN ({', '.join('?' * len(levels))}) ORDER BY id DESC LIMIT ?"
        )
        rows = await self._db.run(
            lambda con: con.execute(query, (guild_id, *levels, limit)).fetchall()
        )
        return [Event(*row[:-1], json.loads(row[-1])) for row in rows]

    # --- Collecting and writing ---

    def _collect(self, event: Event) -> None:
        if self._closed or event.kind == "player_changed":
            return
        self._pending.append(event)
        self._trim()
        if event.kind == "play_ended":
            self._start_write()

    def _trim(self) -> None:
        excess = len(self._pending) - PENDING_LIMIT
        if excess > 0:
            del self._pending[:excess]
            self._dropped += excess

    def _start_write(self) -> asyncio.Task:
        task = asyncio.create_task(self._write())
        self._flushes.add(task)  # the loop itself holds tasks only weakly
        task.add_done_callback(self._flushes.discard)
        return task

    async def _write(self) -> None:
        """Write what is pending. If that fails it is all still pending, except for single rows
        the database can never take."""
        async with self._writing:
            if not self._pending:
                return
            batch, self._pending = self._pending, []
            try:
                events, plays = _to_rows(batch)

                refused = await self._db.run(lambda con: _insert(con, events, plays))
            except Exception:
                self._pending[:0] = batch
                self._trim()
                # Once per streak: a full disk would otherwise fill the log every 2 s.
                level = logging.DEBUG if self._failing else logging.ERROR
                logger.log(level, "could not write events, keeping them", exc_info=True)
                self._failing = True
                return
            self._failing = False
            for what, error in refused:
                logger.error("dropped a row that cannot be stored: %s", what, exc_info=error)
            if self._dropped:
                logger.warning("dropped %d events that could not be kept", self._dropped)
                self._dropped = 0

    async def _every(self, seconds: float, job) -> None:
        while True:
            await asyncio.sleep(seconds)
            await job()


def upsert_track(connection: sqlite3.Connection, track: Track) -> None:
    """Store `track`, or what it adds to the stored one with its key."""
    connection.execute(_UPSERT_TRACK, _track_row(track))


def _insert(
    connection: sqlite3.Connection, events: list[tuple], plays: list[tuple[tuple, tuple]]
) -> list[tuple[str, Exception]]:
    """Returns what was left out, and why."""
    refused = []
    for row in events:
        try:
            connection.execute(_INSERT_EVENT, row)
        except _BAD_ROW as error:
            refused.append((f"{row[2]} event", error))
    for track, play in plays:
        try:
            connection.execute(_UPSERT_TRACK, track)
            connection.execute(_INSERT_PLAY, play)
        except _BAD_ROW as error:
            refused.append(("play", error))
    return refused


def _to_rows(batch: list[Event]) -> tuple[list[tuple], list[tuple[tuple, tuple]]]:
    """An event that cannot be turned into rows must not hold back the others for ever."""
    events, plays = [], []
    for event in batch:
        try:
            data = json.dumps(_plain(event.data), ensure_ascii=False)
        except Exception:
            logger.exception("could not store the data of a %s event", event.kind)
            data = "{}"
        message = _plain(event.message)
        events.append((event.ts, event.level, event.kind, event.guild_id, event.op, message, data))
        if event.kind == "play_ended":
            try:
                play = _play_rows(event)
            except Exception:
                logger.exception("could not store a play")
                continue
            if play:
                plays.append(play)
    return events, plays


def _play_rows(event: Event) -> tuple[tuple, tuple] | None:
    data = event.data
    if not data["listened"] > 0:
        return None
    if event.guild_id is None:
        raise ValueError("a play needs a guild")
    track_row = _track_row(data["track"])
    skipped = data["reason"] == "skipped"
    play_row = (
        event.guild_id,
        track_row[0],
        data["requester_id"],
        storable(data["requester_name"]),
        data["autoplay"],
        data["by_id"] if skipped else None,
        storable(data["by_name"]) if skipped and data["by_name"] is not None else None,
        data["listened"],
        data["reason"],
        event.ts,
    )
    return track_row, play_row


def _track_row(track: Track) -> tuple:
    return (
        storable(track.key),
        storable(track.title),
        storable(track.artist),
        track.duration,
        storable(track.url),
        storable(track.thumbnail),
        storable(track.source),
    )


def storable(value: str) -> str:
    """A lone surrogate, as broken titles have them, cannot be stored."""
    return value.encode("utf-8", "replace").decode()


def _plain(value):
    """`value` as JSON can hold it, with secrets removed from every string."""
    if value is None or isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, str):
        return storable(redact(value))
    if isinstance(value, dict):
        return {_plain(str(key)): _plain_field(str(key), item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(item) for item in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        # repr=False marks fields that must never reach logs.
        return {
            field.name: _plain_field(field.name, getattr(value, field.name))
            for field in dataclasses.fields(value)
            if field.repr
        }
    return _plain(str(value))


def _plain_field(name: str, value):
    return "..." if name.lower() in _SECRET_NAMES else _plain(value)
