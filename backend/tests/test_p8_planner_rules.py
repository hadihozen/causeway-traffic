"""Tests of app.ml.planner_rules (Phase 8 contract 4.2, PR-1 to PR-21). No database.

What is checked:
- P8F-01: the constants and their Phase 7 copies, the 32 element keys (PR-1, PR-15);
- P8F-02: the 120-minute rule (PR-2);
- P8F-03: the departure checks and their messages (PR-3);
- P8F-04: the candidate departures and their bounds (PR-4);
- P8F-05: the forecast option, each reason in order and the copied values (PR-5, PR-6);
- P8F-06: the waits and confidence caps of a paired checkpoint (PR-10, PR-11);
- P8F-07: the pattern version rule for every mode and data source (PR-7);
- P8F-08: the pattern option, each reason in order and the cell key (PR-8);
- P8F-09: a usable pattern option and its confidence (PR-8, PR-9);
- P8F-10: the ranking and the tie rule (PR-12);
- P8F-11: the checkpoint waiting-time saving (PR-13);
- P8F-12: the element order and flags, and the summaries read back from elements
  (PR-14, PR-16, PR-17);
- P8F-13: every element is plain JSON (PR-18);
- P8F-14: the exact explanation for eight fixed cases (PR-19);
- P8F-15: the exact "no estimate" text (PR-20);
- P8F-16: the journey note is in every explanation (PR-21).

Every checkpoint, forecast row, pattern cell and version below is a MADE-UP test
input that lives in memory only (names start with madeup / MADEUP). The checkpoint
codes and names repeat the seeded locations so the sentences read naturally.
"""

import dataclasses
import json
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from app.ml import planner_rules
from app.ml.planner_rules import (
    Checkpoint,
    ForecastRow,
    Option,
    PatternCell,
    PatternVersion,
)
from app.schemas import levels as levels_schema
from app.schemas import predictions as predictions_schema
from tests.planner_fixtures import P8_ANCHOR, P8_GENERATED_AT, P8_LATER, P8_NOW

# ---------------------------------------------------------------------
# Made-up checkpoints, rows, cells and versions (in memory only)
# ---------------------------------------------------------------------
NAMES: dict[str, str] = {
    "WOODLANDS": "Woodlands Checkpoint",
    "TUAS": "Tuas Checkpoint",
    "JB_CIQ": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
    "SECOND_LINK": "Kompleks Sultan Abu Bakar (Second Link CIQ)",
    "MADEUP_LONELY": "Madeup lonely checkpoint",
}
WOODLANDS = Checkpoint(
    1, "WOODLANDS", NAMES["WOODLANDS"], True, 3, "JB_CIQ", NAMES["JB_CIQ"], False
)
TUAS = Checkpoint(2, "TUAS", NAMES["TUAS"], True, 4, "SECOND_LINK", NAMES["SECOND_LINK"], False)
JB_CIQ = Checkpoint(3, "JB_CIQ", NAMES["JB_CIQ"], False, 1, "WOODLANDS", NAMES["WOODLANDS"], True)
SECOND_LINK = Checkpoint(
    4, "SECOND_LINK", NAMES["SECOND_LINK"], False, 2, "TUAS", NAMES["TUAS"], True
)
# A made-up checkpoint without cameras and without a paired camera checkpoint.
LONELY = Checkpoint(9, "MADEUP_LONELY", NAMES["MADEUP_LONELY"], False, None, None, None, None)

MADEUP_RF_ID = 5
MADEUP_HA_ID = 7
RF_LABEL = "random_forest/madeup-p8-rf-1"
HA_LABEL = "historical_average/madeup-p8-ha-1"
REAL_VERSION = PatternVersion(id=MADEUP_HA_ID, training_data_source="real")
SYNTHETIC_VERSION = PatternVersion(id=MADEUP_HA_ID, training_data_source="synthetic")

# 12:32:30 Singapore time: nearest to the +30 row (12:30) of the made-up cycle.
D_SOON = P8_NOW + timedelta(minutes=25)

THIRTY_TWO_KEYS: tuple[str, ...] = (
    "location_code", "departure_at", "is_recommended", "rank", "reason", "estimate_basis",
    "method", "model_version_id", "confidence_level", "congestion_level",
    "predicted_wait_minutes", "wait_unavailable_reason", "is_saving_reference",
    "is_paired_estimate", "source_location_id", "source_location_code", "prediction_result_id",
    "generated_at", "target_time", "horizon_minutes", "offset_minutes", "day_type",
    "hour_of_day", "low_count", "moderate_count", "high_count", "severe_count", "sample_count",
    "distinct_dates", "is_fallback", "wait_sample_count", "wait_is_fallback",
)  # fmt: skip


def frow(
    row_id: int,
    horizon: int,
    *,
    level: str | None = "MODERATE",
    wait: str | None = None,
    confidence: str = "MEDIUM",
    method: str = "random_forest",
    generated_at: datetime = P8_GENERATED_AT,
    anchor: datetime = P8_ANCHOR,
) -> ForecastRow:
    """One MADE-UP stored forecast row: target time = anchor + horizon."""
    return ForecastRow(
        id=row_id,
        generated_at=generated_at,
        target_time=anchor + timedelta(minutes=horizon),
        horizon_minutes=horizon,
        congestion_level=level,
        predicted_wait_minutes=None if wait is None else Decimal(wait),
        confidence_level=confidence,
        method=method,
        model_version_id=MADEUP_RF_ID,
        data_source="real",
    )


def cycle(**overrides: Any) -> list[ForecastRow]:
    """A MADE-UP cycle with the four horizons 0, 30, 60 and 120 (ids 100 to 103)."""
    return [
        frow(100 + index, horizon, **overrides) for index, horizon in enumerate((0, 30, 60, 120))
    ]


def cell(
    *,
    location_id: int = 1,
    day_type: str = "WORKING_DAY",
    hour: int = 15,
    level: str = "MODERATE",
    counts: tuple[int, int, int, int] = (10, 30, 15, 5),
    distinct_dates: int = 12,
    is_fallback: bool = False,
    median: str | None = None,
    wait_samples: int = 0,
    wait_is_fallback: bool = False,
) -> PatternCell:
    """One MADE-UP pattern cell (sample_count is the sum of the four counts)."""
    return PatternCell(
        location_id=location_id,
        direction="SG_TO_MY",
        day_type=day_type,
        hour_of_day=hour,
        congestion_level=level,
        low_count=counts[0],
        moderate_count=counts[1],
        high_count=counts[2],
        severe_count=counts[3],
        sample_count=sum(counts),
        distinct_dates=distinct_dates,
        is_fallback=is_fallback,
        median_wait_minutes=None if median is None else Decimal(median),
        wait_sample_count=wait_samples,
        wait_is_fallback=wait_is_fallback,
    )


def forecast(
    checkpoint: Checkpoint,
    rows: list[ForecastRow],
    *,
    departure: datetime = D_SOON,
    requested: bool = True,
    max_age_seconds: int = 900,
    now: datetime = P8_NOW,
) -> Option:
    """planner_rules.forecast_option with the usual made-up arguments."""
    return planner_rules.forecast_option(
        checkpoint,
        departure_at=departure,
        is_requested_time=requested,
        rows=rows,
        now=now,
        max_age_seconds=max_age_seconds,
    )


def pattern(
    checkpoint: Checkpoint,
    the_cell: PatternCell | None,
    *,
    departure: datetime = P8_LATER,
    version: PatternVersion | None = REAL_VERSION,
    version_reason: str | None = None,
    flags: tuple[bool | None, bool | None] = (False, False),
    requested: bool = True,
) -> Option:
    """planner_rules.pattern_option with the usual made-up arguments."""
    return planner_rules.pattern_option(
        checkpoint,
        direction="SG_TO_MY",
        departure_at=departure,
        is_requested_time=requested,
        version=version,
        version_reason=version_reason,
        sg_public_holiday=flags[0],
        my_public_holiday=flags[1],
        cell=the_cell,
    )


def usable(
    checkpoint: Checkpoint,
    *,
    departure: datetime = D_SOON,
    level: str = "MODERATE",
    wait: str | None = None,
    requested: bool = True,
    confidence: str = "MEDIUM",
) -> Option:
    """A MADE-UP usable forecast option built directly (for the ranking tests)."""
    paired = not checkpoint.has_camera_coverage
    wait_value = None if (wait is None or paired) else Decimal(wait)
    if wait_value is not None:
        wait_reason = None
    else:
        wait_reason = "paired_estimate" if paired else "not_enough_measured_data"
    return Option(
        checkpoint=checkpoint,
        departure_at=departure,
        is_requested_time=requested,
        estimate_basis="forecast",
        reason=None,
        method="paired_estimate" if paired else "random_forest",
        model_version_id=MADEUP_RF_ID,
        confidence_level="LOW" if paired else confidence,
        congestion_level=level,
        predicted_wait_minutes=wait_value,
        wait_unavailable_reason=wait_reason,
        forecast=None,
        offset_minutes=None,
        day_type=None,
        hour_of_day=None,
        cell=None,
    )


