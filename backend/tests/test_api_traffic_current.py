"""Tests of the two "current traffic" endpoints of Phase 5 (contract section 13).

GET /api/v1/traffic/current           the current traffic of every checkpoint.
GET /api/v1/traffic/{checkpoint_id}   the same block for one checkpoint.

The worker's detector stores one traffic_records row per camera region and
frame. These endpoints only READ those rows. The rules tested here:

- only CONFIRMED, ACTIVE regions count; unconfirmed ones are only counted in
  regions_unconfirmed (API-4, API-6);
- figures are given only when every confirmed region of a checkpoint and
  direction has a row of the last max_age_seconds (API-7);
- the congestion score is a proxy. While it is NULL no level is shown
  (API-9); a level comes only from the provisional thresholds of the rows'
  own detector version and is then marked provisional (API-8);
- the detector's status and accuracy text go with its counts (API-15);
- JB_CIQ and SECOND_LINK have no camera: they get only the paired
  checkpoint's level, never its counts (API-10);
- every time is in UTC (API-11); the errors use the one error shape (API-12).

Every region, detector version, frame and traffic row below is a MADE-UP test
input. They are written only inside the test's own transaction, which is
rolled back after the test (contract TST5-2). Scores and scoring blocks are
made up as well: no real reference value or threshold exists.

The file has two parts. Part 1 needs no database (values refused before any
query, what the routes hand to the service, database down). Part 2 uses the
test database (mark "db").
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
from app.schemas import levels
from app.schemas.traffic import TrafficCurrentResponse
from app.services import traffic as traffic_service
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import use_api_settings

# The request time of every test in this file.
NOW: datetime = datetime(2026, 11, 15, 6, 0, 0, tzinfo=UTC)
# TRAFFIC_CURRENT_MAX_AGE_SECONDS used by the tests (the default of section 3).
MAX_AGE_SECONDS: int = 900
# A capture time well inside the "current" window.
FRESH: datetime = NOW - timedelta(minutes=2)

# The ten Phase 5 variables of contract section 3. The settings fixture removes
# them from the environment, so the PowerShell window cannot change a result.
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

# Typed from MV-3 of the contract: the accuracy text of the provisional version.
PROVISIONAL_ACCURACY: str = "not measured: no labelled frame exists"

# Made-up test input: thresholds (t1, t2, t3) for a made-up scoring block.
MADEUP_THRESHOLDS: list[float] = [20.0, 40.0, 60.0]

# Typed from contract section 13.2.
DIRECTION_KEYS: set[str] = {
    "direction",
    "status",
    "regions_confirmed",
    "regions_unconfirmed",
    "regions_reporting",
    "observed_from",
    "observed_to",
    "counts",
    "type_shares",
    "counts_are_lower_bound",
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
    "paired_estimate",
    "regions",
}
PAIRED_ESTIMATE_KEYS: set[str] = {
    "basis",
    "source_checkpoint",
    "congestion_level",
    "level_is_provisional",
    "level_unavailable_reason",
    "thresholds_version",
    "observed_to",
    "confidence",
}
# The figures a block carries only when its status is "ok" (API-7).
OK_ONLY_FIGURES: tuple[str, ...] = (
    "counts",
    "type_shares",
    "counts_are_lower_bound",
    "vehicle_density",
    "median_spacing",
    "saturated_fraction",
    "mean_detection_confidence",
    "congestion_score",
)
# Every datetime field name of the Phase 5 answers (section 13.2).
DATETIME_KEYS: frozenset[str] = frozenset(
    {"retrieved_at", "observed_at", "observed_from", "observed_to"}
)

# The seeded checkpoints (database/seed.sql), in locations.id order.
CHECKPOINT_CODES: list[str] = ["WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK"]
PAIRED: dict[str, dict[str, Any]] = {
    "WOODLANDS": {"id": 3, "code": "JB_CIQ", "name": "Bangunan Sultan Iskandar (Johor Bahru CIQ)"},
    "TUAS": {"id": 4, "code": "SECOND_LINK", "name": "Kompleks Sultan Abu Bakar (Second Link CIQ)"},
    "JB_CIQ": {"id": 1, "code": "WOODLANDS", "name": "Woodlands Checkpoint"},
    "SECOND_LINK": {"id": 2, "code": "TUAS", "name": "Tuas Checkpoint"},
}


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def current_url() -> str:
    """The path of GET /traffic/current."""
    return api_url("/traffic/current")


def checkpoint_url(code: str) -> str:
    """The path of GET /traffic/{checkpoint_id}."""
    return api_url(f"/traffic/{code}")


def moment(text: str | None) -> datetime | None:
    """Parse a time of an answer. It must carry an offset, and the offset must be UTC."""
    if text is None:
        return None
    parsed = datetime.fromisoformat(text)
    assert parsed.utcoffset() == timedelta(0), f"the time {text!r} is not given in UTC"
    return parsed


def madeup_selection_hyperparameters(**selection: Any) -> dict[str, Any]:
    """Made-up test input: the "selection" block of MV-3 and NO "scoring" key.

    Without arguments it is the selection of the provisional version
    (status "provisional", accuracy "not measured: ..."). Arguments replace
    or add keys; a value of None removes the key.
    """
    block: dict[str, Any] = {"status": "provisional", "accuracy": PROVISIONAL_ACCURACY}
    for key, value in selection.items():
        if value is None:
            block.pop(key, None)
        else:
            block[key] = value
    return {"selection": block}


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
    """The made-up frame of this camera at this time; inserted on first use.

    traffic_images allows one row per camera and capture time, so two regions
    of one camera share the frame, as they do in the worker.
    """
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


def get_current(client: TestClient) -> dict[str, Any]:
    """Call GET /traffic/current and return the body of its 200 answer."""
    response = client.get(current_url())
    assert response.status_code == 200, response.text
    return response.json()


def checkpoint_of(body: dict[str, Any], code: str) -> dict[str, Any]:
    """The element of /traffic/current for one checkpoint code."""
    matches = [item for item in body["checkpoints"] if item["checkpoint_code"] == code]
    assert len(matches) == 1, f"{code} is not exactly once in the answer"
    return matches[0]


def block(body: dict[str, Any], code: str, direction: str) -> dict[str, Any]:
    """The direction block of one checkpoint in a /traffic/current answer."""
    matches = [
        item for item in checkpoint_of(body, code)["directions"] if item["direction"] == direction
    ]
    assert len(matches) == 1, f"{code} {direction} is not exactly once in the answer"
    return matches[0]


def assert_no_figures(direction_block: dict[str, Any]) -> None:
    """API-7: a block that is not "ok" carries none of the figures."""
    for key in OK_ONLY_FIGURES:
        assert direction_block[key] is None, key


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
def make_traffic_settings(
    make_collector_settings: Callable[..., Settings],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., Settings]:
    """A function (**overrides) -> Settings: no .env, test mode, every folder in tmp_path."""
    _remove_cv_variables(monkeypatch)

    def _make(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "label_pool_dir": str(tmp_path / "pool"),
            "ultralytics_config_dir": str(tmp_path / "ultralytics"),
            "traffic_current_max_age_seconds": MAX_AGE_SECONDS,
        }
        values.update(overrides)
        return make_collector_settings(**values)

    return _make


@pytest.fixture
def make_offline_client(
    make_traffic_settings: Callable[..., Settings],
) -> Iterator[Callable[..., TestClient]]:
    """A function (**settings overrides) -> a client whose requests must not touch a database."""
    made: list[FastAPI] = []

    def _make(**overrides: Any) -> TestClient:
        application = create_app(make_traffic_settings(**overrides))

        def override_get_db() -> Iterator[NoDatabase]:
            yield NoDatabase()

        application.dependency_overrides[get_db] = override_get_db
        application.dependency_overrides[get_now] = lambda: NOW
        made.append(application)
        return TestClient(application)

    yield _make
    for application in made:
        application.dependency_overrides.clear()


@pytest.fixture
def traffic_api(
    api_app: FastAPI, db_session: Session, make_traffic_settings: Callable[..., Settings]
) -> FastAPI:
    """The endpoints read the test's settings; the request time is NOW.

    traffic_records and camera_regions are emptied inside the test's own
    transaction (both are empty after the rebuild anyway; this only makes the
    expectations independent of a row another program may have left). The
    delete is undone with everything else when the test ends.
    """
    use_api_settings(api_app, make_traffic_settings())
    api_app.dependency_overrides[get_now] = lambda: NOW
    db_session.execute(delete(TrafficRecord))
    db_session.execute(delete(CameraRegion))
    db_session.commit()
    return api_app


# =====================================================================
# Part 1: without a database
# =====================================================================
@pytest.mark.parametrize(
    "bad_code",
    ["woodlands", "Woodlands", "WOOD-LANDS", "1WOODLANDS", "A" * 21, "current_"],
)
def test_a_malformed_checkpoint_code_is_a_422_before_any_query(
    make_offline_client: Callable[..., TestClient], bad_code: str
) -> None:
    """T-A-08 (API-12): a code that does not match CheckpointCode is a validation_error."""
    client = make_offline_client()

    # Rule (contract API-12): a malformed code -> 422 validation_error.
    response = client.get(checkpoint_url(bad_code))

    assert_error(response, 422, "validation_error")


def test_current_is_routed_to_current_traffic_with_the_request_time_and_the_settings(
    make_offline_client: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-A-08, T-A-33 (API-2, API-3, 13.4): "/current" is not read as a checkpoint code.

    The route hands RequestTime, TRAFFIC_CURRENT_MAX_AGE_SECONDS and the
    data_source stamp to the service. 1234 is a made-up setting value.
    """
    calls: list[dict[str, Any]] = []
    other_calls: list[dict[str, Any]] = []

    def fake_current(session: Any, **kwargs: Any) -> TrafficCurrentResponse:
        calls.append(kwargs)
        return TrafficCurrentResponse(
            retrieved_at=kwargs["now"],
            max_age_seconds=kwargs["max_age_seconds"],
            data_source=kwargs["data_source"],
            checkpoints=[],
            level_rule=levels.level_rule_for(
                label=None, training_data_source=None, provisional_fallback=True
            ),
        )

    def fake_checkpoint(session: Any, **kwargs: Any) -> Any:
        other_calls.append(kwargs)
        raise NotFoundError()

    monkeypatch.setattr(traffic_service, "current_traffic", fake_current)
    monkeypatch.setattr(traffic_service, "checkpoint_traffic", fake_checkpoint)
    client = make_offline_client(traffic_current_max_age_seconds=1234)

    # Rule (contract API-2): /current is declared before /{checkpoint_id}.
    response = client.get(current_url(), headers={"Authorization": "Bearer not-a-token"})

    assert response.status_code == 200, response.text
    assert response.json() == {
        "retrieved_at": "2026-11-15T06:00:00Z",
        "max_age_seconds": 1234,
        "data_source": "real",
        "checkpoints": [],
        "level_rule": {
            "rule": "provisional_detector",
            "serving_model_version": None,
            "training_data_source": None,
            "note": levels.NOTE_PROVISIONAL,
        },
    }
    assert calls == [{"now": NOW, "max_age_seconds": 1234, "data_source": "real"}]
    assert other_calls == []


