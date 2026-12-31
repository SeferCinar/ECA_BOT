"""What the recap of a week or a month says, in plain text: who shows it escapes it."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from eca_bot.core.texts import MONTHS, hours_and_minutes
from eca_bot.core.tracks import raw_title
from eca_bot.model import Track
from eca_bot.storage.stats import Report, Summary, Titles

type Kind = Literal["weekly", "monthly"]

SONGS, ARTISTS = 5, 3  # at most
MIN_BEFORE = 10  # songs in the period before, to compare with it
MIN_CHANGE = 0.1


@dataclass(frozen=True, slots=True)
class RecapView:
    title: str
    intro: str
    sections: tuple[tuple[str, tuple[str, ...]], ...]  # the heading and its lines, at least one


def recap_view(
    kind: Kind, report: Report, before: Summary, since: float, until: float, tz: str
) -> RecapView | None:
    """`before` is about the period before this one. None: no song was played in this one."""
    summary = report.summary
    if not summary.plays:
        return None
    songs = (f"{_named(track)}, {count} kez" for track, count in summary.songs[:SONGS])
    artists = (f"{artist}, {count} şarkı" for artist, count in summary.artists[:ARTISTS])
    more = []
    if summary.busiest_hour is not None:
        more.append(f"⏰ En yoğun saat: {summary.busiest_hour:02}:00")
    if summary.autoplay:
        more.append(f"📻 Autoplay'in payı: %{round(100 * summary.autoplay / summary.plays)}")
    sections = (
        ("🔥 En çok çalınanlar", _numbered(songs)),
        ("🎤 En çok çalınan sanatçılar", _numbered(artists)),
        ("🏆 Unvanlar", tuple(_titles(report.titles, kind))),
        ("✨ Ayrıca", tuple(more)),
    )
    listened = hours_and_minutes(summary.listened)
    intro = f"{summary.plays} şarkı, {listened} müzik.{_compared(kind, summary, before)}"
    return RecapView(
        _title(kind, since, until, tz), intro, tuple(section for section in sections if section[1])
    )


def _title(kind: Kind, since: float, until: float, tz: str) -> str:
    zone = ZoneInfo(tz)
    first, last = (datetime.fromtimestamp(moment, zone) for moment in (since, until))
    month = MONTHS[first.month - 1]
    if kind == "monthly":
        return f"🗓️ {month} ayının özeti"
    if first.month == last.month:
        return f"📅 Haftanın özeti ({first.day}–{last.day} {month})"
    return f"📅 Haftanın özeti ({first.day} {month} – {last.day} {MONTHS[last.month - 1]})"


def _compared(kind: Kind, summary: Summary, before: Summary) -> str:
    if before.plays < MIN_BEFORE:
        return ""
    change = (summary.plays - before.plays) / before.plays
    if abs(change) < MIN_CHANGE:
        return ""
    than = "Geçen haftadan" if kind == "weekly" else "Geçen aydan"
    return f" {than} %{round(100 * abs(change))} {'fazla' if change > 0 else 'az'}."


def _titles(titles: Titles, kind: Kind) -> Iterable[str]:
    if dj := titles.dj:
        whose = "Haftanın" if kind == "weekly" else "Ayın"
        yield f"🎧 {whose} DJ'i: {dj.name}, {dj.count} şarkı açtı"
    if owl := titles.night_owl:
        yield f"🦉 Gece Kuşu: {owl.name}, gece yarısından sonra {owl.count} şarkı"
    if titles.skipped:
        track, count = titles.skipped
        yield f"⏭️ En Çok Geçilen Şarkı: {raw_title(track)}, {count} kez"
    if impatient := titles.impatient:
        yield f"😤 Sabırsız: {impatient.name}, {impatient.count} şarkıyı geçti"
    if explorer := titles.explorer:
        yield f"🧭 Kaşif: {explorer.name}, {explorer.count} farklı şarkı"
    if titles.obsession:
        person, track = titles.obsession
        yield f'🔁 Takıntı: {person.name}, "{raw_title(track)}" şarkısını {person.count} kez açtı'


def _named(track: Track) -> str:
    artist = track.artist.strip()
    return f"{raw_title(track)} · {artist}" if artist else raw_title(track)


def _numbered(lines: Iterable[str]) -> tuple[str, ...]:
    return tuple(f"{number}. {line}" for number, line in enumerate(lines, 1))
