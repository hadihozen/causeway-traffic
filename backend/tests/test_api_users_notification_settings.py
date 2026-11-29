"""GET and PUT /api/v1/users/notification-settings: the alert switches of the signed-in user.

What is checked here:
- GET with no stored row returns the defaults (every alert off, no
  threshold, updated_at null) and creates no row;
- PUT creates the row on first use and replaces the five values afterwards;
  there is never more than one row per user;
- the upsert sets updated_at itself (docs/database_design.md, section 12.3);
- the two CHECK constraints of the table are never the first line of
  defence: "threshold alert on" without a number, and a number outside
  1 to 600, are refused with a 422 and nothing is written;
- the switches are strict booleans and the minutes a strict whole number:
  "yes", 1, "5", 5.0 and true-as-minutes are each a 422;
- push_token is never accepted, never written and never returned;
- a guest may use both endpoints; two users have two independent rows.

How the tests are built (contract, section 9.3):
- Users come from the fixture "make_access_user" (a factory row plus a
  directly signed token), so no auth endpoint is involved.
- Rows inserted by the test are committed before the first request. The
  commit only ends a savepoint; conftest.py rolls everything back afterwards.
- Stored rows are read with a fresh SELECT (stored_rows()).
- PostgreSQL's now() does not move inside one test, so "updated_at was set"
  is proved by storing an old value first and finding it gone afterwards.
"""

import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import NotificationSetting
from tests.api_fixtures import ApiUser, api_url, assert_error
from tests.factories import make_notification_setting

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

SETTINGS_URL: str = api_url("/users/notification-settings")

# A moment clearly in the past, stored in updated_at before a request.
OLD: datetime = datetime(2020, 1, 1, tzinfo=UTC)

# What GET answers while the user has stored nothing (contract, section 4.3).
DEFAULTS: dict[str, Any] = {
    "high_congestion_enabled": False,
    "wait_threshold_enabled": False,
    "wait_threshold_minutes": None,
    "weather_enabled": False,
    "holiday_surge_enabled": False,
    "updated_at": None,
}

# A complete, valid body. Every switch differs from the column default
# (false), so a value that was not stored cannot be missed.
FULL_BODY: dict[str, Any] = {
    "high_congestion_enabled": True,
    "wait_threshold_enabled": True,
    "wait_threshold_minutes": 45,
    "weather_enabled": True,
    "holiday_surge_enabled": True,
}

# A second complete body in which every value differs from FULL_BODY.
OTHER_BODY: dict[str, Any] = {
    "high_congestion_enabled": False,
    "wait_threshold_enabled": False,
    "wait_threshold_minutes": None,
    "weather_enabled": False,
    "holiday_surge_enabled": False,
}

SWITCHES: tuple[str, ...] = (
    "high_congestion_enabled",
    "wait_threshold_enabled",
    "weather_enabled",
    "holiday_surge_enabled",
)

# The fixture "make_access_user" is a function; this is its type for the hints.
MakeAccessUser = Callable[..., ApiUser]
# The same for the Phase 2 fixture "expect_violation" (see conftest.py).
ExpectViolation = Callable[..., AbstractContextManager[None]]


def stored_rows(db_session: Session, user_id: uuid.UUID) -> list[NotificationSetting]:
    """Read this user's notification_settings rows with a fresh SELECT (none or one)."""
    db_session.expire_all()
    statement = select(NotificationSetting).where(NotificationSetting.user_id == user_id)
    return list(db_session.execute(statement).scalars())


def stored_row(db_session: Session, user_id: uuid.UUID) -> NotificationSetting:
    """Return this user's one stored row; fail the test when there is not exactly one."""
    rows = stored_rows(db_session, user_id)
    assert len(rows) == 1, f"expected one notification_settings row, found {len(rows)}"
    return rows[0]


def count_all_rows(db_session: Session) -> int:
    """Count the rows of notification_settings, whoever they belong to."""
    return db_session.execute(select(func.count()).select_from(NotificationSetting)).scalar_one()


