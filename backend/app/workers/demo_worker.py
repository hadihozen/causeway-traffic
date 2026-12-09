"""The demonstration worker: the feed of synthetic traffic rows, then the forecast cycle (Phase 7).

    python -m app.workers.demo_worker [--once] [--bundle-dir DIR]

It runs ONLY in demonstration mode (DEMO_MODE=true), started by the launcher
(scripts\\demo_launch.ps1), and writes ONLY into causeway_traffic_demo. Its
first job is the feed: after each finished 5-minute bucket it writes the
generator's traffic_records rows of that bucket for the four placeholder
regions, marked data_source = 'synthetic'. No camera frame, detector,
back-fill, retention, weather or holiday job runs here and no collection log
row is written.

After each feed run that worked, the wait feed runs (run_wait_feed_once,
docs/ui_simplify_proposal.md section 4): it adds the invented waiting times
of app.demo.wait_feed for every finished 30-minute slot, for the four
checkpoints, both directions, car and motorcycle, marked source = 'synthetic'
with the note 'generated:demo_feed_v1'. These values are invented for the
demonstration and are not measurements; the Malaysian-side rows are invented
from Singapore-side synthetic traffic and are not a model of the Malaysian
side. Each series continues after its own newest stored synthetic wait, so a
feed row never lies on top of a loaded bundle row of that series. A series
never starts earlier than 28 days before the day after the last day of the
generated bundle, and a series without a stored row (the Malaysian side after
a demonstration reset) starts there, so the 28-day window of the analytics is
filled for all four checkpoints. At most 336 slots (7 days) per series are
written in one run; a longer gap is filled over several runs, oldest first
(the 28 days take five runs, so the newest days come last). A wait feed that
fails is logged and changes nothing else: the forecast still runs.

After each feed run that worked, the normal forecast cycle runs (Phase 7,
app/workers/forecast_job.py, ml_plan 14) for the bucket the feed has just
written, with the serving forecaster of the demonstration database (its
artifacts live under DEMO_MODEL_DIR). It is not switched by FORECAST_ENABLED.
Every forecast row here is synthetic and UNAVAILABLE: a synthetic model is
never a result. Without a serving forecaster the cycle writes nothing.

The values of a bucket come from app.demo.generator.generate_bucket with the
seed of the generated bundle, so a bucket always gets the same values. The
feed catches up at most one day (288 buckets) after a pause; older missing
buckets stay missing. The inserts skip rows that exist, so a repeated run
writes nothing twice.

Start (FEED-2): settings, logging, the mode, the database-mode guard, the
worker's own process lock (an advisory lock on 40_060_001, so two
demonstration workers cannot run on one database), the four regions, the seed
and the last day of the generated bundle.
Stop: Ctrl+C, Ctrl+Break or SIGTERM ends the loop after the current run
(exit 0); a second signal interrupts at once (exit 1).

Exit codes: 0 stopped cleanly or --once done, 1 error, 2 refused at start,
3 the database did not answer at start, 4 the lock connection died.
"""

import argparse
import signal
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy import Engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.core.errors import describe_exception
from app.core.logging import configure_logging, get_logger
from app.database.session import get_engine
from app.demo import generator, wait_feed
from app.demo.regions import DEMO_REGION_NAMES, region_by_name
from app.ml import dataset_rules
from app.repositories import camera_regions as camera_regions_repo
from app.repositories import synthetic_wait_feed as synthetic_wait_feed_repo
from app.repositories import traffic_records as traffic_records_repo
from app.repositories.synthetic_wait_feed import FeedWait
from app.repositories.traffic_records import SyntheticRecordValues
from app.services.http_client import SessionFactory
from app.workers.forecast_job import ForecastRuntime, forecast_job, prepare_forecast
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_RUN_FAILED,
    StartupRefused,
    build_session_factory,
    report_refusal,
    run_database_guard,
)

# A fixed name, not __name__: run with "python -m" the module is "__main__",
# whose lines would not reach the handler of the logger "app".
logger = get_logger("app.workers.demo_worker")

