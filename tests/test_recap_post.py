import pytest
from discord_fakes import FakeTextChannel, forbidden
from discord_rig import GUILD, DiscordRig

from eca_bot.core.errors import UserError
from eca_bot.core.recap_text import RecapView
from eca_bot.discord_ui import recap_post
from eca_bot.discord_ui.recap_post import RecapPoster, recap_embed

VIEW = RecapView("📅 Haftanın özeti", "3 şarkı", (("🏆 Unvanlar", ("DJ: *_@everyone_*", "b")),))


@pytest.fixture
async def rig():
    rig = DiscordRig()
    rig.place = FakeTextChannel(90, rig.guild)
    rig.poster = RecapPoster(rig.bot, rig.settings)
    await rig.settings.set(GUILD, "recap_channel", 90)
    yield rig
    await rig.close()


async def refused(rig):
    with pytest.raises(UserError) as caught:
        await rig.poster.post(GUILD, VIEW)
    return str(caught.value)


async def test_recap_is_escaped_and_pings_nobody(rig):
    await rig.poster.post(GUILD, VIEW)
    (message,) = rig.place.messages
    embed = message.shown["embed"]
    assert (embed.title, embed.description) == (VIEW.title, VIEW.intro)
    assert embed.fields[0].value == r"DJ: \*\_@everyone\_\*" + "\nb"
    assert message.shown["allowed_mentions"].to_dict() == {"parse": []}


async def test_channel_that_cannot_be_used(rig):
    rig.place.permissions.embed_links = False
    assert "yazamıyorum" in await refused(rig)
    rig.place.permissions.embed_links = True
    await rig.settings.set(GUILD, "recap_channel", 91)
    assert "yazamıyorum" in await refused(rig)


async def test_message_that_discord_refuses(rig):
    rig.place.errors["send"] = forbidden()
    assert "kabul etmedi" in await refused(rig)


async def test_guild_that_discord_sends_again(rig, monkeypatch):
    monkeypatch.setattr(recap_post, "WAIT_SECONDS", 0.02)
    monkeypatch.setattr(recap_post, "POLL_SECONDS", 0.005)
    monkeypatch.setattr(rig.guild, "get_channel", lambda channel_id: None)
    rig.guild.unavailable = True
    assert "yazamıyorum" in await refused(rig)


def test_recap_stays_within_the_limits():
    sections = tuple((f"Bölüm {number}", ("*" * 500,) * 9) for number in range(9))
    embed = recap_embed(RecapView("*" * 400, "*" * 900, sections))
    assert len(embed) <= 6000 and len(embed.title) <= 256 and len(embed.fields) >= 4
    assert all(0 < len(field.value) <= 1024 for field in embed.fields)
