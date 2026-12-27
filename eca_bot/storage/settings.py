"""The table of the settings. Which ones there are is up to core.settings."""

import json
import logging
from typing import Any

from eca_bot.storage.db import Database

logger = logging.getLogger(__name__)


class SettingsStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def load(self) -> dict[int, dict[str, Any]]:
        """All that was saved, by guild and key. What cannot be read is left out."""
        query = "SELECT guild_id, key, value FROM settings"
        rows = await self._db.run(lambda con: con.execute(query).fetchall())
        settings: dict[int, dict[str, Any]] = {}
        for guild_id, key, text in rows:
            try:
                value = json.loads(text)
            except ValueError, TypeError:
                logger.warning("the setting %s of guild %s cannot be read", key, guild_id)
                continue
            settings.setdefault(guild_id, {})[key] = value
        return settings

    async def save(self, settings: dict[int, dict[str, Any]]) -> None:
        """All of them, by guild and key like those of load(), or none if that fails."""
        query = "INSERT OR REPLACE INTO settings (guild_id, key, value) VALUES (?, ?, ?)"
        rows = [
            (guild_id, key, json.dumps(value))
            for guild_id, values in settings.items()
            for key, value in values.items()
        ]
        await self._db.run(lambda con: con.executemany(query, rows))
