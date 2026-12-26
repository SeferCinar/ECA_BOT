"""The folder and the file of the database, before it is opened."""

import os
import time
from pathlib import Path

from eca_bot.core.errors import UserError

DATABASE = "eca.db"
# What SQLite adds to the name for its own files. The log goes first when they are renamed:
# left behind, SQLite would apply it to the new database.
_SUFFIXES = ("-wal", "-shm", "")


def require_writable(folder: Path) -> None:
    """Create `folder` if needed. Raises a UserError if the bot cannot keep its data there."""
    probe = folder / f".write-test-{os.getpid()}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"x")
        probe.unlink()
        for file in (folder / f"{DATABASE}{suffix}" for suffix in _SUFFIXES):
            if file.exists():
                file.open("r+b").close()  # it can belong to somebody else than the folder
    except OSError as error:
        user = f" (kullanıcı kimliği: {os.getuid()})" if hasattr(os, "getuid") else ""
        raise UserError(
            f"❌ Veri klasörüne yazılamıyor: {folder.absolute()}{user}: {error.strerror}"
        ) from error


def set_aside(database: Path) -> Path:
    """Rename a broken database, with the files SQLite keeps next to it. Returns its new path."""
    target = database.with_name(f"{database.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}")
    for suffix in _SUFFIXES:
        try:
            Path(f"{database}{suffix}").rename(f"{target}{suffix}")
        except FileNotFoundError:
            pass
    return target
