"""Going back to the voice channel after a restart, or after a new session of Discord."""

import asyncio
import logging
import time

import disnake
import pytest
from discord_fakes import ALL, FakeGuild, FakeMember, FakeTextChannel, FakeVoiceChannel
from discord_rig import GUILD, DiscordRig, until
from fakes import settle, song

from eca_bot.discord_ui import card_manager, returning
from eca_bot.discord_ui.returning import Returner
from eca_bot.player.interfaces import State
from eca_bot.storage.queues import Saved

MINUTE = 60
VOICE = 70


class ReturnRig(DiscordRig):
    """`decided` has the guilds whose return is over, in order."""

    def __init__(self):
        super().__init__()
        self.decided = []
        self.returner = None

    def restart(self, *items, minutes=2, active=True, channel_id=VOICE):
        """The bot starts, and its last run ended so many minutes ago."""
        self.player.restore(list(items))
        saved = Saved(GUILD, list(items), channel_id, active, time.time() - minutes * MINUTE)
        self.make_returner([saved])

    def make_returner(self, saved=()):
        self.returner = Returner(
            self.bot, self.commands, self.cog.notices, list(saved), self.decided.append
        )

    async def play_in_voice(self, *items, at=60):
        """The bot was called by Ali and plays for a while."""
        self.make_returner()
        await self.run("join")
        self.player.add(list(items))
        await settle()
        self.deck.play(at)

    def new_session(self):
        """What disnake does with READY: it forgets its voice clients and makes new guilds. Then
        Discord sends the guild with all who are in its voice channels."""
        old = self.guild
        old.voice_client = None
        self.guild = FakeGuild()
        self.voice = FakeVoiceChannel(self.guild)
        self.other_voice = FakeVoiceChannel(self.guild, "Oyun", 71)
        self.text.guild, self.guild.channels[self.text.id] = self.guild, self.text
        for member in old.members.values():
            if member is not old.me:
                here = member.voice and self.guild.channels[member.voice.channel.id]
                new = FakeMember(self.guild, member.id, member.display_name, member.bot)
                new.enter(here)
        self.ali, self.veli = self.guild.members[1], self.guild.members[7]
        self.bot.get_guild = {GUILD: self.guild}.get

    async def outage(self, seconds=0.5):
        """The gateway is lost and comes back with a new session. The player notices it."""
        self.returner.on_disconnect()
        self.new_session()
        await self.tick(seconds)
        assert self.player.output is None

    async def close(self):
        await self.returner.close()
        await super().close()

    @property
    def connects(self):
        return self.voice.connects + self.other_voice.connects

    @property
    def said(self):
        """The messages in the text channel that are no cards."""
        return [text for m in self.text.messages if (text := m.shown.get("content"))]

    @property
    def reason(self):
        """Why the bot did not go back."""
        (event,) = self.of_kind("return_skipped")
        return event.message


@pytest.fixture
async def rig(monkeypatch):
    monkeypatch.setattr(returning, "RECHECK_SECONDS", 0.01)
    monkeypatch.setattr(card_manager, "MIN_INTERVAL", 0.01)
    rig = ReturnRig()
    await rig.cog.cog_load()
    yield rig
    await rig.close()


def resuming(name, at=150, **options):
    item = song(name, **options)
    item.resume_at = at
    return item


# --- After a restart ---


async def test_returns_after_a_restart(rig):
    a = resuming("A")
    rig.restart(a, song("B"))
    await rig.returner.on_ready()
    await settle()
    assert rig.connects == 1 and rig.guild.me.voice.channel is rig.voice
    assert rig.player.current is a and rig.deck.start == 150 and rig.queued == ["B"]
    assert rig.player.state is State.PLAYING and rig.decided == [GUILD]
    (event,) = rig.of_kind("playback_returned")
    assert event.guild_id == GUILD and event.message.startswith("▶️ Geri geldim")
    assert "A" in event.message and rig.of_kind("return_skipped") == []


async def test_does_not_return_to_an_empty_channel(rig):
    a = resuming("A")
    rig.restart(a)
    rig.ali.enter(None)
    FakeMember(rig.guild, 8, "Rhythm", bot=True).enter(rig.voice)
    await rig.returner.on_ready()
    assert rig.connects == 0 and "Genel" in rig.reason and rig.decided == [GUILD]

    rig.ali.enter(rig.voice)
    await rig.run("join")
    assert rig.player.current is a and rig.deck.start == 150


