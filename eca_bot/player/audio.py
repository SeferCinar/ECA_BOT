import asyncio
import logging
import subprocess
import threading
from collections import deque
from collections.abc import Iterator
from typing import IO

from eca_bot.core.redact import redact
from eca_bot.model import Stream

logger = logging.getLogger(__name__)

FRAME = 3840  # 20 ms, 48 kHz stereo s16le
FRAME_SECONDS = 0.02
SILENCE = bytes(FRAME)
BUFFER_FRAMES = 100  # 2 s
EXIT_GRACE = 5.0  # seconds a process may live on after closing its output
ERROR_LINE_LIMIT = 8192

# name -> (label, FFmpeg filter chain, speed)
FILTERS: dict[str, tuple[str, str, float]] = {
    "bassboost": ("Bass Boost", "bass=g=8:f=110:w=0.6,alimiter=limit=0.95", 1.0),
    "nightcore": ("Nightcore", "aresample=48000,asetrate=60000,aresample=48000", 1.25),
    "slowed": (
        "Slowed + Reverb",
        "aresample=48000,asetrate=38400,aresample=48000,aecho=0.8:0.65:60|120:0.4|0.25",
        0.8,
    ),
    "8d": ("8D", "aformat=channel_layouts=stereo,apulsator=hz=0.125", 1.0),
}

# Turns loud songs down and quiet ones up (target RMS about -14 dBFS, at most +12 dB).
# The window is about 15 s, so the dynamics inside a song survive.
NORMALIZE = "dynaudnorm=f=500:g=31:p=0.95:m=4:r=0.2"


class DeckError(Exception):
    """A deck could not produce audio; the text says why and is safe to log.

    `empty`: FFmpeg found nothing wrong, there just was no audio from that position on.
    """

    def __init__(self, message: str, *, empty: bool = False) -> None:
        super().__init__(message)
        self.empty = empty


def _one_line(text: object) -> str:
    """A line break in a header's name or value would start a new header."""
    return str(text).replace("\r", "").replace("\n", "")


def address_args(input: str, headers: dict, proxy: str | None = None) -> list[str]:
    """The options for reading `input`, to be given before it. A file needs none."""
    if not input.lower().startswith(("http://", "https://")):
        return []
    args = ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
    lines = ""
    for name, value in headers.items():
        name, value = _one_line(name), _one_line(value)
        if name.lower() == "user-agent":
            args += ["-user_agent", value]
        else:
            lines += f"{name}: {value}\r\n"
    if lines:
        args += ["-headers", lines]
    if proxy:
        args += ["-http_proxy", proxy]
    return args


def error_lines(errors: IO[bytes]) -> Iterator[str]:
    """What FFmpeg writes to `errors` until it closes that, without secrets."""
    line_start = True
    while chunk := errors.readline(ERROR_LINE_LIMIT):
        # The rest of an overlong line is dropped: cut off from its beginning, a secret in it
        # could not be recognised.
        if line_start and (line := redact(chunk.decode("utf-8", "replace").strip())):
            yield line
        line_start = chunk.endswith(b"\n")


def ffmpeg_args(
    input: str,
    *,
    headers: dict,
    start: float,
    filter: str | None,
    normalize: bool,
    proxy: str | None,
) -> list[str]:
    if filter is not None and filter not in FILTERS:
        raise ValueError(f"unknown filter: {filter!r}")

    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning"]
    args += address_args(input, headers, proxy)
    if start > 0:
        args += ["-ss", f"{start:.2f}"]
    args += ["-i", input, "-vn"]

    chain = [NORMALIZE] if normalize else []
    if filter is not None:
        chain.append(FILTERS[filter][1])
    if chain:
        args += ["-af", ",".join(chain)]
    return args + ["-f", "s16le", "-ar", "48000", "-ac", "2", "pipe:1"]


