"""The owner's own audio files, in the folder `music` of the data folder."""

import asyncio
import errno
import logging
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from typing import NamedTuple
from uuid import uuid4

from eca_bot.core.errors import UserError
from eca_bot.core.plain import storable
from eca_bot.core.redact import redact
from eca_bot.core.texts import fold
from eca_bot.model import Stream, Track
from eca_bot.storage.mp3 import (
    BYTES_PER_SECOND,
    MAX_SECONDS,
    EncodeError,
    Encoder,
    Stopped,
    plain,
    title_of,
)

logger = logging.getLogger(__name__)

SUFFIXES = (".mp3", ".wav", ".ogg", ".m4a", ".flac")
KEY_PREFIX = "file:"
# Without an output file it only tells what it found, and ends with code 1. The image has no
# ffprobe.
PROBE = ["ffmpeg", "-nostdin", "-hide_banner", "-i"]
PROBE_SECONDS = 5.0
TEXT_LIMIT = 200

SAVE_SECONDS = 600.0
# How many seconds of a song may be missing. The length that YouTube gives can be wrong, but once
# FFmpeg had trouble with the connection, that is the likelier reason.
MISSING_SECONDS = 10
MISSING_AFTER_TROUBLE = 2
FREE_BYTES = 1024**3  # that have to be left on the disk
NAME_LIMIT = 150  # characters, with the ending
NAME_BYTES = 255 - len(".part")  # what file systems take

_THERE = "📁 Bu şarkı zaten kütüphanede."
_NO_LENGTH = "📡 Süresi bilinmiyor (canlı yayın olabilir), böyle şarkılar kaydedilemez."
_TOO_LONG = "⏱️ 2 saatten uzun şarkılar kaydedilemez."
_DISK_FULL = "💽 Sunucunun diskinde yeterli boş yer yok."
_NOT_WRITTEN = "📁 Müzik klasörüne yazılamadı."
_NO_AUDIO = "🔇 Şarkının sesi alınamadı."
_CUT_OFF = "🔇 Şarkının sesi yarıda kesildi."
_TOOK_TOO_LONG = f"⏱️ {SAVE_SECONDS / 60:.0f} dakikada bitmedi, yarıda bırakıldı."

# What is being saved. Not named after the song: the owner may have files like "x.mp3.part".
_PART = "eca-bot-{}.mp3.part"
_IS_PART = re.compile(r"eca-bot-[0-9a-f]{32}\.mp3\.part")
_NOT_IN_NAMES = re.compile(r'[<>:"/\\|?*]')
# For Windows these are devices, with any ending.
_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{port}{number}" for port in ("COM", "LPT") for number in "123456789¹²³"
}
_DURATION = re.compile(r"  Duration: (\d+):(\d+):(\d+)")
_STREAM = re.compile(r"\s+Stream #.*?: (\w+)")
_TAG = re.compile(r"\s+(title|artist)\s*: (.*)", re.IGNORECASE)


class _About(NamedTuple):
    title: str  # empty if there is no tag, like the artist
    artist: str
    duration: int | None


