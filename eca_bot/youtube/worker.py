"""The YouTube process: one JSON request per line on stdin, one JSON answer per line on stdout.

Started by client.py, which can kill it at any time; it keeps nothing worth saving. yt-dlp and
ytmusicapi are imported only here, on first use, so their memory goes away with the process.
"""

import functools
import http.client
import io
import json
import os
import queue
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO
from urllib.parse import parse_qs, urlsplit

from eca_bot.core.redact import redact
from eca_bot.youtube import links
from eca_bot.youtube.errors import ACCESS_PROBLEMS, classify

SOCKET_TIMEOUT = 15
TEXT_LIMIT = 500
MIX_LIMIT = 50  # mixes never end
ADDRESS_TRIES = 4  # how often YouTube is asked for an address that works
HOME_ROWS = 6  # YouTube Music gives three at once
# Seconds for all requests of one look around YouTube Music. Clearly less than the client gives a
# job: it would end this process, and the song that is looked up next to it with it.
BROWSE_LIMIT = 20
OPENING_LIMIT = 8  # seconds to wait for an address that opens later
COOKIE_HEADER = "# Netscape HTTP Cookie File"
# With LOGIN_INFO and one of these yt-dlp takes cookies for those of an account.
LOGIN_COOKIES = ("SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID")
CHECKED_VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"  # one that will stay

# yt-dlp loads its plugins in the first YoutubeDL. Two at once would load them twice, and the
# PO token plugin does not survive that.
_CREATE_LOCK = threading.Lock()

# What browses has `on` here. See _make_parsers_lenient().
_BROWSING = threading.local()

Probe = Callable[[str, dict], int]


class Unplayable(Exception):
    pass


class Refused(Unplayable):
    """YouTube gave addresses, but none of them works. The next answer can be better."""


# --- Mapping: plain functions, no network and no yt-dlp ---


def candidates(info: dict) -> list[dict]:
    """The formats worth trying, best first. Only the best sort that exists is returned."""
    formats = [
        item
        for item in reversed(info.get("formats") or [])  # yt-dlp sorts from worst to best
        if item.get("url") and item.get("acodec") != "none" and not item.get("has_drm")
    ]
    plain = [item for item in formats if item.get("protocol") in ("http", "https")]
    hls = [item for item in formats if item.get("protocol") in ("m3u8", "m3u8_native")]

    def audio(items: list[dict]) -> list[dict]:
        return [item for item in items if item.get("vcodec") == "none"]

    def smallest_first(items: list[dict]) -> list[dict]:
        unknown = float("inf")
        return sorted(items, key=lambda i: (i.get("height") or unknown, i.get("tbr") or unknown))

    return audio(plain) or audio(hls) or smallest_first(plain) or smallest_first(hls)


def accepted_format(info: dict, probe: Probe) -> dict:
    """The best format whose address works.

    YouTube opens the addresses of some clients only seconds after it gave them. yt-dlp says
    when, mostly a little too late, so they are tried until then.
    """
    found = candidates(info)
    if not found:
        raise Unplayable("Requested format is not available")
    now = time.time()
    # yt-dlp cuts off the fraction, hence the second more.
    opening = max(item.get("available_at") or 0 for item in found) + 1
    end = min(opening, now + OPENING_LIMIT) if opening > now + 1 else now
    while True:
        for item in found:
            if probe(item["url"], item.get("http_headers") or {}) in (200, 206):
                return item
        if time.time() >= end:
            raise Refused("HTTP Error 403: Forbidden")
        time.sleep(1)


def first_playable(
    attempts: Sequence[Callable[[], dict]], probe: Probe, *, hurry: bool = False
) -> tuple[dict, dict]:
    """Info and format of the first attempt whose address really answers.

    The same attempt can be given several times. It is repeated only while its addresses
    are refused, any other failure would come again. In a `hurry` all attempts left are made
    at once as soon as one is refused.
    """
    failure: Exception = Unplayable("nothing to try")
    hopeless = []
    for index, attempt in enumerate(attempts, 1):
        if attempt in hopeless:
            continue
        try:
            info = attempt()
            return info, accepted_format(info, probe)
        except Exception as error:
            if classify(str(error)) in ("network", "timeout"):
                raise  # would only fail again, and slowly
            print(f"attempt failed: {error_text(error)}", file=sys.stderr)
            failure = error
            if not isinstance(error, Refused):
                hopeless.append(attempt)
            elif hurry and index < len(attempts):
                return _fastest_playable(attempts[index:], probe)
    raise failure


