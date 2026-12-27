"""Takes over the plays and playlists of the old bot, v1.

Whoever runs the bot copies them into a folder: `stats.db` and `playlists/*.json`. They are only
read, and stay as they are. A start can find the folder half copied, so each file is a part of its
own: it is imported once, at the first start that finds it whole.
"""

import asyncio
import json
import logging
import re
import shutil
import sqlite3
import tempfile
import time
from collections import Counter
from collections.abc import AsyncIterator, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from eca_bot.core.plain import storable
from eca_bot.core.playlists import LIMIT, MAX_NAME
from eca_bot.core.texts import without_unseen
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.library import KEY_PREFIX, Library, names_in
from eca_bot.storage.playlists import folded
from eca_bot.storage.recorder import upsert_track
from eca_bot.youtube import links

logger = logging.getLogger(__name__)

SHOWN = 20  # names of missing songs in the log

# In `meta`, with the name of each file that is done. The value of _PLAYS_MARK is how many plays
# each server had.
_MARK = "v1_imported:"
_PLAYS_MARK = f"{_MARK}stats.db"
_REASONS = ("ended", "skipped", "stopped", "back")
_DAY = 86400.0

_OLD_PLAYS = """SELECT guild_id, ended_at, song_key, title, webpage_url, requester_id,
    requester_name, is_autoplay, listened, duration, reason FROM plays ORDER BY id"""
# What is known already is at least as good.
_ADD_TRACK = """INSERT INTO tracks (key, title, duration, url, source) VALUES (?, ?, ?, ?, ?)
    ON CONFLICT (key) DO UPDATE SET
        title = CASE WHEN title IN ('', url) THEN excluded.title ELSE title END,
        duration = coalesce(duration, excluded.duration),
        url = coalesce(nullif(url, ''), excluded.url)"""
_ADD_PLAY = """INSERT INTO plays (guild_id, track_key, requester_id, requester_name, autoplay,
        listened, reason, ended_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)"""
_ADD_LIST = """INSERT INTO playlists (guild_id, name, folded, kind, created_at)
    VALUES (?, ?, ?, 'saved', ?) RETURNING id"""
_ADD_MARK = "INSERT INTO meta (key, value) VALUES (?, ?)"
_ADD_ITEM = "INSERT INTO playlist_items (playlist_id, place, track_key) VALUES (?, ?, ?)"


@dataclass(frozen=True, slots=True)
class Imported:
    plays: int
    playlists: int
    songs: int  # of the playlists
    missing: list[str]  # songs of playlists that were left out: no such file, or no room


@dataclass(slots=True)
class _Plays:
    rows: list[tuple] = field(default_factory=list)  # for _ADD_PLAY, in the order of v1
    tracks: dict[str, Track] = field(default_factory=dict)  # by key
    guilds: Counter[int] = field(default_factory=Counter)

    def add(self, row: tuple) -> None:
        """A row of _OLD_PLAYS."""
        guild_id, ended_at, key, title, url, user_id, user, autoplay, listened, *rest = row
        duration, reason = rest
        track = _track(key, title, url, duration)
        self.tracks[track.key] = track  # the latest details are the best
        self.guilds[guild_id] += 1
        self.rows.append((guild_id, track.key, user_id, user, autoplay, listened, reason, ended_at))


@dataclass(frozen=True, slots=True)
class _OldList:
    name: str
    songs: list[str]  # paths of files, or links


async def import_v1(
    folder: Path, db: Database, library: Library, guild_ids: list[int]
) -> Imported | None:
    """What arrived now, None if nothing did. `guild_ids` are the servers the bot is in.

    Never fails: the log tells what could not be imported, and the next start tries that again.
    """
    arrived = []
    try:
        async for part in _import_parts(folder, db, library, guild_ids):
            arrived.append(part)
    except Exception:
        logger.warning("the import of v1 was cut off, the next start goes on", exc_info=True)
    if not arrived:
        return None
    return Imported(
        sum(part.plays for part in arrived),
        sum(part.playlists for part in arrived),
        sum(part.songs for part in arrived),
        [name for part in arrived for name in part.missing],
    )


