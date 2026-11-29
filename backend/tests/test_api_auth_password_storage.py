"""Tests of how a password is stored: as an Argon2id hash in "users", and nowhere else.

The roadmap's expected output for Phase 3 is one sentence: "A registered user
appears in users with a hash, not a password." These tests take that
sentence apart (Phase 3 contract, sections 3.2, 4.1 and 6.3):

- the column users.password_hash holds an Argon2id hash made by pwdlib, with
  a random salt, and the password itself is in no column of any row;
- the hash is computed exactly once per registration, and not at all for a
  registration that is refused;
- the password is used exactly as typed: nothing is trimmed, lower-cased or
  normalised, and the allowed lengths 8 and 128 really work;
- a second registration of the same address can never replace the password,
  and a login never rewrites the hash;
- the password and the hash never come back: not in an answer, not in a log.

The hash is checked here with pwdlib and argon2 directly, not with the
application's own verify_password(), so a mistake in that function cannot
hide a mistake in the stored value.

Every registration and every login costs one Argon2id computation (about
0.1 s; that slowness is the point of the algorithm), so each test does as few
as it can.

How an "assert" is written in this file: a password hash is never compared
inside an "assert". The comparison is first turned into a plain True or
False, because pytest prints the values of a failing assert, and a hash does
not belong in a test report. The status of a token answer is checked with
assert_status(), which never prints the body.
"""

import logging
import uuid
from collections.abc import Callable
from typing import Any

import argon2
import pytest
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.models import RefreshToken, User
from tests.api_fixtures import (
    TEST_PASSWORD,
    ApiUser,
    api_url,
    api_user_from_tokens,
    assert_error,
    assert_status,
    auth_headers,
    login_via_api,
    register_via_api,
    unique_email,
)

pytestmark = pytest.mark.db

REGISTER_URL: str = api_url("/auth/register")

# A password that is certainly not TEST_PASSWORD; it protects nothing.
OTHER_PASSWORD: str = "another-test-only-Passw0rd"

# An Argon2 hasher of this test file's own, independent of the application.
INDEPENDENT_HASHER: PasswordHash = PasswordHash((Argon2Hasher(),))


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def unique_password() -> str:
    """Return a password no other test uses, so finding it somewhere is never chance."""
    return f"pw-{uuid.uuid4().hex}"


def stored_hash(session: Session, user_id: uuid.UUID) -> str | None:
    """Return users.password_hash of this user as it is stored now."""
    return session.execute(select(User.password_hash).where(User.id == user_id)).scalar_one()


def register_user(client: TestClient, *, password: str, email: str | None = None) -> ApiUser:
    """Register a new account with this password and return it as an ApiUser."""
    address = email if email is not None else unique_email()
    response = register_via_api(client, email=address, password=password)
    assert_status(response, 201)
    return api_user_from_tokens(client, response.json(), email=address, password=password)


def columns_holding(session: Session, user_id: uuid.UUID, secret: str) -> list[str]:
    """Return the names of the columns, in this user's rows, whose value contains the text.

    The users row and every refresh_tokens row of the user are searched. Only
    column NAMES are returned, so a failing assert shows where the text was
    found and not the text.
    """
    user_table = User.__table__
    token_table = RefreshToken.__table__
    rows = [
        *session.execute(select(user_table).where(user_table.c.id == user_id)).mappings(),
        *session.execute(select(token_table).where(token_table.c.user_id == user_id)).mappings(),
    ]
    found: list[str] = []
    for row in rows:
        for name, value in row.items():
            if secret in str(value):
                found.append(name)
    return found


class HashSpy:
    """Stands in for security.hash_password: does the real work and remembers each result."""

    def __init__(self, real_hash_password: Callable[[str], str]) -> None:
        self.real_hash_password = real_hash_password
        self.results: list[str] = []

    def __call__(self, password: str) -> str:
        result = self.real_hash_password(password)
        self.results.append(result)
        return result


# ---------------------------------------------------------------------
# What is in the column
# ---------------------------------------------------------------------
def test_the_stored_hash_is_argon2id_with_the_library_defaults(
    db_session: Session, registered_user: ApiUser
) -> None:
    # Rule S-10 and 3.2: "Argon2id through pwdlib, always", with the pwdlib
    # default parameters: time cost 3, memory 64 MiB (65536 KiB),
    # parallelism 4. The parameters are written inside the hash text itself,
    # which is what lets a later version verify an old hash.
    value = stored_hash(db_session, registered_user.id)
    assert value is not None

    is_argon2id = value.startswith("$argon2id$")
    assert is_argon2id, "users.password_hash does not start with $argon2id$"
    # The column is VARCHAR(255); a hash is about 97 characters.
    assert len(value) <= 255
    parameters = argon2.extract_parameters(value)
    assert parameters.type is argon2.Type.ID
    assert parameters.time_cost == 3
    assert parameters.memory_cost == 65536
    assert parameters.parallelism == 4


