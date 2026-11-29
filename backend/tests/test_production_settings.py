"""Phase 12 (contract section 2.4, file 2): the new production rules.

- P-1 (in the Settings validator): with APP_ENV=production every entry of
  CORS_ALLOWED_ORIGINS must be an https origin; "*" is refused; an empty
  setting stays allowed and means "CORS off".
- P-3 and P-4 (app/core/production_checks.py, a start-up check of the API and
  of the worker): with APP_ENV=production DATABASE_URL must not hold the
  placeholder "change-me", must not point at a local database, and must set
  sslmode=require, verify-ca or verify-full.
- PS-21 and PS-22 (added in the Phase 12 fix step, from the reviews): the API
  refuses a bad production URL before it opens any connection, and P-4 also
  checks the "host" and "hostaddr" items of the URL query and more local
  host forms.

The module app.core.production_checks is imported INSIDE each test that needs
it, never at the top of this file. So this file is collected before the
module exists, and each test fails for its own reason (contract 0.5).

No database is needed. Every settings variable is removed from the
environment first (conftest.py sets APP_ENV=test for the whole run), and
Settings are built with _env_file=None, so the owner's ".env" is never read.
Every secret and password is made while the test runs (secrets.token_...).
Every host is a reserved ".invalid" name, except the local hosts that the
rules must refuse. A failing comparison never prints a value: the checks on
messages are written as "assert (x in message) is False".
"""

import secrets
from typing import cast

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError

import app.main as app_main
from app.core.config import Settings
from app.database.guard import DatabaseModeError
from app.main import create_app, run_startup_tasks
from app.workers import startup
from app.workers.startup import StartupRefused

pytestmark = pytest.mark.usefixtures("restore_app_logging")

