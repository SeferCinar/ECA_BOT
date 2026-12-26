"""Watching over the access to YouTube, and telling Discord about it."""

import asyncio
import json
import logging
import sqlite3
from types import SimpleNamespace

import pytest
from discord_fakes import FakeTextChannel, forbidden
from discord_rig import GUILD, DiscordRig, until
from fakes import settle

from eca_bot.core.events import EventBus
from eca_bot.discord_ui import notices
from eca_bot.youtube import health
from eca_bot.youtube.client import Access
from eca_bot.youtube.errors import YouTubeError
from eca_bot.youtube.health import Health

MINUTE, HOUR = 60, 3600
LINE = ".youtube.com\tTRUE\t/\tTRUE\t4000000000\tSID\t{}\n"
OFFLINE = YouTubeError("network", "<urlopen error x>")


class FakeYouTube:
    """`answer` is the problem that check() finds, or a YouTubeError; `hold` is a Future it waits
    for."""

    def __init__(self):
        self.answer = None
        self.login = True
        self.hold = None
        self.calls = []

    async def check(self):
        self.calls.append("check")
        await (self.hold or asyncio.sleep(0))
        if isinstance(self.answer, Exception):
            raise self.answer
        return Access(self.answer, self.login)

    def renew(self):
        self.calls.append("renew")


class MemoryMeta:
    def __init__(self):
        self.values = {}
        self.error = None

    async def get(self, key):
        if self.error:
            raise self.error
        return self.values.get(key)

    async def set(self, key, value):
        if self.error:
            raise self.error
        self.values[key] = value


class HealthRig:
    """Looks at the file all the time; only the clock of the checks is a fake."""

    def __init__(self, folder, bus=None):
        self.bus = bus or EventBus()
        self.events = []
        self.bus.subscribe(self.events.append)
        self.youtube = FakeYouTube()
        self.meta = MemoryMeta()
        self.path = folder / "cookies.txt"
        self.now = 1_000_000.0
        self.looks = 0
        self.task = None

    def write(self, text):
        self.path.write_text(text, "utf-8")

    async def start(self):
        """Like the start of the bot."""
        self.health = Health(self.youtube, self.bus, self.meta, self.path, clock=lambda: self.now)
        self.task = asyncio.create_task(self.health.run())
        await self.turns()

    async def end(self):
        if self.task is not None:
            assert not self.task.done()
            self.task.cancel()
            await asyncio.wait([self.task])

    async def restart(self):
        await self.end()
        self.bus = EventBus()  # the old Health still listens to the other
        self.bus.subscribe(self.events.append)
        await self.start()

    async def turns(self, count=3):
        """Until it has looked at everything again."""
        until_then = self.looks + count
        await until(lambda: self.looks >= until_then)
        await settle()

    async def later(self, seconds):
        self.now += seconds
        await self.turns()

    async def ran_into(self, problem):
        """The daily check finds it."""
        self.youtube.answer = problem
        await self.later(25 * HOUR)
        assert self.health.problem == problem

    async def fails_with(self, problem):
        """Songs run into it, and a check finds it."""
        self.youtube.answer = problem
        if problem == "blocked":
            self.blocked_songs()
        else:
            self.suspect(problem)
        await self.later(11 * MINUTE)
        assert self.health.problem == problem

    def blocked_songs(self):
        for _ in range(3):
            self.job("blocked")

    def job(self, kind=None, youtube=True):
        """A resolve job ends."""
        if kind is None:
            data, what = {}, "finished"
        else:
            data, what = {"kind": kind}, "failed"
        self.bus.emit(f"youtube_job_{what}", "x", name="resolve", youtube=youtube, **data)

    def suspect(self, reason="bot_check"):
        self.bus.emit("youtube_auth_problem", "x", reason=reason)

    @property
    def checks(self):
        return self.youtube.calls.count("check")

    @property
    def told(self):
        ours = ("youtube_alert", "youtube_recovered", "cookies_changed")
        return [event.kind for event in self.events if event.kind in ours]


@pytest.fixture
def make_rig(tmp_path, monkeypatch):
    rigs, stamp = [], health._stamp

    def make(bus=None):
        rig = HealthRig(tmp_path, bus)

        def counted(path):
            rig.looks += 1
            return stamp(path)

        monkeypatch.setattr(health, "_stamp", counted)
        rigs.append(rig)
        return rig

    monkeypatch.setattr(health, "LOOK_SECONDS", 0.001)
    yield make
    assert len(rigs) <= 1


