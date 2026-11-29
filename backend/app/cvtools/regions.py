"""The region commands: load the region file, confirm, deactivate, list, draw overlays.

python -m app.cvtools.regions load [--file PATH] [--dry-run]
python -m app.cvtools.regions confirm --camera C --name N --checked-frames NAME [NAME ...]
       [--by TEXT] [--note TEXT] [--log PATH] [--file PATH]
python -m app.cvtools.regions deactivate --camera C --name N --reason TEXT [--by TEXT]
       [--no-replacement] [--log PATH]
python -m app.cvtools.regions list
python -m app.cvtools.regions overlay --camera C [--source file|db] [--frames PATH ...]
       [--pool N] [--latest N] [--out DIR] [--file PATH]

A camera region is a polygon around one carriageway in a camera's picture
(contract section 9). The rules:

- REG-5 load is all or nothing: one transaction for the whole file. An entry
  that is not proposed is skipped. A region is never edited in place: an
  entry whose name is active with other geometry is refused; a corrected
  region gets a NEW name and "replaces": the old name. A name is never used
  twice for one camera (REG-7), so "<camera>/<name>" is a stable key in every
  database. Every inserted row is UNCONFIRMED.
- REG-6 two active regions of one camera never share a pixel at 1920 x 1080.
- REG-8 confirm is for the OWNER only, at an interactive console, after
  looking at named pool frames with the overlay. It sets is_confirmed and
  writes one line in the region log ml/computer_vision/regions/region_log.jsonl
  (who, when, which frames), because the table has no column for that.
- REG-11 deactivate switches a region off. The LAST active region of a camera
  is switched off only with --no-replacement: that camera's waiting frames
  older than IMAGE_RETENTION_HOURS would then be expired by the detection job.
- REG-14 overlay draws the regions on frames as PNG files in a Git-ignored
  folder, so the owner can inspect them.

Agents run load, confirm and deactivate only against the test database,
inside tests (REG-13). A relative path starts at the project root.
"""

import argparse
import io
import json
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Any, Final, Literal

from PIL import Image
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT, Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.cvtools import dataset, drawing
from app.ml import features, label_pool
from app.ml import regions as region_models
from app.ml.label_pool import PoolEntry
from app.ml.regions import FeatureRegion, RegionFile, RegionSpec
from app.models import Camera, CameraRegion
from app.repositories import camera_regions as camera_regions_repo
from app.repositories import cameras as cameras_repo
from app.repositories import locations as locations_repo
from app.repositories import traffic_images as traffic_images_repo
from app.services.http_client import SessionFactory, UtcNow, utc_now
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_REFUSED,
    EXIT_RUN_FAILED,
    StartupRefused,
    check_output_folder,
    prepare_cv_command,
    report_refusal,
)

logger = get_logger(__name__)

REGION_FILE_DEFAULT: Final[str] = "ml/computer_vision/regions/regions.json"
REGION_LOG_DEFAULT: Final[str] = "ml/computer_vision/regions/region_log.jsonl"
OVERLAY_DIR_DEFAULT: Final[str] = "ml/data/interim/region_overlays"
# The frame size at which overlaps are checked (REG-6, FEAT-12).
OVERLAP_WIDTH: Final[int] = 1920
OVERLAP_HEIGHT: Final[int] = 1080
# --by: initials or a short name; "owner" by default (REG-8).
BY_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9 ._-]{1,40}")
# --note and --reason: one line of plain text that goes into a log in Git.
NOTE_PATTERN: Final[re.Pattern[str]] = re.compile(r"[ -~]{0,300}")
REASON_PATTERN: Final[re.Pattern[str]] = re.compile(r"[ -~]{1,300}")
# A frame file stem that may become part of an overlay file name (REG-14).
FRAME_STEM_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9_-]{1,100}")
DEFAULT_OVERLAY_POOL_FRAMES: Final[int] = 2
MAX_OVERLAY_FRAMES: Final[int] = 100
ROADMAP_WEATHER_SENTENCE: Final[str] = (
    "the roadmap asks for clear-weather frames; the region sheet also asks for night, rain "
    "and a second day"
)


