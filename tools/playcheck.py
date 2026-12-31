"""Try the bot's commands on real songs, without Discord.

    uv run python tools/playcheck.py [controls] [queue] [change] [autoplay] [kick] [leave]

Everything below Discord is the real thing: the commands, the player, FFmpeg and YouTube. Only
the voice channel is replaced, by a listener that notes whether something can be heard. The
scenes run at the same time, each as a server of its own. Takes about a minute and needs
FFmpeg. Not covered: the slash commands and buttons themselves and the voice connection.

Do not run it again and again: YouTube blocks an internet connection that asks too much, and
with it a bot that runs at the same place.

Prints one "OK|FAIL scene step seconds detail" line per step and exits 1 if any step failed.
"""

import argparse
import asyncio
import contextlib
import logging
import shutil
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import audioop

from eca_bot.core.blocks import Blocks
from eca_bot.core.commands import Commands
from eca_bot.core.events import Event, EventBus
from eca_bot.core.keeper import Keeper
from eca_bot.core.settings import Settings
from eca_bot.model import Actor, Requester, Track
from eca_bot.player.audio import FRAME_SECONDS
from eca_bot.player.interfaces import State
from eca_bot.player.player import Player
from eca_bot.player.ticker import Ticker
from eca_bot.storage.db import Database
from eca_bot.storage.library import Library
from eca_bot.storage.marks import MarkStore
from eca_bot.storage.queues import QueueStore
from eca_bot.storage.settings import SettingsStore
from eca_bot.youtube.client import YouTube

SONG = "Rick Astley Never Gonna Give You Up"
OTHER_SONG = "a-ha Take On Me"
LINK = "https://youtu.be/dQw4w9WgXcQ"
PLAYLIST = "https://music.youtube.com/playlist?list=PLQwVIlKxHM6qv-o99iX9R85og7IzF9YS_"
ME = Actor(Requester(1, "playcheck"), "system")

LOUD = 30  # RMS; below it nobody hears anything
START_SECONDS = 40.0  # a song must be heard this soon
CHANGE_GAP = 2.0  # the longest silence allowed when a prepared song takes over


class Listener:
    """The player's Output: reads the sound at the speed of a voice channel."""

    def __init__(self) -> None:
        self.connected = True
        self.alive = True
        self.heard: list[tuple[float, int]] = []  # when, and how loud
        self._playing = threading.Event()
        self._stopped = threading.Event()

    def start(self, mixer) -> None:
        self._stopped = threading.Event()
        self._playing.set()
        threading.Thread(target=self._read, args=(mixer, self._stopped), daemon=True).start()

    def _read(self, mixer, stopped: threading.Event) -> None:
        turn = time.monotonic()
        while not stopped.is_set():
            if not self._playing.wait(0.1):
                turn = time.monotonic()
                continue
            self.heard.append((time.monotonic(), audioop.rms(mixer.read(), 2)))
            turn += FRAME_SECONDS
            time.sleep(max(0.0, turn - time.monotonic()))

    def stop(self) -> None:
        self._stopped.set()

    def pause(self) -> None:
        self._playing.clear()

    def resume(self) -> None:
        self._playing.set()

    async def close(self) -> None:
        self.stop()

    def loud_since(self, moment: float) -> int:
        """Frames with sound in them."""
        return sum(1 for when, level in self.heard if when >= moment and level >= LOUD)

    def level_since(self, moment: float) -> float:
        levels = [level for when, level in self.heard if when >= moment]
        return sum(levels) / max(1, len(levels))

    def silence_since(self, moment: float) -> float:
        """The longest time without sound, in seconds."""
        loud = [when for when, level in self.heard if when >= moment and level >= LOUD]
        times = [moment, *loud, time.monotonic()]
        return max(after - before for before, after in zip(times, times[1:], strict=False))


class SceneOver(Exception):
    """A step failed, so those after it make no sense."""


