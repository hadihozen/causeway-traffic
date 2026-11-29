"""Tests of the Phase 8 schema modules (contract 4.6, SCH-1, CV8-2). No database.

What is checked:
- P8F-40: every Literal equals its tuple, the MAX_LATER_HOURS copy, the PlanOption field
  order, the field lists of the response models, and (read with ast) that
  app/schemas/levels.py, planner.py and analytics.py import no app.ml module (CV8-2);
- P8F-41: PlanRequest refuses what the contract lists, and its defaults (4.6.2);
- P8F-42: level_rule_for, its three outcomes and their exact notes (SCH-1);
- P8F-43: the analytics constants and the seven GROUPING_NOTES texts (4.6.3, AN-14).

Every request body here is a MADE-UP test input.
"""

import ast
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from app.ml import planner_rules, read_levels
from app.models import vocab
from app.schemas import analytics as analytics_schema
from app.schemas import levels as levels_schema
from app.schemas import planner as planner_schema

# ---------------------------------------------------------------------
# P8F-40: Literals, copies, field lists, imports
# ---------------------------------------------------------------------
LITERAL_PAIRS: dict[str, tuple[Any, tuple[str, ...]]] = {
    "UnusableReason": (planner_schema.UnusableReason, planner_rules.UNUSABLE_REASONS),
    "DayTypeName": (planner_schema.DayTypeName, vocab.DAY_TYPES),
    "EstimateBasisName": (planner_schema.EstimateBasisName, vocab.ESTIMATE_BASES),
    "PlanMethod": (
        planner_schema.PlanMethod,
        tuple(method for method in vocab.PREDICTION_METHODS if method != "littles_law"),
    ),
    "OptionWaitUnavailableReason": (
        planner_schema.OptionWaitUnavailableReason,
        planner_rules.WAIT_UNAVAILABLE_REASONS,
    ),
    "SavingUnavailableReason": (
        planner_schema.SavingUnavailableReason,
        planner_rules.SAVING_UNAVAILABLE_REASONS,
    ),
    "RankedBy": (planner_schema.RankedBy, planner_rules.RANKED_BY),
    "PlanStatus": (planner_schema.PlanStatus, ("ok", "no_estimate")),
    "LevelDataSource": (levels_schema.LevelDataSource, vocab.DATA_SOURCES),
    "LevelRuleName": (
        levels_schema.LevelRuleName,
        (read_levels.RULE_SERVING, read_levels.RULE_PROVISIONAL, read_levels.RULE_NONE),
    ),
    "AnalyticsKind": (
        analytics_schema.AnalyticsKind,
        (
            "daily",
            "weekly",
            "monthly",
            "peak_hours",
            "checkpoint_comparison",
            "weather_impact",
            "holiday_impact",
        ),
    ),
    "PairStatus": (analytics_schema.PairStatus, ("ok", "no_data", "no_confirmed_region")),
    "PeakMeasure": (
        analytics_schema.PeakMeasure,
        ("mean_congestion_score", "mean_vehicle_count"),
    ),
}


@pytest.mark.parametrize("name", sorted(LITERAL_PAIRS))
def test_p8f40_every_literal_equals_its_tuple(name: str) -> None:
    """P8F-40 (4.6.2, 4.6.3, CV8-2): the typed copies equal the tuples, in the same order."""
    literal, values = LITERAL_PAIRS[name]

    # Rule (contract CV8-2): a schema types a copy, and this test keeps the copies equal.
    assert get_args(literal) == tuple(values)


def test_p8f40_plan_method_never_holds_littles_law() -> None:
    """P8F-40 (PL-10): the planner's methods leave littles_law out."""
    # Rule (contract 4.6.2): PlanMethod = PREDICTION_METHODS without littles_law.
    assert "littles_law" not in get_args(planner_schema.PlanMethod)
    assert get_args(planner_schema.PlanMethod) == (
        "lstm",
        "random_forest",
        "historical_average",
        "paired_estimate",
    )


