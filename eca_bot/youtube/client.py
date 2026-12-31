"""All YouTube work, done in a supervised child process (worker.py).

A stuck or crashed extraction costs one process restart and can never stop the bot.
"""

import asyncio
import heapq
import json
import logging
import os
import signal
import subprocess
import sys
import time
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import asdict, dataclass, field
from itertools import count
from pathlib import Path
from typing import NamedTuple

from eca_bot.core.events import EventBus
from eca_bot.core.redact import redact
from eca_bot.model import Job, Priority, Stream, Track
from eca_bot.youtube.errors import ACCESS_PROBLEMS, YouTubeError, classify

logger = logging.getLogger(__name__)

WORKER = [sys.executable, "-m", "eca_bot.youtube.worker"]
LINE_LIMIT = 16 * 1024 * 1024  # a list of 500 songs is one line, far over asyncio's 64 KB
EXIT_GRACE = 0.5  # seconds to wait for the exit code and the last error lines
TEXT_LIMIT = 500
AUTH_PROBLEM_INTERVAL = 600.0

_AUTH_TEXTS = {
    "cookies": "YouTube çerezleri geçersiz, yenilenmeleri gerekiyor.",
    "bot_check": "YouTube bot doğrulaması istiyor, oturumun yenilenmesi gerekiyor.",
}

# How the log calls each job.
JOB_NAMES = {
    "resolve": "Şarkı bilgisi",
    "search": "Arama",
    "collection": "Liste",
    "home": "Keşfet sayfası",
    "find": "Keşfet'te arama",
    "lyrics": "Sözler aranıyor",
    "related": "Benzer şarkılar",
    "check": "Erişim denemesi",
}


class Access(NamedTuple):
    """What a check found out."""

    problem: str | None  # one of ACCESS_PROBLEMS
    login: bool  # the cookies are those of a YouTube account


@dataclass(frozen=True, slots=True)
class Card:
    """Something to choose on YouTube Music."""

    kind: str  # "song", "album" or "playlist"
    ref: str  # for collection(), or the key of the song
    title: str
    subtitle: str
    thumbnail: str
    track: Track | None  # of a song


@dataclass(frozen=True, slots=True)
class Section:
    """A row of the home page."""

    title: str
    cards: list[Card]


@dataclass(frozen=True, slots=True)
class Lyrics:
    text: str
    source: str  # who has collected them; can be empty


@dataclass(eq=False, slots=True)
class _Call:
    id: int
    name: str
    args: dict
    priority: Priority
    op: str | None
    future: asyncio.Future
    key: str | None = None  # callers that ask for the same key share the job
    callers: int = 0  # those still waiting; with none left it is abandoned
    started: float | None = None  # when it was first sent
    retried: bool = False
    timer: asyncio.TimerHandle | None = None

    def __lt__(self, other: _Call) -> bool:
        return (self.priority, self.id) < (other.priority, other.id)

    @property
    def title(self) -> str:
        """What the log calls it."""
        return JOB_NAMES.get(self.name, self.name)

    @property
    def asks_youtube(self) -> bool:
        """Songs can also be from other sites."""
        return self.key is None or self.key.startswith("yt:")

    @property
    def seconds(self) -> float:
        return 0.0 if self.started is None else round(max(0.0, time.time() - self.started), 2)


