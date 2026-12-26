"""Keeps the queue of every guild and the position in its song over a restart."""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace

from eca_bot.core.commands import Commands
from eca_bot.core.events import Event, EventBus
from eca_bot.core.redact import redact
from eca_bot.player.player import Player
from eca_bot.storage.queues import QueueStore, Saved

logger = logging.getLogger(__name__)

WRITE_DELAY = 1.0  # after a change, so that those that follow are part of the same write
POSITION_INTERVAL = 15.0  # while something plays


class Keeper:
    """Writes a queue after each change, and the positions from time to time while music plays.

    A write that fails never reaches the player. It is tried again with the next change or after
    the next interval. Between start() and close() one task does it all.

    After a restart nothing plays at first. Until somebody has decided whether the bot goes back
    to its voice channel, the store keeps saying what it said before, see return_decided().
    """

    def __init__(
        self,
        commands: Commands,
        store: QueueStore,
        channel_of: Callable[[int], int | None],
        bus: EventBus,
    ) -> None:
        """`channel_of` gives the voice channel the bot is in, by guild."""
        self._commands = commands
        self._store = store
        self._channel_of = channel_of
        self._bus = bus
        self._changed: set[int] = set()  # guilds whose whole queue has to be written
        self._stored: set[int] = set()  # guilds that have something in the store
        self._failing: set[int] = set()  # guilds whose last write failed
        self._channels: dict[int, int | None] = {}  # as they are in the store
        self._returning: dict[int, Saved] = {}  # guilds whose return is not decided yet
        self._stirred = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._closed = False

    async def restore(self) -> list[Saved]:
        """Give the players their queues back. Before start(), and before anybody uses them."""
        try:
            stored = await self._store.load()
        except Exception as error:
            logger.exception("could not read the saved queues")
            self._bus.emit(
                "queues_unreadable",
                "🗄️ Kayıtlı kuyruklar okunamadı, bot boş kuyrukla açıldı.",
                level="error",
                error=redact(str(error)),
            )
            return []
        for saved in stored:
            self._stored.add(saved.guild_id)
            if saved.active:
                self._returning[saved.guild_id] = saved
            if saved.items or saved.active:  # without a player nothing is ever written
                self._commands.player(saved.guild_id).restore(saved.items)
        return stored

    def return_decided(self, guild_id: int) -> None:
        """The bot is back in its channel or will not go there: what is true now can be stored."""
        if self._returning.pop(guild_id, None) is not None:
            self._mark(guild_id)

    def start(self) -> None:
        self._bus.subscribe(self._on_event)
        self._task = asyncio.create_task(self._keep())

    async def close(self) -> None:
        """Write everything for the last time. What the players do after that is not kept."""
        if self._task is None or self._closed:
            return
        self._closed = True
        self._task.cancel()
        await asyncio.wait({self._task})
        self._changed.update(player.guild_id for player in self._playing())
        await self._write_all()

    def _on_event(self, event: Event) -> None:
        if event.kind == "player_changed":
            self._mark(event.guild_id)

    def _mark(self, guild_id: int) -> None:
        self._changed.add(guild_id)
        self._stirred.set()

    async def _keep(self) -> None:
        while True:
            try:
                # Without a limit if nothing plays and all is written: only a change can wake it.
                due = self._changed or self._playing()
                async with asyncio.timeout(POSITION_INTERVAL if due else None):
                    await self._stirred.wait()
                await asyncio.sleep(WRITE_DELAY)
            except TimeoutError:
                pass
            self._stirred.clear()
            await self._write_all()

    def _playing(self) -> list[Player]:
        return [player for player in self._commands.players if _is_active(player)]

    async def _write_all(self) -> None:
        await asyncio.gather(*(self._write(player) for player in self._commands.players))

    async def _write(self, player: Player) -> None:
        """The whole queue if it changed, else the position if that moves."""
        guild_id = player.guild_id
        changed, done = guild_id in self._changed, False
        self._changed.discard(guild_id)  # now, as it can change again during the write
        try:
            snapshot = player.snapshot()
            if snapshot.items:
                self._stored.add(guild_id)
            # An empty queue where nothing should be stored: perhaps there is, but unreadable.
            elif guild_id not in self._stored:
                done = True
                return
            if (saved := self._returning.get(guild_id)) is not None:
                if changed:
                    snapshot = replace(snapshot, active=True)
                    await self._store.save(guild_id, snapshot, saved.channel_id, saved.saved_at)
            elif changed or (snapshot.active and self._was_moved(guild_id)):
                channel_id = self._channel_of(guild_id)
                if snapshot.active and channel_id is None:  # it is only reconnecting
                    channel_id = self._channels.get(guild_id)
                await self._store.save(guild_id, snapshot, channel_id)
                self._channels[guild_id] = channel_id
            elif snapshot.active:
                await self._store.save_position(guild_id, snapshot)
            else:
                return
            done = True
            self._failing.discard(guild_id)
        except Exception:
            # Once per streak, a full disk would otherwise fill the log.
            level = logging.DEBUG if guild_id in self._failing else logging.ERROR
            self._failing.add(guild_id)
            logger.log(level, "could not save the queue of %s", guild_id, exc_info=True)
        finally:
            if changed and not done:  # also if it was cancelled
                self._changed.add(guild_id)

    def _was_moved(self, guild_id: int) -> bool:
        """Is the bot in another voice channel than the stored one? No event tells about that."""
        channel_id = self._channel_of(guild_id)
        return channel_id is not None and channel_id != self._channels.get(guild_id)


def _is_active(player: Player) -> bool:
    try:
        return player.snapshot().active
    except Exception:
        return False  # _write() tells what is wrong
