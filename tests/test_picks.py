"""What the server is offered, by what it listens to."""

import asyncio
import random
from pathlib import Path

import pytest

from eca_bot.core.blocks import Blocks
from eca_bot.core.errors import UserError
from eca_bot.core.picks import DAY, MAX_BY_ARTIST, MIX, RETRY_SECONDS, SHELF, Picks
from eca_bot.model import Priority, Track
from eca_bot.storage.db import Database
from eca_bot.storage.marks import SHARED, MarkStore
from eca_bot.storage.meta import Meta
from eca_bot.storage.recorder import upsert_track
from eca_bot.storage.taste import Taste
from eca_bot.youtube.errors import YouTubeError

GUILD = 5
MIXED, FORGOTTEN = "Sizin için", "Uzun zamandır çalmadıklarınız"
_INSERT = """INSERT INTO plays (guild_id, track_key, requester_id, requester_name, autoplay,
        listened, reason, ended_at)
    VALUES (?, ?, 1, 'Ali', ?, 60, ?, ?)"""


def song(name, artist=None, key=None):
    return Track(key or f"yt:{name}", name, name if artist is None else artist, 200)


def like(name, count=30):
    """What YouTube finds similar to `name`, all by different artists."""
    return [song(f"{name}{number}") for number in range(count)]


class YouTube:
    def __init__(self):
        self.radios = {}
        self.asked = []
        self.failures = {}
        self.gate = asyncio.Event()
        self.gate.set()

    async def related(self, video_id, limit, priority):
        self.asked.append(video_id)
        assert priority is Priority.BROWSE
        await self.gate.wait()
        if video_id in self.failures:
            raise self.failures[video_id]
        return self.radios.get(video_id, like(video_id))[:limit]


class Bench:
    def __init__(self, db):
        self.db = db
        self.now = 1_800_000_000.0
        self.youtube = YouTube()
        self.marks = MarkStore(db)
        self.blocks = Blocks(self.marks)
        self.restart()

    def restart(self):
        self.picks = Picks(
            Taste(self.db),
            self.marks,
            self.blocks,
            self.youtube,
            Meta(self.db),
            clock=lambda: self.now,
            rng=random.Random(1),
        )

    async def play(self, *tracks, times=1, days_ago=1.0, autoplay=False, reason="ended"):
        def write(con):
            for track in tracks:
                upsert_track(con, track)
                for number in range(times):
                    ended = self.now - days_ago * DAY + number
                    con.execute(_INSERT, (GUILD, track.key, autoplay, reason, ended))

        await self.db.run(write)

    async def shelves(self, **options):
        made = await self.picks.of(GUILD, **options)
        return {shelf.title: [track.title for track in shelf.tracks] for shelf in made.shelves}

    async def offered(self):
        return [title for titles in (await self.shelves()).values() for title in titles]


@pytest.fixture
async def bench():
    db = await Database.open(Path(":memory:"))
    yield Bench(db)
    await db.close()


async def test_shelves_of_a_server(bench):
    await bench.play(song("A"), times=3)
    await bench.play(song("B"), times=2)
    await bench.play(*(song(f"old{number}") for number in range(5)), times=2, days_ago=40)
    shelves = await bench.shelves()
    assert list(shelves) == [MIXED, "A dinlediğiniz için", "B dinlediğiniz için", FORGOTTEN]
    assert shelves[MIXED][:2] == ["A0", "B0"]
    assert sorted(shelves[FORGOTTEN]) == [f"old{number}" for number in range(5)]
    assert sorted(bench.youtube.asked) == ["A", "B"]


async def test_each_shelf_has_other_songs_and_an_end(bench):
    await bench.play(*(song(name) for name in "ABCDEF"), times=2)
    for name in "ABCDEF":
        bench.youtube.radios[name] = like(name, 40)
    shelves = await bench.shelves()
    assert len(shelves) == 4
    assert len(shelves[MIXED]) == MIX
    assert all(len(titles) == SHELF for title, titles in shelves.items() if title != MIXED)
    every = [title for titles in shelves.values() for title in titles]
    assert len(set(every)) == len(every)


async def test_what_several_songs_lead_to_comes_first(bench):
    await bench.play(song("A"), song("B"), times=2)
    common = song("Ortak")
    bench.youtube.radios |= {"A": [*like("A"), common], "B": [*like("B"), common]}
    assert (await bench.shelves())[MIXED][0] == "Ortak"


async def test_songs_of_people_count_more_than_those_of_autoplay(bench):
    autoplay = [song(f"auto{number}") for number in range(20)]
    await bench.play(*autoplay, times=2, autoplay=True)
    await bench.play(song("Bizim1"), song("Bizim2"), song("Bizim3"))
    await bench.shelves()
    assert {"Bizim1", "Bizim2", "Bizim3"} <= set(bench.youtube.asked)
    assert len(bench.youtube.asked) == 6


async def test_shared_favorites_count_without_a_play(bench):
    await bench.marks.add_favorite(GUILD, SHARED, song("Favori"), 500)
    await bench.marks.add_favorite(GUILD, 7, song("Özel"), 500)
    assert MIXED in await bench.shelves()
    assert bench.youtube.asked == ["Favori"]


