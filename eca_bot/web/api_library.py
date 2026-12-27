"""Playlists, the history and the music folder."""

from collections.abc import Awaitable, Callable
from types import UnionType
from typing import Any

from aiohttp import web

from eca_bot.core.errors import UserError
from eca_bot.core.tracks import raw_title
from eca_bot.model import Actor, Track
from eca_bot.web.api_player import added_view, call_bot, find_track, require_short
from eca_bot.web.guard import actor_of, body_of, guild_of, number_in
from eca_bot.web.interfaces import PARTS, Parts
from eca_bot.web.views import heard_view, playlist_view, track_view
from eca_bot.youtube.errors import TEXTS

MAX_QUERY = 200  # characters, as for /history
MAX_PAGE = 1_000_000  # so that SQLite can count the songs before it

_LONG_QUERY = f"❌ Arama en fazla {MAX_QUERY} karakter olabilir!"


def add_routes(app: web.Application) -> None:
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
    """A song that the panel was shown, by its `key`, or what `text` stands for."""
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    name = (await body_of(request, name=str))["name"]
    if "key" not in await request.json():
        text = (await body_of(request, text=str))["text"]
        require_short(text)
        return web.json_response(
            _with_song(*await parts.playlists.add(guild_id, name, text, actor))
        )
    key = (await body_of(request, key=str))["key"]
    with parts.commands.recorded("playlist_add", guild_id, actor, only_failure=True):
        track = await find_track(parts.catalog, key)
    if (
        track.url and track.title == track.url
    ):  # nothing else is known yet, so it is looked up first
        return web.json_response(
            _with_song(*await parts.playlists.add(guild_id, name, track.url, actor))
        )
    name = await parts.playlists.add_track(guild_id, name, track, actor)
    return web.json_response(_with_song(name, track))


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
