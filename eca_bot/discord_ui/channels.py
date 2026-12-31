"""Bringing the bot to the right voice channel, and finding the text channels chosen for it."""

import asyncio
import logging
from collections.abc import Callable
from weakref import WeakKeyDictionary

import disnake

from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.settings import EMBED_CHANNELS, Settings
from eca_bot.discord_ui.text import safe
from eca_bot.discord_ui.voice import GuildVoiceClient, VoiceOutput, release
from eca_bot.player.interfaces import State
from eca_bot.player.player import Player

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT = 20.0
# Of each handshake, also when disnake connects again later; it gives up after the first that
# takes longer. No shorter than the time the player waits for the connection.
HANDSHAKE_TIMEOUT = 60.0
MOVE_TIMEOUT = 5.0
LEAVE_TIMEOUT = 5.0
SPEAK_TIMEOUT = 10.0
LOOKUP_TIMEOUT = 10.0
POLL_SECONDS = 0.1

_JOIN_FIRST = "❌ Önce bir ses kanalına katılman gerekiyor!"
_NOT_CONNECTED = "❌ Hiçbir ses kanalında değilim! Önce `/join` ya da `/play` yaz."
_CONNECT_FAILED = "🔌 Ses kanalına bağlanamadım, birazdan tekrar dene."
_NOWHERE = "❌ Zaten hiçbir ses kanalında değilim!"
_LEAVE_FAILED = "🔌 Ses kanalından ayrılamadım, birazdan tekrar dene."
_STAGE_SILENT = "❌ Bu sahne kanalında konuşmacı olamıyorum, başka bir ses kanalı seç!"

# What it takes to write in a text channel. Without the first the bot has none of the others.
_WRITING = {
    "view_channel": "kanalını görme",
    "send_messages": "kanalına mesaj gönderme",
    "embed_links": "kanalına bağlantı yerleştirme",  # only for embeds
}
# What the log told last about a chosen text channel, by guild, channel and "with embeds".
_unusable: dict[tuple[int, int, bool], str] = {}

# One join, move or leave at a time in each guild.
_locks: WeakKeyDictionary[Player, asyncio.Lock] = WeakKeyDictionary()

# What was found out about users whom disnake did not know, by id, and the requests going on.
_are_bots: dict[int, bool] = {}
_asking: dict[int, asyncio.Task[bool]] = {}


def channel_name(channel: disnake.abc.GuildChannel) -> str:
    return safe(channel.name, 100)


def voice_channels(guild: disnake.Guild) -> list[disnake.VoiceChannel | disnake.StageChannel]:
    return sorted([*guild.voice_channels, *guild.stage_channels], key=_place)


def _place(channel: disnake.abc.GuildChannel) -> tuple[int, ...]:
    """Sorts channels of one kind as Discord shows them: first those in no category.

    Not Guild.by_category(), which fails while the category of some channel is just deleted.
    """
    category = channel.category
    first = (category.position, category.id) if category is not None else (-1, -1)
    return *first, channel.position, channel.id


def shown_channel(guild: disnake.Guild):
    """The voice channel in which Discord shows the bot. None at once after a kick, but also for
    a moment while disnake reconnects."""
    return _channel_of(guild.me) if guild.me is not None else None


def bot_channel(guild: disnake.Guild):
    """The voice channel the bot is in, also while disnake reconnects to it. None: in none."""
    if (channel := shown_channel(guild)) is not None:
        return channel
    return guild.voice_client.channel if guild.voice_client is not None else None


def require_same_channel(inter: disnake.Interaction, *, also_without_bot: bool = False) -> None:
    here = bot_channel(inter.guild)
    if here is None:
        if also_without_bot:
            return
        raise UserError(_NOT_CONNECTED)
    if _channel_of(inter.author) != here:
        raise UserError(f"❌ Bunun için **{channel_name(here)}** kanalında olmalısın!")


