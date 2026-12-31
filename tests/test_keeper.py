"""The queue and the position over a restart: Keeper, and QueueStore below it."""

import asyncio
import logging
import time

import pytest
from fakes import FakeOutput, MemoryStore, Rig, settle, song, stream_of

from eca_bot.core import keeper as keeper_module
from eca_bot.core.commands import Commands
from eca_bot.core.keeper import Keeper
from eca_bot.core.settings import Settings
from eca_bot.model import Requester, Track
from eca_bot.player.player import State
from eca_bot.storage.db import Database
from eca_bot.storage.queues import QueueStore

GUILD = 5
CHANNEL = 70
VELI = Requester(7, "Veli")


class SpiedStore(QueueStore):
    """`writes` has the kind of every write; with `error` all of them fail."""

    def __init__(self, db):
        super().__init__(db)
        self.writes = []
        self.error = None

    async def save(self, *args):
        self.writes.append("queue")
        if self.error:
            raise self.error
        await super().save(*args)

    async def save_position(self, guild_id, snapshot):
        self.writes.append("position")
        if self.error:
            raise self.error
        await super().save_position(guild_id, snapshot)


class Bot(Rig):
    """One run of the bot over a database that outlives it."""

    def __init__(self, db):
        super().__init__()
        self.store = SpiedStore(db)
        self.channel = None
        self.commands = Commands(
            None,
            self.bus,
            lambda guild_id: self.player,
            Settings(MemoryStore(), self.bus),
            None,
            None,
        )
        self.keeper = Keeper(self.commands, self.store, lambda guild_id: self.channel, self.bus)

    async def start(self):
        self.saved = await self.keeper.restore()
        self.commands.player(GUILD)
        self.keeper.start()
        return self

    async def play(self, *items):
        self.channel = CHANNEL
        await super().play(*items)

    async def leave(self):
        self.channel = None
        await self.player.detach()

    async def written(self, writes=1):
        async with asyncio.timeout(3):
            while len(self.store.writes) < writes:
                await asyncio.sleep(0.002)
        await self.store.load()  # after the write, on the thread of the database


@pytest.fixture
async def db(tmp_path):
    database = await Database.open(tmp_path / "eca.db")
    yield database
    await database.close()


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    """Changes are written soon, and positions only if a test asks for it."""
    monkeypatch.setattr(keeper_module, "WRITE_DELAY", 0.02)


@pytest.fixture
async def new_bot(db):
    """Starts another run of the bot. All that still run are ended after the test."""
    bots = []

    async def start():
        bots.append(Bot(db))
        return await bots[-1].start()

    yield start
    for bot in bots:
        await bot.keeper.close()
        await bot.player.detach()


async def stored(bot):
    (saved,) = await bot.store.load()
    return saved


def titles(saved):
    return [item.track.title for item in saved.items]


# --- Over a restart ---


async def test_queue_comes_back(new_bot):
    old = await new_bot()
    track = Track("yt:A", "Şarkı", "Sanatçı", 200, "https://a/watch?v=A", "https://a/A.jpg")
    items = [song("A"), song("B", None, requester=VELI), song("C", autoplay=True)]
    items[0].track = track
    items[1].resume_at = 30
    await old.play(*items)
    old.deck.play(150)
    await old.keeper.close()

    new = await new_bot()
    back = list(new.player.queue.items)
    assert [(i.id, i.track, i.requester, i.autoplay, i.resume_at) for i in back] == [
        (items[0].id, track, Requester(1, "Ali"), False, 150),
        (items[1].id, items[1].track, VELI, False, 30),
        (items[2].id, items[2].track, Requester(1, "Ali"), True, 0),
    ]
    (saved,) = new.saved
    assert (saved.guild_id, saved.channel_id, saved.active) == (GUILD, CHANNEL, True)
    assert abs(saved.saved_at - time.time()) < 5
    assert new.player.state is State.IDLE and new.decks == [] and new.events == []

    await new.player.attach(new.output)
    await settle()
    assert new.player.current is back[0] and new.deck.start == 150


async def test_restart_before_anything_happened_changes_nothing(new_bot):
    old = await new_bot()
    await old.play(song("A"))
    old.deck.play(150)
    await old.keeper.close()
    before = await stored(old)

    new = await new_bot()
    await new.keeper.close()
    after = await stored(new)
    assert new.store.writes == []
    assert (after.active, after.saved_at) == (True, before.saved_at)


