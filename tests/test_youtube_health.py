"""Watching over the access to YouTube, and telling Discord about it."""

import asyncio
import json
import logging
import os
import sqlite3
import threading
from types import SimpleNamespace

import pytest
from discord_fakes import FakeTextChannel, forbidden
from discord_rig import GUILD, DiscordRig, until
from fakes import settle

from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.discord_ui import notices
from eca_bot.youtube import cookie_file, health
from eca_bot.youtube.client import Access
from eca_bot.youtube.errors import YouTubeError
from eca_bot.youtube.health import Health

MINUTE, HOUR = 60, 3600
# Of an account. The value is in the place of {}.
LINE = "".join(
    f".youtube.com\tTRUE\t/\tTRUE\t4000000000\t{name}\t{{}}\n" for name in ("LOGIN_INFO", "SAPISID")
).replace("SAPISID\t{}", "SAPISID\tx")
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
        self.events = []
        self.posts = bus is None  # in the place of Notices; with a bus these are real
        self.listen_to(bus or EventBus())
        self.youtube = FakeYouTube()
        self.meta = MemoryMeta()
        self.path = folder / "cookies.txt"
        self.now = 1_000_000.0
        self.looks = 0
        self.songs = 0
        self.task = None

    def listen_to(self, bus):
        self.bus = bus
        bus.subscribe(self._on_event)

    def _on_event(self, event):
        if event.kind == "youtube_news_posted":
            return
        self.events.append(event)
        if self.posts and event.kind in notices.YOUTUBE_KINDS and event.data.get("told", True):
            data = {"about": event.kind, "reason": event.data["reason"]}
            self.bus.emit("youtube_news_posted", "x", **data)

    def write(self, text):
        self.path.write_text(text, "utf-8")

    async def start(self):
        """Like the start of the bot."""
        await self.load()
        await self.connect()

    async def load(self):
        """What the bot does before it is connected to Discord."""
        self.health = Health(self.youtube, self.bus, self.meta, self.path, clock=lambda: self.now)
        await self.health.load()

    async def connect(self):
        self.task = asyncio.create_task(self.health.run())
        await self.turns()

    async def upload(self, text):
        """Returns the text for the uploader, and whether the file was accepted."""
        try:
            return await self.health.replace_cookies(text), True
        except UserError as error:
            return str(error), False

    @property
    def files(self):
        """The cookie file and what is beside it."""
        return {file.name: file.read_text("utf-8") for file in self.path.parent.iterdir()}

    async def end(self):
        if self.task is not None:
            assert not self.task.done()
            self.task.cancel()
            await asyncio.wait([self.task])
            self.task = None

    async def restart(self, bus=None):
        await self.end()
        self.listen_to(bus or EventBus())  # the old Health still listens to the other
        await self.start()

    async def turns(self, count=3):
        """Until it has looked at everything again."""
        until_then = self.looks + count
        async with asyncio.timeout(3):
            while self.looks < until_then:
                await asyncio.sleep(0)  # a real pause takes 15 ms on Windows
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

    def job(self, kind=None, youtube=True, song=None):
        """A resolve job ends, for another song each time if `song` does not say which."""
        self.songs += 1
        if kind is None:
            data, what = {}, "finished"
        else:
            song = f"yt:{song or self.songs}" if youtube else None
            data, what = {"kind": kind, "song": song}, "failed"
        self.bus.emit(f"youtube_job_{what}", "x", name="resolve", youtube=youtube, **data)

    def suspect(self, reason="bot_check"):
        self.bus.emit("youtube_auth_problem", "x", reason=reason)

    @property
    def checks(self):
        return self.youtube.calls.count("check")

    @property
    def told(self):
        return [event.kind for event in self.events if event.kind in notices.YOUTUBE_KINDS]

    @property
    def stored(self):
        return json.loads(self.meta.values[health.KEY])


@pytest.fixture
def make_rig(tmp_path, monkeypatch):
    rigs, stamp = [], cookie_file.stamp

    def make(bus=None):
        rig = HealthRig(tmp_path, bus)

        def counted(path):
            rig.looks += 1
            return stamp(path)

        monkeypatch.setattr(cookie_file, "stamp", counted)
        rigs.append(rig)
        return rig

    monkeypatch.setattr(health, "LOOK_SECONDS", 0)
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


async def test_file_of_the_first_start_is_unproven_until_a_check_had_a_result(rig):
    await rig.load()
    assert rig.health.cookies_state == "unproven"
    await rig.connect()
    rig.youtube.answer = OFFLINE
    await rig.later(6 * MINUTE)
    await rig.restart()
    assert rig.checks == 1 and rig.health.cookies_state == "unproven"
    rig.youtube.answer = None
    await rig.later(25 * HOUR)
    assert rig.health.cookies_state == "usable"
    await rig.restart()
    assert rig.health.cookies_state == "usable"


async def test_state_of_the_cookie_file(rig):
    rig.path.unlink()
    await rig.start()
    assert rig.health.cookies_state == "missing"
    for text, state in (("x", "useless"), (NO_LOGIN, "no login")):
        rig.write(text)
        await rig.turns()
        assert rig.health.cookies_state == state
    rig.youtube.answer = OFFLINE
    await rig.upload(NEW)
    assert rig.health.cookies_state == "unproven"
    rig.youtube.answer = "cookies"  # that is for `problem` to tell
    await rig.later(7 * HOUR)
    assert (rig.health.cookies_state, rig.health.problem) == ("usable", "cookies")


@pytest.mark.parametrize("problem", ["blocked", "bot_check"])
@pytest.mark.parametrize("way", ["first check", "upload", "new file"])
async def test_song_that_plays_after_a_block_proves_no_cookies(rig, problem, way):
    """Those checks found nothing out about the file, and songs also play without one."""
    await rig.start()
    if way != "first check":
        await rig.later(6 * MINUTE)
        assert rig.health.cookies_state == "usable"
    rig.youtube.answer = problem
    if way == "upload":
        assert (await rig.upload(NEW))[1]
    elif way == "new file":
        rig.write(NEW)
        await rig.turns()
    else:
        await rig.later(6 * MINUTE)
    assert (rig.health.problem, rig.health.cookies_state) == (problem, "unproven")
    rig.job()
    assert (rig.health.problem, rig.health.cookies_state) == (None, "unproven")
    await rig.restart()
    assert rig.health.cookies_state == "unproven"
    rig.youtube.answer = None
    await rig.later(25 * HOUR)
    assert rig.health.cookies_state == "usable"


