"""Tests of POST /api/v1/auth/guest: an account without e-mail address and password.

A guest is a real users row (is_guest = true). The app creates one on first
start, so that preferences and travel plans have an owner before the user
decides to register. The only way back into a guest account is its refresh
token; that is why the test "a guest is the same user after the access token
has expired" matters most in this file (Phase 3 contract, section 9.6).

What is checked (contract sections 4.1, 4.3, 5 "RT-1, RT-2, RT-4" and 6.5):

- every call creates a NEW guest row without credentials and one refresh
  token, of which only the SHA-256 digest is stored;
- the endpoint reads neither a body nor an Authorization header;
- the guest's access token works on the endpoints for "any user";
- after the access token has expired, the refresh token leads back to the
  same users.id;
- the creation is logged with the two ids and nothing else.

A guest cannot log in: there is no address and no password to type. That
case is the "unknown e-mail" test of test_api_auth_login.py. How a guest
becomes a registered account is in test_api_auth_register.py.

Creating a guest computes no password hash, so these tests are fast.

How an "assert" is written in this file: a token is never compared inside an
"assert". The comparison is first turned into a plain True or False, because
pytest prints the values of a failing assert, and a token does not belong in
a test report. The status of a token answer is checked with assert_status(),
which never prints the body.
"""

import logging
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import get_settings
from app.models import User
from tests.api_fixtures import (
    ApiUser,
    api_url,
    api_user_from_tokens,
    assert_error,
    assert_status,
    auth_headers,
    expired_access_token,
    guest_via_api,
    in_utc,
    refresh_via_api,
    sha256_hex,
    token_rows,
)

pytestmark = pytest.mark.db

GUEST_URL: str = api_url("/auth/guest")
ME_URL: str = api_url("/auth/me")

# The four fields of TokenResponse (contract 3.7), in alphabetical order.
TOKEN_RESPONSE_KEYS: list[str] = ["access_token", "expires_in", "refresh_token", "token_type"]


def count_users(session: Session) -> int:
    """Return the number of rows in "users" as this session sees it now."""
    return session.execute(select(func.count()).select_from(User)).scalar_one()


# ---------------------------------------------------------------------
# Creating a guest
# ---------------------------------------------------------------------
def test_guest_returns_201_with_a_token_pair(client: TestClient) -> None:
    # Rule (4.1): 201 with exactly the four fields of TokenResponse and
    # Cache-Control: no-store (S-14). No body and no header are needed.
    response = guest_via_api(client)

    assert_status(response, 201)
    body = response.json()
    keys = sorted(body)
    assert keys == TOKEN_RESPONSE_KEYS
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == security.access_token_ttl_seconds()
    assert response.headers["cache-control"] == "no-store"


def test_guest_row_has_no_credentials_and_one_refresh_token(
    client: TestClient, db_session: Session
) -> None:
    # Rules (4.1, RT-1, RT-2, RT-4): the row has is_guest true, e-mail and
    # password_hash NULL, role "user", last_login_at set. Exactly one refresh
    # row, unused and unrevoked, holding the SHA-256 digest of the returned
    # token; one timestamp for last_login_at and created_at; expires_at is
    # REFRESH_TOKEN_EXPIRE_DAYS later.
    response = guest_via_api(client)
    assert_status(response, 201)
    body = response.json()
    guest = api_user_from_tokens(client, body)

    row = db_session.get(User, guest.id)
    assert row is not None
    assert row.is_guest is True
    assert row.email is None
    has_no_hash = row.password_hash is None
    assert has_no_hash, "the guest row holds a password hash"
    assert row.display_name is None
    assert row.role == "user"
    assert row.is_active is True
    assert row.last_login_at is not None

    tokens = token_rows(db_session, guest.id)
    assert len(tokens) == 1
    assert tokens[0].used_at is None
    assert tokens[0].revoked_at is None
    holds_the_digest = tokens[0].token_hash == sha256_hex(body["refresh_token"])
    assert holds_the_digest, "token_hash is not the SHA-256 digest of the returned refresh token"
    # One timestamp per request: the login time and the token's creation
    # time are the same instant.
    assert tokens[0].created_at == row.last_login_at
    lifetime = timedelta(days=get_settings().refresh_token_expire_days)
    # Converted to UTC first: see in_utc().
    assert in_utc(tokens[0].expires_at) - in_utc(tokens[0].created_at) == lifetime


def test_two_calls_give_two_different_users(client: TestClient, db_session: Session) -> None:
    # Rule (4.1): "each call creates a new users row and a new token family".
    users_before = count_users(db_session)

    first_response = guest_via_api(client)
    second_response = guest_via_api(client)
    assert_status(first_response, 201)
    assert_status(second_response, 201)
    first = api_user_from_tokens(client, first_response.json())
    second = api_user_from_tokens(client, second_response.json())

    assert first.id != second.id
    same_refresh_token = first.refresh_token == second.refresh_token
    same_access_token = first.access_token == second.access_token
    assert not same_refresh_token, "two guests got the same refresh token"
    assert not same_access_token, "two guests got the same access token"
    first_family = token_rows(db_session, first.id)[0].family_id
    second_family = token_rows(db_session, second.id)[0].family_id
    assert first_family != second_family
    assert count_users(db_session) == users_before + 2


