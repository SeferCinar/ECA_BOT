"""Check whether this machine can reach Discord and YouTube.

Runs without the rest of the project, so it can be copied into a throwaway container:
    pip install "yt-dlp[default,deno]"                  # deno: JavaScript runtime
    pip install bgutil-ytdlp-pot-provider               # only needed with --pot
    python netcheck.py [--cookies PATH] [--pot URL] [--js-runtime deno|node]

Prints one "OK|FAIL name duration detail" line per check and exits 1 if any check failed.
"""

import argparse
import contextlib
import functools
import importlib.util
import io
import itertools
import json
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

HOSTS = ("discord.com", "gateway.discord.gg", "www.youtube.com")
GATEWAY_URL = "https://discord.com/api/v10/gateway"
VIDEO_IDS = ("dQw4w9WgXcQ", "4wOLVrGHiIU")
# None leaves the choice to yt-dlp. The clients differ in whether their addresses can be fetched.
CLIENTS = {"default": None, "visionos": "visionos"}
# Discord's edge rejects the default urllib agent.
USER_AGENT = "DiscordBot (netcheck, 1.0)"
AUDIO_BYTES = 256 * 1024
TIMEOUT = 15

failed = False


def scrub(text):
    """Make a detail fit on one line and drop URLs, which may carry signatures."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(text))
    text = re.sub(r"\b\w+://[^\s'\"]+", "<url>", text)
    return " ".join(text.split())[:300]


def check(name, run):
    """Run one check and print its line. Returns what run() returned as value, or None."""
    global failed
    start = time.monotonic()
    value = None
    try:
        # Libraries write warnings straight to stderr, some quoting cookie file lines.
        with contextlib.redirect_stderr(io.StringIO()):
            result = run()
        detail, value = result if isinstance(result, tuple) else (result, result)
        status = "OK"
    except Exception as error:
        failed = True
        status, detail = "FAIL", f"{type(error).__name__}: {error}"
    print(f"{status} {name} {time.monotonic() - start:.2f}s {scrub(detail)}", flush=True)
    return value


def resolve(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return ", ".join(dict.fromkeys(address[4][0] for address in addresses))


def handshake(host):
    context = ssl.create_default_context()
    with (
        socket.create_connection((host, 443), timeout=TIMEOUT) as raw,
        context.wrap_socket(raw, server_hostname=host) as tls,
    ):
        return f"{tls.version()} certificate verified"


def http_get(url, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(request, timeout=TIMEOUT)


def discord_api():
    with http_get(GATEWAY_URL) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        return "HTTP 200"


def js_runtime(name):
    path = shutil.which(name)
    if path is None:
        raise RuntimeError(f"{name} not found on PATH")
    output = subprocess.run(
        [path, "--version"], capture_output=True, text=True, timeout=TIMEOUT, check=True
    ).stdout
    return output.splitlines()[0]


def load_cookies(source, copy):
    from yt_dlp.cookies import YoutubeDLCookieJar

    shutil.copyfile(source, copy)
    jar = YoutubeDLCookieJar(str(copy))
    try:
        jar.load()
    except Exception as error:
        # The message can quote the file, so only the type is reported.
        raise RuntimeError(f"cannot read cookie file ({type(error).__name__})") from None
    count = sum(1 for cookie in jar if "youtube.com" in cookie.domain)
    if not count:
        raise RuntimeError("no youtube.com cookies in file")
    return f"{count} youtube.com cookies", str(copy)


def pot_server(base_url):
    try:
        installed = importlib.util.find_spec("yt_dlp_plugins.extractor.getpot_bgutil_http")
    except ModuleNotFoundError:
        installed = None
    if installed is None:
        raise RuntimeError("plugin missing: pip install bgutil-ytdlp-pot-provider")
    with http_get(f"{base_url}/ping") as response:
        return f"server version {json.load(response).get('version', 'unknown')}"


class Log:
    """Collects yt-dlp output instead of letting it reach the terminal."""

    def __init__(self):
        self.problems = []

    def debug(self, message):
        pass

    def info(self, message):
        pass

    def warning(self, message):
        self.problems.append(message)

    def error(self, message):
        self.problems.append(message)


def has_po_token(url):
    """A token that was really produced ends up in the address, as a parameter or path part."""
    parts = urllib.parse.urlsplit(url)
    return "pot" in urllib.parse.parse_qs(parts.query) or "/pot/" in parts.path


def extractor_args(player_client, pot_url):
    args = {"youtube": {}}
    if player_client:
        args["youtube"]["player_client"] = [player_client]
    if pot_url:
        # "always" so that the provider is exercised even if the client could do without.
        args["youtube"]["fetch_pot"] = ["always"]
        args["youtubepot-bgutilhttp"] = {"base_url": [pot_url]}
    return args


def extract(video_id, player_client, runtime, cookiefile, pot_url):
    import yt_dlp

    log = Log()
    options = {
        "logger": log,
        "format": "bestaudio[protocol^=http]/bestaudio/best",
        "noplaylist": True,
        "cachedir": False,
        "socket_timeout": TIMEOUT,
        "js_runtimes": {runtime: {}},
        "extractor_args": extractor_args(player_client, pot_url),
    }
    if cookiefile:
        options["cookiefile"] = cookiefile
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    except Exception as error:
        warnings = "; ".join(log.problems[:2])
        raise RuntimeError(f"{error} | {warnings}") from None

    # YouTube treats its player clients differently, so a refused download needs the name.
    client = urllib.parse.parse_qs(urllib.parse.urlsplit(info["url"]).query).get("c", ["?"])[0]
    detail = (
        f"yt-dlp {yt_dlp.version.__version__}, format {info['format_id']} {info['protocol']}, "
        f"client {client}, "
        f"cookies={'yes' if cookiefile else 'no'}"
    )
    if pot_url:
        detail += f", pot-token={'yes' if has_po_token(info['url']) else 'no'}"
    if log.problems:
        detail += f", warning: {log.problems[0]}"
    return detail, (info["url"], info.get("http_headers") or {})


def download_start(stream):
    if stream is None:
        raise RuntimeError("skipped: no stream address")
    url, headers = stream
    with http_get(url, {**headers, "Range": f"bytes=0-{AUDIO_BYTES - 1}"}) as response:
        if response.status != 206:
            raise RuntimeError(f"HTTP {response.status}, expected 206")
        size = len(response.read(AUDIO_BYTES))
    return f"HTTP 206, {size} bytes"


def main():
    parser = argparse.ArgumentParser(description="Check access to Discord and YouTube.")
    parser.add_argument("--cookies", metavar="PATH", type=Path, help="cookies.txt for YouTube")
    parser.add_argument("--pot", metavar="URL", help="PO token provider base URL")
    parser.add_argument("--js-runtime", choices=("deno", "node"), default="deno")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    for host in HOSTS:
        check(f"dns:{host}", functools.partial(resolve, host))
    for host in HOSTS:
        check(f"tls:{host}", functools.partial(handshake, host))
    check("discord-api", discord_api)
    check("js-runtime", lambda: js_runtime(args.js_runtime))

    pot_url = args.pot.rstrip("/") if args.pot else None
    if pot_url:
        check("pot-server", lambda: pot_server(pot_url))

    # yt-dlp writes cookies back on exit, so it only ever gets a copy.
    with tempfile.TemporaryDirectory() as workdir:
        cookiefile = None
        if args.cookies:
            copy = Path(workdir, "cookies.txt")
            cookiefile = check("cookies", lambda: load_cookies(args.cookies, copy))
        for video_id, (mode, player_client) in itertools.product(VIDEO_IDS, CLIENTS.items()):
            name = f"{video_id}:{mode}"
            run = functools.partial(
                extract, video_id, player_client, args.js_runtime, cookiefile, pot_url
            )
            stream = check(f"yt-extract:{name}", run)
            check(f"yt-audio:{name}", functools.partial(download_start, stream))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
