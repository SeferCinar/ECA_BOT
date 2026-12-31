import asyncio
import logging
import re
import sys
import time
from functools import partial
from pathlib import Path

import pytest
from fakes import FakeLibrary, FakeResolver, MemoryStore, Rig, settle, song, stream_of

from eca_bot.core.blocks import Blocks
from eca_bot.core.commands import ACTION_NAMES, ACTIONS, Commands, parse_seek
from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.settings import SETTINGS, Settings
from eca_bot.core.texts import UNEXPECTED
from eca_bot.model import Actor, Priority, Requester, Track
from eca_bot.player.player import State
from eca_bot.storage.db import Database
from eca_bot.storage.marks import MarkStore
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.errors import TEXTS, YouTubeError

ID = "dQw4w9WgXcQ"
LINK = f"https://youtu.be/{ID}?si=abc"
ALI = Actor(Requester(1, "Ali"), "discord")
VELI = Actor(Requester(7, "Veli"), "card")
GUILD = 5


class FakeYouTube(FakeResolver):
    """`found` and `lists[ref]` are results, exceptions, or Futures that give one of them."""

    def __init__(self):
        super().__init__()
        self.found = []
        self.lists = {}
        self.asked = []
        self.jobs = []

    async def search(self, query, limit=5):
        self.asked.append(query)
        return await self._give(self.found)

    async def collection(self, ref, limit=500):
        self.asked.append((ref, limit))
        return await self._give(self.lists[ref])

    @staticmethod
    async def _give(result):
        if isinstance(result, asyncio.Future):
            result = await result
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture
async def rig(caplog):
    rig = Rig()
    rig.youtube = rig.player._loads._resolver = rig.resolver = FakeYouTube()
    settings = Settings(MemoryStore(), rig.bus)
    rig.library = FakeLibrary()
    rig.db = await Database.open(Path(":memory:"))
    rig.blocks = Blocks(MarkStore(rig.db))
    rig.player.is_blocked = partial(rig.blocks.has, GUILD)
    rig.commands = Commands(
        rig.youtube, rig.bus, lambda guild_id: rig.player, settings, rig.library, rig.blocks
    )
    rig.commands.player(GUILD)
    yield rig
    await rig.commands.close()
    await rig.player.detach()
    await rig.db.close()
    await settle()
    assert rig.open_decks == []
    assert "never retrieved" not in caplog.text


@pytest.fixture
async def playing(rig):
    """A is playing, B and C wait."""
    await rig.play(song("A"), song("B"), song("C"))
    rig.deck.play(60)
    rig.events.clear()
    return rig


def tracks(*names):
    return [Track(f"yt:{name}", name, "Sanatçı", 200) for name in names]


def last_command(rig):
    (event,) = rig.of_kind("command")
    return event


async def refused(work):
    with pytest.raises(UserError) as caught:
        await work
    return str(caught.value)


# --- play ---


async def test_link_is_queued_without_waiting(playing):
    rig = playing
    held = rig.youtube.results[f"yt:{ID}"] = asyncio.get_running_loop().create_future()
    added = await rig.commands.play(GUILD, LINK, ALI)
    (item,) = added.items
    assert rig.player.queue.items[-1] is item and item.requester is ALI.requester
    assert (added.position, added.paused, added.title) == (3, False, None)
    # The worker replaces a title only if it is the address.
    assert item.track.title == item.track.url == f"https://www.youtube.com/watch?v={ID}"
    await settle()
    assert rig.youtube.calls[-1] == (f"yt:{ID}", Priority.BACKGROUND, item.id)

    rig.events.clear()
    full = Track(f"yt:{ID}", "Başlık", "Sanatçı", 200)
    held.set_result(stream_of(full))
    await settle()
    assert item.track == full and item.stream.track == full
    assert [e.kind for e in rig.events] == ["player_changed"]


async def test_link_that_plays_at_once_is_looked_up_only_by_the_player(rig):
    await rig.player.attach(rig.output)
    added = await rig.commands.play(GUILD, LINK, ALI)
    await settle()
    assert added.position == 0 and rig.player.current is added.items[0]
    assert [priority for _, priority, _ in rig.youtube.calls] == [Priority.NOW]


async def test_looked_up_address_is_used_when_the_song_plays(playing):
    rig = playing
    await rig.commands.play(GUILD, LINK, ALI)
    await settle()
    calls = len(rig.youtube.calls)
    rig.player.queue.items = rig.player.queue.items[-1:]
    await rig.commands.do(GUILD, "skip", ALI)
    await settle()
    assert rig.deck.key == f"yt:{ID}"
    assert len(rig.youtube.calls) == calls


async def test_failed_lookup_is_silent(playing, caplog):
    caplog.set_level(logging.DEBUG)
    rig = playing
    rig.youtube.results[f"yt:{ID}"] = YouTubeError("unavailable", "Private video")
    rig.youtube.results["url:https://example.com/a"] = RuntimeError("boom")
    await rig.commands.play(GUILD, LINK, ALI)
    await rig.commands.play(GUILD, "https://example.com/a", ALI)
    await settle()
    assert not rig.commands._lookups
    (record,) = caplog.records  # only what was not expected
    assert (record.levelno, record.exc_info[0]) == (logging.DEBUG, RuntimeError)
    assert len(rig.player.queue.items) == 4
    assert all(e.level != "warning" for e in rig.events)


