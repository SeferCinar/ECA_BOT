"""Keeps the card of every guild up to date."""

import asyncio
import logging
from collections.abc import Callable
from functools import partial

import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.events import Event
from eca_bot.core.settings import Settings
from eca_bot.discord_ui.card import build_embed, card_buttons, stopped_embed
from eca_bot.discord_ui.channels import NotKnownYet, chosen_channel
from eca_bot.discord_ui.replies import DISCORD_ERRORS, NO_MENTIONS
from eca_bot.discord_ui.text import title_of
from eca_bot.model import QueueItem
from eca_bot.player.interfaces import State
from eca_bot.player.player import Player

logger = logging.getLogger(__name__)

MIN_INTERVAL = 1.0  # between two updates of a card
REFRESH_INTERVAL = 15.0  # moves the progress bar
RECHECK_INTERVAL = 2.0  # during an outage
REFUSED_INTERVAL = 60.0  # after Discord did not take the card, whatever the rights say
STOP_TIMEOUT = 3.0
REMOVE_TRIES = 20  # for an old card during an outage, one with each update of the new one
IN_SIGHT = 5  # a card this many messages up is still seen

_REFUSALS = (disnake.NotFound, disnake.Forbidden)  # trying again would not help


class CardManager:
    """One card per guild, in the channel chosen for it or else where music was last asked for."""

    def __init__(self, bot: disnake.Client, commands: Commands, settings: Settings) -> None:
        self._bot = bot
        self._commands = commands
        self._settings = settings
        self._cards: dict[int, _Card] = {}
        # Where a command was used last in a guild without a card.
        self._offered: dict[int, disnake.abc.Messageable] = {}
        self._running = False
        self._subscribed = False

    def start(self) -> None:
        self._running = True
        if not self._subscribed:  # there is no way to unsubscribe
            self._subscribed = True
            self._commands.bus.subscribe(self._on_event)

    async def stop(self) -> None:
        """Take the buttons off all cards. This never raises and takes STOP_TIMEOUT at most."""
        self._running = False
        cards = list(self._cards.values())
        self._cards.clear()
        try:
            async with asyncio.timeout(STOP_TIMEOUT):
                await asyncio.gather(*(card.finish() for card in cards), return_exceptions=True)
        except TimeoutError:
            logger.warning("the cards could not be finished within %g s", STOP_TIMEOUT)
        finally:
            for card in cards:
                card.cancel()

    def use(self, guild_id: int, channel: disnake.abc.Messageable) -> None:
        """Show the card in `channel` from now on, unless another one is chosen for it."""
        if not self._running:
            return
        card = self._card_of(guild_id)
        card.channel = channel
        card.rest_until = 0.0
        card.refresh()

    def offer(self, guild_id: int, channel: disnake.abc.Messageable) -> None:
        """A command was used in `channel`. That will do for a card that nobody has asked for, also
        for one of later."""
        card = self._cards.get(guild_id)
        if card is None:
            self._offered[guild_id] = channel
        elif card.channel is None:
            self.use(guild_id, channel)

    def _card_of(self, guild_id: int) -> _Card:
        card = self._cards.get(guild_id)
        if card is None:
            chosen = partial(chosen_channel, self._bot, self._settings, guild_id, "card_channel")
            card = self._cards[guild_id] = _Card(self._commands.player(guild_id), chosen)
            card.channel = self._offered.pop(guild_id, None)
        return card

    def _on_event(self, event: Event) -> None:
        if event.kind == "playback_returned" and self._running:
            self._card_of(event.guild_id).refresh()
            return
        card = self._cards.get(event.guild_id)
        if card is None:
            # Nobody used a command yet, but the panel can start music too.
            if self._running and event.kind == "player_changed":
                self._card_of(event.guild_id).refresh()
            return
        if event.kind == "track_failed":
            card.failure = f"**{title_of(event.data['track'])}**: {event.message}"
            card.failed_op = event.op
        elif event.kind == "play_ended":
            # Shown until the next play is over: that one often starts at once.
            if event.op != card.failed_op:
                card.failure = None
            card.failed_op = None
        elif event.kind == "setting_changed" and event.data["key"] == "card_channel":
            card.refused = None
            card.rest_until = 0.0
        # The first follows every change of the player, also the ends above. A block is none.
        elif event.kind not in ("player_changed", "blocks_changed"):
            return
        card.refresh()


