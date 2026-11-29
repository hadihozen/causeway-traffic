"""Tests of what the auth code leaves behind: in the tables, in the log, in repr().

A secret here means: a password, a password hash, an access token, a raw
refresh token, or the hash of a refresh token. The rules under test
(Phase 3 contract, rules RT-1, RT-9, RT-17, S-10, S-23 and section 6.5):

- the table refresh_tokens holds only SHA-256 digests (64 lower-case hex
  characters), never a token; the table users holds an Argon2id hash, never
  a password;
- no log line of the application contains a secret or an e-mail address.
  Auth events are logged with user_id and family_id only;
- two events that matter for security always leave a trace: a detected reuse
  (WARNING) and an accepted retry of an already used token (INFO, and
  WARNING when it keeps happening);
- repr() and str() of the objects that carry a password or a token leave the
  value out, so it cannot slip into a log line or an error report;
- the start-up clean-up deletes expired rows and nothing else.

The secrets these tests search for are the real ones of the test run (the
tokens the API just returned), not texts typed into this file.
"""

import logging
import re
import types
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import RefreshToken, User
from app.repositories import refresh_tokens as refresh_tokens_repo
from app.repositories import users as users_repo
from app.schemas.auth import LoginRequest, RefreshTokenRequest, RegisterRequest, TokenResponse
from app.services import auth as auth_service
from app.services.auth import IssuedTokens
from tests.api_fixtures import (
    TEST_PASSWORD,
    ApiUser,
    api_user_from_tokens,
    assert_error,
    assert_status,
    guest_via_api,
    login_via_api,
    logout_via_api,
    refresh_via_api,
    register_via_api,
    sha256_hex,
    token_rows,
    unique_email,
)
from tests.factories import make_refresh_token, make_user

# The "db" mark is on each test that needs PostgreSQL, not on the whole module:
# the tests without it use no database and must also run while PostgreSQL is
# stopped (conftest.py skips every test marked "db" in that case).

SHA256_HEX = re.compile(r"[0-9a-f]{64}")

# The logger of the auth service. Its records are the auth events.
AUTH_LOGGER_NAME: str = "app.services.auth"


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
class TokenCollector:
    """Remembers every token the API returned during one test."""

    def __init__(self) -> None:
        self.access_tokens: list[str] = []
        self.refresh_tokens: list[str] = []

    def keep(self, response: httpx.Response, expected_status: int) -> dict[str, Any]:
        """Check the status, remember both tokens of the answer and return its body."""
        # The body is shown only for an error answer: a successful answer
        # holds tokens, and a token has no place in a test report either.
        shown = response.text if response.status_code >= 400 else "<a body with tokens>"
        assert response.status_code == expected_status, shown
        body = response.json()
        self.access_tokens.append(body["access_token"])
        self.refresh_tokens.append(body["refresh_token"])
        return body


def first_token_of(user: ApiUser) -> str:
    """Return the refresh token the user got from the fixture that created it."""
    assert user.refresh_token is not None
    return user.refresh_token


