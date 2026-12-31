import asyncio
import re
from types import SimpleNamespace

import pytest
from fakes import FakeLibrary, MemoryStore, Rig, settle, song
from test_commands import FakeYouTube

from eca_bot.core import playlists
from eca_bot.core.commands import COLLECTION_LIMIT, Commands
from eca_bot.core.errors import UserError
from eca_bot.core.playlists import Playlists
from eca_bot.core.settings import Settings
from eca_bot.core.tracks import public_key
from eca_bot.model import Actor, Requester, Track
from eca_bot.player import announcer
from eca_bot.storage.db import Database
from eca_bot.storage.playlists import PlaylistStore
from eca_bot.youtube.errors import TEXTS, YouTubeError

GUILD = 5
ALI = Actor(Requester(1, "Ali"), "discord")
VELI = Actor(Requester(7, "Veli"), "card")
ID = "dQw4w9WgXcQ"
LIST = "https://www.youtube.com/playlist?list=PL1"
LOCAL = Track("file:yerel.mp3", "Yerel", "", 100, source="file")


def tracks(*names):
    return [Track(f"yt:{name}", name, "Sanatçı", 200) for name in names]


class Folder(FakeLibrary):
    """Also tells which of its files are still there."""

    def paths(self, tracks):
        return {track.key: track.title for track in tracks if track in self.files.values()}


class ListRig(Rig):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.youtube = self.player._loads._resolver = self.resolver = FakeYouTube()
        self.library = Folder()
        settings = Settings(MemoryStore(), self.bus)
        self.commands = Commands(
            self.youtube, self.bus, lambda guild_id: self.player, settings, self.library, None
        )
        self.lists = Playlists(self.commands, PlaylistStore(db), self.youtube, self.library)

    async def fill(self, name, *titles, guild_id=GUILD):
        """A saved list with these songs."""
        await self.lists.create(guild_id, name, ALI)
        self.youtube.lists["FILL"] = ("", tracks(*titles))
        if titles:
            await self.lists.import_(guild_id, name, "https://youtube.com/playlist?list=FILL", ALI)
        self.events.clear()

    async def titles(self, name, guild_id=GUILD):
        _, songs = await self.lists.tracks(guild_id, name)
        return [track.title for track in songs]

    async def places(self):
        query = "SELECT place FROM playlist_items ORDER BY playlist_id, place"
        rows = await self.db.run(lambda con: con.execute(query).fetchall())
        return [place for (place,) in rows]

    def hold(self, ref="PL1"):
        """Keep YouTube from answering for the list."""
        held = self.youtube.lists[ref] = asyncio.get_running_loop().create_future()
        return held


@pytest.fixture
async def rig(tmp_path):
    db = await Database.open(tmp_path / "bot.db")
    rig = ListRig(db)
    yield rig
    await rig.commands.close()
    await rig.player.detach()
    await settle()
    await db.close()


async def refused(work):
    with pytest.raises(UserError) as caught:
        await work
    return str(caught.value)


async def until_asked(rig):
    """Until YouTube is asked for a list. The database answers from its own thread."""
    async with asyncio.timeout(3):
        while not rig.youtube.asked:
            await asyncio.sleep(0.002)


# --- Saved lists ---


async def test_saved_list_round_trip(rig):
    link = Track(f"yt:{ID}", "Klip", "Biri", 212, "https://y/klip")
    rig.youtube.results[f"yt:{ID}"] = SimpleNamespace(track=link)
    rig.youtube.found = tracks("Metin", "İkinci")
    rig.library.files["yerel"] = LOCAL
    lists = rig.lists
    await lists.create(GUILD, "Yaz", ALI)
    assert await lists.add(GUILD, "Yaz", f"https://youtu.be/{ID}", ALI) == ("Yaz", link)
    assert await lists.add(GUILD, "yaz", "metin", ALI) == ("Yaz", tracks("Metin")[0])
    assert await lists.add(GUILD, "Yaz", "yerel", ALI) == ("Yaz", LOCAL)
    playlist, songs = await lists.tracks(GUILD, "Yaz")
    assert (playlist.name, playlist.kind, playlist.ref, playlist.count) == ("Yaz", "saved", None, 3)
    assert songs == [link, *tracks("Metin"), LOCAL]
    assert await rig.places() == [1, 2, 3]

    played = await lists.play(GUILD, "Yaz", VELI)
    assert (played.missing, played.cut, played.added.title) == (0, False, "Yaz")
    waiting = rig.player.queue.items
    assert [item.track for item in waiting] == songs
    assert {item.requester for item in waiting} == {VELI.requester}


