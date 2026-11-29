"""Constraint tests for the collected-data tables: logs, images, traffic features, weather.

The tables are those of docs/database_design.md, section 4.4:
  api_collection_logs, traffic_images, traffic_records, weather_records

Each test tries ONE rule of the specification, and its name says which:
test_<table>_<rule>. For every CHECK, UNIQUE constraint, partial unique index
and foreign-key delete rule there is a case PostgreSQL must accept and a case
it must refuse. A refused case names the constraint that has to be the reason,
so a row that is refused for some other reason fails the test.

How the tests are written:
- A row comes from tests/factories.py. Its default row is valid, and a test
  changes only the columns its rule is about.
- "expect_violation" (a fixture of conftest.py) runs a block that PostgreSQL
  must refuse and checks the constraint name the database reports.
- The value lists below are typed from section 2 of the specification, not
  imported from app/models/vocab.py. A list that was typed wrongly in the
  code is then caught here instead of being copied into the test.
- A refused row should break exactly one constraint. Where that is impossible
  (the comment at the test says why), the test relies on a documented rule of
  PostgreSQL: NOT NULL is checked first, then the CHECK constraints of a table
  in alphabetical order of their names (CREATE TABLE, "Notes").

Not tested here, on purpose:
- That rows are immutable or change only in named columns. The specification
  calls these rules for the code; the database does not enforce them.
- That an index exists and is used (ix_...): tests/test_db_migration.py and
  tests/test_models_metadata.py look at the schema itself.
- The rules of later phases (section 12.3, Phases 4 to 6), which need the
  collector and the detector job that do not exist yet. The one repository
  function that writes traffic_records (it copies location_id and direction
  from the region and takes observed_at from the image; section 12.3,
  Phase 2) is tested in tests/test_db_traffic_record_repository.py.

Status: written without being run. The first "python -m pytest backend\\tests"
is its test.
"""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import JSON, delete, func, insert, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.models import (
    ApiCollectionLog,
    Camera,
    CameraRegion,
    Location,
    ModelVersion,
    TrafficImage,
    TrafficRecord,
    WeatherRecord,
)
from tests.factories import (
    get_camera,
    make_camera_region,
    make_collection_log,
    make_model_version,
    make_traffic_image,
    make_traffic_record,
    make_weather_record,
    unique_timestamp,
)

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

# The type of the "expect_violation" fixture: a function that returns a
# "with" block.
ExpectViolation = Callable[..., AbstractContextManager[None]]

# PostgreSQL error codes (SQLSTATE) used below.
NOT_NULL_VIOLATION: str = "23502"
FOREIGN_KEY_VIOLATION: str = "23503"
# An insert that supplies its own value for a GENERATED ALWAYS identity column.
GENERATED_ALWAYS: str = "428C9"
# A parent row that is still referenced through an ON DELETE RESTRICT key.
# PostgreSQL reports this as 23503 (foreign key violation) or as 23001
# (restrict violation), depending on its version. Both mean the same thing
# here, and the constraint name is checked as well.
DELETE_REFUSED: tuple[str, ...] = ("23001", "23503")

# Ids that no row has, one per key type (SMALLINT, INTEGER, BIGINT).
MISSING_SMALLINT_ID: int = 32000
MISSING_INTEGER_ID: int = 2_000_000_000
MISSING_BIGINT_ID: int = 9_000_000_000_000_000

# The special values a REAL column can hold. NumPy and pandas produce NaN for
# a missing value; the specification wants it stored as NULL, never as NaN.
NAN: float = float("nan")
INFINITY: float = float("inf")

# Specification, section 2. Typed out here on purpose (see the docstring).
DIRECTIONS: tuple[str, ...] = ("SG_TO_MY", "MY_TO_SG")
DATA_SOURCES: tuple[str, ...] = ("real", "synthetic")
API_SOURCES: tuple[str, ...] = (
    "lta_datamall",
    "datagovsg",
    "open_meteo",
    "open_meteo_archive",
    "nager_date",
    "holidays_library",
    "school_calendar_csv",
)
JOB_NAMES: tuple[str, ...] = (
    "collect_images",
    "sync_weather",
    "sync_holidays",
    "backfill_images",
    "backfill_weather",
)
BACKFILL_JOB_NAMES: tuple[str, ...] = ("backfill_images", "backfill_weather")
LOG_STATUSES: tuple[str, ...] = ("running", "success", "partial", "failed")
IMAGE_STATUSES: tuple[str, ...] = ("pending", "processed", "duplicate", "invalid", "expired")
AREA_CODES: tuple[str, ...] = ("SG", "JB")
WEATHER_SOURCES: tuple[str, ...] = ("open_meteo", "open_meteo_archive")

# A back-fill job must say which dates it covered, so every row with a
# back-fill job name carries this period.
BACKFILL_PERIOD: dict[str, date] = {
    "period_start": date(2026, 1, 1),
    "period_end": date(2026, 1, 7),
}

# A fixed moment for the tests that set a log row's two timestamps themselves.
RUN_STARTED_AT: datetime = datetime(2026, 3, 1, 4, 0, 0, tzinfo=UTC)

# One detection box in the layout of the specification: COCO class id, score,
# and the box corners in normalised image coordinates.
BOXES: list[dict[str, Any]] = [
    {"c": 2, "s": 0.91, "b": [0.12, 0.3, 0.25, 0.44]},
    {"c": 3, "s": 0.5, "b": [0.5, 0.5, 0.6, 0.7]},
]

# The statement the specification gives for loading synthetic rows (section
# 4.4, uq_traffic_records_synthetic_region_time). To use a partial unique
# index, ON CONFLICT has to repeat the index's WHERE clause.
SYNTHETIC_INSERT_ON_CONFLICT = text(
    """
    INSERT INTO traffic_records (
        camera_region_id, location_id, direction, observed_at,
        car_count, motorcycle_count, bus_count, heavy_vehicle_count, total_vehicle_count,
        vehicle_density, is_saturated, data_source
    )
    VALUES (
        :camera_region_id, :location_id, :direction, :observed_at,
        :car_count, :motorcycle_count, :bus_count, :heavy_vehicle_count, :total_vehicle_count,
        :vehicle_density, :is_saturated, 'synthetic'
    )
    ON CONFLICT (camera_region_id, observed_at) WHERE data_source = 'synthetic' DO NOTHING
    """
)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def stored_value(session: Session, column: InstrumentedAttribute[Any], row_id: int) -> Any:
    """Read one column of one row from PostgreSQL itself.

    The session remembers the objects it has seen. Selecting a single column
    goes past that memory, so the answer is what the database really holds.
    """
    model = column.class_
    return session.execute(select(column).where(model.id == row_id)).scalar_one()


