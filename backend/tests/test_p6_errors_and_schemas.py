"""Tests of the Phase 6 errors, the 429 description, the demonstration refusal and the
observation schemas (Phase 6 contract sections 4.6 and 4.7). No database.

What is checked:
- T-F-50: the six new error classes and error_responses(429) (ERR6-1, ERR6-2);
- T-F-51: each new Literal equals its vocabulary tuple (section 4.7);
- T-F-52: ObservationCreate refuses what SCH6-2 refuses;
- T-F-53: ThroughputCreate bounds and the review note;
- T-F-54: refuse_in_demo_mode (ERR6-3);
- T-F-55: only the admin's views carry quality_notes (SCH6-3);
- T-F-56: the earliest allowed observation time (GT-4).

Request bodies below are MADE-UP test inputs.
"""

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from app.api import deps
from app.core import errors
from app.core.errors import AppError
from app.ml import ground_truth
from app.models import vocab
from app.schemas import common
from app.schemas.observations import (
    AdminObservationResponse,
    ObservationCreate,
    ObservationResponse,
    QualityStatus,
    RejectionCause,
    ReviewDecision,
    ReviewQueueItem,
    ReviewRequest,
    ThroughputCreate,
    ThroughputResponse,
    ThroughputTravelMode,
    WaitSource,
    WaitTravelMode,
)
from tests.ground_truth_fixtures import make_demo_api_settings, make_observation_settings

# The six classes of ERR6-1: (class name, status, code, default message).
NEW_ERRORS: list[tuple[str, int, str, str]] = [
    (
        "DemoModeReadOnlyError",
        403,
        "demo_mode_read_only",
        "This is the demonstration API: entering observations is switched off.",
    ),
    (
        "ObservationEntryClosedError",
        403,
        "observation_entry_closed",
        "Entering observations is not open yet.",
    ),
    (
        "ReviewMoveNotAllowedError",
        409,
        "review_move_not_allowed",
        "This review decision is not allowed for the report in its current state.",
    ),
    (
        "LabelFreezeError",
        409,
        "label_freeze",
        "The labels are frozen: no review decision can be made any more.",
    ),
    (
        "ThroughputOverlapError",
        409,
        "throughput_period_overlaps",
        "A stored count for this checkpoint, direction and mode overlaps this counting period.",
    ),
    (
        "DailyLimitReachedError",
        429,
        "daily_limit_reached",
        "The daily limit of waiting-time reports for this account has been reached.",
    ),
]

# A made-up join time (made-up test input).
MADEUP_OBSERVED_AT: datetime = datetime(2026, 11, 19, 5, 0, tzinfo=UTC)


def madeup_wait_body(**overrides: Any) -> dict[str, Any]:
    """A made-up valid body of POST /observations (a user report)."""
    body: dict[str, Any] = {
        "checkpoint": "WOODLANDS",
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "observed_at": MADEUP_OBSERVED_AT.isoformat(),
        "wait_minutes": "12.50",
    }
    body.update(overrides)
    return body


def madeup_count_body(**overrides: Any) -> dict[str, Any]:
    """A made-up valid body of POST /observations/throughput."""
    body: dict[str, Any] = {
        "checkpoint": "TUAS",
        "direction": "MY_TO_SG",
        "travel_mode": "mixed",
        "observed_at": MADEUP_OBSERVED_AT.isoformat(),
        "period_seconds": 600,
        "vehicles_counted": 42,
    }
    body.update(overrides)
    return body


def error_types(error: ValidationError) -> list[tuple[tuple[Any, ...], str]]:
    """(loc, type) of every problem of a ValidationError."""
    return [(tuple(item["loc"]), str(item["type"])) for item in error.errors()]


# ---------------------------------------------------------------------
# T-F-50: errors and the 429 description
# ---------------------------------------------------------------------
@pytest.mark.parametrize(("name", "status", "code", "message"), NEW_ERRORS)
def test_each_new_error_class_has_the_exact_values(
    name: str, status: int, code: str, message: str
) -> None:
    """T-F-50 (ERR6-1): status, code and default message exactly."""
    # Rule (contract ERR6-1): the six classes of the table.
    error_class = getattr(errors, name)
    instance = error_class()

    assert issubclass(error_class, AppError)
    assert error_class.status_code == status
    assert error_class.code == code
    assert error_class.default_message == message
    assert instance.message == message
    assert instance.details == []


