"""Plain helpers and constants for the Phase 8 tests (planner, analytics, read-time levels).

This file holds NO pytest fixture and conftest.py does not import it
(contract TST8-2). A Phase 8 test module imports the helpers it needs, for
example "from tests.planner_fixtures import P8_NOW, add_forecast_cycle", and
defines its own fixtures. The registered fixtures (db_session, api_app,
client, make_access_user, no_synthetic_left) are named as test arguments.

Made-up inputs (contract TST8-4)
--------------------------------
Every row written by a helper here is a MADE-UP test input: a forecaster,
forecasts, a historical_average version with its cells, regions, traffic
records, holiday rows and school periods invented for a test. Version and
region names start with "madeup_p8" or "madeup-p8". The rows exist only
inside the rolled-back test transaction. None of them is a project result,
and nothing here trains a model.

Every helper takes the session first, flushes and never commits: the test
decides that ("arrange, commit, act, look").
"""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ml import forecast_rules, planner_rules
from app.models import (
    CameraRegion,
    HistoricalPattern,
    ModelVersion,
    PredictionResult,
    TrafficImage,
    TrafficRecord,
)
from tests import factories
from tests.forecast_fixtures import make_forecaster_version
from tests.ground_truth_fixtures import make_demo_api_settings

# ---------------------------------------------------------------------
# Fixed times and values (contract 9.2). All are MADE-UP test inputs.
# ---------------------------------------------------------------------
# Friday 20 November 2026, 12:07:30 Singapore time.
P8_NOW: Final[datetime] = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
# The start of the latest input bucket of the made-up forecast cycle (12:00 Singapore).
P8_ANCHOR: Final[datetime] = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)
# When the made-up cycle was stored: 270 seconds before P8_NOW.
P8_GENERATED_AT: Final[datetime] = datetime(2026, 11, 20, 4, 3, tzinfo=UTC)
# Three hours after P8_NOW: Friday 15:07 Singapore, pattern hour 15.
P8_LATER: Final[datetime] = P8_NOW + timedelta(hours=3)
# A MADE-UP Singapore public holiday (a Friday). It is not a real holiday.
P8_HOLIDAY: Final[date] = date(2026, 11, 27)
# A request time near the end of the year: Monday 28 December 2026, 10:00 Singapore.
P8_YEAR_END_NOW: Final[datetime] = datetime(2026, 12, 28, 2, 0, tzinfo=UTC)
# A departure in the next year: Monday 4 January 2027, 10:00 Singapore.
P8_NEXT_YEAR_DEPARTURE: Final[datetime] = datetime(2027, 1, 4, 2, 0, tzinfo=UTC)
# Made-up class thresholds of a made-up forecaster.
P8_THRESHOLDS: Final[tuple[float, float, float]] = (20.0, 40.0, 60.0)
# Made-up detection settings of a made-up detector (not the project's settings).
P8_DETECTION: Final[Mapping[str, Any]] = {
    "model": "madeup-p8-detector",
    "imgsz": 1280,
    "conf": 0.25,
}

# The made-up reference period of a made-up forecaster's scoring block.
_REFERENCE_PERIOD: Final[Mapping[str, str]] = {
    "start": "2026-09-01T00:00:00+00:00",
    "end": "2026-10-01T00:00:00+00:00",
}
_MARKER_NOTES: Final[str] = "made-up marker: the year is loaded"
_PAIRED_METHOD: Final[str] = "paired_estimate"


# ---------------------------------------------------------------------
# Seeded rows
# ---------------------------------------------------------------------
def location_id(session: Session, code: str) -> int:
    """The id of the seeded checkpoint with this code (WOODLANDS 1, TUAS 2, ...)."""
    return int(factories.get_location(session, code).id)


