"""The Discord side of the panel, most of it through the real server."""

import asyncio
from types import SimpleNamespace

import disnake
import pytest
from aiohttp.test_utils import TestClient, TestServer
from discord_fakes import ALL, WRITE, FakeMember, FakeTextChannel, FakeVoiceChannel
from discord_rig import GUILD, until
from disnake.ext import commands as ext
from fakes import settle, song
from test_returning import ReturnRig
from test_web_server import healthy

from eca_bot.core.errors import UserError
from eca_bot.discord_ui import channels, returning
from eca_bot.discord_ui.panel import PanelDiscord
from eca_bot.model import Track
from eca_bot.player.interfaces import State
from eca_bot.web import live as live_module
from eca_bot.web.catalog import Catalog
from eca_bot.web.interfaces import Guild, Parts, TextChannel, VoiceChannel
from eca_bot.web.live import LIVE
from eca_bot.web.server import make_app

BIG = 2**60 + 1  # JavaScript would round it


class Panel:
    """The real server over the fakes of disnake. Ali is in "Genel", nobody in "Oyun"."""

    def __init__(self, rig):
        self.rig = rig
        self.connected = True
        self.discord = PanelDiscord(rig.bot, rig.commands, lambda: self.connected, self._refresh)
        catalog = Catalog(history=None, library=None)
        self.parts = Parts(
            rig.commands,
            rig.settings,
            self.discord,
            catalog,
            rig.youtube,
            healthy(),
            events=None,
            playlists=None,
            history=None,
            library=None,
            favorites=None,
            blocks=None,
            stats=None,
            recaps=None,
            lyrics=None,
            picks=None,
        )

    def _refresh(self, guild_id):
        self.client.app[LIVE].refresh(guild_id, "voice")

    async def post(self, path, body=None):
        """Status and answer."""
        headers = {"Origin": str(self.client.make_url("/").origin())}
        options = {} if body is None else {"json": body}
        path = f"/api/guilds/{GUILD}/{path}"
        async with self.client.post(path, headers=headers, **options) as answer:
            got = answer.status, await answer.json()
        await settle()
        return got

    async def play(self, title="A"):
        self.rig.youtube.found = [Track(f"yt:{title}", title)]
        return await self.post("play", {"text": title})

    def watch(self):
        origin = str(self.client.make_url("/").origin())
        return self.client.ws_connect(f"/api/live?guild={GUILD}", origin=origin)

    @property
    def here(self):
        """The voice channel the bot is in."""
        voice = self.rig.guild.me.voice
        return voice and voice.channel

    @property
    def commands(self):
        return [
            (event.data["action"], event.data["via"], event.data.get("error"))
            for event in self.rig.of_kind("command")
        ]


@pytest.fixture
async def panel(tmp_path, monkeypatch):
    monkeypatch.setattr(live_module, "COLLECT_SECONDS", 0.02)
    monkeypatch.setattr(returning, "RECHECK_SECONDS", 0.01)
    rig = ReturnRig()
    rig.make_returner()
    panel = Panel(rig)
    async with TestClient(TestServer(make_app(panel.parts, tmp_path / "none"))) as panel.client:
        yield panel
    await rig.close()


async def voice_of(socket):
    """The next message of this type."""
    async with asyncio.timeout(5):
        while (told := await socket.receive_json())["type"] != "voice":
            pass
    return told


# --- Coming by itself ---


async def test_comes_to_the_only_people(panel):
    rig = panel.rig
    FakeMember(rig.guild, 8, "Rhythm", bot=True).enter(rig.other_voice)
    rig.guild.strangers = {1, 8}  # as after a restart
    status, answer = await panel.play()
    assert status == 200 and answer["connected"] and "voice_error" not in answer
    assert panel.here is rig.voice and rig.title == "A"
    assert sorted(rig.guild.lookups) == [1, 8]
    assert panel.commands == [("play", "web", None)]


@pytest.mark.parametrize("people", [0, 2])
async def test_does_not_guess_between_two(panel, people):
    rig = panel.rig
    if people:
        rig.veli.enter(rig.other_voice)
    else:
        rig.ali.enter(None)
    status, answer = await panel.play()
    assert status == 200 and answer["connected"] is False and "voice_error" not in answer
    assert rig.connects == 0 and rig.queued == ["A"]


@pytest.mark.parametrize("somebody_awake", [True, False])
async def test_people_who_are_away_do_not_count(panel, somebody_awake):
    rig = panel.rig
    rig.guild.afk_channel = rig.other_voice
    rig.veli.enter(rig.other_voice)
    rig.guild.strangers = {7}
    if not somebody_awake:
        rig.ali.enter(None)
    status, answer = await panel.play()
    assert status == 200 and answer["connected"] is somebody_awake
    assert panel.here is (rig.voice if somebody_awake else None)
    assert rig.guild.lookups == []

    assert (await panel.post("voice/join", {"channel_id": "71"}))[0] == 200
    assert panel.here is rig.other_voice  # whoever asks for it gets it


