"""Leaving a voice channel in which nobody listens."""

import asyncio
import logging
import time

import pytest
from discord_fakes import FakeMember, FakeTextChannel, forbidden
from discord_rig import GUILD, until
from fakes import settle, song
from test_returning import ReturnRig, resuming

from eca_bot.discord_ui import channels, idle, returning
from eca_bot.discord_ui.idle import IdleWatcher
from eca_bot.player.interfaces import State

MINUTE = 0.1  # how long a minute takes here
SOON = 1.5 * MINUTE  # one minute is over by then


class IdleRig(ReturnRig):
    """The watcher hears of everybody who enters or leaves a voice channel, as from Discord."""

    def __init__(self):
        super().__init__()
        self.watcher = IdleWatcher(
            self.bot, self.commands, self.settings, self.cog.notices, minute=MINUTE
        )
        self.make_returner()
        self.bot.guilds = [self.guild]
        self.guild.on_voice = self.watcher.update

    async def start(self, minutes=1, **options):
        """Ali has called the bot, and it plays A; B waits."""
        for key, value in {"leave_after": minutes, **options}.items():
            await self.settings.set(GUILD, key, value)
        await self.play_in_voice(song("A"), song("B"))
        self.player.crossfade = 0

    def new_session(self, *, stub=False):
        """`stub`: Discord has not sent the guild yet, see arrive()."""
        super().new_session()
        self.bot.guilds = [self.guild]
        self.guild.on_voice = self.watcher.update
        if stub:
            self.whole = dict(self.guild.members), dict(self.guild.channels)
            self.guild.members.clear()
            self.guild.channels.clear()
            self.guild.unavailable = True

    def arrive(self):
        """Discord still shows the bot where it was."""
        members, channels = self.whole
        self.guild.members.update(members)
        self.guild.channels.update(channels)
        self.guild.unavailable = False
        self.guild.me.enter(self.voice)

    async def close(self):
        self.watcher.stop()
        await super().close()

    @property
    def here(self):
        return self.guild.me.voice and self.guild.me.voice.channel

    @property
    def left(self):
        return self.of_kind("left_idle")


@pytest.fixture
async def rig(monkeypatch):
    monkeypatch.setattr(returning, "RECHECK_SECONDS", 0.01)
    monkeypatch.setattr(idle, "RECHECK_SECONDS", 0.01)
    rig = IdleRig()
    rig.cog.notices.start()
    yield rig
    await rig.close()


# --- Leaving ---


async def test_leaves_after_being_alone(rig):
    await rig.start()
    rig.ali.enter(None)
    await asyncio.sleep(MINUTE / 2)
    assert rig.here is rig.voice and rig.left == []

    await until(lambda: rig.left)
    assert rig.here is None and rig.guild.voice_client is None and rig.player.output is None
    assert rig.queued == ["A", "B"] and rig.player.queue.items[0].resume_at == 60
    (event,) = rig.left
    assert (event.guild_id, event.level) == (GUILD, "info")
    assert event.message.startswith("👋") and "Genel" in event.message
    assert event.data == {"channel": "Genel", "minutes": 1}
    assert rig.said == []  # nobody chose a channel for the message
    assert not rig.player.snapshot().active  # what Keeper stores


async def test_somebody_coming_back_stops_the_timer(rig):
    await rig.start()
    rig.ali.enter(None)
    await asyncio.sleep(MINUTE / 2)
    rig.ali.enter(rig.voice)
    await asyncio.sleep(SOON)
    assert rig.here is rig.voice and rig.title == "A"

    rig.ali.enter(None)  # the time starts from zero
    began = time.monotonic()
    await until(lambda: rig.left)
    assert time.monotonic() - began > 0.9 * MINUTE


async def test_visit_that_the_watcher_had_no_time_for_counts(rig):
    await rig.start()
    rig.ali.enter(None)
    await asyncio.sleep(MINUTE / 2)
    rig.ali.enter(rig.voice)
    rig.ali.enter(None)
    await asyncio.sleep(0.7 * MINUTE)
    assert rig.left == []
    await until(lambda: rig.left)


