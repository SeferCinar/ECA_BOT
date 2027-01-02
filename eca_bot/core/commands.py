"""What users can do, the same for every place they do it from."""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from eca_bot.core.blocks import Blocks
from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.redact import redact
from eca_bot.core.saves import Saves
from eca_bot.core.settings import SETTINGS, Settings, check, shown
from eca_bot.core.texts import UNEXPECTED
from eca_bot.core.tracks import raw_title
from eca_bot.model import Actor, Priority, QueueItem, Track
from eca_bot.player.interfaces import State
from eca_bot.player.player import Player
from eca_bot.storage.library import Library
from eca_bot.youtube import links
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.errors import TEXTS, YouTubeError

logger = logging.getLogger(__name__)

COLLECTION_LIMIT = 500

_STOPPED = "🔄 Bot yeniden başlatılıyor, birazdan tekrar dene."
_CANCELLED = "🚫 Komut yarıda kesildi."
_NOT_SAVED = "⚠️ Şimdi geçerli ama kaydedilemedi: bot yeniden başlayınca eski ayara döner."
_EMPTY_LIST = "📭 Bu listede çalınabilecek şarkı yok!"
NO_LISTS = "❌ Listeler kaydedilemez! `download` ile tek bir şarkı aç ya da listeyi onsuz çal."
_NOT_WAITING = "❌ Bu şarkı artık kuyrukta değil!"
_NO_PLACE = "❌ Önüne taşınacak şarkı artık kuyrukta değil!"
_BAD_SEEK = "❌ Geçersiz konum! Örnek: `1:30`, `90`, `+15`, `-10`"
_SEEK = re.compile(r"([+-]?)\s*(?:(?:(\d{1,9}):)?(\d{1,9}):)?(\d{1,9})", re.ASCII)

# The settings the player has, and what the action of the same name calls the value.
PLAYBACK = {
    "volume": "level",
    "crossfade": "seconds",
    "normalize": "on",
    "autoplay": "on",
    "loop": "mode",
    "filter": "name",
}


@dataclass(frozen=True, slots=True)
class Added:
    items: list[QueueItem]
    paused: bool  # nothing will be heard until someone resumes
    connected: bool  # False: nor until the bot is in a voice channel again
    position: int  # of the first item in the queue, from 1; 0: it is the current song
    title: str | None  # of the list; None for a single song


@dataclass(slots=True)
class _Call:
    """One use of a command, as its event tells it."""

    action: str
    guild_id: int | None
    actor: Actor | None
    op: str | None = None  # the item it is about, if it is about one
    # Those it changes, by key, once the values are accepted.
    settings: dict[str, Any] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)  # more for the data of the event


