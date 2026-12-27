"""The tool that shows the panel without Discord, started as people start it."""

import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path

import aiohttp
import pytest

TOOL = Path(__file__).parents[1] / "tools" / "panel_demo.py"
SECONDS = 60


async def test_demo_serves_a_playing_bot_and_leaves_nothing_behind(tmp_path):
    env = os.environ | dict.fromkeys(("TMP", "TEMP", "TMPDIR"), str(tmp_path))
    tool = await asyncio.create_subprocess_exec(
        *(sys.executable, str(TOOL), "--port", "0"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    output = []

    async def read():
        async for line in tool.stdout:
            output.append(line.decode())

    reading = asyncio.create_task(read())
    try:
        async with asyncio.timeout(SECONDS):
            while not (found := re.search(r"http://127\.0\.0\.1:\d+", "".join(output))):
                assert tool.returncode is None, "".join(output)
                await asyncio.sleep(0.05)
            await use(found[0])
            code = await tool.wait()
            await reading
    except TimeoutError:
        pytest.fail(f"not done after {SECONDS} s:\n{''.join(output)}")
    finally:
        if tool.returncode is None:
            tool.kill()
            await tool.wait()
        reading.cancel()
        await asyncio.wait([reading])
    assert code == 0, "".join(output)
    assert "Traceback" not in "".join(output)
    assert list(tmp_path.iterdir()) == []


async def use(address):
    async with aiohttp.ClientSession(address, headers={"Origin": address}) as session:
        async with session.get("/api/bootstrap") as answer:
            bootstrap = await answer.json()
        assert bootstrap["connected"]
        guild = bootstrap["guilds"][0]["id"]

        async with session.ws_connect(f"/api/live?guild={guild}") as socket:

            async def next_of(kind, wanted=lambda message: True):
                while (message := await socket.receive_json())["type"] != kind or not wanted(
                    message
                ):
                    pass
                return message

            playing = await next_of("player", lambda player: player["state"] == "playing")
            async with session.post(f"/api/guilds/{guild}/do/skip") as answer:
                assert answer.status == 200
            first = playing["current"]["id"]
            await next_of("player", lambda player: player["current"]["id"] != first)

        cover = playing["current"]["track"]["thumbnail"]
        assert cover.startswith(f"{address}/")  # else the content security policy refuses it
        async with session.get(cover) as answer:
            assert (answer.status, answer.content_type) == (200, "image/svg+xml")
        async with session.post("/demo/stop") as answer:
            assert answer.status == 200
