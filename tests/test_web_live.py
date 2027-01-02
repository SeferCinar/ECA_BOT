import asyncio
import json
import time

import aiohttp
import pytest
from fakes import FakeLibrary, FakeOutput, MemoryStore, Rig, settle, song
from test_commands import FakeYouTube
from test_web_server import FakeDiscord, healthy

from eca_bot.core.commands import Commands
from eca_bot.core.settings import BOT, Settings
from eca_bot.model import Actor, Job, QueueItem, Requester, Track
from eca_bot.player.player import Player
from eca_bot.web import live as live_module
from eca_bot.web.catalog import Catalog
from eca_bot.web.interfaces import Guild, Parts, VoiceChannel
from eca_bot.web.live import LIVE
from eca_bot.web.server import serve
from eca_bot.web.views import player_view, track_view

GUILD, OTHER = 5, 6
BIG = 2**60 + 1  # JavaScript would round it
ALI = Actor(Requester(BIG, "Ali"), "discord")
SIGNED = "https://x.example/a.mp3?sig=geheim"
STATE = ["player", "queue", "jobs", "health", "voice"]
PAUSE = 0.02  # in which changes are collected


async def until(condition, seconds=5):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.005)


class Watcher:
    """An open panel. `got` has all messages that arrived."""

    def __init__(self, socket):
        self.socket = socket
        self.got = []
        self._reading = asyncio.create_task(self._read())

    async def _read(self):
        async for message in self.socket:
            self.got.append(message.json())

    async def close(self):
        await self.socket.close()
        await self._reading

    @property
    def types(self):
        return [message["type"] for message in self.got]

    def of(self, kind):
        return [message for message in self.got if message["type"] == kind]

    async def next(self, kind):
        """The next message of this type, whether it is here already or not."""
        await until(lambda: self.of(kind))
        message = self.of(kind)[0]
        self.got.remove(message)
        return message

    async def rest(self, *expected):
        """The types of all that came until nothing more is on its way. Waits for one message of
        each of the `expected` types first."""
        await until(lambda: set(expected) <= set(self.types))
        await asyncio.sleep(5 * PAUSE)
        types = self.types
        self.got.clear()
        return types


