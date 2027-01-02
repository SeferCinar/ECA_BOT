"""Playlists, the history and the music folder over the API, with a real database and folder."""

import asyncio
import gc
import json
import os
import threading

import pytest
from aiohttp.test_utils import TestClient, TestServer
from fakes import MemoryStore, Rig, settle, stream_of
from test_commands import FakeYouTube
from test_history import Played
from test_library import library, lock, music, put  # noqa: F401 (fixtures)
from test_web_server import FakeDiscord, healthy

from eca_bot.core import answers as answers_module
from eca_bot.core.commands import Commands
from eca_bot.core.errors import UserError
from eca_bot.core.playlists import Playlists
from eca_bot.core.settings import Settings
from eca_bot.core.texts import UNEXPECTED
from eca_bot.core.tracks import public_key
from eca_bot.model import Priority, Requester, Track
from eca_bot.storage import library as library_module
from eca_bot.storage.db import Database
from eca_bot.storage.history import History
from eca_bot.storage.playlists import PlaylistStore
from eca_bot.web.catalog import LIMIT as CATALOG_LIMIT
from eca_bot.web.catalog import Catalog
from eca_bot.web.interfaces import Guild, Parts
from eca_bot.web.server import make_app
from eca_bot.web.views import track_view
from eca_bot.youtube.client import Card, Section
from eca_bot.youtube.errors import TEXTS, YouTubeError

GUILD = 5
ID = "dQw4w9WgXcQ"
LIST = "https://www.youtube.com/playlist?list=PL1"
ODD = "a/b%2F?#<b>🎵"
SIGNED = "https://x.example/a.mp3?sig=geheim"
AYSE = {"Cf-Access-Authenticated-User-Email": "ayse@example.com"}


ALBUM = Card("album", "MPREb_x", "<b>Albüm</b>", "Album · Biri", "https://t/x", None)


def song_card(name):
    track = Track(f"yt:{name}", name, "Sanatçı", 200, f"https://y/{name}", "https://t/song")
    return Card("song", track.key, track.title, track.artist, track.thumbnail, track)


def tracks(*names):
    return [Track(f"yt:{name}", name, "Sanatçı", 200) for name in names]


class Browsable(FakeYouTube):
    """`home_page` and `cards` are results as well."""

    def __init__(self):
        super().__init__()
        self.home_page = [Section("Senin için", [song_card("A"), ALBUM])]
        self.cards = [song_card("A")]

    async def home(self):
        self.asked.append("home")
        return await self._give(self.home_page)

    async def find(self, query, kind, limit=20):
        self.asked.append((query, kind))
        return await self._give(self.cards)

    async def collection(self, ref, limit=500, priority=Priority.USER):
        self.priority = priority
        return await super().collection(ref, limit)


