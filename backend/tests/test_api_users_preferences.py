"""GET and PUT /api/v1/users/preferences: the onboarding answers of the signed-in user.

What is checked here:
- GET with no stored row returns the defaults (nothing answered,
  onboarding_completed false, updated_at null) and creates no row;
- PUT creates the row on first use and replaces every column afterwards,
  null included; there is never more than one row per user;
- the checkpoint is named by its code and stored as locations.id;
- the upsert sets updated_at itself (docs/database_design.md, section 12.3);
- every value the CHECK constraints would refuse is refused earlier, with a
  422, and nothing is written; only a JSON true / false is a boolean;
- a well-formed code that names no checkpoint is a 422 of type
  "unknown_checkpoint";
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

from app.models import UserPreference, vocab
from tests.api_fixtures import ApiUser, api_url, assert_error
from tests.factories import get_location, make_user_preference

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

PREFERENCES_URL: str = api_url("/users/preferences")

# A moment clearly in the past, stored in updated_at before a request.
OLD: datetime = datetime(2020, 1, 1, tzinfo=UTC)

# What GET answers while the user has stored nothing (contract, section 4.3).
DEFAULTS: dict[str, Any] = {
    "commuter_type": None,
    "usual_direction": None,
    "preferred_checkpoint_code": None,
    "usual_travel_period": None,
    "onboarding_completed": False,
    "updated_at": None,
}

# A complete, valid body. Its values differ from what the factory
# make_user_preference() stores, so a replaced column cannot be missed.
FULL_BODY: dict[str, Any] = {
    "commuter_type": "frequent_traveller",
    "usual_direction": "MY_TO_SG",
    "preferred_checkpoint_code": "TUAS",
    "usual_travel_period": "evening",
    "onboarding_completed": True,
}

# A second complete body in which every value differs from FULL_BODY.
OTHER_BODY: dict[str, Any] = {
    "commuter_type": "tourist",
    "usual_direction": "SG_TO_MY",
    "preferred_checkpoint_code": "JB_CIQ",
    "usual_travel_period": "varies",
    "onboarding_completed": False,
}

# Every answer back to "not answered".
EMPTY_BODY: dict[str, Any] = {
    "commuter_type": None,
    "usual_direction": None,
    "preferred_checkpoint_code": None,
    "usual_travel_period": None,
    "onboarding_completed": False,
}

# The fixture "make_access_user" is a function; this is its type for the hints.
MakeAccessUser = Callable[..., ApiUser]
# The same for the Phase 2 fixture "expect_violation" (see conftest.py).
ExpectViolation = Callable[..., AbstractContextManager[None]]

# The three answers that are limited to a fixed list, each with the tuple of
# app/models/vocab.py that the CHECK constraint of the table is built from,
# and the name of that constraint.
VOCABULARY_FIELDS: list[tuple[str, tuple[str, ...], str]] = [
    ("commuter_type", vocab.COMMUTER_TYPES, "ck_user_preferences_commuter_type"),
    ("usual_direction", vocab.DIRECTIONS, "ck_user_preferences_usual_direction"),
    (
        "usual_travel_period",
        vocab.USUAL_TRAVEL_PERIODS,
        "ck_user_preferences_usual_travel_period",
    ),
]

# Every (field, value) pair the table accepts.
VOCABULARY_VALUES: list[tuple[str, str]] = [
    (field, value) for field, values, _ in VOCABULARY_FIELDS for value in values
]


def stored_rows(db_session: Session, user_id: uuid.UUID) -> list[UserPreference]:
    """Read this user's user_preferences rows with a fresh SELECT (none or one)."""
    db_session.expire_all()
    statement = select(UserPreference).where(UserPreference.user_id == user_id)
    return list(db_session.execute(statement).scalars())


def stored_row(db_session: Session, user_id: uuid.UUID) -> UserPreference:
    """Return this user's one stored row; fail the test when there is not exactly one."""
    rows = stored_rows(db_session, user_id)
    assert len(rows) == 1, f"expected one user_preferences row, found {len(rows)}"
    return rows[0]


def count_all_rows(db_session: Session) -> int:
    """Count the rows of user_preferences, whoever they belong to."""
    return db_session.execute(select(func.count()).select_from(UserPreference)).scalar_one()


def body_with(**changes: Any) -> dict[str, Any]:
    """Return FULL_BODY with some keys replaced."""
    return {**FULL_BODY, **changes}


def body_without(key: str) -> dict[str, Any]:
    """Return FULL_BODY with one key left out."""
    return {name: value for name, value in FULL_BODY.items() if name != key}


