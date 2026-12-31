import asyncio
import errno
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fakes import MemoryStore, Rig, settle, song, stream_of
from test_commands import FakeYouTube

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.settings import Settings
from eca_bot.core.sources import Sources
from eca_bot.discord_ui.card import build_embed
from eca_bot.discord_ui.pages import queue_embed
from eca_bot.model import Actor, Priority, Requester, Stream, Track
from eca_bot.player.interfaces import State
from eca_bot.player.records import usable
from eca_bot.storage import library as library_module
from eca_bot.storage import mp3
from eca_bot.storage.library import Library
from eca_bot.youtube.errors import ACCESS_PROBLEMS, TEXTS, YouTubeError

ALI = Actor(Requester(1, "Ali"), "discord")
GUILD = 5

# What FFmpeg prints, from real files.
MP3 = """\
[mjpeg @ 00000235962ab280] EOI missing, emulating
Input #0, mp3, from 'Sarki.mp3':
  Metadata:
    title           : Gülpembe:  canlı
    artist          : Barış Manço
    comment         : bir
                    :   Duration: 09:09:09
                    : title : sahte
    encoder         : Lavf60.4.100
  Duration: 00:03:21.09, start: 0.025057, bitrate: 32 kb/s
  Stream #0:0: Audio: mp3, 44100 Hz, mono, fltp, 32 kb/s
At least one output file must be specified
"""
OGG = """\
Input #0, ogg, from 'a.ogg':
  Duration: 01:03:21.04, start: 0.000000, bitrate: 13 kb/s
  Stream #0:0: Audio: vorbis, 44100 Hz, mono, fltp, 80 kb/s
    Metadata:
      encoder         : Lavc60.6.100 libvorbis
      TITLE           : Gülpembe
      ARTIST          : Barış Manço
At least one output file must be specified
"""
# Without tags of its own, but with those of a chapter and of the cover.
UNTAGGED = """\
Input #0, mp3, from 'x.mp3':
  Metadata:
    encoder         : Lavf60.4.100
  Duration: 00:03:21.09, start: 0.025056, bitrate: 32 kb/s
  Chapters:
    Chapter #0:0: start 0.000000, end 100.000000
      Metadata:
        title           : Bölüm 1
  Stream #0:0: Audio: mp3, 44100 Hz, mono, fltp, 32 kb/s
  Stream #0:1: Video: mjpeg (Baseline), yuvj444p, 32x32, 90k tbr, 90k tbn (attached pic)
    Metadata:
      title           : Album cover
      comment         : Cover (front)
At least one output file must be specified
"""
UNKNOWN_LENGTH = """\
Input #0, mp3, from 'x.mp3':
  Duration: N/A, start: 0.025056, bitrate: 32 kb/s
  Stream #0:0: Audio: mp3, 44100 Hz, mono, fltp, 32 kb/s
"""
NO_AUDIO = "x.mp3: Invalid argument\n"
PICTURE = """\
Input #0, png_pipe, from 'c.png':
  Duration: N/A, bitrate: N/A
  Stream #0:0: Video: png, rgb24(pc, gbr/unknown/unknown), 32x32, 25 fps, 25 tbr, 25 tbn
At least one output file must be specified
"""

# In place of FFmpeg: each "audio file" holds what FFmpeg would print about it. It adds a line to
# the file `probes`, if that is there.
PROBE = """
import os, sys
sys.stderr.buffer.write(open(sys.argv[1], "rb").read())
log = os.path.join(os.path.dirname(sys.argv[1]), "probes")
if os.path.exists(log):
    print(file=open(log, "a"))
sys.exit(1)
"""


@pytest.fixture
def music(tmp_path, monkeypatch):
    monkeypatch.setattr(library_module, "PROBE", [sys.executable, "-I", "-S", "-c", PROBE])
    folder = tmp_path / "music"
    folder.mkdir()
    return folder


@pytest.fixture
def library(music):
    return Library(music)


def put(music, name, output=MP3):
    (music / name).write_text(output, "utf-8", newline="\r\n" if os.name == "nt" else "\n")
    return music / name


def link(path, target):
    try:
        path.symlink_to(target)
    except OSError:
        pytest.skip("no right to make symbolic links")


# --- Names ---


@pytest.mark.parametrize("typed", ["Şarkı.mp3", "şarkı", "SARKI", "  sarki.MP3 "])
async def test_file_is_found_by_its_name(music, library, typed):
    put(music, "Şarkı.mp3")
    put(music, "Başka Şarkı.mp3")
    assert (await library.find(typed)).key == "file:Şarkı.mp3"


async def test_full_name_wins_and_the_choice_is_stable(music, library):
    for name in ("a.ogg", "a.mp3", "a.flac", "a.mp3.mp3", "b.txt"):
        put(music, name)
    assert (await library.find("a")).key == "file:a.flac"
    assert (await library.find("a.mp3")).key == "file:a.mp3"
    assert await library.find("b") is None
    assert await library.find("b.txt") is None
    assert await library.find(" ") is None


