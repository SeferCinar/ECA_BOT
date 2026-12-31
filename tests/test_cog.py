import asyncio

import aiohttp
import disnake
import pytest
from discord_fakes import ALL, FakeTextChannel, forbidden, not_found
from discord_rig import GUILD, DiscordRig, until
from disnake.ext import commands as ext
from fakes import settle, song

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.events import Event, EventBus
from eca_bot.core.settings import BOT
from eca_bot.discord_ui import card_manager, channels, cog, notices, pickers
from eca_bot.discord_ui.cog import MusicCog
from eca_bot.discord_ui.pages import queue_embed
from eca_bot.discord_ui.pickers import QueueView
from eca_bot.model import Actor, QueueItem, Requester, Track
from eca_bot.storage.db import Database
from eca_bot.storage.events import Events
from eca_bot.storage.recorder import Recorder
from eca_bot.youtube.errors import YouTubeError

COMMANDS = (
    "join leave play search skip previous stop pause resume queue nowplaying seek loop "
    "filter crossfade volume remove clear shuffle autoplay logs help"
).split()
SETTINGS = "show normalize leave card alerts recaps timezone".split()


@pytest.fixture
async def rig():
    rig = DiscordRig()
    await rig.cog.cog_load()
    rig.youtube.found = found("Bir", "İki", "Üç", "Dört", "Beş", "Altı")
    yield rig
    await rig.close()


@pytest.fixture
async def playing(rig):
    """The bot is with Ali and plays A; B and C wait."""
    await rig.run("join")
    rig.player.add([song("A"), song("B"), song("C")])
    await settle()
    rig.deck.play(60)
    return rig


def found(*titles):
    return [Track(f"yt:{title}", title, "Sanatçı", 200) for title in titles]


def is_private(inter):
    """Only the asker sees the error, and nobody is left with "thinking..."."""
    name, payload = inter.log[-1]
    if inter.names[0] == "defer" and not inter.component:
        assert inter.names[-2:] == ["delete", "followup"]
    return payload["ephemeral"] and payload["allowed_mentions"].to_dict() == {"parse": []}


# --- Registration ---


async def test_every_command_is_registered():
    flags = ext.CommandSyncFlags.none()
    bot = ext.InteractionBot(intents=disnake.Intents.none(), command_sync_flags=flags)
    commands = Commands(None, EventBus(), None, None, None, None)
    bot.add_cog(MusicCog(bot, commands, None, None, None, None, None))
    await settle()
    assert sorted(command.name for command in bot.slash_commands) == sorted(COMMANDS)
    options = {}
    for command in bot.slash_commands:
        body = command.body.to_dict()
        assert 0 < len(command.description) <= 100
        assert body["contexts"] == [disnake.InteractionContextTypes(guild=True).values[0]]
        for option in command.options:
            assert 0 < len(option.description) <= 100
            options[command.name, option.name] = option
    query = options["play", "query"].description
    assert "liste" in query and "dosya" in query
    assert set(options) == {
        ("play", "query"),
        ("play", "download"),
        ("search", "query"),
        ("seek", "position"),
        ("remove", "position"),
        ("loop", "mode"),
        ("filter", "effect"),
        ("crossfade", "seconds"),
        ("volume", "vol"),
        ("autoplay", "state"),
    }
    limits = {name: (o.min_value, o.max_value) for (name, _), o in options.items()}
    assert limits["volume"] == (0, 100) and limits["crossfade"] == (0, 12)
    assert limits["remove"][0] == 1
    assert [c.value for c in options["loop", "mode"].choices] == ["off", "song", "queue"]
    assert options["filter", "effect"].choices and options["autoplay", "state"].choices
    assert [c.name for c in options["play", "download"].choices] == ["aç", "kapat"]
    assert not options["play", "download"].required

    assert [type(view).__name__ for view in bot.persistent_views] == ["CardView"]
    bot.remove_cog("MusicCog")
    assert bot.slash_commands == set() or not list(bot.slash_commands)


# --- Voice ---


async def test_play_defers_first(rig):
    order = []
    play, connect = rig.commands.play, rig.voice.connect

    async def spy_play(*args, **options):
        order.append(("play", inter.names.copy()))
        return await play(*args, **options)

    async def spy_connect(**options):
        order.append(("connect", inter.names.copy()))
        return await connect(**options)

    rig.commands.play, rig.voice.connect = spy_play, spy_connect
    inter = rig.inter()
    await rig.run("play", inter=inter, query="bir şarkı")
    assert order == [("connect", ["defer"]), ("play", ["defer"])]
    assert inter.names == ["defer", "edit"] and "**Bir**" in inter.text
    assert rig.title == "Bir"
    event = rig.of_kind("command")[-1]
    assert (event.data["via"], event.data["user_id"]) == ("discord", 1)
    await until(lambda: rig.text.messages)