def test_the_stored_hash_verifies_the_password_and_no_other(
    db_session: Session, registered_user: ApiUser
) -> None:
    # Rule (roadmap, expected output): the stored value is the HASH OF THE
    # PASSWORD that was sent. Checked with pwdlib directly: the right
    # password verifies, another one does not.
    value = stored_hash(db_session, registered_user.id)
    assert value is not None

    right_password_matches = INDEPENDENT_HASHER.verify(TEST_PASSWORD, value)
    wrong_password_matches = INDEPENDENT_HASHER.verify(OTHER_PASSWORD, value)

    assert right_password_matches, "the stored hash does not verify the password that was sent"
    assert not wrong_password_matches, "the stored hash verifies a password that was not sent"


def test_the_password_is_in_no_column_of_any_row(client: TestClient, db_session: Session) -> None:
    # Rule S-10: "the plain password exists only in the request object and
    # is never stored". Every column of the users row and of the user's
    # refresh_tokens rows is searched, after a registration AND a login.
    password = unique_password()
    user = register_user(client, password=password)
    assert user.email is not None
    assert_status(login_via_api(client, user.email, password), 200)

    columns_with_the_password = columns_holding(db_session, user.id, password)
    assert columns_with_the_password == []
    # The helper really finds a text that IS stored: the e-mail address.
    columns_with_the_address = columns_holding(db_session, user.id, user.email)
    assert columns_with_the_address == ["email"]


def test_the_same_password_gives_two_different_hashes(
    client: TestClient, db_session: Session
) -> None:
    # Rule (3.2, hash_password): each hash has its own random salt. Two
    # accounts with the same password therefore cannot be recognised as such
    # by someone who reads the table.
    first = register_user(client, password=TEST_PASSWORD)
    second = register_user(client, password=TEST_PASSWORD)

    first_hash = stored_hash(db_session, first.id)
    second_hash = stored_hash(db_session, second.id)

    assert first_hash is not None
    assert second_hash is not None
    hashes_are_equal = first_hash == second_hash
    assert not hashes_are_equal, "two accounts with the same password share one hash"


