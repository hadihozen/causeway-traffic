"""Tests of the one error shape of the API and of what an error may write to the log.

Every error answer, whatever caused it, must look like this:

    {"error": {"code": "...", "message": "...", "details": [...]}}

and must never contain a stack trace, SQL, a refused input value or a secret.
The log must be just as careful: str() of a SQLAlchemy error contains the
statement and its parameters (an e-mail address, a password hash), so an
exception may be logged by its class name only.

How a "leak" is looked for: the test puts a random marker into the exception
and then searches the response and the log for it. The marker is made at RUN
TIME (uuid4) and reaches the exception through a variable. If it were typed
into the "raise" line as fixed text, the log's stack frames, which show
source lines, would contain it and the test would report a leak that is none.

Routes named /api/v1/_test/... exist only inside these tests: each test adds
the route it needs to its own copy of the application.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Annotated

import httpx
import pytest
import sqlalchemy.exc
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.deps import RegisteredUser, get_now, require_roles
from app.core.errors import (
    AccessTokenExpiredError,
    AccountInactiveError,
    AlreadyRegisteredError,
    AppError,
    DailyLimitReachedError,
    DatabaseUnavailableError,
    DemoModeReadOnlyError,
    EmailAlreadyRegisteredError,
    GuestNotAllowedError,
    InsufficientRoleError,
    InvalidAccessTokenError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    LabelFreezeError,
    NotAuthenticatedError,
    NotFoundError,
    ObservationEntryClosedError,
    ReviewMoveNotAllowedError,
    ThroughputOverlapError,
    ValidationFailedError,
    describe_exception,
    error_body,
    validation_detail,
)
from app.core.logging import safe_path
from app.models import User
from tests.api_fixtures import ApiUser, api_url, assert_error

# The "db" mark is on each test that needs PostgreSQL, not on the whole module:
# the tests without it use no database and must also run while PostgreSQL is
# stopped (conftest.py skips every test marked "db" in that case).

TEST_ROUTE: str = "/api/v1/_test/raise"
SQL_TEXT: str = "INSERT INTO users (email) VALUES (%(e)s)"

# The fixture "make_access_user" is a function; this is its type for the hints.
MakeAccessUser = Callable[..., ApiUser]


def new_marker() -> str:
    """Return a random text that cannot be anywhere unless the code under test put it there."""
    return uuid.uuid4().hex


def add_raising_route(api_app: FastAPI, error: Exception) -> None:
    """Add a GET route to this test's application that raises the given exception."""

    @api_app.get(TEST_ROUTE)
    def raise_it() -> None:
        raise error


def records_at(caplog: pytest.LogCaptureFixture, level: int) -> list[logging.LogRecord]:
    """Return the captured log records of exactly this level."""
    return [record for record in caplog.records if record.levelno == level]


# ---------------------------------------------------------------------
# Errors produced by the framework: unknown path, wrong method, bad input
# ---------------------------------------------------------------------
@pytest.mark.db
def test_unknown_path_is_404_not_found_in_the_standard_shape(client: TestClient) -> None:
    # Rule (contract 3.1): an unknown path is 404 not_found in the one error shape, with an
    # empty details list.
    response = client.get(api_url("/no-such-endpoint"))

    assert_error(response, 404, "not_found")
    assert response.json()["error"]["details"] == []


@pytest.mark.db
def test_unknown_path_outside_the_api_prefix_has_the_same_shape(client: TestClient) -> None:
    # Rule (contract 3.1): the one error shape holds for every path, also outside /api/v1.
    response = client.get("/no-such-page")

    assert_error(response, 404, "not_found")


@pytest.mark.db
def test_wrong_method_is_405_method_not_allowed_in_the_standard_shape(client: TestClient) -> None:
    # Rule (contract 3.1): a wrong HTTP method is 405 method_not_allowed in the one error
    # shape; the framework's Allow header is kept.
    response = client.delete(api_url("/health"))

    assert_error(response, 405, "method_not_allowed")
    assert response.json()["error"]["details"] == []
    # The framework's "Allow" header, which lists the accepted methods, is kept.
    assert "GET" in response.headers["allow"]


@pytest.mark.db
def test_another_http_error_keeps_its_status_and_headers(
    api_app: FastAPI, client: TestClient
) -> None:
    # Rule (contract 3.1): any other HTTP error keeps its status and headers, gets the code
    # http_error, and its own text is replaced by a fixed message.
    # The framework's own text ("detail") is replaced by a fixed message.
    marker = new_marker()
    add_raising_route(
        api_app, HTTPException(status_code=418, detail=marker, headers={"X-Kept": "1"})
    )

    response = client.get(TEST_ROUTE)

    assert_error(response, 418, "http_error")
    assert response.headers["x-kept"] == "1"
    assert marker not in response.text


