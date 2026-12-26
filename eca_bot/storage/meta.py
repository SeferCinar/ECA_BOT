"""Single facts the bot has to remember, such as that the data of v1 was imported."""

from eca_bot.storage.db import Database


class Meta:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def get(self, key: str) -> str | None:
        query = "SELECT value FROM meta WHERE key = ?"
        row = await self._db.run(lambda con: con.execute(query, (key,)).fetchone())
        return row[0] if row else None

    async def set(self, key: str, value: str) -> None:
        query = "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)"
        await self._db.run(lambda con: con.execute(query, (key, value)))