async def ensure_voice(inter: disnake.Interaction, commands: Commands) -> None:
    """Have the player play in the voice channel of the user, or raise a UserError."""
    _user_channel(inter)  # not only after waiting for somebody else's turn
    player = commands.player(inter.guild_id)
    async with _lock_of(player):
        channel = _user_channel(inter)
        if not await _has_live_output(player, channel.guild):
            await _connect(channel, player)
        elif (here := channel.guild.me.voice.channel) != channel:
            if has_listeners(here) is not False:  # somebody unknown may be a human
                raise UserError(
                    f"❌ Şu anda **{channel_name(here)}** kanalında çalıyorum, oraya gel!"
                )
            await _move(channel)


async def go_to(channel, commands: Commands) -> None:
    """Have the player play in `channel`, also if somebody listens where it is now, or raise a
    UserError."""
    player = commands.player(channel.guild.id)
    async with _lock_of(player):
        if not await _has_live_output(player, channel.guild):
            await _connect(channel, player)
        elif channel.guild.me.voice.channel != channel:
            await _move(channel)
        start_waiting(player)


async def has_joined(guild: disnake.Guild, commands: Commands) -> bool:
    """Is the bot in a voice channel? Whoever is just bringing it there is waited for."""
    player = commands.player(guild.id)
    async with _lock_of(player):
        return await _has_live_output(player, guild)


async def return_to(channel, commands: Commands) -> bool:
    """Go back to `channel` and on with what was cut off, or raise a UserError.

    False: the bot is in a voice channel already, and nothing was done.
    """
    player = commands.player(channel.guild.id)
    async with _lock_of(player):
        if await _has_live_output(player, channel.guild):
            return False
        await _connect(channel, player)
        start_waiting(player)
        return True


async def leave_voice(guild: disnake.Guild, commands: Commands) -> None:
    """Leave the voice channel, or raise a UserError. The queue is kept, and the bot does not come
    back by itself, whether this fails or not."""
    tell_leave_wanted(guild.id, commands)
    if bot_channel(guild) is None:
        raise UserError(_NOWHERE)
    player = commands.player(guild.id)
    async with _lock_of(player):
        await _leave(guild, player)


async def leave_if(guild: disnake.Guild, commands: Commands, is_wanted: Callable[[], bool]) -> bool:
    """leave_voice() without a user, if `is_wanted` still says so when nobody else is moving the
    bot. Returns whether the bot left."""
    player = commands.player(guild.id)
    async with _lock_of(player):
        if not is_wanted():
            return False
        tell_leave_wanted(guild.id, commands)
        await _leave(guild, player)
        return True


def tell_leave_wanted(guild_id: int, commands: Commands) -> None:
    """Keep the bot from coming back by itself. To be called before it leaves, as that can fail
    or take long."""
    commands.bus.emit(
        "leave_wanted",
        "👋 Botun ses kanalında olmaması istendi.",
        level="debug",
        guild_id=guild_id,
    )


def start_waiting(player: Player) -> None:
    """Play the queue also if it only has autoplay songs, see Player.attach()."""
    if player.state is State.IDLE and player.queue.items:
        player.resume()


def _lock_of(player: Player) -> asyncio.Lock:
    return _locks.setdefault(player, asyncio.Lock())


def _me_in_voice(guild: disnake.Guild) -> bool:
    return shown_channel(guild) is not None


def _channel_of(member: disnake.Member):
    return member.voice.channel if member.voice else None


def _user_channel(inter: disnake.Interaction):
    channel = _channel_of(inter.author)
    if channel is None:
        raise UserError(_JOIN_FIRST)
    return channel


async def _has_live_output(player: Player, guild: disnake.Guild) -> bool:
    # Out of the channel: kicked, or only reconnecting? `alive` tells within seconds.
    while (output := player.output) is not None and output.alive:
        if _me_in_voice(guild):
            return True
        await asyncio.sleep(POLL_SECONDS)
    await player.detach()
    return False


async def _leave(guild: disnake.Guild, player: Player) -> None:
    channel = bot_channel(guild)
    await player.detach()
    if (left := guild.voice_client) is not None and channel is not None:
        await release(left, channel)
    await _leave_for_sure(guild)


