"""The local labelling page: a person draws the vehicle boxes of label-pool frames.

python -m app.cvtools.labelling serve [--labeller TEXT] [--relabel] [--manifest-dir DIR]
then open http://127.0.0.1:8765/ (the port is LABEL_PAGE_PORT).

What it is (contract section 10):

- A separate, small web app, never part of the API. It listens on 127.0.0.1
  only, so no other computer can reach it, and it answers only requests whose
  Host header names 127.0.0.1 or localhost with its own port (protection
  against "DNS rebinding", where a web page makes the browser talk to a local
  server under another name). A request sent by a page of another site
  (another Origin header) is refused too.
- It lists the frames of the label pool (LABEL_POOL_DIR), never the image
  store. Only frames of cameras with a CONFIRMED region can be labelled: the
  labelling rule is "every vehicle whose bottom-centre lies in a confirmed
  region" (ml_plan section 4).
- The picture is the full frame with everything outside the confirmed
  regions DIMMED, not hidden, so a vehicle crossing the region edge can be
  seen whole and its box placed on its real ground contact.
- Labels are files: labels/<name>.json (the source of truth) and
  labels/<name>.txt (YOLO format, written from the JSON). The database is only
  read, to learn the confirmed regions.
- It never shows, computes or loads a detector result: a model's suggestion
  would bias the person (LBL-10). This module imports nothing of the detector.
- Relabel mode (--relabel) shows done frames again, in a fixed order and
  WITHOUT the first label, and writes labels/<name>.relabel.json only. The
  agreement of the two labels is measured by python -m app.cvtools.dataset
  agreement.
- A frame of a frozen evaluation manifest is read-only in label mode.

Every path is built from a name that matched the pool entry pattern over its
whole length; no other text from the browser ever becomes part of a path.
"""

import argparse
import hashlib
import io
import math
import os
import re
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Annotated, Any, Final, Literal, Self

import uvicorn
from fastapi import Body, FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from app.core import errors
from app.core.config import PROJECT_ROOT
from app.core.errors import AppError, NotFoundError, ValidationFailedError, describe_exception
from app.core.logging import get_logger
from app.cvtools import dataset, drawing
from app.ml import features, label_pool, safe_json
from app.ml import regions as region_models
from app.ml.features import Detection
from app.ml.label_pool import PoolEntry
from app.repositories import camera_regions as camera_regions_repo
from app.repositories import cameras as cameras_repo
from app.repositories import locations as locations_repo
from app.services.http_client import SessionFactory, UtcNow, utc_now
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    StartupRefused,
    check_label_pool_dir,
    prepare_cv_command,
    report_refusal,
)

logger = get_logger(__name__)

LABEL_FORMAT: Final[str] = "label_v1"
LABEL_CLASSES: Final[dict[int, str]] = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
MIN_BOX_PIXELS: Final[int] = 2
MAX_LABEL_BODY_BYTES: Final[int] = 1_000_000
# Sec-Fetch-Site values a browser sends for the page itself: its own requests
# (same-origin) and an address typed by the person (none). LBL-6a.
ALLOWED_FETCH_SITES: Final[frozenset[str]] = frozenset({"same-origin", "none"})
CONTENT_SECURITY_POLICY: Final[str] = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
)
LabelMode = Literal["label", "relabel"]
LabelStatus = Literal["none", "in_progress", "done"]

LABEL_PAGE_VERSION: Final[int] = 1
MAX_BOXES: Final[int] = 500
# --labeller: initials or a short name; no full name is needed (REG-8 style).
LABELLER_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9 ._-]{1,40}")
PAGE_FILE: Final[Path] = Path(__file__).resolve().parent / "static" / "labelling.html"
# PNG compression of the labelling view: fast, the page is local (LBL-4).
PNG_COMPRESS_LEVEL: Final[int] = 1
# The host the page listens on; a literal, never a setting (LBL-1).
LISTEN_HOST: Final[str] = "127.0.0.1"


@dataclass(frozen=True, slots=True)
class LabelRegion:
    """A confirmed, active region as the page and the label snapshot need it."""

    key: str  # regions.region_key(camera, name)
    camera_region_id: int
    name: str
    location_code: str  # locations.code
    direction: str
    polygon: tuple[tuple[float, float], ...]
    lane_axis: tuple[tuple[float, float], tuple[float, float]]

    def as_json(self) -> dict[str, Any]:
        """The region as plain JSON values (LBL-5)."""
        return {
            "key": self.key,
            "camera_region_id": int(self.camera_region_id),
            "name": self.name,
            "location_code": self.location_code,
            "direction": self.direction,
            "polygon": [[float(x), float(y)] for x, y in self.polygon],
            "lane_axis": [[float(x), float(y)] for x, y in self.lane_axis],
        }


