"""Playlists, the history, the music folder and YouTube Music."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Hashable
from types import UnionType
from typing import Any

from aiohttp import web

from eca_bot.core.commands import COLLECTION_LIMIT
from eca_bot.core.errors import UserError
from eca_bot.core.plain import storable
from eca_bot.core.playlists import list_address
from eca_bot.core.texts import without_unseen
from eca_bot.core.tracks import raw_title
from eca_bot.model import Actor, Priority, Track
from eca_bot.storage.playlists import folded
from eca_bot.web.api_player import added_view, call_bot, find_track, require_short
from eca_bot.web.guard import actor_of, body_of, fields_in, guild_of, json_of, number_in
from eca_bot.web.interfaces import PARTS, Parts
from eca_bot.web.views import card_view, heard_view, playlist_view, track_view
from eca_bot.youtube import links
from eca_bot.youtube.client import Card
from eca_bot.youtube.errors import TEXTS

MAX_QUERY = 200  # characters, as for /history
MAX_PAGE = 1_000_000  # so that SQLite can count the songs before it
KINDS = ("songs", "albums", "playlists")  # what YouTube Music is searched for
# How many seconds the answers of YouTube Music are kept, and how many searches.
HOME_SECONDS = 3600
SEARCH_SECONDS = 600
MAX_SEARCHES = 50

_LONG_QUERY = f"❌ Arama en fazla {MAX_QUERY} karakter olabilir!"
_NO_QUERY = "❌ Aramak için bir şey yaz!"
_BAD_KIND = "❌ Yalnızca şarkı, albüm ve liste aranabilir!"
_BAD_REF = "❌ Bu bir liste ya da albüm değil!"


class Answers:
    """The last answers to some questions, so that YouTube is asked rarely.

    The same question at the same time is asked once, and goes on if nobody waits for it any more.
    Failures are not kept.
    """

    def __init__(self, seconds: float, most: int) -> None:
        self._seconds = seconds
        self._most = most
        self._kept: dict[Hashable, tuple[float, Any]] = {}  # with their end, the oldest first
        self._asking: dict[Hashable, asyncio.Task] = {}

    async def get(self, question: Hashable, ask: Callable[[], Awaitable[Any]]) -> Any:
        end, answer = self._kept.get(question, (0.0, None))
        if time.monotonic() < end:
            return answer
        task = self._asking.get(question)
        if task is None:
            task = self._asking[question] = asyncio.create_task(self._ask(question, ask))
            # A failure is no news if nobody waits for it any more.
            task.add_done_callback(lambda task: task.cancelled() or task.exception())
        return await asyncio.shield(task)

    async def _ask(self, question: Hashable, ask: Callable[[], Awaitable[Any]]) -> Any:
        try:
            answer = await ask()
        finally:
            del self._asking[question]
        now = time.monotonic()
        self._kept.pop(question, None)
        self._kept = {key: kept for key, kept in self._kept.items() if now < kept[0]}
        while len(self._kept) >= self._most:
            del self._kept[next(iter(self._kept))]
        self._kept[question] = now + self._seconds, answer
        return answer


_HOME = web.AppKey("home", Answers)
_SEARCHES = web.AppKey("searches", Answers)


def add_routes(app: web.Application) -> None:
    app[_HOME] = Answers(HOME_SECONDS, 1)
    app[_SEARCHES] = Answers(SEARCH_SECONDS, MAX_SEARCHES)
    guild = "/api/guilds/{guild_id}"
    app.router.add_get(f"{guild}/playlists", _playlists)
    # The name of a list is never in the path: it can have any character.
    app.router.add_get(f"{guild}/playlists/songs", _songs)
    app.router.add_post(f"{guild}/playlists/add", _add)
    app.router.add_post(f"{guild}/playlists/play", _play)
    for action, (change, fields) in _CHANGES.items():
        app.router.add_post(f"{guild}/playlists/{action}", _handler(change, fields))
    app.router.add_get(f"{guild}/history", _history)
    app.router.add_get(f"{guild}/library", _library)
    app.router.add_get(f"{guild}/explore/home", _home)
    app.router.add_get(f"{guild}/explore/search", _search)
    app.router.add_get(f"{guild}/explore/collection", _collection)


# --- Reading the playlists ---


async def _playlists(request: web.Request) -> web.Response:
    found = await request.app[PARTS].playlists.all(guild_of(request))
    return web.json_response({"playlists": [playlist_view(playlist) for playlist in found]})


async def _songs(request: web.Request) -> web.Response:
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    name = request.query.get("name", "")
    with parts.commands.recorded("playlist_show", guild_id, actor, only_failure=True):
        playlist, tracks, cut = await parts.playlists.content(guild_id, name)
    parts.catalog.remember(tracks)
    return web.json_response(
        {
            **playlist_view(playlist),
            "cut": cut,  # it has more songs than these
            "songs": [track_view(track) for track in tracks],
        }
    )


# --- Changing them ---


async def _create(parts: Parts, guild_id: int, actor: Actor, name: str) -> dict[str, Any]:
    return {"name": await parts.playlists.create(guild_id, name, actor)}


async def _link(parts: Parts, guild_id: int, actor: Actor, name: str, url: str) -> dict[str, Any]:
    require_short(url)
    return {"name": await parts.playlists.link(guild_id, name, url, actor)}


async def _import(parts: Parts, guild_id: int, actor: Actor, name: str, url: str) -> dict[str, Any]:
    require_short(url)
    done = await parts.playlists.import_(guild_id, name, url, actor)
    return {"name": done.name, "count": done.count, "repeated": done.repeated, "cut": done.cut}


async def _remove(parts: Parts, guild_id: int, actor: Actor, name: str, key: str) -> dict[str, Any]:
    return _with_song(*await parts.playlists.remove_key(guild_id, name, key, actor))


async def _move(
    parts: Parts, guild_id: int, actor: Actor, name: str, key: str, before: str | None
) -> dict[str, Any]:
    await parts.playlists.move(guild_id, name, key, before, actor)
    return {}


async def _rename(
    parts: Parts, guild_id: int, actor: Actor, name: str, new_name: str
) -> dict[str, Any]:
    return {"name": await parts.playlists.rename(guild_id, name, new_name, actor)}


async def _delete(parts: Parts, guild_id: int, actor: Actor, name: str) -> dict[str, Any]:
    return {"name": (await parts.playlists.delete(guild_id, name, actor)).name}


type _Change = Callable[..., Awaitable[dict[str, Any]]]
type _Fields = dict[str, type | UnionType]

# With the fields that the panel has to send.
_CHANGES: dict[str, tuple[_Change, _Fields]] = {
    "create": (_create, {"name": str}),
    "link": (_link, {"name": str, "url": str}),
    "import": (_import, {"name": str, "url": str}),
    "remove": (_remove, {"name": str, "key": str}),
    "move": (_move, {"name": str, "key": str, "before": str | None}),
    "rename": (_rename, {"name": str, "new_name": str}),
    "delete": (_delete, {"name": str}),
}


def _handler(
    change: _Change, fields: _Fields
) -> Callable[[web.Request], Awaitable[web.StreamResponse]]:
    async def handle(request: web.Request) -> web.Response:
        guild_id, body = guild_of(request), await body_of(request, **fields)
        answer = await change(request.app[PARTS], guild_id, actor_of(request), **body)
        return web.json_response(answer)

    return handle


async def _add(request: web.Request) -> web.Response:
    """A song that the panel was shown, by its `key`, or what `text` stands for. With `create`,
    which can be left out, the list is made for it."""
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    body = await json_of(request)
    given = "key" if "key" in body else "text"
    name, text = fields_in(body, name=str, **{given: str}).values()
    create = fields_in({"create": False} | body, create=bool)["create"]
    if given == "text":
        require_short(text)
    else:
        with parts.commands.recorded("playlist_add", guild_id, actor, only_failure=True):
            track = await find_track(parts.catalog, text)
        if not track.url or track.title != track.url:
            name = await parts.playlists.add_track(guild_id, name, track, actor, create=create)
            return web.json_response(_with_song(name, track))
        text = track.url  # nothing else is known yet, so it is looked up first
    added = await parts.playlists.add(guild_id, name, text, actor, create=create)
    return web.json_response(_with_song(*added))


async def _play(request: web.Request) -> web.Response:
    guild_id, name = guild_of(request), (await body_of(request, name=str))["name"]
    voice_error = await call_bot(request)
    played = await request.app[PARTS].playlists.play(guild_id, name, actor_of(request))
    answer = added_view(played.added, voice_error)
    return web.json_response({**answer, "missing": played.missing, "cut": played.cut})


def _with_song(name: str, track: Track) -> dict[str, Any]:
    return {"name": name, "title": raw_title(track)}


# --- The history and the music folder ---


async def _history(request: web.Request) -> web.Response:
    """The pages are those of /history, from 1. One past the end is the last one."""
    parts, guild_id = request.app[PARTS], guild_of(request)
    query = _query_of(request)
    number = number_in(request, "page", MAX_PAGE) or 1
    songs, pages = await parts.history.page(guild_id, query, number - 1)
    parts.catalog.remember(heard.track for heard in songs)
    return web.json_response(
        {
            "page": min(number, pages),
            "pages": pages,
            "songs": [heard_view(heard) for heard in songs],
        }
    )


async def _library(request: web.Request) -> web.Response:
    """Only names: with "file:" in front, each is the key of a song."""
    guild_of(request)
    try:
        names = await request.app[PARTS].library.names(_query_of(request))
    except OSError as error:
        raise UserError(TEXTS["file_unreadable"]) from error
    return web.json_response({"names": names})


def _query_of(request: web.Request) -> str:
    query = request.query.get("q", "").strip()
    if len(query) > MAX_QUERY:
        raise UserError(_LONG_QUERY)
    return query


# --- YouTube Music ---


async def _home(request: web.Request) -> web.Response:
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    with parts.commands.recorded("explore_home", guild_id, actor, only_failure=True):
        sections = await request.app[_HOME].get("home", parts.youtube.home)
    return web.json_response(
        {
            "sections": [
                {"title": section.title, "cards": _shown(parts, section.cards)}
                for section in sections
            ]
        }
    )


async def _search(request: web.Request) -> web.Response:
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    query, kind = _query_of(request), request.query.get("kind", "songs")
    query = " ".join(without_unseen(storable(query), keep_looks=True).split())
    if not folded(query):
        raise UserError(_NO_QUERY)
    if kind not in KINDS:
        raise UserError(_BAD_KIND)

    def ask() -> Awaitable[list[Card]]:
        return parts.youtube.find(query, kind)

    with parts.commands.recorded("explore_search", guild_id, actor, only_failure=True):
        cards = await request.app[_SEARCHES].get((folded(query), kind), ask)
    return web.json_response({"cards": _shown(parts, cards)})


def _shown(parts: Parts, cards: list[Card]) -> list[dict[str, Any]]:
    """Also for kept answers: the catalog may have forgotten their songs since."""
    parts.catalog.remember(card.track for card in cards if card.track is not None)
    return [card_view(card) for card in cards]


async def _collection(request: web.Request) -> web.Response:
    """The songs of an album or a playlist, by the `ref` of its card."""
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    ref = request.query.get("ref", "").removeprefix("VL")
    if not links.is_list_id(ref):
        raise UserError(_BAD_REF)
    with parts.commands.recorded("explore_collection", guild_id, actor, only_failure=True):
        title, tracks = await parts.youtube.collection(ref, COLLECTION_LIMIT + 1, Priority.BROWSE)
    shown = tracks[:COLLECTION_LIMIT]
    parts.catalog.remember(shown)
    return web.json_response(
        {
            "ref": ref,
            "title": title,
            "link": list_address(ref),  # for whatever takes a link: /play, link, import
            "cut": len(tracks) > len(shown),  # it has more songs than these
            "songs": [track_view(track) for track in shown],
        }
    )
