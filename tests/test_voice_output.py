import asyncio
import gc
import logging
import threading
from types import SimpleNamespace

import disnake
import pytest
from discord_fakes import FakeGuild, FakeVoiceChannel

from eca_bot.discord_ui import voice
from eca_bot.discord_ui.voice import GuildVoiceClient, VoiceOutput, release
from eca_bot.player.audio import FRAME


class CountingMixer:
    def __init__(self):
        self.reads = 0
        self.threads = set()

    def read(self):
        self.reads += 1
        self.threads.add(threading.get_ident())
        return bytes(FRAME)


class FakeSocket:
    """The websocket and the UDP socket of a voice connection."""

    def __init__(self):
        self.closed = False
        self.spoken = []
        self.hold = None

    async def speak(self, state):
        self.spoken.append(state)

    async def close(self, code=1000):
        if self.hold is not None:
            await self.hold
        self.closed = True


class Setup:
    """A real voice client of disnake, only without a network."""

    def __init__(self):
        self.guild = FakeGuild()
        self.channel = FakeVoiceChannel(self.guild)
        self.channel._get_voice_client_key = lambda: (self.guild.id, "guild_id")
        self.guild.me.enter(self.channel)
        self.clock = 0.0
        self.present = True
        self.send_error = None
        self.vc = self.make_client()
        self.output = VoiceOutput(self.vc, lambda: self.present, lambda: self.clock)

    def make_client(self):
        state = SimpleNamespace(
            loop=asyncio.get_running_loop(),
            user=SimpleNamespace(id=99),
            _remove_voice_client=self.unregister,
        )
        vc = GuildVoiceClient(SimpleNamespace(_connection=state), self.channel)
        vc.ws, vc.encoder = FakeSocket(), object()
        vc.send_audio_packet = self.send
        vc._connected.set()
        self.guild.voice_client = vc
        return vc

    def unregister(self, guild_id):
        self.guild.voice_client = None

    def send(self, data, *, encode):
        if self.send_error is not None:
            raise self.send_error


async def until(condition, timeout=3.0):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.005)


async def moves_on(mixer):
    before = mixer.reads
    await until(lambda: mixer.reads > before + 2)


@pytest.fixture
async def setup():
    setup = Setup()
    yield setup
    await setup.output.close()


# --- alive ---


async def test_kick_detected_after_5s(setup):
    output = setup.output
    assert output.alive
    setup.present = False
    assert output.alive
    setup.clock = 2.0
    setup.present = True
    assert output.alive  # only a reconnect
    setup.clock = 10.0
    setup.present = False
    assert output.alive
    setup.clock = 14.9
    assert output.alive
    setup.clock = 15.0
    assert output.alive is False


async def test_unregistered_client_is_dead(setup):
    setup.guild.voice_client = object()
    assert setup.output.alive is False
    setup.guild.voice_client = None
    assert setup.output.alive is False


async def test_client_that_disnake_gave_up_is_dead(setup):
    setup.vc._runner = asyncio.create_task(asyncio.sleep(0))
    assert setup.output.alive
    await setup.vc._runner
    assert setup.vc.is_connected()  # as after the close codes 4017 and 4021
    assert setup.output.alive is False


# --- Reading the mixer ---


async def test_reads_the_mixer_on_another_thread(setup):
    mixer = CountingMixer()
    setup.output.start(mixer)
    await moves_on(mixer)
    assert threading.get_ident() not in mixer.threads
    assert setup.output.connected


async def test_reconnect_shows_as_not_connected(setup):
    mixer = CountingMixer()
    setup.output.start(mixer)
    await moves_on(mixer)
    setup.vc._connected.clear()  # what disnake does while it reconnects
    assert setup.output.connected is False and setup.output.alive
    await asyncio.sleep(0.05)
    reads = mixer.reads
    await asyncio.sleep(0.05)
    assert mixer.reads == reads
    setup.vc._connected.set()
    assert setup.output.connected
    await moves_on(mixer)


async def test_start_twice_leaves_one_reader(setup):
    first, second = CountingMixer(), CountingMixer()
    setup.output.start(first)
    await moves_on(first)
    old = setup.vc._player
    setup.output.pause()  # a paused thread does not count as playing for disnake
    setup.output.start(second)
    await moves_on(second)
    await until(lambda: not old.is_alive())
    reads = first.reads
    await moves_on(second)
    assert first.reads == reads

    setup.output.start(second)
    await moves_on(second)


