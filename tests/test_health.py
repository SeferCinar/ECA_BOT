import aiohttp
import pytest

from eca_bot.core.errors import UserError
from eca_bot.web.health import serve_health


async def get(port, path="/health"):
    async with (
        aiohttp.ClientSession() as session,
        session.get(f"http://127.0.0.1:{port}{path}") as answer,
    ):
        return answer.status, await answer.text()


def port_of(runner):
    return runner.addresses[0][1]


async def test_health_follows_the_bot():
    ready = False
    runner = await serve_health(lambda: ready, 0, "127.0.0.1")
    try:
        assert await get(port_of(runner)) == (503, "starting")
        ready = True
        assert await get(port_of(runner)) == (200, "ok")
        ready = False
        assert await get(port_of(runner)) == (503, "starting")
        assert (await get(port_of(runner), "/"))[0] == 404
    finally:
        await runner.cleanup()


async def test_port_in_use():
    first = await serve_health(lambda: True, 0, "127.0.0.1")
    try:
        with pytest.raises(UserError, match=str(port_of(first))):
            await serve_health(lambda: True, port_of(first), "127.0.0.1")
    finally:
        await first.cleanup()
