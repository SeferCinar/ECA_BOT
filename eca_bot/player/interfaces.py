"""What the player shows to others and what it needs from them."""

from enum import StrEnum
from typing import Protocol

from eca_bot.model import Priority, Stream, Track
from eca_bot.player.mixer import Mixer


class State(StrEnum):
    IDLE = "idle"
    PREPARING = "preparing"
    PLAYING = "playing"
    PAUSED = "paused"
    RECONNECTING = "reconnecting"


class Output(Protocol):
    """Where the sound goes: a voice connection.

    If start(), pause() or resume() raises, the player takes the connection for lost. It does
    the same when `alive` is False or `connected` stays False for too long.
    """

    connected: bool  # sound can flow right now
    alive: bool  # False: it will not come back, for example after a kick

    def start(self, mixer: Mixer) -> None: ...
    def stop(self) -> None: ...
    def pause(self) -> None: ...
    def resume(self) -> None: ...
    async def close(self) -> None: ...


class Resolver(Protocol):
    async def resolve(self, track: Track, priority: Priority, op: str | None) -> Stream: ...
    def hurry(self, track: Track) -> None:
        """If a resolve() for this song is going on, it has priority NOW from here on."""

    async def related(self, video_id: str, limit: int, priority: Priority) -> list[Track]: ...
    def hurry_related(self, video_id: str) -> None:
        """If a related() for this video is going on, it has priority USER from here on."""
