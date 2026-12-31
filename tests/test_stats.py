from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import disnake
import pytest
from discord_rig import GUILD, DiscordRig
from disnake.ext.commands.params import call_param_func

from eca_bot.discord_ui import library_cog
from eca_bot.discord_ui.pages import stats_embed
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.recorder import upsert_track
from eca_bot.storage.stats import Person, Stats, Summary, Titles

ISTANBUL = "Europe/Istanbul"
DAY = 86400
_INSERT = """INSERT INTO plays (guild_id, track_key, requester_id, requester_name, autoplay,
        listened, reason, ended_at, skipped_by_id, skipped_by_name)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""


class Plays:
    """A database to fill with plays, each a second after the one before, and its statistics."""

    def __init__(self, db):
        self.db = db
        self.stats = Stats(db)
        self.now = 1000.0

    async def add(
        self,
        title,
        reason="ended",
        listened=60.0,
        *,
        by=(1, "Ali"),
        at=None,
        artist="",
        autoplay=False,
        guild_id=GUILD,
        skipped_by=(None, None),
    ):
        """`at` is a moment, or a text for one in UTC."""
        if isinstance(at, str):
            at = datetime.fromisoformat(at).replace(tzinfo=UTC).timestamp()
        self.now = self.now + 1 if at is None else at
        track = Track(f"yt:{title}", title, artist, 200, f"https://y/{title}")
        play = (guild_id, track.key, *by, autoplay, listened, reason, self.now, *skipped_by)

        def write(con):
            upsert_track(con, track)
            con.execute(_INSERT, play)

        await self.db.run(write)

    async def summary(self, since=0.0, until=1e10, tz=ISTANBUL):
        return await self.stats.summary(GUILD, since, until, tz)

    async def report(self, since=0.0, until=1e10, tz=ISTANBUL, **options):
        return await self.stats.report(GUILD, since, until, tz, **options)


@pytest.fixture
async def plays(tmp_path):
    db = await Database.open(tmp_path / "bot.db")
    yield Plays(db)
    await db.close()


def titles(counted):
    return [(track.title, count) for track, count in counted]


# --- What is counted ---


async def test_plays_of_the_same_moment_are_in_the_order_of_their_ids(plays):
    for title, reason in (("B", "stopped"), ("B", "ended"), ("A", "ended"), ("C", "ended")):
        await plays.add(title, reason, at=1000.0)
    summary = await plays.summary()
    assert (summary.plays, titles(summary.songs)) == (3, [("C", 1), ("A", 1), ("B", 1)])


async def test_what_counts_as_played_and_skipped(plays):
    for _ in range(2):
        await plays.add("29", "skipped", 29.0)
        await plays.add("31", "skipped", 31.0)
        await plays.add("ended", "ended", 10.0)
        await plays.add("stopped", "stopped", 29.0)
        await plays.add("stopped late", "stopped", 30.0)
        await plays.add("failed", "failed", 0.0)
        await plays.add("other", guild_id=6)
    summary = await plays.summary()
    assert summary.plays == 6 and summary.listened == 2 * (29 + 31 + 10 + 29 + 30)
    assert titles(summary.songs) == [("stopped late", 2), ("ended", 2), ("31", 2)]
    assert titles(summary.skipped) == [("29", 2)]
    assert summary.songs[1][0] == Track("yt:ended", "ended", "", 200, "https://y/ended")


async def test_only_the_top_is_listed(plays):
    for number in range(7):
        for _ in range(number + 1):
            await plays.add(f"{number}", artist=f"S{number}", by=(number + 1, f"K{number}"))
            await plays.add(f"g{number}", "skipped", 1.0)
    summary = await plays.summary()
    assert titles(summary.songs) == [("6", 7), ("5", 6), ("4", 5), ("3", 4), ("2", 3)]
    assert summary.artists == [("S6", 7), ("S5", 6), ("S4", 5), ("S3", 4), ("S2", 3)]
    assert summary.requesters[0] == (7, "K6", 7) and len(summary.requesters) == 5
    assert titles(summary.skipped) == [("g6", 7), ("g5", 6), ("g4", 5)]


async def test_one_skip_is_not_listed(plays):
    await plays.add("A", "skipped", 1.0)
    assert await plays.summary() == Summary(0, 1.0, 0, None, [], [], [], [])


async def test_interrupted_song_is_one_play(plays):
    await plays.add("A", "stopped", 20.0)
    await plays.add("X", guild_id=6)  # what happens elsewhere does not matter
    await plays.add("B", "failed", 0.0)  # nor does what failed at once
    await plays.add("A", "stopped", 5.0)
    await plays.add("A", "skipped", 6.0)
    summary = await plays.summary()
    assert (summary.plays, summary.listened) == (1, 31.0) and titles(summary.songs) == [("A", 1)]

    await plays.add("A", "stopped", 20.0)
    await plays.add("B")
    await plays.add("A", "stopped", 20.0)  # another song was in between
    summary = await plays.summary()
    assert (summary.plays, summary.listened) == (2, 131.0)


async def test_interrupted_song_belongs_to_the_period_of_its_end(plays):
    await plays.add("A", "stopped", 40.0, at=100)
    await plays.add("A", "stopped", 40.0, at=200)
    await plays.add("A", at=300)
    assert (await plays.summary(0, 250)).plays == 0
    summary = await plays.summary(250, 400)
    assert (summary.plays, summary.listened) == (1, 140.0)


async def test_period_has_sharp_edges(plays):
    for at in (99.9, 100, 199.9, 200):
        await plays.add(f"{at}", at=at)
    summary = await plays.summary(100, 200)
    assert titles(summary.songs) == [("199.9", 1), ("100", 1)]
    assert (summary.plays, summary.listened) == (2, 120.0)


# --- The hour ---


async def test_busiest_hour_uses_the_time_zone(plays):
    await plays.add("A", at="2026-01-10 20:30")
    assert (await plays.summary()).busiest_hour == 23
    assert (await plays.summary(tz="UTC")).busiest_hour == 20
    assert (await plays.summary(tz="Asia/Kolkata")).busiest_hour == 2  # half an hour off


async def test_busiest_hour_around_a_time_change(plays):
    berlin = "Europe/Berlin"
    await plays.add("A", at="2025-03-29 19:30")  # 20:30 there, in winter
    await plays.add("B", at="2025-03-30 18:30")  # 20:30 too, in summer
    await plays.add("C", at="2025-03-30 19:30")
    assert (await plays.summary(tz=berlin)).busiest_hour == 20
    # On the day itself: from 01:59 to 03:00.
    for title, at in (("D", "00:59"), ("E", "01:00"), ("F", "01:59")):
        await plays.add(title, at=f"2026-03-29 {at}")
    since = datetime(2026, 1, 1, tzinfo=UTC).timestamp()
    assert (await plays.summary(since, tz=berlin)).busiest_hour == 3


async def test_equal_hours_give_the_earliest(plays):
    for hour in (15, 9, 12):
        await plays.add(f"{hour}", at=f"2026-01-10 {hour:02}:10")
    assert (await plays.summary(tz="UTC")).busiest_hour == 9


# --- Who ---


async def test_autoplay_is_counted_apart(plays):
    await plays.add("A")
    await plays.add("B", by=(0, "Autoplay"), autoplay=True)
    await plays.add("C", "skipped", 5.0, by=(0, "Autoplay"), autoplay=True)
    summary = await plays.summary()
    assert (summary.plays, summary.autoplay) == (2, 1)
    assert summary.requesters == [(1, "Ali", 1)]


async def test_requesters_are_grouped(plays):
    await plays.add("A", by=(1, "Ali"))
    await plays.add("B", by=(2, "Işık"))
    await plays.add("C", by=(0, "IŞIK"))
    await plays.add("D", by=(0, "Işık"))
    await plays.add("E", by=(None, "isik"))
    await plays.add("F", by=(1, "Ali 2"))
    assert (await plays.summary()).requesters == [(0, "isik", 3), (1, "Ali 2", 2), (2, "Işık", 1)]


async def test_plays_without_a_known_requester(plays):
    await plays.add("A", by=(None, None))
    assert (await plays.summary()).requesters == [(0, "", 1)]


async def test_artists_are_grouped(plays):
    await plays.add("A", artist="SEZEN AKSU")
    await plays.add("A", artist="SEZEN AKSU")
    await plays.add("B", artist="Sezen Aksu")
    await plays.add("C", artist="Sezen Aksu, Tarkan")
    await plays.add("D", artist=" ")
    await plays.add("E", artist="\t")
    await plays.add("F", artist="\u00a0")
    await plays.add("G", artist="\u00a0Tarkan\n")
    assert (await plays.summary()).artists == [
        ("Sezen Aksu", 3),
        ("Tarkan", 1),
        ("Sezen Aksu, Tarkan", 1),
    ]


# --- The report ---


def moment(text, tz=ISTANBUL):
    return datetime.fromisoformat(text).replace(tzinfo=ZoneInfo(tz)).timestamp()


async def test_report_has_the_numbers_of_the_summary(plays):
    for number in range(12):
        await plays.add(f"{number}", artist=f"S{number}", by=(number + 1, f"K{number}"))
        await plays.add("A", "stopped", 40.0)
        await plays.add("A", "skipped", 1.0, autoplay=True)
    report = await plays.report(top=5)
    assert report.summary == await plays.summary() and report.summary.plays == 24
    assert len((await plays.report()).summary.songs) == 10
    assert sum(map(sum, report.heatmap)) == 24
    assert sum(seconds for _, seconds in report.timeline) == report.summary.listened


async def test_heatmap_uses_the_local_time(plays):
    await plays.add("A", at="2026-12-20T21:30")  # a Sunday in UTC
    await plays.add("B", "skipped", 5.0, at="2026-12-20T21:31")
    heatmap = (await plays.report()).heatmap
    assert [len(day) for day in heatmap] == [24] * 7
    assert heatmap[0][0] == 1 and sum(map(sum, heatmap)) == 1


async def test_timeline_has_empty_days(plays):
    since = moment("2026-12-14")
    await plays.add("A", listened=100, at=since)
    await plays.add("B", "skipped", 5.0, at=since + 60)
    await plays.add("C", listened=50, at=since + 7 * DAY - 1)
    report = await plays.report(since, since + 7 * DAY)
    days = [since + number * DAY for number in range(7)]
    assert report.unit == "day"
    assert report.timeline == list(zip(days, [105, 0, 0, 0, 0, 0, 50], strict=True))


async def test_timeline_from_the_middle_of_a_day(plays):
    since = moment("2026-12-14T15:00")
    await plays.add("A", at=since + 5)
    report = await plays.report(since, since + 7 * DAY)
    assert [start for start, _ in report.timeline][::7] == [
        moment("2026-12-14"),
        moment("2026-12-21"),
    ]


@pytest.mark.parametrize("month, change", [("03", 8), ("11", 1)])
async def test_timeline_over_a_change_of_the_clock(plays, month, change):
    tz = "America/New_York"
    since, until = moment(f"2026-{month}-01", tz), moment(f"2026-{month}-15", tz)
    for hour in ("00:30", "23:30"):
        await plays.add("A", at=moment(f"2026-{month}-{change:02}T{hour}", tz))
    report = await plays.report(since, until, tz)
    days = [moment(f"2026-{month}-{day:02}", tz) for day in range(1, 15)]
    assert [start for start, _ in report.timeline] == days
    assert report.timeline[change - 1][1] == 120


async def test_timeline_of_a_month_and_of_more(plays):
    since = moment("2026-10-01")
    await plays.add("A", at=since + 5)
    report = await plays.report(since, moment("2026-11-01"))
    assert (report.unit, len(report.timeline)) == ("day", 31)
    report = await plays.report(since, moment("2027-01-01"))
    assert report.unit == "month"
    assert [start for start, _ in report.timeline] == [
        moment(f"2026-{month}-01") for month in (10, 11, 12)
    ]


async def test_timeline_of_all_time_starts_with_the_first_play(plays):
    await plays.add("A", at=moment("2026-11-15"))
    report = await plays.report(0, moment("2027-01-10"))
    assert report.unit == "month"
    assert report.timeline == [
        (moment("2026-11-01"), 60),
        (moment("2026-12-01"), 0),
        (moment("2027-01-01"), 0),
    ]


ALI, VELI = (1, "Ali"), (7, "Veli")


async def test_titles(plays):
    """Each of them just reached, by the one who did it last."""
    night, plays.now = moment("2026-12-14T03:00"), moment("2026-12-13T12:00")
    for number in range(4):
        await plays.add(f"a{number}", by=ALI)
        await plays.add(f"v{number}", by=VELI)
    assert (await plays.report()).titles == Titles(None, None, None, None, None, None)
    await plays.add("a4", by=ALI)
    await plays.add("v4", by=VELI)
    found = (await plays.report()).titles
    assert found.dj == found.explorer == Person(7, "Veli", 5)

    for number in range(3):
        assert (await plays.report()).titles.night_owl is None
        await plays.add(f"a{number}", by=ALI, at=night + number)
    await plays.add("a1", by=VELI, at=moment("2026-12-14T06:00"))
    found = (await plays.report()).titles
    assert found.night_owl == Person(1, "Ali", 3) and found.dj == Person(1, "Ali", 8)
    assert found.explorer == Person(7, "Veli", 6)

    for count in range(1, 4):
        await plays.add("g", "skipped", 100.0 if count == 1 else 1.0, by=ALI, skipped_by=VELI)
        found = (await plays.report()).titles
        assert found.impatient == (Person(7, "Veli", 3) if count == 3 else None)
        assert (found.skipped is None) == (count < 3)
    assert found.skipped[0].title == "g" and found.skipped[1] == 2


async def test_obsession(plays):
    for _ in range(2):
        await plays.add("A", by=ALI)
        await plays.add("A", by=VELI)
        await plays.add("A", autoplay=True, by=(0, "Autoplay"))
    assert (await plays.report()).titles.obsession is None
    await plays.add("A", by=ALI)
    person, track = (await plays.report()).titles.obsession
    assert person == Person(1, "Ali", 3) and track.title == "A"


async def test_autoplay_and_unknown_people_earn_nothing(plays):
    for _ in range(6):
        await plays.add("A", autoplay=True, by=ALI, at=moment("2026-12-14T03:00"))
        await plays.add("B", by=(None, None), at=moment("2026-12-14T03:00"))
    assert (await plays.report()).titles == Titles(None, None, None, None, None, None)


async def test_same_person_in_the_panel_by_name(plays):
    for number in range(5):
        await plays.add(f"{number}", by=(0, "Emre" if number % 2 else "EMRE"))
    assert (await plays.report()).titles.dj == Person(0, "EMRE", 5)


async def test_new_name_of_a_person(plays):
    for name in ("Eski", "Eski", "Yeni", "Yeni", "En yeni"):
        await plays.add("A", by=(1, name))
    found = (await plays.report()).titles
    assert found.dj.name == found.obsession[0].name == "En yeni"


async def test_night_owl_of_an_interrupted_song(plays):
    start = moment("2026-12-14T23:50")
    for number in range(3):
        await plays.add("A", "stopped", 40.0, at=start + number * DAY)
        await plays.add("A", at=start + number * DAY + 1200)
        await plays.add("B", "failed", 0.0)
    assert (await plays.report()).titles.night_owl == Person(1, "Ali", 3)


async def test_report_of_nothing(plays):
    report = await plays.report(1000, 2000)
    assert report.summary == Summary(0, 0.0, 0, None, [], [], [], []) and report.timeline == []
    assert report.heatmap == [[0] * 24 for _ in range(7)]
    assert report.titles == Titles(None, None, None, None, None, None)


# --- The embed ---


def summary_of(track, name="Ali", count=3, **options):
    values = {
        "plays": 1234,
        "listened": 3725.0,
        "autoplay": 0,
        "busiest_hour": 9,
        "songs": [(track, count)] * 5,
        "artists": [(name, count)] * 5,
        "requesters": [(1, name, count)] * 5,
        "skipped": [(track, count)] * 3,
    }
    return Summary(**(values | options))


def fields(embed):
    return {field.name: field.value.splitlines() for field in embed.fields}


def test_embed_shows_everything():
    track = Track("yt:a", "*A*", url="https://www.youtube.com/watch?v=a")
    summary = summary_of(track, "V_li", autoplay=2, requesters=[(1, "V_li", 3), (0, "", 1)])
    embed = stats_embed(summary, "📊 Son 7 gün")
    assert embed.title == "📊 Son 7 gün"
    assert embed.description == "🎵 **1234** şarkı · 🎧 **1 sa 2 dk** dinleme"
    shown = fields(embed)
    link = r"[\*A\*](https://www.youtube.com/watch?v=a)"
    medals = ("🥇", "🥈", "🥉", "4.", "5.")
    assert shown == {
        "🔥 En çok çalınanlar": [f"{medal} {link} — 3×" for medal in medals],
        "🎤 En çok çalınan sanatçılar": [rf"{medal} V\_li — 3 şarkı" for medal in medals],
        "🙋 En çok şarkı açanlar": [r"🥇 V\_li — 3 şarkı", "🥈 Bilinmiyor — 1 şarkı"],
        "⏭️ En çok geçilenler": [r"• \*A\* — 3 kez"] * 3,
        "✨ Ayrıca": ["⏰ En yoğun saat: **09:00**", "📻 Autoplay **2** şarkı seçti"],
    }


def test_embed_leaves_out_what_there_is_not():
    summary = summary_of(Track("yt:a", "A"), artists=[], requesters=[], skipped=[], listened=59.0)
    embed = stats_embed(summary, "📊")
    assert list(fields(embed)) == ["🔥 En çok çalınanlar", "✨ Ayrıca"]
    assert fields(embed)["🔥 En çok çalınanlar"][0] == "🥇 A — 3×"
    assert "**0 dk**" in embed.description


@pytest.mark.parametrize(
    "url",
    [
        "https://user:pass@example.com/a.mp3?token=geheim",
        "https://example.com/a_(1).mp3",  # would end the link too early
        "https://example.com/" + "a" * 300,
        "javascript:alert(1)",
    ],
)
def test_embed_links_only_what_is_safe(url):
    for title in ("A", url):
        embed = stats_embed(summary_of(Track("url:x", title, url=url)), "📊")
        (line, *_) = fields(embed)["🔥 En çok çalınanlar"]
        assert "](" not in line and "geheim" not in line and "pass" not in line


def test_embed_fits_with_long_titles():
    nasty, link = "*_" * 150, "https://x/" + "a" * 90
    long_link = "https://x/" + "a" * 380
    tracks = [
        Track("yt:x", nasty, nasty, url=link),
        Track("url:y", link, url=link),
        Track("url:z", long_link, url=long_link),
    ]
    for track in tracks:
        summary = summary_of(track, nasty, count=1_000_000, autoplay=1_000_000, listened=1e10)
        embed = stats_embed(summary, "📊 Tüm zamanlar")
        assert len(embed) <= 6000 and len(embed.fields) == 5
        assert all(0 < len(field.value) <= 1024 for field in embed.fields)


# --- The command ---


class FakeStats:
    def __init__(self, summary):
        self.summary_, self.asked = summary, []

    async def summary(self, *asked):
        self.asked.append(asked)
        return self.summary_


@pytest.fixture
async def rig(monkeypatch):
    monkeypatch.setattr(library_cog, "time", lambda: 100.0 * DAY)
    rig = DiscordRig()
    rig.stats = rig.library_cog._stats = FakeStats(summary_of(Track("yt:a", "A"), "@everyone"))
    await rig.cog.cog_load()
    yield rig
    await rig.close()


def test_stats_is_registered():
    command = DiscordRig().library_cog.stats
    (option,) = command.body.options
    assert option.name == "period" and not option.required
    assert [choice.name for choice in option.choices] == [
        "son 7 gün",
        "son 30 gün",
        "tüm zamanlar",
    ]
    assert command.body.contexts == disnake.InteractionContextTypes(guild=True)


async def test_periods(rig):
    await rig.settings.set(GUILD, "timezone", "Asia/Tokyo")
    inter = rig.inter()
    await call_param_func(rig.library_cog.stats.callback, inter, rig.library_cog)  # the default
    assert inter.names == ["defer", "edit"] and not inter.log[0][1]["ephemeral"]
    assert inter.last["embed"].title == "📊 Son 7 gün"
    assert inter.last["allowed_mentions"].to_dict() == {"parse": []}
    month = await rig.run("stats", period="month")
    ever = await rig.run("stats", period="all")
    assert month.last["embed"].title == "📊 Son 30 gün"
    assert ever.last["embed"].title == "📊 Tüm zamanlar"
    now = 100.0 * DAY
    assert rig.stats.asked == [
        (GUILD, since, now, "Asia/Tokyo") for since in (93 * DAY, 70 * DAY, 0)
    ]


async def test_empty_period_has_its_own_text(rig):
    rig.stats.summary_ = Summary(0, 12.0, 0, None, [], [], [], [])
    embed = (await rig.run("stats", period="week")).last["embed"]
    assert embed.title == "📊 Son 7 gün" and embed.fields == []
    assert embed.description == "Bu dönemde hiç şarkı çalınmadı. 🤫"