async def test_simultaneous_plays_connect_once(rig):
    rig.voice.outcome = asyncio.get_running_loop().create_future()
    rig.veli.enter(rig.voice)
    runs = [
        asyncio.create_task(rig.run("play", author, query="x")) for author in (rig.ali, rig.veli)
    ]
    await settle()
    rig.voice.outcome.set_result(None)
    inters = await asyncio.gather(*runs)
    assert rig.voice.connects == 1
    assert all("kuyruğa" in i.text or "birazdan" in i.text for i in inters)
    assert rig.title == "Bir" and rig.queued == ["Bir"]


@pytest.mark.parametrize("failure", ["error", "timeout", "cancel", "never connected"])
async def test_failed_connect_leaves_nothing(rig, monkeypatch, failure):
    monkeypatch.setattr(channels, "CONNECT_TIMEOUT", 0.02)
    held = asyncio.get_running_loop().create_future()
    rig.voice.outcome = disnake.ClientException("no") if failure == "error" else held
    if failure == "never connected":
        held = None
        monkeypatch.setattr("discord_fakes.FakeVoiceClient.is_connected", lambda self: False)
        rig.voice.outcome = None
    task = asyncio.create_task(rig.run("play", query="x"))
    if failure == "cancel":
        await settle()
        assert rig.guild.voice_client is not None
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        inter = await task
        assert is_private(inter) and "bağlanamadım" in inter.text
    assert rig.guild.voice_client is None and rig.guild.me.voice is None
    assert rig.player.output is None

    monkeypatch.undo()
    rig.voice.outcome = None
    await rig.run("join")
    assert rig.player.output.alive


async def test_user_error_is_ephemeral(rig):
    rig.ali.enter(None)
    inter = await rig.run("play", query="x")
    assert inter.names == ["defer", "delete", "followup"]
    assert is_private(inter) and "Önce bir ses kanalına katılman gerek" in inter.text
    assert rig.voice.connects == 0 and rig.text.requests == []

    inter = await rig.run("queue")
    assert inter.names == ["send"] and is_private(inter)


@pytest.mark.parametrize(
    ("missing", "text"), [("view_channel", "görme"), ("connect", "bağlanma"), ("speak", "konuşma")]
)
async def test_missing_permission(rig, missing, text):
    rig.voice.permissions = disnake.Permissions(ALL.value)
    setattr(rig.voice.permissions, missing, False)
    inter = await rig.run("join")
    assert is_private(inter) and text in inter.text
    assert rig.voice.connects == 0


async def test_full_channel(rig):
    rig.voice.user_limit = 1
    assert "dolu" in (await rig.run("join")).text
    rig.voice.permissions = disnake.Permissions(ALL.value, move_members=True)
    assert "katıldım" in (await rig.run("join")).text


async def test_stage_channel(rig):
    rig.voice.type = disnake.ChannelType.stage_voice
    assert "sahne" in (await rig.run("join")).text
    assert rig.voice.connects == 0
    rig.voice.permissions = disnake.Permissions(ALL.value, mute_members=True)
    assert "katıldım" in (await rig.run("join")).text
    assert rig.guild.me.voice.suppress is False


async def test_stage_that_does_not_let_the_bot_speak(rig):
    rig.voice.type = disnake.ChannelType.stage_voice
    rig.voice.permissions = disnake.Permissions(ALL.value, mute_members=True)

    async def edit(**_):
        raise forbidden()

    rig.guild.me.edit = edit
    assert "sahne" in (await rig.run("join")).text
    assert rig.guild.voice_client is None


async def test_moves_only_if_nobody_listens(playing):
    rig = playing
    rig.veli.enter(rig.other_voice)
    inter = await rig.run("play", rig.veli, query="x")
    assert is_private(inter) and "Genel" in inter.text
    assert rig.queued == ["B", "C"]

    rig.ali.enter(None)
    inter = await rig.run("join", rig.veli)
    assert "**Oyun** kanalına taşındım" in inter.text
    assert rig.guild.me.voice.channel is rig.other_voice
    assert (rig.voice.connects, rig.other_voice.connects) == (1, 0)
    assert rig.title == "A"


async def test_play_after_a_kick_connects_again(playing, monkeypatch):
    """disnake keeps the old client for a while; the queue goes on in a new one."""
    rig = playing
    monkeypatch.setattr("eca_bot.discord_ui.voice.AWAY_SECONDS", 0.05)
    old = rig.guild.voice_client
    rig.guild.me.enter(None)
    old.up = False
    await rig.run("play", query="x")
    assert rig.voice.connects == 2 and rig.guild.voice_client is not old
    assert rig.player.output.alive
    assert rig.title == "A" and rig.queued == ["B", "C", "Bir"]
    assert rig.of_kind("voice_lost") == []


