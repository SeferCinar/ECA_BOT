"""Takes over the plays and playlists of the old bot, v1, once.

Whoever runs the bot copies them into a folder: `stats.db` and `playlists/*.json`. They are only
read, and stay as they are.
"""

import asyncio
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from eca_bot.core.playlists import LIMIT, MAX_NAME
from eca_bot.core.texts import without_unseen
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.library import KEY_PREFIX, Library
from eca_bot.storage.meta import Meta
from eca_bot.storage.playlists import folded
from eca_bot.storage.recorder import storable, upsert_track
from eca_bot.youtube import links

logger = logging.getLogger(__name__)

MARK = "v1_imported"  # in `meta`, once it is done

_REASONS = ("ended", "skipped", "stopped", "back")
_DAY = 86400.0
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")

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


@dataclass(frozen=True, slots=True)
class _OldList:
    name: str
    songs: list[str]  # paths of files, or links


async def import_v1(
    folder: Path, db: Database, library: Library, guild_ids: list[int]
) -> Imported | None:
    """None if there is nothing to do. `guild_ids` are the servers the bot is in.

    If it raises anything, nothing was imported and it can be tried again.
    """
    if await Meta(db).get(MARK) is not None:
        return None
    old = await asyncio.to_thread(_read, folder)
    if old is None:
        return None
    plays, old_lists = old
    guild_id = _guild_of_lists(plays.guilds, guild_ids) if old_lists else None

    lists: list[tuple[str, list[Track]]] = []
    missing: list[str] = []
    for old_list in old_lists:
        tracks, left_out = await _find_songs(old_list, library)
        if left_out:
            logger.warning(
                "%d songs of the v1 playlist %s were left out", len(left_out), old_list.name
            )
        lists.append((old_list.name, tracks))
        missing += left_out
    await db.run(lambda con: _write(con, plays, guild_id, lists))
    songs = sum(len(tracks) for _, tracks in lists)
    return Imported(len(plays.rows), len(lists), songs, missing)


def _guild_of_lists(plays: Counter[int], guild_ids: list[int]) -> int:
    """v1 had the same lists on all servers: they go to the one that used it most."""
    if len(guild_ids) == 1:
        return guild_ids[0]
    known = Counter({guild_id: plays[guild_id] for guild_id in guild_ids if plays[guild_id]})
    if not (counts := known or plays):
        raise ValueError("it is not known which server the playlists of v1 belong to")
    return counts.most_common(1)[0][0]


async def _find_songs(old_list: _OldList, library: Library) -> tuple[list[Track], list[str]]:
    """The songs v2 can play, and what the others are called."""
    found: dict[str, Track] = {}
    left_out = []
    for song in old_list.songs:
        match links.parse(song):
            case links.Video(video_id):  # the web panel could import lists of YouTube
                name, link = song, _watch_link(video_id)
                track = Track(f"yt:{video_id}", link, url=link)  # like a link nobody looked up yet
            case links.Text():
                name = _file_part(song)
                track = await library.find(name)
            case _:
                name, track = song, None
        if track is None or (track.key not in found and len(found) == LIMIT):
            left_out.append(name)
        else:
            found.setdefault(track.key, track)
    return list(found.values()), left_out


def _file_part(path: str) -> str:
    return re.split(r"[/\\]", path)[-1]


def _watch_link(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


# --- Reading ---


def _read(folder: Path) -> tuple[_Plays, list[_OldList]] | None:
    """None if nothing is there."""
    try:  # not glob(), which finds nothing in a folder that it may not read
        names = os.listdir(folder / "playlists")
    except FileNotFoundError:
        names = []
    files = [folder / "playlists" / name for name in sorted(names) if name.endswith(".json")]
    stats = folder / "stats.db"
    if not stats.is_file() and not files:
        return None
    plays = _read_plays(stats) if stats.is_file() else _Plays()
    return plays, [old_list for file in files if (old_list := _read_list(file)) is not None]


def _read_plays(file: Path) -> _Plays:
    plays, skipped = _Plays(), 0
    latest = time.time() + _DAY
    with _opened(file) as connection:
        for row in connection.execute(_OLD_PLAYS):
            if not _is_sound(row, latest):
                skipped += 1
                continue
            guild_id, ended_at, key, title, url, user_id, user, autoplay, listened, *rest = row
            duration, reason = rest
            track = _track(key, title, url, duration)
            plays.tracks[track.key] = track  # the latest details are the best
            plays.guilds[guild_id] += 1
            plays.rows.append(
                (guild_id, track.key, user_id, user, autoplay, listened, reason, ended_at)
            )
    if skipped:
        logger.warning("skipped %d plays of v1 that make no sense", skipped)
    return plays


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
    if _VIDEO_ID.fullmatch(key) and (not url or key in url):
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
            yield connection
        return
    with tempfile.TemporaryDirectory() as temporary:
        for each in (file, *beside):
            shutil.copyfile(each, Path(temporary, each.name))
        with _connected(Path(temporary, file.name).absolute().as_uri()) as connection:
            yield connection


@contextmanager
def _connected(address: str) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(address, uri=True)) as connection:
        connection.text_factory = lambda text: text.decode("utf-8", "replace")
        yield connection


def _read_list(file: Path) -> _OldList | None:
    """None if the content is broken. A file that cannot be read may be readable next time."""
    try:
        data = json.loads(file.read_bytes().decode("utf-8"))
        if not isinstance(data, dict) or not isinstance(songs := data.get("songs") or [], list):
            raise ValueError("this is no playlist")
        return _OldList(_list_name(data.get("name"), file.stem), [str(song) for song in songs])
    except (ValueError, RecursionError) as error:
        logger.warning("skipped the broken v1 playlist %s: %s", file.name, error)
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


def _write(
    connection: sqlite3.Connection,
    plays: _Plays,
    guild_id: int | None,
    lists: list[tuple[str, list[Track]]],
) -> None:
    connection.executemany(
        _ADD_TRACK,
        [(t.key, t.title, t.duration, t.url, t.source) for t in plays.tracks.values()],
    )
    connection.executemany(_ADD_PLAY, plays.rows)
    for name, tracks in lists:
        name = _free_name(connection, guild_id, name)
        row = guild_id, name, folded(name), time.time()
        (list_id,) = connection.execute(_ADD_LIST, row).fetchone()
        for place, track in enumerate(tracks, 1):
            upsert_track(connection, track)
            connection.execute(_ADD_ITEM, (list_id, place, storable(track.key)))
    connection.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (MARK, str(time.time())))


def _free_name(connection: sqlite3.Connection, guild_id: int, name: str) -> str:
    """`name`, or if there is such a list already "name (v1)", "name (v1 2)" and so on."""
    query = "SELECT folded FROM playlists WHERE guild_id = ?"
    taken = {each for (each,) in connection.execute(query, (guild_id,))}
    free, number = name, 1
    while folded(free) in taken:
        suffix = " (v1)" if number == 1 else f" (v1 {number})"
        free, number = name[: MAX_NAME - len(suffix)].rstrip() + suffix, number + 1
    return free
