"""Tests of the provisional references command (Phase 6 contract section 10, T-D-50 to T-D-57).

The command computes PROVISIONAL score references (n_ref, g_ref per region) and
class thresholds (per checkpoint and direction) from a reference period of real rows
and registers a NEW detector version with the same weights plus
hyperparameters.scoring. It never activates a version (PREF-11).

Every detector version, region, frame and series here is a MADE-UP test input inside
the rolled-back test transaction. Files go to tmp_path only. The one registration
test reads the real weights through register_detector and is skipped without them
(TST6-7). The period is 2026-09-01 to 2026-09-08 (8 Singapore days, 2304 buckets).
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.dataset import build
from app.dataset import provisional_references as references_module
from app.dataset.provisional_references import (
    ReferenceComputation,
    ReferenceRequest,
    ReferencesRefused,
)
from app.ml import detector_config, scoring
from app.models import CameraRegion, ModelVersion
from app.workers import ml_startup
from app.workers.startup import CommandContext
from tests import cv_fixtures, factories
from tests.ground_truth_fixtures import (
    MADEUP_TODAY,
    MadeupValues,
    insert_madeup_series,
    madeup_confirmed_region,
    madeup_detector_version,
    make_demo_api_settings,
    make_observation_settings,
)

START_UTC: datetime = datetime(2026, 8, 31, 16, 0, tzinfo=UTC)  # local midnight 2026-09-01
END_UTC: datetime = datetime(2026, 9, 8, 16, 0, tzinfo=UTC)  # local midnight 2026-09-09
N_BUCKETS: int = 2304
TEST_DATABASE: str = "causeway_traffic_test"
SOURCE_VERSION: str = "madeup-det-src"  # a made-up detector version name
PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
WRAPPERS: Path = PROJECT_ROOT / "ml" / "preprocessing"
WEIGHTS: scoring.ScoreWeights = scoring.ScoreWeights(density=1 / 3, count=1 / 3, spacing=1 / 3)
VERSION_FILE_FIELDS: list[str] = [
    "format",
    "model_type",
    "version",
    "framework",
    "artifact_path",
    "training_data_source",
    "training_database",
    "trained_at",
    "metrics",
    "hyperparameters",
    "notes",
]
LAST_NOTE: str = (
    "Rows analysed before this version is activated keep a NULL score; a level appears only "
    "for buckets whose rows all come from this version."
)
NEEDS_WEIGHTS = pytest.mark.skipif(
    not cv_fixtures.weights_available(),
    reason="the yolov10n weights are missing or their sha256 differs",
)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def bucket_at(index: int) -> datetime:
    """Start of bucket number index of the made-up period."""
    return START_UTC + timedelta(seconds=300 * index)


def steady_values(index: int) -> MadeupValues:
    """Made-up test input: car 0 to 9 in turn; a spacing only from 3 cars on."""
    cars = index % 10
    return MadeupValues(car=cars, density=0.1, spacing=0.2 if cars >= 3 else None)


def empty_values(index: int) -> MadeupValues:
    """Made-up test input: an empty road (no vehicle, no spacing)."""
    return MadeupValues(car=0, density=0.1, spacing=None)


def arrange(
    session: Session,
    *,
    skip: frozenset[int] = frozenset(),
    with_tuas: bool = False,
) -> tuple[int, CameraRegion]:
    """The active made-up source version and a full series at Woodlands MY_TO_SG."""
    version_id = madeup_detector_version(session, version=SOURCE_VERSION, active=True)
    region = madeup_confirmed_region(
        session, camera="2701", name="madeup_2701_my", direction="MY_TO_SG"
    )
    insert_madeup_series(
        session,
        region=region,
        version_id=version_id,
        start=START_UTC,
        n_buckets=N_BUCKETS,
        values=steady_values,
        skip=skip,
    )
    if with_tuas:
        tuas = madeup_confirmed_region(
            session, camera="4703", name="madeup_4703_my", direction="MY_TO_SG"
        )
        insert_madeup_series(
            session,
            region=tuas,
            version_id=version_id,
            start=START_UTC,
            n_buckets=N_BUCKETS,
            values=empty_values,
        )
    return version_id, region


def make_request(**overrides: Any) -> ReferenceRequest:
    """The made-up request: the 8-day period with lowered minimums."""
    values: dict[str, Any] = {
        "start_date": date(2026, 9, 1),
        "end_date": date(2026, 9, 8),
        "min_region_rows": 100,
        "min_threshold_buckets": 100,
    }
    values.update(overrides)
    return ReferenceRequest(**values)


def compute(session: Session, output_dir: Path, **overrides: Any) -> ReferenceComputation:
    """Commit the arranged rows and compute on the test connection."""
    session.commit()
    return references_module.compute_provisional(
        session.connection(),
        make_request(**overrides),
        settings=make_observation_settings(),
        today=MADEUP_TODAY,
        database_name=TEST_DATABASE,
        output_dir=output_dir,
    )


def detector_rows(session: Session) -> int:
    """How many detector versions exist."""
    statement = select(func.count()).select_from(ModelVersion)
    return session.execute(statement.where(ModelVersion.model_type == "detector")).scalar_one()


def active_detector_id(session: Session) -> int | None:
    """The id of the active detector version, or None."""
    session.expire_all()
    statement = select(ModelVersion.id).where(
        ModelVersion.model_type == "detector", ModelVersion.is_active.is_(True)
    )
    return session.execute(statement).scalar_one_or_none()


def refusal_text(error: ReferencesRefused, capsys: pytest.CaptureFixture[str]) -> str:
    """The refusal message and everything printed so far."""
    captured = capsys.readouterr()
    return f"{error.message}\n{captured.out}\n{captured.err}"


def patch_main(
    monkeypatch: pytest.MonkeyPatch,
    session: Session,
    session_factory: Callable[[], Session],
    settings: Settings,
) -> None:
    """main() on the test transaction: start-up and snapshot replaced (CV-8 patching)."""

    def fake_prepare(name: str, *, needs_database: bool, **_: Any) -> CommandContext:
        assert name == "provisional_references"
        return CommandContext(
            settings=settings,
            engine=None,
            session_factory=session_factory,
            database_name=TEST_DATABASE,
        )

    @contextmanager
    def fake_snapshot(_settings: Settings) -> Iterator[Connection]:
        yield session.connection()

    monkeypatch.setattr(references_module, "prepare_ml_command", fake_prepare)
    monkeypatch.setattr(references_module, "snapshot_connection", fake_snapshot)


def main_arguments(output_dir: Path, *extra: str) -> list[str]:
    """The command line of the made-up period."""
    return [
        "--start-date",
        "2026-09-01",
        "--end-date",
        "2026-09-08",
        "--output-dir",
        str(output_dir),
        "--min-region-rows",
        "100",
        "--min-threshold-buckets",
        "100",
        *extra,
    ]


def hand_scores(reference: scoring.RegionReference) -> list[float]:
    """The congestion score of every made-up Woodlands row, by hand."""
    scores: list[float] = []
    for index in range(N_BUCKETS):
        values = steady_values(index)
        scores.append(
            scoring.congestion_score(
                total_vehicle_count=values.car,
                vehicle_density=values.density,
                median_spacing=values.spacing,
                reference=reference,
                weights=WEIGHTS,
            )
        )
    return scores


# ---------------------------------------------------------------------
# T-D-50 refusals for too little data
# ---------------------------------------------------------------------
@pytest.mark.db
def test_too_few_rows_are_refused_with_the_table_of_rows_per_region(
    db_session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-D-50 (PREF-5, REFS-2): one region below the minimum refuses the whole command."""
    arrange(db_session)
    before = detector_rows(db_session)

    # Rule (contract PREF-5): "too little data: run again after the back-fill ...".
    with pytest.raises(ReferencesRefused) as refused:
        compute(db_session, tmp_path, min_region_rows=5000)

    text = refusal_text(refused.value, capsys)
    assert "too little data" in text
    assert "2701/madeup_2701_my" in text
    assert str(N_BUCKETS) in text
    assert list(tmp_path.iterdir()) == []
    assert detector_rows(db_session) == before