async def test_leave_keeps_the_queue(playing):
    rig = playing
    rig.veli.enter(rig.other_voice)
    assert is_private(await rig.run("leave", rig.veli))
    inter = await rig.run("leave")
    assert "ayrıldım" in inter.text
    assert rig.guild.voice_client is None and rig.player.output is None
    assert rig.queued == ["A", "B", "C"]
    assert "Zaten" in (await rig.run("leave")).text


async def test_play_after_a_leave_does_not_bring_autoplay_back(rig):
    pick, waiting = (song(name, autoplay=True) for name in "PQ")
    await rig.run("join")
    rig.player.add([pick, waiting])
    await settle()
    await rig.run("leave")
    await rig.run("play", query="x")
    assert rig.title == "Bir" and rig.queued == []


async def test_join_goes_on_with_autoplay_songs(rig):
    pick = song("P", autoplay=True)
    await rig.run("join")
    rig.player.add([pick])
    await settle()
    await rig.run("leave")
    inter = await rig.run("join")
    assert "katıldım" in inter.text and rig.player.current is pick
    decks = len(rig.decks)
    await rig.run("join")
    assert rig.player.current is pick and len(rig.decks) == decks


OFFLINE = [ConnectionResetError("gateway is down"), "silent"]


@pytest.mark.parametrize("offline", OFFLINE)
async def test_leave_tells_when_it_did_not_leave(playing, monkeypatch, offline):
    """disnake forgets its client in any case; Discord may still show the bot in the channel."""
    rig = playing
    monkeypatch.setattr(channels, "LEAVE_TIMEOUT", 0.02)
    rig.guild.offline = offline
    for _ in range(2):
        inter = await rig.run("leave")
        assert is_private(inter) and "ayrılamadım" in inter.text
        assert rig.guild.voice_client is None and rig.guild.me.voice is not None
    rig.guild.offline = None
    assert "👋" in (await rig.run("leave")).text
    assert rig.guild.me.voice is None and rig.queued == ["A", "B", "C"]


@pytest.mark.parametrize("offline", OFFLINE)
async def test_join_clears_a_leftover_first(rig, monkeypatch, offline):
    monkeypatch.setattr(channels, "LEAVE_TIMEOUT", 0.02)
    rig.guild.me.enter(rig.other_voice)
    rig.guild.offline = offline
    assert is_private(await rig.run("join"))
    assert rig.voice.connects == 0
    rig.guild.offline = None
    assert "Genel" in (await rig.run("join")).text
    assert rig.guild.moves == [None] and rig.voice.connects == 1


async def test_hanging_requests_do_not_hold_the_lock(rig, monkeypatch):
    async def hang(*_, **__):
        await asyncio.get_running_loop().create_future()

    monkeypatch.setattr(channels, "SPEAK_TIMEOUT", 0.02)
    monkeypatch.setattr(channels, "MOVE_TIMEOUT", 0.02)
    stage_rights = disnake.Permissions(ALL.value, mute_members=True)
    rig.voice.type, rig.voice.permissions = disnake.ChannelType.stage_voice, stage_rights
    edit, rig.guild.me.edit = rig.guild.me.edit, hang
    async with asyncio.timeout(2):
        inter = await rig.run("join")
        assert is_private(inter) and "sahne" in inter.text
        assert rig.guild.voice_client is None

        rig.guild.me.edit = edit
        await rig.run("join")
        rig.guild.voice_client.move_to = hang
        rig.ali.enter(rig.other_voice)
        inter = await rig.run("join")
        assert is_private(inter) and "geçemedim" in inter.text


@pytest.mark.parametrize("name", ["join", "leave"])
async def test_voice_commands_send_one_event(rig, name):
    await rig.run("join")
    rig.events.clear()
    await rig.run(name)
    (event,) = rig.of_kind("command")
    data = event.data
    assert (data["action"], data["via"], data["user_id"]) == (name, "discord", 1)
    assert event.guild_id == GUILD and "error" not in data

    rig.ali.enter(None)
    rig.events.clear()
    inter = await rig.run(name)
    assert is_private(inter)
    (event,) = rig.of_kind("command")
    assert event.data["action"] == name and event.data["error"] == inter.text


async def test_previous_from_idle_brings_the_card(rig, monkeypatch):
    monkeypatch.setattr(card_manager, "MIN_INTERVAL", 0.01)
    await rig.run("join")
    rig.player.add([song("A")])
    await settle()
    await rig.run("skip")
    assert rig.player.current is None
    new = FakeTextChannel(81)
    await rig.run("previous", channel=new)
    await until(lambda: new.messages)
    assert new.messages[0].shown["embed"].title == "A"


