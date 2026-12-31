"""The lyrics of a song: YouTube Music has most, LRCLIB helps out."""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from eca_bot.core.answers import Answers
from eca_bot.core.errors import UserError
from eca_bot.core.lrclib import best_of, terms_of
from eca_bot.model import Track
from eca_bot.youtube.client import Lyrics, YouTube
from eca_bot.youtube.errors import YouTubeError

logger = logging.getLogger(__name__)

KEPT_SONGS = 50
FOUND_SECONDS = 24 * 3600.0
MISSING_SECONDS = 3600.0  # somebody may add them

_NONE = "🔍 Bu şarkının sözleri bulunamadı."
_FAILED = "❌ Sözler şu an alınamadı, birazdan tekrar dene."
_YOUTUBE = "yt:"


class NoLyrics(UserError):
    """The song surely has none, asking again leads to the same."""


class LyricsFinder:
    def __init__(self, youtube: YouTube, ask: Callable[[str, str], Awaitable[list[Any]]]) -> None:
        """`ask` is lrclib.ask()."""
        self._youtube = youtube
        self._ask = ask
        self._answers = Answers(
            lambda lyrics: MISSING_SECONDS if lyrics is None else FOUND_SECONDS, KEPT_SONGS
        )

    async def of(self, track: Track) -> Lyrics:
        """Raises NoLyrics, or another UserError if they could not be asked for."""
        lyrics = await self._answers.get(track.key, lambda: self._look(track))
        if lyrics is None:
            raise NoLyrics(_NONE)
        return lyrics

    async def _look(self, track: Track) -> Lyrics | None:
        """None: both sources surely have none."""
        failed = False
        if track.key.startswith(_YOUTUBE):
            try:
                lyrics = await self._youtube.lyrics(track.key.removeprefix(_YOUTUBE))
            except YouTubeError as error:
                logger.info("YouTube Music gave no lyrics: %s", error)
                failed = True
            else:
                if lyrics is not None:
                    return lyrics
        if (terms := terms_of(track)) is not None:
            try:
                text = best_of(await self._ask(*terms), track)
            except (aiohttp.ClientError, OSError, ValueError, RecursionError) as error:
                logger.warning("LRCLIB gave no lyrics: %s", type(error).__name__)
                failed = True
            else:
                if text is not None:
                    return Lyrics(text, "LRCLIB")
        if failed:
            raise UserError(_FAILED)
        return None