def count_rows(session: Session, model: type[Any], condition: Any) -> int:
    """Return how many rows of one table match the condition, asked of PostgreSQL."""
    statement = select(func.count()).select_from(model).where(condition)
    return session.execute(statement).scalar_one()


def database_now(session: Session) -> datetime:
    """Return PostgreSQL's now(), which is fixed for the whole test.

    now() is the start time of the transaction, and each test runs inside one
    transaction (conftest.py), so a column that defaulted to now() holds
    exactly this value.
    """
    return session.execute(select(func.now())).scalar_one()


def delete_row(session: Session, model: type[Any], row_id: Any) -> None:
    """Send one DELETE statement and let PostgreSQL apply its own delete rules.

    This is the form the specification prescribes (section 10.1): the ORM does
    not look for child rows first, so CASCADE, SET NULL and RESTRICT are the
    database's work, which is what these tests are about.
    """
    session.execute(delete(model).where(model.id == row_id))


@contextmanager
def expect_not_null(session: Session, column_name: str) -> Iterator[None]:
    """Check that PostgreSQL refuses a block because this column would be NULL.

    A NOT NULL violation is recognised by its code (23502) and by the column
    PostgreSQL names. The block runs inside a savepoint that is rolled back,
    so the session stays usable afterwards.
    """
    with pytest.raises(IntegrityError) as caught:
        with session.begin_nested():
            yield
            session.flush()

    original = caught.value.orig
    sqlstate = getattr(original, "sqlstate", None)
    reported_column = getattr(getattr(original, "diag", None), "column_name", None)
    assert sqlstate == NOT_NULL_VIOLATION, (
        f"expected SQLSTATE {NOT_NULL_VIOLATION} (NOT NULL), but PostgreSQL reported {sqlstate}"
    )
    assert reported_column == column_name, (
        f"expected the NOT NULL column '{column_name}', but PostgreSQL named {reported_column!r}"
    )


def make_spare_location(session: Session) -> Location:
    """Insert a fifth checkpoint that nothing refers to, for the delete tests.

    The four seeded checkpoints cannot be used to test ON DELETE RESTRICT of
    one table: each is already referenced by its partner and by cameras, so
    PostgreSQL would name one of those foreign keys instead. tests/factories.py
    has no factory for locations (the seeded rows are fetched, not created),
    so the row is built here. It is rolled back with the test.
    """
    location = Location(
        id=99,
        code="TEST_SPARE",
        name="Spare checkpoint (tests only)",
        country_code="SG",
        crossing="CAUSEWAY",
        latitude=1.4,
        longitude=103.7,
        has_camera_coverage=False,
    )
    session.add(location)
    session.flush()
    return location


def synthetic_values(session: Session) -> dict[str, Any]:
    """Return the column values of one synthetic traffic row, WITHOUT data_source.

    Used by the two tests that write the INSERT themselves: the one that
    leaves data_source out, and the one that runs the ON CONFLICT statement.
    """
    region = make_camera_region(session)
    return {
        "camera_region_id": region.id,
        "location_id": region.location_id,
        "direction": region.direction,
        "observed_at": unique_timestamp(),
        "car_count": 5,
        "motorcycle_count": 2,
        "bus_count": 1,
        "heavy_vehicle_count": 1,
        "total_vehicle_count": 9,
        "vehicle_density": 0.25,
        "is_saturated": False,
    }


# =====================================================================
# api_collection_logs
# =====================================================================
def test_api_collection_logs_defaults(db_session: Session) -> None:
    log = make_collection_log(db_session)

    row = db_session.execute(
        select(
            ApiCollectionLog.started_at,
            ApiCollectionLog.finished_at,
            ApiCollectionLog.status,
            ApiCollectionLog.records_fetched,
            ApiCollectionLog.records_inserted,
            ApiCollectionLog.attempt_count,
        ).where(ApiCollectionLog.id == log.id)
    ).one()

    # The worker sends neither timestamp: started_at is the database's now().
    assert row.started_at == database_now(db_session)
    assert row.finished_at is None
    assert row.status == "running"
    assert row.records_fetched == 0
    assert row.records_inserted == 0
    assert row.attempt_count == 1


@pytest.mark.parametrize("source", API_SOURCES)
def test_api_collection_logs_source_accepted(db_session: Session, source: str) -> None:
    log = make_collection_log(db_session, source=source)

    assert stored_value(db_session, ApiCollectionLog.source, log.id) == source


def test_api_collection_logs_source_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_api_collection_logs_source"):
        make_collection_log(db_session, source="unknown_api")


@pytest.mark.parametrize("job_name", JOB_NAMES)
def test_api_collection_logs_job_name_accepted(db_session: Session, job_name: str) -> None:
    period = BACKFILL_PERIOD if job_name in BACKFILL_JOB_NAMES else {}

    log = make_collection_log(db_session, job_name=job_name, **period)

    assert stored_value(db_session, ApiCollectionLog.job_name, log.id) == job_name


def test_api_collection_logs_job_name_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_api_collection_logs_job_name"):
        make_collection_log(db_session, job_name="collect_everything")


@pytest.mark.parametrize("status", LOG_STATUSES)
def test_api_collection_logs_status_accepted(db_session: Session, status: str) -> None:
    # Only a running row has no end time; every other status is a closed run.
    closing = {} if status == "running" else {"finished_at": func.now()}

    log = make_collection_log(db_session, status=status, **closing)

    assert stored_value(db_session, ApiCollectionLog.status, log.id) == status


def test_api_collection_logs_status_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # finished_at is given so that the row is a properly closed run and the
    # status list is the only rule it breaks.
    with expect_violation("ck_api_collection_logs_status"):
        make_collection_log(db_session, status="done", finished_at=func.now())


@pytest.mark.parametrize("http_status", [None, 100, 200, 404, 599])
def test_api_collection_logs_http_status_range_accepted(
    db_session: Session, http_status: int | None
) -> None:
    log = make_collection_log(db_session, http_status=http_status)

    assert stored_value(db_session, ApiCollectionLog.http_status, log.id) == http_status


@pytest.mark.parametrize("http_status", [-1, 0, 99, 600])
def test_api_collection_logs_http_status_range_refused(
    db_session: Session, expect_violation: ExpectViolation, http_status: int
) -> None:
    with expect_violation("ck_api_collection_logs_http_status_range"):
        make_collection_log(db_session, http_status=http_status)


@pytest.mark.parametrize(
    ("records_fetched", "records_inserted"),
    [
        (0, 0),
        # 0 inserted is normal: everything fetched was already stored.
        (25, 0),
        (25, 25),
    ],
)
def test_api_collection_logs_records_non_negative_accepted(
    db_session: Session, records_fetched: int, records_inserted: int
) -> None:
    log = make_collection_log(
        db_session, records_fetched=records_fetched, records_inserted=records_inserted
    )

    assert stored_value(db_session, ApiCollectionLog.records_fetched, log.id) == records_fetched
    assert stored_value(db_session, ApiCollectionLog.records_inserted, log.id) == records_inserted


