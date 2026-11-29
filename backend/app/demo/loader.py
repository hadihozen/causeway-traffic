"""The loader of the demonstration database (contract section 11.3).

It reads a bundle written by app.demo.generator and stores it in
causeway_traffic_demo, in ONE transaction:

  (a) the four placeholder regions, confirmed and active (camera_regions);
  (b) the synthetic traffic rows (traffic_records, data_source 'synthetic',
      no image and no detector version);
  (c) the synthetic waiting times (wait_observations, source 'synthetic');
      the old synthetic waits are deleted first.

It writes exactly these three tables (LOAD-4). A second load of the same
bundle inserts no region and no traffic row (the inserts skip what exists)
and replaces the waits with the same number (LOAD-5).

The command:
    python -m app.demo.loader [--bundle-dir DIR]
runs only in demonstration mode (DEMO_MODE=true). The reset script calls
run_load() directly. Every repository function used here checks the
connected database itself before it stamps a synthetic marker.
"""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import DEMO_DATABASE_NAME, PROJECT_ROOT, Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.database import guard
from app.demo import generator
from app.demo.generator import Bundle
from app.demo.regions import lane_axis_as_lists, polygon_as_lists
from app.ml import ground_truth
from app.repositories import camera_regions as camera_regions_repo
from app.repositories import cameras as cameras_repo
from app.repositories import locations as locations_repo
from app.repositories import traffic_records as traffic_records_repo
from app.repositories import wait_observations as wait_repo
from app.repositories.traffic_records import SyntheticRecordValues
from app.repositories.wait_observations import SyntheticWait
from app.services.http_client import SessionFactory
from app.workers.ml_startup import prepare_ml_command
from app.workers.startup import EXIT_ERROR, EXIT_OK, StartupRefused, report_refusal

# A fixed name, not __name__: run with "python -m" the module is "__main__",
# whose lines would not reach the handler of the logger "app".
logger = get_logger("app.demo.loader")


@dataclass(frozen=True, slots=True)
class LoadResult:
    """What one load stored."""

    regions: int  # placeholder regions present after the load (4)
    records_offered: int
    records_inserted: int  # 0 on a second load of the same bundle
    waits_deleted: int
    waits_inserted: int


def _location_ids(session: Session, codes: Sequence[str]) -> dict[str, int]:
    """locations.id of each checkpoint code; ValueError when one is missing (no seed)."""
    ids: dict[str, int] = {}
    for code in sorted(set(codes)):
        location = locations_repo.get_location_by_code(session, code)
        if location is None:
            raise ValueError(f"the checkpoint {code} is missing; load database/seed.sql first")
        ids[code] = int(location.id)
    return ids


def _camera_ids(session: Session, source_ids: Sequence[str]) -> dict[str, int]:
    """cameras.id of each LTA camera number; ValueError when one is missing (no seed)."""
    known = {
        camera.source_camera_id: int(camera.id)
        for camera in cameras_repo.list_active_cameras(session)
    }
    ids: dict[str, int] = {}
    for source_id in sorted(set(source_ids)):
        if source_id not in known:
            raise ValueError(f"the camera {source_id} is missing; load database/seed.sql first")
        ids[source_id] = known[source_id]
    return ids


def load_bundle(session: Session, bundle: Bundle) -> LoadResult:
    """Store the regions, the records and the waits of a bundle (LOAD-3). No commit.

    No mode check here (run_load does it); the repository functions refuse
    any database but the demonstration and the test database themselves.
    """
    location_ids = _location_ids(session, [region.location_code for region in bundle.regions])
    camera_ids = _camera_ids(session, [region.camera_source_id for region in bundle.regions])

    # (a) The four placeholder regions.
    region_rows: dict[str, tuple[int, int, str]] = {}
    for region in bundle.regions:
        location_id = location_ids[region.location_code]
        region_id = camera_regions_repo.insert_confirmed_region_if_absent(
            session,
            camera_id=camera_ids[region.camera_source_id],
            name=region.name,
            location_id=location_id,
            direction=region.direction,
            polygon=polygon_as_lists(region),
            lane_axis=lane_axis_as_lists(region),
        )
        region_rows[region.name] = (region_id, location_id, region.direction)

    # (b) The synthetic traffic rows; existing ones are skipped.
    values: list[SyntheticRecordValues] = []
    for record in bundle.records:
        if record.region_name not in region_rows:
            raise ValueError("a record names a region that is not in the bundle")
        region_id, location_id, direction = region_rows[record.region_name]
        values.append(
            SyntheticRecordValues(
                camera_region_id=region_id,
                location_id=location_id,
                direction=direction,
                observed_at=record.observed_at,
                car_count=record.car_count,
                motorcycle_count=record.motorcycle_count,
                bus_count=record.bus_count,
                heavy_vehicle_count=record.heavy_vehicle_count,
                vehicle_density=record.vehicle_density,
                median_spacing=record.median_spacing,
                is_saturated=record.is_saturated,
                mean_detection_confidence=record.mean_detection_confidence,
            )
        )
    records_inserted = traffic_records_repo.insert_synthetic_records(session, values)

    # (c) The synthetic waits replace the old ones.
    wait_location_ids = _location_ids(session, [wait.location_code for wait in bundle.waits])
    waits = [
        SyntheticWait(
            location_id=wait_location_ids[wait.location_code],
            direction=wait.direction,
            travel_mode=wait.travel_mode,
            observed_at=wait.observed_at,
            wait_minutes=wait.wait_minutes,
        )
        for wait in bundle.waits
    ]
    waits_deleted, waits_inserted = wait_repo.replace_synthetic_waits(session, waits)

    return LoadResult(
        regions=len(region_rows),
        records_offered=len(values),
        records_inserted=records_inserted,
        waits_deleted=waits_deleted,
        waits_inserted=waits_inserted,
    )


