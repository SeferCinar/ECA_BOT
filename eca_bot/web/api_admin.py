"""The settings, the log and the cookies of YouTube."""

import re
from typing import Any

from aiohttp import web

from eca_bot.core.commands import PLAYBACK
from eca_bot.core.errors import UserError
from eca_bot.core.settings import (
    BOT,
    EMBED_CHANNELS,
    MAX_LEAVE_AFTER,
    MAX_LEAVE_MESSAGE,
    MAX_LOG_DAYS,
    MAX_MONTHLY_DAY,
    MIN_LOG_DAYS,
    SETTINGS,
    check,
)
from eca_bot.player.player import MAX_CROSSFADE, MAX_VOLUME
from eca_bot.storage.recorder import LEVELS
from eca_bot.web.guard import Refused, actor_of, body_of, guild_of, id_in, number_in
from eca_bot.web.interfaces import PARTS
from eca_bot.web.views import stored_view

PAGE, MAX_PAGE = 100, 200  # events
MAX_ROW = 2**63 - 1  # SQLite takes no larger number

# For the panel, which cannot ask check(). Of texts it is their length.
_BOUNDS = {
    "volume": (0, MAX_VOLUME),
    "crossfade": (0, MAX_CROSSFADE),
    "leave_after": (0, MAX_LEAVE_AFTER),
    "leave_message": (1, MAX_LEAVE_MESSAGE),
    "weekly_day": (0, 6),
    "monthly_day": (1, MAX_MONTHLY_DAY),
    "log_days": (MIN_LOG_DAYS, MAX_LOG_DAYS),
}
_CHANNELS = ("leave_channel", "card_channel", "alert_channel", "recap_channel")
_IDS = (*_CHANNELS, "alert_user")  # as text, like all ids

# Chosen by the panel for each upload. It comes back in the events about it.
_UPLOAD_ID = re.compile(r"[0-9a-f]{32}")

_REST_CHANGED = "Diğer ayarlar değişti."
_TOO_LARGE = "❌ Dosya çok büyük! (en fazla 1 MB)"
_NO_LEVEL = f"❌ Geçersiz log düzeyi! Seçenekler: {', '.join(LEVELS)}"


def add_routes(app: web.Application) -> None:
    guild = "/api/guilds/{guild_id}"
    app.router.add_get(f"{guild}/settings", _settings)
    app.router.add_patch(f"{guild}/settings", _change_settings)
    app.router.add_get(f"{guild}/events", _events)
    app.router.add_post("/api/cookies", _upload_cookies)


# --- The settings ---


async def _settings(request: web.Request) -> web.Response:
    parts, guild_id = request.app[PARTS], guild_of(request)
    values = {key: parts.settings.get(guild_id, key) for key in SETTINGS}
    for key in _IDS:
        if values[key] is not None:
            values[key] = str(values[key])
    people = await parts.events.people(guild_id)
    return web.json_response(
        {
            "values": values,
            "names": {key: setting.name for key, setting in SETTINGS.items()},
            "of_the_bot": [key for key, setting in SETTINGS.items() if setting.of_the_bot],
            "bounds": {key: {"min": least, "max": most} for key, (least, most) in _BOUNDS.items()},
            "text_channels": [
                {
                    "id": str(channel.id),
                    "name": channel.name,
                    "writable": channel.writable,
                    "embeds": channel.embeds,
                }
                for channel in parts.discord.text_channels(guild_id)
            ],
            "people": [{"id": str(user_id), "name": name} for user_id, name in people],
        }
    )


async def _change_settings(request: web.Request) -> web.Response:
    """If a value is refused, nothing changes at all. Only a player can still fail after that."""
    parts, guild_id, actor = request.app[PARTS], guild_of(request), actor_of(request)
    given = (await body_of(request, values=dict))["values"]
    commands = parts.commands
    with commands.recorded("set_setting", guild_id, actor, only_failure=True):
        values = {key: _value_in(given, key) for key in given}
        for key in _CHANNELS:
            if values.get(key) is not None:
                embeds = key in EMBED_CHANNELS
                parts.discord.require_writable(guild_id, values[key], embeds=embeds)

    others = {key: value for key, value in values.items() if key not in PLAYBACK}
    if others:
        about_the_bot = all(SETTINGS[key].of_the_bot for key in others)
        await commands.set_settings(BOT if about_the_bot else guild_id, others, actor)
    errors = []
    for key in values:
        if key in PLAYBACK:
            try:
                await commands.set_setting(guild_id, key, values[key], actor)
            except UserError as error:
                errors.append(str(error))
    if errors:
        rest = [_REST_CHANGED] if len(errors) < len(values) else []
        raise UserError(" ".join([*dict.fromkeys(errors), *rest]))
    return web.json_response({})  # the panel is told to read them again


def _value_in(given: dict[str, Any], key: str) -> Any:
    """What the bot calls this value. Raises a UserError if the setting cannot have it."""
    value = given[key]
    if key in _IDS and value is not None:
        try:
            value = id_in(given, key)
        except UserError as error:
            raise UserError(SETTINGS[key].refusal) from error
    elif key == "filter" and value == "off":  # as for set_setting()
        value = None
    check(key, value)
    return value


# --- The log ---


async def _events(request: web.Request) -> web.Response:
    guild_id, query = guild_of(request, none=True), request.query
    level = query.get("level") or "info"
    if level not in LEVELS:
        raise UserError(_NO_LEVEL)
    events = await request.app[PARTS].events.page(
        guild_id,
        min_level=level,
        kinds=[kind for kind in query.getall("kind", []) if kind],
        op=query.get("op") or None,
        query=query.get("q", "").strip(),
        before=number_in(request, "before", MAX_ROW),
        limit=number_in(request, "limit", MAX_PAGE) or PAGE,
    )
    return web.json_response({"events": [stored_view(event) for event in events]})


# --- The cookies ---


async def _upload_cookies(request: web.Request) -> web.Response:
    """The body is the file. It is the login of an account, so nothing of it may be told on."""
    parts = request.app[PARTS]
    upload = request.headers.get("X-Upload-Id", "")
    about = {"upload": upload} if _UPLOAD_ID.fullmatch(upload) else {}
    try:
        body = await request.read()
    except web.HTTPRequestEntityTooLarge:  # over 1 MB, as for every request
        body = None
    with parts.commands.recorded("cookies", BOT, actor_of(request), **about):
        if body is None:
            raise Refused(413, _TOO_LARGE)
        # Trying it can take longer than the panel gets to wait for the answer.
        parts.commands.bus.emit(
            "cookies_received", "🍪 Çerez dosyası alındı.", level="debug", guild_id=BOT, **about
        )
        text = await parts.health.replace_cookies(body.decode("utf-8-sig", "replace"))
    return web.json_response({"text": text})
