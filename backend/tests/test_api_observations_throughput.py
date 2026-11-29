"""Throughput counts: POST, GET and DELETE /api/v1/observations/throughput (contract 5.5).

What is checked here (tests T-O-50 to T-O-56):

- only a field_surveyor posts a count; entry closed refuses (THR-1);
- an unknown checkpoint and a checkpoint without cameras are refused (THR-2,
  THR-3);
- the counting period must have ended, and no count is older than the floor
  (THR-4, roadmap "period not ended");
- a period that overlaps a stored count of the same checkpoint, direction and
  mode is refused whoever counted; an identical count answers 200 (THR-5,
  roadmap "overlapping period");
- short counts are stored (THR-6); the list (THR-7); delete by the admin only
  (THR-8, roadmap "delete by admin only").

How the tests are built (contract 14.1): "observation_client" (entry open,
clock FIXED_NOW = 2026-11-19 06:00 UTC), accounts from make_access_user only
(TST6-9), settings set explicitly (TST6-10). Every count is a MADE-UP test
input inside the rolled-back test transaction.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ThroughputObservation
from tests.api_fixtures import ApiUser, api_url, assert_error
from tests.collection_fixtures import use_api_settings
from tests.ground_truth_fixtures import (
    FIXED_NOW,
    count_body,
    make_observation_settings,
    post_count,
)

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

MakeAccessUser = Callable[..., ApiUser]
COUNTS_URL: str = api_url("/observations/throughput")


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def stored_counts(db_session: Session) -> list[ThroughputObservation]:
    """Every stored count, oldest id first, freshly read."""
    db_session.expire_all()
    statement = select(ThroughputObservation).order_by(ThroughputObservation.id)
    return list(db_session.execute(statement).scalars())


def assert_detail(response: httpx.Response, error_type: str, loc: list[str]) -> None:
    """A 422 validation_error with exactly one detail of this type at this place."""
    assert_error(response, 422, "validation_error")
    details = response.json()["error"]["details"]
    assert [(detail["type"], detail["loc"]) for detail in details] == [(error_type, loc)], (
        response.text
    )


def counted(client: TestClient, surveyor: ApiUser, start: datetime, **values: Any) -> int:
    """Post a made-up count that must be stored (201); returns its id."""
    response = post_count(client, surveyor, count_body(observed_at=start, **values))
    assert response.status_code == 201, response.text
    return response.json()["id"]


# ---------------------------------------------------------------------
# T-O-50: who may post (THR-1)
# ---------------------------------------------------------------------
def test_a_field_surveyor_stores_a_field_count(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-O-50 (THR-1, THR-6): 201, source field_count, period_ends_at = start + period,
    created_at = the request time."""
    caplog.set_level(logging.INFO, logger="app")
    surveyor = make_access_user(role="field_surveyor")
    start = FIXED_NOW - timedelta(hours=1)  # made-up test input

    # Rule (contract THR-1): role field_surveyor.
    response = post_count(observation_client, surveyor, count_body(observed_at=start, lanes_open=3))

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["source"] == "field_count"
    assert datetime.fromisoformat(body["observed_at"]) == start
    assert datetime.fromisoformat(body["period_ends_at"]) == start + timedelta(seconds=600)
    assert (body["period_seconds"], body["vehicles_counted"], body["lanes_open"]) == (600, 42, 3)
    (row,) = stored_counts(db_session)
    assert (row.id, row.source, row.created_at, row.travel_mode) == (
        body["id"],
        "field_count",
        FIXED_NOW,
        "car",
    )


@pytest.mark.parametrize(("role", "guest"), [("user", False), ("admin", False),
                                             ("user", True)])  # fmt: skip
def test_other_roles_may_not_post_a_count(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    role: str,
    guest: bool,
) -> None:
    """T-O-50 (THR-1): user, admin and guest -> 403 insufficient_role; nothing stored."""
    account = make_access_user(role=role, guest=guest)

    # Rule (contract THR-1): require_roles("field_surveyor").
    response = post_count(
        observation_client, account, count_body(observed_at=FIXED_NOW - timedelta(hours=1))
    )

    assert_error(response, 403, "insufficient_role")
    assert stored_counts(db_session) == []


