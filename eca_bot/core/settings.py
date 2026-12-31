"""The settings of each guild and of the whole bot: which there are, what they may be, and what
they are now."""

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.redact import redact
from eca_bot.model import Actor
from eca_bot.player.audio import FILTERS
from eca_bot.player.player import MAX_CROSSFADE, MAX_VOLUME
from eca_bot.player.queue import LOOP_MODES
from eca_bot.storage.settings import SettingsStore

logger = logging.getLogger(__name__)

BOT = 0  # stands for a guild where something is about the whole bot; it never has a player

MAX_LEAVE_AFTER = 120  # minutes
MAX_LEAVE_MESSAGE = 500  # characters
MIN_LOG_DAYS, MAX_LOG_DAYS = 1, 90
MAX_MONTHLY_DAY = 28  # every month has it

# The chosen channels that get embeds, for which the bot needs one more right.
EMBED_CHANNELS = ("card_channel", "recap_channel")

_TIME_OF_DAY = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")


@dataclass(frozen=True, slots=True)
class Setting:
    name: str  # for users and in the log
    default: Any
    fits: Callable[[Any], bool]  # gets anything, also what somebody wrote into the database
    refusal: str
    of_the_bot: bool = False  # one value for all guilds, saved under BOT


def _up_to(most: int, least: int = 0) -> Callable[[Any], bool]:
    return lambda value: type(value) is int and least <= value <= most  # True is an int too


def _is_switch(value: Any) -> bool:
    return isinstance(value, bool)


def _is_id_or_none(value: Any) -> bool:
    return value is None or (type(value) is int and 0 < value < 2**63)


def _is_filter_or_none(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value in FILTERS)


