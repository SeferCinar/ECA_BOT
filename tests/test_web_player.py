import asyncio
import json

import pytest
from aiohttp.test_utils import TestClient, TestServer
from fakes import FakeLibrary, MemoryStore, Rig, settle, song, stream_of
from test_commands import FakeYouTube
from test_library import library, music, put  # noqa: F401 (fixtures)
from test_web_server import FakeDiscord, healthy

from eca_bot.core.commands import ACTIONS, Commands
from eca_bot.core.errors import UserError
from eca_bot.core.settings import Settings
from eca_bot.core.texts import UNEXPECTED
from eca_bot.model import QueueItem, Requester, Track
from eca_bot.player.interfaces import State
from eca_bot.storage.db import Database
from eca_bot.storage.history import History
from eca_bot.storage.recorder import upsert_track
from eca_bot.web import catalog as catalog_module
from eca_bot.web.api_player import FIELDS
from eca_bot.web.catalog import Catalog
from eca_bot.web.interfaces import Guild, Parts
from eca_bot.web.server import make_app
from eca_bot.web.views import item_view, player_view, track_view

GUILD = 5
ID = "dQw4w9WgXcQ"
SIGNED = "https://x.example/a.mp3?sig=geheim"
SIGNED_PATH = "https://x.example/hls/signature/geheim/a.m3u8"


class Panel:
    """The real server over a player with fakes around it, a database and a music folder."""

    def __init__(self, rig, store, catalog, db, client):
        self.rig, self.store, self.catalog, self.db, self.client = rig, store, catalog, db, client

    async def post(self, path, body=None, *, guild=GUILD, **headers):
        """Status and answer."""
        headers["Origin"] = str(self.client.make_url("/").origin())
        options = {} if body is None else {"json": body}
        path = f"/api/guilds/{guild}/{path}"
        async with self.client.post(path, headers=headers, **options) as answer:
            return answer.status, await answer.json()

    async def store_track(self, track):
        await self.db.run(lambda con: upsert_track(con, track))

    @property
    def commands(self):
        return [event.data for event in self.rig.of_kind("command")]


@pytest.fixture
async def panel(tmp_path, library):  # noqa: F811
    rig, store = Rig(), MemoryStore()
    rig.youtube = rig.player._loads._resolver = FakeYouTube()
    settings, files = Settings(store, rig.bus), FakeLibrary()
    commands = Commands(rig.youtube, rig.bus, lambda guild_id: rig.player, settings, files, None)
    commands.player(GUILD)
    db = await Database.open(tmp_path / "bot.db")
    catalog = Catalog(History(db), library)
    discord = FakeDiscord(Guild(GUILD, "Ev", ""))
    parts = Parts(
        commands,
        settings,
        discord,
        catalog,
        rig.youtube,
        healthy(),
        events=None,
        playlists=None,
        history=None,
        library=None,
        favorites=None,
        blocks=None,
        stats=None,
        recaps=None,
        lyrics=None,
        picks=None,
    )
    async with TestClient(TestServer(make_app(parts, tmp_path / "none"))) as client:
        yield Panel(rig, store, catalog, db, client)
    await commands.close()
    await rig.player.detach()
    await db.close()


@pytest.fixture
async def playing(panel):
    """A is playing, B and C wait."""
    await panel.rig.play(song("A"), song("B"), song("C"))
    panel.rig.events.clear()
    return panel


# --- Actions ---


async def test_action_table(playing):
    volume = playing.rig.player.volume
    status, answer = await playing.post("do/dance")
    assert status == 404 and list(answer) == ["error"]
    for body in ({"level": "50"}, {"level": True}, {"level": None}, {}, {"level": 101}):
        status, answer = await playing.post("do/volume", body)
        assert status == 400 and list(answer) == ["error"], body
    assert playing.rig.player.volume == volume and playing.store.writes == []

    assert await playing.post("do/volume", {"level": 30}) == (200, {})
    assert playing.rig.player.volume == 30
    assert playing.store.saved == {GUILD: {"volume": 30}}
    assert (await playing.post("do/volume", {"level": 30}, guild=6))[0] == 404