def assert_validation_error(response: httpx.Response) -> None:
    """Check a 422 answer: the standard shape, and details of loc, msg and type only."""
    assert_error(response, 422, "validation_error")
    details = response.json()["error"]["details"]
    assert details, "a validation error names at least one problem"
    for detail in details:
        # Exactly these keys: pydantic's "input" (the refused value) and "ctx"
        # are never passed on.
        assert set(detail) == {"loc", "msg", "type"}
        assert isinstance(detail["loc"], list)
        assert all(isinstance(item, (str, int)) for item in detail["loc"])
        assert isinstance(detail["msg"], str)
        assert isinstance(detail["type"], str)


@pytest.mark.db
def test_malformed_json_is_a_validation_error(client: TestClient) -> None:
    # Rule (contract 3.1): malformed JSON is 422 validation_error, and each detail has exactly
    # loc, msg and type.
    response = client.post(
        api_url("/auth/login"),
        content=b'{"email": "user@example.com", "password": ',
        headers={"Content-Type": "application/json"},
    )

    assert_validation_error(response)


@pytest.mark.db
def test_missing_body_is_a_validation_error(client: TestClient) -> None:
    # Rule (contract 3.1): a missing body is 422 validation_error in the one error shape.
    response = client.post(api_url("/auth/login"))

    assert_validation_error(response)


@pytest.mark.db
def test_wrong_field_type_is_a_validation_error(client: TestClient) -> None:
    # Rule (contract 3.1): a field of the wrong type is 422 validation_error, and "loc" names
    # each refused field.
    response = client.post(api_url("/auth/login"), json={"email": 12345, "password": ["a", "b"]})

    assert_validation_error(response)
    refused_fields = {tuple(detail["loc"]) for detail in response.json()["error"]["details"]}
    assert ("body", "email") in refused_fields
    assert ("body", "password") in refused_fields


@pytest.mark.db
def test_unknown_extra_field_is_a_validation_error(client: TestClient) -> None:
    # Rule (contract 3.5): every request schema forbids unknown fields, so an extra field is a
    # 422.
    # The request schemas forbid unknown fields, so a typing mistake in the
    # app is found at once.
    response = client.post(
        api_url("/auth/login"),
        json={"email": "user@example.com", "password": "some-password", "remember_me": True},
    )

    assert_validation_error(response)
    refused_fields = {tuple(detail["loc"]) for detail in response.json()["error"]["details"]}
    assert ("body", "remember_me") in refused_fields


@pytest.mark.db
def test_a_rejected_value_is_never_echoed(client: TestClient) -> None:
    # Rule (contract 3.1, S-19): the rejected input value is never copied into the answer; it
    # may be a password.
    # Seven characters: one too short for a password. The refused text is
    # made at run time and must not come back in the answer.
    short_password = "Zq7" + new_marker()[:4]

    response = client.post(
        api_url("/auth/register"),
        json={"email": "echo-test@example.com", "password": short_password},
    )

    assert_validation_error(response)
    assert short_password not in response.text


# ---------------------------------------------------------------------
# Our own error classes
# ---------------------------------------------------------------------
ERROR_CLASSES: list[tuple[type[AppError], int, str]] = [
    (AppError, 500, "internal_error"),
    (ValidationFailedError, 422, "validation_error"),
    (NotAuthenticatedError, 401, "not_authenticated"),
    (InvalidAccessTokenError, 401, "invalid_token"),
    (AccessTokenExpiredError, 401, "token_expired"),
    (AccountInactiveError, 401, "account_inactive"),
    (InvalidCredentialsError, 401, "invalid_credentials"),
    (InvalidRefreshTokenError, 401, "invalid_refresh_token"),
    (GuestNotAllowedError, 403, "guest_not_allowed"),
    (InsufficientRoleError, 403, "insufficient_role"),
    (NotFoundError, 404, "not_found"),
    (AlreadyRegisteredError, 409, "already_registered"),
    (EmailAlreadyRegisteredError, 409, "email_already_registered"),
    (DemoModeReadOnlyError, 403, "demo_mode_read_only"),
    (ObservationEntryClosedError, 403, "observation_entry_closed"),
    (ReviewMoveNotAllowedError, 409, "review_move_not_allowed"),
    (LabelFreezeError, 409, "label_freeze"),
    (ThroughputOverlapError, 409, "throughput_period_overlaps"),
    (DailyLimitReachedError, 429, "daily_limit_reached"),
    (DatabaseUnavailableError, 503, "database_unavailable"),
]


