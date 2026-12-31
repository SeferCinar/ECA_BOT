import asyncio
import json
import logging
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import disnake
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from discord_fakes import FakeGuild, FakeMember, FakeVoiceChannel
from disnake.ext import commands as ext
from fakes import FakeOutput, Rig, settle, song
from test_web_server import get
from test_youtube_client import FAKE, is_gone
from test_youtube_health import LINE

from eca_bot import main as main_module
from eca_bot.config import Config
from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.settings import BOT
from eca_bot.discord_ui import bot as bot_module
from eca_bot.discord_ui import presence
from eca_bot.discord_ui.bot import Bot
from eca_bot.logs import LineFormatter, log_events
from eca_bot.main import App, stop_on_signals
from eca_bot.model import Actor, Requester
from eca_bot.player import ticker as ticker_module
from eca_bot.player.ticker import Ticker
from eca_bot.storage.db import BrokenDatabase, Database
from eca_bot.storage.files import DATABASE, require_writable, set_aside
from eca_bot.storage.queues import QueueStore
from eca_bot.storage.schema import MIGRATIONS
from eca_bot.storage.settings import SettingsStore
from eca_bot.youtube import client, health

TOKEN = "s3cret-token"
GUILD = 5


async def until(condition, seconds=5):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.005)


# --- Logs ---


def line(message, *args, secrets=(), exc_info=None, level=logging.INFO):
    record = logging.LogRecord("a.b", level, "", 0, message, args, exc_info)
    return LineFormatter(*secrets).format(record)


def test_log_is_one_line_without_secrets():
    text = line("a\nb %s https://x/a?sig=SECRET", TOKEN, secrets=(TOKEN, ""))
    assert text.endswith(" INFO a.b: a b ... https://x/a")
    assert len(text.splitlines()) == 1


def test_traceback_is_redacted_too():
    try:
        raise ValueError(f"{TOKEN} https://x/a?sig=SECRET")
    except ValueError:
        text = line("broken", secrets=(TOKEN,), exc_info=sys.exc_info(), level=logging.ERROR)
    assert "Traceback" in text and "ValueError" in text
    assert TOKEN not in text and "SECRET" not in text


def test_events_are_logged_at_their_level(caplog):
    bus = EventBus()
    log_events(bus)
    caplog.set_level(logging.DEBUG)
    bus.emit("player_changed", "x", level="debug")
    bus.emit("track_failed", "olmadı", level="warning", error="HTTP Error 403")
    bus.emit("command", "🎮 Komut: skip: olmaz", error="olmaz")
    bus.emit("other", "y", level="debug")
    assert [(r.levelname, r.message) for r in caplog.records] == [
        ("WARNING", "track_failed: olmadı (HTTP Error 403)"),
        ("INFO", "command: 🎮 Komut: skip: olmaz"),
        ("DEBUG", "other: y"),
    ]


# --- Tick ---


@pytest.fixture
async def ticking(monkeypatch):
    """A player and the ticker; `rig.ticks` counts the calls."""
    monkeypatch.setattr(ticker_module, "INTERVAL", 0.01)
    rig = Rig()
    rig.ticks = 0
    rig.looks = 0
    tick = rig.player.tick

    def counted():
        rig.ticks += 1
        tick()

    def players():
        rig.looks += 1
        return [rig.player]

    rig.player.tick = counted
    task = asyncio.create_task(Ticker(players, rig.bus).run())
    yield rig
    assert not task.done()
    task.cancel()
    await rig.player.detach()


async def test_ticks_only_while_not_idle(ticking):
    rig = ticking
    await asyncio.sleep(0.05)
    assert (rig.ticks, rig.looks) == (0, 1)  # not even awake

    await rig.play(song("A"))
    await until(lambda: rig.ticks > 3)
    rig.player.stop()
    await asyncio.sleep(0.03)
    ticks, looks = rig.ticks, rig.looks
    await asyncio.sleep(0.05)
    assert (rig.ticks, rig.looks) == (ticks, looks)

    rig.player.add([song("B")])
    await until(lambda: rig.ticks > ticks + 3)


async def test_failing_tick_is_logged_once_and_goes_on(ticking, caplog):
    rig, calls = ticking, []

    def broken():
        calls.append(1)
        raise RuntimeError(f"boom {len(calls)}")

    rig.player.tick = broken
    await rig.play(song("A"))
    await until(lambda: len(calls) > 5)
    assert caplog.text.count("Traceback") == 1 and "boom 1" in caplog.text


# --- Data folder ---


def test_folder_is_created_and_left_clean(tmp_path):
    folder = tmp_path / "a" / "b"
    require_writable(folder)
    assert folder.is_dir() and not list(folder.iterdir())


def test_folder_that_cannot_be_written(tmp_path):
    file = tmp_path / "file"
    file.touch()
    with pytest.raises(UserError, match="Veri klasörüne yazılamıyor") as caught:
        require_writable(file / "data")
    assert str(file / "data") in str(caught.value)
    if hasattr(os, "getuid"):
        assert str(os.getuid()) in str(caught.value)


