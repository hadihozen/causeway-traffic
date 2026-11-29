"""The detection job: waiting camera frames in, traffic_records rows out (contract section 7).

Words used below:
- "frame": one stored camera picture, a row of traffic_images with its file.
- "pending": a frame whose file is stored and that was not analysed yet.
- "region": an ACTIVE row of camera_regions (confirmed or not). Every region
  of the frame's camera gets one traffic_records row per analysed frame.
- "claim": read the next frame and lock its row (SELECT ... FOR UPDATE SKIP
  LOCKED), so a second analyser in another process skips it.

What happens:

1. prepare_detection() runs once at the start of the worker. It reads the
   active detector version of THIS database, loads that detector (about 7 s)
   and checks the label pool folder. It never raises: every problem becomes
   one log line and None, and the four collection jobs run as before.
2. run_detection() is one run of the job. It analyses pending frames, the
   NEWEST first, until none is left or the run's deadline has passed. Then
   it expires the old pending frames of cameras that have no active region
   (JOBD-8). It writes one summary line.
3. analyse_next_frame() is ONE frame in ONE transaction: claim it, read and
   check its file, offer it to the label pool, run the detector, compute the
   features of every region, insert the rows and mark the frame 'processed'.
   All rows of a frame and its new status are committed together or not at
   all. A frame that fails stays 'pending' and is tried again later, at most
   MAX_FRAME_ATTEMPTS times per worker process.

What a run never does: change a row of traffic_records (rows are only
added), analyse a frame with a detector version that is not the active one,
write a log row (the table api_collection_logs has no name for this job), or
write under IMAGE_STORAGE_DIR except deleting the file of an expired frame.

The congestion score is a proxy for congestion, never a waiting time. It is
NULL on every row of a detector version without reference values (all of
Phase 5).

Every number below is a starting value chosen for this project, not a finding.
"""

import hashlib
import threading
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Final, Literal

import cv2
import numpy as np
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.database.guard import DatabaseModeError, assert_database_matches_mode
from app.ml import detector, detector_config, features, label_pool, regions, scoring
from app.ml.detector import DetectorRunError
from app.ml.detector_config import DetectionConfig, FeatureConfig
from app.ml.features import Detection, FrameDetector, RegionFeatures
from app.ml.label_pool import PoolConfig, PoolCopyResult
from app.ml.regions import FeatureRegion
from app.ml.scoring import ScoringConfig
from app.ml.yolo_safety import WeightsMismatchError, WeightsMissingError
from app.models import Camera, CameraRegion, TrafficImage
from app.repositories import camera_regions as camera_regions_repo
from app.repositories import model_versions as model_versions_repo
from app.repositories import traffic_images as traffic_images_repo
from app.repositories import traffic_records as traffic_records_repo
from app.services import image_storage
from app.services.http_client import Deadline, SessionFactory, UtcNow
from app.services.image_storage import StoragePathError
from app.workers import startup

logger = get_logger(__name__)

# Starting values, not findings (JOBD-2a, JOBD-2b, JOBD-8, JOBD-15).
MAX_FRAME_ATTEMPTS: Final[int] = 3
MAX_DETECTOR_ERRORS_IN_A_ROW: Final[int] = 3
MISSING_FILE_STOP: Final[int] = 20
EXPIRE_MAX_PER_RUN: Final[int] = 500
EXPIRE_MAX_FAILURES_PER_RUN: Final[int] = 20
BACKLOG_WARNING_FRAMES: Final[int] = 2000

# The model type of a detector in model_versions, and the framework it must use.
DETECTOR_MODEL_TYPE: Final[str] = "detector"
DETECTOR_FRAMEWORK: Final[str] = "ultralytics"
# The "copied_by" text of the label pool sidecars written by this job.
POOL_COPIED_BY: Final[str] = "detect_frames job"
# The only training data source the worker loads: it runs in the real and the
# test modes (demonstration mode is refused at start), and both need "real"
# (the same rule as REQUIRED_TRAINING_DATA_SOURCE of register_detector).
REQUIRED_TRAINING_DATA_SOURCE: Final[str] = "real"


class DataSourceMismatchError(ValueError):
    """The active detector version's training data source does not match the mode."""


StopReason = Literal[
    "done",
    "deadline",
    "detector_error",
    "version_changed",
    "no_active_detector",
    "no_active_region",
    "database_error",
    "storage_unavailable",
]
FrameStatus = Literal["processed", "invalid", "expired", "failed", "skipped", "none_left"]
# Where a claimed frame stands in the claim order of the analysis: (captured_at, id).
FrameKey = tuple[datetime, int]


@dataclass(frozen=True, slots=True)
class ActiveDetector:
    """The active detector version of one database, parsed."""

    version_id: int  # model_versions.id in THIS database
    version: str  # model_versions.version
    detection: DetectionConfig
    features: FeatureConfig
    scoring: ScoringConfig | None  # None for every Phase 5 version


@dataclass(frozen=True, slots=True)
class DetectionRunResult:
    """The counts of one run of the detection job."""

    frames_analysed: int  # frames that became 'processed'
    rows_written: int  # traffic_records rows inserted
    frames_invalid: int  # frames that became 'invalid'
    frames_expired_missing: int  # 'expired': the file was missing or its key unsafe
    frames_expired_no_region: int  # 'expired' by JOBD-8
    frames_failed: int  # left 'pending' after an error of that frame (counted as an attempt)
    frames_skipped: int  # left 'pending': the camera had no active region at analysis time
    frames_given_up: int  # frames that reached MAX_FRAME_ATTEMPTS in this run
    pool_copied: int  # frames copied into the label pool
    pending_left: int | None  # pending frames at the end of the run; None when unknown
    stopped: StopReason