def unusable(
    checkpoint: Checkpoint, *, departure: datetime = D_SOON, reason: str = "no_forecast_yet"
) -> Option:
    """A MADE-UP unusable forecast option."""
    return Option(
        checkpoint=checkpoint,
        departure_at=departure,
        is_requested_time=True,
        estimate_basis="forecast",
        reason=reason,
        method=None,
        model_version_id=None,
        confidence_level="UNAVAILABLE",
        congestion_level=None,
        predicted_wait_minutes=None,
        wait_unavailable_reason=None,
        forecast=None,
        offset_minutes=None,
        day_type=None,
        hour_of_day=None,
        cell=None,
    )


def chain(
    options: list[Option], *, preferred: int | None = None
) -> tuple[planner_rules.Ranking, planner_rules.Saving, list[dict[str, Any]]]:
    """Rank, saving and elements, exactly as the planner service runs them (PL-5)."""
    ranking = planner_rules.rank_options(options, preferred_location_id=preferred)
    saving = planner_rules.wait_saving(ranking, preferred_location_id=preferred)
    return ranking, saving, planner_rules.alternatives(ranking, saving)


# ---------------------------------------------------------------------
# P8F-01: constants
# ---------------------------------------------------------------------
def test_p8f01_the_constants_equal_the_phase7_copies_and_the_contract() -> None:
    """P8F-01 (PR-1): the year bounds and window equal app.schemas.predictions; fixed values."""
    # Rule (contract PR-1): the copies equal the Phase 7 constants of app/schemas/predictions.py.
    copies = (
        planner_rules.MIN_YEAR,
        planner_rules.MAX_YEAR,
        planner_rules.FORECAST_WINDOW_BEFORE,
        planner_rules.FORECAST_WINDOW_AFTER,
    )

    assert copies == (
        predictions_schema.PREDICTIONS_MIN_YEAR,
        predictions_schema.PREDICTIONS_MAX_YEAR,
        timedelta(seconds=predictions_schema.FORECAST_WINDOW_BEFORE_SECONDS),
        timedelta(seconds=predictions_schema.FORECAST_WINDOW_AFTER_SECONDS),
    )
    assert copies == (2020, 2099, timedelta(seconds=300), timedelta(seconds=900))
    assert planner_rules.FORECAST_LIMIT == timedelta(minutes=120)
    assert planner_rules.PAST_TOLERANCE == timedelta(seconds=300)
    assert planner_rules.MAX_DAYS_AHEAD == 31
    assert planner_rules.MAX_LATER_HOURS == 3
    assert planner_rules.LATER_STEP == timedelta(minutes=60)
    assert planner_rules.MAX_CHECKPOINTS == 2
    assert planner_rules.LONGEST_HORIZON == timedelta(minutes=120)
    assert dict(planner_rules.DEPARTURE_COUNTRY) == {"SG_TO_MY": "SG", "MY_TO_SG": "MY"}
    assert planner_rules.FORECAST_BASIS == "forecast"
    assert planner_rules.PATTERN_BASIS == "historical_pattern"
    assert planner_rules.HISTORICAL_AVERAGE_METHOD == "historical_average"
    assert planner_rules.PAIRED_METHOD == "paired_estimate"
    assert planner_rules.LITTLES_LAW_METHOD == "littles_law"
    assert planner_rules.LEVEL_ORDER == ("LOW", "MODERATE", "HIGH", "SEVERE")
    assert planner_rules.CONFIDENCE_ORDER == ("HIGH", "MEDIUM", "LOW", "UNAVAILABLE")
    assert planner_rules.WAIT_UNAVAILABLE_REASONS == ("not_enough_measured_data", "paired_estimate")
    assert planner_rules.SAVING_UNAVAILABLE_REASONS == (
        "paired_estimate",
        "no_other_option",
        "not_enough_measured_data",
    )
    assert planner_rules.RANKED_BY == ("waiting_time", "congestion_level")


def test_p8f01_the_reasons_texts_and_notes_are_the_words_of_the_contract() -> None:
    """P8F-01 (PR-1, PR-19, PR-20): the 11 reasons with their texts, the day words, the notes."""
    # Rule (contract PR-20): one plain sentence part per reason, in the order of UNUSABLE_REASONS.
    texts = dict(planner_rules.REASON_TEXT)

    assert planner_rules.UNUSABLE_REASONS == (
        "no_forecast_yet", "forecast_stale", "outside_forecast_window", "no_usable_forecast",
        "littles_law_row", "no_active_pattern_version", "synthetic_version_outside_demo",
        "real_version_in_demo", "no_paired_checkpoint", "holiday_calendar_not_loaded",
        "no_pattern_cell",
    )  # fmt: skip
    assert texts == {
        "no_forecast_yet": "no forecast has been stored yet",
        "forecast_stale": "the newest forecast is too old",
        "outside_forecast_window": "the stored forecasts do not reach this time",
        "no_usable_forecast": "the stored forecast gives no congestion level",
        "littles_law_row": "only a Little's Law estimate is stored",
        "no_active_pattern_version": "no historical pattern is active",
        "synthetic_version_outside_demo": (
            "the active pattern is synthetic and this is not demonstration mode"
        ),
        "real_version_in_demo": "the active pattern is real and this is demonstration mode",
        "no_paired_checkpoint": "no checkpoint with cameras is paired with it",
        "holiday_calendar_not_loaded": "the holiday calendar of that year is not loaded",
        "no_pattern_cell": "the pattern has no row for that day type and hour",
    }
    assert dict(planner_rules.DAY_TYPE_WORDS) == {
        "WORKING_DAY": "working days",
        "SATURDAY": "Saturdays",
        "SUNDAY": "Sundays",
        "PUBLIC_HOLIDAY": "public holidays",
    }
    assert planner_rules.JOURNEY_NOTE == (
        "Any waiting time here is the car waiting time at the named checkpoint only; the other "
        "end of the crossing, the travel time to the checkpoint and the total journey time are "
        "not estimated."
    )
    assert planner_rules.PATTERN_NOTE == (
        "A pattern-based estimate from past traffic at this hour and day type: it does not "
        "react to today's traffic, weather or school holidays. It uses one-hour slots and four "
        "day types, and a public-holiday estimate often rests on few past dates."
    )
    assert planner_rules.DEMO_SENTENCE == "Demonstration data - not real traffic."
    assert planner_rules.DEMO_SENTENCE == levels_schema.DEMO_NOTICE + "."


def test_p8f01_alternative_keys_are_the_32_names_of_pr15_in_order() -> None:
    """P8F-01 (PR-15): ALTERNATIVE_KEYS has exactly the 32 keys of the table, in that order."""
    # Rule (contract PR-15): exactly these 32 keys in this order.
    keys = planner_rules.ALTERNATIVE_KEYS

    assert keys == THIRTY_TWO_KEYS
    assert len(keys) == 32


# ---------------------------------------------------------------------
# P8F-02 to P8F-04: departure times
# ---------------------------------------------------------------------
def test_p8f02_exactly_120_minutes_is_a_forecast_and_one_microsecond_more_a_pattern() -> None:
    """P8F-02 (PR-2): the 120-minute boundary is inclusive and measured from the request."""
    # Rule (contract PR-2): departure_at - now <= 120 minutes -> "forecast".
    at_limit = planner_rules.estimate_basis_for(P8_NOW + timedelta(minutes=120), now=P8_NOW)
    beyond = planner_rules.estimate_basis_for(
        P8_NOW + timedelta(minutes=120, microseconds=1), now=P8_NOW
    )

    assert at_limit == "forecast"
    assert beyond == "historical_pattern"
    assert planner_rules.estimate_basis_for(P8_NOW - timedelta(minutes=4), now=P8_NOW) == (
        "forecast"
    )
    assert planner_rules.estimate_basis_for(P8_LATER, now=P8_NOW) == "historical_pattern"
    # The same moment written with a +08:00 offset gives the same answer.
    singapore = timezone(timedelta(hours=8))
    same_limit = (P8_NOW + timedelta(minutes=120)).astimezone(singapore)
    assert planner_rules.estimate_basis_for(same_limit, now=P8_NOW) == "forecast"


def test_p8f02_a_naive_time_is_refused() -> None:
    """P8F-02 (PR-2, CV8-1): a datetime without a time zone is a ValueError."""
    naive = datetime(2026, 11, 20, 12, 0)

    # Rule (contract CV8-1): every datetime crossing a function boundary is aware.
    with pytest.raises(ValueError):
        planner_rules.estimate_basis_for(naive, now=P8_NOW)
    with pytest.raises(ValueError):
        planner_rules.estimate_basis_for(P8_NOW, now=naive)


def test_p8f03_the_departure_checks_and_their_messages() -> None:
    """P8F-03 (PR-3): 300 s in the past is accepted, 301 s refused; 31 days ahead the limit."""
    # Rule (contract PR-3): the two 422 messages, or None.
    too_early = planner_rules.check_departure(P8_NOW - timedelta(seconds=301), now=P8_NOW)
    just_in = planner_rules.check_departure(P8_NOW - timedelta(seconds=300), now=P8_NOW)
    last_day = planner_rules.check_departure(P8_NOW + timedelta(days=31), now=P8_NOW)
    too_late = planner_rules.check_departure(P8_NOW + timedelta(days=31, seconds=1), now=P8_NOW)

    assert too_early == "departure_time must not be more than 5 minutes in the past"
    assert just_in is None
    assert last_day is None
    assert too_late == "departure_time must be at most 31 days ahead"
    assert planner_rules.check_departure(P8_NOW, now=P8_NOW) is None
    with pytest.raises(ValueError):
        planner_rules.check_departure(datetime(2026, 11, 20, 12, 0), now=P8_NOW)


