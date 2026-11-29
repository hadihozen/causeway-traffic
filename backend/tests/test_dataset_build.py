"""Tests of the dataset builder as a whole (Phase 6 contract section 9, T-D-01 to T-D-12).

Every database test (mark "db") builds MADE-UP series of 8 days (2304 five-minute
buckets, 1 to 8 September 2026) inside the test's own transaction, which
is rolled back afterwards. The series, regions, detector versions, scoring blocks
and labels are made-up test inputs (names start with madeup_), never project data.
Every output folder is a tmp_path folder (TST6-4); no test writes under ml/.

The range of madeup_build_request() is 2026-09-01 to 2026-09-08 (Singapore days),
so the timeline starts at 2026-08-31T16:00:00Z and holds 2304 buckets. By DR-1 the
blocks are: train 0..1295, gap 1296..1343, validation 1344..1667, gap 1668..1715,
calibration 1716..1931, gap 1932..1979, test 1980..2303.
"""

import csv
import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.base import Base
from app.dataset import build as build_module
from app.dataset.build import (
    AUDIT_ONLY_FILES,
    BUCKET_COLUMNS,
    BUILDER_FORMAT,
    OUTPUT_FILES,
    BuildRefused,
    BuildResult,
)
from app.ml import scoring
from app.models import CameraRegion, WaitObservation
from app.repositories import provenance as provenance_repo
from app.repositories import traffic_records as traffic_records_repo
from app.repositories import wait_observations as wait_repo
from app.repositories.traffic_records import SyntheticRecordValues
from app.repositories.wait_observations import SyntheticWait
from app.workers.startup import CommandContext
from tests import factories
from tests.ground_truth_fixtures import (
    MADEUP_START_DATE,
    MADEUP_TODAY,
    MadeupValues,
    insert_madeup_series,
    madeup_build_request,
    madeup_confirmed_region,
    madeup_detector_version,
    madeup_label,
    make_demo_api_settings,
    make_observation_settings,
)

# ---------------------------------------------------------------------
# Constants (typed from the contract)
# ---------------------------------------------------------------------
START_UTC: datetime = datetime(2026, 8, 31, 16, 0, tzinfo=UTC)  # local midnight of 2026-09-01
N_BUCKETS: int = 2304  # 8 days x 288
TIME_FORMAT: str = "%Y-%m-%dT%H:%M:%SZ"
PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
TEST_DATABASE: str = "causeway_traffic_test"
NOTICE: str = "PIPELINE TEST ON SYNTHETIC DATA - not a result"
WEIGHTS_SHA_PREFIX: str = "11287ed07356"  # first 12 characters of the yolov10n sha256

# FEAT6-1, typed from the table of section 9.4 (61 columns, in this order).
EXPECTED_BUCKET_COLUMNS: tuple[str, ...] = (
    "bucket_start", "location_code", "direction", "split", "is_missing",
    "regions_expected", "regions_reporting",
    "car_count", "motorcycle_count", "bus_count", "heavy_vehicle_count", "total_vehicle_count",
    "share_car", "share_motorcycle", "share_bus", "share_heavy_vehicle",
    "vehicle_density", "median_spacing", "spacing_missing", "congestion_score",
    "saturated_fraction", "any_saturated", "mean_detection_confidence", "confidence_missing",
    "congestion_class", "count_outlier_flag", "weather_valid_at", "weather_available_at",
    "temperature_c", "rain_mm_per_h", "wind_speed_kmh", "weather_missing", "local_date",
    "hour_sin", "hour_cos", "dow_sin", "dow_cos", "is_weekend",
    "is_public_holiday_sg", "is_public_holiday_my", "is_public_holiday_johor",
    "holiday_missing_sg", "holiday_missing_my",
    "is_school_holiday_sg", "is_school_holiday_my",
    "school_holiday_missing_sg", "school_holiday_missing_my",
    "cp_woodlands", "cp_tuas", "cp_jb_ciq", "cp_second_link", "dir_sg_to_my", "dir_my_to_sg",
    "wait_car_minutes", "n_wait_car", "wait_motorcycle_minutes", "n_wait_motorcycle",
    "wait_bus_minutes", "n_wait_bus", "wait_other_minutes", "n_wait_other",
)  # fmt: skip

# BLD-33, typed from section 9.2.
EXPECTED_OUTPUT_FILES: tuple[str, ...] = (
    "buckets.csv", "labels.csv", "references.json", "class_thresholds.json",
    "scaler.json", "cadence_audit.csv", "data_quality.json", "label_report.csv",
    "littles_law_report.json", "summary.txt", "manifest.json",
)  # fmt: skip

# BLD-4 columns of cadence_audit.csv, in this order.
CADENCE_COLUMNS: tuple[str, ...] = (
    "camera", "month", "frames", "interval_p10_s", "interval_median_s", "interval_p90_s",
    "interval_min_s", "interval_max_s", "gaps_over_600_s", "gap_hours_total",
    "buckets_with_two_or_more_frames", "pending_frames", "processed_frames",
    "other_status_frames",
)  # fmt: skip

# Columns 8 to 26 of FEAT6-1 (the camera part that is empty for a missing bucket).
CAMERA_COLUMNS: tuple[str, ...] = EXPECTED_BUCKET_COLUMNS[7:26]


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def bucket_at(index: int) -> datetime:
    """Start of bucket number index of the made-up timeline."""
    return START_UTC + timedelta(seconds=300 * index)


def bucket_text(index: int) -> str:
    """bucket_at(index) in the one time format of the builder (BLD-41)."""
    return bucket_at(index).strftime(TIME_FORMAT)


def steady_values(index: int) -> MadeupValues:
    """Made-up test input: car 0 to 9 in turn, spacing only from 3 cars on."""
    cars = index % 10
    return MadeupValues(
        car=cars, motorcycle=1, density=0.1, spacing=0.2 if cars >= 3 else None, confidence=0.6
    )


def constant_values(cars: int) -> Callable[[int], MadeupValues]:
    """Made-up test input: the same values in every bucket."""

    def _values(index: int) -> MadeupValues:
        return MadeupValues(car=cars, density=0.2, spacing=0.3, confidence=0.7)

    return _values


