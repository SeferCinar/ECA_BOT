"""Finds the songs again that the panel was shown."""

import asyncio
from collections.abc import Iterable

from eca_bot.core.commands import require_playable_address
from eca_bot.core.errors import UserError
from eca_bot.core.tracks import public_key
from eca_bot.model import Track
from eca_bot.storage.history import History
from eca_bot.storage.library import KEY_PREFIX, Library
from eca_bot.youtube.errors import TEXTS

LIMIT = 2000  # songs in memory

_UNKNOWN = "❌ Bot bu şarkıyı artık tanımıyor, adıyla ya da linkiyle ekle!"


class Catalog:
    """Browsers only send keys, those of track_view(), and never the address of a song."""

    def __init__(self, history: History, library: Library) -> None:
        self._history = history
        self._library = library
        self._shown: dict[str, Track] = {}  # by public key, the latest last

    def remember(self, tracks: Iterable[Track]) -> None:
        for track in tracks:
            key = public_key(track.key)
            self._shown.pop(key, None)
            self._shown[key] = track
        while len(self._shown) > LIMIT:
            del self._shown[next(iter(self._shown))]

    async def find(self, key: str) -> Track:
        """The song with this key. Raises a UserError if it is not known or may not be played."""
        track = self._shown.get(key) or await self._stored(key)
        if key.startswith(KEY_PREFIX):
            name = key.removeprefix(KEY_PREFIX)
            return await self._file(track or Track(key, name, source="file"))
        if track is None:
            raise UserError(_UNKNOWN)
        if track.key.startswith("url:"):  # those imported from v1 were never checked
            require_playable_address(track.url)
        return track

    async def _stored(self, key: str) -> Track | None:
        track = await self._history.track(key)
        if track is not None or not key.startswith("url#"):
            return track
        # There are few links, as nearly all songs are from YouTube.
        found = (link for link in await self._history.links() if public_key(link.key) == key)
        return next(found, None)

    async def _file(self, track: Track) -> Track:
        """The details as they are now. Only the folder tells which files there are."""
        try:
            found = await asyncio.to_thread(self._library.load, track)
        except OSError as error:
            raise UserError(TEXTS["file_unreadable"]) from error
        if found is None:
            raise UserError(TEXTS["file_missing"])
        return found[1]