@dataclass(eq=False, slots=True)
class _Worker:
    process: asyncio.subprocess.Process
    generation: int  # older than that of the client: it only finishes its jobs
    ended: bool = False  # closed its output, takes no more jobs
    error_lines: deque[str] = field(default_factory=lambda: deque(maxlen=20))
    killed: bool = False

    def kill(self) -> None:
        """Kill the worker and, on POSIX, everything it started."""
        if self.killed:
            return  # by now its process id could belong to someone else
        self.killed = True
        try:
            if os.name == "posix":
                # The worker leads a group of its own, which can outlive it: a crash leaves
                # deno running.
                os.killpg(self.process.pid, signal.SIGKILL)
            elif self.process.returncode is None:
                self.process.kill()
        except ProcessLookupError, PermissionError:
            pass  # already gone

    async def read_errors(self) -> None:
        while True:
            try:
                line = await self.process.stderr.readline()
            except ValueError:
                continue  # an endless line; dropped
            if not line:
                return
            if text := redact(line.decode("utf-8", "replace").strip()):
                self.error_lines.append(text[:500])
                logger.info("worker: %s", text)

    async def finish(self, errors: asyncio.Task) -> None:
        """Reap a process that closed its output, with whatever it left running."""
        deadline = time.monotonic() + EXIT_GRACE
        # Not process.wait(): that also waits for the pipes, which its programs can hold open.
        while self.process.returncode is None and time.monotonic() < deadline:
            await asyncio.sleep(0.005)
        self.kill()
        exited = asyncio.create_task(self.process.wait())
        _, pending = await asyncio.wait({exited, errors}, timeout=EXIT_GRACE)
        for task in pending:
            task.cancel()