@dataclass(frozen=True, slots=True)
class LoadReport:
    """What load_regions() did (or, with dry_run or a refusal, would have done)."""

    inserted: list[str]  # region keys
    replaced: list[tuple[str, str]]  # (old key, new key)
    unchanged: list[str]
    skipped: list[tuple[str, str]]  # (key, reason): not proposed, no checkpoint
    refused: list[tuple[str, str]]  # (key, reason); non-empty means NOTHING was written
    cameras_without_region: list[tuple[str, int]]
    # (source camera id, count_expirable_frames) for every active camera that has NO
    # active region after this load (REG-5); [] when no region at all is active afterwards


@dataclass(frozen=True, slots=True)
class DeactivateReport:
    """What deactivate_region() did."""

    outcome: Literal["deactivated", "not_active", "last_region_refused"]
    expirable_frames: int  # pending frames of the camera older than IMAGE_RETENTION_HOURS


class RegionLogError(Exception):
    """The database change was committed, but the region log line could not be written."""


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def _cameras_by_source_id(session: Session) -> dict[str, Camera]:
    """The active cameras by their source camera id."""
    return {camera.source_camera_id: camera for camera in cameras_repo.list_active_cameras(session)}


def _round_trip(points: Sequence[Sequence[float]]) -> list[list[float]]:
    """Points as they come back from the JSONB column (a JSON round trip)."""
    return json.loads(json.dumps([[float(x), float(y)] for x, y in points]))


def _same_geometry(row: CameraRegion, spec: RegionSpec, location_id: int) -> bool:
    """True when the stored row equals the file entry (REG-5 'unchanged')."""
    geometry = spec.geometry()
    return (
        row.location_id == location_id
        and row.direction == spec.direction
        and _round_trip(row.polygon) == _round_trip(geometry.polygon_json())
        and _round_trip(row.lane_axis) == _round_trip(geometry.lane_axis_json())
    )


def _log_line(
    *,
    at: str,
    action: Literal["confirmed", "deactivated"],
    key: str,
    by: str,
    note: str,
    database_name: str,
    checked_frames: Sequence[PoolEntry],
) -> dict[str, Any]:
    """One line of the region log (REG-10)."""
    summary: dict[str, int] | None = None
    if action == "confirmed":
        summary = checked_summary(checked_frames)
    return {
        "at": at,
        "action": action,
        "key": key,
        "by": by,
        "note": note,
        "database": database_name,
        "checked_frames": [entry.name for entry in checked_frames],
        "checked_summary": summary,
    }


def checked_summary(entries: Sequence[PoolEntry]) -> dict[str, int]:
    """{"frames", "days", "night", "rain"} of the pool entries a person looked at."""
    days = {str(entry.sidecar.get("local_date")) for entry in entries}
    return {
        "frames": len(entries),
        "days": len(days),
        "night": sum(1 for entry in entries if entry.sidecar.get("daylight") == "night"),
        "rain": sum(1 for entry in entries if entry.sidecar.get("weather") == "rain"),
    }