async def test_every_action_can_be_used(playing):
    assert FIELDS.keys() == ACTIONS.keys()
    player, (b, c) = playing.rig.player, playing.rig.player.queue.items
    for action, body in {
        "pause": None,
        "resume": None,
        "seek": {"to": "+15"},
        "crossfade": {"seconds": 3},
        "normalize": {"on": False},
        "autoplay": {"on": True},
        "loop": {"mode": "queue"},
        "filter": {"name": "nightcore"},
        "move": {"item_id": c.id, "before": b.id},
        "remove": {"item_id": b.id},
        "skip": None,
    }.items():
        assert await playing.post(f"do/{action}", body) == (200, {}), action
    await settle()
    assert (player.crossfade, player.normalize, player.autoplay) == (3, False, True)
    assert (player.queue.loop, player.filter) == ("queue", "nightcore")
    assert (playing.rig.title, playing.rig.queued) == ("C", ["A"])
    assert {(data["via"], data["user_name"]) for data in playing.commands} == {("web", "Panel")}

    for action, body in (("filter", {"name": None}), ("loop", {"mode": "off"}), ("previous", {})):
        assert (await playing.post(f"do/{action}", body))[0] == 200, action
    assert (player.filter, player.queue.loop) == (None, "off")
    status, answer = await playing.post("do/shuffle")
    assert status == 400 and "en az 2" in answer["error"]
    for action in ("clear", "stop"):
        assert (await playing.post(f"do/{action}"))[0] == 200, action
    assert player.state is State.IDLE and playing.rig.queued == []


async def test_fields_that_may_be_empty_have_to_be_there(playing):
    c = playing.rig.player.queue.items[1]
    for action, body in (
        ("move", {"item_id": c.id}),
        ("move", {"item_id": c.id, "before": 1}),
        ("move", {"item_id": None, "before": None}),
        ("filter", {}),
        ("autoplay", {"on": None}),
        ("remove", {"position": 1}),
    ):
        assert (await playing.post(f"do/{action}", body))[0] == 400, (action, body)
    assert playing.rig.queued == ["B", "C"]
    assert await playing.post("do/move", {"item_id": c.id, "before": None}) == (200, {})


# --- Adding ---


async def test_play(playing):
    playing.rig.youtube.found = [Track("yt:X", "Bulunan", "Sanatçı", 200)]
    assert await playing.post("play", {"text": "bir şarkı"}) == (
        200,
        {"count": 1, "title": "Bulunan", "position": 3, "connected": True, "paused": False},
    )
    playing.rig.youtube.lists["PLabc"] = ("Listem", [Track("yt:Y", "Y"), Track("yt:Z", "Z")])
    playing.rig.player.pause()
    assert await playing.post("play", {"text": "youtube.com/playlist?list=PLabc"}) == (
        200,
        {"count": 2, "title": "Listem", "position": 4, "connected": True, "paused": True},
    )
    assert (await playing.post("play", {"text": " "}))[0] == 400
    assert (await playing.post("play", {"text": "x" * 2000}))[0] == 200
    asked = len(playing.rig.youtube.asked)
    status, answer = await playing.post("play", {"text": "x" * 2001})
    assert status == 400 and "2000" in answer["error"]
    assert len(playing.rig.youtube.asked) == asked
    assert (await playing.post("play", {}))[0] == 400


async def test_song_waits_while_the_bot_is_in_no_channel(panel):
    panel.rig.youtube.found = [Track("yt:X", "Bulunan")]
    _, answer = await panel.post("play", {"text": "x"})
    assert (answer["connected"], answer["position"]) == (False, 1)


@pytest.mark.parametrize(
    "key",
    [
        "url:http://127.0.0.1/x",
        "url:https://example.com/a.mp3",
        "file:../bot.db",
        "file:yok.mp3",
        "yt:kısa",
        f"yt:{ID}/../x",
        f"yt:{ID}?x",
        f" yt:{ID}",
        ID,
        "",
        "yt:",
        "\ud800",
    ],
)
async def test_invented_address_is_refused(panel, key):
    status, answer = await panel.post("queue", {"key": key})
    assert status == 400 and answer["error"] != UNEXPECTED
    assert panel.rig.player.queue.items == []
    assert panel.rig.youtube.calls == panel.rig.youtube.asked == []
    (command,) = panel.commands
    assert (command["action"], command["error"]) == ("add_track", answer["error"])


