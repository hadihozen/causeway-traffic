"""Camera images: the two sources, one frame record, and the frame pipeline.

Camera images of the checkpoints can come from two sources
(docs/external_api_plan.md, section 2; Phase 4 contract, sections 6 and 7):

- "datagovsg": the data.gov.sg mirror. It needs no key, gives every frame a
  capture time, and is the only source of history. It is the default.
- "lta_datamall": LTA DataMall, the publisher. It needs a key and gives NO
  capture time. Until a real answer has been seen, every DataMall frame is
  therefore rejected (see datamall_capture_time below).

Both sources sit behind one interface (ImageSource). Each turns its JSON into
the same FrameRecord, and everything after the parser does not know which
source a record came from.

Words used below:
- "frame": one picture of one camera at one capture time.
- "capture time": the moment the camera took the picture, as the source says.
- "trusted capture time": see _trusted_capture_time. A frame without one is
  rejected and named in the run's log row. It is never stored, and the time
  of the download is NEVER used in its place.
- "stalled camera": a camera that sends the same picture again under a new
  capture time. Such a frame is stored as a 'duplicate' row without a file.

What one run does (collect_images):
  1. read the active cameras from the table (never from a list in code);
  2. ONE list call to the source;
  3. for every frame, oldest first (process_frame): skip it when it is
     already stored; otherwise download it, check the bytes, save the file,
     then insert the row. One short database transaction per frame.

Only the worker and the hand-started commands import this module. The API
process never does: the API never calls an external source.
"""

import math
import re
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, Protocol
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.repositories import cameras as cameras_repo
from app.repositories import traffic_images as traffic_images_repo
from app.services import collection_runs, http_client, image_checks, image_storage
from app.services.collection_runs import CallTally, RunOutcome, RunStatus
from app.services.http_client import (
    Deadline,
    HttpResult,
    ResponseShapeError,
    SessionFactory,
    Sleep,
    UtcNow,
)

logger = get_logger(__name__)

SOURCE_DATAGOVSG: Final[str] = "datagovsg"
SOURCE_LTA_DATAMALL: Final[str] = "lta_datamall"
# Both URLs are the documented ones (docs/external_api_plan.md, 2.2 and 2.3).
DATAGOVSG_URL: Final[str] = "https://api.data.gov.sg/v1/transport/traffic-images"
DATAMALL_URL: Final[str] = "https://datamall2.mytransport.sg/ltaodataservice/Traffic-Imagesv2"
# A key travels in its header and nowhere else.
DATAGOVSG_KEY_HEADER: Final[str] = "x-api-key"
DATAMALL_KEY_HEADER: Final[str] = "AccountKey"
CAMERA_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9]{1,16}")
# Starting value: how far in the future a capture time may be (clocks differ a little).
CAPTURE_TIME_FUTURE_TOLERANCE_SECONDS: Final[int] = 300
# Starting value: the smallest time share of one frame (PIPE-4).
MIN_FRAME_SECONDS: Final[float] = 5.0
SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")
# The frame results that count as "this frame is fine".
OK_FRAME_KINDS: Final[frozenset[str]] = frozenset(
    {"stored", "duplicate", "already_stored", "restored"}
)

# The two reasons a wanted camera's object is not usable.
_REJECT_NO_CAPTURE_TIME: Final[str] = "no_trusted_capture_time"
_REJECT_BAD_IMAGE_URL: Final[str] = "bad_image_url"
# traffic_images.source_url is VARCHAR(500).
_SOURCE_URL_MAX_LENGTH: Final[int] = 500
# The largest number the INTEGER columns width and height can hold. A published
# size above it is treated as "not published".
_MAX_STORED_SIDE: Final[int] = 2_147_483_647
_MD5_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9a-fA-F]{32}")
# The frame results that added a row to traffic_images.
_INSERTED_KINDS: Final[frozenset[str]] = frozenset({"stored", "duplicate", "invalid"})


@dataclass(frozen=True, slots=True)
class CameraRef:
    """One camera we collect, as plain values (no database object)."""

    id: int  # cameras.id (1 to 6 with the seed)
    source_camera_id: str  # cameras.source_camera_id, for example "2701"


@dataclass(frozen=True, slots=True)
class FrameRecord:
    """One camera frame as BOTH sources describe it. Built only with a trusted capture time."""

    source: str  # "datagovsg" or "lta_datamall"
    source_camera_id: str  # text, matches CAMERA_ID_PATTERN
    captured_at: datetime  # aware, UTC; the capture time given by the source
    image_url: str  # as received; already checked by check_download_url
    latitude: float | None
    longitude: float | None
    width: int | None  # as published by the source, if any
    height: int | None
    md5: str | None  # as published, lower-cased 32 hex digits, if any


@dataclass(frozen=True, slots=True)
class RejectedFrame:
    """A wanted camera whose object in the answer could not be used."""

    source_camera_id: str
    reason: str  # "no_trusted_capture_time" or "bad_image_url"


@dataclass(frozen=True, slots=True)
class FrameList:
    """What one list answer holds for the cameras we collect."""

    frames: tuple[FrameRecord, ...]  # usable frames of wanted cameras
    rejected: tuple[RejectedFrame, ...]  # wanted cameras whose object was not usable
    missing_camera_ids: tuple[str, ...]  # wanted cameras absent from the answer, sorted
    cameras_in_response: int  # camera objects in the answer (8 live, 90 in 2024)
    other_cameras: int  # readable objects of cameras we do not collect
    unreadable_objects: int  # objects with no readable camera id


