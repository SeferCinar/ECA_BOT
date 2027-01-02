"""The player and its songs as the panel gets them, without anything secret."""

from dataclasses import fields, replace
from typing import Any

from eca_bot.core.commands import bare_video
from eca_bot.core.events import Event
from eca_bot.core.plain import plain
from eca_bot.core.recap_text import RecapView
from eca_bot.core.tracks import is_address, public_address, public_key, raw_title
from eca_bot.model import QueueItem, Track
from eca_bot.player.audio import FILTERS
from eca_bot.player.player import Player
from eca_bot.storage.events import Stored
from eca_bot.storage.history import Heard
from eca_bot.storage.playlists import Playlist
from eca_bot.storage.stats import Report
from eca_bot.web.interfaces import VoiceChannel
from eca_bot.youtube import links
from eca_bot.youtube.client import Card

MAX_NUMBER = 2**53 - 1  # JavaScript rounds those above

_TRACK_FIELDS = [field.name for field in fields(Track)]


def track_view(track: Track) -> dict[str, Any]:
    """`key` is for Catalog.find(), and not always that of the track."""
    is_youtube = track.key.startswith("yt:")
    # The one of another page can be signed, like the link itself.
    thumbnail = track.thumbnail if is_youtube else _link(track.thumbnail)
    return {
        "key": public_key(track.key),
        "title": raw_title(track),
        "artist": track.artist,
        "duration": track.duration,
        "thumbnail": thumbnail if is_address(thumbnail) else _cover_of(track),
        "link": _link(track.url),
        "source": track.source,
    }


def _cover_of(track: Track) -> str:
    """The picture of the video, for songs that came without one, as those from v1."""
    video_id = track.key.removeprefix("yt:")
    if video_id == track.key or not links.is_video_id(video_id):
        return ""
    return f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg"  # this size has no black bars


def item_view(item: QueueItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "track": track_view(item.track),
        "requester": item.requester.name,
        "autoplay": item.autoplay,
    }


def player_view(player: Player) -> dict[str, Any]:
    """All but the waiting songs, of which it only has the number."""
    current = player.current
    return {
        "state": player.state.value,
        "current": item_view(current) if current is not None else None,
        "position": round(player.position, 2),
        # How many seconds of the song pass in one second.
        "rate": FILTERS[player.filter][2] if player.filter else 1.0,
        "volume": player.volume,
        "loop": player.queue.loop,
        "filter": player.filter,
        "crossfade": player.crossfade,
        "normalize": player.normalize,
        "autoplay": player.autoplay,
        "connected": player.output is not None,
        "waiting": len(player.queue.items),
    }


def playlist_view(playlist: Playlist) -> dict[str, Any]:
    return {
        "name": playlist.name,
        "kind": playlist.kind,
        "link": playlist.ref,
        "count": playlist.count,
    }


def card_view(card: Card) -> dict[str, Any]:
    secure = is_address(card.thumbnail) and card.thumbnail.startswith("https://")
    thumbnail = card.thumbnail if secure else ""
    track = card.track
    return {
        "kind": card.kind,
        "ref": card.ref,
        "title": card.title,
        "subtitle": card.subtitle,
        "thumbnail": thumbnail,
        "track": track_view(track) | {"thumbnail": thumbnail} if track is not None else None,
    }


def heard_view(heard: Heard) -> dict[str, Any]:
    return {
        "track": track_view(heard.track),
        "requester": heard.requester_name,
        "ended_at": heard.ended_at,
        "times": heard.times,
    }


def report_view(report: Report) -> dict[str, Any]:
    """Of people it only tells the names."""
    summary = report.summary
    return {
        "plays": summary.plays,
        "listened": summary.listened,
        "autoplay": summary.autoplay,
        "busiest_hour": summary.busiest_hour,
        "songs": _counted(summary.songs),
        "skipped": _counted(summary.skipped),
        "artists": [{"name": name, "count": count} for name, count in summary.artists],
        "people": [{"name": name, "count": count} for _, name, count in summary.requesters],
        "heatmap": report.heatmap,
        "timeline": [{"start": start, "seconds": seconds} for start, seconds in report.timeline],
        "unit": report.unit,
    }


def _counted(songs: list[tuple[Track, int]]) -> list[dict[str, Any]]:
    return [{"track": track_view(track), "count": count} for track, count in songs]


def recap_view(recap: RecapView) -> dict[str, Any]:
    return {
        "title": recap.title,
        "intro": recap.intro,
        "sections": [{"title": title, "lines": lines} for title, lines in recap.sections],
    }


def voice_view(channels: list[VoiceChannel]) -> dict[str, Any]:
    here = next((channel for channel in channels if channel.here), None)
    return {
        "channel": {"id": str(here.id), "name": here.name} if here is not None else None,
        "channels": [
            {
                "id": str(channel.id),
                "name": channel.name,
                "people": channel.people,
                "here": channel.here,
            }
            for channel in channels
        ],
    }


def event_view(event: Event) -> dict[str, Any]:
    """The same for one that just happened and for a stored one."""
    data = event.data
    songs = {
        name: track_view(track)
        for name, value in data.items()
        if (track := _track_in(value)) is not None
    }
    others = plain({name: value for name, value in data.items() if name not in songs})
    if event.kind == "playlist_changed":
        # By these the panel finds the list, and it shows them to the same people anyway.
        others |= {name: data[name] for name in ("playlist", "old_name") if name in data}
    return {
        "ts": event.ts,
        "level": event.level,
        "kind": event.kind,
        "op": event.op,
        "message": plain(event.message),
        "data": songs | {name: _with_id_as_text(name, value) for name, value in others.items()},
    }


def stored_view(stored: Stored) -> dict[str, Any]:
    return {"id": stored.id, **event_view(stored.event)}


def _track_in(value: Any) -> Track | None:
    """The song that this field of an event is, if it is one."""
    if isinstance(value, Track):
        return value
    if not isinstance(value, dict) or not {"key", "title", "url"} <= value.keys():
        return None
    known = {name: value[name] for name in _TRACK_FIELDS if value.get(name) is not None}
    track = Track(**{"key": "", "title": ""} | known)
    if not track.key.startswith("yt:"):
        return track
    # The Recorder also cuts off the query of this address, which is nothing without it.
    link = bare_video(track.key.removeprefix("yt:")).url
    return replace(track, url=link, title=link if track.title == track.url else track.title)


def _with_id_as_text(name: str, value: Any) -> Any:
    """Ids of Discord are also in the values of settings, where only their size tells."""
    if not isinstance(value, int) or isinstance(value, bool):
        return value
    return str(value) if name.endswith("_id") or value > MAX_NUMBER else value


def _link(address: str) -> str:
    """Empty if it may not be clicked. Also "javascript:..." could be in the details of a song."""
    shown, clickable = public_address(address)
    return shown if clickable and is_address(shown) else ""
