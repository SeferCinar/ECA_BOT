"""Lyrics from YouTube Music and LRCLIB, both played by fakes. All texts are made up."""

import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from eca_bot.core import answers, lrclib
from eca_bot.core.errors import UserError
from eca_bot.core.lrclib import best_of, terms_of
from eca_bot.core.lyrics import LyricsFinder
from eca_bot.model import Track
from eca_bot.youtube.client import Lyrics
from eca_bot.youtube.errors import YouTubeError

FROM_YOUTUBE = Lyrics("satır bir\nsatır iki", "LyricFind")


def track(title, artist="", duration=None, key="yt:abc"):
    return Track(key, title, artist, duration)


def row(title="Deniz", artist="Ada", duration=200.0, text="satır", **more):
    names = {"trackName": title, "artistName": artist, "duration": duration, "plainLyrics": text}
    return names | more


# --- What is asked for ---


@pytest.mark.parametrize(
    "title, artist, terms",
    [
        ("Ada - Deniz (Official Video)", "", ("Deniz", "Ada")),
        ("Deniz (feat. Can) [4K]", "Ada", ("Deniz", "Ada")),
        ("Deniz ft. Can & Efe", "Ada", ("Deniz", "Ada")),
        ("Ada feat. Can - Deniz [Remastered 2011]", "", ("Deniz", "Ada")),
        ("ADA – Deniz (Lyric Video) (HD)", "Ada", ("Deniz", "Ada")),
        ("Deniz (Akustik)", "Ada", ("Deniz (Akustik)", "Ada")),
        ("Deniz - Gece", "Ada", ("Deniz - Gece", "Ada")),
        ("Clipper (Mvp)", "Ada", ("Clipper (Mvp)", "Ada")),
        ("Deniz", "", None),
        ("(Official Video)", "Ada", None),
        ("https://youtu.be/abc", "", None),
        ("https://example.com/a - b.mp3", "", None),
    ],
)
def test_terms(title, artist, terms):
    assert terms_of(track(title, artist)) == terms


# --- What is taken ---


def test_same_title_of_another_artist_is_refused():
    song = track("Deniz", "Ada", 200)
    assert best_of([row(artist="Can"), row(artist="")], song) is None
    assert best_of([row(artist="Ada & Can", text="evet")], song) == "evet"
    assert best_of([row(artist="ADA", text="evet")], track("Deniz", "AdaVEVO", 200)) == "evet"


def test_another_title_is_refused():
    assert best_of([row("Deniz Gözlüm")], track("Deniz", "Ada", 200)) is None
    assert best_of([row("DENİZ (feat. Can)")], track("Deniz", "Ada", 200)) == "satır"


def test_same_song_of_another_length_is_refused():
    assert best_of([row(duration=271)], track("Deniz", "Ada", 190)) is None
    assert best_of([row(duration=200)], track("Deniz", "Ada", 190)) == "satır"
    assert best_of([row(duration=271)], track("Deniz", "Ada")) == "satır"  # it is not known


def test_closest_length_with_a_text_wins():
    found = [
        row(duration=195, text="uzak"),
        row(duration=None, text="bilinmiyor"),
        row(duration=200, text=None, instrumental=True),
        row(duration=201, text="  "),
        row(duration=202, text="yakın\n"),
    ]
    assert best_of(found, track("Deniz", "Ada", 200)) == "yakın"
    assert best_of(found[1:4], track("Deniz", "Ada", 200)) == "bilinmiyor"


def test_odd_rows_do_no_harm():
    odd = [None, 5, {}, row(title=None), row(artist=7), row(text=3), row(duration="x", text="ok")]
    assert best_of(odd, track("Deniz", "Ada", 200)) == "ok"


# --- The order, and what is remembered ---


class Sources:
    """`youtube` and `rows` are what the two give; an exception is raised."""

    def __init__(self):
        self.youtube = None
        self.rows = []
        self.asked = []
        self.finder = LyricsFinder(self, self.ask)

    async def lyrics(self, video_id):
        self.asked.append(video_id)
        await asyncio.sleep(0)
        return self._give(self.youtube)

    async def ask(self, title, artist):
        self.asked.append((title, artist))
        await asyncio.sleep(0)
        return self._give(self.rows)

    def _give(self, answer):
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def text(self, song):
        try:
            return (await self.finder.of(song)).text
        except UserError as error:
            return str(error)


@pytest.fixture
def sources():
    return Sources()


SONG = track("Deniz", "Ada", 200)
FILE = track("Deniz", "Ada", 200, key="file:a.mp3")
ASKED = ("Deniz", "Ada")
NONE, FAILED = "🔍 Bu şarkının sözleri", "❌ Sözler şu an alınamadı"