# ---------------------------------------------------------------------
# Holiday calendars
# ---------------------------------------------------------------------
def load_calendar_year(
    session: Session,
    year: int,
    *,
    sg_holidays: Sequence[date] = (),
    my_holidays: Sequence[date] = (),
) -> None:
    """Make the public-holiday calendar of one year "loaded" for SG and MY (MADE-UP rows).

    Per country ONE void marker row on 2 January (a void row loads a year and
    is never a holiday, contract CAL-1), plus one non-void row per given date.
    A Malaysian row is made NOT nationwide (Johor, "MY-01"): every stored MY
    row counts as Johor's calendar (CAL-3).
    """
    for country in ("SG", "MY"):
        factories.make_holiday_record(
            session,
            country_code=country,
            holiday_date=date(year, 1, 2),
            name=f"madeup_p8 marker {country} {year}",
            is_nationwide=True,
            source="manual",
            is_void=True,
            notes=_MARKER_NOTES,
        )
    for day in sg_holidays:
        factories.make_holiday_record(
            session,
            country_code="SG",
            holiday_date=day,
            name=f"madeup_p8 holiday SG {day.isoformat()}",
            is_nationwide=True,
            source="nager_date",
        )
    for day in my_holidays:
        factories.make_holiday_record(
            session,
            country_code="MY",
            holiday_date=day,
            name=f"madeup_p8 holiday MY {day.isoformat()}",
            is_nationwide=False,
            subdivision_codes=["MY-01"],
            source="holidays_library",
        )
    session.flush()


def load_school_year(
    session: Session,
    year: int,
    *,
    country: str,
    periods: Sequence[tuple[date, date]] = (),
    subdivision_code: str = "",
) -> None:
    """Insert MADE-UP school-holiday periods of one country (both dates inclusive).

    Without periods one one-day period on 3 January is written, which starts
    and ends in `year` and so makes that school year loaded (CAL-4).
    """
    spans = list(periods) if periods else [(date(year, 1, 3), date(year, 1, 3))]
    for number, (start, end) in enumerate(spans):
        factories.make_school_holiday_period(
            session,
            country_code=country,
            subdivision_code=subdivision_code,
            name=f"madeup_p8 school {country} {year} {number}",
            start_date=start,
            end_date=end,
        )
    session.flush()


# ---------------------------------------------------------------------
# The historical pattern
# ---------------------------------------------------------------------
def make_pattern_version(
    session: Session, *, training_data_source: str = "real", is_active: bool = True
) -> ModelVersion:
    """Insert a MADE-UP historical_average version (active by default) and flush.

    Only one historical_average version may be active (partial unique index):
    a test that needs two makes the second with is_active=False.
    """
    number = factories.next_number()
    return make_forecaster_version(
        session,
        model_type="historical_average",
        version=f"madeup-p8-ha-{number}",
        training_data_source=training_data_source,
        is_active=is_active,
        is_serving=False,
    )


def add_pattern_cell(
    session: Session,
    *,
    model_version_id: int,
    location_code: str = "WOODLANDS",
    direction: str = "SG_TO_MY",
    day_type: str = "WORKING_DAY",
    hour_of_day: int = 15,
    congestion_level: str = "MODERATE",
    counts: tuple[int, int, int, int] = (10, 30, 15, 5),
    distinct_dates: int = 12,
    is_fallback: bool = False,
    median_wait_minutes: Decimal | None = None,
    wait_sample_count: int = 0,
    wait_is_fallback: bool = False,
) -> HistoricalPattern:
    """Insert one MADE-UP historical_patterns cell and flush.

    counts are (low, moderate, high, severe); sample_count is their sum. The
    stored class must be the most frequent one (ck_historical_patterns_mode),
    which the defaults satisfy (MODERATE). A wait needs wait_sample_count > 0.
    """
    low, moderate, high, severe = counts
    return factories.make_historical_pattern(
        session,
        model_version_id=model_version_id,
        location_id=location_id(session, location_code),
        direction=direction,
        day_type=day_type,
        hour_of_day=hour_of_day,
        congestion_level=congestion_level,
        low_count=low,
        moderate_count=moderate,
        high_count=high,
        severe_count=severe,
        sample_count=low + moderate + high + severe,
        distinct_dates=distinct_dates,
        is_fallback=is_fallback,
        median_wait_minutes=median_wait_minutes,
        wait_sample_count=wait_sample_count,
        wait_is_fallback=wait_is_fallback,
    )


