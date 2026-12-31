"""The "now playing" card: how it looks and what its buttons do."""

import re
from functools import partial

import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.favorites import Favorites
from eca_bot.core.texts import NOTHING_PLAYING, format_time
from eca_bot.core.tracks import public_address
from eca_bot.discord_ui.channels import require_same_channel
from eca_bot.discord_ui.replies import actor_of, answer, report_error
from eca_bot.discord_ui.text import plain_title, safe, title_of
from eca_bot.model import Track
from eca_bot.player.audio import FILTERS
from eca_bot.player.interfaces import State
from eca_bot.player.player import Player
from eca_bot.player.queue import LOOP_MODES

BAR_WIDTH = 16

_ADDRESS = re.compile(r"https?://[^\s/]+\S*")
_ADDRESS_LIMIT = 2048
_LOOP_LABELS = {"song": "🔂 Döngü: Şarkı", "queue": "🔁 Döngü: Kuyruk"}
_STATUS = {
    State.PREPARING: ("⏳ Hazırlanıyor", disnake.Color.light_grey),
    State.PLAYING: ("▶️ Şimdi çalıyor", disnake.Color.blurple),
    State.PAUSED: ("⏸️ Duraklatıldı", disnake.Color.dark_grey),
    State.RECONNECTING: ("🔌 Yeniden bağlanıyor", disnake.Color.orange),
}


def progress_bar(position: float, duration: int | None) -> str:
    if not duration:
        return f"`{format_time(position)}` 🔴"
    filled = max(0, min(BAR_WIDTH, int(BAR_WIDTH * position / duration)))
    bar = "▰" * filled + "▱" * (BAR_WIDTH - filled)
    return f"`{format_time(position)}` {bar} `{format_time(duration)}`"


def build_embed(player: Player, failure: str | None = None) -> disnake.Embed:
    """The card of `player` as it is now. `failure` tells about the last song that failed."""
    embed = _idle_embed(player) if player.current is None else _song_embed(player)
    if failure:
        embed.add_field("Son hata", failure[:1024], inline=False)
    return embed


def stopped_embed() -> disnake.Embed:
    """The last state of a card when the bot goes away."""
    return disnake.Embed(description="⏹️ Çalma durdu.", color=disnake.Color.dark_grey())


def _idle_embed(player: Player) -> disnake.Embed:
    waiting = len(player.queue.items)
    if waiting:
        text = f"⏹️ Çalma durdu. Kuyrukta {waiting} şarkı bekliyor."
    else:
        text = "⏹️ Çalma bitti. `/play` ile yeni şarkı ekleyebilirsin."
    return disnake.Embed(description=text, color=disnake.Color.dark_grey())


def _song_embed(player: Player) -> disnake.Embed:
    item, state = player.current, player.state
    track, waiting = item.track, player.queue.items
    status, color = _STATUS[state]
    embed = disnake.Embed(
        title=plain_title(track, 256),
        url=_link(track.url),
        description=(
            "Şarkı birazdan başlıyor…"
            if state is State.PREPARING
            else progress_bar(player.position, track.duration)
        ),
        color=color(),
    )
    embed.set_author(name=status)
    # The one of another page can be signed, like the link itself.
    is_youtube = track.key.startswith("yt:")
    if thumbnail := (_address if is_youtube else _link)(track.thumbnail):
        embed.set_thumbnail(url=thumbnail)

    if artist := safe(track.artist, 200):
        embed.add_field("Sanatçı", artist, inline=False)
    embed.add_field("İsteyen", safe(item.requester.name, 100) or "Bilinmiyor")
    embed.add_field("Süre", format_time(track.duration) if track.duration else "Bilinmiyor")
    embed.add_field("Kuyruk", f"{len(waiting)} şarkı" if waiting else "Boş")
    if upcoming := player.queue.upcoming(item):
        embed.add_field("Sıradaki", title_of(upcoming.track), inline=False)

    footer = [f"🔊 %{player.volume}"]
    if player.queue.loop in _LOOP_LABELS:
        footer.append(_LOOP_LABELS[player.queue.loop])
    if player.filter:
        footer.append(f"🎛️ {FILTERS[player.filter][0]}")
    if player.autoplay:
        footer.append("📻 Autoplay")
    embed.set_footer(text=" · ".join(footer))
    return embed


def _link(url: str) -> str | None:
    shown, clickable = public_address(url)
    return _address(shown) if clickable else None


def _address(url: str) -> str | None:
    """Discord refuses the whole message if an address in it is not one."""
    return url if len(url) <= _ADDRESS_LIMIT and _ADDRESS.fullmatch(url) else None


# --- Buttons ---