def _fastest_playable(attempts: Sequence[Callable[[], dict]], probe: Probe) -> tuple[dict, dict]:
    """The first success of attempts made at the same time, or the failure of the last one.

    Those still going on then cannot be stopped; what they find is dropped.
    """
    results: queue.SimpleQueue = queue.SimpleQueue()

    def make(attempt: Callable[[], dict]) -> None:
        try:
            results.put((attempt, first_playable([attempt], probe), None))
        except Exception as error:
            results.put((attempt, None, error))

    for attempt in attempts:
        threading.Thread(target=make, args=(attempt,), daemon=True).start()
    failures = {}
    for _ in attempts:
        attempt, found, error = results.get()
        if error is None:
            return found
        failures[attempt] = error
    raise failures[attempts[-1]]


def stream_answer(track: dict, info: dict, chosen: dict) -> dict:
    """What a Stream is made of. Fields the track already has win over yt-dlp's."""
    title = track.get("title")
    if not title or title == track.get("url"):
        # yt-dlp adds the time to the title of a live stream, but not to `fulltitle`.
        title = info.get("fulltitle") or info.get("title") or title or ""
    return {
        "url": chosen["url"],
        "headers": dict(chosen.get("http_headers") or {}),
        "expires_at": expires_at(chosen["url"]),
        "track": track
        | {
            "title": title,
            "artist": track.get("artist") or artist_of(info),
            "duration": None
            if info.get("is_live")
            else _seconds(info.get("duration")) or track.get("duration"),
            "url": track.get("url") or info.get("webpage_url") or "",
            "thumbnail": track.get("thumbnail")
            or thumbnail_of(info.get("thumbnails"), _video_id(track["key"])),
        },
    }


def track_from_music(item: dict, cover: list[dict] | None = None) -> dict | None:
    """A song of ytmusicapi; None if it cannot be played. `cover` is the album's picture."""
    video_id = item.get("videoId")
    if not video_id or item.get("isAvailable") is False:
        return None
    return {
        "key": f"yt:{video_id}",
        "title": item.get("title") or "",
        "artist": _names(item.get("artists")),
        "duration": _seconds(item.get("duration_seconds") or item.get("length")),
        "url": f"https://music.youtube.com/watch?v={video_id}",
        "thumbnail": thumbnail_of(
            item.get("thumbnails") or item.get("thumbnail") or cover, video_id
        ),
    }


def card_from_music(item: dict) -> dict | None:
    """A song, album or playlist of YouTube Music; None for all else, like artists."""
    if not isinstance(item, dict):
        return None
    title, page = item.get("title"), item.get("browseId") or ""
    if not isinstance(title, str) or not title.strip():
        return None
    if item.get("videoId"):
        track = track_from_music(item)
        return {"kind": "song", "track": track} if track else None
    if page.startswith("MPRE"):
        kind, ref = "album", page
        details = [item.get("type"), _names(item.get("artists")), item.get("year")]
    else:
        kind = "playlist"
        ref = item.get("playlistId") or (page.removeprefix("VL") if page.startswith("VL") else "")
        author, count = item.get("author"), item.get("itemCount")
        # The home page only has all details in one text.
        details = [item.get("description") or author, f"{count} şarkı" if count else None]
    if not links.is_list_id(ref):
        return None
    return {
        "kind": kind,
        "ref": ref,
        "title": title,
        # The type of an album can be the name of its artist.
        "subtitle": " · ".join(dict.fromkeys(filter(None, details))),
        "thumbnail": thumbnail_of(item.get("thumbnails")),
    }


def cards_from_music(items: Iterable[dict]) -> list[dict]:
    """What is not as expected about an item only costs its own card."""
    cards = []
    for item in items:
        try:
            card = card_from_music(item)
        except Exception as error:
            print(f"left out a card of YouTube Music: {error_text(error)}", file=sys.stderr)
            continue
        if card:
            cards.append(card)
    return cards