def test_the_new_classes_follow_email_already_registered_in_order() -> None:
    """T-F-50 (ERR6-1): the six classes are defined after EmailAlreadyRegisteredError."""
    names = [
        name
        for name, value in vars(errors).items()
        if isinstance(value, type) and issubclass(value, AppError) and value is not AppError
    ]

    # Rule (contract ERR6-1): placed after EmailAlreadyRegisteredError, in this order.
    anchor = names.index("EmailAlreadyRegisteredError")

    assert names[anchor + 1 : anchor + 7] == [row[0] for row in NEW_ERRORS]


def test_error_responses_documents_429() -> None:
    """T-F-50 (ERR6-2): error_responses(429) gives the ErrorResponse model and the description."""
    # Rule (contract ERR6-2): the 429 entry.
    responses = common.error_responses(429)

    assert responses == {
        429: {
            "model": common.ErrorResponse,
            "description": "Too many requests: a daily limit was reached (see error.code).",
        }
    }


def test_the_429_entry_stands_between_422_and_503() -> None:
    """T-F-50 (ERR6-2): the accepted statuses in order; the docstring names 429."""
    # Rule (contract ERR6-2): placed between 422 and 503.
    statuses = list(common._ERROR_DESCRIPTIONS)

    assert statuses == [401, 403, 404, 409, 422, 429, 503]
    assert "Accepts 401, 403, 404, 409, 422, 429 and 503" in (common.error_responses.__doc__ or "")


def test_error_responses_still_refuses_an_unknown_status() -> None:
    """T-F-50 (ERR6-2): error_responses(418) still raises ValueError."""
    # Rule (contract ERR6-2): anything else is a programming mistake.
    with pytest.raises(ValueError):
        common.error_responses(418)


# ---------------------------------------------------------------------
# T-F-51: the Literals
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("literal", "expected"),
    [
        (WaitTravelMode, vocab.WAIT_TRAVEL_MODES),
        (ThroughputTravelMode, vocab.THROUGHPUT_TRAVEL_MODES),
        (WaitSource, vocab.WAIT_SOURCES),
        (QualityStatus, vocab.QUALITY_STATUSES),
        (RejectionCause, ground_truth.REJECTION_CAUSES),
    ],
)
def test_each_literal_equals_its_vocabulary_tuple(literal: Any, expected: tuple[str, ...]) -> None:
    """T-F-51 (section 4.7): the values and their order."""
    # Rule (contract section 4.7): each list equals the tuple named in the comment.
    assert get_args(literal) == tuple(expected)


def test_the_review_decisions_are_accept_and_reject() -> None:
    """T-F-51 (section 4.7): ReviewDecision is accepted or rejected."""
    # Rule (contract section 4.7): ReviewDecision.
    assert get_args(ReviewDecision) == ("accepted", "rejected")


# ---------------------------------------------------------------------
# T-F-52: ObservationCreate
# ---------------------------------------------------------------------
def test_a_valid_user_report_body_is_accepted() -> None:
    """T-F-52 (SCH6-2): the made-up body validates; wait_minutes is a Decimal."""
    # Rule (contract section 4.7): ObservationCreate.
    model = ObservationCreate.model_validate(madeup_wait_body())

    assert model.wait_minutes == Decimal("12.50")
    assert model.cleared_at is None
    assert model.observed_at == MADEUP_OBSERVED_AT


def test_a_report_of_700_minutes_is_refused() -> None:
    """T-F-52 (SCH6-2): 700 -> less_than_equal (le=600)."""
    # Rule (contract SCH6-2): a report of 700 minutes is a 422.
    with pytest.raises(ValidationError) as caught:
        ObservationCreate.model_validate(madeup_wait_body(wait_minutes=700))

    assert error_types(caught.value) == [(("wait_minutes",), "less_than_equal")]


