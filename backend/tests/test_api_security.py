"""Tests of app/core/security.py: passwords, access tokens, refresh-token values, e-mail.

None of these tests needs the database, so they also run while Docker is
stopped.

Each Argon2id computation takes about a tenth of a second (that slowness is
the point of the algorithm), so the tests here hash as little as they can.

The tokens that must be REFUSED are built in the test itself with PyJWT and
the real secret of this run: a token that is wrong in exactly one way (no
"exp", another algorithm, a "sub" that is no UUID) shows that this one thing
is really checked.
"""

import hashlib
import logging
import re
import secrets
import threading
import time
import uuid
import warnings
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import argon2
import jwt
import pytest

from app.core import security
from app.core.config import PLACEHOLDER_MARKER, Settings, get_settings
from app.core.errors import AccessTokenExpiredError, InvalidAccessTokenError
from tests.factories import FAKE_PASSWORD_HASH

# A password for these tests only; it protects nothing.
PASSWORD: str = "correct horse battery staple"


def real_secret() -> str:
    """Return the JWT secret of this test run (the same one the code under test uses)."""
    return get_settings().jwt_secret_key.get_secret_value()


def sign(claims: dict[str, Any], *, key: str | None = None, algorithm: str = "HS256") -> str:
    """Sign a token with PyJWT directly; by default with the real secret and HS256."""
    with warnings.catch_warnings():
        # PyJWT warns when a key is short for the chosen algorithm (the secret
        # of a test run may be short for HS512). The warning is not what these
        # tests are about.
        warnings.simplefilter("ignore")
        return jwt.encode(claims, real_secret() if key is None else key, algorithm=algorithm)


def unix_now() -> int:
    """Return the current time as whole seconds, the form JWT claims use."""
    return int(time.time())


# ---------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------
def test_hash_password_returns_an_argon2id_hash_and_never_the_password() -> None:
    first = security.hash_password(PASSWORD)
    second = security.hash_password(PASSWORD)

    assert first.startswith("$argon2id$")
    # A new random salt each time: the same password gives two different hashes.
    assert first != second
    assert first != PASSWORD
    assert PASSWORD not in first
    # users.password_hash is VARCHAR(255).
    assert len(first) <= 255


def test_verify_password_accepts_the_right_password_only() -> None:
    password_hash = security.hash_password(PASSWORD)

    assert security.verify_password(PASSWORD, password_hash) is True
    assert security.verify_password(PASSWORD + "x", password_hash) is False


def test_verify_password_is_false_when_there_is_no_hash() -> None:
    # None stands for "no such account". A real verification against the dummy
    # hash still runs, and the answer is always False.
    assert security.verify_password(PASSWORD, None) is False


def test_no_hash_still_costs_one_real_argon2id_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rule (contract 3.2 and S-3): with password_hash None a REAL Argon2id
    # verification still runs, against a dummy hash that costs what a stored
    # hash costs. Otherwise a login for an unknown e-mail would answer faster
    # than one with a wrong password, and the response time would tell which
    # addresses have an account.
    # The hasher is wrapped, not replaced: the wrapper notes what it is asked
    # to verify and lets the real hasher do the work.
    real_hasher = security._password_hasher
    verified_against: list[str] = []

    class NotingHasher:
        def hash(self, password: str) -> str:
            return real_hasher.hash(password)

        def verify(self, password: str, password_hash: str) -> bool:
            verified_against.append(password_hash)
            return real_hasher.verify(password, password_hash)

    monkeypatch.setattr(security, "_password_hasher", NotingHasher())

    result = security.verify_password(PASSWORD, None)

    assert result is False
    # Exactly one verification was computed, and against an Argon2id hash ...
    assert len(verified_against) == 1
    dummy_is_an_argon2id_hash = verified_against[0].startswith("$argon2id$")
    assert dummy_is_an_argon2id_hash
    # ... made with the same parameters (time cost, memory, parallelism) as
    # the hash of a real password, so both verifications do the same work.
    dummy_parameters = argon2.extract_parameters(verified_against[0])
    stored_parameters = argon2.extract_parameters(security.hash_password(PASSWORD))
    assert dummy_parameters == stored_parameters


def test_verify_password_is_false_for_a_stored_text_that_is_not_a_hash() -> None:
    # The Phase 2 factory make_user() stores this text. It must mean "wrong
    # password", never an exception (which would become a 500).
    assert security.verify_password(PASSWORD, FAKE_PASSWORD_HASH) is False