def test_p8f04_candidate_departures_are_one_hour_apart_in_utc() -> None:
    """P8F-04 (PR-4): k later hours give k + 1 times, in time order, in UTC."""
    singapore = timezone(timedelta(hours=8))
    start = D_SOON.astimezone(singapore)

    # Rule (contract PR-4): [d + i * LATER_STEP for i in range(k + 1)].
    times = planner_rules.candidate_departures(start, later_hours=3)

    assert times == [D_SOON + timedelta(hours=hour) for hour in range(4)]
    assert all(moment.tzinfo == UTC for moment in times)
    assert planner_rules.candidate_departures(D_SOON, later_hours=0) == [D_SOON]


@pytest.mark.parametrize("later_hours", [4, -1, True, False, 1.0, "1"])
def test_p8f04_later_hours_outside_0_to_3_or_not_a_whole_number_are_refused(
    later_hours: Any,
) -> None:
    """P8F-04 (PR-4): 4, -1, a bool, a float and a text are a ValueError."""
    # Rule (contract PR-4): ValueError unless 0 <= k <= MAX_LATER_HOURS and k is not a bool.
    with pytest.raises(ValueError):
        planner_rules.candidate_departures(D_SOON, later_hours=later_hours)


def test_p8f04_a_naive_departure_is_refused() -> None:
    """P8F-04 (PR-4, CV8-1): candidate_departures refuses a naive time."""
    # Rule (contract CV8-1): a naive datetime is a ValueError.
    with pytest.raises(ValueError):
        planner_rules.candidate_departures(datetime(2026, 11, 20, 12, 0), later_hours=1)


# ---------------------------------------------------------------------
# P8F-05: the forecast option
# ---------------------------------------------------------------------
def test_p8f05_no_rows_gives_no_forecast_yet() -> None:
    """P8F-05 (PR-5 case 1): no stored cycle -> "no_forecast_yet", UNAVAILABLE, nothing copied."""
    # Rule (contract PR-5): the first case, no rows.
    option = forecast(WOODLANDS, [])

    assert option.reason == "no_forecast_yet"
    assert option.usable is False
    assert option.estimate_basis == "forecast"
    assert option.confidence_level == "UNAVAILABLE"
    assert (option.method, option.model_version_id, option.forecast) == (None, None, None)
    assert (option.congestion_level, option.predicted_wait_minutes) == (None, None)
    assert option.offset_minutes is None
    assert option.wait_unavailable_reason is None


def test_p8f05_an_age_equal_to_the_limit_is_usable_and_one_second_more_is_stale() -> None:
    """P8F-05 (PR-5 case 2): age == max_age_seconds usable, age == limit + 1 "forecast_stale"."""
    made_at = P8_NOW - timedelta(seconds=900)

    # Rule (contract PR-5): int(age seconds) > max_age_seconds -> "forecast_stale".
    at_limit = forecast(WOODLANDS, cycle(generated_at=made_at), max_age_seconds=900)
    stale = forecast(WOODLANDS, cycle(generated_at=made_at), max_age_seconds=899)
    stale_by_time = forecast(
        WOODLANDS, cycle(generated_at=made_at - timedelta(seconds=1)), max_age_seconds=900
    )

    assert at_limit.reason is None
    assert stale.reason == "forecast_stale"
    assert stale_by_time.reason == "forecast_stale"
    assert stale.confidence_level == "UNAVAILABLE"
    assert (stale.method, stale.forecast, stale.offset_minutes) == (None, None, None)


def test_p8f05_the_window_runs_from_anchor_minus_300_s_to_anchor_plus_120_min_plus_900_s() -> None:
    """P8F-05 (PR-5 case 3, F8-9): 301 s before the anchor and 901 s after +120 min are outside."""
    rows = cycle()
    late_edge = P8_ANCHOR + timedelta(minutes=120, seconds=900)

    # Rule (contract PR-5): departure outside [anchor - 300 s, anchor + 120 min + 900 s].
    before = forecast(WOODLANDS, rows, departure=P8_ANCHOR - timedelta(seconds=301))
    first_in = forecast(WOODLANDS, rows, departure=P8_ANCHOR - timedelta(seconds=300))
    last_in = forecast(WOODLANDS, rows, departure=late_edge)
    after = forecast(WOODLANDS, rows, departure=late_edge + timedelta(seconds=1))

    assert before.reason == "outside_forecast_window"
    assert first_in.reason is None
    assert last_in.reason is None
    assert after.reason == "outside_forecast_window"
    assert (after.method, after.forecast, after.offset_minutes) == (None, None, None)
    assert after.confidence_level == "UNAVAILABLE"
    # The last row in the window is the +120 row, 15 minutes before the departure.
    assert last_in.forecast is not None and last_in.forecast.horizon_minutes == 120
    assert last_in.offset_minutes == 15.0


def test_p8f05_without_a_horizon0_row_the_anchor_is_the_smallest_target_minus_horizon() -> None:
    """P8F-05 (PR-5 case 3): rows +30 and +60 only: the anchor is still P8_ANCHOR."""
    rows = [frow(201, 30), frow(202, 60)]

    # Rule (contract PR-5): anchor = the smallest target_time - horizon without a horizon-0 row.
    outside = forecast(WOODLANDS, rows, departure=P8_ANCHOR - timedelta(seconds=301))
    inside = forecast(WOODLANDS, rows, departure=P8_ANCHOR - timedelta(seconds=300))

    assert outside.reason == "outside_forecast_window"
    assert inside.reason is None
    assert inside.forecast is not None and inside.forecast.id == 201


def test_p8f05_the_nearest_row_is_used_and_a_tie_goes_to_the_smaller_horizon() -> None:
    """P8F-05 (PR-5 case 4): smallest distance, then the smaller horizon, then the smaller id."""
    rows = [
        frow(100, 0, level="LOW"),
        frow(101, 30, level="HIGH"),
        frow(102, 60, level="SEVERE"),
        frow(103, 120, level="MODERATE"),
    ]

    # Rule (contract PR-5): the row nearest the departure (the Phase 7 _nearest_row rule).
    at_1220 = forecast(WOODLANDS, rows, departure=P8_ANCHOR + timedelta(minutes=20))
    at_1215 = forecast(WOODLANDS, rows, departure=P8_ANCHOR + timedelta(minutes=15))

    assert at_1220.forecast is not None and at_1220.forecast.id == 101
    assert at_1220.congestion_level == "HIGH"
    assert at_1220.offset_minutes == -10.0
    # 12:15 is 15 minutes from both the +0 and the +30 row: the smaller horizon wins.
    assert at_1215.forecast is not None and at_1215.forecast.id == 100
    assert at_1215.congestion_level == "LOW"
    assert at_1215.offset_minutes == 15.0


def test_p8f05_two_rows_of_one_horizon_keep_the_smaller_id() -> None:
    """P8F-05 (PR-5 case 4): the rows are reduced to one per horizon, the smallest id."""
    rows = [frow(100, 0), frow(112, 30, level="SEVERE"), frow(111, 30, level="LOW")]

    # Rule (contract PR-5): one row per horizon, the smallest id of each.
    option = forecast(WOODLANDS, rows, departure=P8_ANCHOR + timedelta(minutes=30))

    assert option.forecast is not None and option.forecast.id == 111
    assert option.congestion_level == "LOW"


def test_p8f05_a_littles_law_row_is_unusable_and_none_of_its_values_is_kept() -> None:
    """P8F-05 (PR-5 case 4, PL-10): reason "littles_law_row"; method, version, row, offset None."""
    rows = [frow(100, 0), frow(101, 30, method="littles_law", wait="20.0")]

    # Rule (contract PR-5): no value of a Little's Law row reaches an element or an answer.
    option = forecast(WOODLANDS, rows, departure=P8_ANCHOR + timedelta(minutes=30))

    assert option.reason == "littles_law_row"
    assert option.method is None
    assert option.model_version_id is None
    assert option.forecast is None
    assert option.offset_minutes is None
    assert option.predicted_wait_minutes is None
    assert option.confidence_level == "UNAVAILABLE"


def test_p8f05_a_row_without_a_level_keeps_its_method_and_version() -> None:
    """P8F-05 (PR-5 case 4): NULL level -> "no_usable_forecast" keeping method, version, row."""
    rows = [frow(100, 0), frow(101, 30, level=None, confidence="UNAVAILABLE")]

    # Rule (contract PR-5): an unusable option keeps the nearest row's method and version.
    option = forecast(WOODLANDS, rows, departure=P8_ANCHOR + timedelta(minutes=32))

    assert option.reason == "no_usable_forecast"
    assert option.method == "random_forest"
    assert option.model_version_id == MADEUP_RF_ID
    assert option.forecast is not None and option.forecast.id == 101
    assert option.offset_minutes == 2.0
    assert option.congestion_level is None
    assert option.predicted_wait_minutes is None
    assert option.confidence_level == "UNAVAILABLE"
    assert option.wait_unavailable_reason is None


