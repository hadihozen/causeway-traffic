"""Service for the /traffic endpoints.

Phase 3: the list of checkpoints (list_checkpoints, unchanged).
Phase 4: the stored camera frames of a checkpoint (list_checkpoint_images) and
the bytes of one stored frame (read_image_file).
Phase 5: the traffic measured by the worker's detector: the current traffic of
every checkpoint (current_traffic), of one checkpoint (checkpoint_traffic) and
its 5-minute history (checkpoint_history). Contract section 13.

The module exists so that the rule "routers call services, services call
repositories" has no exception: the traffic router never runs a query.

Every value in an answer is read from the database in the request that asks
for it. No checkpoint name, coordinate, pairing or camera id is typed into
the code.

This module is loaded by the API process. It calls no external source and
loads no model: the frames were fetched and analysed earlier by the worker,
and this module only reads their rows and their files (Phase 4 contract,
section 12.2). From app.ml it imports app.ml.scoring and app.ml.read_levels,
which need the standard library alone (no numpy, OpenCV or PyTorch; contract
API-14, Phase 8 CV8-2).

The Phase 5 rules in short (each is explained where it is applied below):
- only CONFIRMED active regions count; unconfirmed ones are only counted
  (API-6);
- figures are given only when every confirmed region of a checkpoint and
  direction has a current row (API-7);
- the congestion score is a proxy from 0 to 100, never a waiting time, and a
  level is given only from the provisional thresholds of the rows' own
  detector version (API-8, API-9);
- the detector's status and accuracy text go with its counts (API-15);
- the Malaysian checkpoints get the paired checkpoint's level, never its
  counts (API-10).

Phase 8 (contract section 5, TR8-1 to TR8-8): the read-time level of
database_design 4.4. Each answer reads the serving forecaster ONCE. When one
serves and was trained on this process's data source, its rule replaces the
provisional one: the score of every region row is worked out again with the
forecaster's references (the stored score is not used), the region scores of
a block or bucket are averaged and the mean is classified with the
forecaster's class thresholds (app.ml.read_levels). Without such a
forecaster every field is exactly as in Phase 5. level_rule names the rule
that applied in every answer.
"""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, describe_exception
from app.core.logging import get_logger
from app.ml import read_levels, scoring
from app.models import Camera, CameraRegion, Location, ModelVersion, TrafficImage, TrafficRecord
from app.models.vocab import DIRECTIONS
from app.repositories import cameras as cameras_repo
from app.repositories import forecasters as forecasters_repo
from app.repositories import image_reads as image_reads_repo
from app.repositories import level_reads as level_reads_repo
from app.repositories import locations as locations_repo
from app.repositories import traffic_reads as traffic_reads_repo
from app.schemas import levels
from app.schemas.levels import LevelRule
from app.schemas.traffic import (
    HISTORY_BUCKET_SECONDS,
    IMAGE_FILE_PATH,
    CameraImage,
    CheckpointCamera,
    CheckpointHistoryResponse,
    CheckpointImagesResponse,
    CheckpointListResponse,
    CheckpointResponse,
    CheckpointTraffic,
    CheckpointTrafficResponse,
    DirectionHistory,
    DirectionTraffic,
    HistoryBucket,
    PairedCheckpoint,
    PairedEstimate,
    RegionReading,
    TrafficCurrentResponse,
    TypeShares,
    VehicleCounts,
)
from app.services import image_storage

logger = get_logger(__name__)


def _checkpoint_response(location: Location, pair: Location | None) -> CheckpointResponse:
    """Turn one locations row and its partner row (or None) into the response shape."""
    paired_checkpoint: PairedCheckpoint | None = None
    if pair is not None:
        paired_checkpoint = PairedCheckpoint(id=pair.id, code=pair.code, name=pair.name)
    return CheckpointResponse(
        id=location.id,
        code=location.code,
        name=location.name,
        country_code=location.country_code,
        crossing=location.crossing,
        latitude=location.latitude,
        longitude=location.longitude,
        has_camera_coverage=location.has_camera_coverage,
        paired_checkpoint=paired_checkpoint,
    )


def list_checkpoints(session: Session) -> CheckpointListResponse:
    """Return every checkpoint, ordered by id, each with its paired checkpoint.

    Read-only, so nothing is committed.
    """
    rows = locations_repo.list_locations_with_pairs(session)
    return CheckpointListResponse(
        checkpoints=[_checkpoint_response(location, pair) for location, pair in rows]
    )


def _camera_image(row: TrafficImage) -> CameraImage:
    """Turn one traffic_images row into the response shape.

    source_url and storage_path are left out on purpose: the app gets a path
    on THIS API (file_url) and nothing else.
    """
    return CameraImage(
        id=row.id,
        captured_at=row.captured_at,
        fetched_at=row.fetched_at,
        width=row.width,
        height=row.height,
        file_size_bytes=row.file_size_bytes,
        status=row.status,
        file_url=IMAGE_FILE_PATH.format(image_id=row.id),
    )


