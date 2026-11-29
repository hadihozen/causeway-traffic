"""Tests of the public-holiday collector: Nager.Date (Singapore) and the holidays library (Johor).

Code under test: app/services/holiday_service.py and the holiday part of
app/repositories/holidays.py (Phase 4 contract, sections 9.1 to 9.3; test
plan 14.5, cases T-C-19 to T-C-34 and T-C-44).

What these tests prove:

- the real v3 and v4 answers of Nager.Date are mapped as documented, and the
  two versions are handled as the setting NAGER_API_VERSION says (both, v3 or
  v4; with v4 alone the Monday after a Sunday holiday is added by rule);
- a 204 answer means "country not covered", never "no holidays": its body is
  not read and nothing is deleted or voided because of it;
- a holiday is inserted only if it is absent; a row the owner marked void
  stays void and is not inserted a second time; a row typed in by hand is
  never changed;
- when the source stops returning a stored date, nothing is deleted: the run
  is "partial" and names the date;
- the holidays library gives, for Johor, exactly the values written down in
  the library fact file of 15 November 2026 (release 0.108), and it needs no
  network.

What these tests do NOT prove: that any of these dates is right. The values
are those of the sources as recorded; comparing them with the official lists
is the owner's task.

How the tests work: no network (respx replays the real saved answers of
tests/fixtures/external; a changed variant is built inside the test and its
variable starts with "broken_" or "changed_"), no waiting (the wait function
is a list's append), and database tests go through worker_sessions, so every
row is removed again when the test ends.
"""

import logging
import socket
import uuid
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import HolidayRecord
from app.repositories import holidays as holidays_repo
from app.services import holiday_service, http_client
from app.services.collection_runs import RunOutcome
from app.services.holiday_service import HolidayRow
from app.services.http_client import ResponseShapeError
from tests.collection_fixtures import (
    FAKE_DATAGOV_KEY,
    FAKE_LTA_KEY,
    NAGER_V3_URL_2026,
    NAGER_V4_URL_2026,
    FakeClock,
    count_rows,
    failing_sessions,
    load_fixture_json,
    load_fixture_text,
    response_from_record,
)
from tests.factories import make_holiday_record

# The URLs of the two versions (docs/external_api_plan.md, section 4.1). v4 has
# the country BEFORE the year.
NAGER_V3_URL_2027 = "https://date.nager.at/api/v3/PublicHolidays/2027/SG"
NAGER_V4_URL_2027 = "https://nagerholidays.com/api/v4/Holidays/SG/2027"
URLS: dict[tuple[str, int], str] = {
    ("v3", 2026): NAGER_V3_URL_2026,
    ("v4", 2026): NAGER_V4_URL_2026,
    ("v3", 2027): NAGER_V3_URL_2027,
    ("v4", 2027): NAGER_V4_URL_2027,
}
# The real saved answers (tests/fixtures/external/README.md).
FIXTURES: dict[tuple[str, int], str] = {
    ("v3", 2026): "nager_sg_2026_v3.json",
    ("v4", 2026): "nager_sg_2026_v4.json",
    ("v3", 2027): "nager_sg_2027_v3.json",
    ("v4", 2027): "nager_sg_2027_v4.json",
}
# The real 204 answers. They were recorded for Malaysia ("MY"), the country
# Nager.Date does not cover. The collector never asks for MY, so a test
# replays them on the Singapore routes to show what a 204 does.
NO_CONTENT_RECORDS: dict[str, str] = {
    "v3": "nager_my_2026_v3_204_response.json",
    "v4": "nager_my_2026_v4_204_response.json",
}

# Read from the four real answers. A Sunday holiday is in v4 only; its Monday
# in lieu is in v3 only.
V4_ONLY_KEYS = [
    (date(2026, 5, 31), "Vesak Day"),
    (date(2026, 8, 9), "National Day"),
    (date(2026, 11, 8), "Deepavali"),
    (date(2027, 2, 7), "Chinese New Year"),
]
V3_ONLY_KEYS = [
    (date(2026, 6, 1), "Vesak Day"),
    (date(2026, 8, 10), "National Day"),
    (date(2026, 11, 9), "Deepavali"),
    (date(2027, 2, 8), "Chinese New Year"),
]

# Johor 2026 and 2027 as the holidays library (release 0.108, language en_US)
# printed them on 15 November 2026. Typed from the library fact file
# (phase4_facts_libs.md, section 5.4), not taken from the code under test.
JOHOR_2026: list[tuple[date, str]] = [
    (date(2026, 2, 1), "Thaipusam"),
    (date(2026, 2, 2), "Thaipusam (observed)"),
    (date(2026, 2, 17), "Chinese New Year"),
    (date(2026, 2, 18), "Chinese New Year (Second Day)"),
    (date(2026, 2, 19), "Beginning of Ramadan"),
    (date(2026, 3, 20), "Eid al-Fitr (additional holiday)"),
    (date(2026, 3, 21), "Eid al-Fitr"),
    (date(2026, 3, 22), "Eid al-Fitr (Second Day)"),
    (date(2026, 3, 23), "Birthday of the Sultan of Johor"),
    (date(2026, 3, 24), "Eid al-Fitr (Second Day) (observed)"),
    (date(2026, 5, 1), "Labor Day"),
    (date(2026, 5, 27), "Eid al-Adha"),
    (date(2026, 5, 31), "Vesak Day"),
    (date(2026, 6, 1), "Birthday of HM Yang di-Pertuan Agong"),
    (date(2026, 6, 2), "Vesak Day (observed)"),
    (date(2026, 6, 17), "Islamic New Year"),
    (date(2026, 7, 21), "The Sultan of Johor Hol"),
    (date(2026, 8, 25), "Prophet Muhammad's Birthday"),
    (date(2026, 8, 31), "National Day"),
    (date(2026, 9, 16), "Malaysia Day"),
    (date(2026, 11, 8), "Diwali"),
    (date(2026, 11, 9), "Diwali (observed)"),
    (date(2026, 12, 25), "Christmas Day"),
]
# The pairs of 2026 that the list without a subdivision does not hold (fact
# file 5.5): seven dates that only Johor has, and 23 March, which both lists
# have under DIFFERENT names.
JOHOR_ONLY_2026: set[date] = {
    date(2026, 2, 1),
    date(2026, 2, 2),
    date(2026, 2, 19),
    date(2026, 3, 23),
    date(2026, 3, 24),
    date(2026, 7, 21),
    date(2026, 11, 8),
    date(2026, 11, 9),
}
JOHOR_2027: list[tuple[date, str]] = [
    (date(2027, 1, 22), "Thaipusam"),
    (date(2027, 2, 6), "Chinese New Year"),
    (date(2027, 2, 7), "Chinese New Year (Second Day)"),
    (date(2027, 2, 8), "Beginning of Ramadan"),
    (date(2027, 2, 9), "Chinese New Year (Second Day) (observed)"),
    (date(2027, 3, 10), "Eid al-Fitr"),
    (date(2027, 3, 11), "Eid al-Fitr (Second Day)"),
    (date(2027, 3, 23), "Birthday of the Sultan of Johor"),
    (date(2027, 5, 1), "Labor Day"),
    (date(2027, 5, 17), "Eid al-Adha"),
    (date(2027, 5, 20), "Vesak Day"),
    (date(2027, 6, 6), "Islamic New Year"),
    (date(2027, 6, 7), "Birthday of HM Yang di-Pertuan Agong"),
    (date(2027, 7, 11), "The Sultan of Johor Hol"),
    (date(2027, 8, 15), "Prophet Muhammad's Birthday"),
    (date(2027, 8, 16), "Prophet Muhammad's Birthday (observed)"),
    (date(2027, 8, 31), "National Day"),
    (date(2027, 9, 16), "Malaysia Day"),
    (date(2027, 10, 28), "Diwali"),
    (date(2027, 12, 25), "Christmas Day"),
]
JOHOR_ONLY_2027: set[date] = {
    date(2027, 1, 22),
    date(2027, 2, 8),
    date(2027, 2, 9),
    date(2027, 3, 23),
    date(2027, 7, 11),
    date(2027, 10, 28),
}


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def replay(version: str, year: int) -> Callable[[httpx.Request], httpx.Response]:
    """A route answer that replays the real saved answer of this version and year."""
    body = load_fixture_text(FIXTURES[(version, year)]).encode("utf-8")

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=body, headers={"content-type": "application/json; charset=utf-8"}
        )

    return answer


