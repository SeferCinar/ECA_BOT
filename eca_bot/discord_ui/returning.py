"""Brings the bot back to its voice channel after a restart or a new session of Discord.

A new session begins when Discord does not take up the old one after an outage. disnake has
forgotten all voice connections then, so the player has lost its output.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.events import Event
from eca_bot.core.texts import UNEXPECTED
from eca_bot.discord_ui.channels import (
    channel_name,
    has_joined,
    has_listeners,
    look_up_strangers,
    return_to,
    shown_channel,
)
from eca_bot.discord_ui.notices import Notices
from eca_bot.discord_ui.text import title_of
from eca_bot.player.player import Player
from eca_bot.storage.queues import Saved

logger = logging.getLogger(__name__)

MAX_AWAY = 30 * 60.0  # seconds; later than that nobody counts on the music any more
RECHECK_SECONDS = 1.0  # while Discord cannot be reached or has not sent the guild yet

_RETURNED = "▶️ Geri geldim, kaldığım yerden devam ediyorum: {}"
_QUEUE_WAITS = "Kuyruk duruyor, `/join` yazınca devam ederim."
_QUEUE_EMPTY = "📭 Kuyruk boş, ses kanalına geri dönmedim."
_TOO_LATE = "⌛ Yarım saatten uzun süre yoktum, ses kanalına geri dönmedim."
_CHANNEL_GONE = "❓ Çaldığım ses kanalı artık yok, geri dönmedim."
_NOBODY_THERE = "💤 **{}** kanalında kimse yok, geri dönmedim."


@dataclass(frozen=True, slots=True)
class _Note:
    """What was cut off in a guild."""

    channel_id: int | None
    since: float  # wall-clock time
    restart: bool  # of the bot; False: only the connection to Discord was lost


class Returner:
    """Knows where music was cut off, and goes back there once Discord is ready.

    Whoever ends the music on purpose in the meantime, or calls the bot, has the last word.
    """

    def __init__(
        self,
        bot: disnake.Client,
        commands: Commands,
        notices: Notices,
        saved: list[Saved],
        decided: Callable[[int], None],
    ) -> None:
        """`saved` is from the last run. `decided` is told each guild whose return is over: the
        bot is back, will not come, or was called by somebody."""
        self._bot = bot
        self._commands = commands
        self._notices = notices
        self._decided = decided
        self._notes = {
            each.guild_id: _Note(each.channel_id, each.saved_at, restart=True)
            for each in saved
            if each.active
        }
        self._returns: dict[int, tuple[_Note, asyncio.Task]] = {}  # going on, by guild
        self._tasks: set[asyncio.Task] = set()  # also those that were cancelled
        self._offline = False
        self._stopped = False
        commands.bus.subscribe(self._on_event)

    # --- What Discord and users do ---

    def on_disconnect(self) -> None:
        """disnake calls this for every failed attempt to connect too. The first note stays."""
        self._offline = True
        for player in self._commands.players:
            self._take_note(player)

    def on_resumed(self) -> None:
        """The old session goes on, and with it the voice connections."""
        self._offline = False
        self._notes = {guild_id: note for guild_id, note in self._notes.items() if note.restart}

    async def on_ready(self) -> None:
        """The start of the bot or a new session. Ends when every return is over."""
        if self._stopped:
            return
        self._offline = False
        # A return that is still going on works with a session that is over: it begins again.
        going_on = {guild_id: note for guild_id, (note, _) in self._returns.items()}
        due, self._notes = self._notes | going_on, {}
        for guild_id, note in due.items():
            if guild_id in self._returns:
                self._returns[guild_id][1].cancel()
            task = asyncio.create_task(self._return(guild_id, note))
            self._returns[guild_id] = note, task
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        if self._tasks:
            await asyncio.wait(self._tasks)

    def stop(self) -> None:
        """For the shutdown. What is going on stays undecided, so the next start tries again."""
        self._stopped = True
        for task in self._tasks:
            task.cancel()

    async def close(self) -> None:
        """stop(), and wait until nothing is connecting any more."""
        self.stop()
        if self._tasks:
            await asyncio.wait(self._tasks)

    def _on_event(self, event: Event) -> None:
        stopped = event.kind == "command" and event.data["action"] == "stop"
        if event.kind == "leave_wanted" or (stopped and "error" not in event.data):
            self._drop(event.guild_id)

    def _drop(self, guild_id: int) -> None:
        note = self._notes.pop(guild_id, None)
        going_on = self._returns.pop(guild_id, None)
        if going_on is not None:
            going_on[1].cancel()
        if note is not None or going_on is not None:
            self._decided(guild_id)

    def _take_note(self, player: Player) -> None:
        guild_id = player.guild_id
        if guild_id in self._notes or guild_id in self._returns or not player.snapshot().active:
            return
        guild = self._bot.get_guild(guild_id)
        # In none after a kick, even if disnake keeps its voice client for some more seconds.
        channel = shown_channel(guild) if guild is not None else None
        if channel is not None:
            self._notes[guild_id] = _new_note(channel.id)

    # --- Going back ---

    async def _return(self, guild_id: int, note: _Note) -> None:
        player, channel_id = self._commands.player(guild_id), None
        try:
            channel_id = await self._go_back(player, note)
        except Exception:
            logger.exception("going back to a voice channel failed unexpectedly")
            self._skip(player, UNEXPECTED, "error")
        del self._returns[guild_id]
        self._decided(guild_id)
        # A connection that was just made does not outlive a new session. disnake may know that
        # session's guild already, which does not show the bot, so the guild is not asked.
        if self._offline and channel_id is not None and player.snapshot().active:
            self._notes[guild_id] = _new_note(channel_id)

    async def _go_back(self, player: Player, note: _Note) -> int | None:
        """Ends once it is decided. Returns the voice channel the bot is in then, if any."""
        while True:
            guild = self._bot.get_guild(player.guild_id)
            known = not self._offline and not (guild is not None and guild.unavailable)
            if known and guild is not None and await has_joined(guild, self._commands):
                here = shown_channel(guild)  # somebody was faster
                return here.id if here is not None else None
            if (reason := _reason_to_stay(player, note, guild, known)) is not None:
                self._skip(player, reason)
                return None
            if known:
                channel = guild.get_channel(note.channel_id)
                if await look_up_strangers(channel):
                    continue  # it took time, and there may be only bots
                try:
                    if not await return_to(channel, self._commands):
                        continue  # somebody was faster
                    self._tell_returned(player)
                    return note.channel_id
                except UserError as error:
                    if not self._offline:  # else it could not work
                        self._skip(player, str(error), "warning")
                        return None
            await asyncio.sleep(RECHECK_SECONDS)

    def _tell_returned(self, player: Player) -> None:
        item = player.current
        if item is None:  # somebody cleared the queue while the bot was connecting
            return
        self._commands.bus.emit(
            "playback_returned",
            _RETURNED.format(item.track.title),
            guild_id=player.guild_id,
            op=item.id,
            track=item.track,
        )
        self._tell(player, _RETURNED.format(f"**{title_of(item.track)}**"))

    def _skip(self, player: Player, reason: str, level: str = "info") -> None:
        self._commands.bus.emit("return_skipped", reason, level=level, guild_id=player.guild_id)
        if player.queue.items:
            self._tell(player, f"{reason} {_QUEUE_WAITS}")

    def _tell(self, player: Player, text: str) -> None:
        """Where the card is. After a restart that is often nowhere, until the first command."""
        if self._notices.has_place(player.guild_id, "card_channel"):
            self._notices.post(player.guild_id, text, setting="card_channel")


def _new_note(channel_id: int) -> _Note:
    return _Note(channel_id, time.time(), restart=False)


def _reason_to_stay(
    player: Player, note: _Note, guild: disnake.Guild | None, known: bool
) -> str | None:
    """Why the bot does not go back, for the user. `known`: Discord has told what the guild and
    its channels are like now."""
    if not player.snapshot().items:
        return _QUEUE_EMPTY
    if time.time() - note.since > MAX_AWAY:
        return _TOO_LATE
    if not known:
        return None
    channel = guild.get_channel(note.channel_id) if guild is not None else None
    if channel is None:
        return _CHANNEL_GONE
    if has_listeners(channel) is False:
        return _NOBODY_THERE.format(channel_name(channel))
    return None