@pytest.fixture
async def rig(make_rig):
    rig = make_rig()
    rig.write(LINE.format("old"))
    yield rig
    await rig.end()


# --- When it checks ---


async def test_first_check_comes_some_minutes_after_the_first_start(rig):
    await rig.start()
    await rig.later(4 * MINUTE)
    await rig.restart()  # that does not put it off
    assert rig.checks == 0
    await rig.later(2 * MINUTE)
    assert rig.checks == 1


async def test_checks_once_a_day(rig):
    await rig.start()
    await rig.later(5 * MINUTE)
    await rig.later(23 * HOUR)
    await rig.restart()
    assert rig.checks == 1
    await rig.later(2 * HOUR)
    assert rig.checks == 2 and rig.told == [] and rig.health.problem is None


async def test_checks_more_often_while_there_is_a_problem(rig):
    await rig.start()
    await rig.ran_into("blocked")
    await rig.later(5 * HOUR)
    assert rig.checks == 1
    await rig.later(2 * HOUR)
    assert rig.checks == 2


async def test_check_that_was_cut_off_is_not_repeated_by_a_restart(rig):
    await rig.start()
    rig.youtube.hold = asyncio.get_running_loop().create_future()
    rig.now += 25 * HOUR
    await until(lambda: rig.checks)
    rig.youtube.hold = None
    await rig.restart()
    assert rig.checks == 1


async def test_clock_that_was_wrong_does_not_stop_the_checks(rig):
    await rig.start()
    await rig.later(300 * 24 * HOUR)
    await rig.later(-300 * 24 * HOUR)
    assert rig.checks == 2


async def test_one_strange_video_is_no_alert(rig):
    await rig.start()
    rig.suspect()
    await rig.turns()
    assert rig.checks == 1 and rig.told == [] and rig.health.problem is None


async def test_suspicion_is_checked_every_ten_minutes_at_most(rig):
    await rig.start()
    for _ in range(2):
        rig.suspect()
        await rig.turns()
    assert rig.checks == 1
    await rig.later(11 * MINUTE)
    assert rig.checks == 2
    await rig.later(11 * MINUTE)
    assert rig.checks == 2


@pytest.mark.parametrize(
    ("problem", "reason", "checks"),
    [
        ("bot_check", "bot_check", 1),
        ("bot_check", "cookies", 2),
        ("blocked", "bot_check", 2),
        ("cookies", "bot_check", 1),  # bad cookies are the reason behind it
    ],
)
async def test_known_problem_is_no_new_suspicion(rig, problem, reason, checks):
    await rig.start()
    await rig.fails_with(problem)
    rig.now += 11 * MINUTE
    rig.suspect(reason)
    await rig.turns()
    assert rig.checks == checks


async def test_three_blocked_songs_in_a_row_are_suspicious(rig):
    await rig.start()
    for kind in ("blocked", "blocked", None, "blocked", "blocked", "unavailable", "blocked"):
        rig.job(kind)
    rig.job("blocked", youtube=False)
    rig.job("blocked")
    await rig.turns()
    assert rig.checks == 0
    rig.youtube.answer = "blocked"
    rig.job("blocked")
    await rig.turns()
    assert rig.checks == 1 and rig.told == ["youtube_alert"]


async def test_network_trouble_changes_nothing(rig):
    await rig.start()
    rig.youtube.answer = OFFLINE
    await rig.later(25 * HOUR)
    assert rig.checks == 1 and rig.health.problem is None
    await rig.ran_into("cookies")
    since, rig.youtube.answer = rig.health.since, OFFLINE
    await rig.later(25 * HOUR)
    assert (rig.health.problem, rig.health.since) == ("cookies", since)
    assert rig.checks == 3 and rig.told == ["youtube_alert"]


# --- Alerts and their end ---