CHANGES = {
    "skip": {},
    "previous": {},
    "stop": {},
    "pause": {},
    "resume": {},
    "seek": {"position": "10"},
    "loop": {"mode": None},
    "filter": {"effect": "8d"},
    "crossfade": {"seconds": 3},
    "volume": {"vol": 3},
    "remove": {"position": 1},
    "clear": {},
    "shuffle": {},
    "autoplay": {"state": None},
}


@pytest.mark.parametrize("name", CHANGES)
async def test_changes_need_the_same_voice_channel(playing, name):
    rig = playing
    rig.veli.enter(rig.other_voice)
    rig.events.clear()
    inter = await rig.run(name, rig.veli, **CHANGES[name])
    assert is_private(inter) and "Genel" in inter.text
    (event,) = rig.events  # nothing changed, but the log tells who was refused and why
    data = event.data
    assert (event.kind, data["action"], data["user_name"]) == ("command", name, "Veli")
    assert data["error"] == inter.text and data["via"] == "discord"


async def test_play_that_is_refused_sends_one_event(rig):
    rig.ali.enter(None)
    inter = await rig.run("play", query="x")
    assert is_private(inter) and "Önce bir ses kanalına" in inter.text
    (event,) = rig.of_kind("command")
    assert (event.data["action"], event.data["error"]) == ("play", inter.text)


# --- What /play suggests ---


@pytest.fixture
async def remembering(rig):
    """The bot knows A* as a favorite of Ali, and the list Yaz with B and C."""
    await rig.with_marks()
    ali = Actor(Requester(1, "Ali"), "web")
    await rig.favorites.add(GUILD, 1, found("A*")[0], ali)
    await rig.lists.create(GUILD, "Yaz", ali)
    rig.youtube.lists["PL1"] = ("", found("B", "C"))
    await rig.lists.import_(GUILD, "Yaz", "https://youtube.com/playlist?list=PL1", ali)
    rig.events.clear()
    rig.youtube.asked.clear()
    return rig


async def suggested(rig, typed=""):
    complete = rig.cog.play.autocompleters["query"]
    return {choice.name: choice.value for choice in await complete(rig.cog, rig.inter(), typed)}


async def test_play_with_a_suggested_song_asks_youtube_for_nothing_else(remembering):
    rig = remembering
    choices = await suggested(rig)
    assert list(choices) == ["❤️ A* · Sanatçı", "📃 Yaz"]
    inter = await rig.run("play", query=choices["❤️ A* · Sanatçı"])
    assert r"**A\***" in inter.text and rig.title == "A*"
    assert not any(isinstance(asked, str) and "song:" in asked for asked in rig.youtube.asked)
    assert [e.data["action"] for e in rig.of_kind("command")] == ["add_track"]


async def test_play_with_a_suggested_list_queues_the_list(remembering):
    rig = remembering
    inter = await rig.run("play", query=(await suggested(rig, "yaz"))["📃 Yaz"])
    assert "**Yaz** listesinden 2 şarkı" in inter.text
    assert rig.title == "B" and rig.queued == ["C"]


async def test_play_with_a_list_deleted_meanwhile(remembering):
    rig = remembering
    value = (await suggested(rig, "yaz"))["📃 Yaz"]
    await rig.lists.delete(GUILD, "Yaz", Actor(Requester(1, "Ali"), "web"))
    inter = await rig.run("play", query=value)
    assert inter.text == "🔍 Bu adda bir liste yok!" and is_private(inter)


async def test_download_of_what_was_suggested(remembering):
    rig = remembering
    choices = await suggested(rig)
    inter = await rig.run("play", query=choices["📃 Yaz"], download="on")
    assert "Listeler kaydedilemez" in inter.text and rig.player.current is None
    await rig.run("play", query=choices["❤️ A* · Sanatçı"], download="on")
    await until(lambda: rig.library.saved)
    assert [track.title for track in rig.library.saved] == ["A*"]


async def test_slow_database_gives_no_suggestions(remembering, monkeypatch, caplog):
    rig = remembering

    async def never(*args):
        await asyncio.get_running_loop().create_future()

    monkeypatch.setattr(cog, "SUGGEST_SECONDS", 0.01)
    monkeypatch.setattr(rig.favorites, "tracks", never)
    assert await suggested(rig, "a") == {} and "too slow" in caplog.text
    assert "**Bir**" in (await rig.run("play", query="metin")).text


async def test_every_use_sends_one_event(playing):
    rig = playing
    uses = {"play": {"query": "x"}} | CHANGES
    for name, args in uses.items():
        rig.events.clear()
        await rig.run(name, **args)
        assert [e.data["action"] for e in rig.of_kind("command")] == [name]


@pytest.mark.parametrize("name", ["loop", "filter", "crossfade", "volume", "autoplay"])
async def test_settings_are_acknowledged_before_they_are_saved(playing, name):
    """The database may wait longer for its turn than Discord does for an answer."""
    rig = playing
    held = rig.store.hold = asyncio.get_running_loop().create_future()
    inter = rig.inter()
    running = asyncio.create_task(rig.run(name, inter=inter, **CHANGES[name]))
    await settle()
    assert inter.names == ["defer"] and not running.done()
    held.set_result(None)
    await running
    assert inter.names == ["defer", "edit"] and not inter.log[0][1]["ephemeral"]