def track_from_entry(entry: dict | None) -> dict | None:
    """An entry of a flat yt-dlp list; None if the video is gone."""
    video_id = (entry or {}).get("id")
    if not video_id or entry.get("title") in ("[Deleted video]", "[Private video]"):
        return None
    return {
        "key": f"yt:{video_id}",
        "title": entry.get("title") or "",
        "artist": artist_of(entry),
        "duration": _seconds(entry.get("duration")),
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "thumbnail": thumbnail_of(entry.get("thumbnails"), video_id),
    }


def artist_of(info: dict) -> str:
    if info.get("artists"):
        return ", ".join(info["artists"])
    channel = info.get("channel") or info.get("uploader") or ""
    return info.get("artist") or channel.removesuffix(" - Topic")


def thumbnail_of(thumbnails: list[dict] | None, video_id: str = "") -> str:
    """A picture about 500 pixels wide."""
    sizes = [(item.get("width") or 0, item["url"]) for item in thumbnails or [] if item.get("url")]
    for _, url in sizes:
        if "googleusercontent.com/" in url and re.search(r"=w\d+-h\d+", url):
            return re.sub(r"=w\d+-h\d+", "=w544-h544", url)  # served in any size
    if fitting := [size for size in sizes if 300 <= size[0] <= 720]:
        return max(fitting)[1]
    if video_id:
        return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
    return max(sizes)[1] if sizes else ""


def expires_at(url: str) -> float | None:
    parts = urlsplit(url)
    value = parse_qs(parts.query).get("expire", [""])[0]
    if not value and (in_path := re.search(r"/expire/(\d+)/", parts.path)):  # HLS
        value = in_path[1]
    return float(value) if value.isdecimal() else None


def _names(artists: list[dict] | None) -> str:
    return ", ".join(artist["name"] for artist in artists or [] if artist.get("name"))


def _seconds(value: float | str | None) -> int | None:
    """Seconds from a number or from "1:02:03"; None if unknown."""
    if isinstance(value, str):
        total = 0
        for part in value.split(":"):
            if not part.isdecimal():
                return None
            total = total * 60 + int(part)
        value = total
    return round(value) if value else None


def _video_id(key: str) -> str:
    return key.removeprefix("yt:") if key.startswith("yt:") else ""


def _playlist_url(ref: str) -> str:
    if ref.startswith("MPRE"):
        return f"https://music.youtube.com/browse/{ref}"
    # The mix of a video has no page of its own, only one next to that video.
    if mix := re.fullmatch(r"RD(?:AMVM)?([\w-]{11})", ref):
        return f"https://www.youtube.com/watch?v={mix[1]}&list=RD{mix[1]}"
    return f"https://www.youtube.com/playlist?list={ref}"


def _tracks(found: Iterable[dict | None], limit: int) -> list[dict]:
    return [track for track in found if track][:limit]


def clean_cookies(text: str) -> str | None:
    """Only the valid lines of a cookies.txt: yt-dlp prints the others, secrets included."""
    valid = [line for line in text.splitlines() if _cookie_fields(line) is not None]
    return "\n".join([COOKIE_HEADER, *valid, ""]) if valid else None


def has_login(cookies: str) -> bool:
    """Whether yt-dlp takes them for those of a YouTube account. Does not load it."""
    values = {}
    for line in cookies.splitlines():
        if (fields := _cookie_fields(line)) is None:
            continue
        domain, _, path, _, expires, name, value = fields
        if domain.removeprefix(".") not in ("youtube.com", "www.youtube.com") or path != "/":
            continue
        over = int(float(expires or 0))  # 0: with the browser
        # Of two lines for the same cookie the last one counts.
        values[domain, name] = value if not over or over > time.time() else ""
    names = {name for (_, name), value in values.items() if value}
    return "LOGIN_INFO" in names and not names.isdisjoint(LOGIN_COOKIES)


def _cookie_fields(line: str) -> list[str] | None:
    """None unless yt-dlp can load the line: its errors would quote it."""
    fields = line.removeprefix("#HttpOnly_").split("\t")
    if len(fields) != 7 or not all(text.isascii() and text.isprintable() for text in fields):
        return None
    domain, with_subdomains, _, _, expires, name, _ = fields
    if domain.startswith("#") or (with_subdomains == "TRUE") != domain.startswith("."):
        return None
    if not re.fullmatch(r"([0-9]{1,20}(\.[0-9]{1,20})?)?", expires) or name != name.strip():
        return None
    return fields