async def test_pause_resume_stop(setup):
    mixer = CountingMixer()
    setup.output.start(mixer)
    await moves_on(mixer)
    setup.output.pause()
    assert setup.vc.is_paused() and setup.output.connected
    setup.output.resume()
    await moves_on(mixer)
    thread = setup.vc._player
    setup.output.stop()
    await until(lambda: not thread.is_alive())
    assert setup.output.connected


async def test_start_raises_when_it_cannot_play(setup):
    setup.vc._connected.clear()
    with pytest.raises(disnake.ClientException):
        setup.output.start(CountingMixer())
    setup.vc._connected.set()
    await setup.output.close()
    with pytest.raises(RuntimeError):
        setup.output.start(CountingMixer())


@pytest.mark.parametrize("paused", [False, True])
async def test_broken_audio_thread_is_replaced(setup, caplog, paused):
    """disnake's thread dies when a packet cannot be sent, although the connection returns."""
    mixer = CountingMixer()
    setup.send_error = OSError("network is unreachable")
    setup.output.start(mixer)
    await until(lambda: not setup.vc.is_playing())
    if paused:
        setup.output.pause()
        setup.send_error = None  # the next thread can still send a packet before its pause
    assert setup.output.connected is False  # starts another one; if not paused it breaks as well
    await until(lambda: paused or not setup.vc.is_playing())
    assert setup.output.connected is False
    setup.send_error = None
    setup.clock = 1.0
    if not paused:
        assert setup.output.connected is False
        setup.clock = 2.0
    assert setup.output.connected
    assert setup.vc.is_paused() is paused
    setup.output.resume()
    await moves_on(mixer)
    assert "network is unreachable" in caplog.text


# --- close ---


async def test_close_twice(setup):
    mixer = CountingMixer()
    setup.output.start(mixer)
    thread = setup.vc._player
    await asyncio.gather(setup.output.close(), setup.output.close())
    await setup.output.close()
    assert setup.guild.voice_client is None and setup.guild.me.voice is None
    assert setup.vc.ws.closed
    assert (setup.output.alive, setup.output.connected) == (False, False)
    await until(lambda: not thread.is_alive())


async def test_close_ends_a_thread_that_waits_for_the_connection(setup):
    mixer = CountingMixer()
    setup.output.start(mixer)
    await moves_on(mixer)
    thread = setup.vc._player
    setup.vc._connected.clear()
    await asyncio.sleep(0.05)
    reads = mixer.reads
    await setup.output.close()
    await until(lambda: not thread.is_alive())
    assert mixer.reads == reads


async def test_close_never_raises(setup, caplog):
    async def fail(**_):
        raise ConnectionResetError("gone")

    setup.guild.change_voice_state = fail
    setup.vc.channel = None  # disnake forgets a channel it does not know
    await setup.output.close()
    assert setup.guild.voice_client is None


async def test_close_ends_a_reconnect_that_would_join_again(setup):
    async def reconnect():
        await asyncio.sleep(0.02)
        await setup.vc.voice_connect()

    setup.vc._runner = asyncio.create_task(reconnect())
    await setup.output.close()
    await asyncio.sleep(0.04)
    assert setup.vc._runner.cancelled()
    assert setup.guild.moves[-1] is None


async def test_hanging_close_is_given_up(setup, monkeypatch, caplog):
    monkeypatch.setattr(voice, "RELEASE_TIMEOUT", 0.02)
    setup.vc.ws.hold = asyncio.get_running_loop().create_future()
    await setup.output.close()
    assert setup.guild.voice_client is None and setup.guild.me.voice is None
    assert "took longer" in caplog.text


async def test_old_client_leaves_its_successor_alone(setup):
    """A disconnect of disnake itself can still be waiting when the next client is there."""
    old = setup.vc
    old.ws.hold = asyncio.get_running_loop().create_future()
    late = asyncio.create_task(old.disconnect(force=True))
    await asyncio.sleep(0)
    new = setup.make_client()
    old.ws.hold.set_result(None)
    await late
    await release(old, setup.channel)
    with pytest.raises(disnake.ClientException):
        await old.voice_connect()
    assert setup.guild.voice_client is new
    assert setup.guild.moves == [] and setup.guild.me.voice is not None


async def test_output_is_ready_for_garbage_collection(setup, caplog):
    """disnake calls cleanup() from __del__ as well; the mixer must not notice."""
    mixer = CountingMixer()
    setup.output.start(mixer)
    await moves_on(mixer)
    setup.output.stop()
    gc.collect()
    await asyncio.sleep(0.03)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    setup.output.start(mixer)
    await moves_on(mixer)
