"""Shared favorites, what autoplay leaves out, statistics, recaps and lyrics."""

import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp import web

from eca_bot.core.answers import Answers
from eca_bot.core.errors import UserError
from eca_bot.core.lyrics import NoLyrics
from eca_bot.core.recaps import KINDS
from eca_bot.core.tracks import public_key, raw_title
from eca_bot.model import Actor, Track
from eca_bot.storage.marks import SHARED
from eca_bot.web.api_player import added_view, call_bot, find_track
from eca_bot.web.guard import actor_of, body_of, guild_of
from eca_bot.web.interfaces import PARTS, Parts
from eca_bot.web.views import recap_view, report_view, track_view

STATS_SECONDS = 60  # that statistics are kept
MAX_STATS = 40

_BAD_PERIOD = "❌ Dönem 7 gün, 30 gün, 1 yıl ya da tüm zamanlar olabilir!"
_BAD_RECAP = "❌ Özet yalnızca haftalık ya da aylık olabilir!"

_STATS = web.AppKey("stats", Answers)


def add_routes(app: web.Application) -> None:
    app[_STATS] = Answers(STATS_SECONDS, MAX_STATS)
    guild = "/api/guilds/{guild_id}"
    app.router.add_get(f"{guild}/favorites", _favorites)
    app.router.add_post(f"{guild}/favorites/add", _add_favorite)
    app.router.add_post(f"{guild}/favorites/remove", _remove_favorite)
    app.router.add_post(f"{guild}/favorites/play", _play_favorites)
    app.router.add_get(f"{guild}/blocks", _blocks)
    app.router.add_post(f"{guild}/blocks/add", _add_block)
    app.router.add_post(f"{guild}/blocks/remove", _remove_block)
    app.router.add_get(f"{guild}/stats", _stats)
    app.router.add_get(f"{guild}/recaps", _recap)
    app.router.add_post(f"{guild}/recaps/send", _send_recap)
    app.router.add_get(f"{guild}/lyrics", _lyrics)


# --- Favorites, only those of all ---


async def _favorites(request: web.Request) -> web.Response:
    parts = request.app[PARTS]
    return _songs(parts, await parts.favorites.tracks(guild_of(request), SHARED))


async def _add_favorite(request: web.Request) -> web.Response:
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    key = (await body_of(request, key=str))["key"]
    track = await _known(parts, guild_id, key, actor, "favorites_add")
    await parts.favorites.add(guild_id, SHARED, track, actor)
    return web.json_response({"title": raw_title(track)})


async def _remove_favorite(request: web.Request) -> web.Response:
    guild_id, key = guild_of(request), (await body_of(request, key=str))["key"]
    favorites = request.app[PARTS].favorites
    track = await favorites.remove(guild_id, SHARED, key, actor_of(request))
    return web.json_response({"title": raw_title(track)})


async def _play_favorites(request: web.Request) -> web.Response:
    guild_id = guild_of(request)
    voice_error = await call_bot(request)
    played = await request.app[PARTS].favorites.play(guild_id, SHARED, actor_of(request))
    return web.json_response({**added_view(played.added, voice_error), "missing": played.missing})


# --- What autoplay leaves out ---


async def _blocks(request: web.Request) -> web.Response:
    parts = request.app[PARTS]
    return _songs(parts, await parts.blocks.tracks(guild_of(request)))


async def _add_block(request: web.Request) -> web.Response:
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    key = (await body_of(request, key=str))["key"]
    track = await _known(parts, guild_id, key, actor, "set_blocked")
    await parts.commands.set_blocked(guild_id, track, True, actor)
    return web.json_response({"title": raw_title(track)})


async def _remove_block(request: web.Request) -> web.Response:
    """Looked up among the blocks: the file of a song can be gone. No mistake if it is in none."""
    parts, guild_id = request.app[PARTS], guild_of(request)
    key = (await body_of(request, key=str))["key"]
    for track in await parts.blocks.tracks(guild_id):
        if public_key(track.key) == key:
            await parts.commands.set_blocked(guild_id, track, False, actor_of(request))
    return web.json_response({})


async def _known(parts: Parts, guild_id: int, key: str, actor: Actor, action: str) -> Track:
    """The song with this key, to be kept."""
    with parts.commands.recorded(action, guild_id, actor, only_failure=True):
        track = await find_track(parts.catalog, key)
        if track.url and track.title == track.url:  # nothing else is known yet
            _, (track, *_) = await parts.commands.find(track.url)
        return track


def _songs(parts: Parts, tracks: list[Track]) -> web.Response:
    parts.catalog.remember(tracks)
    return web.json_response({"songs": [track_view(track) for track in tracks]})


# --- Statistics ---


async def _stats(request: web.Request) -> web.Response:
    parts, guild_id = request.app[PARTS], guild_of(request)
    period, tz = request.query.get("period", ""), parts.settings.get(guild_id, "timezone")
    now = time.time()
    since = _start_of(period, now, tz)
    report = await request.app[_STATS].get(
        (guild_id, period, tz), lambda: parts.stats.report(guild_id, since, now, tz)
    )
    # Also for a kept report: the catalog may have forgotten its songs since.
    summary = report.summary
    parts.catalog.remember(track for track, _ in (*summary.songs, *summary.skipped))
    return web.json_response(report_view(report))


def _start_of(period: str, now: float, tz: str) -> float:
    """Whole days or months, the last of which is not over. Raises a UserError."""
    today = datetime.fromtimestamp(now, ZoneInfo(tz)).replace(
        hour=0, minute=0, second=0, microsecond=0, fold=0
    )
    match period:
        case "week":
            return (today - timedelta(days=6)).timestamp()
        case "month":
            return (today - timedelta(days=29)).timestamp()
        case "year":  # the month after this one, a year ago
            year, month = divmod(today.year * 12 + today.month - 12, 12)
            return today.replace(year=year, month=month + 1, day=1).timestamp()
        case "all":
            return 0.0
    raise UserError(_BAD_PERIOD)


# --- Recaps ---


async def _recap(request: web.Request) -> web.Response:
    """As it would be sent now."""
    guild_id, kind = guild_of(request), _kind_of(request.query.get("kind"))
    view = await request.app[PARTS].recaps.view(guild_id, kind)
    return web.json_response({"recap": recap_view(view) if view is not None else None})


async def _send_recap(request: web.Request) -> web.Response:
    guild_id, kind = guild_of(request), _kind_of((await body_of(request, kind=str))["kind"])
    await request.app[PARTS].recaps.send(guild_id, kind, actor_of(request))
    return web.json_response({})


def _kind_of(kind: Any) -> Any:
    if kind not in KINDS:
        raise UserError(_BAD_RECAP)
    return kind


# --- Lyrics ---


async def _lyrics(request: web.Request) -> web.Response:
    """Not in the log if there are none: an open panel asks for those of every song."""
    guild_of(request)
    parts = request.app[PARTS]
    track = await find_track(parts.catalog, request.query.get("key", ""))
    try:
        lyrics = await parts.lyrics.of(track)
    except NoLyrics as error:
        return web.json_response({"none": str(error)})
    return web.json_response({"text": lyrics.text, "source": lyrics.source})
