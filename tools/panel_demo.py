"""The real web server of the bot with invented songs, for building the panel in a browser.

    uv run python tools/panel_demo.py [--scene playing|empty|long|trouble] [--port 8080]

Needs no Discord, no token, no FFmpeg and no network, and is silent. The server, the commands, the
player, the health checks and the database are the real ones. Replaced are the voice channel, the
sound, Discord and the process that asks YouTube: this file is that process too (--worker).

It listens on 127.0.0.1 only. All it writes lies in a temporary directory, which it removes when it
ends: with Ctrl+C, the line "q" or POST /demo/stop. If it is killed, that directory stays.

While it runs, by a line on the keyboard or by a request:

    playing, empty, long, trouble   POST /demo/scene/{name}: begin anew with this scene
    on, off, never                  POST /demo/discord/{state}: whether Discord can be reached;
                                    never: it could not be since the start, so no server is known
    q                               POST /demo/stop
                                    GET  /demo: the scene and the state of Discord
                                    GET  /demo/cookies/good.txt and bad.txt: files to upload

Like all requests that change something these need the header "Origin: http://127.0.0.1:8080".

What is typed matters: a search with "hata" fails, each time for another reason, one for "yok"
finds nothing, and the name of a song below finds that song. A cookie file with the word "bad" is
refused by "YouTube", with "robot" or "blocked" it runs into the other two problems.
"""

import argparse
import asyncio
import contextlib
import hashlib
import itertools
import json
import os
import random
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from aiohttp import web

from eca_bot.core.blocks import Blocks
from eca_bot.core.commands import Commands, action_name
from eca_bot.core.errors import UserError
from eca_bot.core.events import Event, EventBus
from eca_bot.core.favorites import Favorites
from eca_bot.core.lyrics import LyricsFinder
from eca_bot.core.picks import Picks
from eca_bot.core.playlists import Playlists, list_address
from eca_bot.core.recap_text import RecapView
from eca_bot.core.recaps import Recaps
from eca_bot.core.settings import BOT, Settings
from eca_bot.core.sources import Sources
from eca_bot.core.texts import NOTHING_PLAYING, UNEXPECTED, fold
from eca_bot.logs import log_events, set_up_logging
from eca_bot.model import Actor, QueueItem, Requester, Stream, Track
from eca_bot.player.announcer import Announcer
from eca_bot.player.audio import FILTERS, FRAME_SECONDS, SILENCE
from eca_bot.player.autoplay import REQUESTER as AUTOPLAY
from eca_bot.player.interfaces import State
from eca_bot.player.mixer import Mixer
from eca_bot.player.player import MAX_FAILURES, RECONNECT_TIMEOUT, Player
from eca_bot.player.records import Play, is_gone
from eca_bot.player.ticker import Ticker
from eca_bot.storage.db import Database
from eca_bot.storage.events import Events
from eca_bot.storage.history import History
from eca_bot.storage.library import (
    _DISK_FULL,
    _NO_LENGTH,
    _TOOK_TOO_LONG,
    KEY_PREFIX,
    Library,
)
from eca_bot.storage.marks import SHARED, MarkStore
from eca_bot.storage.meta import Meta
from eca_bot.storage.mp3 import Encoder, Stopped
from eca_bot.storage.playlists import PlaylistStore
from eca_bot.storage.recorder import Recorder
from eca_bot.storage.settings import SettingsStore
from eca_bot.storage.stats import Stats
from eca_bot.storage.taste import Taste
from eca_bot.web import live, server
from eca_bot.web.catalog import Catalog
from eca_bot.web.interfaces import Guild, Parts, TextChannel, VoiceChannel
from eca_bot.youtube import cookie_file, health
from eca_bot.youtube.client import JOB_NAMES, YouTube
from eca_bot.youtube.errors import TEXTS as ERROR_TEXTS
from eca_bot.youtube.errors import YouTubeError
from eca_bot.youtube.worker import has_login

SCENES = ("playing", "empty", "long", "trouble")
HOST = "127.0.0.1"

# --- Covers ---

# The bot only lets https addresses out, and so it does here. This one leads nowhere: in what the
# server sends it is replaced by the address of this tool, see Site.
COVERS = "https://covers.invalid/"
# Two colours of the background, that of the shapes, and the size.
SQUARE, WIDE = (320, 320), (320, 180)
LOOKS = {
    "sea": ("#0e6f7c", "#042f3a", "#7fe0d4", SQUARE),
    "peach": ("#ff9a5a", "#d6455d", "#ffe3b8", SQUARE),
    "night": ("#5b3fd6", "#1a1147", "#f3b6ff", SQUARE),
    "forest": ("#3f8f4e", "#12351f", "#d9f2a4", SQUARE),
    "sun": ("#ffd83b", "#f79a1c", "#7a3b00", SQUARE),
    "blood": ("#c81d25", "#3b0508", "#ffb3a8", SQUARE),
    "snow": ("#ffffff", "#f6f6f3", "#e6e6e1", SQUARE),
    "coal": ("#0b0b0d", "#020203", "#1c1c21", SQUARE),
    "stage": ("#e0338a", "#2b1a6b", "#ffe14d", WIDE),
    "road": ("#6c7a89", "#20262d", "#f0f3f5", WIDE),
}
GONE = "gone"  # the address of a cover that does not exist


def cover(name: str) -> str:
    return f"{COVERS}{name}.svg"


def draw(name: str) -> str:
    """The cover as SVG. A KeyError if there is none."""
    top, bottom, shape, (width, height) = LOOKS[name]
    middle = height / 2
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}"><defs><linearGradient id="g" x2="0.4" y2="1">'
        f'<stop stop-color="{top}"/><stop offset="1" stop-color="{bottom}"/></linearGradient>'
        f'</defs><rect width="{width}" height="{height}" fill="url(#g)"/>'
        f'<g fill="none" stroke="{shape}" stroke-width="{height / 22}">'
        f'<circle cx="{width * 0.62}" cy="{middle}" r="{height * 0.3}"/>'
        f'<circle cx="{width * 0.62}" cy="{middle}" r="{height * 0.16}"/></g>'
        f'<rect x="{width * 0.1}" width="{width * 0.09}" height="{height}" fill="{shape}"/></svg>'
    )


# --- Songs ---