@dataclass(frozen=True, slots=True)
class FrameOutcome:
    """What happened to one claimed frame (or that no frame was left)."""

    status: FrameStatus
    image_id: int | None
    rows_written: int
    pool: PoolCopyResult | None
    inference_ms: float | None
    missing_file: bool = False  # the frame's file was missing (FileNotFoundError)
    detector_failed: bool = False  # a DetectorRunError of the detector step
    order_key: FrameKey | None = None  # (captured_at, id) of the claimed frame (analysis)
    file_found: bool = False  # the expiry read the frame's file (expiry only)


class DetectionRuntime:
    """What the worker loaded at start: the detector, its version, the pool settings."""

    def __init__(
        self,
        *,
        detector: FrameDetector,
        active: ActiveDetector,
        database_name: str,
        pool: PoolConfig | None,
    ) -> None:
        self._detector: FrameDetector = detector
        self._active: ActiveDetector = active
        self._database_name: str = database_name
        self._pool: PoolConfig | None = pool
        # One lock for the mutable state below (the job thread and the
        # scheduler's listener thread both read it).
        self._lock = threading.Lock()
        self._runs_in_progress: int = 0
        self._failures: dict[int, int] = {}
        self._given_up: set[int] = set()
        # The storage guard (JOBD-2a step 2), kept for the life of the process so
        # that a wrong IMAGE_STORAGE_DIR expires at most MISSING_FILE_STOP - 1
        # frames in all, not that many in every run.
        self._missing_in_a_row: int = 0
        self._last_missing_key: FrameKey | None = None
        self._expiry_missing_in_a_row: int = 0
        self._storage_guard_tripped: bool = False

    @property
    def detector(self) -> FrameDetector:
        """The loaded detector (one per worker process, DET-5)."""
        return self._detector

    @property
    def database_name(self) -> str:
        """The NAME of the database the detector version was read from."""
        return self._database_name

    @property
    def pool(self) -> PoolConfig | None:
        """The label pool settings; None when LABEL_POOL_ENABLED is false or the folder failed."""
        return self._pool

    def current(self) -> ActiveDetector:
        """The detector version the rows are written with (thread-safe read)."""
        with self._lock:
            return self._active

    def switch_version(self, new: ActiveDetector) -> None:
        """Use another version with the SAME detection and feature settings (JOBD-6).

        Only its scoring may differ. ValueError otherwise: another detection
        configuration needs another model in memory, which a restart gives.
        """
        with self._lock:
            if new.detection != self._active.detection or new.features != self._active.features:
                raise ValueError("the new detector version has other detection or feature settings")
            self._active = new

    def is_busy(self) -> bool:
        """True while a run_detection call is in progress."""
        with self._lock:
            return self._runs_in_progress > 0

    def running(self) -> AbstractContextManager[None]:
        """A context manager that marks a run as in progress while it is open."""
        return self._running()

    @contextmanager
    def _running(self) -> Iterator[None]:
        with self._lock:
            self._runs_in_progress += 1
        try:
            yield
        finally:
            with self._lock:
                self._runs_in_progress -= 1

    def record_failure(self, image_id: int) -> bool:
        """Count one failure of this frame; True when it just reached MAX_FRAME_ATTEMPTS
        (JOBD-2b). The frame is then never claimed again by this process."""
        with self._lock:
            count = self._failures.get(image_id, 0) + 1
            self._failures[image_id] = count
            reached = count == MAX_FRAME_ATTEMPTS
            if reached:
                self._given_up.add(image_id)
        if reached:
            logger.warning(
                "frame %d failed %d times; skipped until the worker restarts",
                image_id,
                MAX_FRAME_ATTEMPTS,
            )
        return reached

    def given_up_ids(self) -> frozenset[int]:
        """Ids that reached MAX_FRAME_ATTEMPTS (for the life of the process)."""
        with self._lock:
            return frozenset(self._given_up)

    def missing_in_a_row(self, *, expiry: bool = False) -> int:
        """Missing files in a row so far, over every run of this process (JOBD-2a step 2)."""
        with self._lock:
            return self._expiry_missing_in_a_row if expiry else self._missing_in_a_row

    def record_missing_file(self, key: FrameKey | None, *, expiry: bool = False) -> int:
        """Count one missing file; return the count in a row."""
        with self._lock:
            if expiry:
                self._expiry_missing_in_a_row += 1
                return self._expiry_missing_in_a_row
            self._missing_in_a_row += 1
            self._last_missing_key = key
            return self._missing_in_a_row

    def record_file_found(self, key: FrameKey | None, *, expiry: bool = False) -> None:
        """A frame's file was found: the count in a row may start again.

        For the analysis (newest first) only a frame OLDER than the last missing
        one resets the count: it lies behind the missing frames in the claim
        order. The newer frames that the collector keeps saving into a wrong
        folder are found first in every run and must not reset it. For the
        expiry (oldest first, frames older than IMAGE_RETENTION_HOURS) any found
        file resets it.
        """
        with self._lock:
            if expiry:
                self._expiry_missing_in_a_row = 0
                return
            last = self._last_missing_key
            if last is None or (key is not None and key < last):
                self._missing_in_a_row = 0
                self._last_missing_key = None

    def trip_storage_guard(self) -> None:
        """Switch the storage guard on until the worker restarts (JOBD-2a step 2)."""
        with self._lock:
            self._storage_guard_tripped = True

    def storage_guard_tripped(self) -> bool:
        """True after the storage guard stopped a run; only a restart clears it."""
        with self._lock:
            return self._storage_guard_tripped


