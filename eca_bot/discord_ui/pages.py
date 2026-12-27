"""What replies show: embeds and texts, all within the limits of Discord."""

import re
from collections.abc import Callable, Iterable
from typing import Any

import disnake
from disnake.ext import commands as ext

from eca_bot.core.commands import Added
from eca_bot.core.events import Event
from eca_bot.core.playlists import LIMIT, Imported, Played
from eca_bot.core.settings import GUILD_SETTINGS
from eca_bot.core.texts import format_time
from eca_bot.core.tracks import public_address
from eca_bot.discord_ui.text import plain_title, safe, title_of
from eca_bot.model import Track
from eca_bot.player.audio import FILTERS
from eca_bot.player.player import Player
from eca_bot.storage.history import Heard
from eca_bot.storage.playlists import Playlist
from eca_bot.storage.stats import Summary

RESULTS = 5
PAGE = 10
LISTS = 25

_LEVEL_SIGNS = {"debug": "⚪", "info": "🟢", "warning": "🟡", "error": "🔴"}
_LOOP_NAMES = {"off": "kapalı", "song": "şarkı", "queue": "kuyruk"}
_LAST_CHANNEL = "son komutun yazıldığı kanal"
_MEDALS = ("🥇", "🥈", "🥉", "4.", "5.")
# An address that can stand in a markdown link, and is short enough for five of them in a field.
_LINKABLE = re.compile(r"(?=.{1,100}$)https?://[^\s()<>]+")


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


def played_text(played: Played) -> str:
    """added_text() for a playlist, with what was left out of it."""
    text = added_text(played.added)
    if played.missing:
        text += f"\n📁 {played.missing} şarkının dosyası artık kütüphanede yok, atlandı."
    if played.cut:
        text += f"\n✂️ Liste daha uzun, yalnızca ilk {LIMIT} şarkısı alındı."
    return text


def imported_text(imported: Imported) -> str:
    text = f"📥 **{safe(imported.name, 200)}** listesine {imported.count} şarkı aktarıldı!"
    if imported.repeated:
        text += f"\n🔁 {imported.repeated} şarkı zaten listede olduğu için atlandı."
    if imported.cut:
        text += f"\n✂️ Bir listede en fazla {LIMIT} şarkı olabilir, gerisi alınmadı."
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


def playlist_embed(
    playlist: Playlist, tracks: list[Track], cut: bool, number: int, pages: int
) -> disnake.Embed:
    """Page `number`, from 0, of its songs. `tracks` are all of them, or with `cut` the first."""
    start = number * PAGE
    lines = [
        f"**{place}.** {_song(track)}"
        for place, track in enumerate(tracks[start : start + PAGE], start + 1)
    ]
    if cut:
        lines = [f"✂️ Liste daha uzun, bunlar ilk {len(tracks)} şarkısı.", "", *lines]
    if playlist.kind == "linked":
        lines = [f"🔗 <{playlist.ref}>", "", *lines]
    embed = disnake.Embed(
        title=f"📃 {safe(playlist.name, 200)}",
        description="\n".join(lines),
        color=disnake.Color.blurple(),
    )
    count = f"ilk {len(tracks)} şarkı" if cut else f"{len(tracks)} şarkı"
    embed.set_footer(
        text=f"Sayfa {number + 1}/{pages} · {count} · Menüden seçilen şarkı kuyruğa eklenir"
    )
    return embed


def playlists_embed(playlists: list[Playlist]) -> disnake.Embed:
    lines = []
    for playlist in playlists[:LISTS]:
        about = "🔗 bağlı liste" if playlist.kind == "linked" else f"{playlist.count} şarkı"
        lines.append(f"**{safe(playlist.name, 120)}** · {about}")
    if (more := len(playlists) - LISTS) > 0:
        lines.append(f"… ve {more} liste daha. Adını yazmaya başlayınca önerilerde çıkar.")
    return disnake.Embed(
        title="📃 Listeler", description="\n".join(lines), color=disnake.Color.blurple()
    )


def stats_embed(summary: Summary, title: str) -> disnake.Embed:
    if not summary.plays:
        return disnake.Embed(
            title=title,
            description="Bu dönemde hiç şarkı çalınmadı. 🤫",
            color=disnake.Color.dark_grey(),
        )
    embed = disnake.Embed(
        title=title,
        description=(
            f"🎵 **{summary.plays}** şarkı · 🎧 **{_listened(summary.listened)}** dinleme"
        ),
        color=disnake.Color.blurple(),
    )
    extras = []
    if summary.busiest_hour is not None:
        extras.append(f"⏰ En yoğun saat: **{summary.busiest_hour:02}:00**")
    if summary.autoplay:
        extras.append(f"📻 Autoplay **{summary.autoplay}** şarkı seçti")
    for name, lines in (
        (
            "🔥 En çok çalınanlar",
            _ranking(f"{_linked_title(track)} — {count}×" for track, count in summary.songs),
        ),
        (
            "🎤 En çok çalınan sanatçılar",
            _ranking(f"{safe(artist, 80)} — {count} şarkı" for artist, count in summary.artists),
        ),
        (
            "🙋 En çok şarkı açanlar",
            _ranking(
                f"{safe(person, 40) or 'Bilinmiyor'} — {count} şarkı"
                for _, person, count in summary.requesters
            ),
        ),
        (
            "⏭️ En çok geçilenler",
            [f"• {title_of(track, 80, 150)} — {count} kez" for track, count in summary.skipped],
        ),
        ("✨ Ayrıca", extras),
    ):
        if lines:
            embed.add_field(name, "\n".join(lines), inline=False)
    return embed


def _ranking(lines: Iterable[str]) -> list[str]:
    return [f"{medal} {line}" for medal, line in zip(_MEDALS, lines, strict=False)]


def _linked_title(track: Track) -> str:
    address, clickable = public_address(track.url)
    # Discord does not make a link of a text that has an address in it.
    if clickable and _LINKABLE.fullmatch(address) and "://" not in track.title:
        return f"[{plain_title(track, 80)}]({address})"
    return title_of(track, 80, 150)


def _listened(seconds: float) -> str:
    """3725 -> "1 sa 2 dk"."""
    hours, minutes = divmod(int(seconds) // 60, 60)
    return f"{hours} sa {minutes} dk" if hours else f"{minutes} dk"


def _line(track: Track, requester_name: str) -> str:
    return f"{_song(track)} · {safe(requester_name, 40) or 'Bilinmiyor'}"


def _song(track: Track) -> str:
    return f"{title_of(track, 100, address_limit=200)} · {_length(track)}"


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
    """`values` has all of GUILD_SETTINGS. `problem` is that with YouTube."""
    lines = []
    for key, setting in GUILD_SETTINGS.items():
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