async def test_invalid_cookies_are_told_once_a_day(rig):
    await rig.start()
    await rig.ran_into("cookies")
    (alert,) = [event for event in rig.events if event.kind == "youtube_alert"]
    assert (alert.level, alert.guild_id, alert.data) == ("warning", None, {"reason": "cookies"})
    assert alert.message == (
        "🍪 YouTube çerezleri geçersiz. Yeni `cookies.txt` dosyasını Coolify'da Files → data "
        "klasörüne yükle, iki dakika içinde kendim kullanırım."
    )
    since = rig.health.since
    for _ in range(3):
        await rig.later(7 * HOUR)
    assert rig.checks == 4 and rig.told == ["youtube_alert"]
    await rig.later(4 * HOUR)
    assert rig.told == ["youtube_alert"] and rig.health.since == since
    await rig.later(3 * HOUR)
    assert rig.told == ["youtube_alert"] * 2


async def test_restart_does_not_repeat_the_alert(rig):
    await rig.start()
    await rig.ran_into("cookies")
    since = rig.health.since
    await rig.restart()
    assert (rig.health.problem, rig.health.since) == ("cookies", since)
    await rig.later(7 * HOUR)
    assert rig.checks == 2 and rig.told == ["youtube_alert"]


async def test_another_problem_has_its_own_alert(rig):
    await rig.start()
    await rig.fails_with("blocked")
    rig.job("unavailable")
    rig.youtube.answer = "bot_check"
    await rig.later(7 * HOUR)
    assert rig.told == ["youtube_alert"] * 2 and rig.health.since == rig.now


@pytest.mark.parametrize("content", [None, "", LINE.format("x")])
async def test_bot_check_asks_for_what_is_missing(rig, content):
    """Without a file there is none that could be invalid."""
    if content is None:
        rig.path.unlink()
    else:
        rig.write(content)
    await rig.start()
    await rig.later(MINUTE)
    assert rig.told == []  # running without cookies is fine
    await rig.fails_with("bot_check")
    text = rig.events[-1].message
    assert "bot doğrulaması" in text and "`cookies.txt`" in text and "Files → data" in text
    assert "geçersiz" not in text
    assert ("çerez yok" in text) == (not content)


@pytest.mark.parametrize("problem", ["bot_check", "blocked"])
async def test_recovery_is_told(rig, problem):
    await rig.start()
    await rig.fails_with(problem)
    rig.job("unavailable")
    rig.job(youtube=False)
    assert rig.health.problem == problem
    rig.job()
    rig.job()
    assert rig.told == ["youtube_alert", "youtube_recovered"]
    assert rig.events[-2].data == {"reason": problem}
    assert rig.health.problem is None and rig.health.since is None
    await rig.turns()
    await rig.restart()
    assert rig.health.problem is None


async def test_playing_does_not_clear_bad_cookies(rig):
    await rig.start()
    await rig.ran_into("cookies")
    rig.job()
    await rig.turns()
    assert rig.health.problem == "cookies" and rig.told == ["youtube_alert"]
    rig.youtube.answer = None
    await rig.later(7 * HOUR)
    assert rig.health.problem is None and rig.told == ["youtube_alert", "youtube_recovered"]


async def test_end_of_a_problem_that_nobody_was_told(rig):
    """It came back on the same day, which is not worth another alert."""
    await rig.start()
    await rig.fails_with("bot_check")
    rig.job()
    for _ in range(2):
        rig.suspect()
        await rig.later(HOUR)
        assert rig.health.problem == "bot_check"
        rig.job()
        assert rig.health.problem is None
    assert rig.told == ["youtube_alert", "youtube_recovered"]


async def test_problem_that_came_back_is_told_on_the_next_day(rig):
    await rig.start()
    await rig.fails_with("bot_check")
    rig.job()
    rig.suspect()
    await rig.later(HOUR)
    for _ in range(4):
        await rig.later(7 * HOUR)
    assert rig.told == ["youtube_alert", "youtube_recovered", "youtube_alert"]


# --- Trouble that matters ---


@pytest.mark.parametrize("problem", ["bot_check", "blocked"])
async def test_what_no_song_ran_into_is_no_alert(rig, problem, caplog):
    await rig.start()
    for _ in range(2):
        await rig.ran_into(problem)
        await rig.later(7 * HOUR)
        assert rig.health.since is not None and problem in caplog.text
        rig.job()
        assert rig.health.problem is None
        rig.youtube.answer = None
    assert rig.told == []