class Commands:
    """Every failure reaches the caller as a UserError, and every use sends one event."""

    def __init__(
        self,
        youtube: YouTube,
        bus: EventBus,
        make_player: Callable[[int], Player],
        settings: Settings,
        library: Library,
        blocks: Blocks,
    ) -> None:
        self._youtube = youtube
        self._library = library
        self._saves = Saves(youtube, library, bus)
        self._bus = bus
        self._make_player = make_player
        self._settings = settings
        self._blocks = blocks
        self._players: dict[int, Player] = {}
        self._lookups: set[asyncio.Task] = set()
        self._changes: set[asyncio.Task] = set()  # of settings and blocks
        self._stopped = False
        self._closed = False
        # The ends of the play() and add_tracks() calls going on, by guild, oldest first.
        self._adding: dict[int, list[asyncio.Future[None]]] = {}

    @property
    def bus(self) -> EventBus:
        """Where the events of all players and commands arrive."""
        return self._bus

    @property
    def players(self) -> list[Player]:
        """Those that exist already."""
        return list(self._players.values())

    @property
    def saving(self) -> list[QueueItem]:
        """The song that is being saved in the music folder, then those that wait for it."""
        return self._saves.items

    def player(self, guild_id: int) -> Player:
        if guild_id not in self._players:
            player = self._make_player(guild_id)
            player.set_up(**{key: self._settings.get(guild_id, key) for key in PLAYBACK})
            self._players[guild_id] = player
        return self._players[guild_id]

    def stop(self) -> None:
        """Refuse every command from now on. Those going on may finish, but no song is saved."""
        self._stopped = True
        self._saves.stop()

    async def close(self) -> None:
        """Stop looking up the details of queued links, and saving songs."""
        self._closed = True
        for task in self._lookups:
            task.cancel()
        await asyncio.gather(self._saves.close(), *self._lookups, return_exceptions=True)

    # --- Adding songs ---

    async def play(
        self, guild_id: int, text: str, actor: Actor, *, download: bool = False
    ) -> Added:
        """Queue what `text` stands for: a link, a list, a file or the first search result.

        Songs are queued in the order of the calls, however long YouTube takes for each. With
        `download` the song is also saved in the music folder. Nobody waits for that: how it ends,
        the event track_saved or save_failed tells.
        """
        with (
            self._recorded(_Call("play", guild_id, actor)) as call,
            self._in_line(guild_id) as earlier,
        ):
            if download and isinstance(links.parse(text), links.Collection):
                raise UserError(NO_LISTS)
            title, tracks = await self._find(text)
            added = await self._add(call, earlier, tracks, title)
            if download:
                self._saves.add(self.player(guild_id), added.items[0])
            return added

    async def find(self, text: str) -> tuple[str | None, list[Track]]:
        """The songs that play() would queue, at least one, and the title if they are a list.

        Waits until it is known what a link is. Sends no event: that is up to the command that
        needs the songs, see recorded().
        """
        with self._explained("find"):
            title, tracks = await self._find(text)
            if not tracks:
                raise UserError(_EMPTY_LIST)
            if _is_bare_link(title, tracks):
                stream = await self._youtube.resolve(tracks[0], Priority.USER, None)
                tracks = [stream.track]
            return title, tracks

    async def _find(self, text: str) -> tuple[str | None, list[Track]]:
        """Like find(), but a list can be empty, and of a link only the address is known."""
        match links.parse(text):
            case links.Text(query):
                try:
                    track = await self._library.find(query)
                except OSError as error:  # songs of YouTube need no folder
                    logger.warning("could not look for a song in the music folder: %s", error)
                    track = None
                if track is not None:
                    return None, [track]
                return None, (await self._search(query))[:1]
            case links.Collection(ref):
                return await self._youtube.collection(ref, COLLECTION_LIMIT)
            case links.Video(video_id):
                return None, [bare_video(video_id)]
            case links.OtherUrl(link):
                require_playable_address(link)
                return None, [_bare_link(f"url:{link}", link)]

    async def add_track(
        self, guild_id: int, track: Track, actor: Actor, *, download: bool = False
    ) -> Added:
        """Queue a song that search() found or that is stored: its address is not checked.

        `download` is that of play().
        """
        with (
            self._recorded(_Call("add_track", guild_id, actor)) as call,
            self._in_line(guild_id) as earlier,
        ):
            added = await self._add(call, earlier, [track])
            if download:
                self._saves.add(self.player(guild_id), added.items[0])
            return added

    async def add_tracks(
        self,
        guild_id: int,
        fetch: Callable[[], Awaitable[tuple[str | None, list[Track]]]],
        actor: Actor,
        *,
        action: str,
    ) -> Added:
        """Queue the songs that `fetch` gives, with the title of the list they are from.

        They are queued in the order of the calls, like those of play(), however long `fetch`
        takes. Their addresses are not checked. `action` is what the log calls this.
        """
        with (
            self._recorded(_Call(action, guild_id, actor)) as call,
            self._in_line(guild_id) as earlier,
        ):
            title, tracks = await fetch()
            return await self._add(call, earlier, tracks, title)

    async def search(
        self, text: str, actor: Actor | None = None, guild_id: int | None = None
    ) -> list[Track]:
        """Songs to choose from, at least one. The last two arguments are for the log."""
        with self._recorded(_Call("search", guild_id, actor)):
            return await self._search(text)

    async def _search(self, text: str) -> list[Track]:
        query = text.strip()
        if not query:
            raise UserError("❌ Bir şarkı adı veya link yazmalısın!")
        tracks = await self._youtube.search(query)
        if not tracks:
            raise UserError(f"🔍 Sonuç bulunamadı: {query[:200]}")
        return tracks

    @contextmanager
    def _in_line(self, guild_id: int) -> Iterator[list[asyncio.Future[None]]]:
        """Take a place among the calls that add songs, until this one is over in any way.

        Gives the ends of all earlier ones: the last alone can be over before those ahead of it.
        """
        line = self._adding.setdefault(guild_id, [])
        earlier, end = line.copy(), asyncio.get_running_loop().create_future()
        line.append(end)
        try:
            yield earlier
        finally:
            end.set_result(None)
            line.remove(end)
            if not line:
                del self._adding[guild_id]

    async def _add(
        self,
        call: _Call,
        earlier: list[asyncio.Future[None]],
        tracks: list[Track],
        title: str | None = None,
    ) -> Added:
        if not tracks:
            raise UserError(_EMPTY_LIST)
        if earlier:
            await asyncio.wait(earlier)
        items = [QueueItem(track, call.actor.requester) for track in tracks]
        if len(items) == 1:
            call.op = items[0].id
        player = self.player(call.guild_id)
        player.add(items)
        waiting = player.queue.items
        position = waiting.index(items[0]) + 1 if items[0] in waiting else 0
        # At position 0 the player asks for it right now.
        if _is_bare_link(title, tracks) and position and not self._closed:
            self._start_look_up(player, items[0])
        return Added(
            items, player.state is State.PAUSED, player.output is not None, position, title
        )

    def _start_look_up(self, player: Player, item: QueueItem) -> None:
        task = asyncio.create_task(self._look_up(player, item))
        self._lookups.add(task)
        task.add_done_callback(self._lookups.discard)

    async def _look_up(self, player: Player, item: QueueItem) -> None:
        """Find out what a waiting link is, and its audio address on the way."""
        try:
            stream = await self._youtube.resolve(item.track, Priority.BACKGROUND, item.id)
        except YouTubeError:
            return  # if it fails again when the song is needed, the player tells
        except Exception:
            logger.debug("looking up a queued link failed unexpectedly", exc_info=True)
            return
        player.learn(item, stream)

    # --- Everything else ---

    async def save_track(self, guild_id: int, item_id: str, actor: Actor) -> None:
        """Save the current or a waiting song in the music folder, like play() with `download`."""
        with self._recorded(_Call("save", guild_id, actor)) as call:
            player = self.player(guild_id)
            songs = [*filter(None, (player.current,)), *player.queue.items]
            item = next((item for item in songs if item.id == item_id), None)
            if item is None:
                raise UserError(_NOT_WAITING)
            call.op = item.id
            self._saves.add(player, item)

    async def do(self, guild_id: int, action: str, actor: Actor, **args) -> Any:
        """Carry out one of ACTIONS. Which arguments and result it has, its function shows.

        If it changes a setting of the player, that is saved.
        """
        if action not in ACTIONS:
            raise ValueError(f"unknown action: {action!r}")
        work = self._carry_out(_Call(action, guild_id, actor), args)
        return await (self._to_the_end(work) if action in PLAYBACK else work)

    async def _carry_out(self, call: _Call, args: dict[str, Any]) -> Any:
        with self._recorded(call):
            result = await ACTIONS[call.action](self.player(call.guild_id), call, **args)
            if call.settings:
                await self._save(call)
            return result

    async def _to_the_end(self, work: Coroutine[Any, Any, Any]) -> Any:
        """Await the change of a setting or block. A cancelled caller does not cancel it, which
        could leave the player with something else than what is saved."""
        task = asyncio.create_task(work, eager_start=True)
        self._changes.add(task)
        task.add_done_callback(self._change_over)
        return await asyncio.shield(task)

    def _change_over(self, task: asyncio.Task) -> None:
        self._changes.discard(task)
        if not task.cancelled():
            task.exception()  # its event told it, also if nobody waits for the task any more

    async def _save(self, call: _Call) -> None:
        try:
            await self._settings.set_all(call.guild_id, call.settings, call.actor)
        except UserError as error:
            # The player keeps it: taking a filter back would interrupt the song once more.
            raise UserError(_NOT_SAVED) from error

    async def set_setting(self, guild_id: int, key: str, value: Any, actor: Actor) -> None:
        """Change any of core.settings.SETTINGS."""
        if key not in PLAYBACK:
            await self.set_settings(guild_id, {key: value}, actor)
            return
        if key == "filter" and value == "off":  # that is what users call it
            value = None
        with self._recorded(_Call(key, guild_id, actor), only_failure=True):
            check(key, value)  # None would switch autoplay over
        await self.do(guild_id, key, actor, **{PLAYBACK[key]: value})

    async def set_settings(self, guild_id: int, values: dict[str, Any], actor: Actor) -> None:
        """Change several settings, or none if one is refused. Not for those of the player."""
        if not values.keys().isdisjoint(PLAYBACK):
            raise ValueError("a setting of the player needs set_setting()")
        await self._to_the_end(self._set(_Call("set_setting", guild_id, actor), values))

    async def _set(self, call: _Call, values: dict[str, Any]) -> None:
        with self._recorded(call):
            for key, value in values.items():
                check(key, value)
            call.settings = values
            await self._settings.set_all(call.guild_id, values, call.actor)

    async def set_blocked(self, guild_id: int, track: Track, on: bool, actor: Actor) -> bool:
        """Let autoplay leave out this song, or not any more. Gives whether that is a change.

        Only a failure sends the event of the command: a change has its own.
        """
        call = _Call("set_blocked", guild_id, actor)
        return await self._to_the_end(self._set_blocked(call, track, on))

    async def _set_blocked(self, call: _Call, track: Track, on: bool) -> bool:
        with self._recorded(call, only_failure=True):
            if not await self._blocks.set(call.guild_id, track, on):
                return False
            what = "🚫 Autoplay'den çıkarıldı" if on else "📻 Autoplay'e geri alındı"
            who = call.actor.requester
            self._bus.emit(
                "blocks_changed",
                redact(f"{what}: {raw_title(track)} ({who.name})"),
                guild_id=call.guild_id,
                track=track,
                on=on,
                via=call.actor.via,
                user_id=who.id,
                user_name=who.name,
            )
            # Without a player nothing waits, and this is no reason to make one.
            if (player := self._players.get(call.guild_id)) is not None:
                player.drop_blocked()
            return True

    @contextmanager
    def recorded(
        self,
        action: str,
        guild_id: int,
        actor: Actor,
        *,
        only_failure: bool = False,
        **details,
    ) -> Iterator[None]:
        """Wrap a command that is carried out elsewhere: event and errors as for all others.
        `details` go into the data of the event.

        With `only_failure`, wrap what comes before a method of this class, which sends the
        event itself if it gets its turn.
        """
        with self._recorded(_Call(action, guild_id, actor, details=details), only_failure):
            yield

    @contextmanager
    def _recorded(self, call: _Call, only_failure: bool = False) -> Iterator[_Call]:
        """Send the event of `call` when it is over, and turn what went wrong into a UserError."""
        started = time.monotonic()
        error = None
        try:
            with self._explained(call.action):
                yield call
        except asyncio.CancelledError:
            error = _CANCELLED
            raise
        except UserError as failure:
            error = str(failure)
            raise
        finally:
            if error or not only_failure:
                level = "error" if error == UNEXPECTED else "info"
                self._report(call, error, level, time.monotonic() - started)

    @contextmanager
    def _explained(self, action: str) -> Iterator[None]:
        """Turn what goes wrong into a UserError. After stop() everything does."""
        try:
            if self._stopped:
                raise UserError(_STOPPED)
            yield
        except UserError:
            raise
        except YouTubeError as failure:
            raise UserError(TEXTS.get(failure.kind, TEXTS["other"])) from failure
        except Exception as failure:
            logger.exception("the command %s failed unexpectedly", action)
            raise UserError(UNEXPECTED) from failure

    def _report(self, call: _Call, error: str | None, level: str, seconds: float) -> None:
        requester = call.actor.requester if call.actor else None
        who = f" ({requester.name})" if requester else ""
        what = action_name(call.action)
        if call.settings:
            values = call.settings.items()
            what = ", ".join(f"{action_name(key)} = {shown(value)}" for key, value in values)
        message = f"🎮 Komut: {what}{who}"
        if error:
            message += f": {error}"
        self._bus.emit(
            "command",
            redact(message),
            level=level,
            guild_id=call.guild_id,
            op=call.op,
            action=call.action,
            via=call.actor.via if call.actor else None,
            user_id=requester.id if requester else None,
            user_name=requester.name if requester else None,
            seconds=round(seconds, 2),
            **call.details,
            **({"error": redact(error)} if error else {}),
        )


