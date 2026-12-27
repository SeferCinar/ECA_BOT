"""What the player does when addresses, audio or the voice connection fail."""

import asyncio

import pytest
from fakes import FakeOutput, Rig, settle, song, stream_of

from eca_bot.core.errors import UserError
from eca_bot.model import Priority, Requester, Track
from eca_bot.player.audio import DeckError
from eca_bot.player.player import State
from eca_bot.youtube.errors import TEXTS, YouTubeError

VELI = Requester(7, "Veli")
NETWORK = YouTubeError("network", "connection reset")


@pytest.fixture
async def rig():
    rig = Rig()
    yield rig
    await rig.player.detach()
    await settle()
    assert rig.open_decks == []


def held():
    return asyncio.get_running_loop().create_future()


async def background(work):
    task = asyncio.create_task(work)
    await settle()
    return task


def answers(rig, *results):
    """resolve() gives one of `results` after the other; None is a normal answer."""
    results = list(results)
    normal = rig.resolver.resolve

    async def resolve(track, priority, op):
        stream = await normal(track, priority, op)
        error = results.pop(0) if results else None
        if error:
            raise error
        return stream

    rig.resolver.resolve = resolve


# --- Before the first audio ---


async def test_resolve_failure_retries_once_with_fresh_url(rig):
    a = song("A")
    answers(rig, NETWORK)
    await rig.play(a)
    assert rig.player.state is State.PLAYING and rig.player.current is a
    assert rig.resolver.calls == [("yt:A", Priority.NOW, a.id)] * 2
    (retry,) = rig.of_kind("track_retry")
    assert (retry.op, retry.data["error"]) == (a.id, "connection reset")
    assert len(rig.of_kind("track_preparing")) == len(rig.of_kind("track_started")) == 1


async def test_prime_403_fetches_new_url(rig):
    a = song("A")
    a.stream = old = await rig.resolver.resolve(a.track, Priority.NOW, None)
    rig.resolver.calls.clear()
    rig.outcomes = [DeckError("403")]
    await rig.play(a)
    assert len(rig.resolver.calls) == 1
    assert rig.decks[0].stream is old and rig.deck.stream is not old
    assert rig.player.state is State.PLAYING and rig.decks[0].closed


async def test_second_failure_skips_with_reason(rig):
    a, b = song("A"), song("B")
    answers(rig, NETWORK, NETWORK)
    await rig.play(a, b)
    (failed,) = rig.of_kind("track_failed")
    assert failed.message == TEXTS["network"] and failed.op == a.id
    assert rig.player.current is b and rig.player.state is State.PLAYING
    assert len(rig.of_kind("track_retry")) == 1


async def test_unavailable_video_is_not_retried(rig):
    answers(rig, YouTubeError("unavailable", "Private video"))
    await rig.play(song("A"))
    assert len(rig.resolver.calls) == 1 and rig.of_kind("track_retry") == []
    assert rig.ends == [("A", "failed")]


async def test_a_new_play_of_a_song_may_retry_again(rig):
    a = song("A", duration=20)
    rig.outcomes = [DeckError("x")]
    await rig.play(a)
    rig.player.set_loop("song")
    rig.outcomes = [DeckError("x")]
    await rig.finish()
    assert rig.player.state is State.PLAYING and len(rig.of_kind("track_retry")) == 2


# --- In the middle of a song ---


async def test_early_end_resumes_from_position(rig):
    a = song("A", 200)
    await rig.play(a, song("B"))
    ready = held()
    rig.outcomes = [ready]
    first = rig.deck
    await rig.finish(at=90)
    assert rig.player.state is State.PREPARING and rig.player.position == 90
    assert first.closed and rig.ends == [] and len(rig.resolver.calls) == 2

    ready.set_result(None)
    await settle()
    assert rig.deck.start == 90 and rig.player.state is State.PLAYING
    (resumed,) = rig.of_kind("track_resumed")
    assert (resumed.op, resumed.data["position"]) == (a.id, 90)
    assert len(rig.of_kind("track_started")) == 1

    await rig.finish(at=100)
    (failed,) = rig.of_kind("track_failed")
    assert failed.op == a.id and failed.message
    assert rig.of_kind("play_ended")[0].data["listened"] == 100.0
    assert rig.title == "B"


