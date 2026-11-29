"""The admin review and the reporter's own list (Phase 6 contract, section 5.4, SVC6-2).

What is checked here (tests T-O-40 to T-O-47):

- GET /observations/review-queue lists pending and flagged rows, oldest first,
  with a cursor; only the admin may read it (REV-1, REV-2);
- PATCH /observations/{id}/review: each allowed move (REV-3, REV-5, roadmap
  "each review move"), each refused move (roadmap "each refused move"), the
  cause rule (REV-4, REV-7), an unknown or synthetic row, the label freeze, and
  that a review never touches a measured value (REV-6, REV-8);
- GET /observations/my-reports: the caller's rows only, newest first, a
  cursor, guests too, and never the quality notes (SVC6-2, SCH6-3).

How the tests are built (contract 14.1): "observation_client" (entry open,
clock FIXED_NOW = 2026-11-19 06:00 UTC, which is 14:00 on 19 November in
Singapore), accounts from make_access_user only (TST6-9), settings set
explicitly (TST6-10). Rows to review are inserted with the Phase 2 factory and
committed before the request. Every row, time and note is a MADE-UP test input
inside the rolled-back test transaction.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import WaitObservation
from tests import factories
from tests.api_fixtures import ApiUser, api_url, assert_error
from tests.collection_fixtures import use_api_settings
from tests.ground_truth_fixtures import (
    FIXED_NOW,
    make_observation_settings,
    post_wait,
    review,
    wait_body,
)

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

MakeAccessUser = Callable[..., ApiUser]
QUEUE_URL: str = api_url("/observations/review-queue")
MY_REPORTS_URL: str = api_url("/observations/my-reports")
MADEUP_NOTE: str = "checked against the made-up sheet"
# A moment before FIXED_NOW, used as reviewed_at of made-up rejected rows.
MADEUP_EARLIER_REVIEW: datetime = FIXED_NOW - timedelta(days=1)
MEASURED_COLUMNS: tuple[str, ...] = (
    "location_id",
    "direction",
    "travel_mode",
    "observed_at",
    "cleared_at",
    "wait_minutes",
    "source",
    "user_id",
    "created_at",
)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def stored(db_session: Session, observation_id: int) -> WaitObservation:
    """One stored wait row, freshly read."""
    db_session.expire_all()
    return db_session.execute(
        select(WaitObservation).where(WaitObservation.id == observation_id)
    ).scalar_one()


def madeup_row(
    db_session: Session,
    status: str,
    *,
    notes: str | None,
    hours_ago: float = 3,
    source: str = "user_report",
    **values: Any,
) -> int:
    """Insert a made-up wait row in this status (rejected rows get an earlier reviewed_at)."""
    if status == "rejected":
        values.setdefault("reviewed_at", MADEUP_EARLIER_REVIEW)
    row = factories.make_wait_observation(
        db_session,
        source=source,
        observed_at=FIXED_NOW - timedelta(hours=hours_ago),
        quality_status=status,
        quality_notes=notes,
        **values,
    )
    row_id = row.id
    db_session.commit()
    return row_id


def measured(row: WaitObservation) -> dict[str, Any]:
    """The measured columns of a row (REV-8: never edited by a review)."""
    return {column: getattr(row, column) for column in MEASURED_COLUMNS}


# ---------------------------------------------------------------------
# T-O-40: the queue
# ---------------------------------------------------------------------
def test_the_queue_lists_pending_and_flagged_rows_oldest_first_with_a_cursor(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-40 (REV-2): pending and flagged rows, oldest first; accepted and rejected rows are
    not listed; limit 1 gives next_after_id and after_id gives the next page."""
    admin = make_access_user(role="admin")
    pending = madeup_row(db_session, "pending", notes="pending:guest", hours_ago=1)
    madeup_row(db_session, "accepted", notes="auto:accepted", hours_ago=2)
    flagged = madeup_row(db_session, "flagged", notes="flag:overlap(id=1)", hours_ago=3)
    madeup_row(db_session, "rejected", notes="review:rejected:test_entry: x", hours_ago=4)

    # Rule (contract REV-2): list_review_queue, cursor after_id.
    whole = observation_client.get(QUEUE_URL, headers=admin.headers)
    first_page = observation_client.get(QUEUE_URL, params={"limit": 1}, headers=admin.headers)
    second_page = observation_client.get(
        QUEUE_URL, params={"limit": 1, "after_id": pending}, headers=admin.headers
    )
    last_page = observation_client.get(
        QUEUE_URL, params={"limit": 1, "after_id": flagged}, headers=admin.headers
    )

    assert whole.status_code == 200, whole.text
    assert [item["id"] for item in whole.json()["items"]] == [pending, flagged]
    assert [item["quality_status"] for item in whole.json()["items"]] == ["pending", "flagged"]
    assert whole.json()["items"][1]["quality_notes"] == "flag:overlap(id=1)"
    assert whole.json()["next_after_id"] is None
    assert [item["id"] for item in first_page.json()["items"]] == [pending]
    assert first_page.json()["next_after_id"] == pending
    assert [item["id"] for item in second_page.json()["items"]] == [flagged]
    assert second_page.json()["next_after_id"] == flagged
    assert last_page.json() == {"items": [], "next_after_id": None}


