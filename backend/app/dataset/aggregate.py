"""Camera rows into 5-minute buckets: invalid rows, duplicates, scores, combination, outliers.

The steps follow ml_plan section 8 and the Phase 6 contract:

- BLD-8: invalid rows are EXCLUDED and counted, never repaired;
- BLD-9: duplicates are dropped and counted (one row per frame and region,
  then one row per region and bucket);
- BLD-10: the bucket of a row is floor(seconds since 1970 / 300) * 300, UTC;
- BLD-13: the congestion score of every row is RECOMPUTED from its counts,
  density and spacing with the dataset's own references (the stored score is
  never read);
- BLD-14: the rows of the regions of one checkpoint and direction are combined
  per bucket with the API's rule (scoring.combine_rows): a bucket is complete
  only when EVERY confirmed region of the pair has a row; an incomplete bucket
  has no camera values at all. Nothing is interpolated or forward-filled;
- BLD-15: a bucket total far from the median of the previous complete buckets
  is FLAGGED, never removed or clipped.

The congestion score is a proxy for congestion. It is never a waiting time and
never a label.
"""

from collections.abc import Mapping, Sequence
from typing import Final

import numpy as np
import pandas as pd

from app.dataset.calendar_features import MICROSECONDS_PER_BUCKET, epoch_microseconds
from app.ml import dataset_rules, references
from app.ml.references import RegionReferenceResult

OUTLIER_WINDOW: Final[int] = 12  # (P) previous complete buckets
OUTLIER_MIN_VEHICLES: Final[float] = 10.0  # (P)
OUTLIER_MAD_FACTOR: Final[float] = 4.0  # (P)

COUNT_COLUMNS: Final[tuple[str, ...]] = (
    "car_count",
    "motorcycle_count",
    "bus_count",
    "heavy_vehicle_count",
)
EXCLUSION_REASONS: Final[tuple[str, ...]] = ("frame_size", "non_finite", "value_out_of_range")
DUPLICATE_REASONS: Final[tuple[str, ...]] = ("same_frame_other_version", "same_bucket_older_row")
# The camera part of the bucket table (FEAT6-1 columns 8 to 24), as combine_buckets gives it.
CAMERA_COLUMNS: Final[tuple[str, ...]] = (
    "car_count",
    "motorcycle_count",
    "bus_count",
    "heavy_vehicle_count",
    "total_vehicle_count",
    "share_car",
    "share_motorcycle",
    "share_bus",
    "share_heavy_vehicle",
    "vehicle_density",
    "median_spacing",
    "spacing_missing",
    "congestion_score",
    "saturated_fraction",
    "any_saturated",
    "mean_detection_confidence",
    "confidence_missing",
)
_INTEGER_COLUMNS: Final[tuple[str, ...]] = (*COUNT_COLUMNS, "total_vehicle_count")


