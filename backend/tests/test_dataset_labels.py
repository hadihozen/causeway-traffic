"""Tests of the waiting-time labels in the dataset (Phase 6 contract, T-D-40 to T-D-45).

Labels come only from people: accepted rows of wait_observations whose source is
field_timing or user_report (the allow-list, SC6-5). The tests check how they are
attached to buckets (BLD-22), the zero-label build (BLD-30), the label report
(BLD-23), the policy progress (BLD-24), the Little's Law report (LL-8, LL-9) and
that no label value comes from anywhere else (SC6-5).

Every label, account, count and series here is a MADE-UP test input inside the
rolled-back test transaction. A made-up label is a test input, never a label of the
project (TST6-2). Outputs go to tmp_path only.
"""

import csv
import json
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.dataset import build as build_module
from app.dataset import labels as labels_module
from app.dataset import split as split_module
from app.dataset.build import BuildResult
from app.ml import dataset_rules
from app.models import WaitObservation
from tests import factories
from tests.ground_truth_fixtures import (
    MADEUP_TODAY,
    MadeupValues,
    insert_madeup_series,
    madeup_build_request,
    madeup_confirmed_region,
    madeup_detector_version,
    madeup_label,
    make_observation_settings,
)

START_UTC: datetime = datetime(2026, 8, 31, 16, 0, tzinfo=UTC)  # local midnight 2026-09-01
N_BUCKETS: int = 2304
TIME_FORMAT: str = "%Y-%m-%dT%H:%M:%SZ"

LABEL_COLUMNS: list[str] = [
    "label_id",
    "location_code",
    "direction",
    "travel_mode",
    "source",
    "observed_at",
    "bucket_start",
    "wait_minutes",
    "label_end",
    "split",
]
REPORT_COLUMNS: list[str] = [
    "location_code",
    "direction",
    "travel_mode",
    "accepted_field_timing",
    "accepted_user_report",
    "accepted_synthetic",
    "accepted_automatically",
    "accepted_by_review",
    "pending",
    "flagged",
    "rejected",
    "distinct_accounts",
    "largest_account_share",
    "accepted_user_report_without_account",
    "max_created_at",
    "max_reviewed_at",
]
ZERO_LABEL_LINE: str = (
    "0 waiting-time labels: the waiting-time label columns are empty. In the real database "
    "this is expected until the supervisor answers decision 9."
)
NO_COUNTS_LINE: str = (
    "Little's Law: no throughput counts; every estimate is unavailable (no_recent_count)."
)
LL_SENTENCE: str = (
    "Little's Law values are estimates of the time to cross the visible stretch, or "
    "calibrated estimates; never measured waits."
)
WAIT_COLUMNS: tuple[str, ...] = (
    "wait_car_minutes",
    "wait_motorcycle_minutes",
    "wait_bus_minutes",
    "wait_other_minutes",
)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def bucket_at(index: int) -> datetime:
    """Start of bucket number index of the made-up timeline."""
    return START_UTC + timedelta(seconds=300 * index)


def text_of(moment: datetime) -> str:
    """A time in the builder's one format."""
    return moment.astimezone(UTC).strftime(TIME_FORMAT)


def constant_values(cars: int) -> Callable[[int], MadeupValues]:
    """Made-up test input: the same values in every bucket, never saturated."""

    def _values(index: int) -> MadeupValues:
        return MadeupValues(car=cars, density=0.2, spacing=0.3, confidence=0.6)

    return _values


def arrange_series(
    session: Session,
    *,
    cars: int = 12,
    skip: frozenset[int] = frozenset(),
) -> None:
    """A made-up confirmed region at Woodlands SG_TO_MY with a full 8-day series."""
    version_id = madeup_detector_version(session, version="madeup-det-a")
    region = madeup_confirmed_region(
        session, camera="2701", name="madeup_2701_sg", direction="SG_TO_MY"
    )
    insert_madeup_series(
        session,
        region=region,
        version_id=version_id,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=constant_values(cars),
        skip=skip,
    )


def run(
    session: Session, output_root: Path, *, settings: Settings | None = None, **overrides: Any
) -> BuildResult:
    """Commit the arranged rows, then build into output_root on the test connection."""
    session.commit()
    return build_module.run_build(
        session.connection(),
        madeup_build_request(**overrides),
        settings=settings if settings is not None else make_observation_settings(),
        output_root=output_root,
        today=MADEUP_TODAY,
        command_line=["madeup"],
    )