RegionsProvider = Callable[[str], list[LabelRegion]]  # source camera id -> CONFIRMED active regions


# ---------------------------------------------------------------------
# The app's own errors (one error shape, app.core.errors)
# ---------------------------------------------------------------------
class NoConfirmedRegionError(AppError):
    """The frame's camera has no confirmed region, so it cannot be labelled yet (LBL-4)."""

    status_code = 409
    code = "no_confirmed_region"
    default_message = "This camera has no confirmed region yet, so its frames cannot be labelled."


class FrozenLabelError(AppError):
    """The frame belongs to a frozen evaluation manifest (LBL-12)."""

    status_code = 409
    code = "frozen"
    default_message = "this frame belongs to a frozen evaluation set; its label cannot change"


class ForbiddenHostError(AppError):
    """The request names another host or comes from another site (LBL-6)."""

    status_code = 403
    code = "forbidden_host"
    default_message = "This page answers only requests to 127.0.0.1 or localhost on its own port."


class PayloadTooLargeError(AppError):
    """A PUT without a Content-Length header or with one above MAX_LABEL_BODY_BYTES (LBL-1)."""

    status_code = 413
    code = "payload_too_large"
    default_message = "The request body is missing its length or is too large."


# ---------------------------------------------------------------------
# The request body of PUT /api/labels/{name} (LBL-7)
# ---------------------------------------------------------------------
class BoxIn(BaseModel):
    """One box drawn by the person: class and normalised corners x1, y1, x2, y2."""

    model_config = ConfigDict(extra="forbid")

    c: Literal[2, 3, 5, 7]
    b: tuple[float, float, float, float]

    @field_validator("b", mode="before")
    @classmethod
    def _refuse_bools(cls, value: object) -> object:
        """true and false are not coordinates."""
        if isinstance(value, (list, tuple)) and any(isinstance(item, bool) for item in value):
            raise ValueError("a coordinate must be a number")
        return value

    @model_validator(mode="after")
    def _check_corners(self) -> Self:
        """Coordinates from 0 to 1, finite, x2 > x1 and y2 > y1."""
        x1, y1, x2, y2 = self.b
        if not all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in self.b):
            raise ValueError("box coordinates must lie from 0 to 1")
        if x2 <= x1 or y2 <= y1:
            raise ValueError("a box needs x2 > x1 and y2 > y1")
        return self


class LabelIn(BaseModel):
    """What the page sends when it saves a label."""

    model_config = ConfigDict(extra="forbid")

    boxes: list[BoxIn] = Field(default_factory=list, max_length=MAX_BOXES)
    queue_reaches_upstream_edge: dict[str, StrictBool | None] = Field(default_factory=dict)
    congestion_by_eye: Literal["low", "medium", "high"] | None = None
    weather_by_eye: Literal["rain", "dry"] | None = None
    status: Literal["in_progress", "done"]


# ---------------------------------------------------------------------
# Paths (LBL-6)
# ---------------------------------------------------------------------
def _clean_name(name: object) -> str:
    """The name rebuilt from its matched parts; NotFoundError when it is not an entry name."""
    if not isinstance(name, str):
        raise NotFoundError()
    match = label_pool.ENTRY_NAME_PATTERN.fullmatch(name)
    if match is None:
        raise NotFoundError()
    return f"{match.group('camera')}_{match.group('date')}_{match.group('hour')}"


def _no_link_on_the_way(root: Path, parts: tuple[str, ...]) -> Path:
    """root / parts, where root is the RESOLVED pool folder; NotFoundError unless the path
    resolves to itself.

    So no symbolic link and no junction may lie anywhere between the pool
    folder and the file: a link that points to another file INSIDE the pool is
    refused too, not only one that leads out of it (LBL-6).
    """
    expected = root.joinpath(*parts)
    try:
        resolved = expected.resolve()
    except (OSError, RuntimeError):
        raise NotFoundError() from None
    if resolved != expected or not resolved.is_relative_to(root) or resolved == root:
        raise NotFoundError()
    return expected