def _checkpoint_camera(
    session: Session, camera: Camera, *, per_camera: int, before: datetime | None
) -> CheckpointCamera:
    """Read the newest servable frames of one camera and build its part of the answer."""
    frames = image_reads_repo.list_servable_frames(
        session, camera_id=camera.id, limit=per_camera, before=before
    )
    return CheckpointCamera(
        camera_id=camera.source_camera_id,
        description=camera.description,
        latitude=camera.latitude,
        longitude=camera.longitude,
        # Of ANY status and without the "before" filter: it shows that a
        # camera stands still when it is newer than the newest picture.
        newest_captured_at=image_reads_repo.newest_capture_time(session, camera_id=camera.id),
        images=[_camera_image(frame) for frame in frames],
    )


def list_checkpoint_images(
    session: Session,
    *,
    checkpoint_code: str,
    per_camera: int,
    before: datetime | None,
    now: datetime,
) -> CheckpointImagesResponse:
    """Return the newest stored frames of each active camera of one checkpoint.

    Raises NotFoundError for an unknown checkpoint code.

    A checkpoint without cameras (JB_CIQ, SECOND_LINK) gets an empty "cameras"
    list and the name of its paired checkpoint. A picture is never returned
    under a checkpoint it was not taken at. Read-only, so nothing is committed.
    """
    location = locations_repo.get_location_by_code(session, checkpoint_code)
    if location is None:
        raise NotFoundError()

    paired_checkpoint: PairedCheckpoint | None = None
    if location.paired_location_id is not None:
        pair = locations_repo.get_location_by_id(session, location.paired_location_id)
        if pair is not None:
            paired_checkpoint = PairedCheckpoint(id=pair.id, code=pair.code, name=pair.name)

    # The cameras come from the table "cameras" (the active ones of this
    # checkpoint, ordered by id). The two Malaysian checkpoints have none.
    cameras = cameras_repo.list_active_cameras(session, location_id=location.id)
    return CheckpointImagesResponse(
        checkpoint_code=location.code,
        checkpoint_name=location.name,
        has_camera_coverage=location.has_camera_coverage,
        paired_checkpoint=paired_checkpoint,
        retrieved_at=now,
        cameras=[
            _checkpoint_camera(session, camera, per_camera=per_camera, before=before)
            for camera in cameras
        ],
    )


def read_image_file(
    session: Session, *, image_id: int, storage_root: Path, max_bytes: int
) -> bytes:
    """Return the JPEG bytes of a servable frame. Raises NotFoundError in every other case.

    "Every other case" is: no row with this id, a row whose status is not
    'pending' or 'processed', a row without a storage_path, a stored path
    that is not a safe key below the storage folder, and a file that is
    missing, is not a regular file, cannot be read or is larger than
    max_bytes. All of them give the same 404, so the answer tells nothing
    about what exists.

    The client never sends a path. Only the integer id arrives; the path
    comes from the database and is checked by image_storage before any file
    is opened.
    """
    frame = image_reads_repo.get_servable_frame(session, image_id=image_id)
    if frame is None or frame.storage_path is None:
        raise NotFoundError()

    try:
        return image_storage.read_image(storage_root, frame.storage_path, max_bytes=max_bytes)
    except image_storage.StoragePathError:
        # A stored key that would leave the storage folder. This should never
        # happen (the collector builds every key itself), so it is worth an
        # ERROR line. Only the id is logged, never the key.
        logger.error("image %d has an unsafe storage key; the file was not read", image_id)
        raise NotFoundError() from None
    except FileNotFoundError:
        # The row says a file is held, but it is not there (or it is not a
        # regular file).
        raise NotFoundError() from None
    except ValueError:
        # The file is larger than the limit (IMAGE_MAX_BYTES).
        raise NotFoundError() from None
    except OSError as exc:
        # The file exists but could not be read (for example another program
        # holds it open). Only the class name is logged: the message of an
        # OSError holds the full path.
        logger.warning("image %d could not be read (%s)", image_id, describe_exception(exc))
        raise NotFoundError() from None


# ---------------------------------------------------------------------
# Phase 5: traffic measured by the detector (contract section 13)
# ---------------------------------------------------------------------
# The two values of hyperparameters.selection.status that are shown (API-15).
_DETECTOR_STATUSES: tuple[str, ...] = ("provisional", "final")
# What a model_versions row names in thresholds_version ("detector/<version>").
_THRESHOLDS_PREFIX = "detector/"


