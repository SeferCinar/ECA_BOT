import asyncio
import hashlib
import logging
import os
import time
from importlib.metadata import version
from types import SimpleNamespace

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from eca_bot.core.errors import UserError
from eca_bot.core.events import EventBus
from eca_bot.core.texts import UNEXPECTED
from eca_bot.model import Requester
from eca_bot.player.audio import FILTERS
from eca_bot.web.guard import actor_of, body_of, guild_of
from eca_bot.web.interfaces import Guild
from eca_bot.web.server import Parts, make_app, serve

BIG = 2**60 + 1  # JavaScript would round it
INDEX = "<!doctype html><title>ECA</title>"


class FakeDiscord:
    def __init__(self, *guilds, connected=True):
        self.connected = connected
        self._guilds = list(guilds)
        self.channels = []  # for voice, of every guild
        self.texts = []

    def guilds(self):
        return list(self._guilds)

    def voice_channels(self, guild_id):
        return self.channels

    async def come(self, guild_id):
        return False

    def text_channels(self, guild_id):
        return self.texts

    def require_writable(self, guild_id, channel_id, *, embeds):
        channel = next((c for c in self.texts if c.id == channel_id), None)
        if channel is None or not (channel.embeds if embeds else channel.writable):
            raise UserError("❌ Oraya yazamıyorum!")


def healthy():
    """Health without a problem, with a cookie file."""
    return SimpleNamespace(
        problem=None, since=None, text=None, cookies_changed_at=1000.0, cookies_state="usable"
    )


def parts_of(*guilds, connected=True):
    discord = FakeDiscord(*guilds, connected=connected)
    commands = SimpleNamespace(bus=EventBus())
    others = "catalog youtube events playlists history library favorites blocks stats recaps"
    rest = dict.fromkeys([*others.split(), "lyrics", "picks"])
    return Parts(commands, None, discord, health=healthy(), **rest)


async def get(port, path="/health"):
    async with (
        aiohttp.ClientSession() as session,
        session.get(f"http://127.0.0.1:{port}{path}") as answer,
    ):
        return answer.status, await answer.text()


def port_of(runner):
    return runner.addresses[0][1]


@pytest.fixture
def static(tmp_path):
    """A built panel, with a file beside its assets that nobody may get."""
    folder = tmp_path / "static"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX, "utf-8")
    (folder / "assets" / "app.js").write_text("run()", "utf-8")
    (folder / "server.py").write_text("s3cret", "utf-8")
    return folder


class Site:
    """The real server with some routes of the tests. `calls` has what reached them."""

    def __init__(self, static):
        self.calls = []
        self.app = make_app(
            parts_of(Guild(5, "Ev", ""), Guild(BIG, "Büyük", "https://i/1")), static
        )
        self.app.router.add_post("/api/act", self._act)
        self.app.router.add_post("/api/body", self._body)
        self.app.router.add_get("/api/fail/{kind}", self._fail)
        self.app.router.add_get("/api/late/{kind}", self._fail_late)
        self.app.router.add_get("/api/guilds/{guild_id}/id", self._guild)
        self.app.router.add_get("/api/some", self._guild_or_none)

    async def _act(self, request):
        self.calls.append(actor_of(request))
        return web.json_response({"name": self.calls[-1].requester.name})

    async def _body(self, request):
        return web.json_response(await body_of(request, text=str, level=int, on=bool))

    async def _fail(self, request):
        raise UserError("x") if request.match_info["kind"] == "user" else RuntimeError("gizli")

    async def _fail_late(self, request):
        answer = web.StreamResponse()
        await answer.prepare(request)
        await answer.write(b"begun")
        await self._fail(request)

    async def _guild(self, request):
        return web.json_response(str(guild_of(request)))

    async def _guild_or_none(self, request):
        return web.json_response(str(guild_of(request, none=True)))

    async def post(self, path="/api/act", *, origin="own", **options):
        headers = options.pop("headers", {})
        if origin is not None:
            headers["Origin"] = self.origin if origin == "own" else origin
        return await self.client.post(path, headers=headers, **options)

    @property
    def origin(self):
        return str(self.client.make_url("/").origin())


