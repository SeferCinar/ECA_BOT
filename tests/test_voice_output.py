import asyncio
import gc
import logging
import math
import os
import struct
import threading
from ctypes.util import find_library
from types import SimpleNamespace

import aiohttp
import disnake
import pytest
from discord_fakes import FakeGuild, FakeVoiceChannel
from fakes import settle

from eca_bot.core.errors import UserError
from eca_bot.discord_ui import channels, voice
from eca_bot.discord_ui.voice import GuildVoiceClient, VoiceOutput, release
from eca_bot.player.audio import FRAME

# disnake prepares its handshake before it asks to join, and drops it if that fails.
pytestmark = pytest.mark.filterwarnings("ignore:coroutine 'Event.wait' was never awaited")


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
        self._keep_alive = None
        self._ready = asyncio.Event()
        self._ready.set()
        self.end = asyncio.get_running_loop().create_future()  # an exception ends it

    async def poll_event(self):
        await self.end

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


# --- Outages ---


class RealConnectChannel(FakeVoiceChannel):
    """Joined with the real connect() of disnake; `_state` keeps the voice client like its own."""

    connect = disnake.abc.Connectable.connect

    def __init__(self, guild):
        super().__init__(guild)
        self._state = SimpleNamespace(
            loop=asyncio.get_running_loop(),
            user=SimpleNamespace(id=99),
            _get_client=lambda: SimpleNamespace(_connection=self._state),
            _get_voice_client=lambda key: guild.voice_client,
            _add_voice_client=lambda key, vc: setattr(guild, "voice_client", vc),
            _remove_voice_client=lambda key: setattr(guild, "voice_client", None),
        )

    def _get_voice_client_key(self):
        return self.guild.id, "guild_id"


class Outage:
    """A bot in a voice channel, in the real client of disnake, whose network can go away.

    Discord answers each request to join, as long as `guild.offline` is None.
    """

    def __init__(self):
        self.guild = FakeGuild()
        self.channel = RealConnectChannel(self.guild)
        self.output = None
        self.sockets = []
        self._ask = self.guild.change_voice_state
        self.guild.change_voice_state = self.change_voice_state

    async def attach(self, output):  # the only thing _connect() needs of a player
        self.output = output

    async def join(self):
        await channels._connect(self.channel, self)
        self.vc.encoder, self.vc.send_audio_packet = object(), lambda data, *, encode: None

    @property
    def vc(self):
        return self.guild.voice_client

    @property
    def joins(self):
        return self.guild.moves.count(self.channel)

    async def change_voice_state(self, *, channel):
        await self._ask(channel=channel)
        if channel is not None and self.guild.offline is None and self.vc is not None:
            await self.tell_state(channel)
            await self.vc.on_voice_server_update({"token": "t", "guild_id": "5", "endpoint": "e"})

    async def tell_state(self, channel):
        """The bot is in `channel` now, says Discord."""
        self.guild.me.enter(channel)
        await self.vc.on_voice_state_update(
            {"session_id": "s", "channel_id": channel and str(channel.id)}
        )

    async def open_socket(self, client, **options):
        self.sockets.append(FakeSocket())
        return self.sockets[-1]

    async def lose(self, how):
        """The network goes away: the voice connection breaks, and `how` the gateway fails."""
        self.guild.offline = how
        self.sockets[-1].end.set_exception(TimeoutError())
        await until(lambda: not self.vc.is_connected())

    async def lose_and_retry(self):
        await self.lose(ConnectionResetError("Cannot write to closing transport"))
        await asyncio.sleep(0.05)
        assert self.output.alive and not self.output.connected


@pytest.fixture
async def outage(monkeypatch):
    outage = Outage()
    monkeypatch.setattr(voice, "RETRY_SECONDS", 0.01)
    monkeypatch.setattr("disnake.voice_client.ExponentialBackoff.delay", lambda self: 0)
    monkeypatch.setattr(
        "disnake.voice_client.DiscordVoiceWebSocket.from_client", outage.open_socket
    )
    yield outage
    outage.guild.offline = None
    if outage.output is not None:
        await outage.output.close()
        outage.output = None
    await settle()
    assert asyncio.all_tasks() == {asyncio.current_task()}
    gc.collect()  # what disnake left behind complains here, not in some later test


GATEWAY_ERRORS = [
    ConnectionResetError("Cannot write to closing transport"),
    aiohttp.ClientConnectionError("gone"),
    disnake.ConnectionClosed(SimpleNamespace(close_code=1006), shard_id=None),
]


@pytest.mark.parametrize("error", GATEWAY_ERRORS, ids=lambda error: type(error).__name__)
async def test_dead_gateway_does_not_end_the_reconnect(outage, caplog, error):
    await outage.join()
    vc, mixer = outage.vc, CountingMixer()
    outage.output.start(mixer)
    await moves_on(mixer)
    thread = vc._player
    await outage.lose(error)
    await asyncio.sleep(0.05)
    assert outage.output.alive and not outage.output.connected
    reads = mixer.reads
    await asyncio.sleep(0.03)
    assert mixer.reads == reads  # the audio thread waits

    outage.guild.offline = None
    await until(lambda: outage.output.connected)
    await moves_on(mixer)
    assert outage.vc is vc and vc._player is thread and outage.joins == 2
    assert caplog.text.count("retrying") == 1  # not once a second


