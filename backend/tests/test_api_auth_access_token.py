"""Tests of the access tokens the API must REFUSE, on the real endpoints.

An access token is a JSON Web Token (JWT): three parts separated by dots, a
header that names the signing algorithm, a payload with the claims, and a
signature. This API accepts exactly one kind (Phase 3 contract, sections 3.2,
3.4 and 6.4):

- signed with HS256 and the secret of the settings, and with nothing else;
- with the claims "sub" (the user's id) and "exp" (the expiry), not expired,
  and not issued in the future;
- sent as the header "Authorization: Bearer <token>";
- belonging to a users row that exists and is active. The row is read in
  every request, so a deactivated account is refused at once, and nothing a
  token claims about a role or a guest flag is ever used.

Every refusal is a 401 in the one error shape of the API, with one of four
codes: not_authenticated (no header), invalid_token, token_expired,
account_inactive.

How the tests are built: each refused token is made in the test with PyJWT and
is wrong in exactly ONE way (the signature is right and only "exp" is missing,
for example), so a test fails only when that one check is missing. One control
test shows that a token built by the same helper with nothing wrong IS
accepted. The users come from the fixture "make_access_user" (a row plus a
directly signed token), so no password is hashed and the tests are fast.

No test here waits for a token to expire: an expired token is built with
times in the past.

test_api_security.py checks the decoding function alone and test_api_deps.py
checks the dependencies on test-only routes. This file checks the same rules
where the app meets them: on GET /auth/me and the other protected endpoints.

How an "assert" is written in this file: a request is never made inside an
"assert", and a token is never compared inside one. When an assert fails,
pytest prints the values that took part in it (a request call is printed
with its headers), and a token does not belong in a test report. The status
of an answer is checked with assert_status() or assert_error().
"""

import base64
import json
import secrets
import time
import uuid
import warnings
from collections.abc import Callable
from typing import Any

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import User
from tests.api_fixtures import (
    ApiUser,
    api_url,
    assert_error,
    assert_status,
    auth_headers,
    expired_access_token,
    set_user_columns,
)

pytestmark = pytest.mark.db

ME_URL: str = api_url("/auth/me")

# Every GET endpoint of Phase 3 that needs a signed-in user (contract,
# section 4: "any user").
PROTECTED_GET_PATHS: list[str] = [
    "/auth/me",
    "/users/profile",
    "/users/preferences",
    "/users/notification-settings",
]

MakeAccessUser = Callable[..., ApiUser]
TokenBuilder = Callable[[uuid.UUID], str]


# ---------------------------------------------------------------------
# Building tokens in the test
# ---------------------------------------------------------------------
def real_secret() -> str:
    """Return the JWT secret of this test run (the one the API checks tokens with).

    It is read from the settings and is never printed or put into a message.
    """
    return get_settings().jwt_secret_key.get_secret_value()


def unix_now() -> int:
    """Return the current time as whole seconds, the form JWT claims use."""
    return int(time.time())


def good_claims(user_id: uuid.UUID, **changes: Any) -> dict[str, Any]:
    """Return the claims of a valid token for this user, with some replaced.

    A change with the value None REMOVES that claim.
    """
    now = unix_now()
    claims: dict[str, Any] = {"sub": str(user_id), "iat": now, "exp": now + 600}
    claims.update(changes)
    return {name: value for name, value in claims.items() if value is not None}


def sign(claims: dict[str, Any], *, key: str | None = None, algorithm: str = "HS256") -> str:
    """Sign a token with PyJWT directly; by default with the real secret and HS256."""
    with warnings.catch_warnings():
        # PyJWT warns when a key is short for the chosen algorithm (the secret
        # of a test run is short for HS512). That warning is not the subject
        # of these tests.
        warnings.simplefilter("ignore")
        return jwt.encode(claims, real_secret() if key is None else key, algorithm=algorithm)