def test_an_anonymous_count_is_401_and_entry_closed_is_403(
    observation_client: TestClient,
    api_app: FastAPI,
    db_session: Session,
    make_access_user: MakeAccessUser,
) -> None:
    """T-O-50 (THR-1, OBS-2): no token -> 401; entry closed -> 403 observation_entry_closed;
    nothing stored."""
    surveyor = make_access_user(role="field_surveyor")
    body = count_body(observed_at=FIXED_NOW - timedelta(hours=1))  # made-up test input

    # Rule (contract THR-1): token needed; closed until decision 9.
    anonymous = observation_client.post(COUNTS_URL, json=body)
    use_api_settings(api_app, make_observation_settings(obs_entry_enabled=False))
    closed = post_count(observation_client, surveyor, body)

    assert_error(anonymous, 401, "not_authenticated")
    assert_error(closed, 403, "observation_entry_closed")
    assert stored_counts(db_session) == []


# ---------------------------------------------------------------------
# T-O-51: the period must have ended (THR-4)
# ---------------------------------------------------------------------
def test_a_period_that_has_not_ended_is_refused(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-51 (THR-4, roadmap "period not ended"): ending at now + 121 s -> 422
    period_not_ended at observed_at; ending at now + 120 s -> 201."""
    surveyor = make_access_user(role="field_surveyor")
    late_start = FIXED_NOW + timedelta(seconds=121) - timedelta(seconds=600)  # made-up
    edge_start = FIXED_NOW + timedelta(seconds=120) - timedelta(seconds=600)

    # Rule (contract THR-4): observed_at + period <= now + OBS_CLOCK_SKEW_SECONDS.
    late = post_count(observation_client, surveyor, count_body(observed_at=late_start))
    edge = post_count(
        observation_client, surveyor, count_body(observed_at=edge_start, travel_mode="bus")
    )

    assert_detail(late, "period_not_ended", ["body", "observed_at"])
    assert edge.status_code == 201, edge.text
    assert [row.travel_mode for row in stored_counts(db_session)] == ["bus"]


@pytest.mark.parametrize("madeup_start", ["2016-11-20T07:00:00+08:00", "0001-01-01T03:00:00+08:00"])
def test_a_count_before_the_floor_is_too_old(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    madeup_start: str,
) -> None:
    """T-O-51 (THR-4, GT-4): a typed year 2016 or 0001 -> 422 too_old at observed_at (not
    500); nothing stored."""
    surveyor = make_access_user(role="field_surveyor")
    body = count_body(observed_at=FIXED_NOW)
    body["observed_at"] = madeup_start

    # Rule (contract THR-4): no observed time before 2026-01-01 Singapore.
    response = post_count(observation_client, surveyor, body)

    assert_detail(response, "too_old", ["body", "observed_at"])
    assert stored_counts(db_session) == []


def test_a_count_thirty_days_old_is_stored(
    observation_client: TestClient, make_access_user: MakeAccessUser
) -> None:
    """T-O-51 (THR-4): no other age limit (sheets are typed later)."""
    surveyor = make_access_user(role="field_surveyor")

    # Rule (contract THR-4): only the floor limits the age.
    response = post_count(
        observation_client, surveyor, count_body(observed_at=FIXED_NOW - timedelta(days=30))
    )

    assert response.status_code == 201, response.text


# ---------------------------------------------------------------------
# T-O-52: overlap (THR-5)
# ---------------------------------------------------------------------
def test_an_overlapping_period_is_refused_whoever_counted(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-52 (THR-5, F6-9, roadmap "overlapping period"): [t, t+600] stored; [t+300, t+900]
    by the same or by another surveyor -> 409 throughput_period_overlaps."""
    first_surveyor = make_access_user(role="field_surveyor")
    second_surveyor = make_access_user(role="field_surveyor")
    start = FIXED_NOW - timedelta(hours=2)  # made-up test input
    first = counted(observation_client, first_surveyor, start)
    overlapping = count_body(observed_at=start + timedelta(seconds=300), vehicles_counted=50)

    # Rule (contract THR-5): overlap per checkpoint, direction and mode, for everybody.
    same = post_count(observation_client, first_surveyor, overlapping)
    other = post_count(observation_client, second_surveyor, overlapping)

    assert_error(same, 409, "throughput_period_overlaps")
    assert_error(other, 409, "throughput_period_overlaps")
    assert [row.id for row in stored_counts(db_session)] == [first]


def test_the_same_start_with_other_values_is_refused(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-52 (THR-5, THR-6): the same start with another number of vehicles is an overlap,
    not an identical count -> 409; the stored count is unchanged."""
    surveyor = make_access_user(role="field_surveyor")
    start = FIXED_NOW - timedelta(hours=2)  # made-up test input
    counted(observation_client, surveyor, start, vehicles_counted=42)

    # Rule (contract THR-5): identical only with the same four values.
    response = post_count(
        observation_client, surveyor, count_body(observed_at=start, vehicles_counted=43)
    )

    assert_error(response, 409, "throughput_period_overlaps")
    assert [row.vehicles_counted for row in stored_counts(db_session)] == [42]


def test_touching_periods_and_another_mode_are_stored(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-52 (THR-5): periods that only touch do not overlap; another mode, direction or
    checkpoint is another scope."""
    surveyor = make_access_user(role="field_surveyor")
    start = FIXED_NOW - timedelta(hours=2)  # made-up test inputs
    counted(observation_client, surveyor, start)

    # Rule (contract THR-5): strict overlap; scope checkpoint, direction, mode.
    touching_after = post_count(
        observation_client, surveyor, count_body(observed_at=start + timedelta(seconds=600))
    )
    touching_before = post_count(
        observation_client,
        surveyor,
        count_body(observed_at=start - timedelta(seconds=300), period_seconds=300),
    )
    motorcycles = post_count(
        observation_client, surveyor, count_body(observed_at=start, travel_mode="motorcycle")
    )
    other_direction = post_count(
        observation_client, surveyor, count_body(observed_at=start, direction="MY_TO_SG")
    )
    tuas = post_count(
        observation_client, surveyor, count_body(observed_at=start, checkpoint="TUAS")
    )

    assert [
        response.status_code
        for response in (touching_after, touching_before, motorcycles, other_direction, tuas)
    ] == [201] * 5
    assert len(stored_counts(db_session)) == 6


def test_the_same_count_again_answers_200_with_the_stored_count(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-52 (THR-5, API6-4): an identical re-post -> 200 with the same id and body; one
    row."""
    surveyor = make_access_user(role="field_surveyor")
    body = count_body(observed_at=FIXED_NOW - timedelta(hours=2), lanes_open=2)  # made-up
    first = post_count(observation_client, surveyor, body)

    # Rule (contract THR-5): a re-posted sheet row is harmless.
    again = post_count(observation_client, surveyor, body)

    assert first.status_code == 201, first.text
    assert again.status_code == 200, again.text
    assert again.json() == first.json()
    assert len(stored_counts(db_session)) == 1


# ---------------------------------------------------------------------
# T-O-53, T-O-54: checkpoint and short counts (THR-2, THR-3, THR-6)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("checkpoint", "error_type"),
    [
        ("MADEUP_CP", "unknown_checkpoint"),
        ("JB_CIQ", "no_camera_coverage"),
        ("SECOND_LINK", "no_camera_coverage"),
    ],
)
def test_an_unknown_checkpoint_or_one_without_cameras_is_refused(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    checkpoint: str,
    error_type: str,
) -> None:
    """T-O-53 (THR-2, THR-3, C-7): 422 with its type at ["body", "checkpoint"]."""
    surveyor = make_access_user(role="field_surveyor")

    # Rule (contract THR-2, THR-3): counts only at WOODLANDS and TUAS.
    response = post_count(
        observation_client,
        surveyor,
        count_body(observed_at=FIXED_NOW - timedelta(hours=1), checkpoint=checkpoint),
    )

    assert_detail(response, error_type, ["body", "checkpoint"])
    assert stored_counts(db_session) == []


def test_a_120_second_count_is_stored(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-54 (THR-6): shorter than THROUGHPUT_MIN_PERIOD_SECONDS (300) is still stored."""
    surveyor = make_access_user(role="field_surveyor")

    # Rule (contract THR-6): short counts are stored (not used by LL-3).
    response = post_count(
        observation_client,
        surveyor,
        count_body(observed_at=FIXED_NOW - timedelta(hours=1), period_seconds=120),
    )

    assert response.status_code == 201, response.text
    assert [row.period_seconds for row in stored_counts(db_session)] == [120]


@pytest.mark.parametrize(
    ("key", "value", "error_type"),
    [
        ("travel_mode", None, "missing"),
        ("travel_mode", "other", "literal_error"),
        ("period_seconds", 3601, "less_than_equal"),
        ("vehicles_counted", -1, "greater_than_equal"),
        ("source", "field_count", "extra_forbidden"),
    ],
)
def test_the_count_body_is_checked_by_the_schema(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    key: str,
    value: Any,
    error_type: str,
) -> None:
    """T-O-53 (section 4.7, ThroughputCreate): the travel mode is required and comes from
    car, motorcycle, bus, mixed; period 1 to 3600; vehicles at least 0; no source key."""
    surveyor = make_access_user(role="field_surveyor")
    body = count_body(observed_at=FIXED_NOW - timedelta(hours=1))  # made-up test input
    if value is None:
        body.pop(key)
    else:
        body[key] = value

    # Rule (contract 4.7): the schema refuses before the service runs.
    response = post_count(observation_client, surveyor, body)

    assert_detail(response, error_type, ["body", key])
    assert stored_counts(db_session) == []


# ---------------------------------------------------------------------
# T-O-55: the list (THR-7)
# ---------------------------------------------------------------------
def test_the_list_is_newest_first_with_filters_and_a_cursor(
    observation_client: TestClient, make_access_user: MakeAccessUser
) -> None:
    """T-O-55 (THR-7): field_surveyor and admin read it; filters by checkpoint, direction and
    mode; limit 2 gives next_before_id."""
    surveyor = make_access_user(role="field_surveyor")
    admin = make_access_user(role="admin")
    start = FIXED_NOW - timedelta(hours=3)  # made-up test inputs
    woodlands_car = counted(observation_client, surveyor, start)
    tuas_car = counted(observation_client, surveyor, start, checkpoint="TUAS")
    woodlands_bus = counted(observation_client, surveyor, start, travel_mode="bus")
    back = counted(observation_client, surveyor, start, direction="MY_TO_SG")

    # Rule (contract THR-7): newest first, optional filters, before_id cursor.
    by_surveyor = observation_client.get(COUNTS_URL, headers=surveyor.headers)
    by_admin = observation_client.get(COUNTS_URL, headers=admin.headers)
    tuas = observation_client.get(COUNTS_URL, params={"checkpoint": "TUAS"}, headers=admin.headers)
    buses = observation_client.get(COUNTS_URL, params={"travel_mode": "bus"}, headers=admin.headers)
    returning = observation_client.get(
        COUNTS_URL, params={"direction": "MY_TO_SG"}, headers=admin.headers
    )
    page = observation_client.get(COUNTS_URL, params={"limit": 2}, headers=admin.headers)
    rest = observation_client.get(
        COUNTS_URL, params={"limit": 2, "before_id": woodlands_bus}, headers=admin.headers
    )

    newest_first = [back, woodlands_bus, tuas_car, woodlands_car]
    assert by_surveyor.status_code == 200, by_surveyor.text
    assert [item["id"] for item in by_surveyor.json()["items"]] == newest_first
    assert by_admin.json() == by_surveyor.json()
    assert [item["id"] for item in tuas.json()["items"]] == [tuas_car]
    assert tuas.json()["items"][0]["checkpoint"] == "TUAS"
    assert [item["id"] for item in buses.json()["items"]] == [woodlands_bus]
    assert [item["id"] for item in returning.json()["items"]] == [back]
    assert [item["id"] for item in page.json()["items"]] == [back, woodlands_bus]
    assert page.json()["next_before_id"] == woodlands_bus
    assert [item["id"] for item in rest.json()["items"]] == [tuas_car, woodlands_car]
    assert rest.json()["next_before_id"] == woodlands_car


@pytest.mark.parametrize(("role", "guest"), [("user", False), ("user", True)])
def test_users_and_guests_may_not_read_the_counts(
    observation_client: TestClient, make_access_user: MakeAccessUser, role: str, guest: bool
) -> None:
    """T-O-55 (THR-7): user and guest -> 403 insufficient_role; anonymous -> 401."""
    account = make_access_user(role=role, guest=guest)

    # Rule (contract THR-7): roles field_surveyor and admin.
    response = observation_client.get(COUNTS_URL, headers=account.headers)
    anonymous = observation_client.get(COUNTS_URL)

    assert_error(response, 403, "insufficient_role")
    assert_error(anonymous, 401, "not_authenticated")


def test_an_unknown_checkpoint_in_the_query_is_422(
    observation_client: TestClient, make_access_user: MakeAccessUser
) -> None:
    """T-O-55 (THR-7): 422 unknown_checkpoint at ["query", "checkpoint"]."""
    admin = make_access_user(role="admin")

    # Rule (contract THR-7): the filter code must exist.
    response = observation_client.get(
        COUNTS_URL, params={"checkpoint": "MADEUP_CP"}, headers=admin.headers
    )

    assert_detail(response, "unknown_checkpoint", ["query", "checkpoint"])


# ---------------------------------------------------------------------
# T-O-56: delete (THR-8)
# ---------------------------------------------------------------------
def test_the_admin_deletes_a_count_with_204_and_no_body(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-O-56 (THR-8, roadmap "delete by admin only"): 204 with an empty body; the row is
    gone; one INFO line "throughput count deleted id=<id>"."""
    caplog.set_level(logging.INFO, logger="app")
    surveyor = make_access_user(role="field_surveyor")
    admin = make_access_user(role="admin")
    count_id = counted(observation_client, surveyor, FIXED_NOW - timedelta(hours=1))
    kept = counted(observation_client, surveyor, FIXED_NOW - timedelta(hours=2))

    # Rule (contract THR-8): admin only; 204, no body.
    response = observation_client.delete(
        api_url(f"/observations/throughput/{count_id}"), headers=admin.headers
    )

    assert response.status_code == 204
    assert response.content == b""
    assert [row.id for row in stored_counts(db_session)] == [kept]
    lines = [r.getMessage() for r in caplog.records if r.name == "app.services.observations"]
    assert f"throughput count deleted id={count_id}" in lines


def test_a_field_surveyor_may_not_delete_and_an_unknown_id_is_404(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-56 (THR-8): field_surveyor -> 403 insufficient_role (the row stays); unknown id ->
    404 not_found."""
    surveyor = make_access_user(role="field_surveyor")
    admin = make_access_user(role="admin")
    count_id = counted(observation_client, surveyor, FIXED_NOW - timedelta(hours=1))

    # Rule (contract THR-8): require_roles("admin"); not_found when absent.
    by_surveyor = observation_client.delete(
        api_url(f"/observations/throughput/{count_id}"), headers=surveyor.headers
    )
    unknown = observation_client.delete(
        api_url(f"/observations/throughput/{count_id + 1_000_000}"), headers=admin.headers
    )

    assert_error(by_surveyor, 403, "insufficient_role")
    assert_error(unknown, 404, "not_found")
    assert [row.id for row in stored_counts(db_session)] == [count_id]


def test_a_deleted_count_can_be_entered_again(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-56 (THR-8): a mistyped count is deleted and entered again (no update endpoint)."""
    surveyor = make_access_user(role="field_surveyor")
    admin = make_access_user(role="admin")
    start = FIXED_NOW - timedelta(hours=1)  # made-up test input
    wrong = counted(observation_client, surveyor, start, vehicles_counted=420)
    deleted = observation_client.delete(
        api_url(f"/observations/throughput/{wrong}"), headers=admin.headers
    )
    assert deleted.status_code == 204

    # Rule (contract THR-8): delete, then post the right value.
    response = post_count(
        observation_client, surveyor, count_body(observed_at=start, vehicles_counted=42)
    )

    assert response.status_code == 201, response.text
    assert [row.vehicles_counted for row in stored_counts(db_session)] == [42]
