"""Tests of the demonstration worker and its feed (Phase 6 contract 11.4, T-M-30 to T-M-32).

The feed tests marked "db" run run_feed_once() inside the rolled-back
transaction of the test database (TST6-3), on four MADE-UP demonstration
regions; the fixture "no_synthetic_left" proves afterwards on a new connection
that no synthetic row is left. The feed's own repository call checks the
connected database (REPO6-15). The clock is a made-up "now" passed in. The
start-up tests need no database: main() must refuse before any engine is made.
No process is started and no test connects to causeway_traffic_demo.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.base import Base
from app.demo import generator
from app.demo.regions import DEMO_REGION_NAMES, DEMO_REGIONS, region_by_name
from app.models import TrafficRecord
from app.repositories import camera_regions as camera_regions_repo
from app.workers import demo_worker, startup
from app.workers.startup import StartupRefused
from tests.factories import get_camera, get_location, make_camera_region

# made-up test input: a seed and a "now" (14:02:30 Singapore).
MADEUP_SEED: int = 9001
MADEUP_NOW: datetime = datetime(2026, 11, 19, 6, 2, 30, tzinfo=UTC)
BUCKET: timedelta = timedelta(seconds=300)


def never_called(name: str) -> Callable[..., Any]:
    """A replacement that fails the test when it is called."""

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"{name} must not be called")

    return fail


def table_counts(session: Session) -> dict[str, int]:
    """The number of rows of every table of the schema."""
    return {
        table.name: int(session.execute(select(func.count()).select_from(table)).scalar_one())
        for table in Base.metadata.sorted_tables
    }


def madeup_demo_regions(session: Session) -> dict[str, int]:
    """Insert the four demonstration regions, confirmed and active (made-up test input)."""
    ids: dict[str, int] = {}
    for region in DEMO_REGIONS:
        row = make_camera_region(
            session,
            camera_id=get_camera(session, region.camera_source_id).id,
            name=region.name,
            location_id=get_location(session, region.location_code).id,
            direction=region.direction,
            polygon=[[x, y] for x, y in region.polygon],
            lane_axis=[[x, y] for x, y in region.lane_axis],
            is_confirmed=True,
        )
        ids[region.name] = int(row.id)
    session.commit()
    return ids


def synthetic_rows(session: Session, region_ids: dict[str, int]) -> list[TrafficRecord]:
    """The synthetic traffic rows of these regions, oldest first."""
    statement = (
        select(TrafficRecord)
        .where(
            TrafficRecord.camera_region_id.in_(list(region_ids.values())),
            TrafficRecord.data_source == "synthetic",
        )
        .order_by(TrafficRecord.observed_at, TrafficRecord.camera_region_id)
    )
    return list(session.execute(statement).scalars())


def assert_row_equals_generator(row: TrafficRecord, name: str) -> None:
    """Counts and flags exactly, the three REAL columns to rel 1e-6 (as T-M-10)."""
    expected = generator.generate_bucket(MADEUP_SEED, region_by_name(name), row.observed_at)
    assert row.image_id is None
    assert row.detector_model_version_id is None
    assert (
        row.car_count,
        row.motorcycle_count,
        row.bus_count,
        row.heavy_vehicle_count,
        row.total_vehicle_count,
        row.is_saturated,
    ) == (
        expected.car_count,
        expected.motorcycle_count,
        expected.bus_count,
        expected.heavy_vehicle_count,
        expected.total_vehicle_count,
        expected.is_saturated,
    )
    for stored, value in (
        (row.vehicle_density, expected.vehicle_density),
        (row.median_spacing, expected.median_spacing),
        (row.mean_detection_confidence, expected.mean_detection_confidence),
    ):
        if value is None:
            assert stored is None
        else:
            assert stored == pytest.approx(value, rel=1e-6)


# ---------------------------------------------------------------------
# T-M-30 the start refuses every mode but demo (no database)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "settings",
    [
        Settings(_env_file=None, app_env="test"),
        Settings(_env_file=None, app_env="test", demo_mode=True),
        Settings(_env_file=None, app_env="development", demo_mode=False),
    ],
    ids=["test-mode", "test-wins-over-demo", "real-mode"],
)
def test_the_worker_refuses_to_start_outside_demonstration_mode(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], settings: Settings
) -> None:
    """T-M-30 (FEED-2): main with test or real settings -> exit 2, no engine made."""
    monkeypatch.setattr(demo_worker, "get_settings", lambda: settings)
    monkeypatch.setattr(demo_worker, "configure_logging", lambda settings: None)
    monkeypatch.setattr(demo_worker, "get_engine", never_called("get_engine"))
    monkeypatch.setattr(demo_worker, "run_database_guard", never_called("run_database_guard"))
    # Rule (contract FEED-2): "the demonstration worker runs only with DEMO_MODE=true".
    exit_code = demo_worker.main(["--once"])
    assert exit_code == 2
    assert "DEMO_MODE=true" in capsys.readouterr().err


def test_the_worker_has_its_own_lock_key_and_feed_limits() -> None:
    """FEED-2, FEED-3, FEED-4: the contract's constants; the lock key is not a collector key."""
    # Rule (contract FEED-2): its own lock key; PROCESS_LOCK_KEYS is not changed.
    assert demo_worker.DEMO_WORKER_LOCK_KEY == 40_060_001
    assert demo_worker.FEED_MAX_BUCKETS == 288
    assert demo_worker.FEED_WAKE_DELAY_SECONDS == 5
    assert demo_worker.DEMO_WORKER_LOCK_KEY not in startup.PROCESS_LOCK_KEYS.values()
    assert set(startup.PROCESS_LOCK_KEYS) == {
        "scheduler",
        "backfill_images",
        "backfill_weather",
        "audit_image_archive",
    }


