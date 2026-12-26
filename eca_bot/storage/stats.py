"""Who and what was played in a period, counted from the plays of the Recorder."""

import json
import sqlite3
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from eca_bot.core.texts import fold
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.history import HEARD, WENT_ON

MIN_PLAY = 30.0  # seconds after which a song counts as played even if it did not end
TOP = 5
TOP_SKIPPED = 3
MIN_SKIPS = 2  # to be listed

# Reading the rows is most of the work: 100,000 plays take between 0.15 and 0.2 s.
_PLAYS = f"""
SELECT track_key, requester_id, requester_name, autoplay, listened, reason, ended_at, {WENT_ON}
FROM plays
WHERE guild_id = :guild_id AND ended_at >= :since AND ended_at < :until AND {HEARD}
ORDER BY ended_at, id"""

_BEFORE = f"""
SELECT listened, {WENT_ON} FROM plays
WHERE guild_id = :guild_id AND ended_at < :since AND {HEARD}
ORDER BY ended_at DESC, id DESC"""

_TRACKS = """SELECT key, title, artist, duration, url, thumbnail, source FROM tracks
    WHERE key IN (SELECT value FROM json_each(?))"""


@dataclass(frozen=True, slots=True)
class Summary:
    """The lists have the highest count first, and of equal ones the latest."""

    plays: int  # with those of autoplay
    listened: float  # seconds, also of songs that were skipped
    autoplay: int
    busiest_hour: int | None  # when most songs ended
    songs: list[tuple[Track, int]]
    artists: list[tuple[str, int]]
    requesters: list[tuple[int, str, int]]  # the id is 0 and the name empty if not known
    skipped: list[tuple[Track, int]]


class Stats:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def summary(self, guild_id: int, since: float, until: float, tz: str) -> Summary:
        """Of the plays that ended from `since` on and before `until`."""
        zone = ZoneInfo(tz)
        return await self._db.run(lambda con: _summary(con, guild_id, since, until, zone))


def _summary(
    connection: sqlite3.Connection, guild_id: int, since: float, until: float, zone: ZoneInfo
) -> Summary:
    values = {"guild_id": guild_id, "since": since, "until": until}
    songs, skipped, people, ends = [], [], [], []  # an entry for each play
    total = 0.0
    # A play that was interrupted is one, which ended when its last part did. The rest of one
    # that went on after `until` belongs to a later period.
    heard = _heard_before(connection, values)  # of the current play so far
    for key, user_id, name, autoplay, listened, reason, ended_at, went_on in connection.execute(
        _PLAYS, values
    ):
        heard += listened
        if went_on:
            continue
        total += heard
        if reason == "ended" or heard >= MIN_PLAY:
            songs.append(key)
            ends.append(ended_at)
            if not autoplay:
                people.append((user_id or 0, name or ""))
        elif reason == "skipped":
            skipped.append(key)
        heard = 0.0

    song_counts, skip_counts = _latest_first(songs), _latest_first(skipped)
    most_skipped = [
        (key, count) for key, count in skip_counts.most_common(TOP_SKIPPED) if count >= MIN_SKIPS
    ]
    most_played = song_counts.most_common(TOP)
    wanted = json.dumps([key for key, _ in most_played + most_skipped])
    tracks = {key: Track(key, *rest) for key, *rest in connection.execute(_TRACKS, (wanted,))}
    artist_of = dict(connection.execute("SELECT key, artist FROM tracks"))
    # Not trim() of SQLite, which takes away nothing but spaces.
    artists = ((artist_of[key].strip(), count) for key, count in song_counts.items())
    return Summary(
        plays=len(songs),
        listened=total,
        autoplay=len(songs) - len(people),
        busiest_hour=_busiest_hour(ends, zone),
        songs=[(tracks[key], count) for key, count in most_played],
        artists=_top((fold(artist), artist, count) for artist, count in artists if artist),
        requesters=[
            (*person, count)
            for person, count in _top(
                (person[0] or fold(person[1]), person, count)
                for person, count in _latest_first(people).items()
            )
        ],
        skipped=[(tracks[key], count) for key, count in most_skipped],
    )


def _heard_before(connection: sqlite3.Connection, values: dict[str, float]) -> float:
    """How long the play that was interrupted before the period, and went on in it, was heard."""
    heard = 0.0
    for listened, went_on in connection.execute(_BEFORE, values):
        if not went_on:
            break
        heard += listened
    return heard


def _latest_first[T](entries: list[T]) -> Counter[T]:
    """How often each is in `entries`, which end with the latest.

    A Counter keeps the order in which its keys came, and most_common() keeps it among equals.
    """
    return Counter(reversed(entries))


def _top[T](counted: Iterable[tuple[int | str, T, int]]) -> list[tuple[T, int]]:
    """Adds up what has the same key, the first of the three. The first label of a key stays."""
    counts, labels = Counter(), {}
    for key, label, count in counted:
        counts[key] += count
        labels.setdefault(key, label)
    return [(labels[key], count) for key, count in counts.most_common(TOP)]


def _busiest_hour(ends: list[float], zone: ZoneInfo) -> int | None:
    hours = Counter(datetime.fromtimestamp(ended_at, zone).hour for ended_at in ends)
    return min(hours, key=lambda hour: (-hours[hour], hour), default=None)