async def test_block_does_not_make_a_proven_file_unproven(rig):
    await rig.start()
    await rig.later(6 * MINUTE)
    await rig.fails_with("blocked")
    rig.job()
    assert (rig.health.problem, rig.health.cookies_state) == (None, "usable")


@pytest.mark.parametrize("problem", ["blocked", "bot_check"])
async def test_file_that_was_refused_stays_bad_after_a_block(rig, problem):
    """A block says nothing about the file, and songs also play without one."""
    await rig.start()
    await rig.fails_with("cookies")
    rig.youtube.answer = problem
    await rig.later(7 * HOUR)
    assert rig.checks == 2 and rig.health.problem == "cookies"
    rig.job()
    await rig.restart()
    assert rig.health.problem == "cookies" and rig.told == ["youtube_alert"]
    rig.youtube.answer = None
    await rig.later(7 * HOUR)
    assert (rig.health.problem, rig.health.cookies_state) == (None, "usable")
    assert rig.told == ["youtube_alert", "youtube_recovered"]


@pytest.mark.parametrize("problem", ["blocked", "bot_check"])
async def test_bot_does_not_go_back_to_a_refused_file_after_a_block(rig, problem):
    rig.write(OLD)
    await rig.start()
    await rig.fails_with("cookies")
    rig.youtube.answer = problem
    await rig.later(7 * HOUR)
    rig.job()
    rig.youtube.answer = "cookies"
    text, accepted = await rig.upload(NEW)
    assert accepted and "bu çerezleri de geçersiz" in text
    assert rig.files == {"cookies.txt": NEW} and rig.health.problem == "cookies"


@pytest.mark.parametrize("problem", ["blocked", "bot_check"])
async def test_block_of_a_new_file_is_not_blamed_on_the_refused_one(rig, problem):
    await rig.start()
    await rig.fails_with("cookies")
    rig.youtube.answer = problem
    assert (await rig.upload(NEW))[1]
    assert (rig.health.problem, rig.health.cookies_state) == (problem, "unproven")


async def test_unproven_file_is_checked_again_soon(rig):
    await rig.start()
    await rig.later(6 * MINUTE)
    rig.youtube.answer = "blocked"
    await rig.upload(NEW)
    rig.job()  # so there is no problem that would be a reason
    checks, rig.youtube.answer = rig.checks, None
    await rig.later(5 * HOUR)
    assert rig.checks == checks
    await rig.later(2 * HOUR)
    assert rig.checks == checks + 1 and rig.health.cookies_state == "usable"
    await rig.later(23 * HOUR)
    assert rig.checks == checks + 1


async def test_first_check_is_some_minutes_after_the_start(rig):
    await rig.start()
    await rig.later(4 * MINUTE)
    await rig.restart()
    assert rig.checks == 0
    await rig.later(2 * MINUTE)
    assert rig.checks == 1


async def test_file_that_was_taken_back_stays_proven(rig):
    await rig.start()
    await rig.later(6 * MINUTE)
    rig.youtube.answer = "cookies"
    assert not (await rig.upload(NEW))[1]
    assert rig.health.cookies_state == "usable"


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


async def test_one_blocked_song_is_not_suspicious(rig):
    """Looking it up, preparing it, its turn, another try and saving it are a job each."""
    await rig.start()
    for song in "aaaabab":
        rig.job("blocked", song=song)
    await rig.turns()
    assert rig.checks == 0 and rig.told == [] and rig.health.problem is None
    rig.job("blocked", song="c")
    await rig.turns()
    assert rig.checks == 1 and rig.told == ["youtube_alert"]


async def test_blocked_songs_are_counted_over_a_restart(rig):
    await rig.start()
    rig.job("blocked", song="a")
    rig.job("blocked", song="b")
    await rig.restart()
    rig.job("blocked", song="a")
    await rig.turns()
    assert rig.checks == 0
    rig.job("blocked", song="c")
    await rig.turns()
    assert rig.checks == 1


@pytest.mark.parametrize("count", [None, 2, "2", [1, 2]])
async def test_stored_state_without_the_blocked_songs_is_read(rig, count, caplog):
    """As older versions made it, or with something else in that place."""
    await rig.start()
    await rig.ran_into("cookies")
    await rig.end()
    stored = rig.stored
    del stored["blocked_songs"]
    if count is not None:
        stored["blocked_songs"] = count
    rig.meta.values[health.KEY] = json.dumps(stored)
    await rig.start()
    assert rig.health.problem == "cookies" and caplog.records == []
    rig.job("blocked", song="a")
    await rig.end()
    assert rig.stored["blocked_songs"] == ["yt:a"]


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
        "🍪 YouTube çerezleri geçersiz. "
        "Panelde Ayarlar → YouTube çerezi bölümünden yeni `cookies.txt` yükle."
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


def test_all_news_name_the_panel():
    news = [*health._ALERTS.values(), health._BOT_CHECK_WITHOUT_COOKIES]
    news += [
        health._NOT_USABLE[condition] for condition in (cookie_file.NO_LOGIN, cookie_file.USELESS)
    ]
    news += [health._NEW_FILE[problem] for problem in ("cookies", "bot_check")]
    for text in news:
        assert "anelde Ayarlar → YouTube çerezi bölümünden" in text and "Coolify" not in text


NO_LOGIN = LINE.format("x").replace("LOGIN_INFO", "PREF")


@pytest.mark.parametrize("content", [None, "", NO_LOGIN, LINE.format("x")])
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
    assert "bot doğrulaması" in text and "`cookies.txt`" in text and "geçersiz" not in text
    assert ("çerez yok" in text) == (content != LINE.format("x"))
    assert rig.health.text == text
    await rig.restart()
    assert rig.health.text == text


@pytest.mark.parametrize("content", ["", LINE.format("x")])
async def test_panel_and_alert_agree_without_a_result(rig, content):
    """The alert comes from the songs, as the check found nothing out."""
    rig.write(content)
    await rig.start()
    await rig.ran_into("bot_check")
    assert rig.told == []
    rig.youtube.answer = OFFLINE
    rig.suspect("bot_check")
    await rig.later(11 * MINUTE)
    assert rig.told == ["youtube_alert"] and rig.events[-1].message == rig.health.text
    assert ("çerez yok" in rig.health.text) == (not content)


