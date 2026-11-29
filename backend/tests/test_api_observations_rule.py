"""The automatic quality rule of POST /api/v1/observations (Phase 6 contract, section 5.3).

Each outcome of the rule (tests T-O-20 to T-O-30):

- accepted: no flag, a registered account;
- pending: a guest's report without a flag (AUTO-5);
- flagged by overlap: a report that overlaps the account's own report at the
  same checkpoint (AUTO-3), a field timing that overlaps the account's own
  timing at ANY checkpoint (AUTO-2);
- flagged by resubmission: a report that overlaps the account's REJECTED report
  (AUTO-3), also a 0-minute report posted again (same join time always
  overlaps, C-33);
- flagged by the median: a report far from the median of at least two accepted
  neighbours (AUTO-4).

The rule never answers "rejected", never changes a measured value (AUTO-6) and
never reads a camera row, a score or a model output (AUTO-7, AUTO-8).

How the tests are built (contract 14.1): "observation_client" (entry open,
clock FIXED_NOW), accounts from make_access_user only (TST6-9). Neighbours of
other accounts are inserted with the Phase 2 factory and committed before the
request ("arrange, commit, act, look"). Every time, wait and row is a MADE-UP
test input inside the rolled-back test transaction. quality_notes are read
from the stored rows or the admin's queue, never from the reporter's answer.
"""

import ast
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import WaitObservation
from tests import factories
from tests.api_fixtures import ApiUser, api_url
from tests.ground_truth_fixtures import FIXED_NOW, post_wait, review, wait_body

