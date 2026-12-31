"""Stand-ins for the parts of disnake that the Discord side touches. No network."""

import asyncio
import inspect
from types import SimpleNamespace

import disnake
from disnake.ui.action_row import normalize_components

from eca_bot.discord_ui.voice import GuildVoiceClient

GUILD = 5
ALL = disnake.Permissions(
    view_channel=True, connect=True, speak=True, move_members=False, mute_members=False
)
WRITE = disnake.Permissions(view_channel=True, send_messages=True, embed_links=True)


def check(method, payload):
    """Would the real method of disnake take these arguments?"""
    inspect.signature(method).bind(None, **payload)
    if payload.get("components"):
        normalize_components(payload["components"])


def http_error(kind=disnake.HTTPException, status=500, code=0):
    response = SimpleNamespace(status=status, reason="test")
    return kind(response, {"code": code, "message": "test"})


def not_found(code=10008):
    return http_error(disnake.NotFound, 404, code)


def forbidden():
    return http_error(disnake.Forbidden, 403, 50013)


class FakeMember:
    def __init__(self, guild, id, name, bot=False):
        self.guild, self.id, self.display_name, self.bot = guild, id, name, bot
        self.voice = None
        guild.members[id] = self

    def enter(self, channel, suppress=False):
        self.voice = SimpleNamespace(channel=channel, suppress=suppress) if channel else None
        self.guild.on_voice(self.guild)
        return self

    async def edit(self, *, suppress):
        self.voice.suppress = suppress


class FakeGuild:
    def __init__(self):
        self.id = GUILD
        self.name, self.icon = "Ev", None
        self.unavailable = False  # True: a stub, as disnake has it early in a new session
        self.on_voice = lambda guild: None  # called when somebody enters or leaves a channel
        self.members = {}
        self.strangers = set()  # ids that disnake does not know yet, though they are in voice
        self.lookups = []  # ids that were asked for
        self.lookup = None  # an exception, or a future to hold the answer
        self.channels = {}  # by id
        self.afk_channel = None
        self.voice_client = None
        self.moves = []  # channels the bot asked Discord for; None is leaving
        self.offline = None  # an exception, or "silent": disnake can drop what it should send
        self.me = FakeMember(self, 99, "ECA", bot=True)

    def get_member(self, id):
        return None if id in self.strangers else self.members.get(id)

    async def fetch_member(self, id):
        self.lookups.append(id)
        await asyncio.sleep(0)
        if isinstance(self.lookup, Exception):
            raise self.lookup
        if self.lookup is not None:
            await self.lookup
        return self.members[id]

    def _of_type(self, *types):
        return [channel for channel in self.channels.values() if channel.type in types]

    @property
    def voice_channels(self):
        return self._of_type(disnake.ChannelType.voice)

    @property
    def stage_channels(self):
        return self._of_type(disnake.ChannelType.stage_voice)

    @property
    def text_channels(self):
        return self._of_type(disnake.ChannelType.text)

    def get_channel(self, id):
        return self.channels.get(id)

    async def change_voice_state(self, *, channel):
        if isinstance(self.offline, Exception):
            raise self.offline
        if self.offline:
            return
        self.moves.append(channel)
        self.me.enter(channel)


class FakeVoiceChannel:
    def __init__(self, guild, name="Genel", id=70, type=disnake.ChannelType.voice):
        self.guild, self.name, self.id, self.type = guild, name, id, type
        self.category, self.position = None, 0
        self.user_limit = 0
        self.permissions = ALL
        guild.channels[id] = self
        self.connects = 0
        self.outcome = None  # an exception, or a future to hold the connection

    @property
    def voice_states(self):
        return {
            id: member.voice
            for id, member in self.guild.members.items()
            if member.voice and member.voice.channel is self
        }

    def permissions_for(self, member):
        return self.permissions

    async def connect(self, **options):
        check(disnake.VoiceChannel.connect, options)
        cls = options["cls"]
        assert cls is GuildVoiceClient
        if self.guild.voice_client is not None:
            raise disnake.ClientException("Already connected to a voice channel.")
        self.connects += 1
        client = self.guild.voice_client = FakeVoiceClient(self)
        await asyncio.sleep(0)
        stage = self.type is disnake.ChannelType.stage_voice
        self.guild.me.enter(self, suppress=stage)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        if self.outcome is not None:
            await self.outcome
        client.up = True
        return client


