"""Model for the system's output: every stored forecast.

Table (docs/database_design.md, section 4.6):
  prediction_results  one forecast for one checkpoint, direction and horizon,
                      written by the worker and only read by the API

How to read the model in this file:
  - The columns are in the order of the specification's column table, and the
    Python attribute name is the column name.
  - A CHECK is written with its short name only. The naming convention in
    app/database/base.py adds "ck_<table>_" in front.
  - A UNIQUE constraint and an index are written with their full final name.
  - A foreign key names its parent table as text ("locations.id"), so this
    module does not have to import the module that defines the parent.
  - No relationship() is declared in Phase 2. The foreign keys and their
    delete rules belong to the database.

Status: written without being run. The Phase 2 tests are its first check.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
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
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.vocab import (
    CONFIDENCE_LEVELS,
    CONGESTION_LEVELS,
    DATA_SOURCES,
    DIRECTIONS,
    HORIZON_MINUTES,
    PREDICTION_METHODS,
    TRENDS,
    sql_in,
)


class PredictionResult(Base):
    """One forecast for one checkpoint, direction, worker cycle and horizon.

    Rows are immutable: a row is never updated, so a stored forecast can later
    be compared with what actually happened. Only input_traffic_record_id can
    become NULL, and only through the database's SET NULL rule when that
    traffic record is deleted.
    """

    __tablename__ = "prediction_results"
    __table_args__ = (
        # Read backwards it also serves "latest rows per checkpoint and direction".
        UniqueConstraint(
            "location_id",
            "direction",
            "generated_at",
            "horizon_minutes",
            "model_version_id",
            name="uq_prediction_results_cycle_horizon_version",
        ),
        CheckConstraint(sql_in("direction", DIRECTIONS), name="direction"),
        CheckConstraint(sql_in("horizon_minutes", HORIZON_MINUTES), name="horizon"),
        CheckConstraint(
            "predicted_wait_minutes IS NULL OR "
            "(predicted_wait_minutes >= 0 AND predicted_wait_minutes <= 600)",
            name="wait_range",
        ),
        # NUMERIC accepts the special value NaN, and in PostgreSQL "NaN >= 0"
        # is true, so NaN is refused by name in the next two constraints. No
        # upper limit in minutes is set for the bounds: none is documented.
        CheckConstraint(
            "wait_lower_minutes IS NULL OR "
            "(wait_lower_minutes >= 0 AND wait_lower_minutes <> 'NaN')",
            name="lower_non_negative",
        ),
        CheckConstraint(
            "wait_upper_minutes IS NULL OR wait_upper_minutes <> 'NaN'", name="upper_not_nan"
        ),
        # Both bounds are stored or neither is.
        CheckConstraint(
            "(wait_lower_minutes IS NULL) = (wait_upper_minutes IS NULL)", name="interval_pair"
        ),
        CheckConstraint(
            "wait_lower_minutes IS NULL OR predicted_wait_minutes IS NOT NULL",
            name="interval_needs_wait",
        ),
        # Only "lower is not above upper": a calibrated interval may
        # legitimately not contain the predicted value.
        CheckConstraint(
            "wait_lower_minutes IS NULL OR wait_upper_minutes IS NULL "
            "OR wait_lower_minutes <= wait_upper_minutes",
            name="interval_order",
        ),
        CheckConstraint(
            "congestion_level IS NULL OR " + sql_in("congestion_level", CONGESTION_LEVELS),
            name="congestion_level",
        ),
        CheckConstraint("trend IS NULL OR " + sql_in("trend", TRENDS), name="trend"),
        CheckConstraint(sql_in("confidence_level", CONFIDENCE_LEVELS), name="confidence_level"),
        CheckConstraint(sql_in("method", PREDICTION_METHODS), name="method"),
        CheckConstraint(sql_in("data_source", DATA_SOURCES), name="data_source"),
        # A row must say something: a level, a waiting time, or that no
        # forecast is available.
        CheckConstraint(
            "congestion_level IS NOT NULL OR predicted_wait_minutes IS NOT NULL "
            "OR confidence_level = 'UNAVAILABLE'",
            name="has_output",
        ),
        # Honesty rules kept in the data itself: a paired (Malaysian-side)
        # estimate is never HIGH confidence, and anything produced from
        # synthetic data is always UNAVAILABLE.
        CheckConstraint(
            "method <> 'paired_estimate' OR confidence_level <> 'HIGH'", name="paired_not_high"
        ),
        CheckConstraint(
            "data_source = 'real' OR confidence_level = 'UNAVAILABLE'",
            name="synthetic_unavailable",
        ),
        # Serves the join that later scores a forecast against what was observed.
        Index(
            "ix_prediction_results_location_id_direction_target_time",
            "location_id",
            "direction",
            "target_time",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True, nullable=False
    )
    location_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    # One timestamp shared by all rows of one worker cycle.
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Start of the latest input 5-minute bucket plus the horizon.
    target_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    horizon_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # NULL when there is no defensible waiting-time estimate; the row can
    # still carry a congestion level. NUMERIC arrives in Python as a Decimal.
    predicted_wait_minutes: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    wait_lower_minutes: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    wait_upper_minutes: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    congestion_level: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # NULL at horizon 0 and when there is no usable forecast.
    trend: Mapped[str | None] = mapped_column(String(12), nullable=True)
    confidence_level: Mapped[str] = mapped_column(String(12), nullable=False)
    # In words, where the confidence came from.
    confidence_basis: Mapped[str] = mapped_column(String(300), nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    # Every forecast is traceable to the exact model version that produced it.
    model_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False
    )
    input_traffic_record_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("traffic_records.id", ondelete="SET NULL"), nullable=True
    )
    # No default on purpose: a writer that forgets the marker must fail.
    data_source: Mapped[str] = mapped_column(String(10), nullable=False)
