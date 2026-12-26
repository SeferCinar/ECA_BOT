"""Messages that no command is waiting for."""

import asyncio
import logging
import time
from dataclasses import dataclass

import aiohttp
import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.events import Event
from eca_bot.core.settings import Settings
from eca_bot.discord_ui.channels import NotKnownYet, chosen_channel
from eca_bot.discord_ui.replies import DISCORD_ERRORS, NO_MENTIONS
from eca_bot.discord_ui.text import safe, title_of
from eca_bot.storage.library import name_of

logger = logging.getLogger(__name__)

KINDS = ("playback_halted", "voice_lost", "autoplay_failed")  # events that are posted
# How the saving of one song ended.
SAVE_KINDS = ("track_saved", "save_failed")
# These are for every guild. The newest replaces the others, and one that nobody could get is kept:
# an alert comes only once a day.
YOUTUBE_KINDS = ("youtube_alert", "youtube_recovered", "cookies_changed")
# Settings that name the only channel for their notices: without it nobody wants them.
ONLY_CHOSEN = ("leave_channel",)
RETRY_SECONDS = 5.0
RETRY_LIMIT = 300.0  # an older notice helps nobody
_NETWORK_ERRORS = (OSError, aiohttp.ClientError)

_Topic = tuple[int, str | None, bool, str | None]  # guild, setting, "about YouTube", song


@dataclass(eq=False, slots=True)
class _News:
    """About YouTube: the same for every guild."""

    kind: str
    reason: str | None
    posted: bool = False  # in one guild at least


@dataclass(eq=False, slots=True)
class _Notice:
    guild_id: int
    text: str
    setting: str | None
    mention: int | None
    created: float
    kind: str | None = None  # of the event it tells about, if there is one
    news: _News | None = None
    song: str | None = None  # the id of the only queue item it is about
    was_kept: bool = False  # it failed before, which the log has

    @property
    def topic(self) -> _Topic:
        """A newer notice takes the place of one with the same topic."""
        return self.guild_id, self.setting, self.news is not None, self.song


def _save_text(event: Event) -> str:
    track = event.data["track"]
    if event.kind == "track_saved":  # whole, as it is what to type to hear the file
        return f"💾 Kütüphaneye kaydedildi: **{safe(name_of(track), 400)}**"
    return f"⚠️ Kütüphaneye kaydedilemedi: **{title_of(track)}**\n{event.data['reason']}"


