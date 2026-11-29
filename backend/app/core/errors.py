"""The errors the API raises on purpose, and how every error becomes one JSON shape.

Whatever goes wrong, the app receives the same body (Phase 3 contract, 3.1):

    {"error": {"code": "invalid_credentials",
               "message": "The e-mail address or the password is wrong.",
               "details": []}}

- "code" is a fixed machine-readable word. The Flutter app and the tests
  decide on the code, never on the message.
- "message" is one fixed English sentence per code. It never contains a
  secret, a token, a password, an e-mail address, SQL or a file path.
- "details" is always a list. It is empty except for a validation error, where
  each item says which field was refused and why, WITHOUT the refused value
  (the refused value may be a password).

Two parts of this file need care, because an exception's own text is
dangerous here: str() of a SQLAlchemy error contains the SQL statement and its
parameters, for example the e-mail address and the password hash of an
"INSERT INTO users". So nothing in this file ever formats an exception with
str(), repr(), "%s", exc_info or logger.exception(). The only text about an
exception that may be logged is describe_exception(): the class name and, for
a database error, PostgreSQL's five-character error code.

The one response that does not have this shape is a refused CORS preflight
request: the CORS middleware is the outer layer and answers it itself, as
plain text, before any code of ours runs.

One code is not produced in this file: "payload_too_large" (413) is answered
by the body-size limit in app/core/request_limits.py, in the same JSON shape.

Phase 6 adds six classes for the observation endpoints (contract ERR6-1):
DemoModeReadOnlyError (403 demo_mode_read_only), ObservationEntryClosedError
(403 observation_entry_closed), ReviewMoveNotAllowedError (409
review_move_not_allowed), LabelFreezeError (409 label_freeze),
ThroughputOverlapError (409 throughput_period_overlaps) and
DailyLimitReachedError (429 daily_limit_reached).
"""

import re
import traceback
from collections.abc import Sequence
from typing import Any, ClassVar, Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger, safe_path

logger = get_logger(__name__)

# The header every 401 answer carries. It tells a client which kind of
# credentials the API expects (RFC 6750: a bearer token).
_BEARER_CHALLENGE: Final[dict[str, str]] = {"WWW-Authenticate": "Bearer"}

# Codes and messages that are produced by the handlers below, not by a class.
_VALIDATION_CODE: Final[str] = "validation_error"
_VALIDATION_MESSAGE: Final[str] = "The request is not valid."
_NOT_FOUND_CODE: Final[str] = "not_found"
_NOT_FOUND_MESSAGE: Final[str] = "Not found."
_METHOD_NOT_ALLOWED_CODE: Final[str] = "method_not_allowed"
_METHOD_NOT_ALLOWED_MESSAGE: Final[str] = "Method not allowed."
_HTTP_ERROR_CODE: Final[str] = "http_error"
_HTTP_ERROR_MESSAGE: Final[str] = "Request failed."
# Produced by the body-size limit in app/core/request_limits.py (status 413).
PAYLOAD_TOO_LARGE_CODE: Final[str] = "payload_too_large"
PAYLOAD_TOO_LARGE_MESSAGE: Final[str] = "The request body is too large."

# A validation answer lists at most this many problems. Every request schema
# refuses unknown keys, and each unknown key is one problem, so without a
# bound the answer to one request with thousands of made-up keys was several
# times larger than the request itself. No form of the app has anywhere near
# twenty fields, so a real mistake is always listed in full.
MAX_VALIDATION_DETAILS: Final[int] = 20

# A PostgreSQL error code ("SQLSTATE") is exactly five digits or capital
# letters, for example 23505 for a unique violation. Anything else found in
# that attribute is not written to the log.
_SQLSTATE_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9A-Z]{5}")