NEED_THE_BOT = ("skip", "previous", "pause", "resume", "seek")


@pytest.mark.parametrize("name", CHANGES)
async def test_kept_queue_can_be_changed_by_everybody(playing, name):
    rig = playing
    await rig.run("leave")
    decks = len(rig.decks)
    inter = await rig.run(name, rig.veli, **CHANGES[name])
    if name in NEED_THE_BOT:
        assert is_private(inter) and "Hiçbir ses kanalında" in inter.text
    else:
        assert not inter.last.get("ephemeral"), inter.text
    assert rig.player.current is None and len(rig.decks) == decks
    assert rig.guild.voice_client is None


async def test_reply_hides_the_query_of_a_link(playing):
    link = "https://example.com/a.mp3?token=geheim"
    for name, args in (("play", {"query": link}), ("queue", {}), ("remove", {"position": 3})):
        inter = await playing.run(name, **args)
        shown = str(inter.last["embed"].to_dict()) if name == "queue" else inter.text
        assert "example.com/a.mp3" in shown and "geheim" not in shown
        assert "https://example.com" not in shown


async def test_unload_finishes_the_cards(playing):
    rig = playing
    await until(lambda: rig.text.messages)
    await settle()
    rig.cog.cog_unload()  # disnake cannot wait for it
    await settle()
    assert rig.text.messages[0].shown["components"] == []


async def test_information_is_for_everybody(playing):
    rig = playing
    for name in ("queue", "nowplaying", "logs", "help"):
        inter = await rig.run(name, rig.veli)
        assert "embed" in inter.last
    assert "%50" in (await rig.run("volume", rig.veli, vol=None)).text
    assert "6 sn" in (await rig.run("crossfade", rig.veli, seconds=None)).text


# --- Commands ---


async def test_playback_commands(playing):
    rig = playing
    texts = [
        ("pause", {}, "duraklatıldı"),
        ("resume", {}, "devam ediyor"),
        ("skip", {}, "**A**"),
        ("previous", {}, "Önceki şarkı: **A**"),
        ("remove", {"position": 1}, "**B**"),
        ("volume", {"vol": 30}, "%30"),
        ("crossfade", {"seconds": 0}, "kapalı"),
        ("loop", {"mode": None}, "çalan şarkı"),
        ("loop", {"mode": "off"}, "kapalı"),
        ("autoplay", {"state": None}, "açık"),
        ("autoplay", {"state": "off"}, "kapalı"),
        ("seek", {"position": "1:30"}, "**1:30**"),
        ("filter", {"effect": "8d"}, "**8D**"),
        ("filter", {"effect": "off"}, "kapalı"),
        ("clear", {}, "1 şarkı"),
        ("clear", {}, "boş"),
        ("stop", {}, "durduruldu"),
    ]
    for name, args, text in texts:
        inter = await rig.run(name, **args)
        assert text in inter.text, name
        assert inter.last["allowed_mentions"].to_dict() == {"parse": []}
        assert not inter.last.get("ephemeral")
    assert is_private(await rig.run("skip"))


async def test_list_and_paused_replies(playing):
    rig = playing
    await rig.run("pause")
    ref = "PL1234567890abcdef"
    rig.youtube.lists[ref] = ("*Liste*", found("X", "Y"))
    inter = await rig.run("play", query=f"https://www.youtube.com/playlist?list={ref}")
    assert r"\*Liste\*" in inter.text and "2 şarkı" in inter.text
    assert "/resume" in inter.text


LIST = "https://www.youtube.com/playlist?list=PL1234567890abcdef"


@pytest.mark.parametrize("how", ["search", "list", "link", "choice"])
async def test_reply_tells_if_the_bot_left_in_the_meantime(rig, how):
    held = asyncio.get_running_loop().create_future()
    songs = found("X", "Y")
    await rig.run("join")
    if how == "choice":
        _, view, task = await search(rig)
        release_choice = rig.commands.add_track

        async def add_track(*args):
            await held
            return await release_choice(*args)

        rig.commands.add_track = add_track
        running = asyncio.create_task(rig.press(view, 0))
    elif how == "link":  # it waits for its turn after the search before it
        rig.youtube.found = held
        first = asyncio.create_task(rig.run("play", query="x"))
        await settle()
        running = asyncio.create_task(rig.run("play", query="https://youtu.be/dQw4w9WgXcQ"))
    else:
        rig.youtube.found = held
        rig.youtube.lists["PL1234567890abcdef"] = asyncio.ensure_future(_titled(held))
        running = asyncio.create_task(rig.run("play", query=LIST if how == "list" else "x"))
    await settle()
    await rig.run("leave")
    held.set_result(songs)
    inter = await running
    if how == "link":
        assert "`/join`" in (await first).text
    if how == "choice":
        await task
    assert "eklendi" in inter.text and "Ses kanalında değilim, `/join`" in inter.text
    assert rig.player.current is None and rig.queued

    assert "/join" not in (await rig.run("play", query="z")).text


