import asyncio
import logging
from datetime import UTC, datetime

import disnake
import pytest
from discord_fakes import FakeMember, FakeTextChannel
from discord_rig import GUILD, DiscordRig, until
from fakes import settle

from eca_bot.core.settings import GUILD_SETTINGS

OPTIONS = {
    "show": [],
    "normalize": ["state"],
    "leave": ["minutes", "channel", "message", "silent"],
    "card": ["channel"],
    "alerts": ["channel", "user"],
    "recaps": ["channel", "weekly", "monthly", "time"],
    "timezone": ["name"],
}


@pytest.fixture
async def rig():
    rig = DiscordRig()
    await rig.cog.cog_load()
    rig.chosen = FakeTextChannel(90, rig.guild, "bot_kanalı")
    yield rig
    await rig.close()


def saved(rig):
    return rig.store.saved.get(GUILD, {})


def is_private(inter):
    """Everything about settings is only for the one who asked, errors included."""
    assert inter.log[0] == ("defer", {"ephemeral": True})
    assert inter.last["allowed_mentions"].to_dict() == {"parse": []}
    return inter.names == ["defer", "edit"]


def is_refused(inter):
    is_private(inter)
    return inter.names == ["defer", "delete", "followup"] and inter.last["ephemeral"]


def lacking(right):
    permissions = disnake.Permissions(view_channel=True, send_messages=True, embed_links=True)
    setattr(permissions, right, False)
    return permissions


# --- Registration ---


def test_settings_need_manage_guild():
    command = DiscordRig().settings_cog.settings
    assert command.body.default_member_permissions == disnake.Permissions(manage_guild=True)
    assert command.body.contexts == disnake.InteractionContextTypes(guild=True)


def test_sub_commands_and_their_options():
    command = DiscordRig().settings_cog.settings
    options = {
        name: [option.name for option in child.body.options]
        for name, child in command.children.items()
    }
    assert options == OPTIONS
    for child in command.children.values():
        for thing in (child, *child.body.options):
            assert 0 < len(thing.description) <= 100
    leave = {option.name: option for option in command.children["leave"].body.options}
    assert (leave["minutes"].min_value, leave["minutes"].max_value) == (0, 120)
    assert leave["message"].max_length == 500
    assert not any(option.required for option in leave.values())


# --- show ---


async def test_show_lists_every_setting(rig):
    inter = await rig.configure("show")
    assert is_private(inter)
    *lines, youtube = inter.last["embed"].description.splitlines()
    # When the recaps come is told in the line of each.
    assert len(lines) == len(GUILD_SETTINGS) - 3 and youtube.startswith("**YouTube:**")
    assert all(line.startswith("**") and line.endswith("(varsayılan)") for line in lines)
    assert "**Ses seviyesi:** %50 (varsayılan)" in lines
    assert "**Haftalık özet:** Pazar 21:00 (varsayılan)" in lines
    assert rig.events == []  # nothing was changed


async def test_show_tells_the_values(rig):
    values = {
        "volume": 30,
        "crossfade": 0,
        "normalize": False,
        "autoplay": True,
        "loop": "queue",
        "filter": "8d",
        "leave_after": 0,
        "leave_channel": 90,
        "leave_message": "*" * 500,
        "card_channel": 80,
        "alert_channel": 90,
        "alert_user": 7,
        "recap_channel": 90,
        "recap_time": "09:30",
        "weekly_recap": False,
        "weekly_day": 0,
        "monthly_recap": False,
        "monthly_day": 28,
        "timezone": "America/New_York",
    }
    assert set(values) == set(GUILD_SETTINGS)
    for key, value in values.items():
        await rig.settings.set(GUILD, key, value)
    text = (await rig.configure("show")).last["embed"].description
    assert "varsayılan" not in text and len(text) <= 4096
    shown = dict(line.split(":** ") for line in text.splitlines())
    assert list(shown.values())[:8] == [
        "%30",
        "kapalı",
        "kapalı",
        "açık",
        "kuyruk",
        "8D",
        "hiç",
        "<#90>",
    ]
    assert list(shown.values())[9:-1] == [
        "<#80>",
        "<#90>",
        "<@7>",
        "<#90>",
        "kapalı",
        "kapalı",
        "`America/New_York`",
    ]