# ---------------------------------------------------------------------
# The active detector version (JOBD-2)
# ---------------------------------------------------------------------
def read_active_detector(session: Session) -> ActiveDetector | None:
    """The active detector version of this database, parsed; None when none is active.

    ValueError when its stored hyperparameters are not valid, its framework is
    not ultralytics, or its artifact_path is not its weights file;
    DataSourceMismatchError (a ValueError) when its training_data_source is not
    'real'.
    """
    row = model_versions_repo.get_active_version(session, model_type=DETECTOR_MODEL_TYPE)
    if row is None:
        return None
    hyperparameters = detector_config.parse_detector_hyperparameters(row.hyperparameters)
    try:
        scoring_config = scoring.parse_scoring(row.hyperparameters)
    except scoring.ScoringFormatError as error:
        raise ValueError(str(error)) from None
    if row.framework != DETECTOR_FRAMEWORK:
        raise ValueError("the active detector version does not use the ultralytics framework")
    # architecture 3.2 and 6: a version whose data source does not match the
    # mode is never loaded.
    if row.training_data_source != REQUIRED_TRAINING_DATA_SOURCE:
        raise DataSourceMismatchError(
            "the active detector version's training data source does not match the mode"
        )
    if row.artifact_path != hyperparameters.detection.weights_file:
        raise ValueError("the active detector version's artifact_path is not its weights file")
    return ActiveDetector(
        version_id=row.id,
        version=row.version,
        detection=hyperparameters.detection,
        features=hyperparameters.features,
        scoring=scoring_config,
    )


# ---------------------------------------------------------------------
# The start of detection in the worker (JOBD-1)
# ---------------------------------------------------------------------
_NOT_SCHEDULED: Final[str] = "detection is not scheduled: "


def prepare_detection(
    settings: Settings, session_factory: SessionFactory
) -> DetectionRuntime | None:
    """Load the detector of the active version, or None with one log line. Never raises."""
    try:
        return _prepare_detection(settings, session_factory)
    except Exception as exc:
        # A database that does not answer, for example. Only the class name.
        logger.warning(
            _NOT_SCHEDULED + "the start of detection failed (%s)", describe_exception(exc)
        )
        return None


def _prepare_detection(
    settings: Settings, session_factory: SessionFactory
) -> DetectionRuntime | None:
    """The steps of JOBD-1; may raise (prepare_detection catches everything)."""
    # 1. Switched off: nothing is read, nothing is opened.
    if not settings.detection_enabled:
        logger.info("detection is switched off (DETECTION_ENABLED=false)")
        return None

    # 2. The demonstration database holds synthetic rows only.
    if settings.database_mode == "demo":
        logger.warning(_NOT_SCHEDULED + "detection does not run in demonstration mode")
        return None

    # 3. A test run must not write into the real label pool (CMD-4).
    if settings.label_pool_enabled:
        try:
            startup.check_label_pool_dir(settings)
        except startup.StartupRefused as refusal:
            logger.warning(_NOT_SCHEDULED + "%s", refusal.message)
            return None

    # 4. The active detector version, the regions and the database name.
    with session_factory() as session:
        try:
            active = read_active_detector(session)
        except DataSourceMismatchError:
            logger.warning(
                _NOT_SCHEDULED + "the active detector version's training data source does "
                "not match the mode (only 'real' is loaded)"
            )
            return None
        except ValueError:
            logger.warning(
                _NOT_SCHEDULED + "the active detector version has invalid hyperparameters"
            )
            return None
        if active is None:
            logger.warning(
                _NOT_SCHEDULED + "no active detector version in this database (register and "
                "activate one with python -m app.workers.register_detector)"
            )
            return None
        if camera_regions_repo.count_active_regions(session) == 0:
            logger.warning(
                _NOT_SCHEDULED + "no camera has an active region (load the regions first)"
            )
            return None
        try:
            database_name = assert_database_matches_mode(session.connection(), settings)
        except DatabaseModeError:
            logger.warning(_NOT_SCHEDULED + "the database does not match the mode")
            return None

    # 5. The detector: weights checked, loaded safely, warmed up.
    try:
        weights = detector_config.resolve_weights_path(
            settings.model_path, active.detection.weights_file
        )
        loaded = detector.load_detector(
            weights,
            active.detection,
            config_dir=settings.ultralytics_config_path,
            threads=settings.detector_threads,
        )
    except WeightsMissingError:
        logger.warning(_NOT_SCHEDULED + "the weights file is missing")
        return None
    except WeightsMismatchError:
        logger.warning(_NOT_SCHEDULED + "the weights file does not match its sha256")
        return None
    except Exception as exc:
        logger.warning(
            _NOT_SCHEDULED + "the detector could not be loaded (%s)", describe_exception(exc)
        )
        return None

    # 6. The label pool. A folder without hard links switches the pool off,
    #    not detection.
    pool: PoolConfig | None = None
    if settings.label_pool_enabled:
        pool = PoolConfig.from_settings(settings)
        reason = label_pool.check_pool_folder(pool.root)
        if reason is not None:
            logger.warning("label pool switched off until the worker restarts: %s", reason)
            pool = None

    # 7. Ready.
    logger.info(
        "detection ready: detector=%s threads=%d imgsz=%d conf=%.2f pool=%s",
        active.version,
        settings.detector_threads,
        active.detection.imgsz,
        active.detection.conf,
        "on" if pool is not None else "off",
    )
    return DetectionRuntime(detector=loaded, active=active, database_name=database_name, pool=pool)