def _utc(value: datetime) -> datetime:
    """The same moment in UTC. A time without a time zone is a programming mistake."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("a time without a time zone reached the traffic service")
    return value.astimezone(UTC)


def _utc_or_none(value: datetime | None) -> datetime | None:
    """_utc for a value that may be None."""
    return None if value is None else _utc(value)


def _paired_checkpoint(pair: Location | None) -> PairedCheckpoint | None:
    """The short form of the paired checkpoint, or None."""
    if pair is None:
        return None
    return PairedCheckpoint(id=pair.id, code=pair.code, name=pair.name)


def _pair_of(session: Session, location: Location) -> Location | None:
    """The checkpoint at the other end of the crossing (locations.paired_location_id)."""
    if location.paired_location_id is None:
        return None
    return locations_repo.get_location_by_id(session, location.paired_location_id)


def _region_row(record: TrafficRecord) -> scoring.RegionRow:
    """One stored traffic_records row in the form scoring.combine_rows needs."""
    return scoring.RegionRow(
        region_id=record.camera_region_id,
        observed_at=_utc(record.observed_at),
        car_count=record.car_count,
        motorcycle_count=record.motorcycle_count,
        bus_count=record.bus_count,
        heavy_vehicle_count=record.heavy_vehicle_count,
        vehicle_density=float(record.vehicle_density),
        median_spacing=record.median_spacing,
        is_saturated=record.is_saturated,
        congestion_score=record.congestion_score,
        mean_detection_confidence=record.mean_detection_confidence,
        detector_model_version_id=record.detector_model_version_id,
    )


@dataclass(frozen=True, slots=True)
class _DetectorFacts:
    """What the answers say about one detector version (API-8, API-15)."""

    version: str | None  # model_versions.version
    status: str | None  # hyperparameters.selection.status, when "provisional" or "final"
    accuracy: str | None  # hyperparameters.selection.accuracy, when it is a text
    hyperparameters: Mapping[str, Any] | None


_NO_DETECTOR = _DetectorFacts(version=None, status=None, accuracy=None, hyperparameters=None)


def _detector_facts(version: ModelVersion | None) -> _DetectorFacts:
    """Read the version string, status and accuracy text of one detector version (API-15).

    Plain dictionary access on the stored hyperparameters: the API does not
    load app.ml.detector_config (CV-API rule). A value of another type or a
    missing value gives None, never a guess.
    """
    if version is None:
        return _NO_DETECTOR
    hyperparameters = version.hyperparameters if isinstance(version.hyperparameters, dict) else {}
    status: str | None = None
    accuracy: str | None = None
    selection = hyperparameters.get("selection")
    if isinstance(selection, Mapping):
        raw_status = selection.get("status")
        if isinstance(raw_status, str) and raw_status in _DETECTOR_STATUSES:
            status = raw_status
        raw_accuracy = selection.get("accuracy")
        if isinstance(raw_accuracy, str):
            accuracy = raw_accuracy
    return _DetectorFacts(
        version=version.version, status=status, accuracy=accuracy, hyperparameters=hyperparameters
    )


def _facts_for(version_id: int | None, versions: Mapping[int, ModelVersion]) -> _DetectorFacts:
    """_detector_facts for a version id (None: no row, mixed versions or a synthetic row)."""
    if version_id is None:
        return _NO_DETECTOR
    return _detector_facts(versions.get(version_id))


_MIXED_VERSIONS: Final[str] = "mixed detector versions: "


def _combined_facts(
    combined: scoring.Combined, versions: Mapping[int, ModelVersion]
) -> _DetectorFacts:
    """The detector facts of combined rows (API-15, API-15a).

    One version: its own facts. Rows of SEVERAL versions (for up to
    TRAFFIC_CURRENT_MAX_AGE_SECONDS after a version switch) have no single
    version, so detector_version stays None, but the summed counts must still
    carry a status: "final" only when every version is final, otherwise
    "provisional" (also when a status is unknown), and an accuracy text that
    names every version with its own accuracy text.
    """
    if not combined.mixed_detector_versions:
        return _facts_for(combined.detector_model_version_id, versions)
    facts = [_facts_for(version_id, versions) for version_id in combined.detector_model_version_ids]
    status = "final" if facts and all(item.status == "final" for item in facts) else "provisional"
    accuracy = _MIXED_VERSIONS + "; ".join(
        f"{item.version or 'unknown version'}: {item.accuracy or 'accuracy unknown'}"
        for item in facts
    )
    return _DetectorFacts(version=None, status=status, accuracy=accuracy, hyperparameters=None)


@dataclass(frozen=True, slots=True)
class _Level:
    """A congestion level with the version whose thresholds gave it, or the reason for none."""

    level: str | None
    reason: str | None  # None exactly when level is not None
    thresholds_version: str | None


def _level(
    combined: scoring.Combined, detector: _DetectorFacts, *, location_code: str, direction: str
) -> _Level:
    """The level of combined rows from their one detector version (API-8, LEVEL-2).

    The scoring block is read from the rows' own detector version. A scoring
    block that cannot be read gives "thresholds_invalid", but only after the
    earlier reasons of LEVEL-2 (incomplete, mixed versions, no score), so the
    order of the reasons stays the one of scoring.level_for.
    """
    config: scoring.ScoringConfig | None = None
    scoring_is_invalid = False
    if detector.hyperparameters is not None:
        try:
            config = scoring.parse_scoring(detector.hyperparameters)
        except scoring.ScoringFormatError:
            scoring_is_invalid = True
    result = scoring.level_for(combined, config, location_code=location_code, direction=direction)
    if result.level is None:
        reason = result.reason
        if scoring_is_invalid and reason == "no_thresholds":
            reason = "thresholds_invalid"
        return _Level(level=None, reason=reason, thresholds_version=None)
    # A level needs a config, so the rows have one detector version with a name.
    return _Level(
        level=result.level,
        reason=None,
        thresholds_version=f"{_THRESHOLDS_PREFIX}{detector.version}",
    )


def _vehicle_counts(combined: scoring.Combined) -> VehicleCounts | None:
    """The summed counts of a complete combination, else None."""
    if not combined.complete or combined.total_vehicle_count is None:
        return None
    return VehicleCounts(
        car=combined.car_count or 0,
        motorcycle=combined.motorcycle_count or 0,
        bus=combined.bus_count or 0,
        heavy_vehicle=combined.heavy_vehicle_count or 0,
        total=combined.total_vehicle_count,
    )


# ---------------------------------------------------------------------
# Phase 8: the level from the serving forecaster (contract section 5)
# ---------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class _Serving:
    """The serving forecaster's level rule and the region facts it needs (TR8-1)."""

    rule: read_levels.ServingLevelRule
    keys: Sequence[read_levels.RegionKey]  # every camera_regions row with its key
    # (location_id, direction) -> the region keys the forecaster was trained with.
    trained: Mapping[tuple[int, str], frozenset[str]]