async def test_name_is_found_however_it_is_typed(rig):
    await rig.fill("  İSTANBUL   şarkıları ", "A")
    assert await rig.titles("istanbul sarkilari") == ["A"]
    assert [found.name for found in await rig.lists.all(GUILD)] == ["İSTANBUL şarkıları"]
    assert "zaten" in await refused(rig.lists.create(GUILD, "Istanbul ŞARKILARI", ALI))
    rig.youtube.asked.clear()
    assert "zaten" in await refused(rig.lists.link(GUILD, "istanbul şarkıları", LIST, ALI))
    assert rig.youtube.asked == [] and len(await rig.lists.all(GUILD)) == 1


@pytest.mark.parametrize(
    "name",
    [
        "",
        "   ",
        "x" * 61,
        "\u200b",
        "\u0301",
        "\u3164",
        "\u2800 \u2800",
        "\u115f",
        "\ufe0f",
        "\u200d",
    ],
)
async def test_names_that_cannot_be_used(rig, name):
    rig.youtube.lists["PL1"] = ("", tracks("A"))
    for work in (
        rig.lists.create(GUILD, name, ALI),
        rig.lists.link(GUILD, name, LIST, ALI),
        rig.lists.import_(GUILD, name, LIST, ALI),
    ):
        assert "1-60" in await refused(work)
    assert await rig.lists.all(GUILD) == [] and rig.youtube.asked == []


@pytest.mark.parametrize("unseen", ["\u200b", "\u3164", "\u2800", "\ufe0f", "\u200d", "\u202e"])
async def test_names_that_look_alike_are_the_same(rig, unseen):
    await rig.fill("a b", "A")
    typed = f"a{unseen} b{unseen}"
    assert "zaten" in await refused(rig.lists.create(GUILD, typed, ALI))
    assert await rig.titles(typed) == ["A"]


async def test_shown_name_keeps_its_emoji(rig):
    family, heart = "👨\u200d👩\u200d👧", "❤\ufe0f"
    flag = "🏴\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f"
    name = f"{family} {heart} {flag}"
    assert await rig.lists.create(GUILD, f"\u202e{name}\u200b\u3164", ALI) == name
    (found,) = await rig.lists.all(GUILD)
    assert found.name == name
    assert await rig.titles(name.replace("\u200d", "").replace("\ufe0f", "")) == []


async def test_odd_names_are_only_names(rig):
    for name in ("x" * 60, "🎵", "../../eca.db", "'; DROP TABLE playlists; --", "%", "**x**"):
        await rig.fill(name, "A")
        assert await rig.titles(name) == ["A"]
    assert len(await rig.lists.all(GUILD)) == 6


async def test_song_is_in_a_list_once(rig):
    await rig.fill("Yaz", "A", "B")
    rig.youtube.found = tracks("A")
    assert "zaten listede" in await refused(rig.lists.add(GUILD, "yaz", "a", ALI))
    assert await rig.titles("Yaz") == ["A", "B"]


async def test_removing_closes_the_gap(rig):
    await rig.fill("Yaz", "A", "B", "C")
    assert await rig.lists.remove(GUILD, "yaz", 2, ALI) == ("Yaz", tracks("B")[0])
    assert await rig.titles("Yaz") == ["A", "C"] and await rig.places() == [1, 2]
    for position in (0, -1, 3):
        assert "1-2" in await refused(rig.lists.remove(GUILD, "Yaz", position, ALI))
    await rig.lists.remove(GUILD, "Yaz", 1, ALI)
    await rig.lists.remove(GUILD, "Yaz", 1, ALI)
    assert "boş" in await refused(rig.lists.remove(GUILD, "Yaz", 1, ALI))


async def test_full_list_takes_no_more(rig):
    await rig.fill("Dolu", *map(str, range(500)))
    rig.youtube.asked.clear()
    assert "500" in await refused(rig.lists.add(GUILD, "Dolu", "x", ALI))
    assert "500" in await refused(rig.lists.import_(GUILD, "Dolu", LIST, ALI))
    assert rig.youtube.asked == []


async def test_only_one_song_can_be_added(rig):
    await rig.fill("Yaz")
    rig.youtube.asked.clear()
    assert "tek şarkı" in await refused(rig.lists.add(GUILD, "Yaz", LIST, ALI))
    assert rig.youtube.asked == []
    # A song that is opened out of a list is one song.
    rig.youtube.results[f"yt:{ID}"] = SimpleNamespace(track=tracks("A")[0])
    link = f"https://music.youtube.com/watch?v={ID}&list=RDAMVM{ID}"
    assert await rig.lists.add(GUILD, "Yaz", link, ALI) == ("Yaz", tracks("A")[0])


