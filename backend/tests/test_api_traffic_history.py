"""Tests of the history endpoint of Phase 5 (contract section 13, rule API-13).

GET /api/v1/traffic/{checkpoint_id}/history   5-minute buckets of the stored
                                              traffic_records rows of one checkpoint.

The rules tested here:
- the window is [end - hours, end); end defaults to the request time, hours
  to 6, and hours may be 1 to 48;
- each row goes to the bucket floor(epoch seconds / 300) * 300; inside a
  bucket the latest row of each region is kept; only buckets with at least
  one row are listed, oldest first (nothing is filled in);
- a bucket missing a confirmed region is incomplete and has no figures;
- only regions that are confirmed and active NOW are used; unconfirmed ones
  are only counted (API-6);
- JB_CIQ and SECOND_LINK have no camera: status "no_camera", no bucket;
- every time is in UTC (API-11); the errors use the one error shape (API-12).

Every region, detector version, frame and traffic row below is a MADE-UP test
input, written only inside the test's own rolled-back transaction (TST5-2).

Part 1 needs no database (values refused before any query, what the route
hands to the service, database down). Part 2 uses the test database ("db").
"""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from app.api.deps import get_now
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.database.session import get_db
from app.main import create_app
from app.models import CameraRegion, ModelVersion, TrafficImage, TrafficRecord
from app.repositories import traffic_records as traffic_records_repo
from app.services import traffic as traffic_service
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import use_api_settings

# The request time of every test in this file.
NOW: datetime = datetime(2026, 11, 15, 11, 0, 0, tzinfo=UTC)
# A time early in the default window, on a bucket boundary.
T10: datetime = datetime(2026, 11, 15, 10, 0, 0, tzinfo=UTC)

# The ten Phase 5 variables of contract section 3 (removed from the environment).
CV_ENV_NAMES: tuple[str, ...] = (
    "DETECTION_ENABLED",
    "DETECTION_INTERVAL_SECONDS",
    "DETECTOR_THREADS",
    "ULTRALYTICS_CONFIG_DIR",
    "LABEL_POOL_ENABLED",
    "LABEL_POOL_DIR",
    "LABEL_POOL_MAX_MB",
    "LABEL_POOL_EVERY_HOURS",
    "LABEL_PAGE_PORT",
    "TRAFFIC_CURRENT_MAX_AGE_SECONDS",
)

# Made-up test input: region geometry (the API never reads it).
MADEUP_POLYGON: list[list[float]] = [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]
MADEUP_LANE_AXIS: list[list[float]] = [[0.5, 0.25], [0.5, 0.75]]
# Made-up test input: thresholds (t1, t2, t3) for a made-up scoring block.
MADEUP_THRESHOLDS: list[float] = [20.0, 40.0, 60.0]

# Typed from MV-3 of the contract: the accuracy text of the provisional version.
PROVISIONAL_ACCURACY: str = "not measured: no labelled frame exists"

# Typed from contract section 13.2.
RESPONSE_KEYS: set[str] = {
    "checkpoint_code",
    "checkpoint_name",
    "has_camera_coverage",
    "paired_checkpoint",
    "retrieved_at",
    "window_start",
    "window_end",
    "bucket_seconds",
    "data_source",
    "directions",
    "level_rule",
}
DIRECTION_KEYS: set[str] = {
    "direction",
    "status",
    "regions_confirmed",
    "regions_unconfirmed",
    "buckets",
}
BUCKET_KEYS: set[str] = {
    "bucket_start",
    "bucket_end",
    "is_complete",
    "regions_reporting",
    "counts",
    "vehicle_density",
    "median_spacing",
    "saturated_fraction",
    "mean_detection_confidence",
    "congestion_score",
    "congestion_level",
    "level_is_provisional",
    "level_unavailable_reason",
    "detector_version",
    "detector_status",
    "detector_accuracy",
    "thresholds_version",
}
# The figures a bucket carries only when it is complete.
COMPLETE_ONLY_FIGURES: tuple[str, ...] = (
    "counts",
    "vehicle_density",
    "median_spacing",
    "saturated_fraction",
    "mean_detection_confidence",
    "congestion_score",
)
DATETIME_KEYS: frozenset[str] = frozenset(
    {"retrieved_at", "window_start", "window_end", "bucket_start", "bucket_end"}
)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def history_url(code: str) -> str:
    """The path of GET /traffic/{checkpoint_id}/history."""
    return api_url(f"/traffic/{code}/history")


