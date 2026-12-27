"""Watches over our access to YouTube: finds out what is wrong, tells it, and has a new cookie
file used."""

import asyncio
import json
import logging
import math
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from eca_bot.core.errors import UserError
from eca_bot.core.events import Event, EventBus
from eca_bot.storage.meta import Meta
from eca_bot.youtube.client import Access, YouTube
from eca_bot.youtube.errors import ACCESS_PROBLEMS, YouTubeError
from eca_bot.youtube.worker import clean_cookies, has_login

logger = logging.getLogger(__name__)

LOOK_SECONDS = 60.0  # between two looks at the cookie file, and at whether a check is due
# How long after the last check the next one is due.
CHECK_INTERVAL = 24 * 3600.0
PROBLEM_INTERVAL = 6 * 3600.0  # while there is a problem, or a cookie file nobody has tried
SUSPICION_INTERVAL = 600.0  # doubled after each check of a suspicion that had no result
FIRST_CHECK = 300.0  # seconds after the very first start
ALERT_INTERVAL = 24 * 3600.0  # between two alerts about the same problem
BLOCKED_SONGS = 3  # so many in a row are suspicious
KEY = "youtube_health"

# What is in the place of the cookie file.
_USABLE, _NO_LOGIN, _USELESS, _MISSING = "usable", "no login", "useless", "missing"

