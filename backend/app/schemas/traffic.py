"""Response shapes of the /traffic endpoints.

Phase 3: GET /traffic/checkpoints (the three classes at the top, unchanged).
Phase 4: GET /traffic/{checkpoint_id}/images (the classes in the middle).
Phase 5: GET /traffic/current, GET /traffic/{checkpoint_id} and
         GET /traffic/{checkpoint_id}/history (the classes at the bottom).

The list of checkpoints is reference data read from the table "locations".
Two of its fields carry the first honesty rule of the project
(docs/architecture.md, section 6): the Malaysian checkpoints have no camera
of their own, so every figure the app shows for them is inferred from the
Singapore checkpoint at the other end of the same crossing.

  has_camera_coverage   false: this checkpoint has no camera of its own
  paired_checkpoint     the checkpoint its figures are inferred from

The API states these two facts. How they are worded on the screen (for
example "lower-confidence estimate") is the app's job.

Field names repeat the column names of "locations", so a student can compare
a response with the table in pgAdmin line by line.

Phase 8: with a serving forecaster the level comes from its references and
thresholds (database_design 4.4); level_rule says which rule applied.
"""

from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, Field

from app.schemas.common import CountryCode, Crossing, Direction
from app.schemas.levels import LevelRule


class PairedCheckpoint(BaseModel):
    """The checkpoint at the other end of the same crossing, in short form."""

    id: int
    code: str
    name: str


class CheckpointResponse(BaseModel):
    """One checkpoint, as stored in the table "locations"."""

    # The numeric id is given for information only (it is locations.id, the
    # value other tables store as location_id). The API never accepts it as
    # input: a client names a checkpoint by its code.
    id: int = Field(description="locations.id. For information only; never accepted as input.")
    code: str = Field(description="The fixed name clients use: WOODLANDS, TUAS, JB_CIQ, ...")
    name: str
    country_code: CountryCode
    crossing: Crossing
    latitude: float
    longitude: float
    has_camera_coverage: bool = Field(
        description=(
            "false: no camera covers this checkpoint. Figures shown for it are inferred "
            "from paired_checkpoint and must be labelled as lower-confidence estimates."
        ),
    )
    # None when the row names no partner. With the seeded rows every
    # checkpoint has one.
    paired_checkpoint: PairedCheckpoint | None


class CheckpointListResponse(BaseModel):
    """Answer of GET /traffic/checkpoints.

    An object with one key, not a bare list, so that a later phase can add a
    field next to "checkpoints" without breaking the app.
    """

    checkpoints: list[CheckpointResponse]


# ---------------------------------------------------------------------
# Phase 4: the stored camera frames of a checkpoint
# ---------------------------------------------------------------------
# GET /traffic/{checkpoint_id}/images returns facts about stored frames
# (metadata) and, for each frame, the path on THIS API where its bytes can be
# fetched. Two columns of "traffic_images" are deliberately not returned:
# source_url (a link to an external host; the app talks to this API only) and
# storage_path (a path on the server).

# The path of the endpoint that serves the bytes of one frame.
IMAGE_FILE_PATH: Final[str] = "/api/v1/traffic/images/{image_id}/file"
# The most frames one request may ask for per camera: one hour of frames at
# about one frame every five minutes.
MAX_IMAGES_PER_CAMERA: Final[int] = 12
# The statuses whose file may be shown. A subset of vocab.IMAGE_STATUSES:
# 'duplicate', 'invalid' and 'expired' frames are never listed or served.
ServableImageStatus = Literal["pending", "processed"]


class CameraImage(BaseModel):
    """One stored frame of one camera."""

    id: int  # traffic_images.id
    captured_at: datetime  # the capture time given by the source (UTC)
    fetched_at: datetime  # when the collector stored it
    width: int
    height: int
    file_size_bytes: int | None
    status: ServableImageStatus
    file_url: str  # IMAGE_FILE_PATH with the id filled in; a path on THIS API