def test_guest_ignores_a_body_and_an_authorization_header(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule (4.1): "a body, if sent, is ignored" and "POST /auth/guest never
    # reads Authorization". Even the valid token of another guest does not
    # make it return that guest: every call creates a new account.
    users_before = count_users(db_session)

    with_body = client.post(GUEST_URL, json={"email": "ignored@example.com"})
    with_broken_header = client.post(GUEST_URL, headers={"Authorization": "Bearer not-a-jwt"})
    with_valid_header = client.post(GUEST_URL, headers=guest_user.headers)

    assert_status(with_body, 201)
    assert_status(with_broken_header, 201)
    assert_status(with_valid_header, 201)
    new_guest = api_user_from_tokens(client, with_valid_header.json())
    assert new_guest.id != guest_user.id
    assert count_users(db_session) == users_before + 3
    # The body was ignored, not used: no guest got an e-mail address.
    guest_from_body = api_user_from_tokens(client, with_body.json())
    stored = db_session.get(User, guest_from_body.id)
    assert stored is not None
    assert stored.email is None
    assert stored.is_guest is True


def test_guest_accepts_post_only(client: TestClient) -> None:
    # Rule (3.1): a wrong HTTP method is 405 method_not_allowed in the one
    # error shape, and creates nothing.
    response = client.get(GUEST_URL)

    assert_error(response, 405, "method_not_allowed")


def test_guest_creation_is_logged_with_ids_only(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule 6.5: "guest created" is an auth event at INFO that names the
    # account by its user_id. No token and no token hash is ever logged.
    caplog.set_level(logging.DEBUG, logger="app")

    response = guest_via_api(client)
    assert_status(response, 201)
    body = response.json()
    guest = api_user_from_tokens(client, body)

    # The auth events are the records of the auth service's own logger
    # (every module logs as get_logger(__name__), contract 3.3).
    events = [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.services.auth" and record.levelno == logging.INFO
    ]
    events_with_the_user_id = [text for text in events if str(guest.id) in text]
    assert len(events_with_the_user_id) == 1
    log_text = caplog.text
    access_token_logged = body["access_token"] in log_text
    refresh_token_logged = body["refresh_token"] in log_text
    token_hash_logged = sha256_hex(body["refresh_token"]) in log_text
    assert not access_token_logged, "the access token was logged"
    assert not refresh_token_logged, "the raw refresh token was logged"
    assert not token_hash_logged, "the hash of the refresh token was logged"


# ---------------------------------------------------------------------
# What a guest can do with the tokens
# ---------------------------------------------------------------------
def test_me_shows_a_guest(client: TestClient, guest_user: ApiUser) -> None:
    # Rule (4.1, 9.6): GET /auth/me with the guest token shows is_guest
    # true and email null, and nothing about credentials.
    response = client.get(ME_URL, headers=guest_user.headers)

    assert_status(response, 200)
    body = response.json()
    assert body["id"] == str(guest_user.id)
    assert body["is_guest"] is True
    assert body["email"] is None
    assert body["role"] == "user"
    # Nothing about credentials is ever part of the answer.
    assert "password_hash" not in body
    assert "is_active" not in body


@pytest.mark.parametrize(
    "path", ["/users/profile", "/users/preferences", "/users/notification-settings"]
)
def test_a_guest_may_read_the_endpoints_for_any_user(
    client: TestClient, guest_user: ApiUser, path: str
) -> None:
    # Rule (4.3): "guests may use all six" /users endpoints: onboarding
    # happens before registration. A guest token is a full access token; no
    # Phase 3 endpoint is "registered only".
    response = client.get(api_url(path), headers=guest_user.headers)

    assert_status(response, 200)


def test_a_guest_is_the_same_user_after_the_access_token_has_expired(
    client: TestClient, guest_user: ApiUser
) -> None:
    # Rule (roadmap, session renewal): "a guest is the same user (same
    # users.id) after the access token has expired". The refresh token is
    # the only way a guest, who has no password, keeps the account.
    me_before = client.get(ME_URL, headers=guest_user.headers)
    assert_status(me_before, 200)
    guest_id = me_before.json()["id"]

    # Thirty minutes later the access token is refused ...
    expired = client.get(ME_URL, headers=auth_headers(expired_access_token(guest_user.id)))
    assert_error(expired, 401, "token_expired")

    # ... and the refresh token is the guest's only way back in.
    assert guest_user.refresh_token is not None
    refreshed = refresh_via_api(client, guest_user.refresh_token)
    assert_status(refreshed, 200)

    me_after = client.get(ME_URL, headers=auth_headers(refreshed.json()["access_token"]))
    assert_status(me_after, 200)
    assert me_after.json()["id"] == guest_id
    assert me_after.json()["is_guest"] is True
    assert me_after.json()["email"] is None
