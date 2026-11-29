"""Fixtures and helpers for the Phase 6 tests (dataset and ground truth).

conftest.py imports the two fixtures of this file (observation_client and
no_synthetic_left) in one marked block, which is what makes pytest find them.
Test modules import only the HELPER FUNCTIONS and constants from here, for
example "from tests.ground_truth_fixtures import FIXED_NOW, wait_body". They
never import a fixture: a test names it as an argument, or uses
@pytest.mark.usefixtures("no_synthetic_left").

Made-up inputs (contract TST6-2)
--------------------------------
Every helper whose name starts with madeup_ (and insert_madeup_...) writes
MADE-UP test inputs: detector versions, regions, traffic records, weather rows
and labels invented for a test. They exist only inside the rolled-back test
transaction. A made-up label is a test input, never a label of the project.

Why this file imports so little at its top
------------------------------------------
conftest.py imports this file while pytest starts. An import error here would
stop the collection of EVERY test. So the top imports only the standard
library, pytest, httpx, sqlalchemy and modules that exist since Phases 2 to 5.
Every app.dataset, app.demo and app.services module is imported INSIDE the
helper that needs it.
"""

import hashlib
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any, Final

import httpx
import pytest
from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.models import CameraRegion, TrafficImage, TrafficRecord, WaitObservation, WeatherRecord
from app.repositories import provenance as provenance_repo
from tests import factories
from tests.api_fixtures import ApiUser, api_url
from tests.collection_fixtures import use_api_settings
from tests.cv_fixtures import make_detector_version, provisional_hyperparameters

if TYPE_CHECKING:
    # Only for type hints: app.dataset is written later than this file, and the
    # contract keeps fastapi out of this module's own imports (14.2).
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.dataset.build import BuildRequest

# 14:00 Singapore time on Thursday 19 November 2026: the fixed "now" of the API tests.
FIXED_NOW: Final[datetime] = datetime(2026, 11, 19, 6, 0, tzinfo=UTC)
# A made-up build range start (made-up test input).
MADEUP_START_DATE: Final[date] = date(2026, 9, 1)
MADEUP_TODAY: Final[date] = date(2026, 11, 19)

# The width of one camera bucket in seconds (dataset_rules.BUCKET_SECONDS).
_BUCKET_SECONDS: Final[int] = 300
# A new frame is fetched 30 seconds after it was captured (the live pattern).
_FRAME_FETCH_DELAY_SECONDS: Final[int] = 30
# A live weather row is fetched 720 seconds after its valid time (facts, data 3).
_WEATHER_FETCH_DELAY_SECONDS: Final[int] = 720
_SYNTHETIC_LEFT_MESSAGE: Final[str] = "synthetic rows left in causeway_traffic_test"


# ---------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------
def make_observation_settings(**overrides: Any) -> Settings:
    """Settings of a test API with observation entry OPEN (TST6-10).

    No .env file is read; overrides replace single values, for example
    make_observation_settings(obs_entry_enabled=False).
    """
    values: dict[str, Any] = {"app_env": "test", "obs_entry_enabled": True}
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def make_demo_api_settings(**overrides: Any) -> Settings:
    """Settings of an API in demonstration mode (database_mode "demo"); no .env file read."""
    values: dict[str, Any] = {"app_env": "development", "demo_mode": True}
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


