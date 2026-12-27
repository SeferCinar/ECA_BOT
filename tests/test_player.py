import asyncio
import random
import time

import pytest
from fakes import FakeDeck, FakeOutput, Rig, settle, song, stream_of

from eca_bot.core.errors import UserError
from eca_bot.model import Priority, Requester, Track
from eca_bot.player.audio import DeckError
from eca_bot.player.player import State
from eca_bot.youtube.errors import TEXTS, YouTubeError

VELI = Requester(7, "Veli")


@pytest.fixture
async def rig():
    rig = Rig()
    yield rig
    await rig.player.detach()
    await settle()
    assert rig.open_decks == []


def held():
    return asyncio.get_running_loop().create_future()


def soon(work):
    """A wait that hangs should fail its test, not stop the whole suite."""
    return asyncio.wait_for(work, 5)


async def background(work):
    """Start a seek or filter change and let it get as far as it can."""
    task = asyncio.create_task(work)
    await settle()
    return task


# --- Starting ---


async def test_playing_only_after_first_audio(rig):
    a = song("A")
    rig.outcomes = [held()]
    first_audio = rig.outcomes[0]
    await rig.play(a)
    assert rig.player.state is State.PREPARING and rig.player.current is a
    assert rig.output.calls == [] and rig.of_kind("track_started") == []

    first_audio.set_result(None)
    await settle()
    assert rig.player.state is State.PLAYING
    assert rig.output.calls == ["start"]
    assert rig.deck.key == "yt:A"
    kinds = [e.kind for e in rig.events if e.kind != "player_changed"]
    assert kinds == ["track_added", "track_preparing", "track_started"]
    assert all(e.op == a.id and e.guild_id == 5 for e in rig.events if e.kind != "player_changed")


async def test_two_adds_while_idle_start_one(rig):
    a, b = song("A"), song("B")
    await rig.player.attach(rig.output)
    rig.player.add([a])
    rig.player.add([b])
    await settle()
    assert rig.player.current is a and rig.player.queue.items == [b]
    assert len(rig.decks) == 1


async def test_add_of_a_list_starts_the_first(rig):
    a, b, c = song("A"), song("B"), song("C")
    await rig.play(a, b, c)
    assert rig.player.current is a and rig.player.queue.items == [b, c]


async def test_add_without_an_output_waits_for_attach(rig):
    a = song("A")
    rig.player.add([a])
    await settle()
    assert rig.player.state is State.IDLE and rig.player.queue.items == [a]
    assert rig.resolver.calls == []

    await rig.player.attach(rig.output)
    await settle()
    assert rig.player.state is State.PLAYING and rig.player.current is a


async def test_resolve_updates_the_item(rig):
    a = song("A", duration=None)
    full = Track("yt:A", "A (Official)", "Singer", 200)
    rig.resolver.results["yt:A"] = stream_of(full, time.time() + 9000)
    await rig.play(a)
    assert rig.resolver.calls == [("yt:A", Priority.NOW, a.id)]
    assert a.track == full and a.stream.track == full


@pytest.mark.parametrize("left,calls", [(None, 0), (700, 0), (500, 1), (-5, 1)])
async def test_a_fresh_stored_address_is_used(rig, left, calls):
    a = song("A")
    a.stream = stream_of(a.track, None if left is None else time.time() + left)
    stored = a.stream
    await rig.play(a)
    assert len(rig.resolver.calls) == calls
    assert (rig.deck.stream is stored) == (calls == 0)


# --- Failures ---


async def test_resolve_failure_reports_and_moves_on(rig):
    a, b = song("A"), song("B")
    rig.resolver.results["yt:A"] = YouTubeError("unavailable", "Private video")
    await rig.play(a, b)
    (failed,) = rig.of_kind("track_failed")
    assert failed.message == TEXTS["unavailable"] and failed.op == a.id
    assert failed.data["error"] == "Private video"
    (ended,) = rig.of_kind("play_ended")
    assert (ended.data["reason"], ended.data["listened"]) == ("failed", 0.0)
    assert rig.player.current is b and rig.player.state is State.PLAYING


async def test_prime_failure_reports_and_moves_on(rig):
    rig.outcomes = [DeckError("403 Forbidden"), DeckError("403 Forbidden")]
    await rig.play(song("A"), song("B"))
    (failed,) = rig.of_kind("track_failed")
    assert failed.data["error"] == "403 Forbidden" and "403" not in failed.message
    assert rig.player.current.track.title == "B"


async def test_deck_that_cannot_be_made_is_a_failure():
    def broken(stream, **options):
        raise DeckError("no ffmpeg")

    rig = Rig(make_deck=broken)
    await rig.play(song("A"), song("B"))
    assert rig.ends == [("A", "failed"), ("B", "failed")]
    assert rig.player.state is State.IDLE and rig.output.calls == []


async def test_unexpected_error_does_not_strand_the_player(rig, caplog):
    rig.resolver.results["yt:A"] = RuntimeError("bug")
    await rig.play(song("A"), song("B"))
    assert rig.ends == [("A", "failed")]
    assert rig.player.current.track.title == "B"
    assert "bug" in caplog.text


# --- Ending and skipping ---


async def test_ended_song_starts_next(rig):
    a, b = song("A", duration=20, requester=VELI), song("B")
    await rig.play(a, b)
    await rig.finish(at=12.5)
    assert rig.player.state is State.PLAYING and rig.player.current is b
    (ended,) = rig.of_kind("play_ended")
    assert ended.op == a.id and ended.guild_id == 5
    assert ended.data == {
        "track": a.track,
        "requester_id": 7,
        "requester_name": "Veli",
        "autoplay": False,
        "by_id": None,
        "by_name": None,
        "listened": 12.5,
        "reason": "ended",
    }
    assert rig.output.calls == ["start"]  # the stream to Discord never stopped


