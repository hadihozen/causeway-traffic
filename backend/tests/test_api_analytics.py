"""Tests of the seven analytics endpoints through the HTTP API (Phase 8 contract 9.6, P8A-10 to 13).

GET /api/v1/analytics/daily, /weekly, /monthly, /peak-hours,
/checkpoint-comparison, /weather-impact, /holiday-impact

What is checked here: the shape of the answer field by field (4.6.3), the
empty-data answers (AN-19, roadmap "empty-data cases"), that no token is
needed (API8-3), the 404 and 422 answers in the one error shape (AN-1, AN-2,
API8-6), the groups and dates of each kind (AN-13), that a figure through the
API is the service's figure and is counted from the rows (AN-6, AN-7), the
paired-checkpoint label (AN-3), that without a serving forecaster no level is
given (AN-9), and the demonstration marking (AN-11).

Every region, frame, detector version and traffic row below is a MADE-UP test
input, written with tests.factories inside the rolled-back test transaction.
Nothing here is a project result. The request clock is fixed at P8_NOW
(Friday 20 November 2026, 12:07:30 Singapore time) through the get_now
override; no test sleeps.

The file has two parts. Part 1 needs no database: the date checks that run
before any query and the values FastAPI refuses. Part 2 uses the test database
(mark "db").
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.database.session import get_db
from app.main import create_app
from app.models import CameraRegion, ModelVersion, TrafficImage, TrafficRecord
from app.repositories import traffic_records as traffic_records_repo
from app.schemas.analytics import AnalyticsQuery
from app.services import analytics as analytics_service
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import use_api_settings
from tests.ground_truth_fixtures import make_demo_api_settings

# ---------------------------------------------------------------------
# Constants typed from the contract (sections 4.6.1, 4.6.3, 7, 9.2)
# ---------------------------------------------------------------------
P8_NOW: Final[datetime] = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)  # Fri 12:07:30 SGT
TODAY: Final[date] = date(2026, 11, 20)  # the Singapore date of P8_NOW
SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")

P7_ENV_NAMES: Final[tuple[str, ...]] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
)
EXTRA_ENV_NAMES: Final[tuple[str, ...]] = ("TRAFFIC_CURRENT_MAX_AGE_SECONDS", "DEMO_MODE")

# The seven routes: path -> kind (API8-2, AnalyticsKind).
ROUTES: Final[dict[str, str]] = {
    "/analytics/daily": "daily",
    "/analytics/weekly": "weekly",
    "/analytics/monthly": "monthly",
    "/analytics/peak-hours": "peak_hours",
    "/analytics/checkpoint-comparison": "checkpoint_comparison",
    "/analytics/weather-impact": "weather_impact",
    "/analytics/holiday-impact": "holiday_impact",
}
ROUTES_WITH_CHECKPOINT: Final[list[str]] = [
    path for path in ROUTES if path != "/analytics/checkpoint-comparison"
]
# 4.6.3 ANALYTICS_DEFAULT_DAYS (P): the default number of days of each kind.
DEFAULT_DAYS: Final[dict[str, int]] = {
    "daily": 7,
    "weekly": 28,
    "monthly": 93,
    "peak_hours": 28,
    "checkpoint_comparison": 28,
    "weather_impact": 28,
    "holiday_impact": 93,
}
# AN-14, typed from the contract.
GROUPING_NOTES: Final[dict[str, str]] = {
    "daily": "One figure per Singapore calendar date.",
    "weekly": (
        "One figure per ISO week, Monday to Sunday in Singapore time, cut to the asked dates."
    ),
    "monthly": "One figure per calendar month in Singapore time, cut to the asked dates.",
    "peak_hours": (
        "One figure per Singapore hour of the day over the asked dates; the peak hours are the "
        "six with the highest mean congestion score (or, without a serving forecaster, the "
        "highest mean vehicle count), among hours with enough data."
    ),
    "checkpoint_comparison": (
        "One figure per checkpoint with cameras and direction over the asked dates; the "
        "Malaysian checkpoint of each crossing has no cameras. mean_vehicle_count adds up the "
        "vehicles of all the pair's confirmed regions (regions_confirmed), so it is not "
        "comparable between pairs with a different regions_confirmed; compare the level shares "
        "instead."
    ),
    "weather_impact": (
        "A 5-minute period is 'rain' when the latest weather row of its area whose slot ended "
        "at most 3600 seconds before the period start has rainfall above 0 mm, 'dry' at 0 mm, "
        "and 'no_weather' when there is no such row or no rainfall value. Weather values are "
        "grid-model values, not measurements."
    ),
    "holiday_impact": (
        "Each Singapore date is a public holiday (Singapore, or Malaysia as Johor observes it), "
        "a school holiday (Singapore or Johor), a weekend day or a working day, in that order; "
        "a date whose holiday or school calendar is not loaded is 'calendar_not_loaded'."
    ),
}
SCORE_NOTE: Final[str] = (
    "The congestion score is a proxy from 0 to 100 built from camera counts; it is never a "
    "waiting time."
)
WAIT_NOTE: Final[str] = (
    "Analytics show congestion from camera counts only; no waiting time is shown (not enough "
    "measured data yet)."
)
NOTE_NO_SERVING: Final[str] = (
    "No serving forecaster: no congestion level or score is given; the figures are counts only."
)
DEMO_NOTICE: Final[str] = "Demonstration data - not real traffic"
NO_SERVING_RULE: Final[dict[str, Any]] = {
    "rule": "no_serving_forecaster",
    "serving_model_version": None,
    "training_data_source": None,
    "note": NOTE_NO_SERVING,
}
RESPONSE_KEYS: Final[list[str]] = [
    "kind",
    "retrieved_at",
    "timezone",
    "start_date",
    "end_date",
    "bucket_seconds",
    "min_buckets_per_figure",
    "data_source",
    "notice",
    "level_rule",
    "score_note",
    "wait_note",
    "grouping_note",
    "pairs",
]
PAIR_KEYS: Final[list[str]] = [
    "checkpoint_code",
    "checkpoint_name",
    "direction",
    "is_paired_estimate",
    "source_checkpoint",
    "paired_checkpoint",
    "regions_confirmed",
    "status",
    "weather_area",
    "peak_hours",
    "peak_measure",
    "figures",
]
FIGURE_KEYS: Final[list[str]] = [
    "key",
    "first_date",
    "last_date",
    "record_rows",
    "buckets",
    "complete_buckets",
    "distinct_dates",
    "enough_data",
    "mean_vehicle_count",
    "level_buckets",
    "level_counts",
    "level_shares",
    "mean_congestion_score",
    "level_unavailable",
]
HOLIDAY_GROUPS: Final[list[str]] = [
    "public_holiday",
    "school_holiday",
    "weekend",
    "working_day",
    "calendar_not_loaded",
]
WEATHER_GROUPS: Final[list[str]] = ["rain", "dry", "no_weather"]
# The camera checkpoints and their other end, in locations.id order (seed.sql), SG_TO_MY first.
EMPTY_PAIRS: Final[list[tuple[str, str, str]]] = [
    ("WOODLANDS", "SG_TO_MY", "JB_CIQ"),
    ("WOODLANDS", "MY_TO_SG", "JB_CIQ"),
    ("TUAS", "SG_TO_MY", "SECOND_LINK"),
    ("TUAS", "MY_TO_SG", "SECOND_LINK"),
]
NAMES: Final[dict[str, str]] = {
    "WOODLANDS": "Woodlands Checkpoint",
    "TUAS": "Tuas Checkpoint",
    "JB_CIQ": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
    "SECOND_LINK": "Kompleks Sultan Abu Bakar (Second Link CIQ)",
}
# Made-up test input: region geometry (the API never reads it).
MADEUP_POLYGON: Final[list[list[float]]] = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
MADEUP_LANE_AXIS: Final[list[list[float]]] = [[0.5, 0.2], [0.5, 0.8]]


def remove_setting_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the setting names of TST8-2 out of the environment (upper and lower case)."""
    for name in (*P7_ENV_NAMES, *EXTRA_ENV_NAMES):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def analytics_settings() -> Settings:
    """Test settings without the .env file (TST8-1, TST8-2)."""
    return Settings(
        _env_file=None,
        app_env="test",
        predictions_max_age_seconds=900,
        traffic_current_max_age_seconds=900,
    )


