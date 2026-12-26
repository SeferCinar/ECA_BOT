"""The playing song as the status of the bot."""

import asyncio
import time

import disnake
import pytest
from discord_rig import until
from fakes import Rig, settle, song

from eca_bot.discord_ui import presence
from eca_bot.discord_ui.presence import Presence, presence_text
from eca_bot.model import QueueItem, Requester, Track

DELAY = 0.03
WINDOW = 0.5


class PresenceRig(Rig):
    """One guild. `shown` has every status that Discord got; `hold` keeps it from taking one."""

    def __init__(self):
        super().__init__()
        self.players = [self.player]
        self.shown = []
        self.times = []
        self.error = None
        self.hold = None
        self.presence = Presence(self, self)
        self.presence.start()

    async def change_presence(self, *, activity=None, status=None):
        self.times.append(time.monotonic())
        if self.hold:
            await self.hold
        if self.error:
            raise self.error
        if activity is not None:
            assert activity.type is disnake.ActivityType.listening
            activity = activity.to_dict()["name"]
        self.shown.append(activity)

    async def quiet(self):
        await asyncio.sleep(2 * DELAY)
        await settle()


@pytest.fixture
async def rig(monkeypatch):
    monkeypatch.setattr(presence, "UPDATE_DELAY", DELAY)
    monkeypatch.setattr(presence, "WINDOW", WINDOW)
    rig = PresenceRig()
    yield rig
    rig.presence.stop()
    await rig.player.detach()


def by(title, artist="", **details):
    return QueueItem(Track("yt:x", title, artist, 200, **details), Requester(1, "Ali"))


async def playing(*items):
    rig = Rig()
    await rig.play(*items)
    return rig.player


# --- The text ---


async def test_text_of_a_song():
    player = await playing(by("Şarkı", "Sanatçı"))
    assert presence_text([player]) == "Şarkı - Sanatçı"
    player.pause()
    assert presence_text([player]) == "⏸ Şarkı - Sanatçı"
    await player.detach()
    assert presence_text([player]) is None and presence_text([]) is None


async def test_text_without_an_artist_is_only_the_title():
    player = await playing(by("  Bir\n*Şarkı*_ "))
    assert presence_text([player]) == "Bir *Şarkı*_"  # a status knows no markdown
    await player.detach()


async def test_long_text_is_cut():
    player = await playing(by("x" * 100, "y" * 100))
    player.pause()
    text = presence_text([player])
    assert len(text) == 128 and text.startswith("⏸ x") and text.endswith("…")
    await player.detach()


async def test_address_is_shown_without_its_secrets():
    link = "https://ali:pw@example.com/a.mp3?token=geheim"
    player = await playing(by(link, url=link))
    assert presence_text([player]) == "example.com/a.mp3"
    await player.detach()


async def test_first_guild_that_plays_is_shown():
    players = [Rig().player, *[await playing(by(title)) for title in "ABC"]]
    assert presence_text(players) == "A"
    players[1].pause()
    assert presence_text(players) == "B"  # what can be heard goes first
    for player in players[2:]:
        await player.detach()
    assert presence_text(players) == "⏸ A"
    await players[1].detach()


# --- When it is sent ---


async def test_presence_follows_the_song(rig):
    await rig.play(by("A", "Ali"))
    await asyncio.sleep(DELAY / 2)
    assert rig.shown == []
    await rig.quiet()
    assert rig.shown == ["A - Ali"]

    rig.player.add([song(name) for name in "BCDEFG"])
    for _ in range(5):
        rig.player.skip(Requester(1, "Ali"))
        await settle()
    await rig.quiet()
    assert rig.shown == ["A - Ali", "F"]

    rig.player.pause()
    await rig.quiet()
    rig.player.stop()
    await rig.quiet()
    assert rig.shown[2:] == ["⏸ F", None]


async def test_nothing_is_sent_without_another_text(rig):
    rig.player.set_volume(20)
    await rig.quiet()
    assert rig.times == []
    await rig.play(song("A"))
    await rig.quiet()
    rig.player.set_volume(30)
    rig.player.pause()
    rig.player.resume()
    await rig.quiet()
    assert rig.shown == ["A"]


async def test_no_task_while_nothing_changes(rig):
    await rig.play(song("A"))
    assert rig.presence._task is not None
    await rig.quiet()
    assert rig.presence._task.done()


async def test_steady_skips_stay_below_the_limit(rig):
    """Discord takes 5 updates in 20 seconds."""
    names = [f"S{n}" for n in range(40)]
    await rig.play(*map(song, names))
    began = time.monotonic()
    while time.monotonic() - began < 1.5 * WINDOW:
        rig.player.skip(Requester(1, "Ali"))
        await asyncio.sleep(DELAY)
    assert 5 <= len(rig.times) <= 8
    for first, fifth in zip(rig.times, rig.times[4:], strict=False):
        assert fifth - first >= 0.95 * WINDOW
    await until(lambda: rig.shown[-1] == rig.title)  # the last one is not lost


async def test_failed_presence_update_is_tried_with_the_next_change(rig, caplog):
    rig.error = ConnectionResetError("Cannot write to closing transport")
    await rig.play(song("A"))
    await rig.quiet()
    assert len(rig.times) == 1 and "Cannot write" in caplog.text
    assert "Traceback" not in caplog.text

    rig.error = None
    await rig.quiet()
    assert rig.shown == []
    rig.player.set_volume(20)  # any change will do
    await rig.quiet()
    assert rig.shown == ["A"]


async def test_unexpected_error_does_not_end_it(rig, caplog):
    rig.error = RuntimeError("boom")
    await rig.play(song("A"))
    await rig.quiet()
    assert "boom" in caplog.text and "Traceback" in caplog.text
    rig.error = None
    rig.player.pause()
    await rig.quiet()
    assert rig.shown == ["⏸ A"]


# --- Sessions ---


async def test_new_session_gets_the_status_again(rig):
    await rig.play(song("A"))
    await rig.quiet()
    rig.presence.on_disconnect()
    rig.player.pause()
    await rig.quiet()
    assert rig.shown == ["A"]  # nobody would get it
    rig.player.resume()
    rig.presence.on_ready()
    await rig.quiet()
    assert rig.shown == ["A", "A"]


async def test_new_session_while_nothing_plays(rig):
    rig.presence.on_disconnect()
    rig.presence.on_ready()
    await rig.quiet()
    assert rig.times == []


async def test_new_session_during_an_update(rig):
    held = rig.hold = asyncio.get_running_loop().create_future()
    await rig.play(song("A"))
    await until(lambda: rig.times)
    rig.presence.on_disconnect()
    rig.presence.on_ready()
    rig.hold = None
    held.set_result(None)  # it went to the old session
    await until(lambda: len(rig.shown) == 2)
    assert rig.shown == ["A", "A"]


async def test_resumed_session_gets_the_status_again(rig):
    """What was sent just before the outage was noticed may never have arrived."""
    await rig.play(song("A"))
    await rig.quiet()
    rig.presence.on_disconnect()
    rig.presence.on_resumed()
    await rig.quiet()
    assert rig.shown == ["A", "A"]


@pytest.mark.parametrize("moment", ["waiting", "sending"])
async def test_stop(rig, moment):
    if moment == "sending":
        rig.hold = asyncio.get_running_loop().create_future()
    await rig.play(song("A"))
    if moment == "sending":
        await until(lambda: rig.times)
    rig.presence.stop()
    await settle()
    assert rig.presence._task.cancelled()
    rig.player.pause()
    rig.presence.on_ready()
    await rig.quiet()
    assert rig.shown == []
