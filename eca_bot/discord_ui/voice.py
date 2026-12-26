"""The voice connection as the player's Output.

disnake reconnects by itself. While it does, `connected` is False and the player waits. This
relies on details of disnake 2.12 that are not documented; look at them again on an upgrade.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from weakref import WeakKeyDictionary

import aiohttp
import disnake
from disnake.opus import Encoder

from eca_bot.player.mixer import Mixer

logger = logging.getLogger(__name__)

# disnake leaves the channel for a moment while it reconnects.
AWAY_SECONDS = 5.0
REVIVE_SECONDS = 1.0
RELEASE_TIMEOUT = 5.0
RETRY_SECONDS = 1.0

# What asking the gateway for something raises while its connection is broken.
_GATEWAY_ERRORS = (OSError, aiohttp.ClientError, disnake.ConnectionClosed)


class GuildVoiceClient(disnake.VoiceClient):
    """Once another client took its place, or none, it must not act for the guild any more.

    disnake can still be busy with an old client then: closing it takes long, or it keeps
    trying to reconnect. Its last steps would throw the bot out of the channel, make disnake
    forget the new client, or join again after /leave.

    When the network is gone, the voice connection and the gateway break together. disnake
    would end its reconnect at the first request that the gateway cannot take; this client
    goes on until the gateway is back or somebody lets go of it.
    """

    def __init__(self, client: disnake.Client, channel: disnake.abc.Connectable) -> None:
        super().__init__(client, channel)
        self._home = channel.guild
        self._retrying = False  # it could not even ask to join yet
        self._left = False  # it asked to leave, and Discord has not confirmed that
        self._removed = False

    @property
    def _in_use(self) -> bool:
        return self._home.voice_client is self

    async def voice_connect(self) -> None:
        self._removed = False
        try:
            while self._in_use and not self._removed:
                try:
                    return await super().voice_connect()
                except _GATEWAY_ERRORS as error:
                    if not self._retrying:
                        logger.warning("cannot ask to join a voice channel, retrying: %r", error)
                    self._retrying = True
                await asyncio.sleep(RETRY_SECONDS)
        finally:
            self._retrying = False
        reason = "was removed from its channel" if self._removed else "is no longer in use"
        raise disnake.ClientException(f"this voice client {reason}")

    async def voice_disconnect(self) -> None:
        self._left = False
        if not self._in_use:
            return
        try:
            await super().voice_disconnect()
            self._left = True
        except _GATEWAY_ERRORS as error:
            logger.warning("cannot ask to leave a voice channel: %r", error)

    async def on_voice_state_update(self, data: dict) -> None:
        if data["channel_id"] is None:
            # Out of the channel without having asked for it: a kick. Do not join again.
            if self._retrying and not self._left:
                self._removed = True
            self._left = False
        await super().on_voice_state_update(data)

    def play(self, source: disnake.AudioSource, *, after: Callable | None = None) -> None:
        if not self.encoder and not source.is_opus():
            self.encoder = Encoder()
            # disnake asks for spare data against lost packets. Opus only has that in its
            # mode for speech, which costs over four times the CPU, even for silence.
            self.encoder.set_fec(False)
        super().play(source, after=after)

    def cleanup(self) -> None:
        if self._in_use:
            super().cleanup()


class _MixerSource(disnake.AudioSource):
    """Lets one audio thread of disnake read the mixer, until detach().

    cleanup() is inherited and does nothing: the mixer lives on after the thread.
    """

    def __init__(self, mixer: Mixer) -> None:
        self._read = mixer.read

    def read(self) -> bytes:
        return self._read()

    def detach(self) -> None:
        self._read = bytes  # empty: the thread ends, should it ever come back


class VoiceOutput:
    def __init__(
        self,
        vc: disnake.VoiceClient,
        me_in_voice: Callable[[], bool],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._vc = vc
        self._channel = vc.channel  # disnake may forget it
        self._me_in_voice = me_in_voice
        self._clock = clock
        self._mixer: Mixer | None = None
        self._source: _MixerSource | None = None
        self._paused = False
        self._revived_at: float | None = None
        self._away_since: float | None = None
        self._closed = False

    @property
    def connected(self) -> bool:
        """Sound can flow. Asking also starts an audio thread again that broke."""
        if self._closed or not self._vc.is_connected():
            return False
        if self._source is None:
            return True
        # An error while sending, as it happens when Discord moves the connection to another
        # server, ends disnake's audio thread for good. Nobody would read the mixer any more.
        lately = self._revived_at is not None and self._clock() - self._revived_at < REVIVE_SECONDS
        if self._vc.is_playing() or self._vc.is_paused():
            return not lately  # until it has shown that it survives
        if not lately:
            self._revive()
        return False

    @property
    def alive(self) -> bool:
        guild = self._channel.guild
        if self._closed or guild.voice_client is not self._vc or _is_finished(self._vc):
            return False
        if self._me_in_voice():
            self._away_since = None
            return True
        now = self._clock()
        if self._away_since is None:
            self._away_since = now
        return now - self._away_since < AWAY_SECONDS

    def start(self, mixer: Mixer) -> None:
        if self._closed:
            raise RuntimeError("the voice connection is closed")
        self.stop()
        self._play(mixer)
        self._mixer, self._paused, self._revived_at = mixer, False, None

    def stop(self) -> None:
        source, self._source = self._source, None
        if source is not None:
            source.detach()
        self._vc.stop()

    def pause(self) -> None:
        self._paused = True
        self._vc.pause()

    def resume(self) -> None:
        self._paused = False
        self._vc.resume()

    async def close(self) -> None:
        self._closed = True
        try:
            self.stop()
        except Exception:
            logger.exception("stopping the voice client failed")
        await release(self._vc, self._channel)

    def _play(self, mixer: Mixer) -> None:
        source = _MixerSource(mixer)
        self._vc.play(source, after=_log_end)  # raises if it cannot
        self._source = source

    def _revive(self) -> None:
        self._revived_at = self._clock()
        logger.warning("the audio thread had ended, starting another one")
        try:
            self._play(self._mixer)
            if self._paused:
                self._vc.pause()
        except Exception:
            logger.exception("could not start the audio thread again")


def _log_end(error: Exception | None) -> None:
    """Called on the audio thread. The player notices by itself when nobody reads the mixer."""
    if error is not None:
        logger.warning("the audio thread broke: %r", error)
    else:
        logger.debug("the audio thread ended")


def _is_finished(vc: disnake.VoiceClient) -> bool:
    """disnake gave up on it. After some close codes this is the only sign."""
    runner = getattr(vc, "_runner", None)
    return isinstance(runner, asyncio.Task) and runner.done()


# --- Letting go of a connection ---

_releases: WeakKeyDictionary[disnake.VoiceProtocol, asyncio.Task] = WeakKeyDictionary()


async def release(vc: disnake.VoiceProtocol, channel: disnake.abc.Connectable) -> None:
    """Leave the voice channel and make disnake forget `vc`, whatever state it is in.

    Every caller waits for the same work. `channel` is any one of the guild, for a client that
    lost its own.
    """
    task = _releases.get(vc)
    if task is None:
        task = _releases[vc] = asyncio.create_task(_release(vc, channel))
    await asyncio.shield(task)


async def _release(vc: disnake.VoiceProtocol, channel: disnake.abc.Connectable) -> None:
    guild = channel.guild
    replaced = guild.voice_client is not None and guild.voice_client is not vc
    # disconnect() does not end a reconnect that is going on, which would join again later.
    runner = getattr(vc, "_runner", None)
    if isinstance(runner, asyncio.Task):
        runner.cancel()
        if runner.done() and not runner.cancelled() and (error := runner.exception()):
            logger.warning("disnake had given up a voice connection: %r", error)
    if vc.channel is None:
        vc.channel = channel
    try:
        async with asyncio.timeout(RELEASE_TIMEOUT):
            if not replaced:
                # First, because closing the socket of a dead connection can take long.
                await _attempt(guild.change_voice_state(channel=None))
            if guild.voice_client is vc:
                await _attempt(vc.disconnect(force=True))
            elif ws := getattr(vc, "ws", None):
                await _attempt(ws.close())
    except TimeoutError:
        logger.warning("leaving a voice channel took longer than %g s", RELEASE_TIMEOUT)
    finally:
        if guild.voice_client is vc:
            vc.cleanup()
        # An audio thread that waits for the connection would wait for ever, and so would the
        # tasks of a handshake that was cancelled.
        for name in ("_connected", "_voice_state_complete", "_voice_server_complete"):
            if (waiting := getattr(vc, name, None)) is not None:
                waiting.set()


async def _attempt(work) -> None:
    try:
        await work
    except Exception as error:
        logger.warning("a step of leaving a voice channel failed: %r", error)
