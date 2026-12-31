"""The web server: `/health` for Docker and Coolify, the API, and the panel that uses it."""

import hashlib
import time
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path

from aiohttp import web
from aiohttp.http_exceptions import HttpProcessingError

from eca_bot.core.errors import UserError
from eca_bot.player.audio import FILTERS
from eca_bot.player.player import MAX_CROSSFADE, MAX_VOLUME
from eca_bot.player.queue import LOOP_MODES
from eca_bot.web import api_admin, api_fun, api_library, api_player
from eca_bot.web.guard import add_headers, bad_request, guard
from eca_bot.web.interfaces import BUILD, PARTS, Parts
from eca_bot.web.live import LIVE, Live

STATIC = Path(__file__).with_name("static")  # the built panel

_STARTED_AT = web.AppKey("started_at", float)


class _Connection(web.RequestHandler):
    """Answers what is no HTTP without quoting it. The guard never sees that."""

    __slots__ = ()

    def handle_error(
        self,
        request: web.BaseRequest,
        status: int = 500,
        exc: BaseException | None = None,
        message: str | None = None,
    ) -> web.StreamResponse:
        answer = super().handle_error(request, status, exc, message)  # logs it, see logs.py
        if isinstance(exc, HttpProcessingError):
            answer = bad_request()
            answer.force_close()
        return answer


class _Runner(web.AppRunner):
    @property
    def server(self) -> Callable[[], web.RequestHandler] | None:
        """What the site calls for every connection. aiohttp has no option for its class."""
        make = super().server
        if make is None:
            return None

        def connection() -> web.RequestHandler:
            made = make()
            made.__class__ = _Connection
            return made

        return connection


async def serve(
    parts: Parts, port: int, host: str = "0.0.0.0", *, static: Path = STATIC
) -> web.AppRunner:
    """Answer requests from now on. End it with cleanup()."""
    runner = _Runner(make_app(parts, static), access_log=None, shutdown_timeout=0.2)
    await runner.setup()
    try:
        await web.TCPSite(runner, host, port).start()
    except OSError as error:
        await runner.cleanup()
        raise UserError(f"❌ {port} numaralı port açılamadı: {error.strerror}") from error
    return runner


def make_app(parts: Parts, static: Path) -> web.Application:
    app = web.Application(middlewares=[guard])
    app.on_response_prepare.append(add_headers)
    app[PARTS] = parts
    app[_STARTED_AT] = time.time()  # it is made when the bot starts
    app.router.add_get("/health", _health)
    app.router.add_get("/api/bootstrap", _bootstrap)
    api_player.add_routes(app)
    api_library.add_routes(app)
    api_fun.add_routes(app)
    api_admin.add_routes(app)
    live = app[LIVE] = Live(parts)
    app.router.add_get("/api/live", live.handle)
    app.on_shutdown.append(_close_live)
    _add_panel(app, static)
    return app


async def _close_live(app: web.Application) -> None:
    await app[LIVE].close()


async def _health(request: web.Request) -> web.Response:
    """Only tells that the process answers. Without Discord the bot must not count as unhealthy:
    Traefik would take the panel away, which shows what is wrong."""
    return web.Response(text="ok")


async def _bootstrap(request: web.Request) -> web.Response:
    """What the panel has to know first, and what never changes while the bot runs."""
    discord = request.app[PARTS].discord
    return web.json_response(
        {
            "build": request.app[BUILD],
            "connected": discord.connected,
            # As text: JavaScript rounds numbers of this size.
            "guilds": [
                {"id": str(guild.id), "name": guild.name, "icon": guild.icon}
                for guild in discord.guilds()
            ],
            "filters": [{"name": name, "label": label} for name, (label, *_) in FILTERS.items()],
            "loops": LOOP_MODES,
            "max_volume": MAX_VOLUME,
            "max_crossfade": MAX_CROSSFADE,
            "max_upload": request.client_max_size,  # bytes
            "version": version("eca-bot"),
            "started_at": request.app[_STARTED_AT],
        }
    )


def _add_panel(app: web.Application, static: Path) -> None:
    """The page is read once, so that it always is the one that `build` tells of."""
    try:
        page = (static / "index.html").read_bytes()
    except FileNotFoundError:
        page = None
    app[BUILD] = hashlib.sha256(page).hexdigest()[:12] if page is not None else ""

    async def index(request: web.Request) -> web.Response:
        if page is None:
            return web.Response(status=503, text="Panel bu kurulumda yok.")
        return web.Response(
            body=page,
            content_type="text/html",
            charset="utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    app.router.add_get("/", index)
    if (static / "assets").is_dir():
        app.router.add_static("/assets", static / "assets")
        app.on_response_prepare.append(_keep_assets)


async def _keep_assets(request: web.Request, response: web.StreamResponse) -> None:
    """Their names change with their content, so browsers never have to ask again."""
    if request.path.startswith("/assets/") and response.status < 400:
        response.headers["Cache-Control"] = "max-age=31536000, immutable"