@pytest.fixture
async def site(static):
    site = Site(static)
    async with TestClient(TestServer(site.app)) as site.client:
        yield site


# --- Health and start ---


async def test_health_does_not_need_discord(static):
    runner = await serve(parts_of(connected=False), 0, "127.0.0.1", static=static)
    try:
        assert await get(port_of(runner)) == (200, "ok")
        status, text = await get(port_of(runner), "/api/bootstrap")
        assert status == 200
        assert '"connected": false' in text and '"guilds": []' in text
    finally:
        await runner.cleanup()


async def test_port_in_use():
    first = await serve(parts_of(), 0, "127.0.0.1")
    try:
        with pytest.raises(UserError, match=str(port_of(first))):
            await serve(parts_of(), port_of(first), "127.0.0.1")
    finally:
        await first.cleanup()


async def test_bootstrap(site):
    told = await (await site.client.get("/api/bootstrap")).json()
    assert 0 <= time.time() - told.pop("started_at") < 60
    assert told.pop("filters") == [
        {"name": name, "label": label} for name, (label, *_) in FILTERS.items()
    ]
    assert told == {
        "build": hashlib.sha256(INDEX.encode()).hexdigest()[:12],
        "connected": True,
        "guilds": [
            {"id": "5", "name": "Ev", "icon": ""},
            {"id": str(BIG), "name": "Büyük", "icon": "https://i/1"},
        ],
        "loops": ["off", "song", "queue"],
        "max_volume": 100,
        "max_crossfade": 12,
        "max_upload": 1024 * 1024,
        "version": version("eca-bot"),
    }


async def test_ids_are_text(site):
    told = await (await site.client.get("/api/bootstrap")).json()
    assert told["guilds"][1]["id"] == str(2**60 + 1)


# --- Guard ---


async def test_foreign_origin_is_refused(site):
    for origin in ("https://evil.example", "null", None):
        answer = await site.post(origin=origin)
        assert answer.status == 403 and list(await answer.json()) == ["error"]
    assert site.calls == []
    assert (await site.post()).status == 200
    assert len(site.calls) == 1


@pytest.mark.parametrize(
    ("origin", "host", "status"),
    [
        ("https://a.example", "a.example", 200),  # Traefik took the TLS off
        ("https://A.example", "a.example:443", 200),
        ("http://a.example:8080", "a.example:8080", 200),
        ("http://[::1]:8080", "[::1]:8080", 200),
        ("https://a.example:8443", "a.example", 403),
        ("https://a.example", "a.example:8080", 403),
        ("https://b.a.example", "a.example", 403),
        ("https://a.example.evil", "a.example", 403),
        ("https://a.example:99999", "a.example", 403),
        ("ftp://a.example", "a.example", 403),
        ("", "a.example", 403),
        ("a.example", "a.example", 403),
        ("https://a.example", "", 403),
    ],
)
async def test_origin_has_to_be_the_host(site, origin, host, status):
    assert (await site.post(origin=origin, headers={"Host": host})).status == status


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE", "OPTIONS"])
async def test_every_method_that_changes_something_is_guarded(site, method):
    headers = {"Origin": "https://evil.example"}
    assert (await site.client.request(method, "/api/act", headers=headers)).status == 403


async def test_websocket_of_another_page_is_refused(site):
    for origin, status in (("https://evil.example", 403), (None, 403), (site.origin, 404)):
        with pytest.raises(aiohttp.WSServerHandshakeError) as caught:
            await site.client.ws_connect("/api/any", origin=origin)
        assert caught.value.status == status  # 404: it got past the guard


@pytest.mark.parametrize("path", ["/api/some?guild=5", "/api/bootstrap", "/%61pi/bootstrap"])
async def test_other_sites_cannot_even_read(site, path):
    """They see no answer, but asking alone can make the bot search YouTube."""
    path = URL(path, encoded=True)
    for where, status in (
        ("cross-site", 403),
        ("same-origin", 200),
        ("same-site", 200),
        ("none", 200),  # typed into the address bar
        (None, 200),  # older browsers, and all that is no browser
    ):
        headers = {"Sec-Fetch-Site": where} if where else {}
        async with site.client.get(path, headers=headers) as answer:
            assert answer.status == status, where
            assert status == 200 or list(await answer.json()) == ["error"]


