"""Keeps the card of every guild up to date."""

import asyncio
import logging

import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.events import Event
from eca_bot.discord_ui.card import build_embed, card_buttons
from eca_bot.discord_ui.replies import DISCORD_ERRORS, NO_MENTIONS
from eca_bot.discord_ui.text import title_of
from eca_bot.model import QueueItem
from eca_bot.player.interfaces import State
from eca_bot.player.player import Player

logger = logging.getLogger(__name__)

MIN_INTERVAL = 1.0  # between two updates of a card
REFRESH_INTERVAL = 15.0  # moves the progress bar
IN_SIGHT = 5  # a card this many messages up is still seen


class CardManager:
    """One card per guild, where music was last asked for."""

    def __init__(self, commands: Commands) -> None:
        self._commands = commands
        self._cards: dict[int, _Card] = {}
        self._running = False
        self._subscribed = False

    def start(self) -> None:
        self._running = True
        if not self._subscribed:  # there is no way to unsubscribe
            self._subscribed = True
            self._commands.bus.subscribe(self._on_event)

    def stop(self) -> None:
        self._running = False
        for card in self._cards.values():
            card.stop()
        self._cards.clear()

    def use(self, guild_id: int, channel: disnake.abc.Messageable) -> None:
        """Show the card in `channel` from now on."""
        if not self._running:
            return
        card = self._cards.get(guild_id)
        if card is None:
            card = self._cards[guild_id] = _Card(self._commands.player(guild_id), channel)
        card.channel = channel
        card.refresh()

    def _on_event(self, event: Event) -> None:
        card = self._cards.get(event.guild_id)
        if card is None:
            return
        if event.kind == "track_failed":
            card.failure = f"**{title_of(event.data['track'])}**: {event.message}"
        elif event.kind == "track_started":
            card.failure = None
        elif event.kind != "player_changed":  # follows every change, also these two
            return
        card.refresh()


class _Card:
    """A single task sends and edits, so nothing overlaps. It ends when there is nothing to do."""

    def __init__(self, player: Player, channel: disnake.abc.Messageable) -> None:
        self.channel = channel
        self.failure: str | None = None
        self._player = player
        self._message: disnake.Message | None = None
        self._shown: QueueItem | None = None  # None: the message says that playback is over
        self._changed = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._failing = False

    def refresh(self) -> None:
        self._changed.set()
        if self._task is not None and not self._task.done():
            return
        if self._player.current is not None or self._shown is not None:
            self._task = asyncio.create_task(self._keep_up())

    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()

    async def _keep_up(self) -> None:
        while True:
            self._changed.clear()
            try:
                await self._update()
            except Exception as error:
                self._log(error)
            await asyncio.sleep(MIN_INTERVAL)
            if self._changed.is_set():
                continue
            if self._message is None or self._player.state is not State.PLAYING:
                return
            try:
                async with asyncio.timeout(REFRESH_INTERVAL - MIN_INTERVAL):
                    await self._changed.wait()
            except TimeoutError:
                pass

    async def _update(self) -> None:
        if self._message is not None and not await self._is_well_placed():
            await self._delete()
        if self._message is not None:
            if self._player.current is None and self._shown is None:
                return
            try:
                await self._show(self._message.edit)
                return
            except disnake.NotFound as error:  # somebody deleted it
                self._log(error)
                self._forget()
        if self._player.current is not None:
            self._message = await self._show(self.channel.send)

    async def _show(self, send) -> disnake.Message:
        """Send or edit with the state as it is at this moment."""
        song = self._player.current
        message = await send(
            embed=build_embed(self._player, self.failure),
            components=card_buttons(self._player) if song is not None else [],
            allowed_mentions=NO_MENTIONS,
        )
        self._shown = song
        self._failing = False
        return message

    async def _is_well_placed(self) -> bool:
        song, message = self._player.current, self._message
        if song is None:
            return True
        if message.channel.id != self.channel.id:
            return False
        if song is self._shown:
            return True
        try:
            recent = [seen.id async for seen in self.channel.history(limit=IN_SIGHT)]
        except DISCORD_ERRORS as error:
            logger.debug("could not look for the card: %s", error)
            return False
        return message.id in recent

    async def _delete(self) -> None:
        message = self._message
        self._forget()
        try:
            await message.delete()
        except disnake.NotFound:
            pass
        except DISCORD_ERRORS as error:
            self._log(error)

    def _forget(self) -> None:
        self._message = self._shown = None

    def _log(self, error: Exception) -> None:
        """Once per streak: the next update would only fail in the same way."""
        level = logging.DEBUG if self._failing else logging.WARNING
        self._failing = True
        unknown = not isinstance(error, DISCORD_ERRORS)
        logger.log(level, "could not update a card: %s", error, exc_info=error if unknown else None)