def default_start(kind: str, end: date = TODAY) -> date:
    """AN-2: the default start, ANALYTICS_DEFAULT_DAYS[kind] days ending at end."""
    return end - timedelta(days=DEFAULT_DAYS[kind] - 1)


def zero_figure(key: str, first: date, last: date) -> dict[str, Any]:
    """A figure of a group without any row and without a serving forecaster (AN-5, AN-9)."""
    return {
        "key": key,
        "first_date": first.isoformat(),
        "last_date": last.isoformat(),
        "record_rows": 0,
        "buckets": 0,
        "complete_buckets": 0,
        "distinct_dates": 0,
        "enough_data": False,
        "mean_vehicle_count": None,
        "level_buckets": 0,
        "level_counts": None,
        "level_shares": None,
        "mean_congestion_score": None,
        "level_unavailable": {},
    }


def expected_groups(kind: str, start: date, end: date) -> list[tuple[str, date, date]]:
    """AN-13, worked out from the contract's table: (key, first_date, last_date) per group."""
    if kind in ("daily", "weekly", "monthly"):
        spans: dict[str, list[date]] = {}
        day = start
        while day <= end:
            if kind == "daily":
                key = day.isoformat()
            elif kind == "weekly":
                iso = day.isocalendar()
                key = f"{iso.year}-W{iso.week:02d}"
            else:
                key = f"{day.year:04d}-{day.month:02d}"
            spans.setdefault(key, [day, day])[1] = day
            day += timedelta(days=1)
        return [(key, first, last) for key, (first, last) in spans.items()]
    keys = {
        "peak_hours": [f"{hour:02d}" for hour in range(24)],
        "checkpoint_comparison": ["all"],
        "weather_impact": WEATHER_GROUPS,
        "holiday_impact": HOLIDAY_GROUPS,
    }[kind]
    return [(key, start, end) for key in keys]


