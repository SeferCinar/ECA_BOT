"""Shows a recap in the channel chosen for it."""

import asyncio
import logging

import disnake

from eca_bot.core.errors import UserError
from eca_bot.core.recap_text import RecapView
from eca_bot.core.settings import Settings
from eca_bot.discord_ui.channels import NotKnownYet, chosen_channel
from eca_bot.discord_ui.replies import DISCORD_ERRORS, NO_MENTIONS
from eca_bot.discord_ui.text import safe

logger = logging.getLogger(__name__)

WAIT_SECONDS = 30.0  # for Discord to send the guild again
POLL_SECONDS = 1.0
SEND_TIMEOUT = 30.0

# Limits of Discord.
_FIELD, _EMBED = 1024, 6000
_LINE = 300

_NOT_USABLE = "🚫 Özet kanalına yazamıyorum: kanal silinmiş ya da iznim yok."
_NOT_SENT = "🔌 Discord özeti kabul etmedi, birazdan tekrar denenecek."


class RecapPoster:
    def __init__(self, bot: disnake.Client, settings: Settings) -> None:
        self._bot = bot
        self._settings = settings

    async def post(self, guild_id: int, view: RecapView) -> None:
        """Raises a UserError if it could not be sent."""
        channel = await self._channel(guild_id)
        if channel is None:
            raise UserError(_NOT_USABLE)
        try:
            async with asyncio.timeout(SEND_TIMEOUT):
                await channel.send(embed=recap_embed(view), allowed_mentions=NO_MENTIONS)
        except DISCORD_ERRORS as error:  # a TimeoutError is an OSError
            logger.warning("could not send a recap: %r", error)
            raise UserError(_NOT_SENT) from error

    async def _channel(self, guild_id: int) -> disnake.abc.Messageable | None:
        deadline = asyncio.get_running_loop().time() + WAIT_SECONDS
        while True:
            try:
                return chosen_channel(self._bot, self._settings, guild_id, "recap_channel")
            except NotKnownYet:
                if asyncio.get_running_loop().time() >= deadline:
                    return None
                await asyncio.sleep(POLL_SECONDS)


def recap_embed(view: RecapView) -> disnake.Embed:
    """Lines for which there is no room are left out."""
    embed = disnake.Embed(
        title=safe(view.title, 256), description=safe(view.intro, _LINE), color=disnake.Color.gold()
    )
    room = _EMBED - len(embed)
    for heading, lines in view.sections:
        name = safe(heading, 256)
        text, most = "", min(_FIELD, room - len(name))
        for line in lines:
            longer = f"{text}\n{safe(line, _LINE)}".strip()
            if len(longer) > most:
                break
            text = longer
        if text:
            embed.add_field(name, text, inline=False)
            room -= len(name) + len(text)
    return embed