async def test_what_the_panel_shows(rig):
    rig.path.unlink()
    await rig.start()
    assert (rig.health.text, rig.health.cookies_changed_at) == (None, None)
    await rig.ran_into("bot_check")
    assert "kullanabileceğim çerez yok" in rig.health.text

    rig.write(LINE.format("x"))
    await rig.turns(4)
    assert rig.health.cookies_changed_at == pytest.approx(rig.path.stat().st_mtime)
    assert "bot doğrulaması istiyor, şarkılar" in rig.health.text
    rig.youtube.answer = None
    await rig.later(7 * HOUR)
    assert rig.health.text is None
    await rig.end()
    assert rig.health.cookies_changed_at is None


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
    assert rig.events[-2].data == {"reason": problem, "told": True}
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
    await rig.later(7 * HOUR)  # nothing says that songs play again
    assert rig.health.problem == "blocked" and rig.told == ["youtube_alert"] * 2
    assert rig.events[-1].data == {"reason": "blocked"}
    rig.job()
    assert rig.health.problem is None and rig.told[2:] == ["youtube_recovered"]


@pytest.mark.parametrize("problem", ["cookies", "bot_check"])
async def test_songs_that_are_blocked_beside_a_known_problem(rig, problem):
    await rig.start()
    await rig.fails_with(problem)
    rig.blocked_songs()
    await rig.later(11 * MINUTE)
    assert rig.checks == 1 and rig.health.problem == problem  # which explains it
    await rig.restart()
    rig.youtube.answer = None
    await rig.later(7 * HOUR)
    assert rig.health.problem == "blocked" and rig.told == ["youtube_alert"] * 2


async def test_song_that_plays_beside_bad_cookies_ends_the_block(rig):
    await rig.start()
    await rig.ran_into("cookies")
    rig.blocked_songs()
    rig.job()
    assert rig.health.problem == "cookies" and rig.told == ["youtube_alert"]
    rig.youtube.answer = None
    await rig.later(7 * HOUR)
    assert rig.health.problem is None and rig.told == ["youtube_alert", "youtube_recovered"]


async def test_new_file_for_bad_cookies_does_not_unblock_the_songs(rig):
    await rig.start()
    await rig.ran_into("cookies")
    for _ in range(4):
        rig.blocked_songs()
    rig.youtube.answer = None
    rig.write(LINE.format("newer"))
    await rig.turns(4)
    assert "çalışıyor" in rig.events[-1].message and "engelleniyordu" in rig.events[-1].message
    assert rig.health.problem == "blocked"


async def test_suspicion_outlasts_checks_without_a_result(rig):
    await rig.start()
    rig.suspect("cookies")
    for answer in (OFFLINE, RuntimeError("boom")):
        rig.youtube.answer = answer
        await rig.later(11 * MINUTE)
    assert rig.checks == 2 and rig.told == []
    await rig.restart()
    rig.youtube.answer = "cookies"
    await rig.later(21 * MINUTE)
    assert rig.checks == 3 and rig.told == ["youtube_alert"]


async def test_suspicion_costs_few_requests_during_an_outage(rig):
    await rig.start()
    rig.youtube.answer = OFFLINE
    rig.suspect("cookies")
    checked = []
    for minutes in range(0, 24 * 60, 10):
        before = rig.checks
        await rig.later(10 * MINUTE)
        checked += [minutes] * (rig.checks - before)
    pauses = [later - earlier for earlier, later in zip(checked, checked[1:], strict=False)]
    assert pauses[:6] == [10, 20, 40, 80, 160, 320] and set(pauses[6:]) == {360}


async def test_new_kind_of_trouble_is_checked_soon_after_an_outage(rig):
    await rig.start()
    rig.youtube.answer = OFFLINE
    rig.suspect("cookies")
    for _ in range(6):
        await rig.later(6 * HOUR)
    checks, rig.youtube.answer = rig.checks, "bot_check"
    rig.suspect("bot_check")  # so YouTube can be reached again
    await rig.later(11 * MINUTE)
    assert rig.checks == checks + 1 and rig.told == ["youtube_alert"]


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


async def test_good_new_file_that_goes_bad_is_a_new_problem(rig):
    await rig.start()
    await rig.ran_into("cookies")
    rig.youtube.answer = None
    rig.write(LINE.format("newer"))
    await rig.turns(4)
    rig.youtube.answer = "cookies"
    rig.suspect("cookies")
    await rig.later(HOUR)
    assert rig.told == ["youtube_alert", "cookies_changed", "youtube_alert"]


@pytest.mark.parametrize("content", [None, "", LINE.format("newer")])
async def test_bad_cookies_that_are_gone_hide_nothing(rig, content):
    """Also if nobody could check what is there instead."""
    await rig.start()
    await rig.ran_into("cookies")
    rig.youtube.answer = OFFLINE
    if content is None:
        rig.path.unlink()
    else:
        rig.write(content)
    await rig.turns(4)
    assert rig.checks == 2 and rig.told == ["youtube_alert", "cookies_changed"]
    assert rig.health.problem is None  # nothing is known about the new file
    rig.youtube.answer = "bot_check"
    rig.suspect("bot_check")
    await rig.later(11 * MINUTE)
    assert rig.checks == 3 and rig.health.problem == "bot_check" and len(rig.told) == 3


@pytest.mark.parametrize(
    ("answer", "text"),
    [("cookies", "çalışmıyor"), ("bot_check", "çalışmıyor"), (None, "çalışıyor")],
)
async def test_song_that_plays_while_a_new_file_is_checked_is_no_end(rig, answer, text):
    await rig.start()
    await rig.fails_with("bot_check")
    held = rig.youtube.hold = asyncio.get_running_loop().create_future()
    rig.youtube.answer = answer
    rig.write(LINE.format("newer"))
    await until(lambda: rig.checks == 2)
    rig.job()
    assert rig.told == ["youtube_alert"]  # the check tells it
    held.set_result(None)
    await rig.turns()
    assert rig.told == ["youtube_alert", "cookies_changed"] and text in rig.events[-1].message
    assert rig.health.problem == answer


async def test_new_file_that_nobody_has_tried_is_not_called_invalid(rig):
    await rig.start()
    await rig.ran_into("cookies")
    rig.youtube.answer = OFFLINE
    rig.write(LINE.format("newer"))
    await rig.turns(4)
    rig.blocked_songs()
    await rig.later(11 * MINUTE)
    assert rig.checks == 3 and rig.health.problem == "blocked"
    assert rig.told == ["youtube_alert", "cookies_changed", "youtube_alert"]
    assert rig.events[-1].data == {"reason": "blocked"}