def answer_of(payload: Any) -> Callable[[httpx.Request], httpx.Response]:
    """A route answer that sends this (changed) payload as JSON with status 200."""
    return lambda request: httpx.Response(200, json=payload)


def status_only(status: int) -> Callable[[httpx.Request], httpx.Response]:
    """A route answer with this status and an empty body (made for the test)."""
    return lambda request: httpx.Response(status)


def no_content(version: str) -> Callable[[httpx.Request], httpx.Response]:
    """A route answer that replays the real 204 answer of this version."""
    return lambda request: response_from_record(NO_CONTENT_RECORDS[version])


def mock_nager(
    respx_mock: respx.MockRouter,
    *,
    versions: Sequence[str] = ("v3", "v4"),
    years: Sequence[int] = (2026, 2027),
    overrides: Mapping[tuple[str, int], Any] | None = None,
) -> dict[tuple[str, int], respx.Route]:
    """Mock the Nager.Date routes of these versions and years with the real answers.

    'overrides' replaces the answer of single routes. A version that is not
    listed gets NO route: a request for it would fail the test.
    """
    routes: dict[tuple[str, int], respx.Route] = {}
    for year in years:
        for version in versions:
            key = (version, year)
            side_effect = (overrides or {}).get(key, replay(version, year))
            routes[key] = respx_mock.get(URLS[key]).mock(side_effect=side_effect)
    return routes


def sync_singapore(
    client: httpx.Client,
    sessions: Callable[[], Any],
    settings: Settings,
    waits: list[float],
    clock: FakeClock,
    years: Sequence[int] | None = None,
) -> RunOutcome:
    """Call the Singapore work function with the injected wait and clock.

    The fake clock stands at 14 November 2026, 17:43 UTC, so without 'years'
    the run asks for 2026 and 2027.
    """
    return holiday_service.sync_singapore_holidays(
        client, sessions, settings, years=years, sleep=waits.append, now=clock.now
    )


def stored_holidays(session: Session, country_code: str = "SG") -> list[HolidayRecord]:
    """Every holiday row of one country, ordered by date and name."""
    session.expire_all()
    statement = (
        select(HolidayRecord)
        .where(HolidayRecord.country_code == country_code)
        .order_by(HolidayRecord.holiday_date, HolidayRecord.name)
    )
    return list(session.execute(statement).scalars())


def stored_holiday(session: Session, country_code: str, day: date, name: str) -> HolidayRecord:
    """The one stored row with this key."""
    session.expire_all()
    statement = select(HolidayRecord).where(
        HolidayRecord.country_code == country_code,
        HolidayRecord.holiday_date == day,
        HolidayRecord.name == name,
    )
    return session.execute(statement).scalar_one()


def keys_of(rows: Sequence[HolidayRecord | HolidayRow]) -> list[tuple[date, str]]:
    """(date, name) of every row, in the order given."""
    return [(row.holiday_date, row.name) for row in rows]


def no_database() -> Session:
    """A session factory for a test in which the code must not reach the database."""
    raise AssertionError("this test must not open a database session")


class StubSession:
    """Stands in for a database session in a test that does not use PostgreSQL."""

    def __init__(self) -> None:
        self.commits: int = 0

    def __enter__(self) -> "StubSession":
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None

    def commit(self) -> None:
        self.commits += 1


