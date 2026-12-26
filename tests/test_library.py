import asyncio
import logging
import os
import sys
import time

import pytest
from fakes import MemoryStore, Rig, song, stream_of
from test_commands import FakeYouTube

from eca_bot.core.commands import Commands
from eca_bot.core.settings import Settings
from eca_bot.core.sources import Sources
from eca_bot.discord_ui.card import build_embed
from eca_bot.discord_ui.pages import queue_embed
from eca_bot.model import Actor, Priority, Requester, Track
from eca_bot.player.interfaces import State
from eca_bot.player.records import usable
from eca_bot.storage import library as library_module
from eca_bot.storage.library import Library
from eca_bot.youtube.errors import TEXTS, YouTubeError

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


async def test_missing_folder_is_an_empty_one(tmp_path, caplog):
    library = Library(tmp_path / "none")
    assert await library.find("a") is None
    assert library.path(Track("file:a.mp3", "a")) is None
    assert not caplog.records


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
    rig.commands = Commands(rig.youtube, rig.bus, lambda guild_id: rig.player, settings, library)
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
    youtube.radios["x"] = [other]
    assert await sources.related("x", 7) == [other]

    file.unlink()
    with pytest.raises(YouTubeError) as caught:
        await sources.resolve(track, Priority.NOW, "op")
    assert caught.value.kind == "file_missing"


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
