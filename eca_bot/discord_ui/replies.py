"""Answers to interactions, and the one place where their errors end up."""

import logging

import aiohttp
import disnake

from eca_bot.core.errors import UserError
from eca_bot.model import Actor, Requester

logger = logging.getLogger(__name__)

NO_MENTIONS = disnake.AllowedMentions.none()
NOTHING_PLAYING = "❌ Şu anda hiçbir şarkı çalmıyor!"

# What talking to Discord can raise when it is Discord or the network that fails.
DISCORD_ERRORS = (disnake.DiscordException, aiohttp.ClientError, OSError)

_UNEXPECTED = "❌ Beklenmeyen bir hata oluştu, tekrar dene."
_CONTENT_LIMIT = 2000
_UNKNOWN_INTERACTION = 10062


def actor_of(inter: disnake.Interaction, via: str = "discord") -> Actor:
    return Actor(Requester(inter.author.id, inter.author.display_name), via)


async def answer(
    inter: disnake.Interaction,
    text: str | None = None,
    *,
    embed: disnake.Embed | None = None,
    view: disnake.ui.View | None = None,
) -> None:
    """The one reply to a command, whether it was deferred or not."""
    parts = {"content": text, "embed": embed, "view": view}
    options = {name: value for name, value in parts.items() if value is not None}
    if inter.response.is_done():
        await inter.edit_original_response(**options, allowed_mentions=NO_MENTIONS)
    else:
        await inter.response.send_message(**options, allowed_mentions=NO_MENTIONS)


async def report_error(inter: disnake.Interaction, error: Exception) -> None:
    """Tell the user, and only them, what went wrong. Never raises."""
    error = getattr(error, "original", error)  # what a command raised arrives wrapped
    if _is_expired(error):
        logger.warning("an interaction expired before it was answered: %s", error)
        return
    if isinstance(error, UserError):
        text = str(error)[:_CONTENT_LIMIT]
    else:
        logger.error("an interaction failed unexpectedly", exc_info=error)
        text = _UNEXPECTED
    try:
        await _tell_privately(inter, text)
    except Exception as failure:
        known = isinstance(failure, DISCORD_ERRORS)
        logger.warning("could not tell a user about an error: %s", failure, exc_info=not known)


def _is_expired(error: Exception) -> bool:
    if isinstance(error, disnake.InteractionTimedOut):
        return True
    return isinstance(error, disnake.NotFound) and error.code == _UNKNOWN_INTERACTION


async def _tell_privately(inter: disnake.Interaction, text: str) -> None:
    response = inter.response
    if not response.is_done():
        await response.send_message(text, ephemeral=True, allowed_mentions=NO_MENTIONS)
        return
    if response.type is disnake.InteractionResponseType.deferred_channel_message:
        # "Bot is thinking..." is visible to all, and a followup would take its place.
        try:
            await inter.delete_original_response()
        except DISCORD_ERRORS as error:
            logger.warning("could not remove a pending reply: %s", error)
    await inter.followup.send(text, ephemeral=True, allowed_mentions=NO_MENTIONS)
