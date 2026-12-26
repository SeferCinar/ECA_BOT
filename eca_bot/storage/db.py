"""One SQLite connection on its own thread, and the schema it is brought to."""

import asyncio
import contextlib
import functools
import logging
import os
import sqlite3
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from eca_bot.core.texts import fold
from eca_bot.storage.schema import MIGRATIONS

logger = logging.getLogger(__name__)

BUSY_TIMEOUT = 5.0  # seconds

_DAMAGED = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


class BrokenDatabase(Exception):
    """The file is damaged, or is no database at all."""


class NewerDatabase(RuntimeError):
    """The file was written by a newer release. Nothing is wrong with it."""


class CopyFailed(Exception):
    """The file needs an upgrade, but could not be copied before. It is unchanged."""


class Database:
    """Create it with `open`."""

    def __init__(self, executor: ThreadPoolExecutor, connection: sqlite3.Connection) -> None:
        self._executor = executor
        self._connection = connection  # only ever touched on the executor's thread
        self._closing: Future[None] | None = None

    @classmethod
    async def open(cls, path: Path) -> Database:
        """Raises BrokenDatabase, NewerDatabase or CopyFailed, or sqlite3.Error if something
        else fails."""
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
        connection.create_function("fold", 1, _fold, deterministic=True)
        # Damage further inside would only show later, as writes that fail for ever, or as a
        # copy that fails for a reason that is not the real one.
        (result,) = connection.execute("PRAGMA quick_check(1)").fetchone()
        if result != "ok":
            raise BrokenDatabase(result)
        if version < len(MIGRATIONS):
            _upgrade(connection, path, version)
    except sqlite3.DatabaseError as error:
        connection.close()
        if _is_damage(error):
            raise BrokenDatabase(str(error)) from error
        raise
    except BaseException:
        connection.close()
        raise
    return connection


def _is_damage(error: Exception) -> bool:
    return getattr(error, "sqlite_errorcode", 0) & 0xFF in _DAMAGED


def _fold(text: str | None) -> str | None:
    return None if text is None else fold(text)


def _upgrade(connection: sqlite3.Connection, path: Path, version: int) -> None:
    copy = path.with_name(f"{path.name}.before-{len(MIGRATIONS)}")
    copied = version > 0 and _keep_copy(connection, copy)
    try:
        _transaction(connection, functools.partial(_migrate, version))
    except BaseException:
        if copied:  # the file itself is still the old one
            with contextlib.suppress(OSError):
                copy.unlink()
        raise


def _keep_copy(connection: sqlite3.Connection, target: Path) -> bool:
    """An older release refuses the upgraded file, so this copy is the only way back to it.
    Returns whether it was made now."""
    if target.exists():
        logger.warning("upgrading the database without a new copy, there is already %s", target)
        return False
    # The name says that it is complete, even if the process is killed at any moment.
    part = target.with_name(f"{target.name}.part")
    try:
        part.unlink(missing_ok=True)
        connection.execute("VACUUM INTO ?", (str(part),))
        with part.open("r+b") as file:
            os.fsync(file.fileno())  # the upgrade must not reach the disk before the copy
        part.rename(target)
    except (sqlite3.Error, OSError) as error:
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)  # it may be what fills the disk
        if _is_damage(error):
            raise
        raise CopyFailed(f"{target}: {error}") from error
    logger.info("copied the database before its upgrade: %s", target.name)
    return True


def _migrate(version: int, connection: sqlite3.Connection) -> None:
    for statements in MIGRATIONS[version:]:
        for statement in statements:
            connection.execute(statement)
    connection.execute(f"PRAGMA user_version = {len(MIGRATIONS):d}")
