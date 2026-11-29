"""The label pool by hand: copy stored frames into it, and show what it holds.

python -m app.cvtools.label_pool_cmd sample [--from YYYY-MM-DD] [--limit N]
python -m app.cvtools.label_pool_cmd status

Why (contract section 8): retention deletes a frame's file
IMAGE_RETENTION_HOURS after it was fetched. The detection job copies one frame
per camera and hour into the label pool (LABEL_POOL_DIR) before that can
happen; "sample" does the same by hand for every stored frame that still has
its file. The owner runs it once before switching detection on, and again
whenever detection was off for a while.

- POOL-13 sample reads the frame rows in batches of 500 (it never changes a
  row and never commits), checks the slot rule first (a frame outside every
  slot is not even read), reads the file, and offers it to the pool with
  app.ml.label_pool.offer_frame, which never overwrites anything. Nothing is
  written under IMAGE_STORAGE_DIR. Running it twice copies nothing new.
- POOL-14 status needs no database: entries per camera and local date, per
  day/night and weather, the size against LABEL_POOL_MAX_MB, the labels and
  relabels, and the incomplete or inconsistent entries.
"""

import argparse
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any, Final

from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.cvtools import dataset
from app.ml import label_pool
from app.ml.label_pool import PoolConfig
from app.models import Camera
from app.repositories import traffic_images as traffic_images_repo
from app.services import image_storage
from app.services.http_client import SessionFactory, UtcNow, utc_now
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_RUN_FAILED,
    StartupRefused,
    check_label_pool_dir,
    prepare_cv_command,
    report_refusal,
)

logger = get_logger(__name__)

# Frame rows read per transaction (POOL-13).
BATCH_SIZE: Final[int] = 500
COPIED_BY: Final[str] = "label_pool command"
POOL_FULL_WARNING: Final[str] = "the label pool is full (LABEL_POOL_MAX_MB); no frame was copied"


@dataclass(frozen=True, slots=True)
class SampleReport:
    """What sample_frames() did."""

    frames_seen: int
    copied: int
    by_status: dict[str, int]  # PoolCopyStatus -> count
    unreadable: int  # file missing or unreadable at read time


def sample_frames(
    session_factory: SessionFactory,
    config: PoolConfig,
    *,
    storage_root: Path,
    database_name: str,
    captured_from: datetime | None,
    limit: int | None,
    now: UtcNow,
    max_bytes_per_file: int,
) -> SampleReport:
    """Offer every stored frame that still has its file to the label pool (POOL-13).

    limit is the largest number of frame rows looked at (None: all). Rows are
    only read: every transaction ends with a rollback, never a commit.
    """
    seen = 0
    unreadable = 0
    by_status: Counter[str] = Counter()
    warned_full = False
    after_id = 0
    sources: dict[int, str | None] = {}
    while limit is None or seen < limit:
        size = BATCH_SIZE if limit is None else min(BATCH_SIZE, limit - seen)
        with session_factory() as session:
            batch = traffic_images_repo.list_frames_with_file(
                session, after_id=after_id, limit=size, captured_from=captured_from
            )
            if not batch:
                session.rollback()
                break
            for frame in batch:
                after_id = max(after_id, int(frame.id))
                seen += 1
                if label_pool.pool_slot(frame.captured_at, every_hours=config.every_hours) is None:
                    by_status["not_in_slot"] += 1
                    continue
                if frame.camera_id not in sources:
                    camera = session.get(Camera, frame.camera_id)
                    sources[frame.camera_id] = camera.source_camera_id if camera else None
                source_camera_id = sources[frame.camera_id]
                if source_camera_id is None or frame.storage_path is None:
                    unreadable += 1
                    continue
                try:
                    data = image_storage.read_image(
                        storage_root, frame.storage_path, max_bytes=max_bytes_per_file
                    )
                except image_storage.StoragePathError:
                    unreadable += 1  # an unsafe key; caught before ValueError (its parent)
                    continue
                except (FileNotFoundError, ValueError, OSError):
                    unreadable += 1
                    continue
                result = label_pool.offer_frame(
                    session,
                    config,
                    frame=frame,
                    source_camera_id=source_camera_id,
                    data=data,
                    database_name=database_name,
                    copied_by=COPIED_BY,
                    now=now,
                )
                by_status[result.status] += 1
                if result.status == "pool_full" and not warned_full:
                    logger.warning(POOL_FULL_WARNING)
                    warned_full = True
                if result.status == "error":
                    # The weather read runs in a savepoint of offer_frame, so the
                    # transaction is still usable; nothing was written in it, and
                    # a rollback is safe in any case.
                    session.rollback()
            session.rollback()
    report = SampleReport(
        frames_seen=seen,
        copied=int(by_status.get("copied", 0)),
        by_status=dict(sorted(by_status.items())),
        unreadable=unreadable,
    )
    logger.info(
        "label pool sample finished: frames_seen=%d copied=%d unreadable=%d %s",
        report.frames_seen,
        report.copied,
        report.unreadable,
        " ".join(
            f"{key}={value}"
            for key, value in report.by_status.items()
            if key != "copied"  # already printed above
        ),
    )
    return report


