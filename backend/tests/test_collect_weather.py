"""Tests of the weather collector: Open-Meteo, the live call and the archive call.

Code under test: app/services/weather_service.py and
app/repositories/weather_records.py (Phase 4 contract, section 8; test plan
14.5, cases T-C-01 to T-C-16).

What these tests prove:

- the two requests carry exactly the documented parameters and no key;
- the real saved answers are mapped to the right columns, with the capture
  time taken from the answer (never from the clock of this PC);
- interval_seconds is 900 for a live row (read from the answer) and 3600 for
  an archive row (a constant);
- the first value stored for an area and time wins, for two live answers and
  for a live row against an archive row, in both orders;
- a broken answer, a broken area or a broken value never raises: it ends as a
  "failed" or "partial" outcome, and a value that cannot be used is stored as
  NULL, never as zero;
- no key and no text of an error answer reaches a log line or a message.

How the tests work:

- No network. Every request is answered by respx from a real saved answer in
  tests/fixtures/external. A variant that was changed on purpose is built
  inside the test from a copy of a real file, and the variable that holds it
  starts with "broken_" or "changed_".
- No waiting. The wait function is a list's append and the clock is the fake
  clock.
- Tests marked "db" store rows through the worker_sessions fixture, so every
  row is removed again when the test ends. The other tests open no database
  session at all: they pass a session factory that fails the test when it is
  called, or a small stand-in session together with a replaced repository
  function.
"""

import copy
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import WeatherRecord
from app.repositories import weather_records as weather_records_repo
from app.services import weather_service
from app.services.collection_runs import RunOutcome
from app.services.http_client import ResponseShapeError
from tests.collection_fixtures import (
    FAKE_DATAGOV_KEY,
    FAKE_LTA_KEY,
    OPEN_METEO_ARCHIVE_URL,
    OPEN_METEO_FORECAST_URL,
    FakeClock,
    count_rows,
    failing_sessions,
    load_fixture_json,
    load_fixture_text,
)

# The real saved answers (tests/fixtures/external/README.md).
FORECAST = "open_meteo_forecast_two_locations.json"
FORECAST_LATER = "open_meteo_forecast_two_locations_later.json"
ARCHIVE_ONE_DAY = "open_meteo_archive_one_day.json"
ARCHIVE_WITH_NULLS = "open_meteo_archive_one_day_with_nulls.json"
BAD_VARIABLE_400 = "open_meteo_bad_variable_400.json"

# Typed from the contract (WX-1, WX-10), not imported from the code under test.
SIX_VARIABLES = "temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m"
EXPECTED_FORECAST_PARAMS: dict[str, str] = {
    "latitude": "1.3521,1.4927",
    "longitude": "103.8198,103.7414",
    "current": SIX_VARIABLES,
    "timezone": "Asia/Singapore",
    "forecast_days": "1",
}
EXPECTED_ARCHIVE_PARAMS_1_NOVEMBER: dict[str, str] = {
    "latitude": "1.3521,1.4927",
    "longitude": "103.8198,103.7414",
    "start_date": "2026-11-01",
    "end_date": "2026-11-01",
    "hourly": SIX_VARIABLES,
    "timezone": "Asia/Singapore",
    "models": "era5",
}

# Read from the real forecast answer: "2026-11-15T01:30" with utc_offset_seconds 28800.
LIVE_VALID_AT = datetime(2026, 11, 14, 17, 30, tzinfo=UTC)
# Read from the later forecast answer: "2026-11-15T02:00".
LATER_VALID_AT = datetime(2026, 11, 14, 18, 0, tzinfo=UTC)
# Read from the archive answer of 1 November: its first hour "2026-11-01T00:00".
ARCHIVE_FIRST_VALID_AT = datetime(2026, 10, 31, 16, 0, tzinfo=UTC)

# Two words that only the real error body of Open-Meteo holds. They must never
# show up in a log line or in a message (WX-3).
ERROR_BODY_WORDS = ("SurfacePressureAndHeightVariable", "not_a_variable")

# The REAL columns hold 4-byte numbers: 24.2 reads back as 24.200000762939453.
REAL_TOLERANCE = 1e-4


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def real_answer(name: str, status: int = 200) -> httpx.Response:
    """A new response that replays the body of a saved answer byte for byte."""
    return httpx.Response(
        status,
        content=load_fixture_text(name).encode("utf-8"),
        headers={"content-type": "application/json; charset=utf-8"},
    )


def answer_of(payload: Any) -> httpx.Response:
    """A new 200 response whose body is this (changed) payload as JSON."""
    return httpx.Response(200, json=payload)


def no_database() -> Session:
    """A session factory for a test in which the code must not reach the database."""
    raise AssertionError("this test must not open a database session")


class StubSession:
    """Stands in for a database session in a test that does not use PostgreSQL.

    It only counts commits. The repository function that would use it is
    replaced in the same test (see capture_inserts).
    """

    def __init__(self) -> None:
        self.commits: int = 0

    def __enter__(self) -> "StubSession":
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def commit(self) -> None:
        self.commits += 1


