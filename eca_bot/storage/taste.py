"""What a server likes, counted from the plays of the Recorder. Only songs of YouTube: nothing
similar can be found for files and links."""

from dataclasses import dataclass

from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.history import HEARD, WENT_ON

# A song that somebody wanted tells more than one that autoplay found. Else the bot would end up
# with its own choices.
_WANTED, _AUTOPLAY, _SKIPPED = 3, 1, -1
MIN_SKIPS = 2  # fewer can be a mistake
MIN_TIMES = 2  # that a song was played, to be missed

_COLUMNS = "key, title, artist, duration, url, thumbnail, source"
_PLAYS = f"""FROM plays JOIN tracks ON key = track_key
WHERE guild_id = :guild_id AND key GLOB 'yt:*' AND {HEARD} AND NOT {WENT_ON}"""
_SCORE = f"""sum(CASE WHEN reason = 'failed' THEN 0 WHEN reason = 'skipped' THEN {_SKIPPED}
    WHEN autoplay THEN {_AUTOPLAY} ELSE {_WANTED} END)"""

_LIKED = f"""SELECT {_SCORE} AS score, {_COLUMNS} {_PLAYS} AND ended_at >= :since
GROUP BY key HAVING score > 0 ORDER BY score DESC, max(ended_at) DESC"""
_RECENT = f"SELECT DISTINCT {_COLUMNS} {_PLAYS} AND ended_at >= :since"
_UNWANTED = f"""SELECT {_COLUMNS} {_PLAYS}
GROUP BY key HAVING sum(reason = 'skipped') >= {MIN_SKIPS}
    AND sum(reason = 'skipped') * 2 > count(*)"""
_MISSED = f"""SELECT {_COLUMNS} {_PLAYS}
GROUP BY key HAVING max(ended_at) < :since AND count(*) >= {MIN_TIMES} AND {_SCORE} > 0
ORDER BY {_SCORE} DESC, max(ended_at) DESC LIMIT 100"""


@dataclass(frozen=True, slots=True)
class Likes:
    liked: list[tuple[Track, int]]  # in the period, with a score above 0, the highest first
    recent: list[Track]  # all that was played in it
    unwanted: list[Track]  # mostly skipped, whenever
    missed: list[Track]  # played several times, but not in the period; the most liked first


class Taste:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def of(self, guild_id: int, since: float) -> Likes:
        """The period goes from `since` until now. If nothing was liked in it, `liked` is about
        all the time before."""

        def read(connection) -> Likes:
            def rows(query: str, since: float = since) -> list[tuple]:
                return connection.execute(query, {"guild_id": guild_id, "since": since}).fetchall()

            return Likes(
                [(Track(*track), score) for score, *track in rows(_LIKED) or rows(_LIKED, 0.0)],
                *([Track(*row) for row in rows(query)] for query in (_RECENT, _UNWANTED, _MISSED)),
            )

        return await self._db.run(read)