def test_the_hasher_knows_argon2_only() -> None:
    # A bcrypt-looking text is not recognised at all: no second algorithm exists.
    bcrypt_like = "$2b$12$" + "a" * 53
    assert security.verify_password(PASSWORD, bcrypt_like) is False


# ---------------------------------------------------------------------
# The bound on parallel Argon2id computations
# ---------------------------------------------------------------------
def test_a_hashing_slot_is_given_back_after_an_unknown_hash() -> None:
    assert security.MAX_PARALLEL_HASHES == 2

    results: list[bool] = []

    def three_calls() -> None:
        for _ in range(3):
            results.append(security.verify_password("x", FAKE_PASSWORD_HASH))

    # Run in a thread, so that a slot that was not given back makes this test
    # FAIL after the timeout instead of hanging the whole run: with two slots,
    # the third call would wait for ever.
    worker = threading.Thread(target=three_calls, daemon=True)
    worker.start()
    worker.join(timeout=30)

    assert not worker.is_alive()
    assert results == [False, False, False]


def test_the_dummy_hash_is_fetched_before_a_hashing_slot_is_taken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Rule (contract 3.2, S-22): a hashing slot is never asked for while one
    # is already held. verify_password(..., None) needs the dummy hash, and
    # computing it for the first time takes a slot itself; if the caller
    # already held a slot at that moment, two such callers on a fresh process
    # would hold both slots and wait for a third for ever.
    # With ONE slot the mistake is certain instead of a matter of timing: a
    # call that takes the slot first and fetches the dummy hash afterwards
    # blocks on itself. (The eight-thread test below cannot show this: there
    # the two slots are almost never both taken in the same microsecond.)
    monkeypatch.setattr(security, "_hash_slots", threading.BoundedSemaphore(1))
    # No dummy hash yet, as on a fresh process ...
    monkeypatch.setattr(security, "_dummy_hash", None)
    # ... and a lock of its own, so that a failing run cannot leave the real
    # lock held by the stuck thread and hang the tests after it.
    monkeypatch.setattr(security, "_dummy_hash_lock", threading.Lock())
    results: list[bool] = []

    worker = threading.Thread(
        target=lambda: results.append(security.verify_password("x", None)), daemon=True
    )
    worker.start()
    worker.join(timeout=30)

    assert not worker.is_alive(), "verify_password is waiting for a slot it holds itself"
    assert results == [False]


