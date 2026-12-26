"""The real worker against the real YouTube: `uv run pytest -m live`."""

import shutil
import urllib.request

import pytest

from eca_bot.core.events import EventBus
from eca_bot.model import Track
from eca_bot.youtube.client import YouTube

pytestmark = pytest.mark.live

VIDEO_ID = "dQw4w9WgXcQ"
PLAYLIST_ID = "PLQwVIlKxHM6qv-o99iX9R85og7IzF9YS_"


@pytest.fixture
async def youtube(monkeypatch):
    if not shutil.which("deno"):
        monkeypatch.setenv("ECA_JS_RUNTIME", "node")
    bus = EventBus()
    bus.subscribe(lambda event: print(event.kind, event.data))
    client = YouTube(bus)
    yield client
    await client.close()


async def test_youtube(youtube):
    found = await youtube.search("rick astley never gonna give you up", 3)
    print(found)
    assert 0 < len(found) <= 3 and "Rick Astley" in found[0].artist

    placeholder = f"https://www.youtube.com/watch?v={VIDEO_ID}"
    stream = await youtube.resolve(Track(f"yt:{VIDEO_ID}", placeholder, url=placeholder))
    print(stream, stream.expires_at)
    assert "Never Gonna Give You Up" in stream.track.title
    assert stream.track.duration and stream.expires_at
    request = urllib.request.Request(stream.url, headers=stream.headers | {"Range": "bytes=0-"})
    with urllib.request.urlopen(request, timeout=15) as response:
        assert (response.status, len(response.read(100))) == (206, 100)

    related = await youtube.related(VIDEO_ID, 5)
    print(related)
    assert len(related) == 5 and f"yt:{VIDEO_ID}" not in [track.key for track in related]

    title, tracks = await youtube.collection(PLAYLIST_ID, 10)
    print(title, len(tracks), tracks[:2])
    assert title and tracks and all(track.title for track in tracks)