class Site:
    """The real server over a player with fakes around it."""

    async def start(self, folder, files):
        self.db = await Database.open(folder / "bot.db")
        self.rig = Rig()
        self.youtube = self.rig.player._loads._resolver = Browsable()
        self.settings = Settings(MemoryStore(), self.rig.bus)
        self.commands = Commands(
            self.youtube, self.rig.bus, lambda guild_id: self.rig.player, self.settings, files, None
        )
        self.history = History(self.db)
        self.lists = Playlists(self.commands, PlaylistStore(self.db), self.youtube, files)
        self.discord = FakeDiscord(Guild(GUILD, "Ev", ""), Guild(6, "Diğer", ""))
        self.files = files
        self.folder = folder
        await self.serve()

    fun = dict.fromkeys(("favorites", "blocks", "stats", "recaps", "lyrics", "picks"))

    async def serve(self):
        """Also a restart: the new catalog knows nothing."""
        self.catalog = Catalog(self.history, self.files)
        parts = Parts(
            self.commands,
            self.settings,
            self.discord,
            self.catalog,
            self.youtube,
            healthy(),
            events=None,
            playlists=self.lists,
            history=self.history,
            library=self.files,
            **self.fun,
        )
        self.client = TestClient(TestServer(make_app(parts, self.folder / "none")))
        await self.client.start_server()

    async def end(self):
        await self.client.close()
        await self.commands.close()
        await self.rig.player.detach()
        await self.db.close()

    async def get(self, path, *, guild=GUILD, **params):
        """Status and answer."""
        async with self.client.get(f"/api/guilds/{guild}/{path}", params=params) as answer:
            return answer.status, await answer.json()

    async def post(self, path, *, guild=GUILD, headers=None, **body):
        headers = {"Origin": str(self.client.make_url("/").origin())} | (headers or {})
        path = f"/api/guilds/{guild}/{path}"
        async with self.client.post(path, json=body, headers=headers) as answer:
            return answer.status, await answer.json()

    async def change(self, action, **body):
        """The answer to a change that has to work."""
        status, answer = await self.post(f"playlists/{action}", **body)
        assert status == 200, answer
        return answer

    async def refused(self, action, **body):
        status, answer = await self.post(f"playlists/{action}", **body)
        assert status == 400 and list(answer) == ["error"], answer
        assert answer["error"] != UNEXPECTED
        return answer["error"]

    async def fill(self, name, *songs):
        await self.lists._store.append(GUILD, name, list(songs), 500, create=True)

    async def titles(self, name):
        status, answer = await self.get("playlists/songs", name=name)
        assert status == 200, answer
        return [track["title"] for track in answer["songs"]]

    async def names(self):
        return [found["name"] for found in (await self.get("playlists"))[1]["playlists"]]

    @property
    def told(self):
        """What the log tells of the changes and commands."""
        return [
            (event.data.get("change") or event.data["action"], event.data["user_name"])
            for event in self.rig.events
            if event.kind in ("playlist_changed", "command")
        ]


@pytest.fixture
async def site(tmp_path, library):  # noqa: F811
    site = Site()
    await site.start(tmp_path, library)
    yield site
    await site.end()


# --- Playlists ---


async def test_names_with_special_characters(site):
    assert await site.change("create", name=ODD) == {"name": ODD}
    site.youtube.found = tracks("A")
    assert await site.change("add", name=ODD, text="a") == {"name": ODD, "title": "A"}
    assert await site.get("playlists") == (
        200,
        {"playlists": [{"name": ODD, "kind": "saved", "link": None, "count": 1}]},
    )
    assert await site.get("playlists/songs", name=ODD) == (
        200,
        {
            "name": ODD,
            "kind": "saved",
            "link": None,
            "count": 1,
            "cut": False,
            "songs": [track_view(tracks("A")[0])],
        },
    )
    assert (await site.change("play", name=ODD))["title"] == ODD
    assert await site.change("rename", name=ODD, new_name=f"{ODD}&=") == {"name": f"{ODD}&="}
    assert await site.names() == [f"{ODD}&="]
    assert await site.change("delete", name=f"{ODD}&=") == {"name": f"{ODD}&="}
    assert await site.names() == []


async def test_what_the_panel_changes_is_in_the_log(site):
    site.youtube.lists["PL1"] = ("", tracks("A", "B"))
    site.youtube.found = tracks("C")
    for action, body in (
        ("create", {"name": "Yaz"}),
        ("link", {"name": "Bağlı", "url": LIST}),
        ("import", {"name": "Yaz", "url": LIST}),
        ("add", {"name": "Yaz", "text": "c"}),
        ("move", {"name": "Yaz", "key": "yt:C", "before": "yt:A"}),
        ("remove", {"name": "Yaz", "key": "yt:A"}),
        ("rename", {"name": "Yaz", "new_name": "Kış"}),
        ("play", {"name": "Kış"}),
        ("delete", {"name": "Kış"}),
    ):
        await site.change(action, headers=AYSE, **body)
        assert site.told[-1] == (action if action != "play" else "playlist_play", "ayse")
    assert len(site.told) == 9
    assert {e.data["via"] for e in site.rig.events if "via" in e.data} == {"web"}
    assert site.rig.queued == ["C", "B"]