async def test_silence_between_two_songs(rig):
    await rig.play(song("A"), song("B"))
    rig.outcomes = [held()]
    waiting = rig.outcomes[0]
    old = rig.deck
    await rig.finish()
    assert rig.player.state is State.PREPARING and old.closed
    assert rig.output.pump() == bytes(3840)
    waiting.set_result(None)
    await settle()
    assert rig.player.state is State.PLAYING


async def test_last_song_leaves_the_output_stopped_and_restartable(rig):
    await rig.play(song("A"))
    await rig.finish()
    assert rig.player.state is State.IDLE and rig.player.current is None
    assert rig.player.position == 0.0
    assert rig.output.calls == ["start", "stop"] and rig.open_decks == []

    rig.player.add([song("B")])
    await settle()
    assert rig.player.state is State.PLAYING
    assert rig.output.calls == ["start", "stop", "start"]
    assert rig.output.mixer is rig.player._mixer


async def test_end_reported_from_the_audio_thread(rig):
    await rig.play(song("A"), song("B"))
    rig.deck.finish()
    await asyncio.to_thread(rig.output.pump)
    await settle()
    assert rig.player.current.track.title == "B"


def test_end_after_the_loop_closed_is_silent(caplog):
    rig = Rig()
    asyncio.run(rig.play(song("A")))
    rig.deck.finish()
    rig.output.pump()
    assert caplog.text == ""


async def test_skip_while_preparing_ignores_late_result(rig):
    a, b = song("A"), song("B")
    late = rig.resolver.results["yt:A"] = held()
    await rig.play(a, b)
    assert rig.player.skip(VELI) is a
    if not late.done():
        late.set_result(stream_of(a.track))
    await settle()
    assert rig.player.current is b and rig.player.state is State.PLAYING
    assert [deck.key for deck in rig.decks] == ["yt:B"]
    assert rig.ends == [("A", "skipped")]


async def test_result_that_arrived_just_before_the_skip_is_ignored(rig):
    a, b = song("A"), song("B")
    result = rig.resolver.results["yt:A"] = held()
    await rig.play(a, b)
    result.set_result(stream_of(a.track))
    rig.player.skip(VELI)  # before the loader could look at it
    await settle()
    assert [deck.key for deck in rig.decks] == ["yt:B"]


async def test_resolver_that_ignores_cancelling_changes_nothing(rig, monkeypatch):
    a, b = song("A"), song("B")
    answer = held()

    async def stubborn(track, priority, op):
        if track.key == "yt:A":
            try:
                await answer
            except asyncio.CancelledError:
                pass
        return stream_of(track)

    monkeypatch.setattr(rig.resolver, "resolve", stubborn)
    await rig.play(a, b)
    rig.player.skip(VELI)
    await settle()
    assert a.stream is None and [deck.key for deck in rig.decks] == ["yt:B"]


async def test_deck_that_ignores_cancelling_is_not_played(rig, monkeypatch):
    async def stubborn(deck, timeout=15.0):
        if deck.key == "yt:A":
            try:
                await held()
            except asyncio.CancelledError:
                pass

    monkeypatch.setattr(FakeDeck, "prime", stubborn)
    await rig.play(song("A"), song("B"))
    rig.player.skip(VELI)
    await settle()
    assert rig.decks[0].closed and rig.deck is rig.decks[1]


async def test_skip_while_waiting_for_audio_closes_the_deck(rig):
    rig.outcomes = [held()]
    await rig.play(song("A"), song("B"))
    rig.player.skip(VELI)
    await settle()
    assert rig.decks[0].closed and rig.deck is rig.decks[1]


async def test_skip_records_who_skipped(rig):
    await rig.play(song("A"))
    rig.deck.play(3)
    rig.player.skip(VELI)
    (ended,) = rig.of_kind("play_ended")
    assert (ended.data["by_id"], ended.data["by_name"]) == (7, "Veli")
    assert (ended.data["reason"], ended.data["listened"]) == ("skipped", 3.0)
    assert rig.player.state is State.IDLE


async def test_song_loop_is_a_new_play_each_time(rig):
    a = song("A", duration=5)
    await rig.play(a)
    rig.player.set_loop("song")
    await rig.finish(at=1)
    assert rig.player.current is a and rig.player.state is State.PLAYING
    await rig.finish(at=2)
    assert [e.data["listened"] for e in rig.of_kind("play_ended")] == [1.0, 2.0]
    assert len(rig.of_kind("track_started")) == 3


async def test_events_are_sent_after_the_state_changed(rig):
    await rig.play(song("A"), song("B"))
    seen = []
    rig.bus.subscribe(lambda e: seen.append((e.kind, rig.player.state, rig.player.current)))
    rig.player.skip(VELI)
    b = rig.player.current
    assert seen == [
        (kind, State.PREPARING, b) for kind in ("play_ended", "track_preparing", "player_changed")
    ]


# --- Pausing ---


async def test_add_while_paused_only_queues(rig):
    b = song("B")
    await rig.play(song("A"))
    rig.player.pause()
    rig.player.add([b])
    await settle()
    assert rig.player.state is State.PAUSED and rig.player.queue.items == [b]
    assert len(rig.decks) == 1


async def test_pause_and_resume(rig):
    await rig.play(song("A"))
    with pytest.raises(UserError):
        rig.player.resume()
    rig.player.pause()
    assert rig.output.paused
    with pytest.raises(UserError):
        rig.player.pause()
    rig.player.resume()
    assert not rig.output.paused and rig.player.state is State.PLAYING