async def test_another_drop_after_30s_is_resumed_again(rig):
    await rig.play(song("A", 200))
    await rig.finish(at=50)
    await rig.finish(at=80)
    assert rig.deck.start == 80 and len(rig.of_kind("track_resumed")) == 2
    await rig.finish(at=109)
    assert rig.ends == [("A", "failed")]


async def test_failed_reload_after_a_drop_ends_the_song(rig):
    await rig.play(song("A"), song("B"))
    rig.outcomes = [DeckError("403")]
    await rig.finish(at=90)
    assert rig.ends == [("A", "failed")] and rig.title == "B"
    assert rig.of_kind("track_retry") == []


@pytest.mark.parametrize("at,ended", [(190, True), (192, True), (189, False)])
async def test_end_within_10s_is_normal(rig, at, ended):
    await rig.play(song("A", 200))
    await rig.finish(at=at)
    assert rig.ends == ([("A", "ended")] if ended else [])


async def test_unknown_duration_end_is_normal(rig):
    b = song("B")
    await rig.play(song("live", duration=None), b)
    for _ in range(5):
        await rig.listen(100)
    assert len(rig.resolver.calls) == 1 and rig.player._loads.next is None
    await rig.finish()
    assert rig.ends == [("live", "ended")] and rig.player.current is b


EMPTY = DeckError("no output", empty=True)


def assert_next(rig, a, b, loop):
    """`a` ended normally, whatever the loop mode makes of that."""
    assert rig.ends == [("A", "ended")] and rig.of_kind("track_failed") == []
    assert rig.player.state is State.PLAYING
    assert rig.player.current is (a if loop == "song" else b)
    assert (a in rig.player.queue.items) == (loop == "queue")
    assert (a in rig.player.queue.history) == (loop != "song")


@pytest.mark.parametrize("loop", ["off", "song", "queue"])
@pytest.mark.parametrize("reload", ["empty", "a few frames"])
async def test_song_shorter_than_its_duration_ends_normally(rig, loop, reload):
    a, b = song("A", 200), song("B")
    await rig.play(a, b)
    rig.player.set_loop(loop)
    if reload == "empty":
        rig.outcomes = [EMPTY]
    await rig.finish(at=185)
    if reload != "empty":
        assert rig.deck.start == 185
        await rig.finish(at=185.04)
    assert_next(rig, a, b, loop)


async def test_short_song_whose_end_came_during_a_seek(rig):
    a, b = song("A", 200), song("B")
    await rig.play(a, b)
    ready = held()
    rig.outcomes = [ready, EMPTY]
    seek = await background(rig.player.seek(195))
    await rig.finish(at=185)
    ready.set_result(EMPTY)
    await settle()
    assert isinstance(seek.exception(), UserError)
    assert_next(rig, a, b, "off")


@pytest.mark.parametrize("why", ["403", "heard too little", "stall", "restarted"])
async def test_empty_reload_is_a_failure_otherwise(rig, why):
    await rig.play(song("A", 200), song("B"))
    if why == "heard too little":
        await rig.player.seek(170)
    if why == "stall":
        await rig.listen(185)
    ready = held()
    rig.outcomes = [ready]
    if why == "stall":
        rig.output.pump()
        await rig.tick(15)
    else:
        await rig.finish(at=185)
    if why == "restarted":
        rig.player.previous()
        rig.outcomes = [EMPTY]
    else:
        ready.set_result(DeckError("403") if why == "403" else EMPTY)
    await settle()
    assert rig.ends == [("A", "failed")] and rig.title == "B"


@pytest.mark.parametrize("at,clean", [(185.04, False), (187, True)])
async def test_second_drop_is_a_failure_unless_nothing_was_left(rig, at, clean):
    await rig.play(song("A", 200), song("B"))
    await rig.finish(at=185)
    await rig.finish(at=at, clean=clean)
    assert rig.ends == [("A", "failed")]