class _Card:
    """A single task sends and edits, so nothing overlaps. It ends when there is nothing to do."""

    def __init__(
        self,
        player: Player,
        chosen: Callable[[], disnake.abc.Messageable | None],
    ) -> None:
        """`chosen` gives the channel that goes before `channel`, if there is one right now, or
        raises NotKnownYet."""
        # Of the last command. None: nobody has used one yet, music came from the panel or was
        # there before the bot started again.
        self.channel: disnake.abc.Messageable | None = None
        self._chosen = chosen
        self.refused: int | None = None  # the chosen channel that did not take the card
        self.rest_until = 0.0  # loop time, after no channel took the card
        self._place_known = True
        self.failure: str | None = None
        self.failed_op: str | None = None  # of the play that failed, until its end is announced
        self._player = player
        self._message: disnake.Message | None = None
        # Older ones that still have their buttons, and how often to try yet.
        self._leftovers: dict[disnake.Message, int] = {}
        self._shown: QueueItem | None = None  # None: the message says that playback is over
        self._waiting = 0  # songs in the queue, as the message was last sent
        self._state: State | None = None  # of the player, at the last attempt to show it
        self._changed = asyncio.Event()
        self._updating = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._finished = False
        self._failing = False

    def refresh(self) -> None:
        self._changed.set()
        if self._finished or (self._task is not None and not self._task.done()):
            return
        if self._has_news() or self._leftovers:
            self._task = asyncio.create_task(self._keep_up())

    def _has_news(self) -> bool:
        if self._player.current is not None or self._shown is not None:
            return True
        # Of a card that says that playback is over, only the length of the queue can change.
        return self._message is not None and self._waiting != len(self._player.queue.items)

    async def finish(self) -> None:
        """Show for good that playback is over. A message being sent just now is waited for."""
        self._finished = True
        async with self._updating:
            self.cancel()
            try:
                if self._message is not None and (self._shown is not None or self._waiting):
                    await self._message.edit(
                        embed=stopped_embed(), components=[], allowed_mentions=NO_MENTIONS
                    )
            finally:
                await self._remove_leftovers()

    def cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()

    async def _keep_up(self) -> None:
        while True:
            self._changed.clear()
            try:
                async with self._updating:
                    if not self._finished:
                        await self._remove_leftovers()
                        await self._update()
            except Exception as error:
                self._log(error)
            await asyncio.sleep(MIN_INTERVAL)
            if not await self._is_due():
                return

    async def _is_due(self) -> bool:
        """Wait until the card needs an update. False: not before the next event."""
        while not self._changed.is_set():
            if self._message is None:
                rest = self._rest()
                if self._player.current is None or (self._place_known and not rest):
                    return False
                await self._change_within(rest or RECHECK_INTERVAL)
                return True
            state = self._player.state
            if state is not self._state:
                return True
            if state is State.PLAYING:
                await self._change_within(REFRESH_INTERVAL - MIN_INTERVAL)
                return True
            if state is not State.RECONNECTING:
                return False
            # The end of an outage that the player did not notice is no event.
            await self._change_within(RECHECK_INTERVAL)
        return True

    async def _change_within(self, seconds: float) -> None:
        try:
            async with asyncio.timeout(seconds):
                await self._changed.wait()
        except TimeoutError:
            pass

    async def _update(self) -> None:
        if self._message is not None and not await self._is_well_placed():
            old = self._message
            self._forget()
            if not await self._remove(old):
                self._leftovers[old] = REMOVE_TRIES
        if self._message is not None:
            if not self._has_news():
                return
            try:
                await self._show(self._message.edit)
                return
            except disnake.NotFound as error:  # somebody deleted it
                self._log(error)
                self._forget()
        if self._player.current is not None and not self._rest():
            try:
                self._message = await self._send()
            except _REFUSALS:
                self.rest_until = asyncio.get_running_loop().time() + REFUSED_INTERVAL
                raise

    def _rest(self) -> float:
        """How long not to send a card yet, in seconds."""
        return max(0.0, self.rest_until - asyncio.get_running_loop().time())

    async def _send(self) -> disnake.Message | None:
        place = self._place(try_refused=True)
        if place is None:
            return None
        try:
            return await self._show(place.send)
        except _REFUSALS as error:
            if self.channel is None or place.id == self.channel.id:
                raise
            if place.id != self.refused:
                self._log(error)
            self.refused = place.id
            return await self._show(self.channel.send)

    def _place(self, *, try_refused: bool = False) -> disnake.abc.Messageable | None:
        """Where the card belongs. None: nowhere or not known yet, so it stays where it is.

        A chosen channel that refused the card is only tried again when a new message is due.
        """
        try:
            chosen = self._chosen()
        except NotKnownYet:
            self._place_known = False
            return None
        self._place_known = True
        if chosen is None:
            self.refused = None
        elif try_refused or chosen.id != self.refused:
            return chosen
        return self.channel

    async def _show(self, send) -> disnake.Message:
        """Send or edit with the state as it is at this moment."""
        song, self._state = self._player.current, self._player.state
        waiting = len(self._player.queue.items)
        message = await send(
            embed=build_embed(self._player, self.failure),
            components=card_buttons(self._player) if song is not None else [],
            allowed_mentions=NO_MENTIONS,
        )
        self._shown, self._waiting = song, waiting
        self._failing = False
        return message

    async def _is_well_placed(self) -> bool:
        song, message = self._player.current, self._message
        if song is None:
            return True
        place = self._place()
        if place is None:
            return True
        if message.channel.id != place.id:
            return False
        if song is self._shown:
            return True
        try:
            recent = [seen.id async for seen in place.history(limit=IN_SIGHT)]
        except DISCORD_ERRORS as error:
            logger.debug("could not look for the card: %s", error)
            return False
        return message.id in recent

    async def _remove_leftovers(self) -> None:
        for message in list(self._leftovers):
            self._leftovers[message] -= 1
            if await self._remove(message, again=True) or not self._leftovers[message]:
                del self._leftovers[message]

    async def _remove(self, message: disnake.Message, *, again: bool = False) -> bool:
        """Delete an old card, or at least its buttons. False: a later try may do that."""
        try:
            await message.delete()
        except disnake.NotFound:
            pass
        except DISCORD_ERRORS as error:
            if not again:
                self._log(error)
            try:
                await message.edit(components=[], allowed_mentions=NO_MENTIONS)
            except DISCORD_ERRORS as failure:
                logger.debug("could not take the buttons off an old card: %s", failure)
                return isinstance(failure, _REFUSALS)
        return True

    def _forget(self) -> None:
        self._message = self._shown = None

    def _log(self, error: Exception) -> None:
        """Once per streak: the next update would only fail in the same way."""
        level = logging.DEBUG if self._failing else logging.WARNING
        self._failing = True
        unknown = not isinstance(error, DISCORD_ERRORS)
        logger.log(level, "could not update a card: %s", error, exc_info=error if unknown else None)
