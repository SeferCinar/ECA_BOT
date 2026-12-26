import asyncio
import hashlib
import json
import logging
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import pytest
from fakes import FakeLibrary
from test_startup import FAKE, GUILD, OfflineBot, Program, client, until

from eca_bot.model import Track
from eca_bot.storage import library as library_module
from eca_bot.storage import v1_import
from eca_bot.storage.db import Database
from eca_bot.storage.history import History
from eca_bot.storage.library import Library
from eca_bot.storage.playlists import PlaylistStore
from eca_bot.storage.recorder import upsert_track
from eca_bot.storage.stats import Stats
from eca_bot.storage.v1_import import Imported, import_v1

ID = "dQw4w9WgXcQ"
LINK = f"https://www.youtube.com/watch?v={ID}"
OTHER = "https://soundcloud.com/a/b"
A = Track("file:a.mp3", "Şarkı A", "Barış Manço", 100, source="file")
B = Track("file:b.mp3", "Şarkı B", "", 90, source="file")

# As stats.py of v1 made them.
SCHEMA = """
CREATE TABLE IF NOT EXISTS plays (
    id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    ended_at REAL NOT NULL,
    song_key TEXT NOT NULL,
    title TEXT NOT NULL,
    webpage_url TEXT,
    requester_id INTEGER NOT NULL,
    requester_name TEXT NOT NULL,
    is_autoplay INTEGER NOT NULL,
    listened REAL NOT NULL,
    duration REAL,
    reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS plays_guild_time ON plays (guild_id, ended_at);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""
INSERT = """INSERT INTO plays (guild_id, ended_at, song_key, title, webpage_url, requester_id,
        requester_name, is_autoplay, listened, duration, reason)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""


def play(
    title="Video",
    ended_at=1000.0,
    *,
    guild_id=GUILD,
    key=ID,
    url=LINK,
    by=(1, "Ali"),
    autoplay=0,
    listened=60.0,
    duration=213.4,
    reason="ended",
):
    return guild_id, ended_at, key, title, url, *by, autoplay, listened, duration, reason


def file_play(name, ended_at=1000.0, **options):
    return play(name, ended_at, key=f"/app/music/{name}", url=None, **options)


class Files(FakeLibrary):
    def load(self, track):
        there = {each.key: each for each in self.files.values()}
        return (Path(track.key), there[track.key]) if track.key in there else None


class V1:
    """The folder with the old data, and the new bot's side of the import."""

    def __init__(self, folder, db):
        self.folder = folder
        self.db = db
        self.library = Files()
        self.library.files = {"a.mp3": A, "b.mp3": B}
        self.lists = PlaylistStore(db)
        self.history = History(db)

    def plays(self, *rows, **connect):
        self.folder.mkdir(exist_ok=True)
        with closing(sqlite3.connect(self.folder / "stats.db", **connect)) as con, con:
            con.executescript(SCHEMA)
            con.executemany(INSERT, rows)

    def list(self, name, *songs, file=None):
        text = {"name": name, "owner": "42", "editors": ["43"], "songs": songs}
        self.file(file or name, json.dumps(text, ensure_ascii=False, indent=2))

    def file(self, name, text):
        (self.folder / "playlists").mkdir(parents=True, exist_ok=True)
        (self.folder / "playlists" / f"{name}.json").write_text(text, "utf-8")

    async def run(self, *guild_ids):
        return await import_v1(self.folder, self.db, self.library, list(guild_ids or [GUILD]))

    async def rows(self, query):
        return await self.db.run(lambda con: con.execute(query).fetchall())

    async def songs(self, name, guild_id=GUILD):
        _, tracks = await self.lists.tracks(guild_id, name)
        return [track.key for track in tracks]

    async def marks(self):
        return [key for (key,) in await self.rows("SELECT key FROM meta ORDER BY key")]

    async def names(self, guild_id=GUILD):
        return [each.name for each in await self.lists.all(guild_id)]