async def _titled(tracks):
    return "Liste", await tracks


async def test_unexpected_error_is_logged_and_hidden(rig, caplog):
    async def broken(*_, **options):
        raise RuntimeError("secret details")

    rig.log.page = broken
    inter = await rig.run("logs")
    assert is_private(inter)
    assert "beklenmeyen" in inter.text.lower() and "secret" not in inter.text
    assert "secret details" in caplog.text and "Traceback" in caplog.text


async def test_expired_interaction_is_only_logged(rig, caplog):
    inter = rig.inter()
    inter.errors["defer"] = not_found(10062)
    await rig.run("play", inter=inter, query="x")
    assert inter.log == [] and "expired" in caplog.text
    assert rig.voice.connects == 0


async def test_error_that_cannot_be_told(rig, caplog):
    inter = rig.inter()
    inter.errors = {"followup": forbidden(), "delete": not_found()}
    rig.youtube.found = YouTubeError("network", "x")
    await rig.run("play", inter=inter, query="x")
    assert "could not tell a user" in caplog.text


async def test_logs(rig):
    rig.log.events = [
        Event(1000.5, level, "x", "*" * 5000, GUILD, None, {})
        for level in ("info", "warning", "error") * 5
    ]
    inter = await rig.run("logs")
    assert inter.log[0] == ("defer", {"ephemeral": True})
    text = inter.last["embed"].description
    assert text.startswith("<t:1000:T> 🟢 ") and "🟡" in text and "🔴" in text
    assert len(text) <= 4096


async def test_logs_show_what_is_about_the_whole_bot(rig, tmp_path):
    db = await Database.open(tmp_path / "bot.db")
    recorder = Recorder(db, rig.bus)
    rig.cog._log = Events(db, recorder)
    for number in range(20):
        rig.bus.emit("odd", f"olay {number}", guild_id=GUILD)
    rig.bus.emit("odd", "ayrıntı", level="debug", guild_id=GUILD)
    rig.bus.emit("odd", "başka sunucu", guild_id=GUILD + 1)
    await rig.commands.set_settings(BOT, {"log_days": 3}, Actor(Requester(0, "Panel"), "web"))
    lines = (await rig.run("logs")).last["embed"].description.splitlines()
    assert len(lines) == 15 and "Log saklama süresi = 3 (Panel)" in lines[0]
    assert [line.split()[-1] for line in lines[1:]] == [str(n) for n in range(19, 5, -1)]
    await recorder.close()
    await db.close()


async def test_help_lists_every_command(rig):
    inter = await rig.run("help")
    text = inter.last["embed"].description
    assert all(f"`/{name}" in text for name in [*COMMANDS, "history", "stats", "favorites play"])
    assert "`/volume [vol:]`" in text and len(text) <= 4096
    # Of a command with sub commands only those can be used.
    assert all(f"`/settings {name}" in text for name in SETTINGS) and "`/settings`" not in text
    assert "`/settings normalize state:`" in text and "`/settings card [channel:]`" in text


# --- Queue ---


async def test_queue_with_500_long_titles(rig):
    nasty = "*_" * 300
    track = Track("yt:x", nasty, nasty, 200)
    link = Track("yt:y", "https://x/" + "a" * 380, url="https://x/" + "a" * 380)
    items = [QueueItem(track, Requester(1, nasty)) for _ in range(490)]
    items += [QueueItem(link, Requester(1, nasty)) for _ in range(10)]
    await rig.run("join")
    rig.player.add([QueueItem(link, Requester(1, nasty)), *items])
    await settle()
    inter = await rig.run("queue")
    view = inter.last["view"]
    back, forward = view.children
    assert back.disabled and not forward.disabled
    for page in range(1, 50):
        pressed = await rig.press(view, 1, rig.veli)
        embed = pressed.last["embed"]
        assert len(embed.description) <= 4096 and len(embed) <= 6000
        assert f"Sayfa {page + 1}/50" in embed.footer.text
    assert forward.disabled and "**500.**" in embed.description
    rig.player.clear()
    pressed = await rig.press(view, 0)
    assert "Kuyruk boş" in pressed.last["embed"].description
    view.stop()


async def test_short_queue_has_no_buttons(playing):
    inter = await playing.run("queue")
    assert "view" not in inter.last
    description = inter.last["embed"].description
    assert "**A**" not in description and "A · `3:20` · Ali" in description
    assert description == queue_embed(playing.player).description