# ---------------------------------------------------------------------
# Stored forecasts
# ---------------------------------------------------------------------
def add_forecast_cycle(
    session: Session,
    *,
    location_code: str,
    direction: str,
    model_version_id: int,
    levels: Mapping[int, str | None],
    waits: Mapping[int, Decimal | None] | None = None,
    generated_at: datetime = P8_GENERATED_AT,
    anchor: datetime = P8_ANCHOR,
    method: str | None = None,
    confidence: str = "MEDIUM",
    data_source: str = "real",
) -> list[PredictionResult]:
    """Insert one MADE-UP forecast cycle: one prediction_results row per key of `levels`.

    levels: horizon minutes -> congestion level (None: a row without a level).
    The horizon 0 key is required, because latest_cycle_rows finds a cycle
    only through its horizon-0 row; every key must be 0, 30, 60 or 120.
    target_time = anchor + horizon. The rows are inserted in horizon order.

    method None (the default): "paired_estimate" for a checkpoint without
    cameras, with the confidence capped at LOW and no wait; else
    "random_forest". A method given by the test is used as it is, with the
    given confidence and waits (so a test can store a MEDIUM paired row, or a
    littles_law row). A synthetic row is always UNAVAILABLE, and a row with
    neither a level nor a wait is UNAVAILABLE (ck_prediction_results_has_output).
    A row without a wait gets the "class only" basis.
    """
    if 0 not in levels:
        raise ValueError("a made-up cycle needs a horizon-0 row (key 0 of levels)")
    for horizon in levels:
        if horizon not in forecast_rules.HORIZON_MINUTES:
            raise ValueError("every horizon must be 0, 30, 60 or 120")
    location = factories.get_location(session, location_code)
    wait_by_horizon: Mapping[int, Decimal | None] = waits or {}
    defaulted = method is None
    row_method = method
    if row_method is None:
        row_method = _PAIRED_METHOD if not location.has_camera_coverage else "random_forest"
    rows: list[PredictionResult] = []
    for horizon in sorted(levels):
        level = levels[horizon]
        wait = wait_by_horizon.get(horizon)
        row_confidence = confidence
        if defaulted and row_method == _PAIRED_METHOD:
            row_confidence = planner_rules.lowest_confidence(confidence, "LOW")
            wait = None
        if data_source == "synthetic" or (level is None and wait is None):
            row_confidence = "UNAVAILABLE"
        if wait is None:
            basis = "class only; made-up basis of a Phase 8 test row"
        else:
            basis = "made-up wait of a Phase 8 test row, not a calibration"
        row = factories.make_prediction_result(
            session,
            location_id=location.id,
            direction=direction,
            generated_at=generated_at,
            target_time=anchor + timedelta(minutes=horizon),
            horizon_minutes=horizon,
            predicted_wait_minutes=wait,
            wait_lower_minutes=None,
            wait_upper_minutes=None,
            congestion_level=level,
            trend=None if horizon == 0 else "stable",
            confidence_level=row_confidence,
            confidence_basis=basis,
            method=row_method,
            model_version_id=model_version_id,
            input_traffic_record_id=None,
            data_source=data_source,
        )
        rows.append(row)
    session.flush()
    return rows