@pytest.mark.parametrize("answer", [None, OFFLINE])
async def test_deleted_bad_cookies_do_not_hide_blocked_songs(rig, answer):
    await rig.start()
    await rig.ran_into("cookies")
    rig.blocked_songs()
    rig.youtube.answer = answer
    rig.path.unlink()
    await rig.turns(4)
    text = rig.events[-1].message
    assert "silinmiş" in text and "engelliyor" in text and rig.health.problem == "blocked"
    rig.job()
    assert rig.told == ["youtube_alert", "cookies_changed", "youtube_recovered"]


async def test_check_without_a_result_makes_no_alert_of_what_no_song_ran_into(rig):
    await rig.start()
    await rig.ran_into("bot_check")
    rig.youtube.answer = OFFLINE
    rig.suspect("cookies")
    await rig.later(11 * MINUTE)
    assert rig.checks == 2 and rig.told == []


async def test_file_still_being_uploaded_waits(rig, monkeypatch):
    sizes = [(10, 1), (10, 1), (20, 2), (30, 3), (30, 4), (40, 5), (40, 5)]
    seen = []

    def stamp(path):
        seen.append(sizes[min(len(seen), len(sizes) - 1)])
        rig.looks += 1
        rig.renewed_at = rig.renewed_at or (len(seen) if "renew" in rig.youtube.calls else None)
        return seen[-1]

    rig.renewed_at = None
    monkeypatch.setattr(cookie_file, "stamp", stamp)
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


# --- Before the first connection to Discord ---


async def test_state_is_known_before_the_connection(rig):
    await rig.start()
    await rig.ran_into("cookies")
    since = rig.health.since
    await rig.end()
    await rig.load()
    assert (rig.health.problem, rig.health.since) == ("cookies", since)
    assert "geçersiz" in rig.health.text
    assert rig.health.cookies_changed_at == pytest.approx(rig.path.stat().st_mtime)
    rig.now += 25 * HOUR
    rig.suspect("bot_check")
    await settle()
    assert rig.checks == 1 and rig.told == ["youtube_alert"]
    await rig.connect()
    assert rig.checks == 2


@pytest.mark.parametrize("there", [True, False])
async def test_file_that_changed_while_the_bot_was_off_is_shown_at_once(rig, there):
    if there:
        rig.path.unlink()
    await rig.start()
    await rig.end()
    rig.write(LINE.format("new")) if there else rig.path.unlink()
    await rig.load()
    assert (rig.health.cookies_changed_at is not None) == there
    await settle()
    assert rig.youtube.calls == []
    await rig.connect()
    await rig.turns(4)
    assert rig.youtube.calls == ["renew", "check"] and rig.told == ["cookies_changed"]


async def test_first_check_comes_some_minutes_after_the_first_connection(rig):
    await rig.load()
    rig.now += HOUR
    await rig.connect()
    await rig.later(4 * MINUTE)
    assert rig.checks == 0
    await rig.later(2 * MINUTE)
    assert rig.checks == 1


async def test_news_wait_for_the_connection(rig):
    rig.posts = False
    await rig.start()
    await rig.ran_into("cookies")
    await rig.end()
    await rig.load()
    assert rig.told == ["youtube_alert"]
    await rig.connect()
    assert rig.told == ["youtube_alert"] * 2


async def test_state_that_cannot_be_loaded_is_loaded_later(rig, caplog):
    rig.meta.error = sqlite3.OperationalError("disk I/O error")
    await rig.load()
    assert "disk I/O error" in caplog.text and rig.health.cookies_changed_at is None
    text, accepted = await rig.upload(LINE.format("new"))
    assert accepted and "deneyemedim" in text and rig.youtube.calls == ["renew"]
    assert rig.files == {"cookies.txt": LINE.format("new")}
    rig.meta.error = None
    await rig.connect()
    assert rig.health.cookies_changed_at is not None


# --- Uploads ---


OLD, NEW = LINE.format("old"), LINE.format("GIZLI123")


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("", "geçerli çerez satırı yok"),
        ("<!doctype html><title>GIZLI123</title>", "geçerli çerez satırı yok"),
        ('[{"name": "SAPISID", "value": "GIZLI123"}]', "geçerli çerez satırı yok"),
        (NEW.replace("LOGIN_INFO", "PREF"), "YouTube oturumu yok"),
        (NEW.replace("youtube", "google"), "YouTube oturumu yok"),
        (NEW.replace("4000000000", "1000000000"), "YouTube oturumu yok"),
    ],
)
async def test_bad_file_leaves_the_old_one(rig, content, reason, caplog):
    await rig.start()
    before = rig.path.read_bytes(), rig.path.stat().st_mtime_ns
    text, accepted = await rig.upload(content)
    assert not accepted and reason in text
    await rig.turns()
    assert (rig.path.read_bytes(), rig.path.stat().st_mtime_ns) == before
    assert list(rig.files) == ["cookies.txt"] and rig.youtube.calls == [] and rig.events == []
    assert "GIZLI123" not in text + caplog.text


async def test_refused_cookies_are_taken_back(rig, caplog):
    caplog.set_level(logging.DEBUG)
    await rig.start()
    changed_at, stored = rig.health.cookies_changed_at, rig.stored
    rig.youtube.answer = "cookies"
    assert await rig.upload(NEW) == (
        "🍪 Bu çerezleri YouTube geçersiz sayıyor, eskisini kullanmaya devam ediyorum.",
        False,
    )
    assert rig.files == {"cookies.txt": OLD}
    assert rig.youtube.calls == ["renew", "check", "renew"]
    await rig.turns(4)
    assert len(rig.youtube.calls) == 3 and rig.events == [] and rig.health.problem is None
    assert rig.health.cookies_changed_at == changed_at
    assert rig.stored == stored | {"checked": rig.now}
    assert "GIZLI123" not in caplog.text


async def test_refused_cookies_change_nothing_that_was_known(rig):
    await rig.start()
    await rig.fails_with("bot_check")
    since, events = rig.health.since, len(rig.events)
    held = rig.youtube.hold = asyncio.get_running_loop().create_future()
    rig.youtube.answer = "cookies"
    upload = asyncio.create_task(rig.upload(NEW))
    await until(lambda: rig.checks == 2)
    rig.suspect("cookies")  # a song that ran into the new ones
    held.set_result(None)
    assert not (await upload)[1]
    await rig.later(11 * MINUTE)
    assert (rig.health.problem, rig.health.since) == ("bot_check", since)
    assert rig.checks == 2 and rig.told == ["youtube_alert"]
    assert len(rig.events) == events + 1  # the suspicion


