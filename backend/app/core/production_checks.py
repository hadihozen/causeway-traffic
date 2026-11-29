"""Start-up rules for APP_ENV=production on the database URL (Phase 12, P-3 and P-4).

Why a start-up check and not a rule in the Settings validator: many existing
tests build production settings with the default URL (placeholder password,
host 127.0.0.1, no sslmode). A validator rule would refuse all of them. So
these rules run when a process STARTS:

- the API: in run_startup_tasks (app/main.py), after the name check of the
  database-mode guard and BEFORE any database connection (so a refused URL
  never receives the password);
- the worker: in check_collector_settings (app/workers/startup.py), rule e,
  used by the scheduler and the backfill and audit commands.

- Alembic: in run_migrations_online (backend/alembic/env.py), on the URL it
  is about to use and BEFORE it opens a connection (added 26 November 2026).
  Offline mode (--sql) opens no connection and is not checked.

NOT called by: the computer-vision, forecast and ML commands
(prepare_cv_command, forecast_startup, ml_startup). Run those only against the
database that "alembic current" and the database name have confirmed (the
owner's runbook).

The rules, only when APP_ENV=production:

- P-3: DATABASE_URL must not contain the placeholder "change-me". The default
  URL holds it, so this also catches a DATABASE_URL that was never set.
- P-4: DATABASE_URL must not point at a local database, and it must set
  sslmode=require, verify-ca or verify-full. This stops a production process
  on the development PC from using the local database through the ".env"
  fallback. "Local" is: no host (the local socket), a socket path,
  "localhost" and every name ending in ".localhost" (also with a trailing
  dot), host.docker.internal and gateway.docker.internal, every loopback
  address and the "any" addresses 0.0.0.0 and ::. The hosts checked are the
  ones the driver really uses: a "host" item in the URL query replaces the
  host part (SQLAlchemy passes the query to psycopg), so every item of
  "host" and of "hostaddr" is checked. Private LAN addresses are NOT counted
  as local (an open owner decision).

Every message names the variable DATABASE_URL. No message repeats the URL,
the host, the user or the password.
"""

import ipaddress
from typing import Final

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import PLACEHOLDER_MARKER, Settings
from app.database.guard import DatabaseModeError

# The sslmode values that make the driver use TLS (libpq documentation).
TLS_SSL_MODES: Final[frozenset[str]] = frozenset({"require", "verify-ca", "verify-full"})

PLACEHOLDER_PROBLEM: Final[str] = (
    f"DATABASE_URL still contains the placeholder '{PLACEHOLDER_MARKER}'. "
    "Set the production database URL in the host's settings."
)
LOCAL_DATABASE_PROBLEM: Final[str] = (
    "DATABASE_URL points at a local database while APP_ENV=production. "
    "Production uses the managed database."
)
SSLMODE_PROBLEM: Final[str] = (
    "DATABASE_URL must set sslmode=require (or verify-ca, verify-full) when APP_ENV=production."
)
UNREADABLE_PROBLEM: Final[str] = "DATABASE_URL is not a valid database URL."


# Names of the Docker host as seen from inside a container: the PC itself.
DOCKER_HOST_NAMES: Final[frozenset[str]] = frozenset(
    {"host.docker.internal", "gateway.docker.internal"}
)


class ProductionDatabaseError(DatabaseModeError):
    """A production DATABASE_URL that must not be used (P-3, P-4).

    A kind of DatabaseModeError (and so of RuntimeError): like the guard's own
    error, it means "this process must not use this database", and it is
    raised before any connection is opened.
    """


def _is_local_host(host: str | None) -> bool:
    """True when this host means this computer (see P-4 in the module docstring)."""
    if host is None:
        return True
    name = host.strip().strip("[]").lower()
    if not name or name.startswith(("/", "@")):
        # Empty: the driver's default (the local socket). "/...": a socket folder.
        return True
    name = name.rstrip(".")
    if name == "localhost" or name.endswith(".localhost") or name in DOCKER_HOST_NAMES:
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return address.is_loopback or address.is_unspecified


def _query_items(value: object) -> list[str]:
    """Every item of one URL query value: a text may hold a comma-separated list,
    and SQLAlchemy gives a tuple when the name appears more than once."""
    values = value if isinstance(value, tuple) else (value,)
    items: list[str] = []
    for one in values:
        if isinstance(one, str):
            items.extend(one.split(","))
    return items


def _without_port(item: str) -> str:
    """The host of "host", "host:port", "[ipv6]:port" or a bare IPv6 address."""
    item = item.strip()
    if item.startswith("["):
        return item[1:].split("]", 1)[0]
    if item.count(":") == 1:
        return item.split(":", 1)[0]
    return item


def _hosts_used(url: URL) -> list[str | None]:
    """The hosts the driver will use: the query "host" items replace the host
    part; every "hostaddr" item is a numeric address that is used as well."""
    query_hosts = [_without_port(item) for item in _query_items(url.query.get("host"))]
    hosts: list[str | None] = list(query_hosts) if query_hosts else [url.host]
    hosts.extend(item.strip() for item in _query_items(url.query.get("hostaddr")))
    return hosts


def _sslmode(query_value: object) -> str:
    """The sslmode of a URL query, lower-cased; "" when it is missing.

    SQLAlchemy gives a text for one value and a tuple when the name appears
    more than once. Then the LAST value is the one the driver uses.
    """
    if isinstance(query_value, tuple):
        query_value = query_value[-1] if query_value else ""
    if not isinstance(query_value, str):
        return ""
    return query_value.strip().lower()


def production_problems(settings: Settings) -> list[str]:
    """Return what is wrong with the production database URL; [] when nothing is.

    Pure: no connection, no file, no log. Returns [] unless APP_ENV=production.
    """
    if settings.app_env != "production":
        return []
    return production_url_problems(settings.database_url)


def production_url_problems(url_text: str) -> list[str]:
    """Return what is wrong with this URL as a production database URL.

    Pure: no connection, no file, no log. The caller decides that the process
    runs in production (Alembic checks the URL it will really use, which a
    caller may have set instead of DATABASE_URL).
    """
    problems: list[str] = []
    if PLACEHOLDER_MARKER in url_text:
        problems.append(PLACEHOLDER_PROBLEM)

    try:
        url = make_url(url_text)
    except (ArgumentError, ValueError):
        # The Settings validator refuses such a URL already; kept for safety.
        problems.append(UNREADABLE_PROBLEM)
        return problems

    if any(_is_local_host(host) for host in _hosts_used(url)):
        problems.append(LOCAL_DATABASE_PROBLEM)
    if _sslmode(url.query.get("sslmode", "")) not in TLS_SSL_MODES:
        problems.append(SSLMODE_PROBLEM)
    return problems


def validate_production_settings(settings: Settings) -> None:
    """Raise ProductionDatabaseError (a RuntimeError) with every problem when the
    production database URL is not safe. Opens no connection."""
    problems = production_problems(settings)
    if problems:
        raise ProductionDatabaseError(" ".join(problems))


def validate_production_database_url(url_text: str) -> None:
    """Raise ProductionDatabaseError when this URL is not a safe production
    database URL. Opens no connection; the message holds no part of the URL."""
    problems = production_url_problems(url_text)
    if problems:
        raise ProductionDatabaseError(" ".join(problems))
