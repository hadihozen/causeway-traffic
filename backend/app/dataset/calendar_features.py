"""Weather, holiday, school-holiday and calendar columns of the bucket table (BLD-17 to BLD-21).

None of these columns depends on the cameras, so they are filled for missing
camera buckets too. Two rules matter most:

- Weather is joined "as of" the bucket start, on the END of each weather row's
  slot: a row covers [valid_at, valid_at + interval_seconds) and is usable only
  from valid_at + interval_seconds on. So a bucket never gets a row whose slot
  had not ended at the bucket start, and therefore never rain that fell later.
  A row older than WEATHER_MAX_AGE_SECONDS (counted from the end of its slot) is
  not used; the bucket is then marked weather_missing = 1.
- A holiday or school flag is EMPTY (never 0) for a calendar year whose
  calendar is not loaded in the database, and its "missing" mask is then 1.

"Local" always means Singapore time. This module also holds the ONE text
format of every time written to a file: YYYY-MM-DDTHH:MM:SSZ (UTC).
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Final

import numpy as np
import pandas as pd

from app.ml import dataset_rules
from app.ml.ground_truth import SINGAPORE

TIME_FORMAT: Final[str] = "%Y-%m-%dT%H:%M:%SZ"
DATE_FORMAT: Final[str] = "%Y-%m-%d"
MICROSECONDS_PER_SECOND: Final[int] = 1_000_000
MICROSECONDS_PER_BUCKET: Final[int] = dataset_rules.BUCKET_SECONDS * MICROSECONDS_PER_SECOND

WEATHER_COLUMNS: Final[tuple[str, ...]] = (
    "weather_valid_at",
    "weather_available_at",
    "temperature_c",
    "rain_mm_per_h",
    "wind_speed_kmh",
    "weather_missing",
)
CALENDAR_COLUMNS: Final[tuple[str, ...]] = (
    "local_date",
    "hour_sin",
    "hour_cos",
    "dow_sin",
    "dow_cos",
    "is_weekend",
)
HOLIDAY_COLUMNS: Final[tuple[str, ...]] = (
    "is_public_holiday_sg",
    "is_public_holiday_my",
    "is_public_holiday_johor",
    "holiday_missing_sg",
    "holiday_missing_my",
)
SCHOOL_COLUMNS: Final[tuple[str, ...]] = (
    "is_school_holiday_sg",
    "is_school_holiday_my",
    "school_holiday_missing_sg",
    "school_holiday_missing_my",
)
ONE_HOT_COLUMNS: Final[Mapping[str, tuple[str, str]]] = {
    "cp_woodlands": ("location_code", "WOODLANDS"),
    "cp_tuas": ("location_code", "TUAS"),
    "cp_jb_ciq": ("location_code", "JB_CIQ"),
    "cp_second_link": ("location_code", "SECOND_LINK"),
    "dir_sg_to_my": ("direction", "SG_TO_MY"),
    "dir_my_to_sg": ("direction", "MY_TO_SG"),
}
# Malaysian school periods used for Johor: nationwide ones ('') and Johor's (MY-01).
MY_SCHOOL_SUBDIVISIONS: Final[tuple[str, ...]] = ("", "MY-01")


# ---------------------------------------------------------------------
# Time helpers (one format for every file)
# ---------------------------------------------------------------------
def format_utc(value: datetime) -> str:
    """YYYY-MM-DDTHH:MM:SSZ of an aware datetime; ValueError for a naive one."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("the time must carry a time zone (use UTC)")
    return value.astimezone(UTC).strftime(TIME_FORMAT)


def format_utc_series(values: pd.Series) -> pd.Series:
    """The same text for a column of aware times; a missing time stays missing (empty)."""
    converted = pd.to_datetime(values, utc=True)
    text = converted.dt.strftime(TIME_FORMAT)
    return text.where(converted.notna(), np.nan)


def to_utc_series(values: pd.Series | Iterable[datetime]) -> pd.Series:
    """Aware UTC times with microsecond resolution (the one datetime dtype of the builder)."""
    series = values if isinstance(values, pd.Series) else pd.Series(list(values), dtype=object)
    return pd.to_datetime(series, utc=True).dt.as_unit("us")


def epoch_microseconds(values: pd.Series) -> np.ndarray:
    """Microseconds since 1970-01-01 UTC of a column of aware times (no missing value)."""
    return to_utc_series(values).astype("int64").to_numpy()