@pytest.mark.parametrize("damage", ["header", "inside"])
async def test_damaged_database_is_recognised(tmp_path, damage):
    path = tmp_path / DATABASE
    database = await Database.open(path)
    rows = [(1.0, "info", "x", "m" * 200, "{}")] * 500
    insert = "INSERT INTO events (ts, level, kind, message, data) VALUES (?, ?, ?, ?, ?)"
    await database.run(lambda con: con.executemany(insert, rows))
    await database.close()
    content = bytearray(path.read_bytes())
    where = 0 if damage == "header" else len(content) // 2
    content[where : where + 4096] = b"\xff" * 4096
    path.write_bytes(content)
    with pytest.raises(BrokenDatabase):
        await Database.open(path)

    moved = set_aside(path)  # the failed attempt does not hold the file any more
    assert moved.read_bytes()[where : where + 4096] == b"\xff" * 4096 and not path.exists()


def test_set_aside_moves_the_log_too(tmp_path):
    path = tmp_path / DATABASE
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").write_text(suffix, "utf-8")
    moved = set_aside(path)
    assert moved.name.startswith(f"{DATABASE}.broken-20")
    assert sorted(file.name for file in tmp_path.iterdir()) == [
        moved.name,
        f"{moved.name}-shm",
        f"{moved.name}-wal",
    ]


def test_errors_of_the_web_server_do_not_quote_requests():
    code = """
import logging
from aiohttp import web
from aiohttp.http_exceptions import BadStatusLine
from eca_bot.logs import set_up_logging

set_up_logging()
log = logging.getLogger("aiohttp.server")
for error in (BadStatusLine("GIZLI"), RuntimeError("bug")):
    try:
        try:
            raise error
        finally:
            if isinstance(error, BadStatusLine):
                raise web.RequestPayloadError("GIZLI")
    except Exception as caught:
        log.exception("Error from %s", "::1", exc_info=caught)
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8")
    first, *rest = done.stdout.splitlines()
    assert first.endswith("ERROR aiohttp.server: Error from ::1: RequestPayloadError")
    assert "GIZLI" not in done.stdout + done.stderr
    assert "Traceback" in done.stdout and rest[-1] == "RuntimeError: bug"


# --- The whole program ---


ME = {"id": "99", "username": "ECA", "discriminator": "0", "avatar": None}


class OfflineBot(Bot):
    """The real bot, only without Discord behind it. `failures` are used up by the logins."""

    def __init__(self):
        flags = ext.CommandSyncFlags.none()
        super().__init__(intents=disnake.Intents.none(), command_sync_flags=flags)
        self.owner_id = 1  # else it would be looked up
        self.http.static_login = self._static_login
        self.failures = []
        self.refusal = None  # of the gateway
        self.logins = 0  # that worked
        self.token = None

    async def _static_login(self, token):
        self.token = token
        if self.failures:
            raise self.failures.pop(0)
        self.logins += 1
        return ME

    async def connect(self):
        if self.refusal:
            raise self.refusal
        self.dispatch("ready")
        await asyncio.get_running_loop().create_future()


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Program:
    """Runs App the way main() does. `closings` has the shutdown's exit codes."""

    def __init__(self, folder):
        self.config = Config(TOKEN, folder / "data", None, free_port())
        self.bot = None
        self.stop = asyncio.Event()
        self.closings = []
        self.app = App(self.config, self._make_bot)
        self.task = None

    def _make_bot(self):
        self.bot = self.bot or OfflineBot()
        return self.bot

    def start(self):
        self.task = asyncio.create_task(self.app.run(self.stop, self.closings.append))

    async def end(self):
        self.stop.set()
        return await asyncio.wait_for(self.task, 8)

    async def health(self):
        return await get(self.config.port)

    async def shown_connected(self):
        """What the panel says about Discord."""
        status, text = await get(self.config.port, "/api/bootstrap")
        assert status == 200
        return json.loads(text)["connected"]

    async def ready(self):
        await until(lambda: self.app.ready or self.task.done())
        assert not self.task.done(), self.task.result()

    def rows(self, query):
        con = sqlite3.connect(self.config.data_dir / DATABASE)
        try:
            return con.execute(query).fetchall()
        finally:
            con.close()


@pytest.fixture
async def program(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(client, "WORKER", FAKE)
    monkeypatch.chdir(tmp_path)  # so that no cookie file is found
    caplog.set_level(logging.INFO)
    program = Program(tmp_path)
    yield program
    if program.task and not program.task.done():
        await program.end()


async def test_startup_and_shutdown(program, caplog):
    program.start()
    await program.ready()
    assert program.bot.token == TOKEN
    assert await program.health() == (200, "ok")
    assert await program.shown_connected()
    assert "cookies.txt" in caplog.text  # missing, which is only a warning

    assert {"play", "history", "stats", "settings"} <= set(program.bot.all_slash_commands)
    commands, output = program.app.commands, FakeOutput()
    player = commands.player(GUILD)
    (found,) = await commands.search("ok")
    worker = int(found.artist)
    await player.attach(output)
    program.app.bus.emit("test", "son olay")

    program.bot.dispatch("disconnect")
    await until(lambda: not program.app.ready)
    # Traefik would hide the panel if the bot were not healthy.
    assert await program.health() == (200, "ok")
    assert not await program.shown_connected()
    program.bot.dispatch("resumed")
    await program.ready()
    assert await program.shown_connected()

    assert await program.end() == 0
    assert program.closings == [0]
    assert output.closed and program.bot.is_closed()
    with pytest.raises(UserError, match="yeniden başlatılıyor"):
        await commands.search("x")
    with pytest.raises(OSError):
        await program.health()
    if os.name == "posix":
        assert is_gone(worker)
    assert ("son olay",) in program.rows("SELECT message FROM events")
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], caplog.text
    left = [t.get_name() for t in asyncio.all_tasks() if "disnake" not in t.get_name()]
    assert len(left) == 1  # this test