def auth_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the captured records of the auth service, oldest first."""
    return [record for record in caplog.records if record.name == AUTH_LOGGER_NAME]


def positions_found_in(text: str, secrets_to_find: list[str]) -> list[int]:
    """Return the POSITIONS (0, 1, 2, ...) of the secrets that occur in the text.

    The tests assert that this list is empty. A failure then prints which
    entry of the list was found, by its number, and not the secret itself:
    "assert secret not in text" would print the token and the whole text
    into the test report, which is the very leak these tests are about.
    """
    return [position for position, secret in enumerate(secrets_to_find) if secret in text]


# ---------------------------------------------------------------------
# What is stored
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_tables_hold_only_hashes(client: TestClient, db_session: Session) -> None:
    # Rule RT-1 (only the SHA-256 digest is stored) and S-10 (only the
    # Argon2id hash of a password). Roadmap: "the table holds only
    # 64-character hex hashes".
    seen = TokenCollector()
    email = unique_email()

    # One of everything that issues or touches a token.
    guest = seen.keep(guest_via_api(client), 201)
    registered = seen.keep(register_via_api(client, email=email), 201)
    logged_in = seen.keep(login_via_api(client, email), 200)
    r1 = seen.keep(refresh_via_api(client, guest["refresh_token"]), 200)
    r2 = seen.keep(refresh_via_api(client, r1["refresh_token"]), 200)
    seen.keep(refresh_via_api(client, r2["refresh_token"]), 200)
    # A retry: the token that was used last, presented once more.
    seen.keep(refresh_via_api(client, r2["refresh_token"]), 200)
    assert_status(logout_via_api(client, logged_in["refresh_token"]), 204)

    guest_id = api_user_from_tokens(client, guest).id
    registered_id = api_user_from_tokens(client, registered).id
    user_ids = [guest_id, registered_id]

    # Every hash in the whole table has the shape of a SHA-256 digest.
    all_hashes = db_session.execute(select(RefreshToken.token_hash)).scalars().all()
    assert all_hashes
    assert all(SHA256_HEX.fullmatch(token_hash) for token_hash in all_hashes)

    # The rows of this test are exactly the digests of the tokens returned.
    token_table = RefreshToken.__table__
    token_table_rows = db_session.execute(
        select(token_table).where(token_table.c.user_id.in_(user_ids))
    ).all()
    stored_hashes = {row.token_hash for row in token_table_rows}
    assert len(seen.refresh_tokens) == 7
    assert len(stored_hashes) == 7
    stored_are_the_digests_of_the_returned_tokens = stored_hashes == {
        sha256_hex(raw) for raw in seen.refresh_tokens
    }
    assert stored_are_the_digests_of_the_returned_tokens

    # No column of any of these rows contains a token or the password.
    user_table = User.__table__
    user_table_rows = db_session.execute(
        select(user_table).where(user_table.c.id.in_(user_ids))
    ).all()
    assert len(user_table_rows) == 2
    secrets_to_find = [TEST_PASSWORD, *seen.access_tokens, *seen.refresh_tokens]
    for row in [*token_table_rows, *user_table_rows]:
        for value in row:
            found = positions_found_in(str(value), secrets_to_find)
            assert found == [], "a stored column holds entries of secrets_to_find (by position)"

    # What the users row does hold is an Argon2id hash.
    stored_password_hash = db_session.execute(
        select(User.password_hash).where(User.id == registered_id)
    ).scalar_one()
    assert stored_password_hash is not None
    assert stored_password_hash.startswith("$argon2id$")


# ---------------------------------------------------------------------
# What is logged
# ---------------------------------------------------------------------
@pytest.mark.db
def test_nothing_secret_is_logged(
    client: TestClient, db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    # Section 6.5 ("never logged, at any level") and rule RT-1. Exit
    # checklist: "no raw refresh token or access token is written to a log".
    caplog.set_level(logging.DEBUG, logger="app")
    seen = TokenCollector()
    email = unique_email()

    # Registration, a refused second registration, a right and a wrong login.
    registered = seen.keep(register_via_api(client, email=email), 201)
    assert_error(register_via_api(client, email=email), 409, "email_already_registered")
    logged_in = seen.keep(login_via_api(client, email), 200)
    assert_error(login_via_api(client, email, "not-the-right-password"), 401, "invalid_credentials")
    assert_error(login_via_api(client, unique_email()), 401, "invalid_credentials")
    # A guest: refresh, retry, a second refresh, then the reuse of the first token.
    guest = seen.keep(guest_via_api(client), 201)
    r0 = guest["refresh_token"]
    r1 = seen.keep(refresh_via_api(client, r0), 200)
    seen.keep(refresh_via_api(client, r0), 200)
    seen.keep(refresh_via_api(client, r1["refresh_token"]), 200)
    assert_error(refresh_via_api(client, r0), 401, "invalid_refresh_token")
    # An unknown token and a logout.
    assert_error(refresh_via_api(client, "A" * 43), 401, "invalid_refresh_token")
    assert_status(logout_via_api(client, logged_in["refresh_token"]), 204)

    registered_id = api_user_from_tokens(client, registered).id
    password_hash = db_session.execute(
        select(User.password_hash).where(User.id == registered_id)
    ).scalar_one()
    assert password_hash is not None

    # The test would prove nothing if the log were empty.
    assert auth_records(caplog), "no auth event was captured"
    log_text = caplog.text
    forbidden = [
        TEST_PASSWORD,
        "not-the-right-password",
        password_hash,
        "$argon2id$",
        email,
        *seen.access_tokens,
        *seen.refresh_tokens,
        *(sha256_hex(raw) for raw in seen.refresh_tokens),
    ]
    found = positions_found_in(log_text, forbidden)
    assert found == [], "the log holds entries of the list 'forbidden' (by position)"


@pytest.mark.db
def test_reuse_logs_one_warning_with_user_id_and_family_id(
    client: TestClient,
    db_session: Session,
    guest_user: ApiUser,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule RT-6 (g): reuse is logged as a WARNING with user_id and
    # family_id, the only identifiers a log line may carry (section 6.5).
    caplog.set_level(logging.DEBUG, logger="app")
    r0 = first_token_of(guest_user)
    r1 = refresh_via_api(client, r0).json()["refresh_token"]
    assert_status(refresh_via_api(client, r1), 200)
    family_id = token_rows(db_session, guest_user.id)[0].family_id
    caplog.clear()

    replay = refresh_via_api(client, r0)

    assert_error(replay, 401, "invalid_refresh_token")
    warnings = [record for record in auth_records(caplog) if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert str(guest_user.id) in message
    assert str(family_id) in message
    assert positions_found_in(message, [r0, r1, sha256_hex(r0), sha256_hex(r1)]) == []


@pytest.mark.db
def test_an_accepted_retry_leaves_a_trace(
    client: TestClient,
    db_session: Session,
    guest_user: ApiUser,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule RT-9: the one branch that ACCEPTS a used token always leaves a
    # log record, at INFO, and at WARNING above RETRY_WARNING_THRESHOLD.
    caplog.set_level(logging.DEBUG, logger="app")
    assert auth_service.RETRY_WARNING_THRESHOLD == 3
    r0 = first_token_of(guest_user)
    assert_status(refresh_via_api(client, r0), 200)
    family_id = token_rows(db_session, guest_user.id)[0].family_id
    caplog.clear()

    def retry_records() -> list[logging.LogRecord]:
        marker = "refresh retry accepted"
        return [record for record in auth_records(caplog) if marker in record.getMessage()]

    # R0 was used and its successor was not: presenting R0 again is accepted.
    first_retry = refresh_via_api(client, r0)

    assert_status(first_retry, 200)
    records = retry_records()
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    message = records[0].getMessage()
    assert str(guest_user.id) in message
    assert str(family_id) in message
    # Two unused successors exist now: the first one and the retry's.
    assert "live_successors=2" in message
    not_to_be_logged = [
        r0,
        sha256_hex(r0),
        first_retry.json()["refresh_token"],
        first_retry.json()["access_token"],
    ]
    assert positions_found_in(message, not_to_be_logged) == []

    # Three more retries of the same token: 3, 4 and 5 live successors.
    for _ in range(3):
        assert_status(refresh_via_api(client, r0), 200)

    records = retry_records()
    assert [record.levelno for record in records] == [
        logging.INFO,
        logging.INFO,
        logging.WARNING,
        logging.WARNING,
    ]
    assert "live_successors=5" in records[-1].getMessage()
    # The behaviour did not change: nothing was revoked.
    assert all(row.revoked_at is None for row in token_rows(db_session, guest_user.id))


@pytest.mark.db
def test_a_retired_sibling_is_not_counted_as_a_live_successor(
    client: TestClient,
    db_session: Session,
    guest_user: ApiUser,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule RT-9: live_successors is the number of later tokens that are
    # neither used NOR revoked. Review finding: the number was taken as "all
    # later rows plus one", which also counted a sibling that had been
    # retired (unused but revoked), so the WARNING, the only sign of a stolen
    # last-used token, came one retry early for every such row.
    caplog.set_level(logging.DEBUG, logger="app")
    r0 = first_token_of(guest_user)
    # R0 -> R1, then a retry of R0 -> R1b (a sibling of R1).
    r1 = refresh_via_api(client, r0).json()["refresh_token"]
    assert_status(refresh_via_api(client, r0), 200)
    # R1 is used: R1b is retired (RT-10) and R2 is issued.
    assert_status(refresh_via_api(client, r1), 200)
    caplog.clear()

    # A retry of R1 issues R2b. Later than R1 there are now three rows:
    # R1b (revoked), R2 and R2b (both alive).
    retry = refresh_via_api(client, r1)

    assert_status(retry, 200)
    messages = [
        record.getMessage()
        for record in auth_records(caplog)
        if "refresh retry accepted" in record.getMessage()
    ]
    assert len(messages) == 1
    assert "live_successors=2" in messages[0]
    # The log line agrees with the table.
    rows = token_rows(db_session, guest_user.id)
    assert len(rows) == 5
    alive = [row for row in rows if row.used_at is None and row.revoked_at is None]
    assert len(alive) == 2
    retired = [row for row in rows if row.used_at is None and row.revoked_at is not None]
    assert len(retired) == 1


@pytest.mark.db
def test_count_live_later_tokens_counts_unused_unrevoked_later_rows_only(
    db_session: Session,
) -> None:
    # The repository function behind that number, on rows made by hand: of
    # the rows AFTER the given one, only those that are neither used nor
    # revoked count, and only those of the same family.
    user = make_user(db_session)
    family_id = uuid.uuid4()
    now = datetime.now(UTC)

    def row(**columns: Any) -> RefreshToken:
        return make_refresh_token(db_session, user_id=user.id, family_id=family_id, **columns)

    earlier = row()
    start = row(used_at=now)
    row(used_at=now)  # later, used
    row(revoked_at=now)  # later, revoked
    row()  # later, alive
    row()  # later, alive
    # An alive row of ANOTHER family of the same user.
    make_refresh_token(db_session, user_id=user.id)

    count = refresh_tokens_repo.count_live_later_tokens(
        db_session, family_id=family_id, after_id=start.id
    )

    assert count == 2
    assert earlier.id < start.id


# ---------------------------------------------------------------------
# What repr() shows (needs no database)
# ---------------------------------------------------------------------
def test_repr_hides_passwords_and_tokens() -> None:
    # Rule S-23: objects that carry a password or a token leave it out of
    # their repr(). The three values below are made up for this test.
    # Built at run time, so the values cannot be anywhere else by accident.
    password = "pw-" + uuid.uuid4().hex
    access_token = "access-" + uuid.uuid4().hex
    refresh_token = uuid.uuid4().hex

    objects: list[object] = [
        RegisterRequest(email="a@example.com", password=password),
        LoginRequest(email="a@example.com", password=password),
        RefreshTokenRequest(refresh_token=refresh_token),
        TokenResponse(access_token=access_token, expires_in=1800, refresh_token=refresh_token),
        IssuedTokens(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=1800,
            user_id=uuid.uuid4(),
            family_id=uuid.uuid4(),
        ),
    ]

    for item in objects:
        shown = repr(item) + " " + str(item)
        assert password not in shown
        assert access_token not in shown
        assert refresh_token not in shown

    # The JSON output is unchanged: the response still carries both tokens.
    dumped = TokenResponse(
        access_token=access_token, expires_in=1800, refresh_token=refresh_token
    ).model_dump()
    assert dumped == {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": 1800,
        "refresh_token": refresh_token,
    }


# ---------------------------------------------------------------------
# Reading a database error without reading its text (needs no database)
# ---------------------------------------------------------------------
def integrity_error(driver_error: object, text: str = "INSERT INTO users ...") -> IntegrityError:
    """Build SQLAlchemy's IntegrityError around a stand-in for the driver's own error."""
    return IntegrityError(text, {}, driver_error)  # type: ignore[arg-type]


def driver_error_naming(constraint_name: str | None, message: str = "") -> Exception:
    """Return a stand-in for psycopg's error: the constraint name sits in .diag."""
    error = Exception(message)
    error.diag = types.SimpleNamespace(constraint_name=constraint_name)  # type: ignore[attr-defined]
    return error