@pytest.mark.parametrize("action", ["skip", "previous", "end"])
async def test_next_song_plays_although_paused(rig, action):
    await rig.play(song("A"), song("B"), song("C"))
    await rig.finish()
    assert rig.player.current.track.title == "B"
    if action == "end":  # the last frame was read just before the pause
        rig.deck.finish()
        rig.output.pump()
    rig.player.pause()
    if action == "skip":
        rig.player.skip(VELI)
    elif action == "previous":
        rig.player.previous()
    await settle()
    assert rig.player.current.track.title == ("A" if action == "previous" else "C")
    assert rig.player.state is State.PLAYING and not rig.output.paused


async def test_resume_from_idle_with_queue(rig):
    a = song("A")
    await rig.player.attach(rig.output)
    rig.player.queue.add([a])
    rig.player.resume()
    await settle()
    assert rig.player.state is State.PLAYING and rig.player.current is a


async def test_actions_without_a_song_are_user_errors(rig):
    player = rig.player

    async def check_all():
        for action in (lambda: player.skip(VELI), player.pause, player.resume, player.previous):
            with pytest.raises(UserError):
                action()
        with pytest.raises(UserError):
            player.stop()
        with pytest.raises(UserError):
            await player.seek(5)

    await check_all()
    await player.attach(rig.output)
    await check_all()
    await player.detach()
    player.add([song("A")])
    with pytest.raises(UserError):  # songs, but nowhere to play them
        player.resume()


async def test_pause_seek_and_resume_while_preparing_are_user_errors(rig):
    rig.outcomes = [held()]
    await rig.play(song("A"))
    for action in (rig.player.pause, rig.player.resume):
        with pytest.raises(UserError):
            action()
    with pytest.raises(UserError):
        await soon(rig.player.seek(5))
    assert rig.player.state is State.PREPARING


# --- Stopping ---


async def test_stop_during_preparing(rig):
    a = song("A")
    late = rig.resolver.results["yt:A"] = held()
    await rig.play(a, song("B"))
    rig.player.stop()
    if not late.done():
        late.set_result(stream_of(a.track))
    await settle()
    assert rig.player.state is State.IDLE and rig.player.queue.items == []
    assert rig.decks == [] and rig.output.calls == []
    assert rig.ends == [("A", "stopped")]


async def test_stop_by_a_subscriber_when_the_details_arrive(rig):
    rig.resolver.results["yt:A"] = stream_of(Track("yt:A", "A (Official)", "Singer", 200))

    def stop(event):
        current = rig.player.current
        if event.kind == "player_changed" and current and current.track.artist:
            rig.player.stop()

    rig.bus.subscribe(stop)
    await rig.play(song("A"))
    assert rig.player.state is State.IDLE and rig.decks == []


@pytest.mark.parametrize("loop", ["off", "song", "queue"])
async def test_stop_clears_everything(rig, loop):
    await rig.play(song("A"), song("B"))
    rig.player.set_loop(loop)
    rig.player.stop()
    await settle()
    assert rig.player.state is State.IDLE and rig.player.current is None
    assert rig.player.queue.items == [] and rig.output.calls == ["start", "stop"]
    assert rig.ends == [("A", "stopped")]


async def test_stop_without_a_song_clears_the_queue(rig):
    rig.player.add([song("A")])
    rig.player.stop()
    assert rig.player.queue.items == [] and rig.of_kind("play_ended") == []


# --- Going back ---


