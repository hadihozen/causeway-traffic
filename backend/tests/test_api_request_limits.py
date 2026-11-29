"""Tests of the outer guard of the API (app/core/request_limits.py).

Three limits were added after a review ran the finished API and found three
ways to stall it or to make it print what it must not:

1. a request body larger than MAX_REQUEST_BODY_BYTES is answered with 413
   "payload_too_large" before any of it is parsed, and a 422 lists at most
   MAX_VALIDATION_DETAILS problems;
2. at most MAX_REQUESTS_IN_APP requests are inside the application at the
   same moment; the others wait in line instead of blocking worker threads
   and database connections; GET /health never waits;
3. an error raised after the answer was sent is logged by its class name
   and does not reach the server.

Most tests here need no database: the body limit answers before any code of
the application runs, and the tests of the waiting line use a path that does
not exist. The one test that needs PostgreSQL carries the "db" mark.

Routes named /api/v1/_test/... exist only inside these tests.
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Iterator
from typing import Annotated, Any

import httpx
import pytest
import sqlalchemy.exc
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.api.deps import DbSession
from app.core import request_limits
from app.core.config import Settings
from app.core.errors import MAX_VALIDATION_DETAILS
from app.core.request_limits import (
    LIVENESS_PATH,
    MAX_REQUEST_BODY_BYTES,
    MAX_REQUESTS_IN_APP,
    RequestLimitsMiddleware,
)
from app.database.session import get_db
from app.main import create_app
from tests.api_fixtures import api_url, assert_error

LOGIN_URL: str = api_url("/auth/login")
JSON_HEADERS: dict[str, str] = {"Content-Type": "application/json"}


def body_of_size(size: int) -> bytes:
    """Return a JSON object of exactly "size" bytes: one unknown key with a long text."""
    frame = len(json.dumps({"padding": ""}).encode("ascii"))
    return json.dumps({"padding": "x" * (size - frame)}).encode("ascii")


def body_with_unknown_keys(count: int) -> bytes:
    """Return a JSON object with this many keys that no request schema knows."""
    return json.dumps({f"k{number}": 1 for number in range(count)}).encode("ascii")


def warnings_of(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the captured WARNING records of the request-limits module."""
    return [
        record
        for record in caplog.records
        if record.name == "app.core.request_limits" and record.levelno == logging.WARNING
    ]


# ---------------------------------------------------------------------
# 1. The body-size limit
# ---------------------------------------------------------------------
def test_the_limit_is_far_above_every_real_body_and_far_below_a_megabyte() -> None:
    # The largest Phase 3 body is a registration: an address of 254
    # characters, a password of 128 and a name of 80, well under 1 KiB.
    assert 4 * 1024 <= MAX_REQUEST_BODY_BYTES <= 64 * 1024


