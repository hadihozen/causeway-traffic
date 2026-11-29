"""Fixtures and helpers for the API tests (Phase 3).

conftest.py imports the fixtures of this file in one marked block at its end,
which is what makes pytest find them. Test modules import the HELPER
FUNCTIONS and constants from here (for example
"from tests.api_fixtures import api_url, assert_error"); they never import a
fixture, they just name it as an argument.

How the API under test is tied to the test database
---------------------------------------------------
The Phase 2 fixture "db_session" works on ONE connection inside an outer
transaction that is rolled back after the test. The fixture "api_app" below
replaces the application's database session with one that uses that same
connection, a new session for every request, exactly as production gives
every request its own session. So:

- what a request commits is visible to the test and to later requests,
- what a request does not commit is gone when the request ends,
- and everything is removed by the outer rollback after the test.

Rules for a test that uses "client":

1. Arrange, commit, act, look, assert. After inserting rows with a factory,
   call db_session.commit() before the first request. After a request, look at
   the rows either through db_session (call db_session.expire_all() first) or
   through a reader from session_factory().
2. Never call db_session.rollback() after a request: it would undo what the
   request committed.
3. A reader from session_factory() is READ-ONLY. Never add, flush, commit or
   roll back on it, and never give it to a helper that writes
   (set_user_columns, a factory).

Tokens and failure messages
---------------------------
When a test fails, pytest prints the values that took part in the failing
"assert", and that report is kept and copied around. So nothing here puts a
token into it: ApiUser leaves its tokens out of repr(), and assert_status()
and assert_error() show the body of an answer only when it holds no token.
In a test, check the status of a token answer with assert_status(response,
201) and not with "assert response.status_code == 201, response.text".

Why this file imports so little at its top
------------------------------------------
conftest.py imports this file while pytest starts. An import error here would
stop the collection of EVERY test, the Phase 2 tests included. So the top of
the file imports only things that exist since Phase 2, and everything of
Phase 3 (app.main, app.core.security) is imported INSIDE the fixture or
helper that needs it. A broken Phase 3 module then fails only the tests that
use it. For the same reason this file must not import tests.conftest.
"""

import hashlib
import logging
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select, update
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models import RefreshToken, User
from tests import factories

API_PREFIX: str = "/api/v1"
# Used only by tests; never a real password.
TEST_PASSWORD: str = "test-only-Passw0rd-not-a-secret"


@dataclass(frozen=True)
class ApiUser:
    """A user a test can act as: the id, the tokens and a ready Authorization header.

    repr=False on the fields that hold a password or a token: when an
    "assert" fails, pytest prints the objects that took part in it
    ("where ... = ApiUser(...).id"). Without repr=False that line would show
    the tokens of the test user in the test report.
    """

    id: uuid.UUID
    email: str | None  # None for a guest
    # TEST_PASSWORD when registered through the API, else None
    password: str | None = field(repr=False)
    access_token: str = field(repr=False)
    # None when the user was made without the auth endpoints
    refresh_token: str | None = field(repr=False)
    # {"Authorization": "Bearer <access_token>"}
    headers: dict[str, str] = field(repr=False)


# ---------------------------------------------------------------------
# Helper functions (imported by the test modules)
# ---------------------------------------------------------------------
def api_url(path: str) -> str:
    """Return the full path of an endpoint: api_url("/health") is "/api/v1/health"."""
    return API_PREFIX + path


def auth_headers(access_token: str) -> dict[str, str]:
    """Return the Authorization header that carries this access token."""
    return {"Authorization": f"Bearer {access_token}"}


def unique_email() -> str:
    """Return an e-mail address that no earlier call in this test run returned."""
    return f"api-user-{factories.next_number()}@example.com"


