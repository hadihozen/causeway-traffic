"""Tests of POST /api/v1/auth/refresh: rotation, reuse detection and its softening.

The rules under test are RT-1 to RT-4, RT-6 to RT-14 and RT-16 of the Phase 3
contract (section 5). Every test names its rule in its first comment. Rule
RT-5 (the row lock) has a file of its own, test_api_auth_locking.py; RT-15
(logout) is in test_api_auth_logout.py and RT-17 (the start-up clean-up) in
test_api_auth_cleanup.py. In short:

- Rotation. A refresh marks the presented token "used" and issues a
  successor in the same family.
- Reuse detection. Presenting a revoked token, or a used token after a later
  token of its family was used, revokes the WHOLE family: two parties hold
  tokens of one family and the server cannot tell which is the real device.
- The softening. The most recently used token is accepted once more while
  its successor has not been used: the app most likely never received the
  answer to its last refresh. A guest must not lose the account because of
  one lost response.
- Expiry is checked first and changes nothing.
- A revocation is committed BEFORE the 401 is sent. The tests look at the
  rows through a new session to prove that it survived the failed request.
- Every failure is the same 401 "invalid_refresh_token".

Names used in the tests: R0 is the first refresh token of a family, R1 its
successor, R1b a second successor of R0 (after a retry), R2 the successor of
R1 or R1b.

Almost every test starts from a guest: creating one costs no password hash,
and a guest's tokens follow exactly the same rules as anyone else's.

Two habits of this file:

- No waiting for real time. A token is made "expired" by moving its row into
  the past, or the request's clock is replaced through the dependency
  get_now (the one timestamp of a request).
- No token in a failure report. A comparison of two tokens or two hashes is
  first stored in a variable with a telling name and only that variable is
  asserted, and the body of a successful answer (which holds tokens) is never
  used as an assertion message.
"""

import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_now
from app.core import security
from app.core.config import get_settings
from app.models import RefreshToken, User
from app.services import auth as auth_service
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
    login_via_api,
    logout_via_api,
    refresh_via_api,
    register_via_api,
    set_user_columns,
    sha256_hex,
    token_rows,
)
from tests.factories import make_refresh_token

pytestmark = pytest.mark.db

# A value that no write of today can produce (contract 9.3, rule 3).
OLD: datetime = datetime(2020, 1, 1, tzinfo=UTC)

ME_URL: str = api_url("/auth/me")
REFRESH_URL: str = api_url("/auth/refresh")

# What secrets.token_urlsafe(32) produces: 43 URL-safe characters (rule RT-1).
RAW_TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]{43}")

# (id, used_at, revoked_at) of one refresh_tokens row.
TokenState = tuple[int, datetime | None, datetime | None]


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def first_token_of(user: ApiUser) -> str:
    """Return R0, the refresh token the user got when it was created."""
    assert user.refresh_token is not None
    return user.refresh_token


def safe_body(response: httpx.Response) -> str:
    """Return the answer's text for an assertion message, but never a token.

    An error answer holds no token and is shown in full. A successful answer
    of an auth endpoint holds a fresh pair, so its text is withheld.
    """
    if response.status_code >= 400:
        return response.text
    return f"<the body of this {response.status_code} answer holds tokens and is not shown>"


def refresh_ok(client: TestClient, refresh_token: str) -> dict[str, Any]:
    """Refresh, insist on 200 and return the new pair."""
    response = refresh_via_api(client, refresh_token)
    assert response.status_code == 200, safe_body(response)
    return response.json()


def assert_refused(response: httpx.Response) -> None:
    """Check that a refresh was refused: 401 "invalid_refresh_token", in the one error shape."""
    assert response.status_code == 401, (
        f"expected 401 invalid_refresh_token, got {response.status_code}: {safe_body(response)}"
    )
    assert_error(response, 401, "invalid_refresh_token")


def row_of(session: Session, raw_token: str) -> RefreshToken:
    """Return the stored row of this raw token, as it is NOW.

    The table holds only the SHA-256 digest, so that is what is looked up.
    populate_existing makes the session read the row again instead of
    handing back a copy it loaded earlier.
    """
    statement = (
        select(RefreshToken)
        .where(RefreshToken.token_hash == sha256_hex(raw_token))
        .execution_options(populate_existing=True)
    )
    return session.execute(statement).scalar_one()


def make_token_expired(session: Session, raw_token: str) -> None:
    """Move this token's lifetime into the past and commit.

    created_at is moved too, because the table requires expires_at > created_at.
    """
    now = datetime.now(UTC)
    session.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == sha256_hex(raw_token))
        .values(created_at=now - timedelta(days=61), expires_at=now - timedelta(days=1))
    )
    session.commit()