def _read_serving(session: Session, *, data_source: str) -> _Serving | None:
    """Read the serving forecaster ONCE and, only with a usable rule, every region key.

    None when no row serves or when the serving row was trained on another
    data source than this process reads (LV-2). Then no other query runs
    (TR8-8) and every answer keeps the Phase 5 rule (TR8-2).
    """
    row = forecasters_repo.get_serving_version(session)
    if row is None:
        return None
    hyperparameters = row.hyperparameters if isinstance(row.hyperparameters, dict) else None
    rule = read_levels.serving_rule(
        model_version_id=row.id,
        model_type=row.model_type,
        version=row.version,
        training_data_source=row.training_data_source,
        hyperparameters=hyperparameters,
        data_source=data_source,
    )
    if rule is None:
        return None
    keys = level_reads_repo.region_keys(session)
    return _Serving(rule=rule, keys=keys, trained=read_levels.trained_keys_by_pair(rule, keys))


def _level_rule(serving: _Serving | None) -> LevelRule:
    """The level_rule field of the three answers (TR8-6)."""
    if serving is None:
        return levels.level_rule_for(
            label=None, training_data_source=None, provisional_fallback=True
        )
    return levels.level_rule_for(
        label=serving.rule.label,
        training_data_source=serving.rule.training_data_source,
        provisional_fallback=True,
    )


def _region_key(source_camera_id: str, region: CameraRegion) -> str:
    """The reference key of a region: "<source_camera_id>/<region name>"."""
    return f"{source_camera_id}/{region.name}"


def _read_frame_sizes(
    session: Session, records: Sequence[TrafficRecord]
) -> dict[int, tuple[int | None, int | None]]:
    """The frame size of every image these rows were measured on (one query at most)."""
    return level_reads_repo.frame_sizes(
        session, image_ids={record.image_id for record in records if record.image_id is not None}
    )


def _like_training(
    record: TrafficRecord,
    serving: _Serving,
    versions: Mapping[int, ModelVersion],
    frame_sizes: Mapping[int, tuple[int | None, int | None]],
) -> bool:
    """True when this row was made like the forecaster's training rows (LV-5)."""
    width: int | None = None
    height: int | None = None
    if record.image_id is not None:
        width, height = frame_sizes.get(record.image_id, (None, None))
    detector_hyperparameters: Mapping[str, Any] | None = None
    if record.detector_model_version_id is not None:
        version = versions.get(record.detector_model_version_id)
        if version is not None and isinstance(version.hyperparameters, dict):
            detector_hyperparameters = version.hyperparameters
    return read_levels.row_like_training(
        data_source=record.data_source,
        image_width=width,
        image_height=height,
        detector_hyperparameters=detector_hyperparameters,
        rule=serving.rule,
    )


def _recomputed_score(serving: _Serving, region_key: str, record: TrafficRecord) -> float | None:
    """The region score worked out again with the forecaster's references (TR8-3).

    None when the forecaster's scoring block is unreadable or the region has
    no reference. The stored score is never used under this rule.
    """
    return scoring.region_score(
        serving.rule.config,
        region_key,
        total_vehicle_count=record.total_vehicle_count,
        vehicle_density=float(record.vehicle_density),
        median_spacing=record.median_spacing,
    )


def _serving_level(
    serving: _Serving,
    found: Sequence[tuple[str, TrafficRecord]],
    *,
    location: Location,
    direction: str,
    versions: Mapping[int, ModelVersion],
    frame_sizes: Mapping[int, tuple[int | None, int | None]],
) -> read_levels.ReadLevel:
    """The level of one block or bucket with the serving forecaster's rule (LV-6).

    found: one (region key, kept row) per confirmed region that has a row.
    """
    rows = [
        read_levels.LevelRow(
            region_key=key,
            total_vehicle_count=record.total_vehicle_count,
            vehicle_density=float(record.vehicle_density),
            median_spacing=record.median_spacing,
            like_training=_like_training(record, serving, versions, frame_sizes),
        )
        for key, record in found
    ]
    return read_levels.serving_level(
        rows,
        expected_keys=read_levels.current_keys(
            serving.keys, location_id=location.id, direction=direction
        ),
        trained_keys=serving.trained.get((location.id, direction), frozenset()),
        rule=serving.rule,
        location_code=location.code,
        direction=direction,
    )