def next_loop_mode(mode: str) -> str:
    return LOOP_MODES[(LOOP_MODES.index(mode) + 1) % len(LOOP_MODES)]


def card_buttons(player: Player | None = None) -> list[list[disnake.ui.Button]]:
    """The rows of buttons, as they fit to the state of `player`."""
    paused = player is not None and player.state is State.PAUSED
    loop = player.queue.loop if player is not None else "off"
    autoplay = player is not None and player.autoplay
    current = player.current if player is not None else None
    blocked = current is not None and player.is_blocked(current.track.key)
    plain, lit = disnake.ButtonStyle.secondary, disnake.ButtonStyle.primary

    def button(action: str, emoji: str, style: disnake.ButtonStyle = plain) -> disnake.ui.Button:
        # The ids are fixed, so that cards from before a restart still work.
        return disnake.ui.Button(emoji=emoji, style=style, custom_id=f"np:{action}")

    return [
        [
            button("previous", "⏮️"),
            button("pause", "▶️", disnake.ButtonStyle.success) if paused else button("pause", "⏸️"),
            button("skip", "⏭️"),
        ],
        [
            button("shuffle", "🔀"),
            button("loop", "🔂" if loop == "song" else "🔁", plain if loop == "off" else lit),
            button("autoplay", "📻", lit if autoplay else plain),
        ],
        # Everybody sees the same card, so it cannot tell whose favorite the song is.
        [
            button("favorite", "❤️"),
            button("block", "🚫", disnake.ButtonStyle.danger if blocked else plain),
        ],
    ]


class CardView(disnake.ui.View):
    """Reacts to the buttons of all cards. Registered once with the bot; cards are sent with
    card_buttons() only and do not get views of their own."""

    def __init__(self, commands: Commands, favorites: Favorites) -> None:
        super().__init__(timeout=None)
        self._commands = commands
        self._favorites = favorites
        marks = {"favorite": self._toggle_favorite, "block": self._toggle_block}
        for row, buttons in enumerate(card_buttons()):
            for button in buttons:
                button.row = row
                action = button.custom_id.removeprefix("np:")
                button.callback = marks.get(action) or partial(self._pressed, action)
                self.add_item(button)

    async def _pressed(self, action: str, inter: disnake.MessageInteraction) -> None:
        player, actor = self._commands.player(inter.guild_id), actor_of(inter, "card")
        with self._commands.recorded(action, inter.guild_id, actor, only_failure=True):
            if player.current is None:
                raise UserError(NOTHING_PLAYING)
            require_same_channel(inter)
        # Not only afterwards: saving a setting can take longer than Discord waits. Nothing has to
        # be added then, the card itself follows the player.
        await inter.response.defer()
        args = {}
        if action == "pause" and player.state is State.PAUSED:
            action = "resume"
        elif action == "loop":
            args["mode"] = next_loop_mode(player.queue.loop)
        await self._commands.do(inter.guild_id, action, actor, **args)

    async def _toggle_favorite(self, inter: disnake.MessageInteraction) -> None:
        """For whoever pressed it, wherever they are: nobody else notices."""
        actor = actor_of(inter, "card")
        with self._commands.recorded("favorites_add", inter.guild_id, actor, only_failure=True):
            track = self._current_track(inter)
        await inter.response.defer(with_message=True, ephemeral=True)
        added = await self._favorites.toggle(inter.guild_id, inter.author.id, track, actor)
        name = f"**{title_of(track)}**"
        text = (
            f"❤️ {name} favorilerine eklendi." if added else f"💔 {name} favorilerinden çıkarıldı."
        )
        await answer(inter, text)

    async def _toggle_block(self, inter: disnake.MessageInteraction) -> None:
        actor = actor_of(inter, "card")
        with self._commands.recorded("set_blocked", inter.guild_id, actor, only_failure=True):
            track = self._current_track(inter)
            require_same_channel(inter)
        on = not self._commands.player(inter.guild_id).is_blocked(track.key)
        await inter.response.defer(with_message=True, ephemeral=True)
        await self._commands.set_blocked(inter.guild_id, track, on, actor)
        name = f"**{title_of(track)}**"
        if on:
            text = f"🚫 {name} autoplay'de artık çalmayacak. Geri almak için bir daha bas."
        else:
            text = f"📻 {name} autoplay'e geri alındı."
        await answer(inter, text)

    def _current_track(self, inter: disnake.MessageInteraction) -> Track:
        current = self._commands.player(inter.guild_id).current
        if current is None:
            raise UserError(NOTHING_PLAYING)
        return current.track

    async def on_error(
        self, error: Exception, item: disnake.ui.Item, interaction: disnake.MessageInteraction
    ) -> None:
        await report_error(interaction, error)