async def test_only_other_bots_count_as_alone(rig):
    await rig.start()
    FakeMember(rig.guild, 8, "Rhythm", bot=True).enter(rig.voice)
    rig.ali.enter(rig.other_voice)
    await until(lambda: rig.left)
    assert rig.here is None and rig.guild.lookups == []


async def test_muted_people_count_as_there(rig):
    await rig.start()
    rig.ali.voice.self_deaf = rig.ali.voice.self_mute = True
    rig.watcher.update(rig.guild)
    await asyncio.sleep(SOON)
    assert rig.left == []


async def test_zero_never_leaves(rig):
    await rig.start(minutes=0)
    rig.ali.enter(None)
    await asyncio.sleep(SOON)
    assert rig.here is rig.voice and rig.left == []

    await rig.settings.set(GUILD, "leave_after", 1)  # it was alone long enough already
    await settle()
    assert len(rig.left) == 1


async def test_changed_time_applies_at_once(rig):
    await rig.start(minutes=100)
    rig.ali.enter(None)
    await asyncio.sleep(MINUTE)
    await rig.settings.set(GUILD, "leave_after", 2)
    await settle()
    assert rig.left == []
    began = time.monotonic()
    await until(lambda: rig.left)
    assert time.monotonic() - began < 1.6 * MINUTE  # the first minute counted
    assert "2 dakika" in rig.left[0].message


async def test_message_names_the_time_that_was_in_force(rig):
    """It is changed while a command holds the lock at the moment when the time is over."""
    chosen = FakeTextChannel(90, rig.guild)
    await rig.start(leave_channel=90, leave_message="{minutes} dk")
    async with channels._lock_of(rig.player):
        rig.ali.enter(None)
        await asyncio.sleep(2 * SOON)
        await rig.settings.set(GUILD, "leave_after", 2)
    await until(lambda: chosen.messages)
    assert rig.left[0].data["minutes"] == 2 and "2 dakika" in rig.left[0].message
    assert chosen.messages[0].shown["content"] == "2 dk"


async def test_longer_time_applies_too(rig):
    await rig.start()
    rig.ali.enter(None)
    await settle()
    await rig.settings.set(GUILD, "leave_after", 100)
    await asyncio.sleep(SOON)
    assert rig.left == []


async def test_bot_that_waits_in_silence_leaves_too(rig):
    await rig.settings.set(GUILD, "leave_after", 1)
    await rig.run("join")
    assert rig.player.state is State.IDLE
    rig.ali.enter(None)
    await until(lambda: rig.left)
    assert rig.here is None


# --- How the bot got there, and where it went ---


async def test_channel_that_got_empty_while_the_bot_was_connecting(rig):
    await rig.settings.set(GUILD, "leave_after", 1)
    rig.voice.outcome = asyncio.get_running_loop().create_future()
    command = asyncio.create_task(rig.run("join"))
    await settle()
    rig.ali.enter(None)
    rig.voice.outcome.set_result(None)
    await command
    assert rig.here is rig.voice
    await until(lambda: rig.left)
    assert rig.here is None


async def test_return_into_a_channel_that_got_empty(rig):
    await rig.settings.set(GUILD, "leave_after", 1)
    rig.restart(resuming("A"))
    rig.voice.outcome = asyncio.get_running_loop().create_future()
    ready = asyncio.create_task(rig.returner.on_ready())
    await settle()
    rig.ali.enter(None)
    rig.voice.outcome.set_result(None)
    await ready
    assert rig.title == "A"
    await until(lambda: rig.left)
    assert rig.queued == ["A"] and rig.here is None


async def test_dragged_to_another_empty_channel(rig):
    await rig.start()
    rig.ali.enter(None)
    await asyncio.sleep(MINUTE / 2)
    rig.guild.me.enter(rig.other_voice)
    await asyncio.sleep(0.7 * MINUTE)
    assert rig.left == []
    await until(lambda: rig.left)
    assert "Oyun" in rig.left[0].message