def moment(text: str | None) -> datetime | None:
    """Parse a time of an answer. It must carry an offset, and the offset must be UTC."""
    if text is None:
        return None
    parsed = datetime.fromisoformat(text)
    assert parsed.utcoffset() == timedelta(0), f"the time {text!r} is not given in UTC"
    return parsed


def madeup_selection_hyperparameters() -> dict[str, Any]:
    """Made-up test input: the "selection" block of MV-3 and NO "scoring" key."""
    return {"selection": {"status": "provisional", "accuracy": PROVISIONAL_ACCURACY}}


def madeup_scoring_hyperparameters(thresholds: dict[str, Any]) -> dict[str, Any]:
    """Made-up test input: a selection block and a made-up "scoring" block (SCORE-1 shape)."""
    hyperparameters = madeup_selection_hyperparameters()
    hyperparameters["scoring"] = {
        "weights": {"density": 0.5, "count": 0.25, "spacing": 0.25},
        "references": {"2701/madeup_reference_region": {"n_ref": 10.0, "g_ref": 0.2}},
        "provisional_thresholds": thresholds,
        "reference_period": {
            "start": "2026-10-01T00:00:00+00:00",
            "end": "2026-10-29T00:00:00+00:00",
        },
    }
    return hyperparameters


def add_detector(session: Session, hyperparameters: dict[str, Any] | None = None) -> ModelVersion:
    """Insert a made-up detector version (not active); by default provisional-like."""
    return factories.make_model_version(
        session,
        model_type="detector",
        version=f"madeup-detector-{factories.next_number()}",
        hyperparameters=(
            madeup_selection_hyperparameters() if hyperparameters is None else hyperparameters
        ),
    )


def add_region(
    session: Session,
    camera: str,
    *,
    direction: str = "SG_TO_MY",
    confirmed: bool = True,
    active: bool = True,
    name: str | None = None,
) -> CameraRegion:
    """Insert a made-up region on this camera, for the camera's own checkpoint."""
    camera_row = factories.get_camera(session, camera)
    return factories.make_camera_region(
        session,
        camera_id=camera_row.id,
        location_id=camera_row.location_id,
        direction=direction,
        is_confirmed=confirmed,
        is_active=active,
        name=name if name is not None else f"madeup_region_{factories.next_number()}",
        polygon=MADEUP_POLYGON,
        lane_axis=MADEUP_LANE_AXIS,
    )


def frame(session: Session, camera_db_id: int, captured_at: datetime) -> TrafficImage:
    """The made-up frame of this camera at this time; inserted on first use."""
    statement = select(TrafficImage).where(
        TrafficImage.camera_id == camera_db_id, TrafficImage.captured_at == captured_at
    )
    found = session.execute(statement).scalar_one_or_none()
    if found is not None:
        return found
    return factories.make_traffic_image(
        session, camera_id=camera_db_id, captured_at=captured_at, status="processed"
    )


def add_row(
    session: Session,
    region: CameraRegion,
    detector: ModelVersion,
    observed_at: datetime,
    *,
    car: int = 3,
    motorcycle: int = 1,
    bus: int = 0,
    heavy: int = 1,
    density: float = 0.25,
    spacing: float | None = 0.5,
    saturated: bool = False,
    score: float | None = None,
    confidence: float | None = 0.75,
) -> TrafficRecord:
    """Insert a made-up REAL traffic_records row through add_traffic_record."""
    return traffic_records_repo.add_traffic_record(
        session,
        region=region,
        data_source="real",
        image=frame(session, region.camera_id, observed_at),
        detector_model_version_id=detector.id,
        car_count=car,
        motorcycle_count=motorcycle,
        bus_count=bus,
        heavy_vehicle_count=heavy,
        vehicle_density=density,
        median_spacing=spacing,
        is_saturated=saturated,
        congestion_score=score,
        mean_detection_confidence=confidence,
    )


