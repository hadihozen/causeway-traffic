"""The congestion level worked out when rows are READ (Phase 8 contract 4.3, rules LV-1 to LV-8).

traffic_records stores a congestion SCORE, never a class. database_design
4.4 says how a class is shown when a forecaster serves: the stored score is
NOT used. The score of each region row is worked out again from its counts,
density and spacing with the reference values stored in the serving row
(model_versions.hyperparameters["thresholds"]["scoring"]), the region scores
of one 5-minute bucket are averaged, and the mean is classified with the
class thresholds of the same row. So the level of a reading uses exactly the
numbers the forecaster was trained with.

The dataset builder applies the same row rules in pandas (app.dataset.aggregate),
which the API may not import, so they are written again here in plain
Python; a test compares the two on made-up rows (contract P8F-31).

Words used below:
- "region key": "<source_camera_id>/<region name>", the key of the references;
- "like training": a row made the same way as the training rows (a real row
  from a 1920 x 1080 frame by a detector with the same detection settings);
- "bucket": a 5-minute slot, floor(seconds since 1970 / 300) * 300, UTC.

The score is a proxy from 0 to 100, never a waiting time.

This module is loaded by the API, so it uses the Python standard library and
app.ml.scoring only (contract CV8-2). Nothing here touches a database.
"""

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from app.ml import scoring

EXPECTED_FRAME_SIZE: Final[tuple[int, int]] = (1920, 1080)  # = dataset_rules.EXPECTED_FRAME_SIZE
RULE_SERVING: Final[str] = "serving_forecaster"
RULE_PROVISIONAL: Final[str] = "provisional_detector"
RULE_NONE: Final[str] = "no_serving_forecaster"
SERVING_REASONS: Final[tuple[str, ...]] = (
    "incomplete",
    "thresholds_invalid",
    "regions_changed",
    "rows_not_like_training",
    "no_thresholds",
)
_DATA_SOURCES: Final[tuple[str, ...]] = ("real", "synthetic")  # = vocab.DATA_SOURCES
_SYNTHETIC: Final[str] = "synthetic"


@dataclass(frozen=True, slots=True)
class ServingLevelRule:
    """What the level rule needs of the serving forecaster's row."""

    model_version_id: int
    model_type: str
    version: str
    training_data_source: str
    config: scoring.ScoringConfig | None  # None: hyperparameters.thresholds unreadable
    detection_text: (
        str | None
    )  # canonical text of hyperparameters["detection"], None if not an object

    @property
    def label(self) -> str:
        """The version as "<model_type>/<version>"."""
        return f"{self.model_type}/{self.version}"


@dataclass(frozen=True, slots=True)
class RegionKey:
    """One camera_regions row with its reference key."""

    region_id: int
    location_id: int
    direction: str
    key: str  # f"{source_camera_id}/{name}" (the app.ml.regions.region_key form)
    is_confirmed: bool
    is_active: bool


@dataclass(frozen=True, slots=True)
class LevelRow:
    """The one row of one region that a bucket keeps (LV-7)."""

    region_key: str
    total_vehicle_count: int
    vehicle_density: float
    median_spacing: float | None
    like_training: bool  # LV-5


@dataclass(frozen=True, slots=True)
class ReadLevel:
    """The level of one bucket, or the reason why there is none."""

    level: str | None
    reason: str | None  # one of SERVING_REASONS; None exactly when level is set
    score: float | None  # the recomputed bucket score when it could be computed
    thresholds_version: str | None  # rule.label when level is set


def canonical_detection(detection: Any) -> str:
    """The canonical text of a detection configuration (= dataset.reads.canonical_detection)."""
    return json.dumps(detection, sort_keys=True)


def serving_rule(
    *,
    model_version_id: int,
    model_type: str,
    version: str,
    training_data_source: str,
    hyperparameters: Mapping[str, Any] | None,
    data_source: str,
) -> ServingLevelRule | None:
    """The level rule of the serving row, or None when it is of another data source (LV-2).

    config is None when hyperparameters["thresholds"] is missing, not an
    object or not a valid scoring block. detection_text is None when
    hyperparameters["detection"] is not an object.
    """
    if training_data_source != data_source:
        return None
    config: scoring.ScoringConfig | None = None
    detection_text: str | None = None
    if isinstance(hyperparameters, Mapping):
        thresholds = hyperparameters.get("thresholds")
        if isinstance(thresholds, Mapping):
            try:
                config = scoring.parse_scoring(thresholds)
            except scoring.ScoringFormatError:
                config = None
        detection = hyperparameters.get("detection")
        if isinstance(detection, Mapping):
            detection_text = canonical_detection(dict(detection))
    return ServingLevelRule(
        model_version_id=model_version_id,
        model_type=model_type,
        version=version,
        training_data_source=training_data_source,
        config=config,
        detection_text=detection_text,
    )


