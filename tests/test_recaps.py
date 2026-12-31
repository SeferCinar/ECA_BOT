"""When recaps are sent, and what happens if they cannot be. The clock is a fake."""

import asyncio
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fakes import FakeLibrary, MemoryStore, Rig, settle
from test_stats import Plays

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.recaps import GRACE, RETRY_SECONDS, Recaps, last_due, next_due, period_of
from eca_bot.core.settings import Settings
from eca_bot.model import Actor, Requester
from eca_bot.storage.db import Database
from eca_bot.storage.meta import Meta

GUILD, DAY = 5, 86400
TZ, NEW_YORK = "Europe/Istanbul", "America/New_York"
ALI = Actor(Requester(1, "Ali"), "web")


def moment(text, tz=TZ):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(tz)).timestamp()


def local(timestamp, tz=NEW_YORK):
    return f"{datetime.fromtimestamp(timestamp, ZoneInfo(tz)):%Y-%m-%d %H:%M}"


SUNDAY = moment("2026-12-20T21:00")  # the weekly one is due


class Bot(Rig):
    """The bot with a fake clock and a fake place for its recaps. `error` is why it fails."""

    def __init__(self, db, store):
        super().__init__()
        self.db, self.store = db, store
        self.now = SUNDAY - DAY
        self.guilds = [GUILD]
        self.posted, self.error = [], None
        self.tries = 0
        self.settings = Settings(store, self.bus)
        self.commands = Commands(
            None, self.bus, lambda guild_id: self.player, self.settings, FakeLibrary(), None
        )
        self.plays = Plays(db)
        self.meta = Meta(db)
        self.make()

    def make(self):
        """Also a restart."""
        self.recaps = Recaps(
            self.commands,
            self.plays.stats,
            self.settings,
            self.meta,
            self,
            lambda: self.guilds,
            clock=lambda: self.now,
        )

    async def post(self, guild_id, view):
        self.tries += 1
        if self.error is not None:
            raise self.error
        self.posted.append((guild_id, view.title))

    async def at(self, now):
        """What it does when it wakes up at this time. Gives for how long it sleeps then."""
        self.now = now
        return await self.recaps.check_all()

    async def set(self, **values):
        await self.commands.set_settings(GUILD, values, ALI)

    async def record(self, kind="weekly"):
        value = await self.meta.get(f"recap:{GUILD}:{kind}")
        return None if value is None else float(value)

    @property
    def told(self):
        """The events about recaps."""
        return [(e.kind, e.level) for e in self.events if e.kind.startswith("recap_")]


@pytest.fixture
async def bot():
    db = await Database.open(Path(":memory:"))
    bot = Bot(db, MemoryStore())
    await bot.set(recap_channel=9)
    for day in range(60):  # something to tell about each week and month
        await bot.plays.add("A", at=SUNDAY - 30 * DAY + day * DAY + 60)
    await bot.at(bot.now)
    bot.events.clear()
    yield bot
    await bot.commands.close()
    await bot.player.detach()
    await db.close()
    await settle()


# --- When ---


def test_due_times_of_a_week():
    def due(at, day=6, time="21:00"):
        now = moment(at)
        return tuple(local(f("weekly", now, TZ, day, time), TZ) for f in (last_due, next_due))

    assert due("2026-12-20T20:59") == ("2026-12-13 21:00", "2026-12-20 21:00")
    assert due("2026-12-20T21:00") == ("2026-12-20 21:00", "2026-12-27 21:00")
    assert due("2026-12-31T12:00", 0) == ("2026-12-28 21:00", "2027-01-04 21:00")
    assert due("2026-12-28T00:00", 0, "00:00") == ("2026-12-28 00:00", "2027-01-04 00:00")