@dataclass(frozen=True, slots=True)
class _CurrentData:
    """Everything one current answer needs, read in four queries at most (six with a
    serving forecaster)."""

    # (location_id, direction) -> the active regions with their camera's
    # source_camera_id, in the order of list_active_regions_with_cameras.
    regions: Mapping[tuple[int, str], Sequence[tuple[CameraRegion, str]]]
    records: Mapping[int, TrafficRecord]  # region id -> its newest current row
    versions: Mapping[int, ModelVersion]  # model_versions.id -> row
    serving: _Serving | None  # Phase 8: the serving forecaster's rule, or None
    # Phase 8: image id -> (width, height) of the rows' frames; {} without a rule.
    frame_sizes: Mapping[int, tuple[int | None, int | None]]


def _read_current_data(
    session: Session,
    *,
    location_ids: set[int],
    now: datetime,
    max_age_seconds: int,
    data_source: str,
    serving: _Serving | None,
) -> _CurrentData:
    """Read the active regions of these checkpoints, the newest current row of each
    confirmed one, and the detector versions of those rows (API-4). With a serving
    forecaster also the frame sizes of those rows, in one more query (TR8-3)."""
    regions: dict[tuple[int, str], list[tuple[CameraRegion, str]]] = defaultdict(list)
    for region, source_camera_id in traffic_reads_repo.list_active_regions_with_cameras(session):
        if region.location_id in location_ids:
            regions[(region.location_id, region.direction)].append((region, source_camera_id))
    confirmed_ids = [
        region.id for items in regions.values() for region, _ in items if region.is_confirmed
    ]
    # "Current" means: observed in the last max_age_seconds, up to the request
    # time. Only rows of this process's data_source are read (SET-6).
    rows = traffic_reads_repo.latest_records(
        session,
        region_ids=confirmed_ids,
        observed_after=now - timedelta(seconds=max_age_seconds),
        observed_until=now,
        data_source=data_source,
    )
    version_ids = {
        row.detector_model_version_id for row in rows if row.detector_model_version_id is not None
    }
    versions = traffic_reads_repo.detector_versions(session, ids=version_ids)
    frame_sizes = _read_frame_sizes(session, rows) if serving is not None else {}
    return _CurrentData(
        regions=dict(regions),
        records={row.camera_region_id: row for row in rows},
        versions=versions,
        serving=serving,
        frame_sizes=frame_sizes,
    )


def _region_reading(
    region: CameraRegion,
    source_camera_id: str,
    record: TrafficRecord,
    versions: Mapping[int, ModelVersion],
    serving: _Serving | None,
) -> RegionReading:
    """One confirmed region's newest row in the response shape.

    With a serving forecaster the region score is worked out again with its
    references (TR8-3), so one answer never mixes stored and recomputed scores.
    """
    detector = _facts_for(record.detector_model_version_id, versions)
    congestion_score = record.congestion_score
    if serving is not None:
        congestion_score = _recomputed_score(serving, _region_key(source_camera_id, region), record)
    return RegionReading(
        region_name=region.name,
        camera_id=source_camera_id,
        observed_at=_utc(record.observed_at),
        image_id=record.image_id,
        counts=VehicleCounts(
            car=record.car_count,
            motorcycle=record.motorcycle_count,
            bus=record.bus_count,
            heavy_vehicle=record.heavy_vehicle_count,
            total=record.total_vehicle_count,
        ),
        vehicle_density=float(record.vehicle_density),
        median_spacing=record.median_spacing,
        is_saturated=record.is_saturated,
        congestion_score=congestion_score,
        mean_detection_confidence=record.mean_detection_confidence,
        detector_version=detector.version,
        detector_status=detector.status,
        detector_accuracy=detector.accuracy,
    )