ARTISTS = (
    "Kırık Termos",
    "Ayşegül ile Vapurlar",
    "Çöl Işığı Orkestrası",
    "Pikseller",
    "DJ Örnek",
    "Üç Buçuk Kişi",
    "The Invented Band",
    "Şemsiye Tamircileri",
    "Uydurma Beşlisi",
    "Balkon Korosu",
    "Sample & Söhne",
    "İğne Oyası",
)
_WORD = "Lay" + "lalay" * 34 + "lom"
# Title, artist, seconds and cover. Those of the scenes are looked up by their title.
_NAMED = (
    ("Gece Otobüsü 🚌🌙", "Pikseller", 78, "night"),
    ("Kısa Jenerik", "DJ Örnek", 42, "stage"),
    ("Zil Sesi", "Üç Buçuk Kişi", 35, "peach"),
    ("<b>Kalın</b> Harfler <script>alert(1)</script>", "HTML & Oğulları", 52, "forest"),
    ("Şeftali Ağacının Gölgesinde Öğle Uykusu", "Ayşegül ile Vapurlar", 187, "sun"),
    ("İki Saatlik Yağmur Karışımı", "DJ Örnek", 7100, "road"),
    ("قمر فوق البحر", "فرقة النوافذ", 201, "sea"),
    (_WORD, "Uzun Kelimeler Derneği", 164, "blood"),
    ("Kesintisiz Deneme Yayını 📡", "Uydurma Radyo", None, "stage"),
    ("Kapaksız Şarkı", "Kırık Termos", 133, None),
    ("Kapağı Kaybolmuş Şarkı", "Kırık Termos", 148, GONE),
    ("Bembeyaz", "Kar Taneleri", 176, "snow"),
    ("Zifiri", "Kömürlük", 192, "coal"),
    ("Bu Video Artık Yok", "Silinmiş Kanal", 200, "blood"),  # can never be opened
    ("Iğdır'da Güneşli Bir Öğleden Sonra", "Çöl Işığı Orkestrası", 243, "sun"),
    ("Deniz Feneri", "Kırık Termos", 214, "sea"),
    (
        "Sonsuz Teşekkürler: Bu Şarkının Adı Bilerek Çok Uzun Tutuldu, Çünkü Üç Satıra Sığmayan "
        "Adların Nasıl Kısaldığını Görmek İstiyoruz (Uzatılmış Konser Kaydı, Yeniden Düzenlenmiş "
        "Sürüm, 2026)",
        "Uzun Kelimeler Derneği ve Onlara Eşlik Eden Bütün Konuk Sanatçılar Topluluğu",
        259,
        "road",
    ),
)
_FIRST = (
    "Mavi Uzak Eski Sessiz Yarım Kayıp Ilık Yeşil Gizli Kırmızı Yalnız Hızlı Küçük Derin Tozlu "
    "Parlak Üşüyen Şaşkın Dalgın Geciken Çift İnce Son Boş Yeni"
).split()
_SECOND = (
    "Pencere Liman Bisiklet Defter Köprü Sokak Fener Bahçe Çaydanlık Tren Gömlek Merdiven Saat "
    "Harita Yağmur Kedi Balkon Şemsiye Işık Pusula İskele Anahtar Mektup Rüzgâr Ütü"
).split()
_USUAL = [look for look in LOOKS if look not in ("snow", "coal")]


def _song(number: int, title: str, artist: str, seconds: int | None, look: str | None) -> Track:
    video_id = f"demo{number:07}"  # as long as a real one
    link = f"https://music.youtube.com/watch?v={video_id}"
    return Track(f"yt:{video_id}", title, artist, seconds, link, cover(look) if look else "")


def _songs() -> list[Track]:
    many = (
        (
            f"{_FIRST[n % 25]} {_SECOND[(n % 25 + n // 25) % 25]}",
            ARTISTS[n % len(ARTISTS)],
            95 + n * 37 % 260,
            _USUAL[n % len(_USUAL)],
        )
        for n in range(len(_FIRST) * len(_SECOND))
    )
    return [_song(number, *song) for number, song in enumerate((*_NAMED, *many))]


SONGS = _songs()  # the same in both processes
OTHERS = SONGS[len(_NAMED) :]  # those without anything special
BY_KEY = {song.key: song for song in SONGS}
BY_TITLE = {song.title: song for song in SONGS}
UNAVAILABLE = BY_TITLE["Bu Video Artık Yok"].key


def invented(text: str, key: str | None = None) -> Track:
    """A song for a text that no other one has, always the same."""
    number = int(hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(), 16)
    song = _song(0, text, ARTISTS[number % 12], 40 + number % 200, _USUAL[number % len(_USUAL)])
    video_id = f"text{number % 10**7:07}"
    link = f"https://music.youtube.com/watch?v={video_id}"
    return replace(song, key=key or f"yt:{video_id}", url=link)


def songs_like(text: str) -> list[Track]:
    words = fold(text).split()
    return [song for song in SONGS if all(w in fold(f"{song.title} {song.artist}") for w in words)]


# --- YouTube Music ---


def _collections() -> dict[str, tuple[str, str, list[Track]]]:
    """Title, details and songs of the albums and playlists, by their ref."""
    named = SONGS[: len(_NAMED)]
    found = {
        "PLdemoYeni": ("Haftanın Yenileri", "Uydurma Müzik · 40 şarkı", OTHERS[200:240]),
        "PLdemoHepsi": ("Bütün Şarkılar", "600'den çok şarkı", SONGS),  # more than the bot takes
        "PLdemoTuhaf": ("<i>Tuhaf</i> Adlar & Emojiler 🎭", "Deneme", named),
        "PLdemoBos": ("Boş Liste", "0 şarkı", []),
    }
    for number, title in enumerate(("Yol", "Çay Saati", "Ders Çalışırken", "Yağmurlu Günler"), 1):
        songs = OTHERS[number * 30 : number * 30 + 25]
        found[f"PLdemo{number:04}"] = (title, "Uydurma Müzik · 25 şarkı", songs)
    for number in range(1, 9):
        songs = [replace(song, artist=ARTISTS[number]) for song in OTHERS[number * 12 :][:10]]
        details = f"{'Album' if number % 3 else 'Single'} · {ARTISTS[number]} · {2010 + number}"
        found[f"MPREb_demo{number:04}"] = (songs[0].title, details, songs)
    return found


COLLECTIONS = _collections()


def song_cards(songs: list[Track]) -> list[dict]:
    return [{"kind": "song", "track": asdict(song)} for song in songs]