def _is_message(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= MAX_LEAVE_MESSAGE


def _is_time_of_day(value: Any) -> bool:
    return isinstance(value, str) and _TIME_OF_DAY.fullmatch(value) is not None


def _is_timezone(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError, ValueError, OSError:  # OSError: the name of a folder
        return False
    return True


_SWITCH = "❌ Bu ayar yalnızca açık ya da kapalı olabilir!"
_CHANNEL = "❌ Geçersiz kanal!"

SETTINGS = {
    "volume": Setting(
        "Ses seviyesi", 50, _up_to(MAX_VOLUME), f"❌ Ses seviyesi 0-{MAX_VOLUME} arasında olmalı!"
    ),
    "crossfade": Setting(
        "Şarkı geçişi",
        6,
        _up_to(MAX_CROSSFADE),
        f"❌ Şarkı geçişi 0-{MAX_CROSSFADE} saniye arasında olmalı!",
    ),
    "normalize": Setting("Ses eşitleme", True, _is_switch, _SWITCH),
    "autoplay": Setting("Autoplay", False, _is_switch, _SWITCH),
    "loop": Setting(
        "Döngü",
        "off",
        lambda value: value in LOOP_MODES,
        f"❌ Geçersiz döngü modu! Seçenekler: {', '.join(LOOP_MODES)}",
    ),
    "filter": Setting(
        "Filtre",
        None,
        _is_filter_or_none,
        f"❌ Geçersiz filtre! Seçenekler: off, {', '.join(FILTERS)}",
    ),
    # Minutes alone in the voice channel; 0: never leave it.
    "leave_after": Setting(
        "Boş kanaldan ayrılma",
        5,
        _up_to(MAX_LEAVE_AFTER),
        f"❌ Ayrılma süresi 0-{MAX_LEAVE_AFTER} dakika arasında olmalı!",
    ),
    "leave_channel": Setting("Ayrılma mesajının kanalı", None, _is_id_or_none, _CHANNEL),
    "leave_message": Setting(
        "Ayrılma mesajı",
        "👋 **{channel}** kanalında {minutes} dakika kimse olmadığı için ayrıldım.",
        _is_message,
        f"❌ Ayrılma mesajı boş ya da {MAX_LEAVE_MESSAGE} karakterden uzun olamaz!",
    ),
    "card_channel": Setting("Kartın kanalı", None, _is_id_or_none, _CHANNEL),
    "alert_channel": Setting("Uyarı kanalı", None, _is_id_or_none, _CHANNEL),
    "alert_user": Setting("Uyarıda etiketlenen", None, _is_id_or_none, "❌ Geçersiz kullanıcı!"),
    "recap_channel": Setting("Özetlerin kanalı", None, _is_id_or_none, _CHANNEL),
    "recap_time": Setting(
        "Özetlerin saati",
        "21:00",
        _is_time_of_day,
        "❌ Geçersiz saat! 00:00 ile 23:59 arasında olmalı, örnek: `21:00`",
    ),
    "weekly_recap": Setting("Haftalık özet", True, _is_switch, _SWITCH),
    "weekly_day": Setting(
        "Haftalık özetin günü",
        6,  # Sunday; Monday is 0
        _up_to(6),
        "❌ Haftanın günü 0 (pazartesi) ile 6 (pazar) arasında olmalı!",
    ),
    "monthly_recap": Setting("Aylık özet", True, _is_switch, _SWITCH),
    "monthly_day": Setting(
        "Aylık özetin günü",
        1,
        _up_to(MAX_MONTHLY_DAY, 1),
        f"❌ Ayın günü 1-{MAX_MONTHLY_DAY} arasında olmalı!",
    ),
    "timezone": Setting(
        "Saat dilimi",
        "Europe/Istanbul",
        _is_timezone,
        "❌ Böyle bir saat dilimi yok! Örnek: `Europe/Istanbul`",
    ),
    # How long events are kept.
    "log_days": Setting(
        "Log saklama süresi",
        14,
        _up_to(MAX_LOG_DAYS, MIN_LOG_DAYS),
        f"❌ Loglar {MIN_LOG_DAYS}-{MAX_LOG_DAYS} gün saklanabilir!",
        of_the_bot=True,
    ),
}
GUILD_SETTINGS = {key: setting for key, setting in SETTINGS.items() if not setting.of_the_bot}


def check(key: str, value: Any) -> None:
    """Raises a UserError if there is no such setting or it cannot have this value."""
    if key not in SETTINGS:
        raise UserError(f"❌ Böyle bir ayar yok: {key[:50]}")
    if not SETTINGS[key].fits(value):
        raise UserError(SETTINGS[key].refusal)


def _home(guild_id: int, key: str) -> int:
    """Under which guild it is saved."""
    return BOT if SETTINGS[key].of_the_bot else guild_id


class Settings:
    """Reads come from memory, which never has a value that is not in the database.

    A setting of the whole bot is the same whatever guild is given.
    """

    def __init__(self, store: SettingsStore, bus: EventBus) -> None:
        self._store = store
        self._bus = bus
        self._values: dict[int, dict[str, Any]] = {}  # without those that were never set
        self._unread = False  # the database may have other values than we think
        self._changing = asyncio.Lock()

    async def load(self) -> None:
        """Called once, at the start. The bot can do without: what fails has its default."""
        try:
            stored = await self._store.load()
        except Exception:
            logger.exception("could not read the settings, all have their defaults")
            self._unread = True
            return
        for guild_id, values in stored.items():
            for key, value in values.items():
                if key in SETTINGS and SETTINGS[key].fits(value):
                    self._values.setdefault(guild_id, {})[key] = value
                else:
                    logger.warning("ignored the stored setting %s of guild %s", key, guild_id)

    def get(self, guild_id: int, key: str) -> Any:
        return self._values.get(_home(guild_id, key), {}).get(key, SETTINGS[key].default)

    async def log_days(self) -> int | None:
        """How long events are kept. None while what was saved cannot be read: the default could
        be less, and what is deleted by it does not come back."""
        if self._unread and "log_days" not in self._values.get(BOT, {}):
            try:
                stored = await self._store.load()
            except Exception:
                logger.warning("still could not read how long events are kept", exc_info=True)
                return None
            setting, value = SETTINGS["log_days"], stored.get(BOT, {}).get("log_days")
            known = value if setting.fits(value) else setting.default
            # Somebody may have set it in the meantime.
            self._values.setdefault(BOT, {}).setdefault("log_days", known)
        return self.get(BOT, "log_days")

    async def set(self, guild_id: int, key: str, value: Any, actor: Actor | None = None) -> None:
        await self.set_all(guild_id, {key: value}, actor)

    async def set_all(
        self, guild_id: int, values: dict[str, Any], actor: Actor | None = None
    ) -> None:
        """Raises a UserError if a value does not fit or they cannot be saved; all old ones stay.

        For Commands, which also gives them to the player. `actor` is for the events.
        """
        for key, value in values.items():
            check(key, value)
        # Shielded: a cancelled caller must not leave the new values only in the database.
        await asyncio.shield(self._change(guild_id, values, actor))

    async def _change(self, guild_id: int, values: dict[str, Any], actor: Actor | None) -> None:
        async with self._changing:  # in the order of the calls, so the last one stays
            changed: dict[int, dict[str, Any]] = {}  # by the guild they are saved under
            for key, value in values.items():
                if self._unread or value != self.get(guild_id, key):
                    changed.setdefault(_home(guild_id, key), {})[key] = value
            if not changed:
                return
            try:
                await self._store.save(changed)
            except Exception as error:
                logger.exception("could not save the settings %s", ", ".join(values))
                raise UserError("❌ Ayar kaydedilemedi, eskisi geçerli. Tekrar dene.") from error
            for home, saved in changed.items():
                self._values.setdefault(home, {}).update(saved)
        for home, saved in changed.items():
            for key, value in saved.items():
                self._tell_changed(home, key, value, actor)

    def _tell_changed(self, guild_id: int, key: str, value: Any, actor: Actor | None) -> None:
        who = actor.requester if actor else None
        self._bus.emit(
            "setting_changed",
            redact(
                f"⚙️ Ayar: {SETTINGS[key].name} = {shown(value)}{f' ({who.name})' if who else ''}"
            ),
            level="debug",  # the event of the command says the same
            guild_id=guild_id,
            key=key,
            value=value,
            via=actor.via if actor else None,
            user_id=who.id if who else None,
            user_name=who.name if who else None,
        )


def shown(value: Any) -> str:
    """The value of a setting as the log tells it."""
    if value is None:
        return "boş"
    if isinstance(value, bool):
        return "açık" if value else "kapalı"
    return str(value)
