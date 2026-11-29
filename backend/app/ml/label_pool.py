"""The label pool: a sample of camera frames kept for drawing regions and for labelling.

Why it exists (contract section 8): retention deletes the file of an analysed
frame IMAGE_RETENTION_HOURS after it was fetched. Drawing regions and labelling
an evaluation set need frames from many days and hours. So, before a frame
can lose its file, one frame per camera and hour is COPIED into the folder
LABEL_POOL_DIR, which retention, the collector and the detection job never
delete from.

Layout of the pool (POOL-1):
    images/<camera>/<name>.jpg     the copied frame
    images/<camera>/<name>.json    its sidecar: where and when it was taken
    labels/<name>.txt, .json       written by the labelling page, not here

Rules:
  POOL-3 a frame is in a slot when its Singapore hour is a multiple of
         LABEL_POOL_EVERY_HOURS and its minute is below SLOT_WINDOW_MINUTES;
         at most one frame per camera and slot is copied.
  POOL-4 the entry name is "<camera>_<yyyymmdd>_<hh>" in Singapore time.
  POOL-5 a file whose MD5 differs from the row, or any frame once the pool is
         full, is never copied.
  POOL-6 "day" from 07:00 to 18:59 Singapore time, "night" otherwise.
  POOL-7 the weather is the newest SG row at most one hour old.
  POOL-9 a copy never overwrites and survives a crash: the sidecar is linked
         first, the image LAST (os.link refuses an existing name), so an entry
         exists only once its image exists.
  POOL-10 list_entries() returns only complete, consistent entries.
  POOL-15 the pool folder must allow hard links (NTFS does; exFAT does not).

offer_frame() never raises, never changes a database row and never writes
under IMAGE_STORAGE_DIR. Log lines name pool entries and frame ids only,
never a path; an OSError is logged by its class name only.

Imports: the standard library, the settings, the models, the weather
repository and app.ml.safe_json. No PyTorch, no OpenCV, no Pillow.
"""

import hashlib
import json
import math
import os
import re
import stat
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.ml import safe_json
from app.models import TrafficImage, WeatherRecord
from app.repositories import weather_records as weather_records_repo
from app.services.http_client import UtcNow

logger = get_logger(__name__)

POOL_FORMAT: Final[str] = "label_pool_v1"
# Starting values, not findings (contract section 3).
SLOT_WINDOW_MINUTES: Final[int] = 10
DAY_START_HOUR: Final[int] = 7
NIGHT_START_HOUR: Final[int] = 19
WEATHER_MAX_AGE_SECONDS: Final[int] = 3600
POOL_STALE_SECONDS: Final[int] = 3600  # a leftover of a crashed copy (POOL-9)
TEMP_PREFIX: Final[str] = ".tmp-"  # every temporary file: ".tmp-<uuid4 hex>-<final name>"
HARD_LINK_REASON: Final[str] = "LABEL_POOL_DIR must be on a drive that supports hard links (NTFS)"
ENTRY_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?P<camera>[A-Za-z0-9]{1,16})_(?P<date>[0-9]{8})_(?P<hour>[0-9]{2})"
)
SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")
# The weather area of the pool (Singapore side, POOL-7).
WEATHER_AREA: Final[str] = "SG"
# Statuses whose frames may be copied (POOL-5).
POOL_STATUSES: Final[tuple[str, ...]] = ("pending", "processed")
IMAGES_FOLDER: Final[str] = "images"
LABELS_FOLDER: Final[str] = "labels"
# Windows: the attribute of a symbolic link, a junction or another reparse point.
_FILE_ATTRIBUTE_REPARSE_POINT: Final[int] = 0x400


@dataclass(frozen=True, slots=True)
class PoolConfig:
    """Where the pool is, how large it may grow and how often a frame is copied."""

    root: Path
    max_bytes: int
    every_hours: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "PoolConfig":
        """LABEL_POOL_DIR, LABEL_POOL_MAX_MB and LABEL_POOL_EVERY_HOURS."""
        return cls(
            root=settings.label_pool_path,
            max_bytes=settings.label_pool_max_bytes,
            every_hours=settings.label_pool_every_hours,
        )


@dataclass(frozen=True, slots=True)
class PoolSlot:
    """One Singapore-local date and hour."""

    local_date: date
    hour: int


@dataclass(frozen=True, slots=True)
class PoolEntry:
    """One complete pool entry: its name, its image file and its sidecar."""

    name: str
    image_path: Path
    sidecar: dict[str, Any]


