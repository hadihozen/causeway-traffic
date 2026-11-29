"""Database tests of the Phase 8 review fixes (contract section 14.3).

- TR8-1 / TR8-8: a /traffic request reads the serving row ONCE, and without a
  serving row it runs no read-time level query at all.
- Planner wiring: POST /planner/recommend uses PREDICTIONS_MAX_AGE_SECONDS
  (not the /traffic limit) and the demonstration settings (PL-16).
- R8-6: at most MAX_PLANS_PER_DAY stored plans per account and Singapore day.

Every row below is a MADE-UP test input (version names "madeup-p8-...",
regions "madeup_p8_..."), written inside the rolled-back test transaction.
The request clock is fixed at P8_NOW through the get_now override; accounts
and tokens come only from make_access_user (TST8-6); no test sleeps. Every
test here needs the test database (mark "db").
"""

import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.models import CameraRegion, TrafficRecord, TravelPlan
from app.repositories import forecasters as forecasters_repo
from app.repositories import level_reads as level_reads_repo
from app.schemas.levels import DEMO_NOTICE
from app.services import planner as planner_service
from tests.api_fixtures import ApiUser, api_url, assert_error
from tests.collection_fixtures import use_api_settings
from tests.cv_fixtures import CV_ENV_NAMES
from tests.planner_fixtures import (
    P8_GENERATED_AT,
    P8_LATER,
    P8_NOW,
    add_forecast_cycle,
    add_level_region,
    add_level_row,
    add_pattern_cell,
    load_calendar_year,
    make_demo_api_settings,
    make_detector,
    make_forecaster,
    make_pattern_version,
)

pytestmark = pytest.mark.db

RECOMMEND_URL: Final[str] = api_url("/planner/recommend")
# The setting names a window could set (Phase 7 contract 15.2, TST8-2).
ENV_NAMES: Final[tuple[str, ...]] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
    "TRAFFIC_CURRENT_MAX_AGE_SECONDS",
    "DEMO_MODE",
)
DEMO_SENTENCE: Final[str] = "Demonstration data - not real traffic."  # PR-19 sentence 12


def remove_setting_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the setting names of TST8-2 out of the environment (upper and lower case)."""
    for name in (*ENV_NAMES, *CV_ENV_NAMES):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def limits_settings(*, predictions: int, traffic: int) -> Settings:
    """Test settings without the .env file and with these two limits in seconds."""
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        app_env="test",
        predictions_max_age_seconds=predictions,
        traffic_current_max_age_seconds=traffic,
    )


def plan_count(session: Session, user_id: uuid.UUID | None = None) -> int:
    """How many travel_plans rows exist (of one account when user_id is given)."""
    statement = select(func.count()).select_from(TravelPlan)
    if user_id is not None:
        statement = statement.where(TravelPlan.user_id == user_id)
    session.expire_all()
    return int(session.execute(statement).scalar_one())


def post_plan(client: TestClient, user: ApiUser, **fields: Any) -> Any:
    """POST /planner/recommend as this account (direction SG_TO_MY unless given)."""
    return client.post(
        RECOMMEND_URL, json={"direction": "SG_TO_MY", **fields}, headers=user.headers
    )


@pytest.fixture
def api_at_p8_now(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A test client whose clock is P8_NOW; each test sets its own settings."""
    remove_setting_variables(monkeypatch)
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW
    yield client


# ---------------------------------------------------------------------
# TR8-1 and TR8-8: reads of the read-time level in /traffic
# ---------------------------------------------------------------------
TRAFFIC_PATHS: Final[tuple[str, ...]] = (
    "/traffic/current",
    "/traffic/WOODLANDS",
    "/traffic/WOODLANDS/history?hours=1",
)


