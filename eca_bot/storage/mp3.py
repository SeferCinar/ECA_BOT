"""Turns the audio of a song into an MP3 file, with FFmpeg."""

import os
import re
import subprocess
import threading
from collections import deque
from pathlib import Path

from eca_bot.core.redact import redact
from eca_bot.model import Stream, Track
from eca_bot.player.audio import address_args, error_lines

# Whatever is playing must not suffer: low priority here, and one thread below.
ENCODER = ["ffmpeg"] if os.name == "nt" else ["nice", "-n", "10", "ffmpeg"]
_FLAGS = (
    subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0
)
MAX_SECONDS = 2 * 3600
BYTES_PER_SECOND = 40_000  # at most: 320 kbit/s

_ADDRESS = re.compile(r"\w+://\S+")
_NOT_TEXT = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
_NO_SPACE = ("no space left on device", "disk quota exceeded")
# What FFmpeg says when it could not read on, even if it then ends as if the song was over.
_READ_ERROR = re.compile(
    r"reconnect|ends prematurely|http error|server returned|i/o error|input/output error"
    r"|error during demuxing|corrupt input|connection|timed out|segment|\[(tls|tcp) @",
    re.IGNORECASE,
)


class EncodeError(Exception):
    """FFmpeg could not write the file; the text says why and is safe to log."""

    def __init__(self, message: str, *, disk_full: bool = False) -> None:
        super().__init__(message)
        self.disk_full = disk_full


class Stopped(Exception):
    """Somebody called stop()."""


class Encoder:
    """One FFmpeg process that writes one file.

    write() blocks until that is over, so it belongs in a thread. stop() ends it from any other.
    """

    def __init__(self) -> None:
        self._process: subprocess.Popen | None = None
        self._stopped = False
        self._lock = threading.Lock()  # so that stop() finds every process that was started

    def write(self, stream: Stream, file: Path) -> bool:
        """Was the stream read without trouble? If not, the end of the song can be missing.

        Raises an EncodeError or Stopped; what is in `file` then is of no use.
        """
        try:
            with self._lock:
                self.check()
                self._process = process = subprocess.Popen(
                    mp3_args(stream, file),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    creationflags=_FLAGS,
                )
        except (OSError, ValueError) as error:
            raise EncodeError(f"could not start ffmpeg: {type(error).__name__}") from error
        lines, smooth = deque(maxlen=20), True
        with process:  # reaps it
            try:
                for line in error_lines(process.stderr):
                    lines.append(line)
                    smooth = smooth and not _READ_ERROR.search(line)
            except BaseException:
                process.kill()
                raise
        self.check()
        if process.returncode:
            text = _ADDRESS.sub("<address>", "\n".join(lines))
            full = any(needle in text.lower() for needle in _NO_SPACE)
            raise EncodeError(
                text or f"ffmpeg exited with code {process.returncode}", disk_full=full
            )
        return smooth

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            if self._process is not None:
                self._process.kill()  # does nothing if it was reaped

    def check(self) -> None:
        if self._stopped:
            raise Stopped


def mp3_args(stream: Stream, file: Path) -> list[str]:
    track = stream.track
    return [
        *ENCODER,
        *("-nostdin", "-hide_banner", "-loglevel", "warning", "-y"),
        *address_args(stream.url, stream.headers),
        *("-threads", "1", "-i", stream.url, "-vn"),
        # Only our own tags: those of the source can have its address.
        *("-map_metadata", "-1", "-map_chapters", "-1"),
        *("-metadata", f"title={title_of(track)}"),
        *("-metadata", f"artist={plain(track.artist)}"),
        *("-c:a", "libmp3lame", "-q:a", "2", "-threads", "1"),
        # A stream that does not end where its details say must not fill the disk.
        *("-t", str(MAX_SECONDS)),
        *("-f", "mp3", str(file)),
    ]


def title_of(track: Track) -> str:
    """A song without a title can be called like its address, which can have secrets in it."""
    return plain(redact(track.title) if "://" in track.title else track.title)


def plain(text: str) -> str:
    """One line without control characters, which neither FFmpeg nor file names can take."""
    return " ".join(_NOT_TEXT.sub(" ", text).split())