class Library:
    """Finds files by the names that users type, and saves songs as new ones.

    Names from outside are only compared with those of the folder. The one name that becomes part
    of a path is that of a new file, see _file_name(). The folder may be missing. But if it cannot
    be read, looking for a file raises an OSError: nobody may take that for a file that is gone.
    """

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        # By name; the file and the time of its last change tell whether it is still true.
        self._known: dict[str, tuple[Path, int, Track]] = {}

    async def find(self, name: str) -> Track | None:
        """The file called `name`, with or without its ending. None also if it is no audio."""
        return await asyncio.to_thread(self._find, name)

    async def names(self, query: str = "") -> list[str]:
        """The names of the files that have every word of `query`, sorted. No file is opened, so
        it is not known whether they are audio. Without names that cannot be stored: a list would
        keep another one, which finds nothing."""
        return await asyncio.to_thread(self._names_with, fold(query).split())

    def path(self, track: Track) -> Path | None:
        """The file of a track that find() gave, perhaps long ago. Reads the folder, so not for
        the event loop."""
        return self.paths([track]).get(track.key)

    def paths(self, tracks: list[Track]) -> dict[str, Path]:
        """path() of each track that has one, by its key, after a single look at the folder."""
        keys = {track.key for track in tracks if track.key.startswith(KEY_PREFIX)}
        names = set(self._names()) if keys else set()
        found = {}
        for key in keys:
            name = key.removeprefix(KEY_PREFIX)
            if name in names and (file := self._file(name)) is not None:
                found[key] = file
        return found

    def load(self, track: Track) -> tuple[Path, Track] | None:
        """path(), and the details as they are now: the track can be from a time when the file was
        still being copied."""
        file = self.path(track)
        if file is None:
            return None
        return file, self._describe(track.key.removeprefix(KEY_PREFIX), file) or track

    # --- Saving ---

    async def check(self, track: Track) -> None:
        """Raise the UserError of save() if it is certain without the address of `track`."""
        await asyncio.to_thread(self._check, track)

    async def save(self, stream: Stream) -> Track:
        """Write the song into the folder, as MP3, and give it the way find() will.

        Raises a UserError that says why not. Takes the place of no file, and leaves none that is
        not whole, also if this is cancelled.
        """
        encoder = Encoder()
        work = asyncio.create_task(asyncio.to_thread(self._save, stream, encoder))
        work.add_done_callback(lambda work: work.cancelled() or work.exception())  # it was seen
        try:
            await asyncio.wait({work}, timeout=SAVE_SECONDS)
        finally:
            encoder.stop()
            await asyncio.wait({work})  # soon over; the thread cleans up even if nobody waits
        return work.result()

    def remove_leftovers(self) -> None:
        """Remove what a killed process was saving. Only while nothing is being saved."""
        try:
            names = names_in(self._folder)
        except OSError as error:
            logger.warning("could not read the music folder: %s", error)
            return
        for name in names:
            file = self._folder / name
            if _IS_PART.fullmatch(name) and file.is_file() and not file.is_symlink():
                _remove(file)

    def _check(self, track: Track) -> str:
        """Gives the name for the file. An unknown length is not yet a reason."""
        if track.key.startswith(KEY_PREFIX):
            raise UserError(_THERE)
        length = track.duration or 0
        if length > MAX_SECONDS:
            raise UserError(_TOO_LONG)
        name = _file_name(track)
        try:
            self._require_new(name)
            self._folder.mkdir(exist_ok=True)
            free = shutil.disk_usage(self._folder).free
        except OSError as error:
            raise _explained(error) from error
        if free - length * BYTES_PER_SECOND < FREE_BYTES:
            raise UserError(_DISK_FULL)
        return name

    def _require_new(self, name: str) -> None:
        wanted = _comparable(_stem(name))
        if any(_comparable(_stem(there)) == wanted for there in self._names()):
            raise UserError(_THERE)

    def _save(self, stream: Stream, encoder: Encoder) -> Track:
        track = stream.track
        if track.duration is None:
            raise UserError(_NO_LENGTH)
        name = self._check(track)
        part = self._folder / _PART.format(uuid4().hex)
        try:
            part.touch(exist_ok=False)  # FFmpeg would not tell apart what it cannot write or read
            smooth = encoder.write(stream, part)
            about = _probe(part)
            missing = _missing_seconds(track.duration) if smooth else MISSING_AFTER_TROUBLE
            if about.duration is None or track.duration - about.duration > missing:
                logger.warning("a saved song has only %s of %s s", about.duration, track.duration)
                raise UserError(_CUT_OFF)
            encoder.check()
            self._publish(part, name)
        except Stopped:
            raise UserError(_TOOK_TOO_LONG) from None
        except (EncodeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            raise _explained(error) from error
        finally:
            _remove(part)
        return _track(name, about)

    def _publish(self, part: Path, name: str) -> None:
        """Give the finished file its name, unless there is one like that by now."""
        self._require_new(name)
        file = self._folder / name
        try:
            file.touch(exist_ok=False)  # takes the name; a rename alone could overwrite a file
        except FileExistsError:
            raise UserError(_THERE) from None
        try:
            os.replace(part, file)
        except OSError:
            _remove(file)
            raise

    # --- Looking ---

    def _find(self, name: str) -> Track | None:
        names = sorted(self._names())
        # Saved songs have "_" for what file names cannot have.
        for typed in dict.fromkeys((name, _NOT_IN_NAMES.sub("_", name))):
            wanted = _comparable(typed)
            if not wanted:
                continue
            full = [name for name in names if _comparable(name) == wanted]
            short = [name for name in names if _comparable(_stem(name)) == wanted]
            for hit in full + short:
                try:
                    file = self._file(hit)
                except OSError as error:
                    logger.warning("could not look at the music file %s: %s", hit, error)
                    continue
                if file is not None:
                    return self._describe(hit, file)
        return None

    def _names_with(self, words: list[str]) -> list[str]:
        names = sorted((fold(name), name) for name in self._names() if storable(name) == name)
        return [name for folded, name in names if all(word in folded for word in words)]

    def _names(self) -> list[str]:
        names = names_in(self._folder)
        return [name for name in names if os.path.splitext(name)[1].lower() in SUFFIXES]

    def _file(self, name: str) -> Path | None:
        """The file behind `name`, one of _names(). Not if it is a link that leaves the folder."""
        file = (self._folder / name).resolve()
        if not file.is_relative_to(self._folder.resolve()):
            return None
        try:
            mode = file.stat().st_mode  # is_file() would hide an error
        except FileNotFoundError:
            return None
        return file if stat.S_ISREG(mode) else None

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
        track = _track(name, about)
        self._known[name] = file, changed, track
        return track


def names_in(folder: Path) -> list[str]:
    """What is in there: nothing if there is no such folder. Raises an OSError if it cannot be
    read, as what is in it is then not known. (glob() would find nothing.)"""
    try:
        return os.listdir(folder)
    except FileNotFoundError:
        return []


def name_of(track: Track) -> str:
    """What finds a file of the library: its name without the ending."""
    return _stem(track.key.removeprefix(KEY_PREFIX))


def _missing_seconds(length: int) -> int:
    return min(MISSING_SECONDS, max(MISSING_AFTER_TROUBLE, length // 10))


def _track(name: str, about: _About) -> Track:
    title = about.title or _clean(_stem(name)) or name
    return Track(KEY_PREFIX + name, title, about.artist, about.duration, source="file")


def _file_name(track: Track) -> str:
    """A name for the song that Linux and Windows both take, without anything of a path."""
    artist, title = _for_name(track.artist), _for_name(title_of(track))
    if not any(map(str.isalnum, title)):  # "???" and "***" would have the same name
        title = _for_name(redact(track.key))
    stem = f"{artist} - {title}" if artist else title
    if stem.partition(".")[0].rstrip().upper() in _DEVICES:
        stem = f"_{stem}"
    stem = stem[: NAME_LIMIT - len(".mp3")]
    stem = stem.encode()[: NAME_BYTES - len(".mp3")].decode(errors="ignore")
    return stem.rstrip(" .") + ".mp3"


def _for_name(text: str) -> str:
    return _NOT_IN_NAMES.sub("_", plain(text)).strip(" .")


def _explained(error: Exception) -> UserError:
    """The reason for the user; the log gets the details."""
    full = isinstance(error, EncodeError) and error.disk_full
    if isinstance(error, OSError):
        full = error.errno in (errno.ENOSPC, errno.EDQUOT)
    logger.warning("could not save a song: %s", redact(str(error)))
    if full:
        return UserError(_DISK_FULL)
    return UserError(_NOT_WRITTEN if isinstance(error, OSError) else _NO_AUDIO)


def _remove(file: Path) -> None:
    try:
        file.unlink(missing_ok=True)
    except OSError as error:
        logger.warning("could not remove %s: %s", file.name, error)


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
