"""Tests of the demonstration loader (Phase 6 contract 11.3, T-M-10 to T-M-14).

The tests marked "db" call load_bundle() inside the rolled-back transaction of
the test database (TST6-3): it is the one place where synthetic rows may exist
in causeway_traffic_test, and the fixture "no_synthetic_left" proves on a new
connection afterwards that none is left. The repository functions under the
loader check the connected database themselves (REPO6-15). No test connects to
causeway_traffic_demo.

The other tests need no database: run_load() and main() are checked with
made-up sessions and a replaced guard, and must refuse before anything is
read or written. Seeds, dates and settings are MADE-UP test input.
"""

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import DEMO_DATABASE_NAME, Settings
from app.database import guard
from app.database.base import Base
from app.demo import generator, loader
from app.demo.generator import Bundle
from app.demo.loader import LoadResult
from app.demo.regions import DEMO_REGION_NAMES, DEMO_REGIONS
from app.models import Camera, CameraRegion, Location, TrafficRecord, WaitObservation
from app.workers import ml_startup
from app.workers.startup import StartupRefused

# made-up test input: a seed and two past Singapore days.
MADEUP_SEED: int = 31337
MADEUP_START: date = date(2026, 9, 1)
MADEUP_END: date = date(2026, 9, 2)
MADEUP_TODAY: date = date(2026, 11, 19)
MADEUP_DEMO_URL: str = (
    "postgresql+psycopg://madeup_user:closedport-placeholder@127.0.0.1:59999/causeway_traffic_demo"
)
LOADED_TABLES: frozenset[str] = frozenset(
    {"camera_regions", "traffic_records", "wait_observations"}
)


def madeup_demo_settings() -> Settings:
    """Made-up demonstration settings; the URL points at a closed port."""
    return Settings(
        _env_file=None, app_env="development", demo_mode=True, demo_database_url=MADEUP_DEMO_URL
    )


def table_counts(session: Session) -> dict[str, int]:
    """The number of rows of every table of the schema."""
    return {
        table.name: int(session.execute(select(func.count()).select_from(table)).scalar_one())
        for table in Base.metadata.sorted_tables
    }


def madeup_bundle() -> Bundle:
    """A two-day made-up bundle (synthetic, invented values)."""
    return generator.generate(MADEUP_SEED, MADEUP_START, MADEUP_END)


def assert_real_column(stored: float | None, expected: float | None) -> None:
    """A REAL (float4) column: None stays None, a number agrees to rel 1e-6."""
    if expected is None:
        assert stored is None
    else:
        assert stored == pytest.approx(expected, rel=1e-6)


