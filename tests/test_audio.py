import asyncio
import sys
import time

import pytest

from eca_bot.model import Stream, Track
from eca_bot.player import audio
from eca_bot.player.audio import (
    BUFFER_FRAMES,
    FILTERS,
    FRAME,
    NORMALIZE,
    Deck,
    DeckError,
    ffmpeg_args,
    open_deck,
)

SILENCE = bytes(FRAME)
TONE = b"\x01" * FRAME
HANG = "import time; time.sleep(60)"


def fake_ffmpeg(code):
    """Arguments of a Python process standing in for FFmpeg."""
    prelude = "import os, sys\nout, err = sys.stdout.buffer, sys.stderr\n"
    return [sys.executable, "-I", "-S", "-c", prelude + code]


def frames(count):
    return f"out.write(b'\\x01' * {FRAME} * {count}); out.flush()\n"


def wait_until(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.005)


def is_gone(deck):
    """The process was reaped and neither thread is left."""
    return deck._process.returncode is not None and not (
        deck._reader.is_alive() or deck._error_reader.is_alive()
    )


@pytest.fixture
def start_deck():
    decks = []

    def start(code, **options):
        decks.append(Deck(fake_ffmpeg(code), **options))
        return decks[-1]

    yield start
    for deck in decks:
        deck.close()
    for deck in decks:
        wait_until(lambda deck=deck: is_gone(deck))


# --- Deck: reading ---


async def test_prime_returns_first_frame_and_counts_position(start_deck):
    plain = start_deck(frames(100))
    await plain.prime()
    assert plain.position == 0

    deck = start_deck(frames(100), start=10, speed=1.25)
    await deck.prime()
    wait_until(lambda: len(deck._frames) >= 50)
    assert deck.position == 10
    assert all(deck.read() == TONE for _ in range(50))
    assert deck.position == 11.25
    assert deck.heard == 1.0


async def test_end_comes_after_the_buffer_and_pads_the_last_frame(start_deck):
    deck = start_deck(frames(3) + "out.write(b'\\x01' * 10)")
    await deck.prime()
    wait_until(lambda: is_gone(deck))

    assert [deck.read() for _ in range(3)] == [TONE] * 3
    assert deck.read() == b"\x01" * 10 + bytes(FRAME - 10)
    assert deck.position == pytest.approx(0.08)
    assert (deck.read(), deck.read()) == (b"", b"")
    assert deck.position == pytest.approx(0.08)


async def test_starved_read_returns_silence_at_once_without_moving(start_deck):
    deck = start_deck(frames(1) + HANG, start=5)
    await deck.prime()
    assert deck.read() == TONE
    position = deck.position

    started = time.monotonic()
    assert all(deck.read() == SILENCE for _ in range(100))
    assert time.monotonic() - started < 1
    assert deck.position == position == 5.02
    assert deck.heard == 0.02


async def test_buffer_is_bounded_and_refills(start_deck):
    deck = start_deck(frames(BUFFER_FRAMES * 2))
    await deck.prime()
    for _ in range(BUFFER_FRAMES * 2):
        wait_until(lambda: deck._frames)
        assert len(deck._frames) <= BUFFER_FRAMES
        assert deck.read() == TONE
    wait_until(lambda: deck.read() == b"")


def test_process_that_stops_output_but_stays_alive_is_killed(start_deck, monkeypatch):
    monkeypatch.setattr(audio, "EXIT_GRACE", 0.1)
    deck = start_deck("os.close(1)\n" + HANG)
    wait_until(lambda: deck.read() == b"")
    assert deck._process.returncode is not None


# --- Deck: prime failures ---


async def test_prime_reports_ffmpeg_error(start_deck):
    deck = start_deck("err.write('HTTP error 403 Forbidden\\n'); sys.exit(1)")
    with pytest.raises(DeckError, match="403"):
        await deck.prime()
    assert "403" in deck.error_tail
    assert deck.read() == b""


async def test_silent_failure_still_says_something(start_deck):
    with pytest.raises(DeckError, match="code 3"):
        await start_deck("sys.exit(3)").prime()
    with pytest.raises(DeckError, match="without producing audio"):
        await start_deck("").prime()