async def test_show_names_the_day_of_the_recap(rig):
    async def lines():
        text = (await rig.configure("show")).last["embed"].description
        return [line for line in text.splitlines() if "özet:" in line]

    assert await lines() == [
        "**Haftalık özet:** Pazar 21:00 (varsayılan)",
        "**Aylık özet:** Her ayın 1'i 21:00 (varsayılan)",
    ]
    await rig.settings.set_all(GUILD, {"recap_time": "09:30", "weekly_day": 0, "monthly_day": 20})
    assert await lines() == [
        "**Haftalık özet:** Pazartesi 09:30",
        "**Aylık özet:** Her ayın 20'si 09:30",
    ]


# --- Changes ---


async def test_normalize(rig):
    inter = await rig.configure("normalize", state="off")
    assert is_private(inter) and "kapalı" in inter.text
    assert rig.player.normalize is False and saved(rig) == {"normalize": False}
    assert "açık" in (await rig.configure("normalize", state="on")).text
    assert rig.player.normalize is True


async def test_leave_changes_only_what_is_given(rig):
    inter = await rig.configure("leave", minutes=10)
    assert is_private(inter) and "10 dakika" in inter.text and "mesaj yazmam" in inter.text
    assert saved(rig) == {"leave_after": 10}

    inter = await rig.configure("leave", channel=rig.chosen, message="Görüşürüz *{channel}*")
    assert "10 dakika" in inter.text and "<#90>" in inter.text
    assert r"Görüşürüz \*{channel}\*" in inter.text
    assert saved(rig) == {
        "leave_after": 10,
        "leave_channel": 90,
        "leave_message": "Görüşürüz *{channel}*",
    }

    inter = await rig.configure("leave", silent=True)
    assert "10 dakika" in inter.text and "mesaj yazmam" in inter.text
    assert saved(rig)["leave_channel"] is None
    assert saved(rig)["leave_message"] == "Görüşürüz *{channel}*"

    inter = await rig.configure("leave", minutes=0)
    assert "ayrılmam" in inter.text and "dakika" not in inter.text


async def test_long_leave_message_fits_into_the_answer(rig):
    inter = await rig.configure("leave", channel=rig.chosen, message="*" * 500)
    assert is_private(inter) and len(inter.text) <= 2000


@pytest.mark.parametrize(
    ("args", "needle"),
    [
        ({}, "`minutes`"),
        ({"silent": False}, "`minutes`"),
        ({"silent": True, "channel": True}, "`silent`"),
        ({"minutes": 3, "channel": True, "message": "x" * 501}, "500"),
        ({"minutes": 3, "message": "   "}, "boş"),
    ],
)
async def test_refused_leave_changes_nothing(rig, args, needle):
    if "channel" in args:
        args = args | {"channel": rig.chosen}
    inter = await rig.configure("leave", **args)
    assert is_refused(inter) and inter.text.startswith("❌") and needle in inter.text
    assert rig.store.writes == []
    (event,) = rig.of_kind("command")
    assert (event.data["action"], event.data["error"]) == ("set_setting", inter.text)


@pytest.mark.parametrize("name", ["leave", "alerts"])
async def test_command_with_several_settings_is_one_change(rig, name):
    saves, save = [], rig.store.save

    async def counted(*args):
        saves.append(args)
        await save(*args)

    rig.store.save = counted
    others = {"minutes": 9} if name == "leave" else {"user": rig.veli}
    await rig.configure(name, channel=rig.chosen, **others)
    assert len(saves) == 1 and len(saved(rig)) == 2 and len(rig.of_kind("command")) == 1


async def test_card_channel(rig):
    inter = await rig.configure("card", channel=rig.chosen)
    assert is_private(inter) and "<#90>" in inter.text
    assert saved(rig) == {"card_channel": 90}
    inter = await rig.configure("card")
    assert "son komutun yazıldığı kanalda" in inter.text
    assert saved(rig) == {"card_channel": None}


