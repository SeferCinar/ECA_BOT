"""Favorites and the songs that autoplay leaves out."""

import asyncio
import sqlite3

import pytest

from eca_bot.core.blocks import Blocks
from eca_bot.core.tracks import public_key
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.marks import SHARED, MarkStore
from eca_bot.storage.recorder import upsert_track
from eca_bot.storage.schema import MIGRATIONS

GUILD, OTHER = 5, 6
ALI, VELI = 1, 7
SECRET = "url:https://example.com/a.mp3?token=abc"  # the panel knows it by another key


def track(name):
    return Track(f"yt:{name}", name, "Sanatçı", 200, f"https://youtu.be/{name}", "", "youtube")


A, B, C = map(track, "ABC")
LINK = Track(SECRET, "Kayıt", url=SECRET.removeprefix("url:"))


@pytest.fixture
async def db(tmp_path):
    database = await Database.open(tmp_path / "eca.db")
    yield database
    await database.close()


@pytest.fixture
def marks(db):
    return MarkStore(db)


async def rows(db, sql):
    return await db.run(lambda con: con.execute(sql).fetchall())


# --- The upgrade ---


async def test_upgrade_from_version_2_keeps_everything(tmp_path):
    path = tmp_path / "eca.db"
    con = sqlite3.connect(path)
    for statement in (*MIGRATIONS[0], *MIGRATIONS[1]):
        con.execute(statement)
    con.execute("PRAGMA user_version = 2")
    upsert_track(con, A)
    con.execute("INSERT INTO settings VALUES (5, 'volume', '30')")
    con.execute("INSERT INTO playlists VALUES (1, 5, 'Ad', 'ad', 'saved', NULL, 0)")
    con.execute("INSERT INTO playlist_items VALUES (1, 1, 'yt:A')")
    con.commit()
    con.close()

    database = await Database.open(path)
    assert await rows(database, "PRAGMA user_version") == [(3,)]
    assert await rows(database, "SELECT key, title FROM tracks") == [("yt:A", "A")]
    assert await rows(database, "SELECT * FROM settings") == [(5, "volume", "30")]
    assert await rows(database, "SELECT * FROM playlist_items") == [(1, 1, "yt:A")]
    assert await MarkStore(database).add_favorite(GUILD, ALI, A, 9)
    await database.close()

    con = sqlite3.connect(tmp_path / "eca.db.before-3")
    assert con.execute("PRAGMA user_version").fetchone() == (2,)
    assert con.execute("SELECT key FROM tracks").fetchall() == [("yt:A",)]
    con.close()


# --- Favorites ---


async def test_favorites_are_newest_first_and_apart_by_owner(marks):
    for owner, song in (ALI, A), (VELI, B), (ALI, C), (SHARED, B), (ALI, B):
        assert await marks.add_favorite(GUILD, owner, song, 9) is True
    assert await marks.favorites(GUILD, ALI) == [B, C, A]
    assert await marks.favorites(GUILD, VELI) == [B]
    assert await marks.favorites(GUILD, SHARED) == [B]
    assert await marks.favorites(OTHER, ALI) == []
    assert await marks.remove_favorite(GUILD, ALI, B.key) == B
    assert await marks.favorites(GUILD, ALI) == [C, A]
    assert await marks.favorites(GUILD, VELI) == await marks.favorites(GUILD, SHARED) == [B]


async def test_favorite_twice_and_over_the_limit(db, marks):
    assert await marks.add_favorite(GUILD, ALI, A, 2) is True
    assert await marks.add_favorite(GUILD, ALI, B, 2) is True
    assert await marks.add_favorite(GUILD, ALI, A, 2) is False  # also if the list is full
    assert await marks.add_favorite(GUILD, ALI, C, 2) is None
    assert await rows(db, "SELECT count(*) FROM favorites") == [(2,)]
    assert await marks.add_favorite(GUILD, VELI, C, 2) is True  # the limit is for each owner


@pytest.mark.parametrize("key", [SECRET, public_key(SECRET)])
async def test_favorite_is_removed_by_either_key(marks, key):
    assert key == SECRET or key.startswith("url#")
    await marks.add_favorite(GUILD, SHARED, LINK, 9)
    assert await marks.remove_favorite(GUILD, SHARED, "yt:A") is None
    assert await marks.remove_favorite(GUILD, SHARED, key) == LINK
    assert await marks.remove_favorite(GUILD, SHARED, key) is None