async def _import_parts(
    folder: Path, db: Database, library: Library, guild_ids: list[int]
) -> AsyncIterator[Imported]:
    """Each file that is new and whole. The plays go first: they can tell the server."""
    query = "SELECT key, value FROM meta WHERE key GLOB ?"
    marks = dict(await db.run(lambda con: con.execute(query, (f"{_MARK}*",)).fetchall()))
    if _PLAYS_MARK not in marks and (plays := await asyncio.to_thread(_read_plays, folder)):
        marks[_PLAYS_MARK] = await db.run(lambda con: _write_plays(con, plays))
        logger.info("imported stats.db of v1: %d plays", len(plays.rows))
        yield Imported(len(plays.rows), 0, 0, [])

    files = await asyncio.to_thread(_list_files, folder / "playlists")
    files = [file for file in files if _mark_of(file) not in marks]
    if not files:
        return
    guild_id = _guild_of_lists(marks.get(_PLAYS_MARK), guild_ids)
    if guild_id is None:
        logger.warning("the playlists of v1 wait for its stats.db, which tells their server")
        return
    for file in files:
        if (old_list := await asyncio.to_thread(_read_list, file)) is None:
            continue
        try:
            songs = await _find_songs(old_list, library)
        except OSError as error:
            logger.warning(
                "the v1 playlist %s waits, the music folder cannot be read: %s",
                old_list.name,
                error,
            )
            continue
        if songs is None:
            logger.warning(
                "the v1 playlist %s waits for its songs: copy the music to DATA_DIR/music first",
                old_list.name,
            )
            continue
        tracks, missing = songs
        if missing:
            logger.warning(
                "%d songs of the v1 playlist %s are left out: %s%s",
                len(missing),
                old_list.name,
                ", ".join(missing[:SHOWN]),
                ", ..." if len(missing) > SHOWN else "",
            )
        await db.run(partial(_write_list, _mark_of(file), guild_id, old_list.name, tracks))
        logger.info("imported the v1 playlist %s: %d songs", old_list.name, len(tracks))
        yield Imported(0, 1, len(tracks), missing)


def _mark_of(playlist: Path) -> str:
    return storable(f"{_MARK}playlists/{playlist.name}")


def _guild_of_lists(plays_mark: str | None, guild_ids: list[int]) -> int | None:
    """v1 had the same lists on all servers: they go to the one that used it most. None if that
    is not known."""
    if len(guild_ids) == 1:
        return guild_ids[0]
    plays = {int(guild_id): count for guild_id, count in json.loads(plays_mark or "{}").items()}
    known = {guild_id: count for guild_id, count in plays.items() if guild_id in guild_ids}
    counts = known or plays
    return max(counts, key=counts.get, default=None)


async def _find_songs(old_list: _OldList, library: Library) -> tuple[list[Track], list[str]] | None:
    """The songs v2 can play, and what the others are called. None if there are files among them
    but the library has not a single one: then the music was not copied yet. Raises an OSError if
    the library cannot be read."""
    found: dict[str, Track] = {}
    left_out = []
    files, files_found = 0, 0
    for song in old_list.songs:
        match links.parse(song):
            case links.Video(video_id):  # the web panel could import lists of YouTube
                name, link = song, _watch_link(video_id)
                track = Track(f"yt:{video_id}", link, url=link)  # like a link nobody looked up yet
            case links.Text():
                name = _file_part(song)
                track = await _find_file(name, library)
                files += 1
                files_found += track is not None
            case _:
                name, track = song, None
        if track is None or (track.key not in found and len(found) == LIMIT):
            left_out.append(name)
        else:
            found.setdefault(track.key, track)
    if files and not files_found:
        return None
    return list(found.values()), left_out


async def _find_file(name: str, library: Library) -> Track | None:
    """The file with exactly this name, or else the one /play would take."""
    wanted = Track(KEY_PREFIX + name, name, source="file")
    exact = await asyncio.to_thread(library.load, wanted)
    if exact is None:
        return await library.find(name)
    _, track = exact
    return track if track is not wanted else None  # it comes back if the file is no audio


def _file_part(path: str) -> str:
    return re.split(r"[/\\]", path)[-1]