async def test_lookup_of_a_removed_song_changes_nothing(playing):
    rig = playing
    held = rig.youtube.results[f"yt:{ID}"] = asyncio.get_running_loop().create_future()
    (item,) = (await rig.commands.play(GUILD, LINK, ALI)).items
    await settle()
    await rig.commands.do(GUILD, "remove", ALI, item_id=item.id)
    rig.events.clear()
    held.set_result(stream_of(Track(f"yt:{ID}", "Başlık")))
    await settle()
    assert item.stream is None and rig.events == []


async def test_close_cancels_lookups(playing):
    rig = playing
    held = rig.youtube.results[f"yt:{ID}"] = asyncio.get_running_loop().create_future()
    await rig.commands.play(GUILD, LINK, ALI)
    await settle()
    await rig.commands.close()
    assert held.cancelled() and not rig.commands._lookups

    calls = len(rig.youtube.calls)
    added = await rig.commands.play(GUILD, "https://example.com/a", ALI)
    await settle()
    assert added.position == 4 and len(rig.youtube.calls) == calls


async def test_link_that_starts_during_its_lookup_is_one_job(tmp_path):
    rig = Rig()
    fake = [sys.executable, "-I", "-S", str(Path(__file__).with_name("fake_worker.py"))]
    youtube = rig.player._loads._resolver = YouTube(rig.bus, command=fake, timeout=10.0, slots=1)
    settings = Settings(MemoryStore(), rig.bus)
    commands = Commands(
        youtube, rig.bus, lambda guild_id: rig.player, settings, FakeLibrary(), None
    )
    a = song("A")
    a.stream = stream_of(a.track)
    await rig.play(a)
    async with asyncio.timeout(10):
        blocker = asyncio.create_task(youtube.search(f"wait-for:{tmp_path / 'go'}"))
        while not youtube.jobs:
            await asyncio.sleep(0.005)
        (item,) = (await commands.play(GUILD, LINK, ALI)).items
        await settle()
        await commands.do(GUILD, "skip", ALI)
        await settle()
        assert rig.player.current is item and rig.player.state is State.PREPARING
        (job,) = youtube._queue
        assert (job.callers, job.priority) == (2, Priority.NOW)
        (tmp_path / "go").touch()
        await blocker
        while rig.player.state is not State.PLAYING:
            await asyncio.sleep(0.005)
    started = [e.op for e in rig.of_kind("youtube_job_started") if e.data["name"] == "resolve"]
    assert started == [item.id]
    await commands.close()
    await rig.player.detach()
    await youtube.close()


# --- Several at the same time ---


async def begin(*works):
    tasks = []
    for work in works:
        tasks.append(asyncio.create_task(work))
        await settle()
    return tasks


@pytest.fixture
async def slow(playing):
    """The search takes until `slow.found` gets its result; the list is there at once."""
    playing.youtube.found = asyncio.get_running_loop().create_future()
    playing.youtube.lists["PLabc"] = ("Listem", tracks("X", "Y"))
    yield playing
    assert playing.commands._adding == {}


async def test_songs_are_queued_in_the_order_of_the_commands(slow):
    do = slow.commands
    works = await begin(
        do.play(GUILD, "search", ALI),
        do.play(GUILD, "youtube.com/playlist?list=PLabc", ALI),
        do.add_track(GUILD, tracks("Z")[0], ALI),
    )
    assert slow.queued == ["B", "C"]
    assert ("PLabc", 500) in slow.youtube.asked  # asked for while the search still runs
    slow.youtube.found.set_result(tracks("S"))
    added = await asyncio.gather(*works)
    assert slow.queued == ["B", "C", "S", "X", "Y", "Z"]
    assert [one.position for one in added] == [3, 4, 6]


async def test_failed_command_lets_the_next_one_through(slow):
    works = await begin(
        slow.commands.play(GUILD, "search", ALI),
        slow.commands.add_track(GUILD, tracks("Z")[0], ALI),
    )
    slow.youtube.found.set_result(YouTubeError("network", "down"))
    assert await refused(works[0]) == TEXTS["network"]
    await works[1]
    assert slow.queued == ["B", "C", "Z"]


async def test_cancelled_command_lets_the_next_one_through(slow):
    works = await begin(
        slow.commands.play(GUILD, "search", ALI),
        slow.commands.add_track(GUILD, tracks("Z")[0], ALI),
    )
    works[0].cancel()
    await works[1]
    assert slow.queued == ["B", "C", "Z"]


