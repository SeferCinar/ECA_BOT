"""The songs that were played, as the plays of the Recorder tell it."""

import json
from dataclasses import dataclass

from eca_bot.core.texts import fold
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.recorder import storable

# What failed before anything was heard was not played.
HEARD = "NOT (reason = 'failed' AND listened <= 0)"

# Whether a row of `plays` was cut off by leaving or a restart and then went on: with the play
# that follows it, it is one. Needs :guild_id. In the inner query HEARD is about `later`.
WENT_ON = f"""(reason = 'stopped' AND track_key IS (
    SELECT later.track_key FROM plays AS later
    WHERE later.guild_id = :guild_id
        AND (later.ended_at, later.id) > (plays.ended_at, plays.id)
        AND {HEARD}
    ORDER BY later.ended_at, later.id LIMIT 1
))"""

# The songs of the page are found before anything else is read, so that 100,000 plays take about
# 0.1 s. With a query, 100,000 different songs take about 0.4 s, however many words it has: the
# LIMIT, which leaves nothing out, keeps SQLite from folding each text again for every word.
_PAGE = f"""
WITH resumed AS (
    SELECT track_key, count(*) AS times FROM plays
    WHERE guild_id = :guild_id AND {WENT_ON}
    GROUP BY track_key
),
songs AS (
    SELECT track_key, max(ended_at) AS ended_at, count(*) AS times FROM plays
    WHERE guild_id = :guild_id AND {HEARD}
    GROUP BY track_key
),
found AS (
    SELECT *, count(*) OVER () AS total, (
        -- Of the latest play. Several can have ended in the same moment.
        SELECT max(id) FROM plays WHERE guild_id = :guild_id
            AND ended_at = songs.ended_at AND track_key = songs.track_key AND {HEARD}
    ) AS latest_id
    FROM songs
    WHERE :words = '[]' OR track_key IN (
        SELECT key FROM (SELECT key, fold(title || char(10) || artist) AS text FROM tracks LIMIT -1)
        WHERE NOT EXISTS (SELECT 1 FROM json_each(:words) WHERE NOT instr(text, value))
    )
    ORDER BY ended_at DESC, latest_id DESC LIMIT :size OFFSET :start
)
SELECT total, coalesce(requester_name, ''), found.ended_at,
    found.times - coalesce(resumed.times, 0), key, title, artist, duration, url, thumbnail, source
FROM found JOIN plays ON plays.id = latest_id JOIN tracks ON key = found.track_key
    LEFT JOIN resumed ON resumed.track_key = key
ORDER BY found.ended_at DESC, latest_id DESC"""

_TRACKS = "SELECT key, title, artist, duration, url, thumbnail, source FROM tracks"


@dataclass(frozen=True, slots=True)
class Heard:
    track: Track
    requester_name: str  # of the latest play; empty if it is not known
    ended_at: float  # the latest play
    times: int


class History:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def track(self, key: str) -> Track | None:
        """Any song that was played in any guild, or was in a queue or a list."""
        query = f"{_TRACKS} WHERE key = ?"
        row = await self._db.run(lambda con: con.execute(query, (storable(key),)).fetchone())
        return Track(*row) if row else None

    async def links(self) -> list[Track]:
        """Like track(), all those that are not from YouTube and no local files."""
        query = f"{_TRACKS} WHERE key GLOB 'url:*'"
        rows = await self._db.run(lambda con: con.execute(query).fetchall())
        return [Track(*row) for row in rows]

    async def page(
        self, guild_id: int, query: str = "", number: int = 0, size: int = 10
    ) -> tuple[list[Heard], int]:
        """Each song once, the latest first, and how many pages there are, at least one.

        Every word of `query` has to be in the title or the artist, in any order. A `number` past
        the end gives the last page.
        """
        words = json.dumps(list(dict.fromkeys(fold(query).split())))

        def read(connection, number: int) -> tuple[list[tuple], int]:
            values = {"guild_id": guild_id, "words": words, "size": size, "start": number * size}
            rows = connection.execute(_PAGE, values).fetchall()
            if rows or not number:
                return rows, -(-rows[0][0] // size) if rows else 1
            _, pages = read(connection, 0)
            return read(connection, pages - 1)

        rows, pages = await self._db.run(lambda con: read(con, number))
        songs = [
            Heard(Track(*track), requester_name, ended_at, times)
            for _, requester_name, ended_at, times, *track in rows
        ]
        return songs, pages
