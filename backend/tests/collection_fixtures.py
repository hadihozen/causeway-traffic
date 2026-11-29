"""Fixtures and helpers for the collector tests (Phase 4).

conftest.py imports the fixtures of this file in one marked block at its end,
which is what makes pytest find them. Test modules import the HELPER
FUNCTIONS and the constants from here, for example

    from tests.collection_fixtures import FAKE_LTA_KEY, load_fixture_json

They never import a fixture: a test just names it as an argument.

The "collector" is the worker process that fetches camera images, weather
and holidays. Its tests never use the network, never sleep and never write
into the real image folder. This file gives them what they need for that:

- real saved answers of the sources (tests/fixtures/external),
- settings that do not depend on the owner's .env or on the PowerShell window,
- a session factory tied to the test's own database transaction,
- a clock that only moves when a test moves it.

How collector code under test is tied to the test database
----------------------------------------------------------
The Phase 2 fixture "db_session" works on ONE connection inside an outer
transaction that is rolled back after the test. The fixture "worker_sessions"
hands collector code NEW sessions on that same connection. So what the code
commits is seen by the test, and all of it is removed after the test.

Rules for a test that uses "worker_sessions" (contract TST-4):

1. Arrange, commit, act, look. After inserting rows through db_session call
   db_session.commit() BEFORE calling the code. Afterwards call
   db_session.expire_all() and read through db_session.
2. Never call db_session.rollback() after the code ran.
3. No session from worker_sessions may be open while db_session is used.
4. Never pass the Phase 3 fixture "session_factory" to collector code. It has
   the same name as the parameter of every collector function, but it is
   READ-ONLY. Use it only to look at rows afterwards.

Why this file imports so little at its top
------------------------------------------
conftest.py imports this file while pytest starts. An import error here would
stop the collection of EVERY test. So the top imports only the standard
library, pytest, httpx, sqlalchemy, app.core.config, app.models and
tests.factories. Every Phase 4 module (app.services.http_client,
app.workers.jobs, ...) and PIL are imported INSIDE the fixture or helper that
needs them. A broken Phase 4 module then fails only the tests that use it.
For the same reason this file must not import tests.conftest.
"""

import copy
import io
import json
import os
import shutil
from collections.abc import Callable, Collection, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import ApiCollectionLog, Camera
from tests import factories

if TYPE_CHECKING:
    # Only for the type hints below. Nothing of these is imported when the
    # tests run, so a broken Phase 4 module cannot stop the collection.
    from fastapi import FastAPI

    from app.workers.jobs import JobContext

# ---------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------
# The folder of the real saved answers. Its README.md says where each came from.
FIXTURE_DIR: Path = Path(__file__).parent / "fixtures" / "external"

# Obviously fake keys (contract TST-11). They are not secrets.
FAKE_LTA_KEY: str = "test-lta-key-not-real"
FAKE_DATAGOV_KEY: str = "test-datagov-key-not-real"

# The one real frame file: camera 4713 of the live list.
SAMPLE_FRAME_MD5: str = "bb614aea5bf332379547c73353870167"
SAMPLE_FRAME_CAMERA: str = "4713"

# When datagovsg_traffic_images_live.json was fetched (README of the folder).
LIVE_FIXTURE_FETCHED_AT: datetime = datetime(2026, 11, 14, 17, 43, 28, tzinfo=UTC)

# The marks of a live test module (contract TST-8): the "live" marker, and a
# skip unless RUN_LIVE_TESTS is exactly 1. A live test really calls a source.
LIVE_MARKS: list[pytest.MarkDecorator] = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RUN_LIVE_TESTS") != "1",
        reason="live test: set RUN_LIVE_TESTS=1 and run with -m live",
    ),
]

# The placeholder text of the plan's own example (plan 2.2). It is not a key.
PLACEHOLDER_ACCOUNT_KEY: str = "not-a-real-key"

# The variables the collector reads. The settings fixtures remove exactly these
# from the environment (TST-9). APP_ENV, DEMO_MODE and the database URLs are
# NOT in the list: conftest.py needs them to keep the run on the test database.
COLLECTOR_ENV_NAMES: tuple[str, ...] = (
    "LTA_ACCOUNT_KEY",
    "DATA_GOV_SG_API_KEY",
    "TRAFFIC_IMAGE_SOURCE",
    "COLLECTION_INTERVAL_SECONDS",
    "WEATHER_INTERVAL_SECONDS",
    "HOLIDAY_SYNC_HOUR_UTC",
    "HTTP_TIMEOUT_SECONDS",
    "HTTP_MAX_RETRIES",
    "IMAGE_STORAGE_DIR",
    "IMAGE_RETENTION_HOURS",
    "HTTP_USER_AGENT",
    "NAGER_API_VERSION",
    "IMAGE_DOWNLOAD_HOSTS",
    "IMAGE_MAX_BYTES",
    "IMAGE_MAX_PIXELS",
    "BACKFILL_START_DATE",
    "BACKFILL_PAUSE_SECONDS",
    "HEALTH_IMAGES_STALE_SECONDS",
    "HEALTH_WEATHER_STALE_SECONDS",
    "HEALTH_HOLIDAYS_STALE_SECONDS",
)