def arrange_region(
    session: Session,
    *,
    camera: str = "2701",
    name: str = "madeup_2701_sg",
    direction: str = "SG_TO_MY",
) -> CameraRegion:
    """A made-up confirmed, active region."""
    return madeup_confirmed_region(session, camera=camera, name=name, direction=direction)


def arrange_series(
    session: Session,
    *,
    camera: str = "2701",
    name: str = "madeup_2701_sg",
    direction: str = "SG_TO_MY",
    version: str = "madeup-det-a",
    values: Callable[[int], MadeupValues] = steady_values,
) -> tuple[CameraRegion, int]:
    """A made-up region with a full 8-day series of one made-up detector version."""
    version_id = madeup_detector_version(session, version=version)
    region = arrange_region(session, camera=camera, name=name, direction=direction)
    inserted = insert_madeup_series(
        session,
        region=region,
        version_id=version_id,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=values,
    )
    assert inserted == N_BUCKETS
    return region, version_id


def run(
    session: Session,
    output_root: Path,
    *,
    settings: Settings | None = None,
    today: date = MADEUP_TODAY,
    **overrides: Any,
) -> BuildResult:
    """Commit the arranged rows, then build into output_root inside the test transaction."""
    session.commit()
    return build_module.run_build(
        session.connection(),
        madeup_build_request(**overrides),
        settings=settings if settings is not None else make_observation_settings(),
        output_root=output_root,
        today=today,
        command_line=["madeup"],
    )


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    """The rows of a CSV file written by the builder, as dictionaries of text."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_header(path: Path) -> list[str]:
    """The first line of a CSV file, split into column names."""
    with path.open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


def read_json(path: Path) -> Any:
    """A JSON file of the builder."""
    return json.loads(path.read_text(encoding="utf-8"))


def file_hashes(folder: Path) -> dict[str, str]:
    """sha256 of every file of a dataset folder, manifest.json left out."""
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file() and path.name != "manifest.json"
    }


def folder_snapshot(folder: Path) -> dict[str, bytes]:
    """Every file below folder with its bytes (to prove that nothing changed)."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def pair_rows(rows: list[dict[str, str]], code: str, direction: str) -> list[dict[str, str]]:
    """The bucket rows of one camera pair, in file order."""
    return [row for row in rows if row["location_code"] == code and row["direction"] == direction]


def table_counts(session: Session) -> dict[str, int]:
    """Row count of every table of the schema."""
    return {
        table.name: session.execute(text(f'SELECT count(*) FROM "{table.name}"')).scalar_one()
        for table in Base.metadata.sorted_tables
    }


def assert_nothing_written(output_root: Path, name: str = "madeup_set") -> None:
    """No dataset folder and no temporary folder of that name exists in output_root."""
    leftovers = [path.name for path in output_root.iterdir() if path.name.startswith(name)]
    assert leftovers == []


def fake_context(settings: Settings) -> Callable[..., CommandContext]:
    """A stand-in for prepare_ml_command that touches no database."""

    def _prepare(name: str, *, needs_database: bool, **_: Any) -> CommandContext:
        assert name == "build_dataset"
        return CommandContext(
            settings=settings, engine=None, session_factory=None, database_name=TEST_DATABASE
        )

    return _prepare


def no_snapshot(settings: Settings) -> Any:
    """A stand-in for snapshot_connection: a refusal must come before any database read."""
    raise AssertionError("snapshot_connection was reached although the build must be refused")


