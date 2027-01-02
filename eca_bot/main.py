"""Starts the bot, and ends it in a fixed order."""

import asyncio
import logging
import os
import signal
import sqlite3
import sys
import threading
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

import disnake
from aiohttp import web
from disnake.ext import commands as ext

from eca_bot.config import Config
from eca_bot.core import lrclib
from eca_bot.core.blocks import Blocks
from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.favorites import Favorites
from eca_bot.core.keeper import Keeper
from eca_bot.core.lyrics import LyricsFinder
from eca_bot.core.picks import Picks
from eca_bot.core.playlists import Playlists
from eca_bot.core.recaps import Recaps
from eca_bot.core.redact import redact
from eca_bot.core.settings import Settings
from eca_bot.core.sources import Sources
from eca_bot.core.suggestions import Suggestions
from eca_bot.discord_ui.bot import Bot
from eca_bot.discord_ui.channels import bot_channel, stop_look_ups
from eca_bot.discord_ui.cog import MusicCog
from eca_bot.discord_ui.fun_cog import FunCog
from eca_bot.discord_ui.idle import IdleWatcher
from eca_bot.discord_ui.library_cog import LibraryCog
from eca_bot.discord_ui.panel import PanelDiscord
from eca_bot.discord_ui.presence import Presence
from eca_bot.discord_ui.recap_post import RecapPoster
from eca_bot.discord_ui.replies import DISCORD_ERRORS
from eca_bot.discord_ui.returning import Returner
from eca_bot.discord_ui.settings_cog import SettingsCog
from eca_bot.logs import log_events, set_up_logging
from eca_bot.player.player import Player
from eca_bot.player.ticker import Ticker
from eca_bot.storage.db import BrokenDatabase, CopyFailed, Database, NewerDatabase
from eca_bot.storage.events import Events
from eca_bot.storage.files import DATABASE, require_writable, set_aside
from eca_bot.storage.history import History
from eca_bot.storage.library import Library
from eca_bot.storage.marks import MarkStore
from eca_bot.storage.meta import Meta
from eca_bot.storage.playlists import PlaylistStore
from eca_bot.storage.queues import QueueStore
from eca_bot.storage.recorder import Recorder
from eca_bot.storage.settings import SettingsStore
from eca_bot.storage.stats import Stats
from eca_bot.storage.taste import Taste
from eca_bot.storage.v1_import import SHOWN, import_v1
from eca_bot.web.catalog import Catalog
from eca_bot.web.interfaces import Parts
from eca_bot.web.live import LIVE
from eca_bot.web.server import serve
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.health import Health

logger = logging.getLogger(__name__)

SHUTDOWN_SECONDS = 8.0  # Docker kills the bot some seconds later
# Of the steps of the shutdown, in their order.
LIMITS = {
    "cards": 1.5,
    "session": 0.4,
    "players": 1.5,
    "commands": 0.3,
    "youtube": 1.0,
    "recorder": 1.0,
    "database": 0.3,
    "bot": 1.0,
    "web": 0.4,
}


def make_bot() -> ext.InteractionBot:
    intents = disnake.Intents.none()
    intents.guilds = True
    intents.voice_states = True
    return Bot(intents=intents)  # syncs its commands globally