async def test_song_that_is_known_calls_the_bot_too(panel):
    track = Track("yt:B", "B")
    panel.parts.catalog.remember([track])
    status, answer = await panel.post("queue", {"key": track.key})
    assert status == 200 and answer["connected"]
    assert panel.here is panel.rig.voice and panel.rig.title == "B"


async def test_does_not_follow_the_people(panel):
    """The bot is in a channel already, though only there where nobody is any more."""
    rig = panel.rig
    await panel.play()
    rig.ali.enter(rig.other_voice)
    assert await panel.discord.come(GUILD) is True
    assert (await panel.play("B"))[1]["connected"]
    assert panel.here is rig.voice and rig.connects == 1 and rig.guild.moves == []


async def test_two_songs_at_once_connect_once(panel):
    rig = panel.rig
    held = rig.voice.outcome = asyncio.get_running_loop().create_future()
    rig.youtube.found = [Track("yt:A", "A")]
    requests = [asyncio.create_task(panel.post("play", {"text": "x"})) for _ in range(2)]
    await until(lambda: rig.voice.connects)
    held.set_result(None)
    assert [answer["connected"] for _, answer in await asyncio.gather(*requests)] == [True, True]
    assert rig.connects == 1


async def test_songs_wait_while_discord_is_away(panel):
    rig, panel.connected = panel.rig, False
    rig.guild.strangers = {1}
    status, answer = await panel.play()
    assert status == 200 and answer["connected"] is False
    assert "ulaşılamıyor" in answer["voice_error"]
    assert rig.queued == ["A"] and rig.connects == 0 and rig.guild.lookups == []


async def test_playing_goes_on_while_only_the_gateway_is_away(panel):
    await panel.play()
    panel.connected = False
    _, answer = await panel.play("B")
    assert answer["connected"] and "voice_error" not in answer


# --- Joining and leaving ---


async def test_choice_moves_the_bot(panel):
    rig = panel.rig
    await panel.play()
    rig.veli.enter(rig.other_voice)
    assert "çalıyorum" in (await rig.run("join", rig.veli)).text  # Ali listens in "Genel"
    assert panel.here is rig.voice

    assert await panel.post("voice/join", {"channel_id": "71"}) == (200, {})
    assert panel.here is rig.other_voice and rig.title == "A"
    assert rig.connects == 1 and rig.guild.moves == [rig.other_voice]
    assert panel.commands[-1] == ("join", "web", None)
    assert await panel.post("voice/join", {"channel_id": "71"}) == (200, {})
    assert rig.guild.moves == [rig.other_voice]
    assert "çalıyorum" in (await rig.run("join")).text


async def test_choice_starts_what_waits(panel):
    rig = panel.rig
    rig.player.restore([song("A", autoplay=True)])  # attach() alone would not start it
    assert (await panel.post("voice/join", {"channel_id": "71"}))[0] == 200
    assert panel.here is rig.other_voice and rig.title == "A"


async def test_choice_wins_over_a_return(panel):
    """The bot is just connecting to where it was before the restart."""
    rig = panel.rig
    rig.restart(song("A"))
    held = rig.voice.outcome = asyncio.get_running_loop().create_future()
    going_back = asyncio.create_task(rig.returner.on_ready())
    await until(lambda: rig.voice.connects)
    choice = asyncio.create_task(panel.post("voice/join", {"channel_id": "71"}))
    await asyncio.sleep(0.05)
    assert not choice.done()
    held.set_result(None)
    assert await choice == (200, {})
    await going_back
    assert panel.here is rig.other_voice and rig.title == "A"
    assert rig.connects == 1 and rig.guild.moves == [rig.other_voice]
    assert rig.decided == [GUILD]


async def test_leave_is_wanted(panel):
    rig = panel.rig
    await panel.play()
    await panel.play("B")
    rig.returner.on_disconnect()
    rig.new_session()
    await rig.tick()
    status, answer = await panel.post("voice/leave")
    assert status == 400 and "Zaten" in answer["error"]  # but the wish counts
    await rig.returner.on_ready()
    await settle()
    assert rig.connects == 0 and panel.here is None and rig.queued == ["A", "B"]

    assert (await panel.post("voice/join", {"channel_id": "70"}))[0] == 200
    assert rig.title == "A"
    assert await panel.post("voice/leave") == (200, {})
    assert panel.here is None and rig.queued == ["A", "B"] and rig.player.state is State.IDLE
    rig.returner.on_disconnect()
    await rig.returner.on_ready()
    assert panel.here is None
    assert panel.commands[-1] == ("leave", "web", None)