def test_p8f05_a_usable_option_copies_the_row_and_its_offset() -> None:
    """P8F-05 (PR-5): level, method, version, confidence, wait, the row and the offset."""
    rows = [frow(100, 0), frow(101, 30, level="HIGH", wait="25.0", confidence="HIGH")]
    singapore = timezone(timedelta(hours=8))
    departure = (P8_ANCHOR + timedelta(minutes=32, seconds=30)).astimezone(singapore)

    # Rule (contract PR-5): a usable forecast option copies from the row used.
    option = forecast(WOODLANDS, rows, departure=departure, requested=False)

    assert option.usable is True
    assert option.reason is None
    assert option.estimate_basis == "forecast"
    assert option.congestion_level == "HIGH"
    assert option.method == "random_forest"
    assert option.model_version_id == MADEUP_RF_ID
    assert option.confidence_level == "HIGH"
    assert option.predicted_wait_minutes == Decimal("25.0")
    assert option.wait_unavailable_reason is None
    assert option.forecast == rows[1]
    assert option.offset_minutes == 2.5
    assert option.is_requested_time is False
    assert option.departure_at == P8_ANCHOR + timedelta(minutes=32, seconds=30)
    assert option.departure_at.tzinfo == UTC
    assert (option.day_type, option.hour_of_day, option.cell) == (None, None, None)


def test_p8f05_a_camera_option_without_a_wait_says_not_enough_measured_data() -> None:
    """P8F-05 (PR-10): a usable camera option without a wait -> "not_enough_measured_data"."""
    # Rule (contract PR-10): the reason of a missing wait at a camera checkpoint.
    option = forecast(WOODLANDS, cycle())

    assert option.predicted_wait_minutes is None
    assert option.wait_unavailable_reason == "not_enough_measured_data"


def test_p8f05_naive_times_and_a_bool_limit_are_refused() -> None:
    """P8F-05 (CV8-1): a naive departure, now or row time, and a bool limit are a ValueError."""
    naive = datetime(2026, 11, 20, 12, 30)
    naive_row = dataclasses.replace(frow(100, 0), generated_at=naive)

    # Rule (contract CV8-1): a naive datetime is a ValueError.
    with pytest.raises(ValueError):
        forecast(WOODLANDS, cycle(), departure=naive)
    with pytest.raises(ValueError):
        forecast(WOODLANDS, cycle(), now=naive)
    with pytest.raises(ValueError):
        forecast(WOODLANDS, [naive_row])
    with pytest.raises(ValueError):
        forecast(WOODLANDS, cycle(), max_age_seconds=True)


# ---------------------------------------------------------------------
# P8F-06: paired checkpoints, waits and confidence caps
# ---------------------------------------------------------------------
@pytest.mark.parametrize("row_confidence", ["MEDIUM", "HIGH"])
def test_p8f06_a_paired_forecast_row_gives_no_wait_and_at_most_low(row_confidence: str) -> None:
    """P8F-06 (PR-10, PR-11): JB_CIQ with a wait and MEDIUM or HIGH -> no wait, LOW."""
    rows = [
        frow(100, 0, method="paired_estimate", wait="30.0", confidence=row_confidence),
        frow(101, 30, method="paired_estimate", wait="25.0", confidence=row_confidence),
    ]

    # Rule (contract PR-11): lowest_confidence(row.confidence_level, "LOW") for no cameras.
    option = forecast(JB_CIQ, rows)

    assert option.usable is True
    assert option.confidence_level == "LOW"
    assert option.predicted_wait_minutes is None
    assert option.wait_unavailable_reason == "paired_estimate"
    assert option.method == "paired_estimate"
    assert option.is_paired_estimate is True


def test_p8f06_a_camera_row_keeps_medium_and_unavailable_stays_unavailable() -> None:
    """P8F-06 (PR-11): a camera option copies MEDIUM; an UNAVAILABLE row stays UNAVAILABLE."""
    # Rule (contract PR-11): a camera forecast option copies the row's level.
    camera = forecast(WOODLANDS, cycle(confidence="MEDIUM"))
    camera_unavailable = forecast(WOODLANDS, cycle(confidence="UNAVAILABLE"))
    paired_unavailable = forecast(
        SECOND_LINK, cycle(method="paired_estimate", confidence="UNAVAILABLE")
    )

    assert camera.confidence_level == "MEDIUM"
    assert camera.is_paired_estimate is False
    assert camera_unavailable.confidence_level == "UNAVAILABLE"
    assert paired_unavailable.confidence_level == "UNAVAILABLE"
    assert paired_unavailable.usable is True


def test_p8f06_lowest_confidence_returns_the_worst_level() -> None:
    """P8F-06 (PR-11): UNAVAILABLE is the worst, HIGH the best; an unknown word is refused."""
    # Rule (contract PR-11): the WORST of the arguments in CONFIDENCE_ORDER.
    assert planner_rules.lowest_confidence("HIGH", "LOW") == "LOW"
    assert planner_rules.lowest_confidence("MEDIUM", "LOW") == "LOW"
    assert planner_rules.lowest_confidence("LOW", "MEDIUM") == "LOW"
    assert planner_rules.lowest_confidence("UNAVAILABLE", "LOW") == "UNAVAILABLE"
    assert planner_rules.lowest_confidence("HIGH", "MEDIUM", "HIGH") == "MEDIUM"
    assert planner_rules.lowest_confidence("MEDIUM") == "MEDIUM"
    with pytest.raises(ValueError):
        planner_rules.lowest_confidence("VERY_HIGH", "LOW")


# ---------------------------------------------------------------------
# P8F-07 to P8F-09: pattern options
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("database_mode", "source", "expected"),
    [
        ("real", "real", None),
        ("real", "synthetic", "synthetic_version_outside_demo"),
        ("test", "real", None),
        ("test", "synthetic", "synthetic_version_outside_demo"),
        ("demo", "synthetic", None),
        ("demo", "real", "real_version_in_demo"),
    ],
)
def test_p8f07_the_version_rule_for_every_mode_and_source(
    database_mode: str, source: str, expected: str | None
) -> None:
    """P8F-07 (PR-7): real -> real, test -> real, demo -> synthetic (the Phase 7 rule)."""
    version = PatternVersion(id=MADEUP_HA_ID, training_data_source=source)

    # Rule (contract PR-7): a version of the wrong data source is unusable, with its reason.
    reason = planner_rules.pattern_version_reason(version, database_mode=database_mode)

    assert reason == expected


@pytest.mark.parametrize("database_mode", ["real", "test", "demo"])
def test_p8f07_no_version_gives_no_active_pattern_version(database_mode: str) -> None:
    """P8F-07 (PR-7): version None -> "no_active_pattern_version" in every mode."""
    # Rule (contract PR-7): version is None -> "no_active_pattern_version".
    reason = planner_rules.pattern_version_reason(None, database_mode=database_mode)

    assert reason == "no_active_pattern_version"


@pytest.mark.parametrize(
    "version_reason",
    ["no_active_pattern_version", "synthetic_version_outside_demo", "real_version_in_demo"],
)
def test_p8f08_a_version_reason_comes_first_and_hides_the_version_id(version_reason: str) -> None:
    """P8F-08 (PR-8 case 1): the version reason wins over every later case; no id shown."""
    version = None if version_reason == "no_active_pattern_version" else SYNTHETIC_VERSION

    # Rule (contract PR-8): case 1, the version reason; model_version_id None.
    lonely = pattern(
        LONELY, None, version=version, version_reason=version_reason, flags=(None, None)
    )
    camera = pattern(WOODLANDS, cell(), version=version, version_reason=version_reason)

    for option in (lonely, camera):
        assert option.reason == version_reason
        assert option.model_version_id is None
        assert option.method is None
        assert option.confidence_level == "UNAVAILABLE"
        assert option.estimate_basis == "historical_pattern"
        assert option.cell is None
        assert option.congestion_level is None
        assert option.predicted_wait_minutes is None


def test_p8f08_no_camera_checkpoint_comes_before_a_missing_calendar() -> None:
    """P8F-08 (PR-8 case 2): no camera location -> "no_paired_checkpoint", with the version id."""
    # Rule (contract PR-8): case 2 before case 3.
    option = pattern(LONELY, cell(), flags=(None, None))

    assert option.reason == "no_paired_checkpoint"
    assert option.model_version_id == MADEUP_HA_ID
    assert option.method is None
    assert option.confidence_level == "UNAVAILABLE"
    assert option.cell is None


@pytest.mark.parametrize("flags", [(None, False), (False, None), (None, None)])
def test_p8f08_a_holiday_year_that_is_not_loaded_comes_before_a_missing_cell(
    flags: tuple[bool | None, bool | None],
) -> None:
    """P8F-08 (PR-8 case 3): either flag None -> "holiday_calendar_not_loaded", even with a cell."""
    # Rule (contract PR-8): case 3, the day type cannot be computed.
    option = pattern(WOODLANDS, cell(), flags=flags)

    assert option.reason == "holiday_calendar_not_loaded"
    assert option.model_version_id == MADEUP_HA_ID
    assert option.method is None
    assert option.confidence_level == "UNAVAILABLE"
    assert option.cell is None
    assert option.day_type is None
    assert option.hour_of_day == 15