# ---------------------------------------------------------------------
# T-M-10 what one load stores (db, TST6-3)
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_load_bundle_stores_confirmed_regions_and_marked_rows(db_session: Session) -> None:
    """T-M-10 (LOAD-3, DEMO-1): regions confirmed and active; records and waits marked synthetic."""
    bundle = madeup_bundle()
    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    # Rule (contract LOAD-3): regions, then records, then waits, in the caller's transaction.
    result = loader.load_bundle(db_session, bundle)

    assert result == LoadResult(
        regions=4,
        records_offered=2 * 288 * 4,
        records_inserted=2 * 288 * 4,
        waits_deleted=0,
        waits_inserted=len(bundle.waits),
    )

    regions = db_session.execute(
        select(CameraRegion, Camera.source_camera_id, Location.code)
        .join(Camera, Camera.id == CameraRegion.camera_id)
        .join(Location, Location.id == CameraRegion.location_id)
        .where(CameraRegion.name.in_(DEMO_REGION_NAMES))
    ).all()
    by_name = {row.CameraRegion.name: row for row in regions}
    assert set(by_name) == set(DEMO_REGION_NAMES)
    for region in DEMO_REGIONS:
        row = by_name[region.name]
        assert row.CameraRegion.is_confirmed is True
        assert row.CameraRegion.is_active is True
        assert row.source_camera_id == region.camera_source_id
        assert row.code == region.location_code
        assert row.CameraRegion.direction == region.direction
        assert row.CameraRegion.polygon == [[x, y] for x, y in region.polygon]
        assert row.CameraRegion.lane_axis == [[x, y] for x, y in region.lane_axis]
    name_of = {row.CameraRegion.id: row.CameraRegion.name for row in regions}

    stored_records = db_session.execute(
        select(TrafficRecord).where(TrafficRecord.camera_region_id.in_(list(name_of)))
    ).scalars()
    stored = {(name_of[r.camera_region_id], r.observed_at): r for r in stored_records}
    assert len(stored) == len(bundle.records)
    for record in bundle.records:
        row = stored[(record.region_name, record.observed_at)]
        region = by_name[record.region_name].CameraRegion
        assert row.data_source == "synthetic"
        assert row.image_id is None
        assert row.detector_model_version_id is None
        assert row.congestion_score is None
        assert row.location_id == region.location_id
        assert row.direction == region.direction
        assert (
            row.car_count,
            row.motorcycle_count,
            row.bus_count,
            row.heavy_vehicle_count,
            row.total_vehicle_count,
            row.is_saturated,
        ) == (
            record.car_count,
            record.motorcycle_count,
            record.bus_count,
            record.heavy_vehicle_count,
            record.total_vehicle_count,
            record.is_saturated,
        )
        assert_real_column(row.vehicle_density, record.vehicle_density)
        assert_real_column(row.median_spacing, record.median_spacing)
        assert_real_column(row.mean_detection_confidence, record.mean_detection_confidence)

    waits = db_session.execute(
        select(WaitObservation, Location.code)
        .join(Location, Location.id == WaitObservation.location_id)
        .where(WaitObservation.source == "synthetic")
    ).all()
    assert len(waits) == len(bundle.waits)
    for row in waits:
        wait = row.WaitObservation
        assert wait.quality_status == "accepted"
        assert wait.quality_notes == "generated"
        assert wait.user_id is None
        assert wait.cleared_at is None
        assert wait.reviewed_at is None
    stored_waits = sorted(
        (
            row.code,
            row.WaitObservation.direction,
            row.WaitObservation.travel_mode,
            row.WaitObservation.observed_at,
            row.WaitObservation.wait_minutes,
        )
        for row in waits
    )
    assert stored_waits == sorted(
        (w.location_code, w.direction, w.travel_mode, w.observed_at, w.wait_minutes)
        for w in bundle.waits
    )


# ---------------------------------------------------------------------
# T-M-11 only its three kinds of rows (db, TST6-3)
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_the_loader_writes_only_its_three_tables(db_session: Session) -> None:
    """T-M-11 (LOAD-4, roadmap "only its three kinds of rows"): 16 tables keep their counts."""
    bundle = madeup_bundle()
    before = table_counts(db_session)
    assert len(before) == 19
    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    # Rule (contract LOAD-4): camera_regions, traffic_records and wait_observations only.
    loader.load_bundle(db_session, bundle)
    after = table_counts(db_session)
    changed = {name: after[name] - before[name] for name in before if after[name] != before[name]}
    assert changed == {
        "camera_regions": 4,
        "traffic_records": 2 * 288 * 4,
        "wait_observations": len(bundle.waits),
    }
    assert set(changed) == LOADED_TABLES


# ---------------------------------------------------------------------
# T-M-12 a second load (db, TST6-3)
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_a_second_load_inserts_no_region_and_no_record_and_replaces_the_waits(
    db_session: Session,
) -> None:
    """T-M-12 (LOAD-5, roadmap "the loader can be run twice"): no duplicate anywhere."""
    bundle = madeup_bundle()
    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    first = loader.load_bundle(db_session, bundle)
    counts_after_first = table_counts(db_session)
    region_ids_first = sorted(
        db_session.execute(
            select(CameraRegion.id).where(CameraRegion.name.in_(DEMO_REGION_NAMES))
        ).scalars()
    )
    # Rule (contract LOAD-5): the same bundle again.
    second = loader.load_bundle(db_session, bundle)
    assert second == LoadResult(
        regions=4,
        records_offered=first.records_offered,
        records_inserted=0,
        waits_deleted=first.waits_inserted,
        waits_inserted=first.waits_inserted,
    )
    assert table_counts(db_session) == counts_after_first
    region_ids_second = sorted(
        db_session.execute(
            select(CameraRegion.id).where(CameraRegion.name.in_(DEMO_REGION_NAMES))
        ).scalars()
    )
    assert region_ids_second == region_ids_first