@pytest.mark.parametrize(
    "name",
    [
        "../eca.mp3",
        "..\\eca.mp3",
        "../eca.db",
        "..",
        ".",
        "",
        "C:\\x.mp3",
        "C:x.mp3",
        "/etc/passwd",
        "\\\\server\\share\\x.mp3",
        "sub/inside.mp3",
        "sub\\inside.mp3",
        "./a.mp3",
        "a.mp3:x",
        "a.mp3::$DATA",
        "a.mp3.",
        "NUL",
        "NUL.mp3",
        "a.mp3\0",
        "folder.mp3",
        "notes.txt",
        "ABSOLUTE",
    ],
)
async def test_name_cannot_leave_the_folder(music, library, name):
    put(music.parent, "eca.mp3")
    put(music.parent, "eca.db")
    (music / "sub").mkdir()
    put(music / "sub", "inside.mp3")
    (music / "folder.mp3").mkdir()
    put(music, "a.mp3")
    put(music, "notes.txt")
    if name == "ABSOLUTE":
        name = str(music / "a.mp3")
    assert await library.find(name) is None
    assert library.path(Track(f"file:{name}", "x")) is None


async def test_link_cannot_leave_the_folder(music, library):
    outside = put(music.parent, "eca.mp3")
    link(music / "out.mp3", outside)
    link(music / "gone.mp3", music / "nothing.mp3")
    inside = put(music, "a.mp3")
    link(music / "in.mp3", inside)
    for name in ("out.mp3", "gone.mp3"):
        assert await library.find(name) is None
        assert library.path(Track(f"file:{name}", "x")) is None
    assert (await library.find("in")).key == "file:in.mp3"
    assert library.path(Track("file:in.mp3", "x")) == inside.resolve()


async def test_path_is_only_for_files_that_are_there(music, library):
    file = put(music, "Şarkı.mp3")
    track = await library.find("şarkı")
    assert library.path(track) == file.resolve()
    assert library.path(Track("yt:Şarkı.mp3", "x")) is None
    assert library.path(Track("Şarkı.mp3", "x")) is None
    file.unlink()
    assert library.path(track) is None
    assert await library.find("şarkı") is None


async def test_files_of_many_tracks_take_one_look_at_the_folder(music, library, monkeypatch):
    outside = put(music.parent, "eca.mp3")
    files = {f"file:{number}.mp3": put(music, f"{number}.mp3").resolve() for number in range(20)}
    (music / "folder.mp3").mkdir()
    put(music, "notes.txt")
    looks, listdir = [], os.listdir
    monkeypatch.setattr(os, "listdir", lambda path: looks.append(path) or listdir(path))
    keys = ["yt:0.mp3", "0.mp3", "file:gone.mp3", "file:../eca.mp3", f"file:{outside}"]
    keys += ["file:folder.mp3", "file:notes.txt", *files]
    assert library.paths([Track(key, "x") for key in keys]) == files
    assert len(looks) == 1
    assert library.paths([Track("yt:a", "a")]) == {} and len(looks) == 1


@pytest.fixture
def lock(monkeypatch):
    """Makes the music folder unreadable until the function that comes back is called."""
    listdir, locked = os.listdir, [True]

    def refuse(path):
        if locked and Path(path).name == "music":
            raise PermissionError(errno.EACCES, "Permission denied")
        return listdir(path)

    def start():
        monkeypatch.setattr(os, "listdir", refuse)
        return locked.clear

    return start


async def test_unreadable_folder_is_not_an_empty_one(music, library, lock, caplog):
    put(music, "a.mp3")
    track = await library.find("a")
    unlock = lock()
    for look in (library.path, library.load, lambda track: library.paths([track])):
        with pytest.raises(PermissionError):
            look(track)
    with pytest.raises(PermissionError):
        await library.find("a")
    with pytest.raises(UserError, match="yazılamadı"):
        await library.check(named())
    library.remove_leftovers()  # part of the start of the bot
    assert "music folder" in caplog.text
    with pytest.raises(YouTubeError) as caught:
        await Sources(FakeYouTube(), library).resolve(track, Priority.NOW, "op")
    assert caught.value.kind == "file_unreadable"
    unlock()
    assert library.path(track) is not None


async def test_file_that_cannot_be_looked_at_is_not_a_missing_one(music, library, monkeypatch):
    bad, good = put(music, "a.mp3"), put(music, "a.wav")
    track, stat = Track("file:a.mp3", "a"), Path.stat

    def refuse(path, **options):
        if path.name == "a.mp3":
            raise OSError(errno.EIO, "Input/output error")
        return stat(path, **options)

    monkeypatch.setattr(Path, "stat", refuse)
    with pytest.raises(OSError):
        library.path(track)
    assert (await library.find("a")).key == f"file:{good.name}"
    monkeypatch.undo()
    assert library.path(track) == bad.resolve()


async def test_missing_folder_is_an_empty_one(tmp_path, caplog):
    library = Library(tmp_path / "none")
    assert await library.find("a") is None
    assert library.path(Track("file:a.mp3", "a")) is None
    assert not caplog.records


# --- All names ---


async def test_names_are_filtered_and_sorted(music, library):
    for name in ("Zil.mp3", "Şarkı 2.MP3", "sarki 1.ogg", "çok.flac", "notlar.txt"):
        put(music, name)
    assert await library.names() == ["çok.flac", "sarki 1.ogg", "Şarkı 2.MP3", "Zil.mp3"]
    assert await library.names(" 2  ŞARKI ") == ["Şarkı 2.MP3"]
    assert await library.names("yok") == []


async def test_names_do_not_open_files(music, library):
    put(music.parent, "eca.mp3")
    for number in range(300):
        put(music, f"{number}.mp3")
    (music / "probes").touch()
    assert len(await library.names()) == 300
    assert len(await library.names("29")) == 13
    assert (music / "probes").read_text() == ""
    await library.find("1")
    assert (music / "probes").read_text() != ""  # so it would have been noticed