def _camera_block(location: Location, direction: str, data: _CurrentData) -> DirectionTraffic:
    """The current traffic of a checkpoint WITH cameras in one direction (API-4 to API-9)."""
    active = data.regions.get((location.id, direction), ())
    # API-6: unconfirmed regions are measured and stored, but they never enter
    # the readings, the counts or the level. They are only counted.
    confirmed = [(region, camera) for region, camera in active if region.is_confirmed]
    found = [
        (region, camera, data.records[region.id])
        for region, camera in confirmed
        if region.id in data.records
    ]
    combined = scoring.combine_rows(
        [_region_row(record) for _, _, record in found],
        [region.id for region, _ in confirmed],
    )

    # API-7: the first status that applies.
    if not confirmed:
        status = "no_confirmed_region"
    elif not found:
        status = "no_recent_data"
    elif not combined.complete:
        status = "incomplete"
    else:
        status = "ok"

    detector = _combined_facts(combined, data.versions)
    is_ok = status == "ok"
    # The score of the block: the mean STORED score under the Phase 5 rule,
    # the RECOMPUTED bucket score under the serving forecaster's rule (TR8-3).
    block_score = combined.congestion_score if is_ok else None
    if not is_ok:
        # API-8: for the other statuses the reason is the status itself.
        level = _Level(level=None, reason=status, thresholds_version=None)
    elif data.serving is None:
        level = _level(combined, detector, location_code=location.code, direction=direction)
    else:
        # TR8-3: the newest row of each confirmed region (the current reading).
        read = _serving_level(
            data.serving,
            [(_region_key(camera, region), record) for region, camera, record in found],
            location=location,
            direction=direction,
            versions=data.versions,
            frame_sizes=data.frame_sizes,
        )
        level = _Level(
            level=read.level, reason=read.reason, thresholds_version=read.thresholds_version
        )
        block_score = read.score

    counts = _vehicle_counts(combined) if is_ok else None
    type_shares: TypeShares | None = None
    if counts is not None:
        type_shares = TypeShares(
            **scoring.type_shares(
                car=counts.car,
                motorcycle=counts.motorcycle,
                bus=counts.bus,
                heavy_vehicle=counts.heavy_vehicle,
            )
        )
    # API-5: one reading per row found, also when the block is incomplete, so
    # the app can see what exists. Ordered by camera, then region name.
    readings = [
        _region_reading(region, camera, record, data.versions, data.serving)
        for region, camera, record in sorted(
            found, key=lambda item: (item[0].camera_id, item[0].name)
        )
    ]
    return DirectionTraffic(
        direction=direction,
        status=status,
        regions_confirmed=len(confirmed),
        regions_unconfirmed=len(active) - len(confirmed),
        regions_reporting=combined.reporting,
        observed_from=combined.observed_from,
        observed_to=combined.observed_to,
        counts=counts,
        type_shares=type_shares,
        counts_are_lower_bound=combined.any_saturated if is_ok else None,
        vehicle_density=combined.vehicle_density if is_ok else None,
        median_spacing=combined.median_spacing if is_ok else None,
        saturated_fraction=combined.saturated_fraction if is_ok else None,
        mean_detection_confidence=combined.mean_detection_confidence if is_ok else None,
        congestion_score=block_score,
        congestion_level=level.level,
        # Only the Phase 5 rule gives a provisional level (API-8); the serving
        # forecaster's level is not provisional (TR8-3).
        level_is_provisional=data.serving is None and level.level is not None,
        level_unavailable_reason=level.reason,
        detector_version=detector.version,
        detector_status=detector.status,
        detector_accuracy=detector.accuracy,
        thresholds_version=level.thresholds_version,
        paired_estimate=None,
        regions=readings,
    )


def _no_camera_block(
    direction: str, pair: Location | None, pair_block: DirectionTraffic | None
) -> DirectionTraffic:
    """The block of a checkpoint WITHOUT cameras (JB_CIQ, SECOND_LINK) in one direction (API-10).

    No count and no figure: only the paired checkpoint's level of the same
    direction, copied and labelled as a paired estimate with LOW confidence.
    """
    paired_estimate: PairedEstimate | None = None
    if pair is not None:
        if pair_block is None:
            # The paired checkpoint has no camera either: nothing to copy.
            paired_estimate = PairedEstimate(
                basis="paired_estimate",
                source_checkpoint=pair.code,
                congestion_level=None,
                level_is_provisional=False,
                level_unavailable_reason="no_camera",
                thresholds_version=None,
                observed_to=None,
                confidence="LOW",
            )
        else:
            paired_estimate = PairedEstimate(
                basis="paired_estimate",
                source_checkpoint=pair.code,
                congestion_level=pair_block.congestion_level,
                level_is_provisional=pair_block.level_is_provisional,
                level_unavailable_reason=pair_block.level_unavailable_reason,
                thresholds_version=pair_block.thresholds_version,
                observed_to=pair_block.observed_to,
                confidence="LOW",
            )
    return DirectionTraffic(
        direction=direction,
        status="no_camera",
        regions_confirmed=0,
        regions_unconfirmed=0,
        regions_reporting=0,
        observed_from=None,
        observed_to=None,
        counts=None,
        type_shares=None,
        counts_are_lower_bound=None,
        vehicle_density=None,
        median_spacing=None,
        saturated_fraction=None,
        mean_detection_confidence=None,
        congestion_score=None,
        congestion_level=None,
        level_is_provisional=False,
        level_unavailable_reason="no_camera",
        detector_version=None,
        detector_status=None,
        detector_accuracy=None,
        thresholds_version=None,
        paired_estimate=paired_estimate,
        regions=[],
    )


def _checkpoint_traffic(
    location: Location, pair: Location | None, data: _CurrentData
) -> CheckpointTraffic:
    """Both direction blocks of one checkpoint, SG_TO_MY first (API-4, API-10)."""
    directions: list[DirectionTraffic] = []
    for direction in DIRECTIONS:
        if location.has_camera_coverage:
            directions.append(_camera_block(location, direction, data))
            continue
        pair_block = None
        if pair is not None and pair.has_camera_coverage:
            pair_block = _camera_block(pair, direction, data)
        directions.append(_no_camera_block(direction, pair, pair_block))
    return CheckpointTraffic(
        checkpoint_code=location.code,
        checkpoint_name=location.name,
        has_camera_coverage=location.has_camera_coverage,
        paired_checkpoint=_paired_checkpoint(pair),
        directions=directions,
    )