@pytest.mark.parametrize("ending", ["cancelled", "failed"])
async def test_command_that_is_over_early_does_not_let_others_overtake(slow, ending):
    slow.youtube.lists["PLbad"] = YouTubeError("unavailable", "gone")
    second = "youtube.com/playlist?list=" + ("PLbad" if ending == "failed" else "PLabc")
    works = await begin(
        slow.commands.play(GUILD, "search", ALI),
        slow.commands.play(GUILD, second, ALI),
        slow.commands.add_track(GUILD, tracks("Z")[0], ALI),
    )
    works[1].cancel()  # does nothing if it has failed already
    await settle()
    assert works[1].done() and not works[2].done()
    slow.youtube.found.set_result(tracks("S"))
    await asyncio.gather(works[0], works[2])
    assert works[1].cancelled() == (ending == "cancelled")
    if ending == "failed":
        assert await refused(works[1]) == TEXTS["unavailable"]
    assert slow.queued == ["B", "C", "S", "Z"]


async def test_other_commands_do_not_wait_for_a_search(slow):
    works = await begin(
        slow.commands.play(GUILD, "search", ALI),
        slow.commands.add_track(GUILD, tracks("Z")[0], ALI),
    )
    async with asyncio.timeout(5):
        for action in ("pause", "resume", "skip", "clear", "stop"):
            await slow.commands.do(GUILD, action, ALI)
    slow.youtube.found.set_result(tracks("S"))
    added = await asyncio.gather(*works)
    assert [one.position for one in added] == [0, 1]
    assert (slow.title, slow.queued) == ("S", ["Z"])


async def test_guilds_do_not_wait_for_each_other(slow):
    other = Rig()
    players = {GUILD: slow.player, 6: other.player}
    slow.commands._make_player = players.get
    (work,) = await begin(slow.commands.play(GUILD, "search", ALI))
    async with asyncio.timeout(5):
        await slow.commands.add_track(6, tracks("Z")[0], ALI)
    assert other.queued == ["Z"]
    slow.youtube.found.set_result(tracks("S"))
    await work


async def test_add_tracks(playing):
    rig = playing

    async def fetch():
        return "Listem", tracks("X", "Y")

    async def fetch_nothing():
        return "Boş", []

    added = await rig.commands.add_tracks(GUILD, fetch, VELI, action="playlist")
    assert (added.title, added.position, rig.queued) == ("Listem", 3, ["B", "C", "X", "Y"])
    assert {item.requester for item in added.items} == {VELI.requester}
    assert last_command(rig).data["action"] == "playlist"
    rig.events.clear()
    assert "şarkı yok" in await refused(
        rig.commands.add_tracks(GUILD, fetch_nothing, ALI, action="playlist")
    )
    assert last_command(rig).data["action"] == "playlist"


# --- Links ---


async def test_text_plays_first_result(rig):
    await rig.player.attach(rig.output)
    rig.youtube.found = tracks("A", "B")
    added = await rig.commands.play(GUILD, "  bir şarkı ", ALI)
    await settle()
    assert rig.youtube.asked == ["bir şarkı"]
    assert [item.track.title for item in added.items] == ["A"]
    assert added.items[0].track.artist == "Sanatçı"
    assert (added.position, added.title, added.connected) == (0, None, True)
    assert rig.player.state is State.PLAYING

    await rig.player.detach()
    added = await rig.commands.play(GUILD, "x", ALI)
    assert (added.position, added.connected) == (2, False)


async def test_no_results(rig):
    assert await refused(rig.commands.play(GUILD, "yok", ALI)) == "🔍 Sonuç bulunamadı: yok"
    assert await refused(rig.commands.search("yok")) == "🔍 Sonuç bulunamadı: yok"
    assert rig.player.queue.items == []


async def test_empty_text_is_not_searched(rig):
    for text in ("", "   "):
        assert "yazmalısın" in await refused(rig.commands.play(GUILD, text, ALI))
        assert "yazmalısın" in await refused(rig.commands.search(text))
    assert rig.youtube.asked == []


async def test_collection_adds_all_in_order(playing):
    rig = playing
    rig.youtube.lists["PLabc"] = ("Listem", tracks("X", "Y", "Z"))
    added = await rig.commands.play(GUILD, "https://www.youtube.com/playlist?list=PLabc", ALI)
    assert rig.youtube.asked == [("PLabc", 500)]
    assert (added.title, added.position, len(added.items)) == ("Listem", 3, 3)
    assert rig.queued == ["B", "C", "X", "Y", "Z"]
    assert last_command(rig).op is None
    await settle()
    assert len(rig.youtube.calls) == 1  # nothing is looked up for lists


async def test_empty_collection(rig):
    rig.youtube.lists["PLabc"] = ("Listem", [])
    text = await refused(rig.commands.play(GUILD, "youtube.com/playlist?list=PLabc", ALI))
    assert text.startswith("📭")


async def test_paused_flag(playing):
    rig = playing
    await rig.commands.do(GUILD, "pause", ALI)
    assert (await rig.commands.add_track(GUILD, tracks("X")[0], ALI)).paused is True
    await rig.commands.do(GUILD, "resume", ALI)
    assert (await rig.commands.add_track(GUILD, tracks("Y")[0], ALI)).paused is False


async def test_songs_wait_without_an_output(rig):
    first = await rig.commands.add_track(GUILD, tracks("X")[0], ALI)
    second = await rig.commands.play(GUILD, LINK, ALI)
    assert (first.position, second.position) == (1, 2)
    assert rig.player.state is State.IDLE