def run_load(
    session_factory: SessionFactory, settings: Settings, *, bundle_dir: Path, today: date
) -> LoadResult:
    """Check the mode and the database, read the bundle, load it, commit once (LOAD-2).

    StartupRefused (nothing written) when the process is not in demonstration
    mode, when the connected database is not causeway_traffic_demo, when the
    bundle cannot be read or when its last day has not ended yet (today is
    the Singapore date).
    """
    if settings.database_mode != "demo":
        raise StartupRefused(
            "the loader writes only the demonstration database; it runs only with DEMO_MODE=true"
        )
    with session_factory() as session:
        try:
            database_name = guard.assert_database_matches_mode(session.connection(), settings)
        except guard.DatabaseModeError as error:
            raise StartupRefused(str(error)) from None
        if database_name != DEMO_DATABASE_NAME:
            raise StartupRefused(f"the loader writes only the database {DEMO_DATABASE_NAME}")

        try:
            bundle = generator.read_bundle(bundle_dir)
        except FileNotFoundError:
            raise StartupRefused(
                "the generated bundle was not found; run python -m app.demo.generator first"
            ) from None
        except (OSError, ValueError) as error:
            reason = type(error).__name__ if isinstance(error, OSError) else str(error)
            raise StartupRefused(f"the generated bundle cannot be used: {reason}") from None
        if bundle.end_date >= today:
            raise StartupRefused("the last generated day must have ended")

        result = load_bundle(session, bundle)
        session.commit()
    logger.info(
        "demonstration load: %d regions, %d of %d records inserted, waits %d deleted %d inserted",
        result.regions,
        result.records_inserted,
        result.records_offered,
        result.waits_deleted,
        result.waits_inserted,
    )
    return result


def build_parser() -> argparse.ArgumentParser:
    """The command-line options of the loader."""
    parser = argparse.ArgumentParser(
        prog="python -m app.demo.loader",
        description="Load the generated demonstration bundle into causeway_traffic_demo.",
    )
    parser.add_argument(
        "--bundle-dir",
        type=Path,
        default=generator.GENERATED_DIR,
        help="folder of the bundle; default ml/data/synthetic/generated",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Load the bundle; returns the exit code (0 done, 1 error, 2 refused, 3 no database)."""
    args = build_parser().parse_args(argv)
    try:
        context = prepare_ml_command("demo_load", needs_database=True)
        if context.session_factory is None:
            raise StartupRefused("the loader needs the database")
        result = run_load(
            context.session_factory,
            context.settings,
            bundle_dir=(PROJECT_ROOT / args.bundle_dir).resolve(),
            today=ground_truth.singapore_date(datetime.now(UTC)),
        )
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        logger.warning("interrupted; nothing was committed")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("the demonstration load failed: %s", describe_exception(exc))
        print(f"the demonstration load failed: {describe_exception(exc)}; nothing was committed")
        return EXIT_ERROR

    print("Demonstration data loaded into causeway_traffic_demo (synthetic, not real traffic)")
    print(f"  camera_regions:    {result.regions} placeholder regions present")
    print(f"  traffic_records:   {result.records_inserted} of {result.records_offered} inserted")
    print(f"  wait_observations: {result.waits_deleted} deleted, {result.waits_inserted} inserted")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