# ---------------------------------------------------------------------
# Forecaster and detector versions for the read-time level
# ---------------------------------------------------------------------
def forecaster_hyperparameters(
    *,
    references: Mapping[str, tuple[float, float]] | None = None,
    thresholds: Mapping[tuple[str, str], tuple[float, float, float]] | None = None,
    detection: Mapping[str, Any] | None = P8_DETECTION,
    weights: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """The MADE-UP hyperparameters object of make_forecaster, in memory (no database).

    weights default to 1/3 each (density, count, spacing), the ml_plan 3 weights.
    """
    reference_block = {
        key: {"n_ref": float(n_ref), "g_ref": float(g_ref)}
        for key, (n_ref, g_ref) in (references or {}).items()
    }
    threshold_block: dict[str, dict[str, list[float]]] = {}
    status_block: list[dict[str, str]] = []
    for (code, direction), values in (thresholds or {}).items():
        threshold_block.setdefault(code, {})[direction] = [float(value) for value in values]
        status_block.append({"location_code": code, "direction": direction, "status": "ok"})
    weight_block = (
        dict(weights)
        if weights is not None
        else {"density": 1 / 3, "count": 1 / 3, "spacing": 1 / 3}
    )
    return {
        "thresholds": {
            "scoring": {
                "weights": weight_block,
                "references": reference_block,
                "provisional_thresholds": threshold_block,
                "reference_period": dict(_REFERENCE_PERIOD),
            },
            "class_threshold_status": status_block,
            "saturation": {"rule": "any_saturated in the latest complete bucket", "cap": "MEDIUM"},
        },
        "detection": None if detection is None else dict(detection),
    }


def make_forecaster(
    session: Session,
    *,
    model_type: str = "random_forest",
    training_data_source: str = "real",
    is_serving: bool = True,
    references: Mapping[str, tuple[float, float]] | None = None,
    thresholds: Mapping[tuple[str, str], tuple[float, float, float]] | None = None,
    detection: Mapping[str, Any] | None = P8_DETECTION,
) -> ModelVersion:
    """Insert a MADE-UP forecaster row with a Phase 7 shaped hyperparameters block and flush.

    references: region key "<camera>/<name>" -> (n_ref, g_ref).
    thresholds: (location_code, direction) -> (t1, t2, t3).
    The block is {"thresholds": {"scoring": {...}, "class_threshold_status":
    [...], "saturation": {...}}, "detection": detection} (Phase 7 C7-17), so
    scoring.parse_scoring(hyperparameters["thresholds"]) reads it. A serving
    row is also active (ck_model_versions_serving_is_active).
    """
    hyperparameters = forecaster_hyperparameters(
        references=references, thresholds=thresholds, detection=detection
    )
    number = factories.next_number()
    return make_forecaster_version(
        session,
        model_type=model_type,
        version=f"madeup-p8-{model_type.replace('_', '-')}-{number}",
        training_data_source=training_data_source,
        is_active=is_serving,
        is_serving=is_serving,
        hyperparameters=hyperparameters,
    )


def make_detector(
    session: Session, *, detection: Mapping[str, Any] | None = P8_DETECTION
) -> ModelVersion:
    """Insert a MADE-UP detector version (not active) and flush.

    Its hyperparameters are {"detection": detection}, or {} when detection is None.
    """
    number = factories.next_number()
    hyperparameters: dict[str, Any] = {} if detection is None else {"detection": dict(detection)}
    return factories.make_model_version(
        session,
        model_type="detector",
        version=f"madeup-p8-detector-{number}",
        artifact_path=f"detector/madeup-p8-detector-{number}",
        framework="ultralytics",
        training_data_source="real",
        hyperparameters=hyperparameters,
        metrics={},
    )


# ---------------------------------------------------------------------
# Regions and traffic records
# ---------------------------------------------------------------------
def add_level_region(
    session: Session,
    *,
    camera_source_id: str,
    name: str,
    direction: str,
    confirmed: bool = True,
    active: bool = True,
) -> CameraRegion:
    """Insert a MADE-UP region on this seeded camera ("2701" ... "4713") and flush.

    The region is evidence for the checkpoint its camera stands at. Its
    reference key is f"{camera_source_id}/{name}".
    """
    camera = factories.get_camera(session, camera_source_id)
    return factories.make_camera_region(
        session,
        camera_id=camera.id,
        location_id=camera.location_id,
        name=name,
        direction=direction,
        is_confirmed=confirmed,
        is_active=active,
    )


def add_level_row(
    session: Session,
    *,
    region: CameraRegion,
    observed_at: datetime,
    detector_id: int | None,
    total: int,
    density: float,
    spacing: float | None,
    width: int = 1920,
    height: int = 1080,
    data_source: str = "real",
) -> TrafficRecord:
    """Insert one MADE-UP traffic_records row of this region and flush.

    total cars (the other classes 0). A real row needs a detector version id
    and gets a frame of the region's camera captured at observed_at with this
    size; a frame that already exists for that camera and time is reused
    (one frame, several regions or detector versions), and its size must be
    the one asked. A synthetic row has no frame and no detector version;
    its observed_at should be a bucket start. The stored score stays NULL.
    """
    if observed_at.tzinfo is None:
        raise ValueError("observed_at must carry a time zone (use UTC)")
    image_id: int | None = None
    if data_source == "real":
        if detector_id is None:
            raise ValueError("a real made-up row needs a detector version id")
        image = session.execute(
            select(TrafficImage).where(
                TrafficImage.camera_id == region.camera_id,
                TrafficImage.captured_at == observed_at,
            )
        ).scalar_one_or_none()
        if image is None:
            image = factories.make_traffic_image(
                session,
                camera_id=region.camera_id,
                captured_at=observed_at,
                width=width,
                height=height,
            )
        elif (image.width, image.height) != (width, height):
            raise ValueError("a frame of this camera and time exists with another size")
        image_id = int(image.id)
    else:
        detector_id = None
    return factories.make_traffic_record(
        session,
        camera_region_id=region.id,
        image_id=image_id,
        detector_model_version_id=detector_id,
        observed_at=observed_at,
        car_count=total,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        total_vehicle_count=total,
        vehicle_density=density,
        median_spacing=spacing,
        data_source=data_source,
    )


def score_of(
    *, total: int, density: float, spacing: float | None, n_ref: float, g_ref: float
) -> float:
    """The ml_plan 3 score with equal weights, written out again for hand checks (0 to 100).

    score = 100 * (density + min(1, total / n_ref) + s) / 3, where s is 0
    without a spacing, else 1 - min(1, spacing / g_ref); clipped to 0..100.
    """
    count_part = min(1.0, total / n_ref)
    spacing_part = 0.0 if spacing is None else 1.0 - min(1.0, spacing / g_ref)
    value = 100.0 * (density / 3 + count_part / 3 + spacing_part / 3)
    return min(100.0, max(0.0, value))


# ---------------------------------------------------------------------
# Requests, statement counting and settings
# ---------------------------------------------------------------------
def plan_body(**fields: Any) -> dict[str, Any]:
    """A POST /planner/recommend body: direction SG_TO_MY unless given, plus the fields."""
    return {"direction": "SG_TO_MY", **fields}


@contextmanager
def count_statements(session: Session) -> Iterator[list[str]]:
    """Record the text of every SQL statement the session's connection runs (TST8-8).

    Use: "with count_statements(db_session) as statements: ..."; afterwards
    `statements` holds the statements in order. A test looks only at the ones
    whose text names model_versions or historical_patterns.
    """
    connection = session.connection()
    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(connection, "before_cursor_execute", record)


def statements_naming(statements: Sequence[str], table: str) -> list[str]:
    """The recorded statements whose text names this table (a helper of TST8-8)."""
    return [statement for statement in statements if table in statement]


def planner_test_settings() -> Settings:
    """Settings of a test API (database mode "test", stamp "real"); no .env file is read."""
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        app_env="test",
        predictions_max_age_seconds=900,
        traffic_current_max_age_seconds=900,
    )


def planner_demo_settings() -> Settings:
    """Settings of an API in demonstration mode (database mode "demo", stamp "synthetic")."""
    return make_demo_api_settings()
