"""Text for messages. Titles and names come from strangers and never go in without safe()."""

import re

from eca_bot.core.tracks import is_address, public_address, raw_title
from eca_bot.model import Track

_SPECIAL = re.compile(r"[\\*_~`|\[\]<>#]")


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


def plain_title(track: Track, limit: int) -> str:
    """The title for places where an address does not become a link."""
    return safe(raw_title(track), limit)


def title_of(track: Track, limit: int = 200, address_limit: int = 400) -> str:
    """The title for the body of a message."""
    title = track.title.strip()
    # A queued link is called like its address until it was looked up. The brackets keep
    # Discord from adding a preview.
    if title == track.url and is_address(title):
        shown, clickable = public_address(title)
        if clickable and len(shown) <= address_limit and not re.search("[<>]", shown):
            return f"<{shown}>"
    return plain_title(track, limit)