@dataclass(frozen=True, slots=True)
class FrameResult:
    """How the work on one frame ended."""

    source_camera_id: str
    kind: str  # one of the kinds of PIPE-9
    # Short safe text (an HTTP-9 error, a class name, a reason, describe_exception).
    detail: str | None = None
    image_id: int | None = None  # traffic_images.id when a row was inserted or restored


class ImageSource(Protocol):
    """The one interface both sources sit behind."""

    name: str  # the api_collection_logs.source value

    def build_request(
        self, settings: Settings, *, at: datetime | None
    ) -> tuple[str, dict[str, str], dict[str, str]]:
        """Return (url, params, headers). Raises ValueError when 'at' is not supported."""
        ...

    def parse(
        self,
        payload: Any,
        *,
        wanted_camera_ids: Collection[str],
        allowed_image_hosts: Collection[str],
        now: datetime,
    ) -> FrameList:
        """Turn the decoded JSON into a FrameList. Raises ResponseShapeError."""
        ...


# ---------------------------------------------------------------------
# Reading single values out of an answer
# ---------------------------------------------------------------------
def _read_camera_id(value: object) -> str | None:
    """Return a camera id as text, or None when the value cannot be one (IMG-4)."""
    # bool is tested first: in Python True is also an int.
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        try:
            text = str(value)
        except ValueError:
            return None  # a number with thousands of digits
    elif isinstance(value, str):
        text = value.strip()
    else:
        return None
    return text if CAMERA_ID_PATTERN.fullmatch(text) is not None else None


def _not_too_far_ahead(captured_at: datetime, now: datetime) -> bool:
    """True when a capture time is not later than now plus the tolerance (IMG-6 e)."""
    return captured_at <= now + timedelta(seconds=CAPTURE_TIME_FUTURE_TOLERANCE_SECONDS)


def _trusted_capture_time(value: object, now: datetime) -> datetime | None:
    """Return the capture time in UTC when it can be trusted, else None (IMG-6).

    Trusted means: the value is a text, it parses as an ISO 8601 time, it
    carries a UTC offset (the zone is never guessed), it converts to UTC, and
    it is not more than the tolerance in the future. There is no lower bound:
    an old capture time is a true fact (a feed that stands still, a back-fill).
    """
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None:
            # A text without an offset parses into a time without a zone.
            return None
        # OverflowError: a date at the very edge of the calendar, such as
        # 0001-01-01T00:00:00+08:00, cannot be moved to UTC.
        captured_at = parsed.astimezone(UTC)
        if not _not_too_far_ahead(captured_at, now):
            return None
    except (ValueError, TypeError, OverflowError):
        return None
    return captured_at


def _finite_number(value: object) -> float | None:
    """Return a JSON number as a float, or None for anything else (bool, text, NaN)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None  # an integer too large for a float
    return number if math.isfinite(number) else None


def _coordinates(latitude: object, longitude: object) -> tuple[float | None, float | None]:
    """Return both coordinates as floats, or (None, None) when either is not a number."""
    first = _finite_number(latitude)
    second = _finite_number(longitude)
    if first is None or second is None:
        return None, None
    return first, second


def _positive_int(value: object) -> int | None:
    """Return a published width or height, or None when it is not a usable whole number."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 < value <= _MAX_STORED_SIDE else None


def _image_metadata(value: object) -> tuple[int | None, int | None, str | None]:
    """Return (width, height, md5) as published; each is None when absent or malformed (IMG-9)."""
    if not isinstance(value, dict):
        return None, None, None
    width = _positive_int(value.get("width"))
    height = _positive_int(value.get("height"))
    md5 = value.get("md5")
    if isinstance(md5, str) and _MD5_PATTERN.fullmatch(md5) is not None:
        return width, height, md5.lower()
    return width, height, None


def _usable_image_url(value: object, allowed_image_hosts: Collection[str]) -> str | None:
    """Return the image link when it may be downloaded and stored, else None (IMG-8)."""
    if not isinstance(value, str):
        return None
    if http_client.check_download_url(value, allowed_image_hosts) is not None:
        return None
    try:
        if len(http_client.strip_query(value)) > _SOURCE_URL_MAX_LENGTH:
            return None
    except ValueError:
        return None
    return value