@pytest.mark.parametrize("column", ["records_fetched", "records_inserted"])
def test_api_collection_logs_records_non_negative_refused(
    db_session: Session, expect_violation: ExpectViolation, column: str
) -> None:
    with expect_violation("ck_api_collection_logs_records_non_negative"):
        make_collection_log(db_session, **{column: -1})


@pytest.mark.parametrize("attempt_count", [1, 3])
def test_api_collection_logs_attempt_count_accepted(
    db_session: Session, attempt_count: int
) -> None:
    log = make_collection_log(db_session, attempt_count=attempt_count)

    assert stored_value(db_session, ApiCollectionLog.attempt_count, log.id) == attempt_count


@pytest.mark.parametrize("attempt_count", [0, -1])
def test_api_collection_logs_attempt_count_refused(
    db_session: Session, expect_violation: ExpectViolation, attempt_count: int
) -> None:
    with expect_violation("ck_api_collection_logs_attempt_count"):
        make_collection_log(db_session, attempt_count=attempt_count)


def test_api_collection_logs_running_unfinished_accepted(db_session: Session) -> None:
    running = make_collection_log(db_session)
    closed = make_collection_log(db_session, status="success", finished_at=func.now())

    assert stored_value(db_session, ApiCollectionLog.finished_at, running.id) is None
    assert stored_value(db_session, ApiCollectionLog.finished_at, closed.id) is not None


def test_api_collection_logs_running_with_end_time_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_api_collection_logs_running_unfinished"):
        make_collection_log(db_session, status="running", finished_at=func.now())


@pytest.mark.parametrize("status", ["success", "partial", "failed"])
def test_api_collection_logs_closed_without_end_time_refused(
    db_session: Session, expect_violation: ExpectViolation, status: str
) -> None:
    with expect_violation("ck_api_collection_logs_running_unfinished"):
        make_collection_log(db_session, status=status)


@pytest.mark.parametrize("seconds_later", [0, 2])
def test_api_collection_logs_finished_after_started_accepted(
    db_session: Session, seconds_later: int
) -> None:
    # A run that fails at once ends at the very moment it started: equal
    # timestamps are allowed.
    finished_at = RUN_STARTED_AT + timedelta(seconds=seconds_later)

    log = make_collection_log(
        db_session, status="failed", started_at=RUN_STARTED_AT, finished_at=finished_at
    )

    assert stored_value(db_session, ApiCollectionLog.finished_at, log.id) == finished_at


def test_api_collection_logs_finished_before_started_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_api_collection_logs_finished_after_started"):
        make_collection_log(
            db_session,
            status="failed",
            started_at=RUN_STARTED_AT,
            finished_at=RUN_STARTED_AT - timedelta(seconds=1),
        )


def test_api_collection_logs_closing_update_accepted(db_session: Session) -> None:
    # The life of a log row: inserted as "running", then closed once. The end
    # time is set in SQL (finished_at = now()), never from the worker's clock.
    log = make_collection_log(db_session)
    log_id = log.id

    log.status = "success"
    log.finished_at = func.now()
    log.http_status = 200
    log.records_fetched = 6
    log.records_inserted = 6
    db_session.flush()

    row = db_session.execute(
        select(
            ApiCollectionLog.status, ApiCollectionLog.started_at, ApiCollectionLog.finished_at
        ).where(ApiCollectionLog.id == log_id)
    ).one()
    assert row.status == "success"
    assert row.finished_at is not None
    assert row.finished_at >= row.started_at


def test_api_collection_logs_closing_update_without_end_time_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    log = make_collection_log(db_session)
    log_id = log.id

    with expect_violation("ck_api_collection_logs_running_unfinished"):
        log.status = "failed"

    assert stored_value(db_session, ApiCollectionLog.status, log_id) == "running"


@pytest.mark.parametrize(
    ("period_start", "period_end"),
    [
        (None, None),
        (date(2026, 1, 1), date(2026, 1, 7)),
        # Both dates are inclusive, so a one-day batch has the same date twice.
        (date(2026, 1, 1), date(2026, 1, 1)),
    ],
)
def test_api_collection_logs_period_pair_accepted(
    db_session: Session, period_start: date | None, period_end: date | None
) -> None:
    log = make_collection_log(db_session, period_start=period_start, period_end=period_end)

    assert stored_value(db_session, ApiCollectionLog.period_start, log.id) == period_start
    assert stored_value(db_session, ApiCollectionLog.period_end, log.id) == period_end


@pytest.mark.parametrize(
    ("period_start", "period_end"),
    [
        pytest.param(date(2026, 1, 1), None, id="start_only"),
        pytest.param(None, date(2026, 1, 7), id="end_only"),
        pytest.param(date(2026, 1, 7), date(2026, 1, 1), id="end_before_start"),
    ],
)
def test_api_collection_logs_period_pair_refused(
    db_session: Session,
    expect_violation: ExpectViolation,
    period_start: date | None,
    period_end: date | None,
) -> None:
    with expect_violation("ck_api_collection_logs_period_pair"):
        make_collection_log(db_session, period_start=period_start, period_end=period_end)


@pytest.mark.parametrize("job_name", BACKFILL_JOB_NAMES)
def test_api_collection_logs_backfill_period_accepted(db_session: Session, job_name: str) -> None:
    log = make_collection_log(db_session, job_name=job_name, **BACKFILL_PERIOD)

    stored = stored_value(db_session, ApiCollectionLog.period_start, log.id)
    assert stored == BACKFILL_PERIOD["period_start"]


@pytest.mark.parametrize("job_name", BACKFILL_JOB_NAMES)
def test_api_collection_logs_backfill_without_period_refused(
    db_session: Session, expect_violation: ExpectViolation, job_name: str
) -> None:
    with expect_violation("ck_api_collection_logs_backfill_period"):
        make_collection_log(db_session, job_name=job_name)


# =====================================================================
# traffic_images
# =====================================================================
def test_traffic_images_defaults(db_session: Session) -> None:
    image = make_traffic_image(db_session)

    assert stored_value(db_session, TrafficImage.status, image.id) == "pending"
    assert stored_value(db_session, TrafficImage.fetched_at, image.id) == database_now(db_session)
    assert stored_value(db_session, TrafficImage.collection_log_id, image.id) is None


def test_traffic_images_camera_captured_at_unique_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    first = make_traffic_image(db_session)

    # The same frame again: same camera, same capture time.
    with expect_violation("uq_traffic_images_camera_id_captured_at"):
        make_traffic_image(db_session, camera_id=first.camera_id, captured_at=first.captured_at)


