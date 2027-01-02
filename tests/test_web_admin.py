"""The settings, the log and the cookies over the API, with a real database."""

import asyncio
import json
import logging
import time

import pytest
from aiohttp.test_utils import TestClient, TestServer
from fakes import FakeLibrary, Rig, song
from test_commands import FakeYouTube
from test_web_live import until
from test_web_server import FakeDiscord
from test_youtube_health import LINE, OFFLINE
from test_youtube_health import FakeYouTube as CheckedYouTube
from yarl import URL

from eca_bot.core.commands import Commands
from eca_bot.core.events import Event
from eca_bot.core.settings import BOT, SETTINGS, Settings
from eca_bot.logs import hide_requests
from eca_bot.model import Actor, QueueItem, Requester, Track
from eca_bot.player.audio import DeckError
from eca_bot.storage.db import Database
from eca_bot.storage.events import Events, Stored
from eca_bot.storage.meta import Meta
from eca_bot.storage.recorder import Recorder
from eca_bot.storage.settings import SettingsStore
from eca_bot.web.interfaces import Guild, Parts, TextChannel
from eca_bot.web.server import make_app, serve
from eca_bot.web.views import event_view, stored_view, track_view
from eca_bot.youtube.health import Health

GUILD, OTHER = 5, 6
BIG = 2**60 + 1  # JavaScript would round it
SIGNED = "https://x.example/a.mp3?sig=geheim"
SIGNED_PATH = "https://x.example/hls/signature/geheim/a.m3u8"
ALI = Actor(Requester(7, "Ali"), "discord")


class Site:
    """The real server, recorder and settings over a player with fakes around it."""

    async def start(self, folder):
        self.db = await Database.open(folder / "bot.db")
        self.rig = Rig()
        self.bus = self.rig.bus
        youtube = self.rig.player._loads._resolver = FakeYouTube()
        self.settings = Settings(SettingsStore(self.db), self.bus)
        self.recorder = Recorder(self.db, self.bus, keep_days=self.settings.log_days)
        await self.recorder.start()
        self.made = []  # the guilds with a player

        def make_player(guild_id):
            self.made.append(guild_id)
            return self.rig.player

        self.commands = Commands(youtube, self.bus, make_player, self.settings, FakeLibrary(), None)
        self.discord = FakeDiscord(Guild(GUILD, "Ev", ""), Guild(OTHER, "Diğer", ""))
        self.discord.texts = [
            TextChannel(BIG, "genel", writable=True, embeds=True),
            TextChannel(81, "duyuru", writable=False, embeds=False),
            TextChannel(82, "sade", writable=True, embeds=False),
        ]
        self.youtube, self.cookies = CheckedYouTube(), folder / "cookies.txt"
        self.health = Health(self.youtube, self.bus, Meta(self.db), self.cookies)
        await self.health.load()
        self.parts = Parts(
            self.commands,
            self.settings,
            self.discord,
            None,
            youtube,
            self.health,
            Events(self.db, self.recorder),
            playlists=None,
            history=None,
            library=None,
            favorites=None,
            blocks=None,
            stats=None,
            recaps=None,
            lyrics=None,
            picks=None,
        )
        self.client = TestClient(TestServer(make_app(self.parts, folder / "none")))
        await self.client.start_server()

    async def end(self):
        await self.client.close()
        await self.commands.close()
        await self.rig.player.detach()
        await self.recorder.close()
        await self.db.close()

    async def get(self, path, *, guild=GUILD, **params):
        """Status and answer."""
        async with self.client.get(f"/api/guilds/{guild}/{path}", params=params) as answer:
            return answer.status, await answer.json()

    async def patch(self, *, guild=GUILD, **values):
        return await self.send({"values": values}, guild)

    async def send(self, body, guild=GUILD):
        headers = {"Origin": str(self.client.make_url("/").origin())}
        path = f"/api/guilds/{guild}/settings"
        async with self.client.patch(path, json=body, headers=headers) as answer:
            return answer.status, await answer.json()

    async def upload(self, body, **headers):
        headers = {"Origin": str(self.client.make_url("/").origin())} | headers
        async with self.client.post("/api/cookies", data=body, headers=headers) as answer:
            return answer.status, await answer.json()

    async def values(self):
        return (await self.get("settings"))[1]["values"]

    async def log(self, **params):
        """The events of the page, newest first."""
        status, answer = await self.get("events", **params)
        assert status == 200, answer
        return answer["events"]

    async def messages(self, **params):
        return [event["message"] for event in await self.log(**params)]

    async def insert(self, *events):
        """Rows as an older release may have written them."""
        rows = [
            (e.ts, e.level, e.kind, e.guild_id, e.op, e.message, json.dumps(e.data)) for e in events
        ]
        query = """INSERT INTO events (ts, level, kind, guild_id, op, message, data)
            VALUES (?, ?, ?, ?, ?, ?, ?)"""
        await self.db.run(lambda con: con.executemany(query, rows))

    def of_kind(self, kind):
        return self.rig.of_kind(kind)


