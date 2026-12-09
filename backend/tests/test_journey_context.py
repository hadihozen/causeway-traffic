"""Tests of GET /api/v1/journey/context through the HTTP API (design contract 3.3, 6.3).

J2 answers the weather now (Singapore, then Johor Bahru) and the holidays of
today's Singapore date (Singapore, then Malaysia as Johor observes it). It
states facts only and says nothing about any effect on a forecast.

What is checked here (docs/ui_simplify_proposal.md, 6.3):

- BJ-12: the weather status "ok", "stale" just past weather_max_age_seconds
  and "unavailable" with every value null just past
  weather_unavailable_after_seconds; an "open_meteo_archive" row is never
  returned; an empty table gives two "unavailable" entries with status 200;
- BJ-13: the public-holiday flag true, false and null; the names and sources
  of today's rows; void rows ignored; the school flag per country, null when
  the school year is not loaded.

Every row below is a MADE-UP test input: weather rows with made-up
temperatures and codes, holiday rows named "madeup ..." and school periods
named "madeup_p8 school ...". None of them is a real holiday or a real
weather value. They exist only inside the rolled-back test transaction. The
request clock is fixed through the get_now override; no test sleeps.

The whole file uses the test database (mark "db").
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.repositories import context_reads as context_reads_repo
from app.services import journey as journey_service
from tests import factories
from tests.api_fixtures import api_url
from tests.collection_fixtures import use_api_settings
from tests.ground_truth_fixtures import make_demo_api_settings
from tests.planner_fixtures import P8_NOW, count_statements, load_calendar_year, load_school_year

pytestmark = pytest.mark.db

CONTEXT_URL: Final[str] = api_url("/journey/context")
# P8_NOW is Friday 20 November 2026, 12:07:30 Singapore time.
TODAY: Final[date] = date(2026, 11, 20)
MAX_AGE: Final[int] = 2700  # the default of HEALTH_WEATHER_STALE_SECONDS
UNAVAILABLE_AFTER: Final[int] = 21600  # (P) contract 3.3: 6 hours

# Contract 3.3: the keys of the answer and of its parts, in the declared order.
RESPONSE_KEYS: Final[list[str]] = [
    "retrieved_at",
    "data_source",
    "timezone",
    "local_date",
    "weather_max_age_seconds",
    "weather_unavailable_after_seconds",
    "weather",
    "holidays",
]
WEATHER_KEYS: Final[list[str]] = [
    "area_code",
    "country_code",
    "status",
    "valid_at",
    "age_seconds",
    "temperature_c",
    "weather_code",
    "condition",
    "source",
]
HOLIDAY_KEYS: Final[list[str]] = [
    "country_code",
    "is_public_holiday",
    "holiday_names",
    "sources",
    "is_school_holiday",
    "school_holiday_names",
]


def unavailable(area_code: str, country_code: str) -> dict[str, Any]:
    """The weather entry of an area without a usable row: every value is null."""
    return {
        "area_code": area_code,
        "country_code": country_code,
        "status": "unavailable",
        "valid_at": None,
        "age_seconds": None,
        "temperature_c": None,
        "weather_code": None,
        "condition": None,
        "source": None,
    }


def no_holiday(country_code: str, *, flag: bool | None, school: bool | None) -> dict[str, Any]:
    """The holiday entry of a country without a holiday row and without a school period today."""
    return {
        "country_code": country_code,
        "is_public_holiday": flag,
        "holiday_names": [],
        "sources": [],
        "is_school_holiday": school,
        "school_holiday_names": [],
    }


def context_settings(*, weather_stale: int = MAX_AGE) -> Settings:
    """Test settings without the .env file, with the weather staleness limit given."""
    return Settings(_env_file=None, app_env="test", health_weather_stale_seconds=weather_stale)


@pytest.fixture
def context_client(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A test client whose API uses test settings (weather limit 2700 s) and the clock P8_NOW."""
    for name in ("HEALTH_WEATHER_STALE_SECONDS", "DEMO_MODE"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    use_api_settings(api_app, context_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW
    yield client


def get_context(client: TestClient) -> dict[str, Any]:
    """GET /journey/context; the answer must be 200."""
    response = client.get(CONTEXT_URL)
    assert response.status_code == 200, response.text
    return response.json()


def parsed(text: str | None) -> datetime | None:
    """A JSON time of an answer as an aware datetime (None stays None)."""
    return None if text is None else datetime.fromisoformat(text)


def madeup_weather(
    session: Session,
    *,
    area_code: str,
    age_seconds: int,
    temperature_c: float | None = 28.5,
    weather_code: int | None = 3,
    source: str = "open_meteo",
) -> datetime:
    """Insert one MADE-UP weather row valid age_seconds before P8_NOW; returns its valid_at."""
    valid_at = P8_NOW - timedelta(seconds=age_seconds)
    factories.make_weather_record(
        session,
        area_code=area_code,
        valid_at=valid_at,
        interval_seconds=3600 if source == "open_meteo_archive" else 900,
        temperature_c=temperature_c,
        weather_code=weather_code,
        source=source,
    )
    return valid_at


def madeup_holiday(
    session: Session,
    *,
    country_code: str,
    name: str,
    day: date = TODAY,
    source: str = "nager_date",
    is_void: bool = False,
) -> None:
    """Insert one MADE-UP holiday row (a void or hand-typed row carries its notes)."""
    needs_notes = is_void or source == "manual"
    factories.make_holiday_record(
        session,
        country_code=country_code,
        holiday_date=day,
        name=name,
        is_nationwide=country_code == "SG",
        subdivision_codes=[] if country_code == "SG" else ["MY-01"],
        source=source,
        is_void=is_void,
        notes="made-up test row" if needs_notes else None,
    )


# ---------------------------------------------------------------------
# The shape, and an empty database
# ---------------------------------------------------------------------
def test_bj12_an_empty_database_gives_two_unavailable_entries_and_status_200(
    context_client: TestClient,
) -> None:
    """BJ-12 / BJ-13 (contract 3.3 example b): with no weather row and no holiday row the
    answer is 200 with the eight keys: two weather entries (SG, then JB) that are
    "unavailable" with every value null, and two holiday entries (SG, then MY) whose flags
    are null ("we do not know"), never false and never a made-up value."""
    # Rule (contract 3.3): an empty table gives two "unavailable" entries and status 200.
    body = get_context(context_client)

    assert list(body) == RESPONSE_KEYS
    assert parsed(body["retrieved_at"]) == P8_NOW
    assert body["data_source"] == "real"
    assert body["timezone"] == "Asia/Singapore"
    assert body["local_date"] == "2026-11-20"
    assert body["weather_max_age_seconds"] == MAX_AGE
    assert body["weather_unavailable_after_seconds"] == UNAVAILABLE_AFTER
    assert [list(item) for item in body["weather"]] == [WEATHER_KEYS] * 2
    assert body["weather"] == [unavailable("SG", "SG"), unavailable("JB", "MY")]
    assert [list(item) for item in body["holidays"]] == [HOLIDAY_KEYS] * 2
    assert body["holidays"] == [
        no_holiday("SG", flag=None, school=None),
        no_holiday("MY", flag=None, school=None),
    ]


def test_bj12_in_demonstration_mode_the_stamp_is_synthetic(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BJ-12 (contract 3.3 field 2): data_source names the database: "synthetic" for an API
    in demonstration mode. The demo database has no weather rows: two "unavailable" entries."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    use_api_settings(api_app, make_demo_api_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW

    # Rule (contract 3.3): settings.data_source_stamp.
    body = get_context(client)

    assert body["data_source"] == "synthetic"
    assert [item["status"] for item in body["weather"]] == ["unavailable", "unavailable"]


def test_bj12_the_context_needs_no_token_and_no_parameter(context_client: TestClient) -> None:
    """BJ-12 (contract 3.1, 3.3): J2 has no parameters and needs no token; a made-up query
    value changes nothing."""
    # Rule (contract 3.3): "No parameters."
    plain = get_context(context_client)
    response = context_client.get(f"{CONTEXT_URL}?madeup=1")

    assert response.status_code == 200, response.text
    assert response.json() == plain


# ---------------------------------------------------------------------
# BJ-12: weather
# ---------------------------------------------------------------------
def test_bj12_a_recent_row_is_ok_with_its_values_and_its_word(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-12 (contract 3.3 JourneyWeather): a MADE-UP Singapore row 1200 s old and a MADE-UP
    Johor Bahru row exactly 2700 s old (the limit) are "ok", each with its valid time, age,
    temperature, code, the word of the code and the source."""
    sg_valid = madeup_weather(
        db_session, area_code="SG", age_seconds=1200, temperature_c=31.0, weather_code=61
    )
    jb_valid = madeup_weather(
        db_session, area_code="JB", age_seconds=MAX_AGE, temperature_c=30.0, weather_code=3
    )
    db_session.commit()

    # Rule (contract 3.3): "ok": the newest row is at most weather_max_age_seconds old.
    singapore, johor = get_context(context_client)["weather"]

    assert parsed(singapore.pop("valid_at")) == sg_valid
    assert singapore == {
        "area_code": "SG",
        "country_code": "SG",
        "status": "ok",
        "age_seconds": 1200,
        "temperature_c": 31.0,
        "weather_code": 61,
        "condition": "rain",
        "source": "open_meteo",
    }
    assert parsed(johor.pop("valid_at")) == jb_valid
    assert johor == {
        "area_code": "JB",
        "country_code": "MY",
        "status": "ok",
        "age_seconds": MAX_AGE,
        "temperature_c": 30.0,
        "weather_code": 3,
        "condition": "cloudy",
        "source": "open_meteo",
    }


@pytest.mark.parametrize(
    ("age_seconds", "status"),
    [
        (0, "ok"),
        (MAX_AGE, "ok"),
        (MAX_AGE + 1, "stale"),
        (UNAVAILABLE_AFTER, "stale"),
        (UNAVAILABLE_AFTER + 1, "unavailable"),
        (5 * 86400, "unavailable"),
    ],
)
def test_bj12_the_status_follows_the_age_of_the_newest_row(
    context_client: TestClient, db_session: Session, age_seconds: int, status: str
) -> None:
    """BJ-12 (contract 3.3 field 3): "ok" up to weather_max_age_seconds, "stale" just past it
    and up to weather_unavailable_after_seconds, "unavailable" just past that. A stale row
    still shows its values with its age; an unavailable one shows nothing, although an old
    row exists: a value from many hours ago is not the weather now."""
    valid_at = madeup_weather(db_session, area_code="SG", age_seconds=age_seconds)
    db_session.commit()

    # Rule (contract 3.3): the two limits.
    singapore = get_context(context_client)["weather"][0]

    if status == "unavailable":
        assert singapore == unavailable("SG", "SG")
    else:
        assert singapore["status"] == status
        assert parsed(singapore["valid_at"]) == valid_at
        assert singapore["age_seconds"] == age_seconds
        assert singapore["temperature_c"] == 28.5
        assert singapore["weather_code"] == 3
        assert singapore["condition"] == "cloudy"
        assert singapore["source"] == "open_meteo"


def test_bj12_the_staleness_limit_comes_from_its_setting(
    api_app: FastAPI, client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BJ-12 (contract 3.3 field 5): with HEALTH_WEATHER_STALE_SECONDS 1800 a MADE-UP row
    1801 s old is "stale" (it is "ok" with the default 2700), and the answer names 1800."""
    monkeypatch.delenv("HEALTH_WEATHER_STALE_SECONDS", raising=False)
    use_api_settings(api_app, context_settings(weather_stale=1800))
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW
    madeup_weather(db_session, area_code="SG", age_seconds=1801)
    db_session.commit()

    # Rule (contract 3.3): settings.health_weather_stale_seconds.
    body = get_context(client)

    assert body["weather_max_age_seconds"] == 1800
    assert body["weather"][0]["status"] == "stale"


def test_bj12_an_archive_row_is_never_returned(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-12 (contract 3.3 "Only rows with source open_meteo are read"): a MADE-UP
    "open_meteo_archive" row that is NEWER than the live row is skipped (Singapore), and an
    area with archive rows only is "unavailable" (Johor Bahru). The archive rows are
    identical for both areas, so Johor Bahru would show a copy of Singapore's values."""
    live_valid = madeup_weather(
        db_session, area_code="SG", age_seconds=1500, temperature_c=29.5, weather_code=2
    )
    for area_code in ("SG", "JB"):
        madeup_weather(
            db_session,
            area_code=area_code,
            age_seconds=300,
            temperature_c=24.5,
            weather_code=95,
            source="open_meteo_archive",
        )
    db_session.commit()

    # Rule (contract 3.3): source = 'open_meteo' only.
    response = context_client.get(CONTEXT_URL)

    assert response.status_code == 200, response.text
    singapore, johor = response.json()["weather"]
    assert parsed(singapore["valid_at"]) == live_valid
    assert (singapore["temperature_c"], singapore["weather_code"], singapore["source"]) == (
        29.5,
        2,
        "open_meteo",
    )
    assert singapore["condition"] == "partly_cloudy"
    assert johor == unavailable("JB", "MY")
    assert "open_meteo_archive" not in response.text
    assert "24.5" not in response.text


def test_bj12_the_newest_row_at_or_before_the_request_time_is_used(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-12 (contract 3.3 field 4): of three MADE-UP Singapore rows the newest one at or
    before the request time is used; a row valid AFTER the request time is not."""
    madeup_weather(db_session, area_code="SG", age_seconds=1800, temperature_c=27.5)
    newest = madeup_weather(db_session, area_code="SG", age_seconds=900, temperature_c=28.5)
    madeup_weather(db_session, area_code="SG", age_seconds=-900, temperature_c=33.5)
    db_session.commit()

    # Rule (contract 3.3): the newest row at or before the request time.
    singapore = get_context(context_client)["weather"][0]

    assert parsed(singapore["valid_at"]) == newest
    assert singapore["age_seconds"] == 900
    assert singapore["temperature_c"] == 28.5


def test_bj12_a_value_the_source_did_not_supply_stays_null(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-12 (contract 3.3 fields 6 to 8, 1.2 rule 1): a MADE-UP row without a temperature
    and without a code is "ok" with null temperature, null code and null condition: never
    0 and never the word "other"."""
    madeup_weather(
        db_session, area_code="SG", age_seconds=600, temperature_c=None, weather_code=None
    )
    madeup_weather(db_session, area_code="JB", age_seconds=600, temperature_c=0.0, weather_code=72)
    db_session.commit()

    # Rule (contract 3.3): "null when the code is null"; any other value is "other".
    singapore, johor = get_context(context_client)["weather"]

    assert singapore["status"] == "ok"
    assert singapore["temperature_c"] is None
    assert singapore["weather_code"] is None
    assert singapore["condition"] is None
    # A stored 0.0 degrees is a value, not a missing one, and code 72 is outside the table.
    assert johor["temperature_c"] == 0.0
    assert (johor["weather_code"], johor["condition"]) == (72, "other")


def test_bj12_the_weather_read_refuses_a_time_without_a_time_zone(db_session: Session) -> None:
    """BJ-12 (contract 3.3 latest_weather): the repository read needs an aware time, returns
    None for an area without a live row and plain values otherwise."""
    madeup_weather(db_session, area_code="JB", age_seconds=600, temperature_c=30.5, weather_code=1)
    db_session.flush()

    # Rule (contract 3.3): latest_weather(session, *, area_code, at), no age limit.
    with pytest.raises(ValueError, match="time zone"):
        context_reads_repo.latest_weather(
            db_session, area_code="SG", at=datetime(2026, 11, 20, 4, 7, 30)
        )
    assert context_reads_repo.latest_weather(db_session, area_code="SG", at=P8_NOW) is None
    reading = context_reads_repo.latest_weather(
        db_session, area_code="JB", at=P8_NOW + timedelta(days=400)
    )
    assert reading == context_reads_repo.WeatherReading(
        area_code="JB",
        valid_at=P8_NOW - timedelta(seconds=600),
        temperature_c=30.5,
        weather_code=1,
        source="open_meteo",
    )


# ---------------------------------------------------------------------
# BJ-13: holidays
# ---------------------------------------------------------------------
def test_bj13_a_loaded_year_without_a_holiday_today_is_false(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-13 (contract 3.3 JourneyHoliday): with the MADE-UP 2026 calendars loaded and no
    holiday row today both countries answer false with empty names and sources; the school
    flag is still null, because no school year is loaded."""
    load_calendar_year(db_session, 2026)
    db_session.commit()

    # Rule (contract 3.3): false when the year is loaded and today has no row.
    body = get_context(context_client)

    assert body["holidays"] == [
        no_holiday("SG", flag=False, school=None),
        no_holiday("MY", flag=False, school=None),
    ]


def test_bj13_todays_holiday_rows_are_listed_with_their_names_and_sources(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-13 (contract 3.3 fields 2 to 4): MADE-UP holiday rows of today: Singapore has two
    rows from two sources, Malaysia one. Each country answers true, lists the names in row
    order and the distinct sources sorted. A row of another day is not listed."""
    madeup_holiday(db_session, country_code="SG", name="madeup SG holiday B", source="nager_date")
    madeup_holiday(db_session, country_code="SG", name="madeup SG holiday A", source="manual")
    madeup_holiday(
        db_session, country_code="MY", name="madeup Johor holiday", source="holidays_library"
    )
    madeup_holiday(
        db_session, country_code="MY", name="madeup other day", day=TODAY + timedelta(days=1)
    )
    db_session.commit()

    # Rule (contract 3.3): names of today's rows that are not void; sources sorted.
    singapore, malaysia = get_context(context_client)["holidays"]

    assert singapore == {
        "country_code": "SG",
        "is_public_holiday": True,
        "holiday_names": ["madeup SG holiday B", "madeup SG holiday A"],
        "sources": ["manual", "nager_date"],
        "is_school_holiday": None,
        "school_holiday_names": [],
    }
    assert malaysia == {
        "country_code": "MY",
        "is_public_holiday": True,
        "holiday_names": ["madeup Johor holiday"],
        "sources": ["holidays_library"],
        "is_school_holiday": None,
        "school_holiday_names": [],
    }


def test_bj13_a_void_row_is_not_a_holiday_and_is_not_listed(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-13 (contract 3.3 "void rows ignored"): a MADE-UP void row of today loads the year
    but is never a holiday: the flag is false, and its name and source are not listed."""
    madeup_holiday(db_session, country_code="SG", name="madeup void row", is_void=True)
    db_session.commit()

    # Rule (contract 3.3): is_void = false in the read; a void row is never a holiday.
    response = context_client.get(CONTEXT_URL)

    assert response.status_code == 200, response.text
    singapore, malaysia = response.json()["holidays"]
    assert singapore == no_holiday("SG", flag=False, school=None)
    # Malaysia has no row in 2026 at all: its year is not loaded.
    assert malaysia == no_holiday("MY", flag=None, school=None)
    assert "madeup void row" not in response.text


def test_bj13_a_year_that_is_not_loaded_is_null_per_country(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-13 (contract 3.3 field 2): Singapore has a MADE-UP holiday today, Malaysia has rows
    of 2025 only: Singapore is true, Malaysia is null ("the year is not loaded"), not false."""
    madeup_holiday(db_session, country_code="SG", name="madeup SG holiday")
    madeup_holiday(db_session, country_code="MY", name="madeup last year", day=date(2025, 11, 20))
    db_session.commit()

    # Rule (contract 3.3): three states; null means the year is not loaded.
    singapore, malaysia = get_context(context_client)["holidays"]

    assert (singapore["is_public_holiday"], singapore["holiday_names"]) == (
        True,
        ["madeup SG holiday"],
    )
    assert malaysia == no_holiday("MY", flag=None, school=None)


def test_bj13_the_school_flag_is_worked_out_per_country(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-13 (contract 3.3 fields 5 and 6): a MADE-UP Singapore school period holds today:
    Singapore is true with its name. Malaysia's MADE-UP school year 2026 is loaded and no
    period holds today: false. The two countries do not share one flag."""
    load_school_year(
        db_session, 2026, country="SG", periods=[(date(2026, 11, 14), date(2026, 12, 31))]
    )
    load_school_year(db_session, 2026, country="MY")
    db_session.commit()

    # Rule (contract 3.3): true in a stored period; false when the year is loaded.
    singapore, malaysia = get_context(context_client)["holidays"]

    assert singapore["is_school_holiday"] is True
    assert singapore["school_holiday_names"] == ["madeup_p8 school SG 2026 0"]
    assert malaysia["is_school_holiday"] is False
    assert malaysia["school_holiday_names"] == []
    # School periods are not public holidays: those flags stay null (no holiday row at all).
    assert singapore["is_public_holiday"] is None and malaysia["is_public_holiday"] is None
    assert singapore["holiday_names"] == [] and singapore["sources"] == []


def test_bj13_the_school_flag_is_null_when_the_school_year_is_not_loaded(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-13 (contract 3.3 field 5): Singapore's MADE-UP school year 2026 is loaded (no
    period today): false. Malaysia has only a period of 2025: null, not false."""
    load_school_year(db_session, 2026, country="SG")
    load_school_year(db_session, 2025, country="MY")
    db_session.commit()

    # Rule (contract 3.3): "else null".
    singapore, malaysia = get_context(context_client)["holidays"]

    assert singapore["is_school_holiday"] is False
    assert malaysia["is_school_holiday"] is None
    assert malaysia["school_holiday_names"] == []


def test_bj13_malaysian_school_periods_count_for_johor_and_nationwide_only(
    context_client: TestClient, db_session: Session
) -> None:
    """BJ-13 (contract 3.3 "The school subdivisions kept are those of SCHOOL_SUBDIVISIONS"):
    a MADE-UP period of another state (MY-12) that holds today is not counted and not named;
    a Johor (MY-01) period that holds today is. The Johor period runs into the next year, so
    it loads no school year, and still counts while today lies in it."""
    load_school_year(
        db_session,
        2026,
        country="MY",
        periods=[(date(2026, 11, 1), date(2026, 11, 30))],
        subdivision_code="MY-12",
    )
    db_session.commit()

    # Rule (contract 3.3): another state's period is left out.
    malaysia = get_context(context_client)["holidays"][1]
    assert malaysia["is_school_holiday"] is None
    assert malaysia["school_holiday_names"] == []

    factories.make_school_holiday_period(
        db_session,
        country_code="MY",
        subdivision_code="MY-01",
        name="madeup Johor year-end school holiday",
        start_date=date(2026, 11, 20),
        end_date=date(2027, 1, 3),
    )
    db_session.commit()

    # Rule (contract 3.3): true when today lies in a stored period of the country.
    malaysia = get_context(context_client)["holidays"][1]
    assert malaysia["is_school_holiday"] is True
    assert malaysia["school_holiday_names"] == ["madeup Johor year-end school holiday"]


def test_bj13_today_is_the_singapore_date_of_the_request(
    api_app: FastAPI, client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BJ-13 (contract 3.3 field 4): at 16:30 UTC on 20 November it is 00:30 on 21 November
    in Singapore. local_date is 2026-11-21 and the MADE-UP holiday of the 21st is today's;
    the one of the 20th is not listed."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    use_api_settings(api_app, context_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: datetime(2026, 11, 20, 16, 30, tzinfo=UTC)
    madeup_holiday(db_session, country_code="SG", name="madeup holiday of the 20th")
    madeup_holiday(
        db_session, country_code="SG", name="madeup holiday of the 21st", day=date(2026, 11, 21)
    )
    db_session.commit()

    # Rule (contract 3.3): the Singapore date of the request.
    body = get_context(client)

    assert body["local_date"] == "2026-11-21"
    assert body["timezone"] == "Asia/Singapore"
    assert body["holidays"][0]["holiday_names"] == ["madeup holiday of the 21st"]


def test_bj13_the_context_only_reads(context_client: TestClient, db_session: Session) -> None:
    """BJ-13 (contract 3.3 "it commits nothing"): the service runs SELECT statements only:
    two of the calendar, the holiday rows, the school periods and one weather read per area."""
    load_calendar_year(db_session, 2026)
    madeup_weather(db_session, area_code="SG", age_seconds=600)
    db_session.flush()

    # Rule (contract 3.3): three new reads, SQLAlchemy only, nothing committed.
    with count_statements(db_session) as statements:
        answer = journey_service.journey_context(
            db_session, now=P8_NOW, weather_max_age_seconds=MAX_AGE, data_source="real"
        )

    assert answer.weather[0].status == "ok"
    assert len(statements) == 6
    assert [text for text in statements if not text.lstrip().upper().startswith("SELECT")] == []
    assert len([text for text in statements if "weather_records" in text]) == 2