async def test_does_not_return_after_30_minutes(rig):
    rig.restart(resuming("A"), minutes=31)
    await rig.returner.on_ready()
    assert rig.connects == 0 and rig.queued == ["A"]
    assert "Yarım saat" in rig.reason and rig.decided == [GUILD]


async def test_returns_after_29_minutes(rig):
    rig.restart(resuming("A"), minutes=29)
    await rig.returner.on_ready()
    assert rig.connects == 1


async def test_paused_playback_does_not_return(rig):
    rig.restart(resuming("A"), active=False)
    await rig.returner.on_ready()
    assert rig.connects == 0 and rig.queued == ["A"]
    assert rig.of_kind("return_skipped") == []  # nobody expected it


@pytest.mark.parametrize("trouble", ["deleted", "never known", "other server"])
async def test_channel_that_is_gone(rig, trouble):
    rig.restart(resuming("A"), channel_id=None if trouble == "never known" else VOICE)
    if trouble == "deleted":
        del rig.guild.channels[VOICE]
    elif trouble == "other server":
        rig.bot.get_guild = {}.get
    await rig.returner.on_ready()
    assert rig.connects == 0 and rig.queued == ["A"] and rig.decided == [GUILD]
    assert "yok" in rig.reason


@pytest.mark.parametrize("empty", ["before", "while connecting"])
async def test_nothing_to_go_on_with(rig, empty):
    rig.restart(resuming("A"))
    rig.cog.notices.use(GUILD, rig.text)
    if empty == "before":
        rig.player.clear()
        await rig.returner.on_ready()
        assert rig.connects == 0 and "Kuyruk boş" in rig.reason
    else:
        rig.voice.outcome = asyncio.get_running_loop().create_future()
        ready = asyncio.create_task(rig.returner.on_ready())
        await settle()
        rig.player.clear()
        rig.voice.outcome.set_result(None)
        await ready
        assert rig.of_kind("playback_returned") == []
    await settle()
    assert rig.said == [] and rig.decided == [GUILD]


async def test_returns_to_autoplay_songs(rig):
    pick = resuming("P", autoplay=True)
    rig.restart(pick, song("Q", autoplay=True))
    await rig.returner.on_ready()
    await settle()
    assert rig.player.current is pick and rig.deck.start == 150 and rig.queued == ["Q"]


async def test_failed_connection_keeps_the_queue(rig, caplog):
    rig.restart(resuming("A"))
    rig.voice.outcome = disnake.ClientException("no")
    rig.cog.notices.use(GUILD, rig.text)
    await rig.returner.on_ready()
    await settle()
    assert rig.queued == ["A"] and rig.player.queue.items[0].resume_at == 150
    assert rig.guild.voice_client is None and rig.decided == [GUILD]
    (event,) = rig.of_kind("return_skipped")
    assert event.level == "warning" and "bağlanamadım" in event.message
    (text,) = rig.said
    assert event.message in text and "Kuyruk duruyor, `/join` yazınca devam ederim" in text


async def test_unexpected_error_is_only_logged(rig, monkeypatch, caplog):
    async def broken(*_):
        raise RuntimeError("boom")

    rig.restart(resuming("A"))
    monkeypatch.setattr(returning, "return_to", broken)
    await rig.returner.on_ready()
    assert "boom" in caplog.text and rig.decided == [GUILD] and rig.reason


async def test_missing_right_is_the_reason(rig):
    rig.restart(resuming("A"))
    rig.voice.permissions = disnake.Permissions(ALL.value, speak=False)
    await rig.returner.on_ready()
    assert rig.connects == 0 and "konuşma iznim yok" in rig.reason


async def test_leftover_of_the_bot_does_not_fill_the_channel(rig):
    """After a crash Discord shows the bot in its channel for a while."""
    rig.restart(resuming("A"))
    rig.voice.user_limit = 2
    rig.guild.me.enter(rig.voice)
    await rig.returner.on_ready()
    assert rig.connects == 1 and rig.guild.moves == [None]