class CheckpointCamera(BaseModel):
    """One active camera of a checkpoint, with its newest stored frames."""

    camera_id: str  # cameras.source_camera_id (the LTA camera id)
    description: str
    latitude: float
    longitude: float
    # The newest capture time of ANY status. When it is newer than the newest
    # picture in "images", the camera has been standing still lately (its
    # newer frames were stored as 'duplicate' rows without a file).
    newest_captured_at: datetime | None
    images: list[CameraImage]  # newest first; [] when no frame with a file is held


class CheckpointImagesResponse(BaseModel):
    """Answer of GET /traffic/{checkpoint_id}/images.

    A checkpoint without cameras (the two Malaysian checkpoints) answers with
    has_camera_coverage false and an empty "cameras" list. No picture is ever
    returned under a checkpoint it was not taken at. The app may ask again
    with the code in paired_checkpoint and must then label what it shows as
    the paired checkpoint's cameras.
    """

    checkpoint_code: str
    checkpoint_name: str
    has_camera_coverage: bool
    paired_checkpoint: PairedCheckpoint | None
    retrieved_at: datetime  # the request time
    cameras: list[CheckpointCamera]  # [] for a checkpoint without cameras


# ---------------------------------------------------------------------
# Phase 5: traffic measured by the detector in the camera regions
# ---------------------------------------------------------------------
# GET /traffic/current, GET /traffic/{checkpoint_id} and
# GET /traffic/{checkpoint_id}/history return what the worker's detector
# stored in "traffic_records" (contract section 13). Rules every answer keeps:
#
# - Only CONFIRMED camera regions count. A region that the owner has not yet
#   confirmed is measured and stored, but it is only counted in
#   regions_unconfirmed (API-6).
# - Figures are given for a checkpoint and direction only when EVERY confirmed
#   region of it has a row ("complete"); otherwise they are null (API-7).
# - The congestion score is a PROXY from 0 to 100, never a waiting time. While
#   the detector version has no reference values the score is null and no
#   level is shown (API-9).
# - A level is given only from the provisional thresholds of the rows' own
#   detector version, and is then marked provisional (API-8).
# - The detector's own status (provisional or final) and its accuracy text are
#   shown next to its counts, so unevaluated counts never look measured (API-15).
# - The Malaysian checkpoints have no camera: they get no counts, only the
#   paired checkpoint's level, labelled as a paired estimate (API-10).

# Length of one history bucket in seconds (5 minutes, ml_plan section 8). A
# starting value of this project, not a finding.
HISTORY_BUCKET_SECONDS: Final[int] = 300
# The history window when "hours" is not given, and the largest one allowed.
# Starting values of this project, not findings.
HISTORY_DEFAULT_HOURS: Final[int] = 6
HISTORY_MAX_HOURS: Final[int] = 48

CongestionLevel = Literal["LOW", "MODERATE", "HIGH", "SEVERE"]  # vocab.CONGESTION_LEVELS
DataSourceName = Literal["real", "synthetic"]  # vocab.DATA_SOURCES
# The status of one checkpoint and direction in the current answers (API-7, API-10).
DirectionStatus = Literal["ok", "incomplete", "no_recent_data", "no_confirmed_region", "no_camera"]
# hyperparameters.selection.status of a detector version (API-15).
DetectorStatus = Literal["provisional", "final"]
# Why no congestion level is given. The first three are the block statuses,
# the next five come from scoring.level_for (LEVEL-2). The last two are
# Phase 8 reasons of the serving-forecaster level (read_levels.serving_level):
# the confirmed regions are not the ones the forecaster was trained with, or a
# row was not made like the training rows (frame size or detection settings).
LevelUnavailableReason = Literal[
    "no_camera",
    "no_confirmed_region",
    "no_recent_data",
    "incomplete",
    "mixed_detector_versions",
    "score_not_available",
    "no_thresholds",
    "thresholds_invalid",
    "regions_changed",
    "rows_not_like_training",
]


