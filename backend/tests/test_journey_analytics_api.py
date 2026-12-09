"""Tests of GET /api/v1/journey/analytics through the HTTP API (design contract 3.5, 6.3).

What is checked here (docs/ui_simplify_proposal.md, section 6.3, Backend-B):

- BA-02: only accepted rows of the allowed sources count; pending, flagged and
  rejected rows do not; synthetic rows do not count in test mode;
- BA-07: display_basis through the API, and level_fallback is never null;
- BA-08: the share, its limit of 30 measured periods, window_buckets, and no
  key with the word "score";
- BA-09: 503 when the four analytics slots are busy, on every request;
- BA-11: the comparison is filtered by direction and vehicle;
- BA-13: without a serving forecaster every share is null, every
  level_buckets is 0 and the reason is "no_level_rule";
- BA-14: latest_bucket_at, and no busiest band is named on a share of 0
  (review fix R1: the reason "no_high_or_severe_periods");
- the whole answer of an empty database, the 422 answers, the travel order of
  the legs and that no token is needed.

The pure rules (bands, groups, combined mean, low_sample, busiest period,
schema, fixtures) are in test_journey_analytics_rules.py.

Every region, frame, detector version, forecaster, traffic row and waiting
time below is a MADE-UP test input (MADEUP_SHAPE), written inside the
rolled-back test transaction of the test database. Nothing here is a project
result. The request clock is fixed at NOW (Wednesday 9 December 2026, 14:05
Singapore time) through the get_now override; no test sleeps.

The file has two parts. Part 1 needs no database: the values FastAPI refuses
and the 503 of the slot limit, which is answered before any query. Part 2
uses the test database (mark "db").
"""

from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Final
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.core.errors import DatabaseUnavailableError, NotFoundError
from app.database.session import get_db
from app.main import create_app
from app.models import CameraRegion, ModelVersion, TrafficRecord, WaitObservation
from app.repositories import locations as locations_repo
from app.schemas.analytics import AnalyticsQuery, LevelCounts
from app.schemas.journey_analytics import JourneyAnalyticsResponse
from app.services import analytics as analytics_service
from app.services import journey_analytics as journey_analytics_service
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import use_api_settings
from tests.ground_truth_fixtures import madeup_label, make_demo_api_settings
from tests.planner_fixtures import add_level_region, add_level_row, make_detector, make_forecaster

# ---------------------------------------------------------------------
# Constants typed from the contract (section 3.5)
# ---------------------------------------------------------------------
SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")
NOW: Final[datetime] = datetime(2026, 12, 9, 6, 5, tzinfo=UTC)  # Wed 14:05 SGT
TODAY: Final[date] = date(2026, 12, 9)
DAILY_DATES: Final[list[date]] = [date(2026, 12, day) for day in range(3, 10)]
DAILY_KEYS: Final[list[str]] = [day.isoformat() for day in DAILY_DATES]
BANDS: Final[list[tuple[str, int, int]]] = [
    ("00_05", 0, 5),
    ("05_10", 5, 10),
    ("10_16", 10, 16),
    ("16_21", 16, 21),
    ("21_24", 21, 24),
]
# window_buckets at 14:05 Singapore time, worked out by hand: a past day has
# 288 periods, today 14 * 12 + 1 = 169, the daily window 6 * 288 + 169.
TODAY_WINDOW: Final[int] = 169
WEEK_WINDOW: Final[int] = 1897
DAILY_WINDOWS: Final[list[int]] = [288, 288, 288, 288, 288, 288, 169]
# 28 dates per band: 28 * 60, 28 * 60, 27 * 72 + 49, 27 * 60, 27 * 36.
BAND_WINDOWS: Final[list[int]] = [1680, 1680, 1993, 1620, 972]

DEFAULT_QUERY: Final[str] = "crossing=CAUSEWAY&direction=SG_TO_MY&travel_mode=car"
ENV_NAMES: Final[tuple[str, ...]] = (
    "DEMO_MODE",
    "PREDICTIONS_MAX_AGE_SECONDS",
    "TRAFFIC_CURRENT_MAX_AGE_SECONDS",
)
NAMES: Final[dict[str, str]] = {
    "WOODLANDS": "Woodlands Checkpoint",
    "TUAS": "Tuas Checkpoint",
    "JB_CIQ": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
    "SECOND_LINK": "Kompleks Sultan Abu Bakar (Second Link CIQ)",
}
COUNTRIES: Final[dict[str, str]] = {
    "WOODLANDS": "SG",
    "TUAS": "SG",
    "JB_CIQ": "MY",
    "SECOND_LINK": "MY",
}
COMPARISON_ORDER: Final[list[str]] = ["WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK"]
DEMO_NOTICE: Final[str] = "Demonstration data - not real traffic"
WAIT_NOTE: Final[str] = (
    "Analytics show congestion from camera counts only; no waiting time is shown (not enough "
    "measured data yet)."
)
NO_SERVING_RULE: Final[dict[str, Any]] = {
    "rule": "no_serving_forecaster",
    "serving_model_version": None,
    "training_data_source": None,
    "note": (
        "No serving forecaster: no congestion level or score is given; the figures are counts only."
    ),
}

# Made-up test inputs for the level rule: references and class thresholds of
# a made-up forecaster, and one (total, density) pair per level. With n_ref
# 10, no spacing and equal weights the score is 100 * (density + total / 10)
# / 3: 0.0, 33.3, 50.0 and 66.7, against the thresholds 20, 40 and 60.
MADEUP_REFERENCE: Final[tuple[float, float]] = (10.0, 1.0)
MADEUP_THRESHOLDS: Final[tuple[float, float, float]] = (20.0, 40.0, 60.0)
MADEUP_LEVEL_VALUES: Final[dict[str, tuple[int, float]]] = {
    "LOW": (0, 0.0),
    "MODERATE": (10, 0.0),
    "HIGH": (10, 0.5),
    "SEVERE": (10, 1.0),
}