@pytest.mark.parametrize("old", [None, "", OLD])
async def test_refused_cookies_stay_if_there_are_no_better_ones(rig, old):
    if old is None:
        rig.path.unlink()
    else:
        rig.write(old)
    await rig.start()
    if old:
        await rig.ran_into("cookies")
    rig.youtube.answer = "cookies"
    text, accepted = await rig.upload(NEW)
    assert accepted and "geçersiz sayıyor" in text and "eskisini" not in text
    assert rig.files == {"cookies.txt": NEW} and rig.health.problem == "cookies"
    assert rig.told[-1] == "cookies_changed" and rig.events[-1].message == text


async def test_working_cookies_are_used_at_once(rig):
    await rig.start()
    await rig.ran_into("cookies")
    rig.youtube.answer = None
    assert await rig.upload(NEW) == ("🍪 Yeni çerez dosyası çalışıyor.", True)
    assert rig.files == {"cookies.txt": NEW}
    assert rig.youtube.calls == ["check", "renew", "check"]
    assert rig.told == ["youtube_alert", "youtube_recovered"]
    assert rig.health.problem is None
    assert rig.health.cookies_changed_at == pytest.approx(rig.path.stat().st_mtime)
    await rig.turns(4)
    assert len(rig.youtube.calls) == 3 and len(rig.told) == 2
    assert "GIZLI123" not in str(rig.events) + str(rig.meta.values)
    rig.youtube.answer = "cookies"  # these too, on the same day
    rig.suspect("cookies")
    await rig.later(HOUR)
    assert rig.told[2:] == ["youtube_alert"]


async def test_good_upload_without_a_problem_is_told_too(rig):
    await rig.start()
    text, _ = await rig.upload(NEW)
    assert rig.told == ["cookies_changed"] and rig.events[-1].message == text


async def test_good_upload_does_not_unblock_the_songs(rig):
    await rig.start()
    rig.blocked_songs()
    await rig.turns()
    text, accepted = await rig.upload(NEW)
    assert accepted and "çalışıyor" in text and "engelleniyordu" in text
    assert rig.health.problem == "blocked"
    assert rig.told == ["youtube_alert", "cookies_changed"]


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ("blocked", "engelliyor"),
        ("bot_check", "bot doğrulaması"),
        (OFFLINE, "deneyemedim"),
        (RuntimeError("boom"), "deneyemedim"),
    ],
)
@pytest.mark.parametrize("old", [None, "", NO_LOGIN, OLD])
async def test_block_does_not_take_cookies_back(rig, answer, said, old):
    if old is None:
        rig.path.unlink()
    else:
        rig.write(old)
    await rig.start()
    rig.youtube.answer = answer
    text, accepted = await rig.upload(NEW)
    assert accepted and said in text and rig.files == {"cookies.txt": NEW}
    assert rig.told == ["cookies_changed"] and rig.events[-1].message == text
    assert rig.events[-1].data["file"] == "usable"
    assert "çerez yok" not in (rig.health.text or "")
    await rig.turns()
    assert rig.stored["untested"] == ("deneyemedim" in said)
    rig.youtube.answer = None
    await rig.later(5 * HOUR)
    assert rig.youtube.calls == ["renew", "check"]
    await rig.later(2 * HOUR)
    assert rig.checks == 2


async def test_upload_without_a_result_beside_a_known_bot_check(rig):
    rig.path.unlink()
    await rig.start()
    await rig.fails_with("bot_check")
    assert "çerez yok" in rig.health.text
    rig.youtube.answer = OFFLINE
    assert (await rig.upload(NEW))[1]
    assert rig.health.problem == "bot_check" and "çerez yok" not in rig.health.text


async def test_cookies_that_nobody_could_try_are_not_called_invalid(rig):
    await rig.start()
    await rig.ran_into("cookies")
    rig.youtube.answer = OFFLINE
    assert (await rig.upload(NEW))[1]
    assert rig.health.problem is None and rig.stored["untested"]


async def test_upload_before_the_connection(rig):
    await rig.load()
    text, accepted = await rig.upload(NEW)
    assert accepted and "çalışıyor" in text and rig.told == []
    assert rig.youtube.calls == ["renew", "check"]
    await rig.load()  # the bot was restarted before Discord could be reached
    await rig.connect()
    assert rig.told == ["cookies_changed"] and rig.events[-1].message == text
    await rig.later(6 * MINUTE)
    assert rig.checks == 1


async def test_upload_before_the_connection_that_cannot_be_tried(rig):
    await rig.load()
    rig.youtube.answer = OFFLINE
    text, accepted = await rig.upload(NEW)
    assert accepted and "deneyemedim" in text and "6 saat" not in text
    assert rig.files == {"cookies.txt": NEW}
    await rig.connect()
    assert rig.checks == 1 and rig.told == ["cookies_changed"]
    rig.youtube.answer = "cookies"
    await rig.later(7 * HOUR)
    assert rig.checks == 2 and rig.health.problem == "cookies"


async def test_uploads_wait_for_each_other_and_for_a_check(rig):
    await rig.start()
    held = rig.youtube.hold = asyncio.get_running_loop().create_future()
    rig.now += 25 * HOUR
    await until(lambda: rig.checks == 1)
    uploads = [asyncio.create_task(rig.upload(LINE.format(name))) for name in ("a", "b")]
    await settle()
    assert rig.files == {"cookies.txt": OLD} and rig.youtube.calls == ["check"]
    held.set_result(None)
    assert all(accepted for _, accepted in await asyncio.gather(*uploads))
    await rig.turns(4)
    assert rig.files == {"cookies.txt": LINE.format("b")}
    assert rig.youtube.calls == ["check", *["renew", "check"] * 2]


async def test_file_is_not_looked_at_during_an_upload(rig):
    await rig.start()
    held = rig.youtube.hold = asyncio.get_running_loop().create_future()
    upload = asyncio.create_task(rig.upload(NEW))
    await until(lambda: rig.checks)
    looks = rig.looks
    await asyncio.sleep(0.05)
    assert rig.looks == looks and rig.youtube.calls == ["renew", "check"]
    held.set_result(None)
    assert (await upload)[1]


