"""Tests of POST /api/v1/auth/logout.

Logout takes the refresh token in the body, needs no Authorization header,
and always answers 204 with an empty body (Phase 3 contract, rule RT-15):

- it revokes every token of the family the presented token belongs to, so
  that sign-in can never be renewed again;
- it leaves the user's other families alone: other devices stay signed in;
- an unknown, expired or already revoked token is still a 204. The app can
  always "log out", whatever state its stored token is in, and the answer
  tells a stranger nothing about which tokens exist;
- an access token that was already issued keeps working until it expires
  (at most 30 minutes). That is a stated limit of the design, and one test
  here pins it down so that nobody assumes otherwise.

Every test names its rule in its first comment. That logout takes the same
row lock as a refresh (rule RT-5) is proven in test_api_auth_locking.py.

Names used in the tests: R0 is the first refresh token of a family, R1 its
successor, R1b a second successor of R0 (after a retry).

As in test_api_auth_refresh.py, no token is ever put into a failure report:
the body of a successful answer is never used as an assertion message.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core import security
from app.models import RefreshToken
from tests.api_fixtures import (
    ApiUser,
    api_url,
    api_user_from_tokens,
    assert_error,
    guest_via_api,
    login_via_api,
    logout_via_api,
    refresh_via_api,
    set_user_columns,
    sha256_hex,
    token_rows,
)

pytestmark = pytest.mark.db

LOGOUT_URL: str = api_url("/auth/logout")
ME_URL: str = api_url("/auth/me")

# (id, used_at, revoked_at) of one refresh_tokens row.
TokenState = tuple[int, datetime | None, datetime | None]


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def first_token_of(user: ApiUser) -> str:
    """Return the refresh token the user got from the fixture that created it."""
    assert user.refresh_token is not None
    return user.refresh_token


def safe_body(response: httpx.Response) -> str:
    """Return the answer's text for an assertion message, but never a token.

    An error answer holds no token and is shown in full. A successful answer
    of an auth endpoint can hold a fresh pair, so its text is withheld.
    """
    if response.status_code >= 400:
        return response.text
    return f"<the body of this {response.status_code} answer may hold tokens and is not shown>"


def refresh_ok(client: TestClient, refresh_token: str) -> str:
    """Refresh, insist on 200 and return the new refresh token."""
    response = refresh_via_api(client, refresh_token)
    assert response.status_code == 200, safe_body(response)
    return response.json()["refresh_token"]


def assert_logged_out(response: httpx.Response) -> None:
    """Check the one answer of a logout: 204 and an empty body."""
    assert response.status_code == 204, safe_body(response)
    assert response.content == b""


def assert_refresh_refused(response: httpx.Response) -> None:
    """Check that a refresh was refused with 401 "invalid_refresh_token"."""
    assert response.status_code == 401, (
        f"expected 401 invalid_refresh_token, got {response.status_code}: {safe_body(response)}"
    )
    assert_error(response, 401, "invalid_refresh_token")


def token_table_state(session: Session) -> list[TokenState]:
    """Return (id, used_at, revoked_at) of EVERY refresh_tokens row, ordered by id.

    Two of these lists, taken before and after a request, are equal exactly
    when the request added no row, removed none and changed neither of the
    two columns that can change. It holds numbers and times only, no hash.
    """
    statement = select(RefreshToken.id, RefreshToken.used_at, RefreshToken.revoked_at).order_by(
        RefreshToken.id
    )
    return [(row.id, row.used_at, row.revoked_at) for row in session.execute(statement)]


# ---------------------------------------------------------------------
# What a logout revokes
# ---------------------------------------------------------------------
def test_logout_revokes_the_whole_family(
    client: TestClient,
    db_session: Session,
    session_factory: Callable[[], Session],
    guest_user: ApiUser,
) -> None:
    # Rule RT-15. Roadmap: "logout revokes". The revocation is committed:
    # a new session sees it.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)
    r0_used_at = token_rows(db_session, guest_user.id)[0].used_at

    response = logout_via_api(client, r1)

    assert_logged_out(response)
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    # Two rows: a logout issues nothing.
    assert len(rows) == 2
    assert all(row.revoked_at is not None for row in rows)
    # One timestamp for the whole family (rule RT-2).
    assert len({row.revoked_at for row in rows}) == 1
    # Only revoked_at was written: "used" still says what really happened.
    assert rows[0].used_at == r0_used_at
    assert rows[1].used_at is None
    # Neither token of the family can renew the session any more.
    assert_refresh_refused(refresh_via_api(client, r1))
    assert_refresh_refused(refresh_via_api(client, r0))


def test_logout_with_an_older_token_of_the_family_still_revokes_it(
    client: TestClient, session_factory: Callable[[], Session], guest_user: ApiUser
) -> None:
    # Rule RT-15: the family of the presented token is revoked, whichever
    # token of the family it is. Here the already used R0 is sent, and the
    # live R1 dies with it.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)

    response = logout_via_api(client, r0)

    assert_logged_out(response)
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    assert len(rows) == 2
    assert all(row.revoked_at is not None for row in rows)
    assert_refresh_refused(refresh_via_api(client, r1))


def test_logout_after_a_retry_revokes_every_sibling(
    client: TestClient, session_factory: Callable[[], Session], guest_user: ApiUser
) -> None:
    # Rules RT-15 and RT-9: after a lost-response retry the family holds two
    # unused tokens, R1 and R1b. A logout with one of them must also kill
    # the other, which may be the one a thief holds.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)
    r1b = refresh_ok(client, r0)

    response = logout_via_api(client, r1b)

    assert_logged_out(response)
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    assert len(rows) == 3
    assert all(row.revoked_at is not None for row in rows)
    assert len({row.revoked_at for row in rows}) == 1
    assert_refresh_refused(refresh_via_api(client, r1))


def test_logout_revokes_one_family_only(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule RT-15: "other families of the same user (other devices) stay valid".
    assert registered_user.email is not None
    first_device = first_token_of(registered_user)
    second_login = login_via_api(client, registered_user.email)
    assert second_login.status_code == 200, safe_body(second_login)
    second_device = second_login.json()["refresh_token"]

    response = logout_via_api(client, first_device)

    assert_logged_out(response)
    rows = {row.token_hash: row for row in token_rows(db_session, registered_user.id)}
    assert len(rows) == 2
    assert rows[sha256_hex(first_device)].revoked_at is not None
    assert rows[sha256_hex(second_device)].revoked_at is None
    # The other device is still signed in.
    refresh_ok(client, second_device)


def test_logout_leaves_other_users_alone(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-15: only the family of the presented token is touched.
    other_response = guest_via_api(client)
    assert other_response.status_code == 201, safe_body(other_response)
    other_guest = api_user_from_tokens(client, other_response.json())

    response = logout_via_api(client, first_token_of(guest_user))

    assert_logged_out(response)
    assert all(row.revoked_at is None for row in token_rows(db_session, other_guest.id))
    refresh_ok(client, first_token_of(other_guest))


# ---------------------------------------------------------------------
# Always 204, whatever the token's state
# ---------------------------------------------------------------------
def test_logout_of_an_unknown_token_is_a_204_and_changes_nothing(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-15, first step: no row with this hash -> 204 with no change.
    state_before = token_table_state(db_session)
    never_issued = security.generate_refresh_token()

    response = logout_via_api(client, never_issued)

    assert_logged_out(response)
    assert token_table_state(db_session) == state_before
    refresh_ok(client, first_token_of(guest_user))


def test_logout_twice_is_a_204_both_times(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Section 4.1: 204 "also for an already revoked token".
    r0 = first_token_of(guest_user)
    assert_logged_out(logout_via_api(client, r0))
    state_after_first = token_table_state(db_session)
    assert token_rows(db_session, guest_user.id)[0].revoked_at is not None

    second = logout_via_api(client, r0)

    assert_logged_out(second)
    # revoked_at is written once and never overwritten.
    assert token_table_state(db_session) == state_after_first


def test_logout_of_an_expired_token_is_a_204_and_revokes_its_family(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Section 4.1: 204 "also for an expired token". Rule RT-15 has no expiry
    # step: a row was found, so its family is revoked. (An expired token is
    # useless anyway; its family may still hold a live successor.)
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)
    now = datetime.now(UTC)
    db_session.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == sha256_hex(r0))
        .values(created_at=now - timedelta(days=61), expires_at=now - timedelta(days=1))
    )
    db_session.commit()

    response = logout_via_api(client, r0)

    assert_logged_out(response)
    rows = token_rows(db_session, guest_user.id)
    assert len(rows) == 2
    assert all(row.revoked_at is not None for row in rows)
    assert_refresh_refused(refresh_via_api(client, r1))


def test_logout_of_an_inactive_users_token_is_a_204_and_revokes_its_family(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-15 has no "is the account active" step either: logging out is
    # always allowed, and it can only ever remove access.
    r0 = first_token_of(guest_user)
    set_user_columns(db_session, guest_user.id, is_active=False)

    response = logout_via_api(client, r0)

    assert_logged_out(response)
    rows = token_rows(db_session, guest_user.id)
    assert len(rows) == 1
    assert rows[0].revoked_at is not None


# ---------------------------------------------------------------------
# What a logout needs, and what it cannot do
# ---------------------------------------------------------------------
def test_logout_needs_no_authorization_header(client: TestClient, guest_user: ApiUser) -> None:
    # Section 4.1: POST /auth/logout has "Auth: none".
    r0 = first_token_of(guest_user)

    # Sent with no headers of our own at all, and once more with a header
    # that would be a 401 anywhere else: logout does not read it.
    response = client.post(LOGOUT_URL, json={"refresh_token": r0})
    with_broken_header = client.post(
        LOGOUT_URL, json={"refresh_token": r0}, headers={"Authorization": "Bearer not-a-jwt"}
    )

    assert_logged_out(response)
    assert_logged_out(with_broken_header)
    assert_refresh_refused(refresh_via_api(client, r0))


def test_access_token_issued_before_the_logout_still_works(
    client: TestClient, guest_user: ApiUser
) -> None:
    # Rule RT-15, last sentence: "an access token already issued keeps
    # working until its exp". A stated limit: the access token is not stored
    # anywhere, so it cannot be revoked.
    assert_logged_out(logout_via_api(client, first_token_of(guest_user)))

    response = client.get(ME_URL, headers=guest_user.headers)

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(guest_user.id)


# ---------------------------------------------------------------------
# Input validation (RT-3)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "body",
    [
        pytest.param({}, id="missing"),
        pytest.param({"refresh_token": ""}, id="empty"),
        pytest.param({"refresh_token": "a" * 129}, id="129-characters"),
        pytest.param({"refresh_token": "has a space"}, id="a-space"),
        pytest.param({"refresh_token": "abc+def/ghi="}, id="plus-slash-equals"),
        pytest.param({"refresh_token": 12345}, id="a-number"),
        pytest.param({"refresh_token": None}, id="null"),
        pytest.param({"refresh_token": "a" * 43, "everywhere": True}, id="unknown-field"),
    ],
)
def test_a_malformed_logout_body_is_a_422(
    client: TestClient, db_session: Session, guest_user: ApiUser, body: dict[str, Any]
) -> None:
    # Rule RT-3 and section 3.7: logout takes the same body as refresh. A
    # refused body revokes nothing (the guest is here so that there is
    # something that could be revoked).
    state_before = token_table_state(db_session)

    response = client.post(LOGOUT_URL, json=body)

    assert_error(response, 422, "validation_error")
    assert token_table_state(db_session) == state_before


def test_a_malformed_token_is_refused_before_anything_is_hashed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Rule RT-3: "refused with 422 before anything is hashed". The service
    # calls security.hash_refresh_token through the module, so a counter put
    # in its place sees every call. It counts and passes the value on; it
    # keeps no token.
    calls: list[int] = []
    real_hash = security.hash_refresh_token

    def counting_hash(raw_token: str) -> str:
        calls.append(1)
        return real_hash(raw_token)

    monkeypatch.setattr(security, "hash_refresh_token", counting_hash)

    too_long = client.post(LOGOUT_URL, json={"refresh_token": "a" * 129})
    odd_character = client.post(LOGOUT_URL, json={"refresh_token": "has a space"})

    assert_error(too_long, 422, "validation_error")
    assert_error(odd_character, 422, "validation_error")
    assert calls == []

    # The counter does see a request that gets past the schema; without
    # this line the test would also pass if it watched the wrong function.
    assert_logged_out(logout_via_api(client, security.generate_refresh_token()))
    assert len(calls) >= 1
