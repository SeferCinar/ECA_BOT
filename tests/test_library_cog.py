import asyncio

import disnake
import pytest
from discord_fakes import not_found
from discord_rig import GUILD, DiscordRig
from disnake.ext import commands as ext
from fakes import settle
from test_playlists import Folder

from eca_bot.core.playlists import Playlists
from eca_bot.discord_ui import library_cog
from eca_bot.discord_ui.pickers import QueueView
from eca_bot.model import Actor, Requester, Track
from eca_bot.storage.db import Database
from eca_bot.storage.history import Heard, History
from eca_bot.storage.playlists import PlaylistStore
from eca_bot.storage.recorder import Recorder
from eca_bot.youtube.errors import TEXTS, YouTubeError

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
    assert option.name == "query" and not option.required and option.max_length == 200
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


# --- /playlist ---

LIST = "https://www.youtube.com/playlist?list=PL1"


@pytest.fixture
async def lists(rig, tmp_path):
    """The rig with a database for playlists."""
    db = await Database.open(tmp_path / "bot.db")
    rig.folder = rig.commands._library = Folder()
    rig.library_cog._playlists = Playlists(rig.commands, PlaylistStore(db), rig.youtube, rig.folder)
    yield rig
    await db.close()


async def use(rig, sub_command, author=None, **options):
    """Use a sub command of /playlist the way disnake does."""
    cog, inter = rig.library_cog, rig.inter(author)
    child = cog.playlist.children[sub_command]
    try:
        await cog.playlist.callback(cog, inter)
        await child.callback(cog, inter, **options)
    except Exception as error:
        await cog.cog_slash_command_error(inter, ext.CommandInvokeError(error))
    await settle()
    return inter


async def fill(rig, name, *titles):
    rig.youtube.lists["PL1"] = ("", [Track(f"yt:{title}", title, "", 200) for title in titles])
    return await use(rig, "import", name=name, url=LIST)


def test_playlist_commands_are_registered():
    children = DiscordRig().library_cog.playlist.children
    options = {
        name: [option.name for option in child.body.options] for name, child in children.items()
    }
    assert options == {
        "list": [],
        "create": ["name"],
        "show": ["name"],
        "play": ["name"],
        "add": ["name", "song"],
        "remove": ["name", "position"],
        "link": ["name", "url"],
        "import": ["name", "url"],
        "delete": ["name"],
    }
    for name, child in children.items():
        assert 0 < len(child.description) <= 100
        for option in child.body.options:
            assert option.required and 0 < len(option.description) <= 100
        suggests = "name" in child.autocompleters
        assert suggests == (name not in ("list", "create", "link"))


async def test_playlist_from_start_to_end(lists):
    rig = lists
    created = await use(rig, "create", name="Yaz")
    assert created.names == ["defer", "edit"] and "**Yaz**" in created.text
    rig.youtube.found = [Track("yt:A", "A*", "S", 200)]
    added = (await use(rig, "add", name="yaz", song="a")).text
    assert r"**A\***" in added and "**Yaz**" in added
    assert "zaten" in (await use(rig, "add", name="yaz", song="a")).text
    imported = (await fill(rig, "yaz", "A", "B", "C")).text
    assert "2 şarkı aktarıldı" in imported and "1 şarkı zaten" in imported
    removed = (await use(rig, "remove", name="YAZ", position=2)).text
    assert "**B**" in removed and "**Yaz**" in removed and "**Yaz**" in imported

    shown = await use(rig, "list")
    assert shown.last["embed"].description == "**Yaz** · 2 şarkı"
    played = await use(rig, "play", name="yaz")
    assert "**Yaz** listesinden 2 şarkı" in played.text
    assert rig.title == "A*" and rig.queued == ["C"]
    assert rig.guild.me.voice.channel is rig.voice

    deleted = await use(rig, "delete", name="yaz")
    assert "**Yaz**" in deleted.text and "2 şarkı" in deleted.text
    empty = await use(rig, "list")
    assert empty.text.startswith("📭") and is_private(empty)


async def test_play_needs_a_voice_channel(lists):
    await fill(lists, "Yaz", "A")
    lists.events.clear()
    refused = await use(lists, "play", lists.veli, name="Yaz")
    assert "Önce bir ses kanalına" in refused.text and is_private(refused)
    (event,) = lists.of_kind("command")
    assert (event.data["action"], event.data["error"]) == ("playlist_play", refused.text)
    assert lists.player.current is None


async def test_names_with_markdown_are_shown_literally(lists):
    name, shown = "**x** @everyone", r"\*\*x\*\* @everyone"
    inters = [await use(lists, "create", name=name), await fill(lists, name, "A", "B")]
    lists.youtube.found = [Track("yt:C", "C", "", 200)]
    inters += [
        await use(lists, "add", name=name, song="c"),
        await use(lists, "remove", name=name, position=2),
        await use(lists, "play", name=name),
        await use(lists, "show", name=name),
        await use(lists, "list"),
        await use(lists, "delete", name=name),
        await use(lists, "link", name=name, url=LIST),
    ]
    for inter in inters:
        answer = inter.last
        embed = answer.get("embed")
        text = f"{embed.title} {embed.description}" if embed else answer["content"]
        assert shown in text and answer["allowed_mentions"].to_dict() == {"parse": []}
    inters[5].last["view"].stop()