# The made-up managed database host of these tests (".invalid" is reserved and
# never resolves).
POOLER_HOST: str = "pooler.example.invalid"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every settings variable of the real environment for one test."""
    for field_name in Settings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)
        monkeypatch.delenv(field_name, raising=False)


def good_secret() -> str:
    """A random JWT secret of 64 characters, made for this test only."""
    return secrets.token_urlsafe(48)


def managed_url(password: str, *, host: str = POOLER_HOST, query: str = "") -> str:
    """A made-up session-pooler URL of the shape in deployment_guide 6.3."""
    return f"postgresql+psycopg://user:{password}@{host}:5432/postgres{query}"


def production(**values: object) -> Settings:
    """Production settings with a random secret, reading no ".env" file."""
    values.setdefault("jwt_secret_key", good_secret())
    return Settings(_env_file=None, app_env="production", **values)


def assert_no_value_in(message: str, *values: str) -> None:
    """Fail when the message repeats one of the values (without printing it)."""
    for value in values:
        assert (value in message) is False


# ---------------------------------------------------------------------
# PS-5: nothing changes outside production
# ---------------------------------------------------------------------
@pytest.mark.parametrize("app_env", ["development", "test"])
def test_ps5_no_production_problem_outside_production(app_env: str) -> None:
    from app.core.production_checks import production_problems, validate_production_settings

    # The default URL holds the placeholder password and the local host.
    default_settings = Settings(_env_file=None, app_env=app_env)
    local_settings = Settings(
        _env_file=None,
        app_env=app_env,
        database_url=managed_url(secrets.token_urlsafe(16), host="localhost"),
    )

    assert production_problems(default_settings) == []
    assert production_problems(local_settings) == []
    validate_production_settings(default_settings)


# ---------------------------------------------------------------------
# PS-10 to PS-13: P-1, CORS in production
# ---------------------------------------------------------------------
def test_ps10_a_wildcard_cors_setting_is_refused_in_production() -> None:
    with pytest.raises(ValidationError) as caught:
        production(cors_allowed_origins="*")

    assert "CORS_ALLOWED_ORIGINS" in str(caught.value)


@pytest.mark.parametrize(
    "origins",
    [
        "http://app.example.invalid",
        "https://app.example.invalid, http://web.example.invalid",
    ],
)
def test_ps11_a_plain_http_origin_is_refused_in_production(origins: str) -> None:
    with pytest.raises(ValidationError) as caught:
        production(cors_allowed_origins=origins)

    message = str(caught.value)
    assert "CORS_ALLOWED_ORIGINS" in message
    assert_no_value_in(message, "app.example.invalid", "web.example.invalid")


@pytest.mark.parametrize(
    "origin",
    [
        "https://app.example.invalid/path",
        "https://app.example.invalid?x=1",
        "https://app.example.invalid#part",
        "https://u:p@app.example.invalid",
        "https://*.example.invalid",
        "https://",
        "app.example.invalid",
    ],
    ids=["path", "query", "fragment", "user-and-password", "wildcard-host", "no-host", "no-scheme"],
)
def test_ps12_an_origin_with_a_path_query_fragment_or_user_is_refused_in_production(
    origin: str,
) -> None:
    with pytest.raises(ValidationError) as caught:
        production(cors_allowed_origins=origin)

    message = str(caught.value)
    assert "CORS_ALLOWED_ORIGINS" in message
    assert_no_value_in(message, "app.example.invalid", "u:p@")


@pytest.mark.parametrize(
    "origins",
    [
        "",
        "https://app.example.invalid",
        "https://app.example.invalid/",
        "https://app.example.invalid, https://web.example.invalid:8443",
    ],
    ids=["empty", "one", "one-with-slash", "two-with-port"],
)
def test_ps13_https_origins_and_an_empty_setting_are_accepted_in_production(
    origins: str,
) -> None:
    # Passes before the change too: a guard against an over-strict rule.
    settings = production(cors_allowed_origins=origins)

    assert settings.cors_allowed_origins == origins


# ---------------------------------------------------------------------
# PS-15 to PS-17: P-3 and P-4, the database URL in production
# ---------------------------------------------------------------------
def test_ps15_the_placeholder_database_password_is_a_production_problem() -> None:
    from app.core.production_checks import production_problems

    problems = production_problems(production())

    assert any("DATABASE_URL" in problem and "change-me" in problem for problem in problems)


def test_ps16_production_without_sslmode_is_one_problem() -> None:
    from app.core.production_checks import production_problems

    password = secrets.token_urlsafe(16)
    problems = production_problems(production(database_url=managed_url(password)))

    assert len(problems) == 1
    assert "sslmode" in problems[0]
    assert "DATABASE_URL" in problems[0]
    assert_no_value_in(problems[0], password, POOLER_HOST)


@pytest.mark.parametrize("mode", ["require", "verify-ca", "verify-full", "REQUIRE"])
def test_ps16_production_with_a_tls_sslmode_has_no_problem(mode: str) -> None:
    from app.core.production_checks import production_problems, validate_production_settings

    settings = production(
        database_url=managed_url(secrets.token_urlsafe(16), query=f"?sslmode={mode}")
    )

    assert production_problems(settings) == []
    validate_production_settings(settings)


@pytest.mark.parametrize("mode", ["disable", "allow", "prefer", ""])
def test_ps16_production_with_a_weak_sslmode_is_a_problem(mode: str) -> None:
    from app.core.production_checks import production_problems

    password = secrets.token_urlsafe(16)
    problems = production_problems(
        production(database_url=managed_url(password, query=f"?sslmode={mode}"))
    )

    assert len(problems) == 1
    assert "sslmode" in problems[0]
    assert_no_value_in(problems[0], password, POOLER_HOST)


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]", "LOCALHOST", "127.0.0.2"])
def test_ps17_a_local_database_host_is_a_production_problem(host: str) -> None:
    from app.core.production_checks import production_problems

    password = secrets.token_urlsafe(16)
    problems = production_problems(
        production(database_url=managed_url(password, host=host, query="?sslmode=require"))
    )

    assert len(problems) == 1
    assert "local database" in problems[0]
    assert "DATABASE_URL" in problems[0]
    assert_no_value_in(problems[0], password, host.strip("[]"))


def test_ps17_a_url_without_a_host_counts_as_a_local_database() -> None:
    # No host in the URL means the local socket of this computer.
    from app.core.production_checks import production_problems

    problems = production_problems(
        production(database_url="postgresql+psycopg:///causeway_traffic?sslmode=require")
    )

    assert len(problems) == 1
    assert "local database" in problems[0]


def test_ps17_the_compose_host_db_without_sslmode_gives_the_sslmode_problem() -> None:
    # There is no exception for the Compose service name "db".
    from app.core.production_checks import production_problems

    password = secrets.token_urlsafe(16)
    problems = production_problems(production(database_url=managed_url(password, host="db")))

    assert len(problems) == 1
    assert "sslmode" in problems[0]


def test_ps17_all_problems_are_reported_together() -> None:
    # The default URL: placeholder, local host and no sslmode.
    from app.core.production_checks import production_problems, validate_production_settings

    settings = production()
    problems = production_problems(settings)

    assert len(problems) == 3
    with pytest.raises(RuntimeError) as caught:
        validate_production_settings(settings)
    for problem in problems:
        assert problem in str(caught.value)


# ---------------------------------------------------------------------
# PS-18: the API start-up runs the check
# ---------------------------------------------------------------------
def test_ps18_the_api_start_up_stops_on_the_placeholder_url_in_production(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    # The URL names causeway_traffic, which the guard accepts in production,
    # and the engine cannot connect: before Phase 12 the start-up went on.
    purge_calls: list[Engine] = []
    monkeypatch.setattr(app_main, "purge_expired_refresh_tokens", purge_calls.append)

    with pytest.raises(RuntimeError) as caught:
        run_startup_tasks(unreachable_engine, production())

    assert "DATABASE_URL" in str(caught.value)
    assert purge_calls == []


def test_ps18_the_lifespan_stops_on_a_local_url_in_production(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    password = secrets.token_urlsafe(16)
    monkeypatch.setattr(app_main, "get_engine", lambda: unreachable_engine)
    application = create_app(
        production(database_url=managed_url(password, host="127.0.0.1", query="?sslmode=require"))
    )
    entered = False

    with pytest.raises(RuntimeError) as caught:
        with TestClient(application):
            entered = True

    assert entered is False
    assert "local database" in str(caught.value)
    assert_no_value_in(str(caught.value), password, "127.0.0.1")


# ---------------------------------------------------------------------
# PS-19: the worker start check runs it too (rule e)
# ---------------------------------------------------------------------
def test_ps19_the_worker_refuses_the_placeholder_url_in_production() -> None:
    with pytest.raises(StartupRefused) as caught:
        startup.check_collector_settings(production())

    assert "DATABASE_URL" in caught.value.message
    assert caught.value.exit_code == 2


def test_ps19_the_worker_refuses_a_local_url_in_production() -> None:
    password = secrets.token_urlsafe(16)
    settings = production(
        database_url=managed_url(password, host="localhost", query="?sslmode=require")
    )

    with pytest.raises(StartupRefused) as caught:
        startup.check_collector_settings(settings, needs_storage=False)

    assert "local database" in caught.value.message
    assert_no_value_in(caught.value.message, password, "localhost")


def test_ps19_the_worker_accepts_the_placeholder_url_in_development() -> None:
    startup.check_collector_settings(Settings(_env_file=None, app_env="development"))


def test_ps19_the_worker_accepts_a_managed_tls_url_in_production() -> None:
    settings = production(
        database_url=managed_url(secrets.token_urlsafe(16), query="?sslmode=require")
    )

    startup.check_collector_settings(settings, needs_storage=False)


# ---------------------------------------------------------------------
# PS-20: no message repeats the refused value, the host or the password
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("host", "query"),
    [
        (POOLER_HOST, ""),
        (POOLER_HOST, "?sslmode=disable"),
        ("localhost", "?sslmode=require"),
        ("127.0.0.1", ""),
    ],
)
def test_ps20_no_database_message_names_the_host_or_the_password(host: str, query: str) -> None:
    from app.core.production_checks import production_problems, validate_production_settings

    password = secrets.token_urlsafe(16)
    url = managed_url(password, host=host, query=query)
    settings = production(database_url=url)

    with pytest.raises(RuntimeError) as api_error:
        validate_production_settings(settings)
    with pytest.raises(StartupRefused) as worker_error:
        startup.check_collector_settings(settings, needs_storage=False)

    for message in [
        *production_problems(settings),
        str(api_error.value),
        worker_error.value.message,
    ]:
        assert_no_value_in(message, password, host, url, "postgresql+psycopg", "user:")


@pytest.mark.parametrize(
    "origin",
    [
        "http://app.example.invalid",
        "https://u:p@app.example.invalid",
        "https://app.example.invalid/x",
    ],
)
def test_ps20_the_cors_message_does_not_repeat_the_origin(origin: str) -> None:
    with pytest.raises(ValidationError) as caught:
        production(cors_allowed_origins=origin)

    message = str(caught.value)
    assert_no_value_in(message, origin, "app.example.invalid", "u:p")


# ---------------------------------------------------------------------
# PS-21 (Phase 12 fix step): the API refuses a bad production URL BEFORE it
# opens any database connection. Before the fix, check_database_mode opened
# one connection (and so sent the password to the host in the URL) before the
# production check refused the URL.
# ---------------------------------------------------------------------
class RecordingEngine:
    """A stand-in engine: it counts connect() calls and never reaches a database."""

    def __init__(self) -> None:
        self.connect_calls = 0

    def connect(self) -> object:
        self.connect_calls += 1
        raise OperationalError("connect", None, ConnectionRefusedError("made-up: no database"))


def bad_production_settings(kind: str, password: str) -> Settings:
    """Production settings whose DATABASE_URL has one kind of problem."""
    if kind == "placeholder":
        return production()
    if kind == "remote-without-sslmode":
        return production(database_url=managed_url(password))
    if kind == "local-host":
        return production(
            database_url=managed_url(password, host="127.0.0.1", query="?sslmode=require")
        )
    assert kind == "query-host-local"
    return production(database_url=managed_url(password, query="?sslmode=require&host=localhost"))


@pytest.mark.parametrize(
    "kind", ["placeholder", "remote-without-sslmode", "local-host", "query-host-local"]
)
def test_ps21_the_api_refuses_a_bad_production_url_before_any_connection(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    password = secrets.token_urlsafe(16)
    engine = RecordingEngine()
    purge_calls: list[object] = []
    monkeypatch.setattr(app_main, "purge_expired_refresh_tokens", purge_calls.append)

    with pytest.raises(RuntimeError) as caught:
        run_startup_tasks(cast(Engine, engine), bad_production_settings(kind, password))

    assert engine.connect_calls == 0
    assert purge_calls == []
    assert "DATABASE_URL" in str(caught.value)
    assert_no_value_in(str(caught.value), password, POOLER_HOST, "localhost", "127.0.0.1")


def test_ps21_the_refusal_is_a_database_mode_error() -> None:
    # The existing start-up tests expect DatabaseModeError when a production
    # start must not reach its database. The production URL refusal is one
    # kind of it (and still a RuntimeError).
    with pytest.raises(DatabaseModeError):
        run_startup_tasks(cast(Engine, RecordingEngine()), production())


def test_ps21_a_good_production_url_still_runs_the_guard_on_a_connection() -> None:
    # Passes before the fix too: the check must not skip the live guard.
    engine = RecordingEngine()
    settings = production(
        database_url=managed_url(secrets.token_urlsafe(16), query="?sslmode=require")
    )

    run_startup_tasks(cast(Engine, engine), settings)

    assert engine.connect_calls == 1


def test_ps21_a_production_url_naming_the_test_database_still_stops_in_the_guard() -> None:
    # Passes before the fix too: the name check of the guard comes first, so
    # this start stops with the guard's own error, before any connection.
    engine = RecordingEngine()
    settings = production(
        database_url=(
            f"postgresql+psycopg://user:{secrets.token_urlsafe(16)}@localhost:5432/"
            "causeway_traffic_test"
        )
    )

    with pytest.raises(DatabaseModeError) as caught:
        run_startup_tasks(cast(Engine, engine), settings)

    assert type(caught.value) is DatabaseModeError
    assert engine.connect_calls == 0


# ---------------------------------------------------------------------
# PS-22 (Phase 12 fix step): P-4 also reads the hosts that the driver really
# uses. A "host" or "hostaddr" item in the URL query replaces the host part
# when psycopg connects (SQLAlchemy passes the query to the driver). Also
# counted as local: 0.0.0.0 and "::", host.docker.internal, a name ending in
# ".localhost", the trailing-dot form "localhost." and a socket path.
# Private LAN addresses are NOT refused here: that is an owner decision.
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "query",
    [
        "?sslmode=require&host=localhost",
        "?sslmode=require&host=pooler2.example.invalid,127.0.0.1",
        "?sslmode=require&host=pooler2.example.invalid:5432&host=localhost:5432",
        "?sslmode=require&host=/var/run/postgresql",
        "?sslmode=require&hostaddr=127.0.0.1",
        "?sslmode=require&hostaddr=::1",
        "?sslmode=require&hostaddr=203.0.113.5,0.0.0.0",
    ],
    ids=[
        "query-host",
        "query-host-list",
        "query-host-twice",
        "query-socket-path",
        "query-hostaddr",
        "query-hostaddr-ipv6",
        "query-hostaddr-list",
    ],
)
def test_ps22_a_local_host_in_the_url_query_is_a_production_problem(query: str) -> None:
    from app.core.production_checks import production_problems

    password = secrets.token_urlsafe(16)
    problems = production_problems(production(database_url=managed_url(password, query=query)))

    assert len(problems) == 1
    assert "local database" in problems[0]
    assert_no_value_in(problems[0], password, POOLER_HOST, "localhost", "127.0.0.1", "/var/run")


@pytest.mark.parametrize(
    "host",
    [
        "0.0.0.0",
        "[::]",
        "host.docker.internal",
        "HOST.DOCKER.INTERNAL",
        "db.localhost",
        "localhost.",
    ],
)
def test_ps22_more_local_host_forms_are_a_production_problem(host: str) -> None:
    from app.core.production_checks import production_problems

    password = secrets.token_urlsafe(16)
    problems = production_problems(
        production(database_url=managed_url(password, host=host, query="?sslmode=require"))
    )

    assert len(problems) == 1
    assert "local database" in problems[0]
    assert_no_value_in(problems[0], password, host.strip("[]").lower())


@pytest.mark.parametrize(
    "query",
    [
        "?sslmode=require&host=pooler2.example.invalid",
        "?sslmode=require&host=pooler2.example.invalid,pooler3.example.invalid",
        "?sslmode=require&hostaddr=203.0.113.5",
    ],
    ids=["query-host-remote", "query-host-list-remote", "query-hostaddr-public"],
)
def test_ps22_remote_hosts_in_the_url_query_are_accepted(query: str) -> None:
    # Passes before the fix too: a guard against an over-strict rule.
    from app.core.production_checks import production_problems

    settings = production(database_url=managed_url(secrets.token_urlsafe(16), query=query))

    assert production_problems(settings) == []