def count_level_reads(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Wrap the four level reads (patched where CV-8 says) so each call is counted."""
    calls = {"get_serving_version": 0, "region_keys": 0, "frame_sizes": 0, "detector_detection": 0}
    for module, name in (
        (forecasters_repo, "get_serving_version"),
        (level_reads_repo, "region_keys"),
        (level_reads_repo, "frame_sizes"),
        (level_reads_repo, "detector_detection"),
    ):
        original = getattr(module, name)

        def counted(*args: Any, _name: str = name, _original: Any = original, **kw: Any) -> Any:
            calls[_name] += 1
            return _original(*args, **kw)

        monkeypatch.setattr(module, name, counted)
    return calls


def madeup_fresh_rows(session: Session, *, serving: bool) -> None:
    """A MADE-UP WOODLANDS SG_TO_MY region with one fresh real row; a serving row if asked."""
    session.execute(delete(TrafficRecord))
    session.execute(delete(CameraRegion))
    region = add_level_region(
        session, camera_source_id="2701", name="madeup_p8_r1", direction="SG_TO_MY"
    )
    detector = make_detector(session)
    add_level_row(
        session,
        region=region,
        observed_at=P8_NOW - timedelta(minutes=2),
        detector_id=detector.id,
        total=4,
        density=0.25,
        spacing=None,
    )
    if serving:
        make_forecaster(
            session,
            references={"2701/madeup_p8_r1": (10.0, 1.0)},
            thresholds={("WOODLANDS", "SG_TO_MY"): (20.0, 40.0, 60.0)},
        )


@pytest.fixture
def traffic_client(
    api_at_p8_now: TestClient,
    api_app: FastAPI,
    make_collector_settings: Callable[..., Settings],
    tmp_path: Path,
) -> TestClient:
    """The /traffic endpoints with test settings (every folder in tmp_path), limits 900 s."""
    settings = make_collector_settings(
        label_pool_dir=str(tmp_path / "pool"),
        ultralytics_config_dir=str(tmp_path / "ultralytics"),
        traffic_current_max_age_seconds=900,
        predictions_max_age_seconds=900,
    )
    use_api_settings(api_app, settings)
    return api_at_p8_now


@pytest.mark.parametrize("path", TRAFFIC_PATHS)
def test_tr8_8_without_a_serving_row_no_level_query_runs(
    traffic_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    """TR8-8 / TR8-1: with no serving row each /traffic request reads the serving row once and
    runs none of the level reads (region keys, frame sizes, detector settings)."""
    madeup_fresh_rows(db_session, serving=False)
    db_session.commit()
    calls = count_level_reads(monkeypatch)

    # Rule (contract TR8-8): no new query without a serving row; TR8-1: one read per request.
    response = traffic_client.get(api_url(path))

    assert response.status_code == 200, response.text
    assert response.json()["level_rule"]["rule"] == "provisional_detector"
    assert calls == {
        "get_serving_version": 1,
        "region_keys": 0,
        "frame_sizes": 0,
        "detector_detection": 0,
    }


@pytest.mark.parametrize(
    ("path", "most_frame_reads"), list(zip(TRAFFIC_PATHS, (1, 1, 2), strict=True))
)
def test_tr8_1_with_a_serving_row_each_level_read_runs_once(
    traffic_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    most_frame_reads: int,
) -> None:
    """TR8-1: with a MADE-UP serving forecaster the serving row and the region keys are read
    once per request, and the frame sizes at most once per direction block (two blocks in a
    history answer without a direction)."""
    madeup_fresh_rows(db_session, serving=True)
    db_session.commit()
    calls = count_level_reads(monkeypatch)

    # Rule (contract TR8-1): one rule per request.
    response = traffic_client.get(api_url(path))

    assert response.status_code == 200, response.text
    assert response.json()["level_rule"]["rule"] == "serving_forecaster"
    assert calls["get_serving_version"] == 1
    assert calls["region_keys"] == 1
    assert 1 <= calls["frame_sizes"] <= most_frame_reads
    assert calls["detector_detection"] == 0


# ---------------------------------------------------------------------
# The planner route passes the right settings
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("predictions", "traffic", "expected_status"),
    [(600, 900, "no_estimate"), (900, 600, "ok")],
)
def test_the_planner_route_uses_the_predictions_staleness_limit(
    api_at_p8_now: TestClient,
    api_app: FastAPI,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    predictions: int,
    traffic: int,
    expected_status: str,
) -> None:
    """PL-4 / C8-6: a MADE-UP WOODLANDS cycle stored 700 s before the request is stale with
    PREDICTIONS_MAX_AGE_SECONDS 600 (TRAFFIC_CURRENT_MAX_AGE_SECONDS 900), and usable with
    600 / 900 the other way round: the route passes the predictions limit."""
    use_api_settings(api_app, limits_settings(predictions=predictions, traffic=traffic))
    user = make_access_user()
    version = make_forecaster(db_session, is_serving=False)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=version.id,
        levels={0: "LOW", 30: "LOW"},
        generated_at=P8_NOW - timedelta(seconds=700),
    )
    db_session.commit()

    # Rule (contract C8-6): staleness = PREDICTIONS_MAX_AGE_SECONDS.
    response = post_plan(api_at_p8_now, user)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == expected_status
    reasons = {item["location_code"]: item["reason"] for item in body["alternatives"]}
    expected_woodlands = "forecast_stale" if expected_status == "no_estimate" else None
    assert reasons == {"WOODLANDS": expected_woodlands, "TUAS": "no_forecast_yet"}
    assert plan_count(db_session, user.id) == (1 if expected_status == "ok" else 0)


def synthetic_pattern(session: Session) -> None:
    """A MADE-UP SYNTHETIC active historical_average version with the WOODLANDS SG_TO_MY
    WORKING_DAY hour-15 cell, and MADE-UP rows that load the 2026 calendars."""
    load_calendar_year(session, 2026)
    version = make_pattern_version(session, training_data_source="synthetic")
    add_pattern_cell(session, model_version_id=version.id)


@pytest.mark.usefixtures("no_synthetic_left")
def test_p8r_03_the_planner_route_answers_in_demonstration_mode_and_marks_it(
    api_at_p8_now: TestClient,
    api_app: FastAPI,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """PL-16 / PR-7 through the API: with demonstration settings a synthetic pattern version
    answers a departure 3 hours ahead (status ok, data_source synthetic, the notice, confidence
    UNAVAILABLE, the demonstration sentence); with test settings the same version is unusable
    (synthetic_version_outside_demo) and nothing is stored; and a departure now is answered from
    the SYNTHETIC stored forecasts of a MADE-UP synthetic cycle (the stamp is passed)."""
    # Rule (contract TST8-3): a synthetic row lives only in this rolled-back transaction.
    synthetic_pattern(db_session)
    synthetic_forecaster = make_forecaster(
        db_session, training_data_source="synthetic", is_serving=False
    )
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=synthetic_forecaster.id,
        levels={0: "LOW", 30: "LOW"},
        data_source="synthetic",
    )
    user = make_access_user()
    db_session.commit()
    fields = {"departure_time": P8_LATER.isoformat(), "checkpoint_codes": ["WOODLANDS"]}
    use_api_settings(api_app, limits_settings(predictions=900, traffic=900))
    test_mode = post_plan(api_at_p8_now, user, **fields)
    assert plan_count(db_session, user.id) == 0
    use_api_settings(api_app, make_demo_api_settings())

    # Rule (contract PL-16): demonstration answers are marked synthetic.
    demo_mode = post_plan(api_at_p8_now, user, **fields)

    assert test_mode.status_code == 200 and demo_mode.status_code == 200, demo_mode.text
    refused, answered = test_mode.json(), demo_mode.json()
    assert refused["status"] == "no_estimate"
    assert [item["reason"] for item in refused["alternatives"]] == [
        "synthetic_version_outside_demo"
    ]
    assert (refused["data_source"], refused["notice"]) == ("real", None)
    assert answered["status"] == "ok"
    assert (answered["data_source"], answered["notice"]) == ("synthetic", DEMO_NOTICE)
    assert answered["recommendation"]["confidence_level"] == "UNAVAILABLE"
    assert answered["recommendation"]["estimate_basis"] == "historical_pattern"
    assert answered["explanation"].endswith(DEMO_SENTENCE)
    assert plan_count(db_session, user.id) == 1
    # Within 120 minutes the demonstration API reads the SYNTHETIC stored forecasts.
    forecast = post_plan(api_at_p8_now, user, checkpoint_codes=["WOODLANDS"]).json()
    assert forecast["status"] == "ok"
    assert forecast["recommendation"]["estimate_basis"] == "forecast"
    assert (forecast["data_source"], forecast["notice"]) == ("synthetic", DEMO_NOTICE)
    assert plan_count(db_session, user.id) == 2


# ---------------------------------------------------------------------
# R8-6: the daily limit of stored plans
# ---------------------------------------------------------------------
def test_r8_6_the_plan_limit_is_200_per_day() -> None:
    """R8-6: the (P) limit is 200 stored plans per account and Singapore day."""
    # Rule (contract 14.3 R8-6): MAX_PLANS_PER_DAY = 200 (P).
    assert planner_service.MAX_PLANS_PER_DAY == 200


def test_r8_6_above_the_daily_limit_the_answer_is_429_and_nothing_is_stored(
    api_at_p8_now: TestClient,
    api_app: FastAPI,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R8-6: with the limit set to 2 for this test, a third plan of one account is a 429
    daily_limit_reached and is not stored; another account may still store a plan, and a
    "no estimate" answer (nothing stored) is never refused."""
    monkeypatch.setattr(planner_service, "MAX_PLANS_PER_DAY", 2)
    use_api_settings(api_app, limits_settings(predictions=900, traffic=900))
    user = make_access_user(guest=True)
    other = make_access_user(guest=True)
    version = make_forecaster(db_session, is_serving=False)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=version.id,
        levels={0: "LOW", 30: "LOW"},
        generated_at=P8_GENERATED_AT,
    )
    db_session.commit()
    for _ in range(2):
        assert post_plan(api_at_p8_now, user).json()["status"] == "ok"

    # Rule (contract 14.3 R8-6): the third stored plan of the day is refused.
    refused = post_plan(api_at_p8_now, user)

    assert_error(refused, 429, "daily_limit_reached")
    assert refused.json()["error"]["message"] == planner_service.PLAN_LIMIT_MESSAGE
    assert plan_count(db_session, user.id) == 2
    no_estimate = post_plan(api_at_p8_now, user, direction="MY_TO_SG")
    assert no_estimate.status_code == 200 and no_estimate.json()["status"] == "no_estimate"
    assert post_plan(api_at_p8_now, other).json()["status"] == "ok"
    assert plan_count(db_session, user.id) == 2 and plan_count(db_session, other.id) == 1
