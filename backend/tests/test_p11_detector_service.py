"""Phase 11: the detector-in-service query and the detection-cycle probe (contract 4.1).

app.evaluation.detector_service reads traffic_records.inference_ms (one value
per frame) and the newest created_at of real rows, always through the
read-only start-up of app.evaluation.readonly.

The database tests are marked db and use MADE-UP rows in the TEST database
only (APP_ENV=test, causeway_traffic_test); every row is rolled back. The
numbers are made-up inputs, not project results.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT, Settings
from app.evaluation import detector_service
from app.evaluation.detector_service import FrameTime, Window
from tests import factories
from tests.planner_fixtures import add_level_region, add_level_row, make_detector

T0 = datetime(2030, 3, 4, 2, 0, tzinfo=UTC)  # a made-up day, 10:00 Singapore


def frame(minute: int, ms: float, *, created_minute: int | None = None) -> FrameTime:
    """One MADE-UP frame time."""
    observed = T0 + timedelta(minutes=minute)
    created = T0 + timedelta(minutes=created_minute if created_minute is not None else minute + 1)
    return FrameTime(image_id=minute, observed_at=observed, created_at=created, inference_ms=ms)


# ---------------------------------------------------------------------
# Pure parts
# ---------------------------------------------------------------------
def test_the_summary_uses_numpy_percentile_and_counts_frames_over_300_ms() -> None:
    """4.1: count, median, p95 (numpy default), maximum, number over 300 ms."""
    values = [100.0, 200.0, 250.0, 310.0, 4000.0]
    summary = detector_service.summarise(values)
    assert summary["n"] == 5
    assert summary["median_ms"] == pytest.approx(250.0)
    assert summary["p95_ms"] == pytest.approx(float(np.percentile(values, 95)))
    assert summary["max_ms"] == pytest.approx(4000.0)
    assert summary["over_300_ms"] == 2
    assert detector_service.summarise([])["n"] == 0
    assert detector_service.summarise([])["median_ms"] is None


def test_frames_inside_an_agent_window_are_left_out_of_the_second_figure() -> None:
    """4.1: the figure outside the agents' CPU-heavy windows leaves those frames out."""
    frames = [frame(0, 100.0), frame(10, 900.0), frame(20, 200.0)]
    window = Window(
        label="madeup suite", start=T0 + timedelta(minutes=9), end=T0 + timedelta(minutes=15)
    )
    result = detector_service.inference_summary(frames, windows=[window])
    assert result["all_hours"]["n"] == 3
    assert result["outside_agent_windows"]["n"] == 2
    assert result["outside_agent_windows"]["max_ms"] == pytest.approx(200.0)
    assert result["windows"][0]["frames_inside"] == 1


def test_a_window_whose_times_were_not_found_is_listed_and_excludes_nothing() -> None:
    """4.1: "time not found" is listed, and no frame is left out for it."""
    window = Window(label="madeup unknown run", start=None, end=None)
    result = detector_service.inference_summary([frame(0, 100.0)], windows=[window])
    assert result["windows"][0]["status"] == "time not found"
    assert result["outside_agent_windows"]["n"] == 1


def test_the_per_hour_table_uses_singapore_hours() -> None:
    """4.1: per Singapore hour (UTC+8): 02:00 UTC is hour 10."""
    result = detector_service.inference_summary([frame(0, 100.0), frame(65, 300.0)], windows=[])
    hours = {row["singapore_hour"]: row["n"] for row in result["per_hour"]}
    assert hours == {10: 1, 11: 1}


def test_the_markdown_says_listed_windows_and_that_other_work_may_be_missing() -> None:
    """Fix step: the second figure is "outside the listed agent windows", with a caution line."""
    frames = [frame(0, 100.0), frame(10, 900.0)]
    window = Window(
        label="madeup suite", start=T0 + timedelta(minutes=9), end=T0 + timedelta(minutes=15)
    )
    info = {
        "start": "madeup start",
        "end": "madeup end",
        "summary": detector_service.inference_summary(frames, windows=[window]),
    }
    markdown = detector_service._markdown(info)
    assert "| outside the listed agent windows |" in markdown
    assert "outside the agents' windows" not in markdown
    assert "Agent work that is not listed here may also have loaded the CPU" in markdown