def body_with(**changes: Any) -> dict[str, Any]:
    """Return FULL_BODY with some keys replaced."""
    return {**FULL_BODY, **changes}


def body_without(key: str) -> dict[str, Any]:
    """Return FULL_BODY with one key left out."""
    return {name: value for name, value in FULL_BODY.items() if name != key}


def assert_row_matches_body(row: NotificationSetting, body: dict[str, Any]) -> None:
    """Compare a stored row with the body that was sent, column by column."""
    assert row.high_congestion_enabled is body["high_congestion_enabled"]
    assert row.wait_threshold_enabled is body["wait_threshold_enabled"]
    assert row.wait_threshold_minutes == body["wait_threshold_minutes"]
    assert row.weather_enabled is body["weather_enabled"]
    assert row.holiday_surge_enabled is body["holiday_surge_enabled"]


# ---------------------------------------------------------------------
# GET with nothing stored
# ---------------------------------------------------------------------
def test_get_without_a_row_returns_the_defaults_and_creates_no_row(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3; docs/database_design.md 4.1): GET with no stored row answers 200
    # with every switch false, no threshold and updated_at null, and creates no row.
    user = make_access_user()

    response = client.get(SETTINGS_URL, headers=user.headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body == DEFAULTS
    # Spelled out once more, because these are the honest defaults: nothing
    # is switched on for the user, and no number of minutes is invented.
    assert all(body[switch] is False for switch in SWITCHES)
    assert body["wait_threshold_minutes"] is None
    assert body["updated_at"] is None
    assert stored_rows(db_session, user.id) == []
    # Asking twice still writes nothing.
    shown_again = client.get(SETTINGS_URL, headers=user.headers)
    assert shown_again.json() == DEFAULTS
    assert stored_rows(db_session, user.id) == []


# ---------------------------------------------------------------------
# PUT creates and replaces
# ---------------------------------------------------------------------
def test_put_creates_the_row_and_get_returns_it(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.11, 4.3): the first PUT creates the row and answers 200 with the stored
    # values; a following GET returns the same.
    user = make_access_user()

    response = client.put(SETTINGS_URL, json=FULL_BODY, headers=user.headers)

    # 200, not 201: the resource "my settings" always exists for the app.
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == set(DEFAULTS)
    assert {key: body[key] for key in FULL_BODY} == FULL_BODY
    assert body["updated_at"] is not None

    row = stored_row(db_session, user.id)
    assert_row_matches_body(row, FULL_BODY)
    assert datetime.fromisoformat(body["updated_at"]) == row.updated_at

    # GET returns exactly what PUT answered.
    shown = client.get(SETTINGS_URL, headers=user.headers)
    assert shown.status_code == 200, shown.text
    assert shown.json() == body


def test_a_second_put_replaces_the_values_and_there_is_still_one_row(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a PUT replaces all five values and there is never more than one row
    # per user.
    user = make_access_user()
    rows_before = count_all_rows(db_session)

    first = client.put(SETTINGS_URL, json=FULL_BODY, headers=user.headers)
    assert first.status_code == 200, first.text
    assert count_all_rows(db_session) == rows_before + 1

    second = client.put(SETTINGS_URL, json=OTHER_BODY, headers=user.headers)
    assert second.status_code == 200, second.text
    assert {key: second.json()[key] for key in OTHER_BODY} == OTHER_BODY
    assert_row_matches_body(stored_row(db_session, user.id), OTHER_BODY)

    # Two PUTs, one row, and GET shows the second one.
    assert count_all_rows(db_session) == rows_before + 1
    shown = client.get(SETTINGS_URL, headers=user.headers).json()
    assert {key: shown[key] for key in OTHER_BODY} == OTHER_BODY
    # The row exists now, so GET no longer answers with the default null.
    assert shown["updated_at"] is not None


def test_an_identical_second_put_is_not_an_error(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a second identical PUT is not an error.
    user = make_access_user()

    first = client.put(SETTINGS_URL, json=FULL_BODY, headers=user.headers)
    second = client.put(SETTINGS_URL, json=FULL_BODY, headers=user.headers)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert_row_matches_body(stored_row(db_session, user.id), FULL_BODY)


def test_the_upsert_sets_updated_at_itself(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (docs/database_design.md 12.3; contract 3.11): the upsert sets updated_at itself.
    # An old value is stored first and must be gone afterwards (contract 9.3, rule 3).
    user = make_access_user()
    # The row exists already, with an old updated_at. An upsert whose UPDATE
    # part forgot the column would leave this value in place.
    make_notification_setting(db_session, user_id=user.id, updated_at=OLD)
    db_session.commit()
    assert stored_row(db_session, user.id).updated_at == OLD

    response = client.put(SETTINGS_URL, json=FULL_BODY, headers=user.headers)

    assert response.status_code == 200, response.text
    row = stored_row(db_session, user.id)
    assert row.updated_at != OLD
    # The answer shows the stored value, not the old one.
    answered = datetime.fromisoformat(response.json()["updated_at"])
    assert answered != OLD
    assert answered == row.updated_at
    assert_row_matches_body(row, FULL_BODY)


def test_get_shows_a_row_that_was_stored_earlier(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): GET returns the stored values, and reading writes nothing.
    user = make_access_user()
    make_notification_setting(
        db_session,
        user_id=user.id,
        weather_enabled=True,
        wait_threshold_minutes=90,
        updated_at=OLD,
    )
    db_session.commit()

    response = client.get(SETTINGS_URL, headers=user.headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["high_congestion_enabled"] is False
    assert body["wait_threshold_enabled"] is False
    assert body["wait_threshold_minutes"] == 90
    assert body["weather_enabled"] is True
    assert body["holiday_surge_enabled"] is False
    assert datetime.fromisoformat(body["updated_at"]) == OLD
    # Reading does not write: the old timestamp is still there.
    assert stored_row(db_session, user.id).updated_at == OLD


# ---------------------------------------------------------------------
# The waiting-time threshold
# ---------------------------------------------------------------------
def test_threshold_alert_on_without_minutes_is_a_422_and_nothing_is_written(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): wait_threshold_enabled true with wait_threshold_minutes null is a
    # 422, so ck_notification_settings_threshold_set is never the first line of defence.
    user = make_access_user()

    # ck_notification_settings_threshold_set would refuse this row. The
    # request must be refused before the database is asked.
    response = client.put(
        SETTINGS_URL,
        json=body_with(wait_threshold_enabled=True, wait_threshold_minutes=None),
        headers=user.headers,
    )

    assert_error(response, 422, "validation_error")
    assert len(response.json()["error"]["details"]) >= 1
    assert stored_rows(db_session, user.id) == []


@pytest.mark.parametrize(
    "minutes",
    [
        # Outside ck_notification_settings_wait_threshold_range (1 to 600).
        pytest.param(0, id="0"),
        pytest.param(601, id="601"),
        pytest.param(-5, id="negative"),
        # More than a SMALLINT column can hold: still a 422, never a database error.
        pytest.param(40000, id="above-smallint"),
        # Not a JSON whole number (the field is a strict integer).
        pytest.param("abc", id="text-abc"),
        pytest.param("5", id="text-5"),
        pytest.param(5.0, id="float-5.0"),
        pytest.param(5.5, id="float-5.5"),
        pytest.param(True, id="true"),
        pytest.param([30], id="a-list"),
    ],
)
def test_bad_threshold_minutes_are_a_422_and_nothing_is_written(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    minutes: Any,
) -> None:
    # Rule (contract 3.10): wait_threshold_minutes is a strict whole number from 1 to 600 (the
    # range of ck_notification_settings_wait_threshold_range). A number outside it, a text, a
    # float or a boolean is a 422.
    user = make_access_user()

    response = client.put(
        SETTINGS_URL, json=body_with(wait_threshold_minutes=minutes), headers=user.headers
    )

    assert_error(response, 422, "validation_error")
    assert stored_rows(db_session, user.id) == []


@pytest.mark.parametrize("minutes", [1, 600])
def test_the_ends_of_the_threshold_range_are_accepted(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser, minutes: int
) -> None:
    # Rule (contract 3.10): both ends of the range, 1 and 600, are accepted and stored.
    user = make_access_user()

    response = client.put(
        SETTINGS_URL, json=body_with(wait_threshold_minutes=minutes), headers=user.headers
    )

    assert response.status_code == 200, response.text
    assert response.json()["wait_threshold_minutes"] == minutes
    assert stored_row(db_session, user.id).wait_threshold_minutes == minutes


def test_threshold_alert_off_with_a_number_is_stored_as_sent(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): wait_threshold_enabled false with a number is allowed and the
    # number is kept.
    user = make_access_user()
    body = body_with(wait_threshold_enabled=False, wait_threshold_minutes=30)

    response = client.put(SETTINGS_URL, json=body, headers=user.headers)

    # A switched-off alert keeps its number, so switching it on again later
    # does not lose what the user chose.
    assert response.status_code == 200, response.text
    assert response.json()["wait_threshold_enabled"] is False
    assert response.json()["wait_threshold_minutes"] == 30
    row = stored_row(db_session, user.id)
    assert row.wait_threshold_enabled is False
    assert row.wait_threshold_minutes == 30
    shown = client.get(SETTINGS_URL, headers=user.headers).json()
    assert shown["wait_threshold_minutes"] == 30


def test_threshold_alert_off_without_a_number_is_accepted(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.10): the key wait_threshold_minutes is required but may be null while
    # the threshold alert is off.
    user = make_access_user()
    body = body_with(wait_threshold_enabled=False, wait_threshold_minutes=None)

    response = client.put(SETTINGS_URL, json=body, headers=user.headers)

    assert response.status_code == 200, response.text
    row = stored_row(db_session, user.id)
    assert row.wait_threshold_enabled is False
    assert row.wait_threshold_minutes is None


@pytest.mark.parametrize(
    ("minutes", "allowed"),
    [
        pytest.param(0, False, id="0-refused"),
        pytest.param(1, True, id="1-accepted"),
        pytest.param(600, True, id="600-accepted"),
        pytest.param(601, False, id="601-refused"),
    ],
)
def test_the_api_and_the_table_draw_the_threshold_range_at_the_same_place(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    expect_violation: ExpectViolation,
    minutes: int,
    allowed: bool,
) -> None:
    # Rule (contract 3.10): the range of wait_threshold_minutes in the request
    # schema is the range of ck_notification_settings_wait_threshold_range.
    # The same number is offered to the table (one user) and to the API
    # (another user); both must give the same verdict at both ends.
    table_user = make_access_user()
    api_user = make_access_user()

    if allowed:
        make_notification_setting(db_session, user_id=table_user.id, wait_threshold_minutes=minutes)
    else:
        with expect_violation("ck_notification_settings_wait_threshold_range"):
            make_notification_setting(
                db_session, user_id=table_user.id, wait_threshold_minutes=minutes
            )
    db_session.commit()

    response = client.put(
        SETTINGS_URL, json=body_with(wait_threshold_minutes=minutes), headers=api_user.headers
    )

    if allowed:
        assert response.status_code == 200, response.text
        assert stored_row(db_session, api_user.id).wait_threshold_minutes == minutes
        assert stored_row(db_session, table_user.id).wait_threshold_minutes == minutes
    else:
        assert_error(response, 422, "validation_error")
        assert stored_rows(db_session, api_user.id) == []
        assert stored_rows(db_session, table_user.id) == []


def test_the_api_and_the_table_both_refuse_an_enabled_threshold_without_minutes(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    expect_violation: ExpectViolation,
) -> None:
    # Rule (contract 4.3): "threshold alert on" needs a number. The table
    # says so with ck_notification_settings_threshold_set; the API says the
    # same thing first, with a 422 that names the reason.
    table_user = make_access_user()
    api_user = make_access_user()

    with expect_violation("ck_notification_settings_threshold_set"):
        make_notification_setting(
            db_session,
            user_id=table_user.id,
            wait_threshold_enabled=True,
            wait_threshold_minutes=None,
        )
    db_session.commit()

    response = client.put(
        SETTINGS_URL,
        json=body_with(wait_threshold_enabled=True, wait_threshold_minutes=None),
        headers=api_user.headers,
    )

    assert_error(response, 422, "validation_error")
    assert stored_rows(db_session, api_user.id) == []
    assert stored_rows(db_session, table_user.id) == []


# ---------------------------------------------------------------------
# Strict booleans, required keys, unknown keys
# ---------------------------------------------------------------------
@pytest.mark.parametrize("switch", SWITCHES)
@pytest.mark.parametrize(
    "value",
    [
        pytest.param("yes", id="text-yes"),
        pytest.param("true", id="text-true"),
        pytest.param(1, id="number-1"),
        pytest.param(0, id="number-0"),
        pytest.param(None, id="null"),
    ],
)
def test_a_switch_that_is_not_a_json_boolean_is_a_422(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    switch: str,
    value: Any,
) -> None:
    # Rule (contract 3.10): every switch is a StrictBool. Only a JSON true or false is
    # accepted; "yes", "true", 1, 0 and null are each a 422.
    user = make_access_user()

    response = client.put(SETTINGS_URL, json=body_with(**{switch: value}), headers=user.headers)

    assert_error(response, 422, "validation_error")
    assert stored_rows(db_session, user.id) == []


@pytest.mark.parametrize("key", list(FULL_BODY))
def test_a_missing_key_is_a_422(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser, key: str
) -> None:
    # Rule (contract 3.10): a PUT replaces the whole resource, so all five keys are required.
    user = make_access_user()

    response = client.put(SETTINGS_URL, json=body_without(key), headers=user.headers)

    assert_error(response, 422, "validation_error")
    assert stored_rows(db_session, user.id) == []


def test_an_unknown_key_is_a_422(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.5): the request schemas forbid unknown keys (extra="forbid").
    user = make_access_user()

    response = client.put(
        SETTINGS_URL, json=body_with(user_id=str(uuid.uuid4())), headers=user.headers
    )

    assert_error(response, 422, "validation_error")
    assert stored_rows(db_session, user.id) == []


def test_a_refused_put_leaves_a_stored_row_unchanged(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a refused PUT writes nothing, also when a row exists already.
    user = make_access_user()
    make_notification_setting(db_session, user_id=user.id, weather_enabled=True, updated_at=OLD)
    db_session.commit()

    response = client.put(
        SETTINGS_URL, json=body_with(wait_threshold_minutes=601), headers=user.headers
    )

    assert_error(response, 422, "validation_error")
    row = stored_row(db_session, user.id)
    assert row.weather_enabled is True
    assert row.high_congestion_enabled is False
    assert row.updated_at == OLD


# ---------------------------------------------------------------------
# push_token: never accepted, never written, never returned
# ---------------------------------------------------------------------
def test_push_token_in_the_body_is_a_422_and_the_column_stays_null(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.10; architecture decision 14): push_token is never accepted. Sending it
    # is a 422, the column stays NULL and no answer has such a key.
    user = make_access_user()
    # A valid PUT first, so that there is a row whose push_token can be read.
    stored = client.put(SETTINGS_URL, json=FULL_BODY, headers=user.headers)
    assert stored.status_code == 200, stored.text
    assert "push_token" not in stored.json()
    assert stored_row(db_session, user.id).push_token is None

    # Built at run time: it is only a text that would be easy to find if it
    # were stored or echoed. It is not a real device token.
    marker = f"token-{uuid.uuid4().hex}"
    response = client.put(SETTINGS_URL, json=body_with(push_token=marker), headers=user.headers)

    assert_error(response, 422, "validation_error")
    # The refused value is not echoed in the error either.
    assert marker not in response.text
    row = stored_row(db_session, user.id)
    assert row.push_token is None
    assert_row_matches_body(row, FULL_BODY)
    shown_after = client.get(SETTINGS_URL, headers=user.headers)
    assert "push_token" not in shown_after.json()


def test_a_put_never_writes_or_returns_the_push_token_column(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.10, 3.11): push_token is never written and never returned. The upsert
    # leaves the column alone.
    user = make_access_user()
    # No code of the API writes this column. The test puts a value there by
    # hand to show that an upsert leaves the column alone and that neither
    # endpoint ever sends it out.
    marker = f"token-{uuid.uuid4().hex}"
    make_notification_setting(db_session, user_id=user.id, push_token=marker, updated_at=OLD)
    db_session.commit()

    shown = client.get(SETTINGS_URL, headers=user.headers)
    stored = client.put(SETTINGS_URL, json=FULL_BODY, headers=user.headers)

    assert shown.status_code == 200, shown.text
    assert stored.status_code == 200, stored.text
    for response in (shown, stored):
        assert "push_token" not in response.json()
        assert marker not in response.text
    row = stored_row(db_session, user.id)
    assert row.push_token == marker
    # The PUT itself did run: the five values and updated_at were replaced.
    assert_row_matches_body(row, FULL_BODY)
    assert row.updated_at != OLD


# ---------------------------------------------------------------------
# Who may use it
# ---------------------------------------------------------------------
def test_a_guest_may_read_and_store_settings(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a guest may use both endpoints.
    guest = make_access_user(guest=True)

    before = client.get(SETTINGS_URL, headers=guest.headers)
    stored = client.put(SETTINGS_URL, json=FULL_BODY, headers=guest.headers)
    after = client.get(SETTINGS_URL, headers=guest.headers)

    assert before.status_code == 200, before.text
    assert before.json() == DEFAULTS
    assert stored.status_code == 200, stored.text
    assert after.status_code == 200, after.text
    assert after.json() == stored.json()
    assert_row_matches_body(stored_row(db_session, guest.id), FULL_BODY)


def test_get_without_a_token_is_refused(client: TestClient) -> None:
    # Rule (contract 4): GET without an Authorization header is 401 not_authenticated.
    response = client.get(SETTINGS_URL)

    assert_error(response, 401, "not_authenticated")


def test_put_without_a_token_is_refused_and_writes_nothing(
    client: TestClient, db_session: Session
) -> None:
    # Rule (contract 4): PUT without an Authorization header is 401 not_authenticated and no
    # row is created.
    rows_before = count_all_rows(db_session)

    # A valid body, so the only thing wrong with the request is the missing token.
    response = client.put(SETTINGS_URL, json=FULL_BODY)

    assert_error(response, 401, "not_authenticated")
    assert count_all_rows(db_session) == rows_before


def test_two_users_have_two_independent_rows(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): the row key is always the token's user, so two users have two rows
    # and one user's PUT never touches the other row.
    first = make_access_user()
    second = make_access_user()

    first_put = client.put(SETTINGS_URL, json=FULL_BODY, headers=first.headers)
    second_put = client.put(SETTINGS_URL, json=OTHER_BODY, headers=second.headers)
    assert first_put.status_code == 200, first_put.text
    assert second_put.status_code == 200, second_put.text

    # Each token reads its own settings.
    first_shown = client.get(SETTINGS_URL, headers=first.headers).json()
    second_shown = client.get(SETTINGS_URL, headers=second.headers).json()
    assert {key: first_shown[key] for key in FULL_BODY} == FULL_BODY
    assert {key: second_shown[key] for key in OTHER_BODY} == OTHER_BODY

    # Mark the second user's row with an old timestamp, then let the first
    # user write again: the second row must not be touched by that request.
    db_session.execute(
        update(NotificationSetting)
        .where(NotificationSetting.user_id == second.id)
        .values(updated_at=OLD)
    )
    db_session.commit()

    again = client.put(SETTINGS_URL, json=OTHER_BODY, headers=first.headers)

    assert again.status_code == 200, again.text
    assert_row_matches_body(stored_row(db_session, first.id), OTHER_BODY)
    untouched = stored_row(db_session, second.id)
    assert_row_matches_body(untouched, OTHER_BODY)
    assert untouched.updated_at == OLD