async def test_user_songs_replace_autoplay_songs(playing):
    rig = playing
    rig.player.queue.items = [song("Pick", autoplay=True)]
    added = await rig.commands.add_track(GUILD, tracks("X")[0], ALI)
    assert added.position == 1 and rig.queued == ["X"]


@pytest.mark.parametrize(
    "link",
    [
        "http://localhost:8080/a",
        "http://LOCALHOST./a",
        "http://localhost../a",
        "http://pot-provider:4416/",
        "http://nas.local/a.mp3",
        "http://db.internal",
        "http://x.localhost",
        "http://127.0.0.1/",
        "http://user:pw@127.0.0.1/",
        "http://10.0.0.5",
        "http://192.168.1.1:80",
        "http://169.254.169.254/latest",
        "http://100.64.0.1",
        "http://0.0.0.0",
        "http://224.0.0.1",
        "http://[::1]/",
        "http://[fe80::1]",
        "http://[fc00::1]:80/x",
        "http://[::ffff:10.0.0.1]",
        "http://127.1",
        "http://2130706433",
        "http://0x7f.0.0.1",
        "http://0177.0.0.1",
        "http://１２７。0.0.1/",
        "http://127%2E0.0.1/",
        "http://127.0.0.1\\@example.com/",
        "http://a..é/",
        "http://localhost.localdomain/",
        "http://[fec0::1]/",
        "http://[::127.0.0.1]/",
        "http://[::ffff:0:127.0.0.1]/",
        "http://[64:ff9b::10.0.0.1]/",
    ],
)
async def test_local_addresses_are_refused(rig, link):
    assert "herkese açık" in await refused(rig.commands.play(GUILD, link, ALI))
    assert rig.player.queue.items == [] and rig.youtube.calls == []


@pytest.mark.parametrize("host", ["rr1---sn-x.googlevideo.com", "GOOGLEVIDEO.com."])
async def test_expiring_addresses_are_refused(rig, host):
    text = await refused(rig.commands.play(GUILD, f"https://{host}/videoplayback?expire=1", ALI))
    assert "geçersiz olur" in text and rig.player.queue.items == []


@pytest.mark.parametrize(
    "link",
    [
        "https://soundcloud.com/a/b",
        "https://8.8.8.8/a.mp3",
        "http://[2606:4700::1111]/a",
        "http://[::ffff:8.8.8.8]/a",
        "https://müzik.example/a",
        "https://notgooglevideo.com/a",
    ],
)
async def test_other_addresses_are_queued(rig, link):
    (item,) = (await rig.commands.play(GUILD, link, ALI)).items
    assert item.track == Track(f"url:{link}", link, url=link)


# --- Failures ---


async def test_youtube_error_becomes_user_error(rig):
    rig.youtube.found = YouTubeError("bot_check", "Sign in")
    assert await refused(rig.commands.play(GUILD, "x", ALI)) == TEXTS["bot_check"]
    event = last_command(rig)
    assert (event.level, event.data["error"]) == ("info", TEXTS["bot_check"])
    assert "Sign in" not in str(event)


async def test_unexpected_error_is_logged_and_hidden(rig, caplog):
    rig.youtube.found = RuntimeError("boom")
    text = await refused(rig.commands.play(GUILD, "x", ALI))
    assert "boom" not in text
    event = last_command(rig)
    assert (event.level, event.data["error"]) == ("error", text)
    assert [r.exc_info[0] for r in caplog.records] == [RuntimeError]


async def test_secrets_in_the_text_are_not_logged(rig):
    query = "a b https://h/v?sig=SECRET"
    assert query in await refused(rig.commands.play(GUILD, query, ALI))
    event = last_command(rig)
    assert "https://h/v" in event.message and "https://h/v" in event.data["error"]
    assert "SECRET" not in str(event)


async def test_cancelled_command_does_not_look_successful(rig, caplog):
    caplog.set_level(logging.DEBUG)
    rig.youtube.found = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(rig.commands.play(GUILD, "x", ALI))
    await settle()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert "error" in last_command(rig).data
    assert caplog.records == []


async def test_unknown_action(rig):
    with pytest.raises(ValueError, match="dance"):
        await rig.commands.do(GUILD, "dance", ALI)


@pytest.mark.parametrize(
    "action,args,needle",
    [
        ("volume", {"level": 101}, "0-100"),
        ("volume", {"level": -1}, "0-100"),
        ("crossfade", {"seconds": 13}, "0-12"),
        ("crossfade", {"seconds": -1}, "0-12"),
        ("remove", {"position": 0}, "1-2"),
        ("remove", {"position": 3}, "1-2"),
        ("remove", {"item_id": "gone"}, "kuyrukta değil"),
        ("loop", {"mode": "both"}, "off, song, queue"),
        ("filter", {"name": "loud"}, "off, bassboost"),
        ("seek", {"to": "abc"}, "1:30"),
        ("seek", {"to": "3:20"}, "3:20"),
    ],
)
async def test_limits(playing, action, args, needle):
    player = playing.player

    def settings():
        return (player.volume, player.crossfade, player.queue.loop, player.filter, player.position)

    before = settings()
    text = await refused(playing.commands.do(GUILD, action, ALI, **args))
    assert needle in text
    assert settings() == before and playing.queued == ["B", "C"]
    assert last_command(playing).data["error"] == text
    assert last_command(playing).level == "info"
    assert not playing.of_kind("player_changed")