# ---------------------------------------------------------------------
# Fixtures (registered in conftest.py)
# ---------------------------------------------------------------------
@pytest.fixture
def observation_client(api_app: "FastAPI", client: "TestClient") -> Iterator["TestClient"]:
    """A test client whose API has observation entry open and whose clock is FIXED_NOW.

    Accounts for it are made with make_access_user only (TST6-9): a token
    issued through the API at FIXED_NOW would already be expired.
    """
    use_api_settings(api_app, make_observation_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: FIXED_NOW
    try:
        yield client
    finally:
        api_app.dependency_overrides.pop(deps.get_now, None)


@pytest.fixture
def no_synthetic_left(db_engine: Engine) -> Iterator[None]:
    """After the test (and after db_session rolled back) no synthetic row may be left.

    Used only as @pytest.mark.usefixtures("no_synthetic_left"): such a fixture
    is set up before the test's own fixtures, so its teardown runs after the
    rollback of db_session. It looks on a NEW connection (contract TST6-3).
    """
    yield
    with db_engine.connect() as connection:
        session = Session(bind=connection)
        try:
            counts = provenance_repo.count_synthetic_markers(session)
        finally:
            session.close()
            connection.rollback()
    if any(value != 0 for value in counts.values()):
        pytest.fail(f"{_SYNTHETIC_LEFT_MESSAGE}: {counts}")


# ---------------------------------------------------------------------
# Request bodies and calls of the observation API
# ---------------------------------------------------------------------
def wait_body(
    *,
    checkpoint: str = "WOODLANDS",
    direction: str = "SG_TO_MY",
    travel_mode: str = "car",
    observed_at: datetime,
    cleared_at: datetime | None = None,
    wait_minutes: float | str | None = None,
) -> dict[str, Any]:
    """The JSON body of POST /observations. Keys left as None are not sent."""
    body: dict[str, Any] = {
        "checkpoint": checkpoint,
        "direction": direction,
        "travel_mode": travel_mode,
        "observed_at": observed_at.isoformat(),
    }
    if cleared_at is not None:
        body["cleared_at"] = cleared_at.isoformat()
    if wait_minutes is not None:
        body["wait_minutes"] = wait_minutes
    return body


def count_body(
    *,
    checkpoint: str = "WOODLANDS",
    direction: str = "SG_TO_MY",
    travel_mode: str = "car",
    observed_at: datetime,
    period_seconds: int = 600,
    vehicles_counted: int = 42,
    lanes_open: int | None = None,
) -> dict[str, Any]:
    """The JSON body of POST /observations/throughput. lanes_open None is not sent."""
    body: dict[str, Any] = {
        "checkpoint": checkpoint,
        "direction": direction,
        "travel_mode": travel_mode,
        "observed_at": observed_at.isoformat(),
        "period_seconds": period_seconds,
        "vehicles_counted": vehicles_counted,
    }
    if lanes_open is not None:
        body["lanes_open"] = lanes_open
    return body


def post_wait(client: "TestClient", user: ApiUser, body: dict[str, Any]) -> httpx.Response:
    """POST /observations as this user."""
    return client.post(api_url("/observations"), json=body, headers=user.headers)


def post_count(client: "TestClient", user: ApiUser, body: dict[str, Any]) -> httpx.Response:
    """POST /observations/throughput as this user."""
    return client.post(api_url("/observations/throughput"), json=body, headers=user.headers)


def review(
    client: "TestClient",
    admin: ApiUser,
    observation_id: int,
    *,
    decision: str,
    cause: str | None = None,
    note: str = "made-up review note",
) -> httpx.Response:
    """PATCH /observations/{id}/review as this admin. cause None is not sent."""
    body: dict[str, Any] = {"decision": decision, "note": note}
    if cause is not None:
        body["cause"] = cause
    return client.patch(
        api_url(f"/observations/{observation_id}/review"), json=body, headers=admin.headers
    )


# ---------------------------------------------------------------------
# Made-up rows in the test database (all inside the rolled-back transaction)
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class MadeupValues:
    """The made-up feature values of one traffic record (made-up test input)."""

    car: int
    motorcycle: int = 0
    bus: int = 0
    heavy: int = 0
    density: float = 0.1
    spacing: float | None = None
    saturated: bool = False
    confidence: float | None = 0.6


def madeup_detector_version(
    session: Session,
    *,
    version: str,
    detection_changes: Mapping[str, Any] | None = None,
    scoring: dict[str, Any] | None = None,
    active: bool = False,
) -> int:
    """Insert a MADE-UP detector version and flush; return its id.

    The hyperparameters are provisional_hyperparameters(); detection_changes
    alter its "detection" object (a second configuration) and scoring adds a
    made-up scoring block.
    """
    hyperparameters = provisional_hyperparameters()
    if detection_changes is not None:
        hyperparameters["detection"].update(dict(detection_changes))
    if scoring is not None:
        hyperparameters["scoring"] = scoring
    row = make_detector_version(
        session, active=active, version=version, hyperparameters=hyperparameters
    )
    return int(row.id)


def madeup_confirmed_region(
    session: Session, *, camera: str, name: str, direction: str
) -> CameraRegion:
    """Insert a MADE-UP confirmed, active region on this seeded camera and flush.

    The region is evidence for the checkpoint its camera stands at.
    """
    camera_row = factories.get_camera(session, camera)
    return factories.make_camera_region(
        session,
        camera_id=camera_row.id,
        name=name,
        direction=direction,
        is_confirmed=True,
        is_active=True,
    )


def _madeup_frame_values(
    camera_id: int, captured_at: datetime, width: int, height: int
) -> dict[str, Any]:
    """The columns of one made-up processed frame (no file is held)."""
    key = f"madeup-{camera_id}-{captured_at.isoformat()}"
    return {
        "camera_id": camera_id,
        "captured_at": captured_at,
        "fetched_at": captured_at + timedelta(seconds=_FRAME_FETCH_DELAY_SECONDS),
        "source_url": f"https://example.com/madeup/{camera_id}/{int(captured_at.timestamp())}.jpg",
        "storage_path": None,
        # MD5 only makes 32 lower-case hex characters here (not used for security).
        "content_md5": hashlib.md5(key.encode("ascii"), usedforsecurity=False).hexdigest(),
        "width": width,
        "height": height,
        "file_size_bytes": 150_000,
        "status": "processed",
    }


def insert_madeup_series(
    session: Session,
    *,
    region: CameraRegion,
    version_id: int,
    start: datetime,
    n_buckets: int,
    values: Callable[[int], MadeupValues],
    skip: Collection[int] = (),
    offset_seconds: int = 10,
    width: int = 1920,
    height: int = 1080,
    created_at: datetime | None = None,
    descending: bool = False,
) -> int:
    """Insert a MADE-UP series of real-shaped traffic records; return how many were inserted.

    For each bucket index i not in skip, the frame of the region's camera
    captured at start + i*300 + offset_seconds is got or created (a new frame
    is "processed" and fetched 30 s after capture), then one traffic_records
    row of this region and detector version is added to it. A second call
    for another region of the same camera, or another version, adds records
    to the SAME frames. created_at is written when given, else the server
    default is used. descending=True inserts the latest bucket first, so the
    ids run against time (still two statements). Nothing is committed.
    """
    camera_id = int(region.camera_id)
    indexes = [index for index in range(n_buckets) if index not in set(skip)]
    if descending:
        indexes.reverse()
    if not indexes:
        return 0
    times = {
        index: start + timedelta(seconds=index * _BUCKET_SECONDS + offset_seconds)
        for index in indexes
    }

    frame_table = TrafficImage.__table__
    frame_insert = pg_insert(frame_table).on_conflict_do_nothing(
        index_elements=["camera_id", "captured_at"]
    )
    session.execute(
        frame_insert,
        [_madeup_frame_values(camera_id, moment, width, height) for moment in times.values()],
    )
    frame_rows = session.execute(
        select(TrafficImage.id, TrafficImage.captured_at).where(
            TrafficImage.camera_id == camera_id,
            TrafficImage.captured_at.in_(list(times.values())),
        )
    ).all()
    frame_ids = {captured_at: int(frame_id) for frame_id, captured_at in frame_rows}

    records: list[dict[str, Any]] = []
    for index in indexes:
        moment = times[index]
        madeup = values(index)
        record: dict[str, Any] = {
            "image_id": frame_ids[moment],
            "camera_region_id": int(region.id),
            "location_id": int(region.location_id),
            "direction": region.direction,
            "observed_at": moment,
            "car_count": madeup.car,
            "motorcycle_count": madeup.motorcycle,
            "bus_count": madeup.bus,
            "heavy_vehicle_count": madeup.heavy,
            "total_vehicle_count": madeup.car + madeup.motorcycle + madeup.bus + madeup.heavy,
            "vehicle_density": madeup.density,
            "median_spacing": madeup.spacing,
            "is_saturated": madeup.saturated,
            "mean_detection_confidence": madeup.confidence,
            "detector_model_version_id": version_id,
            "data_source": "real",
        }
        if created_at is not None:
            record["created_at"] = created_at
        records.append(record)
    session.execute(pg_insert(TrafficRecord.__table__), records)
    return len(records)


def insert_madeup_weather(
    session: Session,
    *,
    area: str,
    start: datetime,
    count: int,
    interval_seconds: int = 900,
    rainfall_mm: float = 0.0,
) -> None:
    """Insert `count` MADE-UP live weather rows of this area, interval_seconds apart.

    valid_at = start + k * interval_seconds; fetched_at = valid_at + 720 s (the
    live pattern). The other values are fixed made-up numbers.
    """
    rows = []
    for k in range(count):
        valid_at = start + timedelta(seconds=k * interval_seconds)
        rows.append(
            {
                "area_code": area,
                "valid_at": valid_at,
                "interval_seconds": interval_seconds,
                "temperature_c": 28.5,
                "rainfall_mm": rainfall_mm,
                "precipitation_mm": rainfall_mm,
                "relative_humidity_pct": 80.0,
                "wind_speed_kmh": 10.0,
                "weather_code": 3,
                "source": "open_meteo",
                "fetched_at": valid_at + timedelta(seconds=_WEATHER_FETCH_DELAY_SECONDS),
            }
        )
    if rows:
        session.execute(pg_insert(WeatherRecord.__table__), rows)


def madeup_label(
    session: Session,
    *,
    location_code: str,
    direction: str,
    travel_mode: str,
    observed_at: datetime,
    wait_minutes: float,
    source: str = "field_timing",
    quality_status: str = "accepted",
    created_at: datetime | None = None,
) -> WaitObservation:
    """Insert one MADE-UP waiting-time row and flush (a test input, never a project label).

    A field timing gets cleared_at = observed_at + wait_minutes and a new
    field_surveyor; a user report gets a new user; a synthetic row gets no
    user. A rejected row gets reviewed_at one hour after observed_at, as the
    database requires. Without created_at the database default (the time of
    the transaction) is used.
    """
    minutes = Decimal(str(wait_minutes)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    overrides: dict[str, Any] = {
        "location_id": factories.get_location(session, location_code).id,
        "direction": direction,
        "travel_mode": travel_mode,
        "observed_at": observed_at,
        "wait_minutes": minutes,
        "source": source,
        "quality_status": quality_status,
    }
    if source == "field_timing":
        overrides["cleared_at"] = observed_at + timedelta(minutes=float(minutes))
    if quality_status == "rejected" and source != "synthetic":
        overrides["reviewed_at"] = observed_at + timedelta(hours=1)
    if created_at is not None:
        overrides["created_at"] = created_at
    return factories.make_wait_observation(session, **overrides)


def madeup_build_request(**overrides: Any) -> "BuildRequest":
    """A MADE-UP BuildRequest over one week from MADEUP_START_DATE (small minimums)."""
    from app.dataset.build import BuildRequest  # here: written after this file

    values: dict[str, Any] = {
        "name": "madeup_set",
        "start_date": MADEUP_START_DATE,
        "end_date": MADEUP_START_DATE + timedelta(days=7),
        "min_region_rows": 100,
        "min_threshold_buckets": 100,
    }
    values.update(overrides)
    return BuildRequest(**values)
