"""POST /api/v1/observations: hard validation, the source, the slot and the refusals.

What is checked here (Phase 6 contract, section 5.2, tests T-O-01 to T-O-16):

- the source comes from the account's role, never from the body (OBS-3, SCH6-2);
- the shape each source must send (OBS-4), the checkpoint (OBS-5), the
  clearance and the 600-minute range (OBS-6, roadmap "a report of 700 minutes
  is refused and nothing is stored"), the future limit (OBS-7), the age
  limits (OBS-8) and the daily limit (OBS-11);
- a slot that already holds a row answers 200 with that row (OBS-10), also
  when a concurrent post wins the race (OBS-13);
- entry closed (OBS-2) and the demonstration API (API6-3) refuse;
- the stored values are exactly the sent ones (OBS-15).

How the tests are built (contract 14.1):
- The client is "observation_client": entry open and the request clock fixed
  at FIXED_NOW (2026-11-19 06:00 UTC, 14:00 in Singapore). Accounts come from
  make_access_user only (TST6-9); settings are always set explicitly (TST6-10).
- Every time, wait and body below is a MADE-UP test input; the rows live only
  in the rolled-back test transaction.
- A quality_notes text is read from the stored row, never from the reporter's
  answer (SCH6-3).
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import WaitObservation
from app.repositories import wait_observations as wait_repo
from tests import factories
from tests.api_fixtures import ApiUser, api_url, assert_error
from tests.collection_fixtures import use_api_settings
from tests.ground_truth_fixtures import (
    FIXED_NOW,
    make_demo_api_settings,
    make_observation_settings,
    post_wait,
    review,
    wait_body,
)

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

MakeAccessUser = Callable[..., ApiUser]
OBSERVATIONS_URL: str = api_url("/observations")


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def stored_waits(db_session: Session, user_id: uuid.UUID | None = None) -> list[WaitObservation]:
    """The stored wait rows (of one account, or all), oldest id first, freshly read."""
    db_session.expire_all()
    statement = select(WaitObservation).order_by(WaitObservation.id)
    if user_id is not None:
        statement = statement.where(WaitObservation.user_id == user_id)
    return list(db_session.execute(statement).scalars())


def assert_detail(response: httpx.Response, error_type: str, loc: list[str]) -> None:
    """A 422 validation_error with exactly one detail of this type at this place."""
    assert_error(response, 422, "validation_error")
    details = response.json()["error"]["details"]
    assert [(detail["type"], detail["loc"]) for detail in details] == [(error_type, loc)], (
        response.text
    )
    assert details[0]["msg"]


def report_body(observed_at: datetime, wait: float | str = 12.5, **values: Any) -> dict[str, Any]:
    """A made-up user report body."""
    return wait_body(observed_at=observed_at, wait_minutes=wait, **values)


def timing_body(observed_at: datetime, cleared_at: datetime, **values: Any) -> dict[str, Any]:
    """A made-up field timing body."""
    return wait_body(observed_at=observed_at, cleared_at=cleared_at, **values)


def parse(text: str) -> datetime:
    """A datetime text of an answer as an aware datetime."""
    return datetime.fromisoformat(text)


# ---------------------------------------------------------------------
# T-O-01 to T-O-04: the source comes from the role
# ---------------------------------------------------------------------
def test_a_field_surveyor_stores_an_accepted_field_timing(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-O-01 (OBS-3, OBS-14, roadmap "a submitted report appears in wait_observations with a
    quality_status"): join and clearance 12 min 30 s apart -> 201, field_timing, 12.5,
    accepted, no quality_notes in the answer; stored notes auto:accepted; created_at is the
    request time; one INFO line with id, source, status and user id."""
    caplog.set_level(logging.INFO, logger="app")
    surveyor = make_access_user(role="field_surveyor")
    joined = FIXED_NOW - timedelta(hours=1)  # made-up test input
    cleared = joined + timedelta(minutes=12, seconds=30)

    # Rule (contract OBS-3): field_surveyor -> field_timing; the wait is computed.
    response = post_wait(observation_client, surveyor, timing_body(joined, cleared))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source"] == "field_timing"
    assert body["wait_minutes"] == 12.5
    assert body["quality_status"] == "accepted"
    assert "quality_notes" not in body
    assert body["reviewed_at"] is None
    assert parse(body["observed_at"]) == joined
    assert parse(body["cleared_at"]) == cleared
    (row,) = stored_waits(db_session, surveyor.id)
    assert row.id == body["id"]
    assert row.quality_notes == "auto:accepted"
    assert row.created_at == FIXED_NOW
    assert row.wait_minutes == Decimal("12.50")
    service_lines = [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.services.observations"
    ]
    assert service_lines == [
        f"observation stored id={row.id} source=field_timing quality_status=accepted "
        f"user_id={surveyor.id}"
    ]


