"""Favorites, without Discord."""

from pathlib import Path

import pytest
from fakes import settle
from test_playlists import ALI, GUILD, ListRig, tracks

from eca_bot.core import favorites as module
from eca_bot.core.errors import UserError
from eca_bot.core.favorites import LIMIT, Favorites
from eca_bot.model import Track
from eca_bot.storage.db import Database
from eca_bot.storage.marks import SHARED, MarkStore

OWNER = ALI.requester.id


@pytest.fixture
async def rig():
    db = await Database.open(Path(":memory:"))
    rig = ListRig(db)
    rig.commands.player(GUILD)
    rig.favorites = Favorites(rig.commands, MarkStore(db), rig.library)
    yield rig
    await rig.commands.close()
    await rig.player.detach()
    await db.close()
    await settle()


async def refused(work):
    with pytest.raises(UserError) as caught:
        await work
    return str(caught.value)


async def test_personal_favorites_are_not_in_the_log(rig):
    (a,) = tracks("A")
    assert await rig.favorites.toggle(GUILD, OWNER, a, ALI) is True
    assert await rig.favorites.tracks(GUILD, OWNER) == [a]
    assert await rig.favorites.toggle(GUILD, OWNER, a, ALI) is False
    assert await rig.favorites.tracks(GUILD, OWNER) == [] and rig.events == []


async def test_shared_favorites_send_one_event(rig):
    (a,) = tracks("A")
    assert await rig.favorites.add(GUILD, SHARED, a, ALI) is True
    assert await rig.favorites.add(GUILD, SHARED, a, ALI) is False
    (event,) = rig.events
    assert (event.kind, event.guild_id) == ("favorites_changed", GUILD)
    assert event.data["track"] == a and event.data["on"] is True
    assert "A" in event.message and ALI.requester.name in event.message
    await rig.favorites.remove(GUILD, SHARED, a.key, ALI)
    assert [event.data["on"] for event in rig.events] == [True, False]


async def test_shared_event_hides_the_secrets_of_an_address(rig):
    link = "https://example.com/a.mp3?token=abc"
    await rig.favorites.add(GUILD, SHARED, Track(f"url:{link}", link, url=link), ALI)
    assert "example.com/a.mp3" in rig.events[0].message and "abc" not in rig.events[0].message


async def test_removing_what_is_not_there(rig):
    assert "favorilerde değil" in await refused(rig.favorites.remove(GUILD, OWNER, "yt:A", ALI))
    (event,) = rig.events
    assert (event.kind, event.data["action"]) == ("command", "favorites_remove")


async def test_playing_favorites_leaves_missing_files_out(rig):
    lost = Track("file:eski.mp3", "Eski", source="file")
    a, b = tracks("A", "B")
    for track in (a, lost, b):
        await rig.favorites.add(GUILD, OWNER, track, ALI)
    played = await rig.favorites.play(GUILD, OWNER, ALI)
    assert played.missing == 1 and not played.cut and played.added.title == "Favorilerin"
    await settle()
    assert [item.track for item in played.added.items] == [b, a]


async def test_nothing_to_play(rig):
    assert "Kartta ❤️" in await refused(rig.favorites.play(GUILD, OWNER, ALI))
    assert "Panelden" in await refused(rig.favorites.play(GUILD, SHARED, ALI))
    lost = Track("file:eski.mp3", "Eski", source="file")
    await rig.favorites.add(GUILD, OWNER, lost, ALI)
    assert "artık kütüphanede yok" in await refused(rig.favorites.play(GUILD, OWNER, ALI))


async def test_full_list_is_refused(rig, monkeypatch):
    assert LIMIT == 500
    monkeypatch.setattr(module, "LIMIT", 2)
    a, b, c = tracks("A", "B", "C")
    for track in (a, b):
        await rig.favorites.add(GUILD, OWNER, track, ALI)
    text = await refused(rig.favorites.add(GUILD, OWNER, c, ALI))
    assert text == "❌ Favoriler dolu, en fazla 500 şarkı olabilir!"
    assert await rig.favorites.toggle(GUILD, OWNER, a, ALI) is False  # that makes room
    assert await rig.favorites.toggle(GUILD, OWNER, c, ALI) is True
