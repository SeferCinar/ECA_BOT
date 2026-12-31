import asyncio

import disnake
import pytest
from discord_rig import GUILD, DiscordRig
from fakes import settle, song

from eca_bot.core.errors import UserError
from eca_bot.discord_ui import fun_cog
from eca_bot.discord_ui.pages import lyrics_pages
from eca_bot.model import Actor, Requester, Track
from eca_bot.storage.marks import SHARED
from eca_bot.youtube.client import Lyrics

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


# --- Lyrics. All texts are made up. ---


class Finder:
    def __init__(self, text, source="LyricFind"):
        self.answer = Lyrics(text, source)
        self.asked = []

    async def of(self, track):
        self.asked.append(track.title)
        if self.answer.text is None:
            raise UserError("🔍 yok")
        return self.answer


async def ask_lyrics(rig, text, source="LyricFind", **options):
    rig.finder = rig.fun_cog._lyrics = Finder(text, source)
    return await rig.run("lyrics", **({"song": ""} | options))


async def test_lyrics_of_the_current_song(rig):
    await rig.run("join")
    rig.player.add([song("A*")])
    await settle()
    rig.events.clear()
    inter = await ask_lyrics(rig, "*bir*\n\n\n\niki <@1>")
    embed = inter.last["embed"]
    assert rig.finder.asked == ["A*"] and embed.title == r"🎤 A\*"
    assert embed.description == "\\*bir\\*\n\niki \\<@1\\>"
    assert "LyricFind" in embed.footer.text and "view" not in inter.last
    assert rig.events == []


async def test_lyrics_of_another_song(rig):
    rig.youtube.found = [Track("yt:B", "B", "", 200), Track("yt:C", "C", "", 200)]
    inter = await ask_lyrics(rig, "bir", source="", song="b şarkısı")
    assert rig.finder.asked == ["B"] and rig.player.current is None
    assert inter.last["embed"].footer.text is None


async def test_lyrics_that_are_not_there(rig):
    inter = await ask_lyrics(rig, "bir")
    assert "hiçbir şarkı çalmıyor" in inter.text and inter.last["ephemeral"]
    rig.youtube.found = [Track("yt:B", "B", "", 200)]
    inter = await ask_lyrics(rig, None, song="b")
    assert inter.text == "🔍 yok" and inter.last["ephemeral"]
    actions = [event.data["action"] for event in rig.of_kind("command")]
    assert actions == ["lyrics", "search", "lyrics"]


async def test_long_lyrics_have_pages(rig):
    rig.youtube.found = [Track("yt:B", "B", "", 200)]
    lines = [f"satır {number} " + "*" * 40 for number in range(300)]
    inter = await ask_lyrics(rig, "\n".join(lines), song="b")
    view, shown = inter.last["view"], []
    back, forward = view.children
    assert back.disabled
    while True:
        embed = inter.last["embed"]
        assert len(embed.description) <= 3500
        shown += embed.description.split("\n")
        if forward.disabled:
            break
        inter = await rig.press(view, 1, rig.veli)
    assert [line.replace("\\", "") for line in shown] == lines
    assert "Sayfa" in embed.footer.text and "LyricFind" in embed.footer.text
    view.stop()


def test_endless_line_is_no_problem():
    pages = lyrics_pages("*" * 9000 + "\nson")
    assert all(0 < len(page) <= 3500 for page in pages)
    assert "".join(pages).count("*") == 9000 and pages[-1].endswith("son")
