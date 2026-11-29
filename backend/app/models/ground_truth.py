"""Models for ground truth: measured waiting times and field throughput counts.

Tables (docs/database_design.md, section 4.5):
  wait_observations        measured waiting times, the only source of
                           waiting-time labels for training and evaluation
  throughput_observations  vehicles counted past a line over a known period,
                           the throughput value Little's Law needs

How to read a model in this file:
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

import uuid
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
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.vocab import (
    DIRECTIONS,
    QUALITY_STATUSES,
    THROUGHPUT_SOURCES,
    THROUGHPUT_TRAVEL_MODES,
    WAIT_SOURCES,
    WAIT_TRAVEL_MODES,
    sql_in,
)


class WaitObservation(Base):
    """One measured waiting time of one vehicle at one checkpoint.

    The measured values (location_id, direction, travel_mode, observed_at,
    cleared_at, wait_minutes, source) never change after insert; a wrong row
    is rejected and entered again. Only quality_status, quality_notes and
    reviewed_at change, through the review endpoint. user_id can also become
    NULL, but only through the database's SET NULL rule when the account is
    deleted, so that deleting an account does not delete ground truth.
    """

    __tablename__ = "wait_observations"
    __table_args__ = (
        CheckConstraint(sql_in("direction", DIRECTIONS), name="direction"),
        CheckConstraint(sql_in("travel_mode", WAIT_TRAVEL_MODES), name="travel_mode"),
        CheckConstraint(sql_in("source", WAIT_SOURCES), name="source"),
        CheckConstraint(sql_in("quality_status", QUALITY_STATUSES), name="quality_status"),
        # The upper bound also keeps NaN out: PostgreSQL sorts NaN above
        # every number, so "wait_minutes >= 0" alone would accept it.
        CheckConstraint("wait_minutes >= 0 AND wait_minutes <= 600", name="wait_range"),
        # Both sides are true or both are false: a clearance time is stored
        # for a field timing and only for a field timing.
        CheckConstraint(
            "(cleared_at IS NOT NULL) = (source = 'field_timing')", name="cleared_iff_field_timing"
        ),
        # The stored wait must equal the time between the two timestamps. The
        # 0.01-minute tolerance covers rounding to 2 decimals.
        CheckConstraint(
            "cleared_at IS NULL OR (cleared_at >= observed_at AND "
            "abs(wait_minutes - EXTRACT(EPOCH FROM (cleared_at - observed_at)) / 60.0) <= 0.01)",
            name="cleared_consistent",
        ),
        CheckConstraint(
            "source <> 'synthetic' OR (user_id IS NULL AND reviewed_at IS NULL)",
            name="synthetic_unattributed",
        ),
        CheckConstraint(
            "reviewed_at IS NULL OR quality_status IN ('accepted','rejected')", name="review_final"
        ),
        CheckConstraint(
            "quality_status <> 'rejected' OR reviewed_at IS NOT NULL", name="rejected_reviewed"
        ),
        # Makes a retried POST idempotent (the API answers 409 with the stored
        # row) and, being partial, lets a rejected row be entered again. Rows
        # whose user_id is NULL are not constrained, because NULL values count
        # as different from each other.
        Index(
            "uq_wait_observations_user_slot",
            "user_id",
            "location_id",
            "direction",
            "observed_at",
            unique=True,
            postgresql_where=text("quality_status <> 'rejected'"),
        ),
        Index(
            "ix_wait_observations_location_direction_observed",
            "location_id",
            "direction",
            "observed_at",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True, nullable=False
    )
    location_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    # Clearance times differ by mode and are never averaged together.
    travel_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    # The moment the vehicle joined the queue.
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The moment it left the last control point. Field timings only.
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The label. NUMERIC, so it arrives in Python as a Decimal, not a float.
    wait_minutes: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    # No default on purpose: the server decides the source from the user's
    # role on every request, and a writer that forgets it must fail.
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    quality_status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'pending'")
    )
    # Codes written by the automatic rule, the review endpoint or the
    # generator loader. Never free text from the reporter.
    quality_notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # Set only by the admin review endpoint.
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ThroughputObservation(Base):
    """Vehicles counted past a reference line over a known period.

    Rows are immutable: a row is never updated. A mistyped row is deleted by
    the admin endpoint and entered again. There is no user_id and no review
    column, because a throughput count is never a training label.
    """

    __tablename__ = "throughput_observations"
    __table_args__ = (
        # Also the index for the "latest count" read.
        UniqueConstraint(
            "location_id",
            "direction",
            "travel_mode",
            "observed_at",
            name="uq_throughput_observations_slot",
        ),
        CheckConstraint(sql_in("direction", DIRECTIONS), name="direction"),
        CheckConstraint(sql_in("travel_mode", THROUGHPUT_TRAVEL_MODES), name="travel_mode"),
        CheckConstraint("vehicles_counted >= 0", name="vehicles"),
        # The one-hour upper bound guards against typing errors.
        CheckConstraint("period_seconds > 0 AND period_seconds <= 3600", name="period"),
        CheckConstraint("lanes_open IS NULL OR lanes_open >= 1", name="lanes"),
        CheckConstraint(sql_in("source", THROUGHPUT_SOURCES), name="source"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True), primary_key=True, nullable=False
    )
    location_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    # "mixed" means every vehicle past the line, whatever its class.
    travel_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    # Start of the counting period.
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # May be 0: that is a real observation.
    vehicles_counted: Mapped[int] = mapped_column(Integer, nullable=False)
    period_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    # NULL means not visible or not recorded; it is never 0.
    lanes_open: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    source: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'field_count'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