def test_traffic_images_camera_captured_at_unique_accepted(db_session: Session) -> None:
    first = make_traffic_image(db_session)
    other_camera = get_camera(db_session, "2702")

    # Another camera at the same moment, and the same camera at a later moment.
    same_time = make_traffic_image(
        db_session, camera_id=other_camera.id, captured_at=first.captured_at
    )
    later = make_traffic_image(db_session, camera_id=first.camera_id)

    assert same_time.id != first.id
    assert later.captured_at != first.captured_at
    assert count_rows(db_session, TrafficImage, TrafficImage.captured_at == first.captured_at) == 2


def test_traffic_images_content_md5_hex_accepted(db_session: Session) -> None:
    md5 = "0123456789abcdef0123456789abcdef"

    image = make_traffic_image(db_session, content_md5=md5)

    assert stored_value(db_session, TrafficImage.content_md5, image.id) == md5


@pytest.mark.parametrize(
    "content_md5",
    [
        pytest.param("0123456789ABCDEF0123456789ABCDEF", id="upper_case"),
        pytest.param("0123456789abcdef0123456789abcdeg", id="not_hex"),
        pytest.param("0123456789abcdef0123456789abcde", id="31_characters"),
        pytest.param("", id="empty"),
    ],
)
def test_traffic_images_content_md5_hex_refused(
    db_session: Session, expect_violation: ExpectViolation, content_md5: str
) -> None:
    with expect_violation("ck_traffic_images_content_md5_hex"):
        make_traffic_image(db_session, content_md5=content_md5)


@pytest.mark.parametrize("column", ["width", "height"])
@pytest.mark.parametrize("pixels", [0, -1])
def test_traffic_images_dimensions_positive_refused(
    db_session: Session, expect_violation: ExpectViolation, column: str, pixels: int
) -> None:
    with expect_violation("ck_traffic_images_dimensions_positive"):
        make_traffic_image(db_session, **{column: pixels})


def test_traffic_images_dimensions_positive_accepted(db_session: Session) -> None:
    image = make_traffic_image(db_session, width=1, height=1)

    assert stored_value(db_session, TrafficImage.width, image.id) == 1
    assert stored_value(db_session, TrafficImage.height, image.id) == 1


@pytest.mark.parametrize("file_size_bytes", [0, -1])
def test_traffic_images_file_size_positive_refused(
    db_session: Session, expect_violation: ExpectViolation, file_size_bytes: int
) -> None:
    with expect_violation("ck_traffic_images_file_size_positive"):
        make_traffic_image(db_session, file_size_bytes=file_size_bytes)


def test_traffic_images_file_size_positive_accepted(db_session: Session) -> None:
    one_byte = make_traffic_image(db_session, file_size_bytes=1)
    # A duplicate that was skipped before download has no file and no size.
    skipped = make_traffic_image(
        db_session, status="duplicate", storage_path=None, file_size_bytes=None
    )

    assert stored_value(db_session, TrafficImage.file_size_bytes, one_byte.id) == 1
    assert stored_value(db_session, TrafficImage.file_size_bytes, skipped.id) is None


@pytest.mark.parametrize("status", IMAGE_STATUSES)
def test_traffic_images_status_accepted(db_session: Session, status: str) -> None:
    # An expired row holds no file; every other status is valid with the
    # factory's stored file.
    changes = {"storage_path": None} if status == "expired" else {}

    image = make_traffic_image(db_session, status=status, **changes)

    assert stored_value(db_session, TrafficImage.status, image.id) == status


def test_traffic_images_status_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_traffic_images_status"):
        make_traffic_image(db_session, status="archived")


def test_traffic_images_pending_without_file_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A pending image waits for the detector, so its file must exist.
    with expect_violation("ck_traffic_images_pending_has_file"):
        make_traffic_image(db_session, storage_path=None)


@pytest.mark.parametrize("status", ["processed", "duplicate", "invalid", "expired"])
def test_traffic_images_storage_path_null_accepted(db_session: Session, status: str) -> None:
    # storage_path NULL means "no file is held": removed by retention, lost,
    # or never downloaded. Only a pending row may not be in that state.
    image = make_traffic_image(db_session, status=status, storage_path=None)

    assert stored_value(db_session, TrafficImage.storage_path, image.id) is None


def test_traffic_images_expired_with_file_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_traffic_images_expired_no_file"):
        make_traffic_image(db_session, status="expired")


def test_traffic_images_size_known_accepted(db_session: Session) -> None:
    # Only a file that could not be decoded may have no dimensions.
    image = make_traffic_image(db_session, status="invalid", width=None, height=None)

    assert stored_value(db_session, TrafficImage.width, image.id) is None
    assert stored_value(db_session, TrafficImage.height, image.id) is None


@pytest.mark.parametrize("column", ["width", "height"])
@pytest.mark.parametrize("status", ["pending", "processed", "duplicate"])
def test_traffic_images_size_known_refused(
    db_session: Session, expect_violation: ExpectViolation, column: str, status: str
) -> None:
    with expect_violation("ck_traffic_images_size_known"):
        make_traffic_image(db_session, status=status, **{column: None})


def test_traffic_images_lost_pending_file_becomes_expired(db_session: Session) -> None:
    # status and storage_path are the two columns that change after insert.
    # Both change in one UPDATE, so the row is valid before and after it.
    image = make_traffic_image(db_session)
    image_id = image.id

    image.status = "expired"
    image.storage_path = None
    db_session.flush()

    assert stored_value(db_session, TrafficImage.status, image_id) == "expired"
    assert stored_value(db_session, TrafficImage.storage_path, image_id) is None

    # The back-fill may set an expired row back to pending with a new file.
    image.status = "pending"
    image.storage_path = "tests/refetched-frame.jpg"
    db_session.flush()

    assert stored_value(db_session, TrafficImage.status, image_id) == "pending"


def test_traffic_images_pending_file_removed_alone_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    image = make_traffic_image(db_session)
    image_id = image.id

    with expect_violation("ck_traffic_images_pending_has_file"):
        image.storage_path = None

    assert stored_value(db_session, TrafficImage.storage_path, image_id) is not None


def test_traffic_images_camera_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("fk_traffic_images_camera_id_cameras", sqlstate=FOREIGN_KEY_VIOLATION):
        make_traffic_image(db_session, camera_id=MISSING_SMALLINT_ID)


def test_traffic_images_camera_delete_restricted(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # Camera 4713 has no region in the test database, so the image below is
    # the only row that refers to it.
    camera = get_camera(db_session, "4713")
    camera_id = camera.id
    image = make_traffic_image(db_session, camera_id=camera_id)

    with expect_violation("fk_traffic_images_camera_id_cameras", sqlstate=DELETE_REFUSED):
        delete_row(db_session, Camera, camera_id)

    assert count_rows(db_session, Camera, Camera.id == camera_id) == 1

    # Once no image refers to the camera, the same DELETE is accepted.
    delete_row(db_session, TrafficImage, image.id)
    delete_row(db_session, Camera, camera_id)

    assert count_rows(db_session, Camera, Camera.id == camera_id) == 0


def test_traffic_images_collection_log_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_traffic_images_collection_log_id_api_collection_logs",
        sqlstate=FOREIGN_KEY_VIOLATION,
    ):
        make_traffic_image(db_session, collection_log_id=MISSING_BIGINT_ID)