@pytest.mark.parametrize(("answer", "left"), [(None, NEW), ("cookies", OLD), (OFFLINE, NEW)])
async def test_uploader_who_goes_away_leaves_no_half_state(rig, answer, left, caplog):
    await rig.start()
    held = rig.youtube.hold = asyncio.get_running_loop().create_future()
    rig.youtube.answer = answer
    upload = asyncio.create_task(rig.upload(NEW))
    await until(lambda: rig.checks)
    upload.cancel()
    await asyncio.wait([upload])
    held.set_result(None)
    await rig.turns(4)
    assert rig.files == {"cookies.txt": left} and rig.youtube.calls.count("check") == 1
    assert rig.told == ([] if left == OLD else ["cookies_changed"])
    assert not [r for r in caplog.records if r.name.startswith("asyncio")]


@pytest.mark.parametrize("kept", [("cookies.txt.previous",), ()])
@pytest.mark.parametrize("current", [None, NEW])
async def test_interrupted_upload(rig, kept, current):
    """The bot was killed. Wherever that was, one whole file is left."""
    await rig.start()
    await rig.end()
    folder = rig.path.parent
    if kept:
        rig.path.rename(folder / "cookies.txt.previous")
    if current is None:
        (folder / "cookies.txt.part").write_text(NEW[:20], "utf-8")
    else:
        rig.write(current)
    await rig.start()
    assert rig.files == {"cookies.txt": current or OLD}
    await rig.turns(4)
    assert rig.checks == (current is not None)


@pytest.mark.parametrize("current", ["", NEW[:20]])
@pytest.mark.parametrize("old", [OLD, ""])
async def test_upload_whose_content_never_reached_the_disk(rig, current, old):
    rig.write(current)
    (rig.path.parent / "cookies.txt.previous").write_text(old, "utf-8")
    await rig.start()
    assert rig.files == {"cookies.txt": old or current}


async def test_content_is_on_the_disk_before_the_old_file_is_moved(rig, monkeypatch):
    steps = []
    for name in ("fsync", "replace"):
        real = getattr(os, name)
        monkeypatch.setattr(os, name, lambda *args, n=name, do=real: (steps.append(n), do(*args)))
    await rig.start()
    await rig.upload(NEW)
    assert steps[:3] == ["fsync", "replace", "replace"]
    assert (steps[3:] == ["fsync"]) == (os.name == "posix")  # of the folder


@pytest.mark.parametrize("then", ["restart", "upload"])
async def test_old_file_that_cannot_be_put_back_is_kept(rig, monkeypatch, then):
    await rig.start()

    def locked(source, target):
        if str(source).endswith(".previous"):
            raise PermissionError(13, "Permission denied")
        rename(source, target)

    rename = os.replace
    monkeypatch.setattr(os, "replace", locked)
    rig.youtube.answer = "cookies"
    text, accepted = await rig.upload(NEW)
    assert accepted and "geri koyamadım" in text and rig.health.problem == "cookies"
    assert rig.files == {"cookies.txt": NEW, "cookies.txt.previous": OLD}
    await rig.turns(4)
    assert rig.checks == 1 and rig.told == ["cookies_changed"]

    monkeypatch.setattr(os, "replace", rename)
    if then == "restart":
        rig.youtube.answer = None
        await rig.restart()
        await rig.turns(4)
        assert rig.checks == 2 and rig.health.problem is None
    else:
        assert "eskisini kullanmaya devam" in (await rig.upload(LINE.format("newer")))[0]
    assert rig.files == {"cookies.txt": OLD}


async def test_file_that_somebody_puts_there_during_the_check_stays(rig):
    await rig.start()
    held = rig.youtube.hold = asyncio.get_running_loop().create_future()
    rig.youtube.answer = "cookies"
    upload = asyncio.create_task(rig.upload(NEW))
    await until(lambda: rig.checks)
    rig.write(LINE.format("from Coolify"))
    rig.youtube.hold = None
    held.set_result(None)
    text, accepted = await upload
    assert not accepted and "eskisini" not in text and "başka bir" in text
    assert rig.files == {"cookies.txt": LINE.format("from Coolify")} and rig.told == []
    rig.youtube.answer = None
    await rig.turns(4)
    assert rig.checks == 2 and rig.told == ["cookies_changed"]


async def test_end_of_the_program_while_the_file_is_written(rig, monkeypatch):
    """asyncio.run() cancels every task, but cannot stop a thread."""
    await rig.start()
    begun, go_on, put = threading.Event(), threading.Event(), cookie_file.put_in_place

    def slow(path, text):
        begun.set()
        go_on.wait(5)
        return put(path, text)

    monkeypatch.setattr(cookie_file, "put_in_place", slow)
    upload = asyncio.create_task(rig.upload(NEW))
    await until(begun.is_set)
    (work,) = rig.health._uploads
    for task in (work, upload, work):
        task.cancel()
        await settle()
    assert not work.done() and rig.files == {"cookies.txt": OLD}
    go_on.set()
    await asyncio.wait([work, upload])
    assert work.cancelled() and rig.files == {"cookies.txt": NEW}
    await rig.turns(4)
    assert rig.checks == 1 and rig.told == ["cookies_changed"]


async def test_bot_that_ends_during_an_upload(rig, caplog):
    await rig.start()
    held = rig.youtube.hold = asyncio.get_running_loop().create_future()
    upload = asyncio.create_task(rig.upload(NEW))
    await until(lambda: rig.checks)
    await rig.end()
    rig.meta.error = RuntimeError("the database is closed")
    held.set_exception(YouTubeError("other", "the YouTube worker was closed"))
    text, accepted = await upload
    assert accepted and "deneyemedim" in text and rig.files == {"cookies.txt": NEW}
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]

    rig.meta.error = rig.youtube.hold = None
    await rig.start()
    await rig.turns(4)
    assert rig.checks == 2 and "çalışıyor" in rig.events[-1].message


async def test_folder_that_cannot_be_written(rig, monkeypatch):
    await rig.start()

    def full(source, target):
        if str(source).endswith(".part"):
            raise OSError(28, "No space left on device")
        rename(source, target)

    rename = cookie_file.os.replace
    monkeypatch.setattr(cookie_file.os, "replace", full)
    text, accepted = await rig.upload(NEW)
    assert not accepted and "yazılamadı" in text and "No space left" in text
    await rig.turns(4)
    assert rig.files == {"cookies.txt": OLD} and rig.youtube.calls == [] and rig.events == []


