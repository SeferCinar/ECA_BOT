import struct
import sys
import threading

import pytest

from eca_bot.player.audio import FRAME, Deck
from eca_bot.player.mixer import Mixer

SILENCE = bytes(FRAME)


class Tone:
    """Fake deck: frames of one constant level, ending after `frames` of them."""

    def __init__(self, level, frames=None):
        self.frame = struct.pack("<h", level) * (FRAME // 2)
        self.left = frames
        self.closed = 0

    def read(self):
        if self.closed:
            return b""
        if self.left is not None:
            if self.left <= 0:
                return b""
            self.left -= 1
        return self.frame

    def close(self):
        self.closed += 1


class Broken(Tone):
    def read(self):
        raise RuntimeError("deck broke")


class Blocking(Tone):
    """Stays inside read() until released."""

    def __init__(self, level):
        super().__init__(level)
        self.entered = threading.Event()
        self.release = threading.Event()

    def read(self):
        self.entered.set()
        assert self.release.wait(10)
        return super().read()


def level(data):
    samples = struct.unpack(f"<{len(data) // 2}h", data)
    assert len(data) == FRAME and len(set(samples)) == 1
    return samples[0]


def levels(mixer, count):
    return [level(mixer.read()) for _ in range(count)]


def finishes(action):
    """Whether `action` returns, tried on another thread so a deadlock fails the test."""
    thread = threading.Thread(target=action, daemon=True)
    thread.start()
    thread.join(5)
    return not thread.is_alive()


@pytest.fixture
def ended():
    return []


@pytest.fixture
def mixer(ended):
    return Mixer(ended.append)


# --- one deck ---


def test_mixer_silence_without_deck(mixer, ended):
    assert mixer.current is None
    assert mixer.read() == bytes(FRAME)
    assert ended == []


def test_applies_volume(mixer):
    deck = Tone(10000)
    mixer.load(deck)
    assert mixer.read() is deck.frame  # full volume costs nothing
    mixer.volume = 0.5
    assert level(mixer.read()) == 5000
    mixer.volume = 0.0
    assert level(mixer.read()) == 0


@pytest.mark.parametrize(("volume", "expected"), [(1.5, 10000), (-1.0, 0)])
def test_volume_is_limited(mixer, volume, expected):
    mixer.load(Tone(10000))
    mixer.volume = volume
    assert level(mixer.read()) == expected


def test_mixer_reports_end_once(mixer, ended):
    deck = Tone(10000, frames=1)
    mixer.load(deck)
    assert levels(mixer, 1) == [10000]
    assert [mixer.read() for _ in range(5)] == [SILENCE] * 5
    assert ended == [deck]
    assert mixer.current is deck


def test_load_after_the_end_plays_again(mixer, ended):
    first, second = Tone(1, frames=0), Tone(20000, frames=1)
    mixer.load(first)
    mixer.read()
    mixer.load(second, fade=1)  # nothing audible to fade from
    assert levels(mixer, 1) == [20000]
    assert first.closed and mixer.current is second
    mixer.read()
    assert ended == [first, second]


def test_broken_deck_counts_as_ended(mixer, ended, caplog):
    deck = Broken(1)
    mixer.load(deck)
    assert [mixer.read() for _ in range(3)] == [SILENCE] * 3
    assert ended == [deck]
    assert [r.exc_info[0] for r in caplog.records] == [RuntimeError]


def test_failing_end_callback_does_not_reach_the_audio_thread(caplog):
    mixer = Mixer(lambda deck: 1 / 0)
    mixer.load(Tone(1, frames=0))
    assert [mixer.read() for _ in range(3)] == [SILENCE] * 3
    assert [r.exc_info[0] for r in caplog.records] == [ZeroDivisionError]


# --- crossfade ---


def test_crossfade_ramps_from_old_to_new_then_drops_old(mixer, ended):
    old, new = Tone(10000), Tone(20000)
    mixer.load(old)
    mixer.load(new, fade=0.1)  # 5 frames
    assert mixer.current is new

    ramp = levels(mixer, 5)

    assert ramp == sorted(ramp) and 10000 < ramp[0] < ramp[2] < 20000
    assert ramp[2] == pytest.approx(16480, abs=2)  # smoothstep(3/5) = 0.648
    assert ramp[-1] == 20000
    assert old.closed and not new.closed
    assert levels(mixer, 1) == [20000]
    assert ended == []


def test_crossfade_never_clips(mixer):
    """Gains always sum to 1, so two loud songs never exceed full scale."""
    mixer.load(Tone(32000))
    mixer.load(Tone(32000), fade=1)
    assert all(abs(value - 32000) <= 2 for value in levels(mixer, 50))


def test_volume_applies_during_crossfade(mixer):
    mixer.volume = 0.5
    mixer.load(Tone(20000))
    mixer.load(Tone(20000), fade=1)
    assert all(abs(value - 10000) <= 2 for value in levels(mixer, 50))


def test_mixer_fade_out_deck_end_is_not_reported(mixer, ended):
    old, new = Tone(10000, frames=1), Tone(20000)
    mixer.load(old)
    mixer.load(new, fade=1)
    levels(mixer, 60)
    assert ended == []
    assert old.closed


@pytest.mark.parametrize("old", [Tone(10000, frames=1), Broken(10000)])
def test_old_song_ending_early_counts_as_silence(mixer, ended, caplog, old):
    mixer.load(old)
    mixer.load(Tone(20000), fade=0.1)

    ramp = levels(mixer, 5)

    assert ramp[1] < ramp[2] < ramp[3] < ramp[4] == 20000  # the new song keeps rising
    assert ramp[1] < 10000
    assert ended == []
    assert len(caplog.records) == isinstance(old, Broken)  # logged once, not per frame


def test_new_song_ending_during_fade_is_reported_and_old_keeps_fading(mixer, ended):
    new = Tone(20000, frames=0)
    mixer.load(Tone(10000))
    mixer.load(new, fade=0.1)
    ramp = levels(mixer, 6)
    assert ramp == sorted(ramp, reverse=True) and ramp[0] > 0
    assert ramp[-2:] == [0, 0]
    assert ended == [new]


def test_load_without_fade_finishes_a_running_fade(mixer):
    old, current, new = Tone(10000), Tone(20000), Tone(30000)
    mixer.load(old)
    mixer.load(current, fade=1)
    mixer.read()

    mixer.load(new)

    assert old.closed and current.closed
    assert levels(mixer, 1) == [30000]


def test_load_during_fade_fades_from_the_current_deck(mixer):
    oldest, middle, new = Tone(-30000), Tone(10000), Tone(20000)
    mixer.load(oldest)
    mixer.load(middle, fade=1)
    mixer.read()

    mixer.load(new, fade=0.1)

    assert oldest.closed and not middle.closed
    ramp = levels(mixer, 5)
    assert 10000 < ramp[0] < ramp[-1] == 20000
    assert middle.closed


def test_clear_closes_both_decks_quietly(mixer, ended):
    old, new = Tone(1), Tone(2)
    mixer.load(old)
    mixer.load(new, fade=1)
    mixer.clear()
    assert old.closed and new.closed
    assert mixer.current is None
    assert mixer.read() == SILENCE
    assert ended == []


# --- threads ---


def test_lock_is_not_held_while_a_deck_is_read(mixer, ended):
    slow, new = Blocking(10000), Tone(20000)
    mixer.load(slow)
    results = []
    audio_thread = threading.Thread(target=lambda: results.append(mixer.read()), daemon=True)
    audio_thread.start()
    assert slow.entered.wait(5)

    loaded = finishes(lambda: mixer.load(new))
    slow.release.set()
    audio_thread.join(5)

    assert loaded
    assert results == [SILENCE]  # closed while being read
    assert ended == []  # replaced, so its end is nobody's business
    assert levels(mixer, 1) == [20000]


def test_lock_is_not_held_while_reporting_the_end():
    following = Tone(20000)
    mixer = Mixer(lambda deck: mixer.load(following))
    mixer.load(Tone(1, frames=0))
    assert finishes(mixer.read)
    assert levels(mixer, 1) == [20000]


async def test_real_deck_has_its_error_text_when_the_end_is_reported():
    code = (
        "import sys\n"
        f"sys.stdout.buffer.write(b'\\x01' * {FRAME})\n"
        "sys.stderr.write('Connection reset by peer')\n"
        "sys.exit(1)"
    )
    deck = Deck([sys.executable, "-I", "-S", "-c", code])
    reported = threading.Event()
    tails = []

    def on_end(ended_deck):
        tails.append(ended_deck.error_tail)
        reported.set()

    mixer = Mixer(on_end)
    await deck.prime()
    mixer.load(deck)
    assert mixer.read() == b"\x01" * FRAME
    for _ in range(1000):
        mixer.read()
        if reported.wait(0.01):
            break
    mixer.clear()
    assert tails == ["Connection reset by peer"]


def test_reads_are_counted():
    mixer = Mixer(lambda deck: None)
    levels(mixer, 3)
    assert mixer.reads == 3
