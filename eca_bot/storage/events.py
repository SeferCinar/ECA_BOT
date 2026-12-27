"""The log as the Recorder wrote it, for reading it page by page."""

import json
from collections.abc import Collection
from dataclasses import dataclass

from eca_bot.core.events import Event
from eca_bot.core.plain import storable
from eca_bot.core.settings import BOT
from eca_bot.core.texts import fold
from eca_bot.storage.db import Database
from eca_bot.storage.recorder import LEVELS, Recorder

# With the name of the latest play that has one. Plays that were imported from v1 can have been
# written after newer ones, so the id alone does not tell which that is.
_PEOPLE = """
SELECT requester_id, requester_name FROM (
    SELECT requester_id, requester_name, row_number() OVER (
        PARTITION BY requester_id ORDER BY ended_at DESC, id DESC
    ) AS nth
    FROM plays WHERE guild_id = ? AND requester_id > 0 AND requester_name <> ''
)
WHERE nth = 1 ORDER BY fold(requester_name), requester_id"""


@dataclass(frozen=True, slots=True)
class Stored:
    id: int  # a later event has a higher one, but once the log is empty they start again at 1
    event: Event  # its data is as the Recorder wrote it


class Events:
    def __init__(self, db: Database, recorder: Recorder) -> None:
        self._db = db
        self._recorder = recorder

    async def page(
        self,
        guild_id: int,
        *,
        min_level: str = "info",
        kinds: Collection[str] = (),
        op: str | None = None,
        query: str = "",
        before: int | None = None,
        limit: int = 100,
    ) -> list[Stored]:
        """The newest first, together with the events that are about the whole bot.

        With `op`, all steps of that song, whatever their level. Without `kinds`, all kinds.
        `before` is the id of the last event of the page before this one.
        """
        await self._recorder.flush()
        wanted, values = ["(guild_id IN (?, ?) OR guild_id IS NULL)"], [guild_id, BOT]

        def one_of(column: str, allowed: Collection[str]) -> None:
            wanted.append(f"{column} IN ({', '.join('?' * len(allowed))})")
            values.extend(map(storable, allowed))

        if op is not None:
            one_of("op", [op])
        else:
            one_of("level", LEVELS[LEVELS.index(min_level) :])
        if kinds:
            one_of("kind", kinds)
        if before is not None:
            wanted.append("id < ?")
            values.append(before)
        if query:  # last, as it takes the longest
            wanted.append("instr(fold(message), ?)")
            values.append(fold(storable(query)))
        text = (
            "SELECT id, ts, level, kind, message, guild_id, op, data FROM events "
            f"WHERE {' AND '.join(wanted)} ORDER BY id DESC LIMIT ?"
        )
        rows = await self._db.run(lambda con: con.execute(text, (*values, limit)).fetchall())
        return [Stored(id, Event(*rest, json.loads(data))) for id, *rest, data in rows]

    async def people(self, guild_id: int) -> list[tuple[int, str]]:
        """Id and name of everybody who added a song that was played in this guild."""
        return await self._db.run(lambda con: con.execute(_PEOPLE, (guild_id,)).fetchall())