@dataclass
class MadeupRegionRow:
    """A made-up camera_regions row as list_regions returns it."""

    id: int
    name: str


class MadeupSession:
    """A made-up session for find_demo_regions."""

    def __enter__(self) -> "MadeupSession":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def rollback(self) -> None:
        return None


def test_the_worker_start_needs_all_four_demonstration_regions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FEED-2: three of the four regions -> StartupRefused "run scripts\\demo_reset.ps1 first"."""
    rows = [MadeupRegionRow(id=10 + i, name=name) for i, name in enumerate(DEMO_REGION_NAMES)]
    rows.append(MadeupRegionRow(id=99, name="madeup_real_region"))
    shown: list[list[MadeupRegionRow]] = [rows[1:]]
    monkeypatch.setattr(camera_regions_repo, "list_regions", lambda session, **kwargs: shown[0])
    # Rule (contract FEED-2): all four DEMO_REGIONS names, else exit 2.
    with pytest.raises(StartupRefused, match="demo_reset.ps1"):
        demo_worker.find_demo_regions(MadeupSession)
    shown[0] = rows
    assert demo_worker.find_demo_regions(MadeupSession) == {
        name: 10 + i for i, name in enumerate(DEMO_REGION_NAMES)
    }


def test_the_worker_reads_the_seed_from_the_bundle_manifest(tmp_path: Path) -> None:
    """FEED-2: the seed comes from generator_manifest.json; no manifest -> StartupRefused."""
    # Rule (contract FEED-2): the seed from <bundle dir>/generator_manifest.json (absent -> exit 2).
    with pytest.raises(StartupRefused):
        demo_worker.read_seed(tmp_path / "missing")
    folder = tmp_path / "bundle"
    generator.write_bundle(
        folder,
        seed=MADEUP_SEED,
        start_date=date(2026, 9, 1),
        end_date=date(2026, 9, 1),
    )
    assert demo_worker.read_seed(folder) == MADEUP_SEED


def test_the_feed_refuses_a_naive_now() -> None:
    """FEED-3: a naive "now" is a ValueError before any session is opened (CV6-1)."""
    # Rule (contract CV6-1): every datetime crossing a function boundary is aware.
    with pytest.raises(ValueError):
        demo_worker.run_feed_once(
            never_called("the session factory"),
            seed=MADEUP_SEED,
            regions={DEMO_REGION_NAMES[0]: 1},
            now=datetime(2026, 11, 19, 6, 2, 30),
        )


# ---------------------------------------------------------------------
# T-M-31 the feed (db, TST6-3)
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_the_feed_fills_one_day_then_only_the_new_buckets(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-M-31 (FEED-3): empty -> last 288 buckets per region; same time -> 0; +10 min -> 2 each."""
    region_ids = madeup_demo_regions(db_session)
    name_of = {region_id: name for name, region_id in region_ids.items()}
    target = datetime(2026, 11, 19, 5, 55, tzinfo=UTC)  # the bucket before the one of "now"
    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    # Rule (contract FEED-3): the last finished bucket and up to 287 before it.
    inserted = demo_worker.run_feed_once(
        worker_sessions, seed=MADEUP_SEED, regions=region_ids, now=MADEUP_NOW
    )
    assert inserted == 288 * 4
    rows = synthetic_rows(db_session, region_ids)
    assert len(rows) == 288 * 4
    expected_buckets = {target - k * BUCKET for k in range(288)}
    for region_id in region_ids.values():
        times = {row.observed_at for row in rows if row.camera_region_id == region_id}
        assert times == expected_buckets
    for row in rows:
        assert_row_equals_generator(row, name_of[row.camera_region_id])

    # Rule (contract FEED-3): up to date -> 0, repeat-safe.
    again = demo_worker.run_feed_once(
        worker_sessions, seed=MADEUP_SEED, regions=region_ids, now=MADEUP_NOW
    )
    assert again == 0
    assert len(synthetic_rows(db_session, region_ids)) == 288 * 4

    # Rule (contract FEED-3): ten minutes later -> the two new finished buckets per region.
    later = demo_worker.run_feed_once(
        worker_sessions,
        seed=MADEUP_SEED,
        regions=region_ids,
        now=MADEUP_NOW + timedelta(minutes=10),
    )
    assert later == 2 * 4
    rows = synthetic_rows(db_session, region_ids)
    new_rows = [row for row in rows if row.observed_at > target]
    assert sorted({row.observed_at for row in new_rows}) == [
        target + BUCKET,
        target + 2 * BUCKET,
    ]
    assert sorted(name_of[row.camera_region_id] for row in new_rows) == sorted(
        list(DEMO_REGION_NAMES) * 2
    )
    for row in new_rows:
        assert_row_equals_generator(row, name_of[row.camera_region_id])


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_the_feed_catches_up_at_most_one_day(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-M-31 (FEED-3): after a three-day pause only the last 288 buckets are written."""
    region_ids = madeup_demo_regions(db_session)
    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    demo_worker.run_feed_once(worker_sessions, seed=MADEUP_SEED, regions=region_ids, now=MADEUP_NOW)
    # Rule (contract FEED-3): first is never earlier than target - 287 buckets.
    inserted = demo_worker.run_feed_once(
        worker_sessions,
        seed=MADEUP_SEED,
        regions=region_ids,
        now=MADEUP_NOW + timedelta(days=3),
    )
    assert inserted == 288 * 4
    rows = synthetic_rows(db_session, region_ids)
    assert len(rows) == 2 * 288 * 4
    new_target = datetime(2026, 11, 22, 5, 55, tzinfo=UTC)
    new_times = {row.observed_at for row in rows if row.observed_at > MADEUP_NOW}
    assert new_times == {new_target - k * BUCKET for k in range(288)}


# ---------------------------------------------------------------------
# T-M-32 the feed changes only traffic_records (db, TST6-3)
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_a_feed_run_changes_only_traffic_records_and_writes_no_collection_log(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-M-32 (FEED-1): no api_collection_logs row, no wait, no other table touched."""
    region_ids = madeup_demo_regions(db_session)
    before = table_counts(db_session)
    assert len(before) == 19
    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    # Rule (contract FEED-1): the feed writes the generator's traffic_records rows only.
    inserted = demo_worker.run_feed_once(
        worker_sessions, seed=MADEUP_SEED, regions=region_ids, now=MADEUP_NOW
    )
    after = table_counts(db_session)
    changed = {name: after[name] - before[name] for name in before if after[name] != before[name]}
    assert changed == {"traffic_records": inserted}
    assert inserted == 288 * 4
    assert after["api_collection_logs"] == before["api_collection_logs"]
    assert after["wait_observations"] == before["wait_observations"]