DEMO_WORKER_LOCK_KEY: Final[int] = 40_060_001
FEED_MAX_BUCKETS: Final[int] = 288  # catch-up limit: one day
# (P) the wait feed writes at most this many 30-minute slots (7 days) per
# series in one run; a longer gap is filled over several runs.
WAIT_FEED_MAX_SLOTS: Final[int] = 336
FEED_WAKE_DELAY_SECONDS: Final[int] = 5  # wake 5 s after each bucket boundary
# The main thread waits in steps of this length, so a stop signal is seen soon.
STOP_POLL_SECONDS: Final[float] = 1.0
_STOP_SIGNAL_NAMES: Final[tuple[str, ...]] = ("SIGINT", "SIGBREAK", "SIGTERM")
_BUCKET: Final[timedelta] = timedelta(seconds=dataset_rules.BUCKET_SECONDS)


# ---------------------------------------------------------------------
# The feed (FEED-3)
# ---------------------------------------------------------------------
def run_feed_once(
    session_factory: SessionFactory,
    *,
    seed: int,
    regions: Mapping[str, int],
    now: datetime,
    max_buckets: int = FEED_MAX_BUCKETS,
) -> int:
    """Write the generated rows of every finished bucket not stored yet; return rows inserted.

    regions maps a placeholder region name to its camera_regions id. The last
    finished bucket is the one before the bucket of now. One commit.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry a time zone (use UTC)")
    if max_buckets < 1:
        raise ValueError("max_buckets must be at least 1")
    demo_regions = {name: region_by_name(name) for name in regions}

    target = dataset_rules.bucket_start(now) - _BUCKET
    earliest = target - (max_buckets - 1) * _BUCKET
    with session_factory() as session:
        region_ids = sorted(int(region_id) for region_id in regions.values())
        stored = {
            int(row.id): row
            for row in camera_regions_repo.list_regions(
                session, active_only=True, confirmed_only=True
            )
            if int(row.id) in region_ids
        }
        if len(stored) != len(region_ids):
            raise ValueError("a demonstration region is missing or not confirmed and active")

        last = traffic_records_repo.latest_synthetic_observed_at(session, region_ids=region_ids)
        first = earliest if last is None else max(last + _BUCKET, earliest)
        rows: list[SyntheticRecordValues] = []
        bucket = first
        while bucket <= target:
            for name in sorted(regions, key=lambda key: demo_regions[key].index):
                region_row = stored[int(regions[name])]
                record = generator.generate_bucket(seed, demo_regions[name], bucket)
                rows.append(
                    SyntheticRecordValues(
                        camera_region_id=int(region_row.id),
                        location_id=int(region_row.location_id),
                        direction=str(region_row.direction),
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
            bucket += _BUCKET

        inserted = traffic_records_repo.insert_synthetic_records(session, rows)
        session.commit()
    return inserted


# ---------------------------------------------------------------------
# The wait feed (docs/ui_simplify_proposal.md, section 4.2)
# ---------------------------------------------------------------------
def run_wait_feed_once(
    session_factory: SessionFactory,
    *,
    seed: int,
    bundle_end_date: date,
    now: datetime,
    max_slots: int = WAIT_FEED_MAX_SLOTS,
) -> int:
    """Write the invented waits of every finished slot not stored yet; return rows inserted.

    The rows are invented for the demonstration (app.demo.wait_feed), never
    measurements. bundle_end_date is the last day of the generated bundle.
    The start rule is per series (wait_feed.earliest_start, review fix R9):
    each of the 16 series starts after the slot of its OWN newest stored
    synthetic wait (one read; loaded bundle rows count too), but never
    earlier than 28 days before 00:00 Singapore time of the day after
    bundle_end_date; a series without a stored row starts at that earliest
    moment. So no feed row lies on top of a loaded row of its series, and a
    series the bundle does not hold is filled for the 28-day window of the
    analytics. Every series stops at the last slot that ended at or before
    now, so no row is in the future. At most max_slots slots per series; a
    longer gap is filled over several runs, oldest first. One transaction,
    one commit. A repeated run writes nothing twice: the next run starts
    each series after the slot of its newest row, and a slot that gave no
    row gives no row again when it is made again.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry a time zone (use UTC)")
    if max_slots < 1:
        raise ValueError("max_slots must be at least 1")
    earliest = wait_feed.earliest_start(bundle_end_date)

    with session_factory() as session:
        newest = synthetic_wait_feed_repo.newest_synthetic_observed_at(session)
        rows: list[FeedWait] = []
        bucket_totals: dict[tuple[int, datetime], int] = {}
        for series in wait_feed.WAIT_SERIES:
            slots = wait_feed.slots_to_write(
                newest=newest.get(series.key), earliest=earliest, now=now, max_slots=max_slots
            )
            for slot in slots:
                for wait in wait_feed.generate_slot(
                    seed, series, slot, bucket_totals=bucket_totals
                ):
                    rows.append(
                        FeedWait(
                            location_code=wait.location_code,
                            direction=wait.direction,
                            travel_mode=wait.travel_mode,
                            observed_at=wait.observed_at,
                            wait_minutes=wait.wait_minutes,
                        )
                    )

        inserted = synthetic_wait_feed_repo.insert_feed_waits(session, rows)
        session.commit()
    return inserted


