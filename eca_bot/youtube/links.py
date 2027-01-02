"""Recognise what a user typed or pasted into /play."""

import ipaddress
import re
import socket
from dataclasses import dataclass
from urllib.parse import SplitResult, parse_qs, urlsplit


@dataclass(frozen=True, slots=True)
class Video:
    id: str


@dataclass(frozen=True, slots=True)
class Collection:
    id: str  # playlist id or browse id (album)


@dataclass(frozen=True, slots=True)
class OtherUrl:
    url: str


@dataclass(frozen=True, slots=True)
class Text:
    query: str


YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)
_LOCAL_NAMES = (".local", ".internal", ".localhost", ".localdomain")
# Global according to `ipaddress`, but site-local or able to hold any IPv4 address.
_LOCAL_NETWORKS = tuple(
    map(ipaddress.ip_network, ("fec0::/10", "::/96", "::ffff:0:0:0/96", "64:ff9b::/96"))
)
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_LIST_ID = re.compile(r"[A-Za-z0-9_-]+")
_MAX_LIST_ID = 100  # characters, more than twice those of the longest known ones


def parse(text: str) -> Video | Collection | OtherUrl | Text:
    query = text.strip()
    link = query
    if link.startswith("<") and link.endswith(">"):  # Discord's "no preview" wrapping
        link = link[1:-1]
    if link.split("/")[0].lower() in YOUTUBE_HOSTS:
        link = f"https://{link}"
    if len(link.split()) != 1:
        return Text(query)
    try:
        url = urlsplit(link)
        host = url.hostname
    except ValueError:
        return Text(query)
    if url.scheme not in ("http", "https") or not host:
        return Text(query)
    if host in YOUTUBE_HOSTS:
        return _youtube(url, host) or OtherUrl(link)
    return OtherUrl(link)


def is_video_id(text: str) -> bool:
    return _VIDEO_ID.fullmatch(text) is not None


def is_list_id(text: str) -> bool:
    """Whether this could be the id of a playlist or an album."""
    return len(text) <= _MAX_LIST_ID and _LIST_ID.fullmatch(text) is not None


def host_of(url: str) -> str:
    """The host as programs that open `url` see it, or "" if they might disagree about it."""
    host = urlsplit(url).hostname or ""
    # Some programs end the host at a backslash, and some decode percent signs in it.
    if "\\" in url or "%" in host or not host.isprintable():
        return ""
    if not host.isascii():
        try:
            host = host.encode("idna").decode().lower()  # "１２７。0.0.1" is 127.0.0.1
        except UnicodeError:
            return ""
    return host.rstrip(".")


def is_public(host: str) -> bool:
    """False for this machine and its network, as far as the name tells: nothing is looked up."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            address = ipaddress.ip_address(socket.inet_aton(host))  # 127.1, 0x7f.1, 2130706433
        except OSError:
            return "." in host and not host.endswith(_LOCAL_NAMES)
    if any(address in network for network in _LOCAL_NETWORKS):
        return False
    return address.is_global and not address.is_multicast


def _youtube(url: SplitResult, host: str) -> Video | Collection | None:
    path = [part for part in url.path.split("/") if part]
    params = parse_qs(url.query)
    match path:
        case [video_id, *_] if host == "youtu.be":
            return _video(video_id)
        case _ if host == "youtu.be":
            return None
        # A video inside a list means that one song: radio lists run to hundreds.
        case ["watch"] if "v" in params:
            return _video(params["v"][0])
        case ["watch" | "playlist"] if "list" in params:
            return _collection(params["list"][0])
        case ["shorts" | "live" | "embed", video_id, *_]:
            return _video(video_id)
        case ["browse", browse_id]:
            return _collection(browse_id)
    return None


def _video(video_id: str) -> Video | None:
    return Video(video_id) if is_video_id(video_id) else None


def _collection(list_id: str) -> Collection | None:
    return Collection(list_id) if _LIST_ID.fullmatch(list_id) else None