@pytest.mark.parametrize("role", ["user", "admin"])
def test_an_ordinary_user_or_an_admin_sends_a_user_report(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    role: str,
) -> None:
    """T-O-02, T-O-03 (OBS-3): user and admin -> user_report with the given wait, accepted."""
    account = make_access_user(role=role)
    joined = FIXED_NOW - timedelta(hours=2)  # made-up test input

    # Rule (contract OBS-3): every role except field_surveyor -> user_report.
    response = post_wait(observation_client, account, report_body(joined, "17.25"))

    assert response.status_code == 201, response.text
    assert response.json()["source"] == "user_report"
    assert response.json()["wait_minutes"] == 17.25
    assert response.json()["cleared_at"] is None
    (row,) = stored_waits(db_session, account.id)
    assert (row.source, row.wait_minutes, row.cleared_at) == (
        "user_report",
        Decimal("17.25"),
        None,
    )


@pytest.mark.parametrize("key", ["source", "quality_status", "quality_notes", "user_id"])
def test_a_body_that_names_its_own_source_or_status_is_refused(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    key: str,
) -> None:
    """T-O-04 (SCH6-2): a client can never choose its source or status: 422 extra_forbidden,
    nothing stored."""
    surveyor = make_access_user(role="field_surveyor")
    joined = FIXED_NOW - timedelta(hours=1)  # made-up test input
    body = timing_body(joined, joined + timedelta(minutes=5))
    body[key] = "field_timing" if key == "source" else "accepted"

    # Rule (contract SCH6-2): extra="forbid".
    response = post_wait(observation_client, surveyor, body)

    assert_detail(response, "extra_forbidden", ["body", key])
    assert stored_waits(db_session) == []


# ---------------------------------------------------------------------
# T-O-05: the shape each source must send (OBS-4)
# ---------------------------------------------------------------------
JOINED: datetime = FIXED_NOW - timedelta(hours=1)  # made-up test input
CLEARED: datetime = JOINED + timedelta(minutes=10)  # made-up test input

SHAPE_CASES: list[tuple[str, bool, dict[str, Any], str, list[str]]] = [
    # (role, guest, body, type, loc) - made-up test inputs
    ("field_surveyor", False, wait_body(observed_at=JOINED), "cleared_at_required",
     ["body", "cleared_at"]),
    ("field_surveyor", False, wait_body(observed_at=JOINED, cleared_at=CLEARED, wait_minutes=10),
     "wait_minutes_not_allowed", ["body", "wait_minutes"]),
    ("field_surveyor", False, wait_body(observed_at=JOINED, cleared_at=CLEARED,
                                        travel_mode="other"),
     "travel_mode_not_allowed", ["body", "travel_mode"]),
    ("user", False, wait_body(observed_at=JOINED), "wait_minutes_required",
     ["body", "wait_minutes"]),
    ("user", False, wait_body(observed_at=JOINED, cleared_at=CLEARED, wait_minutes=10),
     "cleared_at_not_allowed", ["body", "cleared_at"]),
    ("admin", False, wait_body(observed_at=JOINED), "wait_minutes_required",
     ["body", "wait_minutes"]),
    ("admin", False, wait_body(observed_at=JOINED, cleared_at=CLEARED, wait_minutes=10),
     "cleared_at_not_allowed", ["body", "cleared_at"]),
    ("user", True, wait_body(observed_at=JOINED), "wait_minutes_required",
     ["body", "wait_minutes"]),
    ("user", True, wait_body(observed_at=JOINED, cleared_at=CLEARED, wait_minutes=10),
     "cleared_at_not_allowed", ["body", "cleared_at"]),
]  # fmt: skip