def test_600_minutes_is_the_greatest_accepted_wait() -> None:
    """T-F-52 (section 4.7): 600 is accepted (le=600)."""
    # Rule (contract section 4.7): Field(ge=0, le=600).
    model = ObservationCreate.model_validate(madeup_wait_body(wait_minutes="600"))

    assert model.wait_minutes == Decimal("600")


@pytest.mark.parametrize("value", ["12.345", 12.345])
def test_three_decimal_places_are_refused(value: Any) -> None:
    """T-F-52 (section 4.7): 12.345 -> refused (decimal_places=2)."""
    # Rule (contract section 4.7): max 2 decimal places.
    with pytest.raises(ValidationError) as caught:
        ObservationCreate.model_validate(madeup_wait_body(wait_minutes=value))

    assert [loc for loc, _ in error_types(caught.value)] == [("wait_minutes",)]


@pytest.mark.parametrize("value", ["NaN", float("nan"), "Infinity"])
def test_nan_and_infinity_are_refused(value: Any) -> None:
    """T-F-52 (section 4.7): allow_inf_nan=False."""
    # Rule (contract section 4.7): NaN refused.
    with pytest.raises(ValidationError) as caught:
        ObservationCreate.model_validate(madeup_wait_body(wait_minutes=value))

    assert [loc for loc, _ in error_types(caught.value)] == [("wait_minutes",)]


@pytest.mark.parametrize(
    "key", ["source", "quality_status", "quality_notes", "user_id", "reviewed_at"]
)
def test_a_client_cannot_send_a_server_field(key: str) -> None:
    """T-F-52 (SCH6-2): a source (or status, notes, user, review) key -> extra_forbidden."""
    # Rule (contract SCH6-2): extra="forbid"; a client never chooses its source.
    with pytest.raises(ValidationError) as caught:
        ObservationCreate.model_validate(madeup_wait_body(**{key: "field_timing"}))

    assert error_types(caught.value) == [((key,), "extra_forbidden")]


def test_a_naive_join_time_is_refused() -> None:
    """T-F-52 (SCH6-2): a time without a zone -> timezone_aware."""
    # Rule (contract section 4.7): AwareDatetime.
    with pytest.raises(ValidationError) as caught:
        ObservationCreate.model_validate(madeup_wait_body(observed_at="2026-11-19T05:00:00"))

    assert error_types(caught.value) == [(("observed_at",), "timezone_aware")]


def test_a_naive_clearance_time_is_refused() -> None:
    """T-F-52 (section 4.7): cleared_at is AwareDatetime too."""
    # Rule (contract section 4.7): AwareDatetime | None.
    with pytest.raises(ValidationError) as caught:
        ObservationCreate.model_validate(
            madeup_wait_body(wait_minutes=None, cleared_at="2026-11-19T05:12:30")
        )

    assert error_types(caught.value) == [(("cleared_at",), "timezone_aware")]


def test_no_request_model_has_a_server_field() -> None:
    """T-F-52 (SCH6-2): no request model names source, quality_status, notes, user or review."""
    server_fields = {"source", "quality_status", "quality_notes", "user_id", "reviewed_at"}

    # Rule (contract SCH6-2): the request models.
    for model in (ObservationCreate, ThroughputCreate, ReviewRequest):
        assert server_fields.isdisjoint(model.model_fields), model.__name__


# ---------------------------------------------------------------------
# T-F-53: ThroughputCreate and ReviewRequest
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("period_seconds", 0),
        ("period_seconds", 3601),
        ("lanes_open", 0),
        ("vehicles_counted", -1),
        ("vehicles_counted", 100_001),
        ("lanes_open", 51),
    ],
)
def test_throughput_bounds_are_refused(field: str, value: int) -> None:
    """T-F-53 (section 4.7): period 1..3600, vehicles 0..100000, lanes 1..50."""
    # Rule (contract section 4.7): the Field bounds of ThroughputCreate.
    with pytest.raises(ValidationError) as caught:
        ThroughputCreate.model_validate(madeup_count_body(**{field: value}))

    assert [loc for loc, _ in error_types(caught.value)] == [(field,)]


