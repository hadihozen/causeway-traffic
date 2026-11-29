"""Database engine and sessions.

An "engine" is SQLAlchemy's connection pool for one database. A "session" is
one unit of work on top of it: it borrows a connection, runs statements and
ends with a commit or a rollback.

Which database is used is decided in one place only,
"Settings.active_database_url" (app/core/config.py): the test database when
APP_ENV=test, the demonstration database when DEMO_MODE=true, otherwise the
real one.

Importing this module does not connect to anything and does not need a running
database. The engine is created on the first call of get_engine(), and even
then PostgreSQL is contacted only when the first statement is executed.

This module does not call the database-mode guard (app/database/guard.py).
The guard is called once by each program at its start: the API, the worker,
Alembic's env.py and every ML script.

Since Phase 4 every new connection of the engine gives up after
DATABASE_CONNECT_TIMEOUT_SECONDS when PostgreSQL does not answer, so the API,
the worker and every script notice a stopped database within seconds.

Status: written without being run. The Phase 2 tests are its first check.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

# How long one attempt to open a database connection may take. Without a limit
# the database driver waited about 130 seconds for a PostgreSQL that was
# stopped (measured on the development PC in Phase 3).
DATABASE_CONNECT_TIMEOUT_SECONDS: Final[int] = 5

# One engine and one session factory per process. The lock matters in the API,
# where requests run in several threads and two of them could otherwise each
# create an engine at the same moment. It is re-entrant because
# get_sessionmaker() calls get_engine() while it holds the lock.
_lock = threading.RLock()
_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _add_connect_timeout(
    dialect: Any, connection_record: Any, cargs: list[Any], cparams: dict[str, Any]
) -> None:
    """Give a new connection a connect timeout, unless the URL already sets one."""
    # SQLAlchemy calls this just before it asks the driver for a new
    # connection; "cparams" are the keyword arguments the driver will get.
    # setdefault() keeps a "connect_timeout" written into the database URL.
    cparams.setdefault("connect_timeout", DATABASE_CONNECT_TIMEOUT_SECONDS)


def get_engine() -> Engine:
    """Return the process-wide engine, creating it on the first call."""
    global _engine
    with _lock:
        if _engine is None:
            # pool_pre_ping tests a pooled connection before handing it out, so
            # a connection that died while idle (for example after
            # "docker compose restart db") is replaced instead of failing the
            # next request.
            _engine = create_engine(get_settings().active_database_url, pool_pre_ping=True)
            event.listen(_engine, "do_connect", _add_connect_timeout)
        return _engine


def get_sessionmaker() -> sessionmaker[Session]:
    """Return the process-wide session factory, bound to get_engine()."""
    global _session_factory
    with _lock:
        if _session_factory is None:
            _session_factory = sessionmaker(bind=get_engine())
        return _session_factory


def get_db() -> Iterator[Session]:
    """Yield one session for one API request and always close it afterwards.

    Used as a FastAPI dependency: "db: Session = Depends(get_db)". The code
    that receives the session decides when to commit. Closing a session that
    still has uncommitted changes rolls them back, so a request that fails
    half-way leaves nothing behind.
    """
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Give the worker and scripts a session that commits itself.

    Use it as "with session_scope() as session:". The block is one
    transaction: it is committed when the block ends normally and rolled back
    when the block raises, and the session is closed in both cases.
    """
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_engine() -> None:
    """Close all pooled connections and forget the engine and the session factory.

    For tests: after a test changes the settings (and calls
    "get_settings.cache_clear()"), this makes the next get_engine() build a
    new engine from the new settings.
    """
    global _engine, _session_factory
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None
