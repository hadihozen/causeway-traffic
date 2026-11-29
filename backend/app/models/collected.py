"""Models for collected data: collector logs, camera images, traffic features and weather.

Tables (docs/database_design.md, section 4.4):
  api_collection_logs  one row per collector run per source
  traffic_images       metadata of every camera image fetched
  traffic_records      the features extracted from one region of one image
  weather_records      one set of Open-Meteo values per area and valid time

How to read a model in this file:
  - The columns are in the order of the specification's column table, and the
    Python attribute name is the column name.
  - A CHECK is written with its short name only. The naming convention in
    app/database/base.py adds "ck_<table>_" in front, so name="status" on
    traffic_images becomes ck_traffic_images_status.
  - A UNIQUE constraint and an index are written with their full final name.
  - A foreign key names its parent table as text ("cameras.id"), so this
    module does not have to import the module that defines the parent.
  - No relationship() is declared in Phase 2. The foreign keys and their
    delete rules belong to the database.

Status: written without being run. The Phase 2 tests are its first check.
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CHAR,
    REAL,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.vocab import (
    API_SOURCES,
    AREA_CODES,
    DATA_SOURCES,
    DIRECTIONS,
    IMAGE_STATUSES,
    JOB_NAMES,
    LOG_STATUSES,
    WEATHER_SOURCES,
    sql_in,
)


class ApiCollectionLog(Base):
    """One collector run against one source, successful or not.

    The row is inserted with status 'running' and committed before the data is
    written, so a run that crashes still leaves evidence. It is then updated
    exactly once, when the run is closed: status, finished_at, the counts,
    http_status and error_message. A closed row is never changed again.
    """

    __tablename__ = "api_collection_logs"
    __table_args__ = (
        CheckConstraint(sql_in("source", API_SOURCES), name="source"),
        CheckConstraint(sql_in("job_name", JOB_NAMES), name="job_name"),
        CheckConstraint(sql_in("status", LOG_STATUSES), name="status"),
        # A comparison with NULL gives NULL, and a CHECK accepts NULL, so every
        # nullable column is tested with IS NULL explicitly (section 1).
        CheckConstraint(
            "http_status IS NULL OR (http_status >= 100 AND http_status <= 599)",
            name="http_status_range",
        ),
        CheckConstraint(
            "records_fetched >= 0 AND records_inserted >= 0", name="records_non_negative"
        ),
        CheckConstraint("attempt_count >= 1", name="attempt_count"),
        # Both sides are true or both are false: a running row has no end
        # time, and a closed row always has one.
        CheckConstraint("(status = 'running') = (finished_at IS NULL)", name="running_unfinished"),
        CheckConstraint(
            "finished_at IS NULL OR finished_at >= started_at", name="finished_after_started"
        ),
        CheckConstraint(
            "(period_start IS NULL AND period_end IS NULL) OR "
            "(period_start IS NOT NULL AND period_end IS NOT NULL AND period_end >= period_start)",
            name="period_pair",
        ),
        CheckConstraint(
            "job_name NOT IN ('backfill_images','backfill_weather') OR period_start IS NOT NULL",
            name="backfill_period",
        ),
        # Serves the health endpoint: newest row, newest success and failures
        # since, per source and job. Newest first, hence DESC.
        Index(
            "ix_api_collection_logs_source_job_started",
            "source",
            "job_name",
            text("started_at DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True, nullable=False
    )
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    job_name: Mapped[str] = mapped_column(String(24), nullable=False)
    # Always left to the database default. If the worker sent its own clock
    # time and that clock ran behind the server's, a run that fails at once
    # could end "before" it started and the closing UPDATE would be refused.
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Set in SQL by the closing statement (finished_at = now()), for the same reason.
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(8), nullable=False, server_default=text("'running'"))
    http_status: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    records_fetched: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    records_inserted: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    attempt_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("1")
    )
    # Never contains a key or a token.
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # First and last Singapore-local date a back-fill batch covered, both inclusive.
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)


class TrafficImage(Base):
    """Metadata of one camera image that was fetched. The JPEG itself is a file.

    A row is inserted only after the file was saved or skipped as a duplicate.
    After insert only status and storage_path change. collection_log_id can
    also become NULL, but only through the database's SET NULL rule when its
    log row is deleted.
    """

    __tablename__ = "traffic_images"
    __table_args__ = (
        # Stops the same frame being stored twice (inserts use ON CONFLICT DO
        # NOTHING). Read backwards it also gives a camera's latest frame.
        UniqueConstraint(
            "camera_id", "captured_at", name="uq_traffic_images_camera_id_captured_at"
        ),
        CheckConstraint("content_md5 ~ '^[0-9a-f]{32}$'", name="content_md5_hex"),
        CheckConstraint(
            "(width IS NULL OR width > 0) AND (height IS NULL OR height > 0)",
            name="dimensions_positive",
        ),
        CheckConstraint(
            "file_size_bytes IS NULL OR file_size_bytes > 0", name="file_size_positive"
        ),
        CheckConstraint(sql_in("status", IMAGE_STATUSES), name="status"),
        CheckConstraint("status <> 'pending' OR storage_path IS NOT NULL", name="pending_has_file"),
        CheckConstraint("status <> 'expired' OR storage_path IS NULL", name="expired_no_file"),
        CheckConstraint(
            "status = 'invalid' OR (width IS NOT NULL AND height IS NOT NULL)", name="size_known"
        ),
        # Partial indexes: each covers only the rows its job looks for, so it
        # stays small while the table grows by about 1,700 rows a day.
        Index(
            "ix_traffic_images_pending",
            "captured_at",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_traffic_images_has_file",
            "fetched_at",
            postgresql_where=text("storage_path IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True, nullable=False
    )
    camera_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("cameras.id", ondelete="RESTRICT"), nullable=False
    )
    # The capture time given by the source. Fetch time is never used in its place.
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Stored without its query string: the links expire and may carry a signature.
    source_url: Mapped[str] = mapped_column(String(500), nullable=False)
    # A key relative to IMAGE_STORAGE_DIR, never an absolute path. NULL means
    # no file is held (deleted by retention, lost, or never downloaded).
    storage_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    content_md5: Mapped[str] = mapped_column(CHAR(32), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, server_default=text("'pending'")
    )
    # Audit only: which collector run fetched the image.
    collection_log_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("api_collection_logs.id", ondelete="SET NULL"), nullable=True
    )


class TrafficRecord(Base):
    """The features extracted from one region of one image.

    In the demonstration database only, a row can instead be one generated
    value set per placeholder region and 5-minute bucket; data_source says
    which kind a row is. Rows are immutable: a row is never updated. Running a
    newer detector over an old image adds a row, it does not overwrite one.
    """

    __tablename__ = "traffic_records"
    __table_args__ = (
        # Constrains real rows only. NULL values count as different from each
        # other, so synthetic rows (image_id and detector version are NULL)
        # are covered by the partial unique index below instead.
        UniqueConstraint(
            "image_id",
            "camera_region_id",
            "detector_model_version_id",
            name="uq_traffic_records_image_region_detector",
        ),
        CheckConstraint(sql_in("direction", DIRECTIONS), name="direction"),
        CheckConstraint(
            "car_count >= 0 AND motorcycle_count >= 0 AND bus_count >= 0 "
            "AND heavy_vehicle_count >= 0 AND total_vehicle_count >= 0",
            name="counts_non_negative",
        ),
        CheckConstraint(
            "total_vehicle_count = car_count + motorcycle_count + bus_count + heavy_vehicle_count",
            name="total",
        ),
        # Every range has an upper bound as well as a lower one: PostgreSQL
        # sorts NaN above every number, so "x >= 0" alone would accept NaN.
        CheckConstraint("vehicle_density >= 0 AND vehicle_density <= 1", name="density_range"),
        CheckConstraint(
            "median_spacing IS NULL OR (median_spacing >= 0 AND median_spacing <= 1)",
            name="spacing_range",
        ),
        CheckConstraint(
            "congestion_score IS NULL OR (congestion_score >= 0 AND congestion_score <= 100)",
            name="score_range",
        ),
        CheckConstraint(
            "mean_detection_confidence IS NULL OR "
            "(mean_detection_confidence >= 0 AND mean_detection_confidence <= 1)",
            name="confidence_range",
        ),
        CheckConstraint(
            "detections IS NULL OR jsonb_typeof(detections) = 'array'", name="detections_array"
        ),
        # "< 'Infinity'" refuses both Infinity and NaN.
        CheckConstraint(
            "inference_ms IS NULL OR (inference_ms >= 0 AND inference_ms < 'Infinity')",
            name="inference_ms",
        ),
        CheckConstraint(sql_in("data_source", DATA_SOURCES), name="data_source"),
        # A real row always names its image and its detector version; a
        # synthetic row never does.
        CheckConstraint(
            "(data_source = 'real' AND image_id IS NOT NULL "
            "AND detector_model_version_id IS NOT NULL) "
            "OR (data_source = 'synthetic' AND image_id IS NULL "
            "AND detector_model_version_id IS NULL)",
            name="provenance",
        ),
        # Makes the generator loader safe to repeat. An insert that relies on
        # it must repeat the WHERE clause:
        # ON CONFLICT (camera_region_id, observed_at)
        #     WHERE data_source = 'synthetic' DO NOTHING
        Index(
            "uq_traffic_records_synthetic_region_time",
            "camera_region_id",
            "observed_at",
            unique=True,
            postgresql_where=text("data_source = 'synthetic'"),
        ),
        # The most common read: one checkpoint's time series, newest first.
        Index(
            "ix_traffic_records_loc_dir_time",
            "location_id",
            "direction",
            text("observed_at DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True, nullable=False
    )
    # NULL exactly for a synthetic row (ck_traffic_records_provenance).
    image_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("traffic_images.id", ondelete="CASCADE"), nullable=True
    )
    camera_region_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("camera_regions.id", ondelete="RESTRICT"), nullable=False
    )
    # location_id and direction are copied from the region, so that reading a
    # checkpoint's time series needs no join. One repository function writes
    # this table and does the copying: add_traffic_record() in
    # app/repositories/traffic_records.py.
    location_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    # Real row: the image's captured_at. Synthetic row: start of the 5-minute bucket.
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    car_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    motorcycle_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    bus_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    heavy_vehicle_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    total_vehicle_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    vehicle_density: Mapped[float] = mapped_column(REAL, nullable=False)
    # NULL when fewer than 3 vehicles were detected.
    median_spacing: Mapped[float | None] = mapped_column(REAL, nullable=True)
    # A proxy for classifying congestion, never a waiting-time label. NULL
    # until reference values exist.
    congestion_score: Mapped[float | None] = mapped_column(REAL, nullable=True)
    is_saturated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    mean_detection_confidence: Mapped[float | None] = mapped_column(REAL, nullable=True)
    # none_as_null=True: Python None is stored as SQL NULL ("boxes not kept").
    # Without it SQLAlchemy would store the JSON value null, which is a
    # different thing and would fail ck_traffic_records_detections_array.
    detections: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    inference_ms: Mapped[float | None] = mapped_column(REAL, nullable=True)
    # NULL exactly for a synthetic row (ck_traffic_records_provenance).
    detector_model_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=True
    )
    # No default on purpose: a writer that forgets the marker must fail.
    data_source: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class WeatherRecord(Base):
    """One set of Open-Meteo values for one area (SG or JB) and one valid time.

    These are grid-cell model values, not measurements. A value the source did
    not supply is stored as NULL, never as zero. Rows are immutable: the first
    value stored for an area and time wins (ON CONFLICT DO NOTHING).
    """

    __tablename__ = "weather_records"
    __table_args__ = (
        # Also the index for the as-of join and the latest-value read.
        UniqueConstraint("area_code", "valid_at", name="uq_weather_records_area_code_valid_at"),
        CheckConstraint(sql_in("area_code", AREA_CODES), name="area_code"),
        CheckConstraint("interval_seconds > 0", name="interval_positive"),
        # Refuses NaN and both infinities without inventing a temperature range.
        CheckConstraint(
            "temperature_c IS NULL OR (temperature_c > '-Infinity' AND temperature_c < 'Infinity')",
            name="temperature_finite",
        ),
        CheckConstraint(
            "rainfall_mm IS NULL OR (rainfall_mm >= 0 AND rainfall_mm < 'Infinity')",
            name="rainfall_non_negative",
        ),
        CheckConstraint(
            "precipitation_mm IS NULL OR (precipitation_mm >= 0 AND precipitation_mm < 'Infinity')",
            name="precipitation_non_negative",
        ),
        CheckConstraint(
            "relative_humidity_pct IS NULL OR "
            "(relative_humidity_pct >= 0 AND relative_humidity_pct <= 100)",
            name="humidity_range",
        ),
        CheckConstraint(
            "wind_speed_kmh IS NULL OR (wind_speed_kmh >= 0 AND wind_speed_kmh < 'Infinity')",
            name="wind_non_negative",
        ),
        CheckConstraint(
            "weather_code IS NULL OR (weather_code >= 0 AND weather_code <= 99)",
            name="weather_code_range",
        ),
        CheckConstraint(sql_in("source", WEATHER_SOURCES), name="source"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True, nullable=False
    )
    area_code: Mapped[str] = mapped_column(String(2), nullable=False)
    # The time the values are valid for, not the time they were fetched.
    valid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The period a sum such as rainfall covers (900 for a live row was seen,
    # 3600 for an hourly archive row). Rainfall is divided by it before use.
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    temperature_c: Mapped[float | None] = mapped_column(REAL, nullable=True)
    rainfall_mm: Mapped[float | None] = mapped_column(REAL, nullable=True)
    precipitation_mm: Mapped[float | None] = mapped_column(REAL, nullable=True)
    relative_humidity_pct: Mapped[float | None] = mapped_column(REAL, nullable=True)
    wind_speed_kmh: Mapped[float | None] = mapped_column(REAL, nullable=True)
    # WMO weather code.
    weather_code: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
