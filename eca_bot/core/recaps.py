"""Sends the recap of each week and month when it is due, also if the bot was away then."""

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.events import Event
from eca_bot.core.recap_text import Kind, RecapView, recap_view
from eca_bot.core.redact import redact
from eca_bot.core.settings import Settings
from eca_bot.core.texts import UNEXPECTED
from eca_bot.model import Actor
from eca_bot.storage.meta import Meta
from eca_bot.storage.stats import DAY, Stats

logger = logging.getLogger(__name__)

KINDS: tuple[Kind, ...] = ("weekly", "monthly")
# How much later a recap is still news, in seconds.
GRACE = {"weekly": 2 * DAY, "monthly": 5 * DAY}
RETRY_SECONDS = 300
MAX_SLEEP = DAY  # somebody may set the clock of the machine
_MIN_SLEEP = 1

_NAMES = {"weekly": "Haftalık özet", "monthly": "Aylık özet"}
_NO_CHANNEL = "Ayarlar'dan özet kanalı seç."
_EMPTY = "📭 Bu dönemde hiç şarkı çalınmadı, gönderilecek özet yok."

# The settings that say when each recap is due. What was due by the old ones is not sent then.
_TIMES: dict[str, tuple[Kind, ...]] = {
    "recap_time": KINDS,
    "timezone": KINDS,
    "weekly_day": ("weekly",),
    "monthly_day": ("monthly",),
}
_SWITCHES: dict[str, Kind] = {"weekly_recap": "weekly", "monthly_recap": "monthly"}

type _Key = tuple[int, Kind]  # the guild and which recap


class Poster(Protocol):
    async def post(self, guild_id: int, view: RecapView) -> None:
        """Raises a UserError if it could not be sent."""


def last_due(kind: Kind, now: float, tz: str, day: int, at: str) -> float:
    """The latest moment a recap was due, which can be `now`. `at` is like "21:00"."""
    return max(due for due in _due_around(kind, now, tz, day, at) if due <= now)


def next_due(kind: Kind, now: float, tz: str, day: int, at: str) -> float:
    return min(due for due in _due_around(kind, now, tz, day, at) if due > now)


def period_of(kind: Kind, due: float, tz: str) -> tuple[float, float]:
    """What a recap that is due then is about: the seven days before, or the last whole month."""
    zone = ZoneInfo(tz)
    local = datetime.fromtimestamp(due, zone)
    if kind == "weekly":
        return (local - timedelta(days=7)).replace(fold=0).timestamp(), due
    until = datetime(local.year, local.month, 1, tzinfo=zone)
    since = datetime(*_month_after(local, -1), 1, tzinfo=zone)
    return since.timestamp(), until.timestamp()


def _due_around(kind: Kind, now: float, tz: str, day: int, at: str) -> list[float]:
    """Some moments before and after `now`, at least one of each."""
    zone = ZoneInfo(tz)
    today = datetime.fromtimestamp(now, zone).date()
    if kind == "weekly":
        this = today - timedelta(days=(today.weekday() - day) % 7)
        days = [this + timedelta(days=7 * weeks) for weeks in (-1, 0, 1)]
    else:
        days = [date(*_month_after(today, months), day) for months in (-1, 0, 1)]
    hour, minute = map(int, at.split(":"))
    # A time that is left out when the clock changes becomes a later one. Of one that comes twice
    # it is the first.
    return [datetime(d.year, d.month, d.day, hour, minute, tzinfo=zone).timestamp() for d in days]


def _month_after(day: date, months: int) -> tuple[int, int]:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return year, month + 1


