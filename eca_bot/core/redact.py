"""Remove secrets from text of other programs (FFmpeg, yt-dlp) before it is logged."""

import re

_SECRETS = (
    (re.compile(r"((?:cookies?|authorization)[\"']?\s*[:=]).*", re.IGNORECASE), r"\1 ..."),
    (re.compile(r"(://[^\s?#]*)[?#]\S*"), r"\1"),
    (re.compile(r"://[^\s/@]*@"), "://"),  # proxy user and password
    # HLS addresses carry their signature in the path. An address that is itself a parameter
    # is percent-encoded once or more; the value ends at the next separator of that level.
    (
        re.compile(r"(/|%(?:25)*2F)(l?sig|signature|pot)\1(?:(?!\1)[^\s/])+", re.IGNORECASE),
        r"\1\2\1...",
    ),
    # Parameters torn from their address, or percent-encoded like above.
    (
        re.compile(r"((?:l?sig|signature|pot)(?:=|%(?:25)*3D)[\"']?)[^\s&\"']+", re.IGNORECASE),
        r"\1...",
    ),
)


def redact(text: str) -> str:
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text
