"""Tests of the two health endpoints.

GET /api/v1/health            the API process is running; uses no database.
GET /api/v1/health/database   PostgreSQL answers a "SELECT 1"; 503 when it does not.

"PostgreSQL is down" is played by the fixture "unreachable_engine": an engine
for a port on which nothing listens, so every connection attempt fails within
two seconds.
"""

import logging
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
import sqlalchemy.exc
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.api.v1 import health as health_endpoints
from app.core.config import TEST_DATABASE_NAME, Settings
from app.database.session import get_db
from app.main import create_app
from tests.api_fixtures import api_url, assert_error

# The "db" mark is on each test that needs PostgreSQL, not on the whole module:
# the tests without it use no database and must also run while PostgreSQL is
# stopped (conftest.py skips every test marked "db" in that case).


def use_unreachable_database(api_app: FastAPI, unreachable_engine: Engine) -> None:
    """Make every request of this application get a session whose database is down."""

    def override_get_db() -> Iterator[Session]:
        session = Session(unreachable_engine)
        try:
            yield session
        finally:
            session.close()

    api_app.dependency_overrides[get_db] = override_get_db


# ---------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------
@pytest.mark.db
def test_health_reports_ok_and_the_mode_of_this_run(client: TestClient) -> None:
    # Rule (contract 4.2): GET /health answers 200 with status "ok" and the mode of the
    # process, and has exactly the five fields of HealthResponse.
    response = client.get(api_url("/health"))

    assert response.status_code == 200
    body = response.json()
    # Exactly these fields: no database name, host or URL.
    assert set(body) == {"status", "app_env", "demo_mode", "database_mode", "server_time"}
    assert body["status"] == "ok"
    assert body["app_env"] == "test"
    assert body["demo_mode"] is False
    assert body["database_mode"] == "test"


@pytest.mark.db
def test_health_server_time_is_an_aware_datetime_of_now(client: TestClient) -> None:
    # Rule (contract 3.5, 4.2): server_time is the time of this request, written with its UTC
    # offset.
    response = client.get(api_url("/health"))

    server_time = datetime.fromisoformat(response.json()["server_time"])
    # "Aware" means the text carries its offset, so the app never has to guess
    # the time zone.
    assert server_time.tzinfo is not None
    assert server_time.utcoffset() == timedelta(0)
    assert abs(datetime.now(server_time.tzinfo) - server_time) < timedelta(minutes=1)


def test_health_reports_demo_mode_from_the_settings() -> None:
    # Rule (contract 4.2; architecture section 6, rule 5): demo_mode and database_mode come
    # from the application's settings. The app shows its "demonstration data" banner from
    # demo_mode.
    # An application built for the demonstration mode. Building it and asking
    # for /health contacts no database, so no demonstration database is needed.
    settings = Settings(_env_file=None, app_env="development", demo_mode=True)
    demo_client = TestClient(create_app(settings))

    response = demo_client.get(api_url("/health"))

    assert response.status_code == 200
    body = response.json()
    assert body["app_env"] == "development"
    assert body["demo_mode"] is True
    assert body["database_mode"] == "demo"


def test_health_reports_real_mode_for_development_without_demo_mode() -> None:
    # Rule (contract 4.2): without DEMO_MODE a development process reports database_mode
    # "real".
    settings = Settings(_env_file=None, app_env="development", demo_mode=False)
    real_client = TestClient(create_app(settings))

    body = real_client.get(api_url("/health")).json()

    assert body["demo_mode"] is False
    assert body["database_mode"] == "real"


@pytest.mark.db
def test_health_answers_while_the_database_is_down(
    api_app: FastAPI, client: TestClient, unreachable_engine: Engine
) -> None:
    # Rule (contract 4.2): GET /health uses no database, so it answers 200 while PostgreSQL is
    # down.
    use_unreachable_database(api_app, unreachable_engine)

    response = client.get(api_url("/health"))

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.db
def test_health_needs_no_token(client: TestClient) -> None:
    # Rule (contract 4.2): "Auth: none"; the Authorization header is not read.
    # Also with a header that is no valid token: the endpoint does not read it.
    response = client.get(api_url("/health"), headers={"Authorization": "Bearer not-a-token"})

    assert response.status_code == 200