def test_due_times_of_a_month():
    def due(at, day=1):
        now = moment(at)
        return tuple(local(f("monthly", now, TZ, day, "21:00"), TZ) for f in (last_due, next_due))

    assert due("2027-01-01T20:59") == ("2026-12-01 21:00", "2027-01-01 21:00")
    assert due("2027-01-01T21:00") == ("2027-01-01 21:00", "2027-02-01 21:00")
    assert due("2026-12-31T23:00", 28) == ("2026-12-28 21:00", "2027-01-28 21:00")
    assert due("2027-01-05T23:00", 28) == ("2026-12-28 21:00", "2027-01-28 21:00")


def test_due_over_the_change_of_the_clock():
    def due(at):
        now = moment(at, NEW_YORK)
        return next_due("weekly", now, NEW_YORK, 6, "02:30")

    # On 14 March 2027 the clock goes from 02:00 to 03:00, on 7 November from 02:00 to 01:00.
    assert local(due("2027-03-13T12:00")) == "2027-03-14 03:30"
    assert local(due("2027-11-06T12:00")) == "2027-11-07 02:30"
    first = next_due("weekly", moment("2027-11-06T12:00", NEW_YORK), NEW_YORK, 6, "01:30")
    assert local(first) == local(first + 3600) == "2027-11-07 01:30"
    assert last_due("weekly", first + 3600, NEW_YORK, 6, "01:30") == first
    since, until = period_of("weekly", moment("2027-03-14T21:00", NEW_YORK), NEW_YORK)
    assert local(since) == "2027-03-07 21:00" and until - since == 7 * DAY - 3600


def test_period_of_january_is_december():
    since, until = period_of("monthly", moment("2027-01-01T21:00"), TZ)
    assert (since, until) == (moment("2026-12-01"), moment("2027-01-01"))
    since, until = period_of("monthly", moment("2027-03-28T00:00"), TZ)
    assert (since, until) == (moment("2027-02-01"), moment("2027-03-01"))


# --- Sending ---


async def test_first_start_sends_nothing():
    db = await Database.open(Path(":memory:"))
    bot = Bot(db, MemoryStore())
    await bot.set(recap_channel=9)
    await bot.plays.add("A", at=SUNDAY - 60)
    bot.events.clear()
    await bot.at(SUNDAY + 60)
    assert bot.posted == [] and bot.told == []
    assert await bot.record() == await bot.record("monthly") == SUNDAY + 60
    await db.close()


async def test_sent_once_when_due(bot):
    await bot.at(SUNDAY - 1)
    assert bot.posted == []
    await bot.at(SUNDAY)
    assert bot.posted == [(GUILD, "📅 Haftanın özeti (13–20 Aralık)")]
    assert bot.told == [("recap_sent", "info")] and await bot.record() == SUNDAY
    await bot.at(SUNDAY + 1)
    bot.make()
    await bot.at(SUNDAY + 60)
    assert len(bot.posted) == 1
    await bot.at(SUNDAY + 7 * DAY)
    assert len(bot.posted) == 2


async def test_bot_was_away_when_it_was_due(bot):
    bot.make()
    await bot.at(SUNDAY + DAY)
    assert bot.posted == [(GUILD, "📅 Haftanın özeti (13–20 Aralık)")]
    bot.make()
    await bot.at(SUNDAY + DAY + 60)
    assert len(bot.posted) == 1


async def test_too_late_is_told_and_left_out(bot):
    assert GRACE == {"weekly": 2 * DAY, "monthly": 5 * DAY}
    await bot.at(SUNDAY + 3 * DAY)
    assert bot.posted == [] and bot.told == [("recap_missed", "warning")]
    await bot.at(SUNDAY + 3 * DAY + 600)
    assert len(bot.told) == 1


async def test_empty_period_is_told_and_done(bot):
    await bot.db.run(lambda con: con.execute("DELETE FROM plays"))
    await bot.at(SUNDAY)
    assert bot.posted == [] and bot.told == [("recap_empty", "info")]
    assert await bot.record() == SUNDAY