async def _leave_for_sure(guild: disnake.Guild) -> None:
    """Discord can still show the bot in a channel after its client is gone.

    Only its answer tells that the request arrived: without a gateway disnake may drop it.
    """
    if guild.voice_client is not None or not _me_in_voice(guild):
        return
    try:
        async with asyncio.timeout(LEAVE_TIMEOUT):
            await guild.change_voice_state(channel=None)
            while _me_in_voice(guild):
                await asyncio.sleep(POLL_SECONDS)
    except Exception as error:
        logger.warning("could not leave a voice channel: %r", error)
        raise UserError(_LEAVE_FAILED) from error


# --- Text channels ---


class NotKnownYet(Exception):
    """Early in a new session disnake knows no more of a guild than its id."""


def text_channel(
    guild: disnake.Guild, channel_id: int | None, *, embeds: bool = False
) -> disnake.abc.Messageable | None:
    """The channel, or None if none was chosen, it is gone or the bot may not write there.

    Raises NotKnownYet if that cannot be told before Discord has sent the guild again.
    """
    if channel_id is None:
        return None
    channel, key = guild.get_channel(channel_id), (guild.id, channel_id, embeds)
    if channel is None and guild.unavailable:
        raise NotKnownYet
    trouble = "it is gone" if channel is None else _missing_right(channel, embeds)
    if trouble is None:
        _unusable.pop(key, None)
        return channel
    if _unusable.get(key) != trouble:  # a card asks again every few seconds
        _unusable[key] = trouble
        logger.warning(
            "cannot use the chosen channel %s of guild %s: %s", channel_id, guild.id, trouble
        )
    return None


def text_channels(guild: disnake.Guild) -> list[disnake.TextChannel]:
    return sorted(guild.text_channels, key=_place)


def chosen_channel(
    bot: disnake.Client, settings: Settings, guild_id: int, key: str
) -> disnake.abc.Messageable | None:
    """The text channel that the setting `key` names, if the bot can use it. See text_channel()."""
    guild = bot.get_guild(guild_id)
    if guild is None:
        return None
    return text_channel(guild, settings.get(guild_id, key), embeds=key in EMBED_CHANNELS)


def require_writable(channel: disnake.TextChannel, *, embeds: bool = False) -> None:
    """Raise a UserError if text_channel() would refuse `channel`."""
    if right := _missing_right(channel, embeds):
        raise UserError(f"🚫 **{channel_name(channel)}** {_WRITING[right]} iznim yok!")


def is_writable(channel: disnake.TextChannel, *, embeds: bool = False) -> bool:
    return _missing_right(channel, embeds) is None


def _missing_right(channel: disnake.abc.GuildChannel, embeds: bool) -> str | None:
    allowed = channel.permissions_for(channel.guild.me)
    for right in _WRITING:
        if not getattr(allowed, right) and (embeds or right != "embed_links"):
            return right
    return None


# --- Joining and moving ---


async def _connect(channel, player: Player) -> None:
    _require_access(channel)
    guild = channel.guild
    if guild.voice_client is not None:
        await release(guild.voice_client, channel)
    await _leave_for_sure(guild)
    connected = False
    try:
        async with asyncio.timeout(CONNECT_TIMEOUT):
            vc = await channel.connect(timeout=HANDSHAKE_TIMEOUT, cls=GuildVoiceClient)
        if not vc.is_connected():  # disnake returns like this after its last attempt
            raise UserError(_CONNECT_FAILED)
        await _become_speaker(channel)
        connected = True
    except UserError:
        raise
    except TimeoutError as error:
        logger.warning("connecting to a voice channel took too long")
        raise UserError(_CONNECT_FAILED) from error
    except Exception as error:
        logger.exception("connecting to a voice channel failed")
        raise UserError(_CONNECT_FAILED) from error
    finally:
        # disnake keeps a client that was cancelled or failed, and refuses to connect again.
        if not connected and guild.voice_client is not None:
            await release(guild.voice_client, channel)
    await player.attach(VoiceOutput(vc, lambda: _me_in_voice(guild)))


async def _move(channel) -> None:
    """Whether the bot may leave those who listen where it is, the caller has to know."""
    guild = channel.guild
    _require_access(channel)
    try:
        async with asyncio.timeout(MOVE_TIMEOUT):
            await guild.voice_client.move_to(channel)
            while _channel_of(guild.me) != channel:
                await asyncio.sleep(POLL_SECONDS)
    except TimeoutError as error:
        raise UserError(f"❌ **{channel_name(channel)}** kanalına geçemedim!") from error
    await _become_speaker(channel)