def test_throughput_bounds_that_are_accepted() -> None:
    """T-F-53 (section 4.7): 1 and 3600 seconds, 0 vehicles and 50 lanes are accepted."""
    # Rule (contract section 4.7): the bounds are inclusive.
    low = ThroughputCreate.model_validate(
        madeup_count_body(period_seconds=1, vehicles_counted=0, lanes_open=1)
    )
    high = ThroughputCreate.model_validate(
        madeup_count_body(period_seconds=3600, vehicles_counted=100_000, lanes_open=50)
    )

    assert (low.period_seconds, low.vehicles_counted, low.lanes_open) == (1, 0, 1)
    assert (high.period_seconds, high.vehicles_counted, high.lanes_open) == (3600, 100_000, 50)


def test_a_throughput_body_with_a_source_key_is_refused() -> None:
    """T-F-53 (SCH6-2): extra keys are refused on the count too."""
    # Rule (contract SCH6-2): extra="forbid".
    with pytest.raises(ValidationError) as caught:
        ThroughputCreate.model_validate(madeup_count_body(source="field_count"))

    assert error_types(caught.value) == [(("source",), "extra_forbidden")]


def test_the_review_note_is_stripped() -> None:
    """T-F-53 (section 4.7): "  checked line 4  " is stored as "checked line 4"."""
    # Rule (contract section 4.7): ReviewNote strips whitespace.
    model = ReviewRequest.model_validate({"decision": "accepted", "note": "  checked line 4  "})

    assert model.note == "checked line 4"
    assert model.cause is None


@pytest.mark.parametrize("note", ["", "   ", "line\nbreak", "tab\there", "nul\x00", "del\x7f"])
def test_an_empty_note_or_a_note_with_a_control_character_is_refused(note: str) -> None:
    """T-F-53 (section 4.7): min_length 1 after stripping, no control character."""
    # Rule (contract section 4.7): ReviewNote.
    with pytest.raises(ValidationError) as caught:
        ReviewRequest.model_validate({"decision": "accepted", "note": note})

    assert [loc for loc, _ in error_types(caught.value)] == [("note",)]


def test_a_note_of_300_characters_is_accepted_and_301_refused() -> None:
    """T-F-53 (section 4.7): REVIEW_NOTE_MAX_LENGTH is 300."""
    # Rule (contract section 4.7): max_length 300.
    accepted = ReviewRequest.model_validate({"decision": "rejected", "note": "n" * 300})
    with pytest.raises(ValidationError):
        ReviewRequest.model_validate({"decision": "rejected", "note": "n" * 301})

    assert len(accepted.note) == 300


def test_an_unknown_rejection_cause_is_refused() -> None:
    """T-F-53 (section 4.7): cause must be one of the five RejectionCause values."""
    # Rule (contract section 4.7): RejectionCause.
    with pytest.raises(ValidationError) as caught:
        ReviewRequest.model_validate(
            {"decision": "rejected", "cause": "made_up_cause", "note": "made-up review note"}
        )

    assert [loc for loc, _ in error_types(caught.value)] == [("cause",)]


# ---------------------------------------------------------------------
# T-F-54: refuse_in_demo_mode
# ---------------------------------------------------------------------
def test_refuse_in_demo_mode_raises_in_demonstration_mode() -> None:
    """T-F-54 (ERR6-3): database_mode "demo" -> DemoModeReadOnlyError (403)."""
    settings = make_demo_api_settings()

    # Rule (contract ERR6-3): raises exactly when settings.database_mode == "demo".
    with pytest.raises(errors.DemoModeReadOnlyError) as caught:
        deps.refuse_in_demo_mode(settings)

    assert settings.database_mode == "demo"
    assert caught.value.status_code == 403
    assert caught.value.code == "demo_mode_read_only"


def test_refuse_in_demo_mode_lets_the_test_api_through() -> None:
    """T-F-54 (ERR6-3): database_mode "test" -> None."""
    settings = make_observation_settings()

    # Rule (contract ERR6-3): no refusal outside demonstration mode.
    result = deps.refuse_in_demo_mode(settings)

    assert settings.database_mode == "test"
    assert result is None