@pytest.mark.parametrize("problem", ["bot_check", "blocked"])
async def test_problem_is_an_alert_once_songs_run_into_it(rig, problem):
    await rig.start()
    await rig.ran_into(problem)
    since = rig.health.since
    await rig.fails_with(problem)
    assert rig.checks == 2 and rig.told == ["youtube_alert"] and rig.health.since == since
    rig.job()
    assert rig.told == ["youtube_alert", "youtube_recovered"]


async def test_song_that_plays_ends_the_suspicion(rig):
    await rig.start()
    rig.suspect("bot_check")
    rig.blocked_songs()
    rig.job()
    await rig.turns()
    assert rig.checks == 0
    rig.suspect("cookies")  # songs also play without them
    rig.job()
    await rig.turns()
    assert rig.checks == 1


async def test_song_that_plays_during_the_check_counts(rig):
    await rig.start()
    held = rig.youtube.hold = asyncio.get_running_loop().create_future()
    rig.youtube.answer = "bot_check"
    rig.suspect()
    await until(lambda: rig.checks)
    rig.job()
    held.set_result(None)
    await rig.turns()
    assert rig.health.problem == "bot_check" and rig.told == []


@pytest.mark.parametrize("answer", [None, OFFLINE, "blocked"])
async def test_blocked_songs_are_a_problem_whatever_the_check_says(rig, answer):
    await rig.start()
    rig.youtube.answer = answer
    rig.blocked_songs()
    await rig.turns()
    assert rig.checks == 1 and rig.told == ["youtube_alert"] and rig.health.problem == "blocked"
    text = rig.events[-1].message
    assert text.startswith("🚫") and "saat" in text and "kendiliğinden" in text
    assert "geçersiz" not in text

    rig.youtube.answer = None
    await rig.later(7 * HOUR)
    await rig.restart()
    await rig.later(25 * HOUR)
    assert rig.checks == 3 and rig.health.problem == "blocked"
    assert rig.told == ["youtube_alert"]  # no song was blocked since
    rig.job()
    assert rig.health.problem is None and rig.told == ["youtube_alert", "youtube_recovered"]


async def test_songs_that_are_still_blocked_on_the_next_day_are_told(rig):
    await rig.start()
    rig.blocked_songs()
    await rig.turns()
    rig.blocked_songs()
    assert rig.told == ["youtube_alert"]
    rig.now += 25 * HOUR
    rig.blocked_songs()
    assert rig.told == ["youtube_alert"] * 2


@pytest.mark.parametrize("problem", ["cookies", "bot_check"])
async def test_check_after_blocked_songs_knows_better(rig, problem):
    await rig.start()
    rig.youtube.answer = problem
    rig.blocked_songs()
    await rig.turns()
    assert rig.health.problem == problem and rig.told == ["youtube_alert"]
    assert rig.events[-1].data == {"reason": problem}
    rig.youtube.answer = None
    await rig.later(7 * HOUR)
    assert rig.health.problem is None and rig.told == ["youtube_alert", "youtube_recovered"]


async def test_new_file_does_not_unblock_the_songs(rig):
    await rig.start()
    rig.blocked_songs()
    await rig.turns()
    rig.write(LINE.format("newer"))
    await rig.turns(4)
    event = rig.events[-1]
    assert (event.kind, event.level) == ("cookies_changed", "warning")
    assert "çalışıyor" in event.message and "engell" in event.message
    assert rig.health.problem == "blocked"
    rig.job()
    assert rig.told == ["youtube_alert", "cookies_changed", "youtube_recovered"]


# --- The cookie file ---


async def test_new_cookie_file_is_used(rig):
    await rig.start()
    await rig.ran_into("cookies")
    rig.youtube.answer = None
    rig.write(LINE.format("SECRET"))
    await rig.turns(4)
    assert rig.youtube.calls == ["check", "renew", "check"]
    event = rig.events[-1]
    assert (event.kind, event.message) == ("cookies_changed", "🍪 Yeni çerez dosyası çalışıyor.")
    assert event.level == "info"
    assert rig.told == ["youtube_alert", "cookies_changed"] and rig.health.problem is None
    assert "SECRET" not in str(rig.events) and "SECRET" not in str(rig.meta.values)
    await rig.turns()
    assert len(rig.youtube.calls) == 3


