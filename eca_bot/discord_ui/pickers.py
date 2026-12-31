"""Buttons and menus under replies: choosing a song and turning pages."""

import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from functools import partial

import disnake

from eca_bot.core.errors import UserError
from eca_bot.core.texts import format_time
from eca_bot.core.tracks import raw_title
from eca_bot.discord_ui.pages import PAGE, RESULTS, page_count, queue_embed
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


class _PagesView(disnake.ui.View):
    """Everybody can turn the pages, until nobody has used the view for a while."""

    def __init__(self, asked: disnake.Interaction) -> None:
        super().__init__(timeout=PAGES_TIMEOUT)
        # The latest interaction that was answered. Discord takes changes of a reply only for
        # 15 minutes after one, and none at all for one that expired unanswered.
        self._last_use = asked
        self._page = 0
        self._back = self._add_button("◀️", -1)
        self._forward = self._add_button("▶️", 1)

    def _add_button(self, emoji: str, step: int) -> disnake.ui.Button:
        button = disnake.ui.Button(emoji=emoji, row=1)
        button.callback = partial(self._turn, step)
        self.add_item(button)
        return button

    def _be_at(self, page: int, pages: int) -> None:
        self._page = max(0, min(page, pages - 1))
        self._back.disabled = self._page <= 0
        self._forward.disabled = self._page >= pages - 1

    async def _turn(self, step: int, inter: disnake.MessageInteraction) -> None:
        raise NotImplementedError

    async def on_timeout(self) -> None:
        await remove_buttons(self._last_use)

    async def on_error(
        self, error: Exception, item: disnake.ui.Item, interaction: disnake.MessageInteraction
    ) -> None:
        await report_error(interaction, error)


class QueueView(_PagesView):
    """Each press shows the queue as it is then."""

    def __init__(self, player: Player, asked: disnake.Interaction) -> None:
        super().__init__(asked)
        self._player = player
        self._be_at(0, page_count(player))

    async def _turn(self, step: int, inter: disnake.MessageInteraction) -> None:
        self._be_at(self._page + step, page_count(self._player))
        embed = queue_embed(self._player, self._page)
        await inter.response.edit_message(embed=embed, view=self, allowed_mentions=NO_MENTIONS)
        self._last_use = inter


class FixedPagesView(_PagesView):
    """Pages that are all there from the start."""

    def __init__(self, asked: disnake.Interaction, pages: list[disnake.Embed]) -> None:
        super().__init__(asked)
        self._pages = pages
        self._be_at(0, len(pages))

    async def _turn(self, step: int, inter: disnake.MessageInteraction) -> None:
        self._be_at(self._page + step, len(self._pages))
        embed = self._pages[self._page]
        await inter.response.edit_message(embed=embed, view=self, allowed_mentions=NO_MENTIONS)
        self._last_use = inter


@dataclass(frozen=True, slots=True)
class TracksPage:
    embed: disnake.Embed
    tracks: list[Track]  # at least one
    number: int  # from 0
    pages: int


class TracksView(_PagesView):
    """Songs to choose from, page by page. Everybody can choose, as often as they like."""

    def __init__(
        self,
        asked: disnake.Interaction,
        first: TracksPage,
        load: Callable[[int], Awaitable[TracksPage]],
        choose: Callable[[disnake.MessageInteraction, Track], Awaitable[None]],
    ) -> None:
        """`load` gets the number of a page, which can be past the end by now."""
        super().__init__(asked)
        self._load = load
        self._choose = choose
        # All that were ever in the menu: somebody can choose while somebody else turns the page.
        self._offered: list[Track] = []
        self._menu = disnake.ui.StringSelect(placeholder="🎵 Kuyruğa eklenecek şarkıyı seç", row=0)
        self._menu.callback = self._chosen
        self.add_item(self._menu)
        self._show(first)

    def _show(self, page: TracksPage) -> None:
        self._be_at(page.number, page.pages)
        place, value = page.number * PAGE + 1, len(self._offered)
        self._menu.options = [
            _option(track, place + index, value + index) for index, track in enumerate(page.tracks)
        ]
        self._offered += page.tracks

    async def _turn(self, step: int, inter: disnake.MessageInteraction) -> None:
        await inter.response.defer()  # loading can take longer than Discord waits
        self._last_use = inter
        page = await self._load(max(0, self._page + step))
        self._show(page)
        await inter.edit_original_response(
            embed=page.embed, view=self, allowed_mentions=NO_MENTIONS
        )

    async def _chosen(self, inter: disnake.MessageInteraction) -> None:
        track = self._offered[int(inter.values[0])]
        # Sent again, the menu has no choice any more, so that the same song can be chosen again.
        await inter.response.edit_message(view=self)
        self._last_use = inter
        await self._choose(inter, track)


def _option(track: Track, place: int, value: int) -> disnake.SelectOption:
    about = [track.artist.strip(), format_time(track.duration) if track.duration else ""]
    return disnake.SelectOption(
        label=clip(f"{place}. {raw_title(track)}", 100),
        value=str(value),
        description=clip(" · ".join(filter(None, about)), 100) or None,
    )