@pytest.mark.skipif(os.name != "posix", reason="Windows has no such permissions")
async def test_uploaded_file_is_private(rig):
    rig.path.chmod(0o644)
    await rig.start()
    await rig.upload(NEW)
    assert rig.path.stat().st_mode & 0o777 == 0o600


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

    monkeypatch.setattr(cookie_file, "stamp", broken)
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
    assert rig.stored["found"] == "cookies"
    assert not [r for r in caplog.records if r.name.startswith("asyncio")]


@pytest.mark.parametrize("stored", ["nonsense", "[]", "{}", '{"checked": "x", "file": 5}'])
async def test_stored_nonsense_is_like_the_first_start(rig, stored, caplog):
    rig.meta.values[health.KEY] = stored
    await rig.start()
    assert rig.checks == 0 and rig.health.problem is None
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    await rig.later(6 * MINUTE)
    assert rig.checks == 1


async def test_end_of_a_problem_is_stored_at_once(rig, monkeypatch):
    await rig.start()
    await rig.fails_with("bot_check")
    monkeypatch.setattr(health, "LOOK_SECONDS", 1000)
    await asyncio.sleep(0.05)
    rig.job()
    await until(lambda: rig.stored["found"] is None)
    monkeypatch.setattr(health, "LOOK_SECONDS", 0)
    await rig.restart()
    rig.job()
    assert rig.told == ["youtube_alert", "youtube_recovered"]


async def test_end_of_a_problem_is_stored_while_a_check_is_going_on(rig):
    await rig.start()
    await rig.fails_with("bot_check")
    rig.youtube.hold = asyncio.get_running_loop().create_future()
    rig.suspect("cookies")
    rig.now += 11 * MINUTE
    await until(lambda: rig.checks == 2)
    rig.job()
    await until(lambda: rig.stored["found"] is None)
    assert rig.told == ["youtube_alert", "youtube_recovered"]


async def test_last_change_before_the_end_is_stored(rig):
    await rig.start()
    await rig.fails_with("bot_check")
    rig.job()
    await rig.end()
    assert rig.stored["found"] is None and not rig.stored["told"]


async def test_nothing_is_stored_after_the_end(rig, caplog):
    await rig.start()
    await rig.fails_with("bot_check")
    await rig.end()
    rig.meta.error = RuntimeError("the database is closed")
    rig.job()
    await settle()
    assert caplog.records == [] and rig.told == ["youtube_alert"]


# --- In Discord ---


class ToldRig(DiscordRig):
    def __init__(self):
        super().__init__()
        self.chosen = FakeTextChannel(90, self.guild, "uyarılar")

    def news(self, kind="youtube_alert", text="🍪 uyarı", **data):
        self.bus.emit(kind, text, **{"reason": "cookies"} | data)

    def posted(self, channel):
        return [message.shown["content"] for message in channel.messages]


@pytest.fixture
async def deploy(monkeypatch):
    """Starts the Discord side of the bot, each time a new one."""
    monkeypatch.setattr(notices, "RETRY_SECONDS", 0.01)
    rigs = []

    async def start():
        rigs.append(ToldRig())
        await rigs[-1].cog.cog_load()
        return rigs[-1]

    yield start
    for rig in rigs:
        await rig.close()


@pytest.fixture
async def discord(deploy):
    return await deploy()


@pytest.fixture
async def watched(discord, make_rig):
    """A Health that tells its news to `discord`."""
    rig = make_rig(discord.bus)
    rig.write(LINE.format("x"))
    await rig.start()
    yield rig
    await rig.end()


@pytest.mark.parametrize("why", ["no place", "no network"])
async def test_alert_that_nobody_has_seen_outlasts_a_restart(discord, deploy, watched, why):
    if why == "no network":
        discord.cog.notices.use(GUILD, discord.text)
        discord.text.errors["send"] = OSError("no network")
    await watched.ran_into("cookies")
    assert discord.text.messages == []

    again = await deploy()
    await watched.restart(again.bus)
    await again.run("queue")
    (alert,) = again.posted(again.text)
    assert "çerezleri geçersiz" in alert

    third = await deploy()  # now it was told
    await watched.restart(third.bus)
    await third.run("queue")
    assert third.text.messages == []
    await watched.later(20 * HOUR)
    assert third.text.messages == []
    watched.youtube.answer = None
    await watched.later(7 * HOUR)
    assert third.posted(third.text) == ["✅ YouTube sorunu çözüldü."]


async def test_alert_waits_for_a_day_only_once_it_was_seen(discord, watched):
    await watched.ran_into("cookies")
    for _ in range(5):
        await watched.later(7 * HOUR)
    assert watched.told == ["youtube_alert"] * 2  # handed over once more after a day
    await discord.run("queue")
    await watched.later(20 * HOUR)
    assert len(discord.text.messages) == 1
    await watched.later(7 * HOUR)
    assert len(discord.text.messages) == 2


async def test_alert_without_any_server_is_handed_over_again(discord, watched):
    """Discord may not have told of them yet."""
    discord.cog.notices.use(GUILD, discord.text)
    guilds, discord.bot.guilds = discord.bot.guilds, []
    await watched.ran_into("cookies")
    discord.bot.guilds = guilds
    await watched.later(23 * HOUR)
    assert discord.text.messages == []
    await watched.later(2 * HOUR)
    await until(lambda: discord.text.messages)
    await watched.later(20 * HOUR)
    assert len(discord.text.messages) == 1


async def test_solved_before_anybody_has_seen_the_alert(discord, deploy, watched):
    await watched.ran_into("cookies")
    watched.youtube.answer = None
    await watched.later(7 * HOUR)
    await discord.run("queue")
    again = await deploy()
    await watched.restart(again.bus)
    await again.run("queue")
    assert discord.text.messages == again.text.messages == []


async def test_solved_while_the_alert_is_being_sent(discord, watched):
    discord.cog.notices.use(GUILD, discord.text)
    held, send = asyncio.get_running_loop().create_future(), discord.text.send

    async def slow(*args, **options):
        await held
        return await send(*args, **options)

    discord.text.send = slow
    await watched.ran_into("cookies")
    watched.youtube.answer = None
    await watched.later(7 * HOUR)
    assert discord.text.messages == []
    held.set_result(None)
    await until(lambda: len(discord.text.messages) == 2)
    assert discord.posted(discord.text)[1].startswith("✅")


