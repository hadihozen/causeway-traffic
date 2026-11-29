"""Tests of the historical-average table and its predictor (Phase 7 contract 7.2, P7T-30 to P7T-37).

The training blocks below are MADE UP by hand: a few 5-minute buckets of
WOODLANDS/SG_TO_MY and TUAS/MY_TO_SG on dates of September 2026, with classes
and car waits typed in. Every expected cell is worked out by hand from HA-1 to
HA-8. Nothing here is a project result and no database is used.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from app.forecasting import historical_average
from app.forecasting.dataset import LoadedDataset
from app.forecasting.predictors import HistoricalAveragePredictor, WindowInput
from app.forecasting.train import TrainingConfig
from app.ml import dataset_rules
from app.ml.day_types import DAY_TYPE_RULE
from app.ml.forecast_artifacts import PATTERNS_FORMAT, validate_patterns
from app.ml.forecast_rules import HORIZON_MINUTES

WOODLANDS = ("WOODLANDS", "SG_TO_MY")
TUAS = ("TUAS", "MY_TO_SG")
W_KEY = "WOODLANDS/SG_TO_MY"
CONFIG = TrainingConfig(seed=7, threads=1, profile="quick")
MADEUP_VERSION = "madeup-p7-r20261120t010000"
# Singapore dates of September 2026 (weekday names checked with the calendar).
WORKING_DATES = ("2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04")  # Tue to Fri
SATURDAYS = ("2026-09-05", "2026-09-12")
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def bucket(
    pair: tuple[str, str],
    local_date: str,
    hour: int,
    minute: int = 0,
    *,
    level: str | None = "LOW",
    split: str = "train",
    missing: bool = False,
    sg_flag: float = 0.0,
    johor_flag: float = 0.0,
) -> dict[str, Any]:
    """One MADE-UP bucket row at a Singapore date and time."""
    local = datetime.fromisoformat(f"{local_date}T{hour:02d}:{minute:02d}:00")
    start = (local - timedelta(hours=8)).replace(tzinfo=UTC)
    return {
        "location_code": pair[0],
        "direction": pair[1],
        "bucket_start": start.strftime(TIME_FORMAT),
        "local_date": local_date,
        "split": split,
        "is_missing": 1.0 if missing else 0.0,
        "congestion_class": None if missing else level,
        "is_public_holiday_sg": sg_flag,
        "is_public_holiday_johor": johor_flag,
    }


def label(
    pair: tuple[str, str],
    row: dict[str, Any],
    wait: float,
    *,
    mode: str = "car",
    split: str = "train",
) -> dict[str, Any]:
    """One MADE-UP car label whose bucket is the given row."""
    return {
        "location_code": pair[0],
        "direction": pair[1],
        "travel_mode": mode,
        "split": split,
        "bucket_start": row["bucket_start"],
        "wait_minutes": float(wait),
    }


def madeup_dataset(
    rows: list[dict[str, Any]],
    labels: list[dict[str, Any]] = (),  # type: ignore[assignment]
    *,
    modelled: tuple[tuple[str, str], ...] = (WOODLANDS,),
) -> LoadedDataset:
    """A MADE-UP LoadedDataset holding only what build_patterns reads."""
    ordered = sorted(
        rows,
        key=lambda item: (
            dataset_rules.LOCATION_CODES.index(item["location_code"]),
            dataset_rules.DIRECTIONS.index(item["direction"]),
            item["bucket_start"],
        ),
    )
    buckets = pd.DataFrame(ordered)
    for name in ("location_code", "direction", "bucket_start", "local_date", "split"):
        buckets[name] = buckets[name].astype("str")
    buckets["congestion_class"] = pd.Series(list(buckets["congestion_class"]), dtype="str")
    label_frame = pd.DataFrame(
        list(labels),
        columns=["location_code", "direction", "travel_mode", "split", "bucket_start"]
        + ["wait_minutes"],
    )
    label_frame["wait_minutes"] = label_frame["wait_minutes"].astype(np.float64)
    pairs = tuple(dict.fromkeys((row["location_code"], row["direction"]) for row in ordered))
    return LoadedDataset(
        folder=Path("madeup_p7"),
        name="madeup_p7",
        manifest={},
        manifest_sha256="0" * 64,
        data_source="real",
        database_mode="test",
        database_name="causeway_traffic_test",
        buckets=buckets,
        labels=label_frame,
        references={},
        class_thresholds={},
        scaler={},
        file_bytes={},
        pairs=pairs,
        modelled_pairs=modelled,
        skipped_pairs=(),
        blocks=(),
        detector_versions=(),
        detection=None,
        test_block=None,
    )


def build(dataset: LoadedDataset, wait_pairs: Any = ()) -> dict[str, Any]:
    """build_patterns with the made-up version."""
    return historical_average.build_patterns(
        dataset, config=CONFIG, wait_pairs=wait_pairs, version=MADEUP_VERSION
    )


def cell_of(document: dict[str, Any], pair: str, day_type: str, hour: int) -> dict[str, Any]:
    """The one cell of a key; fails the test when it is not there."""
    found = [
        cell
        for cell in document["cells"]
        if f"{cell['location_code']}/{cell['direction']}" == pair
        and cell["day_type"] == day_type
        and cell["hour_of_day"] == hour
    ]
    assert len(found) == 1, (pair, day_type, hour)
    return found[0]


def hour8_rows() -> list[dict[str, Any]]:
    """Four working dates at 08:00 Singapore: LOW 5, MODERATE 1, HIGH 1, SEVERE 1."""
    levels = (("LOW", "LOW"), ("MODERATE", "LOW"), ("LOW", "HIGH"), ("LOW", "SEVERE"))
    rows = []
    for local_date, (first, second) in zip(WORKING_DATES, levels, strict=True):
        rows.append(bucket(WOODLANDS, local_date, 8, 0, level=first))
        rows.append(bucket(WOODLANDS, local_date, 8, 5, level=second))
    rows.append(bucket(WOODLANDS, WORKING_DATES[3], 8, 10, missing=True))  # masked: not counted
    return rows


def test_p7t_30_cells_of_a_hand_built_training_block() -> None:
    """P7T-30: counts, sample_count, distinct_dates and the most frequent class (HA-1, HA-3)."""
    rows = hour8_rows() + [bucket(TUAS, WORKING_DATES[0], 8, level="SEVERE")]
    dataset = madeup_dataset(rows)  # only WOODLANDS/SG_TO_MY is modelled

    # Rule (contract HA-1, HA-3): complete training buckets of the modelled pairs only.
    document = build(dataset)

    own = cell_of(document, W_KEY, "WORKING_DAY", 8)
    assert (own["low_count"], own["moderate_count"], own["high_count"], own["severe_count"]) == (
        5,
        1,
        1,
        1,
    )
    assert own["sample_count"] == 8
    assert own["distinct_dates"] == 4
    assert own["congestion_level"] == "LOW"
    assert own["is_fallback"] is False
    assert own["median_wait_minutes"] is None and own["wait_sample_count"] == 0
    # HA-5: the other day types of hour 8 have no bucket and take the all-day-types counts.
    for day_type in ("SATURDAY", "SUNDAY", "PUBLIC_HOLIDAY"):
        fallback = cell_of(document, W_KEY, day_type, 8)
        assert fallback["is_fallback"] is True
        assert fallback["sample_count"] == 8 and fallback["distinct_dates"] == 4
    assert len(document["cells"]) == 4  # hour 8 only; nothing for TUAS (not modelled)
    assert all(cell["location_code"] == "WOODLANDS" for cell in document["cells"])
    assert document["format"] == PATTERNS_FORMAT
    assert document["version"] == MADEUP_VERSION
    assert document["model_type"] == "historical_average"
    assert document["unclassifiable_dates_dropped"] == 0
    assert document["notice"] == "PIPELINE TEST ON MADE-UP DATA - not a result"
    assert len(validate_patterns(document)) == 4  # the AF-7 validator accepts it


def test_p7t_31_a_tie_goes_to_the_more_congested_class() -> None:
    """P7T-31: MODERATE 2 against HIGH 2 -> HIGH; LOW 2 against SEVERE 2 -> SEVERE (HA-4)."""
    rows = []
    for local_date, level in zip(
        WORKING_DATES, ("MODERATE", "MODERATE", "HIGH", "HIGH"), strict=True
    ):
        rows.append(bucket(WOODLANDS, local_date, 9, level=level))
    for local_date, level in zip(WORKING_DATES, ("LOW", "SEVERE", "LOW", "SEVERE"), strict=True):
        rows.append(bucket(WOODLANDS, local_date, 10, level=level))

    # Rule (contract HA-4): the class with the largest count; a tie -> the MORE congested.
    document = build(madeup_dataset(rows))

    assert cell_of(document, W_KEY, "WORKING_DAY", 9)["congestion_level"] == "HIGH"
    assert cell_of(document, W_KEY, "WORKING_DAY", 10)["congestion_level"] == "SEVERE"
    assert historical_average.mode_class([3, 3, 0, 0]) == "MODERATE"
    assert historical_average.mode_class([4, 0, 0, 0]) == "LOW"


def test_p7t_32_sparse_cell_falls_back_to_all_day_types() -> None:
    """P7T-32: 3 dates -> fallback; an empty key gets a fallback row; no data -> no row (HA-5)."""
    rows = [
        bucket(WOODLANDS, WORKING_DATES[0], 9, level="LOW"),
        bucket(WOODLANDS, WORKING_DATES[1], 9, level="LOW"),
        bucket(WOODLANDS, WORKING_DATES[2], 9, level="MODERATE"),
        bucket(WOODLANDS, SATURDAYS[0], 9, level="HIGH"),
        bucket(WOODLANDS, SATURDAYS[1], 9, level="HIGH"),
    ]

    # Rule (contract HA-5): fewer than 4 distinct dates -> the counts of ALL day types of
    # the same pair and hour, is_fallback true; at most 384 cells.
    document = build(madeup_dataset(rows))

    for day_type in ("WORKING_DAY", "SATURDAY", "SUNDAY", "PUBLIC_HOLIDAY"):
        cell = cell_of(document, W_KEY, day_type, 9)
        assert cell["is_fallback"] is True
        assert (cell["low_count"], cell["moderate_count"], cell["high_count"]) == (2, 1, 2)
        assert cell["sample_count"] == 5
        assert cell["distinct_dates"] == 5
        assert cell["congestion_level"] == "HIGH"  # LOW 2 against HIGH 2: the tie rule
    assert {cell["hour_of_day"] for cell in document["cells"]} == {9}  # hour 11 has no row


def test_p7t_33_unclassifiable_date_is_dropped_and_counted() -> None:
    """P7T-33: a date with an empty holiday flag is dropped and counted once (HA-2, DT-1)."""
    rows = [bucket(WOODLANDS, local_date, 8, level="LOW") for local_date in WORKING_DATES]
    rows += [
        bucket(WOODLANDS, "2026-09-07", 8, 0, level="SEVERE", sg_flag=np.nan),
        bucket(WOODLANDS, "2026-09-07", 8, 5, level="SEVERE", sg_flag=np.nan),
    ]

    # Rule (contract HA-2): day type None -> dropped; the distinct dates are counted.
    document = build(madeup_dataset(rows))

    assert document["unclassifiable_dates_dropped"] == 1
    own = cell_of(document, W_KEY, "WORKING_DAY", 8)
    assert own["sample_count"] == 4
    assert own["severe_count"] == 0


def test_p7t_33_public_holiday_cell_from_a_johor_flag() -> None:
    """P7T-33: a Johor public holiday on a weekday is a PUBLIC_HOLIDAY bucket (HA-1, DT-1)."""
    rows = [bucket(WOODLANDS, local_date, 8, level="LOW") for local_date in WORKING_DATES]
    rows.append(bucket(WOODLANDS, "2026-09-07", 8, level="SEVERE", johor_flag=1.0))

    # Rule (contract HA-1): the cell key uses the day type of the bucket's Singapore date.
    document = build(madeup_dataset(rows))

    holiday = cell_of(document, W_KEY, "PUBLIC_HOLIDAY", 8)
    assert holiday["is_fallback"] is True  # one date only: counts of all day types
    assert holiday["severe_count"] == 1 and holiday["sample_count"] == 5
    assert cell_of(document, W_KEY, "WORKING_DAY", 8)["severe_count"] == 0


def test_p7t_34_only_training_block_rows_are_read() -> None:
    """P7T-34: every validation, calibration, test and gap bucket SEVERE -> same table (HA-1)."""
    others = [
        ("2026-09-07", "gap"),
        ("2026-09-08", "validation"),
        ("2026-09-09", "calibration"),
        ("2026-09-10", "test"),
    ]

    def rows_with(level: str) -> list[dict[str, Any]]:
        rows = hour8_rows()
        for local_date, split in others:
            rows.append(bucket(WOODLANDS, local_date, 8, level=level, split=split))
            rows.append(bucket(WOODLANDS, local_date, 9, level=level, split=split))
        return rows

    # Rule (contract HA-1, EVAL-1): only the TRAINING block fits the table.
    calm = build(madeup_dataset(rows_with("LOW")))
    severe = build(madeup_dataset(rows_with("SEVERE")))

    assert calm == severe
    assert {cell["hour_of_day"] for cell in calm["cells"]} == {8}  # hour 9 has no train bucket
    assert cell_of(calm, W_KEY, "WORKING_DAY", 8)["sample_count"] == 8


def test_p7t_35_median_waits_own_cell_fallback_null_and_bands() -> None:
    """P7T-35: own cell >= 5 labels, hour fallback, NULL, band not passed, pair off (HA-6)."""
    rows: list[dict[str, Any]] = []
    for hour in (2, 8, 14, 20):
        rows += [bucket(WOODLANDS, local_date, hour) for local_date in WORKING_DATES]
    saturday_14 = bucket(WOODLANDS, SATURDAYS[0], 14)
    rows.append(saturday_14)
    tuas_rows = [bucket(TUAS, local_date, 8) for local_date in WORKING_DATES]
    rows += tuas_rows
    by_key = {
        (row["location_code"], row["local_date"], int(row["bucket_start"][11:13])): row
        for row in rows
    }

    def w_row(local_date: str, hour: int) -> dict[str, Any]:
        return by_key[("WOODLANDS", local_date, (hour - 8) % 24)]

    labels = []
    # Hour 8 (band 1): five labels in the working-day cell -> own median 14.25 -> 14.3.
    for wait in (10.0, 12.0, 14.25, 16.0, 18.0):
        labels.append(label(WOODLANDS, w_row(WORKING_DATES[0], 8), wait))
    # Hour 14 (band 2): four working-day labels and one Saturday label.
    for local_date, wait in zip(WORKING_DATES, (20.0, 22.0, 24.0, 26.0), strict=True):
        labels.append(label(WOODLANDS, w_row(local_date, 14), wait))
    labels.append(label(WOODLANDS, saturday_14, 30.0))
    # Hour 20 (band 3): four train labels only; five validation and five bus labels ignored.
    for local_date in WORKING_DATES:
        labels.append(label(WOODLANDS, w_row(local_date, 20), 40.0))
    for _ in range(5):
        labels.append(label(WOODLANDS, w_row(WORKING_DATES[0], 20), 50.0, split="validation"))
        labels.append(label(WOODLANDS, w_row(WORKING_DATES[1], 20), 50.0, mode="bus"))
    # Hour 2 (band 0, not passed): five labels.
    for _ in range(5):
        labels.append(label(WOODLANDS, w_row(WORKING_DATES[0], 2), 5.0))
    # TUAS is not a wait pair: five labels, no median.
    for row in tuas_rows + tuas_rows[:1]:
        labels.append(label(TUAS, row, 9.0))
    dataset = madeup_dataset(rows, labels, modelled=(WOODLANDS, TUAS))

    # Rule (contract HA-6): only wait pairs, only passed bands, train car labels,
    # own cell with >= 5, else the hour over all day types with >= 5, else NULL.
    document = build(dataset, wait_pairs={W_KEY: (1, 2, 3)})

    own = cell_of(document, W_KEY, "WORKING_DAY", 8)
    assert (own["median_wait_minutes"], own["wait_sample_count"], own["wait_is_fallback"]) == (
        14.3,
        5,
        False,
    )
    saturday_8 = cell_of(document, W_KEY, "SATURDAY", 8)
    assert (saturday_8["median_wait_minutes"], saturday_8["wait_is_fallback"]) == (14.3, True)
    working_14 = cell_of(document, W_KEY, "WORKING_DAY", 14)
    assert (
        working_14["median_wait_minutes"],
        working_14["wait_sample_count"],
        working_14["wait_is_fallback"],
    ) == (24.0, 5, True)
    working_20 = cell_of(document, W_KEY, "WORKING_DAY", 20)
    assert (working_20["median_wait_minutes"], working_20["wait_sample_count"]) == (None, 0)
    assert working_20["wait_is_fallback"] is False
    working_2 = cell_of(document, W_KEY, "WORKING_DAY", 2)
    assert working_2["median_wait_minutes"] is None and working_2["wait_sample_count"] == 0
    tuas = cell_of(document, "TUAS/MY_TO_SG", "WORKING_DAY", 8)
    assert tuas["median_wait_minutes"] is None and tuas["wait_sample_count"] == 0
    validate_patterns(document)


def test_p7t_35_no_wait_pair_means_every_median_is_null() -> None:
    """P7T-35: with no wait pair (0 labels, the real state) every median is NULL (HA-6)."""
    rows = hour8_rows()
    labels = [label(WOODLANDS, rows[0], 10.0) for _ in range(6)]

    # Rule (contract HA-6, WAIT-2): no pair in wait_pairs -> median NULL everywhere.
    document = build(madeup_dataset(rows, labels), wait_pairs=())

    assert all(cell["median_wait_minutes"] is None for cell in document["cells"])
    assert all(cell["wait_sample_count"] == 0 for cell in document["cells"])


def _window(day_types: tuple[str | None, ...], hours: tuple[int, ...]) -> WindowInput:
    """A MADE-UP window of WOODLANDS/SG_TO_MY; only the target day types and hours matter."""
    anchor = datetime(2026, 9, 2, 0, 0, tzinfo=UTC)
    return WindowInput(
        pair=WOODLANDS,
        anchor=anchor,
        steps=np.zeros((24, 39), dtype=np.float32),
        target_calendar=np.zeros((4, 14), dtype=np.float32),
        target_starts=tuple(anchor + timedelta(minutes=m) for m in HORIZON_MINUTES),
        target_day_types=day_types,
        target_local_hours=hours,
        latest_is_missing=False,
        observed_class=0,
        previous_class=0,
    )


def test_p7t_36_predictor_gives_count_shares_and_abstains() -> None:
    """P7T-36: probabilities = counts / sample_count; None day type or no cell abstains (HA-7)."""
    predictor = HistoricalAveragePredictor(build(madeup_dataset(hour8_rows()))["cells"])
    window = _window(("WORKING_DAY", None, "SATURDAY", "WORKING_DAY"), (8, 8, 8, 3))

    # Rule (contract HA-7): the cell of (pair, target day type, target Singapore hour).
    (answers,) = predictor.predict([window])

    assert len(answers) == 4
    assert answers[0].probabilities == pytest.approx((0.625, 0.125, 0.125, 0.125))
    assert answers[0].wait is None  # no median in the cell
    assert answers[1].probabilities is None  # unclassifiable target date
    assert answers[2].probabilities == pytest.approx((0.625, 0.125, 0.125, 0.125))
    assert answers[3].probabilities is None  # no cell at hour 3
    assert predictor.model_type == "historical_average"


def test_p7t_36_predictor_wait_is_the_cell_median() -> None:
    """P7T-36: a cell with a median gives wait (None, median, None) (HA-7)."""
    cell = {
        "location_code": "WOODLANDS",
        "direction": "SG_TO_MY",
        "day_type": "WORKING_DAY",
        "hour_of_day": 8,
        "low_count": 1,
        "moderate_count": 3,
        "high_count": 0,
        "severe_count": 0,
        "median_wait_minutes": 14.3,
    }  # a made-up cell
    predictor = HistoricalAveragePredictor([cell])

    # Rule (contract HA-7): wait = (None, median, None) when the cell has a median.
    (answers,) = predictor.predict([_window(("WORKING_DAY",) * 4, (8, 8, 9, 8))])

    assert answers[0].wait == (None, 14.3, None)
    assert answers[0].probabilities == pytest.approx((0.25, 0.75, 0.0, 0.0))
    assert answers[2].probabilities is None and answers[2].wait is None


def test_p7t_37_hyperparameter_keys() -> None:
    """P7T-37: the database_design 4.3 keys with the documents' values (HA-8)."""
    # Rule (contract HA-8): slot 60, Asia/Singapore, the day-type rule, 4 dates, 5 labels.
    result = historical_average.ha_hyperparameters(TrainingConfig(), 2)

    assert result == {
        "slot_minutes": 60,
        "timezone": "Asia/Singapore",
        "day_type_rule": DAY_TYPE_RULE,
        "min_dates_per_cell": 4,
        "min_wait_labels_per_cell": 5,
        "tie_break": "more_congested",
        "unclassifiable_dates_dropped": 2,
    }


def test_a_label_on_an_unclassifiable_date_counts_for_no_wait_median() -> None:
    """HA-2, HA-6 (review fix): four working-day car labels at 20:00 and a fifth on an
    unclassifiable date (empty holiday flag) -> the fifth counts neither for a cell nor for
    the hour fallback, as in the class counts: 4 < 5, so the median stays NULL."""
    rows = [bucket(WOODLANDS, local_date, 20) for local_date in WORKING_DATES]
    odd = bucket(WOODLANDS, "2026-09-07", 20, sg_flag=np.nan)
    rows.append(odd)
    labels = [label(WOODLANDS, row, 40.0) for row in rows]  # the last one on the odd date
    dataset = madeup_dataset(rows, labels)

    document = build(dataset, wait_pairs={W_KEY: (0, 1, 2, 3)})

    assert document["unclassifiable_dates_dropped"] == 1
    working_20 = cell_of(document, W_KEY, "WORKING_DAY", 20)
    assert (working_20["median_wait_minutes"], working_20["wait_sample_count"]) == (None, 0)