class Scene:
    def __init__(
        self, name: str, guild_id: int, make_commands: Callable[[], Commands], store: QueueStore
    ) -> None:
        self.name = name
        self.guild_id = guild_id
        self.store = store
        self._make_commands = make_commands
        self.commands = make_commands()
        self.player: Player = self.commands.player(guild_id)
        self.listener = Listener()
        self.failed = False

    @contextlib.asynccontextmanager
    async def step(self, name: str):
        """One line of the report. What is appended to the list given becomes its detail."""
        started, notes, result = time.monotonic(), [], "OK"
        try:
            yield notes
        except Exception as error:
            self.failed, result = True, "FAIL"
            notes.append(str(error) or type(error).__name__)
            raise SceneOver from error
        finally:
            seconds = time.monotonic() - started
            detail = ", ".join(notes)
            print(f"{result:4} {self.name:8} {name:28} {seconds:5.1f} s  {detail}", flush=True)

    async def do(self, action: str, **args):
        return await self.commands.do(self.guild_id, action, ME, **args)

    async def play(self, text: str):
        return await self.commands.play(self.guild_id, text, ME)

    async def join(self) -> None:
        self.listener = Listener()
        await self.player.attach(self.listener)

    def _keeper(self) -> Keeper:
        return Keeper(self.commands, self.store, lambda guild_id: None, self.commands.bus)

    @contextlib.asynccontextmanager
    async def kept(self):
        """The queue is stored meanwhile, and for the last time at the end."""
        keeper = self._keeper()
        keeper.start()
        try:
            yield
        finally:
            await keeper.close()

    async def restart(self) -> None:
        """Go on as another run of the bot, which only knows what was stored."""
        await self.commands.close()
        self.commands = self._make_commands()
        await self._keeper().restore()
        self.player = self.commands.player(self.guild_id)

    async def until(self, condition, seconds: float, what: str) -> None:
        try:
            async with asyncio.timeout(seconds):
                while not condition():
                    await asyncio.sleep(0.02)
        except TimeoutError:
            raise AssertionError(f"not within {seconds:g} s: {what}") from None

    async def sound(self, since: float | None = None) -> float:
        """Wait for half a second of sound, and tell how long it took."""
        since = time.monotonic() if since is None else since
        await self.until(
            lambda: self.player.state is State.PLAYING and self.listener.loud_since(since) >= 25,
            START_SECONDS,
            f"sound (the player is {self.player.state})",
        )
        return time.monotonic() - since - 0.5

    async def near_end(self, seconds: float) -> None:
        """Seek to `seconds` before the end of the song."""
        length = self.player.current.track.duration
        assert length, "the length of the song is unknown"
        await self.do("seek", to=str(int(length - seconds)))

    async def change_over(self, notes: list[str]) -> None:
        """Wait for the next song and check that the music did not stop in between."""
        old = self.player.current
        moment, last = time.monotonic(), 0.0
        while self.player.current is old:
            assert time.monotonic() - moment < 60, "the next song did not start"
            last = self.player.position
            await asyncio.sleep(0.02)
        assert self.player.current is not None, "the music ended"
        await asyncio.sleep(self.player.crossfade + 2)
        gap = self.listener.silence_since(moment)
        notes += [
            f"{old.track.duration - last:.1f} s before the end",
            f"longest silence {gap:.1f} s",
            title(self.player.current),
        ]
        assert self.player.state is State.PLAYING, f"the player is {self.player.state}"
        assert gap <= CHANGE_GAP, "there was a gap"


def title(item) -> str:
    return f"{item.track.artist or '?'} - {item.track.title}"[:60]


# --- Scenes ---


async def controls(scene: Scene) -> None:
    player = scene.player
    async with scene.step("play a name") as notes:
        await scene.play(SONG)
        await scene.sound()
        notes.append(title(player.current))
        assert player.current.track.artist, "the artist is missing"
    async with scene.step("pause"):
        await scene.do("pause")
        await asyncio.sleep(0.3)
        moment, position = time.monotonic(), player.position
        await asyncio.sleep(1.5)
        assert scene.listener.loud_since(moment) == 0, "it can still be heard"
        assert player.position == position, "the song went on"
    async with scene.step("resume"):
        await scene.do("resume")
        await scene.sound()
        assert 0 < player.position - position < 3, "it did not go on where it was"
    async with scene.step("seek +30") as notes:
        moment, position = time.monotonic(), player.position
        await scene.do("seek", to="+30")
        await scene.until(lambda: player.position >= position + 29, 20, "the new position")
        await asyncio.sleep(1)
        notes.append(f"{position:.0f} -> {player.position:.0f} s")
        notes.append(f"longest silence {scene.listener.silence_since(moment):.1f} s")
        assert player.position < position + 45, "too far"
    for name in ("nightcore", "bassboost", "off"):
        async with scene.step(f"filter {name}") as notes:
            moment, position = time.monotonic(), player.position
            await scene.do("filter", name=name)
            await scene.sound()
            notes.append(f"longest silence {scene.listener.silence_since(moment):.1f} s")
            assert (player.filter or "off") == name
            assert -2 < player.position - position < 15, "the position was lost"
    async with scene.step("volume 10") as notes:
        moment = time.monotonic()
        await asyncio.sleep(2)
        before, moment = scene.listener.level_since(moment), time.monotonic()
        await scene.do("volume", level=10)
        await asyncio.sleep(2)
        after = scene.listener.level_since(moment)
        notes.append(f"loudness {before:.0f} -> {after:.0f}")
        assert after < before / 2, "it did not get quieter"
    async with scene.step("stop"):
        await scene.do("stop")
        assert player.state is State.IDLE and player.current is None