def collection_cards(kind: str, start: str) -> list[dict]:
    looks = itertools.cycle(_USUAL)
    return [
        {
            "kind": kind,
            "ref": ref,
            "title": title,
            "subtitle": details,
            "thumbnail": cover(next(looks)) if songs else "",
        }
        for ref, (title, details, songs) in COLLECTIONS.items()
        if ref.startswith(start)
    ]


# --- The process that asks YouTube ---

SECONDS = {"check": 3.0, "collection": 1.4, "home": 1.0}  # that YouTube seems to take
USUAL_SECONDS = 0.8
# By the word in the cookie file: what check() finds, and how songs then fail.
PROBLEMS = {
    "bad": ("cookies", "The provided YouTube account cookies are no longer valid."),
    "robot": ("bot_check", "Sign in to confirm you're not a bot."),
    "blocked": ("blocked", "HTTP Error 429: Too Many Requests"),
}
# Those of a search for "hata", one after the other.
FAILURES = itertools.cycle(
    (
        "<urlopen error [Errno 111] Connection refused>",
        "HTTP Error 429: Too Many Requests",
        "The read operation timed out",
        "Something that nobody expected",
    )
)


def answer(op: str, args: dict, cookies: str) -> dict:
    """What youtube/worker.py would answer. Raises what it would fail with."""
    time.sleep(SECONDS.get(op, USUAL_SECONDS))
    problem = next((PROBLEMS[word] for word in PROBLEMS if word in cookies), None)
    if "hata" in fold(args.get("query", "")):
        raise LookupError(next(FAILURES))
    match op:
        case "check":
            return {"problem": problem[0] if problem else None, "login": has_login(cookies)}
        case "resolve":
            if problem:
                raise LookupError(problem[1])
            return resolve(Track(**args["track"]))
        case "search":
            text = args["query"]
            found = [] if fold(text) == "yok" else songs_like(text) or [invented(text)]
            return {"tracks": [asdict(song) for song in found[: args["limit"]]]}
        case "related":
            start = int(hashlib.sha256(args["video_id"].encode()).hexdigest(), 16) % 500
            return {"tracks": [asdict(song) for song in OTHERS[start:][: args["limit"]]]}
        case "collection":
            return collection(args["ref"], args["limit"])
        case "lyrics":
            return words_of(args["video_id"])
        case "home":
            return {"sections": home()}
        case "find":
            return {"cards": find(args["query"], args["kind"], args["limit"])}
    raise ValueError(f"unknown operation {op!r}")


def words_of(video_id: str) -> dict:
    """Invented as well. Every fourth song has none, and two of them are special."""
    song = BY_KEY.get(f"yt:{video_id}")
    if song is None or int(video_id[-3:]) % 4 == 3:
        return {"text": None, "source": None}
    if song.title == "Zil Sesi":
        raise LookupError("The read operation timed out")
    refrain = f"{song.title}, {song.title}\nLa la la, lay lay lom\nHey hey"
    verses = [
        f"Bu {number}. kıtanın ilk satırı\nİkincisi biraz daha uzun olsun da görelim, taşar mı\n"
        f"<b>Üçüncü</b> satırda *yıldız* var\n{_WORD if number == 2 else 'Dördüncüsü kısa'}"
        for number in range(1, 7)
    ]
    text = "\n\n".join(part for verse in verses for part in (verse, refrain))
    return {"text": text, "source": "Source: Uydurma Sözler"}


def resolve(track: Track) -> dict:
    if track.key == UNAVAILABLE:
        raise LookupError("Video unavailable")
    if track.title in ("", track.url):  # only a link so far
        last = track.url.rstrip("/").rpartition("/")[2].removeprefix("watch?v=")
        found = BY_KEY.get(track.key) or invented(f"Linkteki Şarkı {last}"[:80], track.key)
        track = replace(found, url=track.url)
    return {
        "url": "https://sound.invalid/",
        "headers": {},
        "track": asdict(track),
        "expires_at": time.time() + 6 * 3600,
    }


def collection(ref: str, limit: int) -> dict:
    if ref.startswith("RD"):
        title, songs = "Mix - Uydurma Şarkılar", OTHERS[300:350]
    else:
        unknown = (f"Liste {ref}"[:60], "", OTHERS[400:425])
        title, _, songs = COLLECTIONS.get(ref, unknown)
    return {"title": title, "tracks": [asdict(song) for song in songs[:limit]]}


def home() -> list[dict]:
    named = SONGS[: len(_NAMED)]
    # The first card comes twice, as it can happen, and one row has no title.
    return [
        {"title": "Quick picks", "cards": song_cards([*OTHERS[40:55], OTHERS[40]])},
        {"title": "Albums for you", "cards": collection_cards("album", "MPRE")},
        {"title": "", "cards": song_cards(named)},
        {"title": "Featured playlists", "cards": collection_cards("playlist", "PL")},
        {"title": "New releases", "cards": collection_cards("album", "MPRE")[::-2]},
    ]


def find(query: str, kind: str, limit: int) -> list[dict]:
    if fold(query) == "yok":
        return []
    if kind == "songs":
        return song_cards([*songs_like(query), invented(query), *OTHERS[100:]][:limit])
    start = {"albums": "MPRE", "playlists": "PL"}[kind]
    cards = collection_cards(kind.removesuffix("s"), start)
    return [card for card in cards if fold(query) in fold(card["title"])] or cards[:limit]


def work() -> None:
    """The main() of --worker, with the protocol of youtube/worker.py."""
    sys.stdin.reconfigure(encoding="utf-8")
    try:
        cookies = Path(os.environ["ECA_YOUTUBE_COOKIES"]).read_text("utf-8", errors="replace")
    except FileNotFoundError:
        cookies = ""
    lock = threading.Lock()

    def handle(request: dict) -> None:
        try:
            result = {"ok": answer(request["op"], request["args"], cookies)}
        except Exception as error:
            result = {"error": str(error)}
        with lock:
            print(json.dumps({"id": request["id"]} | result), flush=True)

    for line in sys.stdin:
        threading.Thread(target=handle, args=(json.loads(line),), daemon=True).start()
    os._exit(0)  # the tool is gone


# --- Sound and voice channels ---


class SilentDeck:
    """The Deck of player/audio.py for a song without sound: only its time passes."""

    error_tail = ""

    def __init__(
        self, stream: Stream, *, start: float, filter: str | None, normalize: bool
    ) -> None:
        self._duration = stream.track.duration
        self._speed = FILTERS[filter][2] if filter else 1.0
        self.position = start
        self.heard = 0.0
        self.ended_cleanly = False

    async def prime(self) -> None:
        await asyncio.sleep(0.3)

    def read(self) -> bytes:
        if self._duration is not None and self.position >= self._duration:
            self.ended_cleanly = True
            return b""
        self.position += FRAME_SECONDS * self._speed
        self.heard += FRAME_SECONDS
        return SILENCE

    def close(self) -> None:
        pass