async def test_dragged_to_people(rig):
    await rig.start()
    rig.veli.enter(rig.other_voice)
    rig.ali.enter(None)
    await settle()
    rig.guild.me.enter(rig.other_voice)
    await asyncio.sleep(SOON)
    assert rig.here is rig.other_voice and rig.left == []


@pytest.mark.parametrize("how", ["leave", "kick"])
async def test_bot_that_left_in_another_way(rig, how):
    await rig.start()
    rig.ali.enter(None)
    await settle()
    if how == "leave":
        await rig.run("leave", rig.ali.enter(rig.voice))
        rig.ali.enter(None)
    else:
        rig.guild.me.enter(None)
        await asyncio.sleep(MINUTE / 2)
        rig.guild.voice_client.cleanup()  # disnake lets go of it later, and tells nobody
    await asyncio.sleep(SOON)
    assert rig.left == [] and rig.watcher._watches == {}

    # Nothing of that time counts for the next visit.
    rig.ali.enter(rig.voice)
    await rig.run("join")
    rig.ali.enter(None)
    await asyncio.sleep(MINUTE / 2)
    assert rig.here is rig.voice


async def test_disnake_reconnecting_does_not_start_the_time_again(rig):
    await rig.start(minutes=2)
    rig.ali.enter(None)
    await asyncio.sleep(MINUTE)
    rig.guild.me.enter(None)
    await settle()
    rig.guild.me.enter(rig.voice)
    began = time.monotonic()
    await until(lambda: rig.left)
    assert time.monotonic() - began < 1.6 * MINUTE


async def test_time_that_is_over_while_disnake_reconnects(rig):
    await rig.start()
    rig.ali.enter(None)
    rig.guild.me.enter(None)
    looks, get_guild = [], rig.bot.get_guild

    def counted(id):
        looks.append(id)
        return get_guild(id)

    rig.bot.get_guild = counted
    await asyncio.sleep(2 * SOON)
    assert rig.left == [] and 0 < len(looks) < 100  # now and then, not all the time
    rig.guild.me.enter(rig.voice)
    await settle()
    assert len(rig.left) == 1 and rig.here is None


# --- At the last moment ---


@pytest.mark.parametrize(
    "what",
    ["somebody came", "stranger", "moved to people", "setting", "outage", "stub", "new session"],
)
async def test_looks_again_when_it_is_its_turn(rig, what):
    """A command holds the lock at the moment when the time is over."""
    await rig.start()
    async with channels._lock_of(rig.player):
        rig.ali.enter(None)
        await asyncio.sleep(SOON)
        assert rig.left == [] and rig.here is rig.voice
        if what == "somebody came":
            rig.ali.enter(rig.voice)
        elif what == "stranger":  # Discord has sent the guild again
            rig.guild.strangers = {7}
            rig.veli.enter(rig.voice)
        elif what == "moved to people":
            rig.ali.enter(rig.other_voice)
            await rig.guild.voice_client.move_to(rig.other_voice)
        elif what == "setting":
            await rig.settings.set(GUILD, "leave_after", 0)
        elif what == "outage":
            rig.watcher.on_disconnect()
        elif what == "stub":
            rig.guild.unavailable = True
        else:
            voice_client = rig.guild.voice_client
            rig.new_session()
            rig.guild.voice_client = voice_client
            rig.ali.enter(rig.voice)
            rig.guild.me.enter(rig.voice)
    await asyncio.sleep(SOON)
    assert rig.left == [] and rig.here is not None and rig.title == "A"
    assert rig.of_kind("leave_wanted") == []


