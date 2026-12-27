"""Songs on their way into the music folder."""

import asyncio
import logging
from collections import deque
from typing import NamedTuple

from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.redact import redact
from eca_bot.core.texts import UNEXPECTED
from eca_bot.model import Priority, QueueItem, Track
from eca_bot.player.player import Player
from eca_bot.player.records import usable
from eca_bot.storage.library import Library, name_of
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.errors import ACCESS_PROBLEMS, TEXTS, YouTubeError

logger = logging.getLogger(__name__)

_CLOSED = "🔄 Bot yeniden başlatılıyor, kayıt yarıda kaldı."


class _Save(NamedTuple):
    player: Player
    item: QueueItem


class Saves:
    """Saves them one after the other. How each one ends, an event tells."""

    def __init__(self, youtube: YouTube, library: Library, bus: EventBus) -> None:
        self._youtube = youtube
        self._library = library
        self._bus = bus
        self._waiting: deque[_Save] = deque()  # the first one is being saved
        self._task: asyncio.Task | None = None
        self._stopped = False

    @property
    def items(self) -> list[QueueItem]:
        """The one being saved, then those that wait."""
        return [save.item for save in self._waiting]

    def add(self, player: Player, item: QueueItem) -> None:
        self._waiting.append(_Save(player, item))
        if not self._stopped and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._work())

    def stop(self) -> None:
        """End the one being saved. close() waits for that."""
        if self._stopped:
            return  # to be cancelled twice would keep the task from cleaning up
        self._stopped = True
        if self._task is not None:
            self._task.cancel()

    async def close(self) -> None:
        self.stop()
        try:
            if self._task is not None:
                await asyncio.wait({self._task})
        finally:
            while self._waiting:
                self._failed(self._waiting.popleft(), _CLOSED)

    async def _work(self) -> None:
        while self._waiting:
            save = self._waiting[0]
            try:
                track = await self._save(save)
            except UserError as error:
                self._failed(save, str(error))
            except YouTubeError as error:
                reason = TEXTS.get(error.kind, TEXTS["other"])
                self._failed(save, reason)
                if error.kind in ACCESS_PROBLEMS and _is_on_youtube(save):
                    self._fail_others(reason)
            except Exception:
                logger.exception("saving a song failed unexpectedly")
                self._failed(save, UNEXPECTED)
            else:
                message = f"💾 Kütüphaneye kaydedildi: {name_of(track)}"
                self._emit(save, "track_saved", message, track)
            self._waiting.popleft()

    async def _save(self, save: _Save) -> Track:
        player, item = save
        await self._library.check(item.track)  # before anything is fetched
        stream = item.stream
        if not usable(stream):
            stream = await self._youtube.resolve(item.track, Priority.BACKGROUND, item.id)
            player.learn(item, stream)
        return await self._library.save(stream)

    def _fail_others(self, reason: str) -> None:
        """YouTube refuses the bot, so it is not asked for the waiting songs as well."""
        current, *others = self._waiting
        self._waiting = deque([current])
        for save in others:
            if _is_on_youtube(save) and not usable(save.item.stream):
                self._failed(save, reason)
            else:
                self._waiting.append(save)

    def _failed(self, save: _Save, reason: str) -> None:
        track = save.item.track
        message = f"⚠️ Kütüphaneye kaydedilemedi: {redact(track.title)}: {reason}"
        self._emit(save, "save_failed", message, track, level="warning", reason=reason)

    def _emit(self, save: _Save, kind: str, message: str, track: Track, **data) -> None:
        player, item = save
        self._bus.emit(kind, message, guild_id=player.guild_id, op=item.id, track=track, **data)


def _is_on_youtube(save: _Save) -> bool:
    return save.item.track.key.startswith("yt:")
