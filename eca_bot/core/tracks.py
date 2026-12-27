"""What of a song everybody may see. The address of one can be a key to its file."""

import hashlib
import re
from dataclasses import replace

from eca_bot.core.redact import redact
from eca_bot.model import Track
from eca_bot.youtube.links import YOUTUBE_HOSTS

_ADDRESS = re.compile(r"https?://\S+", re.IGNORECASE)
_NO_TITLE = "Adsız şarkı"


def is_address(text: str) -> bool:
    return _ADDRESS.fullmatch(text) is not None


def public_address(address: str) -> tuple[str, bool]:
    """A link as everybody may see it, and whether it may be clickable.

    Whoever pasted a link may not know that its query, its user part or a signature in
    its path is a key to the file. Such a link is only named, without "https://", or Discord
    would make it clickable.
    """
    scheme, _, rest = address.partition("://")
    if rest.split("/")[0].lower() in YOUTUBE_HOSTS:
        return address, True
    rest, _, _ = rest.partition("#")
    rest, query, _ = rest.partition("?")
    host, slash, path = rest.partition("/")
    user, at, host = host.rpartition("@")
    named = f"{host}{slash}{path}"
    shown = redact(named)
    if query or at or shown != named:
        return shown, False
    return f"{scheme}://{rest}", True


def public_key(key: str) -> str:
    """The key of a song as everybody may see it: that of a link contains the whole address.

    One that says too much becomes a hash, which always is the same for the same key.
    """
    address = key.removeprefix("url:")
    if address == key or public_address(address)[0] == address:
        return key
    return "url#" + hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


def public_track(track: Track) -> Track:
    """`track` for the log. Of an address that says too much only the name is left, which nobody
    takes for a link, and the key is the one that the panel knows."""

    def shown(text: str) -> str:
        return public_address(text)[0] if text and is_address(text) else text

    return replace(
        track,
        key=public_key(track.key),
        title=shown(track.title and track.title.strip()),
        url=shown(track.url),
        # Those of YouTube are never secret.
        thumbnail=track.thumbnail if track.key.startswith("yt:") else shown(track.thumbnail),
    )


def raw_title(track: Track) -> str:
    """The title for places without markdown. An address is shown without its secrets."""
    title = track.title.strip()
    if is_address(title):
        title, _ = public_address(title)
    return title or _NO_TITLE
