"""Who and what was played in a period, counted from the plays of the Recorder."""

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from heapq import nlargest
from typing import Literal
from zoneinfo import ZoneInfo

from eca_bot.core.texts import fold
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.history import HEARD, WENT_ON

MIN_PLAY = 30.0  # seconds after which a song counts as played even if it did not end
TOP = 5
TOP_SKIPPED = 3
MIN_SKIPS = 2  # to be listed

# What it takes at least to earn a title.
MIN_DJ = 5  # songs
MIN_NIGHT_OWL = 3  # songs that ended before NIGHT_END
MIN_IMPATIENT = 3  # songs skipped
MIN_EXPLORER = 5  # different songs
MIN_OBSESSION = 3  # times the same song
NIGHT_END = 6  # o'clock

DAY = 86400
_DAYS_IN_TIMELINE = 31  # longer periods are shown by month
_QUARTER = 900  # seconds. Every time zone changes its clock between two of them

# Reading the rows is most of the work: 100,000 plays take between 0.15 and 0.2 s.
_PLAYS = f"""
SELECT track_key, requester_id, requester_name, autoplay, listened, reason, ended_at,
    skipped_by_id, skipped_by_name, {WENT_ON}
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


@dataclass(frozen=True, slots=True)
class Person:
    id: int  # 0: somebody in the panel, known by the name
    name: str  # the latest one
    count: int


@dataclass(frozen=True, slots=True)
class Titles:
    """What people did most of. None: nobody did enough of it. Of equals the last one wins."""

    dj: Person | None
    night_owl: Person | None
    skipped: tuple[Track, int] | None
    impatient: Person | None
    explorer: Person | None
    obsession: tuple[Person, Track] | None  # the count is that of the song


@dataclass(frozen=True, slots=True)
class Report:
    summary: Summary
    heatmap: list[list[int]]  # songs by weekday, 0 is Monday, and by the hour when they ended
    timeline: list[tuple[float, float]]  # each day or month: when it starts, seconds listened
    unit: Literal["day", "month"]
    titles: Titles


class Stats:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def summary(self, guild_id: int, since: float, until: float, tz: str) -> Summary:
        """Of the plays that ended from `since` on and before `until`."""
        return (await self.report(guild_id, since, until, tz, top=TOP)).summary

    async def report(
        self, guild_id: int, since: float, until: float, tz: str, *, top: int = 10
    ) -> Report:
        """summary() with `top` entries in its lists, and more."""
        zone = ZoneInfo(tz)

        def read(connection: sqlite3.Connection) -> Report:
            values = {"guild_id": guild_id, "since": since, "until": until}
            counts = _Counts(zone)
            counts.count(connection, values)
            return counts.report(connection, since, until, top)

        return await self._db.run(read)


class _Tally[K]:
    """How often each key was added, and which one was the latest."""

    def __init__(self) -> None:
        self._entries: dict[K, list[int]] = {}  # the count, and the place of the last one
        self._added = 0

    def add(self, key: K) -> bool:
        """Gives whether the key is new."""
        self._added += 1
        entry = self._entries.get(key)
        if entry is None:
            self._entries[key] = [1, self._added]
            return True
        entry[0] += 1
        entry[1] = self._added
        return False

    def most(self, limit: int, at_least: int = 1) -> list[tuple[K, int]]:
        """The highest count first, and of equal ones the latest."""
        best = nlargest(limit, self._entries.items(), key=lambda entry: entry[1])
        return [(key, count) for key, (count, _) in best if count >= at_least]

    def __iter__(self) -> Iterator[tuple[K, int, int]]:
        return ((key, count, last) for key, (count, last) in self._entries.items())


type _PersonKey = int | str  # the id, or the folded name of somebody in the panel


class _Counts:
    """Reads the plays once and keeps only counts, however many plays there are."""

    def __init__(self, zone: ZoneInfo) -> None:
        self._zone = zone
        self._listened = 0.0
        self._autoplay = 0
        self._heatmap = [[0] * 24 for _ in range(7)]
        self._songs: _Tally[str] = _Tally()
        self._skipped: _Tally[str] = _Tally()
        self._people: _Tally[_PersonKey] = _Tally()
        self._owls: _Tally[_PersonKey] = _Tally()
        self._skippers: _Tally[_PersonKey] = _Tally()
        self._explorers: _Tally[_PersonKey] = _Tally()
        self._pairs: _Tally[tuple[_PersonKey, str]] = _Tally()
        self._names: dict[_PersonKey, tuple[int, str]] = {}  # the id and the latest name
        self._folded: dict[str, str] = {}
        self._days: dict[tuple[int, int, int], float] = {}  # seconds listened
        self._times: dict[int, datetime] = {}

    def count(self, connection: sqlite3.Connection, values: dict[str, float]) -> None:
        # A play that was interrupted is one, which ended when its last part did. The rest of one
        # that went on after `until` belongs to a later period.
        heard = _heard_before(connection, values)  # of the current play so far
        rows = connection.execute(_PLAYS, values)
        for key, *asker, autoplay, listened, reason, ended_at, by_id, by_name, went_on in rows:
            heard += listened
            if went_on:
                continue
            ended = self._local(ended_at)
            self._listened += heard
            day = (ended.year, ended.month, ended.day)
            self._days[day] = self._days.get(day, 0.0) + heard
            if reason == "skipped" and (skipper := self._person(by_id, by_name)):
                self._skippers.add(skipper)
            if reason == "ended" or heard >= MIN_PLAY:
                self._add_song(key, None if autoplay else self._person(*asker), ended)
            elif reason == "skipped":
                self._skipped.add(key)
            heard = 0.0

    def _add_song(self, key: str, person: _PersonKey | None, ended: datetime) -> None:
        """`person` is None if autoplay has picked the song."""
        self._songs.add(key)
        self._heatmap[ended.weekday()][ended.hour] += 1
        if person is None:
            self._autoplay += 1
            return
        self._people.add(person)
        if not person:  # not known, which is nobody who could earn a title
            return
        if ended.hour < NIGHT_END:
            self._owls.add(person)
        if self._pairs.add((person, key)):
            self._explorers.add(person)

    def _person(self, user_id: int | None, name: str | None) -> _PersonKey:
        """Empty if it is not known who it was."""
        name = name or ""
        key = user_id
        if not key:
            key = self._folded.get(name)
            if key is None:
                key = self._folded[name] = fold(name)
        self._names[key] = (user_id or 0, name)
        return key

    def _local(self, moment: float) -> datetime:
        """The start of its quarter of an hour. Making one for each play would take long."""
        quarter = int(moment // _QUARTER)
        local = self._times.get(quarter)
        if local is None:
            local = datetime.fromtimestamp(quarter * _QUARTER, self._zone)
            self._times[quarter] = local
        return local

    def report(
        self, connection: sqlite3.Connection, since: float, until: float, top: int
    ) -> Report:
        songs = self._songs.most(top)
        skipped = self._skipped.most(TOP_SKIPPED, MIN_SKIPS)
        obsession = next(
            (
                (person, key, count)
                for (person, key), count in self._pairs.most(1, MIN_OBSESSION)
                if self._names[person][1]
            ),
            None,
        )
        keys = [key for key, _ in songs + skipped]
        if obsession is not None:
            keys.append(obsession[1])
        found = connection.execute(_TRACKS, (json.dumps(keys),))
        tracks = {key: Track(key, *rest) for key, *rest in found}
        plays = sum(count for _, count, _ in self._songs)
        summary = Summary(
            plays=plays,
            listened=self._listened,
            autoplay=self._autoplay,
            busiest_hour=self._busiest_hour(),
            songs=[(tracks[key], count) for key, count in songs],
            artists=self._artists(connection, top),
            requesters=[(*self._names[key], count) for key, count in self._people.most(top)],
            skipped=[(tracks[key], count) for key, count in skipped],
        )
        titles = Titles(
            dj=self._best(self._people, MIN_DJ),
            night_owl=self._best(self._owls, MIN_NIGHT_OWL),
            skipped=summary.skipped[0] if summary.skipped else None,
            impatient=self._best(self._skippers, MIN_IMPATIENT),
            explorer=self._best(self._explorers, MIN_EXPLORER),
            obsession=obsession
            and (Person(*self._names[obsession[0]], obsession[2]), tracks[obsession[1]]),
        )
        by_month = not since or until - since > _DAYS_IN_TIMELINE * DAY + 3600  # a clock changed
        return Report(
            summary,
            self._heatmap,
            self._timeline(since, until, by_month),
            "month" if by_month else "day",
            titles,
        )

    def _best(self, tally: _Tally[_PersonKey], at_least: int) -> Person | None:
        for key, count in tally.most(2, at_least):
            if key:  # the other one could be those who are not known
                return Person(*self._names[key], count)
        return None

    def _busiest_hour(self) -> int | None:
        hours = [sum(day[hour] for day in self._heatmap) for hour in range(24)]
        return hours.index(max(hours)) if any(hours) else None

    def _artists(self, connection: sqlite3.Connection, top: int) -> list[tuple[str, int]]:
        artist_of = dict(connection.execute("SELECT key, artist FROM tracks"))
        found: dict[str, tuple[int, int, str]] = {}  # the count, the place and name of the latest
        for key, count, last in self._songs:
            # Not trim() of SQLite, which takes away nothing but spaces.
            if artist := artist_of[key].strip():
                before, latest, name = found.get(folded := fold(artist), (0, 0, ""))
                if last > latest:
                    latest, name = last, artist
                found[folded] = (before + count, latest, name)
        best = nlargest(top, found.values(), key=lambda entry: entry[:2])
        return [(name, count) for count, _, name in best]

    def _timeline(self, since: float, until: float, by_month: bool) -> list[tuple[float, float]]:
        """Every day or month of the period, also the empty ones. Nothing without any play."""
        if not self._days:
            return []
        first = datetime.fromtimestamp(since, self._zone)
        year, month, day = (first.year, first.month, first.day) if since else min(self._days)
        slices: dict[tuple[int, int, int], float] = {}
        starts = []
        while True:
            start = (year, month, 1 if by_month else day)
            moment = datetime(*start, tzinfo=self._zone)
            if (timestamp := moment.timestamp()) >= until:
                break
            slices[start] = 0.0
            starts.append(timestamp)
            if by_month:
                year, month = (year, month + 1) if month < 12 else (year + 1, 1)
            else:
                following = date(*start) + timedelta(days=1)
                year, month, day = following.year, following.month, following.day
        for (year, month, day), listened in self._days.items():
            slices[(year, month, 1 if by_month else day)] += listened
        return list(zip(starts, slices.values(), strict=True))


def _heard_before(connection: sqlite3.Connection, values: dict[str, float]) -> float:
    """How long the play that was interrupted before the period, and went on in it, was heard."""
    heard = 0.0
    for listened, went_on in connection.execute(_BEFORE, values):
        if not went_on:
            break
        heard += listened
    return heard