@pytest.fixture
async def v1(tmp_path):
    db = await Database.open(tmp_path / "eca.db")
    yield V1(tmp_path / "v1", db)
    await db.close()


def content(folder):
    return {
        file.relative_to(folder): hashlib.sha256(file.read_bytes()).digest()
        for file in folder.rglob("*")
        if file.is_file()
    }


# --- What arrives ---


async def test_plays_and_playlists_arrive(v1):
    v1.plays(
        play("Video", 1000.0),
        file_play("a.mp3", 1001.0, by=(0, "Web UI"), duration=None),
        play("Başka", 1002.0, key="Başka", url=OTHER, by=(0, "Autoplay"), autoplay=1),
        play("Video", 1003.0, reason="back", listened=40.0),
        play("Video", 1004.0, reason="skipped", listened=3.0),
    )
    v1.list("Yaz Şarkıları", "/app/music/b.mp3", "/app/music/a.mp3")
    v1.list("Boş")
    assert await v1.run() == Imported(plays=5, playlists=2, songs=2, missing=[])

    summary = await Stats(v1.db).summary(GUILD, 0, 2000, "Europe/Istanbul")
    video = Track(f"yt:{ID}", "Video", "", 213, LINK)
    assert (summary.plays, summary.autoplay, summary.listened) == (4, 1, 223.0)
    assert summary.songs[0] == (video, 2)
    assert summary.requesters == [(1, "Ali", 2), (0, "Web UI", 1)]
    songs, _ = await v1.history.page(GUILD)
    assert [(heard.track.key, heard.times) for heard in songs] == [
        (f"yt:{ID}", 3),
        (f"url:{OTHER}", 1),
        ("file:a.mp3", 1),
    ]
    found, tracks = await v1.lists.tracks(GUILD, "yaz sarkilari")
    assert (found.name, found.kind, tracks) == ("Yaz Şarkıları", "saved", [B, A])
    assert await v1.songs("Boş") == []


async def test_links_in_playlists_arrive(v1):
    """The web panel of v1 could import a playlist of YouTube, as addresses."""
    v1.plays(play("Video"))
    v1.list("Web", LINK, "https://www.youtube.com/watch?v=abcdefghijk&list=PL1", OTHER)
    assert (await v1.run()).missing == [OTHER]
    _, tracks = await v1.lists.tracks(GUILD, "Web")
    assert [(track.key, track.title) for track in tracks] == [
        (f"yt:{ID}", "Video"),
        ("yt:abcdefghijk", "https://www.youtube.com/watch?v=abcdefghijk"),
    ]


async def test_only_the_id_of_a_video_makes_a_key(v1):
    """Songs of other sites have their title there."""
    v1.plays(
        play("abcdefghijk", key="abcdefghijk", url="https://soundcloud.com/x/abcdefghijk"),
        play(key=ID, url=f"https://youtu.be/{ID}?si=x"),
    )
    await v1.run()
    keys = await v1.rows("SELECT track_key FROM plays ORDER BY id")
    assert keys == [("url:https://soundcloud.com/x/abcdefghijk",), (f"yt:{ID}",)]


async def test_known_songs_keep_their_details(v1):
    known = Track(f"yt:{ID}", "Never Gonna", "Rick Astley", 212, "https://y/1", "https://i/1")
    unnamed = Track(f"url:{OTHER}", OTHER, "", None, OTHER)
    await v1.db.run(lambda con: [upsert_track(con, track) for track in (known, unnamed)])
    v1.plays(play("Video"), play("Başka", 1001.0, key="Başka", url=OTHER))
    v1.list("Web", LINK)
    await v1.run()
    songs, _ = await v1.history.page(GUILD)
    assert [heard.track for heard in songs] == [
        Track(f"url:{OTHER}", "Başka", "", 213, OTHER),
        Track(f"yt:{ID}", "Never Gonna", "Rick Astley", 212, LINK, "https://i/1"),
    ]


