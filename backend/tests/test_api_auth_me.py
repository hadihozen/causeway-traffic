"""Tests of GET /api/v1/auth/me: "who am I?".

The app calls this endpoint after every sign-in, because the token answers of
guest, register and login deliberately hold no user object. What is checked
(Phase 3 contract, sections 3.4, 3.5 "UserResponse", 4.1 and 6.4):

- the answer has exactly the seven fields of UserResponse and their values
  are the values of the users row; nothing about credentials is in it;
- the answer comes from the ROW, read again in every request: a changed
  role or name shows at once, with the same token;
- the endpoint only reads: it changes neither last_login_at nor updated_at;
- the token is taken from the Authorization header and from nowhere else
  (not from the URL, not from a cookie).

What happens with a token that must be refused is in
test_api_auth_access_token.py.

Most users here come from the fixture "make_access_user" (a row from the
Phase 2 factories plus a directly signed token). It hashes no password, so
the tests are fast.

How an "assert" is written in this file: the value is put into a plain
variable first, and the "assert" compares that variable. When an assert
fails, pytest prints the objects that took part in it; a request call written
inside the assert would be printed with its headers, token included.
"""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User
from tests.api_fixtures import (
    ApiUser,
    api_url,
    assert_error,
    assert_status,
    set_user_columns,
)

pytestmark = pytest.mark.db

ME_URL: str = api_url("/auth/me")

# The fields of UserResponse (contract 3.5), in alphabetical order.
USER_RESPONSE_KEYS: list[str] = [
    "created_at",
    "display_name",
    "email",
    "id",
    "is_guest",
    "last_login_at",
    "role",
]

# A value that no write of today can produce (contract 9.3, rule 3).
OLD: datetime = datetime(2020, 1, 1, tzinfo=UTC)

MakeAccessUser = Callable[..., ApiUser]


def load_user(session: Session, user_id: object) -> User:
    """Return the users row as it is stored NOW (not a copy the session kept)."""
    statement = select(User).where(User.id == user_id).execution_options(populate_existing=True)
    return session.execute(statement).scalar_one()