async def test_queue_buttons_go_away(playing, monkeypatch):
    inter = playing.inter()
    await QueueView(playing.player, inter).on_timeout()
    assert inter.log == [("edit", {"content": None, "view": None})]
    inter.errors["edit"] = not_found(50027)
    await pickers.remove_buttons(inter)


# --- Search ---


async def search(rig):
    inter = rig.inter()
    task = asyncio.create_task(rig.run("search", inter=inter, query="x"))
    await until(lambda: "edit" in inter.names)
    return inter, inter.last["view"], task


def uses(rig):
    """(command, user, why it was refused) of every use."""
    commands = [event.data for event in rig.of_kind("command")]
    return [(data["action"], data["user_name"], data.get("error")) for data in commands]


async def test_search_choice(rig):
    inter, view, task = await search(rig)
    assert len(view.children) == 5 and len(inter.last["embed"].fields) == 5
    assert "birini seç:" in inter.last["embed"].description

    rig.events.clear()
    wrong = await rig.press(view, 0, rig.veli)
    assert wrong.names == ["send"] and is_private(wrong)
    assert not view.is_finished() and rig.voice.connects == 0
    assert uses(rig) == [("add_track", "Veli", wrong.text)]

    rig.events.clear()
    chosen = await rig.press(view, 1)
    await task
    assert uses(rig) == [("add_track", "Ali", None)]
    assert chosen.names == ["edit_message", "edit"]
    assert chosen.log[0][1]["view"] is None and "**İki**" in chosen.text
    assert rig.title == "İki"

    rig.events.clear()
    late = await rig.press(view, 2)
    assert is_private(late) and rig.queued == []
    assert uses(rig) == [("add_track", "Ali", late.text)]


async def test_search_choice_without_voice(rig):
    _, view, task = await search(rig)
    rig.ali.enter(None)
    rig.events.clear()
    chosen = await rig.press(view, 0)
    await task
    assert chosen.names == ["edit_message", "followup"]
    assert chosen.last["ephemeral"] and "Önce bir ses kanalına" in chosen.text
    (event,) = rig.of_kind("command")
    assert (event.data["action"], event.data["error"]) == ("add_track", chosen.text)


async def test_search_buttons_go_away(rig, monkeypatch):
    monkeypatch.setattr(cog, "SEARCH_SECONDS", 0.03)
    inter, view, task = await search(rig)
    await rig.press(view, 0, rig.veli)  # does not prolong it
    await task
    assert inter.names == ["defer", "edit", "edit"] and inter.last["view"] is None
    assert is_private(await rig.press(view, 0))


async def test_search_with_long_titles(rig):
    rig.youtube.found = found(*["*" * 5000] * 5)
    inter, view, task = await search(rig)
    embed = inter.last["embed"]
    assert len(embed) <= 6000 and all(len(field.name) <= 256 for field in embed.fields)
    assert all(len(button.label) <= 80 for button in view.children)
    view.stop()
    await task


async def test_search_without_results(rig):
    rig.youtube.found = []
    inter = await rig.run("search", query="x")
    assert is_private(inter) and "Sonuç bulunamadı" in inter.text


# --- Notices ---


async def test_notices_go_to_the_channel_of_the_last_command(playing, caplog):
    rig = playing
    rig.bus.emit("playback_halted", "🛑 durdu", guild_id=GUILD)
    rig.bus.emit("voice_lost", "🔌 koptu", guild_id=GUILD)
    rig.bus.emit("autoplay_failed", "📻 yok", guild_id=GUILD)
    rig.bus.emit("voice_lost", "başka sunucu", guild_id=6)
    rig.text.request = lambda name: asyncio.sleep(0)  # two at once are fine here
    await settle()
    texts = [message.shown["content"] for message in rig.text.messages]
    assert [text for text in texts if text] == ["🛑 durdu", "🔌 koptu", "📻 yok"]

    async def fail(*_, **__):
        raise forbidden()

    rig.text.send = fail
    rig.bus.emit("voice_lost", "x", guild_id=GUILD)
    await settle()
    assert "could not post a notice" in caplog.text


@pytest.fixture
def short_retries(monkeypatch):
    monkeypatch.setattr(notices, "RETRY_SECONDS", 0.01)
    monkeypatch.setattr(notices, "RETRY_LIMIT", 5.0)


def posted(channel):
    return [text for message in channel.messages if (text := message.shown["content"])]


