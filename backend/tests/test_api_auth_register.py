"""Tests of POST /api/v1/auth/register: a new account, and the upgrade of a guest.

What is checked here (Phase 3 contract, sections 4.1, 5 "RT-14" and 9.6):

- a registration creates ONE users row that holds an Argon2id hash and never
  the password, with the e-mail address stripped and in lower case;
- the two 409 answers: "email_already_registered" and "already_registered";
- a body that breaks a rule is a 422 and creates no row, and the 422 never
  repeats the value that was refused;
- a guest who registers keeps the SAME users row (same id, same preferences
  and notification settings), every refresh token the guest had stops
  working, and a new pair is returned;
- a bearer token that is present but not usable is a 401 and creates no row;
- the two "lost race" branches of the service, which ordinary requests can
  never reach because an earlier check answers first. They are reached by
  replacing one repository function for the length of one test.

How the tests are written (contract section 9.3): arrange, commit, act, look,
assert. Rows are looked at through "db_session" with a query that reloads,
through token_rows() (which reloads), or through a fresh read-only session
from "session_factory()". Tests assert on status codes, error codes and
stored rows, never on the text of a message.

How an "assert" is written in this file: a value that is a secret (a token, a
password hash) or that was computed from one is first turned into a plain
True or False, and the "assert" checks that. When an assert fails, pytest
prints the values that took part in it, and a token or a hash does not
belong in a test report. For the same reason the status of a token answer is
checked with assert_status(), which never prints the body.

Each registration and each login costs one Argon2id computation (about 0.1 s),
so a test registers only as often as it has to.
"""

import logging
import types
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.repositories.users as users_repository
from app.core import security
from app.core.config import get_settings
from app.models import NotificationSetting, RefreshToken, User, UserPreference
from app.services import auth as auth_service
from tests.api_fixtures import (
    TEST_PASSWORD,
    ApiUser,
    api_url,
    api_user_from_tokens,
    assert_error,
    assert_status,
    auth_headers,
    expired_access_token,
    guest_via_api,
    in_utc,
    login_via_api,
    refresh_via_api,
    register_via_api,
    set_user_columns,
    sha256_hex,
    token_rows,
    unique_email,
)
from tests.factories import (
    FAKE_PASSWORD_HASH,
    make_guest,
    make_notification_setting,
    make_user,
    make_user_preference,
)

pytestmark = pytest.mark.db

# A value that no write of today can produce. A test stores it in updated_at
# first and then checks that the write replaced it (contract 9.3, rule 3).
OLD: datetime = datetime(2020, 1, 1, tzinfo=UTC)

REGISTER_URL: str = api_url("/auth/register")
ME_URL: str = api_url("/auth/me")

# The four fields of TokenResponse (contract 3.7), in alphabetical order.
TOKEN_RESPONSE_KEYS: list[str] = ["access_token", "expires_in", "refresh_token", "token_type"]

MakeAccessUser = Callable[..., ApiUser]


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def count_users(session: Session) -> int:
    """Return the number of rows in "users" as this session sees it now."""
    return session.execute(select(func.count()).select_from(User)).scalar_one()


def count_users_with_email(session: Session, email: str) -> int:
    """Return how many users have this address, compared without letter case."""
    statement = select(func.count()).select_from(User).where(func.lower(User.email) == email)
    return session.execute(statement).scalar_one()


def count_tokens(session: Session) -> int:
    """Return the number of rows in "refresh_tokens" as this session sees it now."""
    return session.execute(select(func.count()).select_from(RefreshToken)).scalar_one()


def load_user(session: Session, user_id: uuid.UUID) -> User:
    """Return the users row as it is stored NOW (not a copy the session kept)."""
    statement = select(User).where(User.id == user_id).execution_options(populate_existing=True)
    return session.execute(statement).scalar_one()


def me(client: TestClient, access_token: str) -> dict[str, Any]:
    """Return the body of GET /auth/me for this access token (the status must be 200)."""
    response = client.get(ME_URL, headers=auth_headers(access_token))
    assert_status(response, 200)
    return response.json()


def well_formed_address(length: int) -> str:
    """Return an address of exactly this length that breaks no rule except, perhaps, the length.

    64 characters before the "@" and domain labels of at most 63 characters,
    so a refusal of the 255-character address can only be about its length.
    """
    fixed = "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "."
    last_label_length = length - len(fixed) - len(".com")
    return fixed + "d" * last_label_length + ".com"


# ---------------------------------------------------------------------
# A new account
# ---------------------------------------------------------------------
def test_register_returns_201_with_a_token_pair(client: TestClient) -> None:
    # Rule (4.1, 3.7): 201 with exactly the four fields of TokenResponse (no
    # user object), token_type "bearer", expires_in = the access token's
    # lifetime in seconds.
    response = register_via_api(client, email=unique_email())

    assert_status(response, 201)
    body = response.json()
    keys = sorted(body)
    assert keys == TOKEN_RESPONSE_KEYS
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == security.access_token_ttl_seconds()
    # Rule S-14: a response that contains tokens must not be kept by any cache.
    assert response.headers["cache-control"] == "no-store"