# ---------------------------------------------------------------------
# The error classes
# ---------------------------------------------------------------------
class AppError(Exception):
    """Base class of every error the API raises on purpose."""

    status_code: ClassVar[int] = 500
    code: ClassVar[str] = "internal_error"
    default_message: ClassVar[str] = "The server could not complete the request."
    headers: ClassVar[dict[str, str] | None] = None

    def __init__(
        self,
        message: str | None = None,
        *,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        self.message: str = message if message is not None else self.default_message
        self.details: list[dict[str, Any]] = details if details is not None else []
        super().__init__(self.message)


class ValidationFailedError(AppError):
    """A rule that a schema cannot check was broken (for example an unknown checkpoint code)."""

    status_code = 422
    code = "validation_error"
    default_message = "The request is not valid."


class NotAuthenticatedError(AppError):
    """The request has no Authorization header at all."""

    status_code = 401
    code = "not_authenticated"
    default_message = "Sign in is required."
    headers = _BEARER_CHALLENGE


class InvalidAccessTokenError(AppError):
    """The access token cannot be used: malformed, wrong signature, or its user is gone."""

    status_code = 401
    code = "invalid_token"
    default_message = "The access token is not valid."
    headers = _BEARER_CHALLENGE


class AccessTokenExpiredError(AppError):
    """The access token was valid once, but its "exp" time has passed."""

    status_code = 401
    code = "token_expired"
    default_message = "The access token has expired."
    headers = _BEARER_CHALLENGE


class AccountInactiveError(AppError):
    """The account exists but was switched off (users.is_active is false).

    401 and not 403 on purpose: the app's rule is "on a 401, try one refresh".
    The refresh of an inactive user fails too, and the app then clears its
    tokens. A 403 would leave the app signed in with a session that can never
    work again.
    """

    status_code = 401
    code = "account_inactive"
    default_message = "This account is not active."
    headers = _BEARER_CHALLENGE


class InvalidCredentialsError(AppError):
    """Login failed. The same error for an unknown e-mail and for a wrong password."""

    status_code = 401
    code = "invalid_credentials"
    default_message = "The e-mail address or the password is wrong."
    headers = _BEARER_CHALLENGE


class InvalidRefreshTokenError(AppError):
    """The refresh token was refused. One error for every reason, so nothing is given away."""

    status_code = 401
    code = "invalid_refresh_token"
    default_message = "The refresh token is not valid."
    headers = _BEARER_CHALLENGE


class GuestNotAllowedError(AppError):
    """A guest called something that needs a registered account."""

    status_code = 403
    code = "guest_not_allowed"
    default_message = "A registered account is required."


class InsufficientRoleError(AppError):
    """The user's role is not one of the roles the endpoint accepts."""

    status_code = 403
    code = "insufficient_role"
    default_message = "Your account is not allowed to do this."


class NotFoundError(AppError):
    """The thing that was asked for does not exist. An unknown path uses the same code."""

    status_code = 404
    code = "not_found"
    default_message = "Not found."


class AlreadyRegisteredError(AppError):
    """A registered user tried to register again."""

    status_code = 409
    code = "already_registered"
    default_message = "This account is already registered."


class EmailAlreadyRegisteredError(AppError):
    """Another account already uses this e-mail address."""

    status_code = 409
    code = "email_already_registered"
    default_message = "This e-mail address is already registered."


# --- Phase 6: observations (contract ERR6-1) -------------------------
class DemoModeReadOnlyError(AppError):
    """A write route was called on the demonstration API, which never stores observations."""

    status_code = 403
    code = "demo_mode_read_only"
    default_message = "This is the demonstration API: entering observations is switched off."


class ObservationEntryClosedError(AppError):
    """OBS_ENTRY_ENABLED is false: waiting times and counts cannot be entered yet."""

    status_code = 403
    code = "observation_entry_closed"
    default_message = "Entering observations is not open yet."


class ReviewMoveNotAllowedError(AppError):
    """The review decision is not an allowed move from the report's current status."""

    status_code = 409
    code = "review_move_not_allowed"
    default_message = "This review decision is not allowed for the report in its current state."


class LabelFreezeError(AppError):
    """The label freeze date has passed, so no review decision is accepted any more."""

    status_code = 409
    code = "label_freeze"
    default_message = "The labels are frozen: no review decision can be made any more."


class ThroughputOverlapError(AppError):
    """A stored count of the same checkpoint, direction and mode overlaps the new period."""

    status_code = 409
    code = "throughput_period_overlaps"
    default_message = (
        "A stored count for this checkpoint, direction and mode overlaps this counting period."
    )


class DailyLimitReachedError(AppError):
    """The account has already sent the most user reports allowed for this Singapore day."""

    status_code = 429
    code = "daily_limit_reached"
    default_message = "The daily limit of waiting-time reports for this account has been reached."


class DatabaseUnavailableError(AppError):
    """PostgreSQL did not answer."""

    status_code = 503
    code = "database_unavailable"
    default_message = "The database could not be reached."


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def error_body(
    code: str, message: str, details: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Return {"error": {"code": ..., "message": ..., "details": [...]}}."""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details if details is not None else [],
        }
    }


def validation_detail(loc: Sequence[str | int], msg: str, error_type: str) -> dict[str, Any]:
    """Return {"loc": [...], "msg": msg, "type": error_type}.

    For a service that refuses a value itself:
    ValidationFailedError(details=[validation_detail(("body", "field"), "...", "...")]).
    """
    return {"loc": list(loc), "msg": msg, "type": error_type}


def describe_exception(exc: BaseException) -> str:
    """Return the only text about an exception that may be written to a log.

    It is the class name, for example "RuntimeError". For a database error
    raised through the driver (sqlalchemy.exc.DBAPIError) PostgreSQL's error
    code is added, for example "IntegrityError sqlstate=23505". The code says
    what kind of failure it was and contains nothing of the statement.

    The exception's message is never used: str(exc) of a SQLAlchemy error
    holds the SQL statement and its parameters.
    """
    description = type(exc).__name__
    if isinstance(exc, DBAPIError):
        # exc.orig is the driver's own exception; psycopg puts the code in
        # ".sqlstate". It is None when the server never answered (for example
        # "connection refused"), and "sqlstate=None" then says exactly that.
        sqlstate = getattr(exc.orig, "sqlstate", None)
        if not (isinstance(sqlstate, str) and _SQLSTATE_PATTERN.fullmatch(sqlstate)):
            sqlstate = None
        description = f"{description} sqlstate={sqlstate}"
    return description


# ---------------------------------------------------------------------
# Exception handlers (FastAPI calls them; each returns the JSON answer)
# ---------------------------------------------------------------------
async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    """One of our own errors: its class already carries status, code and message."""
    return JSONResponse(
        error_body(exc.code, exc.message, exc.details),
        status_code=exc.status_code,
        # A copy, so that nothing can ever change the dictionary the class holds.
        headers=dict(exc.headers) if exc.headers is not None else None,
    )


async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """An HTTP error raised by the framework: unknown path, wrong method, and the like.

    The status and the headers are kept (a 405 carries the "Allow" header).
    The framework's own text is replaced by one of our fixed messages.
    """
    if exc.status_code == 404:
        code, message = _NOT_FOUND_CODE, _NOT_FOUND_MESSAGE
    elif exc.status_code == 405:
        code, message = _METHOD_NOT_ALLOWED_CODE, _METHOD_NOT_ALLOWED_MESSAGE
    else:
        code, message = _HTTP_ERROR_CODE, _HTTP_ERROR_MESSAGE
    return JSONResponse(
        error_body(code, message),
        status_code=exc.status_code,
        headers=dict(exc.headers) if exc.headers else None,
    )


async def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """The request body, path or query did not pass the schema; also malformed JSON.

    pydantic describes each problem with "loc", "msg", "type", "input" and
    "ctx". Only the first three are passed on. "input" is the refused value
    itself and "ctx" may repeat it; the refused value may be a password.

    Only the first MAX_VALIDATION_DETAILS problems are listed (see the comment
    at that constant).
    """
    details = [
        {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()[:MAX_VALIDATION_DETAILS]
    ]
    return JSONResponse(
        error_body(_VALIDATION_CODE, _VALIDATION_MESSAGE, details),
        status_code=422,
    )


async def _handle_database_error(request: Request, exc: Exception) -> JSONResponse:
    """PostgreSQL could not be reached or gave up: answer 503 instead of 500.

    This is a HANDLED error, but its text is as dangerous as that of an
    unhandled one, so exactly one WARNING is written and it is built from the
    method, the safe path and describe_exception() only.
    """
    logger.warning(
        "database error: %s %s -> 503 (%s)",
        request.method,
        safe_path(request.url.path),
        describe_exception(exc),
    )
    return JSONResponse(
        error_body(DatabaseUnavailableError.code, DatabaseUnavailableError.default_message),
        status_code=DatabaseUnavailableError.status_code,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register the handlers above on the application. Called once by create_app().

    No handler is registered for "Exception". If one were, the framework would
    still re-raise the error after answering, and the server would then print
    its full message. Everything unexpected is caught by the HTTP middleware
    in app/main.py instead, which calls internal_error_response() below.
    """
    app.add_exception_handler(AppError, _handle_app_error)
    # Starlette's class, not FastAPI's: FastAPI's HTTPException is a subclass
    # of it, and the 404 of an unknown path is raised as the Starlette one.
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    # OperationalError: the server is down, the connection was lost, a lock or
    # statement timeout. InterfaceError: the driver's connection is unusable.
    # SQLAlchemy's TimeoutError: no pooled connection became free in time. The
    # last one is SQLAlchemy's own class, not Python's built-in TimeoutError,
    # and it is not a DBAPIError, so it needs its own line.
    for database_error in (OperationalError, InterfaceError, SQLAlchemyTimeoutError):
        app.add_exception_handler(database_error, _handle_database_error)


def internal_error_response(request: Request, exc: Exception) -> JSONResponse:
    """Log an unhandled exception safely and return the 500 body.

    Called only by the HTTP middleware in app/main.py.

    Exactly one ERROR record is written. It holds the method, the safe path,
    describe_exception() and the stack frames. traceback.format_tb() prints,
    for each frame, the file, the line number and the SOURCE LINE, never a
    run-time value, so it cannot show a password or a statement parameter.
    (traceback.format_exception() would also print the exception's message,
    which is exactly what must not be logged.)
    """
    frames = "".join(traceback.format_tb(exc.__traceback__))
    logger.error(
        "unhandled error: %s %s -> 500 (%s)\n%s",
        request.method,
        safe_path(request.url.path),
        describe_exception(exc),
        frames,
    )
    return JSONResponse(
        error_body(AppError.code, AppError.default_message),
        status_code=AppError.status_code,
    )