@pytest.mark.db
@pytest.mark.parametrize(
    ("error_class", "status_code", "code"),
    ERROR_CLASSES,
    ids=[error_class.__name__ for error_class, _, _ in ERROR_CLASSES],
)
def test_each_error_class_answers_with_its_status_and_code(
    api_app: FastAPI,
    client: TestClient,
    error_class: type[AppError],
    status_code: int,
    code: str,
) -> None:
    # Rule (contract 3.1): each AppError subclass has the status and code of the table,
    # answers in the one error shape, and every 401 (and only a 401) carries "WWW-
    # Authenticate: Bearer".
    assert error_class.status_code == status_code
    assert error_class.code == code
    add_raising_route(api_app, error_class())

    response = client.get(TEST_ROUTE)

    assert_error(response, status_code, code)
    error = response.json()["error"]
    assert error["message"] == error_class.default_message
    assert error["details"] == []
    # Every 401 says which credentials are expected; no other status does.
    if status_code == 401:
        assert response.headers["www-authenticate"] == "Bearer"
    else:
        assert "www-authenticate" not in response.headers


def test_a_code_has_exactly_one_status() -> None:
    # Rule (contract 3.1): a code has exactly one status.
    statuses_by_code: dict[str, set[int]] = {}
    for error_class, _, _ in ERROR_CLASSES:
        statuses_by_code.setdefault(error_class.code, set()).add(error_class.status_code)

    assert all(len(statuses) == 1 for statuses in statuses_by_code.values())


def test_every_error_class_is_in_the_list_above() -> None:
    # Rule (contract 3.1): the table of error classes is complete; a class that is not in the
    # list of this file fails here.
    # A class added to app/core/errors.py without a line in ERROR_CLASSES
    # would otherwise go untested.
    listed = {error_class for error_class, _, _ in ERROR_CLASSES}
    defined = {
        error_class
        for error_class in AppError.__subclasses__()
        if error_class.__module__ == "app.core.errors"
    }

    assert defined | {AppError} == listed


@pytest.mark.db
def test_an_error_carries_the_details_it_was_given(api_app: FastAPI, client: TestClient) -> None:
    # Rule (contract 3.1): details given to an AppError are returned unchanged, as items of
    # loc, msg and type.
    detail = validation_detail(("body", "some_field"), "Unknown value.", "unknown_value")
    add_raising_route(api_app, ValidationFailedError(details=[detail]))

    response = client.get(TEST_ROUTE)

    assert_error(response, 422, "validation_error")
    assert response.json()["error"]["details"] == [
        {"loc": ["body", "some_field"], "msg": "Unknown value.", "type": "unknown_value"}
    ]


def test_error_body_always_has_a_list_of_details() -> None:
    # Rule (contract 3.1): "details" is always a list, empty when nothing was given.
    assert error_body("some_code", "Some message.") == {
        "error": {"code": "some_code", "message": "Some message.", "details": []}
    }


def test_app_error_keeps_its_own_message_and_details_apart_from_other_instances() -> None:
    # Rule (contract 3.1): after __init__ an error has its own message (the default one when
    # none was given) and its own details list.
    first = NotFoundError()
    second = NotFoundError("Another text.", details=[{"loc": ["x"], "msg": "m", "type": "t"}])

    assert first.message == NotFoundError.default_message
    assert first.details == []
    assert second.message == "Another text."
    assert len(second.details) == 1


