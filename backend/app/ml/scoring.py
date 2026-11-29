"""The congestion score, the congestion level and the combination of region rows.

This module is used by the API process, so it imports the standard library
only: no numpy, no OpenCV, no PyTorch (contract CV-API rule, section 4.4).

The congestion score (ml_plan section 3) is a PROXY for congestion between 0
and 100, built from three image features of one region: how much of the road
is covered by vehicles (density), how many vehicles there are compared with a
reference count (n_ref), and how close they stand compared with a reference
spacing (g_ref). It is never a waiting time and never a label. While a
detector version has no "scoring" block (no reference values exist yet, which
is true for every Phase 5 version), the score is None (NULL) and no level is
shown.

Rules:
  SCORE-1 parse_scoring reads hyperparameters["scoring"] (absent -> None).
  SCORE-2 congestion_score is the formula of ml_plan section 3.
  SCORE-3 region_score is None without a config or without references.
  LEVEL-1 classify_score: score <= t1 LOW, <= t2 MODERATE, <= t3 HIGH, else SEVERE.
  LEVEL-2 level_for returns the first reason that applies, in a fixed order.
  COMB-1 to COMB-3 combine_rows: the newest row per region, summed and averaged.
"""

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any, Final, Literal

CONGESTION_LEVELS: Final[tuple[str, ...]] = ("LOW", "MODERATE", "HIGH", "SEVERE")
# The two directions of the vocabulary (app/models/vocab.py). Written out here
# so that this module needs no SQLAlchemy import.
DIRECTIONS: Final[tuple[str, ...]] = ("SG_TO_MY", "MY_TO_SG")
# How far the three weights may be from summing to exactly 1.
WEIGHT_SUM_TOLERANCE: Final[float] = 1e-9

SCORING_KEYS: Final[frozenset[str]] = frozenset(
    {"weights", "references", "provisional_thresholds", "reference_period"}
)
WEIGHT_KEYS: Final[frozenset[str]] = frozenset({"density", "count", "spacing"})
REFERENCE_KEYS: Final[frozenset[str]] = frozenset({"n_ref", "g_ref"})
PERIOD_KEYS: Final[frozenset[str]] = frozenset({"start", "end"})


class ScoringFormatError(ValueError):
    """hyperparameters.scoring of a detector version is not valid."""


@dataclass(frozen=True, slots=True)
class RegionReference:
    """The reference values of one region (from a reference period of real rows)."""

    n_ref: float  # > 0, a vehicle count
    g_ref: float  # > 0, a spacing along the lane axis


@dataclass(frozen=True, slots=True)
class ScoreWeights:
    """The weights of the three parts of the score."""

    density: float
    count: float
    spacing: float  # the three are >= 0 and sum to 1 (within 1e-9)


@dataclass(frozen=True, slots=True)
class ScoringConfig:
    """The parsed hyperparameters["scoring"] block of one detector version."""

    weights: ScoreWeights
    references: Mapping[str, RegionReference]  # region_key -> references
    provisional_thresholds: Mapping[str, Mapping[str, tuple[float, float, float]]]
    # location code -> direction -> (p50, p80, p95)