def pool_status(root: Path) -> dict[str, Any]:
    """What the pool holds (POOL-14). Reads files only; no database."""
    entries = label_pool.list_entries(root)
    by_camera_date: dict[str, Counter[str]] = defaultdict(Counter)
    by_daylight: Counter[str] = Counter()
    by_weather: Counter[str] = Counter()
    labels: Counter[str] = Counter()
    relabels: Counter[str] = Counter()
    for entry in entries:
        camera = str(entry.sidecar.get("camera", "?"))
        by_camera_date[camera][str(entry.sidecar.get("local_date", "?"))] += 1
        by_daylight[str(entry.sidecar.get("daylight", "unknown"))] += 1
        by_weather[str(entry.sidecar.get("weather", "unknown"))] += 1
        _, first_path, relabel_path = dataset.label_paths(root, entry.name)
        for counter, path in ((labels, first_path), (relabels, relabel_path)):
            try:
                label = dataset.read_label_file(path, name=entry.name)
            except ValueError:
                counter["unreadable"] += 1
                continue
            if label is not None:
                counter[str(label["status"])] += 1
    return {
        "entries": len(entries),
        "by_camera_date": {
            camera: dict(sorted(dates.items())) for camera, dates in sorted(by_camera_date.items())
        },
        "by_daylight": dict(sorted(by_daylight.items())),
        "by_weather": dict(sorted(by_weather.items())),
        "size_bytes": label_pool.pool_size_bytes(root),
        "labels": {
            "in_progress": int(labels.get("in_progress", 0)),
            "done": int(labels.get("done", 0)),
            "unreadable": int(labels.get("unreadable", 0)),
        },
        "relabels": {
            "in_progress": int(relabels.get("in_progress", 0)),
            "done": int(relabels.get("done", 0)),
            "unreadable": int(relabels.get("unreadable", 0)),
        },
        "problems": label_pool.problem_entries(root),
    }


def _date_argument(value: str) -> date:
    """YYYY-MM-DD; argparse reports anything else."""
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a date written as YYYY-MM-DD") from None


def _limit_argument(value: str) -> int:
    """A whole number of at least 1."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a whole number") from None
    if number < 1:
        raise argparse.ArgumentTypeError("expected at least 1")
    return number


def build_parser() -> argparse.ArgumentParser:
    """The command line of python -m app.cvtools.label_pool_cmd."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cvtools.label_pool_cmd",
        description="Copy stored frames into the label pool, or show what the pool holds.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    sample = commands.add_parser("sample", help="offer every stored frame to the pool")
    sample.add_argument(
        "--from",
        dest="from_date",
        type=_date_argument,
        help="only frames captured on or after this Singapore-local date",
    )
    sample.add_argument("--limit", type=_limit_argument, help="look at most at N frame rows")
    commands.add_parser("status", help="show what the pool holds (no database)")
    return parser


def _print_status(status: dict[str, Any], max_bytes: int) -> None:
    """The status report as plain lines."""
    print(f"pool entries: {status['entries']}")
    for camera, dates in status["by_camera_date"].items():
        parts = ", ".join(f"{day}: {count}" for day, count in dates.items())
        print(f"  camera {camera}: {parts}")
    print("  day/night: " + ", ".join(f"{k}={v}" for k, v in status["by_daylight"].items()))
    print("  pool weather: " + ", ".join(f"{k}={v}" for k, v in status["by_weather"].items()))
    print(
        f"size: {status['size_bytes'] / 1_000_000:.1f} MB of {max_bytes / 1_000_000:.0f} MB "
        "(LABEL_POOL_MAX_MB)"
    )
    labels, relabels = status["labels"], status["relabels"]
    print(
        f"labels: done={labels['done']} in_progress={labels['in_progress']} "
        f"unreadable={labels['unreadable']}"
    )
    print(
        f"relabels: done={relabels['done']} in_progress={relabels['in_progress']} "
        f"unreadable={relabels['unreadable']}"
    )
    for kind, names in status["problems"].items():
        print(f"{kind}: {len(names)}" + (" (" + ", ".join(names) + ")" if names else ""))


def main(argv: Sequence[str] | None = None) -> int:
    """Run python -m app.cvtools.label_pool_cmd; return the exit code (CMD-3)."""
    args = dataset.parse_arguments(build_parser(), argv)
    if isinstance(args, int):
        return args
    try:
        if args.command == "status":
            context = prepare_cv_command("label_pool", needs_database=False)
            settings = context.settings
            _print_status(pool_status(settings.label_pool_path), settings.label_pool_max_bytes)
            return EXIT_OK
        context = prepare_cv_command("label_pool", needs_database=True)
        settings = context.settings
        check_label_pool_dir(settings)
        reason = label_pool.check_pool_folder(settings.label_pool_path)
        if reason is not None:
            raise StartupRefused(reason)
        if context.session_factory is None or context.database_name is None:
            raise StartupRefused("the database is needed for sample")
        captured_from = None
        if args.from_date is not None:
            local_midnight = datetime.combine(args.from_date, time(0, 0), label_pool.SINGAPORE)
            captured_from = local_midnight.astimezone(UTC)
        report = sample_frames(
            context.session_factory,
            PoolConfig.from_settings(settings),
            storage_root=settings.image_storage_path,
            database_name=context.database_name,
            captured_from=captured_from,
            limit=args.limit,
            now=utc_now,
            max_bytes_per_file=settings.image_max_bytes,
        )
        statuses = " ".join(
            f"{key}={value}"
            for key, value in report.by_status.items()
            if key != "copied"  # already printed as copied=
        )
        print(
            f"frames_seen={report.frames_seen} copied={report.copied} "
            f"unreadable={report.unreadable} {statuses}".rstrip()
        )
        return EXIT_RUN_FAILED if report.by_status.get("error", 0) else EXIT_OK
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("label pool command failed: %s", describe_exception(exc))
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