def test_p8f08_a_missing_cell_gives_no_pattern_cell_with_day_type_and_hour() -> None:
    """P8F-08 (PR-8 case 4): cell None -> "no_pattern_cell"; day type and hour still filled."""
    # Rule (contract PR-8): case 4; day_type and hour_of_day filled when they can be computed.
    option = pattern(WOODLANDS, None)

    assert option.reason == "no_pattern_cell"
    assert option.model_version_id == MADEUP_HA_ID
    assert option.method is None
    assert option.confidence_level == "UNAVAILABLE"
    assert option.day_type == "WORKING_DAY"
    assert option.hour_of_day == 15
    assert option.forecast is None


def test_p8f08_the_cell_key_uses_the_pair_for_a_checkpoint_without_cameras() -> None:
    """P8F-08 (PR-8): (location, direction, day type, Singapore hour); JB_CIQ uses WOODLANDS."""

    def key(checkpoint: Checkpoint, departure: datetime, flags: tuple[Any, Any] = (False, False)):
        return planner_rules.pattern_cell_key(
            checkpoint,
            direction="SG_TO_MY",
            departure_at=departure,
            sg_public_holiday=flags[0],
            my_public_holiday=flags[1],
        )

    # Saturday 21 November 2026, 00:30 Singapore time (still Friday in UTC).
    saturday_morning = datetime(2026, 11, 20, 16, 30, tzinfo=UTC)

    # Rule (contract PR-8): the cell's location is the camera checkpoint, else its pair.
    assert key(WOODLANDS, P8_LATER) == (1, "SG_TO_MY", "WORKING_DAY", 15)
    assert key(JB_CIQ, P8_LATER) == (1, "SG_TO_MY", "WORKING_DAY", 15)
    assert key(SECOND_LINK, P8_LATER) == (2, "SG_TO_MY", "WORKING_DAY", 15)
    assert key(WOODLANDS, P8_LATER, (True, False)) == (1, "SG_TO_MY", "PUBLIC_HOLIDAY", 15)
    assert key(WOODLANDS, P8_LATER, (False, True)) == (1, "SG_TO_MY", "PUBLIC_HOLIDAY", 15)
    assert key(WOODLANDS, saturday_morning) == (1, "SG_TO_MY", "SATURDAY", 0)
    assert key(LONELY, P8_LATER) is None
    assert key(WOODLANDS, P8_LATER, (None, False)) is None
    with pytest.raises(ValueError):
        planner_rules.pattern_cell_key(
            WOODLANDS,
            direction="EAST",
            departure_at=P8_LATER,
            sg_public_holiday=False,
            my_public_holiday=False,
        )


def test_p8f09_a_normal_real_cell_is_low_historical_average_with_the_cell_copied() -> None:
    """P8F-09 (PR-8, PR-9): a real version -> LOW, method historical_average, the cell used."""
    the_cell = cell()

    # Rule (contract PR-9): a usable pattern option from a real version is LOW.
    option = pattern(WOODLANDS, the_cell)

    assert option.usable is True
    assert option.estimate_basis == "historical_pattern"
    assert option.method == "historical_average"
    assert option.model_version_id == MADEUP_HA_ID
    assert option.confidence_level == "LOW"
    assert option.congestion_level == "MODERATE"
    assert option.cell == the_cell
    assert option.day_type == "WORKING_DAY"
    assert option.hour_of_day == 15
    assert option.predicted_wait_minutes is None
    assert option.wait_unavailable_reason == "not_enough_measured_data"
    assert (option.forecast, option.offset_minutes) == (None, None)


def test_p8f09_a_cell_with_a_median_gives_a_wait_and_a_fallback_cell_is_usable() -> None:
    """P8F-09 (PR-8): the median wait of a camera cell is the wait; is_fallback is kept."""
    fallback = cell(is_fallback=True, median="30.0", wait_samples=8, wait_is_fallback=True)

    # Rule (contract PR-8): a fallback cell is usable like any other cell.
    option = pattern(WOODLANDS, fallback)

    assert option.usable is True
    assert option.predicted_wait_minutes == Decimal("30.0")
    assert option.wait_unavailable_reason is None
    assert option.cell is not None and option.cell.is_fallback is True
    assert option.confidence_level == "LOW"


def test_p8f09_a_paired_pattern_has_method_paired_estimate_and_no_wait() -> None:
    """P8F-09 (PR-8, PR-10): JB_CIQ from the WOODLANDS cell: paired_estimate, wait None, LOW."""
    the_cell = cell(median="30.0", wait_samples=8)

    # Rule (contract PR-8): method "paired_estimate" and no wait for a checkpoint without cameras.
    option = pattern(JB_CIQ, the_cell)

    assert option.usable is True
    assert option.method == "paired_estimate"
    assert option.predicted_wait_minutes is None
    assert option.wait_unavailable_reason == "paired_estimate"
    assert option.confidence_level == "LOW"
    assert option.model_version_id == MADEUP_HA_ID
    assert option.cell == the_cell


def test_p8f09_a_synthetic_version_in_demonstration_mode_is_unavailable_but_usable() -> None:
    """P8F-09 (PR-9): a synthetic version (demo mode only) gives UNAVAILABLE confidence."""
    reason = planner_rules.pattern_version_reason(SYNTHETIC_VERSION, database_mode="demo")

    # Rule (contract PR-9): synthetic -> "UNAVAILABLE", never above LOW.
    option = pattern(WOODLANDS, cell(), version=SYNTHETIC_VERSION, version_reason=reason)

    assert reason is None
    assert option.usable is True
    assert option.confidence_level == "UNAVAILABLE"
    assert option.method == "historical_average"


# ---------------------------------------------------------------------
# P8F-10: ranking and the tie rule
# ---------------------------------------------------------------------
def test_p8f10_a_clear_winner_by_congestion_level() -> None:
    """P8F-10 (PR-12, roadmap "clear winner"): TUAS LOW beats WOODLANDS HIGH, no waits."""
    options = [usable(WOODLANDS, level="HIGH"), usable(TUAS, level="LOW")]

    # Rule (contract PR-12): ranked by congestion level when a wait is missing.
    ranking = planner_rules.rank_options(options, preferred_location_id=None)

    assert [option.checkpoint.code for option in ranking.usable] == ["TUAS", "WOODLANDS"]
    assert ranking.ranked_by == "congestion_level"
    assert ranking.is_tie is False
    assert ranking.unusable == ()


def test_p8f10_by_waiting_time_when_every_usable_option_has_a_wait() -> None:
    """P8F-10 (PR-12): all waits -> the wait decides first, then the level."""
    by_wait = [usable(WOODLANDS, level="LOW", wait="25.0"), usable(TUAS, level="HIGH", wait="12.5")]
    equal_wait = [
        usable(WOODLANDS, level="HIGH", wait="12.5"),
        usable(TUAS, level="LOW", wait="12.5"),
    ]

    # Rule (contract PR-12): primary key (wait, level index) for "waiting_time".
    first = planner_rules.rank_options(by_wait, preferred_location_id=None)
    second = planner_rules.rank_options(equal_wait, preferred_location_id=None)

    assert first.ranked_by == "waiting_time"
    assert [option.checkpoint.code for option in first.usable] == ["TUAS", "WOODLANDS"]
    assert first.is_tie is False
    assert second.ranked_by == "waiting_time"
    assert [option.checkpoint.code for option in second.usable] == ["TUAS", "WOODLANDS"]
    assert second.is_tie is False


def test_p8f10_one_missing_wait_ranks_every_option_by_level() -> None:
    """P8F-10 (PR-12, roadmap exit 4): one option without a wait -> compared by level."""
    options = [usable(WOODLANDS, level="LOW"), usable(TUAS, level="MODERATE", wait="5.0")]

    # Rule (contract PR-12): "waiting_time" only when EVERY usable option has a wait.
    ranking = planner_rules.rank_options(options, preferred_location_id=None)

    assert ranking.ranked_by == "congestion_level"
    assert [option.checkpoint.code for option in ranking.usable] == ["WOODLANDS", "TUAS"]


def test_p8f10_the_tie_rule_earlier_departure_then_preferred_then_smaller_id() -> None:
    """P8F-10 (PR-12, roadmap "tie"): equal level: earlier time, preferred, smaller id; is_tie."""
    later = D_SOON + timedelta(hours=1)
    by_time = [
        usable(WOODLANDS, departure=later, requested=False),
        usable(TUAS, departure=D_SOON),
    ]
    same_time = [usable(TUAS), usable(WOODLANDS)]

    # Rule (contract PR-12): the earlier departure_at, then the preferred, then the smaller id.
    earlier = planner_rules.rank_options(by_time, preferred_location_id=1)
    preferred = planner_rules.rank_options(same_time, preferred_location_id=2)
    fixed_order = planner_rules.rank_options(same_time, preferred_location_id=None)

    assert [(o.checkpoint.code, o.departure_at) for o in earlier.usable] == [
        ("TUAS", D_SOON),
        ("WOODLANDS", later),
    ]
    assert [option.checkpoint.code for option in preferred.usable] == ["TUAS", "WOODLANDS"]
    assert [option.checkpoint.code for option in fixed_order.usable] == ["WOODLANDS", "TUAS"]
    assert earlier.is_tie is True
    assert preferred.is_tie is True
    assert fixed_order.is_tie is True


def test_p8f10_confidence_never_changes_the_order() -> None:
    """P8F-10 (PR-12): a better confidence does not win over the smaller location id."""
    options = [usable(TUAS, confidence="HIGH"), usable(WOODLANDS, confidence="LOW")]

    # Rule (contract PR-12): confidence never changes the order.
    ranking = planner_rules.rank_options(options, preferred_location_id=None)

    assert [option.checkpoint.code for option in ranking.usable] == ["WOODLANDS", "TUAS"]