def test_a_body_over_the_limit_is_a_413_in_the_standard_shape(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review finding: one unauthenticated request with 200 000 unknown keys
    # (2.3 MB) kept the server busy for two seconds and used about 230 MB.
    # Such a body is now refused before it is parsed: 413, not 422.
    caplog.set_level(logging.DEBUG, logger="app")
    client = TestClient(create_app())
    body = body_with_unknown_keys(20_000)
    assert len(body) > MAX_REQUEST_BODY_BYTES

    started = time.perf_counter()
    response = client.post(LOGIN_URL, content=body, headers=JSON_HEADERS)
    seconds = time.perf_counter() - started

    assert_error(response, 413, "payload_too_large")
    assert response.json()["error"]["details"] == []
    # The answer is small and names no key of the request.
    assert len(response.content) < 300
    assert "k0" not in response.text
    # Nothing was parsed or validated, so it is quick. (A generous bound: it
    # only has to tell "refused at the door" from "validated 20 000 keys".)
    assert seconds < 2.0
    # One WARNING with the method and the path; nothing of the body.
    records = warnings_of(caplog)
    assert len(records) == 1
    message = records[0].getMessage()
    assert "POST /api/v1/auth/login -> 413" in message
    assert "k0" not in caplog.text


def test_a_body_of_exactly_the_limit_is_let_through() -> None:
    # The limit is "larger than", so a body of exactly the limit reaches the
    # application, which then refuses its unknown key with an ordinary 422.
    client = TestClient(create_app())
    body = body_of_size(MAX_REQUEST_BODY_BYTES)
    assert len(body) == MAX_REQUEST_BODY_BYTES

    response = client.post(LOGIN_URL, content=body, headers=JSON_HEADERS)

    assert_error(response, 422, "validation_error")


def test_one_byte_more_than_the_limit_is_refused() -> None:
    client = TestClient(create_app())
    body = body_of_size(MAX_REQUEST_BODY_BYTES + 1)

    response = client.post(LOGIN_URL, content=body, headers=JSON_HEADERS)

    assert_error(response, 413, "payload_too_large")


def test_a_body_sent_in_pieces_without_a_declared_size_is_counted() -> None:
    # A "chunked" body declares no Content-Length, so only counting the
    # bytes as they arrive can stop it.
    client = TestClient(create_app())
    piece = b" " * 1024

    def pieces() -> Iterator[bytes]:
        yield b"{"
        for _ in range(MAX_REQUEST_BODY_BYTES // 1024 + 1):
            yield piece
        yield b"}"

    response = client.post(LOGIN_URL, content=pieces(), headers=JSON_HEADERS)

    assert "content-length" not in response.request.headers
    assert_error(response, 413, "payload_too_large")


def test_every_endpoint_that_reads_a_body_is_covered() -> None:
    # The limit sits in front of the whole application, not in one router.
    client = TestClient(create_app())
    body = body_of_size(MAX_REQUEST_BODY_BYTES + 1)

    for method, path in (
        ("POST", "/auth/register"),
        ("POST", "/auth/login"),
        ("POST", "/auth/refresh"),
        ("POST", "/auth/logout"),
        ("PUT", "/users/profile"),
        ("PUT", "/users/preferences"),
        ("PUT", "/users/notification-settings"),
    ):
        response = client.request(method, api_url(path), content=body, headers=JSON_HEADERS)
        assert_error(response, 413, "payload_too_large")


def test_a_413_carries_the_cors_headers() -> None:
    # CORS is the outermost layer, so a browser client can read this error too.
    origin = "http://localhost:3000"
    settings = Settings(_env_file=None, cors_allowed_origins=origin)
    client = TestClient(create_app(settings))

    response = client.post(
        LOGIN_URL,
        content=body_of_size(MAX_REQUEST_BODY_BYTES + 1),
        headers={**JSON_HEADERS, "Origin": origin},
    )

    assert_error(response, 413, "payload_too_large")
    assert response.headers["access-control-allow-origin"] == origin


# The middleware on its own, fed with hand-written ASGI messages. This shows
# what a test client cannot: WHEN the middleware gives up.
def http_scope(headers: list[tuple[bytes, bytes]] | None = None) -> dict[str, Any]:
    """Return the description of one POST request, as the server hands it to the application."""
    return {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/v1/auth/login",
        "raw_path": b"/api/v1/auth/login",
        "query_string": b"",
        "root_path": "",
        "headers": headers or [],
        "server": ("testserver", 80),
        "client": ("testclient", 50000),
    }


def run_middleware(
    scope: dict[str, Any], incoming: list[dict[str, Any]], *, limit: int
) -> tuple[list[dict[str, Any]], list[int], int]:
    """Run the middleware once. Return (messages sent, body sizes the app saw, receive calls)."""
    sent: list[dict[str, Any]] = []
    seen_by_the_app: list[int] = []
    receive_calls = 0

    async def inner_app(inner_scope: Any, receive: Any, send: Any) -> None:
        size = 0
        while True:
            message = await receive()
            size += len(message.get("body", b""))
            if not message.get("more_body", False):
                break
        seen_by_the_app.append(size)
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive() -> dict[str, Any]:
        nonlocal receive_calls
        receive_calls += 1
        return incoming.pop(0)

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    middleware = RequestLimitsMiddleware(inner_app, max_body_bytes=limit)
    asyncio.run(middleware(scope, receive, send))
    return sent, seen_by_the_app, receive_calls


def test_a_declared_size_over_the_limit_is_refused_without_reading_the_body() -> None:
    scope = http_scope([(b"content-length", b"1000")])
    incoming = [{"type": "http.request", "body": b"x" * 1000, "more_body": False}]

    sent, seen_by_the_app, receive_calls = run_middleware(scope, incoming, limit=100)

    assert sent[0]["status"] == 413
    assert seen_by_the_app == []
    # Not one byte of the body was asked for.
    assert receive_calls == 0
    # The connection is not closed by the answer: over real HTTP a client
    # that is still sending its body would otherwise see "connection reset"
    # instead of the 413 (found by the smoke test against a real server).
    header_names = {name for name, _value in sent[0]["headers"]}
    assert b"connection" not in header_names


def test_counting_stops_at_the_piece_that_crosses_the_limit() -> None:
    # Four pieces of 40 bytes against a limit of 100: the third piece
    # crosses it, and the fourth is never asked for.
    scope = http_scope()
    incoming = [{"type": "http.request", "body": b"x" * 40, "more_body": True} for _ in range(4)]

    sent, seen_by_the_app, receive_calls = run_middleware(scope, incoming, limit=100)

    assert sent[0]["status"] == 413
    assert seen_by_the_app == []
    assert receive_calls == 3


def test_a_body_within_the_limit_reaches_the_application_whole() -> None:
    # The pieces that were read for counting are handed on, in order.
    scope = http_scope()
    incoming = [
        {"type": "http.request", "body": b"x" * 40, "more_body": True},
        {"type": "http.request", "body": b"y" * 40, "more_body": False},
    ]

    sent, seen_by_the_app, _receive_calls = run_middleware(scope, incoming, limit=100)

    assert sent[0]["status"] == 204
    assert seen_by_the_app == [80]


# ---------------------------------------------------------------------
# The bound on the details of a 422
# ---------------------------------------------------------------------
def test_a_422_lists_at_most_twenty_problems() -> None:
    # Every unknown key is one problem. 500 of them fit into the body limit;
    # the answer still lists MAX_VALIDATION_DETAILS only, so it cannot be
    # many times larger than the request.
    assert MAX_VALIDATION_DETAILS == 20
    client = TestClient(create_app())
    body = body_with_unknown_keys(500)
    assert len(body) <= MAX_REQUEST_BODY_BYTES

    response = client.post(LOGIN_URL, content=body, headers=JSON_HEADERS)

    assert_error(response, 422, "validation_error")
    details = response.json()["error"]["details"]
    assert len(details) == MAX_VALIDATION_DETAILS
    assert len(response.content) < len(body)


def test_an_ordinary_mistake_is_still_listed_in_full() -> None:
    client = TestClient(create_app())

    response = client.post(LOGIN_URL, json={})

    assert_error(response, 422, "validation_error")
    fields = {tuple(detail["loc"]) for detail in response.json()["error"]["details"]}
    assert fields == {("body", "email"), ("body", "password")}


# ---------------------------------------------------------------------
# 2. The waiting line
# ---------------------------------------------------------------------
def test_the_gate_admits_as_many_requests_as_the_pool_has_connections() -> None:
    # MAX_REQUESTS_IN_APP must equal what the connection pool can hand out;
    # a larger number brings the stall back, a smaller one wastes capacity.
    # An engine built like the application's (no pool arguments) is asked.
    # Creating it connects to nothing. "_max_overflow" is the only place
    # where SQLAlchemy keeps that number.
    engine = create_engine("postgresql+psycopg://nobody@127.0.0.1:1/nothing")
    try:
        capacity = engine.pool.size() + engine.pool._max_overflow  # type: ignore[attr-defined]
    finally:
        engine.dispose()

    assert MAX_REQUESTS_IN_APP == capacity == 15
    assert request_limits.new_request_gate()._value == MAX_REQUESTS_IN_APP


def test_a_full_gate_makes_a_request_wait_but_never_the_liveness_check() -> None:
    # No database: the waiting request asks for a path that does not exist.
    application = create_app()
    assert LIVENESS_PATH == api_url("/health")
    outcome: dict[str, Any] = {}

    async def scenario() -> None:
        gate = asyncio.Semaphore(1)
        application.state.request_gate = gate
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Someone else is inside the application: the gate is full.
            await gate.acquire()

            waiting = asyncio.ensure_future(client.get(api_url("/no-such-endpoint")))
            health = await asyncio.wait_for(client.get(LIVENESS_PATH), timeout=5)
            outcome["health"] = health.status_code
            # Give the other request every chance to slip past the gate.
            await asyncio.sleep(0.2)
            outcome["waiting_done_while_full"] = waiting.done()

            gate.release()
            answered = await asyncio.wait_for(waiting, timeout=5)
            outcome["waiting_status"] = answered.status_code
            # The request gave its place back when it was done.
            outcome["free_places"] = gate._value

    try:
        asyncio.run(scenario())
    finally:
        application.state.request_gate = None

    assert outcome == {
        "health": 200,
        "waiting_done_while_full": False,
        "waiting_status": 404,
        "free_places": 1,
    }


def test_an_application_that_was_not_started_has_no_gate() -> None:
    # create_app() alone creates no gate (it belongs to a running event
    # loop); every request then passes straight through.
    application = create_app()

    assert getattr(application.state, "request_gate", None) is None
    assert TestClient(application).get(api_url("/health")).status_code == 200


TWO_STEPS_URL: str = "/api/v1/_test/two-steps"


def application_with_a_small_pool(engine: Engine) -> FastAPI:
    """Build the application on a pool of two connections, with one test-only route.

    The route does what every signed-in request does: a dependency runs a
    statement (the session now holds a connection), and then the endpoint
    runs another one. FastAPI gives each of the two steps a worker thread of
    its own, and that hand-over is where the stall happened.
    """
    application = create_app()

    def sessions_of_the_small_pool() -> Iterator[Session]:
        session = Session(engine)
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = sessions_of_the_small_pool

    def first_step(db: DbSession) -> int:
        return db.execute(text("SELECT 1")).scalar_one()

    @application.get(TWO_STEPS_URL)
    def two_steps(first: Annotated[int, Depends(first_step)], db: DbSession) -> dict[str, int]:
        return {"sum": first + db.execute(text("SELECT 1")).scalar_one()}

    return application


def burst(application: FastAPI, requests: int, *, places: int | None) -> list[int]:
    """Send this many requests at the same moment; return their status codes.

    "places" is the size of the gate; None means "no gate", which is how the
    API behaved before the fix.
    """

    async def scenario() -> list[int]:
        application.state.request_gate = None if places is None else asyncio.Semaphore(places)
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", timeout=60
        ) as client:
            answers = await asyncio.gather(*(client.get(TWO_STEPS_URL) for _ in range(requests)))
        return [answer.status_code for answer in answers]

    try:
        return asyncio.run(scenario())
    finally:
        application.state.request_gate = None


@pytest.mark.db
def test_a_burst_larger_than_threads_plus_connections_is_served_without_a_503(
    db_engine: Engine, app_settings: Settings
) -> None:
    # Review finding: about 56 simultaneous signed-in requests stalled the
    # API for the pool timeout and most of them ended as 503. The same
    # situation in small: a pool of 2 connections, 40 worker threads (the
    # framework's number) and 60 requests at once. With a gate as large as
    # the pool every request is served.
    engine = create_engine(
        app_settings.active_database_url,
        pool_size=2,
        max_overflow=0,
        # How long a request waits for a connection before it gives up (503).
        pool_timeout=3,
        connect_args={"connect_timeout": 5},
    )
    try:
        application = application_with_a_small_pool(engine)

        started = time.perf_counter()
        statuses = burst(application, 60, places=2)
        seconds = time.perf_counter() - started
    finally:
        engine.dispose()

    assert statuses == [200] * 60
    # Nobody waited for the pool timeout.
    assert seconds < 3


# ---------------------------------------------------------------------
# 3. An error after the answer was sent
# ---------------------------------------------------------------------
def test_an_error_while_the_session_is_closed_is_logged_by_its_class_name_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review finding: the request's session is closed AFTER the response has
    # been sent. If that close fails, the error passed every handler and the
    # server printed it with the driver's message. It is now caught by the
    # outer middleware. The marker stands for what that message would hold.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    application = create_app()

    def failing_teardown() -> Iterator[None]:
        yield
        raise sqlalchemy.exc.OperationalError("ROLLBACK", {"m": marker}, Exception(marker))

    @application.get("/api/v1/_test/late-error")
    def late_error(_resource: Annotated[None, Depends(failing_teardown)]) -> dict[str, bool]:
        return {"ok": True}

    # raise_server_exceptions=True (the default): an error that left the
    # application would be raised right here, by the request itself.
    response = TestClient(application).get("/api/v1/_test/late-error")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    records = warnings_of(caplog)
    assert len(records) == 1
    message = records[0].getMessage()
    assert "error after the response was sent" in message
    assert "GET /api/v1/_test/late-error" in message
    assert "OperationalError" in message
    assert marker not in caplog.text
    # The request line of the logging middleware is still there: 200.
    assert "GET /api/v1/_test/late-error -> 200" in caplog.text