def utc_microseconds(value: datetime) -> int:
    """Microseconds since 1970-01-01 UTC of one aware datetime, in whole numbers."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("the time must carry a time zone (use UTC)")
    elapsed = value.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
    return (elapsed.days * 86_400 + elapsed.seconds) * MICROSECONDS_PER_SECOND + (
        elapsed.microseconds
    )


def timeline_starts(start_utc: datetime, n_buckets: int) -> pd.Series:
    """The start of every bucket of the timeline, as aware UTC times (microseconds)."""
    first = utc_microseconds(start_utc)
    steps = first + np.arange(n_buckets, dtype=np.int64) * MICROSECONDS_PER_BUCKET
    return pd.Series(pd.to_datetime(steps, unit="us", utc=True)).dt.as_unit("us")


def local_dates(start_date: date, end_date: date) -> list[date]:
    """Every Singapore calendar day from start_date to end_date, both included."""
    days = (end_date - start_date).days + 1
    return [date.fromordinal(start_date.toordinal() + offset) for offset in range(days)]


# ---------------------------------------------------------------------
# Weather (BLD-17)
# ---------------------------------------------------------------------
def weather_for_buckets(
    bucket_starts: pd.Series, area_code: str, weather: pd.DataFrame
) -> pd.DataFrame:
    """The weather columns of each bucket start of one area (BLD-17).

    weather holds the read rows (id, area_code, valid_at, interval_seconds,
    temperature_c, rainfall_mm, wind_speed_kmh). bucket_starts must be sorted.
    The answer has the columns WEATHER_COLUMNS and one row per bucket start,
    in the same order. No later row is ever used.
    """
    left = pd.DataFrame({"bucket_start": to_utc_series(bucket_starts).reset_index(drop=True)})
    rows = weather.loc[weather["area_code"] == area_code].copy()
    seconds = pd.to_timedelta(rows["interval_seconds"].astype("int64"), unit="s")
    rows["available_at"] = (to_utc_series(rows["valid_at"]) + seconds).dt.as_unit("us")
    rows["valid_at"] = to_utc_series(rows["valid_at"])
    # Two rows with the same end of slot: keep the later valid_at, then the larger id.
    rows = rows.sort_values(["available_at", "valid_at", "id"], kind="mergesort")
    rows = rows.drop_duplicates(subset=["available_at"], keep="last")
    rows = rows.sort_values("available_at", kind="mergesort").reset_index(drop=True)
    right = pd.DataFrame(
        {
            "available_at": rows["available_at"],
            "joined_valid_at": rows["valid_at"],
            "temperature_c": rows["temperature_c"].astype("float64"),
            "rain_mm_per_h": rows["rainfall_mm"].astype("float64")
            * 3600.0
            / rows["interval_seconds"].astype("float64"),
            "wind_speed_kmh": rows["wind_speed_kmh"].astype("float64"),
        }
    )
    joined = pd.merge_asof(
        left,
        right,
        left_on="bucket_start",
        right_on="available_at",
        direction="backward",
        allow_exact_matches=True,
        tolerance=pd.Timedelta(seconds=dataset_rules.WEATHER_MAX_AGE_SECONDS),
    )
    values = joined[["temperature_c", "rain_mm_per_h", "wind_speed_kmh"]]
    finite = np.isfinite(values.to_numpy(dtype=np.float64)).all(axis=1)
    missing = joined["available_at"].isna().to_numpy() | ~finite
    out = pd.DataFrame(
        {
            "weather_valid_at": joined["joined_valid_at"],
            "weather_available_at": joined["available_at"],
            "temperature_c": joined["temperature_c"].where(~missing, np.nan),
            "rain_mm_per_h": joined["rain_mm_per_h"].where(~missing, np.nan),
            "wind_speed_kmh": joined["wind_speed_kmh"].where(~missing, np.nan),
            "weather_missing": missing.astype(np.int64),
        }
    )
    return out


# ---------------------------------------------------------------------
# Public holidays (BLD-18) and school holidays (BLD-19)
# ---------------------------------------------------------------------
def _flag(value: bool | None) -> object:
    """1, 0 or a missing value (pd.NA) for a nullable 0/1 column."""
    if value is None:
        return pd.NA
    return 1 if value else 0


def holiday_flags(days: Sequence[date], holidays: pd.DataFrame) -> pd.DataFrame:
    """The public-holiday columns of each local day (BLD-18).

    holidays: country_code, holiday_date, is_nationwide, is_void. A country's
    year is "loaded" when it has at least one row in that calendar year, void
    rows included; a void row is never a holiday. For a year that is not
    loaded the flags are empty and the mask is 1. is_public_holiday_my means a
    nationwide Malaysian holiday that Johor observes; is_public_holiday_johor
    means any day of Johor's calendar (every stored MY row is Johor's).
    """
    loaded: dict[str, set[int]] = {"SG": set(), "MY": set()}
    sg_days: set[date] = set()
    my_nationwide_days: set[date] = set()
    my_any_days: set[date] = set()
    for row in holidays.itertuples(index=False):
        country = str(row.country_code)
        day = row.holiday_date
        if country not in loaded:
            continue
        loaded[country].add(day.year)
        if bool(row.is_void):
            continue
        if country == "SG":
            sg_days.add(day)
        else:
            my_any_days.add(day)
            if bool(row.is_nationwide):
                my_nationwide_days.add(day)
    records = []
    for day in days:
        sg_loaded = day.year in loaded["SG"]
        my_loaded = day.year in loaded["MY"]
        records.append(
            {
                "is_public_holiday_sg": _flag(day in sg_days if sg_loaded else None),
                "is_public_holiday_my": _flag(day in my_nationwide_days if my_loaded else None),
                "is_public_holiday_johor": _flag(day in my_any_days if my_loaded else None),
                "holiday_missing_sg": 0 if sg_loaded else 1,
                "holiday_missing_my": 0 if my_loaded else 1,
            }
        )
    return _typed_flags(records, HOLIDAY_COLUMNS, len(days))


def school_flags(days: Sequence[date], periods: pd.DataFrame) -> pd.DataFrame:
    """The school-holiday columns of each local day (BLD-19).

    periods: country_code, subdivision_code, start_date, end_date. SG periods
    are the Singapore ones; MY periods are the nationwide ('') and Johor
    ('MY-01') ones. A country's year is loaded when one of its periods starts
    AND ends inside that calendar year: a period that only spills over from
    December into January (for example MY-01 2025-12-20 to 2026-01-11) does
    not load a year whose own calendar was never entered, so that year keeps
    empty flags, never false zeros (changes after review). Both ends of a
    period are included.
    """
    spans: dict[str, list[tuple[date, date]]] = {"SG": [], "MY": []}
    loaded: dict[str, set[int]] = {"SG": set(), "MY": set()}
    for row in periods.itertuples(index=False):
        country = str(row.country_code)
        if country == "MY" and str(row.subdivision_code) not in MY_SCHOOL_SUBDIVISIONS:
            continue
        if country not in spans:
            continue
        spans[country].append((row.start_date, row.end_date))
        if row.start_date.year == row.end_date.year:
            loaded[country].add(row.start_date.year)
    records = []
    for day in days:
        values: dict[str, object] = {}
        for country, flag_name, mask_name in (
            ("SG", "is_school_holiday_sg", "school_holiday_missing_sg"),
            ("MY", "is_school_holiday_my", "school_holiday_missing_my"),
        ):
            if day.year in loaded[country]:
                inside = any(first <= day <= last for first, last in spans[country])
                values[flag_name] = _flag(inside)
                values[mask_name] = 0
            else:
                values[flag_name] = pd.NA
                values[mask_name] = 1
        records.append(values)
    return _typed_flags(records, SCHOOL_COLUMNS, len(days))


def _typed_flags(
    records: list[dict[str, object]], columns: Sequence[str], length: int
) -> pd.DataFrame:
    """Flag columns as nullable whole numbers (Int64) and masks as int64."""
    if length == 0:
        return pd.DataFrame(
            {name: pd.Series(dtype="int64" if "missing" in name else "Int64") for name in columns}
        )
    frame = pd.DataFrame(records, columns=list(columns))
    for name in columns:
        if "missing" in name:
            frame[name] = frame[name].astype("int64")
        else:
            frame[name] = frame[name].astype("Int64")
    return frame


# ---------------------------------------------------------------------
# Calendar (BLD-20) and one-hot codes (BLD-21)
# ---------------------------------------------------------------------
def calendar_columns(bucket_starts: pd.Series) -> pd.DataFrame:
    """local_date, the hour and weekday on a circle, and is_weekend, in Singapore time (BLD-20).

    h = hour + minute / 60; hour_sin = sin(2 pi h / 24); d = weekday, Monday 0
    to Sunday 6; dow_sin = sin(2 pi d / 7). Saturday and Sunday are the weekend
    (Johor's weekend is Saturday-Sunday since 2025).
    """
    local = to_utc_series(bucket_starts).dt.tz_convert(SINGAPORE)
    hours = (
        local.dt.hour.to_numpy(dtype=np.float64) + local.dt.minute.to_numpy(dtype=np.float64) / 60.0
    )
    weekdays = local.dt.day_of_week.to_numpy(dtype=np.int64)
    hour_angle = 2.0 * math.pi * hours / 24.0
    day_angle = 2.0 * math.pi * weekdays.astype(np.float64) / 7.0
    return pd.DataFrame(
        {
            "local_date": local.dt.strftime(DATE_FORMAT).to_numpy(),
            "hour_sin": np.sin(hour_angle),
            "hour_cos": np.cos(hour_angle),
            "dow_sin": np.sin(day_angle),
            "dow_cos": np.cos(day_angle),
            "is_weekend": (weekdays >= 5).astype(np.int64),
        }
    )


def one_hot(location_code: str, direction: str) -> dict[str, int]:
    """cp_* and dir_* columns: 1 for this checkpoint and direction, 0 for the others (BLD-21)."""
    given = {"location_code": location_code, "direction": direction}
    return {name: int(given[kind] == value) for name, (kind, value) in ONE_HOT_COLUMNS.items()}
