import asyncio
import dataclasses
import json
import logging
import sqlite3
import threading
import time

import pytest

from eca_bot.core.events import EventBus
from eca_bot.model import QueueItem, Requester, Stream, Track
from eca_bot.player.announcer import Announcer
from eca_bot.player.records import Play
from eca_bot.storage import db as db_module
from eca_bot.storage import recorder as recorder_module
from eca_bot.storage.db import Database
from eca_bot.storage.recorder import Recorder

TRACK = Track(
    key="yt:abc",
    title="Şarkı",
    artist="Sanatçı",
    duration=200,
    url="https://www.youtube.com/watch?v=abc",
    thumbnail="https://i.ytimg.com/abc.jpg",
)

ALI = Requester(7, "Ali")


@pytest.fixture
async def db(tmp_path):
    database = await Database.open(tmp_path / "data" / "bot.db")
    yield database
    await database.close()


@pytest.fixture
def bus():
    return EventBus()


@pytest.fixture
async def recorder(db, bus):
    result = Recorder(db, bus)
    yield result
    await result.close()


async def rows(db, sql, *args):
    return await db.run(lambda con: con.execute(sql, args).fetchall())


async def count(db, table):
    return (await rows(db, f"SELECT count(*) FROM {table}"))[0][0]


def end_play(bus, track=TRACK, *, listened=12.5, reason="skipped", by=ALI):
    item = QueueItem(track, Requester(5, "Veli"))
    Announcer(bus, 1).ended(Play(item, heard=listened), reason, by)
    return item


def counted_runs(db, monkeypatch):
    calls, run = [], db.run

    async def counting(fn):
        calls.append(fn)
        return await run(fn)

    monkeypatch.setattr(db, "run", counting)
    return calls


async def break_writes(db):
    await db.run(
        lambda con: con.execute(
            "CREATE TRIGGER broken BEFORE INSERT ON events "
            "BEGIN SELECT RAISE(ABORT, 'disk full'); END"
        )
    )


async def repair_writes(db):
    await db.run(lambda con: con.execute("DROP TRIGGER broken"))


# --- Database ---


async def test_migration_is_repeatable(tmp_path):
    path = tmp_path / "new" / "bot.db"
    for _ in range(2):
        database = await Database.open(path)
        assert await rows(database, "PRAGMA user_version") == [(1,)]
        await database.close()


async def test_connection_settings(db):
    expected = {"journal_mode": "wal", "synchronous": 1, "foreign_keys": 1, "busy_timeout": 5000}
    for name, value in expected.items():
        assert await rows(db, f"PRAGMA {name}") == [(value,)], name


async def test_run_uses_one_thread_that_is_not_the_loop(db):
    threads = {await db.run(lambda con: threading.get_ident()) for _ in range(5)}
    assert len(threads) == 1
    assert threading.get_ident() not in threads


async def test_run_rolls_back_on_error(db):
    def half_done(con):
        con.execute("INSERT INTO tracks (key, title) VALUES ('k', 't')")
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        await db.run(half_done)
    assert await count(db, "tracks") == 0


async def test_cancelled_run_still_finishes(db):
    entered, release = threading.Event(), threading.Event()

    def slow(con):
        entered.set()
        release.wait(5)
        con.execute("INSERT INTO tracks (key, title) VALUES ('slow', 't')")

    def queued(con):
        con.execute("INSERT INTO tracks (key, title) VALUES ('queued', 't')")

    tasks = [asyncio.create_task(db.run(slow)), asyncio.create_task(db.run(queued))]
    await asyncio.to_thread(entered.wait, 5)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    release.set()
    assert await rows(db, "SELECT key FROM tracks ORDER BY key") == [("queued",), ("slow",)]


async def test_failed_migration_leaves_no_trace(tmp_path, monkeypatch):
    broken = ("CREATE TABLE extra (x)", "not sql")
    monkeypatch.setattr(db_module, "MIGRATIONS", (*db_module.MIGRATIONS, broken))
    path = tmp_path / "bot.db"
    with pytest.raises(sqlite3.OperationalError):
        await Database.open(path)
    con = sqlite3.connect(path)
    assert con.execute("PRAGMA user_version").fetchone() == (1,)
    assert con.execute("SELECT count(*) FROM sqlite_master WHERE name = 'extra'").fetchone() == (0,)
    con.close()


