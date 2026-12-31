"""What /play suggests while somebody types: songs and lists that the bot knows already."""

from collections.abc import Iterator
from dataclasses import dataclass

from eca_bot.core.favorites import Favorites
from eca_bot.core.playlists import Playlists
from eca_bot.core.stored import playable, stored_track
from eca_bot.core.texts import fold
from eca_bot.core.tracks import public_key, raw_title
from eca_bot.model import Track
from eca_bot.storage.history import History
from eca_bot.storage.library import Library
from eca_bot.storage.marks import SHARED
from eca_bot.storage.playlists import folded
from eca_bot.youtube import links

MOST = 25  # Discord takes no more
LONGEST = 100  # characters of a label or a value, for the same reason
_LISTS = 5

_SONG, _LIST = "song:", "list:"


@dataclass(frozen=True, slots=True)
class Suggestion:
    label: str
    value: str  # what /play gets if it is chosen, see Suggestions.chosen()


class Suggestions:
    """Never asks YouTube."""

    def __init__(
        self, favorites: Favorites, history: History, playlists: Playlists, library: Library
    ) -> None:
        self._favorites = favorites
        self._history = history
        self._playlists = playlists
        self._library = library

    async def find(self, guild_id: int, user_id: int, typed: str) -> list[Suggestion]:
        """The favorites of the user, those of all, what was played, then lists, which always
        have some room. Without text the newest of each."""
        if _is_link(typed):
            return []
        songs = []
        words = fold(typed).split()
        for owner_id in (user_id, SHARED):
            tracks = await self._favorites.tracks(guild_id, owner_id)
            songs += [("❤️", track) for track in tracks if _has(track, words)]
        heard, _ = await self._history.page(guild_id, typed, size=MOST)
        songs += [("🕘", played.track) for played in heard]
        name = folded(typed)
        lists = [
            Suggestion(_clip(f"📃 {playlist.name}"), _LIST + playlist.name)
            for playlist in await self._playlists.all(guild_id)
            if name in folded(playlist.name)
        ]
        lists = [found for found in lists if len(found.value) <= LONGEST][:_LISTS]
        return [*_each_once(songs, MOST - len(lists)), *lists]

    async def chosen(self, text: str) -> Track | str | None:
        """The song or the name of the list that was chosen. None: `text` is no suggestion.

        Raises a UserError if the song may not be played. The list can be gone by now.
        """
        if text.startswith(_LIST):
            return text.removeprefix(_LIST) or None
        if not text.startswith(_SONG):
            return None
        track = await stored_track(self._history, text.removeprefix(_SONG))
        return None if track is None else await playable(self._library, track)


def _each_once(songs: list[tuple[str, Track]], most: int) -> Iterator[Suggestion]:
    values = set()
    for sign, track in songs:
        value = _SONG + public_key(track.key)
        # Cut off, it would stand for another song or for none.
        if value in values or len(value) > LONGEST:
            continue
        if len(values) == most:
            return
        values.add(value)
        artist = track.artist.strip()
        title = raw_title(track)
        yield Suggestion(
            _clip(f"{sign} {title} · {artist}" if artist else f"{sign} {title}"), value
        )


def _has(track: Track, words: list[str]) -> bool:
    text = fold(f"{track.title}\n{track.artist}")
    return all(word in text for word in words)


def _is_link(typed: str) -> bool:
    text = typed.strip()
    if text.lower().startswith(("http://", "https://")):  # perhaps not a whole one yet
        return True
    return not isinstance(links.parse(text), links.Text)


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= LONGEST else text[: LONGEST - 1] + "…"