class Deck:
    """One FFmpeg process decoding one song.

    A thread of its own moves the output into a bounded buffer and reaps the process, so
    neither read() nor close() ever waits for FFmpeg. Always close() a deck.
    """

    def __init__(self, args: list[str], *, start: float = 0.0, speed: float = 1.0) -> None:
        self._start = start
        self._speed = speed
        self._frames: deque[bytes] = deque()
        self._frames_read = 0
        self._has_output = False
        self._ended = False  # the process is gone and its output is fully buffered
        self._closed = False
        self._error_lines: deque[str] = deque(maxlen=20)
        self._ready: tuple[asyncio.AbstractEventLoop, asyncio.Event] | None = None
        # Guards everything above; only ever held for a few instructions.
        self._changed = threading.Condition()

        try:
            self._process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, ValueError) as error:
            raise DeckError(f"could not start {args[0]}: {error}") from error
        self._reader = threading.Thread(target=self._read_output, name="deck-audio", daemon=True)
        self._error_reader = threading.Thread(
            target=self._read_errors, name="deck-errors", daemon=True
        )
        try:
            self._error_reader.start()
            self._reader.start()
        except RuntimeError as error:
            self._kill()
            raise DeckError(f"could not start a reader thread: {error}") from error

    @property
    def position(self) -> float:
        """Seconds into the song, counting only audio that was really read."""
        return self._start + self._frames_read * FRAME_SECONDS * self._speed

    @property
    def heard(self) -> float:
        """Seconds of audio read so far, whatever the start and the speed."""
        return self._frames_read * FRAME_SECONDS

    @property
    def ended_cleanly(self) -> bool:
        """FFmpeg is done and reported no failure. It can still have lost the connection."""
        with self._changed:
            return self._ended and not self._closed and self._process.returncode == 0

    @property
    def error_tail(self) -> str:
        with self._changed:
            return "\n".join(self._error_lines)

    async def prime(self, timeout: float = 15.0) -> None:
        """Wait until read() has audio to give. On any failure the deck is closed."""
        ready = asyncio.Event()
        with self._changed:
            if self._has_output or self._ended or self._closed:
                ready.set()
            else:
                self._ready = (asyncio.get_running_loop(), ready)
        try:
            async with asyncio.timeout(timeout):
                await ready.wait()
        except TimeoutError:
            self.close()
            reason = f"no audio within {timeout:g} s"
            tail = self.error_tail
            raise DeckError(f"{reason}: {tail}" if tail else reason) from None
        except asyncio.CancelledError:
            self.close()
            raise

        with self._changed:
            closed, has_output = self._closed, self._has_output
        if closed:
            raise DeckError("deck was closed")
        if not has_output:
            empty = self.ended_cleanly
            self.close()
            text = self.error_tail or "ffmpeg ended without producing audio"
            raise DeckError(text, empty=empty)

    def read(self) -> bytes:
        """The next frame; silence while FFmpeg is behind; b"" once the song is over."""
        with self._changed:
            if self._frames:
                self._frames_read += 1
                self._changed.notify()
                return self._frames.popleft()
            return b"" if self._ended or self._closed else SILENCE

    def close(self) -> None:
        with self._changed:
            if self._closed:
                return
            self._closed = True
            self._frames.clear()
            self._changed.notify()
            self._signal_ready()
        self._kill()

    def _kill(self) -> None:
        try:
            self._process.kill()
        except OSError as error:
            logger.warning("could not kill ffmpeg: %s", error)

    def _signal_ready(self) -> None:
        """Wake prime(). Call with the lock held."""
        if self._ready is None:
            return
        loop, ready = self._ready
        self._ready = None
        try:
            loop.call_soon_threadsafe(ready.set)
        except RuntimeError:
            pass  # the event loop is closed, nobody is waiting any more

    def _read_output(self) -> None:
        try:
            with self._process.stdout as output:
                while data := output.read(FRAME):
                    if not self._store(data.ljust(FRAME, b"\0")):
                        break
        except Exception:
            logger.exception("reading ffmpeg output failed")
            self._kill()
        self._reap()
        # The error text must be complete before anyone learns that the song is over.
        self._error_reader.join(EXIT_GRACE)

        code = self._process.returncode
        with self._changed:
            if code and not self._closed and not self._error_lines:
                self._error_lines.append(f"ffmpeg exited with code {code}")
            self._ended = True
            self._signal_ready()

    def _store(self, frame: bytes) -> bool:
        """Buffer a frame, waiting for room. False once the deck is closed."""
        with self._changed:
            self._changed.wait_for(lambda: self._closed or len(self._frames) < BUFFER_FRAMES)
            if self._closed:
                return False
            self._frames.append(frame)
            if not self._has_output:
                self._has_output = True
                self._signal_ready()
            return True

    def _reap(self) -> None:
        try:
            self._process.wait(EXIT_GRACE)
            return
        except subprocess.TimeoutExpired:
            pass  # never log this exception: its text has the signed address
        logger.warning("ffmpeg closed its output but kept running; killing it")
        self._kill()
        self._process.wait()

    def _read_errors(self) -> None:
        with self._process.stderr as errors:
            for line in error_lines(errors):
                with self._changed:
                    self._error_lines.append(line)


def open_deck(
    stream: Stream,
    *,
    start: float = 0.0,
    filter: str | None = None,
    normalize: bool = True,
    proxy: str | None = None,
) -> Deck:
    args = ffmpeg_args(
        stream.url,
        headers=stream.headers,
        start=start,
        filter=filter,
        normalize=normalize,
        proxy=proxy,
    )
    return Deck(args, start=start, speed=FILTERS[filter][2] if filter else 1.0)
