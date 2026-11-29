"""Tests of app.schemas.predictions, the shapes of the five endpoints (contract 4.8). No database.

What is checked:
- P7F-60: every Literal equals its vocabulary tuple (4.8);
- P7F-61: the field names of each model, exactly and in the order of 4.8;
- P7F-62: ForecastRequest refuses an extra field, a naive departure_time, a
  lower-case code and a year outside 2020..2099, always as a
  ValidationError (never an OverflowError) (4.8, CH-41);
- P7F-63: the constants of 4.8.

Every request below is a MADE-UP test input.
"""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any, get_args

import pytest
from pydantic import BaseModel, ValidationError

from app.models import vocab
from app.schemas import predictions as schemas
from app.schemas.common import Direction
from app.schemas.traffic import CongestionLevel, DataSourceName


# ---------------------------------------------------------------------
# P7F-60: Literals
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("literal", "expected"),
    [
        (schemas.HorizonMinutes, vocab.HORIZON_MINUTES),
        (schemas.ConfidenceLevel, vocab.CONFIDENCE_LEVELS),
        (schemas.TrendName, vocab.TRENDS),
        (schemas.ModelTypeName, vocab.MODEL_TYPES),
        (schemas.FrameworkName, vocab.FRAMEWORKS),
        (CongestionLevel, vocab.CONGESTION_LEVELS),
        (DataSourceName, vocab.DATA_SOURCES),
        (Direction, vocab.DIRECTIONS),
    ],
)
def test_each_literal_equals_its_vocabulary_tuple(literal: Any, expected: tuple[Any, ...]) -> None:
    """P7F-60 (4.8): a test compares every Literal with its vocabulary tuple."""
    # Rule (contract 4.8): each Literal repeats a vocabulary tuple.
    values = get_args(literal)

    assert values == expected


def test_the_prediction_method_is_the_vocabulary_without_littles_law() -> None:
    """P7F-60 (4.8): the API never shows a Little's Law row; the other four methods, as typed."""
    # Rule (contract 4.8): PredictionMethod = lstm, random_forest, historical_average,
    # paired_estimate.
    values = get_args(schemas.PredictionMethod)

    assert values == ("lstm", "random_forest", "historical_average", "paired_estimate")
    assert set(values) == set(vocab.PREDICTION_METHODS) - {"littles_law"}
    method_annotation = schemas.LatestCycleVersion.model_fields["method"].annotation
    assert get_args(method_annotation) == values


@pytest.mark.parametrize(
    ("literal", "expected"),
    [
        (schemas.PredictionStatus, ("ok", "stale", "no_forecast_yet")),
        (schemas.ForecastStatus, ("ok", "stale", "no_forecast_yet", "outside_forecast_window")),
        (
            schemas.WaitUnavailableReason,
            ("not_enough_measured_data", "paired_estimate", "no_usable_forecast"),
        ),
        (schemas.ModelsHealthStatus, ("ok", "no_serving_model", "no_predictions_yet", "mismatch")),
    ],
)
def test_the_status_literals_of_section_4_8(literal: Any, expected: tuple[str, ...]) -> None:
    """P7F-60 (4.8): the status words, typed from the contract."""
    # Rule (contract 4.8): the status Literals.
    values = get_args(literal)

    assert values == expected


# ---------------------------------------------------------------------
# P7F-61: field names
# ---------------------------------------------------------------------
HORIZON_FIELDS: list[str] = [
    "horizon_minutes",
    "target_time",
    "is_observation",
    "congestion_level",
    "trend",
    "predicted_wait_minutes",
    "wait_lower_minutes",
    "wait_upper_minutes",
    "wait_unavailable_reason",
    "confidence_level",
    "confidence_basis",
    "method",
    "model_type",
    "model_version",
    "data_source",
]