def assert_row_matches_body(db_session: Session, row: UserPreference, body: dict[str, Any]) -> None:
    """Compare a stored row with the body that was sent, column by column."""
    assert row.commuter_type == body["commuter_type"]
    assert row.usual_direction == body["usual_direction"]
    assert row.usual_travel_period == body["usual_travel_period"]
    assert row.onboarding_completed is body["onboarding_completed"]
    code = body["preferred_checkpoint_code"]
    if code is None:
        assert row.preferred_location_id is None
    else:
        # The table stores the numeric id of the checkpoint the code names.
        assert row.preferred_location_id == get_location(db_session, code).id


# ---------------------------------------------------------------------
# GET with nothing stored
# ---------------------------------------------------------------------
def test_get_without_a_row_returns_the_defaults_and_creates_no_row(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): GET with no stored row answers 200 with the defaults (nothing
    # answered, onboarding_completed false, updated_at null) and creates no row.
    user = make_access_user()

    response = client.get(PREFERENCES_URL, headers=user.headers)

    assert response.status_code == 200, response.text
    assert response.json() == DEFAULTS
    assert stored_rows(db_session, user.id) == []
    # Asking twice still writes nothing.
    shown_again = client.get(PREFERENCES_URL, headers=user.headers)
    assert shown_again.json() == DEFAULTS
    assert stored_rows(db_session, user.id) == []


# ---------------------------------------------------------------------
# PUT creates and replaces
# ---------------------------------------------------------------------
def test_put_creates_the_row_with_every_value(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.11, 4.3): the first PUT creates the row and answers 200 (not 201) with
    # the stored values; a following GET returns the same.
    user = make_access_user()

    response = client.put(PREFERENCES_URL, json=FULL_BODY, headers=user.headers)

    # 200, not 201: the resource "my preferences" always exists for the app.
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == set(DEFAULTS)
    assert {key: body[key] for key in FULL_BODY} == FULL_BODY
    assert body["updated_at"] is not None

    row = stored_row(db_session, user.id)
    assert_row_matches_body(db_session, row, FULL_BODY)
    assert row.preferred_location_id == get_location(db_session, "TUAS").id
    assert datetime.fromisoformat(body["updated_at"]) == row.updated_at

    # GET returns exactly what PUT answered.
    shown = client.get(PREFERENCES_URL, headers=user.headers)
    assert shown.status_code == 200, shown.text
    assert shown.json() == body


@pytest.mark.parametrize("code", ["WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK"])
def test_every_checkpoint_code_round_trips(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser, code: str
) -> None:
    # Rule (contract 8): a checkpoint is named by its CODE. The table stores the matching
    # locations.id and the answer gives the code back.
    user = make_access_user()

    response = client.put(
        PREFERENCES_URL, json=body_with(preferred_checkpoint_code=code), headers=user.headers
    )

    assert response.status_code == 200, response.text
    assert response.json()["preferred_checkpoint_code"] == code
    expected_location_id = get_location(db_session, code).id
    assert stored_row(db_session, user.id).preferred_location_id == expected_location_id
    shown = client.get(PREFERENCES_URL, headers=user.headers).json()
    assert shown["preferred_checkpoint_code"] == code


def test_a_second_put_replaces_every_column_and_there_is_still_one_row(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a PUT replaces the whole resource, null included, and there is
    # never more than one row per user.
    user = make_access_user()
    rows_before = count_all_rows(db_session)

    first = client.put(PREFERENCES_URL, json=FULL_BODY, headers=user.headers)
    assert first.status_code == 200, first.text
    assert count_all_rows(db_session) == rows_before + 1

    # Other values in every column.
    second = client.put(PREFERENCES_URL, json=OTHER_BODY, headers=user.headers)
    assert second.status_code == 200, second.text
    assert {key: second.json()[key] for key in OTHER_BODY} == OTHER_BODY
    assert_row_matches_body(db_session, stored_row(db_session, user.id), OTHER_BODY)

    # And back to "not answered": null replaces a stored answer too.
    third = client.put(PREFERENCES_URL, json=EMPTY_BODY, headers=user.headers)
    assert third.status_code == 200, third.text
    assert {key: third.json()[key] for key in EMPTY_BODY} == EMPTY_BODY
    assert_row_matches_body(db_session, stored_row(db_session, user.id), EMPTY_BODY)

    # Three PUTs, one row.
    assert count_all_rows(db_session) == rows_before + 1
    shown = client.get(PREFERENCES_URL, headers=user.headers).json()
    assert {key: shown[key] for key in EMPTY_BODY} == EMPTY_BODY
    # The row exists now, so GET no longer answers with the default null.
    assert shown["updated_at"] is not None


def test_an_identical_second_put_is_not_an_error(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a second identical PUT is not an error.
    user = make_access_user()

    first = client.put(PREFERENCES_URL, json=FULL_BODY, headers=user.headers)
    second = client.put(PREFERENCES_URL, json=FULL_BODY, headers=user.headers)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert_row_matches_body(db_session, stored_row(db_session, user.id), FULL_BODY)


def test_the_upsert_sets_updated_at_itself(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (docs/database_design.md 12.3; contract 3.11): the upsert sets updated_at itself.
    # An old value is stored first and must be gone afterwards (contract 9.3, rule 3).
    user = make_access_user()
    # The row exists already, with an old updated_at. An upsert whose UPDATE
    # part forgot the column would leave this value in place.
    make_user_preference(db_session, user_id=user.id, updated_at=OLD)
    db_session.commit()
    assert stored_row(db_session, user.id).updated_at == OLD

    response = client.put(PREFERENCES_URL, json=FULL_BODY, headers=user.headers)

    assert response.status_code == 200, response.text
    row = stored_row(db_session, user.id)
    assert row.updated_at != OLD
    # The answer shows the stored value, not the old one.
    answered = datetime.fromisoformat(response.json()["updated_at"])
    assert answered != OLD
    assert answered == row.updated_at
    # The upsert replaced the factory's values as well.
    assert_row_matches_body(db_session, row, FULL_BODY)


def test_get_shows_a_row_that_was_stored_earlier(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): GET returns the stored row, with the checkpoint as its code, and
    # reading writes nothing.
    user = make_access_user()
    # The factory stores: daily_commuter, SG_TO_MY, WOODLANDS, morning, true.
    make_user_preference(db_session, user_id=user.id, updated_at=OLD)
    db_session.commit()

    response = client.get(PREFERENCES_URL, headers=user.headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["commuter_type"] == "daily_commuter"
    assert body["usual_direction"] == "SG_TO_MY"
    assert body["preferred_checkpoint_code"] == "WOODLANDS"
    assert body["usual_travel_period"] == "morning"
    assert body["onboarding_completed"] is True
    assert datetime.fromisoformat(body["updated_at"]) == OLD
    # Reading does not write: the old timestamp is still there.
    assert stored_row(db_session, user.id).updated_at == OLD


# ---------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "body",
    [
        # A value outside each vocabulary (the CHECK constraints of the table).
        pytest.param(body_with(commuter_type="astronaut"), id="commuter_type-unknown"),
        pytest.param(body_with(commuter_type="DAILY_COMMUTER"), id="commuter_type-upper-case"),
        pytest.param(body_with(usual_direction="NORTH"), id="usual_direction-unknown"),
        pytest.param(body_with(usual_direction="sg_to_my"), id="usual_direction-lower-case"),
        pytest.param(body_with(usual_travel_period="midnight"), id="usual_travel_period-unknown"),
        pytest.param(body_with(usual_travel_period=""), id="usual_travel_period-empty"),
        # A checkpoint code that does not have the form of a code.
        pytest.param(body_with(preferred_checkpoint_code="woodlands"), id="code-lower-case"),
        pytest.param(body_with(preferred_checkpoint_code=""), id="code-empty"),
        pytest.param(body_with(preferred_checkpoint_code="JB CIQ"), id="code-with-a-space"),
        pytest.param(body_with(preferred_checkpoint_code="A" * 21), id="code-21-characters"),
        pytest.param(body_with(preferred_checkpoint_code=1), id="code-numeric-id"),
        # PostgreSQL text cannot hold the NUL character. The pattern of the
        # schema must stop such a code: if it reached the look-up in the
        # table, the driver would refuse the statement and the answer would
        # be a 500 instead of a 422.
        pytest.param(body_with(preferred_checkpoint_code="TUAS\x00"), id="code-with-a-nul"),
        # Every key is required.
        pytest.param(body_without("commuter_type"), id="missing-commuter_type"),
        pytest.param(body_without("usual_direction"), id="missing-usual_direction"),
        pytest.param(body_without("preferred_checkpoint_code"), id="missing-code"),
        pytest.param(body_without("usual_travel_period"), id="missing-usual_travel_period"),
        pytest.param(body_without("onboarding_completed"), id="missing-onboarding_completed"),
        pytest.param({}, id="empty-object"),
        # Unknown keys are refused, also the ones that name real columns.
        pytest.param(body_with(preferred_location_id=1), id="extra-key-preferred_location_id"),
        pytest.param(body_with(user_id=str(uuid.uuid4())), id="extra-key-user_id"),
        pytest.param(body_with(updated_at="2020-01-01T00:00:00Z"), id="extra-key-updated_at"),
        # onboarding_completed is a strict boolean: only JSON true / false.
        pytest.param(body_with(onboarding_completed="yes"), id="onboarding-text-yes"),
        pytest.param(body_with(onboarding_completed="true"), id="onboarding-text-true"),
        pytest.param(body_with(onboarding_completed="maybe"), id="onboarding-text-maybe"),
        pytest.param(body_with(onboarding_completed=1), id="onboarding-number-1"),
        pytest.param(body_with(onboarding_completed=0), id="onboarding-number-0"),
        pytest.param(body_with(onboarding_completed=None), id="onboarding-null"),
    ],
)
def test_put_with_a_bad_body_is_a_422_and_nothing_is_written(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    body: dict[str, Any],
) -> None:
    # Rule (contract 3.10): only the listed vocabulary values, a well-formed checkpoint code,
    # all five keys present, no unknown key, and only a JSON true or false for
    # onboarding_completed. Everything else is a 422 and nothing is written.
    user = make_access_user()

    response = client.put(PREFERENCES_URL, json=body, headers=user.headers)

    assert_error(response, 422, "validation_error")
    assert stored_rows(db_session, user.id) == []


def test_a_refused_put_leaves_a_stored_row_unchanged(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a refused PUT writes nothing, also when a row exists already.
    user = make_access_user()
    make_user_preference(db_session, user_id=user.id, updated_at=OLD)
    db_session.commit()

    response = client.put(
        PREFERENCES_URL, json=body_with(commuter_type="astronaut"), headers=user.headers
    )

    assert_error(response, 422, "validation_error")
    row = stored_row(db_session, user.id)
    assert row.commuter_type == "daily_commuter"
    assert row.updated_at == OLD


@pytest.mark.parametrize(
    ("field", "value"),
    VOCABULARY_VALUES,
    ids=[f"{field}={value}" for field, value in VOCABULARY_VALUES],
)
def test_every_value_the_table_accepts_is_accepted_by_the_api(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    field: str,
    value: str,
) -> None:
    # Rule (contract 3.5, 3.10): the lists of the request schema are the
    # vocabularies of app/models/vocab.py, from which the CHECK constraints
    # are built. So every value the table accepts must pass the API, be
    # stored as sent and come back unchanged.
    user = make_access_user()

    response = client.put(PREFERENCES_URL, json=body_with(**{field: value}), headers=user.headers)

    assert response.status_code == 200, response.text
    assert response.json()[field] == value
    assert getattr(stored_row(db_session, user.id), field) == value


@pytest.mark.parametrize(
    ("field", "constraint"),
    [(field, constraint) for field, _, constraint in VOCABULARY_FIELDS],
    ids=[field for field, _, _ in VOCABULARY_FIELDS],
)
def test_the_api_refuses_what_the_check_constraint_refuses(
    client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    expect_violation: ExpectViolation,
    field: str,
    constraint: str,
) -> None:
    # Rule (contract 3.10, 4.3): the validation limits equal the CHECK
    # constraints. The same value is offered to the table and to the API: the
    # table refuses it with its constraint, the API refuses it earlier with a
    # 422, so the constraint is never the first line of defence.
    table_user = make_access_user()
    api_user = make_access_user()
    # Short enough for every one of the three columns, and in none of the lists.
    not_in_the_list = "other"

    with expect_violation(constraint):
        make_user_preference(db_session, user_id=table_user.id, **{field: not_in_the_list})
    db_session.commit()

    response = client.put(
        PREFERENCES_URL, json=body_with(**{field: not_in_the_list}), headers=api_user.headers
    )

    assert_error(response, 422, "validation_error")
    refused = [detail["loc"] for detail in response.json()["error"]["details"]]
    assert ["body", field] in refused
    assert stored_rows(db_session, api_user.id) == []
    assert stored_rows(db_session, table_user.id) == []


def test_the_longest_possible_code_passes_the_schema_and_is_then_unknown(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.5, 8): locations.code is VARCHAR(20), so a code of
    # exactly 20 characters is well-formed. The schema lets it through and
    # the service then finds no such checkpoint (21 characters are refused by
    # the schema itself, see the list above).
    user = make_access_user()

    response = client.put(
        PREFERENCES_URL, json=body_with(preferred_checkpoint_code="A" * 20), headers=user.headers
    )

    assert_error(response, 422, "validation_error")
    assert [detail["type"] for detail in response.json()["error"]["details"]] == [
        "unknown_checkpoint"
    ]
    assert stored_rows(db_session, user.id) == []


def test_an_unknown_checkpoint_code_is_a_422_and_nothing_is_written(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.11, 8): a well-formed code that names no checkpoint is a 422 whose
    # detail has the type "unknown_checkpoint", and nothing is written.
    user = make_access_user()

    # "NOWHERE" has the form of a code, so the schema lets it through; only
    # the table can say that no checkpoint has this code.
    response = client.put(
        PREFERENCES_URL, json=body_with(preferred_checkpoint_code="NOWHERE"), headers=user.headers
    )

    assert_error(response, 422, "validation_error")
    details = response.json()["error"]["details"]
    assert len(details) == 1
    assert details[0]["type"] == "unknown_checkpoint"
    assert details[0]["loc"] == ["body", "preferred_checkpoint_code"]
    assert stored_rows(db_session, user.id) == []


def test_an_unknown_checkpoint_code_leaves_a_stored_row_unchanged(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 3.11): the unknown-code check runs before the upsert, so a stored row
    # keeps every value.
    user = make_access_user()
    make_user_preference(db_session, user_id=user.id, updated_at=OLD)
    db_session.commit()

    response = client.put(
        PREFERENCES_URL, json=body_with(preferred_checkpoint_code="NOWHERE"), headers=user.headers
    )

    assert_error(response, 422, "validation_error")
    row = stored_row(db_session, user.id)
    assert row.preferred_location_id == get_location(db_session, "WOODLANDS").id
    assert row.commuter_type == "daily_commuter"
    assert row.updated_at == OLD


# ---------------------------------------------------------------------
# Who may use it
# ---------------------------------------------------------------------
def test_a_guest_may_read_and_store_preferences(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): a guest may use both endpoints (onboarding happens before
    # registration).
    guest = make_access_user(guest=True)

    before = client.get(PREFERENCES_URL, headers=guest.headers)
    stored = client.put(PREFERENCES_URL, json=FULL_BODY, headers=guest.headers)
    after = client.get(PREFERENCES_URL, headers=guest.headers)

    assert before.status_code == 200, before.text
    assert before.json() == DEFAULTS
    assert stored.status_code == 200, stored.text
    assert after.status_code == 200, after.text
    assert after.json() == stored.json()
    assert_row_matches_body(db_session, stored_row(db_session, guest.id), FULL_BODY)


def test_get_without_a_token_is_refused(client: TestClient) -> None:
    # Rule (contract 4): GET without an Authorization header is 401 not_authenticated.
    response = client.get(PREFERENCES_URL)

    assert_error(response, 401, "not_authenticated")


def test_put_without_a_token_is_refused_and_writes_nothing(
    client: TestClient, db_session: Session
) -> None:
    # Rule (contract 4): PUT without an Authorization header is 401 not_authenticated and no
    # row is created.
    rows_before = count_all_rows(db_session)

    # A valid body, so the only thing wrong with the request is the missing token.
    response = client.put(PREFERENCES_URL, json=FULL_BODY)

    assert_error(response, 401, "not_authenticated")
    assert count_all_rows(db_session) == rows_before


def test_two_users_have_two_independent_rows(
    client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    # Rule (contract 4.3): the row key is always the token's user, so two users have two rows
    # and one user's PUT never touches the other row.
    first = make_access_user()
    second = make_access_user()

    first_put = client.put(PREFERENCES_URL, json=FULL_BODY, headers=first.headers)
    second_put = client.put(PREFERENCES_URL, json=OTHER_BODY, headers=second.headers)
    assert first_put.status_code == 200, first_put.text
    assert second_put.status_code == 200, second_put.text

    # Each token reads its own answers.
    first_shown = client.get(PREFERENCES_URL, headers=first.headers).json()
    second_shown = client.get(PREFERENCES_URL, headers=second.headers).json()
    assert {key: first_shown[key] for key in FULL_BODY} == FULL_BODY
    assert {key: second_shown[key] for key in OTHER_BODY} == OTHER_BODY

    # Mark the second user's row with an old timestamp, then let the first
    # user write again: the second row must not be touched by that request.
    db_session.execute(
        update(UserPreference).where(UserPreference.user_id == second.id).values(updated_at=OLD)
    )
    db_session.commit()

    again = client.put(PREFERENCES_URL, json=EMPTY_BODY, headers=first.headers)

    assert again.status_code == 200, again.text
    assert_row_matches_body(db_session, stored_row(db_session, first.id), EMPTY_BODY)
    untouched = stored_row(db_session, second.id)
    assert_row_matches_body(db_session, untouched, OTHER_BODY)
    assert untouched.updated_at == OLD
