"""Score references and class thresholds computed from a period of real rows.

The congestion score of a region (app.ml.scoring, ml_plan section 3) needs two
reference values per region:
- n_ref: the 95th percentile of the region's vehicle count in the period;
- g_ref: the 95th percentile of the region's median spacing in the period.
The congestion classes LOW, MODERATE, HIGH and SEVERE are cut at the 50th,
80th and 95th percentiles of the 5-minute COMBINED scores of a checkpoint and
direction (ml_plan section 7).

Two commands use this module:
- the dataset builder computes the FINAL references from its training block;
- the provisional references command computes PROVISIONAL references and
  thresholds for a new detector version. Provisional values are only used to
  show a level; they never enter a training dataset or a reported metric.

A "percentile" here is always numpy.percentile(..., method="linear").
Every value returned is a plain Python float, never a numpy number, so it can
be written to JSON as it is (contract CV6-4).

This module uses numpy and the standard library only. It is not imported by
the API process.

Rules: REFS-1 to REFS-7 of the Phase 6 contract.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any, Final, Literal

import numpy as np

from app.ml.scoring import ScoreWeights

PERCENTILE_METHOD: Final[str] = "linear"  # numpy.percentile(..., method="linear")
REFERENCE_PERCENTILE: Final[float] = 95.0
THRESHOLD_PERCENTILES: Final[tuple[float, float, float]] = (50.0, 80.0, 95.0)
MIN_REGION_ROWS: Final[int] = 2016  # (P) one week of 5-minute frames
MIN_SPACING_ROWS: Final[int] = 50  # (P)
MIN_THRESHOLD_BUCKETS: Final[int] = 2016  # (P) one week of complete buckets
MIN_PERIOD_COVERAGE: Final[float] = 0.8  # (P) share of a period's buckets in which a
# region must have a row (PREF-5a)
N_REF_FLOOR: Final[float] = 1.0  # (P) one vehicle already fills q
G_REF_FALLBACK: Final[float] = 1.0  # (P) the whole lane axis
EQUAL_WEIGHTS: Final[ScoreWeights] = ScoreWeights(density=1 / 3, count=1 / 3, spacing=1 / 3)
EQUAL_WEIGHTS_JSON: Final[Mapping[str, float]] = MappingProxyType(
    {"density": 1 / 3, "count": 1 / 3, "spacing": 1 / 3}
)


class ReferenceDataError(ValueError):
    """Too little data for a reference. The message names the region key, nothing else."""


@dataclass(frozen=True, slots=True)
class RegionReferenceResult:
    """The references of one region and how they were found."""

    region_key: str  # "<camera>/<name>" (the app.ml.regions.region_key form)
    rows: int
    spacing_rows: int
    count_p95: float
    spacing_p95: float | None  # None without any spacing value
    n_ref: float
    g_ref: float
    n_ref_floored: bool
    g_ref_fallback: bool


ThresholdStatus = Literal["ok", "duplicate_thresholds", "too_few_buckets"]


@dataclass(frozen=True, slots=True)
class ThresholdResult:
    """The class thresholds of one checkpoint and direction."""

    location_code: str
    direction: str
    buckets: int
    thresholds: tuple[float, float, float] | None  # (p50, p80, p95); None unless status ok
    percentiles: tuple[float, float, float] | None  # the raw values, also when duplicate
    status: ThresholdStatus


def _float_array(values: Sequence[float | None] | np.ndarray) -> np.ndarray:
    """A float array; None becomes NaN."""
    if isinstance(values, np.ndarray) and values.dtype.kind in "fiu":
        return values.astype(np.float64, copy=False)
    return np.array(
        [math.nan if value is None else float(value) for value in values], dtype=np.float64
    )


def _percentile(values: np.ndarray, q: float) -> float:
    """numpy.percentile with the linear method, as a plain float."""
    return float(np.percentile(values, q, method=PERCENTILE_METHOD))


def region_reference(
    region_key: str,
    counts: Sequence[int] | np.ndarray,
    spacings: Sequence[float | None] | np.ndarray,
    *,
    min_rows: int = MIN_REGION_ROWS,
    min_spacing_rows: int = MIN_SPACING_ROWS,
) -> RegionReferenceResult:
    """n_ref and g_ref of one region from its rows of the reference period (REFS-1 to REFS-4).

    counts: total_vehicle_count of each row; spacings: median_spacing of each
    row (None or NaN when the row had fewer than 3 vehicles). Raises
    ReferenceDataError when there are fewer than min_rows rows.
    """
    count_values = _float_array(counts)
    rows = int(count_values.size)
    if rows < min_rows or rows == 0:
        raise ReferenceDataError(f"too few rows for a reference of region {region_key}")
    count_p95 = _percentile(count_values, REFERENCE_PERCENTILE)

    spacing_values = _float_array(spacings)
    spacing_values = spacing_values[~np.isnan(spacing_values)]
    spacing_rows = int(spacing_values.size)
    spacing_p95 = _percentile(spacing_values, REFERENCE_PERCENTILE) if spacing_rows else None

    n_ref = max(count_p95, N_REF_FLOOR)
    n_ref_floored = count_p95 < N_REF_FLOOR

    if spacing_rows >= min_spacing_rows and spacing_p95 is not None and spacing_p95 > 0:
        g_ref = spacing_p95
        g_ref_fallback = False
    else:
        # Too few spacing values (spacing is NULL under 3 vehicles), or a
        # 95th percentile of 0: the whole lane axis is used instead.
        g_ref = G_REF_FALLBACK
        g_ref_fallback = True

    return RegionReferenceResult(
        region_key=region_key,
        rows=rows,
        spacing_rows=spacing_rows,
        count_p95=count_p95,
        spacing_p95=spacing_p95,
        n_ref=float(n_ref),
        g_ref=float(g_ref),
        n_ref_floored=bool(n_ref_floored),
        g_ref_fallback=g_ref_fallback,
    )


def class_thresholds(
    location_code: str,
    direction: str,
    scores: Sequence[float] | np.ndarray,
    *,
    min_buckets: int = MIN_THRESHOLD_BUCKETS,
) -> ThresholdResult:
    """The p50, p80 and p95 of the combined scores of complete buckets (REFS-5).

    NaN scores are dropped first. Fewer than min_buckets left gives
    "too_few_buckets". Percentiles that are not strictly increasing give
    "duplicate_thresholds" (the method fails for that pair, ml_plan 7) and no
    thresholds. No value is rounded.
    """
    values = _float_array(scores)
    values = values[~np.isnan(values)]
    buckets = int(values.size)
    if buckets < min_buckets or buckets == 0:
        return ThresholdResult(
            location_code=location_code,
            direction=direction,
            buckets=buckets,
            thresholds=None,
            percentiles=None,
            status="too_few_buckets",
        )
    raw = np.percentile(values, list(THRESHOLD_PERCENTILES), method=PERCENTILE_METHOD)
    percentiles = (float(raw[0]), float(raw[1]), float(raw[2]))
    if percentiles[0] < percentiles[1] < percentiles[2]:
        return ThresholdResult(
            location_code=location_code,
            direction=direction,
            buckets=buckets,
            thresholds=percentiles,
            percentiles=percentiles,
            status="ok",
        )
    return ThresholdResult(
        location_code=location_code,
        direction=direction,
        buckets=buckets,
        thresholds=None,
        percentiles=percentiles,
        status="duplicate_thresholds",
    )


def scores_for_rows(
    total: np.ndarray,
    density: np.ndarray,
    spacing: np.ndarray,
    *,
    n_ref: float,
    g_ref: float,
    weights: ScoreWeights = EQUAL_WEIGHTS,
) -> np.ndarray:
    """The congestion score of many region rows at once (REFS-7).

    The same formula as scoring.congestion_score, element by element: a NaN
    spacing counts as "no spacing" (its part is 0). ValueError when the arrays
    differ in length or a reference is not above 0.
    """
    if not (n_ref > 0 and g_ref > 0):
        raise ValueError("n_ref and g_ref must be greater than 0")
    totals = np.asarray(total, dtype=np.float64)
    densities = np.asarray(density, dtype=np.float64)
    spacings = np.asarray(spacing, dtype=np.float64)
    if not (totals.shape == densities.shape == spacings.shape) or totals.ndim != 1:
        raise ValueError("total, density and spacing must be arrays of one equal length")
    count_part = np.minimum(1.0, totals / n_ref)
    missing = np.isnan(spacings)
    spacing_part = np.where(
        missing, 0.0, 1.0 - np.minimum(1.0, np.where(missing, 0.0, spacings) / g_ref)
    )
    score = 100.0 * (
        weights.density * densities + weights.count * count_part + weights.spacing * spacing_part
    )
    return np.clip(score, 0.0, 100.0)


def _utc_iso(value: datetime, name: str) -> str:
    """ISO 8601 text of an aware datetime in UTC (ends with +00:00)."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")
    return value.astimezone(UTC).isoformat()


