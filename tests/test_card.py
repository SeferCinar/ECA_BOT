import asyncio
import logging
from functools import partial

import disnake
import pytest
from discord_fakes import WRITE, FakeTextChannel, forbidden, http_error, not_found
from discord_rig import GUILD, DiscordRig, until
from fakes import settle, song

from eca_bot.core import favorites
from eca_bot.discord_ui import card_manager
from eca_bot.discord_ui.card import CardView, build_embed, card_buttons
from eca_bot.discord_ui.card_manager import CardManager
from eca_bot.discord_ui.text import safe, title_of
from eca_bot.model import Actor, QueueItem, Requester, Track
from eca_bot.youtube.errors import YouTubeError

INTERVAL = 0.03
ALI = Actor(Requester(1, "Ali"), "web")


@pytest.fixture
async def rig():
    rig = DiscordRig()
    yield rig
    await rig.close()


@pytest.fixture
async def carded(rig, monkeypatch):
    """A plays, B and C wait, and the card is in rig.text."""
    monkeypatch.setattr(card_manager, "MIN_INTERVAL", INTERVAL)
    rig.manager = CardManager(rig.bot, rig.commands, rig.settings)
    rig.manager.start()
    rig.manager.use(GUILD, rig.text)
    await rig.play(song("A"), song("B"), song("C"))
    await until(lambda: rig.text.messages)
    await quiet(rig)
    yield rig
    await rig.manager.stop()


async def quiet(rig):
    """Wait until every change was shown."""
    await asyncio.sleep(3 * INTERVAL)
    await settle()


def fields(embed):
    return {field.name: field.value for field in embed.fields}


def shown(rig):
    (message,) = rig.text.messages
    return message.shown["embed"]


def item(title="Şarkı", artist="", duration=200, **track):
    return QueueItem(Track("yt:x", title, artist, duration, **track), Requester(1, "Ali"))


# --- build_embed ---


async def test_artist_has_own_field(rig):
    await rig.play(item(artist="Duman"))
    assert fields(build_embed(rig.player))["Sanatçı"] == "Duman"
    rig.player.skip(Requester(1, "Ali"))
    await rig.play(item())
    assert "Sanatçı" not in fields(build_embed(rig.player))


async def test_long_and_markdown_titles(rig):
    await rig.play(item("x" * 300), item("a*b_c~d"))
    embed = build_embed(rig.player)
    assert len(embed.title) == 256
    assert fields(embed)["Sıradaki"] == r"a\*b\_c\~d"


@pytest.mark.parametrize("text", ["*" * 5000, "\\" * 256, "a" * 255 + "*", "[a](http://x)" * 90])
def test_safe_never_exceeds_the_limit_nor_cuts_an_escape(text):
    result = safe(text, 256)
    assert len(result) <= 256
    if result.endswith("…"):
        body = result[:-1]
        assert (len(body) - len(body.rstrip("\\"))) % 2 == 0


def test_text_of_strangers():
    assert safe("<@1> [x](y) `z` # |a|", 100) == r"\<@1\> \[x\](y) \`z\` \# \|a\|"
    assert safe("a\n\n b", 100) == "a b"
    link = "https://youtu.be/a_b"
    assert title_of(Track("k", link, url=link)) == f"<{link}>"
    assert title_of(Track("k", "  ", url=link)) == "Adsız şarkı"


async def test_embed_stays_within_the_limits(rig):
    nasty = "*" * 5000
    long = QueueItem(
        Track("k", nasty, nasty, 200, "https://x/" + "a" * 5000, "javascript:x"),
        Requester(1, nasty),
    )
    await rig.play(long, long)
    embed = build_embed(rig.player, nasty)
    assert len(embed) <= 6000 and len(embed.title) <= 256
    assert all(len(field.value) <= 1024 for field in embed.fields)
    # Discord refuses the whole card for an address it does not like.
    assert embed.url is None and embed.thumbnail.url is None


async def test_status_follows_the_player(rig):
    held = asyncio.get_running_loop().create_future()
    rig.outcomes = [held]
    assert "Çalma bitti" in build_embed(rig.player).description
    await rig.play(song("A"), song("B"))
    assert "Hazırlanıyor" in build_embed(rig.player).author.name
    held.set_result(None)
    await settle()
    rig.deck.play(100)
    embed = build_embed(rig.player)
    assert "Şimdi çalıyor" in embed.author.name
    assert "`1:40` ▰▰▰▰▰▰▰▰▱▱▱▱▱▱▱▱ `3:20`" == embed.description
    rig.player.pause()
    assert "Duraklatıldı" in build_embed(rig.player).author.name
    rig.output.connected = False
    assert "Yeniden bağlanıyor" in build_embed(rig.player).author.name
    await rig.player.detach()
    assert "2 şarkı bekliyor" in build_embed(rig.player).description