def test_traffic_images_collection_log_delete_sets_null(db_session: Session) -> None:
    log = make_collection_log(db_session)
    image = make_traffic_image(db_session, collection_log_id=log.id)
    image_id = image.id
    assert stored_value(db_session, TrafficImage.collection_log_id, image_id) == log.id

    delete_row(db_session, ApiCollectionLog, log.id)

    # The image stays; only its link to the collector run is gone.
    assert count_rows(db_session, TrafficImage, TrafficImage.id == image_id) == 1
    assert stored_value(db_session, TrafficImage.collection_log_id, image_id) is None


# =====================================================================
# traffic_records
# =====================================================================
def test_traffic_records_defaults(db_session: Session) -> None:
    record = make_traffic_record(db_session)

    assert stored_value(db_session, TrafficRecord.created_at, record.id) == database_now(db_session)


@pytest.mark.parametrize("direction", DIRECTIONS)
def test_traffic_records_direction_accepted(db_session: Session, direction: str) -> None:
    record = make_traffic_record(db_session, direction=direction)

    assert stored_value(db_session, TrafficRecord.direction, record.id) == direction


def test_traffic_records_direction_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_traffic_records_direction"):
        make_traffic_record(db_session, direction="NORTHBOUND")


@pytest.mark.parametrize(
    "column", ["car_count", "motorcycle_count", "bus_count", "heavy_vehicle_count"]
)
def test_traffic_records_counts_non_negative_refused(
    db_session: Session, expect_violation: ExpectViolation, column: str
) -> None:
    # The factory adds the four counts up, so the total still matches and the
    # negative count is the only rule broken.
    with expect_violation("ck_traffic_records_counts_non_negative"):
        make_traffic_record(db_session, **{column: -1})


def test_traffic_records_total_negative_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A negative total can never equal the sum of four counts that are not
    # negative, so this row breaks ck_traffic_records_total as well. PostgreSQL
    # tests CHECK constraints in alphabetical order of their names and reports
    # the first one that fails: "counts_non_negative" comes before "total".
    with expect_violation("ck_traffic_records_counts_non_negative"):
        make_traffic_record(
            db_session,
            car_count=0,
            motorcycle_count=0,
            bus_count=0,
            heavy_vehicle_count=0,
            total_vehicle_count=-1,
        )


def test_traffic_records_counts_zero_accepted(db_session: Session) -> None:
    # An empty region: no vehicles, so no spacing and no detection confidence.
    record = make_traffic_record(
        db_session,
        car_count=0,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        vehicle_density=0.0,
        median_spacing=None,
        mean_detection_confidence=None,
        detections=[],
    )

    assert stored_value(db_session, TrafficRecord.total_vehicle_count, record.id) == 0
    assert stored_value(db_session, TrafficRecord.median_spacing, record.id) is None
    assert stored_value(db_session, TrafficRecord.mean_detection_confidence, record.id) is None


def test_traffic_records_total_accepted(db_session: Session) -> None:
    record = make_traffic_record(
        db_session,
        car_count=12,
        motorcycle_count=7,
        bus_count=2,
        heavy_vehicle_count=3,
        total_vehicle_count=24,
    )

    assert stored_value(db_session, TrafficRecord.total_vehicle_count, record.id) == 24


@pytest.mark.parametrize("total_vehicle_count", [8, 10])
def test_traffic_records_total_refused(
    db_session: Session, expect_violation: ExpectViolation, total_vehicle_count: int
) -> None:
    # The factory's four counts are 5, 2, 1 and 1: the total must be 9.
    with expect_violation("ck_traffic_records_total"):
        make_traffic_record(db_session, total_vehicle_count=total_vehicle_count)


# The four REAL columns with a range from 0 to an upper limit, and the name of
# the CHECK that guards each: (column, constraint, upper limit).
RANGE_COLUMNS: list[tuple[str, str, float]] = [
    ("vehicle_density", "ck_traffic_records_density_range", 1.0),
    ("median_spacing", "ck_traffic_records_spacing_range", 1.0),
    ("congestion_score", "ck_traffic_records_score_range", 100.0),
    ("mean_detection_confidence", "ck_traffic_records_confidence_range", 1.0),
]


@pytest.mark.parametrize(("column", "constraint", "upper"), RANGE_COLUMNS)
def test_traffic_records_range_bounds_accepted(
    db_session: Session, column: str, constraint: str, upper: float
) -> None:
    lowest = make_traffic_record(db_session, **{column: 0.0})
    highest = make_traffic_record(db_session, **{column: upper})

    attribute = getattr(TrafficRecord, column)
    assert stored_value(db_session, attribute, lowest.id) == 0.0
    assert stored_value(db_session, attribute, highest.id) == upper


@pytest.mark.parametrize(("column", "constraint", "upper"), RANGE_COLUMNS)
@pytest.mark.parametrize("problem", ["below", "above", "nan", "infinity"])
def test_traffic_records_range_refused(
    db_session: Session,
    expect_violation: ExpectViolation,
    column: str,
    constraint: str,
    upper: float,
    problem: str,
) -> None:
    # NaN and Infinity are refused by the UPPER bound: PostgreSQL sorts NaN
    # above every number, so "x >= 0" alone would let it in (section 1).
    value = {"below": -0.5, "above": upper + 0.5, "nan": NAN, "infinity": INFINITY}[problem]

    with expect_violation(constraint):
        make_traffic_record(db_session, **{column: value})


@pytest.mark.parametrize(
    "column", ["median_spacing", "congestion_score", "mean_detection_confidence", "inference_ms"]
)
def test_traffic_records_missing_measurement_accepted(db_session: Session, column: str) -> None:
    # Each of these is nullable: a value that does not exist is NULL, not 0.
    record = make_traffic_record(db_session, **{column: None})

    assert stored_value(db_session, getattr(TrafficRecord, column), record.id) is None


@pytest.mark.parametrize("inference_ms", [0.0, 25.0, 4000.0])
def test_traffic_records_inference_ms_accepted(db_session: Session, inference_ms: float) -> None:
    record = make_traffic_record(db_session, inference_ms=inference_ms)

    assert stored_value(db_session, TrafficRecord.inference_ms, record.id) == inference_ms