def action_name(action: str) -> str:
    """What the log calls it: its data has `action` itself."""
    if action in SETTINGS:
        return SETTINGS[action].name
    return ACTION_NAMES.get(action, action)


def parse_seek(text: str, current: float) -> float:
    """'1:30' is a position, '+15' and '-1:00' count from `current`."""
    match = _SEEK.fullmatch(text.strip())
    if match is None:
        raise UserError(_BAD_SEEK)
    sign, *parts = match.groups()
    hours, minutes, seconds = (int(part or 0) for part in parts)
    if (parts[0] and minutes >= 60) or (parts[1] and seconds >= 60):
        raise UserError(_BAD_SEEK)
    value = float(hours * 3600 + minutes * 60 + seconds)
    if sign:
        return max(0.0, current + value if sign == "+" else current - value)
    return value


def bare_video(video_id: str) -> Track:
    """A video of which only the id is known. When it is queued, it is looked up."""
    return _bare_link(f"yt:{video_id}", f"https://www.youtube.com/watch?v={video_id}")


def _bare_link(key: str, link: str) -> Track:
    """A link that was not looked up yet: the worker fills in a title that is the address."""
    return Track(key, title=link, url=link)


def _is_bare_link(title: str | None, tracks: list[Track]) -> bool:
    """Is it one link not looked up yet? In a list too a song can be called like its address."""
    return title is None and tracks[0].title == tracks[0].url