@pytest.mark.db
def test_a_pending_frame_in_the_period_is_refused_naming_its_camera(
    db_session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-D-50 (PREF-5a a): detection of the period must be finished."""
    arrange(db_session)
    factories.make_traffic_image(
        db_session,
        camera_id=factories.get_camera(db_session, "2701").id,
        captured_at=bucket_at(5) + timedelta(seconds=100),  # a made-up pending frame
    )
    before = detector_rows(db_session)

    # Rule (contract PREF-5a): no pending frame of a camera with a confirmed region.
    with pytest.raises(ReferencesRefused) as refused:
        compute(db_session, tmp_path)

    text = refusal_text(refused.value, capsys)
    assert "detection of the period is not finished" in text
    assert "2701" in text
    assert "pending" in text
    assert list(tmp_path.iterdir()) == []
    assert detector_rows(db_session) == before


@pytest.mark.db
def test_a_region_with_rows_in_seventy_percent_of_the_buckets_is_refused(
    db_session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-D-50 (PREF-5a b): every region needs a row in at least 80 % of the buckets."""
    madeup_holes = frozenset(index for index in range(N_BUCKETS) if index % 10 in (0, 1, 2))
    arrange(db_session, skip=madeup_holes)
    before = detector_rows(db_session)

    # Rule (contract PREF-5a): "region <key> covers <x> % ...; at least 80 % are needed".
    with pytest.raises(ReferencesRefused) as refused:
        compute(db_session, tmp_path)

    text = refusal_text(refused.value, capsys)
    # By hand: 2304 - 3 x 231 = 1611 buckets with a row, 69.9 % of the period.
    assert "region 2701/madeup_2701_my covers" in text
    assert "at least 80 % are needed" in text
    assert list(tmp_path.iterdir()) == []
    assert detector_rows(db_session) == before


@pytest.mark.db
@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"end_date": date(2026, 9, 6)}, "the period must have 7 to 56 days; it has 6"),
        ({"end_date": date(2026, 10, 27)}, "the period must have 7 to 56 days; it has 57"),
        (
            # 8 days, so only the "ended" rule can refuse it.
            {"start_date": date(2026, 11, 12), "end_date": MADEUP_TODAY},
            "the period must have ended (the end date must be before today)",
        ),
        (
            # 8 days that end before the period starts: only the order rule refuses.
            {"start_date": date(2026, 9, 10), "end_date": date(2026, 9, 8)},
            "the start date is after the end date",
        ),
        (
            {"source_version": "madeup-unknown-version"},
            "the source version is not a registered detector version",
        ),
    ],
    ids=["six days", "fifty-seven days", "not ended", "start after end", "unknown source"],
)
def test_bad_periods_and_an_unknown_source_version_are_refused(
    db_session: Session, tmp_path: Path, overrides: dict[str, Any], expected: str
) -> None:
    """PREF-3, PREF-4: 7 to 56 ended days; the source must be a detector version."""
    arrange(db_session)

    # Rule (contract PREF-3, PREF-4): refused for the one rule each input breaks.
    with pytest.raises(ReferencesRefused) as refused:
        compute(db_session, tmp_path, **overrides)

    assert refused.value.message == expected
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------
# T-D-51 the computed values and the dry run
# ---------------------------------------------------------------------
@pytest.mark.db
def test_references_and_thresholds_equal_the_numpy_values_by_hand(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-51 (PREF-5, PREF-6, REFS-1 to REFS-5): the period's rows, computed by hand."""
    arrange(db_session)

    # Rule (contract PREF-6): thresholds from the combined scores with the NEW references.
    computation = compute(db_session, tmp_path, dry_run=True)

    totals = np.array([index % 10 for index in range(N_BUCKETS)], dtype=float)
    count_p95 = float(np.percentile(totals, 95, method="linear"))
    assert len(computation.regions) == 1
    region = computation.regions[0]
    assert region.region_key == "2701/madeup_2701_my"
    assert region.rows == N_BUCKETS
    assert region.spacing_rows == 1611  # buckets with 3 or more cars, counted by hand
    assert region.count_p95 == pytest.approx(count_p95)
    assert region.n_ref == pytest.approx(count_p95)
    assert region.spacing_p95 == pytest.approx(0.2)
    assert region.g_ref == pytest.approx(0.2)
    assert region.n_ref_floored is False
    assert region.g_ref_fallback is False

    scores = hand_scores(scoring.RegionReference(n_ref=count_p95, g_ref=0.2))
    expected = [float(value) for value in np.percentile(scores, [50, 80, 95], method="linear")]
    assert len(computation.thresholds) == 1
    pair = computation.thresholds[0]
    assert (pair.location_code, pair.direction) == ("WOODLANDS", "MY_TO_SG")
    assert pair.status == "ok"
    assert pair.buckets == N_BUCKETS
    assert pair.thresholds == pytest.approx(expected, rel=1e-9)
    assert computation.source_version == SOURCE_VERSION
    assert list(tmp_path.iterdir()) == []


@pytest.mark.db
def test_main_dry_run_prints_and_writes_nothing(
    db_session: Session,
    tmp_path: Path,
    worker_sessions: Callable[[], Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-D-51 (PREF-13, PREF-12): --dry-run computes and prints; no file, no row."""
    arrange(db_session)
    db_session.commit()
    before = detector_rows(db_session)
    patch_main(monkeypatch, db_session, worker_sessions, make_observation_settings())

    # Rule (contract PREF-13): exit 0, nothing written, nothing registered.
    code = references_module.main(main_arguments(tmp_path, "--dry-run"))

    assert code == 0
    assert list(tmp_path.iterdir()) == []
    assert detector_rows(db_session) == before
    printed = capsys.readouterr().out
    assert "2701/madeup_2701_my" in printed
    assert f"{SOURCE_VERSION}-ref1" in printed
    assert "ml_plan section 3 asks for four weeks" in printed


# ---------------------------------------------------------------------
# T-D-52 the new version name
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_new_version_name_counts_up_from_the_database_and_the_files(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-52 (PREF-7): <base>-ref<N>, N = 1 + the largest N in the database and files."""
    arrange(db_session)

    # Rule (contract PREF-7): no earlier -ref version -> -ref1.
    assert compute(db_session, tmp_path).new_version == f"{SOURCE_VERSION}-ref1"

    madeup_detector_version(db_session, version=f"{SOURCE_VERSION}-ref1")
    assert compute(db_session, tmp_path).new_version == f"{SOURCE_VERSION}-ref2"

    madeup_file = tmp_path / f"{SOURCE_VERSION}-ref3.json"  # made-up earlier version file
    madeup_file.write_text('{"madeup": true}\n', encoding="utf-8")
    assert compute(db_session, tmp_path).new_version == f"{SOURCE_VERSION}-ref4"

    # A source whose name already ends in -ref<digits>: the base drops it.
    madeup_detector_version(db_session, version=f"{SOURCE_VERSION}-ref7")
    computation = compute(db_session, tmp_path, source_version=f"{SOURCE_VERSION}-ref7")
    assert computation.new_version == f"{SOURCE_VERSION}-ref8"
    assert computation.source_version == f"{SOURCE_VERSION}-ref7"

    assert compute(db_session, tmp_path, new_version="madeup-chosen-name").new_version == (
        "madeup-chosen-name"
    )


@pytest.mark.db
@pytest.mark.parametrize("bad_name", ["Bad_Name!", "ab", f"{SOURCE_VERSION}-ref1"])
def test_a_bad_or_taken_new_version_is_refused(
    db_session: Session, tmp_path: Path, bad_name: str
) -> None:
    """T-D-52 (PREF-7): VERSION_PATTERN (fullmatch) and a name that already exists."""
    arrange(db_session)
    madeup_detector_version(db_session, version=f"{SOURCE_VERSION}-ref1")

    # Rule (contract PREF-7): refused.
    with pytest.raises(ReferencesRefused):
        compute(db_session, tmp_path, new_version=bad_name)


# ---------------------------------------------------------------------
# T-D-53 the version file
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_version_file_keeps_the_source_and_adds_only_scoring(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-53 (PREF-8, PREF-9, REFS-6): same detection, a valid scoring block, the notes."""
    source_id, _ = arrange(db_session, with_tuas=True)
    source_row = db_session.get(ModelVersion, source_id)
    assert source_row is not None
    source_hyperparameters = dict(source_row.hyperparameters)
    source_artifact = source_row.artifact_path
    source_metrics = dict(source_row.metrics or {})

    # Rule (contract PREF-8): the source's detection, features and selection unchanged
    # plus scoring; notes in the contract's order.
    computation = compute(db_session, tmp_path)

    version_file = computation.version_file
    assert version_file.format == "detector_version_v1"
    assert version_file.model_type == "detector"
    assert version_file.version == f"{SOURCE_VERSION}-ref1"
    assert version_file.framework == "ultralytics"
    assert version_file.artifact_path == source_artifact
    assert version_file.artifact_path == source_hyperparameters["detection"]["weights_file"]
    assert version_file.training_data_source == "real"
    assert version_file.training_database == TEST_DATABASE
    assert version_file.trained_at is None
    assert dict(version_file.metrics) == source_metrics
    data = version_file.hyperparameters.to_json()
    source = detector_config.parse_detector_hyperparameters(source_hyperparameters).to_json()
    assert data["detection"] == source["detection"]
    assert data["features"] == source["features"]
    assert data["selection"] == source["selection"]
    assert "scoring" not in source
    block = data["scoring"]
    assert set(block) == {"weights", "references", "provisional_thresholds", "reference_period"}
    assert scoring.parse_scoring({"scoring": block}) is not None
    assert block["weights"] == {"density": 1 / 3, "count": 1 / 3, "spacing": 1 / 3}
    assert set(block["references"]) == {"2701/madeup_2701_my", "4703/madeup_4703_my"}
    assert block["references"]["4703/madeup_4703_my"] == {"n_ref": 1.0, "g_ref": 1.0}
    assert set(block["provisional_thresholds"]) == {"WOODLANDS"}
    assert set(block["provisional_thresholds"]["WOODLANDS"]) == {"MY_TO_SG"}
    assert block["reference_period"] == {
        "start": START_UTC.isoformat(),
        "end": END_UTC.isoformat(),
    }
    assert block["reference_period"]["start"] == "2026-08-31T16:00:00+00:00"

    notes = list(version_file.notes)
    assert notes[0] == (
        f"Same weights and detection settings as {SOURCE_VERSION}; only "
        "hyperparameters.scoring is new."
    )
    assert notes[1].startswith(
        "Provisional score references and class thresholds computed from 2026-09-01 to "
        "2026-09-08 (Singapore dates) of database causeway_traffic_test"
    )
    assert "never in a training dataset or a reported metric" in notes[1]
    # PREF-5a: the lowest coverage closes note (2) as its own sentence.
    assert notes[1].endswith(
        "(ml_plan sections 3 and 7). Coverage of the period's buckets per region: at least 100.0 %."
    )
    assert notes[2] == "Score weights are equal, 1/3 each (ml_plan section 3)."
    assert notes[-1] == LAST_NOTE
    floor_notes = [note for note in notes if note.startswith("n_ref of ")]
    fallback_notes = [note for note in notes if note.startswith("g_ref of ")]
    threshold_notes = [note for note in notes if note.startswith("No provisional thresholds")]
    assert len(floor_notes) == 1
    assert floor_notes[0].startswith(
        "n_ref of 4703/madeup_4703_my floored at 1 vehicle (95th percentile "
    )
    assert fallback_notes == [
        "g_ref of 4703/madeup_4703_my set to 1.0: 0 spacing values, fewer than 50."
    ]
    assert threshold_notes == [
        "No provisional thresholds for TUAS MY_TO_SG: duplicate_thresholds; no level is "
        "shown there."
    ]
    assert notes.index(floor_notes[0]) < notes.index(threshold_notes[0])
    assert notes.index(fallback_notes[0]) < notes.index(threshold_notes[0])
    assert len(notes) == 7

    report = computation.report
    assert report["format"] == "provisional_references_v1"
    assert report["version"] == f"{SOURCE_VERSION}-ref1"
    assert report["source_version"] == SOURCE_VERSION
    assert report["database_name"] == TEST_DATABASE
    assert report["period"]["start_date"] == "2026-09-01"
    assert report["period"]["end_date"] == "2026-09-08"
    for entry in report["regions"]:
        assert {"coverage", "first_observed_at", "last_observed_at"} <= set(entry)

    # The report as the command writes it (datetimes become text there).
    dumped = json.dumps(version_file.model_dump(mode="json")) + build.json_bytes(report).decode(
        "utf-8"
    )
    assert str(PROJECT_ROOT) not in dumped
    assert str(tmp_path) not in dumped
    assert ":\\\\" not in dumped
    assert "postgresql" not in dumped


# ---------------------------------------------------------------------
# T-D-54 writing and registering
# ---------------------------------------------------------------------
@pytest.mark.db
@NEEDS_WEIGHTS
def test_write_and_register_registers_an_inactive_version_once(
    db_session: Session, tmp_path: Path, worker_sessions: Callable[[], Session]
) -> None:
    """T-D-54 (PREF-10, TST6-7): registered, not active; a second run changes nothing."""
    source_id, _ = arrange(db_session)
    computation = compute(db_session, tmp_path)
    settings = make_observation_settings()

    # Rule (contract PREF-10): both files written, then register_detector.
    first = references_module.write_and_register(
        computation, session_factory=worker_sessions, settings=settings, output_dir=tmp_path
    )

    new_version = f"{SOURCE_VERSION}-ref1"
    assert first.outcome == "registered"
    version_path = tmp_path / f"{new_version}.json"
    report_path = tmp_path / f"{new_version}.references.json"
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(
        [version_path.name, report_path.name]
    )
    written = json.loads(version_path.read_text(encoding="utf-8"))
    assert list(written) == VERSION_FILE_FIELDS
    assert detector_config.load_version_file(version_path).version == new_version
    assert json.loads(report_path.read_text(encoding="utf-8"))["format"] == (
        "provisional_references_v1"
    )
    db_session.expire_all()
    row = db_session.execute(
        select(ModelVersion).where(
            ModelVersion.model_type == "detector", ModelVersion.version == new_version
        )
    ).scalar_one()
    assert row.id == first.version_id
    assert row.is_active is False
    assert row.is_serving is False
    assert "scoring" in row.hyperparameters
    assert active_detector_id(db_session) == source_id
    version_bytes = version_path.read_bytes()

    # Rule (contract PREF-10): idempotent.
    second = references_module.write_and_register(
        computation, session_factory=worker_sessions, settings=settings, output_dir=tmp_path
    )

    assert second.outcome == "already_registered"
    assert second.version_id == first.version_id
    assert version_path.read_bytes() == version_bytes
    assert active_detector_id(db_session) == source_id


@pytest.mark.db
@pytest.mark.parametrize("failure", ["database", "interrupt"])
def test_a_failed_registration_leaves_no_version_file_behind(
    db_session: Session,
    tmp_path: Path,
    worker_sessions: Callable[[], Session],
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """T-D-54 (PREF-10): an error inside register_detector removes the files of this run."""
    arrange(db_session)
    computation = compute(db_session, tmp_path)
    output_dir = tmp_path / "versions"

    def failing_register(*_args: Any, **_kwargs: Any) -> Any:
        if failure == "interrupt":
            raise KeyboardInterrupt
        raise OperationalError("INSERT", {}, Exception("made-up lost connection"))

    monkeypatch.setattr(references_module.register_detector, "register_detector", failing_register)

    # Rule (PREF-10, changes after review): the version was not registered, so no
    # valid-looking version file may stay for a later run to count or register.
    expected = KeyboardInterrupt if failure == "interrupt" else OperationalError
    with pytest.raises(expected):
        references_module.write_and_register(
            computation,
            session_factory=worker_sessions,
            settings=make_observation_settings(),
            output_dir=output_dir,
        )

    assert list(output_dir.iterdir()) == []


# ---------------------------------------------------------------------
# T-D-55 demonstration mode
# ---------------------------------------------------------------------
@pytest.mark.usefixtures("restore_app_logging")
def test_demonstration_mode_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-D-55 (PREF-2, MLS-1): a detector version is never built from synthetic rows."""
    demo_settings = make_demo_api_settings()

    def demo_prepare(name: str, *, needs_database: bool, **_: Any) -> Any:
        return ml_startup.prepare_ml_command(
            name, needs_database=needs_database, settings=demo_settings
        )

    def no_snapshot(_settings: Settings) -> Any:
        raise AssertionError("the snapshot must not be opened in demonstration mode")

    monkeypatch.setattr(references_module, "prepare_ml_command", demo_prepare)
    monkeypatch.setattr(references_module, "snapshot_connection", no_snapshot)

    # Rule (contract PREF-2): prepare_ml_command refuses mode demo, exit 2.
    code = references_module.main(main_arguments(tmp_path))

    assert code == 2
    captured = capsys.readouterr()
    assert "provisional_references does not run in database mode demo" in (
        captured.out + captured.err
    )
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------
# T-D-56 nothing is activated
# ---------------------------------------------------------------------
@pytest.mark.db
@NEEDS_WEIGHTS
def test_the_command_never_changes_the_active_detector_version(
    db_session: Session,
    tmp_path: Path,
    worker_sessions: Callable[[], Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-D-56 (PREF-11, PREF-12): main registers; the active version stays the same."""
    source_id, _ = arrange(db_session)
    db_session.commit()
    patch_main(monkeypatch, db_session, worker_sessions, make_observation_settings())

    # Rule (contract PREF-11): the command never activates a version.
    code = references_module.main(main_arguments(tmp_path))

    assert code == 0
    assert active_detector_id(db_session) == source_id
    new_version = f"{SOURCE_VERSION}-ref1"
    row = db_session.execute(
        select(ModelVersion).where(ModelVersion.version == new_version)
    ).scalar_one()
    assert row.is_active is False
    printed = capsys.readouterr().out
    assert f"python -m app.workers.register_detector activate --version {new_version}" in printed
    assert (tmp_path / f"{new_version}.json").is_file()


# ---------------------------------------------------------------------
# T-D-57 the wrappers
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("file_name", "module"),
    [
        ("build_dataset.py", "app.dataset.build"),
        ("provisional_references.py", "app.dataset.provisional_references"),
    ],
)
def test_the_two_wrappers_are_short_and_hold_no_logic(file_name: str, module: str) -> None:
    """T-D-57 (wrapper rule of section 2.3): at most 12 lines; all logic in backend/app."""
    path = WRAPPERS / file_name

    # Rule (contract section 2.3): docstring, import of main, raise SystemExit(main()).
    content = path.read_text(encoding="utf-8")

    lines = content.splitlines()
    assert len(lines) <= 12
    assert f"Same as `python -m {module}`; all logic lives in backend/app." in content
    assert f"from {module} import main" in content
    assert "raise SystemExit(main())" in content
    assert 'if __name__ == "__main__":' in content
    assert content.isascii()