def append_log_line(log_path: Path, line: dict[str, Any]) -> None:
    """Append one JSON line to the region log and flush it to disk (append-only)."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(line, ensure_ascii=True, separators=(", ", ": ")) + "\n"
    with log_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


# ---------------------------------------------------------------------
# load (REG-5, REG-6, REG-7)
# ---------------------------------------------------------------------
@dataclass(slots=True)
class _Plan:
    """What load_regions() will write for one entry."""

    spec: RegionSpec
    camera: Camera
    location_id: int
    replaces: CameraRegion | None


def load_regions(
    session_factory: SessionFactory,
    region_file: RegionFile,
    *,
    retention_hours: int,
    dry_run: bool = False,
) -> LoadReport:
    """Load the proposed entries of a region file as UNCONFIRMED regions, all or nothing."""
    inserted: list[str] = []
    replaced: list[tuple[str, str]] = []
    unchanged: list[str] = []
    skipped: list[tuple[str, str]] = []
    refused: list[tuple[str, str]] = []
    with session_factory() as session:
        cameras = _cameras_by_source_id(session)
        plans: list[_Plan] = []
        replaced_ids: set[int] = set()
        proposed_names = {
            (spec.camera, spec.name)
            for spec in region_file.regions
            if spec.proposed_for_insertion and spec.checkpoint is not None
        }
        for spec in region_file.regions:
            key = spec.key()
            if not spec.proposed_for_insertion or spec.checkpoint is None:
                skipped.append((key, "not proposed for insertion, or no checkpoint"))
                continue
            camera = cameras.get(spec.camera)
            if camera is None:
                refused.append((key, "the camera is not an active camera of this database"))
                continue
            if spec.checkpoint not in region_models.REGION_CHECKPOINTS:
                refused.append((key, "a region may be loaded only for WOODLANDS or TUAS"))
                continue
            location = locations_repo.get_location_by_code(session, spec.checkpoint)
            if location is None:
                refused.append((key, "the checkpoint is not in the locations table"))
                continue
            active = camera_regions_repo.get_active_region(
                session, camera_id=camera.id, name=spec.name
            )
            if active is not None:
                if _same_geometry(active, spec, location.id):
                    unchanged.append(key)
                else:
                    refused.append(
                        (
                            key,
                            "a region is never edited in place: give the changed region a new "
                            "name and set replaces to the old name",
                        )
                    )
                continue
            if camera_regions_repo.name_was_used(session, camera_id=camera.id, name=spec.name):
                refused.append((key, "region names are never reused"))
                continue
            old: CameraRegion | None = None
            if spec.replaces is not None:
                old = camera_regions_repo.get_active_region(
                    session, camera_id=camera.id, name=spec.replaces
                )
                if old is None:
                    refused.append((key, "replaces names no active region of this camera"))
                    continue
                if (spec.camera, spec.replaces) in proposed_names:
                    refused.append(
                        (
                            key,
                            "the replaced region is still proposed in this file; set its "
                            "proposed_for_insertion to false",
                        )
                    )
                    continue
                if old.id in replaced_ids:
                    refused.append((key, "another entry of this file replaces the same region"))
                    continue
                replaced_ids.add(old.id)
            plans.append(_Plan(spec=spec, camera=camera, location_id=location.id, replaces=old))

        # REG-6: no overlap with any region of the camera that is active afterwards.
        if not refused:
            refused.extend(_overlaps(session, plans, replaced_ids))

        if refused:
            session.rollback()
            return LoadReport(
                inserted=[],
                replaced=[],
                unchanged=unchanged,
                skipped=skipped,
                refused=refused,
                cameras_without_region=[],
            )

        for plan in plans:
            if plan.replaces is not None:
                camera_regions_repo.deactivate(session, region_id=plan.replaces.id)
            geometry = plan.spec.geometry()
            camera_regions_repo.insert_region(
                session,
                camera_id=plan.camera.id,
                name=plan.spec.name,
                location_id=plan.location_id,
                direction=plan.spec.direction,
                polygon=geometry.polygon_json(),
                lane_axis=geometry.lane_axis_json(),
            )
            key = plan.spec.key()
            if plan.replaces is not None:
                replaced.append(
                    (region_models.region_key(plan.spec.camera, plan.replaces.name), key)
                )
            else:
                inserted.append(key)

        without: list[tuple[str, int]] = []
        if camera_regions_repo.count_active_regions(session) > 0:
            for source_id, camera in sorted(cameras.items()):
                if not camera_regions_repo.list_active_regions(session, camera_id=camera.id):
                    count = traffic_images_repo.count_expirable_frames(
                        session, camera_id=camera.id, older_than_hours=retention_hours
                    )
                    without.append((source_id, count))
        if dry_run:
            session.rollback()
        else:
            session.commit()
    return LoadReport(
        inserted=inserted,
        replaced=replaced,
        unchanged=unchanged,
        skipped=skipped,
        refused=refused,
        cameras_without_region=without,
    )


def _overlaps(
    session: Session, plans: Sequence[_Plan], replaced_ids: set[int]
) -> list[tuple[str, str]]:
    """(key, reason) for every new entry that shares a pixel with another region of its
    camera that is active after the load (REG-6)."""
    problems: list[tuple[str, str]] = []
    for index, plan in enumerate(plans):
        others: list[tuple[str, Sequence[Sequence[float]]]] = []
        for row in camera_regions_repo.list_active_regions(session, camera_id=plan.camera.id):
            if row.id not in replaced_ids:
                others.append((row.name, row.polygon))
        for other_index, other in enumerate(plans):
            if other_index != index and other.camera.id == plan.camera.id:
                others.append((other.spec.name, other.spec.polygon))
        for name, polygon in others:
            if features.masks_overlap(
                plan.spec.polygon, polygon, width=OVERLAP_WIDTH, height=OVERLAP_HEIGHT
            ):
                problems.append(
                    (plan.spec.key(), f"it overlaps the region {name} of the same camera")
                )
                break
    return problems


# ---------------------------------------------------------------------
# confirm (REG-8, REG-10)
# ---------------------------------------------------------------------
def confirm_region(
    session_factory: SessionFactory,
    *,
    source_camera_id: str,
    name: str,
    confirmed_by: str,
    note: str,
    checked_frames: Sequence[PoolEntry],
    log_path: Path,
    database_name: str,
    now: UtcNow,
) -> bool:
    """Set is_confirmed of the active region and append one region-log line (REG-8).

    False when the region is not active or is already confirmed (nothing changes).
    The commit comes first; a failed log write then raises RegionLogError and does
    NOT undo the confirmation.
    """
    with session_factory() as session:
        camera = _cameras_by_source_id(session).get(source_camera_id)
        if camera is None:
            return False
        region = camera_regions_repo.get_active_region(session, camera_id=camera.id, name=name)
        if region is None or not camera_regions_repo.set_confirmed(session, region_id=region.id):
            session.rollback()
            return False
        session.commit()
    line = _log_line(
        at=now().astimezone(UTC).isoformat(),
        action="confirmed",
        key=region_models.region_key(source_camera_id, name),
        by=confirmed_by,
        note=note,
        database_name=database_name,
        checked_frames=checked_frames,
    )
    try:
        append_log_line(log_path, line)
    except OSError as exc:
        raise RegionLogError(describe_exception(exc)) from None
    logger.info("region confirmed: %s by=%s", line["key"], confirmed_by)
    return True


# ---------------------------------------------------------------------
# deactivate (REG-11)
# ---------------------------------------------------------------------
def deactivate_region(
    session_factory: SessionFactory,
    *,
    source_camera_id: str,
    name: str,
    reason: str,
    by: str,
    allow_last: bool,
    retention_hours: int,
    log_path: Path,
    database_name: str,
    now: UtcNow,
) -> DeactivateReport:
    """Switch one active region off and append one region-log line (REG-11).

    The last active region of a camera is kept unless allow_last is true. Only
    is_active changes. A failed log write after the commit raises RegionLogError.
    """
    with session_factory() as session:
        camera = _cameras_by_source_id(session).get(source_camera_id)
        if camera is None:
            return DeactivateReport(outcome="not_active", expirable_frames=0)
        expirable = traffic_images_repo.count_expirable_frames(
            session, camera_id=camera.id, older_than_hours=retention_hours
        )
        region = camera_regions_repo.get_active_region(session, camera_id=camera.id, name=name)
        if region is None:
            session.rollback()
            return DeactivateReport(outcome="not_active", expirable_frames=expirable)
        active = camera_regions_repo.list_active_regions(session, camera_id=camera.id)
        if len(active) <= 1 and not allow_last:
            session.rollback()
            return DeactivateReport(outcome="last_region_refused", expirable_frames=expirable)
        if not camera_regions_repo.deactivate(session, region_id=region.id):
            session.rollback()
            return DeactivateReport(outcome="not_active", expirable_frames=expirable)
        session.commit()
    line = _log_line(
        at=now().astimezone(UTC).isoformat(),
        action="deactivated",
        key=region_models.region_key(source_camera_id, name),
        by=by,
        note=reason,
        database_name=database_name,
        checked_frames=(),
    )
    try:
        append_log_line(log_path, line)
    except OSError as exc:
        raise RegionLogError(describe_exception(exc)) from None
    logger.info("region deactivated: %s by=%s", line["key"], by)
    return DeactivateReport(outcome="deactivated", expirable_frames=expirable)


# ---------------------------------------------------------------------
# list (REG-12)
# ---------------------------------------------------------------------
def list_stored_regions(session_factory: SessionFactory) -> list[dict[str, Any]]:
    """Every region of the database, active or not, ordered by camera and id. Read-only."""
    rows: list[dict[str, Any]] = []
    with session_factory() as session:
        cameras: dict[int, Camera | None] = {}
        codes: dict[int, str] = {}
        for region in camera_regions_repo.list_regions(session, active_only=False):
            if region.camera_id not in cameras:
                cameras[region.camera_id] = session.get(Camera, region.camera_id)
            if region.location_id not in codes:
                location = locations_repo.get_location_by_id(session, region.location_id)
                codes[region.location_id] = location.code if location is not None else "?"
            camera = cameras[region.camera_id]
            source_id = camera.source_camera_id if camera is not None else "?"
            rows.append(
                {
                    "id": int(region.id),
                    "key": region_models.region_key(source_id, region.name),
                    "checkpoint": codes[region.location_id],
                    "direction": region.direction,
                    "confirmed": bool(region.is_confirmed),
                    "active": bool(region.is_active),
                    "created_at": region.created_at.astimezone(UTC).isoformat(),
                }
            )
        session.rollback()
    return rows


# ---------------------------------------------------------------------
# overlay (REG-14)
# ---------------------------------------------------------------------
def _camera_of(region: RegionSpec | FeatureRegion) -> str:
    """The source camera id of a region of the file or of the database."""
    if isinstance(region, RegionSpec):
        return region.camera
    return region.source_camera_id


def render_overlays(
    regions: Sequence[RegionSpec | FeatureRegion], frames: Sequence[Path], out_dir: Path
) -> list[Path]:
    """Draw the regions on each frame and save <camera>_<frame stem>.png in out_dir (REG-14).

    Every file is written atomically; nothing else is written. ValueError when
    there is no region, the regions belong to more than one camera, or a frame
    name cannot be part of a file name.
    """
    if not regions:
        raise ValueError("there is no region to draw")
    cameras = {_camera_of(region) for region in regions}
    if len(cameras) != 1:
        raise ValueError("an overlay shows the regions of one camera")
    camera = cameras.pop()
    if region_models.CAMERA_ID_PATTERN.fullmatch(camera) is None:
        raise ValueError("the camera id cannot be part of a file name")
    written: list[Path] = []
    for frame in frames:
        stem = frame.stem
        if FRAME_STEM_PATTERN.fullmatch(stem) is None:
            raise ValueError("a frame file name cannot be part of an overlay file name")
        with Image.open(frame) as picture:
            overlay = drawing.draw_region_overlay(picture, regions)
        buffer = io.BytesIO()
        overlay.save(buffer, format="PNG")
        target = out_dir / f"{camera}_{stem}.png"
        dataset.write_file_atomically(target, buffer.getvalue(), overwrite=True)
        written.append(target)
    return written


def _latest_stored_frames(storage_root: Path, camera: str, count: int) -> list[Path]:
    """The newest stored frames of a camera, by file name (the name holds the time).

    Read-only: the folder IMAGE_STORAGE_DIR/<camera>/YYYY/MM/DD is only listed.
    """
    folder = storage_root / camera
    if not folder.is_dir():
        return []
    files = [
        path
        for path in folder.glob(f"*/*/*/{camera}_*.jpg")
        if path.is_file() and FRAME_STEM_PATTERN.fullmatch(path.stem)
    ]
    files.sort(key=lambda path: path.name)
    return files[-count:]


def _newest_pool_frames(pool_root: Path, camera: str, count: int) -> list[Path]:
    """The image files of the newest pool entries of a camera (names sort by date and hour)."""
    entries = [
        entry
        for entry in label_pool.list_entries(pool_root)
        if entry.sidecar.get("camera") == camera
    ]
    return [entry.image_path for entry in entries[-count:]]


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def _camera_argument(value: str) -> str:
    """A camera id; argparse reports anything else."""
    if region_models.CAMERA_ID_PATTERN.fullmatch(value) is None:
        raise argparse.ArgumentTypeError("expected a camera id such as 2701")
    return value


def _name_argument(value: str) -> str:
    """A region name; argparse reports anything else."""
    if region_models.REGION_NAME_PATTERN.fullmatch(value) is None:
        raise argparse.ArgumentTypeError(
            "expected a region name such as 2701_causeway_to_woodlands"
        )
    return value


def _count_argument(value: str) -> int:
    """A number of frames from 1 to MAX_OVERLAY_FRAMES."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a whole number") from None
    if not 1 <= number <= MAX_OVERLAY_FRAMES:
        raise argparse.ArgumentTypeError(f"expected 1 to {MAX_OVERLAY_FRAMES}")
    return number


