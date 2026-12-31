"""Are all programs and libraries there, and do they work? For the finished image.

    python -m eca_bot.selfcheck

Prints one line per component and exits with 1 if something is missing. Needs no token and no
network.
"""

import asyncio
import os
import re
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from eca_bot.config import data_dir
from eca_bot.core.redact import redact
from eca_bot.logs import use_utf8
from eca_bot.model import Stream, Track
from eca_bot.player.audio import FILTERS, SILENCE, ffmpeg_args
from eca_bot.storage.files import require_writable
from eca_bot.storage.library import Library
from eca_bot.web.server import STATIC

TIMEOUT = 20
BYTES_PER_SECOND = 48000 * 4
HEADERS = {"User-Agent": "selfcheck", "Accept": "*/*"}


def run(*args: str) -> bytes:
    done = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
    if done.returncode:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(f"code {done.returncode}: {' | '.join(lines[-3:])}")
    return done.stdout


def ffmpeg() -> str:
    if b"https" not in run("ffmpeg", "-hide_banner", "-protocols").split():
        raise RuntimeError("no support for https")
    return run("ffmpeg", "-version").decode().split()[2]


def deno() -> str:
    return run("deno", "--version").decode().split()[1]


def opus() -> str:
    from disnake.opus import Encoder

    if not Encoder().encode(SILENCE, Encoder.SAMPLES_PER_FRAME):
        raise RuntimeError("nothing was encoded")
    return Encoder.get_opus_version()


def dave() -> str:
    import dave
    from disnake import voice_client

    if not voice_client.has_dave:
        raise RuntimeError("disnake does not find it")
    return f"protocol {dave.get_max_supported_protocol_version()}"


def yt_dlp_ejs() -> str:
    import yt_dlp_ejs
    from yt_dlp_ejs.yt import solver

    if not solver.core() or not solver.lib():
        raise RuntimeError("the scripts are missing")
    return yt_dlp_ejs.version


def ytmusicapi() -> str:
    from importlib.metadata import version

    from eca_bot.youtube.worker import Service, Settings

    service = Service(Settings())
    for language in ("en", "tr"):  # each has a file of its own
        service.music(language)
    return version("ytmusicapi")


def bot() -> str:
    """Everything that runs has to be there. The other checks load only parts of it."""
    from eca_bot import main

    return f"{sum(name.startswith('eca_bot.') for name in sys.modules)} modules, {main.__name__}"


def audio() -> str:
    """Decode a tone the way the player does, so that FFmpeg has to know all our options."""
    with TemporaryDirectory() as folder:
        tone = _tone(folder, 1)
        with _served(folder) as address:
            for name, (_, _, speed) in FILTERS.items():
                args = ffmpeg_args(
                    f"{address}/{tone.name}",
                    headers=HEADERS,
                    start=0.0,
                    filter=name,
                    normalize=True,
                    proxy=None,
                )
                sound = run(*args)
                seconds = len(sound) / BYTES_PER_SECOND * speed
                if seconds < 0.75 or not any(sound):
                    raise RuntimeError(f"{name}: {seconds:.2f} s of sound, silent or too short")
    return f"{len(FILTERS)} filters"


def mp3() -> str:
    """Save a song the way the bot does. The library then has to understand what this FFmpeg tells
    about the file."""
    title, artist, seconds = "Işıl Şöğüç", "Çağrı İğdır", 3
    with TemporaryDirectory() as folder:
        tone, music = _tone(folder, seconds + 0.5), Path(folder, "music")
        with _served(folder) as address:
            track = Track("url:selfcheck", title, artist, seconds)
            song = Stream(f"{address}/{tone.name}", HEADERS, track, None)
            asyncio.run(Library(music).save(song))
        found = asyncio.run(Library(music).find(f"{artist} - {title}"))
    if found is None:
        raise RuntimeError("the saved file was not found or could not be read")
    if (found.title, found.artist, found.duration) != (title, artist, seconds):
        raise RuntimeError(f"wrong details: {found}")
    return f"{found.artist} - {found.title}, {found.duration} s"


def _tone(folder: str, seconds: float) -> Path:
    file = Path(folder, "tone.wav")
    source = f"sine=frequency=440:duration={seconds}"
    run("ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", source, str(file))
    return file


@contextmanager
def _served(folder: str) -> Iterator[str]:
    """Some of the options are only for addresses, so the tone comes from this machine's own."""

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=folder)) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()


def timezone() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from eca_bot.core.settings import SETTINGS

    name = SETTINGS["timezone"].default
    return f"{name}, UTC{datetime.now(ZoneInfo(name)):%:z}"


def panel() -> str:
    """The build puts it into the package. It is no part of the source."""
    files = _assets_in(STATIC / "index.html")
    if not files:
        raise RuntimeError("the page names no files")
    for style in [STATIC / file[1:] for file in files if file.endswith(".css")]:
        if style.is_file():
            files |= _assets_in(style)  # fonts
    if missing := [file for file in sorted(files) if not (STATIC / file[1:]).is_file()]:
        raise RuntimeError(f"missing: {', '.join(missing)}")
    return f"{len(files)} files"


def _assets_in(file: Path) -> set[str]:
    return set(re.findall(r"/assets/[^\s\"'<>()?#]+", file.read_text("utf-8")))


def data() -> str:
    folder = data_dir(os.environ)
    require_writable(folder)
    return str(folder.absolute())


CHECKS: dict[str, Callable[[], str]] = {
    "ffmpeg": ffmpeg,
    "deno": deno,
    "opus": opus,
    "dave": dave,
    "yt-dlp-ejs": yt_dlp_ejs,
    "ytmusicapi": ytmusicapi,
    "bot": bot,
    "audio": audio,
    "mp3": mp3,
    "timezone": timezone,
    "panel": panel,
    "data": data,
}


def main() -> int:
    use_utf8()
    failed = False
    for name, check in CHECKS.items():
        try:
            line = f"OK ({check()})"
        except Exception as error:
            failed = True
            line = f"HATA: {type(error).__name__}: {error}"
        print(f"{name}: {' '.join(redact(line).split())}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