# ---------------------------------------------------------------------
# The two parsers
# ---------------------------------------------------------------------
def _build_frame_list(
    camera_objects: list[Any],
    *,
    id_key: str,
    wanted_camera_ids: Collection[str],
    read_frame: Callable[[str, dict[str, Any]], FrameRecord | RejectedFrame],
) -> FrameList:
    """Sort the camera objects of an answer into frames, rejected, missing and the counts."""
    wanted = frozenset(wanted_camera_ids)
    frames: list[FrameRecord] = []
    rejected: list[RejectedFrame] = []
    seen: set[tuple[str, datetime]] = set()
    other_cameras = 0
    unreadable_objects = 0

    for camera_object in camera_objects:
        if not isinstance(camera_object, dict):
            unreadable_objects += 1
            continue
        camera_id = _read_camera_id(camera_object.get(id_key))
        if camera_id is None:
            unreadable_objects += 1
            continue
        if camera_id not in wanted:
            # A camera we do not collect. Counted and skipped BEFORE its
            # timestamp or link is looked at (IMG-10).
            other_cameras += 1
            continue
        outcome = read_frame(camera_id, camera_object)
        if isinstance(outcome, RejectedFrame):
            rejected.append(outcome)
            continue
        # The same camera with the same capture time twice: kept once.
        frame_key = (outcome.source_camera_id, outcome.captured_at)
        if frame_key not in seen:
            seen.add(frame_key)
            frames.append(outcome)

    found = {frame.source_camera_id for frame in frames} | {
        item.source_camera_id for item in rejected
    }
    return FrameList(
        frames=tuple(frames),
        rejected=tuple(rejected),
        missing_camera_ids=tuple(sorted(wanted - found)),
        cameras_in_response=len(camera_objects),
        other_cameras=other_cameras,
        unreadable_objects=unreadable_objects,
    )


def parse_datagovsg_frames(
    payload: Any,
    *,
    wanted_camera_ids: Collection[str],
    allowed_image_hosts: Collection[str],
    now: datetime,
) -> FrameList:
    """Turn a data.gov.sg answer into a FrameList. Raises ResponseShapeError (IMG-3 to IMG-11)."""
    if not isinstance(payload, dict):
        raise ResponseShapeError("not an object")
    items = payload.get("items")
    if not isinstance(items, list):
        raise ResponseShapeError("items missing")
    if not items:
        raise ResponseShapeError("items empty")
    camera_objects: list[Any] = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("cameras"), list):
            raise ResponseShapeError("cameras missing")
        camera_objects.extend(item["cameras"])

    def read_frame(camera_id: str, camera_object: dict[str, Any]) -> FrameRecord | RejectedFrame:
        # Only the camera's OWN "timestamp" is the capture time. Never the
        # snapshot-level one, never a header, never the time of the request.
        captured_at = _trusted_capture_time(camera_object.get("timestamp"), now)
        if captured_at is None:
            return RejectedFrame(camera_id, _REJECT_NO_CAPTURE_TIME)
        image_url = _usable_image_url(camera_object.get("image"), allowed_image_hosts)
        if image_url is None:
            return RejectedFrame(camera_id, _REJECT_BAD_IMAGE_URL)
        location = camera_object.get("location")
        if isinstance(location, dict):
            latitude, longitude = _coordinates(location.get("latitude"), location.get("longitude"))
        else:
            latitude, longitude = None, None
        width, height, md5 = _image_metadata(camera_object.get("image_metadata"))
        return FrameRecord(
            source=SOURCE_DATAGOVSG,
            source_camera_id=camera_id,
            captured_at=captured_at,
            image_url=image_url,
            latitude=latitude,
            longitude=longitude,
            width=width,
            height=height,
            md5=md5,
        )

    return _build_frame_list(
        camera_objects,
        id_key="camera_id",
        wanted_camera_ids=wanted_camera_ids,
        read_frame=read_frame,
    )


def datamall_capture_time(image_link: str) -> datetime | None:
    """Return the trusted capture time carried by a DataMall ImageLink, or None.
    Phase 4: ALWAYS None (IMG-17)."""
    # DataMall has no timestamp field. Whether its ImageLink carries a capture
    # time that can be relied on has not been verified: no answer has been
    # seen, because that needs a key. So no rule is written here, and every
    # DataMall frame is rejected. This function is the ONE place to change
    # after the first authenticated call, together with a real fixture.
    return None


def _datamall_trusted_time(image_link: object, now: datetime) -> datetime | None:
    """Return the capture time of a DataMall frame in UTC when it can be trusted, else None.

    The time comes from datamall_capture_time and from nothing else. It must
    carry a UTC offset and must not be more than the tolerance in the future,
    the same rules as for the mirror (IMG-6).
    """
    if not isinstance(image_link, str):
        return None
    value = datamall_capture_time(image_link)
    if value is None:
        return None
    try:
        if value.utcoffset() is None:
            return None
        captured_at = value.astimezone(UTC)
        if not _not_too_far_ahead(captured_at, now):
            return None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return captured_at


def parse_datamall_frames(
    payload: Any,
    *,
    wanted_camera_ids: Collection[str],
    allowed_image_hosts: Collection[str],
    now: datetime,
) -> FrameList:
    """Turn a DataMall answer into a FrameList. Raises ResponseShapeError (IMG-15).

    The JSON envelope of DataMall is not verified, so any envelope that holds
    a list is accepted: a bare list, or an object whose first list value is
    the camera list.
    """
    if isinstance(payload, list):
        camera_objects = payload
    elif isinstance(payload, dict):
        lists = [value for value in payload.values() if isinstance(value, list)]
        if not lists:
            raise ResponseShapeError("camera list missing")
        camera_objects = lists[0]
    else:
        raise ResponseShapeError("camera list missing")

    def read_frame(camera_id: str, camera_object: dict[str, Any]) -> FrameRecord | RejectedFrame:
        image_link = camera_object.get("ImageLink")
        captured_at = _datamall_trusted_time(image_link, now)
        if captured_at is None:
            return RejectedFrame(camera_id, _REJECT_NO_CAPTURE_TIME)
        image_url = _usable_image_url(image_link, allowed_image_hosts)
        if image_url is None:
            return RejectedFrame(camera_id, _REJECT_BAD_IMAGE_URL)
        latitude, longitude = _coordinates(
            camera_object.get("Latitude"), camera_object.get("Longitude")
        )
        return FrameRecord(
            source=SOURCE_LTA_DATAMALL,
            source_camera_id=camera_id,
            captured_at=captured_at,
            image_url=image_url,
            latitude=latitude,
            longitude=longitude,
            # DataMall publishes no size and no MD5.
            width=None,
            height=None,
            md5=None,
        )

    return _build_frame_list(
        camera_objects,
        id_key="CameraID",
        wanted_camera_ids=wanted_camera_ids,
        read_frame=read_frame,
    )