def test_registered_user_is_stored_with_a_hash_not_a_password(
    client: TestClient, db_session: Session
) -> None:
    # Rule (roadmap, expected outputs): "a registered user appears in users
    # with a hash, not a password". Also the other columns of a new account.
    email = unique_email()

    response = register_via_api(client, email=email)
    assert_status(response, 201)

    row = db_session.execute(select(User).where(User.email == email)).scalar_one()
    assert row.is_guest is False
    assert row.role == "user"
    assert row.is_active is True
    assert row.last_login_at is not None
    stored_hash = row.password_hash
    assert stored_hash is not None
    is_argon2id = stored_hash.startswith("$argon2id$")
    assert is_argon2id, "users.password_hash is not an Argon2id hash"
    password_is_stored = TEST_PASSWORD in stored_hash
    assert not password_is_stored, "users.password_hash contains the password itself"
    # The stored text really is the hash of this password.
    hash_matches = security.verify_password(TEST_PASSWORD, stored_hash)
    assert hash_matches, "the stored hash does not verify the password that was sent"


def test_register_inserts_exactly_one_user_and_one_refresh_token(
    client: TestClient, db_session: Session
) -> None:
    # Rule RT-4: a registration inserts one users row and exactly one
    # refresh-token row.
    users_before = count_users(db_session)
    tokens_before = count_tokens(db_session)

    response = register_via_api(client, email=unique_email())
    assert_status(response, 201)

    assert count_users(db_session) == users_before + 1
    assert count_tokens(db_session) == tokens_before + 1


def test_register_stores_the_token_hash_and_one_timestamp(
    client: TestClient, db_session: Session
) -> None:
    # Rules RT-1, RT-2, RT-4: the one refresh row is unused and unrevoked,
    # holds the SHA-256 digest of the returned token (never the token), and
    # the request used ONE timestamp: users.last_login_at equals the row's
    # created_at, and expires_at is exactly REFRESH_TOKEN_EXPIRE_DAYS later.
    response = register_via_api(client, email=unique_email())
    assert_status(response, 201)
    body = response.json()
    user = api_user_from_tokens(client, body)

    rows = token_rows(db_session, user.id)
    assert len(rows) == 1
    row = rows[0]
    assert row.used_at is None
    assert row.revoked_at is None
    holds_the_digest = row.token_hash == sha256_hex(body["refresh_token"])
    assert holds_the_digest, "token_hash is not the SHA-256 digest of the returned refresh token"
    assert load_user(db_session, user.id).last_login_at == row.created_at
    lifetime = timedelta(days=get_settings().refresh_token_expire_days)
    # Converted to UTC first: see in_utc().
    assert in_utc(row.expires_at) - in_utc(row.created_at) == lifetime


def test_email_is_stored_lower_cased_and_stripped(client: TestClient, db_session: Session) -> None:
    # Rule S-5: the address is normalised once (strip, lower case) and that
    # exact value is stored, so users.email is always lower case.
    email = unique_email()
    as_typed = "  " + email.upper() + " "

    response = register_via_api(client, email=as_typed)
    assert_status(response, 201)

    stored = db_session.execute(
        select(User.email).where(func.lower(User.email) == email)
    ).scalar_one()
    assert stored == email
    shown = me(client, response.json()["access_token"])["email"]
    assert shown == email


def test_an_address_of_exactly_254_characters_is_accepted(
    client: TestClient, db_session: Session
) -> None:
    # Rule (3.2): at most 254 characters (users.email is VARCHAR(254)). The
    # limit itself is allowed; 255 is in the list of refused bodies below.
    email = well_formed_address(254)
    assert len(email) == 254

    response = register_via_api(client, email=email)

    assert_status(response, 201)
    assert count_users_with_email(db_session, email) == 1


def test_same_address_in_another_letter_case_is_refused(
    client: TestClient, db_session: Session
) -> None:
    # Rule S-6: "User@Example.com" and "user@example.com" are one account.
    # The second registration is a 409, there is still one row, and nothing
    # was issued for the refused request.
    email = unique_email()
    assert_status(register_via_api(client, email=email), 201)
    tokens_before = count_tokens(db_session)

    second = register_via_api(client, email=email.upper())

    assert_error(second, 409, "email_already_registered")
    assert count_users_with_email(db_session, email) == 1
    assert count_tokens(db_session) == tokens_before