@pytest.mark.parametrize("stranger", [False, True])
async def test_new_session_while_waiting_for_its_turn(rig, stranger):
    """Discord still shows the bot in the channel, perhaps with somebody nobody knows yet."""
    await rig.start()
    async with channels._lock_of(rig.player):
        rig.ali.enter(None)
        await asyncio.sleep(SOON)
        rig.new_session()
        rig.guild.strangers = {7}
        rig.guild.me.enter(rig.voice)
        if stranger:
            rig.veli.enter(rig.voice)
    await asyncio.sleep(SOON)
    if stranger:
        assert rig.left == [] and rig.here is rig.voice and rig.guild.lookups == [7]
    else:
        assert len(rig.left) == 1 and rig.guild.moves == [None]  # the guild of the new session


async def test_leave_that_failed_is_tried_again(rig, monkeypatch, caplog):
    monkeypatch.setattr(channels, "LEAVE_TIMEOUT", 0.01)
    await rig.start()
    rig.guild.offline = "silent"
    rig.ali.enter(None)
    await until(lambda: "could not leave" in caplog.text)
    assert rig.left == [] and rig.here is rig.voice
    rig.guild.offline = None
    await until(lambda: rig.left)
    assert rig.here is None


async def test_unexpected_error_does_not_end_the_watch(rig, monkeypatch, caplog):
    real = idle.leave_if

    async def broken(*_):
        monkeypatch.setattr(idle, "leave_if", real)
        raise RuntimeError("boom")

    monkeypatch.setattr(idle, "leave_if", broken)
    await rig.start()
    rig.ali.enter(None)
    await until(lambda: rig.left)
    assert caplog.text.count("Traceback") == 1 and "boom" in caplog.text


# --- Restarts, outages and new sessions ---


async def test_returner_does_not_bring_it_back(rig):
    await rig.start()
    rig.ali.enter(None)
    await until(lambda: rig.left)
    rig.returner.on_disconnect()
    rig.new_session()
    rig.ali.enter(rig.voice)
    await rig.returner.on_ready()
    assert rig.connects == 0 and rig.queued == ["A", "B"]


async def test_note_of_the_returner_is_dropped(rig):
    rig.restart(resuming("A"))
    rig.ali.enter(None)
    await rig.settings.set(GUILD, "leave_after", 1)
    rig.guild.me.enter(rig.voice)  # as Discord shows it from the last run
    await until(lambda: rig.left)
    assert rig.here is None and rig.decided == [GUILD]


async def test_does_not_leave_during_an_outage(rig):
    """disnake may not know yet who came."""
    await rig.start()
    rig.ali.enter(None)
    await settle()
    rig.watcher.on_disconnect()
    await asyncio.sleep(SOON)
    assert rig.left == [] and rig.title == "A"
    rig.ali.enter(rig.voice)  # told again before the connection counts as resumed
    rig.watcher.on_connected()
    await asyncio.sleep(SOON)
    assert rig.left == [] and rig.here is rig.voice


async def test_leaves_after_an_outage(rig):
    await rig.start()
    rig.ali.enter(None)
    await settle()
    rig.watcher.on_disconnect()
    await asyncio.sleep(SOON)
    rig.watcher.on_connected()
    await settle()
    assert len(rig.left) == 1


@pytest.mark.parametrize("ready", ["before", "after"])
async def test_new_session_keeps_the_time(rig, ready):
    """`ready`: disnake says so before or after the guild was sent."""
    await rig.start(minutes=2)
    rig.ali.enter(None)
    await asyncio.sleep(MINUTE)
    rig.watcher.on_disconnect()
    rig.new_session(stub=True)
    if ready == "before":
        rig.watcher.on_connected()
    rig.watcher.update(rig.guild)
    await asyncio.sleep(SOON)
    assert rig.left == [] and rig.guild.moves == []
    rig.arrive()
    if ready == "after":
        rig.watcher.on_connected()
    await settle()
    assert len(rig.left) == 1 and rig.here is None


async def test_new_session_without_the_bot_in_voice(rig):
    await rig.start()
    rig.ali.enter(None)
    await settle()
    rig.watcher.on_disconnect()
    rig.new_session()
    rig.watcher.on_connected()
    await asyncio.sleep(SOON)
    assert rig.left == [] and rig.watcher._watches == {}