# ---------------------------------------------------------------------
# The guard refuses the test database for real (db, nothing synthetic written)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_run_load_with_demo_settings_refuses_the_test_database(
    db_session: Session, worker_sessions: Callable[[], Session], tmp_path: Path
) -> None:
    """LOAD-2: demo settings but a connection to causeway_traffic_test -> StartupRefused, no row.

    A demonstration URL that pointed at another database is refused by the
    guard on the live connection, before the bundle is read.
    """
    bundle_dir = tmp_path / "bundle"
    generator.write_bundle(
        bundle_dir, seed=MADEUP_SEED, start_date=MADEUP_START, end_date=MADEUP_END
    )
    before = table_counts(db_session)
    # Rule (contract LOAD-2): the guard must return causeway_traffic_demo.
    with pytest.raises(StartupRefused):
        loader.run_load(
            worker_sessions, madeup_demo_settings(), bundle_dir=bundle_dir, today=MADEUP_TODAY
        )
    assert table_counts(db_session) == before


# ---------------------------------------------------------------------
# T-M-13 refused outside demonstration mode (no database)
# ---------------------------------------------------------------------
def never_called(name: str) -> Callable[..., Any]:
    """A replacement that fails the test when it is called."""

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"{name} must not be called")

    return fail


@pytest.mark.parametrize(
    "settings",
    [
        Settings(_env_file=None, app_env="test"),
        Settings(_env_file=None, app_env="test", demo_mode=True),
        Settings(_env_file=None, app_env="development", demo_mode=False),
    ],
    ids=["test-mode", "test-wins-over-demo", "real-mode"],
)
def test_run_load_outside_demonstration_mode_is_refused_before_any_session(
    settings: Settings, tmp_path: Path
) -> None:
    """T-M-13 (LOAD-2): run_load with test or real settings -> StartupRefused, no session opened."""
    # Rule (contract LOAD-2): settings.database_mode must be "demo".
    with pytest.raises(StartupRefused):
        loader.run_load(
            never_called("the session factory"),
            settings,
            bundle_dir=tmp_path,
            today=MADEUP_TODAY,
        )


@pytest.mark.parametrize(
    ("settings", "mode"),
    [
        (Settings(_env_file=None, app_env="test"), "test"),
        (Settings(_env_file=None, app_env="development", demo_mode=False), "real"),
    ],
    ids=["test-mode", "real-mode"],
)
def test_the_command_outside_demonstration_mode_is_refused_before_the_database(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    settings: Settings,
    mode: str,
) -> None:
    """T-M-13 (LOAD-1): main in test and real mode -> exit 2; no engine, guard or load."""
    monkeypatch.setattr(ml_startup, "get_settings", lambda: settings)
    monkeypatch.setattr(ml_startup, "configure_logging", lambda settings: None)
    monkeypatch.setattr(ml_startup, "get_engine", never_called("get_engine"))
    monkeypatch.setattr(ml_startup, "run_database_guard", never_called("run_database_guard"))
    monkeypatch.setattr(loader, "run_load", never_called("run_load"))
    # Rule (contract LOAD-1): prepare_ml_command("demo_load") runs in demo mode only.
    exit_code = loader.main([])
    assert exit_code == 2
    assert f"demo_load does not run in database mode {mode}" in capsys.readouterr().err


# ---------------------------------------------------------------------
# T-M-14 and the database-name refusals of run_load (no database)
# ---------------------------------------------------------------------
class MadeupSession:
    """A made-up session: hands out a made-up connection and counts commits."""

    def __init__(self) -> None:
        self.commits = 0
        self.closed = False

    def __enter__(self) -> "MadeupSession":
        return self

    def __exit__(self, *args: object) -> None:
        self.closed = True

    def connection(self) -> str:
        return "madeup-connection"

    def commit(self) -> None:
        self.commits += 1