def entry_files(pool_root: Path, name: str) -> tuple[Path, Path, Path, Path]:
    """(image, sidecar, label txt, label json) of a pool entry; NotFoundError for a name that
    is not an entry name, or a path that a link leads elsewhere, inside or outside the pool
    (LBL-6). The files may not exist."""
    clean = _clean_name(name)
    camera = clean.split("_", 1)[0]
    root = pool_root.resolve()
    images = (label_pool.IMAGES_FOLDER, camera)
    labels = (label_pool.LABELS_FOLDER,)
    return (
        _no_link_on_the_way(root, (*images, f"{clean}.jpg")),
        _no_link_on_the_way(root, (*images, f"{clean}.json")),
        _no_link_on_the_way(root, (*labels, f"{clean}.txt")),
        _no_link_on_the_way(root, (*labels, f"{clean}.json")),
    )


def relabel_file(pool_root: Path, name: str) -> Path:
    """labels/<name>.relabel.json, built and checked like the paths of entry_files (LBL-11)."""
    clean = _clean_name(name)
    return _no_link_on_the_way(
        pool_root.resolve(), (label_pool.LABELS_FOLDER, f"{clean}.relabel.json")
    )


def frozen_names(manifest_dir: Path) -> frozenset[str]:
    """The frame names of every manifest in manifest_dir with "frozen": true (LBL-12).

    An unreadable manifest is skipped with one WARNING naming its file name only.
    """
    names: set[str] = set()
    try:
        files = sorted(path for path in manifest_dir.glob("*.json") if path.is_file())
    except OSError:
        return frozenset()
    for path in files:
        try:
            data = safe_json.read_json_file(path)
        except safe_json.JsonFileError as error:
            logger.warning("manifest %s cannot be read: %s", path.name, error)
            continue
        if not isinstance(data, dict) or data.get("frozen") is not True:
            continue
        rows = data.get("frames")
        if not isinstance(rows, list):
            logger.warning("manifest %s has no frame list", path.name)
            continue
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("name"), str):
                names.add(row["name"])
    return frozenset(names)


def database_regions_provider(session_factory: SessionFactory) -> RegionsProvider:
    """A RegionsProvider that reads the active, CONFIRMED regions of a camera (LBL-2).

    Each call opens its own session and only reads; nothing is written.
    """

    def provide(source_camera_id: str) -> list[LabelRegion]:
        with session_factory() as session:
            camera = next(
                (
                    row
                    for row in cameras_repo.list_active_cameras(session)
                    if row.source_camera_id == source_camera_id
                ),
                None,
            )
            if camera is None:
                return []
            result: list[LabelRegion] = []
            rows = camera_regions_repo.list_regions(
                session, camera_id=camera.id, active_only=True, confirmed_only=True
            )
            for row in rows:
                try:
                    region = region_models.feature_region(row, source_camera_id=source_camera_id)
                except ValueError:
                    logger.warning("region %d has stored geometry that breaks the rules", row.id)
                    continue
                location = locations_repo.get_location_by_id(session, row.location_id)
                result.append(
                    LabelRegion(
                        key=region.key,
                        camera_region_id=region.id,
                        name=region.name,
                        location_code=location.code if location is not None else "",
                        direction=region.direction,
                        polygon=region.polygon,
                        lane_axis=region.lane_axis,
                    )
                )
            session.rollback()
            return result

    return provide


def write_label_file(path: Path, data: bytes) -> None:
    """Write one label file atomically, overwriting the old one (CV5-3)."""
    dataset.write_file_atomically(path, data, overwrite=True)


def _check_writable_target(path: Path) -> None:
    """A label file that exists must be a regular file and not a link, junction or other
    reparse point (checked on the path itself, never on a resolved one); its folder must
    be a real folder. NotFoundError otherwise."""
    if not label_pool.is_plain_item(path.parent, folder=True):
        raise NotFoundError()
    try:
        os.lstat(path)
    except FileNotFoundError:
        return
    if not label_pool.is_plain_item(path, folder=False):
        raise NotFoundError()


