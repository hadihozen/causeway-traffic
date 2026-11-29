"""LIVE tests of weather and public holidays. They really use the internet.

These tests are NOT part of a normal test run. A live test runs only when ALL
THREE of these hold (Phase 4 contract, TST-8):

1. the run was started with exactly  -m live ;
2. the environment variable RUN_LIVE_TESTS is 1;
3. the marker "live" selects it (pyproject.toml deselects it by default).

Run them on purpose, from the project root (PowerShell). Type the three
statements below on ONE line, with "; " between them, so that the variable is
always removed again:

    $env:RUN_LIVE_TESTS = '1'
    .\\.venv\\Scripts\\python.exe -m pytest backend\\tests -m live -p no:cacheprovider -s
    Remove-Item Env:RUN_LIVE_TESTS

They call other people's servers. Nobody runs them as part of building the
project.

What they check (test cases T-C-41 to T-C-43): one forecast call and one
archive call to Open-Meteo, and one call to each version of Nager.Date. The
live tests of the camera images are in tests/test_live_images.py. No source
is called twice in a live run.

Rules these tests keep:

- ONE real call per test, made by the collector's own client (generic
  User-Agent), with no retry, and a pause of more than a second after each
  test;
- only the SHAPE of an answer is checked, through the same parser the
  collector uses. No value is checked: the values change every few minutes;
- nothing is written: no database session, no image folder, no file. No test
  here carries the "db" mark;
- no key is needed, read or sent by any test of this file.
"""

import time
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.core.config import Settings
from app.services import holiday_service, http_client, weather_service
from app.services.http_client import RetryPolicy
from tests import collection_fixtures

# The "live" marker, and a skip unless RUN_LIVE_TESTS is exactly 1 (TST-8).
pytestmark = collection_fixtures.LIVE_MARKS

# One request and no retry: a live test never asks a source twice for one thing.
NO_RETRY: RetryPolicy = RetryPolicy(max_retries=0)

# The pause after each live test (one second, and a little more).
POLITE_PAUSE_SECONDS: float = 1.1

SINGAPORE: ZoneInfo = ZoneInfo("Asia/Singapore")
# Nager.Date v3 ends on 31 January 2027 (contract section 3, NAGER_API_VERSION).
NAGER_V3_ENDS_BEFORE: date = date(2027, 2, 1)


@pytest.fixture(autouse=True)
def _live_guard(request: pytest.FixtureRequest) -> Iterator[None]:
    """Skip unless the run was started with exactly '-m live'; pause after each test."""
    collection_fixtures.require_live_run(request.config)  # the third guard (TST-8)
    yield
    time.sleep(POLITE_PAUSE_SECONDS)  # a real pause: live tests are polite to the source


@pytest.fixture
def live_settings(make_collector_settings: Callable[..., Settings]) -> Settings:
    """Collector settings for a live call: no key, the default User-Agent, no retries.

    They do not come from the owner's .env (TST-9).
    """
    return make_collector_settings(http_max_retries=0)


def _get_json(settings: Settings, url: str, params: dict[str, str] | None = None) -> Any:
    """Make ONE real GET without a retry and return the decoded JSON of a 200 answer."""
    with http_client.build_client(settings) as client:
        result = http_client.fetch(client, url, params=params, policy=NO_RETRY)
    # Plain True or False values are asserted, so a failure prints no body.
    one_request = result.attempts == 1
    assert one_request, "the call was not made exactly once"
    answered_200 = result.status_code == 200 and result.ok
    assert answered_200, "the source did not answer 200"
    return result.json()


# ---------------------------------------------------------------------
# Weather: Open-Meteo
# ---------------------------------------------------------------------
def test_live_open_meteo_forecast_parses_into_two_areas(live_settings: Settings) -> None:
    """T-C-41 (WX-1 to WX-7): ONE forecast call; the answer parses into the areas SG and JB."""
    payload = _get_json(
        live_settings, weather_service.FORECAST_URL, weather_service.forecast_params()
    )

    parsed = weather_service.parse_forecast(payload)

    assert parsed.elements == 2
    assert parsed.area_problems == ()
    assert sorted(row.area_code for row in parsed.rows) == ["JB", "SG"]
    for row in parsed.rows:
        assert row.valid_at.utcoffset() == timedelta(0)
        assert row.interval_seconds > 0
        assert row.source == "open_meteo"


def test_live_open_meteo_archive_parses_for_one_day_eight_days_back(
    live_settings: Settings,
) -> None:
    """T-C-42 (WX-10 to WX-12): ONE archive call for one Singapore day, eight days back."""
    day = datetime.now(SINGAPORE).date() - timedelta(days=8)
    payload = _get_json(
        live_settings, weather_service.ARCHIVE_URL, weather_service.archive_params(day, day)
    )

    parsed = weather_service.parse_archive(payload)

    assert parsed.elements == 2
    assert parsed.area_problems == ()
    for row in parsed.rows:
        assert row.area_code in ("SG", "JB")
        assert row.valid_at.utcoffset() == timedelta(0)
        # The archive answer has no interval; 3600 is written by the collector (fact F-1).
        assert row.interval_seconds == 3600
        assert row.source == "open_meteo_archive"


# ---------------------------------------------------------------------
# Public holidays: Nager.Date
# ---------------------------------------------------------------------
def _check_holiday_rows(rows: list[holiday_service.HolidayRow], year: int) -> None:
    """The shape of parsed Singapore holiday rows; no name and no date is checked."""
    assert len(rows) >= 1
    for row in rows:
        assert row.country_code == "SG"
        assert row.holiday_date.year == year
        assert isinstance(row.name, str) and row.name
        assert isinstance(row.is_nationwide, bool)
        assert isinstance(row.subdivision_codes, tuple)
        assert row.source == "nager_date"


def test_live_nager_date_v4_parses_into_at_least_one_row(live_settings: Settings) -> None:
    """T-C-43 (HOL-2 to HOL-5): ONE v4 call for the current year of Singapore."""
    year = datetime.now(SINGAPORE).year
    payload = _get_json(live_settings, holiday_service.NAGER_V4_URL.format(year=year))

    rows, _rejected = holiday_service.parse_nager_v4(payload, year=year)

    _check_holiday_rows(rows, year)


def test_live_nager_date_v3_parses_into_at_least_one_row(live_settings: Settings) -> None:
    """T-C-43 (HOL-2 to HOL-5): ONE v3 call; skipped from 1 February 2027, when v3 has ended."""
    today = datetime.now(SINGAPORE).date()
    if today >= NAGER_V3_ENDS_BEFORE:
        pytest.skip("Nager.Date v3 ended on 31 January 2027; use NAGER_API_VERSION=v4")
    year = today.year
    payload = _get_json(live_settings, holiday_service.NAGER_V3_URL.format(year=year))

    rows, _rejected = holiday_service.parse_nager_v3(payload, year=year)

    _check_holiday_rows(rows, year)