def test_one_checkpoint_is_routed_to_checkpoint_traffic_with_its_code(
    make_offline_client: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-A-08 (API-1, API-3, API-12): the code goes to checkpoint_traffic; NotFoundError is 404.

    An Authorization header that holds no token changes nothing: the
    endpoint asks for no token and does not read the header.
    """
    calls: list[dict[str, Any]] = []

    def fake_checkpoint(session: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        raise NotFoundError()

    monkeypatch.setattr(traffic_service, "checkpoint_traffic", fake_checkpoint)
    client = make_offline_client(traffic_current_max_age_seconds=600)

    response = client.get(
        checkpoint_url("SECOND_LINK"), headers={"Authorization": "Bearer not-a-token"}
    )

    assert_error(response, 404, "not_found")
    assert calls == [
        {
            "checkpoint_code": "SECOND_LINK",
            "now": NOW,
            "max_age_seconds": 600,
            "data_source": "real",
        }
    ]


def test_both_current_endpoints_are_503_when_the_database_is_down(
    make_traffic_settings: Callable[..., Settings], unreachable_engine: Engine
) -> None:
    """API-12: a database that does not answer gives 503 database_unavailable."""
    application = create_app(make_traffic_settings())

    def override_get_db() -> Iterator[Session]:
        session = Session(unreachable_engine)
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = override_get_db
    client = TestClient(application)

    assert_error(client.get(current_url()), 503, "database_unavailable")
    assert_error(client.get(checkpoint_url("WOODLANDS")), 503, "database_unavailable")


# =====================================================================
# Part 2: with the test database
# =====================================================================


# ---------------------------------------------------------------------
# T-A-01: no region at all
# ---------------------------------------------------------------------
@pytest.mark.db
def test_without_any_region_every_checkpoint_has_two_blocks_and_no_figure(
    client: TestClient, traffic_api: FastAPI
) -> None:
    """T-A-01 (API-4, API-7, API-10): four checkpoints in id order, SG_TO_MY then MY_TO_SG."""
    # Rule (contract API-4): every checkpoint, ordered by locations.id.
    body = get_current(client)

    assert set(body) == {
        "retrieved_at",
        "max_age_seconds",
        "data_source",
        "checkpoints",
        "level_rule",
    }
    assert moment(body["retrieved_at"]) == NOW
    assert body["max_age_seconds"] == MAX_AGE_SECONDS
    assert body["data_source"] == "real"
    assert [item["checkpoint_code"] for item in body["checkpoints"]] == CHECKPOINT_CODES

    for checkpoint in body["checkpoints"]:
        code = checkpoint["checkpoint_code"]
        assert set(checkpoint) == {
            "checkpoint_code",
            "checkpoint_name",
            "has_camera_coverage",
            "paired_checkpoint",
            "directions",
        }
        assert checkpoint["paired_checkpoint"] == PAIRED[code]
        assert [item["direction"] for item in checkpoint["directions"]] == [
            "SG_TO_MY",
            "MY_TO_SG",
        ]
        has_camera = code in ("WOODLANDS", "TUAS")
        assert checkpoint["has_camera_coverage"] is has_camera
        for direction_block in checkpoint["directions"]:
            assert set(direction_block) == DIRECTION_KEYS
            assert_no_figures(direction_block)
            assert direction_block["regions"] == []
            assert direction_block["regions_confirmed"] == 0
            assert direction_block["regions_unconfirmed"] == 0
            assert direction_block["regions_reporting"] == 0
            assert direction_block["congestion_level"] is None
            assert direction_block["level_is_provisional"] is False
            assert direction_block["detector_version"] is None
            assert direction_block["detector_status"] is None
            assert direction_block["detector_accuracy"] is None
            assert direction_block["thresholds_version"] is None
            assert direction_block["observed_from"] is None
            assert direction_block["observed_to"] is None
            if has_camera:
                assert direction_block["status"] == "no_confirmed_region"
                assert direction_block["level_unavailable_reason"] == "no_confirmed_region"
                assert direction_block["paired_estimate"] is None
            else:
                assert direction_block["status"] == "no_camera"
                assert direction_block["level_unavailable_reason"] == "no_camera"
                assert direction_block["paired_estimate"] == {
                    "basis": "paired_estimate",
                    "source_checkpoint": PAIRED[code]["code"],
                    "congestion_level": None,
                    "level_is_provisional": False,
                    "level_unavailable_reason": "no_confirmed_region",
                    "thresholds_version": None,
                    "observed_to": None,
                    "confidence": "LOW",
                }

    assert checkpoint_of(body, "WOODLANDS")["checkpoint_name"] == "Woodlands Checkpoint"
    assert checkpoint_of(body, "TUAS")["checkpoint_name"] == "Tuas Checkpoint"


# ---------------------------------------------------------------------
# T-A-02 and API-6: unconfirmed and inactive regions
# ---------------------------------------------------------------------
@pytest.mark.db
def test_an_unconfirmed_region_with_a_fresh_row_is_only_counted(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-02 (API-6): no_confirmed_region, regions_unconfirmed 1, no count, no reading."""
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", confirmed=False)
    add_row(db_session, region, detector, FRESH)
    db_session.commit()

    # Rule (contract API-6): unconfirmed regions never enter regions or counts.
    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "no_confirmed_region"
    assert woodlands["level_unavailable_reason"] == "no_confirmed_region"
    assert woodlands["regions_unconfirmed"] == 1
    assert woodlands["regions_confirmed"] == 0
    assert woodlands["regions_reporting"] == 0
    assert woodlands["regions"] == []
    assert woodlands["observed_to"] is None
    assert woodlands["detector_version"] is None
    assert_no_figures(woodlands)
    # The other direction has no region at all.
    assert block(body, "WOODLANDS", "MY_TO_SG")["regions_unconfirmed"] == 0


@pytest.mark.db
def test_an_unconfirmed_region_next_to_a_confirmed_one_changes_no_figure(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """API-6: the confirmed region alone is expected and counted; the other is only counted."""
    detector = add_detector(db_session)
    confirmed = add_region(db_session, "2701", name="madeup_confirmed")
    unconfirmed = add_region(db_session, "2701", confirmed=False, name="madeup_unconfirmed")
    add_row(db_session, confirmed, detector, FRESH, car=3, motorcycle=1, bus=0, heavy=1)
    add_row(db_session, unconfirmed, detector, FRESH, car=40, motorcycle=9, bus=9, heavy=9)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["regions_confirmed"] == 1
    assert woodlands["regions_unconfirmed"] == 1
    assert woodlands["regions_reporting"] == 1
    assert woodlands["counts"] == {
        "car": 3,
        "motorcycle": 1,
        "bus": 0,
        "heavy_vehicle": 1,
        "total": 5,
    }
    assert [reading["region_name"] for reading in woodlands["regions"]] == ["madeup_confirmed"]


@pytest.mark.db
def test_an_inactive_confirmed_region_is_neither_expected_nor_counted(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """API-4: the expected regions are the CONFIRMED ACTIVE ones."""
    detector = add_detector(db_session)
    active = add_region(db_session, "2701", name="madeup_active")
    inactive = add_region(db_session, "2702", active=False, name="madeup_inactive")
    add_row(db_session, active, detector, FRESH)
    add_row(db_session, inactive, detector, FRESH, car=30)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["regions_confirmed"] == 1
    assert woodlands["regions_unconfirmed"] == 0
    assert woodlands["counts"]["car"] == 3
    assert [reading["region_name"] for reading in woodlands["regions"]] == ["madeup_active"]


@pytest.mark.db
def test_a_region_counts_only_in_its_own_direction(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """API-4: a region of MY_TO_SG is expected only in the MY_TO_SG block."""
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", direction="MY_TO_SG", name="madeup_inbound")
    add_row(db_session, region, detector, FRESH)
    db_session.commit()

    body = get_current(client)

    assert block(body, "WOODLANDS", "SG_TO_MY")["status"] == "no_confirmed_region"
    inbound = block(body, "WOODLANDS", "MY_TO_SG")
    assert inbound["status"] == "ok"
    assert inbound["regions_confirmed"] == 1
    assert inbound["counts"]["total"] == 5
    # Tuas has no region: nothing moves to the other checkpoint.
    assert block(body, "TUAS", "MY_TO_SG")["status"] == "no_confirmed_region"


# ---------------------------------------------------------------------
# T-A-03: complete, incomplete, too old, synthetic
# ---------------------------------------------------------------------
@pytest.mark.db
def test_two_confirmed_regions_with_fresh_rows_give_summed_counts(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-03 (API-4, API-5, API-7, COMB-2): ok, counts summed, density averaged, two readings."""
    detector = add_detector(db_session)
    version = detector.version
    region_a = add_region(db_session, "2701", name="madeup_lane_a")
    region_b = add_region(db_session, "2702", name="madeup_lane_b")
    row_a = add_row(
        db_session,
        region_a,
        detector,
        NOW - timedelta(minutes=4),
        car=3,
        motorcycle=1,
        bus=0,
        heavy=1,
        density=0.25,
        spacing=0.5,
        confidence=0.75,
    )
    row_b = add_row(
        db_session,
        region_b,
        detector,
        NOW - timedelta(minutes=1),
        car=2,
        motorcycle=0,
        bus=1,
        heavy=1,
        density=0.5,
        spacing=None,
        confidence=0.5,
    )
    image_a, image_b = row_a.image_id, row_b.image_id
    db_session.commit()

    # Rule (contract API-7): every confirmed region has a current row -> "ok" with figures.
    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["regions_confirmed"] == 2
    assert woodlands["regions_unconfirmed"] == 0
    assert woodlands["regions_reporting"] == 2
    assert woodlands["counts"] == {
        "car": 5,
        "motorcycle": 1,
        "bus": 1,
        "heavy_vehicle": 2,
        "total": 9,
    }
    assert woodlands["type_shares"] == pytest.approx(
        {"car": 5 / 9, "motorcycle": 1 / 9, "bus": 1 / 9, "heavy_vehicle": 2 / 9}
    )
    assert woodlands["vehicle_density"] == pytest.approx(0.375)
    # The mean over the rows that have a spacing (COMB-2).
    assert woodlands["median_spacing"] == pytest.approx(0.5)
    assert woodlands["mean_detection_confidence"] == pytest.approx(0.625)
    assert woodlands["saturated_fraction"] == pytest.approx(0.0)
    assert woodlands["counts_are_lower_bound"] is False
    assert woodlands["congestion_score"] is None
    assert moment(woodlands["observed_from"]) == NOW - timedelta(minutes=4)
    assert moment(woodlands["observed_to"]) == NOW - timedelta(minutes=1)
    assert woodlands["detector_version"] == version
    assert woodlands["paired_estimate"] is None

    assert woodlands["regions"] == [
        {
            "region_name": "madeup_lane_a",
            "camera_id": "2701",
            "observed_at": "2026-11-15T05:56:00Z",
            "image_id": image_a,
            "counts": {"car": 3, "motorcycle": 1, "bus": 0, "heavy_vehicle": 1, "total": 5},
            "vehicle_density": 0.25,
            "median_spacing": 0.5,
            "is_saturated": False,
            "congestion_score": None,
            "mean_detection_confidence": 0.75,
            "detector_version": version,
            "detector_status": "provisional",
            "detector_accuracy": PROVISIONAL_ACCURACY,
        },
        {
            "region_name": "madeup_lane_b",
            "camera_id": "2702",
            "observed_at": "2026-11-15T05:59:00Z",
            "image_id": image_b,
            "counts": {"car": 2, "motorcycle": 0, "bus": 1, "heavy_vehicle": 1, "total": 4},
            "vehicle_density": 0.5,
            "median_spacing": None,
            "is_saturated": False,
            "congestion_score": None,
            "mean_detection_confidence": 0.5,
            "detector_version": version,
            "detector_status": "provisional",
            "detector_accuracy": PROVISIONAL_ACCURACY,
        },
    ]


@pytest.mark.db
def test_the_readings_are_ordered_by_camera_then_region_name(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """API-5: one RegionReading per row found, ordered by camera id, then region name."""
    detector = add_detector(db_session)
    # Inserted in another order than the expected one.
    for camera, name in (("2702", "madeup_a"), ("2701", "madeup_c"), ("2701", "madeup_b")):
        add_row(db_session, add_region(db_session, camera, name=name), detector, FRESH)
    db_session.commit()

    body = get_current(client)

    readings = block(body, "WOODLANDS", "SG_TO_MY")["regions"]
    assert [(item["camera_id"], item["region_name"]) for item in readings] == [
        ("2701", "madeup_b"),
        ("2701", "madeup_c"),
        ("2702", "madeup_a"),
    ]


@pytest.mark.db
def test_one_fresh_row_of_two_confirmed_regions_is_incomplete(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-03 (API-5, API-7): incomplete, counts None, the one RegionReading is still listed."""
    detector = add_detector(db_session)
    version = detector.version
    region_a = add_region(db_session, "2701", name="madeup_lane_a")
    add_region(db_session, "2702", name="madeup_lane_b")  # no row at all
    add_row(db_session, region_a, detector, FRESH)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "incomplete"
    assert woodlands["level_unavailable_reason"] == "incomplete"
    assert woodlands["congestion_level"] is None
    assert woodlands["level_is_provisional"] is False
    assert woodlands["regions_confirmed"] == 2
    assert woodlands["regions_reporting"] == 1
    assert_no_figures(woodlands)
    assert [reading["region_name"] for reading in woodlands["regions"]] == ["madeup_lane_a"]
    assert woodlands["regions"][0]["counts"]["total"] == 5
    assert moment(woodlands["observed_from"]) == FRESH
    assert moment(woodlands["observed_to"]) == FRESH
    assert woodlands["detector_version"] == version


@pytest.mark.db
def test_a_confirmed_region_without_a_current_row_is_no_recent_data(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """API-7: confirmed regions but no row of the last max_age_seconds -> no_recent_data."""
    detector = add_detector(db_session)
    region = add_region(db_session, "4703")
    add_row(db_session, region, detector, NOW - timedelta(hours=2))
    db_session.commit()

    body = get_current(client)

    tuas = block(body, "TUAS", "SG_TO_MY")
    assert tuas["status"] == "no_recent_data"
    assert tuas["level_unavailable_reason"] == "no_recent_data"
    assert tuas["regions_confirmed"] == 1
    assert tuas["regions_reporting"] == 0
    assert tuas["regions"] == []
    assert tuas["detector_version"] is None
    assert tuas["detector_status"] is None
    assert tuas["detector_accuracy"] is None
    assert_no_figures(tuas)


@pytest.mark.db
def test_rows_at_the_window_edge_or_after_now_are_not_current(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-03 (API-4): current means now - max_age_seconds < observed_at <= now."""
    detector = add_detector(db_session)
    region_a = add_region(db_session, "2701", name="madeup_lane_a")
    region_b = add_region(db_session, "2702", name="madeup_lane_b")
    add_row(db_session, region_a, detector, FRESH)
    # Region B: one row exactly max_age_seconds old, one too old, one after the request time.
    add_row(db_session, region_b, detector, NOW - timedelta(seconds=MAX_AGE_SECONDS))
    add_row(db_session, region_b, detector, NOW - timedelta(minutes=16))
    add_row(db_session, region_b, detector, NOW + timedelta(minutes=1))
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "incomplete"
    assert woodlands["regions_reporting"] == 1
    assert [reading["region_name"] for reading in woodlands["regions"]] == ["madeup_lane_a"]


@pytest.mark.db
def test_rows_just_inside_the_window_and_at_now_are_current_and_the_newest_wins(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-03 (API-4, COMB-1): one second inside the window counts; per region the newest row."""
    detector = add_detector(db_session)
    region_a = add_region(db_session, "2701", name="madeup_lane_a")
    region_b = add_region(db_session, "2702", name="madeup_lane_b")
    add_row(db_session, region_a, detector, NOW - timedelta(minutes=10), car=1)
    add_row(db_session, region_a, detector, NOW, car=7)
    add_row(db_session, region_b, detector, NOW - timedelta(seconds=MAX_AGE_SECONDS - 1), car=2)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["counts"]["car"] == 9  # 7 (newest row of A) + 2 (B)
    by_name = {reading["region_name"]: reading for reading in woodlands["regions"]}
    assert moment(by_name["madeup_lane_a"]["observed_at"]) == NOW
    assert by_name["madeup_lane_a"]["counts"]["car"] == 7
    assert moment(woodlands["observed_from"]) == NOW - timedelta(seconds=MAX_AGE_SECONDS - 1)
    assert moment(woodlands["observed_to"]) == NOW


@pytest.mark.db
def test_the_max_age_follows_the_setting(
    api_app: FastAPI,
    client: TestClient,
    db_session: Session,
    traffic_api: FastAPI,
    make_traffic_settings: Callable[..., Settings],
) -> None:
    """API-4, API-11: TRAFFIC_CURRENT_MAX_AGE_SECONDS decides; max_age_seconds repeats it."""
    detector = add_detector(db_session)
    region = add_region(db_session, "2701")
    add_row(db_session, region, detector, NOW - timedelta(minutes=2))
    db_session.commit()
    # 60 is the smallest value the setting accepts; the row is two minutes old.
    use_api_settings(api_app, make_traffic_settings(traffic_current_max_age_seconds=60))

    body = get_current(client)

    assert body["max_age_seconds"] == 60
    assert block(body, "WOODLANDS", "SG_TO_MY")["status"] == "no_recent_data"


@pytest.mark.db
def test_a_synthetic_row_is_not_used(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-03 (API-4, SET-6): only rows of the process's data_source ("real") are read."""
    detector = add_detector(db_session)
    region_a = add_region(db_session, "2701", name="madeup_lane_a")
    region_b = add_region(db_session, "2702", name="madeup_lane_b")
    add_row(db_session, region_a, detector, FRESH)
    # A synthetic made-up row (no image, no detector), fresh, for region B.
    traffic_records_repo.add_traffic_record(
        db_session,
        region=region_b,
        data_source="synthetic",
        observed_at=NOW - timedelta(minutes=5),
        car_count=50,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        vehicle_density=0.5,
        is_saturated=False,
    )
    db_session.commit()

    body = get_current(client)

    assert body["data_source"] == "real"
    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "incomplete"
    assert woodlands["regions_reporting"] == 1
    assert [reading["region_name"] for reading in woodlands["regions"]] == ["madeup_lane_a"]


# ---------------------------------------------------------------------
# T-A-04: the provisional-like version (no scoring)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_complete_block_of_a_version_without_scoring_shows_no_level(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-04 (API-9, API-15): no level, reason score_not_available, status and accuracy shown."""
    detector = add_detector(db_session)
    version = detector.version
    add_row(db_session, add_region(db_session, "2701"), detector, FRESH)
    add_row(db_session, add_region(db_session, "2702"), detector, FRESH)
    db_session.commit()

    # Rule (contract API-9): a NULL score gives no level; nothing is invented.
    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["congestion_score"] is None
    assert woodlands["congestion_level"] is None
    assert woodlands["level_is_provisional"] is False
    assert woodlands["level_unavailable_reason"] == "score_not_available"
    assert woodlands["thresholds_version"] is None
    assert woodlands["detector_version"] == version
    assert woodlands["detector_status"] == "provisional"
    assert woodlands["detector_accuracy"] == PROVISIONAL_ACCURACY
    assert len(woodlands["regions"]) == 2
    for reading in woodlands["regions"]:
        assert reading["detector_version"] == version
        assert reading["detector_status"] == "provisional"
        assert reading["detector_accuracy"] == PROVISIONAL_ACCURACY
        assert reading["congestion_score"] is None
    # A block with no row has neither.
    tuas = block(body, "TUAS", "SG_TO_MY")
    assert tuas["detector_status"] is None
    assert tuas["detector_accuracy"] is None


@pytest.mark.db
@pytest.mark.parametrize(
    ("madeup_selection", "expected_status", "expected_accuracy"),
    [
        # "status" missing: no status is guessed; the accuracy text stays.
        ({"status": None}, None, PROVISIONAL_ACCURACY),
        # "final" is shown; an accuracy that is not a text is not shown.
        ({"status": "final", "accuracy": 0.91}, "final", None),
        # A status outside "provisional" and "final" is not shown.
        ({"status": "retired"}, None, PROVISIONAL_ACCURACY),
    ],
)
def test_the_detector_status_and_accuracy_come_only_from_valid_stored_values(
    client: TestClient,
    db_session: Session,
    traffic_api: FastAPI,
    madeup_selection: dict[str, Any],
    expected_status: str | None,
    expected_accuracy: str | None,
) -> None:
    """T-A-04 (API-15): selection.status only when provisional or final; accuracy only a text."""
    detector = add_detector(db_session, madeup_selection_hyperparameters(**madeup_selection))
    version = detector.version
    add_row(db_session, add_region(db_session, "2701"), detector, FRESH)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["detector_version"] == version
    assert woodlands["detector_status"] == expected_status
    assert woodlands["detector_accuracy"] == expected_accuracy
    reading = woodlands["regions"][0]
    assert reading["detector_status"] == expected_status
    assert reading["detector_accuracy"] == expected_accuracy


# ---------------------------------------------------------------------
# T-A-05: the provisional level of a made-up scoring block
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(
    ("madeup_scores", "expected_level"),
    [
        ((10.0, 30.0), "LOW"),  # mean 20 = t1: the threshold belongs to the lower class
        ((30.0, 50.0), "MODERATE"),  # mean 40 = t2
        ((50.0, 60.0), "HIGH"),  # mean 55
        ((60.0, 70.0), "SEVERE"),  # mean 65 > t3
    ],
)
def test_a_version_with_thresholds_gives_the_provisional_level_of_the_mean_score(
    client: TestClient,
    db_session: Session,
    traffic_api: FastAPI,
    madeup_scores: tuple[float, float],
    expected_level: str,
) -> None:
    """T-A-05 (API-8, LEVEL-1, COMB-2): level of the mean score, marked provisional."""
    detector = add_detector(
        db_session, madeup_scoring_hyperparameters({"WOODLANDS": {"SG_TO_MY": MADEUP_THRESHOLDS}})
    )
    version = detector.version
    add_row(db_session, add_region(db_session, "2701"), detector, FRESH, score=madeup_scores[0])
    add_row(db_session, add_region(db_session, "2702"), detector, FRESH, score=madeup_scores[1])
    db_session.commit()

    # Rule (contract API-8): the thresholds of the rows' own detector version.
    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["congestion_score"] == pytest.approx(sum(madeup_scores) / 2)
    assert woodlands["congestion_level"] == expected_level
    assert woodlands["level_is_provisional"] is True
    assert woodlands["level_unavailable_reason"] is None
    assert woodlands["thresholds_version"] == f"detector/{version}"
    assert woodlands["detector_version"] == version
    assert sorted(reading["congestion_score"] for reading in woodlands["regions"]) == list(
        madeup_scores
    )


@pytest.mark.db
@pytest.mark.parametrize(
    ("madeup_thresholds", "expected_reason"),
    [
        # Thresholds exist only for another checkpoint.
        ({"TUAS": {"SG_TO_MY": MADEUP_THRESHOLDS}}, "no_thresholds"),
        # Thresholds exist only for the other direction.
        ({"WOODLANDS": {"MY_TO_SG": MADEUP_THRESHOLDS}}, "no_thresholds"),
        # Not strictly increasing.
        ({"WOODLANDS": {"SG_TO_MY": [60.0, 40.0, 20.0]}}, "thresholds_invalid"),
        ({"WOODLANDS": {"SG_TO_MY": [20.0, 20.0, 60.0]}}, "thresholds_invalid"),
    ],
)
def test_missing_or_invalid_thresholds_give_no_level_and_say_why(
    client: TestClient,
    db_session: Session,
    traffic_api: FastAPI,
    madeup_thresholds: dict[str, Any],
    expected_reason: str,
) -> None:
    """T-A-05 (API-8, LEVEL-2): no thresholds for the pair, or not increasing -> no level."""
    detector = add_detector(db_session, madeup_scoring_hyperparameters(madeup_thresholds))
    add_row(db_session, add_region(db_session, "2701"), detector, FRESH, score=30.0)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["congestion_score"] == pytest.approx(30.0)
    assert woodlands["congestion_level"] is None
    assert woodlands["level_is_provisional"] is False
    assert woodlands["level_unavailable_reason"] == expected_reason
    assert woodlands["thresholds_version"] is None


@pytest.mark.db
def test_a_scoring_block_that_cannot_be_read_gives_thresholds_invalid(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """API-8: a ScoringFormatError (the made-up block lacks "weights") -> thresholds_invalid."""
    madeup_hyperparameters = madeup_scoring_hyperparameters(
        {"WOODLANDS": {"SG_TO_MY": MADEUP_THRESHOLDS}}
    )
    del madeup_hyperparameters["scoring"]["weights"]
    detector = add_detector(db_session, madeup_hyperparameters)
    add_row(db_session, add_region(db_session, "2701"), detector, FRESH, score=30.0)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["congestion_level"] is None
    assert woodlands["level_unavailable_reason"] == "thresholds_invalid"


@pytest.mark.db
def test_rows_of_two_detector_versions_give_no_level_and_no_version(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-05 (API-8, API-15a, COMB-3): mixed versions -> mixed_detector_versions, version
    None, but the summed counts still say "provisional" and name both versions' accuracy."""
    madeup_hyperparameters = madeup_scoring_hyperparameters(
        {"WOODLANDS": {"SG_TO_MY": MADEUP_THRESHOLDS}}
    )
    first = add_detector(db_session, madeup_hyperparameters)
    second = add_detector(db_session, madeup_hyperparameters)
    versions = {first.version, second.version}
    add_row(db_session, add_region(db_session, "2701"), first, FRESH, score=30.0)
    add_row(db_session, add_region(db_session, "2702"), second, FRESH, score=50.0)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["counts"]["total"] == 10
    assert woodlands["congestion_level"] is None
    assert woodlands["level_unavailable_reason"] == "mixed_detector_versions"
    assert woodlands["thresholds_version"] is None
    assert woodlands["detector_version"] is None
    # API-15a: counts of provisional detectors never look like measured figures.
    assert woodlands["detector_status"] == "provisional"
    # The versions in ascending id order (the first one was inserted first).
    assert first.id < second.id
    assert woodlands["detector_accuracy"] == (
        f"mixed detector versions: {first.version}: {PROVISIONAL_ACCURACY}; "
        f"{second.version}: {PROVISIONAL_ACCURACY}"
    )
    # Each reading still names its own version.
    assert {reading["detector_version"] for reading in woodlands["regions"]} == versions


@pytest.mark.db
@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (("final", "final"), "final"),
        (("final", "provisional"), "provisional"),
        (("final", None), "provisional"),
    ],
)
def test_mixed_versions_are_final_only_when_every_version_is_final(
    client: TestClient,
    db_session: Session,
    traffic_api: FastAPI,
    statuses: tuple[str | None, str | None],
    expected: str,
) -> None:
    """API-15a (R5-5): with rows of two versions, detector_status is "final" only when both
    are final; an unknown status counts as provisional. Made-up versions and rows."""
    first = add_detector(
        db_session, madeup_selection_hyperparameters(status=statuses[0], accuracy="madeup one")
    )
    second = add_detector(
        db_session, madeup_selection_hyperparameters(status=statuses[1], accuracy="madeup two")
    )
    add_row(db_session, add_region(db_session, "2701"), first, FRESH, score=30.0)
    add_row(db_session, add_region(db_session, "2702"), second, FRESH, score=50.0)
    db_session.commit()

    woodlands = block(get_current(client), "WOODLANDS", "SG_TO_MY")

    assert woodlands["status"] == "ok"
    assert woodlands["detector_version"] is None
    assert woodlands["detector_status"] == expected
    accuracy = woodlands["detector_accuracy"]
    assert accuracy.startswith("mixed detector versions: ")
    assert f"{first.version}: madeup one" in accuracy
    assert f"{second.version}: madeup two" in accuracy


@pytest.mark.db
def test_one_row_without_a_score_gives_no_score_and_no_level(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """COMB-2, API-9: the score is the mean only when EVERY row has one."""
    detector = add_detector(
        db_session, madeup_scoring_hyperparameters({"WOODLANDS": {"SG_TO_MY": MADEUP_THRESHOLDS}})
    )
    add_row(db_session, add_region(db_session, "2701"), detector, FRESH, score=30.0)
    add_row(db_session, add_region(db_session, "2702"), detector, FRESH, score=None)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["congestion_score"] is None
    assert woodlands["congestion_level"] is None
    assert woodlands["level_unavailable_reason"] == "score_not_available"


# ---------------------------------------------------------------------
# T-A-06: the paired estimate of the checkpoints without cameras
# ---------------------------------------------------------------------
@pytest.mark.db
def test_jb_ciq_copies_the_level_of_woodlands_in_the_same_direction_and_never_its_counts(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-06 (API-10): level, provisional flag, thresholds version and observed_to; LOW."""
    detector = add_detector(
        db_session, madeup_scoring_hyperparameters({"WOODLANDS": {"SG_TO_MY": MADEUP_THRESHOLDS}})
    )
    version = detector.version
    add_row(
        db_session, add_region(db_session, "2701"), detector, NOW - timedelta(minutes=3), score=30.0
    )
    add_row(db_session, add_region(db_session, "2702"), detector, FRESH, score=50.0)
    db_session.commit()

    # Rule (contract API-10): the paired checkpoint's level, labelled as a paired estimate.
    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["congestion_level"] == "MODERATE"
    outbound = block(body, "JB_CIQ", "SG_TO_MY")
    assert outbound["status"] == "no_camera"
    assert outbound["paired_estimate"] == {
        "basis": "paired_estimate",
        "source_checkpoint": "WOODLANDS",
        "congestion_level": "MODERATE",
        "level_is_provisional": True,
        "level_unavailable_reason": None,
        "thresholds_version": f"detector/{version}",
        "observed_to": "2026-11-15T05:58:00Z",
        "confidence": "LOW",
    }
    # No count, no figure and no reading of Woodlands under JB_CIQ.
    assert_no_figures(outbound)
    assert outbound["regions"] == []
    assert outbound["regions_confirmed"] == 0
    assert outbound["regions_reporting"] == 0
    assert outbound["congestion_level"] is None
    assert outbound["level_is_provisional"] is False
    assert outbound["level_unavailable_reason"] == "no_camera"
    assert outbound["detector_version"] is None
    assert outbound["observed_to"] is None
    # The other direction copies the other direction of Woodlands.
    inbound = block(body, "JB_CIQ", "MY_TO_SG")
    assert inbound["paired_estimate"]["congestion_level"] is None
    assert inbound["paired_estimate"]["level_unavailable_reason"] == "no_confirmed_region"
    # GET /traffic/JB_CIQ gives the same block.
    single = client.get(checkpoint_url("JB_CIQ"))
    assert single.status_code == 200, single.text
    assert single.json()["checkpoint"] == checkpoint_of(body, "JB_CIQ")


@pytest.mark.db
def test_second_link_copies_the_reason_of_tuas_when_tuas_has_no_level(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-06 (API-9, API-10): Tuas complete without a score -> SECOND_LINK says why, no count."""
    detector = add_detector(db_session)
    add_row(db_session, add_region(db_session, "4703"), detector, FRESH)
    db_session.commit()

    body = get_current(client)

    assert block(body, "TUAS", "SG_TO_MY")["status"] == "ok"
    outbound = block(body, "SECOND_LINK", "SG_TO_MY")
    assert outbound["paired_estimate"] == {
        "basis": "paired_estimate",
        "source_checkpoint": "TUAS",
        "congestion_level": None,
        "level_is_provisional": False,
        "level_unavailable_reason": "score_not_available",
        "thresholds_version": None,
        "observed_to": "2026-11-15T05:58:00Z",
        "confidence": "LOW",
    }
    assert_no_figures(outbound)
    assert outbound["regions"] == []
    assert "counts" not in outbound["paired_estimate"]


# ---------------------------------------------------------------------
# T-A-07: saturation
# ---------------------------------------------------------------------
@pytest.mark.db
def test_one_saturated_region_makes_the_counts_a_lower_bound(
    client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-07 (API-7, COMB-2): counts_are_lower_bound true; saturated_fraction 1 of 2."""
    detector = add_detector(db_session)
    add_row(
        db_session,
        add_region(db_session, "2701", name="madeup_full"),
        detector,
        FRESH,
        saturated=True,
    )
    add_row(db_session, add_region(db_session, "2702", name="madeup_free"), detector, FRESH)
    db_session.commit()

    body = get_current(client)

    woodlands = block(body, "WOODLANDS", "SG_TO_MY")
    assert woodlands["status"] == "ok"
    assert woodlands["counts_are_lower_bound"] is True
    assert woodlands["saturated_fraction"] == pytest.approx(0.5)
    by_name = {reading["region_name"]: reading for reading in woodlands["regions"]}
    assert by_name["madeup_full"]["is_saturated"] is True
    assert by_name["madeup_free"]["is_saturated"] is False


# ---------------------------------------------------------------------
# T-A-08: one checkpoint, unknown codes, the word "current"
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("code", ["WOODLANDS", "TUAS", "SECOND_LINK"])
def test_one_checkpoint_equals_its_element_of_current(
    client: TestClient, db_session: Session, traffic_api: FastAPI, code: str
) -> None:
    """T-A-08 (API-4, 13.4): GET /traffic/{code} gives the same block as /traffic/current."""
    detector = add_detector(db_session)
    add_row(db_session, add_region(db_session, "2701"), detector, FRESH)
    add_region(db_session, "2702", confirmed=False)
    add_row(db_session, add_region(db_session, "4703", direction="MY_TO_SG"), detector, FRESH)
    db_session.commit()

    current = get_current(client)
    single = client.get(checkpoint_url(code))

    assert single.status_code == 200, single.text
    body = single.json()
    assert set(body) == {
        "retrieved_at",
        "max_age_seconds",
        "data_source",
        "checkpoint",
        "level_rule",
    }
    assert moment(body["retrieved_at"]) == NOW
    assert body["max_age_seconds"] == MAX_AGE_SECONDS
    assert body["data_source"] == "real"
    assert body["checkpoint"] == checkpoint_of(current, code)


@pytest.mark.db
@pytest.mark.parametrize("unknown_code", ["NOWHERE", "WOODLANDS2", "JB"])
def test_a_well_formed_code_that_no_checkpoint_has_is_a_404(
    client: TestClient, traffic_api: FastAPI, unknown_code: str
) -> None:
    """T-A-08 (API-12): an unknown checkpoint code -> 404 not_found."""
    response = client.get(checkpoint_url(unknown_code))

    assert_error(response, 404, "not_found")


@pytest.mark.db
def test_the_word_current_is_the_list_and_not_a_checkpoint(
    client: TestClient, traffic_api: FastAPI
) -> None:
    """T-A-08, T-A-33 (API-2): /traffic/current answers the list, not a 422; woodlands is 422."""
    listed = client.get(current_url())
    lower_case = client.get(checkpoint_url("woodlands"))

    assert listed.status_code == 200, listed.text
    assert len(listed.json()["checkpoints"]) == 4
    assert_error(lower_case, 422, "validation_error")


# ---------------------------------------------------------------------
# T-A-09: times
# ---------------------------------------------------------------------
@pytest.mark.db
def test_every_time_in_the_answers_is_utc_and_retrieved_at_is_the_request_time(
    api_app: FastAPI, client: TestClient, db_session: Session, traffic_api: FastAPI
) -> None:
    """T-A-09 (API-11): every datetime has an offset, and it is UTC; retrieved_at is now.

    The request time is handed over in Singapore time (+08:00): the answer
    gives the same instant in UTC.
    """
    detector = add_detector(
        db_session, madeup_scoring_hyperparameters({"WOODLANDS": {"SG_TO_MY": MADEUP_THRESHOLDS}})
    )
    add_row(db_session, add_region(db_session, "2701"), detector, FRESH, score=30.0)
    add_row(db_session, add_region(db_session, "4703"), detector, FRESH)
    db_session.commit()
    singapore = timezone(timedelta(hours=8))
    api_app.dependency_overrides[get_now] = lambda: NOW.astimezone(singapore)

    current = get_current(client)
    single = client.get(checkpoint_url("JB_CIQ"))

    assert single.status_code == 200, single.text
    # /current: retrieved_at; observed_from, observed_to and one observed_at for
    # WOODLANDS and for TUAS (SG_TO_MY); observed_to of the two paired estimates.
    # /traffic/JB_CIQ: retrieved_at and the observed_to of its SG_TO_MY estimate.
    for body, expected_count in ((current, 9), (single.json(), 2)):
        assert body["retrieved_at"] == "2026-11-15T06:00:00Z"
        present = [value for value in datetime_values(body) if value is not None]
        assert len(present) == expected_count
        for value in present:
            moment(value)