@pytest.mark.parametrize("problem", ["cookies", "bot_check", "blocked"])
async def test_new_cookie_file_that_does_not_help(rig, problem):
    await rig.start()
    rig.youtube.answer = problem
    rig.write(LINE.format("newer"))
    await rig.turns(4)
    event = rig.events[-1]
    assert (event.kind, event.level) == ("cookies_changed", "warning")
    assert "çalışıyor" not in event.message and rig.health.problem == problem
    await rig.later(7 * HOUR)  # the message was as good as an alert
    assert rig.checks == 2 and rig.told == ["cookies_changed"]


async def test_file_still_being_uploaded_waits(rig, monkeypatch):
    sizes = [(10, 1), (10, 1), (20, 2), (30, 3), (30, 4), (40, 5), (40, 5)]
    seen = []

    def stamp(path):
        seen.append(sizes[min(len(seen), len(sizes) - 1)])
        rig.looks += 1
        rig.renewed_at = rig.renewed_at or (len(seen) if "renew" in rig.youtube.calls else None)
        return seen[-1]

    rig.renewed_at = None
    monkeypatch.setattr(health, "_stamp", stamp)
    await rig.start()
    await rig.turns(8)
    assert rig.renewed_at == len(sizes) + 1 and rig.youtube.calls == ["renew", "check"]


@pytest.mark.parametrize("problem", [None, "bot_check"])
async def test_empty_cookie_file_is_explained(rig, problem):
    await rig.start()
    rig.youtube.answer = problem
    rig.write("")
    await rig.turns(4)
    assert rig.youtube.calls == ["renew", "check"]
    event = rig.events[-1]
    assert (event.kind, event.level) == ("cookies_changed", "warning")
    assert "geçerli satır yok" in event.message and "çerezsiz" in event.message
    assert ("bot doğrulaması" in event.message) == (problem is not None)


@pytest.mark.parametrize("problem", [None, "bot_check"])
async def test_cookie_file_without_a_login_is_explained(rig, problem):
    await rig.start()
    await rig.ran_into("cookies")
    rig.youtube.answer, rig.youtube.login = problem, False
    rig.write(LINE.format("newer"))
    await rig.turns(4)
    event = rig.events[-1]
    assert (event.kind, event.level) == ("cookies_changed", "warning")
    assert "YouTube oturumu yok" in event.message and "oturum açıkken" in event.message
    assert ("bot doğrulaması" in event.message) == (problem is not None)
    assert rig.health.problem == problem
    if problem is None:
        for _ in range(2):
            await rig.later(25 * HOUR)
        assert rig.told == ["youtube_alert", "cookies_changed"]


@pytest.mark.parametrize("problem", [None, "bot_check"])
async def test_deleted_cookie_file_is_told(rig, problem):
    await rig.start()
    rig.youtube.answer = problem
    rig.path.unlink()
    await rig.turns(4)
    assert rig.youtube.calls == ["renew", "check"] and rig.told == ["cookies_changed"]
    assert "silinmiş" in rig.events[-1].message
    assert ("bot doğrulaması" in rig.events[-1].message) == (problem is not None)


async def test_first_cookie_file_is_used(rig):
    rig.path.unlink()
    await rig.start()
    assert rig.youtube.calls == []
    rig.write(LINE.format("x"))
    await rig.turns(4)
    assert rig.youtube.calls == ["renew", "check"] and "çalışıyor" in rig.events[-1].message


async def test_file_that_was_replaced_while_the_bot_was_off(rig):
    await rig.start()
    await rig.ran_into("cookies")
    await rig.end()
    rig.write(LINE.format("newer"))
    rig.youtube.answer = None
    await rig.start()
    await rig.turns(4)
    assert rig.told == ["youtube_alert", "cookies_changed"] and rig.health.problem is None


async def test_new_file_that_could_not_be_checked(rig):
    await rig.start()
    rig.youtube.answer = OFFLINE
    rig.write(LINE.format("newer"))
    await rig.turns(4)
    assert rig.told == ["cookies_changed"] and "deneyemedim" in rig.events[-1].message
    await rig.later(7 * HOUR)  # says nothing new
    rig.youtube.answer = "cookies"
    await rig.later(7 * HOUR)
    assert rig.checks == 3 and rig.told == ["cookies_changed"] * 2
    assert "çalışmıyor" in rig.events[-1].message


async def test_empty_file_that_could_not_be_checked(rig):
    await rig.start()
    rig.youtube.answer = OFFLINE
    rig.write("")
    await rig.turns(4)
    assert "geçerli satır yok" in rig.events[-1].message
    rig.youtube.answer = None
    await rig.later(25 * HOUR)
    assert rig.checks == 2 and rig.told == ["cookies_changed"]


