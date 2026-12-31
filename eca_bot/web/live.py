"""Tells the open panels what happens, over a WebSocket each. Without one it does nothing."""

import asyncio
import json
import logging
import time
from collections import deque
from collections.abc import Callable, Iterable
from typing import Any

from aiohttp import WSCloseCode, web

from eca_bot.core.events import Event
from eca_bot.core.plain import plain
from eca_bot.core.tracks import raw_title
from eca_bot.model import QueueItem
from eca_bot.player.interfaces import State
from eca_bot.web.guard import guild_of
from eca_bot.web.interfaces import BUILD, Parts
from eca_bot.web.views import event_view, item_view, player_view, voice_view

logger = logging.getLogger(__name__)

COLLECT_SECONDS = 0.1  # changes within this time are sent as one
REPEAT_SECONDS = 10.0  # the clock of the panel may run a little faster or slower than the song
HEARTBEAT = 20.0  # seconds between two pings
EVENT_LIMIT = 200  # that wait for one panel
CLOSE_SECONDS = 0.1  # for all panels to take the last message; the shutdown gives little time

_STATE = ("player", "queue", "jobs", "health", "voice")  # in the order a new panel gets it
# All else is only about one guild. "voice" also tells whether Discord is reached.
_OF_THE_BOT = ("jobs", "health", "voice", "guilds")
# What the panel has to ask for again after an event of this kind.
_CHANGES = {
    "playlist_changed": ("playlists",),
    "setting_changed": ("settings",),
    "favorites_changed": ("favorites",),
    "blocks_changed": ("blocks",),
    "track_saved": ("library",),
    "v1_imported": ("playlists", "library"),
}


