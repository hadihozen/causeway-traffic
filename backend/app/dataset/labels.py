"""Waiting-time labels, the label report and the policy progress (BLD-22 to BLD-24, BLD-30).

A waiting-time LABEL comes only from a person: an accepted row whose source is
in the whitelist of ground_truth.label_sources_for(mode) (field_timing and
user_report; in the demonstration database only "synthetic"). The congestion
score is never a label and never a label column.

A label belongs to the bucket of its JOIN time (observed_at, the moment the
vehicle joined the queue), per travel mode. Several labels in one bucket give
their median. A bucket without a label keeps an EMPTY label and a count of 0.
A label keeps its value when its camera bucket is missing.

A label whose wait ends after the end of its block (label_end = observed_at
+ wait_minutes) gets the split "gap" and stays out of the bucket columns: its
value is partly decided by traffic of the next block, so it may not be a
target of the earlier block (changes after review). The wait columns are
targets only; Phase 7 never uses them as inputs before label_end.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final

import numpy as np
import pandas as pd

from app.dataset.calendar_features import (
    MICROSECONDS_PER_BUCKET,
    epoch_microseconds,
    format_utc,
    format_utc_series,
    utc_microseconds,
)
from app.ml import dataset_rules
from app.ml.ground_truth import SINGAPORE

LABEL_CSV_COLUMNS: Final[tuple[str, ...]] = (
    "label_id",
    "location_code",
    "direction",
    "travel_mode",
    "source",
    "observed_at",
    "bucket_start",
    "wait_minutes",
    "label_end",
    "split",
)
REPORT_COLUMNS: Final[tuple[str, ...]] = (
    "location_code",
    "direction",
    "travel_mode",
    "accepted_field_timing",
    "accepted_user_report",
    "accepted_synthetic",
    "accepted_automatically",
    "accepted_by_review",
    "pending",
    "flagged",
    "rejected",
    "distinct_accounts",
    "largest_account_share",
    "accepted_user_report_without_account",
    "max_created_at",
    "max_reviewed_at",
)
ALL_KEY: Final[str] = "ALL"
# The minimums of ml_plan section 5, shown next to the progress only; the
# Phase 7 training script decides (BLD-24).
MIN_ACCEPTED_LABELS: Final[int] = 150
MIN_LOCAL_DATES: Final[int] = 15
MIN_LABELS_PER_HOUR_BAND: Final[int] = 15
MIN_HOUR_BANDS: Final[int] = 3
HOUR_BANDS: Final[tuple[tuple[int, int], ...]] = ((0, 6), (6, 12), (12, 18), (18, 24))
MIN_FIELD_TIMINGS: Final[int] = 30
MIN_CALIBRATION_LABELS: Final[int] = 30
MIN_TEST_LABELS: Final[int] = 30
ZERO_LABEL_LINE: Final[str] = (
    "0 waiting-time labels: the waiting-time label columns are empty. In the real "
    "database this is expected until the supervisor answers decision 9."
)
POLICY_NOTE: Final[str] = "checked by the Phase 7 training script; shown here for progress only"
SYNTHETIC_POLICY_END: Final[str] = "evaluated on synthetic labels"


def wait_columns(mode: str) -> tuple[str, str]:
    """The two bucket-table columns of one travel mode: wait_<mode>_minutes, n_wait_<mode>."""
    return f"wait_{mode}_minutes", f"n_wait_{mode}"


def label_bucket_index(labels: pd.DataFrame, start_utc: datetime) -> np.ndarray:
    """The timeline index of each label's bucket (the bucket of its JOIN time)."""
    if not len(labels):
        return np.array([], dtype=np.int64)
    micros = epoch_microseconds(labels["observed_at"])
    return (micros - utc_microseconds(start_utc)) // MICROSECONDS_PER_BUCKET