@pytest.mark.parametrize(
    "code,empty",
    [
        ("", True),
        ("err.write('Output file is empty, nothing was encoded')", True),
        ("sys.exit(1)", False),
        ("out.close(); os.close(1); import time; time.sleep(60)", False),
        (HANG, False),
    ],
)
async def test_only_a_clean_end_without_output_is_empty(start_deck, monkeypatch, code, empty):
    monkeypatch.setattr(audio, "EXIT_GRACE", 0.2)
    deck = start_deck(code)
    with pytest.raises(DeckError) as caught:
        await deck.prime(timeout=0.5 if code == HANG else 10)
    assert caught.value.empty is empty


async def test_closed_deck_is_not_empty(start_deck):
    deck = start_deck("")
    wait_until(lambda: is_gone(deck))
    deck.close()
    with pytest.raises(DeckError) as caught:
        await deck.prime()
    assert caught.value.empty is False


@pytest.mark.parametrize("code,clean", [("", True), ("sys.exit(3)", False)])
async def test_deck_knows_whether_it_ended_cleanly(start_deck, code, clean):
    deck = start_deck(frames(1) + code)
    assert not deck.ended_cleanly
    await deck.prime()
    wait_until(lambda: is_gone(deck))
    deck.read()
    assert deck.read() == b"" and deck.ended_cleanly is clean


async def test_prime_times_out_and_kills_process(start_deck):
    deck = start_deck(HANG)
    with pytest.raises(DeckError, match=r"no audio within 0\.3 s"):
        await deck.prime(timeout=0.3)
    wait_until(lambda: is_gone(deck))
    assert deck.read() == b""


async def test_cancelling_prime_closes_the_deck(start_deck):
    deck = start_deck(HANG)
    task = asyncio.create_task(deck.prime())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    wait_until(lambda: is_gone(deck))
    assert deck.read() == b""


async def test_closing_wakes_a_waiting_prime(start_deck):
    deck = start_deck(HANG)
    task = asyncio.create_task(deck.prime(timeout=30))
    await asyncio.sleep(0)
    deck.close()
    with pytest.raises(DeckError, match="closed"):
        await asyncio.wait_for(task, 5)


def test_missing_program_is_a_deck_error():
    with pytest.raises(DeckError, match="could not start"):
        Deck(["eca-bot-no-such-program", "https://x/v?sig=SECRET"])


# --- Deck: close ---


def test_close_frees_a_reader_blocked_on_a_full_buffer(start_deck):
    deck = start_deck("while True: " + frames(1))
    wait_until(lambda: len(deck._frames) == BUFFER_FRAMES)

    started = time.monotonic()
    deck.close()
    deck.close()
    assert time.monotonic() - started < 1

    assert deck.read() == b""
    wait_until(lambda: is_gone(deck))
    assert deck.read() == b""


async def test_close_after_the_end_is_harmless(start_deck):
    deck = start_deck(frames(1))
    await deck.prime()
    wait_until(lambda: is_gone(deck))
    deck.close()
    assert deck.read() == b""


# --- Deck: error text ---


def error_tail_of(start_deck, *lines):
    deck = start_deck(f"err.write({chr(10).join(lines)!r})")
    wait_until(lambda: is_gone(deck))
    return deck.error_tail


def test_error_tail_hides_url_query(start_deck):
    tail = error_tail_of(
        start_deck, "[https @ 0x1] https://x.googlevideo.com/v?sig=SECRET: 403 Forbidden"
    )
    assert "SECRET" not in tail
    assert "https://x.googlevideo.com/v" in tail
    assert "403 Forbidden" in tail


def test_error_tail_hides_every_kind_of_secret(start_deck):
    tail = error_tail_of(
        start_deck,
        "a 'https://a/v?sig=SECRET' b HTTP://b/v?SECRET#SECRET c",
        "https://manifest.googlevideo.com/hls/sig/SECRET/lsig/SECRET/file/index.m3u8",
        "proxy http://user:SECRET@proxy:8080 failed",
        "Cookie: SID=SECRET; HSID=SECRET",
        "> authorization: Bearer SECRET",
        "last line",
    )
    assert "SECRET" not in tail
    assert "/file/index.m3u8" in tail
    assert "http://proxy:8080 failed" in tail
    assert tail.endswith("last line")