async def test_two_guilds_can_use_the_same_name(rig):
    await rig.fill("Yaz", "A")
    await rig.fill("yaz", "B", "C", guild_id=6)
    assert (await rig.titles("Yaz"), await rig.titles("Yaz", 6)) == (["A"], ["B", "C"])
    await rig.lists.remove(6, "Yaz", 1, ALI)
    assert (await rig.lists.delete(6, "Yaz", ALI)).count == 1
    assert await rig.titles("Yaz") == ["A"] and await rig.lists.all(6) == []


async def test_deleted_list_is_gone_with_its_songs(rig):
    await rig.fill("Yaz", "A", "B")
    deleted = await rig.lists.delete(GUILD, "yaz", ALI)
    assert (deleted.name, deleted.count) == ("Yaz", 2)
    assert await rig.places() == [] and await rig.lists.all(GUILD) == []
    for work in (
        rig.lists.tracks(GUILD, "Yaz"),
        rig.lists.add(GUILD, "Yaz", "a", ALI),
        rig.lists.remove(GUILD, "Yaz", 1, ALI),
        rig.lists.play(GUILD, "Yaz", ALI),
        rig.lists.delete(GUILD, "Yaz", ALI),
    ):
        assert "bir liste yok" in await refused(work)


# --- One song of a list ---


async def test_order_of_a_list(rig):
    names = [str(number) for number in range(500)]
    await rig.fill("Yaz", *names)
    await rig.lists.move(GUILD, "yaz", "yt:499", "yt:0", ALI)
    assert await rig.titles("Yaz") == ["499", *names[:-1]]
    await rig.lists.move(GUILD, "yaz", "yt:499", None, ALI)
    assert await rig.titles("Yaz") == names
    await rig.lists.move(GUILD, "yaz", "yt:0", None, ALI)
    await rig.lists.move(GUILD, "yaz", "yt:250", "yt:100", ALI)
    moved = [*names[1:100], "250", *names[100:250], *names[251:], "0"]
    assert await rig.titles("Yaz") == moved
    assert await rig.places() == list(range(1, 501))

    await asyncio.gather(
        rig.lists.move(GUILD, "Yaz", "yt:1", None, ALI),
        rig.lists.move(GUILD, "Yaz", "yt:499", "yt:2", VELI),
        rig.lists.remove_key(GUILD, "Yaz", "yt:7", VELI),
    )
    titles = await rig.titles("Yaz")
    assert titles[-1] == "1" and titles[:2] == ["499", "2"]
    assert sorted(titles) == sorted({*names} - {"7"})
    assert await rig.places() == list(range(1, 500))


async def test_move_that_is_not_possible_changes_nothing(rig):
    await rig.fill("Yaz", "A", "B", "C")
    for key, before in (("yt:X", None), ("yt:X", "yt:X"), ("yt:A", "yt:X"), ("", None)):
        assert "artık listede değil" in await refused(
            rig.lists.move(GUILD, "Yaz", key, before, ALI)
        )
    assert "bir liste yok" in await refused(rig.lists.move(GUILD, "Kış", "yt:A", None, ALI))
    assert {event.data["action"] for event in rig.events} == {"playlist_move"}
    rig.events.clear()
    for before in ("yt:A", "yt:B"):  # there it is already
        await rig.lists.move(GUILD, "Yaz", "yt:A", before, ALI)
    await rig.lists.move(GUILD, "Yaz", "yt:C", None, ALI)
    assert await rig.titles("Yaz") == ["A", "B", "C"] and await rig.places() == [1, 2, 3]
    assert rig.events == []


async def test_song_is_removed_by_key(rig):
    await rig.fill("Yaz", "A", "B", "C")
    await rig.lists.add_track(GUILD, "Yaz", tracks("D")[0], VELI)
    await rig.lists.move(GUILD, "Yaz", "yt:D", "yt:A", VELI)  # B is third now
    assert await rig.lists.remove_key(GUILD, "yaz", "yt:B", ALI) == ("Yaz", tracks("B")[0])
    assert await rig.titles("Yaz") == ["D", "A", "C"] and await rig.places() == [1, 2, 3]
    assert "artık listede değil" in await refused(rig.lists.remove_key(GUILD, "Yaz", "yt:B", ALI))
    assert await rig.titles("Yaz") == ["D", "A", "C"]