# =====================================================================
# Part 1: without a database
# =====================================================================
class NoDatabase:
    """Stands for the request's session in a test that must not reach the database."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("the request used the database")


@pytest.fixture
def offline_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A client whose requests must not touch a database; the request time is P8_NOW."""
    remove_setting_variables(monkeypatch)
    application = create_app(analytics_settings())

    def override_get_db() -> Iterator[NoDatabase]:
        yield NoDatabase()

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[deps.get_now] = lambda: P8_NOW
    yield TestClient(application)
    application.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("query", "name", "message"),
    [
        ("end_date=2100-01-01", "end_date", "end_date must be between 2020 and 2099"),
        (
            "start_date=2019-12-31&end_date=2020-01-05",
            "start_date",
            "start_date must be between 2020 and 2099",
        ),
        # Both years wrong: end_date is checked first (AN-2 step 1).
        (
            "start_date=2019-12-31&end_date=2100-01-01",
            "end_date",
            "end_date must be between 2020 and 2099",
        ),
        # A tiny date: refused by its year, never an overflow in date arithmetic.
        ("end_date=0001-01-03", "end_date", "end_date must be between 2020 and 2099"),
        (
            "start_date=2026-11-10&end_date=2026-11-01",
            "start_date",
            "start_date must not be after end_date",
        ),
        # end_date defaults to today (2026-11-20), so a later start is after it.
        ("start_date=2026-11-21", "start_date", "start_date must not be after end_date"),
        (
            "start_date=2026-09-01&end_date=2026-12-03",
            "start_date",
            "the range may span at most 93 days",
        ),
        # start given, end defaults to today: 2026-08-19 to 2026-11-20 is 94 days.
        ("start_date=2026-08-19", "start_date", "the range may span at most 93 days"),
    ],
)
def test_p8a11_wrong_dates_are_a_422_before_any_query(
    offline_client: TestClient, query: str, name: str, message: str
) -> None:
    """P8A-11 (AN-2, API8-6): a year outside 2020..2099 (end_date first), a start after the
    end and a range of more than 93 days (both ends counted) are a 422 validation_error with
    the contract's message on that query date, answered before any database read."""

    # Rule (contract AN-2): the checks and their order.
    response = offline_client.get(api_url(f"/analytics/daily?{query}"))

    assert_error(response, 422, "validation_error")
    assert response.json()["error"]["details"] == [
        {"loc": ["query", name], "msg": message, "type": "value_error"}
    ]