INVALID_REGISTER_BODIES = [
    # --- the e-mail address (contract 3.2, normalize_email)
    pytest.param(
        {"email": "no-at-sign.example.com", "password": TEST_PASSWORD}, id="email-without-at"
    ),
    pytest.param({"email": "a@b@example.com", "password": TEST_PASSWORD}, id="email-with-two-at"),
    pytest.param(
        {"email": "a b@example.com", "password": TEST_PASSWORD}, id="email-with-a-space-inside"
    ),
    pytest.param({"email": "user@localhost", "password": TEST_PASSWORD}, id="email-domain-no-dot"),
    pytest.param(
        {"email": "us\u00e9r@example.com", "password": TEST_PASSWORD}, id="email-not-ascii"
    ),
    pytest.param(
        {"email": "a" * 65 + "@example.com", "password": TEST_PASSWORD},
        id="email-65-characters-before-the-at",
    ),
    pytest.param(
        {"email": well_formed_address(255), "password": TEST_PASSWORD}, id="email-255-characters"
    ),
    pytest.param({"email": "", "password": TEST_PASSWORD}, id="email-empty"),
    pytest.param({"email": None, "password": TEST_PASSWORD}, id="email-null"),
    pytest.param({"email": 5, "password": TEST_PASSWORD}, id="email-a-number"),
    pytest.param({"password": TEST_PASSWORD}, id="email-missing"),
    # --- the password (contract 6.3, S-8: 8 to 128 characters)
    pytest.param({"email": "short@example.com", "password": "a" * 7}, id="password-7-characters"),
    pytest.param(
        {"email": "long@example.com", "password": "a" * 129}, id="password-129-characters"
    ),
    pytest.param({"email": "nullpw@example.com", "password": None}, id="password-null"),
    pytest.param({"email": "numberpw@example.com", "password": 12345678}, id="password-a-number"),
    pytest.param({"email": "nopassword@example.com"}, id="password-missing"),
    # --- the display name (contract 3.5, DisplayName: 1 to 80, no control characters)
    pytest.param(
        {"email": "name81@example.com", "password": TEST_PASSWORD, "display_name": "n" * 81},
        id="display-name-81-characters",
    ),
    pytest.param(
        {"email": "spaces@example.com", "password": TEST_PASSWORD, "display_name": "   "},
        id="display-name-only-spaces",
    ),
    pytest.param(
        {"email": "control@example.com", "password": TEST_PASSWORD, "display_name": "a\u0007b"},
        id="display-name-with-a-control-character",
    ),
    # --- the body as a whole (extra="forbid": an unknown key is refused)
    pytest.param(
        {"email": "extra@example.com", "password": TEST_PASSWORD, "role": "admin"},
        id="unknown-field-role",
    ),
    pytest.param(
        {"email": "extra2@example.com", "password": TEST_PASSWORD, "is_guest": False},
        id="unknown-field-is-guest",
    ),
    pytest.param([], id="body-is-a-list"),
]


@pytest.mark.parametrize("body", INVALID_REGISTER_BODIES)
def test_invalid_body_is_a_422_and_creates_no_row(
    client: TestClient, db_session: Session, body: Any
) -> None:
    # Rule (4.1, roadmap "input validation"): a body that breaks a rule of
    # RegisterRequest is 422 validation_error, and nothing is written.
    users_before = count_users(db_session)
    tokens_before = count_tokens(db_session)

    response = client.post(REGISTER_URL, json=body)

    assert_error(response, 422, "validation_error")
    assert count_users(db_session) == users_before
    assert count_tokens(db_session) == tokens_before


def test_a_refused_address_is_named_but_never_repeated(client: TestClient) -> None:
    # Rules S-18, S-19 and 3.7: a validation error lists loc, msg and type
    # only. A refused address is reported at loc ["body", "email"], and the
    # refused VALUE is not copied into the answer.
    marker = uuid.uuid4().hex
    refused_address = f"not-an-address-{marker}"

    response = client.post(REGISTER_URL, json={"email": refused_address, "password": TEST_PASSWORD})

    assert_error(response, 422, "validation_error")
    details = response.json()["error"]["details"]
    assert details
    for detail in details:
        keys = sorted(detail)
        assert keys == ["loc", "msg", "type"]
    locations = [detail["loc"] for detail in details]
    assert ["body", "email"] in locations
    value_was_echoed = marker in response.text
    assert not value_was_echoed, "the refused e-mail value is repeated in the 422 answer"


def test_a_refused_password_is_never_repeated(client: TestClient) -> None:
    # Rule S-10: the plain password is never echoed in an error. A password
    # that is too short is still a password somebody typed.
    refused_password = "p" + uuid.uuid4().hex[:6]
    assert len(refused_password) == 7

    response = client.post(
        REGISTER_URL, json={"email": unique_email(), "password": refused_password}
    )

    assert_error(response, 422, "validation_error")
    locations = [detail["loc"] for detail in response.json()["error"]["details"]]
    assert ["body", "password"] in locations
    value_was_echoed = refused_password in response.text
    assert not value_was_echoed, "the refused password is repeated in the 422 answer"


def test_display_name_is_stripped_and_stored(client: TestClient) -> None:
    # Rule (3.5, DisplayName): surrounding spaces are removed, then stored.
    response = register_via_api(client, email=unique_email(), display_name="  Hadi  ")
    assert_status(response, 201)

    shown = me(client, response.json()["access_token"])["display_name"]
    assert shown == "Hadi"


def test_display_name_is_optional(client: TestClient) -> None:
    # Rule (3.7): display_name may be left out; the stored name is then NULL.
    response = client.post(REGISTER_URL, json={"email": unique_email(), "password": TEST_PASSWORD})
    assert_status(response, 201)

    shown = me(client, response.json()["access_token"])["display_name"]
    assert shown is None


def test_returned_tokens_work(client: TestClient) -> None:
    # Rule (9.6): the returned access token passes GET /auth/me and the
    # returned refresh token can be exchanged on /auth/refresh.
    email = unique_email()
    response = register_via_api(client, email=email)
    assert_status(response, 201)
    body = response.json()

    shown = me(client, body["access_token"])
    assert shown["email"] == email
    assert shown["is_guest"] is False

    assert_status(refresh_via_api(client, body["refresh_token"]), 200)