def get_history(client: TestClient, code: str, **params: Any) -> dict[str, Any]:
    """Call the history endpoint and return the body of its 200 answer."""
    response = client.get(history_url(code), params=params)
    assert response.status_code == 200, response.text
    return response.json()


def direction_of(body: dict[str, Any], direction: str) -> dict[str, Any]:
    """The block of one direction in a history answer."""
    matches = [item for item in body["directions"] if item["direction"] == direction]
    assert len(matches) == 1, f"{direction} is not exactly once in the answer"
    return matches[0]


def bucket_starts(direction_block: dict[str, Any]) -> list[datetime | None]:
    """The bucket_start of every bucket of a block, in the order of the answer."""
    return [moment(bucket["bucket_start"]) for bucket in direction_block["buckets"]]


def datetime_values(value: Any) -> list[str | None]:
    """Every value of a datetime field anywhere in a JSON answer."""
    found: list[str | None] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in DATETIME_KEYS:
                found.append(item)
            else:
                found.extend(datetime_values(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(datetime_values(item))
    return found


def _remove_cv_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the ten Phase 5 variables out of the environment (upper and lower case)."""
    for name in CV_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


class NoDatabase:
    """Stands for the request's session in a test that must not reach the database."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("the request used the database")


# ---------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------
@pytest.fixture
def history_settings(
    make_collector_settings: Callable[..., Settings],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Settings:
    """Settings without .env, in test mode, with every folder in tmp_path."""
    _remove_cv_variables(monkeypatch)
    return make_collector_settings(
        label_pool_dir=str(tmp_path / "pool"),
        ultralytics_config_dir=str(tmp_path / "ultralytics"),
    )


@pytest.fixture
def offline_client(history_settings: Settings) -> Iterator[TestClient]:
    """A client whose requests fail loudly as soon as they touch the database."""
    application = create_app(history_settings)

    def override_get_db() -> Iterator[NoDatabase]:
        yield NoDatabase()

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[get_now] = lambda: NOW
    yield TestClient(application)
    application.dependency_overrides.clear()


@pytest.fixture
def history_api(api_app: FastAPI, db_session: Session, history_settings: Settings) -> FastAPI:
    """The endpoint reads the test's settings; the request time is NOW.

    traffic_records and camera_regions are emptied inside the test's own
    transaction; the delete is undone with everything else after the test.
    """
    use_api_settings(api_app, history_settings)
    api_app.dependency_overrides[get_now] = lambda: NOW
    db_session.execute(delete(TrafficRecord))
    db_session.execute(delete(CameraRegion))
    db_session.commit()
    return api_app


# =====================================================================
# Part 1: without a database
# =====================================================================
@pytest.mark.parametrize("hours", ["0", "49", "-1", "abc", "1.5", ""])
def test_hours_outside_one_to_forty_eight_is_a_422(offline_client: TestClient, hours: str) -> None:
    """T-A-16 (API-12, API-13): hours 1 to 48; anything else is a validation_error."""
    # Rule (contract API-12): hours outside 1 to 48 -> 422.
    response = offline_client.get(history_url("WOODLANDS"), params={"hours": hours})

    assert_error(response, 422, "validation_error")


@pytest.mark.parametrize(
    "end",
    ["2026-11-15T10:00:00", "2026-11-15", "yesterday", ""],
)
def test_end_without_an_offset_is_a_422(offline_client: TestClient, end: str) -> None:
    """T-A-16 (API-12): end is an ISO 8601 time WITH an offset."""
    response = offline_client.get(history_url("WOODLANDS"), params={"end": end})

    assert_error(response, 422, "validation_error")


@pytest.mark.parametrize("direction", ["XX", "sg_to_my", "SG-TO-MY", ""])
def test_a_direction_outside_the_vocabulary_is_a_422(
    offline_client: TestClient, direction: str
) -> None:
    """T-A-16 (API-12): direction is SG_TO_MY or MY_TO_SG."""
    response = offline_client.get(history_url("WOODLANDS"), params={"direction": direction})

    assert_error(response, 422, "validation_error")


@pytest.mark.parametrize("bad_code", ["woodlands", "WOOD-LANDS", "1TUAS", "A" * 21])
def test_a_malformed_checkpoint_code_is_a_422(offline_client: TestClient, bad_code: str) -> None:
    """API-12: a code that does not match CheckpointCode is a validation_error."""
    response = offline_client.get(history_url(bad_code))

    assert_error(response, 422, "validation_error")


def record_history_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replace the service function by one that records its arguments and answers 404."""
    calls: list[dict[str, Any]] = []

    def fake_history(session: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        raise NotFoundError()

    # The router reaches the service through its module (CV-8).
    monkeypatch.setattr(traffic_service, "checkpoint_history", fake_history)
    return calls


def test_the_route_hands_the_defaults_to_the_service(
    offline_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """API-3, API-13: hours defaults to 6, end and direction to None; now and "real" passed."""
    calls = record_history_calls(monkeypatch)

    response = offline_client.get(
        history_url("TUAS"), headers={"Authorization": "Bearer not-a-token"}
    )

    assert_error(response, 404, "not_found")
    assert calls == [
        {
            "checkpoint_code": "TUAS",
            "direction": None,
            "hours": 6,
            "end": None,
            "now": NOW,
            "data_source": "real",
        }
    ]


def test_the_route_hands_the_given_values_to_the_service(
    offline_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """API-3, API-13: hours 48 and 1 are accepted; end reaches the service as that instant."""
    calls = record_history_calls(monkeypatch)

    offline_client.get(
        history_url("WOODLANDS"),
        params={"hours": "48", "end": "2026-11-15T18:00:00+08:00", "direction": "MY_TO_SG"},
    )
    offline_client.get(history_url("WOODLANDS"), params={"hours": "1"})

    assert len(calls) == 2
    assert calls[0]["hours"] == 48
    assert calls[0]["direction"] == "MY_TO_SG"
    assert calls[0]["end"] == datetime(2026, 11, 15, 10, 0, tzinfo=UTC)
    assert calls[0]["end"].utcoffset() is not None
    assert calls[1]["hours"] == 1
    assert calls[1]["end"] is None


def test_the_history_is_503_when_the_database_is_down(
    history_settings: Settings, unreachable_engine: Engine
) -> None:
    """API-12: a database that does not answer gives 503 database_unavailable."""
    application = create_app(history_settings)

    def override_get_db() -> Iterator[Session]:
        session = Session(unreachable_engine)
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = override_get_db

    response = TestClient(application).get(history_url("WOODLANDS"))

    assert_error(response, 503, "database_unavailable")


# =====================================================================
# Part 2: with the test database
# =====================================================================


# ---------------------------------------------------------------------
# T-A-15: buckets
# ---------------------------------------------------------------------
@pytest.mark.db
def test_rows_go_to_five_minute_buckets_oldest_first_and_empty_buckets_are_not_listed(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """T-A-15 (API-13, COMB-1): 10:01 and 10:03 share a bucket (the later wins); 10:07; 10:21."""
    detector = add_detector(db_session)
    version = detector.version
    region = add_region(db_session, "2701", name="madeup_lane_a")
    add_row(db_session, region, detector, T10 + timedelta(minutes=1), car=1)
    add_row(db_session, region, detector, T10 + timedelta(minutes=3), car=4)
    add_row(db_session, region, detector, T10 + timedelta(minutes=7), car=2)
    add_row(db_session, region, detector, T10 + timedelta(minutes=21), car=6)
    db_session.commit()

    # Rule (contract API-13): bucket = floor(epoch seconds / 300) * 300; only buckets with rows.
    body = get_history(client, "WOODLANDS")

    assert set(body) == RESPONSE_KEYS
    assert body["checkpoint_code"] == "WOODLANDS"
    assert body["checkpoint_name"] == "Woodlands Checkpoint"
    assert body["has_camera_coverage"] is True
    assert body["paired_checkpoint"] == {
        "id": 3,
        "code": "JB_CIQ",
        "name": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
    }
    assert moment(body["retrieved_at"]) == NOW
    assert moment(body["window_start"]) == NOW - timedelta(hours=6)
    assert moment(body["window_end"]) == NOW
    assert body["bucket_seconds"] == 300
    assert body["data_source"] == "real"
    assert [item["direction"] for item in body["directions"]] == ["SG_TO_MY", "MY_TO_SG"]

    outbound = direction_of(body, "SG_TO_MY")
    assert set(outbound) == DIRECTION_KEYS
    assert outbound["status"] == "ok"
    assert outbound["regions_confirmed"] == 1
    assert outbound["regions_unconfirmed"] == 0
    # 10:10 and 10:15 have no row: they are not listed.
    assert bucket_starts(outbound) == [
        T10,
        T10 + timedelta(minutes=5),
        T10 + timedelta(minutes=20),
    ]
    for bucket in outbound["buckets"]:
        assert set(bucket) == BUCKET_KEYS
        assert moment(bucket["bucket_end"]) == moment(bucket["bucket_start"]) + timedelta(
            seconds=300
        )
        assert bucket["is_complete"] is True
        assert bucket["regions_reporting"] == 1
        assert bucket["congestion_score"] is None
        assert bucket["congestion_level"] is None
        assert bucket["level_is_provisional"] is False
        assert bucket["level_unavailable_reason"] == "score_not_available"
        assert bucket["thresholds_version"] is None
        assert bucket["detector_version"] == version
        assert bucket["detector_status"] == "provisional"
        assert bucket["detector_accuracy"] == PROVISIONAL_ACCURACY
    assert [bucket["counts"]["car"] for bucket in outbound["buckets"]] == [4, 2, 6]
    assert outbound["buckets"][0]["counts"] == {
        "car": 4,
        "motorcycle": 1,
        "bus": 0,
        "heavy_vehicle": 1,
        "total": 6,
    }
    assert outbound["buckets"][0]["vehicle_density"] == pytest.approx(0.25)
    assert outbound["buckets"][0]["median_spacing"] == pytest.approx(0.5)
    assert outbound["buckets"][0]["mean_detection_confidence"] == pytest.approx(0.75)
    assert outbound["buckets"][0]["saturated_fraction"] == pytest.approx(0.0)

    inbound = direction_of(body, "MY_TO_SG")
    assert inbound["status"] == "no_confirmed_region"
    assert inbound["buckets"] == []


# ---------------------------------------------------------------------
# T-A-16: one direction
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("direction", ["SG_TO_MY", "MY_TO_SG"])
def test_one_direction_gives_one_block(
    client: TestClient, db_session: Session, history_api: FastAPI, direction: str
) -> None:
    """T-A-16 (API-13): direction=... -> exactly the asked block."""
    detector = add_detector(db_session)
    add_row(db_session, add_region(db_session, "4703", direction=direction), detector, T10)
    db_session.commit()

    body = get_history(client, "TUAS", direction=direction)

    assert [item["direction"] for item in body["directions"]] == [direction]
    assert body["directions"][0]["status"] == "ok"
    assert bucket_starts(body["directions"][0]) == [T10]


# ---------------------------------------------------------------------
# T-A-17: incomplete buckets and the window
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_bucket_missing_one_of_two_confirmed_regions_is_incomplete(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """T-A-17 (API-13, COMB-2): is_complete false, counts and figures None, no level."""
    detector = add_detector(db_session)
    region_a = add_region(db_session, "2701")
    region_b = add_region(db_session, "2702")
    add_row(db_session, region_a, detector, T10 + timedelta(minutes=1), car=3)
    add_row(db_session, region_b, detector, T10 + timedelta(minutes=2), car=2)
    add_row(db_session, region_a, detector, T10 + timedelta(minutes=6), car=5)
    db_session.commit()

    body = get_history(client, "WOODLANDS", direction="SG_TO_MY")

    outbound = body["directions"][0]
    assert outbound["regions_confirmed"] == 2
    complete, incomplete = outbound["buckets"]
    assert moment(complete["bucket_start"]) == T10
    assert complete["is_complete"] is True
    assert complete["regions_reporting"] == 2
    assert complete["counts"]["car"] == 5
    assert complete["vehicle_density"] == pytest.approx(0.25)

    assert moment(incomplete["bucket_start"]) == T10 + timedelta(minutes=5)
    assert incomplete["is_complete"] is False
    assert incomplete["regions_reporting"] == 1
    for key in COMPLETE_ONLY_FIGURES:
        assert incomplete[key] is None, key
    assert incomplete["congestion_level"] is None
    assert incomplete["level_unavailable_reason"] == "incomplete"


@pytest.mark.db
def test_the_default_window_is_the_six_hours_before_now_start_included_end_excluded(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """T-A-17 (API-13): window [now - 6 h, now); rows outside it are not used."""
    detector = add_detector(db_session)
    region = add_region(db_session, "2701")
    start = NOW - timedelta(hours=6)
    add_row(db_session, region, detector, start - timedelta(seconds=1), car=11)  # outside
    add_row(db_session, region, detector, start, car=1)  # first instant of the window
    add_row(db_session, region, detector, NOW - timedelta(seconds=1), car=2)  # last second
    add_row(db_session, region, detector, NOW, car=13)  # the end is excluded
    db_session.commit()

    body = get_history(client, "WOODLANDS")

    outbound = direction_of(body, "SG_TO_MY")
    assert bucket_starts(outbound) == [start, NOW - timedelta(minutes=5)]
    assert [bucket["counts"]["car"] for bucket in outbound["buckets"]] == [1, 2]


@pytest.mark.db
def test_end_and_hours_set_the_window_and_end_is_given_back_in_utc(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """T-A-17 (API-11, API-13): end=18:00+08:00 and hours=1 -> [09:00Z, 10:00Z)."""
    detector = add_detector(db_session)
    region = add_region(db_session, "2701")
    window_end = datetime(2026, 11, 15, 10, 0, tzinfo=UTC)
    add_row(db_session, region, detector, window_end - timedelta(hours=1, seconds=1), car=11)
    add_row(db_session, region, detector, window_end - timedelta(hours=1), car=1)
    add_row(db_session, region, detector, window_end - timedelta(minutes=30), car=2)
    add_row(db_session, region, detector, window_end, car=13)
    db_session.commit()

    body = get_history(client, "WOODLANDS", end="2026-11-15T18:00:00+08:00", hours=1)

    assert body["window_end"] == "2026-11-15T10:00:00Z"
    assert body["window_start"] == "2026-11-15T09:00:00Z"
    assert moment(body["retrieved_at"]) == NOW
    outbound = direction_of(body, "SG_TO_MY")
    assert [bucket["counts"]["car"] for bucket in outbound["buckets"]] == [1, 2]
    assert bucket_starts(outbound) == [
        window_end - timedelta(hours=1),
        window_end - timedelta(minutes=30),
    ]


@pytest.mark.db
def test_the_largest_window_is_forty_eight_hours(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """API-13: hours=48 is accepted; a row 47 hours back is in the window, 49 hours is not."""
    detector = add_detector(db_session)
    region = add_region(db_session, "2701")
    add_row(db_session, region, detector, NOW - timedelta(hours=47), car=1)
    add_row(db_session, region, detector, NOW - timedelta(hours=49), car=11)
    db_session.commit()

    body = get_history(client, "WOODLANDS", hours=48, direction="SG_TO_MY")

    assert moment(body["window_start"]) == NOW - timedelta(hours=48)
    assert bucket_starts(body["directions"][0]) == [NOW - timedelta(hours=47)]
    # The default window (6 hours) does not reach that row.
    default = get_history(client, "WOODLANDS", direction="SG_TO_MY")
    assert default["directions"][0]["status"] == "no_data"
    assert default["directions"][0]["buckets"] == []


@pytest.mark.db
def test_a_confirmed_region_without_rows_in_the_window_is_no_data(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """API-13: status no_data when no bucket exists; no_confirmed_region without a region."""
    add_region(db_session, "4703")
    db_session.commit()

    body = get_history(client, "TUAS")

    outbound = direction_of(body, "SG_TO_MY")
    assert outbound["status"] == "no_data"
    assert outbound["regions_confirmed"] == 1
    assert outbound["buckets"] == []
    inbound = direction_of(body, "MY_TO_SG")
    assert inbound["status"] == "no_confirmed_region"
    assert inbound["regions_confirmed"] == 0


@pytest.mark.db
def test_synthetic_rows_are_not_used_in_the_history(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """API-13, SET-6: only rows of the process's data_source ("real") are read."""
    region = add_region(db_session, "2701")
    # A synthetic made-up row (no image, no detector).
    traffic_records_repo.add_traffic_record(
        db_session,
        region=region,
        data_source="synthetic",
        observed_at=T10,
        car_count=50,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        vehicle_density=0.5,
        is_saturated=False,
    )
    db_session.commit()

    body = get_history(client, "WOODLANDS", direction="SG_TO_MY")

    assert body["data_source"] == "real"
    assert body["directions"][0]["status"] == "no_data"
    assert body["directions"][0]["buckets"] == []


# ---------------------------------------------------------------------
# The level of a bucket (API-8 through API-13)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_complete_bucket_of_a_version_with_thresholds_has_the_provisional_level(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """API-13 (as API-8): made-up scores 30 and 50 -> mean 40 = t2 -> MODERATE, provisional."""
    detector = add_detector(
        db_session, madeup_scoring_hyperparameters({"WOODLANDS": {"SG_TO_MY": MADEUP_THRESHOLDS}})
    )
    version = detector.version
    add_row(db_session, add_region(db_session, "2701"), detector, T10, score=30.0)
    add_row(db_session, add_region(db_session, "2702"), detector, T10, score=50.0)
    db_session.commit()

    body = get_history(client, "WOODLANDS", direction="SG_TO_MY")

    (bucket,) = body["directions"][0]["buckets"]
    assert bucket["congestion_score"] == pytest.approx(40.0)
    assert bucket["congestion_level"] == "MODERATE"
    assert bucket["level_is_provisional"] is True
    assert bucket["level_unavailable_reason"] is None
    assert bucket["thresholds_version"] == f"detector/{version}"
    assert bucket["detector_version"] == version


@pytest.mark.db
def test_a_bucket_with_rows_of_two_detector_versions_has_no_level(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """API-13 (as API-8, API-15a, COMB-3): mixed versions -> mixed_detector_versions,
    version None, status "provisional" and both versions named in the accuracy text."""
    madeup_hyperparameters = madeup_scoring_hyperparameters(
        {"WOODLANDS": {"SG_TO_MY": MADEUP_THRESHOLDS}}
    )
    first = add_detector(db_session, madeup_hyperparameters)
    second = add_detector(db_session, madeup_hyperparameters)
    add_row(db_session, add_region(db_session, "2701"), first, T10, score=30.0)
    add_row(db_session, add_region(db_session, "2702"), second, T10, score=50.0)
    db_session.commit()

    body = get_history(client, "WOODLANDS", direction="SG_TO_MY")

    (bucket,) = body["directions"][0]["buckets"]
    assert bucket["is_complete"] is True
    assert bucket["congestion_level"] is None
    assert bucket["level_unavailable_reason"] == "mixed_detector_versions"
    assert bucket["detector_version"] is None
    assert bucket["detector_status"] == "provisional"
    assert bucket["detector_accuracy"].startswith("mixed detector versions: ")
    assert f"{first.version}: {PROVISIONAL_ACCURACY}" in bucket["detector_accuracy"]
    assert f"{second.version}: {PROVISIONAL_ACCURACY}" in bucket["detector_accuracy"]


# ---------------------------------------------------------------------
# T-A-18: checkpoints without cameras
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(
    ("code", "name", "paired"),
    [
        (
            "JB_CIQ",
            "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
            {"id": 1, "code": "WOODLANDS", "name": "Woodlands Checkpoint"},
        ),
        (
            "SECOND_LINK",
            "Kompleks Sultan Abu Bakar (Second Link CIQ)",
            {"id": 2, "code": "TUAS", "name": "Tuas Checkpoint"},
        ),
    ],
)
def test_a_checkpoint_without_cameras_has_no_bucket_only_its_paired_checkpoint(
    client: TestClient,
    db_session: Session,
    history_api: FastAPI,
    code: str,
    name: str,
    paired: dict[str, Any],
) -> None:
    """T-A-18 (API-10, API-13): both blocks no_camera, buckets [], paired_checkpoint named."""
    detector = add_detector(db_session)
    # The paired Singapore checkpoints DO have rows. They must not be handed out here.
    add_row(db_session, add_region(db_session, "2701"), detector, T10)
    add_row(db_session, add_region(db_session, "4703"), detector, T10)
    db_session.commit()

    body = get_history(client, code)

    assert set(body) == RESPONSE_KEYS
    assert body["checkpoint_code"] == code
    assert body["checkpoint_name"] == name
    assert body["has_camera_coverage"] is False
    assert body["paired_checkpoint"] == paired
    assert body["directions"] == [
        {
            "direction": "SG_TO_MY",
            "status": "no_camera",
            "regions_confirmed": 0,
            "regions_unconfirmed": 0,
            "buckets": [],
        },
        {
            "direction": "MY_TO_SG",
            "status": "no_camera",
            "regions_confirmed": 0,
            "regions_unconfirmed": 0,
            "buckets": [],
        },
    ]
    one = get_history(client, code, direction="MY_TO_SG")
    assert [item["status"] for item in one["directions"]] == ["no_camera"]


# ---------------------------------------------------------------------
# T-A-19: unconfirmed and inactive regions
# ---------------------------------------------------------------------
@pytest.mark.db
def test_rows_of_an_unconfirmed_region_never_appear(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """T-A-19 (API-6, API-13): only an unconfirmed region -> no_confirmed_region, no bucket."""
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", confirmed=False)
    add_row(db_session, region, detector, T10)
    add_row(db_session, region, detector, T10 + timedelta(minutes=5))
    db_session.commit()

    body = get_history(client, "WOODLANDS", direction="SG_TO_MY")

    assert body["directions"] == [
        {
            "direction": "SG_TO_MY",
            "status": "no_confirmed_region",
            "regions_confirmed": 0,
            "regions_unconfirmed": 1,
            "buckets": [],
        }
    ]


@pytest.mark.db
def test_an_unconfirmed_or_inactive_region_next_to_a_confirmed_one_changes_no_bucket(
    client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """T-A-19 (API-6, API-13): only the confirmed ACTIVE region is expected and counted."""
    detector = add_detector(db_session)
    confirmed = add_region(db_session, "2701")
    unconfirmed = add_region(db_session, "2702", confirmed=False)
    inactive = add_region(db_session, "2704", active=False)
    add_row(db_session, confirmed, detector, T10, car=3)
    add_row(db_session, unconfirmed, detector, T10, car=40)
    add_row(db_session, inactive, detector, T10, car=30)
    # Rows of the unconfirmed and the inactive region in a bucket of their own.
    add_row(db_session, unconfirmed, detector, T10 + timedelta(minutes=10))
    add_row(db_session, inactive, detector, T10 + timedelta(minutes=15))
    db_session.commit()

    body = get_history(client, "WOODLANDS", direction="SG_TO_MY")

    outbound = body["directions"][0]
    assert outbound["status"] == "ok"
    assert outbound["regions_confirmed"] == 1
    assert outbound["regions_unconfirmed"] == 1
    (bucket,) = outbound["buckets"]
    assert moment(bucket["bucket_start"]) == T10
    assert bucket["is_complete"] is True
    assert bucket["regions_reporting"] == 1
    assert bucket["counts"]["car"] == 3


# ---------------------------------------------------------------------
# API-11, API-12 with the database
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("unknown_code", ["NOWHERE", "WOODLANDS2"])
def test_a_well_formed_code_that_no_checkpoint_has_is_a_404(
    client: TestClient, history_api: FastAPI, unknown_code: str
) -> None:
    """API-12: an unknown checkpoint code -> 404 not_found."""
    response = client.get(history_url(unknown_code))

    assert_error(response, 404, "not_found")


@pytest.mark.db
def test_every_time_in_the_history_is_utc(
    api_app: FastAPI, client: TestClient, db_session: Session, history_api: FastAPI
) -> None:
    """API-11: the request time is handed over in +08:00; every time is given back in UTC."""
    detector = add_detector(db_session)
    add_row(db_session, add_region(db_session, "2701"), detector, T10)
    db_session.commit()
    singapore = timezone(timedelta(hours=8))
    api_app.dependency_overrides[get_now] = lambda: NOW.astimezone(singapore)

    body = get_history(client, "WOODLANDS")

    assert body["retrieved_at"] == "2026-11-15T11:00:00Z"
    assert body["window_end"] == "2026-11-15T11:00:00Z"
    present = [value for value in datetime_values(body) if value is not None]
    # retrieved_at, window_start, window_end, bucket_start and bucket_end of one bucket.
    assert len(present) == 5
    for value in present:
        moment(value)