def build_parser() -> argparse.ArgumentParser:
    """The command line of python -m app.cvtools.regions."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cvtools.regions",
        description="Camera regions: load, confirm, deactivate, list, overlay. A relative "
        "path starts at the project root.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    load = commands.add_parser("load", help="load the proposed regions, unconfirmed")
    load.add_argument("--file", default=REGION_FILE_DEFAULT)
    load.add_argument("--dry-run", action="store_true", help="check and report, write nothing")

    confirm = commands.add_parser("confirm", help="confirm a region (the owner, at a console)")
    confirm.add_argument("--camera", required=True, type=_camera_argument)
    confirm.add_argument("--name", required=True, type=_name_argument)
    confirm.add_argument(
        "--checked-frames", required=True, nargs="+", help="pool entries you looked at"
    )
    confirm.add_argument("--by", default="owner")
    confirm.add_argument("--note", default="")
    confirm.add_argument("--log", default=REGION_LOG_DEFAULT)
    confirm.add_argument("--file", default=REGION_FILE_DEFAULT)

    deactivate = commands.add_parser("deactivate", help="switch a region off")
    deactivate.add_argument("--camera", required=True, type=_camera_argument)
    deactivate.add_argument("--name", required=True, type=_name_argument)
    deactivate.add_argument("--reason", required=True)
    deactivate.add_argument("--by", default="owner")
    deactivate.add_argument("--no-replacement", action="store_true")
    deactivate.add_argument("--log", default=REGION_LOG_DEFAULT)

    commands.add_parser("list", help="print every region of the database")

    overlay = commands.add_parser("overlay", help="draw the regions on frames (PNG files)")
    overlay.add_argument("--camera", required=True, type=_camera_argument)
    overlay.add_argument("--source", choices=("file", "db"), default="file")
    sources = overlay.add_mutually_exclusive_group()
    sources.add_argument("--frames", nargs="+")
    sources.add_argument("--pool", type=_count_argument)
    sources.add_argument("--latest", type=_count_argument)
    overlay.add_argument("--out", default=OVERLAY_DIR_DEFAULT)
    overlay.add_argument("--file", default=REGION_FILE_DEFAULT)
    return parser


def _load_file(value: str) -> RegionFile:
    """The region file of --file; StartupRefused when it cannot be used."""
    try:
        return region_models.load_region_file(dataset.resolve_input_path(value))
    except region_models.RegionFileError as error:
        raise StartupRefused(str(error)) from None


def _log_path(settings: Settings, value: str) -> Path:
    """The region log; in test mode the project log is refused (REG-10, CMD-5)."""
    path = (PROJECT_ROOT / value).resolve()
    check_output_folder(settings, path.parent, option="--log")
    return path


def _print_report(report: LoadReport) -> None:
    """The load report, one line per region."""
    for key in report.inserted:
        print(f"inserted (unconfirmed): {key}")
    for old, new in report.replaced:
        print(f"replaced: {old} -> {new} (unconfirmed)")
    for key in report.unchanged:
        print(f"unchanged: {key}")
    for key, reason in report.skipped:
        print(f"skipped: {key}: {reason}")
    for key, reason in report.refused:
        print(f"REFUSED: {key}: {reason}")
    for camera, count in report.cameras_without_region:
        print(
            f"camera {camera} has no active region: {count} stored frames older than "
            "IMAGE_RETENTION_HOURS will be expired by the detection job (JOBD-8)"
        )


def _run_load(args: argparse.Namespace) -> int:
    """load (REG-5)."""
    region_file = _load_file(args.file)
    context = prepare_cv_command("regions", needs_database=True)
    assert context.session_factory is not None
    report = load_regions(
        context.session_factory,
        region_file,
        retention_hours=context.settings.image_retention_hours,
        dry_run=args.dry_run,
    )
    _print_report(report)
    if report.refused:
        print("nothing was written: fix the refused entries and load again", file=sys.stderr)
        return EXIT_REFUSED
    print(
        f"{'dry run, nothing written' if args.dry_run else 'committed'}: "
        f"inserted={len(report.inserted)} replaced={len(report.replaced)} "
        f"unchanged={len(report.unchanged)} skipped={len(report.skipped)}"
    )
    return EXIT_OK


def _check_text(value: str, pattern: re.Pattern[str], option: str) -> str:
    """A text option that matches its pattern over the whole text; StartupRefused otherwise."""
    if pattern.fullmatch(value) is None:
        raise StartupRefused(f"{option} has characters or a length that are not allowed")
    return value


def _checked_entries(settings: Settings, camera: str, names: Sequence[str]) -> list[PoolEntry]:
    """The pool entries named by --checked-frames; StartupRefused when one is not usable."""
    entries = {entry.name: entry for entry in label_pool.list_entries(settings.label_pool_path)}
    chosen: list[PoolEntry] = []
    for name in names:
        match = label_pool.ENTRY_NAME_PATTERN.fullmatch(name)
        if match is None:
            raise StartupRefused("--checked-frames: a name is not a pool entry name")
        if match.group("camera") != camera:
            raise StartupRefused(f"--checked-frames: {name} belongs to another camera")
        if name not in entries:
            raise StartupRefused(f"--checked-frames: {name} is not an entry of the label pool")
        if entries[name] not in chosen:
            chosen.append(entries[name])
    return chosen


def _file_entry(value: str, camera: str, name: str) -> RegionSpec | None:
    """The region file's entry of this region, or None when the file or the entry is missing."""
    try:
        region_file = region_models.load_region_file(dataset.resolve_input_path(value))
    except region_models.RegionFileError:
        return None
    return next(
        (spec for spec in region_file.regions if spec.camera == camera and spec.name == name), None
    )