_UPLOAD = "Panelde Ayarlar → YouTube çerezi bölümünden yeni `cookies.txt` yükle."
_ALERTS = {
    "cookies": f"🍪 YouTube çerezleri geçersiz. {_UPLOAD}",
    "bot_check": f"🤖 YouTube bot doğrulaması istiyor, şarkılar açılmayabilir. {_UPLOAD}",
    "blocked": (
        "🚫 YouTube şu an bu sunucunun isteklerini geri çeviriyor, şarkılar açılmayabilir. "
        "Çoğu zaman bir saat içinde kendiliğinden geçer, düzelince haber veririm. Uzun sürerse "
        "panelde Ayarlar → YouTube çerezi bölümünden yeni bir `cookies.txt` yüklemek işe "
        "yarayabilir."
    ),
}
_BOT_CHECK_WITHOUT_COOKIES = (
    "🤖 YouTube bot doğrulaması istiyor ve kullanabileceğim çerez yok, şarkılar açılmayabilir. "
    f"{_UPLOAD}"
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
# While nobody knows when there will be another check.
_NOT_CHECKED_YET = (
    "🍪 Yeni çerez dosyasını kullanıyorum ama çalışıp çalışmadığını henüz deneyemedim, "
    "ilk fırsatta yine denerim."
)
_STILL_BLOCKED = " Şarkılar en son engelleniyordu, yeniden açılınca haber veririm."
_NOT_USABLE = {
    _NO_LOGIN: "🍪 Yeni `cookies.txt` dosyasında YouTube oturumu yok. Çerezleri YouTube'da oturum "
    "açıkken dışa aktarıp dosyayı panelde Ayarlar → YouTube çerezi bölümünden yeniden yükle.",
    _USELESS: "🍪 Yeni `cookies.txt` dosyasında geçerli satır yok, YouTube'u çerezsiz "
    "kullanıyorum. Çerezleri Netscape biçiminde dışa aktarıp dosyayı panelde Ayarlar → YouTube "
    "çerezi bölümünden yeniden yükle.",
    _MISSING: "🍪 `cookies.txt` dosyası silinmiş, YouTube'u çerezsiz kullanıyorum.",
}
# For the one who uploads a file that is not used.
_REFUSED = {
    _NO_LOGIN: "❌ Bu dosyada YouTube oturumu yok, eskisine dokunmadım. Çerezleri YouTube'da "
    "oturum açıkken dışa aktarıp yeniden yükle.",
    _USELESS: "❌ Bu dosyada geçerli çerez satırı yok, eskisine dokunmadım. Çerezleri Netscape "
    "biçiminde dışa aktarıp yeniden yükle.",
}
_TAKEN_BACK = "🍪 Bu çerezleri YouTube geçersiz sayıyor, eskisini kullanmaya devam ediyorum."
_TROUBLE = {
    "bot_check": " YouTube bot doğrulaması istiyor, şarkılar açılmayabilir.",
    "blocked": " YouTube şu an istekleri engelliyor, şarkılar açılmayabilir.",
}

_Stamp = tuple[int, int] | None  # size and modification time; None: there is no file


@dataclass(slots=True)
class _State:
    """What a restart must not forget. All times are wall-clock times."""

    checked: float  # when the last check began

    # The cookie file
    file: _Stamp  # the one that was used last
    untested: bool = False  # nobody knows yet whether it works

    # What is wrong
    found: str | None = None  # by the last check that had a result
    songs_blocked: bool = False  # until one plays, whatever a check finds
    since: float | None = None  # when `problem` became what it is
    blocked_songs: list[str] = field(default_factory=list)  # keys of the last ones in a row
    serious: bool = False  # songs ran into the problem, or it came with a new cookie file
    trouble: list[str] = field(default_factory=list)  # what jobs ran into, not checked yet
    fruitless: int = 0  # checks of that without a result

    # What people know
    told: bool = False  # that there is a problem, and not yet that it is over
    alerts: dict[str, float] = field(default_factory=dict)  # when each problem was seen last
    waiting: dict | None = None  # the last news, until somebody has seen it

    @property
    def problem(self) -> str | None:
        """The one to tell about. The others explain why songs are blocked."""
        return self.found or ("blocked" if self.songs_blocked else None)


class Health:
    """Checks our access to YouTube once a day, and when something else looks like a problem.

    Every check is a request to YouTube, so there are few. Emits "youtube_alert",
    "youtube_recovered" and "cookies_changed", and again after a restart if no
    "youtube_news_posted" came back: only then has somebody seen it. "youtube_news_withdrawn"
    says that the last news are no longer true.

    Songs mostly come in another way than the video of a check. So what only a check has run into
    is no alert, except for bad cookies.

    load() makes the state known, run() watches from then on. Before run() nobody can be told
    anything: the news wait for it.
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
        self._state: _State | None = None  # from load() to the end of run()
        self._running = False
        self._first_start = False  # nothing was stored, and there was no check since
        self._unsaved = asyncio.Event()
        # What is in the place of the cookie file, as far as it is known.
        self._file: _Stamp = None
        self._condition = _MISSING
        self._lock = asyncio.Lock()  # for whoever changes that file or tries it
        self._uploads: set[asyncio.Task] = set()
        self._seen: _Stamp | str = "not looked at yet"  # the cookie file at the last look
        self._failing: set[str] = set()  # steps that failed the last time
        bus.subscribe(self._on_event)

    @property
    def problem(self) -> str | None:
        """One of ACCESS_PROBLEMS, or None if none is known."""
        return self._state.problem if self._state else None

    @property
    def since(self) -> float | None:
        return self._state.since if self._state else None

    @property
    def text(self) -> str | None:
        """What to tell people about the problem."""
        if self.problem == "bot_check" and self._condition != _USABLE:
            return _BOT_CHECK_WITHOUT_COOKIES
        return _ALERTS.get(self.problem)

    @property
    def cookies_changed_at(self) -> float | None:
        """When the cookie file was written. None if there is none, or before load()."""
        return self._file[1] / 1e9 if self._state and self._file is not None else None

    async def load(self) -> None:
        """Find out what was known before the last end, without asking YouTube. If that fails,
        run() tries it again."""
        await self._try(self._load)

    async def run(self) -> None:
        """Until it is cancelled. Nothing else ends it."""
        self._running = True
        if self._first_start:
            self._state.checked = self._before_first_check()
        self._emit_waiting()
        storing = asyncio.create_task(self._store_changes())
        try:
            while True:
                async with self._lock:
                    if self._state is None:
                        await self._try(self._load)
                    if self._state is not None:
                        await self._try(self._look_at_the_file)
                        await self._try(self._check_if_due)
                        self._tell_again()
                await asyncio.sleep(LOOK_SECONDS)
        finally:
            storing.cancel()
            await asyncio.wait([storing])
            while self._unsaved.is_set() and await self._try(self._save):
                pass
            self._state = None  # nothing could be stored any more
            self._running = False

    async def _store_changes(self) -> None:
        """At once, also while a check is going on: a restart may be near."""
        while True:
            await self._unsaved.wait()
            if not await self._try(self._save):
                await asyncio.sleep(LOOK_SECONDS)

    async def _try(self, step: Callable[[], Awaitable[None]]) -> bool:
        """Log what goes wrong, once per streak. Returns whether nothing did."""
        name = step.__name__
        try:
            await step()
        except Exception:
            level = logging.DEBUG if name in self._failing else logging.ERROR
            logger.log(level, "watching over YouTube failed in %s", name, exc_info=True)
            self._failing.add(name)
            return False
        self._failing.discard(name)
        return True

    # --- What is remembered ---

    async def _load(self) -> None:
        await asyncio.to_thread(_tidy_up, self._cookies)
        self._condition = await asyncio.to_thread(_condition, self._cookies)
        stored = await self._meta.get(KEY)
        state = _parse(stored) if stored is not None else None
        if state is None:
            state = _State(
                self._before_first_check(), await asyncio.to_thread(_stamp, self._cookies)
            )
            self._first_start = True
            self._unsaved.set()
        self._state, self._file = state, state.file
        self._emit_waiting()
        # It may be another one than before the end, which the next looks will find out too.
        self._file = await asyncio.to_thread(_stamp, self._cookies)

    def _before_first_check(self) -> float:
        """The time of a check that never was, so that the first one is due soon."""
        return self._clock() - CHECK_INTERVAL + FIRST_CHECK

    async def _save(self) -> None:
        self._unsaved.clear()
        try:
            await self._meta.set(KEY, json.dumps(asdict(self._state)))
        except BaseException:  # also if it was cancelled
            self._unsaved.set()
            raise

    # --- The cookie file ---

    async def _look_at_the_file(self) -> None:
        before, self._seen = self._seen, await asyncio.to_thread(_stamp, self._cookies)
        # One that looks different each time is still being uploaded.
        if self._seen == self._state.file or self._seen != before:
            return
        self._adopt(self._seen)
        self._condition = await asyncio.to_thread(_condition, self._cookies)
        self._youtube.renew()
        if not await self._check():
            self._tell_not_checked()

    def _adopt(self, file: _Stamp) -> None:
        """This is the cookie file now, and nobody has tried it."""
        self._state.file, self._state.untested = file, True
        self._file = file
        if self._state.found == "cookies":
            self._learn(None, self._state.songs_blocked)  # it was about the file before
        self._unsaved.set()

    def _tell_not_checked(self) -> None:
        if self._condition != _USABLE:
            self._state.untested = False  # there is nothing to find out
            self._tell_changed(self._about_the_file(), "warning", self.problem)
        else:
            self._tell_changed(_NOT_CHECKED, "warning")

    def _tell_changed(self, text: str, level: str, reason: str | None = None) -> None:
        """`reason` is the problem that `text` tells about."""
        self._tell("cookies_changed", text, level, file=self._condition, reason=reason)

    def _about_the_file(self) -> str:
        """What came of the check of a new file. If it is not usable, there needs to be none."""
        if self._condition != _USABLE:
            return _NOT_USABLE[self._condition] + _TROUBLE.get(self.problem, "")
        text = _NEW_FILE[self._state.found]
        if self._state.found is None and self._state.songs_blocked:
            text += _STILL_BLOCKED
        return text

    # --- Uploads ---

    async def replace_cookies(self, text: str) -> str:
        """Use `text` as the cookie file from now on, if YouTube does not refuse it. Returns what
        came of it. Raises a UserError if the file before stays.

        It is carried out to its end even if nobody waits for that any more.
        """
        condition = _condition_of(text)
        if condition != _USABLE:
            raise UserError(_REFUSED[condition])
        work = asyncio.create_task(self._replace(text))
        self._uploads.add(work)
        work.add_done_callback(self._uploads.discard)
        await asyncio.wait([work])  # if this is cancelled, the work is not
        message, accepted = work.result()
        if not accepted:
            raise UserError(message)
        return message

    async def _replace(self, text: str) -> tuple[str, bool]:
        """Returns what to tell the uploader, and whether the new file stays."""
        async with self._lock:
            old = await asyncio.to_thread(_inspect, self._cookies)
            try:
                try:
                    new = await asyncio.to_thread(_put_in_place, self._cookies, text)
                except OSError as error:
                    logger.warning("cannot write the cookie file: %s", type(error).__name__)
                    return f"❌ Çerez dosyası yazılamadı: {error.strerror}", False
                self._youtube.renew()
                return await self._try_out(old, new)
            finally:
                await asyncio.to_thread(_tidy_up, self._cookies)
                # run() does it if it is there. If it has ended, there is no state.
                if not self._running and self._state is not None:
                    await self._try(self._save)

    async def _try_out(self, old: tuple[_Stamp, str], new: _Stamp) -> tuple[str, bool]:
        """Until it is known what comes of the new file, the state is that of the old one. So if
        the bot is killed meanwhile, it finds a file that it does not know."""
        state = self._state
        if state is None:
            return _NOT_CHECKED_YET, True  # run() will find the file
        trouble = list(state.trouble)
        try:
            access = await self._ask()
        except Exception:
            logger.exception("trying new cookies failed")
            access = None
        if self._state is None:  # the bot ends
            return _NOT_CHECKED_YET, True
        if access is None:
            self._adopt(new)
            self._found_nothing_out()
            self._tell_not_checked()
            return (_NOT_CHECKED if self._running else _NOT_CHECKED_YET), True

        file, condition = old
        known_as_bad = state.found == "cookies" and state.file == file
        if access.problem == "cookies" and condition in (_USABLE, _NO_LOGIN) and not known_as_bad:
            await self._take_back(condition, trouble)
            return _TAKEN_BACK, False

        ends = access.problem is None and self.problem is not None and not state.songs_blocked
        state.file = self._file = new
        state.untested = not ends  # the end of a problem is the better news
        if ends:
            state.alerts.pop("cookies", None)  # that was about others
        self._conclude(access.problem)
        return self._about_the_file(), True

    async def _take_back(self, condition: str, trouble: list[str]) -> None:
        """Use the old file again, which was in this condition."""
        await asyncio.to_thread(os.replace, _beside(self._cookies)[1], self._cookies)
        self._youtube.renew()
        self._condition = condition
        # Songs that ran into bad cookies meanwhile had the new ones.
        state = self._state
        if state is not None:
            state.trouble = [
                reason for reason in state.trouble if reason in trouble or reason == "blocked"
            ]
            self._unsaved.set()

    # --- Events ---

    def _on_event(self, event: Event) -> None:
        if not self._running or self._state is None:
            return
        if event.kind == "youtube_auth_problem":
            self._suspect(event.data["reason"])
        elif event.kind == "youtube_news_posted":
            self._was_seen(event.data["about"], event.data["reason"])
        elif event.kind not in ("youtube_job_finished", "youtube_job_failed"):
            return
        elif event.data["name"] != "resolve" or not event.data["youtube"]:
            return
        elif event.kind == "youtube_job_finished":
            self._count_blocked([])
            self._song_plays()
        elif event.data["kind"] != "blocked":
            self._count_blocked([])
        elif (song := event.data["song"]) not in self._state.blocked_songs:
            songs = [*self._state.blocked_songs, song]
            if len(songs) < BLOCKED_SONGS:
                self._count_blocked(songs)
            else:
                self._count_blocked([])
                self._songs_are_blocked()

    def _count_blocked(self, songs: list[str]) -> None:
        """One song can take several jobs, so not these are counted."""
        if songs != self._state.blocked_songs:
            self._state.blocked_songs = songs
            self._unsaved.set()

    def _song_plays(self) -> None:
        state, before = self._state, self.problem
        # Songs also play without cookies, so for those this proves nothing.
        found = "cookies" if state.found == "cookies" else None
        trouble = [reason for reason in state.trouble if reason == "cookies"]
        if (found, False, trouble) == (state.found, state.songs_blocked, state.trouble):
            return
        state.trouble = trouble
        self._learn(found, False)
        if before is not None and self.problem is None:
            self._recover(before)

    def _songs_are_blocked(self) -> None:
        self._learn(self._state.found, True)
        if self.problem == "blocked" and self._state.serious:
            self._alert()  # it may be another day
        else:
            self._suspect("blocked")

    def _suspect(self, reason: str) -> None:
        """Have it checked, unless it is known, or something that explains it."""
        state, problem = self._state, self.problem
        known = problem == "cookies" or (problem is not None and state.serious)
        if known and ACCESS_PROBLEMS.index(problem) <= ACCESS_PROBLEMS.index(reason):
            return
        if reason not in state.trouble:
            state.trouble.append(reason)
            state.fruitless = 0
            self._unsaved.set()

    # --- Checking ---

    async def _check_if_due(self) -> None:
        state = self._state
        if state.trouble:
            # An outage may last for days.
            pause = SUSPICION_INTERVAL * 2 ** min(max(state.fruitless - 1, 0), 10)
            interval = min(pause, PROBLEM_INTERVAL)
        elif state.problem or state.untested:
            interval = PROBLEM_INTERVAL
        else:
            interval = CHECK_INTERVAL
        if self._is_over(state.checked, interval):
            await self._check()

    def _is_over(self, since: float, interval: float) -> bool:
        """A time in the future is from a clock that was wrong."""
        return not 0 <= self._clock() - since < interval

    async def _check(self) -> bool:
        """Returns whether anything was found out."""
        try:
            access = await self._ask()
        except Exception:
            self._found_nothing_out()
            raise
        if access is None:
            self._found_nothing_out()
            return False
        self._conclude(access.problem)
        return True

    async def _ask(self) -> Access | None:
        """A single request to YouTube. None if it had no result."""
        self._first_start = False
        self._state.checked = self._clock()
        await self._try(self._save)  # before the request: a restart must not repeat it
        try:
            access = await self._youtube.check()
        except YouTubeError as error:
            logger.info("could not check the access to YouTube: %s", error)
            return None
        condition = await asyncio.to_thread(_condition, self._cookies)
        if condition == _USABLE and not access.login:
            condition = _NO_LOGIN
        self._condition = condition
        return access

    def _found_nothing_out(self) -> None:
        """What songs ran into stays to be checked."""
        state = self._state
        self._unsaved.set()
        if not state.trouble:
            return
        state.fruitless += 1
        if self.problem in state.trouble or "blocked" in state.trouble:  # known without a check
            state.serious = True
            self._alert()

    def _conclude(self, found: str | None) -> None:
        state, before = self._state, self.problem
        # Also what came up during the check: it has the same reason.
        in_trouble, state.trouble, state.fruitless = bool(state.trouble), [], 0
        self._learn(found, state.songs_blocked)
        problem = self.problem
        if problem is not None:
            state.serious = state.serious or in_trouble or state.songs_blocked
        if state.untested:
            self._tell_new_file()
        elif problem is None:
            if before is not None:
                self._recover(before)
        elif found is None and problem == before and not in_trouble:
            pass  # songs were blocked, and none was tried since
        elif problem == "cookies" or state.serious:
            self._alert()
        else:
            logger.warning("a check ran into a problem, but no song did: %s", problem)

    def _learn(self, found: str | None, songs_blocked: bool) -> None:
        state, before = self._state, self.problem
        state.found, state.songs_blocked = found, songs_blocked
        if self.problem != before:
            state.since = self._clock() if self.problem else None
        if self.problem is None:
            state.serious = False
        self._unsaved.set()

    # --- Telling ---

    def _tell_new_file(self) -> None:
        state, problem = self._state, self.problem
        state.untested = False
        if problem is not None:  # this message is as good as an alert
            state.serious = True
        if self._condition == _USABLE and state.found is None:
            state.alerts.pop("cookies", None)  # that was about others
        fine = problem is None and self._condition in (_USABLE, _MISSING)
        self._tell_changed(self._about_the_file(), "info" if fine else "warning", problem)

    def _alert(self) -> None:
        """Once a day for each problem."""
        state, problem, waiting = self._state, self.problem, self._state.waiting
        if waiting and waiting["data"]["reason"] == problem and not waiting["end"]:
            return
        if not self._is_over(state.alerts.get(problem, -math.inf), ALERT_INTERVAL):
            if waiting and waiting["kind"] == "youtube_recovered":
                # Without it the last that people have read is true again.
                state.waiting = None
                self._unsaved.set()
                self._bus.emit(
                    "youtube_news_withdrawn",
                    "↩️ YouTube sorunu geri geldi, çözüldü haberi verilmedi.",
                    level="debug",
                    reason=problem,
                )
            return
        self._tell("youtube_alert", self.text, "warning", reason=problem)

    def _recover(self, problem: str) -> None:
        """`problem` is over, and there is no other."""
        state = self._state
        if state.untested:  # the check of the new cookie file may find the next one
            logger.info("a problem with YouTube is over, a new file is yet to be checked")
        elif state.waiting is not None and state.waiting["end"]:
            logger.info("a problem with YouTube is over before its last end was seen: %s", problem)
        elif state.told:
            self._tell("youtube_recovered", _RECOVERED, "info", reason=problem, told=True)
        elif state.waiting is not None and state.waiting["data"]["reason"] is not None:
            state.waiting = None
            self._bus.emit("youtube_recovered", _RECOVERED, reason=problem, told=False)
        else:
            logger.info("a problem with YouTube that was no alert is over: %s", problem)

    def _tell(self, kind: str, text: str, level: str, **data) -> None:
        # With no problem left the news are the end of the last one.
        news = {"kind": kind, "text": text, "level": level, "data": data}
        self._state.waiting = news | {"end": self.problem is None}
        self._unsaved.set()
        self._emit_waiting()

    def _emit_waiting(self) -> None:
        """The news, if there are some and somebody could take them."""
        news = self._state.waiting if self._state else None
        if news is None or not self._running:
            return
        news["handed_over"] = self._clock()
        self._unsaved.set()
        self._bus.emit(news["kind"], news["text"], level=news["level"], **news["data"])

    def _tell_again(self) -> None:
        """What nobody took: there may have been no server just then."""
        news = self._state.waiting
        if news is not None and self._is_over(news["handed_over"], ALERT_INTERVAL):
            self._emit_waiting()

    def _was_seen(self, kind: str, reason: str | None) -> None:
        """At least one server has these news."""
        state = self._state
        waiting = state.waiting
        if waiting and (waiting["kind"], waiting["data"]["reason"]) == (kind, reason):
            state.told, state.waiting = state.told and not waiting["end"], None
        if kind == "youtube_recovered":
            state.told = False  # also if it was withdrawn while it was being sent
        elif reason is not None:
            state.told = True
            if self.problem is not None:
                state.alerts[reason] = self._clock()
            else:  # it was solved while they were being sent
                self._recover(reason)
        self._unsaved.set()


def _parse(stored: str) -> _State | None:
    try:
        state = _State(**json.loads(stored))
        state.checked = float(state.checked)
        if state.file is not None:
            size, modified = state.file
            state.file = int(size), int(modified)
        if not {state.found, *state.trouble} <= {None, *ACCESS_PROBLEMS}:
            raise ValueError("no known problem")
        if state.problem is not None:
            state.since = float(state.since)
        songs = state.blocked_songs
        if not isinstance(songs, list) or not all(isinstance(song, str) for song in songs):
            state.blocked_songs = []  # not worth forgetting the rest
        state.alerts = {problem: float(when) for problem, when in state.alerts.items()}
        if (news := state.waiting) is not None:
            needed = {"kind", "text", "level", "data", "end"}
            if not needed <= news.keys() or "reason" not in news["data"]:
                raise ValueError("no news")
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
    return _condition_of(text)


def _condition_of(text: str) -> str:
    if clean_cookies(text) is None:
        return _USELESS
    return _USABLE if has_login(text) else _NO_LOGIN


def _inspect(path: Path) -> tuple[_Stamp, str]:
    return _stamp(path), _condition(path)


# --- Replacing the cookie file ---


def _beside(path: Path) -> tuple[Path, Path]:
    """Where the next one is written, and where the one before is kept meanwhile."""
    return path.with_name(f"{path.name}.part"), path.with_name(f"{path.name}.previous")


def _put_in_place(path: Path, text: str) -> _Stamp:
    """_tidy_up() has to follow. If this fails, the file before is there again."""
    part, previous = _beside(path)
    try:
        with open(part, "xb", opener=_open_private) as file:
            file.write(text.encode("utf-8", "replace"))
        if path.exists():
            os.replace(path, previous)
        os.replace(part, path)
    except OSError:
        _tidy_up(path)
        raise
    return _stamp(path)


def _open_private(path: str, flags: int) -> int:
    """Nobody else on the machine may read the file."""
    return os.open(path, flags, 0o600)


def _tidy_up(path: Path) -> None:
    """Wherever a replacement has stopped: one whole file stays, and nothing beside it."""
    part, previous = _beside(path)
    try:
        if previous.exists() and not path.exists():
            os.replace(previous, path)
        for file in (part, previous):
            file.unlink(missing_ok=True)
    except OSError as error:
        logger.warning("cannot tidy up beside the cookie file: %s", type(error).__name__)