async def test_answers_to_the_changes(site):
    site.youtube.lists["PL1"] = ("", tracks("A", "B"))
    await site.fill("Yaz", *tracks("B"))
    assert await site.change("import", name="yaz", url=LIST) == {
        "name": "Yaz",
        "count": 1,
        "repeated": 1,
        "cut": False,
    }
    assert await site.change("link", name="Bağlı", url=LIST) == {"name": "Bağlı"}
    assert await site.change("move", name="yaz", key="yt:A", before="yt:B") == {}
    assert await site.change("remove", name="yaz", key="yt:B") == {"name": "Yaz", "title": "B"}
    assert await site.titles("Yaz") == ["A"]


async def test_broken_requests(site):
    await site.fill("Yaz", *tracks("A"))
    for action, body in (
        ("create", {}),
        ("create", {"name": 1}),
        ("link", {"name": "x"}),
        ("add", {"name": "Yaz"}),
        ("add", {"name": "Yaz", "text": None}),
        ("add", {"name": "Yaz", "key": 1}),
        ("add", {"name": "Yeni", "key": "yt:A", "create": 1}),
        ("add", {"name": "Yeni", "key": "yt:A", "create": None}),
        ("remove", {"name": "Yaz", "position": 1}),
        ("move", {"name": "Yaz", "key": "yt:A"}),
        ("move", {"name": "Yaz", "key": "yt:A", "before": 1}),
        ("rename", {"name": "Yaz"}),
        ("play", {"name": None}),
        # Half a character, which cannot be stored.
        ("remove", {"name": "\ud800", "key": "yt:A"}),
        ("remove", {"name": "Yaz", "key": "\ud800"}),
        ("add", {"name": "Yaz", "text": "x" * 2001}),
        ("import", {"name": "Yaz", "url": f"{LIST}{'x' * 2000}"}),
    ):
        assert await site.refused(action, **body), action
    assert (await site.post("playlists/dance", name="Yaz"))[0] == 404
    assert (await site.post("playlists/delete", guild=7, name="Yaz"))[0] == 404
    assert (await site.post("playlists/delete", guild=6, name="Yaz"))[0] == 400
    assert (await site.get("playlists/songs"))[0] == 400
    assert await site.titles("Yaz") == ["A"] and site.youtube.asked == []


async def test_other_pages_change_nothing(site):
    await site.fill("Yaz", *tracks("A"))
    foreign = {"Origin": "https://evil.example"}
    for action in ("delete", "play", "add"):
        body = {"name": "Yaz", "text": "x"}
        assert (await site.post(f"playlists/{action}", headers=foreign, **body))[0] == 403
    assert await site.titles("Yaz") == ["A"] and site.rig.queued == []


async def test_song_with_a_query_in_its_address(site):
    """Its key in the panel is not the stored one, and nobody remembers it after a restart."""
    first, second = (Track(f"url:{SIGNED}{n}", f"Link {n}", url=f"{SIGNED}{n}") for n in "12")
    await site.fill("Yaz", first, *tracks("A"), second)
    await site.client.close()
    await site.serve()
    keys = [public_key(track.key) for track in (first, second)]
    assert all(key.startswith("url#") for key in keys)

    await site.change("move", name="Yaz", key=keys[1], before=keys[0])
    await site.change("move", name="Yaz", key="yt:A", before=keys[1])
    assert await site.titles("Yaz") == ["A", "Link 2", "Link 1"]
    assert (await site.change("remove", name="Yaz", key=keys[1]))["title"] == "Link 2"

    # From another list, as the panel was shown it.
    await site.change("create", name="Kış")
    assert (await site.change("add", name="Kış", key=keys[0]))["title"] == "Link 1"
    _, (stored,) = await site.lists.tracks(GUILD, "Kış")
    assert stored == first
    _, answer = await site.get("playlists/songs", name="Kış")
    assert answer["songs"][0]["key"] == keys[0]
    told = json.dumps([answer, [(e.message, str(e.data)) for e in site.rig.events]])
    assert "geheim" not in told