async def test_buttons_follow_the_player(rig):
    await rig.play(song("A"))

    def looks():
        (_, pause, _), (_, loop, autoplay), _ = card_buttons(rig.player)
        return str(pause.emoji), str(loop.emoji), loop.style.name, autoplay.style.name

    assert looks() == ("⏸️", "🔁", "secondary", "secondary")
    rig.player.pause()
    rig.player.set_loop("queue")
    rig.player.set_autoplay(True)
    assert looks() == ("▶️", "🔁", "primary", "primary")
    rig.player.set_loop("song")
    assert looks()[1] == "🔂"


# --- The view ---


async def test_buttons_have_stable_ids(rig):
    view = CardView(rig.commands, rig.favorites)
    ids = "np:previous np:pause np:skip np:shuffle np:loop np:autoplay np:favorite np:block".split()
    assert [button.custom_id for button in view.children] == ids
    assert [b.custom_id for row in card_buttons(rig.player) for b in row] == ids
    assert view.timeout is None and view.is_persistent()


async def test_card_buttons_work(rig):
    view = CardView(rig.commands, rig.favorites)
    previous, pause, skip, shuffle, loop, autoplay = range(6)
    await rig.run("join")
    rig.player.add([song("A"), song("B"), song("C")])
    await settle()

    assert (await rig.press(view, pause)).names == ["defer"]
    assert rig.player.state == "paused"
    await rig.press(view, pause)
    assert rig.player.state == "playing"
    for mode in ("song", "queue", "off"):
        await rig.press(view, loop)
        assert rig.player.queue.loop == mode
    await rig.press(view, autoplay)
    assert rig.player.autoplay
    await rig.press(view, shuffle)
    await rig.press(view, skip)
    assert rig.title != "A"
    await rig.press(view, previous)
    assert rig.title == "A"
    event = rig.of_kind("command")[-1]
    assert (event.data["via"], event.data["user_name"]) == ("card", "Ali")


@pytest.mark.parametrize("button", [4, 5])
async def test_setting_button_is_acknowledged_before_it_is_saved(rig, button):
    view = CardView(rig.commands, rig.favorites)
    await rig.run("join")
    rig.player.add([song("A")])
    await settle()
    held = rig.store.hold = asyncio.get_running_loop().create_future()
    pressing = asyncio.create_task(rig.press(view, button))
    await settle()
    inter = rig.inters[-1]
    assert inter.names == ["defer"] and not pressing.done()
    rig.store.error = OSError("disk full")
    held.set_result(None)
    await pressing
    assert inter.names == ["defer", "followup"]  # the card stays as it is
    assert inter.last["ephemeral"] and "kaydedilemedi" in inter.text


async def test_card_from_before_a_restart(rig):
    view = CardView(rig.commands, rig.favorites)
    for button in range(8):
        inter = await rig.press(view, button)
        assert inter.names == ["send"] and inter.last["ephemeral"]
        assert "hiçbir şarkı çalmıyor" in inter.text
    actions = "previous pause skip shuffle loop autoplay favorites_add set_blocked".split()
    assert [e.data["action"] for e in rig.of_kind("command")] == actions


async def test_button_needs_the_same_voice_channel(rig):
    view = CardView(rig.commands, rig.favorites)
    await rig.run("join")
    rig.player.add([song("A")])
    await settle()
    for channel in (None, rig.other_voice):
        rig.veli.enter(channel)
        rig.events.clear()
        inter = await rig.press(view, 2, rig.veli)
        assert inter.last["ephemeral"] and "Genel" in inter.text
        (event,) = rig.of_kind("command")
        assert (event.data["action"], event.data["via"]) == ("skip", "card")
        assert event.data["error"] == inter.text and event.data["user_name"] == "Veli"
    assert rig.title == "A"


# --- Favorites and blocks ---

HEART, BLOCK = 6, 7


@pytest.fixture
async def marked(rig):
    """A plays in the channel of Ali, B waits, and favorites and blocks have a database."""
    await rig.with_marks()
    rig.card = CardView(rig.commands, rig.favorites)
    await rig.run("join")
    rig.player.add([song("A*"), song("B")])
    await settle()
    rig.events.clear()
    return rig


async def test_heart_needs_no_voice_channel(marked):
    rig = marked
    assert rig.veli.voice is None
    inter = await rig.press(rig.card, HEART, rig.veli)
    assert inter.names == ["defer", "edit"] and inter.log[0][1]["ephemeral"]
    assert inter.text == r"❤️ **A\*** favorilerine eklendi."
    assert [track.title for track in await rig.favorites.tracks(GUILD, 7)] == ["A*"]
    inter = await rig.press(rig.card, HEART, rig.veli)
    assert inter.text == r"💔 **A\*** favorilerinden çıkarıldı."
    assert await rig.favorites.tracks(GUILD, 7) == [] and rig.events == []