class SilentOutput:
    """The player's Output: reads the sound at the speed of a voice channel."""

    def __init__(self) -> None:
        self.connected = True
        self.alive = True
        self._mixer: Mixer | None = None
        self._reading: asyncio.Task | None = None

    def start(self, mixer: Mixer) -> None:
        self._mixer = mixer
        self.resume()

    def resume(self) -> None:
        self._reading = asyncio.create_task(self._read(self._mixer))

    def pause(self) -> None:
        self._reading.cancel()

    stop = pause

    async def close(self) -> None:
        self.alive = False

    async def _read(self, mixer: Mixer) -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(0.1)
            now = time.monotonic()
            frames = int((now - last) / FRAME_SECONDS)
            last += frames * FRAME_SECONDS
            if self.connected:
                for _ in range(min(frames, 100)):  # more if the computer was asleep
                    mixer.read()


# --- Discord ---

GUILDS = [
    Guild(910000000000000001, "Uydurma Sunucu", cover("sea")),
    Guild(910000000000000002, "Boş Sunucu", ""),
    Guild(910000000000000003, "Adı Gerçekten Çok Uzun Olan <b>Üçüncü</b> Sunucu 🎮", cover("sun")),
]
GUILD = GUILDS[0].id
PEOPLE = [
    Requester(310000000000000001 + number, name)
    for number, name in enumerate(("Elif", "Mert", "Zeynep 🎧", "deniz.kaplumbağası", "نور"))
]
PANEL = Requester(0, "Panel")
AFK = "Uyuyanlar"
LOCKED = "Yönetim"
_VOICE = (("Genel", 3), ("Oyun Odası 🎮", 2), ("Müzik", 0), (LOCKED, 1), (AFK, 1))
TEXTS = [
    TextChannel(920000000000000001, "müzik", writable=True, embeds=True),
    TextChannel(920000000000000002, "genel", writable=True, embeds=True),
    TextChannel(920000000000000003, "yalnızca-yazı", writable=True, embeds=False),
    TextChannel(920000000000000004, "duyurular", writable=False, embeds=False),
]

ON, OFF, NEVER = "on", "off", "never"  # whether Discord can be reached
AWAY_SECONDS, BACK_SECONDS = 40, 60  # in the scene trouble

# As in discord_ui/, whose modules need disnake.
_AWAY = "🔌 Discord'a şu anda ulaşılamıyor, birazdan tekrar dene."
_NO_VOICE = "❌ Böyle bir ses kanalı artık yok!"
_NO_TEXT = "❌ Böyle bir yazı kanalı artık yok!"
_NOWHERE = "❌ Zaten hiçbir ses kanalında değilim!"
_LEAVE_WANTED = "👋 Botun ses kanalında olmaması istendi."
_LEFT = "👋 {} kanalında {} dakika kimse yoktu, ayrıldım."


class DemoDiscord:
    """The `Discord` of web/interfaces.py. Every server has the same channels."""

    def __init__(self, commands: Commands, guilds: list[Guild], people: dict[str, int]) -> None:
        self.state = ON
        self.on_change: Callable[[int, str], None] = lambda guild_id, part: None  # see Live.refresh
        self._commands = commands
        self._guilds = guilds
        self._people = people  # by voice channel
        self._channels = {930000000000000001 + place: name for place, name in enumerate(people)}
        self._places: dict[int, int] = {}  # the channel the bot was in last, by guild
        commands.bus.subscribe(self._on_event)

    def _on_event(self, event: Event) -> None:
        if event.kind == "voice_lost":
            self.on_change(event.guild_id, "voice")

    def become(self, state: str) -> None:
        """Lose Discord, or find it again. The voice connections go with it."""
        self.state = state
        for player in self._commands.players:
            if player.output is not None:
                player.output.connected = self.connected
        if state == NEVER:
            self._commands.bus.emit(
                "discord_unreachable",
                "🔌 Discord'a ulaşılamıyor, 20 saniye sonra yeniden denenecek: HTTP 503",
                level="warning",
                error="HTTP 503",
                seconds=20,
            )
        self.on_change(0, "voice")
        self.on_change(0, "guilds")

    @property
    def connected(self) -> bool:
        return self.state == ON

    def guilds(self) -> list[Guild]:
        return [] if self.state == NEVER else list(self._guilds)

    def voice_channels(self, guild_id: int) -> list[VoiceChannel]:
        here = self._place(guild_id)
        return [
            VoiceChannel(channel_id, name, self._people[name], channel_id == here)
            for channel_id, name in self._channels.items()
        ]

    def _place(self, guild_id: int) -> int | None:
        joined = self._commands.player(guild_id).output is not None
        return self._places.get(guild_id) if joined else None

    async def join(self, guild_id: int, channel_id: int) -> None:
        self._require_connection()
        name = self._channels.get(channel_id)
        if name is None:
            raise UserError(_NO_VOICE)
        if name == LOCKED:
            raise UserError(f"🚫 **{name}** kanalına bağlanma iznim yok!")
        await asyncio.sleep(0.8)
        player = self._commands.player(guild_id)
        self._places[guild_id] = channel_id
        if player.output is None:
            await player.attach(SilentOutput())
        if player.state is State.IDLE and player.queue.items:
            player.resume()
        self.on_change(guild_id, "voice")

    async def leave(self, guild_id: int) -> None:
        self._commands.bus.emit("leave_wanted", _LEAVE_WANTED, level="debug", guild_id=guild_id)
        if self._place(guild_id) is None:
            raise UserError(_NOWHERE)
        await self._commands.player(guild_id).detach()
        self.on_change(guild_id, "voice")

    async def come(self, guild_id: int) -> bool:
        if self._place(guild_id) is not None:
            return True
        self._require_connection()
        full = [id for id, name in self._channels.items() if self._people[name] and name != AFK]
        if len(full) != 1:
            return False
        await self.join(guild_id, full[0])
        return True

    def text_channels(self, guild_id: int) -> list[TextChannel]:
        return TEXTS

    def require_writable(self, guild_id: int, channel_id: int, *, embeds: bool) -> None:
        self._require_connection()
        channel = next((channel for channel in TEXTS if channel.id == channel_id), None)
        if channel is None:
            raise UserError(_NO_TEXT)
        if not channel.writable:
            raise UserError(f"🚫 **{channel.name}** kanalına mesaj gönderme iznim yok!")
        if embeds and not channel.embeds:
            raise UserError(f"🚫 **{channel.name}** kanalına bağlantı yerleştirme iznim yok!")

    async def post(self, guild_id: int, view: RecapView) -> None:
        """Send a recap, which here is only a line in the console."""
        await asyncio.sleep(0.5)
        self._require_connection()
        print(f"{view.title}: {view.intro}")

    def _require_connection(self) -> None:
        if not self.connected:
            raise UserError(_AWAY)