async def test_add_by_key(site, music):  # noqa: F811
    put(music, "Sarki.mp3")
    put(music.parent, "eca.mp3")
    await site.fill("Yaz", *tracks("A"))
    new = Track("yt:B", "Yeni", "Biri", 100, "https://y/B")
    site.catalog.remember([new])
    assert await site.change("add", name="yaz", key="yt:B") == {"name": "Yaz", "title": "Yeni"}
    assert (await site.change("add", name="yaz", key="file:Sarki.mp3"))["title"] == (
        "Gülpembe: canlı"
    )
    assert "zaten listede" in await site.refused("add", name="Yaz", key="yt:B")
    outside = str(music.parent / "eca.mp3")
    for key in ("file:../eca.mp3", "file:..\\eca.mp3", f"file:{outside}", "file:yok.mp3"):
        assert "kütüphanede yok" in await site.refused("add", name="Yaz", key=key)
    assert "tanımıyor" in await site.refused("add", name="Yaz", key="yt:kısa")
    local = Track("url:http://127.0.0.1/x", "Yerel", url="http://127.0.0.1/x")
    site.catalog.remember([local])
    assert "açılamaz" in await site.refused("add", name="Yaz", key=local.key)
    assert await site.titles("Yaz") == ["A", "Yeni", "Gülpembe: canlı"]
    assert site.youtube.asked == site.youtube.calls == []
    assert site.told[-1] == ("playlist_add", "Panel")


async def test_add_to_a_new_list(site):
    new = Track("yt:B", "Yeni", "Biri", 100, "https://y/B")
    site.catalog.remember([new])
    assert "bir liste yok" in await site.refused("add", name=ODD, key="yt:B", create=False)
    assert await site.change("add", name=ODD, key="yt:B", create=True) == {
        "name": ODD,
        "title": "Yeni",
    }
    taken = await site.refused("create", name=ODD)
    assert await site.refused("add", name=ODD, key="yt:B", create=True) == taken
    assert "tanımıyor" in await site.refused("add", name="Yaz", key="yt:kısa", create=True)
    assert await site.names() == [ODD] and await site.titles(ODD) == ["Yeni"]


async def test_new_list_for_a_song_without_details(site):
    full = Track(f"yt:{ID}", "Başlık", "Sanatçı", 200, f"https://www.youtube.com/watch?v={ID}")
    site.youtube.results[full.key] = YouTubeError("unavailable", "gone")
    assert await site.refused("add", name="Yaz", key=full.key, create=True)
    assert await site.names() == []
    site.youtube.results[full.key] = stream_of(full)
    assert await site.change("add", name="Yaz", key=full.key, create=True) == {
        "name": "Yaz",
        "title": "Başlık",
    }
    assert await site.titles("Yaz") == ["Başlık"]


@pytest.mark.parametrize("known", [False, True])
async def test_song_without_details_is_looked_up_before_it_is_added(site, known):
    address = f"https://www.youtube.com/watch?v={ID}"
    if known:  # it is in the queue, and nothing was found out about it yet
        site.catalog.remember([Track(f"yt:{ID}", address, url=address)])
    full = Track(f"yt:{ID}", "Başlık", "Sanatçı", 200, address)
    site.youtube.results[full.key] = stream_of(full)
    await site.change("create", name="Yaz")
    assert (await site.change("add", name="Yaz", key=full.key))["title"] == "Başlık"
    assert await site.titles("Yaz") == ["Başlık"]


async def test_songs_of_a_list_can_be_queued(site):
    signed = Track(f"url:{SIGNED}", "Link", url=SIGNED)
    await site.fill("Yaz", *tracks("A"), signed)
    _, answer = await site.get("playlists/songs", name="yaz")
    for track in answer["songs"]:
        assert (await site.post("queue", key=track["key"]))[0] == 200
    assert [item.track for item in site.rig.player.queue.items] == [*tracks("A"), signed]