def remove_setting_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the setting names that change the answer out of the environment."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def api_test_settings() -> Settings:
    """Test settings without the .env file."""
    return Settings(_env_file=None, app_env="test")  # type: ignore[call-arg]


def sgt(day: date, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """The UTC moment of a Singapore local time."""
    return datetime.combine(day, time(hour, minute, second), tzinfo=SINGAPORE).astimezone(UTC)


def zero_figure(code: str) -> dict[str, Any]:
    """The figure of a checkpoint without any observed wait: count 0, null minutes."""
    return {
        "checkpoint_code": code,
        "mean_wait_minutes": None,
        "min_wait_minutes": None,
        "max_wait_minutes": None,
        "observation_count": 0,
        "low_sample": True,
    }


def zero_wait_group(
    key: str, codes: Sequence[str], start_hour: int | None = None, end_hour: int | None = None
) -> dict[str, Any]:
    """A group without any observed wait."""
    return {
        "group_key": key,
        "start_hour": start_hour,
        "end_hour": end_hour,
        "legs": [zero_figure(code) for code in codes],
        "combined_mean_wait_minutes": None,
        "combined_unavailable_reason": "no_observations",
        "min_wait_minutes": None,
        "max_wait_minutes": None,
        "observation_count": 0,
        "low_sample": True,
    }


def level_group(
    key: str,
    window: int,
    *,
    share: float | None = None,
    buckets: int = 0,
    start_hour: int | None = None,
    end_hour: int | None = None,
) -> dict[str, Any]:
    """One group of the level block; without values: no measured period and no share."""
    return {
        "group_key": key,
        "start_hour": start_hour,
        "end_hour": end_hour,
        "high_or_severe_share": share,
        "level_buckets": buckets,
        "window_buckets": window,
    }


def keys_of(value: Any) -> set[str]:
    """Every key that occurs anywhere inside a decoded JSON value."""
    if isinstance(value, dict):
        found = set(value)
        for item in value.values():
            found |= keys_of(item)
        return found
    if isinstance(value, list):
        return set().union(*(keys_of(item) for item in value)) if value else set()
    return set()


# =====================================================================
# Part 1: without a database
# =====================================================================
class NoDatabase:
    """Stands for the request's session in a test that must not reach the database."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("the request used the database")


@pytest.fixture
def offline_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A client whose requests must not touch a database; the request time is NOW."""
    remove_setting_variables(monkeypatch)
    application = create_app(api_test_settings())

    def override_get_db() -> Iterator[NoDatabase]:
        yield NoDatabase()

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[deps.get_now] = lambda: NOW
    yield TestClient(application)
    application.dependency_overrides.clear()


@pytest.fixture
def full_analytics_slots() -> Iterator[int]:
    """Take every analytics slot for the test, then give them back."""
    taken = 0
    for _ in range(analytics_service.MAX_CONCURRENT_ANALYTICS):
        assert analytics_service._ANALYTICS_SLOTS.acquire(blocking=False)
        taken += 1
    try:
        yield taken
    finally:
        for _ in range(taken):
            analytics_service._ANALYTICS_SLOTS.release()


@pytest.mark.parametrize(
    ("query", "locs"),
    [
        ("", [["query", "crossing"], ["query", "direction"], ["query", "travel_mode"]]),
        ("direction=SG_TO_MY&travel_mode=car", [["query", "crossing"]]),
        ("crossing=CAUSEWAY&travel_mode=car", [["query", "direction"]]),
        ("crossing=CAUSEWAY&direction=SG_TO_MY", [["query", "travel_mode"]]),
        ("crossing=WOODLANDS&direction=SG_TO_MY&travel_mode=car", [["query", "crossing"]]),
        ("crossing=causeway&direction=SG_TO_MY&travel_mode=car", [["query", "crossing"]]),
        ("crossing=CAUSEWAY&direction=NORTH&travel_mode=car", [["query", "direction"]]),
        ("crossing=CAUSEWAY&direction=SG_TO_MY&travel_mode=lorry", [["query", "travel_mode"]]),
        # "other" is a stored travel mode, but it is not offered for a journey.
        ("crossing=CAUSEWAY&direction=SG_TO_MY&travel_mode=other", [["query", "travel_mode"]]),
    ],
)
def test_a_missing_or_unknown_parameter_is_a_422_before_any_query(
    offline_client: TestClient, query: str, locs: list[list[str]]
) -> None:
    """3.5: crossing, direction and travel_mode are all required; a missing or unknown value
    is a 422 validation_error on that parameter, answered before any database read."""

    # Rule (contract 3.1, 3.5): 422 for a parameter that is missing or not valid.
    response = offline_client.get(api_url(f"/journey/analytics?{query}"))

    assert_error(response, 422, "validation_error")
    assert [item["loc"] for item in response.json()["error"]["details"]] == locs


@pytest.mark.parametrize(
    "query",
    [
        "crossing=CAUSEWAY&direction=SG_TO_MY&travel_mode=car",
        "crossing=CAUSEWAY&direction=MY_TO_SG&travel_mode=motorcycle",
        "crossing=SECOND_LINK&direction=SG_TO_MY&travel_mode=bus",
    ],
)
def test_ba09_with_every_slot_busy_the_route_answers_503_before_any_query(
    offline_client: TestClient, full_analytics_slots: int, query: str
) -> None:
    """BA-09 (3.1, 3.5, R13): the level block is computed on every request and takes one of
    the four analytics slots; with all four busy the answer is 503 database_unavailable in
    the one error shape, for every journey and vehicle, and nothing is read."""
    assert full_analytics_slots == 4

    # Rule (contract 3.1): J4 takes one slot on every request; 503 when none is free.
    response = offline_client.get(api_url(f"/journey/analytics?{query}"))

    assert_error(response, 503, "database_unavailable")


def test_ba09_the_service_refuses_at_once_and_never_touches_the_session(
    full_analytics_slots: int,
) -> None:
    """BA-09: with every slot taken the service raises DatabaseUnavailableError before the
    first query (the session stand-in fails on any use)."""
    # Rule (contract 3.5): the slot is taken exactly as _analytics takes it.
    with pytest.raises(DatabaseUnavailableError):
        journey_analytics_service.journey_analytics(
            NoDatabase(),  # type: ignore[arg-type]
            crossing="CAUSEWAY",
            direction="SG_TO_MY",
            travel_mode="car",
            now=NOW,
            data_source="real",
            database_mode="test",
        )
    with pytest.raises(DatabaseUnavailableError):
        analytics_service.journey_level_figures(
            NoDatabase(),  # type: ignore[arg-type]
            crossing="CAUSEWAY",
            direction="SG_TO_MY",
            now=NOW,
            data_source="real",
        )


def test_ba09_a_slot_is_given_back_after_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """BA-09: a request that fails (here a MADE-UP world without checkpoints) frees its slot,
    so later requests are not refused."""
    monkeypatch.setattr(locations_repo, "list_locations_with_pairs", lambda session: [])
    for _ in range(analytics_service.MAX_CONCURRENT_ANALYTICS + 2):
        with pytest.raises(NotFoundError):
            journey_analytics_service.journey_analytics(
                NoDatabase(),  # type: ignore[arg-type]
                crossing="CAUSEWAY",
                direction="SG_TO_MY",
                travel_mode="car",
                now=NOW,
                data_source="real",
                database_mode="test",
            )

    # Rule (R8-5, kept for the new function): every slot is free again.
    assert all(
        analytics_service._ANALYTICS_SLOTS.acquire(blocking=False)
        for _ in range(analytics_service.MAX_CONCURRENT_ANALYTICS)
    )
    for _ in range(analytics_service.MAX_CONCURRENT_ANALYTICS):
        analytics_service._ANALYTICS_SLOTS.release()


def test_a_wrong_argument_of_the_service_is_a_programming_mistake() -> None:
    """The service refuses a time without a zone, an unknown crossing, direction, data source
    or database mode with ValueError before it reads anything."""
    arguments: dict[str, Any] = {
        "crossing": "CAUSEWAY",
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "now": NOW,
        "data_source": "real",
        "database_mode": "test",
    }
    for name, wrong in (
        ("now", datetime(2026, 12, 9, 6, 5)),
        ("crossing", "MADEUP_BRIDGE"),
        ("direction", "NORTH"),
        ("data_source", "madeup"),
        ("database_mode", "madeup"),
    ):
        with pytest.raises(ValueError):
            journey_analytics_service.journey_analytics(
                NoDatabase(),  # type: ignore[arg-type]
                **{**arguments, name: wrong},
            )


# =====================================================================
# Part 2: with the test database
# =====================================================================
@pytest.fixture
def journey_api(api_app: FastAPI, db_session: Session, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    """The API reads test settings and the clock NOW.

    traffic_records, camera_regions and wait_observations are emptied inside
    the test's own transaction (they are empty after the rebuild anyway), so
    the expected answers do not depend on a row another test may have left.
    The delete is undone with everything else when the test ends.
    """
    remove_setting_variables(monkeypatch)
    use_api_settings(api_app, api_test_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: NOW
    db_session.execute(delete(TrafficRecord))
    db_session.execute(delete(CameraRegion))
    db_session.execute(delete(WaitObservation))
    db_session.commit()
    return api_app


def get_ok(client: TestClient, query: str = DEFAULT_QUERY) -> dict[str, Any]:
    """GET /journey/analytics without a token; the answer must be 200."""
    response = client.get(api_url(f"/journey/analytics?{query}"))
    assert response.status_code == 200, response.text
    return response.json()


def add_wait(
    session: Session,
    code: str,
    observed_at: datetime,
    minutes: float,
    *,
    direction: str = "SG_TO_MY",
    travel_mode: str = "car",
    source: str = "user_report",
    status: str = "accepted",
) -> None:
    """Insert one MADE-UP waiting time (a test input, never a project label)."""
    madeup_label(
        session,
        location_code=code,
        direction=direction,
        travel_mode=travel_mode,
        observed_at=observed_at,
        wait_minutes=minutes,
        source=source,
        quality_status=status,
    )


def add_many_waits(session: Session, code: str, count: int, *, first: datetime) -> None:
    """count MADE-UP accepted user reports of 10 minutes by one made-up account, one per
    minute from first (SG_TO_MY, car)."""
    user = factories.make_user(session)
    location_id = factories.get_location(session, code).id
    for index in range(count):
        factories.make_wait_observation(
            session,
            location_id=location_id,
            direction="SG_TO_MY",
            travel_mode="car",
            observed_at=first + timedelta(minutes=index),
            wait_minutes=Decimal("10.00"),
            source="user_report",
            quality_status="accepted",
            user_id=user.id,
        )


def add_level_rows(
    session: Session,
    region: CameraRegion,
    detector: ModelVersion,
    first: datetime,
    levels: Sequence[str],
) -> None:
    """One MADE-UP traffic row per 5-minute period from first, each with the made-up values
    that give this level under the made-up forecaster."""
    for index, level in enumerate(levels):
        total, density = MADEUP_LEVEL_VALUES[level]
        add_level_row(
            session,
            region=region,
            observed_at=first + timedelta(minutes=5 * index, seconds=30),
            detector_id=detector.id,
            total=total,
            density=density,
            spacing=None,
        )


# ---------------------------------------------------------------------
# The whole answer of an empty database (BA-13, BA-14 without rows)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_ba13_the_whole_answer_of_an_empty_database(
    journey_api: FastAPI, client: TestClient
) -> None:
    """BA-13, BA-03, BA-14 (3.5): no observed wait, no camera row and no serving forecaster.
    The answer is still complete: every group is listed with count 0 and null minutes, the
    basis is "level_fallback", the level block is given with every share null and every
    level_buckets 0, level_rule says that no forecaster serves and the busiest reason is
    "no_level_rule". No value is 0 where nothing was measured, and no key is a score."""
    legs = ["WOODLANDS", "JB_CIQ"]

    # Rule (contract 3.5): field list, order, reasons; level_fallback is never null.
    body = get_ok(client)

    assert body == {
        "retrieved_at": "2026-12-09T06:05:00Z",
        "data_source": "real",
        "timezone": "Asia/Singapore",
        "crossing": "CAUSEWAY",
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "display_basis": "level_fallback",
        "observation_sources": ["field_timing", "user_report"],
        "min_observations": 30,
        "daily_start_date": "2026-12-03",
        "daily_end_date": "2026-12-09",
        "pattern_start_date": "2026-11-12",
        "pattern_end_date": "2026-12-09",
        "latest_observed_at": None,
        "legs": [
            {
                "position": 1,
                "checkpoint_code": "WOODLANDS",
                "checkpoint_name": NAMES["WOODLANDS"],
                "country_code": "SG",
                "has_camera_coverage": True,
            },
            {
                "position": 2,
                "checkpoint_code": "JB_CIQ",
                "checkpoint_name": NAMES["JB_CIQ"],
                "country_code": "MY",
                "has_camera_coverage": False,
            },
        ],
        "today": zero_wait_group("today", legs),
        "week": zero_wait_group("week", legs),
        "daily": [zero_wait_group(key, legs) for key in DAILY_KEYS],
        "day_parts": [zero_wait_group(code, legs, first, end) for code, first, end in BANDS],
        "busiest_period": {
            "band_code": None,
            "combined_mean_wait_minutes": None,
            "unavailable_reason": "not_enough_observations",
        },
        "checkpoint_comparison": [
            {
                "checkpoint_code": code,
                "checkpoint_name": NAMES[code],
                "country_code": COUNTRIES[code],
                "mean_wait_minutes": None,
                "min_wait_minutes": None,
                "max_wait_minutes": None,
                "observation_count": 0,
                "low_sample": True,
            }
            for code in COMPARISON_ORDER
        ],
        "level_fallback": {
            "source_checkpoint": "WOODLANDS",
            "min_buckets": 30,
            "level_rule": NO_SERVING_RULE,
            "latest_bucket_at": None,
            "today": level_group("today", TODAY_WINDOW),
            "week": level_group("week", WEEK_WINDOW),
            "daily": [
                level_group(key, window)
                for key, window in zip(DAILY_KEYS, DAILY_WINDOWS, strict=True)
            ],
            "day_parts": [
                level_group(code, window, start_hour=first, end_hour=end)
                for (code, first, end), window in zip(BANDS, BAND_WINDOWS, strict=True)
            ],
            "busiest_period": {
                "band_code": None,
                "high_or_severe_share": None,
                "unavailable_reason": "no_level_rule",
            },
            "checkpoint_comparison": [
                {
                    "checkpoint_code": code,
                    "checkpoint_name": NAMES[code],
                    "high_or_severe_share": None,
                    "level_buckets": 0,
                    "window_buckets": WEEK_WINDOW,
                }
                for code in ("WOODLANDS", "TUAS")
            ],
            "note": WAIT_NOTE,
        },
        "notice": None,
    }
    assert list(body) == list(JourneyAnalyticsResponse.model_fields)
    assert [key for key in sorted(keys_of(body)) if "score" in key.lower()] == []


@pytest.mark.db
@pytest.mark.parametrize(
    ("crossing", "direction", "codes", "source"),
    [
        ("CAUSEWAY", "SG_TO_MY", ["WOODLANDS", "JB_CIQ"], "WOODLANDS"),
        ("CAUSEWAY", "MY_TO_SG", ["JB_CIQ", "WOODLANDS"], "WOODLANDS"),
        ("SECOND_LINK", "SG_TO_MY", ["TUAS", "SECOND_LINK"], "TUAS"),
        ("SECOND_LINK", "MY_TO_SG", ["SECOND_LINK", "TUAS"], "TUAS"),
    ],
)
@pytest.mark.parametrize("travel_mode", ["car", "motorcycle", "bus"])
def test_the_legs_are_in_travel_order_and_the_levels_come_from_the_camera_checkpoint(
    journey_api: FastAPI,
    client: TestClient,
    crossing: str,
    direction: str,
    codes: list[str],
    source: str,
    travel_mode: str,
) -> None:
    """3.5: for both crossings, both directions and each vehicle the answer echoes the three
    parameters, lists the checkpoint of the country you leave first in every group, and
    takes the level figures from the checkpoint WITH cameras of the crossing."""

    # Rule (contract 3.5): legs in travel order; level_fallback.source_checkpoint.
    body = get_ok(client, f"crossing={crossing}&direction={direction}&travel_mode={travel_mode}")

    assert (body["crossing"], body["direction"], body["travel_mode"]) == (
        crossing,
        direction,
        travel_mode,
    )
    assert [(leg["position"], leg["checkpoint_code"]) for leg in body["legs"]] == [
        (1, codes[0]),
        (2, codes[1]),
    ]
    assert [leg["has_camera_coverage"] for leg in body["legs"]] == [
        code == source for code in codes
    ]
    groups = [body["today"], body["week"], *body["daily"], *body["day_parts"]]
    assert len(groups) == 14
    assert all([figure["checkpoint_code"] for figure in group["legs"]] == codes for group in groups)
    assert body["level_fallback"]["source_checkpoint"] == source
    assert [item["checkpoint_code"] for item in body["checkpoint_comparison"]] == COMPARISON_ORDER
    assert [
        item["checkpoint_code"] for item in body["level_fallback"]["checkpoint_comparison"]
    ] == ["WOODLANDS", "TUAS"]


@pytest.mark.db
def test_no_token_is_needed_and_a_bad_token_changes_nothing(
    journey_api: FastAPI, client: TestClient
) -> None:
    """3.1: J4 answers 200 without a token, and a MADE-UP malformed bearer header is not even
    read (the same 200 answer)."""

    # Rule (contract 3.1): no token on J4.
    without = client.get(api_url(f"/journey/analytics?{DEFAULT_QUERY}"))
    with_bad = client.get(
        api_url(f"/journey/analytics?{DEFAULT_QUERY}"),
        headers={"Authorization": "Bearer madeup-not-a-token"},
    )

    assert without.status_code == 200, without.text
    assert with_bad.status_code == 200, with_bad.text
    assert with_bad.json() == without.json()


# ---------------------------------------------------------------------
# BA-02: which rows count
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_ba02_only_accepted_rows_of_the_allowed_sources_count(
    journey_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """BA-02 (3.5): at Woodlands today, MADE-UP rows of every status and source. In test
    mode only the accepted field timing and the accepted user report count; the pending,
    flagged and rejected rows and the accepted synthetic row do not. With demonstration
    settings only the synthetic row counts and the answer is marked. A row of another
    direction or vehicle is never counted for this one, and a car value never appears for
    a motorcycle or a bus."""
    # Rule (contract TST6-3): a synthetic row lives only in this rolled-back transaction.
    morning = sgt(TODAY, 8)
    add_wait(db_session, "WOODLANDS", morning, 10.0, source="field_timing")
    add_wait(db_session, "WOODLANDS", morning + timedelta(minutes=5), 20.0)
    add_wait(db_session, "WOODLANDS", morning + timedelta(minutes=10), 30.0, status="pending")
    add_wait(db_session, "WOODLANDS", morning + timedelta(minutes=15), 40.0, status="flagged")
    add_wait(db_session, "WOODLANDS", morning + timedelta(minutes=20), 50.0, status="rejected")
    add_wait(db_session, "WOODLANDS", morning + timedelta(minutes=25), 60.0, source="synthetic")
    add_wait(db_session, "WOODLANDS", morning + timedelta(minutes=30), 70.0, direction="MY_TO_SG")
    add_wait(
        db_session, "WOODLANDS", morning + timedelta(minutes=35), 80.0, travel_mode="motorcycle"
    )
    add_wait(db_session, "WOODLANDS", morning + timedelta(minutes=40), 90.0, travel_mode="other")
    db_session.commit()

    # Rule (contract 3.5): accepted rows of the allowed sources of the database mode.
    car = get_ok(client)
    motorcycle = get_ok(client, "crossing=CAUSEWAY&direction=SG_TO_MY&travel_mode=motorcycle")
    bus = get_ok(client, "crossing=CAUSEWAY&direction=SG_TO_MY&travel_mode=bus")
    other_way = get_ok(client, "crossing=CAUSEWAY&direction=MY_TO_SG&travel_mode=car")
    use_api_settings(journey_api, make_demo_api_settings())
    demo = get_ok(client)

    assert car["observation_sources"] == ["field_timing", "user_report"]
    assert car["today"]["legs"][0] == {
        "checkpoint_code": "WOODLANDS",
        "mean_wait_minutes": 15.0,
        "min_wait_minutes": 10.0,
        "max_wait_minutes": 20.0,
        "observation_count": 2,
        "low_sample": True,
    }
    assert car["today"]["observation_count"] == 2
    assert car["today"]["combined_unavailable_reason"] == "one_side_missing"
    assert car["latest_observed_at"] == "2026-12-09T00:05:00Z"
    assert (car["data_source"], car["notice"]) == ("real", None)

    assert motorcycle["today"]["legs"][0]["observation_count"] == 1
    assert motorcycle["today"]["legs"][0]["mean_wait_minutes"] == 80.0
    assert bus["today"] == zero_wait_group("today", ["WOODLANDS", "JB_CIQ"])
    assert bus["latest_observed_at"] is None

    assert [leg["checkpoint_code"] for leg in other_way["today"]["legs"]] == ["JB_CIQ", "WOODLANDS"]
    assert other_way["today"]["legs"][1]["observation_count"] == 1
    assert other_way["today"]["legs"][1]["mean_wait_minutes"] == 70.0

    assert demo["observation_sources"] == ["synthetic"]
    assert (demo["data_source"], demo["notice"]) == ("synthetic", DEMO_NOTICE)
    assert demo["today"]["legs"][0]["observation_count"] == 1
    assert demo["today"]["legs"][0]["mean_wait_minutes"] == 60.0
    assert demo["latest_observed_at"] == "2026-12-09T00:25:00Z"
    # One accepted report never switches the screen away from the camera figures.
    assert {car["display_basis"], demo["display_basis"]} == {"level_fallback"}


# ---------------------------------------------------------------------
# BA-03 and BA-11 through the database
# ---------------------------------------------------------------------
@pytest.mark.db
def test_ba11_the_comparison_is_filtered_by_direction_and_vehicle(
    journey_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """BA-11 (3.5): the four comparison figures hold the accepted rows of the daily window of
    the asked direction and vehicle only, also for the checkpoints that are not legs of the
    journey; the read window is the pattern window (28 Singapore dates)."""
    noon = sgt(date(2026, 12, 6), 12)
    add_wait(db_session, "WOODLANDS", noon, 22.0)
    add_wait(db_session, "WOODLANDS", noon + timedelta(minutes=1), 24.0)
    add_wait(db_session, "TUAS", noon, 15.5)
    add_wait(db_session, "JB_CIQ", noon, 14.5)
    add_wait(db_session, "SECOND_LINK", noon, 10.0)
    add_wait(db_session, "SECOND_LINK", noon, 99.0, direction="MY_TO_SG")
    add_wait(db_session, "TUAS", noon + timedelta(minutes=2), 88.0, travel_mode="bus")
    # The first moment of the pattern window counts in its band; one minute earlier does not.
    add_wait(db_session, "WOODLANDS", sgt(date(2026, 11, 12), 0), 31.0)
    add_wait(db_session, "WOODLANDS", sgt(date(2026, 11, 11), 23, 59), 77.0)
    db_session.commit()

    # Rule (contract 3.5): four entries in the fixed order; this direction and vehicle.
    body = get_ok(client)

    comparison = body["checkpoint_comparison"]
    assert [item["checkpoint_code"] for item in comparison] == COMPARISON_ORDER
    assert [item["observation_count"] for item in comparison] == [2, 1, 1, 1]
    assert [item["mean_wait_minutes"] for item in comparison] == [23.0, 15.5, 14.5, 10.0]
    assert all(item["low_sample"] is True for item in comparison)
    # BA-03: the day of the rows, the week and the newest counted time of the two legs.
    by_day = {group["group_key"]: group for group in body["daily"]}
    assert by_day["2026-12-06"]["combined_mean_wait_minutes"] == 37.5  # 23.0 + 14.5
    assert by_day["2026-12-06"]["observation_count"] == 3
    assert by_day["2026-12-05"] == zero_wait_group("2026-12-05", ["WOODLANDS", "JB_CIQ"])
    assert body["week"]["observation_count"] == 3
    assert body["latest_observed_at"] == "2026-12-06T04:01:00Z"
    # The pattern window: the row of 12 November 00:00 is in band 00_05, the one before is not.
    by_band = {group["group_key"]: group for group in body["day_parts"]}
    assert by_band["00_05"]["legs"][0] == {
        "checkpoint_code": "WOODLANDS",
        "mean_wait_minutes": 31.0,
        "min_wait_minutes": 31.0,
        "max_wait_minutes": 31.0,
        "observation_count": 1,
        "low_sample": True,
    }
    assert by_band["10_16"]["observation_count"] == 3
    assert sum(group["observation_count"] for group in body["day_parts"]) == 4

    # The other vehicle and the other direction see their own rows only.
    bus = get_ok(client, "crossing=SECOND_LINK&direction=SG_TO_MY&travel_mode=bus")
    assert [item["observation_count"] for item in bus["checkpoint_comparison"]] == [0, 1, 0, 0]
    assert bus["checkpoint_comparison"][1]["mean_wait_minutes"] == 88.0
    other_way = get_ok(client, "crossing=SECOND_LINK&direction=MY_TO_SG&travel_mode=car")
    assert [item["observation_count"] for item in other_way["checkpoint_comparison"]] == [
        0,
        0,
        0,
        1,
    ]


# ---------------------------------------------------------------------
# BA-07 through the database
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(("count", "basis"), [(29, "level_fallback"), (30, "observed_waits")])
def test_ba07_thirty_waits_on_one_leg_switch_the_basis(
    journey_api: FastAPI, client: TestClient, db_session: Session, count: int, basis: str
) -> None:
    """BA-07 (3.5): with 29 MADE-UP accepted waits at one leg in the daily window the basis
    is "level_fallback"; with 30 it is "observed_waits". The level block is given in both
    cases, and the group stays low_sample because the other leg has no wait."""
    add_many_waits(db_session, "JB_CIQ", count, first=sgt(date(2026, 12, 5), 9))
    db_session.commit()

    # Rule (contract 3.5): display_basis; level_fallback is in every answer, never null.
    body = get_ok(client)

    assert body["display_basis"] == basis
    assert body["level_fallback"] is not None
    assert body["level_fallback"]["source_checkpoint"] == "WOODLANDS"
    week_leg = body["week"]["legs"][1]
    assert (week_leg["checkpoint_code"], week_leg["observation_count"]) == ("JB_CIQ", count)
    assert week_leg["low_sample"] is (count < 30)
    assert week_leg["mean_wait_minutes"] == 10.0
    assert body["week"]["low_sample"] is True
    assert body["week"]["combined_unavailable_reason"] == "one_side_missing"
    assert body["busiest_period"]["unavailable_reason"] == "not_enough_observations"


# ---------------------------------------------------------------------
# BA-08 and BA-14: the level block with a serving forecaster
# ---------------------------------------------------------------------
def madeup_level_world(session: Session) -> None:
    """MADE-UP camera rows of one Woodlands region and one Tuas region (both SG_TO_MY) under a
    MADE-UP serving forecaster. Every row is a test input, not a project result.

    Woodlands:
      8 Dec 16:00-18:25  30 periods: 12 HIGH, 6 SEVERE, 12 LOW   -> 18 / 30 = 0.6
      7 Dec 05:00-07:20  29 periods, all SEVERE                  -> too few: no share
      9 Dec 10:00-12:20  29 periods + 13:55: 10 HIGH, 20 MODERATE -> 10 / 30 = 0.3333
      9 Dec 15:00        1 period AFTER the request time          -> not read
      20 Nov 21:00-23:25 30 periods, all SEVERE (pattern window only) -> 1.0
      11 Nov 22:00       1 period before the pattern window       -> not read
    Tuas:
      9 Dec 00:00-02:25  30 periods + 14:00, all LOW              -> 0 / 31 = 0.0
    """
    woodlands = add_level_region(
        session, camera_source_id="2701", name="madeup_ja_w", direction="SG_TO_MY"
    )
    tuas = add_level_region(
        session, camera_source_id="4703", name="madeup_ja_t", direction="SG_TO_MY"
    )
    detector = make_detector(session)
    make_forecaster(
        session,
        references={"2701/madeup_ja_w": MADEUP_REFERENCE, "4703/madeup_ja_t": MADEUP_REFERENCE},
        thresholds={
            ("WOODLANDS", "SG_TO_MY"): MADEUP_THRESHOLDS,
            ("TUAS", "SG_TO_MY"): MADEUP_THRESHOLDS,
        },
    )
    add_level_rows(
        session,
        woodlands,
        detector,
        sgt(date(2026, 12, 8), 16),
        ["HIGH"] * 12 + ["SEVERE"] * 6 + ["LOW"] * 12,
    )
    add_level_rows(session, woodlands, detector, sgt(date(2026, 12, 7), 5), ["SEVERE"] * 29)
    add_level_rows(session, woodlands, detector, sgt(TODAY, 10), ["HIGH"] * 10 + ["MODERATE"] * 19)
    add_level_rows(session, woodlands, detector, sgt(TODAY, 13, 55), ["MODERATE"])
    add_level_rows(session, woodlands, detector, sgt(TODAY, 15), ["SEVERE"])
    add_level_rows(session, woodlands, detector, sgt(date(2026, 11, 20), 21), ["SEVERE"] * 30)
    add_level_rows(session, woodlands, detector, sgt(date(2026, 11, 11), 22), ["SEVERE"])
    add_level_rows(session, tuas, detector, sgt(TODAY, 0), ["LOW"] * 30)
    add_level_rows(session, tuas, detector, sgt(TODAY, 14), ["LOW"])


@pytest.mark.db
def test_ba08_the_share_its_limit_and_the_window_counts(
    journey_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """BA-08, BA-14 (3.5): with a MADE-UP serving forecaster the share of a group is
    (HIGH + SEVERE) / level_buckets, rounded to four decimals; it is null below 30 measured
    periods (the count is still given); window_buckets is 288 for a full past day and 169
    for today at 14:05; a row after the request time is not read; the week is one group of
    the daily window and the bands use the pattern window; latest_bucket_at is the start of
    the newest period with rows of THIS crossing's camera checkpoint; a measured share of
    0.0 is a value, not a missing one; no key is a score."""
    madeup_level_world(db_session)
    db_session.commit()

    # Rule (contract 3.5): share = (HIGH + SEVERE) / level_buckets; null below min_buckets.
    body = get_ok(client)

    level = body["level_fallback"]
    assert level["source_checkpoint"] == "WOODLANDS"
    assert level["min_buckets"] == 30
    assert level["level_rule"]["rule"] == "serving_forecaster"
    assert level["latest_bucket_at"] == "2026-12-09T05:55:00Z"  # 13:55 Singapore time
    assert level["today"] == level_group("today", 169, share=0.3333, buckets=30)
    # 18 + 29 + 10 of 89 measured periods at HIGH or SEVERE: 57 / 89 = 0.64044...
    assert level["week"] == level_group("week", 1897, share=0.6404, buckets=89)
    assert level["daily"] == [
        level_group("2026-12-03", 288),
        level_group("2026-12-04", 288),
        level_group("2026-12-05", 288),
        level_group("2026-12-06", 288),
        level_group("2026-12-07", 288, share=None, buckets=29),
        level_group("2026-12-08", 288, share=0.6, buckets=30),
        level_group("2026-12-09", 169, share=0.3333, buckets=30),
    ]
    assert level["day_parts"] == [
        level_group("00_05", 1680, start_hour=0, end_hour=5),
        level_group("05_10", 1680, share=None, buckets=29, start_hour=5, end_hour=10),
        level_group("10_16", 1993, share=0.3333, buckets=30, start_hour=10, end_hour=16),
        level_group("16_21", 1620, share=0.6, buckets=30, start_hour=16, end_hour=21),
        level_group("21_24", 972, share=1.0, buckets=30, start_hour=21, end_hour=24),
    ]
    assert level["busiest_period"] == {
        "band_code": "21_24",
        "high_or_severe_share": 1.0,
        "unavailable_reason": None,
    }
    assert level["checkpoint_comparison"] == [
        {
            "checkpoint_code": "WOODLANDS",
            "checkpoint_name": NAMES["WOODLANDS"],
            "high_or_severe_share": 0.6404,
            "level_buckets": 89,
            "window_buckets": 1897,
        },
        {
            "checkpoint_code": "TUAS",
            "checkpoint_name": NAMES["TUAS"],
            "high_or_severe_share": 0.0,
            "level_buckets": 31,
            "window_buckets": 1897,
        },
    ]
    assert level["note"] == WAIT_NOTE
    assert [key for key in sorted(keys_of(body)) if "score" in key.lower()] == []
    # The camera figures do not make an observed wait: the wait part stays empty.
    assert body["display_basis"] == "level_fallback"
    assert body["today"] == zero_wait_group("today", ["WOODLANDS", "JB_CIQ"])

    # The share is counted from the same level counts the existing daily analytics show.
    daily = analytics_service.daily(
        db_session,
        query=AnalyticsQuery(
            checkpoint_code="WOODLANDS",
            direction="SG_TO_MY",
            start_date=date(2026, 12, 8),
            end_date=date(2026, 12, 8),
        ),
        now=NOW,
        data_source="real",
        database_mode="test",
    )
    (figure,) = daily.pairs[0].figures
    assert figure.level_counts == LevelCounts(low=12, moderate=0, high=12, severe=6)
    assert (figure.level_counts.high + figure.level_counts.severe) / figure.level_buckets == 0.6


@pytest.mark.db
def test_ba14_the_level_block_follows_the_crossing_and_the_direction(
    journey_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """BA-14 (3.5): for the Second Link the figures and latest_bucket_at are those of Tuas
    (14:00), whatever the vehicle. Tuas has 31 measured periods and none at HIGH or SEVERE:
    its one band with a share is at 0.0, so NO busiest band is named and the reason is
    "no_high_or_severe_periods" (review fix R1; before it the answer named "00_05"). For
    the other direction, which has no MADE-UP region here, there is no measured period and
    latest_bucket_at is null, while the reason is "not_enough_data" (a forecaster serves)."""
    madeup_level_world(db_session)
    db_session.commit()

    # Rule (contract 3.5): figures for the camera checkpoint of the crossing, chosen direction.
    second_link = get_ok(client, "crossing=SECOND_LINK&direction=SG_TO_MY&travel_mode=motorcycle")
    other_way = get_ok(client, "crossing=CAUSEWAY&direction=MY_TO_SG&travel_mode=car")

    level = second_link["level_fallback"]
    assert level["source_checkpoint"] == "TUAS"
    assert level["latest_bucket_at"] == "2026-12-09T06:00:00Z"  # 14:00 Singapore time
    assert level["today"] == level_group("today", 169, share=0.0, buckets=31)
    assert level["week"] == level_group("week", 1897, share=0.0, buckets=31)
    # The band 00_05 HAS a share (30 measured periods) and it is 0.0: a value, not a
    # missing one. A band with no HIGH or SEVERE period is not "the busiest".
    assert [group["high_or_severe_share"] for group in level["day_parts"]] == [
        0.0,
        None,
        None,
        None,
        None,
    ]
    assert level["busiest_period"] == {
        "band_code": None,
        "high_or_severe_share": None,
        "unavailable_reason": "no_high_or_severe_periods",
    }
    assert [item["level_buckets"] for item in level["checkpoint_comparison"]] == [89, 31]

    empty = other_way["level_fallback"]
    assert empty["source_checkpoint"] == "WOODLANDS"
    assert empty["latest_bucket_at"] is None
    assert empty["level_rule"]["rule"] == "serving_forecaster"
    assert empty["today"] == level_group("today", 169)
    assert empty["week"] == level_group("week", 1897)
    assert all(group["level_buckets"] == 0 for group in [*empty["daily"], *empty["day_parts"]])
    assert empty["busiest_period"] == {
        "band_code": None,
        "high_or_severe_share": None,
        "unavailable_reason": "not_enough_data",
    }
    assert [item["level_buckets"] for item in empty["checkpoint_comparison"]] == [0, 0]


@pytest.mark.db
def test_ba13_camera_rows_without_a_serving_forecaster_give_no_level(
    journey_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """BA-13, BA-14 (3.5): MADE-UP camera rows exist but no forecaster serves. Every share is
    null and every level_buckets is 0, level_rule says so and the busiest reason is
    "no_level_rule" (not "not_enough_data"); latest_bucket_at still names the newest period
    with camera rows."""
    region = add_level_region(
        db_session, camera_source_id="2701", name="madeup_ja_w", direction="SG_TO_MY"
    )
    detector = make_detector(db_session)
    add_level_rows(db_session, region, detector, sgt(date(2026, 12, 8), 16), ["SEVERE"] * 40)
    add_level_rows(db_session, region, detector, sgt(TODAY, 9, 30), ["SEVERE"])
    db_session.commit()

    # Rule (contract 3.5): without a serving forecaster the existing code gives no level.
    level = get_ok(client)["level_fallback"]

    assert level["level_rule"] == NO_SERVING_RULE
    assert level["latest_bucket_at"] == "2026-12-09T01:30:00Z"  # 09:30 Singapore time
    groups = [level["today"], level["week"], *level["daily"], *level["day_parts"]]
    assert all(group["high_or_severe_share"] is None for group in groups)
    assert all(group["level_buckets"] == 0 for group in groups)
    assert all(
        (item["high_or_severe_share"], item["level_buckets"]) == (None, 0)
        for item in level["checkpoint_comparison"]
    )
    assert level["busiest_period"] == {
        "band_code": None,
        "high_or_severe_share": None,
        "unavailable_reason": "no_level_rule",
    }


@pytest.mark.db
def test_a_request_frees_its_slot_and_reads_without_writing(
    journey_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """BA-09, 3.5: more requests than there are slots, one after the other, all answer 200
    (each frees its slot), and the request stores nothing (the endpoint is read-only)."""
    add_wait(db_session, "WOODLANDS", sgt(TODAY, 8), 12.0)
    db_session.commit()

    # Rule (contract 3.5): one slot per request, given back; no write.
    for _ in range(analytics_service.MAX_CONCURRENT_ANALYTICS + 2):
        assert get_ok(client)["today"]["observation_count"] == 1

    assert db_session.scalar(select(func.count()).select_from(WaitObservation)) == 1
    assert db_session.scalar(select(func.count()).select_from(TrafficRecord)) == 0
