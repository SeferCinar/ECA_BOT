"""The owner's own audio files, in the folder `music` of the data folder."""

import asyncio
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

from eca_bot.core.redact import redact
from eca_bot.core.texts import fold
from eca_bot.model import Track

logger = logging.getLogger(__name__)

SUFFIXES = (".mp3", ".wav", ".ogg", ".m4a", ".flac")
KEY_PREFIX = "file:"
# Without an output file it only tells what it found, and ends with code 1. The image has no
# ffprobe.
PROBE = ["ffmpeg", "-nostdin", "-hide_banner", "-i"]
PROBE_SECONDS = 5.0
TEXT_LIMIT = 200

_DURATION = re.compile(r"  Duration: (\d+):(\d+):(\d+)")
_STREAM = re.compile(r"\s+Stream #.*?: (\w+)")
_TAG = re.compile(r"\s+(title|artist)\s*: (.*)", re.IGNORECASE)


class _About(NamedTuple):
    title: str  # empty if there is no tag, like the artist
    artist: str
    duration: int | None


class Library:
    """Finds files by the names that users type.

    Names from outside are only compared with those of the folder, and never become part of a
    path. The folder may be missing.
    """

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        # By name; the file and the time of its last change tell whether it is still true.
        self._known: dict[str, tuple[Path, int, Track]] = {}

    async def find(self, name: str) -> Track | None:
        """The file called `name`, with or without its ending. None also if it is no audio."""
        return await asyncio.to_thread(self._find, name)

    def path(self, track: Track) -> Path | None:
        """The file of a track that find() gave, perhaps long ago. Reads the folder, so not for
        the event loop."""
        name = track.key.removeprefix(KEY_PREFIX)
        if name == track.key or name not in self._names():
            return None
        return self._file(name)

    def load(self, track: Track) -> tuple[Path, Track] | None:
        """path(), and the details as they are now: the track can be from a time when the file was
        still being copied."""
        file = self.path(track)
        if file is None:
            return None
        return file, self._describe(track.key.removeprefix(KEY_PREFIX), file) or track

    def _find(self, name: str) -> Track | None:
        wanted = _comparable(name)
        if not wanted:
            return None
        names = sorted(self._names())
        full = [name for name in names if _comparable(name) == wanted]
        short = [name for name in names if _comparable(_stem(name)) == wanted]
        for hit in full + short:
            if (file := self._file(hit)) is not None:
                return self._describe(hit, file)
        return None

    def _names(self) -> list[str]:
        try:
            names = os.listdir(self._folder)
        except FileNotFoundError:
            return []
        except OSError as error:
            logger.warning("could not read the music folder: %s", error)
            return []
        return [name for name in names if os.path.splitext(name)[1].lower() in SUFFIXES]

    def _file(self, name: str) -> Path | None:
        """The file behind `name`, one of _names(). Not if it is a link that leaves the folder."""
        try:
            file = (self._folder / name).resolve()
            inside = file.is_relative_to(self._folder.resolve())
        except OSError as error:
            logger.warning("could not look at the music file %s: %s", name, error)
            return None
        return file if inside and file.is_file() else None

    def _describe(self, name: str, file: Path) -> Track | None:
        try:
            changed = file.stat().st_mtime_ns
            if name in self._known:
                known_file, known_change, track = self._known[name]
                if (known_file, known_change) == (file, changed):
                    return track
            about = _probe(file)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            logger.warning("could not read the music file %s: %s", name, redact(str(error)))
            return None
        title = about.title or _clean(_stem(name)) or name
        track = Track(KEY_PREFIX + name, title, about.artist, about.duration, source="file")
        self._known[name] = file, changed, track
        return track


def _probe(file: Path) -> _About:
    """Raises a ValueError if FFmpeg finds no audio in it."""
    done = subprocess.run(
        [*PROBE, str(file)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=PROBE_SECONDS,  # then it is killed
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    output = done.stderr.decode("utf-8", "replace")
    about = _parse(output)
    if about is None:
        last_line = output.strip().rpartition("\n")[2]
        raise ValueError(f"no audio found: {last_line}")
    return about


def _parse(output: str) -> _About | None:
    """What FFmpeg tells about a file. None if that has no audio.

    The tags are those of the file or, in Ogg files, of the audio stream. Chapters and the picture
    of the cover can have a title of their own.
    """
    tags: dict[str, str] = {}
    duration, has_audio, ours = None, False, False
    # Not splitlines(): FFmpeg indents what follows a line break in a tag, but no other separator.
    for line in output.split("\n"):
        if line.startswith("Input #0"):
            ours = True
        elif match := _DURATION.match(line):
            hours, minutes, seconds = map(int, match.groups())
            duration = hours * 3600 + minutes * 60 + seconds
        elif line.startswith("  Chapters:"):
            ours = False
        elif match := _STREAM.match(line):
            ours = match[1] == "Audio" and not has_audio
            has_audio = has_audio or ours
        elif ours and (match := _TAG.match(line)):
            tags.setdefault(match[1].lower(), _clean(match[2]))
    return _About(tags.get("title", ""), tags.get("artist", ""), duration) if has_audio else None


def _clean(text: str) -> str:
    return " ".join(text.split())[:TEXT_LIMIT]


def _stem(name: str) -> str:
    return os.path.splitext(name)[0]


def _comparable(name: str) -> str:
    return fold(" ".join(name.split()))