async def test_silent_gateway_does_not_end_the_reconnect(outage, monkeypatch):
    monkeypatch.setattr(channels, "CONNECT_TIMEOUT", 0.05)
    await outage.join()
    await outage.lose("silent")
    await asyncio.sleep(0.15)
    assert outage.output.alive and not outage.output.connected
    assert outage.vc.timeout == 60


async def test_kick_during_an_outage_is_final(outage, caplog):
    await outage.join()
    await outage.lose_and_retry()
    outage.guild.offline = None  # the first that the gateway tells is the kick
    await outage.tell_state(None)
    await until(lambda: not outage.output.alive, timeout=1)
    await asyncio.sleep(0.03)
    assert outage.joins == 1 and outage.guild.me.voice is None
    await outage.output.close()
    assert "was removed from its channel" in caplog.text
    outage.output = None
    gc.collect()
    assert "never retrieved" not in caplog.text


async def test_kick_that_only_the_member_list_shows(outage, monkeypatch):
    monkeypatch.setattr(voice, "AWAY_SECONDS", 0.02)
    await outage.join()
    await outage.lose_and_retry()
    outage.guild.me.enter(None)
    assert outage.output.alive
    await until(lambda: not outage.output.alive, timeout=1)


async def test_leaving_of_the_reconnect_itself_is_no_kick(outage):
    """disnake leaves before it joins again. Discord can tell about that after an outage."""
    await outage.join()
    ask = outage.guild.change_voice_state

    async def leave_only(*, channel):
        if channel is not None:
            raise ConnectionResetError("gone")
        await ask(channel=channel)

    outage.guild.change_voice_state = leave_only
    await outage.lose(None)
    await asyncio.sleep(0.03)
    await outage.tell_state(None)
    outage.guild.change_voice_state = ask
    await until(lambda: outage.output.connected)
    assert outage.output.alive


@pytest.mark.parametrize("back", [False, True])
async def test_leave_during_an_outage(outage, back):
    await outage.join()
    vc, mixer = outage.vc, CountingMixer()
    outage.output.start(mixer)
    await moves_on(mixer)
    thread = vc._player
    await outage.lose_and_retry()
    if back:
        outage.guild.offline = None
    async with asyncio.timeout(0.5):  # the shutdown has little more for this
        await outage.output.close()
    outage.guild.offline = None
    joins = outage.joins
    await asyncio.sleep(0.03)
    assert outage.vc is None and outage.joins == joins
    assert vc._runner.done()
    await until(lambda: not thread.is_alive())


async def test_next_client_ends_the_retries_of_the_old_one(outage):
    await outage.join()
    old, output = outage.vc, outage.output
    await outage.lose_and_retry()
    outage.guild.voice_client = None  # as after a new session of the gateway
    outage.guild.offline = None
    await outage.join()
    new, joins = outage.vc, outage.joins
    await until(old._runner.done)
    assert isinstance(old._runner.exception(), disnake.ClientException)
    assert not output.alive and outage.output.alive and outage.output.connected
    await output.close()
    assert outage.vc is new and outage.joins == joins and outage.guild.me.voice is not None


@pytest.mark.parametrize("offline", [GATEWAY_ERRORS[0], "silent"], ids=["dead", "silent"])
async def test_first_join_without_a_gateway_fails_in_time(outage, monkeypatch, offline):
    monkeypatch.setattr(channels, "CONNECT_TIMEOUT", 0.05)
    outage.guild.offline = offline
    async with asyncio.timeout(1):
        with pytest.raises(UserError, match="bağlanamadım"):
            await outage.join()
    outage.guild.offline = None
    await asyncio.sleep(0.03)
    assert outage.vc is None and outage.output is None and outage.joins == 0


async def test_shutdown_during_the_first_join_ends_it(outage):
    outage.guild.offline = GATEWAY_ERRORS[0]
    joining = asyncio.create_task(outage.join())
    await until(lambda: outage.vc is not None and outage.vc._retrying)
    async with asyncio.timeout(0.5):
        await outage.vc.disconnect(force=True)  # what closing the bot does
        outage.guild.offline = None
        with pytest.raises(UserError):
            await joining
    assert outage.vc is None and outage.joins == 0


# --- sound ---


@pytest.mark.skipif(not (os.name == "nt" or find_library("opus")), reason="libopus is missing")
async def test_sound_is_encoded_as_music(setup):
    """disnake's own settings use the mode for speech, which takes over four times the CPU."""
    vc = setup.vc
    vc.encoder = disnake.utils.MISSING
    setup.output.start(CountingMixer())
    samples = [int(9000 * math.sin(2 * math.pi * 440 * i / 48000)) for i in range(960)]
    tone = b"".join(struct.pack("<hh", sample, sample) for sample in samples)
    for frame in (tone, bytes(FRAME)):
        packets = [vc.encoder.encode(frame, 960) for _ in range(20)]
        # The first five bits name the mode; from 16 on it is CELT, the one for music.
        assert {packet[0] >> 3 >= 16 for packet in packets} == {True}