# ---------------------------------------------------------------------
# Guest upgrade (RT-14)
# ---------------------------------------------------------------------
def test_guest_upgrade_keeps_the_row_and_revokes_the_old_tokens(
    client: TestClient,
    db_session: Session,
    session_factory: Callable[[], Session],
    guest_user: ApiUser,
) -> None:
    # Rule RT-14 and the exit item "a guest account can later register and
    # keep the same users row": same id, no new row, the guest's preferences
    # and settings still attached, every refresh row the guest had revoked,
    # a new working pair, and login with the new address and password works.
    # The guest has answered the onboarding questions and set the alerts.
    make_user_preference(db_session, user_id=guest_user.id)
    make_notification_setting(db_session, user_id=guest_user.id)
    db_session.commit()
    # A second token of the guest: one refresh, so the family has two rows.
    assert guest_user.refresh_token is not None
    refreshed = refresh_via_api(client, guest_user.refresh_token)
    assert_status(refreshed, 200)
    guest_latest_refresh_token = refreshed.json()["refresh_token"]
    old_token_ids = {row.id for row in token_rows(db_session, guest_user.id)}
    assert len(old_token_ids) == 2
    users_before = count_users(db_session)
    created_at_before = load_user(db_session, guest_user.id).created_at
    email = unique_email()

    response = register_via_api(client, email=email, headers=guest_user.headers)

    assert_status(response, 201)
    upgraded = api_user_from_tokens(client, response.json(), email=email, password=TEST_PASSWORD)
    # The same account: the id did not change and no row was added.
    assert upgraded.id == guest_user.id
    assert count_users(db_session) == users_before
    shown = me(client, upgraded.access_token)
    assert shown["id"] == str(guest_user.id)
    assert shown["is_guest"] is False
    assert shown["email"] == email

    # Looked at through a NEW session, as another request would see it.
    reader = session_factory()
    assert reader.get(UserPreference, guest_user.id) is not None
    assert reader.get(NotificationSetting, guest_user.id) is not None
    stored_user = reader.get(User, guest_user.id)
    assert stored_user is not None
    assert stored_user.created_at == created_at_before
    assert stored_user.role == "user"
    assert stored_user.is_active is True
    rows = token_rows(reader, guest_user.id)
    old_rows = [row for row in rows if row.id in old_token_ids]
    new_rows = [row for row in rows if row.id not in old_token_ids]
    assert len(old_rows) == 2
    assert all(row.revoked_at is not None for row in old_rows)
    assert len(new_rows) == 1
    assert new_rows[0].revoked_at is None
    assert new_rows[0].used_at is None
    # The new pair starts a family of its own.
    assert new_rows[0].family_id not in {row.family_id for row in old_rows}

    # The guest's refresh tokens no longer work; the new pair does.
    assert_error(refresh_via_api(client, guest_latest_refresh_token), 401, "invalid_refresh_token")
    assert_error(refresh_via_api(client, guest_user.refresh_token), 401, "invalid_refresh_token")
    assert upgraded.refresh_token is not None
    assert_status(refresh_via_api(client, upgraded.refresh_token), 200)
    # And the account can be reached with its e-mail address and password.
    assert_status(login_via_api(client, email), 200)


def test_guest_upgrade_returns_201_with_a_token_pair(
    client: TestClient, guest_user: ApiUser
) -> None:
    # Rule (4.1): an upgrade answers exactly like a new registration: 201,
    # the four fields of TokenResponse, Cache-Control: no-store.
    response = register_via_api(client, email=unique_email(), headers=guest_user.headers)

    assert_status(response, 201)
    body = response.json()
    keys = sorted(body)
    assert keys == TOKEN_RESPONSE_KEYS
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == security.access_token_ttl_seconds()
    assert response.headers["cache-control"] == "no-store"