async def test_names_that_cannot_be_stored_are_left_out(library, monkeypatch):
    """Linux has names that are no text. A list would keep another name, which finds nothing."""
    monkeypatch.setattr(os, "listdir", lambda path: ["b\udcff.mp3", "a.mp3", "\udce7.ogg"])
    assert await library.names() == ["a.mp3"]
    assert await library.names("b") == []


async def test_names_of_a_folder_that_is_missing_or_unreadable(tmp_path, library, lock):
    assert await Library(tmp_path / "none").names() == []
    lock()
    with pytest.raises(PermissionError):
        await library.names()


# --- What FFmpeg tells ---


async def test_tags_and_duration_are_read(music, library):
    put(music, "Şarkı.mp3")
    assert await library.find("şarkı") == Track(
        "file:Şarkı.mp3", "Gülpembe: canlı", "Barış Manço", 201, url="", source="file"
    )
    put(music, "a.ogg", OGG)
    track = await library.find("a")
    assert (track.title, track.artist, track.duration) == ("Gülpembe", "Barış Manço", 3801)


async def test_untagged_file_uses_its_name(music, library):
    put(music, "Bir  Şarkı.mp3", UNTAGGED)
    track = await library.find("bir şarkı")
    assert (track.title, track.artist, track.duration) == ("Bir Şarkı", "", 201)


async def test_long_title_is_cut(music, library):
    put(music, "a.mp3", MP3.replace("Gülpembe", "x" * 5000))
    assert (await library.find("a")).title == "x" * 200


async def test_unknown_length(music, library):
    put(music, "a.mp3", UNKNOWN_LENGTH)
    assert (await library.find("a")).duration is None


@pytest.mark.parametrize("output", [NO_AUDIO, PICTURE, ""])
async def test_unreadable_file_is_not_found(music, library, caplog, output):
    put(music, "a.mp3", output)
    assert await library.find("a") is None
    (record,) = caplog.records
    assert record.levelno == logging.WARNING and "a.mp3" in record.message


async def test_slow_or_missing_ffmpeg(music, library, caplog, monkeypatch):
    put(music, "a.mp3")
    monkeypatch.setattr(library_module, "PROBE_SECONDS", 0.2)
    sleep = [sys.executable, "-I", "-S", "-c", "import time; time.sleep(30)"]
    monkeypatch.setattr(library_module, "PROBE", sleep)
    started = time.monotonic()
    finding = asyncio.create_task(library.find("a"))
    await asyncio.sleep(0.05)
    assert not finding.done()  # and the event loop is free
    assert await finding is None and time.monotonic() - started < 5
    monkeypatch.setattr(library_module, "PROBE", ["no-such-program"])
    assert await library.find("a") is None
    assert len(caplog.records) == 2


async def test_file_is_read_again_only_after_a_change(music, library):
    probes = music / "probes"
    probes.touch()
    file = put(music, "a.mp3")
    first = await library.find("a")
    assert await library.find("a.mp3") is first
    assert len(probes.read_text().splitlines()) == 1
    put(music, "a.mp3", OGG)
    os.utime(file, (1, 1))
    assert (await library.find("a")).duration == 3801
    assert len(probes.read_text().splitlines()) == 2


# --- Playing ---


@pytest.fixture
async def rig(library):
    """Commands and a player over the folder and a YouTube without songs."""
    rig = Rig()
    rig.youtube = FakeYouTube()
    rig.player._loads._resolver = Sources(rig.youtube, library)
    settings = Settings(MemoryStore(), rig.bus)
    rig.commands = Commands(
        rig.youtube, rig.bus, lambda guild_id: rig.player, settings, library, None
    )
    rig.commands.player(GUILD)
    await rig.player.attach(rig.output)
    yield rig
    await rig.commands.close()
    await rig.player.detach()


async def until(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.005)


async def test_sources_ask_the_right_one(music, library):
    youtube = FakeYouTube()
    sources = Sources(youtube, library)
    file = put(music, "a.mp3")
    track = await library.find("a")
    stream = await sources.resolve(track, Priority.NOW, "op")
    assert (stream.url, stream.headers, stream.track) == (str(file.resolve()), {}, track)
    assert not usable(stream) and youtube.calls == []  # each load has to ask again

    other = Track("yt:x", "X")
    assert await sources.resolve(other, Priority.PREFETCH, "op") == stream_of(other)
    assert youtube.calls == [("yt:x", Priority.PREFETCH, "op")]
    sources.hurry(other)
    assert youtube.hurried == ["yt:x"]
    youtube.radios["x"] = [other]
    assert await sources.related("x", 7, Priority.USER) == [other]
    assert youtube.search_priorities == [Priority.USER]
    sources.hurry_related("x")
    assert youtube.hurried == ["yt:x", "x"]

    file.unlink()
    with pytest.raises(YouTubeError) as caught:
        await sources.resolve(track, Priority.NOW, "op")
    assert caught.value.kind == "file_missing"


async def test_local_song_outlasts_an_unreadable_folder(music, rig, lock):
    put(music, "a.mp3")
    rig.player.add([song("first")])
    await until(lambda: rig.player.state is State.PLAYING)
    await rig.commands.play(GUILD, "a", ALI)
    unlock = lock()
    rig.player.skip(ALI.requester)
    await until(lambda: rig.of_kind("track_failed"))
    (failure,) = rig.of_kind("track_failed")
    assert failure.message == TEXTS["file_unreadable"]
    assert [item.track.key for item in rig.player._failures.songs] == ["file:a.mp3"]
    unlock()