def test_a_window_option_is_parsed() -> None:
    """4.1: --window LABEL=START/END, both times with a zone."""
    window = detector_service.parse_window("suite 1=2030-03-04T02:00:00Z/2030-03-04T02:20:00Z")
    assert window == Window(label="suite 1", start=T0, end=T0 + timedelta(minutes=20))
    with pytest.raises(ValueError):
        detector_service.parse_window("no times here")


def test_the_inference_output_folder_is_refused_under_ml_in_test_mode(
    tmp_path: Path, app_settings: Settings
) -> None:
    """4.1: the output folder check of app.evaluation.readonly applies (exit 2)."""
    code = detector_service.main(
        [
            "--inference",
            "--start", "2030-03-04T00:00:00Z",
            "--end", "2030-03-04T05:00:00Z",
            "--output-dir", str(PROJECT_ROOT / "ml" / "evaluation" / "results" / "phase11" / "x"),
        ],
        settings=app_settings,
    )  # fmt: skip
    assert code == 2


# ---------------------------------------------------------------------
# Database parts (MADE-UP rows in the test database)
# ---------------------------------------------------------------------
def add_frame_rows(session: Session, minute: int, ms: float | None, *, regions: int = 2) -> None:
    """MADE-UP rows of one frame of camera 2701 (one per region), inference_ms ms."""
    detector = make_detector(session)
    for index in range(regions):
        region = add_level_region(
            session,
            camera_source_id="2701",
            name=f"madeup_p11_det_{minute}_{index}",
            direction="SG_TO_MY",
        )
        record = add_level_row(
            session,
            region=region,
            observed_at=T0 + timedelta(minutes=minute, seconds=30),
            detector_id=int(detector.id),
            total=3,
            density=0.2,
            spacing=None,
        )
        record.inference_ms = ms
        record.created_at = T0 + timedelta(minutes=minute + 1)
    session.flush()


@pytest.mark.db
def test_one_value_per_real_frame_in_the_window(db_session: Session) -> None:
    """4.1: DISTINCT ON image_id, real rows only, inference_ms not NULL, observed in
    [start, end)."""
    add_frame_rows(db_session, 0, 250.0)
    add_frame_rows(db_session, 10, 410.0)
    add_frame_rows(db_session, 20, None)
    add_frame_rows(db_session, 200, 99.0)  # after the window
    factories.make_traffic_record(
        db_session, data_source="synthetic", observed_at=T0 + timedelta(minutes=30)
    )

    frames = detector_service.frame_times(db_session, start=T0, end=T0 + timedelta(hours=2))

    assert sorted(item.inference_ms for item in frames) == [250.0, 410.0]


@pytest.mark.db
def test_latest_created_at_and_the_overlap_count(db_session: Session) -> None:
    """4.1: the newest created_at of real rows; rows created during a benchmark run."""
    add_frame_rows(db_session, 0, 250.0)
    add_frame_rows(db_session, 10, 410.0)

    latest = detector_service.latest_created_at(db_session)
    overlap = detector_service.overlap_count(
        db_session, start=T0 + timedelta(minutes=5), end=T0 + timedelta(minutes=20)
    )

    assert latest == T0 + timedelta(minutes=11)
    assert (overlap.rows, overlap.frames) == (2, 1)


@pytest.mark.db
def test_main_inference_writes_its_files_on_the_test_database(
    migrated_engine: Engine, app_settings: Settings, tmp_path: Path
) -> None:
    """4.1: --inference on the (seeded, committed) test database: exit 0 and three files."""
    folder = tmp_path / "out"
    code = detector_service.main(
        [
            "--inference",
            "--start", "2030-03-04T00:00:00Z",
            "--end", "2030-03-04T05:00:00Z",
            "--output-dir", str(folder),
            "--window", "madeup=2030-03-04T01:00:00Z/2030-03-04T01:30:00Z",
            "--window-not-found", "madeup unknown",
        ],
        settings=app_settings,
    )  # fmt: skip
    assert code == 0
    assert {path.name for path in folder.iterdir()} == {
        "inference.json",
        "inference.md",
        "per_hour.csv",
    }
    info = json.loads((folder / "inference.json").read_text(encoding="utf-8"))
    assert info["read_only_checks"]["transaction_read_only"] == "on"
    assert [item["status"] for item in info["summary"]["windows"]] == ["found", "time not found"]