async def test_newer_schema_is_refused_and_untouched(tmp_path):
    path = tmp_path / "bot.db"
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version = 99")
    con.close()
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="99"):
        await Database.open(path)
    assert path.read_bytes() == before


async def test_close_twice_then_run_fails(tmp_path):
    database = await Database.open(tmp_path / "bot.db")
    await asyncio.gather(database.close(), database.close())
    await database.close()
    with pytest.raises(RuntimeError, match="closed"):
        await database.run(lambda con: None)


# --- Plays and tracks ---


async def test_play_ended_writes_track_and_play(db, bus, recorder):
    item = end_play(bus)
    await recorder.flush()
    assert await rows(db, "SELECT * FROM tracks") == [dataclasses.astuple(TRACK)]
    (play,) = await rows(
        db,
        "SELECT guild_id, track_key, requester_id, requester_name, autoplay, skipped_by_id, "
        "skipped_by_name, listened, reason, ended_at FROM plays",
    )
    assert play[:9] == (1, "yt:abc", 5, "Veli", 0, 7, "Ali", 12.5, "skipped")
    ((ts, kind, op, data),) = await rows(db, "SELECT ts, kind, op, data FROM events")
    assert (play[9], kind, op) == (ts, "play_ended", item.id)
    assert json.loads(data)["track"]["title"] == "Şarkı"
    assert "Sanatçı" in data  # not escaped


async def test_only_a_skip_names_who_skipped(db, bus, recorder):
    end_play(bus, reason="stopped")
    await recorder.flush()
    assert await rows(db, "SELECT skipped_by_id, skipped_by_name FROM plays") == [(None, None)]


async def test_unheard_song_is_not_a_play(db, bus, recorder):
    end_play(bus, listened=0.0, reason="failed", by=None)
    await recorder.flush()
    assert (await count(db, "plays"), await count(db, "events")) == (0, 1)


async def test_metadata_update_keeps_known_artist(db, bus, recorder):
    end_play(bus)
    end_play(bus, Track("yt:abc", "Yeni ad", artist="", duration=None, url="", thumbnail=""))
    await recorder.flush()
    (track,) = await rows(db, "SELECT * FROM tracks")
    assert track == dataclasses.astuple(dataclasses.replace(TRACK, title="Yeni ad"))
    assert await count(db, "plays") == 2


async def test_play_ended_is_written_immediately(db, bus, recorder):
    end_play(bus)
    await asyncio.sleep(0)  # lets the background flush hand its work to the database
    assert await count(db, "plays") == 1


# --- Events ---


async def test_events_are_batched(db, bus, recorder, monkeypatch):
    calls = counted_runs(db, monkeypatch)
    for number in range(100):
        bus.emit("track_added", f"{number}", guild_id=1)
    assert calls == []
    await recorder.flush()
    assert len(calls) == 1
    assert await count(db, "events") == 100


async def test_nothing_pending_means_no_write(db, bus, recorder, monkeypatch):
    calls = counted_runs(db, monkeypatch)
    await recorder.flush()
    bus.emit("player_changed", "değişti", level="debug")
    await recorder.flush()
    assert calls == []


async def test_player_changed_is_not_stored(db, bus, recorder):
    Announcer(bus, 1).changed()
    await recorder.flush()
    assert await count(db, "events") == 0


async def test_secrets_are_redacted_and_odd_data_is_kept(db, bus, recorder):
    stream = Stream("https://cdn.example/x?sig=SECRET1", {"Cookie": "SECRET2"}, TRACK, None)
    bus.emit(
        "track_failed",
        "açılamadı: https://user:SECRET3@host/a?signature=SECRET4",
        error="Cookie: SECRET5",
        nested={"urls": ["https://h/a?sig=SECRET6"], (1, 2): {3}},
        stream=stream,
        thing=ValueError("sig=SECRET7"),
        broken="\udcff",
    )
    loop = []
    loop.append(loop)
    bus.emit("odd", "döngü", loop=loop)
    await recorder.flush()
    stored = await rows(db, "SELECT message, data FROM events ORDER BY id")
    assert len(stored) == 2
    assert "SECRET" not in str(stored)
    data = json.loads(stored[0][1])
    assert data["nested"] == {"urls": ["https://h/a"], "(1, 2)": [3]}
    assert data["stream"]["track"]["key"] == "yt:abc"
    assert data["thing"] == "sig=..."