# ---------------------------------------------------------------------
# GET /health/database
# ---------------------------------------------------------------------
@pytest.mark.db
def test_database_health_reports_ok_and_a_measured_latency(client: TestClient) -> None:
    # Rule (contract 4.2): GET /health/database answers 200 after a "SELECT 1", with exactly
    # the three fields of DatabaseHealthResponse and a latency that is not negative.
    response = client.get(api_url("/health/database"))

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"status", "database_mode", "latency_ms"}
    assert body["status"] == "ok"
    assert body["database_mode"] == "test"
    assert isinstance(body["latency_ms"], (int, float))
    assert body["latency_ms"] >= 0


class SteppingClock:
    """Stands for the module "time" inside app/api/v1/health.py.

    Every reading of perf_counter() is exactly 0.125 seconds after the one
    before, so the time "measured" between two readings is known in advance
    and the test does not have to wait for real time to pass.
    """

    def __init__(self) -> None:
        self.readings: int = 0

    def perf_counter(self) -> float:
        self.readings += 1
        return self.readings * 0.125


@pytest.mark.db
def test_database_health_latency_is_measured_not_a_fixed_number(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Rule (contract 4.2; architecture section 6, no invented values):
    # latency_ms is the time between a clock reading before the "SELECT 1"
    # and one after it, in milliseconds. A constant in its place would pass
    # every other test of this file.
    clock = SteppingClock()
    # Only the name "time" of the health module is replaced; the rest of the
    # application keeps the real clock.
    monkeypatch.setattr(health_endpoints, "time", clock)

    response = client.get(api_url("/health/database"))

    assert response.status_code == 200, response.text
    # One reading before the query and one after it: 0.125 s = 125.0 ms.
    assert clock.readings == 2
    assert response.json()["latency_ms"] == 125.0


@pytest.mark.db
def test_database_health_is_503_when_the_database_is_down(
    api_app: FastAPI,
    client: TestClient,
    unreachable_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule (contract 4.2): when PostgreSQL cannot be reached the answer is 503
    # database_unavailable in the standard shape. Host and user appear neither in the answer
    # nor in the log, and the failure is logged once as a WARNING.
    caplog.set_level(logging.DEBUG, logger="app")
    use_unreachable_database(api_app, unreachable_engine)

    response = client.get(api_url("/health/database"))

    assert_error(response, 503, "database_unavailable")
    assert response.json()["error"]["details"] == []
    # Neither the host nor the user name of the failed connection is given away,
    # not in the answer and not in the log.
    for secret_part in ("127.0.0.1", "nobody"):
        assert secret_part not in response.text
        assert secret_part not in caplog.text
    # The failure is written down once, as a warning that names the error class.
    warnings_logged = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings_logged) == 1
    assert "OperationalError" in warnings_logged[0].getMessage()


@pytest.mark.db
def test_neither_health_answer_names_the_database(client: TestClient) -> None:
    # Rule (contract 4.2): the two answers say "ok" and the mode, never the
    # database name, the host or the URL. Both endpoints are public, so what
    # they say is readable by anyone who can reach the API.
    for path in ("/health", "/health/database"):
        response = client.get(api_url(path))

        assert response.status_code == 200, response.text
        for internal in (TEST_DATABASE_NAME, "127.0.0.1", "localhost", "postgresql"):
            assert internal not in response.text


@pytest.mark.db
def test_database_health_needs_no_token(client: TestClient) -> None:
    # Rule (contract 4.2): "Auth: none". The Authorization header is not
    # read, so even a header that is no valid token changes nothing.
    response = client.get(
        api_url("/health/database"), headers={"Authorization": "Bearer not-a-token"}
    )

    assert response.status_code == 200, response.text


@pytest.mark.db
def test_database_health_failure_does_not_name_the_database(
    api_app: FastAPI, client: TestClient, unreachable_engine: Engine
) -> None:
    # Rule (contract 4.2, S-18): the 503 never contains the driver's message,
    # the host, the user or the database name of the failed connection.
    use_unreachable_database(api_app, unreachable_engine)

    response = client.get(api_url("/health/database"))

    assert_error(response, 503, "database_unavailable")
    for internal in (TEST_DATABASE_NAME, "127.0.0.1", "nobody", "psycopg", "connection"):
        assert internal not in response.text


@pytest.mark.db
def test_database_health_is_503_for_any_database_error_not_only_a_lost_connection(
    api_app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 4.2): the endpoint catches every sqlalchemy error of its
    # "SELECT 1", logs ONE warning with the class name only and answers 503.
    # Here the connection "works" but the statement fails. The stand-in
    # session raises an error that carries a random marker, as a real driver
    # error carries its own text; the marker must reach neither the answer
    # nor the log.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex

    class BrokenSession:
        """Stands for a session whose every statement fails."""

        def execute(self, *args: Any, **kwargs: Any) -> None:
            raise sqlalchemy.exc.ProgrammingError("SELECT 1", {"p": marker}, Exception(marker))

    def override_get_db() -> Iterator[BrokenSession]:
        yield BrokenSession()

    api_app.dependency_overrides[get_db] = override_get_db

    response = client.get(api_url("/health/database"))

    assert_error(response, 503, "database_unavailable")
    assert response.json()["error"]["details"] == []
    assert marker not in response.text
    assert marker not in caplog.text
    warnings_logged = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings_logged) == 1
    assert "ProgrammingError" in warnings_logged[0].getMessage()
    # A handled failure: it is not an unhandled error and not logged as one.
    assert [record for record in caplog.records if record.levelno == logging.ERROR] == []