async def test_failure_is_told_once_and_tried_again(bot):
    bot.error = UserError("🚫 iznim yok")
    for number in range(3):
        assert await bot.at(SUNDAY + number * RETRY_SECONDS) <= RETRY_SECONDS
        await bot.at(bot.now + 1)  # too early to try again
    assert bot.tries == 3 and bot.told == [("recap_not_sent", "error")]
    assert "iznim yok" in bot.of_kind("recap_not_sent")[0].message
    bot.error = None
    await bot.at(SUNDAY + 3 * RETRY_SECONDS)
    assert len(bot.posted) == 1 and [kind for kind, _ in bot.told] == [
        "recap_not_sent",
        "recap_sent",
    ]


async def test_unexpected_failure_is_like_any_other(bot, caplog):
    bot.error = RuntimeError("boom")
    await bot.at(SUNDAY)
    assert bot.told == [("recap_not_sent", "error")] and "boom" in caplog.text
    bot.error = None
    await bot.at(SUNDAY + RETRY_SECONDS)
    assert len(bot.posted) == 1


async def test_no_channel_then_one_is_chosen(bot):
    await bot.set(recap_channel=None)
    await bot.at(SUNDAY)
    await bot.at(SUNDAY + 2 * RETRY_SECONDS)
    assert bot.tries == 0 and bot.told == [("recap_not_sent", "warning")]
    (event,) = bot.of_kind("recap_not_sent")
    assert event.message == "🔕 Haftalık özet gönderilemedi: Ayarlar'dan özet kanalı seç."
    await bot.set(recap_channel=9)
    await bot.at(bot.now + 1)
    assert len(bot.posted) == 1


async def test_failing_channel_is_replaced(bot):
    bot.error = UserError("x")
    await bot.at(SUNDAY)
    bot.error = None
    await bot.set(recap_channel=10)
    await bot.at(SUNDAY + 1)  # at once
    assert len(bot.posted) == 1


async def test_day_changed_to_one_that_passed(bot):
    bot.now = moment("2026-12-16T12:00")  # a Wednesday
    await bot.set(weekly_day=1)
    sleep = await bot.at(bot.now + 1)
    assert bot.posted == [] and bot.told == []
    assert await bot.record() == bot.now
    assert sleep <= DAY
    await bot.at(moment("2026-12-22T21:00"))
    assert bot.posted == [(GUILD, "📅 Haftanın özeti (15–22 Aralık)")]


@pytest.mark.parametrize("change", [{"recap_time": "10:00"}, {"timezone": "Asia/Tokyo"}])
async def test_time_changed_to_one_that_passed(bot, change):
    bot.now = SUNDAY - 3600
    await bot.set(**change)
    await bot.at(bot.now + 1)
    assert bot.posted == [] and bot.told == []


async def test_switched_on_again(bot):
    await bot.set(weekly_recap=False)
    await bot.at(SUNDAY + 60)
    bot.now = SUNDAY + DAY
    await bot.set(weekly_recap=True)
    await bot.at(bot.now + 1)
    assert bot.posted == [] and bot.told == []
    await bot.at(SUNDAY + 7 * DAY)
    assert len(bot.posted) == 1


async def test_weekly_and_monthly_at_the_same_moment(bot):
    await bot.set(weekly_day=4)  # 1 January 2027 is a Friday
    await bot.at(moment("2026-12-31T12:00"))
    bot.posted.clear()
    await bot.at(moment("2027-01-01T21:00"))
    titles = [title for _, title in bot.posted]
    assert titles == ["📅 Haftanın özeti (25 Aralık – 1 Ocak)", "🗓️ Aralık ayının özeti"]


async def test_record_that_cannot_be_saved_does_not_repeat_the_message(bot, monkeypatch, caplog):
    async def broken(key, value):
        raise OSError("disk full")

    monkeypatch.setattr(bot.meta, "set", broken)
    await bot.at(SUNDAY)
    await bot.at(SUNDAY + 2 * RETRY_SECONDS)
    assert len(bot.posted) == 1 and "disk full" in caplog.text