class App:
    """All parts of the bot. Those that do not exist yet are None."""

    def __init__(
        self, config: Config, make_bot: Callable[[], ext.InteractionBot] = make_bot
    ) -> None:
        self._config = config
        self._make_bot = make_bot
        self.bus = EventBus()
        self.database: Database | None = None
        self.recorder: Recorder | None = None
        self.youtube: YouTube | None = None
        self.health: Health | None = None
        self.commands: Commands | None = None
        self.keeper: Keeper | None = None
        self.bot: ext.InteractionBot | None = None
        self.cog: MusicCog | None = None
        self.returner: Returner | None = None
        self.idle: IdleWatcher | None = None
        self.presence: Presence | None = None
        self.web: web.AppRunner | None = None
        self.ready = False  # the gateway is
        self._was_ready = asyncio.Event()  # at least once
        self._ticking: asyncio.Task | None = None
        self._watching: asyncio.Task | None = None  # over YouTube
        self._importing: asyncio.Task | None = None  # the data of v1
        self._recapping: asyncio.Task | None = None  # every week and month
        self._connecting = False

    async def run(
        self, stop: asyncio.Event, on_closing: Callable[[int], None] = lambda code: None
    ) -> int:
        """Run until `stop` is set or something fails. Returns the exit code, which
        `on_closing` learns as soon as it is known."""
        living = asyncio.create_task(self._live())
        stopping = asyncio.create_task(stop.wait())
        await asyncio.wait({living, stopping}, return_when=asyncio.FIRST_COMPLETED)
        stopping.cancel()
        code = 0 if stop.is_set() else 1
        on_closing(code)
        if stop.is_set():
            logger.info("👋 Bot kapanıyor.")
        if living.done():
            _explain(living)
        elif not self._connecting:  # else the gateway is still needed, to leave voice channels
            living.cancel()
            await asyncio.wait({living}, timeout=0.3)
        await self._shut_down()
        living.cancel()
        await asyncio.wait({living}, timeout=0.2)
        if living.done() and not living.cancelled():
            living.exception()  # it was told, or came from closing the bot
        return code

    async def _live(self) -> None:
        """Start everything, then stay connected."""
        config = self._config
        log_events(self.bus)
        moved = await self._open_database()
        settings = Settings(SettingsStore(self.database), self.bus)
        await settings.load()
        self.recorder = Recorder(self.database, self.bus, keep_days=settings.log_days)
        await self.recorder.start()
        if moved is not None:
            self.bus.emit(
                "database_replaced",
                f"🗄️ Veritabanı bozuktu, yenisi açıldı. Eski dosya duruyor: {moved}",
                level="error",
                file=moved,
            )

        self.youtube = YouTube(self.bus, cookies=config.cookies, pot_url=config.pot_url)
        self.health = Health(self.youtube, self.bus, Meta(self.database), config.cookies)
        await self.health.load()  # the panel shows it, also without Discord
        _check_cookies(config)
        self._watching = asyncio.create_task(self._watch_youtube())
        library = Library(_music_folder(config))
        await asyncio.to_thread(library.remove_leftovers)
        self._importing = asyncio.create_task(self._import_v1(library))
        sources = Sources(self.youtube, library)
        marks = MarkStore(self.database)
        blocks = Blocks(marks)
        await blocks.load()
        self.commands = Commands(
            self.youtube,
            self.bus,
            lambda guild_id: Player(
                guild_id, sources, self.bus, is_blocked=partial(blocks.has, guild_id)
            ),
            settings,
            library,
            blocks,
        )
        self.keeper = Keeper(
            self.commands, QueueStore(self.database), self._voice_channel_of, self.bus
        )
        saved = await self.keeper.restore()
        self.keeper.start()
        ticker = Ticker(lambda: self.commands.players, self.bus)
        self._ticking = asyncio.create_task(ticker.run())

        self.bot = self._make_bot()
        self.bot.add_listener(self._on_unreachable, "on_unreachable")
        self.bot.add_listener(self._on_ready, "on_ready")
        self.bot.add_listener(self._on_resumed, "on_resumed")
        self.bot.add_listener(self._on_disconnect, "on_disconnect")
        self.bot.add_listener(self._on_guild_available, "on_guild_available")
        self.bot.add_listener(self._on_voice_state_update, "on_voice_state_update")
        for change in ("join", "remove", "update"):
            self.bot.add_listener(self._on_guilds_changed, f"on_guild_{change}")
        for change in ("create", "delete", "update"):
            self.bot.add_listener(self._on_channels_changed, f"on_guild_channel_{change}")
        events = Events(self.database, self.recorder)
        favorites = Favorites(self.commands, marks, library)
        history = History(self.database)
        playlists = Playlists(self.commands, PlaylistStore(self.database), self.youtube, library)
        suggestions = Suggestions(favorites, history, playlists, library)
        self.cog = MusicCog(
            self.bot, self.commands, settings, events, favorites, playlists, suggestions
        )
        self.bot.add_cog(self.cog)
        self.returner = Returner(
            self.bot, self.commands, self.cog.notices, saved, self.keeper.return_decided
        )
        self.idle = IdleWatcher(self.bot, self.commands, settings, self.cog.notices)
        self.presence = Presence(self.bot, self.commands)
        self.presence.start()
        stats = Stats(self.database)
        self.recaps = Recaps(
            self.commands,
            stats,
            settings,
            Meta(self.database),
            RecapPoster(self.bot, settings),
            lambda: [guild.id for guild in self.bot.guilds],
        )
        self._recapping = asyncio.create_task(self._send_recaps())
        self.bot.add_cog(SettingsCog(self.commands, settings, self.health, self.recaps))
        self.bot.add_cog(
            LibraryCog(
                self.commands,
                settings,
                history,
                stats,
                playlists,
                self.cog.cards,
                self.cog.notices,
            )
        )
        lyrics = LyricsFinder(self.youtube, lrclib.ask)
        self.bot.add_cog(FunCog(self.commands, favorites, lyrics, self.cog.cards, self.cog.notices))
        discord = PanelDiscord(
            self.bot,
            self.commands,
            lambda: self.ready,
            lambda guild_id: self._refresh_panel(guild_id, "voice"),
        )
        catalog = Catalog(history, library)
        parts = Parts(
            self.commands,
            settings,
            discord,
            catalog,
            self.youtube,
            self.health,
            events,
            playlists,
            history,
            library,
            favorites,
            blocks,
            stats,
            self.recaps,
            lyrics,
            Picks(Taste(self.database), marks, blocks, self.youtube, Meta(self.database)),
        )
        self.web = await serve(parts, config.port)
        await self.bot.login(config.token)
        self._connecting = True
        await self.bot.connect()

    async def _watch_youtube(self) -> None:
        await self._was_ready.wait()  # before that nobody could be told anything
        await self.health.run()

    async def _send_recaps(self) -> None:
        await self._was_ready.wait()  # before that the servers are not known
        await self.recaps.run()

    async def _import_v1(self, library: Library) -> None:
        """Has something to do only if there is data that no earlier start has imported."""
        await self._was_ready.wait()  # before that the servers are not known
        folder, guild_ids = self._config.data_dir / "v1", [guild.id for guild in self.bot.guilds]
        done = await import_v1(folder, self.database, library, guild_ids)
        if done is None:
            return
        message = (
            f"📦 v1 verisi aktarıldı: {done.plays} çalma, "
            f"{done.playlists} liste, {done.songs} şarkı"
        )
        if done.missing:  # the log has their names already
            message += f"; {len(done.missing)} şarkı alınamadı"
        self.bus.emit(
            "v1_imported",
            message,
            level="warning" if done.missing else "info",
            plays=done.plays,
            playlists=done.playlists,
            songs=done.songs,
            missing=len(done.missing),
            names=done.missing[:SHOWN],
        )

    async def _open_database(self) -> str | None:
        """Returns the new name of the old file if that was broken."""
        folder = self._config.data_dir
        require_writable(folder)
        path = folder / DATABASE
        try:
            try:
                self.database = await Database.open(path)
                return None
            except BrokenDatabase as error:
                moved = set_aside(path)
                logger.error("the database was broken (%s), it is now %s", error, moved.name)
            self.database = await Database.open(path)
            return moved.name
        except NewerDatabase as error:
            raise UserError(
                f"❌ Veritabanı botun daha yeni bir sürümüne ait: {path.absolute()}. "
                "Botun yeni sürümünü kur ya da bu dosyayı başka bir yere taşı."
            ) from error
        except CopyFailed as error:
            raise UserError(
                f"❌ Veritabanı yeni sürüme geçirilmedi, çünkü önce kopyası alınamadı: {error}. "
                "Veriler olduğu gibi duruyor; diskte yer olduğundan emin olup yeniden başlat."
            ) from error
        except (sqlite3.Error, OSError) as error:
            raise UserError(f"❌ Veritabanı açılamadı: {path.absolute()}: {error}") from error

    # --- Gateway ---

    def _voice_channel_of(self, guild_id: int) -> int | None:
        guild = self.bot.get_guild(guild_id) if self.bot is not None else None
        channel = bot_channel(guild) if guild is not None else None
        return channel.id if channel is not None else None

    async def _on_unreachable(self, reason: str, seconds: int) -> None:
        """At the start only, see Bot."""
        reason = redact(reason)
        self.bus.emit(
            "discord_unreachable",
            f"🔌 Discord'a ulaşılamıyor, {seconds} saniye sonra yeniden denenecek: {reason}",
            level="warning",
            error=reason,
            seconds=seconds,
        )

    async def _on_ready(self) -> None:
        self._set_ready(True)
        self._was_ready.set()
        logger.info("✅ Discord'a bağlanıldı: %s, %d sunucu", self.bot.user, len(self.bot.guilds))
        self.idle.on_connected()
        self.cog.notices.on_connected()
        self.presence.on_ready()
        await self.returner.on_ready()

    async def _on_resumed(self) -> None:
        self._set_ready(True)
        logger.info("✅ Discord bağlantısı geri geldi.")
        self.returner.on_resumed()
        self.idle.on_connected()
        self.cog.notices.on_connected()
        self.presence.on_resumed()

    async def _on_disconnect(self) -> None:
        if self.ready:
            logger.info("🔌 Discord bağlantısı koptu, yeniden bağlanılıyor.")
        self._set_ready(False)
        self.returner.on_disconnect()
        self.idle.on_disconnect()
        self.presence.on_disconnect()

    def _set_ready(self, ready: bool) -> None:
        self.ready = ready
        self._refresh_panel(0, "voice")
        if ready:
            self._refresh_panel(0, "guilds")

    def _refresh_panel(self, guild_id: int, part: str) -> None:
        self.web.app[LIVE].refresh(guild_id, part)

    async def _on_guild_available(self, guild: disnake.Guild) -> None:
        self.idle.update(guild)
        self._refresh_panel(guild.id, "voice")
        self._refresh_panel(0, "guilds")  # only now it has a name

    async def _on_guilds_changed(self, *guilds: disnake.Guild) -> None:
        self._refresh_panel(0, "guilds")

    async def _on_channels_changed(self, *channels: disnake.abc.GuildChannel) -> None:
        self._refresh_panel(channels[0].guild.id, "voice")

    async def _on_voice_state_update(
        self, member: disnake.Member, before: disnake.VoiceState, after: disnake.VoiceState
    ) -> None:
        self.idle.update(member.guild)
        self._refresh_panel(member.guild.id, "voice")

    # --- Shutdown ---

    async def _shut_down(self) -> None:
        self.ready = False
        if self.commands is not None:
            self.commands.stop()
        for part in (self.returner, self.idle, self.presence):
            if part is not None:
                part.stop()
        stop_look_ups()
        for task in (self._ticking, self._watching, self._importing, self._recapping):
            if task is not None:
                task.cancel()
        for name, part, close in (
            ("cards", self.cog, lambda: self.cog.close()),
            # What the players do from now on is no longer kept.
            ("session", self.keeper, lambda: self.keeper.close()),
            ("players", self.commands, self._detach_players),
            ("commands", self.commands, lambda: self.commands.close()),
            ("youtube", self.youtube, lambda: self.youtube.close()),
            # The last one that writes, so that it gets the events of all others.
            ("recorder", self.recorder, lambda: self.recorder.close()),
            ("database", self.database, lambda: self.database.close()),
            ("bot", self.bot, lambda: self.bot.close()),
            ("web", self.web, lambda: self.web.cleanup()),
        ):
            if part is not None:
                await _close(name, close)

    async def _detach_players(self) -> None:
        """And end what is still connecting. That can take longer, so no player waits for it."""
        returns = [self.returner.close()] if self.returner is not None else []
        await asyncio.gather(*returns, *(player.detach() for player in self.commands.players))