async def test_change_before_the_return_keeps_what_the_return_needs(new_bot):
    old = await new_bot()
    await old.play(song("A"), song("B"), song("C"))
    old.deck.play(150)
    await old.keeper.close()
    before = await stored(old)

    second = await new_bot()
    for change in (lambda: second.player.set_volume(20), second.player.shuffle):
        writes = len(second.store.writes)
        change()
        await second.written(writes + 1)
        saved = await stored(second)
        assert (saved.active, saved.channel_id, saved.saved_at) == (True, CHANNEL, before.saved_at)
    await second.keeper.close()

    third = await new_bot()
    assert third.saved[0].active and third.saved[0].saved_at == before.saved_at
    assert sorted(titles(third.saved[0])) == ["A", "B", "C"]
    third.keeper.return_decided(GUILD)  # given up: from now on it is as it is
    await third.written()
    saved = await stored(third)
    assert (saved.active, saved.channel_id) == (False, None)
    assert saved.saved_at > before.saved_at


async def test_queue_that_was_emptied_before_the_return(new_bot, db):
    old = await new_bot()
    await old.play(song("A"))
    await old.keeper.close()
    second = await new_bot()
    second.player.clear()
    await second.keeper.close()

    third = Bot(db)
    (saved,) = await third.keeper.restore()
    assert saved.active and saved.items == []
    third.keeper.start()
    third.keeper.return_decided(GUILD)
    await third.written()
    assert not (await stored(third)).active
    await third.keeper.close()


async def test_playing_before_the_return_is_decided(new_bot, monkeypatch):
    """Somebody was faster. Until that is known, the time of the restart must not move."""
    monkeypatch.setattr(keeper_module, "POSITION_INTERVAL", 0.02)
    old = await new_bot()
    await old.play(song("A"))
    await old.keeper.close()
    before = await stored(old)

    new = await new_bot()
    new.channel = CHANNEL + 1
    await new.player.attach(new.output)
    await new.written()
    await asyncio.sleep(0.06)
    saved = await stored(new)
    assert (saved.channel_id, saved.saved_at) == (CHANNEL, before.saved_at)
    assert set(new.store.writes) == {"queue"}

    new.keeper.return_decided(GUILD)
    await new.written(len(new.store.writes) + 1)
    saved = await stored(new)
    assert (saved.active, saved.channel_id) == (True, CHANNEL + 1)


async def test_guild_that_was_not_active_is_not_held(new_bot):
    old = await new_bot()
    await old.play(song("A"))
    old.player.pause()
    await old.keeper.close()

    new = await new_bot()
    new.keeper.return_decided(GUILD)
    await asyncio.sleep(0.06)
    assert new.store.writes == []
    new.player.set_volume(20)
    await new.written()
    assert not (await stored(new)).active


async def test_leaving_is_not_active(new_bot):
    bot = await new_bot()
    await bot.play(song("A"), song("B"))
    bot.deck.play(150)
    await bot.leave()
    await bot.written()
    saved = await stored(bot)
    assert (saved.active, saved.channel_id, titles(saved)) == (False, None, ["A", "B"])
    assert saved.items[0].resume_at == 150


async def test_emptied_queue_stays_empty(new_bot):
    old = await new_bot()
    await old.play(song("A"), song("B"))
    await old.written()
    old.player.stop()
    await old.keeper.close()
    assert (await stored(old)).items == [] and not (await stored(old)).active
    assert (await new_bot()).player.queue.items == []


async def test_guilds_are_kept_apart(db):
    store = QueueStore(db)
    rigs = [Rig(), Rig()]
    rigs[0].player.restore([song("A"), song("B")])
    rigs[1].player.restore([song("A")])
    await store.save(1, rigs[0].player.snapshot(), 11)
    await store.save(2, rigs[1].player.snapshot(), None)
    rigs[0].player.clear()
    await store.save(1, rigs[0].player.snapshot(), 11)
    assert [(s.guild_id, titles(s), s.channel_id) for s in await store.load()] == [
        (1, [], 11),
        (2, ["A"], None),
    ]


async def test_no_address_is_stored(new_bot, tmp_path):
    bot = await new_bot()
    item = song("A")
    item.stream = stream_of(item.track)
    await bot.play(item, song("B", stream=item.stream))
    await bot.written()
    content = b"".join(file.read_bytes() for file in tmp_path.iterdir())
    assert item.id.encode() in content and item.stream.url.encode() not in content


