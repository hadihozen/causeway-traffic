"""Tests of the application as a whole: its routes, its documentation, CORS and the test set-up.

What is checked here:

- create_app() builds a FastAPI application without contacting the database.
- The API has exactly the 48 endpoints: the 43 of Phases 3 to 8, the detections
  endpoint of the UI redesign (decision D3) and the four journey endpoints of
  the UI simplification (docs/ui_simplify_proposal.md, 3.1), and the documentation
  pages list them under the nine tags health, auth, users, traffic, observations,
  predictions, planner, journey and analytics.
- Swagger's "Authorize" button exists (the security scheme "AccessToken").
- CORS answers only the origins named in CORS_ALLOWED_ORIGINS, and is the
  outer layer, so error answers carry the CORS header too.
- The value lists in app/schemas/common.py equal those in app/models/vocab.py.
- The fixtures of tests/api_fixtures.py really tie a request to the test
  database and to the test's own transaction.
"""

import os
import subprocess
import sys
import typing

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

import app.main as app_main
from app.api.deps import DbSession
from app.core import config
from app.core.config import TEST_DATABASE_NAME, Settings
from app.main import create_app
from app.models import User, vocab
from app.schemas import common
from tests.api_fixtures import api_url, assert_error

# The "db" mark is on each test that needs PostgreSQL, not on the whole module:
# the tests without it use no database and must also run while PostgreSQL is
# stopped (conftest.py skips every test marked "db" in that case).