async def test_records_that_cannot_be_read_send_nothing(bot, monkeypatch):
    async def broken(key):
        raise OSError("locked")

    get = bot.meta.get
    monkeypatch.setattr(bot.meta, "get", broken)
    bot.make()
    assert await bot.at(SUNDAY + 60) <= RETRY_SECONDS
    assert bot.posted == []
    monkeypatch.setattr(bot.meta, "get", get)
    await bot.at(SUNDAY + 60 + RETRY_SECONDS)
    assert len(bot.posted) == 1  # it was not taken for the first start


async def test_one_guild_does_not_keep_the_others_from_theirs(bot):
    bot.guilds = [6, GUILD]
    await bot.at(SUNDAY - 60)
    get = bot.recaps._stats.report

    async def report(guild_id, *args, **options):
        if guild_id == 6:
            raise RuntimeError("boom")
        return await get(guild_id, *args, **options)

    bot.recaps._stats.report = report
    await bot.commands.set_settings(6, {"recap_channel": 3}, ALI)
    await bot.at(SUNDAY)
    assert bot.posted == [(GUILD, "📅 Haftanın özeti (13–20 Aralık)")]


# --- Now ---


async def test_send_now_leaves_the_schedule_alone(bot):
    bot.now = moment("2026-12-17T12:00")
    before = await bot.record()
    await bot.recaps.send(GUILD, "weekly", ALI)
    await bot.recaps.send(GUILD, "monthly", ALI)
    assert [title for _, title in bot.posted] == [
        "📅 Haftanın özeti (10–17 Aralık)",
        "🗓️ Kasım ayının özeti",
    ]
    assert await bot.record() == before
    assert [e.data["action"] for e in bot.of_kind("command")] == ["send_recap"] * 2
    await bot.at(SUNDAY)
    assert len(bot.posted) == 3


async def test_view_is_what_would_be_sent(bot):
    bot.now = moment("2026-12-17T12:00")
    view = await bot.recaps.view(GUILD, "weekly")
    assert view.title == "📅 Haftanın özeti (10–17 Aralık)" and bot.posted == []
    assert await bot.recaps.view(6, "weekly") is None


async def test_send_now_that_is_refused(bot):
    async def refused(guild_id=GUILD):
        with pytest.raises(UserError) as caught:
            await bot.recaps.send(guild_id, "weekly", ALI)
        return str(caught.value)

    bot.error = UserError("🚫 iznim yok")
    assert await refused() == "🚫 iznim yok"
    await bot.commands.set_settings(6, {"recap_channel": 3}, ALI)
    assert "gönderilecek özet yok" in await refused(6)
    await bot.set(recap_channel=None)
    assert "özet kanalı seç" in await refused()
    refusals = [e for e in bot.of_kind("command") if e.data["action"] == "send_recap"]
    assert len(refusals) == 3 and all(e.data["error"] for e in refusals)


# --- Sleeping ---


async def test_run_sleeps_until_the_next_one(bot, monkeypatch):
    """A day has few reasons to wake up, whatever is due after it."""
    wakes = []
    check_all = bot.recaps.check_all

    async def counted():
        wakes.append(bot.now)
        seconds = await check_all()
        bot.now += seconds  # the time flies
        return 0 if bot.now < SUNDAY + DAY else 3600

    monkeypatch.setattr(bot.recaps, "check_all", counted)
    running = asyncio.create_task(bot.recaps.run())
    async with asyncio.timeout(5):
        while bot.now < SUNDAY + DAY:
            await asyncio.sleep(0.001)
    running.cancel()
    await asyncio.wait({running})
    assert len(bot.posted) == 1 and len(wakes) <= 5 and SUNDAY in [round(wake) for wake in wakes]


async def test_change_of_a_setting_wakes_it_up(bot):
    running = asyncio.create_task(bot.recaps.run())
    await bot.set(recap_channel=None)
    await settle()
    bot.now = SUNDAY
    await bot.set(recap_channel=9)
    async with asyncio.timeout(5):
        while not bot.posted:
            await asyncio.sleep(0.002)
    running.cancel()
    await asyncio.wait({running})
    assert running.cancelled()