async def test_song_is_found_by_the_key_that_everybody_may_see(rig):
    address = "https://x.example/a.mp3?sig=geheim"
    signed = Track(f"url:{address}", address, url=address)
    await rig.fill("Yaz", "A")
    assert await rig.lists.add_track(GUILD, "yaz", signed, ALI) == "Yaz"
    key = public_key(signed.key)
    assert key != signed.key
    await rig.lists.move(GUILD, "Yaz", key, "yt:A", ALI)
    await rig.lists.move(GUILD, "Yaz", "yt:A", key, ALI)
    assert await rig.lists.remove_key(GUILD, "Yaz", key, ALI) == ("Yaz", signed)
    assert await rig.titles("Yaz") == ["A"]
    assert len(rig.events) == 4
    assert all("geheim" not in e.message and "x.example" in e.message for e in rig.events[:2])


async def test_adding_a_known_song(rig):
    await rig.fill("Yaz", *map(str, range(499)))
    assert await rig.lists.add_track(GUILD, "yaz", tracks("A")[0], ALI) == "Yaz"
    (event,) = rig.events
    assert (event.data["change"], event.data["count"]) == ("add", 1) and "A" in event.message
    assert "zaten listede" in await refused(rig.lists.add_track(GUILD, "Yaz", tracks("A")[0], ALI))
    assert "500" in await refused(rig.lists.add_track(GUILD, "Yaz", tracks("B")[0], ALI))
    assert "bir liste yok" in await refused(rig.lists.add_track(GUILD, "x", tracks("B")[0], ALI))
    assert rig.youtube.calls == [] and len(await rig.titles("Yaz")) == 500


async def test_song_in_a_list_made_for_it(rig):
    name = "\u202eYaz  Şarkıları "
    assert await rig.lists.add_track(GUILD, name, tracks("A")[0], ALI, create=True) == (
        "Yaz Şarkıları"
    )
    rig.youtube.found = tracks("B")
    assert (await rig.lists.add(GUILD, "Kış", "b", VELI, create=True))[0] == "Kış"
    assert await rig.titles("Yaz Şarkıları") == ["A"] and await rig.titles("Kış") == ["B"]
    # One event each, as for an import into a new list.
    told = [(e.kind, e.data["change"], e.data["playlist"]) for e in rig.events]
    assert told == [
        ("playlist_changed", "add", "Yaz Şarkıları"),
        ("playlist_changed", "add", "Kış"),
    ]


@pytest.mark.parametrize("name", ["yaz", "bağlı", "", "x" * 61, "\u200b"])
async def test_list_for_a_song_needs_a_free_and_good_name(rig, name):
    rig.youtube.lists["PL1"] = ("", tracks("A"))
    await rig.lists.link(GUILD, "Bağlı", LIST, ALI)
    await rig.fill("Yaz", "A")
    rig.youtube.asked.clear()
    song = tracks("B")[0]
    text = await refused(rig.lists.create(GUILD, name, ALI))
    assert await refused(rig.lists.add_track(GUILD, name, song, ALI, create=True)) == text
    assert await refused(rig.lists.add(GUILD, name, "b", ALI, create=True)) == text
    assert rig.youtube.asked == []
    assert await rig.titles("Yaz") == ["A"] and len(await rig.lists.all(GUILD)) == 2


async def test_no_list_is_made_for_a_song_that_is_not_found(rig):
    rig.youtube.found = []
    assert await refused(rig.lists.add(GUILD, "Yaz", "b", ALI, create=True))
    assert await rig.lists.all(GUILD) == []


async def test_name_that_is_taken_while_its_song_is_searched(rig):
    found = rig.youtube.found = asyncio.get_running_loop().create_future()
    adding = asyncio.create_task(rig.lists.add(GUILD, "Yaz", "b", ALI, create=True))
    await until_asked(rig)
    await rig.lists.create(GUILD, "yaz", VELI)
    found.set_result(tracks("B"))
    assert "zaten" in await refused(adding)
    assert await rig.titles("Yaz") == []


# --- Another name ---


async def test_rename(rig):
    await rig.fill("pop", "A", "B")
    await rig.fill("Rock", "C")
    assert "zaten" in await refused(rig.lists.rename(GUILD, "pop", "ROCK", ALI))
    assert "1-60" in await refused(rig.lists.rename(GUILD, "pop", " ", ALI))
    assert "bir liste yok" in await refused(rig.lists.rename(GUILD, "yok", "x", ALI))
    rig.events.clear()
    assert await rig.lists.rename(GUILD, "POP", " Pop ", ALI) == "Pop"
    assert await rig.lists.rename(GUILD, "pop", "Pop", ALI) == "Pop"  # as it is called already
    (event,) = rig.events
    assert (event.data["change"], event.data["playlist"]) == ("rename", "Pop")
    assert await rig.lists.rename(GUILD, "Pop", "Yaz", VELI) == "Yaz"
    event = rig.events[-1]
    assert (event.data["playlist"], event.data["old_name"]) == ("Yaz", "Pop")
    assert "Yaz" in event.message and "Veli" in event.message
    assert [found.name for found in await rig.lists.all(GUILD)] == ["Rock", "Yaz"]
    assert await rig.titles("yaz") == ["A", "B"]
    await rig.lists.create(GUILD, "pop", ALI)  # the old name is free
    assert await rig.lists.all(6) == []