async def test_youtube_first_then_lrclib(sources):
    sources.youtube, sources.rows = FROM_YOUTUBE, [row()]
    assert await sources.finder.of(SONG) == FROM_YOUTUBE and sources.asked == ["abc"]
    other = track("Deniz", "Ada", 200, key="yt:other")
    sources.youtube = None
    assert await sources.finder.of(other) == Lyrics("satır", "LRCLIB")
    assert sources.asked == ["abc", "other", ASKED]


async def test_lrclib_stands_in_for_a_failing_youtube(sources):
    sources.youtube, sources.rows = YouTubeError("network", "x"), [row()]
    assert await sources.text(SONG) == "satır"


async def test_files_are_not_looked_for_on_youtube(sources):
    sources.youtube, sources.rows = FROM_YOUTUBE, [row()]
    assert await sources.text(FILE) == "satır" and sources.asked == [ASKED]


async def test_song_without_an_artist_is_only_asked_of_youtube(sources):
    assert (await sources.text(track("Deniz"))).startswith(NONE) and sources.asked == ["abc"]


async def test_not_found_is_remembered_and_failures_are_not(sources, monkeypatch):
    class Clock:
        now = 0.0

        def monotonic(self):
            return self.now

    clock = Clock()
    monkeypatch.setattr(answers, "time", clock)
    for failure in (TimeoutError(), ValueError("x")):
        sources.rows = failure
        assert (await sources.text(FILE)).startswith(FAILED)
    sources.rows = []
    assert (await sources.text(FILE)).startswith(NONE)
    asked = len(sources.asked)
    sources.rows = [row()]
    clock.now = 3599
    assert (await sources.text(FILE)).startswith(NONE) and len(sources.asked) == asked == 3
    clock.now = 3601
    assert await sources.text(FILE) == "satır" and len(sources.asked) == 4
    clock.now += 24 * 3600 - 1
    assert await sources.text(FILE) == "satır" and len(sources.asked) == 4
    clock.now += 2
    await sources.text(FILE)
    assert len(sources.asked) == 5


async def test_nothing_found_while_one_source_fails_is_not_remembered(sources):
    sources.youtube = YouTubeError("network", "x")
    assert (await sources.text(SONG)).startswith(FAILED)
    sources.youtube = FROM_YOUTUBE
    assert await sources.text(SONG) == FROM_YOUTUBE.text


async def test_same_song_is_asked_for_once_at_a_time(sources):
    sources.youtube = FROM_YOUTUBE
    texts = await asyncio.gather(*(sources.text(SONG) for _ in range(3)))
    assert texts == [FROM_YOUTUBE.text] * 3 and sources.asked == ["abc"]


# --- LRCLIB over the network ---


@pytest.fixture
async def site(monkeypatch):
    """A server in place of LRCLIB, which answers with `site.answer`."""

    async def handle(request):
        server.requests.append(request)
        if server.delay:
            await asyncio.sleep(server.delay)
        return server.answer

    app = web.Application()
    app.router.add_get("/api/search", handle)
    server = TestServer(app)
    server.requests, server.delay = [], 0
    server.answer = web.json_response([row()])
    await server.start_server()
    monkeypatch.setattr(lrclib, "URL", str(server.make_url("/api/search")))
    yield server
    await server.close()


async def test_only_title_and_artist_leave_the_bot(site):
    assert await lrclib.ask("Deniz & Gece", "Ada") == [row()]
    (request,) = site.requests
    assert dict(request.query) == {"track_name": "Deniz & Gece", "artist_name": "Ada"}
    assert request.headers["User-Agent"] == "discord-music-bot"
    assert set(request.headers) <= {"Host", "User-Agent", "Accept", "Accept-Encoding"}


@pytest.mark.parametrize(
    "answer",
    [
        web.Response(text="<html>", content_type="text/html"),
        web.Response(status=500, text="[]"),
        web.Response(status=302, headers={"Location": "/elsewhere"}),
        web.Response(text='{"code": 1}'),
        web.Response(body=b"\xff\xfe"),
        web.Response(text=json.dumps([row(text="x" * 1_100_000)])),
    ],
    ids=["html", "500", "redirect", "no list", "bytes", "large"],
)
async def test_large_or_broken_answer(site, sources, answer):
    site.answer = answer
    sources.finder = LyricsFinder(sources, lrclib.ask)
    assert (await sources.text(FILE)).startswith(FAILED)


async def test_slow_or_dead_server(site, sources, monkeypatch):
    sources.finder = LyricsFinder(sources, lrclib.ask)
    monkeypatch.setattr(lrclib, "SECONDS", 0.05)
    site.delay = 1
    assert (await sources.text(FILE)).startswith(FAILED)
    monkeypatch.setattr(lrclib, "URL", "http://127.0.0.1:1/api/search")
    assert (await sources.text(FILE)).startswith(FAILED)