async def test_channel_without_permission(panel):
    rig = panel.rig
    rig.voice.permissions = disnake.Permissions(ALL.value, connect=False)
    status, answer = await panel.post("voice/join", {"channel_id": "70"})
    assert status == 400 and "bağlanma iznim yok" in answer["error"]
    text = answer["error"]
    status, answer = await panel.play()
    assert status == 200 and answer["voice_error"] == text and not answer["connected"]
    assert rig.queued == ["A"] and rig.connects == 0
    assert panel.commands == [("join", "web", text), ("join", "web", text), ("play", "web", None)]


@pytest.mark.parametrize("channel_id", ["72", "80", "", "x", "7٠", "9" * 5000, 70, None])
async def test_only_voice_channels_can_be_joined(panel, channel_id):
    status, answer = await panel.post("voice/join", {"channel_id": channel_id})
    assert status == 400 and list(answer) == ["error"]
    assert panel.rig.connects == 0


async def test_channel_ids_of_full_size(panel):
    voice = FakeVoiceChannel(panel.rig.guild, "Büyük", BIG)
    async with panel.watch() as socket:
        shown = (await voice_of(socket))["channels"][-1]
        assert shown == {"id": str(BIG), "name": "Büyük", "people": 0, "here": False}
    assert (await panel.post("voice/join", {"channel_id": shown["id"]}))[0] == 200
    assert panel.here is voice


async def test_nothing_is_joined_while_discord_is_away(panel):
    panel.connected = False
    status, answer = await panel.post("voice/join", {"channel_id": "70"})
    assert status == 400 and "ulaşılamıyor" in answer["error"]


# --- What is shown ---


async def test_channels_are_pushed(panel):
    rig, live = panel.rig, panel.client.app[LIVE]
    rig.guild.on_voice = lambda guild: live.refresh(guild.id, "voice")  # as main.py does
    async with panel.watch() as socket:
        told = await voice_of(socket)
        assert told == {
            "type": "voice",
            "connected": True,
            "channel": None,
            "channels": [
                {"id": "70", "name": "Genel", "people": 1, "here": False},
                {"id": "71", "name": "Oyun", "people": 0, "here": False},
            ],
        }
        rig.veli.enter(rig.voice)
        assert (await voice_of(socket))["channels"][0]["people"] == 2

        await panel.post("voice/join", {"channel_id": "70"})
        told = await voice_of(socket)
        assert told["channel"] == {"id": "70", "name": "Genel"}
        # The bot does not count itself.
        assert told["channels"][0] == {"id": "70", "name": "Genel", "people": 2, "here": True}
        rig.guild.me.enter(None)  # a kick, which disnake takes a while to accept
        assert (await voice_of(socket))["channel"] is None


async def test_strangers_are_looked_up_to_count_people(panel):
    rig = panel.rig
    rhythm = FakeMember(rig.guild, 8, "Rhythm", bot=True).enter(rig.voice)
    rig.veli.enter(rig.other_voice)
    rig.guild.strangers = {7, 8}
    panel.connected = False
    assert [channel.people for channel in panel.discord.voice_channels(GUILD)] == [2, 1]
    await settle()
    assert rig.guild.lookups == []  # they would fail, and that counts as an answer

    panel.connected = True
    async with panel.watch() as socket:
        assert [c["people"] for c in (await voice_of(socket))["channels"]] == [2, 1]
        assert [c["people"] for c in (await voice_of(socket))["channels"]] == [1, 1]
        assert sorted(rig.guild.lookups) == [7, 8]
        rhythm.enter(rig.other_voice)
        panel.client.app[LIVE].refresh(GUILD, "voice")
        await settle()
    assert len(rig.guild.lookups) == 2


async def test_counting_ends_with_the_look_ups(panel):
    """At the shutdown, else it would ask again and again."""
    rig = panel.rig
    rig.guild.strangers = {1}
    rig.guild.lookup = asyncio.get_running_loop().create_future()
    panel.discord.voice_channels(GUILD)
    await until(lambda: rig.guild.lookups)
    panel.connected = False
    channels.stop_look_ups()
    await settle()
    assert rig.guild.lookups == [1] and channels._asking == {} and not panel.discord._counting


async def test_failed_look_up_is_no_answer_for_the_count(panel, caplog):
    """The network is gone, which the gateway has not noticed yet."""
    rig = panel.rig
    rig.ali.enter(None)
    for id in (8, 9):
        FakeMember(rig.guild, id, f"bot {id}", bot=True).enter(rig.voice)
    rig.guild.strangers = {8, 9}
    rig.guild.lookup = OSError("no network")
    async with panel.watch() as socket:
        assert (await voice_of(socket))["channels"][0]["people"] == 2
        await until(lambda: rig.guild.lookups == [8, 9] and not panel.discord._counting)
        await asyncio.sleep(0.1)
        assert rig.guild.lookups == [8, 9]  # not again and again

        rig.guild.lookup = None
        panel.client.app[LIVE].refresh(GUILD, "voice")  # the next change
        assert (await voice_of(socket))["channels"][0]["people"] == 0
    assert channels.has_listeners(rig.voice) is False


