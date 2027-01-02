"""Favorites, blocks, statistics, recaps and lyrics over the API, with a real database."""

import re
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fakes import stream_of
from test_library import library, lock, music, put  # noqa: F401 (fixtures)
from test_stats import Plays
from test_web_library import GUILD, ID, SIGNED
from test_web_library import Site as LibrarySite

from eca_bot.core.blocks import Blocks
from eca_bot.core.favorites import Favorites
from eca_bot.core.lyrics import NoLyrics
from eca_bot.core.picks import Picks
from eca_bot.core.recaps import Recaps
from eca_bot.model import Actor, Requester, Track
from eca_bot.storage.marks import SHARED, MarkStore
from eca_bot.storage.meta import Meta
from eca_bot.storage.taste import Taste
from eca_bot.web import api_fun
from eca_bot.youtube.client import Lyrics
from eca_bot.youtube.errors import TEXTS, YouTubeError

TZ = ZoneInfo("Europe/Istanbul")
BIG = 1234567890123456789
AYSE = Actor(Requester(BIG, "Ayşe"), "discord")
NOW = datetime(2026, 12, 30, 15, 30, tzinfo=TZ)


class Site(LibrarySite):
    async def serve(self):
        store = MarkStore(self.db)
        self.blocks = self.commands._blocks = Blocks(store)
        await self.blocks.load()
        self.favorites = Favorites(self.commands, store, self.files)
        self.plays = Plays(self.db)
        self.posted = []
        self.asked = []
        self.recaps = Recaps(
            self.commands,
            self.plays.stats,
            self.settings,
            Meta(self.db),
            SimpleNamespace(post=self._post),
            lambda: [GUILD],
            clock=NOW.timestamp,
        )
        self.lyrics = SimpleNamespace(of=self._lyrics)
        self.picks = Picks(
            Taste(self.db),
            store,
            self.blocks,
            SimpleNamespace(related=self._related),
            Meta(self.db),
            clock=NOW.timestamp,
        )
        await super().serve()

    @property
    def fun(self):
        return {
            "favorites": self.favorites,
            "blocks": self.blocks,
            "stats": self.plays.stats,
            "recaps": self.recaps,
            "lyrics": self.lyrics,
            "picks": self.picks,
        }

    async def _post(self, guild_id, view):
        self.posted.append((guild_id, view))

    async def _lyrics(self, track):
        self.asked.append(track.key)
        if track.title == "Enstrümantal":
            raise NoLyrics("🔍 yok")
        return Lyrics("la la\nla", "Kaynak")

    async def _related(self, video_id, limit, priority):
        self.asked.append(video_id)
        if video_id == "Kopuk":
            raise YouTubeError("network", "x")
        return [named(f"{video_id}{number}", artist=f"Biri {number}") for number in range(5)]

    def show(self, *tracks):
        self.catalog.remember(tracks)

    async def ok(self, path, **body):
        status, answer = await self.post(path, **body)
        assert status == 200, answer
        return answer

    async def songs(self, path):
        status, answer = await self.get(path)
        assert status == 200, answer
        return answer["songs"]


@pytest.fixture
async def site(tmp_path, library, monkeypatch):  # noqa: F811
    monkeypatch.setattr(api_fun, "time", SimpleNamespace(time=NOW.timestamp))
    site = Site()
    await site.start(tmp_path, library)
    yield site
    await site.end()


def named(title, **changes):
    values = {"artist": "Sanatçı", "duration": 200, "url": f"https://y/{title}"}
    return Track(f"yt:{title}", title, **values | changes)


# --- Favorites and blocks ---


async def test_favorites_of_the_panel_are_the_shared_ones(site):
    await site.favorites.add(GUILD, BIG, named("Benim"), AYSE)
    assert await site.songs("favorites") == []
    site.show(named("A"), named("B"))
    assert await site.ok("favorites/add", key="yt:A") == {"title": "A"}
    await site.ok("favorites/add", key="yt:B")
    await site.ok("favorites/add", key="yt:B")  # twice is no mistake
    assert [track["title"] for track in await site.songs("favorites")] == ["B", "A"]
    assert (await site.get("favorites", guild=6))[1] == {"songs": []}

    answer = await site.ok("favorites/play")
    assert (answer["count"], answer["missing"]) == (2, 0)
    assert await site.ok("favorites/remove", key="yt:A") == {"title": "A"}
    assert [track["title"] for track in await site.songs("favorites")] == ["B"]
    status, answer = await site.post("favorites/remove", key="yt:A")
    assert status == 400 and "favorilerde değil" in answer["error"]
    assert [track.title for track in await site.favorites.tracks(GUILD, BIG)] == ["Benim"]