class Live:
    """The state is sent when it changed, and every event when it happens.

    A panel shows one guild, or with 0 none: then it gets only what is about the bot itself, and
    a "voice" without channels.
    An event without a guild is for all panels.
    """

    def __init__(self, parts: Parts) -> None:
        self._parts = parts
        self._clients: set[_Client] = set()
        # (guild, part of the state or what changed), in this order; guild 0 stands for all.
        self._stale: dict[tuple[int, str], None] = {}
        self._timers: dict[str, asyncio.TimerHandle] = {}
        self._errors: dict[int, Event] = {}  # the last one of each guild, 0: of the bot
        parts.commands.bus.subscribe(self._on_event)

    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        """Serve one panel until it is closed."""
        guild_id = guild_of(request, none=True)
        transport = request.transport
        socket = web.WebSocketResponse(heartbeat=HEARTBEAT)
        await socket.prepare(request)
        client = _Client(socket, guild_id, transport)
        client.seen["guilds"] = self._parts.discord.guilds()
        sending = asyncio.create_task(client.send())
        self._clients.add(client)
        try:
            # The clock of the device can be wrong, so the panel compares it with this one.
            hello = {"build": request.app[BUILD], "now": time.time()}
            client.put("hello", _dump("hello", hello))
            for part in _STATE:
                self._update(part, self._watching(guild_id, part) & {client})
            self._start("repeat", REPEAT_SECONDS, self._repeat)
            async for _ in socket:
                pass  # panels have nothing to say, this only notices that one is gone
        except Exception:  # too late for another answer
            logger.exception("a panel could not be served")
            await socket.close(code=WSCloseCode.INTERNAL_ERROR)
        finally:
            self._clients.discard(client)
            if not self._clients:
                self._rest()
            sending.cancel()
            await asyncio.wait([sending])
            client.drop_if_behind()
        return socket

    def refresh(self, guild_id: int, part: str) -> None:
        """Something in this part of the state may be different now; guild 0 means in all.

        `part` can also be "guilds": then the panels are told if there are others now.
        """
        if self._clients:
            self._stale[guild_id, part] = None
            self._start("send", COLLECT_SECONDS, self._send)

    async def close(self) -> None:
        """Tell all panels that the bot goes away; they come back when it does."""
        if not self._clients:
            return
        closing = {
            asyncio.create_task(client.socket.close(code=WSCloseCode.GOING_AWAY)): client
            for client in self._clients
        }
        _, late = await asyncio.wait(closing, timeout=CLOSE_SECONDS)
        for task in late:
            task.cancel()
            closing[task].drop()

    # --- When ---

    def _on_event(self, event: Event) -> None:
        guild_id = event.guild_id or 0
        failed = event.level == "error" or event.kind.endswith("_failed")
        if failed:
            self._errors[guild_id] = event
        if not self._clients:
            return
        if event.kind == "player_changed":
            self.refresh(guild_id, "player")
            self.refresh(guild_id, "queue")
            return
        # A command may have started to save a song.
        if failed or event.kind in ("command", "track_saved") or _is_about_youtube(event):
            self.refresh(0, "jobs")
        if _is_about_youtube(event):
            self.refresh(0, "health")
        for what in _CHANGES.get(event.kind, ()):
            self.refresh(0 if what == "library" else guild_id, what)  # all share the folder
        if clients := self._watching(guild_id):
            text = _dump("event", event_view(event))
            for client in clients:
                client.tell(text)

    def _repeat(self) -> None:
        self._start("repeat", REPEAT_SECONDS, self._repeat)
        self.refresh(0, "health")  # not everything it finds out has an event
        self.refresh(0, "jobs")  # those of a worker that was replaced end without one
        for guild_id in {client.guild_id for client in self._clients} - {0}:
            if self._parts.commands.player(guild_id).state is State.PLAYING:
                self.refresh(guild_id, "player")

    def _start(self, name: str, seconds: float, action: Callable[[], None]) -> None:
        """Have `action` called later, once however often this is called until then."""
        if name in self._timers:
            return

        def ring() -> None:
            del self._timers[name]
            action()

        self._timers[name] = asyncio.get_running_loop().call_later(seconds, ring)

    def _rest(self) -> None:
        """Nobody watches any more."""
        for timer in self._timers.values():
            timer.cancel()
        self._timers.clear()
        self._stale.clear()

    # --- What ---

    def _send(self) -> None:
        stale, self._stale = self._stale, {}
        for guild_id, what in stale:
            clients = self._watching(guild_id, what)
            if what == "guilds":
                clients = self._unaware_of_guilds(clients)
            if what not in _STATE:
                for client in clients:
                    client.tell_changed(what)
                continue
            try:
                self._update(what, clients)
            except Exception:
                logger.exception("the %s could not be shown in the panel", what)

    def _watching(self, guild_id: int, part: str | None = None) -> set[_Client]:
        """Those that get `part`, or the events, of this guild; 0 stands for all."""
        only_guilds = part is not None and part not in _OF_THE_BOT
        return {
            client
            for client in self._clients
            if guild_id in (0, client.guild_id) and (client.guild_id or not only_guilds)
        }

    def _unaware_of_guilds(self, clients: set[_Client]) -> set[_Client]:
        guilds = self._parts.discord.guilds()
        unaware = {client for client in clients if client.seen["guilds"] != guilds}
        for client in unaware:
            client.seen["guilds"] = guilds
        return unaware

    def _update(self, part: str, clients: set[_Client]) -> None:
        """Give them this part of the state, if it is not what they have already."""
        for guild_id in {client.guild_id for client in clients}:
            state = self._state_of(part, guild_id)
            behind = [
                client
                for client in clients
                if client.guild_id == guild_id
                # The position in a song that hangs stays the same, but not that in the panel.
                and (part == "player" or client.seen.get(part) != state)
            ]
            if behind:
                text = self._text_of(part, state)
                for client in behind:
                    client.seen[part] = state
                    client.put(part, text)

    def _state_of(self, part: str, guild_id: int) -> Any:
        """The content of the message, except for the queue: that can be long, and it is looked
        at much more often than it changes."""
        parts = self._parts
        match part:
            case "player":
                player = parts.commands.player(guild_id)
                if player.current is not None:
                    parts.catalog.remember([player.current.track])
                return player_view(player)
            case "queue":
                # An item gets another track when more is found out about it.
                queue = parts.commands.player(guild_id).queue
                return [(item, item.track) for item in queue.items]
            case "jobs":
                return self._jobs(guild_id)
            case "health":
                health = parts.health
                changed_at = health.cookies_changed_at
                return {
                    "problem": health.problem,
                    "since": health.since,
                    "text": health.text,
                    "cookies": {
                        "present": changed_at is not None,
                        "changed_at": changed_at,
                        "state": health.cookies_state,
                    },
                }
            case "voice":
                discord = parts.discord
                shown = voice_view(discord.voice_channels(guild_id) if guild_id else [])
                return {"connected": discord.connected, **shown}
        raise ValueError(f"unknown part: {part!r}")

    def _text_of(self, part: str, state: Any) -> str:
        if part == "queue":
            self._parts.catalog.remember(track for _, track in state)
            state = {"items": [item_view(item) for item, _ in state]}
        return _dump(part, state)

    def _jobs(self, guild_id: int) -> dict[str, Any]:
        """What the bot is doing right now, for whatever guild, and what went wrong last."""
        saving, jobs = self._parts.commands.saving, self._parts.youtube.jobs
        ops = {job.op for job in jobs}
        titles = {item.id: raw_title(item.track) for item in self._items(saving) if item.id in ops}
        errors = [self._errors[id] for id in {guild_id, 0} if id in self._errors]
        last = max(errors, key=lambda event: event.ts, default=None)
        return {
            "running": [
                {
                    "name": job.name,
                    "title": titles.get(job.op),
                    "seconds": round(max(0.0, time.time() - job.started), 1),
                }
                for job in jobs
            ],
            "saving": [raw_title(item.track) for item in saving],
            "last_error": {"ts": last.ts, "message": plain(last.message)} if last else None,
        }

    def _items(self, saving: list[QueueItem]) -> Iterable[QueueItem]:
        """All that a job can be for."""
        yield from saving
        for player in self._parts.commands.players:
            yield from player.queue.items
            if player.current is not None:
                yield player.current


