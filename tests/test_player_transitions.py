"""How one song follows another: prepared in advance, faded, or chosen by autoplay."""

import asyncio
import sys
import time
from pathlib import Path

import pytest
from fakes import FakeOutput, Rig, settle, song, stream_of

from eca_bot.core.errors import UserError
from eca_bot.model import Priority, Requester, Track
from eca_bot.player.audio import DeckError
from eca_bot.player.player import State
from eca_bot.youtube.client import YouTube
from eca_bot.youtube.errors import YouTubeError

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


def tracks(*names, duration=200):
    return [Track(f"yt:{name}", name, duration=duration) for name in names]


def fading(rig):
    """(the deck that fades out, the length of the fade)"""
    mixer = rig.player._mixer
    return mixer._outgoing, mixer._steps / 50


def resolved(rig):
    return [(key, priority) for key, priority, _ in rig.resolver.calls]


# --- Preparing ---


async def test_next_url_prefetched_45s_before(rig):
    b = song("B")
    await rig.play(song("A"), b)
    await rig.reach(51.5)
    assert len(rig.resolver.calls) == 1
    await rig.reach(51)
    assert rig.resolver.calls[1:] == [("yt:B", Priority.PREFETCH, b.id)]
    assert b.stream is not None and len(rig.decks) == 1
    await rig.reach(16.5)
    assert len(rig.decks) == 1
    await rig.reach(16)
    assert [deck.key for deck in rig.decks] == ["yt:A", "yt:B"]
    await rig.tick()
    assert len(rig.resolver.calls) == len(rig.decks) == 2 and rig.deck is rig.decks[0]


async def test_stored_address_is_not_fetched_again(rig):
    b = song("B")
    b.stream = stream_of(b.track, time.time() + 5000)
    await rig.play(song("A"), b)
    await rig.reach(40)
    await rig.reach(10)
    assert len(rig.resolver.calls) == 1 and rig.decks[1].stream is b.stream


async def test_expired_url_is_refetched(rig):
    b = song("B")
    b.stream = stream_of(b.track, time.time() + 500)
    await rig.play(song("A"), b)
    await rig.reach(50)
    assert resolved(rig)[1:] == [("yt:B", Priority.PREFETCH)]


