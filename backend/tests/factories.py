"""Test factories: one small function per table that inserts one valid row.

A database test usually needs a few ordinary rows before it can try the one
thing it is about. Writing those rows out in every test would bury that one
thing, so each function here inserts a row that satisfies every constraint of
docs/database_design.md and returns it.

How every factory works:

- The first argument is the session (normally the "db_session" fixture). Every
  other argument is a column value given by name, and it replaces the default:
      make_user(db_session, role="admin")
- The row is added and flushed. "Flush" sends the INSERT to PostgreSQL at once,
  so the id is known and a broken constraint raises at this call, where a test
  can catch it. Nothing is committed; the test decides that.
- A parent row that was not given is created (a user, a model version, ...) or
  fetched from the seed (a checkpoint, a camera). The four checkpoints and six
  cameras come from database/seed.sql and are never created here: use
  get_location() and get_camera().

Passing None for a column: SQLAlchemy leaves a None value out of the INSERT
when the column has a database default, so the default is used; for a column
with no default it sends NULL. To force a real NULL into a column that has a
default, pass sqlalchemy.null() instead of None.

Status: written without being run. The Phase 2 tests are its first check.
"""

import hashlib
import itertools
import math
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    ApiCollectionLog,
    Camera,
    CameraRegion,
    HistoricalPattern,
    HolidayRecord,
    Location,
    ModelVersion,
    NotificationSetting,
    PredictionResult,
    RefreshToken,
    SchoolHolidayPeriod,
    ThroughputObservation,
    TrafficImage,
    TrafficRecord,
    TravelPlan,
    User,
    UserPreference,
    WaitObservation,
    WeatherRecord,
)
from app.models.vocab import DATA_SOURCES, MODEL_TYPES

# Seeded rows the factories use when a test does not name its own.
DEFAULT_LOCATION_CODE: str = "WOODLANDS"
DEFAULT_CAMERA_ID: str = "2701"
DEFAULT_DIRECTION: str = "SG_TO_MY"

# Every generated timestamp is this moment plus a multiple of five minutes, so
# it is a whole second (the clearance check compares to the second) and also
# the start of a 5-minute bucket (what a synthetic traffic row stores).
BASE_TIME: datetime = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)
BASE_DATE: date = date(2026, 1, 1)

# Not a password and not a real hash: only a text that fills the column.
FAKE_PASSWORD_HASH: str = "not-a-real-hash-for-tests-only"

# A framework that fits each model type, so a factory row looks sensible. This
# is a default for tests only. The specification deliberately has no CHECK
# pairing the two columns; the real mapping belongs to the model registry code.
_DEFAULT_FRAMEWORKS: dict[str, str] = {
    "detector": "ultralytics",
    "historical_average": "none",
    "random_forest": "sklearn",
    "lstm": "pytorch",
    "paired_estimate": "none",
    "littles_law": "none",
}

# One counter for the whole test run. Each call gives the next whole number,
# which the factories put into names and timestamps so that two rows never
# collide on a unique constraint by accident.
_numbers = itertools.count(1)


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def next_number() -> int:
    """Return a whole number that no earlier call in this test run returned."""
    return next(_numbers)


def unique_timestamp() -> datetime:
    """Return a UTC timestamp, on a 5-minute boundary, that no earlier call returned."""
    return BASE_TIME + timedelta(minutes=5 * next_number())


def new_token_hash() -> str:
    """Return a fresh refresh-token hash: 64 lower-case hex characters.

    Built exactly as the specification says the API builds it: SHA-256 of a
    random URL-safe token. The raw token is thrown away at once.
    """
    raw_token = secrets.token_urlsafe(32)
    return hashlib.sha256(raw_token.encode("ascii")).hexdigest()