async def queue(scene: Scene) -> None:
    player = scene.player
    async with scene.step("play a playlist") as notes:
        added = await scene.play(PLAYLIST)
        await scene.sound()
        notes.append(f"{len(added.items)} songs, {title(player.current)}")
        assert len(added.items) >= 3, "too few songs"
    async with scene.step("skip") as notes:
        moment, expected = time.monotonic(), player.queue.items[0]
        await scene.do("skip")
        await scene.until(lambda: player.current is expected, 5, "the next song")
        notes.append(f"heard after {await scene.sound(moment):.1f} s, {title(player.current)}")
    async with scene.step("previous"):
        skipped = player.current
        await scene.do("previous")
        await scene.sound()
        assert player.current is not skipped and player.queue.items[0] is skipped
    async with scene.step("shuffle, remove, clear"):
        ids = {item.id for item in player.queue.items}
        await scene.do("shuffle")
        assert {item.id for item in player.queue.items} == ids, "songs were lost"
        removed = await scene.do("remove", position=1)
        assert removed.id in ids and removed not in player.queue.items
        assert await scene.do("clear") == len(ids) - 1 and not player.queue.items
    async with scene.step("play a link") as notes:
        added = await scene.play(LINK)
        assert added.position == 1
        await scene.until(
            lambda: "Never Gonna" in added.items[0].track.title, START_SECONDS, "the title"
        )
        moment = time.monotonic()
        await scene.do("skip")
        notes.append(f"heard after {await scene.sound(moment):.1f} s, {title(player.current)}")
        assert player.current is added.items[0]


async def change(scene: Scene) -> None:
    player = scene.player
    async with scene.step("play two names"):
        await scene.play(OTHER_SONG)
        await scene.play(SONG)
        await scene.sound()
    async with scene.step("crossfade into the next") as notes:
        expected = player.queue.items[0]
        await scene.near_end(25)
        await scene.change_over(notes)
        assert player.current is expected
    async with scene.step("loop the song, no crossfade") as notes:
        await scene.do("crossfade", seconds=0)
        await scene.do("loop", mode="song")
        song = player.current
        await scene.near_end(20)
        await scene.until(lambda: player.position > 60, 20, "the seek")
        await scene.until(lambda: player.position < 10, 40, "the song from its beginning")
        notes.append(f"heard after {await scene.sound():.1f} s")
        assert player.current is song


async def autoplay(scene: Scene) -> None:
    player = scene.player

    def picks():
        return [item for item in player.queue.items if item.autoplay]

    async with scene.step("play with autoplay"):
        assert await scene.do("autoplay", on=True) is True
        await scene.play(OTHER_SONG)
        await scene.sound()
    async with scene.step("autoplay queues a song") as notes:
        await scene.near_end(45)
        await scene.until(picks, 30, "a song of autoplay")
        pick = picks()[0]
        notes.append(title(pick))
    async with scene.step("own song replaces it") as notes:
        added = await scene.play("Queen Bohemian Rhapsody")
        notes.append(title(added.items[0]))
        assert player.queue.items == added.items, "the song of autoplay is still waiting"
        await scene.do("skip")
        await scene.sound()
        assert player.current is added.items[0]
    async with scene.step("autoplay follows the own song") as notes:
        await scene.near_end(45)
        await scene.until(picks, 30, "a song of autoplay")
        notes.append(title(picks()[0]))
    async with scene.step("change to the autoplay song") as notes:
        await scene.near_end(25)
        await scene.change_over(notes)
        assert player.current.autoplay