@pytest.mark.parametrize("blocked", [False, True])
async def test_music_folder_is_created(program, caplog, blocked):
    music = program.config.data_dir / "music"
    if blocked:
        program.config.data_dir.mkdir()
        music.touch()
    program.start()
    await program.ready()
    assert music.is_dir() is not blocked
    assert ("Müzik klasörü" in caplog.text) is blocked
    assert await program.end() == 0


async def test_events_are_kept_as_long_as_the_setting_says(program):
    """Also by the first look at them, which comes early in the start."""
    program.config.data_dir.mkdir()
    database = await Database.open(program.config.data_dir / DATABASE)
    await SettingsStore(database).save({BOT: {"log_days": 30}})
    insert = "INSERT INTO events (ts, level, kind, message, data) VALUES (?, 'info', ?, '', '{}')"
    rows = [(time.time() - days * 86400, f"old_{days}") for days in (31, 20)]
    await database.run(lambda con: con.executemany(insert, rows))
    await database.close()
    program.start()
    await program.ready()
    status, text = await get(program.config.port, "/api/guilds/0/events?kind=old_20&kind=old_31")
    assert status == 200 and [event["kind"] for event in json.loads(text)["events"]] == ["old_20"]
    assert await program.end() == 0


async def test_unreadable_settings_delete_no_events(program, monkeypatch):
    program.config.data_dir.mkdir()
    database = await Database.open(program.config.data_dir / DATABASE)
    await SettingsStore(database).save({BOT: {"log_days": 90}})
    insert = "INSERT INTO events (ts, level, kind, message, data) VALUES (?, 'info', ?, '', '{}')"
    rows = [(time.time() - days * 86400, f"old_{days}") for days in (100, 40)]
    await database.run(lambda con: con.executemany(insert, rows))
    await database.close()

    async def fail(self):
        raise sqlite3.OperationalError("disk I/O error")

    kinds = "SELECT kind FROM events WHERE kind LIKE 'old%' ORDER BY id"
    with monkeypatch.context() as patch:
        patch.setattr(SettingsStore, "load", fail)
        program.start()
        await program.ready()
        await program.app.recorder.prune()
        assert program.rows(kinds) == [("old_100",), ("old_40",)]
    await program.app.recorder.prune()
    assert program.rows(kinds) == [("old_40",)]
    assert await program.end() == 0


async def test_half_saved_songs_are_removed_at_the_start(program):
    music = program.config.data_dir / "music"
    music.mkdir(parents=True)
    left, own = music / f"eca-bot-{'0' * 32}.mp3.part", music / "a.mp3.part"
    left.touch()
    own.touch()
    program.start()
    await program.ready()
    assert not left.exists() and own.exists()
    assert await program.end() == 0


async def test_settings_survive_a_restart_of_the_program(program, tmp_path):
    program.start()
    await program.ready()
    ali = Actor(Requester(1, "Ali"), "discord")
    await program.app.commands.do(GUILD, "volume", ali, level=30)
    assert await program.end() == 0

    again = Program(tmp_path)
    again.start()
    await again.ready()
    assert again.app.commands.player(GUILD).volume == 30
    assert await again.end() == 0


async def test_queue_survives_a_restart_of_the_program(program, tmp_path):
    program.start()
    await program.ready()
    a, b = song("A"), song("B")
    a.resume_at, b.resume_at = 150, 30
    held = asyncio.get_running_loop().create_future()
    program.app.youtube.resolve = lambda *args: asyncio.shield(held)  # so A is never heard
    player = program.app.commands.player(GUILD)
    player.restore([a, b])
    await player.attach(FakeOutput())
    assert player.current is a
    assert await program.end() == 0
    assert program.rows("SELECT active FROM player_state") == [(1,)]

    again = Program(tmp_path)
    again.start()
    await again.ready()
    back = again.app.commands.player(GUILD)
    assert back.current is None
    assert [(item.id, item.resume_at) for item in back.queue.items] == [(a.id, 150), (b.id, 30)]
    assert await again.end() == 0