# --- When something breaks ---


async def test_unexpected_errors_are_logged_and_it_goes_on(rig, caplog):
    await rig.start()
    rig.youtube.answer = RuntimeError("boom")
    await rig.later(25 * HOUR)
    assert rig.checks == 1 and caplog.text.count("Traceback") == 1 and "boom" in caplog.text
    await rig.ran_into("cookies")
    assert rig.told == ["youtube_alert"]


async def test_file_that_cannot_be_looked_at_does_not_stop_the_checks(rig, monkeypatch, caplog):
    await rig.start()

    def broken(path):
        rig.looks += 1
        raise PermissionError(13, "no")

    monkeypatch.setattr(health, "_stamp", broken)
    await rig.ran_into("blocked")
    assert rig.youtube.calls == ["check"] and caplog.text.count("Traceback") == 1


async def test_database_trouble_loses_no_alert(rig, caplog):
    rig.meta.error = sqlite3.OperationalError("disk I/O error")
    task = asyncio.create_task(rig.start())
    await until(lambda: "disk I/O error" in caplog.text)
    assert rig.checks == 0 and rig.meta.values == {}  # nobody knows when the last check was
    rig.meta.error = None
    await task
    rig.meta.error = sqlite3.OperationalError("disk I/O error")
    await rig.ran_into("cookies")
    assert rig.told == ["youtube_alert"]
    rig.meta.error = None
    await rig.turns()
    assert json.loads(rig.meta.values[health.KEY])["problem"] == "cookies"
    assert not [r for r in caplog.records if r.name.startswith("asyncio")]


@pytest.mark.parametrize("stored", ["nonsense", "[]", "{}", '{"checked": "x", "file": 5}'])
async def test_stored_nonsense_is_like_the_first_start(rig, stored, caplog):
    rig.meta.values[health.KEY] = stored
    await rig.start()
    assert rig.checks == 0 and rig.health.problem is None
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    await rig.later(6 * MINUTE)
    assert rig.checks == 1


# --- In Discord ---


class ToldRig(DiscordRig):
    def __init__(self):
        super().__init__()
        self.chosen = FakeTextChannel(90, self.guild, "uyarılar")

    def news(self, kind="youtube_alert", text="🍪 uyarı", **data):
        self.bus.emit(kind, text, **data)

    def posted(self, channel):
        return [message.shown["content"] for message in channel.messages]


@pytest.fixture
async def discord(monkeypatch):
    monkeypatch.setattr(notices, "RETRY_SECONDS", 0.01)
    rig = ToldRig()
    await rig.cog.cog_load()
    yield rig
    await rig.close()


async def test_alert_mentions_the_chosen_user(discord, make_rig):
    await discord.configure("alerts", channel=discord.chosen, user=discord.veli)
    rig = make_rig(discord.bus)
    rig.write(LINE.format("x"))
    await rig.start()
    await rig.fails_with("bot_check")
    rig.job()
    await settle()
    rig.write(LINE.format("newer"))
    await rig.turns(4)
    await rig.end()
    alert, recovered, changed = discord.chosen.messages
    assert alert.shown["content"].startswith("<@7> 🤖")
    assert alert.shown["allowed_mentions"].to_dict() == {"parse": [], "users": [7]}
    assert recovered.shown["content"].startswith("✅")
    assert changed.shown["content"].startswith("🍪")
    for message in (recovered, changed):
        assert message.shown["allowed_mentions"].to_dict() == {"parse": []}


async def test_every_guild_is_told(discord):
    other = FakeTextChannel(6)
    discord.bot.guilds.append(SimpleNamespace(id=6))
    discord.cog.notices.use(GUILD, discord.text)
    discord.cog.notices.use(6, other)
    for number, kind in enumerate(notices.YOUTUBE_KINDS):
        discord.news(kind, str(number))
        await settle()
    assert discord.posted(discord.text) == discord.posted(other) == ["0", "1", "2"]


async def test_alert_waits_for_the_first_command(discord, caplog):
    discord.news()
    await settle()
    assert discord.of_kind("notice_not_sent") == []
    await discord.run("queue")
    assert discord.posted(discord.text) == ["🍪 uyarı"]
    await discord.run("queue")
    assert len(discord.text.messages) == 1