# The 48 endpoints (43 of Phases 3 to 8, the detections endpoint of the
# UI redesign, decision D3, and the four journey endpoints J1 to J4 of the UI
# simplification, docs/ui_simplify_proposal.md 3.1), written out, under the
# nine tags health, auth, users, traffic, observations, predictions, planner,
# journey and analytics. The test below builds the same set from
# /openapi.json and compares the two.
EXPECTED_ENDPOINTS: set[tuple[str, str]] = {
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login"),
    ("GET", "/api/v1/auth/me"),
    ("POST", "/api/v1/auth/guest"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/api/v1/users/profile"),
    ("PUT", "/api/v1/users/profile"),
    ("GET", "/api/v1/users/preferences"),
    ("PUT", "/api/v1/users/preferences"),
    ("GET", "/api/v1/users/notification-settings"),
    ("PUT", "/api/v1/users/notification-settings"),
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/health/database"),
    ("GET", "/api/v1/traffic/checkpoints"),
    ("GET", "/api/v1/health/external-apis"),
    ("GET", "/api/v1/traffic/{checkpoint_id}/images"),
    ("GET", "/api/v1/traffic/images/{image_id}/file"),
    ("GET", "/api/v1/traffic/images/{image_id}/detections"),
    ("GET", "/api/v1/traffic/current"),
    ("GET", "/api/v1/traffic/{checkpoint_id}"),
    ("GET", "/api/v1/traffic/{checkpoint_id}/history"),
    ("POST", "/api/v1/observations"),
    ("GET", "/api/v1/observations/my-reports"),
    ("GET", "/api/v1/observations/review-queue"),
    ("POST", "/api/v1/observations/throughput"),
    ("GET", "/api/v1/observations/throughput"),
    ("DELETE", "/api/v1/observations/throughput/{count_id}"),
    ("PATCH", "/api/v1/observations/{observation_id}/review"),
    ("GET", "/api/v1/predictions/current"),
    ("POST", "/api/v1/predictions/forecast"),
    ("GET", "/api/v1/predictions/{checkpoint_id}/history"),
    ("GET", "/api/v1/predictions/{checkpoint_id}"),
    ("GET", "/api/v1/health/models"),
    ("POST", "/api/v1/planner/recommend"),
    ("GET", "/api/v1/planner/history"),
    ("GET", "/api/v1/planner/{plan_id}"),
    ("GET", "/api/v1/journey/estimate"),
    ("GET", "/api/v1/journey/context"),
    ("POST", "/api/v1/journey/plan"),
    ("GET", "/api/v1/journey/analytics"),
    ("GET", "/api/v1/analytics/daily"),
    ("GET", "/api/v1/analytics/weekly"),
    ("GET", "/api/v1/analytics/monthly"),
    ("GET", "/api/v1/analytics/peak-hours"),
    ("GET", "/api/v1/analytics/checkpoint-comparison"),
    ("GET", "/api/v1/analytics/weather-impact"),
    ("GET", "/api/v1/analytics/holiday-impact"),
}

HTTP_METHODS: set[str] = {"get", "post", "put", "patch", "delete", "head", "options"}

ALLOWED_ORIGIN: str = "http://localhost:3000"
OTHER_ORIGIN: str = "http://not-allowed.example"


# ---------------------------------------------------------------------
# Building the application
# ---------------------------------------------------------------------
def test_create_app_returns_a_new_fastapi_application_each_time() -> None:
    first = create_app()
    second = create_app()

    assert isinstance(first, FastAPI)
    assert isinstance(second, FastAPI)
    assert first is not second
    # What "uvicorn app.main:app" serves.
    assert isinstance(app_main.app, FastAPI)


def test_create_app_stores_the_settings_it_was_given() -> None:
    settings = Settings(_env_file=None, app_env="development")

    assert create_app(settings).state.settings is settings


def test_creating_and_using_the_app_without_startup_asks_for_no_engine(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    # If anything here asked for the engine, this stand-in would record it,
    # and a connection attempt could only fail: nothing listens behind it.
    calls: list[str] = []

    def fake_get_engine() -> Engine:
        calls.append("get_engine")
        return unreachable_engine

    monkeypatch.setattr(app_main, "get_engine", fake_get_engine)

    application = create_app()
    # No "with" block: the start-up tasks do not run.
    plain_client = TestClient(application)

    assert plain_client.get("/openapi.json").status_code == 200
    assert plain_client.get(api_url("/health")).status_code == 200
    assert calls == []
    # The pool of the stand-in engine never handed out a connection.
    assert unreachable_engine.pool.checkedout() == 0


def test_importing_app_main_creates_no_engine() -> None:
    # A fresh Python process imports the application and then looks whether
    # the engine exists. Without an engine nothing can have been connected.
    # The process inherits APP_ENV=test from this test run.
    code = (
        "import app.main, app.database.session as session; "
        "raise SystemExit(0 if session._engine is None else 1)"
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert result.returncode == 0, (
        f"importing app.main failed or created an engine: {result.stderr}"
    )


# ---------------------------------------------------------------------
# Routes and documentation
# ---------------------------------------------------------------------
@pytest.mark.db
def test_openapi_lists_exactly_the_forty_eight_endpoints(client: TestClient) -> None:
    document = client.get("/openapi.json").json()

    api_paths = [path for path in document["paths"] if path.startswith("/api/v1")]
    endpoints = {
        (method.upper(), path)
        for path in api_paths
        for method in document["paths"][path]
        if method in HTTP_METHODS
    }

    # Three paths carry both GET and PUT and one carries both POST and GET, so 48
    # endpoints are 44 path keys.
    assert len(api_paths) == 44
    assert endpoints == EXPECTED_ENDPOINTS
    # Nothing is served outside the prefix (the documentation pages
    # themselves are not part of the document).
    assert len(document["paths"]) == 44


@pytest.mark.db
def test_openapi_groups_the_endpoints_under_the_nine_router_tags(client: TestClient) -> None:
    document = client.get("/openapi.json").json()

    tags = {
        tag
        for path_item in document["paths"].values()
        for method, operation in path_item.items()
        if method in HTTP_METHODS
        for tag in operation.get("tags", [])
    }

    assert tags == {
        "health",
        "auth",
        "users",
        "traffic",
        "observations",
        "predictions",
        "planner",
        "journey",
        "analytics",
    }


@pytest.mark.db
def test_documentation_pages_answer(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200


@pytest.mark.db
def test_openapi_title_and_version(client: TestClient) -> None:
    info = client.get("/openapi.json").json()["info"]

    assert info["title"] == "Causeway Traffic Prediction API"
    assert info["version"] == "0.1.0"


@pytest.mark.db
def test_security_scheme_is_http_bearer_and_me_carries_it(client: TestClient) -> None:
    document = client.get("/openapi.json").json()

    scheme = document["components"]["securitySchemes"]["AccessToken"]
    assert scheme["type"] == "http"
    assert scheme["scheme"] == "bearer"
    # The padlock on GET /auth/me in Swagger comes from this entry.
    me = document["paths"]["/api/v1/auth/me"]["get"]
    assert {"AccessToken": []} in me["security"]
    # The health endpoints need no token and show no padlock.
    assert "security" not in document["paths"]["/api/v1/health"]["get"]


# ---------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------
@pytest.fixture
def cors_client() -> TestClient:
    """A client for an application that allows exactly one browser origin."""
    settings = Settings(_env_file=None, cors_allowed_origins=ALLOWED_ORIGIN)
    return TestClient(create_app(settings))


def preflight(test_client: TestClient, origin: str) -> typing.Any:
    """Send the OPTIONS request a browser sends before a cross-origin call."""
    return test_client.options(
        api_url("/health"),
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization",
        },
    )


def test_cors_preflight_from_the_allowed_origin_is_accepted(cors_client: TestClient) -> None:
    # Rule (contract 3.6 step 5, S-17): a preflight from a listed origin answers 200 and names
    # that origin.
    response = preflight(cors_client, ALLOWED_ORIGIN)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    # The API uses no cookies, so credentials are never allowed.
    assert "access-control-allow-credentials" not in response.headers


def test_cors_preflight_from_another_origin_gets_no_allow_header(cors_client: TestClient) -> None:
    # Rule (S-17): an origin that is not listed gets no access-control-allow-origin header.
    response = preflight(cors_client, OTHER_ORIGIN)

    # Only the missing header is checked. This one answer is written by the
    # CORS middleware itself (plain text), not in our error shape.
    assert "access-control-allow-origin" not in response.headers


def test_cors_plain_request_from_another_origin_gets_no_allow_header(
    cors_client: TestClient,
) -> None:
    # Rule (S-17): a plain request from an origin that is not listed gets no access-control-
    # allow-origin header, so a browser hides the answer from that page.
    response = cors_client.get(api_url("/health"), headers={"Origin": OTHER_ORIGIN})

    assert "access-control-allow-origin" not in response.headers


def test_cors_plain_request_from_the_allowed_origin_gets_the_allow_header(
    cors_client: TestClient,
) -> None:
    # Rule (S-17): a plain request from a listed origin gets that origin back in access-
    # control-allow-origin.
    response = cors_client.get(api_url("/health"), headers={"Origin": ALLOWED_ORIGIN})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_cors_header_is_also_on_an_error_answer(cors_client: TestClient) -> None:
    # Rule (contract 3.6 step 5): CORS is the outer layer, so an error answer carries the CORS
    # header too.
    # CORS is the outer layer: without the header a browser would hide the
    # error body from the web page that asked.
    response = cors_client.get(api_url("/no-such-endpoint"), headers={"Origin": ALLOWED_ORIGIN})

    assert_error(response, 404, "not_found")
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_no_cors_header_at_all_with_the_default_empty_setting() -> None:
    # Rule (S-16): with an empty CORS_ALLOWED_ORIGINS there is no CORS middleware and no
    # answer carries a CORS header.
    plain_client = TestClient(create_app(Settings(_env_file=None, cors_allowed_origins="")))

    answers = [
        plain_client.get(api_url("/health"), headers={"Origin": ALLOWED_ORIGIN}),
        preflight(plain_client, ALLOWED_ORIGIN),
        plain_client.get(api_url("/no-such-endpoint"), headers={"Origin": ALLOWED_ORIGIN}),
    ]

    for response in answers:
        cors_headers = [name for name in response.headers if name.startswith("access-control-")]
        assert cors_headers == []


def header_items(value: str) -> set[str]:
    """Split a header such as "GET, POST" into its items, in lower case."""
    return {item.strip().lower() for item in value.split(",") if item.strip()}


def test_cors_preflight_allows_exactly_the_documented_methods_and_headers(
    cors_client: TestClient,
) -> None:
    # Rule (contract 3.6 step 5, S-17): the methods are GET, POST, PUT, PATCH,
    # DELETE and OPTIONS, and the request headers a page may send are
    # Authorization and Content-Type. No "*" anywhere.
    response = preflight(cors_client, ALLOWED_ORIGIN)

    assert response.status_code == 200
    assert header_items(response.headers["access-control-allow-methods"]) == {
        "get",
        "post",
        "put",
        "patch",
        "delete",
        "options",
    }
    allowed_headers = header_items(response.headers["access-control-allow-headers"])
    assert {"authorization", "content-type"} <= allowed_headers
    assert "*" not in allowed_headers
    assert "x-api-key" not in allowed_headers


@pytest.mark.parametrize(
    ("method", "request_headers"),
    [
        pytest.param("GET", "X-Api-Key", id="a-header-that-is-not-listed"),
        pytest.param("TRACE", "Authorization", id="a-method-that-is-not-listed"),
    ],
)
def test_cors_preflight_for_something_not_listed_is_refused(
    cors_client: TestClient, method: str, request_headers: str
) -> None:
    # Rule (S-17): only the listed methods and headers are allowed, also for
    # the allowed origin. The refusal is written by the CORS middleware itself
    # (plain text, status 400), so only the status is checked, not our shape.
    response = cors_client.options(
        api_url("/health"),
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": request_headers,
        },
    )

    assert response.status_code == 400


def test_cors_never_allows_credentials(cors_client: TestClient) -> None:
    # Rule (S-17): allow_credentials is False, because the API uses no
    # cookies. Neither the preflight answer nor a plain answer may say that
    # a browser should send credentials.
    answers = [
        preflight(cors_client, ALLOWED_ORIGIN),
        cors_client.get(api_url("/health"), headers={"Origin": ALLOWED_ORIGIN}),
    ]

    for response in answers:
        assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
        assert "access-control-allow-credentials" not in response.headers


def test_cors_allows_every_origin_of_a_comma_separated_list_and_no_other() -> None:
    # Rule (S-15, S-17): CORS_ALLOWED_ORIGINS is a comma-separated list
    # (spaces around an item do not matter) and exactly the listed origins
    # are allowed. Each allowed origin gets its OWN name back, never "*".
    second_origin = "https://app.example.test"
    settings = Settings(
        _env_file=None, cors_allowed_origins=f" {ALLOWED_ORIGIN} , {second_origin} "
    )
    two_origin_client = TestClient(create_app(settings))

    for origin in (ALLOWED_ORIGIN, second_origin):
        response = two_origin_client.get(api_url("/health"), headers={"Origin": origin})
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin
        assert preflight(two_origin_client, origin).status_code == 200

    other = two_origin_client.get(api_url("/health"), headers={"Origin": OTHER_ORIGIN})
    assert "access-control-allow-origin" not in other.headers
    assert "access-control-allow-origin" not in preflight(two_origin_client, OTHER_ORIGIN).headers


def test_cors_does_not_change_the_answer_for_a_caller_without_an_origin(
    cors_client: TestClient,
) -> None:
    # Rule (S-16): CORS is about browsers. The Android app sends no Origin
    # header; it gets the normal answer and no CORS header at all.
    response = cors_client.get(api_url("/health"))

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert "access-control-allow-origin" not in response.headers


# ---------------------------------------------------------------------
# The value lists of the schemas equal those of the models
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("schema_type", "expected_values"),
    [
        (common.Role, vocab.ROLES),
        (common.Direction, vocab.DIRECTIONS),
        (common.CommuterType, vocab.COMMUTER_TYPES),
        (common.UsualTravelPeriod, vocab.USUAL_TRAVEL_PERIODS),
        (common.CountryCode, vocab.COUNTRY_CODES),
        (common.Crossing, vocab.CROSSINGS),
        (common.DatabaseModeName, typing.get_args(config.DatabaseMode)),
        (common.AppEnvName, typing.get_args(config.AppEnv)),
    ],
    ids=[
        "Role",
        "Direction",
        "CommuterType",
        "UsualTravelPeriod",
        "CountryCode",
        "Crossing",
        "DatabaseModeName",
        "AppEnvName",
    ],
)
def test_schema_vocabulary_equals_the_model_vocabulary(
    schema_type: typing.Any, expected_values: tuple[str, ...]
) -> None:
    # Same values in the same order.
    assert typing.get_args(schema_type) == tuple(expected_values)


# ---------------------------------------------------------------------
# The test set-up itself: requests run on the test database, inside the
# test's own transaction
# ---------------------------------------------------------------------
def count_users(session: Session) -> int:
    """Return the number of rows in "users" as this session sees it."""
    return session.execute(select(func.count()).select_from(User)).scalar_one()


@pytest.mark.db
def test_a_request_runs_on_the_test_database(api_app: FastAPI, client: TestClient) -> None:
    @api_app.get("/api/v1/_test/database-name")
    def database_name(db: DbSession) -> dict[str, str]:
        return {"name": str(db.execute(text("SELECT current_database()")).scalar_one())}

    response = client.get("/api/v1/_test/database-name")

    assert response.status_code == 200
    assert response.json() == {"name": TEST_DATABASE_NAME}


@pytest.mark.db
def test_what_a_request_commits_is_visible_to_the_test(
    api_app: FastAPI,
    client: TestClient,
    db_session: Session,
    session_factory: typing.Callable[[], Session],
) -> None:
    @api_app.post("/api/v1/_test/commit-a-guest")
    def commit_a_guest(db: DbSession) -> dict[str, str]:
        guest = User(is_guest=True)
        db.add(guest)
        db.flush()
        guest_id = str(guest.id)
        db.commit()
        return {"id": guest_id}

    before = count_users(db_session)
    # Ends the test session's own read before the request starts ("arrange,
    # commit, act, look"). Nothing was written, so nothing is lost.
    db_session.commit()

    response = client.post("/api/v1/_test/commit-a-guest")

    assert response.status_code == 200
    # Seen through the test's own session and through a new read-only session.
    db_session.expire_all()
    assert count_users(db_session) == before + 1
    assert count_users(session_factory()) == before + 1


@pytest.mark.db
def test_what_a_request_does_not_commit_is_gone(
    api_app: FastAPI, client: TestClient, db_session: Session
) -> None:
    @api_app.post("/api/v1/_test/forget-a-guest")
    def forget_a_guest(db: DbSession) -> dict[str, str]:
        guest = User(is_guest=True)
        db.add(guest)
        db.flush()
        # No commit: closing the request's session discards the row, exactly
        # as in production.
        return {"id": str(guest.id)}

    before = count_users(db_session)
    db_session.commit()

    response = client.post("/api/v1/_test/forget-a-guest")

    assert response.status_code == 200
    db_session.expire_all()
    assert count_users(db_session) == before


@pytest.mark.db
def test_a_request_sees_what_the_test_committed(
    api_app: FastAPI, client: TestClient, db_session: Session
) -> None:
    @api_app.get("/api/v1/_test/count-users")
    def count(db: DbSession) -> dict[str, int]:
        return {"count": count_users(db)}

    before = client.get("/api/v1/_test/count-users").json()["count"]
    db_session.add(User(is_guest=True))
    db_session.commit()

    after = client.get("/api/v1/_test/count-users").json()["count"]

    assert after == before + 1