async def test_linked_list(site):
    site.youtube.lists["PL1"] = ("", tracks(*map(str, range(501))))
    await site.change("link", name="Bağlı", url=LIST)
    site.youtube.asked.clear()
    assert (await site.get("playlists"))[1]["playlists"] == [
        {"name": "Bağlı", "kind": "linked", "link": LIST, "count": None}
    ]
    assert site.youtube.asked == []

    _, answer = await site.get("playlists/songs", name="Bağlı")
    assert (answer["link"], answer["cut"], len(answer["songs"])) == (LIST, True, 500)
    site.youtube.found = tracks("X")
    for action, body in (
        ("add", {"text": "x"}),
        ("add", {"key": "yt:0"}),
        ("remove", {"key": "yt:0"}),
        ("move", {"key": "yt:0", "before": None}),
    ):
        assert "bağlı bir liste" in await site.refused(action, name="Bağlı", **body)
    assert len(site.youtube.asked) == 1

    assert await site.change("rename", name="Bağlı", new_name="Yeni") == {"name": "Yeni"}
    assert (await site.change("play", name="Yeni"))["cut"] is True
    site.youtube.lists["PL1"] = YouTubeError("network", "x")
    assert await site.get("playlists/songs", name="Yeni") == (400, {"error": TEXTS["network"]})
    assert site.told[-1] == ("playlist_show", "Panel")
    await site.change("delete", name="Yeni")


async def test_song_of_a_linked_list_can_be_queued(site):
    """The bot stores none of them, so only what the panel was shown leads back to them."""
    site.youtube.lists["PL1"] = ("", tracks("A", "B"))
    await site.change("link", name="Bağlı", url=LIST)
    assert (await site.post("queue", key="yt:B"))[0] == 400
    _, answer = await site.get("playlists/songs", name="Bağlı")
    assert (await site.post("queue", key=answer["songs"][1]["key"]))[0] == 200
    assert [item.track for item in site.rig.player.queue.items] == tracks("B")


async def test_play_from_the_panel(site, music):  # noqa: F811
    file = put(music, "Sarki.mp3")
    gone = Track("file:Eski.mp3", "Eski", source="file")
    here = Track(f"file:{file.name}", "Sarki", source="file")
    await site.fill("Yaz", *tracks("A", "B"), gone, here)

    async def come(guild_id):
        """Into the only channel with people, as PanelDiscord does."""
        assert guild_id == GUILD
        if site.rig.player.output is None:
            await site.rig.player.attach(site.rig.output)
        return True

    site.discord.come = come
    assert await site.change("play", name="yaz", headers=AYSE) == {
        "count": 3,
        "title": "Yaz",
        "position": 0,
        "connected": True,
        "paused": False,
        "missing": 1,
        "cut": False,
    }
    await settle()
    assert site.rig.title == "A" and site.rig.queued == ["B", "Sarki"]
    assert site.rig.player.current.requester == Requester(0, "ayse")

    async def refuse(guild_id):
        raise UserError("🔒 Oraya giremiyorum!")

    site.discord.come = refuse
    answer = await site.change("play", name="Yaz")
    assert answer["voice_error"] == "🔒 Oraya giremiyorum!" and answer["position"] == 3
    await site.change("create", name="Boş")
    assert "boş" in await site.refused("play", name="Boş")


# --- The history ---


async def test_history_page(site):
    played = Played(site.db)
    for number in range(23):
        await played.add(f"Şarkı {number}", artist="Sanatçı")
    await played.add("Şarkı 5", by="Veli", artist="Sanatçı")

    async def titles(**params):
        status, answer = await site.get("history", **params)
        assert status == 200, answer
        shown = [heard["track"]["title"] for heard in answer["songs"]]
        return answer["page"], answer["pages"], shown

    for number in range(3):
        songs, pages = await site.history.page(GUILD, "", number)
        assert await titles(page=number + 1) == (
            number + 1,
            pages,
            [heard.track.title for heard in songs],
        )
    assert await titles() == await titles(page=1)
    assert await titles(page=99) == await titles(page=3)
    assert await titles(q=" SARKI 22 ") == (1, 1, ["Şarkı 22"])
    assert await titles(q="yok") == (1, 1, [])
    assert (await site.get("history", guild=6))[1]["songs"] == []
    for wrong in ({"page": "0"}, {"page": "x"}, {"page": "9" * 19}, {"q": "x" * 201}):
        assert (await site.get("history", **wrong))[0] == 400, wrong

    first = (await site.get("history"))[1]["songs"][0]
    assert (first["requester"], first["times"]) == ("Veli", 2)
    assert first["ended_at"] == played.now
    assert (await site.post("queue", key=first["track"]["key"]))[0] == 200
    assert site.rig.queued == ["Şarkı 5"]