async def test_linked_list_can_be_renamed(rig):
    rig.youtube.lists["PL1"] = ("", tracks("A"))
    await rig.lists.link(GUILD, "Bağlı", LIST, ALI)
    assert await rig.lists.rename(GUILD, "Bağlı", "Yeni", ALI) == "Yeni"
    (found,) = await rig.lists.all(GUILD)
    assert (found.name, found.kind, found.ref) == ("Yeni", "linked", LIST)
    assert await rig.titles("Yeni") == ["A"]


@pytest.mark.parametrize("change", ["add", "import"])
async def test_list_that_is_renamed_while_youtube_is_asked(rig, change):
    await rig.fill("Yaz", "A")
    rig.youtube.asked.clear()
    held = asyncio.get_running_loop().create_future()
    if change == "add":
        rig.youtube.found = held
        work, answer = rig.lists.add(GUILD, "Yaz", "b", ALI), tracks("B")
    else:
        rig.youtube.lists["PL1"] = held
        work, answer = rig.lists.import_(GUILD, "Yaz", LIST, ALI), ("", tracks("B"))
    changing = asyncio.create_task(work)
    await until_asked(rig)
    await rig.lists.rename(GUILD, "Yaz", "Kış", VELI)
    await rig.lists.create(GUILD, "Yaz", VELI)  # another one
    held.set_result(answer)
    await changing
    assert await rig.titles("Kış") == ["A", "B"] and await rig.titles("Yaz") == []
    assert rig.events[-1].data["playlist"] == "Kış"


async def test_new_list_is_not_taken_for_a_deleted_one(rig):
    """SQLite gives the new one the same id."""
    await rig.fill("Yaz", "A")
    rig.youtube.asked.clear()
    found = rig.youtube.found = asyncio.get_running_loop().create_future()
    adding = asyncio.create_task(rig.lists.add(GUILD, "Yaz", "b", ALI))
    await until_asked(rig)
    await rig.lists.delete(GUILD, "Yaz", VELI)
    await rig.lists.create(GUILD, "Kış", VELI)
    found.set_result(tracks("B"))
    assert "bir liste yok" in await refused(adding)
    assert await rig.titles("Kış") == []


# --- Import ---


async def test_import_takes_500_at_most(rig):
    rig.youtube.lists["PL1"] = ("", tracks(*map(str, range(600))))
    done = await rig.lists.import_(GUILD, "Büyük", LIST, ALI)
    assert (done.count, done.repeated, done.cut) == (500, 0, True)
    assert await rig.titles("Büyük") == [str(number) for number in range(500)]
    # One more than fits tells that there are more.
    assert rig.youtube.asked == [("PL1", COLLECTION_LIMIT + 1)]


async def test_import_into_an_existing_list_adds(rig):
    await rig.fill("Yaz", "A", "B")
    rig.youtube.lists["PL1"] = ("", tracks("C", "A", "D", "C"))
    done = await rig.lists.import_(GUILD, "yaz", LIST, ALI)
    assert (done.name, done.count, done.repeated, done.cut) == ("Yaz", 2, 2, False)
    assert await rig.titles("Yaz") == ["A", "B", "C", "D"] and await rig.places() == [1, 2, 3, 4]


async def test_import_fills_a_list_up_to_its_limit(rig):
    await rig.fill("Yaz", *map(str, range(498)))
    rig.youtube.lists["PL1"] = ("", tracks("A", "B", "C"))
    done = await rig.lists.import_(GUILD, "Yaz", LIST, ALI)
    assert (done.count, done.cut) == (2, True)
    assert (await rig.titles("Yaz"))[-2:] == ["A", "B"]


async def test_import_that_fails_leaves_no_list(rig):
    rig.youtube.lists["PL1"] = YouTubeError("unavailable", "private")
    assert await refused(rig.lists.import_(GUILD, "Yaz", LIST, ALI)) == TEXTS["unavailable"]
    rig.youtube.lists["PL1"] = ("", [])
    assert "çalınabilecek" in await refused(rig.lists.import_(GUILD, "Yaz", LIST, ALI))
    for text in (f"https://youtu.be/{ID}", "şarkı adı", "https://example.com/list"):
        assert "liste ya da albüm" in await refused(rig.lists.import_(GUILD, "Yaz", text, ALI))
    assert await rig.lists.all(GUILD) == []