# --- Blocks ---


async def test_blocks_are_newest_first_and_apart_by_guild(marks):
    blocks = Blocks(marks)
    for guild_id, song in (GUILD, A), (OTHER, B), (GUILD, LINK):
        assert await blocks.set(guild_id, song, True) is True
    assert await blocks.set(GUILD, A, True) is False
    assert await blocks.tracks(GUILD) == [LINK, A]
    assert await blocks.tracks(OTHER) == [B]
    assert blocks.has(GUILD, A.key) and not blocks.has(OTHER, A.key)
    assert await blocks.set(GUILD, A, False) is True
    assert await blocks.set(GUILD, A, False) is False
    assert not blocks.has(GUILD, A.key) and await blocks.tracks(GUILD) == [LINK]


async def test_blocks_come_back_after_a_restart(marks):
    broken = Track("file:\ud800.mp3", "Bozuk ad")  # it cannot be stored as it is
    earlier = Blocks(marks)
    for song in (A, broken):
        await earlier.set(GUILD, song, True)
        assert earlier.has(GUILD, song.key)
    blocks = Blocks(marks)
    assert not blocks.has(GUILD, A.key)
    await blocks.load()
    assert blocks.has(GUILD, A.key) and blocks.has(GUILD, broken.key)
    assert not blocks.has(GUILD, B.key) and not blocks.has(OTHER, A.key)


async def test_unreadable_blocks_do_not_stop_the_bot(db, marks, caplog):
    await marks.set_block(GUILD, A, True)
    await db.run(lambda con: con.execute("ALTER TABLE autoplay_blocks RENAME TO away"))
    blocks = Blocks(marks)
    await blocks.load()
    assert not blocks.has(GUILD, A.key)
    assert "autoplay" in caplog.text
    await db.run(lambda con: con.execute("ALTER TABLE away RENAME TO autoplay_blocks"))
    # The database has it already, but for everybody else it is new.
    assert await blocks.set(GUILD, A, True) is True and blocks.has(GUILD, A.key)


async def test_failed_change_leaves_the_memory_as_it_was(db, marks):
    blocks = Blocks(marks)
    await blocks.set(GUILD, A, True)
    await db.run(lambda con: con.execute("DROP TABLE autoplay_blocks"))
    for song, on in (B, True), (A, False):
        with pytest.raises(sqlite3.OperationalError):
            await blocks.set(GUILD, song, on)
    assert blocks.has(GUILD, A.key) and not blocks.has(GUILD, B.key)


class SlowStore(MarkStore):
    """The first answer comes only after `go`, although the change is `written`."""

    def __init__(self, db):
        super().__init__(db)
        self.written, self.go = asyncio.Event(), asyncio.Event()

    async def set_block(self, guild_id, track, on):
        first = not self.written.is_set()
        changed = await super().set_block(guild_id, track, on)
        self.written.set()
        if first:
            await self.go.wait()
        return changed


async def test_two_changes_at_once_leave_memory_and_database_the_same(db):
    store = SlowStore(db)
    blocks = Blocks(store)
    async with asyncio.timeout(5):
        first = asyncio.create_task(blocks.set(GUILD, A, True))
        await store.written.wait()
        second = asyncio.create_task(blocks.set(GUILD, A, False))
        await asyncio.wait({second}, timeout=0.05)
        store.go.set()
        assert await first is True and await second is True
    assert await blocks.tracks(GUILD) == [] and not blocks.has(GUILD, A.key)


async def test_change_of_a_cancelled_caller_reaches_the_memory(db):
    store = SlowStore(db)
    blocks = Blocks(store)
    async with asyncio.timeout(5):
        caller = asyncio.create_task(blocks.set(GUILD, A, True))
        await store.written.wait()
        caller.cancel()
        await asyncio.wait({caller})
        store.go.set()
        assert await blocks.set(GUILD, A, True) is False  # after the one before
    assert caller.cancelled() and blocks.has(GUILD, A.key)