@pytest.mark.parametrize("cut_short", [False, True])
async def test_bot_goes_back_after_a_restart_of_the_program(
    program, tmp_path, monkeypatch, cut_short
):
    async def never(self, *args):
        await asyncio.get_running_loop().create_future()

    monkeypatch.setattr(client.YouTube, "resolve", never)

    def next_guild(program):
        guild = FakeGuild()
        FakeMember(guild, 1, "Ali").enter(FakeVoiceChannel(guild))
        program.bot = OfflineBot()
        program.bot.get_guild = {GUILD: guild}.get
        return guild

    guild = next_guild(program)
    guild.me.enter(guild.channels[70])
    program.start()
    await program.ready()
    a = song("A")
    a.resume_at = 150
    player = program.app.commands.player(GUILD)
    player.restore([a])
    await player.attach(FakeOutput())
    assert await program.end() == 0
    state = "SELECT channel_id, active, saved_at FROM player_state"
    ((channel_id, active, saved_at),) = program.rows(state)
    assert (channel_id, active) == (70, 1)

    again = Program(tmp_path)
    voice = next_guild(again).channels[70]
    if cut_short:  # the program ends while the bot is still connecting
        voice.outcome = asyncio.get_running_loop().create_future()
    again.start()
    await until(lambda: voice.connects)
    if cut_short:
        close = again.app.cog.close

        async def close_slowly():  # the connection would get ready during the shutdown
            if not voice.outcome.done():
                voice.outcome.set_result(None)
            await asyncio.sleep(0.05)
            await close()

        monkeypatch.setattr(again.app.cog, "close", close_slowly)
    else:
        back = again.app.commands.player(GUILD)
        await until(lambda: back.current is not None)
        assert back.current.id == a.id and back.position == 150
    assert await again.end() == 0
    assert voice.guild.voice_client is None and voice.guild.me.voice is None
    ((channel_id, active, now_saved_at),) = again.rows(state)
    assert (channel_id, active) == (70, 1)
    assert now_saved_at == saved_at if cut_short else now_saved_at > saved_at


@pytest.mark.parametrize("news", ["voice_state_update", "guild_available", "ready", "resumed"])
async def test_empty_channel_and_status_follow_discord(program, monkeypatch, news):
    """Each of these events can be the first that tells that the bot is alone."""
    monkeypatch.setattr(presence, "UPDATE_DELAY", 0.01)
    guild, statuses = FakeGuild(), []
    ali = FakeMember(guild, 1, "Ali").enter(FakeVoiceChannel(guild))

    class Bot(OfflineBot):
        guilds = [guild]

        def get_guild(self, id):
            return guild if id == GUILD else None

        async def change_presence(self, *, activity=None, status=None):
            statuses.append(activity and activity.name)

    program.bot = Bot()
    program.start()
    await program.ready()
    held = asyncio.get_running_loop().create_future()
    program.app.youtube.resolve = lambda *args: asyncio.shield(held)
    player, output = program.app.commands.player(GUILD), FakeOutput()
    await player.attach(output)
    player.add([song("A")])
    await until(lambda: statuses == ["A"])
    program.bot.dispatch("disconnect")
    await until(lambda: not program.app.ready)

    guild.me.enter(guild.channels[70])
    ali.enter(None)
    program.app.idle._minute = 0.01
    if news in ("ready", "resumed"):
        program.bot.dispatch(news)
        await until(lambda: len(statuses) > 1)  # a new session has forgotten it
    else:
        program.app.idle.on_connected()
        guild.me.enter(None)
        await asyncio.sleep(0.02)
        assert guild.moves == []
        guild.me.enter(guild.channels[70])
        program.bot.dispatch(news, *((ali, None, None) if news.startswith("voice") else (guild,)))
    await until(lambda: output.closed and guild.me.voice is None)
    assert await program.end() == 0
    assert len(program.rows("SELECT message FROM events WHERE kind = 'left_idle'")) == 1


async def test_shutdown_ends_the_wait_in_an_empty_channel(program):
    guild = FakeGuild()
    guild.me.enter(FakeVoiceChannel(guild))
    program.bot = OfflineBot()
    program.bot.get_guild = {GUILD: guild}.get
    program.start()
    await program.ready()
    program.bot.dispatch("voice_state_update", guild.me, None, None)
    await until(lambda: program.app.idle._watches)
    program.app.commands.player(GUILD).set_volume(20)
    ((watch, _),) = program.app.idle._watches.values()
    status = program.app.presence._task
    assert await program.end() == 0
    assert watch.cancelled() and status.cancelled()


async def test_shutdown_ends_the_lookup_of_somebody_unknown(program, caplog):
    guild = FakeGuild()
    voice = FakeVoiceChannel(guild)
    FakeMember(guild, 4242, "Rhythm", bot=True).enter(voice)
    guild.strangers = {4242}
    guild.lookup = asyncio.get_running_loop().create_future()
    guild.me.enter(voice)
    program.bot = OfflineBot()
    program.bot.get_guild = {GUILD: guild}.get
    program.start()
    await program.ready()
    program.bot.dispatch("voice_state_update", guild.me, None, None)
    await until(lambda: guild.lookups)
    assert await program.end() == 0
    assert guild.lookup.cancelled() and "could not look up" not in caplog.text


async def test_new_cookie_file_is_used_without_a_restart(program, tmp_path, monkeypatch):
    monkeypatch.setattr(health, "LOOK_SECONDS", 0.01)
    monkeypatch.setenv("ECA_TEST_PROBLEM", "cookies")
    program.start()
    await program.ready()
    watch = program.app.health
    await until(lambda: watch._seen is None)  # there is no file yet
    program.config.cookies.write_text("nothing useful", "utf-8")
    await until(lambda: watch.problem == "cookies")
    assert await program.end() == 0
    told = "SELECT level FROM events WHERE kind = 'cookies_changed'"
    checks = "SELECT data FROM events WHERE kind = 'youtube_job_started'"
    assert program.rows(told) == [("warning",)] and len(program.rows(checks)) == 1

    again = Program(tmp_path)
    again.start()
    await again.ready()
    await until(lambda: again.app.health.problem == "cookies")
    await asyncio.sleep(0.1)
    assert await again.end() == 0
    assert len(again.rows(checks)) == 1
    assert len(again.rows(told)) == 2  # again, as there was no server to tell it in