async def test_commands_that_need_songs(rig):
    for action, args in (("skip", {}), ("seek", {"to": "5"}), ("pause", {}), ("stop", {})):
        assert "çalmıyor" in await refused(rig.commands.do(GUILD, action, ALI, **args))
    assert "Kuyruk boş" in await refused(rig.commands.do(GUILD, "remove", ALI, position=1))
    assert "en az 2" in await refused(rig.commands.do(GUILD, "shuffle", ALI))
    assert await rig.commands.do(GUILD, "clear", ALI) == 0


# --- Actions ---


async def test_skip_and_previous(playing):
    rig, a = playing, playing.player.current
    assert await rig.commands.do(GUILD, "skip", VELI) is a
    assert last_command(rig).op == a.id
    (ended,) = rig.of_kind("play_ended")
    assert (ended.data["by_id"], ended.data["by_name"]) == (7, "Veli")
    await settle()
    rig.events.clear()
    assert await rig.commands.do(GUILD, "previous", VELI) is a
    assert last_command(rig).op == a.id and rig.player.current is a


async def test_pause_resume_stop(playing):
    rig, a = playing, playing.player.current
    for action, state in (("pause", State.PAUSED), ("resume", State.PLAYING)):
        assert await rig.commands.do(GUILD, action, ALI) is None
        assert rig.player.state is state
    assert await rig.commands.do(GUILD, "stop", ALI) is None
    assert rig.player.state is State.IDLE and rig.queued == []
    assert [e.op for e in rig.of_kind("command")] == [a.id, a.id, None]


async def test_seek_returns_the_new_position(playing):
    assert await playing.commands.do(GUILD, "seek", ALI, to="+15") == 75
    assert playing.deck.start == 75
    assert await playing.commands.do(GUILD, "seek", ALI, to="-1:20") == 0


async def test_quick_relative_seeks_add_up(playing):
    works = [playing.commands.do(GUILD, "seek", ALI, to=to) for to in ("+15", "+15", "-5")]
    assert await asyncio.gather(*works) == [75, 90, 85]
    assert playing.deck.start == 85


async def test_settings(playing):
    do, player = playing.commands.do, playing.player
    assert await do(GUILD, "filter", ALI, name="nightcore") is None
    assert player.filter == "nightcore" and playing.deck.filter == "nightcore"
    for name in ("off", None):
        await do(GUILD, "filter", ALI, name=name)
        assert player.filter is None
    await do(GUILD, "volume", ALI, level=100)
    await do(GUILD, "crossfade", ALI, seconds=12)
    await do(GUILD, "loop", ALI, mode="queue")
    assert (player.volume, player.crossfade, player.queue.loop) == (100, 12, "queue")
    assert await do(GUILD, "autoplay", ALI, on=None) is True
    assert await do(GUILD, "autoplay", ALI, on=True) is True
    assert await do(GUILD, "autoplay", ALI, on=None) is False
    assert player.autoplay is False


async def test_queue_actions(playing):
    do, (b, c) = playing.commands.do, playing.player.queue.items
    assert await do(GUILD, "remove", ALI, position=2) is c
    assert await do(GUILD, "remove", ALI, item_id=b.id) is b
    assert [e.op for e in playing.of_kind("command")] == [c.id, b.id]
    playing.player.add([b, c])
    await do(GUILD, "shuffle", ALI)
    assert sorted(playing.queued) == ["B", "C"]
    playing.events.clear()
    assert await do(GUILD, "clear", ALI) == 2
    assert playing.queued == [] and playing.title == "A"
    assert len(playing.of_kind("player_changed")) == 1


async def test_move_while_the_queue_changes(playing):
    rig, do = playing, playing.commands.do
    b, c = rig.player.queue.items
    await do(GUILD, "move", ALI, item_id=c.id, before=b.id)
    assert rig.queued == ["C", "B"]
    await do(GUILD, "move", ALI, item_id=c.id, before=None)
    assert rig.queued == ["B", "C"]

    d = song("D")
    rig.player.add([d])
    await do(GUILD, "skip", ALI)  # B is not in the queue any more
    for item_id, before in ((d.id, b.id), (b.id, d.id), (d.id, "gone"), ("gone", None)):
        text = await refused(do(GUILD, "move", ALI, item_id=item_id, before=before))
        assert "artık kuyrukta değil" in text
        assert rig.queued == ["C", "D"]


async def test_move_to_where_it_is_changes_nothing(playing):
    b, c = playing.player.queue.items
    for item_id, before in ((b.id, b.id), (b.id, c.id), (c.id, None)):
        await playing.commands.do(GUILD, "move", ALI, item_id=item_id, before=before)
    assert playing.queued == ["B", "C"]
    assert not playing.of_kind("player_changed")
    assert all("error" not in event.data for event in playing.of_kind("command"))


