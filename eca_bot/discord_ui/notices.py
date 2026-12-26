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

logger = logging.getLogger(__name__)

KINDS = ("playback_halted", "voice_lost", "autoplay_failed")  # events that are posted
# Settings that name the only channel for their notices: without it nobody wants them.
ONLY_CHOSEN = ("leave_channel",)
RETRY_SECONDS = 5.0
RETRY_LIMIT = 300.0  # an older notice helps nobody
_NETWORK_ERRORS = (OSError, aiohttp.ClientError)


@dataclass(eq=False, slots=True)
class _Notice:
    guild_id: int
    text: str
    setting: str | None
    mention: int | None
    created: float
    kind: str | None = None  # of the event it tells about, if there is one

    @property
    def topic(self) -> tuple[int, str | None]:
        """A newer notice takes the place of one with the same topic."""
        return self.guild_id, self.setting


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
        self._unsent: dict[tuple[int, str | None], _Notice] = {}  # by topic
        self._retrying: asyncio.Task | None = None
        self._returned: dict[int, float] = {}  # when playback did last, by guild

    def start(self) -> None:
        self._running = True
        if not self._subscribed:  # there is no way to unsubscribe
            self._subscribed = True
            self._commands.bus.subscribe(self._on_event)

    def stop(self) -> None:
        self._running = False
        self._unsent.clear()
        if self._retrying is not None:
            self._retrying.cancel()

    def use(self, guild_id: int, channel: disnake.abc.Messageable) -> None:
        self._channels[guild_id] = channel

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
        elif event.kind == "playback_returned":
            self._returned[event.guild_id] = now

    async def _post(self, notice: _Notice) -> None:
        try:
            await self._send(notice)
        except (*_NETWORK_ERRORS, NotKnownYet) as error:
            level = logging.DEBUG if isinstance(error, NotKnownYet) else logging.WARNING
            logger.log(level, "could not post a notice yet: %r", error)
            waiting = self._unsent.get(notice.topic)
            if not self._running or (waiting and waiting.created > notice.created):
                return
            self._unsent[notice.topic] = notice
            if self._retrying is None or self._retrying.done():
                self._retrying = asyncio.create_task(self._retry())

    async def _retry(self) -> None:
        while self._unsent:
            await asyncio.sleep(RETRY_SECONDS)
            for topic, notice in list(self._unsent.items()):
                if self._is_outdated(notice):
                    logger.debug("dropped a notice: the music plays again")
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
        """It says that the music has stopped, but the bot has come back by itself since."""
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
                return
            except _NETWORK_ERRORS:
                raise
            except DISCORD_ERRORS as error:
                logger.warning("could not post a notice: %s", error)
        self._give_up(notice)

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
        self._commands.bus.emit(
            "notice_not_sent",
            f"🔕 Bildirim gönderilemedi: {notice.text}",
            level="warning",
            guild_id=notice.guild_id,
        )