@pytest.mark.parametrize(
    "inference_ms",
    [
        pytest.param(-1.0, id="negative"),
        pytest.param(NAN, id="nan"),
        pytest.param(INFINITY, id="infinity"),
    ],
)
def test_traffic_records_inference_ms_refused(
    db_session: Session, expect_violation: ExpectViolation, inference_ms: float
) -> None:
    with expect_violation("ck_traffic_records_inference_ms"):
        make_traffic_record(db_session, inference_ms=inference_ms)


def test_traffic_records_detections_none_is_sql_null(db_session: Session) -> None:
    # Python None means "boxes not kept". It must arrive as SQL NULL, not as
    # the JSON value null, which is a different thing (section 1.2).
    record = make_traffic_record(db_session, detections=None)

    row = db_session.execute(
        text(
            "SELECT detections IS NULL AS is_sql_null, jsonb_typeof(detections) AS json_type "
            "FROM traffic_records WHERE id = :id"
        ),
        {"id": record.id},
    ).one()
    assert row.is_sql_null is True
    assert row.json_type is None


@pytest.mark.parametrize(
    "detections",
    [
        # [] means "boxes kept, and there were none".
        pytest.param([], id="empty_array"),
        pytest.param(BOXES, id="boxes"),
    ],
)
def test_traffic_records_detections_array_accepted(
    db_session: Session, detections: list[dict[str, Any]]
) -> None:
    record = make_traffic_record(db_session, detections=detections)

    assert stored_value(db_session, TrafficRecord.detections, record.id) == detections


@pytest.mark.parametrize(
    "detections",
    [
        pytest.param({"c": 2, "s": 0.91}, id="object"),
        pytest.param("boxes", id="text"),
        pytest.param(5, id="number"),
        # JSON.NULL asks SQLAlchemy for the JSON value null on purpose, which
        # is what Python None would become without none_as_null=True.
        pytest.param(JSON.NULL, id="json_null"),
    ],
)
def test_traffic_records_detections_array_refused(
    db_session: Session, expect_violation: ExpectViolation, detections: Any
) -> None:
    with expect_violation("ck_traffic_records_detections_array"):
        make_traffic_record(db_session, detections=detections)


@pytest.mark.parametrize("data_source", DATA_SOURCES)
def test_traffic_records_data_source_accepted(db_session: Session, data_source: str) -> None:
    record = make_traffic_record(db_session, data_source=data_source)

    assert stored_value(db_session, TrafficRecord.data_source, record.id) == data_source


def test_traffic_records_data_source_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # "mixed" was removed from the list everywhere. A value outside the list
    # can satisfy neither half of ck_traffic_records_provenance, so that
    # constraint is broken too. PostgreSQL reports the first failing CHECK in
    # alphabetical order of the names: "data_source" comes before "provenance".
    with expect_violation("ck_traffic_records_data_source"):
        make_traffic_record(db_session, data_source="mixed")


def test_traffic_records_data_source_has_no_default(db_session: Session) -> None:
    # The INSERT below does not mention data_source at all. With a column
    # default the row would be stored; without one the column is NULL and
    # NOT NULL refuses it. That is the point: a writer that forgets the
    # provenance marker must fail.
    values = synthetic_values(db_session)
    assert "data_source" not in values

    with expect_not_null(db_session, "data_source"):
        db_session.execute(insert(TrafficRecord.__table__).values(**values))


def test_traffic_records_data_source_none_refused(db_session: Session) -> None:
    with expect_not_null(db_session, "data_source"):
        make_traffic_record(db_session, data_source=None)


def test_traffic_records_provenance_real_accepted(db_session: Session) -> None:
    record = make_traffic_record(db_session, data_source="real")

    assert stored_value(db_session, TrafficRecord.image_id, record.id) is not None
    assert stored_value(db_session, TrafficRecord.detector_model_version_id, record.id) is not None


def test_traffic_records_provenance_synthetic_accepted(db_session: Session) -> None:
    record = make_traffic_record(db_session, data_source="synthetic")

    assert stored_value(db_session, TrafficRecord.image_id, record.id) is None
    assert stored_value(db_session, TrafficRecord.detector_model_version_id, record.id) is None


def test_traffic_records_provenance_real_without_image_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_traffic_records_provenance"):
        make_traffic_record(db_session, data_source="real", image_id=None)


def test_traffic_records_provenance_real_without_detector_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_traffic_records_provenance"):
        make_traffic_record(db_session, data_source="real", detector_model_version_id=None)


def test_traffic_records_provenance_synthetic_with_image_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    image = make_traffic_image(db_session)

    with expect_violation("ck_traffic_records_provenance"):
        make_traffic_record(db_session, data_source="synthetic", image_id=image.id)


def test_traffic_records_provenance_synthetic_with_detector_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    detector = make_model_version(db_session, model_type="detector")

    with expect_violation("ck_traffic_records_provenance"):
        make_traffic_record(
            db_session, data_source="synthetic", detector_model_version_id=detector.id
        )


def test_traffic_records_image_region_detector_unique_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    first = make_traffic_record(db_session)

    with expect_violation("uq_traffic_records_image_region_detector"):
        make_traffic_record(
            db_session,
            image_id=first.image_id,
            camera_region_id=first.camera_region_id,
            detector_model_version_id=first.detector_model_version_id,
        )


def test_traffic_records_image_region_detector_unique_accepted(db_session: Session) -> None:
    first = make_traffic_record(db_session)

    # A newer detector over the same image and region ADDS a row; it does not
    # replace the old one.
    newer_detector = make_traffic_record(
        db_session, image_id=first.image_id, camera_region_id=first.camera_region_id
    )
    # Another region of the same image, measured by the same detector.
    other_region = make_traffic_record(
        db_session,
        image_id=first.image_id,
        detector_model_version_id=first.detector_model_version_id,
    )

    assert newer_detector.detector_model_version_id != first.detector_model_version_id
    assert other_region.camera_region_id != first.camera_region_id
    assert count_rows(db_session, TrafficRecord, TrafficRecord.image_id == first.image_id) == 3


def test_traffic_records_synthetic_region_time_unique_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    first = make_traffic_record(db_session, data_source="synthetic")

    # Both rows have NULL in image_id and in the detector column. NULL values
    # count as different, so the three-column UNIQUE says nothing here; the
    # partial unique index is what refuses the second row.
    with expect_violation("uq_traffic_records_synthetic_region_time"):
        make_traffic_record(
            db_session,
            data_source="synthetic",
            camera_region_id=first.camera_region_id,
            observed_at=first.observed_at,
        )


def test_traffic_records_synthetic_region_time_unique_accepted(db_session: Session) -> None:
    first = make_traffic_record(db_session, data_source="synthetic")

    # The same region in the next 5-minute bucket.
    later = make_traffic_record(
        db_session, data_source="synthetic", camera_region_id=first.camera_region_id
    )
    # Another region in the same bucket.
    other_region = make_traffic_record(
        db_session, data_source="synthetic", observed_at=first.observed_at
    )

    assert later.observed_at != first.observed_at
    assert other_region.camera_region_id != first.camera_region_id