async def test_failed_preparation_is_left_to_the_normal_load(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    rig.resolver.results["yt:B"] = YouTubeError("network", "x")
    for remaining in (50, 40, 14, 5):
        await rig.reach(remaining)
    assert len(rig.resolver.calls) == 2 and rig.player.current is a
    assert rig.of_kind("track_failed") == rig.of_kind("track_retry") == []

    del rig.resolver.results["yt:B"]
    rig.outcomes = [DeckError("x")]
    await rig.finish()
    assert rig.player.current is b and rig.player.state is State.PLAYING
    assert len(rig.of_kind("track_retry")) == 1


async def test_failed_preparation_drops_the_address(rig):
    await rig.play(song("A"), song("B"))
    rig.outcomes = [DeckError("403")]
    await rig.reach(14)
    assert resolved(rig)[1:] == [("yt:B", Priority.PREFETCH)]
    await rig.finish()
    assert resolved(rig)[2:] == [("yt:B", Priority.NOW)]
    assert rig.title == "B" and rig.of_kind("track_retry") == []


@pytest.mark.parametrize("remaining", [50, 14])
@pytest.mark.parametrize("action", ["skip", "end"])
async def test_song_that_starts_goes_on_with_its_running_preparation(rig, remaining, action):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    answer = rig.resolver.results["yt:B"] = held()
    await rig.reach(remaining)
    if action == "skip":
        rig.player.skip(VELI)
    else:
        await rig.finish()
    assert rig.player.current is b and rig.player.state is State.PREPARING
    answer.set_result(stream_of(b.track))
    await settle()
    assert rig.player.state is State.PLAYING and rig.deck.key == "yt:B"
    assert len(rig.resolver.calls) == len(rig.decks) == 2


class Browsing:
    """The real client with a fake worker. Somebody browses, which goes on until `go` exists, and
    three more searches wait."""

    def __init__(self, rig, folder, slots):
        fake = [sys.executable, "-I", "-S", str(Path(__file__).with_name("fake_worker.py"))]
        self.rig, self.go = rig, folder / "go"
        self.youtube = YouTube(rig.bus, command=fake, timeout=10.0, slots=slots)
        rig.player._loads._resolver = rig.player._autoplay._resolver = self.youtube

    async def start(self, *waiting):
        """A plays, and `waiting` come after it."""
        a = song("A")
        a.stream = stream_of(a.track, time.time() + 5000)
        await self.rig.play(a, *waiting)
        texts = (f"wait-for:{self.go}", "1", "2", "3")
        self.found = [asyncio.create_task(self.youtube.find(text, "songs")) for text in texts]
        await self.until(lambda: self.youtube.jobs)

    @staticmethod
    async def until(condition):
        async with asyncio.timeout(10):
            while not condition():
                await asyncio.sleep(0.005)

    @property
    def waiting(self):
        """The most urgent job that waits."""
        return min(self.youtube._queue)

    def started(self, name):
        """The ops of all jobs of this name that were started."""
        started = self.rig.of_kind("youtube_job_started")
        return [event.op for event in started if event.data["name"] == name]


@pytest.fixture
async def browsing(rig, tmp_path):
    made = []

    async def start(*waiting, slots=2):
        made.append(Browsing(rig, tmp_path, slots))
        await made[0].start(*waiting)
        return made[0]

    yield start
    for one in made:
        await rig.player.detach()
        await one.youtube.close()
        await asyncio.gather(*one.found, return_exceptions=True)


async def end_song(rig, action):
    if action == "skip":
        rig.player.skip(VELI)
    else:
        await rig.finish()


@pytest.mark.parametrize("action", ["skip", "end"])
async def test_song_that_starts_does_not_wait_for_browsing(rig, browsing, action):
    b = song("B")
    held_up = await browsing(b)
    await rig.reach(40)
    assert (held_up.waiting.callers, held_up.waiting.priority) == (1, Priority.PREFETCH)
    await end_song(rig, action)
    assert rig.player.current is b
    await held_up.until(lambda: rig.player.state is State.PLAYING)
    assert held_up.started("find") == [None]
    assert held_up.started("resolve") == [b.id] and len(rig.decks) == 2


async def test_song_that_became_urgent_can_still_be_cancelled(rig, browsing):
    held_up = await browsing(song("B"), slots=1)
    await rig.reach(40)
    rig.player.skip(VELI)
    await settle()
    assert (held_up.waiting.callers, held_up.waiting.priority) == (1, Priority.NOW)
    rig.player.stop()
    await settle()
    held_up.go.touch()
    await asyncio.gather(*held_up.found)
    assert held_up.started("resolve") == []


@pytest.mark.parametrize("action", ["skip", "end"])
@pytest.mark.parametrize("searched_before", [False, True])
async def test_autoplay_does_not_wait_for_browsing(rig, browsing, action, searched_before):
    """Neither its search nor the song that it found."""
    rig.player.set_autoplay(True)
    held_up = await browsing()
    if searched_before:
        await rig.reach(40)
        assert (held_up.waiting.name, held_up.waiting.priority) == ("related", Priority.PREFETCH)
        # Until the music stops, the slot is for others.
        assert await held_up.youtube.resolve(Track("yt:C", "C"), Priority.NOW, "now")
        assert held_up.started("related") == []
    await end_song(rig, action)
    assert rig.player.state is State.IDLE
    await held_up.until(lambda: rig.player.state is State.PLAYING)
    pick = rig.player.current
    assert pick.autoplay and held_up.started("find") == [None]
    assert len(held_up.started("related")) == 1
    assert held_up.started("resolve") == ["now"] * searched_before + [pick.id]


async def test_autoplay_search_goes_before_browsing_during_a_song(rig, browsing):
    rig.player.set_autoplay(True)
    held_up = await browsing()
    await rig.reach(40)
    held_up.go.touch()
    await asyncio.gather(*held_up.found)
    names = [event.data["name"] for event in rig.of_kind("youtube_job_started")]
    assert names[:2] == ["find", "related"]


async def test_song_that_starts_waits_for_the_deck_being_prepared(rig):
    await rig.play(song("A"), song("B"))
    ready = held()
    rig.outcomes = [ready]
    await rig.reach(14)
    rig.player.skip(VELI)
    await settle()
    assert rig.player.state is State.PREPARING
    ready.set_result(None)
    await settle()
    assert rig.deck is rig.decks[1] and rig.player.state is State.PLAYING


async def test_preparation_that_fails_after_its_song_started_is_retried(rig):
    await rig.play(song("A"), song("B"))
    ready = held()
    rig.outcomes = [ready]
    await rig.reach(14)
    rig.player.skip(VELI)
    ready.set_result(DeckError("403"))
    await settle()
    assert rig.title == "B" and rig.player.state is State.PLAYING
    assert len(rig.of_kind("track_retry")) == 1


async def test_skip_uses_the_prepared_deck_at_once(rig):
    await rig.play(song("A"), song("B"))
    await rig.reach(14)
    rig.player.skip(VELI)
    assert rig.player.state is State.PLAYING and rig.deck is rig.decks[1]
    assert rig.decks[0].closed and fading(rig) == (None, 0)
    assert [e.op for e in rig.of_kind("track_started")][1:] == [rig.player.current.id]
    await rig.finish(at=195)
    assert rig.ends == [("A", "skipped"), ("B", "ended")]


@pytest.mark.parametrize("works", [True, False])
@pytest.mark.parametrize("action", ["skip", "failed reload"])
async def test_prepared_song_starts_a_waiting_output(rig, action, works):
    """The song before broke off, and another output came before it was back."""
    a, b = song("A"), song("B")
    await rig.play(a, b)
    await rig.reach(14)
    ready = held()
    rig.outcomes = [ready]
    await rig.finish(at=189)
    new = rig.output = FakeOutput(*[] if works else ["start"])
    await rig.player.attach(new)
    if action == "failed reload":
        task = rig.player._loads.current.task
        ready.set_result(DeckError("403"))
        await settle()
        assert task.exception() is None
    elif works:
        rig.player.skip(VELI)
    else:
        with pytest.raises(UserError):
            rig.player.skip(VELI)
    if works:
        assert rig.player.current is b and new.calls == ["start"]
    else:
        assert rig.player.state is State.IDLE and rig.player.queue.items == [b]
        assert len(rig.of_kind("voice_lost")) == 1


async def test_song_skipped_by_a_subscriber_is_not_announced_as_playing(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b, song("C"))
    await rig.reach(14)
    rig.bus.subscribe(
        lambda e: rig.player.skip(VELI) if e.kind == "play_ended" and e.op == a.id else None
    )
    await rig.reach(6)
    assert rig.title == "C" and b.id not in [e.op for e in rig.of_kind("track_started")]


async def test_queue_change_discards_prepared_next(rig):
    b, c = song("B"), song("C")
    await rig.play(song("A"), b)
    await rig.reach(14)
    rig.player.queue.add_front(c)
    await rig.tick()
    assert rig.decks[1].key == "yt:B" and rig.decks[1].closed
    await rig.reach(6)
    assert rig.player.current is c and rig.player.queue.items == [b]


async def test_queue_change_right_before_the_end(rig):
    b, c = song("B"), song("C")
    await rig.play(song("A"), b)
    await rig.reach(14)
    rig.player.queue.add_front(c)
    await rig.finish()
    assert rig.player.current is c and rig.deck.key == "yt:C" and rig.decks[1].closed


@pytest.mark.parametrize("setting", ["filter", "normalize"])
async def test_changed_sound_discards_the_prepared_deck(rig, setting):
    await rig.play(song("A"), song("B"))
    await rig.reach(14)
    if setting == "filter":
        await rig.player.set_filter("8d")
    else:
        rig.player.set_normalize(False)
    rig.player.skip(VELI)
    await settle()
    assert rig.decks[1].closed and rig.deck.key == "yt:B"
    assert (rig.deck.filter, rig.deck.normalize) == (rig.player.filter, rig.player.normalize)


@pytest.mark.parametrize("ready", [True, False])
async def test_normalize_counts_from_the_next_song_on(rig, ready):
    await rig.play(song("A"), song("B"))
    playing = rig.deck
    if not ready:
        rig.outcomes = [asyncio.get_running_loop().create_future()]
    await rig.reach(14)
    prepared = rig.decks[1]
    rig.player.set_normalize(False)
    await settle()
    assert prepared.closed and prepared.normalize
    assert rig.deck is playing and not playing.closed and len(rig.decks) == 2
    await rig.reach(6)  # it is prepared again in time
    await rig.finish()
    assert rig.deck.key == "yt:B" and not rig.deck.normalize
    assert rig.ends == [("A", "ended")]


async def test_seek_back_closes_the_prepared_deck(rig):
    await rig.play(song("A"), song("B"))
    await rig.reach(14)
    prepared = rig.decks[1]
    await rig.player.seek(200 - 31)
    await rig.tick()
    assert not prepared.closed
    await rig.player.seek(200 - 32)
    await rig.tick()
    assert prepared.closed and rig.player._loads.next.deck is None
    await rig.reach(14)
    assert rig.decks[-1].key == "yt:B" and not rig.decks[-1].closed


@pytest.mark.parametrize("ready", [True, False])
@pytest.mark.parametrize("action", ["stop", "detach", "kick"])
async def test_prepared_deck_is_closed_when_playing_stops(rig, action, ready):
    await rig.play(song("A"), song("B"))
    rig.outcomes = [None if ready else held()]
    await rig.reach(14)
    assert len(rig.open_decks) == 2
    if action == "stop":
        rig.player.stop()
    elif action == "detach":
        await rig.player.detach()
    else:
        rig.output.alive = False
        rig.player.tick()
    await settle()
    assert rig.open_decks == [] and rig.player.state is State.IDLE


async def test_nothing_is_prepared_during_a_seek(rig):
    await rig.play(song("A"), song("B"))
    rig.outcomes = [held()]
    seek = asyncio.create_task(rig.player.seek(100))
    await settle()
    await rig.reach(5)
    assert len(rig.resolver.calls) == 1
    rig.player.stop()
    await seek


# --- Fading ---


async def test_crossfade_starts_at_remaining(rig):
    a, b = song("A"), song("B")
    await rig.play(a, b)
    await rig.reach(14)
    await rig.reach(6.5)
    assert rig.player.current is a
    old = rig.deck
    await rig.reach(6)
    assert rig.player.current is b and rig.player.state is State.PLAYING
    assert fading(rig) == (old, 6) and not old.closed
    assert rig.ends == [("A", "ended")]
    assert rig.of_kind("play_ended")[0].data["listened"] == 194.0
    old.finish()
    rig.output.pump()
    await settle()
    assert old.closed and rig.player.current is b and len(rig.ends) == 1


async def test_late_deck_gets_a_shorter_fade(rig):
    await rig.play(song("A"), song("B"))
    ready = held()
    rig.outcomes = [ready]
    await rig.reach(5)
    ready.set_result(None)
    await settle()
    await rig.reach(4)
    assert rig.title == "B" and fading(rig)[1] == 4


@pytest.mark.parametrize("first,second", [(25, 200), (200, 25)])
async def test_no_crossfade_under_30s_songs(rig, first, second):
    await rig.play(song("A", first), song("B", second))
    await rig.reach(14)
    await rig.reach(3)
    assert rig.title == "A"
    await rig.finish()
    assert rig.deck is rig.decks[1] and rig.player.state is State.PLAYING
    assert rig.ends == [("A", "ended")] and rig.decks[0].closed


async def test_song_of_unknown_length_is_faded_in(rig):
    await rig.play(song("A"), song("live", None))
    await rig.reach(14)
    await rig.reach(6)
    assert rig.title == "live"


async def test_without_crossfade_the_prepared_deck_follows_at_the_end(rig):
    await rig.play(song("A"), song("B"))
    rig.player.set_crossfade(0)
    await rig.reach(10)
    assert len(rig.decks) == 2
    await rig.reach(0)
    assert rig.title == "A"
    rig.deck.finish()
    rig.output.pump()
    await asyncio.sleep(0)
    assert rig.deck is rig.decks[1] and rig.player.state is State.PLAYING
    assert rig.output.calls == ["start"]


async def test_filter_speed_counts_in_remaining(rig):
    await rig.play(song("A"), song("B"))
    await rig.player.set_filter("nightcore")
    rig.deck.play((200 - 52 * 1.25) / 1.25)
    await rig.tick()
    assert len(rig.resolver.calls) == 1
    rig.deck.play(1)  # 51 s are left, although the position says 63.75
    await rig.tick()
    assert len(rig.resolver.calls) == 2
    await rig.reach(14)
    await rig.reach(6)
    assert rig.title == "B" and fading(rig)[1] == pytest.approx(6, abs=0.02)


async def test_song_loop_fades_into_itself(rig):
    a = song("A")
    await rig.play(a, song("B"))
    rig.player.set_loop("song")
    await rig.reach(14)
    old = rig.deck
    await rig.reach(6)
    assert rig.player.current is a and rig.deck is not old and fading(rig) == (old, 6)
    assert rig.ends == [("A", "ended")] and len(rig.of_kind("track_started")) == 2
    assert rig.queued == ["B"]


async def test_no_fade_while_paused_or_disconnected(rig):
    await rig.play(song("A"), song("B"))
    await rig.reach(14)
    rig.player.pause()
    rig.deck.play(10)
    await rig.tick()
    assert rig.title == "A"
    rig.player.resume()
    rig.output.connected = False
    await rig.tick()
    assert rig.title == "A"
    rig.output.connected = True
    await rig.tick()
    assert rig.title == "B"


# --- Autoplay ---


@pytest.fixture
def radio(rig):
    rig.player.set_autoplay(True)
    rig.resolver.radios["A"] = tracks("A", "X", "Y", "Z")
    return rig


async def test_autoplay_picks_unplayed_related(radio):
    rig = radio
    await rig.play(song("X", 5), song("A"))
    await rig.finish()
    await rig.reach(52)
    assert rig.resolver.searches == []
    await rig.reach(51)
    assert rig.resolver.searches == [("A", 25)]
    (pick,) = rig.player.queue.items
    assert pick.track.title == "Y"  # A and X were played
    assert pick.requester == Requester(0, "Autoplay") and pick.autoplay
    await rig.reach(14)
    await rig.reach(6)
    assert rig.player.current is pick and fading(rig)[1] == 6
    await rig.reach(50)
    assert rig.queued == ["Z"] and len(rig.resolver.searches) == 1  # the same pool


async def test_autoplay_forgets_songs_after_100_others(radio):
    rig = radio
    for name in ["X", *map(str, range(98)), "A"]:
        rig.player._autoplay.note_current(song(name))
    assert rig.player._autoplay._played.count("yt:X") == 1
    await rig.play(song("A"))  # the 101st
    await rig.reach(50)
    assert rig.queued == ["X"]


@pytest.mark.parametrize("how", ["ended", "skipped", "failed"])
async def test_autoplay_when_the_queue_runs_out(radio, how):
    rig = radio
    if how == "failed":
        rig.resolver.results["yt:A"] = YouTubeError("unavailable", "x")
    await rig.play(song("A"))
    if how == "ended":
        await rig.finish()
    elif how == "skipped":
        rig.player.skip(VELI)
        assert rig.player.state is State.IDLE
        await settle()
    assert rig.ends == [("A", how)]
    assert rig.title == "X" and rig.player.state is State.PLAYING


async def test_new_pool_when_the_old_one_is_used_up(radio):
    rig = radio
    rig.resolver.radios["A"] = tracks("X")
    rig.resolver.radios["X"] = tracks("A", "Q")
    await rig.play(song("A"))
    rig.player.skip(VELI)
    await settle()
    rig.player.skip(VELI)
    await settle()
    assert rig.title == "Q" and [seed for seed, _ in rig.resolver.searches] == ["A", "X"]


async def test_failing_autoplay_songs_halt(radio):
    rig = radio
    for name in "XYZ":
        rig.resolver.results[f"yt:{name}"] = YouTubeError("unavailable", "x")
    await rig.play(song("A"))
    rig.player.skip(VELI)
    await settle(60)
    assert len(rig.of_kind("track_failed")) == 3
    assert len(rig.of_kind("playback_halted")) == 1 and rig.player.state is State.IDLE


async def test_failures_count_on_when_autoplay_starts_again(radio):
    rig = radio
    for name, following in ("A", "X"), ("X", "Y"), ("Y", "Z"), ("Z", "Q"):
        rig.resolver.radios[name] = tracks(following)  # every pick needs a search, while idle
        rig.resolver.results[f"yt:{following}"] = YouTubeError("unavailable", "x")
    await rig.play(song("A"))
    rig.player.skip(VELI)
    await settle(60)
    assert len(rig.of_kind("track_failed")) == 3 and len(rig.of_kind("playback_halted")) == 1


async def test_halt_cancels_the_autoplay_search(radio):
    rig = radio
    answer = rig.resolver.radios["A"] = held()
    for name in "12":
        rig.resolver.results[f"yt:{name}"] = YouTubeError("unavailable", "x")
    await rig.play(song("1"), song("2"), song("A", 40))
    await rig.listen(1)
    assert len(rig.resolver.searches) == 1
    rig.outcomes = [DeckError("x")]
    await rig.finish(at=5)
    assert len(rig.of_kind("playback_halted")) == 1
    if not answer.done():
        answer.set_result(tracks("X"))
    await settle()
    assert rig.player.state is State.IDLE and rig.queued == ["A"]


async def test_search_ends_when_another_song_starts(radio):
    rig = radio
    answer = rig.resolver.radios["A"] = held()
    a = song("A")
    await rig.play(a)
    await rig.finish()
    assert rig.player.state is State.IDLE and rig.player._autoplay.searching
    assert rig.player.previous() is a
    if not answer.done():
        answer.set_result(tracks("X"))
    await settle()
    assert rig.player.current is a and rig.queued == []  # it has only just begun


@pytest.mark.parametrize("result", [[], tracks("A"), YouTubeError("network", "x")])
async def test_fruitless_search_is_reported_when_the_music_stops(radio, result, caplog):
    rig = radio
    rig.resolver.radios["A"] = result
    await rig.play(song("A"))
    await rig.reach(50)
    await rig.reach(40)
    assert len(rig.resolver.searches) == 1 and "autoplay" in caplog.text
    assert rig.of_kind("autoplay_failed") == []  # there is still something to hear
    await rig.finish()
    # Only after an error it is worth asking again.
    searches = 2 if isinstance(result, Exception) else 1
    assert rig.player.state is State.IDLE and len(rig.resolver.searches) == searches
    (failed,) = rig.of_kind("autoplay_failed")
    assert failed.level == "warning" and failed.data["error"]
    assert rig.events.index(failed) > rig.events.index(rig.of_kind("play_ended")[0])


@pytest.mark.parametrize("how", ["ended", "skipped", "failed"])
async def test_search_that_failed_is_repeated_when_the_song_ends(radio, how):
    rig = radio
    found, rig.resolver.radios["A"] = rig.resolver.radios["A"], YouTubeError("network", "x")
    await rig.play(song("A"))
    for remaining in (50, 40, 30):
        await rig.reach(remaining)
    assert len(rig.resolver.searches) == 1
    rig.resolver.radios["A"] = found
    if how == "ended":
        await rig.finish()
    elif how == "skipped":
        rig.player.skip(VELI)
    else:
        rig.outcomes = [DeckError("x")]
        await rig.finish(at=175)
    await settle()
    assert rig.title == "X" and rig.player.state is State.PLAYING
    assert rig.of_kind("autoplay_failed") == []


async def test_no_report_of_a_fruitless_search_after_a_stop(radio):
    rig = radio
    rig.resolver.radios["A"] = []
    await rig.play(song("A"))
    await rig.reach(50)
    rig.player.stop()
    await settle()
    assert rig.of_kind("autoplay_failed") == []


async def test_halt_puts_autoplay_songs_back_too(radio):
    rig = radio
    for name in "XYZ":
        rig.resolver.results[f"yt:{name}"] = YouTubeError("network", "x")
    await rig.play(song("A"))
    rig.player.skip(VELI)
    await settle(60)
    assert len(rig.of_kind("playback_halted")) == 1 and rig.queued == ["X", "Y", "Z"]


async def test_no_search_without_a_youtube_song(radio):
    rig = radio
    item = song("A")
    item.track = Track("url:http://radio", "radio", duration=200)
    await rig.play(item)
    await rig.reach(50)
    await rig.finish()
    assert rig.resolver.searches == [] and rig.of_kind("autoplay_failed") == []


@pytest.mark.parametrize("action", ["stop", "detach", "off"])
@pytest.mark.parametrize("idle", [False, True])
async def test_autoplay_search_is_cancelled(radio, action, idle):
    rig = radio
    answer = rig.resolver.radios["A"] = held()
    await rig.play(song("A"))
    await rig.reach(50)
    if idle:
        await rig.finish()
        assert rig.player.state is State.IDLE
    if action == "stop":
        rig.player.stop()
    elif action == "detach":
        await rig.player.detach()
    else:
        rig.player.set_autoplay(False)
    if not answer.done():
        answer.set_result(tracks("X"))
    await settle()
    assert "X" not in [rig.title, *rig.queued] and rig.of_kind("autoplay_failed") == []


async def test_stop_while_nothing_plays_or_searches_is_a_user_error(radio):
    await radio.play()
    with pytest.raises(UserError):
        radio.player.stop()


async def test_autoplay_never_follows_a_stop(radio):
    rig = radio
    await rig.play(song("A"))
    rig.player.stop()
    await rig.tick()
    assert rig.resolver.searches == [] and rig.player.state is State.IDLE


async def test_switching_autoplay_off_removes_its_songs(radio):
    rig = radio
    await rig.play(song("A"))
    await rig.reach(50)
    await rig.reach(14)
    assert rig.queued == ["X"] and len(rig.open_decks) == 2
    rig.player.set_autoplay(False)
    assert rig.queued == [] and rig.open_decks == [rig.deck]


# --- Songs that autoplay leaves out ---


async def test_autoplay_skips_blocked_songs(radio):
    rig = radio
    rig.blocked = {"yt:X", "yt:Y"}
    await rig.play(song("A"))
    await rig.reach(50)
    assert rig.queued == ["Z"] and rig.player.queue.items[0].autoplay


async def test_only_blocked_songs_found_is_told_once_music_stops(radio, caplog):
    rig = radio
    rig.blocked = {"yt:X", "yt:Y", "yt:Z"}
    await rig.play(song("A"))
    await rig.reach(50)
    await rig.reach(40)
    assert rig.queued == [] and len(rig.resolver.searches) == 1 and "autoplay" in caplog.text
    assert rig.of_kind("autoplay_failed") == []  # there is still something to hear
    await rig.finish()
    await rig.tick()
    assert rig.player.state is State.IDLE and len(rig.of_kind("autoplay_failed")) == 1


async def test_blocking_the_waiting_song_brings_another(radio):
    rig = radio
    await rig.play(song("A"))
    await rig.reach(50)
    await rig.reach(14)
    prepared = rig.decks[1]
    assert rig.queued == ["X"] and prepared.key == "yt:X" and not prepared.closed
    rig.events.clear()

    rig.blocked = {"yt:X"}
    rig.player.drop_blocked()
    assert rig.queued == [] and prepared.closed
    assert [event.kind for event in rig.events] == ["player_changed"]
    await rig.tick()
    assert rig.queued == ["Y"]
    await rig.reach(10)
    await rig.reach(6)
    assert rig.title == "Y" and fading(rig)[1] == 6
    assert rig.ends == [("A", "ended")]


@pytest.mark.parametrize("song_ends", [False, True])
async def test_blocking_the_last_song_found_starts_a_search(radio, song_ends):
    rig = radio
    rig.resolver.radios["A"] = tracks("X")
    await rig.play(song("A"))
    await rig.reach(50)
    assert rig.queued == ["X"]
    rig.resolver.radios["A"] = tracks("X", "Q")
    rig.blocked = {"yt:X"}
    rig.player.drop_blocked()
    if song_ends:
        await rig.finish()
        assert rig.title == "Q" and rig.player.state is State.PLAYING
    else:
        await rig.tick()
        assert rig.queued == ["Q"]
    assert rig.of_kind("autoplay_failed") == []


async def test_blocked_song_of_a_user_plays(radio):
    rig = radio
    rig.blocked = {"yt:A", "yt:B"}
    await rig.play(song("A"), song("B"))
    rig.events.clear()
    rig.player.drop_blocked()
    assert rig.queued == ["B"] and rig.events == []
    rig.player.set_loop("queue")
    await rig.finish()
    assert rig.title == "B" and rig.queued == ["A"]
    await rig.finish()
    assert rig.title == "A" and rig.queued == ["B"]


async def test_blocking_does_not_interrupt_the_current_song(radio):
    rig = radio
    await rig.play(song("A"))
    rig.player.skip(VELI)
    await settle()
    pick, deck = rig.player.current, rig.deck
    assert pick.autoplay
    rig.blocked = {pick.track.key}
    rig.player.drop_blocked()
    assert rig.player.current is pick and rig.deck is deck and not deck.closed


# --- Autoplay and the songs of users ---


async def test_user_song_beats_pending_autoplay(radio):
    rig = radio
    answer = rig.resolver.radios["A"] = held()
    await rig.play(song("A"))
    await rig.finish()
    b = song("B")
    rig.player.add([b])
    if not answer.done():
        answer.set_result(tracks("X"))
    await settle()
    assert rig.player.current is b and rig.queued == []


async def test_user_song_added_during_a_search_ignores_the_result(radio):
    rig = radio
    answer = rig.resolver.radios["A"] = held()
    rig.resolver.radios["B"] = tracks("N")
    await rig.play(song("A"))
    await rig.reach(50)
    b = song("B")
    rig.player.add([b])
    if not answer.done():
        answer.set_result(tracks("X"))
    await settle()
    assert rig.queued == ["B"]
    rig.player.queue.remove(b.id)  # the user's song counts even so
    await rig.tick()
    assert rig.queued == ["N"]


async def test_user_song_replaces_the_waiting_pick(radio):
    rig = radio
    rig.resolver.radios["B"] = tracks("N")
    await rig.play(song("A"))
    await rig.reach(50)
    await rig.reach(14)
    prepared = rig.decks[1]
    assert rig.queued == ["X"] and prepared.key == "yt:X" and not prepared.closed

    rig.player.add([song("B")])
    assert rig.queued == ["B"] and prepared.closed
    await rig.reach(10)
    await rig.reach(6)
    assert rig.title == "B" and rig.resolver.searches == [("A", 25)]
    await rig.reach(50)
    assert rig.resolver.searches[1:] == [("B", 25)] and rig.queued == ["N"]


async def test_user_song_ends_the_search_ban_of_an_earlier_failure(radio):
    rig = radio
    rig.resolver.radios["A"] = []
    a = song("A")
    await rig.play(a)
    await rig.reach(50)
    b = song("B")
    rig.player.add([b])
    rig.resolver.radios["B"] = tracks("N")
    rig.player.queue.remove(b.id)
    await rig.finish()
    assert rig.title == "N"


async def test_last_of_several_user_songs_is_the_seed(radio):
    rig = radio
    await rig.play(song("A"))
    await rig.reach(50)
    rig.resolver.radios["C"] = tracks("N")
    rig.player.add([song("B"), song("C")])
    assert rig.queued == ["B", "C"]
    rig.player.skip(VELI)
    await settle()
    rig.player.skip(VELI)
    await settle()
    await rig.reach(50)
    assert rig.resolver.searches[1:] == [("C", 25)] and rig.queued == ["N"]


async def test_removed_user_song_stays_the_seed(radio):
    rig = radio
    rig.resolver.radios["C"] = tracks("N", "M")
    c = song("C")
    await rig.play(song("A"), song("B"))
    rig.player.add([c])
    rig.player.skip(VELI)
    await settle()
    rig.player.queue.remove(c.id)
    await rig.reach(50)
    assert rig.title == "B" and rig.resolver.searches == [("C", 25)] and rig.queued == ["N"]
    for _ in "NMP":  # from here on, autoplay songs follow each other
        rig.player.skip(VELI)
        await settle()
    assert [seed for seed, _ in rig.resolver.searches][:2] == ["C", "M"]


async def test_user_song_that_was_never_added_is_a_seed_too(radio):
    rig = radio
    await rig.player.attach(rig.output)
    rig.player.queue.add([song("A")])
    rig.player.resume()
    await settle()
    await rig.reach(50)
    assert rig.resolver.searches == [("A", 25)]


async def test_current_autoplay_song_is_not_interrupted(radio):
    rig = radio
    await rig.play(song("A"))
    await rig.reach(50)
    await rig.reach(14)
    await rig.reach(6)
    pick, deck = rig.player.current, rig.deck
    assert pick.autoplay and fading(rig)[0] is not None
    rig.player.add([song("B")])
    await settle()
    assert rig.player.current is pick and rig.deck is deck and not deck.closed
    assert fading(rig)[0] is not None and rig.queued == ["B"]


# --- Adding ---


async def test_added_songs_are_announced(rig):
    a = song("A")
    rig.player.add([a])
    rig.player.add([song("B"), song("C")])
    rig.player.add([])
    one, many = rig.of_kind("track_added")
    assert (one.op, one.data) == (a.id, {"track": a.track})
    assert (many.op, many.data) == (None, {"count": 2})
