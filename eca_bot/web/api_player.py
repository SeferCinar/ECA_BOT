"""Playing and the queue."""

from types import UnionType

from aiohttp import web

from eca_bot.core.commands import Added, bare_video
from eca_bot.core.errors import UserError
from eca_bot.core.tracks import raw_title
from eca_bot.model import Track
from eca_bot.web.catalog import Catalog
from eca_bot.web.guard import Refused, actor_of, body_of, guild_of
from eca_bot.web.interfaces import PARTS
from eca_bot.youtube import links

# What the panel may do with Commands.do(), and the fields it has to send for it.
FIELDS: dict[str, dict[str, type | UnionType]] = {
    "skip": {},
    "previous": {},
    "pause": {},
    "resume": {},
    "stop": {},
    "shuffle": {},
    "clear": {},
    "seek": {"to": str},
    "remove": {"item_id": str},
    "move": {"item_id": str, "before": str | None},
    "volume": {"level": int},
    "loop": {"mode": str},
    "filter": {"name": str | None},
    "crossfade": {"seconds": int},
    "normalize": {"on": bool},
    "autoplay": {"on": bool},
}

MAX_TEXT = 2000  # characters of what is searched or pasted

_NO_ACTION = "❌ Böyle bir komut yok!"
_TOO_LONG = f"❌ Şarkı adı veya link en fazla {MAX_TEXT} karakter olabilir!"


def add_routes(app: web.Application) -> None:
    guild = "/api/guilds/{guild_id}"
    app.router.add_post(f"{guild}/do/{{action}}", _do)
    app.router.add_post(f"{guild}/play", _play)
    app.router.add_post(f"{guild}/queue", _queue)
    app.router.add_post(f"{guild}/save", _save)


async def _do(request: web.Request) -> web.Response:
    guild_id, action = guild_of(request), request.match_info["action"]
    if action not in FIELDS:
        raise Refused(404, _NO_ACTION)
    fields = FIELDS[action]
    args = await body_of(request, **fields) if fields else {}
    await request.app[PARTS].commands.do(guild_id, action, actor_of(request), **args)
    return web.json_response({})  # the live state shows what came of it


async def _play(request: web.Request) -> web.Response:
    guild_id, text = guild_of(request), (await body_of(request, text=str))["text"]
    if len(text) > MAX_TEXT:
        raise UserError(_TOO_LONG)
    added = await request.app[PARTS].commands.play(guild_id, text, actor_of(request))
    return _added(added)


async def _queue(request: web.Request) -> web.Response:
    """Queue a song that the panel was shown."""
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    key = (await body_of(request, key=str))["key"]

    async def fetch() -> tuple[None, list[Track]]:
        return None, [await _track(parts.catalog, key)]

    # Found while it has its place in the line: however long that takes, the order stays.
    return _added(await parts.commands.add_tracks(guild_id, fetch, actor, action="add_track"))


async def _track(catalog: Catalog, key: str) -> Track:
    """Like Catalog.find(), but also gives videos of YouTube that the bot does not know."""
    try:
        return await catalog.find(key)
    except UserError:
        video_id = key.removeprefix("yt:")
        if video_id != key and links.parse(f"https://youtu.be/{video_id}") == links.Video(video_id):
            return bare_video(video_id)
        raise


async def _save(request: web.Request) -> web.Response:
    guild_id, body = guild_of(request), await body_of(request, item_id=str)
    await request.app[PARTS].commands.save_track(guild_id, body["item_id"], actor_of(request))
    return web.json_response({})  # how it ends, an event tells


def _added(added: Added) -> web.Response:
    title = added.title  # of the list
    return web.json_response(
        {
            "count": len(added.items),
            "title": raw_title(added.items[0].track) if title is None else title,
            "position": added.position,
            "connected": added.connected,
            "paused": added.paused,
        }
    )