PoolCopyStatus = Literal[
    "copied", "not_in_slot", "slot_taken", "pool_full", "md5_mismatch", "error"
]


@dataclass(frozen=True, slots=True)
class PoolCopyResult:
    """What offer_frame() did with one frame."""

    status: PoolCopyStatus
    name: str | None


# ---------------------------------------------------------------------
# Slots, names and paths (POOL-3, POOL-4)
# ---------------------------------------------------------------------
def _local_time(moment: datetime) -> datetime:
    """An aware time in Singapore time; ValueError for a time without a zone."""
    if moment.utcoffset() is None:
        raise ValueError("the time must carry a time zone (use UTC)")
    return moment.astimezone(SINGAPORE)


def pool_slot(captured_at: datetime, *, every_hours: int) -> PoolSlot | None:
    """The slot of a frame, or None when it lies outside every slot window (POOL-3)."""
    if isinstance(every_hours, bool) or not isinstance(every_hours, int) or every_hours < 1:
        raise ValueError("every_hours must be a whole number of at least 1")
    local = _local_time(captured_at)
    if local.hour % every_hours != 0 or local.minute >= SLOT_WINDOW_MINUTES:
        return None
    return PoolSlot(local_date=local.date(), hour=local.hour)


def entry_name(source_camera_id: str, slot: PoolSlot) -> str:
    """'<camera>_<yyyymmdd>_<hh>' from the local date and hour (POOL-4)."""
    name = f"{source_camera_id}_{slot.local_date:%Y%m%d}_{slot.hour:02d}"
    if ENTRY_NAME_PATTERN.fullmatch(name) is None:
        raise ValueError("the camera id or the slot cannot form a pool entry name")
    return name


def _camera_of(name: object) -> str:
    """The camera part of a valid entry name; ValueError otherwise (CV5-6)."""
    if not isinstance(name, str):
        raise ValueError("a pool entry name must be text")
    match = ENTRY_NAME_PATTERN.fullmatch(name)
    if match is None:
        raise ValueError("not a pool entry name")
    return match.group("camera")


def entry_paths(root: Path, name: str) -> tuple[Path, Path]:
    """(image, sidecar) of a pool entry; ValueError for a name that is not an entry name."""
    camera = _camera_of(name)
    folder = root / IMAGES_FOLDER / camera
    return folder / f"{name}.jpg", folder / f"{name}.json"


def daylight_of(captured_at: datetime) -> Literal["day", "night"]:
    """'day' from 07:00 to 18:59 Singapore time, 'night' otherwise (POOL-6)."""
    hour = _local_time(captured_at).hour
    return "day" if DAY_START_HOUR <= hour < NIGHT_START_HOUR else "night"


def weather_condition(record: WeatherRecord | None) -> Literal["rain", "dry", "unknown"]:
    """'rain' when rainfall or precipitation is above 0, 'dry' when the known values are 0,
    'unknown' with no row or only NULLs (POOL-7)."""
    if record is None:
        return "unknown"
    known = [value for value in (record.rainfall_mm, record.precipitation_mm) if value is not None]
    if not known:
        return "unknown"
    if any(value > 0 for value in known):
        return "rain"
    return "dry"


# ---------------------------------------------------------------------
# Files of the pool
# ---------------------------------------------------------------------
def _is_temporary(name: str) -> bool:
    """True for a temporary file of this module (or of the labelling page)."""
    return name.startswith(TEMP_PREFIX)


def _walk_files(root: Path) -> Iterator[os.DirEntry[str]]:
    """Every regular file below root (no symbolic links are followed)."""
    try:
        entries = list(os.scandir(root))
    except FileNotFoundError:
        return
    for entry in entries:
        if entry.is_dir(follow_symlinks=False):
            yield from _walk_files(Path(entry.path))
        elif entry.is_file(follow_symlinks=False):
            yield entry


def pool_size_bytes(root: Path) -> int:
    """The size of every file of the pool, temporary files left out."""
    total = 0
    for entry in _walk_files(root):
        if _is_temporary(entry.name):
            continue
        try:
            total += entry.stat(follow_symlinks=False).st_size
        except FileNotFoundError:
            continue  # removed in the meantime
    return total


def _temporary_path(folder: Path, final_name: str) -> Path:
    """A new temporary name next to the final file: '.tmp-<uuid4 hex>-<final name>'."""
    return folder / f"{TEMP_PREFIX}{uuid.uuid4().hex}-{final_name}"