def _run_confirm(args: argparse.Namespace) -> int:
    """confirm (REG-8): an interactive console, checked frames, the typed key."""
    if not sys.stdin.isatty():
        raise StartupRefused(
            "confirm needs an interactive console: only the owner confirms a region, after "
            "looking at the frames"
        )
    by = _check_text(args.by, BY_PATTERN, "--by")
    note = _check_text(args.note, NOTE_PATTERN, "--note")
    context = prepare_cv_command("regions", needs_database=True)
    settings = context.settings
    assert context.session_factory is not None and context.database_name is not None
    log_path = _log_path(settings, args.log)
    checked = _checked_entries(settings, args.camera, args.checked_frames)
    key = region_models.region_key(args.camera, args.name)

    with context.session_factory() as session:
        camera = _cameras_by_source_id(session).get(args.camera)
        region = (
            camera_regions_repo.get_active_region(session, camera_id=camera.id, name=args.name)
            if camera is not None
            else None
        )
        if region is None:
            raise StartupRefused(f"{key} is not an active region of this database")
        if region.is_confirmed:
            raise StartupRefused(f"{key} is already confirmed")
        location = locations_repo.get_location_by_id(session, region.location_id)
        checkpoint = location.code if location is not None else "?"
        direction = region.direction
        session.rollback()

    spec = _file_entry(args.file, args.camera, args.name)
    print(f"region {key}")
    print(f"  checkpoint (database): {checkpoint}")
    print(f"  direction (database): {direction}")
    if spec is None:
        print("  this region is not in the region file: confidence and doubts unknown")
    else:
        print(f"  confidence (region file): {spec.confidence}")
        for doubt in spec.doubts:
            print(f"  doubt: {doubt}")
    summary = checked_summary(checked)
    dates = sorted({str(entry.sidecar.get("local_date")) for entry in checked})
    print(
        f"  checked frames: {summary['frames']} on {summary['days']} day(s) ({', '.join(dates)}); "
        f"night: {summary['night']}; pool weather rain: {summary['rain']}"
    )
    if summary["night"] == 0 or summary["rain"] == 0 or summary["days"] < 2:
        print(f"  note: {ROADMAP_WEATHER_SENTENCE}")
    typed = input(f"Type {key} to confirm it: ").strip()
    if typed != key:
        raise StartupRefused("the typed text is not the region key; nothing was changed")
    try:
        confirmed = confirm_region(
            context.session_factory,
            source_camera_id=args.camera,
            name=args.name,
            confirmed_by=by,
            note=note,
            checked_frames=checked,
            log_path=log_path,
            database_name=context.database_name,
            now=utc_now,
        )
    except RegionLogError as error:
        print(
            f"{key} was confirmed, but the region log line could not be written ({error}); "
            "add it by hand",
            file=sys.stderr,
        )
        return EXIT_RUN_FAILED
    if not confirmed:
        raise StartupRefused(f"{key} is not active or is already confirmed; nothing changed")
    print(f"confirmed: {key}; fill the confirmation table of REGION_SHEET.md")
    return EXIT_OK