# ---------------------------------------------------------------------
# Start-up helpers (FEED-2)
# ---------------------------------------------------------------------
def _load_settings() -> Settings:
    """get_settings(); a ValidationError becomes StartupRefused naming the fields only."""
    try:
        return get_settings()
    except ValidationError as error:
        names = sorted(
            {".".join(str(part) for part in item["loc"]) or "settings" for item in error.errors()}
        )
        raise StartupRefused("the settings are not valid: " + ", ".join(names)) from None


def _close_quietly(connection: Any) -> None:
    """Close a connection and ignore every error: it may already be dead."""
    try:
        connection.close()
    except Exception:
        pass


def acquire_demo_lock(engine: Engine) -> Connection:
    """Take the demonstration worker's advisory lock on a detached connection.

    StartupRefused when another demonstration worker holds it. The connection
    is detached from the pool, so closing it really ends the session and
    frees the lock (the startup.acquire_process_lock pattern).
    """
    connection = engine.connect()
    try:
        connection.detach()
        held = bool(
            connection.execute(
                text("SELECT pg_try_advisory_lock(:key)"), {"key": DEMO_WORKER_LOCK_KEY}
            ).scalar_one()
        )
        connection.commit()
    except BaseException:
        _close_quietly(connection)
        raise
    if not held:
        connection.close()
        raise StartupRefused("another demonstration worker is running")
    return connection


def lock_is_alive(connection: Connection) -> bool:
    """True when the lock connection still answers 'SELECT 1'. Never raises."""
    try:
        connection.execute(text("SELECT 1"))
        connection.commit()
    except Exception:
        return False
    return True


def find_demo_regions(session_factory: SessionFactory) -> dict[str, int]:
    """The ids of the four placeholder regions; StartupRefused unless all four exist."""
    with session_factory() as session:
        rows = camera_regions_repo.list_regions(session, active_only=True, confirmed_only=True)
        # Plain values first: the rollback expires the loaded rows, and reading
        # them after the session closed would fail (DetachedInstanceError).
        found = {str(row.name): int(row.id) for row in rows if row.name in DEMO_REGION_NAMES}
        session.rollback()
    if len(found) != len(DEMO_REGION_NAMES):
        raise StartupRefused(
            "the four demonstration regions are missing; run scripts\\demo_reset.ps1 first"
        )
    return found


def read_seed(bundle_dir: Path) -> int:
    """The seed of the generated bundle; StartupRefused when there is no usable manifest."""
    try:
        manifest = generator.read_manifest(bundle_dir)
    except FileNotFoundError:
        raise StartupRefused(
            "the generator manifest was not found; run scripts\\demo_reset.ps1 first"
        ) from None
    except (OSError, ValueError) as error:
        reason = type(error).__name__ if isinstance(error, OSError) else str(error)
        raise StartupRefused(f"the generator manifest cannot be used: {reason}") from None
    return int(manifest["seed"])