def scoring_block(
    references: Sequence[RegionReferenceResult],
    thresholds: Sequence[ThresholdResult],
    *,
    period_start: datetime,
    period_end: datetime,
) -> dict[str, Any]:
    """The hyperparameters["scoring"] block that scoring.parse_scoring accepts (REFS-6).

    Only thresholds with status "ok" are written; an empty object is allowed
    (no level is then shown anywhere). The weights are equal, 1/3 each.
    """
    if period_end < period_start:
        raise ValueError("period_end must not be earlier than period_start")
    reference_map = {
        result.region_key: {"n_ref": float(result.n_ref), "g_ref": float(result.g_ref)}
        for result in sorted(references, key=lambda item: item.region_key)
    }
    threshold_map: dict[str, dict[str, list[float]]] = {}
    for result in thresholds:
        if result.status != "ok" or result.thresholds is None:
            continue
        threshold_map.setdefault(result.location_code, {})[result.direction] = [
            float(value) for value in result.thresholds
        ]
    return {
        "weights": dict(EQUAL_WEIGHTS_JSON),
        "references": reference_map,
        "provisional_thresholds": threshold_map,
        "reference_period": {
            "start": _utc_iso(period_start, "period_start"),
            "end": _utc_iso(period_end, "period_end"),
        },
    }