async def test_waits_for_a_guild_that_is_not_there_yet(rig):
    rig.restart(resuming("A"))
    channels = dict(rig.guild.channels)
    rig.guild.unavailable = True
    rig.guild.channels.clear()
    ready = asyncio.create_task(rig.returner.on_ready())
    await asyncio.sleep(0.05)
    assert rig.connects == 0 and rig.decided == [] and rig.of_kind("return_skipped") == []

    rig.guild.unavailable = False
    rig.guild.channels.update(channels)
    await ready
    assert rig.voice.connects == 1


# --- What users see ---


async def test_card_and_message_after_a_restart(rig):
    chosen = FakeTextChannel(90, rig.guild)
    chosen.request = lambda name: asyncio.sleep(0)  # card and message at once are fine
    await rig.settings.set(GUILD, "card_channel", 90)
    rig.restart(resuming("A_1"))
    await rig.returner.on_ready()
    await until(lambda: len(chosen.messages) == 2)
    card = next(m for m in chosen.messages if m.shown["content"] is None)
    text = next(m for m in chosen.messages if m.shown["content"])
    assert card.shown["components"] and "A\\_1" in text.shown["content"]
    assert rig.text.messages == []


async def test_no_message_until_a_channel_is_known(rig, caplog):
    rig.restart(resuming("A"), song("B"))
    await rig.returner.on_ready()
    await asyncio.sleep(0.03)
    assert rig.text.requests == [] and rig.of_kind("notice_not_sent") == []
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []

    await rig.run("volume", vol=20)  # any command tells where people write
    await until(lambda: rig.text.messages)
    (card,) = rig.text.messages
    assert card.shown["components"]


async def test_card_channel_that_is_chosen_after_the_return(rig):
    chosen = FakeTextChannel(90, rig.guild)
    rig.restart(resuming("A"))
    await rig.returner.on_ready()
    await asyncio.sleep(0.03)
    await rig.settings.set(GUILD, "card_channel", 90)
    await until(lambda: chosen.messages)
    assert chosen.messages[0].shown["components"] and rig.text.requests == []


async def test_skipped_return_without_a_known_channel(rig):
    rig.restart(resuming("A"), minutes=31)
    await rig.returner.on_ready()
    await settle()
    assert rig.text.requests == [] and rig.of_kind("notice_not_sent") == []


# --- After a new session ---


async def test_returns_after_a_new_session(rig):
    a, b = song("A"), song("B")
    await rig.play_in_voice(a, b)
    await rig.outage()
    assert len(rig.of_kind("voice_lost")) == 1
    await rig.returner.on_ready()
    await settle()
    assert rig.voice.connects == 1 and rig.guild.voice_client is not None
    assert rig.player.current is a and rig.deck.start == 60 and rig.queued == ["B"]
    assert rig.said[-1].startswith("▶️ Geri geldim")


async def test_new_session_before_the_player_noticed(rig):
    await rig.play_in_voice(song("A"))
    rig.returner.on_disconnect()
    rig.new_session()
    await rig.returner.on_ready()
    await settle()
    assert rig.connects == 1 and rig.title == "A" and rig.deck.start == 60
    assert rig.player.output.alive


async def test_resumed_session_changes_nothing(rig):
    await rig.play_in_voice(song("A"))
    deck, output = rig.deck, rig.player.output
    rig.returner.on_disconnect()
    rig.returner.on_resumed()
    await rig.tick()
    assert rig.connects == 1 and rig.deck is deck and rig.player.output is output

    # Nor is anything left of it for later.
    await rig.run("leave")
    rig.new_session()
    await rig.returner.on_ready()
    assert rig.connects == 0


async def test_restart_is_not_forgotten_over_a_resumed_session(rig):
    """The connection can break for a moment before disnake calls the bot ready."""
    rig.restart(resuming("A"))
    rig.returner.on_disconnect()
    rig.returner.on_resumed()
    await rig.returner.on_ready()
    assert rig.connects == 1