async def test_recent_events(db, bus, recorder):
    bus.emit("a", "debug", level="debug", guild_id=1)
    bus.emit("b", "info", guild_id=1, op="x", track=TRACK)
    bus.emit("c", "other guild", level="error", guild_id=2)
    bus.emit("d", "no guild", level="warning")
    events = await recorder.recent_events(1)
    assert [e.message for e in events] == ["no guild", "info"]
    assert (events[1].op, events[1].kind, events[1].guild_id) == ("x", "b", 1)
    assert events[1].data["track"]["title"] == "Şarkı"
    assert [e.message for e in await recorder.recent_events(1, min_level="warning")] == ["no guild"]
    assert [e.message for e in await recorder.recent_events(1, 1, "debug")] == ["no guild"]
    assert len(await recorder.recent_events(1, min_level="debug")) == 3


# --- Failing database ---


async def test_failure_keeps_rows_without_duplicates(db, bus, recorder, caplog):
    await break_writes(db)
    end_play(bus)
    await recorder.flush()
    await recorder.flush()
    assert (await count(db, "plays"), await count(db, "events")) == (0, 0)
    assert [r.levelno for r in caplog.records] == [logging.ERROR]
    bus.emit("track_added", "sonra")
    await repair_writes(db)
    await asyncio.gather(recorder.flush(), recorder.flush())
    assert (await count(db, "plays"), await count(db, "tracks")) == (1, 1)
    assert await rows(db, "SELECT kind FROM events ORDER BY id") == [
        ("play_ended",),
        ("track_added",),
    ]


async def test_pending_rows_are_limited(db, bus, recorder, caplog, monkeypatch):
    monkeypatch.setattr(recorder_module, "PENDING_LIMIT", 10)
    await break_writes(db)
    for number in range(25):
        bus.emit("track_added", f"{number}")
        if number % 5 == 0:
            await recorder.flush()
    await repair_writes(db)
    await recorder.flush()
    stored = await rows(db, "SELECT message FROM events ORDER BY id")
    assert [m for (m,) in stored] == [f"{number}" for number in range(15, 25)]
    dropped = [r for r in caplog.records if "dropped" in r.getMessage()]
    assert [r.args for r in dropped] == [(15,)]


async def test_closed_database_does_not_raise(db, bus, recorder, caplog):
    await db.close()
    bus.emit("track_added", "eklendi")
    await recorder.flush()
    await recorder.prune()
    await recorder.close()
    assert "closed" in caplog.text


# --- Pruning and lifecycle ---


async def test_prune_by_age_and_count(db, bus, monkeypatch):
    recorder = Recorder(db, bus, keep_rows=10)
    with monkeypatch.context() as patch:
        then = time.time() - 15 * 86400
        patch.setattr(time, "time", lambda: then)
        bus.emit("old", "eski")
        end_play(bus)
    bus.emit("new", "yeni")
    await recorder.flush()
    await recorder.prune()
    assert await rows(db, "SELECT kind FROM events") == [("new",)]
    for number in range(30):
        bus.emit("track_added", f"{number}")
    await recorder.flush()
    await recorder.prune()
    stored = await rows(db, "SELECT message FROM events ORDER BY id")
    assert [m for (m,) in stored] == [f"{number}" for number in range(20, 30)]
    assert (await count(db, "plays"), await count(db, "tracks")) == (1, 1)
    await recorder.close()


