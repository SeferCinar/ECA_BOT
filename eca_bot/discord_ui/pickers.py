"""Buttons under replies: choosing a search result and turning the pages of the queue."""

import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from functools import partial

import disnake

from eca_bot.core.errors import UserError
from eca_bot.discord_ui.pages import RESULTS, page_count, queue_embed
from eca_bot.discord_ui.replies import DISCORD_ERRORS, NO_MENTIONS, report_error
from eca_bot.discord_ui.text import clip
from eca_bot.model import Track
from eca_bot.player.player import Player

logger = logging.getLogger(__name__)

PAGES_TIMEOUT = 120.0


async def remove_buttons(inter: disnake.Interaction) -> None:
    try:
        await inter.edit_original_response(view=None)
    except DISCORD_ERRORS as error:
        logger.warning("could not remove the buttons of a reply: %s", error)


class SearchView(disnake.ui.View):
    """One button per result, for the one who asked. Ends with the first choice.

    Without a timeout of its own: every press, also one by others, would start it again.
    """

    def __init__(
        self,
        asker_id: int,
        tracks: list[Track],
        choose: Callable[[disnake.MessageInteraction, Track], Awaitable[None]],
        checking: Callable[[disnake.MessageInteraction, str], AbstractContextManager],
    ) -> None:
        """`checking` goes around whatever can refuse a press, with the action it is for."""
        super().__init__(timeout=None)
        self._asker_id = asker_id
        self._choose = choose
        self._checking = checking
        for number, track in enumerate(tracks[:RESULTS], 1):
            button = disnake.ui.Button(
                label=clip(f"{number}. {track.title}", 80), style=disnake.ButtonStyle.primary
            )
            button.callback = partial(self._pressed, track)
            self.add_item(button)

    async def interaction_check(self, interaction: disnake.MessageInteraction) -> bool:
        with self._checking(interaction, "add_track"):
            if interaction.author.id != self._asker_id:
                raise UserError("❌ Bu aramayı sen yapmadın, kendin `/search` yazabilirsin!")
        return True

    async def _pressed(self, track: Track, inter: disnake.MessageInteraction) -> None:
        with self._checking(inter, "add_track"):
            if self.is_finished():
                raise UserError("⌛ Bu arama kapandı, tekrar `/search` yaz!")
        self.stop()
        await inter.response.edit_message(view=None)
        await self._choose(inter, track)

    async def on_error(
        self, error: Exception, item: disnake.ui.Item, interaction: disnake.MessageInteraction
    ) -> None:
        await report_error(interaction, error)


class QueueView(disnake.ui.View):
    """Turns the pages. Each press shows the queue as it is then."""

    def __init__(self, player: Player, asked: disnake.Interaction) -> None:
        super().__init__(timeout=PAGES_TIMEOUT)
        self._player = player
        self._asked = asked
        self._page = 0
        self._back = self._add_button("◀️", -1)
        self._forward = self._add_button("▶️", 1)
        self._update()

    def _add_button(self, emoji: str, step: int) -> disnake.ui.Button:
        button = disnake.ui.Button(emoji=emoji)
        button.callback = partial(self._turn, step)
        self.add_item(button)
        return button

    def _update(self) -> None:
        self._back.disabled = self._page <= 0
        self._forward.disabled = self._page >= page_count(self._player) - 1

    async def _turn(self, step: int, inter: disnake.MessageInteraction) -> None:
        self._page = max(0, min(self._page + step, page_count(self._player) - 1))
        self._update()
        embed = queue_embed(self._player, self._page)
        await inter.response.edit_message(embed=embed, view=self, allowed_mentions=NO_MENTIONS)

    async def on_timeout(self) -> None:
        await remove_buttons(self._asked)

    async def on_error(
        self, error: Exception, item: disnake.ui.Item, interaction: disnake.MessageInteraction
    ) -> None:
        await report_error(interaction, error)
