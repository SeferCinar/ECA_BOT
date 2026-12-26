from collections.abc import Callable
from dataclasses import dataclass

from eca_bot.player.mixer import Mixer


@dataclass(frozen=True, slots=True)
class _Seen:
    deck: object
    position: float
    reads: int
    time: float


class Watch:
    """Measures how long no sound has got through. What follows from it, the player decides."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._outage_since: float | None = None
        self._seen: _Seen | None = None  # when the audio last moved

    def reset(self) -> None:
        """There is another output now, or none."""
        self._outage_since = self._seen = None

    def outage(self) -> float | None:
        """The connection is down: since how many seconds? None if that is new."""
        self._seen = None  # an outage is not a stall
        if self._outage_since is None:
            self._outage_since = self._clock()
            return None
        return self._clock() - self._outage_since

    def outage_over(self) -> bool:
        """The connection is up. Was it down?"""
        was_down, self._outage_since = self._outage_since is not None, None
        return was_down

    def silent(self) -> None:
        """Nothing should be heard now."""
        self._seen = None

    def stall(self, mixer: Mixer) -> tuple[float, bool]:
        """Seconds since the current deck last moved, and whether the mixer was read since."""
        now, deck, seen = self._clock(), mixer.current, self._seen
        if seen is None or seen.deck is not deck or seen.position != deck.position:
            self._seen = _Seen(deck, deck.position, mixer.reads, now)
            return 0.0, True
        return now - seen.time, mixer.reads != seen.reads