# --- People whom disnake does not know ---


@pytest.fixture
async def strange(rig):
    """After a restart: Ali is gone, and another bot is in the channel that nobody knows."""
    rig.rhythm = FakeMember(rig.guild, 8, "Rhythm", bot=True).enter(rig.voice)
    rig.guild.strangers = {8}
    return rig


async def test_nobody_is_asked_for_during_an_outage(strange):
    rig = strange
    rig.guild.me.enter(rig.voice)
    rig.ali.enter(None)
    rig.watcher.on_disconnect()
    await settle()
    assert rig.guild.lookups == []
    rig.watcher.on_connected()
    await settle()
    assert rig.guild.lookups == [8]


async def test_nobody_is_asked_for_if_the_bot_never_leaves(strange):
    rig = strange
    await rig.settings.set(GUILD, "leave_after", 0)
    rig.guild.me.enter(rig.voice)
    rig.ali.enter(None)
    await settle()
    assert rig.guild.lookups == []
    await rig.settings.set(GUILD, "leave_after", 100)  # now the answer counts
    await settle()
    assert rig.guild.lookups == [8]


async def test_does_not_return_to_an_unknown_bot(strange):
    rig = strange
    rig.ali.enter(None)
    rig.restart(resuming("A"))
    await rig.returner.on_ready()
    assert rig.connects == 0 and "kimse yok" in rig.reason and rig.guild.lookups == [8]


@pytest.mark.parametrize("failing", [False, True])
async def test_returns_to_an_unknown_person(strange, failing, caplog):
    rig = strange
    rig.ali.enter(None)
    rig.rhythm.bot = failing  # what cannot be found out does not keep the bot away
    rig.guild.lookup = forbidden() if failing else None
    rig.restart(resuming("A"))
    await rig.returner.on_ready()
    assert rig.connects == 1 and rig.guild.lookups == [8]
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == failing

    # Nobody is asked for twice, also not after a failure or by the watcher.
    await rig.settings.set(GUILD, "leave_after", 1)
    rig.watcher.update(rig.guild)
    await asyncio.sleep(SOON)
    assert rig.left == [] and rig.guild.lookups == [8]


async def test_nobody_is_asked_for_beside_a_known_person(strange):
    rig = strange
    rig.restart(resuming("A"))
    await rig.returner.on_ready()
    assert rig.connects == 1 and rig.guild.lookups == []


@pytest.mark.parametrize("change", ["old", "empty queue"])
async def test_nobody_is_asked_for_without_need(strange, change):
    rig = strange
    rig.ali.enter(None)
    rig.restart(resuming("A"), minutes=31 if change == "old" else 1)
    if change == "empty queue":
        rig.player.clear()
    await rig.returner.on_ready()
    assert rig.guild.lookups == []


async def test_leaves_an_unknown_bot(strange):
    rig = strange
    await rig.start()
    rig.ali.enter(None)
    await until(lambda: rig.left)
    assert rig.here is None and rig.guild.lookups == [8]


async def test_strangers_are_asked_for_one_after_another(strange):
    rig = strange
    for id in range(20, 25):
        FakeMember(rig.guild, id, f"bot {id}", bot=id != 22).enter(rig.voice)
        rig.guild.strangers.add(id)
    rig.ali.enter(None)
    held = rig.guild.lookup = asyncio.get_running_loop().create_future()
    looks = [asyncio.create_task(channels.look_up_strangers(rig.voice)) for _ in range(2)]
    await settle()
    assert rig.guild.lookups == [8]  # both wait for the same answer
    looks[0].cancel()  # that is no answer, and none of the other's business
    held.set_result(None)
    assert await looks[1] is True
    assert rig.guild.lookups == [8, 20, 21, 22]  # a person is enough
    assert channels.has_listeners(rig.voice)
    assert await channels.look_up_strangers(rig.voice) is False