# ---------------------------------------------------------------------
# Features of one frame (FEAT-1 to FEAT-12, SCORE-3)
# ---------------------------------------------------------------------
def frame_features(
    detections: Sequence[Detection],
    regions: Sequence[FeatureRegion],
    *,
    width: int,
    height: int,
    active: ActiveDetector,
) -> dict[int, tuple[RegionFeatures, float | None]]:
    """region id -> (its features, its congestion score or None) for one frame."""
    computed: dict[int, tuple[RegionFeatures, float | None]] = {}
    for region in regions:
        region_result = features.region_features(
            detections,
            region.polygon,
            region.lane_axis,
            width=width,
            height=height,
            config=active.features,
        )
        score = scoring.region_score(
            active.scoring,
            region.key,
            total_vehicle_count=region_result.total_vehicle_count,
            vehicle_density=region_result.vehicle_density,
            median_spacing=region_result.median_spacing,
        )
        computed[region.id] = (region_result, score)
    return computed


# ---------------------------------------------------------------------
# One frame in one transaction (JOBD-3)
# ---------------------------------------------------------------------
def _outcome(
    status: FrameStatus,
    image_id: int | None,
    *,
    rows_written: int = 0,
    pool: PoolCopyResult | None = None,
    inference_ms: float | None = None,
    missing_file: bool = False,
    detector_failed: bool = False,
) -> FrameOutcome:
    """A FrameOutcome with the usual zero values."""
    return FrameOutcome(
        status=status,
        image_id=image_id,
        rows_written=rows_written,
        pool=pool,
        inference_ms=inference_ms,
        missing_file=missing_file,
        detector_failed=detector_failed,
    )


def _require(changed: bool) -> None:
    """A status change of a frame this transaction holds locked must change one row."""
    if not changed:
        raise RuntimeError("the claimed frame was no longer pending")


def _mark_and_commit(session: Session, mark: Callable[..., bool], image_id: int) -> None:
    """One status UPDATE of the claimed frame, then the commit."""
    _require(mark(session, image_id=image_id))
    session.commit()


def _decode(data: bytes) -> np.ndarray | None:
    """The JPEG bytes as a BGR uint8 array, or None when they cannot be decoded."""
    try:
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error:
        return None


def analyse_next_frame(
    runtime: DetectionRuntime,
    session_factory: SessionFactory,
    *,
    settings: Settings,
    storage_root: Path,
    exclude_ids: Collection[int],
    now: UtcNow,
    perf_counter: Callable[[], float] = time.perf_counter,
    expire_missing: bool = True,
) -> FrameOutcome:
    """Claim the newest pending frame and analyse it in ONE transaction (JOBD-3).

    Only a SQLAlchemyError raised before a frame was claimed leaves this
    function as an exception. Every error of a claimed frame rolls the whole
    frame back and gives the outcome 'failed' (the frame stays 'pending').
    """
    # Read ONCE: every step of this frame uses the same version.
    active = runtime.current()
    with session_factory() as session:
        # 1. The claim. The row stays locked until the commit.
        try:
            frame = traffic_images_repo.claim_next_pending_frame(session, exclude_ids=exclude_ids)
        except SQLAlchemyError:
            raise
        except Exception as exc:
            logger.error(
                "detection: the next frame could not be claimed (%s)", describe_exception(exc)
            )
            return _outcome("failed", None)
        if frame is None:
            return _outcome("none_left", None)
        image_id = int(frame.id)
        # Read before any commit or rollback can expire the row's attributes.
        order_key: FrameKey = (frame.captured_at, image_id)

        try:
            outcome = _analyse_claimed_frame(
                runtime,
                session,
                frame,
                active=active,
                settings=settings,
                storage_root=storage_root,
                now=now,
                perf_counter=perf_counter,
                expire_missing=expire_missing,
            )
        except Exception as exc:
            # Leaving the "with" block rolls the whole frame back: no row, no
            # status change. Only the class name (a database error's text
            # holds the statement and its values).
            logger.warning(
                "frame %d failed (%s); it stays pending", image_id, describe_exception(exc)
            )
            return replace(_outcome("failed", image_id), order_key=order_key)
        return replace(outcome, order_key=order_key)