def read_bundle_end(bundle_dir: Path) -> date:
    """The last day (end_date) of the generated bundle; StartupRefused without a usable one.

    The start rule of the wait feed is counted from the day after it
    (run_wait_feed_once).
    """
    try:
        manifest = generator.read_manifest(bundle_dir)
    except FileNotFoundError:
        raise StartupRefused(
            "the generator manifest was not found; run scripts\\demo_reset.ps1 first"
        ) from None
    except (OSError, ValueError) as error:
        reason = type(error).__name__ if isinstance(error, OSError) else str(error)
        raise StartupRefused(f"the generator manifest cannot be used: {reason}") from None
    end_date = manifest.get("end_date")
    if not isinstance(end_date, str):
        raise StartupRefused("the generator manifest cannot be used: end_date must be a date")
    try:
        return date.fromisoformat(end_date)
    except ValueError:
        raise StartupRefused(
            "the generator manifest cannot be used: end_date must be a date"
        ) from None


def _make_stop_handler(stop: threading.Event) -> Callable[[int, object], None]:
    """First signal: set the stop event. A further signal: interrupt at once."""
    received = 0

    def handle_stop_signal(signum: int, frame: object) -> None:
        nonlocal received
        received += 1
        if received == 1:
            logger.info("stop signal received: stopping after the current run")
            stop.set()
            return
        raise KeyboardInterrupt

    return handle_stop_signal


def _install_signal_handlers(stop: threading.Event) -> dict[int, Any]:
    """Set the stop handler for Ctrl+C, Ctrl+Break and SIGTERM; return the old handlers."""
    handler = _make_stop_handler(stop)
    previous: dict[int, Any] = {}
    for name in _STOP_SIGNAL_NAMES:
        signum = getattr(signal, name, None)
        if signum is None:
            continue  # this signal does not exist on this operating system
        previous[signum] = signal.signal(signum, handler)
    return previous


def _restore_signal_handlers(previous: Mapping[int, Any]) -> None:
    """Put back the handlers that were in place before."""
    for signum, handler in previous.items():
        if handler is None:
            continue
        try:
            signal.signal(signum, handler)
        except (ValueError, TypeError, OSError):
            pass


def next_wake_time(now: datetime) -> datetime:
    """The next bucket boundary after now, plus FEED_WAKE_DELAY_SECONDS."""
    return dataset_rules.bucket_start(now) + _BUCKET + timedelta(seconds=FEED_WAKE_DELAY_SECONDS)


def _run_logged(
    session_factory: SessionFactory,
    *,
    seed: int,
    regions: Mapping[str, int],
    bundle_end_date: date,
    forecast: ForecastRuntime | None = None,
) -> bool:
    """One feed run with the real clock, then the wait feed, then the forecast cycle.

    True when the traffic feed worked. The clock is read once. A failed
    traffic feed ends the run (no wait feed, no forecast). A failed wait feed
    is only logged: it does not change the return value and never skips the
    forecast. The forecast uses the bucket the feed has just written as its
    anchor; forecast_job reads its own clock and never raises. Never raises
    an Exception.
    """
    now = datetime.now(UTC)
    try:
        inserted = run_feed_once(session_factory, seed=seed, regions=regions, now=now)
    except Exception as exc:
        logger.error("feed run failed: %s", describe_exception(exc))
        return False
    logger.info("feed run: %d synthetic traffic row(s) inserted", inserted)
    # Its own try/except: the forecast must not stop because the wait feed failed.
    try:
        waits = run_wait_feed_once(
            session_factory, seed=seed, bundle_end_date=bundle_end_date, now=now
        )
    except Exception as exc:
        logger.error("wait feed run failed: %s", describe_exception(exc))
    else:
        logger.info("wait feed run: %d synthetic wait(s) inserted", waits)
    if forecast is not None:
        forecast_job(forecast, anchor=dataset_rules.bucket_start(now) - _BUCKET)
    return True


