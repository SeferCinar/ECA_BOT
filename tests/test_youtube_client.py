import asyncio
import gc
import logging
import os
import re
import sys
import time
from pathlib import Path

import pytest
from fakes import settle

from eca_bot.core.events import EventBus
from eca_bot.model import Priority, Track
from eca_bot.youtube import client
from eca_bot.youtube.client import Access, Card, Lyrics, Section, YouTube
from eca_bot.youtube.errors import YouTubeError

FAKE = [sys.executable, "-I", "-S", str(Path(__file__).with_name("fake_worker.py"))]
COOKIE_WARNING = "The provided YouTube account cookies are no longer valid."


async def wait_until(condition, seconds=10):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.005)


@pytest.fixture
async def start(caplog):
    """Builds clients that talk to the fake worker; `client.seen` has their events."""
    clients = []

    def build(**options):
        bus = EventBus()
        youtube = YouTube(bus, **{"command": FAKE, "timeout": 10.0} | options)
        youtube.seen = []
        bus.subscribe(youtube.seen.append)
        clients.append(youtube)
        return youtube

    yield build
    for youtube in clients:
        await asyncio.wait_for(youtube.close(), 5)
        assert not youtube._tasks
    assert "never retrieved" not in caplog.text


def kinds(youtube):
    return [event.kind for event in youtube.seen]


def of_kind(youtube, kind):
    return [event for event in youtube.seen if event.kind == kind]


def song(title, key=None):
    return Track(f"yt:{key or title}", title)


async def pid(youtube):
    return (await youtube.search("ok"))[0].artist


# --- Process life ---


async def test_starts_lazily_and_stops_when_idle(start):
    youtube = start(idle=0.2)
    await asyncio.sleep(0)
    assert youtube._worker is None

    first = await pid(youtube)
    process = youtube._worker.process
    await wait_until(lambda: process.returncode is not None)
    assert youtube._worker is None
    assert await pid(youtube) != first
    assert "worker_restarted" not in kinds(youtube)


async def test_idle_timer_waits_for_running_jobs(start, tmp_path):
    youtube = start(idle=0.05)
    task = asyncio.create_task(youtube.search(f"wait-for:{tmp_path / 'go'}"))
    await wait_until(lambda: youtube.jobs)
    first = youtube._worker
    await asyncio.sleep(0.2)
    assert youtube._worker is first
    (tmp_path / "go").touch()
    await task


async def test_timeout_kills_worker_and_next_call_works(start):
    youtube = start(timeout=0.3)
    with pytest.raises(YouTubeError) as caught:
        await youtube.search("hang")
    assert caught.value.kind == "timeout"
    youtube._timeout = 10
    assert (await youtube.search("ok"))[0].title == "ok"
    (restart,) = of_kind(youtube, "worker_restarted")
    assert restart.data["reason"] == "timeout"
    # The job that timed out is not tried again.
    assert len(of_kind(youtube, "youtube_job_started")) == 2


HANGING_LOOKUP = """
import time
from eca_bot.youtube import worker

worker.addresses_of = lambda host: time.sleep(60)
worker.Service.extract = lambda *_, **__: {"url": "https://example.com/not-looked-up"}
worker.main()
"""


async def test_hanging_name_lookup_is_ended_by_the_timer(start):
    youtube = start(command=[sys.executable, "-c", HANGING_LOOKUP], timeout=0.3)
    with pytest.raises(YouTubeError) as caught:
        await youtube.resolve(Track("url:https://example.com/a", "a", url="https://example.com/a"))
    assert caught.value.kind == "timeout"