def trained_keys_by_pair(
    rule: ServingLevelRule, regions: Sequence[RegionKey]
) -> dict[tuple[int, str], frozenset[str]]:
    """Per (location_id, direction), the region keys the forecaster was trained with (LV-4).

    Every region row counts (any status, active or not, confirmed or not)
    whose key is a reference key of the serving row. {} without a config.
    """
    if rule.config is None:
        return {}
    reference_keys = set(rule.config.references)
    found: dict[tuple[int, str], set[str]] = {}
    for region in regions:
        if region.key in reference_keys:
            found.setdefault((region.location_id, region.direction), set()).add(region.key)
    return {pair: frozenset(keys) for pair, keys in found.items()}


def current_keys(
    regions: Sequence[RegionKey], *, location_id: int, direction: str
) -> frozenset[str]:
    """The keys of the regions of this pair that are confirmed AND active now (LV-4)."""
    return frozenset(
        region.key
        for region in regions
        if region.is_confirmed
        and region.is_active
        and region.location_id == location_id
        and region.direction == direction
    )


def row_like_training(
    *,
    data_source: str,
    image_width: int | None,
    image_height: int | None,
    detector_hyperparameters: Mapping[str, Any] | None,
    rule: ServingLevelRule,
) -> bool:
    """True when a row was made the same way as the training rows (LV-5).

    A synthetic row has no frame and no detector and is always like training.
    A real row needs a 1920 x 1080 frame and a detector version whose
    detection settings equal the forecaster's training settings.
    """
    if data_source not in _DATA_SOURCES:
        raise ValueError("data_source must be real or synthetic")
    if data_source == _SYNTHETIC:
        return True
    if (image_width, image_height) != EXPECTED_FRAME_SIZE:
        return False
    if rule.detection_text is None or not isinstance(detector_hyperparameters, Mapping):
        return False
    return canonical_detection(detector_hyperparameters.get("detection")) == rule.detection_text


def like_training_detector_ids(
    rule: ServingLevelRule, detectors: Mapping[int, Mapping[str, Any] | None]
) -> frozenset[int]:
    """The detector version ids whose detection settings equal the training settings (LV-7)."""
    if rule.detection_text is None:
        return frozenset()
    return frozenset(
        version_id
        for version_id, hyperparameters in detectors.items()
        if row_like_training(
            data_source="real",
            image_width=EXPECTED_FRAME_SIZE[0],
            image_height=EXPECTED_FRAME_SIZE[1],
            detector_hyperparameters=hyperparameters,
            rule=rule,
        )
    )


def kept_index(like_flags: Sequence[bool]) -> int:
    """The row one region keeps in one bucket: the LAST like-training row, else the last row.

    like_flags: the flags of the region's rows of the bucket in
    (observed_at, id) order (LV-7).
    """
    if not like_flags:
        raise ValueError("a region needs at least one row in the bucket")
    for index in range(len(like_flags) - 1, -1, -1):
        if like_flags[index]:
            return index
    return len(like_flags) - 1


def serving_level(
    rows: Sequence[LevelRow],
    *,
    expected_keys: frozenset[str],
    trained_keys: frozenset[str],
    rule: ServingLevelRule,
    location_code: str,
    direction: str,
) -> ReadLevel:
    """The level of one bucket with the serving forecaster's rule (LV-6).

    rows: ONE row per region (the kept row of LV-7). The first case that
    applies gives the reason: incomplete, unreadable thresholds, regions that
    are not the trained ones, rows not like training, no thresholds for the
    pair, thresholds not strictly increasing.
    """
    keys = [row.region_key for row in rows]
    if len(set(keys)) != len(keys):
        raise ValueError("rows must hold one row per region")
    if not expected_keys or set(keys) != set(expected_keys):
        return ReadLevel(level=None, reason="incomplete", score=None, thresholds_version=None)
    if rule.config is None:
        return ReadLevel(
            level=None, reason="thresholds_invalid", score=None, thresholds_version=None
        )
    if set(expected_keys) != set(trained_keys):
        return ReadLevel(level=None, reason="regions_changed", score=None, thresholds_version=None)
    if not all(row.like_training for row in rows):
        return ReadLevel(
            level=None, reason="rows_not_like_training", score=None, thresholds_version=None
        )

    scores: list[float] = []
    for row in rows:
        value = scoring.region_score(
            rule.config,
            row.region_key,
            total_vehicle_count=row.total_vehicle_count,
            vehicle_density=row.vehicle_density,
            median_spacing=row.median_spacing,
        )
        if value is None:
            # A key without a reference was not trained with (only possible
            # when trained_keys did not come from trained_keys_by_pair).
            return ReadLevel(
                level=None, reason="regions_changed", score=None, thresholds_version=None
            )
        scores.append(value)
    score = float(math.fsum(scores) / len(scores))

    thresholds = scoring.thresholds_for(rule.config, location_code, direction)
    if thresholds is None:
        return ReadLevel(level=None, reason="no_thresholds", score=score, thresholds_version=None)
    first, second, third = thresholds
    if not first < second < third:
        return ReadLevel(
            level=None, reason="thresholds_invalid", score=score, thresholds_version=None
        )
    return ReadLevel(
        level=scoring.classify_score(score, thresholds),
        reason=None,
        score=score,
        thresholds_version=rule.label,
    )