def require_playable_address(link: str) -> None:
    """Raises a UserError for an address that is not public or that soon stops working."""
    try:
        host = links.host_of(link)
    except ValueError:
        host = ""
    if not links.is_public(host):
        raise UserError("🚫 Bu adres açılamaz, herkese açık bir link yapıştır!")
    if host == "googlevideo.com" or host.endswith(".googlevideo.com"):
        raise UserError("⌛ Bu adres kısa sürede geçersiz olur, videonun kendi linkini yapıştır!")


# --- Actions of Commands.do() ---


def _note_current(player: Player, call: _Call) -> None:
    if player.current is not None:
        call.op = player.current.id


async def _skip(player: Player, call: _Call) -> QueueItem:
    _note_current(player, call)
    return player.skip(call.actor.requester)


async def _previous(player: Player, call: _Call) -> QueueItem:
    item = player.previous()
    call.op = item.id
    return item


async def _pause(player: Player, call: _Call) -> None:
    _note_current(player, call)
    player.pause()


async def _resume(player: Player, call: _Call) -> None:
    _note_current(player, call)
    player.resume()
    _note_current(player, call)  # it may have started the queue


async def _stop(player: Player, call: _Call) -> None:
    player.stop()


async def _seek(player: Player, call: _Call, to: str) -> float:
    _note_current(player, call)
    position = parse_seek(to, player.target_position)
    await player.seek(position)
    return position