async def test_old_plays_are_put_before_those_of_v2(v1):
    new = Track(f"yt:{ID}", "Video", "", 213, LINK)

    def write(con):
        upsert_track(con, new)
        con.execute(
            """INSERT INTO plays (guild_id, track_key, requester_id, requester_name, autoplay,
                listened, reason, ended_at) VALUES (?, ?, 7, 'Veli', 0, 50, 'ended', 5000)""",
            (GUILD, new.key),
        )

    await v1.db.run(write)
    v1.plays(
        file_play("a.mp3", 1000.0),
        file_play("b.mp3", 1000.0),  # in the same moment, but later
        play(ended_at=1000.0, reason="stopped", listened=20.0),  # goes on in v2
    )
    await v1.run()
    songs, _ = await v1.history.page(GUILD)
    assert [(h.track.key, h.requester_name, h.ended_at, h.times) for h in songs] == [
        (new.key, "Veli", 5000.0, 1),
        ("file:b.mp3", "Ali", 1000.0, 1),
        ("file:a.mp3", "Ali", 1000.0, 1),
    ]
    summary = await Stats(v1.db).summary(GUILD, 0, 9000, "Europe/Istanbul")
    assert (summary.plays, summary.listened) == (3, 190.0)
    keys = await v1.rows("SELECT track_key FROM plays ORDER BY id")
    assert [key for (key,) in keys] == [new.key, "file:a.mp3", "file:b.mp3", new.key]


@pytest.mark.parametrize(
    "bad",
    [
        play(title=""),
        play(listened=-1.0),
        play(ended_at=-5.0),
        play(ended_at=1e300),  # no date, /stats would fail for ever
        play(ended_at="dün"),
        play(listened="uzun"),
        play(duration="3:20"),
        play(guild_id="sunucu"),
        play(by=("ali", "Ali")),
        play(by=(1, b"\xff")),
        play(reason="unknown"),
        play(autoplay=7),
        play(key=""),
    ],
    ids=str,
)
async def test_rows_v1_cannot_have_written_are_skipped(v1, bad, caplog):
    v1.plays(play("Önce"), bad, play("Sonra", 1001.0))
    assert (await v1.run()).plays == 2
    assert "skipped 1 " in caplog.text
    assert await v1.rows("SELECT ended_at FROM plays ORDER BY id") == [(1000.0,), (1001.0,)]


async def test_text_that_is_not_utf_8(v1):
    v1.plays()
    with closing(sqlite3.connect(v1.folder / "stats.db")) as con, con:
        con.execute(INSERT.replace("(?, ?, ?, ?,", "(?, ?, ?, CAST(? AS TEXT),"), play(b"a\xff"))
    assert (await v1.run()).plays == 1
    ((heard,), _) = await v1.history.page(GUILD)
    assert heard.track.title == "a\ufffd"


# --- Playlists ---


async def test_missing_files_are_skipped(v1, caplog):
    v1.list("Karma", "/app/music/yok.mp3", "C:\\bot\\music\\a.mp3", "b.mp3", "/app/music/yok2.mp3")
    v1.list("Sade", "/app/music/yok.mp3", "a.mp3")
    assert await v1.run() == Imported(0, 2, 3, ["yok.mp3", "yok2.mp3", "yok.mp3"])
    assert await v1.songs("Karma") == ["file:a.mp3", "file:b.mp3"]
    assert await v1.songs("Sade") == ["file:a.mp3"]
    karma, sade = (record.getMessage() for record in caplog.records)
    assert "Karma" in karma and "2" in karma and "yok.mp3, yok2.mp3" in karma
    assert "Sade" in sade and "1" in sade


async def test_lists_wait_for_the_music(v1, caplog):
    files, v1.library.files = v1.library.files, {}
    v1.plays(play())
    v1.list("Yerel", "/app/music/a.mp3", "/app/music/yok.mp3")
    v1.list("Karma", LINK, "/app/music/b.mp3")
    v1.list("Web", LINK)
    assert await v1.run() == Imported(1, 1, 1, [])
    assert await v1.names() == ["Web"]
    waiting = [record.getMessage() for record in caplog.records]
    assert len(waiting) == 2 and all("DATA_DIR/music" in line for line in waiting)
    assert await v1.run() is None

    v1.library.files = files
    assert await v1.run() == Imported(0, 2, 3, ["yok.mp3"])
    assert await v1.names() == ["Karma", "Web", "Yerel"]
    assert await v1.run() is None


