"""One SQLite connection on its own thread, and the schema it is brought to."""

import asyncio
import functools
import sqlite3
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

BUSY_TIMEOUT = 5.0  # seconds

_DAMAGED = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)

# Entry n brings the schema from version n to n + 1. Never edit one that was released.
MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        """CREATE TABLE tracks (
            key TEXT PRIMARY KEY,
            title TEXT NOT NULL DEFAULT '',
            artist TEXT NOT NULL DEFAULT '',
            duration INTEGER,
            url TEXT NOT NULL DEFAULT '',
            thumbnail TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT ''
        )""",
        """CREATE TABLE plays (
            id INTEGER PRIMARY KEY,
            guild_id INTEGER NOT NULL,
            track_key TEXT NOT NULL REFERENCES tracks (key),
            requester_id INTEGER,
            requester_name TEXT,
            autoplay INTEGER NOT NULL,
            skipped_by_id INTEGER,
            skipped_by_name TEXT,
            listened REAL NOT NULL,
            reason TEXT NOT NULL,
            ended_at REAL NOT NULL
        )""",
        "CREATE INDEX plays_guild_ended ON plays (guild_id, ended_at)",
        """CREATE TABLE events (
            id INTEGER PRIMARY KEY,
            ts REAL NOT NULL,
            level TEXT NOT NULL,
            kind TEXT NOT NULL,
            guild_id INTEGER,
            op TEXT,
            message TEXT NOT NULL,
            data TEXT NOT NULL
        )""",
        "CREATE INDEX events_ts ON events (ts)",
        "CREATE INDEX events_op ON events (op)",
    ),
)


class BrokenDatabase(Exception):
    """The file is damaged, or is no database at all."""


class NewerDatabase(RuntimeError):
    """The file was written by a newer release. Nothing is wrong with it."""


class Database:
    """Create it with `open`."""

    def __init__(self, executor: ThreadPoolExecutor, connection: sqlite3.Connection) -> None:
        self._executor = executor
        self._connection = connection  # only ever touched on the executor's thread
        self._closing: Future[None] | None = None

    @classmethod
    async def open(cls, path: Path) -> Database:
        """Raises BrokenDatabase or NewerDatabase, or sqlite3.Error if something else fails."""
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="database")
        try:
            connection = await asyncio.get_running_loop().run_in_executor(executor, _connect, path)
        except BaseException:
            executor.shutdown(wait=False)
            raise
        return cls(executor, connection)

    async def run[T](self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Call `fn` inside one transaction. It is carried out even if the caller is cancelled."""
        if self._closing is not None:
            raise RuntimeError("the database is closed")
        loop = asyncio.get_running_loop()
        job = loop.run_in_executor(self._executor, _transaction, self._connection, fn)
        return await asyncio.shield(job)

    async def close(self) -> None:
        if self._closing is None:
            # Queued behind the jobs that are waiting, so they are still carried out.
            self._closing = self._executor.submit(self._connection.close)
            self._executor.shutdown(wait=False)
        await asyncio.shield(asyncio.wrap_future(self._closing))


def _transaction[T](connection: sqlite3.Connection, fn: Callable[[sqlite3.Connection], T]) -> T:
    connection.execute("BEGIN IMMEDIATE")
    try:
        result = fn(connection)
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:  # some errors roll back on their own
            connection.execute("ROLLBACK")
        raise
    return result


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT, autocommit=True)
    try:
        # Read first: switching to WAL already writes to the file.
        (version,) = connection.execute("PRAGMA user_version").fetchone()
        if version > len(MIGRATIONS):
            raise NewerDatabase(
                f"{path} has schema version {version}, this program only knows up to "
                f"{len(MIGRATIONS)}; it was written by a newer release"
            )
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.execute("PRAGMA foreign_keys = ON")
        for number, statements in enumerate(MIGRATIONS[version:], version + 1):
            _transaction(connection, functools.partial(_migrate, statements, number))
        # Damage further inside would only show later, as writes that fail for ever.
        (result,) = connection.execute("PRAGMA quick_check(1)").fetchone()
        if result != "ok":
            raise BrokenDatabase(result)
    except sqlite3.DatabaseError as error:
        connection.close()
        if getattr(error, "sqlite_errorcode", 0) & 0xFF in _DAMAGED:
            raise BrokenDatabase(str(error)) from error
        raise
    except BaseException:
        connection.close()
        raise
    return connection


def _migrate(statements: tuple[str, ...], version: int, connection: sqlite3.Connection) -> None:
    for statement in statements:
        connection.execute(statement)
    connection.execute(f"PRAGMA user_version = {version:d}")