# --- The music folder ---


class DemoLibrary(Library):
    """The real folder with empty files, so that FFmpeg is not needed: their names tell all."""

    def _describe(self, name: str, file: Path) -> Track:
        artist, _, title = file.stem.rpartition(" - ")
        return Track(KEY_PREFIX + name, title, artist, 45 + len(name) * 4, source="file")

    def _save(self, stream: Stream, encoder: Encoder) -> Track:
        track = stream.track
        if track.duration is None:
            raise UserError(_NO_LENGTH)
        name = self._check(track)
        for _ in range(40):
            time.sleep(0.1)
            try:
                encoder.check()
            except Stopped:
                raise UserError(_TOOK_TOO_LONG) from None
        file = self._folder / name
        file.touch()
        return self._describe(name, file)


def fill(folder: Path) -> None:
    """The files of the owner."""
    folder.mkdir()
    names = [f"{song.artist} - {song.title}.mp3" for song in OTHERS[20:55]]
    names += [
        "Ses Kaydı 0012.wav",
        "نور - أغنية قديمة.ogg",
        "Doğum Günü 🎂 (son hâli) (gerçekten son).m4a",
        "Kırık Termos - Deniz Feneri [canlı].flac",
        f"{'Çok Uzun Dosya Adı ' * 6}.mp3",
    ]
    for name in names:
        (folder / name).touch()


# --- What was before ---