def _run_deactivate(args: argparse.Namespace) -> int:
    """deactivate (REG-11)."""
    by = _check_text(args.by, BY_PATTERN, "--by")
    reason = _check_text(args.reason, REASON_PATTERN, "--reason")
    context = prepare_cv_command("regions", needs_database=True)
    settings = context.settings
    assert context.session_factory is not None and context.database_name is not None
    log_path = _log_path(settings, args.log)
    key = region_models.region_key(args.camera, args.name)
    try:
        report = deactivate_region(
            context.session_factory,
            source_camera_id=args.camera,
            name=args.name,
            reason=reason,
            by=by,
            allow_last=args.no_replacement,
            retention_hours=settings.image_retention_hours,
            log_path=log_path,
            database_name=context.database_name,
            now=utc_now,
        )
    except RegionLogError as error:
        print(
            f"{key} was deactivated, but the region log line could not be written ({error}); "
            "add it by hand",
            file=sys.stderr,
        )
        return EXIT_RUN_FAILED
    if report.outcome == "not_active":
        raise StartupRefused(f"{key} is not an active region of this database")
    if report.outcome == "last_region_refused":
        raise StartupRefused(
            f"this is the last active region of camera {args.camera}: "
            f"{report.expirable_frames} stored frames older than IMAGE_RETENTION_HOURS would be "
            "expired by the detection job (JOBD-8); load the corrected region with replaces "
            "instead, or pass --no-replacement"
        )
    if args.no_replacement:
        print(
            f"camera {args.camera}: {report.expirable_frames} stored frames older than "
            "IMAGE_RETENTION_HOURS can now be expired by the detection job (JOBD-8)"
        )
    print(f"deactivated: {key}")
    return EXIT_OK