class Site:
    """The real server over two guilds. That of `rig` is the one that is mostly watched."""

    def __init__(self):
        self.rig = Rig()
        self.bus = self.rig.bus
        self.youtube = self.rig.player._loads._resolver = FakeYouTube()
        self.library = FakeLibrary()
        self.players = {
            GUILD: self.rig.player,
            OTHER: Player(OTHER, self.youtube, self.bus, make_deck=self.rig.make_deck),
        }
        settings = Settings(MemoryStore(), self.bus)
        self.commands = Commands(
            self.youtube, self.bus, self.players.__getitem__, settings, self.library, None
        )
        discord = FakeDiscord(Guild(GUILD, "Ev", ""), Guild(OTHER, "Diğer", ""))
        self.health = healthy()
        self.catalog = Catalog(history=None, library=None)
        self.parts = Parts(
            self.commands,
            settings,
            discord,
            self.catalog,
            self.youtube,
            self.health,
            events=None,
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
        self.watchers = []

    async def start(self, folder):
        self.runner = await serve(self.parts, 0, "127.0.0.1", static=folder)
        self.live = self.runner.app[LIVE]
        self.port = self.runner.addresses[0][1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.session = aiohttp.ClientSession()

    async def connect(self, guild=GUILD):
        address = f"{self.url}/api/live?guild={guild}"
        return await self.session.ws_connect(address, origin=self.url)

    async def watch(self, guild=GUILD, *, fresh=False):
        """With `fresh` what comes first stays in `got`."""
        self.watchers.append(Watcher(await self.connect(guild)))
        if not fresh:
            await self.watchers[-1].rest("voice")  # comes last
        return self.watchers[-1]

    async def end(self):
        for watcher in self.watchers:
            await watcher.close()
        await self.session.close()
        await self.runner.cleanup()
        await self.commands.close()
        for player in self.players.values():
            await player.detach()


@pytest.fixture
async def site(tmp_path, monkeypatch):
    monkeypatch.setattr(live_module, "COLLECT_SECONDS", PAUSE)
    site = Site()
    await site.start(tmp_path)
    yield site
    await site.end()


# --- State ---


async def test_first_messages(site):
    await site.rig.play(song("A"), song("B"))
    began = time.time()
    watcher = await site.watch(fresh=True)
    await until(lambda: len(watcher.got) == 6)
    hello, player, queue, jobs, health, voice = watcher.got
    assert began <= hello.pop("now") <= time.time()  # the clock of the panel can be wrong
    assert hello == {"type": "hello", "build": ""}
    assert player == {"type": "player", **player_view(site.rig.player)}
    assert [item["track"]["title"] for item in queue.pop("items")] == ["B"]
    assert queue == {"type": "queue"}
    assert jobs == {"type": "jobs", "running": [], "saving": [], "last_error": None}
    assert health == {
        "type": "health",
        "problem": None,
        "since": None,
        "text": None,
        "cookies": {"present": True, "changed_at": 1000.0, "state": "usable"},
    }
    assert voice == {"type": "voice", "connected": True, "channel": None, "channels": []}
    watcher.got.clear()
    assert await watcher.rest() == []


async def test_queue_is_sent_only_when_it_changed(site):
    await site.rig.play(song("A"), song("B"))
    watcher = await site.watch()
    site.rig.player.set_volume(10)
    assert (await watcher.next("player"))["volume"] == 10
    assert await watcher.rest() == []

    site.rig.player.add([song("C")])
    types = await watcher.rest("event", "player", "queue")
    assert sorted(types) == ["event", "player", "queue"]

    b = site.rig.player.queue.items[0]
    b.track = Track(b.track.key, "Asıl adı")  # as when a link was looked up
    site.rig.player.set_volume(20)
    told = await watcher.next("queue")
    assert [item["track"]["title"] for item in told["items"]] == ["Asıl adı", "C"]


async def test_burst_is_one_message(site):
    watcher = await site.watch()
    for volume in range(50):
        site.rig.player.set_volume(volume)
    await until(lambda: watcher.of("player") and watcher.of("player")[-1]["volume"] == 49)
    assert (await watcher.rest()).count("player") <= 2


async def test_position_is_told_again_while_a_song_plays(site, monkeypatch):
    monkeypatch.setattr(live_module, "REPEAT_SECONDS", 0.05)
    watcher = await site.watch()
    assert await watcher.rest() == []
    await site.rig.play(song("A"))
    await watcher.rest("player")
    site.rig.deck.play(60)
    # One from before that can still be on its way.
    await until(lambda: any(told["position"] == 60 for told in watcher.of("player")))
    watcher.got.clear()
    assert (await watcher.next("player"))["position"] == 60  # also if it stands still
    site.rig.player.pause()
    await until(lambda: watcher.of("player")[-1:] and watcher.got[-1]["state"] == "paused")
    await watcher.rest()
    assert await watcher.rest() == []


async def test_songs_that_were_sent_can_be_queued(site):
    signed = Track(f"url:{SIGNED}", "İmzalı", url=SIGNED)
    await site.rig.play(QueueItem(signed, Requester(1, "Ali")), song("B"))
    watcher = await site.watch(fresh=True)
    current = (await watcher.next("player"))["current"]["track"]
    ((waiting),) = (await watcher.next("queue"))["items"]
    assert "geheim" not in json.dumps(current)
    assert site.catalog._shown[current["key"]] is signed
    assert waiting["track"]["key"] in site.catalog._shown


async def test_jobs(site):
    a, b = song("A"), song("B")
    await site.rig.play(a, b)
    watcher = await site.watch()
    site.youtube.jobs = [Job("resolve", time.time() - 3, b.id), Job("search", time.time(), None)]
    site.bus.emit("youtube_job_started", "x", name="resolve")
    resolve, search = (await watcher.next("jobs"))["running"]
    assert (resolve["name"], resolve["title"]) == ("resolve", "B")
    assert 3 <= resolve["seconds"] < 6
    assert (search["name"], search["title"]) == ("search", None)

    site.youtube.jobs = []
    site.library.saving = asyncio.get_running_loop().create_future()
    for item in (a, b):
        await site.commands.save_track(GUILD, item.id, ALI)
    assert site.commands.saving == [a, b]
    told = await watcher.next("jobs")
    assert (told["running"], told["saving"]) == ([], ["A", "B"])
    site.library.saving.set_result(None)
    await until(lambda: watcher.of("jobs") and watcher.of("jobs")[-1]["saving"] == [])
    assert watcher.of("jobs")[-1]["last_error"] is None


async def test_last_error(site):
    site.bus.emit("track_failed", "🚫 Açılamadı https://x/a?sig=geheim", guild_id=GUILD)
    failed = site.rig.of_kind("track_failed")[0]
    site.bus.emit("track_failed", "başka sunucuda", guild_id=OTHER)
    site.bus.emit("track_added", "sorun değil", guild_id=GUILD)
    watcher = await site.watch(fresh=True)
    told = (await watcher.next("jobs"))["last_error"]
    assert told == {"ts": failed.ts, "message": "🚫 Açılamadı https://x/a"}
    site.bus.emit("youtube_job_failed", "resolve: olmadı", level="warning")
    assert (await watcher.next("jobs"))["last_error"]["message"] == "resolve: olmadı"


async def test_health_is_sent_after_an_upload(site):
    """One that was taken back is no news about YouTube."""
    watcher = await site.watch()
    site.health.cookies_changed_at = 2000.0
    with site.commands.recorded("cookies", BOT, ALI):
        pass
    assert (await watcher.next("health"))["cookies"]["changed_at"] == 2000.0


async def test_health_is_sent_when_it_changed(site, monkeypatch):
    monkeypatch.setattr(live_module, "REPEAT_SECONDS", 0.05)
    watcher = await site.watch()
    site.health.problem, site.health.since, site.health.text = "cookies", 5.0, "🍪 Geçersiz"
    site.health.cookies_changed_at, site.health.cookies_state = None, "missing"
    told = await watcher.next("health")  # without an event: a check may find it silently
    assert (told["problem"], told["since"], told["text"]) == ("cookies", 5.0, "🍪 Geçersiz")
    assert told["cookies"] == {"present": False, "changed_at": None, "state": "missing"}
    assert await watcher.rest() == []


async def test_jobs_that_ended_silently_are_taken_away(site, monkeypatch):
    """As when the worker is replaced while it works."""
    site.youtube.jobs = [Job("search", time.time(), None)]
    watcher = await site.watch(fresh=True)
    assert len((await watcher.next("jobs"))["running"]) == 1
    monkeypatch.setattr(live_module, "REPEAT_SECONDS", 0.05)
    site.live._rest()  # so that the next one comes that soon
    site.live._repeat()
    site.youtube.jobs = []
    await until(lambda: watcher.of("jobs") and watcher.of("jobs")[-1]["running"] == [])
    await watcher.rest()
    assert await watcher.rest() == []


async def test_connection_is_sent_when_it_changed(site):
    here, there = await site.watch(), await site.watch(OTHER)
    site.live.refresh(GUILD, "voice")
    assert await here.rest() == []
    site.parts.discord.connected = False
    site.live.refresh(0, "voice")
    assert (await here.next("voice"))["connected"] is False
    assert (await there.next("voice"))["connected"] is False


async def test_guilds_are_told_when_they_changed(site):
    here, nowhere = await site.watch(), await site.watch(0)
    site.live.refresh(0, "guilds")
    assert await here.rest() == await nowhere.rest() == []
    for change in (lambda guilds: guilds.append(Guild(7, "Yeni", "")), lambda guilds: guilds.pop()):
        change(site.parts.discord._guilds)
        site.live.refresh(0, "guilds")
        for watcher in (here, nowhere):
            assert await watcher.next("changed") == {"type": "changed", "what": "guilds"}
            assert await watcher.rest() == []


# --- Events ---


async def test_events_carry_no_secrets(site):
    track = Track(f"url:{SIGNED}", SIGNED, url=SIGNED, thumbnail=SIGNED)
    watcher = await site.watch()
    site.bus.emit(
        "track_saved",
        f"💾 {SIGNED}",
        guild_id=GUILD,
        op="abc",
        track=track,
        cookies="geheim",
        stream={"url": SIGNED, "headers": {"Cookie": "geheim"}},
        user_id=BIG,
        value=BIG,  # a channel, of setting_changed
        by_id=None,
        count=3,
        on=True,
    )
    (event,) = site.rig.of_kind("track_saved")
    told = await watcher.next("event")
    assert "geheim" not in json.dumps(told)
    data = told.pop("data")
    assert told == {
        "type": "event",
        "ts": event.ts,
        "level": "info",
        "kind": "track_saved",
        "op": "abc",
        "message": "💾 https://x.example/a.mp3",
    }
    assert data["track"] == track_view(track)
    assert (data["user_id"], data["value"], data["by_id"]) == (str(BIG), str(BIG), None)
    assert (data["count"], data["on"], data["cookies"]) == (3, True, "...")


async def test_what_changed_is_named(site):
    here, there = await site.watch(), await site.watch(OTHER)
    for _ in range(3):
        site.bus.emit("setting_changed", "x", guild_id=GUILD)
    site.bus.emit("playlist_changed", "x", guild_id=GUILD)
    site.bus.emit("track_saved", "x", guild_id=GUILD)
    for watcher in (here, there):
        await until(lambda watcher=watcher: "library" in [m["what"] for m in watcher.of("changed")])
    assert [told["what"] for told in here.of("changed")] == ["settings", "playlists", "library"]
    assert [told["what"] for told in there.of("changed")] == ["library"]  # all share the folder


async def test_favorites_and_blocks_tell_what_changed(site):
    here, there = await site.watch(), await site.watch(OTHER)
    site.bus.emit("favorites_changed", "x", guild_id=GUILD, track=song("A").track, on=True)
    site.bus.emit("blocks_changed", "x", guild_id=GUILD, track=song("A").track, on=False)
    await until(lambda: len(here.of("changed")) == 2)
    assert [told["what"] for told in here.of("changed")] == ["favorites", "blocks"]
    assert await there.rest() == []


async def test_other_guild_is_not_shown(site):
    here = await site.watch()
    nowhere = await site.watch(0, fresh=True)
    assert await nowhere.rest("voice") == ["hello", "jobs", "health", "voice"]

    await site.players[OTHER].attach(FakeOutput())
    site.players[OTHER].add([song("X")])
    await settle()
    assert await here.rest() == await nowhere.rest() == []
    await site.rig.play(song("A"))
    assert "event" in await here.rest("event")
    assert await nowhere.rest() == []

    site.bus.emit("worker_restarted", "x")
    site.bus.emit("setting_changed", "x", guild_id=0)
    for watcher in (here, nowhere):
        await until(lambda watcher=watcher: len(watcher.of("event")) >= 2)
        assert [e["kind"] for e in watcher.of("event")] == ["worker_restarted", "setting_changed"]


async def test_panel_without_a_guild_hears_of_discord(site):
    """The bot can be in no guild, so nothing else tells such a panel that Discord is reached."""
    discord = site.parts.discord
    discord._guilds.clear()
    discord.channels = [VoiceChannel(BIG, "Genel", 2, False)]  # of some guild
    discord.connected = False
    nowhere = await site.watch(0, fresh=True)
    nothing = {"type": "voice", "channel": None, "channels": []}
    assert await nowhere.next("voice") == nothing | {"connected": False}
    await nowhere.rest("health")
    for connected in (True, False):
        discord.connected = connected
        site.live.refresh(0, "voice")
        assert await nowhere.next("voice") == nothing | {"connected": connected}
        assert await nowhere.rest() == []

    site.live.refresh(GUILD, "voice")
    assert await nowhere.rest() == []


# --- Clients ---


async def test_nothing_is_built_without_clients(site, monkeypatch):
    built = []
    view = live_module.player_view
    monkeypatch.setattr(live_module, "player_view", lambda p: built.append(1) or view(p))
    monkeypatch.setattr(live_module, "event_view", lambda event: built.append(1) or {})
    await site.rig.play(song("A"))
    site.live.refresh(GUILD, "voice")
    await asyncio.sleep(3 * PAUSE)
    assert built == [] and site.live._timers == {}

    watcher = await site.watch()
    assert built and site.live._timers
    site.rig.player.set_volume(3)
    await watcher.close()
    await until(lambda: not site.live._clients)
    built.clear()
    assert site.live._timers == {}
    site.rig.player.set_volume(4)
    await asyncio.sleep(3 * PAUSE)
    assert built == [] and site.live._timers == {}


async def test_unknown_guild_is_refused(site):
    for guild in ("7", "", "x"):
        with pytest.raises(aiohttp.WSServerHandshakeError) as caught:
            await site.connect(guild)
        assert caught.value.status == 404
    async with site.session.get(f"{site.url}/api/live?guild=5") as answer:
        assert answer.status == 400 and list(await answer.json()) == ["error"]
    assert not site.live._clients


async def connect_without_reading(site):
    """A panel that never takes anything, for example on a phone that lost its connection."""
    reader, writer = await asyncio.open_connection("127.0.0.1", site.port, limit=1024)
    writer.write(
        f"GET /api/live?guild={GUILD} HTTP/1.1\r\nHost: a\r\nOrigin: http://a\r\n"
        "Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"
        "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n".encode()
    )
    await until(lambda: site.live._clients)
    return reader, writer


def waiting(client):
    return len(client._parts) + len(client._changed) + len(client._events)


async def flood(site):
    """5000 events, and how much waited for a client at most."""
    most = 0
    for number in range(5000):
        site.bus.emit("test", "x" * 2000, guild_id=GUILD, number=number)
        site.rig.player.set_volume(number % 100)
        most = max([most, *map(waiting, site.live._clients)])
        if number % 50 == 0:
            await asyncio.sleep(0.001)
    return most


async def test_slow_client_does_not_hold_the_others(site):
    _, writer = await connect_without_reading(site)
    (slow,) = site.live._clients
    watcher = await site.watch()
    assert await flood(site) <= 210
    assert "events" in slow._changed  # so its panel reads the log again when it is back
    site.rig.player.set_volume(77)
    site.bus.emit("last", "x", guild_id=GUILD)
    async with asyncio.timeout(1):
        while watcher.of("player")[-1]["volume"] != 77:
            await asyncio.sleep(0.01)
        while watcher.of("event")[-1]["kind"] != "last":
            await asyncio.sleep(0.01)
    writer.close()


async def test_client_that_is_gone_is_dropped(site, monkeypatch):
    """It neither answers a ping nor takes what waits for it."""
    monkeypatch.setattr(live_module, "HEARTBEAT", 0.5)
    _, writer = await connect_without_reading(site)
    (client,) = site.live._clients
    await flood(site)
    await until(lambda: not site.live._clients)
    await until(lambda: client._transport.get_write_buffer_size() == 0)
    writer.close()


async def test_client_that_closes_without_reading_is_dropped(site):
    _, writer = await connect_without_reading(site)
    (client,) = site.live._clients
    await flood(site)
    assert client._transport.get_write_buffer_size() > 0
    writer.write(b"\x88\x82" + bytes(4) + (1000).to_bytes(2))  # Close, masked with zeros
    await until(lambda: not site.live._clients)
    await until(lambda: client._transport.get_write_buffer_size() == 0)
    writer.close()


async def test_compressed_messages(site):
    """As browsers ask for. Large ones are compressed in a thread."""
    songs = [song(f"{number} {'ş' * 200}") for number in range(2000)]
    await site.rig.play(*songs)
    address = f"{site.url}/api/live?guild={GUILD}"
    socket = await site.session.ws_connect(address, origin=site.url, compress=15, max_msg_size=0)
    assert socket.compress == 15
    site.watchers.append(watcher := Watcher(socket))
    assert len((await watcher.next("queue"))["items"]) == 1999
    await watcher.next("voice")
    for volume in range(20):  # while the next queue is on its way
        site.rig.player.set_volume(volume)
        site.rig.player.remove(songs[-1 - volume].id)
        await asyncio.sleep(PAUSE / 2)
    await until(lambda: watcher.of("queue") and len(watcher.of("queue")[-1]["items"]) == 1979)
    await until(lambda: watcher.of("player")[-1]["volume"] == 19)
    assert not socket.closed


async def test_client_that_missed_events_is_told(site):
    watcher = await site.watch()
    for number in range(201):
        site.bus.emit("test", "x", guild_id=GUILD, number=number)
    site.bus.emit("after", "x", guild_id=GUILD)
    assert await watcher.rest("changed") == ["changed"]
    site.bus.emit("later", "x", guild_id=GUILD)
    assert await watcher.rest("event") == ["event"]


async def test_messages_of_a_client_are_ignored(site):
    watcher = await site.watch()
    for text in ("{", '{"type": "stop"}', "x" * 1000):
        await watcher.socket.send_str(text)
    await watcher.socket.send_bytes(b"\xff")
    site.rig.player.set_volume(3)
    assert (await watcher.next("player"))["volume"] == 3


async def test_failure_after_the_start_closes_the_socket(site, monkeypatch, caplog):
    def fail(player):
        raise RuntimeError("boom")

    monkeypatch.setattr(live_module, "player_view", fail)
    watcher = await site.watch(fresh=True)
    await until(lambda: watcher.socket.closed)
    assert watcher.socket.close_code == 1011
    assert "boom" in caplog.text and not site.live._clients


async def test_part_that_fails_does_not_hold_the_others(site, monkeypatch, caplog):
    watcher = await site.watch()

    def fail(player):
        raise RuntimeError("boom")

    monkeypatch.setattr(live_module, "player_view", fail)
    site.rig.player.add([song("A")])
    assert sorted(await watcher.rest("event", "queue")) == ["event", "queue"]
    assert "boom" in caplog.text


@pytest.mark.parametrize("slow", [False, True])
async def test_shutdown_closes_clients(site, slow):
    first, second = await site.watch(), await site.watch(0)
    if slow:
        _, writer = await connect_without_reading(site)
        await flood(site)
    began = time.monotonic()
    await site.runner.cleanup()
    assert time.monotonic() - began < 0.4
    for watcher in (first, second):
        await until(lambda watcher=watcher: watcher.socket.closed)
        assert watcher.socket.close_code == 1001
    assert not site.live._clients and site.live._timers == {}
    if slow:
        writer.close()