@pytest.mark.parametrize("name", ["load", "find"])
async def test_lists_wait_while_the_music_cannot_be_read(v1, monkeypatch, caplog, name):
    """Else its songs would be left out for good."""

    def refuse(*args):
        raise PermissionError(13, "Permission denied")

    v1.list("Yerel", "/app/music/a.mp3", "/app/music/yok.mp3")
    v1.list("Web", LINK)
    with monkeypatch.context() as patch:
        patch.setattr(v1.library, name, refuse)
        assert await v1.run() == Imported(0, 1, 1, [])
    assert await v1.names() == ["Web"]
    assert "Yerel" in caplog.text and "Permission denied" in caplog.text
    assert await v1.run() == Imported(0, 1, 1, ["yok.mp3"])


async def test_each_finished_part_is_logged(v1, caplog):
    caplog.set_level(logging.INFO, "eca_bot")
    v1.plays(play(), play(ended_at=1001.0))
    v1.list("Yerel", "/app/music/a.mp3")
    v1.list("Web", LINK)
    await v1.run()
    lines = [record.getMessage() for record in caplog.records]
    assert len(lines) == 3 and "stats.db" in lines[0] and "2" in lines[0]
    assert "Web" in lines[1] and "Yerel" in lines[2]


async def test_exact_file_name_comes_first(v1, tmp_path, monkeypatch):
    def probe(file):
        if file.read_text("utf-8") != "audio":
            raise ValueError("no audio")
        return library_module._About("", "", 100)

    monkeypatch.setattr(library_module, "_probe", probe)
    music = tmp_path / "music"
    music.mkdir()
    for name in ("Aşk.mp3", "ask.mp3", "Bozuk.mp3", "Şarkı.mp3"):
        (music / name).write_text("audio", "utf-8")
    (music / "bozük.mp3").write_text("text", "utf-8")
    v1.library = Library(music)
    v1.list("Liste", *(f"/app/music/{name}.mp3" for name in ("ask", "Aşk", "bozük", "SARKI")))
    assert (await v1.run()).missing == ["bozük.mp3"]
    assert await v1.songs("Liste") == ["file:ask.mp3", "file:Aşk.mp3", "file:Şarkı.mp3"]


async def test_broken_playlist_does_not_stop_the_others(v1, caplog):
    v1.file("bozuk", '{"name": "bozuk", "songs": [')
    v1.file("liste", "[]")
    v1.file("metin", '{"name": "metin", "songs": "a.mp3"}')
    v1.file("derin", "[" * 200_000)
    (v1.folder / "playlists" / "klasör.json").mkdir()
    v1.list("Sağlam", "/app/music/a.mp3")
    for expected in (Imported(0, 1, 1, []), None):  # each start tells it
        caplog.clear()
        assert await v1.run() == expected
        assert await v1.names() == ["Sağlam"]
        warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warned) == 5
        for name in ("bozuk", "liste", "metin", "derin", "klasör"):
            assert any(f"{name}.json" in line for line in warned)

    v1.list("bozuk", "/app/music/b.mp3")  # was only half copied
    assert await v1.run() == Imported(0, 1, 1, [])
    assert await v1.songs("bozuk") == ["file:b.mp3"]


async def test_existing_v2_list_wins(v1):
    await v1.lists.append(GUILD, "Rock", [Track("yt:x", "X")], 500, create=True)
    v1.list("ROCK", "/app/music/a.mp3", file="1")
    v1.list("rock", "/app/music/b.mp3", file="2")
    v1.list("  Rock ", file="3")
    await v1.run()
    assert await v1.songs("Rock") == ["yt:x"]
    assert await v1.songs("Rock (v1)") == ["file:a.mp3"]
    assert await v1.songs("rock (v1 2)") == ["file:b.mp3"]
    assert await v1.names() == ["Rock", "rock (v1 2)", "Rock (v1 3)", "ROCK (v1)"]