def test_guest_upgrade_uses_one_timestamp(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-2: one timestamp per request. The revocation of the guest's old
    # token, the creation of the new one and users.last_login_at are the same
    # instant, not "about the same". Code that asks the clock twice fails here.
    response = register_via_api(client, email=unique_email(), headers=guest_user.headers)
    assert_status(response, 201)

    rows = token_rows(db_session, guest_user.id)
    assert len(rows) == 2
    old_row, new_row = rows
    assert old_row.revoked_at is not None
    assert old_row.revoked_at == new_row.created_at
    assert load_user(db_session, guest_user.id).last_login_at == new_row.created_at
    lifetime = timedelta(days=get_settings().refresh_token_expire_days)
    assert in_utc(new_row.expires_at) - in_utc(new_row.created_at) == lifetime


def test_guest_upgrade_stores_the_address_lower_cased_and_stripped(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rules S-5 and RT-14: the upgrade stores the same normalised address a
    # new registration would.
    email = unique_email()

    response = register_via_api(
        client, email=" " + email.upper() + "  ", headers=guest_user.headers
    )

    assert_status(response, 201)
    assert load_user(db_session, guest_user.id).email == email


def test_the_old_guest_access_token_shows_a_registered_user_after_the_upgrade(
    client: TestClient, guest_user: ApiUser
) -> None:
    # Rule S-12 and the exit item "role and guest status are read from the
    # users row on every request, never from the token": the guest's access
    # token was issued while the row said is_guest = true. It is not changed
    # by the upgrade, and the very next request with it shows a registered
    # user with the same id.
    before = me(client, guest_user.access_token)
    email = unique_email()

    response = register_via_api(client, email=email, headers=guest_user.headers)
    assert_status(response, 201)

    after = me(client, guest_user.access_token)
    assert before["is_guest"] is True
    assert before["email"] is None
    assert after["is_guest"] is False
    assert after["email"] == email
    assert after["id"] == before["id"]


def test_guest_upgrade_without_display_name_keeps_the_guests_name(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-14: display_name is written only "if supplied".
    set_user_columns(db_session, guest_user.id, display_name="Guest Name")

    response = register_via_api(client, email=unique_email(), headers=guest_user.headers)

    assert_status(response, 201)
    assert load_user(db_session, guest_user.id).display_name == "Guest Name"


def test_guest_upgrade_with_display_name_replaces_the_guests_name(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-14: a supplied display_name is stored with the upgrade.
    set_user_columns(db_session, guest_user.id, display_name="Guest Name")

    response = register_via_api(
        client, email=unique_email(), display_name="New Name", headers=guest_user.headers
    )

    assert_status(response, 201)
    assert load_user(db_session, guest_user.id).display_name == "New Name"


def test_guest_upgrade_writes_updated_at(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-14 (the UPDATE sets updated_at itself) with the recipe of
    # contract 9.3, rule 3: store an old value, act, compare. "Is not NULL"
    # would be true for any code, because the column has a default.
    set_user_columns(db_session, guest_user.id, updated_at=OLD, last_login_at=OLD)

    response = register_via_api(client, email=unique_email(), headers=guest_user.headers)

    assert_status(response, 201)
    row = load_user(db_session, guest_user.id)
    assert row.updated_at != OLD
    assert row.last_login_at is not None
    assert row.last_login_at != OLD


def test_register_with_the_bearer_of_a_registered_user_is_refused(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule (4.1, step 2): the bearer belongs to a registered user -> 409
    # already_registered. No row and no token is added.
    users_before = count_users(db_session)
    tokens_before = count_tokens(db_session)

    response = register_via_api(client, email=unique_email(), headers=registered_user.headers)

    assert_error(response, 409, "already_registered")
    assert count_users(db_session) == users_before
    assert count_tokens(db_session) == tokens_before


def test_guest_upgrade_to_a_taken_email_leaves_the_guest_unchanged(
    client: TestClient, db_session: Session, registered_user: ApiUser, guest_user: ApiUser
) -> None:
    # Rule (4.1): "a 409 leaves the guest row and its refresh tokens exactly
    # as they were": still a guest, no address, no hash, the token unrevoked
    # and still usable.
    assert registered_user.email is not None

    response = register_via_api(client, email=registered_user.email, headers=guest_user.headers)

    assert_error(response, 409, "email_already_registered")
    row = load_user(db_session, guest_user.id)
    assert row.is_guest is True
    assert row.email is None
    has_no_hash = row.password_hash is None
    assert has_no_hash, "the guest row holds a password hash"
    assert all(token.revoked_at is None for token in token_rows(db_session, guest_user.id))
    assert guest_user.refresh_token is not None
    assert_status(refresh_via_api(client, guest_user.refresh_token), 200)


def test_register_twice_with_the_same_guest_bearer_is_refused_the_second_time(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule (9.6): the guest's access token is still valid after the upgrade,
    # but the ROW is registered now, so a second registration with the same
    # bearer is 409 already_registered.
    first = register_via_api(client, email=unique_email(), headers=guest_user.headers)
    assert_status(first, 201)
    users_before = count_users(db_session)
    second_email = unique_email()

    second = register_via_api(client, email=second_email, headers=guest_user.headers)

    assert_error(second, 409, "already_registered")
    assert count_users(db_session) == users_before
    assert count_users_with_email(db_session, second_email) == 0


# ---------------------------------------------------------------------
# A bearer token that is present but not usable never creates a row
# ---------------------------------------------------------------------
def test_register_with_an_expired_bearer_is_a_401_and_creates_no_row(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule (4.1): a header that was sent but is unusable -> 401, NO row is
    # created. Here: the guest's access token has expired.
    users_before = count_users(db_session)
    headers = auth_headers(expired_access_token(guest_user.id))

    response = register_via_api(client, email=unique_email(), headers=headers)

    assert_error(response, 401, "token_expired")
    assert response.headers.get("www-authenticate") == "Bearer"
    assert count_users(db_session) == users_before
    # The guest was not upgraded either.
    assert load_user(db_session, guest_user.id).is_guest is True


@pytest.mark.parametrize(
    "authorization",
    [
        pytest.param("Bearer ", id="empty-token"),
        pytest.param("Bearer", id="the-word-bearer-alone"),
        pytest.param("Basic abc", id="another-scheme"),
        pytest.param("Bearer not-a-jwt", id="malformed-token"),
    ],
)
def test_register_with_an_unusable_bearer_is_a_401_and_creates_no_row(
    client: TestClient, db_session: Session, authorization: str
) -> None:
    # Rule (3.4, 4.1 step 1): an empty or broken header must never be read
    # as "no header": that would quietly create a second account instead of
    # upgrading the guest.
    users_before = count_users(db_session)
    tokens_before = count_tokens(db_session)

    response = register_via_api(
        client, email=unique_email(), headers={"Authorization": authorization}
    )

    assert_error(response, 401, "invalid_token")
    assert response.headers.get("www-authenticate") == "Bearer"
    assert count_users(db_session) == users_before
    assert count_tokens(db_session) == tokens_before


def test_register_with_the_bearer_of_a_deleted_user_is_a_401_and_creates_no_row(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (3.4): a valid token whose users row is gone is 401 invalid_token.
    # For /auth/register that means: no upgrade and no new account.
    guest = make_access_user(guest=True)
    db_session.execute(delete(User).where(User.id == guest.id))
    db_session.commit()
    users_before = count_users(db_session)
    email = unique_email()

    response = register_via_api(client, email=email, headers=guest.headers)

    assert_error(response, 401, "invalid_token")
    assert count_users(db_session) == users_before
    assert count_users_with_email(db_session, email) == 0


def test_register_of_an_inactive_guest_is_a_401(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule (4.1): the bearer of an inactive user -> 401 account_inactive; the
    # row is not upgraded.
    set_user_columns(db_session, guest_user.id, is_active=False)
    email = unique_email()

    response = register_via_api(client, email=email, headers=guest_user.headers)

    assert_error(response, 401, "account_inactive")
    assert load_user(db_session, guest_user.id).is_guest is True
    assert count_users_with_email(db_session, email) == 0


# ---------------------------------------------------------------------
# The race branches: the only rollback() calls of register()
# ---------------------------------------------------------------------
# Two requests that register the same address at the same moment both pass
# the "is this address taken?" check, and the unique index refuses the slower
# one. A test cannot time two requests that exactly, so it makes the check
# answer "not taken" instead: the INSERT (or UPDATE) then meets the existing
# row, exactly as the slower request would. This works because the service
# calls the repository through its module (contract section 3.9).
def pretend_no_user_has_this_email(*args: Any, **kwargs: Any) -> None:
    """Stand-in for get_user_by_email: every address looks free."""
    return None


def pretend_the_guest_was_already_upgraded(*args: Any, **kwargs: Any) -> bool:
    """Stand-in for upgrade_guest: the UPDATE changed no row."""
    return False


def log_holds(caplog: pytest.LogCaptureFixture, text: str) -> bool:
    """Say whether this text is anywhere in the captured log.

    Returned as True or False so that a failing assert shows only that word
    and not the log (which, if the test fails, holds what must not be shown).
    """
    return text in caplog.text


def test_lost_race_for_an_email_new_account(
    client: TestClient,
    db_session: Session,
    registered_user: ApiUser,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rules S-7 and T-4: the unique index decides the race; the service
    # recognises the violation by the constraint NAME, rolls back and answers
    # 409. Rule 6.5: the caught IntegrityError (its text holds the address
    # and the password hash) never reaches the log.
    assert registered_user.email is not None
    caplog.set_level(logging.DEBUG, logger="app")
    monkeypatch.setattr(users_repository, "get_user_by_email", pretend_no_user_has_this_email)

    response = register_via_api(client, email=registered_user.email)
    monkeypatch.undo()

    # The answer came from the IntegrityError of the INSERT.
    assert_error(response, 409, "email_already_registered")
    assert count_users_with_email(db_session, registered_user.email) == 1
    assert not log_holds(caplog, registered_user.email), "the e-mail address was logged"
    assert not log_holds(caplog, "$argon2"), "a password hash was logged"
    # The failed statement was rolled back cleanly: later requests still
    # work, reads and writes alike.
    assert_status(client.get(ME_URL, headers=registered_user.headers), 200)
    assert_status(guest_via_api(client), 201)


def test_lost_race_for_an_email_guest_upgrade(
    client: TestClient,
    db_session: Session,
    registered_user: ApiUser,
    guest_user: ApiUser,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule RT-14: a unique violation during the upgrade -> rollback, 409
    # email_already_registered, the guest row and its tokens unchanged.
    assert registered_user.email is not None
    caplog.set_level(logging.DEBUG, logger="app")
    monkeypatch.setattr(users_repository, "get_user_by_email", pretend_no_user_has_this_email)

    response = register_via_api(client, email=registered_user.email, headers=guest_user.headers)
    monkeypatch.undo()

    assert_error(response, 409, "email_already_registered")
    assert not log_holds(caplog, registered_user.email), "the e-mail address was logged"
    assert not log_holds(caplog, "$argon2"), "a password hash was logged"
    # The guest row and its tokens are exactly as they were.
    row = load_user(db_session, guest_user.id)
    assert row.is_guest is True
    assert row.email is None
    has_no_hash = row.password_hash is None
    assert has_no_hash, "the guest row holds a password hash"
    tokens = token_rows(db_session, guest_user.id)
    assert len(tokens) == 1
    assert tokens[0].revoked_at is None
    assert guest_user.refresh_token is not None
    assert_status(refresh_via_api(client, guest_user.refresh_token), 200)


def test_lost_race_for_the_guest_row(
    client: TestClient,
    db_session: Session,
    guest_user: ApiUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rule RT-14: "zero rows updated -> rollback, 409 already_registered"
    # (another request upgraded the same guest first). Nothing is written.
    monkeypatch.setattr(users_repository, "upgrade_guest", pretend_the_guest_was_already_upgraded)
    email = unique_email()

    response = register_via_api(client, email=email, headers=guest_user.headers)
    monkeypatch.undo()

    assert_error(response, 409, "already_registered")
    row = load_user(db_session, guest_user.id)
    assert row.is_guest is True
    assert row.email is None
    has_no_hash = row.password_hash is None
    assert has_no_hash, "the guest row holds a password hash"
    assert count_users_with_email(db_session, email) == 0
    # No refresh row was added and none was revoked.
    tokens = token_rows(db_session, guest_user.id)
    assert len(tokens) == 1
    assert tokens[0].revoked_at is None


# ---------------------------------------------------------------------
# The guarded UPDATE itself
# ---------------------------------------------------------------------
# The test above replaces upgrade_guest by "no row changed". These three run
# the real statement, so the WHERE clause that makes it safe is tested too.
def test_upgrade_guest_turns_the_guest_row_into_a_registered_one(db_session: Session) -> None:
    # Rule (3.8 and RT-14): True for a guest. The one UPDATE sets the e-mail,
    # the hash, is_guest = false, last_login_at = now and updated_at.
    guest = make_guest(db_session, last_login_at=OLD, updated_at=OLD)
    guest_id = guest.id
    email = unique_email()
    now = datetime.now(UTC)

    changed = users_repository.upgrade_guest(
        db_session,
        user_id=guest_id,
        email=email,
        password_hash=FAKE_PASSWORD_HASH,
        display_name="Nur Aisyah",
        now=now,
    )

    assert changed is True
    row = load_user(db_session, guest_id)
    assert row.is_guest is False
    assert row.email == email
    holds_the_given_hash = row.password_hash == FAKE_PASSWORD_HASH
    assert holds_the_given_hash, "the given password hash was not stored"
    assert row.display_name == "Nur Aisyah"
    assert row.last_login_at == now
    assert row.updated_at != OLD


def test_upgrade_guest_changes_nothing_for_a_registered_user(db_session: Session) -> None:
    # Rule (3.8, the lock table of RT-5, RT-14): the WHERE clause says
    # "AND is_guest". It is the safety catch for two upgrades of one guest at
    # the same moment: the second UPDATE waits for the first, then finds a
    # registered row and must change NOTHING. Without it the slower request
    # would replace the e-mail address and the password of the account the
    # faster one has just created.
    user = make_user(db_session, last_login_at=OLD, updated_at=OLD)
    user_id, email_before, name_before = user.id, user.email, user.display_name
    other_email = unique_email()

    changed = users_repository.upgrade_guest(
        db_session,
        user_id=user_id,
        email=other_email,
        # A text that only fills the column; it is not a hash of anything.
        password_hash="another-stand-in-for-tests-only",
        display_name="Someone Else",
        now=datetime.now(UTC),
    )

    assert changed is False
    row = load_user(db_session, user_id)
    assert row.is_guest is False
    assert row.email == email_before
    kept_its_hash = row.password_hash == FAKE_PASSWORD_HASH
    assert kept_its_hash, "the stored password hash was replaced"
    assert row.display_name == name_before
    assert row.last_login_at == OLD
    assert row.updated_at == OLD
    assert count_users_with_email(db_session, other_email) == 0


def test_upgrade_guest_returns_false_for_an_unknown_id(db_session: Session) -> None:
    # Rule (3.8): no such row -> False (the service then answers 409 and
    # writes nothing), and no row is created.
    users_before = count_users(db_session)
    email = unique_email()

    changed = users_repository.upgrade_guest(
        db_session,
        user_id=uuid.uuid4(),
        email=email,
        password_hash=FAKE_PASSWORD_HASH,
        display_name=None,
        now=datetime.now(UTC),
    )

    assert changed is False
    assert count_users(db_session) == users_before
    assert count_users_with_email(db_session, email) == 0


def test_an_ordinary_duplicate_registration_logs_no_address_and_no_hash(
    client: TestClient, registered_user: ApiUser, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule 6.5: a refused registration is logged with its case only
    # ("email_already_registered"), never with the address, a hash or the
    # password.
    assert registered_user.email is not None
    caplog.set_level(logging.DEBUG, logger="app")

    response = register_via_api(client, email=registered_user.email)

    assert_error(response, 409, "email_already_registered")
    assert not log_holds(caplog, registered_user.email), "the e-mail address was logged"
    assert not log_holds(caplog, "$argon2"), "a password hash was logged"
    assert not log_holds(caplog, TEST_PASSWORD), "the password was logged"


def test_upgrade_guest_changes_nothing_for_an_inactive_guest(db_session: Session) -> None:
    # Rule (3.8 and RT-16, added after the review): the WHERE clause also
    # says "AND is_active". A guest that was deactivated gets no e-mail
    # address and no password, whatever the service believed a moment ago.
    guest = make_guest(db_session, is_active=False, last_login_at=OLD, updated_at=OLD)
    guest_id = guest.id
    email = unique_email()

    changed = users_repository.upgrade_guest(
        db_session,
        user_id=guest_id,
        email=email,
        password_hash=FAKE_PASSWORD_HASH,
        display_name="Someone",
        now=datetime.now(UTC),
    )

    assert changed is False
    row = load_user(db_session, guest_id)
    assert row.is_guest is True
    assert row.email is None
    has_no_hash = row.password_hash is None
    assert has_no_hash, "the inactive guest row holds a password hash"
    assert row.last_login_at == OLD
    assert row.updated_at == OLD
    assert count_users_with_email(db_session, email) == 0


def test_a_guest_upgrade_that_lost_the_race_with_a_deactivation_changes_nothing(
    client: TestClient,
    db_session: Session,
    guest_user: ApiUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rule RT-16 (review finding): the guest is deactivated AFTER the request
    # has read the row (active) and BEFORE the UPDATE of the upgrade, the
    # window in which the password is hashed. Before the fix the upgrade
    # went through: the deactivated row got an e-mail address, a password
    # and a brand-new unrevoked token family, and the answer was 201.
    # A test cannot time two requests that exactly, so the look-up that runs
    # between the two moments does the deactivation: it calls the real
    # deactivate_user(), which commits, exactly as another request would.
    email = unique_email()
    real_get_user_by_email = users_repository.get_user_by_email

    def deactivate_meanwhile(session: Session, looked_up: str) -> User | None:
        assert auth_service.deactivate_user(session, user_id=guest_user.id, now=datetime.now(UTC))
        return real_get_user_by_email(session, looked_up)

    monkeypatch.setattr(users_repository, "get_user_by_email", deactivate_meanwhile)

    response = register_via_api(client, email=email, headers=guest_user.headers)
    monkeypatch.undo()

    assert_error(response, 401, "account_inactive")
    row = load_user(db_session, guest_user.id)
    assert row.is_active is False
    assert row.is_guest is True
    assert row.email is None
    has_no_hash = row.password_hash is None
    assert has_no_hash, "the deactivated guest row holds a password hash"
    assert count_users_with_email(db_session, email) == 0
    # No new family: the one row the guest had, revoked by the deactivation.
    tokens = token_rows(db_session, guest_user.id)
    assert len(tokens) == 1
    assert tokens[0].revoked_at is not None


# ---------------------------------------------------------------------
# Another IntegrityError is NOT "the e-mail is taken" (rule S-7)
# ---------------------------------------------------------------------
class OtherConstraintError(Exception):
    """Stands in for the driver's error about a constraint that is not the e-mail index."""

    sqlstate = "23514"

    def __init__(self) -> None:
        super().__init__("a made-up driver message")
        self.diag = types.SimpleNamespace(constraint_name="ck_users_role")


def raise_another_integrity_error(marker: str) -> Callable[..., Any]:
    """Return a stand-in for a repository write that fails on another constraint.

    The marker travels as a statement parameter, which is where the e-mail
    address and the password hash of a real INSERT would be.
    """

    def raiser(*args: Any, **kwargs: Any) -> Any:
        raise IntegrityError(
            "INSERT INTO users (email) VALUES (%(e)s)", {"e": marker}, OtherConstraintError()
        )

    return raiser


def error_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the captured records of level ERROR."""
    return [record for record in caplog.records if record.levelno == logging.ERROR]


def test_another_integrity_error_in_register_is_a_500_not_a_409(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule S-7 (contract 4.1 step 5): only a violation of uq_users_email_lower
    # means "this address is taken". Any other IntegrityError is re-raised
    # and ends as a logged 500. If every IntegrityError were read as "taken",
    # a broken CHECK or NOT NULL would tell the user that their address is
    # already registered, and nobody would ever see the real fault.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    users_before = count_users(db_session)
    tokens_before = count_tokens(db_session)
    monkeypatch.setattr(
        users_repository, "create_registered_user", raise_another_integrity_error(marker)
    )

    response = register_via_api(client)
    monkeypatch.undo()

    assert_error(response, 500, "internal_error")
    assert count_users(db_session) == users_before
    assert count_tokens(db_session) == tokens_before
    # One ERROR that names the class of the error and nothing of its text.
    errors = error_records(caplog)
    assert len(errors) == 1
    assert "IntegrityError" in errors[0].getMessage()
    assert not log_holds(caplog, marker), "a statement parameter was logged"
    assert marker not in response.text
    # The connection is still usable: the next request works.
    assert_status(guest_via_api(client), 201)


def test_another_integrity_error_in_a_guest_upgrade_is_a_500_and_changes_nothing(
    client: TestClient,
    db_session: Session,
    guest_user: ApiUser,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The same rule on the other branch of register(): the UPDATE of the
    # guest upgrade fails on a constraint that is not the e-mail index.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    monkeypatch.setattr(users_repository, "upgrade_guest", raise_another_integrity_error(marker))

    response = register_via_api(client, headers=guest_user.headers)
    monkeypatch.undo()

    assert_error(response, 500, "internal_error")
    assert not log_holds(caplog, marker), "a statement parameter was logged"
    assert marker not in response.text
    # The guest row and its token are exactly as they were.
    row = load_user(db_session, guest_user.id)
    assert row.is_guest is True
    assert row.email is None
    tokens = token_rows(db_session, guest_user.id)
    assert len(tokens) == 1
    assert tokens[0].revoked_at is None
