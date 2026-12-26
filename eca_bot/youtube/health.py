"""Watches over our access to YouTube: finds out what is wrong, tells it, and has a new cookie
file used."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from eca_bot.core.events import Event, EventBus
from eca_bot.storage.meta import Meta
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.errors import ACCESS_PROBLEMS, YouTubeError
from eca_bot.youtube.worker import clean_cookies

logger = logging.getLogger(__name__)

LOOK_SECONDS = 60.0  # between two looks at the cookie file, and at whether a check is due
# How long after the last check the next one is due.
CHECK_INTERVAL = 24 * 3600.0
PROBLEM_INTERVAL = 6 * 3600.0  # while there is a problem, or a cookie file nobody has tried
SUSPICION_INTERVAL = 600.0
FIRST_CHECK = 300.0  # seconds after the very first start
ALERT_INTERVAL = 24 * 3600.0  # between two alerts about the same problem
BLOCKED_JOBS = 3  # so many in a row are suspicious
KEY = "youtube_health"

# What is in the place of the cookie file.
_USABLE, _USELESS, _MISSING = "usable", "useless", "missing"

_UPLOAD = (
    "Yeni `cookies.txt` dosyasını Coolify'da Files → data klasörüne yükle, "
    "iki dakika içinde kendim kullanırım."
)
_ALERTS = {
    "cookies": f"🍪 YouTube çerezleri geçersiz. {_UPLOAD}",
    "bot_check": f"🤖 YouTube bot doğrulaması istiyor, şarkılar açılmayabilir. {_UPLOAD}",
    "blocked": (
        "🚫 YouTube istekleri engelliyor, şarkılar açılmayabilir. Düzelince haber veririm. "
        "Uzun sürerse Coolify'da Files → data klasörüne yeni bir `cookies.txt` yüklemeyi dene."
    ),
}
_BOT_CHECK_WITHOUT_COOKIES = (
    "🤖 YouTube bot doğrulaması istiyor ve kullanabileceğim çerez yok, şarkılar açılmayabilir. "
    "Coolify'da Files → data klasörüne bir `cookies.txt` yükle, iki dakika içinde kendim "
    "kullanırım."
)
_RECOVERED = "✅ YouTube sorunu çözüldü."

# What came of a new cookie file, by the problem that was found.
_NEW_FILE = {
    None: "🍪 Yeni çerez dosyası çalışıyor.",
    "cookies": f"🍪 Yeni çerez dosyası çalışmıyor: YouTube bu çerezleri de geçersiz sayıyor. "
    f"{_UPLOAD}",
    "bot_check": f"🍪 Yeni çerez dosyası çalışmıyor: YouTube bot doğrulaması istiyor. {_UPLOAD}",
    "blocked": "🍪 Yeni çerez dosyasını kullanıyorum ama YouTube şu an istekleri engelliyor. "
    "Düzelince haber veririm.",
}
_NOT_CHECKED = (
    "🍪 Yeni çerez dosyasını kullanıyorum ama çalışıp çalışmadığını deneyemedim, "
    "6 saat içinde yine denerim."
)
_WITHOUT_COOKIES = {
    _USELESS: "🍪 Yeni `cookies.txt` dosyasında geçerli satır yok, YouTube'u çerezsiz "
    "kullanıyorum. Çerezleri Netscape biçiminde dışa aktarıp dosyayı Coolify'da Files → data "
    "klasörüne yeniden yükle.",
    _MISSING: "🍪 `cookies.txt` dosyası silinmiş, YouTube'u çerezsiz kullanıyorum.",
}
_TROUBLE_WITHOUT_COOKIES = {
    "bot_check": " YouTube bot doğrulaması istiyor, şarkılar açılmayabilir.",
    "blocked": " YouTube şu an istekleri engelliyor, şarkılar açılmayabilir.",
}

_Stamp = tuple[int, int] | None  # size and modification time; None: there is no file


@dataclass(slots=True)
class _State:
    """What a restart must not forget. All times are wall-clock times."""

    checked: float  # when the last check began
    file: _Stamp  # the cookie file that was used last
    untested: bool = False  # nobody knows yet whether that file works
    problem: str | None = None
    since: float | None = None
    alerts: dict[str, float] = field(default_factory=dict)  # when each problem was told last


class Health:
    """Checks our access to YouTube once a day, and when something else looks like a problem.

    Every check is a request to YouTube, so there are few. Emits "youtube_alert",
    "youtube_recovered" and "cookies_changed".
    """

    def __init__(
        self,
        youtube: YouTube,
        bus: EventBus,
        meta: Meta,
        cookies: Path,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._youtube = youtube
        self._bus = bus
        self._meta = meta
        self._cookies = cookies
        self._clock = clock
        self._state: _State | None = None  # not loaded yet
        self._unsaved = False
        self._seen: _Stamp | str = "not looked at yet"  # the cookie file at the last look
        self._suspicious = False
        self._blocked = 0  # resolve jobs in a row
        self._failing: set[str] = set()  # steps that failed the last time
        bus.subscribe(self._on_event)

    @property
    def problem(self) -> str | None:
        """One of ACCESS_PROBLEMS, or None if none is known."""
        return self._state.problem if self._state else None

    @property
    def since(self) -> float | None:
        return self._state.since if self._state else None

    async def run(self) -> None:
        """Until it is cancelled. Nothing else ends it."""
        while True:
            if self._state is None:
                await self._try(self._load)
            if self._state is not None:
                await self._try(self._look_at_the_file)
                await self._try(self._check_if_due)
                if self._unsaved:
                    await self._try(self._save)
            await asyncio.sleep(LOOK_SECONDS)

    async def _try(self, step: Callable[[], Awaitable[None]]) -> None:
        """Log what goes wrong, once per streak."""
        name = step.__name__
        try:
            await step()
        except Exception:
            level = logging.DEBUG if name in self._failing else logging.ERROR
            logger.log(level, "watching over YouTube failed in %s", name, exc_info=True)
            self._failing.add(name)
        else:
            self._failing.discard(name)

    # --- What is remembered ---

    async def _load(self) -> None:
        stored = await self._meta.get(KEY)
        state = _parse(stored) if stored is not None else None
        if state is None:  # the first start
            checked = self._clock() - CHECK_INTERVAL + FIRST_CHECK
            state = _State(checked, await asyncio.to_thread(_stamp, self._cookies))
            self._unsaved = True
        self._state = state

    async def _save(self) -> None:
        self._unsaved = False
        try:
            await self._meta.set(KEY, json.dumps(asdict(self._state)))
        except Exception:
            self._unsaved = True
            raise

    # --- The cookie file ---

    async def _look_at_the_file(self) -> None:
        before, self._seen = self._seen, await asyncio.to_thread(_stamp, self._cookies)
        # One that looks different each time is still being uploaded.
        if self._seen == self._state.file or self._seen != before:
            return
        self._state.file, self._state.untested = self._seen, True
        self._youtube.renew()
        if not await self._check():
            self._tell_not_checked(await asyncio.to_thread(_condition, self._cookies))

    def _tell_not_checked(self, condition: str) -> None:
        if condition != _USABLE:
            self._state.untested = False  # there is nothing to find out
        text = _WITHOUT_COOKIES.get(condition, _NOT_CHECKED)
        self._tell_changed(text, condition, "warning")

    def _tell_changed(self, text: str, condition: str, level: str) -> None:
        self._bus.emit(
            "cookies_changed", text, level=level, file=condition, reason=self._state.problem
        )

    # --- Checking ---

    def _on_event(self, event: Event) -> None:
        if event.kind == "youtube_auth_problem":
            self._suspect(event.data["reason"])
        elif event.kind not in ("youtube_job_finished", "youtube_job_failed"):
            return
        elif event.data["name"] != "resolve" or not event.data["youtube"]:
            return
        elif event.kind == "youtube_job_finished":
            self._blocked = 0
            # Songs also play without cookies, so for those this proves nothing.
            if self.problem in ("bot_check", "blocked"):
                self._recover()
        elif event.data["kind"] != "blocked":
            self._blocked = 0
        else:
            self._blocked += 1
            if self._blocked >= BLOCKED_JOBS:
                self._blocked = 0
                self._suspect("blocked")

    def _suspect(self, reason: str) -> None:
        """Have it checked, unless that is known. With bad cookies a check finds nothing else."""
        if self.problem not in (reason, "cookies"):
            self._suspicious = True

    async def _check_if_due(self) -> None:
        if self._suspicious:
            interval = SUSPICION_INTERVAL
        elif self._state.problem or self._state.untested:
            interval = PROBLEM_INTERVAL
        else:
            interval = CHECK_INTERVAL
        if self._is_over(self._state.checked, interval):
            await self._check()

    def _is_over(self, since: float, interval: float) -> bool:
        """A time in the future is from a clock that was wrong."""
        return not 0 <= self._clock() - since < interval

    async def _check(self) -> bool:
        """Returns whether anything was found out."""
        self._state.checked, self._unsaved = self._clock(), True
        await self._try(self._save)  # before the request: a restart must not repeat it
        try:
            problem = await self._youtube.check()
        except YouTubeError as error:
            logger.info("could not check the access to YouTube: %s", error)
            return False
        finally:
            self._suspicious = False  # what came up in the meantime has the same reason
        self._conclude(problem, await asyncio.to_thread(_condition, self._cookies))
        return True

    def _conclude(self, problem: str | None, condition: str) -> None:
        self._unsaved = True
        if self._state.untested:
            self._state.untested = False
            self._note(problem)
            if problem is not None:
                self._state.alerts[problem] = self._clock()  # this message is as good as one
            if condition == _USABLE:
                text = _NEW_FILE[problem]
            else:
                text = _WITHOUT_COOKIES[condition] + _TROUBLE_WITHOUT_COOKIES.get(problem, "")
            fine = problem is None and condition != _USELESS
            self._tell_changed(text, condition, "info" if fine else "warning")
        elif problem is None:
            self._recover()
        else:
            self._note(problem)
            self._alert(condition)

    def _note(self, problem: str | None) -> None:
        if problem != self._state.problem:
            self._state.problem = problem
            self._state.since = None if problem is None else self._clock()

    def _alert(self, condition: str) -> None:
        problem, last = self._state.problem, self._state.alerts.get(self._state.problem)
        if last is not None and not self._is_over(last, ALERT_INTERVAL):
            return
        self._state.alerts[problem] = self._clock()
        text = _ALERTS[problem]
        if problem == "bot_check" and condition != _USABLE:
            text = _BOT_CHECK_WITHOUT_COOKIES
        self._bus.emit("youtube_alert", text, level="warning", reason=problem)

    def _recover(self) -> None:
        problem, since = self._state.problem, self._state.since
        if problem is None:
            return
        self._note(None)
        self._unsaved = True
        # Not if it came back within a day after the last alert.
        told = self._state.alerts.get(problem, 0) >= since
        self._bus.emit("youtube_recovered", _RECOVERED, reason=problem, told=told)


def _parse(stored: str) -> _State | None:
    try:
        state = _State(**json.loads(stored))
        state.checked = float(state.checked)
        if state.file is not None:
            size, modified = state.file
            state.file = int(size), int(modified)
        if state.problem is not None:
            if state.problem not in ACCESS_PROBLEMS:
                raise ValueError("no known problem")
            state.since = float(state.since)
        state.alerts = {problem: float(when) for problem, when in state.alerts.items()}
        return state
    except (AttributeError, TypeError, ValueError) as error:
        logger.warning("ignored what was stored about the access to YouTube: %r", error)
        return None


def _stamp(path: Path) -> _Stamp:
    try:
        found = path.stat()
    except FileNotFoundError:
        return None
    return found.st_size, found.st_mtime_ns


def _condition(path: Path) -> str:
    """What the worker can make of the file. Its content stays in here."""
    try:
        text = path.read_text("utf-8-sig", errors="replace")
    except FileNotFoundError:
        return _MISSING
    except OSError as error:
        logger.warning("cannot read the cookie file: %s", type(error).__name__)
        return _USELESS
    return _USELESS if clean_cookies(text) is None else _USABLE