def is_gone(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text("utf-8").split()[2] == "Z"
    except FileNotFoundError:
        return True


@pytest.mark.skipif(os.name != "posix", reason="process groups")
@pytest.mark.parametrize("ending,processes", [("hang", 1), ("crash", 2)])
async def test_programs_of_a_lost_worker_are_killed(start, tmp_path, ending, processes):
    youtube = start(timeout=1.0 if ending == "hang" else 10.0)
    with pytest.raises(YouTubeError):
        await youtube.search(f"{ending}-with-child:{tmp_path / 'pids'}")
    children = (tmp_path / "pids").read_text("utf-8").split()
    assert len(children) == processes
    await wait_until(lambda: all(map(is_gone, children)))


async def test_other_job_survives_restart(start, tmp_path):
    youtube = start(timeout=1.0)
    marker = tmp_path / "seen"
    stuck = asyncio.create_task(youtube.search("hang"))
    await wait_until(lambda: youtube.jobs)
    await asyncio.sleep(0.2)
    normal = asyncio.create_task(youtube.search(f"hang-once:{marker}"))
    with pytest.raises(YouTubeError):
        await stuck
    assert marker.exists()
    assert len(await normal) == 1
    assert len(of_kind(youtube, "worker_restarted")) == 1


async def test_crash_is_reported_not_hung(start):
    youtube = start()
    await pid(youtube)
    began = time.monotonic()
    with pytest.raises(YouTubeError) as caught:
        await youtube.search("crash")
    assert time.monotonic() - began < 1
    assert "code 3" in caught.value.message and "fatal https://a/v" in caught.value.message
    assert "SECRET" not in caught.value.message
    # Tried twice, so it died twice.
    assert [e.data["reason"] for e in of_kind(youtube, "worker_restarted")] == ["crash"] * 2
    assert await pid(youtube)


async def test_job_is_repeated_after_a_crash(start, tmp_path):
    youtube = start()
    assert len(await youtube.search(f"crash-once:{tmp_path / 'seen'}")) == 1
    assert kinds(youtube) == ["youtube_job_started", "worker_restarted", "youtube_job_finished"]


async def test_worker_that_cannot_start_fails_the_job(start):
    youtube = start(command=["eca-bot-no-such-program"])
    for _ in range(2):
        with pytest.raises(YouTubeError, match="could not start"):
            await asyncio.wait_for(youtube.search("ok"), 5)


async def test_unexpected_start_failure_is_not_final(start, monkeypatch):
    async def broken(*args, **options):
        raise RuntimeError("no luck")

    youtube = start()
    with monkeypatch.context() as patch:
        patch.setattr(asyncio, "create_subprocess_exec", broken)
        with pytest.raises(YouTubeError, match="no luck"):
            await asyncio.wait_for(youtube.search("ok"), 5)
    assert await asyncio.wait_for(pid(youtube), 5)


async def test_token_is_not_passed_on(start, monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", "SECRET")
    monkeypatch.setenv("ECA_TEST", "visible")
    youtube = start(cookies=Path("c.txt"), pot_url="http://pot", proxy="http://p")
    assert (await youtube.search("env:DISCORD_TOKEN"))[0].title == "missing"
    assert (await youtube.search("env:ECA_TEST"))[0].title == "visible"
    assert (await youtube.search("env:ECA_YOUTUBE_COOKIES"))[0].title == "c.txt"
    assert (await youtube.search("env:ECA_YOUTUBE_POT_URL"))[0].title == "http://pot"
    assert (await youtube.search("env:ECA_YOUTUBE_PROXY"))[0].title == "http://p"


@pytest.mark.parametrize(("pot_url", "switch"), [(None, "1"), ("http://pot", "")])
async def test_plugins_are_only_loaded_with_a_provider(start, monkeypatch, pot_url, switch):
    monkeypatch.setenv("YTDLP_NO_PLUGINS", "from outside")
    youtube = start(pot_url=pot_url)
    assert (await youtube.search("env:YTDLP_NO_PLUGINS"))[0].title == switch
    assert (await youtube.search("env:ECA_YOUTUBE_POT_URL"))[0].title == (pot_url or "")


async def test_close_ends_everything(start):
    youtube = start(slots=1)
    waiting = [asyncio.create_task(youtube.search("hang")) for _ in range(3)]
    await wait_until(lambda: youtube.jobs)
    process = youtube._worker.process
    await youtube.close()
    assert process.returncode is not None
    for result in await asyncio.gather(*waiting, return_exceptions=True):
        assert isinstance(result, YouTubeError)
    with pytest.raises(YouTubeError):
        await youtube.search("ok")


async def test_close_while_starting(start):
    youtube = start()
    waiting = asyncio.create_task(youtube.search("ok"))
    await asyncio.sleep(0)
    await youtube.close()
    with pytest.raises(YouTubeError):
        await waiting


# --- A new process for a new cookie file ---


async def test_renew_lets_running_jobs_finish(start, tmp_path):
    youtube = start()
    old = await pid(youtube)
    process = youtube._worker.process
    running = asyncio.create_task(youtube.resolve(song(f"wait-for:{tmp_path / 'go'}")))
    await wait_until(lambda: youtube.jobs)
    youtube.renew()
    later = asyncio.create_task(youtube.resolve(song("later")))
    await asyncio.sleep(0.1)
    assert len(youtube.jobs) == 1 and not later.done()  # though there is a free slot
    (tmp_path / "go").touch()
    assert (await running).track.artist == old
    new = (await later).track.artist
    assert new != old and await pid(youtube) == new
    await wait_until(lambda: process.returncode is not None)
    assert "worker_restarted" not in kinds(youtube)


async def test_renew_without_a_job_ends_the_worker(start):
    youtube = start(idle=0.2)
    youtube.renew()
    await asyncio.sleep(0)
    assert youtube._worker is None and not youtube._starting  # there was none, and there is none

    old = await pid(youtube)
    process = youtube._worker.process
    youtube.renew()
    assert youtube._worker is None and youtube._idle_timer is None
    await wait_until(lambda: process.returncode is not None)
    assert not youtube._starting  # the next one starts when it is needed

    new = await pid(youtube)
    assert new != old
    await wait_until(lambda: youtube._worker is None)  # the idle timer still works
    assert "worker_restarted" not in kinds(youtube)


async def test_renew_while_the_worker_starts(start):
    """It may have read the old file already."""
    youtube = start()
    task = asyncio.create_task(youtube.search("ok"))
    await settle(2)  # now the process is being created
    assert youtube._starting and youtube._worker is None
    workers = []

    async def listen(worker, listen=youtube._listen):
        workers.append(worker)
        await listen(worker)

    youtube._listen = listen
    youtube.renew()
    assert (await task)[0].title == "ok"
    assert len(workers) == 2 and youtube._worker is workers[1]
    assert "worker_restarted" not in kinds(youtube)


@pytest.mark.parametrize("trouble", ["hang", "crash"])
async def test_renew_with_a_worker_in_trouble(start, trouble):
    youtube = start(timeout=0.5 if trouble == "hang" else 10.0)
    old = await pid(youtube)
    lost = asyncio.create_task(youtube.search(trouble))
    await wait_until(lambda: youtube.jobs)
    youtube.renew()
    later = asyncio.create_task(youtube.search("ok"))
    with pytest.raises(YouTubeError):
        await lost
    youtube._timeout = 10
    assert (await later)[0].artist != old
    reasons = {event.data["reason"] for event in of_kind(youtube, "worker_restarted")}
    assert reasons == {"timeout" if trouble == "hang" else "crash"}


async def test_close_while_renewing(start, tmp_path):
    youtube = start()
    running = asyncio.create_task(youtube.search(f"wait-for:{tmp_path / 'go'}"))
    await wait_until(lambda: youtube.jobs)
    youtube.renew()
    waiting = asyncio.create_task(youtube.search("ok"))
    await asyncio.sleep(0)
    await youtube.close()
    for result in await asyncio.gather(running, waiting, return_exceptions=True):
        assert isinstance(result, YouTubeError)
    youtube.renew()
    assert youtube._worker is None and not youtube._starting


# --- Order and cancelling ---


async def test_now_runs_before_queued_prefetch(start, tmp_path):
    youtube = start(slots=1)
    blocker = asyncio.create_task(youtube.search(f"wait-for:{tmp_path / 'go'}"))
    await wait_until(lambda: youtube.jobs)
    later = asyncio.create_task(youtube.resolve(song("a"), Priority.PREFETCH, "later"))
    await asyncio.sleep(0)
    now = asyncio.create_task(youtube.resolve(song("b"), Priority.NOW, "now"))
    await asyncio.sleep(0)
    assert [job.name for job in youtube.jobs] == ["search"]
    (tmp_path / "go").touch()
    await asyncio.gather(blocker, later, now)
    assert [e.op for e in of_kind(youtube, "youtube_job_started")] == [None, "now", "later"]


async def test_only_a_song_somebody_waits_for_is_in_a_hurry(start, tmp_path):
    youtube = start(slots=1)
    blocker = asyncio.create_task(youtube.search(f"wait-for:{tmp_path / 'go'}"))
    await wait_until(lambda: youtube.jobs)
    raised = song("hurry", "raised")
    tasks = [
        asyncio.create_task(youtube.resolve(track, priority))
        for track, priority in (
            (song("hurry", "now"), Priority.NOW),
            (song("hurry", "later"), Priority.PREFETCH),
            (raised, Priority.PREFETCH),
            (raised, Priority.NOW),
        )
    ]
    await asyncio.sleep(0)
    (tmp_path / "go").touch()
    await blocker
    titles = [stream.track.title for stream in await asyncio.gather(*tasks)]
    assert titles == ["hurry=True", "hurry=False", "hurry=True", "hurry=True"]


async def test_timeout_does_not_count_the_queue(start, tmp_path):
    youtube = start(slots=1, timeout=1.0)
    waits = [tmp_path / "a", tmp_path / "b"]
    tasks = [asyncio.create_task(youtube.search(f"wait-for:{path}")) for path in waits]
    for path in waits:
        await wait_until(lambda: youtube.jobs)
        await asyncio.sleep(0.6)
        path.touch()
        await tasks[waits.index(path)]


async def test_cancelled_queued_job_is_dropped(start, tmp_path):
    youtube = start(slots=1)
    blocker = asyncio.create_task(youtube.search(f"wait-for:{tmp_path / 'go'}"))
    await wait_until(lambda: youtube.jobs)
    dropped = asyncio.create_task(youtube.search("dropped"))
    await asyncio.sleep(0)
    dropped.cancel()
    with pytest.raises(asyncio.CancelledError):
        await dropped
    (tmp_path / "go").touch()
    await blocker
    await pid(youtube)
    assert len(of_kind(youtube, "youtube_job_started")) == 2


async def test_cancelled_running_job_keeps_its_slot_until_answered(start, tmp_path):
    youtube = start(slots=1)
    cancelled = asyncio.create_task(youtube.search(f"wait-for:{tmp_path / 'go'}"))
    await wait_until(lambda: youtube.jobs)
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    after = asyncio.create_task(youtube.search("ok"))
    await asyncio.sleep(0.05)
    assert len(youtube.jobs) == 1 and not after.done()
    (tmp_path / "go").touch()
    assert (await after)[0].title == "ok"
    assert "worker_restarted" not in kinds(youtube)


def assert_every_job_was_closed(youtube):
    """Each started job has exactly one closing event."""
    started = [e.op for e in of_kind(youtube, "youtube_job_started")]
    closing = ("youtube_job_finished", "youtube_job_failed")
    assert started == sorted(e.op for e in youtube.seen if e.kind in closing)


async def test_cancelled_job_interrupted_by_a_restart_is_closed(start):
    youtube = start(timeout=0.5)
    first = asyncio.create_task(youtube.resolve(song("hang", "a"), op="1"))
    await wait_until(lambda: youtube.jobs)
    await asyncio.sleep(0.1)
    second = asyncio.create_task(youtube.resolve(song("hang", "b"), op="2"))
    await wait_until(lambda: len(youtube.jobs) == 2)
    second.cancel()
    with pytest.raises(YouTubeError):
        await first
    assert_every_job_was_closed(youtube)


async def test_job_cancelled_while_waiting_for_its_second_try_is_closed(start, tmp_path):
    youtube = start()

    def hold_the_next_start(event):
        if event.kind == "worker_restarted":
            youtube._starting = True

    youtube._bus.subscribe(hold_the_next_start)
    task = asyncio.create_task(youtube.resolve(song(f"crash-once:{tmp_path / 'x'}"), op="1"))
    await wait_until(lambda: "worker_restarted" in kinds(youtube))
    assert youtube._queue
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert_every_job_was_closed(youtube)


async def test_cancelled_job_still_times_out(start):
    youtube = start(slots=1, timeout=0.3)
    cancelled = asyncio.create_task(youtube.search("hang"))
    await wait_until(lambda: youtube.jobs)
    cancelled.cancel()
    await wait_until(lambda: "worker_restarted" in kinds(youtube))
    assert not youtube.jobs


# --- Shared jobs ---


async def hold(youtube, path):
    """Keep one slot busy until `path` exists."""
    blocker = asyncio.create_task(youtube.search(f"wait-for:{path}"))
    await wait_until(lambda: youtube.jobs)
    return blocker


async def ask(youtube, title, priority=Priority.NOW, op=None):
    task = asyncio.create_task(youtube.resolve(song(title), priority, op))
    await asyncio.sleep(0)
    return task


def resolves(youtube):
    """(kind, op) of all events of resolve jobs."""
    return [(e.kind, e.op) for e in youtube.seen if e.data.get("name") == "resolve"]


async def test_same_track_is_resolved_once(start, tmp_path):
    youtube = start()
    title = f"wait-for:{tmp_path / 'go'}"
    first = await ask(youtube, title, Priority.BACKGROUND, "1")
    await wait_until(lambda: youtube.jobs)
    joined = [await ask(youtube, title, Priority.NOW, "2") for _ in range(2)]
    other = await ask(youtube, "other", op="other")
    await other
    (tmp_path / "go").touch()
    streams = await asyncio.gather(first, *joined)
    assert [stream.track.title for stream in streams] == [title] * 3
    assert [kind for kind, op in resolves(youtube) if op == "1"] == [
        "youtube_job_started",
        "youtube_job_finished",
    ]
    assert not [op for _, op in resolves(youtube) if op == "2"]


async def test_finished_job_is_not_reused(start):
    youtube = start()
    for _ in range(2):
        await youtube.resolve(song("a"))
    assert len(of_kind(youtube, "youtube_job_started")) == 2


async def test_urgent_caller_raises_a_waiting_job(start, tmp_path):
    youtube = start(slots=1)
    blocker = await hold(youtube, tmp_path / "go")
    raised = [await ask(youtube, "raised", Priority.BACKGROUND, "raised")]
    tasks = [
        await ask(youtube, "prefetch", Priority.PREFETCH, "prefetch"),
        await ask(youtube, "now", Priority.NOW, "now"),
    ]
    raised.append(await ask(youtube, "raised", Priority.NOW))
    raised.append(await ask(youtube, "raised", Priority.PREFETCH))  # does not lower it again
    tasks.append(await ask(youtube, "last", Priority.NOW, "last"))
    (tmp_path / "go").touch()
    await asyncio.gather(blocker, *raised, *tasks)
    order = [op for kind, op in resolves(youtube) if kind == "youtube_job_started"]
    assert order == ["now", "raised", "last", "prefetch"]


async def test_cancelled_caller_does_not_affect_the_others(start, tmp_path):
    youtube = start(slots=1)
    blocker = await hold(youtube, tmp_path / "go")
    waiting = [await ask(youtube, "a", op="a") for _ in range(3)]
    waiting[0].cancel()  # the one that started the job, while it is queued
    await asyncio.sleep(0)
    title = f"wait-for:{tmp_path / 'go2'}"
    sent = [await ask(youtube, title, op="b") for _ in range(2)]
    (tmp_path / "go").touch()
    await blocker
    assert [(await task).track.title for task in waiting[1:]] == ["a", "a"]
    await wait_until(lambda: youtube.jobs)
    sent[0].cancel()  # while it is running
    await asyncio.sleep(0)
    (tmp_path / "go2").touch()
    assert (await sent[1]).track.title == title
    assert waiting[0].cancelled() and sent[0].cancelled()
    assert resolves(youtube) == [
        ("youtube_job_started", "a"),
        ("youtube_job_finished", "a"),
        ("youtube_job_started", "b"),
        ("youtube_job_finished", "b"),
    ]


async def test_shared_job_is_dropped_when_every_caller_was_cancelled(start, tmp_path):
    youtube = start(slots=1)
    blocker = await hold(youtube, tmp_path / "go")
    tasks = [await ask(youtube, "a") for _ in range(2)]
    for task in tasks:
        task.cancel()
    await asyncio.wait(tasks)
    assert not youtube._queue
    again = await ask(youtube, "a", op="again")
    (tmp_path / "go").touch()
    await asyncio.gather(blocker, again)
    assert resolves(youtube) == [
        ("youtube_job_started", "again"),
        ("youtube_job_finished", "again"),
    ]


async def test_abandoned_running_job_is_taken_up_again(start, tmp_path):
    youtube = start()
    title = f"wait-for:{tmp_path / 'go'}"
    abandoned = await ask(youtube, title, op="1")
    await wait_until(lambda: youtube.jobs)
    abandoned.cancel()
    await asyncio.wait([abandoned])
    again = await ask(youtube, title, op="2")
    (tmp_path / "go").touch()
    assert (await again).track.title == title
    assert [op for _, op in resolves(youtube)] == ["1", "1"]


async def test_shared_job_survives_a_crash_if_one_caller_is_left(start, tmp_path):
    youtube = start()
    title = f"crash-once:{tmp_path / 'seen'}"
    tasks = [await ask(youtube, title) for _ in range(3)]
    await wait_until(lambda: youtube.jobs)
    tasks[0].cancel()
    assert [(await task).track.title for task in tasks[1:]] == [title] * 2
    assert [kind for kind, _ in resolves(youtube)] == [
        "youtube_job_started",
        "youtube_job_finished",
    ]


async def test_joining_a_job_that_waits_for_its_second_try(start, tmp_path):
    youtube = start()

    def hold_the_next_start(event):
        if event.kind == "worker_restarted":
            youtube._starting = True

    youtube._bus.subscribe(hold_the_next_start)
    title = f"crash-once:{tmp_path / 'seen'}"
    first = await ask(youtube, title, Priority.PREFETCH, "1")
    await wait_until(lambda: "worker_restarted" in kinds(youtube))
    joined = [await ask(youtube, title, Priority.NOW, "2") for _ in range(2)]
    (call,) = youtube._queue
    assert (call.callers, call.priority) == (3, Priority.NOW)
    first.cancel()
    await asyncio.wait([first])
    assert youtube._queue == [call]

    youtube._starting = False
    youtube._pump()
    assert [(await task).track.title for task in joined] == [title] * 2
    assert resolves(youtube) == [("youtube_job_started", "1"), ("youtube_job_finished", "1")]


async def test_every_caller_gets_the_error(start, caplog):
    caplog.set_level(logging.DEBUG)
    youtube = start()
    tasks = [await ask(youtube, "error:Private video") for _ in range(3)]
    tasks[1].cancel()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert isinstance(results[1], asyncio.CancelledError)
    assert [results[0].kind, results[2].kind] == ["unavailable"] * 2
    assert [kind for kind, _ in resolves(youtube)] == ["youtube_job_started", "youtube_job_failed"]
    del results, tasks
    gc.collect()
    assert "Traceback" not in caplog.text and "never retrieved" not in caplog.text


async def test_what_the_worker_complains_about_is_logged(start, caplog):
    caplog.set_level(logging.INFO)  # as in the running bot
    await start().search("complain")
    await wait_until(lambda: "the cookie file has no usable line" in caplog.text)
    assert "SECRET" not in caplog.text


# --- Answers ---


async def test_answers_become_model_objects(start):
    youtube = start()
    stream = await youtube.resolve(song("a"), Priority.USER, "op1")
    assert (stream.url, stream.headers, stream.expires_at) == ("https://a/v", {"A": "b"}, 9.0)
    assert stream.track.title == "a"
    title, tracks = await youtube.collection("PLx")
    assert title == "List" and isinstance(tracks[0], Track)
    assert isinstance((await youtube.related("x", 5))[0], Track)

    started, finished = youtube.seen[:2]
    assert (started.op, started.data) == ("op1", {"name": "resolve"})
    assert finished.kind == "youtube_job_finished" and finished.op == "op1"
    assert finished.data["name"] == "resolve" and finished.data["seconds"] >= 0


async def test_cards(start):
    youtube = start()
    (home,) = await youtube.home()
    assert isinstance(home, Section) and home.title == "Row"
    song_card, album = home.cards
    assert album == Card("album", "MPREb_x", "Album", "x", "https://t", None)
    track = song_card.track
    assert isinstance(track, Track) and track.title == "Song"
    assert song_card == Card("song", track.key, track.title, track.artist, track.thumbnail, track)
    found = await youtube.find("q", "albums")
    assert [card.kind for card in found] == ["song", "album"]
    assert found[1].subtitle == "albums 20"
    assert [job.data["name"] for job in of_kind(youtube, "youtube_job_started")] == ["home", "find"]


async def test_malformed_cards_are_a_youtube_error(start):
    with pytest.raises(YouTubeError, match="unexpected answer"):
        await start().find("malformed", "songs")


async def test_lyrics(start):
    youtube = start()
    assert await youtube.lyrics("abc") == Lyrics("line of abc", "LyricFind")
    assert await youtube.lyrics("none") is None
    assert "Sözler aranıyor" in of_kind(youtube, "youtube_job_started")[0].message


async def test_browsing_waits_for_songs(start, tmp_path):
    youtube = start(slots=1)
    blocker = await hold(youtube, tmp_path / "go")
    tasks = [await ask(youtube, "saved", Priority.BACKGROUND, "saved")]
    for work in (
        youtube.home(),
        youtube.find("x", "songs"),
        youtube.lyrics("x"),
        youtube.collection("PLx", 5, Priority.BROWSE),
        youtube.resolve(song("next"), Priority.PREFETCH, "next"),
        youtube.search("x"),
        youtube.resolve(song("now"), op="now"),
    ):
        tasks.append(asyncio.create_task(work))
        await asyncio.sleep(0)
    (tmp_path / "go").touch()
    await asyncio.gather(blocker, *tasks)
    started = [e.op or e.data["name"] for e in of_kind(youtube, "youtube_job_started")]
    assert started == [
        "search",
        "now",
        "search",
        "next",
        "home",
        "find",
        "lyrics",
        "collection",
        "saved",
    ]


def running(youtube):
    return [job.op or job.name for job in youtube.jobs]


async def hold_browsing(youtube, path):
    """Two browse jobs: the first one runs until `path` exists."""
    tasks = [
        asyncio.create_task(youtube.find(text, "songs")) for text in (f"wait-for:{path}", "second")
    ]
    await wait_until(lambda: youtube.jobs)
    return tasks


async def test_browsing_leaves_a_slot_for_songs(start, tmp_path):
    youtube = start()
    browsing = await hold_browsing(youtube, tmp_path / "go")
    assert running(youtube) == ["find"]
    # Neither these nor a song to be played later may take it.
    later = await ask(youtube, "later", Priority.PREFETCH, "later")
    await asyncio.sleep(0.05)
    assert running(youtube) == ["find"]
    assert (await youtube.resolve(song("now"))).track.title == "now"
    assert await youtube.search("ok")
    assert not any(task.done() for task in (*browsing, later))
    (tmp_path / "go").touch()
    await asyncio.gather(*browsing, later)
    started = [e.op or e.data["name"] for e in of_kind(youtube, "youtube_job_started")]
    assert started == ["find", "resolve", "search", "later", "find"]


async def test_raised_job_gets_the_free_slot(start, tmp_path):
    youtube = start()
    browsing = await hold_browsing(youtube, tmp_path / "go")
    waiting = [await ask(youtube, "raised", Priority.PREFETCH)]
    waiting.append(await ask(youtube, "raised", Priority.NOW))
    assert [stream.track.title for stream in await asyncio.gather(*waiting)] == ["raised"] * 2
    assert running(youtube) == ["find"]
    (tmp_path / "go").touch()
    await asyncio.gather(*browsing)


async def test_hurry_raises_a_waiting_job(start, tmp_path):
    youtube = start()
    browsing = await hold_browsing(youtube, tmp_path / "go")
    waiting = await ask(youtube, "a", Priority.PREFETCH, "a")
    youtube.hurry(song("other"))  # nobody asked for it
    assert running(youtube) == ["find"]
    youtube.hurry(song("a"))
    assert (await waiting).track.title == "a"
    youtube.hurry(song("a"))  # over already
    assert running(youtube) == ["find"]
    (tmp_path / "go").touch()
    await asyncio.gather(*browsing)
    assert [kind for kind, _ in resolves(youtube)] == [
        "youtube_job_started",
        "youtube_job_finished",
    ]


async def test_hurry_starts_no_second_job(start, tmp_path):
    youtube = start()
    title = f"wait-for:{tmp_path / 'go'}"
    task = await ask(youtube, title, Priority.PREFETCH, "a")
    await wait_until(lambda: youtube.jobs)
    youtube.hurry(song(title))
    await asyncio.sleep(0.05)
    assert running(youtube) == ["a"] and not youtube._queue
    (tmp_path / "go").touch()
    assert (await task).track.title == title
    assert [op for _, op in resolves(youtube)] == ["a", "a"]


async def test_related_songs_during_a_song_leave_a_slot(start, tmp_path):
    youtube = start()
    video_id = f"wait-for:{tmp_path / 'go'}"
    related = asyncio.create_task(youtube.related(video_id, 5))
    await wait_until(lambda: youtube.jobs)
    found = asyncio.create_task(youtube.find("x", "songs"))
    assert (await youtube.resolve(song("now"))).track.title == "now"
    assert running(youtube) == ["related"]
    youtube.hurry_related("other")
    assert running(youtube) == ["related"]
    youtube.hurry_related(video_id)  # it runs already, so it only makes room for the other one
    assert running(youtube) == ["related", "find"]
    (tmp_path / "go").touch()
    await asyncio.gather(related, found)
    assert len(of_kind(youtube, "youtube_job_started")) == 3


async def test_song_that_became_urgent_does_not_hold_up_the_others(start, tmp_path):
    """While it runs as an urgent job, one of the others may run next to it."""
    youtube = start()
    title = f"wait-for:{tmp_path / 'go'}"
    tasks = [await ask(youtube, title, Priority.PREFETCH, "song")]
    await wait_until(lambda: youtube.jobs)
    found = asyncio.create_task(youtube.find("x", "songs"))
    await asyncio.sleep(0.05)
    assert running(youtube) == ["song"]
    tasks.append(await ask(youtube, title, Priority.NOW))
    assert await asyncio.wait_for(found, 5)
    (tmp_path / "go").touch()
    await asyncio.gather(*tasks)


async def test_long_answer(start):
    title = "big:" + "ş" * 500
    tracks = await start().search(title)
    assert [track.title for track in tracks] == [title] * 500


async def test_garbage_line_is_ignored(start):
    youtube = start()
    assert (await youtube.search("garbage"))[0].title == "garbage"
    assert (await youtube.search("ok"))[0].title == "ok"


async def test_malformed_answer_is_a_youtube_error(start):
    with pytest.raises(YouTubeError, match="unexpected answer"):
        await start().search("malformed")


@pytest.mark.parametrize("warnings", ["[5]", "5", '{"a": 1}', '["text", null]'])
async def test_malformed_warnings_do_not_strand_the_caller(start, warnings):
    youtube = start()
    worker = await pid(youtube)
    with pytest.raises(YouTubeError, match="unexpected answer"):
        await asyncio.wait_for(youtube.search(f"raw-warnings:{warnings}"), 5)
    assert len(of_kind(youtube, "youtube_job_failed")) == 1
    assert await asyncio.wait_for(pid(youtube), 5) == worker


async def test_error_output_never_blocks_the_worker(start):
    assert (await start().search("noise"))[0].title == "noise"


async def test_error_is_classified(start):
    youtube = start()
    with pytest.raises(YouTubeError) as caught:
        await youtube.search("error:Sign in to confirm you're not a bot")
    assert caught.value.kind == "bot_check"
    (failed,) = of_kind(youtube, "youtube_job_failed")
    assert (failed.data["name"], failed.data["kind"]) == ("search", "bot_check")
    assert failed.data["song"] is None
    (problem,) = of_kind(youtube, "youtube_auth_problem")
    assert problem.data["reason"] == "bot_check"


async def test_other_sites_are_no_problem_with_youtube(start):
    youtube = start()
    with pytest.raises(YouTubeError):
        await youtube.resolve(Track("url:https://b/x", "error:Please sign in"))
    assert "youtube_auth_problem" not in kinds(youtube)


@pytest.mark.parametrize(("key", "expected"), [("yt:a", "yt:a"), ("url:https://b/x?token=1", None)])
async def test_failure_tells_which_song_of_youtube_it_was(start, key, expected):
    youtube = start()
    with pytest.raises(YouTubeError):
        await youtube.resolve(Track(key, "error:HTTP Error 429"))
    (failed,) = of_kind(youtube, "youtube_job_failed")
    assert (failed.data["song"], failed.data["kind"]) == (expected, "blocked")


async def test_event_text_is_redacted_and_short(start):
    youtube = start()
    with pytest.raises(YouTubeError):
        await youtube.search("error:https://a/v?sig=SECRET " + "x" * 1000)
    (failed,) = of_kind(youtube, "youtube_job_failed")
    assert "SECRET" not in failed.message and len(failed.message) == 500


async def test_cookie_warning_is_reported(start, monkeypatch):
    youtube = start()
    assert await youtube.search(f"warning:{COOKIE_WARNING}")
    (problem,) = of_kind(youtube, "youtube_auth_problem")
    assert (problem.level, problem.data["reason"]) == ("warning", "cookies")

    await youtube.search(f"warning:{COOKIE_WARNING}")
    assert len(of_kind(youtube, "youtube_auth_problem")) == 1
    monkeypatch.setattr(client, "AUTH_PROBLEM_INTERVAL", 0)
    await youtube.search(f"warning:{COOKIE_WARNING}")
    assert len(of_kind(youtube, "youtube_auth_problem")) == 2


async def test_other_warnings_are_not_a_problem(start):
    youtube = start()
    await youtube.search("warning:something else")
    assert "youtube_auth_problem" not in kinds(youtube)


async def test_bot_check_with_cookie_warning_is_cookies(start):
    youtube = start()
    with pytest.raises(YouTubeError) as caught:
        await youtube.search(f"error+warning:Sign in to confirm you're not a bot|{COOKIE_WARNING}")
    assert caught.value.kind == "cookies"
    assert [e.data["reason"] for e in of_kind(youtube, "youtube_auth_problem")] == ["cookies"]


@pytest.mark.parametrize("problem", ["", "cookies", "bot_check", "blocked"])
async def test_check_gives_the_problem(start, monkeypatch, problem):
    monkeypatch.setenv("ECA_TEST_PROBLEM", problem)
    # The answer has it, so nobody has to be told to check because of it.
    monkeypatch.setenv("ECA_TEST_CHECK", f"warning:{COOKIE_WARNING}")
    youtube = start()
    assert await youtube.check() == Access(problem or None, login=True)
    assert kinds(youtube) == ["youtube_job_started", "youtube_job_finished"]


async def test_check_without_a_result(start, monkeypatch):
    youtube = start()
    for name, value, kind in (
        ("ECA_TEST_CHECK", "error:<urlopen error x>", "network"),
        ("ECA_TEST_PROBLEM", "nonsense", "other"),
    ):
        with monkeypatch.context() as patch:
            patch.setenv(name, value)
            with pytest.raises(YouTubeError) as caught:
                await youtube.check()
        youtube.renew()  # the environment is that of the start
        assert caught.value.kind == kind


async def test_check_comes_after_everything_else(start, tmp_path):
    youtube = start(slots=1)
    blocker = await hold(youtube, tmp_path / "go")
    tasks = [asyncio.create_task(youtube.check())]
    await asyncio.sleep(0)
    tasks.append(await ask(youtube, "a", Priority.PREFETCH))
    (tmp_path / "go").touch()
    await asyncio.gather(blocker, *tasks)
    started = of_kind(youtube, "youtube_job_started")
    assert [event.data["name"] for event in started] == ["search", "resolve", "check"]


async def test_events_tell_whether_a_job_was_about_youtube(start):
    """A song of another site says nothing about our access to YouTube."""
    youtube = start()
    for key, title in (("yt:a", "a"), ("url:https://b/x?sig=SECRET", "error:x")):
        try:
            await youtube.resolve(Track(key, title))
        except YouTubeError:
            pass
    ended = [event for event in youtube.seen if event.kind != "youtube_job_started"]
    assert [event.data["youtube"] for event in ended] == [True, False]
    assert not any("SECRET" in str(event) for event in youtube.seen)


async def test_failure_nobody_waits_for_is_silent(start, caplog):
    caplog.set_level(logging.DEBUG)
    youtube = start(slots=1)
    task = asyncio.create_task(youtube.search("error:x"))
    await wait_until(lambda: youtube.jobs)
    task.cancel()
    await wait_until(lambda: not youtube.jobs)
    assert "Traceback" not in caplog.text


# --- The log ---


def test_every_job_has_a_name():
    source = Path(client.__file__).read_text(encoding="utf-8")
    assert set(re.findall(r'self\._run\(\s*"(\w+)"', source)) == client.JOB_NAMES.keys()


async def test_a_job_without_a_name_comes_to_an_end(start):
    youtube = start(slots=1)
    answer = await asyncio.wait_for(youtube._run("odd", {"query": "ok"}, dict), 5)
    assert answer and youtube.jobs == []
    with pytest.raises(YouTubeError):
        await asyncio.wait_for(youtube._run("odd", {"query": "error:x"}, dict), 5)
    assert await pid(youtube)  # its place is free again
    texts = [event.message for event in youtube.seen]
    assert texts[0] == "YouTube işi başladı: odd"
    assert texts[1].startswith("YouTube işi bitti: odd (")
    assert texts[3].startswith("YouTube işi başarısız: odd: ")


async def test_the_log_calls_a_job_by_its_name(start):
    youtube = start()
    await youtube.search("ok")
    started, finished = (event.message for event in youtube.seen)
    assert started == "YouTube işi başladı: Arama"
    assert finished.startswith("YouTube işi bitti: Arama (")
    assert [event.data["name"] for event in youtube.seen] == ["search", "search"]
