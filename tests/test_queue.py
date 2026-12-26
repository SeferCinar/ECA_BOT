import pytest

from eca_bot.model import QueueItem, Requester, Track
from eca_bot.player.queue import Queue


def item(name, autoplay=False):
    return QueueItem(Track(f"yt:{name}", name), Requester(1, "u"), autoplay=autoplay)


A, B, C = item("A"), item("B"), item("C")


def make(*items, loop="off"):
    queue = Queue()
    queue.add(items)
    queue.loop = loop
    return queue


def test_songs_put_back_come_first_in_their_order():
    queue = make(C)
    queue.put_back([A, B])
    assert queue.items == [A, B, C]


def test_autoplay_songs_are_not_put_back_among_those_of_users():
    pick, other = item("P", autoplay=True), item("Q", autoplay=True)
    queue = make(other)
    queue.put_back([pick])
    assert queue.items == [pick, other]
    queue = make(A)
    queue.put_back([pick])
    assert queue.items == [A]
    queue = make()
    queue.put_back([pick, A, other])
    assert queue.items == [A]


def test_song_loop_repeats_only_when_ended():
    assert make(B, loop="song").advance(A, "ended") is A
    assert make(B, loop="song").advance(A, "skipped") is B


def test_song_loop_repeat_is_not_written_to_history():
    queue = make(B, loop="song")
    queue.advance(A, "ended")
    assert list(queue.history) == [] and queue.items == [B]


def test_queue_loop_moves_finished_to_end():
    queue = make(B, loop="queue")
    assert queue.advance(A, "skipped") is B
    assert queue.items == [A]
    assert list(queue.history) == [A]


@pytest.mark.parametrize("reason", ["ended", "skipped"])
def test_queue_loop_with_empty_queue_returns_current(reason):
    queue = make(loop="queue")
    assert queue.advance(A, reason) is A
    assert queue.items == []


@pytest.mark.parametrize("loop", ["off", "song", "queue"])
def test_failed_item_is_never_looped(loop):
    queue = make(B, loop=loop)
    assert queue.advance(A, "failed") is B
    assert A not in queue.items
    assert list(queue.history) == []


@pytest.mark.parametrize("loop", ["off", "song", "queue"])
def test_stopped_item_is_never_requeued(loop):
    queue = make(B, loop=loop)
    assert queue.advance(A, "stopped") is B
    assert queue.items == []
    assert list(queue.history) == [A]


def test_back_reason_is_neither_recorded_nor_looped():
    queue = make(B, loop="queue")
    assert queue.advance(A, "back") is B
    assert queue.items == [] and list(queue.history) == []


def test_advance_without_current_takes_the_next_item():
    queue = make(A, B)
    assert queue.advance(None, "ended") is A
    assert queue.items == [B] and list(queue.history) == []


def test_history_keeps_the_last_fifty():
    queue = make()
    played = [item(str(n)) for n in range(51)]
    for entry in played:
        queue.advance(entry, "ended")
    assert list(queue.history) == played[1:]


def test_autoplay_item_is_not_requeued_by_queue_loop():
    auto = item("auto", autoplay=True)
    queue = make(B, loop="queue")
    assert queue.upcoming(auto) is B
    assert queue.advance(auto, "ended") is B
    assert queue.items == []
    assert make(loop="queue").upcoming(auto) is None
    assert make(loop="queue").advance(auto, "ended") is None


def test_autoplay_item_still_repeats_under_song_loop():
    auto = item("auto", autoplay=True)
    assert make(B, loop="song").advance(auto, "ended") is auto


@pytest.mark.parametrize("loop", ["off", "song", "queue"])
@pytest.mark.parametrize("queued", [(), (B, C)])
@pytest.mark.parametrize("current", [None, A])
def test_upcoming_matches_advance(loop, queued, current):
    queue = make(*queued, loop=loop)
    upcoming = queue.upcoming(current)
    assert queue.items == list(queued) and list(queue.history) == []
    assert upcoming is queue.advance(current, "ended")


@pytest.mark.parametrize("current", [None, A])
def test_advance_rejects_an_unknown_reason(current):
    queue = make(B)
    with pytest.raises(ValueError):
        queue.advance(current, "finished")
    assert queue.items == [B] and list(queue.history) == []


def test_back_puts_current_ahead_of_waiting_items():
    queue = make(C)
    queue.history.append(A)
    assert queue.back(B) is A
    assert queue.items == [B, C]


def test_back_returns_previous_and_keeps_current():
    queue = make(B)
    queue.advance(A, "ended")
    assert queue.back(B) is A
    assert queue.items[0] is B
    assert list(queue.history) == []


def test_back_without_current_returns_previous():
    queue = make()
    queue.advance(A, "ended")
    assert queue.back(None) is A
    assert queue.items == []


def test_back_with_empty_history_changes_nothing():
    queue = make(B)
    assert queue.back(A) is None
    assert queue.items == [B] and list(queue.history) == []


def test_back_does_not_duplicate_in_queue_loop():
    queue = make(B, loop="queue")
    queue.advance(A, "ended")
    assert queue.back(B) is A
    assert queue.items == [B]


def test_back_to_the_current_item_does_not_queue_it():
    queue = make(loop="queue")
    queue.advance(A, "ended")
    assert queue.back(A) is A
    assert queue.items == []


def test_loop_rejects_unknown_mode():
    queue = make(loop="song")
    with pytest.raises(ValueError):
        queue.loop = "all"
    assert queue.loop == "song"


def test_add_front_and_remove():
    queue = make(A)
    queue.add_front(B)
    assert queue.items == [B, A]
    assert queue.remove(A.id) is A
    assert queue.remove("missing") is None
    assert queue.items == [B]


def test_clear_returns_count_and_keeps_history():
    queue = make(B, C)
    queue.history.append(A)
    assert queue.clear() == 2
    assert queue.items == [] and list(queue.history) == [A]


def test_shuffle_uses_random_shuffle(monkeypatch):
    monkeypatch.setattr("random.shuffle", list.reverse)
    queue = make(A, B, C)
    queue.shuffle()
    assert queue.items == [C, B, A]


def test_reorder_applies_the_given_order():
    queue = make(A, B, C)
    queue.reorder([C.id, A.id, B.id])
    assert queue.items == [C, A, B]


@pytest.mark.parametrize(
    "ids",
    [[A.id], [A.id, "foreign"], [A.id, B.id, "foreign"], [A.id, A.id], [A.id, B.id, B.id]],
)
def test_reorder_rejects_wrong_ids(ids):
    queue = make(A, B)
    with pytest.raises(ValueError):
        queue.reorder(ids)
    assert queue.items == [A, B]