async def test_links_from_other_sites_lead_to_the_page(site):
    for path in ("/", "/assets/app.js", "/health"):
        answer = await site.client.get(path, headers={"Sec-Fetch-Site": "cross-site"})
        assert answer.status == 200, path


async def test_body_has_to_be_json(site):
    form = {"Content-Type": "text/plain"}
    refused = await site.post(data='{"a": 1}', headers=form)
    assert refused.status == 415 and list(await refused.json()) == ["error"]
    assert site.calls == []
    assert (await site.post(json={"a": 1})).status == 200


async def test_body_that_cannot_be_read_is_the_mistake_of_the_sender(site, caplog):
    caplog.set_level(logging.INFO)
    headers = {"Content-Type": "application/json", "Content-Encoding": "gzip"}
    answer = await site.post("/api/body", data=b'{"text": "GIZLI123"}', headers=headers)
    assert (answer.status, await answer.json()) == (400, {"error": "❌ Geçersiz istek!"})
    assert not [r for r in caplog.records if r.name == "eca_bot.web.guard" and r.exc_info]


async def test_fields_of_a_body(site):
    good = {"text": "a", "level": 3, "on": True}
    answer = await site.post("/api/body", json=good | {"more": 1})
    assert (answer.status, await answer.json()) == (200, good)

    wrong = [good | {"level": True}, good | {"level": "3"}, good | {"on": 1}, {"text": "a"}, [], 1]
    for value in wrong:
        assert (await site.post("/api/body", json=value)).status == 400, value
    json_type = {"Content-Type": "application/json"}
    for data in (b"", b"{", b"\xff", b"[" * 100_000):
        answer = await site.post("/api/body", data=data, headers=dict(json_type))
        assert answer.status == 400, data[:5]


async def test_unknown_guild(site):
    for path, status in {
        "/api/guilds/5/id": 200,
        f"/api/guilds/{BIG}/id": 200,
        "/api/guilds/6/id": 404,
        "/api/guilds/0/id": 404,
        "/api/guilds/x/id": 404,
        "/api/some?guild=5": 200,
        "/api/some?guild=0": 200,
        "/api/some?guild=6": 404,
        "/api/some": 404,
    }.items():
        answer = await site.client.get(path)
        assert answer.status == status, path
        if status == 404:
            assert list(await answer.json()) == ["error"]


@pytest.mark.parametrize(
    ("email", "name"),
    [
        ("ayse.k@example.com", "ayse.k"),
        (None, "Panel"),
        ("@example.com", "Panel"),
        ("\u200b\u3164@example.com", "Panel"),
        ("a\u202eb@example.com", "ab"),
        ("x" * 60 + "@example.com", "x" * 40),
    ],
)
async def test_name_comes_from_cloudflare(site, email, name):
    headers = {"Cf-Access-Authenticated-User-Email": email} if email else {}
    answer = await site.post(headers=headers)
    assert await answer.json() == {"name": name}
    (actor,) = site.calls
    assert (actor.requester, actor.via) == (Requester(0, name), "web")


async def test_name_can_always_be_saved(site):
    """A header is bytes, and those that are no UTF-8 would fail in the database."""
    reader, writer = await asyncio.open_connection("127.0.0.1", site.client.port)
    writer.write(
        b"POST /api/act HTTP/1.1\r\nHost: a\r\nOrigin: http://a\r\nConnection: close\r\n"
        b"Cf-Access-Authenticated-User-Email: ay\xfee@example.com\r\n\r\n"
    )
    assert b" 200 " in (await reader.read()).splitlines()[0]
    writer.close()
    assert site.calls[0].requester.name == "aye"