async def test_cookies_can_be_uploaded_while_discord_is_unreachable(program):
    class Bot(OfflineBot):
        async def _static_login(self, token):
            await asyncio.get_running_loop().create_future()

    program.bot = Bot()
    program.config.data_dir.mkdir()
    program.config.cookies.write_text(LINE.format("old"), "utf-8")
    program.start()
    await until(lambda: program.app.web is not None)
    health = program.app.health
    assert health.cookies_changed_at is not None and program.app.youtube.jobs == []

    address = f"http://127.0.0.1:{program.config.port}"
    async with (
        aiohttp.ClientSession(headers={"Origin": address}) as session,
        session.post(f"{address}/api/cookies", data=LINE.format("new")) as answer,
    ):
        assert (answer.status, await answer.json()) == (
            200,
            {"text": "🍪 Yeni çerez dosyası çalışıyor."},
        )
    assert program.config.cookies.read_text("utf-8") == LINE.format("new")
    assert await program.end() == 0
    checks = "SELECT data FROM events WHERE kind = 'youtube_job_started'"
    assert len(program.rows(checks)) == 1


@pytest.mark.parametrize("news", ["ready", "resumed"])
async def test_notices_learn_that_discord_is_back(program, monkeypatch, news):
    program.start()
    await program.ready()
    calls = []
    monkeypatch.setattr(program.app.cog.notices, "on_connected", lambda: calls.append(news))
    program.bot.dispatch(news)
    await until(lambda: calls)
    assert await program.end() == 0


async def test_recaps_end_with_the_bot(program, monkeypatch, caplog):
    program.bot = OfflineBot()
    program.start()
    await program.ready()
    recapping = program.app._recapping
    assert not recapping.done()
    assert await program.end() == 0
    assert recapping.cancelled()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], caplog.text


async def test_shutdown_during_a_check(program, monkeypatch, caplog):
    monkeypatch.setattr(health, "FIRST_CHECK", 0)
    monkeypatch.setenv("ECA_TEST_CHECK", "hang")
    program.start()
    await until(lambda: program.app.youtube is not None and program.app.youtube.jobs)
    watching = program.app._watching
    assert await program.end() == 0
    assert watching.cancelled()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR], caplog.text


async def test_unreadable_queue_does_not_stop_the_start(program, monkeypatch, caplog):
    async def fail(self):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(QueueStore, "load", fail)
    program.start()
    await program.ready()
    assert program.app.commands.player(GUILD).queue.items == []
    assert await program.end() == 0
    query = "SELECT level, data FROM events WHERE kind = 'queues_unreadable'"
    assert program.rows(query) == [("error", '{"error": "disk I/O error"}')]


async def test_web_server_is_up_before_the_bot_is(program):
    program.bot = OfflineBot()
    held = asyncio.Event()
    connect = program.bot.connect

    async def slow_connect():
        await held.wait()
        await connect()

    program.bot.connect = slow_connect
    program.start()
    await until(lambda: program.app.web is not None)
    assert await program.health() == (200, "ok")
    assert not await program.shown_connected()
    held.set()
    await program.ready()
    assert await program.shown_connected()


async def test_open_panel_sees_whether_discord_is_connected(program):
    guild = FakeGuild()

    class Bot(OfflineBot):
        guilds = [guild]

        def get_guild(self, id):
            return guild if id == GUILD else None

    program.bot = Bot()
    program.start()
    await program.ready()
    url = f"http://127.0.0.1:{program.config.port}"
    async with (
        asyncio.timeout(5),
        aiohttp.ClientSession() as session,
        session.ws_connect(f"{url}/api/live?guild={GUILD}", origin=url) as socket,
    ):

        async def next(kind):
            while (told := await socket.receive_json())["type"] != kind:
                pass
            return told

        async def connected():
            return (await next("voice"))["connected"]

        assert await connected()
        for change, args in (("create", 1), ("update", 2), ("delete", 1)):
            guild.channels.pop(70, None)
            if change != "delete":
                voice = FakeVoiceChannel(guild, change)
            program.bot.dispatch(f"guild_channel_{change}", *[voice] * args)
            names = [channel["name"] for channel in (await next("voice"))["channels"]]
            assert names == ([change] if change != "delete" else [])
        for change, args in (("join", 1), ("update", 2), ("remove", 1), ("available", 1)):
            guild.name = change
            program.bot.dispatch(f"guild_{change}", *[guild] * args)
            assert (await next("changed"))["what"] == "guilds"
        program.bot.dispatch("disconnect")
        assert not await connected()
        program.bot.dispatch("resumed")
        assert await connected()
    assert await program.end() == 0


