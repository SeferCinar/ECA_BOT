"""LRCLIB, a free collection of lyrics. It only learns the title and the artist of a song."""

import json
import re
from typing import Any

import aiohttp

from eca_bot.core.texts import fold
from eca_bot.core.tracks import is_address
from eca_bot.model import Track

URL = "https://lrclib.net/api/search"
SECONDS = 8.0
MOST_BYTES = 1024 * 1024  # up to 20 songs, each also with its times
MOST_APART = 10  # seconds between two recordings of the same song

_HEADERS = {"User-Agent": "discord-music-bot"}

# What titles say about the video and not about the song.
_ABOUT_VIDEO = re.compile(
    r"[(\[][^()\[\]]*\b(?:official|video|audio|lyrics?|visualizer|remaster(?:ed)?|hd|4k|mv|klip|clip)"
    r"\b[^()\[\]]*[)\]]",
    re.IGNORECASE,
)
_GUESTS = re.compile(
    r"[(\[]\s*(?:feat|ft)\b[^()\[\]]*[)\]]|\s(?:feat|ft)\b\.?\s.*?(?=\s[-–—]\s|$)", re.IGNORECASE
)
_DASH = re.compile(r"\s[-–—]\s")


def terms_of(track: Track) -> tuple[str, str] | None:
    """Title and artist to look for. None: the artist is not known, and without one the lyrics of
    any song with this title would be found."""
    if is_address(track.title.strip()) or "://" in track.title:
        return None
    title, artist = _bare(track.title), _bare(track.artist)
    parts = _DASH.split(title, maxsplit=1)
    if len(parts) == 2 and (not artist or _is_same_artist(parts[0], artist)):
        artist, title = artist or parts[0].strip(), parts[1].strip()
    return (title, artist) if title and artist else None


def best_of(found: list[Any], track: Track) -> str | None:
    """The lyrics among the answers of ask() that are surely those of `track`."""
    terms = terms_of(track)
    if terms is None:
        return None
    title, artist = terms
    fitting = []
    for row in found:
        if not isinstance(row, dict):
            continue
        its_title, its_artist, text = (
            value if isinstance(value := row.get(name), str) else ""
            for name in ("trackName", "artistName", "plainLyrics")
        )
        if not text.strip() or fold(_bare(its_title)) != fold(title):
            continue
        apart = _apart(row.get("duration"), track.duration)
        if apart <= MOST_APART and _is_same_artist(its_artist, artist):
            fitting.append((apart, text.strip()))
    return min(fitting, key=lambda fit: fit[0])[1] if fitting else None


async def ask(title: str, artist: str) -> list[Any]:
    """What LRCLIB has. Raises an OSError, a ClientError or a ValueError if that is not known."""
    timeout = aiohttp.ClientTimeout(total=SECONDS)
    params = {"track_name": title, "artist_name": artist}
    async with (
        aiohttp.ClientSession(timeout=timeout, headers=_HEADERS) as session,
        session.get(URL, params=params, allow_redirects=False) as answer,
    ):
        if answer.status != 200:
            raise ValueError(f"LRCLIB answered with {answer.status}")
        body = bytearray()
        async for chunk in answer.content.iter_chunked(64 * 1024):
            body += chunk
            if len(body) > MOST_BYTES:
                raise ValueError("the answer of LRCLIB is too large")
    found = json.loads(body)
    if not isinstance(found, list):
        raise ValueError("the answer of LRCLIB is no list")
    return found


def _bare(text: str) -> str:
    return " ".join(_GUESTS.sub("", _ABOUT_VIDEO.sub("", text)).split())


def _is_same_artist(one: str, other: str) -> bool:
    """One of them can name more artists, or be the name of a channel."""
    one, other = fold(one).strip(), fold(other).strip()
    return bool(one and other) and (one in other or other in one)


def _apart(duration: object, wanted: int | None) -> float:
    """How many seconds lie between the two. The most that is allowed if one is not known."""
    if not wanted or not isinstance(duration, int | float) or duration <= 0:
        return MOST_APART
    return abs(duration - wanted)