def test_the_queue_shows_what_the_admin_needs_about_the_account(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-40 (section 4.7 ReviewQueueItem): user id, guest flag, role and account age."""
    admin = make_access_user(role="admin")
    guest = make_access_user(guest=True)
    row_id = madeup_row(db_session, "pending", notes="pending:guest", user_id=guest.id)

    # Rule (contract 4.7): the reporter columns of the queue.
    response = observation_client.get(QUEUE_URL, headers=admin.headers)

    (item,) = response.json()["items"]
    assert item["id"] == row_id
    assert item["user_id"] == str(guest.id)
    assert item["reporter_is_guest"] is True
    assert item["reporter_role"] == "user"
    assert item["reporter_created_at"] is not None


@pytest.mark.parametrize(("role", "guest"), [("user", False), ("field_surveyor", False),
                                             ("user", True)])  # fmt: skip
def test_only_the_admin_reads_the_queue(
    observation_client: TestClient, make_access_user: MakeAccessUser, role: str, guest: bool
) -> None:
    """T-O-40 (REV-1): user, field_surveyor and guest -> 403 insufficient_role."""
    account = make_access_user(role=role, guest=guest)

    # Rule (contract REV-1): require_roles("admin").
    response = observation_client.get(QUEUE_URL, headers=account.headers)

    assert_error(response, 403, "insufficient_role")


def test_an_anonymous_queue_request_is_401(observation_client: TestClient) -> None:
    """T-O-40 (REV-1): no token -> 401 not_authenticated."""
    # Rule (contract REV-1): the queue needs a signed-in admin.
    response = observation_client.get(QUEUE_URL)

    assert_error(response, 401, "not_authenticated")


# ---------------------------------------------------------------------
# T-O-41, T-O-42: the moves
# ---------------------------------------------------------------------
ALLOWED_MOVES: list[tuple[str, str | None, str, str | None, str]] = [
    # (status, its notes, decision, cause, expected notes after) - made-up inputs
    ("pending", "pending:guest", "accepted", None,
     f"pending:guest; review:accepted: {MADEUP_NOTE}"),
    ("pending", "pending:guest", "rejected", "burst_from_fresh_accounts",
     f"pending:guest; review:rejected:burst_from_fresh_accounts: {MADEUP_NOTE}"),
    ("flagged", "flag:overlap(id=5)", "accepted", None,
     f"flag:overlap(id=5); review:accepted: {MADEUP_NOTE}"),
    ("flagged", "flag:median(n=2,median=11.00)", "rejected", "impossible_overlap",
     f"flag:median(n=2,median=11.00); review:rejected:impossible_overlap: {MADEUP_NOTE}"),
    ("accepted", "auto:accepted", "rejected", "typing_error_confirmed",
     f"auto:accepted; review:rejected:typing_error_confirmed: {MADEUP_NOTE}"),
]  # fmt: skip


@pytest.mark.parametrize(("status", "notes", "decision", "cause", "expected"), ALLOWED_MOVES)
def test_each_allowed_review_move(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    caplog: pytest.LogCaptureFixture,
    status: str,
    notes: str | None,
    decision: str,
    cause: str | None,
    expected: str,
) -> None:
    """T-O-41 (REV-3, REV-5, roadmap "each review move"): 200, the new status,
    reviewed_at == FIXED_NOW, the review code appended to the notes, one INFO line."""
    caplog.set_level(logging.INFO, logger="app")
    admin = make_access_user(role="admin")
    row_id = madeup_row(db_session, status, notes=notes)

    # Rule (contract REV-3, REV-5): the allowed moves.
    response = review(
        observation_client, admin, row_id, decision=decision, cause=cause, note=MADEUP_NOTE
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == row_id
    assert body["quality_status"] == decision
    assert datetime.fromisoformat(body["reviewed_at"]) == FIXED_NOW
    assert body["quality_notes"] == expected
    row = stored(db_session, row_id)
    assert (row.quality_status, row.quality_notes, row.reviewed_at) == (
        decision,
        expected,
        FIXED_NOW,
    )
    lines = [r.getMessage() for r in caplog.records if r.name == "app.services.observations"]
    assert lines == [f"observation reviewed id={row_id} {status} -> {decision}"]


REFUSED_MOVES: list[tuple[str, str, str | None]] = [
    ("accepted", "accepted", None),
    ("rejected", "accepted", None),
    ("rejected", "rejected", "test_entry"),
]


@pytest.mark.parametrize(("status", "decision", "cause"), REFUSED_MOVES)
def test_each_refused_review_move_is_409_and_changes_nothing(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    status: str,
    decision: str,
    cause: str | None,
) -> None:
    """T-O-42 (REV-3, roadmap "each refused move"): accepted -> accepted, rejected -> accepted,
    rejected -> rejected -> 409 review_move_not_allowed; the row is unchanged."""
    admin = make_access_user(role="admin")
    row_id = madeup_row(db_session, status, notes="made-up stored notes")
    before = stored(db_session, row_id)
    before_state = (before.quality_status, before.quality_notes, before.reviewed_at)

    # Rule (contract REV-3): rejected is final; accepted may only become rejected.
    response = review(observation_client, admin, row_id, decision=decision, cause=cause)

    assert_error(response, 409, "review_move_not_allowed")
    after = stored(db_session, row_id)
    assert (after.quality_status, after.quality_notes, after.reviewed_at) == before_state


# ---------------------------------------------------------------------
# T-O-43 to T-O-45: cause, row and freeze (REV-4)
# ---------------------------------------------------------------------
def test_the_cause_is_required_for_a_rejection_and_refused_for_an_acceptance(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-43 (REV-4 b, REV-7): rejected without cause -> 422 review_cause_required; accepted
    with a cause -> 422 review_cause_not_allowed; both at ["body", "cause"]; a cause word
    outside the closed list ("far_from_median") -> 422 literal_error. Nothing changes."""
    admin = make_access_user(role="admin")
    row_id = madeup_row(db_session, "flagged", notes="flag:median(n=2,median=11.00)")

    # Rule (contract REV-4, REV-7): the closed list of causes.
    no_cause = review(observation_client, admin, row_id, decision="rejected")
    with_cause = review(observation_client, admin, row_id, decision="accepted", cause="test_entry")
    median_cause = review(
        observation_client, admin, row_id, decision="rejected", cause="far_from_median"
    )

    for response, error_type in (
        (no_cause, "review_cause_required"),
        (with_cause, "review_cause_not_allowed"),
        (median_cause, "literal_error"),
    ):
        assert_error(response, 422, "validation_error")
        details = response.json()["error"]["details"]
        assert [(detail["type"], detail["loc"]) for detail in details] == [
            (error_type, ["body", "cause"])
        ]
    assert stored(db_session, row_id).quality_status == "flagged"


def test_a_review_without_a_note_is_refused(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-43 (REV-7, C-16): accepting needs a note: a blank note -> 422."""
    admin = make_access_user(role="admin")
    row_id = madeup_row(db_session, "pending", notes="pending:guest")

    # Rule (contract REV-7): a note is required (stripped, at least one character).
    response = review(observation_client, admin, row_id, decision="accepted", note="   ")

    assert_error(response, 422, "validation_error")
    assert stored(db_session, row_id).quality_status == "pending"


@pytest.mark.usefixtures("no_synthetic_left")
def test_an_unknown_row_is_404_and_a_synthetic_row_is_409(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-44 (REV-4 c): an id that does not exist -> 404 not_found; a made-up synthetic row
    -> 409 review_move_not_allowed and it is unchanged."""
    admin = make_access_user(role="admin")
    # Rule (contract TST6-3): this synthetic row lives only inside the rolled-back test
    # transaction (commit releases a savepoint of db_session, nothing more), and
    # no_synthetic_left checks afterwards on a new connection that none is left.
    synthetic = factories.make_wait_observation(
        db_session, source="synthetic", observed_at=FIXED_NOW - timedelta(hours=2)
    )
    synthetic_id = synthetic.id
    db_session.commit()

    # Rule (contract REV-4): (c) the row: missing -> 404, synthetic -> 409.
    missing = review(observation_client, admin, synthetic_id + 1_000_000, decision="accepted")
    refused = review(
        observation_client, admin, synthetic_id, decision="rejected", cause="test_entry"
    )

    assert_error(missing, 404, "not_found")
    assert_error(refused, 409, "review_move_not_allowed")
    row = stored(db_session, synthetic_id)
    assert (row.quality_status, row.quality_notes, row.reviewed_at) == (
        "accepted",
        "generated",
        None,
    )


def test_the_label_freeze_refuses_reviews_from_the_next_singapore_day(
    observation_client: TestClient,
    api_app: FastAPI,
    db_session: Session,
    make_access_user: MakeAccessUser,
) -> None:
    """T-O-45 (REV-4 a): FIXED_NOW is 19 November in Singapore. Freeze date 18 November
    (yesterday) -> 409 label_freeze, checked before the cause; freeze date 19 November
    (today) -> 200."""
    admin = make_access_user(role="admin")
    row_id = madeup_row(db_session, "pending", notes="pending:guest")
    use_api_settings(api_app, make_observation_settings(obs_label_freeze_date=date(2026, 11, 18)))

    # Rule (contract REV-4): (a) the freeze comes first.
    frozen = review(observation_client, admin, row_id, decision="accepted", note=MADEUP_NOTE)
    frozen_no_cause = review(observation_client, admin, row_id, decision="rejected")
    use_api_settings(api_app, make_observation_settings(obs_label_freeze_date=date(2026, 11, 19)))
    allowed = review(observation_client, admin, row_id, decision="accepted", note=MADEUP_NOTE)

    assert_error(frozen, 409, "label_freeze")
    assert_error(frozen_no_cause, 409, "label_freeze")
    assert allowed.status_code == 200, allowed.text
    assert stored(db_session, row_id).quality_status == "accepted"


def test_a_review_works_while_entry_is_closed(
    observation_client: TestClient,
    api_app: FastAPI,
    db_session: Session,
    make_access_user: MakeAccessUser,
) -> None:
    """C-30 (REV-4): the review only judges stored rows, so OBS_ENTRY_ENABLED false does not
    stop it."""
    admin = make_access_user(role="admin")
    row_id = madeup_row(db_session, "pending", notes="pending:guest")
    use_api_settings(api_app, make_observation_settings(obs_entry_enabled=False))

    # Rule (contract C-30): review works with entry closed.
    response = review(observation_client, admin, row_id, decision="accepted", note=MADEUP_NOTE)

    assert response.status_code == 200, response.text


@pytest.mark.parametrize(("role", "guest"), [("user", False), ("field_surveyor", False),
                                             ("user", True)])  # fmt: skip
def test_only_the_admin_may_review(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    role: str,
    guest: bool,
) -> None:
    """T-O-40 (REV-1): another role -> 403 insufficient_role; the row is unchanged."""
    account = make_access_user(role=role, guest=guest)
    row_id = madeup_row(db_session, "pending", notes="pending:guest")

    # Rule (contract REV-1): require_roles("admin") on the PATCH.
    response = review(observation_client, account, row_id, decision="accepted")

    assert_error(response, 403, "insufficient_role")
    assert stored(db_session, row_id).quality_status == "pending"


# ---------------------------------------------------------------------
# T-O-46: measured values (REV-6, REV-8)
# ---------------------------------------------------------------------
@pytest.mark.parametrize("source", ["field_timing", "user_report"])
def test_a_review_never_changes_a_measured_column(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    source: str,
) -> None:
    """T-O-46 (REV-6, REV-8): reject then (for a flagged row) nothing else: every measured
    column is unchanged; only status, notes and reviewed_at changed."""
    admin = make_access_user(role="admin")
    row_id = madeup_row(db_session, "flagged", notes="flag:overlap(id=9)", source=source)
    before = measured(stored(db_session, row_id))

    # Rule (contract REV-6): only quality_status, quality_notes and reviewed_at.
    response = review(
        observation_client, admin, row_id, decision="rejected", cause="typing_error_confirmed"
    )

    assert response.status_code == 200, response.text
    after = stored(db_session, row_id)
    assert measured(after) == before
    assert after.quality_status == "rejected"
    assert after.reviewed_at == FIXED_NOW


# ---------------------------------------------------------------------
# T-O-47: my-reports (SVC6-2, SCH6-3)
# ---------------------------------------------------------------------
def test_my_reports_lists_only_the_callers_rows_newest_first_with_a_cursor(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-47 (SVC6-2): own rows only (any status), newest first; limit 2 gives
    next_before_id and before_id the rest."""
    user = make_access_user()
    other = make_access_user()
    own = [
        madeup_row(db_session, status, notes=None, hours_ago=hours, user_id=user.id)
        for hours, status in ((5, "accepted"), (4, "rejected"), (3, "flagged"))
    ]
    madeup_row(db_session, "accepted", notes=None, hours_ago=2, user_id=other.id)

    # Rule (contract SVC6-2): the user id comes from the token, never a parameter.
    whole = observation_client.get(MY_REPORTS_URL, headers=user.headers)
    page = observation_client.get(MY_REPORTS_URL, params={"limit": 2}, headers=user.headers)
    rest = observation_client.get(
        MY_REPORTS_URL, params={"limit": 2, "before_id": own[1]}, headers=user.headers
    )

    assert whole.status_code == 200, whole.text
    assert [item["id"] for item in whole.json()["items"]] == list(reversed(own))
    assert [item["quality_status"] for item in whole.json()["items"]] == [
        "flagged",
        "rejected",
        "accepted",
    ]
    assert whole.json()["next_before_id"] is None
    assert [item["id"] for item in page.json()["items"]] == [own[2], own[1]]
    assert page.json()["next_before_id"] == own[1]
    assert rest.json() == {
        "items": [whole.json()["items"][2]],
        "next_before_id": None,
    }


def test_a_guest_reads_their_own_reports(
    observation_client: TestClient, make_access_user: MakeAccessUser
) -> None:
    """T-O-47 (SVC6-2): guests may read their own rows (pending:guest)."""
    guest = make_access_user(guest=True)
    sent = post_wait(
        observation_client,
        guest,
        wait_body(observed_at=FIXED_NOW - timedelta(hours=2), wait_minutes=14),
    )
    assert sent.status_code == 201, sent.text

    # Rule (contract SVC6-2): any signed-in account.
    response = observation_client.get(MY_REPORTS_URL, headers=guest.headers)

    assert response.status_code == 200, response.text
    assert [(item["id"], item["quality_status"]) for item in response.json()["items"]] == [
        (sent.json()["id"], "pending")
    ]


@pytest.mark.parametrize("limit", [0, 101])
def test_my_reports_limit_outside_1_to_100_is_422(
    observation_client: TestClient, make_access_user: MakeAccessUser, limit: int
) -> None:
    """T-O-47 (API6-2): limit 1 to MY_REPORTS_MAX_LIMIT (100)."""
    user = make_access_user()

    # Rule (contract API6-2): Query(ge=1, le=100).
    response = observation_client.get(MY_REPORTS_URL, params={"limit": limit}, headers=user.headers)

    assert_error(response, 422, "validation_error")
    assert response.json()["error"]["details"][0]["loc"] == ["query", "limit"]


def test_my_reports_without_a_token_is_401(observation_client: TestClient) -> None:
    """T-O-47 (SVC6-2): any SIGNED-IN account; anonymous -> 401."""
    # Rule (contract SVC6-2): CurrentUser.
    response = observation_client.get(MY_REPORTS_URL)

    assert_error(response, 401, "not_authenticated")


def test_the_reporter_never_sees_the_median_note(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-47 (SCH6-3): for a report flagged by the median, neither the POST answer nor
    my-reports has a quality_notes key or the text "median="; the admin's queue has it."""
    joined = FIXED_NOW - timedelta(hours=3)  # made-up test inputs
    for minutes, wait in ((-5, "10"), (5, "12")):
        factories.make_wait_observation(
            db_session,
            source="user_report",
            observed_at=joined + timedelta(minutes=minutes),
            wait_minutes=Decimal(wait),
            quality_status="accepted",
        )
    db_session.commit()
    user = make_access_user()
    admin = make_access_user(role="admin")

    # Rule (contract SCH6-3): ObservationResponse has no quality_notes.
    posted = post_wait(observation_client, user, wait_body(observed_at=joined, wait_minutes=40))
    mine = observation_client.get(MY_REPORTS_URL, headers=user.headers)
    queue = observation_client.get(QUEUE_URL, headers=admin.headers)

    assert posted.status_code == 201, posted.text
    assert posted.json()["quality_status"] == "flagged"
    assert "quality_notes" not in posted.json()
    assert "median=" not in posted.text
    assert mine.status_code == 200, mine.text
    assert all("quality_notes" not in item for item in mine.json()["items"])
    assert "median=" not in mine.text
    (item,) = queue.json()["items"]
    assert item["quality_notes"] == "flag:median(n=2,median=11.00)"


def test_review_queue_user_ids_are_uuid_texts(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-40 (4.7): user_id in the queue is the reporter's UUID (an admin may see ids)."""
    admin = make_access_user(role="admin")
    user = make_access_user()
    madeup_row(db_session, "flagged", notes="flag:overlap(id=3)", user_id=user.id)

    # Rule (contract CV6-2): user ids may appear in API answers to an admin.
    response = observation_client.get(QUEUE_URL, headers=admin.headers)

    (item,) = response.json()["items"]
    assert uuid.UUID(item["user_id"]) == user.id
