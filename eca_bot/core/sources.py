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
        path = await asyncio.to_thread(self._library.path, track)
        if path is None:
            raise YouTubeError("file_missing", f"not in the music folder: {track.key}")
        return Stream(str(path), {}, track, expires_at=None)

    async def related(self, video_id: str, limit: int) -> list[Track]:
        return await self._youtube.related(video_id, limit)