async def test_first_disconnect_counts(rig, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(returning.time, "time", lambda: now[0])
    await rig.play_in_voice(song("A"))
    rig.returner.on_disconnect()
    now[0] += 20 * MINUTE
    rig.returner.on_disconnect()  # disnake tells about every failed attempt
    now[0] += 11 * MINUTE
    rig.new_session()
    await rig.tick()
    await rig.returner.on_ready()
    assert rig.connects == 0 and "Yarım saat" in rig.reason


async def test_paused_in_an_outage_does_not_return(rig):
    await rig.play_in_voice(song("A"))
    rig.player.pause()
    await rig.outage()
    await rig.returner.on_ready()
    assert rig.connects == 0 and rig.queued == ["A"]


async def test_lost_voice_is_not_told_after_the_return(rig, monkeypatch):
    monkeypatch.setattr("eca_bot.discord_ui.notices.RETRY_SECONDS", 0.05)
    await rig.play_in_voice(song("A"))
    other = FakeTextChannel(81)
    rig.text.errors["send"] = other.errors["send"] = OSError("no network")
    rig.cog.notices.use(6, other)
    rig.bus.emit("voice_lost", "başka sunucu", guild_id=6)
    await rig.outage()
    await rig.returner.on_ready()
    rig.text.errors.clear()
    other.errors.clear()
    await until(lambda: any("Geri geldim" in text for text in rig.said))
    await asyncio.sleep(0.15)
    assert [text for text in rig.said if "koptu" in text] == []
    assert [message.shown["content"] for message in other.messages] == ["başka sunucu"]
    assert rig.of_kind("notice_not_sent") == []

    # A later loss is told again.
    rig.text.request = lambda name: asyncio.sleep(0)  # card and notice at once are fine
    rig.guild.voice_client = None
    await rig.tick()
    await until(lambda: "koptu" in rig.said[-1])


# --- On purpose ---


async def test_leave_during_the_outage_wins(rig):
    await rig.play_in_voice(song("A"))
    await rig.outage()
    inter = await rig.run("leave")
    assert "Zaten" in inter.text
    await rig.returner.on_ready()
    assert rig.connects == 0 and rig.queued == ["A"] and rig.decided == [GUILD]


@pytest.mark.parametrize("name", ["leave", "stop"])
async def test_command_before_the_return(rig, name):
    rig.restart(resuming("A"))
    await rig.run(name)
    assert rig.decided == [GUILD]
    await rig.returner.on_ready()
    assert rig.connects == 0 and rig.of_kind("return_skipped") == []


@pytest.mark.parametrize(
    ("name", "moment"), [("leave", "waiting"), ("stop", "waiting"), ("stop", "connecting")]
)
async def test_command_ends_a_return_that_is_going_on(rig, name, moment):
    rig.restart(resuming("A"))
    if moment == "waiting":
        rig.guild.unavailable = True
    else:
        rig.voice.outcome = asyncio.get_running_loop().create_future()
    ready = asyncio.create_task(rig.returner.on_ready())
    await settle()
    await rig.run(name)
    await asyncio.wait_for(ready, 1)
    assert rig.guild.voice_client is None and rig.player.output is None
    assert rig.decided == [GUILD] and rig.of_kind("playback_returned") == []


async def test_leave_does_not_wait_for_the_connection(rig):
    rig.restart(resuming("A"))
    rig.cog.notices.use(GUILD, rig.text)
    rig.voice.outcome = asyncio.get_running_loop().create_future()  # it would take long
    ready = asyncio.create_task(rig.returner.on_ready())
    await settle()
    inter = await asyncio.wait_for(rig.run("leave"), 1)
    await asyncio.wait_for(ready, 1)
    assert "ayrıldım" in inter.text and rig.decided == [GUILD]
    assert rig.guild.voice_client is None and rig.guild.me.voice is None
    assert rig.queued == ["A"] and rig.player.queue.items[0].resume_at == 150
    assert rig.said == [] and rig.of_kind("playback_returned") == []


@pytest.mark.parametrize("veli_in", ["another channel", "no channel"])
@pytest.mark.parametrize("moment", ["connecting", "leftover"])
async def test_refused_leave_does_not_end_the_return(rig, moment, veli_in):
    rig.restart(resuming("A"))
    rig.veli.enter(rig.other_voice if veli_in == "another channel" else None)
    if moment == "connecting":
        rig.voice.outcome = asyncio.get_running_loop().create_future()
        ready = asyncio.create_task(rig.returner.on_ready())
        await settle()
    else:
        rig.guild.me.enter(rig.voice)  # from the last run, and on_ready is still to come
    assert "**Genel** kanalında olmalısın" in (await rig.run("leave", rig.veli)).text
    assert rig.decided == []
    if moment == "connecting":
        rig.voice.outcome.set_result(None)
        await ready
    else:
        await rig.returner.on_ready()
    assert rig.connects == 1 and rig.title == "A" and rig.decided == [GUILD]


async def test_leave_that_failed_ends_the_return_too(rig, monkeypatch):
    monkeypatch.setattr("eca_bot.discord_ui.channels.LEAVE_TIMEOUT", 0.02)
    rig.restart(resuming("A"))
    rig.guild.me.enter(rig.voice)
    rig.guild.offline = "silent"
    assert "ayrılamadım" in (await rig.run("leave")).text
    rig.guild.offline = None
    await rig.returner.on_ready()
    assert rig.connects == 0 and rig.decided == [GUILD]


async def test_leave_that_was_refused_changes_nothing(rig):
    await rig.play_in_voice(song("A"))
    rig.returner.on_disconnect()
    rig.veli.enter(rig.other_voice)
    assert "Genel" in (await rig.run("leave", rig.veli)).text
    assert "Genel" in (await rig.run("stop", rig.veli)).text
    rig.new_session()
    await rig.returner.on_ready()
    assert rig.connects == 1


@pytest.mark.parametrize("noticed", [True, False])
async def test_kick_is_not_undone(rig, monkeypatch, noticed):
    now = [1000.0]
    monkeypatch.setattr(returning.time, "time", lambda: now[0])
    await rig.play_in_voice(song("A"))
    rig.guild.me.enter(None)  # disnake keeps its client for some seconds
    if noticed:
        monkeypatch.setattr("eca_bot.discord_ui.voice.AWAY_SECONDS", 0)
        await rig.tick()
        await rig.tick()
        assert rig.player.output is None
        now[0] += 10 * MINUTE
    await rig.outage()
    await rig.returner.on_ready()
    assert rig.connects == 0 and rig.queued == ["A"]


@pytest.mark.parametrize("name", ["join", "play"])
async def test_user_was_faster(rig, name):
    """The command gives the queue its own way: autoplay songs give way to /play."""
    rig.restart(resuming("P", autoplay=True))
    rig.youtube.found = [song("Bir").track]
    rig.ali.enter(rig.other_voice)
    rig.voice.outcome = rig.other_voice.outcome = asyncio.get_running_loop().create_future()
    command = asyncio.create_task(rig.run(name, **({"query": "x"} if name == "play" else {})))
    await settle()
    ready = asyncio.create_task(rig.returner.on_ready())
    await settle()
    assert rig.decided == []  # the command may still fail
    rig.other_voice.outcome.set_result(None)
    await asyncio.gather(command, ready)
    assert rig.voice.connects == 0 and rig.guild.me.voice.channel is rig.other_voice
    assert rig.title == ("P" if name == "join" else "Bir") and rig.decided == [GUILD]
    assert rig.of_kind("playback_returned") == rig.of_kind("return_skipped") == []


async def test_command_during_the_return_waits_for_it(rig):
    rig.restart(resuming("A"))
    rig.voice.outcome = asyncio.get_running_loop().create_future()
    ready = asyncio.create_task(rig.returner.on_ready())
    await settle()
    command = asyncio.create_task(rig.run("join"))
    await settle()
    rig.voice.outcome.set_result(None)
    await asyncio.gather(command, ready)
    assert rig.connects == 1 and rig.title == "A" and rig.deck.start == 150


# --- Several at once ---


async def test_second_session_while_the_bot_is_returning(rig):
    await rig.play_in_voice(song("A"))
    await rig.outage()
    first_voice = rig.voice
    first_voice.outcome = asyncio.get_running_loop().create_future()
    first = asyncio.create_task(rig.returner.on_ready())
    await settle()
    assert first_voice.connects == 1

    rig.returner.on_disconnect()
    rig.new_session()
    await asyncio.wait_for(rig.returner.on_ready(), 1)
    await asyncio.wait_for(first, 1)
    await settle()
    assert rig.voice.connects == 1 and rig.title == "A" and rig.deck.start == 60
    assert rig.player.output.alive and rig.decided == [GUILD]
    assert len(rig.of_kind("playback_returned")) == 1


async def test_return_that_ends_during_the_next_outage(rig):
    """The voice connection got ready, but the session it belongs to is over."""
    await rig.play_in_voice(song("A"))
    await rig.outage()
    rig.voice.outcome = asyncio.get_running_loop().create_future()
    ready = asyncio.create_task(rig.returner.on_ready())
    await settle()
    rig.returner.on_disconnect()
    rig.voice.outcome.set_result(None)
    await ready
    assert rig.title == "A"
    rig.new_session()
    await rig.tick()
    await rig.returner.on_ready()
    assert rig.voice.connects == 1 and rig.title == "A"


@pytest.mark.parametrize("stub", [True, False])
async def test_return_that_ends_after_the_next_session_began(rig, stub):
    """disnake has new guilds then, and they do not show the bot where it just went."""
    await rig.play_in_voice(song("A"))
    await rig.outage()
    held = rig.voice.outcome = asyncio.get_running_loop().create_future()
    first = asyncio.create_task(rig.returner.on_ready())
    await settle()
    rig.returner.on_disconnect()
    rig.new_session()
    channels = dict(rig.guild.channels)
    if stub:
        rig.guild.unavailable = True
        rig.guild.channels.clear()
    held.set_result(None)
    await first
    rig.guild.unavailable = False
    rig.guild.channels.update(channels)
    await rig.tick()
    assert rig.player.output is None
    await rig.returner.on_ready()
    assert rig.voice.connects == 1 and rig.title == "A" and rig.player.output.alive


async def test_failure_during_the_next_outage_is_not_the_end(rig):
    rig.restart(resuming("A"))
    rig.voice.outcome = asyncio.get_running_loop().create_future()
    ready = asyncio.create_task(rig.returner.on_ready())
    await settle()
    rig.returner.on_disconnect()
    rig.voice.outcome.set_exception(OSError("no network"))
    await asyncio.sleep(0.03)
    assert rig.decided == [] and rig.of_kind("return_skipped") == []
    rig.voice.outcome = None
    rig.returner.on_resumed()
    await ready
    assert rig.voice.connects == 2 and rig.title == "A"


async def test_one_guild_does_not_wait_for_another(rig):
    rig.restart(resuming("A"))
    slow = FakeGuild()
    slow.id, slow.unavailable = 6, True
    rig.bot.get_guild = {GUILD: rig.guild, 6: slow}.get
    other = DiscordRig()
    other.player.guild_id = 6
    rig.commands._players[6] = other.player
    other.player.restore([song("B")])
    now = time.time()
    rig.returner = Returner(
        rig.bot,
        rig.commands,
        rig.cog.notices,
        [Saved(6, [song("B")], VOICE, True, now), Saved(GUILD, [song("A")], VOICE, True, now)],
        rig.decided.append,
    )
    ready = asyncio.create_task(rig.returner.on_ready())
    await until(lambda: rig.decided == [GUILD])
    assert rig.connects == 1 and not ready.done()
    await rig.returner.close()
    await ready
    del rig.commands._players[6]


@pytest.mark.parametrize("moment", ["connecting", "waiting"])
async def test_shutdown_ends_a_return(rig, moment):
    """Nothing is decided then: the next start tries again."""
    rig.restart(resuming("A"))
    if moment == "connecting":
        rig.voice.outcome = asyncio.get_running_loop().create_future()
    else:
        rig.guild.unavailable = True
    ready = asyncio.create_task(rig.returner.on_ready())
    await settle()
    rig.returner.stop()
    await asyncio.wait_for(rig.returner.close(), 1)
    await asyncio.wait_for(ready, 1)
    assert rig.guild.voice_client is None and rig.guild.me.voice is None
    assert rig.decided == [] and rig.player.output is None and rig.queued == ["A"]
    await rig.returner.on_ready()  # disnake can still call it
    assert rig.connects == (1 if moment == "connecting" else 0)