def capture_inserts(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replace the insert of the repository; return the list that collects its rows.

    The replacement says "every row was inserted". It is put on the module
    that owns the function, which is where the service looks it up (CV-8).
    """
    captured: list[dict[str, Any]] = []

    def fake_insert(session: Any, rows: Sequence[Mapping[str, Any]]) -> int:
        captured.extend(dict(row) for row in rows)
        return len(rows)

    monkeypatch.setattr(weather_records_repo, "insert_weather_rows", fake_insert)
    return captured


def sync_live(
    client: httpx.Client,
    sessions: Callable[[], Any],
    settings: Settings,
    waits: list[float],
    clock: FakeClock,
) -> RunOutcome:
    """Call the live work function with the injected wait and clock."""
    return weather_service.sync_current_weather(
        client, sessions, settings, sleep=waits.append, now=clock.now
    )


def backfill_one_november(
    client: httpx.Client,
    sessions: Callable[[], Any],
    settings: Settings,
    waits: list[float],
    clock: FakeClock,
    day: date = date(2026, 11, 1),
) -> RunOutcome:
    """Call the archive work function for one Singapore-local day."""
    return weather_service.backfill_weather_batch(
        client, sessions, settings, first_day=day, last_day=day, sleep=waits.append, now=clock.now
    )


def stored_weather(session: Session) -> list[WeatherRecord]:
    """Every weather row, ordered by time and then area ("JB" before "SG")."""
    session.expire_all()
    statement = select(WeatherRecord).order_by(WeatherRecord.valid_at, WeatherRecord.area_code)
    return list(session.execute(statement).scalars())


def stored_row(session: Session, area_code: str, valid_at: datetime) -> WeatherRecord:
    """The one stored row of this area and time."""
    session.expire_all()
    statement = select(WeatherRecord).where(
        WeatherRecord.area_code == area_code, WeatherRecord.valid_at == valid_at
    )
    return session.execute(statement).scalar_one()


def forecast_with(element: int, **current_values: Any) -> Any:
    """A changed copy of the real forecast answer: values of one element's "current" replaced."""
    changed = load_fixture_json(FORECAST)
    changed[element]["current"].update(current_values)
    return changed


# ---------------------------------------------------------------------
# T-C-01, T-C-13: the two requests
# ---------------------------------------------------------------------
def test_forecast_params_are_exactly_the_documented_ones() -> None:
    """Rule (contract WX-1): the live request has five parameters and no other."""
    assert weather_service.forecast_params() == EXPECTED_FORECAST_PARAMS


def test_live_call_sends_exactly_the_documented_request(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-1, T-C-01): GET the forecast URL with exactly the five parameters."""
    # params__eq is exact: one parameter more or less and the route does not
    # match, which fails the test (no request ever leaves the PC).
    route = respx_mock.get(OPEN_METEO_FORECAST_URL, params__eq=EXPECTED_FORECAST_PARAMS).mock(
        side_effect=lambda request: real_answer(BAD_VARIABLE_400, status=400)
    )

    # Rule (contract WX-1): one GET, no key, no other parameter.
    sync_live(collector_client, no_database, collector_settings, recorded_waits, fake_clock)

    assert route.call_count == 1
    request = route.calls.last.request
    assert request.method == "GET"
    assert dict(request.url.params) == EXPECTED_FORECAST_PARAMS
    assert len(request.url.params.multi_items()) == 5
    assert request.headers["user-agent"] == "traffic-collector/0.1"


def test_archive_call_sends_exactly_the_documented_request(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-10, T-C-13): the archive request names the days, hourly and era5."""
    assert (
        weather_service.archive_params(date(2026, 11, 1), date(2026, 11, 1))
        == EXPECTED_ARCHIVE_PARAMS_1_NOVEMBER
    )
    route = respx_mock.get(
        OPEN_METEO_ARCHIVE_URL, params__eq=EXPECTED_ARCHIVE_PARAMS_1_NOVEMBER
    ).mock(side_effect=lambda request: real_answer(BAD_VARIABLE_400, status=400))

    # Rule (contract WX-10): models=era5 is always sent; without it the
    # archive mixes forecasts into its answer.
    backfill_one_november(
        collector_client, no_database, collector_settings, recorded_waits, fake_clock
    )

    assert route.call_count == 1
    request = route.calls.last.request
    assert dict(request.url.params) == EXPECTED_ARCHIVE_PARAMS_1_NOVEMBER
    assert len(request.url.params.multi_items()) == 7


def test_archive_params_use_the_first_and_the_last_day_of_a_range() -> None:
    """Rule (contract WX-10): start_date and end_date are the two days as YYYY-MM-DD."""
    params = weather_service.archive_params(date(2026, 10, 18), date(2026, 10, 31))

    assert params["start_date"] == "2026-10-18"
    assert params["end_date"] == "2026-10-31"
    assert params["models"] == "era5"
    assert set(params) == set(EXPECTED_ARCHIVE_PARAMS_1_NOVEMBER)


def test_no_key_travels_to_open_meteo_and_none_reaches_a_log(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule (contract WX-1, CV-4, TST-11): Open-Meteo needs no key and gets none."""
    caplog.set_level(logging.DEBUG, logger="app")
    # Two obviously fake keys are in the settings. Neither belongs to this source.
    settings = make_collector_settings(
        lta_account_key=FAKE_LTA_KEY, data_gov_sg_api_key=FAKE_DATAGOV_KEY
    )
    capture_inserts(monkeypatch)
    stub = StubSession()
    route = respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=[real_answer(FORECAST), real_answer(BAD_VARIABLE_400, status=400)]
    )

    # Rule (contract WX-1): "No key". One good run and one failed run.
    good = sync_live(collector_client, lambda: stub, settings, recorded_waits, fake_clock)
    bad = sync_live(collector_client, no_database, settings, recorded_waits, fake_clock)

    assert good.status == "success"
    assert bad.status == "failed"
    assert route.call_count == 2
    for fake_key in (FAKE_LTA_KEY, FAKE_DATAGOV_KEY):
        in_a_url = any(fake_key in str(call.request.url) for call in route.calls)
        in_a_header = any(
            fake_key in value for call in route.calls for value in call.request.headers.values()
        )
        in_the_log = fake_key in caplog.text
        in_a_message = any(fake_key in (outcome.error_message or "") for outcome in (good, bad))
        assert not in_a_url, "a key was put into a request URL"
        assert not in_a_header, "a key was sent to a source that needs none"
        assert not in_the_log, "a key reached a log line"
        assert not in_a_message, "a key reached an error message"


# ---------------------------------------------------------------------
# T-C-02: the real forecast answer
# ---------------------------------------------------------------------
def test_real_forecast_answer_gives_one_row_per_area() -> None:
    """Rule (contract WX-3 to WX-7, T-C-02): both areas, the answer's time, each value mapped."""
    payload = load_fixture_json(FORECAST)

    # Rule (contract WX-3): element 0 is SG and element 1 is JB (request order).
    parsed = weather_service.parse_forecast(payload)

    assert [row.area_code for row in parsed.rows] == ["SG", "JB"]
    assert parsed.elements == 2
    assert parsed.area_problems == ()
    assert parsed.values_dropped == 0
    assert parsed.empty_times == 0

    singapore, johor = parsed.rows
    for row in parsed.rows:
        # Rule (contract WX-6): 01:30 local time with offset 28800 is 17:30 UTC the day before.
        assert row.valid_at == LIVE_VALID_AT
        assert row.valid_at.utcoffset() is not None
        # Rule (contract WX-4): interval_seconds is the "interval" of the answer.
        assert row.interval_seconds == 900
        assert row.source == "open_meteo"
        # Rule (contract WX-7): rain -> rainfall_mm, precipitation -> precipitation_mm, ...
        assert row.rainfall_mm == pytest.approx(0.10)
        assert row.precipitation_mm == pytest.approx(0.10)
        # Humidity came as the whole number 100; it is accepted as a number.
        assert row.relative_humidity_pct == pytest.approx(100.0)
        assert row.wind_speed_kmh == pytest.approx(3.6)
        assert row.weather_code == 51
        assert isinstance(row.weather_code, int)
    assert singapore.temperature_c == pytest.approx(24.2)
    assert johor.temperature_c == pytest.approx(24.9)


def test_capture_time_comes_from_the_answer_not_from_the_clock(fake_clock: FakeClock) -> None:
    """Rule (contract WX-6, honesty rule 6): valid_at is never the fetch time."""
    # The fake clock stands at the fetch moment, 13 minutes after the answer's time.
    assert fake_clock.now() != LIVE_VALID_AT

    parsed = weather_service.parse_forecast(load_fixture_json(FORECAST))

    assert {row.valid_at for row in parsed.rows} == {LIVE_VALID_AT}


# ---------------------------------------------------------------------
# T-C-03 to T-C-06: storing live rows
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_live_run_stores_both_rows(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-9, T-C-03): two areas fetched, two rows added, outcome success."""
    route = respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: real_answer(FORECAST)
    )

    # Rule (contract WX-9): records_fetched = areas in the answer; one data transaction.
    outcome = sync_live(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome == RunOutcome(
        status="success",
        records_fetched=2,
        records_inserted=2,
        attempt_count=1,
        http_status=200,
        error_message=None,
    )
    assert route.call_count == 1
    assert recorded_waits == []

    rows = stored_weather(db_session)
    assert [(row.area_code, row.valid_at) for row in rows] == [
        ("JB", LIVE_VALID_AT),
        ("SG", LIVE_VALID_AT),
    ]
    johor, singapore = rows
    assert singapore.temperature_c == pytest.approx(24.2, abs=REAL_TOLERANCE)
    assert johor.temperature_c == pytest.approx(24.9, abs=REAL_TOLERANCE)
    for row in rows:
        assert row.interval_seconds == 900
        assert row.source == "open_meteo"
        assert row.rainfall_mm == pytest.approx(0.10, abs=REAL_TOLERANCE)
        assert row.precipitation_mm == pytest.approx(0.10, abs=REAL_TOLERANCE)
        assert row.relative_humidity_pct == pytest.approx(100.0, abs=REAL_TOLERANCE)
        assert row.wind_speed_kmh == pytest.approx(3.6, abs=REAL_TOLERANCE)
        assert row.weather_code == 51
        # The fetch time has a column of its own, filled by the database.
        assert row.fetched_at is not None


@pytest.mark.db
def test_the_same_answer_again_inserts_nothing_and_is_a_success(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract LOG-7, WX-9, T-C-04): everything already stored is still a success."""
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(side_effect=lambda request: real_answer(FORECAST))
    first = sync_live(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )
    assert first.records_inserted == 2

    # Rule (contract LOG-7): a run that inserts nothing because all was stored is a success.
    second = sync_live(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert second.status == "success"
    assert second.records_fetched == 2
    assert second.records_inserted == 0
    assert second.error_message is None
    assert count_rows(db_session, WeatherRecord) == 2


@pytest.mark.db
def test_the_first_value_stored_for_an_area_and_time_wins(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-8, T-C-05): a later answer with other numbers changes nothing."""
    # A changed variant of the real answer: the SAME time, other numbers.
    changed_values = load_fixture_json(FORECAST)
    for element in changed_values:
        element["current"]["temperature_2m"] = 31.5
        element["current"]["rain"] = 7.5
        element["current"]["weather_code"] = 95
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=[real_answer(FORECAST), answer_of(changed_values)]
    )
    sync_live(collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock)

    # Rule (contract WX-8): ON CONFLICT DO NOTHING on (area_code, valid_at).
    second = sync_live(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert second.status == "success"
    assert second.records_inserted == 0
    rows = stored_weather(db_session)
    assert len(rows) == 2
    singapore = stored_row(db_session, "SG", LIVE_VALID_AT)
    johor = stored_row(db_session, "JB", LIVE_VALID_AT)
    assert singapore.temperature_c == pytest.approx(24.2, abs=REAL_TOLERANCE)
    assert johor.temperature_c == pytest.approx(24.9, abs=REAL_TOLERANCE)
    for row in (singapore, johor):
        assert row.rainfall_mm == pytest.approx(0.10, abs=REAL_TOLERANCE)
        assert row.weather_code == 51


@pytest.mark.db
def test_the_later_real_answer_adds_two_rows_with_the_new_time(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-8, T-C-06): a new valid time is a new row per area."""
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=[real_answer(FORECAST), real_answer(FORECAST_LATER)]
    )
    sync_live(collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock)

    # Rule (contract WX-8): exactly one time per area and call, "current.time".
    second = sync_live(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert second.status == "success"
    assert second.records_inserted == 2
    rows = stored_weather(db_session)
    assert [(row.area_code, row.valid_at) for row in rows] == [
        ("JB", LIVE_VALID_AT),
        ("SG", LIVE_VALID_AT),
        ("JB", LATER_VALID_AT),
        ("SG", LATER_VALID_AT),
    ]
    later_johor = stored_row(db_session, "JB", LATER_VALID_AT)
    assert later_johor.temperature_c == pytest.approx(24.8, abs=REAL_TOLERANCE)
    assert later_johor.relative_humidity_pct == pytest.approx(99.0, abs=REAL_TOLERANCE)
    assert later_johor.wind_speed_kmh == pytest.approx(3.9, abs=REAL_TOLERANCE)


# ---------------------------------------------------------------------
# T-C-07: answers that are not a list of two locations
# ---------------------------------------------------------------------
def test_the_real_400_answer_is_a_failed_run_and_its_text_is_never_logged(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule (contract WX-3, WX-9, HTTP-4, T-C-07): "http 400", one request, no reason text."""
    caplog.set_level(logging.DEBUG, logger="app")
    route = respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: real_answer(BAD_VARIABLE_400, status=400)
    )

    # Rule (contract WX-9): the call was not ok, so the run is failed.
    outcome = sync_live(
        collector_client, no_database, collector_settings, recorded_waits, fake_clock
    )

    assert outcome == RunOutcome(
        status="failed",
        records_fetched=0,
        records_inserted=0,
        attempt_count=1,
        http_status=400,
        error_message="http 400",
    )
    # A 400 is not retried.
    assert route.call_count == 1
    assert recorded_waits == []
    for word in ERROR_BODY_WORDS:
        assert word not in caplog.text
        assert word not in (outcome.error_message or "")


def _one_element() -> Any:
    """A changed variant: the real answer cut to its first element."""
    return load_fixture_json(FORECAST)[:1]


def _three_elements() -> Any:
    """A changed variant: the first element of the real answer repeated as a third one."""
    changed = load_fixture_json(FORECAST)
    return [*changed, copy.deepcopy(changed[0])]


def _text_as_second_element() -> Any:
    """A changed variant: the second element replaced by a text."""
    changed = load_fixture_json(FORECAST)
    return [changed[0], "not an object"]


def _error_object() -> Any:
    """The real error body of Open-Meteo (it normally arrives with status 400)."""
    return load_fixture_json(BAD_VARIABLE_400)


@pytest.mark.parametrize(
    "build_broken_payload",
    [_error_object, _one_element, _three_elements, _text_as_second_element],
    ids=["error-object", "one-element", "three-elements", "text-element"],
)
def test_a_200_answer_of_the_wrong_shape_is_a_failed_run(
    build_broken_payload: Callable[[], Any],
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule (contract WX-3, WX-9, T-C-07): not a list of 2 objects gives one fixed message."""
    caplog.set_level(logging.DEBUG, logger="app")
    broken_payload = build_broken_payload()
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: answer_of(broken_payload)
    )

    # Rule (contract WX-3): ResponseShapeError("not a list of 2 locations").
    outcome = sync_live(
        collector_client, no_database, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "failed"
    assert outcome.error_message == "invalid response: not a list of 2 locations"
    assert outcome.records_inserted == 0
    assert outcome.http_status == 200
    for word in ERROR_BODY_WORDS:
        assert word not in caplog.text


def test_the_parser_raises_a_shape_error_with_a_fixed_reason() -> None:
    """Rule (contract WX-3): the reason is fixed words and never a piece of the answer."""
    with pytest.raises(ResponseShapeError) as caught:
        weather_service.parse_forecast(load_fixture_json(BAD_VARIABLE_400))
    assert caught.value.reason == "not a list of 2 locations"

    with pytest.raises(ResponseShapeError) as caught:
        weather_service.parse_archive({"error": True, "reason": "anything"})
    assert caught.value.reason == "not a list of 2 locations"


def test_a_body_that_is_not_json_is_a_failed_run(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-9, T-C-07): a body that is not JSON gives "invalid JSON"."""
    # A broken body made for this test: the real answer cut in the middle.
    broken_body = load_fixture_text(FORECAST).encode("utf-8")[:200]
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: httpx.Response(200, content=broken_body)
    )

    outcome = sync_live(
        collector_client, no_database, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "failed"
    assert outcome.error_message == "invalid JSON"
    assert outcome.records_inserted == 0


# ---------------------------------------------------------------------
# T-C-08: one area unusable, the other still used
# ---------------------------------------------------------------------
def _johor_without_current() -> tuple[Any, str]:
    """A broken variant: the Johor element has no "current" block."""
    broken = load_fixture_json(FORECAST)
    del broken[1]["current"]
    return broken, "JB: current missing"


def _johor_with_fahrenheit() -> tuple[Any, str]:
    """A changed variant: the Johor temperature unit is Fahrenheit."""
    changed = load_fixture_json(FORECAST)
    changed[1]["current_units"]["temperature_2m"] = "\N{DEGREE SIGN}F"
    return changed, "JB: unexpected unit"


def _johor_without_a_unit() -> tuple[Any, str]:
    """A broken variant: the Johor answer names no unit for the wind speed."""
    broken = load_fixture_json(FORECAST)
    del broken[1]["current_units"]["wind_speed_10m"]
    return broken, "JB: unexpected unit"


def _johor_without_units() -> tuple[Any, str]:
    """A broken variant: the Johor element has no "current_units" block at all."""
    broken = load_fixture_json(FORECAST)
    del broken[1]["current_units"]
    return broken, "JB: unexpected unit"


def _singapore_in_miles_per_hour() -> tuple[Any, str]:
    """A changed variant: the Singapore wind speed comes in mph."""
    changed = load_fixture_json(FORECAST)
    changed[0]["current_units"]["wind_speed_10m"] = "mp/h"
    return changed, "SG: unexpected unit"


@pytest.mark.parametrize(
    "build_variant",
    [
        _johor_without_current,
        _johor_with_fahrenheit,
        _johor_without_a_unit,
        _johor_without_units,
        _singapore_in_miles_per_hour,
    ],
    ids=["no-current", "fahrenheit", "unit-missing", "no-units-block", "sg-mph"],
)
def test_one_unusable_area_is_named_and_the_other_is_still_parsed(
    build_variant: Callable[[], tuple[Any, str]],
) -> None:
    """Rule (contract WX-4, WX-5, T-C-08): one entry in area_problems, the other area is used."""
    broken_payload, expected_problem = build_variant()
    unusable_area = expected_problem[:2]
    usable_area = "SG" if unusable_area == "JB" else "JB"

    # Rule (contract WX-5): units are checked, not assumed.
    parsed = weather_service.parse_forecast(broken_payload)

    assert parsed.area_problems == (expected_problem,)
    assert [row.area_code for row in parsed.rows] == [usable_area]
    assert parsed.rows[0].valid_at == LIVE_VALID_AT
    assert parsed.elements == 2


@pytest.mark.db
@pytest.mark.parametrize(
    "build_variant", [_johor_without_current, _johor_with_fahrenheit], ids=["no-current", "unit"]
)
def test_a_run_with_one_unusable_area_is_partial_and_stores_the_other(
    build_variant: Callable[[], tuple[Any, str]],
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-9, T-C-08): partial; the message names the area; SG is stored."""
    broken_payload, expected_problem = build_variant()
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: answer_of(broken_payload)
    )

    # Rule (contract WX-9): at least one row and an entry in area_problems is "partial".
    outcome = sync_live(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.records_fetched == 2
    assert outcome.records_inserted == 1
    assert outcome.error_message == expected_problem
    rows = stored_weather(db_session)
    assert [(row.area_code, row.valid_at) for row in rows] == [("SG", LIVE_VALID_AT)]
    assert rows[0].temperature_c == pytest.approx(24.2, abs=REAL_TOLERANCE)


def test_a_run_in_which_no_area_is_usable_is_failed(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-9): "no area gave a row" is failed, and nothing is stored."""
    # A broken variant: neither element has a "current" block.
    broken_payload = load_fixture_json(FORECAST)
    for element in broken_payload:
        del element["current"]
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: answer_of(broken_payload)
    )

    outcome = sync_live(
        collector_client, no_database, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "failed"
    assert outcome.records_fetched == 2
    assert outcome.records_inserted == 0
    assert outcome.error_message == "SG: current missing; JB: current missing"


# ---------------------------------------------------------------------
# T-C-09: the cleaning of values
# ---------------------------------------------------------------------
# (Open-Meteo name, column of weather_records)
VARIABLE_COLUMNS: dict[str, str] = {
    "temperature_2m": "temperature_c",
    "rain": "rainfall_mm",
    "precipitation": "precipitation_mm",
    "relative_humidity_2m": "relative_humidity_pct",
    "wind_speed_10m": "wind_speed_kmh",
    "weather_code": "weather_code",
}


@pytest.mark.parametrize("variable", sorted(VARIABLE_COLUMNS))
def test_a_null_value_is_stored_as_null_and_is_not_a_problem(variable: str) -> None:
    """Rule (contract WX-7, T-C-09): null stays NULL, never 0, and nothing is counted."""
    changed_payload = forecast_with(0, **{variable: None})

    parsed = weather_service.parse_forecast(changed_payload)

    singapore = parsed.rows[0]
    assert singapore.area_code == "SG"
    assert getattr(singapore, VARIABLE_COLUMNS[variable]) is None
    assert parsed.values_dropped == 0
    assert parsed.area_problems == ()
    assert parsed.empty_times == 0


def test_an_absent_value_is_stored_as_null_and_is_not_a_problem() -> None:
    """Rule (contract WX-7): a variable the answer does not hold is NULL, not zero."""
    # A changed variant: the Singapore "current" block has no rain value.
    changed_payload = load_fixture_json(FORECAST)
    del changed_payload[0]["current"]["rain"]

    parsed = weather_service.parse_forecast(changed_payload)

    assert parsed.rows[0].rainfall_mm is None
    assert parsed.rows[0].precipitation_mm == pytest.approx(0.10)
    assert parsed.values_dropped == 0


@pytest.mark.parametrize(
    ("variable", "bad_value"),
    [
        ("relative_humidity_2m", 150),
        ("relative_humidity_2m", -1),
        ("rain", -1),
        ("precipitation", -0.5),
        ("precipitation", 10_001),
        ("weather_code", 120),
        ("weather_code", -1),
        ("weather_code", 3.5),
        ("weather_code", True),
        ("weather_code", "51"),
        ("temperature_2m", float("nan")),
        ("temperature_2m", float("inf")),
        ("temperature_2m", float("-inf")),
        ("temperature_2m", True),
        ("temperature_2m", "24.2"),
        ("temperature_2m", [24.2]),
        ("temperature_2m", 1e39),
        ("temperature_2m", -101),
        ("temperature_2m", 10**400),
        ("wind_speed_10m", 5000),
        ("wind_speed_10m", -3.6),
        ("rain", 10**400),
    ],
)
def test_a_value_that_cannot_be_used_is_null_and_counted(variable: str, bad_value: Any) -> None:
    """Rule (contract WX-7, T-C-09): out of range, NaN, a bool or a text becomes NULL."""
    # A changed variant of the real answer: one Singapore value replaced.
    changed_payload = forecast_with(0, **{variable: bad_value})

    # Rule (contract WX-7): no exception leaves the parser, also for a huge integer.
    parsed = weather_service.parse_forecast(changed_payload)

    assert parsed.values_dropped == 1
    assert parsed.area_problems == ()
    singapore, johor = parsed.rows
    assert getattr(singapore, VARIABLE_COLUMNS[variable]) is None
    # Every other Singapore column still holds its real value.
    kept = {
        column: getattr(singapore, column)
        for name, column in VARIABLE_COLUMNS.items()
        if name != variable
    }
    assert all(value is not None for value in kept.values())
    # The other area is untouched.
    assert johor.temperature_c == pytest.approx(24.9)
    assert johor.weather_code == 51


def test_values_at_the_edge_of_their_range_are_kept() -> None:
    """Rule (contract WX-7): 0 and 100 percent, 0 mm, code 0 and 99, and 3.0 as a code."""
    changed_payload = forecast_with(
        0, relative_humidity_2m=0, rain=0, precipitation=0.0, wind_speed_10m=0, weather_code=3.0
    )
    changed_payload[1]["current"].update(
        relative_humidity_2m=100, weather_code=99, temperature_2m=-100, wind_speed_10m=1000
    )

    parsed = weather_service.parse_forecast(changed_payload)

    assert parsed.values_dropped == 0
    singapore, johor = parsed.rows
    assert singapore.relative_humidity_pct == 0.0
    assert singapore.rainfall_mm == 0.0
    assert singapore.precipitation_mm == 0.0
    assert singapore.wind_speed_kmh == 0.0
    assert singapore.weather_code == 3
    assert isinstance(singapore.weather_code, int)
    assert johor.relative_humidity_pct == 100.0
    assert johor.weather_code == 99
    assert johor.temperature_c == -100.0
    assert johor.wind_speed_kmh == 1000.0


def test_every_kept_number_is_finite() -> None:
    """Rule (contract WX-7): what the parser keeps can be stored in a REAL column."""
    parsed = weather_service.parse_forecast(load_fixture_json(FORECAST))

    for row in parsed.rows:
        for column in ("temperature_c", "rainfall_mm", "precipitation_mm", "wind_speed_kmh"):
            assert math.isfinite(getattr(row, column))


def test_six_nulls_build_no_row_for_that_area() -> None:
    """Rule (contract WX-7, T-C-09): an empty row would block the real values later."""
    # A changed variant: all six Singapore values are null.
    changed_payload = forecast_with(0, **dict.fromkeys(VARIABLE_COLUMNS))

    parsed = weather_service.parse_forecast(changed_payload)

    assert [row.area_code for row in parsed.rows] == ["JB"]
    assert parsed.empty_times == 1
    assert parsed.values_dropped == 0
    assert parsed.area_problems == ()


def test_six_unusable_values_build_no_row_and_are_all_counted() -> None:
    """Rule (contract WX-7): when cleaning leaves six NULLs, no row is built either."""
    # A changed variant: all six Singapore values are out of range.
    changed_payload = forecast_with(
        0,
        temperature_2m=500,
        rain=-1,
        precipitation=-1,
        relative_humidity_2m=150,
        wind_speed_10m=5000,
        weather_code=120,
    )

    parsed = weather_service.parse_forecast(changed_payload)

    assert [row.area_code for row in parsed.rows] == ["JB"]
    assert parsed.values_dropped == 6
    assert parsed.empty_times == 1


def test_a_dropped_value_makes_the_run_partial_and_is_sent_as_null(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-7, WX-9): the run is partial, with the fixed message and a NULL."""
    # A changed body: the Singapore humidity is an integer with 400 digits. It
    # is written into the JSON text itself, as a hostile source would send it.
    real_text = load_fixture_text(FORECAST)
    changed_text = real_text.replace(
        '"relative_humidity_2m":100,', f'"relative_humidity_2m":{"9" * 400},', 1
    )
    assert changed_text != real_text
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: httpx.Response(200, content=changed_text.encode("utf-8"))
    )
    captured = capture_inserts(monkeypatch)
    stub = StubSession()

    outcome = sync_live(
        collector_client, lambda: stub, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == "1 value(s) out of range, not stored"
    assert outcome.records_fetched == 2
    assert outcome.records_inserted == 2
    assert stub.commits == 1
    by_area = {row["area_code"]: row for row in captured}
    assert by_area["SG"]["relative_humidity_pct"] is None
    assert by_area["JB"]["relative_humidity_pct"] == pytest.approx(100.0)
    # The other Singapore values are still sent.
    assert by_area["SG"]["temperature_c"] == pytest.approx(24.2)


def test_an_area_without_values_makes_the_run_partial(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-9): "<n> area-time(s) without values" is part of the message."""
    changed_payload = forecast_with(1, **dict.fromkeys(VARIABLE_COLUMNS))
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: answer_of(changed_payload)
    )
    captured = capture_inserts(monkeypatch)
    stub = StubSession()

    outcome = sync_live(
        collector_client, lambda: stub, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == "1 area-time(s) without values"
    assert [row["area_code"] for row in captured] == ["SG"]


# ---------------------------------------------------------------------
# T-C-10: the time, the offset and the interval
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("time_text", "utc_offset_seconds", "expected"),
    [
        # Local time without an offset: the offset of the same element is taken off.
        ("2026-11-15T01:30", 28800, datetime(2026, 11, 14, 17, 30, tzinfo=UTC)),
        ("2026-11-15T01:30", 0, datetime(2026, 11, 15, 1, 30, tzinfo=UTC)),
        ("2026-11-15T01:30", 3600, datetime(2026, 11, 15, 0, 30, tzinfo=UTC)),
        ("2026-11-15T01:30", -18000, datetime(2026, 11, 15, 6, 30, tzinfo=UTC)),
        # A text that carries its own offset: that offset is used.
        ("2026-11-15T01:30+08:00", 0, datetime(2026, 11, 14, 17, 30, tzinfo=UTC)),
        ("2026-11-14T17:30:00+00:00", 28800, datetime(2026, 11, 14, 17, 30, tzinfo=UTC)),
    ],
)
def test_the_valid_time_is_converted_to_utc(
    time_text: str, utc_offset_seconds: int, expected: datetime
) -> None:
    """Rule (contract WX-6, T-C-10): local text plus offset, or a text with its own offset."""
    # A changed variant: the time text and the offset of the Singapore element.
    changed_payload = forecast_with(0, time=time_text)
    changed_payload[0]["utc_offset_seconds"] = utc_offset_seconds

    parsed = weather_service.parse_forecast(changed_payload)

    singapore = parsed.rows[0]
    assert singapore.area_code == "SG"
    assert singapore.valid_at == expected
    assert singapore.valid_at.utcoffset() is not None
    assert singapore.valid_at.utcoffset().total_seconds() == 0
    # The Johor element was not changed.
    assert parsed.rows[1].valid_at == LIVE_VALID_AT


@pytest.mark.parametrize(
    "broken_time",
    ["not-a-date", "", "2026-13-45T01:30", 1763141400, None, ["2026-11-15T01:30"]],
    ids=["words", "empty", "month-13", "number", "null", "list"],
)
def test_a_time_that_is_no_date_makes_only_that_area_unusable(broken_time: Any) -> None:
    """Rule (contract WX-6, T-C-10): "no usable time" for one area, never an exception."""
    broken_payload = forecast_with(1, time=broken_time)

    parsed = weather_service.parse_forecast(broken_payload)

    assert parsed.area_problems == ("JB: no usable time",)
    assert [row.area_code for row in parsed.rows] == ["SG"]


def test_a_date_at_the_edge_of_the_calendar_is_no_usable_time() -> None:
    """Rule (contract WX-6): the arithmetic that overflows is caught, not raised."""
    # A broken variant: the first day the calendar can hold, minus eight hours.
    broken_payload = forecast_with(0, time="0001-01-01T00:00")

    parsed = weather_service.parse_forecast(broken_payload)

    assert parsed.area_problems == ("SG: no usable time",)
    assert [row.area_code for row in parsed.rows] == ["JB"]


@pytest.mark.parametrize(
    "broken_offset",
    [10**12, -(10**12), 86_401, True, "28800", 28800.0, None],
    ids=["huge", "huge-negative", "over-one-day", "bool", "text", "float", "null"],
)
def test_an_offset_that_cannot_be_used_makes_only_that_area_unusable(broken_offset: Any) -> None:
    """Rule (contract WX-4, T-C-10): the offset is a whole number within one day."""
    broken_payload = load_fixture_json(FORECAST)
    broken_payload[0]["utc_offset_seconds"] = broken_offset

    parsed = weather_service.parse_forecast(broken_payload)

    assert parsed.area_problems == ("SG: no usable time",)
    assert [row.area_code for row in parsed.rows] == ["JB"]
    assert parsed.rows[0].valid_at == LIVE_VALID_AT


def test_a_missing_offset_makes_that_area_unusable() -> None:
    """Rule (contract WX-4): without utc_offset_seconds a local time cannot be trusted."""
    broken_payload = load_fixture_json(FORECAST)
    del broken_payload[1]["utc_offset_seconds"]

    parsed = weather_service.parse_forecast(broken_payload)

    assert parsed.area_problems == ("JB: no usable time",)
    assert [row.area_code for row in parsed.rows] == ["SG"]


@pytest.mark.parametrize(
    "broken_interval",
    [0, -900, 10**9, 86_401, True, "900", 900.0, None],
    ids=["zero", "negative", "huge", "over-one-day", "bool", "text", "float", "null"],
)
def test_an_interval_that_cannot_be_used_makes_only_that_area_unusable(
    broken_interval: Any,
) -> None:
    """Rule (contract WX-4, T-C-10): interval is a whole number from 1 to one day."""
    broken_payload = forecast_with(0, interval=broken_interval)

    parsed = weather_service.parse_forecast(broken_payload)

    assert parsed.area_problems == ("SG: no usable interval",)
    assert [row.area_code for row in parsed.rows] == ["JB"]
    assert parsed.rows[0].interval_seconds == 900


@pytest.mark.parametrize("interval", [1, 3600, 86_400])
def test_the_interval_of_the_answer_is_what_is_stored(interval: int) -> None:
    """Rule (contract WX-4, WX-7): interval_seconds is read from the answer, not assumed."""
    changed_payload = forecast_with(0, interval=interval)

    parsed = weather_service.parse_forecast(changed_payload)

    assert parsed.rows[0].interval_seconds == interval
    assert parsed.rows[1].interval_seconds == 900
    assert parsed.area_problems == ()


# ---------------------------------------------------------------------
# T-C-11: retries
# ---------------------------------------------------------------------
def test_a_timeout_followed_by_an_answer_counts_two_attempts(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract LOG-8, HTTP-4, T-C-11): one retry gives attempt_count 2 and a success."""
    route = respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=[httpx.ReadTimeout, real_answer(FORECAST)]
    )
    captured = capture_inserts(monkeypatch)
    stub = StubSession()

    # Rule (contract HTTP-4): a timeout is retried.
    outcome = sync_live(
        collector_client, lambda: stub, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "success"
    assert outcome.attempt_count == 2
    assert outcome.http_status == 200
    assert outcome.records_inserted == 2
    assert route.call_count == 2
    assert len(captured) == 2
    # The wait went through the injected function: 1 second plus up to 1 second of jitter.
    assert len(recorded_waits) == 1
    assert 1.0 <= recorded_waits[0] <= 2.0


def test_timeouts_until_the_attempts_run_out_give_one_failed_outcome(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract CV-3, LOG-8, LOG-9, T-C-11): no exception; failed; no status received."""
    assert collector_settings.http_max_retries == 2
    # Exactly three items: the first request and the two retries.
    route = respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=[httpx.ReadTimeout, httpx.ReadTimeout, httpx.ReadTimeout]
    )

    # Rule (contract CV-3): the service returns a failure, it does not raise.
    outcome = sync_live(
        collector_client, no_database, collector_settings, recorded_waits, fake_clock
    )

    assert outcome == RunOutcome(
        status="failed",
        records_fetched=0,
        records_inserted=0,
        attempt_count=3,
        http_status=None,
        error_message="transport error: ReadTimeout",
    )
    assert route.call_count == 3
    assert len(recorded_waits) == 2


def test_a_503_that_stays_is_a_failed_run_with_that_status(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HTTP-4, LOG-9): a 5xx is retried, then the run is failed with "http 503"."""
    settings = make_collector_settings(http_max_retries=1)
    route = respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=[httpx.Response(503), httpx.Response(503)]
    )

    outcome = sync_live(collector_client, no_database, settings, recorded_waits, fake_clock)

    assert outcome.status == "failed"
    assert outcome.error_message == "http 503"
    assert outcome.http_status == 503
    assert outcome.attempt_count == 2
    assert route.call_count == 2
    assert len(recorded_waits) == 1


# ---------------------------------------------------------------------
# T-C-12: the data transaction fails
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_session_that_cannot_be_opened_gives_a_failed_run(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-9, CV-3, T-C-12): a SQLAlchemyError is a failed outcome, not a raise."""
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(side_effect=lambda request: real_answer(FORECAST))
    # The live run asks for exactly one session; that one fails.
    sessions = failing_sessions(worker_sessions, fail_on_calls={1})

    outcome = sync_live(collector_client, sessions, collector_settings, recorded_waits, fake_clock)

    assert outcome.status == "failed"
    assert outcome.records_fetched == 2
    assert outcome.records_inserted == 0
    assert outcome.http_status == 200
    assert outcome.error_message is not None
    assert outcome.error_message.startswith("database error: OperationalError")
    # Only the class name (and a state code) of the error: never its text.
    assert "failing_sessions" not in outcome.error_message
    assert count_rows(db_session, WeatherRecord) == 0


@pytest.mark.db
def test_an_error_after_the_insert_rolls_the_rows_back(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule (contract CV-7, WX-9, T-C-12): one data transaction; a failure stores nothing."""
    caplog.set_level(logging.DEBUG, logger="app")
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(side_effect=lambda request: real_answer(FORECAST))
    real_insert = weather_records_repo.insert_weather_rows
    statement_text = "INSERT statement text that must not be logged"

    def insert_then_fail(session: Session, rows: Sequence[Mapping[str, Any]]) -> int:
        # The rows really reach the database, then the transaction breaks.
        assert real_insert(session, rows) == 2
        raise OperationalError(statement_text, None, RuntimeError("connection lost in a test"))

    monkeypatch.setattr(weather_records_repo, "insert_weather_rows", insert_then_fail)

    outcome = sync_live(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "failed"
    assert outcome.records_inserted == 0
    assert outcome.error_message is not None
    assert outcome.error_message.startswith("database error: OperationalError")
    assert statement_text not in outcome.error_message
    assert statement_text not in caplog.text
    # Rule (contract CV-7): leaving the "with" block rolled the insert back.
    assert count_rows(db_session, WeatherRecord) == 0


# ---------------------------------------------------------------------
# T-C-13: the real archive answer
# ---------------------------------------------------------------------
def test_real_archive_answer_gives_48_hourly_rows() -> None:
    """Rule (contract WX-11, WX-12, WX-17, T-C-13): 24 hours for each of the two areas."""
    payload = load_fixture_json(ARCHIVE_ONE_DAY)

    # Rule (contract WX-11): index i of every list belongs to hourly.time[i].
    parsed = weather_service.parse_archive(payload)

    assert len(parsed.rows) == 48
    assert parsed.elements == 2
    assert parsed.area_problems == ()
    assert parsed.values_dropped == 0
    assert parsed.empty_times == 0
    assert [row.area_code for row in parsed.rows] == ["SG"] * 24 + ["JB"] * 24
    # Rule (contract WX-12): 3600 is a constant; the answer has no "interval" key.
    assert "interval" not in payload[0]["hourly"]
    assert {row.interval_seconds for row in parsed.rows} == {3600}
    assert {row.source for row in parsed.rows} == {"open_meteo_archive"}

    first = parsed.rows[0]
    # "2026-11-01T00:00" in Singapore is 16:00 UTC on 31 October.
    assert first.valid_at == ARCHIVE_FIRST_VALID_AT
    assert first.temperature_c == pytest.approx(26.4)
    assert first.relative_humidity_pct == pytest.approx(91.0)
    assert first.rainfall_mm == pytest.approx(0.0)
    assert first.precipitation_mm == pytest.approx(0.0)
    assert first.weather_code == 3
    assert first.wind_speed_kmh == pytest.approx(4.2)

    # Hour 14 of the day (index 14): the rain of that hour, read from the file.
    hour_14 = parsed.rows[14]
    assert hour_14.valid_at == datetime(2026, 11, 1, 6, 0, tzinfo=UTC)
    assert hour_14.rainfall_mm == pytest.approx(3.40)
    assert hour_14.weather_code == 63
    assert parsed.rows[23].valid_at == datetime(2026, 11, 1, 15, 0, tzinfo=UTC)

    # Rule (contract WX-17): ERA5 gives both areas the same numbers; both are kept.
    for singapore, johor in zip(parsed.rows[:24], parsed.rows[24:], strict=True):
        assert johor.valid_at == singapore.valid_at
        assert johor.temperature_c == singapore.temperature_c
        assert johor.wind_speed_kmh == singapore.wind_speed_kmh


def test_an_archive_batch_of_the_real_answer_is_a_success(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-16, T-C-13): records_fetched is the area-hours that have a value."""
    respx_mock.get(OPEN_METEO_ARCHIVE_URL, params__eq=EXPECTED_ARCHIVE_PARAMS_1_NOVEMBER).mock(
        side_effect=lambda request: real_answer(ARCHIVE_ONE_DAY)
    )
    captured = capture_inserts(monkeypatch)
    stub = StubSession()

    outcome = backfill_one_november(
        collector_client, lambda: stub, collector_settings, recorded_waits, fake_clock
    )

    assert outcome == RunOutcome(
        status="success",
        records_fetched=48,
        records_inserted=48,
        attempt_count=1,
        http_status=200,
        error_message=None,
    )
    assert stub.commits == 1
    assert len(captured) == 48
    assert {row["interval_seconds"] for row in captured} == {3600}
    assert {row["source"] for row in captured} == {"open_meteo_archive"}
    # The repository is never handed an id or a fetch time (they belong to the database).
    assert all("id" not in row and "fetched_at" not in row for row in captured)


# ---------------------------------------------------------------------
# T-C-14: archive hours without values (the usual cause: not published yet)
# ---------------------------------------------------------------------
def test_empty_archive_hours_build_no_row() -> None:
    """Rule (contract WX-15, T-C-14): 16 null hours per area are skipped, not stored as 0."""
    payload = load_fixture_json(ARCHIVE_WITH_NULLS)

    parsed = weather_service.parse_archive(payload)

    # 8 hours with values for each of the 2 areas; 16 empty hours for each.
    assert len(parsed.rows) == 16
    assert parsed.empty_times == 32
    assert parsed.values_dropped == 0
    assert parsed.area_problems == ()
    assert [row.area_code for row in parsed.rows] == ["SG"] * 8 + ["JB"] * 8
    # The last hour that has values is 07:00 local, which is 23:00 UTC on 8 November.
    assert max(row.valid_at for row in parsed.rows) == datetime(2026, 11, 8, 23, 0, tzinfo=UTC)
    for row in parsed.rows:
        assert row.temperature_c is not None
        assert row.rainfall_mm is not None
        assert row.weather_code is not None
    # A real value of zero rain stays zero; it is not confused with "missing".
    assert parsed.rows[1].rainfall_mm == 0.0


def test_a_batch_with_empty_hours_is_partial_with_the_no_row_stored_text(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-16, T-C-14): partial, 16 fetched, and the fixed message."""
    respx_mock.get(OPEN_METEO_ARCHIVE_URL).mock(
        side_effect=lambda request: real_answer(ARCHIVE_WITH_NULLS)
    )
    captured = capture_inserts(monkeypatch)
    stub = StubSession()

    outcome = backfill_one_november(
        collector_client,
        lambda: stub,
        collector_settings,
        recorded_waits,
        fake_clock,
        day=date(2026, 11, 9),
    )

    assert outcome.status == "partial"
    assert outcome.records_fetched == 16
    assert outcome.records_inserted == 16
    # The text says what was done ("no row stored"), not why the hours were
    # empty: the answer of the source gives no reason.
    assert outcome.error_message == "32 area-hour(s) without values (no row stored)"
    assert len(captured) == 16


def test_a_batch_in_which_no_hour_has_a_value_is_failed(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-16): "no area-hour had a value" is failed; nothing is stored."""
    # A changed variant of the real answer: every value of every hour is null.
    changed_payload = load_fixture_json(ARCHIVE_WITH_NULLS)
    for element in changed_payload:
        for name, values in element["hourly"].items():
            if name != "time":
                element["hourly"][name] = [None] * len(values)
    respx_mock.get(OPEN_METEO_ARCHIVE_URL).mock(
        side_effect=lambda request: answer_of(changed_payload)
    )

    outcome = backfill_one_november(
        collector_client,
        no_database,
        collector_settings,
        recorded_waits,
        fake_clock,
        day=date(2026, 11, 9),
    )

    assert outcome.status == "failed"
    assert outcome.records_fetched == 0
    assert outcome.records_inserted == 0


# ---------------------------------------------------------------------
# T-C-15: a live row and an archive row for the same area and time
# ---------------------------------------------------------------------
def _live_answer_at_an_archive_hour() -> Any:
    """A changed variant of the real live answer: its time is moved to an archive hour.

    "2026-11-01T08:00" is hour 8 of the real archive answer of 1 November
    (00:00 UTC). The live numbers stay as they are (24.2 and 24.9 degrees);
    the archive holds 26.1 degrees for that hour.
    """
    changed = load_fixture_json(FORECAST)
    for element in changed:
        element["current"]["time"] = "2026-11-01T08:00"
    return changed


SHARED_VALID_AT = datetime(2026, 11, 1, 0, 0, tzinfo=UTC)


@pytest.mark.db
def test_a_live_row_stays_when_the_archive_row_arrives_later(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-13, T-C-15): the archive never overwrites a live row."""
    changed_live = _live_answer_at_an_archive_hour()
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: answer_of(changed_live)
    )
    respx_mock.get(OPEN_METEO_ARCHIVE_URL).mock(
        side_effect=lambda request: real_answer(ARCHIVE_ONE_DAY)
    )
    live = sync_live(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )
    assert live.records_inserted == 2

    # Rule (contract WX-13): the same ON CONFLICT DO NOTHING; the archive row is dropped.
    archive = backfill_one_november(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert archive.status == "success"
    assert archive.records_fetched == 48
    assert archive.records_inserted == 46
    assert count_rows(db_session, WeatherRecord) == 48
    for area_code, live_temperature in (("SG", 24.2), ("JB", 24.9)):
        row = stored_row(db_session, area_code, SHARED_VALID_AT)
        assert row.source == "open_meteo"
        assert row.interval_seconds == 900
        assert row.temperature_c == pytest.approx(live_temperature, abs=REAL_TOLERANCE)
    # The hour before it came from the archive.
    neighbour = stored_row(db_session, "SG", datetime(2026, 10, 31, 23, 0, tzinfo=UTC))
    assert neighbour.source == "open_meteo_archive"
    assert neighbour.interval_seconds == 3600


@pytest.mark.db
def test_an_archive_row_stays_when_the_live_row_arrives_later(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-8, WX-13, T-C-15): whichever row was stored first stays."""
    changed_live = _live_answer_at_an_archive_hour()
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: answer_of(changed_live)
    )
    respx_mock.get(OPEN_METEO_ARCHIVE_URL).mock(
        side_effect=lambda request: real_answer(ARCHIVE_ONE_DAY)
    )
    archive = backfill_one_november(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )
    assert archive.records_inserted == 48

    live = sync_live(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert live.status == "success"
    assert live.records_fetched == 2
    assert live.records_inserted == 0
    assert count_rows(db_session, WeatherRecord) == 48
    for area_code in ("SG", "JB"):
        row = stored_row(db_session, area_code, SHARED_VALID_AT)
        assert row.source == "open_meteo_archive"
        assert row.interval_seconds == 3600
        # 26.1 is the archive value of that hour; the live value was 24.2 or 24.9.
        assert row.temperature_c == pytest.approx(26.1, abs=REAL_TOLERANCE)


@pytest.mark.db
def test_archive_rows_are_stored_with_3600_seconds_and_nulls_stay_missing(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-12, WX-15): 16 rows for the day with nulls; no row for an empty hour."""
    respx_mock.get(OPEN_METEO_ARCHIVE_URL).mock(
        side_effect=lambda request: real_answer(ARCHIVE_WITH_NULLS)
    )

    outcome = backfill_one_november(
        collector_client,
        worker_sessions,
        collector_settings,
        recorded_waits,
        fake_clock,
        day=date(2026, 11, 9),
    )

    assert outcome.status == "partial"
    assert outcome.records_inserted == 16
    rows = stored_weather(db_session)
    assert len(rows) == 16
    assert {row.interval_seconds for row in rows} == {3600}
    assert {row.source for row in rows} == {"open_meteo_archive"}
    # A missed hour stays missing: nothing is stored for 08:00 local (00:00 UTC) or later.
    assert max(row.valid_at for row in rows) == datetime(2026, 11, 8, 23, 0, tzinfo=UTC)
    assert all(row.temperature_c is not None for row in rows)


# ---------------------------------------------------------------------
# T-C-16: archive lists that do not fit together
# ---------------------------------------------------------------------
def _johor_rain_one_short() -> tuple[Any, str]:
    """A broken variant: the Johor rain list has 23 values for 24 times."""
    broken = load_fixture_json(ARCHIVE_ONE_DAY)
    broken[1]["hourly"]["rain"] = broken[1]["hourly"]["rain"][:-1]
    return broken, "JB: hourly lists differ"


def _johor_wind_missing() -> tuple[Any, str]:
    """A broken variant: the Johor answer has no wind speed list."""
    broken = load_fixture_json(ARCHIVE_ONE_DAY)
    del broken[1]["hourly"]["wind_speed_10m"]
    return broken, "JB: hourly lists differ"


def _johor_time_one_long() -> tuple[Any, str]:
    """A broken variant: the Johor time list has one more entry than the value lists."""
    broken = load_fixture_json(ARCHIVE_ONE_DAY)
    broken[1]["hourly"]["time"].append("2026-11-02T00:00")
    return broken, "JB: hourly lists differ"


def _johor_code_is_a_number() -> tuple[Any, str]:
    """A broken variant: the Johor weather codes are one number, not a list."""
    broken = load_fixture_json(ARCHIVE_ONE_DAY)
    broken[1]["hourly"]["weather_code"] = 3
    return broken, "JB: hourly lists differ"


def _johor_hourly_unit_changed() -> tuple[Any, str]:
    """A changed variant: the Johor rain comes in inches."""
    changed = load_fixture_json(ARCHIVE_ONE_DAY)
    changed[1]["hourly_units"]["rain"] = "inch"
    return changed, "JB: unexpected unit"


def _johor_hour_is_no_date() -> tuple[Any, str]:
    """A broken variant: one Johor hour is a text that is no date."""
    broken = load_fixture_json(ARCHIVE_ONE_DAY)
    broken[1]["hourly"]["time"][5] = "not-a-date"
    return broken, "JB: no usable time"


@pytest.mark.parametrize(
    "build_variant",
    [
        _johor_rain_one_short,
        _johor_wind_missing,
        _johor_time_one_long,
        _johor_code_is_a_number,
        _johor_hourly_unit_changed,
        _johor_hour_is_no_date,
    ],
    ids=["list-short", "list-missing", "time-long", "not-a-list", "unit", "bad-hour"],
)
def test_an_archive_area_that_does_not_fit_is_unusable_and_the_other_is_used(
    build_variant: Callable[[], tuple[Any, str]],
) -> None:
    """Rule (contract WX-11, WX-5, T-C-16): one entry in area_problems; SG keeps 24 rows."""
    broken_payload, expected_problem = build_variant()

    parsed = weather_service.parse_archive(broken_payload)

    assert parsed.area_problems == (expected_problem,)
    assert [row.area_code for row in parsed.rows] == ["SG"] * 24
    assert parsed.rows[0].valid_at == ARCHIVE_FIRST_VALID_AT
    assert parsed.elements == 2


def test_an_archive_value_out_of_range_is_null_and_counted() -> None:
    """Rule (contract WX-12, WX-7): archive values are cleaned like live values."""
    # A changed variant: one Singapore humidity of 150 percent, at hour 3.
    changed_payload = load_fixture_json(ARCHIVE_ONE_DAY)
    changed_payload[0]["hourly"]["relative_humidity_2m"][3] = 150

    parsed = weather_service.parse_archive(changed_payload)

    assert len(parsed.rows) == 48
    assert parsed.values_dropped == 1
    assert parsed.rows[3].relative_humidity_pct is None
    assert parsed.rows[3].temperature_c == pytest.approx(25.4)
    assert parsed.rows[2].relative_humidity_pct == pytest.approx(93.0)


# ---------------------------------------------------------------------
# The repository: what it refuses before any statement
# ---------------------------------------------------------------------
class _NoStatements:
    """A stand-in session that fails the test when a statement is sent."""

    def execute(self, *args: object, **kwargs: object) -> None:
        raise AssertionError("no statement may be sent in this test")


def test_inserting_an_empty_list_sends_no_statement() -> None:
    """Rule (contract 8.1, insert_weather_rows): an empty list returns 0 without a statement."""
    assert weather_records_repo.insert_weather_rows(_NoStatements(), []) == 0  # type: ignore[arg-type]


@pytest.mark.parametrize("database_column", ["id", "fetched_at"])
def test_the_repository_never_sends_id_or_fetched_at(database_column: str) -> None:
    """Rule (contract 8.1, I-13): a row that names id or fetched_at is refused."""
    row = {
        "area_code": "SG",
        "valid_at": LIVE_VALID_AT,
        "interval_seconds": 900,
        "source": "open_meteo",
        database_column: 1,
    }

    with pytest.raises(ValueError):
        weather_records_repo.insert_weather_rows(_NoStatements(), [row])  # type: ignore[arg-type]


# ---------------------------------------------------------------------
# Added after the review of Phase 4 (contract WX-9, WX-15): the message never
# says "stored as NULL" about an area and time of which nothing was stored.
# ---------------------------------------------------------------------
def test_an_area_whose_six_values_are_all_unusable_is_counted_once_as_without_values(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-9): no row for that area; the message does not say 'stored as NULL'."""
    # A changed variant of the real answer: every value of Johor Bahru is far out of range.
    changed_payload = forecast_with(1, **dict.fromkeys(VARIABLE_COLUMNS, 10**9))
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=lambda request: answer_of(changed_payload)
    )
    captured = capture_inserts(monkeypatch)
    stub = StubSession()

    outcome = sync_live(
        collector_client, lambda: stub, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    # Nothing of Johor Bahru was stored, so the text must not claim a stored NULL.
    assert outcome.error_message == (
        "6 value(s) out of range, not stored; 1 area-time(s) without values"
    )
    assert [row["area_code"] for row in captured] == ["SG"]