async def test_known_song_is_queued(panel, music):  # noqa: F811
    link = Track("url:https://example.com/a", "Link", duration=90, url="https://example.com/a")
    await panel.store_track(link)
    put(music, "Sarki.mp3")
    status, answer = await panel.post("queue", {"key": link.key})
    assert (status, answer["title"], answer["position"]) == (200, "Link", 1)
    email = {"Cf-Access-Authenticated-User-Email": "ayse@example.com"}
    assert (await panel.post("queue", {"key": "file:Sarki.mp3"}, **email))[0] == 200

    first, second = panel.rig.player.queue.items
    assert first.track == link and first.requester == Requester(0, "Panel")
    assert (second.track.title, second.track.duration) == ("Gülpembe: canlı", 201)
    assert second.requester == Requester(0, "ayse")
    assert [(data["action"], data["via"]) for data in panel.commands] == [("add_track", "web")] * 2


async def test_unknown_video_is_played_as_a_link(panel):
    assert (await panel.post("queue", {"key": f"yt:{ID}"}))[0] == 200
    (item,) = panel.rig.player.queue.items
    assert item.track.url == f"https://www.youtube.com/watch?v={ID}"
    assert item.track.title == item.track.url  # so the worker fills in the real one

    known = Track(f"yt:{ID}", "Bilinen", url="https://youtu.be/x")
    panel.catalog.remember([known])
    await panel.post("queue", {"key": f"yt:{ID}"})
    assert panel.rig.player.queue.items[-1].track is known


@pytest.mark.parametrize("known", [False, True])
async def test_waiting_video_without_details_is_looked_up(playing, known):
    link, key = f"https://www.youtube.com/watch?v={ID}", f"yt:{ID}"
    if known:
        await playing.store_track(Track(key, link, url=link))
    full = Track(key, "Başlık", "Sanatçı", 200, link)
    playing.rig.youtube.results[key] = stream_of(full)
    assert (await playing.post("queue", {"key": key}))[0] == 200
    await settle()
    assert playing.rig.player.queue.items[-1].track == full


async def test_songs_are_queued_in_the_order_of_the_requests(panel, monkeypatch):
    """However long it takes to find each of them."""
    slow, quick = Track("file:Yavas.mp3", "Yavaş", source="file"), Track(f"yt:{ID}", "Hızlı")
    asked, go = asyncio.Event(), asyncio.Event()

    async def find(key):
        if key == quick.key:
            return quick
        asked.set()
        await go.wait()
        return slow

    monkeypatch.setattr(panel.catalog, "find", find)
    first = asyncio.create_task(panel.post("queue", {"key": slow.key}))
    await asyncio.wait_for(asked.wait(), 5)
    second = asyncio.create_task(panel.post("queue", {"key": quick.key}))
    await asyncio.sleep(0.05)
    assert not second.done() and panel.rig.queued == []
    go.set()
    assert [status for status, _ in await asyncio.gather(first, second)] == [200, 200]
    assert panel.rig.queued == ["Yavaş", "Hızlı"]


@pytest.mark.parametrize(
    "address", ["http://127.0.0.1/x", "http://192.168.1.1/x", "http://[x", "file:///etc/passwd", ""]
)
async def test_stored_local_address_is_refused(panel, address):
    """The import from v1 takes over addresses that nobody checked."""
    track = Track(f"url:{address}", "Yerel", url=address)
    await panel.store_track(track)
    for _ in range(2):  # from the database, then from memory
        status, answer = await panel.post("queue", {"key": track_view(track)["key"]})
        assert status == 400 and "Bu adres açılamaz" in answer["error"]
        panel.catalog.remember([track])
    assert panel.rig.player.queue.items == []


async def test_song_with_a_signed_address_is_found_again(panel):
    """Its key in the panel is another one, which has to lead back to it."""
    shown, stored = (Track(f"url:{SIGNED}{n}", f"Başlık {n}", url=f"{SIGNED}{n}") for n in "12")
    keys = [track_view(track)["key"] for track in (shown, stored)]
    for key in keys:
        assert (await panel.post("queue", {"key": key}))[0] == 400
    panel.catalog.remember([shown])
    await panel.store_track(stored)
    for key in keys:
        assert (await panel.post("queue", {"key": key}))[0] == 200
    assert [item.track for item in panel.rig.player.queue.items] == [shown, stored]


async def test_catalog_forgets_the_oldest(panel, monkeypatch):
    monkeypatch.setattr(catalog_module, "LIMIT", 2)
    a, b, c = (Track(f"yt:{name}", name) for name in "abc")
    panel.catalog.remember([a, b])
    panel.catalog.remember([a, c])
    assert [await panel.catalog.find(track.key) for track in (a, c)] == [a, c]
    with pytest.raises(UserError):
        await panel.catalog.find(b.key)