def _analyse_claimed_frame(
    runtime: DetectionRuntime,
    session: Session,
    frame: TrafficImage,
    *,
    active: ActiveDetector,
    settings: Settings,
    storage_root: Path,
    now: UtcNow,
    perf_counter: Callable[[], float],
    expire_missing: bool,
) -> FrameOutcome:
    """Steps 2 to 9 of JOBD-3 for a claimed frame. May raise: the caller rolls back."""
    image_id = int(frame.id)

    # 2. The camera and its active regions (read again AFTER the claim).
    camera = session.get(Camera, frame.camera_id)
    if camera is None:
        raise RuntimeError("the frame's camera does not exist")
    rows: list[CameraRegion] = camera_regions_repo.list_active_regions(
        session, camera_id=frame.camera_id
    )
    if not rows:
        session.rollback()
        logger.info("frame %d skipped: its camera has no active region now", image_id)
        return _outcome("skipped", image_id)
    feature_regions: list[FeatureRegion] = []
    for row in rows:
        try:
            feature_regions.append(
                regions.feature_region(row, source_camera_id=camera.source_camera_id)
            )
        except ValueError:
            logger.error(
                "frame %d failed: the stored geometry of region %d breaks the region rules",
                image_id,
                row.id,
            )
            session.rollback()
            return _outcome("failed", image_id)

    # 3. The file. StoragePathError is a ValueError, so it is caught FIRST.
    try:
        data = image_storage.read_image(
            storage_root, frame.storage_path or "", max_bytes=settings.image_max_bytes
        )
    except StoragePathError:
        _mark_and_commit(session, traffic_images_repo.mark_frame_expired, image_id)
        logger.warning("frame %d has an unsafe storage key; marked expired", image_id)
        return _outcome("expired", image_id)
    except FileNotFoundError:
        if not expire_missing:
            # The storage guard: too many files in a row are missing, so the
            # folder itself is probably wrong. The frame keeps its row as is.
            session.rollback()
            return _outcome("failed", image_id, missing_file=True)
        _mark_and_commit(session, traffic_images_repo.mark_frame_expired, image_id)
        logger.warning("frame %d has no file (lost before analysis); marked expired", image_id)
        return _outcome("expired", image_id, missing_file=True)
    except ValueError:
        _mark_and_commit(session, traffic_images_repo.mark_frame_invalid, image_id)
        logger.warning("frame %d is larger than IMAGE_MAX_BYTES; marked invalid", image_id)
        return _outcome("invalid", image_id)
    except OSError as exc:
        # For example the file is open in another program. Class name only:
        # the message of an OSError holds the path.
        session.rollback()
        logger.warning(
            "frame %d could not be read (%s); it stays pending", image_id, type(exc).__name__
        )
        return _outcome("failed", image_id)

    # 4. The file must be the frame that was downloaded.
    if hashlib.md5(data).hexdigest() != frame.content_md5:
        _mark_and_commit(session, traffic_images_repo.mark_frame_invalid, image_id)
        logger.warning("frame %d does not match its stored MD5; marked invalid", image_id)
        return _outcome("invalid", image_id)

    # 5. Decode to BGR (the order the detector needs) and check the size.
    bgr = _decode(data)
    if bgr is None or bgr.ndim != 3 or tuple(bgr.shape[:2]) != (frame.height, frame.width):
        _mark_and_commit(session, traffic_images_repo.mark_frame_invalid, image_id)
        logger.warning("frame %d cannot be decoded or has the wrong size; marked invalid", image_id)
        return _outcome("invalid", image_id)
    height, width = int(bgr.shape[0]), int(bgr.shape[1])

    # 6. The label pool, BEFORE the frame can become 'processed' and lose its
    #    file to retention (POOL-2). offer_frame never raises.
    pool_result: PoolCopyResult | None = None
    if runtime.pool is not None:
        pool_result = label_pool.offer_frame(
            session,
            runtime.pool,
            frame=frame,
            source_camera_id=camera.source_camera_id,
            data=data,
            database_name=runtime.database_name,
            copied_by=POOL_COPIED_BY,
            now=now,
        )

    # 7. The detector and the features of every region. inference_ms is
    #    "decoded image in, features of all regions out" (FEAT-13).
    started = perf_counter()
    try:
        detections = runtime.detector.predict(bgr)
    except DetectorRunError as exc:
        session.rollback()
        logger.error("the detector failed on frame %d: %s", image_id, describe_exception(exc))
        return _outcome("failed", image_id, pool=pool_result, detector_failed=True)
    computed = frame_features(
        detections, feature_regions, width=width, height=height, active=active
    )
    finished = perf_counter()
    inference_ms = round((finished - started) * 1000, 1)

    # 8. One row per region that has no row of this frame and version yet.
    existing = traffic_records_repo.existing_region_ids(
        session, image_id=image_id, detector_model_version_id=active.version_id
    )
    rows_written = 0
    for row in rows:
        if row.id in existing:
            continue
        region_result, score = computed[row.id]
        traffic_records_repo.add_traffic_record(
            session,
            region=row,
            image=frame,
            data_source=settings.data_source_stamp,
            detector_model_version_id=active.version_id,
            car_count=region_result.car_count,
            motorcycle_count=region_result.motorcycle_count,
            bus_count=region_result.bus_count,
            heavy_vehicle_count=region_result.heavy_vehicle_count,
            vehicle_density=region_result.vehicle_density,
            is_saturated=region_result.is_saturated,
            median_spacing=region_result.median_spacing,
            congestion_score=score,
            mean_detection_confidence=region_result.mean_detection_confidence,
            detections=(region_result.detections if active.features.keep_detections else None),
            inference_ms=inference_ms,
        )
        rows_written += 1

    # 9. The status, then ONE commit for the rows and the status together.
    _require(traffic_images_repo.mark_frame_processed(session, image_id=image_id))
    session.commit()
    return _outcome(
        "processed",
        image_id,
        rows_written=rows_written,
        pool=pool_result,
        inference_ms=inference_ms,
    )