# ---------------------------------------------------------------------
# T-D-01 determinism
# ---------------------------------------------------------------------
@pytest.mark.db
def test_two_builds_of_the_same_data_give_byte_identical_files(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-01: same data, same cut-off, same command -> the same sha256 for every file."""
    arrange_series(db_session)
    madeup_label(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=bucket_at(200) + timedelta(seconds=30),
        wait_minutes=12.5,
        # Explicit (TST6-1): the database default would equal the snapshot time, the
        # cut-off, and max(created_at) of the label report would then show it.
        created_at=bucket_at(200) + timedelta(hours=1),
    )

    # Rule (contract BLD-41, BLD-35): two builds into two folders are byte-identical
    # except manifest.json, and summary.txt holds no clock value.
    first = run(db_session, tmp_path / "a")
    second = run(db_session, tmp_path / "b")

    folder_a = tmp_path / "a" / "madeup_set"
    folder_b = tmp_path / "b" / "madeup_set"
    assert first.output_dir == folder_a
    assert second.output_dir == folder_b
    assert sorted(path.name for path in folder_a.iterdir()) == sorted(EXPECTED_OUTPUT_FILES)
    hashes_a = file_hashes(folder_a)
    hashes_b = file_hashes(folder_b)
    assert set(hashes_a) == set(EXPECTED_OUTPUT_FILES) - {"manifest.json"}
    assert hashes_a == hashes_b
    assert dict(first.files) == hashes_a
    assert dict(second.files) == hashes_b
    assert first.data_cutoff == second.data_cutoff

    manifest_a = read_json(folder_a / "manifest.json")
    manifest_b = read_json(folder_b / "manifest.json")
    assert manifest_a["files"] == manifest_b["files"]
    assert {name: entry["sha256"] for name, entry in manifest_a["files"].items()} == hashes_a

    summary = (folder_a / "summary.txt").read_text(encoding="utf-8")
    assert "elapsed" not in summary
    assert "Elapsed" not in summary
    cutoff = first.data_cutoff.astimezone(UTC)
    assert cutoff.strftime(TIME_FORMAT) not in summary
    assert cutoff.isoformat() not in summary
    assert summary.splitlines() == list(first.summary_lines)


# ---------------------------------------------------------------------
# T-D-02 the bucket table
# ---------------------------------------------------------------------
def test_the_bucket_columns_are_the_sixty_one_columns_of_the_contract() -> None:
    """T-D-02 (FEAT6-1, BLD-33): BUCKET_COLUMNS and OUTPUT_FILES as the contract types them."""
    # Rule (contract FEAT6-1): the bucket table has exactly these 61 columns, in this order.
    assert tuple(BUCKET_COLUMNS) == EXPECTED_BUCKET_COLUMNS
    assert len(BUCKET_COLUMNS) == 61
    assert tuple(OUTPUT_FILES) == EXPECTED_OUTPUT_FILES
    assert tuple(AUDIT_ONLY_FILES) == ("cadence_audit.csv", "summary.txt", "manifest.json")
    assert BUILDER_FORMAT == "causeway_dataset_v1"


@pytest.mark.db
def test_buckets_csv_has_one_row_per_pair_and_bucket_in_the_contract_order(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-02 (FEAT6-1): header, pairs x 2304 rows, sorted by checkpoint, direction, time."""
    # Made-up regions created in the "wrong" order, so the file order is the builder's.
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    for camera, name, direction in (
        ("4713", "madeup_4713_sg", "SG_TO_MY"),
        ("2701", "madeup_2701_my", "MY_TO_SG"),
        ("2704", "madeup_2704_sg", "SG_TO_MY"),
    ):
        region = arrange_region(db_session, camera=camera, name=name, direction=direction)
        insert_madeup_series(
            db_session,
            region=region,
            version_id=version_id,
            start=START_UTC,
            n_buckets=N_BUCKETS,
            values=steady_values,
        )

    # Rule (contract FEAT6-1): one row per camera pair and timeline bucket, sorted by
    # LOCATION_CODES order, DIRECTIONS order, bucket_start.
    run(db_session, tmp_path)

    path = tmp_path / "madeup_set" / "buckets.csv"
    assert read_header(path) == list(EXPECTED_BUCKET_COLUMNS)
    rows = read_csv_rows(path)
    assert len(rows) == 3 * N_BUCKETS
    expected_pairs = [("WOODLANDS", "SG_TO_MY"), ("WOODLANDS", "MY_TO_SG"), ("TUAS", "SG_TO_MY")]
    for block, (code, direction) in enumerate(expected_pairs):
        part = rows[block * N_BUCKETS : (block + 1) * N_BUCKETS]
        assert {(row["location_code"], row["direction"]) for row in part} == {(code, direction)}
        assert [row["bucket_start"] for row in part] == [
            bucket_text(index) for index in range(N_BUCKETS)
        ]
        assert part[0]["bucket_start"] == "2026-08-31T16:00:00Z"
        assert part[-1]["bucket_start"] == "2026-09-08T15:55:00Z"
        assert {row["cp_woodlands"] for row in part} == {"1" if code == "WOODLANDS" else "0"}
        assert {row["cp_tuas"] for row in part} == {"1" if code == "TUAS" else "0"}
        assert {row["cp_jb_ciq"] for row in part} == {"0"}
        assert {row["cp_second_link"] for row in part} == {"0"}
        assert {row["dir_sg_to_my"] for row in part} == {"1" if direction == "SG_TO_MY" else "0"}
        assert {row["dir_my_to_sg"] for row in part} == {"1" if direction == "MY_TO_SG" else "0"}
        assert {row["regions_expected"] for row in part} == {"1"}
        assert {row["is_missing"] for row in part} == {"0"}


# ---------------------------------------------------------------------
# T-D-03 refusals
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_build_without_a_confirmed_region_is_refused_and_writes_nothing(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-03 (BLD-5, BLD-36): an unconfirmed region does not count; nothing is written."""
    factories.make_camera_region(db_session, name="madeup_unconfirmed_region")

    # Rule (contract BLD-5): no confirmed and active region -> refused.
    with pytest.raises(BuildRefused) as refused:
        run(db_session, tmp_path)

    assert "no confirmed region" in refused.value.message
    assert_nothing_written(tmp_path)


@pytest.mark.db
@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        (
            {"end_date": MADEUP_START_DATE + timedelta(days=5)},
            "the date range must cover at least 7 days",
        ),
        (
            {"end_date": MADEUP_TODAY},
            "the last day must have ended (the end date must be before today)",
        ),
        (
            {"end_date": MADEUP_START_DATE - timedelta(days=1)},
            "the start date is after the end date",
        ),
        ({"name": "Bad Name!"}, "the dataset name must be 3 to 64 characters"),
        (
            {"detection_from_version": "madeup-unknown-version"},
            "unknown --detection-from-version: no detector version of that name",
        ),
        (
            {"data_cutoff": datetime(2026, 10, 1, 0, 0)},
            "--data-cutoff must carry a time zone, for example +00:00",
        ),
        (
            # made-up cut-off inside the range (2026-09-01 to 2026-09-08 local)
            {"data_cutoff": datetime(2026, 9, 5, tzinfo=UTC)},
            "the data cut-off (2026-09-05T00:00:00Z) is before the end of the range "
            "(2026-09-08T16:00:00Z)",
        ),
    ],
    ids=[
        "six days",
        "end date is today",
        "start after end",
        "bad name",
        "unknown version",
        "naive cut-off",
        "cut-off before the range end",
    ],
)
def test_bad_requests_are_refused_and_write_nothing(
    db_session: Session, tmp_path: Path, overrides: dict[str, Any], expected: str
) -> None:
    """T-D-03 (BLD-3, BLD-6a, BLD-7, BLD-36): dates, name, version, cut-off."""
    arrange_series(db_session)

    # Rule (contract BLD-36): each input is refused by its own rule and writes nothing.
    with pytest.raises(BuildRefused) as refused:
        run(db_session, tmp_path, **overrides)

    assert expected in refused.value.message
    assert_nothing_written(tmp_path, name=str(overrides.get("name", "madeup_set")))


@pytest.mark.db
def test_two_detection_configurations_without_a_choice_are_refused(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-03 (BLD-7): rows of two configurations -> refused, both versions named."""
    region, _ = arrange_series(db_session, version="madeup-det-a")
    other_id = madeup_detector_version(
        db_session, version="madeup-det-other-conf", detection_changes={"conf": 0.4}
    )
    insert_madeup_series(
        db_session,
        region=region,
        version_id=other_id,
        start=START_UTC,
        n_buckets=10,
        values=steady_values,
    )

    # Rule (contract BLD-7): several configurations and no --detection-from-version.
    with pytest.raises(BuildRefused) as refused:
        run(db_session, tmp_path)

    message = refused.value.message
    assert "madeup-det-a" in message
    assert "madeup-det-other-conf" in message
    assert "--detection-from-version" in message
    assert_nothing_written(tmp_path)


@pytest.mark.db
def test_a_build_with_no_rows_in_the_range_is_refused(db_session: Session, tmp_path: Path) -> None:
    """T-D-03 (BLD-7): a confirmed region without any record in the range -> refused."""
    arrange_region(db_session)

    # Rule (contract BLD-7): no row -> refuse "no traffic_records in the range".
    with pytest.raises(BuildRefused) as refused:
        run(db_session, tmp_path)

    assert "no traffic_records in the range" in refused.value.message
    assert_nothing_written(tmp_path)


@pytest.mark.db
@pytest.mark.parametrize("overwrite", [False, True])
def test_an_existing_folder_that_is_not_a_dataset_is_never_replaced(
    db_session: Session, tmp_path: Path, overwrite: bool
) -> None:
    """T-D-03 (BLD-33 step 2): a folder with a made-up file stays as it was."""
    arrange_series(db_session)
    folder = tmp_path / "madeup_set"
    folder.mkdir()
    (folder / "madeup_notes.txt").write_text("made-up test input\n", encoding="utf-8")
    before = folder_snapshot(tmp_path)

    # Rule (contract BLD-33): without --overwrite an existing non-empty folder is
    # refused; with it, only a folder of this builder may be replaced.
    with pytest.raises(BuildRefused):
        run(db_session, tmp_path, overwrite=overwrite)

    assert folder_snapshot(tmp_path) == before
    assert sorted(path.name for path in tmp_path.iterdir()) == ["madeup_set"]


@pytest.mark.db
def test_an_existing_folder_with_a_foreign_manifest_is_refused_with_overwrite(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-03 (BLD-33 step 2): a manifest.json of another format is not this builder's."""
    arrange_series(db_session)
    folder = tmp_path / "madeup_set"
    folder.mkdir()
    madeup_manifest = {"format": "madeup_other_format"}  # made-up test input
    (folder / "manifest.json").write_text(json.dumps(madeup_manifest), encoding="utf-8")
    (folder / "buckets.csv").write_text("madeup\n", encoding="utf-8")
    before = folder_snapshot(tmp_path)

    # Rule (contract BLD-33): "the existing folder is not a dataset of this builder".
    with pytest.raises(BuildRefused) as refused:
        run(db_session, tmp_path, overwrite=True)

    assert "not a dataset of this builder" in refused.value.message
    assert folder_snapshot(tmp_path) == before


@pytest.mark.db
def test_a_data_cutoff_later_than_the_snapshot_time_is_refused(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-03 (BLD-6a): a given cut-off later than its default is refused."""
    arrange_series(db_session)
    snapshot_time = db_session.execute(text("SELECT now()")).scalar_one()

    # Rule (contract BLD-6a): test mode default is the snapshot time; later is refused.
    with pytest.raises(BuildRefused):
        run(db_session, tmp_path, data_cutoff=snapshot_time + timedelta(hours=1))

    assert_nothing_written(tmp_path)


def test_main_in_test_mode_without_output_dir_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-D-03 (BLD-36, MLS-3): test mode needs --output-dir; exit 2 before any read."""
    settings = make_observation_settings()
    monkeypatch.setattr(build_module, "prepare_ml_command", fake_context(settings))
    monkeypatch.setattr(build_module, "snapshot_connection", no_snapshot)

    # Rule (contract BLD-36): test mode without --output-dir -> exit 2.
    code = build_module.main(
        ["--name", "madeup_set", "--start-date", "2026-09-01", "--end-date", "2026-09-08"]
    )

    assert code == 2
    captured = capsys.readouterr()
    assert "--output-dir" in captured.out + captured.err


def test_main_refuses_an_output_folder_inside_ml(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-D-03 (BLD-1a, MLS-3): in test mode nothing may be written inside ml."""
    settings = make_observation_settings()
    monkeypatch.setattr(build_module, "prepare_ml_command", fake_context(settings))
    monkeypatch.setattr(build_module, "snapshot_connection", no_snapshot)
    madeup_folder = PROJECT_ROOT / "ml" / "madeup_never_created_by_tests"

    # Rule (contract MLS-3): check_ml_output_folder refuses a folder inside ml.
    code = build_module.main(
        [
            "--name",
            "madeup_set",
            "--start-date",
            "2026-09-01",
            "--end-date",
            "2026-09-08",
            "--output-dir",
            str(madeup_folder),
        ]
    )

    assert code == 2
    assert not madeup_folder.exists()
    captured = capsys.readouterr()
    assert "--output-dir" in captured.out + captured.err


# ---------------------------------------------------------------------
# T-D-03b main for real
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("restore_app_logging")
def test_main_for_real_on_the_empty_test_data_answers_a_refusal(
    migrated_engine: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-D-03b (BLD-1, MLS-4, PREF-2): nothing patched; the snapshot works, so exit 2."""
    from app.dataset import provisional_references as references_module

    # Rule (contract BLD-1, MLS-4): the committed test data has no region, so the
    # real snapshot connection answers and the build is refused (2), not failed (1, 3).
    build_code = build_module.main(
        [
            "--name",
            "madeup_set",
            "--start-date",
            "2026-09-01",
            "--end-date",
            "2026-09-08",
            "--output-dir",
            str(tmp_path / "build"),
        ]
    )
    build_output = capsys.readouterr()
    references_code = references_module.main(
        [
            "--start-date",
            "2026-09-01",
            "--end-date",
            "2026-09-28",
            "--output-dir",
            str(tmp_path / "references"),
        ]
    )

    references_output = capsys.readouterr()
    assert build_code == 2
    assert "no confirmed region" in build_output.out + build_output.err
    assert references_code == 2
    assert "there is no active detector version" in references_output.out + references_output.err
    for folder in (tmp_path / "build", tmp_path / "references"):
        assert not folder.exists() or list(folder.iterdir()) == []


# ---------------------------------------------------------------------
# T-D-04 detection configurations
# ---------------------------------------------------------------------
@pytest.mark.db
def test_rows_of_several_versions_of_one_configuration_are_all_used(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-04 (BLD-7): versions that differ only in scoring are one configuration."""
    madeup_scoring = madeup_scoring_block("2701/madeup_2701_sg", n_ref=30.0)
    version_a = madeup_detector_version(db_session, version="madeup-det-a")
    version_b = madeup_detector_version(db_session, version="madeup-det-b", scoring=madeup_scoring)
    region = arrange_region(db_session)
    half = N_BUCKETS // 2
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_a,
        start=START_UTC,
        n_buckets=half,
        values=steady_values,
    )
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_b,
        start=bucket_at(half),
        n_buckets=half,
        values=steady_values,
    )

    # Rule (contract BLD-7): automatic choice; several version ids of ONE
    # configuration are all used.
    run(db_session, tmp_path / "auto")

    folder = tmp_path / "auto" / "madeup_set"
    quality = read_json(folder / "data_quality.json")
    assert quality["rows_used"] == N_BUCKETS
    assert quality["excluded"]["other_detection_configuration"] == 0
    assert quality["buckets"]["complete"] == N_BUCKETS
    manifest = read_json(folder / "manifest.json")
    chosen = manifest["detection_configuration"]
    assert chosen["chosen_by"] == "automatic"
    assert {item["version"] for item in chosen["detector_versions"]} == {
        "madeup-det-a",
        "madeup-det-b",
    }
    assert {item["id"] for item in chosen["detector_versions"]} == {version_a, version_b}


@pytest.mark.db
def test_rows_of_another_configuration_are_dropped_and_counted(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-04 (BLD-7): with --detection-from-version only that configuration is used."""
    region, version_a = arrange_series(db_session, version="madeup-det-a")
    other_id = madeup_detector_version(
        db_session, version="madeup-det-c", detection_changes={"conf": 0.4}
    )
    # Made-up rows of the other configuration on the SAME frames as buckets 0..199.
    insert_madeup_series(
        db_session,
        region=region,
        version_id=other_id,
        start=START_UTC,
        n_buckets=200,
        values=constant_values(4),
    )

    # Rule (contract BLD-7): rows of other configurations are dropped and counted.
    run(db_session, tmp_path / "a", detection_from_version="madeup-det-a")
    run(db_session, tmp_path / "c", detection_from_version="madeup-det-c")

    quality_a = read_json(tmp_path / "a" / "madeup_set" / "data_quality.json")
    assert quality_a["rows_read"] == N_BUCKETS + 200
    assert quality_a["excluded"]["other_detection_configuration"] == 200
    assert quality_a["rows_used"] == N_BUCKETS
    assert quality_a["buckets"]["complete"] == N_BUCKETS
    manifest_a = read_json(tmp_path / "a" / "madeup_set" / "manifest.json")
    assert manifest_a["detection_configuration"]["chosen_by"] == "--detection-from-version"
    versions_a = manifest_a["detection_configuration"]["detector_versions"]
    assert [item["version"] for item in versions_a] == ["madeup-det-a"]
    assert manifest_a["detection_configuration"]["detection"]["conf"] == 0.25

    quality_c = read_json(tmp_path / "c" / "madeup_set" / "data_quality.json")
    assert quality_c["excluded"]["other_detection_configuration"] == N_BUCKETS
    assert quality_c["rows_used"] == 200
    assert quality_c["buckets"]["complete"] == 200
    manifest_c = read_json(tmp_path / "c" / "madeup_set" / "manifest.json")
    assert manifest_c["detection_configuration"]["detection"]["conf"] == 0.4
    rows_c = read_csv_rows(tmp_path / "c" / "madeup_set" / "buckets.csv")
    assert {row["car_count"] for row in rows_c[:200]} == {"4"}
    assert {row["is_missing"] for row in rows_c[200:]} == {"1"}
    assert version_a != other_id


# ---------------------------------------------------------------------
# T-D-05 duplicates
# ---------------------------------------------------------------------
@pytest.mark.db
def test_one_frame_with_rows_of_two_versions_keeps_the_latest_created_row(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-05 (BLD-9 a): the row with the latest created_at of a frame and region is kept."""
    version_a = madeup_detector_version(db_session, version="madeup-det-a")
    version_b = madeup_detector_version(db_session, version="madeup-det-b")
    region = arrange_region(db_session)
    madeup_created_early = datetime(2026, 10, 1, 0, 0, tzinfo=UTC)  # made-up past time
    madeup_created_late = datetime(2026, 10, 2, 0, 0, tzinfo=UTC)  # made-up past time
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_b,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=constant_values(7),
        created_at=madeup_created_late,
    )
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_a,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=constant_values(1),
        created_at=madeup_created_early,
    )

    # Rule (contract BLD-9 a): one frame and region with rows of several chosen
    # versions keeps the latest created_at; counted same_frame_other_version.
    run(db_session, tmp_path)

    folder = tmp_path / "madeup_set"
    quality = read_json(folder / "data_quality.json")
    assert quality["duplicates_dropped"]["same_frame_other_version"] == N_BUCKETS
    assert quality["duplicates_dropped"]["same_bucket_older_row"] == 0
    assert quality["rows_used"] == N_BUCKETS
    rows = read_csv_rows(folder / "buckets.csv")
    assert len(rows) == N_BUCKETS
    assert {row["car_count"] for row in rows} == {"7"}


@pytest.mark.db
def test_two_frames_of_one_region_in_one_bucket_keep_the_later_frame(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-05 (BLD-9 b): two frames in one bucket -> the later observed_at is kept."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    region = arrange_region(db_session)
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_id,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=constant_values(2),
        offset_seconds=10,
    )
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_id,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=constant_values(9),
        offset_seconds=200,
    )

    # Rule (contract BLD-9 b): keep the latest observed_at; counted same_bucket_older_row.
    run(db_session, tmp_path)

    folder = tmp_path / "madeup_set"
    quality = read_json(folder / "data_quality.json")
    assert quality["duplicates_dropped"]["same_bucket_older_row"] == N_BUCKETS
    assert quality["rows_used"] == N_BUCKETS
    assert {row["car_count"] for row in read_csv_rows(folder / "buckets.csv")} == {"9"}


# ---------------------------------------------------------------------
# T-D-06 invalid rows
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_row_of_a_frame_with_the_wrong_size_is_excluded_and_counted(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-06 (BLD-8): a 640 x 480 frame's row is excluded as frame_size, never repaired."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    region = arrange_region(db_session)
    wrong_size_bucket = 500
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_id,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=steady_values,
        skip={wrong_size_bucket},
    )
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_id,
        start=bucket_at(wrong_size_bucket),
        n_buckets=1,
        values=steady_values,
        width=640,
        height=480,
    )

    # Rule (contract BLD-8): frame_size rows are excluded and counted.
    run(db_session, tmp_path)

    folder = tmp_path / "madeup_set"
    quality = read_json(folder / "data_quality.json")
    assert quality["excluded"]["frame_size"] == 1
    assert quality["rows_used"] == N_BUCKETS - 1
    row = read_csv_rows(folder / "buckets.csv")[wrong_size_bucket]
    assert row["bucket_start"] == bucket_text(wrong_size_bucket)
    assert row["is_missing"] == "1"
    assert row["regions_reporting"] == "0"
    assert row["car_count"] == ""


# ---------------------------------------------------------------------
# T-D-07 provenance
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_a_synthetic_row_in_the_test_database_refuses_the_build(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-07 (BLD-3a, TST6-3): synthetic rows in a real or test database -> refused."""
    region, _ = arrange_series(db_session)
    # Rule (contract TST6-3): a made-up synthetic row, only inside the rolled-back
    # transaction of this guard test, written by the one stamping function (REPO6-12).
    inserted = traffic_records_repo.insert_synthetic_records(
        db_session, [madeup_synthetic_values(region, bucket_at(3000), cars=2)]
    )
    assert inserted == 1

    # Rule (contract BLD-3a): the provenance count must be all zero in test mode.
    with pytest.raises(BuildRefused) as refused:
        run(db_session, tmp_path)

    assert "synthetic" in refused.value.message
    assert "provenance check" in refused.value.message
    assert_nothing_written(tmp_path)


# ---------------------------------------------------------------------
# T-D-08 read only
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_build_changes_no_row_of_any_table(db_session: Session, tmp_path: Path) -> None:
    """T-D-08 (BLD-2): the row counts of the 19 tables are the same before and after."""
    arrange_series(db_session)
    db_session.commit()
    before = table_counts(db_session)
    assert len(before) == 19

    # Rule (contract BLD-2): run_build only SELECTs.
    run(db_session, tmp_path)

    assert table_counts(db_session) == before


# ---------------------------------------------------------------------
# T-D-09 audit only
# ---------------------------------------------------------------------
@pytest.mark.db
def test_audit_only_writes_the_three_files_and_the_cadence_row_by_hand(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-09 (BLD-38, BLD-4): one 20-minute gap in a made-up series of camera 2701."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    region = arrange_region(db_session)
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_id,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=steady_values,
        skip={100, 101, 102},
    )

    # Rule (contract BLD-38): --audit-only writes AUDIT_ONLY_FILES only.
    result = run(db_session, tmp_path, audit_only=True)

    folder = tmp_path / "madeup_set"
    assert sorted(path.name for path in folder.iterdir()) == sorted(AUDIT_ONLY_FILES)
    assert set(result.files) == {"cadence_audit.csv", "summary.txt"}
    path = folder / "cadence_audit.csv"
    assert read_header(path) == list(CADENCE_COLUMNS)
    rows = [row for row in read_csv_rows(path) if row["camera"] == "2701"]
    assert len(rows) == 1
    row = rows[0]
    # By hand: 2301 frames 300 s apart except one gap of 4 x 300 = 1200 s.
    assert row["month"] == "2026-09"
    assert int(row["frames"]) == N_BUCKETS - 3
    for column in ("interval_p10_s", "interval_median_s", "interval_p90_s", "interval_min_s"):
        assert float(row[column]) == pytest.approx(300.0)
    assert float(row["interval_max_s"]) == pytest.approx(1200.0)
    assert int(row["gaps_over_600_s"]) == 1
    assert float(row["gap_hours_total"]) == pytest.approx(1200 / 3600, rel=1e-8)
    assert int(row["buckets_with_two_or_more_frames"]) == 0
    assert int(row["pending_frames"]) == 0
    assert int(row["processed_frames"]) == N_BUCKETS - 3
    assert int(row["other_status_frames"]) == 0


# ---------------------------------------------------------------------
# T-D-10 summary
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_summary_holds_the_expected_outputs_of_the_roadmap(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-10 (BLD-35): range, rows per split, gap rate, labels, configuration, report."""
    arrange_series(db_session)
    madeup_label(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=bucket_at(200) + timedelta(seconds=30),
        wait_minutes=12.5,
    )

    # Rule (contract BLD-35): the printed summary and summary.txt.
    result = run(db_session, tmp_path)

    assert dict(result.rows_per_split) == {
        "train": 1296,
        "gap": 144,
        "validation": 324,
        "calibration": 216,
        "test": 324,
    }
    assert result.label_count == 1
    lines = list(result.summary_lines)
    summary = "\n".join(lines)
    assert lines[0] == "Dataset madeup_set (test)"
    range_line = next(line for line in lines if line.startswith("Date range"))
    assert "2026-09-01" in range_line
    assert "2026-09-08" in range_line
    assert "2304 buckets" in range_line
    detection_line = next(line for line in lines if line.startswith("Detection configuration"))
    for part in ("madeup-det-a", "imgsz 1280", "conf 0.25", "iou 0.5", WEIGHTS_SHA_PREFIX):
        assert part in detection_line, part
    assert "Rows per split: train 1296, gap 144, validation 324, calibration 216, test 324" in lines
    # The made-up series has no hole, so every gap rate is 0.
    assert "Gap rate (missing buckets / buckets): overall 0.0000" in lines
    assert any(line.startswith("Usable sequence ends") for line in lines)
    assert "Waiting-time labels in the range (all checkpoints): 1" in lines
    report_heading = next(line for line in lines if line.startswith("Label report ("))
    assert "accepted_field_timing" in report_heading
    # The ALL line of the label report: 1 accepted field timing, accepted
    # automatically, 1 account (columns in the order of BLD-23).
    assert any(line.startswith("  ALL, ALL, ALL, 1, 0, 0, 1, 0, 0, 0, 0, 1, ") for line in lines)
    assert (
        "Little's Law: no throughput counts; every estimate is unavailable (no_recent_count)."
        in (lines)
    )
    assert "elapsed" not in summary.lower()
    text_file = (tmp_path / "madeup_set" / "summary.txt").read_text(encoding="utf-8")
    assert text_file.splitlines() == lines
    assert text_file.isascii()
    # BLD-32: no holiday row is loaded for 2026 here, so the holidays of the test block are
    # unknown, which the summary must not report as "none".
    for country in ("SG", "MY"):
        assert (
            f"public holidays of {country} in the test block are unknown for 324 of 324 bucket "
            "rows (calendar not loaded); none in the loaded part (ml_plan 10 asks for one)"
        ) in lines
        assert f"the test block holds no public holiday of {country}" not in summary
    # BLD-34: the manifest keys that record how the dataset was made.
    manifest = read_json(tmp_path / "madeup_set" / "manifest.json")
    for key in (
        "input_fingerprint",
        "observation_rules_in_force",
        "littles_law_settings",
        "constants",
        "split",
        "files",
        "command_line",
        "built_at",
    ):
        assert key in manifest, key
    assert sorted(manifest["observation_rules_in_force"]) == sorted(
        [
            "OBS_USER_REPORT_MAX_AGE_HOURS",
            "OBS_MAX_REPORTS_PER_DAY",
            "OBS_CLOCK_SKEW_SECONDS",
            "OBS_CONSISTENCY_WINDOW_MINUTES",
            "OBS_CONSISTENCY_MIN_NEIGHBOURS",
            "OBS_CONSISTENCY_ABS_MINUTES",
            "OBS_CONSISTENCY_REL_FRACTION",
            "OBS_ENTRY_ENABLED",
            "OBS_LABEL_FREEZE_DATE",
        ]
    )
    assert [block["name"] for block in manifest["split"]] == [
        "train",
        "gap",
        "validation",
        "gap",
        "calibration",
        "gap",
        "test",
    ]
    fingerprint = manifest["input_fingerprint"]
    assert fingerprint["traffic_records"]["rows_read"] == N_BUCKETS
    assert fingerprint["wait_observations"]["rows_read"] == 1
    assert set(manifest["files"]) == set(build_module.OUTPUT_FILES) - {"manifest.json"}


@pytest.mark.db
def test_the_summary_names_a_public_holiday_inside_the_test_block(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-10 (BLD-32): one made-up SG holiday on 2026-09-08 lies in the test block."""
    arrange_series(db_session)
    factories.make_holiday_record(
        db_session, country_code="SG", holiday_date=date(2026, 9, 8), name="madeup SG holiday"
    )

    result = run(db_session, tmp_path)

    lines = list(result.summary_lines)
    assert "the test block holds at least one public holiday of SG" in lines
    # No MY holiday row is loaded, so MY is unknown, not "none".
    assert any(
        line.startswith("public holidays of MY in the test block are unknown for ")
        for line in lines
    )


@pytest.mark.db
def test_the_summary_says_none_only_when_the_calendar_is_loaded(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-10 (BLD-32, BLD-18): a made-up SG holiday on 2026-09-01 loads the 2026 SG calendar
    but lies in the training block, so the test block holds none; MY stays unknown."""
    arrange_series(db_session)
    factories.make_holiday_record(
        db_session, country_code="SG", holiday_date=date(2026, 9, 1), name="madeup SG holiday"
    )

    result = run(db_session, tmp_path)

    lines = list(result.summary_lines)
    assert "the test block holds no public holiday of SG (ml_plan 10 asks for one)" in lines
    assert not any(line.startswith("public holidays of SG in the test block") for line in lines)
    assert any(
        line.startswith("public holidays of MY in the test block are unknown for ")
        for line in lines
    )


# ---------------------------------------------------------------------
# T-D-11 demonstration mode and the two filters
# ---------------------------------------------------------------------
def madeup_synthetic_values(
    region: CameraRegion, observed_at: datetime, *, cars: int
) -> SyntheticRecordValues:
    """One made-up synthetic row of a region at a bucket start (made-up test input)."""
    return SyntheticRecordValues(
        camera_region_id=region.id,
        location_id=region.location_id,
        direction=region.direction,
        observed_at=observed_at,
        car_count=cars,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        vehicle_density=0.15,
        median_spacing=None,
        is_saturated=False,
        mean_detection_confidence=None,
    )


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_demonstration_mode_uses_synthetic_rows_and_test_mode_ignores_them(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-D-11 (BLD-37, BLD-6, BLD-22, BLD-24, TST6-3): both filters of ml_plan 14."""
    region, _ = arrange_series(db_session, values=constant_values(8))
    # Rule (contract TST6-3): made-up synthetic rows and a made-up synthetic label exist
    # only inside the rolled-back transaction of this guard and filter test. They are
    # written by the two stamping functions, which check the database (REPO6-15).
    inserted = traffic_records_repo.insert_synthetic_records(
        db_session,
        [madeup_synthetic_values(region, bucket_at(index), cars=3) for index in range(N_BUCKETS)],
    )
    assert inserted == N_BUCKETS
    replaced = wait_repo.replace_synthetic_waits(
        db_session,
        [
            SyntheticWait(
                location_id=region.location_id,
                direction="SG_TO_MY",
                travel_mode="car",
                observed_at=bucket_at(100) + timedelta(seconds=20),
                wait_minutes=Decimal("30.00"),
            )
        ],
    )
    assert replaced == (0, 1)
    synthetic_id = db_session.execute(
        select(WaitObservation.id).where(WaitObservation.source == "synthetic")
    ).scalar_one()
    real_label = madeup_label(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=bucket_at(100) + timedelta(seconds=60),
        wait_minutes=12.0,
    )
    real_id = real_label.id

    # Rule (contract BLD-37): demonstration mode reads synthetic rows and labels only.
    run(db_session, tmp_path / "demo", settings=make_demo_api_settings())

    demo = tmp_path / "demo" / "madeup_set"
    demo_rows = read_csv_rows(demo / "buckets.csv")
    assert {row["car_count"] for row in demo_rows} == {"3"}
    assert {row["weather_missing"] for row in demo_rows} == {"1"}
    assert demo_rows[100]["wait_car_minutes"] == "30"
    demo_labels = read_csv_rows(demo / "labels.csv")
    assert [int(row["label_id"]) for row in demo_labels] == [synthetic_id]
    assert demo_labels[0]["source"] == "synthetic"
    manifest = read_json(demo / "manifest.json")
    assert manifest["data_source"] == "synthetic"
    assert manifest["database_mode"] == "demo"
    assert manifest["notice"] == NOTICE
    assert list(manifest["label_sources"]) == ["synthetic"]
    assert manifest["detection_configuration"]["chosen_by"] == "none"
    assert manifest["detection_configuration"]["detector_versions"] == []
    lines = (demo / "summary.txt").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "Dataset madeup_set (demo)"
    assert lines[1] == NOTICE
    # Every block of lines is preceded by the notice, never twice in a row (BLD-37).
    assert lines.count(NOTICE) >= 10
    assert all(
        not (first == NOTICE and second == NOTICE)
        for first, second in zip(lines, lines[1:], strict=False)
    )
    summary = "\n".join(lines)
    assert "Detection configuration: none (synthetic rows have no detector version)." in lines
    assert "accepted synthetic labels 1/150" in summary
    assert "not applicable (synthetic labels)" in summary
    assert "accepted real labels" not in summary
    assert "evaluated on synthetic labels" in lines
    assert lines.index("evaluated on synthetic labels") > lines.index(
        next(line for line in lines if "accepted synthetic labels" in line)
    )
    assert "Little's Law: no throughput counts; every estimate is unavailable (demo_mode)." in lines
    scaler = read_json(demo / "scaler.json")
    for name in ("temperature_c", "rain_mm_per_h", "wind_speed_kmh"):
        assert name in scaler["empty_features"]
    assert "NaN" not in (demo / "scaler.json").read_text(encoding="utf-8")
    # Changes after review: every JSON output of a demonstration build is marked.
    for json_name in (
        "references.json",
        "class_thresholds.json",
        "scaler.json",
        "data_quality.json",
        "littles_law_report.json",
    ):
        marked = read_json(demo / json_name)
        assert marked["data_source"] == "synthetic", json_name
        assert marked["notice"] == NOTICE, json_name

    # Rule (contract BLD-3a): test mode refuses while synthetic rows exist.
    with pytest.raises(BuildRefused):
        run(db_session, tmp_path / "refused")

    # Rule (contract BLD-6, BLD-22): with the provenance count patched to zero, test
    # mode ignores the synthetic rows and the synthetic label.
    zero = {marker: 0 for marker in provenance_repo.MARKERS}
    monkeypatch.setattr(provenance_repo, "count_synthetic_markers", lambda session: dict(zero))
    run(db_session, tmp_path / "test")

    real = tmp_path / "test" / "madeup_set"
    real_rows = read_csv_rows(real / "buckets.csv")
    assert {row["car_count"] for row in real_rows} == {"8"}
    assert real_rows[100]["wait_car_minutes"] == "12"
    real_labels = read_csv_rows(real / "labels.csv")
    assert [int(row["label_id"]) for row in real_labels] == [real_id]
    assert real_labels[0]["source"] == "field_timing"
    real_manifest = read_json(real / "manifest.json")
    assert real_manifest["data_source"] == "real"
    assert "notice" not in read_json(real / "references.json")
    assert "notice" not in real_manifest
    real_summary = (real / "summary.txt").read_text(encoding="utf-8")
    assert NOTICE not in real_summary
    assert "evaluated on synthetic labels" not in real_summary


# ---------------------------------------------------------------------
# T-D-12 the score is recomputed, never read
# ---------------------------------------------------------------------
def madeup_scoring_block(region_key: str, *, n_ref: float) -> dict[str, Any]:
    """A made-up scoring block that parse_scoring accepts (made-up test input)."""
    return {
        "weights": {"density": 1 / 3, "count": 1 / 3, "spacing": 1 / 3},
        "references": {region_key: {"n_ref": n_ref, "g_ref": 0.05}},
        "provisional_thresholds": {"WOODLANDS": {"SG_TO_MY": [10.0, 20.0, 30.0]}},
        "reference_period": {
            "start": "2026-09-01T00:00:00+00:00",
            "end": "2026-09-02T00:00:00+00:00",
        },
    }


@pytest.mark.db
def test_the_score_is_recomputed_and_stored_scores_or_scoring_blocks_change_nothing(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-12 (BLD-13, PREF-14): stored scores of 99 and a made-up scoring block are ignored."""
    region_key = "2701/madeup_2701_sg"
    version_id = madeup_detector_version(
        db_session, version="madeup-det-a", scoring=madeup_scoring_block(region_key, n_ref=50.0)
    )
    region = arrange_region(db_session)
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_id,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=steady_values,
    )
    region_id = region.id
    db_session.execute(
        text("UPDATE traffic_records SET congestion_score = 99 WHERE camera_region_id = :id"),
        {"id": region_id},
    )

    # Rule (contract BLD-13): every score is recomputed with the FINAL references of
    # the training block (here the whole training block, buckets 0..1295).
    run(db_session, tmp_path / "first")

    # By hand: the total of a made-up row is car + 1 motorcycle (steady_values).
    totals = np.array([index % 10 + 1 for index in range(1296)], dtype=float)
    reference = scoring.RegionReference(
        n_ref=max(float(np.percentile(totals, 95, method="linear")), 1.0), g_ref=0.2
    )
    weights = scoring.ScoreWeights(density=1 / 3, count=1 / 3, spacing=1 / 3)
    rows = read_csv_rows(tmp_path / "first" / "madeup_set" / "buckets.csv")
    for index in (0, 3, 9, 1295, 1500, 2303):
        values = steady_values(index)
        expected = scoring.congestion_score(
            total_vehicle_count=values.car + values.motorcycle,
            vehicle_density=values.density,
            median_spacing=values.spacing,
            reference=reference,
            weights=weights,
        )
        assert float(rows[index]["congestion_score"]) == pytest.approx(expected, rel=1e-8)
        assert float(rows[index]["congestion_score"]) != pytest.approx(99.0)

    # Rule (contract PREF-14): changing the stored scores and the scoring block
    # changes no output byte.
    db_session.execute(
        text("UPDATE traffic_records SET congestion_score = 42.5 WHERE camera_region_id = :id"),
        {"id": region_id},
    )
    db_session.execute(
        text(
            "UPDATE model_versions SET hyperparameters = jsonb_set(hyperparameters, "
            "'{scoring}', CAST(:block AS jsonb)) WHERE id = :id"
        ),
        {"block": json.dumps(madeup_scoring_block(region_key, n_ref=3.0)), "id": version_id},
    )
    run(db_session, tmp_path / "second")

    assert file_hashes(tmp_path / "first" / "madeup_set") == file_hashes(
        tmp_path / "second" / "madeup_set"
    )