def test_refuse_in_demo_mode_lets_the_real_api_through() -> None:
    """T-F-54 (ERR6-3): database_mode "real" (development, no DEMO_MODE) -> None."""
    settings = make_demo_api_settings(demo_mode=False)

    # Rule (contract ERR6-3): only "demo" is refused.
    result = deps.refuse_in_demo_mode(settings)

    assert settings.database_mode == "real"
    assert result is None


# ---------------------------------------------------------------------
# T-F-55: who sees quality_notes
# ---------------------------------------------------------------------
def test_only_the_admin_views_carry_quality_notes() -> None:
    """T-F-55 (SCH6-3): ObservationResponse has no quality_notes; the admin views have it."""
    # Rule (contract SCH6-3): a reporter never sees quality_notes.
    assert "quality_notes" not in ObservationResponse.model_fields
    assert "quality_notes" in AdminObservationResponse.model_fields
    assert "quality_notes" in ReviewQueueItem.model_fields
    assert issubclass(ReviewQueueItem, AdminObservationResponse)
    assert {"user_id", "reporter_is_guest", "reporter_role", "reporter_created_at"} <= set(
        ReviewQueueItem.model_fields
    )


def test_a_response_time_is_written_in_utc() -> None:
    """T-F-55 (SCH6-1): a +08:00 time in a response becomes UTC."""
    singapore = timezone(timedelta(hours=8))
    madeup = {
        "id": 1,
        "checkpoint": "TUAS",
        "direction": "MY_TO_SG",
        "travel_mode": "mixed",
        "observed_at": datetime(2026, 11, 19, 13, 0, tzinfo=singapore),
        "period_seconds": 600,
        "period_ends_at": datetime(2026, 11, 19, 13, 10, tzinfo=singapore),
        "vehicles_counted": 42,
        "lanes_open": None,
        "source": "field_count",
        "created_at": datetime(2026, 11, 19, 14, 0, tzinfo=singapore),
    }

    # Rule (contract SCH6-1): every datetime in a response is converted to UTC.
    response = ThroughputResponse.model_validate(madeup)

    assert response.observed_at == datetime(2026, 11, 19, 5, 0, tzinfo=UTC)
    assert response.observed_at.utcoffset() == timedelta(0)
    assert response.model_dump(mode="json")["observed_at"].startswith("2026-11-19T05:00:00")


# ---------------------------------------------------------------------
# T-F-56: the earliest allowed time
# ---------------------------------------------------------------------
def test_first_observation_at_is_midnight_on_new_year_2026_in_singapore() -> None:
    """T-F-56 (GT-4): 2026-01-01 00:00 Singapore time."""
    # Rule (contract GT-4): the floor.
    assert ground_truth.FIRST_OBSERVATION_AT == datetime(
        2026, 1, 1, 0, 0, tzinfo=ground_truth.SINGAPORE
    )
    assert ground_truth.FIRST_OBSERVATION_AT.utcoffset() == timedelta(0)


def test_a_year_one_time_with_a_positive_offset_compares_as_earlier() -> None:
    """T-F-56 (GT-4): datetime(1, 1, 1, +08:00) < FIRST_OBSERVATION_AT, no exception."""
    year_one = datetime(1, 1, 1, 0, 0, tzinfo=timezone(timedelta(hours=8)))

    # Rule (contract GT-4): two aware datetimes are compared without converting to UTC.
    earlier = year_one < ground_truth.FIRST_OBSERVATION_AT

    assert earlier is True
    with pytest.raises(OverflowError):
        year_one.astimezone(UTC)


def test_a_year_one_time_is_still_accepted_by_the_schema() -> None:
    """T-F-56 (GT-4, OBS-8): the schema parses it; the floor is a service rule (OBS-8)."""
    # Rule (contract GT-4): the floor is compared with the AWARE request value as sent.
    model = ObservationCreate.model_validate(
        madeup_wait_body(observed_at="0001-01-01T00:00:00+08:00")
    )

    assert model.observed_at < ground_truth.FIRST_OBSERVATION_AT