# ---------------------------------------------------------------------
# Expiry of frames of cameras without an active region (JOBD-8)
# ---------------------------------------------------------------------
def expire_next_frame(
    runtime: DetectionRuntime,
    session_factory: SessionFactory,
    *,
    settings: Settings,
    storage_root: Path,
    exclude_ids: Collection[int],
    now: UtcNow,
    expire_missing: bool = True,
) -> FrameOutcome:
    """Expire the oldest expirable frame in ONE transaction: pool copy, file deleted,
    status 'expired' (JOBD-8). A SQLAlchemyError of the claim leaves as an exception.

    With expire_missing false (the storage guard), a missing file leaves the
    frame pending: outcome 'failed' with missing_file true.
    """
    with session_factory() as session:
        try:
            frame = traffic_images_repo.claim_expirable_frame(
                session,
                older_than_hours=settings.image_retention_hours,
                exclude_ids=exclude_ids,
            )
        except SQLAlchemyError:
            raise
        except Exception as exc:
            logger.error(
                "detection: the next expirable frame could not be claimed (%s)",
                describe_exception(exc),
            )
            return _outcome("failed", None)
        if frame is None:
            return _outcome("none_left", None)
        image_id = int(frame.id)

        try:
            return _expire_claimed_frame(
                runtime,
                session,
                frame,
                settings=settings,
                storage_root=storage_root,
                now=now,
                expire_missing=expire_missing,
            )
        except Exception as exc:
            # For example PermissionError: another program has the file open.
            logger.warning(
                "frame %d could not be expired (%s); it stays pending",
                image_id,
                describe_exception(exc),
            )
            return _outcome("failed", image_id)


def _expire_claimed_frame(
    runtime: DetectionRuntime,
    session: Session,
    frame: TrafficImage,
    *,
    settings: Settings,
    storage_root: Path,
    now: UtcNow,
    expire_missing: bool,
) -> FrameOutcome:
    """The steps of JOBD-8 for a claimed frame. May raise: the caller rolls back."""
    image_id = int(frame.id)
    key = frame.storage_path or ""
    data: bytes | None = None
    missing = False
    try:
        data = image_storage.read_image(storage_root, key, max_bytes=settings.image_max_bytes)
    except StoragePathError:
        # An unsafe key: nothing is deleted, the row is marked.
        _mark_and_commit(session, traffic_images_repo.mark_frame_expired, image_id)
        logger.warning("frame %d has an unsafe storage key; marked expired", image_id)
        return _outcome("expired", image_id)
    except FileNotFoundError:
        if not expire_missing:
            # The storage guard: the folder itself is probably wrong.
            session.rollback()
            return _outcome("failed", image_id, missing_file=True)
        missing = True  # simply marked expired below
    except ValueError:
        data = None  # larger than IMAGE_MAX_BYTES: not offered to the pool, still deleted
    # Any other OSError leaves this function: the expiry is 'failed'.

    pool_result: PoolCopyResult | None = None
    if data is not None and runtime.pool is not None:
        camera = session.get(Camera, frame.camera_id)
        if camera is None:
            raise RuntimeError("the frame's camera does not exist")
        pool_result = label_pool.offer_frame(
            session,
            runtime.pool,
            frame=frame,
            source_camera_id=camera.source_camera_id,
            data=data,
            database_name=runtime.database_name,
            copied_by=POOL_COPIED_BY,
            now=now,
        )
    if not missing:
        image_storage.delete_image(storage_root, key)
    _mark_and_commit(session, traffic_images_repo.mark_frame_expired, image_id)
    return replace(
        _outcome("expired", image_id, pool=pool_result, missing_file=missing),
        file_found=not missing,
    )


# ---------------------------------------------------------------------
# One run (JOBD-2a)
# ---------------------------------------------------------------------
@dataclass(slots=True)
class _RunCounts:
    """The counters of one run, filled while it goes on."""

    frames_analysed: int = 0
    rows_written: int = 0
    frames_invalid: int = 0
    frames_expired_missing: int = 0
    frames_expired_no_region: int = 0
    frames_failed: int = 0
    frames_skipped: int = 0
    frames_given_up: int = 0
    pool_copied: int = 0
    pool_full_warned: bool = False

    def count_pool(self, result: PoolCopyResult | None) -> None:
        """Count a pool copy; the "pool is full" warning at most once per run (POOL-5)."""
        if result is None:
            return
        if result.status == "copied":
            self.pool_copied += 1
        elif result.status == "pool_full" and not self.pool_full_warned:
            self.pool_full_warned = True
            logger.warning("the label pool is full (LABEL_POOL_MAX_MB); no frame was copied")

    def count_failure(self, runtime: DetectionRuntime, image_id: int) -> None:
        """One failed attempt of a frame (JOBD-2b)."""
        self.frames_failed += 1
        if runtime.record_failure(image_id):
            self.frames_given_up += 1


