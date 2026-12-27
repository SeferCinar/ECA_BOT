"""One line per log entry on stdout, without secrets."""

import logging
import sys

from aiohttp import web
from aiohttp.http_exceptions import HttpProcessingError

from eca_bot.core.events import Event, EventBus
from eca_bot.core.redact import redact

# Their INFO is about every request and every gateway message.
_QUIET = ("disnake", "aiohttp")

logger = logging.getLogger("eca_bot.events")


class LineFormatter(logging.Formatter):
    """Only a traceback may take more than one line."""

    def __init__(self, *secrets: str) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")
        self._secrets = [secret for secret in secrets if secret]

    def formatMessage(self, record: logging.LogRecord) -> str:
        record.message = " ".join(record.message.splitlines())
        return super().formatMessage(record)

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        for secret in self._secrets:
            text = text.replace(secret, "...")
        return redact(text)


def use_utf8() -> None:
    """A redirected console on Windows would not be UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def set_up_logging(*secrets: str) -> None:
    """Send all logs to stdout. `secrets` are cut out wherever they show up."""
    use_utf8()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(LineFormatter(*secrets))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    logging.captureWarnings(True)
    for name in _QUIET:
        logging.getLogger(name).setLevel(logging.WARNING)
    hide_requests()


def hide_requests() -> None:
    """aiohttp quotes in its errors what it could not read, which can be anything that somebody
    sends: cookies too."""
    logging.getLogger("aiohttp.server").addFilter(_without_request)


def _without_request(record: logging.LogRecord) -> bool:
    """Leaves only the kind of such an error."""
    error = record.exc_info[1] if record.exc_info else None
    while error is not None:
        if isinstance(error, (HttpProcessingError, web.RequestPayloadError)):
            record.msg = f"{record.getMessage()}: {type(error).__name__}"
            record.args = record.exc_info = record.exc_text = None
            break
        error = error.__cause__ or error.__context__
    return True


def log_events(bus: EventBus) -> None:
    """Write every event of the bus to the log, at its level."""
    bus.subscribe(_log_event)


def _log_event(event: Event) -> None:
    if event.kind == "player_changed":
        return
    text = f"{event.kind}: {event.message}"
    details = event.data.get("error")
    if details and str(details) not in event.message:
        text += f" ({details})"
    logger.log(logging.getLevelNamesMapping()[event.level.upper()], "%s", text)
