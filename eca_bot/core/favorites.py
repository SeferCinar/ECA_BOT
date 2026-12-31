"""Songs that people like: everybody has favorites of their own, and one list belongs to all."""

import asyncio
from contextlib import AbstractContextManager

from eca_bot.core.commands import COLLECTION_LIMIT, Commands
from eca_bot.core.errors import UserError
from eca_bot.core.playlists import Played, without_missing_files
from eca_bot.core.redact import redact
from eca_bot.core.tracks import raw_title
from eca_bot.model import Actor, Track
from eca_bot.storage.library import Library
from eca_bot.storage.marks import SHARED, MarkStore

LIMIT = COLLECTION_LIMIT  # songs of one owner

_FULL = f"❌ Favoriler dolu, en fazla {LIMIT} şarkı olabilir!"
_NOT_THERE = "❌ Bu şarkı favorilerde değil!"
_FILES_GONE = "📁 Favorilerdeki şarkıların dosyaları artık kütüphanede yok."
NO_FAVORITES = "📭 Henüz favorin yok! Kartta ❤️ düğmesine bas."
NO_SHARED = "📭 Ortak favorilerde şarkı yok! Panelden eklenir."


class Favorites:
    """`owner_id` is a user, or SHARED for the list of all.

    What somebody likes is their own business: the log has only the changes of the shared list,
    and commands that were refused.
    """

    def __init__(self, commands: Commands, store: MarkStore, library: Library) -> None:
        self._commands = commands
        self._store = store
        self._library = library

    async def tracks(self, guild_id: int, owner_id: int) -> list[Track]:
        """The newest first."""
        return await self._store.favorites(guild_id, owner_id)

    async def add(self, guild_id: int, owner_id: int, track: Track, actor: Actor) -> bool:
        """False: it was there already. Its address is not checked."""
        with self._checking("favorites_add", guild_id, actor):
            added = await self._store.add_favorite(guild_id, owner_id, track, LIMIT)
            if added is None:
                raise UserError(_FULL)
            if added and owner_id == SHARED:
                self._tell("❤️ Ortak favorilere eklendi", True, guild_id, track, actor)
            return added

    async def remove(self, guild_id: int, owner_id: int, key: str, actor: Actor) -> Track:
        """`key` may also be the one that everybody may see, see public_key()."""
        with self._checking("favorites_remove", guild_id, actor):
            track = await self._store.remove_favorite(guild_id, owner_id, key)
            if track is None:
                raise UserError(_NOT_THERE)
            if owner_id == SHARED:
                self._tell("💔 Ortak favorilerden çıkarıldı", False, guild_id, track, actor)
            return track

    async def toggle(self, guild_id: int, owner_id: int, track: Track, actor: Actor) -> bool:
        """Add the song, or remove it if it is there. Gives whether it is a favorite now."""
        if await self.add(guild_id, owner_id, track, actor):
            return True
        await self.remove(guild_id, owner_id, track.key, actor)
        return False

    async def play(self, guild_id: int, owner_id: int, actor: Actor) -> Played:
        """Queue all of them, the newest first."""
        missing = 0

        async def fetch() -> tuple[str, list[Track]]:
            nonlocal missing
            tracks = await self.tracks(guild_id, owner_id)
            if not tracks:
                raise UserError(NO_SHARED if owner_id == SHARED else NO_FAVORITES)
            there = await asyncio.to_thread(without_missing_files, self._library, tracks)
            if not there:
                raise UserError(_FILES_GONE)
            missing = len(tracks) - len(there)
            return "Ortak favoriler" if owner_id == SHARED else "Favorilerin", there

        added = await self._commands.add_tracks(guild_id, fetch, actor, action="favorites_play")
        return Played(added, missing, cut=False)

    def _checking(self, action: str, guild_id: int, actor: Actor) -> AbstractContextManager[None]:
        return self._commands.recorded(action, guild_id, actor, only_failure=True)

    def _tell(self, what: str, on: bool, guild_id: int, track: Track, actor: Actor) -> None:
        self._commands.bus.emit(
            "favorites_changed",
            redact(f"{what}: {raw_title(track)} ({actor.requester.name})"),
            guild_id=guild_id,
            track=track,
            on=on,
            via=actor.via,
            user_id=actor.requester.id,
            user_name=actor.requester.name,
        )