async def test_two_people_have_their_own_hearts(marked):
    rig = marked
    for author in (rig.ali, rig.veli, rig.veli):
        await rig.press(rig.card, HEART, author)
    assert len(await rig.favorites.tracks(GUILD, 1)) == 1
    assert await rig.favorites.tracks(GUILD, 7) == []


async def test_heart_is_for_the_song_that_was_pressed(marked):
    rig = marked
    pressing = asyncio.create_task(rig.press(rig.card, HEART))
    await asyncio.sleep(0)
    rig.player.skip(Requester(1, "Ali"))
    assert "A" in (await pressing).text and rig.title == "B"


async def test_heart_with_a_full_list(marked, monkeypatch):
    rig = marked
    monkeypatch.setattr(favorites, "LIMIT", 0)
    inter = await rig.press(rig.card, HEART)
    assert "Favoriler dolu" in inter.text and inter.last["ephemeral"]
    (event,) = rig.events
    assert (event.data["action"], event.data["via"]) == ("favorites_add", "card")


async def test_block_and_unblock(marked):
    rig = marked
    inter = await rig.press(rig.card, BLOCK)
    assert inter.names == ["defer", "edit"] and inter.log[0][1]["ephemeral"]
    assert inter.text.startswith(r"🚫 **A\*** autoplay'de artık çalmayacak.")
    assert rig.blocks.has(GUILD, "yt:A*") and rig.title == "A*"
    inter = await rig.press(rig.card, BLOCK)
    assert inter.text == r"📻 **A\*** autoplay'e geri alındı."
    assert not rig.blocks.has(GUILD, "yt:A*")
    assert [event.data["via"] for event in rig.of_kind("blocks_changed")] == ["card", "card"]


async def test_block_needs_the_same_channel(marked):
    rig = marked
    for channel in (None, rig.other_voice):
        rig.veli.enter(channel)
        inter = await rig.press(rig.card, BLOCK, rig.veli)
        assert "Genel" in inter.text and inter.last["ephemeral"]
    assert not rig.blocks.has(GUILD, "yt:A*")
    assert [event.data["action"] for event in rig.events] == ["set_blocked"] * 2


async def test_block_button_is_red_for_a_blocked_song(rig):
    def style():
        return card_buttons(rig.player)[2][1].style

    assert style() is disnake.ButtonStyle.secondary
    rig.blocked = {"yt:A"}
    await rig.play(song("A"), song("B"))
    assert style() is disnake.ButtonStyle.danger
    rig.player.skip(Requester(1, "Ali"))
    assert style() is disnake.ButtonStyle.secondary


async def test_card_shows_a_block_from_elsewhere(carded):
    rig = carded
    await rig.with_marks()
    await rig.commands.set_blocked(GUILD, rig.player.current.track, True, ALI)
    await quiet(rig)
    (message,) = rig.text.messages
    assert message.shown["components"][2][1].style is disnake.ButtonStyle.danger


async def test_buttons_when_the_song_ended_meanwhile(marked):
    rig = marked
    rig.player.stop()
    for button in (HEART, BLOCK):
        inter = await rig.press(rig.card, button)
        assert "hiçbir şarkı çalmıyor" in inter.text and inter.last["ephemeral"]
    assert await rig.favorites.tracks(GUILD, 1) == []


# --- Keeping it up to date ---


async def test_failed_reason_on_card(carded):
    rig = carded
    rig.youtube.results["yt:B"] = YouTubeError("unavailable", "gone")
    rig.player.add([song("D")])
    rig.player.skip(Requester(1, "Ali"))
    await quiet(rig)
    reason = rig.of_kind("track_failed")[0].message
    assert shown(rig).title == "C"  # it started at once, and the reason is still there
    assert fields(shown(rig))["Son hata"] == f"**B**: {reason}"
    rig.player.skip(Requester(1, "Ali"))
    await quiet(rig)
    assert shown(rig).title == "D" and "Son hata" not in fields(shown(rig))


async def test_failure_goes_away_when_the_same_song_works(carded):
    rig, a = carded, carded.player.current

    async def shows_failure(kind):
        rig.bus.emit(kind, "olmadı", guild_id=GUILD, op=a.id, track=a.track)
        rig.player.set_volume(rig.player.volume)
        await quiet(rig)
        return "Son hata" in fields(shown(rig))

    assert await shows_failure("track_failed")
    assert await shows_failure("play_ended")  # of the play that failed
    assert await shows_failure("track_started")
    assert not await shows_failure("play_ended")


async def test_edits_are_coalesced(carded):
    rig = carded
    rig.text.requests.clear()
    for volume in range(10):
        rig.player.set_volume(volume)
        await asyncio.sleep(0)
    await quiet(rig)
    assert 1 <= len(rig.text.requests) <= 2
    assert "%9" in shown(rig).footer.text