def base64url(data: bytes) -> str:
    """Encode bytes the way the parts of a JWT are encoded (no "=" padding)."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def with_payload_of(token: str, claims: dict[str, Any]) -> str:
    """Return the token with its payload replaced and its signature left as it was.

    This is what someone does who holds one valid token and edits the user id
    in it by hand: the signature no longer belongs to the payload.
    """
    header, _old_payload, signature = token.split(".")
    payload = base64url(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    return f"{header}.{payload}.{signature}"


def with_unsigned_header(token: str) -> str:
    """Return the token with a header that says "alg: none" and its old signature."""
    _old_header, payload, signature = token.split(".")
    header = base64url(json.dumps({"alg": "none", "typ": "JWT"}, separators=(",", ":")).encode())
    return f"{header}.{payload}.{signature}"


def me_with_token(client: TestClient, token: str) -> Any:
    """Call GET /auth/me with this token as the bearer token."""
    return client.get(ME_URL, headers=auth_headers(token))


# ---------------------------------------------------------------------
# The control: the helper above can build a token that IS accepted
# ---------------------------------------------------------------------
def test_a_token_signed_here_with_nothing_wrong_is_accepted(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule: HS256 + the settings' secret + sub + exp is a valid token (3.2).
    # Without this control, every "refused" test below could pass simply
    # because the helper builds tokens the API never accepts.
    user = make_access_user()

    response = me_with_token(client, sign(good_claims(user.id)))

    assert_status(response, 200)
    returned_id = response.json()["id"]
    assert returned_id == str(user.id)


# ---------------------------------------------------------------------
# Expired
# ---------------------------------------------------------------------
def test_an_expired_token_is_401_token_expired(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule: a token whose "exp" has passed is refused with the code
    # token_expired, which tells the app "refresh and try again" (3.1, S-11).
    user = make_access_user()

    response = me_with_token(client, expired_access_token(user.id))

    assert_error(response, 401, "token_expired")
    # Every 401 names the kind of credentials the API expects.
    assert response.headers.get("www-authenticate") == "Bearer"


def test_a_token_that_expired_one_second_ago_is_refused(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule: no leeway (3.2). A token is not accepted "a little" after its exp.
    user = make_access_user()
    now = unix_now()
    token = sign(good_claims(user.id, iat=now - 60, exp=now - 1))

    response = me_with_token(client, token)

    assert_error(response, 401, "token_expired")


def test_an_expired_token_with_a_wrong_signature_is_invalid_not_expired(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule: the signature is checked before anything in the token is
    # believed. "Expired" is only ever said about a token WE signed (3.2:
    # ExpiredSignatureError -> token_expired, every other failure -> invalid_token).
    user = make_access_user()
    now = unix_now()
    other_key = secrets.token_urlsafe(48)
    token = sign(good_claims(user.id, iat=now - 7200, exp=now - 3600), key=other_key)

    response = me_with_token(client, token)

    assert_error(response, 401, "invalid_token")


def test_an_expired_token_of_an_inactive_user_is_token_expired(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule: the token is decoded first and the users row is loaded after it
    # (3.4, resolve_user). An expired token therefore never tells whether
    # its account is still active.
    user = make_access_user(is_active=False)

    response = me_with_token(client, expired_access_token(user.id))

    assert_error(response, 401, "token_expired")


# ---------------------------------------------------------------------
# Malformed, wrong signature, wrong algorithm, missing claims
# ---------------------------------------------------------------------
# Each entry builds, for the id of a real and active user, one token that is
# wrong in exactly one way. They are functions, so the token is made while its
# test runs and its times are fresh. The ids below are plain words: a token
# never appears in the name of a test.
REFUSED_TOKENS: list[Any] = [
    # --- not a JWT at all
    pytest.param(lambda user_id: "this-is-not-a-jwt", id="garbage"),
    pytest.param(lambda user_id: "a.b.c", id="three-parts-that-are-not-base64-json"),
    pytest.param(
        lambda user_id: sign(good_claims(user_id)).rsplit(".", 1)[0],
        id="signature-part-missing",
    ),
    pytest.param(
        lambda user_id: sign(good_claims(user_id)).rsplit(".", 1)[0] + ".",
        id="signature-part-empty",
    ),
    # --- wrong signature
    pytest.param(
        lambda user_id: sign(good_claims(user_id), key=secrets.token_urlsafe(48)),
        id="signed-with-another-key",
    ),
    pytest.param(
        lambda user_id: with_payload_of(sign(good_claims(uuid.uuid4())), good_claims(user_id)),
        id="payload-edited-after-signing",
    ),
    # --- wrong algorithm
    # "alg: none" means "not signed at all"; PyJWT builds such a token without a key.
    pytest.param(
        lambda user_id: jwt.encode(good_claims(user_id), None, algorithm="none"),
        id="alg-none",
    ),
    pytest.param(
        lambda user_id: with_unsigned_header(sign(good_claims(user_id))),
        id="alg-none-header-on-a-signed-token",
    ),
    pytest.param(
        lambda user_id: sign(good_claims(user_id), algorithm="HS384"),
        id="hs384-with-the-real-secret",
    ),
    pytest.param(
        lambda user_id: sign(good_claims(user_id), algorithm="HS512"),
        id="hs512-with-the-real-secret",
    ),
    # --- missing or unusable claims (signed correctly with the real secret)
    # Without "exp" a token would never expire.
    pytest.param(lambda user_id: sign(good_claims(user_id, exp=None)), id="no-exp"),
    pytest.param(lambda user_id: sign(good_claims(user_id, sub=None)), id="no-sub"),
    pytest.param(lambda user_id: sign(good_claims(user_id, sub="")), id="sub-empty"),
    pytest.param(lambda user_id: sign(good_claims(user_id, sub="not-a-uuid")), id="sub-not-a-uuid"),
    pytest.param(lambda user_id: sign(good_claims(user_id, sub=12345)), id="sub-a-number"),
    pytest.param(lambda user_id: sign(good_claims(user_id, exp="tomorrow")), id="exp-not-a-number"),
    # --- not valid yet
    pytest.param(
        lambda user_id: sign(
            good_claims(user_id, iat=unix_now() + 3600, exp=unix_now() + 7200),
        ),
        id="iat-one-hour-in-the-future",
    ),
    pytest.param(
        lambda user_id: sign(
            good_claims(user_id, nbf=unix_now() + 3600, exp=unix_now() + 7200),
        ),
        id="nbf-one-hour-in-the-future",
    ),
]


@pytest.mark.parametrize("build_token", REFUSED_TOKENS)
def test_a_token_that_is_not_ours_is_401_invalid_token(
    client: TestClient, make_access_user: MakeAccessUser, build_token: TokenBuilder
) -> None:
    # Rule (S-11): only an HS256 token signed with the settings' secret, with
    # "sub" and "exp", not issued in the future, is accepted. Everything else
    # is 401 invalid_token. The user exists and is active, so the only reason
    # for the refusal is the token itself.
    user = make_access_user()
    token = build_token(user.id)

    response = me_with_token(client, token)

    assert_error(response, 401, "invalid_token")
    assert response.headers.get("www-authenticate") == "Bearer"
    # The answer never repeats what was sent (S-18).
    token_was_echoed = token in response.text
    assert not token_was_echoed, "the refused token is repeated in the error body"


def test_a_refresh_token_is_not_an_access_token(client: TestClient, guest_user: ApiUser) -> None:
    # Rule: the two tokens are different things (3.2). A refresh token is a
    # random text, not a JWT, and proves nothing in an Authorization header.
    assert guest_user.refresh_token is not None

    response = me_with_token(client, guest_user.refresh_token)

    assert_error(response, 401, "invalid_token")


def test_an_access_token_is_not_a_refresh_token(client: TestClient, guest_user: ApiUser) -> None:
    # Rule RT-3: a refresh token may hold only A-Z a-z 0-9 _ and -. A JWT
    # contains dots, so it is refused by the schema (422) before anything is
    # hashed or looked up.
    response = client.post(
        api_url("/auth/refresh"), json={"refresh_token": guest_user.access_token}
    )

    assert_error(response, 422, "validation_error")
    token_was_echoed = guest_user.access_token in response.text
    assert not token_was_echoed, "the refused value is repeated in the error body"


# ---------------------------------------------------------------------
# The Authorization header
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "header_template",
    [
        pytest.param("Bearer ", id="bearer-with-an-empty-token"),
        pytest.param("Bearer", id="the-word-bearer-alone"),
        pytest.param("Basic {token}", id="basic-scheme"),
        pytest.param("Token {token}", id="unknown-scheme"),
        pytest.param("{token}", id="token-without-a-scheme"),
        pytest.param("Bearer{token}", id="no-space-after-bearer"),
        pytest.param("Bearer {token} {token}", id="two-tokens"),
    ],
)
def test_a_header_that_is_not_bearer_plus_token_is_401_invalid_token(
    client: TestClient, make_access_user: MakeAccessUser, header_template: str
) -> None:
    # Rule (3.4, get_bearer_token): a header that is present but is not
    # "Bearer <non-empty token>" is 401 invalid_token. It is never treated as
    # "no header", and a VALID token in the wrong place does not count either.
    user = make_access_user()
    header_value = header_template.replace("{token}", user.access_token)

    response = client.get(ME_URL, headers={"Authorization": header_value})

    assert_error(response, 401, "invalid_token")
    assert response.headers.get("www-authenticate") == "Bearer"


@pytest.mark.parametrize(
    "header_template",
    [
        pytest.param("bearer {token}", id="lower-case"),
        pytest.param("BEARER {token}", id="upper-case"),
        pytest.param("Bearer   {token}", id="several-spaces"),
    ],
)
def test_the_word_bearer_is_accepted_in_any_letter_case(
    client: TestClient, make_access_user: MakeAccessUser, header_template: str
) -> None:
    # Rule (3.4): the scheme is compared without letter case and the token
    # is stripped of surrounding spaces.
    user = make_access_user()
    header_value = header_template.replace("{token}", user.access_token)

    response = client.get(ME_URL, headers={"Authorization": header_value})

    assert_status(response, 200)
    returned_id = response.json()["id"]
    assert returned_id == str(user.id)


# ---------------------------------------------------------------------
# The users row decides: deactivated, deleted, never existed
# ---------------------------------------------------------------------
def test_a_deactivated_user_is_refused_on_the_very_next_request(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (3.4, exit checklist "read from the users row on every request"):
    # the SAME token, still correctly signed and not expired, stops working
    # as soon as users.is_active is false, and works again when it is true.
    user = make_access_user()
    assert_status(me_with_token(client, user.access_token), 200)

    set_user_columns(db_session, user.id, is_active=False)

    refused = me_with_token(client, user.access_token)
    assert_error(refused, 401, "account_inactive")
    assert refused.headers.get("www-authenticate") == "Bearer"

    set_user_columns(db_session, user.id, is_active=True)
    assert_status(me_with_token(client, user.access_token), 200)


def test_a_user_who_was_inactive_from_the_start_is_refused(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (3.1): a valid token of an inactive account is 401 account_inactive.
    user = make_access_user(is_active=False)

    assert_error(me_with_token(client, user.access_token), 401, "account_inactive")


def test_a_deactivated_guest_is_refused_too(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule: the same check for a guest made through POST /auth/guest.
    assert_status(me_with_token(client, guest_user.access_token), 200)

    set_user_columns(db_session, guest_user.id, is_active=False)

    assert_error(me_with_token(client, guest_user.access_token), 401, "account_inactive")


def test_a_token_whose_user_was_deleted_is_401_invalid_token(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (3.4): no users row for "sub" -> invalid_token. A deleted account
    # looks exactly like a bad token; the caller learns nothing more.
    user = make_access_user()
    assert_status(me_with_token(client, user.access_token), 200)

    db_session.execute(delete(User).where(User.id == user.id))
    db_session.commit()

    assert_error(me_with_token(client, user.access_token), 401, "invalid_token")


def test_a_token_for_a_user_id_that_never_existed_is_401_invalid_token(
    client: TestClient,
) -> None:
    # Rule (3.4): a correctly signed token is still nothing without its row.
    token = sign(good_claims(uuid.uuid4()))

    assert_error(me_with_token(client, token), 401, "invalid_token")


# ---------------------------------------------------------------------
# Claims about a role or a guest flag are ignored
# ---------------------------------------------------------------------
def test_a_role_claim_in_the_token_changes_nothing(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule S-12: the token carries sub, iat and exp only, and no code reads
    # any other claim. A correctly signed token that says "admin" over a row
    # that says "user" is answered from the row.
    user = make_access_user(role="user")
    token = sign(good_claims(user.id, role="admin", is_guest=False, email="boss@example.com"))

    response = me_with_token(client, token)

    assert_status(response, 200)
    body = response.json()
    assert body["role"] == "user"
    assert body["email"] == user.email


def test_a_guest_claim_in_the_token_changes_nothing(
    client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule S-12, from the other side: the row is a guest, the token says it
    # is a registered admin. The answer shows a guest.
    guest = make_access_user(guest=True)
    token = sign(good_claims(guest.id, role="admin", is_guest=False))

    response = me_with_token(client, token)

    assert_status(response, 200)
    body = response.json()
    assert body["is_guest"] is True
    assert body["role"] == "user"
    assert body["email"] is None


# ---------------------------------------------------------------------
# The same rules on every protected endpoint
# ---------------------------------------------------------------------
@pytest.mark.parametrize("path", PROTECTED_GET_PATHS)
def test_every_protected_endpoint_refuses_the_same_way(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser, path: str
) -> None:
    # Rule (section 4, "errors common to every endpoint marked any user"):
    # no header -> not_authenticated; a broken token -> invalid_token; an
    # expired token -> token_expired; an inactive account -> account_inactive.
    # One dependency serves them all, so no endpoint can forget a case.
    url = api_url(path)
    user = make_access_user()

    assert_status(client.get(url, headers=user.headers), 200)
    assert_error(client.get(url), 401, "not_authenticated")
    assert_error(client.get(url, headers=auth_headers("this-is-not-a-jwt")), 401, "invalid_token")
    assert_error(
        client.get(url, headers=auth_headers(expired_access_token(user.id))), 401, "token_expired"
    )

    set_user_columns(db_session, user.id, is_active=False)
    assert_error(client.get(url, headers=user.headers), 401, "account_inactive")
