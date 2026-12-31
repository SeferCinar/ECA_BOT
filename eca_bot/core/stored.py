"""Songs that the bot has met before, found again by the key that everybody may see."""

import asyncio

from eca_bot.core.commands import require_playable_address
from eca_bot.core.errors import UserError
from eca_bot.core.tracks import public_key
from eca_bot.model import Track
from eca_bot.storage.history import History
from eca_bot.storage.library import KEY_PREFIX, Library
from eca_bot.youtube.errors import TEXTS


async def stored_track(history: History, key: str) -> Track | None:
    """The song with this public_key(), as it was stored."""
    track = await history.track(key)
    if track is not None or not key.startswith("url#"):
        return track
    # There are few links, as nearly all songs are from YouTube.
    found = (link for link in await history.links() if public_key(link.key) == key)
    return next(found, None)


async def playable(library: Library, track: Track) -> Track:
    """`track` with the details as they are now. Raises a UserError if it may not be played."""
    if track.key.startswith("url:"):  # those imported from v1 were never checked
        require_playable_address(track.url)
    if not track.key.startswith(KEY_PREFIX):
        return track
    try:  # only the folder tells which files there are
        found = await asyncio.to_thread(library.load, track)
    except OSError as error:
        raise UserError(TEXTS["file_unreadable"]) from error
    if found is None:
        raise UserError(TEXTS["file_missing"])
    return found[1]