@pytest.mark.parametrize("path", sorted(ROUTES))
def test_p8a11_every_route_refuses_a_94_day_range(offline_client: TestClient, path: str) -> None:
    """P8A-11 (AN-2): 2026-09-01 to 2026-12-03 is 94 days and refused on each of the seven
    routes."""

    # Rule (contract AN-2): at most 93 days.
    response = offline_client.get(api_url(f"{path}?start_date=2026-09-01&end_date=2026-12-03"))

    assert_error(response, 422, "validation_error")
    assert response.json()["error"]["details"] == [
        {
            "loc": ["query", "start_date"],
            "msg": "the range may span at most 93 days",
            "type": "value_error",
        }
    ]


@pytest.mark.parametrize(
    ("query", "loc"),
    [
        ("start_date=2026-02-30", ["query", "start_date"]),
        ("end_date=20-11-2026", ["query", "end_date"]),
        ("direction=EAST_TO_WEST", ["query", "direction"]),
        ("checkpoint=woodlands", ["query", "checkpoint"]),
        ("checkpoint=MADEUP_P8_TOO_LONG_CODE_X", ["query", "checkpoint"]),
    ],
)
def test_p8a11_values_the_query_types_refuse_are_a_422(
    offline_client: TestClient, query: str, loc: list[str]
) -> None:
    """P8A-11 (AN-1, API8-6): a date that does not exist or is not YYYY-MM-DD, an unknown
    direction and a code that is not a checkpoint code are a 422 on that parameter."""

    # Rule (contract AN-1): the query parameter types.
    response = offline_client.get(api_url(f"/analytics/daily?{query}"))

    assert_error(response, 422, "validation_error")
    assert [item["loc"] for item in response.json()["error"]["details"]] == [loc]