async def test_notice_waits_for_the_network(rig, short_retries, caplog):
    texts = {guild_id: FakeTextChannel(guild_id) for guild_id in (1, 2)}
    for guild_id, channel in texts.items():
        channel.errors["send"] = aiohttp.ClientConnectionError("no network")
        rig.cog.notices.use(guild_id, channel)
        rig.bus.emit("voice_lost", "eski", guild_id=guild_id)
    await settle()
    rig.bus.emit("voice_lost", "yeni", guild_id=2)
    await asyncio.sleep(0.05)
    assert len([t for t in asyncio.all_tasks() if t.get_coro().__name__ == "_retry"]) == 1
    assert caplog.text.count("no network") == 3  # told once for each notice
    for channel in texts.values():
        channel.errors.clear()
    await until(lambda: all(map(posted, texts.values())))
    await asyncio.sleep(0.05)
    assert [posted(channel) for channel in texts.values()] == [["eski"], ["yeni"]]
    count = len(texts[1].requests)
    await asyncio.sleep(0.03)
    assert len(texts[1].requests) == count


@pytest.mark.parametrize("end", ["limit", "stop", "refused"])
async def test_notice_is_given_up(rig, short_retries, monkeypatch, end):
    if end == "limit":
        monkeypatch.setattr(notices, "RETRY_LIMIT", 0.03)
    rig.text.errors["send"] = OSError("no network")
    rig.cog.notices.use(GUILD, rig.text)
    rig.bus.emit("voice_lost", "x", guild_id=GUILD)
    await asyncio.sleep(0.02)
    if end == "stop":
        rig.cog.notices.stop()
    elif end == "refused":
        rig.text.errors["send"] = forbidden()
    await asyncio.sleep(0.05)
    count = len(rig.text.requests)
    assert count > 1
    rig.text.errors.clear()
    await asyncio.sleep(0.03)
    assert len(rig.text.requests) == count and posted(rig.text) == []
    assert len(rig.of_kind("notice_not_sent")) == (0 if end == "stop" else 1)


@pytest.fixture
def loose_text(rig):
    """The channel of the commands. Two requests at once are fine there: a card and a notice."""
    send = rig.text.request

    async def request(name):
        rig.text.busy = 0
        await send(name)
        rig.text.busy = 0

    rig.text.request = request
    return rig.text


async def test_saved_song_is_told(rig, loose_text):
    rig.youtube.found = found("@everyone *Bir*")
    held = rig.library.saving = asyncio.get_running_loop().create_future()
    inter = await rig.run("play", query="x", download="on")
    assert "birazdan" in inter.text and posted(loose_text) == []
    held.set_result(None)
    await until(lambda: posted(loose_text))
    # The name that finds it.
    assert posted(loose_text) == ["💾 Kütüphaneye kaydedildi: **Sanatçı - @everyone \\_Bir\\_**"]
    (message,) = [m for m in loose_text.messages if m.shown["content"]]
    assert message.shown["allowed_mentions"].to_dict() == {"parse": []}


async def test_failed_save_is_told_with_its_reason(rig, loose_text):
    rig.youtube.found = found("*Bir*")
    rig.library.saving = UserError("🔇 Neden.")
    await rig.run("play", query="x", download="on")
    await until(lambda: posted(loose_text))
    assert posted(loose_text) == ["⚠️ Kütüphaneye kaydedilemedi: **\\*Bir\\***\n🔇 Neden."]


async def test_song_is_saved_only_if_asked(rig):
    await rig.run("play", query="x")
    await rig.run("play", query="x", download="off")
    await settle()
    assert rig.library.saved == [] and len(rig.queued) == 1


async def test_refused_download_is_told_only_to_the_asker(rig, loose_text):
    rig.youtube.lists["PL1"] = ("Liste", found("a"))
    link = "https://youtube.com/playlist?list=PL1"
    inter = await rig.run("play", query=link, download="on")
    assert is_private(inter) and "Listeler kaydedilemez" in inter.text
    rig.youtube.found = []
    assert is_private(await rig.run("play", query="x", download="on"))
    assert posted(loose_text) == [] and rig.library.saved == [] and rig.title is None


async def test_no_news_of_a_save_is_lost_in_an_outage(rig, loose_text, short_retries):
    rig.cog.notices.use(GUILD, loose_text)
    loose_text.errors["send"] = OSError("no network")
    rig.bus.emit("voice_lost", "🔌 koptu", guild_id=GUILD)
    for name in ("a", "b"):
        track = Track(f"file:{name}.mp3", name)
        rig.bus.emit("track_saved", "x", guild_id=GUILD, op=name, track=track)
    await asyncio.sleep(0.03)
    loose_text.errors.clear()
    await until(lambda: len(posted(loose_text)) == 3)
    assert {text[-5:] for text in posted(loose_text)} == {"koptu", "**a**", "**b**"}


async def test_lost_voice_from_the_player_is_posted(playing):
    rig = playing
    rig.guild.voice_client = None
    await rig.tick()
    await until(lambda: posted(rig.text))
    assert "Kuyruk duruyor" in posted(rig.text)[0]
    assert rig.queued == ["A", "B", "C"]