async def test_alerts_sets_both(rig):
    inter = await rig.configure("alerts", channel=rig.chosen, user=rig.veli)
    assert is_private(inter) and "<#90>" in inter.text and "<@7>" in inter.text
    assert saved(rig) == {"alert_channel": 90, "alert_user": 7}
    inter = await rig.configure("alerts", user=rig.veli)
    assert "son komutun yazıldığı kanala" in inter.text and "<@7>" in inter.text
    assert saved(rig) == {"alert_channel": None, "alert_user": 7}
    inter = await rig.configure("alerts", channel=rig.chosen)
    assert "<#90>" in inter.text and "kimse" in inter.text
    assert saved(rig) == {"alert_channel": 90, "alert_user": None}


async def test_recaps_tells_the_next_dates(rig, monkeypatch):
    now = datetime(2026, 12, 16, 12, tzinfo=UTC).timestamp()
    monkeypatch.setattr(rig.recaps, "_clock", lambda: now)
    inter = await rig.configure("recaps", channel=rig.chosen, time="9:30")
    assert is_private(inter)
    assert saved(rig) == {"recap_channel": 90, "recap_time": "09:30"}
    sunday = int(datetime(2026, 12, 20, 6, 30, tzinfo=UTC).timestamp())
    first = int(datetime(2027, 1, 1, 6, 30, tzinfo=UTC).timestamp())
    assert f"<t:{sunday}:F>" in inter.text and f"<t:{first}:F>" in inter.text
    assert "<#90>" in inter.text
    inter = await rig.configure("recaps", weekly="off")
    assert "Haftalık özet: kapalı" in inter.text and f"<t:{first}:F>" in inter.text
    assert saved(rig) == {"recap_channel": 90, "recap_time": "09:30", "weekly_recap": False}


async def test_recaps_without_a_channel(rig):
    assert "Kanal seçilmedi" in (await rig.configure("recaps", monthly="on", weekly="off")).text


@pytest.mark.parametrize("args", [{}, {"time": "25:00"}, {"time": "akşam", "weekly": "off"}])
async def test_refused_recaps_change_nothing(rig, args):
    assert is_refused(await rig.configure("recaps", **args)) and saved(rig) == {}


async def test_recaps_need_embeds(rig):
    rig.chosen.permissions = lacking("embed_links")
    inter = await rig.configure("recaps", channel=rig.chosen)
    assert is_refused(inter) and "bağlantı yerleştirme" in inter.text and saved(rig) == {}


async def test_timezone(rig):
    inter = await rig.configure("timezone", name="Europe/Berlin")
    assert is_private(inter) and "`Europe/Berlin`" in inter.text
    assert saved(rig) == {"timezone": "Europe/Berlin"}
    inter = await rig.configure("timezone", name="Mars/Base")
    assert is_refused(inter) and "Europe/Istanbul" in inter.text
    assert saved(rig) == {"timezone": "Europe/Berlin"}


async def test_timezone_suggestions(rig):
    command = rig.settings_cog.settings.children["timezone"]

    async def suggested(typed):
        return await command.autocompleters["name"](rig.settings_cog, rig.inter(), typed)

    assert "Europe/Istanbul" in await suggested("İSTAN")
    assert "America/New_York" in await suggested("new york")
    assert len(await suggested("")) == 25 and await suggested("mars") == []


@pytest.mark.parametrize(
    ("name", "right", "needle"),
    [
        ("card", "view_channel", "görme"),
        ("card", "send_messages", "mesaj gönderme"),
        ("card", "embed_links", "bağlantı yerleştirme"),
        ("alerts", "send_messages", "mesaj gönderme"),
        ("leave", "view_channel", "görme"),
    ],
)
async def test_channel_that_the_bot_cannot_use_is_refused(rig, name, right, needle):
    rig.chosen.permissions = lacking(right)
    inter = await rig.configure(name, channel=rig.chosen)
    assert is_refused(inter) and needle in inter.text and r"bot\_kanalı" in inter.text
    assert rig.store.writes == []
    assert rig.of_kind("command")[-1].data["error"] == inter.text