# --- Linked lists ---


async def test_linked_list_is_always_fresh(rig):
    rig.youtube.lists["PL1"] = ("Başlık", tracks("A", "B"))
    await rig.lists.link(GUILD, "Bağlı", LIST, ALI)
    (found,) = await rig.lists.all(GUILD)
    assert (found.kind, found.ref, found.count) == ("linked", LIST, None)
    await rig.lists.play(GUILD, "Bağlı", ALI)
    assert rig.queued == ["A", "B"] and await rig.places() == []
    rig.youtube.lists["PL1"] = ("Başlık", tracks("B", "C"))
    assert (await rig.lists.play(GUILD, "Bağlı", ALI)).added.title == "Bağlı"
    assert rig.queued == ["A", "B", "B", "C"]
    assert await rig.titles("Bağlı") == ["B", "C"]


@pytest.mark.parametrize(
    ("link", "ref"),
    [
        ("music.youtube.com/playlist?list=PL1&si=geheim", LIST),
        ("<https://youtube.com/watch?list=PL1>", LIST),
        ("https://music.youtube.com/browse/VLPL1", LIST),
        ("https://music.youtube.com/browse/MPREb_1", "https://music.youtube.com/browse/MPREb_1"),
        (
            "https://music.youtube.com/playlist?list=RDCLAK5uy_x",  # curated, and no mix
            "https://www.youtube.com/playlist?list=RDCLAK5uy_x",
        ),
    ],
)
async def test_link_keeps_the_canonical_address(rig, link, ref):
    for list_id in ("PL1", "MPREb_1", "RDCLAK5uy_x"):
        rig.youtube.lists[list_id] = ("", tracks("A"))
    await rig.lists.link(GUILD, "Bağlı", link, ALI)
    assert (await rig.lists.all(GUILD))[0].ref == ref
    assert await rig.titles("Bağlı") == ["A"]


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        (f"https://music.youtube.com/playlist?list=RDAMVM{ID}", "mix"),
        ("https://music.youtube.com/browse/VLRDEM1", "mix"),
        (f"https://www.youtube.com/watch?v={ID}&list=PL1", "liste ya da albüm"),
        ("https://open.spotify.com/playlist/1", "liste ya da albüm"),
        ("yaz şarkıları", "liste ya da albüm"),
    ],
)
async def test_what_cannot_be_linked(rig, text, needle):
    assert needle in await refused(rig.lists.link(GUILD, "Bağlı", text, ALI))
    assert rig.youtube.asked == [] and await rig.lists.all(GUILD) == []


async def test_link_is_tried_first(rig):
    rig.youtube.lists["PL1"] = YouTubeError("unavailable", "private")
    assert await refused(rig.lists.link(GUILD, "Bağlı", LIST, ALI)) == TEXTS["unavailable"]
    rig.youtube.lists["PL1"] = ("", [])
    assert "çalınabilecek" in await refused(rig.lists.link(GUILD, "Bağlı", LIST, ALI))
    assert await rig.lists.all(GUILD) == []


async def test_linked_list_that_fails_plays_nothing(rig):
    rig.youtube.lists["PL1"] = ("", tracks("A"))
    await rig.lists.link(GUILD, "Bağlı", LIST, ALI)
    rig.youtube.lists["PL1"] = YouTubeError("network", "x")
    rig.events.clear()
    assert await refused(rig.lists.play(GUILD, "Bağlı", ALI)) == TEXTS["network"]
    assert rig.queued == []
    (event,) = rig.of_kind("command")
    assert (event.data["action"], event.data["error"]) == ("playlist_play", TEXTS["network"])


async def test_linked_list_gives_500_songs_at_most(rig):
    rig.youtube.lists["PL1"] = ("", tracks(*map(str, range(501))))
    await rig.lists.link(GUILD, "Bağlı", LIST, ALI)
    played = await rig.lists.play(GUILD, "Bağlı", ALI)
    assert played.cut and len(played.added.items) == 500


async def test_linked_list_cannot_be_edited(rig):
    rig.youtube.lists["PL1"] = ("", tracks("A"))
    await rig.lists.link(GUILD, "Bağlı", LIST, ALI)
    rig.youtube.asked.clear()
    for work in (
        rig.lists.add(GUILD, "Bağlı", "b", ALI),
        rig.lists.remove(GUILD, "Bağlı", 1, ALI),
        rig.lists.add_track(GUILD, "Bağlı", tracks("B")[0], ALI),
        rig.lists.remove_key(GUILD, "Bağlı", "yt:A", ALI),
        rig.lists.move(GUILD, "Bağlı", "yt:A", None, ALI),
        rig.lists.import_(GUILD, "Bağlı", LIST, ALI),
    ):
        text = await refused(work)
        assert "bağlı bir liste" in text and LIST in text
    assert rig.youtube.asked == [] and await rig.places() == []


