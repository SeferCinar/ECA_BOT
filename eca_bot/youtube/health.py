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
from eca_bot.youtube.client import Access, YouTube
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
_USABLE, _NO_LOGIN, _USELESS, _MISSING = "usable", "no login", "useless", "missing"

_UPLOAD = (
    "Yeni `cookies.txt` dosyasını Coolify'da Files → data klasörüne yükle, "
    "iki dakika içinde kendim kullanırım."
)
_ALERTS = {
    "cookies": f"🍪 YouTube çerezleri geçersiz. {_UPLOAD}",
    "bot_check": f"🤖 YouTube bot doğrulaması istiyor, şarkılar açılmayabilir. {_UPLOAD}",
    "blocked": (
        "🚫 YouTube şu an bu sunucunun isteklerini geri çeviriyor, şarkılar açılmayabilir. "
        "Çoğu zaman bir saat içinde kendiliğinden geçer, düzelince haber veririm. Uzun sürerse "
        "Coolify'da Files → data klasörüne yeni bir `cookies.txt` yüklemek işe yarayabilir."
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
_STILL_BLOCKED = " Şarkılar en son engelleniyordu, yeniden açılınca haber veririm."
_NOT_USABLE = {
    _NO_LOGIN: "🍪 Yeni `cookies.txt` dosyasında YouTube oturumu yok. Çerezleri YouTube'da oturum "
    "açıkken dışa aktarıp dosyayı Coolify'da Files → data klasörüne yeniden yükle.",
    _USELESS: "🍪 Yeni `cookies.txt` dosyasında geçerli satır yok, YouTube'u çerezsiz "
    "kullanıyorum. Çerezleri Netscape biçiminde dışa aktarıp dosyayı Coolify'da Files → data "
    "klasörüne yeniden yükle.",
    _MISSING: "🍪 `cookies.txt` dosyası silinmiş, YouTube'u çerezsiz kullanıyorum.",
}
_TROUBLE = {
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
    serious: bool = False  # songs ran into the problem, or it came with a new cookie file
    by_songs: bool = False  # it is known from blocked songs, whatever a check says
    told: bool = False  # in Discord
    alerts: dict[str, float] = field(default_factory=dict)  # when each problem was told last


class Health:
    """Checks our access to YouTube once a day, and when something else looks like a problem.

    Every check is a request to YouTube, so there are few. Emits "youtube_alert",
    "youtube_recovered" and "cookies_changed".

    Songs mostly come in another way than the video of a check. So what only a check has run into
    is no alert, except for bad cookies.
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
        self._trouble: set[str] = set()  # problems that jobs seem to have, not checked yet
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
        text = _NOT_USABLE.get(condition, _NOT_CHECKED)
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
            self._trouble &= {"cookies"}
            if self.problem in ("bot_check", "blocked"):
                self._recover()
        elif event.data["kind"] != "blocked":
            self._blocked = 0
        else:
            self._blocked += 1
            if self._blocked >= BLOCKED_JOBS:
                self._blocked = 0
                self._songs_are_blocked()

    def _songs_are_blocked(self) -> None:
        if self.problem == "blocked" and self._state.serious:
            self._state.by_songs = self._unsaved = True
            self._alert()  # it may be another day
        else:
            self._suspect("blocked")

    def _suspect(self, reason: str) -> None:
        """Have it checked, unless it is known, or something that explains it."""
        problem = self.problem
        if problem == "cookies" or (problem is not None and self._state.serious):
            if ACCESS_PROBLEMS.index(problem) <= ACCESS_PROBLEMS.index(reason):
                return
        self._trouble.add(reason)

    async def _check_if_due(self) -> None:
        if self._trouble:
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
            access = await self._youtube.check()
        except YouTubeError as error:
            logger.info("could not check the access to YouTube: %s", error)
            access = None
        except Exception:
            self._trouble.clear()
            raise
        condition = await asyncio.to_thread(_condition, self._cookies)
        if access is not None and condition == _USABLE and not access.login:
            condition = _NO_LOGIN
        # Also what came up in the meantime: it has the same reason.
        trouble, self._trouble = self._trouble, set()
        self._conclude(access, trouble, condition)
        return access is not None

    def _conclude(self, access: Access | None, trouble: set[str], condition: str) -> None:
        """`access` is None if the check found out nothing, `trouble` is what jobs ran into."""
        state = self._state
        found = access.problem if access is not None else state.problem
        # Only a song that plays tells that songs are no longer blocked, no check does.
        songs_blocked = "blocked" in trouble or state.by_songs
        problem = found or ("blocked" if songs_blocked else None)
        if access is None:
            has_news = problem is not None and bool(trouble)
        else:
            has_news = found == problem or bool(trouble) or state.untested
        if not has_news:
            return
        by_songs = songs_blocked and problem == "blocked"
        self._unsaved = True
        if state.untested and access is not None:
            self._note(problem)
            self._tell_new_file(access, condition, by_songs)
        elif problem is None:
            self._recover()
        else:
            self._note(problem)
            state.serious = state.serious or bool(trouble)
            if problem == "cookies" or state.serious:
                self._alert(condition)
            else:
                logger.warning("a check ran into a problem, but no song did: %s", problem)
        state.by_songs = by_songs

    def _tell_new_file(self, access: Access, condition: str, by_songs: bool) -> None:
        state = self._state
        state.untested = False
        if state.problem is not None:  # this message is as good as an alert
            state.serious = state.told = True
            state.alerts[state.problem] = self._clock()
        if condition != _USABLE:
            text = _NOT_USABLE[condition] + _TROUBLE.get(state.problem, "")
        else:
            text = _NEW_FILE[access.problem]
            if by_songs and access.problem is None:
                text += _STILL_BLOCKED
        fine = state.problem is None and condition in (_USABLE, _MISSING)
        self._tell_changed(text, condition, "info" if fine else "warning")

    def _note(self, problem: str | None) -> None:
        state = self._state
        if problem is None:
            state.problem = state.since = None
            state.serious = state.by_songs = state.told = False
        elif problem != state.problem:
            state.problem, state.since = problem, self._clock()

    def _alert(self, condition: str = _USABLE) -> None:
        problem, last = self._state.problem, self._state.alerts.get(self._state.problem)
        if last is not None and not self._is_over(last, ALERT_INTERVAL):
            return
        self._state.alerts[problem], self._state.told = self._clock(), True
        text = _ALERTS[problem]
        if problem == "bot_check" and condition != _USABLE:
            text = _BOT_CHECK_WITHOUT_COOKIES
        self._bus.emit("youtube_alert", text, level="warning", reason=problem)

    def _recover(self) -> None:
        problem, told = self._state.problem, self._state.told
        if problem is None:
            return
        self._note(None)
        self._unsaved = True
        if told:
            self._bus.emit("youtube_recovered", _RECOVERED, reason=problem)
        else:
            logger.info("a problem with YouTube that was no alert is over: %s", problem)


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