# ---------------------------------------------------------------------
# The two sources behind one interface
# ---------------------------------------------------------------------
class DataGovSgSource:
    """The data.gov.sg mirror (IMG-12)."""

    name: str = SOURCE_DATAGOVSG

    def build_request(
        self, settings: Settings, *, at: datetime | None
    ) -> tuple[str, dict[str, str], dict[str, str]]:
        """Return (url, params, headers). 'at' asks for the snapshot of a past moment."""
        params: dict[str, str] = {}
        if at is not None:
            if at.utcoffset() is None:
                raise ValueError("'at' must be timezone-aware")
            # Singapore local time without an offset, as the source documents
            # it: YYYY-MM-DDTHH:MM:SS.
            local = at.astimezone(SINGAPORE).replace(tzinfo=None)
            params["date_time"] = local.isoformat(timespec="seconds")
        headers: dict[str, str] = {}
        key = settings.data_gov_sg_api_key.get_secret_value().strip()
        if key:
            headers[DATAGOVSG_KEY_HEADER] = key
        return DATAGOVSG_URL, params, headers

    def parse(
        self,
        payload: Any,
        *,
        wanted_camera_ids: Collection[str],
        allowed_image_hosts: Collection[str],
        now: datetime,
    ) -> FrameList:
        """Turn the decoded JSON into a FrameList. Raises ResponseShapeError."""
        return parse_datagovsg_frames(
            payload,
            wanted_camera_ids=wanted_camera_ids,
            allowed_image_hosts=allowed_image_hosts,
            now=now,
        )


class DataMallSource:
    """LTA DataMall Traffic-Imagesv2 (IMG-13 to IMG-17). Its answer body is unverified."""

    name: str = SOURCE_LTA_DATAMALL

    def build_request(
        self, settings: Settings, *, at: datetime | None
    ) -> tuple[str, dict[str, str], dict[str, str]]:
        """Return (url, params, headers): the ONE header AccountKey and no parameter."""
        if at is not None:
            raise ValueError("LTA DataMall has no history: 'at' is not supported")
        key = settings.lta_account_key.get_secret_value().strip()
        return DATAMALL_URL, {}, {DATAMALL_KEY_HEADER: key}

    def parse(
        self,
        payload: Any,
        *,
        wanted_camera_ids: Collection[str],
        allowed_image_hosts: Collection[str],
        now: datetime,
    ) -> FrameList:
        """Turn the decoded JSON into a FrameList. Raises ResponseShapeError."""
        return parse_datamall_frames(
            payload,
            wanted_camera_ids=wanted_camera_ids,
            allowed_image_hosts=allowed_image_hosts,
            now=now,
        )


_SOURCES: Final[dict[str, ImageSource]] = {
    SOURCE_DATAGOVSG: DataGovSgSource(),
    SOURCE_LTA_DATAMALL: DataMallSource(),
}


def get_image_source(name: str) -> ImageSource:
    """Return the source object for "datagovsg" or "lta_datamall"; ValueError otherwise."""
    source = _SOURCES.get(name) if isinstance(name, str) else None
    if source is None:
        raise ValueError("unknown image source; expected datagovsg or lta_datamall")
    return source


def image_sources_in_order(settings: Settings) -> tuple[str, ...]:
    """("lta_datamall", "datagovsg") when TRAFFIC_IMAGE_SOURCE is lta_datamall, else
    ("datagovsg",)."""
    if settings.traffic_image_source == SOURCE_LTA_DATAMALL:
        # DataMall first; the mirror is the fallback when the DataMall run fails.
        return (SOURCE_LTA_DATAMALL, SOURCE_DATAGOVSG)
    return (SOURCE_DATAGOVSG,)


# ---------------------------------------------------------------------
# The list call
# ---------------------------------------------------------------------
def load_wanted_cameras(session_factory: SessionFactory) -> list[CameraRef]:
    """Read the active cameras (ordered by id) in a session of its own; plain values."""
    with session_factory() as session:
        rows = cameras_repo.list_active_cameras(session)
        # Copied into plain values while the session is open, so nothing
        # below depends on a database object.
        return [CameraRef(id=row.id, source_camera_id=row.source_camera_id) for row in rows]