def test_parallel_hashing_and_dummy_verification_do_not_deadlock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Started without a dummy hash, so the first-use path (compute the dummy
    # hash while other threads are hashing) is really taken here.
    monkeypatch.setattr(security, "_dummy_hash", None)

    def work() -> None:
        security.verify_password("x", None)
        security.hash_password("x")

    threads = [threading.Thread(target=work, daemon=True) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not any(thread.is_alive() for thread in threads)


def test_at_most_two_hash_computations_run_at_the_same_moment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The real hasher is replaced by one that only counts how many calls are
    # inside it at once. Eight threads call in; the highest count seen must not
    # be above the limit.
    counter_lock = threading.Lock()
    running = 0
    highest = 0

    class CountingHasher:
        def _enter(self) -> None:
            nonlocal running, highest
            with counter_lock:
                running += 1
                highest = max(highest, running)
            # Long enough for the other threads to arrive while this one is inside.
            time.sleep(0.05)
            with counter_lock:
                running -= 1

        def hash(self, password: str) -> str:
            self._enter()
            return "counted"

        def verify(self, password: str, password_hash: str) -> bool:
            self._enter()
            return False

    monkeypatch.setattr(security, "_password_hasher", CountingHasher())
    # A ready dummy hash, so that the stand-in's text "counted" is not kept as
    # the process-wide dummy hash after this test.
    monkeypatch.setattr(security, "_dummy_hash", "already-there")

    def work() -> None:
        security.hash_password("x")
        security.verify_password("x", "some-hash")
        security.verify_password("x", None)

    threads = [threading.Thread(target=work, daemon=True) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not any(thread.is_alive() for thread in threads)
    assert 1 <= highest <= security.MAX_PARALLEL_HASHES


# ---------------------------------------------------------------------
# Access tokens
# ---------------------------------------------------------------------
def test_access_token_is_hs256_with_exactly_the_claims_sub_iat_exp() -> None:
    user_id = uuid.uuid4()
    now = datetime.now(UTC)

    token = security.create_access_token(user_id, now=now)

    assert security.ACCESS_TOKEN_ALGORITHM == "HS256"
    assert jwt.get_unverified_header(token)["alg"] == "HS256"
    # Decoded here with PyJWT itself and the settings' secret.
    claims = jwt.decode(token, real_secret(), algorithms=["HS256"])
    assert set(claims) == {"sub", "iat", "exp"}
    assert claims["sub"] == str(user_id)
    assert claims["iat"] == int(now.timestamp())
    assert claims["exp"] - claims["iat"] == security.access_token_ttl_seconds()


def test_access_token_ttl_is_the_setting_in_seconds() -> None:
    settings = get_settings()

    assert security.access_token_ttl_seconds() == settings.access_token_expire_minutes * 60
    custom = Settings(_env_file=None, access_token_expire_minutes=7)
    assert security.access_token_ttl_seconds(custom) == 7 * 60


def test_access_token_cannot_be_checked_with_another_secret() -> None:
    token = security.create_access_token(uuid.uuid4(), now=datetime.now(UTC))
    other_secret = secrets.token_urlsafe(48)

    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(token, other_secret, algorithms=["HS256"])


def test_decode_access_token_returns_the_user_id() -> None:
    user_id = uuid.uuid4()
    token = security.create_access_token(user_id, now=datetime.now(UTC))

    decoded = security.decode_access_token(token)

    assert decoded == user_id
    assert isinstance(decoded, uuid.UUID)


def test_decode_access_token_refuses_an_expired_token() -> None:
    # Built with a "now" that lies one hour further back than a token lives.
    # The age follows the setting, so the test also holds when the owner's
    # .env gives access tokens a longer life than the default 30 minutes.
    age = timedelta(seconds=security.access_token_ttl_seconds() + 3600)
    token = security.create_access_token(uuid.uuid4(), now=datetime.now(UTC) - age)

    with pytest.raises(AccessTokenExpiredError):
        security.decode_access_token(token)


def test_a_token_at_the_end_of_its_life_is_expired_not_invalid() -> None:
    # "exp" one second in the past: there is no leeway.
    now = unix_now()
    token = sign({"sub": str(uuid.uuid4()), "iat": now - 60, "exp": now - 1})

    with pytest.raises(AccessTokenExpiredError):
        security.decode_access_token(token)


def claims_with(**changes: Any) -> dict[str, Any]:
    """Return good claims (sub, iat, exp) with some replaced; a value of None removes the claim."""
    now = unix_now()
    claims: dict[str, Any] = {"sub": str(uuid.uuid4()), "iat": now, "exp": now + 600}
    claims.update(changes)
    return {name: value for name, value in claims.items() if value is not None}


# Each entry builds one token that is wrong in exactly one way. They are
# functions, so the token is made when its test runs and its times are fresh.
# Except where the entry says otherwise the token is signed with the REAL
# secret and HS256, so its signature is right and only the named thing is wrong.
REFUSED_TOKENS: list[Any] = [
    pytest.param(lambda: "this-is-not-a-jwt", id="garbage"),
    pytest.param(lambda: "", id="empty text"),
    pytest.param(lambda: "a.b.c", id="three parts that are not base64 JSON"),
    pytest.param(
        lambda: sign(claims_with(), key=secrets.token_urlsafe(48)),
        id="signed with another key",
    ),
    # "alg: none" means "not signed at all"; PyJWT builds such a token without a key.
    pytest.param(lambda: jwt.encode(claims_with(), None, algorithm="none"), id="alg none"),
    pytest.param(lambda: sign(claims_with(), algorithm="HS512"), id="HS512 with the real secret"),
    pytest.param(lambda: sign(claims_with(sub=None)), id="no sub"),
    pytest.param(lambda: sign(claims_with(sub="not-a-uuid")), id="sub is no UUID"),
    pytest.param(lambda: sign(claims_with(sub="")), id="sub is empty"),
    # Without "exp" a token would never expire. Dropping "exp" from the list
    # of required claims would pass every other test in this file.
    pytest.param(lambda: sign(claims_with(exp=None)), id="no exp"),
    pytest.param(
        lambda: sign(claims_with(iat=unix_now() + 3600, exp=unix_now() + 7200)),
        id="iat one hour in the future",
    ),
    pytest.param(
        lambda: sign(claims_with(nbf=unix_now() + 3600, exp=unix_now() + 7200)),
        id="nbf one hour in the future",
    ),
]


@pytest.mark.parametrize("build_token", REFUSED_TOKENS)
def test_decode_access_token_refuses_a_token_that_is_not_ours(
    build_token: Callable[[], str],
) -> None:
    token = build_token()

    with pytest.raises(InvalidAccessTokenError):
        security.decode_access_token(token)


def test_extra_claims_in_a_token_are_ignored() -> None:
    # Correctly signed, but it claims a role and a guest flag. The function
    # returns the user id and nothing else, so no code can read those claims.
    user_id = uuid.uuid4()
    now = unix_now()
    token = sign(
        {"sub": str(user_id), "iat": now, "exp": now + 600, "role": "admin", "is_guest": False}
    )

    decoded = security.decode_access_token(token)

    assert decoded == user_id
    assert type(decoded) is uuid.UUID


# ---------------------------------------------------------------------
# Refresh tokens
# ---------------------------------------------------------------------
def test_generate_refresh_token_gives_43_url_safe_characters() -> None:
    first = security.generate_refresh_token()
    second = security.generate_refresh_token()

    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", first) is not None
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", second) is not None
    assert first != second
    assert len(first) <= security.REFRESH_TOKEN_MAX_LENGTH


def test_hash_refresh_token_is_the_sha256_hex_digest() -> None:
    raw = security.generate_refresh_token()

    digest = security.hash_refresh_token(raw)

    assert re.fullmatch(r"[0-9a-f]{64}", digest) is not None
    assert digest == hashlib.sha256(raw.encode("ascii")).hexdigest()
    # The same input always gives the same digest: that is how a presented
    # token is found again in the table.
    assert security.hash_refresh_token(raw) == digest
    assert digest != raw


def test_refresh_token_expires_after_the_configured_number_of_days() -> None:
    now = datetime(2026, 11, 14, 8, 0, tzinfo=UTC)
    days = get_settings().refresh_token_expire_days

    assert security.refresh_token_expires_at(now) == now + timedelta(days=days)
    custom = Settings(_env_file=None, refresh_token_expire_days=3)
    assert security.refresh_token_expires_at(now, custom) == now + timedelta(days=3)


# ---------------------------------------------------------------------
# E-mail
# ---------------------------------------------------------------------
# A valid address of exactly 254 characters: 64 before the "@", then domain
# labels of at most 63 characters each.
LONGEST_VALID_EMAIL: str = "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "." + "d" * 57 + ".com"


def test_normalize_email_strips_and_lower_cases() -> None:
    assert security.normalize_email("  User1@Example.COM ") == "user1@example.com"


@pytest.mark.parametrize(
    "address",
    ["user1@example.com", "a.b+c@sub.example.my", "o'neil_99@mail-server.example.org"],
)
def test_normalize_email_accepts_an_ordinary_address(address: str) -> None:
    assert security.normalize_email(address) == address


def test_normalize_email_accepts_254_characters_and_refuses_255() -> None:
    assert len(LONGEST_VALID_EMAIL) == security.EMAIL_MAX_LENGTH == 254
    assert security.normalize_email(LONGEST_VALID_EMAIL) == LONGEST_VALID_EMAIL

    one_too_long = LONGEST_VALID_EMAIL.replace("d" * 57, "d" * 58)
    assert len(one_too_long) == 255
    with pytest.raises(ValueError):
        security.normalize_email(one_too_long)


@pytest.mark.parametrize(
    "address",
    [
        pytest.param("userexample.com", id="no @"),
        pytest.param("user@one@example.com", id="two @"),
        pytest.param("us er@example.com", id="a space inside"),
        pytest.param("user@localhost", id="no dot in the domain"),
        pytest.param("us\u00e9r@example.com", id="a non-ASCII letter"),
        pytest.param("user@ex\u00e4mple.com", id="a non-ASCII letter in the domain"),
        pytest.param("a" * 65 + "@example.com", id="65 characters before the @"),
        pytest.param("user@-example.com", id="a label that starts with a hyphen"),
        pytest.param("user@example..com", id="an empty label"),
        pytest.param("@example.com", id="nothing before the @"),
        pytest.param("user\x00@example.com", id="a NUL character"),
        pytest.param("", id="empty text"),
    ],
)
def test_normalize_email_refuses_what_is_not_an_address(address: str) -> None:
    with pytest.raises(ValueError) as caught:
        security.normalize_email(address)

    # The message is fixed text. It must not repeat the refused value, because
    # it ends up in the 422 answer.
    assert str(caught.value) == "not a valid e-mail address"


# ---------------------------------------------------------------------
# The start-up check of the JWT settings
# ---------------------------------------------------------------------
def test_validate_security_settings_accepts_the_default_settings() -> None:
    # No exception means "accepted"; the function returns nothing.
    security.validate_security_settings(Settings(_env_file=None))
    # The settings of this test run (APP_ENV=test) never stop the start either.
    security.validate_security_settings(get_settings())


@pytest.mark.parametrize("algorithm", ["none", "HS512", "RS256", "hs256"])
def test_validate_security_settings_refuses_another_algorithm(algorithm: str) -> None:
    settings = Settings(_env_file=None, jwt_algorithm=algorithm)

    with pytest.raises(RuntimeError) as caught:
        security.validate_security_settings(settings)

    assert "JWT_ALGORITHM" in str(caught.value)


def test_a_short_secret_stops_the_api_in_production() -> None:
    # A throw-away text, one byte too short. It is never used to sign anything.
    short_secret = "k" * (security.JWT_SECRET_MIN_BYTES - 1)
    settings = Settings(_env_file=None, app_env="production", jwt_secret_key=short_secret)

    with pytest.raises(RuntimeError) as caught:
        security.validate_security_settings(settings)

    message = str(caught.value)
    assert "JWT_SECRET_KEY" in message
    assert str(security.JWT_SECRET_MIN_BYTES) in message
    # Neither the value nor its length is given away.
    assert short_secret not in message
    assert str(len(short_secret)) not in message


def test_a_secret_of_exactly_32_bytes_is_accepted_in_production() -> None:
    settings = Settings(_env_file=None, app_env="production", jwt_secret_key="k" * 32)

    security.validate_security_settings(settings)


def test_the_secret_is_measured_in_bytes_not_characters() -> None:
    # 16 characters, but each is two bytes in UTF-8: 32 bytes, so it passes.
    settings = Settings(_env_file=None, app_env="production", jwt_secret_key="\u00e9" * 16)

    security.validate_security_settings(settings)


def test_a_short_secret_is_only_a_warning_outside_production(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="app")
    short_secret = "k" * (security.JWT_SECRET_MIN_BYTES - 1)
    settings = Settings(_env_file=None, app_env="development", jwt_secret_key=short_secret)

    security.validate_security_settings(settings)

    warnings_logged = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings_logged) == 1
    assert "JWT_SECRET_KEY" in warnings_logged[0].getMessage()
    assert short_secret not in caplog.text
    assert str(len(short_secret)) not in warnings_logged[0].getMessage()


def placeholder_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the captured warnings that are about the placeholder secret."""
    return [
        record
        for record in caplog.records
        if record.levelno == logging.WARNING and "placeholder" in record.getMessage()
    ]


def test_the_placeholder_secret_is_a_warning_in_development(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Review finding: the placeholder secret of .env.example is long enough
    # for the length check, but anyone who can read the repository knows it
    # and can sign an access token for any user id. Development accepts it
    # (the roadmap says so); the warning is what tells the owner that it is
    # still in use.
    caplog.set_level(logging.DEBUG, logger="app")
    # The default of the settings IS the placeholder of .env.example.
    settings = Settings(_env_file=None, app_env="development")
    secret = settings.jwt_secret_key.get_secret_value()
    is_the_placeholder = PLACEHOLDER_MARKER in secret
    assert is_the_placeholder
    assert len(secret.encode("utf-8")) >= security.JWT_SECRET_MIN_BYTES

    security.validate_security_settings(settings)

    warnings_logged = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings_logged) == 1
    assert len(placeholder_warnings(caplog)) == 1
    message = warnings_logged[0].getMessage()
    assert "JWT_SECRET_KEY" in message
    # The message holds no value: only the result of the search is asserted.
    secret_was_logged = secret in caplog.text
    assert not secret_was_logged


def test_the_placeholder_secret_is_silent_in_test_mode(caplog: pytest.LogCaptureFixture) -> None:
    # The roadmap runs the tests with the placeholder, so APP_ENV=test must
    # not fill every test run with this warning.
    caplog.set_level(logging.DEBUG, logger="app")
    settings = Settings(_env_file=None, app_env="test")
    is_the_placeholder = PLACEHOLDER_MARKER in settings.jwt_secret_key.get_secret_value()
    assert is_the_placeholder

    security.validate_security_settings(settings)

    assert caplog.records == []


def test_a_random_secret_is_silent_in_development(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="app")
    settings = Settings(
        _env_file=None, app_env="development", jwt_secret_key=secrets.token_urlsafe(48)
    )

    security.validate_security_settings(settings)

    assert caplog.records == []