def test_p8f10_unusable_options_keep_the_candidate_order_and_are_not_ranked() -> None:
    """P8F-10 (PR-12, PR-14): unusable by (location_id, departure); none usable -> no ranked_by."""
    later = D_SOON + timedelta(hours=1)
    options = [
        unusable(TUAS, departure=later),
        unusable(WOODLANDS, departure=later),
        unusable(TUAS, departure=D_SOON),
        unusable(WOODLANDS, departure=D_SOON),
    ]

    # Rule (contract PR-14): the unusable options in candidate order.
    ranking = planner_rules.rank_options(options, preferred_location_id=2)

    assert [(o.checkpoint.code, o.departure_at) for o in ranking.unusable] == [
        ("WOODLANDS", D_SOON),
        ("WOODLANDS", later),
        ("TUAS", D_SOON),
        ("TUAS", later),
    ]
    assert ranking.usable == ()
    assert ranking.ranked_by is None
    assert ranking.is_tie is False


def test_p8f10_a_single_usable_option_is_never_a_tie() -> None:
    """P8F-10 (PR-12): is_tie needs at least two usable options."""
    # Rule (contract PR-12): is_tie is True only with two or more usable options.
    ranking = planner_rules.rank_options(
        [usable(WOODLANDS), unusable(TUAS)], preferred_location_id=None
    )

    assert ranking.is_tie is False
    assert len(ranking.usable) == 1


# ---------------------------------------------------------------------
# P8F-11: the checkpoint waiting-time saving
# ---------------------------------------------------------------------
def test_p8f11_the_saving_reasons_in_the_order_of_pr13() -> None:
    """P8F-11 (PR-13 cases 1 to 5): none, paired recommended, one option, paired other, by level."""
    cases = {
        "none": [unusable(WOODLANDS)],
        "paired_recommended": [usable(JB_CIQ, level="LOW"), usable(SECOND_LINK, level="HIGH")],
        "one_option": [usable(WOODLANDS, wait="10.0"), unusable(TUAS)],
        "paired_other": [usable(WOODLANDS, level="LOW", wait="10.0"), usable(SECOND_LINK)],
        "by_level": [usable(WOODLANDS, level="LOW", wait="10.0"), usable(TUAS, level="HIGH")],
    }

    # Rule (contract PR-13): the first case that applies.
    results = {name: chain(options)[1] for name, options in cases.items()}

    assert results["none"] == planner_rules.Saving(None, None, None)
    assert results["paired_recommended"].unavailable_reason == "paired_estimate"
    assert results["one_option"].unavailable_reason == "no_other_option"
    assert results["paired_other"].unavailable_reason == "paired_estimate"
    assert results["by_level"].unavailable_reason == "not_enough_measured_data"
    for name in ("paired_recommended", "one_option", "paired_other", "by_level"):
        assert results[name].minutes is None
        assert results[name].reference is None


def test_p8f11_the_saving_is_exact_decimal_arithmetic_against_the_second_option() -> None:
    """P8F-11 (PR-13 case 6): Decimal("25.0") - Decimal("12.5") -> Decimal("12.5"), exactly."""
    woodlands = usable(WOODLANDS, wait="25.0")
    tuas = usable(TUAS, wait="12.5")

    # Rule (contract PR-13): minutes = reference.wait - recommended.wait, Decimal, >= 0.
    _ranking, saving, _elements = chain([woodlands, tuas])

    assert saving.minutes == Decimal("12.5")
    assert isinstance(saving.minutes, Decimal)
    assert str(saving.minutes) == "12.5"
    assert saving.reference is woodlands
    assert saving.unavailable_reason is None


def test_p8f11_the_reference_is_the_preferred_checkpoint_at_the_requested_time() -> None:
    """P8F-11 (PR-13 case 6): preferred at the requested time, else the second-ranked option."""
    woodlands_now = usable(WOODLANDS, wait="30.0")
    tuas_now = usable(TUAS, wait="10.0")
    tuas_later = usable(TUAS, departure=D_SOON + timedelta(hours=1), wait="20.0", requested=False)
    options = [woodlands_now, tuas_now, tuas_later]

    # Rule (contract PR-13): the preferred checkpoint's requested-time option is the reference.
    _r1, preferred, _e1 = chain(options, preferred=1)
    _r2, second, _e2 = chain(options, preferred=None)
    _r3, recommended_preferred, _e3 = chain(options, preferred=2)

    assert preferred.reference is woodlands_now
    assert preferred.minutes == Decimal("20.0")
    assert second.reference is tuas_later
    assert second.minutes == Decimal("10.0")
    # The preferred option is the recommended one: the second-ranked option is the reference.
    assert recommended_preferred.reference is tuas_later
    assert recommended_preferred.minutes == Decimal("10.0")


# ---------------------------------------------------------------------
# P8F-12: element order, flags and the summaries read back from elements
# ---------------------------------------------------------------------
def test_p8f12_the_element_order_and_flags() -> None:
    """P8F-12 (PR-14): usable in rank order (rank 1, 2, ...), then unusable; one recommended."""
    later = D_SOON + timedelta(hours=1)
    options = [
        unusable(WOODLANDS, departure=later, reason="outside_forecast_window"),
        usable(WOODLANDS, wait="25.0"),
        unusable(TUAS, departure=later),
        usable(TUAS, wait="12.5"),
    ]

    # Rule (contract PR-14): the element order and the three flags.
    _ranking, _saving, elements = chain(options)

    assert [(e["location_code"], e["rank"], e["reason"]) for e in elements] == [
        ("TUAS", 1, None),
        ("WOODLANDS", 2, None),
        ("WOODLANDS", None, "outside_forecast_window"),
        ("TUAS", None, "no_forecast_yet"),
    ]
    assert [e["is_recommended"] for e in elements] == [True, False, False, False]
    assert [e["is_saving_reference"] for e in elements] == [False, True, False, False]
    assert [e["confidence_level"] for e in elements[2:]] == ["UNAVAILABLE", "UNAVAILABLE"]


def test_p8f12_with_no_usable_option_no_element_is_recommended() -> None:
    """P8F-12 (PR-14): the "no estimate" elements all have is_recommended false and rank null."""
    # Rule (contract PR-14): no usable option -> every element is_recommended false.
    _ranking, _saving, elements = chain([unusable(TUAS), unusable(WOODLANDS)])

    assert [e["location_code"] for e in elements] == ["WOODLANDS", "TUAS"]
    assert all(e["is_recommended"] is False for e in elements)
    assert all(e["rank"] is None for e in elements)
    assert all(e["is_saving_reference"] is False for e in elements)


EIGHT_OPTION_SETS: dict[str, list[Option]] = {
    "clear_winner": [usable(WOODLANDS, level="HIGH"), usable(TUAS, level="LOW")],
    "by_wait_with_saving": [usable(WOODLANDS, wait="25.0"), usable(TUAS, wait="12.5")],
    "tie": [usable(TUAS), usable(WOODLANDS), unusable(WOODLANDS, departure=P8_LATER)],
    "one_missing_wait": [usable(WOODLANDS, level="LOW"), usable(TUAS, wait="5.0")],
    "camera_and_paired": [usable(WOODLANDS, level="LOW", wait="10.0"), usable(SECOND_LINK)],
    "one_paired": [usable(SECOND_LINK), unusable(JB_CIQ)],
    "none_usable": [unusable(WOODLANDS), unusable(TUAS, reason="forecast_stale")],
    "one_camera": [usable(TUAS, wait="8.0"), unusable(WOODLANDS)],
}


@pytest.mark.parametrize("name", sorted(EIGHT_OPTION_SETS))
def test_p8f12_the_summaries_from_elements_equal_the_ranking_and_saving(name: str) -> None:
    """P8F-12 (PR-16, PR-17): ranking_summary and saving_unavailable_reason repeat the rules.

    The elements are also read in reverse order, as a reader of stored rows might.
    """
    ranking, saving, elements = chain(EIGHT_OPTION_SETS[name])

    # Rule (contract PR-16, PR-17): the same answers from the stored elements alone.
    summary = planner_rules.ranking_summary(elements)
    reason = planner_rules.saving_unavailable_reason(elements, saving_minutes=saving.minutes)

    assert summary == (ranking.ranked_by, ranking.is_tie)
    assert reason == saving.unavailable_reason
    assert planner_rules.ranking_summary(list(reversed(elements))) == summary
    assert (
        planner_rules.saving_unavailable_reason(
            list(reversed(elements)), saving_minutes=saving.minutes
        )
        == reason
    )


