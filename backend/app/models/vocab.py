"""Closed value lists ("vocabularies") used by the CHECK constraints of the models.

Each tuple below is one row of the table in docs/database_design.md,
section 2, with the same values in the same order and the same letter case.
The database stores these values as plain text (VARCHAR plus a CHECK), not as
PostgreSQL ENUM types, so adding a value later is a small migration.

Keeping the lists here, in one place, means a model, a Pydantic schema and a
test can all import the same tuple and cannot drift apart. Changing a tuple
does NOT change an existing database: the CHECK that uses it must also be
dropped and re-created in a new Alembic migration.

Status: written without being run. The Phase 2 tests are its first check.
"""

from collections.abc import Iterable

# --- Used by several tables ------------------------------------------
DIRECTIONS: tuple[str, ...] = ("SG_TO_MY", "MY_TO_SG")
CONGESTION_LEVELS: tuple[str, ...] = ("LOW", "MODERATE", "HIGH", "SEVERE")
CONFIDENCE_LEVELS: tuple[str, ...] = ("HIGH", "MEDIUM", "LOW", "UNAVAILABLE")
DATA_SOURCES: tuple[str, ...] = ("real", "synthetic")

# --- Identity and personalisation ------------------------------------
ROLES: tuple[str, ...] = ("user", "field_surveyor", "admin")
COMMUTER_TYPES: tuple[str, ...] = (
    "daily_commuter",
    "frequent_traveller",
    "occasional_traveller",
    "tourist",
)
USUAL_TRAVEL_PERIODS: tuple[str, ...] = ("night", "morning", "afternoon", "evening", "varies")

# --- Ground truth ----------------------------------------------------
# The two travel-mode lists differ on purpose: one waiting time belongs to one
# vehicle, whose mode may be something else ("other"); a throughput count
# covers one mode or every vehicle ("mixed").
WAIT_TRAVEL_MODES: tuple[str, ...] = ("car", "motorcycle", "bus", "other")
THROUGHPUT_TRAVEL_MODES: tuple[str, ...] = ("car", "motorcycle", "bus", "mixed")
WAIT_SOURCES: tuple[str, ...] = ("field_timing", "user_report", "synthetic")
THROUGHPUT_SOURCES: tuple[str, ...] = ("field_count",)
QUALITY_STATUSES: tuple[str, ...] = ("pending", "accepted", "flagged", "rejected")

# --- Collected data --------------------------------------------------
IMAGE_STATUSES: tuple[str, ...] = ("pending", "processed", "duplicate", "invalid", "expired")
API_SOURCES: tuple[str, ...] = (
    "lta_datamall",
    "datagovsg",
    "open_meteo",
    "open_meteo_archive",
    "nager_date",
    "holidays_library",
    "school_calendar_csv",
)
JOB_NAMES: tuple[str, ...] = (
    "collect_images",
    "sync_weather",
    "sync_holidays",
    "backfill_images",
    "backfill_weather",
)
LOG_STATUSES: tuple[str, ...] = ("running", "success", "partial", "failed")
WEATHER_SOURCES: tuple[str, ...] = ("open_meteo", "open_meteo_archive")

# --- Reference data --------------------------------------------------
HOLIDAY_SOURCES: tuple[str, ...] = (
    "nager_date",
    "holidays_library",
    "manual",
    "sunday_in_lieu_rule",
)
CROSSINGS: tuple[str, ...] = ("CAUSEWAY", "SECOND_LINK")
COUNTRY_CODES: tuple[str, ...] = ("SG", "MY")
AREA_CODES: tuple[str, ...] = ("SG", "JB")

# --- Model registry and outputs --------------------------------------
MODEL_TYPES: tuple[str, ...] = (
    "detector",
    "historical_average",
    "random_forest",
    "lstm",
    "paired_estimate",
    "littles_law",
)
FRAMEWORKS: tuple[str, ...] = ("ultralytics", "onnxruntime", "pytorch", "sklearn", "none")
PREDICTION_METHODS: tuple[str, ...] = (
    "lstm",
    "random_forest",
    "historical_average",
    "littles_law",
    "paired_estimate",
)
TRENDS: tuple[str, ...] = ("increasing", "stable", "decreasing")
ESTIMATE_BASES: tuple[str, ...] = ("forecast", "historical_pattern")
DAY_TYPES: tuple[str, ...] = ("WORKING_DAY", "SATURDAY", "SUNDAY", "PUBLIC_HOLIDAY")
# Forecast horizons in minutes. 0 means "now". Integers, stored as SMALLINT.
HORIZON_MINUTES: tuple[int, ...] = (0, 30, 60, 120)


def _sql_literal(value: str | int) -> str:
    """Write one Python value as an SQL literal: text in single quotes, an integer as it is."""
    # bool is a kind of int in Python; True would silently become "True".
    if isinstance(value, bool):
        raise TypeError("sql_in() accepts text and whole numbers only, not True or False")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        # A single quote inside SQL text is written twice. No value above
        # contains one; this keeps the helper correct if one ever does.
        return "'" + value.replace("'", "''") + "'"
    raise TypeError(f"sql_in() accepts text and whole numbers only, not {type(value).__name__}")


def sql_in(column: str, values: Iterable[str | int]) -> str:
    """Build the text of a vocabulary CHECK, for example "role IN ('user', 'admin')".

    A model writes CheckConstraint(sql_in("role", ROLES), name="role"), so the
    allowed values are typed once, in this file. The result is fixed text made
    from the constants above. It is never built from user input, which is why
    plain string building is safe here.
    """
    items = [_sql_literal(value) for value in values]
    if not items:
        raise ValueError(f"sql_in() needs at least one value for the column '{column}'")
    return f"{column} IN ({', '.join(items)})"