@pytest.mark.db
def test_database_health_is_asked_again_on_every_request(
    api_app: FastAPI, client: TestClient, unreachable_engine: Engine
) -> None:
    # Rule (contract 4.2): the answer is the result of a "SELECT 1" run in
    # THIS request. Nothing is remembered: the same application says 200, then
    # 503 while the database is away, then 200 again when it is back.
    working_database = api_app.dependency_overrides[get_db]
    assert client.get(api_url("/health/database")).status_code == 200

    use_unreachable_database(api_app, unreachable_engine)
    assert_error(client.get(api_url("/health/database")), 503, "database_unavailable")

    api_app.dependency_overrides[get_db] = working_database
    again = client.get(api_url("/health/database"))
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "ok"


# ---------------------------------------------------------------------
# Through the REAL session factory (no stand-in session)
# ---------------------------------------------------------------------
# Every other test that touches the database replaces the request's session
# by one that is tied to the test's transaction (the fixture "api_app"). The
# two tests below replace nothing: the request goes router -> get_db ->
# get_sessionmaker() -> get_engine() -> the URL of the settings, which is how
# a request travels under uvicorn. They only READ, and under APP_ENV=test
# (set by conftest.py) the engine can only reach causeway_traffic_test.
@pytest.mark.db
def test_database_health_answers_through_the_real_session_factory(
    migrated_engine: Engine,
) -> None:
    # Roadmap, expected output of Phase 3: "GET /api/v1/health/database
    # returns success with the container up", shown on the real wiring.
    from app.database.session import get_engine

    # No "with" block: the start-up (and its token clean-up) does not run.
    real_client = TestClient(create_app())

    response = real_client.get(api_url("/health/database"))

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database_mode"] == "test"
    # The request's session was closed and its connection is back in the pool.
    assert get_engine().pool.checkedout() == 0


@pytest.mark.db
def test_the_served_app_lists_the_seeded_checkpoints_through_the_real_session(
    migrated_engine: Engine,
) -> None:
    # "app.main.app" is the very object "uvicorn app.main:app" serves.
    import app.main as app_main
    from app.database.session import get_engine

    response = TestClient(app_main.app).get(api_url("/traffic/checkpoints"))

    assert response.status_code == 200
    codes = {checkpoint["code"] for checkpoint in response.json()["checkpoints"]}
    assert codes == {"WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK"}
    assert get_engine().pool.checkedout() == 0
