"""The connection to Discord, which waits at the start until Discord can be reached."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp
import disnake
from disnake.ext import commands as ext

FIRST_PAUSE = 5  # seconds; doubled after each try
LONGEST_PAUSE = 60

pause = asyncio.sleep


class _PatientClient(disnake.Client):
    """Tries again while Discord cannot be reached. Once connected, disnake does that itself.

    Each failed try is the event "unreachable" for listeners, with the reason and the seconds
    until the next one.
    """

    async def login(self, token: str) -> None:
        log_in = super().login

        async def attempt() -> None:
            # disnake opens a new session for every login, and would leave the last one open.
            await self.http.close()
            await log_in(token)

        await self._outlast(attempt)

    async def connect(self, **options: Any) -> None:
        connect = super().connect
        await self._outlast(lambda: connect(**options))

    async def _outlast(self, attempt: Callable[[], Awaitable[None]]) -> None:
        seconds = FIRST_PAUSE
        while True:
            try:
                return await attempt()
            except Exception as error:
                if not _is_away(error):
                    raise
                self.dispatch("unreachable", _reason(error), seconds)
            await pause(seconds)
            seconds = min(2 * seconds, LONGEST_PAUSE)


class Bot(ext.InteractionBot, _PatientClient):
    """In this order the login of InteractionBot runs once, around all tries of _PatientClient.
    It prepares sending the commands to Discord, which must not happen once per try."""


def _is_away(error: BaseException | None) -> bool:
    """Whether Discord or the network fails, and not something that waiting does not help."""
    if isinstance(error, disnake.GatewayNotFound):
        error = error.__cause__  # the answer of Discord
    if isinstance(error, disnake.HTTPException):
        return error.status == 429 or error.status >= 500
    return isinstance(error, (aiohttp.ClientError, OSError))  # TimeoutError is an OSError


def _reason(error: Exception) -> str:
    if isinstance(error, disnake.HTTPException):
        return f"HTTP {error.status}"  # its text can be a whole page
    return f"{type(error).__name__}: {error}"