class LoadRecorder:
    """Replaces read_bundle and load_bundle; the guard answers a chosen database name."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, database: str, end_date: date) -> None:
        self.session = MadeupSession()
        self.reads: list[Path] = []
        self.loads: list[Any] = []
        self.guard_calls: list[Any] = []
        self.bundle = Bundle(
            seed=MADEUP_SEED,
            start_date=date(2026, 9, 1),
            end_date=end_date,
            regions=DEMO_REGIONS,
            records=(),
            waits=(),
        )

        def assert_database_matches_mode(connection: Any, settings: Settings) -> str:
            self.guard_calls.append((connection, settings.database_mode))
            return database

        def read_bundle(folder: Path) -> Bundle:
            self.reads.append(folder)
            return self.bundle

        def load_bundle(session: Any, bundle: Bundle) -> LoadResult:
            self.loads.append((session, bundle))
            return LoadResult(0, 0, 0, 0, 0)

        monkeypatch.setattr(guard, "assert_database_matches_mode", assert_database_matches_mode)
        monkeypatch.setattr(loader.generator, "read_bundle", read_bundle)
        monkeypatch.setattr(loader, "load_bundle", load_bundle)

    def factory(self) -> MadeupSession:
        return self.session


def test_a_bundle_whose_last_day_is_today_is_refused_before_load_bundle(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T-M-14 (LOAD-2): end_date == today -> StartupRefused; load_bundle and commit never run."""
    recorder = LoadRecorder(monkeypatch, database=DEMO_DATABASE_NAME, end_date=MADEUP_TODAY)
    # Rule (contract LOAD-2): "the last generated day must have ended".
    with pytest.raises(StartupRefused, match="the last generated day must have ended"):
        loader.run_load(
            recorder.factory, madeup_demo_settings(), bundle_dir=tmp_path, today=MADEUP_TODAY
        )
    assert recorder.guard_calls == [("madeup-connection", "demo")]
    assert recorder.reads == [tmp_path]
    assert recorder.loads == []
    assert recorder.session.commits == 0


def test_a_bundle_whose_last_day_has_ended_is_loaded_and_committed_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T-M-14 (LOAD-2): the positive control: end_date before today -> load_bundle, one commit."""
    recorder = LoadRecorder(monkeypatch, database=DEMO_DATABASE_NAME, end_date=date(2026, 11, 18))
    # Rule (contract LOAD-2): mode, guard, read_bundle, date, load_bundle, one commit.
    loader.run_load(
        recorder.factory, madeup_demo_settings(), bundle_dir=tmp_path, today=MADEUP_TODAY
    )
    assert recorder.loads == [(recorder.session, recorder.bundle)]
    assert recorder.session.commits == 1


@pytest.mark.parametrize(
    "database", ["causeway_traffic", "causeway_traffic_test", "postgres", "madeup_other"]
)
def test_run_load_refuses_any_database_name_but_the_demonstration_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database: str
) -> None:
    """LOAD-2: the guard answers another database -> StartupRefused before the bundle is read."""
    recorder = LoadRecorder(monkeypatch, database=database, end_date=date(2026, 9, 2))
    # Rule (contract LOAD-2): the guard must return DEMO_DATABASE_NAME.
    with pytest.raises(StartupRefused):
        loader.run_load(
            recorder.factory, madeup_demo_settings(), bundle_dir=tmp_path, today=MADEUP_TODAY
        )
    assert recorder.reads == []
    assert recorder.loads == []
    assert recorder.session.commits == 0


def test_run_load_turns_a_guard_failure_into_a_refusal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """LOAD-2: a DatabaseModeError of the guard -> StartupRefused; nothing read or written."""
    recorder = LoadRecorder(monkeypatch, database=DEMO_DATABASE_NAME, end_date=date(2026, 9, 2))

    def wrong_database(connection: Any, settings: Settings) -> str:
        raise guard.DatabaseModeError("made-up: connected to 'causeway_traffic'")

    monkeypatch.setattr(guard, "assert_database_matches_mode", wrong_database)
    # Rule (contract LOAD-2): otherwise StartupRefused and nothing is written.
    with pytest.raises(StartupRefused):
        loader.run_load(
            recorder.factory, madeup_demo_settings(), bundle_dir=tmp_path, today=MADEUP_TODAY
        )
    assert recorder.reads == []
    assert recorder.loads == []
    assert recorder.session.commits == 0