async def test_move_replaces_a_prepared_song(playing):
    rig, (b, c) = playing, playing.player.queue.items
    await rig.reach(12)
    prepared = rig.decks[-1]
    assert prepared.key == "yt:B" and not prepared.closed
    await rig.commands.do(GUILD, "move", ALI, item_id=c.id, before=b.id)
    assert prepared.closed
    await rig.finish()
    assert (rig.title, rig.deck.key, rig.queued) == ("C", "yt:C", ["B"])


async def test_autoplay_song_can_be_moved(rig):
    """It gets among songs of users only if somebody goes back from it."""
    await rig.play(song("A"), song("Auto", autoplay=True))
    await rig.commands.do(GUILD, "skip", ALI)
    b = song("B")
    rig.player.add([b])
    await rig.commands.do(GUILD, "previous", ALI)
    assert (rig.title, rig.queued) == ("A", ["Auto", "B"])
    auto = rig.player.queue.items[0]
    await rig.commands.do(GUILD, "move", ALI, item_id=auto.id, before=None)
    assert rig.queued == ["B", "Auto"]
    rig.player.add([song("C")])  # which replaces waiting autoplay songs, wherever they are
    assert rig.queued == ["B", "C"]


ARGUMENTS = {
    "seek": {"to": "10"},
    "filter": {"name": "8d"},
    "volume": {"level": 10},
    "loop": {"mode": "song"},
    "crossfade": {"seconds": 3},
    "normalize": {"on": False},
    "remove": {"position": 1},
}


@pytest.mark.parametrize("action", [*ACTIONS, "play", "add_track", "search"])
async def test_every_action_is_logged_with_actor(playing, action):
    rig, item = playing, playing.player.queue.items[0]
    rig.youtube.found = tracks("X")
    match action:
        case "play":
            await rig.commands.play(GUILD, "x", VELI)
        case "add_track":
            await rig.commands.add_track(GUILD, tracks("X")[0], VELI)
        case "search":
            assert await rig.commands.search("x", VELI, GUILD) == tracks("X")
        case "resume":
            rig.player.pause()
            await rig.commands.do(GUILD, action, VELI)
        case "move":
            await rig.commands.do(GUILD, action, VELI, item_id=item.id, before=None)
        case _:
            await rig.commands.do(GUILD, action, VELI, **ARGUMENTS.get(action, {}))
    event = last_command(rig)
    assert (event.level, event.guild_id) == ("info", GUILD)
    assert event.data.pop("seconds") >= 0
    assert event.data == {"action": action, "via": "card", "user_id": 7, "user_name": "Veli"}
    if action in ("play", "add_track"):
        assert event.op == rig.player.queue.items[-1].id
    if action in ("move", "remove"):
        assert event.op == item.id


def test_players_are_created_on_first_use():
    made = []

    def make(guild_id):
        made.append(guild_id)
        return Rig().player

    bus = EventBus()
    settings = Settings(MemoryStore(), bus)
    commands = Commands(FakeYouTube(), bus, make, settings, FakeLibrary(), None)
    assert commands.players == []
    first = commands.player(1)
    assert commands.player(1) is first and commands.players == [first]
    assert made == [1]


# --- Songs that autoplay leaves out ---


async def test_set_blocked_sends_one_event_only_if_something_changed(rig):
    (a,) = tracks("A")
    assert await rig.commands.set_blocked(GUILD, a, True, VELI) is True
    (event,) = rig.events
    assert (event.kind, event.level, event.guild_id) == ("blocks_changed", "info", GUILD)
    assert event.message == "🚫 Autoplay'den çıkarıldı: A (Veli)"
    assert event.data == {
        "track": a,
        "on": True,
        "via": "card",
        "user_id": 7,
        "user_name": "Veli",
    }
    rig.events.clear()
    assert await rig.commands.set_blocked(GUILD, a, True, ALI) is False
    assert rig.events == [] and rig.blocks.has(GUILD, a.key)

    assert await rig.commands.set_blocked(GUILD, a, False, ALI) is True
    (event,) = rig.events
    assert event.message == "📻 Autoplay'e geri alındı: A (Ali)" and event.data["on"] is False
    rig.events.clear()
    assert await rig.commands.set_blocked(GUILD, a, False, ALI) is False
    assert rig.events == [] and not rig.blocks.has(GUILD, a.key)


async def test_blocked_song_leaves_the_queue(rig):
    pick, own = song("X", autoplay=True), song("X")
    await rig.play(song("A"), pick)
    rig.player.queue.add([own])
    rig.events.clear()
    await rig.commands.set_blocked(GUILD, pick.track, True, ALI)
    assert rig.player.queue.items == [own]
    assert [event.kind for event in rig.events] == ["blocks_changed", "player_changed"]


async def test_blocking_makes_no_player(rig):
    assert await rig.commands.set_blocked(6, tracks("A")[0], True, ALI) is True
    assert rig.blocks.has(6, "yt:A") and 6 not in rig.commands._players


async def test_block_without_the_secrets_of_its_address(rig):
    link = "https://example.com/a.mp3?token=abc"
    await rig.commands.set_blocked(GUILD, Track(f"url:{link}", link, url=link), True, ALI)
    (event,) = rig.events
    assert "example.com/a.mp3" in event.message and "abc" not in event.message