class YouTube:
    """Runs jobs in the worker, at most `slots` at once, the most urgent first.

    Of the jobs that no song or /play waits for only one runs at a time, so that a slot is free
    when a song has to play.

    Belongs to one event loop. State changes only in synchronous methods.
    """

    def __init__(
        self,
        bus: EventBus,
        *,
        cookies: Path | None = None,
        pot_url: str | None = None,
        proxy: str | None = None,
        command: list[str] | None = None,
        timeout: float = 45.0,
        idle: float = 600.0,
        slots: int = 2,
    ) -> None:
        self._bus = bus
        self._command = command or WORKER
        self._settings = {
            "ECA_YOUTUBE_COOKIES": str(cookies or ""),
            "ECA_YOUTUBE_POT_URL": pot_url or "",
            "ECA_YOUTUBE_PROXY": proxy or "",
            # yt-dlp's switch. The PO token plugin is the only one, and without an address it
            # would look for a provider on this machine.
            "YTDLP_NO_PLUGINS": "" if pot_url else "1",
        }
        self._timeout = timeout
        self._idle = idle
        self._slots = slots
        self._ids = count(1)
        self._queue: list[_Call] = []  # heap
        self._running: dict[int, _Call] = {}
        self._worker: _Worker | None = None
        self._generation = 0
        self._starting = False
        self._closed = False
        self._idle_timer: asyncio.TimerHandle | None = None
        self._tasks: set[asyncio.Task] = set()
        self._auth_problems: dict[str, float] = {}  # reason -> when it was last reported

    @property
    def jobs(self) -> list[Job]:
        """The jobs running right now."""
        return [Job(call.name, call.started, call.op) for call in self._running.values()]

    async def resolve(
        self, track: Track, priority: Priority = Priority.NOW, op: str | None = None
    ) -> Stream:
        """Calls for the same track at the same time share one job, with the `op` of the first."""

        def convert(answer: dict) -> Stream:
            return Stream(
                url=answer["url"],
                headers=answer["headers"],
                track=Track(**answer["track"]),
                expires_at=answer["expires_at"],
            )

        args = {"track": asdict(track)}
        return await self._run("resolve", args, convert, priority, op, key=track.key)

    def hurry(self, track: Track) -> None:
        """This song has to play now: raise its unfinished resolve() job, if there is one."""
        call = self._find(track.key)
        if call is not None and call.priority > Priority.NOW:
            self._raise_priority(call, Priority.NOW)
            self._pump()

    async def search(self, query: str, limit: int = 5) -> list[Track]:
        return await self._run("search", {"query": query, "limit": limit}, _tracks)

    async def collection(
        self, ref: str, limit: int = 500, priority: Priority = Priority.USER
    ) -> tuple[str, list[Track]]:
        """Title and songs of a playlist, album or mix."""

        def convert(answer: dict) -> tuple[str, list[Track]]:
            return answer["title"], _tracks(answer)

        return await self._run("collection", {"ref": ref, "limit": limit}, convert, priority)

    async def home(self) -> list[Section]:
        """The home page of YouTube Music."""

        def convert(answer: dict) -> list[Section]:
            return [Section(row["title"], _cards(row)) for row in answer["sections"]]

        return await self._run("home", {}, convert, Priority.BROWSE)

    async def find(self, query: str, kind: str, limit: int = 20) -> list[Card]:
        """Search YouTube Music for "songs", "albums" or "playlists"."""
        args = {"query": query, "kind": kind, "limit": limit}
        return await self._run("find", args, _cards, Priority.BROWSE)

    async def lyrics(self, video_id: str) -> Lyrics | None:
        """None: YouTube Music has none for this song."""

        def convert(answer: dict) -> Lyrics | None:
            return Lyrics(answer["text"], answer["source"]) if answer["text"] else None

        return await self._run("lyrics", {"video_id": video_id}, convert, Priority.BROWSE)

    async def related(
        self, video_id: str, limit: int = 25, priority: Priority = Priority.PREFETCH
    ) -> list[Track]:
        args = {"video_id": video_id, "limit": limit}
        return await self._run("related", args, _tracks, priority)

    def hurry_related(self, video_id: str) -> None:
        """Nothing plays until related() has found something: raise its unfinished jobs."""
        for call in (*self._running.values(), *self._queue):
            if call.name == "related" and call.args["video_id"] == video_id:
                if call.priority > Priority.USER:
                    self._raise_priority(call, Priority.USER)
        self._pump()

    async def check(self) -> Access:
        """Is anything wrong with our access to YouTube? Raises a YouTubeError if that could not be
        found out."""

        def convert(answer: dict) -> Access:
            access = Access(answer["problem"], bool(answer["login"]))
            if access.problem is not None and access.problem not in ACCESS_PROBLEMS:
                raise TypeError("no known problem")
            return access

        return await self._run("check", {}, convert, Priority.BACKGROUND)

    def renew(self) -> None:
        """Have a new process, which reads the cookie file again, do all jobs from now on.

        Those that are running finish in the old one, and the others wait for that.
        """
        self._generation += 1
        self._pump()

    async def close(self) -> None:
        """End the process; callers still waiting get a YouTubeError."""
        self._closed = True
        waiting = [*self._running.values(), *self._queue]
        self._running.clear()
        self._queue.clear()
        for call in waiting:
            self._fail(call, YouTubeError("other", "the YouTube worker was closed"))
        self._stop_worker()
        self._update_idle_timer()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    # --- Jobs ---

    async def _run[T](
        self,
        name: str,
        args: dict,
        convert: Callable[[dict], T],
        priority: Priority = Priority.USER,
        op: str | None = None,
        key: str | None = None,
    ) -> T:
        if self._closed:
            raise YouTubeError("other", "the YouTube worker is closed")
        call = self._find(key) if key is not None else None
        if call is None:
            future = asyncio.get_running_loop().create_future()
            call = _Call(next(self._ids), name, args, priority, op, future, key)
            heapq.heappush(self._queue, call)
        elif priority < call.priority:
            self._raise_priority(call, priority)
        call.callers += 1
        self._pump()
        try:
            # Awaiting the future itself would let one cancelled caller cancel it for all.
            await asyncio.wait([call.future])
        except asyncio.CancelledError:
            call.callers -= 1
            # A job that was already sent keeps its slot: the worker is still busy with it.
            if not call.callers and call in self._queue:
                self._queue.remove(call)
                heapq.heapify(self._queue)
                self._update_idle_timer()
                if call.started is not None:  # it was waiting for its second try
                    self._fail(call, YouTubeError("other", "cancelled by the caller"))
            raise
        answer = call.future.result()
        try:
            return convert(answer)
        except (AttributeError, KeyError, TypeError) as error:
            raise YouTubeError("other", f"unexpected answer from the worker: {error!r}") from error

    def _find(self, key: str) -> _Call | None:
        """The unfinished job for `key`. An abandoned one can be taken up again."""
        calls = (*self._running.values(), *self._queue)
        return next((call for call in calls if call.key == key), None)

    def _raise_priority(self, call: _Call, priority: Priority) -> None:
        call.priority = priority  # of a job already sent too: a restart may queue it again
        if call in self._queue:
            call.id = next(self._ids)  # its place among equals is that of a new job
            heapq.heapify(self._queue)

    def _pump(self) -> None:
        """Send waiting jobs as far as there is room, starting the worker if needed."""
        if self._closed:
            return
        outdated = self._worker is not None and self._worker.generation != self._generation
        if outdated and not self._running:
            self._stop_worker()
        if self._worker is None:
            if self._queue and not self._starting:
                self._starting = True
                self._spawn(self._start_worker())
        elif not self._worker.ended and not outdated:
            while self._queue and self._has_room_for(self._queue[0]):
                self._send(heapq.heappop(self._queue))
        self._update_idle_timer()

    def _has_room_for(self, call: _Call) -> bool:
        """If there is none for the most urgent job, there is none for the others."""
        if len(self._running) >= self._slots:
            return False
        return call.priority <= Priority.USER or all(
            other.priority <= Priority.USER for other in self._running.values()
        )

    def _send(self, call: _Call) -> None:
        args = call.args
        if call.name == "resolve":
            args = args | {"hurry": call.priority is Priority.NOW}
        request = {"id": call.id, "op": call.name, "args": args}
        self._worker.process.stdin.write(json.dumps(request).encode() + b"\n")
        call.timer = asyncio.get_running_loop().call_later(self._timeout, self._time_out, call)
        self._running[call.id] = call
        if call.started is None:
            call.started = time.time()
            self._bus.emit(
                "youtube_job_started",
                f"YouTube işi başladı: {call.title}",
                op=call.op,
                name=call.name,
            )

    def _receive(self, worker: _Worker, line: bytes) -> None:
        if worker is not self._worker:
            return  # already replaced
        try:
            answer = json.loads(line)
            if "ok" not in answer and "error" not in answer:
                raise ValueError("neither ok nor error")
            call = self._running.pop(answer["id"])
        except (ValueError, TypeError, KeyError) as error:
            logger.warning("ignoring worker output (%s)", type(error).__name__)
            return

        warnings = answer.get("warnings") or []
        if not isinstance(warnings, list) or not all(isinstance(w, str) for w in warnings):
            # The job is no longer in _running, so it must be settled here or never.
            self._fail(call, YouTubeError("other", "unexpected answer from the worker: warnings"))
            self._pump()
            return
        for warning in warnings:
            logger.info("yt-dlp warning: %s", warning)
        bad_cookies = any(classify(warning) == "cookies" for warning in warnings)
        if bad_cookies and call.name != "check":  # whose answer has it
            self._report_auth_problem("cookies", call.op)

        if "error" in answer:
            message = _clean(str(answer["error"]))
            kind = classify(message)
            if kind == "bot_check" and bad_cookies:
                kind = "cookies"  # the reason behind it
            if kind in _AUTH_TEXTS and call.asks_youtube:
                self._report_auth_problem(kind, call.op)
            self._fail(call, YouTubeError(kind, message))
        else:
            call.timer.cancel()
            self._bus.emit(
                "youtube_job_finished",
                f"YouTube işi bitti: {call.title} ({call.seconds:.1f} sn)",
                op=call.op,
                name=call.name,
                seconds=call.seconds,
                youtube=call.asks_youtube,
            )
            if not call.future.done():
                call.future.set_result(answer["ok"])
        self._pump()

    def _fail(self, call: _Call, error: YouTubeError) -> None:
        if call.timer is not None:
            call.timer.cancel()
        self._bus.emit(
            "youtube_job_failed",
            _clean(f"YouTube işi başarısız: {call.title}: {error.message}"),
            level="warning",
            op=call.op,
            name=call.name,
            seconds=call.seconds,
            youtube=call.asks_youtube,
            song=call.key if call.asks_youtube else None,  # several jobs can be for one
            kind=error.kind,
        )
        if not call.future.done():
            call.future.set_exception(error)
            call.future.exception()  # there may be no caller left to look

    def _time_out(self, call: _Call) -> None:
        del self._running[call.id]
        reason = f"no answer within {self._timeout:g} s"
        self._fail(call, YouTubeError("timeout", reason))
        self._replace_worker(
            "timeout", "YouTube işçisi yanıt vermedi, yeniden başlatılıyor.", reason
        )

    def _report_auth_problem(self, reason: str, op: str | None) -> None:
        now = time.monotonic()
        last = self._auth_problems.get(reason)
        if last is not None and now - last < AUTH_PROBLEM_INTERVAL:
            return
        self._auth_problems[reason] = now
        self._bus.emit(
            "youtube_auth_problem", _AUTH_TEXTS[reason], level="warning", op=op, reason=reason
        )

    # --- Process ---

    async def _start_worker(self) -> None:
        generation = self._generation
        env = {name: value for name, value in os.environ.items() if name != "DISCORD_TOKEN"}
        try:
            process = await asyncio.create_subprocess_exec(
                *self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                limit=LINE_LIMIT,
                env=env | self._settings | {"PYTHONUTF8": "1"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                start_new_session=os.name == "posix",
            )
        except Exception as error:  # whatever it is, nobody may wait forever
            self._starting = False
            waiting, self._queue = self._queue, []
            reason = _clean(f"could not start the worker: {error}")
            logger.warning("%s", reason)
            for call in waiting:
                self._fail(call, YouTubeError("other", reason))
            return
        self._starting = False
        worker = _Worker(process, generation)
        if self._closed:
            worker.kill()
        else:
            self._worker = worker
            self._pump()
        await self._listen(worker)

    async def _listen(self, worker: _Worker) -> None:
        errors = asyncio.create_task(worker.read_errors())
        while True:
            try:
                line = await worker.process.stdout.readline()
            except ValueError:
                logger.warning("ignoring an endless line from the worker")
                continue
            if not line:
                break
            self._receive(worker, line)
        worker.ended = True
        await worker.finish(errors)
        if worker is self._worker:
            reason = f"the worker ended with code {worker.process.returncode}"
            if worker.error_lines:
                reason += ": " + " | ".join(worker.error_lines)[-400:]
            logger.warning("%s", reason)
            self._replace_worker(
                "crash", "YouTube işçisi beklenmedik şekilde kapandı, yeniden başlatılıyor.", reason
            )

    def _replace_worker(self, reason: str, message: str, details: str) -> None:
        """Drop the worker. Its other jobs get one more try in the next one."""
        self._stop_worker()
        interrupted = [*self._running.values()]
        self._running.clear()
        self._bus.emit("worker_restarted", message, level="warning", reason=reason)
        for call in interrupted:
            call.timer.cancel()
            if call.retried or not call.callers:
                self._fail(call, YouTubeError("other", details))
            else:
                call.retried = True
                heapq.heappush(self._queue, call)
        self._pump()

    def _stop_worker(self) -> None:
        if self._worker is not None:
            self._worker.kill()
            self._worker = None

    def _update_idle_timer(self) -> None:
        idle = self._worker is not None and not self._queue and not self._running
        if idle and self._idle_timer is None:
            loop = asyncio.get_running_loop()
            self._idle_timer = loop.call_later(self._idle, self._stop_idle_worker)
        elif not idle and self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    def _stop_idle_worker(self) -> None:
        self._idle_timer = None
        self._stop_worker()

    def _spawn(self, work: Coroutine) -> None:
        def done(task: asyncio.Task) -> None:
            self._tasks.discard(task)
            if not task.cancelled() and (error := task.exception()):
                logger.error("youtube client task failed", exc_info=error)

        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(done)


def _clean(text: str) -> str:
    return redact(text)[:TEXT_LIMIT]


def _tracks(answer: dict) -> list[Track]:
    return [Track(**item) for item in answer["tracks"]]


def _cards(answer: dict) -> list[Card]:
    return [
        _song_card(**item) if "track" in item else Card(**item, track=None)
        for item in answer["cards"]
    ]


def _song_card(kind: str, track: dict) -> Card:
    song = Track(**track)
    return Card(kind, song.key, song.title, song.artist, song.thumbnail, song)