def current_traffic(
    session: Session, *, now: datetime, max_age_seconds: int, data_source: str
) -> TrafficCurrentResponse:
    """The current traffic of every checkpoint, ordered by locations.id (API-4 to API-11).

    For each checkpoint and direction the newest row of every confirmed region
    observed in the last max_age_seconds is used; figures are given only when
    every confirmed region has one. Read-only, so nothing is committed.
    """
    now = _utc(now)
    locations = locations_repo.list_locations_with_pairs(session)
    serving = _read_serving(session, data_source=data_source)
    data = _read_current_data(
        session,
        location_ids={location.id for location, _ in locations},
        now=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        serving=serving,
    )
    return TrafficCurrentResponse(
        retrieved_at=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        checkpoints=[_checkpoint_traffic(location, pair, data) for location, pair in locations],
        level_rule=_level_rule(serving),
    )


def checkpoint_traffic(
    session: Session,
    *,
    checkpoint_code: str,
    now: datetime,
    max_age_seconds: int,
    data_source: str,
) -> CheckpointTrafficResponse:
    """The current traffic of one checkpoint: the same block as in current_traffic.

    Raises NotFoundError for an unknown checkpoint code. Read-only.
    """
    now = _utc(now)
    location = locations_repo.get_location_by_code(session, checkpoint_code)
    if location is None:
        raise NotFoundError()
    pair = _pair_of(session, location)
    location_ids = {location.id}
    if pair is not None:
        # A checkpoint without cameras copies the level of its pair (API-10).
        location_ids.add(pair.id)
    serving = _read_serving(session, data_source=data_source)
    data = _read_current_data(
        session,
        location_ids=location_ids,
        now=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        serving=serving,
    )
    return CheckpointTrafficResponse(
        retrieved_at=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        checkpoint=_checkpoint_traffic(location, pair, data),
        level_rule=_level_rule(serving),
    )


def _bucket_start_seconds(observed_at: datetime) -> int:
    """floor(epoch seconds / 300) * 300: the start of the observation's bucket (API-13)."""
    return int(math.floor(_utc(observed_at).timestamp() / HISTORY_BUCKET_SECONDS)) * (
        HISTORY_BUCKET_SECONDS
    )


def _kept_records(
    records: Sequence[TrafficRecord],
    serving: _Serving,
    versions: Mapping[int, ModelVersion],
    frame_sizes: Mapping[int, tuple[int | None, int | None]],
) -> list[TrafficRecord]:
    """One row per region of a bucket under the serving rule (LV-7, TR8-5).

    The latest row like training is kept; only when a region has none in the
    bucket its latest row is kept. records come in (observed_at, id) order.
    """
    by_region: dict[int, list[TrafficRecord]] = defaultdict(list)
    for record in records:
        by_region[record.camera_region_id].append(record)
    kept: list[TrafficRecord] = []
    for region_records in by_region.values():
        flags = [
            _like_training(record, serving, versions, frame_sizes) for record in region_records
        ]
        kept.append(region_records[read_levels.kept_index(flags)])
    return kept


def _history_bucket(
    start_seconds: int,
    records: Sequence[TrafficRecord],
    expected_ids: Sequence[int],
    versions: Mapping[int, ModelVersion],
    *,
    location: Location,
    direction: str,
    serving: _Serving | None,
    keys_by_region: Mapping[int, str],
    frame_sizes: Mapping[int, tuple[int | None, int | None]],
) -> HistoryBucket:
    """One 5-minute bucket: combine_rows keeps the latest row per region (COMB-1).

    With a serving forecaster the rows are first reduced to the LV-7 row of
    each region, and the level and score come from the forecaster's rule
    (TR8-5). Every other field is computed as in Phase 5 from the kept rows.
    """
    if serving is not None:
        records = _kept_records(records, serving, versions, frame_sizes)
    combined = scoring.combine_rows([_region_row(record) for record in records], expected_ids)
    detector = _combined_facts(combined, versions)
    score = combined.congestion_score
    if serving is None:
        level = _level(combined, detector, location_code=location.code, direction=direction)
    elif not combined.complete:
        level = _Level(level=None, reason="incomplete", thresholds_version=None)
        score = None
    else:
        read = _serving_level(
            serving,
            [(keys_by_region[record.camera_region_id], record) for record in records],
            location=location,
            direction=direction,
            versions=versions,
            frame_sizes=frame_sizes,
        )
        level = _Level(
            level=read.level, reason=read.reason, thresholds_version=read.thresholds_version
        )
        score = read.score
    bucket_start = datetime.fromtimestamp(start_seconds, tz=UTC)
    return HistoryBucket(
        bucket_start=bucket_start,
        bucket_end=bucket_start + timedelta(seconds=HISTORY_BUCKET_SECONDS),
        is_complete=combined.complete,
        regions_reporting=combined.reporting,
        counts=_vehicle_counts(combined),
        vehicle_density=combined.vehicle_density,
        median_spacing=combined.median_spacing,
        saturated_fraction=combined.saturated_fraction,
        mean_detection_confidence=combined.mean_detection_confidence,
        congestion_score=score,
        congestion_level=level.level,
        level_is_provisional=serving is None and level.level is not None,
        level_unavailable_reason=level.reason,
        detector_version=detector.version,
        detector_status=detector.status,
        detector_accuracy=detector.accuracy,
        thresholds_version=level.thresholds_version,
    )