async def test_names_follow_the_rules_of_v2(v1):
    v1.list("u" * 80, file="1")
    v1.list("u" * 70, file="2")
    v1.list("çok\n bo\u200bşluk", file="3")
    v1.list(" \u200b", file="dosya adı")
    await v1.run()
    assert await v1.names() == ["çok boşluk", "dosya adı", "u" * 55 + " (v1)", "u" * 60]


async def test_a_list_holds_each_song_once_and_500_at_most(v1):
    v1.library.files |= {f"{n}.mp3": Track(f"file:{n}.mp3", f"{n}") for n in range(502)}
    songs = [f"/app/music/{n}.mp3" for n in range(502)]
    v1.list("Uzun", songs[0], *songs)
    done = await v1.run()
    assert (done.songs, done.missing) == (500, ["500.mp3", "501.mp3"])
    assert await v1.songs("Uzun") == [f"file:{n}.mp3" for n in range(500)]


@pytest.mark.parametrize(
    ("known", "expected"),
    [
        ([GUILD], GUILD),  # the only one, whatever was played elsewhere
        ([GUILD, 6, 7], 6),
        ([GUILD, 7], GUILD),  # the bot has left 6
        ([7, 8], 6),
    ],
)
async def test_server_of_the_playlists(v1, known, expected):
    v1.plays(play(), *(play(ended_at=at, guild_id=6) for at in (1.0, 2.0)))
    v1.list("Liste")
    await v1.run(*known)
    assert await v1.rows("SELECT guild_id FROM playlists") == [(expected,)]


async def test_lists_wait_while_their_server_is_not_known(v1, caplog):
    v1.list("Liste")
    assert await v1.run(5, 6) is None
    assert "stats.db" in caplog.text
    v1.plays(play(guild_id=6))
    assert await v1.run(5, 6) == Imported(1, 1, 0, [])
    assert await v1.names(6) == ["Liste"]


async def test_server_is_still_known_later(v1):
    """From the plays of v1, even if v2 has more of its own elsewhere."""
    v1.plays(play(guild_id=6))
    await v1.run(5, 6)
    await v1.db.run(lambda con: con.execute("UPDATE plays SET guild_id = 5"))
    (v1.folder / "stats.db").unlink()
    v1.list("Liste")
    assert (await v1.run(5, 6)).playlists == 1
    assert await v1.names(6) == ["Liste"]


async def test_lists_do_not_wait_if_there_is_one_server(v1):
    v1.list("Liste")
    assert (await v1.run(5)).playlists == 1


# --- Each part once, or not at all ---


async def test_second_start_imports_nothing(v1):
    v1.plays(play())
    v1.list("Liste", "/app/music/a.mp3")
    assert await v1.run() is not None
    counts = "SELECT (SELECT count(*) FROM plays), (SELECT count(*) FROM playlist_items)"
    before = await v1.rows(counts)
    assert await v1.run() is None
    assert await v1.rows(counts) == before == [(1, 1)]
    assert await v1.names() == ["Liste"]


async def test_parts_can_arrive_one_by_one(v1):
    v1.list("Bir", "/app/music/a.mp3")
    assert await v1.run() == Imported(0, 1, 1, [])
    v1.plays(play())
    assert await v1.run() == Imported(1, 0, 0, [])
    v1.list("İki", "/app/music/b.mp3")
    assert await v1.run() == Imported(0, 1, 1, [])
    assert await v1.run() is None
    assert await v1.names() == ["Bir", "İki"]
    assert await v1.rows("SELECT count(*) FROM plays") == [(1,)]


async def test_stats_without_plays_are_not_done(v1):
    v1.plays()
    v1.list("Liste")
    assert await v1.run(5, 6) is None and await v1.marks() == []
    v1.plays(play())
    assert await v1.run(5, 6) == Imported(1, 1, 0, [])


