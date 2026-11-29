"""Tests of app/api/deps.py: the bearer token, the current user, guests and roles.

The rule these tests care most about: WHO the user is comes from the token,
but WHAT the user may do comes from the users row, read again in every
request. Two tests show it from both sides:

- the ROW changes under one unchanged token (role user -> admin -> user), and
  the answer follows the row at once;
- the TOKEN claims a role over one unchanged row, and the claim changes
  nothing.

The users are made with the fixture "make_access_user": a row from the
Phase 2 factories plus a token signed directly, so no auth endpoint and no
password hashing is involved. Routes named /api/v1/_test/... exist only in
these tests; the fixture "extra_routes" adds them to the test's application.
"""

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import get_settings
from app.database.session import get_db
from app.models import User
from app.schemas.common import UserResponse
from tests.api_fixtures import (
    ApiUser,
    api_url,
    assert_error,
    assert_status,
    auth_headers,
    expired_access_token,
    set_user_columns,
)

# The "db" mark is on each test that needs PostgreSQL, not on the whole module:
# the tests without it use no database and must also run while PostgreSQL is
# stopped (conftest.py skips every test marked "db" in that case).

WHO_AM_I: str = "/api/v1/_test/who-am-i"
ADMIN_ONLY: str = "/api/v1/_test/admin-only"
STAFF_ONLY: str = "/api/v1/_test/staff-only"
REGISTERED_ONLY: str = "/api/v1/_test/registered-only"
OPTIONAL_USER: str = "/api/v1/_test/optional-user"
NOW_TWICE: str = "/api/v1/_test/now-twice"

MakeAccessUser = Callable[..., ApiUser]


@pytest.fixture
def extra_routes(api_app: FastAPI) -> None:
    """Add one small route per dependency to this test's application."""

    @api_app.get(WHO_AM_I)
    def who_am_i(user: deps.CurrentUser) -> UserResponse:
        return UserResponse.model_validate(user)

    @api_app.get(ADMIN_ONLY)
    def admin_only(user: Annotated[User, Depends(deps.require_roles("admin"))]) -> dict[str, str]:
        return {"role": user.role}

    @api_app.get(STAFF_ONLY)
    def staff_only(
        user: Annotated[User, Depends(deps.require_roles("field_surveyor", "admin"))],
    ) -> dict[str, str]:
        return {"role": user.role}

    @api_app.get(REGISTERED_ONLY)
    def registered_only(user: deps.RegisteredUser) -> dict[str, str]:
        return {"id": str(user.id)}

    @api_app.get(OPTIONAL_USER)
    def optional_user(user: deps.OptionalCurrentUser) -> dict[str, str | None]:
        return {"id": None if user is None else str(user.id)}

    @api_app.get(NOW_TWICE)
    def now_twice(first: deps.RequestTime, second: deps.RequestTime) -> dict[str, str]:
        return {"first": first.isoformat(), "second": second.isoformat()}


def token_signed_here(claims: dict[str, object], *, key: str | None = None) -> str:
    """Sign a token in the test with PyJWT; by default with the real secret of this run."""
    secret = get_settings().jwt_secret_key.get_secret_value() if key is None else key
    return jwt.encode(claims, secret, algorithm="HS256")


