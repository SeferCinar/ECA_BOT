"""`GET /health` for Docker and Coolify."""

from collections.abc import Callable

from aiohttp import web

from eca_bot.core.errors import UserError


async def serve_health(
    is_ready: Callable[[], bool], port: int, host: str = "0.0.0.0"
) -> web.AppRunner:
    """Answer 200 `ok` while `is_ready()`, else 503 `starting`. End it with cleanup()."""

    async def health(request: web.Request) -> web.Response:
        if is_ready():
            return web.Response(text="ok")
        return web.Response(status=503, text="starting")

    app = web.Application()
    app.router.add_get("/health", health)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=0.2)
    await runner.setup()
    try:
        await web.TCPSite(runner, host, port).start()
    except OSError as error:
        await runner.cleanup()
        raise UserError(f"❌ {port} numaralı port açılamadı: {error.strerror}") from error
    return runner