async def _close(name: str, close: Callable[[], Awaitable[None]]) -> None:
    """One step of the shutdown. Whatever happens in it, the next one gets its turn."""

    async def work() -> None:
        await close()

    task, limit = asyncio.create_task(work()), LIMITS[name]
    await asyncio.wait({task}, timeout=limit)
    if not task.done():
        # Not waited for: it could ignore that.
        task.cancel()
        logger.warning("closing the %s took longer than %g s", name, limit)
    elif not task.cancelled() and (error := task.exception()):
        logger.error("closing the %s failed", name, exc_info=error)


def _check_cookies(config: Config) -> None:
    try:
        with config.cookies.open("rb"):
            pass
    except OSError as error:
        # The path is used all the same: each new worker looks for the file again.
        logger.warning("🍪 YouTube çerezleri yok: %s: %s", config.cookies, error.strerror)


def _music_folder(config: Config) -> Path:
    """Created if it is missing, so that the owner sees where the files go."""
    folder = config.data_dir / "music"
    try:
        folder.mkdir(exist_ok=True)
    except OSError as error:
        logger.warning("📁 Müzik klasörü oluşturulamadı: %s: %s", folder, error.strerror)
    return folder


def _explain(ended: asyncio.Task) -> None:
    """Say why the bot ended by itself. Only what nobody expected needs a traceback."""
    error = None if ended.cancelled() else ended.exception()
    if error is None:
        logger.error("❌ Discord bağlantısı beklenmedik şekilde kapandı.")
    elif isinstance(error, UserError):
        logger.error("%s", error)
    elif isinstance(error, disnake.LoginFailure):
        logger.error("❌ Discord token'ı kabul etmedi, DISCORD_TOKEN değerini kontrol et.")
    elif isinstance(error, DISCORD_ERRORS):
        logger.error("❌ Discord'a bağlanılamadı: %s: %s", type(error).__name__, error)
    else:
        logger.error("❌ Bot beklenmeyen bir hata yüzünden durdu.", exc_info=error)


# --- Process ---


def stop_on_signals(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()

    def on_signal(number: int, frame: object) -> None:
        try:
            loop.call_soon_threadsafe(stop.set)
        except RuntimeError:
            pass  # the loop is closed, the bot is ending already

    for number in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(number, stop.set)
        except NotImplementedError:  # Windows
            signal.signal(number, on_signal)


def _limit_shutdown(code: int) -> None:
    """End the process in time whatever holds it: a blocked loop, a task or a thread."""
    timer = threading.Timer(SHUTDOWN_SECONDS, os._exit, (code,))
    timer.daemon = True
    timer.start()


async def _run(config: Config) -> int:
    stop = asyncio.Event()
    stop_on_signals(stop)
    return await App(config).run(stop, _limit_shutdown)


def main() -> None:
    set_up_logging(os.environ.get("DISCORD_TOKEN", "").strip())
    config = Config.from_env(os.environ)
    sys.exit(asyncio.run(_run(config)))
