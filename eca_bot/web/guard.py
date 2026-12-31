"""What holds for every request and every answer, and reading a request safely."""

import logging
import re
from types import UnionType
from typing import Any

from aiohttp import web
from yarl import URL

from eca_bot.core.errors import UserError
from eca_bot.core.texts import UNEXPECTED, without_unseen
from eca_bot.model import Actor, Requester
from eca_bot.web.interfaces import PARTS

logger = logging.getLogger(__name__)

MAX_NAME = 40  # characters

_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
_ID = re.compile(r"[0-9]{1,20}")
_NUMBER = re.compile(r"[0-9]{1,19}")
_PLAIN_TEXT = "/api/cookies"  # the only address that takes something else than JSON

_STARTED = web.RequestKey("started", web.StreamResponse)  # the answer, once it is being sent

_FOREIGN = "❌ Bu istek panelin kendi adresinden gelmedi!"
_NOT_JSON = "❌ İstek JSON olmalı!"
_BAD_BODY = "❌ Geçersiz istek!"
_NO_GUILD = "❌ Böyle bir sunucu yok ya da bot orada değil!"
# For the refusals of aiohttp itself.
_TEXTS = {404: "❌ Böyle bir adres yok!", 413: "❌ İstek çok büyük!"}


class Refused(UserError):
    """A UserError with a status of its own. All others are answered with 400."""

    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


@web.middleware
async def guard(request: web.Request, handler: Any) -> web.StreamResponse:
    """Refuse what other pages send, and answer every failure with JSON."""
    try:
        _check(request)
        return await handler(request)
    except Exception as error:
        started = request.get(_STARTED)
        if started is None:
            return _answer_to(request, error)
        # A second answer would arrive as a part of the first one.
        logger.exception("%s %s failed after it was answered", request.method, request.path)
        started.force_close()
        return started


def _answer_to(request: web.Request, error: Exception) -> web.Response:
    if isinstance(error, UserError):
        return _failure(error.status if isinstance(error, Refused) else 400, str(error))
    if _is_of_the_sender(request, error):  # the text of the error can quote the body
        logger.info(
            "%s %s was not received: %s", request.method, request.path, type(error).__name__
        )
        return bad_request()
    if isinstance(error, web.HTTPException):
        answer = _failure(error.status, _TEXTS.get(error.status, _BAD_BODY))
        if "Allow" in error.headers:
            answer.headers["Allow"] = error.headers["Allow"]
        return answer
    logger.error("%s %s failed", request.method, request.path, exc_info=error)
    return _failure(500, UNEXPECTED)


def bad_request() -> web.Response:
    return _failure(400, _BAD_BODY)


def _is_of_the_sender(request: web.Request, error: Exception) -> bool:
    """Whether the body could not be read: it is broken, or the connection was lost."""
    lost = isinstance(error, OSError) and request.transport is None
    return lost or isinstance(error, web.RequestPayloadError)


async def add_headers(request: web.Request, response: web.StreamResponse) -> None:
    """For on_response_prepare, which sees every answer: errors, files and WebSockets too."""
    request[_STARTED] = response
    response.headers.update(_HEADERS)
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"


def actor_of(request: web.Request) -> Actor:
    """Who sent the request, as Cloudflare tells it. Only a name: it gives no rights."""
    email = request.headers.get("Cf-Access-Authenticated-User-Email", "")
    # Bytes that are no UTF-8 arrive as characters that cannot be saved.
    name = email.partition("@")[0].encode("utf-8", "ignore").decode("utf-8")
    name = without_unseen(name).strip()[:MAX_NAME]
    return Actor(Requester(0, name or "Panel"), via="web")


def guild_of(request: web.Request, *, none: bool = False) -> int:
    """The guild in the path or in `?guild=`. With `none`, 0 stands for no guild."""
    text = request.match_info.get("guild_id") or request.query.get("guild", "")
    if none and text == "0":
        return 0
    for guild in request.app[PARTS].discord.guilds():
        if str(guild.id) == text:
            return guild.id
    raise Refused(404, _NO_GUILD)


async def body_of(request: web.Request, **fields: type | UnionType) -> dict[str, Any]:
    """The fields of the JSON body. Raises a UserError if one is missing or of another type."""
    return fields_in(await json_of(request), **fields)


async def json_of(request: web.Request) -> dict[str, Any]:
    """The whole JSON body, for fields_in()."""
    try:
        body = await request.json()
    except (ValueError, LookupError, RecursionError) as error:  # LookupError: unknown charset
        raise UserError(_BAD_BODY) from error
    if not isinstance(body, dict):
        raise UserError(_BAD_BODY)
    return body


def fields_in(body: dict[str, Any], **fields: type | UnionType) -> dict[str, Any]:
    """See body_of()."""
    for name, kind in fields.items():
        if name not in body or not _is_a(body[name], kind):
            raise UserError(f"{_BAD_BODY} ({name})")
    return {name: body[name] for name in fields}


def id_in(body: dict[str, Any], name: str) -> int:
    """An id of Discord, which JSON has as text. Raises a UserError if it is none."""
    if not isinstance(body[name], str) or not _ID.fullmatch(body[name]):
        raise UserError(f"{_BAD_BODY} ({name})")
    return int(body[name])


def number_in(request: web.Request, name: str, most: int) -> int | None:
    """A number of the query, from 1 to `most`. None if it is not given."""
    text = request.query.get(name)
    if not text:
        return None
    if not _NUMBER.fullmatch(text) or not 1 <= int(text) <= most:
        raise UserError(f"❌ Geçersiz sayı! ({name}: 1-{most})")
    return int(text)


def _is_a(value: Any, kind: type | UnionType) -> bool:
    if isinstance(value, bool):  # True is an int too
        return kind is bool
    return isinstance(value, kind)


def _check(request: web.Request) -> None:
    changes = request.method not in ("GET", "HEAD")
    # Any page may open a WebSocket to any address, and read what it sends.
    is_websocket = "websocket" in request.headers.get("Upgrade", "").lower()
    if (changes or is_websocket) and not _is_from_the_panel(request):
        raise Refused(403, _FOREIGN)
    # It could not read the answer, but asking alone can make the bot search YouTube. Browsers
    # tell where a request comes from, others leave the header out.
    is_foreign = request.headers.get("Sec-Fetch-Site") == "cross-site"
    if is_foreign and request.path.startswith("/api/"):
        raise Refused(403, _FOREIGN)
    is_json = request.content_type == "application/json" or request.path == _PLAIN_TEXT
    if changes and request.body_exists and not is_json:
        raise Refused(415, _NOT_JSON)


def _is_from_the_panel(request: web.Request) -> bool:
    """Whether `Origin` and `Host` are the same address.

    Without the scheme: Traefik takes the TLS off, so the bot does not know its own. `Host` gets
    that of `Origin`, as the default port, which both can leave out, depends on it.
    """
    try:
        origin = URL(request.headers.get("Origin", ""))
        host = URL(f"{origin.scheme}://{request.headers.get('Host', '')}")
        same = (origin.host, origin.port) == (host.host, host.port)
    except ValueError:
        return False
    return same and origin.scheme in ("http", "https") and bool(origin.host)


def _failure(status: int, text: str) -> web.Response:
    return web.json_response({"error": text}, status=status)
