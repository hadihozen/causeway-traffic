"""Tests of what the API does when it starts: the guard, the token clean-up, logging.

The start-up ("lifespan") of the application runs when a test client is used
in a "with" block:

    with TestClient(create_app()) as started_client:
        ...

Inside the block the application has started; an error raised by the start-up
comes out of the "with" line itself, which is how uvicorn would stop too.

The engine the start-up uses is replaced through "app.main.get_engine":
- "unreachable_engine" stands for "PostgreSQL is down",
- "db_engine" / "migrated_engine" are the real test database.

A "Settings object for another mode" is built with Settings(_env_file=None,
...), as the Phase 2 tests do. Such settings change only what the start-up
tasks, GET /health and CORS see. They never change how tokens are signed or
which database a request uses.

Two tests here commit for real, on connections of their own, because only a
second connection can prove that the clean-up was committed. Each removes its
rows again in a "finally" block.

Every test in this file uses the fixture "restore_app_logging": the start-up
configures the logger "app", and that must not change what later tests see.
"""

import asyncio
import logging
import secrets
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, delete, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

import app.main as app_main
from app.core.config import TEST_DATABASE_NAME, Settings
from app.core.logging import LOGGER_NAME, configure_logging
from app.core.request_limits import MAX_REQUESTS_IN_APP
from app.database.guard import DatabaseModeError
from app.main import (
    check_database_mode,
    create_app,
    purge_expired_refresh_tokens,
    run_startup_tasks,
)
from app.models import RefreshToken, User
from tests import factories
from tests.api_fixtures import api_url, assert_error

# The "db" mark is on each test that needs PostgreSQL, not on the whole module:
# the tests without it use no database and must also run while PostgreSQL is
# stopped (conftest.py skips every test marked "db" in that case).
pytestmark = pytest.mark.usefixtures("restore_app_logging")


def settings_for(app_env: str, *, demo_mode: bool = False, **values: object) -> Settings:
    """Build a Settings object for one mode, without reading the ".env" file."""
    if app_env == "production":
        # Production refuses the placeholder secret of ".env.example", so a
        # random one is made here (64 characters, long enough for the start-up
        # check). It is used for nothing else.
        values.setdefault("jwt_secret_key", secrets.token_urlsafe(48))
    return Settings(_env_file=None, app_env=app_env, demo_mode=demo_mode, **values)


def use_engine(monkeypatch: pytest.MonkeyPatch, engine: Engine) -> None:
    """Make the application's start-up use this engine."""
    monkeypatch.setattr(app_main, "get_engine", lambda: engine)