_STORAGE_UNAVAILABLE: Final[str] = (
    "detection stopped: the image storage folder is not available; check IMAGE_STORAGE_DIR"
)
_GUARD_STOPPED: Final[str] = (
    "detection stopped: %d frames in a row have no file; check IMAGE_STORAGE_DIR"
)
_GUARD_STILL_ON: Final[str] = (
    "detection stopped: frames have no file (storage guard on since an earlier run); "
    "check IMAGE_STORAGE_DIR and restart the worker"
)


def _check_version(runtime: DetectionRuntime, session_factory: SessionFactory) -> StopReason | None:
    """Step 1: the active version and the regions; a stop reason, or None to go on."""
    try:
        with session_factory() as session:
            latest = read_active_detector(session)
            region_count = camera_regions_repo.count_active_regions(session)
    except SQLAlchemyError as exc:
        logger.error(
            "detection stopped: the database could not be read (%s)", describe_exception(exc)
        )
        return "database_error"
    except DataSourceMismatchError:
        logger.error(
            "detection skipped: the active detector version's training data source does not "
            "match the mode; activate a valid version and restart the worker"
        )
        return "version_changed"
    except ValueError:
        logger.error(
            "detection skipped: the active detector version has invalid hyperparameters; "
            "activate a valid version and restart the worker"
        )
        return "version_changed"

    if latest is None:
        logger.warning("detection skipped: no active detector version")
        return "no_active_detector"
    current = runtime.current()
    if latest.version_id != current.version_id:
        if latest.detection == current.detection and latest.features == current.features:
            runtime.switch_version(latest)
            logger.info(
                "detector version switched to %s (same weights and settings)", latest.version
            )
        else:
            logger.error(
                "the active detector version changed and its detection settings differ; "
                "restart the worker to load it"
            )
            return "version_changed"
    if region_count == 0:
        logger.warning("detection skipped: no camera has an active region")
        return "no_active_region"
    return None


def _analysis_loop(
    runtime: DetectionRuntime,
    session_factory: SessionFactory,
    counts: _RunCounts,
    excluded: set[int],
    *,
    settings: Settings,
    storage_root: Path,
    deadline: Deadline,
    now: UtcNow,
    perf_counter: Callable[[], float],
) -> StopReason | None:
    """Step 2: analyse frames, newest first, until none is left or the deadline passed."""
    detector_errors_in_a_row = 0
    while not deadline.expired():
        # After MISSING_FILE_STOP - 1 missing files in a row (counted over every
        # run of this process), a missing file no longer expires its frame: the
        # folder itself is probably wrong. Once the guard has stopped a run, no
        # missing file expires a frame until the worker restarts.
        tripped = runtime.storage_guard_tripped()
        expire_missing = not tripped and runtime.missing_in_a_row() < MISSING_FILE_STOP - 1
        try:
            outcome = analyse_next_frame(
                runtime,
                session_factory,
                settings=settings,
                storage_root=storage_root,
                exclude_ids=excluded | runtime.given_up_ids(),
                now=now,
                perf_counter=perf_counter,
                expire_missing=expire_missing,
            )
        except SQLAlchemyError as exc:
            logger.error(
                "detection stopped: the database could not be used (%s)", describe_exception(exc)
            )
            return "database_error"

        if outcome.status == "none_left":
            return None
        counts.count_pool(outcome.pool)
        image_id = outcome.image_id

        # The count of detector errors in a row (on different frames).
        if outcome.detector_failed:
            detector_errors_in_a_row += 1
        else:
            detector_errors_in_a_row = 0
        # The count of missing files in a row; an outcome that found the file of an
        # older frame than the last missing one resets it (record_file_found).
        missing_in_a_row = 0
        if outcome.missing_file:
            missing_in_a_row = runtime.record_missing_file(outcome.order_key)
        elif outcome.status in ("processed", "invalid", "failed"):
            runtime.record_file_found(outcome.order_key)

        if outcome.status == "processed":
            counts.frames_analysed += 1
            counts.rows_written += outcome.rows_written
        elif outcome.status == "invalid":
            counts.frames_invalid += 1
        elif outcome.status == "expired":
            counts.frames_expired_missing += 1
        elif outcome.status == "skipped":
            if image_id is not None:
                excluded.add(image_id)
            counts.frames_skipped += 1
        elif outcome.status == "failed":
            if image_id is None:
                # Nothing was claimed, so nothing can be excluded: stop, never spin.
                logger.error("detection stopped: no frame could be claimed")
                return "database_error"
            excluded.add(image_id)
            if outcome.missing_file:
                # The storage guard (JOBD-2a step 2); not the frame's fault.
                if tripped:
                    logger.error(_GUARD_STILL_ON)
                else:
                    runtime.trip_storage_guard()
                    logger.error(_GUARD_STOPPED, missing_in_a_row)
                return "storage_unavailable"
            counts.count_failure(runtime, image_id)

        if detector_errors_in_a_row >= MAX_DETECTOR_ERRORS_IN_A_ROW:
            logger.error("the detector failed: %s", DetectorRunError.__name__)
            return "detector_error"
    return None