async def test_change_during_an_edit_is_not_lost(carded):
    rig = carded
    message = rig.text.messages[0]
    edit = message.edit

    async def slow_edit(**payload):
        message.edit = edit
        rig.player.stop()  # nothing comes after this that could update the card
        return await edit(**payload)

    message.edit = slow_edit
    rig.player.set_volume(10)
    await quiet(rig)
    assert "Çalma bitti" in shown(rig).description
    assert message.shown["components"] == []


async def test_refreshes_only_while_playing(carded, monkeypatch):
    rig = carded
    monkeypatch.setattr(card_manager, "REFRESH_INTERVAL", 2 * INTERVAL)
    rig.player.set_volume(10)
    await quiet(rig)
    rig.text.requests.clear()
    await until(lambda: rig.text.requests.count("edit") >= 2)

    rig.player.pause()
    await quiet(rig)
    rig.text.requests.clear()
    await asyncio.sleep(5 * INTERVAL)
    assert rig.text.requests == []


async def test_no_edits_while_idle(carded, monkeypatch):
    rig = carded
    monkeypatch.setattr(card_manager, "REFRESH_INTERVAL", INTERVAL)
    rig.player.stop()
    await quiet(rig)
    (message,) = rig.text.messages
    assert "Çalma bitti" in message.shown["embed"].description
    assert message.shown["components"] == []
    rig.text.requests.clear()
    rig.player.set_volume(3)
    await quiet(rig)
    assert rig.text.requests == []
    assert rig.manager._cards[GUILD]._task.done()


async def test_new_song_reuses_a_recent_card(carded):
    rig = carded
    (message,) = rig.text.messages
    for _ in range(4):
        await rig.text.send("sohbet")
    rig.player.skip(Requester(1, "Ali"))
    await quiet(rig)
    assert message in rig.text.messages and message.shown["embed"].title == "B"

    await rig.text.send("sohbet")
    rig.player.set_volume(5)
    await quiet(rig)
    assert message in rig.text.messages  # the same song does not move it
    rig.player.skip(Requester(1, "Ali"))
    await quiet(rig)
    assert message not in rig.text.messages
    assert rig.text.messages[-1].shown["embed"].title == "C"


async def test_card_moves_to_the_channel_of_the_last_command(carded):
    rig, new = carded, FakeTextChannel(81)
    rig.manager.use(GUILD, new)
    await quiet(rig)
    assert rig.text.messages == [] and len(new.messages) == 1


async def test_deleted_card_comes_back(carded):
    rig = carded
    rig.text.messages.clear()
    rig.player.set_volume(5)
    await quiet(rig)
    assert "%5" in shown(rig).footer.text


@pytest.mark.parametrize("error", [forbidden(), http_error(), OSError("offline")])
async def test_errors_are_logged_once(carded, caplog, error):
    rig = carded
    rig.text.errors = dict.fromkeys(("send", "edit", "delete", "history"), error)
    caplog.clear()
    for volume in range(4):
        rig.player.set_volume(volume)
        await quiet(rig)
    assert rig.text.requests.count("edit") >= 4
    assert len([r for r in caplog.records if r.levelname != "DEBUG"]) == 1
    assert rig.player.state == "playing"

    rig.text.errors = {}
    rig.player.set_volume(50)
    await quiet(rig)
    assert "%50" in shown(rig).footer.text


async def test_card_mentions_nobody(carded):
    rig = carded
    rig.player.set_volume(5)
    await quiet(rig)
    for state in rig.text.messages[0].states:
        assert state["allowed_mentions"].to_dict() == {"parse": []}


@pytest.mark.parametrize("paused", [False, True])
async def test_outage_that_only_the_card_saw(carded, monkeypatch, paused):
    """It began and ended between two ticks of the player, so no event tells that it is over."""
    rig = carded
    monkeypatch.setattr(card_manager, "RECHECK_INTERVAL", INTERVAL)
    rig.output.connected = False
    if paused:
        rig.player.pause()
    else:
        rig.player.set_volume(5)
    await quiet(rig)
    assert "Yeniden bağlanıyor" in shown(rig).author.name
    rig.text.requests.clear()
    await asyncio.sleep(5 * INTERVAL)
    assert rig.text.requests == []

    rig.output.connected = True
    await asyncio.sleep(5 * INTERVAL)
    assert ("Duraklatıldı" if paused else "Şimdi çalıyor") in shown(rig).author.name
    assert rig.text.requests == ["edit"]


async def test_failing_card_is_not_retried_at_full_speed(carded, monkeypatch):
    rig = carded
    monkeypatch.setattr(card_manager, "RECHECK_INTERVAL", INTERVAL)
    rig.output.connected = False
    rig.player.set_volume(5)
    await quiet(rig)
    rig.text.errors["edit"] = forbidden()
    rig.text.requests.clear()
    rig.output.connected = True
    await asyncio.sleep(8 * INTERVAL)
    assert rig.text.requests == ["edit"]