@pytest.fixture
async def site(tmp_path):
    site = Site()
    await site.start(tmp_path)
    yield site
    await site.end()


def an_event(message="x", *, ts=1000.0, level="info", guild_id=GUILD, **data):
    return Event(ts, level, "odd", message, guild_id, None, data)


# --- Reading the settings ---


async def test_settings_are_shown(site):
    await site.settings.set_all(GUILD, {"alert_user": BIG, "volume": 20})
    status, answer = await site.get("settings")
    parts = ["values", "names", "of_the_bot", "bounds", "text_channels", "people"]
    assert status == 200 and list(answer) == parts
    defaults = {key: setting.default for key, setting in SETTINGS.items()}
    assert answer["values"] == defaults | {"alert_user": str(BIG), "volume": 20}
    assert answer["values"]["log_days"] == 14
    assert answer["names"] == {key: setting.name for key, setting in SETTINGS.items()}
    assert answer["of_the_bot"] == ["log_days"]
    assert answer["bounds"] == {
        "volume": {"min": 0, "max": 100},
        "crossfade": {"min": 0, "max": 12},
        "leave_after": {"min": 0, "max": 120},
        "leave_message": {"min": 1, "max": 500},
        "weekly_day": {"min": 0, "max": 6},
        "monthly_day": {"min": 1, "max": 28},
        "log_days": {"min": 1, "max": 90},
    }
    assert answer["text_channels"][:2] == [
        {"id": str(BIG), "name": "genel", "writable": True, "embeds": True},
        {"id": "81", "name": "duyuru", "writable": False, "embeds": False},
    ]
    assert answer["people"] == []
    assert (await site.get("settings", guild=9))[0] == 404


@pytest.mark.parametrize(
    "key", ["volume", "crossfade", "leave_after", "weekly_day", "monthly_day", "log_days"]
)
async def test_bounds_are_those_that_are_checked(site, key):
    bounds = (await site.get("settings"))[1]["bounds"][key]
    fits = SETTINGS[key].fits
    assert fits(bounds["min"]) and fits(bounds["max"])
    assert not fits(bounds["min"] - 1) and not fits(bounds["max"] + 1)