class Recaps:
    """What was sent last is kept in the database, so that nothing is sent twice."""

    def __init__(
        self,
        commands: Commands,
        stats: Stats,
        settings: Settings,
        meta: Meta,
        poster: Poster,
        guild_ids: Callable[[], list[int]],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._commands = commands
        self._stats = stats
        self._settings = settings
        self._meta = meta
        self._poster = poster
        self._guild_ids = guild_ids
        self._clock = clock
        # Until when each was dealt with: sent, too late or without a song.
        self._done: dict[_Key, float] = {}
        self._restarted: set[_Key] = set()  # the times were changed: go on from now
        self._told: dict[_Key, float] = {}  # which due one has failed, as the log has it
        self._retry_at: dict[_Key, float] = {}
        self._changed = asyncio.Event()
        commands.bus.subscribe(self._on_event)

    async def run(self) -> None:
        """Goes on until it is cancelled."""
        while True:
            self._changed.clear()
            seconds = await self.check_all()
            try:
                async with asyncio.timeout(seconds):
                    await self._changed.wait()
            except TimeoutError:
                pass

    async def check_all(self) -> float:
        """Send what is due. Gives after how many seconds to look again."""
        now = self._clock()
        wakes = [now + MAX_SLEEP]
        for guild_id in self._guild_ids():
            for kind in KINDS:
                try:
                    wakes += await self._check(guild_id, kind, now)
                except Exception:
                    logger.exception("could not look after the recaps of guild %s", guild_id)
                    wakes.append(now + RETRY_SECONDS)
        return max(_MIN_SLEEP, min(wakes) - self._clock())

    async def view(self, guild_id: int, kind: Kind) -> RecapView | None:
        """The recap as it would be now. None: no song was played."""
        return await self._view(guild_id, kind, self._clock())

    async def send(self, guild_id: int, kind: Kind, actor: Actor) -> None:
        """Send view(), whatever the times are. Raises a UserError if that fails."""
        with self._commands.recorded("send_recap", guild_id, actor):
            if self._settings.get(guild_id, "recap_channel") is None:
                raise UserError(f"🔕 {_NAMES[kind]} gönderilemedi: {_NO_CHANNEL}")
            view = await self.view(guild_id, kind)
            if view is None:
                raise UserError(_EMPTY)
            await self._poster.post(guild_id, view)

    def next_due(self, guild_id: int, kind: Kind) -> float | None:
        """When the next one comes. None: they are switched off."""
        if not self._settings.get(guild_id, f"{kind}_recap"):
            return None
        return next_due(kind, self._clock(), *self._times(guild_id, kind))

    def _on_event(self, event: Event) -> None:
        if event.kind != "setting_changed":
            return
        key, value = event.data["key"], event.data["value"]
        restarted = _TIMES.get(key, ())
        if key in _SWITCHES and value:
            restarted = (_SWITCHES[key],)
        self._restarted |= {(event.guild_id, kind) for kind in restarted}
        if key == "recap_channel":  # perhaps that was what was wrong
            for kind in KINDS:
                self._retry_at.pop((event.guild_id, kind), None)
        if restarted or key in _SWITCHES or key == "recap_channel":
            self._changed.set()

    def _times(self, guild_id: int, kind: Kind) -> tuple[str, int, str]:
        keys = ("timezone", f"{kind}_day", "recap_time")
        return tuple(self._settings.get(guild_id, key) for key in keys)

    async def _check(self, guild_id: int, kind: Kind, now: float) -> list[float]:
        """Gives when to look again for this one."""
        key = (guild_id, kind)
        if key in self._restarted or await self._last(key) is None:
            await self._keep(key, now)
            self._restarted.discard(key)
        if not self._settings.get(guild_id, f"{kind}_recap"):
            return []
        times = self._times(guild_id, kind)
        coming = [next_due(kind, now, *times)]
        due = last_due(kind, now, *times)
        if due <= self._done[key]:
            return coming
        if now - due > GRACE[kind]:
            await self._keep(key, due)
            self._tell("missed", key, "zamanında gönderilemedi, artık geç olduğu için atlandı.")
            return coming
        if (retry_at := self._retry_at.get(key, 0.0)) > now:
            return [*coming, retry_at]
        if await self._send_due(key, due):
            return coming
        # Without a channel only choosing one helps, which wakes us up.
        return [*coming, self._retry_at[key]] if key in self._retry_at else coming

    async def _send_due(self, key: _Key, due: float) -> bool:
        """Gives whether it is dealt with."""
        guild_id, kind = key
        has_channel = self._settings.get(guild_id, "recap_channel") is not None
        if not has_channel and self._told.get(key) == due:
            return False
        view = await self._view(guild_id, kind, due)
        if view is None:
            await self._keep(key, due)
            self._tell("empty", key, "bu dönemde hiç şarkı çalınmadı, gönderilmedi.", "info")
            return True
        if not has_channel:
            self._tell_failure(key, due, _NO_CHANNEL, "warning")
            return False
        try:
            await self._poster.post(guild_id, view)
        except Exception as error:
            if not isinstance(error, UserError):
                logger.exception("could not send a recap")
            self._retry_at[key] = self._clock() + RETRY_SECONDS
            reason = str(error) if isinstance(error, UserError) else UNEXPECTED
            self._tell_failure(key, due, reason, "error")
            return False
        await self._keep(key, due)
        self._tell("sent", key, "gönderildi.", "info")
        return True

    async def _view(self, guild_id: int, kind: Kind, due: float) -> RecapView | None:
        tz = self._settings.get(guild_id, "timezone")
        since, until = period_of(kind, due, tz)
        report = await self._stats.report(guild_id, since, until, tz)
        before = await self._stats.summary(guild_id, period_of(kind, since, tz)[0], since, tz)
        return recap_view(kind, report, before, since, until, tz)

    async def _last(self, key: _Key) -> float | None:
        """Until when it was dealt with. None: this is the first start with recaps."""
        if key not in self._done:
            value = await self._meta.get(_record(key))
            if value is None:
                return None
            self._done[key] = float(value)
        return self._done[key]

    async def _keep(self, key: _Key, moment: float) -> None:
        # First in memory: if it cannot be saved, the message must not be sent again.
        self._done[key] = moment
        self._retry_at.pop(key, None)
        self._told.pop(key, None)
        try:
            await self._meta.set(_record(key), repr(moment))
        except Exception:
            logger.exception("could not save which recap was sent last")

    def _tell_failure(self, key: _Key, due: float, reason: str, level: str) -> None:
        """Only once for each recap, however often it is tried."""
        if self._told.get(key) != due:
            self._told[key] = due
            self._tell("not_sent", key, reason, level)

    def _tell(self, what: str, key: _Key, text: str, level: str = "warning") -> None:
        guild_id, kind = key
        name = _NAMES[kind]
        message = {
            "sent": f"📬 {name} {text}",
            "empty": f"📭 {name}: {text}",
            "missed": f"⌛ {name}: {text}",
            "not_sent": f"🔕 {name} gönderilemedi: {text}",
        }[what]
        self._commands.bus.emit(
            f"recap_{what}", redact(message), level=level, guild_id=guild_id, recap=kind
        )


def _record(key: _Key) -> str:
    return "recap:{}:{}".format(*key)
