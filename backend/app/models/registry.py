"""Model-registry models: trained model versions and the stored historical pattern.

Two tables of docs/database_design.md, section 4.3:
  model_versions       one row per trained or adopted model artifact
  historical_patterns  the Historical Average baseline stored as rows, so the
                       API can answer planner requests without reading the
                       worker's artifact files

Every column, constraint and index below is typed from that section, in the
same order, so this file and the specification can be read side by side.

How the names come out (section 1.1):
  - CHECK: only the short name is written here; the naming convention in
    app/database/base.py puts "ck_<table>_" in front of it.
  - UNIQUE constraints and indexes: the full final name is written here.
  - Primary and foreign keys: no name is written; the convention builds it.

No relationship() is declared in Phase 2. The tables, keys and delete rules
are complete without one, and a later phase adds a relationship when it needs
to walk from one object to another.

Status: written without being run. The Phase 2 tests are its first check.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.vocab import (
    CONGESTION_LEVELS,
    DATA_SOURCES,
    DAY_TYPES,
    DIRECTIONS,
    FRAMEWORKS,
    MODEL_TYPES,
    sql_in,
)

# A note that applies to every column in this file: "nullable=" is always
# written out, even though SQLAlchemy could work it out from the annotation
# (Mapped[str] or Mapped[str | None]). The CREATE TABLE statement then never
# depends on how an annotation is read.


class ModelVersion(Base):
    """One trained or adopted model artifact (a detector, a forecaster, ...).

    A row is registered with is_active = false and is_serving = false. After
    registration ONLY those two flags change; a change to weights, thresholds
    or calibration is a new row with a new version string.

    is_active: the current version of its model type (at most one per type).
    is_serving: the one forecaster whose output is the main forecast (at most
    one in the whole table). The database enforces "at most one", not
    "exactly one".

    The id is not the same in every database, so artifact files and the JSON
    columns of this table name another version by (model_type, version).
    """

    __tablename__ = "model_versions"
    __table_args__ = (
        # Registration relies on this rule:
        # INSERT ... ON CONFLICT (model_type, version) DO NOTHING RETURNING id.
        UniqueConstraint("model_type", "version", name="uq_model_versions_type_version"),
        # Partial unique index: among the rows WHERE is_active, a model type
        # may appear once. Inactive versions are not in the index at all.
        Index(
            "uq_model_versions_active_per_type",
            "model_type",
            unique=True,
            postgresql_where=text("is_active"),
        ),
        # Every indexed row holds the value true, so a second serving row
        # would be a duplicate and is refused.
        Index(
            "uq_model_versions_one_serving",
            "is_serving",
            unique=True,
            postgresql_where=text("is_serving"),
        ),
        CheckConstraint(sql_in("model_type", MODEL_TYPES), name="model_type"),
        CheckConstraint(sql_in("framework", FRAMEWORKS), name="framework"),
        CheckConstraint(
            sql_in("training_data_source", DATA_SOURCES),
            name="training_data_source",
        ),
        # Both ends are nullable, so each is tested with IS NULL first: a
        # comparison with NULL gives NULL, which a CHECK lets through.
        CheckConstraint(
            "training_data_start IS NULL OR training_data_end IS NULL "
            "OR training_data_end >= training_data_start",
            name="training_window",
        ),
        # Only the three candidate forecasters can be the serving model. This
        # list is a rule of its own, not a vocabulary of section 2, so it is
        # written out here.
        CheckConstraint(
            "NOT is_serving OR model_type IN ('historical_average','random_forest','lstm')",
            name="serving_is_forecaster",
        ),
        CheckConstraint("NOT is_serving OR is_active", name="serving_is_active"),
        # NOT NULL alone does not stop the JSON value null, a list or a
        # string; these two CHECKs make the column always a JSON object.
        CheckConstraint("jsonb_typeof(metrics) = 'object'", name="metrics_object"),
        CheckConstraint(
            "jsonb_typeof(hyperparameters) = 'object'",
            name="hyperparameters_object",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, Identity(always=True), primary_key=True, nullable=False
    )
    model_type: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    # A folder or file relative to MODEL_DIR, never an absolute path, so the
    # same row is valid on the student's PC and on the server.
    artifact_path: Mapped[str] = mapped_column(String(255), nullable=False)
    framework: Mapped[str] = mapped_column(String(20), nullable=False)
    # NULL for an adopted pretrained detector, which this project never trained.
    trained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    training_data_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    training_data_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # "real" or "synthetic". No default on purpose: a writer that forgets the
    # provenance marker must fail instead of silently storing "real".
    training_data_source: Mapped[str] = mapped_column(String(10), nullable=False)
    # none_as_null=True: a Python None that reaches the database is sent as
    # SQL NULL, which NOT NULL refuses, and never as the JSON value null
    # (section 1.2). That is what happens with a Core statement such as
    # insert(ModelVersion).values(metrics=None). The ORM constructor is
    # different: ModelVersion(metrics=None) leaves the column out of the
    # INSERT because it has a server default, so '{}' is stored and nothing
    # is refused. A writer therefore always passes a dict, never None. The
    # same holds for hyperparameters.
    metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONB(none_as_null=True), nullable=False, server_default=text("'{}'::jsonb")
    )
    hyperparameters: Mapped[dict[str, Any]] = mapped_column(
        JSONB(none_as_null=True), nullable=False, server_default=text("'{}'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    is_serving: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class HistoricalPattern(Base):
    """One cell of the Historical Average pattern of one model version.

    A cell is one camera checkpoint, direction, day type and local hour. It
    holds the most frequent congestion class in that cell, the counts behind
    it and, where enough labels exist, a median waiting time.

    Rows are immutable: no column changes after insert, and rows are never
    deleted in normal operation. Only the registration script writes them, in
    the same transaction as their model_versions row. A rebuild is a new
    model version with new rows.

    There is no data_source or created_at column: provenance and time come
    from the model_versions row.
    """

    __tablename__ = "historical_patterns"
    __table_args__ = (
        # One row per cell of a version. It is also the index the planner's
        # read uses, so no separate index is needed.
        UniqueConstraint(
            "model_version_id",
            "location_id",
            "direction",
            "day_type",
            "hour_of_day",
            name="uq_historical_patterns_cell",
        ),
        CheckConstraint(sql_in("direction", DIRECTIONS), name="direction"),
        CheckConstraint(sql_in("day_type", DAY_TYPES), name="day_type"),
        CheckConstraint("hour_of_day >= 0 AND hour_of_day <= 23", name="hour_of_day"),
        CheckConstraint(
            sql_in("congestion_level", CONGESTION_LEVELS),
            name="congestion_level",
        ),
        CheckConstraint(
            "low_count >= 0 AND moderate_count >= 0 AND high_count >= 0 AND severe_count >= 0",
            name="counts_non_negative",
        ),
        CheckConstraint(
            "sample_count > 0 "
            "AND sample_count = low_count + moderate_count + high_count + severe_count",
            name="sample_sum",
        ),
        CheckConstraint(
            "distinct_dates >= 1 AND distinct_dates <= sample_count",
            name="dates",
        ),
        # The stored class must really be the most frequent one: its own
        # count has to equal the largest of the four counts.
        CheckConstraint(
            "(CASE congestion_level "
            "WHEN 'LOW' THEN low_count "
            "WHEN 'MODERATE' THEN moderate_count "
            "WHEN 'HIGH' THEN high_count "
            "ELSE severe_count END) "
            "= GREATEST(low_count, moderate_count, high_count, severe_count)",
            name="mode",
        ),
        # Either there is no waiting time at all, or there is one between 0
        # and 600 minutes with at least one label behind it. The upper bound
        # also keeps NaN out, which PostgreSQL sorts above every number.
        CheckConstraint(
            "(median_wait_minutes IS NULL AND wait_sample_count = 0 AND NOT wait_is_fallback) "
            "OR (median_wait_minutes IS NOT NULL AND median_wait_minutes >= 0 "
            "AND median_wait_minutes <= 600 AND wait_sample_count > 0)",
            name="wait",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, Identity(always=True), primary_key=True, nullable=False
    )
    # RESTRICT on both keys: a version or a checkpoint that still has pattern
    # rows cannot be deleted by accident.
    model_version_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("model_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    location_id: Mapped[int] = mapped_column(
        SmallInteger,
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    day_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # Local hour in Asia/Singapore, 0 to 23. A slot key, not a timestamp.
    hour_of_day: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    congestion_level: Mapped[str] = mapped_column(String(10), nullable=False)
    low_count: Mapped[int] = mapped_column(Integer, nullable=False)
    moderate_count: Mapped[int] = mapped_column(Integer, nullable=False)
    high_count: Mapped[int] = mapped_column(Integer, nullable=False)
    severe_count: Mapped[int] = mapped_column(Integer, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    distinct_dates: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # NUMERIC, not REAL: waiting minutes are reported in the thesis, so they
    # are stored as exact decimals. Python receives a Decimal.
    median_wait_minutes: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    wait_sample_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    wait_is_fallback: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
