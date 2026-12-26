"""Text for messages. Titles and names come from strangers and never go in without safe()."""

import re

from eca_bot.model import Track
from eca_bot.youtube.links import YOUTUBE_HOSTS

_SPECIAL = re.compile(r"[\\*_~`|\[\]<>#]")
_ADDRESS = re.compile(r"https?://\S+", re.IGNORECASE)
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


def public_address(address: str) -> tuple[str, bool]:
    """A link as everybody may see it, and whether it may be clickable.

    Whoever pasted a link may not know that its query or its user part is a key to the file.
    Such a link is only named, without "https://", or Discord would make it clickable.
    """
    scheme, _, rest = address.partition("://")
    if rest.split("/")[0].lower() in YOUTUBE_HOSTS:
        return address, True
    rest, _, _ = rest.partition("#")
    rest, query, _ = rest.partition("?")
    host, slash, path = rest.partition("/")
    user, at, host = host.rpartition("@")
    if query or at:
        return f"{host}{slash}{path}", False
    return f"{scheme}://{rest}", True


def plain_title(track: Track, limit: int) -> str:
    """The title for places where an address does not become a link."""
    title = track.title.strip()
    if _ADDRESS.fullmatch(title):
        title, _ = public_address(title)
    return safe(title, limit) or _NO_TITLE


def title_of(track: Track, limit: int = 200, address_limit: int = 400) -> str:
    """The title for the body of a message."""
    title = track.title.strip()
    # A queued link is called like its address until it was looked up. The brackets keep
    # Discord from adding a preview.
    if title == track.url and _ADDRESS.fullmatch(title):
        shown, clickable = public_address(title)
        if clickable and len(shown) <= address_limit and not re.search("[<>]", shown):
            return f"<{shown}>"
    return plain_title(track, limit)


def format_time(seconds: float) -> str:
    """90 -> "1:30", 3723 -> "1:02:03"."""
    hours, rest = divmod(max(0, int(seconds)), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"