def wait_minutes_between(observed_at: datetime, cleared_at: datetime) -> Decimal:
    """Return the waiting time of a field timing: seconds between the two times, over 60.

    Rounded to 2 decimals, which is what wait_minutes stores and what
    ck_wait_observations_cleared_consistent accepts (tolerance 0.01 minute).
    """
    seconds = Decimal(str((cleared_at - observed_at).total_seconds()))
    return (seconds / Decimal(60)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _sum_of_counts(*counts: Any) -> int:
    """Add up the counts that are whole numbers and leave out anything else.

    A test of NOT NULL passes None for one count. Leaving it out of the sum
    keeps the total valid, so PostgreSQL complains about that one column only.
    """
    return sum(count for count in counts if isinstance(count, int))


def _save(session: Session, row: Any) -> None:
    """Add the row and send its INSERT now, so a constraint error is raised here."""
    session.add(row)
    session.flush()


# ---------------------------------------------------------------------
# Seeded reference rows: fetched, never created
# ---------------------------------------------------------------------
def get_location(session: Session, code: str = DEFAULT_LOCATION_CODE) -> Location:
    """Return the seeded checkpoint with this code (WOODLANDS, TUAS, JB_CIQ, SECOND_LINK)."""
    return session.execute(select(Location).where(Location.code == code)).scalar_one()


def get_camera(session: Session, source_camera_id: str = DEFAULT_CAMERA_ID) -> Camera:
    """Return the seeded camera with this LTA camera id (for example "2701")."""
    statement = select(Camera).where(Camera.source_camera_id == source_camera_id)
    return session.execute(statement).scalar_one()


# ---------------------------------------------------------------------
# Identity and personalisation
# ---------------------------------------------------------------------
def make_user(session: Session, **overrides: Any) -> User:
    """Insert a registered user: unique lower-case email, a stand-in password hash.

    The role is left to its database default ("user"). For a surveyor or an
    admin pass role="field_surveyor" or role="admin".
    """
    number = next_number()
    values: dict[str, Any] = {
        "email": f"user{number}@example.com",
        "password_hash": FAKE_PASSWORD_HASH,
        "display_name": f"Test User {number}",
        "is_guest": False,
    }
    values.update(overrides)
    row = User(**values)
    _save(session, row)
    return row


def make_guest(session: Session, **overrides: Any) -> User:
    """Insert a guest: is_guest = true, no email and no password hash."""
    values: dict[str, Any] = {"is_guest": True}
    values.update(overrides)
    row = User(**values)
    _save(session, row)
    return row


def make_user_preference(session: Session, **overrides: Any) -> UserPreference:
    """Insert the onboarding answers of a (new) user."""
    if "user_id" not in overrides:
        overrides["user_id"] = make_user(session).id
    values: dict[str, Any] = {
        "commuter_type": "daily_commuter",
        "usual_direction": DEFAULT_DIRECTION,
        "preferred_location_id": get_location(session).id,
        "usual_travel_period": "morning",
        "onboarding_completed": True,
    }
    values.update(overrides)
    row = UserPreference(**values)
    _save(session, row)
    return row


def make_notification_setting(session: Session, **overrides: Any) -> NotificationSetting:
    """Insert the notification settings of a (new) user, every alert left switched off."""
    if "user_id" not in overrides:
        overrides["user_id"] = make_user(session).id
    row = NotificationSetting(**overrides)
    _save(session, row)
    return row


def make_refresh_token(session: Session, **overrides: Any) -> RefreshToken:
    """Insert an unused, unexpired refresh token of a (new) user, in a family of its own."""
    if "user_id" not in overrides:
        overrides["user_id"] = make_user(session).id
    # One Python timestamp for both columns, as the API does it, so
    # expires_at > created_at can never fail because two clocks differ.
    created_at = overrides.get("created_at", datetime.now(UTC))
    values: dict[str, Any] = {
        "family_id": uuid.uuid4(),
        "token_hash": new_token_hash(),
        "created_at": created_at,
    }
    if "expires_at" not in overrides and isinstance(created_at, datetime):
        values["expires_at"] = created_at + timedelta(days=60)
    values.update(overrides)
    row = RefreshToken(**values)
    _save(session, row)
    return row


def make_travel_plan(session: Session, **overrides: Any) -> TravelPlan:
    """Insert a stored planner answer. By default: a forecast-based plan for Woodlands.

    The defaults follow the honesty rules of the specification, so the row is
    valid for whatever estimate_basis and method the test chooses:
    - a pattern answer (estimate_basis="historical_pattern") or a paired
      estimate (method="paired_estimate") gets confidence LOW, anything else MEDIUM;
    - a paired pattern answer gets no waiting time.
    "alternatives" is built as one element that repeats the recommended option.
    """
    estimate_basis = overrides.get("estimate_basis", "forecast")
    method = overrides.get("method", "historical_average")

    if "user_id" not in overrides:
        overrides["user_id"] = make_user(session).id
    if "model_version_id" not in overrides:
        # The version has the type the method names. A method outside the list
        # (a test of the method CHECK) still gets a valid parent row, so the
        # error comes from travel_plans and not from model_versions.
        model_type = method if method in MODEL_TYPES else "historical_average"
        overrides["model_version_id"] = make_model_version(session, model_type=model_type).id

    is_pattern = estimate_basis == "historical_pattern"
    is_paired = method == "paired_estimate"
    planned_departure_at = overrides.get("planned_departure_at", unique_timestamp())
    values: dict[str, Any] = {
        "direction": DEFAULT_DIRECTION,
        "planned_departure_at": planned_departure_at,
        "recommended_location_id": get_location(session).id,
        "recommended_departure_at": planned_departure_at,
        "predicted_wait_minutes": None if (is_pattern and is_paired) else Decimal("25.0"),
        "congestion_level": "MODERATE",
        "confidence_level": "LOW" if (is_pattern or is_paired) else "MEDIUM",
        "estimate_basis": estimate_basis,
        "method": method,
        "explanation": "Test plan: Woodlands is expected to be moderately busy at this time.",
    }
    values.update(overrides)

    if "alternatives" not in values:
        # A test of NOT NULL may pass recommended_location_id=None; there is
        # then no checkpoint to look up.
        location = None
        if values["recommended_location_id"] is not None:
            location = session.get(Location, values["recommended_location_id"])
        departure = values["recommended_departure_at"]
        wait = values["predicted_wait_minutes"]
        # Only plain JSON types may go into a JSONB column: a Decimal becomes a
        # float and a datetime becomes ISO 8601 text (specification, 1.2). NaN
        # is not valid JSON, so anything that is not a finite number becomes null.
        is_finite_number = isinstance(wait, (int, float, Decimal)) and math.isfinite(wait)
        values["alternatives"] = [
            {
                "location_code": location.code if location is not None else "UNKNOWN",
                "departure_at": departure.isoformat() if isinstance(departure, datetime) else None,
                "is_recommended": True,
                "estimate_basis": values["estimate_basis"],
                "method": values["method"],
                "model_version_id": values["model_version_id"],
                "confidence_level": values["confidence_level"],
                "congestion_level": values["congestion_level"],
                "predicted_wait_minutes": float(wait) if is_finite_number else None,
            }
        ]

    row = TravelPlan(**values)
    _save(session, row)
    return row


# ---------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------
def make_camera_region(session: Session, **overrides: Any) -> CameraRegion:
    """Insert an active, unconfirmed region on camera 2701 (or on camera_id=...).

    The region is evidence for the checkpoint its camera stands at, direction
    SG_TO_MY, with a square polygon and a lane axis down its middle.
    """
    if "camera_id" not in overrides:
        overrides["camera_id"] = get_camera(session).id
    camera = None
    if overrides["camera_id"] is not None:
        camera = session.get(Camera, overrides["camera_id"])
    values: dict[str, Any] = {
        "name": f"test_region_{next_number()}",
        "location_id": camera.location_id if camera is not None else get_location(session).id,
        "direction": DEFAULT_DIRECTION,
        # Normalised image coordinates (0 to 1): at least 3 points for the
        # polygon, exactly 2 for the lane axis, upstream point first.
        "polygon": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
        "lane_axis": [[0.5, 0.1], [0.5, 0.9]],
    }
    values.update(overrides)
    row = CameraRegion(**values)
    _save(session, row)
    return row


def make_holiday_record(session: Session, **overrides: Any) -> HolidayRecord:
    """Insert a nationwide Singapore holiday on a date no other factory row uses."""
    number = next_number()
    values: dict[str, Any] = {
        "country_code": "SG",
        "holiday_date": BASE_DATE + timedelta(days=number),
        "name": f"Test Holiday {number}",
        "is_nationwide": True,
        # A fetched source: such a row needs no notes (a "manual" row does).
        "source": "nager_date",
    }
    values.update(overrides)
    row = HolidayRecord(**values)
    _save(session, row)
    return row


def make_school_holiday_period(session: Session, **overrides: Any) -> SchoolHolidayPeriod:
    """Insert a one-week, country-wide Singapore school holiday."""
    number = next_number()
    start_date = overrides.get("start_date", BASE_DATE + timedelta(days=number))
    values: dict[str, Any] = {
        "country_code": "SG",
        "name": f"Test school holiday {number}",
        "start_date": start_date,
        "source_url": "https://example.com/school-calendar",
    }
    if "end_date" not in overrides and isinstance(start_date, date):
        values["end_date"] = start_date + timedelta(days=6)
    values.update(overrides)
    row = SchoolHolidayPeriod(**values)
    _save(session, row)
    return row


# ---------------------------------------------------------------------
# Model registry
# ---------------------------------------------------------------------
def make_model_version(session: Session, **overrides: Any) -> ModelVersion:
    """Insert a registered model version: a detector trained on real data, not active.

    Both flags are left to their database default (false), which is how a
    version is registered. A serving forecaster must be active and of a
    forecaster type:
        make_model_version(db_session, model_type="lstm", is_active=True, is_serving=True)
    """
    number = next_number()
    model_type = overrides.get("model_type", "detector")
    values: dict[str, Any] = {
        "model_type": model_type,
        "version": f"test-{number}",
        # Relative to MODEL_DIR, never an absolute path.
        "artifact_path": f"{model_type}/test-{number}",
        "framework": _DEFAULT_FRAMEWORKS.get(model_type, "none"),
        "training_data_source": "real",
    }
    values.update(overrides)
    row = ModelVersion(**values)
    _save(session, row)
    return row


def make_historical_pattern(session: Session, **overrides: Any) -> HistoricalPattern:
    """Insert one pattern cell: Woodlands, SG_TO_MY, WORKING_DAY, hour 8, class MODERATE.

    Without model_version_id a new historical_average version is created, so
    two default calls never collide on the cell. Two calls with the SAME
    model_version_id and no other change do collide: that is the duplicate
    cell uq_historical_patterns_cell refuses.
    There is no waiting time by default (median NULL, label count 0).
    """
    if "model_version_id" not in overrides:
        version = make_model_version(session, model_type="historical_average")
        overrides["model_version_id"] = version.id
    values: dict[str, Any] = {
        "location_id": get_location(session).id,
        "direction": DEFAULT_DIRECTION,
        "day_type": "WORKING_DAY",
        "hour_of_day": 8,
        # MODERATE has the highest count, as ck_historical_patterns_mode requires.
        "congestion_level": "MODERATE",
        "low_count": 10,
        "moderate_count": 30,
        "high_count": 15,
        "severe_count": 5,
        "distinct_dates": 12,
    }
    values.update(overrides)
    if "sample_count" not in values:
        # sample_count must be the sum of the four class counts.
        values["sample_count"] = _sum_of_counts(
            values["low_count"],
            values["moderate_count"],
            values["high_count"],
            values["severe_count"],
        )
    row = HistoricalPattern(**values)
    _save(session, row)
    return row


# ---------------------------------------------------------------------
# Collected data
# ---------------------------------------------------------------------
def make_collection_log(session: Session, **overrides: Any) -> ApiCollectionLog:
    """Insert a collector log row as the worker first writes it: status "running".

    started_at and status come from the database defaults and finished_at is
    NULL. For a closed row pass both parts, for example
        make_collection_log(db_session, status="success", finished_at=func.now())
    """
    values: dict[str, Any] = {
        "source": "datagovsg",
        "job_name": "collect_images",
    }
    values.update(overrides)
    row = ApiCollectionLog(**values)
    _save(session, row)
    return row


def make_traffic_image(session: Session, **overrides: Any) -> TrafficImage:
    """Insert the metadata of one stored, not yet analysed frame of camera 2701.

    Status "pending" comes from the database default; a pending image needs a
    storage_path and known dimensions, so both are filled in.
    """
    number = next_number()
    if "camera_id" not in overrides:
        overrides["camera_id"] = get_camera(session).id
    values: dict[str, Any] = {
        "captured_at": unique_timestamp(),
        # No query string: the real links expire and may carry a signature.
        "source_url": f"https://example.com/traffic-images/frame-{number}.jpg",
        # A key relative to IMAGE_STORAGE_DIR, never an absolute path.
        "storage_path": f"tests/frame-{number}.jpg",
        # MD5 is used here only to produce 32 lower-case hex characters, which
        # is what usedforsecurity=False tells Python.
        "content_md5": hashlib.md5(
            f"frame-{number}".encode("ascii"), usedforsecurity=False
        ).hexdigest(),
        "width": 1920,
        "height": 1080,
        "file_size_bytes": 150_000,
    }
    values.update(overrides)
    row = TrafficImage(**values)
    _save(session, row)
    return row


def make_traffic_record(session: Session, **overrides: Any) -> TrafficRecord:
    """Insert the features of one region of one image: a REAL row by default.

    What is created when it is not given:
    - camera_region_id: a new region (make_camera_region);
    - image_id: a new image of the region's camera, and observed_at is that
      image's captured_at, as the specification requires for a real row;
    - detector_model_version_id: a new detector version.
    location_id and direction are copied from the region, total_vehicle_count
    is the sum of the four class counts.

    For a synthetic row pass data_source="synthetic": no image and no detector
    version are created, and observed_at is the start of a 5-minute bucket.
    """
    data_source = overrides.get("data_source", "real")
    is_synthetic = data_source == "synthetic"

    if "camera_region_id" not in overrides:
        overrides["camera_region_id"] = make_camera_region(session).id
    region = None
    if overrides["camera_region_id"] is not None:
        region = session.get(CameraRegion, overrides["camera_region_id"])

    if "image_id" not in overrides:
        if is_synthetic:
            overrides["image_id"] = None
        elif region is not None:
            overrides["image_id"] = make_traffic_image(session, camera_id=region.camera_id).id
        else:
            overrides["image_id"] = make_traffic_image(session).id
    image = None
    if overrides["image_id"] is not None:
        image = session.get(TrafficImage, overrides["image_id"])

    if "detector_model_version_id" not in overrides:
        if is_synthetic:
            overrides["detector_model_version_id"] = None
        else:
            detector = make_model_version(session, model_type="detector")
            overrides["detector_model_version_id"] = detector.id

    values: dict[str, Any] = {
        "location_id": region.location_id if region is not None else get_location(session).id,
        "direction": region.direction if region is not None else DEFAULT_DIRECTION,
        "observed_at": image.captured_at if image is not None else unique_timestamp(),
        "car_count": 5,
        "motorcycle_count": 2,
        "bus_count": 1,
        "heavy_vehicle_count": 1,
        "vehicle_density": 0.25,
        "median_spacing": 0.1,
        # congestion_score stays NULL: no reference values exist in a test.
        "is_saturated": False,
        "mean_detection_confidence": 0.8,
        # detections stays None, stored as SQL NULL: "boxes not kept".
        "inference_ms": 25.0,
        "data_source": data_source,
    }
    values.update(overrides)
    if "total_vehicle_count" not in values:
        values["total_vehicle_count"] = _sum_of_counts(
            values["car_count"],
            values["motorcycle_count"],
            values["bus_count"],
            values["heavy_vehicle_count"],
        )
    row = TrafficRecord(**values)
    _save(session, row)
    return row


def make_weather_record(session: Session, **overrides: Any) -> WeatherRecord:
    """Insert one live Open-Meteo value set for Singapore at a time no other row uses."""
    values: dict[str, Any] = {
        "area_code": "SG",
        "valid_at": unique_timestamp(),
        # 900 seconds is the interval seen with a live row.
        "interval_seconds": 900,
        "temperature_c": 28.5,
        "rainfall_mm": 0.0,
        "precipitation_mm": 0.0,
        "relative_humidity_pct": 80.0,
        "wind_speed_kmh": 10.0,
        "weather_code": 3,
        "source": "open_meteo",
    }
    values.update(overrides)
    row = WeatherRecord(**values)
    _save(session, row)
    return row


# ---------------------------------------------------------------------
# Ground truth
# ---------------------------------------------------------------------
def make_wait_observation(session: Session, **overrides: Any) -> WaitObservation:
    """Insert one measured waiting time at Woodlands: a FIELD TIMING by default.

    What the defaults are depends on "source", because the constraints do:
    - "field_timing" (default): recorded by a new field_surveyor user;
      cleared_at is 12 min 30 s after observed_at and wait_minutes is computed
      from the two times (12.50), so the clearance check holds. If the test
      passes its own cleared_at, wait_minutes is computed from it.
    - "user_report": recorded by a new ordinary user; no cleared_at; wait 12.50.
    - "synthetic": exactly the generator loader's values: no user, no
      cleared_at, quality_status "accepted", quality_notes "generated".
    quality_status is otherwise left to its database default ("pending").
    """
    source = overrides.get("source", "field_timing")
    observed_at = overrides.get("observed_at", unique_timestamp())
    values: dict[str, Any] = {
        "location_id": get_location(session).id,
        "direction": DEFAULT_DIRECTION,
        "travel_mode": "car",
        "observed_at": observed_at,
        "wait_minutes": Decimal("12.50"),
        "source": source,
    }

    if source == "field_timing":
        if "cleared_at" in overrides:
            cleared_at = overrides["cleared_at"]
        elif isinstance(observed_at, datetime):
            cleared_at = observed_at + timedelta(minutes=12, seconds=30)
        else:
            cleared_at = None
        values["cleared_at"] = cleared_at
        if isinstance(observed_at, datetime) and isinstance(cleared_at, datetime):
            values["wait_minutes"] = wait_minutes_between(observed_at, cleared_at)
        if "user_id" not in overrides:
            overrides["user_id"] = make_user(session, role="field_surveyor").id
    elif source == "synthetic":
        values["quality_status"] = "accepted"
        values["quality_notes"] = "generated"
    elif "user_id" not in overrides:
        overrides["user_id"] = make_user(session).id

    values.update(overrides)
    row = WaitObservation(**values)
    _save(session, row)
    return row


def make_throughput_observation(session: Session, **overrides: Any) -> ThroughputObservation:
    """Insert one field count at Woodlands: 42 cars past the line in 10 minutes."""
    values: dict[str, Any] = {
        "location_id": get_location(session).id,
        "direction": DEFAULT_DIRECTION,
        "travel_mode": "car",
        "observed_at": unique_timestamp(),
        "vehicles_counted": 42,
        "period_seconds": 600,
    }
    values.update(overrides)
    row = ThroughputObservation(**values)
    _save(session, row)
    return row


# ---------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------
def make_prediction_result(session: Session, **overrides: Any) -> PredictionResult:
    """Insert one stored forecast: Woodlands, 30 minutes ahead, 25.0 minutes, MODERATE.

    The defaults adapt to what the test chooses, so the row stays valid:
    - the model version (when not given) has the type the method names and the
      same data source as the row;
    - confidence_level is UNAVAILABLE for data_source="synthetic", LOW for
      method="paired_estimate", otherwise MEDIUM;
    - the interval 18.0 to 33.0 belongs to the default waiting time only. A
      test that passes its own predicted_wait_minutes (a number or None) gets
      no interval unless it passes one; with None, confidence_basis begins
      with "class only", as the specification words it;
    - trend is NULL at horizon 0.
    input_traffic_record_id is left NULL.
    """
    method = overrides.get("method", "historical_average")
    data_source = overrides.get("data_source", "real")
    horizon_minutes = overrides.get("horizon_minutes", 30)
    generated_at = overrides.get("generated_at", unique_timestamp())

    if "model_version_id" not in overrides:
        # Values outside the lists (a test of a vocabulary CHECK) still get a
        # valid parent row, so the error comes from prediction_results.
        version = make_model_version(
            session,
            model_type=method if method in MODEL_TYPES else "historical_average",
            training_data_source=data_source if data_source in DATA_SOURCES else "real",
        )
        overrides["model_version_id"] = version.id

    if data_source == "synthetic":
        confidence_level = "UNAVAILABLE"
    elif method == "paired_estimate":
        confidence_level = "LOW"
    else:
        confidence_level = "MEDIUM"

    values: dict[str, Any] = {
        "location_id": get_location(session).id,
        "direction": DEFAULT_DIRECTION,
        "generated_at": generated_at,
        "horizon_minutes": horizon_minutes,
        "congestion_level": "MODERATE",
        "trend": None if horizon_minutes == 0 else "stable",
        "confidence_level": confidence_level,
        "confidence_basis": "test interval, not taken from a real calibration",
        "method": method,
        "data_source": data_source,
    }
    if isinstance(generated_at, datetime) and isinstance(horizon_minutes, int):
        values["target_time"] = generated_at + timedelta(minutes=horizon_minutes)
    else:
        values["target_time"] = unique_timestamp()

    if "predicted_wait_minutes" not in overrides:
        values["predicted_wait_minutes"] = Decimal("25.0")
        values["wait_lower_minutes"] = Decimal("18.0")
        values["wait_upper_minutes"] = Decimal("33.0")
    elif overrides["predicted_wait_minutes"] is None:
        values["confidence_basis"] = "class only: test forecast without a waiting time"

    values.update(overrides)
    row = PredictionResult(**values)
    _save(session, row)
    return row
