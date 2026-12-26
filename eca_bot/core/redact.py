"""Remove secrets from text of other programs (FFmpeg, yt-dlp) before it is logged."""

import re

_SECRETS = (
    (re.compile(r"((?:cookies?|authorization)[\"']?\s*[:=]).*", re.IGNORECASE), r"\1 ..."),
    (re.compile(r"(://[^\s?#]*)[?#]\S*"), r"\1"),
    (re.compile(r"://[^\s/@]*@"), "://"),  # proxy user and password
    # HLS addresses carry their signature in the path.
    (re.compile(r"/(l?sig|signature|pot)/[^\s/]+"), r"/\1/..."),
    # Parameters torn from their address, or inside an address that is itself a
    # percent-encoded (once or more) parameter.
    (
        re.compile(r"((?:l?sig|signature|pot)(?:=|%(?:25)*3D)[\"']?)[^\s&\"']+", re.IGNORECASE),
        r"\1...",
    ),
)


def redact(text: str) -> str:
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text
