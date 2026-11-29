"""Request and response bodies of the six /auth endpoints.

A "schema" is a pydantic class that describes one JSON body. FastAPI checks
every incoming body against its schema BEFORE the endpoint function runs and
answers 422 "validation_error" by itself when the body does not fit.

Rules that hold for the classes in this file (Phase 3 contract, section 3.7):

- extra="forbid" on every request: an unknown key is a 422, so a typing
  mistake in the app is found at once.
- repr=False on every field that holds a password or a token. It keeps the
  value out of repr() and str() of the object, so a stray log line, an
  f-string in an error message or pytest's dump of local variables cannot
  print it. It changes neither the validation nor the JSON output.
- The password is taken exactly as typed: nothing is trimmed or normalised.
- The limits (8 to 128 characters and so on) are the constants of
  app/core/security.py, so the policy is written in one place.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core import security
from app.schemas.common import DisplayName


class RegisterRequest(BaseModel):
    """Body of POST /auth/register."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(
        description=(
            "E-mail address, ASCII only. It is stored stripped and in lower case; "
            "two addresses that differ only in letter case are the same account."
        ),
    )
    password: str = Field(
        min_length=security.PASSWORD_MIN_LENGTH,
        max_length=security.PASSWORD_MAX_LENGTH,
        repr=False,
        description="Used exactly as typed. Only the length is checked.",
    )
    display_name: DisplayName | None = Field(
        default=None,
        description="Optional name shown in the app, 1 to 80 characters.",
    )

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        # normalize_email() strips, lower-cases and checks the address, and
        # raises ValueError for one it does not accept. pydantic turns that
        # ValueError into a 422 with loc ["body", "email"]. After this the
        # field holds the exact text the service stores.
        return security.normalize_email(value)


class LoginRequest(BaseModel):
    """Body of POST /auth/login.

    Deliberately loose: the address format and the password policy are NOT
    checked here. A wrong or odd value must end as 401 "invalid_credentials"
    in the service, the same answer as for a wrong password, and not as a 422
    that would describe the rules to someone who is guessing.
    """

    model_config = ConfigDict(extra="forbid")

    email: str = Field(description="The e-mail address of the account, in any letter case.")
    password: str = Field(
        min_length=1,
        max_length=security.PASSWORD_MAX_LENGTH,
        repr=False,
    )

    @field_validator("email")
    @classmethod
    def _strip_and_lower(cls, value: str) -> str:
        # Only the length is checked (users.email holds at most 254
        # characters, so nothing longer can be an account). Whether the text
        # may be sent to the database at all is decided by the login service.
        cleaned = value.strip().lower()
        if not 1 <= len(cleaned) <= security.EMAIL_MAX_LENGTH:
            raise ValueError("must be 1 to 254 characters long")
        return cleaned


class RefreshTokenRequest(BaseModel):
    """Body of POST /auth/refresh and of POST /auth/logout."""

    model_config = ConfigDict(extra="forbid")

    # A real token is 43 characters of A-Z a-z 0-9 _ and -. Anything longer
    # than 128 characters or with another character is refused here, before a
    # single hash is computed. The pattern also guarantees that the value is
    # plain ASCII, which the hashing function relies on.
    refresh_token: str = Field(
        min_length=1,
        max_length=security.REFRESH_TOKEN_MAX_LENGTH,
        pattern=r"^[A-Za-z0-9_-]+$",
        repr=False,
    )


class TokenResponse(BaseModel):
    """What guest, register, login and refresh return: one pair of tokens.

    There is no user object in it. The app calls GET /auth/me when it needs
    the account's details.
    """

    access_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"
    # Seconds until the access token expires (1800 with the default setting).
    expires_in: int
    # The raw refresh token. This response is the only place it ever appears;
    # the database keeps only its SHA-256 digest.
    refresh_token: str = Field(repr=False)