async def test_unreadable_folder_does_not_keep_songs_of_youtube_away(music, rig, lock):
    put(music, "a.mp3")
    lock()
    rig.youtube.found = [named()]
    added = await rig.commands.play(GUILD, "a", ALI)
    assert [item.track.key for item in added.items] == ["yt:a"]


async def test_song_that_was_found_half_copied_is_played_whole(music, rig):
    file = put(music, "a.mp3", UNKNOWN_LENGTH)
    os.utime(file, (1, 1))
    rig.player.add([song("first")])
    await until(lambda: rig.player.state is State.PLAYING)
    await rig.commands.play(GUILD, "a", ALI)
    (item,) = rig.player.queue.items
    assert item.track.duration is None
    put(music, "a.mp3")
    rig.player.skip(ALI.requester)
    await until(lambda: rig.player.current is item and rig.player.state is State.PLAYING)
    assert item.track.duration == 201 and item.track.title == "Gülpembe: canlı"
    assert await rig.commands.do(GUILD, "seek", ALI, to="1:40") == 100


async def test_song_plays_on_if_its_details_cannot_be_read(music, library):
    file = put(music, "a.mp3")
    track = await library.find("a")
    put(music, "a.mp3", NO_AUDIO)
    os.utime(file, (1, 1))
    stream = await Sources(FakeYouTube(), library).resolve(track, Priority.NOW, "op")
    assert (stream.url, stream.track) == (str(file.resolve()), track)


async def test_local_song_can_be_seeked_and_faded(music, rig):
    file = put(music, "a.mp3")
    await rig.commands.play(GUILD, "a", ALI)
    await until(lambda: rig.player.state is State.PLAYING)
    assert rig.deck.stream.url == str(file.resolve())
    rig.player.add([song("B")])

    assert await rig.commands.do(GUILD, "seek", ALI, to="1:40") == 100
    assert rig.deck.start == 100
    await rig.reach(10)
    await rig.tick()
    await rig.reach(5)
    assert rig.title == "B"
    assert rig.ends == [("Gülpembe: canlı", "ended")]
    assert rig.youtube.searches == []


@pytest.mark.parametrize("loaded_before", [False, True])
async def test_deleted_file_is_skipped_with_a_reason(music, rig, loaded_before):
    file = put(music, "a.mp3")
    rig.player.add([song("first")])
    await until(lambda: rig.player.state is State.PLAYING)
    await rig.commands.play(GUILD, "a", ALI)
    (item,) = rig.player.queue.items
    rig.player.add([song("B")])
    if loaded_before:  # as with a loop over the queue
        item.stream = await rig.player._loads._resolver.resolve(item.track, Priority.NOW, None)
    file.unlink()
    rig.player.skip(ALI.requester)
    await until(lambda: rig.title == "B" and rig.player.state is State.PLAYING)
    (failure,) = rig.of_kind("track_failed")
    assert failure.message == TEXTS["file_missing"] == "📁 Dosya artık kütüphanede yok."
    assert rig.of_kind("track_retry") == []
    assert [deck.key for deck in rig.decks] == ["yt:first", "yt:B"]
    assert rig.player._failures.songs == []
    embed = build_embed(rig.player, failure.message)
    assert failure.message in [field.value for field in embed.fields]


async def test_card_and_queue_show_a_song_without_address(music, rig):
    put(music, "a_b.mp3", UNTAGGED)
    put(music, "c.mp3")
    for name in ("a_b", "c"):
        await rig.commands.play(GUILD, name, ALI)
    await until(lambda: rig.player.state is State.PLAYING)
    card = build_embed(rig.player)
    assert card.title == "a\\_b" and card.url is None and card.thumbnail.url is None
    fields = {field.name: field.value for field in card.fields}
    assert fields["Süre"] == "3:21" and fields["Sıradaki"] == "Gülpembe: canlı"
    assert "Gülpembe: canlı" in str(queue_embed(rig.player).to_dict())


async def test_autoplay_goes_on_from_the_last_youtube_song(music, rig):
    put(music, "a.mp3")
    rig.player._autoplay._resolver = rig.player._loads._resolver
    rig.player.set_autoplay(True)
    rig.youtube.radios["first"] = [song("next").track]
    rig.player.add([song("first")])
    await until(lambda: rig.player.state is State.PLAYING)
    await rig.commands.play(GUILD, "a", ALI)
    rig.player.skip(ALI.requester)
    await until(lambda: rig.player.state is State.PLAYING)
    rig.player.skip(ALI.requester)
    await until(lambda: rig.title == "next")
    assert [video_id for video_id, _ in rig.youtube.searches] == ["first"]


# --- Saving ---

ADDRESS = "https://rr1.googlevideo.com/videoplayback?expire=1&sig=SECRET"