async def test_alerts_do_not_need_embeds(rig):
    rig.chosen.permissions = lacking("embed_links")
    await rig.configure("alerts", channel=rig.chosen)
    assert saved(rig)["alert_channel"] == 90


async def test_change_is_acknowledged_before_it_is_saved(rig):
    held = rig.store.hold = asyncio.get_running_loop().create_future()
    inter = rig.inter()
    running = asyncio.create_task(rig.configure("card", inter=inter, channel=rig.chosen))
    await settle()
    assert inter.names == ["defer"] and not running.done()
    held.set_result(None)
    await running
    assert is_private(inter)


async def test_failed_save_is_told(rig):
    rig.store.error = OSError("disk full")
    inter = await rig.configure("card", channel=rig.chosen)
    assert is_refused(inter) and "kaydedilemedi" in inter.text


async def test_changed_settings_are_one_line_in_the_log(rig):
    await rig.configure("leave", minutes=3, channel=rig.chosen)
    events = [event for event in rig.events if event.level != "debug"]
    assert [event.message for event in events] == [
        "🎮 Komut: Boş kanaldan ayrılma = 3, Ayrılma mesajının kanalı = 90 (Ali)",
    ]


# --- Where notices go ---


def posted(channel):
    return [message.shown["content"] for message in channel.messages]


def mentions(channel):
    return channel.messages[-1].shown["allowed_mentions"].to_dict()


async def test_notice_goes_to_the_chosen_channel(rig):
    rig.cog.notices.use(GUILD, rig.text)
    await rig.configure("alerts", channel=rig.chosen)
    rig.cog.notices.post(GUILD, "🍪 uyarı", setting="alert_channel")
    rig.cog.notices.post(GUILD, "🛑 durdu")
    await settle()
    assert posted(rig.chosen) == ["🍪 uyarı"] and posted(rig.text) == ["🛑 durdu"]


async def test_notice_falls_back_to_the_last_channel(rig, caplog):
    rig.cog.notices.use(GUILD, rig.text)
    await rig.configure("alerts", channel=rig.chosen)
    del rig.guild.channels[90]
    for _ in range(3):
        rig.cog.notices.post(GUILD, "🍪 uyarı", setting="alert_channel")
        await settle()
    assert posted(rig.text) == ["🍪 uyarı"] * 3 and posted(rig.chosen) == []
    (record,) = caplog.records
    assert record.levelno == logging.WARNING and "90" in record.getMessage()


async def test_closed_channel_is_logged_once_until_the_state_changes(rig, caplog):
    await rig.configure("alerts", channel=rig.chosen)

    async def post(permissions):
        rig.chosen.permissions = permissions
        rig.cog.notices.post(GUILD, "x", setting="alert_channel")
        await settle()

    fine = rig.chosen.permissions
    for permissions in (lacking("send_messages"), lacking("send_messages"), fine):
        await post(permissions)
    assert len(caplog.records) == 1 and posted(rig.chosen) == ["x"]
    await post(lacking("send_messages"))
    assert len(caplog.records) == 2
    await post(lacking("view_channel"))  # another reason
    assert len(caplog.records) == 3


async def test_notice_that_is_refused_goes_to_the_last_channel(rig, caplog):
    rig.cog.notices.use(GUILD, rig.text)
    await rig.configure("alerts", channel=rig.chosen)
    rig.chosen.errors["send"] = disnake.DiscordException("refused all the same")
    rig.cog.notices.post(GUILD, "🍪 uyarı", setting="alert_channel")
    await settle()
    assert posted(rig.text) == ["🍪 uyarı"]
    assert "refused all the same" in caplog.text and rig.of_kind("notice_not_sent") == []