# NOT a recorded answer. No DataMall key exists, so nobody has seen a real
# success body. The envelope key and every ImageLink are placeholders (TST-2):
# "unverified_list_key" is not an OData key and ".invalid" is a reserved domain
# that can never be a real host. Only the four field names are documented.
# Camera ids and coordinates: database/seed.sql.
UNVERIFIED_IMAGE_LINK: str = "https://unverified.invalid/frame.jpg"
UNVERIFIED_DATAMALL_BODY: dict[str, Any] = {
    "unverified_list_key": [
        {
            "CameraID": "2701",
            "Latitude": 1.447023728,
            "Longitude": 103.7716543,
            "ImageLink": UNVERIFIED_IMAGE_LINK,
        },
        {
            "CameraID": "2702",
            "Latitude": 1.445554109,
            "Longitude": 103.7683397,
            "ImageLink": UNVERIFIED_IMAGE_LINK,
        },
        {
            "CameraID": "2704",
            "Latitude": 1.429588536,
            "Longitude": 103.769311,
            "ImageLink": UNVERIFIED_IMAGE_LINK,
        },
        {
            "CameraID": "4703",
            "Latitude": 1.348697862,
            "Longitude": 103.6350413,
            "ImageLink": UNVERIFIED_IMAGE_LINK,
        },
        {
            "CameraID": "4712",
            "Latitude": 1.341244001,
            "Longitude": 103.6439134,
            "ImageLink": UNVERIFIED_IMAGE_LINK,
        },
        {
            "CameraID": "4713",
            "Latitude": 1.347645829,
            "Longitude": 103.6366955,
            "ImageLink": UNVERIFIED_IMAGE_LINK,
        },
    ]
}

# The URLs of the documented sources (docs/external_api_plan.md). Mocked
# routes use these real host names and paths (TST-1).
DATAGOVSG_LIST_URL: str = "https://api.data.gov.sg/v1/transport/traffic-images"
DATAMALL_LIST_URL: str = "https://datamall2.mytransport.sg/ltaodataservice/Traffic-Imagesv2"
OPEN_METEO_FORECAST_URL: str = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_ARCHIVE_URL: str = "https://archive-api.open-meteo.com/v1/archive"
NAGER_V3_URL_2026: str = "https://date.nager.at/api/v3/PublicHolidays/2026/SG"
NAGER_V4_URL_2026: str = "https://nagerholidays.com/api/v4/Holidays/SG/2026"

# The quality changed_sample_frame() saves the real frame at. Any value gives
# other bytes than the original file; 70 is an ordinary JPEG quality.
_CHANGED_FRAME_QUALITY: int = 70


# ---------------------------------------------------------------------
# Helper functions (imported by the test modules)
# ---------------------------------------------------------------------
def load_fixture_text(name: str) -> str:
    """Return the text of one fixture file, read as UTF-8."""
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


def load_fixture_json(name: str) -> Any:
    """Return the parsed JSON of one fixture file.

    Each call reads the file again, so the result is a fresh object: a test
    may change it (a "broken_" or "changed_" variant) without touching the
    next test.
    """
    return json.loads(load_fixture_text(name))


def load_fixture_bytes(name: str) -> bytes:
    """Return the bytes of one fixture file exactly as they are on disk."""
    return (FIXTURE_DIR / name).read_bytes()


def response_from_record(name: str) -> httpx.Response:
    """Build the answer of a "response record" fixture (status and body_text).

    A response record is a small JSON file that describes an answer whose body
    is empty or plain text (README of the fixtures folder). The content-type
    of the record is passed on when the record holds one.
    """
    record = load_fixture_json(name)
    headers: dict[str, str] = {}
    content_type = record.get("headers", {}).get("content-type")
    if content_type:
        headers["content-type"] = content_type
    return httpx.Response(
        record["status"],
        content=record["body_text"].encode("utf-8"),
        headers=headers,
    )


def sample_frame_bytes() -> bytes:
    """Return the real frame of camera 4713 (sample_frame.jpg), byte for byte."""
    return load_fixture_bytes("sample_frame.jpg")


def changed_sample_frame() -> bytes:
    """Return a deliberately changed variant of the real frame.

    It is the same picture saved again by Pillow at another quality: a valid
    1920 x 1080 JPEG with another MD5. It exists in memory only and is never
    saved as a fixture file. Hold the result in a variable named changed_...
    """
    from PIL import Image  # here, not at the top: see the module docstring

    with Image.open(io.BytesIO(sample_frame_bytes())) as picture:
        picture.load()
        buffer = io.BytesIO()
        picture.save(buffer, format="JPEG", quality=_CHANGED_FRAME_QUALITY)
    return buffer.getvalue()