class _Client:
    """An open panel, and what it still has to get.

    However slow it is, little waits for it: a newer state takes the place of the older one, and
    after too many events it is only told to read the log again.
    """

    def __init__(
        self, socket: web.WebSocketResponse, guild_id: int, transport: asyncio.Transport | None
    ) -> None:
        self.socket = socket
        self.guild_id = guild_id
        # By part, the state it was given last. Also the guilds that it knows.
        self.seen: dict[str, Any] = {}
        self._transport = transport
        self._parts: dict[str, str] = {}
        self._changed: dict[str, None] = {}
        self._events: deque[str] = deque()
        self._stirred = asyncio.Event()

    def put(self, part: str, text: str) -> None:
        self._parts[part] = text
        self._stirred.set()

    def tell_changed(self, what: str) -> None:
        self._changed[what] = None
        self._stirred.set()

    def tell(self, text: str) -> None:
        """Add an event."""
        if "events" in self._changed:
            return  # it will read about this one too
        if len(self._events) == EVENT_LIMIT:
            self._events.clear()
            self.tell_changed("events")
            return
        self._events.append(text)
        self._stirred.set()

    async def send(self) -> None:
        """Send what there is, until it is cancelled or the connection ends."""
        try:
            while True:
                await self._stirred.wait()
                self._stirred.clear()
                while (text := self._next()) is not None:
                    await self.socket.send_str(text)
        except ConnectionError:
            pass  # handle() notices it too
        except Exception:
            logger.exception("sending to a panel failed")
            await self.socket.close(code=WSCloseCode.INTERNAL_ERROR)

    def drop(self) -> None:
        """End the connection without waiting for the panel to take anything."""
        if self._transport is not None:
            self._transport.abort()

    def drop_if_behind(self) -> None:
        """For the end: what it never took would keep the connection open."""
        if self._transport is not None and self._transport.get_write_buffer_size():
            self.drop()

    def _next(self) -> str | None:
        if self._parts:
            return self._parts.pop(next(iter(self._parts)))
        if self._changed:
            what = next(iter(self._changed))
            del self._changed[what]
            return _dump("changed", {"what": what})
        return self._events.popleft() if self._events else None


# Here and not in interfaces.py, which this module needs.
LIVE = web.AppKey("live", Live)


def _is_about_youtube(event: Event) -> bool:
    if event.kind == "command":
        return event.data["action"] == "cookies"
    return event.kind.startswith("youtube_") or event.kind == "cookies_changed"


def _dump(kind: str, content: dict[str, Any]) -> str:
    return json.dumps({"type": kind, **content})