def load_user(session: Session, user_id: uuid.UUID) -> User:
    """Return the users row as it is stored NOW."""
    statement = select(User).where(User.id == user_id).execution_options(populate_existing=True)
    return session.execute(statement).scalar_one()


def count_users(session: Session) -> int:
    """Return the number of rows in "users" as this session sees it now."""
    return session.execute(select(func.count()).select_from(User)).scalar_one()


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


def set_request_time(application: FastAPI, moment: datetime) -> None:
    """Make every following request of this test happen at "moment".

    get_now is the dependency that gives a request its ONE timestamp.
    Replacing it moves the clock without waiting. It is only used for
    refresh requests here, never for a request that needs an access token
    (a token issued "in the future" is refused by the JWT library). The
    fixture api_app removes the replacement after the test.
    """
    application.dependency_overrides[get_now] = lambda: moment


# ---------------------------------------------------------------------
# Rotation (RT-7), the stored value (RT-1) and the one timestamp (RT-2)
# ---------------------------------------------------------------------
def test_a_refresh_returns_a_working_pair(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-7 (rotation) and RT-1 (the shape of the raw token). Roadmap:
    # "a refresh returns a working pair".
    r0 = first_token_of(guest_user)
    r0_expires_before = row_of(db_session, r0).expires_at
    last_login_before = load_user(db_session, guest_user.id).last_login_at

    response = refresh_via_api(client, r0)

    assert response.status_code == 200, safe_body(response)
    # Section 4.1: an answer that holds tokens must not be kept by any cache.
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in", "refresh_token"}
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == security.access_token_ttl_seconds()
    r1 = body["refresh_token"]
    r1_is_a_new_value = r1 != r0
    assert r1_is_a_new_value
    r1_has_the_shape_of_a_raw_token = RAW_TOKEN_SHAPE.fullmatch(r1) is not None
    assert r1_has_the_shape_of_a_raw_token

    # The new access token belongs to the same user.
    me = client.get(ME_URL, headers=auth_headers(body["access_token"]))
    assert me.status_code == 200, me.text
    assert me.json()["id"] == str(guest_user.id)

    row_r0 = row_of(db_session, r0)
    row_r1 = row_of(db_session, r1)
    assert row_r0.used_at is not None
    assert row_r0.revoked_at is None
    assert row_r1.family_id == row_r0.family_id
    assert row_r1.user_id == guest_user.id
    assert row_r1.used_at is None
    assert row_r1.revoked_at is None
    # Sliding expiry: the successor lives longer than the token it replaced.
    assert row_r1.expires_at > r0_expires_before
    # A refresh is not a login (rule RT-4): last_login_at is left alone.
    assert load_user(db_session, guest_user.id).last_login_at == last_login_before

    # The new refresh token can be refreshed again.
    refresh_ok(client, r1)


def test_a_guest_is_the_same_user_after_the_access_token_has_expired(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Roadmap: "a guest is the same user (same users.id) after the access
    # token has expired". A guest has no password, so the refresh token is
    # the ONLY way back into the account after 30 minutes.
    users_before = count_users(db_session)
    refresh_token = first_token_of(guest_user)

    # Two rounds: the account also survives the second expiry, which is
    # reached with a token that itself came out of a refresh.
    for _ in range(2):
        # Thirty minutes later the access token is refused ...
        expired = client.get(ME_URL, headers=auth_headers(expired_access_token(guest_user.id)))
        assert_error(expired, 401, "token_expired")

        # ... and the refresh token brings the guest back in.
        pair = refresh_ok(client, refresh_token)
        me = client.get(ME_URL, headers=auth_headers(pair["access_token"]))
        assert me.status_code == 200, me.text
        assert me.json()["id"] == str(guest_user.id)
        assert me.json()["is_guest"] is True
        refresh_token = pair["refresh_token"]

    # The same row all along: renewing a session never creates a user.
    assert count_users(db_session) == users_before


def test_one_refresh_uses_one_timestamp(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-2 (docs/database_design.md 12.3): one timestamp per request.
    r0 = first_token_of(guest_user)

    r1 = refresh_ok(client, r0)["refresh_token"]

    row_r0 = row_of(db_session, r0)
    row_r1 = row_of(db_session, r1)
    # Exactly the same instant: an implementation that asks the clock more
    # than once per request fails here.
    assert row_r0.used_at == row_r1.created_at
    lifetime = timedelta(days=get_settings().refresh_token_expire_days)
    assert in_utc(row_r1.expires_at) - in_utc(row_r1.created_at) == lifetime


def test_the_new_access_token_carries_the_request_time_and_three_claims(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-2 (the access token's "iat" is the request's timestamp too) and
    # S-12 (the claims are sub, iat and exp only).
    r0 = first_token_of(guest_user)

    pair = refresh_ok(client, r0)

    # Only the readable middle part of the token is looked at here; whether
    # the signature is right is proven by GET /auth/me in the tests above.
    claims = jwt.decode(pair["access_token"], options={"verify_signature": False})
    assert set(claims) == {"sub", "iat", "exp"}
    assert claims["sub"] == str(guest_user.id)
    assert claims["exp"] - claims["iat"] == security.access_token_ttl_seconds()
    # "iat" is a whole number of seconds: the request's timestamp, cut off.
    successor_created_at = row_of(db_session, pair["refresh_token"]).created_at
    assert claims["iat"] == int(successor_created_at.timestamp())


def test_a_chain_of_refreshes_stays_in_one_family(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-7: every successor is a row of the same family.
    r0 = first_token_of(guest_user)

    r1 = refresh_ok(client, r0)["refresh_token"]
    r2 = refresh_ok(client, r1)["refresh_token"]
    r3 = refresh_ok(client, r2)["refresh_token"]

    rows = token_rows(db_session, guest_user.id)
    assert len(rows) == 4
    # Inside a family a larger id is a later token: the rows are in the
    # order in which the tokens were handed out.
    stored = [row.token_hash for row in rows]
    rows_follow_the_chain = stored == [sha256_hex(raw) for raw in (r0, r1, r2, r3)]
    assert rows_follow_the_chain
    assert len({row.family_id for row in rows}) == 1
    assert all(row.used_at is not None for row in rows[:3])
    assert rows[3].used_at is None
    assert all(row.revoked_at is None for row in rows)


def test_every_sign_in_starts_a_new_family_and_a_refresh_stays_in_it(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule RT-4: guest creation, registration and login each insert exactly
    # one unused, unrevoked row in a NEW family; a refresh never starts one.
    assert registered_user.email is not None
    rows = token_rows(db_session, registered_user.id)
    assert len(rows) == 1
    assert rows[0].used_at is None
    assert rows[0].revoked_at is None
    family_of_the_registration = rows[0].family_id

    # The same account signs in on a second device.
    second_device = login_via_api(client, registered_user.email)
    assert second_device.status_code == 200, safe_body(second_device)
    rows = token_rows(db_session, registered_user.id)
    assert len(rows) == 2
    assert rows[1].used_at is None
    assert rows[1].revoked_at is None
    family_of_the_login = rows[1].family_id
    assert family_of_the_login != family_of_the_registration

    # A refresh on the first device adds one row to the FIRST family.
    refresh_ok(client, first_token_of(registered_user))
    rows = token_rows(db_session, registered_user.id)
    assert len(rows) == 3
    assert rows[2].family_id == family_of_the_registration

    # A guest gets a family of its own as well.
    guest_response = guest_via_api(client)
    assert guest_response.status_code == 201, safe_body(guest_response)
    guest = api_user_from_tokens(client, guest_response.json())
    guest_rows = token_rows(db_session, guest.id)
    assert len(guest_rows) == 1
    assert guest_rows[0].used_at is None
    assert guest_rows[0].revoked_at is None
    assert guest_rows[0].family_id not in {family_of_the_registration, family_of_the_login}


def test_refresh_does_not_read_the_authorization_header(
    client: TestClient, guest_user: ApiUser
) -> None:
    # Section 4.1: POST /auth/refresh has "Auth: none". The app calls it
    # exactly when its access token is no longer good, so a stale or broken
    # header must not get in the way.
    r0 = first_token_of(guest_user)
    stale_header = auth_headers(expired_access_token(guest_user.id))

    with_expired_token = client.post(REFRESH_URL, json={"refresh_token": r0}, headers=stale_header)

    assert with_expired_token.status_code == 200, safe_body(with_expired_token)
    r1 = with_expired_token.json()["refresh_token"]
    with_broken_header = client.post(
        REFRESH_URL, json={"refresh_token": r1}, headers={"Authorization": "Bearer not-a-jwt"}
    )
    assert with_broken_header.status_code == 200, safe_body(with_broken_header)


# ---------------------------------------------------------------------
# The lifetime: sliding expiry (RT-2) and the expiry rule (RT-11)
# ---------------------------------------------------------------------
def test_the_session_lives_on_while_it_is_renewed_and_ends_when_it_is_not(
    api_app: FastAPI, client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-2: expiry is sliding. Every successor gets a fresh lifetime and
    # there is no absolute cap; a token that is not renewed within its
    # lifetime is lost (the stated limit "60 days without opening the app").
    lifetime = timedelta(days=get_settings().refresh_token_expire_days)
    r0 = first_token_of(guest_user)
    row_r0 = row_of(db_session, r0)
    start = in_utc(row_r0.created_at)
    assert row_r0.expires_at == start + lifetime

    # Half a lifetime later the app is opened again.
    first_visit = start + lifetime / 2
    set_request_time(api_app, first_visit)
    r1 = refresh_ok(client, r0)["refresh_token"]
    row_r1 = row_of(db_session, r1)
    assert row_r1.created_at == first_visit
    assert row_r1.expires_at == first_visit + lifetime

    # A moment at which R0 would long be expired: the session is still
    # alive, because R1 carries its own, later expiry.
    second_visit = start + lifetime + lifetime / 4
    set_request_time(api_app, second_visit)
    r2 = refresh_ok(client, r1)["refresh_token"]
    row_r2 = row_of(db_session, r2)
    assert row_r2.expires_at == second_visit + lifetime

    # Then the app is not opened for more than a whole lifetime.
    set_request_time(api_app, in_utc(row_r2.expires_at) + timedelta(seconds=1))
    state_before = token_table_state(db_session)
    too_late = refresh_via_api(client, r2)

    assert_refused(too_late)
    assert token_table_state(db_session) == state_before


def test_a_token_is_refused_from_the_very_instant_it_expires(
    api_app: FastAPI, client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-11 / RT-6 (c): refused when expires_at <= now. The boundary
    # itself is "expired"; one microsecond earlier the token still works.
    r0 = first_token_of(guest_user)
    expires_at = in_utc(row_of(db_session, r0).expires_at)
    state_before = token_table_state(db_session)

    set_request_time(api_app, expires_at)
    at_the_boundary = refresh_via_api(client, r0)

    assert_refused(at_the_boundary)
    assert token_table_state(db_session) == state_before

    set_request_time(api_app, expires_at - timedelta(microseconds=1))
    just_before = refresh_via_api(client, r0)

    assert just_before.status_code == 200, safe_body(just_before)


def test_an_expired_refresh_token_is_refused_and_nothing_changes(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-11. Roadmap: "an expired refresh token is refused".
    r0 = first_token_of(guest_user)
    make_token_expired(db_session, r0)
    state_before = token_table_state(db_session)

    response = refresh_via_api(client, r0)

    assert_refused(response)
    rows = token_rows(db_session, guest_user.id)
    assert len(rows) == 1
    assert rows[0].used_at is None
    assert rows[0].revoked_at is None
    assert token_table_state(db_session) == state_before


def test_expiry_is_checked_before_the_revoked_rule(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-6: step (c) comes before step (d). R0 is used, revoked AND
    # expired; its successor R1 is alive. If the "revoked" rule ran first,
    # it would revoke the family and R1 with it.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    now = datetime.now(UTC)
    db_session.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == sha256_hex(r0))
        .values(
            created_at=now - timedelta(days=61),
            expires_at=now - timedelta(days=1),
            revoked_at=now - timedelta(days=2),
        )
    )
    db_session.commit()

    response = refresh_via_api(client, r0)

    assert_refused(response)
    assert row_of(db_session, r1).revoked_at is None
    # And R1 still works.
    refresh_ok(client, r1)


def test_expiry_is_checked_before_the_inactive_rule(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-6: step (c) comes before step (e); RT-11: "no change, whatever
    # else is true of it". An expired token of a deactivated account is
    # refused without revoking anything.
    r0 = first_token_of(guest_user)
    make_token_expired(db_session, r0)
    set_user_columns(db_session, guest_user.id, is_active=False)
    state_before = token_table_state(db_session)

    response = refresh_via_api(client, r0)

    assert_refused(response)
    assert token_table_state(db_session) == state_before


def test_expiry_is_checked_before_the_reuse_rule(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-6: step (c) comes before step (g). Replaying R0 after R1 was
    # used is reuse and would revoke the family, but R0 has expired, so the
    # request is refused with no change and the live token R2 keeps working.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    r2 = refresh_ok(client, r1)["refresh_token"]
    make_token_expired(db_session, r0)
    state_before = token_table_state(db_session)

    response = refresh_via_api(client, r0)

    assert_refused(response)
    assert token_table_state(db_session) == state_before
    refresh_ok(client, r2)


# ---------------------------------------------------------------------
# Refused before the service is reached, or without any change
# ---------------------------------------------------------------------
def test_an_unknown_token_is_refused_and_nothing_changes(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-6 (a): no row with this hash, so 401 and no change. The guest
    # is here only so that the table is not empty.
    never_issued = security.generate_refresh_token()
    state_before = token_table_state(db_session)

    response = refresh_via_api(client, never_issued)

    assert_refused(response)
    assert token_table_state(db_session) == state_before
    # The stranger's request did not disturb anyone's session.
    refresh_ok(client, first_token_of(guest_user))


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"refresh_token": "a" * 129}, id="129-characters"),
        pytest.param({"refresh_token": "has a space"}, id="a-space"),
        pytest.param({"refresh_token": "abc+def/ghi="}, id="plus-slash-equals"),
        pytest.param({"refresh_token": "abc.def"}, id="a-dot"),
        pytest.param({"refresh_token": "abc\n"}, id="a-line-break-at-the-end"),
        # chr(233) is an "e" with an accent: a letter, but not one of A-Z a-z.
        pytest.param({"refresh_token": "abc" + chr(233)}, id="a-non-ascii-letter"),
        pytest.param({"refresh_token": ""}, id="empty"),
        pytest.param({"refresh_token": 12345}, id="a-number"),
        pytest.param({"refresh_token": None}, id="null"),
        pytest.param({}, id="missing"),
        pytest.param({"refresh_token": "a" * 43, "extra": 1}, id="unknown-field"),
    ],
)
def test_a_malformed_refresh_body_is_a_422(client: TestClient, body: dict[str, Any]) -> None:
    # Rule RT-3 and section 3.7: at most 128 characters of A-Z a-z 0-9 _ -,
    # and no unknown field.
    response = client.post(REFRESH_URL, json=body)

    assert_error(response, 422, "validation_error")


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

    too_long = client.post(REFRESH_URL, json={"refresh_token": "a" * 129})
    odd_character = client.post(REFRESH_URL, json={"refresh_token": "has a space"})

    assert_error(too_long, 422, "validation_error")
    assert_error(odd_character, 422, "validation_error")
    assert calls == []

    # The counter does see a request that gets past the schema; without
    # this line the test would also pass if it watched the wrong function.
    assert_refused(refresh_via_api(client, security.generate_refresh_token()))
    assert len(calls) >= 1


def test_a_128_character_token_passes_the_schema_and_is_simply_unknown(
    client: TestClient,
) -> None:
    # Rule RT-3: the limit is "longer than 128". A value of exactly 128
    # allowed characters is looked up like any other and found unknown.
    response = refresh_via_api(client, "a" * 128)

    assert_refused(response)


# ---------------------------------------------------------------------
# Reuse detection (RT-8, RT-12) and the softening (RT-9, RT-10)
# ---------------------------------------------------------------------
def test_replay_after_the_successor_was_used_revokes_the_family(
    client: TestClient,
    session_factory: Callable[[], Session],
    guest_user: ApiUser,
) -> None:
    # Rules RT-8 (reuse detection) and RT-12 (commit before the 401).
    # Roadmap: "replaying an old token after its successor was used is
    # refused and a new database session sees every token of that login
    # revoked".
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    r2 = refresh_ok(client, r1)["refresh_token"]

    replay = refresh_via_api(client, r0)

    assert_refused(replay)
    # A NEW session sees the revocation: it was committed before the 401,
    # not rolled back together with the failed request.
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    # Three rows: the refused replay issued nothing.
    assert len(rows) == 3
    assert all(row.revoked_at is not None for row in rows)
    # One timestamp (RT-2): every row was revoked in the same instant.
    assert len({row.revoked_at for row in rows}) == 1
    # The newest token of the family is refused too, and so is the one in
    # the middle.
    assert_refused(refresh_via_api(client, r2))
    assert_refused(refresh_via_api(client, r1))


def test_replay_of_an_old_token_is_reuse_even_when_the_newest_token_is_unused(
    client: TestClient,
    session_factory: Callable[[], Session],
    guest_user: ApiUser,
) -> None:
    # Rule RT-6 (g), second case: reuse is "ANY later token of the family
    # was used". After R0, the rows R1 and R2 are used and R3 is not. A
    # check that looked only at the newest row would call this a retry.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    r2 = refresh_ok(client, r1)["refresh_token"]
    r3 = refresh_ok(client, r2)["refresh_token"]

    replay = refresh_via_api(client, r0)

    assert_refused(replay)
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    assert len(rows) == 4
    assert all(row.revoked_at is not None for row in rows)
    assert_refused(refresh_via_api(client, r3))


def test_reuse_detection_revokes_one_family_only(
    client: TestClient,
    session_factory: Callable[[], Session],
    registered_user: ApiUser,
) -> None:
    # Rule RT-8: "revokes every row of THAT family". The same account is
    # signed in on a second device (another family), which stays signed in.
    assert registered_user.email is not None
    second_device = login_via_api(client, registered_user.email)
    assert second_device.status_code == 200, safe_body(second_device)
    other_family_token = second_device.json()["refresh_token"]
    r0 = first_token_of(registered_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    refresh_ok(client, r1)

    replay = refresh_via_api(client, r0)

    assert_refused(replay)
    reader = session_factory()
    replayed_family = row_of(reader, r0).family_id
    rows = token_rows(reader, registered_user.id)
    assert len(rows) == 4
    for row in rows:
        if row.family_id == replayed_family:
            assert row.revoked_at is not None
        else:
            assert row.revoked_at is None
    # The other device goes on as if nothing had happened.
    refresh_ok(client, other_family_token)


def test_replay_of_the_latest_used_token_before_its_successor_was_used_succeeds(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-9 (the softening). Roadmap: "replaying the latest used token
    # before its successor was used succeeds (a lost response must not
    # destroy a guest account)".
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    r0_used_at = row_of(db_session, r0).used_at

    # The answer that carried R1 was lost on the way; the app tries R0 again.
    retry = refresh_via_api(client, r0)

    assert retry.status_code == 200, safe_body(retry)
    r1b = retry.json()["refresh_token"]
    r1b_is_a_new_value = r1b not in (r0, r1)
    assert r1b_is_a_new_value
    row_r0 = row_of(db_session, r0)
    row_r1 = row_of(db_session, r1)
    row_r1b = row_of(db_session, r1b)
    # R0 was not marked a second time.
    assert row_r0.used_at == r0_used_at
    # Both successors are unused rows of the same family.
    assert row_r1.family_id == row_r1b.family_id == row_r0.family_id
    assert row_r1.used_at is None
    assert row_r1b.used_at is None
    # Nothing was revoked.
    rows = token_rows(db_session, guest_user.id)
    assert len(rows) == 3
    assert all(row.revoked_at is None for row in rows)
    # The access token of the retry works, and it is the same guest.
    me = client.get(ME_URL, headers=auth_headers(retry.json()["access_token"]))
    assert me.status_code == 200, me.text
    assert me.json()["id"] == str(guest_user.id)


def test_the_retry_also_works_later_in_a_chain_and_only_for_the_latest_used_token(
    client: TestClient,
    db_session: Session,
    session_factory: Callable[[], Session],
    guest_user: ApiUser,
) -> None:
    # Rule RT-9: "the MOST RECENTLY used token is accepted again". After
    # R0 -> R1 -> R2 that token is R1, not R0.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    refresh_ok(client, r1)

    # R1 once more: accepted, a second successor is issued, nothing revoked.
    r2b = refresh_ok(client, r1)["refresh_token"]

    rows = token_rows(db_session, guest_user.id)
    assert len(rows) == 4
    assert all(row.revoked_at is None for row in rows)

    # R0 once more: a later token (R1) was used, so this is reuse.
    assert_refused(refresh_via_api(client, r0))
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    assert len(rows) == 4
    assert all(row.revoked_at is not None for row in rows)
    assert_refused(refresh_via_api(client, r2b))


def test_using_one_sibling_retires_the_other(
    client: TestClient,
    db_session: Session,
    session_factory: Callable[[], Session],
    guest_user: ApiUser,
) -> None:
    # Rule RT-10 (sibling retirement), then RT-8 through step (d): the
    # retired sibling is a revoked token, and presenting it revokes the family.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    r1b = refresh_ok(client, r0)["refresh_token"]

    # The app goes on with R1b. R1, which it never received, is retired.
    r2 = refresh_ok(client, r1b)["refresh_token"]

    row_r1 = row_of(db_session, r1)
    row_r1b = row_of(db_session, r1b)
    assert row_r1.revoked_at is not None
    assert row_r1.used_at is None
    # One timestamp (RT-2): the sibling was retired in the instant R1b was used.
    assert row_r1.revoked_at == row_r1b.used_at
    assert row_r1b.revoked_at is None
    assert row_of(db_session, r2).revoked_at is None
    # The used token R0 is not "an unused sibling": it stays unrevoked.
    assert row_of(db_session, r0).revoked_at is None

    # Someone presents the retired R1 after all: that is a revoked token,
    # and the whole family goes, the successor of R1b included.
    assert_refused(refresh_via_api(client, r1))
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    assert len(rows) == 4
    assert all(row.revoked_at is not None for row in rows)
    assert_refused(refresh_via_api(client, r2))


def test_a_used_token_whose_successors_no_longer_exist_is_refused_without_change(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-6 (g), first case: a used token with NO later row is refused
    # and nothing changes. Without this case "no later token was used" would
    # be true for the empty list and the stale token would be accepted.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    # The successor was deleted (as the start-up purge would after the
    # lifetime setting was lowered).
    db_session.execute(delete(RefreshToken).where(RefreshToken.token_hash == sha256_hex(r1)))
    db_session.commit()
    state_before = token_table_state(db_session)

    response = refresh_via_api(client, r0)

    assert_refused(response)
    assert token_table_state(db_session) == state_before
    rows = token_rows(db_session, guest_user.id)
    assert len(rows) == 1
    assert rows[0].revoked_at is None


def test_a_revoked_token_is_refused_and_the_family_stays_revoked(
    client: TestClient, session_factory: Callable[[], Session], guest_user: ApiUser
) -> None:
    # Rule RT-6 (d): a revoked token is refused (here: revoked by a logout).
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    assert_status(logout_via_api(client, r1), 204)

    response = refresh_via_api(client, r1)

    assert_refused(response)
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    assert len(rows) == 2
    assert all(row.revoked_at is not None for row in rows)
    # Nothing was issued by the refused request.
    assert rows[1].used_at is None


def test_a_retry_is_not_accepted_once_the_family_is_revoked(
    client: TestClient, session_factory: Callable[[], Session], guest_user: ApiUser
) -> None:
    # Rule RT-6: step (d) comes before step (g). R0 is the last used token
    # and its successor R1 was never used, which alone would be the retry
    # case. But the family was revoked (a logout), and a revoked family must
    # never hand out a new token again.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    assert_status(logout_via_api(client, r1), 204)

    response = refresh_via_api(client, r0)

    assert_refused(response)
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    # Still two rows: no successor was issued.
    assert len(rows) == 2
    assert all(row.revoked_at is not None for row in rows)


@pytest.mark.parametrize("presented", ["the-unused-successor", "the-last-used-token"])
def test_an_inactive_user_is_refused_and_the_family_is_revoked(
    client: TestClient,
    db_session: Session,
    session_factory: Callable[[], Session],
    guest_user: ApiUser,
    presented: str,
) -> None:
    # Rule RT-6 (e), and its place before (f) and (g): for a deactivated
    # account neither the normal rotation (the unused R1) nor the retry (the
    # used R0) is allowed. RT-12: the revocation is seen by a new session.
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]
    # Deactivated by hand: is_active is false but no token was revoked
    # (rule RT-16, last part: the family goes at the next refresh).
    set_user_columns(db_session, guest_user.id, is_active=False)
    assert all(row.revoked_at is None for row in token_rows(db_session, guest_user.id))

    response = refresh_via_api(client, r1 if presented == "the-unused-successor" else r0)

    assert_refused(response)
    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    assert len(rows) == 2
    assert all(row.revoked_at is not None for row in rows)
    assert rows[1].used_at is None


def test_every_refresh_failure_gives_the_same_answer(
    client: TestClient, db_session: Session
) -> None:
    # Rule RT-13: one error for every failure. The caller never learns which
    # case it was; the log does.
    # One guest per case, so the cases cannot influence each other.
    def new_guest_token() -> str:
        response = guest_via_api(client)
        assert response.status_code == 201, safe_body(response)
        return response.json()["refresh_token"]

    answers: dict[str, httpx.Response] = {}

    # unknown
    answers["unknown"] = refresh_via_api(client, security.generate_refresh_token())

    # expired
    expired = new_guest_token()
    make_token_expired(db_session, expired)
    answers["expired"] = refresh_via_api(client, expired)

    # revoked (after a logout)
    revoked = new_guest_token()
    assert_status(logout_via_api(client, revoked), 204)
    answers["revoked"] = refresh_via_api(client, revoked)

    # reuse (R0 after R1 was used)
    reuse_r0 = new_guest_token()
    reuse_r1 = refresh_ok(client, reuse_r0)["refresh_token"]
    refresh_ok(client, reuse_r1)
    answers["reuse"] = refresh_via_api(client, reuse_r0)

    # successors gone
    gone_r0 = new_guest_token()
    gone_r1 = refresh_ok(client, gone_r0)["refresh_token"]
    db_session.execute(delete(RefreshToken).where(RefreshToken.token_hash == sha256_hex(gone_r1)))
    db_session.commit()
    answers["successors_gone"] = refresh_via_api(client, gone_r0)

    # inactive user
    inactive = new_guest_token()
    inactive_user_id = row_of(db_session, inactive).user_id
    set_user_columns(db_session, inactive_user_id, is_active=False)
    answers["inactive"] = refresh_via_api(client, inactive)

    assert len(answers) == 6
    reference = answers["unknown"]
    for case, answer in answers.items():
        assert_refused(answer)
        # Every 401 of the API names the scheme the caller should use.
        assert answer.headers["www-authenticate"] == "Bearer", case
        # The whole body is the same, message included: nothing tells the
        # cases apart.
        assert answer.json() == reference.json(), case


# ---------------------------------------------------------------------
# Credential change (RT-14) and deactivation (RT-16)
# ---------------------------------------------------------------------
def test_a_guest_upgrade_retires_the_guests_refresh_tokens(
    client: TestClient,
    db_session: Session,
    session_factory: Callable[[], Session],
    guest_user: ApiUser,
) -> None:
    # Rules RT-14 and RT-16, seen from session renewal: the row got a
    # password, so every refresh token the guest held is revoked and a new
    # family is issued, all with the request's one timestamp (RT-2).
    r0 = first_token_of(guest_user)
    r1 = refresh_ok(client, r0)["refresh_token"]

    upgrade = register_via_api(client, headers=guest_user.headers)

    assert upgrade.status_code == 201, safe_body(upgrade)
    new_pair = upgrade.json()
    me = client.get(ME_URL, headers=auth_headers(new_pair["access_token"]))
    assert me.status_code == 200, me.text
    # The same users row, now registered.
    assert me.json()["id"] == str(guest_user.id)
    assert me.json()["is_guest"] is False

    reader = session_factory()
    rows = token_rows(reader, guest_user.id)
    assert len(rows) == 3
    old_r0, old_r1, new_row = rows
    assert old_r0.revoked_at is not None
    assert old_r1.revoked_at is not None
    assert new_row.revoked_at is None
    assert new_row.used_at is None
    assert new_row.family_id != old_r0.family_id
    assert old_r0.revoked_at == old_r1.revoked_at == new_row.created_at

    # The guest's old token is dead. Presenting it is "a revoked token", but
    # that revokes only ITS family: the upgraded account stays signed in.
    assert_refused(refresh_via_api(client, r1))
    refresh_ok(client, new_pair["refresh_token"])


def test_deactivate_user_revokes_every_session_in_one_commit(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule RT-16: setting is_active = false revokes ALL of the user's
    # refresh rows in the same transaction.
    assert registered_user.email is not None
    assert registered_user.refresh_token is not None
    # A second family: the same user signed in on another device.
    second_device = login_via_api(client, registered_user.email)
    assert second_device.status_code == 200, safe_body(second_device)
    set_user_columns(db_session, registered_user.id, updated_at=OLD)
    assert len({row.family_id for row in token_rows(db_session, registered_user.id)}) == 2
    now = datetime.now(UTC)

    # Called on db_session: the function commits, which db_session may do
    # and a read-only session from session_factory() may not.
    result = auth_service.deactivate_user(db_session, user_id=registered_user.id, now=now)

    assert result is True
    row = load_user(db_session, registered_user.id)
    assert row.is_active is False
    # "updated_at was written" can only be shown against an old value
    # (contract 9.3, rule 3).
    assert row.updated_at != OLD
    rows = token_rows(db_session, registered_user.id)
    assert len(rows) == 2
    # Every row of both families, all in the same instant.
    assert all(token.revoked_at == now for token in rows)

    # From now on nothing of this account works.
    bearer = client.get(ME_URL, headers=registered_user.headers)
    assert_error(bearer, 401, "account_inactive")
    assert_refused(refresh_via_api(client, registered_user.refresh_token))
    assert_refused(refresh_via_api(client, second_device.json()["refresh_token"]))
    assert_error(login_via_api(client, registered_user.email), 401, "account_inactive")


def test_deactivate_user_leaves_an_earlier_revocation_as_it_was(
    db_session: Session, guest_user: ApiUser
) -> None:
    # Rule (section 3.8, revoke_all_for_user: "... WHERE user_id = :u AND
    # revoked_at IS NULL"): revoked_at is written once. A token that was
    # revoked earlier keeps the time of THAT event, so the table still tells
    # when each session really ended; only the live tokens get today's time.
    r0 = first_token_of(guest_user)
    now = datetime.now(UTC)
    earlier = now - timedelta(days=1)
    # A second family of the same user that was revoked yesterday (as a
    # logout on another device would have done).
    old_row = make_refresh_token(
        db_session, user_id=guest_user.id, created_at=now - timedelta(days=2), revoked_at=earlier
    )
    old_row_id = old_row.id
    db_session.commit()

    result = auth_service.deactivate_user(db_session, user_id=guest_user.id, now=now)

    assert result is True
    rows = {row.id: row for row in token_rows(db_session, guest_user.id)}
    assert len(rows) == 2
    # The earlier revocation was not overwritten ...
    assert rows[old_row_id].revoked_at == earlier
    # ... and the token that was still alive was revoked in this instant.
    assert row_of(db_session, r0).revoked_at == now


def test_deactivate_user_returns_false_for_an_unknown_id(db_session: Session) -> None:
    # Rule RT-16 (section 3.9): False when no such user exists; nothing is
    # written.
    state_before = token_table_state(db_session)

    result = auth_service.deactivate_user(db_session, user_id=uuid.uuid4(), now=datetime.now(UTC))

    assert result is False
    assert token_table_state(db_session) == state_before