def _write_label_pair(json_path: Path, json_data: bytes, text_path: Path, text_data: bytes) -> None:
    """Write the YOLO text first and the label JSON (the record the status is read from)
    last. When the JSON cannot be written, the old text file is put back (or the new one
    removed), so the two files never disagree after a failed save."""
    old_text: bytes | None = None
    try:
        old_text = text_path.read_bytes()
    except FileNotFoundError:
        old_text = None
    write_label_file(text_path, text_data)
    try:
        write_label_file(json_path, json_data)
    except BaseException:
        try:
            if old_text is None:
                text_path.unlink(missing_ok=True)
            else:
                write_label_file(text_path, old_text)
        except OSError:
            logger.error("the label text file could not be put back after a failed save")
        raise


def _sha_order(name: str) -> str:
    """The fixed relabel order: sha256 of the name (LBL-11)."""
    return hashlib.sha256(name.encode("ascii")).hexdigest()


# ---------------------------------------------------------------------
# The app
# ---------------------------------------------------------------------
def create_labelling_app(
    *,
    pool_root: Path,
    regions_provider: RegionsProvider,
    labeller: str,
    port: int,
    manifest_dir: Path,
    mode: LabelMode,
    now: UtcNow,
) -> FastAPI:
    """Build the labelling app (LBL-1 to LBL-12). It is served by main() on 127.0.0.1 only."""
    if mode not in ("label", "relabel"):
        raise ValueError("mode must be 'label' or 'relabel'")
    app = FastAPI(title="Labelling page", docs_url=None, redoc_url=None, openapi_url=None)
    errors.register_exception_handlers(app)
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    @app.middleware("http")
    async def guard(request: Request, call_next: Any) -> Response:
        """Host and Origin checks, the body limit, the catch-all and the safety headers."""
        response: Response
        origin = request.headers.get("origin")
        fetch_site = request.headers.get("sec-fetch-site")
        if (
            request.headers.get("host") not in allowed_hosts
            or (origin is not None and origin not in allowed_origins)
            # A browser names where a request comes from; a picture or script
            # tag of another web site ("cross-site", "same-site") sends no
            # Origin, so it is refused here (LBL-6a).
            or (fetch_site is not None and fetch_site not in ALLOWED_FETCH_SITES)
        ):
            response = _error_response(ForbiddenHostError())
        elif request.method == "PUT" and not _length_is_allowed(request):
            response = _error_response(PayloadTooLargeError())
        else:
            try:
                response = await call_next(request)
            except Exception as exc:
                response = errors.internal_error_response(request, exc)
        response.headers["X-Frame-Options"] = "DENY"
        # No other web site may embed an answer (a pool frame may show a number plate).
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def entries_by_name() -> dict[str, PoolEntry]:
        """The complete pool entries (LBL-3)."""
        return {entry.name: entry for entry in label_pool.list_entries(pool_root)}

    def find_entry(name: str) -> PoolEntry:
        """The pool entry of a browser name; NotFoundError unless it really exists (LBL-6).

        Only this entry's files are read (label_pool.read_entry), never the
        whole pool: a full pool has thousands of entries.
        """
        image, _, _, _ = entry_files(pool_root, name)
        entry = label_pool.read_entry(image.parents[2], name)
        if entry is None:
            raise NotFoundError()
        return entry

    def read_first_label(name: str) -> dict[str, Any] | None:
        """labels/<name>.json, or None when it is missing or broken (a WARNING then)."""
        _, _, _, json_path = entry_files(pool_root, name)
        try:
            return dataset.read_label_file(json_path, name=name)
        except ValueError:
            logger.warning("the label file of %s cannot be read; shown as not labelled", name)
            return None

    def read_relabel(name: str) -> dict[str, Any] | None:
        """labels/<name>.relabel.json, or None when missing or broken."""
        try:
            return dataset.read_label_file(relabel_file(pool_root, name), name=name)
        except ValueError:
            logger.warning("the relabel file of %s cannot be read; shown as not labelled", name)
            return None

    def status_of(label: dict[str, Any] | None) -> LabelStatus:
        """'none', 'in_progress' or 'done'."""
        if label is None:
            return "none"
        return "done" if label["status"] == "done" else "in_progress"

    def listed_entries() -> list[tuple[PoolEntry, dict[str, Any] | None]]:
        """The entries of this mode with the label the page works on (LBL-5, LBL-11)."""
        entries = list(entries_by_name().values())
        if mode == "label":
            return [(entry, read_first_label(entry.name)) for entry in entries]
        chosen = [entry for entry in entries if status_of(read_first_label(entry.name)) == "done"]
        chosen.sort(key=lambda entry: _sha_order(entry.name))
        return [(entry, read_relabel(entry.name)) for entry in chosen]

    def regions_for(camera: str, cache: dict[str, list[LabelRegion]]) -> list[LabelRegion]:
        """The confirmed regions of a camera, asked once per request."""
        if camera not in cache:
            cache[camera] = list(regions_provider(camera))
        return cache[camera]

    @app.get("/", response_class=HTMLResponse)
    def page() -> HTMLResponse:
        """The one page (LBL-9)."""
        return HTMLResponse(PAGE_FILE.read_text(encoding="utf-8"))

    @app.get("/api/frames")
    def list_frames(
        status: Annotated[Literal["all", "todo", "in_progress", "done"], Query()] = "all",
        camera: Annotated[str | None, Query()] = None,
    ) -> dict[str, Any]:
        """The frames of the pool with their label status (LBL-5)."""
        if camera is not None and region_models.CAMERA_ID_PATTERN.fullmatch(camera) is None:
            raise ValidationFailedError(
                details=[
                    errors.validation_detail(("query", "camera"), "not a camera id", "value_error")
                ]
            )
        frozen = frozen_names(manifest_dir)
        cache: dict[str, list[LabelRegion]] = {}
        rows = []
        for entry, label in listed_entries():
            entry_camera = str(entry.sidecar.get("camera", ""))
            if camera is not None and entry_camera != camera:
                continue
            label_status = status_of(label)
            wanted = {"all": True, "todo": label_status == "none"}.get(
                status, label_status == status
            )
            if not wanted:
                continue
            rows.append(
                {
                    "name": entry.name,
                    "camera": entry_camera,
                    "captured_at": entry.sidecar.get("captured_at"),
                    "local_hour": entry.sidecar.get("local_hour"),
                    "daylight": entry.sidecar.get("daylight"),
                    "weather": entry.sidecar.get("weather"),
                    "has_confirmed_region": bool(regions_for(entry_camera, cache)),
                    "frozen": entry.name in frozen,
                    "label_status": label_status,
                }
            )
        return {"mode": mode, "frames": rows}

    def frame_size(entry: PoolEntry) -> tuple[int, int]:
        """(width, height) of the frame from its sidecar."""
        width, height = entry.sidecar.get("width"), entry.sidecar.get("height")
        if type(width) is not int or type(height) is not int or width < 1 or height < 1:
            raise NotFoundError("This frame has no known size.")
        return width, height

    def relabel_target(entry: PoolEntry) -> dict[str, Any]:
        """The first label of a frame in relabel mode; NotFoundError unless it is done."""
        first = read_first_label(entry.name)
        if first is None or first["status"] != "done":
            raise NotFoundError()
        return first

    @app.get("/api/frames/{name}")
    def get_frame(name: str) -> dict[str, Any]:
        """One frame, its confirmed regions and the label of this mode (LBL-5, LBL-11)."""
        entry = find_entry(name)
        if mode == "relabel":
            relabel_target(entry)
            label = read_relabel(name)  # NEVER the first label
        else:
            label = read_first_label(name)
        width, height = frame_size(entry)
        camera = str(entry.sidecar.get("camera", ""))
        return {
            "name": entry.name,
            "camera": camera,
            "width": width,
            "height": height,
            "captured_at": entry.sidecar.get("captured_at"),
            "daylight": entry.sidecar.get("daylight"),
            "weather": entry.sidecar.get("weather"),
            "frozen": entry.name in frozen_names(manifest_dir),
            "regions": [region.as_json() for region in regions_provider(camera)],
            "label": label,
        }

    @app.get("/api/frames/{name}/image")
    def get_image(name: str) -> Response:
        """The full frame with the outside of the confirmed regions dimmed, as PNG (LBL-4)."""
        entry = find_entry(name)
        regions = regions_provider(str(entry.sidecar.get("camera", "")))
        if not regions:
            raise NoConfirmedRegionError()
        with Image.open(entry.image_path) as picture:
            view = drawing.dim_outside_regions(picture, [region.polygon for region in regions])
        buffer = io.BytesIO()
        view.save(buffer, format="PNG", compress_level=PNG_COMPRESS_LEVEL)
        return Response(content=buffer.getvalue(), media_type="image/png")

    @app.put("/api/labels/{name}")
    def put_label(name: str, body: Annotated[LabelIn, Body()]) -> dict[str, Any]:
        """Check and save a label (LBL-7); relabel mode writes the relabel file only (LBL-11)."""
        entry = find_entry(name)
        first: dict[str, Any] | None = None
        if mode == "relabel":
            first = relabel_target(entry)
        elif entry.name in frozen_names(manifest_dir):
            raise FrozenLabelError()
        camera = str(entry.sidecar.get("camera", ""))
        regions = regions_provider(camera)
        if not regions:
            raise NoConfirmedRegionError()
        width, height = frame_size(entry)
        _check_label(body, regions, width=width, height=height)
        label: dict[str, Any] = {
            "format": LABEL_FORMAT,
            "name": entry.name,
            "camera": camera,
            "image_sha256": entry.sidecar.get("sha256"),
            "width": width,
            "height": height,
            "regions": [
                {
                    **region.as_json(),
                    "queue_reaches_upstream_edge": body.queue_reaches_upstream_edge.get(region.key),
                }
                for region in regions
            ],
            "boxes": [
                {"c": int(box.c), "b": [float(value) for value in box.b]} for box in body.boxes
            ],
            "congestion_by_eye": body.congestion_by_eye,
            "weather_by_eye": body.weather_by_eye,
            "status": body.status,
            "labelled_by": labeller,
            "saved_at": now().astimezone(UTC).isoformat(),
            "label_page_version": LABEL_PAGE_VERSION,
        }
        # The written file must be readable by the dataset tools.
        dataset.parse_label(label, name=entry.name)
        labels_folder = pool_root / label_pool.LABELS_FOLDER
        labels_folder.mkdir(parents=True, exist_ok=True)
        if mode == "relabel":
            assert first is not None
            label["relabel_of_saved_at"] = first.get("saved_at")
            target = relabel_file(pool_root, entry.name)
            _check_writable_target(target)
            write_label_file(target, dataset.json_bytes(label))
        else:
            _, _, text_path, json_path = entry_files(pool_root, entry.name)
            _check_writable_target(text_path)
            _check_writable_target(json_path)
            _write_label_pair(
                json_path,
                dataset.json_bytes(label),
                text_path,
                dataset.label_text(label).encode("utf-8"),
            )
        logger.info("label saved: %s status=%s mode=%s", entry.name, body.status, mode)
        return label

    @app.get("/api/progress")
    def progress() -> dict[str, Any]:
        """Counts of done and in-progress labels, overall and per stratum (LBL-5)."""
        entries = list(entries_by_name().values())
        done = in_progress = relabel_done = 0
        strata: Counter[tuple[str, str, str, str | None, str]] = Counter()
        for entry in entries:
            label = read_first_label(entry.name)
            label_status = status_of(label)
            if label_status == "none" or label is None:
                continue
            if label_status == "done":
                done += 1
                if status_of(read_relabel(entry.name)) == "done":
                    relabel_done += 1
            else:
                in_progress += 1
            weather = label.get("weather_by_eye") or entry.sidecar.get("weather") or "unknown"
            key = (
                str(entry.sidecar.get("camera", "")),
                str(entry.sidecar.get("daylight", "")),
                str(weather),
                label.get("congestion_by_eye"),
                label_status,
            )
            strata[key] += 1
        groups: dict[tuple[str, str, str, str | None], dict[str, int]] = {}
        for (camera, daylight, weather, congestion, label_status), count in strata.items():
            group = groups.setdefault((camera, daylight, weather, congestion), {})
            group[label_status] = group.get(label_status, 0) + count
        by_stratum = [
            {
                "camera": camera,
                "daylight": daylight,
                "weather": weather,
                "congestion_by_eye": congestion,
                "done": counts.get("done", 0),
                "in_progress": counts.get("in_progress", 0),
            }
            for (camera, daylight, weather, congestion), counts in sorted(
                groups.items(), key=lambda item: tuple(str(part) for part in item[0])
            )
        ]
        return {
            "mode": mode,
            "done": done,
            "in_progress": in_progress,
            "pool_frames": len(entries),
            "relabel_done": relabel_done,
            "relabel_target": math.ceil(0.1 * done),
            "by_stratum": by_stratum,
        }

    return app