# --- Playing ---


async def test_empty_list_says_so(rig):
    await rig.fill("Boş")
    assert "boş" in await refused(rig.lists.play(GUILD, "Boş", ALI))
    assert await rig.titles("Boş") == []


async def test_missing_local_file_is_left_out_with_a_note(rig):
    rig.library.files |= {"yerel": LOCAL, "eski": Track("file:eski.mp3", "Eski", source="file")}
    await rig.fill("Yaz", "A")
    await rig.lists.add(GUILD, "Yaz", "eski", ALI)
    await rig.lists.add(GUILD, "Yaz", "yerel", ALI)
    del rig.library.files["eski"]
    played = await rig.lists.play(GUILD, "Yaz", ALI)
    assert played.missing == 1 and rig.queued == ["A", "Yerel"]
    assert await rig.titles("Yaz") == ["A", "Eski", "Yerel"]

    rig.library.files.clear()
    await rig.lists.remove(GUILD, "Yaz", 1, ALI)
    assert "dosyaları" in await refused(rig.lists.play(GUILD, "Yaz", ALI))
    assert rig.queued == ["A", "Yerel"]


async def test_no_song_is_left_out_while_the_folder_cannot_be_read(rig, caplog):
    def refuse(tracks):
        raise PermissionError(13, "Permission denied")

    rig.library.files["yerel"] = LOCAL
    await rig.fill("Yaz", "A")
    await rig.lists.add(GUILD, "Yaz", "yerel", ALI)
    rig.library.paths = refuse
    played = await rig.lists.play(GUILD, "Yaz", ALI)
    assert played.missing == 0 and rig.queued == ["A", "Yerel"]
    assert "Permission denied" in caplog.text


@pytest.fixture
async def playing(rig):
    """A list "Bağlı" that is linked, a saved one "Yaz" with B, and A is playing."""
    await rig.fill("Yaz", "B")
    rig.youtube.lists["PL1"] = ("", tracks("X"))
    await rig.lists.link(GUILD, "Bağlı", LIST, ALI)
    await rig.play(song("A"))
    rig.youtube.asked.clear()
    rig.events.clear()
    yield rig
    assert rig.commands._adding == {}


async def test_slow_list_keeps_its_place_in_line(playing):
    rig, held = playing, playing.hold()
    rig.youtube.found = tracks("C")
    slow = asyncio.create_task(rig.lists.play(GUILD, "Bağlı", ALI))
    await until_asked(rig)
    saved = asyncio.create_task(rig.lists.play(GUILD, "Yaz", VELI))
    await settle()
    later = asyncio.create_task(rig.commands.play(GUILD, "c", VELI))
    await asyncio.wait({saved, later}, timeout=0.05)
    assert rig.queued == [] and not saved.done() and not later.done()
    held.set_result(("", tracks("X", "Y")))
    await asyncio.gather(slow, saved, later)
    assert rig.queued == ["X", "Y", "B", "C"]


async def test_saved_list_keeps_its_place_in_line(playing):
    rig = playing
    rig.youtube.found = tracks("C")
    # The database answers from its own thread, so the search is over first.
    works = [rig.lists.play(GUILD, "Yaz", ALI), rig.commands.play(GUILD, "c", VELI)]
    await asyncio.gather(*works)
    assert rig.queued == ["B", "C"]


@pytest.mark.parametrize("ending", ["failed", "cancelled"])
async def test_list_that_does_not_come_lets_the_next_one_through(playing, ending):
    rig, held = playing, playing.hold()
    rig.youtube.found = tracks("C")
    slow = asyncio.create_task(rig.lists.play(GUILD, "Bağlı", ALI))
    await until_asked(rig)
    later = asyncio.create_task(rig.commands.play(GUILD, "c", VELI))
    await settle()
    assert rig.queued == [] and not later.done()
    if ending == "failed":
        held.set_result(YouTubeError("network", "x"))
        assert await refused(slow) == TEXTS["network"]
    else:
        slow.cancel()
        await asyncio.wait({slow})
        assert slow.cancelled()
    await later
    assert rig.queued == ["C"]
    told = [(event.data["action"], "error" in event.data) for event in rig.of_kind("command")]
    assert told == [("playlist_play", True), ("play", False)]


# --- Several people at once ---