def has_listeners(channel) -> bool | None:
    """Is anybody in the voice channel who is not a bot? None: only somebody unknown may be, see
    look_up_strangers()."""
    are_bots = [_is_bot(channel.guild, user_id) for user_id in channel.voice_states]
    if False in are_bots:
        return True
    return None if None in are_bots else False


def people_in(channel) -> int:
    """How many in the voice channel are not bots. Somebody unknown counts as well."""
    are_bots = [_is_bot(channel.guild, user_id) for user_id in channel.voice_states]
    return len(are_bots) - are_bots.count(True)


def strangers_in(channel) -> list[int]:
    """The ids of those of whom nobody knows whether they are bots."""
    return [id for id in channel.voice_states if _is_bot(channel.guild, id) is None]


async def look_up_strangers(channel, *, everybody: bool = False) -> bool:
    """Make sure that has_listeners() has an answer, or with `everybody` that people_in() is
    right. Returns whether that took a request.

    Without the members intent disnake knows nobody who was in the channel before the bot
    started. They are asked for one after another, and each only once. If that fails, they count
    as humans from then on: better to play for nobody than to leave somebody. But with
    `everybody` they stay unknown.
    """
    asked, failed = False, set()
    while everybody or has_listeners(channel) is None:
        user_id = next((id for id in strangers_in(channel) if id not in failed), None)
        if user_id is None:
            break
        asked = True
        if user_id not in _asking:
            _asking[user_id] = asyncio.create_task(_look_up(channel.guild, user_id))
        answer = _asking[user_id]
        await asyncio.wait({answer})
        if answer.cancelled():  # by stop_look_ups()
            break
        if not answer.result():
            failed.add(user_id)
            if not everybody:
                _are_bots[user_id] = False
    return asked


def stop_look_ups() -> None:
    """For the shutdown, once nobody waits for them any more: without Discord they would fail."""
    for task in _asking.values():
        task.cancel()
    _asking.clear()


async def _look_up(guild: disnake.Guild, user_id: int) -> bool:
    """Returns whether there was an answer."""
    try:
        async with asyncio.timeout(LOOKUP_TIMEOUT):
            _are_bots[user_id] = (await guild.fetch_member(user_id)).bot
        return True
    except Exception as error:
        logger.warning("could not look up somebody in a voice channel: %r", error)
        return False
    finally:
        _asking.pop(user_id, None)


def _is_bot(guild: disnake.Guild, user_id: int) -> bool | None:
    """None: nobody knows yet."""
    member = guild.get_member(user_id)
    return member.bot if member is not None else _are_bots.get(user_id)


def _is_stage(channel) -> bool:
    return channel.type is disnake.ChannelType.stage_voice


def _require_access(channel) -> None:
    allowed, name = channel.permissions_for(channel.guild.me), channel_name(channel)
    if not allowed.view_channel:
        raise UserError(f"🚫 **{name}** kanalını görme iznim yok!")
    if not allowed.connect:
        raise UserError(f"🚫 **{name}** kanalına bağlanma iznim yok!")
    if _is_stage(channel):
        if not allowed.mute_members:  # what it takes to become a speaker by oneself
            raise UserError(_STAGE_SILENT)
    elif not allowed.speak:
        raise UserError(f"🚫 **{name}** kanalında konuşma iznim yok!")
    # Discord can still show the bot itself there, for example after a crash.
    others = channel.voice_states.keys() - {channel.guild.me.id}
    full = 0 < channel.user_limit <= len(others)
    if full and not allowed.move_members:
        raise UserError(f"🚫 **{name}** kanalı dolu!")


async def _become_speaker(channel) -> None:
    """On a stage everybody starts in the audience."""
    me = channel.guild.me
    if not _is_stage(channel) or me.voice is None or not me.voice.suppress:
        return
    try:
        async with asyncio.timeout(SPEAK_TIMEOUT):
            await me.edit(suppress=False)
    except (disnake.HTTPException, TimeoutError) as error:
        raise UserError(_STAGE_SILENT) from error