# In place of FFmpeg: writes a file that PROBE can read, with the tags it was given. What else it
# does, the file `mode` in the folder says, perhaps with the seconds of sound it finds; `started`
# gets a line with its process id each time.
ENCODE = r"""
import os, sys, time
args, out = sys.argv[1:], sys.argv[-1]
folder = os.path.dirname(out)
mode, _, seconds = open(os.path.join(folder, "mode")).read().partition(" ")
print(os.getpid(), file=open(os.path.join(folder, "started"), "a"))
tags = [args[i + 1].partition("=") for i, arg in enumerate(args) if arg == "-metadata"]
minutes, seconds = divmod(int(seconds or 200), 60)
length = f"00:{minutes:02}:{seconds:02}.02"
lines = ["Input #0, mp3, from 'x':", "  Metadata:"]
lines += [f"    {name:16}: {value}" for name, _, value in tags]
lines += [f"  Duration: {length}, start: 0.0", "  Stream #0:0: Audio: mp3, 48000 Hz", ""]
with open(out, "wb") as file:
    file.write("\n".join(lines).encode())
if mode == "hang":
    time.sleep(60)
while mode == "wait" and not os.path.exists(os.path.join(folder, "go")):
    time.sleep(0.005)
if mode in ("resumed", "refused"):  # what a real one says
    print("[http @ 0x1] Will reconnect at 36 in 0 second(s), error=End of file.", file=sys.stderr)
if mode == "refused":
    print("[http @ 0x1] HTTP error 403 Forbidden", file=sys.stderr)
    print("\n".join(["[mp3 @ 0x2] something harmless"] * 30), file=sys.stderr)
if mode in ("fail", "full"):
    url = args[args.index("-i") + 1]
    print(f"[https @ 0x1] Opening '{url}' for reading", file=sys.stderr)
    print(f"[in#0 @ 0x2] Error opening input {url}: 403 Forbidden", file=sys.stderr)
    if mode == "full":
        print("[out#0/mp3 @ 0x3] Error muxing: No space left on device", file=sys.stderr)
    sys.exit(1)
"""


@pytest.fixture
def encoder(music, monkeypatch):
    """Sets what the stand-in for FFmpeg does."""

    def set_mode(mode):
        (music / "mode").write_text(mode)

    monkeypatch.setattr(mp3, "ENCODER", [sys.executable, "-I", "-S", "-c", ENCODE])
    set_mode("ok")
    return set_mode


def saved_files(music):
    return sorted(set(os.listdir(music)) - {"mode", "started", "go"})


def starts(music):
    log = music / "started"
    return log.read_text().split() if log.exists() else []


def is_running(pid):
    if os.name == "nt":
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True)
        return str(pid).encode() in listed.stdout
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    return True


def outcome_of(rig):
    """The one event that tells how a save went."""
    (event,) = [e for e in rig.events if e.kind in ("track_saved", "save_failed")]
    return event


def saved_or_not(rig):
    return [e.kind for e in rig.events if e.kind in ("track_saved", "save_failed")]


async def save(rig, text="x"):
    """Play the first song that is found, save it, and wait for the end of that."""
    before = len(saved_or_not(rig))
    added = await rig.commands.play(GUILD, text, ALI, download=True)
    await until(lambda: len(saved_or_not(rig)) > before)
    return added.items[0]


def named(title="Şımarık", artist="Tarkan", duration=200, key="yt:a"):
    return Track(key, title, artist, duration, url="https://www.youtube.com/watch?v=a")


async def test_saved_song_can_be_played_by_name(music, rig, encoder):
    rig.youtube.found = [named()]
    item = await save(rig)
    event = outcome_of(rig)
    assert (event.kind, event.guild_id, event.op) == ("track_saved", GUILD, item.id)
    assert event.message == "💾 Kütüphaneye kaydedildi: Tarkan - Şımarık"
    assert saved_files(music) == ["Tarkan - Şımarık.mp3"]
    added = await rig.commands.play(GUILD, "tarkan - şımarık", ALI)
    (track,) = [item.track for item in added.items]
    assert track == Track("file:Tarkan - Şımarık.mp3", "Şımarık", "Tarkan", 200, source="file")
    assert event.data["track"] == track


async def test_songs_without_letters_do_not_block_each_other(music, library, encoder):
    for title, key in (("???", "yt:a"), ("***", "yt:b")):
        await library.save(stream_of(named(title, "", key=key)))
    assert saved_files(music) == ["yt_a.mp3", "yt_b.mp3"]
    with pytest.raises(UserError, match="zaten kütüphanede"):
        await library.save(stream_of(named("???", "", key="yt:a")))


@pytest.mark.parametrize("artist,title", [("AC/DC", "Thunderstruck"), ("4 Non", "What's Up?")])
async def test_saved_song_is_found_by_its_real_name(music, library, encoder, artist, title):
    saved = await library.save(stream_of(named(title, artist)))
    assert (await library.find(f"{artist} - {title}")).key == saved.key
    assert (await library.find(f"{artist.lower()} - {title}.mp3")).key == saved.key
    for typed in (title, f"{artist} - {title}?", f"{artist}/{title}"):  # only the full name
        assert await library.find(typed) is None


async def test_name_as_it_was_typed_comes_first(music, library, monkeypatch):
    for name in ("a_b.mp3", "a_b_.ogg"):
        put(music, name)
    assert (await library.find("a:b")).key == "file:a_b.mp3"
    assert (await library.find("a_b?")).key == "file:a_b_.ogg"
    # Linux takes such names.
    monkeypatch.setattr(library, "_names", lambda: ["a_b.mp3", "a:b.mp3"])
    monkeypatch.setattr(library, "_file", lambda name: music / name)
    monkeypatch.setattr(library, "_describe", lambda name, file: name)
    assert await library.find("a:b") == "a:b.mp3"