async def test_card_that_cannot_be_deleted_loses_its_buttons(carded):
    rig, new = carded, FakeTextChannel(81)
    (old,) = rig.text.messages
    rig.text.errors["delete"] = forbidden()
    rig.manager.use(GUILD, new)
    await quiet(rig)
    assert old.shown["components"] == [] and len(new.messages) == 1
    assert rig.text.requests[-2:] == ["delete", "edit"]

    newer = FakeTextChannel(82)
    new.errors = {"delete": forbidden(), "edit": forbidden()}
    rig.manager.use(GUILD, newer)
    await quiet(rig)
    assert new.requests.count("edit") == 1 and len(newer.messages) == 1


# --- Music that nobody asked for in Discord ---


@pytest.fixture
async def fresh(rig, monkeypatch):
    """The bot has just started, and no command was used yet."""
    monkeypatch.setattr(card_manager, "MIN_INTERVAL", INTERVAL)
    rig.manager = CardManager(rig.bot, rig.commands, rig.settings)
    rig.manager.start()
    yield rig
    await rig.manager.stop()


async def test_music_from_the_panel_has_a_card_in_the_chosen_channel(fresh, chosen):
    rig = fresh
    await rig.settings.set(GUILD, "card_channel", chosen.id)
    await rig.play(song("A"))
    await until(lambda: chosen.messages)
    await quiet(rig)
    (message,) = chosen.messages
    assert message.shown["embed"].title == "A" and message.shown["components"]
    assert rig.text.requests == []


async def test_music_from_the_panel_waits_for_a_command_without_a_chosen_channel(fresh):
    rig = fresh
    await rig.play(song("A"))
    rig.player.set_volume(5)
    await quiet(rig)
    assert rig.text.requests == []
    rig.manager.offer(GUILD, rig.text)
    await quiet(rig)
    assert shown(rig).title == "A"


async def test_card_comes_where_a_command_was_used_before(fresh, chosen):
    """For example /queue, and then somebody starts music in the panel."""
    rig = fresh
    rig.manager.offer(GUILD, chosen)
    rig.manager.offer(GUILD, rig.text)
    await quiet(rig)
    assert rig.text.requests == []
    await rig.play(song("A"))
    await until(lambda: rig.text.messages)
    assert shown(rig).title == "A" and chosen.requests == []


async def test_command_of_before_does_not_go_before_the_chosen_channel(fresh, chosen):
    rig = fresh
    await rig.settings.set(GUILD, "card_channel", chosen.id)
    rig.manager.offer(GUILD, rig.text)
    await rig.play(song("A"))
    await until(lambda: chosen.messages)
    await quiet(rig)
    assert rig.text.requests == []


@pytest.fixture
async def refused(carded, monkeypatch):
    """Discord does not take the card, whatever it says about the rights."""
    rig = carded
    monkeypatch.setattr(card_manager, "REFUSED_INTERVAL", 20 * INTERVAL)
    rig.text.errors["send"] = forbidden()
    rig.text.messages.clear()
    rig.text.requests.clear()
    rig.player.set_volume(5)
    await quiet(rig)
    assert rig.text.requests.count("send") == 1
    return rig


async def test_refused_card_waits_before_the_next_try(refused):
    rig = refused
    for volume in range(3):
        rig.player.set_volume(volume)
        await quiet(rig)
    assert rig.text.requests.count("send") == 1
    del rig.text.errors["send"]
    await until(lambda: rig.text.messages)  # without any change
    assert rig.text.requests.count("send") == 2


async def test_refused_card_is_tried_at_once_in_another_channel(refused, chosen):
    rig = refused
    rig.manager.use(GUILD, chosen)
    await quiet(rig)
    assert len(chosen.messages) == 1


async def test_refused_card_is_tried_at_once_after_a_command(refused):
    rig = refused
    del rig.text.errors["send"]
    rig.manager.use(GUILD, rig.text)
    await quiet(rig)
    assert len(rig.text.messages) == 1


async def test_nobody_waits_for_a_refused_card_once_the_music_is_over(refused):
    rig = refused
    rig.player.stop()
    await asyncio.sleep(25 * INTERVAL)
    assert rig.text.requests.count("send") == 1


async def test_no_card_as_long_as_nothing_plays(fresh, chosen):
    rig = fresh
    rig.player.restore([song("A"), song("B")])
    await choose(rig, chosen.id)
    rig.player.shuffle()
    await quiet(rig)
    rig.manager.offer(GUILD, rig.text)
    await quiet(rig)
    assert rig.text.requests == [] and chosen.requests == []


async def test_card_does_not_come_back_after_leaving(fresh, chosen):
    rig = fresh
    await rig.settings.set(GUILD, "card_channel", chosen.id)
    await rig.play(song("A"))
    await until(lambda: chosen.messages)
    await rig.player.detach()  # as /leave
    await quiet(rig)
    chosen.messages.clear()  # and somebody deletes what is left of it
    chosen.requests.clear()
    await choose(rig, chosen.id)
    rig.player.set_volume(9)
    await quiet(rig)
    assert chosen.messages == [] and chosen.requests == []


