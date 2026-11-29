"""The API application: what "uvicorn app.main:app" serves.

Start it from the project root with the virtual environment active:

    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

and open http://127.0.0.1:8000/docs for the interactive documentation.

Two moments are kept apart on purpose (Phase 3 contract, section 3.6):

- BUILDING the application (create_app, which also runs when this module is
  imported) connects to nothing and configures no logging. So a test, or a
  tool that only wants the list of endpoints, can import this module while
  PostgreSQL is stopped.
- STARTING the application (the "lifespan" function, which uvicorn runs once
  before the first request) sets up logging and runs the start-up tasks:
    1. check the JWT settings,
    2. run the database-mode guard, which stops the process when it is
       connected to the wrong database (for example APP_ENV=development
       pointing at the test database). Its first step reads only the
       database name in the URL and opens no connection,
    3. with APP_ENV=production only, check the database URL (Phase 12,
       app/core/production_checks.py): no placeholder password, no local
       database, and sslmode=require (or verify-ca, verify-full). This runs
       after the name check of step 2 and BEFORE the guard opens its
       connection, so a refused URL never receives the password. A problem
       stops the process, also while PostgreSQL cannot be reached,
    4. delete expired refresh tokens.
  If PostgreSQL is down the API still starts: GET /health answers, and
  GET /health/database says 503 until the database is back. A connection
  attempt gives up after DATABASE_CONNECT_TIMEOUT_SECONDS, so "down" is
  noticed within seconds.

Two settings sources: the settings given to create_app() are used by
GET /health, by CORS and by the start-up tasks. Tokens and the database engine
always use get_settings(). In a normal run both are the same object.

One worker process. The API is meant to be run as ONE process (no
"--workers N"). Each worker process would have its own connection pool, its
own limit on parallel password hashes and its own waiting line, so every
number stated in this backend is "per worker process". With "--workers" a
start-up that the guard stops must also be read from the log: uvicorn's
parent process then ends with exit code 0.
"""

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Final

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine, event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1.router import api_router
from app.core.config import Settings, database_name_from_url, get_settings
from app.core.errors import (
    describe_exception,
    internal_error_response,
    register_exception_handlers,
)
from app.core.logging import configure_logging, get_logger, safe_path
from app.core.production_checks import validate_production_settings
from app.core.request_limits import RequestLimitsMiddleware, new_request_gate
from app.core.security import validate_security_settings
from app.database.guard import (
    assert_database_matches_mode,
    assert_database_name_matches_mode,
)

# Imported as a module-level name on purpose: the lifespan calls
# "get_engine()" through this name, so a test can put another engine in its
# place with monkeypatch.setattr("app.main.get_engine", ...).
from app.database.session import get_engine
from app.repositories import refresh_tokens as refresh_tokens_repo

logger = get_logger(__name__)

# How long one attempt to open a database connection may take. Without a
# limit the database driver waits 130 seconds for a PostgreSQL that is
# stopped (measured on the development PC): the API then needed over two
# minutes to start, and GET /health/database over two minutes to say 503.
DATABASE_CONNECT_TIMEOUT_SECONDS: Final[int] = 5


# ---------------------------------------------------------------------
# Start-up tasks
# ---------------------------------------------------------------------
def _add_connect_timeout(
    dialect: Any, connection_record: Any, cargs: list[Any], cparams: dict[str, Any]
) -> None:
    """Give a new database connection a connect timeout, unless it already has one.

    SQLAlchemy calls this just before it asks the driver for a new connection;
    "cparams" are the keyword arguments the driver will receive. setdefault()
    keeps a "connect_timeout" that was written into the database URL itself.
    """
    cparams.setdefault("connect_timeout", DATABASE_CONNECT_TIMEOUT_SECONDS)


def limit_connect_time(engine: Engine) -> None:
    """Make every new connection of this engine give up after a few seconds.

    Since Phase 4 the engine of app/database/session.py already has a connect
    timeout of its own (the worker needs it too); this listener is kept as a
    second line for an engine that was built elsewhere. SQLAlchemy's
    "do_connect" event is the documented way to add a connection argument
    from outside. Calling this twice for one engine adds the listener only
    once.
    """
    if not event.contains(engine, "do_connect", _add_connect_timeout):
        event.listen(engine, "do_connect", _add_connect_timeout)


def database_name_for_log(settings: Settings) -> str:
    """Return the NAME of the active database for the start-up log line.

    Only the name: not the user, the host or the rest of the URL. The
    "password hidden" form of a URL hides the password part only, so a
    password that was given as "?password=..." or that contains an unescaped
    "@" would still be printed with it.
    """
    try:
        name = database_name_from_url(settings.active_database_url)
    except ValueError:
        name = None
    return name if name else "<no database name in the URL>"


def check_database_name_in_url(settings: Settings) -> None:
    """Step 1 of the database-mode guard: the database NAME written in the URL.

    Opens no connection. A URL that names the wrong database stops the API
    even while PostgreSQL is down. A URL without a database name passes here;
    step 2 of check_database_mode then decides on a live connection. Raises
    DatabaseModeError.
    """
    name_in_url = database_name_from_url(settings.active_database_url)
    if name_in_url is not None:
        assert_database_name_matches_mode(name_in_url, settings)