async def test_history_hides_secrets(site):
    signed, played = Track(f"url:{SIGNED}", SIGNED, url=SIGNED, thumbnail=SIGNED), Played(site.db)
    await played.add("A")
    await site.fill("Yaz", signed)  # stores it
    await site.db.run(lambda con: con.execute("UPDATE plays SET track_key = ?", (signed.key,)))
    _, answer = await site.get("history")
    assert "geheim" not in json.dumps(answer)
    assert (await site.post("queue", key=answer["songs"][0]["track"]["key"]))[0] == 200
    assert site.rig.player.queue.items[0].track == signed


# --- The music folder ---


async def test_music_folder(site, music):  # noqa: F811
    assert await site.get("library") == (200, {"names": []})
    for name in ("Şarkı b.mp3", "ab.ogg", "Zil.wav", "not.txt"):
        put(music, name)
    assert (await site.get("library"))[1]["names"] == ["ab.ogg", "Şarkı b.mp3", "Zil.wav"]
    assert (await site.get("library", q="SARKI"))[1]["names"] == ["Şarkı b.mp3"]
    assert (await site.post("queue", key="file:Şarkı b.mp3"))[0] == 200


async def test_unreadable_music_folder(site, lock):  # noqa: F811
    lock()
    assert await site.get("library") == (400, {"error": TEXTS["file_unreadable"]})


async def test_lists_and_names_cost_little(site, music, monkeypatch):  # noqa: F811
    """No file is opened, and the folder is not read by the event loop."""
    for number in range(300):
        put(music, f"{number:03}.mp3")
    site.youtube.lists["PL1"] = ("", tracks("A"))
    await site.change("link", name="Bağlı", url=LIST)
    await site.fill("Yaz", Track("file:001.mp3", "Bir", source="file"))
    site.youtube.asked.clear()
    threads, listdir = [], os.listdir

    def look(path):
        threads.append(threading.current_thread())
        return listdir(path)

    def probe(file):
        raise AssertionError(f"{file} was opened")

    monkeypatch.setattr(os, "listdir", look)
    monkeypatch.setattr(library_module, "_probe", probe)
    assert len((await site.get("library"))[1]["names"]) == 300
    assert len(threads) == 1 and threads[0] is not threading.main_thread()
    assert len((await site.get("playlists"))[1]["playlists"]) == 2
    assert await site.titles("Yaz") == ["Bir"]
    assert site.youtube.asked == site.youtube.calls == [] and len(threads) == 1


async def test_two_panels_move_songs_at_once(site):
    await site.fill("Yaz", *tracks(*map(str, range(50))))
    await asyncio.gather(
        *(
            site.change("move", name="Yaz", key=f"yt:{number}", before=f"yt:{49 - number}")
            for number in range(20)
        )
    )
    assert sorted(await site.titles("Yaz"), key=int) == [str(number) for number in range(50)]


# --- YouTube Music ---


@pytest.fixture
def clock(monkeypatch):
    """The time as the kept answers see it."""

    class Clock:
        now = 1000.0

        def monotonic(self):
            return self.now

    clock = Clock()
    monkeypatch.setattr(answers_module, "time", clock)
    return clock


async def search(site, q, **params):
    status, answer = await site.get("explore/search", q=q, **params)
    assert status == 200, answer
    return [card["title"] for card in answer["cards"]]


