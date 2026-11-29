"""Where camera image files live on disk, and the only safe way to reach them.

A camera frame is a JPEG file below one folder, the storage folder
(IMAGE_STORAGE_DIR). The database row of the frame does not hold an absolute
path. It holds a "storage key": a short relative path such as

    2701/2026/11/14/2701_20261114T171608Z.jpg

This module builds that key, turns a key back into a real path, and saves,
reads and deletes the file (Phase 4 contract, section 7.2).

Two safety rules decide everything here:

1. The key is a function of the camera id and the capture time and of nothing
   else (STO-8). Nothing that came from the outside becomes part of a path: not
   the image link, not its file name, not a header. Two processes that fetch
   the same frame therefore write the same file, and no stray copy can appear.
2. Every function that takes a key first proves that the key stays inside the
   storage folder (STO-10). A key with "..", a drive letter, a backslash or an
   absolute path is refused with StoragePathError.

"Atomic" below means: the file is either absent or complete, never half
written. The bytes go to a temporary file in the same folder first, and that
file is then renamed onto the real name in one step.

This module imports neither httpx nor PIL: the API process uses it too, and
the API must never load collector code (contract, section 2.6).
"""

import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

# traffic_images.storage_path is VARCHAR(300).
STORAGE_KEY_MAX_LENGTH: Final[int] = 300

# The form of cameras.source_camera_id that may become part of a path.
_CAMERA_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9]{1,16}")
# One part of a key (the text between two "/"): letters, digits, ".", "_", "-".
_KEY_PART_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9._-]+")


class StoragePathError(ValueError):
    """A storage key is not a safe relative path below the storage folder."""


def build_storage_key(source_camera_id: str, captured_at: datetime) -> str:
    """Return the relative key of a frame (STO-7). Raises StoragePathError for a camera
    id that does not match [A-Za-z0-9]{1,16} and ValueError for a naive datetime."""
    if not isinstance(source_camera_id, str) or (
        _CAMERA_ID_PATTERN.fullmatch(source_camera_id) is None
    ):
        raise StoragePathError("the camera id cannot be used in a storage key")
    if captured_at.tzinfo is None or captured_at.utcoffset() is None:
        # "Naive" means: a time without a time zone. Its UTC value is unknown.
        raise ValueError("captured_at must be timezone-aware")
    try:
        moment = captured_at.astimezone(UTC)
    except OverflowError:
        raise ValueError("captured_at is outside the range of dates") from None

    # Written out number by number (not with strftime), so the text has the
    # same form on every operating system and for every year.
    day = f"{moment.year:04d}{moment.month:02d}{moment.day:02d}"
    clock = f"{moment.hour:02d}{moment.minute:02d}{moment.second:02d}"
    # A capture time with a part below one second keeps it, as six digits.
    fraction = f"_{moment.microsecond:06d}" if moment.microsecond else ""
    folder = f"{source_camera_id}/{moment.year:04d}/{moment.month:02d}/{moment.day:02d}"
    return f"{folder}/{source_camera_id}_{day}T{clock}{fraction}Z.jpg"


def resolve_storage_path(root: Path, key: str) -> Path:
    """Return the absolute path of a key below root, or raise StoragePathError (STO-10)."""
    if not isinstance(key, str) or not 1 <= len(key) <= STORAGE_KEY_MAX_LENGTH:
        raise StoragePathError("the storage key is empty, too long or not a text")
    # A backslash is the Windows separator and ":" belongs to a drive letter
    # ("C:"). A key never has either: it is written with forward slashes.
    if "\\" in key or ":" in key or key.startswith("/"):
        raise StoragePathError("the storage key is not a plain relative path")
    parts = key.split("/")
    for part in parts:
        if part in (".", "..") or _KEY_PART_PATTERN.fullmatch(part) is None:
            raise StoragePathError("the storage key has a part that is not allowed")

    # The last check does not trust the rules above: the finished path must
    # really lie inside the storage folder.
    try:
        base = root.resolve()
        target = base.joinpath(*parts).resolve()
    except (OSError, RuntimeError, ValueError):
        raise StoragePathError("the storage key cannot be turned into a path") from None
    if target == base or not target.is_relative_to(base):
        raise StoragePathError("the storage key leaves the storage folder")
    return target


def save_image(root: Path, key: str, data: bytes) -> None:
    """Write data to the file of this key so that the file is either absent or complete (STO-9)."""
    target = resolve_storage_path(root, key)
    target.parent.mkdir(parents=True, exist_ok=True)
    # The temporary file is in the SAME folder as the target: only then is
    # the rename below one step. Its name ends with ".tmp", so a left-over
    # one (the process was killed) is easy to find; retention deletes it.
    descriptor, temporary_name = tempfile.mkstemp(
        dir=target.parent, prefix=target.name + ".", suffix=".tmp"
    )
    try:
        try:
            handle = os.fdopen(descriptor, "wb")
        except BaseException:
            os.close(descriptor)
            raise
        with handle:
            handle.write(data)
            handle.flush()
            # fsync: ask the operating system to really write the bytes to
            # the disk before the file gets its final name.
            os.fsync(handle.fileno())
        # os.replace overwrites an existing file without an error. The key is
        # a function of the frame, so an existing file is the same frame.
        os.replace(temporary_name, target)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass  # it is already gone, or cannot be removed now
        raise


def delete_image(root: Path, key: str) -> bool:
    """Delete the file of this key. True when a file was removed, False when none was there."""
    target = resolve_storage_path(root, key)
    # A folder is not a file: it is never removed here.
    if not target.is_file():
        return False
    try:
        target.unlink()
    except FileNotFoundError:
        return False  # another process removed it a moment ago
    return True


def read_image(root: Path, key: str, *, max_bytes: int) -> bytes:
    """Return the bytes of the file of this key. FileNotFoundError when it is missing or
    is not a regular file; ValueError when it is larger than max_bytes."""
    target = resolve_storage_path(root, key)
    if not target.is_file():
        # No path in the message: the caller may log or show it.
        raise FileNotFoundError("no image file is stored under this key")
    with target.open("rb") as handle:
        # One byte more than allowed is enough to know the file is too large,
        # and a huge file is never read into memory as a whole.
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("the image file is larger than the allowed size")
    return data