class Past(EventBus):
    """Sends events with an earlier time, for the Recorder to store.

    They have the texts, the data and the order of those that the bot sends itself.
    """

    def __init__(self) -> None:
        super().__init__()
        self.now = 0.0
        self._chance = random.Random(10)  # every start has the same past
        self._announce = Announcer(self, GUILD)

    def emit(
        self,
        kind: str,
        message: str,
        /,
        *,
        level: str = "info",
        guild_id: int | None = None,
        op: str | None = None,
        **data,
    ) -> Event:
        event = Event(self.now, level, kind, message, guild_id, op, data)
        for callback in self._subscribers:
            callback(event)
        return event

    async def happen(self, recorder: Recorder) -> None:
        """The evenings of some weeks, and this afternoon."""
        today = datetime.now()
        for days in range(39, 0, -1):
            start = (today - timedelta(days=days)).replace(
                hour=20, minute=self._chance.randrange(50)
            )
            self._evening(start.timestamp(), days)
            await recorder.flush()
        self._evening(time.time() - 7000, 0)
        # At the end, so that the first page of the log has something of every level.
        self.now += 60
        self._changes()
        self._failures()

    def _evening(self, start: float, days: int) -> None:
        self.now = max(start, self.now + 600)
        for special in _SPECIAL.get(days, ()):
            special(self)
            self.now += 200
        for _ in range(self._chance.randrange(5, 13)):
            song = self._chance.choice([*SONGS[: len(_NAMED)], *OTHERS[:70]])
            if self.now + (song.duration or 900) > time.time() - 300:
                return
            self._play(song)
        self.emit("leave_wanted", _LEAVE_WANTED, level="debug", guild_id=GUILD)
        text = _LEFT.format("Genel", 5)
        self.emit("left_idle", text, guild_id=GUILD, channel="Genel", minutes=5)

    def _play(self, song: Track) -> None:
        chance = self._chance
        by_itself = chance.random() < 0.15
        who = AUTOPLAY if by_itself else chance.choice([*PEOPLE, PEOPLE[0], PANEL])
        item = self._begin(song, who)
        if song.key == UNAVAILABLE:
            self._fail(item, YouTubeError("unavailable", "Video unavailable"))
            return
        if chance.random() < 0.05:
            self._fail(item, YouTubeError("blocked", "HTTP Error 403: Forbidden"))
            return
        self._start(item)
        length, reason, by = song.duration or 900, "ended", None
        if song.duration is None or chance.random() < 0.25:
            length, reason, by = length * chance.uniform(0.1, 0.9), "skipped", chance.choice(PEOPLE)
        self.now += length
        self._announce.ended(Play(item, heard=float(length)), reason, by)
        if by is not None:
            self.command("skip", by, op=item.id)

    def _begin(self, song: Track, who: Requester) -> QueueItem:
        """The song is added while nothing plays, or picked by autoplay."""
        item = QueueItem(song, who, autoplay=who is AUTOPLAY)
        if not item.autoplay:
            self._announce.added([item])
        self._announce.preparing(item)
        if not item.autoplay:
            self.command("play", who, op=item.id)
        self._job_started(item)
        return item

    def _start(self, item: QueueItem) -> None:
        self.now += 1.2
        text = f"YouTube işi bitti: {JOB_NAMES['resolve']} (1.2 sn)"
        self.emit(
            "youtube_job_finished", text, op=item.id, name="resolve", seconds=1.2, youtube=True
        )
        self._announce.started(item)

    def _fail(self, item: QueueItem, error: YouTubeError) -> None:
        self._job_failed("resolve", error, 1.2, item)
        if not is_gone(error):
            self._announce.retry(item, error)
            self._job_started(item)
            self._job_failed("resolve", error, 1.2, item)
        self._announce.failed(Play(item), error)
        self._announce.ended(Play(item), "failed", None)

    def _job_started(self, item: QueueItem) -> None:
        text = f"YouTube işi başladı: {JOB_NAMES['resolve']}"
        self.emit("youtube_job_started", text, op=item.id, name="resolve")

    def _job_failed(
        self, name: str, error: YouTubeError, seconds: float, item: QueueItem | None = None
    ) -> None:
        self.now += seconds
        self.emit(
            "youtube_job_failed",
            f"YouTube işi başarısız: {JOB_NAMES[name]}: {error}",
            level="warning",
            op=item.id if item else None,
            name=name,
            seconds=seconds,
            youtube=True,
            song=item.track.key if item else None,
            kind=error.kind,
        )

    def command(
        self,
        action: str,
        who: Requester,
        *,
        op: str | None = None,
        error: str | None = None,
        settings: str = "",
    ) -> None:
        """Like the event of Commands. `settings` are those that were changed, as it tells them."""
        self.emit(
            "command",
            f"🎮 Komut: {settings or action_name(action)} ({who.name})"
            + (f": {error}" if error else ""),
            level="error" if error == UNEXPECTED else "info",
            guild_id=GUILD,
            op=op,
            action=action,
            via="web" if who is PANEL else "discord",
            user_id=who.id,
            user_name=who.name,
            seconds=round(self._chance.uniform(0.01, 2), 2),
            **({"error": error} if error else {}),
        )

    # --- What does not happen every day ---

    def _database(self) -> None:
        moved = f"eca.db.broken-{time.strftime('%Y%m%d-%H%M%S', time.localtime(self.now))}"
        text = f"🗄️ Veritabanı bozuktu, yenisi açıldı. Eski dosya duruyor: {moved}"
        self.emit("database_replaced", text, level="error", file=moved)

    def _blocked(self) -> None:
        self._halt(YouTubeError("blocked", "HTTP Error 429: Too Many Requests"))
        self.emit("youtube_alert", health._ALERTS["blocked"], level="warning", reason="blocked")
        self.now += 2400
        self.emit("youtube_recovered", health._RECOVERED, reason="blocked", told=True)

    def _failures(self) -> None:
        self.command("filter", PEOPLE[1], error=UNEXPECTED)
        self.command("skip", PEOPLE[2], error=NOTHING_PLAYING)
        self._job_failed("search", YouTubeError("timeout", "no answer within 45 s"), 45.0)
        text = "YouTube işçisi yanıt vermedi, yeniden başlatılıyor."
        self.emit("worker_restarted", text, level="warning", reason="timeout")
        self.command("play", PEOPLE[0], error=ERROR_TEXTS["timeout"])
        self._halt(YouTubeError("network", "<urlopen error [Errno 111] Connection refused>"))

    def _halt(self, error: YouTubeError) -> None:
        """So many songs fail that the player gives up."""
        for song in OTHERS[:MAX_FAILURES]:
            self._fail(self._begin(song, PEOPLE[0]), error)
        self._announce.halted(MAX_FAILURES)

    def _voice(self) -> None:
        item = self._begin(OTHERS[5], PEOPLE[3])
        self._start(item)
        self.now += 60
        self._announce.reconnecting()
        self.now += RECONNECT_TIMEOUT
        self._announce.ended(Play(item, heard=60.0), "stopped", None)
        self._announce.voice_lost(f"no connection for {RECONNECT_TIMEOUT} s")

    def _changes(self) -> None:
        who = {"via": "web", "user_id": PANEL.id, "user_name": PANEL.name}
        text = "📃 Listeye eklendi: Yol Şarkıları: Deniz Feneri (Panel)"
        about = {"change": "add", "playlist": "Yol Şarkıları", "count": 1}
        self.emit("playlist_changed", text, guild_id=GUILD, **about, **who)
        text = "⚙️ Ayar: Ses seviyesi = 65 (Panel)"
        about = {"key": "volume", "value": 65}
        self.emit("setting_changed", text, level="debug", guild_id=GUILD, **about, **who)
        self.command("volume", PANEL, settings="Ses seviyesi = 65")

        item = QueueItem(OTHERS[20], PANEL)
        self.command("save", PANEL, op=item.id)
        name = f"{item.track.artist} - {item.track.title}"
        file = Track(
            f"{KEY_PREFIX}{name}.mp3",
            item.track.title,
            item.track.artist,
            item.track.duration,
            source="file",
        )
        text = f"💾 Kütüphaneye kaydedildi: {name}"
        self.emit("track_saved", text, guild_id=GUILD, op=item.id, track=file)

        item = QueueItem(BY_TITLE["İki Saatlik Yağmur Karışımı"], PANEL)
        self.command("save", PANEL, op=item.id)
        text = f"⚠️ Kütüphaneye kaydedilemedi: {item.track.title}: {_DISK_FULL}"
        about = {"track": item.track, "reason": _DISK_FULL}
        self.emit("save_failed", text, level="warning", guild_id=GUILD, op=item.id, **about)


# By how many days ago.
_SPECIAL = {
    9: [Past._database],
    5: [Past._blocked, Past._failures],
    3: [Past._voice, Past._changes],
    1: [Past._failures],
}


# --- Cookies ---


def cookies_with(word: str) -> str:
    """A file that the bot takes for that of an account. `word` decides what YouTube thinks."""
    lines = [
        f".youtube.com\tTRUE\t/\tTRUE\t4102444800\t{name}\t{word}"
        for name in ("LOGIN_INFO", "SAPISID")
    ]
    return "\n".join(["# Netscape HTTP Cookie File", *lines, ""])


COOKIES = {"good": cookies_with("good"), "bad": cookies_with("bad")}


# --- One scene ---