async def test_home_page_for_the_panel(site):
    track = song_card("A").track
    assert await site.get("explore/home") == (
        200,
        {
            "sections": [
                {
                    "title": "Senin için",
                    "cards": [
                        {
                            "kind": "song",
                            "ref": "yt:A",
                            "title": "A",
                            "subtitle": "Sanatçı",
                            "thumbnail": "https://t/song",
                            "track": track_view(track),
                        },
                        {
                            "kind": "album",
                            "ref": "MPREb_x",
                            "title": "<b>Albüm</b>",
                            "subtitle": "Album · Biri",
                            "thumbnail": "https://t/x",
                            "track": None,
                        },
                    ],
                }
            ]
        },
    )
    assert (await site.get("explore/home", guild=7))[0] == 404


@pytest.mark.parametrize("address", ["http://t/x", "javascript:alert(1)", "//t/x", "https://a b"])
async def test_thumbnails_are_https(site, address):
    track = Track("yt:A", "A", thumbnail=address)
    site.youtube.cards = [
        Card("song", track.key, "A", "", address, track),
        Card("album", "MPREb_x", "B", "", address, None),
    ]
    _, answer = await site.get("explore/search", q="a")
    song, album = answer["cards"]
    assert song["thumbnail"] == song["track"]["thumbnail"] == album["thumbnail"] == ""


async def test_home_is_asked_once_an_hour(site, clock):
    first = await site.get("explore/home")
    clock.now += 3599
    assert await site.get("explore/home", guild=6) == first
    assert site.youtube.asked == ["home"]
    clock.now += 1
    site.youtube.home_page = [Section("Yeni", [ALBUM])]
    assert (await site.get("explore/home"))[1]["sections"][0]["title"] == "Yeni"
    assert site.youtube.asked == ["home"] * 2


async def test_search_is_kept_ten_minutes(site, clock):
    assert await search(site, " Gül  Pembe\u200b ") == ["A"]
    clock.now += 599
    site.youtube.cards = [song_card("B")]
    # The same for whoever types it.
    assert await search(site, "GUL PEMBE", kind="songs") == ["A"]
    assert site.youtube.asked == [("Gül Pembe", "songs")]
    assert await search(site, "gül pembe", kind="albums") == ["B"]
    clock.now += 1
    assert await search(site, "gül pembe") == ["B"]
    assert site.youtube.asked[1:] == [("gül pembe", "albums"), ("gül pembe", "songs")]


async def test_only_the_last_searches_are_kept(site, clock):
    for number in range(51):
        await search(site, f"q{number}")
    await search(site, "q1")
    assert len(site.youtube.asked) == 51
    await search(site, "q0")
    assert len(site.youtube.asked) == 52


@pytest.mark.parametrize("path", ["explore/home", "explore/search"])
async def test_failure_is_not_kept(site, path):
    good = site.youtube.home_page, site.youtube.cards
    site.youtube.home_page = site.youtube.cards = YouTubeError("network", "x")
    assert await site.get(path, q="a") == (400, {"error": TEXTS["network"]})
    assert site.told == [(path.replace("/", "_"), "Panel")]
    site.youtube.home_page, site.youtube.cards = good
    assert (await site.get(path, q="a"))[0] == 200
    assert len(site.youtube.asked) == 2


@pytest.mark.parametrize("outcome", ["answer", "failure"])
async def test_same_question_at_the_same_time(site, outcome):
    site.youtube.cards = asyncio.get_running_loop().create_future()
    asking = [asyncio.create_task(site.get("explore/search", q=q)) for q in ("Gül", "gul", "GÜL")]
    async with asyncio.timeout(5):
        while not site.youtube.asked:
            await asyncio.sleep(0.001)
    await asyncio.sleep(0.05)  # for the others
    site.youtube.cards.set_result(
        [song_card("A")] if outcome == "answer" else YouTubeError("timeout", "x")
    )
    answers = await asyncio.gather(*asking)
    assert len(site.youtube.asked) == 1
    assert [status for status, _ in answers] == [200 if outcome == "answer" else 400] * 3
    assert answers[0] == answers[1] == answers[2]