async def test_playing_no_favorites(site):
    status, answer = await site.post("favorites/play")
    assert status == 400 and "Ortak favorilerde şarkı yok" in answer["error"]


async def test_marks_have_public_keys_only(site):
    signed = Track(f"url:{SIGNED}", "Kayıt", url=SIGNED, source="generic")
    site.show(signed)
    (key,) = [key for key in site.catalog._shown if key.startswith("url#")]
    for path in ("favorites", "blocks"):
        await site.ok(f"{path}/add", key=key)
        (shown,) = await site.songs(path)
        assert shown["key"] == key and "geheim" not in str(shown)
        await site.ok(f"{path}/remove", key=key)
        assert await site.songs(path) == []


async def test_shown_marks_can_be_queued(site):
    await site.favorites.add(GUILD, SHARED, named("A"), AYSE)
    await site.songs("favorites")
    assert (await site.ok("queue", key="yt:A"))["title"] == "A"


async def test_block_and_take_back(site):
    site.show(named("A"))
    await site.ok("blocks/add", key="yt:A")
    assert site.blocks.has(GUILD, "yt:A") and not site.blocks.has(6, "yt:A")
    assert [track["title"] for track in await site.songs("blocks")] == ["A"]
    await site.ok("blocks/remove", key="yt:A")
    assert not site.blocks.has(GUILD, "yt:A") and await site.songs("blocks") == []
    await site.ok("blocks/remove", key="yt:A")  # somebody else was faster
    kinds = [event.data["on"] for event in site.rig.events if event.kind == "blocks_changed"]
    assert kinds == [True, False]


async def test_block_of_a_lost_file_can_be_taken_back(site):
    gone = Track("file:yok.mp3", "yok", source="file")
    await site.blocks.set(GUILD, gone, True)
    await site.ok("blocks/remove", key="file:yok.mp3")
    assert not site.blocks.has(GUILD, gone.key)


async def test_video_that_is_only_an_id_is_looked_up(site):
    site.youtube.results[f"yt:{ID}"] = stream_of(Track(f"yt:{ID}", "Bulundu", "Biri", 200))
    await site.ok("favorites/add", key=f"yt:{ID}")
    (shown,) = await site.songs("favorites")
    assert (shown["key"], shown["title"]) == (f"yt:{ID}", "Bulundu")


@pytest.mark.parametrize("path", ["favorites/add", "blocks/add"])
async def test_unknown_song_cannot_be_marked(site, path):
    status, answer = await site.post(path, key="yt:?")
    assert status == 400 and "artık tanımıyor" in answer["error"]


# --- Statistics ---


async def test_stats_of_each_period_and_a_wrong_one(site):
    midnight = NOW.replace(hour=0, minute=0)
    for title, days in (("Bugün", 0), ("Hafta", 6), ("Ay", 29), ("Yıl", 300), ("Eski", 700)):
        at = (midnight - timedelta(days=days)).timestamp()
        await site.plays.add(title, at=at, artist="Biri", listened=100.0)
    sizes = {"week": (2, 7, "day"), "month": (3, 30, "day"), "year": (4, 12, "month")}
    for period, (plays, slices, unit) in (sizes | {"all": (5, 24, "month")}).items():
        status, answer = await site.get("stats", period=period)
        assert status == 200
        assert (answer["plays"], answer["unit"]) == (plays, unit), period
        assert answer["listened"] == 100.0 * plays
        assert len(answer["timeline"]) == slices, period
        assert sum(map(sum, answer["heatmap"])) == plays and len(answer["heatmap"]) == 7
        assert len(answer["songs"]) == plays
        assert answer["artists"] == [{"name": "Biri", "count": plays}]
        assert answer["people"] == [{"name": "Ali", "count": plays}]
    assert answer["songs"][0]["track"]["title"] == "Bugün" and answer["songs"][0]["count"] == 1
    assert set(answer["timeline"][0]) == {"start", "seconds"}
    for params in ({"period": "day"}, {}):
        status, answer = await site.get("stats", **params)
        assert status == 400 and answer["error"].startswith("❌ Dönem")


async def test_stats_without_any_play(site):
    answer = (await site.get("stats", period="week"))[1]
    assert (answer["plays"], answer["songs"], answer["timeline"]) == (0, [], [])


async def test_stats_tell_no_ids(site):
    await site.plays.add("A", at=NOW.timestamp() - 60, by=(BIG, "Ayşe"))
    await site.plays.add(
        "A", "skipped", at=NOW.timestamp() - 30, by=(BIG, "Ayşe"), skipped_by=(BIG, "Ayşe")
    )
    async with site.client.get(f"/api/guilds/{GUILD}/stats?period=week") as answer:
        text = await answer.text()
    assert "Ayşe" in text.encode().decode("unicode_escape") and not re.search(r"\d{17}", text)