def fetch_frame_list(
    client: httpx.Client,
    settings: Settings,
    *,
    source: str,
    wanted_camera_ids: Collection[str],
    at: datetime | None = None,
    deadline: Deadline | None = None,
    sleep: Sleep = time.sleep,
    now: UtcNow = http_client.utc_now,
) -> tuple[HttpResult, FrameList | None, str | None]:
    """One list call. Returns (http result, frame list or None, failure text or None)."""
    image_source = get_image_source(source)
    url, params, headers = image_source.build_request(settings, at=at)
    result = http_client.fetch(
        client,
        url,
        params=params or None,
        headers=headers or None,
        policy=http_client.policy_from_settings(settings),
        max_bytes=http_client.MAX_JSON_BYTES,
        deadline=deadline,
        sleep=sleep,
        now=now,
    )
    if not result.ok:
        return result, None, f"list call failed: {result.error}"
    try:
        payload = result.json()
    except ValueError:
        return result, None, "list call failed: invalid JSON"
    try:
        frame_list = image_source.parse(
            payload,
            wanted_camera_ids=wanted_camera_ids,
            allowed_image_hosts=settings.image_download_hosts_list,
            now=now(),
        )
    except ResponseShapeError as error:
        return result, None, f"list call failed: invalid response: {error.reason}"
    return result, frame_list, None


# ---------------------------------------------------------------------
# One frame
# ---------------------------------------------------------------------
def _delete_file_quietly(storage_root: Path, key: str, camera_id: str) -> None:
    """Delete a file this run saved and that no row names. A failure is logged, not raised."""
    try:
        image_storage.delete_image(storage_root, key)
    except (OSError, ValueError) as exc:
        logger.warning(
            "camera %s: a saved file that no row names could not be deleted (%s)",
            camera_id,
            type(exc).__name__,
        )


def _settle_file_after_database_error(
    session_factory: SessionFactory, storage_root: Path, key: str, camera_id: str
) -> None:
    """Decide what happens to a saved file whose row could not be written (PIPE-7).

    Asked in a NEW session: does a row name this file? No: the file is
    deleted. Yes: it stays (the commit reached the server although its answer
    was lost, or another process stored the frame). The question itself fails
    (the database is down): the file is KEPT. A file is never deleted on an
    unknown state.
    """
    try:
        with session_factory() as session:
            in_use = traffic_images_repo.storage_path_in_use(session, storage_path=key)
    except SQLAlchemyError as exc:
        logger.warning(
            "camera %s: the saved file is kept, because the database could not say "
            "whether a row names it (%s)",
            camera_id,
            describe_exception(exc),
        )
        return
    if not in_use:
        _delete_file_quietly(storage_root, key, camera_id)


def _insert_row_without_file(
    session_factory: SessionFactory,
    *,
    camera: CameraRef,
    frame: FrameRecord,
    source_url: str,
    log_id: int,
    content_md5: str,
    width: int,
    height: int,
    file_size_bytes: int | None,
) -> FrameResult:
    """Insert the 'duplicate' row of a stalled camera in a session of its own, committed."""
    try:
        with session_factory() as session:
            image_id = traffic_images_repo.insert_frame(
                session,
                camera_id=camera.id,
                captured_at=frame.captured_at,
                source_url=source_url,
                storage_path=None,
                content_md5=content_md5,
                width=width,
                height=height,
                file_size_bytes=file_size_bytes,
                status="duplicate",
                collection_log_id=log_id,
            )
            session.commit()
    except SQLAlchemyError as exc:
        return FrameResult(
            camera.source_camera_id, "database_failed", detail=describe_exception(exc)
        )
    if image_id is None:
        # Another process stored this frame in the meantime.
        return FrameResult(camera.source_camera_id, "already_stored")
    return FrameResult(camera.source_camera_id, "duplicate", image_id=image_id)


def _save_file(storage_root: Path, camera: CameraRef, frame: FrameRecord, data: bytes) -> str:
    """Save the bytes under the key of this frame and return the key. May raise.

    The camera id in the key is the one of the cameras ROW, and the time is
    formatted by our own code: nothing from the answer becomes a path (STO-8).
    """
    key = image_storage.build_storage_key(camera.source_camera_id, frame.captured_at)
    image_storage.save_image(storage_root, key, data)
    return key