async def _filter(player: Player, call: _Call, name: str | None) -> None:
    if name == "off":
        name = None
    check("filter", name)
    await player.set_filter(name)
    if player.filter == name:  # else somebody chose another one while it was loading
        call.settings["filter"] = name


async def _volume(player: Player, call: _Call, level: int) -> None:
    check("volume", level)
    player.set_volume(level)
    call.settings["volume"] = level


async def _loop(player: Player, call: _Call, mode: str) -> None:
    check("loop", mode)
    player.set_loop(mode)
    call.settings["loop"] = mode


async def _crossfade(player: Player, call: _Call, seconds: int) -> None:
    check("crossfade", seconds)
    player.set_crossfade(seconds)
    call.settings["crossfade"] = seconds


async def _normalize(player: Player, call: _Call, on: bool) -> None:
    check("normalize", on)
    player.set_normalize(on)
    call.settings["normalize"] = on


async def _autoplay(player: Player, call: _Call, on: bool | None = None) -> bool:
    on = not player.autoplay if on is None else on
    check("autoplay", on)
    player.set_autoplay(on)
    call.settings["autoplay"] = on
    return on


async def _shuffle(player: Player, call: _Call) -> None:
    if len(player.queue.items) < 2:
        raise UserError("❌ Karıştırmak için en az 2 şarkı olmalı!")
    player.shuffle()