async def test_names_that_are_no_valid_text_are_stored(new_bot):
    bot = await new_bot()
    await bot.play(song("A\ud800", requester=Requester(1, "Ali\ud800")))
    await bot.written()
    assert titles(await stored(bot)) == ["A?"]


# --- When it writes ---


async def test_position_is_saved_while_playing(new_bot, db, monkeypatch):
    bot = await new_bot()
    await bot.play(song("A"), song("B"))
    await bot.written()
    monkeypatch.setattr(keeper_module, "POSITION_INTERVAL", 0.02)
    bot.player.set_volume(20)  # so that the new interval counts
    await bot.written(2)
    before = await stored(bot)
    await db.run(
        lambda con: con.execute(
            "CREATE TRIGGER t BEFORE INSERT ON queue_items BEGIN SELECT raise(FAIL, 'no'); END"
        )
    )
    bot.deck.play(150)
    await bot.written(len(bot.store.writes) + 2)
    assert set(bot.store.writes[2:]) == {"position"}
    after = await stored(bot)
    assert after.items[0].resume_at == 150 and titles(after) == ["A", "B"]
    assert after.saved_at > before.saved_at and after.active
    await db.run(lambda con: con.execute("DROP TRIGGER t"))


async def test_many_changes_are_one_write(new_bot):
    bot = await new_bot()
    await bot.play(*(song(str(number)) for number in range(500)))
    for volume in range(10):
        bot.player.set_volume(volume)
    await bot.written()
    await asyncio.sleep(0.06)
    assert bot.store.writes == ["queue"]
    assert len((await stored(bot)).items) == 500


async def test_changes_without_end_are_written_all_the_same(new_bot):
    bot = await new_bot()
    await bot.play(song("A"))
    async with asyncio.timeout(3):
        while len(bot.store.writes) < 2:
            bot.player.shuffle()
            await asyncio.sleep(0.002)


@pytest.mark.parametrize("state", ["idle", "paused"])
async def test_keeper_sleeps_while_nothing_plays(new_bot, monkeypatch, state):
    monkeypatch.setattr(keeper_module, "POSITION_INTERVAL", 0.01)
    bot = await new_bot()
    looks = []
    if state == "paused":
        await bot.play(song("A"))
        bot.player.pause()
        await bot.written()
    await settle()
    bot.commands._players = _Counted(bot.commands._players, looks)
    await asyncio.sleep(0.05)
    assert looks == [] and "position" not in bot.store.writes


class _Counted(dict):
    """A dict that tells `looks` when somebody goes through it."""

    def __init__(self, content, looks):
        super().__init__(content)
        self._looks = looks

    def values(self):
        self._looks.append(1)
        return super().values()


async def test_shutdown_saves_before_players_let_go(new_bot):
    bot = await new_bot()
    await bot.play(song("A"), song("B"))
    await bot.written()
    bot.deck.play(150)
    bot.channel = CHANNEL + 1  # somebody moved the bot, the player does not notice that
    await bot.keeper.close()
    writes = len(bot.store.writes)
    await bot.leave()
    await asyncio.sleep(0.05)
    saved = await stored(bot)
    assert (saved.active, saved.channel_id) == (True, CHANNEL + 1)
    assert saved.items[0].resume_at == 150 and len(bot.store.writes) == writes


async def test_closing_during_a_write_saves_the_last_state(new_bot, db):
    bot = await new_bot()
    held, run = asyncio.get_running_loop().create_future(), db.run
    started = asyncio.Event()

    async def slow(fn):
        started.set()
        await asyncio.shield(held)
        return await run(fn)

    db.run = slow
    await bot.play(song("A"))
    await asyncio.wait_for(started.wait(), 3)
    bot.player.add([song("B")])
    db.run = run
    await bot.keeper.close()
    assert titles(await stored(bot)) == ["A", "B"]


# --- Failures ---