async def test_what_is_left_out_is_told(lists):
    lost = lists.folder.files["eski"] = Track("file:eski.mp3", "Eski", source="file")
    await fill(lists, "Yaz", "A")
    await use(lists, "add", name="Yaz", song="eski")
    del lists.folder.files["eski"]
    played = await use(lists, "play", name="Yaz")
    assert "1 şarkı kuyruğa" in played.text and "1 şarkının dosyası" in played.text
    shown = await use(lists, "show", name="Yaz")
    assert lost.title in shown.last["embed"].description
    shown.last["view"].stop()

    text = (await fill(lists, "Büyük", *map(str, range(600)))).text
    assert "500 şarkı aktarıldı" in text and "gerisi alınmadı" in text
    await use(lists, "link", name="Bağlı", url=LIST)
    text = (await use(lists, "play", name="Bağlı")).text
    assert "500 şarkı kuyruğa" in text and "ilk 500" in text


async def test_show_turns_the_pages_of_a_saved_list(lists):
    await fill(lists, "Yaz", *(f"şarkı {number}" for number in range(1, 13)))
    shown = await use(lists, "show", name="yaz")
    embed, view = shown.last["embed"], shown.last["view"]
    assert embed.title == "📃 Yaz" and embed.description.startswith("**1.** şarkı 1 · `3:20`\n")
    assert "Sayfa 1/2 · 12 şarkı" in embed.footer.text
    await use(lists, "remove", name="yaz", position=1)
    turned = await lists.press(view, 1, lists.veli)
    assert turned.last["embed"].description == "**11.** şarkı 12 · `3:20`"  # as it is now
    await lists.choose(view, SELECT, 0)
    assert lists.title == "şarkı 12"
    await use(lists, "delete", name="yaz")
    gone = await lists.press(view, 0)
    assert "bir liste yok" in gone.text and is_private(gone)
    view.stop()


async def test_open_list_can_be_renamed(lists):
    await fill(lists, "Yaz", *map(str, range(11)))
    shown = await use(lists, "show", name="Yaz")
    await lists.library_cog._playlists.rename(GUILD, "Yaz", "Kış", VELI)
    turned = await lists.press(shown.last["view"], 1)
    assert "Kış" in turned.last["embed"].title and "**11.**" in turned.last["embed"].description
    shown.last["view"].stop()


async def test_show_asks_youtube_once_for_a_linked_list(lists):
    await fill(lists, "x", *map(str, range(25)))
    await use(lists, "link", name="Bağlı", url=LIST)
    lists.youtube.asked.clear()
    shown = await use(lists, "show", name="Bağlı")
    view = shown.last["view"]
    assert f"<{LIST}>" in shown.last["embed"].description
    await lists.press(view, 1)
    turned = await lists.press(view, 1)
    assert "Sayfa 3/3" in turned.last["embed"].footer.text
    assert len(lists.youtube.asked) == 1
    view.stop()


async def test_show_tells_that_a_linked_list_is_longer(lists):
    await fill(lists, "x", *map(str, range(501)))
    await use(lists, "link", name="Bağlı", url=LIST)
    shown = await use(lists, "show", name="Bağlı")
    turned = await lists.press(shown.last["view"], 1)
    for inter in (shown, turned):
        embed = inter.last["embed"]
        assert "ilk 500 şarkı" in embed.footer.text and "Liste daha uzun" in embed.description
    shown.last["view"].stop()

    lists.youtube.lists["PL1"] = ("", lists.youtube.lists["PL1"][1][:500])
    shown = await use(lists, "show", name="Bağlı")
    embed = shown.last["embed"]
    assert "· 500 şarkı" in embed.footer.text and "daha uzun" not in embed.description
    shown.last["view"].stop()


async def test_show_that_fails(lists):
    assert "bir liste yok" in (await use(lists, "show", name="yok")).text
    await use(lists, "create", name="Boş")
    assert "boş" in (await use(lists, "show", name="Boş")).text
    await fill(lists, "x", "A")
    await use(lists, "link", name="Bağlı", url=LIST)
    lists.youtube.lists["PL1"] = YouTubeError("network", "x")
    lists.events.clear()
    failed = await use(lists, "show", name="Bağlı")
    assert failed.text == TEXTS["network"] and is_private(failed)
    (event,) = lists.of_kind("command")
    assert event.data["action"] == "playlist_show"


async def test_long_lists_stay_within_the_limits(lists):
    for number in range(30):
        await use(lists, "create", name=f"{number:02}" + "*" * 58)
    embed = (await use(lists, "list")).last["embed"]
    assert len(embed.description) <= 4096 and "5 liste daha" in embed.description

    link = "https://x/" + "a" * 380
    songs = [Track(f"url:{number}", link, "", 360_000, link) for number in range(10)]
    lists.youtube.lists["PL1"] = ("", songs)
    await use(lists, "link", name="*" * 60, url=LIST)
    shown = await use(lists, "show", name="*" * 60)
    assert len(shown.last["embed"].description) <= 4096 and len(shown.last["embed"]) <= 6000
    shown.last["view"].stop()


async def test_names_are_suggested(lists, monkeypatch):
    for name in ("İSTANBUL **x**", "Yaz", "y" * 60):
        await use(lists, "create", name=name)
    lists.youtube.asked.clear()

    async def suggested(typed):
        command = lists.library_cog.playlist.children["play"]
        return await command.autocompleters["name"](lists.library_cog, lists.inter(), typed)

    assert await suggested(" istanbul ") == ["İSTANBUL **x**"]  # to be sent back as it is
    assert await suggested("") == ["İSTANBUL **x**", "Yaz", "y" * 60]
    assert await suggested("yok") == [] and lists.youtube.asked == []
    for number in range(30):
        await use(lists, "create", name=f"{number}")
    assert len(await suggested("")) == 25

    async def never(guild_id):
        await asyncio.get_running_loop().create_future()

    monkeypatch.setattr(library_cog, "SUGGEST_SECONDS", 0.01)
    monkeypatch.setattr(lists.library_cog._playlists, "all", never)
    assert await suggested("") == []