async def test_stalled_song_of_unknown_length_starts_over(rig):
    await rig.play(song("live", None))
    await rig.listen(60)
    ready = held()
    rig.outcomes = [ready]
    rig.output.pump()
    await rig.tick(15)
    assert rig.player.position == 60
    ready.set_result(None)
    await settle()
    assert rig.deck.start == 0 and rig.player.state is State.PLAYING


@pytest.mark.parametrize("change", ["seek", "filter"])
async def test_failed_change_drops_the_address(rig, change):
    await rig.play(song("A"))
    for error in (DeckError("403"), None):
        rig.outcomes = [error]
        work = rig.player.seek(100) if change == "seek" else rig.player.set_filter("8d")
        if error:
            with pytest.raises(UserError):
                await work
        else:
            await work
    assert len(rig.resolver.calls) == 2


async def test_filter_survives_a_drop(rig):
    await rig.play(song("A"))
    await rig.player.set_filter("nightcore")
    await rig.finish(at=90)
    assert (rig.deck.start, rig.deck.filter) == (90, "nightcore")


async def test_filter_change_while_resuming_keeps_the_position(rig):
    await rig.play(song("A"))
    rig.outcomes = [held()]
    await rig.finish(at=90)
    await rig.player.set_filter("8d")
    await settle()
    assert (rig.deck.start, rig.deck.filter) == (90, "8d")
    assert len(rig.of_kind("track_resumed")) == 1


async def test_previous_while_resuming_restarts(rig):
    a = song("A")
    await rig.play(a)
    rig.outcomes = [held()]
    await rig.finish(at=90)
    assert rig.player.previous() is a
    await settle()
    assert rig.deck.start == 0 and rig.ends == []


async def test_drop_during_a_seek_lets_the_seek_finish(rig):
    await rig.play(song("A"))
    ready = held()
    rig.outcomes = [ready]
    seek = await background(rig.player.seek(150))
    await rig.finish(at=90)
    assert rig.player.state is State.PREPARING and not seek.done()
    assert len(rig.decks) == 2
    ready.set_result(None)
    await settle()
    assert rig.player.position == 150 and rig.player.state is State.PLAYING
    assert seek.done() and seek.exception() is None and rig.ends == []


async def test_failed_seek_after_a_drop_resumes_the_song(rig):
    await rig.play(song("A"))
    ready = held()
    rig.outcomes = [ready]
    seek = await background(rig.player.seek(150))
    await rig.finish(at=90)
    ready.set_result(DeckError("403"))
    await settle()
    assert isinstance(seek.exception(), UserError)
    assert rig.deck.start == 90 and rig.player.state is State.PLAYING
    assert len(rig.of_kind("track_resumed")) == 1


async def test_drop_just_before_a_pause_plays_on(rig):
    await rig.play(song("A"))
    rig.deck.finish(at=90)
    rig.output.pump()
    rig.player.pause()
    await settle()
    assert rig.player.state is State.PLAYING and rig.deck.start == 90
    assert not rig.output.paused


# --- Many failures ---


async def test_three_failures_halt_and_keep_queue(rig):
    songs = [song(name) for name in "ABCDE"]
    answers(rig, *[NETWORK] * 6)
    rig.player.set_autoplay(True)
    await rig.play(*songs)
    assert len(rig.of_kind("track_failed")) == 3
    (halted,) = rig.of_kind("playback_halted")
    assert (halted.level, halted.guild_id) == ("warning", 5)
    assert "Kuyruk duruyor" in halted.message and "/" not in halted.message
    assert rig.player.state is State.IDLE and rig.player.queue.items == songs
    assert rig.ends == [("A", "failed"), ("B", "failed"), ("C", "failed")]
    await rig.tick()
    assert rig.resolver.searches == [] and rig.player.state is State.IDLE

    rig.player.resume()
    await settle()
    assert rig.player.current is songs[0] and rig.player.state is State.PLAYING
    assert rig.player.queue.items == songs[1:]


async def test_halts_in_a_row_lose_nothing(rig):
    songs = [song(name) for name in "ABCDE"]
    answers(rig, *[NETWORK] * 18)
    await rig.play(*songs)
    for _ in range(2):
        rig.player.resume()
        await settle()
    assert len(rig.of_kind("playback_halted")) == 3 and rig.player.queue.items == songs