def warning_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the captured records of level WARNING."""
    return [record for record in caplog.records if record.levelno == logging.WARNING]


def commit_user_with_two_tokens(engine: Engine, now: datetime) -> tuple[uuid.UUID, str, str]:
    """Really commit a user with one expired and one valid refresh token.

    Returns (user id, hash of the expired token, hash of the valid token). The
    caller removes the user again with remove_user(); the tokens go with it.
    """
    with Session(engine) as setup:
        user = factories.make_user(setup)
        # Both columns are moved into the past: the table requires
        # expires_at > created_at.
        expired = factories.make_refresh_token(
            setup,
            user_id=user.id,
            created_at=now - timedelta(days=61),
            expires_at=now - timedelta(days=1),
        )
        valid = factories.make_refresh_token(setup, user_id=user.id)
        result = (user.id, expired.token_hash, valid.token_hash)
        setup.commit()
    return result


def stored_token_hashes(engine: Engine, token_hashes: list[str]) -> set[str]:
    """Return which of these token hashes are stored, as a NEW connection sees it."""
    with engine.connect() as connection:
        statement = select(RefreshToken.token_hash).where(RefreshToken.token_hash.in_(token_hashes))
        return set(connection.execute(statement).scalars())


def remove_user(engine: Engine, user_id: uuid.UUID) -> None:
    """Delete one committed user; the foreign keys remove its tokens with it."""
    with engine.begin() as connection:
        connection.execute(delete(User).where(User.id == user_id))


# ---------------------------------------------------------------------
# check_database_mode: the guard at API start
# ---------------------------------------------------------------------
@pytest.mark.db
def test_guard_returns_the_name_of_the_test_database(
    db_engine: Engine, app_settings: Settings
) -> None:
    # Rule (contract 3.6): check_database_mode returns the name of the connected database when
    # it fits the mode.
    assert check_database_mode(db_engine, app_settings) == TEST_DATABASE_NAME


@pytest.mark.db
@pytest.mark.parametrize(
    ("app_env", "demo_mode"),
    [
        pytest.param("development", False, id="development, real data"),
        pytest.param("development", True, id="development, demonstration mode"),
        pytest.param("production", False, id="production"),
    ],
)
def test_guard_stops_every_mode_that_does_not_match_the_connected_database(
    db_engine: Engine, app_env: str, demo_mode: bool
) -> None:
    # Rule (roadmap, Phase 3 exit checklist): each mismatch of mode and database raises
    # DatabaseModeError. The only database contacted is the test database.
    # The engine is connected to causeway_traffic_test; none of these modes
    # may use that database.
    settings = settings_for(app_env, demo_mode=demo_mode)

    with pytest.raises(DatabaseModeError):
        check_database_mode(db_engine, settings)


def test_guard_returns_none_and_warns_when_the_database_is_down(
    unreachable_engine: Engine, app_settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 3.6, lifespan step 2c): a database that cannot be reached is a WARNING
    # with the class name only and the result None; the API may start.
    caplog.set_level(logging.DEBUG, logger="app")

    # No exception: the API must be able to start while PostgreSQL is stopped.
    assert check_database_mode(unreachable_engine, app_settings) is None

    warnings_logged = warning_records(caplog)
    assert len(warnings_logged) == 1
    assert "OperationalError" in warnings_logged[0].getMessage()
    # The driver's own message, which names host and user, is not logged.
    assert "127.0.0.1" not in caplog.text
    assert "nobody" not in caplog.text


def test_guard_checks_the_name_in_the_url_before_it_connects(unreachable_engine: Engine) -> None:
    # Rule (contract 3.6, lifespan step 2a): the database name in the URL is checked without a
    # connection.
    # Real mode, but DATABASE_URL names the test database. With this engine a
    # connection attempt can only end as "database down" (a warning and None),
    # so a DatabaseModeError proves the URL was checked without connecting.
    settings = settings_for(
        "development",
        database_url=f"postgresql+psycopg://nobody@127.0.0.1:1/{TEST_DATABASE_NAME}",
    )

    with pytest.raises(DatabaseModeError):
        check_database_mode(unreachable_engine, settings)


# A URL for the port on which nothing listens. It has no password, so it may
# appear in a test report.
NOWHERE_URL: str = "postgresql+psycopg://nobody@127.0.0.1:1/"


@pytest.mark.parametrize(
    ("app_env", "url_variable", "database_name"),
    [
        pytest.param("development", "database_url", "causeway_traffic_test", id="real-names-test"),
        pytest.param("production", "database_url", "causeway_traffic_test", id="prod-names-test"),
        pytest.param("test", "test_database_url", "causeway_traffic", id="test-names-real"),
        pytest.param("test", "test_database_url", "postgres", id="test-names-postgres"),
    ],
)
def test_guard_stops_a_url_that_names_the_wrong_database_while_postgresql_is_down(
    unreachable_engine: Engine, app_env: str, url_variable: str, database_name: str
) -> None:
    # Rule (contract 3.6, lifespan step 2a): the database NAME written in the
    # active URL is checked against the mode before any connection is tried,
    # so a wrong URL stops the API even while PostgreSQL is down. No database
    # is contacted here: the engine points at a closed port, and with it a
    # connection attempt could only end as a warning and None.
    settings = settings_for(app_env, **{url_variable: NOWHERE_URL + database_name})

    with pytest.raises(DatabaseModeError) as caught:
        check_database_mode(unreachable_engine, settings)

    # The message names the database and the variable to correct, never the
    # URL (a real URL holds the password).
    message = str(caught.value)
    assert database_name in message
    assert "nobody" not in message
    assert "127.0.0.1" not in message
    assert "postgresql+psycopg" not in message


def test_guard_passes_a_url_with_the_right_name_on_to_the_connection_check(
    unreachable_engine: Engine,
) -> None:
    # Rule (contract 3.6, lifespan steps 2a to 2c): a URL whose name fits the
    # mode is not refused by the first step; the live check then decides.
    # With PostgreSQL "down" that ends as None (a warning), not as an error.
    settings = settings_for("test", test_database_url=NOWHERE_URL + TEST_DATABASE_NAME)

    assert check_database_mode(unreachable_engine, settings) is None


def test_demo_mode_with_production_is_refused_by_the_settings() -> None:
    # Rule (roadmap, Phase 3 exit checklist): DEMO_MODE=true with APP_ENV=production is
    # refused; the settings object cannot be built.
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="production",
            demo_mode=True,
            jwt_secret_key=secrets.token_urlsafe(48),
        )


def test_demo_mode_with_production_is_refused_when_it_comes_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rule (roadmap, Phase 3 exit checklist): DEMO_MODE=true together with
    # APP_ENV=production is refused. Here the two values arrive the way a
    # real process receives them, as environment variables, and the settings
    # object cannot even be built, so no application and no connection can
    # exist in that combination. monkeypatch puts the variables back after
    # the test, and the cached settings of this test run are not touched.
    throw_away_secret = secrets.token_urlsafe(48)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("JWT_SECRET_KEY", throw_away_secret)

    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None)

    message = str(caught.value)
    assert "DEMO_MODE" in message
    # The error must not repeat a rejected value. Only the result of the
    # comparison is asserted, so a failure cannot print the text either.
    secret_was_shown = throw_away_secret in message
    assert not secret_was_shown


# ---------------------------------------------------------------------
# purge_expired_refresh_tokens: the clean-up at API start
# ---------------------------------------------------------------------
def test_purge_returns_none_and_warns_when_the_database_is_down(
    unreachable_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 3.6, RT-17): a failure of the start-up clean-up is logged as a WARNING
    # and never raised.
    caplog.set_level(logging.DEBUG, logger="app")

    assert purge_expired_refresh_tokens(unreachable_engine) is None

    warnings_logged = warning_records(caplog)
    assert len(warnings_logged) == 1
    assert "OperationalError" in warnings_logged[0].getMessage()
    assert "127.0.0.1" not in caplog.text
    assert "nobody" not in caplog.text


@pytest.mark.db
def test_purge_really_deletes_the_expired_rows_and_only_those(migrated_engine: Engine) -> None:
    # Rule (contract 3.6, RT-17, T-6): the clean-up commits its own transaction and removes
    # the expired rows only. A NEW connection looks at the result.
    # A real-commit test: the rows are committed, the function is called, and
    # a NEW connection looks at the result. It is the only test that fails
    # when the function forgets session.commit().
    now = datetime.now(UTC)
    user_id: uuid.UUID | None = None
    try:
        user_id, expired_hash, valid_hash = commit_user_with_two_tokens(migrated_engine, now)

        deleted = purge_expired_refresh_tokens(migrated_engine, now=now)

        # "At least 1": the function works on the whole table, and this test
        # must not depend on what another real-commit test left behind.
        assert deleted is not None
        assert deleted >= 1
        assert stored_token_hashes(migrated_engine, [expired_hash, valid_hash]) == {valid_hash}
    finally:
        if user_id is not None:
            remove_user(migrated_engine, user_id)


@pytest.mark.db
def test_startup_runs_the_purge_after_the_guard(
    monkeypatch: pytest.MonkeyPatch, migrated_engine: Engine
) -> None:
    # Rule (contract 3.6): the lifespan runs the clean-up after the guard passed.
    # The same through the whole start-up: after the application has started,
    # the expired row is gone and the valid one is still there.
    use_engine(monkeypatch, migrated_engine)
    now = datetime.now(UTC)
    user_id: uuid.UUID | None = None
    try:
        user_id, expired_hash, valid_hash = commit_user_with_two_tokens(migrated_engine, now)

        with TestClient(create_app()) as started_client:
            assert started_client.get(api_url("/health")).status_code == 200
            stored = stored_token_hashes(migrated_engine, [expired_hash, valid_hash])

        assert stored == {valid_hash}
    finally:
        if user_id is not None:
            remove_user(migrated_engine, user_id)


# ---------------------------------------------------------------------
# run_startup_tasks: the order of the three tasks
# ---------------------------------------------------------------------
def test_startup_skips_the_purge_when_the_database_is_down(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine, app_settings: Settings
) -> None:
    # Rule (contract 3.6): when the guard found no database, the clean-up is skipped (no
    # second connection attempt).
    purge_calls: list[Engine] = []
    monkeypatch.setattr(app_main, "purge_expired_refresh_tokens", purge_calls.append)

    run_startup_tasks(unreachable_engine, app_settings)

    # No second connection attempt after the guard found the database down.
    assert purge_calls == []


@pytest.mark.db
def test_startup_calls_the_purge_once_when_the_guard_passed(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine, app_settings: Settings
) -> None:
    # Rule (contract 3.6): when the guard returned a name, the clean-up is called once, with
    # the same engine.
    # The purge itself is replaced by a recorder here, so this test deletes nothing.
    purge_calls: list[Engine] = []
    monkeypatch.setattr(app_main, "purge_expired_refresh_tokens", purge_calls.append)

    run_startup_tasks(db_engine, app_settings)

    assert purge_calls == [db_engine]


def test_startup_checks_the_security_settings_before_anything_else(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    # Rule (contract 3.6): validate_security_settings runs first; when it refuses, the guard
    # is not even called.
    guard_calls: list[Engine] = []
    monkeypatch.setattr(
        app_main, "check_database_mode", lambda engine, settings: guard_calls.append(engine)
    )

    with pytest.raises(RuntimeError):
        run_startup_tasks(unreachable_engine, Settings(_env_file=None, jwt_algorithm="none"))

    assert guard_calls == []


# ---------------------------------------------------------------------
# The lifespan: starting the whole application
# ---------------------------------------------------------------------
def test_api_starts_and_health_answers_while_the_database_is_down(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    # Rule (contract 3.6, 4.2; roadmap): the API starts while PostgreSQL is down and GET
    # /health answers.
    use_engine(monkeypatch, unreachable_engine)

    with TestClient(create_app()) as started_client:
        response = started_client.get(api_url("/health"))

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.db
def test_api_does_not_start_on_the_wrong_database(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine
) -> None:
    # Rule (roadmap, Phase 3 exit checklist): a mismatch of mode and database stops the start-
    # up. Real mode on the test database raises DatabaseModeError out of the lifespan.
    # Development settings (real data), but the engine reaches the test database.
    use_engine(monkeypatch, db_engine)
    application = create_app(settings_for("development"))

    with pytest.raises(DatabaseModeError):
        with TestClient(application):
            pass


@pytest.mark.db
def test_api_does_not_start_in_demo_mode_on_the_test_database(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine
) -> None:
    # Rule (roadmap, Phase 3 exit checklist): demonstration mode on a database that is not the
    # demonstration database stops the start-up.
    use_engine(monkeypatch, db_engine)
    application = create_app(settings_for("development", demo_mode=True))

    with pytest.raises(DatabaseModeError):
        with TestClient(application):
            pass


@pytest.mark.db
def test_api_does_not_start_in_production_on_the_test_database(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine
) -> None:
    # Rule (roadmap, Phase 3 exit checklist): each mismatch of mode and
    # database stops the process. Production settings (with a throw-away
    # random secret), but the engine reaches the test database. The only
    # database contacted is the test database.
    use_engine(monkeypatch, db_engine)
    application = create_app(settings_for("production"))

    with pytest.raises(DatabaseModeError):
        with TestClient(application):
            pass


@pytest.mark.db
def test_a_refused_start_serves_no_request(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine
) -> None:
    # Rule (contract 3.6, lifespan step 2d): the guard's error is not caught.
    # It leaves the start-up, so the "with" block is never entered and the
    # purge, which comes after the guard, never runs on the wrong database.
    use_engine(monkeypatch, db_engine)
    purge_calls: list[Engine] = []
    monkeypatch.setattr(app_main, "purge_expired_refresh_tokens", purge_calls.append)
    application = create_app(settings_for("development"))
    entered = False

    with pytest.raises(DatabaseModeError):
        with TestClient(application):
            entered = True

    assert entered is False
    assert purge_calls == []


@pytest.mark.db
def test_api_starts_on_the_right_database(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine, app_settings: Settings
) -> None:
    # Rule (contract 3.6): test mode on the test database starts.
    use_engine(monkeypatch, db_engine)

    with TestClient(create_app(app_settings)) as started_client:
        response = started_client.get(api_url("/health"))

    assert response.status_code == 200
    assert response.json()["database_mode"] == "test"


def test_api_does_not_start_with_another_jwt_algorithm(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    # Rule (contract 3.2, S-11): a JWT_ALGORITHM other than HS256 stops the API at start.
    use_engine(monkeypatch, unreachable_engine)
    application = create_app(Settings(_env_file=None, jwt_algorithm="none"))

    with pytest.raises(RuntimeError):
        with TestClient(application):
            pass


def test_api_does_not_start_in_production_with_a_short_secret(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    # Rule (contract 3.2, S-11): in production a JWT secret shorter than 32 bytes stops the
    # API at start.
    use_engine(monkeypatch, unreachable_engine)
    # A throw-away text of 31 bytes; it is never used to sign anything.
    application = create_app(settings_for("production", jwt_secret_key="k" * 31))

    with pytest.raises(RuntimeError):
        with TestClient(application):
            pass


def test_startup_logs_the_database_name_and_nothing_else_of_the_url(
    monkeypatch: pytest.MonkeyPatch,
    unreachable_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule (contract 3.6 as amended after the review, 6.5): the start line
    # names the mode and the database NAME. No form of the URL is logged, not
    # even the one with the password replaced by "***": that form hides the
    # password part only (see the next test).
    caplog.set_level(logging.DEBUG, logger="app")
    use_engine(monkeypatch, unreachable_engine)
    # Settings built here, not the ones of ".env": the start line is written
    # at INFO, so the test must not depend on the student's own LOG_LEVEL, and
    # the database URL is then the placeholder of ".env.example", whose
    # password is no secret.
    settings = Settings(_env_file=None, log_level="INFO")

    with TestClient(create_app(settings)):
        pass

    assert "database_mode=test" in caplog.text
    assert f"database={TEST_DATABASE_NAME}" in caplog.text
    url = make_url(settings.active_database_url)
    # Only the result of each comparison is asserted, so that a failure
    # cannot print a URL with its password into the test report.
    url_was_logged = settings.active_database_url in caplog.text
    assert not url_was_logged
    safe_url_was_logged = settings.safe_active_database_url in caplog.text
    assert not safe_url_was_logged
    assert "postgresql+psycopg://" not in caplog.text
    if url.password:
        password_was_logged = url.password in caplog.text
        assert not password_was_logged


# Made-up URLs whose password sits where "hide the password" does not look.
# RETPW stands for (a part of) the password. Each still names the test
# database, so the settings accept it and the guard's first step passes.
URLS_WITH_A_MISPLACED_PASSWORD: list[str] = [
    # An unescaped "@" in the password: the URL parser cuts the password at
    # the FIRST "@", and its tail becomes part of the host.
    f"postgresql+psycopg://alice:S3C@RETPW@db.example:5432/{TEST_DATABASE_NAME}",
    # The password given as a query parameter.
    f"postgresql+psycopg://alice@db.example:5432/{TEST_DATABASE_NAME}?password=S3CRETPW",
    f"postgresql+psycopg://db.example/{TEST_DATABASE_NAME}?user=alice&sslpassword=S3CRETPW",
]


@pytest.mark.parametrize(
    "url",
    URLS_WITH_A_MISPLACED_PASSWORD,
    ids=["at-sign-in-the-password", "password-in-the-query", "sslpassword-in-the-query"],
)
def test_startup_never_logs_a_password_wherever_it_sits_in_the_url(
    monkeypatch: pytest.MonkeyPatch,
    unreachable_engine: Engine,
    caplog: pytest.LogCaptureFixture,
    url: str,
) -> None:
    # Review finding: the "safe" form of a URL masks only the password
    # component. These three URLs keep (part of) the password in that form,
    # and the start line used to log it at INFO on every start.
    caplog.set_level(logging.DEBUG, logger="app")
    use_engine(monkeypatch, unreachable_engine)
    settings = Settings(_env_file=None, log_level="INFO", test_database_url=url)
    # The premise: the "safe" form of this URL still shows the text.
    assert "RETPW" in settings.safe_active_database_url

    with TestClient(create_app(settings)):
        pass

    assert f"database={TEST_DATABASE_NAME}" in caplog.text
    assert "RETPW" not in caplog.text
    assert "alice" not in caplog.text
    assert "db.example" not in caplog.text


def test_database_name_for_log_never_raises_and_never_shows_the_url() -> None:
    # The helper of the start line: the name when the URL has one, a fixed
    # text otherwise, never an exception and never a piece of the URL.
    with_name = Settings(_env_file=None)
    assert app_main.database_name_for_log(with_name) == TEST_DATABASE_NAME

    class NoName:
        active_database_url = "postgresql+psycopg://alice:S3CRETPW@db.example:5432/"

    class NotAUrl:
        active_database_url = "S3CRETPW is not a URL"

    for odd in (NoName(), NotAUrl()):
        shown = app_main.database_name_for_log(odd)  # type: ignore[arg-type]
        assert shown == "<no database name in the URL>"


# ---------------------------------------------------------------------
# The connect timeout and the waiting line, both set up by the start-up
# ---------------------------------------------------------------------
def test_the_engine_of_the_application_gives_up_on_a_dead_database_within_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Review finding: the application's own engine (app/database/session.py)
    # has no connect timeout, and the driver's default is 130 seconds. The
    # start-up needed over two minutes while PostgreSQL was stopped, and so
    # did GET /health/database before it said 503. Every other "database
    # down" test uses the fixture "unreachable_engine", which brings its own
    # timeout of two seconds and so could not notice this. Here the engine is
    # the one get_engine() itself builds, from a URL on a closed port.
    import app.database.session as session_module

    assert 1 <= app_main.DATABASE_CONNECT_TIMEOUT_SECONDS <= 10
    # Two seconds instead of five, to keep the test short. The value is read
    # when a connection is opened, so the change takes effect.
    monkeypatch.setattr(app_main, "DATABASE_CONNECT_TIMEOUT_SECONDS", 2)
    dead = Settings(_env_file=None, test_database_url=NOWHERE_URL + TEST_DATABASE_NAME)
    monkeypatch.setattr(session_module, "get_settings", lambda: dead)
    session_module.reset_engine()
    try:
        started = time.perf_counter()
        # No use_engine() here: the lifespan and the request both use the
        # real get_engine() and the real get_db.
        with TestClient(create_app(dead)) as started_client:
            startup_seconds = time.perf_counter() - started
            health = started_client.get(api_url("/health"))
            started = time.perf_counter()
            database_health = started_client.get(api_url("/health/database"))
            request_seconds = time.perf_counter() - started
    finally:
        # Forget the dead engine: the next get_engine() builds the real one.
        session_module.reset_engine()

    assert health.status_code == 200
    assert_error(database_health, 503, "database_unavailable")
    # Without the timeout each of the two took 130 seconds.
    assert startup_seconds < 15
    assert request_seconds < 15


def test_a_connect_timeout_written_in_the_url_is_kept(unreachable_engine: Engine) -> None:
    # limit_connect_time() only fills in a missing timeout. The fixture's
    # engine already carries its own (2 seconds), and that one must win.
    app_main.limit_connect_time(unreachable_engine)
    app_main.limit_connect_time(unreachable_engine)  # a second call adds nothing

    parameters: dict[str, object] = {"connect_timeout": 2}
    app_main._add_connect_timeout(None, None, [], parameters)
    assert parameters == {"connect_timeout": 2}

    empty: dict[str, object] = {}
    app_main._add_connect_timeout(None, None, [], empty)
    assert empty == {"connect_timeout": app_main.DATABASE_CONNECT_TIMEOUT_SECONDS}


def test_startup_opens_the_waiting_line_and_shutdown_removes_it(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    # The gate of app/core/request_limits.py is created by the start-up (it
    # belongs to the running event loop) and removed again at shutdown.
    use_engine(monkeypatch, unreachable_engine)
    application = create_app()
    assert getattr(application.state, "request_gate", None) is None

    with TestClient(application) as started_client:
        gate = application.state.request_gate
        assert isinstance(gate, asyncio.Semaphore)
        assert gate._value == MAX_REQUESTS_IN_APP
        # Requests pass through it and give their place back.
        assert started_client.get(api_url("/health")).status_code == 200
        assert started_client.get(api_url("/no-such-endpoint")).status_code == 404
        assert gate._value == MAX_REQUESTS_IN_APP

    assert application.state.request_gate is None


# ---------------------------------------------------------------------
# The lifespan sets up logging
# ---------------------------------------------------------------------
def test_startup_attaches_the_log_handler_and_sets_the_level(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    # Rule (contract 3.6, lifespan step 1): the start-up calls
    # configure_logging(settings). "caplog" would capture the start line
    # whether or not the application attached a handler, so this test looks
    # at the logger itself. Without the call, uvicorn would show no INFO line
    # of the backend at all.
    use_engine(monkeypatch, unreachable_engine)
    settings = Settings(_env_file=None, log_level="WARNING")
    app_logger = logging.getLogger(LOGGER_NAME)
    handlers_before = app_logger.handlers[:]

    with TestClient(create_app(settings)):
        added = [handler for handler in app_logger.handlers if handler not in handlers_before]
        assert len(added) == 1
        assert added[0].get_name() == "app-stream-handler"
        assert app_logger.level == logging.WARNING
        assert app_logger.propagate is True


def test_log_lines_are_time_level_name_message_in_utc(app_settings: Settings) -> None:
    # Rule (contract 3.3): the format is "time level name message" and the
    # time is UTC. One record with a fixed time is formatted by the real
    # handler; on a PC set to Malaysian time a handler that used local time
    # would print a different hour.
    configure_logging(app_settings)
    app_logger = logging.getLogger(LOGGER_NAME)
    handler = next(h for h in app_logger.handlers if h.get_name() == "app-stream-handler")
    assert isinstance(handler, logging.StreamHandler)
    assert handler.stream is sys.stderr

    record = logging.LogRecord("app.main", logging.INFO, __file__, 1, "hello %s", ("there",), None)
    record.created = 1_800_000_000.0
    record.msecs = 0.0

    expected_time = datetime.fromtimestamp(1_800_000_000, UTC).strftime("%Y-%m-%d %H:%M:%S")
    assert handler.format(record) == f"{expected_time},000 INFO app.main hello there"


# ---------------------------------------------------------------------
# configure_logging
# ---------------------------------------------------------------------
def test_configure_logging_adds_one_handler_however_often_it_is_called(
    app_settings: Settings,
) -> None:
    # Rule (contract 3.3): configure_logging is safe to call twice; one handler, the level of
    # the settings, propagate still True.
    app_logger = logging.getLogger(LOGGER_NAME)
    handlers_before = len(app_logger.handlers)

    configure_logging(app_settings)
    configure_logging(app_settings)

    assert len(app_logger.handlers) == handlers_before + 1
    assert app_logger.level == getattr(logging, app_settings.log_level)
    # Records still travel up to the root logger, where pytest's caplog listens.
    assert app_logger.propagate is True


def test_configure_logging_leaves_the_other_loggers_alone(app_settings: Settings) -> None:
    # Rule (contract 3.3): only the logger "app" is configured; the root, uvicorn and
    # sqlalchemy loggers are never touched.
    watched = [
        logging.getLogger(),
        logging.getLogger("sqlalchemy.engine"),
        logging.getLogger("uvicorn"),
    ]
    before = [(logger.level, logger.handlers[:]) for logger in watched]

    configure_logging(app_settings)

    # In particular the SQL logger is never raised to INFO: it would print
    # every statement with its parameters.
    assert [(logger.level, logger.handlers[:]) for logger in watched] == before


def test_importing_and_building_the_app_configures_no_logging() -> None:
    # Rule (contract 3.3): logging is configured in the lifespan, not at import and not in
    # create_app().
    app_logger = logging.getLogger(LOGGER_NAME)
    handlers_before = app_logger.handlers[:]
    level_before = app_logger.level

    create_app()

    assert app_logger.handlers == handlers_before
    assert app_logger.level == level_before