def error_text(error: Exception) -> str:
    text = str(error).removeprefix("ERROR: ")
    if not isinstance(error, Unplayable) and type(error).__name__ != "DownloadError":
        text = f"{type(error).__name__}: {text}"
    return _short(text)


def _short(text: str) -> str:
    return " ".join(redact(text).split())[:TEXT_LIMIT]


# --- The parsers of ytmusicapi, which fail for a whole page if one card is odd ---


@functools.cache
def _make_parsers_lenient() -> None:
    """While browsing, an odd card is left out before our mapping would see it.

    Everything else gets the error as before, and asks yt-dlp then: the second result of a search
    must not be taken for the first. A test tells if ytmusicapi does not use these names any more.
    """
    from ytmusicapi.mixins import browsing, search

    browsing.parse_mixed_content = _lenient(browsing.parse_mixed_content, _parse_rows)
    search.parse_search_results = _lenient(search.parse_search_results, _parse_results)


def _lenient(parse: Callable, parse_apart: Callable) -> Callable:
    def parse_all(items: list, *args, **options) -> list[dict]:
        if getattr(_BROWSING, "on", False):
            return parse_apart(lambda some: parse(some, *args, **options), items)
        return parse(items, *args, **options)

    return parse_all


def _parse_results(parse: Callable, results: list) -> list[dict]:
    # Never twice: the parser changes what it is given.
    return [item for result in results for item in _parsed(parse, result)]


def _parse_rows(parse: Callable, rows: list) -> list[dict]:
    """The rows of the home page. Of one that cannot be parsed, the cards that can."""
    found = []
    for row in rows:
        try:
            found += parse([row])
        except Exception:
            alone = [item for part in _with_one_card(row) for item in _parsed(parse, part)]
            if alone:
                cards = [card for item in alone for card in item["contents"]]
                found.append({"title": alone[0]["title"], "contents": cards})
    return found


def _with_one_card(row: dict) -> list[dict]:
    """The row once for each of its cards."""
    if not isinstance(row, dict):
        return []
    return [
        {name: content | {place: [card]}}
        for name, content in row.items()
        if isinstance(content, dict)
        for place in ("contents", "items")  # the second one in a grid
        if isinstance(content.get(place), list)
        for card in content[place]
    ]


def _parsed(parse: Callable, item: dict) -> list[dict]:
    """What becomes of this one item. Nothing if it is odd."""
    try:
        return parse([item])
    except Exception as error:
        text = _short(f"{type(error).__name__}: {_without_page(error)}")
        print(f"left out a card of YouTube Music: {text}", file=sys.stderr)
        return []


def _without_page(error: Exception) -> str:
    """ytmusicapi quotes the whole page. A title there could be taken for a problem."""
    return str(error).partition(" on ")[0]


# --- Links to other sites ---


def addresses_of(host: str) -> set[str]:
    """All IP addresses of `host`. This can take long; the client's timer is the limit."""
    return {info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}


def require_public(url: str, lookup: Callable[[str], Iterable[str]]) -> None:
    """Refuse what would open a file or something in the network of this machine.

    This is no complete protection. Redirects are followed unchecked, by yt-dlp and by FFmpeg,
    and so are the addresses inside a playlist; and a name can point elsewhere the next time.
    """
    try:
        web, host = url.lower().startswith(("http://", "https://")), links.host_of(url)
    except ValueError:
        web, host = False, ""
    if not web or not links.is_public(host):
        raise Unplayable("this is not a public address")
    try:
        found = list(lookup(host))
    except OSError as error:
        raise urllib.error.URLError(error) from error
    if not found or not all(map(links.is_public, found)):
        raise Unplayable("the name of the host is not a public address")


# --- Work ---