async def test_unreadable_queue_is_kept_until_songs_are_queued(new_bot, db, caplog):
    old = await new_bot()
    await old.play(song("A"))
    await old.keeper.close()

    new = Bot(db)
    load, new.store.load = new.store.load, _failing_load
    assert await new.keeper.restore() == []
    new.store.load = load
    new.keeper.start()
    (event,) = new.of_kind("queues_unreadable")
    assert event.level == "error" and "disk I/O error" in caplog.text

    new.commands.player(GUILD)
    await new.player.attach(new.output)  # /join, which finds nothing to play
    new.player.set_volume(20)
    await asyncio.sleep(0.06)
    assert titles(await stored(new)) == ["A"]

    await new.play(song("B"))
    await new.written()
    assert titles(await stored(new)) == ["B"]
    await new.keeper.close()
    await new.player.detach()


async def _failing_load():
    raise OSError("disk I/O error")


async def test_failed_write_is_logged_once_and_tried_again(new_bot, caplog):
    def errors():
        return [r.message for r in caplog.records if r.levelno == logging.ERROR]

    bot = await new_bot()
    bot.store.error = OSError("disk full")
    await bot.play(song("A"))
    await bot.written()
    bot.player.set_volume(20)
    await bot.written(2)
    assert len(errors()) == 1 and bot.player.state is State.PLAYING

    bot.store.error = None
    bot.player.set_volume(30)
    await bot.written(3)
    assert titles(await stored(bot)) == ["A"]

    bot.store.error = OSError("disk full")
    bot.player.set_volume(20)
    await bot.written(4)
    assert len(errors()) == 2


async def test_failed_write_is_tried_again_while_playing(new_bot, monkeypatch):
    monkeypatch.setattr(keeper_module, "POSITION_INTERVAL", 0.02)
    bot = await new_bot()
    bot.store.error = OSError("disk full")
    await bot.play(song("A"))
    await bot.written(2)
    assert set(bot.store.writes) == {"queue"}
    bot.store.error = None
    await bot.written(len(bot.store.writes) + 1)
    assert titles(await stored(bot)) == ["A"]


async def test_failed_write_is_tried_again_while_nothing_plays(new_bot, monkeypatch):
    """Else the database would go on saying that the bot plays, long after a /leave."""
    monkeypatch.setattr(keeper_module, "POSITION_INTERVAL", 0.02)
    bot = await new_bot()
    await bot.play(song("A"))
    await bot.written()
    bot.store.error = OSError("disk full")
    await bot.leave()
    await bot.written(len(bot.store.writes) + 2)
    bot.store.error = None
    await bot.written(len(bot.store.writes) + 1)
    assert not (await stored(bot)).active

    looks = []
    bot.commands._players = _Counted(bot.commands._players, looks)
    await asyncio.sleep(0.06)
    assert looks == []  # nothing is left to write, so there is no timer


async def test_error_in_one_guild_does_not_end_saving(new_bot, monkeypatch, caplog):
    monkeypatch.setattr(keeper_module, "POSITION_INTERVAL", 0.02)
    bot = await new_bot()
    broken = Rig().player
    broken.guild_id = 6

    def fail():
        raise RuntimeError("boom")

    broken.snapshot = fail
    bot.commands._players = {6: broken, **bot.commands._players}
    broken.set_volume(20)
    bot.bus.emit("player_changed", "x", guild_id=6)
    await bot.play(song("A"))
    await bot.written(3)
    assert set(bot.store.writes) == {"queue", "position"}
    assert caplog.text.count("RuntimeError: boom") == 1  # and not with every try

    bot.deck.play(150)
    await bot.keeper.close()
    assert (await stored(bot)).items[0].resume_at == 150


async def test_channel_is_stored_when_the_bot_is_moved(new_bot, monkeypatch):
    """The player does not notice it, so there is no event."""
    monkeypatch.setattr(keeper_module, "POSITION_INTERVAL", 0.02)
    bot = await new_bot()
    await bot.play(song("A"))
    await bot.written()
    bot.channel = None  # for a moment nobody can tell
    await bot.written(len(bot.store.writes) + 2)
    assert (await stored(bot)).channel_id == CHANNEL
    bot.channel = CHANNEL + 1
    await bot.written(len(bot.store.writes) + 2)
    assert (await stored(bot)).channel_id == CHANNEL + 1
    assert bot.store.writes.count("queue") == 2


async def test_nothing_is_written_if_it_never_started(db):
    bot = Bot(db)
    bot.output = FakeOutput()
    await bot.play(song("A"))
    await bot.keeper.close()
    assert bot.store.writes == []
    await bot.player.detach()