# ---------------------------------------------------------------------
# Parsing the scoring block (SCORE-1)
# ---------------------------------------------------------------------
def _is_number(value: object) -> bool:
    """True for a finite int or float that is not a bool."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def _object_with_keys(value: object, keys: frozenset[str], *, what: str) -> Mapping[str, Any]:
    """value as a mapping with exactly these keys, or ScoringFormatError."""
    if not isinstance(value, Mapping):
        raise ScoringFormatError(f"{what} must be an object")
    if set(value) != keys:
        raise ScoringFormatError(f"{what} must have exactly the keys " + ", ".join(sorted(keys)))
    return value


def _aware_time(value: object, *, what: str) -> datetime:
    """An ISO 8601 time with an offset, or ScoringFormatError."""
    if not isinstance(value, str):
        raise ScoringFormatError(f"{what} must be an ISO 8601 time")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ScoringFormatError(f"{what} must be an ISO 8601 time") from None
    if parsed.utcoffset() is None:
        raise ScoringFormatError(f"{what} must carry a time-zone offset")
    return parsed


def _parse_weights(value: object) -> ScoreWeights:
    """The "weights" object."""
    weights = _object_with_keys(value, WEIGHT_KEYS, what="scoring.weights")
    numbers: dict[str, float] = {}
    for key in sorted(WEIGHT_KEYS):
        item = weights[key]
        if not _is_number(item) or item < 0:
            raise ScoringFormatError("scoring.weights: every weight must be a number >= 0")
        numbers[key] = float(item)
    if abs(sum(numbers.values()) - 1.0) > WEIGHT_SUM_TOLERANCE:
        raise ScoringFormatError("scoring.weights must sum to 1")
    return ScoreWeights(
        density=numbers["density"], count=numbers["count"], spacing=numbers["spacing"]
    )


def _parse_references(value: object) -> Mapping[str, RegionReference]:
    """The "references" object: region key -> {"n_ref", "g_ref"}."""
    if not isinstance(value, Mapping):
        raise ScoringFormatError("scoring.references must be an object")
    references: dict[str, RegionReference] = {}
    for key, item in value.items():
        if not isinstance(key, str) or "/" not in key:
            raise ScoringFormatError("scoring.references: every key must be a region key")
        reference = _object_with_keys(item, REFERENCE_KEYS, what="scoring.references entry")
        n_ref, g_ref = reference["n_ref"], reference["g_ref"]
        if not (_is_number(n_ref) and _is_number(g_ref)) or n_ref <= 0 or g_ref <= 0:
            raise ScoringFormatError("scoring.references: n_ref and g_ref must be numbers > 0")
        references[key] = RegionReference(n_ref=float(n_ref), g_ref=float(g_ref))
    return MappingProxyType(references)


def _parse_thresholds(value: object) -> Mapping[str, Mapping[str, tuple[float, float, float]]]:
    """The "provisional_thresholds" object: location code -> direction -> [t1, t2, t3].

    The order of the three values is NOT checked here: LEVEL-1 and LEVEL-2 do it.
    """
    if not isinstance(value, Mapping):
        raise ScoringFormatError("scoring.provisional_thresholds must be an object")
    result: dict[str, Mapping[str, tuple[float, float, float]]] = {}
    for location_code, per_direction in value.items():
        if not isinstance(location_code, str) or not location_code:
            raise ScoringFormatError("scoring.provisional_thresholds: keys must be location codes")
        if not isinstance(per_direction, Mapping):
            raise ScoringFormatError("scoring.provisional_thresholds: values must be objects")
        directions: dict[str, tuple[float, float, float]] = {}
        for direction, thresholds in per_direction.items():
            if direction not in DIRECTIONS:
                raise ScoringFormatError(
                    "scoring.provisional_thresholds: directions must be SG_TO_MY or MY_TO_SG"
                )
            if (
                isinstance(thresholds, (str, bytes))
                or not isinstance(thresholds, Sequence)
                or len(thresholds) != 3
                or not all(_is_number(item) for item in thresholds)
            ):
                raise ScoringFormatError(
                    "scoring.provisional_thresholds: each entry must be three numbers"
                )
            directions[direction] = (
                float(thresholds[0]),
                float(thresholds[1]),
                float(thresholds[2]),
            )
        result[location_code] = MappingProxyType(directions)
    return MappingProxyType(result)


def parse_scoring(hyperparameters: Mapping[str, Any]) -> ScoringConfig | None:
    """Read hyperparameters["scoring"]; None when the key is absent (SCORE-1).

    Raises ScoringFormatError for any other shape than the one of SCORE-1.
    """
    if "scoring" not in hyperparameters:
        return None
    block = _object_with_keys(hyperparameters["scoring"], SCORING_KEYS, what="scoring")
    weights = _parse_weights(block["weights"])
    references = _parse_references(block["references"])
    thresholds = _parse_thresholds(block["provisional_thresholds"])
    period = _object_with_keys(
        block["reference_period"], PERIOD_KEYS, what="scoring.reference_period"
    )
    start = _aware_time(period["start"], what="scoring.reference_period.start")
    end = _aware_time(period["end"], what="scoring.reference_period.end")
    if end < start:
        raise ScoringFormatError("scoring.reference_period must not end before it starts")
    return ScoringConfig(weights=weights, references=references, provisional_thresholds=thresholds)


# ---------------------------------------------------------------------
# Score and level (SCORE-2, SCORE-3, LEVEL-1)
# ---------------------------------------------------------------------
def congestion_score(
    *,
    total_vehicle_count: int,
    vehicle_density: float,
    median_spacing: float | None,
    reference: RegionReference,
    weights: ScoreWeights,
) -> float:
    """The congestion score of one region row, 0 to 100 (ml_plan section 3, SCORE-2).

    o = density; q = min(1, total / n_ref); s = 0 without a spacing, otherwise
    1 - min(1, spacing / g_ref); score = 100 * (w_d * o + w_c * q + w_s * s),
    clipped to 0..100 and not rounded. A proxy for congestion, never a wait.
    """
    occupancy = float(vehicle_density)
    count_part = min(1.0, total_vehicle_count / reference.n_ref)
    if median_spacing is None:
        spacing_part = 0.0
    else:
        spacing_part = 1.0 - min(1.0, median_spacing / reference.g_ref)
    score = 100.0 * (
        weights.density * occupancy + weights.count * count_part + weights.spacing * spacing_part
    )
    return float(min(100.0, max(0.0, score)))


def region_score(
    config: ScoringConfig | None,
    region_key: str,
    *,
    total_vehicle_count: int,
    vehicle_density: float,
    median_spacing: float | None,
) -> float | None:
    """The score of one region row, or None without a config or references (SCORE-3).

    The score is a proxy for congestion, never a waiting time and never a label.
    """
    if config is None:
        return None
    reference = config.references.get(region_key)
    if reference is None:
        return None
    return congestion_score(
        total_vehicle_count=total_vehicle_count,
        vehicle_density=vehicle_density,
        median_spacing=median_spacing,
        reference=reference,
        weights=config.weights,
    )


def _strictly_increasing_thresholds(thresholds: Sequence[float]) -> tuple[float, float, float]:
    """Three finite, strictly increasing numbers, or ValueError."""
    if isinstance(thresholds, (str, bytes)) or len(thresholds) != 3:
        raise ValueError("thresholds must be exactly three numbers")
    if not all(_is_number(item) for item in thresholds):
        raise ValueError("thresholds must be finite numbers")
    first, second, third = (float(item) for item in thresholds)
    if not first < second < third:
        raise ValueError("thresholds must be strictly increasing")
    return first, second, third


def classify_score(score: float, thresholds: Sequence[float]) -> str:
    """LOW, MODERATE, HIGH or SEVERE (LEVEL-1). Each threshold belongs to the lower class."""
    if not _is_number(score):
        raise ValueError("the score must be a finite number")
    first, second, third = _strictly_increasing_thresholds(thresholds)
    if score <= first:
        return "LOW"
    if score <= second:
        return "MODERATE"
    if score <= third:
        return "HIGH"
    return "SEVERE"


def thresholds_for(
    config: ScoringConfig | None, location_code: str, direction: str
) -> tuple[float, float, float] | None:
    """The provisional thresholds of this checkpoint and direction, or None."""
    if config is None:
        return None
    per_direction = config.provisional_thresholds.get(location_code)
    if per_direction is None:
        return None
    return per_direction.get(direction)


def type_shares(*, car: int, motorcycle: int, bus: int, heavy_vehicle: int) -> dict[str, float]:
    """Each class count divided by the total; all four 0.0 when the total is 0 (FEAT-10)."""
    total = car + motorcycle + bus + heavy_vehicle
    if total == 0:
        return {"car": 0.0, "motorcycle": 0.0, "bus": 0.0, "heavy_vehicle": 0.0}
    return {
        "car": car / total,
        "motorcycle": motorcycle / total,
        "bus": bus / total,
        "heavy_vehicle": heavy_vehicle / total,
    }


# ---------------------------------------------------------------------
# Combining the rows of several regions (COMB-1 to COMB-3, LEVEL-2)
# ---------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class RegionRow:
    """One stored traffic_records row, reduced to what the combination needs."""

    region_id: int
    observed_at: datetime
    car_count: int
    motorcycle_count: int
    bus_count: int
    heavy_vehicle_count: int
    vehicle_density: float
    median_spacing: float | None
    is_saturated: bool
    congestion_score: float | None
    mean_detection_confidence: float | None
    detector_model_version_id: int | None


@dataclass(frozen=True, slots=True)
class Combined:
    """The rows of the regions of one checkpoint and direction, combined."""

    expected: int  # number of regions that should report
    reporting: int  # number of distinct regions among the rows
    complete: bool  # every expected region has a row
    car_count: int | None  # None unless complete (also the next four)
    motorcycle_count: int | None
    bus_count: int | None
    heavy_vehicle_count: int | None
    total_vehicle_count: int | None
    vehicle_density: float | None
    median_spacing: float | None
    saturated_fraction: float | None
    any_saturated: bool | None
    mean_detection_confidence: float | None
    congestion_score: float | None
    detector_model_version_id: int | None  # the one shared version, None when mixed or no row
    mixed_detector_versions: bool
    observed_from: datetime | None
    observed_to: datetime | None
    # The distinct detector versions of the kept rows (ids in ascending order,
    # None last), so a caller can describe mixed versions (API-15a).
    detector_model_version_ids: tuple[int | None, ...] = ()


LevelReason = Literal[
    "incomplete",
    "mixed_detector_versions",
    "score_not_available",
    "no_thresholds",
    "thresholds_invalid",
]


@dataclass(frozen=True, slots=True)
class LevelResult:
    """A congestion level, or the reason why there is none."""

    level: str | None
    reason: LevelReason | None  # None exactly when level is not None


def _mean(values: Sequence[float]) -> float | None:
    """The plain mean, or None for an empty list."""
    if not values:
        return None
    return float(math.fsum(values) / len(values))


def combine_rows(rows: Sequence[RegionRow], expected_region_ids: Collection[int]) -> Combined:
    """Combine the rows of the expected regions (COMB-1 to COMB-3).

    Per region only the row with the greatest (observed_at, position in the
    input) is kept; rows of other regions are ignored. Figures are given only
    when every expected region has a row ("a bucket missing any confirmed
    region is incomplete", ml_plan section 8).
    """
    expected = set(expected_region_ids)
    kept: dict[int, tuple[datetime, int, RegionRow]] = {}
    for position, row in enumerate(rows):
        if row.region_id not in expected:
            continue
        current = kept.get(row.region_id)
        if current is None or (row.observed_at, position) > (current[0], current[1]):
            kept[row.region_id] = (row.observed_at, position, row)
    kept_rows = [item[2] for item in kept.values()]

    versions = {row.detector_model_version_id for row in kept_rows}
    mixed = len(versions) > 1
    version_ids = tuple(sorted(versions, key=lambda value: (value is None, value or 0)))
    version_id = next(iter(versions)) if len(versions) == 1 else None
    observed_from = min((row.observed_at for row in kept_rows), default=None)
    observed_to = max((row.observed_at for row in kept_rows), default=None)
    complete = bool(expected) and len(kept) == len(expected)

    if not complete:
        return Combined(
            expected=len(expected),
            reporting=len(kept),
            complete=False,
            car_count=None,
            motorcycle_count=None,
            bus_count=None,
            heavy_vehicle_count=None,
            total_vehicle_count=None,
            vehicle_density=None,
            median_spacing=None,
            saturated_fraction=None,
            any_saturated=None,
            mean_detection_confidence=None,
            congestion_score=None,
            detector_model_version_id=version_id,
            mixed_detector_versions=mixed,
            observed_from=observed_from,
            observed_to=observed_to,
            detector_model_version_ids=version_ids,
        )

    car = sum(row.car_count for row in kept_rows)
    motorcycle = sum(row.motorcycle_count for row in kept_rows)
    bus = sum(row.bus_count for row in kept_rows)
    heavy = sum(row.heavy_vehicle_count for row in kept_rows)
    spacings = [row.median_spacing for row in kept_rows if row.median_spacing is not None]
    confidences = [
        row.mean_detection_confidence
        for row in kept_rows
        if row.mean_detection_confidence is not None
    ]
    scores = [row.congestion_score for row in kept_rows if row.congestion_score is not None]
    # Averaged only when EVERY row has a score; one missing score makes it None.
    score = _mean(scores) if len(scores) == len(kept_rows) else None
    saturated = sum(1 for row in kept_rows if row.is_saturated)
    return Combined(
        expected=len(expected),
        reporting=len(kept),
        complete=True,
        car_count=car,
        motorcycle_count=motorcycle,
        bus_count=bus,
        heavy_vehicle_count=heavy,
        total_vehicle_count=car + motorcycle + bus + heavy,
        vehicle_density=_mean([row.vehicle_density for row in kept_rows]),
        median_spacing=_mean(spacings),
        saturated_fraction=saturated / len(kept_rows),
        any_saturated=saturated > 0,
        mean_detection_confidence=_mean(confidences),
        congestion_score=score,
        detector_model_version_id=version_id,
        mixed_detector_versions=mixed,
        observed_from=observed_from,
        observed_to=observed_to,
        detector_model_version_ids=version_ids,
    )


def level_for(
    combined: Combined, config: ScoringConfig | None, *, location_code: str, direction: str
) -> LevelResult:
    """The congestion level of combined rows, or the first reason why there is none (LEVEL-2).

    config is the scoring of the rows' own detector version (ml_plan section 7).
    """
    if not combined.complete:
        return LevelResult(level=None, reason="incomplete")
    if combined.mixed_detector_versions:
        return LevelResult(level=None, reason="mixed_detector_versions")
    if combined.congestion_score is None:
        return LevelResult(level=None, reason="score_not_available")
    thresholds = thresholds_for(config, location_code, direction)
    if thresholds is None:
        return LevelResult(level=None, reason="no_thresholds")
    try:
        _strictly_increasing_thresholds(thresholds)
    except ValueError:
        return LevelResult(level=None, reason="thresholds_invalid")
    return LevelResult(level=classify_score(combined.congestion_score, thresholds), reason=None)
