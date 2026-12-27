"""The player and its songs as the panel gets them, without anything secret."""

from typing import Any

from eca_bot.core.tracks import is_address, public_address, public_key, raw_title
from eca_bot.model import QueueItem, Track
from eca_bot.player.audio import FILTERS
from eca_bot.player.player import Player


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
        "thumbnail": thumbnail if is_address(thumbnail) else "",
        "link": _link(track.url),
        "source": track.source,
    }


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


def _link(address: str) -> str:
    """Empty if it may not be clicked. Also "javascript:..." could be in the details of a song."""
    shown, clickable = public_address(address)
    return shown if clickable and is_address(shown) else ""
