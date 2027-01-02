"""Songs for a server that it does not know yet, by what it listens to."""

import asyncio
import json
import logging
import random
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from typing import Protocol

from eca_bot.core.blocks import Blocks
from eca_bot.core.errors import UserError
from eca_bot.core.texts import fold
from eca_bot.core.tracks import raw_title
from eca_bot.model import Priority, Track
from eca_bot.storage.marks import SHARED, MarkStore
from eca_bot.storage.meta import Meta
from eca_bot.storage.taste import Likes, Taste

logger = logging.getLogger(__name__)

DAY = 86400.0
PERIOD = 30 * DAY  # what counts as now
RETRY_SECONDS = 600.0  # after a failure, as long as there are old ones
RENEW_SECONDS = 60.0

SEEDS = 6  # songs that YouTube is asked about: each is one request
TOP_SEEDS = 3  # the most liked ones, each with a shelf of its own
CHANCES = 12  # the others are drawn from the next ones, so that not every day is the same
MAX_SEEDS_BY_ARTIST = 2
FAVORITE = 4  # what being a shared favorite adds to the score

RADIO = 40  # songs for each request
MIX, SHELF = 24, 12  # songs on a shelf
MIN_SHELF = 4
MAX_BY_ARTIST = 3  # in the mix

_YOUTUBE = "yt:"
_MIX = "Sizin için"
_BECAUSE = "{} dinlediğiniz için"
_MISSED = "Uzun zamandır çalmadıklarınız"
_TOO_SOON = "⏳ Öneriler daha yeni hazırlandı, birazdan tekrar dene."


class Radio(Protocol):
    async def related(self, video_id: str, limit: int, priority: Priority) -> list[Track]: ...


@dataclass(frozen=True, slots=True)
class Shelf:
    title: str
    tracks: list[Track]


@dataclass(frozen=True, slots=True)
class Made:
    made_at: float
    shelves: list[Shelf]


class Picks:
    """They are made when somebody wants to see them, at most once a day, and outlast a restart."""

    def __init__(
        self,
        taste: Taste,
        marks: MarkStore,
        blocks: Blocks,
        youtube: Radio,
        meta: Meta,
        *,
        clock: Callable[[], float] = time.time,
        rng: random.Random | None = None,
    ) -> None:
        self._taste = taste
        self._marks = marks
        self._blocks = blocks
        self._youtube = youtube
        self._meta = meta
        self._clock = clock
        self._rng = rng or random.Random()
        self._kept: dict[int, Made | None] = {}  # by guild, as far as it was read
        self._making: dict[int, asyncio.Task[Made]] = {}
        self._retry_at: dict[int, float] = {}

    async def of(self, guild_id: int, *, renew: bool = False) -> Made:
        """Without a shelf if nothing was played yet. `renew` makes new ones, whatever there is.

        Raises a YouTubeError if there are none, or with `renew`. Otherwise the old ones stay.
        """
        kept, now = await self._read(guild_id), self._clock()
        age = now - kept.made_at if kept is not None else DAY
        if renew and 0 <= age < RENEW_SECONDS:
            raise UserError(_TOO_SOON)
        if kept is None or renew:
            made = await self._make_once(guild_id)
        elif 0 <= age < DAY or now < self._retry_at.get(guild_id, 0.0):
            made = kept
        else:
            try:
                made = await self._make_once(guild_id)
            except Exception as error:
                logger.warning("the old picks stay: %s", error)
                made = kept
        return self._allowed(guild_id, made)

    def _allowed(self, guild_id: int, made: Made) -> Made:
        """Songs can have been blocked since."""
        shelves = [
            Shelf(shelf.title, [t for t in shelf.tracks if not self._blocks.has(guild_id, t.key)])
            for shelf in made.shelves
        ]
        return Made(made.made_at, [shelf for shelf in shelves if shelf.tracks])

    # --- Making them ---

    async def _make_once(self, guild_id: int) -> Made:
        """For all that ask at the same time. It goes on if nobody waits for it any more."""
        task = self._making.get(guild_id)
        if task is None:
            task = self._making[guild_id] = asyncio.create_task(self._make(guild_id))
            task.add_done_callback(lambda task: self._made(guild_id, task))
        return await asyncio.shield(task)

    def _made(self, guild_id: int, task: asyncio.Task[Made]) -> None:
        del self._making[guild_id]
        if not task.cancelled() and task.exception() is not None:
            self._retry_at[guild_id] = self._clock() + RETRY_SECONDS

    async def _make(self, guild_id: int) -> Made:
        now = self._clock()
        likes = await self._taste.of(guild_id, now - PERIOD)
        favorites = await self._marks.favorites(guild_id, SHARED)
        unwanted = _Known(likes.unwanted)

        def may(track: Track) -> bool:
            return track not in unwanted and not self._blocks.has(guild_id, track.key)

        seeds = self._seeds(track for track in _ranked(likes, favorites) if may(track))
        if not seeds:
            return Made(now, [])  # not kept: the first song changes it
        radios = await self._ask(seeds)
        known = _Known([*likes.recent, *seeds])
        radios = [[t for t in radio if t not in known and may(t)] for radio in radios]
        shelves = list(_shelves(seeds, radios))
        missed = [track for track in likes.missed if may(track)][:SHELF]
        shelves.append(Shelf(_MISSED, missed))
        made = Made(now, [shelf for shelf in shelves if len(shelf.tracks) >= MIN_SHELF])
        await self._keep(guild_id, made)
        return made

    def _seeds(self, ranked: Iterable[Track]) -> list[Track]:
        """The most liked first, then some by chance, which is better for those liked more."""
        some = _spread(ranked, MAX_SEEDS_BY_ARTIST, TOP_SEEDS + CHANCES)
        seeds, others = some[:TOP_SEEDS], some[TOP_SEEDS:]
        while others and len(seeds) < SEEDS:
            weights = range(len(others), 0, -1)
            seeds.append(others.pop(self._rng.choices(range(len(others)), weights)[0]))
        return seeds

    async def _ask(self, seeds: list[Track]) -> list[list[Track]]:
        """What is similar to each. One that failed has nothing, unless all did."""
        answers = await asyncio.gather(
            *(
                self._youtube.related(seed.key.removeprefix(_YOUTUBE), RADIO, Priority.BROWSE)
                for seed in seeds
            ),
            return_exceptions=True,
        )
        failures = [answer for answer in answers if isinstance(answer, BaseException)]
        if len(failures) == len(seeds):
            raise failures[0]
        for failure in failures:
            logger.info("nothing similar to a song: %s", failure)
        return [[] if isinstance(answer, BaseException) else answer for answer in answers]

    # --- Keeping them ---

    async def _read(self, guild_id: int) -> Made | None:
        if guild_id not in self._kept:
            made = None
            try:
                if (text := await self._meta.get(_record(guild_id))) is not None:
                    made = _made_from(json.loads(text))
            except Exception:
                logger.exception("could not read the kept picks")
            self._kept.setdefault(guild_id, made)  # others can have made some meanwhile
        return self._kept[guild_id]

    async def _keep(self, guild_id: int, made: Made) -> None:
        self._kept[guild_id] = made
        self._retry_at.pop(guild_id, None)
        try:
            await self._meta.set(_record(guild_id), json.dumps(asdict(made)))
        except Exception:
            logger.exception("could not keep the picks")


