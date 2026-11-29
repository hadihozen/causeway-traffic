"""Logging set-up of the backend, and the one helper that makes a request path safe to log.

Three rules decide everything in this file (Phase 3 contract, sections 3.3 and 6.5):

1. Only the logger named "app" is configured. Every module of the backend asks
   for its logger with get_logger(__name__), which gives names such as
   "app.services.auth", and all of them are children of "app". The root
   logger, "uvicorn" and "sqlalchemy" are never touched: raising
   "sqlalchemy.engine" to INFO would print every SQL statement together with
   its parameters, and those parameters are password hashes and token hashes.
2. Nothing is configured when this module is imported. configure_logging() is
   called once, at the start of the API (the lifespan in app/main.py), so a
   test that only imports the application changes no logging set-up.
3. A request path is written to a log line only through safe_path(). The path
   is chosen by whoever calls the API, so it is treated like any other
   untrusted text.

This file has the same name as Python's own "logging" module. That is safe:
"import logging" below still means the standard library, because Python 3
imports are absolute. The one thing to avoid is running a file of app/core/
as a script from inside that folder.
"""

import logging
import sys
import time
from typing import Final
from urllib.parse import quote

from app.core.config import Settings, get_settings

LOGGER_NAME: Final[str] = "app"

# "time level name message", for example:
# 2026-11-14 08:00:00,123 INFO app.main GET /api/v1/health -> 200 (2 ms)
LOG_FORMAT: Final[str] = "%(asctime)s %(levelname)s %(name)s %(message)s"

# The name given to the one handler this module creates. configure_logging()
# looks for it before adding a handler, which is what makes a second call
# harmless.
_HANDLER_NAME: Final[str] = "app-stream-handler"

# safe_path() never returns more than this many characters.
_MAX_PATH_LENGTH: Final[int] = 200


def configure_logging(settings: Settings | None = None) -> None:
    """Attach one stream handler to the logger "app" and set its level from settings.log_level.

    Safe to call twice: the handler is added only once, the level is simply
    set again. "settings" None means get_settings().
    """
    if settings is None:
        settings = get_settings()

    app_logger = logging.getLogger(LOGGER_NAME)
    app_logger.setLevel(settings.log_level)
    # Records keep travelling up to the root logger. Nothing is attached there
    # by this project, but pytest's "caplog" listens on the root logger, so the
    # tests can read every record the backend writes.
    app_logger.propagate = True

    if any(handler.get_name() == _HANDLER_NAME for handler in app_logger.handlers):
        return

    # A StreamHandler without an argument would also write to stderr; naming
    # it makes the destination visible. uvicorn shows stderr in its console.
    handler = logging.StreamHandler(sys.stderr)
    handler.set_name(_HANDLER_NAME)
    formatter = logging.Formatter(LOG_FORMAT)
    # Time in UTC, like every timestamp the backend stores. The default would
    # be the local time of the PC, which differs between the development
    # machine (Malaysia) and a hosted server.
    formatter.converter = time.gmtime
    handler.setFormatter(formatter)
    app_logger.addHandler(handler)


def get_logger(name: str) -> logging.Logger:
    """Return logging.getLogger(name). Every module calls get_logger(__name__)."""
    return logging.getLogger(name)


def safe_path(path: str) -> str:
    """Return a request path that is safe to write into a log line.

    The framework hands us the path percent-DECODED, so "%1b" in a URL arrives
    here as a real ESC character, which a console would obey (colours, cursor
    moves) and which could fake a second log line. quote() turns every
    character except letters, digits, "/", "_", ".", "-" and "~" back into its
    percent form, so the result is printable ASCII with no control character
    and no line break. errors="replace" makes a character that cannot be
    encoded become "?" instead of raising. The cut at 200 characters keeps a
    very long path from filling the log.
    """
    return quote(path, safe="/", errors="replace")[:_MAX_PATH_LENGTH]