async def test_no_card_once_the_bot_stops(fresh, chosen):
    rig = fresh
    await rig.settings.set(GUILD, "card_channel", chosen.id)
    await rig.manager.stop()
    await rig.play(song("A"))
    await quiet(rig)
    assert chosen.requests == []


# --- A channel of its own ---


@pytest.fixture
def chosen(rig):
    return FakeTextChannel(90, rig.guild)


async def choose(rig, channel_id):
    await rig.settings.set(GUILD, "card_channel", channel_id)
    rig.player.set_volume(5)  # any news for the card
    await quiet(rig)


async def test_card_goes_to_its_channel(carded, chosen):
    rig = carded
    await choose(rig, chosen.id)
    assert rig.text.messages == [] and len(chosen.messages) == 1  # moved, not doubled

    other = FakeTextChannel(81, rig.guild)
    rig.manager.use(GUILD, other)  # a command somewhere else does not move it
    await quiet(rig)
    rig.player.skip(Requester(1, "Ali"))
    await quiet(rig)
    assert other.messages == [] and rig.text.messages == []
    assert chosen.messages[-1].shown["embed"].title == "B"

    await choose(rig, None)
    assert chosen.messages == [] and len(other.messages) == 1


@pytest.mark.parametrize("trouble", ["deleted", "closed", "without embeds"])
async def test_deleted_card_channel_falls_back(carded, chosen, caplog, trouble):
    rig = carded
    await choose(rig, chosen.id)
    if trouble == "deleted":
        del rig.guild.channels[chosen.id]
        chosen.messages.clear()
    else:
        right = "send_messages" if trouble == "closed" else "embed_links"
        chosen.permissions = disnake.Permissions(WRITE.value)
        setattr(chosen.permissions, right, False)
    caplog.clear()
    for volume in range(3):
        rig.player.set_volume(volume)
        await quiet(rig)
    rig.player.skip(Requester(1, "Ali"))
    await quiet(rig)
    assert shown(rig).title == "B" and chosen.messages == []
    (record,) = caplog.records
    assert record.levelno == logging.WARNING and str(chosen.id) in record.getMessage()

    rig.guild.channels[chosen.id], chosen.permissions = chosen, WRITE
    rig.player.set_volume(9)
    await quiet(rig)
    assert rig.text.messages == [] and len(chosen.messages) == 1


async def test_old_card_in_a_closed_channel_loses_its_buttons(carded, chosen):
    rig = carded
    (old,) = rig.text.messages
    rig.text.errors["delete"] = forbidden()
    await choose(rig, chosen.id)
    assert old.shown["components"] == [] and len(chosen.messages) == 1


@pytest.mark.parametrize("paused", [False, True])
async def test_changed_setting_moves_the_card_at_once(carded, chosen, paused):
    rig = carded
    if paused:
        rig.player.pause()
        await quiet(rig)
    await rig.settings.set(GUILD, "card_channel", chosen.id)
    await quiet(rig)
    assert rig.text.messages == [] and len(chosen.messages) == 1
    await rig.settings.set(GUILD, "card_channel", None)
    await quiet(rig)
    assert chosen.messages == [] and len(rig.text.messages) == 1


async def test_card_stays_while_discord_sends_the_guild_again(carded, chosen, caplog):
    rig = carded
    await choose(rig, chosen.id)
    (card,) = chosen.messages
    caplog.clear()
    rig.guild.unavailable, channels = True, dict(rig.guild.channels)
    rig.guild.channels.clear()
    rig.player.set_volume(7)
    await quiet(rig)
    rig.player.skip(Requester(1, "Ali"))
    await quiet(rig)
    assert chosen.messages == [card] and rig.text.messages == []
    assert card.shown["embed"].title == "B" and "%7" in card.shown["embed"].footer.text

    rig.guild.unavailable = False
    rig.guild.channels.update(channels)
    rig.player.set_volume(8)
    await quiet(rig)
    assert chosen.messages == [card] and caplog.records == []


async def test_new_card_waits_until_discord_sent_the_guild(carded, chosen, monkeypatch):
    rig = carded
    monkeypatch.setattr(card_manager, "RECHECK_INTERVAL", INTERVAL)
    await choose(rig, chosen.id)
    chosen.messages.clear()  # somebody deleted the card
    rig.guild.unavailable = True
    del rig.guild.channels[chosen.id]
    rig.player.set_volume(7)
    await quiet(rig)
    assert chosen.messages == rig.text.messages == []

    rig.guild.unavailable = False
    rig.guild.channels[chosen.id] = chosen
    await until(lambda: chosen.messages)
    assert rig.text.messages == []


CHANNEL_GONE = partial(not_found, 10003)