async def kick(scene: Scene) -> None:
    player = scene.player
    async with scene.step("play"):
        await scene.play(SONG)
        await scene.play(OTHER_SONG)
        await scene.sound()
    async with scene.step("connection is lost"):
        song, waiting = player.current, list(player.queue.items)
        scene.listener.alive = False
        await scene.until(lambda: player.output is None, 5, "letting go of the connection")
        assert player.state is State.IDLE
        assert player.queue.items == [song, *waiting], "the queue changed"
    async with scene.step("join again") as notes:
        moment = time.monotonic()
        await scene.join()
        notes.append(f"heard after {await scene.sound(moment):.1f} s")
        assert player.current is song and player.queue.items == waiting


async def leave(scene: Scene) -> None:
    """Asks YouTube for one song, twice: a restart forgets its address."""
    # Never played, so nobody looks whether there is such a song.
    waiting = Track("yt:AAAAAAAAAAA", "a song that waits")
    async with scene.kept():
        async with scene.step("play a link"):
            await scene.play(LINK)
            await scene.commands.add_track(scene.guild_id, waiting, ME)
            await scene.sound()
        async with scene.step("seek to 1:00"):
            await scene.do("seek", to="1:00")
            await scene.sound()
        async with scene.step("leave") as notes:
            ids = [scene.player.current.id, *(item.id for item in scene.player.queue.items)]
            position = scene.player.position
            await scene.player.detach()
            notes.append(f"at {position:.1f} s")
            assert scene.player.state is State.IDLE
            assert [item.id for item in scene.player.queue.items] == ids, "the queue changed"
    async with scene.step("the queue is stored") as notes:
        (saved,) = await scene.store.load()
        notes.append(f"{len(saved.items)} songs, at {saved.items[0].resume_at:.1f} s")
        assert [item.id for item in saved.items] == ids, "another queue was stored"
        assert abs(saved.items[0].resume_at - position) < 1, "another position was stored"
        assert not saved.active, "the bot would come back by itself"
    async with scene.step("restart and join") as notes:
        await scene.restart()
        assert scene.player.state is State.IDLE, "it plays without a voice channel"
        moment = time.monotonic()
        await scene.join()
        notes.append(f"heard after {await scene.sound(moment):.1f} s")
        notes.append(f"{position:.1f} -> {scene.player.position:.1f} s")
        assert scene.player.current.id == ids[0], "another song plays"
        assert [item.id for item in scene.player.queue.items] == ids[1:], "the queue changed"
        assert 0 <= scene.player.position - position < 3, "it did not go on where it was"


SCENES = {scene.__name__: scene for scene in (controls, queue, change, autoplay, kick, leave)}


async def run(names: list[str]) -> int:
    bus = EventBus()
    bus.subscribe(_print_problem)
    youtube = YouTube(bus)
    database = await Database.open(Path(":memory:"))
    settings = Settings(SettingsStore(database), bus)
    library = Library(Path("no-music-folder"))  # only YouTube is tried here
    store = QueueStore(database)
    blocks = Blocks(MarkStore(database))  # none: the scenes block no song

    def make_commands() -> Commands:
        return Commands(
            youtube, bus, lambda guild_id: Player(guild_id, youtube, bus), settings, library, blocks
        )

    scenes = [Scene(name, number, make_commands, store) for number, name in enumerate(names, 1)]
    ticking = asyncio.create_task(Ticker(lambda: [scene.player for scene in scenes], bus).run())

    async def act(scene: Scene) -> None:
        try:
            await scene.join()
            await SCENES[scene.name](scene)
        except SceneOver:
            pass
        finally:
            await scene.player.detach()
            await scene.commands.close()

    try:
        await asyncio.gather(*(act(scene) for scene in scenes))
    finally:
        ticking.cancel()
        await youtube.close()
        await database.close()
    return int(any(scene.failed for scene in scenes))


def _print_problem(event: Event) -> None:
    if event.level in ("warning", "error"):
        print(f"note {event.guild_id or '-'}: {event.kind}: {event.message[:200]}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenes", nargs="*", metavar="scene", help=", ".join(SCENES))
    names = parser.parse_args().scenes or list(SCENES)
    if unknown := set(names) - set(SCENES):
        parser.error(f"unknown scene: {', '.join(sorted(unknown))}")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # titles come in every script
    if not shutil.which("ffmpeg"):
        parser.error("ffmpeg was not found")
    logging.basicConfig(level=logging.WARNING, format="log  %(name)s: %(message)s")
    return asyncio.run(run(names))


if __name__ == "__main__":
    sys.exit(main())
