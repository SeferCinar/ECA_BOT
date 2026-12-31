import asyncio

import disnake
import pytest
from discord_rig import GUILD, DiscordRig

from eca_bot.discord_ui import fun_cog
from eca_bot.model import Actor, Requester, Track
from eca_bot.storage.marks import SHARED

ALI, VELI = 1, 7
SELECT = 2


@pytest.fixture
async def rig():
    rig = DiscordRig()
    await rig.with_marks()
    await rig.cog.cog_load()
    yield rig
    await rig.close()


async def like(rig, owner_id, *titles):
    for title in reversed(titles):  # so that they are listed in this order
        track = Track(f"yt:{title}", title, "Sanatçı", 200)
        await rig.favorites.add(GUILD, owner_id, track, Actor(Requester(1, "Ali"), "web"))
    rig.events.clear()


async def suggested(rig, typed="", author=None):
    child = rig.fun_cog.favorites.children["remove"]
    return await child.autocompleters["song"](rig.fun_cog, rig.inter(author), typed)


def test_favorites_are_registered():
    command = DiscordRig().fun_cog.favorites
    assert command.body.contexts == disnake.InteractionContextTypes(guild=True)
    options = {name: child.body.options for name, child in command.children.items()}
    assert {name: [o.name for o in found] for name, found in options.items()} == {
        "show": ["whose"],
        "play": ["whose"],
        "remove": ["song"],
    }
    for child in command.children.values():
        assert 0 < len(child.description) <= 100
        assert all(0 < len(option.description) <= 100 for option in child.body.options)


async def test_show_is_only_for_the_one_who_asked(rig):
    await like(rig, ALI, *(f"şarkı {number}" for number in range(1, 13)))
    shown = await rig.favorite("show")
    assert shown.names == ["defer", "edit"] and shown.log[0][1]["ephemeral"]
    embed, view = shown.last["embed"], shown.last["view"]
    assert embed.title == "❤️ Favorilerin" and "Sayfa 1/2 · 12 şarkı" in embed.footer.text
    assert embed.description.startswith("**1.** şarkı 1 · `3:20`\n")
    turned = await rig.press(view, 1)
    assert "**12.** şarkı 12" in turned.last["embed"].description
    await rig.choose(view, SELECT, 0)
    assert rig.title == "şarkı 11"
    view.stop()


async def test_show_of_the_shared_ones(rig):
    await like(rig, ALI, "A")
    await like(rig, SHARED, "*B*")
    shown = await rig.favorite("show", whose="shared")
    embed = shown.last["embed"]
    assert "Ortak" in embed.title and embed.description == r"**1.** \*B\* · `3:20`"
    shown.last["view"].stop()


@pytest.mark.parametrize("whose, text", [("own", "Henüz favorin yok"), ("shared", "Panelden")])
async def test_nothing_there(rig, whose, text):
    for command in ("show", "play"):
        inter = await rig.favorite(command, whose=whose)
        assert text in inter.text and inter.last["ephemeral"]


async def test_play_queues_all(rig):
    await like(rig, ALI, "A", "B", "C")
    await like(rig, VELI, "X")
    inter = await rig.favorite("play")
    assert not inter.log[0][1].get("ephemeral") and "3 şarkı" in inter.text
    assert rig.title == "A" and rig.queued == ["B", "C"]


async def test_play_needs_a_voice_channel(rig):
    await like(rig, VELI, "A")
    inter = await rig.favorite("play", rig.veli)
    assert "Önce bir ses kanalına" in inter.text and rig.player.current is None
    (event,) = rig.of_kind("command")
    assert event.data["action"] == "favorites_play"


async def test_remove_suggests_only_own_songs(rig):
    await like(rig, ALI, "İstanbul", "Ankara")
    await like(rig, VELI, "İzmir")
    await like(rig, SHARED, "Bursa")
    found = await suggested(rig)
    assert [choice.name for choice in found] == ["İstanbul · Sanatçı", "Ankara · Sanatçı"]
    (choice,) = await suggested(rig, " istanbul")
    inter = await rig.favorite("remove", song=choice.value)
    assert inter.text == "💔 **İstanbul** favorilerinden çıkarıldı."
    assert inter.log[0][1]["ephemeral"] and rig.events == []
    assert [track.title for track in await rig.favorites.tracks(GUILD, ALI)] == ["Ankara"]
    other = await rig.favorite("remove", song="İzmir")
    assert "favorilerde değil" in other.text
    assert "Ankara" in (await rig.favorite("remove", song="ankara")).text


async def test_suggestions_stay_within_the_limits(rig):
    who = Actor(Requester(1, "Ali"), "web")
    secret = "https://example.com/a.mp3?token=geheim"
    songs = [
        Track("file:" + "uzun/" * 60 + "a.mp3", "x" * 300, source="file"),
        Track(f"url:{secret}", secret, url=secret),
    ]
    for track in songs:
        await rig.favorites.add(GUILD, ALI, track, who)
    for choice in await suggested(rig):
        assert 0 < len(choice.name) <= 100 and 0 < len(choice.value) <= 100
        assert "geheim" not in choice.name + choice.value
        assert "çıkarıldı" in (await rig.favorite("remove", song=choice.value)).text
    assert await rig.favorites.tracks(GUILD, ALI) == []
    await like(rig, ALI, *map(str, range(30)))
    assert len(await suggested(rig)) == 25


async def test_slow_database_suggests_nothing(rig, monkeypatch):
    async def never(*args):
        await asyncio.get_running_loop().create_future()

    monkeypatch.setattr(fun_cog, "SUGGEST_SECONDS", 0.01)
    monkeypatch.setattr(rig.favorites, "tracks", never)
    assert await suggested(rig) == []