@pytest.mark.parametrize("error", [forbidden, CHANNEL_GONE], ids=["forbidden", "gone"])
async def test_card_that_is_refused_goes_to_the_last_channel(carded, chosen, caplog, error):
    """What disnake knows about the channel can be wrong, so the check before does not tell all."""
    rig = carded
    chosen.errors["send"] = error()
    await choose(rig, chosen.id)
    (card,) = rig.text.messages
    for volume in range(3):  # it stays there and does not jump to and fro
        rig.player.set_volume(volume)
        await quiet(rig)
    assert rig.text.messages == [card] and "%2" in shown(rig).footer.text
    assert chosen.requests == ["send"]
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 1

    chosen.errors.clear()
    rig.text.messages.clear()  # a new card is due: it tries its own channel again
    rig.player.set_volume(9)
    await quiet(rig)
    assert rig.text.messages == [] and len(chosen.messages) == 1


@pytest.mark.parametrize("error", [http_error(), OSError("no network")], ids=["500", "network"])
async def test_card_does_not_change_its_channel_for_an_outage(carded, chosen, error):
    rig = carded
    chosen.errors["send"] = error
    await choose(rig, chosen.id)
    assert rig.text.messages == []
    chosen.errors.clear()
    rig.player.set_volume(9)
    await quiet(rig)
    assert rig.text.messages == [] and len(chosen.messages) == 1


async def fail_to_remove(rig, chosen):
    """The card moves to `chosen`, but the old one can be neither deleted nor edited."""
    (old,) = rig.text.messages
    rig.text.errors = {"delete": OSError("no network"), "edit": OSError("no network")}
    await choose(rig, chosen.id)
    assert len(chosen.messages) == 1 and old.shown["components"]
    return old


async def test_old_card_is_tried_again_with_the_next_update(carded, chosen, caplog):
    rig = carded
    await fail_to_remove(rig, chosen)
    for volume in range(3):
        rig.player.set_volume(volume)
        await quiet(rig)
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 1
    rig.text.errors = {}
    rig.player.set_volume(9)
    await quiet(rig)
    assert rig.text.messages == [] and len(chosen.messages) == 1
    count = len(rig.text.requests)
    rig.player.set_volume(10)
    await quiet(rig)
    assert len(rig.text.requests) == count  # that is done now


async def test_old_card_is_tried_again_after_the_music(carded, chosen):
    rig = carded
    await fail_to_remove(rig, chosen)
    rig.player.stop()
    await quiet(rig)
    rig.text.errors = {}
    rig.player.set_volume(9)  # no news for the card itself
    await quiet(rig)
    assert rig.text.messages == []


@pytest.mark.parametrize("error", [forbidden, CHANNEL_GONE], ids=["forbidden", "gone"])
@pytest.mark.parametrize("since", ["at once", "later"])
async def test_old_card_that_discord_refuses_is_given_up(carded, chosen, error, since):
    rig = carded
    if since == "later":
        await fail_to_remove(rig, chosen)
    rig.text.errors = {"delete": error(), "edit": error()}
    await choose(rig, chosen.id)
    if since == "later":
        rig.player.set_volume(6)
        await quiet(rig)
    assert len(chosen.messages) == 1
    count = len(rig.text.requests)
    for volume in range(2):
        rig.player.set_volume(volume)
        await quiet(rig)
    assert len(rig.text.requests) == count


async def test_old_card_is_not_tried_for_ever(carded, chosen, monkeypatch):
    rig = carded
    monkeypatch.setattr(card_manager, "REMOVE_TRIES", 2)
    await fail_to_remove(rig, chosen)
    for volume in range(4):
        rig.player.set_volume(volume)
        await quiet(rig)
    assert rig.text.requests.count("delete") == 1 + 2 and len(chosen.messages) == 1


async def test_stopping_finishes_an_old_card_too(carded, chosen):
    rig = carded
    old = await fail_to_remove(rig, chosen)
    rig.text.errors = {"delete": forbidden()}
    await rig.manager.stop()
    assert old.shown["components"] == [] and chosen.messages[0].shown["components"] == []


# --- Addresses ---

SECRET = "https://cdn.example.com/a_b/song.mp3?token=geheim#t=5"


async def test_card_hides_the_query_of_a_link(rig):
    link = QueueItem(Track(f"url:{SECRET}", SECRET, url=SECRET, duration=200), Requester(1, "Ali"))
    await rig.play(link, link)
    embed = build_embed(rig.player)
    assert embed.title == r"cdn.example.com/a\_b/song.mp3" and embed.url is None
    assert fields(embed)["Sıradaki"] == r"cdn.example.com/a\_b/song.mp3"
    assert "geheim" not in str(embed.to_dict())
    assert link.track.url == SECRET

    link.track = Track(f"url:{SECRET}", "Başlık", url=SECRET, duration=200)
    assert build_embed(rig.player).url is None
    link.track = Track("url:x", "Başlık", url="https://example.com/a#t=5", duration=200)
    assert build_embed(rig.player).url == "https://example.com/a"
    youtube = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    link.track = Track("yt:x", "Başlık", url=youtube, duration=200)
    assert build_embed(rig.player).url == youtube


