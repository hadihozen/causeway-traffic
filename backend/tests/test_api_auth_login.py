"""Tests of POST /api/v1/auth/login.

What is checked here (Phase 3 contract, sections 4.1, 6.1, 6.2 and 9.6):

- a correct login returns a working pair of tokens in a NEW token family and
  records the login time, with one timestamp for everything it writes;
- a wrong password and an unknown e-mail address give the SAME 401, and the
  unknown address still costs one (dummy) password verification, so the two
  cases cannot be told apart by the answer or by the time it takes;
- an address that could never be stored (a NUL character, half of a
  surrogate pair, a space, a non-ASCII letter) is treated as unknown and is
  never sent to the database;
- an inactive account is refused, also when it was deactivated in the very
  moment of the login;
- a failed login writes nothing, and a successful one leaves the user's
  other sessions alone;
- neither the answer nor the log of a failed login repeats the address or
  the password.

The password used is TEST_PASSWORD from tests/api_fixtures.py, a text that
exists only for these tests.

How an "assert" is written in this file: a value that is a secret (a token, a
password hash) is first turned into a plain True or False, and the "assert"
checks that. When an assert fails, pytest prints the values that took part in
it, and a token or a hash does not belong in a test report. The status of a
token answer is checked with assert_status(), which never prints the body.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.repositories.users as users_repository
from app.core import security
from app.core.config import get_settings
from app.models import RefreshToken, User
from tests.api_fixtures import (
    TEST_PASSWORD,
    ApiUser,
    api_url,
    assert_error,
    assert_status,
    auth_headers,
    in_utc,
    login_via_api,
    refresh_via_api,
    set_user_columns,
    sha256_hex,
    token_rows,
    unique_email,
)
from tests.factories import make_user

pytestmark = pytest.mark.db

# A value that no write of today can produce (contract 9.3, rule 3).
OLD: datetime = datetime(2020, 1, 1, tzinfo=UTC)

LOGIN_URL: str = api_url("/auth/login")
ME_URL: str = api_url("/auth/me")
JSON_HEADERS: dict[str, str] = {"Content-Type": "application/json"}

# The four fields of TokenResponse (contract 3.7), in alphabetical order.
TOKEN_RESPONSE_KEYS: list[str] = ["access_token", "expires_in", "refresh_token", "token_type"]

# A password that is certainly not TEST_PASSWORD; it protects nothing.
WRONG_PASSWORD: str = "not-the-right-password"


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def count_tokens(session: Session) -> int:
    """Return the number of rows in "refresh_tokens" as this session sees it now."""
    return session.execute(select(func.count()).select_from(RefreshToken)).scalar_one()


def count_users(session: Session) -> int:
    """Return the number of rows in "users" as this session sees it now."""
    return session.execute(select(func.count()).select_from(User)).scalar_one()


def load_user(session: Session, user_id: uuid.UUID) -> User:
    """Return the users row as it is stored NOW (not a copy the session kept)."""
    statement = select(User).where(User.id == user_id).execution_options(populate_existing=True)
    return session.execute(statement).scalar_one()


class VerifySpy:
    """Stands in for security.verify_password and remembers what it was asked.

    It records the SECOND argument (the stored hash, or None for the dummy
    verification) of every call and always answers "wrong password". The
    service passes both arguments by position, so that is how they are taken.
    """

    def __init__(self) -> None:
        self.hashes: list[str | None] = []

    def __call__(self, password: str, password_hash: str | None) -> bool:
        self.hashes.append(password_hash)
        return False

    def calls(self) -> list[str]:
        """Return one word per call: "dummy" for None, "stored-hash" otherwise.

        The tests compare THIS list, so a failing assert never prints a hash.
        """
        return ["dummy" if value is None else "stored-hash" for value in self.hashes]


class LookupSpy:
    """Stands in for get_user_by_email, counts its calls and finds nobody."""

    def __init__(self) -> None:
        self.calls: int = 0

    def __call__(self, *args: Any, **kwargs: Any) -> None:
        self.calls += 1
        return None


# ---------------------------------------------------------------------
# A correct login
# ---------------------------------------------------------------------
def test_login_returns_a_working_pair_in_a_new_family(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rules (4.1 login step 6, RT-4): 200 with the four fields of
    # TokenResponse, Cache-Control: no-store, ONE new refresh row in a NEW
    # family, last_login_at written, and both tokens of the pair work.
    assert registered_user.email is not None
    set_user_columns(db_session, registered_user.id, last_login_at=OLD)
    registration_family = token_rows(db_session, registered_user.id)[0].family_id

    response = login_via_api(client, registered_user.email)

    assert_status(response, 200)
    body = response.json()
    keys = sorted(body)
    assert keys == TOKEN_RESPONSE_KEYS
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == security.access_token_ttl_seconds()
    assert response.headers["cache-control"] == "no-store"

    # The login wrote one new row, in a family of its own, and the row holds
    # the digest of the returned refresh token (RT-1).
    rows = token_rows(db_session, registered_user.id)
    assert len(rows) == 2
    assert rows[1].family_id != registration_family
    assert rows[1].used_at is None
    assert rows[1].revoked_at is None
    holds_the_digest = rows[1].token_hash == sha256_hex(body["refresh_token"])
    assert holds_the_digest, "token_hash is not the SHA-256 digest of the returned refresh token"
    assert load_user(db_session, registered_user.id).last_login_at != OLD

    # Both tokens of the pair work.
    me = client.get(ME_URL, headers=auth_headers(body["access_token"]))
    assert_status(me, 200)
    assert me.json()["id"] == str(registered_user.id)
    assert_status(refresh_via_api(client, body["refresh_token"]), 200)


def test_login_uses_one_timestamp_for_everything_it_writes(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule RT-2 (docs/database_design.md 12.3): one UTC timestamp per
    # request. users.last_login_at EQUALS the created_at of the token row the
    # login inserted, and expires_at is exactly REFRESH_TOKEN_EXPIRE_DAYS later.
    assert registered_user.email is not None

    response = login_via_api(client, registered_user.email)
    assert_status(response, 200)

    login_row = token_rows(db_session, registered_user.id)[-1]
    user_row = load_user(db_session, registered_user.id)
    # The same instant, not "about the same": an implementation that asks
    # the clock twice in one request fails here.
    assert user_row.last_login_at == login_row.created_at
    lifetime = timedelta(days=get_settings().refresh_token_expire_days)
    # Converted to UTC first: see in_utc().
    assert in_utc(login_row.expires_at) - in_utc(login_row.created_at) == lifetime


def test_login_writes_updated_at(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule (3.8, touch_last_login sets updated_at) with the recipe of
    # contract 9.3, rule 3: store an old value, act, compare.
    assert registered_user.email is not None
    set_user_columns(db_session, registered_user.id, updated_at=OLD)

    response = login_via_api(client, registered_user.email)

    assert_status(response, 200)
    assert load_user(db_session, registered_user.id).updated_at != OLD


def test_address_is_matched_whatever_its_letter_case_and_spaces(
    client: TestClient, registered_user: ApiUser
) -> None:
    # Rule S-6: every lookup is lower(users.email) = :normalised, so either
    # spelling of the address logs in.
    assert registered_user.email is not None
    as_typed = "  " + registered_user.email.upper() + " "

    response = login_via_api(client, as_typed)

    assert_status(response, 200)
    me = client.get(ME_URL, headers=auth_headers(response.json()["access_token"]))
    assert_status(me, 200)
    assert me.json()["id"] == str(registered_user.id)


def test_login_does_not_revoke_other_sessions(client: TestClient, registered_user: ApiUser) -> None:
    # Rule (4.1 login step 6): "the user's other families are not revoked:
    # other devices stay signed in".
    assert registered_user.email is not None
    first = login_via_api(client, registered_user.email)
    assert_status(first, 200)

    second = login_via_api(client, registered_user.email)
    assert_status(second, 200)

    # The first device is still signed in: its refresh token still works,
    # and so does the one from the registration.
    assert_status(refresh_via_api(client, first.json()["refresh_token"]), 200)
    assert registered_user.refresh_token is not None
    assert_status(refresh_via_api(client, registered_user.refresh_token), 200)


# ---------------------------------------------------------------------
# Wrong credentials
# ---------------------------------------------------------------------
def test_wrong_password_and_unknown_email_give_the_same_answer(
    client: TestClient, registered_user: ApiUser
) -> None:
    # Rule S-2: the SAME status, code and message for an unknown e-mail and
    # for a wrong password, so the answer does not say which addresses exist.
    assert registered_user.email is not None

    wrong_password = login_via_api(client, registered_user.email, WRONG_PASSWORD)
    unknown_email = login_via_api(client, unique_email())

    assert_error(wrong_password, 401, "invalid_credentials")
    assert_error(unknown_email, 401, "invalid_credentials")
    # Nothing in the body tells the two cases apart.
    assert wrong_password.json() == unknown_email.json()
    # Every 401 names the kind of credentials the API expects (contract 3.1).
    assert wrong_password.headers.get("www-authenticate") == "Bearer"
    assert unknown_email.headers.get("www-authenticate") == "Bearer"


def test_a_failed_login_answer_repeats_neither_the_address_nor_the_password(
    client: TestClient,
) -> None:
    # Rule S-18: an error answer never contains a rejected input value. The
    # two values are built at run time so they cannot be anywhere by chance.
    marker = uuid.uuid4().hex
    address = f"nobody-{marker}@example.com"
    password = f"wrong-{marker[::-1]}"

    response = login_via_api(client, address, password)

    assert_error(response, 401, "invalid_credentials")
    address_was_echoed = address in response.text or marker in response.text
    password_was_echoed = password in response.text
    assert not address_was_echoed, "the 401 answer repeats the e-mail address"
    assert not password_was_echoed, "the 401 answer repeats the password"


def test_unknown_email_runs_the_dummy_verification(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Rule S-3: for an unknown e-mail the service still runs ONE Argon2id
    # verification against the dummy hash (verify_password(password, None)),
    # so an unknown address takes about as long as a wrong password.
    spy = VerifySpy()
    monkeypatch.setattr(security, "verify_password", spy)

    response = login_via_api(client, unique_email())

    assert_error(response, 401, "invalid_credentials")
    assert spy.calls() == ["dummy"]


def test_a_known_email_is_verified_once_against_its_stored_hash(
    client: TestClient, registered_user: ApiUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Rules S-1 and S-22: the password of an existing account is checked by
    # exactly one verify_password call, against the hash stored in its row
    # (no dummy work on top, no second Argon2 computation).
    assert registered_user.email is not None
    spy = VerifySpy()
    monkeypatch.setattr(security, "verify_password", spy)

    response = login_via_api(client, registered_user.email)

    # The spy answers "wrong", so the login is refused whatever was sent.
    assert_error(response, 401, "invalid_credentials")
    assert spy.calls() == ["stored-hash"]
    given_hash = spy.hashes[0]
    is_argon2id = given_hash is not None and given_hash.startswith("$argon2id$")
    assert is_argon2id, "the value given to verify_password is not the stored Argon2id hash"


def test_an_unknown_address_of_254_characters_is_a_401_not_a_422(client: TestClient) -> None:
    # Rule (3.7, LoginRequest): at login only the length 1 to 254 is checked.
    # The longest allowed address is looked up like any other and, being
    # unknown, ends as 401. (255 characters is a 422: see the list below.)
    address = "a" * 242 + "@example.com"
    assert len(address) == 254

    response = login_via_api(client, address)

    assert_error(response, 401, "invalid_credentials")


ODD_ADDRESS_BODIES = [
    # Sent as raw bytes: httpx cannot encode half of a surrogate pair from a
    # Python str, and the JSON escapes must reach the server as written.
    pytest.param(b'{"email": "a\\u0000b@example.com", "password": "x"}', id="nul-character"),
    pytest.param(b'{"email": "\\ud800@example.com", "password": "x"}', id="half-surrogate-pair"),
    pytest.param(b'{"email": "a b@example.com", "password": "x"}', id="space-inside"),
    pytest.param(b'{"email": "us\\u00e9r@example.com", "password": "x"}', id="non-ascii-letter"),
    pytest.param(b'{"email": "a\\u001bb@example.com", "password": "x"}', id="escape-character"),
]


@pytest.mark.parametrize("raw_body", ODD_ADDRESS_BODIES)
def test_an_odd_address_is_an_unknown_address_not_a_500(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, raw_body: bytes
) -> None:
    # Rule S-21: an address that is not printable ASCII is never sent to the
    # database. It is treated as an unknown e-mail: dummy verification, 401
    # invalid_credentials. An unauthenticated caller can therefore not turn
    # a login into a 500.
    # What an ordinary unknown address is answered with, for comparison.
    unknown_email = login_via_api(client, unique_email(), "x")
    assert_error(unknown_email, 401, "invalid_credentials")
    verify_spy = VerifySpy()
    lookup_spy = LookupSpy()
    monkeypatch.setattr(security, "verify_password", verify_spy)
    monkeypatch.setattr(users_repository, "get_user_by_email", lookup_spy)

    response = client.post(LOGIN_URL, content=raw_body, headers=JSON_HEADERS)

    assert_error(response, 401, "invalid_credentials")
    assert response.json() == unknown_email.json()
    # The same dummy work as for any unknown address ...
    assert verify_spy.calls() == ["dummy"]
    # ... and the odd text never went to the database.
    assert lookup_spy.calls == 0


def test_a_stored_text_that_is_not_a_hash_is_a_wrong_password_not_a_500(
    client: TestClient, db_session: Session
) -> None:
    # Rule (3.2, verify_password): a stored text that is not a hash is
    # "wrong password", never a 500. The Phase 2 factory stores
    # "not-a-real-hash-for-tests-only" in password_hash.
    user = make_user(db_session)
    email = user.email
    db_session.commit()
    assert email is not None

    response = login_via_api(client, email)

    assert_error(response, 401, "invalid_credentials")


@pytest.mark.parametrize(
    "password",
    [
        pytest.param(WRONG_PASSWORD, id="another-password"),
        pytest.param(TEST_PASSWORD + "x", id="one-character-too-many"),
        pytest.param(TEST_PASSWORD[:-1], id="one-character-missing"),
    ],
)
def test_a_failed_login_issues_nothing_and_writes_nothing(
    client: TestClient, db_session: Session, registered_user: ApiUser, password: str
) -> None:
    # Rule (9.6): "a failed login issues nothing". The number of refresh
    # rows is unchanged, and the users row is untouched too: last_login_at is
    # written only AFTER the password was verified (4.1, login step 5).
    assert registered_user.email is not None
    set_user_columns(db_session, registered_user.id, last_login_at=OLD, updated_at=OLD)
    tokens_before = count_tokens(db_session)

    response = login_via_api(client, registered_user.email, password)

    assert_error(response, 401, "invalid_credentials")
    assert count_tokens(db_session) == tokens_before
    row = load_user(db_session, registered_user.id)
    assert row.last_login_at == OLD
    assert row.updated_at == OLD


def test_an_unknown_email_creates_nothing(client: TestClient, db_session: Session) -> None:
    # Rule: a login never creates an account. An unknown address leaves the
    # number of users and of refresh tokens as it was.
    users_before = count_users(db_session)
    tokens_before = count_tokens(db_session)

    response = login_via_api(client, unique_email())

    assert_error(response, 401, "invalid_credentials")
    assert count_users(db_session) == users_before
    assert count_tokens(db_session) == tokens_before


def test_a_failed_login_is_logged_without_address_or_password(
    client: TestClient, registered_user: ApiUser, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule 6.5: a failed login is a WARNING, with the user_id when the
    # account exists and with no identifier when the e-mail is unknown. An
    # e-mail address, a password and a hash are never logged, at any level.
    assert registered_user.email is not None
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    unknown_address = f"nobody-{marker}@example.com"

    wrong_password = login_via_api(client, registered_user.email, WRONG_PASSWORD)
    unknown_email = login_via_api(client, unknown_address, WRONG_PASSWORD)

    assert_error(wrong_password, 401, "invalid_credentials")
    assert_error(unknown_email, 401, "invalid_credentials")
    # The auth events are the records of the auth service's own logger
    # (every module logs as get_logger(__name__), contract 3.3).
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING and record.name == "app.services.auth"
    ]
    # One WARNING per failed login.
    assert len(warnings) == 2
    # The existing account is named by its id, and only by its id.
    warnings_with_the_user_id = [text for text in warnings if str(registered_user.id) in text]
    assert len(warnings_with_the_user_id) == 1
    log_text = caplog.text
    address_logged = registered_user.email in log_text or marker in log_text
    password_logged = WRONG_PASSWORD in log_text or TEST_PASSWORD in log_text
    hash_logged = "$argon2" in log_text
    assert not address_logged, "an e-mail address was logged"
    assert not password_logged, "a password was logged"
    assert not hash_logged, "a password hash was logged"


# ---------------------------------------------------------------------
# An inactive account
# ---------------------------------------------------------------------
def test_inactive_user_with_the_correct_password_is_told_so(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule (4.1, login step 4): correct password, inactive account -> 401
    # account_inactive. Nothing is issued and no login time is recorded.
    assert registered_user.email is not None
    set_user_columns(db_session, registered_user.id, is_active=False, last_login_at=OLD)
    tokens_before = count_tokens(db_session)

    response = login_via_api(client, registered_user.email)

    assert_error(response, 401, "account_inactive")
    assert response.headers.get("www-authenticate") == "Bearer"
    assert count_tokens(db_session) == tokens_before
    assert load_user(db_session, registered_user.id).last_login_at == OLD


def test_inactive_user_with_a_wrong_password_learns_nothing(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule (4.1, login steps 3 and 4): the password is checked BEFORE the
    # active flag, so only someone who knows the password learns that the
    # account is inactive.
    assert registered_user.email is not None
    set_user_columns(db_session, registered_user.id, is_active=False)

    response = login_via_api(client, registered_user.email, WRONG_PASSWORD)

    assert_error(response, 401, "invalid_credentials")


def test_a_login_that_lost_the_race_with_a_deactivation_issues_nothing(
    client: TestClient,
    db_session: Session,
    registered_user: ApiUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rule (4.1, login step 5; T-4): the account is deactivated after the
    # login has read the row and checked the password. The guarded UPDATE
    # then changes no row -> rollback, 401 account_inactive, no token. A test
    # cannot time that, so the UPDATE's answer is replaced by "no row".
    assert registered_user.email is not None
    tokens_before = count_tokens(db_session)

    def nothing_was_updated(*args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr(users_repository, "touch_last_login", nothing_was_updated)

    response = login_via_api(client, registered_user.email)
    monkeypatch.undo()

    assert_error(response, 401, "account_inactive")
    assert count_tokens(db_session) == tokens_before
    # The rollback left the connection usable.
    assert_status(client.get(ME_URL, headers=registered_user.headers), 200)


# ---------------------------------------------------------------------
# The guarded UPDATE itself
# ---------------------------------------------------------------------
def test_touch_last_login_records_the_login_of_an_active_user(db_session: Session) -> None:
    # Rule (3.8): True for an active user, and last_login_at is the given now.
    user = make_user(db_session)
    now = datetime.now(UTC)

    changed = users_repository.touch_last_login(db_session, user_id=user.id, now=now)

    assert changed is True
    assert load_user(db_session, user.id).last_login_at == now


def test_touch_last_login_changes_nothing_for_an_inactive_user(db_session: Session) -> None:
    # Rule (3.8): the WHERE clause says "AND is_active". For an inactive
    # user no row changes: False, and both timestamps stay as they were.
    user = make_user(db_session, is_active=False, last_login_at=OLD, updated_at=OLD)

    changed = users_repository.touch_last_login(db_session, user_id=user.id, now=datetime.now(UTC))

    assert changed is False
    row = load_user(db_session, user.id)
    assert row.last_login_at == OLD
    assert row.updated_at == OLD


def test_touch_last_login_returns_false_for_an_unknown_id(db_session: Session) -> None:
    # Rule (3.8): no such row -> False (the login is then refused).
    changed = users_repository.touch_last_login(
        db_session, user_id=uuid.uuid4(), now=datetime.now(UTC)
    )

    assert changed is False


# ---------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------
INVALID_LOGIN_BODIES = [
    pytest.param({"password": TEST_PASSWORD}, id="email-missing"),
    pytest.param({"email": None, "password": TEST_PASSWORD}, id="email-null"),
    pytest.param({"email": "   ", "password": TEST_PASSWORD}, id="email-only-spaces"),
    pytest.param(
        {"email": "a" * 243 + "@example.com", "password": TEST_PASSWORD},
        id="email-255-characters",
    ),
    pytest.param({"email": "someone@example.com"}, id="password-missing"),
    pytest.param({"email": "someone@example.com", "password": None}, id="password-null"),
    pytest.param({"email": "someone@example.com", "password": ""}, id="password-empty"),
    pytest.param({"email": "someone@example.com", "password": 12345678}, id="password-a-number"),
    pytest.param(
        {"email": "someone@example.com", "password": "a" * 129}, id="password-129-characters"
    ),
    pytest.param(
        {"email": "someone@example.com", "password": TEST_PASSWORD, "remember_me": True},
        id="unknown-field",
    ),
    pytest.param([], id="body-is-a-list"),
]


@pytest.mark.parametrize("body", INVALID_LOGIN_BODIES)
def test_invalid_body_is_a_422(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, body: Any
) -> None:
    # Rule S-9 and 3.7: at login only the lengths are checked (address 1 to
    # 254 after stripping, password 1 to 128) and unknown keys are refused.
    spy = VerifySpy()
    monkeypatch.setattr(security, "verify_password", spy)

    response = client.post(LOGIN_URL, json=body)

    assert_error(response, 422, "validation_error")
    # Refused by the schema: the service, and its password work, never ran.
    assert spy.calls() == []