def test_is_email_unique_violation_reads_the_constraint_name_only() -> None:
    # Rule S-7: the lost race for an e-mail address is recognised by the
    # NAME of the violated constraint, uq_users_email_lower, and by nothing
    # else. No test could fail before if the function had answered True for
    # every IntegrityError; this one does.
    is_email_race = users_repo.is_email_unique_violation
    assert users_repo.EMAIL_UNIQUE_INDEX == "uq_users_email_lower"

    assert is_email_race(integrity_error(driver_error_naming("uq_users_email_lower"))) is True
    # Another constraint of the same table is another fault.
    assert is_email_race(integrity_error(driver_error_naming("ck_users_role"))) is False
    assert is_email_race(integrity_error(driver_error_naming(None))) is False
    # A driver error without diagnostics at all.
    assert is_email_race(integrity_error(Exception("no diag here"))) is False
    # The name is never searched for in the TEXT of the error or of the
    # statement: here it appears in both, but the constraint is another one.
    misleading = integrity_error(
        driver_error_naming("ck_users_role", "violates uq_users_email_lower"),
        text="INSERT ... uq_users_email_lower",
    )
    assert is_email_race(misleading) is False


# ---------------------------------------------------------------------
# The start-up clean-up (RT-17)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_purge_expired_removes_only_expired_rows(db_session: Session) -> None:
    # Rule RT-17. Roadmap: "the start-up clean-up removes only expired
    # rows". What happens when the clean-up FAILS is tested in
    # test_api_auth_cleanup.py.
    now = datetime.now(UTC)
    # Rows that are already expired when the test starts (there should be
    # none) are cleared first, so that the count below is this test's own.
    # Like everything else here, this is rolled back after the test.
    refresh_tokens_repo.purge_expired(db_session, now=now)

    user = make_user(db_session)
    expired = make_refresh_token(
        db_session,
        user_id=user.id,
        created_at=now - timedelta(days=61),
        expires_at=now - timedelta(days=1),
    )
    valid = make_refresh_token(db_session, user_id=user.id, created_at=now - timedelta(days=1))
    used = make_refresh_token(
        db_session,
        user_id=user.id,
        created_at=now - timedelta(days=2),
        used_at=now - timedelta(days=1),
    )
    revoked = make_refresh_token(
        db_session,
        user_id=user.id,
        created_at=now - timedelta(days=2),
        revoked_at=now - timedelta(days=1),
    )
    # Expires exactly "now": the rule is "expires_at < now", so it stays.
    boundary = make_refresh_token(
        db_session,
        user_id=user.id,
        created_at=now - timedelta(days=60),
        expires_at=now,
    )
    expired_id = expired.id
    kept_ids = {valid.id, used.id, revoked.id, boundary.id}

    deleted = refresh_tokens_repo.purge_expired(db_session, now=now)

    assert deleted == 1
    remaining = set(
        db_session.execute(select(RefreshToken.id).where(RefreshToken.user_id == user.id)).scalars()
    )
    assert remaining == kept_ids
    assert expired_id not in remaining