async def test_open_panel_learns_of_the_first_connection(program):
    """It was opened while Discord was away, and so knows no guild."""
    connecting = asyncio.get_running_loop().create_future()

    class Bot(OfflineBot):
        guilds = []

        async def connect(self):
            await connecting
            self.guilds = [FakeGuild()]
            await super().connect()

    async def guilds():
        _, answer = await get(program.config.port, "/api/bootstrap")
        return [guild["id"] for guild in json.loads(answer)["guilds"]]

    program.bot = Bot()
    program.start()
    await until(lambda: program.app.web is not None)
    url = f"http://127.0.0.1:{program.config.port}"
    async with (
        asyncio.timeout(5),
        aiohttp.ClientSession() as session,
        session.ws_connect(f"{url}/api/live?guild=0", origin=url) as socket,
    ):
        assert (await socket.receive_json())["type"] == "hello"  # from now on it is told all
        assert await guilds() == []
        connecting.set_result(None)
        # Before it comes what is left of the first state, and that Discord is reached.
        while (told := await socket.receive_json())["type"] != "changed":
            pass
        assert told == {"type": "changed", "what": "guilds"}
        assert await guilds() == [str(GUILD)]
    assert await program.end() == 0


async def test_order_of_closing(program, monkeypatch):
    program.start()
    await program.ready()
    app, order = program.app, []
    app.commands.player(GUILD)

    def spy(owner, method, name):
        real = getattr(owner, method)

        async def spied():
            order.append(name)
            await real()

        monkeypatch.setattr(owner, method, spied)

    spy(app.cog, "close", "cards")
    spy(app.keeper, "close", "session")
    spy(app.commands.players[0], "detach", "player")
    spy(app.commands, "close", "commands")
    spy(app.youtube, "close", "youtube")
    spy(app.recorder, "close", "recorder")
    spy(app.database, "close", "database")
    spy(program.bot, "close", "bot")
    cleanup = web.AppRunner.cleanup

    async def spied_cleanup(runner):
        order.append("web")
        await cleanup(runner)

    monkeypatch.setattr(web.AppRunner, "cleanup", spied_cleanup)
    await program.end()
    # Closing the bot unloads the cog, which tries to close it once more.
    assert (
        list(dict.fromkeys(order))
        == "cards session player commands youtube recorder database bot web".split()
    )


async def test_failing_and_hanging_steps_stop_nothing(program, monkeypatch, caplog):
    program.start()
    await program.ready()

    async def hang():
        await asyncio.get_running_loop().create_future()

    async def fail():
        raise RuntimeError("boom")

    monkeypatch.setattr(main_module, "LIMITS", dict.fromkeys(main_module.LIMITS, 0.1))
    app = program.app
    monkeypatch.setattr(app.cog, "close", hang)
    monkeypatch.setattr(app.commands, "close", fail)
    assert await program.end() == 0
    assert program.bot.is_closed()
    with pytest.raises(OSError):
        await program.health()
    assert "boom" in caplog.text and "0.1 s" in caplog.text


async def test_return_that_does_not_end_keeps_no_player_from_leaving(program, monkeypatch):
    program.start()
    await program.ready()

    async def hang():
        await asyncio.get_running_loop().create_future()

    monkeypatch.setattr(main_module, "LIMITS", dict.fromkeys(main_module.LIMITS, 0.1))
    monkeypatch.setattr(program.app.returner, "close", hang)
    output = FakeOutput()
    await program.app.commands.player(GUILD).attach(output)
    assert await program.end() == 0
    assert output.closed


def test_limits_fit_into_the_total():
    assert sum(main_module.LIMITS.values()) < main_module.SHUTDOWN_SECONDS <= 8


@pytest.mark.parametrize("moment", ["at once", "database", "login", "connect"])
async def test_stopping_during_startup(program, monkeypatch, moment):
    entered = asyncio.Event()

    async def hang(*args):
        entered.set()
        await asyncio.get_running_loop().create_future()

    if moment == "at once":
        entered.set()
    elif moment == "database":
        monkeypatch.setattr(Database, "open", hang)
    else:
        program.bot = OfflineBot()
        setattr(program.bot, moment, hang)
    program.start()
    await asyncio.wait_for(entered.wait(), 5)
    assert await program.end() == 0


WRONG_TOKEN = disnake.LoginFailure("Improper token has been passed.")


def answer_of_discord(status, kind=disnake.HTTPException):
    return kind(SimpleNamespace(status=status, reason="Reason"), "<html>a whole page</html>")


class Pauses(list):
    """Those before the next try to reach Discord. Each ends when the test says so."""

    async def __call__(self, seconds):
        self.append(seconds)
        self.end = asyncio.get_running_loop().create_future()
        await self.end


@pytest.fixture
def pauses(monkeypatch):
    pauses = Pauses()
    monkeypatch.setattr(bot_module, "pause", pauses)
    return pauses


async def test_start_waits_for_discord(program, pauses, caplog):
    program.bot = OfflineBot()
    program.bot.failures = [
        OSError(1, "no network"),
        answer_of_discord(503, disnake.DiscordServerError),
    ]
    program.start()
    for tries in (1, 2):
        await until(lambda tries=tries: len(pauses) == tries)
        assert await program.health() == (200, "ok")
        assert not await program.shown_connected()
        pauses.end.set_result(None)
    await program.ready()
    assert await program.shown_connected()
    assert program.bot.logins == 1 and pauses == [5, 10]
    waits = [r for r in caplog.records if "ulaşılamıyor" in r.message]
    assert [r.levelname for r in waits] == ["WARNING"] * 2
    assert "no network" in waits[0].message and "503" in waits[1].message
    assert TOKEN not in caplog.text and "Traceback" not in caplog.text
    assert "a whole page" not in caplog.text
    assert await program.end() == 0
    # The log in the panel shows them too.
    rows = program.rows(
        "SELECT level, guild_id, message, data FROM events WHERE kind = 'discord_unreachable'"
    )
    assert [row[:2] for row in rows] == [("warning", None)] * 2
    assert "no network" in rows[0][2] and "HTTP 503" in rows[1][2]
    assert [json.loads(row[3])["seconds"] for row in rows] == [5, 10]