def read_rows(output_root: Path, file_name: str) -> list[dict[str, str]]:
    """The rows of a CSV file of the dataset madeup_set."""
    with (output_root / "madeup_set" / file_name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_header(output_root: Path, file_name: str) -> list[str]:
    """The header of a CSV file of the dataset madeup_set."""
    with (output_root / "madeup_set" / file_name).open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


def read_json(output_root: Path, file_name: str) -> Any:
    """A JSON file of the dataset madeup_set."""
    return json.loads((output_root / "madeup_set" / file_name).read_text(encoding="utf-8"))


def woodlands_rows(output_root: Path) -> list[dict[str, str]]:
    """The bucket rows of Woodlands SG_TO_MY, in time order."""
    return [
        row
        for row in read_rows(output_root, "buckets.csv")
        if (row["location_code"], row["direction"]) == ("WOODLANDS", "SG_TO_MY")
    ]


def location_id(session: Session, code: str) -> int:
    """The id of a seeded checkpoint."""
    return factories.get_location(session, code).id


def madeup_wait(session: Session, **values: Any) -> WaitObservation:
    """A made-up wait_observations row through the Phase 2 factory."""
    return factories.make_wait_observation(session, **values)


def strings_in(value: Any) -> Iterator[str]:
    """Every string (keys and values) inside a JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from strings_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings_in(item)


def littles_law_entries(report: Any) -> list[dict[str, Any]]:
    """Every entry of littles_law_report.json (one per checkpoint, direction and mode)."""
    entries = report["entries"]
    assert isinstance(entries, list)
    return entries


def entry_for(report: Any, code: str, direction: str, mode: str) -> dict[str, Any]:
    """The one Little's Law entry of a checkpoint, direction and throughput mode."""
    matches = [
        entry
        for entry in littles_law_entries(report)
        if (entry["location_code"], entry["direction"], entry["travel_mode"])
        == (code, direction, mode)
    ]
    assert len(matches) == 1, (code, direction, mode)
    return matches[0]


# ---------------------------------------------------------------------
# T-D-40 labels attached to buckets
# ---------------------------------------------------------------------
@pytest.mark.db
def test_labels_attach_to_the_bucket_of_the_join_time_per_mode(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-40 (BLD-22): median per bucket and mode; only accepted allow-listed rows."""
    camera_missing_bucket = 400
    arrange_series(db_session, skip=frozenset({camera_missing_bucket}))
    common = {"location_code": "WOODLANDS", "direction": "SG_TO_MY"}
    first = madeup_label(
        db_session,
        **common,
        travel_mode="car",
        observed_at=bucket_at(200) + timedelta(seconds=30),
        wait_minutes=10.0,
    )
    second = madeup_label(
        db_session,
        **common,
        travel_mode="car",
        observed_at=bucket_at(200) + timedelta(seconds=120),
        wait_minutes=20.0,
        source="user_report",
    )
    motorcycle = madeup_label(
        db_session,
        **common,
        travel_mode="motorcycle",
        observed_at=bucket_at(200) + timedelta(seconds=60),
        wait_minutes=5.0,
    )
    for status in ("pending", "flagged"):
        madeup_label(
            db_session,
            **common,
            travel_mode="car",
            observed_at=bucket_at(300) + timedelta(seconds=10 if status == "pending" else 20),
            wait_minutes=40.0,
            source="user_report",
            quality_status=status,
        )
    madeup_wait(
        db_session,
        source="user_report",
        location_id=location_id(db_session, "WOODLANDS"),
        observed_at=bucket_at(300) + timedelta(seconds=30),
        wait_minutes=Decimal("45.00"),
        quality_status="rejected",
        reviewed_at=datetime(2026, 10, 1, tzinfo=UTC),
    )
    missing_bucket_label = madeup_label(
        db_session,
        **common,
        travel_mode="car",
        observed_at=bucket_at(camera_missing_bucket) + timedelta(seconds=90),
        wait_minutes=7.0,
    )
    jb_label = madeup_label(
        db_session,
        location_code="JB_CIQ",
        direction="MY_TO_SG",
        travel_mode="car",
        observed_at=bucket_at(250),
        wait_minutes=33.0,
    )
    ids = {
        "first": first.id,
        "second": second.id,
        "motorcycle": motorcycle.id,
        "missing": missing_bucket_label.id,
        "jb": jb_label.id,
    }

    # Rule (contract BLD-22): the whitelist through label_rows; bucket of the JOIN time.
    result = run(db_session, tmp_path)

    rows = woodlands_rows(tmp_path)
    labelled = rows[200]
    assert labelled["bucket_start"] == text_of(bucket_at(200))
    assert float(labelled["wait_car_minutes"]) == pytest.approx(15.0)
    assert labelled["n_wait_car"] == "2"
    assert float(labelled["wait_motorcycle_minutes"]) == pytest.approx(5.0)
    assert labelled["n_wait_motorcycle"] == "1"
    assert labelled["wait_bus_minutes"] == ""
    assert labelled["n_wait_bus"] == "0"
    not_labels = rows[300]
    assert not_labels["wait_car_minutes"] == ""
    assert not_labels["n_wait_car"] == "0"
    # A label keeps its value when its camera bucket is missing.
    missing = rows[camera_missing_bucket]
    assert missing["is_missing"] == "1"
    assert float(missing["wait_car_minutes"]) == pytest.approx(7.0)
    assert missing["n_wait_car"] == "1"
    for index in (0, 199, 201, 2303):
        for column in WAIT_COLUMNS:
            assert rows[index][column] == ""
        for mode in ("car", "motorcycle", "bus", "other"):
            assert rows[index][f"n_wait_{mode}"] == "0"
    total_labels = sum(
        int(row[f"n_wait_{mode}"]) for row in rows for mode in ("car", "motorcycle", "bus", "other")
    )
    assert total_labels == 4
    assert result.label_count == 5

    assert read_header(tmp_path, "labels.csv") == LABEL_COLUMNS
    labels = read_rows(tmp_path, "labels.csv")
    assert [int(row["label_id"]) for row in labels] == [
        ids["first"],
        ids["motorcycle"],
        ids["second"],
        ids["jb"],
        ids["missing"],
    ]
    by_id = {int(row["label_id"]): row for row in labels}
    jb = by_id[ids["jb"]]
    assert (jb["location_code"], jb["direction"], jb["travel_mode"]) == (
        "JB_CIQ",
        "MY_TO_SG",
        "car",
    )
    assert float(jb["wait_minutes"]) == pytest.approx(33.0)
    first_row = by_id[ids["first"]]
    assert first_row["source"] == "field_timing"
    assert first_row["observed_at"] == text_of(bucket_at(200) + timedelta(seconds=30))
    assert first_row["bucket_start"] == text_of(bucket_at(200))
    assert first_row["split"] == "train"
    assert by_id[ids["second"]]["source"] == "user_report"
    # JB_CIQ has no camera: its label is a line of labels.csv only, never a bucket row.
    all_rows = read_rows(tmp_path, "buckets.csv")
    assert {(row["location_code"], row["direction"]) for row in all_rows} == {
        ("WOODLANDS", "SG_TO_MY")
    }
    assert "33" not in {row["wait_car_minutes"] for row in all_rows}


# ---------------------------------------------------------------------
# T-D-41 zero labels
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_build_without_any_label_runs_and_says_so(db_session: Session, tmp_path: Path) -> None:
    """T-D-41 (BLD-30): empty label columns, header-only labels.csv, the zero line."""
    arrange_series(db_session)

    # Rule (contract BLD-30): zero labels never stop the build.
    result = run(db_session, tmp_path)

    assert result.label_count == 0
    assert ZERO_LABEL_LINE in result.summary_lines
    assert read_header(tmp_path, "labels.csv") == LABEL_COLUMNS
    assert read_rows(tmp_path, "labels.csv") == []
    assert read_header(tmp_path, "label_report.csv") == REPORT_COLUMNS
    report = read_rows(tmp_path, "label_report.csv")
    assert len(report) == 1
    all_line = report[0]
    assert (all_line["location_code"], all_line["direction"], all_line["travel_mode"]) == (
        "ALL",
        "ALL",
        "ALL",
    )
    for column in REPORT_COLUMNS[3:12]:
        assert all_line[column] == "0", column
    assert all_line["largest_account_share"] == ""
    rows = woodlands_rows(tmp_path)
    assert {row[column] for row in rows for column in WAIT_COLUMNS} == {""}
    assert {row["n_wait_car"] for row in rows} == {"0"}


# ---------------------------------------------------------------------
# T-D-42 the label report
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_label_report_by_hand(db_session: Session, tmp_path: Path) -> None:
    """T-D-42 (BLD-23): counts by source and status, accounts, shares, maximum times."""
    arrange_series(db_session)
    woodlands = location_id(db_session, "WOODLANDS")
    surveyor = factories.make_user(db_session, role="field_surveyor")
    first_user = factories.make_user(db_session)
    second_user = factories.make_user(db_session)
    user_ids = [str(surveyor.id), str(first_user.id), str(second_user.id)]
    # Made-up past times of entry and review.
    created = [datetime(2026, 10, 1, hour, tzinfo=UTC) for hour in range(1, 9)]
    reviewed_early = datetime(2026, 10, 5, 8, tzinfo=UTC)
    reviewed_late = datetime(2026, 10, 6, 9, 30, tzinfo=UTC)
    common = {"location_id": woodlands, "direction": "SG_TO_MY", "travel_mode": "car"}

    def at(index: int, seconds: int = 0) -> datetime:
        return bucket_at(index) + timedelta(seconds=seconds)

    madeup_wait(
        db_session,
        **common,
        source="field_timing",
        user_id=surveyor.id,
        observed_at=at(10),
        quality_status="accepted",
        created_at=created[0],
    )
    madeup_wait(
        db_session,
        **common,
        source="user_report",
        user_id=first_user.id,
        observed_at=at(20),
        quality_status="accepted",
        created_at=created[1],
    )
    madeup_wait(
        db_session,
        **common,
        source="user_report",
        user_id=first_user.id,
        observed_at=at(30),
        quality_status="accepted",
        created_at=created[2],
    )
    madeup_wait(
        db_session,
        **common,
        source="user_report",
        user_id=second_user.id,
        observed_at=at(40),
        quality_status="accepted",
        created_at=created[3],
        reviewed_at=reviewed_early,
    )
    madeup_wait(
        db_session,
        **common,
        source="user_report",
        user_id=second_user.id,
        observed_at=at(50),
        quality_status="pending",
        created_at=created[4],
    )
    madeup_wait(
        db_session,
        **common,
        source="user_report",
        user_id=first_user.id,
        observed_at=at(60),
        quality_status="flagged",
        created_at=created[5],
    )
    madeup_wait(
        db_session,
        **common,
        source="user_report",
        user_id=first_user.id,
        observed_at=at(70),
        quality_status="rejected",
        created_at=created[6],
        reviewed_at=reviewed_late,
    )
    madeup_wait(
        db_session,
        location_id=woodlands,
        direction="SG_TO_MY",
        travel_mode="motorcycle",
        source="field_timing",
        user_id=surveyor.id,
        observed_at=at(80),
        quality_status="accepted",
        created_at=created[7],
    )

    # Rule (contract BLD-23): one line per (checkpoint, direction, mode) and the ALL line.
    run(db_session, tmp_path)

    assert read_header(tmp_path, "label_report.csv") == REPORT_COLUMNS
    report = read_rows(tmp_path, "label_report.csv")
    assert [(row["location_code"], row["direction"], row["travel_mode"]) for row in report] == [
        ("WOODLANDS", "SG_TO_MY", "car"),
        ("WOODLANDS", "SG_TO_MY", "motorcycle"),
        ("ALL", "ALL", "ALL"),
    ]
    car, motorcycle, everything = report
    expected_car = {
        "accepted_field_timing": "1",
        "accepted_user_report": "3",
        "accepted_synthetic": "0",
        "accepted_automatically": "3",
        "accepted_by_review": "1",
        "pending": "1",
        "flagged": "1",
        "rejected": "1",
        "distinct_accounts": "3",
        "largest_account_share": "0.6667",
        "max_created_at": text_of(created[6]),
        "max_reviewed_at": text_of(reviewed_late),
    }
    assert {key: car[key] for key in expected_car} == expected_car
    assert motorcycle["accepted_field_timing"] == "1"
    assert motorcycle["accepted_user_report"] == "0"
    assert motorcycle["distinct_accounts"] == "1"
    assert motorcycle["largest_account_share"] == ""
    assert motorcycle["max_created_at"] == text_of(created[7])
    assert motorcycle["max_reviewed_at"] == ""
    assert everything["accepted_field_timing"] == "2"
    assert everything["accepted_user_report"] == "3"
    assert everything["accepted_automatically"] == "4"
    assert everything["accepted_by_review"] == "1"
    assert everything["rejected"] == "1"
    assert everything["distinct_accounts"] == "3"
    assert everything["largest_account_share"] == "0.6667"
    assert everything["max_created_at"] == text_of(created[7])
    assert everything["max_reviewed_at"] == text_of(reviewed_late)

    folder = tmp_path / "madeup_set"
    for path in folder.iterdir():
        content = path.read_text(encoding="utf-8")
        for user_id in user_ids:
            assert user_id not in content, path.name
            assert uuid.UUID(user_id).hex not in content, path.name


# ---------------------------------------------------------------------
# T-D-43 policy progress
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_policy_progress_is_printed_for_a_madeup_pair(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-43 (BLD-24): progress next to the ml_plan 5 minimums; never decided here."""
    arrange_series(db_session)
    common = {"location_code": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car"}
    madeup_label(db_session, **common, observed_at=bucket_at(100), wait_minutes=10.0)
    madeup_label(db_session, **common, observed_at=bucket_at(1800), wait_minutes=11.0)
    madeup_label(db_session, **common, observed_at=bucket_at(2100), wait_minutes=12.0)

    # Rule (contract BLD-24): printed with the line that the training script checks it.
    result = run(db_session, tmp_path)

    lines = list(result.summary_lines)
    summary = "\n".join(lines)
    assert "checked by the Phase 7 training script; shown here for progress only" in summary
    progress = [
        line
        for line in lines
        if line.strip().startswith("WOODLANDS SG_TO_MY car:") and "/150" in line
    ]
    assert len(progress) == 1
    line = progress[0]
    # By hand: 3 accepted field timings on 3 local dates (1, 7 and 8 September),
    # all between 06:00 and 12:00 local time, so no hour band reaches 15 labels;
    # bucket 1800 is in the calibration block and bucket 2100 in the test block.
    for part in (
        "accepted real labels 3/150",
        "local dates 3/15",
        "0/4 (need 3)",
        "field timings 3/30",
        "calibration labels 1/30",
        "test labels 1/30",
        "distinct accounts 3",
    ):
        assert part in line, part
    assert "accepted synthetic labels" not in summary
    assert "evaluated on synthetic labels" not in summary
    assert result.label_count == 3


# ---------------------------------------------------------------------
# T-D-44 the Little's Law report
# ---------------------------------------------------------------------
def littles_law_settings() -> Settings:
    """Explicit Little's Law settings (the documented starting values, TST6-10)."""
    return make_observation_settings(
        littles_law_recency_minutes=30,
        throughput_min_period_seconds=300,
        littles_law_queue_window_minutes=15,
        littles_law_max_change_fraction=0.5,
    )


@pytest.mark.db
def test_without_throughput_counts_every_entry_is_empty(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-44 (LL-8, LL-9): no count -> counts 0, pairs 0, too_few_pairs, the summary line."""
    arrange_series(db_session)
    madeup_label(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=bucket_at(600),
        wait_minutes=10.0,
    )

    # Rule (contract LL-9): every estimate is unavailable without a count.
    result = run(db_session, tmp_path, settings=littles_law_settings())

    report = read_json(tmp_path, "littles_law_report.json")
    entries = littles_law_entries(report)
    # The camera checkpoints of the seed (WOODLANDS, TUAS) x 2 directions x 4 modes.
    assert [(e["location_code"], e["direction"], e["travel_mode"]) for e in entries] == [
        (code, direction, mode)
        for code in ("WOODLANDS", "TUAS")
        for direction in ("SG_TO_MY", "MY_TO_SG")
        for mode in ("car", "motorcycle", "bus", "mixed")
    ]
    for entry in entries:
        assert entry["counts"] == 0
        assert entry["counts_long_enough"] == 0
        assert entry["pairs"] == 0
        assert entry["fit"]["reason"] == "too_few_pairs"
        assert entry["fit"]["usable"] is False
        assert entry["fit"]["k"] is None
    car = entry_for(report, "WOODLANDS", "SG_TO_MY", "car")
    assert car["field_timings_train"] == 1
    assert entry_for(report, "WOODLANDS", "SG_TO_MY", "mixed")["field_timings_train"] == 0
    assert NO_COUNTS_LINE in result.summary_lines
    assert LL_SENTENCE in set(strings_in(report))
    assert report["settings"] == {
        "LITTLES_LAW_RECENCY_MINUTES": 30,
        "THROUGHPUT_MIN_PERIOD_SECONDS": 300,
        "LITTLES_LAW_QUEUE_WINDOW_MINUTES": 15,
        "LITTLES_LAW_MAX_CHANGE_FRACTION": 0.5,
        "K_MIN_PAIRS": 10,
        "K_MAX_RELATIVE_IQR": 0.5,
    }
    assert "measured" not in json.dumps(report).replace("never measured waits", "")


@pytest.mark.db
def test_one_count_and_one_field_timing_make_one_pair(db_session: Session, tmp_path: Path) -> None:
    """T-D-44 (LL-8, LL-3, LL-4, LL-5): L = 12 cars, lambda = 6 a minute, W_LL = 2 min."""
    arrange_series(db_session, cars=12)
    timing_at = bucket_at(600)  # in the training block
    madeup_label(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=timing_at,
        wait_minutes=10.0,
    )
    factories.make_throughput_observation(
        db_session,
        location_id=location_id(db_session, "WOODLANDS"),
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=timing_at - timedelta(minutes=20),  # made-up count, ends 10 min before
        period_seconds=600,
        vehicles_counted=60,
    )

    # Rule (contract LL-8): one pair (w_measured, W_LL) per field timing of the
    # training block; k = 10 / 2 = 5, but one pair is too few to use.
    run(db_session, tmp_path, settings=littles_law_settings())

    report = read_json(tmp_path, "littles_law_report.json")
    entry = entry_for(report, "WOODLANDS", "SG_TO_MY", "car")
    assert entry["counts"] == 1
    assert entry["counts_long_enough"] == 1
    assert entry["field_timings_train"] == 1
    assert entry["pairs"] == 1
    assert entry["fit"]["reason"] == "too_few_pairs"
    assert entry["fit"]["usable"] is False
    assert entry["fit"]["pairs"] == 1
    assert entry["fit"]["k"] == pytest.approx(5.0)
    assert entry["fit"]["relative_iqr"] is None
    other = entry_for(report, "WOODLANDS", "SG_TO_MY", "motorcycle")
    assert other["counts"] == 0
    assert other["pairs"] == 0


@pytest.mark.db
def test_a_count_that_ended_before_the_range_start_is_still_recent(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-44 (LL-8, LL-2): counts are read from start - recency; early timings excluded.

    The contract's example (a count ending 10 minutes before the start, a timing 20
    minutes after it) lies exactly on the exclusive bound of LL-2 (at - 30 min ==
    ended_at), so the count here ends 5 minutes before the start: the same rule,
    clearly inside it.
    """
    arrange_series(db_session, cars=12)
    common = {"location_code": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car"}
    madeup_label(
        db_session, **common, observed_at=START_UTC + timedelta(minutes=20), wait_minutes=8.0
    )
    madeup_label(
        db_session, **common, observed_at=START_UTC + timedelta(minutes=5), wait_minutes=6.0
    )
    factories.make_throughput_observation(
        db_session,
        location_id=location_id(db_session, "WOODLANDS"),
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=START_UTC - timedelta(minutes=15),  # made-up count, ends at start - 5 min
        period_seconds=600,
        vehicles_counted=30,
    )

    # Rule (contract LL-8): the count is recent for the timing at start + 20 min
    # (L = 12, lambda = 3, W_LL = 4, k = 2); the timing at start + 5 min has a queue
    # window that starts before the range: excluded_near_range_start.
    run(db_session, tmp_path, settings=littles_law_settings())

    entry = entry_for(
        read_json(tmp_path, "littles_law_report.json"), "WOODLANDS", "SG_TO_MY", "car"
    )
    assert entry["counts"] == 0
    assert entry["counts_long_enough"] == 0
    assert entry["field_timings_train"] == 2
    assert entry["excluded_near_range_start"] == 1
    assert entry["pairs"] == 1
    assert entry["fit"]["k"] == pytest.approx(2.0)
    assert entry["fit"]["reason"] == "too_few_pairs"


# ---------------------------------------------------------------------
# T-D-45 no label from anywhere else
# ---------------------------------------------------------------------
@pytest.mark.db
def test_every_label_value_comes_from_an_accepted_allow_listed_row(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-45 (SC6-5): label columns hold only waits of wait_observations, never a score."""
    arrange_series(db_session, cars=15)
    madeup_label(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="bus",
        observed_at=bucket_at(50) + timedelta(seconds=15),
        wait_minutes=17.25,
    )
    madeup_label(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=bucket_at(51),
        wait_minutes=3.5,
        quality_status="pending",
    )

    # Rule (contract SC6-5): a label is accepted AND source IN the allow-list.
    run(db_session, tmp_path)

    accepted = db_session.execute(
        select(WaitObservation.id, WaitObservation.wait_minutes).where(
            WaitObservation.quality_status == "accepted",
            WaitObservation.source.in_(("field_timing", "user_report")),
        )
    ).all()
    database_waits = {float(wait) for _, wait in accepted}
    assert database_waits == {17.25}
    rows = woodlands_rows(tmp_path)
    found = {float(row[column]) for row in rows for column in WAIT_COLUMNS if row[column] != ""}
    assert found == database_waits
    scores = {row["congestion_score"] for row in rows if row["congestion_score"] != ""}
    assert scores
    labels = read_rows(tmp_path, "labels.csv")
    assert {int(row["label_id"]) for row in labels} == {row_id for row_id, _ in accepted}
    assert {float(row["wait_minutes"]) for row in labels} == database_waits
    assert not any("score" in column for column in read_header(tmp_path, "labels.csv"))


def test_three_labels_of_one_bucket_give_their_median_not_their_mean() -> None:
    """T-D-40 (BLD-22) without a database: several labels of one bucket give their MEDIAN."""
    madeup_labels = pd.DataFrame(
        {
            "label_id": [1, 2, 3, 4],
            "location_code": ["WOODLANDS", "WOODLANDS", "WOODLANDS", "WOODLANDS"],
            "direction": ["SG_TO_MY", "SG_TO_MY", "SG_TO_MY", "SG_TO_MY"],
            "travel_mode": ["car", "car", "car", "car"],
            "source": ["field_timing", "user_report", "user_report", "field_timing"],
            "observed_at": pd.to_datetime(
                [
                    START_UTC + timedelta(minutes=10, seconds=5),
                    START_UTC + timedelta(minutes=11),
                    START_UTC + timedelta(minutes=14, seconds=59),
                    START_UTC + timedelta(minutes=15),
                ],
                utc=True,
            ).as_unit("us"),
            "wait_minutes": [10.0, 11.0, 30.0, 8.0],
        }
    )  # made-up test input

    # Rule (contract BLD-22): bucket of the join time; median of its labels, then their count.
    columns = labels_module.bucket_label_columns(
        madeup_labels,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        start_utc=START_UTC,
        n_buckets=6,
    )

    # Bucket 2 (10:00 to 14:59) holds 10, 11 and 30: median 11 (the mean would be 17).
    assert columns["wait_car_minutes"].iloc[2] == 11.0
    assert columns["n_wait_car"].iloc[2] == 3
    assert columns["wait_car_minutes"].iloc[3] == 8.0
    assert columns["n_wait_car"].iloc[3] == 1
    assert columns["wait_car_minutes"].isna().tolist() == [True, True, False, False, True, True]
    assert columns["n_wait_car"].tolist() == [0, 0, 3, 1, 0, 0]
    assert columns["n_wait_motorcycle"].tolist() == [0, 0, 0, 0, 0, 0]


# ---------------------------------------------------------------------
# Changes after review: labels that run past their block, deleted accounts
# ---------------------------------------------------------------------
def madeup_names() -> tuple[object, int, int]:
    """The split names of the made-up 8-day timeline, the first validation and gap index."""
    blocks = dataset_rules.split_blocks(N_BUCKETS)
    names = split_module.split_names(N_BUCKETS, blocks)
    train = next(block for block in blocks if block.name == "train")
    validation = next(block for block in blocks if block.name == "validation")
    return names, train.stop_index, validation.start_index


def test_a_label_whose_wait_ends_after_its_block_gets_the_split_gap() -> None:
    """BLD-22 (changes after review): a train target may not depend on validation traffic.

    No database: made-up labels on the made-up timeline.
    """
    names, train_stop, validation_start = madeup_names()
    last_train = bucket_at(train_stop - 1)
    madeup_labels = pd.DataFrame(
        {
            "label_id": [1, 2, 3, 4, 5],
            "location_code": ["WOODLANDS"] * 5,
            "direction": ["SG_TO_MY"] * 5,
            "travel_mode": ["car"] * 5,
            "source": ["field_timing"] * 5,
            "observed_at": pd.to_datetime(
                [
                    last_train + timedelta(seconds=30),  # 300 minutes: ends in validation
                    last_train,  # 5 minutes: ends exactly at the block end
                    bucket_at(validation_start),  # 0 minutes at the block start
                    bucket_at(N_BUCKETS - 1),  # last bucket: the test block never ends early
                    bucket_at(train_stop),  # inside the gap already
                ],
                utc=True,
            ).as_unit("us"),
            "wait_minutes": [300.0, 5.0, 0.0, 600.0, 600.0],
        }
    )  # made-up test input

    splits, crossing = labels_module.label_splits(
        madeup_labels, start_utc=START_UTC, names_by_index=names
    )
    frame = labels_module.labels_csv_frame(madeup_labels, start_utc=START_UTC, names_by_index=names)

    assert list(splits) == ["gap", "train", "validation", "test", "gap"]
    assert list(crossing) == [True, False, False, False, False]
    assert list(frame.columns) == LABEL_COLUMNS
    assert frame.loc[frame["label_id"] == 1, "label_end"].item() == text_of(
        last_train + timedelta(seconds=30, minutes=300)
    )
    assert frame.loc[frame["label_id"] == 1, "split"].item() == "gap"
    assert frame.loc[frame["label_id"] == 2, "split"].item() == "train"


@pytest.mark.db
def test_a_label_running_past_its_block_stays_out_of_the_bucket_columns(
    db_session: Session, tmp_path: Path
) -> None:
    """BLD-22 (changes after review): split gap in labels.csv, no bucket value, counted."""
    arrange_series(db_session)
    _names, train_stop, _validation_start = madeup_names()
    common = {"location_code": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car"}
    crossing = madeup_label(
        db_session, **common, observed_at=bucket_at(train_stop - 1), wait_minutes=300.0
    )
    kept = madeup_label(db_session, **common, observed_at=bucket_at(100), wait_minutes=12.0)
    crossing_id, kept_id = crossing.id, kept.id

    result = run(db_session, tmp_path)

    by_id = {int(row["label_id"]): row for row in read_rows(tmp_path, "labels.csv")}
    assert by_id[crossing_id]["split"] == "gap"
    assert by_id[crossing_id]["label_end"] == text_of(
        bucket_at(train_stop - 1) + timedelta(minutes=300)
    )
    assert by_id[kept_id]["split"] == "train"
    rows = woodlands_rows(tmp_path)
    assert rows[train_stop - 1]["split"] == "train"
    assert rows[train_stop - 1]["wait_car_minutes"] == ""
    assert rows[train_stop - 1]["n_wait_car"] == "0"
    assert rows[100]["wait_car_minutes"] == "12"
    assert read_json(tmp_path, "data_quality.json")["labels_crossing_block_end"] == 1
    assert (
        "1 labels end after the end of their block (observed_at + wait_minutes): split gap, "
        "left out of the bucket label columns"
    ) in result.summary_lines


def test_reports_of_deleted_accounts_never_count_as_one_account() -> None:
    """BLD-23 (changes after review): user_id NULL is no account; it is counted apart.

    No database: made-up report rows; the account ids are made up.
    """
    created = pd.to_datetime([START_UTC] * 5, utc=True).as_unit("us")
    madeup_rows = pd.DataFrame(
        {
            "location_code": ["WOODLANDS"] * 5,
            "direction": ["SG_TO_MY"] * 5,
            "travel_mode": ["car"] * 5,
            "source": ["user_report"] * 5,
            "quality_status": ["accepted"] * 5,
            "user_id": ["madeup-account-a", "madeup-account-b", None, None, None],
            "observed_at": created,
            "created_at": created,
            "reviewed_at": pd.Series([pd.NaT] * 5, dtype="datetime64[us, UTC]"),
        }
    )  # made-up test input

    report = labels_module.label_report(madeup_rows)

    every = report.loc[report["location_code"] == "ALL"].iloc[0]
    assert every["distinct_accounts"] == 2
    # By hand: the largest known account holds 1 of the 5 accepted user reports.
    assert every["largest_account_share"] == "0.2000"
    assert every["accepted_user_report_without_account"] == 3

    only_deleted = labels_module.label_report(madeup_rows.iloc[2:])
    every = only_deleted.loc[only_deleted["location_code"] == "ALL"].iloc[0]
    assert every["distinct_accounts"] == 0
    assert every["largest_account_share"] == ""
    assert every["accepted_user_report_without_account"] == 3