def _write_temporary(folder: Path, final_name: str, data: bytes) -> Path:
    """Write data to a new temporary file in folder, flushed to disk (CV5-3)."""
    temporary = _temporary_path(folder, final_name)
    try:
        with temporary.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        _remove_quietly(temporary)
        raise
    return temporary


def _remove_quietly(path: Path) -> None:
    """Delete a file and ignore that it is already gone or cannot be deleted."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def check_pool_folder(root: Path) -> str | None:
    """None when the pool folder can be created and allows hard links; HARD_LINK_REASON
    otherwise (POOL-15). Leaves no file behind."""
    probe: Path | None = None
    link: Path | None = None
    try:
        folder = root / IMAGES_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        probe = _write_temporary(folder, "link-probe", b"x")
        link = _temporary_path(folder, "link-probe-link")
        os.link(probe, link)
    except OSError:
        return HARD_LINK_REASON
    finally:
        if link is not None:
            _remove_quietly(link)
        if probe is not None:
            _remove_quietly(probe)
    return None


def remove_stale_temporary_files(folder: Path, *, now: UtcNow) -> int:
    """Delete the temporary files of folder older than POOL_STALE_SECONDS (POOL-9).

    They are leftovers of a copy that crashed. Returns how many were deleted.
    A missing folder deletes nothing.
    """
    limit = now().timestamp() - POOL_STALE_SECONDS
    removed = 0
    try:
        entries = list(os.scandir(folder))
    except FileNotFoundError:
        return 0
    for entry in entries:
        if not _is_temporary(entry.name) or not entry.is_file(follow_symlinks=False):
            continue
        try:
            if entry.stat(follow_symlinks=False).st_mtime < limit:
                os.unlink(entry.path)
                removed += 1
        except OSError:
            continue  # another process removed it, or it is open; tried again later
    return removed


def _sidecar_bytes(sidecar: dict[str, Any]) -> bytes:
    """The sidecar as UTF-8 JSON with an indent of 2 (POOL-8)."""
    return (json.dumps(sidecar, indent=2, ensure_ascii=True) + "\n").encode("utf-8")


def _sidecar_image_id(path: Path) -> object:
    """The image_id written in a sidecar file, or None when it cannot be read."""
    try:
        data = safe_json.read_json_file(path)
    except safe_json.JsonFileError:
        return None
    if isinstance(data, dict):
        return data.get("image_id")
    return None


def _iso_utc(moment: datetime) -> str:
    """An aware time as ISO 8601 text in UTC."""
    if moment.utcoffset() is None:
        raise ValueError("the time must carry a time zone (use UTC)")
    return moment.astimezone(UTC).isoformat()


def _build_sidecar(
    *,
    name: str,
    frame: TrafficImage,
    source_camera_id: str,
    slot: PoolSlot,
    weather: WeatherRecord | None,
    data: bytes,
    database_name: str,
    copied_by: str,
    copied_at: datetime,
) -> dict[str, Any]:
    """The sidecar of POOL-8: every key, no absolute path."""
    return {
        "format": POOL_FORMAT,
        "name": name,
        "image_id": int(frame.id),
        "camera": source_camera_id,
        "captured_at": _iso_utc(frame.captured_at),
        "local_date": slot.local_date.isoformat(),
        "local_hour": slot.hour,
        "daylight": daylight_of(frame.captured_at),
        "weather": weather_condition(weather),
        "weather_valid_at": _iso_utc(weather.valid_at) if weather is not None else None,
        "rainfall_mm": _plain_number(weather.rainfall_mm) if weather is not None else None,
        "precipitation_mm": (
            _plain_number(weather.precipitation_mm) if weather is not None else None
        ),
        "content_md5": frame.content_md5,
        "sha256": hashlib.sha256(data).hexdigest(),
        "width": frame.width,
        "height": frame.height,
        "bytes": len(data),
        "database": database_name,
        "storage_key": frame.storage_path,
        "copied_by": copied_by,
        "copied_at": _iso_utc(copied_at),
    }


def _plain_number(value: float | None) -> float | None:
    """A plain finite float or None (CV5-7)."""
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) else None


# ---------------------------------------------------------------------
# Copying one frame (POOL-9)
# ---------------------------------------------------------------------
def offer_frame(
    session: Session,
    config: PoolConfig,
    *,
    frame: TrafficImage,
    source_camera_id: str,
    data: bytes,
    database_name: str,
    copied_by: str,
    now: UtcNow,
) -> PoolCopyResult:
    """Copy one frame into the pool when its slot is free (POOL-3 to POOL-9). Never raises.

    data are the frame's file bytes, already read by the caller. The only
    database statement is the weather read, and only for a frame in a slot.
    It runs inside a savepoint (session.begin_nested()), so a failed read
    gives "error" and leaves the caller's transaction usable.
    A "pool_full" result is logged by the caller, once per run (POOL-5).
    """
    temporaries: list[Path] = []
    name: str | None = None
    try:
        # 1. Outside every slot: nothing else is read.
        slot = pool_slot(frame.captured_at, every_hours=config.every_hours)
        if slot is None:
            return PoolCopyResult(status="not_in_slot", name=None)
        name = entry_name(source_camera_id, slot)
        if frame.status not in POOL_STATUSES or not frame.storage_path:
            # Callers offer only pending or processed frames that have a file.
            logger.warning("frame %d was offered to the label pool without a file", frame.id)
            return PoolCopyResult(status="error", name=name)
        image_path, sidecar_path = entry_paths(config.root, name)
        folder = image_path.parent
        folder.mkdir(parents=True, exist_ok=True)

        # 2. Leftovers of a crashed copy.
        remove_stale_temporary_files(folder, now=now)

        # 3. The slot is taken once its image exists.
        if image_path.exists():
            return PoolCopyResult(status="slot_taken", name=name)

        # 4. Size limit, then the file's own check.
        if pool_size_bytes(config.root) + len(data) > config.max_bytes:
            return PoolCopyResult(status="pool_full", name=name)
        if hashlib.md5(data).hexdigest() != frame.content_md5:
            return PoolCopyResult(status="md5_mismatch", name=name)

        # The weather read runs inside a SAVEPOINT (a marker inside the
        # caller's transaction). When it fails, only the savepoint is rolled
        # back, so the caller's transaction (for example the frame
        # transaction of the detection job) stays usable.
        with session.begin_nested():
            weather = weather_records_repo.latest_weather_at(
                session,
                area_code=WEATHER_AREA,
                at=frame.captured_at,
                max_age_seconds=WEATHER_MAX_AGE_SECONDS,
            )
        sidecar = _build_sidecar(
            name=name,
            frame=frame,
            source_camera_id=source_camera_id,
            slot=slot,
            weather=weather,
            data=data,
            database_name=database_name,
            copied_by=copied_by,
            copied_at=now(),
        )
        sidecar_data = _sidecar_bytes(sidecar)

        # 5. The sidecar first.
        temporary = _write_temporary(folder, sidecar_path.name, sidecar_data)
        temporaries.append(temporary)
        try:
            os.link(temporary, sidecar_path)
        except FileExistsError:
            existing_id = _sidecar_image_id(sidecar_path)
            if existing_id != frame.id:
                age = now().timestamp() - sidecar_path.stat().st_mtime
                if age <= POOL_STALE_SECONDS:
                    # Another process is copying into this slot right now.
                    return PoolCopyResult(status="slot_taken", name=name)
                # A leftover of a crashed copy of another frame.
                os.replace(temporary, sidecar_path)
                temporaries.remove(temporary)
            # Otherwise: a crashed copy of THIS frame; its sidecar is kept.
        _remove_quietly(temporary)
        if temporary in temporaries:
            temporaries.remove(temporary)

        # 6. The image last: once it exists, the entry is complete.
        temporary = _write_temporary(folder, image_path.name, data)
        temporaries.append(temporary)
        try:
            os.link(temporary, image_path)
        except FileExistsError:
            return PoolCopyResult(status="slot_taken", name=name)
        _remove_quietly(temporary)
        temporaries.remove(temporary)

        # A second stale recovery may have raced this one: the sidecar must
        # describe the image that was linked.
        if _sidecar_image_id(sidecar_path) != frame.id:
            temporary = _write_temporary(folder, sidecar_path.name, sidecar_data)
            temporaries.append(temporary)
            os.replace(temporary, sidecar_path)
            temporaries.remove(temporary)
        return PoolCopyResult(status="copied", name=name)
    except Exception as exc:
        # A database error of the weather read lands here too. Its savepoint
        # was rolled back, so the caller's transaction can go on.
        logger.warning("label pool copy of frame %s failed: %s", frame.id, describe_exception(exc))
        return PoolCopyResult(status="error", name=name)
    finally:
        for temporary in temporaries:
            _remove_quietly(temporary)


# ---------------------------------------------------------------------
# Reading the pool (POOL-10)
# ---------------------------------------------------------------------
def _entry_problem(name: str, image_path: Path, sidecar_path: Path) -> dict[str, Any] | None:
    """The sidecar of a consistent entry, or None when the checks of POOL-10 fail."""
    try:
        sidecar = safe_json.read_json_file(sidecar_path)
        image_size = image_path.stat().st_size
    except (safe_json.JsonFileError, OSError):
        return None
    if not isinstance(sidecar, dict):
        return None
    if sidecar.get("format") != POOL_FORMAT or sidecar.get("name") != name:
        return None
    size = sidecar.get("bytes")
    if isinstance(size, bool) or not isinstance(size, int) or size != image_size:
        return None
    return sidecar


def _camera_folders(root: Path) -> list[Path]:
    """The camera folders below images/, in name order."""
    try:
        entries = sorted(os.scandir(root / IMAGES_FOLDER), key=lambda item: item.name)
    except FileNotFoundError:
        return []
    return [Path(entry.path) for entry in entries if entry.is_dir(follow_symlinks=False)]


def _entry_names(folder: Path) -> tuple[set[str], set[str], list[str]]:
    """(names with an image, names with a sidecar, temporary file names) of one camera folder."""
    images: set[str] = set()
    sidecars: set[str] = set()
    temporary: list[str] = []
    for entry in os.scandir(folder):
        if not entry.is_file(follow_symlinks=False):
            continue
        if _is_temporary(entry.name):
            temporary.append(entry.name)
            continue
        stem, dot, suffix = entry.name.rpartition(".")
        if not dot:
            continue
        match = ENTRY_NAME_PATTERN.fullmatch(stem)
        if match is None or match.group("camera") != folder.name:
            continue
        if suffix == "jpg":
            images.add(stem)
        elif suffix == "json":
            sidecars.add(stem)
    return images, sidecars, temporary


def is_plain_item(path: Path, *, folder: bool) -> bool:
    """True when path is a real folder (folder=True) or a regular file, and NOT a symbolic
    link, a Windows junction or any other reparse point (checked without following it)."""
    try:
        status = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(status.st_mode):
        return False
    if getattr(status, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    return stat.S_ISDIR(status.st_mode) if folder else stat.S_ISREG(status.st_mode)


def read_entry(root: Path, name: str) -> PoolEntry | None:
    """ONE complete, consistent entry (the checks of POOL-10), or None.

    It reads only that entry's two files, so a request of the labelling page
    does not scan the whole pool. It is stricter than list_entries: the camera
    folder, the image and the sidecar must not be links or junctions.
    ValueError for a name that is not an entry name.
    """
    image_path, sidecar_path = entry_paths(root, name)
    if not (
        is_plain_item(image_path.parent, folder=True)
        and is_plain_item(image_path, folder=False)
        and is_plain_item(sidecar_path, folder=False)
    ):
        return None
    sidecar = _entry_problem(name, image_path, sidecar_path)
    if sidecar is None:
        return None
    return PoolEntry(name=name, image_path=image_path, sidecar=sidecar)


def list_entries(root: Path) -> list[PoolEntry]:
    """The complete, consistent entries of the pool, in name order (POOL-10)."""
    entries: list[PoolEntry] = []
    for folder in _camera_folders(root):
        images, sidecars, _ = _entry_names(folder)
        for name in images & sidecars:
            image_path, sidecar_path = entry_paths(root, name)
            sidecar = _entry_problem(name, image_path, sidecar_path)
            if sidecar is not None:
                entries.append(PoolEntry(name=name, image_path=image_path, sidecar=sidecar))
    entries.sort(key=lambda entry: entry.name)
    return entries


def problem_entries(root: Path) -> dict[str, list[str]]:
    """{'incomplete', 'inconsistent', 'temporary'}: what list_entries leaves out (POOL-10)."""
    incomplete: list[str] = []
    inconsistent: list[str] = []
    temporary: list[str] = []
    for folder in _camera_folders(root):
        images, sidecars, leftovers = _entry_names(folder)
        incomplete.extend(images ^ sidecars)
        temporary.extend(leftovers)
        for name in images & sidecars:
            image_path, sidecar_path = entry_paths(root, name)
            if _entry_problem(name, image_path, sidecar_path) is None:
                inconsistent.append(name)
    try:
        for entry in os.scandir(root / LABELS_FOLDER):
            if entry.is_file(follow_symlinks=False) and _is_temporary(entry.name):
                temporary.append(entry.name)
    except FileNotFoundError:
        pass
    return {
        "incomplete": sorted(incomplete),
        "inconsistent": sorted(inconsistent),
        "temporary": sorted(temporary),
    }
