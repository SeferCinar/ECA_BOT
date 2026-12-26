"""Check whether disnake and dave.py can play audio in a Discord voice channel.

Joins VOICE_CHANNEL_ID, plays a 440 Hz tone, switches to 880 Hz after 20 s and leaves after 60 s.
A status line is printed every 5 s. To test a kick, disconnect the bot while it is playing.
The token is read from DISCORD_TOKEN only and is never printed.

Run from the repo root in PowerShell, with DISCORD_TOKEN=... in .env:

    docker build -f tools/voicecheck.Dockerfile -t eca-voicecheck tools
    docker run --rm --env-file .env -e VOICE_CHANNEL_ID=<channel id> eca-voicecheck

Exit code: 0 the run completed, 1 it could not start or connect, 2 bad environment variables,
3 the hard time limit was hit.
"""

import asyncio
import logging
import os
import platform
import re
import subprocess
import sys
import threading
import time
from importlib import metadata

import disnake
import nacl

DURATION = 60
SWITCH_AT = 20
INTERVAL = 5
FREQUENCIES = (440, 880)
CONNECT_TIMEOUT = 15
READY_TIMEOUT = 30
CLOSE_TIMEOUT = 10
# Login, ready, voice connect, the run itself and both closing steps all fit inside this.
HARD_LIMIT = 150


def say(text):
    print(text, flush=True)


def read_config(env):
    """Return (token, channel_id), or None after explaining what is wrong."""
    token = env.get("DISCORD_TOKEN", "").strip()
    channel_id = env.get("VOICE_CHANNEL_ID", "").strip()
    if not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token):
        say("DISCORD_TOKEN eksik ya da hatalı (.env içinde tırnaksız yazın).")
        return None
    if not re.fullmatch(r"\d{15,20}", channel_id):
        say("VOICE_CHANNEL_ID eksik ya da hatalı (ses kanalının sayısal ID'si olmalı).")
        return None
    return token, int(channel_id)


def print_versions():
    """Print what is about to be tested. Return False if audio cannot work at all."""
    say(f"disnake {disnake.__version__}")
    say(f"dave.py {metadata.version('dave.py')}")
    say(f"PyNaCl {nacl.__version__}")
    say(f"Python {platform.python_version()}")
    try:
        output = subprocess.run(
            ["ffmpeg", "-version"], capture_output=True, text=True, check=True, timeout=10
        ).stdout
        ffmpeg = output.splitlines()[0]
    except OSError, subprocess.SubprocessError, IndexError:
        ffmpeg = None
    say(ffmpeg or "ffmpeg bulunamadı")
    try:
        # disnake loads libopus lazily; asking for its version forces the load.
        opus_version = disnake.opus.Encoder.get_opus_version()
    except disnake.opus.OpusNotLoaded:
        opus_version = "-"
    say(f"opus yüklü: {disnake.opus.is_loaded()} ({opus_version})")
    return ffmpeg is not None and disnake.opus.is_loaded()


class CountingSource(disnake.AudioSource):
    """Counts the frames the audio thread reads, to show whether it is still running."""

    def __init__(self, inner):
        self.inner = inner
        self.frames = 0

    def read(self):
        data = self.inner.read()
        if data:
            self.frames += 1
        return data

    def cleanup(self):
        self.inner.cleanup()


def make_source(frequency):
    # Longer than the run, so the tone never ends on its own.
    tone = f"sine=frequency={frequency}:duration={DURATION + 30}"
    return CountingSource(disnake.FFmpegPCMAudio(tone, before_options="-f lavfi"))