def test_error_tail_keeps_the_last_lines_and_survives_bad_input(start_deck):
    deck = start_deck(
        "err.buffer.write(b'\\xff\\n' + b'x?' * 20000 + b'SECRET\\n')\n"
        "err.buffer.write(b''.join(b'line %d\\n' % n for n in range(30)))"
    )
    wait_until(lambda: is_gone(deck))
    assert deck.error_tail.splitlines() == [f"line {n}" for n in range(10, 30)]


def test_overlong_error_line_is_cut(start_deck):
    deck = start_deck("err.write('https://a/v?' + 'x' * 100000 + ' SECRET\\nnext\\n')")
    wait_until(lambda: is_gone(deck))
    assert deck.error_tail.splitlines() == ["https://a/v", "next"]


# --- ffmpeg_args and open_deck ---

URL = "https://x.googlevideo.com/v?sig=1"


def build(source=URL, **changes):
    options = {"headers": {}, "start": 0.0, "filter": None, "normalize": False, "proxy": None}
    return ffmpeg_args(source, **options | changes)


def option(args, name):
    return args[args.index(name) + 1]


def test_args_for_stream():
    headers = {"user-agent": "UA/1", "Accept": "*/*", "X-Test": "1"}
    args = build(headers=headers, start=12, proxy="http://proxy:1")
    before = args[: args.index("-i")]

    assert args[0] == "ffmpeg"
    assert option(before, "-reconnect") == "1"
    assert option(before, "-reconnect_streamed") == "1"
    assert option(before, "-reconnect_delay_max") == "5"
    assert option(before, "-user_agent") == "UA/1"
    assert option(before, "-headers") == "Accept: */*\r\nX-Test: 1\r\n"
    assert option(before, "-http_proxy") == "http://proxy:1"
    assert option(before, "-ss") == "12.00"
    assert {"-nostdin", "-hide_banner"} <= set(before)
    assert option(before, "-loglevel") == "warning"

    after = args[args.index("-i") :]
    assert after[1] == URL
    assert "-vn" in after and "-af" not in after
    assert (option(after, "-f"), option(after, "-ar"), option(after, "-ac")) == (
        "s16le",
        "48000",
        "2",
    )
    assert args[-1] == "pipe:1"


def test_args_for_local_file():
    args = build("/data/song.mp3", headers={"User-Agent": "x", "A": "b"}, proxy="http://p")
    network = {"-reconnect", "-user_agent", "-headers", "-http_proxy", "-ss"}
    assert not network & set(args)
    assert option(args, "-i") == "/data/song.mp3"


def test_header_values_cannot_add_headers():
    args = build(headers={"User-Agent": "UA\r\nCookie: a", "X-Test": "1\r\nCookie: b\n"})
    assert option(args, "-user_agent") == "UACookie: a"
    assert option(args, "-headers") == "X-Test: 1Cookie: b\r\n"


def test_header_names_cannot_add_headers():
    args = build(headers={"User-\nAgent": "UA", "X\r\nCookie": "1"})
    assert option(args, "-user_agent") == "UA"
    assert option(args, "-headers") == "XCookie: 1\r\n"


def test_filter_and_normalize_share_one_chain():
    bass = FILTERS["bassboost"][1]
    assert option(build(normalize=True), "-af") == NORMALIZE
    assert option(build(filter="bassboost"), "-af") == bass
    both = build(filter="bassboost", normalize=True)
    assert option(both, "-af") == f"{NORMALIZE},{bass}"
    assert both.count("-af") == 1


def test_unknown_filter_is_rejected():
    with pytest.raises(ValueError, match="nope"):
        build(filter="nope")


def test_open_deck_passes_everything_on(monkeypatch):
    made = []
    monkeypatch.setattr(audio, "Deck", lambda args, **options: made.append((args, options)))
    stream = Stream(URL, {"User-Agent": "UA"}, Track("yt:a", "A"), None)

    open_deck(stream, start=60, filter="nightcore", normalize=False, proxy="http://p:1")
    open_deck(stream)

    nightcore = build(headers=stream.headers, start=60, filter="nightcore", proxy="http://p:1")
    assert made[0] == (nightcore, {"start": 60, "speed": 1.25})
    assert made[1] == (
        build(headers=stream.headers, normalize=True),
        {"start": 0.0, "speed": 1.0},
    )