async def test_block_that_cannot_be_saved(rig):
    await rig.db.run(lambda con: con.execute("DROP TABLE autoplay_blocks"))
    work = rig.commands.set_blocked(GUILD, tracks("A")[0], True, ALI)
    assert await refused(work) == UNEXPECTED
    assert not rig.blocks.has(GUILD, "yt:A") and rig.of_kind("blocks_changed") == []
    assert last_command(rig).data["action"] == "set_blocked"


async def test_block_of_a_cancelled_caller_is_carried_out(rig):
    pick = song("X", autoplay=True)
    await rig.play(song("A"), pick)
    caller = asyncio.create_task(rig.commands.set_blocked(GUILD, pick.track, True, ALI))
    await asyncio.sleep(0)
    caller.cancel()
    await asyncio.wait({caller})
    assert caller.cancelled()
    async with asyncio.timeout(5):
        while not rig.of_kind("blocks_changed"):
            await asyncio.sleep(0.002)
    assert rig.blocks.has(GUILD, "yt:X") and rig.queued == []


# --- Local files and find() ---

LOCAL = Track("file:Şarkı.mp3", "Şarkı", duration=200, source="file")


async def test_play_prefers_a_local_file(rig):
    rig.library.files["şarkı"] = LOCAL
    await rig.player.attach(rig.output)
    added = await rig.commands.play(GUILD, " şarkı ", ALI)
    assert [item.track for item in added.items] == [LOCAL]
    assert rig.youtube.asked == []


async def test_play_searches_if_there_is_no_file(rig):
    rig.youtube.found = tracks("A", "B")
    added = await rig.commands.play(GUILD, "şarkı", ALI)
    assert [item.track.title for item in added.items] == ["A"]
    assert rig.youtube.asked == ["şarkı"]


async def test_links_are_not_looked_for_in_the_folder(rig):
    rig.library.find = None  # would fail
    rig.youtube.lists["PL1"] = ("Liste", tracks("A"))
    for link in (LINK, "https://example.com/a", "https://youtube.com/playlist?list=PL1"):
        await rig.commands.play(GUILD, link, ALI)
        await rig.commands.find(link)


async def test_find_gives_what_play_would_queue(rig):
    rig.library.files["yerel"] = LOCAL
    rig.youtube.found = tracks("A", "B")
    rig.youtube.lists["PL1"] = ("Liste", tracks("C", "D"))
    find = rig.commands.find
    assert await find("yerel") == (None, [LOCAL])
    assert await find("a") == (None, tracks("A"))
    assert await find("https://youtube.com/playlist?list=PL1") == ("Liste", tracks("C", "D"))
    assert rig.events == [] and rig.player.queue.items == []


async def test_find_waits_for_the_details_of_a_link(rig):
    held = rig.youtube.results[f"yt:{ID}"] = asyncio.get_running_loop().create_future()
    finding = asyncio.create_task(rig.commands.find(LINK))
    await settle()
    assert not finding.done()
    full = Track(f"yt:{ID}", "Başlık", "Sanatçı", 200)
    held.set_result(stream_of(full))
    assert await finding == (None, [full])


async def test_list_that_begins_with_a_song_without_title_stays_whole(playing):
    rig = playing
    nameless = Track(
        "yt:C", "https://www.youtube.com/watch?v=C", url="https://www.youtube.com/watch?v=C"
    )
    songs = [nameless, *tracks("D")]
    rig.youtube.lists["PL1"] = ("Liste", songs)
    assert await rig.commands.find("https://youtube.com/playlist?list=PL1") == ("Liste", songs)
    await rig.commands.play(GUILD, "https://youtube.com/playlist?list=PL1", ALI)
    assert [item.track for item in rig.player.queue.items[-2:]] == songs
    await settle()
    assert [key for key, *_ in rig.youtube.calls] == ["yt:A"]  # as for every list


async def test_find_refuses_what_play_refuses(rig, caplog):
    find = rig.commands.find
    rig.youtube.lists |= {"PL1": ("Boş", []), "PL2": YouTubeError("network", "x")}
    rig.youtube.results[f"yt:{ID}"] = YouTubeError("unavailable", "Private video")
    assert "şarkı adı" in await refused(find("  "))
    assert "Sonuç bulunamadı" in await refused(find("yok"))
    assert "Bu listede" in await refused(find("https://youtube.com/playlist?list=PL1"))
    assert await refused(find("https://youtube.com/playlist?list=PL2")) == TEXTS["network"]
    assert "Bu adres açılamaz" in await refused(find("http://127.0.0.1/a"))
    assert await refused(find(LINK)) == TEXTS["unavailable"]
    assert not caplog.records
    rig.youtube.found = RuntimeError("boom")
    assert await refused(find("x")) == UNEXPECTED
    assert "boom" in caplog.text
    rig.commands.stop()
    assert "yeniden başlatılıyor" in await refused(find("x"))
    assert rig.events == []


# --- parse_seek ---


@pytest.mark.parametrize(
    "text,expected",
    [
        ("1:30", 90),
        ("90", 90),
        (" 1:02:03 ", 3723),
        ("0:05", 5),
        ("90:00", 5400),
        ("+15", 75.5),
        ("+ 15", 75.5),
        ("+1:00", 120.5),
        ("-10", 50.5),
        ("-90", 0),
        ("-1:00:00", 0),
    ],
)
def test_parse_seek(text, expected):
    assert parse_seek(text, 60.5) == expected