EXPECTED_FIELDS: list[tuple[type[BaseModel], list[str]]] = [
    (schemas.HorizonPrediction, HORIZON_FIELDS),
    (
        schemas.DirectionPredictions,
        [
            "direction",
            "status",
            "generated_at",
            "age_seconds",
            "is_paired_estimate",
            "source_checkpoint",
            "horizons",
        ],
    ),
    (
        schemas.CheckpointPredictions,
        [
            "checkpoint_code",
            "checkpoint_name",
            "has_camera_coverage",
            "paired_checkpoint",
            "directions",
        ],
    ),
    (
        schemas.ServingModel,
        [
            "model_type",
            "version",
            "training_data_source",
            "training_data_start",
            "training_data_end",
        ],
    ),
    (
        schemas.PredictionsCurrentResponse,
        ["retrieved_at", "max_age_seconds", "data_source", "serving_model", "checkpoints"],
    ),
    (
        schemas.CheckpointPredictionsResponse,
        ["retrieved_at", "max_age_seconds", "data_source", "serving_model", "checkpoint"],
    ),
    (schemas.PredictionHistoryRow, HORIZON_FIELDS + ["generated_at", "direction"]),
    (
        schemas.PredictionHistoryResponse,
        [
            "retrieved_at",
            "checkpoint_code",
            "has_camera_coverage",
            "paired_checkpoint",
            "start",
            "end",
            "data_source",
            "truncated",
            "rows",
        ],
    ),
    (schemas.ForecastRequest, ["checkpoint_id", "direction", "departure_time"]),
    (
        schemas.ForecastResponse,
        [
            "retrieved_at",
            "checkpoint_code",
            "direction",
            "departure_time",
            "status",
            "generated_at",
            "age_seconds",
            "is_paired_estimate",
            "source_checkpoint",
            "offset_minutes",
            "prediction",
            "data_source",
            "note",
        ],
    ),
    (
        schemas.ActiveModelVersion,
        [
            "model_type",
            "version",
            "framework",
            "is_active",
            "is_serving",
            "training_data_source",
            "trained_at",
            "training_data_start",
            "training_data_end",
            "registered_at",
        ],
    ),
    (schemas.LatestCycleVersion, ["model_type", "version", "method", "rows"]),
    (schemas.LatestPredictions, ["generated_at", "data_source", "rows", "versions"]),
    (
        schemas.ModelsHealthResponse,
        [
            "status",
            "database_mode",
            "checked_at",
            "active_versions",
            "serving_model",
            "latest_predictions",
            "serving_in_latest_cycle",
        ],
    ),
]


@pytest.mark.parametrize(
    ("model", "fields"), EXPECTED_FIELDS, ids=[model.__name__ for model, _ in EXPECTED_FIELDS]
)
def test_the_field_names_of_each_model_are_those_of_section_4_8(
    model: type[BaseModel], fields: list[str]
) -> None:
    """P7F-61 (4.8): the field names exactly, in the contract order."""
    # Rule (contract 4.8): names and shapes are BINDING.
    names = list(model.model_fields)

    assert names == fields


def test_the_history_row_is_a_horizon_prediction() -> None:
    """P7F-61 (4.8): PredictionHistoryRow extends HorizonPrediction."""
    # Rule (contract 4.8): class PredictionHistoryRow(HorizonPrediction).
    result = issubclass(schemas.PredictionHistoryRow, schemas.HorizonPrediction)

    assert result is True


def test_a_horizon_prediction_refuses_a_query_style_text_horizon_only_in_responses() -> None:
    """P7F-61 (4.8): HorizonMinutes is Literal[0, 30, 60, 120]; 45 is refused."""
    values: dict[str, Any] = {
        "horizon_minutes": 45,
        "target_time": datetime(2026, 11, 20, 4, 45, tzinfo=UTC),
        "is_observation": False,
        "congestion_level": "LOW",
        "trend": "stable",
        "predicted_wait_minutes": None,
        "wait_lower_minutes": None,
        "wait_upper_minutes": None,
        "wait_unavailable_reason": "not_enough_measured_data",
        "confidence_level": "LOW",
        "confidence_basis": "class only; made-up",
        "method": "lstm",
        "model_type": "lstm",
        "model_version": "madeup-p7-r20261120t010000",
        "data_source": "real",
    }

    # Rule (contract 4.8): HorizonMinutes = Literal[0, 30, 60, 120] (response models).
    with pytest.raises(ValidationError):
        schemas.HorizonPrediction(**values)
    values["horizon_minutes"] = 30
    assert schemas.HorizonPrediction(**values).horizon_minutes == 30


# ---------------------------------------------------------------------
# P7F-62: ForecastRequest
# ---------------------------------------------------------------------
def test_a_forecast_request_without_departure_time_is_accepted() -> None:
    """P7F-62 (4.8): departure_time is optional (None)."""
    # Rule (contract 4.8): departure_time: AwareDatetime | None = None.
    request = schemas.ForecastRequest(checkpoint_id="WOODLANDS", direction="SG_TO_MY")

    assert (request.checkpoint_id, request.direction, request.departure_time) == (
        "WOODLANDS",
        "SG_TO_MY",
        None,
    )


@pytest.mark.parametrize(
    "departure",
    ["2026-11-20T12:30:00+08:00", "2020-01-01T00:00:00Z", "2099-12-31T23:00:00+00:00"],
)
def test_an_aware_departure_time_in_2020_to_2099_is_accepted(departure: str) -> None:
    """P7F-62 (4.8): the accepted years are 2020..2099 as given."""
    # Rule (contract 4.8): years PREDICTIONS_MIN_YEAR..PREDICTIONS_MAX_YEAR are accepted.
    request = schemas.ForecastRequest.model_validate(
        {"checkpoint_id": "JB_CIQ", "direction": "MY_TO_SG", "departure_time": departure}
    )

    assert request.departure_time is not None
    assert request.departure_time.utcoffset() is not None