async def test_failed_look_up_shared_with_the_automatic_leave(panel):
    """The bot stays where somebody may be."""
    rig = panel.rig
    rig.guild.strangers = {1}
    held = rig.guild.lookup = asyncio.get_running_loop().create_future()
    panel.discord.voice_channels(GUILD)
    leaving = asyncio.create_task(channels.look_up_strangers(rig.voice))
    await until(lambda: rig.guild.lookups)
    held.set_exception(OSError("no network"))
    assert await leaving is True
    assert channels.has_listeners(rig.voice) is True and rig.guild.lookups == [1]


async def test_writable_channels(panel):
    rig, discord = panel.rig, panel.discord
    FakeTextChannel(81, rig.guild, "duyuru").permissions = disnake.Permissions(
        WRITE.value, embed_links=False
    )
    FakeTextChannel(82, rig.guild, "gizli").permissions = disnake.Permissions.none()
    assert discord.text_channels(GUILD) == [
        TextChannel(80, "sohbet", writable=True, embeds=True),
        TextChannel(81, "duyuru", writable=True, embeds=False),
        TextChannel(82, "gizli", writable=False, embeds=False),
    ]
    discord.require_writable(GUILD, 80, embeds=True)
    discord.require_writable(GUILD, 81, embeds=False)
    for channel_id, embeds, text in (
        (81, True, "bağlantı yerleştirme"),
        (82, False, "görme"),
        (70, False, "Böyle bir"),
        (99, False, "Böyle bir"),
    ):
        with pytest.raises(UserError, match=text):
            discord.require_writable(GUILD, channel_id, embeds=embeds)
    panel.connected = False
    with pytest.raises(UserError, match="ulaşılamıyor"):
        discord.require_writable(GUILD, 80, embeds=False)


# --- With the objects of disnake ---


@pytest.fixture
async def bot():
    flags = ext.CommandSyncFlags.none()
    bot = ext.InteractionBot(intents=disnake.Intents.none(), command_sync_flags=flags)
    bot._connection.user = SimpleNamespace(id=99)  # as after the login
    yield bot
    await bot.close()


def panel_of(bot, is_connected=lambda: True):
    return PanelDiscord(bot, None, is_connected, lambda guild_id: None)


async def test_guilds_and_connection(bot):
    ready = False
    panel = panel_of(bot, lambda: ready)
    assert panel.guilds() == [] and not panel.connected
    assert panel.voice_channels(5) == panel.text_channels(5) == []

    ready = True
    for data in ({"id": "5", "name": "Ev", "icon": "abc"}, {"id": "6", "unavailable": True}):
        bot._connection._add_guild_from_data(data)
    home, unknown = panel.guilds()
    assert panel.connected
    assert (home.id, home.name) == (5, "Ev")
    assert home.icon.startswith("https://cdn.discordapp.com/icons/5/abc.")
    assert unknown == Guild(6, "6", "")  # Discord has not sent its name yet
    assert panel.voice_channels(6) == panel.text_channels(6) == []
    with pytest.raises(UserError, match="ulaşılamıyor"):
        await panel.join(6, 70)


async def test_channels_are_in_the_order_of_discord(bot):
    def channel(id, type, position, parent=None):
        return {
            "id": str(id),
            "name": f"k{id}",
            "type": type,
            "position": position,
            "parent_id": parent,
            "permission_overwrites": [],
        }

    voice, stage, text, news, category = 2, 13, 0, 5, 4
    data = {
        "id": "5",
        "name": "Ev",
        "channels": [
            channel(20, category, 1),
            channel(10, category, 0),
            channel(21, voice, 0, "20"),
            channel(12, voice, 5, "10"),
            channel(11, stage, 3, "10"),
            channel(30, voice, 9),
            channel(14, news, 2, "10"),
            channel(13, text, 1, "10"),
            channel(31, text, 9),
            channel(41, voice, 0, "40"),  # its category was deleted just now
        ],
    }
    bot._connection._add_guild_from_data(data)
    panel = panel_of(bot, lambda: False)
    shown = panel.voice_channels(5)
    assert [channel.id for channel in shown] == [41, 30, 11, 12, 21]
    assert shown[1] == VoiceChannel(30, "k30", people=0, here=False)
    guild = bot.get_guild(5)
    assert [channel.id for channel in channels.text_channels(guild)] == [31, 13, 14]