def check_database_mode(engine: Engine, settings: Settings) -> str | None:
    """Run the database-mode guard and return the name of the connected database.

    Returns None when the database cannot be reached; that is logged as a
    warning and the API starts all the same. Raises DatabaseModeError when the
    name in the URL or the connected database does not match the mode; that
    error is not caught anywhere, so the process stops.
    """
    # Step 1, without any connection: the database name written in the URL.
    check_database_name_in_url(settings)

    # Step 2: ask PostgreSQL itself which database the connection reached.
    try:
        with engine.connect() as connection:
            database_name = assert_database_matches_mode(connection, settings)
    except SQLAlchemyError as exc:
        # The database is down, refuses the password or does not exist. Only
        # the class name is logged: the driver's message names host and user.
        logger.warning(
            "the database could not be reached at start-up (%s); the database-mode guard "
            "did not run on a live connection and will not be re-run while this process lives",
            describe_exception(exc),
        )
        return None

    logger.info(
        "database-mode guard passed: connected to '%s' in mode '%s'",
        database_name,
        settings.database_mode,
    )
    return database_name


def purge_expired_refresh_tokens(engine: Engine, *, now: datetime | None = None) -> int | None:
    """Delete the refresh tokens that have expired, in a session and transaction of its own.

    Returns the number of deleted rows, or None when it failed. A failure is
    logged as a warning and never raised: this is housekeeping, and the API
    must start without it. No rule depends on it either, because the expiry
    of a token is checked again on every refresh.
    """
    try:
        with Session(engine) as session:
            deleted = refresh_tokens_repo.purge_expired(session, now=now or datetime.now(UTC))
            # Without this commit the DELETE would be rolled back when the
            # session closes, and nothing would ever be removed.
            session.commit()
    except Exception as exc:
        logger.warning(
            "expired refresh tokens could not be deleted at start-up (%s)",
            describe_exception(exc),
        )
        return None

    logger.info("deleted %d expired refresh token(s) at start-up", deleted)
    return deleted


def run_startup_tasks(engine: Engine, settings: Settings) -> None:
    """Run the four start-up tasks in order. Called by the lifespan.

    validate_security_settings, check_database_name_in_url,
    validate_production_settings and check_database_mode may raise; the error
    then leaves the lifespan, uvicorn prints "Application startup failed" and
    the process exits.

    Order of the database checks (Phase 12 fix step):
    1. the name check of the guard, without a connection (so a production
       URL that names the test database still stops with the guard's own
       DatabaseModeError);
    2. the production URL check, without a connection. It raises
       ProductionDatabaseError, a kind of DatabaseModeError. It comes BEFORE
       any connection, so a refused URL never receives the password, and a
       wrong production URL stops the API also while the database is down;
    3. check_database_mode, which repeats the name check (it opens no
       connection) and then runs the guard on a live connection.
    """
    validate_security_settings(settings)
    check_database_name_in_url(settings)
    validate_production_settings(settings)
    database_name = check_database_mode(engine, settings)
    if database_name is None:
        # No second connection attempt: the database did not answer a moment ago.
        logger.info("the clean-up of expired refresh tokens was skipped: no database connection")
        return
    purge_expired_refresh_tokens(engine)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Run once when the server starts (before "yield") and once when it stops (after)."""
    settings: Settings = application.state.settings
    configure_logging(settings)
    # Only the database NAME is logged, never the URL (see database_name_for_log).
    logger.info(
        "API starting: app_env=%s database_mode=%s database=%s",
        settings.app_env,
        settings.database_mode,
        database_name_for_log(settings),
    )
    engine = get_engine()
    limit_connect_time(engine)
    run_startup_tasks(engine, settings)
    # The waiting line of app/core/request_limits.py. It is created here, and
    # not in create_app(), because it belongs to the event loop that is
    # running now, the one that will serve the requests.
    application.state.request_gate = new_request_gate()
    yield
    application.state.request_gate = None
    # Nothing else to do at shutdown. The engine is not disposed here: the
    # tests share one engine across several applications.


# ---------------------------------------------------------------------
# The HTTP middleware
# ---------------------------------------------------------------------
async def log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Time the request, write one log line for it, and catch anything unhandled.

    The line holds the method, the safe path, the status and the duration.
    The query string, the headers and the body are never logged: they can
    carry tokens and passwords.

    If the rest of the application raises an error that no handler knows,
    it is turned into the standard 500 answer here, so the server never
    prints the error's message. (An error raised AFTER the answer was sent,
    for example while the request's database session is closed, cannot be
    seen here any more; RequestLimitsMiddleware catches that one.)
    """
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        response = internal_error_response(request, exc)
    duration_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "%s %s -> %d (%.0f ms)",
        request.method,
        safe_path(request.url.path),
        response.status_code,
        duration_ms,
    )
    return response


# ---------------------------------------------------------------------
# The application
# ---------------------------------------------------------------------
def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application. "settings" None means get_settings(). Connects to nothing."""
    if settings is None:
        settings = get_settings()

    application = FastAPI(
        title="Causeway Traffic Prediction API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.settings = settings
    register_exception_handlers(application)

    application.middleware("http")(log_request)

    # The body-size limit, the waiting line and the catch for late errors
    # (app/core/request_limits.py). Added after log_request, so it is the
    # layer outside it: a request that is refused or still waiting has not
    # reached the logging middleware yet.
    application.add_middleware(RequestLimitsMiddleware)

    # CORS is added AFTER the middlewares above. The middleware added last is
    # the outermost layer, so error answers pass through it too and also get
    # the CORS headers. allow_credentials is False because the API uses no
    # cookies. With an empty CORS_ALLOWED_ORIGINS nothing is added and no
    # browser origin may call the API; the Android app is not a browser and
    # does not need CORS.
    allowed_origins = settings.cors_allowed_origins_list
    if allowed_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

    application.include_router(api_router)
    return application


app: FastAPI = create_app()
