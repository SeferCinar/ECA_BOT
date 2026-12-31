"""What /play suggests, without Discord."""

import json
from pathlib import Path

import pytest
from fakes import FakeLibrary
from test_history import Played
from test_playlists import ALI, GUILD, ListRig

from eca_bot.core.errors import UserError
from eca_bot.core.favorites import Favorites
from eca_bot.core.suggestions import MOST, Suggestions
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.marks import SHARED, MarkStore

OWNER = ALI.requester.id


class Folder(FakeLibrary):
    def load(self, track):
        return (Path(track.title), track) if self.paths([track]) else None


@pytest.fixture
async def rig():
    db = await Database.open(Path(":memory:"))
    rig = ListRig(db)
    rig.commands.player(GUILD)
    rig.library = Folder()
    rig.favorites = Favorites(rig.commands, MarkStore(db), rig.library)
    rig.played = Played(db)
    rig.suggestions = Suggestions(rig.favorites, rig.played.history, rig.lists, rig.library)
    yield rig
    await rig.commands.close()
    await rig.player.detach()
    await db.close()


def track(title, artist="", key=None):
    return Track(key or f"yt:{title}", title, artist, 200)


async def labels(rig, typed=""):
    return [found.label for found in await rig.suggestions.find(GUILD, OWNER, typed)]


async def test_order_and_no_song_twice(rig):
    for title in ("Eski", "Ortak", "Benim"):
        await rig.played.add(title, artist="Ada")
    await rig.played.add("Yabancı", guild_id=6)
    await rig.fill("Yaz", "x")
    await rig.favorites.add(GUILD, OWNER, track("Benim", "Ada"), ALI)
    for title in ("Benim", "Ortak"):
        await rig.favorites.add(GUILD, SHARED, track(title, "Ada"), ALI)
    await rig.favorites.add(GUILD, OWNER + 1, track("Başkasının"), ALI)
    rig.youtube.asked.clear()
    assert await labels(rig) == ["❤️ Benim · Ada", "❤️ Ortak · Ada", "🕘 Eski · Ada", "📃 Yaz"]
    assert rig.youtube.asked == []


async def test_typed_words_ignore_accents_and_case(rig):
    await rig.played.add("Şarkı İki", artist="Çınar")
    await rig.favorites.add(GUILD, OWNER, track("ŞARKI BİR", "Çınar"), ALI)
    await rig.fill("Şarkılar")
    assert await labels(rig, " sarki ") == [
        "❤️ ŞARKI BİR · Çınar",
        "🕘 Şarkı İki · Çınar",
        "📃 Şarkılar",
    ]
    assert await labels(rig, "cinar bir") == ["❤️ ŞARKI BİR · Çınar"]
    assert await labels(rig, "yok") == []


async def test_lists_always_have_room(rig):
    for number in range(40):
        await rig.played.add(f"yaz {number}")
    for name in ("Yaz 1", "Yaz 2"):
        await rig.fill(name)
    found = await labels(rig, "yaz")
    assert len(found) == MOST == 25 and found[-2:] == ["📃 Yaz 1", "📃 Yaz 2"]
    for number in range(3, 9):
        await rig.fill(f"Yaz {number}")
    found = await labels(rig, "yaz")
    assert len(found) == 25 and sum(label.startswith("📃") for label in found) == 5


async def test_values_never_exceed_100_characters(rig):
    long = "file:" + "a" * 100 + ".mp3"
    for song in (track("Uzun ad", key=long), track("x" * 300, "y" * 300, "yt:kısa")):
        await rig.favorites.add(GUILD, OWNER, song, ALI)
    (found,) = await rig.suggestions.find(GUILD, OWNER, "")
    assert found.value == "song:yt:kısa" and len(found.label) == 100


async def test_secret_address_is_not_shown(rig):
    link = "https://example.com/a.mp3?token=geheim"
    song = Track(f"url:{link}", link, url=link)
    await rig.favorites.add(GUILD, OWNER, song, ALI)
    (found,) = await rig.suggestions.find(GUILD, OWNER, "")
    assert "example.com/a.mp3" in found.label and "geheim" not in found.label + found.value
    assert await rig.suggestions.chosen(found.value) == song


@pytest.mark.parametrize("typed", ["https://", "HTTPS://x", "https://youtu.be/a", "youtu.be/abc"])
async def test_link_gets_no_suggestions(rig, typed):
    await rig.played.add(f"{typed} şarkısı")
    assert await rig.suggestions.find(GUILD, OWNER, typed) == []


async def test_chosen_suggestion_gives_the_song_or_the_list(rig):
    song = await rig.played.add("A")
    await rig.fill("Yaz: 1")
    values = [found.value for found in await rig.suggestions.find(GUILD, OWNER, "")]
    assert [await rig.suggestions.chosen(value) for value in values] == [song, "Yaz: 1"]


@pytest.mark.parametrize("text", ["song:bilinmeyen", "song:", "list:", "şarkı", "Song:yt:A"])
async def test_text_that_only_looks_like_a_suggestion_is_searched(rig, text):
    await rig.played.add("A")
    assert await rig.suggestions.chosen(text) is None


async def test_chosen_song_that_may_not_be_played(rig):
    link = "http://127.0.0.1/a.mp3"
    lost = track("Kayıp", key="file:kayıp.mp3")
    for song in (Track(f"url:{link}", "Yerel", url=link), lost):
        await rig.favorites.add(GUILD, OWNER, song, ALI)
        with pytest.raises(UserError):
            await rig.suggestions.chosen(f"song:{song.key}")
    rig.library.files["kayıp"] = lost
    assert await rig.suggestions.chosen("song:file:kayıp.mp3") == lost
    assert json.dumps(rig.youtube.asked) == "[]"
