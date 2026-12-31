"""The songs that autoplay leaves out, in memory: the player asks for each song it could pick."""

import asyncio
import logging

from eca_bot.core.plain import storable
from eca_bot.model import Track
from eca_bot.storage.marks import MarkStore

logger = logging.getLogger(__name__)


class Blocks:
    def __init__(self, store: MarkStore) -> None:
        self._store = store
        self._keys: dict[int, set[str]] = {}  # by guild, as they are stored
        self._changing = asyncio.Lock()

    async def load(self) -> None:
        """Called once, at the start. The bot can do without: autoplay then leaves out nothing."""
        try:
            self._keys = await self._store.all_blocks()
        except Exception:
            logger.exception("could not read the songs that autoplay leaves out")

    def has(self, guild_id: int, key: str) -> bool:
        return storable(key) in self._keys.get(guild_id, ())

    async def tracks(self, guild_id: int) -> list[Track]:
        """The newest first."""
        return await self._store.blocks(guild_id)

    async def set(self, guild_id: int, track: Track, on: bool) -> bool:
        """Gives whether that changed anything. If it cannot be saved, it raises and all stays."""
        # Shielded: a cancelled caller must not leave the change only in the database.
        return await asyncio.shield(self._change(guild_id, track, on))

    async def _change(self, guild_id: int, track: Track, on: bool) -> bool:
        async with self._changing:  # in the order of the calls, so that the last one stays
            changed = await self._store.set_block(guild_id, track, on)
            # After a load() that failed, the memory can lack what the database has.
            changed = changed or self.has(guild_id, track.key) != on
            keys = self._keys.setdefault(guild_id, set())
            if on:
                keys.add(storable(track.key))
            else:
                keys.discard(storable(track.key))
            return changed