# ---------------------------------------------------------------------
# The Authorization header
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_no_header_is_401_not_authenticated(client: TestClient) -> None:
    response = client.get(WHO_AM_I)

    assert_error(response, 401, "not_authenticated")
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
@pytest.mark.parametrize(
    "header_value",
    [
        pytest.param("Bearer ", id="Bearer with an empty token"),
        pytest.param("Bearer", id="the word Bearer alone"),
        pytest.param("Basic abc", id="another scheme"),
        pytest.param("Bearer this-is-not-a-jwt", id="a malformed token"),
        pytest.param("Token abc.def.ghi", id="an unknown scheme"),
    ],
)
def test_an_unusable_header_is_401_invalid_token(client: TestClient, header_value: str) -> None:
    response = client.get(WHO_AM_I, headers={"Authorization": header_value})

    assert_error(response, 401, "invalid_token")
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_a_token_signed_with_another_key_is_401_invalid_token(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # A real user, a well-formed token for that user, but not our signature.
    user = make_access_user()
    now = int(time.time())
    forged = token_signed_here(
        {"sub": str(user.id), "iat": now, "exp": now + 600},
        key="another-key-that-is-not-the-secret-of-this-api-" + uuid.uuid4().hex,
    )

    response = client.get(WHO_AM_I, headers=auth_headers(forged))

    assert_error(response, 401, "invalid_token")


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_an_expired_token_is_401_token_expired(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    user = make_access_user()

    response = client.get(WHO_AM_I, headers=auth_headers(expired_access_token(user.id)))

    assert_error(response, 401, "token_expired")
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_a_valid_token_gives_the_user(client: TestClient, make_access_user: MakeAccessUser) -> None:
    user = make_access_user()

    response = client.get(WHO_AM_I, headers=user.headers)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(user.id)
    assert body["email"] == user.email
    assert body["is_guest"] is False
    assert body["role"] == "user"
    # What the API tells about a user never includes these.
    assert "password_hash" not in body
    assert "is_active" not in body
    assert "updated_at" not in body


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_bearer_in_lower_case_and_spaces_around_the_token_are_accepted(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    user = make_access_user()

    lower_case = client.get(WHO_AM_I, headers={"Authorization": f"bearer {user.access_token}"})
    upper_case = client.get(WHO_AM_I, headers={"Authorization": f"BEARER {user.access_token}"})
    spaces = client.get(WHO_AM_I, headers={"Authorization": f"Bearer   {user.access_token}  "})

    assert lower_case.status_code == 200
    assert upper_case.status_code == 200
    assert spaces.status_code == 200
    assert spaces.json()["id"] == str(user.id)


@pytest.mark.db
def test_the_real_me_endpoint_uses_the_same_rules(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # The cases above use a test-only route. This one checks the real
    # GET /auth/me once, so the two cannot drift apart unnoticed.
    user = make_access_user()

    assert_error(client.get(api_url("/auth/me")), 401, "not_authenticated")
    assert_error(
        client.get(api_url("/auth/me"), headers={"Authorization": "Bearer "}), 401, "invalid_token"
    )
    answer = client.get(api_url("/auth/me"), headers=user.headers)
    assert answer.status_code == 200
    assert answer.json()["id"] == str(user.id)


# ---------------------------------------------------------------------
# The users row decides, in every request
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_a_token_whose_user_was_deleted_is_401_invalid_token(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    user = make_access_user()
    assert_status(client.get(WHO_AM_I, headers=user.headers), 200)

    db_session.execute(delete(User).where(User.id == user.id))
    db_session.commit()

    # The token itself is still correctly signed and not expired.
    assert_error(client.get(WHO_AM_I, headers=user.headers), 401, "invalid_token")


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_a_token_for_a_user_id_that_never_existed_is_401_invalid_token(
    client: TestClient,
) -> None:
    now = int(time.time())
    token = token_signed_here({"sub": str(uuid.uuid4()), "iat": now, "exp": now + 600})

    assert_error(client.get(WHO_AM_I, headers=auth_headers(token)), 401, "invalid_token")


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_an_inactive_user_is_refused_on_the_very_next_request(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    user = make_access_user()
    assert_status(client.get(WHO_AM_I, headers=user.headers), 200)

    set_user_columns(db_session, user.id, is_active=False)

    response = client.get(WHO_AM_I, headers=user.headers)
    assert_error(response, 401, "account_inactive")
    assert response.headers["www-authenticate"] == "Bearer"

    # And back: the same token works again as soon as the row says so.
    set_user_columns(db_session, user.id, is_active=True)
    assert_status(client.get(WHO_AM_I, headers=user.headers), 200)


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_a_user_made_inactive_from_the_start_is_refused(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    user = make_access_user(is_active=False)

    assert_error(client.get(WHO_AM_I, headers=user.headers), 401, "account_inactive")


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_the_user_row_is_loaded_in_every_request(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    user = make_access_user(display_name="Before")
    before = client.get(WHO_AM_I, headers=user.headers)
    assert before.json()["display_name"] == "Before"

    set_user_columns(db_session, user.id, display_name="After")

    after = client.get(WHO_AM_I, headers=user.headers)
    assert after.json()["display_name"] == "After"


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_the_role_comes_from_the_row_not_from_the_token(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # ONE token for the whole test. Only the row changes.
    user = make_access_user(role="user")

    assert_error(client.get(ADMIN_ONLY, headers=user.headers), 403, "insufficient_role")

    set_user_columns(db_session, user.id, role="admin")
    promoted = client.get(ADMIN_ONLY, headers=user.headers)
    assert promoted.status_code == 200
    assert promoted.json() == {"role": "admin"}

    set_user_columns(db_session, user.id, role="user")
    assert_error(client.get(ADMIN_ONLY, headers=user.headers), 403, "insufficient_role")


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_role_and_guest_claims_in_a_token_are_ignored(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # ONE row for the whole test: a guest with the role "user". The token is
    # correctly signed with the real secret, but it claims to be an admin and
    # not a guest. Code that preferred a claim over the row would let it in.
    guest = make_access_user(guest=True)
    now = int(time.time())
    boastful_token = token_signed_here(
        {"sub": str(guest.id), "iat": now, "exp": now + 600, "role": "admin", "is_guest": False}
    )
    headers = auth_headers(boastful_token)

    assert_error(client.get(ADMIN_ONLY, headers=headers), 403, "insufficient_role")
    assert_error(client.get(REGISTERED_ONLY, headers=headers), 403, "guest_not_allowed")
    # The token is accepted as such; it simply says nothing but who the user is.
    who = client.get(WHO_AM_I, headers=headers)
    assert who.status_code == 200
    assert who.json()["is_guest"] is True
    assert who.json()["role"] == "user"


# ---------------------------------------------------------------------
# require_registered_user and require_roles
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_a_guest_is_refused_where_a_registered_account_is_required(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    guest = make_access_user(guest=True)

    assert_error(client.get(REGISTERED_ONLY, headers=guest.headers), 403, "guest_not_allowed")


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_a_registered_user_passes_where_a_registered_account_is_required(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    user = make_access_user()

    response = client.get(REGISTERED_ONLY, headers=user.headers)

    assert response.status_code == 200
    assert response.json() == {"id": str(user.id)}


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_protected_routes_need_a_token_first(client: TestClient) -> None:
    # Without a header the answer is 401, not 403: nobody is signed in.
    assert_error(client.get(REGISTERED_ONLY), 401, "not_authenticated")
    assert_error(client.get(ADMIN_ONLY), 401, "not_authenticated")


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
@pytest.mark.parametrize(
    ("role", "allowed"),
    [("user", False), ("field_surveyor", True), ("admin", True)],
)
def test_require_roles_accepts_any_of_the_listed_roles(
    client: TestClient, make_access_user: MakeAccessUser, role: str, allowed: bool
) -> None:
    user = make_access_user(role=role)

    response = client.get(STAFF_ONLY, headers=user.headers)

    if allowed:
        assert response.status_code == 200
        assert response.json() == {"role": role}
    else:
        assert_error(response, 403, "insufficient_role")


def test_require_roles_refuses_an_empty_list_when_it_is_defined() -> None:
    with pytest.raises(ValueError):
        deps.require_roles()


def test_require_roles_refuses_an_unknown_role_when_it_is_defined() -> None:
    # A typing mistake in a role name is found when the route is defined, not
    # by a user who is wrongly let in or locked out.
    with pytest.raises(ValueError):
        deps.require_roles("superuser")
    with pytest.raises(ValueError):
        deps.require_roles("admin", "Admin")


# ---------------------------------------------------------------------
# get_optional_current_user
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_optional_user_is_none_without_a_header(client: TestClient) -> None:
    response = client.get(OPTIONAL_USER)

    assert response.status_code == 200
    assert response.json() == {"id": None}


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_optional_user_is_the_user_with_a_valid_token(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    user = make_access_user()

    response = client.get(OPTIONAL_USER, headers=user.headers)

    assert response.status_code == 200
    assert response.json() == {"id": str(user.id)}


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_optional_user_is_never_none_for_an_unusable_header(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # "Optional" means "the header may be missing", not "a bad header is fine".
    user = make_access_user()
    inactive = make_access_user(is_active=False)

    empty = client.get(OPTIONAL_USER, headers={"Authorization": "Bearer "})
    expired = client.get(OPTIONAL_USER, headers=auth_headers(expired_access_token(user.id)))
    switched_off = client.get(OPTIONAL_USER, headers=inactive.headers)

    assert_error(empty, 401, "invalid_token")
    assert_error(expired, 401, "token_expired")
    assert_error(switched_off, 401, "account_inactive")


# ---------------------------------------------------------------------
# get_now and get_db
# ---------------------------------------------------------------------
def test_get_now_returns_an_aware_utc_datetime() -> None:
    now = deps.get_now()

    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)
    assert abs(datetime.now(UTC) - now) < timedelta(seconds=5)


@pytest.mark.db
@pytest.mark.usefixtures("extra_routes")
def test_one_request_sees_one_timestamp(client: TestClient) -> None:
    first_request = client.get(NOW_TWICE).json()
    second_request = client.get(NOW_TWICE).json()

    # Inside one request both values are the same moment...
    assert first_request["first"] == first_request["second"]
    assert second_request["first"] == second_request["second"]
    # ...and it is a real clock: a later request does not see an earlier time.
    assert datetime.fromisoformat(second_request["first"]) >= datetime.fromisoformat(
        first_request["first"]
    )


def test_deps_re_exports_the_get_db_of_the_session_module() -> None:
    # The same function object: the test override of get_db is keyed on it,
    # so a copy or a wrapper here would escape the override.
    assert deps.get_db is get_db
