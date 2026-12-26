import logging
import threading
from collections.abc import Callable

import audioop

from eca_bot.player.audio import FRAME, Deck

logger = logging.getLogger(__name__)

FRAMES_PER_SECOND = 50
SILENCE = bytes(FRAME)


def _smoothstep(t: float) -> float:
    """Smooth 0..1 curve, so a fade neither starts nor stops abruptly."""
    return t * t * (3 - 2 * t)


def _read(deck: Deck) -> bytes:
    """A deck that breaks counts as ended; the audio thread must survive it."""
    try:
        return deck.read()
    except Exception:
        logger.exception("reading a deck failed")
        return b""


class Mixer:
    """Endless PCM source: plays the current deck and crossfades when the next one is loaded.

    read() belongs to the audio thread, everything else to the event loop. The mixer owns the
    decks it is given and closes them. A deck that ended stays `current` until the next load().
    """

    def __init__(self, on_end: Callable[[Deck], None]) -> None:
        """`on_end` gets each current deck that ends, on the audio thread.

        It can arrive after that deck was already replaced, so the receiver must compare the
        deck it gets with `current`.
        """
        self.volume = 1.0
        self.reads = 0  # calls of read(), to tell whether anybody is listening
        self.current: Deck | None = None
        self._on_end = on_end
        self._ended = False  # `current` is over and was reported
        self._outgoing: Deck | None = None
        self._step = 0
        self._steps = 0
        # Guards the fields above. Never held while a deck is read or on_end runs.
        self._lock = threading.Lock()

    def load(self, deck: Deck, fade: float = 0.0) -> None:
        """Play `deck`, fading over `fade` seconds if something is playing."""
        with self._lock:
            replaced = [self._outgoing]
            if self.current is not None and not self._ended and fade > 0:
                self._outgoing = self.current
                self._steps = max(1, int(fade * FRAMES_PER_SECOND))
            else:
                replaced.append(self.current)
                self._outgoing = None
                self._steps = 0
            self._step = 0
            self.current = deck
            self._ended = False
        self._close(*replaced)

    def clear(self) -> None:
        with self._lock:
            replaced = (self.current, self._outgoing)
            self.current = self._outgoing = None
            self._step = self._steps = 0
            self._ended = False
        self._close(*replaced)

    def read(self) -> bytes:
        """The next 20 ms. Always a full frame, so Discord never thinks playback is over."""
        self.reads += 1
        with self._lock:
            current = None if self._ended else self.current
            outgoing = self._outgoing
            gain = 1.0
            faded = None
            if self._step < self._steps:
                self._step += 1
                gain = _smoothstep(self._step / self._steps)
                if self._step == self._steps:
                    faded, outgoing, self._outgoing = outgoing, None, None
        self._close(faded)

        incoming = _read(current) if current is not None else b""
        if current is not None and not incoming:
            self._report_end(current)
        fading = _read(outgoing) if outgoing is not None else b""
        if outgoing is not None and not fading:
            self._drop_outgoing(outgoing)

        # The gains add up to at most 1, so the mix cannot clip.
        volume = min(max(self.volume, 0.0), 1.0)
        mix = self._scaled(incoming, gain * volume)
        if fading:
            mix = audioop.add(mix, self._scaled(fading, (1.0 - gain) * volume), 2)
        return mix

    @staticmethod
    def _scaled(frame: bytes, gain: float) -> bytes:
        if not frame:
            return SILENCE
        return frame if gain == 1.0 else audioop.mul(frame, 2, gain)

    def _report_end(self, deck: Deck) -> None:
        with self._lock:
            if self.current is not deck or self._ended:
                return  # replaced while it was being read
            self._ended = True
        try:
            self._on_end(deck)
        except Exception:
            logger.exception("on_end callback failed")

    def _drop_outgoing(self, deck: Deck) -> None:
        with self._lock:
            if self._outgoing is not deck:
                return  # whoever replaced it also closes it
            self._outgoing = None
        self._close(deck)

    @staticmethod
    def _close(*decks: Deck | None) -> None:
        for deck in decks:
            if deck is None:
                continue
            try:
                deck.close()
            except Exception:
                logger.exception("closing a deck failed")