# ---------------------------------------------------------------------
# 401 and 403 as a real request meets them
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(
    ("headers", "code"),
    [
        pytest.param({}, "not_authenticated", id="no-header"),
        pytest.param({"Authorization": "Bearer not-a-token"}, "invalid_token", id="malformed"),
        pytest.param({"Authorization": "Bearer "}, "invalid_token", id="empty-token"),
        pytest.param({"Authorization": "Basic abc"}, "invalid_token", id="another-scheme"),
    ],
)
def test_a_refused_sign_in_on_a_real_endpoint_is_a_401_in_the_standard_shape(
    client: TestClient, headers: dict[str, str], code: str
) -> None:
    # Rule (contract 3.1): a 401 from the sign-in check of a real endpoint
    # has the one error shape, an empty details list and the header
    # "WWW-Authenticate: Bearer". "No header" and "an unusable header" keep
    # different codes.
    response = client.get(api_url("/users/profile"), headers=headers)

    assert_error(response, 401, code)
    assert response.json()["error"]["details"] == []
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.db
def test_a_guest_on_a_registered_only_route_is_a_403_in_the_standard_shape(
    api_app: FastAPI, client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.1, 3.4): "signed in, but not allowed" is a 403
    # guest_not_allowed in the one error shape. It is not a 401: the token is
    # fine, so the answer carries no WWW-Authenticate header and the app must
    # not try to refresh. No Phase 3 endpoint is "registered only", so the
    # route exists in this test only.
    @api_app.get("/api/v1/_test/registered-only")
    def registered_only(user: RegisteredUser) -> dict[str, bool]:
        return {"is_guest": user.is_guest}

    guest = make_access_user(guest=True)
    registered = make_access_user()

    refused = client.get("/api/v1/_test/registered-only", headers=guest.headers)
    allowed = client.get("/api/v1/_test/registered-only", headers=registered.headers)

    assert_error(refused, 403, "guest_not_allowed")
    assert refused.json()["error"]["details"] == []
    assert "www-authenticate" not in refused.headers
    assert allowed.status_code == 200, allowed.text
    assert allowed.json() == {"is_guest": False}


@pytest.mark.db
def test_a_wrong_role_is_a_403_in_the_standard_shape(
    api_app: FastAPI, client: TestClient, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.1, 3.4): a user whose role is not accepted gets 403
    # insufficient_role in the one error shape, without a WWW-Authenticate
    # header. The role is the one stored in the users row.
    @api_app.get("/api/v1/_test/admin-only")
    def admin_only(user: Annotated[User, Depends(require_roles("admin"))]) -> dict[str, str]:
        return {"role": user.role}

    ordinary = make_access_user(role="user")
    admin = make_access_user(role="admin")

    refused = client.get("/api/v1/_test/admin-only", headers=ordinary.headers)
    allowed = client.get("/api/v1/_test/admin-only", headers=admin.headers)

    assert_error(refused, 403, "insufficient_role")
    assert refused.json()["error"]["details"] == []
    assert "www-authenticate" not in refused.headers
    assert allowed.status_code == 200, allowed.text
    assert allowed.json() == {"role": "admin"}


# ---------------------------------------------------------------------
# Unhandled errors: 500, and a log that gives nothing away
# ---------------------------------------------------------------------
@pytest.mark.db
def test_unhandled_error_is_a_500_without_its_message(
    api_app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 3.1, 3.6, S-18): an unhandled error is 500 internal_error without its
    # message, a stack trace or a file path; the log has ONE ERROR record with the class name
    # and the stack frames, never the message.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = new_marker()
    add_raising_route(api_app, RuntimeError(f"boom {marker}"))

    response = client.get(TEST_ROUTE)

    assert_error(response, 500, "internal_error")
    assert response.json()["error"]["details"] == []
    assert marker not in response.text
    # No stack trace and no file path in the answer.
    assert "Traceback" not in response.text
    assert ".py" not in response.text
    # The log: one ERROR record that names the class, and never the message.
    assert marker not in caplog.text
    error_records = records_at(caplog, logging.ERROR)
    assert len(error_records) == 1
    assert "RuntimeError" in error_records[0].getMessage()
    # The stack frames are there, so the place of the error can be found.
    assert "raise_it" in error_records[0].getMessage()


@pytest.mark.db
def test_unhandled_database_error_does_not_log_its_parameters(
    api_app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 6.5): str() of a SQLAlchemy error holds the statement and its parameters,
    # so neither may reach the log or the answer; only the class name does.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = new_marker()
    # Built like a real driver error: a statement, its parameters and the
    # driver's own exception. str() of it contains the marker.
    error = sqlalchemy.exc.IntegrityError(SQL_TEXT, {"e": marker}, Exception("x"))
    assert marker in str(error)
    add_raising_route(api_app, error)

    response = client.get(TEST_ROUTE)

    assert_error(response, 500, "internal_error")
    assert marker not in response.text
    assert marker not in caplog.text
    assert "INSERT INTO" not in caplog.text
    error_records = records_at(caplog, logging.ERROR)
    assert len(error_records) == 1
    assert "IntegrityError" in error_records[0].getMessage()