class Site:
    """The bot with one scene, from nothing. It is put together as in main.py.

    `wishes` gets the name of the scene that is wanted next, or None for the end.
    """

    def __init__(self, scene: str, folder: Path, wishes: asyncio.Queue[str | None]) -> None:
        self.scene = scene
        self.replaced = asyncio.Event()  # the next one is ready
        self.discord: DemoDiscord | None = None
        self._folder = folder
        self._wishes = wishes
        self._address = ""  # of the running server
        self._parts: Parts | None = None
        self._coming_and_going: asyncio.Task | None = None
        self._ends = contextlib.AsyncExitStack()  # what close() has to do, in reverse order

    async def open(self) -> None:
        """Everything but the server."""
        self._folder.mkdir()
        used = self.scene != "empty"  # by somebody before
        bus = EventBus()
        log_events(bus)
        database = await Database.open(self._folder / "demo.db")
        self._ends.push_async_callback(database.close)
        if used:
            await self._fill(database)
        settings = Settings(SettingsStore(database), bus)
        await settings.load()
        recorder = Recorder(database, bus, keep_days=settings.log_days)
        self._ends.push_async_callback(recorder.close)
        await recorder.start()

        cookies = self._folder / "cookies.txt"
        if used:
            word = "bad" if self.scene == "trouble" else "good"
            cookies.write_text(COOKIES[word], "utf-8")
            if self.scene == "trouble":
                await _know_problem(Meta(database), cookies)
        youtube = YouTube(
            bus, cookies=cookies, command=[sys.executable, str(Path(__file__)), "--worker"]
        )
        self._ends.push_async_callback(youtube.close)
        watcher = health.Health(youtube, bus, Meta(database), cookies)
        await watcher.load()
        self._run(watcher.run())

        library = DemoLibrary(self._folder / "music")
        sources = Sources(youtube, library)
        marks = MarkStore(database)
        blocks = Blocks(marks)
        await blocks.load()
        commands = Commands(
            youtube,
            bus,
            lambda guild_id: Player(
                guild_id,
                sources,
                bus,
                make_deck=SilentDeck,
                is_blocked=partial(blocks.has, guild_id),
            ),
            settings,
            library,
            blocks,
        )
        self._ends.push_async_callback(_end, commands)
        self._run(Ticker(lambda: commands.players, bus).run())
        people = dict(_VOICE) if used else dict(_VOICE[:3]) | {"Oyun Odası 🎮": 0}
        guilds = GUILDS if self.scene == "long" else GUILDS[:1]
        self.discord = DemoDiscord(commands, guilds, people)
        history, stats = History(database), Stats(database)
        recaps = Recaps(commands, stats, settings, Meta(database), self.discord, lambda: [GUILD])
        self._run(recaps.run())
        self._parts = Parts(
            commands,
            settings,
            self.discord,
            Catalog(history, library),
            youtube,
            watcher,
            Events(database, recorder),
            Playlists(commands, PlaylistStore(database), youtube, library),
            history,
            library,
            Favorites(commands, marks, library),
            blocks,
            stats,
            recaps,
            LyricsFinder(youtube, _ask_nobody),
            Picks(Taste(database), marks, blocks, youtube, Meta(database)),
        )
        if used:
            await self._begin(commands)

    def _run(self, work) -> asyncio.Task:
        task = asyncio.create_task(work)

        async def end() -> None:
            task.cancel()
            await asyncio.wait([task])

        self._ends.push_async_callback(end)
        return task

    async def _fill(self, database: Database) -> None:
        """History, log, settings, playlists and files."""
        past = Past()
        recorder = Recorder(database, past)
        await past.happen(recorder)
        await recorder.close()

        channel = TEXTS[0].id
        values = {"volume": 65, "crossfade": 5, "autoplay": True}
        if self.scene != "trouble":
            values["recap_channel"] = channel
        values |= {"card_channel": channel, "alert_channel": channel, "alert_user": PEOPLE[0].id}
        await SettingsStore(database).save({GUILD: values, BOT: {"log_days": 14}})

        await asyncio.to_thread(fill, self._folder / "music")
        named, limit = SONGS[: len(_NAMED)], 500
        elsewhere = "https://ses.example/kayit.mp3"
        mixed = [
            *named,
            Track(f"url:{elsewhere}", "Başka Siteden Bir Kayıt", "", 95, elsewhere, "", "generic"),
            Track("file:Ses Kaydı 0012.wav", "Ses Kaydı 0012", source="file"),
            Track("file:Silinmiş Dosya.mp3", "Silinmiş Dosya", source="file"),
        ]
        marks = MarkStore(database)
        favorites = [*named[:6], *OTHERS[:30]]
        if self.scene == "long":
            favorites = [_lengthened(song) for song in favorites]
        for song in reversed(favorites):
            await marks.add_favorite(GUILD, SHARED, song, limit)
        for song in (OTHERS[40], named[7], OTHERS[60]):
            await marks.set_block(GUILD, song, True)
        lists = PlaylistStore(database)
        await lists.append(GUILD, "Yol Şarkıları", OTHERS[:24], limit, create=True)
        await lists.append(GUILD, "50/50 <b>%100</b> Karışık? 🎵", mixed, limit, create=True)
        await lists.append(GUILD, "Bütün Zamanlar", OTHERS[100:400], limit, create=True)
        await lists.create(GUILD, "Haftanın Yenileri", list_address("PLdemoYeni"))
        await lists.create(GUILD, "Yeni Liste")

    async def _begin(self, commands: Commands) -> None:
        """Queue the songs of the scene and join a voice channel."""
        player = commands.player(GUILD)
        first = BY_TITLE["Gece Otobüsü 🚌🌙"]
        if self.scene == "long":
            songs = [_lengthened(song) for song in OTHERS[:500]]
            songs[2:2] = SONGS[: len(_NAMED)]
            songs = [SONGS[len(_NAMED) - 1], *songs[:500]]  # begins with the longest title

            async def fetch() -> tuple[str, list[Track]]:
                return "Bütün Zamanlar", songs

            actor = Actor(PEOPLE[3], "discord")
            await commands.add_tracks(GUILD, fetch, actor, action="playlist_play")
        else:
            for song, who in zip(SONGS[:10], itertools.cycle(PEOPLE), strict=False):
                await commands.add_track(GUILD, song, Actor(who, "discord"))
            if self.scene == "playing":
                player.queue.items[0].resume_at = 20.0
                player.add([QueueItem(song, AUTOPLAY, autoplay=True) for song in OTHERS[60:62]])
        before = (first, BY_TITLE["Deniz Feneri"])
        player.queue.history.extend(QueueItem(song, PEOPLE[1]) for song in before)
        await self.discord.join(GUILD, next(iter(self.discord.voice_channels(GUILD))).id)
        if self.scene == "trouble":
            self._coming_and_going = self._run(self._come_and_go())

    async def _come_and_go(self) -> None:
        """Lose Discord again and again, until somebody decides about it."""
        await asyncio.sleep(BACK_SECONDS / 3)
        while True:
            self.discord.become(OFF)
            await asyncio.sleep(AWAY_SECONDS)
            self.discord.become(ON)
            await asyncio.sleep(BACK_SECONDS)

    def set_discord(self, state: str) -> None:
        if self._coming_and_going is not None:
            self._coming_and_going.cancel()
        self.discord.become(state)

    # --- The server ---

    async def serve(self, port: int) -> int:
        """Like server.serve(), with the routes of this tool. Returns the port."""
        app = server.make_app(self._parts, server.STATIC)
        app.middlewares.append(self._adapt)
        app.router.add_get("/demo", self._show)
        app.router.add_get("/demo/covers/{name}.svg", self._cover)
        app.router.add_get("/demo/cookies/{name}.txt", self._cookies)
        app.router.add_post("/demo/scene/{name}", self._change_scene)
        app.router.add_post("/demo/discord/{state}", self._change_discord)
        app.router.add_post("/demo/stop", self._stop)
        self.discord.on_change = app[live.LIVE].refresh
        runner = server._Runner(app, access_log=None, shutdown_timeout=0.2)
        self._ends.push_async_callback(runner.cleanup)
        await runner.setup()
        try:
            await web.TCPSite(runner, HOST, port).start()
        except OSError as error:
            sys.exit(f"Port {port} cannot be used, choose another one with --port: {error}")
        port = runner.addresses[0][1]
        self._address = f"http://{HOST}:{port}"
        # The live state does not pass _adapt().
        live._dump = lambda kind, content: self._with_covers(_dump(kind, content))
        return port

    async def close(self) -> None:
        await self._ends.aclose()

    def _with_covers(self, text: str) -> str:
        return text.replace(COVERS, f"{self._address}/demo/covers/")

    @web.middleware
    async def _adapt(self, request: web.Request, handler) -> web.StreamResponse:
        """The covers come from here, which the content security policy allows as 'self': only
        that has to be the address in the browser too, and not http://localhost."""
        if request.path == "/" and f"http://{request.host}" != self._address:
            return web.Response(status=302, headers={"Location": f"{self._address}/"})
        given = await handler(request)
        if isinstance(given, web.Response) and given.content_type == "application/json":
            given.text = self._with_covers(given.text)
        return given

    async def _show(self, request: web.Request) -> web.Response:
        return web.json_response({"scene": self.scene, "discord": self.discord.state})

    async def _cover(self, request: web.Request) -> web.Response:
        name = request.match_info["name"]
        if name not in LOOKS:
            raise web.HTTPNotFound
        return web.Response(text=draw(name), content_type="image/svg+xml")

    async def _cookies(self, request: web.Request) -> web.Response:
        name = request.match_info["name"]
        if name not in COOKIES:
            raise web.HTTPNotFound
        headers = {"Content-Disposition": f'attachment; filename="cookies-{name}.txt"'}
        return web.Response(text=COOKIES[name], headers=headers)

    async def _change_scene(self, request: web.Request) -> web.Response:
        """Answers when the next scene is ready. Then the server is away for a moment."""
        name = request.match_info["name"]
        if name not in SCENES:
            raise web.HTTPNotFound
        self._wishes.put_nowait(name)
        await self.replaced.wait()
        return web.json_response({"scene": name})

    async def _change_discord(self, request: web.Request) -> web.Response:
        state = request.match_info["state"]
        if state not in (ON, OFF, NEVER):
            raise web.HTTPNotFound
        self.set_discord(state)
        return web.json_response({"discord": state})

    async def _stop(self, request: web.Request) -> web.Response:
        self._wishes.put_nowait(None)
        return web.json_response({})


