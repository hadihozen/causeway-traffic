"""Phase 10 helper: the duplicate queries of check X10-2 on a real database (test db).

Added by the fix step after the reviews of 25 November 2026. Exit row 4 of
Phase 10 ("API and worker at the same time without duplicated jobs") rests on
six read-only SELECTs of scripts/p10/sql.py. Every clean run returned 0 rows
for each of them, and a run without a duplicate passes whether a query works
or not. So here each query is shown able to RETURN a row, or the test shows
that PostgreSQL itself refuses the duplicate (a unique constraint), which is
why that query can never return one:

  (a) two runs of one job and source less than 30 s apart   returns the pair
  (b) two runs of one job and source that overlap in time   returns the pair
  (c) a frame stored twice (camera, capture time)           refused by the table
  (d) a feature row stored twice (frame, region)            refused for one detector
                                                            version; returned for two
  (e) a forecast row stored twice                           refused by the table
  (f) more than one forecast cycle for one anchor           returns the anchor

These are DATABASE tests (marker "db"): they run only in the TEST database
causeway_traffic_test, inside the rolled-back session of the fixture
"db_session", so every row below is MADE-UP and is gone after the test. They
must not run while a test-mode API or worker of a Phase 10 run is in use (the
test run rebuilds the test database).
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from p10 import sql  # noqa: E402

from tests.factories import (  # noqa: E402
    make_camera_region,
    make_collection_log,
    make_model_version,
    make_prediction_result,
    make_traffic_image,
    make_traffic_record,
)

pytestmark = pytest.mark.db

START: datetime = datetime(2026, 11, 24, 16, 0, 0, tzinfo=UTC)  # made-up


def rows(session: Session, statement: str) -> list[dict[str, Any]]:
    """Run one constant SELECT of p10.sql as it is and return its rows."""
    session.flush()
    return [dict(row._mapping) for row in session.execute(text(statement))]


def finished_log(session: Session, seconds: int, lasted: int, **more: Any) -> Any:
    """One finished collector run that started <seconds> after START and took <lasted> s."""
    started = START + timedelta(seconds=seconds)
    return make_collection_log(
        session,
        started_at=started,
        finished_at=started + timedelta(seconds=lasted),
        status="success",
        **more,
    )


def test_every_duplicate_query_runs_and_returns_nothing_on_an_empty_database(
    db_session: Session,
) -> None:
    assert db_session.execute(text("SELECT current_database()")).scalar_one() == (
        "causeway_traffic_test"
    )
    for letter, statement in sql.DUPLICATE_STATEMENTS:
        assert rows(db_session, statement) == [], letter
    assert rows(db_session, sql.SQL_RUNNING_LOGS) == [{"n": 0}]
    for statement in (sql.SQL_OBS_DUP_A, sql.SQL_OBS_DUP_B, sql.SQL_OBS_DUP_F):
        assert rows(db_session, statement) == [{"n": 0}]


def test_a_and_b_return_two_runs_of_one_job_that_a_second_worker_would_make(
    db_session: Session,
) -> None:
    # One worker: a poll every 60 s, each finished before the next starts.
    finished_log(db_session, -120, 20)
    finished_log(db_session, -60, 20)
    first = finished_log(db_session, 0, 20)
    # Another job at the same moment is not a duplicate of the poll.
    finished_log(db_session, 0, 5, job_name="sync_weather", source="open_meteo")
    assert rows(db_session, sql.SQL_DUP_A) == []
    assert rows(db_session, sql.SQL_DUP_B) == []
    # A MADE-UP second worker: the same job and source 10 s after the newest run,
    # started before that run had finished. (Rows are written in the order of
    # their start times, as a worker writes them: the queries compare a row
    # with the rows that have a larger id.)
    second = finished_log(db_session, 10, 20)
    pair = {
        "first_id": first.id,
        "second_id": second.id,
        "job_name": "collect_images",
        "source": "datagovsg",
    }
    assert rows(db_session, sql.SQL_DUP_A) == [pair]
    assert rows(db_session, sql.SQL_DUP_B) == [pair]


def test_b_alone_returns_a_slow_run_that_overlaps_the_next_one(db_session: Session) -> None:
    # 45 s apart (not "less than 30 s"), but the first run took 50 s: they overlap.
    slow = finished_log(db_session, 0, 50)
    following = finished_log(db_session, 45, 10)
    assert rows(db_session, sql.SQL_DUP_A) == []
    found = rows(db_session, sql.SQL_DUP_B)
    assert [(row["first_id"], row["second_id"]) for row in found] == [(slow.id, following.id)]
    # a run that is still "running" (no finish time) is not counted as an overlap ...
    make_collection_log(db_session, started_at=START + timedelta(seconds=300))
    assert len(rows(db_session, sql.SQL_DUP_B)) == 1
    # ... it is what query (g) counts after the clean stop
    assert rows(db_session, sql.SQL_RUNNING_LOGS) == [{"n": 1}]


def test_c_cannot_return_a_row_the_table_refuses_the_same_frame_twice(
    db_session: Session, expect_violation: Any
) -> None:
    frame = make_traffic_image(db_session)
    with expect_violation("uq_traffic_images_camera_id_captured_at"):
        make_traffic_image(db_session, camera_id=frame.camera_id, captured_at=frame.captured_at)
    assert rows(db_session, sql.SQL_DUP_C) == []


def test_d_is_refused_for_one_detector_version_and_returned_for_two(
    db_session: Session, expect_violation: Any
) -> None:
    region = make_camera_region(db_session)
    frame = make_traffic_image(db_session, camera_id=region.camera_id)
    detector = make_model_version(db_session, model_type="detector")
    same = {"camera_region_id": region.id, "image_id": frame.id}
    make_traffic_record(db_session, detector_model_version_id=detector.id, **same)
    # the same frame, region and detector version again: PostgreSQL refuses it
    with expect_violation("uq_traffic_records_image_region_detector"):
        make_traffic_record(db_session, detector_model_version_id=detector.id, **same)
    assert rows(db_session, sql.SQL_DUP_D) == []
    # a second detector version for the same frame and region is allowed by the
    # table, and the query returns it (a run of Phase 10 has one version only)
    other = make_model_version(db_session, model_type="detector")
    make_traffic_record(db_session, detector_model_version_id=other.id, **same)
    assert rows(db_session, sql.SQL_DUP_D) == [
        {"image_id": frame.id, "camera_region_id": region.id, "n": 2}
    ]


def test_e_cannot_return_a_row_the_table_refuses_the_same_forecast_twice(
    db_session: Session, expect_violation: Any
) -> None:
    generated = START + timedelta(minutes=22)
    first = make_prediction_result(db_session, generated_at=generated, horizon_minutes=30)
    with expect_violation("uq_prediction_results_cycle_horizon_version"):
        make_prediction_result(
            db_session,
            generated_at=generated,
            horizon_minutes=30,
            model_version_id=first.model_version_id,
        )
    assert rows(db_session, sql.SQL_DUP_E) == []


def test_f_returns_an_anchor_that_two_forecast_cycles_share(db_session: Session) -> None:
    anchor = START + timedelta(minutes=15)
    version = make_model_version(db_session, model_type="historical_average")

    def cycle(generated: datetime, first_target: datetime) -> None:
        for horizon in (0, 30):
            make_prediction_result(
                db_session,
                generated_at=generated,
                horizon_minutes=horizon,
                target_time=first_target + timedelta(minutes=horizon),
                model_version_id=version.id,
                predicted_wait_minutes=None,
            )

    # one cycle per anchor, as one forecast job writes them
    cycle(START + timedelta(minutes=22), anchor)
    cycle(START + timedelta(minutes=27), anchor + timedelta(minutes=5))
    assert rows(db_session, sql.SQL_DUP_F) == []
    # a MADE-UP second forecast job writes a cycle for the first anchor again
    cycle(START + timedelta(minutes=23), anchor)
    found = rows(db_session, sql.SQL_DUP_F)
    assert len(found) == 1 and found[0]["n"] == 2
    assert found[0]["anchor"] == anchor
