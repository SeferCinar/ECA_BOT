"""The cookie file: what it is good for, and how it is replaced without ever losing it.

A replacement is put_in_place(), then take_back() if the new file is no good, then clean_up().
It can end anywhere in between, as the bot may be killed; recover() makes up for that.
"""

import contextlib
import logging
import os
from pathlib import Path

from eca_bot.youtube.worker import clean_cookies, has_login

logger = logging.getLogger(__name__)

# What is in the place of the file.
USABLE, NO_LOGIN, USELESS, MISSING = "usable", "no login", "useless", "missing"

Stamp = tuple[int, int] | None  # size and modification time; None: there is no file


def stamp(path: Path) -> Stamp:
    try:
        found = path.stat()
    except FileNotFoundError:
        return None
    return found.st_size, found.st_mtime_ns


def condition(path: Path) -> str:
    """What the worker can make of the file. Its content stays in here."""
    try:
        text = path.read_text("utf-8-sig", errors="replace")
    except FileNotFoundError:
        return MISSING
    except OSError as error:
        logger.warning("cannot read the cookie file: %s", type(error).__name__)
        return USELESS
    return judge(text)


def judge(text: str) -> str:
    """The condition of a file with this content."""
    if clean_cookies(text) is None:
        return USELESS
    return USABLE if has_login(text) else NO_LOGIN


def put_in_place(path: Path, text: str) -> Stamp:
    """Keeps the file before for take_back(). An OSError if it fails: then that one stays."""
    part, previous = _beside(path)
    try:
        part.unlink(missing_ok=True)
        with open(part, "xb", opener=_open_private) as file:
            file.write(text.encode("utf-8", "replace"))
            file.flush()
            os.fsync(file.fileno())  # its name must not reach the disk before its content
        if path.exists():
            os.replace(path, previous)
        os.replace(part, path)
    except OSError:
        with contextlib.suppress(OSError):  # else recover() does it
            if previous.exists() and not path.exists():
                os.replace(previous, path)
            part.unlink(missing_ok=True)
        raise
    _sync_folder(path)
    return stamp(path)


def take_back(path: Path, new: Stamp) -> bool:
    """Put the file before in its place again. False if somebody has replaced the `new` one
    meanwhile: then theirs stays. An OSError if it fails."""
    if stamp(path) != new:
        return False
    os.replace(_beside(path)[1], path)
    _sync_folder(path)
    return True


def clean_up(path: Path) -> None:
    """The end of a replacement: only the file itself stays."""
    part, previous = _beside(path)
    try:
        part.unlink(missing_ok=True)
        if path.exists():  # else recover() has work to do
            previous.unlink(missing_ok=True)
    except OSError as error:
        logger.warning("cannot clean up beside the cookie file: %s", type(error).__name__)


def recover(path: Path, refused: Stamp = None) -> None:
    """End a replacement that was interrupted, with the new file if that is whole.

    `refused` is the stamp of a file that YouTube does not take: then the one before is better.
    """
    _, previous = _beside(path)
    try:
        if previous.exists():
            here = condition(path)
            if here == USELESS or (refused is not None and stamp(path) == refused):
                better = condition(previous) == USABLE
            else:
                better = here == MISSING
            if better:
                os.replace(previous, path)
                _sync_folder(path)
    except OSError as error:
        logger.warning("cannot put the old cookie file back: %s", type(error).__name__)
        return  # it stays where it is
    clean_up(path)


def _beside(path: Path) -> tuple[Path, Path]:
    """Where the next one is written, and where the one before is kept meanwhile."""
    return path.with_name(f"{path.name}.part"), path.with_name(f"{path.name}.previous")


def _open_private(path: str, flags: int) -> int:
    """Nobody else on the machine may read the file."""
    return os.open(path, flags, 0o600)


def _sync_folder(path: Path) -> None:
    """Have the new names on the disk before an old file is deleted. Windows cannot do that."""
    if os.name != "posix":
        return
    with contextlib.suppress(OSError):  # not every file system can; the files are fine
        folder = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