def test_p8f12_the_expected_summary_values_of_the_eight_sets() -> None:
    """P8F-12 (PR-16, PR-17): the values typed from the contract for each of the eight sets."""
    expected = {
        "clear_winner": (("congestion_level", False), "not_enough_measured_data"),
        "by_wait_with_saving": (("waiting_time", False), None),
        "tie": (("congestion_level", True), "not_enough_measured_data"),
        "one_missing_wait": (("congestion_level", False), "not_enough_measured_data"),
        "camera_and_paired": (("congestion_level", False), "paired_estimate"),
        "one_paired": (("congestion_level", False), "paired_estimate"),
        "none_usable": ((None, False), None),
        "one_camera": (("waiting_time", False), "no_other_option"),
    }

    # Rule (contract PR-13, PR-16, PR-17): one order of the saving reasons everywhere.
    found = {}
    for name, options in EIGHT_OPTION_SETS.items():
        _ranking, saving, elements = chain(options)
        found[name] = (
            planner_rules.ranking_summary(elements),
            planner_rules.saving_unavailable_reason(elements, saving_minutes=saving.minutes),
        )

    assert found == expected
    # (i) WOODLANDS with a wait and SECOND_LINK paired: WOODLANDS is recommended.
    _r, _s, elements = chain(EIGHT_OPTION_SETS["camera_and_paired"])
    assert elements[0]["location_code"] == "WOODLANDS"


def test_p8f12_a_given_saving_means_no_saving_reason() -> None:
    """P8F-12 (PR-17): None when saving_minutes is given, as a float read back from the column."""
    _ranking, _saving, elements = chain(EIGHT_OPTION_SETS["by_wait_with_saving"])

    # Rule (contract PR-17): None when saving_minutes is not None.
    reason = planner_rules.saving_unavailable_reason(elements, saving_minutes=12.5)

    assert reason is None


# ---------------------------------------------------------------------
# P8F-13: plain JSON
# ---------------------------------------------------------------------
def test_p8f13_every_element_is_plain_json_with_the_32_keys() -> None:
    """P8F-13 (PR-15, PR-18, CV8-5): str, int, finite float, bool, None only; json.dumps works."""
    rows = [frow(100, 0), frow(101, 30, level="LOW", wait="12.5")]
    options = [
        forecast(WOODLANDS, rows),
        forecast(JB_CIQ, [frow(110, 0, method="paired_estimate")]),
        pattern(TUAS, cell(location_id=2, median="30.0", wait_samples=8), requested=False),
        pattern(SECOND_LINK, None),
        forecast(TUAS, []),
    ]

    # Rule (contract PR-18): plain JSON values only; json.dumps(allow_nan=False) never fails.
    _ranking, _saving, elements = chain(options)

    assert len(elements) == 5
    for element in elements:
        assert tuple(element) == THIRTY_TWO_KEYS
        json.dumps(element, allow_nan=False)
        for value in element.values():
            assert value is None or type(value) in (str, int, float, bool)


def test_p8f13_the_values_of_a_forecast_and_a_pattern_element() -> None:
    """P8F-13 (PR-15): ISO UTC times, float waits and offsets, the row's id, the cell's counts."""
    rows = [frow(100, 0), frow(101, 30, level="LOW", wait="12.5")]
    forecast_option = forecast(WOODLANDS, rows)
    pattern_option = pattern(JB_CIQ, cell(median="30.0", wait_samples=8, is_fallback=True))

    # Rule (contract PR-15): the value of every key.
    first = planner_rules.option_element(
        forecast_option, rank=1, is_recommended=True, is_saving_reference=False
    )
    second = planner_rules.option_element(
        pattern_option, rank=2, is_recommended=False, is_saving_reference=True
    )

    assert first == {
        "location_code": "WOODLANDS", "departure_at": "2026-11-20T04:32:30+00:00",
        "is_recommended": True, "rank": 1, "reason": None, "estimate_basis": "forecast",
        "method": "random_forest", "model_version_id": MADEUP_RF_ID, "confidence_level": "MEDIUM",
        "congestion_level": "LOW", "predicted_wait_minutes": 12.5, "wait_unavailable_reason": None,
        "is_saving_reference": False, "is_paired_estimate": False, "source_location_id": None,
        "source_location_code": None, "prediction_result_id": 101,
        "generated_at": "2026-11-20T04:03:00+00:00", "target_time": "2026-11-20T04:30:00+00:00",
        "horizon_minutes": 30, "offset_minutes": 2.5, "day_type": None, "hour_of_day": None,
        "low_count": None, "moderate_count": None, "high_count": None, "severe_count": None,
        "sample_count": None, "distinct_dates": None, "is_fallback": None,
        "wait_sample_count": None, "wait_is_fallback": None,
    }  # fmt: skip
    assert second == {
        "location_code": "JB_CIQ", "departure_at": "2026-11-20T07:07:30+00:00",
        "is_recommended": False, "rank": 2, "reason": None, "estimate_basis": "historical_pattern",
        "method": "paired_estimate", "model_version_id": MADEUP_HA_ID, "confidence_level": "LOW",
        "congestion_level": "MODERATE", "predicted_wait_minutes": None,
        "wait_unavailable_reason": "paired_estimate", "is_saving_reference": True,
        "is_paired_estimate": True, "source_location_id": 1, "source_location_code": "WOODLANDS",
        "prediction_result_id": None, "generated_at": None, "target_time": None,
        "horizon_minutes": None, "offset_minutes": None, "day_type": "WORKING_DAY",
        "hour_of_day": 15, "low_count": 10, "moderate_count": 30, "high_count": 15,
        "severe_count": 5, "sample_count": 60, "distinct_dates": 12, "is_fallback": True,
        "wait_sample_count": 8, "wait_is_fallback": False,
    }  # fmt: skip


def test_p8f13_a_non_finite_wait_is_refused_and_never_stored_as_nan() -> None:
    """P8F-13 (PR-18): a NaN wait cannot become an element (json with NaN is not plain JSON)."""
    broken = dataclasses.replace(
        usable(WOODLANDS, wait="10.0"), predicted_wait_minutes=Decimal("NaN")
    )

    # Rule (contract PR-18): only finite floats reach an element.
    with pytest.raises(ValueError):
        planner_rules.option_element(broken, rank=1, is_recommended=True, is_saving_reference=False)


# ---------------------------------------------------------------------
# P8F-14 to P8F-16: the texts
# ---------------------------------------------------------------------
JOURNEY = planner_rules.JOURNEY_NOTE
FORECAST_30_BASIS = (
    "Basis: the stored forecast made at 12:03 for 12:30 Singapore time (30 minutes after its "
    f"latest data), from model {RF_LABEL}."
)
PATTERN_WORKING_15 = (
    "Basis: a pattern-based estimate from past working days between 15:00 and 16:00 (60 past "
    f"5-minute periods on 12 days), from model {HA_LABEL}. It does not react to today's "
    "traffic, weather or school holidays."
)


def explain(
    options: list[Option], *, label: str, is_demo: bool = False, preferred: int | None = None
) -> str:
    """The explanation of a made-up option set, built through the whole pure chain."""
    _ranking, saving, elements = chain(options, preferred=preferred)
    return planner_rules.explanation(
        elements, names=NAMES, model_label=label, saving_minutes=saving.minutes, is_demo=is_demo
    )


def case_1() -> tuple[str, str]:
    """(1) A camera forecast with a wait and a saving: TUAS 12.5 against WOODLANDS 25.0."""
    woodlands = forecast(WOODLANDS, [frow(100, 0), frow(101, 30, wait="25.0")])
    tuas = forecast(TUAS, [frow(110, 0), frow(111, 30, level="LOW", wait="12.5")])
    text = explain([woodlands, tuas], label=RF_LABEL)
    expected = " ".join(
        [
            "Recommended: cross at Tuas Checkpoint (TUAS), arriving at the checkpoint at 12:32 "
            "Singapore time on 2026-11-20.",
            "Expected congestion there: low.",
            FORECAST_30_BASIS,
            "Expected car waiting time at this checkpoint: 12.5 minutes.",
            "Compared with Woodlands Checkpoint (WOODLANDS) at 12:32, this saves about 12.5 "
            "minutes of checkpoint waiting time.",
            JOURNEY,
            "Confidence: MEDIUM.",
        ]
    )
    return text, expected


def case_2() -> tuple[str, str]:
    """(2) A forecast from a horizon-0 row: WOODLANDS at 12:07, nearest to the 12:00 row."""
    option = forecast(
        WOODLANDS, [frow(100, 0, level="HIGH"), frow(101, 30, level="LOW")], departure=P8_NOW
    )
    text = explain([option], label=RF_LABEL)
    expected = " ".join(
        [
            "Recommended: cross at Woodlands Checkpoint (WOODLANDS), arriving at the checkpoint "
            "at 12:07 Singapore time on 2026-11-20.",
            "Expected congestion there: high.",
            "Basis: the stored row for the latest 5-minute period, 12:00 Singapore time (made at "
            "12:03; at horizon 0 this is the class seen in that period when it was complete, not "
            f"a forecast of later traffic), from model {RF_LABEL}.",
            "No waiting time is given: not enough measured data yet.",
            "No other option had an estimate, so no time saving is given.",
            JOURNEY,
            "Confidence: MEDIUM.",
        ]
    )
    return text, expected


def case_3() -> tuple[str, str]:
    """(3) A pattern cell, not a fallback, with a wait (wait_is_fallback false)."""
    option = pattern(WOODLANDS, cell(median="30.0", wait_samples=8))
    text = explain([option], label=HA_LABEL)
    expected = " ".join(
        [
            "Recommended: cross at Woodlands Checkpoint (WOODLANDS), arriving at the checkpoint "
            "at 15:07 Singapore time on 2026-11-20.",
            "Expected congestion there: moderate.",
            PATTERN_WORKING_15,
            "Typical car waiting time at this checkpoint from 8 past reports: 30.0 minutes.",
            "No other option had an estimate, so no time saving is given.",
            JOURNEY,
            "Confidence: LOW.",
        ]
    )
    return text, expected