def _run_list() -> int:
    """list (REG-12)."""
    context = prepare_cv_command("regions", needs_database=True)
    assert context.session_factory is not None
    rows = list_stored_regions(context.session_factory)
    if not rows:
        print("no region is stored in this database")
    for row in rows:
        print(
            f"{row['id']} {row['key']} checkpoint={row['checkpoint']} direction={row['direction']} "
            f"confirmed={row['confirmed']} active={row['active']} created_at={row['created_at']}"
        )
    return EXIT_OK


def _run_overlay(args: argparse.Namespace) -> int:
    """overlay (REG-14)."""
    context = prepare_cv_command("regions", needs_database=args.source == "db")
    settings = context.settings
    out_dir = check_output_folder(settings, Path(args.out), option="--out")
    regions: list[RegionSpec | FeatureRegion]
    if args.source == "file":
        region_file = _load_file(args.file)
        regions = [spec for spec in region_file.regions if spec.camera == args.camera]
    else:
        assert context.session_factory is not None
        regions = []
        with context.session_factory() as session:
            camera = _cameras_by_source_id(session).get(args.camera)
            rows = (
                camera_regions_repo.list_active_regions(session, camera_id=camera.id)
                if camera is not None
                else []
            )
            for row in rows:
                try:
                    regions.append(region_models.feature_region(row, source_camera_id=args.camera))
                except ValueError:
                    print(f"region {row.id} has stored geometry that breaks the rules; skipped")
            session.rollback()
    if not regions:
        raise StartupRefused(f"camera {args.camera} has no region in the chosen source")
    if args.frames:
        frames = [dataset.resolve_input_path(value) for value in args.frames]
    elif args.latest:
        frames = _latest_stored_frames(settings.image_storage_path, args.camera, args.latest)
    else:
        count = args.pool if args.pool else DEFAULT_OVERLAY_POOL_FRAMES
        frames = _newest_pool_frames(settings.label_pool_path, args.camera, count)
    if not frames:
        raise StartupRefused(
            "no frame to draw on: fill the label pool first (label_pool_cmd sample), or pass "
            "--latest N or --frames PATH"
        )
    missing = [frame.name for frame in frames if not frame.is_file()]
    if missing:
        raise StartupRefused("these frames do not exist: " + ", ".join(missing))
    try:
        written = render_overlays(regions, frames, out_dir)
    except ValueError as error:
        raise StartupRefused(str(error)) from None
    for path in written:
        print(f"overlay written: {dataset.project_relative(path)}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run python -m app.cvtools.regions; return the exit code (CMD-3)."""
    args = dataset.parse_arguments(build_parser(), argv)
    if isinstance(args, int):
        return args
    try:
        if args.command == "load":
            return _run_load(args)
        if args.command == "confirm":
            return _run_confirm(args)
        if args.command == "deactivate":
            return _run_deactivate(args)
        if args.command == "list":
            return _run_list()
        return _run_overlay(args)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except (KeyboardInterrupt, EOFError):
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("regions command failed: %s", describe_exception(exc))
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
