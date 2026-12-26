import dataclasses
from pathlib import Path

import pytest

from eca_bot.config import Config
from eca_bot.core.events import EventBus
from eca_bot.model import QueueItem, Requester, Stream, Track

ROOT = Path(__file__).resolve().parents[1]


def test_emit_reaches_all_subscribers_even_if_one_fails():
    bus, seen = EventBus(), []
    bus.subscribe(lambda e: 1 / 0)
    bus.subscribe(seen.append)
    bus.emit("track_added", "eklendi", guild_id=1, op="abc", title="X")
    assert (seen[0].kind, seen[0].op, seen[0].data) == ("track_added", "abc", {"title": "X"})


def test_failing_subscriber_is_logged_and_caller_gets_the_event(caplog):
    bus = EventBus()
    bus.subscribe(lambda e: 1 / 0)
    event = bus.emit("track_added", "eklendi")
    assert (event.level, event.guild_id, event.op, event.data) == ("info", None, None, {})
    assert [r.exc_info[0] for r in caplog.records] == [ZeroDivisionError]


def test_config_requires_only_token():
    c = Config.from_env({"DISCORD_TOKEN": "t"})
    assert (str(c.data_dir), c.pot_url, c.port) == ("data", None, 8080)
    with pytest.raises(SystemExit):
        Config.from_env({})


@pytest.mark.parametrize("token", ["", "   ", "Bot abc", "a\nb", "ş"])
def test_config_rejects_bad_token(token):
    with pytest.raises(SystemExit, match="DISCORD_TOKEN"):
        Config.from_env({"DISCORD_TOKEN": token})


def test_config_reads_overrides():
    env = {"DISCORD_TOKEN": "t", "DATA_DIR": "d", "POT_PROVIDER_BASE_URL": "http://x", "PORT": "9"}
    c = Config.from_env(env)
    assert (str(c.data_dir), c.pot_url, c.port) == ("d", "http://x", 9)


def test_config_repr_hides_token():
    assert "s3cret" not in repr(Config.from_env({"DISCORD_TOKEN": "s3cret"}))


@pytest.mark.parametrize("port", ["abc", "0", "65536"])
def test_config_rejects_bad_port(port):
    with pytest.raises(SystemExit, match="PORT"):
        Config.from_env({"DISCORD_TOKEN": "t", "PORT": port})


def test_queue_items_compare_by_identity():
    track, who = Track("yt:a", "A"), Requester(1, "u")
    first = QueueItem(track, who, id="same")
    second = QueueItem(track, who, id="same")
    assert first != second
    assert [first, second].index(second) == 1
    assert QueueItem(track, who).id != QueueItem(track, who).id


def test_only_queue_item_is_mutable():
    track = Track("yt:a", "A")
    item = QueueItem(track, Requester(1, "u"))
    item.track = Track("yt:b", "B")
    assert item.stream is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        track.title = "B"


@pytest.mark.parametrize("package", ["player", "core", "storage"])
def test_player_core_and_storage_do_not_import_disnake(package):
    files = [*(ROOT / "eca_bot" / package).rglob("*.py")]
    assert files and not [f for f in files if "disnake" in f.read_text("utf-8")]


def test_signed_url_and_headers_stay_out_of_repr():
    track = Track("yt:a", "A")
    stream = Stream("https://x.test/a?sig=s3cret", {"Cookie": "SID=s3cret"}, track, None)
    item = QueueItem(track, Requester(1, "u"), stream=stream)
    for text in (repr(stream), repr(item)):
        assert "s3cret" not in text and "headers" not in text


def test_cookies_are_kept_with_the_data(tmp_path):
    config = Config.from_env({"DISCORD_TOKEN": "x", "DATA_DIR": str(tmp_path)})
    assert config.cookies == tmp_path / "cookies.txt"