# =====================================================================
# Part 2: with the test database
# =====================================================================
@pytest.fixture
def analytics_api(
    api_app: FastAPI, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> FastAPI:
    """The API reads test settings and the clock P8_NOW.

    traffic_records and camera_regions are emptied inside the test's own
    transaction (both are empty after the rebuild anyway), so the expected
    answers do not depend on a row another test may have left. The delete is
    undone with everything else when the test ends.
    """
    remove_setting_variables(monkeypatch)
    use_api_settings(api_app, analytics_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW
    db_session.execute(delete(TrafficRecord))
    db_session.execute(delete(CameraRegion))
    db_session.commit()
    return api_app


def get_ok(client: TestClient, path: str, query: str = "") -> dict[str, Any]:
    """GET an analytics route without a token; the answer must be 200."""
    url = api_url(path) + (f"?{query}" if query else "")
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


def madeup_region(
    session: Session, camera: str, *, direction: str = "SG_TO_MY", confirmed: bool = True
) -> CameraRegion:
    """A MADE-UP active region on this seeded camera, for the camera's own checkpoint."""
    camera_row = factories.get_camera(session, camera)
    return factories.make_camera_region(
        session,
        camera_id=camera_row.id,
        location_id=camera_row.location_id,
        direction=direction,
        is_confirmed=confirmed,
        is_active=True,
        name=f"madeup_p8_region_{factories.next_number()}",
        polygon=MADEUP_POLYGON,
        lane_axis=MADEUP_LANE_AXIS,
    )


def madeup_detector(session: Session) -> ModelVersion:
    """A MADE-UP detector version without a scoring block."""
    return factories.make_model_version(
        session,
        model_type="detector",
        version=f"madeup-p8-detector-{factories.next_number()}",
        hyperparameters={"detection": {"model": "madeup-p8-detector", "imgsz": 1280}},
    )


def frame(session: Session, camera_db_id: int, captured_at: datetime) -> TrafficImage:
    """The MADE-UP 1920x1080 frame of this camera at this time; inserted on first use."""
    statement = select(TrafficImage).where(
        TrafficImage.camera_id == camera_db_id, TrafficImage.captured_at == captured_at
    )
    found = session.execute(statement).scalar_one_or_none()
    if found is not None:
        return found
    return factories.make_traffic_image(
        session, camera_id=camera_db_id, captured_at=captured_at, status="processed"
    )


def madeup_row(
    session: Session,
    region: CameraRegion,
    detector: ModelVersion,
    observed_at: datetime,
    *,
    total: int,
) -> TrafficRecord:
    """A MADE-UP REAL row: `total` cars and nothing else."""
    return traffic_records_repo.add_traffic_record(
        session,
        region=region,
        data_source="real",
        image=frame(session, region.camera_id, observed_at),
        detector_model_version_id=detector.id,
        car_count=total,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        vehicle_density=0.25,
        median_spacing=0.5,
        is_saturated=False,
    )


def singapore_midnight(day: date) -> datetime:
    """00:00 Singapore time of this date, in UTC."""
    return datetime.combine(day, time(0), tzinfo=SINGAPORE).astimezone(UTC)


# ---------------------------------------------------------------------
# P8A-10: the seven routes on an empty database
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("path", list(ROUTES))
def test_p8a10_every_route_answers_200_on_an_empty_database(
    analytics_api: FastAPI, client: TestClient, path: str
) -> None:
    """P8A-10 (AN-19, AN-9, AN-11, AN-12, roadmap "empty-data cases"): with no region and no
    row each route answers 200 with every AnalyticsResponse key, the default range ending
    today, no level ("no_serving_forecaster"), the three notes, and every camera checkpoint
    and direction as "no_confirmed_region" with no figure."""
    kind = ROUTES[path]

    # Rule (contract AN-19): an empty database gives 200 and no invented figure.
    body = get_ok(client, path)

    assert list(body) == RESPONSE_KEYS
    assert body["kind"] == kind
    assert datetime.fromisoformat(body["retrieved_at"]) == P8_NOW
    assert body["timezone"] == "Asia/Singapore"
    assert body["start_date"] == default_start(kind).isoformat()
    assert body["end_date"] == TODAY.isoformat()
    assert (body["bucket_seconds"], body["min_buckets_per_figure"]) == (300, 30)
    assert (body["data_source"], body["notice"]) == ("real", None)
    assert body["level_rule"] == NO_SERVING_RULE
    assert body["score_note"] == SCORE_NOTE
    assert body["wait_note"] == WAIT_NOTE
    assert body["grouping_note"] == GROUPING_NOTES[kind]
    expected_pairs = [
        {
            "checkpoint_code": code,
            "checkpoint_name": NAMES[code],
            "direction": direction,
            "is_paired_estimate": False,
            "source_checkpoint": None,
            "paired_checkpoint": other_end,
            "regions_confirmed": 0,
            "status": "no_confirmed_region",
            "weather_area": "SG" if kind == "weather_impact" else None,
            "peak_hours": [] if kind == "peak_hours" else None,
            "peak_measure": "mean_vehicle_count" if kind == "peak_hours" else None,
            "figures": [],
        }
        for code, direction, other_end in EMPTY_PAIRS
    ]
    assert body["pairs"] == expected_pairs
    assert all(list(pair) == PAIR_KEYS for pair in body["pairs"])


@pytest.mark.db
@pytest.mark.parametrize("path", list(ROUTES))
def test_p8a10_a_confirmed_region_without_rows_lists_every_group_with_zeros(
    analytics_api: FastAPI, client: TestClient, db_session: Session, path: str
) -> None:
    """P8A-10 (AN-4, AN-5, AN-13, AN-19): one MADE-UP confirmed region at WOODLANDS SG_TO_MY
    and no row -> that pair is "no_data" with regions_confirmed 1 and EVERY group of the kind
    (keys and dates of AN-13) with zero counts and no value; an unconfirmed region is not
    counted; the other pairs stay "no_confirmed_region"."""
    madeup_region(db_session, "2701")
    madeup_region(db_session, "2702", confirmed=False)
    db_session.commit()
    kind = ROUTES[path]
    start = default_start(kind)

    # Rule (contract AN-5): with status no_data every group is listed, also with zero rows.
    body = get_ok(client, path)

    pairs = {(pair["checkpoint_code"], pair["direction"]): pair for pair in body["pairs"]}
    woodlands = pairs[("WOODLANDS", "SG_TO_MY")]
    assert (woodlands["status"], woodlands["regions_confirmed"]) == ("no_data", 1)
    assert woodlands["figures"] == [
        zero_figure(key, first, last) for key, first, last in expected_groups(kind, start, TODAY)
    ]
    assert all(list(figure) == FIGURE_KEYS for figure in woodlands["figures"])
    for key in (("WOODLANDS", "MY_TO_SG"), ("TUAS", "SG_TO_MY"), ("TUAS", "MY_TO_SG")):
        assert (pairs[key]["status"], pairs[key]["figures"]) == ("no_confirmed_region", [])
    if kind == "peak_hours":
        # No hour has a value, so no peak hour is named (AN-17).
        assert (woodlands["peak_hours"], woodlands["peak_measure"]) == ([], "mean_vehicle_count")


# ---------------------------------------------------------------------
# P8A-11: no token, 404, the range limits through the database
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("path", list(ROUTES))
def test_p8a11_no_token_is_needed_and_a_bad_token_changes_nothing(
    analytics_api: FastAPI, client: TestClient, path: str
) -> None:
    """P8A-11 (API8-3): the routes answer 200 without a token, and a MADE-UP malformed
    bearer header is not even read (the same 200 answer)."""

    # Rule (contract API8-3): no access token on the analytics routes.
    without = client.get(api_url(path))
    with_bad = client.get(api_url(path), headers={"Authorization": "Bearer madeup-p8-not-a-token"})

    assert without.status_code == 200, without.text
    assert with_bad.status_code == 200, with_bad.text
    assert with_bad.json() == without.json()


@pytest.mark.db
@pytest.mark.parametrize("path", ROUTES_WITH_CHECKPOINT)
def test_p8a11_an_unknown_checkpoint_is_a_404(
    analytics_api: FastAPI, client: TestClient, path: str
) -> None:
    """P8A-11 (AN-1, API8-6): a well-formed but unknown (MADE-UP) checkpoint code is a 404
    not_found in the one error shape."""

    # Rule (contract AN-1): an unknown checkpoint -> 404 not_found.
    response = client.get(api_url(f"{path}?checkpoint=MADEUP_P8_GATE"))

    assert_error(response, 404, "not_found")


@pytest.mark.db
def test_p8a11_a_93_day_range_is_accepted(analytics_api: FastAPI, client: TestClient) -> None:
    """P8A-11 (AN-2): 2026-09-01 to 2026-12-02 is 93 days (both ends counted) and answered
    with exactly these dates; the monthly groups are cut to them."""

    # Rule (contract AN-2): at most 93 days, both ends included.
    body = get_ok(client, "/analytics/monthly", "start_date=2026-09-01&end_date=2026-12-02")

    assert (body["start_date"], body["end_date"]) == ("2026-09-01", "2026-12-02")


@pytest.mark.db
def test_p8a11_an_early_end_date_gets_the_clamped_default_start(
    analytics_api: FastAPI, client: TestClient
) -> None:
    """P8A-11 (AN-2 step 2, C8-28): end_date=2020-03-01 on /holiday-impact (93 days by
    default) starts on 2020-01-01, not in 2019, and answers 200."""

    # Rule (contract AN-2): a computed start is clamped up to 1 January 2020.
    body = get_ok(client, "/analytics/holiday-impact", "end_date=2020-03-01")

    assert (body["start_date"], body["end_date"]) == ("2020-01-01", "2020-03-01")


@pytest.mark.db
def test_p8a11_checkpoint_is_not_a_parameter_of_the_checkpoint_comparison(
    analytics_api: FastAPI, client: TestClient
) -> None:
    """P8A-11 (API8-2, AN-13): /checkpoint-comparison has no checkpoint parameter: a
    checkpoint in the query is ignored and the answer still compares every camera checkpoint
    and direction; direction does filter it."""

    # Rule (contract API8-2): no checkpoint parameter on this route.
    ignored = get_ok(client, "/analytics/checkpoint-comparison", "checkpoint=JB_CIQ")
    plain = get_ok(client, "/analytics/checkpoint-comparison")
    one_way = get_ok(client, "/analytics/checkpoint-comparison", "direction=MY_TO_SG")

    assert ignored == plain
    assert [(pair["checkpoint_code"], pair["direction"]) for pair in ignored["pairs"]] == [
        (code, direction) for code, direction, _ in EMPTY_PAIRS
    ]
    assert [(pair["checkpoint_code"], pair["direction"]) for pair in one_way["pairs"]] == [
        ("WOODLANDS", "MY_TO_SG"),
        ("TUAS", "MY_TO_SG"),
    ]


# ---------------------------------------------------------------------
# P8A-12: one figure through the API equals the service figure
# ---------------------------------------------------------------------
# MADE-UP: the car count of the kept row of bucket i (31 buckets on 2026-11-19).
BUCKET_COUNT: Final[int] = 31
FIGURE_DAY: Final[date] = date(2026, 11, 19)


def madeup_totals() -> list[int]:
    """MADE-UP vehicle totals of the 31 kept rows: 1, 2, 3, 4, 5, 1, 2, ..."""
    return [index % 5 + 1 for index in range(BUCKET_COUNT)]


def insert_figure_rows(session: Session) -> None:
    """31 MADE-UP buckets of one confirmed WOODLANDS SG_TO_MY region on 2026-11-19 (Singapore)
    from 08:00, one kept row each at +120 s, plus one EARLIER row (total 40) in the first
    bucket that is counted as a raw row but not kept; an unconfirmed region's rows are
    left out."""
    confirmed = madeup_region(session, "2701")
    unconfirmed = madeup_region(session, "2702", confirmed=False)
    detector = madeup_detector(session)
    first_bucket = singapore_midnight(FIGURE_DAY) + timedelta(hours=8)
    for index, total in enumerate(madeup_totals()):
        bucket = first_bucket + timedelta(minutes=5 * index)
        madeup_row(session, confirmed, detector, bucket + timedelta(seconds=120), total=total)
        madeup_row(session, unconfirmed, detector, bucket + timedelta(seconds=60), total=7)
    madeup_row(session, confirmed, detector, first_bucket + timedelta(seconds=30), total=40)


@pytest.mark.db
def test_p8a12_a_daily_figure_through_the_api_equals_the_service_and_the_rows(
    analytics_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-12 (AN-6, AN-7, AN-12): the /daily answer for 2026-11-19 equals the answer of
    analytics_service.daily with the same query, and its figure is the one counted from the
    MADE-UP rows: 32 raw rows, 31 buckets, 31 complete buckets on 1 date, enough data, the
    mean of the kept totals, and no level."""
    insert_figure_rows(db_session)
    db_session.commit()
    query = "checkpoint=WOODLANDS&direction=SG_TO_MY&start_date=2026-11-19&end_date=2026-11-19"

    # Rule (contract AN-6, AN-7): counts from the rows; the API passes the service answer on.
    body = get_ok(client, "/analytics/daily", query)

    expected = analytics_service.daily(
        db_session,
        query=AnalyticsQuery(
            checkpoint_code="WOODLANDS",
            direction="SG_TO_MY",
            start_date=FIGURE_DAY,
            end_date=FIGURE_DAY,
        ),
        now=P8_NOW,
        data_source="real",
        database_mode="test",
    )
    assert body == expected.model_dump(mode="json")
    (pair,) = body["pairs"]
    assert (pair["checkpoint_code"], pair["direction"], pair["status"]) == (
        "WOODLANDS",
        "SG_TO_MY",
        "ok",
    )
    assert pair["regions_confirmed"] == 1
    (figure,) = pair["figures"]
    totals = madeup_totals()
    assert figure == {
        **zero_figure("2026-11-19", FIGURE_DAY, FIGURE_DAY),
        "record_rows": BUCKET_COUNT + 1,
        "buckets": BUCKET_COUNT,
        "complete_buckets": BUCKET_COUNT,
        "distinct_dates": 1,
        "enough_data": True,
        "mean_vehicle_count": pytest.approx(sum(totals) / len(totals), abs=1e-12),
    }
    assert body["level_rule"] == NO_SERVING_RULE


@pytest.mark.db
def test_p8a12_a_malaysian_checkpoint_shows_the_paired_camera_figures_labelled(
    analytics_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-12 (AN-3): checkpoint=JB_CIQ gives the WOODLANDS figures, labelled as a paired
    estimate with source_checkpoint WOODLANDS; the asked code and name are JB_CIQ's."""
    insert_figure_rows(db_session)
    db_session.commit()
    dates = "direction=SG_TO_MY&start_date=2026-11-19&end_date=2026-11-19"

    # Rule (contract AN-3): the paired checkpoint supplies the figures, labelled.
    paired = get_ok(client, "/analytics/daily", f"checkpoint=JB_CIQ&{dates}")
    camera = get_ok(client, "/analytics/daily", f"checkpoint=WOODLANDS&{dates}")

    (paired_pair,) = paired["pairs"]
    (camera_pair,) = camera["pairs"]
    assert paired_pair["checkpoint_code"] == "JB_CIQ"
    assert paired_pair["checkpoint_name"] == NAMES["JB_CIQ"]
    assert paired_pair["is_paired_estimate"] is True
    assert paired_pair["source_checkpoint"] == "WOODLANDS"
    assert paired_pair["paired_checkpoint"] == "WOODLANDS"
    assert camera_pair["is_paired_estimate"] is False
    assert camera_pair["source_checkpoint"] is None
    assert camera_pair["paired_checkpoint"] == "JB_CIQ"
    assert paired_pair["figures"] == camera_pair["figures"]
    assert paired_pair["figures"][0]["complete_buckets"] == BUCKET_COUNT


@pytest.mark.db
def test_p8a12_peak_hours_rank_by_vehicle_count_without_a_serving_forecaster(
    analytics_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-12 (AN-7, AN-17, AN-9): the 31 MADE-UP buckets fall into the Singapore hours 08
    (12 buckets), 09 (12) and 10 (7). Each hour has fewer than 30 complete buckets, so no hour
    has a mean vehicle count, no peak hour is named, and the measure is the vehicle count
    (no serving forecaster)."""
    insert_figure_rows(db_session)
    db_session.commit()

    # Rule (contract AN-17): peak hours only among hours with a value.
    body = get_ok(
        client,
        "/analytics/peak-hours",
        "checkpoint=WOODLANDS&direction=SG_TO_MY&start_date=2026-11-19&end_date=2026-11-19",
    )

    (pair,) = body["pairs"]
    by_hour = {figure["key"]: figure for figure in pair["figures"]}
    assert [by_hour[hour]["complete_buckets"] for hour in ("08", "09", "10")] == [12, 12, 7]
    assert all(figure["mean_vehicle_count"] is None for figure in pair["figures"])
    assert (pair["peak_hours"], pair["peak_measure"]) == ([], "mean_vehicle_count")


# ---------------------------------------------------------------------
# P8A-13: demonstration settings
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_p8a13_demonstration_settings_count_only_synthetic_rows_and_mark_the_answer(
    analytics_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-13 (AN-5, AN-11, TST8-3): two MADE-UP real rows (two buckets) and one SYNTHETIC
    row (a third bucket) of the same region on 2026-11-19; with demonstration settings only
    the synthetic row is counted and the answer says data_source "synthetic" with the
    demonstration notice; with test settings only the two real rows are counted and there is
    no notice."""
    # Rule (contract TST8-3): a synthetic row lives only in this rolled-back transaction.
    region = madeup_region(db_session, "2701")
    detector = madeup_detector(db_session)
    noon = singapore_midnight(FIGURE_DAY) + timedelta(hours=12)
    madeup_row(db_session, region, detector, noon + timedelta(seconds=30), total=3)
    madeup_row(db_session, region, detector, noon + timedelta(minutes=5, seconds=30), total=4)
    factories.make_traffic_record(
        db_session,
        camera_region_id=region.id,
        data_source="synthetic",
        observed_at=noon + timedelta(minutes=10),
    )
    db_session.commit()
    query = "checkpoint=WOODLANDS&direction=SG_TO_MY&start_date=2026-11-19&end_date=2026-11-19"
    real_body = get_ok(client, "/analytics/daily", query)
    use_api_settings(analytics_api, make_demo_api_settings())

    # Rule (contract AN-11): demonstration answers are marked synthetic.
    demo_body = get_ok(client, "/analytics/daily", query)

    assert (demo_body["data_source"], demo_body["notice"]) == ("synthetic", DEMO_NOTICE)
    assert (real_body["data_source"], real_body["notice"]) == ("real", None)
    assert demo_body["level_rule"] == NO_SERVING_RULE
    (demo_figure,) = demo_body["pairs"][0]["figures"]
    (real_figure,) = real_body["pairs"][0]["figures"]
    assert (demo_figure["record_rows"], demo_figure["buckets"]) == (1, 1)
    assert (real_figure["record_rows"], real_figure["buckets"]) == (2, 2)
    assert demo_figure["complete_buckets"] == 1 and real_figure["complete_buckets"] == 2