@pytest.mark.parametrize("last", ["none", "the same"])
async def test_refused_notice_without_another_channel(rig, last):
    if last == "the same":
        rig.cog.notices.use(GUILD, rig.chosen)
    await rig.settings.set(GUILD, "alert_channel", 90)
    rig.chosen.errors["send"] = disnake.DiscordException("no")
    rig.cog.notices.post(GUILD, "🍪 uyarı", setting="alert_channel")
    await settle()
    assert rig.chosen.requests == ["send"]
    assert len(rig.of_kind("notice_not_sent")) == 1


async def test_notice_without_any_channel_is_logged(rig):
    rig.cog.notices.post(GUILD, "🍪 uyarı", setting="alert_channel")
    rig.cog.notices.post(6, "başka sunucu", setting="alert_channel")  # one the bot is not in
    await settle()
    events = rig.of_kind("notice_not_sent")
    assert [(event.guild_id, event.level) for event in events] == [
        (GUILD, "warning"),
        (6, "warning"),
    ]
    assert "🍪 uyarı" in events[0].message


async def test_only_the_chosen_user_is_mentioned(rig):
    FakeMember(rig.guild, 8, "Can")
    await rig.configure("alerts", channel=rig.chosen, user=rig.veli)
    rig.cog.notices.post(GUILD, "🍪 @everyone <@8>", setting="alert_channel", mention=rig.veli.id)
    await settle()
    assert posted(rig.chosen) == ["<@7> 🍪 @everyone <@8>"]
    assert mentions(rig.chosen) == {"parse": [], "users": [7]}


async def test_leave_message_cannot_ping(rig):
    text = "@everyone <@7> görüşürüz"
    inter = await rig.configure("leave", channel=rig.chosen, message=text)
    assert is_private(inter)
    message = rig.settings.get(GUILD, "leave_message")
    rig.cog.notices.post(GUILD, message, setting="leave_channel")
    await settle()
    assert posted(rig.chosen) == [text] and mentions(rig.chosen) == {"parse": []}


async def test_use_of_settings_does_not_count_as_the_last_command(rig):
    """It is often done in a channel of the admins, and notices are for those who listen."""
    admins = FakeTextChannel(91, rig.guild)
    await rig.run("queue")
    await rig.configure("show", inter=rig.inter(channel=admins))
    rig.cog.notices.post(GUILD, "x")
    await settle()
    assert posted(admins) == [] and posted(rig.text) == ["x"]


async def test_notice_waits_while_discord_sends_the_guild_again(rig, monkeypatch, caplog):
    monkeypatch.setattr("eca_bot.discord_ui.notices.RETRY_SECONDS", 0.01)
    await rig.run("queue")
    await rig.configure("alerts", channel=rig.chosen)
    caplog.clear()
    rig.guild.unavailable = True
    del rig.guild.channels[90]
    rig.cog.notices.post(GUILD, "🍪 uyarı", setting="alert_channel")
    rig.cog.notices.post(GUILD, "🔌 koptu")  # this one has no channel to wait for
    await asyncio.sleep(0.05)
    assert posted(rig.chosen) == [] and posted(rig.text) == ["🔌 koptu"]

    rig.guild.unavailable = False
    rig.guild.channels[90] = rig.chosen
    await until(lambda: rig.chosen.messages)
    assert posted(rig.chosen) == ["🍪 uyarı"] and posted(rig.text) == ["🔌 koptu"]
    assert caplog.records == []


async def test_notice_of_another_kind_does_not_replace_one_that_waits(rig, monkeypatch):
    rig.cog.notices.use(GUILD, rig.text)
    monkeypatch.setattr("eca_bot.discord_ui.notices.RETRY_SECONDS", 0.01)
    await rig.configure("alerts", channel=rig.chosen)
    rig.chosen.errors["send"] = rig.text.errors["send"] = OSError("no network")
    rig.cog.notices.post(GUILD, "🍪 uyarı", setting="alert_channel")
    await settle()
    rig.cog.notices.post(GUILD, "🔌 koptu")
    await settle()
    rig.chosen.errors.clear()
    rig.text.errors.clear()
    await asyncio.sleep(0.05)
    assert posted(rig.chosen) == ["🍪 uyarı"] and posted(rig.text) == ["🔌 koptu"]