class FakeVoiceClient:
    def __init__(self, channel):
        self.channel, self.guild = channel, channel.guild
        self.up = False
        self.source = None
        self.paused = False

    def is_connected(self):
        return self.up

    def play(self, source, *, after=None):
        if not self.up:
            raise disnake.ClientException("Not connected to voice.")
        self.source, self.paused = source, False

    def is_playing(self):
        return self.source is not None and not self.paused

    def is_paused(self):
        return self.source is not None and self.paused

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def stop(self):
        self.source = None

    async def move_to(self, channel):
        await self.guild.change_voice_state(channel=channel)
        self.channel = channel

    async def disconnect(self, *, force=False):
        self.up = False
        try:
            await self.guild.change_voice_state(channel=None)
        finally:
            self.cleanup()

    def cleanup(self):
        if self.guild.voice_client is self:
            self.guild.voice_client = None


class FakeMessage:
    def __init__(self, channel, id, payload):
        self.channel, self.id = channel, id
        self.states = [payload]  # what it showed, one after the other

    @property
    def shown(self):
        return self.states[-1]

    async def edit(self, **payload):
        check(disnake.Message.edit, payload)
        await self.channel.request("edit")
        if self not in self.channel.messages:
            raise not_found()
        self.states.append(payload)
        return self

    async def delete(self):
        await self.channel.request("delete")
        if self not in self.channel.messages:
            raise not_found()
        self.channel.messages.remove(self)


class FakeTextChannel:
    """`errors[request]` is raised by every such request. With a guild, the bot finds it by id."""

    def __init__(self, id=80, guild=None, name="sohbet"):
        self.id, self.guild, self.name = id, guild, name
        self.type, self.category, self.position = disnake.ChannelType.text, None, 0
        self.permissions = WRITE
        if guild is not None:
            guild.channels[id] = self
        self.messages = []
        self.requests = []
        self.errors = {}
        self.busy = 0

    def permissions_for(self, member):
        assert member is self.guild.me
        return self.permissions

    async def request(self, name):
        self.requests.append(name)
        assert self.busy == 0, "two requests at the same time"
        self.busy += 1
        await asyncio.sleep(0)
        self.busy -= 1
        if name in self.errors:
            raise self.errors[name]

    async def send(self, content=None, **payload):
        payload["content"] = content
        check(disnake.TextChannel.send, payload)
        await self.request("send")
        self.messages.append(FakeMessage(self, 1000 * self.id + len(self.requests), payload))
        return self.messages[-1]

    async def history(self, *, limit):
        await self.request("history")
        for message in self.messages[-limit:]:
            yield message


class FakeResponse:
    def __init__(self, inter):
        self._inter = inter
        self.type = None

    def is_done(self):
        return self.type is not None

    def _answer(self, name, type, payload):
        real = {"send": "send_message"}.get(name, name)
        check(getattr(disnake.InteractionResponse, real), payload)
        if name in self._inter.errors:
            raise self._inter.errors[name]
        assert self.type is None, "answered twice"
        self.type = type
        self._inter.log.append((name, payload))

    async def defer(self, *, with_message=False, ephemeral=False):
        kind = disnake.InteractionResponseType
        update = self._inter.component and not with_message
        type = kind.deferred_message_update if update else kind.deferred_channel_message
        self._answer("defer", type, {"ephemeral": ephemeral})

    async def send_message(self, content=None, **payload):
        type = disnake.InteractionResponseType.channel_message
        self._answer("send", type, {"content": content, **payload})

    async def edit_message(self, content=None, **payload):
        type = disnake.InteractionResponseType.message_update
        self._answer("edit_message", type, {"content": content, **payload})


class FakeInteraction:
    """`log` has every request in order, as (name, payload)."""

    def __init__(self, author, channel, *, component=False):
        self.author, self.channel, self.component = author, channel, component
        self.guild, self.guild_id = author.guild, author.guild.id
        self.log = []
        self.errors = {}
        self.response = FakeResponse(self)
        self.followup = SimpleNamespace(send=self._followup)

    def _do(self, name, payload):
        if name in self.errors:
            raise self.errors[name]
        self.log.append((name, payload))

    async def _followup(self, content=None, **payload):
        check(disnake.Webhook.send, {"content": content, **payload})
        self._do("followup", {"content": content, **payload})

    async def edit_original_response(self, content=None, **payload):
        check(disnake.Interaction.edit_original_response, {"content": content, **payload})
        self._do("edit", {"content": content, **payload})

    async def delete_original_response(self):
        self._do("delete", {})

    @property
    def names(self):
        return [name for name, _ in self.log]

    @property
    def last(self):
        return self.log[-1][1]

    @property
    def text(self):
        return self.last["content"]