def _error_response(error: AppError) -> JSONResponse:
    """A refusal of the middleware in the one error shape; returned, never raised (LBL-1)."""
    return JSONResponse(
        errors.error_body(error.code, error.message, error.details), status_code=error.status_code
    )


def _length_is_allowed(request: Request) -> bool:
    """True when a PUT carries a Content-Length of at most MAX_LABEL_BODY_BYTES."""
    value = request.headers.get("content-length")
    if value is None or not value.isdigit():
        return False
    return int(value) <= MAX_LABEL_BODY_BYTES


def _refuse(field: str, message: str) -> ValidationFailedError:
    """A 422 in the project's validation shape (the refused value is not repeated)."""
    return ValidationFailedError(
        details=[errors.validation_detail(("body", field), message, "value_error")]
    )


def _check_label(body: LabelIn, regions: Sequence[LabelRegion], *, width: int, height: int) -> None:
    """The checks of LBL-7 that need the frame: region keys, box size, bottom-centre, done."""
    keys = {region.key for region in regions}
    if set(body.queue_reaches_upstream_edge) - keys:
        raise _refuse("queue_reaches_upstream_edge", "a key is not a region of this frame")
    masks = [features.region_mask(region.polygon, width=width, height=height) for region in regions]
    for index, box in enumerate(body.boxes):
        x1, y1, x2, y2 = box.b
        if (x2 - x1) * width < MIN_BOX_PIXELS or (y2 - y1) * height < MIN_BOX_PIXELS:
            raise _refuse("boxes", f"box {index} is smaller than {MIN_BOX_PIXELS} pixels")
        detection = Detection(
            x1=x1 * width, y1=y1 * height, x2=x2 * width, y2=y2 * height, class_id=box.c, score=1.0
        )
        if not any(features.assign([detection], mask) for mask in masks):
            raise _refuse(
                "boxes",
                f"the bottom-centre of box {index} lies in no confirmed region of this frame",
            )
    if body.status == "done":
        if any(not isinstance(body.queue_reaches_upstream_edge.get(key), bool) for key in keys):
            raise _refuse(
                "queue_reaches_upstream_edge",
                "done needs a yes or no queue judgement for every region",
            )
        if body.congestion_by_eye is None:
            raise _refuse("congestion_by_eye", "done needs the congestion by eye")
        if body.weather_by_eye is None:
            raise _refuse("weather_by_eye", "done needs the weather by eye")


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The command line of python -m app.cvtools.labelling."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cvtools.labelling",
        description="Serve the local labelling page on 127.0.0.1 (port LABEL_PAGE_PORT).",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="serve the labelling page")
    serve.add_argument("--labeller", default="owner", help="initials or a short name")
    serve.add_argument("--relabel", action="store_true", help="relabel done frames blind")
    serve.add_argument(
        "--manifest-dir",
        default=None,
        help="folder of the manifests (read only); default ml/computer_vision/manifests",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run python -m app.cvtools.labelling serve; return the exit code (CMD-3)."""
    args = dataset.parse_arguments(build_parser(), argv)
    if isinstance(args, int):
        return args
    try:
        if LABELLER_PATTERN.fullmatch(args.labeller) is None:
            raise StartupRefused(
                "--labeller must be 1 to 40 letters, digits, spaces, '.', '_' or '-'"
            )
        context = prepare_cv_command("labelling", needs_database=True)
        settings = context.settings
        check_label_pool_dir(settings)
        reason = label_pool.check_pool_folder(settings.label_pool_path)
        if reason is not None:
            raise StartupRefused(reason)
        manifest_dir = (
            dataset.resolve_input_path(args.manifest_dir)
            if args.manifest_dir is not None
            else (PROJECT_ROOT / dataset.MANIFEST_DIR_DEFAULT).resolve()
        )
        assert context.session_factory is not None
        app = create_labelling_app(
            pool_root=settings.label_pool_path,
            regions_provider=database_regions_provider(context.session_factory),
            labeller=args.labeller,
            port=settings.label_page_port,
            manifest_dir=manifest_dir,
            mode="relabel" if args.relabel else "label",
            now=utc_now,
        )
        print(
            f"labelling page ({'relabel' if args.relabel else 'label'} mode): open "
            f"http://127.0.0.1:{settings.label_page_port}/ and stop with Ctrl+C"
        )
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host=LISTEN_HOST,
                port=settings.label_page_port,
                log_level="warning",
                access_log=False,
            )
        )
        server.run()
        return EXIT_OK
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("labelling page failed: %s", describe_exception(exc))
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
