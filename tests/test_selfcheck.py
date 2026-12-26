import os
import subprocess
import urllib.request
from ctypes.util import find_library

import pytest

from eca_bot import selfcheck
from eca_bot.player.audio import FILTERS

NAMES = "ffmpeg deno opus dave yt-dlp-ejs audio timezone data".split()


def test_every_component_has_a_line(monkeypatch, capsys):
    def broken():
        raise RuntimeError("no\nluck")

    checks = {name: (lambda name=name: f"{name} 1.0") for name in selfcheck.CHECKS}
    assert list(checks) == NAMES
    monkeypatch.setattr(selfcheck, "CHECKS", checks)
    assert selfcheck.main() == 0
    assert capsys.readouterr().out.splitlines()[0] == "ffmpeg: OK (ffmpeg 1.0)"

    checks["deno"] = broken
    assert selfcheck.main() == 1
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(":")[0] for line in lines] == NAMES
    assert lines[1] == "deno: HATA: RuntimeError: no luck" and "OK" in lines[2]


def test_python_parts_are_there():
    assert selfcheck.CHECKS["dave"]() and selfcheck.CHECKS["yt-dlp-ejs"]()
    assert selfcheck.CHECKS["timezone"]() == "Europe/Istanbul, UTC+03:00"


# disnake brings the library only for Windows.
@pytest.mark.skipif(not (os.name == "nt" or find_library("opus")), reason="libopus is missing")
def test_opus_is_there():
    assert selfcheck.CHECKS["opus"]()


def test_data_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    assert "data" in selfcheck.CHECKS["data"]()
    (tmp_path / "file").touch()
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "file"))
    with pytest.raises(Exception, match="yazılamıyor"):
        selfcheck.CHECKS["data"]()


class FakeFfmpeg:
    """Stands in for subprocess.run(). Fetches what it should decode, like the real one."""

    def __init__(self):
        self.commands = []
        self.unknown = None  # an option it does not know
        self.sound = b"\1" * 48000 * 4

    def __call__(self, args, **options):
        assert options["timeout"] and args[0] == "ffmpeg"
        self.commands.append(args)
        if self.unknown and any(self.unknown in arg for arg in args):
            return subprocess.CompletedProcess(args, 8, b"", b"x\nOption not found\n")
        if "lavfi" in args:
            with open(args[-1], "wb") as file:
                file.write(b"tone")
            return subprocess.CompletedProcess(args, 0, b"", b"")
        with urllib.request.urlopen(args[args.index("-i") + 1], timeout=5) as answer:
            assert answer.read() == b"tone"
        return subprocess.CompletedProcess(args, 0, self.sound, b"")


@pytest.fixture
def ffmpeg(monkeypatch):
    fake = FakeFfmpeg()
    monkeypatch.setattr(subprocess, "run", fake)
    return fake


def test_audio_uses_the_options_of_the_player(ffmpeg):
    assert selfcheck.CHECKS["audio"]()
    chains = [args[args.index("-af") + 1] for args in ffmpeg.commands if "-af" in args]
    assert all("dynaudnorm" in chain for chain in chains)
    for _, effect, _ in FILTERS.values():
        assert any(chain.endswith(effect) for chain in chains)
    # Options that are only given for addresses can be unknown too.
    assert all("-reconnect" in args for args in ffmpeg.commands if "-af" in args)


@pytest.mark.parametrize("option", ["dynaudnorm", "apulsator", "-reconnect_streamed"])
def test_option_that_ffmpeg_does_not_know(ffmpeg, option):
    ffmpeg.unknown = option
    with pytest.raises(RuntimeError, match="Option not found"):
        selfcheck.CHECKS["audio"]()


@pytest.mark.parametrize("sound", [b"", b"\1" * 1000, bytes(48000 * 4)])
def test_audio_that_is_missing_short_or_silent(ffmpeg, sound):
    ffmpeg.sound = sound
    with pytest.raises(RuntimeError):
        selfcheck.CHECKS["audio"]()
