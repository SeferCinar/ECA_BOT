"""What replies show: embeds and texts, all within the limits of Discord."""

from collections.abc import Iterable

import disnake
from disnake.ext import commands as ext

from eca_bot.core.commands import Added
from eca_bot.core.events import Event
from eca_bot.core.texts import format_time
from eca_bot.discord_ui.text import plain_title, safe, title_of
from eca_bot.model import QueueItem, Track
from eca_bot.player.player import Player

RESULTS = 5
PAGE = 10

_LEVEL_SIGNS = {"debug": "⚪", "info": "🟢", "warning": "🟡", "error": "🔴"}


def added_text(added: Added) -> str:
    if added.title is not None:
        name = safe(added.title, 200) or "Liste"
        text = f"✅ **{name}** listesinden {len(added.items)} şarkı kuyruğa eklendi!"
    else:
        title = title_of(added.items[0].track)
        if added.position:
            text = f"✅ **{title}** kuyruğa eklendi! (Sıra: {added.position})"
        else:
            text = f"🎵 **{title}** birazdan çalıyor!"
    if added.paused:
        text += "\n⏸️ Müzik duraklatılmış, `/resume` ile devam edebilirsin."
    if not added.connected:
        text += "\n🔌 Ses kanalında değilim, `/join` yazınca çalmaya başlar."
    return text


def search_embed(tracks: list[Track]) -> disnake.Embed:
    embed = disnake.Embed(
        title="🔍 Arama Sonuçları",
        description="Aşağıdaki butonlardan birini seç:",
        color=disnake.Color.blue(),
    )
    for number, track in enumerate(tracks[:RESULTS], 1):
        name = f"{number}. {plain_title(track, 200)}"
        artist = safe(track.artist, 100)
        value = f"{artist} · ⏱️ {_length(track)}" if artist else f"⏱️ {_length(track)}"
        embed.add_field(name, value, inline=False)
    embed.set_footer(text="Butonlar 60 saniye sonra kaldırılır")
    return embed


def page_count(player: Player) -> int:
    return max(1, -(-len(player.queue.items) // PAGE))


def queue_embed(player: Player, page: int = 0) -> disnake.Embed:
    items, lines = player.queue.items, []
    if player.current is not None:
        lines += [f"🎵 **Şimdi çalıyor:** {_line(player.current)}", ""]
    start = page * PAGE
    for number, item in enumerate(items[start : start + PAGE], start + 1):
        lines.append(f"**{number}.** {_line(item)}")
    embed = disnake.Embed(
        title="📋 Kuyruk",
        description="\n".join(lines) if items else "\n".join([*lines, "📭 Kuyruk boş!"]),
        color=disnake.Color.blurple(),
    )
    if items:
        embed.set_footer(text=f"Sayfa {page + 1}/{page_count(player)} · {len(items)} şarkı")
    return embed


def _line(item: QueueItem) -> str:
    title = title_of(item.track, 100, address_limit=200)
    return f"{title} · {_length(item.track)} · {safe(item.requester.name, 40)}"


def _length(track: Track) -> str:
    return f"`{format_time(track.duration)}`" if track.duration else "`?`"


def logs_embed(events: list[Event]) -> disnake.Embed:
    lines = [
        f"<t:{int(event.ts)}:T> {_LEVEL_SIGNS[event.level]} {safe(event.message, 220)}"
        for event in events
    ]
    return disnake.Embed(
        title="📜 Son olaylar",
        description="\n".join(lines) or "Henüz bir olay yok.",
        color=disnake.Color.blurple(),
    )


def help_embed(slash_commands: Iterable[ext.InvokableSlashCommand]) -> disnake.Embed:
    return disnake.Embed(
        title="🎵 Komutlar",
        description="\n".join(map(_help_line, slash_commands)),
        color=disnake.Color.blue(),
    )


def _help_line(command: ext.InvokableSlashCommand) -> str:
    options = "".join(
        f" {option.name}:" if option.required else f" [{option.name}:]"
        for option in command.options
    )
    return f"`/{command.name}{options}` - {command.description}"