def cameras_of(list_payload: Any) -> list[dict[str, Any]]:
    """Return the camera objects of a data.gov.sg list answer: items[0]["cameras"]."""
    return list_payload["items"][0]["cameras"]


def camera_object(list_payload: Any, camera_id: str) -> dict[str, Any]:
    """Return the object of one camera in a data.gov.sg list answer.

    Raises KeyError when the answer does not hold that camera, so a test that
    names a wrong id fails here and not somewhere later.
    """
    for camera in cameras_of(list_payload):
        if camera.get("camera_id") == camera_id:
            return camera
    raise KeyError(f"camera {camera_id} is not in this list answer")


def without_image_metadata(list_payload: Any) -> Any:
    """Return a changed copy of a list answer with every image_metadata removed.

    This is a changed variant, not a shape any source was seen to send: hold
    the result in a variable named changed_... The payload given is left as
    it was.
    """
    changed = copy.deepcopy(list_payload)
    for camera in cameras_of(changed):
        camera.pop("image_metadata", None)
    return changed


def require_live_run(config: pytest.Config) -> None:
    """Skip the calling test unless this run was started with exactly -m live (TST-8).

    A live test calls a real source. "-m 'not db'" replaces the "-m 'not
    live'" of pyproject.toml and would select the live tests, so the marker
    alone is not a safe guard. This check is the third guard.
    """
    expression = config.getoption("markexpr") or ""
    if expression.strip() != "live":
        pytest.skip("live test: the -m expression of this run is not exactly 'live'")


def failing_sessions(
    inner: Callable[[], Session], *, fail_on_calls: Collection[int]
) -> Callable[[], Session]:
    """Return a session factory that fails on the listed calls (TST-15 d).

    Call number 1 is the first call. On a listed number the factory raises
    sqlalchemy.exc.OperationalError, which is what a lost database connection
    looks like. On every other call it returns inner(). The error text is a
    fixed sentence: it holds no statement and no parameter.
    """
    wanted = frozenset(fail_on_calls)
    calls = 0

    def factory() -> Session:
        nonlocal calls
        calls += 1
        if calls in wanted:
            raise OperationalError(
                "failing_sessions test helper",
                None,
                RuntimeError("injected by failing_sessions: the session could not be opened"),
            )
        return inner()

    return factory


def only_cameras(session: Session, *camera_ids: str) -> None:
    """Set is_active=false on every other camera and flush.

    "camera_ids" are the source ids ("2701", "4713"). The change lives inside
    the test's transaction, so the seed rows are back after the test.
    """
    session.execute(
        update(Camera)
        .where(Camera.source_camera_id.not_in(camera_ids))
        .values(is_active=False)
        .execution_options(synchronize_session=False)
    )
    session.flush()
    session.expire_all()


def closed_log(
    session: Session,
    *,
    source: str,
    job_name: str,
    status: str,
    started_at: datetime,
    finished_at: datetime | None = None,
    **columns: Any,
) -> ApiCollectionLog:
    """Insert a closed log row through factories.make_collection_log.

    finished_at defaults to started_at. Timestamps are given explicitly
    because now() is frozen inside a test (TST-6). The row is flushed, not
    committed.
    """
    return factories.make_collection_log(
        session,
        source=source,
        job_name=job_name,
        status=status,
        started_at=started_at,
        finished_at=finished_at if finished_at is not None else started_at,
        **columns,
    )


def count_rows(session: Session, model: type, *conditions: Any) -> int:
    """Return how many rows of a model match the conditions (all rows when none is given)."""
    statement = select(func.count()).select_from(model)
    for condition in conditions:
        statement = statement.where(condition)
    return session.execute(statement).scalar_one()


def use_api_settings(application: "FastAPI", settings: Settings) -> None:
    """Make the endpoints of this application read these settings.

    application.state.settings is what the SettingsDep dependency returns.
    """
    application.state.settings = settings


class FakeClock:
    """A clock that only moves when told to. Starts at LIVE_FIXTURE_FETCHED_AT.

    Pass its methods where collector code takes a clock or a wait:
    now=clock.now, monotonic=clock.monotonic, sleep=clock.sleep. No real time
    passes: sleep() only writes the wait down and moves the clock forward.
    """

    def __init__(self, start: datetime = LIVE_FIXTURE_FETCHED_AT) -> None:
        if start.tzinfo is None:
            raise ValueError("FakeClock needs a timezone-aware start")
        self._start: datetime = start.astimezone(UTC)
        self._elapsed: float = 0.0
        self.waits: list[float] = []

    def now(self) -> datetime:
        """Return the clock's time as a timezone-aware UTC datetime."""
        return self._start + timedelta(seconds=self._elapsed)

    def monotonic(self) -> float:
        """Return the seconds this clock was moved forward since it was made."""
        return self._elapsed

    def advance(self, seconds: float) -> None:
        """Move the clock forward by this many seconds."""
        if seconds < 0:
            raise ValueError("a FakeClock cannot go backwards")
        self._elapsed += float(seconds)

    def sleep(self, seconds: float) -> None:
        """Record the wait and move the clock forward by it. Waits for nothing."""
        self.waits.append(seconds)
        self.advance(max(0.0, seconds))