async def test_song_plays_while_it_is_saved(music, rig, encoder):
    encoder("wait")
    rig.youtube.found = [named()]
    await rig.commands.play(GUILD, "x", ALI, download=True)
    await until(lambda: rig.player.state is State.PLAYING and starts(music))
    assert rig.title == "Şımarık" and saved_or_not(rig) == []
    assert await Library(music).find("tarkan - şımarık") is None  # not before it is whole
    (music / "go").touch()
    await until(lambda: saved_or_not(rig))
    assert outcome_of(rig).kind == "track_saved"
    # Both used one address.
    assert [key for key, *_ in rig.youtube.calls] == ["yt:a"]


async def test_saves_run_one_at_a_time_and_ask_late(music, rig, encoder):
    encoder("wait")
    rig.player.add([song("first")])
    for name in ("b", "c"):
        rig.youtube.found = [named(name, key=f"yt:{name}")]
        await rig.commands.play(GUILD, "x", ALI, download=True)
    await until(lambda: starts(music))
    await asyncio.sleep(0.05)
    assert len(starts(music)) == 1
    assert [key for key, *_ in rig.youtube.calls] == ["yt:first", "yt:b"]
    (music / "go").touch()
    await until(lambda: len(saved_or_not(rig)) == 2)
    assert saved_files(music) == ["Tarkan - b.mp3", "Tarkan - c.mp3"]
    # What was found is kept for playing.
    assert all(usable(item.stream) for item in rig.player.queue.items)


@pytest.mark.parametrize("how", ["fail", "ok 60", "timeout", "close", "no program"])
async def test_broken_save_leaves_nothing(music, rig, encoder, monkeypatch, caplog, how):
    reason = {
        "fail": "sesi alınamadı",
        "ok 60": "yarıda kesildi",
        "timeout": "dakikada bitmedi",
        "close": "yeniden başlatılıyor",
        "no program": "sesi alınamadı",
    }[how]
    encoder(how if how in ("fail", "ok 60") else "hang")
    if how == "timeout":
        monkeypatch.setattr(library_module, "SAVE_SECONDS", 0.7)
    elif how == "no program":
        monkeypatch.setattr(mp3, "ENCODER", ["no-such-program"])
    rig.youtube.found = [named()]
    if how == "close":
        await rig.commands.play(GUILD, "x", ALI, download=True)
        await until(lambda: starts(music))
        started = time.monotonic()
        rig.commands.stop()
        await rig.commands.close()
        assert time.monotonic() - started < 0.3
    else:
        await save(rig)
        assert rig.player.state is State.PLAYING
    event = outcome_of(rig)
    assert event.kind == "save_failed" and event.level == "warning"
    assert reason in event.data["reason"] and event.message.endswith(event.data["reason"])
    assert saved_files(music) == []
    assert not any(map(is_running, starts(music)))
    assert "never retrieved" not in caplog.text


@pytest.mark.parametrize(
    "mode,found,known,ok",
    [
        ("refused", 192, 200, False),
        ("refused", 197, 200, False),
        ("refused", 198, 200, True),  # the known length is not exact
        ("resumed", 200, 200, True),
        ("resumed", 199, 200, True),
        ("resumed", 195, 200, False),
        ("ok", 190, 200, True),  # what YouTube says can be wrong
        ("ok", 189, 200, False),
        ("ok", 54, 60, True),
        ("ok", 53, 60, False),
        ("ok", 10, 12, True),
        ("ok", 9, 12, False),
        ("ok", 230, 200, True),
    ],
)
async def test_song_that_was_cut_off_is_not_kept(music, library, encoder, mode, found, known, ok):
    encoder(f"{mode} {found}")
    saving = library.save(stream_of(named(duration=known)))
    if ok:
        assert (await saving).duration == found
    else:
        with pytest.raises(UserError, match="yarıda kesildi"):
            await saving
    assert len(saved_files(music)) == ok


async def test_closing_tells_about_every_song_that_waits(music, rig, encoder):
    encoder("hang")
    for name in "abc":
        rig.youtube.found = [named(name, key=f"yt:{name}")]
        await rig.commands.play(GUILD, "x", ALI, download=True)
    rig.commands.stop()
    await rig.commands.close()
    failed = [e.data["track"].title for e in rig.of_kind("save_failed")]
    assert failed == ["a", "b", "c"] and saved_files(music) == []


async def test_save_that_is_cancelled_twice_still_cleans_up(music, library, encoder):
    encoder("hang")
    saving = asyncio.create_task(library.save(stream_of(named())))
    await until(lambda: starts(music))
    saving.cancel()
    await asyncio.sleep(0)
    saving.cancel()
    with pytest.raises(asyncio.CancelledError):
        await saving
    await until(lambda: saved_files(music) == [] and not is_running(*starts(music)))


@pytest.mark.parametrize(
    "duration,reason,asked", [(None, "Süresi bilinmiyor", 1), (7201, "2 saatten uzun", 1)]
)
async def test_live_and_long_songs_are_refused(music, rig, encoder, duration, reason, asked):
    rig.youtube.found = [named(duration=duration)]
    await save(rig)
    event = outcome_of(rig)
    assert event.kind == "save_failed" and reason in event.message
    assert starts(music) == [] and saved_files(music) == []
    await until(lambda: rig.player.state is State.PLAYING)
    assert len(rig.youtube.calls) == asked  # by the player