def test_traffic_records_synthetic_index_ignores_real_rows(db_session: Session) -> None:
    # The index is partial (WHERE data_source = 'synthetic'): a real row for
    # the same region and time is outside it.
    synthetic = make_traffic_record(db_session, data_source="synthetic")
    region = db_session.get(CameraRegion, synthetic.camera_region_id)
    assert region is not None
    image = make_traffic_image(
        db_session, camera_id=region.camera_id, captured_at=synthetic.observed_at
    )

    real = make_traffic_record(db_session, camera_region_id=region.id, image_id=image.id)

    assert stored_value(db_session, TrafficRecord.observed_at, real.id) == synthetic.observed_at
    assert count_rows(db_session, TrafficRecord, TrafficRecord.camera_region_id == region.id) == 2


def test_traffic_records_synthetic_on_conflict_do_nothing(db_session: Session) -> None:
    # The generator loader may be run twice. The second run must store
    # nothing and raise nothing.
    values = synthetic_values(db_session)
    in_this_slot = (TrafficRecord.camera_region_id == values["camera_region_id"]) & (
        TrafficRecord.observed_at == values["observed_at"]
    )

    db_session.execute(SYNTHETIC_INSERT_ON_CONFLICT, values)
    assert count_rows(db_session, TrafficRecord, in_this_slot) == 1

    db_session.execute(SYNTHETIC_INSERT_ON_CONFLICT, values)
    assert count_rows(db_session, TrafficRecord, in_this_slot) == 1


def test_traffic_records_image_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_traffic_records_image_id_traffic_images", sqlstate=FOREIGN_KEY_VIOLATION
    ):
        make_traffic_record(db_session, image_id=MISSING_BIGINT_ID)


def test_traffic_records_image_delete_cascades(db_session: Session) -> None:
    first = make_traffic_record(db_session)
    image_id = first.image_id
    # A second region of the same image.
    make_traffic_record(db_session, image_id=image_id)
    # A record of another image, which must stay.
    untouched = make_traffic_record(db_session)
    assert count_rows(db_session, TrafficRecord, TrafficRecord.image_id == image_id) == 2

    delete_row(db_session, TrafficImage, image_id)

    assert count_rows(db_session, TrafficRecord, TrafficRecord.image_id == image_id) == 0
    assert count_rows(db_session, TrafficRecord, TrafficRecord.id == untouched.id) == 1


def test_traffic_records_camera_region_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_traffic_records_camera_region_id_camera_regions", sqlstate=FOREIGN_KEY_VIOLATION
    ):
        make_traffic_record(db_session, camera_region_id=MISSING_INTEGER_ID)


def test_traffic_records_camera_region_delete_restricted(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    record = make_traffic_record(db_session)
    record_id = record.id
    region_id = record.camera_region_id

    with expect_violation(
        "fk_traffic_records_camera_region_id_camera_regions", sqlstate=DELETE_REFUSED
    ):
        delete_row(db_session, CameraRegion, region_id)

    assert count_rows(db_session, CameraRegion, CameraRegion.id == region_id) == 1

    # Once no record refers to the region, the same DELETE is accepted.
    delete_row(db_session, TrafficRecord, record_id)
    delete_row(db_session, CameraRegion, region_id)

    assert count_rows(db_session, CameraRegion, CameraRegion.id == region_id) == 0


def test_traffic_records_location_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_traffic_records_location_id_locations", sqlstate=FOREIGN_KEY_VIOLATION
    ):
        make_traffic_record(db_session, location_id=MISSING_SMALLINT_ID)


def test_traffic_records_location_delete_restricted(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    location = make_spare_location(db_session)
    location_id = location.id
    record = make_traffic_record(db_session, location_id=location_id)
    record_id = record.id

    with expect_violation("fk_traffic_records_location_id_locations", sqlstate=DELETE_REFUSED):
        delete_row(db_session, Location, location_id)

    assert count_rows(db_session, Location, Location.id == location_id) == 1

    delete_row(db_session, TrafficRecord, record_id)
    delete_row(db_session, Location, location_id)

    assert count_rows(db_session, Location, Location.id == location_id) == 0


def test_traffic_records_detector_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_traffic_records_detector_model_version_id_model_versions",
        sqlstate=FOREIGN_KEY_VIOLATION,
    ):
        make_traffic_record(db_session, detector_model_version_id=MISSING_INTEGER_ID)