def _wait_until(stop: threading.Event, wake_at: datetime) -> None:
    """Wait in short steps until wake_at or until the stop event is set."""
    while not stop.is_set():
        remaining = (wake_at - datetime.now(UTC)).total_seconds()
        if remaining <= 0:
            return
        stop.wait(min(remaining, STOP_POLL_SECONDS))


def build_parser() -> argparse.ArgumentParser:
    """The command-line options of the demonstration worker."""
    parser = argparse.ArgumentParser(
        prog="python -m app.workers.demo_worker",
        description=(
            "Feed synthetic traffic rows and invented waiting times into causeway_traffic_demo "
            "(DEMO_MODE=true only)."
        ),
    )
    parser.add_argument("--once", action="store_true", help="one feed run, then exit")
    parser.add_argument(
        "--bundle-dir",
        type=Path,
        default=generator.GENERATED_DIR,
        help="folder of the generated bundle; default ml/data/synthetic/generated",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point of the demonstration worker; returns the exit code."""
    args = build_parser().parse_args(argv)
    lock_connection: Connection | None = None
    try:
        settings = _load_settings()
        configure_logging(settings)
        logger.info(
            "demo_worker starting: app_env=%s database_mode=%s",
            settings.app_env,
            settings.database_mode,
        )
        if settings.database_mode != "demo":
            raise StartupRefused(
                "the demonstration worker runs only with DEMO_MODE=true; start it with "
                "scripts\\demo_launch.ps1"
            )
        engine = get_engine()
        database_name = run_database_guard(engine, settings)
        lock_connection = acquire_demo_lock(engine)
        session_factory = build_session_factory(engine)
        regions = find_demo_regions(session_factory)
        bundle_dir = (PROJECT_ROOT / args.bundle_dir).resolve()
        seed = read_seed(bundle_dir)
        bundle_end_date = read_bundle_end(bundle_dir)
        # The forecast step (DEMO7-1): not gated by FORECAST_ENABLED (ml_plan 14).
        forecast = prepare_forecast(
            settings,
            session_factory,
            database_name=database_name,
            model_root=settings.demo_model_path,
            force=True,
            torch_threads=settings.forecast_threads,
        )
    except StartupRefused as refusal:
        if lock_connection is not None:
            _close_quietly(lock_connection)
        return report_refusal(refusal)
    except KeyboardInterrupt:
        if lock_connection is not None:
            _close_quietly(lock_connection)
        return EXIT_ERROR
    except SQLAlchemyError as exc:
        if lock_connection is not None:
            _close_quietly(lock_connection)
        logger.error("demo_worker could not start: %s", describe_exception(exc))
        return EXIT_ERROR

    try:
        if args.once:
            worked = _run_logged(
                session_factory,
                seed=seed,
                regions=regions,
                bundle_end_date=bundle_end_date,
                forecast=forecast,
            )
            return EXIT_OK if worked else EXIT_ERROR

        stop = threading.Event()
        previous = _install_signal_handlers(stop)
        try:
            _run_logged(
                session_factory,
                seed=seed,
                regions=regions,
                bundle_end_date=bundle_end_date,
                forecast=forecast,
            )
            while not stop.is_set():
                _wait_until(stop, next_wake_time(datetime.now(UTC)))
                if stop.is_set():
                    break
                if not lock_is_alive(lock_connection):
                    logger.error("the lock connection was lost; stopping")
                    return EXIT_RUN_FAILED
                _run_logged(
                    session_factory,
                    seed=seed,
                    regions=regions,
                    bundle_end_date=bundle_end_date,
                    forecast=forecast,
                )
        finally:
            _restore_signal_handlers(previous)
        logger.info("demo_worker stopped cleanly")
        return EXIT_OK
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    finally:
        _close_quietly(lock_connection)


if __name__ == "__main__":
    raise SystemExit(main())