def _direction_history(
    session: Session,
    location: Location,
    direction: str,
    active: Sequence[tuple[CameraRegion, str]],
    *,
    window_start: datetime,
    window_end: datetime,
    data_source: str,
    serving: _Serving | None,
) -> DirectionHistory:
    """The buckets of one checkpoint WITH cameras in one direction (API-13).

    The regions that are confirmed and active NOW are used; their old rows
    stay valid because a region's geometry never changes (REG-9). active
    holds each region with its camera's source_camera_id.
    """
    confirmed = [(region, camera) for region, camera in active if region.is_confirmed]
    confirmed_ids = [region.id for region, _ in confirmed]
    keys_by_region = {region.id: _region_key(camera, region) for region, camera in confirmed}
    unconfirmed = len(active) - len(confirmed_ids)
    if not confirmed_ids:
        return DirectionHistory(
            direction=direction,
            status="no_confirmed_region",
            regions_confirmed=0,
            regions_unconfirmed=unconfirmed,
            buckets=[],
        )
    records = traffic_reads_repo.records_between(
        session,
        region_ids=confirmed_ids,
        start=window_start,
        end=window_end,
        data_source=data_source,
    )
    version_ids = {
        row.detector_model_version_id
        for row in records
        if row.detector_model_version_id is not None
    }
    versions = traffic_reads_repo.detector_versions(session, ids=version_ids)
    # Phase 8: the frame sizes of the window's rows, read once (TR8-5); no
    # query without a serving forecaster (TR8-8).
    frame_sizes = _read_frame_sizes(session, records) if serving is not None else {}
    # The rows come ordered by (observed_at, id), so inside a bucket the input
    # position breaks a tie of observed_at in favour of the greater id.
    by_bucket: dict[int, list[TrafficRecord]] = defaultdict(list)
    for record in records:
        by_bucket[_bucket_start_seconds(record.observed_at)].append(record)
    # Only buckets with at least one row, oldest first: nothing is filled in.
    buckets = [
        _history_bucket(
            start,
            by_bucket[start],
            confirmed_ids,
            versions,
            location=location,
            direction=direction,
            serving=serving,
            keys_by_region=keys_by_region,
            frame_sizes=frame_sizes,
        )
        for start in sorted(by_bucket)
    ]
    return DirectionHistory(
        direction=direction,
        status="ok" if buckets else "no_data",
        regions_confirmed=len(confirmed_ids),
        regions_unconfirmed=unconfirmed,
        buckets=buckets,
    )


def checkpoint_history(
    session: Session,
    *,
    checkpoint_code: str,
    direction: str | None,
    hours: int,
    end: datetime | None,
    now: datetime,
    data_source: str,
) -> CheckpointHistoryResponse:
    """The 5-minute history of one checkpoint in [end - hours, end) (API-13).

    end defaults to now. direction None gives both directions, SG_TO_MY first.
    A checkpoint without cameras gets status "no_camera" and no bucket: the
    app may ask for its paired checkpoint and must label it as such.
    Raises NotFoundError for an unknown checkpoint code. Read-only.
    """
    if hours < 1:
        raise ValueError("hours must be at least 1")
    now = _utc(now)
    location = locations_repo.get_location_by_code(session, checkpoint_code)
    if location is None:
        raise NotFoundError()
    pair = _pair_of(session, location)
    window_end = now if end is None else _utc(end)
    window_start = window_end - timedelta(hours=hours)
    directions = DIRECTIONS if direction is None else (direction,)
    serving = _read_serving(session, data_source=data_source)

    blocks: list[DirectionHistory] = []
    if not location.has_camera_coverage:
        blocks = [
            DirectionHistory(
                direction=item,
                status="no_camera",
                regions_confirmed=0,
                regions_unconfirmed=0,
                buckets=[],
            )
            for item in directions
        ]
    else:
        regions = [
            (region, camera)
            for region, camera in traffic_reads_repo.list_active_regions_with_cameras(session)
            if region.location_id == location.id
        ]
        blocks = [
            _direction_history(
                session,
                location,
                item,
                [(region, camera) for region, camera in regions if region.direction == item],
                window_start=window_start,
                window_end=window_end,
                data_source=data_source,
                serving=serving,
            )
            for item in directions
        ]
    return CheckpointHistoryResponse(
        checkpoint_code=location.code,
        checkpoint_name=location.name,
        has_camera_coverage=location.has_camera_coverage,
        paired_checkpoint=_paired_checkpoint(pair),
        retrieved_at=now,
        window_start=window_start,
        window_end=window_end,
        bucket_seconds=HISTORY_BUCKET_SECONDS,
        data_source=data_source,
        directions=blocks,
        level_rule=_level_rule(serving),
    )