def process_frame(
    client: httpx.Client,
    session_factory: SessionFactory,
    settings: Settings,
    *,
    frame: FrameRecord,
    camera: CameraRef,
    log_id: int,
    storage_root: Path,
    refetch_expired: bool = False,
    deadline: Deadline | None = None,
    sleep: Sleep = time.sleep,
    now: UtcNow = http_client.utc_now,
) -> tuple[FrameResult, HttpResult | None]:
    """Do everything for one frame (section 7.1). 'deadline' is the deadline of THIS
    frame (PIPE-4). The HttpResult is the download, if one was made."""
    camera_id = camera.source_camera_id

    # PIPE-3. One short read session, closed before any download: is this
    # frame stored already, and what was the camera's previous picture?
    with session_factory() as session:
        existing = traffic_images_repo.get_frame(
            session, camera_id=camera.id, captured_at=frame.captured_at
        )
        if existing is not None:
            existing_id: int | None = existing.id
            existing_status: str | None = existing.status
            existing_md5: str | None = existing.content_md5
            previous_md5: str | None = None
        else:
            existing_id, existing_status, existing_md5 = None, None, None
            previous_md5 = traffic_images_repo.previous_frame_md5(
                session, camera_id=camera.id, before=frame.captured_at
            )

    restoring = False
    if existing_id is not None:
        # An 'expired' row is a frame whose file was lost before it was
        # analysed. Only the back-fill fetches such a frame again.
        if not (refetch_expired and existing_status == "expired"):
            return FrameResult(camera_id, "already_stored"), None
        restoring = True

    # The link is checked once more before it is used or stored (HTTP-12).
    allowed_hosts = settings.image_download_hosts_list
    if http_client.check_download_url(frame.image_url, allowed_hosts) is not None:
        return FrameResult(camera_id, "download_failed", detail="host not allowed"), None
    source_url = http_client.strip_query(frame.image_url)

    # PIPE-3, second part. The source published the MD5 and the size, and the
    # MD5 equals the camera's previous picture: the camera stands still. The
    # row is written WITHOUT a download.
    if (
        not restoring
        and frame.md5 is not None
        and frame.width is not None
        and frame.height is not None
        and previous_md5 is not None
        and frame.md5 == previous_md5
    ):
        result = _insert_row_without_file(
            session_factory,
            camera=camera,
            frame=frame,
            source_url=source_url,
            log_id=log_id,
            content_md5=frame.md5,
            width=frame.width,
            height=frame.height,
            file_size_bytes=None,
        )
        return result, None

    # PIPE-4. The download, inside the time share of this frame. No database
    # session is open while it runs.
    download = http_client.fetch(
        client,
        frame.image_url,
        policy=http_client.policy_from_settings(settings),
        max_bytes=settings.image_max_bytes,
        deadline=deadline,
        allowed_hosts=settings.image_download_hosts_list,
        sleep=sleep,
        now=now,
    )
    if not download.ok:
        return FrameResult(camera_id, "download_failed", detail=download.error), download

    # PIPE-5. Check the bytes: empty, the MD5, then the picture itself.
    data = download.content
    if not data:
        return FrameResult(camera_id, "download_failed", detail="empty body"), download
    real_md5 = image_checks.md5_hex(data)
    if frame.md5 is not None and real_md5 != frame.md5:
        # These are not the bytes the source published. Nothing is kept; the
        # next poll tries again.
        return FrameResult(camera_id, "md5_mismatch", detail="differs from metadata"), download
    check = image_checks.inspect_jpeg(data, max_pixels=settings.image_max_pixels)

    if restoring:
        result = _restore_expired(
            session_factory,
            storage_root=storage_root,
            camera=camera,
            frame=frame,
            image_id=existing_id,
            row_md5=existing_md5,
            data=data,
            real_md5=real_md5,
            check=check,
        )
        return result, download

    # PIPE-6. What the checked bytes become: exactly one of four cases.
    detail: str | None = None
    if not check.ok:
        # Case 1: the picture check failed. Always 'invalid', whatever the MD5 is.
        status = "invalid"
        detail = check.reason
    elif (
        previous_md5 is not None
        and real_md5 == previous_md5
        and check.width is not None
        and check.height is not None
    ):
        # Case 2: a good picture that equals the previous one (a stalled camera
        # whose MD5 was not published). A 'duplicate' row; the file is not kept.
        result = _insert_row_without_file(
            session_factory,
            camera=camera,
            frame=frame,
            source_url=source_url,
            log_id=log_id,
            content_md5=real_md5,
            width=check.width,
            height=check.height,
            file_size_bytes=len(data),
        )
        return result, download
    elif (
        frame.width is not None
        and frame.height is not None
        and (check.width, check.height) != (frame.width, frame.height)
    ):
        # Case 3: the real size differs from the published one.
        status = "invalid"
        detail = "size differs from metadata"
    else:
        # Case 4: a good new picture, waiting for the detector.
        status = "pending"

    # PIPE-7. The file first, then the row.
    try:
        key = _save_file(storage_root, camera, frame, data)
    except (OSError, ValueError) as exc:
        # Only the class name: the message of an OSError contains the path.
        return FrameResult(camera_id, "save_failed", detail=type(exc).__name__), download

    other_row_path: str | None = None
    try:
        with session_factory() as session:
            image_id = traffic_images_repo.insert_frame(
                session,
                camera_id=camera.id,
                captured_at=frame.captured_at,
                source_url=source_url,
                storage_path=key,
                content_md5=real_md5,
                width=check.width,
                height=check.height,
                file_size_bytes=len(data),
                status=status,
                collection_log_id=log_id,
            )
            if image_id is None:
                # Another process stored the same frame in the meantime. Its
                # row is read in the same session.
                other_row = traffic_images_repo.get_frame(
                    session, camera_id=camera.id, captured_at=frame.captured_at
                )
                other_row_path = other_row.storage_path if other_row is not None else None
            session.commit()
    except SQLAlchemyError as exc:
        _settle_file_after_database_error(session_factory, storage_root, key, camera_id)
        return (
            FrameResult(camera_id, "database_failed", detail=describe_exception(exc)),
            download,
        )

    if image_id is None:
        # The file stays when that row names it (same key: it is the same
        # frame). Otherwise our copy has no row and is removed.
        if other_row_path != key:
            _delete_file_quietly(storage_root, key, camera_id)
        return FrameResult(camera_id, "already_stored"), download
    kind = "stored" if status == "pending" else "invalid"
    return FrameResult(camera_id, kind, detail=detail, image_id=image_id), download