def label_end_microseconds(labels: pd.DataFrame) -> np.ndarray:
    """Microseconds since 1970 of each label's end: its join time plus its wait."""
    if not len(labels):
        return np.array([], dtype=np.int64)
    waits = np.rint(labels["wait_minutes"].to_numpy(dtype=np.float64) * 60_000_000)
    return epoch_microseconds(labels["observed_at"]) + waits.astype(np.int64)


def label_splits(
    labels: pd.DataFrame, *, start_utc: datetime, names_by_index: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """The split of each label and whether its wait runs past the end of its block.

    The split is the block of the label's join bucket, except "gap" when the
    label ends (observed_at + wait_minutes) in a later block or gap. The last
    block runs to the end of the range, so a label of it never crosses.
    Returns (split names, crossing flags).
    """
    if not len(labels):
        return np.array([], dtype=object), np.array([], dtype=bool)
    index = label_bucket_index(labels, start_utc)
    names = np.asarray(names_by_index[index], dtype=object).copy()
    last_instant = label_end_microseconds(labels) - 1 - utc_microseconds(start_utc)
    end_index = np.maximum(index, last_instant // MICROSECONDS_PER_BUCKET)
    end_index = np.minimum(end_index, names_by_index.size - 1)
    crossing = (names != dataset_rules.GAP_SPLIT_NAME) & (names_by_index[end_index] != names)
    names[crossing] = dataset_rules.GAP_SPLIT_NAME
    return names, np.asarray(crossing, dtype=bool)


def bucket_label_columns(
    labels: pd.DataFrame,
    *,
    location_code: str,
    direction: str,
    start_utc: datetime,
    n_buckets: int,
) -> pd.DataFrame:
    """The eight label columns of one pair's timeline (BLD-22).

    wait_<mode>_minutes is the median of the labels of that mode whose join
    time falls in the bucket (empty without a label); n_wait_<mode> their
    number (0 without a label).
    """
    columns: dict[str, Any] = {}
    index = label_bucket_index(labels, start_utc)
    in_pair = (
        (labels["location_code"] == location_code).to_numpy(dtype=bool)
        & (labels["direction"] == direction).to_numpy(dtype=bool)
        & (index >= 0)
        & (index < n_buckets)
    )
    for mode in dataset_rules.WAIT_MODES:
        minutes_name, count_name = wait_columns(mode)
        minutes = np.full(n_buckets, np.nan)
        counts = np.zeros(n_buckets, dtype=np.int64)
        chosen = in_pair & (labels["travel_mode"] == mode).to_numpy(dtype=bool)
        if chosen.any():
            part = pd.DataFrame(
                {
                    "index": index[chosen],
                    "wait": labels["wait_minutes"].to_numpy(dtype=np.float64)[chosen],
                }
            )
            grouped = part.groupby("index", sort=True)["wait"].agg(["median", "size"])
            positions = grouped.index.to_numpy(dtype=np.int64)
            minutes[positions] = grouped["median"].to_numpy(dtype=np.float64)
            counts[positions] = grouped["size"].to_numpy(dtype=np.int64)
        columns[minutes_name] = minutes
        columns[count_name] = counts
    return pd.DataFrame(columns)


def labels_csv_frame(
    labels: pd.DataFrame, *, start_utc: datetime, names_by_index: np.ndarray
) -> pd.DataFrame:
    """Every label of every checkpoint as a line of labels.csv (BLD-22).

    Sorted by observed_at, label_id. split is the block of the label's bucket
    on the global timeline, or "gap" when the wait ends after that block
    (label_splits). label_end is observed_at + wait_minutes. Times use the
    one format of the builder.
    """
    index = label_bucket_index(labels, start_utc)
    if len(labels) and (index.min() < 0 or index.max() >= names_by_index.size):
        raise ValueError("a label lies outside the timeline")
    names, _crossing = label_splits(labels, start_utc=start_utc, names_by_index=names_by_index)
    bucket_micros = utc_microseconds(start_utc) + index * MICROSECONDS_PER_BUCKET
    end_micros = label_end_microseconds(labels)
    frame = pd.DataFrame(
        {
            "label_id": labels["label_id"].astype("int64"),
            "location_code": labels["location_code"],
            "direction": labels["direction"],
            "travel_mode": labels["travel_mode"],
            "source": labels["source"],
            "observed_at": format_utc_series(labels["observed_at"]),
            "bucket_start": format_utc_series(
                pd.Series(pd.to_datetime(bucket_micros, unit="us", utc=True), index=labels.index)
            ),
            "wait_minutes": labels["wait_minutes"].astype("float64"),
            "label_end": format_utc_series(
                pd.Series(pd.to_datetime(end_micros, unit="us", utc=True), index=labels.index)
            ),
            "split": pd.Series(names, index=labels.index, dtype=object),
        }
    )
    frame = frame.assign(_at=labels["observed_at"])
    frame = frame.sort_values(["_at", "label_id"], kind="mergesort").drop(columns="_at")
    return frame.reset_index(drop=True)[list(LABEL_CSV_COLUMNS)]


def _group_report(rows: pd.DataFrame) -> dict[str, Any]:
    """The report numbers of one group of rows (BLD-23); no user id is returned."""
    accepted = rows["quality_status"] == "accepted"
    accepted_user = rows.loc[accepted & (rows["source"] == "user_report")]
    # A report whose account was deleted keeps user_id NULL: it belongs to no
    # known account, so it never counts as "one account" (changes after review).
    known = accepted_user["user_id"].map(lambda value: value is not None and value == value)
    with_account = accepted_user.loc[known.astype(bool)]
    share: str = ""
    if len(with_account):
        per_account = with_account["user_id"].map(lambda value: str(value)).value_counts()
        share = f"{float(per_account.max()) / len(accepted_user):.4f}"
    accounts = {str(value) for value in rows["user_id"] if value is not None and value == value}
    created = rows["created_at"].dropna()
    reviewed = rows["reviewed_at"].dropna()
    return {
        "accepted_field_timing": int((accepted & (rows["source"] == "field_timing")).sum()),
        "accepted_user_report": int(len(accepted_user)),
        "accepted_synthetic": int((accepted & (rows["source"] == "synthetic")).sum()),
        "accepted_automatically": int((accepted & rows["reviewed_at"].isna()).sum()),
        "accepted_by_review": int((accepted & rows["reviewed_at"].notna()).sum()),
        "pending": int((rows["quality_status"] == "pending").sum()),
        "flagged": int((rows["quality_status"] == "flagged").sum()),
        "rejected": int((rows["quality_status"] == "rejected").sum()),
        "distinct_accounts": len(accounts),
        "largest_account_share": share,
        "accepted_user_report_without_account": int(len(accepted_user) - len(with_account)),
        "max_created_at": format_utc(created.max().to_pydatetime()) if len(created) else "",
        "max_reviewed_at": format_utc(reviewed.max().to_pydatetime()) if len(reviewed) else "",
    }


def label_report(report_rows: pd.DataFrame) -> pd.DataFrame:
    """label_report.csv: one line per checkpoint, direction and mode with a row, then ALL (BLD-23).

    Accepted rows by source; accepted automatically (reviewed_at empty) against
    accepted by review; pending, flagged, rejected; the number of distinct
    accounts and the largest share of accepted user reports from one known
    account (4 decimals, over every accepted user report; empty without an
    accepted user report of a known account); the accepted user reports whose
    account was deleted (user_id NULL); the latest created_at and reviewed_at.
    No user id is written.
    """
    lines: list[dict[str, Any]] = []
    keys = sorted(
        {
            (str(row.location_code), str(row.direction), str(row.travel_mode))
            for row in report_rows.itertuples(index=False)
        }
    )
    for code, direction, mode in keys:
        part = report_rows.loc[
            (report_rows["location_code"] == code)
            & (report_rows["direction"] == direction)
            & (report_rows["travel_mode"] == mode)
        ]
        lines.append(
            {"location_code": code, "direction": direction, "travel_mode": mode}
            | _group_report(part)
        )
    lines.append(
        {"location_code": ALL_KEY, "direction": ALL_KEY, "travel_mode": ALL_KEY}
        | _group_report(report_rows)
    )
    return pd.DataFrame(lines, columns=list(REPORT_COLUMNS))


def label_report_lines(report: pd.DataFrame) -> list[str]:
    """The label report as plain text lines for the summary."""
    lines = ["Label report (" + ", ".join(REPORT_COLUMNS) + "):"]
    for row in report.itertuples(index=False):
        values = [str(getattr(row, name)) for name in REPORT_COLUMNS]
        lines.append("  " + ", ".join(value if value else "-" for value in values))
    return lines


def policy_progress_lines(
    labels: pd.DataFrame,
    report: pd.DataFrame,
    *,
    start_utc: datetime,
    names_by_index: np.ndarray,
    synthetic: bool,
) -> list[str]:
    """The progress towards the minimum-label policy of ml_plan section 5 (BLD-24).

    Printed only; never decided here. In demonstration mode the labels are
    called synthetic, the field-timing condition is not applicable, and the
    block ends with "evaluated on synthetic labels".
    """
    heading = "accepted synthetic labels" if synthetic else "accepted real labels"
    lines = [f"Policy progress (minimums of ml_plan section 5): {POLICY_NOTE}."]
    if not len(labels):
        lines.append("  no labels in the range")
    names, _crossing = label_splits(labels, start_utc=start_utc, names_by_index=names_by_index)
    local = (
        pd.to_datetime(labels["observed_at"], utc=True).dt.tz_convert(SINGAPORE)
        if len(labels)
        else pd.Series([], dtype="datetime64[us, UTC]")
    )
    keys = sorted(
        {
            (str(row.location_code), str(row.direction), str(row.travel_mode))
            for row in labels.itertuples(index=False)
        }
    )
    report_by_key: Mapping[tuple[str, str, str], Any] = {
        (str(row.location_code), str(row.direction), str(row.travel_mode)): row
        for row in report.itertuples(index=False)
    }
    for key in keys:
        chosen = (
            (labels["location_code"] == key[0]).to_numpy(dtype=bool)
            & (labels["direction"] == key[1]).to_numpy(dtype=bool)
            & (labels["travel_mode"] == key[2]).to_numpy(dtype=bool)
        )
        part_local = local[chosen]
        hours = part_local.dt.hour.to_numpy(dtype=np.int64)
        bands = sum(
            1
            for low, high in HOUR_BANDS
            if int(((hours >= low) & (hours < high)).sum()) >= MIN_LABELS_PER_HOUR_BAND
        )
        dates = len(set(part_local.dt.strftime("%Y-%m-%d")))
        field = int((labels["source"].to_numpy()[chosen] == "field_timing").sum())
        calibration = int((names[chosen] == "calibration").sum())
        test = int((names[chosen] == "test").sum())
        row = report_by_key.get(key)
        accounts = 0 if row is None else int(row.distinct_accounts)
        share = "-" if row is None or not row.largest_account_share else row.largest_account_share
        field_text = (
            "field timings not applicable (synthetic labels)"
            if synthetic
            else f"field timings {field}/{MIN_FIELD_TIMINGS}"
        )
        lines.append(
            f"  {key[0]} {key[1]} {key[2]}: {heading} {int(chosen.sum())}/{MIN_ACCEPTED_LABELS}, "
            f"local dates {dates}/{MIN_LOCAL_DATES}, hour bands with {MIN_LABELS_PER_HOUR_BAND}+ "
            f"labels {bands}/{len(HOUR_BANDS)} (need {MIN_HOUR_BANDS}), {field_text}, "
            f"calibration labels {calibration}/{MIN_CALIBRATION_LABELS}, "
            f"test labels {test}/{MIN_TEST_LABELS}, distinct accounts {accounts}, "
            f"largest account share {share}"
        )
    if synthetic:
        lines.append(SYNTHETIC_POLICY_END)
    return lines