async def test_halt_drops_only_what_is_unavailable(rig):
    a, b, c, d = songs = [song(name) for name in "ABCD"]
    failing(rig, "B")
    answers(rig, NETWORK, NETWORK, NETWORK, NETWORK)
    await rig.play(*songs)
    assert rig.ends == [("A", "failed"), ("B", "failed"), ("C", "failed")]
    assert rig.player.queue.items == [a, c, d]


async def test_failed_song_that_got_another_chance_does_not_come_back(rig):
    x, c, d, e = songs = [song(name) for name in "XCDE"]
    await rig.play(song("A"), *songs)
    results = rig.resolver.results
    results["yt:X"] = NETWORK
    rig.player.skip(VELI)
    await settle()
    assert rig.player.current is c
    results |= {"yt:X": None, "yt:C": NETWORK, "yt:D": NETWORK}
    rig.player.queue.history.append(x)  # as after a round of the queue loop
    assert rig.player.previous() is x
    c.stream = None
    await settle()
    rig.player.skip(VELI)
    await settle()
    assert len(rig.of_kind("playback_halted")) == 1 and rig.player.queue.items == [c, d, e]


async def test_cleared_queue_brings_no_failed_songs_back(rig):
    a, b, c = songs = [song(name) for name in "ABC"]
    answers(rig, NETWORK, NETWORK, NETWORK, NETWORK)
    await rig.play(*songs, song("D"))
    assert rig.player.current is c
    rig.player.clear()
    rig.outcomes = [DeckError("x")]
    await rig.finish(at=5)
    assert len(rig.of_kind("playback_halted")) == 1 and rig.player.queue.items == [c]


async def test_unknown_length_that_ends_with_an_error_is_logged(rig, caplog):
    await rig.play(song("live", duration=None), song("live2", duration=None))
    rig.deck.error_tail = "Connection reset by peer"
    await rig.finish(at=70, clean=False)
    assert "Connection reset by peer" in caplog.text and rig.ends == [("live", "ended")]
    caplog.clear()
    await rig.finish(at=70)
    assert caplog.text == ""


def failing(rig, *names):
    for name in names:
        rig.resolver.results[f"yt:{name}"] = YouTubeError("unavailable", "x")


async def test_success_resets_failure_count(rig):
    failing(rig, "1", "2", "4", "5")
    await rig.play(*[song(name) for name in "123456"])
    assert rig.title == "3"
    await rig.listen(30)
    rig.player.skip(VELI)
    await settle()
    assert rig.title == "6" and rig.of_kind("playback_halted") == []


async def test_skips_do_not_reset_the_failure_count(rig):
    failing(rig, "1", "2", "4")
    await rig.play(*[song(name) for name in "12345"])
    await rig.listen(29)
    rig.player.skip(VELI)
    await settle()
    assert len(rig.of_kind("playback_halted")) == 1
    assert rig.queued == ["5"] and rig.player.state is State.IDLE


async def test_normal_end_resets_the_failure_count(rig):
    failing(rig, "1", "2", "4")
    await rig.play(song("1"), song("2"), song("3", 5), song("4"), song("5"))
    await rig.finish()
    assert rig.title == "5" and rig.of_kind("playback_halted") == []


async def test_songs_heard_before_they_break_do_not_halt(rig):
    await rig.play(*[song(name) for name in "ABCD"])
    for _ in "ABC":
        rig.outcomes = [DeckError("x")]
        await rig.finish(at=40)
    assert len(rig.of_kind("track_failed")) == 3 and rig.title == "D"


@pytest.mark.parametrize("action", ["add", "resume", "attach", "previous"])
async def test_starting_again_resets_the_failure_count(rig, action):
    failing(rig, "1", "2", "3", "4", "5")
    good = song("good")
    await rig.play(good)
    rig.player.skip(VELI)
    rig.player.add([song(name) for name in "123"])
    await settle()
    assert len(rig.of_kind("playback_halted")) == 1
    rig.player.queue.add([song("4"), song("5"), song("6")])
    if action == "add":
        rig.player.add([song("7")])
    elif action == "resume":
        rig.player.resume()
    elif action == "attach":
        await rig.player.attach(rig.output)
    else:
        assert rig.player.previous() is good
        rig.player.skip(VELI)
    await settle()
    assert rig.title == "6" and len(rig.of_kind("playback_halted")) == 1