def test_the_year_is_checked_as_given_before_any_conversion() -> None:
    """P7F-62 (4.8): 2099-12-31T23:00-05:00 is year 2099 as given (2100 in UTC) and accepted."""
    # Rule (contract 4.8): .year as given, before any conversion.
    request = schemas.ForecastRequest.model_validate(
        {
            "checkpoint_id": "TUAS",
            "direction": "SG_TO_MY",
            "departure_time": "2099-12-31T23:00:00-05:00",
        }
    )

    assert request.departure_time is not None
    assert request.departure_time.year == 2099
    assert request.departure_time.utcoffset() == timedelta(hours=-5)


@pytest.mark.parametrize(
    ("body", "field"),
    [
        (
            {"checkpoint_id": "WOODLANDS", "direction": "SG_TO_MY", "madeup_extra": 1},
            "madeup_extra",
        ),
        (
            {
                "checkpoint_id": "WOODLANDS",
                "direction": "SG_TO_MY",
                "departure_time": "2026-11-20T12:30:00",
            },
            "departure_time",
        ),
        ({"checkpoint_id": "woodlands", "direction": "SG_TO_MY"}, "checkpoint_id"),
        ({"checkpoint_id": "WOODLANDS", "direction": "sg_to_my"}, "direction"),
        ({"direction": "SG_TO_MY"}, "checkpoint_id"),
        (
            {
                "checkpoint_id": "WOODLANDS",
                "direction": "SG_TO_MY",
                "departure_time": "2019-12-31T23:59:00+08:00",
            },
            "departure_time",
        ),
        (
            {
                "checkpoint_id": "WOODLANDS",
                "direction": "SG_TO_MY",
                "departure_time": "2100-01-01T00:00:00Z",
            },
            "departure_time",
        ),
        (
            {
                "checkpoint_id": "WOODLANDS",
                "direction": "SG_TO_MY",
                "departure_time": "9999-12-31T23:00:00-05:00",
            },
            "departure_time",
        ),
    ],
)
def test_a_bad_forecast_request_is_a_validation_error(body: dict[str, Any], field: str) -> None:
    """P7F-62 (4.8, CH-41): extra field, naive time, lower case, 2019, 2100, 9999 -> 422 shape."""
    # Rule (contract 4.8): a ValidationError, never an OverflowError, so the answer is 422.
    with pytest.raises(ValidationError) as caught:
        schemas.ForecastRequest.model_validate(body)

    locations = [error["loc"][0] for error in caught.value.errors()]
    assert field in locations


def test_the_year_message_names_the_accepted_range() -> None:
    """P7F-62 (4.8): "departure_time must be between 2020 and 2099"."""
    # Rule (contract 4.8): the field validator's message.
    with pytest.raises(ValidationError) as caught:
        schemas.ForecastRequest(
            checkpoint_id="WOODLANDS",
            direction="SG_TO_MY",
            departure_time=datetime(2019, 6, 1, 8, 0, tzinfo=timezone(timedelta(hours=8))),
        )

    assert "departure_time must be between 2020 and 2099" in str(caught.value)


# ---------------------------------------------------------------------
# P7F-63: constants
# ---------------------------------------------------------------------
def test_the_constants_of_section_4_8() -> None:
    """P7F-63 (4.8): history limits, forecast window, wait note, accepted years."""
    # Rule (contract 4.8): the (P) constants of the prediction API.
    values = (
        schemas.PREDICTIONS_HISTORY_DEFAULT_HOURS,
        schemas.PREDICTIONS_HISTORY_MAX_HOURS,
        schemas.PREDICTIONS_HISTORY_MAX_ROWS,
        schemas.FORECAST_WINDOW_BEFORE_SECONDS,
        schemas.FORECAST_WINDOW_AFTER_SECONDS,
        schemas.WAIT_NOTE,
        schemas.PREDICTIONS_MIN_YEAR,
        schemas.PREDICTIONS_MAX_YEAR,
        schemas.HORIZON_QUERY_DESCRIPTION,
    )

    assert values == (
        6,
        24,
        2500,
        300,
        900,
        "not enough measured data yet",
        2020,
        2099,
        "0, 30, 60 or 120",
    )
    # 24 h x 12 cycles x 4 horizons x 2 directions = 2304 rows fit in the row limit.
    assert 24 * 12 * 4 * 2 <= schemas.PREDICTIONS_HISTORY_MAX_ROWS