# ---------------------------------------------------------------------
# Fixtures (registered in conftest.py; all are made new for every test)
# ---------------------------------------------------------------------
def _remove_collector_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the collector's variables out of the process environment (TST-9).

    Upper and lower case, because the settings do not care about case. So a
    key or a source name set in the PowerShell window cannot change a result
    or reach a failing test's output. APP_ENV, DEMO_MODE and the database URLs
    are never removed.
    """
    for name in COLLECTOR_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def _base_collector_settings(storage_root: Path, **overrides: Any) -> Settings:
    """Build the collector settings of a test: no .env file, test mode, tmp storage."""
    values: dict[str, Any] = {
        "app_env": "test",
        "image_storage_dir": str(storage_root),
        "http_max_retries": 2,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture
def worker_sessions(db_session: Session) -> Iterator[Callable[[], Session]]:
    """A session factory for collector code, tied to this test's transaction.

    Each call returns a NEW Session on the test's connection, with
    "create_savepoint": the session does its work inside a savepoint, so its
    commit() is seen by db_session and removed by the outer rollback. That is
    only safe when one session is opened and closed before the next one works
    on the connection, which is how the collector uses its sessions (RUN-2).
    Every session made here is closed after the test.
    """
    connection = db_session.get_bind()
    made: list[Session] = []

    def make_session() -> Session:
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        made.append(session)
        return session

    yield make_session
    for session in reversed(made):
        session.close()


@pytest.fixture
def storage_root(tmp_path: Path) -> Path:
    """An empty image folder for one test: tmp_path / "images", created."""
    folder = tmp_path / "images"
    folder.mkdir()
    return folder


@pytest.fixture
def collector_settings(storage_root: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """The settings of a collector test.

    No keys, the source "datagovsg", two retries, the image folder in
    tmp_path and every other collector default. They do not depend on the
    owner's .env or on the environment (TST-9).
    """
    _remove_collector_variables(monkeypatch)
    return _base_collector_settings(storage_root)


@pytest.fixture
def make_collector_settings(
    storage_root: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Settings]:
    """A function (**overrides) -> Settings on the same base as collector_settings.

    Example: make_collector_settings(traffic_image_source="lta_datamall",
    lta_account_key=FAKE_LTA_KEY).
    """
    _remove_collector_variables(monkeypatch)

    def _make(**overrides: Any) -> Settings:
        return _base_collector_settings(storage_root, **overrides)

    return _make


@pytest.fixture
def collector_client(collector_settings: Settings) -> Iterator[httpx.Client]:
    """The collector's own HTTP client, built by build_client and closed after the test.

    respx sees the requests of this client (it would not see a client built
    on httpx.MockTransport, TST-3).
    """
    from app.services.http_client import build_client  # here: see the module docstring

    client = build_client(collector_settings)
    try:
        yield client
    finally:
        client.close()


@pytest.fixture
def recorded_waits() -> list[float]:
    """An empty list for the waits of a test: pass sleep=recorded_waits.append."""
    return []


@pytest.fixture
def fake_clock() -> FakeClock:
    """A FakeClock that starts at LIVE_FIXTURE_FETCHED_AT."""
    return FakeClock()


@pytest.fixture
def job_context(
    collector_settings: Settings,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> "JobContext":
    """A JobContext for calling a job function in the test's own thread.

    The clients come from build_client, the wait and both clocks are the
    fake_clock, and the school calendar is a COPY of the real CSV in tmp_path
    (a test may change the copy; the real file is never touched).
    """
    # Here, not at the top: see the module docstring.
    from app.services.holiday_service import SCHOOL_CALENDAR_CSV
    from app.services.http_client import build_client
    from app.workers.jobs import JobContext

    csv_copy = tmp_path / "school_holidays.csv"
    shutil.copyfile(SCHOOL_CALENDAR_CSV, csv_copy)

    return JobContext(
        settings=collector_settings,
        session_factory=worker_sessions,
        client_factory=lambda: build_client(collector_settings),
        storage_root=storage_root,
        school_calendar_csv=csv_copy,
        sleep=fake_clock.sleep,
        now=fake_clock.now,
        monotonic=fake_clock.monotonic,
    )