async def test_wrong_token_is_not_tried_again(program, pauses):
    program.bot = OfflineBot()
    program.bot.failures = [OSError(1, "no network"), WRONG_TOKEN]
    program.start()
    await until(lambda: pauses)
    pauses.end.set_result(None)
    assert await asyncio.wait_for(program.task, 8) == 1
    assert pauses == [5] and program.bot.failures == []


async def test_stopping_while_discord_is_away(program, pauses):
    program.bot = OfflineBot()
    program.bot.failures = [OSError(1, "no network")]
    program.start()
    await until(lambda: pauses)
    began = time.monotonic()
    assert await program.end() == 0
    assert time.monotonic() - began < 2
    assert pauses.end.cancelled() and program.bot.logins == 0


async def test_stopping_while_the_gateway_is_away(program, pauses):
    """After the login, when the shutdown still wants to use the gateway."""

    class Bot(OfflineBot):
        connect = bot_module.Bot.connect

        def __init__(self):
            super().__init__()
            self.http.get_bot_gateway = self._no_gateway

        async def _no_gateway(self, **options):
            raise disnake.GatewayNotFound from answer_of_discord(503)

    program.bot = Bot()
    program.start()
    await until(lambda: pauses)
    assert program.bot.logins == 1
    began = time.monotonic()
    assert await program.end() == 0
    assert time.monotonic() - began < 2
    assert pauses.end.cancelled() and pauses == [5]


@pytest.mark.parametrize(
    ("failure", "is_away"),
    [
        (aiohttp.ClientConnectionError("x"), True),
        (TimeoutError(), True),
        (answer_of_discord(429), True),
        (answer_of_discord(500, disnake.DiscordServerError), True),
        (answer_of_discord(403, disnake.Forbidden), False),
        (WRONG_TOKEN, False),
        (RuntimeError("boom"), False),
    ],
)
async def test_only_an_unreachable_discord_is_waited_for(pauses, failure, is_away):
    bot = OfflineBot()
    bot.failures = [failure]
    login = asyncio.create_task(bot.login(TOKEN))
    await until(lambda: pauses or login.done())
    assert bool(pauses) is is_away
    if is_away:
        pauses.end.set_result(None)
        await login
    else:
        assert login.exception() is failure
    await bot.close()


async def test_pauses_grow_up_to_a_minute(monkeypatch):
    seen = []

    async def pause(seconds):
        seen.append(seconds)

    monkeypatch.setattr(bot_module, "pause", pause)
    bot = OfflineBot()
    bot.failures = [TimeoutError() for _ in range(6)]
    await bot.login(TOKEN)
    assert seen == [5, 10, 20, 40, 60, 60]
    await bot.close()


async def test_tries_leave_nothing_behind(monkeypatch, caplog):
    """Against a server in place of Discord: it is out of order for two logins and for the first
    look-up of the gateway, whose second one ends the test."""
    asked = {"@me": [503, 503, 200], "bot": [503, 403]}

    async def answer(request):
        status = asked[request.path.rpartition("/")[2]].pop(0)
        body, kind = (
            json.dumps(ME).encode(),
            {"Content-Type": "application/json"},
        )
        return web.Response(body=body, status=status, headers=kind)

    app = web.Application()
    app.router.add_get("/{rest:.*}", answer)
    bot, sessions = make_real_bot(), []

    async def pause(seconds):
        sessions.append(bot.http._HTTPClient__session)

    monkeypatch.setattr(bot_module, "pause", pause)
    async with TestServer(app) as server:
        monkeypatch.setattr(disnake.http.Route, "BASE", str(server.make_url("/api")))
        await bot.login(TOKEN)
        current = bot.http._HTTPClient__session
        assert [session.closed for session in (*sessions, current)] == [True, True, False]
        with pytest.raises(disnake.GatewayNotFound):
            await bot.connect()
        assert sessions[2] is current  # one login is enough
        # Each of these would send all commands to Discord after the first connection.
        names = [task.get_name() for task in asyncio.all_tasks()]
        assert names.count("disnake: app_command_preparation") == 1
        await bot.close()
    assert current.closed and asked == {"@me": [], "bot": []}
    assert "Unclosed" not in caplog.text


def make_real_bot():
    bot = main_module.make_bot()
    bot.owner_id = 1  # else it would be looked up
    return bot


@pytest.mark.parametrize(
    ("failure", "text"),
    [
        (WRONG_TOKEN, "DISCORD_TOKEN"),
        (disnake.PrivilegedIntentsRequired(None), "Discord'a bağlanılamadı"),
    ],
)
async def test_failed_login_is_one_line(program, caplog, failure, text):
    program.bot = OfflineBot()
    if failure is WRONG_TOKEN:
        program.bot.failures = [failure]
    else:
        program.bot.refusal = failure
    program.start()
    assert await asyncio.wait_for(program.task, 8) == 1
    (record,) = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert text in record.message and record.exc_info is None
    assert TOKEN not in caplog.text


