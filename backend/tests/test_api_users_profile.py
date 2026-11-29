"""GET and PUT /api/v1/users/profile: reading the account and changing the display name.

What is checked here:
- GET returns the fields of UserResponse for the user the token belongs to,
  and nothing else (no password hash, no is_active, no updated_at);
- a guest gets email null and is_guest true;
- PUT changes display_name only: it strips the text, null clears it, and the
  ORM update also writes users.updated_at;
- a bad body is a 422 and the row is not touched at all;
- a guest may set a name, and one user's PUT never changes another user's row;
- who is let in, for all six /users endpoints at once (the last part of the
  file): a guest and a registered user are, a request without a token, with
  an expired or malformed token or of a switched-off account is not;
- with PostgreSQL down the answer is a 503 that gives nothing away.

How the tests are built (contract, section 9.3):
- The signed-in users come from the fixture "make_access_user". It inserts
  the row with a factory and signs a token directly, so these tests do not
  depend on the auth endpoints.
- "Look at the stored row" always means a fresh SELECT: stored_user() makes
  the test session forget what it loaded before it reads.
- PostgreSQL's now() does not move inside one test (the whole test is one
  transaction). To prove that a request wrote updated_at, an old value is
  stored first and the test asserts that it is gone afterwards. The same
  old value proves the opposite for a refused request: still there means
  nothing was written.
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models import NotificationSetting, User, UserPreference
from tests.api_fixtures import (
    ApiUser,
    api_url,
    assert_error,
    assert_status,
    auth_headers,
    expired_access_token,
    set_user_columns,
)
from tests.factories import FAKE_PASSWORD_HASH

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

PROFILE_URL: str = api_url("/users/profile")

# A moment clearly in the past, stored in updated_at before a request.
OLD: datetime = datetime(2020, 1, 1, tzinfo=UTC)

# Exactly the fields of UserResponse (contract, section 3.5).
USER_RESPONSE_KEYS: set[str] = {
    "id",
    "email",
    "display_name",
    "is_guest",
    "role",
    "created_at",
    "last_login_at",
}

# The fixture "make_access_user" is a function; this is its type for the hints.
MakeAccessUser = Callable[..., ApiUser]


def stored_user(db_session: Session, user_id: uuid.UUID) -> User:
    """Read the users row with a fresh SELECT (the session forgets what it held first)."""
    db_session.expire_all()
    user = db_session.get(User, user_id)
    assert user is not None, "the users row has disappeared"
    return user


# ---------------------------------------------------------------------
# GET /users/profile
# ---------------------------------------------------------------------
def test_get_returns_the_account_of_the_token(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.5, 4.3): GET /users/profile answers 200 with exactly the fields of
    # UserResponse, for the user the token belongs to.
    user = make_access_user(display_name="Aisyah")

    response = client.get(PROFILE_URL, headers=user.headers)

    assert response.status_code == 200, response.text
    body = response.json()
    row = stored_user(db_session, user.id)
    assert set(body) == USER_RESPONSE_KEYS
    assert body["id"] == str(user.id)
    assert body["email"] == row.email
    assert body["email"] is not None
    assert body["display_name"] == "Aisyah"
    assert body["is_guest"] is False
    assert body["role"] == "user"
    assert datetime.fromisoformat(body["created_at"]) == row.created_at
    # The factory row has never logged in.
    assert body["last_login_at"] is None


def test_get_never_returns_the_password_hash(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.5, S-20): password_hash never appears in a response, under any key.
    user = make_access_user()

    response = client.get(PROFILE_URL, headers=user.headers)

    assert response.status_code == 200, response.text
    assert "password_hash" not in response.json()
    # The factory stores this text in users.password_hash. It must not appear
    # anywhere in the answer, under any key.
    assert FAKE_PASSWORD_HASH not in response.text


def test_get_shows_the_role_stored_in_the_row(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.4, S-12): the role in the answer is the one stored in the users row;
    # the token carries no role.
    surveyor = make_access_user(role="field_surveyor")

    response = client.get(PROFILE_URL, headers=surveyor.headers)

    assert response.status_code == 200, response.text
    assert response.json()["role"] == "field_surveyor"


def test_get_for_a_guest_has_no_email_and_is_guest_true(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a guest may read its profile; email is null and is_guest true.
    guest = make_access_user(guest=True)

    response = client.get(PROFILE_URL, headers=guest.headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == USER_RESPONSE_KEYS
    assert body["id"] == str(guest.id)
    assert body["email"] is None
    assert body["is_guest"] is True
    assert body["role"] == "user"


def test_get_without_a_token_is_refused(client: TestClient) -> None:
    # Rule (contract 4): an "any user" endpoint without an Authorization header is 401
    # not_authenticated.
    response = client.get(PROFILE_URL)

    assert_error(response, 401, "not_authenticated")


# ---------------------------------------------------------------------
# PUT /users/profile
# ---------------------------------------------------------------------
def test_put_sets_the_display_name_and_strips_it(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.5, 4.3): PUT stores the display name with the spaces around it removed,
    # answers with the profile after the change, and a following GET shows it.
    user = make_access_user(display_name="Before")

    response = client.put(
        PROFILE_URL, json={"display_name": "  Nur Aisyah  "}, headers=user.headers
    )

    # The answer is the profile after the change.
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == USER_RESPONSE_KEYS
    assert body["id"] == str(user.id)
    assert body["display_name"] == "Nur Aisyah"
    # A following GET shows it too.
    shown = client.get(PROFILE_URL, headers=user.headers)
    assert shown.json()["display_name"] == "Nur Aisyah"
    # And it is what the table holds.
    assert stored_user(db_session, user.id).display_name == "Nur Aisyah"


def test_put_null_clears_the_display_name(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.10): the key display_name is required but may be null, and null clears
    # the stored name.
    user = make_access_user(display_name="Before")

    response = client.put(PROFILE_URL, json={"display_name": None}, headers=user.headers)

    assert response.status_code == 200, response.text
    assert response.json()["display_name"] is None
    shown = client.get(PROFILE_URL, headers=user.headers)
    assert shown.json()["display_name"] is None
    assert stored_user(db_session, user.id).display_name is None


def test_put_logs_the_user_by_id_and_never_the_name(
    client: TestClient, make_access_user: MakeAccessUser, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 6.5): a request body is never logged, and a log line
    # names a user by id only. A display name is personal data, so neither
    # the new name nor the one it replaces may reach the log.
    caplog.set_level(logging.DEBUG, logger="app")
    # Both names are built at run time, so that the texts searched for below
    # can be nowhere else by accident.
    old_name = f"Old {uuid.uuid4().hex}"
    new_name = f"New {uuid.uuid4().hex}"
    user = make_access_user(display_name=old_name)

    response = client.put(PROFILE_URL, json={"display_name": new_name}, headers=user.headers)

    assert response.status_code == 200, response.text
    assert response.json()["display_name"] == new_name
    # The change did leave one record of the service, and it carries the id
    # (without this check an empty log would pass the test).
    service_records = [record for record in caplog.records if record.name == "app.services.users"]
    assert len(service_records) == 1
    assert str(user.id) in service_records[0].getMessage()
    assert new_name not in caplog.text
    assert old_name not in caplog.text
    # A plain True/False, so that a failure does not print the token itself.
    token_was_logged = user.access_token in caplog.text
    assert not token_was_logged


def test_put_writes_updated_at(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.11; docs/database_design.md section 1, "Time"): changing the name also
    # writes users.updated_at. An old value is stored first (contract 9.3, rule 3).
    user = make_access_user(display_name="Before")
    # Store an old value first: "updated_at is not NULL" would be true for any
    # code, because the column is NOT NULL with a default.
    set_user_columns(db_session, user.id, updated_at=OLD)
    assert stored_user(db_session, user.id).updated_at == OLD

    response = client.put(PROFILE_URL, json={"display_name": "After"}, headers=user.headers)

    assert response.status_code == 200, response.text
    assert stored_user(db_session, user.id).updated_at != OLD


def test_put_changes_nothing_but_the_display_name(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): PUT /users/profile changes display_name only. E-mail, role,
    # is_guest, is_active, created_at and the password hash stay as they were.
    user = make_access_user(display_name="Before")
    before = stored_user(db_session, user.id)
    email, role, is_guest, is_active = before.email, before.role, before.is_guest, before.is_active
    created_at = before.created_at

    response = client.put(PROFILE_URL, json={"display_name": "After"}, headers=user.headers)

    assert response.status_code == 200, response.text
    after = stored_user(db_session, user.id)
    assert after.display_name == "After"
    assert (after.email, after.role, after.is_guest, after.is_active) == (
        email,
        role,
        is_guest,
        is_active,
    )
    assert after.created_at == created_at
    assert after.password_hash == FAKE_PASSWORD_HASH


def test_put_the_same_name_twice_is_not_an_error(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a second identical PUT is not an error.
    user = make_access_user(display_name="Before")

    first = client.put(PROFILE_URL, json={"display_name": "Same"}, headers=user.headers)
    second = client.put(PROFILE_URL, json={"display_name": "Same"}, headers=user.headers)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert second.json()["display_name"] == "Same"
    assert stored_user(db_session, user.id).display_name == "Same"


def test_put_accepts_exactly_80_characters(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.5): the upper limit of the schema equals the column, users.display_name
    # VARCHAR(80). 80 characters are accepted.
    # users.display_name is VARCHAR(80): the longest name the column can hold
    # must be accepted, and one character more must be refused (next test).
    user = make_access_user()
    longest = "n" * 80

    response = client.put(PROFILE_URL, json={"display_name": longest}, headers=user.headers)

    assert response.status_code == 200, response.text
    assert stored_user(db_session, user.id).display_name == longest


def test_put_counts_the_length_after_stripping(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.5): the text is stripped first and measured afterwards, so spaces
    # around an 80-character name do not make it too long.
    user = make_access_user()
    longest = "n" * 80

    response = client.put(
        PROFILE_URL, json={"display_name": f"   {longest}   "}, headers=user.headers
    )

    assert response.status_code == 200, response.text
    assert stored_user(db_session, user.id).display_name == longest


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"display_name": "n" * 81}, id="81-characters"),
        pytest.param({"display_name": ""}, id="empty-text"),
        pytest.param({"display_name": "     "}, id="spaces-only"),
        pytest.param({"display_name": "Tab\tinside"}, id="control-character-tab"),
        pytest.param({"display_name": "Line\nbreak"}, id="control-character-line-break"),
        pytest.param({"display_name": "Nul\x00inside"}, id="control-character-nul"),
        pytest.param({"display_name": 12345}, id="a-number-instead-of-text"),
        pytest.param({"display_name": ["After"]}, id="a-list-instead-of-text"),
        pytest.param({}, id="missing-key"),
        pytest.param({"display_name": "After", "email": "other@example.com"}, id="extra-key-email"),
        pytest.param({"display_name": "After", "role": "admin"}, id="extra-key-role"),
        pytest.param({"display_name": "After", "is_guest": False}, id="extra-key-is_guest"),
        pytest.param({"display_name": "After", "is_active": True}, id="extra-key-is_active"),
        pytest.param({"display_name": "After", "password": "x" * 12}, id="extra-key-password"),
    ],
)
def test_put_with_a_bad_body_is_a_422_and_the_row_is_unchanged(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    body: dict[str, Any],
) -> None:
    # Rule (contract 3.5, 3.10, 4.3): a display name has 1 to 80 characters after stripping
    # and no control character, the key is required, and unknown keys (email, role, is_guest,
    # ...) are refused. Each is a 422 validation_error and nothing is written.
    user = make_access_user(display_name="Before")
    # With an old updated_at in place, "still old" after the request proves
    # that no UPDATE reached the row at all.
    set_user_columns(db_session, user.id, updated_at=OLD)
    before = stored_user(db_session, user.id)
    email, role, is_guest = before.email, before.role, before.is_guest

    response = client.put(PROFILE_URL, json=body, headers=user.headers)

    assert_error(response, 422, "validation_error")
    after = stored_user(db_session, user.id)
    assert after.display_name == "Before"
    assert (after.email, after.role, after.is_guest) == (email, role, is_guest)
    assert after.updated_at == OLD


def test_put_validation_error_names_the_field(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.1): each item of error.details says in "loc" which field was refused.
    user = make_access_user()

    response = client.put(PROFILE_URL, json={"display_name": "n" * 81}, headers=user.headers)

    assert_error(response, 422, "validation_error")
    details = response.json()["error"]["details"]
    assert [detail["loc"] for detail in details] == [["body", "display_name"]]


def test_put_without_a_token_is_refused_and_changes_nothing(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4): PUT without an Authorization header is 401 not_authenticated and
    # writes nothing, also when the body is valid.
    user = make_access_user(display_name="Before")

    # A valid body, so the only thing wrong with the request is the missing token.
    response = client.put(PROFILE_URL, json={"display_name": "After"})

    assert_error(response, 401, "not_authenticated")
    assert stored_user(db_session, user.id).display_name == "Before"


def test_a_guest_may_set_a_display_name(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): guests may use the /users endpoints. Setting a name does not turn a
    # guest into a registered user.
    guest = make_access_user(guest=True)

    response = client.put(PROFILE_URL, json={"display_name": "Guest Name"}, headers=guest.headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["display_name"] == "Guest Name"
    assert body["is_guest"] is True
    assert body["email"] is None
    row = stored_user(db_session, guest.id)
    assert row.display_name == "Guest Name"
    # Setting a name does not turn a guest into a registered user.
    assert row.is_guest is True
    assert row.email is None


def test_put_does_not_change_another_users_row(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): the row that is written is always the row of the token's user, so
    # one user's PUT never touches another user's row.
    first = make_access_user(display_name="First Before")
    second = make_access_user(display_name="Second Before")
    set_user_columns(db_session, second.id, updated_at=OLD)

    response = client.put(PROFILE_URL, json={"display_name": "First After"}, headers=first.headers)

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(first.id)
    assert stored_user(db_session, first.id).display_name == "First After"
    untouched = stored_user(db_session, second.id)
    assert untouched.display_name == "Second Before"
    assert untouched.updated_at == OLD
    # Each token still shows its own account.
    shown = client.get(PROFILE_URL, headers=second.headers).json()
    assert shown["id"] == str(second.id)
    assert shown["display_name"] == "Second Before"


# ---------------------------------------------------------------------
# All six /users endpoints: who is let in
# ---------------------------------------------------------------------
# (method, path, body). Every PUT body is VALID on purpose: the only thing
# wrong with a refused request below is then its token.
USERS_ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/users/profile", None),
    ("PUT", "/users/profile", {"display_name": "After"}),
    ("GET", "/users/preferences", None),
    (
        "PUT",
        "/users/preferences",
        {
            "commuter_type": "tourist",
            "usual_direction": "SG_TO_MY",
            "preferred_checkpoint_code": "TUAS",
            "usual_travel_period": "evening",
            "onboarding_completed": True,
        },
    ),
    ("GET", "/users/notification-settings", None),
    (
        "PUT",
        "/users/notification-settings",
        {
            "high_congestion_enabled": True,
            "wait_threshold_enabled": True,
            "wait_threshold_minutes": 45,
            "weather_enabled": True,
            "holiday_surge_enabled": True,
        },
    ),
]

# Put above a test, this runs it once for each of the six endpoints.
all_users_endpoints = pytest.mark.parametrize(
    ("method", "path", "body"),
    USERS_ENDPOINTS,
    ids=[f"{method} {path}" for method, path, _ in USERS_ENDPOINTS],
)


def call(
    client: TestClient,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """Send one request to a /users endpoint (a GET has no body)."""
    return client.request(method, api_url(path), json=body, headers=headers)


def assert_nothing_was_written(db_session: Session, user_id: uuid.UUID) -> None:
    """Check that a refused request left this user's three resources alone.

    The caller made the user with display_name "Before" and stored OLD in
    updated_at first.
    """
    row = stored_user(db_session, user_id)
    assert row.display_name == "Before"
    assert row.updated_at == OLD
    for model in (UserPreference, NotificationSetting):
        statement = select(func.count()).select_from(model).where(model.user_id == user_id)
        assert db_session.execute(statement).scalar_one() == 0


@all_users_endpoints
@pytest.mark.parametrize("guest", [False, True], ids=["registered", "guest"])
def test_every_users_endpoint_lets_a_registered_user_and_a_guest_in(
    client: TestClient,
    make_access_user: MakeAccessUser,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    guest: bool,
) -> None:
    # Rule (contract 4.3): all six /users endpoints are "any user". A guest may
    # use them like a registered user, because onboarding happens before
    # registration.
    user = make_access_user(guest=guest)

    response = call(client, method, path, body, headers=user.headers)

    assert response.status_code == 200, response.text


@all_users_endpoints
def test_every_users_endpoint_refuses_a_request_without_a_token(
    client: TestClient, method: str, path: str, body: dict[str, Any] | None
) -> None:
    # Rule (contract 3.1, 4): no Authorization header on an "any user"
    # endpoint is 401 not_authenticated, and every 401 names the expected
    # credentials in the WWW-Authenticate header.
    response = call(client, method, path, body)

    assert_error(response, 401, "not_authenticated")
    assert response.headers["www-authenticate"] == "Bearer"


@all_users_endpoints
def test_every_users_endpoint_refuses_a_malformed_token(
    client: TestClient, method: str, path: str, body: dict[str, Any] | None
) -> None:
    # Rule (contract 3.1, 4): a header that carries something that is not an
    # access token is 401 invalid_token (a different code from "no header").
    response = call(client, method, path, body, headers=auth_headers("not-a-token"))

    assert_error(response, 401, "invalid_token")
    assert response.headers["www-authenticate"] == "Bearer"


@all_users_endpoints
def test_every_users_endpoint_refuses_an_expired_token_and_writes_nothing(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    # Rule (contract 3.1, 4): a correctly signed token whose "exp" has passed
    # is 401 token_expired, the code on which the app tries one refresh. The
    # token is built with a time in the past; nothing waits for real time.
    user = make_access_user(display_name="Before")
    set_user_columns(db_session, user.id, updated_at=OLD)
    headers = auth_headers(expired_access_token(user.id))

    response = call(client, method, path, body, headers=headers)

    assert_error(response, 401, "token_expired")
    assert_nothing_was_written(db_session, user.id)


@all_users_endpoints
def test_every_users_endpoint_refuses_an_inactive_account_and_writes_nothing(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    # Rule (contract 3.1, 3.4): a valid token of a user whose is_active is
    # false is 401 account_inactive. The flag is read from the users row,
    # the token itself is perfectly good.
    user = make_access_user(is_active=False, display_name="Before")
    set_user_columns(db_session, user.id, updated_at=OLD)

    response = call(client, method, path, body, headers=user.headers)

    assert_error(response, 401, "account_inactive")
    assert_nothing_was_written(db_session, user.id)


def test_a_switched_off_account_is_refused_on_the_very_next_request(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.4, S-12): the users row is read in EVERY request, so
    # one unchanged token stops working as soon as the row says "inactive".
    user = make_access_user()
    assert_status(client.get(PROFILE_URL, headers=user.headers), 200)

    set_user_columns(db_session, user.id, is_active=False)

    assert_error(client.get(PROFILE_URL, headers=user.headers), 401, "account_inactive")


def test_profile_is_503_when_the_database_is_down(
    api_app: FastAPI,
    client: TestClient,
    make_access_user: MakeAccessUser,
    unreachable_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule (contract 3.1, 4): when PostgreSQL does not answer, an endpoint
    # that needs it answers 503 database_unavailable in the standard shape,
    # and neither the answer nor the log names the host, the user or the
    # driver. "Down" is played by an engine for a port nobody listens on;
    # Docker is not touched.
    caplog.set_level(logging.DEBUG, logger="app")
    user = make_access_user()

    def override_get_db() -> Iterator[Session]:
        session = Session(unreachable_engine)
        try:
            yield session
        finally:
            session.close()

    # From here on every request of this application gets the dead database.
    # The fixture "api_app" removes the override after the test.
    api_app.dependency_overrides[get_db] = override_get_db

    response = client.get(PROFILE_URL, headers=user.headers)

    assert_error(response, 503, "database_unavailable")
    assert response.json()["error"]["details"] == []
    for internal in ("127.0.0.1", "nobody", "psycopg", "Traceback"):
        assert internal not in response.text
    # The driver's own message names the host and the user; it is not logged.
    for internal in ("127.0.0.1", "nobody"):
        assert internal not in caplog.text
    # Only the result of the comparison is asserted, so that a failure cannot
    # print the token into the test report.
    token_was_logged = user.access_token in caplog.text
    assert not token_was_logged
    warnings_logged = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings_logged) == 1
    assert "OperationalError" in warnings_logged[0].getMessage()