# ---------------------------------------------------------------------
# BLD-8 invalid rows, BLD-9 duplicates, BLD-10 buckets
# ---------------------------------------------------------------------
def exclude_invalid(
    records: pd.DataFrame, *, check_frame_size: bool
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Leave out invalid rows and count them by reason (BLD-8).

    A row is counted once, under the first reason that applies, in this order:
    frame_size (width and height are not 1920 x 1080; real and test mode
    only), non_finite (an infinite or NaN density, an infinite spacing or
    confidence; a NULL spacing or confidence is allowed and read as NaN), and
    value_out_of_range (density, spacing or confidence outside 0..1, a
    negative count, a total that is not the sum of the four counts).
    """
    n_rows = len(records)
    density = records["vehicle_density"].to_numpy(dtype=np.float64)
    spacing = records["median_spacing"].to_numpy(dtype=np.float64)
    confidence = records["mean_detection_confidence"].to_numpy(dtype=np.float64)

    if check_frame_size:
        width_ok = (records["width"] == dataset_rules.EXPECTED_FRAME_SIZE[0]).fillna(False)
        height_ok = (records["height"] == dataset_rules.EXPECTED_FRAME_SIZE[1]).fillna(False)
        bad_size = ~(width_ok.to_numpy(dtype=bool) & height_ok.to_numpy(dtype=bool))
    else:
        bad_size = np.zeros(n_rows, dtype=bool)

    non_finite = ~np.isfinite(density) | np.isinf(spacing) | np.isinf(confidence)

    def outside_unit(values: np.ndarray) -> np.ndarray:
        """True where a known value lies outside 0..1 (NaN = unknown, allowed)."""
        known = ~np.isnan(values)
        return known & ((values < 0.0) | (values > 1.0))

    counts = records[list(COUNT_COLUMNS)].to_numpy(dtype=np.int64)
    total = records["total_vehicle_count"].to_numpy(dtype=np.int64)
    out_of_range = (
        outside_unit(np.where(np.isfinite(density), density, np.nan))
        | outside_unit(np.where(np.isinf(spacing), np.nan, spacing))
        | outside_unit(np.where(np.isinf(confidence), np.nan, confidence))
        | (counts < 0).any(axis=1)
        | (total < 0)
        | (counts.sum(axis=1) != total)
    )

    first_size = bad_size
    first_finite = non_finite & ~first_size
    first_range = out_of_range & ~first_size & ~first_finite
    excluded = {
        "frame_size": int(first_size.sum()),
        "non_finite": int(first_finite.sum()),
        "value_out_of_range": int(first_range.sum()),
    }
    keep = ~(first_size | first_finite | first_range)
    return records.loc[keep].reset_index(drop=True), excluded


def add_bucket_start(records: pd.DataFrame) -> pd.DataFrame:
    """A copy with the column bucket_start: observed_at floored to its 5-minute bucket (BLD-10)."""
    out = records.copy()
    micros = epoch_microseconds(out["observed_at"]) if len(out) else np.array([], dtype=np.int64)
    floored = (micros // MICROSECONDS_PER_BUCKET) * MICROSECONDS_PER_BUCKET
    out["bucket_start"] = pd.Series(
        pd.to_datetime(floored, unit="us", utc=True), index=out.index
    ).dt.as_unit("us")
    return out


def drop_duplicates(records: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Keep one row per frame and region, then one per region and bucket (BLD-9).

    (a) One frame and region with rows of several chosen detector versions:
    the row with the latest created_at (then the larger id) is kept. Rows
    without a frame (synthetic rows) never meet this case. (b) A region with
    two rows in one bucket: the latest observed_at (then created_at, then id)
    is kept. The answer has a bucket_start column and is sorted by region,
    observed_at, id.
    """
    rows = records if "bucket_start" in records.columns else add_bucket_start(records)

    with_frame = rows["image_id"].notna().to_numpy()
    ordered = rows.sort_values(
        ["image_id", "camera_region_id", "created_at", "id"], kind="mergesort"
    )
    newer_exists = ordered.duplicated(subset=["image_id", "camera_region_id"], keep="last")
    newer_exists = newer_exists & pd.Series(with_frame, index=rows.index).loc[ordered.index]
    first_drop = int(newer_exists.sum())
    rows = ordered.loc[~newer_exists]

    ordered = rows.sort_values(
        ["camera_region_id", "bucket_start", "observed_at", "created_at", "id"], kind="mergesort"
    )
    later_exists = ordered.duplicated(subset=["camera_region_id", "bucket_start"], keep="last")
    second_drop = int(later_exists.sum())
    rows = ordered.loc[~later_exists]

    rows = rows.sort_values(["camera_region_id", "observed_at", "id"], kind="mergesort")
    return rows.reset_index(drop=True), {
        "same_frame_other_version": first_drop,
        "same_bucket_older_row": second_drop,
    }


def prepare_rows(
    records: pd.DataFrame, *, version_ids: Sequence[int] | None, check_frame_size: bool
) -> tuple[pd.DataFrame, dict[str, int], dict[str, int]]:
    """BLD-7 to BLD-10 in order: keep the chosen versions, leave out invalid rows, drop duplicates.

    version_ids: the detector versions of the chosen detection configuration;
    rows of any other version are dropped and counted as
    other_detection_configuration. None keeps every row (synthetic rows have
    no version). Returns the used rows (with bucket_start), the exclusion
    counts and the duplicate counts. Used by the dataset builder and by the
    provisional references command, so both apply the same rules.
    """
    if version_ids is None:
        chosen = records
        other = 0
    else:
        wanted = sorted({int(value) for value in version_ids})
        in_chosen = records["detector_model_version_id"].isin(wanted).fillna(False)
        in_chosen = in_chosen.to_numpy(dtype=bool)
        chosen = records.loc[in_chosen].reset_index(drop=True)
        other = int((~in_chosen).sum())
    valid, invalid = exclude_invalid(chosen, check_frame_size=check_frame_size)
    used, duplicates = drop_duplicates(add_bucket_start(valid))
    excluded = {"other_detection_configuration": other} | invalid
    return used, excluded, duplicates


# ---------------------------------------------------------------------
# BLD-13 the score, recomputed
# ---------------------------------------------------------------------
def region_scores(
    rows: pd.DataFrame, references_by_region: Mapping[int, RegionReferenceResult]
) -> pd.Series:
    """The congestion score of every row with its region's references (BLD-13).

    The stored congestion_score is never read: the score is computed again
    from total_vehicle_count, vehicle_density and median_spacing with equal
    weights. A region without a reference here is a ValueError.
    """
    scores = np.full(len(rows), np.nan, dtype=np.float64)
    region_ids = rows["camera_region_id"].to_numpy(dtype=np.int64)
    for region_id in np.unique(region_ids):
        result = references_by_region.get(int(region_id))
        if result is None:
            raise ValueError("a region has rows but no reference")
        positions = np.flatnonzero(region_ids == region_id)
        part = rows.iloc[positions]
        scores[positions] = references.scores_for_rows(
            part["total_vehicle_count"].to_numpy(dtype=np.float64),
            part["vehicle_density"].to_numpy(dtype=np.float64),
            part["median_spacing"].to_numpy(dtype=np.float64),
            n_ref=result.n_ref,
            g_ref=result.g_ref,
        )
    return pd.Series(scores, index=rows.index, name="score")


# ---------------------------------------------------------------------
# BLD-14 combination per checkpoint, direction and bucket
# ---------------------------------------------------------------------
def _pair_order(expected: Mapping[tuple[str, str], Sequence[int]]) -> list[tuple[str, str]]:
    """The pairs in LOCATION_CODES then DIRECTIONS order; any other pair after them."""
    known = [
        (code, direction)
        for code in dataset_rules.LOCATION_CODES
        for direction in dataset_rules.DIRECTIONS
        if (code, direction) in expected
    ]
    others = sorted(pair for pair in expected if pair not in known)
    return known + others


def combine_buckets(
    region_rows: pd.DataFrame, expected: Mapping[tuple[str, str], Sequence[int]]
) -> pd.DataFrame:
    """Combine the region rows of each checkpoint and direction per bucket (BLD-14).

    region_rows: one row per region and bucket after BLD-9, with the columns
    camera_region_id, observed_at, bucket_start, the four class counts,
    vehicle_density, median_spacing, is_saturated, mean_detection_confidence
    and score. expected: (location_code, direction) -> the confirmed region ids
    of that pair. The answer has one row per pair and bucket that has at least
    one region row, sorted by pair (LOCATION_CODES, DIRECTIONS) and bucket, with
    location_code, direction, bucket_start, regions_reporting, complete and
    CAMERA_COLUMNS. A bucket is complete only when every expected region has a
    row; otherwise every camera column is empty. As in scoring.combine_rows,
    a region with several rows keeps its latest one (observed_at, then input
    order), counts are summed, density, spacing (non-empty only), score and
    confidence (non-empty only) are averaged, and the score is empty when any
    kept row has no score.
    """
    pairs = _pair_order(expected)
    region_pair: dict[int, int] = {}
    for pair_index, pair in enumerate(pairs):
        for region_id in expected[pair]:
            region_pair[int(region_id)] = pair_index
    expected_count = np.array([len(set(expected[pair])) for pair in pairs], dtype=np.int64)

    region_ids = region_rows["camera_region_id"].to_numpy(dtype=np.int64)
    wanted = np.array([int(value) in region_pair for value in region_ids], dtype=bool)
    rows = region_rows.loc[wanted].copy()
    rows["_position"] = np.arange(len(rows), dtype=np.int64)
    rows["_pair"] = np.array(
        [region_pair[int(value)] for value in rows["camera_region_id"]], dtype=np.int64
    )
    # The latest row of a region in a bucket: observed_at, then the input order.
    rows = rows.sort_values(
        ["camera_region_id", "bucket_start", "observed_at", "_position"], kind="mergesort"
    )
    rows = rows.drop_duplicates(subset=["camera_region_id", "bucket_start"], keep="last")
    rows = rows.sort_values(["_pair", "bucket_start", "camera_region_id"], kind="mergesort")

    rows = rows.reset_index(drop=True)
    spacing = rows["median_spacing"].astype("float64")
    confidence = rows["mean_detection_confidence"].astype("float64")
    score = rows["score"].astype("float64")
    work = pd.DataFrame(
        {
            "_pair": rows["_pair"].astype("int64"),
            "bucket_start": pd.to_datetime(rows["bucket_start"], utc=True).dt.as_unit("us"),
            "car_count": rows["car_count"].astype("int64"),
            "motorcycle_count": rows["motorcycle_count"].astype("int64"),
            "bus_count": rows["bus_count"].astype("int64"),
            "heavy_vehicle_count": rows["heavy_vehicle_count"].astype("int64"),
            "vehicle_density": rows["vehicle_density"].astype("float64"),
            "spacing_sum": spacing.fillna(0.0),
            "spacing_n": spacing.notna().astype("int64"),
            "confidence_sum": confidence.fillna(0.0),
            "confidence_n": confidence.notna().astype("int64"),
            "score_sum": score.fillna(0.0),
            "score_n": score.notna().astype("int64"),
            "saturated": rows["is_saturated"].astype(bool).astype("int64"),
            "reporting": pd.Series(np.ones(len(rows), dtype=np.int64)),
        }
    )
    grouped = work.groupby(["_pair", "bucket_start"], sort=True).sum()
    grouped = grouped.reset_index()

    pair_index = grouped["_pair"].to_numpy(dtype=np.int64)
    reporting = grouped["reporting"].to_numpy(dtype=np.int64)
    complete = reporting == expected_count[pair_index]
    reporting_f = reporting.astype(np.float64)

    counts = {name: grouped[name].to_numpy(dtype=np.int64) for name in COUNT_COLUMNS}
    total = sum(counts.values()) if counts else np.array([], dtype=np.int64)
    total_f = np.asarray(total, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        shares = {
            name: np.where(total_f > 0, counts[column].astype(np.float64) / total_f, 0.0)
            for name, column in (
                ("share_car", "car_count"),
                ("share_motorcycle", "motorcycle_count"),
                ("share_bus", "bus_count"),
                ("share_heavy_vehicle", "heavy_vehicle_count"),
            )
        }
        density = grouped["vehicle_density"].to_numpy(dtype=np.float64) / reporting_f
        spacing_n = grouped["spacing_n"].to_numpy(dtype=np.int64)
        median_spacing = np.where(
            spacing_n > 0, grouped["spacing_sum"].to_numpy(dtype=np.float64) / spacing_n, np.nan
        )
        confidence_n = grouped["confidence_n"].to_numpy(dtype=np.int64)
        mean_confidence = np.where(
            confidence_n > 0,
            grouped["confidence_sum"].to_numpy(dtype=np.float64) / confidence_n,
            np.nan,
        )
        score_n = grouped["score_n"].to_numpy(dtype=np.int64)
        mean_score = np.where(
            score_n == reporting,
            grouped["score_sum"].to_numpy(dtype=np.float64) / reporting_f,
            np.nan,
        )
        saturated = grouped["saturated"].to_numpy(dtype=np.int64)
        saturated_fraction = saturated.astype(np.float64) / reporting_f

    def keep(values: np.ndarray) -> np.ndarray:
        """Values of complete buckets; NaN elsewhere (no figure for an incomplete bucket)."""
        return np.where(complete, values, np.nan)

    def keep_int(values: np.ndarray) -> pd.Series:
        """Whole numbers of complete buckets; empty (pd.NA) elsewhere."""
        whole = pd.Series(np.asarray(values, dtype=np.int64)).astype("Int64")
        return whole.mask(pd.Series(~complete))

    out = pd.DataFrame(
        {
            "location_code": pd.Series([pairs[i][0] for i in pair_index], dtype="str"),
            "direction": pd.Series([pairs[i][1] for i in pair_index], dtype="str"),
            "bucket_start": grouped["bucket_start"],
            "regions_reporting": reporting,
            "complete": complete.astype(bool),
            "car_count": keep_int(counts["car_count"]),
            "motorcycle_count": keep_int(counts["motorcycle_count"]),
            "bus_count": keep_int(counts["bus_count"]),
            "heavy_vehicle_count": keep_int(counts["heavy_vehicle_count"]),
            "total_vehicle_count": keep_int(np.asarray(total, dtype=np.int64)),
            "share_car": keep(shares["share_car"]),
            "share_motorcycle": keep(shares["share_motorcycle"]),
            "share_bus": keep(shares["share_bus"]),
            "share_heavy_vehicle": keep(shares["share_heavy_vehicle"]),
            "vehicle_density": keep(density),
            "median_spacing": keep(median_spacing),
            "spacing_missing": np.where(complete, np.isnan(median_spacing), True).astype(np.int64),
            "congestion_score": keep(mean_score),
            "saturated_fraction": keep(saturated_fraction),
            "any_saturated": keep_int((saturated > 0).astype(np.int64)),
            "mean_detection_confidence": keep(mean_confidence),
            "confidence_missing": np.where(complete, np.isnan(mean_confidence), True).astype(
                np.int64
            ),
        }
    )
    return out.reset_index(drop=True)


# ---------------------------------------------------------------------
# BLD-15 outliers: flagged, never removed
# ---------------------------------------------------------------------
def flag_outliers(totals: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Outlier flags of the complete-bucket totals of ONE pair, in time order (BLD-15).

    A bucket is checked when OUTLIER_WINDOW previous complete buckets exist. It
    is flagged (1.0) when abs(total - median) > max(OUTLIER_MIN_VEHICLES,
    OUTLIER_MAD_FACTOR * MAD), where median and MAD (median absolute
    deviation) are those of the previous totals; 0.0 when checked and not
    flagged; NaN when not checked. Also returns the medians and the limits
    used (NaN when not checked), for the inspection sample.
    """
    values = np.asarray(totals, dtype=np.float64)
    flags = np.full(values.size, np.nan)
    medians = np.full(values.size, np.nan)
    limits = np.full(values.size, np.nan)
    if values.size <= OUTLIER_WINDOW:
        return flags, medians, limits
    windows = np.lib.stride_tricks.sliding_window_view(values, OUTLIER_WINDOW)[:-1]
    window_median = np.median(windows, axis=1)
    mad = np.median(np.abs(windows - window_median[:, None]), axis=1)
    limit = np.maximum(OUTLIER_MIN_VEHICLES, OUTLIER_MAD_FACTOR * mad)
    checked = values[OUTLIER_WINDOW:]
    flags[OUTLIER_WINDOW:] = (np.abs(checked - window_median) > limit).astype(np.float64)
    medians[OUTLIER_WINDOW:] = window_median
    limits[OUTLIER_WINDOW:] = limit
    return flags, medians, limits
