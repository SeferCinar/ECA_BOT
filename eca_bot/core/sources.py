"""Where the audio of a song comes from: the music folder or the internet."""

import asyncio

from eca_bot.model import Priority, Stream, Track
from eca_bot.storage.library import KEY_PREFIX, Library
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.errors import YouTubeError


class Sources:
    """The Resolver of the players."""

    def __init__(self, youtube: YouTube, library: Library) -> None:
        self._youtube = youtube
        self._library = library

    async def resolve(self, track: Track, priority: Priority, op: str | None) -> Stream:
        if not track.key.startswith(KEY_PREFIX):
            return await self._youtube.resolve(track, priority, op)
        try:
            found = await asyncio.to_thread(self._library.load, track)
        except OSError as error:
            raise YouTubeError("file_unreadable", f"music folder: {error}") from error
        if found is None:
            raise YouTubeError("file_missing", f"not in the music folder: {track.key}")
        path, track = found
        # Never kept for later: whoever owns the folder can change it at any time.
        return Stream(str(path), {}, track, expires_at=0.0)

    def hurry(self, track: Track) -> None:
        self._youtube.hurry(track)  # it has no job for a file

    async def related(self, video_id: str, limit: int, priority: Priority) -> list[Track]:
        return await self._youtube.related(video_id, limit, priority)

    def hurry_related(self, video_id: str) -> None:
        self._youtube.hurry_related(video_id)