async def test_one_artist_does_not_take_all(bench):
    await bench.play(*(song(f"R{number}", "Rihanna") for number in range(5)), times=5)
    await bench.play(song("B"))
    bench.youtube.radios["B"] = [song(f"x{number}", "Biri") for number in range(9)]
    shelves = await bench.shelves()
    assert sorted(bench.youtube.asked)[0] == "B"
    assert len(bench.youtube.asked) == 3
    assert sum(title.startswith("x") for title in shelves[MIXED]) == MAX_BY_ARTIST


async def test_what_is_not_offered(bench):
    await bench.play(song("A"), times=5)
    await bench.play(song("yeni"), autoplay=True)
    await bench.play(song("sevilmeyen"), reason="skipped", times=2, days_ago=50)
    await bench.blocks.set(GUILD, song("yasak"), True)
    names = ("A", "yeni", "sevilmeyen", "yasak")
    other_video = song("YENİ", "yeni", key="yt:baska")
    bench.youtube.radios["A"] = [*map(song, names), other_video, *like("A")]
    bench.youtube.radios["yeni"] = like("yeni")
    assert not {*names, "YENİ"} & set(await bench.offered())


async def test_a_song_that_is_skipped_or_blocked_leads_nowhere(bench):
    await bench.play(song("A"))
    await bench.play(song("gec"), times=3)
    await bench.play(song("gec"), times=4, reason="skipped")
    await bench.play(song("yasak"), times=9)
    await bench.blocks.set(GUILD, song("yasak"), True)
    await bench.shelves()
    assert bench.youtube.asked == ["A"]


async def test_a_song_blocked_later_is_gone_at_once(bench):
    await bench.play(song("A"))
    assert "A0" in await bench.offered()
    await bench.blocks.set(GUILD, song("A0"), True)
    assert "A0" not in await bench.offered()
    assert bench.youtube.asked == ["A"]


async def test_files_and_links_are_left_out(bench):
    await bench.play(song("dosya", key="file:dosya.mp3"), song("link", key="url:https://x/a?k=1"))
    await bench.play(song("eski", key="file:eski.mp3"), times=3, days_ago=50)
    assert await bench.shelves() == {}
    assert bench.youtube.asked == []


async def test_a_quiet_month_is_made_up_for_by_older_songs(bench):
    await bench.play(song("A"), times=2, days_ago=90)
    assert MIXED in await bench.shelves()
    assert bench.youtube.asked == ["A"]


async def test_nothing_played_is_asked_about_again(bench):
    assert await bench.shelves() == {}
    await bench.play(song("A"))
    assert MIXED in await bench.shelves()


async def test_once_a_day_also_over_a_restart(bench):
    await bench.play(song("A"))
    first = await bench.picks.of(GUILD)
    bench.now += DAY - 1
    bench.restart()
    assert await bench.picks.of(GUILD) == first
    assert bench.youtube.asked == ["A"]
    bench.now += 1
    await bench.shelves()
    assert bench.youtube.asked == ["A"] * 2


async def test_two_people_ask_once(bench):
    await bench.play(song("A"))
    bench.youtube.gate.clear()
    asking = [asyncio.create_task(bench.shelves()) for _ in range(3)]
    while not bench.youtube.asked:
        await asyncio.sleep(0)
    asking[0].cancel()  # whoever closes the page does not take it away from the others
    bench.youtube.gate.set()
    assert await asking[1] == await asking[2] != {}
    assert bench.youtube.asked == ["A"]


async def test_renewed_on_request_but_not_all_the_time(bench):
    await bench.play(song("A"))
    await bench.shelves()
    with pytest.raises(UserError, match="daha yeni"):
        await bench.picks.of(GUILD, renew=True)
    bench.now += 60
    await bench.shelves(renew=True)
    assert bench.youtube.asked == ["A"] * 2


async def test_one_failure_does_not_matter(bench):
    await bench.play(song("A"), song("B"))
    bench.youtube.failures["A"] = YouTubeError("network", "x")
    assert (await bench.shelves())[MIXED][0] == "B0"


async def test_without_youtube_the_old_ones_stay(bench):
    await bench.play(song("A"))
    old = await bench.shelves()
    bench.youtube.failures["A"] = YouTubeError("network", "x")
    bench.now += DAY
    assert await bench.shelves() == old
    assert await bench.shelves() == old
    assert len(bench.youtube.asked) == 2  # not for every page that is opened
    with pytest.raises(YouTubeError):  # whoever asks for new ones is told
        await bench.picks.of(GUILD, renew=True)
    bench.youtube.failures.clear()
    bench.now += RETRY_SECONDS
    await bench.shelves()
    assert len(bench.youtube.asked) == 4


async def test_the_first_time_a_failure_is_told_and_not_kept(bench):
    await bench.play(song("A"))
    bench.youtube.failures["A"] = YouTubeError("network", "x")
    with pytest.raises(YouTubeError):
        await bench.shelves()
    bench.youtube.failures.clear()
    assert MIXED in await bench.shelves()


@pytest.mark.parametrize("value", ["", "[]", '{"made_at": 1}', '{"made_at": "x", "shelves": [3]}'])
async def test_what_was_kept_cannot_be_read(bench, value):
    await Meta(bench.db).set(f"picks:{GUILD}", value)
    await bench.play(song("A"))
    assert MIXED in await bench.shelves()