async def test_lists_that_users_changed_do_not_come_twice(v1):
    await v1.lists.create(GUILD, "Rock")
    v1.list("Rock", "/app/music/a.mp3")
    v1.list("Pop", "/app/music/a.mp3")
    await v1.run()
    assert await v1.names() == ["Pop", "Rock", "Rock (v1)"]
    await v1.lists.delete(GUILD, "Rock")
    await v1.lists.delete(GUILD, "Pop")
    assert await v1.run() is None
    assert await v1.names() == ["Rock (v1)"]


async def test_nothing_there_leaves_no_mark(v1):
    assert await v1.run() is None
    (v1.folder / "playlists").mkdir(parents=True)
    assert await v1.run() is None
    v1.plays(play())
    assert (await v1.run()).plays == 1


async def test_originals_are_untouched(v1):
    v1.plays(play())
    with closing(sqlite3.connect(v1.folder / "stats.db")) as con:
        con.execute("PRAGMA journal_mode = WAL")  # what is read this way gets files beside it
    v1.list("Liste", "/app/music/a.mp3")
    before = content(v1.folder)
    assert (await v1.run()).plays == 1
    assert content(v1.folder) == before
    assert sorted(file.name for file in v1.folder.iterdir()) == ["playlists", "stats.db"]


# Leaves the database the way a copy from a running bot has it.
KILLED = """
import os, sqlite3, sys
con = sqlite3.connect(sys.argv[1], isolation_level=None)
con.execute(f"PRAGMA journal_mode = {sys.argv[2]}")
if sys.argv[2] == "wal":
    con.execute("PRAGMA wal_autocheckpoint = 0")
    con.execute("UPDATE plays SET title = 'newest'")
else:
    con.execute("PRAGMA cache_size = 1")
    con.execute("BEGIN")
    con.execute("UPDATE plays SET title = 'half written'")
os._exit(0)
"""


@pytest.mark.parametrize(("mode", "title"), [("wal", "newest"), ("delete", "Video")])
async def test_copy_of_a_running_bot(v1, tmp_path, monkeypatch, mode, title):
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    v1.plays(*(play(ended_at=1000.0 + n) for n in range(2000)))
    subprocess.run([sys.executable, "-c", KILLED, str(v1.folder / "stats.db"), mode], check=True)
    before = content(v1.folder)
    assert before[Path("stats.db-wal" if mode == "wal" else "stats.db-journal")]
    assert (await v1.run()).plays == 2000
    assert content(v1.folder) == before
    assert await v1.rows("SELECT title FROM tracks") == [(title,)]
    assert not list(temporary.iterdir())


@pytest.mark.parametrize(
    ("table", "expected", "left"),
    [
        ("plays", None, Imported(1, 1, 1, [])),
        ("playlist_items", Imported(1, 0, 0, []), Imported(0, 1, 1, [])),
    ],
)
async def test_failure_leaves_no_half_import(v1, caplog, table, expected, left):
    v1.plays(play())
    v1.list("Liste", "/app/music/a.mp3")
    await v1.db.run(
        lambda con: con.execute(
            f"""CREATE TRIGGER full BEFORE INSERT ON {table}
            BEGIN SELECT RAISE(ABORT, 'disk full'); END"""
        )
    )
    assert await v1.run() == expected  # what came before the failure is told
    assert "disk full" in caplog.text
    for each in ("playlists", "playlist_items"):
        assert await v1.rows(f"SELECT * FROM {each}") == [], each
    assert len(await v1.marks()) == len(await v1.rows("SELECT * FROM plays")) == bool(expected)
    await v1.db.run(lambda con: con.execute("DROP TRIGGER full"))
    assert await v1.run() == left
    assert await v1.run() is None