async def test_previous_restarts_after_five_seconds(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    await rig.finish()
    rig.deck.play(5.5)
    assert rig.player.previous() is b
    await settle()
    assert rig.player.current is b and rig.player.position == 0.0
    assert rig.ends == [("A", "ended")]
    rig.deck.play(2)
    rig.player.skip(VELI)
    assert rig.of_kind("play_ended")[-1].data["listened"] == 7.5  # one play


async def test_previous_within_five_seconds_goes_back(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    await rig.finish()
    rig.deck.play(5)
    assert rig.player.previous() is a
    await settle()
    assert rig.player.current is a and rig.player.queue.items == [b]
    assert rig.ends == [("A", "ended"), ("B", "back")]


async def test_previous_twice_goes_back_even_if_the_restart_is_still_loading(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    await rig.finish()
    rig.deck.play(60)
    rig.outcomes = [held()]
    rig.player.previous()
    await settle()
    assert rig.player.previous() is a
    await settle()
    assert rig.player.current is a


async def test_previous_without_history_is_a_user_error(rig):
    a = song("A")
    await rig.play(a)
    with pytest.raises(UserError):
        rig.player.previous()
    assert rig.player.current is a and rig.player.state is State.PLAYING


async def test_previous_while_idle_plays_the_last_song(rig):
    a = song("A")
    await rig.play(a)
    await rig.finish()
    assert rig.player.previous() is a
    await settle()
    assert rig.player.current is a and rig.player.state is State.PLAYING


async def test_previous_without_an_output_keeps_the_history(rig):
    a = song("A")
    await rig.play(a)
    rig.player.skip(VELI)
    await rig.player.detach()
    with pytest.raises(UserError):
        rig.player.previous()
    assert list(rig.player.queue.history) == [a]


async def test_restart_works_for_an_unknown_duration(rig):
    await rig.play(song("live", duration=None))
    rig.deck.play(60)
    rig.player.previous()
    await settle()
    assert rig.player.position == 0.0


# --- Seeking and filters ---


async def test_seek_keeps_playing_until_ready(rig):
    await rig.play(song("A"))
    old = rig.deck
    old.play(10)
    ready = held()
    rig.outcomes = [ready]
    seek = await background(rig.player.seek(100))
    assert rig.deck is old and rig.player.position == 10 and not seek.done()
    assert rig.player.state is State.PLAYING

    ready.set_result(None)
    await soon(seek)
    assert rig.player.position == 100 and old.closed
    assert rig.output.calls == ["start"]
    rig.deck.play(4)
    rig.player.skip(VELI)
    assert rig.of_kind("play_ended")[0].data["listened"] == 14.0


async def test_old_deck_end_is_ignored_after_seek(rig):
    a = song("A")
    await rig.play(a, song("B"))
    ready = held()
    rig.outcomes = [ready]
    seek = await background(rig.player.seek(100))
    ready.set_result(None)
    old = rig.deck
    while rig.deck is old:  # stop at the moment the new deck took over
        await asyncio.sleep(0)
    rig.player._on_end(old)
    await soon(seek)
    await settle()
    assert rig.player.current is a and rig.player.position == 100 and rig.ends == []


async def test_song_that_ends_during_a_seek_ended_normally(rig):
    b = song("B")
    await rig.play(song("A"), b)
    rig.outcomes = [held()]
    seek = await background(rig.player.seek(100))
    await rig.finish()
    await soon(seek)
    assert rig.player.current is b and rig.player.state is State.PLAYING
    assert rig.ends == [("A", "ended")] and rig.decks[1].closed


@pytest.mark.parametrize("action", ["skip", "stop", "detach"])
async def test_seek_returns_quietly_when_the_song_changes(rig, action):
    await rig.play(song("A"), song("B"))
    rig.outcomes = [held()]
    seek = await background(rig.player.seek(100))
    if action == "skip":
        rig.player.skip(VELI)
    elif action == "stop":
        rig.player.stop()
    else:
        await rig.player.detach()
    await settle()
    assert seek.done() and seek.exception() is None
    assert rig.decks[1].closed


async def test_latest_seek_wins(rig):
    await rig.play(song("A"))
    rig.outcomes = [held()]
    first = await background(rig.player.seek(50))
    await soon(rig.player.seek(120))
    await settle()
    assert first.done() and first.exception() is None
    assert rig.player.position == 120 and len(rig.open_decks) == 1


async def test_cancelled_caller_does_not_break_the_seek(rig):
    await rig.play(song("A"))
    ready = held()
    rig.outcomes = [ready]
    seek = await background(rig.player.seek(50))
    seek.cancel()
    await settle()
    ready.set_result(None)
    await settle()
    assert seek.cancelled() and rig.player.position == 50


@pytest.mark.parametrize("error", [DeckError("403"), RuntimeError("bug")])
async def test_failed_seek_keeps_the_old_deck(rig, error):
    await rig.play(song("A"))
    old = rig.deck
    old.play(10)
    rig.outcomes = [error]
    with pytest.raises(UserError):
        await soon(rig.player.seek(100))
    assert rig.deck is old and not old.closed and rig.player.position == 10
    assert rig.player.state is State.PLAYING and rig.of_kind("track_failed") == []


async def test_seek_limits(rig):
    await rig.play(song("A", duration=200))
    for target in (200, 201, float("nan")):
        with pytest.raises(UserError):
            await soon(rig.player.seek(target))
    await soon(rig.player.seek(-5))
    assert rig.player.position == 0.0
    rig.player.stop()

    rig.player.add([song("live", duration=None)])
    await settle()
    with pytest.raises(UserError):
        await soon(rig.player.seek(5))


async def test_seek_and_filter_keep_the_pause(rig):
    await rig.play(song("A"))
    rig.player.pause()
    await soon(rig.player.seek(100))
    await soon(rig.player.set_filter("8d"))
    assert rig.player.state is State.PAUSED and rig.output.paused
    assert rig.deck.position == 100 and rig.deck.filter == "8d"


async def test_filter_keeps_position(rig):
    await rig.play(song("A"))
    rig.deck.play(60)
    await soon(rig.player.set_filter("nightcore"))
    assert (rig.deck.start, rig.deck.speed) == (60, 1.25)
    assert rig.player.filter == "nightcore"
    rig.deck.play(10)
    assert rig.player.position == 72.5
    rig.player.skip(VELI)
    assert rig.of_kind("play_ended")[0].data["listened"] == 70.0


async def test_failed_filter_is_reverted(rig):
    await rig.play(song("A"))
    await soon(rig.player.set_filter("8d"))
    old = rig.deck
    rig.outcomes = [DeckError("no")]
    with pytest.raises(UserError):
        await soon(rig.player.set_filter("nightcore"))
    assert rig.player.filter == "8d" and rig.deck is old


async def test_filter_change_keeps_a_pending_seek(rig):
    await rig.play(song("A"))
    rig.outcomes = [held()]
    seek = await background(rig.player.seek(100))
    await soon(rig.player.set_filter("nightcore"))
    await settle()
    assert (rig.deck.start, rig.deck.filter) == (100, "nightcore") and seek.done()


async def test_failure_of_a_later_seek_reverts_the_pending_filter(rig):
    await rig.play(song("A"))
    rig.outcomes = [held(), DeckError("no")]
    change = await background(rig.player.set_filter("nightcore"))
    with pytest.raises(UserError):
        await soon(rig.player.seek(100))
    await settle()
    assert isinstance(change.exception(), UserError)
    assert rig.player.filter is None and rig.deck.filter is None


async def test_filter_while_idle_is_used_later(rig):
    await soon(rig.player.set_filter("nightcore"))
    assert rig.player.filter == "nightcore" and rig.decks == []
    await rig.play(song("A"))
    assert rig.deck.filter == "nightcore"


async def test_filter_while_preparing_restarts_preparing(rig):
    rig.outcomes = [held()]
    await rig.play(song("A"))
    await soon(rig.player.set_filter("nightcore"))
    await settle()
    assert rig.decks[0].closed and rig.deck.filter == "nightcore"
    assert rig.player.state is State.PLAYING
    assert len(rig.of_kind("track_preparing")) == len(rig.of_kind("track_started")) == 1


async def test_filter_restarts_a_song_of_unknown_duration(rig):
    await rig.play(song("live", duration=None))
    rig.deck.play(60)
    await soon(rig.player.set_filter("bassboost"))
    assert rig.player.position == 0.0


async def test_unknown_filter_changes_nothing(rig):
    with pytest.raises(ValueError):
        await soon(rig.player.set_filter("loud"))
    assert rig.player.filter is None


# --- Attaching and detaching ---


async def test_detach_returns_current_to_front(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    rig.deck.play(4)
    await rig.player.detach()
    assert rig.player.queue.items == [a, b] and rig.player.state is State.IDLE
    assert rig.output.calls == ["start", "stop", "close"]
    (ended,) = rig.of_kind("play_ended")
    assert (ended.data["reason"], ended.data["listened"]) == ("stopped", 4.0)
    assert list(rig.player.queue.history) == []

    await rig.player.attach(FakeOutput())
    await settle()
    assert rig.player.current is a and rig.player.state is State.PLAYING


async def test_detach_while_preparing_keeps_the_song(rig):
    a = song("A")
    rig.outcomes = [held()]
    await rig.play(a)
    await rig.player.detach()
    await settle()
    assert rig.player.queue.items == [a] and rig.open_decks == []
    assert rig.output.calls == ["close"]


async def test_detach_without_an_output_does_nothing(rig):
    await rig.player.detach()
    assert rig.events == []


async def test_output_that_cannot_close_does_not_block_detach(caplog):
    rig = Rig()
    rig.output = FakeOutput("close")
    await rig.play(song("A"))
    await rig.player.detach()
    assert rig.player.state is State.IDLE and "close failed" in caplog.text
    await rig.player.attach(FakeOutput())
    await settle()
    assert rig.player.state is State.PLAYING
    await rig.player.detach()


@pytest.mark.parametrize("state", list(State)[:4])
async def test_attach_replaces_the_output_without_losing_the_song(rig, state):
    a = song("A")
    ready = held()
    if state is State.PREPARING:
        rig.outcomes = [ready]
    await rig.play(*([] if state is State.IDLE else [a]))
    if state is State.PAUSED:
        rig.player.pause()
    assert rig.player.state is state

    old, new = rig.output, FakeOutput()
    await rig.player.attach(new)
    assert old.closed and old.mixer is None
    assert rig.player.state is state and rig.ends == []
    if state in (State.PLAYING, State.PAUSED):
        assert new.mixer is rig.player._mixer
    assert new.paused == (state is State.PAUSED)
    if state is State.PREPARING:
        ready.set_result(None)
        await settle()
        assert rig.player.state is State.PLAYING and new.mixer
    assert len(rig.open_decks) == (0 if state is State.IDLE else 1)


async def test_attach_does_not_start_autoplay_songs_by_itself(rig):
    """Whoever brings the bot back with /play wants to hear their own song."""
    a, b = song("A", autoplay=True), song("B")
    await rig.play(a)
    await rig.player.detach()
    rig.output = FakeOutput()
    await rig.player.attach(rig.output)
    await settle()
    assert rig.player.state is State.IDLE and rig.player.queue.items == [a]
    rig.player.add([b])
    await settle()
    assert rig.player.current is b and rig.player.queue.items == []


async def test_interrupted_autoplay_song_gives_way_to_songs_of_users(rig):
    a, b = song("A", autoplay=True), song("B")
    await rig.play(a)
    rig.player.add([b])
    await rig.player.detach()
    assert rig.player.queue.items == [b] and rig.ends == [("A", "stopped")]
    await rig.player.attach(FakeOutput())
    assert rig.player.current is b


# --- Broken outputs ---


def assert_voice_lost(rig, *queued):
    """The player let go of its output and kept every song."""
    player = rig.player
    assert (player.state, player.current, player.output) == (State.IDLE, None, None)
    assert player.queue.items == list(queued)
    assert rig.open_decks == [] and rig.of_kind("track_failed") == []
    (lost,) = rig.of_kind("voice_lost")
    assert (lost.level, lost.guild_id) == ("warning", 5)
    assert lost.data["error"].endswith("failed")
    assert len(rig.of_kind("play_ended")) == len(rig.of_kind("track_preparing"))
    return lost


async def test_output_that_cannot_start_keeps_the_whole_queue(rig):
    songs = [song(name) for name in "ABCDE"]
    rig.output = FakeOutput("start")
    await rig.play(*songs)
    assert_voice_lost(rig, *songs)
    assert rig.output.calls == ["close"] and rig.ends == [("A", "stopped")]

    await rig.player.attach(FakeOutput())
    await settle()
    assert rig.player.state is State.PLAYING and rig.player.current is songs[0]


@pytest.mark.parametrize("paused", [False, True])
async def test_attach_to_an_output_that_fails_keeps_the_song(rig, paused):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    rig.deck.play(3)
    if paused:
        rig.player.pause()
    new = FakeOutput("pause" if paused else "start")
    await rig.player.attach(new)
    await settle()
    assert_voice_lost(rig, a, b)
    assert rig.output.closed and new.closed and new.mixer is None
    assert rig.of_kind("play_ended")[0].data["listened"] == 3.0


async def test_programming_error_is_not_taken_for_a_lost_connection(rig):
    class Mistaken(FakeOutput):
        connected = property(lambda self: self.no_such_name, lambda self, value: None)

    await rig.play(song("A"))
    new = Mistaken()
    with pytest.raises(AttributeError):
        await rig.player.attach(new)
    assert rig.player.output is new and rig.of_kind("voice_lost") == []


@pytest.mark.parametrize("action", ["pause", "resume"])
async def test_pause_and_resume_on_a_broken_output(rig, action):
    a, b = song("A"), song("B")
    rig.output = FakeOutput(action)
    await rig.play(a, b)
    if action == "resume":
        rig.player.pause()
    with pytest.raises(UserError) as caught:
        getattr(rig.player, action)()
    await settle()
    assert str(caught.value) == assert_voice_lost(rig, a, b).message
    assert rig.output.closed and rig.ends == [("A", "stopped")]


async def test_skip_while_paused_on_a_broken_output(rig):
    b, c = song("B"), song("C")
    rig.output = FakeOutput("resume")
    await rig.play(song("A"), b, c)
    rig.player.pause()
    with pytest.raises(UserError) as caught:
        rig.player.skip(VELI)
    await settle()
    assert str(caught.value) == assert_voice_lost(rig, b, c).message
    assert rig.ends == [("A", "skipped"), ("B", "stopped")]


async def test_previous_while_paused_on_a_broken_output(rig):
    a, b = song("A"), song("B")
    rig.output = FakeOutput("resume")
    await rig.play(a, b)
    await rig.finish()
    rig.player.pause()
    with pytest.raises(UserError):
        rig.player.previous()
    await settle()
    assert_voice_lost(rig, a, b)


async def test_song_end_while_paused_on_a_broken_output(rig):
    b = song("B")
    rig.output = FakeOutput("resume")
    await rig.play(song("A"), b)
    rig.deck.finish()
    rig.output.pump()
    rig.player.pause()
    await settle()
    assert_voice_lost(rig, b)


@pytest.mark.parametrize("action", ["end", "skip", "stop", "detach", "attach"])
async def test_output_that_cannot_stop_changes_nothing_else(rig, action, caplog):
    a = song("A")
    rig.output = FakeOutput("stop")
    await rig.play(a)
    if action == "end":
        await rig.finish()
    elif action == "skip":
        rig.player.skip(VELI)
    elif action == "stop":
        rig.player.stop()
    elif action == "detach":
        await rig.player.detach()
    else:
        new = FakeOutput()
        await rig.player.attach(new)
        assert rig.player.state is State.PLAYING and rig.ends == []
        assert new.mixer is rig.player._mixer and rig.output.closed
    if action != "attach":
        assert rig.player.state is State.IDLE and len(rig.ends) == 1
    if action == "detach":
        assert rig.output.closed and rig.player.output is None
        assert rig.player.queue.items == [a]
    assert "stop failed" in caplog.text and rig.of_kind("voice_lost") == []


async def test_output_that_never_closes_is_given_up(rig, monkeypatch, caplog):
    monkeypatch.setattr("eca_bot.player.connection.CLOSE_TIMEOUT", 0.01)
    rig.output.close = held
    await rig.play(song("A"))
    await soon(rig.player.detach())
    assert "did not close" in caplog.text


async def test_song_added_by_a_subscriber_during_detach_is_queued(rig):
    a, b, c = song("A"), song("B"), song("C")
    await rig.play(a, b)
    rig.bus.subscribe(lambda e: rig.player.add([c]) if e.kind == "play_ended" else None)
    await rig.player.detach()
    await settle()
    assert rig.player.state is State.IDLE and rig.player.queue.items == [a, b, c]


# --- Settings ---


async def test_defaults(rig):
    player = rig.player
    assert (player.volume, player.crossfade, player.normalize, player.autoplay) == (
        50,
        6,
        True,
        False,
    )
    assert player._mixer.volume == 0.5 and player.filter is None


async def test_settings_are_checked_and_announced(rig):
    player = rig.player
    player.set_volume(80)
    player.set_crossfade(0)
    player.set_autoplay(True)
    player.set_loop("queue")
    assert (player.volume, player._mixer.volume, player.crossfade) == (80, 0.8, 0)
    assert player.autoplay is True and player.queue.loop == "queue"
    assert [e.kind for e in rig.events] == ["player_changed"] * 4

    for change, value in (
        (player.set_volume, 101),
        (player.set_volume, -1),
        (player.set_crossfade, 13),
        (player.set_crossfade, -1),
        (player.set_loop, "all"),
    ):
        with pytest.raises(ValueError):
            change(value)
    assert (player.volume, player.crossfade, player.queue.loop) == (80, 0, "queue")
    assert len(rig.events) == 4


# --- Everything at once ---


async def random_run(seed, steps):
    """Random calls against random outcomes. `expected` says, from the events alone, which
    songs of users the player must still have. Songs from autoplay may go at any time."""
    rng = random.Random(seed)
    rig = Rig()
    player = rig.player
    pending = []  # futures of resolves, searches and decks that are held back
    waiters = []
    known = {}  # item id -> item, for everything that was added or played
    expected = set()
    clearing = going_back = halted = False
    counts = {"plays": 0, "open": 0, "fades": 0, "put back": 0, "kept idle": 0, "repeats": 0}
    failures = []  # [item, is it worth another try] of every play that failed
    broken_search = None  # the seed and the time, in plays, of a search that raised
    wrong = []  # the bus swallows what a subscriber raises
    outputs = []

    def outcome(error):
        roll = rng.random()
        if roll < 0.15:
            return error
        if roll < 0.5:
            future = held()
            pending.append((future, error))
            return future
        return None

    async def answer(error):
        result = outcome(error)
        if isinstance(result, asyncio.Future):
            result = await result
        if result:
            raise result

    async def resolve(track, priority, op):
        await answer(YouTubeError(rng.choice(["network", "network", "unavailable"]), "x"))
        return stream_of(track, rng.choice([None, 0]))

    async def related(video_id, limit, priority):
        nonlocal broken_search
        now = (video_id, len(rig.of_kind("play_ended")))
        if now == broken_search:
            wrong.append("searched again before the song was over")
        counts["repeats"] += broken_search is not None and broken_search[0] == video_id
        try:
            await answer(YouTubeError("network", "x"))
        except YouTubeError:
            broken_search = now
            raise
        found = [song(f"r{rng.randrange(400)}", rng.choice([200, 200, 20])) for _ in range(3)]
        return [item.track for item in found]

    make_deck = rig.make_deck

    def random_deck(stream, **options):
        if rng.random() < 0.05:
            raise DeckError("cannot start")
        rig.outcomes = [outcome(DeckError("x", empty=rng.random() < 0.5))]
        return make_deck(stream, **options)

    rig.resolver.resolve = resolve
    rig.resolver.related = related
    player._loads._make_deck = random_deck

    load = player._mixer.load

    def load_and_count(deck, fade=0.0):
        counts["fades"] += fade > 0
        load(deck, fade)

    player._mixer.load = load_and_count

    def may_have_ended(deck):
        duration = deck.stream.track.duration
        if duration is None:
            return deck.ended
        longest_fade = 12 * 1.25
        # Another deck may have found that nothing is left: it began there, or was over there too.
        others = [d for d in rig.decks if d is not deck and d.key == deck.key]
        if deck.ended and any(
            deck.position in (other.start, other.ended and other.position) for other in others
        ):
            return True
        return duration - deck.position <= (10 if deck.ended else longest_fade)

    def forget_failures(*items):
        for failure in failures:
            if not items or failure[0] in items:
                failure[1] = False

    def follow(event):
        nonlocal halted
        if event.kind in ("track_preparing", "track_started") and not counts["open"]:
            counts["plays"] += 1
            counts["open"] += 1
            halted = False
            item = known.setdefault(event.op, player.current)
            forget_failures(item)  # this is its other try
            if not item.autoplay and item not in expected and not going_back:
                wrong.append("played an item that was gone")
            expected.add(item)
        elif event.kind == "playback_halted":
            halted = True
            ends = [e.data["reason"] for e in rig.of_kind("play_ended")]
            if [r for r in ends if r in ("ended", "failed")][-3:] != ["failed"] * 3:
                wrong.append("halted without three failures")
            back = [item for item, worth_it in failures[-3:] if worth_it]
            if not all(item.autoplay for item in back + player.queue.items):
                back = [item for item in back if not item.autoplay]
            if player.queue.items[: len(back)] != back:
                wrong.append("a halt lost songs, or mixed them up")
            counts["put back"] += len(back)
            expected.update(back)
        elif event.kind == "autoplay_failed":
            if player._state is not State.IDLE:
                wrong.append("told that autoplay failed while there is music")
        elif event.kind == "track_failed":
            failures.append([known[event.op], event.message != TEXTS["unavailable"]])
        elif event.kind == "play_ended":
            counts["open"] -= 1
            item = known[event.op]
            reason, loop = event.data["reason"], player.queue.loop
            if reason == "ended":
                ends = [e for e in rig.of_kind("play_ended") if e.data["reason"] == "ended"]
                over = [d for d in rig.decks if d.key == item.track.key and may_have_ended(d)]
                if sum(e.op == item.id for e in ends) > len(over):
                    wrong.append("ended without a deck that ended")
            stays = (
                reason == "back"
                or (reason == "stopped" and not clearing)
                or (reason == "ended" and loop == "song")
                or (reason in ("ended", "skipped") and loop == "queue" and not item.autoplay)
            )
            if not stays:
                expected.discard(item)
            users_wait = not all(i.autoplay for i in player.queue.items)
            if reason == "stopped" and item.autoplay and users_wait and item in player.queue.items:
                wrong.append("an interrupted autoplay song is in the way")

    rig.bus.subscribe(follow)

    def add():
        items = [
            song(str(len(known) + n), rng.choice([200, 200, 200, 200, 20, None]))
            for n in range(rng.choice([1, 1, 3]))
        ]
        known.update((item.id, item) for item in items)
        expected.update(items)
        player.add(items)
        assert not any(item.autoplay for item in player.queue.items), "user songs come first"

    def previous():
        nonlocal going_back
        going_back = True
        try:
            player.previous()
        finally:
            going_back = False

    def stop():
        nonlocal clearing
        clearing = True
        try:
            player.stop()
            expected.clear()
        finally:
            clearing = False

    def clear():
        """The current song stays."""
        forget_failures()
        player.clear()
        expected.intersection_update({player.current})

    def set_autoplay():
        nonlocal broken_search
        on = rng.random() < 0.8
        player.set_autoplay(on)
        if not on:  # that makes it forget
            broken_search = None

    async def attach():
        if player.output is not None and rng.random() < 0.8:
            return
        waiting, first = player.queue.items, player.output is None
        only_autoplay = waiting and all(item.autoplay for item in waiting)
        rig.output = FakeOutput()
        rig.output.connected = rng.random() < 0.9
        rig.output.fails = lambda method: rng.random() < 0.04
        outputs.append(rig.output)
        await player.attach(rig.output)
        if first and only_autoplay:
            assert player.current is None, "autoplay started by itself"
            counts["kept idle"] += 1

    def let_go():
        if pending:
            future, error = pending.pop(rng.randrange(len(pending)))
            if not future.done():
                future.set_result(rng.choice([None, None, error]))

    def heard():
        """The deck the audio thread is reading, if it is."""
        return rig.deck if rig.output.mixer and not rig.output.paused else None

    def end():
        if deck := heard():
            deck.finish(rng.choice([None, deck.position]), clean=rng.random() < 0.5)
            rig.output.pump()

    def end_and_pause():
        end()
        player.pause()

    def listen(seconds):
        """The song goes on, the clock too."""
        deck = heard()
        if deck and rig.output.connected:
            duration = deck.stream.track.duration
            if duration is not None and deck.position + seconds * deck.speed >= duration:
                deck.finish()
            else:
                deck.play(seconds)
            rig.output.pump()
        rig.clock += seconds
        player.tick()

    def approach():
        """Go one step closer to the end, where the next song is prepared and faded in."""
        deck = heard()
        if deck and deck.stream.track.duration:
            left = (deck.stream.track.duration - deck.position) / deck.speed
            listen(left - next((step for step in (50, 14, 5, 2) if step < left - 0.1), left))

    def stall():
        """Time goes by without sound, with or without anybody asking for it."""
        read = rng.random() < 0.8
        for _ in range(2):
            if read:
                rig.output.pump()
            rig.clock += rng.choice([5, 16])
            player.tick()

    def disconnect():
        rig.output.connected = False
        player.tick()

    def reconnect():
        rig.output.connected = True
        player.tick()

    def outage():
        rig.output.connected = False
        for _ in range(3):
            rig.clock += rng.choice([1, 25, 40])
            player.tick()

    def kick():
        rig.output.alive = False
        player.tick()

    def normalize():
        player.normalize = not player.normalize

    actions = [
        (add, 3),
        (let_go, 18),
        (end, 2),
        (end_and_pause, 1),
        (lambda: listen(rng.choice([0.5, 5, 35])), 6),
        (approach, 14),
        (stall, 0.4),
        (disconnect, 0.5),
        (reconnect, 5),
        (outage, 0.2),
        (kick, 0.2),
        (lambda: player.skip(VELI), 2),
        (previous, 2),
        (stop, 0.3),
        (clear, 0.3),
        (player.pause, 1.5),
        (player.resume, 5),
        (lambda: player.set_loop(rng.choice(["off", "off", "song", "queue"])), 1),
        (lambda: player.seek(rng.choice([0, 50, 160, 199, 300])), 3),
        (lambda: player.set_filter(rng.choice([None, "nightcore", "8d"])), 2),
        (normalize, 0.5),
        (lambda: player.set_crossfade(rng.choice([0, 6, 12])), 1),
        (set_autoplay, 1),
        (attach, 8),
        (player.detach, 0.2),
    ]
    calls, weights = zip(*actions, strict=True)

    async def quietly(work):
        try:
            await work
        except UserError:
            pass

    def check_loads(deck):
        loads = [load for load in (player._loads.current, player._loads.next) if load]
        running = [load for load in loads if load.running]
        tasks = [t for t in asyncio.all_tasks() if t.get_coro().__name__ == "_load"]
        assert len(tasks) == len(running), "a load that nobody waits for"
        prepared = player._loads.next.deck if player._loads.next else None
        owned = [d for d in (deck, player._mixer._outgoing, prepared) if d]
        unowned = [d for d in rig.open_decks if d not in owned]
        assert len(unowned) <= len(running), "a deck was left open"
        assert not any(d.closed for d in owned)

    async def check():
        await settle(12)
        if player.state is State.PLAYING:
            rig.output.pump()
            await settle(12)
            assert player.state is not State.PLAYING or not rig.deck.ended, "stuck at the end"
        assert not player._mixer._ended, "an end that was reported is still waiting"
        assert wrong == []
        current, deck, state = player.current, rig.deck, player._state
        have = player.queue.items + ([current] if current else [])
        assert len(have) == len(set(have)), "duplicated"
        assert {i for i in have if not i.autoplay} == {i for i in expected if not i.autoplay}

        assert counts["open"] == (current is not None)
        assert len(rig.of_kind("play_ended")) == counts["plays"] - counts["open"]
        check_loads(deck)
        if player._loads.current is None:
            assert deck is None or deck.filter == player.filter

        attached, connected = player.output is not None, rig.output.connected
        assert (state is State.IDLE) == (current is None)
        assert (state in (State.PLAYING, State.PAUSED)) == (deck is not None)
        assert player.state is (State.RECONNECTING if current and not connected else state)
        if state is State.PREPARING:
            assert player._loads.current is not None, "nobody is preparing the song"
        if deck:
            assert deck.key == current.track.key
            assert rig.output.mixer is player._mixer or not connected
            assert not rig.output.mixer or rig.output.paused == (state is State.PAUSED)
        if state is State.IDLE:
            assert player._loads.next is None and rig.output.mixer is None
            # After a halt, and with autoplay songs alone, somebody has to ask for it.
            users_wait = any(not item.autoplay for item in player.queue.items)
            assert not attached or halted or not users_wait, "queued but never plays"
        if not attached:
            assert state is State.IDLE and not player._autoplay.searching

    for _ in range(steps):
        for action in rng.choices(calls, weights, k=rng.choice([1, 1, 2, 3])):
            try:
                result = action()
                if asyncio.iscoroutine(result):
                    waiters.append(asyncio.create_task(quietly(result)))
                    if rng.random() < 0.5:
                        await asyncio.sleep(0)
            except UserError:
                pass
        await check()

    while pending:
        let_go()
        await check()
    await settle()
    assert all(task.done() for task in waiters), "a caller waits forever"
    for task in waiters:
        task.result()
    assert player._state is not State.PREPARING
    await player.detach()
    await settle()
    assert rig.open_decks == []
    listened = sum(event.data["listened"] for event in rig.of_kind("play_ended"))
    assert listened == pytest.approx(
        sum(deck.heard for deck in rig.decks), abs=0.01 * counts["plays"]
    )
    assert all(output.closed and output.mixer is None for output in outputs)
    reasons = [event.data["reason"] for event in rig.of_kind("play_ended")]
    assert all(reasons.count(reason) > 5 for reason in ("ended", "skipped", "failed", "back"))
    seen = {event.kind for event in rig.events}
    assert seen > {"voice_lost", "voice_reconnecting", "track_retry", "track_resumed"}
    assert seen > {"playback_halted", "autoplay_failed"}
    assert counts["fades"] > 5, "too few fades to say anything"
    assert counts["put back"] > 0, "too few halts to say anything"
    assert any(item.autoplay for item in known.values())
    return counts


@pytest.mark.parametrize("seed", range(4))
async def test_random_calls_keep_everything_consistent(seed):
    assert (await random_run(seed, steps=5000))["plays"] > 500