@pytest.mark.db
def test_an_error_inside_a_real_endpoint_is_the_same_500(
    api_app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 3.1, 3.6, S-18): nothing unhandled leaves the
    # application, wherever it was raised. Here a real endpoint (GET /health)
    # fails inside one of its own dependencies; the answer is the same 500
    # internal_error, without the error's message, a stack trace or a file
    # path, and the log has one ERROR record without the message.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = new_marker()

    def broken_clock() -> datetime:
        raise RuntimeError(f"the clock broke {marker}")

    # GET /health asks for the request time; this puts a failing one in its place.
    api_app.dependency_overrides[get_now] = broken_clock

    response = client.get(api_url("/health"))

    assert_error(response, 500, "internal_error")
    assert response.json()["error"]["details"] == []
    assert marker not in response.text
    assert "RuntimeError" not in response.text
    assert "Traceback" not in response.text
    assert ".py" not in response.text
    assert marker not in caplog.text
    error_records = records_at(caplog, logging.ERROR)
    assert len(error_records) == 1
    assert "RuntimeError" in error_records[0].getMessage()


# ---------------------------------------------------------------------
# Handled database errors: 503, and the same care in the log
# ---------------------------------------------------------------------
@pytest.mark.db
def test_operational_error_is_503_and_is_logged_safely(
    api_app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 3.1, 6.5): a handled database error is 503 database_unavailable and is
    # logged as ONE WARNING with the class name only, never the statement or its parameters.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = new_marker()
    error = sqlalchemy.exc.OperationalError(SQL_TEXT, {"e": marker}, Exception("x"))
    assert marker in str(error)
    add_raising_route(api_app, error)

    response = client.get(TEST_ROUTE)

    assert_error(response, 503, "database_unavailable")
    assert response.json()["error"]["details"] == []
    assert marker not in response.text
    assert marker not in caplog.text
    assert "INSERT INTO" not in caplog.text
    warning_records = records_at(caplog, logging.WARNING)
    assert len(warning_records) == 1
    assert "OperationalError" in warning_records[0].getMessage()
    # A handled error: nothing is logged as an ERROR.
    assert records_at(caplog, logging.ERROR) == []


@pytest.mark.db
def test_pool_timeout_is_503(api_app: FastAPI, client: TestClient) -> None:
    # Rule (contract 3.1): sqlalchemy.exc.TimeoutError (the connection pool is exhausted) is
    # 503 database_unavailable.
    # SQLAlchemy's own TimeoutError: no pooled connection became free in time.
    add_raising_route(api_app, sqlalchemy.exc.TimeoutError("pool exhausted"))

    response = client.get(TEST_ROUTE)

    assert_error(response, 503, "database_unavailable")


@pytest.mark.db
def test_interface_error_is_503(api_app: FastAPI, client: TestClient) -> None:
    # Rule (contract 3.1): sqlalchemy.exc.InterfaceError is 503 database_unavailable.
    add_raising_route(api_app, sqlalchemy.exc.InterfaceError("SELECT 1", {}, Exception("x")))

    response = client.get(TEST_ROUTE)

    assert_error(response, 503, "database_unavailable")


@pytest.mark.db
def test_pythons_own_timeout_error_is_not_mistaken_for_a_database_error(
    api_app: FastAPI, client: TestClient
) -> None:
    # Rule (contract 3.1): only SQLAlchemy's TimeoutError means "database"; Python's built-in
    # TimeoutError is any other exception, a 500.
    # The built-in TimeoutError is a different class with the same name.
    add_raising_route(api_app, TimeoutError("something else timed out"))

    response = client.get(TEST_ROUTE)

    assert_error(response, 500, "internal_error")


# ---------------------------------------------------------------------
# describe_exception: the only text about an exception that may be logged
# ---------------------------------------------------------------------
def test_describe_exception_is_the_class_name_only() -> None:
    # Rule (contract 3.1): describe_exception returns the class name and never the message.
    marker = new_marker()

    assert describe_exception(RuntimeError(f"secret-text {marker}")) == "RuntimeError"


def test_describe_exception_adds_the_sqlstate_of_a_database_error() -> None:
    # Rule (contract 3.1): for a DBAPIError the text also has "sqlstate=", and nothing of the
    # statement or its parameters.
    marker = new_marker()
    error = sqlalchemy.exc.OperationalError(SQL_TEXT, {"e": marker}, Exception("x"))

    description = describe_exception(error)

    assert description.startswith("OperationalError")
    assert "sqlstate" in description
    assert "INSERT" not in description
    assert marker not in description