async def test_alert_that_waits_is_posted_once_a_channel_is_chosen(discord):
    discord.news()
    await settle()
    await discord.configure("alerts", channel=discord.chosen)
    assert discord.posted(discord.chosen) == ["🍪 uyarı"]
    await discord.run("queue")
    assert discord.text.messages == []


async def test_alert_that_was_refused_waits_too(discord):
    await discord.configure("alerts", channel=discord.chosen)
    discord.chosen.errors["send"] = forbidden()
    discord.news()
    await settle()
    assert discord.chosen.requests == ["send"]
    await discord.run("queue")
    assert discord.posted(discord.text) == ["🍪 uyarı"]


async def test_alert_outlasts_a_long_outage(discord, monkeypatch):
    monkeypatch.setattr(notices, "RETRY_LIMIT", 0.03)
    discord.cog.notices.use(GUILD, discord.text)
    discord.text.errors["send"] = OSError("no network")
    discord.news()
    await asyncio.sleep(0.1)
    discord.text.errors.clear()
    assert discord.text.messages == []
    await discord.run("queue")
    assert discord.posted(discord.text) == ["🍪 uyarı"]


@pytest.mark.parametrize("why", ["no place", "no network"])
async def test_problem_that_was_solved_before_anybody_saw_the_alert(discord, why):
    if why == "no network":
        discord.cog.notices.use(GUILD, discord.text)
        discord.text.errors["send"] = OSError("no network")
    discord.news()
    await settle()
    discord.news("youtube_recovered", "✅ çözüldü")
    await settle()
    discord.text.errors.clear()
    await asyncio.sleep(0.03)
    await discord.run("queue")
    assert discord.text.messages == []


async def test_alert_that_nobody_takes_is_one_warning(discord, caplog):
    discord.text.errors["send"] = forbidden()
    for _ in range(2):
        discord.news()
        for _ in range(3):
            await discord.run("queue")
    assert discord.text.requests == ["send"] * 6
    assert [r.levelno for r in caplog.records] == [logging.WARNING] * 2
    caplog.clear()
    discord.text.errors["send"] = OSError("no network")
    await discord.run("queue")
    assert caplog.records == []


async def test_alert_that_is_being_sent_does_not_come_back_after_its_end(discord):
    """It fails only after the news that came later were posted."""
    discord.cog.notices.use(GUILD, discord.text)
    held, send = asyncio.get_running_loop().create_future(), discord.text.send

    async def slow(content, **options):
        if content == "🍪 uyarı":
            await held
        return await send(content, **options)

    discord.text.send = slow
    discord.news()
    await settle()
    await asyncio.sleep(0.02)  # the clock of Windows is coarse
    discord.news("cookies_changed", "🍪 çalışıyor")
    await settle()
    held.set_exception(OSError("no network"))
    await asyncio.sleep(0.05)
    await discord.run("queue")
    assert discord.posted(discord.text) == ["🍪 çalışıyor"]


async def test_waiting_alert_and_another_notice_do_not_replace_each_other(discord):
    discord.cog.notices.use(GUILD, discord.text)
    await discord.configure("alerts", channel=discord.chosen)
    discord.chosen.errors["send"] = discord.text.errors["send"] = OSError("no network")
    discord.news()
    await settle()
    discord.cog.notices.post(GUILD, "💾 disk dolu", setting="alert_channel")
    await settle()
    discord.news(text="🍪 yeni uyarı")  # this one does
    await settle()
    discord.chosen.errors.clear()
    await until(lambda: len(discord.chosen.messages) == 2)
    assert sorted(discord.posted(discord.chosen)) == sorted(["💾 disk dolu", "🍪 yeni uyarı"])


async def test_settings_show_tells_about_youtube(discord):
    async def line():
        inter = await discord.configure("show")
        return inter.last["embed"].description.splitlines()[-1]

    assert await line() == "**YouTube:** bilinen bir sorun yok"
    discord.health.problem, discord.health.since = "cookies", 1_800_000_000.7
    assert await line() == "**YouTube:** 🍪 çerezler geçersiz (<t:1800000000:R>)"
    for problem in ("bot_check", "blocked"):
        discord.health.problem = problem
        assert "<t:1800000000:R>" in await line()