@pytest.mark.parametrize(
    "text",
    ["", " ", "abc", "+", "-", "1:", ":30", "1:2:3:4", "1.5", "1:60", "1:60:00", "1:-30", "--5",
     "²", "9" * 5000, "1 30", "1:30\n5"],
)  # fmt: skip
def test_parse_seek_rejects_nonsense(text):
    with pytest.raises(UserError, match="1:30"):
        parse_seek(text, 60)


# --- What the player offers for this ---


async def test_player_queue_methods_announce_changes(playing):
    player, (b, c) = playing.player, playing.player.queue.items
    changes = [
        lambda: player.reorder([c.id, b.id]),
        player.shuffle,
        lambda: player.remove(b.id),
        player.clear,
    ]
    for number, change in enumerate(changes, 1):
        change()
        assert len(playing.of_kind("player_changed")) == number
    assert player.remove(b.id) is None and player.clear() == 0
    assert len(playing.of_kind("player_changed")) == len(changes)


async def test_reorder_drops_a_song_prepared_too_early(playing):
    player, (b, c) = playing.player, playing.player.queue.items
    await playing.reach(12)
    prepared = playing.decks[-1]
    assert prepared.key == "yt:B" and not prepared.closed
    player.reorder([c.id, b.id])
    assert prepared.closed


async def test_learn_only_for_items_that_matter(playing):
    player, (b, _) = playing.player, playing.player.queue.items
    stream = stream_of(Track("yt:B", "Yeni ad"), time.time() + 9000)
    player.learn(b, stream)
    assert b.stream is stream and b.track.title == "Yeni ad"
    player.learn(player.current, stream_of(Track("yt:A", "Yeni A", duration=200)))
    assert playing.title == "Yeni A"
    gone = song("Gone")
    player.learn(gone, stream)
    assert gone.stream is None


# --- Saving a song of the queue ---


async def test_save_track(playing):
    a, (b, _) = playing.player.current, playing.player.queue.items
    await playing.commands.save_track(GUILD, a.id, ALI)
    await playing.commands.save_track(GUILD, b.id, ALI)
    await settle()
    assert [event.op for event in playing.of_kind("track_saved")] == [a.id, b.id]
    assert [(e.op, e.data["action"]) for e in playing.of_kind("command")] == [
        (a.id, "save"),
        (b.id, "save"),
    ]
    playing.events.clear()
    assert "kuyrukta değil" in await refused(playing.commands.save_track(GUILD, "gone", ALI))
    assert last_command(playing).data["action"] == "save"
    playing.commands.stop()
    assert "yeniden başlatılıyor" in await refused(playing.commands.save_track(GUILD, a.id, ALI))


# --- Carried out elsewhere ---


async def test_recorded_command(rig, caplog):
    with rig.commands.recorded("join", GUILD, ALI):
        assert rig.of_kind("command") == []
    event = last_command(rig)
    assert (event.data["action"], event.data["via"], event.data["user_name"]) == (
        "join",
        "discord",
        "Ali",
    )
    assert event.guild_id == GUILD and "error" not in event.data

    rig.events.clear()
    with pytest.raises(UserError, match="olmadı"), rig.commands.recorded("join", GUILD, ALI):
        raise UserError("olmadı")
    assert last_command(rig).data["error"] == "olmadı"

    rig.events.clear()
    with pytest.raises(UserError), rig.commands.recorded("join", GUILD, ALI):
        raise RuntimeError("boom")
    assert last_command(rig).level == "error" and "boom" in caplog.text


# --- The log ---


def test_every_command_has_a_name():
    folder = Path(__file__).parents[1] / "eca_bot"
    source = "\n".join(path.read_text(encoding="utf-8") for path in folder.rglob("*.py"))
    call = r"(?:recorded|_Call|_checking)\(\s*(?:inter, |interaction, )?|\baction="
    used = set(re.findall(rf'(?:{call})"(\w+)"', source)) | ACTIONS.keys()
    # Those of the playlists get only the end of it.
    playlists = (folder / "core/playlists.py").read_text(encoding="utf-8")
    ends = set(re.findall(r'_checking\("(\w+)"', playlists))
    used = (used - ends) | ACTIONS.keys() | {f"playlist_{end}" for end in ends}
    assert {"play", "add_track", "cookies", "playlist_import", "playlist_play", "join"} <= used
    assert used - ACTION_NAMES.keys() - SETTINGS.keys() == set()
    assert ACTION_NAMES.keys() - used == set()


async def test_the_log_calls_a_command_by_its_name(rig):
    rig.youtube.found = tracks("A")
    await rig.commands.search("a", ALI, GUILD)
    assert last_command(rig).message == f"🎮 Komut: Şarkı ara ({ALI.requester.name})"
    assert last_command(rig).data["action"] == "search"
    rig.events.clear()
    with rig.commands.recorded("something new", GUILD, ALI):
        pass
    assert last_command(rig).message.startswith("🎮 Komut: something new")