def test_describe_exception_shows_a_real_sqlstate_and_nothing_else_of_the_driver_error() -> None:
    # Rule (contract 3.1): the SQLSTATE is taken from the driver error's "sqlstate" attribute;
    # the driver's message is not used.
    marker = new_marker()

    class DriverError(Exception):
        """Stands for the driver's exception: psycopg keeps the code in ".sqlstate"."""

        sqlstate = "23505"

    error = sqlalchemy.exc.IntegrityError(SQL_TEXT, {"e": marker}, DriverError(marker))

    assert describe_exception(error) == "IntegrityError sqlstate=23505"


def test_describe_exception_does_not_trust_an_odd_sqlstate() -> None:
    # Rule (contract 3.1, 6.5): the text may hold the class name and a SQLSTATE and nothing
    # else, so a "sqlstate" that is not a five-character code is not written out. (The
    # contract does not spell this case out; the test follows its rule that nothing else of an
    # exception may be logged.)
    marker = new_marker()

    class DriverError(Exception):
        sqlstate = marker  # not five digits or capital letters

    error = sqlalchemy.exc.IntegrityError(SQL_TEXT, {}, DriverError("x"))

    assert marker not in describe_exception(error)


# ---------------------------------------------------------------------
# The logged path
# ---------------------------------------------------------------------
def request_line_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the "METHOD path -> status" records written by the HTTP middleware."""
    return [
        record
        for record in caplog.records
        if record.name == "app.main" and " -> " in record.getMessage()
    ]


@pytest.mark.db
def test_control_characters_in_a_path_do_not_reach_the_log(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 3.3): the logged path went through safe_path, so an ESC character or a
    # line break in the URL never reaches the log.
    caplog.set_level(logging.DEBUG, logger="app")

    # %1b is the ESC character, %0A a line break. The framework decodes them
    # before our code sees the path.
    response = client.get("/api/v1/x%1b%5B31m%0Ay")

    assert_error(response, 404, "not_found")
    records = request_line_records(caplog)
    assert len(records) == 1
    message = records[0].getMessage()
    assert "\x1b" not in message
    assert "\n" not in message
    assert "\r" not in message
    assert message.startswith("GET /api/v1/x")
    assert "404" in message


@pytest.mark.db
def test_a_very_long_path_is_cut_in_the_log(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 3.3): a logged path is cut at 200 characters.
    caplog.set_level(logging.DEBUG, logger="app")

    response = client.get("/api/v1/" + "a" * 5000)

    assert_error(response, 404, "not_found")
    records = request_line_records(caplog)
    assert len(records) == 1
    assert len(records[0].getMessage()) < 400


@pytest.mark.db
def test_the_query_string_is_not_logged(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Rule (contract 3.6, 6.5): the request line holds method, path, status and duration only;
    # the query string is never logged.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = new_marker()

    response = client.get(api_url("/health"), params={"token": marker})

    assert response.status_code == 200
    assert len(request_line_records(caplog)) == 1
    assert marker not in caplog.text


def test_safe_path_leaves_an_ordinary_path_unchanged() -> None:
    # Rule (contract 3.3): safe_path returns an ordinary path unchanged.
    assert safe_path("/api/v1/health") == "/api/v1/health"
    assert safe_path("/api/v1/users/notification-settings") == "/api/v1/users/notification-settings"


def test_safe_path_returns_printable_ascii_only() -> None:
    # Rule (contract 3.3): after safe_path a text is printable ASCII with no control character
    # and no line break.
    # ESC, a line break, a carriage return, a space, a non-ASCII letter and a
    # right-to-left mark.
    unsafe = "/api/v1/x\x1b[31m\n\ry z\u00e9\u200f"

    result = safe_path(unsafe)

    assert result.isascii()
    assert all(0x21 <= ord(character) <= 0x7E for character in result)
    assert result.startswith("/api/v1/x%1B%5B31m%0A%0D")


def test_safe_path_survives_text_that_cannot_be_encoded() -> None:
    # Rule (contract 3.3): safe_path quotes with errors="replace", so a text that cannot be
    # encoded does not raise.
    # A lone surrogate cannot be written as UTF-8; it must not raise.
    result = safe_path("/api/v1/\ud800")

    assert result.isascii()


def test_safe_path_cuts_at_200_characters() -> None:
    # Rule (contract 3.3): the result of safe_path is at most 200 characters.
    assert len(safe_path("/" + "a" * 299)) == 200
    # Also when the percent form is what makes it long.
    assert len(safe_path("/" + " " * 299)) == 200