def replace_repository(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replace the two repository functions of a sync; return the list of rows "inserted".

    The replacements say "every row was inserted" and "nothing else is
    stored". They are put on the module that owns them (CV-8).
    """
    captured: list[dict[str, Any]] = []

    def fake_insert(session: Any, rows: Sequence[Mapping[str, Any]]) -> int:
        captured.extend(dict(row) for row in rows)
        return len(rows)

    def fake_list(session: Any, **filters: Any) -> set[tuple[date, str]]:
        return set()

    monkeypatch.setattr(holidays_repo, "insert_holiday_rows", fake_insert)
    monkeypatch.setattr(holidays_repo, "list_stored_holidays", fake_list)
    return captured


# ---------------------------------------------------------------------
# HOL-1: which years
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 11, 14, 17, 43, 28, tzinfo=UTC), (2026, 2027)),
        # 23:59 on 31 December 2026 in Singapore.
        (datetime(2026, 12, 31, 15, 59, 59, tzinfo=UTC), (2026, 2027)),
        # 00:00 on 1 January 2027 in Singapore: still 31 December in UTC.
        (datetime(2026, 12, 31, 16, 0, 0, tzinfo=UTC), (2027, 2028)),
    ],
)
def test_holiday_years_are_this_and_next_singapore_year(
    now: datetime, expected: tuple[int, int]
) -> None:
    """Rule (contract HOL-1): the current and the next Singapore-local year."""
    assert holiday_service.holiday_years(now) == expected


# ---------------------------------------------------------------------
# T-C-19: the real answers
# ---------------------------------------------------------------------
def test_real_v3_answer_of_2026_gives_eleven_rows_with_local_names() -> None:
    """Rule (contract HOL-4, HOL-5, T-C-19): v3 mapping; counties null becomes empty."""
    payload = load_fixture_json(FIXTURES[("v3", 2026)])
    assert all(item["counties"] is None for item in payload)

    rows, rejected = holiday_service.parse_nager_v3(payload, year=2026)

    assert rejected == 0
    assert len(rows) == 11
    assert keys_of(rows) == [(date.fromisoformat(item["date"]), item["name"]) for item in payload]
    for row, item in zip(rows, payload, strict=True):
        assert row.country_code == "SG"
        assert row.is_nationwide is True
        # Rule (contract HOL-5, F-11): null becomes the empty list, never None.
        assert row.subdivision_codes == ()
        assert row.source == "nager_date"
        assert row.local_name == item["localName"]
    # v3 returns the Monday in lieu, not the Sunday.
    assert (date(2026, 6, 1), "Vesak Day") in keys_of(rows)
    assert (date(2026, 5, 31), "Vesak Day") not in keys_of(rows)
    monday = rows[keys_of(rows).index((date(2026, 6, 1), "Vesak Day"))]
    assert monday.local_name == "Vesak Day"


def test_real_v4_answer_of_2026_gives_eleven_rows_without_local_names() -> None:
    """Rule (contract HOL-4, HOL-5, T-C-19): v4 mapping; it has no local name."""
    payload = load_fixture_json(FIXTURES[("v4", 2026)])
    assert all(item["subdivisionCodes"] is None for item in payload)

    rows, rejected = holiday_service.parse_nager_v4(payload, year=2026)

    assert rejected == 0
    assert len(rows) == 11
    for row in rows:
        assert row.country_code == "SG"
        assert row.is_nationwide is True
        assert row.subdivision_codes == ()
        assert row.source == "nager_date"
        assert row.local_name is None
    # v4 returns the Sunday, not the Monday in lieu.
    assert (date(2026, 5, 31), "Vesak Day") in keys_of(rows)
    assert (date(2026, 6, 1), "Vesak Day") not in keys_of(rows)
    assert (date(2026, 1, 1), "New Year's Day") in keys_of(rows)


@pytest.mark.parametrize("not_a_list", [{"date": "2026-01-01"}, "text", None, 5])
def test_an_answer_that_is_not_a_list_is_a_shape_error(not_a_list: Any) -> None:
    """Rule (contract HOL-4): ResponseShapeError("not a list") for both versions."""
    with pytest.raises(ResponseShapeError) as caught:
        holiday_service.parse_nager_v3(not_a_list, year=2026)
    assert caught.value.reason == "not a list"

    with pytest.raises(ResponseShapeError) as caught:
        holiday_service.parse_nager_v4(not_a_list, year=2026)
    assert caught.value.reason == "not a list"


# ---------------------------------------------------------------------
# T-C-23: items that are rejected
# ---------------------------------------------------------------------
def _v3_item(**changes: Any) -> dict[str, Any]:
    """A changed copy of the first item of the real v3 answer (New Year's Day 2026)."""
    item = load_fixture_json(FIXTURES[("v3", 2026)])[0]
    item.update(changes)
    return item


@pytest.mark.parametrize(
    "broken_item",
    [
        _v3_item(countryCode="MY"),
        _v3_item(date="2026-13-40"),
        _v3_item(date="not a date"),
        _v3_item(date=20260101),
        _v3_item(date="2025-12-25"),
        _v3_item(name="New Year\x00s Day"),
        _v3_item(name="New Year\ns Day"),
        _v3_item(name=""),
        _v3_item(name="   "),
        _v3_item(name="x" * 121),
        _v3_item(name=None),
        _v3_item(**{"global": "true"}),
        _v3_item(**{"global": 1}),
        _v3_item(**{"global": None}),
        _v3_item(counties="SG-01"),
        _v3_item(counties=[1, 2]),
        _v3_item(counties=["x" * 21]),
        "not an object",
        None,
    ],
    ids=[
        "other-country",
        "bad-date",
        "date-words",
        "date-number",
        "other-year",
        "name-nul",
        "name-newline",
        "name-empty",
        "name-blank",
        "name-too-long",
        "name-null",
        "global-text",
        "global-number",
        "global-null",
        "counties-text",
        "counties-numbers",
        "county-too-long",
        "item-text",
        "item-null",
    ],
)
def test_a_broken_v3_item_is_rejected_and_the_others_are_used(broken_item: Any) -> None:
    """Rule (contract HOL-4, HOL-5, T-C-23): one bad item is counted and skipped."""
    # A broken variant of the real answer: its first item is replaced.
    broken_payload = load_fixture_json(FIXTURES[("v3", 2026)])
    broken_payload[0] = broken_item

    rows, rejected = holiday_service.parse_nager_v3(broken_payload, year=2026)

    assert rejected == 1
    assert len(rows) == 10
    assert (date(2026, 1, 1), "New Year's Day") not in keys_of(rows)
    assert (date(2026, 12, 25), "Christmas Day") in keys_of(rows)


@pytest.mark.parametrize("broken_value", ["true", 1, None], ids=["text", "number", "null"])
def test_a_v4_item_whose_national_flag_is_no_boolean_is_rejected(broken_value: Any) -> None:
    """Rule (contract HOL-5, T-C-23): nationalHoliday must be a bool, or the item is rejected."""
    broken_payload = load_fixture_json(FIXTURES[("v4", 2026)])
    broken_payload[3]["nationalHoliday"] = broken_value

    rows, rejected = holiday_service.parse_nager_v4(broken_payload, year=2026)

    assert rejected == 1
    assert len(rows) == 10
    assert (date(2026, 3, 21), "Hari Raya Puasa") not in keys_of(rows)


def test_fields_that_are_kept_or_cleaned_without_rejecting_the_item() -> None:
    """Rule (contract HOL-5): name stripped; a list of codes kept; a bad local name is NULL."""
    # A changed variant of the real v3 answer.
    changed_payload = load_fixture_json(FIXTURES[("v3", 2026)])
    changed_payload[0]["name"] = "  New Year's Day  "
    changed_payload[0]["localName"] = 12345
    changed_payload[1]["counties"] = ["SG-01", "SG-02"]
    changed_payload[1]["global"] = False
    changed_payload[2]["localName"] = "x" * 121

    rows, rejected = holiday_service.parse_nager_v3(changed_payload, year=2026)

    assert rejected == 0
    assert len(rows) == 11
    assert rows[0].name == "New Year's Day"
    assert rows[0].local_name is None
    assert rows[1].subdivision_codes == ("SG-01", "SG-02")
    assert rows[1].is_nationwide is False
    assert rows[2].local_name is None


# ---------------------------------------------------------------------
# HOL-7: the Sunday rule (used only with v4 alone)
# ---------------------------------------------------------------------
def test_sunday_rule_adds_the_monday_for_every_sunday_holiday_of_v4() -> None:
    """Rule (contract HOL-7, T-C-22): same name, no local name, source sunday_in_lieu_rule."""
    v4_rows, _ = holiday_service.parse_nager_v4(
        load_fixture_json(FIXTURES[("v4", 2026)]), year=2026
    )

    added = holiday_service.sunday_in_lieu_rows(v4_rows)

    assert sorted(keys_of(added)) == [
        (date(2026, 6, 1), "Vesak Day"),
        (date(2026, 8, 10), "National Day"),
        (date(2026, 11, 9), "Deepavali"),
    ]
    for row in added:
        assert row.holiday_date.weekday() == 0  # a Monday
        assert row.source == "sunday_in_lieu_rule"
        assert row.local_name is None
        assert row.is_nationwide is True
        assert row.subdivision_codes == ()
        assert row.country_code == "SG"


def test_sunday_rule_adds_nothing_when_the_monday_is_already_there() -> None:
    """Rule (contract HOL-7): "unless a fetched row already has that (date, name)"."""
    v4_rows, _ = holiday_service.parse_nager_v4(
        load_fixture_json(FIXTURES[("v4", 2026)]), year=2026
    )
    fetched_monday = HolidayRow(
        country_code="SG",
        holiday_date=date(2026, 6, 1),
        name="Vesak Day",
        local_name=None,
        is_nationwide=True,
        subdivision_codes=(),
        source="nager_date",
    )

    added = holiday_service.sunday_in_lieu_rows([*v4_rows, fetched_monday])

    assert sorted(keys_of(added)) == [
        (date(2026, 8, 10), "National Day"),
        (date(2026, 11, 9), "Deepavali"),
    ]


def test_sunday_rule_adds_nothing_for_the_v3_rows() -> None:
    """Rule (contract HOL-7): no holiday of the real v3 answer falls on a Sunday."""
    v3_rows, _ = holiday_service.parse_nager_v3(
        load_fixture_json(FIXTURES[("v3", 2026)]), year=2026
    )

    assert holiday_service.sunday_in_lieu_rows(v3_rows) == []


# ---------------------------------------------------------------------
# T-C-20: both versions, the union
# ---------------------------------------------------------------------
@pytest.mark.db
def test_both_versions_store_the_union_of_the_four_answers(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-2, HOL-6, HOL-9, LOG-1, T-C-20): four calls, one outcome, 26 rows."""
    assert collector_settings.nager_api_version == "both"
    routes = mock_nager(respx_mock)

    # Rule (contract HOL-2): one call at a time, year by year, v3 before v4.
    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert [str(call.request.url) for call in respx_mock.calls] == [
        NAGER_V3_URL_2026,
        NAGER_V4_URL_2026,
        NAGER_V3_URL_2027,
        NAGER_V4_URL_2027,
    ]
    assert all(route.call_count == 1 for route in routes.values())
    # No parameter and no key: the URL is the whole request.
    assert all(call.request.url.query == b"" for call in respx_mock.calls)
    # Rule (contract LOG-1, HOL-9): ONE outcome for all four calls; 4 x 11 items received.
    assert outcome == RunOutcome(
        status="success",
        records_fetched=44,
        records_inserted=26,
        attempt_count=1,
        http_status=200,
        error_message=None,
    )
    assert recorded_waits == []

    rows = stored_holidays(db_session)
    keys = keys_of(rows)
    assert len([key for key in keys if key[0].year == 2026]) == 14
    assert len([key for key in keys if key[0].year == 2027]) == 12
    # Rule (contract HOL-6): the Sunday (v4 only) and the Monday (v3 only) are both stored.
    for key in V4_ONLY_KEYS + V3_ONLY_KEYS:
        assert key in keys
    for row in rows:
        assert row.country_code == "SG"
        assert row.source == "nager_date"
        assert row.is_nationwide is True
        assert row.subdivision_codes == []
        assert row.is_void is False
        assert row.notes is None
        # Rule (contract HOL-6): the v3 row is kept when both have the key; only a
        # row that v4 alone returned has no local name.
        if (row.holiday_date, row.name) in V4_ONLY_KEYS:
            assert row.local_name is None
        else:
            assert row.local_name == row.name


@pytest.mark.db
def test_a_second_run_inserts_nothing_and_is_a_success(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-8, LOG-7, T-C-24): insert if absent; everything stored is a success."""
    mock_nager(respx_mock)
    first = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )
    assert first.records_inserted == 26
    ids_before = [row.id for row in stored_holidays(db_session)]

    second = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert second.status == "success"
    assert second.records_fetched == 44
    assert second.records_inserted == 0
    assert second.error_message is None
    assert [row.id for row in stored_holidays(db_session)] == ids_before


@pytest.mark.db
def test_years_given_by_the_caller_are_the_only_ones_asked_for(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-1): "years given: those"."""
    # Only the 2027 routes exist; a request for 2026 would fail the test.
    mock_nager(respx_mock, years=(2027,))

    outcome = sync_singapore(
        collector_client,
        worker_sessions,
        collector_settings,
        recorded_waits,
        fake_clock,
        years=(2027,),
    )

    assert outcome.status == "success"
    assert outcome.records_fetched == 22
    assert outcome.records_inserted == 12
    assert {row.holiday_date.year for row in stored_holidays(db_session)} == {2027}


# ---------------------------------------------------------------------
# T-C-22: one version alone
# ---------------------------------------------------------------------
@pytest.mark.db
def test_v4_alone_adds_the_mondays_by_rule(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-2, HOL-7, T-C-22): only v4 is called; four Mondays by rule."""
    settings = make_collector_settings(nager_api_version="v4")
    # No v3 route exists: a v3 request would fail the test.
    mock_nager(respx_mock, versions=("v4",))

    outcome = sync_singapore(
        collector_client, worker_sessions, settings, recorded_waits, fake_clock
    )

    assert [str(call.request.url) for call in respx_mock.calls] == [
        NAGER_V4_URL_2026,
        NAGER_V4_URL_2027,
    ]
    assert outcome.status == "success"
    assert outcome.records_fetched == 22
    # 22 fetched rows and 4 rule rows.
    assert outcome.records_inserted == 26
    rows = stored_holidays(db_session)
    rule_rows = [row for row in rows if row.source == "sunday_in_lieu_rule"]
    assert keys_of(rule_rows) == V3_ONLY_KEYS
    for row in rule_rows:
        assert row.local_name is None
        assert row.is_nationwide is True
        assert row.subdivision_codes == []
    fetched_rows = [row for row in rows if row.source == "nager_date"]
    assert len(fetched_rows) == 22
    assert all(row.local_name is None for row in fetched_rows)
    for key in V4_ONLY_KEYS:
        assert key in keys_of(fetched_rows)


@pytest.mark.db
def test_v3_alone_calls_only_v3_and_adds_no_rule_row(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-2, HOL-7, T-C-22): with v3 the rule is not applied."""
    settings = make_collector_settings(nager_api_version="v3")
    mock_nager(respx_mock, versions=("v3",))

    outcome = sync_singapore(
        collector_client, worker_sessions, settings, recorded_waits, fake_clock
    )

    assert [str(call.request.url) for call in respx_mock.calls] == [
        NAGER_V3_URL_2026,
        NAGER_V3_URL_2027,
    ]
    assert outcome.status == "success"
    assert outcome.records_fetched == 22
    assert outcome.records_inserted == 22
    rows = stored_holidays(db_session)
    assert len(rows) == 22
    assert {row.source for row in rows} == {"nager_date"}
    for key in V4_ONLY_KEYS:
        assert key not in keys_of(rows)


@pytest.mark.db
def test_a_rule_row_is_never_changed_when_both_versions_are_used_later(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-8): the sync never updates a row; the first one stored stays."""
    mock_nager(respx_mock)
    sync_singapore(
        collector_client,
        worker_sessions,
        make_collector_settings(nager_api_version="v4"),
        recorded_waits,
        fake_clock,
    )

    # The Mondays that v3 now returns have the same keys as the rule rows.
    second = sync_singapore(
        collector_client,
        worker_sessions,
        make_collector_settings(nager_api_version="both"),
        recorded_waits,
        fake_clock,
    )

    assert second.status == "success"
    assert second.records_inserted == 0
    rows = stored_holidays(db_session)
    assert len(rows) == 26
    for day, name in V3_ONLY_KEYS:
        row = stored_holiday(db_session, "SG", day, name)
        assert row.source == "sunday_in_lieu_rule"
        assert row.local_name is None


# ---------------------------------------------------------------------
# T-C-21: a 204 means "country not covered"
# ---------------------------------------------------------------------
def test_when_every_call_answers_204_the_run_is_failed_and_no_body_is_read(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract HOL-3, HOL-9, I-9, T-C-21): status before body; failed; nothing stored."""
    routes = mock_nager(
        respx_mock,
        overrides={key: no_content(key[0]) for key in URLS},
    )
    json_calls: list[int] = []
    real_json = http_client.HttpResult.json

    def counting_json(self: http_client.HttpResult) -> Any:
        json_calls.append(1)
        return real_json(self)

    monkeypatch.setattr(http_client.HttpResult, "json", counting_json)

    # Rule (contract HOL-3): json() is called only when the status is 200.
    outcome = sync_singapore(
        collector_client, no_database, collector_settings, recorded_waits, fake_clock
    )

    assert json_calls == []
    assert all(route.call_count == 1 for route in routes.values())
    assert outcome.status == "failed"
    assert outcome.records_fetched == 0
    assert outcome.records_inserted == 0
    assert outcome.attempt_count == 1
    assert outcome.http_status == 204
    assert outcome.error_message == (
        "v3 2026: http 204 (country not covered); "
        "v4 2026: http 204 (country not covered); "
        "v3 2027: http 204 (country not covered); "
        "v4 2027: http 204 (country not covered)"
    )
    # A 204 is an answer, not an error: it is not retried.
    assert recorded_waits == []


@pytest.mark.db
def test_a_204_deletes_and_voids_nothing(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-3, T-C-21): a 204 never means "no holidays"."""
    stored = make_holiday_record(
        db_session,
        country_code="SG",
        holiday_date=date(2026, 8, 9),
        name="National Day",
        source="nager_date",
    )
    stored_id = stored.id
    db_session.commit()
    mock_nager(respx_mock, overrides={key: no_content(key[0]) for key in URLS})

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "failed"
    rows = stored_holidays(db_session)
    assert [row.id for row in rows] == [stored_id]
    assert rows[0].is_void is False
    assert rows[0].notes is None


@pytest.mark.db
def test_one_204_among_good_answers_is_partial_and_that_year_is_not_compared(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-3, HOL-9, HOL-10): the 204 call is unusable; the others are stored."""
    # A stored 2026 row that only v3 returns. With v3 2026 unusable it is not
    # built in this run, but the year is not compared, so it is not "missing".
    make_holiday_record(
        db_session,
        country_code="SG",
        holiday_date=date(2026, 6, 1),
        name="Vesak Day",
        source="nager_date",
    )
    db_session.commit()
    mock_nager(respx_mock, overrides={("v3", 2026): no_content("v3")})

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == "v3 2026: http 204 (country not covered)"
    assert outcome.records_fetched == 33
    # 11 v4 rows of 2026 and the union of 2027 (12).
    assert outcome.records_inserted == 23
    # Rule (contract LOG-9): every answer was 2xx, so the LAST status received is kept.
    assert outcome.http_status == 200
    assert len(stored_holidays(db_session)) == 24


# ---------------------------------------------------------------------
# T-C-23, T-C-44: a partial run because of items
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_rejected_item_makes_the_run_partial(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-4, HOL-9, T-C-23): "<n> item(s) rejected"; the others are stored."""
    # A broken variant of the real v3 answer of 2026: two items cannot be used.
    broken_payload = load_fixture_json(FIXTURES[("v3", 2026)])
    broken_payload[0]["countryCode"] = "MY"
    broken_payload[4]["name"] = "Good\x00Friday"
    mock_nager(respx_mock, overrides={("v3", 2026): answer_of(broken_payload)})

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == "2 item(s) rejected"
    # Rejected items still count as received.
    assert outcome.records_fetched == 44
    # v4 returned both holidays too, so all 26 keys are still stored.
    assert outcome.records_inserted == 26
    new_year = stored_holiday(db_session, "SG", date(2026, 1, 1), "New Year's Day")
    # The v3 item was rejected, so the stored row is the v4 one (no local name).
    assert new_year.local_name is None
    assert count_rows(db_session, HolidayRecord, HolidayRecord.name.like("Good%Friday")) == 2


@pytest.mark.db
def test_v3_and_v4_disagreeing_on_nationwide_keeps_v3_and_is_partial(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-5, HOL-6, HOL-9, T-C-44): the difference is made visible."""
    # A changed variant of the real v4 answer of 2026: one holiday that v3 also
    # returns (Christmas Day) says nationalHoliday false. Never seen live.
    changed_payload = load_fixture_json(FIXTURES[("v4", 2026)])
    assert changed_payload[-1]["name"] == "Christmas Day"
    changed_payload[-1]["nationalHoliday"] = False
    mock_nager(respx_mock, overrides={("v4", 2026): answer_of(changed_payload)})

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == "1 item(s) where v3 and v4 disagree on nationwide"
    assert outcome.records_inserted == 26
    christmas = stored_holiday(db_session, "SG", date(2026, 12, 25), "Christmas Day")
    # The v3 row is the one stored: nationwide, with its local name.
    assert christmas.is_nationwide is True
    assert christmas.local_name == "Christmas Day"
    assert count_rows(db_session, HolidayRecord, HolidayRecord.is_nationwide.is_(False)) == 0


@pytest.mark.db
def test_an_answer_that_is_not_a_list_makes_that_call_unusable(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-4, HOL-9): "invalid response: not a list" and "invalid JSON"."""
    marker = uuid.uuid4().hex
    # Two broken answers made for this test: an object, and a body cut in the middle.
    broken_object = {"message": f"text of the source {marker}"}
    broken_body = load_fixture_text(FIXTURES[("v3", 2026)]).encode("utf-8")[:150]
    mock_nager(
        respx_mock,
        overrides={
            ("v4", 2026): answer_of(broken_object),
            ("v3", 2026): lambda request: httpx.Response(200, content=broken_body),
        },
    )

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == ("v3 2026: invalid JSON; v4 2026: invalid response: not a list")
    # Never a piece of a response body.
    assert marker not in (outcome.error_message or "")
    # Only the two answers of 2027 were usable.
    assert outcome.records_fetched == 22
    assert outcome.records_inserted == 12
    assert {row.holiday_date.year for row in stored_holidays(db_session)} == {2027}


# ---------------------------------------------------------------------
# T-C-25: a row marked void
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_voided_row_stays_void_and_is_not_inserted_again(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-8, HOL-10, T-C-25): the sync never touches is_void or notes."""
    mock_nager(respx_mock)
    sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )
    note = "voided by the owner: wrong date (a test)"
    # What the owner does by hand, with SQL: mark one fetched row as void.
    db_session.execute(
        update(HolidayRecord)
        .where(
            HolidayRecord.country_code == "SG",
            HolidayRecord.holiday_date == date(2026, 8, 10),
            HolidayRecord.name == "National Day",
        )
        .values(is_void=True, notes=note)
    )
    db_session.commit()
    voided_id = stored_holiday(db_session, "SG", date(2026, 8, 10), "National Day").id

    # Rule (contract HOL-8): the key still exists, so the row is not inserted a second time.
    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.records_inserted == 0
    # The source still returns the date, so nothing is reported as missing.
    assert outcome.status == "success"
    assert outcome.error_message is None
    row = stored_holiday(db_session, "SG", date(2026, 8, 10), "National Day")
    assert row.id == voided_id
    assert row.is_void is True
    assert row.notes == note
    assert len(stored_holidays(db_session)) == 26
    assert count_rows(db_session, HolidayRecord, HolidayRecord.is_void.is_(True)) == 1


@pytest.mark.db
def test_a_voided_row_the_source_no_longer_returns_is_not_reported_as_missing(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-10): void rows are excluded from the comparison."""
    make_holiday_record(
        db_session,
        country_code="SG",
        holiday_date=date(2026, 7, 15),
        name="A Date The Owner Voided",
        source="nager_date",
        is_void=True,
        notes="voided by the owner (a test)",
    )
    db_session.commit()
    mock_nager(respx_mock)

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "success"
    assert outcome.error_message is None
    row = stored_holiday(db_session, "SG", date(2026, 7, 15), "A Date The Owner Voided")
    assert row.is_void is True


# ---------------------------------------------------------------------
# T-C-26: the source stopped returning a date
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_stored_date_the_source_no_longer_returns_gives_partial_and_is_kept(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-10, T-C-26): nothing is deleted; the run names the date."""
    stored = make_holiday_record(
        db_session,
        country_code="SG",
        holiday_date=date(2026, 7, 15),
        name="A Holiday No Answer Holds",
        source="nager_date",
    )
    stored_id = stored.id
    db_session.commit()
    mock_nager(respx_mock)

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == "no longer returned by the source: 2026-07-15"
    assert outcome.records_inserted == 26
    row = stored_holiday(db_session, "SG", date(2026, 7, 15), "A Holiday No Answer Holds")
    # The owner decides: the row is neither deleted nor voided nor changed.
    assert row.id == stored_id
    assert row.is_void is False
    assert row.notes is None
    assert len(stored_holidays(db_session)) == 27


@pytest.mark.db
def test_a_rule_row_that_is_no_longer_built_is_reported_too(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-10): the comparison covers nager_date and sunday_in_lieu_rule rows."""
    make_holiday_record(
        db_session,
        country_code="SG",
        holiday_date=date(2027, 4, 5),
        name="A Monday No Rule Builds",
        source="sunday_in_lieu_rule",
    )
    # Rows of other sources and of another country take no part.
    make_holiday_record(
        db_session,
        country_code="SG",
        holiday_date=date(2027, 4, 6),
        name="Typed By Hand",
        source="manual",
        notes="typed by the owner (a test)",
    )
    make_holiday_record(
        db_session,
        country_code="MY",
        holiday_date=date(2027, 4, 7),
        name="Another Country",
        source="nager_date",
    )
    db_session.commit()
    mock_nager(respx_mock)

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == "no longer returned by the source: 2027-04-05"


@pytest.mark.db
def test_a_year_with_a_failed_call_is_not_compared(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-10, T-C-26): only a year whose every call was usable is compared."""
    for year in (2026, 2027):
        make_holiday_record(
            db_session,
            country_code="SG",
            holiday_date=date(year, 7, 15),
            name="A Holiday No Answer Holds",
            source="nager_date",
        )
    db_session.commit()
    # v3 fails for 2026 only. 2027 is complete.
    mock_nager(respx_mock, overrides={("v3", 2026): status_only(404)})

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    # 2026-07-15 is NOT named: 2026 was not compared. 2027-07-15 is.
    assert outcome.error_message == (
        "v3 2026: http 404; no longer returned by the source: 2027-07-15"
    )
    assert len(stored_holidays(db_session)) == 2 + 11 + 12


@pytest.mark.db
def test_more_than_ten_missing_dates_are_cut_with_and_n_more(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-10): dates sorted, at most 10, then "and <n> more"."""
    # Twelve stored dates, inserted in reverse order to prove the sorting.
    for day in range(12, 0, -1):
        make_holiday_record(
            db_session,
            country_code="SG",
            holiday_date=date(2026, 7, day),
            name=f"Missing Day {day}",
            source="nager_date",
        )
    db_session.commit()
    mock_nager(respx_mock)

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    message = outcome.error_message or ""
    first_ten = ", ".join(f"2026-07-{day:02d}" for day in range(1, 11))
    assert message.startswith("no longer returned by the source: " + first_ten)
    assert message.endswith("and 2 more")
    assert "2026-07-11" not in message
    assert "2026-07-12" not in message
    # Nothing was deleted.
    assert len(stored_holidays(db_session)) == 26 + 12


# ---------------------------------------------------------------------
# T-C-27, T-C-28: a failing call, retries, statuses
# ---------------------------------------------------------------------
@pytest.mark.db
def test_v3_answering_404_is_partial_and_the_v4_rows_are_stored(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-9, HTTP-4, T-C-27): one unusable call; the message names it."""
    routes = mock_nager(respx_mock, overrides={("v3", 2027): status_only(404)})

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == "v3 2027: http 404"
    assert outcome.http_status == 404
    # A 404 is not retried.
    assert routes[("v3", 2027)].call_count == 1
    assert outcome.attempt_count == 1
    assert recorded_waits == []
    assert outcome.records_fetched == 33
    # The union of 2026 (14) and the 11 v4 rows of 2027.
    assert outcome.records_inserted == 25
    rows_2027 = [row for row in stored_holidays(db_session) if row.holiday_date.year == 2027]
    assert len(rows_2027) == 11
    assert (date(2027, 2, 7), "Chinese New Year") in keys_of(rows_2027)
    assert (date(2027, 2, 8), "Chinese New Year") not in keys_of(rows_2027)
    assert all(row.local_name is None for row in rows_2027)


def test_retries_of_all_calls_add_up_and_the_failing_status_is_kept(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract LOG-8, LOG-9, T-C-28): attempt_count over four calls; the non-2xx status."""
    assert collector_settings.http_max_retries == 2
    captured = replace_repository(monkeypatch)
    stub = StubSession()
    v3_2026 = respx_mock.get(NAGER_V3_URL_2026).mock(side_effect=[httpx.Response(404)])
    v4_2026 = respx_mock.get(NAGER_V4_URL_2026).mock(
        side_effect=[httpx.Response(503), replay("v4", 2026)(None)]  # type: ignore[arg-type]
    )
    v3_2027 = respx_mock.get(NAGER_V3_URL_2027).mock(
        side_effect=[httpx.ReadTimeout, replay("v3", 2027)(None)]  # type: ignore[arg-type]
    )
    v4_2027 = respx_mock.get(NAGER_V4_URL_2027).mock(side_effect=replay("v4", 2027))

    outcome = sync_singapore(
        collector_client, lambda: stub, collector_settings, recorded_waits, fake_clock
    )

    assert (v3_2026.call_count, v4_2026.call_count, v3_2027.call_count, v4_2027.call_count) == (
        1,
        2,
        2,
        1,
    )
    # Rule (contract LOG-8): 1 plus the retries of ALL calls (one after the 503, one
    # after the timeout).
    assert outcome.attempt_count == 3
    assert len(recorded_waits) == 2
    # Rule (contract LOG-9): the last status that was not 2xx, although three
    # answers with status 200 came after it.
    assert outcome.http_status == 404
    assert outcome.status == "partial"
    assert outcome.error_message == "v3 2026: http 404"
    assert outcome.records_fetched == 33
    assert stub.commits == 1
    # 11 v4 rows of 2026 and the union of 2027 (12) were handed to the repository.
    assert len(captured) == 23


def test_timeouts_on_every_call_give_one_failed_outcome_and_no_exception(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract CV-3, HOL-9): no usable call is failed; no status was ever received."""
    settings = make_collector_settings(http_max_retries=1)
    for url in URLS.values():
        respx_mock.get(url).mock(side_effect=[httpx.ConnectTimeout, httpx.ConnectTimeout])

    outcome = sync_singapore(collector_client, no_database, settings, recorded_waits, fake_clock)

    assert outcome.status == "failed"
    assert outcome.http_status is None
    # Four calls, each retried once.
    assert outcome.attempt_count == 5
    assert len(recorded_waits) == 4
    assert outcome.records_fetched == 0
    assert outcome.error_message == (
        "v3 2026: transport error: ConnectTimeout; "
        "v4 2026: transport error: ConnectTimeout; "
        "v3 2027: transport error: ConnectTimeout; "
        "v4 2027: transport error: ConnectTimeout"
    )


def test_no_key_travels_to_nager_date_and_none_reaches_a_log(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule (contract HOL-2, CV-4, TST-11): Nager.Date needs no key and gets none."""
    caplog.set_level(logging.DEBUG, logger="app")
    # Two obviously fake keys are in the settings. Neither belongs to this source.
    settings = make_collector_settings(
        lta_account_key=FAKE_LTA_KEY, data_gov_sg_api_key=FAKE_DATAGOV_KEY
    )
    replace_repository(monkeypatch)
    stub = StubSession()
    mock_nager(respx_mock, overrides={("v4", 2027): status_only(404)})

    outcome = sync_singapore(collector_client, lambda: stub, settings, recorded_waits, fake_clock)

    assert outcome.status == "partial"
    assert respx_mock.calls.call_count == 4
    for fake_key in (FAKE_LTA_KEY, FAKE_DATAGOV_KEY):
        in_a_url = any(fake_key in str(call.request.url) for call in respx_mock.calls)
        in_a_header = any(
            fake_key in value
            for call in respx_mock.calls
            for value in call.request.headers.values()
        )
        in_the_log = fake_key in caplog.text
        in_the_message = fake_key in (outcome.error_message or "")
        assert not in_a_url, "a key was put into a request URL"
        assert not in_a_header, "a key was sent to a source that needs none"
        assert not in_the_log, "a key reached a log line"
        assert not in_the_message, "a key reached an error message"
    for call in respx_mock.calls:
        assert call.request.headers["user-agent"] == "traffic-collector/0.1"


@pytest.mark.db
def test_a_failing_data_transaction_gives_a_failed_run_and_stores_nothing(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-9, CV-3): a SQLAlchemyError is a failed outcome, not a raise."""
    mock_nager(respx_mock)
    # The Singapore sync asks for exactly one session; that one fails.
    sessions = failing_sessions(worker_sessions, fail_on_calls={1})

    outcome = sync_singapore(
        collector_client, sessions, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "failed"
    assert outcome.records_fetched == 44
    assert outcome.records_inserted == 0
    assert (outcome.error_message or "").startswith("database error: OperationalError")
    assert "failing_sessions" not in (outcome.error_message or "")
    assert stored_holidays(db_session) == []


# ---------------------------------------------------------------------
# T-C-29: a row typed in by hand
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_manual_row_is_never_changed_by_a_sync(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-8, HOL-17, T-C-29): manual rows belong to the owner."""
    note = "typed by the owner from the official list (a test)"
    # A manual row with the SAME key as a fetched holiday, with other values.
    same_key = make_holiday_record(
        db_session,
        country_code="SG",
        holiday_date=date(2026, 12, 25),
        name="Christmas Day",
        local_name="Typed By Hand",
        is_nationwide=False,
        subdivision_codes=["SG-01"],
        source="manual",
        notes=note,
    )
    # A manual row for a date no source returns.
    own_date = make_holiday_record(
        db_session,
        country_code="SG",
        holiday_date=date(2026, 7, 20),
        name="Polling Day (typed by hand)",
        source="manual",
        notes=note,
    )
    same_key_id, own_date_id = same_key.id, own_date.id
    db_session.commit()
    mock_nager(respx_mock)

    outcome = sync_singapore(
        collector_client, worker_sessions, collector_settings, recorded_waits, fake_clock
    )

    # The manual row for 20 July is not "missing": only fetched sources are compared.
    assert outcome.status == "success"
    assert outcome.error_message is None
    # 26 keys were fetched; one of them already existed as the manual row.
    assert outcome.records_inserted == 25
    christmas = stored_holiday(db_session, "SG", date(2026, 12, 25), "Christmas Day")
    assert christmas.id == same_key_id
    assert christmas.source == "manual"
    assert christmas.notes == note
    assert christmas.local_name == "Typed By Hand"
    assert christmas.is_nationwide is False
    assert christmas.subdivision_codes == ["SG-01"]
    assert christmas.is_void is False
    polling_day = stored_holiday(db_session, "SG", date(2026, 7, 20), "Polling Day (typed by hand)")
    assert polling_day.id == own_date_id
    assert polling_day.source == "manual"
    assert polling_day.notes == note


# ---------------------------------------------------------------------
# T-C-30 to T-C-32: the holidays library for Johor
# ---------------------------------------------------------------------
def test_johor_2026_equals_the_values_of_the_library_fact_file() -> None:
    """Rule (contract HOL-11, HOL-12, HOL-13, T-C-30): 23 rows; pairs, not dates."""
    rows, rejected, national_only = holiday_service.johor_holiday_rows(2026)

    assert rejected == 0
    assert len(rows) == 23
    assert keys_of(rows) == JOHOR_2026
    for row in rows:
        assert row.country_code == "MY"
        assert row.source == "holidays_library"
        # Rule (contract HOL-13): the Malay name is not matched to the English one.
        assert row.local_name is None

    # Rule (contract HOL-12): a pair that the national list does not hold is a
    # Johor holiday: not nationwide, with the ISO code of Johor.
    johor_only = [row for row in rows if not row.is_nationwide]
    assert {row.holiday_date for row in johor_only} == JOHOR_ONLY_2026
    assert len(johor_only) == 8
    assert all(row.subdivision_codes == ("MY-01",) for row in johor_only)
    nationwide = [row for row in rows if row.is_nationwide]
    assert len(nationwide) == 15
    assert all(row.subdivision_codes == () for row in nationwide)

    by_date = {row.holiday_date: row for row in rows}
    diwali = by_date[date(2026, 11, 8)]
    assert diwali.name == "Diwali"
    assert diwali.is_nationwide is False
    assert by_date[date(2026, 8, 31)].name == "National Day"
    assert by_date[date(2026, 8, 31)].is_nationwide is True

    # 23 March is in BOTH lists, under different names. Johor keeps the
    # Sultan's birthday; the national replacement day is not stored.
    on_23_march = [row for row in rows if row.holiday_date == date(2026, 3, 23)]
    assert [row.name for row in on_23_march] == ["Birthday of the Sultan of Johor"]
    assert on_23_march[0].is_nationwide is False
    assert "Eid al-Fitr (Second Day) (observed)" not in [row.name for row in on_23_march]
    # In Johor that observed day is 24 March.
    assert by_date[date(2026, 3, 24)].name == "Eid al-Fitr (Second Day) (observed)"
    # Exactly one pair is only in the national list (the one just named).
    assert national_only == 1
    # 1 January is not a holiday in the Johor list.
    assert date(2026, 1, 1) not in by_date


def test_johor_2027_equals_the_values_of_the_library_fact_file() -> None:
    """Rule (contract HOL-12, T-C-31): 20 rows; 8 February is a Johor holiday."""
    rows, rejected, national_only = holiday_service.johor_holiday_rows(2027)

    assert rejected == 0
    assert len(rows) == 20
    assert keys_of(rows) == JOHOR_2027
    assert {row.holiday_date for row in rows if not row.is_nationwide} == JOHOR_ONLY_2027
    on_8_february = [row for row in rows if row.holiday_date == date(2027, 2, 8)]
    assert [row.name for row in on_8_february] == ["Beginning of Ramadan"]
    assert on_8_february[0].is_nationwide is False
    assert on_8_february[0].subdivision_codes == ("MY-01",)
    # The national list has "Chinese New Year (Second Day) (observed)" on that date.
    assert national_only == 1
    assert {row.source for row in rows} == {"holidays_library"}


def test_no_johor_name_is_marked_estimated_for_2026_and_2027() -> None:
    """Rule (contract HOL-13, fact file 5.3): names are stored as the library returns them."""
    for year in (2026, 2027):
        rows, _, _ = holiday_service.johor_holiday_rows(year)
        assert not any("estimated" in row.name for row in rows)
        assert all(1 <= len(row.name) <= 120 for row in rows)


def test_the_library_needs_no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule (contract HOL-11, T-C-32): the dates are computed on this PC."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the holidays library tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)

    rows, rejected, _ = holiday_service.johor_holiday_rows(2026)

    assert len(rows) == 23
    assert rejected == 0


# ---------------------------------------------------------------------
# T-C-33, T-C-34: the Malaysian sync
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_malaysian_sync_stores_the_library_rows(
    worker_sessions: Callable[[], Session],
    db_session: Session,
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-13, HOL-15, T-C-33): 43 pairs for 2026 and 2027; no HTTP at all."""
    outcome = holiday_service.sync_malaysia_holidays(worker_sessions, now=fake_clock.now)

    assert outcome == RunOutcome(
        status="success",
        records_fetched=43,
        records_inserted=43,
        attempt_count=1,
        http_status=None,
        error_message=None,
    )
    rows = stored_holidays(db_session, "MY")
    assert keys_of(rows) == JOHOR_2026 + JOHOR_2027
    for row in rows:
        assert row.source == "holidays_library"
        assert row.local_name is None
        assert row.is_void is False
        assert row.notes is None
    diwali = stored_holiday(db_session, "MY", date(2026, 11, 8), "Diwali")
    assert diwali.is_nationwide is False
    assert diwali.subdivision_codes == ["MY-01"]
    national_day = stored_holiday(db_session, "MY", date(2026, 8, 31), "National Day")
    assert national_day.is_nationwide is True
    assert national_day.subdivision_codes == []
    # Nothing was written for Singapore.
    assert stored_holidays(db_session, "SG") == []


@pytest.mark.db
def test_a_second_malaysian_sync_inserts_nothing(
    worker_sessions: Callable[[], Session],
    db_session: Session,
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-14, T-C-33): insert if absent, as for Singapore."""
    holiday_service.sync_malaysia_holidays(worker_sessions, now=fake_clock.now)
    ids_before = [row.id for row in stored_holidays(db_session, "MY")]

    second = holiday_service.sync_malaysia_holidays(worker_sessions, now=fake_clock.now)

    assert second.status == "success"
    assert second.records_fetched == 43
    assert second.records_inserted == 0
    assert second.http_status is None
    assert second.attempt_count == 1
    assert [row.id for row in stored_holidays(db_session, "MY")] == ids_before


@pytest.mark.db
def test_malaysian_void_rows_stay_void_and_missing_dates_are_named(
    worker_sessions: Callable[[], Session],
    db_session: Session,
) -> None:
    """Rule (contract HOL-14, HOL-8, HOL-10): the same rules with MY and holidays_library."""
    note = "voided by the owner (a test)"
    # A library row the owner voided: the library still returns it.
    voided = make_holiday_record(
        db_session,
        country_code="MY",
        holiday_date=date(2026, 11, 9),
        name="Diwali (observed)",
        is_nationwide=False,
        subdivision_codes=["MY-01"],
        source="holidays_library",
        is_void=True,
        notes=note,
    )
    # A library row the library does not return (any more).
    make_holiday_record(
        db_session,
        country_code="MY",
        holiday_date=date(2026, 10, 1),
        name="A Day The Library Dropped",
        source="holidays_library",
    )
    voided_id = voided.id
    db_session.commit()

    outcome = holiday_service.sync_malaysia_holidays(worker_sessions, years=(2026,))

    assert outcome.status == "partial"
    assert outcome.error_message == "no longer returned by the source: 2026-10-01"
    assert outcome.records_fetched == 23
    # 23 pairs; one key already existed (the voided row).
    assert outcome.records_inserted == 22
    row = stored_holiday(db_session, "MY", date(2026, 11, 9), "Diwali (observed)")
    assert row.id == voided_id
    assert row.is_void is True
    assert row.notes == note
    # The dropped row is kept: the owner decides.
    assert count_rows(db_session, HolidayRecord, HolidayRecord.country_code == "MY") == 24


def test_the_library_raising_gives_a_failed_run_with_the_class_name_only(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule (contract HOL-15, CV-3, T-C-34): "holidays library error: <ClassName>"."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex

    def broken_library(*args: object, **kwargs: object) -> None:
        raise NotImplementedError(f"text of the library error {marker}")

    # The service looks the function up on the holidays package itself.
    monkeypatch.setattr(holiday_service.holidays, "country_holidays", broken_library)

    outcome = holiday_service.sync_malaysia_holidays(no_database, years=(2026, 2027))

    assert outcome == RunOutcome(
        status="failed",
        records_fetched=0,
        records_inserted=0,
        attempt_count=1,
        http_status=None,
        error_message="holidays library error: NotImplementedError",
    )
    assert marker not in caplog.text


def test_a_year_without_any_pair_gives_a_failed_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule (contract HOL-15): an empty list never means "Johor has no holiday"."""
    # Replaced on its own module: sync_malaysia_holidays calls it by its plain name.
    monkeypatch.setattr(holiday_service, "johor_holiday_rows", lambda year: ([], 0, 0))

    outcome = holiday_service.sync_malaysia_holidays(no_database, years=(2026,))

    assert outcome.status == "failed"
    assert outcome.records_inserted == 0
    assert outcome.http_status is None
    assert outcome.attempt_count == 1


def test_a_name_longer_than_120_characters_rejects_that_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract HOL-13, HOL-15): the item is rejected and the run is partial."""
    real_rows, _, _ = holiday_service.johor_holiday_rows(2026)

    def one_item_rejected(year: int) -> tuple[list[HolidayRow], int, int]:
        # What johor_holiday_rows hands back when one name did not fit.
        return real_rows[:-1], 1, 1

    monkeypatch.setattr(holiday_service, "johor_holiday_rows", one_item_rejected)
    captured = replace_repository(monkeypatch)
    stub = StubSession()

    outcome = holiday_service.sync_malaysia_holidays(lambda: stub, years=(2026,))

    assert outcome.status == "partial"
    assert outcome.error_message == "1 item(s) rejected"
    assert outcome.records_fetched == 23
    assert outcome.records_inserted == 22
    assert len(captured) == 22
    assert {row["source"] for row in captured} == {"holidays_library"}
    assert all(isinstance(row["subdivision_codes"], list) for row in captured)


@pytest.mark.db
def test_a_failing_malaysian_data_transaction_stores_nothing(
    worker_sessions: Callable[[], Session],
    db_session: Session,
) -> None:
    """Rule (contract HOL-15, CV-3): the data transaction failed, so the run is failed."""
    sessions = failing_sessions(worker_sessions, fail_on_calls={1})

    outcome = holiday_service.sync_malaysia_holidays(sessions, years=(2026,))

    assert outcome.status == "failed"
    assert outcome.records_fetched == 23
    assert outcome.records_inserted == 0
    assert (outcome.error_message or "").startswith("database error: OperationalError")
    assert stored_holidays(db_session, "MY") == []


# ---------------------------------------------------------------------
# The repository: what it refuses before any statement
# ---------------------------------------------------------------------
class _NoStatements:
    """A stand-in session that fails the test when a statement is sent."""

    def execute(self, *args: object, **kwargs: object) -> None:
        raise AssertionError("no statement may be sent in this test")


@pytest.mark.parametrize("owner_column", ["id", "is_void", "notes", "fetched_at"])
def test_the_repository_never_sends_the_columns_of_the_owner_or_the_database(
    owner_column: str,
) -> None:
    """Rule (contract 9.1 insert_holiday_rows, I-13): id, is_void, notes, fetched_at are refused."""
    row = {
        "country_code": "SG",
        "holiday_date": date(2026, 1, 1),
        "name": "New Year's Day",
        "is_nationwide": True,
        "source": "nager_date",
        owner_column: "anything",
    }

    with pytest.raises(ValueError):
        holidays_repo.insert_holiday_rows(_NoStatements(), [row])  # type: ignore[arg-type]


# ---------------------------------------------------------------------
# Added after the review of Phase 4 (contract HOL-4, HOL-9): an answer that is
# an EMPTY list is never read as "no holidays". Both tests use a deliberately
# empty answer: Nager.Date was never seen to send one for Singapore.
# ---------------------------------------------------------------------
def test_when_every_call_answers_an_empty_list_the_run_is_failed(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract HOL-4, HOL-9): four empty lists store nothing and are not a success."""
    routes = mock_nager(respx_mock, overrides={key: answer_of([]) for key in URLS})

    # The database is never reached: no call gave a usable list.
    outcome = sync_singapore(
        collector_client, no_database, collector_settings, recorded_waits, fake_clock
    )

    assert all(route.call_count == 1 for route in routes.values())
    assert outcome.status == "failed"
    assert (outcome.records_fetched, outcome.records_inserted) == (0, 0)
    assert outcome.http_status == 200
    assert outcome.error_message == (
        "v3 2026: empty list; v4 2026: empty list; v3 2027: empty list; v4 2027: empty list"
    )
    # An empty list is an answer, not an error: it is not retried.
    assert recorded_waits == []


def test_one_empty_list_among_good_answers_is_partial_and_names_the_call(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract HOL-4, HOL-9, HOL-10): the call is unusable; its year is not compared."""
    mock_nager(respx_mock, overrides={("v4", 2027): answer_of([])})
    captured = replace_repository(monkeypatch)
    compared_years: list[int] = []
    real_list = holidays_repo.list_stored_holidays

    def watching_list(session: Any, **filters: Any) -> set[tuple[date, str]]:
        compared_years.append(filters["first_day"].year)
        return real_list(session, **filters)

    monkeypatch.setattr(holidays_repo, "list_stored_holidays", watching_list)
    stub = StubSession()

    outcome = sync_singapore(
        collector_client, lambda: stub, collector_settings, recorded_waits, fake_clock
    )

    assert outcome.status == "partial"
    assert outcome.error_message == "v4 2027: empty list"
    # 11 + 11 items of 2026 and the 11 v3 items of 2027.
    assert outcome.records_fetched == 33
    assert len(captured) == 25
    # Only the year in which every call was usable is compared with the stored rows.
    assert compared_years == [2026]
