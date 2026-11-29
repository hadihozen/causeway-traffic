"""Schemas and types shared by every area of the API.

- The vocabulary types (Role, Direction, ...) repeat the value lists of
  app/models/vocab.py as "Literal" types, so pydantic refuses any other value
  and the API documentation lists the allowed ones. A test compares each type
  with its tuple, so the two cannot drift apart unnoticed.
- ErrorResponse describes the one error shape of the API (app/core/errors.py)
  for the documentation pages.
- UserResponse is what the API tells a client about a user. It has no
  password_hash, no is_active and no updated_at.
- HealthResponse and DatabaseHealthResponse belong to the two health endpoints.

JSON field names are snake_case everywhere. Datetimes are timezone-aware and
are written as ISO 8601 text with an offset ("2026-11-14T12:00:00Z").
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

# ---------------------------------------------------------------------
# Vocabulary types. Each list equals the tuple named in the comment.
# ---------------------------------------------------------------------
Role = Literal["user", "field_surveyor", "admin"]  # vocab.ROLES
Direction = Literal["SG_TO_MY", "MY_TO_SG"]  # vocab.DIRECTIONS
CommuterType = Literal[  # vocab.COMMUTER_TYPES
    "daily_commuter", "frequent_traveller", "occasional_traveller", "tourist"
]
UsualTravelPeriod = Literal[  # vocab.USUAL_TRAVEL_PERIODS
    "night", "morning", "afternoon", "evening", "varies"
]
CountryCode = Literal["SG", "MY"]  # vocab.COUNTRY_CODES
Crossing = Literal["CAUSEWAY", "SECOND_LINK"]  # vocab.CROSSINGS
DatabaseModeName = Literal["test", "demo", "real"]  # config.DatabaseMode
AppEnvName = Literal["development", "test", "production"]  # config.AppEnv

# users.display_name is VARCHAR(80). The text is stripped first and must then
# have 1 to 80 characters, none of them a control character. PostgreSQL text
# cannot store the NUL character, so without the pattern such a name would
# end as a server error instead of a clear "not valid".
DisplayName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=80, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]
# locations.code is VARCHAR(20); the seeded codes are upper case with
# underscores (WOODLANDS, TUAS, JB_CIQ, SECOND_LINK).
CheckpointCode = Annotated[
    str, StringConstraints(min_length=1, max_length=20, pattern=r"^[A-Z][A-Z0-9_]*$")
]


# ---------------------------------------------------------------------
# The error shape
# ---------------------------------------------------------------------
class ErrorDetail(BaseModel):
    """One refused field of a validation error: where, why, and the kind of problem."""

    loc: list[str | int]
    msg: str
    type: str


class ErrorBody(BaseModel):
    """The inner object of every error answer."""

    code: str
    message: str
    details: list[ErrorDetail]


class ErrorResponse(BaseModel):
    """Every error answer of the API: {"error": {"code", "message", "details"}}."""

    error: ErrorBody


# What the documentation pages say next to each error status.
_ERROR_DESCRIPTIONS: Final[dict[int, str]] = {
    401: "Not signed in, or the token was refused (see error.code).",
    403: "Signed in, but this account is not allowed to do this.",
    404: "Not found.",
    409: "The request conflicts with what is already stored.",
    422: "The request is not valid; error.details lists the refused fields.",
    429: "Too many requests: a daily limit was reached (see error.code).",
    503: "The database could not be reached.",
}


def error_responses(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """Build the "responses=" argument of a route for the given error statuses.

    Example: @router.get("/me", responses=error_responses(401)). Each status is
    then documented with the ErrorResponse schema. Giving 422 also replaces
    FastAPI's own validation-error schema in the documentation, which does not
    match what this API really returns.

    Accepts 401, 403, 404, 409, 422, 429 and 503; anything else is a programming
    mistake and raises ValueError when the route is defined.
    """
    responses: dict[int | str, dict[str, Any]] = {}
    for status_code in status_codes:
        if status_code not in _ERROR_DESCRIPTIONS:
            accepted = ", ".join(str(code) for code in _ERROR_DESCRIPTIONS)
            raise ValueError(
                f"error_responses() accepts the statuses {accepted}, not {status_code!r}"
            )
        responses[status_code] = {
            "model": ErrorResponse,
            "description": _ERROR_DESCRIPTIONS[status_code],
        }
    return responses


# ---------------------------------------------------------------------
# The user
# ---------------------------------------------------------------------
class UserResponse(BaseModel):
    """What the API returns about a user. Built with UserResponse.model_validate(user)."""

    # from_attributes lets pydantic read the values from a User model object.
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str | None  # None for a guest
    display_name: str | None
    is_guest: bool
    role: Role
    created_at: datetime
    last_login_at: datetime | None


# ---------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------
class HealthResponse(BaseModel):
    """Answer of GET /health: the API process is running. No database is used."""

    status: Literal["ok"]
    app_env: AppEnvName
    # True when the API serves the demonstration database of synthetic data.
    # The app shows its fixed "demonstration data" banner from this value.
    demo_mode: bool
    database_mode: DatabaseModeName
    server_time: datetime


class DatabaseHealthResponse(BaseModel):
    """Answer of GET /health/database: PostgreSQL answered a "SELECT 1"."""

    status: Literal["ok"]
    database_mode: DatabaseModeName
    # Measured time of this request's query, in milliseconds.
    latency_ms: float