def _watch_link(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


# --- Reading ---


def _list_files(folder: Path) -> list[Path]:
    try:
        names = names_in(folder)
    except OSError as error:
        logger.warning("could not read the playlists of v1, the next start tries again: %s", error)
        return []
    return [folder / name for name in sorted(names) if name.endswith(".json")]


def _read_plays(folder: Path) -> _Plays | None:
    """None if there are none, or if the file is not whole."""
    file = folder / "stats.db"
    if not file.is_file():
        return None
    plays, skipped = _Plays(), 0
    latest = time.time() + _DAY
    try:
        with _opened(file) as connection:
            (result,) = connection.execute("PRAGMA quick_check(1)").fetchone()
            if result != "ok":
                raise sqlite3.DatabaseError(result)
            for row in connection.execute(_OLD_PLAYS):
                if _is_sound(row, latest):
                    plays.add(row)
                else:
                    skipped += 1
    except (sqlite3.Error, OSError) as error:
        logger.warning("could not read stats.db of v1, the next start tries again: %s", error)
        return None
    if skipped:
        logger.warning("skipped %d plays of v1 that make no sense", skipped)
    return plays if plays.rows else None


def _is_sound(row: tuple, latest: float) -> bool:
    """Whether v1 can have written it. SQLite itself takes any type in any column."""
    guild_id, ended_at, key, title, url, user_id, user, autoplay, listened, duration, reason = row
    return (
        all(isinstance(number, int) and number >= 0 for number in (guild_id, user_id))
        and all(isinstance(text, str) for text in (key, title, user, url or ""))
        and all(
            isinstance(seconds, (int, float)) and 0 <= seconds <= latest
            for seconds in (ended_at, listened, duration or 0)
        )
        and bool(key.strip() and title.strip())
        and autoplay in (0, 1)
        and reason in _REASONS
    )


def _track(key: str, title: str, url: str | None, duration: float | None) -> Track:
    """v1 knew a song by the id of its video, or else by its path or its title."""
    seconds = round(duration or 0) or None
    if links.parse(url or _watch_link(key)) == links.Video(key):
        return Track(f"yt:{key}", title, "", seconds, _watch_link(key))
    if url:
        return Track(f"url:{url}", title, "", seconds, url, source="")
    return Track(KEY_PREFIX + (_file_part(key) or key), title, "", seconds, source="file")


@contextmanager
def _opened(file: Path) -> Iterator[sqlite3.Connection]:
    """The database, in a way that changes no file and leaves none beside it."""
    # The newest plays, or what was there before a change that was cut off, if the file was
    # copied from a running bot. To use that SQLite has to write.
    beside = [file.with_name(file.name + suffix) for suffix in ("-wal", "-journal")]
    beside = [each for each in beside if each.is_file() and each.stat().st_size]
    if not beside:
        with _connected(f"{file.absolute().as_uri()}?mode=ro&immutable=1") as connection:
            _require_whole(connection, file)
            yield connection
        return
    with tempfile.TemporaryDirectory() as temporary:
        for each in (file, *beside):
            shutil.copyfile(each, Path(temporary, each.name))
        copy = Path(temporary, file.name)
        with _connected(copy.absolute().as_uri()) as connection:
            # The newest pages can still be in the other file, and the size counts below.
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            _require_whole(connection, copy)
            yield connection


def _require_whole(connection: sqlite3.Connection, file: Path) -> None:
    """SQLite takes the end that is missing in the last page for zeros, and then does not see the
    rows that were there."""
    (pages,) = connection.execute("PRAGMA page_count").fetchone()
    (page_size,) = connection.execute("PRAGMA page_size").fetchone()
    size = file.stat().st_size
    if size < pages * page_size:
        raise sqlite3.DatabaseError(f"it has only {size} of {pages * page_size} bytes")


@contextmanager
def _connected(address: str) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(address, uri=True)) as connection:
        connection.text_factory = lambda text: text.decode("utf-8", "replace")
        yield connection


def _read_list(file: Path) -> _OldList | None:
    """None if it cannot be read, for example because it is only half copied."""
    try:
        data = json.loads(file.read_bytes().decode("utf-8"))
        if not isinstance(data, dict) or not isinstance(songs := data.get("songs") or [], list):
            raise ValueError("this is no playlist")
        return _OldList(_list_name(data.get("name"), file.stem), [str(song) for song in songs])
    except (OSError, ValueError, RecursionError) as error:
        logger.warning(
            "could not read the v1 playlist %s, the next start tries again: %s", file.name, error
        )
        return None


def _list_name(*names: object) -> str:
    """The first that can be the name of a list, see core.playlists."""
    for name in names:
        if isinstance(name, str):
            name = " ".join(without_unseen(storable(name), keep_looks=True).split())
            name = name[:MAX_NAME].rstrip()
            if any(map(str.isprintable, folded(name))):
                return name
    raise ValueError("it has no name")


# --- Writing ---


def _write_plays(connection: sqlite3.Connection, plays: _Plays) -> str:
    """Gives the value of the mark."""
    connection.executemany(
        _ADD_TRACK,
        [(t.key, t.title, t.duration, t.url, t.source) for t in plays.tracks.values()],
    )
    connection.executemany(_ADD_PLAY, plays.rows)
    mark = json.dumps(plays.guilds)
    connection.execute(_ADD_MARK, (_PLAYS_MARK, mark))
    return mark


def _write_list(
    mark: str, guild_id: int, name: str, tracks: list[Track], connection: sqlite3.Connection
) -> None:
    name = _free_name(connection, guild_id, name)
    row = guild_id, name, folded(name), time.time()
    (list_id,) = connection.execute(_ADD_LIST, row).fetchone()
    for place, track in enumerate(tracks, 1):
        upsert_track(connection, track)
        connection.execute(_ADD_ITEM, (list_id, place, storable(track.key)))
    connection.execute(_ADD_MARK, (mark, name))


def _free_name(connection: sqlite3.Connection, guild_id: int, name: str) -> str:
    """`name`, or if there is such a list already "name (v1)", "name (v1 2)" and so on."""
    query = "SELECT folded FROM playlists WHERE guild_id = ?"
    taken = {each for (each,) in connection.execute(query, (guild_id,))}
    free, number = name, 1
    while folded(free) in taken:
        suffix = " (v1)" if number == 1 else f" (v1 {number})"
        free, number = name[: MAX_NAME - len(suffix)].rstrip() + suffix, number + 1
    return free
