"""Passwords, access tokens, refresh-token values and e-mail normalisation.

Everything secret-related that the API computes is in this one module
(Phase 3 contract, section 3.2), so the rules can be read in one place:

- Passwords are hashed with Argon2id through the library "pwdlib" and with
  nothing else. A password is never stored, logged or returned.
- The access token is a JSON Web Token (JWT) signed with HS256 through the
  library "PyJWT". It carries three claims only: "sub" (the user's id), "iat"
  (issued at) and "exp" (expires at). The role and the guest flag are NOT in
  the token: they are read from the users row on every request, so changing a
  role takes effect at once.
- The refresh token is 43 random URL-safe characters. The database stores
  only its SHA-256 digest; the raw value exists in the response body alone.

This module logs nothing, except a warning about a short or placeholder JWT
secret at the start of the API, and such a warning never contains a value.
"""

import hashlib
import re
import secrets
import threading
import uuid
from datetime import datetime, timedelta
from typing import Final

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.config import PLACEHOLDER_MARKER, Settings, get_settings
from app.core.errors import AccessTokenExpiredError, InvalidAccessTokenError
from app.core.logging import get_logger

logger = get_logger(__name__)

# The only algorithm ever passed to PyJWT, for signing and for checking.
ACCESS_TOKEN_ALGORITHM: Final[str] = "HS256"
# Password policy at registration: length only, no composition rules. The
# upper limit bounds the work of one Argon2 call.
PASSWORD_MIN_LENGTH: Final[int] = 8
PASSWORD_MAX_LENGTH: Final[int] = 128
# users.email is VARCHAR(254).
EMAIL_MAX_LENGTH: Final[int] = 254
# docs/database_design.md 4.1: a longer value is refused before it is hashed.
REFRESH_TOKEN_MAX_LENGTH: Final[int] = 128
# HS256 needs a key of at least 256 bits (RFC 7518, section 3.2).
JWT_SECRET_MIN_BYTES: Final[int] = 32
# Argon2id computations allowed at the same moment (see _hash_slots below).
MAX_PARALLEL_HASHES: Final[int] = 2

# The part of an address before "@" may be at most 64 characters (RFC 5321).
_EMAIL_LOCAL_PART_MAX_LENGTH: Final[int] = 64
# What counts as an e-mail address here, after strip and lower-case: a local
# part of the usual unquoted characters, "@", and a domain of at least two
# labels separated by dots. A label starts and ends with a letter or digit and
# is at most 63 characters long.
_EMAIL_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+"
    r"@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)

# One hasher for the whole process, with pwdlib's default Argon2id parameters
# (time cost 3, memory 64 MiB, parallelism 4). Argon2Hasher's default type is
# Argon2id, and listing it alone means no other algorithm can ever be used to
# hash or to verify.
_password_hasher: Final[PasswordHash] = PasswordHash((Argon2Hasher(),))

# Each Argon2id computation needs 64 MiB of memory, and the web framework runs
# up to 40 requests at once. Forty logins at the same moment would ask for
# about 2.5 GiB and the process would be killed on a small server. This
# semaphore lets MAX_PARALLEL_HASHES computations run and makes the others
# wait, so the peak is 128 MiB PER WORKER PROCESS. The API is meant to run as
# one process; "uvicorn --workers 2" would give each worker its own semaphore
# and double that number. The price: under a flood of logins the API gets slow
# instead of being killed.
_hash_slots: Final[threading.BoundedSemaphore] = threading.BoundedSemaphore(MAX_PARALLEL_HASHES)

# The dummy hash is what an unknown e-mail is verified against, so that an
# unknown e-mail costs the same time as a wrong password. It is computed once
# per process, on first use, from a random text nobody knows.
_dummy_hash_lock: Final[threading.Lock] = threading.Lock()
_dummy_hash: str | None = None


