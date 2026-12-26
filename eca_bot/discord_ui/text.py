"""Text for messages. Titles and names come from strangers and never go in without safe()."""

import re

from eca_bot.model import Track

_SPECIAL = re.compile(r"[\\*_~`|\[\]<>#]")
_ADDRESS = re.compile(r"https?://[^\s<>]+")
_ADDRESS_LIMIT = 400
_NO_TITLE = "Adsız şarkı"


def clip(text: str, limit: int) -> str:
    """One line of at most `limit` characters, for places without markdown."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def safe(text: str, limit: int) -> str:
    """Like clip(), with markdown escaped, so that Discord shows it as it is written."""
    pieces = [_SPECIAL.sub(r"\\\g<0>", char) for char in " ".join(text.split())]
    if sum(map(len, pieces[: limit + 1])) <= limit:
        return "".join(pieces)
    length, kept = 1, []  # 1 for the ellipsis
    for piece in pieces:
        length += len(piece)
        if length > limit:
            break
        kept.append(piece)
    return "".join(kept) + "…"


def title_of(track: Track, limit: int = 200) -> str:
    """The title for the body of a message."""
    title = track.title.strip()
    # A queued link is called like its address until it was looked up. The brackets keep
    # Discord from adding a preview.
    if title == track.url and len(title) <= _ADDRESS_LIMIT and _ADDRESS.fullmatch(title):
        return f"<{title}>"
    return safe(title, limit) or _NO_TITLE


def format_time(seconds: float) -> str:
    """90 -> "1:30", 3723 -> "1:02:03"."""
    hours, rest = divmod(max(0, int(seconds)), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"
