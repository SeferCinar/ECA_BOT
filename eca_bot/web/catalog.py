"""Finds the songs again that the panel was shown."""

from collections.abc import Iterable

from eca_bot.core.errors import UserError
from eca_bot.core.stored import playable, stored_track
from eca_bot.core.tracks import public_key
from eca_bot.model import Track
from eca_bot.storage.history import History
from eca_bot.storage.library import KEY_PREFIX, Library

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
        track = self._shown.get(key) or await stored_track(self._history, key)
        if track is None and key.startswith(KEY_PREFIX):  # a file that was never played
            track = Track(key, key.removeprefix(KEY_PREFIX), source="file")
        if track is None:
            raise UserError(_UNKNOWN)
        return await playable(self._library, track)