# --- Silence ---


async def test_stalled_audio_is_treated_as_drop(rig):
    await rig.play(song("A"), song("B"))
    await rig.listen(60)
    for _ in range(29):
        rig.output.pump()  # silence: the position does not move
        await rig.tick(0.5)
    assert len(rig.decks) == 1
    rig.output.pump()
    await rig.tick(0.5)
    assert rig.deck.start == 60 and rig.decks[0].closed
    assert len(rig.of_kind("track_resumed")) == 1 and rig.of_kind("voice_lost") == []

    await rig.tick()
    rig.output.pump()
    await rig.tick(15)
    assert rig.ends == [("A", "failed")] and rig.title == "B"


async def test_mixer_that_nobody_reads_means_the_voice_is_dead(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    await rig.listen(60)
    await rig.tick(15)
    assert len(rig.of_kind("voice_lost")) == 1 and rig.of_kind("track_failed") == []
    assert rig.player.queue.items == [a, b] and rig.player.state is State.IDLE
    assert rig.output.closed


async def test_pause_is_not_a_stall(rig):
    await rig.play(song("A"))
    await rig.listen(5)
    rig.player.pause()
    await rig.tick(100)
    assert rig.player.state is State.PAUSED
    rig.player.resume()
    await rig.tick(100)
    await rig.tick(14)
    assert rig.player.state is State.PLAYING and len(rig.decks) == 1


async def test_stall_during_a_seek_lets_the_seek_finish(rig):
    await rig.play(song("A"))
    await rig.listen(5)
    ready = held()
    rig.outcomes = [ready]
    seek = await background(rig.player.seek(150))
    rig.output.pump()
    await rig.tick(15)
    assert rig.player.state is State.PREPARING and rig.decks[0].closed
    ready.set_result(None)
    await settle()
    assert rig.player.position == 150 and seek.done()


# --- The voice connection ---


async def test_reconnect_within_60s_continues(rig):
    await rig.play(song("A"))
    await rig.listen(5)
    rig.output.connected = False
    assert rig.player.state is State.RECONNECTING
    for _ in range(6):
        await rig.tick(10)
    assert rig.player.state is State.RECONNECTING
    assert len(rig.of_kind("voice_reconnecting")) == 1
    rig.output.connected = True
    await rig.tick()
    await rig.tick(14)  # the outage is no stall
    assert rig.player.state is State.PLAYING and rig.ends == [] and len(rig.decks) == 1
    assert rig.output.calls == ["start"]

    rig.output.connected = False
    await rig.tick()
    await rig.tick(59)  # a new outage has its own 60 s
    assert rig.player.state is State.RECONNECTING
    assert len(rig.of_kind("voice_reconnecting")) == 2


async def test_reconnect_timeout_detaches(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    rig.output.connected = False
    await rig.tick()
    await rig.tick(61)
    assert rig.player.state is State.IDLE and len(rig.of_kind("voice_lost")) == 1
    assert rig.player.queue.items == [a, b] and rig.output.closed


async def test_reconnect_timeout_while_idle(rig):
    await rig.player.attach(rig.output)
    rig.output.connected = False
    assert rig.player.state is State.IDLE
    await rig.tick()
    assert len(rig.of_kind("voice_reconnecting")) == 1
    await rig.tick(61)
    assert len(rig.of_kind("voice_lost")) == 1 and rig.output.closed


async def test_kick_detaches_immediately(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    rig.output.alive = False
    await rig.tick()
    assert rig.player.state is State.IDLE and rig.player.queue.items == [a, b]
    (lost,) = rig.of_kind("voice_lost")
    assert "removed" not in lost.data["error"]  # it can also be disnake that gave up


async def test_pause_during_an_outage_is_still_there_afterwards(rig):
    await rig.play(song("A"))
    rig.output.connected = False
    await rig.tick()
    rig.player.pause()
    assert rig.player.state is State.RECONNECTING
    rig.output.connected = True
    await rig.tick()
    assert rig.player.state is State.PAUSED and rig.output.paused


async def test_first_song_ready_during_an_outage_waits(rig):
    rig.output.connected = False
    await rig.play(song("A"))
    await rig.tick()
    assert rig.output.calls == [] and rig.deck is not None
    assert rig.player.state is State.RECONNECTING
    rig.output.connected = True
    await rig.tick()
    assert rig.output.calls == ["start"] and rig.player.state is State.PLAYING


async def test_song_paused_before_the_output_started(rig):
    rig.output.connected = False
    await rig.play(song("A"))
    rig.player.pause()
    rig.output.connected = True
    await rig.tick()
    assert rig.output.calls == ["start", "pause"] and rig.player.state is State.PAUSED


async def test_waiting_song_moves_to_another_output(rig):
    rig.output.connected = False
    await rig.play(song("A"))
    new = FakeOutput()
    await rig.player.attach(new)
    assert new.mixer is rig.player._mixer and rig.output.calls == ["close"]
    assert rig.player.state is State.PLAYING


async def test_output_that_cannot_start_after_an_outage(rig):
    a = song("A")
    rig.output = FakeOutput("start")
    rig.output.connected = False
    await rig.play(a)
    rig.output.connected = True
    await rig.tick()
    assert len(rig.of_kind("voice_lost")) == 1 and rig.player.queue.items == [a]


async def test_tick_without_an_output_does_nothing(rig):
    rig.player.add([song("A")])
    rig.events.clear()
    await rig.tick(100)
    assert rig.events == []


# --- Going on where it was ---


async def leave_at(rig, seconds):
    """Leave when the current song is there. The next attach() is to a new output."""
    rig.deck.play(seconds - rig.player.position)
    await rig.player.detach()
    rig.output = FakeOutput()


async def come_back(rig):
    await rig.player.attach(rig.output)
    await settle()


async def test_song_goes_on_where_it_was_left(rig):
    a = song("A")
    await rig.play(a, song("B"))
    await leave_at(rig, 150)
    assert a.resume_at == 150
    ready = held()
    rig.outcomes = [ready]
    await come_back(rig)
    assert rig.player.state is State.PREPARING and rig.player.position == 150
    ready.set_result(None)
    await settle()
    assert rig.player.current is a and rig.deck.start == 150
    assert a.resume_at == 0


async def test_song_goes_on_after_a_lost_connection(rig):
    await rig.play(song("A"))
    rig.deck.play(150)
    rig.output.alive = False
    await rig.tick()
    rig.output = FakeOutput()
    await come_back(rig)
    assert rig.deck.start == 150


async def test_restarting_a_left_song_starts_at_zero(rig):
    a = song("A")
    await rig.play(a, song("B"))
    await leave_at(rig, 150)
    await come_back(rig)
    rig.player.skip(VELI)
    await settle()
    assert rig.player.previous() is a
    await settle()
    assert rig.deck.key == "yt:A" and rig.deck.start == 0


@pytest.mark.parametrize("loop", ["song", "queue"])
async def test_repeated_song_starts_at_zero(rig, loop):
    await rig.play(song("A"))
    rig.player.set_loop(loop)
    await leave_at(rig, 150)
    await come_back(rig)
    await rig.finish()
    assert rig.deck.key == "yt:A" and rig.deck.start == 0


async def test_left_song_taken_from_the_history_starts_at_zero(rig):
    """With the queue loop it is in the queue and in the history."""
    a, b = song("A"), song("B")
    await rig.play(a)
    rig.player.set_loop("queue")
    await rig.finish()
    await leave_at(rig, 150)
    rig.player.add([b])
    rig.player.reorder([b.id, a.id])
    await come_back(rig)
    assert rig.player.current is b and rig.player.previous() is a
    await settle()
    assert rig.deck.key == "yt:A" and rig.deck.start == 0


@pytest.mark.parametrize(
    ("duration", "at", "resume_at"), [(200, 195, 0), (200, 190, 190), (200, 203, 0), (None, 60, 0)]
)
async def test_almost_finished_song_starts_over(rig, duration, at, resume_at):
    a = song("A", duration)
    await rig.play(a)
    await leave_at(rig, at)
    assert a.resume_at == resume_at


async def test_pending_seek_counts_when_leaving(rig):
    a = song("A")
    await rig.play(a)
    rig.outcomes = [held()]
    await background(rig.player.seek(120))
    await leave_at(rig, 30)
    assert a.resume_at == 120


@pytest.mark.parametrize("cut_short", ["ready", "running"])
async def test_song_prepared_in_advance_goes_on_where_it_was(rig, cut_short):
    a, b = song("A"), song("B")
    b.resume_at = 150
    await rig.play(a, b)
    ready = held()
    if cut_short == "running":
        rig.outcomes = [ready]
    await rig.reach(16)
    if cut_short == "running":
        rig.player.skip(VELI)
        assert rig.player.position == 150
        ready.set_result(None)
        await settle()
    else:
        await rig.reach(6)  # the crossfade
    assert rig.player.current is b and b.resume_at == 0
    assert [deck.start for deck in rig.decks] == [0, 150]


async def test_song_that_could_not_be_prepared_goes_on_where_it_was(rig):
    b = song("B")
    b.resume_at = 150
    await rig.play(song("A"), b)
    rig.outcomes = [DeckError("403")]
    await rig.reach(16)
    rig.player.skip(VELI)
    await settle()
    assert rig.deck.key == "yt:B" and rig.deck.start == 150


async def test_second_attempt_starts_there_too(rig):
    await rig.play(song("A"))
    await leave_at(rig, 150)
    rig.outcomes = [DeckError("403")]
    await come_back(rig)
    assert len(rig.of_kind("track_retry")) == 1 and rig.deck.start == 150


async def test_expired_address_is_renewed_on_the_way_back(rig):
    a = song("A")
    await rig.play(a)
    await leave_at(rig, 150)
    a.stream = old = stream_of(a.track, expires_at=1.0)
    await come_back(rig)
    assert rig.deck.stream is not old and rig.deck.start == 150


async def test_autoplay_song_goes_on_with_resume(rig):
    a = song("A", autoplay=True)
    await rig.play(a)
    await leave_at(rig, 150)
    await come_back(rig)
    assert rig.player.state is State.IDLE and a.resume_at == 150
    rig.player.resume()
    await settle()
    assert rig.player.current is a and rig.deck.start == 150


# --- Snapshots ---


def shot(rig):
    snapshot = rig.player.snapshot()
    return [item.track.title for item in snapshot.items], snapshot.position, snapshot.active


async def test_snapshot_tells_what_would_go_on(rig):
    assert shot(rig) == ([], 0, False)
    ready = held()
    rig.outcomes = [ready]
    await rig.play(song("A"), song("B"))
    assert shot(rig) == (["A", "B"], 0, True)
    ready.set_result(None)
    await settle()
    rig.deck.play(150)
    assert shot(rig) == (["A", "B"], 150, True)
    rig.output.connected = False
    assert rig.player.state is State.RECONNECTING and shot(rig) == (["A", "B"], 150, True)
    rig.output.connected = True
    rig.player.pause()
    assert shot(rig) == (["A", "B"], 150, False)
    await rig.player.detach()
    assert shot(rig) == (["A", "B"], 150, False)


async def test_paused_song_is_not_active_during_an_outage(rig):
    await rig.play(song("A"))
    rig.player.pause()
    rig.output.connected = False
    assert not rig.player.snapshot().active


async def test_restored_queue_waits_until_it_is_attached(rig):
    a, b = song("A", autoplay=True), song("B")
    a.resume_at = 150
    rig.player.restore([a, b])
    await settle()
    assert rig.events == [] and rig.player.state is State.IDLE
    assert shot(rig) == (["A", "B"], 150, False)
    await come_back(rig)
    assert rig.player.current is a and rig.deck.start == 150


async def test_autoplay_follows_the_last_restored_song_of_a_user(rig):
    rig.player.set_autoplay(True)
    rig.player.restore([song("A"), song("B")])
    rig.resolver.radios["B"] = [Track("yt:C", "C", duration=200)]
    await come_back(rig)
    rig.player.skip(VELI)
    rig.player.skip(VELI)
    await settle()
    assert rig.resolver.searches[0][0] == "B" and rig.title == "C"
