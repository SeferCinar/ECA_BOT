"""What replies show: embeds and texts, all within the limits of Discord."""

from collections.abc import Callable, Iterable
from typing import Any

import disnake
from disnake.ext import commands as ext

from eca_bot.core.commands import Added
from eca_bot.core.events import Event
from eca_bot.core.settings import SETTINGS
from eca_bot.core.texts import format_time
from eca_bot.discord_ui.text import plain_title, safe, title_of
from eca_bot.model import Track
from eca_bot.player.audio import FILTERS
from eca_bot.player.player import Player
from eca_bot.storage.history import Heard

RESULTS = 5
PAGE = 10

_LEVEL_SIGNS = {"debug": "⚪", "info": "🟢", "warning": "🟡", "error": "🔴"}
_LOOP_NAMES = {"off": "kapalı", "song": "şarkı", "queue": "kuyruk"}
_LAST_CHANNEL = "son komutun yazıldığı kanal"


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
        lines += [
            f"🎵 **Şimdi çalıyor:** {_line(player.current.track, player.current.requester.name)}",
            "",
        ]
    start = page * PAGE
    for number, item in enumerate(items[start : start + PAGE], start + 1):
        lines.append(f"**{number}.** {_line(item.track, item.requester.name)}")
    embed = disnake.Embed(
        title="📋 Kuyruk",
        description="\n".join(lines) if items else "\n".join([*lines, "📭 Kuyruk boş!"]),
        color=disnake.Color.blurple(),
    )
    if items:
        embed.set_footer(text=f"Sayfa {page + 1}/{page_count(player)} · {len(items)} şarkı")
    return embed


def history_embed(songs: list[Heard], query: str, number: int, pages: int) -> disnake.Embed:
    """Page `number`, from 0, of the songs played so far, or of those that match `query`."""
    lines = []
    for place, heard in enumerate(songs, number * PAGE + 1):
        line = f"**{place}.** {_line(heard.track, heard.requester_name)}"
        line += f" · <t:{int(heard.ended_at)}:R>"
        lines.append(f"{line} · {heard.times} kez" if heard.times > 1 else line)
    embed = disnake.Embed(
        title=f"📜 Geçmiş: {safe(query, 200)}" if query else "📜 Geçmiş",
        description="\n".join(lines),
        color=disnake.Color.blurple(),
    )
    embed.set_footer(text=f"Sayfa {number + 1}/{pages} · Menüden seçilen şarkı kuyruğa eklenir")
    return embed


def _line(track: Track, requester_name: str) -> str:
    title = title_of(track, 100, address_limit=200)
    return f"{title} · {_length(track)} · {safe(requester_name, 40) or 'Bilinmiyor'}"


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


def _switch(on: bool) -> str:
    return "açık" if on else "kapalı"


def _channel(empty: str) -> Callable[[int | None], str]:
    return lambda channel_id: empty if channel_id is None else f"<#{channel_id}>"


# What each setting is called and how its value reads.
_SETTING_LINES: dict[str, tuple[str, Callable[[Any], str]]] = {
    "volume": ("Ses seviyesi", lambda level: f"%{level}"),
    "crossfade": ("Şarkı geçişi", lambda seconds: f"{seconds} sn" if seconds else "kapalı"),
    "normalize": ("Ses eşitleme", _switch),
    "autoplay": ("Autoplay", _switch),
    "loop": ("Döngü", _LOOP_NAMES.get),
    "filter": ("Filtre", lambda name: FILTERS[name][0] if name else "kapalı"),
    "leave_after": (
        "Boş kanaldan ayrılma",
        lambda minutes: f"{minutes} dakika sonra" if minutes else "hiç",
    ),
    "leave_channel": ("Ayrılma mesajının kanalı", _channel("yok, mesaj yazılmaz")),
    "leave_message": ("Ayrılma mesajı", lambda text: safe(text, 1000)),
    "card_channel": ("Kartın kanalı", _channel(_LAST_CHANNEL)),
    "alert_channel": ("Uyarı kanalı", _channel(_LAST_CHANNEL)),
    "alert_user": (
        "Uyarıda etiketlenen",
        lambda user_id: "kimse" if user_id is None else f"<@{user_id}>",
    ),
    "timezone": ("Saat dilimi", lambda name: f"`{name}`"),
}


_YOUTUBE_PROBLEMS = {
    "cookies": "🍪 çerezler geçersiz",
    "bot_check": "🤖 bot doğrulaması istiyor",
    "blocked": "🚫 istekleri engelliyor",
}


def settings_embed(
    values: dict[str, Any], problem: str | None, since: float | None
) -> disnake.Embed:
    """`values` has all of SETTINGS. `problem` is that with YouTube."""
    lines = []
    for key, setting in SETTINGS.items():
        label, show = _SETTING_LINES[key]
        default = " (varsayılan)" if values[key] == setting.default else ""
        lines.append(f"**{label}:** {show(values[key])}{default}")
    youtube = "bilinen bir sorun yok"
    if problem is not None:
        youtube = f"{_YOUTUBE_PROBLEMS[problem]} (<t:{int(since)}:R>)"
    lines.append(f"**YouTube:** {youtube}")
    return disnake.Embed(
        title="⚙️ Ayarlar", description="\n".join(lines), color=disnake.Color.blurple()
    )


def help_embed(slash_commands: Iterable[ext.InvokableSlashCommand]) -> disnake.Embed:
    usable = []
    for command in slash_commands:  # one with sub commands cannot be used itself
        usable += command.children.values() or [command]
    return disnake.Embed(
        title="🎵 Komutlar",
        description="\n".join(map(_help_line, usable)),
        color=disnake.Color.blue(),
    )


def _help_line(command: ext.InvokableSlashCommand | ext.SubCommand) -> str:
    options = "".join(
        f" {option.name}:" if option.required else f" [{option.name}:]"
        for option in command.body.options
    )
    return f"`/{command.qualified_name}{options}` - {command.description}"