async def test_stats_are_kept_for_a_minute(site):
    await site.plays.add("A", at=NOW.timestamp() - 60)
    first = await site.get("stats", period="week")
    await site.plays.add("B", at=NOW.timestamp() - 30)
    site.catalog._shown.clear()
    assert await site.get("stats", period="week") == first
    assert (await site.ok("queue", key="yt:A"))["title"] == "A"  # remembered again
    assert (await site.get("stats", guild=6, period="week"))[1]["plays"] == 0
    await site.settings.set(GUILD, "timezone", "Asia/Tokyo")
    assert (await site.get("stats", period="week"))[1]["plays"] == 2


# --- Recaps ---


async def test_preview_is_what_is_sent(site):
    await site.settings.set(GUILD, "recap_channel", 80)
    await site.plays.add("A <b>", at=NOW.timestamp() - 60, artist="Biri")
    status, answer = await site.get("recaps", kind="weekly")
    assert status == 200 and site.posted == []
    await site.ok("recaps/send", kind="weekly")
    ((guild_id, view),) = site.posted
    assert guild_id == GUILD
    assert answer["recap"] == {
        "title": view.title,
        "intro": view.intro,
        "sections": [{"title": title, "lines": list(lines)} for title, lines in view.sections],
    }
    assert "1. A <b> · Biri, 1 kez" in answer["recap"]["sections"][0]["lines"]
    assert (await site.get("recaps", kind="monthly"))[1] == {"recap": None}


async def test_send_without_a_channel(site):
    await site.plays.add("A", at=NOW.timestamp() - 60)
    status, answer = await site.post("recaps/send", kind="weekly")
    assert status == 400 and "Ayarlar'dan özet kanalı seç" in answer["error"]


async def test_unknown_kind_of_recap(site):
    for status, answer in (
        await site.get("recaps", kind="daily"),
        await site.get("recaps"),
        await site.post("recaps/send", kind="daily"),
    ):
        assert status == 400 and "haftalık" in answer["error"]


# --- Lyrics ---


async def test_lyrics(site):
    site.show(named("A"), named("Enstrümantal"))
    status, answer = await site.get("lyrics", key="yt:A")
    assert (status, answer) == (200, {"text": "la la\nla", "source": "Kaynak"})
    assert await site.get("lyrics", key="yt:Enstrümantal") == (200, {"none": "🔍 yok"})
    assert not [event for event in site.rig.events if event.kind == "command"]


async def test_lyrics_of_an_unknown_song(site):
    for params in ({"key": "yt:?"}, {}):
        status, answer = await site.get("lyrics", **params)
        assert status == 400 and "artık tanımıyor" in answer["error"]
    assert site.asked == []


# --- All of them ---


@pytest.mark.parametrize(
    "path",
    "favorites/add favorites/remove favorites/play blocks/add blocks/remove recaps/send".split(),
)
async def test_foreign_origin_is_refused(site, path):
    body = {"key": "yt:A", "kind": "weekly"}
    status, _ = await site.post(path, headers={"Origin": "https://evil.example"}, **body)
    assert status == 403 and site.posted == []


# --- Picks ---


async def test_picks_can_be_queued(site):
    assert await site.get("explore/picks") == (200, {"shelves": []})
    await site.favorites.add(GUILD, SHARED, named("A"), AYSE)
    status, answer = await site.get("explore/picks")
    (shelf,) = answer["shelves"]
    assert (status, shelf["title"]) == (200, "Sizin için")
    assert [song["title"] for song in shelf["songs"]] == ["A0", "A1", "A2", "A3", "A4"]
    await site.ok("queue", key=shelf["songs"][0]["key"])
    assert (await site.get("explore/picks", guild=6))[1] == {"shelves": []}
    assert (await site.get("explore/picks", guild=7))[0] == 404
    assert site.asked == ["A"]


async def test_picks_are_renewed(site):
    await site.favorites.add(GUILD, SHARED, named("A"), AYSE)
    assert len((await site.ok("explore/picks/renew"))["shelves"]) == 1
    status, answer = await site.post("explore/picks/renew")
    assert (status, answer["error"][:1]) == (400, "⏳")
    assert site.told[-2:] == [("renew_picks", "Panel")] * 2


async def test_picks_without_youtube(site):
    await site.favorites.add(GUILD, SHARED, named("Kopuk"), AYSE)
    assert await site.get("explore/picks") == (400, {"error": TEXTS["network"]})
    assert site.told[-1] == ("explore_picks", "Panel")