# ---------------------------------------------------------------------
# Start-up check
# ---------------------------------------------------------------------
def validate_security_settings(settings: Settings) -> None:
    """Check the JWT settings once, when the API starts.

    Raises RuntimeError unless JWT_ALGORITHM is HS256. A JWT secret shorter
    than JWT_SECRET_MIN_BYTES bytes raises RuntimeError when
    APP_ENV=production and writes one WARNING otherwise. The placeholder
    secret of .env.example writes one WARNING when APP_ENV=development.

    Why the length matters: PyJWT itself only warns about a short key. A short
    HMAC key can be guessed offline from one captured access token, and with
    the key anyone can sign a token for any user id.
    """
    if settings.jwt_algorithm != ACCESS_TOKEN_ALGORITHM:
        raise RuntimeError(
            f"JWT_ALGORITHM must be {ACCESS_TOKEN_ALGORITHM}. This API signs and checks "
            "access tokens with that algorithm only; correct JWT_ALGORITHM in .env."
        )

    secret = settings.jwt_secret_key.get_secret_value()

    # The placeholder is long enough to pass the length check below, but it is
    # printed in .env.example, so it protects nothing. Production refuses it
    # (app/core/config.py). Development accepts it, and this warning is what
    # tells the owner that it is still in use. APP_ENV=test stays silent: the
    # tests are meant to run with the placeholder. The message holds no value.
    if settings.app_env == "development" and PLACEHOLDER_MARKER in secret:
        logger.warning(
            "JWT_SECRET_KEY is still the placeholder of .env.example. Anyone who has read "
            "that file can sign access tokens for this API. Generate a random secret as "
            "described in .env.example before the API is reachable from another device."
        )

    # Measured in bytes, as the key is used. Neither message below contains
    # the secret or its length.
    secret_bytes = len(secret.encode("utf-8"))
    if secret_bytes >= JWT_SECRET_MIN_BYTES:
        return
    problem = (
        f"JWT_SECRET_KEY is shorter than {JWT_SECRET_MIN_BYTES} bytes. "
        "Generate a random secret as described in .env.example."
    )
    if settings.app_env == "production":
        raise RuntimeError(f"{problem} The API does not start with APP_ENV=production.")
    logger.warning("%s Accepted only because APP_ENV=%s.", problem, settings.app_env)


# ---------------------------------------------------------------------
# E-mail
# ---------------------------------------------------------------------
def normalize_email(value: str) -> str:
    """Return value.strip().lower() when it is an acceptable address; raise ValueError otherwise.

    Checked in this order: at most 254 characters, ASCII only, the pattern
    above, and a local part of at most 64 characters. No DNS lookup is made
    and no confirmation e-mail is sent.

    ASCII only is deliberate. For ASCII text Python's lower() and PostgreSQL's
    lower() always agree, so the value stored here and the unique index
    uq_users_email_lower (on lower(email)) can never disagree about whether
    two addresses are the same.

    The error message is fixed text and never repeats the refused value.
    """
    email = value.strip().lower()
    acceptable = (
        len(email) <= EMAIL_MAX_LENGTH
        and email.isascii()
        and _EMAIL_PATTERN.fullmatch(email) is not None
        and len(email.partition("@")[0]) <= _EMAIL_LOCAL_PART_MAX_LENGTH
    )
    if not acceptable:
        raise ValueError("not a valid e-mail address")
    return email


# ---------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------
def hash_password(password: str) -> str:
    """Return the Argon2id hash of the password: about 97 characters, starting "$argon2id$".

    Each call uses a new random salt, so two hashes of one password differ.
    """
    # "with" gives the slot back also when the hasher raises.
    with _hash_slots:
        return _password_hasher.hash(password)


def _get_dummy_hash() -> str:
    """Return the dummy hash, computing it the first time it is needed."""
    global _dummy_hash
    # The lock makes two first callers compute it once, not twice. It is taken
    # BEFORE a hashing slot and never while one is held (hash_password takes
    # the slot inside), so two requests can never wait for each other for ever.
    with _dummy_hash_lock:
        if _dummy_hash is None:
            _dummy_hash = hash_password(secrets.token_urlsafe(32))
        return _dummy_hash