async def test_people_are_those_who_added_songs(site):
    def play(guild_id, user_id, name, ended_at):
        return (guild_id, "yt:a", user_id, name, 0, 10.0, "ended", ended_at)

    plays = [
        play(GUILD, BIG, "Yeni ad", 200.0),
        play(GUILD, BIG, "Eski ad", 100.0),  # the import of v1 comes later, but is older
        play(GUILD, BIG, "", 300.0),
        play(GUILD, 7, "Ali", 50.0),
        play(GUILD, 0, "Panel", 400.0),
        play(GUILD, None, "Kimliksiz", 400.0),
        play(OTHER, 8, "Başka", 400.0),
    ]

    def insert(con):
        con.execute("INSERT INTO tracks (key, title) VALUES ('yt:a', 'A')")
        con.executemany(
            """INSERT INTO plays (guild_id, track_key, requester_id, requester_name, autoplay,
                listened, reason, ended_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            plays,
        )

    await site.db.run(insert)
    _, answer = await site.get("settings")
    assert answer["people"] == [{"id": "7", "name": "Ali"}, {"id": str(BIG), "name": "Yeni ad"}]


# --- Changing them ---


async def test_channel_ids_survive(site):
    assert await site.patch(leave_channel=str(BIG), alert_user=str(BIG)) == (200, {})
    values = await site.values()
    assert values["leave_channel"] == values["alert_user"] == str(BIG)
    assert site.settings.get(GUILD, "leave_channel") == BIG
    assert site.settings.get(GUILD, "alert_user") == BIG
    assert (await site.patch(leave_channel=None))[0] == 200
    assert (await site.values())["leave_channel"] is None


@pytest.mark.parametrize("value", [BIG, 81, True, "genel", "", "-5", "٣", "9" * 20, "9" * 30, []])
async def test_ids_are_text(site, value):
    for key, reason in (("leave_channel", "kanal"), ("alert_user", "kullanıcı")):
        status, answer = await site.patch(**{key: value})
        assert status == 400 and reason in answer["error"]
        assert site.settings.get(GUILD, key) is None


async def test_channel_without_permission_changes_nothing(site):
    before = await site.values()
    for values in (
        {"leave_after": 9, "leave_channel": "81"},
        {"leave_after": 9, "alert_channel": "999"},
        {"card_channel": "82", "log_days": 3, "volume": 20},  # the card needs embeds
    ):
        status, answer = await site.patch(**values)
        assert status == 400 and answer["error"].startswith("❌"), values
    assert await site.values() == before and site.of_kind("setting_changed") == []
    assert [event.data["error"][0] for event in site.of_kind("command")] == ["❌"] * 3
    assert (await site.patch(leave_channel="82"))[0] == 200


async def test_one_invalid_value_changes_nothing(site):
    before = await site.values()
    for values in (
        {"leave_after": 9, "leave_message": " "},
        {"leave_after": 9, "volume": 101},
        {"volume": 20, "speed": 2},
        {"volume": 20, "log_days": 91},
        {"volume": 20, "timezone": None},
        {"leave_after": None},
        {"autoplay": None},  # as an action it would switch over
        {"loop": None},
    ):
        status, answer = await site.patch(**values)
        assert status == 400 and answer["error"].startswith("❌"), values
    assert await site.values() == before and site.rig.player.volume == 50
    for body in ({}, {"values": None}, {"values": [1]}, []):
        assert (await site.send(body))[0] == 400
    assert (await site.patch(guild=0, log_days=3))[0] == 404
    assert site.of_kind("setting_changed") == []


async def test_player_setting_reaches_the_player(site):
    assert await site.patch(volume=20) == (200, {})
    assert site.rig.player.volume == 20
    assert await SettingsStore(site.db).load() == {GUILD: {"volume": 20}}
    (changed,) = site.of_kind("setting_changed")
    assert (changed.data["via"], changed.data["user_name"]) == ("web", "Panel")

    assert (await site.patch(filter="8d", autoplay=True, leave_after=9))[0] == 200
    assert (site.rig.player.filter, site.rig.player.autoplay) == ("8d", True)
    assert site.settings.get(GUILD, "leave_after") == 9
    for off in ("off", None):
        assert (await site.patch(filter="8d"))[0] == (await site.patch(filter=off))[0] == 200
        assert site.rig.player.filter is None


async def test_failing_player_setting_is_told(site):
    await site.rig.play(song("A"))
    site.rig.outcomes = [DeckError("no")]
    status, alone = await site.patch(filter="8d")
    assert status == 400 and "Filtre uygulanamadı" in alone["error"]

    site.rig.outcomes = [DeckError("no")]
    status, answer = await site.patch(filter="8d", volume=20, leave_after=9)
    assert status == 400
    assert answer["error"] == f"{alone['error']} Diğer ayarlar değişti."
    values = await site.values()
    assert (values["filter"], values["volume"], values["leave_after"]) == (None, 20, 9)


async def test_settings_of_the_guild_and_the_bot_are_saved_together(site):
    trigger = """CREATE TRIGGER full BEFORE INSERT ON settings WHEN NEW.key = 'log_days'
                 BEGIN SELECT RAISE(ABORT, 'disk full'); END"""
    await site.db.run(lambda con: con.execute(trigger))
    status, answer = await site.patch(leave_after=9, log_days=3, volume=20)
    assert status == 400 and "eskisi geçerli" in answer["error"]
    values = await site.values()
    assert (values["leave_after"], values["log_days"], values["volume"]) == (5, 14, 50)

    await site.db.run(lambda con: con.execute("DROP TRIGGER full"))
    assert (await site.patch(leave_after=9, log_days=3))[0] == 200
    assert await SettingsStore(site.db).load() == {GUILD: {"leave_after": 9}, BOT: {"log_days": 3}}


async def test_log_days(site):
    now = time.time()
    await site.insert(
        an_event("dört gün", ts=now - 4 * 86400), an_event("iki gün", ts=now - 2 * 86400)
    )
    for days in (0, 91, "3", True, None):
        assert (await site.patch(log_days=days))[0] == 400
    assert await site.messages(kind="odd") == ["iki gün", "dört gün"]

    assert (await site.patch(log_days=3))[0] == 200
    assert (await site.values())["log_days"] == 3 == site.settings.get(BOT, "log_days")

    async with asyncio.timeout(5):  # nobody waits for it
        while await site.messages(kind="odd") != ["iki gün"]:
            pass

    (changed,) = site.of_kind("setting_changed")
    assert changed.guild_id == site.of_kind("command")[-1].guild_id == BOT
    assert site.made == []  # above all no player for guild 0
    for guild in (GUILD, OTHER, 0):
        assert "🎮 Komut: Log saklama süresi = 3 (Panel)" in await site.messages(guild=guild)


# --- The log ---


async def test_steps_of_one_song(site):
    await site.rig.player.attach(site.rig.output)
    item = QueueItem(Track("yt:a", "A", duration=200), ALI.requester)
    site.bus.emit("youtube_job_started", "başka iş", op="başka")
    site.rig.player.add([item])
    # As YouTube sends them: without a guild.
    site.bus.emit("youtube_job_started", "başladı", level="debug", op=item.id, name="resolve")
    site.bus.emit("youtube_job_finished", "bitti", level="debug", op=item.id, name="resolve")
    await until(lambda: site.of_kind("track_started"))
    site.rig.player.skip(ALI.requester)
    told = await site.log(op=item.id, level="error")
    assert [event["kind"] for event in reversed(told)] == [
        "track_added",
        "track_preparing",
        "youtube_job_started",
        "youtube_job_finished",
        "track_started",
        "play_ended",
    ]
    assert {event["op"] for event in told} == {item.id}


async def test_event_has_the_form_of_the_live_connection(site):
    track = Track("yt:dQw4w9WgXcQ", "A", "B", 200, "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    site.bus.emit("track_saved", "x", guild_id=GUILD, op="abc", track=track, user_id=BIG, n=None)
    link = Track("url:https://x.example/a.mp3", "L", url="https://x.example/a.mp3")
    site.bus.emit("track_saved", "y", guild_id=GUILD, track=link)
    bare = Track(track.key, title=track.url, url=track.url)
    site.bus.emit("track_added", "z", guild_id=GUILD, track=bare)
    for address in (SIGNED, SIGNED_PATH, "https://x.example/a?id=1#t", "https://x.example/a#t"):
        song = Track(f"url:{address}", f" {address}", url=address, thumbnail=address)
        site.bus.emit("track_added", "q", guild_id=GUILD, track=song)
    file = Track("file:a b.mp3", "", source="file")
    site.bus.emit("track_added", "f", guild_id=GUILD, track=file)
    for event, told in zip(reversed(site.rig.events), await site.log(), strict=True):
        assert isinstance(told.pop("id"), int)
        assert told == event_view(event)


async def test_old_events_carry_no_secrets(site):
    """They were stored before the bot knew all places where a signature can be."""
    for address in (SIGNED, SIGNED_PATH):
        track = {"key": f"url:{address}", "title": address, "url": address, "thumbnail": address}
        await site.insert(
            an_event(f"💾 {address}", track=track, song=f"url:{address}", names=[address])
        )
    for told, address in zip(await site.log(), (SIGNED_PATH, SIGNED), strict=True):
        assert "geheim" not in json.dumps(told)
        same = Track(f"url:{address}", address, url=address, thumbnail=address)
        assert told["data"]["track"] == track_view(same)
    odd = {"key": None, "title": None, "url": None, "duration": None}
    view = stored_view(Stored(3, an_event(track=odd, other={"title": "x"})))
    assert view["data"]["track"]["title"] and view["data"]["other"] == {"title": "x"}


def test_names_of_lists_are_told_as_they_are():
    """The panel looks for the list by them. All else is cleaned as ever."""
    old, new = "https://a.b/c?d=e", "Cookie: en iyiler"
    names = {"playlist": new, "old_name": old}
    about = {**names, "change": "rename", "note": new, "count": None}
    told = event_view(Event(1.0, "info", "playlist_changed", f"{old} {new}", GUILD, None, about))
    assert told["message"] == "https://a.b/c Cookie: ..."
    assert told["data"] == {**about, "note": "Cookie: ..."}
    other = event_view(Event(1.0, "info", "track_added", "x", GUILD, None, names))
    assert other["data"] == {"playlist": "Cookie: ...", "old_name": "https://a.b/c"}


async def test_levels_and_kinds(site):
    for level in ("debug", "info", "warning", "error"):
        site.bus.emit(f"of_{level}", level, level=level, guild_id=GUILD)
    assert await site.messages() == ["error", "warning", "info"]
    assert await site.messages(level="debug") == ["error", "warning", "info", "debug"]
    assert await site.messages(level="error") == ["error"]
    assert await site.messages(kind="of_info") == ["info"]
    assert await site.messages(kind=["of_error", "of_info", "of_debug"]) == ["error", "info"]
    assert await site.messages(kind="") == ["error", "warning", "info"]


async def test_other_guild_is_not_shown(site):
    for name, guild_id in (("ev", GUILD), ("diğer", OTHER), ("yok", None), ("bot", BOT)):
        site.bus.emit("odd", name, guild_id=guild_id)
    assert await site.messages() == ["bot", "yok", "ev"]
    assert await site.messages(guild=OTHER) == ["bot", "yok", "diğer"]
    assert await site.messages(guild=0) == ["bot", "yok"]
    assert (await site.get("events", guild=9))[0] == 404


async def test_paging_of_events(site):
    await site.insert(*(an_event(str(number)) for number in range(250)))
    pages, before = [], {}
    for _ in range(3):
        page = await site.log(**before)
        pages.append(len(page))
        before = {"before": page[-1]["id"]}
        for event in page:
            assert event["message"] == str(249 - sum(pages[:-1]) - page.index(event))
    assert pages == [100, 100, 50]
    assert await site.log(**before) == []
    assert len(await site.log(limit=200)) == 200 and len(await site.log(limit=1)) == 1


async def test_query_is_plain_text(site):
    await site.insert(
        *map(an_event, ("ŞARKI eklendi", "yüzde 100% oldu", "yüzde 100 oldu", "a_b", "acb"))
    )
    assert await site.messages(q="sarki") == ["ŞARKI eklendi"]
    assert await site.messages(q="100%") == ["yüzde 100% oldu"]
    assert await site.messages(q="A_B") == ["a_b"]
    assert await site.messages(q=" oldu ") == ["yüzde 100 oldu", "yüzde 100% oldu"]
    assert await site.messages(q="' OR 1 --") == []
    assert len(await site.messages(q=" ")) == 5


@pytest.mark.parametrize(
    "params",
    [
        {"level": "loud"},
        {"limit": "0"},
        {"limit": "201"},
        {"limit": "-1"},
        {"limit": "x"},
        {"limit": "1.5"},
        {"before": "x"},
        {"before": "-1"},
        {"before": "٣"},
        {"before": "9" * 19},
        {"before": "9" * 5000},
    ],
)
async def test_bad_question_is_refused(site, params):
    status, answer = await site.get("events", **params)
    assert status == 400 and answer["error"].startswith("❌")


async def test_broken_characters_in_the_question(site):
    for name in ("q", "op", "kind"):
        address = URL(f"/api/guilds/{GUILD}/events?{name}=%ED%A0%80%00", encoded=True)
        async with site.client.get(address) as answer:
            assert (answer.status, await answer.json()) == (200, {"events": []})


# --- The cookies ---


NEW = LINE.format("GIZLI123")
EMAIL = {"Cf-Access-Authenticated-User-Email": "ali@example.com"}


async def test_cookies_are_uploaded(site):
    status, answer = await site.upload(NEW.encode(), **EMAIL)
    assert (status, answer) == (200, {"text": "🍪 Yeni çerez dosyası çalışıyor."})
    assert site.cookies.read_text("utf-8") == NEW and site.youtube.calls == ["renew", "check"]
    (command,) = await site.log(kind="command")
    assert command["message"] == "🎮 Komut: Çerez yükle (ali)"
    assert command["data"]["action"] == "cookies" and "error" not in command["data"]


async def test_file_of_an_editor_is_accepted(site):
    body = b"\xef\xbb\xbf# Netscape HTTP Cookie File\r\n" + NEW.replace("\n", "\r\n").encode()
    assert (await site.upload(body, **{"Content-Type": "text/plain; charset=nonsense"}))[0] == 200


async def test_refused_cookies_are_told_and_recorded(site):
    site.cookies.write_text(LINE.format("old"), "utf-8")
    await site.health.load()
    site.youtube.answer = "cookies"
    status, answer = await site.upload(NEW.encode(), **EMAIL)
    assert status == 400 and list(answer) == ["error"]
    assert "eskisini kullanmaya devam" in answer["error"]
    assert site.cookies.read_text("utf-8") == LINE.format("old")
    (command,) = await site.log(kind="command")
    assert command["message"] == f"🎮 Komut: Çerez yükle (ali): {answer['error']}"


async def test_cookies_that_could_not_be_tried_are_accepted(site):
    site.youtube.answer = OFFLINE
    status, answer = await site.upload(NEW.encode())
    assert status == 200 and "deneyemedim" in answer["text"]


ID = "0123456789abcdef" * 2


async def test_upload_is_known_by_its_id(site):
    """So a panel that lost the answer knows that the file arrived, and how it ended."""
    site.youtube.hold = asyncio.get_running_loop().create_future()
    waiting = asyncio.create_task(site.upload(NEW.encode(), **{"X-Upload-Id": ID}))
    await until(lambda: site.of_kind("cookies_received"))
    assert site.of_kind("command") == []
    site.youtube.hold.set_result(None)
    assert (await waiting)[0] == 200
    kinds = [("kind", "command"), ("kind", "cookies_received"), ("level", "debug")]
    async with site.client.get(f"/api/guilds/{GUILD}/events", params=kinds) as answer:
        events = (await answer.json())["events"]
    assert [(event["kind"], event["data"]["upload"]) for event in events] == [
        ("command", ID),
        ("cookies_received", ID),
    ]


async def test_refusal_has_the_id_too(site):
    assert (await site.upload(b"x", **{"X-Upload-Id": ID}))[0] == 400
    assert (await site.upload(b"x" * 1024 * 1025, **{"X-Upload-Id": ID}))[0] == 413
    assert [event.data["upload"] for event in site.of_kind("command")] == [ID, ID]
    assert len(site.of_kind("cookies_received")) == 1  # the other one never came in whole


@pytest.mark.parametrize("bad", ["", "x", ID[1:], ID + "0", ID.upper(), "g" * 32, "../" + ID])
async def test_bad_id_is_ignored(site, bad):
    assert (await site.upload(NEW.encode(), **{"X-Upload-Id": bad}))[0] == 200
    assert (await site.upload(NEW.encode()))[0] == 200
    for event in site.of_kind("command") + site.of_kind("cookies_received"):
        assert "upload" not in event.data


async def test_too_large(site):
    limit = (await (await site.client.get("/api/bootstrap")).json())["max_upload"]
    comment = b"#" * (limit - len(NEW) - 1) + b"\n"
    assert (await site.upload(comment + NEW.encode() + b"\n"))[0] == 413
    assert not site.cookies.exists() and site.youtube.calls == []
    (command,) = await site.log(kind="command")
    assert "çok büyük" in command["message"]
    assert (await site.upload(comment + NEW.encode()))[0] == 200


async def test_uploads_come_from_the_panel_only(site):
    for origin in ("https://evil.example", ""):
        assert (await site.upload(NEW.encode(), Origin=origin))[0] == 403
    assert not site.cookies.exists()


HEAD = b"POST /api/cookies HTTP/1.1\r\nHost: x\r\nOrigin: http://x\r\n"
CHUNKED = HEAD + b"Transfer-Encoding: chunked\r\n\r\n"


async def send_raw(port, *parts):
    """The answer, or nothing if there is none within a moment."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    for part in parts:
        writer.write(part)
        await asyncio.sleep(0.03)
    try:
        return await asyncio.wait_for(reader.read(), 0.3)
    except TimeoutError:
        return b""
    finally:
        writer.close()


@pytest.mark.parametrize("path", [b"/api/cookies", b"/health"])
async def test_what_is_no_http_is_not_quoted(site, caplog, path):
    """Neither these errors nor their answers come from the guard."""
    caplog.set_level(logging.DEBUG)
    hide_requests()
    runner = await serve(site.parts, 0, "127.0.0.1")
    port, new = runner.addresses[0][1], NEW.encode()
    broken = {
        "not chunked": [CHUNKED + new],
        "one chunk": [CHUNKED + b"5\r\n12345\r\n" + new],
        "too short": [HEAD + b"Content-Length: 5\r\n\r\n" + new],
        "a header": [HEAD + new + b"\r\n\r\n"],
        "nothing else": [new + b"\r\n\r\n"],
    }
    for name, parts in broken.items():
        answer = await send_raw(port, *(part.replace(b"/api/cookies", path) for part in parts))
        head, _, body = answer.rpartition(b"\r\n\r\n")
        assert b" 400 " in head.splitlines()[0], name
        assert json.loads(body) == {"error": "❌ Geçersiz istek!"}, name
    await runner.cleanup()
    assert "BadHttpM" in caplog.text
    assert "GIZLI123" not in caplog.text + str(site.rig.events) and "Traceback" not in caplog.text
    assert not site.cookies.exists()


@pytest.mark.parametrize("head", [CHUNKED, HEAD + b"Content-Length: 5000\r\n\r\n"])
async def test_upload_that_is_cut_off(site, caplog, head):
    """Not with the server of aiohttp's tests, which ends requests in another way."""
    caplog.set_level(logging.DEBUG)
    hide_requests()
    runner = await serve(site.parts, 0, "127.0.0.1")
    await send_raw(runner.addresses[0][1], head, NEW.encode())
    await until(lambda: "/api/cookies was not received: Connection" in caplog.text)
    await runner.cleanup()
    assert "GIZLI123" not in caplog.text and "Traceback" not in caplog.text
    assert not site.cookies.exists() and site.youtube.calls == []


async def test_cookie_text_never_leaves(site, caplog, tmp_path):
    caplog.set_level(logging.DEBUG)
    hide_requests()
    broken = NEW.replace(".youtube.com\tTRUE", ".youtube.com\tFALSE")
    attempts = [
        (NEW, {}),
        (NEW, {"Origin": "https://evil.example"}),
        (NEW * 20_000, {}),
        (NEW.replace("LOGIN_INFO", "PREF"), {}),
        (broken, {}),
        ("Cookie: SID=GIZLI123", {}),
        (json.dumps({"cookies": NEW}), {"Content-Type": "application/json"}),
    ]
    told = []
    for answer in (None, "cookies", "blocked", OFFLINE, RuntimeError("boom")):
        site.youtube.answer = answer
        told += [await site.upload(body.encode(), **headers) for body, headers in attempts]
    assert {status for status, _ in told} == {200, 400, 403, 413}
    await until(lambda: len(site.of_kind("command")) >= 5 * 6)
    told.append(await site.log())
    told.append(await site.upload(NEW.encode(), **{"Content-Encoding": "gzip"}))  # which it is not
    assert told[-1] == (400, {"error": "❌ Geçersiz istek!"})
    seen = json.dumps(told) + caplog.text + str(site.rig.events)
    assert "GIZLI123" not in seen
    stored = b"".join(file.read_bytes() for file in tmp_path.glob("bot.db*"))
    assert b"cookies_changed" in stored and b"GIZLI123" not in stored
    assert [file.name for file in tmp_path.glob("cookies*")] == ["cookies.txt"]