async def _remove(
    player: Player, call: _Call, position: int | None = None, item_id: str | None = None
) -> QueueItem:
    """By `item_id`, or else by the place in the queue, from 1."""
    if item_id is None:
        if position is None:
            raise TypeError("remove needs a position or an item_id")
        waiting = player.queue.items
        if not waiting:
            raise UserError("📭 Kuyruk boş!")
        if not 1 <= position <= len(waiting):
            raise UserError(f"❌ Geçersiz sıra! 1-{len(waiting)} arasında olmalı.")
        item_id = waiting[position - 1].id
    item = player.remove(item_id)
    if item is None:
        raise UserError(_NOT_WAITING)
    call.op = item.id
    return item


async def _move(player: Player, call: _Call, item_id: str, before: str | None) -> None:
    """Put a waiting song in front of another one, or at the end if `before` is None."""
    old = [item.id for item in player.queue.items]
    if item_id not in old:
        raise UserError(_NOT_WAITING)
    call.op = item_id
    if before == item_id:
        return
    if before is not None and before not in old:
        raise UserError(_NO_PLACE)
    new = [waiting for waiting in old if waiting != item_id]
    new.insert(len(new) if before is None else new.index(before), item_id)
    if new != old:
        player.reorder(new)


async def _clear(player: Player, call: _Call) -> int:
    return player.clear()


ACTIONS: dict[str, Callable[..., Awaitable[Any]]] = {
    "skip": _skip,
    "previous": _previous,
    "pause": _pause,
    "resume": _resume,
    "stop": _stop,
    "seek": _seek,
    "filter": _filter,
    "volume": _volume,
    "loop": _loop,
    "crossfade": _crossfade,
    "normalize": _normalize,
    "autoplay": _autoplay,
    "shuffle": _shuffle,
    "remove": _remove,
    "move": _move,
    "clear": _clear,
}

# How the log calls all that is recorded, besides the settings.
ACTION_NAMES = {
    "play": "Şarkı çal",
    "add_track": "Şarkı ekle",
    "search": "Şarkı ara",
    "save": "MP3 olarak kaydet",
    "skip": "Şarkıyı geç",
    "previous": "Önceki şarkı",
    "pause": "Duraklat",
    "resume": "Devam et",
    "stop": "Durdur",
    "seek": "Şarkıda konum değiştir",
    "shuffle": "Kuyruğu karıştır",
    "remove": "Kuyruktan çıkar",
    "move": "Kuyrukta taşı",
    "clear": "Kuyruğu temizle",
    "set_setting": "Ayar değiştir",
    "set_blocked": "Autoplay engelini değiştir",
    "lyrics": "Şarkı sözleri",
    "send_recap": "Özeti şimdi gönder",
    "favorites_add": "Favorilere ekle",
    "favorites_remove": "Favorilerden çıkar",
    "favorites_play": "Favorileri çal",
    "join": "Kanala katıl",
    "leave": "Kanaldan ayrıl",
    "cookies": "Çerez yükle",
    "playlist_show": "Listeyi göster",
    "playlist_play": "Listeyi çal",
    "playlist_create": "Liste oluştur",
    "playlist_link": "Liste bağla",
    "playlist_import": "Listeye aktar",
    "playlist_add": "Listeye ekle",
    "playlist_remove": "Listeden çıkar",
    "playlist_move": "Listede taşı",
    "playlist_rename": "Listeyi yeniden adlandır",
    "playlist_delete": "Listeyi sil",
    "explore_home": "Keşfet'i aç",
    "explore_picks": "Önerileri aç",
    "renew_picks": "Önerileri yenile",
    "explore_search": "Keşfet'te ara",
    "explore_collection": "Keşfet'te liste aç",
}