async def test_two_hours_are_not_too_long(music, library, encoder):
    with pytest.raises(UserError, match="yarıda kesildi"):  # the stand-in writes 3:20
        await library.save(stream_of(named(duration=7200)))


@pytest.mark.parametrize("missing,ok", [(0, True), (1, False)])
async def test_full_disk_is_refused(music, rig, encoder, monkeypatch, missing, ok):
    free = 2**30 + 200 * 40_000 - missing  # what has to stay, and the song at 320 kbit/s
    monkeypatch.setattr(shutil, "disk_usage", lambda path: shutil._ntuple_diskusage(1, 1, free))
    rig.youtube.found = [named()]
    await save(rig)
    if ok:
        assert outcome_of(rig).kind == "track_saved"
    else:
        assert "diskinde" in outcome_of(rig).data["reason"]
        assert starts(music) == [] and saved_files(music) == []


async def test_disk_that_fills_up_meanwhile(music, rig, encoder):
    encoder("full")
    rig.youtube.found = [named()]
    await save(rig)
    assert "diskinde" in outcome_of(rig).data["reason"] and saved_files(music) == []


@pytest.mark.parametrize(
    "title,artist,name",
    [
        ("a/b:c?", "", "a_b_c_"),
        ('<>:"/\\|?* a', "x", "x - _________ a"),
        ('<>:"/\\|?*', "x", "x - yt_a"),
        ("***", "", "yt_a"),
        ("🎵🎵", "", "yt_a"),
        ("99", "", "99"),
        ("../../eca", "", "_.._eca"),
        ("...", "", "yt_a"),
        ("...", "Tarkan", "Tarkan - yt_a"),
        (" Son... ", ". .", "Son"),
        ("bir\niki\tüç\0dört\x9f\ud83d", "", "bir iki üç dört"),
        ("CON", "", "_CON"),
        ("nul.txt", "", "_nul.txt"),
        ("Com¹ .x", "", "_Com¹ .x"),
        ("CON", "AC/DC", "AC_DC - CON"),
        ("x" * 300, "", "x" * 146),
        ("x" * 145 + ". y", "", "x" * 145),
        ("歌" * 150, "", "歌" * 82),  # 246 bytes
        ("a" + "🎵" * 150, "", "a" + "🎵" * 61),
    ],
)
async def test_odd_titles_become_valid_names(music, library, encoder, title, artist, name):
    track = await library.save(stream_of(named(title, artist)))
    assert track.key == f"file:{name}.mp3"
    assert saved_files(music) == [f"{name}.mp3"]
    assert len(f"{name}.mp3") <= 150 and len(f"{name}.mp3.part".encode()) <= 255
    assert library.path(track).parent == music.resolve()


@pytest.mark.parametrize("there", ["Tarkan - Şımarık.mp3", "TARKAN - simarik.ogg"])
async def test_song_that_is_there_is_not_fetched(music, rig, encoder, there):
    put(music, there)
    rig.player.add([song("first")])
    rig.youtube.found = [named()]
    await save(rig)
    assert "zaten kütüphanede" in outcome_of(rig).data["reason"]
    assert starts(music) == [] and saved_files(music) == [there]
    assert [key for key, *_ in rig.youtube.calls] == ["yt:first"]


async def test_local_file_is_not_saved_again(music, rig, encoder):
    put(music, "a.mp3")
    await save(rig, "a")
    assert "zaten kütüphanede" in outcome_of(rig).data["reason"]
    assert starts(music) == [] and saved_files(music) == ["a.mp3"]


async def test_file_that_appears_meanwhile_is_not_overwritten(music, rig, encoder, monkeypatch):
    encoder("wait")
    rig.youtube.found = [named()]
    await rig.commands.play(GUILD, "x", ALI, download=True)
    await until(lambda: starts(music))
    file = put(music, "Tarkan - Şımarık.mp3", OGG)
    before = file.read_bytes()
    if os.name == "posix":  # even if it came after the last look
        monkeypatch.setattr(Library, "_names", lambda self: [])
    (music / "go").touch()
    await until(lambda: saved_or_not(rig))
    assert "zaten kütüphanede" in outcome_of(rig).data["reason"]
    assert file.read_bytes() == before and saved_files(music) == [file.name]


async def test_folder_that_cannot_be_written(tmp_path, encoder, caplog):
    (tmp_path / "blocked").touch()
    with pytest.raises(UserError, match="klasörüne yazılamadı"):
        await Library(tmp_path / "blocked").save(stream_of(named()))
    assert caplog.records


async def test_missing_folder_is_created(tmp_path, music, encoder):
    encoder("ok")
    folder = tmp_path / "new"
    with pytest.raises(UserError, match="sesi alınamadı"):  # the stand-in finds no `mode` there
        await Library(folder).save(stream_of(named()))
    assert folder.is_dir()


@pytest.mark.parametrize("mode", ["fail", "full"])
async def test_address_never_reaches_the_log(music, rig, encoder, caplog, mode):
    caplog.set_level(logging.DEBUG)
    encoder(mode)
    track = named()
    rig.youtube.found = [track]
    rig.youtube.results["yt:a"] = Stream(ADDRESS, {"Cookie": "SECRET"}, track, None)
    await save(rig)
    assert "403 Forbidden" in caplog.text  # but the reason does
    told = caplog.text + "".join(f"{event.message} {event.data}" for event in rig.events)
    for part in ("googlevideo", "videoplayback", "SECRET"):
        assert part not in told


