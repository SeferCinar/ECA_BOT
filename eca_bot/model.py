from dataclasses import dataclass, field
from enum import IntEnum
from uuid import uuid4


@dataclass(frozen=True, slots=True)
class Track:
    key: str  # "yt:<id>", "url:<address>" or "file:<name>"
    title: str
    artist: str = ""
    duration: int | None = None
    url: str = ""
    thumbnail: str = ""
    source: str = "youtube"


@dataclass(frozen=True, slots=True)
class Requester:
    id: int  # autoplay uses Requester(0, "Autoplay")
    name: str


@dataclass(frozen=True, slots=True)
class Actor:
    requester: Requester
    via: str  # "discord" | "card" | "web" | "system"


@dataclass(frozen=True, slots=True)
class Stream:
    url: str = field(repr=False)  # signed address, must never reach logs; or a path
    headers: dict[str, str] = field(repr=False)  # may carry cookies
    track: Track
    expires_at: float | None


# eq=False: the same track can be queued twice, so two entries are never "equal".
@dataclass(eq=False, slots=True)
class QueueItem:
    track: Track
    requester: Requester
    autoplay: bool = False
    id: str = field(default_factory=lambda: uuid4().hex)
    stream: Stream | None = None  # already resolved address, kept for later
    resume_at: float = 0.0  # seconds into the song; counts once, when it becomes current


class Priority(IntEnum):
    """Order of YouTube jobs; lower runs first."""

    NOW = 0
    USER = 1
    PREFETCH = 2
    BROWSE = 3  # somebody waits, but no song does
    BACKGROUND = 4


@dataclass(frozen=True, slots=True)
class Job:
    """A YouTube job that is currently running."""

    name: str
    started: float
    op: str | None
