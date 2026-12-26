import asyncio

import disnake
import pytest
from discord_fakes import not_found
from discord_rig import GUILD, DiscordRig
from fakes import settle

from eca_bot.discord_ui.pickers import QueueView
from eca_bot.model import Actor, Requester, Track
from eca_bot.storage.db import Database
from eca_bot.storage.history import Heard, History
from eca_bot.storage.recorder import Recorder

VELI = Actor(Requester(7, "Veli"), "discord")
SELECT = 2  # the place of the menu in the view, after the two buttons


class FakeHistory:
    """`songs` are all songs, the latest first. `error` is raised, `hold` waited for."""

    def __init__(self):
        self.songs = []
        self.hold = None

    async def page(self, guild_id, query="", number=0, size=10):
        assert guild_id == GUILD
        if self.hold:
            await self.hold
        found = [heard for heard in self.songs if query in heard.track.title]
        pages = max(1, -(-len(found) // size))
        start = min(number, pages - 1) * size
        return found[start : start + size], pages


@pytest.fixture
async def rig():
    rig = DiscordRig()
    rig.history = rig.library_cog._history = FakeHistory()
    await rig.cog.cog_load()
    yield rig
    await rig.close()


def heard(*titles, by="Ali", times=1):
    tracks = [Track(f"yt:{title}", title, "Sanatçı", 200) for title in titles]
    return [Heard(track, by, 1_700_000_000.7, times) for track in tracks]


async def ask(rig, query=""):
    """Returns the interaction and the view of the answer."""
    inter = await rig.run("history", query=query)
    return inter, inter.last["view"]


def labels(view):
    return [option.label for option in view.children[SELECT].options]


def is_private(inter):
    return inter.last["ephemeral"] and inter.last["allowed_mentions"].to_dict() == {"parse": []}


def test_history_is_registered():
    command = DiscordRig().library_cog.history
    assert command.body.contexts == disnake.InteractionContextTypes(guild=True)
    (option,) = command.body.options
    assert option.name == "query" and not option.required
    assert 0 < len(option.description) <= 100 and 0 < len(command.description) <= 100


# --- What it shows ---


async def test_history_lists_the_songs(rig):
    rig.history.songs = heard("*A*", by="V_li", times=3) + heard("B", by="Autoplay") + heard("C")
    rig.history.songs += [Heard(Track("url:x", "", url="https://x/a?key=1"), "", 5.0, 1)]
    inter, view = await ask(rig)
    assert inter.names == ["defer", "edit"] and not inter.log[0][1]["ephemeral"]
    embed = inter.last["embed"]
    assert embed.description.splitlines() == [
        r"**1.** \*A\* · `3:20` · V\_li · <t:1700000000:R> · 3 kez",
        "**2.** B · `3:20` · Autoplay · <t:1700000000:R>",
        "**3.** C · `3:20` · Ali · <t:1700000000:R>",
        "**4.** Adsız şarkı · `?` · Bilinmiyor · <t:5:R>",
    ]
    assert labels(view) == ["1. *A*", "2. B", "3. C", "4. Adsız şarkı"]
    back, forward, menu = view.children
    assert back.disabled and forward.disabled
    assert menu.options[0].description == "Sanatçı · 3:20" and menu.options[3].description is None
    view.stop()


async def test_song_that_is_only_an_address(rig):
    secret = "https://user:pass@example.com/a.mp3?token=geheim"
    open_one = "https://example.com/b.mp3"
    rig.history.songs = [
        Heard(Track(f"url:{link}", link, url=link), "Ali", 5.0, 1) for link in (secret, open_one)
    ]
    inter, view = await ask(rig)
    text = inter.last["embed"].description
    assert "example.com/a.mp3" in text and f"<{open_one}>" in text
    assert labels(view) == ["1. example.com/a.mp3", f"2. {open_one}"]
    assert not any(word in text + labels(view)[0] for word in ("geheim", "pass"))
    view.stop()


async def test_long_titles_stay_within_the_limits(rig):
    nasty, link = "*_" * 300, "https://x/" + "a" * 380
    track = Track("yt:x", nasty, nasty, 360_000)
    rig.history.songs = [Heard(track, nasty, 1e10, 100_000)] * 9
    rig.history.songs += [Heard(Track(f"url:{link}", link, url=link), nasty, 1e10, 1)]
    inter = await rig.run("history", query="")
    embed, view = inter.last["embed"], inter.last["view"]
    assert len(embed.description) <= 4096 and len(embed) <= 6000
    for option in view.children[SELECT].options:
        assert all(len(text or "") <= 100 for text in (option.label, option.value))
        assert len(option.description or "") <= 100
    view.stop()

    rig.history.songs = heard("*" * 5000)
    inter, view = await ask(rig, "*" * 5000)
    assert len(inter.last["embed"].title) <= 256
    view.stop()


async def test_nothing_to_show(rig):
    empty = await rig.run("history", query="  ")
    assert empty.names == ["defer", "delete", "followup"] and is_private(empty)
    missing = await rig.run("history", query="*yok*")
    assert is_private(missing) and r"\*yok\*" in missing.text
    assert empty.text.startswith("📭") and missing.text.startswith("🔍")


# --- Choosing ---


async def test_choice_queues_the_song(tmp_path):
    db = await Database.open(tmp_path / "bot.db")
    rig = DiscordRig()
    rig.library_cog._history = History(db)
    recorder = Recorder(db, rig.bus)
    await rig.cog.cog_load()
    await rig.run("join")
    for title in ("A", "B"):  # B is the latest
        await rig.commands.add_track(GUILD, Track(f"yt:{title}", title, "S", 200), VELI)
        await settle()
        rig.deck.play(5)
        await rig.run("skip")
    await rig.run("leave")
    await recorder.flush()

    rig.events.clear()
    _, view = await ask(rig)
    assert labels(view) == ["1. B", "2. A"]
    chosen = await rig.choose(view, SELECT, 1)
    assert rig.title == "A" and rig.player.current.requester == Requester(1, "Ali")
    assert rig.player.current.track == Track("yt:A", "A", "S", 200)
    assert rig.guild.me.voice.channel is rig.voice
    assert chosen.names == ["edit_message", "followup"] and "**A**" in chosen.text
    assert chosen.log[0][1]["view"] is view  # to be used again, also for the same song
    (event,) = rig.of_kind("command")
    assert (event.data["action"], event.data["user_name"]) == ("add_track", "Ali")

    # Anybody can choose, from the same channel.
    rig.veli.enter(rig.voice)
    await rig.choose(view, SELECT, 1, rig.veli)
    assert rig.queued == ["A"] and rig.player.queue.items[0].requester == Requester(7, "Veli")

    view.stop()
    await rig.close()
    await recorder.close()
    await db.close()


async def test_choice_needs_the_right_voice_channel(rig):
    rig.history.songs = heard("A")
    _, view = await ask(rig)
    rig.events.clear()
    refused = await rig.choose(view, SELECT, 0, rig.veli)
    assert refused.names == ["edit_message", "followup"] and is_private(refused)
    assert "Önce bir ses kanalına" in refused.text
    (event,) = rig.of_kind("command")
    assert (event.data["action"], event.data["error"]) == ("add_track", refused.text)

    await rig.run("join")
    rig.veli.enter(rig.other_voice)
    refused = await rig.choose(view, SELECT, 0, rig.veli)
    assert is_private(refused) and "Genel" in refused.text
    assert rig.player.current is None and rig.queued == []
    view.stop()


async def test_tracks_keep_the_order_of_calls(rig):
    rig.history.songs = heard("Z")
    _, view = await ask(rig)
    found = rig.youtube.found = asyncio.get_running_loop().create_future()
    slow = asyncio.create_task(rig.run("play", query="search"))
    await settle()
    choosing = asyncio.create_task(rig.choose(view, SELECT, 0))
    await settle()
    assert rig.player.current is None and not choosing.done()
    found.set_result([Track("yt:S", "S", "", 200)])
    await asyncio.gather(slow, choosing)
    assert (rig.title, rig.queued) == ("S", ["Z"])
    view.stop()


# --- Pages ---


async def test_everybody_turns_the_pages(rig):
    rig.history.songs = heard(*(f"şarkı {number}" for number in range(1, 26)))
    _, view = await ask(rig, "şarkı")
    menu = view.children[SELECT]
    assert labels(view)[0] == "1. şarkı 1" and len(menu.options) == 10
    turned = await rig.press(view, 1, rig.veli)
    assert turned.names == ["defer", "edit"] and turned.last["view"] is view
    assert "**11.** şarkı 11 " in turned.last["embed"].description
    assert "Sayfa 2/3" in turned.last["embed"].footer.text
    assert labels(view)[0] == "11. şarkı 11"

    old = menu.options[0].value
    await rig.press(view, 1)
    back, forward = view.children[:2]
    assert forward.disabled and not back.disabled and len(menu.options) == 5
    # Somebody chose from the page before while it was turned.
    await rig.choose(view, SELECT, old)
    assert rig.title == "şarkı 11"

    rig.history.songs = rig.history.songs[:12]  # there are fewer pages now
    turned = await rig.press(view, 1)
    assert "Sayfa 2/2" in turned.last["embed"].footer.text and forward.disabled
    view.stop()


async def test_turning_is_acknowledged_before_the_history_is_read(rig):
    rig.history.songs = heard(*"ABCDEFGHIJKLM")
    _, view = await ask(rig)
    rig.history.hold = asyncio.get_running_loop().create_future()
    turning = asyncio.create_task(rig.press(view, 1))
    await settle()
    assert rig.inters[-1].names == ["defer"]
    rig.history.hold.set_result(None)
    assert (await turning).names == ["defer", "edit"]
    view.stop()


async def test_controls_go_away(rig):
    rig.history.songs = heard("A")
    inter, view = await ask(rig)
    assert view.timeout
    await view.on_timeout()
    assert inter.last == {"content": None, "view": None}

    # Discord takes changes for 15 minutes after an interaction, so the latest one has to do it.
    chosen = await rig.choose(view, SELECT, 0)
    await view.on_timeout()
    assert chosen.last == {"content": None, "view": None}
    view.stop()


async def test_press_that_was_not_answered_does_not_count_as_a_use(rig):
    rig.history.songs = heard(*"ABCDEFGHIJKLM")
    inter, view = await ask(rig)
    menu = view.children[SELECT]
    await press_too_late(rig, view, view.children[1], "defer")
    await press_too_late(rig, view, menu, "edit_message", values=[menu.options[0].value])
    await view.on_timeout()
    assert inter.last == {"content": None, "view": None}
    view.stop()

    asked = rig.inter()
    view = QueueView(rig.player, asked)
    await press_too_late(rig, view, view.children[1], "edit_message")
    await view.on_timeout()
    assert asked.last == {"content": None, "view": None}
    view.stop()


async def press_too_late(rig, view, item, answer, values=()):
    """Discord does not know the interaction any more when it gets its `answer`."""
    late = rig.inter(component=True)
    late.values, late.errors[answer] = values, not_found(10062)
    await view._scheduled_task(item, late)
    await settle()
    assert late.log == []


# --- Around it ---


async def test_history_counts_as_a_use_of_the_channel(rig, monkeypatch):
    rig.history.songs = heard("A")
    used = []
    monkeypatch.setattr(rig.cog.notices, "use", lambda *args: used.append(("notices", *args)))
    monkeypatch.setattr(rig.cog.cards, "offer", lambda *args: used.append(("offer", *args)))
    monkeypatch.setattr(rig.cog.cards, "use", lambda *args: used.append(("card", *args)))
    _, view = await ask(rig)
    assert used == [("notices", GUILD, rig.text), ("offer", GUILD, rig.text)]
    await rig.choose(view, SELECT, 0)
    assert used[2:] == [("card", GUILD, rig.text)]
    view.stop()