@pytest.mark.parametrize(("role", "guest", "body", "error_type", "loc"), SHAPE_CASES)
def test_each_shape_error_for_each_role(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    role: str,
    guest: bool,
    body: dict[str, Any],
    error_type: str,
    loc: list[str],
) -> None:
    """T-O-05 (OBS-4): each shape error has its type and loc; nothing stored."""
    account = make_access_user(role=role, guest=guest)

    # Rule (contract OBS-4): shape by source.
    response = post_wait(observation_client, account, dict(body))

    assert_detail(response, error_type, loc)
    assert stored_waits(db_session) == []


def test_a_user_report_of_mode_other_is_accepted(
    observation_client: TestClient, make_access_user: MakeAccessUser
) -> None:
    """T-O-05 (OBS-4): "other" is refused only for a field timing."""
    user = make_access_user()

    # Rule (contract OBS-4): travel_mode_not_allowed is a field-timing rule.
    response = post_wait(
        observation_client, user, report_body(FIXED_NOW - timedelta(hours=1), travel_mode="other")
    )

    assert response.status_code == 201, response.text
    assert response.json()["travel_mode"] == "other"


# ---------------------------------------------------------------------
# T-O-06 to T-O-08: checkpoint, clearance, range
# ---------------------------------------------------------------------
def test_an_unknown_checkpoint_is_refused_and_jb_ciq_is_accepted(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-06 (OBS-5, C-6): an unknown code -> 422 unknown_checkpoint; JB_CIQ and SECOND_LINK
    waits are stored (all four checkpoints are allowed)."""
    user = make_access_user()
    joined = FIXED_NOW - timedelta(hours=3)  # made-up test input

    # Rule (contract OBS-5): the code must exist; all four checkpoints allowed.
    unknown = post_wait(observation_client, user, report_body(joined, checkpoint="MADEUP_CP"))
    jb = post_wait(observation_client, user, report_body(joined, checkpoint="JB_CIQ"))
    second = post_wait(observation_client, user, report_body(joined, checkpoint="SECOND_LINK"))

    assert_detail(unknown, "unknown_checkpoint", ["body", "checkpoint"])
    assert jb.status_code == 201, jb.text
    assert jb.json()["checkpoint"] == "JB_CIQ"
    assert second.status_code == 201, second.text
    assert len(stored_waits(db_session, user.id)) == 2


def test_clearance_before_join_and_a_field_wait_above_600_minutes_are_refused(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-07 (OBS-6): cleared before joined -> cleared_before_joined; 600.5 minutes ->
    wait_out_of_range (both at cleared_at); exactly 600 minutes is stored."""
    surveyor = make_access_user(role="field_surveyor")
    joined = FIXED_NOW - timedelta(hours=11)  # made-up test input

    # Rule (contract OBS-6): clearance order and the 600-minute range.
    before = post_wait(
        observation_client, surveyor, timing_body(joined, joined - timedelta(seconds=1))
    )
    too_long = post_wait(
        observation_client, surveyor, timing_body(joined, joined + timedelta(minutes=600.5))
    )
    longest = post_wait(
        observation_client, surveyor, timing_body(joined, joined + timedelta(minutes=600))
    )

    assert_detail(before, "cleared_before_joined", ["body", "cleared_at"])
    assert_detail(too_long, "wait_out_of_range", ["body", "cleared_at"])
    assert longest.status_code == 201, longest.text
    assert longest.json()["wait_minutes"] == 600.0
    assert [row.wait_minutes for row in stored_waits(db_session)] == [Decimal("600.00")]


def test_a_report_of_700_minutes_is_refused_and_nothing_is_stored(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-08 (SCH6-2, roadmap expected output): 700 minutes -> 422 less_than_equal at
    wait_minutes and the table is empty."""
    user = make_access_user()

    # Rule (contract SCH6-2): wait_minutes le=600.
    response = post_wait(
        observation_client, user, report_body(FIXED_NOW - timedelta(hours=13), 700)
    )

    assert_detail(response, "less_than_equal", ["body", "wait_minutes"])
    assert stored_waits(db_session) == []


# ---------------------------------------------------------------------
# T-O-09, T-O-10: future and age (OBS-7, OBS-8)
# ---------------------------------------------------------------------
def test_the_future_limit_is_now_plus_the_clock_skew(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-09 (OBS-7): observed_at now + 121 s refused, now + 120 s accepted; a report whose
    wait ends in the future -> in_future at wait_minutes; a future clearance refused."""
    surveyor = make_access_user(role="field_surveyor")
    user = make_access_user()
    late = FIXED_NOW + timedelta(seconds=121)  # made-up test inputs
    edge = FIXED_NOW + timedelta(seconds=120)

    # Rule (contract OBS-7): limit = now + OBS_CLOCK_SKEW_SECONDS (120).
    too_late = post_wait(observation_client, user, report_body(late, 0))
    at_edge = post_wait(observation_client, user, report_body(edge, 0))
    not_ended = post_wait(
        observation_client, user, report_body(FIXED_NOW - timedelta(minutes=5), 10)
    )
    future_clearance = post_wait(
        observation_client,
        surveyor,
        timing_body(FIXED_NOW - timedelta(minutes=5), late),
    )
    timing_at_edge = post_wait(observation_client, surveyor, timing_body(edge, edge))

    assert_detail(too_late, "in_future", ["body", "observed_at"])
    assert at_edge.status_code == 201, at_edge.text
    assert_detail(not_ended, "in_future", ["body", "wait_minutes"])
    assert_detail(future_clearance, "in_future", ["body", "cleared_at"])
    assert timing_at_edge.status_code == 201, timing_at_edge.text
    assert len(stored_waits(db_session)) == 2


def test_the_age_limits_of_reports_and_the_floor_of_every_time(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-10 (OBS-8, GT-4): a report 24 h + 1 s old refused, 24 h accepted; a field timing
    30 days old accepted; field timings joined in 2016 or in year 0001 -> 422 too_old at
    observed_at (not 500), nothing stored for them."""
    user = make_access_user()
    surveyor = make_access_user(role="field_surveyor")
    old = FIXED_NOW - timedelta(hours=24, seconds=1)  # made-up test inputs
    oldest_allowed = FIXED_NOW - timedelta(hours=24)
    month_ago = FIXED_NOW - timedelta(days=30)
    year_2016 = timing_body(FIXED_NOW, FIXED_NOW)
    year_2016["observed_at"] = "2016-11-20T07:00:00+08:00"
    year_2016["cleared_at"] = "2016-11-20T07:12:30+08:00"
    year_1 = timing_body(FIXED_NOW, FIXED_NOW)
    year_1["observed_at"] = "0001-01-01T03:00:00+08:00"
    year_1["cleared_at"] = "0001-01-01T03:10:00+08:00"

    # Rule (contract OBS-8): 24 hours for reports; the 2026-01-01 floor for both sources.
    too_old = post_wait(observation_client, user, report_body(old))
    allowed = post_wait(observation_client, user, report_body(oldest_allowed))
    timing = post_wait(
        observation_client, surveyor, timing_body(month_ago, month_ago + timedelta(minutes=9))
    )
    typed_2016 = post_wait(observation_client, surveyor, year_2016)
    typed_1 = post_wait(observation_client, surveyor, year_1)

    assert_detail(too_old, "too_old", ["body", "observed_at"])
    assert allowed.status_code == 201, allowed.text
    assert timing.status_code == 201, timing.text
    assert_detail(typed_2016, "too_old", ["body", "observed_at"])
    assert_detail(typed_1, "too_old", ["body", "observed_at"])
    assert [row.id for row in stored_waits(db_session)] == sorted(
        [allowed.json()["id"], timing.json()["id"]]
    )


# ---------------------------------------------------------------------
# T-O-11: the daily limit (OBS-11)
# ---------------------------------------------------------------------
def test_the_seventh_report_of_a_singapore_day_is_refused_with_429(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-11 (OBS-11): six reports accepted, the seventh -> 429 daily_limit_reached, not
    stored."""
    user = make_access_user()
    joins = [FIXED_NOW - timedelta(hours=hours) for hours in range(1, 8)]  # made-up inputs
    for joined in joins[:6]:
        assert post_wait(observation_client, user, report_body(joined, 10)).status_code == 201

    # Rule (contract OBS-11): OBS_MAX_REPORTS_PER_DAY = 6 per Singapore day.
    seventh = post_wait(observation_client, user, report_body(joins[6], 10))

    assert_error(seventh, 429, "daily_limit_reached")
    assert len(stored_waits(db_session, user.id)) == 6


def test_a_rejected_report_still_counts_for_the_daily_limit(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-11 (OBS-11, C-4): six reports, one rejected by the admin -> the next is still 429
    (counted whatever their status)."""
    user = make_access_user()
    admin = make_access_user(role="admin")
    joins = [FIXED_NOW - timedelta(hours=hours) for hours in range(1, 8)]  # made-up inputs
    ids = [
        post_wait(observation_client, user, report_body(joined, 10)).json()["id"]
        for joined in joins[:6]
    ]
    rejected = review(observation_client, admin, ids[0], decision="rejected", cause="test_entry")
    assert rejected.status_code == 200, rejected.text

    # Rule (contract OBS-11): the count includes rejected rows.
    response = post_wait(observation_client, user, report_body(joins[6], 10))

    assert_error(response, 429, "daily_limit_reached")
    assert len(stored_waits(db_session, user.id)) == 6


def test_reports_created_the_previous_singapore_day_do_not_count(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-11 (OBS-11): six reports created at 23:59:59 Singapore time the day before
    (2026-11-18 15:59:59 UTC) leave today's limit untouched."""
    user = make_access_user()
    yesterday_end = datetime(2026, 11, 18, 15, 59, 59, tzinfo=UTC)  # made-up test input
    for hours in range(6):
        factories.make_wait_observation(
            db_session,
            source="user_report",
            user_id=user.id,
            observed_at=datetime(2026, 11, 18, 2 + hours, tzinfo=UTC),
            created_at=yesterday_end,
        )
    db_session.commit()

    # Rule (contract OBS-11): the day is the Singapore day of the request time.
    response = post_wait(observation_client, user, report_body(FIXED_NOW - timedelta(hours=1)))

    assert response.status_code == 201, response.text
    assert len(stored_waits(db_session, user.id)) == 7


def test_a_field_surveyor_has_no_daily_limit(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-11 (OBS-11, design C7): ten field timings of one surveyor on one day are stored."""
    surveyor = make_access_user(role="field_surveyor")
    starts = [FIXED_NOW - timedelta(hours=10) + timedelta(minutes=30 * k) for k in range(10)]

    # Rule (contract OBS-11): field timings are not limited.
    answers = [
        post_wait(observation_client, surveyor, timing_body(start, start + timedelta(minutes=10)))
        for start in starts
    ]

    assert [answer.status_code for answer in answers] == [201] * 10
    assert len(stored_waits(db_session, surveyor.id)) == 10


# ---------------------------------------------------------------------
# T-O-12, T-O-13: the slot (OBS-10, OBS-13)
# ---------------------------------------------------------------------
def test_the_same_post_twice_answers_the_stored_row_with_200(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-12 (OBS-10, roadmap "duplicate slot returns the stored row"): 201 then 200 with the
    same id and one row; the same slot with another wait -> 200 with the FIRST row
    unchanged."""
    user = make_access_user()
    joined = FIXED_NOW - timedelta(hours=2)  # made-up test input
    first = post_wait(observation_client, user, report_body(joined, 12))

    # Rule (contract OBS-10): a held slot answers 200 with the stored row.
    again = post_wait(observation_client, user, report_body(joined, 12))
    other_wait = post_wait(observation_client, user, report_body(joined, 45, travel_mode="bus"))

    assert first.status_code == 201, first.text
    assert again.status_code == 200, again.text
    assert again.json() == first.json()
    assert other_wait.status_code == 200, other_wait.text
    assert other_wait.json() == first.json()
    (row,) = stored_waits(db_session, user.id)
    assert (row.wait_minutes, row.travel_mode, row.quality_status) == (
        Decimal("12.00"),
        "car",
        "accepted",
    )


def test_a_held_slot_is_answered_before_the_daily_limit_is_checked(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-12 (OBS-10 before OBS-11): after six reports the same post again answers 200 with
    the stored row, not 429, and nothing new is stored."""
    user = make_access_user()
    joins = [FIXED_NOW - timedelta(hours=hours) for hours in range(1, 7)]  # made-up inputs
    answers = [post_wait(observation_client, user, report_body(joined, 10)) for joined in joins]
    assert [answer.status_code for answer in answers] == [201] * 6

    # Rule (contract OBS-10): a held slot answers its stored row; nothing more is checked.
    again = post_wait(observation_client, user, report_body(joins[0], 10))

    assert again.status_code == 200, again.text
    assert again.json() == answers[0].json()
    assert len(stored_waits(db_session, user.id)) == 6


def test_a_rejected_row_frees_its_slot_and_the_new_row_is_flagged_as_resubmission(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-12 (OBS-10, AUTO-3): after the first row is rejected, the same post -> 201 and the
    new row is flagged "flag:resubmission(id=<first>)"."""
    user = make_access_user()
    admin = make_access_user(role="admin")
    joined = FIXED_NOW - timedelta(hours=2)  # made-up test input
    first_id = post_wait(observation_client, user, report_body(joined, 12)).json()["id"]
    rejected = review(
        observation_client, admin, first_id, decision="rejected", cause="typing_error_confirmed"
    )
    assert rejected.status_code == 200, rejected.text

    # Rule (contract OBS-10): the slot index is partial; a rejected row frees it.
    response = post_wait(observation_client, user, report_body(joined, 12))

    assert response.status_code == 201, response.text
    assert response.json()["id"] != first_id
    assert response.json()["quality_status"] == "flagged"
    rows = stored_waits(db_session, user.id)
    assert [(row.id, row.quality_status) for row in rows] == [
        (first_id, "rejected"),
        (response.json()["id"], "flagged"),
    ]
    assert rows[1].quality_notes == f"flag:resubmission(id={first_id})"


def test_a_race_lost_on_the_slot_index_answers_the_stored_row(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-O-13 (OBS-13): find_slot misses the stored row once (as if a concurrent post had not
    committed yet); the insert hits uq_wait_observations_user_slot; the answer is 200 with
    the stored row, which is unchanged."""
    user = make_access_user()
    joined = FIXED_NOW - timedelta(hours=2)  # made-up test input
    first = post_wait(observation_client, user, report_body(joined, 12))
    assert first.status_code == 201, first.text
    real_find_slot = wait_repo.find_slot
    calls: list[datetime] = []

    def miss_once(session: Session, **keys: Any) -> Any:
        calls.append(keys["observed_at"])
        if len(calls) == 1:
            return None
        return real_find_slot(session, **keys)

    monkeypatch.setattr(wait_repo, "find_slot", miss_once)

    # Rule (contract OBS-13): a slot violation is answered with the stored row.
    response = post_wait(observation_client, user, report_body(joined, 12))

    assert len(calls) == 2
    assert response.status_code == 200, response.text
    assert response.json() == first.json()
    (row,) = stored_waits(db_session, user.id)
    assert (row.quality_status, row.quality_notes) == ("accepted", "auto:accepted")


# ---------------------------------------------------------------------
# T-O-14, T-O-15: entry closed and the demonstration API
# ---------------------------------------------------------------------
def test_entry_closed_refuses_every_post_and_stores_nothing(
    observation_client: TestClient,
    api_app: FastAPI,
    db_session: Session,
    make_access_user: MakeAccessUser,
) -> None:
    """T-O-14 (OBS-2, TST6-10): with obs_entry_enabled False -> 403 observation_entry_closed
    for a report and a field timing, nothing stored; anonymous -> 401; the default of the
    setting is False."""
    use_api_settings(api_app, make_observation_settings(obs_entry_enabled=False))
    user = make_access_user()
    surveyor = make_access_user(role="field_surveyor")
    joined = FIXED_NOW - timedelta(hours=1)  # made-up test input

    # Rule (contract OBS-2): entry closed until decision 9.
    report = post_wait(observation_client, user, report_body(joined))
    timing = post_wait(
        observation_client, surveyor, timing_body(joined, joined + timedelta(minutes=5))
    )
    anonymous = observation_client.post(OBSERVATIONS_URL, json=report_body(joined))

    assert_error(report, 403, "observation_entry_closed")
    assert_error(timing, 403, "observation_entry_closed")
    assert_error(anonymous, 401, "not_authenticated")
    assert stored_waits(db_session) == []
    assert Settings.model_fields["obs_entry_enabled"].default is False


def test_the_demonstration_api_refuses_the_four_write_routes(
    observation_client: TestClient,
    api_app: FastAPI,
    db_session: Session,
    make_access_user: MakeAccessUser,
) -> None:
    """T-O-15 (API6-3, roadmap "observation entry refused in demonstration mode"): the four
    write routes -> 403 demo_mode_read_only, with and without a token; my-reports still
    answers 200; nothing is stored."""
    use_api_settings(api_app, make_demo_api_settings())
    admin = make_access_user(role="admin")
    surveyor = make_access_user(role="field_surveyor")
    joined = FIXED_NOW - timedelta(hours=1)  # made-up test input
    writes: list[tuple[str, str, dict[str, Any] | None, ApiUser]] = [
        ("POST", "/observations", report_body(joined), admin),
        (
            "POST",
            "/observations/throughput",
            {
                "checkpoint": "WOODLANDS",
                "direction": "SG_TO_MY",
                "travel_mode": "car",
                "observed_at": (joined - timedelta(minutes=10)).isoformat(),
                "period_seconds": 600,
                "vehicles_counted": 42,
            },
            surveyor,
        ),
        ("DELETE", "/observations/throughput/1", None, admin),
        (
            "PATCH",
            "/observations/1/review",
            {"decision": "accepted", "note": "made-up review note"},
            admin,
        ),
    ]

    # Rule (contract API6-3): refuse_in_demo_mode runs first, whoever asks.
    for method, path, body, account in writes:
        signed = observation_client.request(
            method, api_url(path), json=body, headers=account.headers
        )
        anonymous = observation_client.request(method, api_url(path), json=body)
        assert_error(signed, 403, "demo_mode_read_only")
        assert_error(anonymous, 403, "demo_mode_read_only")
    reports = observation_client.get(api_url("/observations/my-reports"), headers=admin.headers)

    assert reports.status_code == 200, reports.text
    assert reports.json() == {"items": [], "next_before_id": None}
    assert stored_waits(db_session) == []


# ---------------------------------------------------------------------
# T-O-16: stored values (OBS-15)
# ---------------------------------------------------------------------
def test_a_time_with_an_offset_and_microseconds_is_stored_as_the_same_instant(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-16 (OBS-15): +08:00 times with microseconds keep their instant and microseconds;
    the wait is computed from them exactly (12 min 30.5 s -> 12.51)."""
    surveyor = make_access_user(role="field_surveyor")
    body = timing_body(FIXED_NOW, FIXED_NOW, direction="MY_TO_SG", travel_mode="motorcycle")
    body["observed_at"] = "2026-11-19T12:15:30.123456+08:00"  # made-up test input
    body["cleared_at"] = "2026-11-19T12:28:00.623456+08:00"

    # Rule (contract OBS-15): nothing is rounded, moved or replaced.
    response = post_wait(observation_client, surveyor, body)

    assert response.status_code == 201, response.text
    (row,) = stored_waits(db_session, surveyor.id)
    assert row.observed_at == datetime(2026, 11, 19, 4, 15, 30, 123456, tzinfo=UTC)
    assert row.observed_at.microsecond == 123456
    assert row.cleared_at == datetime(2026, 11, 19, 4, 28, 0, 623456, tzinfo=UTC)
    assert row.wait_minutes == Decimal("12.51")
    assert (row.direction, row.travel_mode) == ("MY_TO_SG", "motorcycle")
    assert row.location_id == factories.get_location(db_session, "WOODLANDS").id
    assert parse(response.json()["observed_at"]) == row.observed_at