async def test_lookup_that_takes_too_long(strange, monkeypatch):
    rig = strange
    monkeypatch.setattr(channels, "LOOKUP_TIMEOUT", 0.01)
    rig.ali.enter(None)
    rig.guild.lookup = asyncio.get_running_loop().create_future()
    await channels.look_up_strangers(rig.voice)
    assert channels.has_listeners(rig.voice) and channels._asking == {}


@pytest.mark.parametrize("moment", ["asked", "not yet asked"])
async def test_lookup_ends_silently_at_the_shutdown(strange, moment, caplog):
    rig = strange
    rig.ali.enter(None)
    answer = rig.guild.lookup = asyncio.get_running_loop().create_future()
    look = asyncio.create_task(channels.look_up_strangers(rig.voice))
    while not channels._asking:
        await asyncio.sleep(0)
    if moment == "asked":
        await settle()
    look.cancel()
    channels.stop_look_ups()
    await settle()
    assert answer.cancelled() == (moment == "asked")
    assert channels._asking == {} and channels._are_bots == {} and caplog.records == []


async def test_unknown_bots_do_not_start_the_time_again(rig):
    """A new session: disnake has forgotten a bot that it had known."""
    await rig.start(minutes=2)
    FakeMember(rig.guild, 8, "Rhythm", bot=True).enter(rig.voice)
    rig.ali.enter(None)
    await asyncio.sleep(MINUTE)
    rig.guild.strangers = {8}
    rig.watcher.update(rig.guild)
    began = time.monotonic()
    await until(lambda: rig.left)
    assert time.monotonic() - began < 1.6 * MINUTE


# --- The message ---


async def alone_message(rig, text, minutes=1):
    """What is in the chosen channel after the bot has left."""
    chosen = FakeTextChannel(90, rig.guild)
    await rig.start(minutes=minutes, leave_channel=90, leave_message=text)
    rig.ali.enter(None)
    await until(lambda: chosen.messages)
    (message,) = chosen.messages
    assert message.shown["allowed_mentions"].to_dict() == {"parse": []}
    assert rig.said == []
    return message.shown["content"]


async def test_leave_message_names_channel_and_minutes(rig):
    text = "{channel}: {minutes} dk, {channel.guild} {0} {} {x} {channel}"
    rig.voice.name = "Gen_el @everyone {minutes}"
    name = r"Gen\_el @everyone {minutes}"
    assert await alone_message(rig, text, minutes=2) == (
        f"{name}: 2 dk, {{channel.guild}} {{0}} {{}} {{x}} {name}"
    )


async def test_long_leave_message_is_cut(rig):
    rig.voice.name = "*" * 100
    text = await alone_message(rig, "{channel}" * 55)
    assert 1900 < len(text) <= 2000


async def test_message_only_goes_to_the_chosen_channel(rig, caplog):
    """That channel was deleted. The last command's channel is not a place for this."""
    await rig.start(leave_channel=90)
    rig.ali.enter(None)
    await until(lambda: rig.of_kind("notice_not_sent"))
    await settle()
    assert len(rig.left) == 1 and rig.said == []
    assert "it is gone" in caplog.text


# --- Shutdown ---


@pytest.mark.parametrize("moment", ["waiting", "leaving"])
async def test_stop_ends_the_watch(rig, moment):
    await rig.start()
    rig.ali.enter(None)
    await settle()
    (watch,) = [task for task, _ in rig.watcher._watches.values()]
    if moment == "leaving":
        async with channels._lock_of(rig.player):
            await asyncio.sleep(SOON)
            rig.watcher.stop()
    rig.watcher.stop()
    await settle()
    assert watch.cancelled() and rig.watcher._watches == {}
    rig.watcher.update(rig.guild)  # disnake can still tell
    await rig.settings.set(GUILD, "leave_after", 2)
    await asyncio.sleep(SOON)
    assert rig.left == [] and rig.watcher._watches == {}