async def test_start_prunes_and_flushes_periodically(db, bus, monkeypatch):
    monkeypatch.setattr(recorder_module, "FLUSH_INTERVAL", 0.001)
    await db.run(
        lambda con: con.execute(
            "INSERT INTO events (ts, level, kind, message, data) "
            "VALUES (0, 'info', 'old', '', '{}')"
        )
    )
    recorder = Recorder(db, bus)
    await recorder.start()
    assert await count(db, "events") == 0
    bus.emit("track_added", "eklendi")
    async with asyncio.timeout(5):
        while not await count(db, "events"):
            await asyncio.sleep(0)
    await recorder.close()
    assert len(asyncio.all_tasks()) == 1


async def test_close_flushes(tmp_path, bus):
    path = tmp_path / "bot.db"
    database = await Database.open(path)
    recorder = Recorder(database, bus)
    await recorder.start()
    for number in range(3):
        bus.emit("track_added", f"{number}")
    await recorder.close()
    await recorder.close()
    bus.emit("track_added", "late")
    await database.close()
    con = sqlite3.connect(path)
    assert con.execute("SELECT count(*) FROM events").fetchone() == (3,)
    con.close()


class HeldDatabase:
    """Lets a write wait on the database thread until `release` is set."""

    def __init__(self, db, monkeypatch):
        self.entered, self.release = threading.Event(), threading.Event()
        run = db.run

        async def held(fn):
            def wait_first(connection):
                self.entered.set()
                assert self.release.wait(5)
                return fn(connection)

            return await run(wait_first)

        monkeypatch.setattr(db, "run", held)

    async def busy(self):
        assert await asyncio.to_thread(self.entered.wait, 5)


async def test_close_during_a_flush_writes_everything_once(db, bus, recorder, monkeypatch):
    with monkeypatch.context() as patch:
        held = HeldDatabase(db, patch)
        bus.emit("track_added", "0")
        flush = asyncio.create_task(recorder.flush())
        await held.busy()
        bus.emit("track_added", "1")
        closing = asyncio.create_task(recorder.close())
        await asyncio.sleep(0)
        end_play(bus)  # starts a write of its own
        held.release.set()
        await asyncio.gather(flush, closing)
        assert len(asyncio.all_tasks()) == 1
    assert await rows(db, "SELECT message FROM events ORDER BY id LIMIT 2") == [("0",), ("1",)]
    assert (await count(db, "events"), await count(db, "plays")) == (3, 1)


async def test_cancelled_close_still_writes_and_can_be_repeated(db, bus, recorder, monkeypatch):
    with monkeypatch.context() as patch:
        held = HeldDatabase(db, patch)
        bus.emit("track_added", "0")
        closing = asyncio.create_task(recorder.close())
        await held.busy()
        closing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await closing
        held.release.set()
        await recorder.close()
    assert await count(db, "events") == 1


async def test_close_right_after_a_failed_flush_tries_again(db, bus, recorder, caplog):
    await break_writes(db)
    bus.emit("track_added", "0")
    await recorder.flush()
    await repair_writes(db)
    await recorder.close()
    assert await count(db, "events") == 1
    assert "lost" not in caplog.text


async def test_close_counts_all_lost_events(db, bus, recorder, caplog, monkeypatch):
    monkeypatch.setattr(recorder_module, "PENDING_LIMIT", 10)
    await break_writes(db)
    for number in range(25):
        bus.emit("track_added", f"{number}")
    await recorder.flush()
    await recorder.close()
    assert [r.args for r in caplog.records if "lost" in r.getMessage()] == [(25,)]


async def test_close_during_the_first_prune_leaves_nothing_running(db, bus, monkeypatch):
    with monkeypatch.context() as patch:
        held = HeldDatabase(db, patch)
        recorder = Recorder(db, bus)
        starting = asyncio.create_task(recorder.start())
        await held.busy()
        closing = asyncio.create_task(recorder.close())
        await asyncio.sleep(0)
        held.release.set()
        await asyncio.gather(starting, closing)
    assert len(asyncio.all_tasks()) == 1


async def test_second_start_does_nothing(db, bus, monkeypatch):
    recorder = Recorder(db, bus)
    calls = counted_runs(db, monkeypatch)
    await recorder.start()
    await recorder.start()
    assert len(calls) == 1
    assert len(asyncio.all_tasks()) == 3
    await recorder.close()
    await recorder.start()
    assert len(asyncio.all_tasks()) == 1