def verify_password(password: str, password_hash: str | None) -> bool:
    """Return True when the password matches the stored hash.

    password_hash None means "there is no such account, or it has no
    password". A real Argon2id verification against the dummy hash is run all
    the same and False is returned, so an unknown e-mail takes about as long
    as a wrong password and the response time gives nothing away.

    A stored text that is not a hash at all is "wrong password" (False), never
    an error.
    """
    if password_hash is None:
        # Fetched first, so the slot below is never asked for twice by one call.
        dummy_hash = _get_dummy_hash()
        with _hash_slots:
            _password_hasher.verify(password, dummy_hash)
        return False

    try:
        with _hash_slots:
            return _password_hasher.verify(password, password_hash)
    except UnknownHashError:
        return False


# ---------------------------------------------------------------------
# Access tokens (JWT, HS256)
# ---------------------------------------------------------------------
def access_token_ttl_seconds(settings: Settings | None = None) -> int:
    """Return the lifetime of an access token in seconds (ACCESS_TOKEN_EXPIRE_MINUTES * 60)."""
    if settings is None:
        settings = get_settings()
    return settings.access_token_expire_minutes * 60


def create_access_token(
    user_id: uuid.UUID, *, now: datetime, settings: Settings | None = None
) -> str:
    """Return a signed HS256 JWT with exactly the claims sub, iat and exp.

    "now" is the request's one timestamp (timezone-aware). No role, no guest
    flag, no e-mail address goes into the token.
    """
    if settings is None:
        settings = get_settings()
    issued_at = int(now.timestamp())
    claims = {
        "sub": str(user_id),
        "iat": issued_at,
        "exp": issued_at + access_token_ttl_seconds(settings),
    }
    return jwt.encode(
        claims,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=ACCESS_TOKEN_ALGORITHM,
    )


def decode_access_token(token: str, *, settings: Settings | None = None) -> uuid.UUID:
    """Check an access token and return the user id in its "sub" claim.

    Raises AccessTokenExpiredError when "exp" has passed, and
    InvalidAccessTokenError for everything else: not a JWT, a wrong signature,
    another algorithm (also "none"), a missing "exp" or "sub", an "iat" or
    "nbf" in the future, a "sub" that is not a UUID.

    Only the user id is returned. Any other claim in the token is ignored, so
    a token that claims a role gains nothing.
    """
    if settings is None:
        settings = get_settings()
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            # The list of accepted algorithms is fixed here and is never taken
            # from the token's own header. That is what refuses "alg: none".
            algorithms=[ACCESS_TOKEN_ALGORITHM],
            # Without "require", a token that simply has no "exp" would be
            # accepted and would never expire.
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError:
        # This class is a subclass of InvalidTokenError, so it must be caught
        # first. "from None" keeps the library's message out of any traceback.
        raise AccessTokenExpiredError() from None
    except jwt.InvalidTokenError:
        raise InvalidAccessTokenError() from None

    try:
        return uuid.UUID(claims["sub"])
    except (ValueError, TypeError, AttributeError):
        raise InvalidAccessTokenError() from None


# ---------------------------------------------------------------------
# Refresh tokens (random value; only its SHA-256 digest is stored)
# ---------------------------------------------------------------------
def generate_refresh_token() -> str:
    """Return a new raw refresh token: 43 URL-safe characters holding 256 random bits."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(raw_token: str) -> str:
    """Return the SHA-256 digest of a raw refresh token: 64 lower-case hex characters.

    This is the only form in which a refresh token is stored or looked up. No
    salt is needed: the raw value is 256 random bits, so its digest cannot be
    guessed or looked up in a table. The request schema lets only
    A-Z a-z 0-9 _ - through, so encode("ascii") cannot fail.
    """
    return hashlib.sha256(raw_token.encode("ascii")).hexdigest()


def refresh_token_expires_at(now: datetime, settings: Settings | None = None) -> datetime:
    """Return when a refresh token issued at "now" expires (REFRESH_TOKEN_EXPIRE_DAYS later)."""
    if settings is None:
        settings = get_settings()
    return now + timedelta(days=settings.refresh_token_expire_days)