class VehicleCounts(BaseModel):
    """Vehicles counted by the detector, by class. total is the sum of the four."""

    car: int
    motorcycle: int
    bus: int
    heavy_vehicle: int
    total: int


class TypeShares(BaseModel):
    """Each class count divided by the total (0.0 for every class when the total is 0)."""

    car: float
    motorcycle: float
    bus: float
    heavy_vehicle: float


class RegionReading(BaseModel):
    """The newest stored features of one confirmed region."""

    region_name: str  # camera_regions.name
    camera_id: str  # cameras.source_camera_id
    observed_at: datetime  # the frame's capture time (UTC)
    # traffic_images.id of the analysed frame. None only for a synthetic row,
    # which has no frame (demonstration database, Phase 6).
    image_id: int | None
    counts: VehicleCounts
    vehicle_density: float  # share of the region covered by vehicle boxes, 0 to 1
    median_spacing: float | None  # along the lane axis, 0 to 1; None below 3 vehicles
    is_saturated: bool  # vehicles along most of the region: counts are a lower bound
    congestion_score: float | None = Field(
        description="A proxy from 0 to 100, never a waiting time, worked out with the "
        "reference values of the rule named in level_rule (the serving forecaster, or else the "
        "row's detector version); null when that rule has no reference for the region."
    )
    mean_detection_confidence: float | None  # None when no vehicle was found
    # model_versions.version of the row. None only for a synthetic row, which
    # has no detector (demonstration database, Phase 6).
    detector_version: str | None
    detector_status: DetectorStatus | None  # API-15
    detector_accuracy: str | None  # API-15, for example "not measured: ..."


class PairedEstimate(BaseModel):
    """For JB_CIQ and SECOND_LINK: the level of the paired Singapore checkpoint, copied.

    No count is copied: counts are never shown under a checkpoint they were not
    measured at. confidence is always LOW (docs/architecture.md, rule 1).
    """

    basis: Literal["paired_estimate"]
    source_checkpoint: str  # the paired checkpoint's code
    congestion_level: CongestionLevel | None
    level_is_provisional: bool
    level_unavailable_reason: LevelUnavailableReason | None
    thresholds_version: str | None
    observed_to: datetime | None
    confidence: Literal["LOW"]


class DirectionTraffic(BaseModel):
    """The current traffic of one checkpoint in one direction."""

    direction: Direction
    status: DirectionStatus
    regions_confirmed: int  # confirmed active regions of this checkpoint and direction
    # Active regions still waiting for confirmation (measured, not shown).
    regions_unconfirmed: int
    regions_reporting: int  # confirmed regions with a current row
    observed_from: datetime | None  # the oldest capture time of the rows used
    observed_to: datetime | None  # the newest capture time of the rows used
    counts: VehicleCounts | None  # None unless status == "ok"
    type_shares: TypeShares | None
    counts_are_lower_bound: bool | None  # true when a reporting region is saturated
    vehicle_density: float | None
    median_spacing: float | None = Field(
        description="Unweighted mean of the per-region median spacings; each is a fraction "
        "of its own region's lane axis in the image. Not a distance, and not comparable "
        "between checkpoints or directions (ml_plan section 3). null below 3 vehicles."
    )
    saturated_fraction: float | None
    mean_detection_confidence: float | None
    congestion_score: float | None = Field(
        description="The mean region score, a proxy from 0 to 100, never a waiting time, "
        "worked out with the reference values of the rule named in level_rule (the serving "
        "forecaster, or else the rows' detector version); null when that rule has no "
        "reference for a region."
    )
    congestion_level: CongestionLevel | None
    level_is_provisional: bool
    # None exactly when a level is given.
    level_unavailable_reason: LevelUnavailableReason | None
    # The one detector version of the rows used; None when they have several.
    detector_version: str | None
    # API-15; with several versions "provisional" unless all are final (API-15a).
    detector_status: DetectorStatus | None
    detector_accuracy: str | None  # API-15; "mixed detector versions: ..." (API-15a)
    thresholds_version: str | None  # "detector/<version>" whose thresholds gave the level
    paired_estimate: PairedEstimate | None  # only for a checkpoint without cameras
    regions: list[RegionReading]  # [] for a checkpoint without cameras