async def play_and_report(
    vc, guild, sources, duration=DURATION, switch_at=SWITCH_AT, interval=INTERVAL
):
    """Play the first source, switch to the second, and report until the time is up."""
    first, second = sources
    started = time.monotonic()
    after_calls = []

    def after(error):
        # Runs in disnake's audio thread.
        elapsed = time.monotonic() - started
        after_calls.append(f"{elapsed:.1f}. sn (hata: {error!r})")
        say(f"after çağrıldı: {after_calls[-1]}")

    vc.play(first, after=after)
    last_frames = 0
    for tick in range(0, duration + 1, interval):
        await asyncio.sleep(max(0, started + tick - time.monotonic()))
        if tick == switch_at:
            try:
                # The old source is cleaned up at the end: the audio thread may still be reading it.
                vc.source = second
                say(f"kaynak değiştirildi: {FREQUENCIES[1]} Hz")
            except ValueError as error:
                say(f"kaynak değiştirilemedi: {error}")
        frames = first.frames + second.frames
        voice = guild.me.voice
        channel = voice.channel.id if voice and voice.channel else "yok"
        say(
            f"t={tick:>2} sn | is_connected={vc.is_connected()} "
            f"| guild.voice_client bizim={guild.voice_client is vc} "
            f"(None={guild.voice_client is None}) | üyenin kanalı={channel} "
            f"| is_playing={vc.is_playing()} | kare={frames} (+{frames - last_frames}) "
            f"| after={after_calls[-1] if after_calls else 'çağrılmadı'}"
        )
        last_frames = frames

    say("süre doldu, çalma durduruluyor (bundan sonraki after bizim stop() çağrımızdan)")
    vc.stop()
    await asyncio.sleep(1)
    if not after_calls:
        say("after hiç çağrılmadı (ses iş parçacığı bağlantıyı bekliyor olabilir)")


async def run(token, channel_id):
    intents = disnake.Intents.none()
    intents.guilds = True
    intents.voice_states = True
    client = disnake.Client(intents=intents)
    sources = []
    tasks = []
    try:
        await client.login(token)
        connection = asyncio.create_task(client.connect())
        ready = asyncio.create_task(client.wait_until_ready())
        tasks = [connection, ready]
        done, _ = await asyncio.wait(
            tasks, timeout=READY_TIMEOUT, return_when=asyncio.FIRST_COMPLETED
        )
        if ready not in done:
            if connection in done:
                connection.result()
            say("Discord'a bağlanılamadı (hazır olma zaman aşımı).")
            return 1

        channel = client.get_channel(channel_id)
        if not isinstance(channel, disnake.VoiceChannel):
            say("Ses kanalı bulunamadı. ID'yi ve botun kanalı görebildiğini kontrol edin.")
            return 1
        permissions = channel.permissions_for(channel.guild.me)
        if not (permissions.connect and permissions.speak):
            say("Botun bu kanalda Bağlan ve Konuş izni yok.")
            return 1

        vc = await channel.connect(timeout=CONNECT_TIMEOUT)
        sources = [make_source(frequency) for frequency in FREQUENCIES]
        say(f"ses kanalına bağlanıldı, {FREQUENCIES[0]} Hz çalınıyor")
        await play_and_report(vc, channel.guild, sources)
        return 0
    finally:
        try:
            await asyncio.wait_for(client.close(), CLOSE_TIMEOUT)
        except TimeoutError:
            say("kapanış zaman aşımına uğradı")
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for source in sources:
            source.cleanup()


def give_up():
    say(f"{HARD_LIMIT} sn sınırı aşıldı, süreç zorla kapatılıyor")
    os._exit(3)


def main():
    # Messages are Turkish and a redirected Windows console would not be UTF-8.
    sys.stdout.reconfigure(encoding="utf-8")
    config = read_config(os.environ)
    if config is None:
        return 2
    logging.basicConfig(stream=sys.stdout, format="%(asctime)s %(name)s: %(message)s")
    # Shows disnake's own account of a kick or reconnect.
    logging.getLogger("disnake.voice_client").setLevel(logging.INFO)
    if not print_versions():
        return 1

    # disnake's audio thread and closing calls can block forever on a lost connection.
    watchdog = threading.Timer(HARD_LIMIT, give_up)
    watchdog.daemon = True
    watchdog.start()
    try:
        return asyncio.run(run(*config))
    except disnake.LoginFailure:
        say("Discord token'ı reddetti.")
    except TimeoutError:
        say("Ses kanalına bağlanma zaman aşımına uğradı.")
    except Exception as error:
        say(f"Hata: {type(error).__name__}: {error}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