def register_via_api(
    client: TestClient,
    *,
    email: str | None = None,
    password: str = TEST_PASSWORD,
    display_name: str | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """Call POST /auth/register. Without an e-mail a new unique one is used.

    "headers" carries a guest's Authorization header for the guest upgrade.
    """
    body: dict[str, Any] = {
        "email": email if email is not None else unique_email(),
        "password": password,
    }
    if display_name is not None:
        body["display_name"] = display_name
    return client.post(api_url("/auth/register"), json=body, headers=headers)


def login_via_api(client: TestClient, email: str, password: str = TEST_PASSWORD) -> httpx.Response:
    """Call POST /auth/login."""
    return client.post(api_url("/auth/login"), json={"email": email, "password": password})


def guest_via_api(client: TestClient) -> httpx.Response:
    """Call POST /auth/guest."""
    return client.post(api_url("/auth/guest"))


def refresh_via_api(client: TestClient, refresh_token: str) -> httpx.Response:
    """Call POST /auth/refresh with this refresh token."""
    return client.post(api_url("/auth/refresh"), json={"refresh_token": refresh_token})


def logout_via_api(client: TestClient, refresh_token: str) -> httpx.Response:
    """Call POST /auth/logout with this refresh token."""
    return client.post(api_url("/auth/logout"), json={"refresh_token": refresh_token})


def api_user_from_tokens(
    client: TestClient,
    tokens: dict[str, Any],
    *,
    email: str | None = None,
    password: str | None = None,
) -> ApiUser:
    """Build an ApiUser from a token response. Calls GET /auth/me to learn the user's id."""
    headers = auth_headers(tokens["access_token"])
    response = client.get(api_url("/auth/me"), headers=headers)
    # This file is not a test module, so pytest does not rewrite its "assert"
    # statements. Each one therefore carries its own message.
    assert response.status_code == 200, (
        f"GET /auth/me with a fresh access token: expected 200, "
        f"got {response.status_code}: {_safe_text(response)}"
    )
    me = response.json()
    return ApiUser(
        id=uuid.UUID(me["id"]),
        email=email if email is not None else me["email"],
        password=password,
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        headers=headers,
    )


def expired_access_token(user_id: uuid.UUID) -> str:
    """Return a correctly signed access token for this user that expired long ago.

    It is built with a "now" that lies one hour further back than a token
    lives. The age follows ACCESS_TOKEN_EXPIRE_MINUTES, so the token is
    expired whatever lifetime the owner's .env sets. The clock is never moved
    FORWARD for an access token: PyJWT refuses a token that claims to be
    issued in the future.
    """
    from app.core import security  # here, not at the top: see the module docstring

    age = timedelta(seconds=security.access_token_ttl_seconds() + 3600)
    return security.create_access_token(user_id, now=datetime.now(UTC) - age)


def error_code(response: httpx.Response) -> str:
    """Return error.code of an error answer."""
    return response.json()["error"]["code"]


def _safe_text(response: httpx.Response) -> str:
    """Return the body of an answer for a failure message, but never a token.

    An error answer is returned as it is (response.text): by the rules of the
    API it holds no secret, and it is what explains a failed test. An answer
    that holds tokens (a body with "access_token" or "refresh_token") is NOT
    returned: a test report is kept and copied around, and the tokens of a
    test user do not belong in it.
    """
    try:
        body = response.json()
    except ValueError:
        return response.text
    if isinstance(body, dict) and ("access_token" in body or "refresh_token" in body):
        return "<a token response; its body is not shown>"
    return response.text


def assert_status(response: httpx.Response, status_code: int) -> None:
    """Check the status code of an answer; the failure message never shows a token.

    Use it instead of "assert response.status_code == 201, response.text" for
    the endpoints that return tokens (guest, register, login, refresh).
    """
    assert response.status_code == status_code, (
        f"expected {status_code}, got {response.status_code}: {_safe_text(response)}"
    )


def assert_error(response: httpx.Response, status_code: int, code: str) -> None:
    """Check that the response is the expected error, in the one error shape of the API."""
    # "text" is response.text, except when the answer unexpectedly holds
    # tokens (see _safe_text).
    text = _safe_text(response)
    assert response.status_code == status_code, (
        f"expected {status_code} {code}, got {response.status_code}: {text}"
    )
    body = response.json()
    assert isinstance(body, dict) and set(body) == {"error"}, (
        f"expected {status_code} {code} with the single key 'error', got: {text}"
    )
    error = body["error"]
    assert isinstance(error, dict) and set(error) == {"code", "message", "details"}, (
        f"expected {status_code} {code} with the keys code, message and details, got: {text}"
    )
    assert error["code"] == code, (
        f"expected {status_code} {code}, got {response.status_code} {error['code']!r}: {text}"
    )
    assert isinstance(error["message"], str) and error["message"], (
        f"expected {status_code} {code} with a non-empty message, got: {text}"
    )
    assert isinstance(error["details"], list), (
        f"expected {status_code} {code} with a list of details, got: {text}"
    )


def in_utc(moment: datetime) -> datetime:
    """Return the same instant expressed in UTC.

    The database driver hands a timestamp back in the time zone of the
    database session. Subtracting two such values, or adding days to one,
    follows the wall clock of that zone, which differs from "so many times
    24 hours" in a zone with summer time. The API does its arithmetic in
    UTC, so the tests convert first and then calculate.
    """
    return moment.astimezone(UTC)


def sha256_hex(raw: str) -> str:
    """Return the SHA-256 digest of a raw refresh token, as the API stores it."""
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def set_user_columns(session: Session, user_id: uuid.UUID, **columns: Any) -> None:
    """Change columns of one users row and commit.

    Call it with db_session only, never with a reader from session_factory():
    it commits. The commit also makes the session forget the old values of
    every object it holds, so the next read sees the change.
    """
    session.execute(
        update(User)
        .where(User.id == user_id)
        .values(**columns)
        .execution_options(synchronize_session=False)
    )
    session.commit()


def token_rows(session: Session, user_id: uuid.UUID) -> list[RefreshToken]:
    """Return the user's refresh-token rows as they are stored now, oldest first.

    populate_existing makes the session overwrite objects it already holds
    with the stored values, so the result is never stale. It only reads, so
    it may be given db_session or a reader.
    """
    statement = (
        select(RefreshToken)
        .where(RefreshToken.user_id == user_id)
        .order_by(RefreshToken.id)
        .execution_options(populate_existing=True)
    )
    return list(session.execute(statement).scalars())


# ---------------------------------------------------------------------
# Fixtures (registered in conftest.py; all are made new for every test)
# ---------------------------------------------------------------------
@pytest.fixture
def api_app(db_session: Session) -> Iterator[FastAPI]:
    """The application, with its database session tied to this test's transaction."""
    # The Phase 2 fixture "db_session" is bound to ONE connection inside an
    # outer transaction that is rolled back after the test. Every request gets
    # its own session on that same connection, exactly as production gives
    # every request its own session.
    from app.main import create_app  # here, not at the top: see the module docstring

    connection = db_session.get_bind()
    application = create_app()

    def override_get_db() -> Iterator[Session]:
        # One session per request, and it lives for that request only. That is
        # what makes "create_savepoint" safe here: its savepoint is opened and
        # ended before anything else happens on the connection.
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()  # uncommitted work is discarded, as in production

    application.dependency_overrides[get_db] = override_get_db
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def client(api_app: FastAPI) -> TestClient:
    """A test client for api_app.

    It is created WITHOUT a "with" block, so the application's start-up
    (guard, token clean-up, logging set-up) does not run. The start-up tests
    build their own client.
    """
    return TestClient(api_app)


@pytest.fixture
def session_factory(db_session: Session) -> Iterator[Callable[[], Session]]:
    """A function that returns a NEW, READ-ONLY session on the test's connection.

    This is "a new database session" for looking at what the requests stored.
    """
    connection = db_session.get_bind()
    made: list[Session] = []

    def make_reader() -> Session:
        # "rollback_only": this session opens NO savepoint of its own. It only
        # looks at the test's transaction, and closing it changes nothing.
        reader = Session(bind=connection, join_transaction_mode="rollback_only")
        made.append(reader)
        return reader

    yield make_reader
    for reader in reversed(made):
        reader.close()


@pytest.fixture
def make_access_user(db_session: Session) -> Callable[..., ApiUser]:
    """A function that inserts a user and signs an access token for it directly.

    make_access_user(guest=False, role="user", is_active=True, **user_columns)

    It uses no auth endpoint and no Argon2 call, so it is fast and the tests
    of the other areas do not depend on the auth code. The user has no
    refresh token and no usable password.
    """

    def _make(
        *, guest: bool = False, role: str = "user", is_active: bool = True, **user_columns: Any
    ) -> ApiUser:
        from app.core import security  # here, not at the top: see the module docstring

        make_row = factories.make_guest if guest else factories.make_user
        user = make_row(db_session, role=role, is_active=is_active, **user_columns)
        # The plain values are taken before the commit: a commit makes the
        # session forget loaded values, and reading them again costs a query.
        user_id, email = user.id, user.email
        db_session.commit()

        access_token = security.create_access_token(user_id, now=datetime.now(UTC))
        return ApiUser(
            id=user_id,
            email=email,
            password=None,
            access_token=access_token,
            refresh_token=None,
            headers=auth_headers(access_token),
        )

    return _make


@pytest.fixture
def restore_app_logging() -> Iterator[None]:
    """Put the logger "app" back as it was before the test.

    The application's start-up calls configure_logging(), which adds a handler
    and sets a level. Without this fixture a start-up test would change what
    "caplog" sees in every later test.
    """
    app_logger = logging.getLogger("app")
    handlers = app_logger.handlers[:]
    level = app_logger.level
    propagate = app_logger.propagate
    yield
    app_logger.handlers[:] = handlers
    app_logger.setLevel(level)
    app_logger.propagate = propagate


@pytest.fixture
def registered_user(client: TestClient) -> ApiUser:
    """A registered user created through POST /auth/register, with TEST_PASSWORD."""
    email = unique_email()
    response = register_via_api(client, email=email)
    assert response.status_code == 201, (
        f"POST /auth/register: expected 201, got {response.status_code}: {_safe_text(response)}"
    )
    return api_user_from_tokens(client, response.json(), email=email, password=TEST_PASSWORD)


@pytest.fixture
def guest_user(client: TestClient) -> ApiUser:
    """A guest created through POST /auth/guest."""
    response = guest_via_api(client)
    assert response.status_code == 201, (
        f"POST /auth/guest: expected 201, got {response.status_code}: {_safe_text(response)}"
    )
    return api_user_from_tokens(client, response.json())


@pytest.fixture
def unreachable_engine() -> Iterator[Engine]:
    """An engine that stands for "PostgreSQL is down".

    Nothing listens on port 1 of this PC, so every connection attempt fails
    within two seconds. The URL carries no password.
    """
    url = URL.create(
        "postgresql+psycopg",
        username="nobody",
        host="127.0.0.1",
        port=1,
        database="causeway_traffic_test",
    )
    engine = create_engine(url, connect_args={"connect_timeout": 2})
    yield engine
    engine.dispose()
