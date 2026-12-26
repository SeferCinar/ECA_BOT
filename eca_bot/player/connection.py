import asyncio
import logging

from eca_bot.player.interfaces import Output
from eca_bot.player.mixer import Mixer

logger = logging.getLogger(__name__)

CLOSE_TIMEOUT = 5.0


class Connection:
    """The output that reads the mixer, at most one at a time.

    Errors of start(), pause() and resume() come out as they are: what they mean, the player
    decides. Letting go of an output always works, so there they are only logged.
    """

    def __init__(self, mixer: Mixer) -> None:
        self.output: Output | None = None
        self.started = False  # the output reads the mixer
        self._mixer = mixer
        self._closing: set[asyncio.Task] = set()  # keeps the tasks of close_later() alive

    def replace(self, output: Output) -> Output | None:
        """Use `output` from now on. Returns another one that was used before, if any, for the
        caller to close."""
        old = self.output
        if old is output:
            return None
        self.stop()
        self.output = output
        return old

    def drop(self) -> Output | None:
        """Use none any more. Returns the one that was used, for the caller to close."""
        self.stop()
        output, self.output = self.output, None
        return output

    @property
    def can_start(self) -> bool:
        """There is something to hear and a connection, and start() was not called yet."""
        return not self.started and self._mixer.current is not None and self.output.connected

    def start(self, *, paused: bool) -> None:
        """Let the output read the mixer. Only if can_start."""
        self.output.start(self._mixer)
        self.started = True
        if paused:
            self.output.pause()

    def pause(self) -> None:
        if self.started:  # else start() is told about the pause
            self.output.pause()

    def resume(self) -> None:
        if self.started:
            self.output.resume()

    def stop(self) -> None:
        if not self.started:
            return
        self.started = False
        try:
            self.output.stop()
        except Exception:
            logger.exception("stopping the output failed")

    def close_later(self, output: Output) -> None:
        """close() in the background."""
        task = asyncio.get_running_loop().create_task(self.close(output))
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    @staticmethod
    async def close(output: Output) -> None:
        try:
            async with asyncio.timeout(CLOSE_TIMEOUT):
                await output.close()
        except TimeoutError:
            logger.warning("the output did not close within %g s", CLOSE_TIMEOUT)
        except Exception:
            logger.exception("closing the output failed")
