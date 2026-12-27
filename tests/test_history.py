import pytest

from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.history import Heard, History
from eca_bot.storage.recorder import upsert_track

GUILD = 5
_INSERT = """INSERT INTO plays (guild_id, track_key, requester_id, requester_name, autoplay,
        listened, reason, ended_at)
    VALUES (?, ?, 1, ?, 0, ?, ?, ?)"""


class Played:
    """A database to fill with plays, each a second after the one before, and its history."""

    def __init__(self, db):
        self.db = db
        self.history = History(db)
        self.now = 1000.0

    async def add(
        self, title, reason="ended", *, by="Ali", guild_id=GUILD, listened=60.0, artist=""
    ):
        self.now += 1
        track, now = Track(f"yt:{title}", title, artist, 200, f"https://y/{title}"), self.now

        def write(con):
            upsert_track(con, track)
            con.execute(_INSERT, (guild_id, track.key, by, listened, reason, now))

        await self.db.run(write)
        return track

    async def titles(self, query="", **options):
        songs, _ = await self.history.page(GUILD, query, **options)
        return [(heard.track.title, heard.times) for heard in songs]


@pytest.fixture
async def played(tmp_path):
    db = await Database.open(tmp_path / "bot.db")
    yield Played(db)
    await db.close()


async def test_each_song_is_listed_once(played):
    a = await played.add("A", artist="Sanatçı")
    b = await played.add("B")
    await played.add("A", by="Veli", artist="Sanatçı")
    assert await played.history.page(GUILD) == (
        [Heard(a, "Veli", 1003.0, 2), Heard(b, "Ali", 1002.0, 1)],
        1,
    )


async def test_track_by_its_key(played):
    a = await played.add("A", guild_id=6)
    assert await played.history.track(a.key) == a
    assert await played.history.track("yt:B") is None
    assert await played.history.track("\ud800") is None  # nothing like that can be stored


async def test_links_are_the_songs_of_other_pages(played):
    await played.add("A")
    link = Track("url:https://example.com/a?b=1", "Link")
    await played.db.run(lambda con: upsert_track(con, link))
    assert await played.history.links() == [link]


async def test_plays_without_a_known_requester(played):
    await played.add("A", by=None)
    ((heard,), _) = await played.history.page(GUILD)
    assert heard.requester_name == ""


async def test_other_guilds_are_not_shown(played):
    await played.add("A")
    await played.add("A", guild_id=6)
    await played.add("B", guild_id=6)
    assert await played.titles() == [("A", 1)]


async def test_song_that_failed_at_once_was_not_played(played):
    await played.add("A", "failed", listened=0.0)
    await played.add("B", "failed", listened=30.0)
    assert await played.titles() == [("B", 1)]


@pytest.mark.parametrize(
    ("plays", "times"),
    [
        (["A stopped", "A stopped", "A ended"], 1),  # it went on, two times
        (["A stopped", "A stopped"], 1),
        (["A ended", "A ended"], 2),
        (["A stopped", "B ended", "A ended"], 2),  # another song in between
        (["A stopped", "A ended", "A stopped", "A ended"], 2),
        (["A stopped", "B failed", "A ended"], 1),  # what failed at once does not count
        (["A stopped", "A failed"], 1),
    ],
)
async def test_interrupted_song_is_one_play(played, plays, times):
    for play in plays:
        title, reason = play.split()
        await played.add(title, reason, listened=0.0 if reason == "failed" else 60.0)
        await played.add("X", guild_id=6)  # what happens elsewhere does not matter
    assert ("A", times) in await played.titles()


async def test_plays_of_the_same_moment_are_in_the_order_of_their_ids(played):
    for title, by in (("A", "Ali"), ("B", "Ali"), ("C", "Ali"), ("A", "Veli"), ("B", "Can")):
        played.now = 1000.0
        await played.add(title, by=by)
    songs, _ = await played.history.page(GUILD)
    assert [(heard.track.title, heard.requester_name) for heard in songs] == [
        ("B", "Can"),
        ("A", "Veli"),
        ("C", "Ali"),
    ]
    assert await played.titles(size=1, number=1) == [("A", 2)]


async def test_older_plays_can_have_higher_ids(played):
    await played.add("A", by="Veli")
    played.now = 500.0
    await played.add("A", "stopped")
    await played.add("B")
    await played.add("A", "stopped")  # went on with the first row
    songs, _ = await played.history.page(GUILD)
    assert [(heard.track.title, heard.requester_name, heard.times) for heard in songs] == [
        ("A", "Veli", 2),
        ("B", "Ali", 1),
    ]


async def test_search_ignores_case_and_marks(played):
    await played.add("ŞARKI")
    await played.add("Yaz", artist="Işın Karaca")
    await played.add("100% aşk")
    await played.add("a_b")
    await played.add("axb")
    assert await played.titles("sarki") == [("ŞARKI", 1)]
    assert await played.titles("  IŞIN   karaca ") == [("Yaz", 1)]
    assert await played.titles("%") == [("100% aşk", 1)]
    assert await played.titles("a_b") == [("a_b", 1)]
    assert await played.titles("yok") == []
    assert len(await played.titles("  ")) == 5


async def test_every_word_is_found_in_title_or_artist(played):
    await played.add("Kara  Sevda", artist="Barış Manço")
    await played.add("Sevda Çiçeği", artist="Sezen Aksu")
    await played.add("Kara", artist="Sevda Ekibi")
    both = [("Kara", 1), ("Kara  Sevda", 1)]
    assert await played.titles("barış manço kara sevda") == [("Kara  Sevda", 1)]
    assert await played.titles("SEVDA  baris") == [("Kara  Sevda", 1)]
    assert await played.titles("kara sevda") == await played.titles(" sevda\tkara ") == both
    assert await played.titles("kara sezen") == []  # each has one of the two
    assert await played.titles("karasevda") == []
    assert await played.titles("kara " * 1200) == both


async def test_pages(played):
    assert await played.history.page(GUILD) == ([], 1)
    for number in range(5):
        await played.add(f"{number}")
    assert await played.titles(size=2) == [("4", 1), ("3", 1)]
    assert await played.titles(size=2, number=2) == [("0", 1)]
    songs, pages = await played.history.page(GUILD, size=2, number=9)  # past the end: the last
    assert ([heard.track.title for heard in songs], pages) == (["0"], 3)