class CheckpointTraffic(BaseModel):
    """The current traffic of one checkpoint: one block per direction."""

    checkpoint_code: str
    checkpoint_name: str
    has_camera_coverage: bool
    paired_checkpoint: PairedCheckpoint | None
    directions: list[DirectionTraffic]  # exactly two: SG_TO_MY, then MY_TO_SG


class TrafficCurrentResponse(BaseModel):
    """Answer of GET /traffic/current: every checkpoint, ordered by locations.id."""

    retrieved_at: datetime  # the request time
    max_age_seconds: int  # rows older than this are not current (TRAFFIC_CURRENT_MAX_AGE_SECONDS)
    data_source: DataSourceName  # the only data_source whose rows were read
    checkpoints: list[CheckpointTraffic]
    level_rule: LevelRule  # which rule gave the levels (Phase 8, TR8-6)


class CheckpointTrafficResponse(BaseModel):
    """Answer of GET /traffic/{checkpoint_id}: the same block as in /traffic/current."""

    retrieved_at: datetime
    max_age_seconds: int
    data_source: DataSourceName
    checkpoint: CheckpointTraffic
    level_rule: LevelRule  # which rule gave the levels (Phase 8, TR8-6)


class HistoryBucket(BaseModel):
    """One 5-minute bucket of the history. Only buckets with at least one row are listed."""

    bucket_start: datetime  # UTC, a multiple of 300 s since the Unix epoch
    bucket_end: datetime  # bucket_start + 300 s
    is_complete: bool  # every confirmed region has a row in this bucket
    regions_reporting: int
    counts: VehicleCounts | None  # None unless complete
    vehicle_density: float | None
    median_spacing: float | None = Field(
        description="Unweighted mean of the per-region median spacings; each is a fraction "
        "of its own region's lane axis in the image. Not a distance, and not comparable "
        "between checkpoints or directions (ml_plan section 3). null below 3 vehicles."
    )
    saturated_fraction: float | None
    mean_detection_confidence: float | None
    congestion_score: float | None  # a proxy from 0 to 100, never a waiting time
    congestion_level: CongestionLevel | None
    level_is_provisional: bool
    level_unavailable_reason: LevelUnavailableReason | None
    detector_version: str | None
    detector_status: DetectorStatus | None  # API-15
    detector_accuracy: str | None  # API-15
    thresholds_version: str | None


class DirectionHistory(BaseModel):
    """The history of one checkpoint in one direction."""

    direction: Direction
    status: Literal["ok", "no_data", "no_confirmed_region", "no_camera"]
    regions_confirmed: int
    regions_unconfirmed: int
    buckets: list[HistoryBucket]  # oldest first; only buckets with at least one row


class CheckpointHistoryResponse(BaseModel):
    """Answer of GET /traffic/{checkpoint_id}/history.

    The window is [window_start, window_end). A missed interval stays missing:
    no bucket is filled in. A checkpoint without cameras gets no buckets; the
    app may ask for paired_checkpoint and must then label it as such.
    """

    checkpoint_code: str
    checkpoint_name: str
    has_camera_coverage: bool
    paired_checkpoint: PairedCheckpoint | None
    retrieved_at: datetime
    window_start: datetime
    window_end: datetime
    bucket_seconds: int  # HISTORY_BUCKET_SECONDS
    data_source: DataSourceName
    directions: list[DirectionHistory]  # the asked direction, or both (SG_TO_MY, MY_TO_SG)
    level_rule: LevelRule  # which rule gave the levels (Phase 8, TR8-6)