@dataclass(frozen=True, slots=True)
class Settings:
    cookies: str | None = field(default=None, repr=False)  # content of cookies.txt
    pot_url: str | None = None
    proxy: str | None = field(default=None, repr=False)
    js_runtime: str = "deno"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        return cls(
            cookies=_read_cookies(env.get("ECA_YOUTUBE_COOKIES")),
            pot_url=env.get("ECA_YOUTUBE_POT_URL") or None,
            proxy=env.get("ECA_YOUTUBE_PROXY") or None,
            js_runtime=env.get("ECA_JS_RUNTIME") or "deno",
        )


def _read_cookies(path: str | None) -> str | None:
    if not path:
        return None
    try:
        cookies = clean_cookies(Path(path).read_text("utf-8-sig", errors="replace"))
    except FileNotFoundError:
        return None
    except OSError as error:
        print(f"cannot read the cookie file: {type(error).__name__}", file=sys.stderr)
        return None
    if cookies is None:
        print("the cookie file has no usable line", file=sys.stderr)
    return cookies


class Log:
    """yt-dlp's logger. Errors arrive as exceptions, so only warnings are kept."""

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def debug(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        self.warnings.append(_short(message))

    info = error = debug


class Service:
    """The operations of the protocol; each runs on a thread of its own."""

    def __init__(
        self, settings: Settings, lookup: Callable[[str], Iterable[str]] | None = None
    ) -> None:
        self._settings = settings
        self._lookup = lookup or addresses_of
        self._music: dict = {}  # by language
        self._music_lock = threading.Lock()
        proxy = settings.proxy
        handlers = [urllib.request.ProxyHandler({"http": proxy, "https": proxy})] if proxy else []
        self._opener = urllib.request.build_opener(*handlers)

    def resolve(self, log: Log, track: dict, hurry: bool = False) -> dict:
        """With `hurry` somebody waits for the song: more requests at once are fine."""
        if video_id := _video_id(track["key"]):
            url = f"https://www.youtube.com/watch?v={video_id}"
            # Addresses of this client mostly work, and another answer mostly helps if not.
            # Those of the default clients open only after some seconds, but for more videos.
            simple = {"youtube": {"player_client": ["visionos"]}}

            def ask() -> dict:
                return self._formats(url, log, extractor_args=simple)

            def ask_others() -> dict:
                return self._ask_default_clients(url, log)

            attempts = [ask] * ADDRESS_TRIES + [ask_others]
            found = first_playable(attempts, self.probe, hurry=hurry)
            return stream_answer(track, *found)

        require_public(track["url"], self._lookup)
        info = self.extract(
            track["url"], log, noplaylist=True, playlist_items="1", format="bestaudio/best"
        )
        while "entries" in info:
            info = next((entry for entry in info["entries"] if entry), None)
            if info is None:
                raise Unplayable("no playable content at this address")
        require_public(info.get("url") or "", self._lookup)
        return stream_answer(track, info, info)

    def search(self, log: Log, query: str, limit: int) -> dict:
        def songs() -> list[dict]:
            found = self.music().search(query, filter="songs", limit=limit)
            return _tracks(map(track_from_music, found), limit)

        return {
            "tracks": self._or_none(songs) or self._flat(f"ytsearch{limit}:{query}", log, limit)[1]
        }

    def related(self, log: Log, video_id: str, limit: int) -> dict:
        own_key = f"yt:{video_id}"

        def others(tracks: list[dict]) -> list[dict]:
            return [track for track in tracks if track["key"] != own_key][:limit]

        def radio() -> list[dict]:
            found = self.music().get_watch_playlist(videoId=video_id, radio=True, limit=limit + 1)
            return others(_tracks(map(track_from_music, found["tracks"]), limit + 1))

        tracks = self._or_none(radio)
        if not tracks:
            tracks = others(self._flat(_playlist_url(f"RD{video_id}"), log, limit + 1)[1])
        return {"tracks": tracks}

    def collection(self, log: Log, ref: str, limit: int) -> dict:
        ref = ref.removeprefix("VL")
        is_mix = ref.startswith("RD") and not ref.startswith("RDCLAK")
        if is_mix:
            limit = min(limit, MIX_LIMIT)

        def music() -> tuple[str, list[dict]]:
            if is_mix:
                found = self.music().get_watch_playlist(playlistId=ref, limit=limit)
            elif ref.startswith("MPRE"):
                found = self.music().get_album(ref)
            else:
                found = self.music().get_playlist(ref, limit=limit)
            cover = found.get("thumbnails")
            tracks = _tracks((track_from_music(item, cover) for item in found["tracks"]), limit)
            title = found.get("title") or ""
            if is_mix and tracks:
                title = f"Mix - {tracks[0]['title']}"
            return title, tracks

        title, tracks = self._or_none(music) or ("", [])
        if not tracks:
            title, tracks = self._flat(_playlist_url(ref), log, limit, cookies=True)
        return {"title": title, "tracks": tracks}

    def home(self, log: Log) -> dict:
        """The rows of the home page of YouTube Music that have a card."""
        rows = self._browse(lambda music: music.get_home(limit=HOME_ROWS), "tr")
        sections = [
            {"title": row["title"] or "", "cards": cards}
            for row in rows
            if (cards := cards_from_music(row["contents"]))
        ]
        if not sections:  # there always are some
            raise LookupError("no card on the home page of YouTube Music")
        return {"sections": sections}

    def find(self, log: Log, query: str, kind: str, limit: int) -> dict:
        """`kind` is "songs", "albums" or "playlists"."""
        found = self._browse(lambda music: music.search(query, filter=kind, limit=limit))
        # Above them there can be a best match of any kind.
        cards = [card for card in cards_from_music(found) if f"{card['kind']}s" == kind]
        return {"cards": cards[:limit]}

    def lyrics(self, log: Log, video_id: str) -> dict:
        """`text` is None if YouTube Music has none."""

        def ask(music) -> dict | None:
            place = music.get_watch_playlist(videoId=video_id, limit=1).get("lyrics")
            return music.get_lyrics(place) if place else None

        found = self._browse(ask) or {}
        text = (found.get("lyrics") or "").strip()
        source = (found.get("source") or "").strip().removeprefix("Source: ") if text else ""
        return {"text": text or None, "source": source}

    def check(self, log: Log) -> dict:
        """What is wrong with our access to YouTube, if anything, and whether the cookies are those
        of an account. An error if the first stays open.

        Asks for one video, and does not try its addresses.
        """
        problem = failure = None
        try:
            self._ask_default_clients(CHECKED_VIDEO, log)
        except Exception as error:
            problem, failure = classify(error_text(error)), error
        # Even if the video opens: YouTube answers then as if we had no account.
        if any(classify(warning) == "cookies" for warning in log.warnings):
            problem = "cookies"
        if failure is not None and problem not in ACCESS_PROBLEMS:
            raise failure
        return {"problem": problem, "login": has_login(self._settings.cookies or "")}

    def probe(self, url: str, headers: dict) -> int:
        """HTTP status of the address; URLError if there is no answer.

        Asks for the whole song, as FFmpeg will, and closes the connection unread: some
        addresses of YouTube give their first bytes and refuse everything else.
        """
        request = urllib.request.Request(url, headers={**headers, "Range": "bytes=0-"})
        try:
            with self._opener.open(request, timeout=SOCKET_TIMEOUT) as response:
                return response.status
        except urllib.error.HTTPError as error:
            error.close()
            return error.code
        except urllib.error.URLError:
            raise
        except (OSError, http.client.HTTPException) as error:
            raise urllib.error.URLError(str(error)) from error

    def extract(self, url: str, log: Log, *, cookies: bool = False, **options) -> dict:
        options |= {
            "logger": log,
            "color": "never",
            "socket_timeout": SOCKET_TIMEOUT,
            "extractor_retries": 1,  # all retries together must fit in one job
            "js_runtimes": {self._settings.js_runtime: {}},
        }
        if self._settings.proxy:
            options["proxy"] = self._settings.proxy
        if cookies and self._settings.cookies:
            # yt-dlp writes its cookies back at the end. A copy in memory for each call keeps
            # the real file unchanged and leaves nothing on the disk if the worker is killed.
            options["cookiefile"] = io.StringIO(self._settings.cookies)
        with _CREATE_LOCK:
            import yt_dlp

            downloader = yt_dlp.YoutubeDL(options)
        with downloader as ydl:
            return ydl.extract_info(url, download=False)

    def music(self, language: str = "en"):
        """ytmusicapi. What we look for in its texts is English, so another language is only for
        pages that are shown as they are."""
        with self._music_lock:
            if language not in self._music:
                import requests
                import ytmusicapi

                _make_parsers_lenient()
                session = requests.Session()
                session.request = functools.partial(session.request, timeout=SOCKET_TIMEOUT)
                proxy = self._settings.proxy
                self._music[language] = ytmusicapi.YTMusic(
                    requests_session=session,
                    proxies={"http": proxy, "https": proxy} if proxy else None,
                    language=language,
                    location="TR",
                )
            return self._music[language]

    def _ask_default_clients(self, url: str, log: Log) -> dict:
        """With all we have: cookies and PO token."""
        args = {}
        if self._settings.pot_url:
            args["youtubepot-bgutilhttp"] = {"base_url": [self._settings.pot_url]}
        return self._formats(url, log, extractor_args=args, cookies=True)

    def _formats(self, url: str, log: Log, **options) -> dict:
        # The choice is ours, so yt-dlp only has to pick something. Its own selection could
        # download a piece of a format first.
        def anything(context: dict) -> list[dict]:
            return context["formats"][-1:]

        return self.extract(url, log, noplaylist=True, format=anything, **options)

    def _flat(self, url: str, log: Log, limit: int, **options) -> tuple[str, list[dict]]:
        info = self.extract(
            url, log, extract_flat="in_playlist", playlist_items=f"1:{limit}", **options
        )
        tracks = _tracks(map(track_from_entry, info.get("entries") or []), limit)
        return info.get("title") or "", tracks

    def _browse(self, ask: Callable, language: str = "en") -> list[dict]:
        """yt-dlp cannot do this, so what goes wrong is an error.

        If it takes too long, its thread ends some time later; what it finds is dropped.
        """
        results: queue.SimpleQueue = queue.SimpleQueue()

        def work() -> None:
            _BROWSING.on = True  # in this thread, which does nothing else
            try:
                results.put((ask(self.music(language)), None))
            except Exception as error:
                results.put((None, error))

        threading.Thread(target=work, daemon=True).start()
        try:
            found, error = results.get(timeout=BROWSE_LIMIT)
        except queue.Empty:
            raise TimeoutError(f"YouTube Music timed out after {BROWSE_LIMIT} s") from None
        if isinstance(error, LookupError):
            raise LookupError(_without_page(error))
        if error is not None:
            raise error
        return found

    @staticmethod
    def _or_none(ask_ytmusicapi: Callable):
        """ytmusicapi breaks in many ways when YouTube changes; yt-dlp is asked then."""
        try:
            return ask_ytmusicapi()
        except Exception as error:
            print(f"ytmusicapi failed: {error_text(error)}", file=sys.stderr)
            return None


# --- Protocol ---

OPERATIONS = ("resolve", "search", "collection", "related", "home", "find", "lyrics", "check")


def _take_protocol() -> tuple[TextIO, TextIO]:
    """Keep stdin and stdout for the protocol alone.

    Everything else in this process, and programs it starts, get an empty stdin and write to
    stderr.
    """
    requests = os.fdopen(os.dup(0), "r", encoding="utf-8")
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return requests, answers


def main() -> None:
    requests, answers = _take_protocol()
    service = Service(Settings.from_env(os.environ))
    lock = threading.Lock()

    def handle(request: dict) -> None:
        log = Log()
        answer = {"id": request["id"]}
        try:
            if request["op"] not in OPERATIONS:
                raise ValueError(f"unknown operation {request['op']!r}")
            answer["ok"] = getattr(service, request["op"])(log, **request["args"])
            line = json.dumps(answer | {"warnings": log.warnings})
        except Exception as error:
            answer.pop("ok", None)
            line = json.dumps(answer | {"error": error_text(error), "warnings": log.warnings})
        with lock:
            answers.write(line + "\n")
            answers.flush()

    for line in requests:
        try:
            request = json.loads(line)
        except ValueError:
            print("ignoring a request that is not JSON", file=sys.stderr)
            continue
        # The client limits how many run at once.
        threading.Thread(target=handle, args=(request,), daemon=True).start()
    os._exit(0)  # the client is gone; do not wait for threads


if __name__ == "__main__":
    main()