def test_a_guest_has_no_hash_until_it_registers(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rules (4.1 guest, RT-14): a guest row has password_hash NULL. The
    # upgrade writes an Argon2id hash of the chosen password into THAT row.
    has_no_hash = stored_hash(db_session, guest_user.id) is None
    assert has_no_hash, "the guest row holds a password hash before it registered"

    response = register_via_api(client, email=unique_email(), headers=guest_user.headers)
    assert_status(response, 201)

    value = stored_hash(db_session, guest_user.id)
    assert value is not None
    is_argon2id = value.startswith("$argon2id$")
    password_matches = INDEPENDENT_HASHER.verify(TEST_PASSWORD, value)
    assert is_argon2id, "the upgraded guest's password_hash is not an Argon2id hash"
    assert password_matches, "the upgraded guest's hash does not verify the password that was sent"
    columns_with_the_password = columns_holding(db_session, guest_user.id, TEST_PASSWORD)
    assert columns_with_the_password == []


# ---------------------------------------------------------------------
# When the hash is computed
# ---------------------------------------------------------------------
def test_a_registration_hashes_the_password_exactly_once(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Rules S-10 and S-22: one Argon2id computation per registration (each
    # costs 64 MiB), made by security.hash_password, and its result is what
    # the row holds. The service calls the function through the module
    # (contract 3.9), which is why the spy sees the call.
    spy = HashSpy(security.hash_password)
    monkeypatch.setattr(security, "hash_password", spy)

    user = register_user(client, password=TEST_PASSWORD)
    monkeypatch.undo()

    assert len(spy.results) == 1
    row_holds_the_result = stored_hash(db_session, user.id) == spy.results[0]
    assert row_holds_the_result, "users.password_hash is not what hash_password() returned"


def test_a_guest_upgrade_hashes_the_password_exactly_once(
    client: TestClient, db_session: Session, guest_user: ApiUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Rule S-22, for the upgrade path: one computation, stored in the
    # guest's own row.
    spy = HashSpy(security.hash_password)
    monkeypatch.setattr(security, "hash_password", spy)

    response = register_via_api(client, email=unique_email(), headers=guest_user.headers)
    monkeypatch.undo()

    assert_status(response, 201)
    assert len(spy.results) == 1
    row_holds_the_result = stored_hash(db_session, guest_user.id) == spy.results[0]
    assert row_holds_the_result, "users.password_hash is not what hash_password() returned"


def test_a_refused_registration_computes_no_hash(
    client: TestClient,
    registered_user: ApiUser,
    guest_user: ApiUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rule (4.1, register steps 1 to 4): the checks that refuse a
    # registration all come BEFORE the password is hashed. A refused request
    # must not cost 64 MiB and a tenth of a second, and a password that was
    # refused is never turned into a hash at all.
    assert registered_user.email is not None
    spy = HashSpy(security.hash_password)
    monkeypatch.setattr(security, "hash_password", spy)

    too_short = client.post(REGISTER_URL, json={"email": unique_email(), "password": "a" * 7})
    assert_error(too_short, 422, "validation_error")
    assert len(spy.results) == 0, "a password refused by the schema was hashed"

    unusable_bearer = register_via_api(
        client, email=unique_email(), headers=auth_headers("not-a-jwt")
    )
    assert_error(unusable_bearer, 401, "invalid_token")
    assert len(spy.results) == 0, "a request with an unusable bearer token was hashed"

    already_registered = register_via_api(
        client, email=unique_email(), headers=registered_user.headers
    )
    assert_error(already_registered, 409, "already_registered")
    assert len(spy.results) == 0, "the request of an already registered user was hashed"

    taken_address = register_via_api(client, email=registered_user.email)
    assert_error(taken_address, 409, "email_already_registered")
    assert len(spy.results) == 0, "a request for a taken address was hashed"

    taken_address_as_guest = register_via_api(
        client, email=registered_user.email, headers=guest_user.headers
    )
    assert_error(taken_address_as_guest, 409, "email_already_registered")
    assert len(spy.results) == 0, "a guest's request for a taken address was hashed"


# ---------------------------------------------------------------------
# The hash is never replaced by accident
# ---------------------------------------------------------------------
def test_a_duplicate_registration_does_not_replace_the_password(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule S-4 and 4.1 step 3: a second registration of a taken address is
    # a 409 and writes NOTHING. If it overwrote the hash, anyone could take
    # over an account by "registering" its address with a password of their
    # own.
    assert registered_user.email is not None
    hash_before = stored_hash(db_session, registered_user.id)

    second = register_via_api(client, email=registered_user.email, password=OTHER_PASSWORD)

    assert_error(second, 409, "email_already_registered")
    hash_is_unchanged = stored_hash(db_session, registered_user.id) == hash_before
    assert hash_is_unchanged, "a refused registration changed the stored password hash"
    # The account still opens with its own password and not with the other one.
    assert_error(
        login_via_api(client, registered_user.email, OTHER_PASSWORD), 401, "invalid_credentials"
    )
    assert_status(login_via_api(client, registered_user.email, TEST_PASSWORD), 200)


def test_a_login_does_not_rewrite_the_hash(
    client: TestClient, db_session: Session, registered_user: ApiUser
) -> None:
    # Rule (4.1, login step 6): "no re-hash of the password happens on login
    # in Phase 3". A successful and a failed login both leave the column alone.
    assert registered_user.email is not None
    hash_before = stored_hash(db_session, registered_user.id)

    assert_status(login_via_api(client, registered_user.email), 200)
    assert_error(
        login_via_api(client, registered_user.email, OTHER_PASSWORD), 401, "invalid_credentials"
    )

    hash_is_unchanged = stored_hash(db_session, registered_user.id) == hash_before
    assert hash_is_unchanged, "a login changed the stored password hash"


def test_one_users_password_does_not_open_another_account(client: TestClient) -> None:
    # Rule S-1: a password is checked against the hash of THE account named
    # by the e-mail address, and against no other.
    first_password = unique_password()
    second_password = unique_password()
    first = register_user(client, password=first_password)
    second = register_user(client, password=second_password)
    assert first.email is not None
    assert second.email is not None

    crossed = login_via_api(client, first.email, second_password)
    straight = login_via_api(client, second.email, second_password)

    assert_error(crossed, 401, "invalid_credentials")
    assert_status(straight, 200)


# ---------------------------------------------------------------------
# The password is used exactly as typed
# ---------------------------------------------------------------------
# Spaces at both ends, capital letters and one letter outside ASCII
# ("a" with two dots, written as an escape so that this file stays ASCII).
AS_TYPED: str = "  P\u00e4ssw0rd Mixed Case  "

NOT_AS_TYPED = [
    pytest.param(AS_TYPED.strip(), id="without-the-outer-spaces"),
    pytest.param(AS_TYPED.lower(), id="in-lower-case"),
    # The same letter written as "a" followed by a combining mark: it looks
    # identical on screen and is a different sequence of characters.
    pytest.param(AS_TYPED.replace("\u00e4", "a\u0308"), id="with-the-letter-decomposed"),
    pytest.param(AS_TYPED.replace("\u00e4", "a"), id="with-the-plain-ascii-letter"),
]


def test_a_password_with_spaces_and_a_non_ascii_letter_works_as_typed(client: TestClient) -> None:
    # Rule S-8 and 3.7: "the password is taken exactly as typed: no
    # trimming, no Unicode normalisation". What was registered logs in.
    user = register_user(client, password=AS_TYPED)
    assert user.email is not None

    response = login_via_api(client, user.email, AS_TYPED)

    assert_status(response, 200)


@pytest.mark.parametrize("changed_password", NOT_AS_TYPED)
def test_a_password_that_differs_in_any_way_is_wrong(
    client: TestClient, changed_password: str
) -> None:
    # Rule S-8, from the other side: a password that was trimmed,
    # lower-cased or written with other characters is a different password.
    assert changed_password != AS_TYPED
    user = register_user(client, password=AS_TYPED)
    assert user.email is not None

    response = login_via_api(client, user.email, changed_password)

    assert_error(response, 401, "invalid_credentials")


@pytest.mark.parametrize("length", [8, 128])
def test_a_password_at_either_end_of_the_allowed_length_works(
    client: TestClient, length: int
) -> None:
    # Rule S-8: 8 to 128 characters, both limits included. (7 and 129 are
    # refused: see the invalid bodies of test_api_auth_register.py.) The
    # whole password counts: one character less at the end is wrong.
    password = ("Aa1-" * 32)[:length]
    assert len(password) == length
    user = register_user(client, password=password)
    assert user.email is not None

    right = login_via_api(client, user.email, password)
    one_character_short = login_via_api(client, user.email, password[:-1])

    assert_status(right, 200)
    assert_error(one_character_short, 401, "invalid_credentials")


def test_the_policy_is_8_to_128_characters() -> None:
    # Rule S-8: the policy is two constants in app/core/security.py, and
    # their values are 8 and 128.
    assert security.PASSWORD_MIN_LENGTH == 8
    assert security.PASSWORD_MAX_LENGTH == 128


# ---------------------------------------------------------------------
# The password and the hash never come back
# ---------------------------------------------------------------------
def answers_holding(answers: dict[str, Any], secret: str) -> list[str]:
    """Return the names of the answers whose body contains the text."""
    return [name for name, response in answers.items() if secret in response.text]


def test_no_answer_contains_the_password_or_a_hash(client: TestClient) -> None:
    # Rules S-10 and S-20: the password is never "echoed in an error or
    # returned", and password_hash is in no response schema. Every answer a
    # user can get around a registration and a login is searched.
    password = unique_password()
    email = unique_email()
    registered = register_via_api(client, email=email, password=password)
    assert_status(registered, 201)
    headers = auth_headers(registered.json()["access_token"])
    logged_in = login_via_api(client, email, password)
    assert_status(logged_in, 200)

    answers = {
        "register 201": registered,
        "login 200": logged_in,
        "auth/me": client.get(api_url("/auth/me"), headers=headers),
        "users/profile": client.get(api_url("/users/profile"), headers=headers),
        "register 409": register_via_api(client, email=email, password=password),
        "register 409 with a bearer": register_via_api(
            client, email=unique_email(), password=password, headers=headers
        ),
        "login 401": login_via_api(client, email, password + "x"),
        "register 422": client.post(
            REGISTER_URL, json={"email": email, "password": password, "unknown": password}
        ),
    }

    answers_with_the_password = answers_holding(answers, password)
    answers_with_a_hash = answers_holding(answers, "$argon2")
    answers_with_the_column_name = answers_holding(answers, "password_hash")
    assert answers_with_the_password == []
    assert answers_with_a_hash == []
    assert answers_with_the_column_name == []


def test_registration_and_login_log_neither_the_password_nor_a_hash(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule 6.5: "NEVER logged, at any level: a password, a password hash".
    # The log is captured from DEBUG upwards while an account is registered,
    # registered again (409), and logged in to with the right and a wrong
    # password.
    caplog.set_level(logging.DEBUG, logger="app")
    password = unique_password()
    wrong_password = unique_password()
    email = unique_email()

    assert_status(register_via_api(client, email=email, password=password), 201)
    assert_error(
        register_via_api(client, email=email, password=password), 409, "email_already_registered"
    )
    assert_status(login_via_api(client, email, password), 200)
    assert_error(login_via_api(client, email, wrong_password), 401, "invalid_credentials")

    log_text = caplog.text
    # The requests really were logged, so an empty log cannot pass this test.
    something_was_logged = "login" in log_text
    assert something_was_logged, "nothing about the login was captured from the logger 'app'"
    password_logged = password in log_text
    wrong_password_logged = wrong_password in log_text
    hash_logged = "$argon2" in log_text
    assert not password_logged, "the password was logged"
    assert not wrong_password_logged, "a refused password was logged"
    assert not hash_logged, "a password hash was logged"