def test_p8f40_the_copied_numbers_and_the_plan_option_field_order() -> None:
    """P8F-40 (4.6.2): MAX_LATER_HOURS copy, history limits, PlanOption = ALTERNATIVE_KEYS."""
    # Rule (contract 4.6.2): the copy and the element keys in the same order.
    assert planner_schema.MAX_LATER_HOURS == planner_rules.MAX_LATER_HOURS == 3
    assert planner_schema.HISTORY_DEFAULT_LIMIT == 20
    assert planner_schema.HISTORY_MAX_LIMIT == 100
    assert list(planner_schema.PlanOption.model_fields) == list(planner_rules.ALTERNATIVE_KEYS)


MODEL_FIELDS: dict[str, tuple[Any, list[str]]] = {
    "PlanRequest": (
        planner_schema.PlanRequest,
        [
            "direction",
            "departure_time",
            "checkpoint_codes",
            "preferred_checkpoint_code",
            "compare_later_hours",
        ],
    ),
    "Recommendation": (
        planner_schema.Recommendation,
        [
            "checkpoint_code", "checkpoint_name", "departure_at", "congestion_level",
            "confidence_level", "predicted_wait_minutes", "wait_unavailable_reason",
            "estimate_basis", "method", "model_type", "model_version", "model_version_id",
            "is_paired_estimate", "source_checkpoint", "is_pattern_estimate", "pattern_note",
        ],
    ),
    "PlanResponse": (
        planner_schema.PlanResponse,
        [
            "status", "plan_id", "created_at", "direction", "requested_departure_at",
            "preferred_checkpoint", "recommendation", "alternatives", "ranked_by", "is_tie",
            "checkpoint_wait_saving_minutes", "wait_saving_unavailable_reason",
            "total_journey_time_estimated", "journey_time_note", "pattern_note", "explanation",
            "data_source", "notice",
        ],
    ),
    "PlanSummary": (
        planner_schema.PlanSummary,
        [
            "plan_id", "created_at", "direction", "requested_departure_at", "checkpoint_code",
            "departure_at", "congestion_level", "confidence_level", "predicted_wait_minutes",
            "wait_unavailable_reason", "checkpoint_wait_saving_minutes",
            "wait_saving_unavailable_reason", "total_journey_time_estimated",
            "journey_time_note", "estimate_basis", "method", "model_type", "model_version",
            "is_paired_estimate", "pattern_note", "explanation", "data_source", "notice",
        ],
    ),
    "PlanHistoryResponse": (planner_schema.PlanHistoryResponse, ["items", "next_before_id"]),
    "LevelRule": (
        levels_schema.LevelRule,
        ["rule", "serving_model_version", "training_data_source", "note"],
    ),
    "AnalyticsQuery": (
        analytics_schema.AnalyticsQuery,
        ["checkpoint_code", "direction", "start_date", "end_date"],
    ),
    "LevelCounts": (analytics_schema.LevelCounts, ["low", "moderate", "high", "severe"]),
    "LevelShares": (analytics_schema.LevelShares, ["low", "moderate", "high", "severe"]),
    "Figure": (
        analytics_schema.Figure,
        [
            "key", "first_date", "last_date", "record_rows", "buckets", "complete_buckets",
            "distinct_dates", "enough_data", "mean_vehicle_count", "level_buckets",
            "level_counts", "level_shares", "mean_congestion_score", "level_unavailable",
        ],
    ),
    "PairAnalytics": (
        analytics_schema.PairAnalytics,
        [
            "checkpoint_code", "checkpoint_name", "direction", "is_paired_estimate",
            "source_checkpoint", "paired_checkpoint", "regions_confirmed", "status",
            "weather_area", "peak_hours", "peak_measure", "figures",
        ],
    ),
    "AnalyticsResponse": (
        analytics_schema.AnalyticsResponse,
        [
            "kind", "retrieved_at", "timezone", "start_date", "end_date", "bucket_seconds",
            "min_buckets_per_figure", "data_source", "notice", "level_rule", "score_note",
            "wait_note", "grouping_note", "pairs",
        ],
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(MODEL_FIELDS))
def test_p8f40_the_field_names_and_order_of_every_model(name: str) -> None:
    """P8F-40 (4.6): every model has exactly the contract's fields, in the contract's order."""
    model, fields = MODEL_FIELDS[name]

    # Rule (contract 4.6): names and shapes are binding.
    assert list(model.model_fields) == fields


SCHEMA_FILES: tuple[str, ...] = ("levels.py", "planner.py", "analytics.py")


def imported_modules(path: Path) -> set[str]:
    """Every module named by an import line of a Python file (read with ast, not run)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


@pytest.mark.parametrize("file_name", SCHEMA_FILES)
def test_p8f40_the_schema_modules_import_no_app_ml_module(file_name: str) -> None:
    """P8F-40 (CV8-2): levels.py, planner.py and analytics.py import no app.ml module."""
    path = Path(levels_schema.__file__).with_name(file_name)

    # Rule (contract CV8-2): the schema modules use pydantic and app.schemas only.
    names = imported_modules(path)

    assert path.is_file()
    assert not any(name == "app.ml" or name.startswith("app.ml.") for name in names), names
    allowed_roots = ("app.schemas", "pydantic", "typing", "datetime", "collections", "types")
    assert all(name.split(".")[0] != "app" or name.startswith(allowed_roots) for name in names)


def test_p8f40_the_ast_check_can_see_an_app_ml_import(tmp_path: Path) -> None:
    """P8F-40 (CV8-2): the import reader finds "from app.ml import planner_rules"."""
    probe = tmp_path / "madeup_schema.py"
    probe.write_text("from app.ml import planner_rules\nimport app.ml.day_types\n", "utf-8")

    # Rule (contract CV8-2): the check above can fail.
    names = imported_modules(probe)

    assert "app.ml" in names
    assert "app.ml.day_types" in names


# ---------------------------------------------------------------------
# P8F-41: PlanRequest
# ---------------------------------------------------------------------
def messages(body: dict[str, Any]) -> list[str]:
    """The pydantic error messages of a refused MADE-UP body."""
    with pytest.raises(ValidationError) as caught:
        planner_schema.PlanRequest.model_validate(body)
    return [str(error["msg"]) for error in caught.value.errors()]


def test_p8f41_the_defaults_of_a_minimal_request() -> None:
    """P8F-41 (4.6.2): only direction given: no time (the request time), no codes, 0 hours."""
    # Rule (contract 4.6.2): the defaults.
    request = planner_schema.PlanRequest.model_validate({"direction": "MY_TO_SG"})

    assert request.direction == "MY_TO_SG"
    assert request.departure_time is None
    assert request.checkpoint_codes is None
    assert request.preferred_checkpoint_code is None
    assert request.compare_later_hours == 0


def test_p8f41_a_full_valid_request_is_accepted() -> None:
    """P8F-41 (4.6.2): two codes, a preferred code, 3 later hours, an aware time."""
    # Rule (contract 4.6.2): the accepted shape.
    request = planner_schema.PlanRequest.model_validate(
        {
            "direction": "SG_TO_MY",
            "departure_time": "2026-11-20T15:00:00+08:00",
            "checkpoint_codes": ["WOODLANDS", "TUAS"],
            "preferred_checkpoint_code": "TUAS",
            "compare_later_hours": 3,
        }
    )

    assert request.departure_time == datetime(2026, 11, 20, 7, 0, tzinfo=UTC)
    assert request.checkpoint_codes == ["WOODLANDS", "TUAS"]
    assert request.compare_later_hours == 3


@pytest.mark.parametrize(
    "body",
    [
        {"direction": "SG_TO_MY", "madeup_extra": 1},
        {"direction": "SG_TO_MY", "departure_time": "2026-11-20T15:00:00"},
        {"direction": "SG_TO_MY", "checkpoint_codes": ["WOODLANDS", "TUAS", "JB_CIQ"]},
        {"direction": "SG_TO_MY", "checkpoint_codes": []},
        {"direction": "SG_TO_MY", "compare_later_hours": 4},
        {"direction": "SG_TO_MY", "compare_later_hours": -1},
        {"direction": "SG_TO_MY", "compare_later_hours": "1"},
        {"direction": "SG_TO_MY", "compare_later_hours": True},
        {"direction": "SG_TO_MY", "compare_later_hours": 1.0},
        {"direction": "EAST_TO_WEST"},
        {},
    ],
)
def test_p8f41_the_refused_bodies(body: dict[str, Any]) -> None:
    """P8F-41 (4.6.2): extra field, naive time, three or no codes, bad hours, bad direction."""
    # Rule (contract 4.6.2): the pydantic model refuses these (a 422 in the API).
    with pytest.raises(ValidationError):
        planner_schema.PlanRequest.model_validate(body)


@pytest.mark.parametrize("text", ["2019-12-31T23:00:00+00:00", "2100-01-01T05:00:00+08:00"])
def test_p8f41_a_year_outside_2020_to_2099_is_refused_with_its_message(text: str) -> None:
    """P8F-41 (4.6.2): years 2019 and 2100, read as given (2100 at +08:00 is 2099 in UTC)."""
    # Rule (contract 4.6.2): "departure_time must be between 2020 and 2099".
    found = messages({"direction": "SG_TO_MY", "departure_time": text})

    assert any("departure_time must be between 2020 and 2099" in item for item in found), found


def test_p8f41_the_year_is_read_as_given_before_any_time_zone_conversion() -> None:
    """P8F-41 (4.6.2): 2099-12-31 23:30 at -08:00 is 2100 in UTC but 2099 as given: accepted."""
    # Rule (contract 4.6.2): the year as given.
    request = planner_schema.PlanRequest.model_validate(
        {"direction": "SG_TO_MY", "departure_time": "2099-12-31T23:30:00-08:00"}
    )

    assert request.departure_time is not None
    assert request.departure_time.year == 2099


def test_p8f41_a_repeated_code_is_refused_with_its_message() -> None:
    """P8F-41 (4.6.2): ["TUAS", "TUAS"] -> "checkpoint_codes must not repeat a code"."""
    # Rule (contract 4.6.2): the checkpoint_codes validator.
    found = messages({"direction": "SG_TO_MY", "checkpoint_codes": ["TUAS", "TUAS"]})

    assert any("checkpoint_codes must not repeat a code" in item for item in found), found


# ---------------------------------------------------------------------
# P8F-42: level_rule_for
# ---------------------------------------------------------------------
def test_p8f42_the_serving_forecaster_rule_names_the_version() -> None:
    """P8F-42 (SCH-1): a label gives "serving_forecaster" with the label, source and note."""
    # Rule (contract SCH-1): label given -> the serving rule.
    rule = levels_schema.level_rule_for(
        label="random_forest/madeup-p8-rf-8", training_data_source="real", provisional_fallback=True
    )

    assert rule.model_dump() == {
        "rule": "serving_forecaster",
        "serving_model_version": "random_forest/madeup-p8-rf-8",
        "training_data_source": "real",
        "note": (
            "Levels are worked out when the rows are read, from a score recomputed with the "
            "references and class thresholds of the serving forecaster "
            "random_forest/madeup-p8-rf-8; the stored score is not used."
        ),
    }


def test_p8f42_the_provisional_and_the_no_serving_rules() -> None:
    """P8F-42 (SCH-1): no label: provisional for /traffic, no level for analytics."""
    # Rule (contract SCH-1): provisional_fallback decides between the two.
    provisional = levels_schema.level_rule_for(
        label=None, training_data_source=None, provisional_fallback=True
    )
    none = levels_schema.level_rule_for(
        label=None, training_data_source=None, provisional_fallback=False
    )

    assert provisional.model_dump() == {
        "rule": "provisional_detector",
        "serving_model_version": None,
        "training_data_source": None,
        "note": (
            "No serving forecaster: a level is shown only from the provisional thresholds of "
            "the rows' own detector version, and it is marked provisional."
        ),
    }
    assert none.model_dump() == {
        "rule": "no_serving_forecaster",
        "serving_model_version": None,
        "training_data_source": None,
        "note": (
            "No serving forecaster: no congestion level or score is given; the figures are "
            "counts only."
        ),
    }


def test_p8f42_the_shared_notices() -> None:
    """P8F-42 (4.6.1, LV-8): DEMO_NOTICE and SCORE_NOTE are the contract's words."""
    # Rule (contract 4.6.1): the fixed texts.
    assert levels_schema.DEMO_NOTICE == "Demonstration data - not real traffic"
    assert levels_schema.SCORE_NOTE == (
        "The congestion score is a proxy from 0 to 100 built from camera counts; it is never a "
        "waiting time."
    )


# ---------------------------------------------------------------------
# P8F-43: the analytics constants and grouping notes
# ---------------------------------------------------------------------
def test_p8f43_the_analytics_constants() -> None:
    """P8F-43 (4.6.3): the starting values (P) and fixed values of the analytics."""
    # Rule (contract 4.6.3): the binding values.
    assert analytics_schema.TIMEZONE_NAME == "Asia/Singapore"
    assert analytics_schema.BUCKET_SECONDS == 300
    assert analytics_schema.ANALYTICS_MAX_DAYS == 93
    assert dict(analytics_schema.ANALYTICS_DEFAULT_DAYS) == {
        "daily": 7,
        "weekly": 28,
        "monthly": 93,
        "peak_hours": 28,
        "checkpoint_comparison": 28,
        "weather_impact": 28,
        "holiday_impact": 93,
    }
    assert analytics_schema.MIN_BUCKETS_PER_FIGURE == 30
    assert analytics_schema.PEAK_HOURS_COUNT == 6
    assert analytics_schema.WEATHER_MAX_AGE_SECONDS == 3600
    assert analytics_schema.RAIN_THRESHOLD_MM == 0.0
    assert analytics_schema.ANALYTICS_WAIT_NOTE == (
        "Analytics show congestion from camera counts only; no waiting time is shown (not "
        "enough measured data yet)."
    )
    assert list(analytics_schema.ANALYTICS_DEFAULT_DAYS) == list(
        get_args(analytics_schema.AnalyticsKind)
    )


def test_p8f43_the_seven_grouping_notes() -> None:
    """P8F-43 (AN-14): one fixed sentence per kind, typed from the contract."""
    # Rule (contract AN-14): the binding texts.
    assert dict(analytics_schema.GROUPING_NOTES) == {
        "daily": "One figure per Singapore calendar date.",
        "weekly": (
            "One figure per ISO week, Monday to Sunday in Singapore time, cut to the asked dates."
        ),
        "monthly": "One figure per calendar month in Singapore time, cut to the asked dates.",
        "peak_hours": (
            "One figure per Singapore hour of the day over the asked dates; the peak hours are "
            "the six with the highest mean congestion score (or, without a serving forecaster, "
            "the highest mean vehicle count), among hours with enough data."
        ),
        "checkpoint_comparison": (
            "One figure per checkpoint with cameras and direction over the asked dates; the "
            "Malaysian checkpoint of each crossing has no cameras. mean_vehicle_count adds up "
            "the vehicles of all the pair's confirmed regions (regions_confirmed), so it is not "
            "comparable between pairs with a different regions_confirmed; compare the level "
            "shares instead."
        ),
        "weather_impact": (
            "A 5-minute period is 'rain' when the latest weather row of its area whose slot "
            "ended at most 3600 seconds before the period start has rainfall above 0 mm, 'dry' "
            "at 0 mm, and 'no_weather' when there is no such row or no rainfall value. Weather "
            "values are grid-model values, not measurements."
        ),
        "holiday_impact": (
            "Each Singapore date is a public holiday (Singapore, or Malaysia as Johor observes "
            "it), a school holiday (Singapore or Johor), a weekend day or a working day, in "
            "that order; a date whose holiday or school calendar is not loaded is "
            "'calendar_not_loaded'."
        ),
    }
    assert all(text.isascii() for text in analytics_schema.GROUPING_NOTES.values())