MakeAccessUser = Callable[..., ApiUser]
BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# Contract AUTO-8, typed from the contract: what the rule's two files never import.
FORBIDDEN_IMPORTS: tuple[str, ...] = (
    "app.ml.scoring",
    "app.ml.references",
    "app.ml.littles_law",
    "app.repositories.traffic_records",
    "app.repositories.traffic_reads",
    "app.services.traffic",
    "app.models.collected",
)
# The models of app.models.collected, which "from app.models import ..." would reach.
COLLECTED_MODEL_NAMES: frozenset[str] = frozenset(
    {"TrafficRecord", "TrafficImage", "WeatherRecord", "ApiCollectionLog"}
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


def report(client: TestClient, user: ApiUser, joined: datetime, wait: Any, **values: Any) -> int:
    """Post a made-up user report; it must be stored (201). Returns its id."""
    response = post_wait(client, user, wait_body(observed_at=joined, wait_minutes=wait, **values))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def timing(
    client: TestClient, user: ApiUser, joined: datetime, minutes: float, **values: Any
) -> int:
    """Post a made-up field timing of this length; it must be stored (201). Returns its id."""
    body = wait_body(observed_at=joined, cleared_at=joined + timedelta(minutes=minutes), **values)
    response = post_wait(client, user, body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def reject(client: TestClient, admin: ApiUser, observation_id: int) -> None:
    """The admin rejects a row (cause typing_error_confirmed)."""
    response = review(
        client, admin, observation_id, decision="rejected", cause="typing_error_confirmed"
    )
    assert response.status_code == 200, response.text


def accepted_neighbour(
    db_session: Session,
    joined: datetime,
    wait: str,
    *,
    travel_mode: str = "car",
    quality_status: str = "accepted",
) -> None:
    """A made-up user report of ANOTHER (new) account at Woodlands SG_TO_MY."""
    factories.make_wait_observation(
        db_session,
        source="user_report",
        observed_at=joined,
        wait_minutes=Decimal(wait),
        travel_mode=travel_mode,
        quality_status=quality_status,
    )


def status_and_notes(db_session: Session, observation_id: int) -> tuple[str, str | None]:
    """(quality_status, quality_notes) of a stored row."""
    row = stored(db_session, observation_id)
    return row.quality_status, row.quality_notes


# ---------------------------------------------------------------------
# T-O-20: accepted and pending
# ---------------------------------------------------------------------
@pytest.mark.db
def test_an_ordinary_report_is_accepted_and_a_guest_report_is_pending_in_the_queue(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-20 (AUTO-5, roadmap "a guest's report appears in the review queue as pending"):
    a registered account -> accepted (auto:accepted); a guest -> pending, and the admin sees
    it in the review queue with pending:guest."""
    user = make_access_user()
    guest = make_access_user(guest=True)
    admin = make_access_user(role="admin")

    # Rule (contract AUTO-5): no flag -> accepted, or pending for a guest.
    ordinary = report(observation_client, user, FIXED_NOW - timedelta(hours=5), 10)
    guest_id = report(observation_client, guest, FIXED_NOW - timedelta(hours=3), 10)

    assert status_and_notes(db_session, ordinary) == ("accepted", "auto:accepted")
    assert status_and_notes(db_session, guest_id) == ("pending", "pending:guest")
    assert stored(db_session, guest_id).reviewed_at is None
    queue = observation_client.get(api_url("/observations/review-queue"), headers=admin.headers)
    assert queue.status_code == 200, queue.text
    items = queue.json()["items"]
    assert [item["id"] for item in items] == [guest_id]
    assert items[0]["quality_status"] == "pending"
    assert items[0]["quality_notes"] == "pending:guest"
    assert items[0]["reporter_is_guest"] is True
    assert items[0]["user_id"] == str(guest.id)


# ---------------------------------------------------------------------
# T-O-21 to T-O-24: overlap and resubmission
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_report_overlapping_the_accounts_report_at_the_same_checkpoint_is_flagged(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-21 (AUTO-3): [t, t+20] then [t+10, t+15] at Woodlands -> flagged
    "flag:overlap(id=<first>)"."""
    user = make_access_user()
    joined = FIXED_NOW - timedelta(hours=4)  # made-up test input
    first = report(observation_client, user, joined, 20)

    # Rule (contract AUTO-3): overlap at this checkpoint -> flag.
    second = report(observation_client, user, joined + timedelta(minutes=10), 5)

    assert status_and_notes(db_session, first) == ("accepted", "auto:accepted")
    assert status_and_notes(db_session, second) == ("flagged", f"flag:overlap(id={first})")


@pytest.mark.db
def test_the_same_overlap_at_another_checkpoint_is_accepted(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-22 (AUTO-3): a report is compared with the account's reports at THIS checkpoint
    only (a crossing passes two complexes)."""
    user = make_access_user()
    joined = FIXED_NOW - timedelta(hours=4)  # made-up test input
    report(observation_client, user, joined, 20)

    # Rule (contract AUTO-3): location_id = this checkpoint.
    second = report(observation_client, user, joined + timedelta(minutes=10), 5, checkpoint="TUAS")

    assert status_and_notes(db_session, second) == ("accepted", "auto:accepted")


@pytest.mark.db
def test_a_field_timing_overlapping_the_accounts_timing_at_another_checkpoint_is_flagged(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-23 (AUTO-2): a surveyor cannot stand in two queues: an overlap at ANY checkpoint
    is flagged."""
    surveyor = make_access_user(role="field_surveyor")
    joined = FIXED_NOW - timedelta(hours=5)  # made-up test input
    first = timing(observation_client, surveyor, joined, 20)

    # Rule (contract AUTO-2): location_id None (any checkpoint).
    second = timing(
        observation_client, surveyor, joined + timedelta(minutes=10), 15, checkpoint="TUAS"
    )

    assert status_and_notes(db_session, second) == ("flagged", f"flag:overlap(id={first})")


@pytest.mark.db
def test_a_field_timing_that_only_touches_the_previous_one_is_accepted(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-23 (AUTO-1, AUTO-2): [t, t+20] and [t+20, t+35]: touching end-to-start is no
    overlap."""
    surveyor = make_access_user(role="field_surveyor")
    joined = FIXED_NOW - timedelta(hours=5)  # made-up test input
    timing(observation_client, surveyor, joined, 20)

    # Rule (contract AUTO-1): rows that only touch do not overlap.
    second = timing(observation_client, surveyor, joined + timedelta(minutes=20), 15)

    assert status_and_notes(db_session, second) == ("accepted", "auto:accepted")


@pytest.mark.db
def test_a_field_timing_overlapping_only_a_rejected_timing_is_accepted(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-23 (AUTO-2): rejected rows are left out, so a mistyped sheet row can be rejected
    and entered again."""
    surveyor = make_access_user(role="field_surveyor")
    admin = make_access_user(role="admin")
    joined = FIXED_NOW - timedelta(hours=5)  # made-up test input
    first = timing(observation_client, surveyor, joined, 20)
    reject(observation_client, admin, first)

    # Rule (contract AUTO-2): include_rejected False.
    second = timing(observation_client, surveyor, joined + timedelta(minutes=5), 10)

    assert status_and_notes(db_session, second) == ("accepted", "auto:accepted")


@pytest.mark.db
def test_a_report_overlapping_the_accounts_rejected_report_is_flagged_as_resubmission(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-24 (AUTO-3, roadmap "flagged by resubmission"): overlap with a REJECTED report ->
    "flag:resubmission(id=<first>)" (a rejected report cannot be accepted by posting it
    again)."""
    user = make_access_user()
    admin = make_access_user(role="admin")
    joined = FIXED_NOW - timedelta(hours=6)  # made-up test input
    first = report(observation_client, user, joined, 20)
    reject(observation_client, admin, first)

    # Rule (contract AUTO-3): rejected overlap -> resubmission flag.
    second = report(observation_client, user, joined + timedelta(minutes=5), 5)

    assert status_and_notes(db_session, second) == (
        "flagged",
        f"flag:resubmission(id={first})",
    )


@pytest.mark.db
@pytest.mark.parametrize("second_wait", [0, 15])
def test_a_rejected_zero_minute_report_cannot_be_posted_again_unflagged(
    observation_client: TestClient,
    db_session: Session,
    make_access_user: MakeAccessUser,
    second_wait: int,
) -> None:
    """T-O-24 (AUTO-1, C-33): a 0-minute report, rejected, then posted again with the same
    join time (0 or 15 minutes) -> 201 and flagged "flag:resubmission(id=<first>)": the same
    join time always overlaps."""
    user = make_access_user()
    admin = make_access_user(role="admin")
    joined = FIXED_NOW - timedelta(hours=2)  # made-up test input
    first = report(observation_client, user, joined, 0)
    reject(observation_client, admin, first)

    # Rule (contract AUTO-1): same observed_at always overlaps, also at length 0.
    response = post_wait(
        observation_client, user, wait_body(observed_at=joined, wait_minutes=second_wait)
    )

    assert response.status_code == 201, response.text
    assert status_and_notes(db_session, response.json()["id"]) == (
        "flagged",
        f"flag:resubmission(id={first})",
    )


# ---------------------------------------------------------------------
# T-O-25 to T-O-27: the median
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_report_far_from_the_median_of_two_accepted_neighbours_is_flagged(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-25 (AUTO-4, roadmap "flagged by the median"): neighbours 10 and 12 (median 11):
    a report of 40 -> "flag:median(n=2,median=11.00)"; 31 (exactly 20 away) is accepted."""
    joined = FIXED_NOW - timedelta(hours=3)  # made-up test inputs
    accepted_neighbour(db_session, joined - timedelta(minutes=5), "10")
    accepted_neighbour(db_session, joined + timedelta(minutes=5), "12")
    db_session.commit()
    far_user = make_access_user()
    near_user = make_access_user()

    # Rule (contract AUTO-4): |wait - median| > max(20, 0.5 * median) -> flag.
    far = report(observation_client, far_user, joined, 40)
    near = report(observation_client, near_user, joined, 31)

    assert status_and_notes(db_session, far) == ("flagged", "flag:median(n=2,median=11.00)")
    assert status_and_notes(db_session, near) == ("accepted", "auto:accepted")


@pytest.mark.db
def test_the_median_window_is_inclusive_at_30_minutes(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-25 (AUTO-4): neighbours exactly 30 minutes before and after still count."""
    joined = FIXED_NOW - timedelta(hours=7)  # made-up test inputs
    accepted_neighbour(db_session, joined - timedelta(minutes=30), "10")
    accepted_neighbour(db_session, joined + timedelta(minutes=30), "12")
    db_session.commit()
    user = make_access_user()

    # Rule (contract AUTO-4): window inclusive at both ends.
    far = report(observation_client, user, joined, 40)

    assert status_and_notes(db_session, far) == ("flagged", "flag:median(n=2,median=11.00)")


@pytest.mark.db
def test_one_counted_neighbour_means_no_median_check(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-25 (AUTO-4): only ONE neighbour counts here: one 31 minutes away, one pending and
    one of another mode do not; so a report of 40 is accepted."""
    joined = FIXED_NOW - timedelta(hours=10)  # made-up test inputs
    accepted_neighbour(db_session, joined - timedelta(minutes=5), "10")
    accepted_neighbour(db_session, joined + timedelta(minutes=31), "12")
    accepted_neighbour(db_session, joined + timedelta(minutes=5), "12", quality_status="pending")
    accepted_neighbour(db_session, joined, "12", travel_mode="motorcycle")
    db_session.commit()
    user = make_access_user()

    # Rule (contract AUTO-4): fewer than OBS_CONSISTENCY_MIN_NEIGHBOURS -> no check.
    far = report(observation_client, user, joined, 40)

    assert status_and_notes(db_session, far) == ("accepted", "auto:accepted")


@pytest.mark.db
def test_a_field_timing_far_from_the_median_is_not_flagged(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-26 (AUTO-4): the median check is for user reports only."""
    joined = FIXED_NOW - timedelta(hours=3)  # made-up test inputs
    accepted_neighbour(db_session, joined - timedelta(minutes=5), "10")
    accepted_neighbour(db_session, joined + timedelta(minutes=5), "12")
    db_session.commit()
    surveyor = make_access_user(role="field_surveyor")

    # Rule (contract AUTO-4): user reports only.
    far = timing(observation_client, surveyor, joined, 60)

    assert status_and_notes(db_session, far) == ("accepted", "auto:accepted")


@pytest.mark.db
def test_a_flagged_guest_report_stays_flagged_with_the_flags_in_order(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-27 (AUTO-5): a guest's report with three flags is "flagged" (not pending) and the
    notes are overlap, resubmission, median joined by "; "."""
    joined = FIXED_NOW - timedelta(hours=6)  # made-up test inputs
    accepted_neighbour(db_session, joined - timedelta(minutes=1), "10")
    accepted_neighbour(db_session, joined + timedelta(minutes=9), "12")
    db_session.commit()
    guest = make_access_user(guest=True)
    admin = make_access_user(role="admin")
    first = report(observation_client, guest, joined, 30)  # 19 from the median: no flag
    reject(observation_client, admin, first)
    second = report(observation_client, guest, joined + timedelta(minutes=2), 30)

    # Rule (contract AUTO-5): flags win over the guest's pending.
    third = report(observation_client, guest, joined + timedelta(minutes=4), 60)

    assert status_and_notes(db_session, second) == (
        "flagged",
        f"flag:resubmission(id={first})",
    )
    assert status_and_notes(db_session, third) == (
        "flagged",
        f"flag:overlap(id={second}); flag:resubmission(id={first}); flag:median(n=2,median=11.00)",
    )


# ---------------------------------------------------------------------
# T-O-28: never rejected, values unchanged (AUTO-6)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_no_outcome_is_rejected_and_the_measured_values_are_the_sent_ones(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-28 (AUTO-6): accepted, flagged and pending rows, none rejected; observed_at,
    cleared_at, wait_minutes, travel_mode and direction are exactly what was sent."""
    user = make_access_user()
    guest = make_access_user(guest=True)
    surveyor = make_access_user(role="field_surveyor")
    joined = FIXED_NOW - timedelta(hours=8)  # made-up test inputs
    sent = [
        (user, wait_body(observed_at=joined, wait_minutes="33.33", direction="MY_TO_SG")),
        (user, wait_body(observed_at=joined + timedelta(minutes=1), wait_minutes="0.01",
                         direction="MY_TO_SG")),
        (guest, wait_body(observed_at=joined, wait_minutes="120.25", travel_mode="bus")),
        (surveyor, wait_body(observed_at=joined, cleared_at=joined + timedelta(seconds=61),
                             travel_mode="motorcycle")),
    ]  # fmt: skip

    # Rule (contract AUTO-6): the rule only sets status and notes.
    answers = [post_wait(observation_client, account, body) for account, body in sent]

    assert [answer.status_code for answer in answers] == [201] * 4
    rows = [stored(db_session, answer.json()["id"]) for answer in answers]
    assert [row.quality_status for row in rows] == ["accepted", "flagged", "pending", "accepted"]
    assert "rejected" not in {row.quality_status for row in rows}
    for row, (_, body) in zip(rows, sent, strict=True):
        assert row.observed_at == datetime.fromisoformat(body["observed_at"])
        assert row.travel_mode == body["travel_mode"]
        assert row.direction == body["direction"]
        if "wait_minutes" in body:
            assert row.wait_minutes == Decimal(body["wait_minutes"])
            assert row.cleared_at is None
        else:
            assert row.cleared_at == datetime.fromisoformat(body["cleared_at"])
            assert row.wait_minutes == Decimal("1.02")
        assert row.reviewed_at is None


# ---------------------------------------------------------------------
# T-O-29, T-O-30: the rule never looks at the camera (AUTO-7, AUTO-8)
# ---------------------------------------------------------------------
def imported_names(source: str) -> set[str]:
    """Every module and every "module.name" a Python source imports."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def forbidden_in(source: str) -> list[str]:
    """The imports of AUTO-8 (and collected models through app.models) in a source."""
    found = []
    for name in sorted(imported_names(source)):
        if any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN_IMPORTS):
            found.append(name)
        if name.startswith("app.models.") and name.split(".")[-1] in COLLECTED_MODEL_NAMES:
            found.append(name)
    return found


def test_the_check_finds_a_forbidden_import_in_a_madeup_source() -> None:
    """T-O-29 (AUTO-8): the AST check can fail: three made-up import forms are found."""
    madeup_source = (  # made-up test input
        "from app.ml import scoring\n"
        "import app.repositories.traffic_reads\n"
        "from app.models import TrafficRecord, User\n"
    )

    assert forbidden_in(madeup_source) == [
        "app.ml.scoring",
        "app.models.TrafficRecord",
        "app.repositories.traffic_reads",
    ]


@pytest.mark.parametrize("relative", ["app/services/observations.py", "app/ml/ground_truth.py"])
def test_the_rule_files_import_nothing_about_the_camera_or_the_score(relative: str) -> None:
    """T-O-29 (AUTO-8, GT-3): the service and the ground-truth rules import no score, no
    camera reader, no Little's Law and no collected model."""
    source = (BACKEND_DIR / relative).read_text(encoding="utf-8")

    # Rule (contract AUTO-8): an AST test reads both files.
    assert forbidden_in(source) == []
    assert imported_names(source)  # the file was really parsed


@pytest.mark.db
def test_camera_rows_with_very_different_counts_do_not_change_the_outcome(
    observation_client: TestClient, db_session: Session, make_access_user: MakeAccessUser
) -> None:
    """T-O-30 (AUTO-7): the same report is accepted with "auto:accepted" whether the camera
    rows at that checkpoint show an empty road or a saturated queue (made-up rows)."""
    region = factories.make_camera_region(db_session)  # Woodlands, SG_TO_MY
    calm_at = FIXED_NOW - timedelta(hours=9)  # made-up test inputs
    jam_at = FIXED_NOW - timedelta(hours=4)
    for at, count, saturated, score in ((calm_at, 0, False, 0.0), (jam_at, 400, True, 99.0)):
        for minutes in (-10, -5, 0, 5, 10):
            image = factories.make_traffic_image(
                db_session, camera_id=region.camera_id, captured_at=at + timedelta(minutes=minutes)
            )
            factories.make_traffic_record(
                db_session,
                camera_region_id=region.id,
                image_id=image.id,
                car_count=count,
                motorcycle_count=0,
                bus_count=0,
                heavy_vehicle_count=0,
                vehicle_density=1.0 if saturated else 0.0,
                is_saturated=saturated,
                congestion_score=score,
            )
    db_session.commit()
    calm_user = make_access_user()
    jam_user = make_access_user()

    # Rule (contract AUTO-7): the rule never reads traffic_records.
    calm = report(observation_client, calm_user, calm_at, 45)
    jam = report(observation_client, jam_user, jam_at, 45)

    assert status_and_notes(db_session, calm) == ("accepted", "auto:accepted")
    assert status_and_notes(db_session, jam) == ("accepted", "auto:accepted")