@pytest.mark.parametrize("answer", ["cookies", None])
async def test_alert_that_is_seen_while_a_new_file_is_checked(discord, watched, answer):
    await watched.ran_into("cookies")
    held = watched.youtube.hold = asyncio.get_running_loop().create_future()
    watched.youtube.answer = answer
    watched.write(LINE.format("newer"))
    await until(lambda: watched.checks == 2)
    await discord.run("queue")
    (alert,) = discord.posted(discord.text)
    assert "çerezleri geçersiz" in alert
    held.set_result(None)
    await until(lambda: len(discord.text.messages) == 2)
    text = "çalışmıyor" if answer else "çalışıyor"
    assert text in discord.posted(discord.text)[1]
    await watched.turns()
    assert len(discord.text.messages) == 2


async def test_problem_that_is_back_before_anybody_has_seen_its_end(discord, watched):
    discord.cog.notices.use(GUILD, discord.text)
    await watched.fails_with("bot_check")
    discord.text.errors["send"] = OSError("no network")
    watched.job()
    await settle()
    await watched.fails_with("bot_check")
    discord.text.errors.clear()
    await asyncio.sleep(0.05)
    assert len(discord.text.messages) == 1  # which is still true, and one a day is enough
    await watched.later(25 * HOUR)
    await until(lambda: len(discord.text.messages) == 2)
    assert "bot doğrulaması" in discord.posted(discord.text)[1]


@pytest.mark.parametrize("serious", [True, False])
async def test_end_is_told_though_the_problem_was_back_for_a_while(discord, watched, serious):
    discord.cog.notices.use(GUILD, discord.text)
    await watched.fails_with("bot_check")
    discord.text.errors["send"] = OSError("no network")
    watched.job()
    await settle()
    await (watched.fails_with if serious else watched.ran_into)("bot_check")
    watched.job()
    await settle()
    discord.text.errors.clear()
    await until(lambda: len(discord.text.messages) == 2)
    assert discord.posted(discord.text)[1].startswith("✅")


async def test_guild_that_never_saw_the_alert_is_not_told_of_its_end(discord, watched):
    other = FakeTextChannel(6)
    discord.bot.guilds.append(SimpleNamespace(id=6))
    discord.cog.notices.use(GUILD, discord.text)
    await watched.fails_with("bot_check")
    watched.job()
    await settle()
    discord.cog.notices.use(6, other)
    await settle()
    assert len(discord.text.messages) == 2 and other.messages == []


async def test_news_about_the_file_and_the_end_outlast_a_restart_too(discord, deploy, watched):
    watched.write(LINE.format("newer"))
    await watched.turns(4)
    again = await deploy()
    await watched.restart(again.bus)
    await again.run("queue")
    assert again.posted(again.text) == ["🍪 Yeni çerez dosyası çalışıyor."]

    await watched.fails_with("bot_check")
    assert len(again.text.messages) == 2
    third = await deploy()
    await watched.restart(third.bus)
    watched.job()
    await until(lambda: watched.stored["found"] is None)
    last = await deploy()
    await watched.restart(last.bus)
    await last.run("queue")
    assert third.text.messages == [] and last.posted(last.text) == ["✅ YouTube sorunu çözüldü."]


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
        discord.news(kind, str(number), told=True)
        await settle()
    assert discord.posted(discord.text) == discord.posted(other) == ["0", "1", "2"]
    posted = [event.data["about"] for event in discord.of_kind("youtube_news_posted")]
    assert posted == list(notices.YOUTUBE_KINDS)  # one server is enough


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


@pytest.mark.parametrize("sent", [True, False])
async def test_kept_alert_is_sent_when_discord_is_back(discord, monkeypatch, sent):
    """`sent`: Discord has sent the guild already, or does so a little later."""
    monkeypatch.setattr(notices, "RETRY_LIMIT", 0.1)
    await discord.configure("alerts", channel=discord.chosen)
    discord.chosen.errors["send"] = OSError("no network")
    discord.news()
    await until(lambda: discord.cog.notices._kept)
    discord.chosen.errors.clear()
    if not sent:
        discord.guild.unavailable = True
        del discord.guild.channels[90]
    discord.cog.notices.on_connected()
    await asyncio.sleep(0.03)
    discord.guild.unavailable = False
    discord.guild.channels[90] = discord.chosen
    await until(lambda: discord.chosen.messages)
    assert discord.posted(discord.chosen) == ["🍪 uyarı"]


@pytest.mark.parametrize("why", ["no place", "no network"])
async def test_problem_that_was_solved_before_anybody_saw_the_alert(discord, why):
    if why == "no network":
        discord.cog.notices.use(GUILD, discord.text)
        discord.text.errors["send"] = OSError("no network")
    discord.news()
    await settle()
    discord.news("youtube_recovered", "✅ çözüldü", told=False)
    await settle()
    discord.text.errors.clear()
    await asyncio.sleep(0.03)
    await discord.run("queue")
    assert discord.text.messages == []


async def test_end_that_was_withdrawn_is_not_posted(discord):
    discord.news("youtube_recovered", "✅ çözüldü", told=True)
    await settle()
    discord.news("youtube_news_withdrawn", "x")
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
    discord.news("cookies_changed", "🍪 çalışıyor")
    await settle()
    held.set_exception(OSError("no network"))
    await asyncio.sleep(0.05)
    await discord.run("queue")
    assert discord.posted(discord.text) == ["🍪 çalışıyor"]


async def test_old_news_do_not_replace_newer_ones_that_wait(discord, monkeypatch):
    """Both fail, the old ones last. The clock of Windows is coarse."""
    monkeypatch.setattr(notices, "time", SimpleNamespace(monotonic=lambda: 5.0))
    discord.cog.notices.use(GUILD, discord.text)
    held, send = asyncio.get_running_loop().create_future(), discord.text.send

    async def slow(content, **options):
        if content == "old":
            await held
        return await send(content, **options)

    discord.text.send = slow
    discord.text.errors["send"] = OSError("no network")
    discord.news(text="old")
    await settle()
    discord.news(text="new")
    await settle()
    held.set_exception(OSError("no network"))
    await settle()
    discord.text.errors.clear()
    await until(lambda: discord.text.messages)
    assert discord.posted(discord.text) == ["new"]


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