async def test_errors_are_json(site, caplog):
    answer = await site.client.get("/api/fail/user")
    assert (answer.status, await answer.json()) == (400, {"error": "x"})
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]

    answer = await site.client.get("/api/fail/other")
    assert (answer.status, await answer.json()) == (500, {"error": UNEXPECTED})
    assert "Traceback" in caplog.text and "gizli" in caplog.text

    answer = await site.client.get("/api/act")
    assert answer.status == 405 and answer.headers["Allow"] == "POST"
    assert list(await answer.json()) == ["error"]
    answer = await site.post("/api/body", json="x" * 2**21)
    assert answer.status == 413 and list(await answer.json()) == ["error"]


@pytest.mark.parametrize("kind", ["user", "other"])
async def test_failure_after_the_start_adds_no_second_answer(site, caplog, kind):
    """The browser would take it for more of the first one."""
    raw = await raw_answer(site.client.port, f"/api/late/{kind}", close=False)
    assert raw.startswith(b"HTTP/1.1 200") and raw.count(b"HTTP/1.1") == 1
    assert b"begun" in raw and b"error" not in raw
    assert f"/api/late/{kind} failed" in caplog.text and "Traceback" in caplog.text


async def test_every_answer_has_the_headers(site):
    answers = [
        await site.client.get(path)
        for path in ("/", "/health", "/api/bootstrap", "/api/fail/other", "/api/none", "/none")
    ]
    answers.append(await site.post(origin="https://evil.example"))
    assert [answer.status for answer in answers] == [200, 200, 200, 500, 404, 404, 403]
    for answer in answers:
        assert answer.headers["Content-Security-Policy"] == (
            "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
            "frame-ancestors 'none'; base-uri 'none'"
        )
        assert answer.headers["X-Content-Type-Options"] == "nosniff"
        assert answer.headers["Referrer-Policy"] == "no-referrer"
        is_api = answer.url.path.startswith("/api/")
        assert (answer.headers.get("Cache-Control") == "no-store") is is_api


# --- The panel itself ---


async def raw_answer(port, path, *, close=True):
    """All that comes until the server closes the connection, which `close` asks for."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    header = "Connection: close\r\n" if close else ""
    writer.write(f"GET {path} HTTP/1.1\r\nHost: a\r\n{header}\r\n".encode())
    answer = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    return answer


async def raw_status(port, path):
    """aiohttp's client would tidy the path up before it sends it."""
    answer = await raw_answer(port, path)
    assert b"s3cret" not in answer
    return int(answer.split()[1])


async def test_static_files(site):
    page = await site.client.get("/")
    assert (page.status, page.content_type, await page.text()) == (200, "text/html", INDEX)
    assert page.headers["Cache-Control"] == "no-cache"
    script = await site.client.get("/assets/app.js")
    assert (script.status, await script.text()) == (200, "run()")
    assert script.headers["Cache-Control"] == "max-age=31536000, immutable"
    missing = await site.client.get("/assets/old.js")
    assert missing.status == 404 and "Cache-Control" not in missing.headers

    assert await raw_status(site.client.port, "/assets/app.js") == 200
    for path in (
        "/assets/../server.py",
        "/assets/%2e%2e/server.py",
        "/assets/..%2fserver.py",
        "/assets/%2E%2E%2Fserver.py",
        "/assets/..%5cserver.py",
        "/assets/%252e%252e%252fserver.py",
        "/assets//server.py",
        "/server.py",
    ):
        assert await raw_status(site.client.port, path) == 404, path


@pytest.mark.skipif(os.name == "nt", reason="aiohttp fails at such a path on Windows")
async def test_path_that_no_file_can_have(site):
    assert await raw_status(site.client.port, "/assets/%00") == 404


async def test_without_a_built_panel(tmp_path):
    runner = await serve(parts_of(), 0, "127.0.0.1", static=tmp_path / "none")
    try:
        assert await get(port_of(runner), "/") == (503, "Panel bu kurulumda yok.")
        assert (await get(port_of(runner), "/assets/app.js"))[0] == 404
        assert await get(port_of(runner)) == (200, "ok")
        assert (await get(port_of(runner), "/api/bootstrap"))[0] == 200
    finally:
        await runner.cleanup()