def _restore_expired(
    session_factory: SessionFactory,
    *,
    storage_root: Path,
    camera: CameraRef,
    frame: FrameRecord,
    image_id: int | None,
    row_md5: str | None,
    data: bytes,
    real_md5: str,
    check: image_checks.ImageCheck,
) -> FrameResult:
    """Give an 'expired' row its file back (PIPE-8, back-fill only).

    The file is kept only when its MD5 equals the row's content_md5 and the
    picture check passes. Otherwise nothing is saved and the row is not touched.
    """
    camera_id = camera.source_camera_id
    if image_id is None or real_md5 != row_md5:
        return FrameResult(camera_id, "md5_mismatch", detail="differs from the stored row")
    if not check.ok:
        return FrameResult(camera_id, "md5_mismatch", detail=check.reason)

    try:
        key = _save_file(storage_root, camera, frame, data)
    except (OSError, ValueError) as exc:
        return FrameResult(camera_id, "save_failed", detail=type(exc).__name__)

    try:
        with session_factory() as session:
            restored = traffic_images_repo.restore_expired_frame(
                session, image_id=image_id, storage_path=key
            )
            session.commit()
    except SQLAlchemyError as exc:
        _settle_file_after_database_error(session_factory, storage_root, key, camera_id)
        return FrameResult(camera_id, "database_failed", detail=describe_exception(exc))

    if not restored:
        # The row is not 'expired' any more: another process restored it a
        # moment ago. The file stays only if a row names it.
        _settle_file_after_database_error(session_factory, storage_root, key, camera_id)
        return FrameResult(camera_id, "already_stored")
    return FrameResult(camera_id, "restored", image_id=image_id)


# ---------------------------------------------------------------------
# One run
# ---------------------------------------------------------------------
def _ids(results: Iterable[FrameResult]) -> str:
    """Camera ids, sorted and joined: "2701, 4713"."""
    return ", ".join(sorted(result.source_camera_id for result in results))


def _ids_with_detail(results: Iterable[FrameResult]) -> str:
    """Camera ids with their detail, sorted and joined: "2701 (http 503), 4713 (empty body)"."""
    ordered = sorted(results, key=lambda result: (result.source_camera_id, result.detail or ""))
    return ", ".join(f"{result.source_camera_id} ({result.detail})" for result in ordered)


def _build_message(frame_list: FrameList, results: list[FrameResult]) -> str | None:
    """The error_message of a run (PIPE-13), or None when there is nothing to say."""

    def of_kind(kind: str, detail: str | None = None) -> list[FrameResult]:
        return [
            result
            for result in results
            if result.kind == kind and (detail is None or result.detail == detail)
        ]

    parts: list[str] = []
    if frame_list.missing_camera_ids:
        parts.append("missing: " + ", ".join(sorted(frame_list.missing_camera_ids)))
    if frame_list.rejected:
        ordered = sorted(frame_list.rejected, key=lambda item: (item.source_camera_id, item.reason))
        parts.append(
            "rejected: " + ", ".join(f"{item.source_camera_id} ({item.reason})" for item in ordered)
        )
    for label, kind in (
        ("invalid", "invalid"),
        ("download failed", "download_failed"),
    ):
        if of_kind(kind):
            parts.append(f"{label}: {_ids_with_detail(of_kind(kind))}")
    if of_kind("md5_mismatch"):
        parts.append("md5 mismatch: " + _ids(of_kind("md5_mismatch")))
    for label, kind in (
        ("not saved", "save_failed"),
        ("database error", "database_failed"),
        ("error", "error"),
    ):
        if of_kind(kind):
            parts.append(f"{label}: {_ids_with_detail(of_kind(kind))}")
    for label, detail in (
        ("abandoned at deadline", "deadline"),
        ("abandoned after rate limit", "rate limit"),
        ("abandoned after server error", "server error"),
    ):
        if of_kind("abandoned", detail):
            parts.append(f"{label}: {_ids(of_kind('abandoned', detail))}")
    return "; ".join(parts) if parts else None


def _run_status(frame_list: FrameList, results: list[FrameResult]) -> RunStatus:
    """The status of a run whose list call worked (PIPE-11)."""
    ok_count = sum(1 for result in results if result.kind in OK_FRAME_KINDS)
    real_failures = sum(
        1 for result in results if result.kind not in OK_FRAME_KINDS and result.kind != "abandoned"
    )
    if not frame_list.missing_camera_ids and not frame_list.rejected and ok_count == len(results):
        return "success"
    if ok_count == 0 and (not results or real_failures > 0):
        # Nothing usable: every wanted camera was missing or rejected, or at
        # least one frame really failed and none worked.
        return "failed"
    # Something usable and something not. Also: frames that were all
    # abandoned at the deadline (the next poll fetches them).
    return "partial"