async def test_file_that_is_gone_is_not_queued(panel):
    gone = Track("file:Eski.mp3", "Eski", source="file")
    await panel.store_track(gone)
    status, answer = await panel.post("queue", {"key": gone.key})
    assert status == 400 and "kütüphanede yok" in answer["error"]


# --- Saving ---


async def test_save_from_the_queue(playing):
    a, (b, _) = playing.rig.player.current, playing.rig.player.queue.items
    for item in (a, b):
        assert await playing.post("save", {"item_id": item.id}) == (200, {})
    await settle()
    assert [event.op for event in playing.rig.of_kind("track_saved")] == [a.id, b.id]
    assert [data["action"] for data in playing.commands] == ["save", "save"]

    status, answer = await playing.post("save", {"item_id": "yok"})
    assert status == 400 and "kuyrukta değil" in answer["error"]
    assert (await playing.post("save", {"item_id": 1}))[0] == 400


# --- Views ---


@pytest.mark.parametrize(
    ("address", "title"),
    [(SIGNED, "x.example/a.mp3"), (SIGNED_PATH, "x.example/hls/signature/.../a.m3u8")],
)
async def test_views_hide_signed_addresses(panel, address, title):
    track = Track(f"url:{address}", address, url=address, thumbnail=address, duration=200)
    item = QueueItem(track, Requester(1, "Ali"), stream=stream_of(track))
    await panel.rig.play(item)
    views = [track_view(track), item_view(item), player_view(panel.rig.player)]
    _, answer = await panel.post("play", {"text": address})
    told = json.dumps([*views, answer])
    assert "geheim" not in told and "https://audio/" not in told
    assert views[0]["title"] == answer["title"] == title
    assert views[0]["link"] == views[0]["thumbnail"] == ""


@pytest.mark.parametrize(
    ("key", "thumbnail", "shown"),
    [
        (f"yt:{ID}", "", f"https://i.ytimg.com/vi/{ID}/mqdefault.jpg"),  # as those from v1
        (f"yt:{ID}", "https://i/1", "https://i/1"),
        (f"yt:{ID}", "javascript:alert(1)", f"https://i.ytimg.com/vi/{ID}/mqdefault.jpg"),
        ("yt:../../x?y=1", "", ""),
        (f"file:{ID}", "", ""),
        (f"url:{ID}", "", ""),
    ],
)
def test_song_of_youtube_without_a_cover_gets_that_of_its_video(key, thumbnail, shown):
    assert track_view(Track(key, "A", thumbnail=thumbnail))["thumbnail"] == shown


def test_track_view():
    track = Track(
        f"yt:{ID}", " Şarkı ", "Sanatçı", 200, f"https://youtu.be/{ID}?t=5", "https://i/1?s=2"
    )
    assert track_view(track) == {
        "key": f"yt:{ID}",
        "title": "Şarkı",
        "artist": "Sanatçı",
        "duration": 200,
        "thumbnail": "https://i/1?s=2",
        "link": f"https://youtu.be/{ID}?t=5",
        "source": "youtube",
    }
    plain = Track("url:https://example.com/a", "A", url="https://example.com/a")
    assert track_view(plain)["key"] == plain.key
    assert track_view(plain)["link"] == plain.url


@pytest.mark.parametrize("address", ["javascript:alert(1)", "data:text/html,x", "/a", "x://y/z"])
def test_only_web_addresses_become_links(address):
    for key in ("yt:x", "url:x"):
        view = track_view(Track(key, "A", url=address, thumbnail=address))
        assert view["link"] == view["thumbnail"] == ""


async def test_player_view(playing):
    rig, player = playing.rig, playing.rig.player
    rig.deck.play(60)
    view = player_view(player)
    assert view.pop("current") == {
        "id": player.current.id,
        "track": track_view(player.current.track),
        "requester": "Ali",
        "autoplay": False,
    }
    assert view == {
        "state": "playing",
        "position": 60.0,
        "rate": 1.0,
        "volume": 50,
        "loop": "off",
        "filter": None,
        "crossfade": 6,
        "normalize": True,
        "autoplay": False,
        "connected": True,
        "waiting": 2,
    }
    await player.set_filter("nightcore")
    assert player_view(player)["rate"] == 1.25
    player.stop()
    await player.detach()
    view = player_view(player)
    assert (view["state"], view["current"], view["position"]) == ("idle", None, 0.0)
    assert view["connected"] is False
    json.dumps(view)