async def test_unexpected_failure_has_a_traceback(program, caplog):
    program.bot = OfflineBot()
    program.bot.failures = [RuntimeError("boom")]
    program.start()
    assert await asyncio.wait_for(program.task, 8) == 1
    assert "Traceback" in caplog.text


async def test_broken_database_is_replaced(program, caplog):
    folder = program.config.data_dir
    folder.mkdir()
    (folder / DATABASE).write_bytes(b"this is no database" * 100)
    program.start()
    await program.ready()
    assert await program.end() == 0
    (moved,) = folder.glob("*.broken-*")
    assert moved.read_bytes().startswith(b"this is no database")
    ((level, data),) = program.rows("SELECT level, data FROM events WHERE kind LIKE 'database%'")
    assert level == "error" and json.loads(data)["file"] == moved.name
    assert moved.name in caplog.text


async def test_newer_database_stops_the_start(program, caplog):
    folder = program.config.data_dir
    folder.mkdir()
    con = sqlite3.connect(folder / DATABASE)
    con.execute("PRAGMA user_version = 99")
    con.close()
    program.start()
    assert await asyncio.wait_for(program.task, 8) == 1
    assert "daha yeni" in caplog.text and "Traceback" not in caplog.text
    assert [file.name for file in folder.iterdir()] == [DATABASE]


async def test_no_start_when_the_old_database_cannot_be_copied(program, caplog):
    folder = program.config.data_dir
    (folder / f"{DATABASE}.before-{len(MIGRATIONS)}.part").mkdir(
        parents=True
    )  # in the way of the copy
    con = sqlite3.connect(folder / DATABASE)
    for statement in MIGRATIONS[0]:
        con.execute(statement)
    con.execute("PRAGMA user_version = 1")
    con.close()
    program.start()
    assert await asyncio.wait_for(program.task, 8) == 1
    assert "kopyası alınamadı" in caplog.text and "Traceback" not in caplog.text
    assert program.rows("PRAGMA user_version") == [(1,)]


async def test_unwritable_folder_stops_the_start(program, caplog):
    program.config.data_dir.touch()  # a file is in its place
    program.start()
    assert await asyncio.wait_for(program.task, 8) == 1
    assert "Veri klasörüne yazılamıyor" in caplog.text and "Traceback" not in caplog.text


async def test_bot_asks_only_for_what_it_needs():
    bot = main_module.make_bot()
    wanted = disnake.Intents.none()
    wanted.guilds = wanted.voice_states = True
    assert bot.intents == wanted
    assert bot._command_sync_flags.sync_global_commands and not bot._test_guilds


PROCESS = """
import functools, signal, sys, threading, time
from eca_bot import main
from test_startup import OfflineBot

apps = []

def make_app(config, App=main.App):
    apps.append(App(config, OfflineBot))
    return apps[0]

main.App = make_app

def end():
    while not (apps and apps[0].ready):
        time.sleep(0.01)
    if "blocked" in sys.argv:
        main.SHUTDOWN_SECONDS = 0.5
        async def block():
            time.sleep(60)
        apps[0].cog.close = block
    signal.raise_signal(signal.SIGTERM)

threading.Thread(target=end, daemon=True).start()
main.main()
"""


@pytest.mark.parametrize("mode", ["normal", "blocked"])
def test_process_ends_after_a_signal(tmp_path, mode):
    paths = os.pathsep.join([str(Path(__file__).parent), os.environ.get("PYTHONPATH", "")])
    began = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-c", PROCESS, mode],
        cwd=tmp_path,
        env=os.environ
        | {"PYTHONPATH": paths, "DISCORD_TOKEN": TOKEN, "PORT": str(free_port()), "DATA_DIR": "d"},
        capture_output=True,
        timeout=30,
    )
    output = done.stdout.decode("utf-8")
    assert done.returncode == 0, output + done.stderr.decode("utf-8", "replace")
    assert "👋 Bot kapanıyor." in output and "Traceback" not in output
    assert TOKEN not in output and not done.stderr
    assert time.monotonic() - began < 20  # most of it is the start of Python
    assert (tmp_path / "d" / DATABASE).exists()


@pytest.mark.parametrize("env", [{}, {"DISCORD_TOKEN": TOKEN, "DATA_DIR": "file"}])
def test_process_that_cannot_start(tmp_path, env):
    (tmp_path / "file").touch()
    clean = {name: value for name, value in os.environ.items() if name != "DISCORD_TOKEN"}
    done = subprocess.run(
        [sys.executable, "-m", "eca_bot"],
        cwd=tmp_path,
        env=clean | {"PORT": str(free_port())} | env,
        capture_output=True,
        timeout=30,
    )
    assert done.returncode == 1
    output = (done.stdout + done.stderr).decode("utf-8")
    assert len(output.splitlines()) == 1 and "❌" in output


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
async def test_signals_stop_the_bot(number):
    before = {n: signal.getsignal(n) for n in (signal.SIGINT, signal.SIGTERM)}
    stop = asyncio.Event()
    try:
        stop_on_signals(stop)
        signal.raise_signal(number)
        await asyncio.wait_for(stop.wait(), 2)
    finally:
        for each, handler in before.items():
            if os.name == "posix":
                asyncio.get_running_loop().remove_signal_handler(each)
            signal.signal(each, handler)
    await settle()