class Notices:
    """Posts them in the channel chosen for them, or where the last command was written.

    The outage that a notice is about often keeps it from being sent as well. The latest one of
    each topic is then sent once Discord can be reached again.
    """

    def __init__(self, bot: disnake.Client, commands: Commands, settings: Settings) -> None:
        self._bot = bot
        self._commands = commands
        self._settings = settings
        self._channels: dict[int, disnake.abc.Messageable] = {}
        self._running = False
        self._subscribed = False
        self._posts: set[asyncio.Task] = set()
        self._unsent: dict[_Topic, _Notice] = {}
        self._retrying: asyncio.Task | None = None
        self._kept: dict[int, _Notice] = {}  # about YouTube, until there is a place, by guild
        self._latest: _News | None = None
        self._aware: set[int] = set()  # guilds that were told of a problem with YouTube
        self._returned: dict[int, float] = {}  # when playback did last, by guild

    def start(self) -> None:
        self._running = True
        if not self._subscribed:  # there is no way to unsubscribe
            self._subscribed = True
            self._commands.bus.subscribe(self._on_event)

    def stop(self) -> None:
        self._running = False
        self._unsent.clear()
        self._kept.clear()
        if self._retrying is not None:
            self._retrying.cancel()

    def use(self, guild_id: int, channel: disnake.abc.Messageable) -> None:
        self._channels[guild_id] = channel
        self._post_kept(guild_id)

    def on_connected(self) -> None:
        """Discord can be reached again, which may be all that was missing."""
        for guild_id in list(self._kept):
            self._post_kept(guild_id)

    def has_place(self, guild_id: int, setting: str) -> bool:
        """Is there any channel for a notice with this `setting`? After a restart none is known
        until somebody uses a command."""
        if self._settings.get(guild_id, setting) is not None:
            return True
        return setting not in ONLY_CHOSEN and guild_id in self._channels

    def post(
        self, guild_id: int, text: str, *, setting: str | None = None, mention: int | None = None
    ) -> None:
        """Send `text` to the channel that `setting` names, or to that of the last command unless
        the setting is one of ONLY_CHOSEN.

        `mention` is the id of the only user who is pinged. Nobody has to wait for this: what
        cannot be sent anywhere becomes the event "notice_not_sent".
        """
        self._start_post(_Notice(guild_id, text, setting, mention, time.monotonic()))

    def _start_post(self, notice: _Notice) -> None:
        if not self._running:
            return
        self._unsent.pop(notice.topic, None)
        task = asyncio.create_task(self._post(notice))
        self._posts.add(task)
        task.add_done_callback(self._posts.discard)

    def _on_event(self, event: Event) -> None:
        now = time.monotonic()
        if event.kind in KINDS:
            self._start_post(_Notice(event.guild_id, event.message, None, None, now, event.kind))
        elif event.kind in SAVE_KINDS:
            notice = _Notice(event.guild_id, _save_text(event), None, None, now, song=event.op)
            self._start_post(notice)
        elif event.kind == "playback_returned":
            self._returned[event.guild_id] = now
        elif event.kind in YOUTUBE_KINDS:
            self._tell_about_youtube(event, now)
        elif event.kind == "youtube_news_withdrawn":
            self._latest = None  # what waits for its next attempt is outdated now
            self._kept.clear()
        elif event.kind == "setting_changed" and event.data["key"] == "alert_channel":
            self._post_kept(event.guild_id)

    def _tell_about_youtube(self, event: Event, now: float) -> None:
        self._latest = news = _News(event.kind, event.data["reason"])
        is_end = event.kind == "youtube_recovered"
        for guild in self._bot.guilds:
            mention = None
            if event.kind == "youtube_alert":
                mention = self._settings.get(guild.id, "alert_user")
            notice = _Notice(
                guild.id, event.message, "alert_channel", mention, now, event.kind, news
            )
            waiting = [self._unsent.pop(notice.topic, None), self._kept.pop(guild.id, None)]
            if is_end and not event.data["told"]:
                continue  # nobody knows of the problem
            # Who was told before a restart is not known, so then everybody hears of the end.
            if is_end and any(waiting) and self._aware and guild.id not in self._aware:
                continue  # nobody there does
            self._start_post(notice)

    def _post_kept(self, guild_id: int) -> None:
        if (notice := self._kept.pop(guild_id, None)) is not None:
            notice.created = time.monotonic()  # it gets the whole time for its attempts again
            self._start_post(notice)

    async def _post(self, notice: _Notice) -> None:
        try:
            await self._send(notice)
        except (*_NETWORK_ERRORS, NotKnownYet) as error:
            quiet = isinstance(error, NotKnownYet) or notice.was_kept
            level = logging.DEBUG if quiet else logging.WARNING
            logger.log(level, "could not post a notice yet: %r", error)
            waiting = self._unsent.get(notice.topic)
            if not self._running or (waiting and waiting.created > notice.created):
                return
            if self._is_outdated(notice):
                return
            self._unsent[notice.topic] = notice
            if self._retrying is None or self._retrying.done():
                self._retrying = asyncio.create_task(self._retry())

    async def _retry(self) -> None:
        while self._unsent:
            await asyncio.sleep(RETRY_SECONDS)
            for topic, notice in list(self._unsent.items()):
                if self._is_outdated(notice):
                    logger.debug("dropped a notice that is no longer true")
                elif time.monotonic() - notice.created < RETRY_LIMIT:
                    try:
                        await self._send(notice)
                    except (*_NETWORK_ERRORS, NotKnownYet):
                        continue
                else:
                    self._give_up(notice)
                if self._unsent.get(topic) is notice:  # else there is a newer one
                    del self._unsent[topic]

    def _is_outdated(self, notice: _Notice) -> bool:
        """It says that the music has stopped, but the bot has come back by itself since. Or there
        is something newer about YouTube."""
        if notice.news is not None:
            return notice.news is not self._latest
        returned = self._returned.get(notice.guild_id)
        return notice.kind == "voice_lost" and returned is not None and notice.created <= returned

    async def _send(self, notice: _Notice) -> None:
        """Raises only what a later attempt may not run into."""
        text, mentions = notice.text, NO_MENTIONS
        if notice.mention is not None:
            text = f"<@{notice.mention}> {text}"
            mentions = disnake.AllowedMentions(
                everyone=False,
                roles=False,
                users=[disnake.Object(notice.mention)],
                replied_user=False,
            )
        for channel in self._places(notice):
            try:
                await channel.send(text, allowed_mentions=mentions)
                if notice.news is not None:
                    self._was_posted(notice.guild_id, notice.news)
                return
            except _NETWORK_ERRORS:
                raise
            except DISCORD_ERRORS as error:
                level = logging.DEBUG if notice.was_kept else logging.WARNING
                logger.log(level, "could not post a notice: %s", error)
        self._give_up(notice)

    def _was_posted(self, guild_id: int, news: _News) -> None:
        if news.kind == "youtube_recovered" or news.reason is None:
            self._aware.discard(guild_id)
        else:
            self._aware.add(guild_id)
        if not news.posted:
            news.posted = True
            self._commands.bus.emit(
                "youtube_news_posted",
                "📨 YouTube haberi Discord'a yazıldı.",
                level="debug",
                about=news.kind,
                reason=news.reason,
            )

    def _places(self, notice: _Notice) -> list[disnake.abc.Messageable]:
        """The channels to try, as they are now."""
        places = []
        if notice.setting is not None:
            chosen = chosen_channel(self._bot, self._settings, notice.guild_id, notice.setting)
            places.append(chosen)
        if notice.setting not in ONLY_CHOSEN:
            places.append(self._channels.get(notice.guild_id))
        return list({place.id: place for place in places if place is not None}.values())

    def _give_up(self, notice: _Notice) -> None:
        if notice.news is not None:
            if self._running and not self._is_outdated(notice):
                if not notice.was_kept:
                    logger.info("a notice about YouTube waits for the next command")
                notice.was_kept = True
                self._kept[notice.guild_id] = notice
            return
        self._commands.bus.emit(
            "notice_not_sent",
            f"🔕 Bildirim gönderilemedi: {notice.text}",
            level="warning",
            guild_id=notice.guild_id,
        )