def _collect(
    client: httpx.Client,
    session_factory: SessionFactory,
    settings: Settings,
    *,
    tally: CallTally,
    source: str,
    log_id: int,
    storage_root: Path,
    deadline: Deadline | None,
    at: datetime | None,
    refetch_expired: bool,
    stop_after_server_error: bool,
    sleep: Sleep,
    now: UtcNow,
) -> RunOutcome:
    """The work of collect_images. The caller catches what this function did not foresee."""
    # PIPE-1. The cameras come from the table, at the start of every run.
    try:
        cameras = load_wanted_cameras(session_factory)
    except SQLAlchemyError as exc:
        return collection_runs.failed_outcome(
            "cameras could not be read: " + describe_exception(exc)
        )
    if not cameras:
        return collection_runs.failed_outcome("no active camera")
    camera_by_source_id = {camera.source_camera_id: camera for camera in cameras}

    # ONE list call.
    try:
        list_result, frame_list, failure = fetch_frame_list(
            client,
            settings,
            source=source,
            wanted_camera_ids=frozenset(camera_by_source_id),
            at=at,
            deadline=deadline,
            sleep=sleep,
            now=now,
        )
    except ValueError:
        # An unknown source name, or a past moment asked from a source that
        # has no history. Nothing was sent.
        return collection_runs.failed_outcome("list call failed: request could not be built")
    tally.add(list_result)
    if frame_list is None:
        return collection_runs.failed_outcome(failure or "list call failed", tally=tally)

    if frame_list.rejected:
        # A rejected frame is never stored. It is named here and in the log row.
        logger.info(
            "%s: %d frame(s) rejected and not stored: %s",
            source,
            len(frame_list.rejected),
            ", ".join(
                f"{item.source_camera_id} ({item.reason})"
                for item in sorted(
                    frame_list.rejected, key=lambda item: (item.source_camera_id, item.reason)
                )
            ),
        )

    # PIPE-2. Oldest first, one frame at a time.
    frames = sorted(
        frame_list.frames, key=lambda frame: (frame.captured_at, frame.source_camera_id)
    )
    results: list[FrameResult] = []
    stop_detail: str | None = None  # set once; every later frame is abandoned
    for index, frame in enumerate(frames):
        camera_id = frame.source_camera_id
        if stop_detail is None and deadline is not None and deadline.expired():
            stop_detail = "deadline"  # PIPE-10 (also: the worker was asked to stop)
        if stop_detail is not None:
            results.append(FrameResult(camera_id, "abandoned", detail=stop_detail))
            continue

        # PIPE-4. Each frame gets an equal share of the time that is left,
        # so one download that hangs cannot use up the whole run.
        frame_deadline: Deadline | None = None
        if deadline is not None:
            frames_left = len(frames) - index
            frame_deadline = deadline.limited(
                max(MIN_FRAME_SECONDS, deadline.remaining() / frames_left)
            )

        download: HttpResult | None = None
        try:
            result, download = process_frame(
                client,
                session_factory,
                settings,
                frame=frame,
                camera=camera_by_source_id[camera_id],
                log_id=log_id,
                storage_root=storage_root,
                refetch_expired=refetch_expired,
                deadline=frame_deadline,
                sleep=sleep,
                now=now,
            )
        except SQLAlchemyError as exc:
            # PIPE-17. For example the read session of PIPE-3 failed.
            result = FrameResult(camera_id, "database_failed", detail=describe_exception(exc))
        except Exception as exc:
            # PIPE-17. One frame cannot end the run. Class name only.
            logger.error(
                "camera %s: the frame failed with an unexpected error (%s)",
                camera_id,
                describe_exception(exc),
            )
            result = FrameResult(camera_id, "error", detail=describe_exception(exc))
        results.append(result)
        logger.debug("camera %s: frame result %s", camera_id, result.kind)

        if download is not None:
            tally.add(download)
            status_code = download.status_code
            # PIPE-16. The image host asked for fewer requests: no later
            # frame of this run is requested.
            if status_code == 429:
                stop_detail = "rate limit"
            elif stop_after_server_error and status_code is not None and 500 <= status_code <= 599:
                stop_detail = "server error"  # the back-fill backs off (BF-10)

    # PIPE-11 to PIPE-13. Everything below is built from the frame results.
    status = _run_status(frame_list, results)
    return RunOutcome(
        status=status,
        records_fetched=len(frame_list.frames) + len(frame_list.rejected),
        records_inserted=sum(1 for result in results if result.kind in _INSERTED_KINDS),
        attempt_count=tally.attempt_count,
        http_status=tally.http_status,
        error_message=_build_message(frame_list, results),
    )


def collect_images(
    client: httpx.Client,
    session_factory: SessionFactory,
    settings: Settings,
    *,
    source: str,
    log_id: int,
    storage_root: Path,
    deadline: Deadline | None = None,
    at: datetime | None = None,
    refetch_expired: bool = False,
    stop_after_server_error: bool = False,
    sleep: Sleep = time.sleep,
    now: UtcNow = http_client.utc_now,
) -> RunOutcome:
    """One collection run for one source: list call, then every frame. Never raises an
    Exception: what it can foresee comes back in the RunOutcome, and a surprise inside
    one frame becomes that frame's result (PIPE-17). The scheduled job hands it to
    run_logged as the work of a run; the back-fill calls it once per moment (BF-7)."""
    tally = CallTally()
    try:
        return _collect(
            client,
            session_factory,
            settings,
            tally=tally,
            source=source,
            log_id=log_id,
            storage_root=storage_root,
            deadline=deadline,
            at=at,
            refetch_expired=refetch_expired,
            stop_after_server_error=stop_after_server_error,
            sleep=sleep,
            now=now,
        )
    except Exception as exc:
        # Something outside the frames that nobody foresaw (a bug). The run
        # ends as failed; Ctrl+C is not an Exception and is not caught here.
        logger.error("the image run failed with an unexpected error (%s)", describe_exception(exc))
        return collection_runs.failed_outcome(
            "unexpected error: " + describe_exception(exc), tally=tally
        )