def test_traffic_records_detector_delete_restricted(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    record = make_traffic_record(db_session)
    record_id = record.id
    detector_id = record.detector_model_version_id

    with expect_violation(
        "fk_traffic_records_detector_model_version_id_model_versions", sqlstate=DELETE_REFUSED
    ):
        delete_row(db_session, ModelVersion, detector_id)

    assert count_rows(db_session, ModelVersion, ModelVersion.id == detector_id) == 1

    # A version that no row refers to can be removed.
    delete_row(db_session, TrafficRecord, record_id)
    delete_row(db_session, ModelVersion, detector_id)

    assert count_rows(db_session, ModelVersion, ModelVersion.id == detector_id) == 0


# =====================================================================
# weather_records
# =====================================================================
def test_weather_records_defaults(db_session: Session) -> None:
    weather = make_weather_record(db_session)

    stored = stored_value(db_session, WeatherRecord.fetched_at, weather.id)
    assert stored == database_now(db_session)


def test_weather_records_area_valid_at_unique_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    first = make_weather_record(db_session)

    # The first value stored for an area and time wins; a second row for the
    # same pair is refused, also when it comes from the archive.
    with expect_violation("uq_weather_records_area_code_valid_at"):
        make_weather_record(
            db_session,
            area_code=first.area_code,
            valid_at=first.valid_at,
            source="open_meteo_archive",
            interval_seconds=3600,
        )


def test_weather_records_area_valid_at_unique_accepted(db_session: Session) -> None:
    first = make_weather_record(db_session, area_code="SG")

    # The other area at the same time, and the same area at another time.
    other_area = make_weather_record(db_session, area_code="JB", valid_at=first.valid_at)
    later = make_weather_record(db_session, area_code="SG")

    assert other_area.id != first.id
    assert later.valid_at != first.valid_at
    assert count_rows(db_session, WeatherRecord, WeatherRecord.valid_at == first.valid_at) == 2


@pytest.mark.parametrize("area_code", AREA_CODES)
def test_weather_records_area_code_accepted(db_session: Session, area_code: str) -> None:
    weather = make_weather_record(db_session, area_code=area_code)

    assert stored_value(db_session, WeatherRecord.area_code, weather.id) == area_code


def test_weather_records_area_code_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # The Johor Bahru area is "JB". "MY" is a country code, not an area code.
    with expect_violation("ck_weather_records_area_code"):
        make_weather_record(db_session, area_code="MY")


@pytest.mark.parametrize("interval_seconds", [1, 900, 3600])
def test_weather_records_interval_positive_accepted(
    db_session: Session, interval_seconds: int
) -> None:
    weather = make_weather_record(db_session, interval_seconds=interval_seconds)

    assert stored_value(db_session, WeatherRecord.interval_seconds, weather.id) == interval_seconds


@pytest.mark.parametrize("interval_seconds", [0, -900])
def test_weather_records_interval_positive_refused(
    db_session: Session, expect_violation: ExpectViolation, interval_seconds: int
) -> None:
    with expect_violation("ck_weather_records_interval_positive"):
        make_weather_record(db_session, interval_seconds=interval_seconds)


def test_weather_records_missing_measurements_accepted(db_session: Session) -> None:
    # A value the source did not supply is stored as NULL, never as zero.
    weather = make_weather_record(
        db_session,
        temperature_c=None,
        rainfall_mm=None,
        precipitation_mm=None,
        relative_humidity_pct=None,
        wind_speed_kmh=None,
        weather_code=None,
    )

    row = db_session.execute(
        select(
            WeatherRecord.temperature_c,
            WeatherRecord.rainfall_mm,
            WeatherRecord.precipitation_mm,
            WeatherRecord.relative_humidity_pct,
            WeatherRecord.wind_speed_kmh,
            WeatherRecord.weather_code,
        ).where(WeatherRecord.id == weather.id)
    ).one()
    assert tuple(row) == (None, None, None, None, None, None)


@pytest.mark.parametrize("temperature_c", [-5.0, 0.0, 36.5])
def test_weather_records_temperature_finite_accepted(
    db_session: Session, temperature_c: float
) -> None:
    # No temperature range is invented: a negative value is an ordinary number.
    weather = make_weather_record(db_session, temperature_c=temperature_c)

    assert stored_value(db_session, WeatherRecord.temperature_c, weather.id) == temperature_c


@pytest.mark.parametrize(
    "temperature_c",
    [
        pytest.param(NAN, id="nan"),
        pytest.param(INFINITY, id="infinity"),
        pytest.param(-INFINITY, id="minus_infinity"),
    ],
)
def test_weather_records_temperature_finite_refused(
    db_session: Session, expect_violation: ExpectViolation, temperature_c: float
) -> None:
    with expect_violation("ck_weather_records_temperature_finite"):
        make_weather_record(db_session, temperature_c=temperature_c)


# The three REAL columns that may not be negative and have no upper limit in
# the specification: (column, constraint).
NON_NEGATIVE_COLUMNS: list[tuple[str, str]] = [
    ("rainfall_mm", "ck_weather_records_rainfall_non_negative"),
    ("precipitation_mm", "ck_weather_records_precipitation_non_negative"),
    ("wind_speed_kmh", "ck_weather_records_wind_non_negative"),
]


@pytest.mark.parametrize(("column", "constraint"), NON_NEGATIVE_COLUMNS)
@pytest.mark.parametrize("value", [0.0, 12.5])
def test_weather_records_non_negative_accepted(
    db_session: Session, column: str, constraint: str, value: float
) -> None:
    weather = make_weather_record(db_session, **{column: value})

    assert stored_value(db_session, getattr(WeatherRecord, column), weather.id) == value


@pytest.mark.parametrize(("column", "constraint"), NON_NEGATIVE_COLUMNS)
@pytest.mark.parametrize(
    "value",
    [
        pytest.param(-0.5, id="negative"),
        # "< 'Infinity'" in the CHECK refuses both: PostgreSQL sorts NaN
        # above Infinity.
        pytest.param(NAN, id="nan"),
        pytest.param(INFINITY, id="infinity"),
    ],
)
def test_weather_records_non_negative_refused(
    db_session: Session,
    expect_violation: ExpectViolation,
    column: str,
    constraint: str,
    value: float,
) -> None:
    with expect_violation(constraint):
        make_weather_record(db_session, **{column: value})


@pytest.mark.parametrize("relative_humidity_pct", [0.0, 80.0, 100.0])
def test_weather_records_humidity_range_accepted(
    db_session: Session, relative_humidity_pct: float
) -> None:
    weather = make_weather_record(db_session, relative_humidity_pct=relative_humidity_pct)

    stored = stored_value(db_session, WeatherRecord.relative_humidity_pct, weather.id)
    assert stored == relative_humidity_pct


@pytest.mark.parametrize(
    "relative_humidity_pct",
    [
        pytest.param(-0.5, id="below"),
        pytest.param(100.5, id="above"),
        pytest.param(NAN, id="nan"),
        pytest.param(INFINITY, id="infinity"),
    ],
)
def test_weather_records_humidity_range_refused(
    db_session: Session, expect_violation: ExpectViolation, relative_humidity_pct: float
) -> None:
    with expect_violation("ck_weather_records_humidity_range"):
        make_weather_record(db_session, relative_humidity_pct=relative_humidity_pct)


@pytest.mark.parametrize("weather_code", [0, 3, 99])
def test_weather_records_weather_code_range_accepted(
    db_session: Session, weather_code: int
) -> None:
    weather = make_weather_record(db_session, weather_code=weather_code)

    assert stored_value(db_session, WeatherRecord.weather_code, weather.id) == weather_code


@pytest.mark.parametrize("weather_code", [-1, 100])
def test_weather_records_weather_code_range_refused(
    db_session: Session, expect_violation: ExpectViolation, weather_code: int
) -> None:
    with expect_violation("ck_weather_records_weather_code_range"):
        make_weather_record(db_session, weather_code=weather_code)


@pytest.mark.parametrize("source", WEATHER_SOURCES)
def test_weather_records_source_accepted(db_session: Session, source: str) -> None:
    weather = make_weather_record(db_session, source=source)

    assert stored_value(db_session, WeatherRecord.source, weather.id) == source


def test_weather_records_source_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A real source name of another table's list, but not a weather source.
    with expect_violation("ck_weather_records_source"):
        make_weather_record(db_session, source="nager_date")


# =====================================================================
# All four tables: the id is generated by PostgreSQL
# =====================================================================
@pytest.mark.parametrize(
    "factory",
    [
        pytest.param(make_collection_log, id="api_collection_logs"),
        pytest.param(make_traffic_image, id="traffic_images"),
        pytest.param(make_traffic_record, id="traffic_records"),
        pytest.param(make_weather_record, id="weather_records"),
    ],
)
def test_collected_tables_refuse_a_supplied_id(
    db_session: Session, expect_violation: ExpectViolation, factory: Callable[..., Any]
) -> None:
    # GENERATED ALWAYS AS IDENTITY: an insert may not bring its own id.
    with expect_violation(sqlstate=GENERATED_ALWAYS):
        factory(db_session, id=1)