@pytest.mark.parametrize(
    ("address", "text"),
    [
        (SECRET, r"cdn.example.com/a\_b/song.mp3"),
        ("HTTPS://example.com/a?token=geheim", "example.com/a"),
        ("https://example.com/a?q=<geheim>", "example.com/a"),
        ("https://ali:geheim@example.com/a", "example.com/a"),
        ("https://example.com/" + "a" * 90 + "?geheim", "example.com/" + "a" * 87 + "…"),
        ("http://[geheim?x", r"\[geheim"),
        ("https://example.com/sig/geheim/a.m3u8", "example.com/sig/.../a.m3u8"),
        ("https://example.com/a#geheim", "<https://example.com/a>"),
        ("https://example.com/a", "<https://example.com/a>"),
        ("https://youtu.be/x?t=5", "<https://youtu.be/x?t=5>"),
        ("https://music.youtube.com/watch?v=x", "<https://music.youtube.com/watch?v=x>"),
    ],
)
def test_address_as_a_title(address, text):
    assert title_of(Track("url:x", address, url=address), 100) == text


async def test_thumbnail_with_a_query_is_only_shown_for_youtube(rig):
    await rig.play(song("A"))

    def shown_for(key, thumbnail):
        rig.player.current.track = Track(key, "Başlık", thumbnail=thumbnail, duration=200)
        return build_embed(rig.player).thumbnail.url

    plain, signed = "https://example.com/a.jpg", "https://example.com/a.jpg?token=geheim"
    assert shown_for("url:x", plain) == plain
    assert shown_for("url:x", signed) is None
    assert shown_for("url:x", "https://ali:geheim@example.com/a.jpg") is None
    assert shown_for("yt:x", "https://i.ytimg.com/a.jpg?sqp=1") == "https://i.ytimg.com/a.jpg?sqp=1"


# --- A card after the last song ---


async def test_finished_card_follows_the_queue(carded):
    rig = carded
    await rig.player.detach()
    await quiet(rig)
    waiting = len(rig.player.queue.items)
    assert waiting and f"{waiting} şarkı bekliyor" in shown(rig).description
    rig.player.remove(rig.player.queue.items[0].id)
    await quiet(rig)
    assert f"{waiting - 1} şarkı bekliyor" in shown(rig).description
    rig.player.clear()
    await quiet(rig)
    assert "bekliyor" not in shown(rig).description
    assert rig.text.messages[-1].shown["components"] == []

    rig.text.requests.clear()
    rig.player.set_volume(5)  # nothing that the card shows
    await quiet(rig)
    assert rig.text.requests == []


async def test_stopping_corrects_a_card_that_shows_a_queue(carded):
    rig = carded
    await rig.player.detach()
    await quiet(rig)
    await rig.manager.stop()
    assert "bekliyor" not in shown(rig).description


# --- Stopping ---


async def test_stopping_finishes_the_cards(carded):
    rig = carded
    (message,) = rig.text.messages
    await rig.manager.stop()
    assert "durdu" in message.shown["embed"].description
    assert message.shown["components"] == []
    rig.text.requests.clear()
    rig.player.set_volume(5)
    rig.manager.use(GUILD, rig.text)
    await rig.manager.stop()
    await quiet(rig)
    assert rig.text.requests == []


async def test_stopping_waits_for_a_card_that_is_being_sent(carded):
    """Cancelled in the middle it would be left in the channel, with buttons."""
    rig, new = carded, FakeTextChannel(81)
    held = asyncio.get_running_loop().create_future()
    send = new.send

    async def slow_send(**payload):
        message = await send(**payload)
        await held
        return message

    new.send = slow_send
    rig.manager.use(GUILD, new)
    await until(lambda: new.messages)
    stopping = asyncio.create_task(rig.manager.stop())
    await settle()
    held.set_result(None)
    await stopping
    assert new.messages[0].shown["components"] == []


async def test_stopping_does_not_wait_for_ever_or_fail(carded, monkeypatch):
    rig = carded
    rig.text.errors["edit"] = forbidden()
    await rig.manager.stop()

    rig.text.errors.clear()
    monkeypatch.setattr(card_manager, "STOP_TIMEOUT", 0.03)
    rig.manager.start()
    rig.manager.use(GUILD, rig.text)
    await quiet(rig)
    message = rig.text.messages[-1]

    async def hang(**_):
        await asyncio.get_running_loop().create_future()

    message.edit = hang
    async with asyncio.timeout(1):
        await rig.manager.stop()


async def test_finished_card_is_left_alone(carded):
    rig = carded
    rig.player.stop()
    await quiet(rig)
    rig.text.requests.clear()
    await rig.manager.stop()
    assert rig.text.requests == []