async def test_link_is_saved_under_its_real_name(music, rig, encoder):
    full = Track("yt:dQw4w9WgXcQ", "Başlık", "Sanatçı", 200)
    rig.youtube.results[full.key] = stream_of(full)
    rig.player.add([song("first")])
    await save(rig, "https://youtu.be/dQw4w9WgXcQ")
    assert saved_files(music) == ["Sanatçı - Başlık.mp3"]
    assert [key for key, *_ in rig.youtube.calls].count(full.key) <= 2  # the real one shares them


async def test_failed_lookup_is_the_reason(music, rig, encoder):
    rig.player.add([song("first")])
    rig.youtube.results["yt:a"] = YouTubeError("unavailable", "Private video")
    rig.youtube.found = [named()]
    await save(rig)
    assert outcome_of(rig).data["reason"] == TEXTS["unavailable"]


@pytest.mark.parametrize("kind", ACCESS_PROBLEMS)
async def test_youtube_that_refuses_is_not_asked_for_every_song(music, rig, encoder, kind):
    rig.player.add([song("first")])
    rig.youtube.results["yt:a"] = held = asyncio.get_running_loop().create_future()
    items = {}
    for name in "abcd":
        rig.youtube.found = [named(name, key=f"yt:{name}")]
        added = await rig.commands.play(GUILD, "x", ALI, download=True)
        items[name] = added.items[0]
    await rig.commands.play(GUILD, "https://example.com/e", ALI, download=True)
    rig.youtube.results["url:https://example.com/e"] = stream_of(named("e", key="url:e"))
    items["c"].stream = stream_of(items["c"].track)  # known already
    held.set_result(YouTubeError(kind, "refused"))
    await until(lambda: len(saved_or_not(rig)) == 5)
    failed = {e.data["track"].title: e.data["reason"] for e in rig.of_kind("save_failed")}
    assert failed == dict.fromkeys("abd", TEXTS[kind])
    assert saved_files(music) == ["Tarkan - c.mp3", "Tarkan - e.mp3"]
    assert not {"yt:b", "yt:c", "yt:d"} & {key for key, *_ in rig.youtube.calls}

    await save(rig)  # a later one tries again
    assert "yt:d" in [key for key, *_ in rig.youtube.calls]


@pytest.mark.parametrize("link,kind", [("x", "unavailable"), ("https://example.com/a", "blocked")])
async def test_other_failure_is_only_about_its_song(music, rig, encoder, link, kind):
    rig.player.add([song("first")])
    failure = YouTubeError(kind, "x")
    rig.youtube.results |= {"yt:a": failure, "url:https://example.com/a": failure}
    rig.youtube.found = [named()]
    await rig.commands.play(GUILD, link, ALI, download=True)
    rig.youtube.found = [named("b", key="yt:b")]
    await rig.commands.play(GUILD, "x", ALI, download=True)
    await until(lambda: len(saved_or_not(rig)) == 2)
    assert saved_files(music) == ["Tarkan - b.mp3"]


async def test_refused_command_saves_nothing(music, rig, encoder):
    rig.youtube.lists["PL1"] = ("Liste", [named()])
    with pytest.raises(UserError, match="Listeler kaydedilemez"):
        await rig.commands.play(GUILD, "https://youtube.com/playlist?list=PL1", ALI, download=True)
    assert rig.youtube.asked == []  # nobody waits for the list either
    rig.youtube.found = []
    with pytest.raises(UserError, match="Sonuç bulunamadı"):
        await rig.commands.play(GUILD, "x", ALI, download=True)
    await settle()
    assert saved_or_not(rig) == [] and rig.title is None and rig.queued == []


async def test_leftovers_are_removed_and_nothing_else(music, library):
    part = f"eca-bot-{'0a' * 16}.mp3.part"
    others = [
        "Tarkan - Şımarık.mp3.part",
        "Tarkan - Şımarık.mp3",
        f"x{part}",
        f"{part}2",
        part.replace("0a", "0A"),
        part.replace("0a", "0g"),
    ]
    if os.name == "nt":
        others.remove(part.replace("0a", "0A"))  # the same file
    for name in (part, *others):
        put(music, name)
    folder = f"eca-bot-{'1b' * 16}.mp3.part"
    (music / folder).mkdir()
    library.remove_leftovers()
    assert saved_files(music) == sorted([*others, folder])
    Library(music / "none").remove_leftovers()


def test_command_for_ffmpeg():
    stream = Stream(ADDRESS, {"User-Agent": "ua", "Referer": "r"}, named("a=b\n c\0"), None)
    args = mp3.mp3_args(stream, Path("out.mp3.part"))
    assert args[: len(mp3.ENCODER)] == mp3.ENCODER
    if os.name == "posix":
        assert args[0] == "nice"
    before, after = args[: args.index("-i")], args[args.index("-i") + 1 :]
    assert "-reconnect" in before and before[before.index("-user_agent") + 1] == "ua"
    assert before[before.index("-headers") + 1] == "Referer: r\r\n"
    options = dict(zip(after, after[1:], strict=False))
    assert after[0] == ADDRESS and after[-1] == "out.mp3.part"
    assert (options["-c:a"], options["-q:a"], options["-f"]) == ("libmp3lame", "2", "mp3")
    assert options["-threads"] == "1" and "-vn" in after
    assert "title=a=b c" in after and "artist=Tarkan" in after
