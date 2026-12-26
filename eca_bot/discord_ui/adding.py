"""What every place that queues songs does around it."""

from collections.abc import Awaitable, Callable

import disnake

from eca_bot.core.commands import Commands
from eca_bot.discord_ui.card_manager import CardManager
from eca_bot.discord_ui.channels import ensure_voice
from eca_bot.discord_ui.replies import actor_of
from eca_bot.model import Actor


async def queue_songs[T](
    inter: disnake.Interaction,
    commands: Commands,
    cards: CardManager,
    action: str,
    add: Callable[[Actor], Awaitable[T]],
) -> T:
    """Have the bot in the voice channel of the user and the card where they are, then `add`.

    `action` is what the log calls it if it does not get as far as `add`, which has to send the
    event for everything after that.
    """
    actor = actor_of(inter)
    with commands.recorded(action, inter.guild_id, actor, only_failure=True):
        await ensure_voice(inter, commands)
        cards.use(inter.guild_id, inter.channel)
    return await add(actor)