@pytest.mark.parametrize("outcome", ["answer", "failure"])
async def test_question_survives_whoever_asked_it(caplog, outcome):
    answers, asked = answers_module.Answers(60, 5), []
    ready = asyncio.get_running_loop().create_future()

    async def ask():
        asked.append(1)
        return await ready

    first = asyncio.create_task(answers.get("q", ask))
    await settle()
    first.cancel()
    await settle()
    assert first.cancelled()
    if outcome == "failure":  # nobody is left to hear of it
        ready.set_exception(YouTubeError("other", "x"))
        await settle()
        del first
        gc.collect()
        assert "never retrieved" not in caplog.text
        return
    second = asyncio.create_task(answers.get("q", ask))
    await settle()
    ready.set_result("found")
    assert await second == "found" == await answers.get("q", ask)
    assert asked == [1]


async def test_answers_that_are_over_take_no_memory(clock):
    answers = answers_module.Answers(60, 50)

    async def ask():
        return "found"

    for number in range(5):
        await answers.get(number, ask)
    clock.now += 60
    await answers.get("new", ask)
    assert len(answers._kept) == 1


async def test_song_from_a_search_can_be_queued(site):
    _, answer = await site.get("explore/search", q="a")
    key = answer["cards"][0]["track"]["key"]
    assert (await site.post("queue", key=key))[0] == 200
    assert site.rig.player.queue.items[0].track == song_card("A").track
    # Also if the catalog has forgotten it since, but the answer is still kept.
    await site.get("explore/home")
    for path in ("explore/search", "explore/home"):
        site.catalog.remember(tracks(*map(str, range(CATALOG_LIMIT))))
        assert (await site.post("queue", key=key))[0] == 400
        await site.get(path, q="a")
        assert (await site.post("queue", key=key))[0] == 200
        assert site.rig.player.queue.items[-1].track == song_card("A").track
    assert site.youtube.asked == [("a", "songs"), "home"]


async def test_broken_questions(site):
    for path, params in (
        ("search", {}),
        ("search", {"q": " \u200b "}),
        ("search", {"q": "x" * 201}),
        ("search", {"q": "x", "kind": "artists"}),
        ("search", {"q": "x", "kind": ""}),
        ("collection", {}),
        ("collection", {"ref": "VL"}),
        ("collection", {"ref": "PL1&x=2"}),
        ("collection", {"ref": "../PL1"}),
        ("collection", {"ref": "https://www.youtube.com/playlist?list=PL1"}),
        ("collection", {"ref": "PL1\n"}),
        ("collection", {"ref": "PLş"}),
        ("collection", {"ref": "P" * 101}),
    ):
        status, answer = await site.get(f"explore/{path}", **params)
        assert status == 400 and answer["error"] != UNEXPECTED, params
    for path in ("search", "collection"):
        assert (await site.get(f"explore/{path}", guild=7, q="x", ref="PL1"))[0] == 404
    assert site.youtube.asked == [] and site.told == []


async def test_songs_of_a_collection(site):
    site.youtube.lists["MPREb_x"] = ("<b>Albüm</b>", tracks("A", "B"))
    status, answer = await site.get("explore/collection", ref="MPREb_x")
    assert (status, answer) == (
        200,
        {
            "ref": "MPREb_x",
            "title": "<b>Albüm</b>",
            "link": "https://music.youtube.com/browse/MPREb_x",
            "cut": False,
            "songs": [track_view(track) for track in tracks("A", "B")],
        },
    )
    assert site.youtube.priority is Priority.BROWSE
    assert (await site.post("queue", key="yt:B"))[0] == 200
    assert site.rig.queued == ["B"]
    # The link is one for everything that takes links.
    await site.change("import", name="Yaz", url=answer["link"])
    assert await site.titles("Yaz") == ["A", "B"]

    site.youtube.lists["PL1"] = ("", tracks(*map(str, range(501))))
    _, answer = await site.get("explore/collection", ref="VLPL1")
    assert (answer["ref"], answer["link"], answer["cut"]) == ("PL1", LIST, True)
    assert len(answer["songs"]) == 500
    site.youtube.lists["PL1"] = YouTubeError("unavailable", "x")
    expected = (400, {"error": TEXTS["unavailable"]})
    assert await site.get("explore/collection", ref="PL1") == expected
    assert site.told[-1] == ("explore_collection", "Panel")