class _Known:
    """Songs, also if they come again as another video."""

    def __init__(self, tracks: Iterable[Track] = ()) -> None:
        self._marks: set[object] = set()
        for track in tracks:
            self.add(track)

    def add(self, track: Track) -> None:
        self._marks |= {track.key, _name(track)}

    def __contains__(self, track: Track) -> bool:
        return track.key in self._marks or _name(track) in self._marks


def _name(track: Track) -> tuple[str, str]:
    return fold(track.title), fold(track.artist)


def _ranked(likes: Likes, favorites: list[Track]) -> list[Track]:
    """By their score. Of equals, those that were played last, then the newest favorites."""
    scores: Counter[str] = Counter({track.key: score for track, score in likes.liked})
    tracks = {track.key: track for track, _ in likes.liked}
    for track in favorites:
        if track.key.startswith(_YOUTUBE):
            tracks.setdefault(track.key, track)
            scores[track.key] += FAVORITE
    return [tracks[key] for key, _ in scores.most_common()]


def _spread(tracks: Iterable[Track], by_artist: int, most: int) -> list[Track]:
    """The first ones, with at most `by_artist` of each artist who is known."""
    found, known = [], _Known()
    artists: Counter[str] = Counter()
    for track in tracks:
        artist = fold(track.artist)
        if track in known or (artist and artists[artist] == by_artist):
            continue
        known.add(track)
        artists[artist] += 1
        found.append(track)
        if len(found) == most:
            break
    return found


def _shelves(seeds: list[Track], radios: list[list[Track]]) -> Iterable[Shelf]:
    """First what most of the seeds lead to, and of the same the closest. No song comes twice."""
    times: Counter[tuple[str, str]] = Counter()
    places: list[tuple[int, Track]] = []
    for radio in radios:
        times.update({_name(track) for track in radio})
        places += enumerate(radio)
    places.sort(key=lambda place: (-times[_name(place[1])], place[0]))
    mix = _spread((track for _, track in places), MAX_BY_ARTIST, MIX)
    yield Shelf(_MIX, mix)
    shown = _Known(mix)
    for seed, radio in zip(seeds[:TOP_SEEDS], radios, strict=False):
        tracks = []
        for track in radio:
            if track not in shown and len(tracks) < SHELF:
                shown.add(track)
                tracks.append(track)
        yield Shelf(_BECAUSE.format(raw_title(seed)), tracks)


def _made_from(value: dict) -> Made:
    """Raises something if it is not what _keep() wrote."""
    shelves = [
        Shelf(str(shelf["title"]), [Track(**track) for track in shelf["tracks"]])
        for shelf in value["shelves"]
    ]
    return Made(float(value["made_at"]), shelves)


def _record(guild_id: int) -> str:
    return f"picks:{guild_id}"