_dump = live._dump


async def _know_problem(meta: Meta, cookies: Path) -> None:
    """What Health stores once a check has found out that YouTube does not take the cookies."""
    now = time.time()
    state = {
        "checked": now - 1800,
        "file": cookie_file.stamp(cookies),
        "found": "cookies",
        "since": now - 7500,
        "serious": True,
        "told": True,
        "alerts": {"cookies": now - 7500},
    }
    await meta.set(health.KEY, json.dumps(state))


async def _ask_nobody(title: str, artist: str) -> list:
    """Instead of LRCLIB, which has no invented songs."""
    return []


async def _end(commands: Commands) -> None:
    commands.stop()
    await asyncio.gather(*(player.detach() for player in commands.players))
    await commands.close()


def _lengthened(song: Track) -> Track:
    """Every third one, so that short and long titles are side by side."""
    number = int(song.key[-3:])
    if number % 3:
        return song
    more = " <em>(Uzatılmış Konser Kaydı, Bütün Alkışlarla Birlikte)</em>" * (number % 4 + 1)
    return replace(song, title=song.title + more)


# --- The process ---


def on_signals(stop: Callable[[], None]) -> None:
    loop = asyncio.get_running_loop()

    def on_signal(number: int, frame: object) -> None:
        with contextlib.suppress(RuntimeError):  # the loop is closed, it is ending already
            loop.call_soon_threadsafe(stop)

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):  # the last one: Ctrl+Break on Windows
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), on_signal)


def read_keyboard(on_line: Callable[[str], None]) -> None:
    """Call `on_line` in the event loop for each line, as long as there is a keyboard."""
    loop = asyncio.get_running_loop()

    def read() -> None:
        # Not sys.stdin: a thread that waits in there disturbs the end of the process.
        with contextlib.suppress(OSError, RuntimeError):  # no stdin; the loop is closed
            while text := os.read(0, 1000):
                for line in text.decode("utf-8", "replace").split():
                    loop.call_soon_threadsafe(on_line, line)

    threading.Thread(target=read, daemon=True).start()


async def run(scene: str, port: int) -> None:
    wishes: asyncio.Queue[str | None] = asyncio.Queue()
    site: Site | None = None

    def on_line(line: str) -> None:
        if line in SCENES:
            wishes.put_nowait(line)
        elif line == "q":
            wishes.put_nowait(None)
        elif line in (ON, OFF, NEVER) and site is not None:
            site.set_discord(line)
        else:
            print(f"? {', '.join(SCENES)}, {ON}, {OFF}, {NEVER}, q", flush=True)

    on_signals(lambda: wishes.put_nowait(None))
    read_keyboard(on_line)
    with tempfile.TemporaryDirectory(prefix="eca-panel-demo-") as folder:
        try:
            for number in itertools.count():
                following = Site(scene, Path(folder) / str(number), wishes)
                try:
                    await following.open()
                except BaseException:
                    await following.close()
                    raise
                if site is not None:
                    site.replaced.set()
                    await site.close()
                site = following
                port = await site.serve(port)
                print(f"{scene}: http://{HOST}:{port}  (q: quit)", flush=True)
                scene = await wishes.get()
                if scene is None:
                    return
        finally:
            if site is not None:
                await site.close()


def main() -> None:
    if sys.argv[1:] == ["--worker"]:
        work()
    parser = argparse.ArgumentParser(description="The web server of the bot with invented songs.")
    parser.add_argument("--scene", choices=SCENES, default="playing")
    parser.add_argument("--port", type=int, default=8080)
    options = parser.parse_args()
    set_up_logging()
    asyncio.run(run(options.scene, options.port))


if __name__ == "__main__":
    main()