# ---------------------------------------------------------------------
# What the answer holds
# ---------------------------------------------------------------------
def test_me_returns_the_fields_of_the_users_row(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule (4.1, 3.5): GET /auth/me is UserResponse built from the users row
    # of the token's "sub": seven fields, each with the stored value.
    response = client.get(ME_URL, headers=registered_user.headers)

    assert_status(response, 200)
    body = response.json()
    keys = sorted(body)
    assert keys == USER_RESPONSE_KEYS

    row = load_user(db_session, registered_user.id)
    assert body["id"] == str(row.id)
    assert body["email"] == row.email
    assert body["email"] == registered_user.email
    assert body["display_name"] == row.display_name
    assert body["is_guest"] is False
    assert body["role"] == "user"
    # Times are ISO 8601 text WITH an offset (contract 3.5); the app parses
    # the offset and does not assume a fixed text form.
    created_at = datetime.fromisoformat(body["created_at"])
    last_login_at = datetime.fromisoformat(body["last_login_at"])
    assert created_at.tzinfo is not None
    assert last_login_at.tzinfo is not None
    assert created_at == row.created_at
    assert last_login_at == row.last_login_at


def test_me_of_a_guest_has_no_email(client: TestClient, make_access_user: MakeAccessUser) -> None:
    # Rule (4.1): for a guest "email" is null and "is_guest" is true. The
    # same seven fields are present; null is a value, not a missing key.
    guest = make_access_user(guest=True)

    response = client.get(ME_URL, headers=guest.headers)

    assert_status(response, 200)
    body = response.json()
    keys = sorted(body)
    assert keys == USER_RESPONSE_KEYS
    assert body["id"] == str(guest.id)
    assert body["email"] is None
    assert body["display_name"] is None
    assert body["is_guest"] is True
    assert body["role"] == "user"


def test_me_shows_null_for_a_user_who_never_signed_in(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (3.5): last_login_at is "datetime | None". The row of this user
    # was inserted directly, so no login was ever recorded.
    user = make_access_user()

    response = client.get(ME_URL, headers=user.headers)

    assert_status(response, 200)
    assert response.json()["last_login_at"] is None


def test_me_never_shows_credentials_or_internal_columns(
    client: TestClient, registered_user: ApiUser
) -> None:
    # Rule S-20: password_hash never appears in any response. UserResponse
    # also has no is_active and no updated_at (contract 3.5). The user here
    # really has an Argon2id hash in its row, so a leak would be visible.
    response = client.get(ME_URL, headers=registered_user.headers)

    assert_status(response, 200)
    keys = set(response.json())
    for forbidden_key in ("password_hash", "password", "is_active", "updated_at"):
        assert forbidden_key not in keys
    text = response.text
    hash_is_in_body = "$argon2" in text
    assert not hash_is_in_body, "the answer of GET /auth/me contains a password hash"
    assert registered_user.password is not None
    password_is_in_body = registered_user.password in text
    assert not password_is_in_body, "the answer of GET /auth/me contains the password"
    token_is_in_body = registered_user.access_token in text
    assert not token_is_in_body, "the answer of GET /auth/me repeats the access token"


def test_me_answers_for_the_user_of_the_token(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (3.4): the user is the one named by the token's "sub". Two users,
    # two tokens, two different answers.
    first = make_access_user(display_name="First")
    second = make_access_user(display_name="Second")

    first_body = client.get(ME_URL, headers=first.headers).json()
    second_body = client.get(ME_URL, headers=second.headers).json()

    assert first_body["id"] == str(first.id)
    assert first_body["display_name"] == "First"
    assert second_body["id"] == str(second.id)
    assert second_body["display_name"] == "Second"


# ---------------------------------------------------------------------
# The answer comes from the row, in every request
# ---------------------------------------------------------------------
def test_the_role_is_read_from_the_row_in_every_request(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (exit checklist): role and guest status are read from the users
    # row on every request, never from the token. ONE unchanged token; the
    # role in the answer follows the row at once, in both directions.
    user = make_access_user(role="user")
    role_before = client.get(ME_URL, headers=user.headers).json()["role"]

    set_user_columns(db_session, user.id, role="admin")
    role_after = client.get(ME_URL, headers=user.headers).json()["role"]

    set_user_columns(db_session, user.id, role="field_surveyor")
    role_last = client.get(ME_URL, headers=user.headers).json()["role"]

    assert role_before == "user"
    assert role_after == "admin"
    assert role_last == "field_surveyor"


def test_a_changed_name_shows_in_the_next_request(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (3.4): the users row is loaded in EVERY request (one SELECT), so
    # nothing about the user is remembered between two requests.
    user = make_access_user(display_name="Before")
    name_before = client.get(ME_URL, headers=user.headers).json()["display_name"]

    set_user_columns(db_session, user.id, display_name="After")
    name_after = client.get(ME_URL, headers=user.headers).json()["display_name"]

    assert name_before == "Before"
    assert name_after == "After"


def test_me_only_reads(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule RT-4: users.last_login_at is written by guest, login and register
    # only. GET /auth/me is a read: it must leave last_login_at and
    # updated_at alone. Recipe of contract 9.3, rule 3: store an old value
    # first, act, compare.
    user = make_access_user()
    set_user_columns(db_session, user.id, last_login_at=OLD, updated_at=OLD)

    response = client.get(ME_URL, headers=user.headers)

    assert_status(response, 200)
    shown_last_login = datetime.fromisoformat(response.json()["last_login_at"])
    assert shown_last_login == OLD
    row = load_user(db_session, user.id)
    assert row.last_login_at == OLD
    assert row.updated_at == OLD


# ---------------------------------------------------------------------
# Where the token is taken from
# ---------------------------------------------------------------------
def test_me_without_a_token_is_401_not_authenticated(client: TestClient) -> None:
    # Rule (3.1, 3.4): no Authorization header at all -> not_authenticated,
    # with the header that names the expected kind of credentials.
    response = client.get(ME_URL)

    assert_error(response, 401, "not_authenticated")
    challenge = response.headers.get("www-authenticate")
    assert challenge == "Bearer"


@pytest.mark.parametrize("parameter_name", ["access_token", "token"])
def test_a_token_in_the_url_is_not_read(
    client: TestClient, make_access_user: MakeAccessUser, parameter_name: str
) -> None:
    # Rule S-13: an access token travels only in the Authorization header,
    # never in a URL (a URL reaches access logs and browser histories). A
    # VALID token in the query string is therefore the same as no token.
    user = make_access_user()

    response = client.get(ME_URL, params={parameter_name: user.access_token})

    assert_error(response, 401, "not_authenticated")


def test_a_token_in_a_cookie_is_not_read(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (section 4, conventions): "never a cookie". The API uses no
    # cookies at all, which is also why CORS runs without credentials.
    user = make_access_user()

    response = client.get(ME_URL, headers={"Cookie": f"access_token={user.access_token}"})

    assert_error(response, 401, "not_authenticated")


def test_me_accepts_get_only(client: TestClient, make_access_user: MakeAccessUser) -> None:
    # Rule (3.1): a wrong HTTP method is 405 method_not_allowed in the one
    # error shape, also with a valid token.
    user = make_access_user()

    response = client.post(ME_URL, headers=user.headers)

    assert_error(response, 405, "method_not_allowed")