@pytest.mark.parametrize("cut", [1, 7, 100, 4096, 20_000, None])
async def test_half_copied_stats_are_tried_again(v1, caplog, cut):
    v1.list("Liste")
    v1.plays(*(play(ended_at=1000.0 + n) for n in range(3000)))
    file = v1.folder / "stats.db"
    whole = file.read_bytes()
    file.write_bytes(b"" if cut is None else whole[:-cut])
    assert await v1.run() == Imported(0, 1, 0, [])  # lists do not need it
    assert "stats.db" in caplog.text
    assert await v1.rows("SELECT * FROM plays") == []
    file.write_bytes(whole)
    assert await v1.run() == Imported(3000, 0, 0, [])


async def test_lists_that_cannot_be_read_are_not_forgotten(v1, caplog):
    v1.plays(play())
    folder = v1.folder / "playlists"
    folder.touch()
    assert await v1.run() == Imported(1, 0, 0, [])
    assert "playlists" in caplog.text
    folder.unlink()
    v1.list("Liste")
    assert await v1.run() == Imported(0, 1, 0, [])


# --- In the whole program ---


@pytest.fixture
async def program(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(client, "WORKER", FAKE)
    monkeypatch.chdir(tmp_path)
    caplog.set_level(logging.INFO)
    program = Program(tmp_path)
    program.bot = OfflineBot()
    program.old = V1(program.config.data_dir / "v1", None)
    program.config.data_dir.mkdir()
    yield program
    if program.task and not program.task.done():
        await program.end()


async def test_missing_files_are_logged_and_skipped(program, monkeypatch, caplog):
    monkeypatch.setattr(library_module, "_probe", lambda file: library_module._About("", "", 9))
    (program.config.data_dir / "music").mkdir()
    (program.config.data_dir / "music" / "var.mp3").touch()
    program.old.plays(play())
    program.old.list("Liste", "var.mp3", *(f"/app/music/{n:02}.mp3" for n in range(25)))
    program.start()
    await until(lambda: "v1_imported" in caplog.text)
    assert await program.end() == 0
    ((level, data),) = program.rows("SELECT level, data FROM events WHERE kind = 'v1_imported'")
    names = [f"{n:02}.mp3" for n in range(20)]
    assert (level, json.loads(data)) == (
        "warning",
        {"plays": 1, "playlists": 1, "songs": 1, "missing": 25, "names": names},
    )
    assert caplog.text.count("19.mp3") == 1 and "20.mp3" not in caplog.text
    assert "Ali" not in caplog.text


async def test_names_are_logged_before_a_shutdown_can_lose_them(v1, monkeypatch, caplog):
    def write(*args):
        assert "yok.mp3" in caplog.text
        raise asyncio.CancelledError

    monkeypatch.setattr(v1_import, "_write_list", write)
    v1.list("Liste", "a.mp3", "yok.mp3")
    with pytest.raises(asyncio.CancelledError):
        await v1.run()


async def test_failed_import_does_not_stop_the_bot(program, tmp_path, monkeypatch, caplog):
    program.old.plays(play())

    def fail(*args):
        raise sqlite3.OperationalError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(v1_import, "_write_plays", fail)
        program.start()
        await until(lambda: "disk full" in caplog.text)
        await program.ready()
        assert await program.health() == (200, "ok")
        assert await program.end() == 0
    assert not [r for r in caplog.records if r.levelno > logging.WARNING], caplog.text
    assert program.rows("SELECT count(*) FROM plays") == [(0,)]

    again = Program(tmp_path)
    again.start()
    await until(lambda: "v1_imported" in caplog.text)
    assert await again.end() == 0
    assert again.rows("SELECT count(*) FROM plays") == [(1,)]


async def test_commands_do_not_wait_for_the_import(program, monkeypatch):
    held, entered = asyncio.Event(), asyncio.Event()

    async def slow(*args):
        entered.set()
        await held.wait()

    monkeypatch.setattr("eca_bot.main.import_v1", slow)
    program.start()
    await asyncio.wait_for(entered.wait(), 5)
    await program.ready()
    assert await program.app.commands.search("ok")
    assert await program.end() == 0  # nor does the shutdown