async def test_changes_at_the_same_time_lose_nothing(rig):
    await rig.fill("Yaz", *"ABCDEF")

    async def import_one(number):
        rig.youtube.lists[f"PL{number}"] = ("", tracks(f"{number}", "Ortak"))
        url = f"https://youtube.com/playlist?list=PL{number}"
        await rig.lists.import_(GUILD, "Yaz", url, ALI)

    await asyncio.gather(
        *(import_one(number) for number in range(1, 9)),
        *(rig.lists.remove(GUILD, "Yaz", 1, VELI) for _ in range(3)),
    )
    titles = await rig.titles("Yaz")
    assert sorted(titles) == sorted([*"DEF", *"12345678", "Ortak"])
    assert await rig.places() == list(range(1, 13))


async def test_list_that_is_deleted_while_youtube_is_asked(rig):
    await rig.fill("Yaz", "A")
    rig.youtube.asked.clear()
    found = rig.youtube.found = asyncio.get_running_loop().create_future()
    adding = asyncio.create_task(rig.lists.add(GUILD, "Yaz", "b", ALI))
    await until_asked(rig)
    await rig.lists.delete(GUILD, "Yaz", VELI)  # nothing keeps the database busy meanwhile
    found.set_result(tracks("B"))
    assert "bir liste yok" in await refused(adding)
    assert await rig.lists.all(GUILD) == [] and await rig.places() == []


async def test_name_that_is_taken_while_youtube_is_asked(rig):
    held = rig.hold()
    linking = asyncio.create_task(rig.lists.link(GUILD, "Yaz", LIST, ALI))
    await until_asked(rig)
    await rig.lists.create(GUILD, "yaz", VELI)
    held.set_result(("", tracks("A")))
    assert "zaten" in await refused(linking)
    (found,) = await rig.lists.all(GUILD)
    assert found.kind == "saved"


async def test_list_that_becomes_a_linked_one_while_youtube_is_asked(rig):
    held = rig.hold("PL2")
    url = "https://youtube.com/playlist?list=PL2"
    importing = asyncio.create_task(rig.lists.import_(GUILD, "Yaz", url, ALI))
    await until_asked(rig)
    rig.youtube.lists["PL1"] = ("", tracks("A"))
    await rig.lists.link(GUILD, "Yaz", LIST, VELI)
    held.set_result(("", tracks("B")))
    assert "bağlı bir liste" in await refused(importing)
    assert await rig.places() == []


# --- The texts ---


def test_texts_are_right_in_discord_and_in_the_panel():
    """No command of Discord is named: the panel has none."""
    texts = [text for text in vars(playlists).values() if isinstance(text, str)]
    texts += [announcer.VOICE_LOST, *playlists._CHANGES.values()]
    assert playlists.EMPTY in texts
    for text in texts:
        assert not re.search(r"`(/|add`)", text), text


# --- The log ---


async def test_every_change_sends_one_event(rig):
    rig.youtube.lists["PL1"] = ("", tracks("A", "B"))
    rig.youtube.found = tracks("C")
    lists = rig.lists
    await lists.create(GUILD, "Yaz", ALI)
    await lists.link(GUILD, "Bağlı", LIST, ALI)
    await lists.import_(GUILD, "yaz", LIST, ALI)
    await lists.add(GUILD, "yaz", "c", VELI)
    await lists.remove(GUILD, "yaz", 1, ALI)
    await lists.delete(GUILD, "yaz", VELI)
    await lists.delete(GUILD, "Bağlı", VELI)
    told = [
        (e.guild_id, e.data["change"], e.data["playlist"], e.data["count"], e.data["user_name"])
        for e in rig.events
    ]
    assert told == [
        (GUILD, "create", "Yaz", 0, "Ali"),
        (GUILD, "link", "Bağlı", 2, "Ali"),
        (GUILD, "import", "Yaz", 2, "Ali"),
        (GUILD, "add", "Yaz", 1, "Veli"),
        (GUILD, "remove", "Yaz", 1, "Ali"),
        (GUILD, "delete", "Yaz", 2, "Veli"),
        (GUILD, "delete", "Bağlı", None, "Veli"),
    ]
    assert {event.kind for event in rig.events} == {"playlist_changed"}
    assert "C" in rig.events[3].message and "Veli" in rig.events[3].message


async def test_refused_change_is_in_the_log(rig):
    text = await refused(rig.lists.remove(GUILD, "yok", 1, ALI))
    (event,) = rig.events
    assert (event.kind, event.data["action"]) == ("command", "playlist_remove")
    assert event.data["error"] == text


async def test_nothing_is_changed_after_stop(rig):
    rig.commands.stop()
    assert "yeniden başlatılıyor" in await refused(rig.lists.create(GUILD, "Yaz", ALI))
    assert await rig.lists.all(GUILD) == []