def _expiry_loop(
    runtime: DetectionRuntime,
    session_factory: SessionFactory,
    counts: _RunCounts,
    excluded: set[int],
    *,
    settings: Settings,
    storage_root: Path,
    deadline: Deadline,
    now: UtcNow,
) -> StopReason | None:
    """Step 3: expire old pending frames of cameras without an active region (JOBD-8)."""
    if runtime.storage_guard_tripped():
        # Frames had no file: no frame is expired as "missing" until a restart.
        logger.error(_GUARD_STILL_ON)
        return "storage_unavailable"
    expired = 0
    failures = 0
    while (
        not deadline.expired()
        and expired < EXPIRE_MAX_PER_RUN
        and failures < EXPIRE_MAX_FAILURES_PER_RUN
    ):
        if not storage_root.is_dir():
            logger.error(_STORAGE_UNAVAILABLE)
            return "storage_unavailable"
        expire_missing = runtime.missing_in_a_row(expiry=True) < MISSING_FILE_STOP - 1
        try:
            outcome = expire_next_frame(
                runtime,
                session_factory,
                settings=settings,
                storage_root=storage_root,
                exclude_ids=excluded | runtime.given_up_ids(),
                now=now,
                expire_missing=expire_missing,
            )
        except SQLAlchemyError as exc:
            logger.error(
                "detection stopped: the database could not be used (%s)", describe_exception(exc)
            )
            return "database_error"
        if outcome.status == "none_left":
            return None
        counts.count_pool(outcome.pool)
        missing_in_a_row = 0
        if outcome.missing_file:
            missing_in_a_row = runtime.record_missing_file(None, expiry=True)
        elif outcome.file_found:
            runtime.record_file_found(None, expiry=True)
        if outcome.status == "expired":
            expired += 1
            counts.frames_expired_no_region += 1
        elif outcome.status == "failed":
            if outcome.image_id is None:
                logger.error("detection stopped: no expirable frame could be claimed")
                return "database_error"
            if outcome.missing_file:
                # The storage guard of the expiry: not the frame's fault.
                excluded.add(outcome.image_id)
                runtime.trip_storage_guard()
                logger.error(_GUARD_STOPPED, missing_in_a_row)
                return "storage_unavailable"
            failures += 1
            excluded.add(outcome.image_id)
            counts.count_failure(runtime, outcome.image_id)
    return None


def _pending_left(session_factory: SessionFactory) -> int | None:
    """Step 4: the number of pending frames, or None when it cannot be read."""
    try:
        with session_factory() as session:
            return traffic_images_repo.count_pending_frames(session)
    except Exception as exc:
        logger.warning("the pending frames could not be counted (%s)", describe_exception(exc))
        return None


def run_detection(
    runtime: DetectionRuntime,
    session_factory: SessionFactory,
    *,
    settings: Settings,
    storage_root: Path,
    deadline: Deadline,
    now: UtcNow,
    perf_counter: Callable[[], float] = time.perf_counter,
) -> DetectionRunResult:
    """One run of the detection job (JOBD-2a): analysis, expiry, count, summary line."""
    with runtime.running():
        started = perf_counter()
        counts = _RunCounts()
        excluded: set[int] = set()
        stopped: StopReason | None = None

        # 0. The storage guard: a folder that cannot be seen is not "no files".
        if not storage_root.is_dir():
            logger.error(_STORAGE_UNAVAILABLE)
            stopped = "storage_unavailable"

        # 1. The active version and the regions.
        if stopped is None:
            stopped = _check_version(runtime, session_factory)

        # 2. The analysis loop.
        if stopped is None:
            stopped = _analysis_loop(
                runtime,
                session_factory,
                counts,
                excluded,
                settings=settings,
                storage_root=storage_root,
                deadline=deadline,
                now=now,
                perf_counter=perf_counter,
            )

        # 3. The expiry loop, only when the analysis found no more frame.
        if stopped is None:
            stopped = _expiry_loop(
                runtime,
                session_factory,
                counts,
                excluded,
                settings=settings,
                storage_root=storage_root,
                deadline=deadline,
                now=now,
            )

        if stopped is None:
            stopped = "deadline" if deadline.expired() else "done"

        # 4. What is still waiting.
        pending_left = _pending_left(session_factory)

        result = DetectionRunResult(
            frames_analysed=counts.frames_analysed,
            rows_written=counts.rows_written,
            frames_invalid=counts.frames_invalid,
            frames_expired_missing=counts.frames_expired_missing,
            frames_expired_no_region=counts.frames_expired_no_region,
            frames_failed=counts.frames_failed,
            frames_skipped=counts.frames_skipped,
            frames_given_up=counts.frames_given_up,
            pool_copied=counts.pool_copied,
            pending_left=pending_left,
            stopped=stopped,
        )
        # 5. ONE summary line (seconds is a duration only).
        logger.info(
            "detection finished: frames_analysed=%d rows_written=%d invalid=%d "
            "expired_missing=%d expired_no_region=%d failed=%d skipped=%d given_up=%d "
            "pool_copied=%d pending_left=%s stopped=%s seconds=%.1f",
            result.frames_analysed,
            result.rows_written,
            result.frames_invalid,
            result.frames_expired_missing,
            result.frames_expired_no_region,
            result.frames_failed,
            result.frames_skipped,
            result.frames_given_up,
            result.pool_copied,
            "unknown" if pending_left is None else str(pending_left),
            result.stopped,
            perf_counter() - started,
        )
        if pending_left is not None and pending_left > BACKLOG_WARNING_FRAMES:
            logger.warning("detection backlog: %d pending frames", pending_left)
        return result