def case_4() -> tuple[str, str]:
    """(4) A fallback cell with wait_is_fallback true, Saturday 23:30 Singapore (hour 23)."""
    saturday_late = datetime(2026, 11, 21, 15, 30, tzinfo=UTC)
    fallback = cell(
        day_type="SATURDAY",
        hour=23,
        level="LOW",
        counts=(40, 10, 5, 5),
        distinct_dates=20,
        is_fallback=True,
        median="12.5",
        wait_samples=3,
        wait_is_fallback=True,
    )
    option = pattern(WOODLANDS, fallback, departure=saturday_late)
    text = explain([option], label=HA_LABEL)
    expected = " ".join(
        [
            "Recommended: cross at Woodlands Checkpoint (WOODLANDS), arriving at the checkpoint "
            "at 23:30 Singapore time on 2026-11-21.",
            "Expected congestion there: low.",
            "Basis: a pattern-based estimate from past days of every type between 23:00 and "
            f"24:00 (60 past 5-minute periods on 20 days), from model {HA_LABEL}. It does not "
            "react to today's traffic, weather or school holidays.",
            "Too few past Saturdays were stored for this hour, so every day type was used.",
            "Typical car waiting time at this checkpoint from 3 past reports: 12.5 minutes (all "
            "days at this hour).",
            "No other option had an estimate, so no time saving is given.",
            JOURNEY,
            "Confidence: LOW.",
        ]
    )
    return text, expected


def case_5() -> tuple[str, str]:
    """(5) Paired forecasts: JB_CIQ LOW recommended over SECOND_LINK HIGH, MY_TO_SG side."""
    jb = forecast(
        JB_CIQ,
        [
            frow(100, 0, method="paired_estimate"),
            frow(101, 30, level="LOW", method="paired_estimate"),
        ],
    )
    second = forecast(
        SECOND_LINK,
        [
            frow(110, 0, method="paired_estimate"),
            frow(111, 30, level="HIGH", method="paired_estimate"),
        ],
    )
    text = explain([jb, second], label=RF_LABEL)
    expected = " ".join(
        [
            "Recommended: cross at Bangunan Sultan Iskandar (Johor Bahru CIQ) (JB_CIQ), arriving "
            "at the checkpoint at 12:32 Singapore time on 2026-11-20.",
            "Expected congestion there: low.",
            FORECAST_30_BASIS,
            "Bangunan Sultan Iskandar (Johor Bahru CIQ) has no cameras: this is a paired estimate "
            "copied from Woodlands Checkpoint (WOODLANDS), with no waiting time.",
            "Bangunan Sultan Iskandar (Johor Bahru CIQ) is a paired estimate, so no time saving "
            "is given.",
            JOURNEY,
            "Confidence: LOW.",
        ]
    )
    return text, expected


def case_6() -> tuple[str, str]:
    """(6) One usable paired option: SECOND_LINK from the TUAS pattern cell (sentence 7a)."""
    option = pattern(SECOND_LINK, cell(location_id=2, median="30.0", wait_samples=8))
    text = explain([option], label=HA_LABEL)
    expected = " ".join(
        [
            "Recommended: cross at Kompleks Sultan Abu Bakar (Second Link CIQ) (SECOND_LINK), "
            "arriving at the checkpoint at 15:07 Singapore time on 2026-11-20.",
            "Expected congestion there: moderate.",
            PATTERN_WORKING_15,
            "Kompleks Sultan Abu Bakar (Second Link CIQ) has no cameras: this is a paired "
            "estimate copied from Tuas Checkpoint (TUAS), with no waiting time.",
            "Kompleks Sultan Abu Bakar (Second Link CIQ) is a paired estimate, so no time saving "
            "is given.",
            JOURNEY,
            "Confidence: LOW.",
        ]
    )
    return text, expected


def case_7() -> tuple[str, str]:
    """(7) WOODLANDS recommended, SECOND_LINK paired and usable (sentence 7c)."""
    woodlands = forecast(WOODLANDS, [frow(100, 0), frow(101, 30, level="LOW", wait="10.0")])
    second = forecast(
        SECOND_LINK,
        [
            frow(110, 0, method="paired_estimate"),
            frow(111, 30, level="HIGH", method="paired_estimate"),
        ],
    )
    text = explain([woodlands, second], label=RF_LABEL)
    expected = " ".join(
        [
            "Recommended: cross at Woodlands Checkpoint (WOODLANDS), arriving at the checkpoint "
            "at 12:32 Singapore time on 2026-11-20.",
            "Expected congestion there: low.",
            FORECAST_30_BASIS,
            "Expected car waiting time at this checkpoint: 10.0 minutes.",
            "Kompleks Sultan Abu Bakar (Second Link CIQ) is a paired estimate, so no time saving "
            "is given.",
            JOURNEY,
            "Confidence: MEDIUM.",
        ]
    )
    return text, expected


def case_8() -> tuple[str, str]:
    """(8) A tie with one unusable option, from a synthetic version in demonstration mode."""
    demo_label = "historical_average/madeup-p8-ha-demo"
    woodlands = pattern(WOODLANDS, cell(), version=SYNTHETIC_VERSION)
    tuas = pattern(TUAS, cell(location_id=2), version=SYNTHETIC_VERSION)
    missing = pattern(
        WOODLANDS,
        None,
        departure=P8_LATER + timedelta(hours=1),
        version=SYNTHETIC_VERSION,
        requested=False,
    )
    text = explain([tuas, missing, woodlands], label=demo_label, is_demo=True)
    expected = " ".join(
        [
            "Recommended: cross at Woodlands Checkpoint (WOODLANDS), arriving at the checkpoint "
            "at 15:07 Singapore time on 2026-11-20.",
            "Expected congestion there: moderate.",
            "Basis: a pattern-based estimate from past working days between 15:00 and 16:00 (60 "
            f"past 5-minute periods on 12 days), from model {demo_label}. It does not react to "
            "today's traffic, weather or school holidays.",
            "No waiting time is given: not enough measured data yet.",
            "The options were compared by congestion level only, so no time saving is given.",
            "Another option was equally good; the earlier departure, then your preferred "
            "checkpoint, then the fixed checkpoint order decided.",
            "1 of the 3 compared options had no estimate.",
            JOURNEY,
            "Confidence: UNAVAILABLE.",
            "Demonstration data - not real traffic.",
        ]
    )
    return text, expected


EXPLANATION_CASES = {
    "1_forecast_wait_and_saving": case_1,
    "2_horizon_zero_row": case_2,
    "3_pattern_with_wait": case_3,
    "4_fallback_cell": case_4,
    "5_paired_forecast": case_5,
    "6_one_usable_paired": case_6,
    "7_camera_and_paired": case_7,
    "8_tie_unusable_demo": case_8,
}


@pytest.mark.parametrize("name", sorted(EXPLANATION_CASES))
def test_p8f14_the_exact_explanation_of_eight_fixed_cases(name: str) -> None:
    """P8F-14 (PR-19): the sentences in order, joined by one space, typed from the contract."""
    # Rule (contract PR-19): the explanation is filled only from the elements, names and label.
    text, expected = EXPLANATION_CASES[name]()

    assert text == expected
    assert text.isascii()


def test_p8f14_the_explanation_refuses_elements_without_a_recommended_first_option() -> None:
    """P8F-14 (PR-19): elements[0] must be the recommended, usable option."""
    _ranking, _saving, elements = chain([unusable(WOODLANDS)])

    # Rule (contract PR-19): elements[0] is the recommended one.
    with pytest.raises(ValueError):
        planner_rules.explanation(
            elements, names=NAMES, model_label=RF_LABEL, saving_minutes=None, is_demo=False
        )


def test_p8f15_the_exact_no_estimate_text() -> None:
    """P8F-15 (PR-20): the fixed opening, "<code> at <HH:MM>: <reason text>" joined by "; "."""
    options = [
        forecast(WOODLANDS, []),
        pattern(TUAS, None, version=None, version_reason="no_active_pattern_version"),
        forecast(TUAS, cycle(generated_at=P8_NOW - timedelta(seconds=901))),
    ]
    _ranking, _saving, elements = chain(options)

    # Rule (contract PR-20): the text of a "no estimate" answer, shown and never stored.
    text = planner_rules.no_estimate_explanation(elements)

    assert text == (
        "No estimate is available for this request, so nothing was stored. WOODLANDS at 12:32: "
        "no forecast has been stored yet; TUAS at 12:32: the newest forecast is too old; TUAS at "
        "15:07: no historical pattern is active."
    )


@pytest.mark.parametrize("name", sorted(EXPLANATION_CASES))
def test_p8f16_the_journey_note_is_in_every_explanation(name: str) -> None:
    """P8F-16 (PR-21): no total journey time is estimated, and every explanation says so."""
    # Rule (contract PR-21): JOURNEY_NOTE is sentence 10 of every PR-19 text.
    text, _expected = EXPLANATION_CASES[name]()

    assert planner_rules.JOURNEY_NOTE in text
    assert text.index(planner_rules.JOURNEY_NOTE) < text.index("Confidence: ")
