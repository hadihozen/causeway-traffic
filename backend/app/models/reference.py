"""Reference-data models: checkpoints, cameras, camera regions and holiday calendars.

Five tables of docs/database_design.md, section 4.2:
  locations               the four checkpoints (seeded)
  cameras                 the six LTA cameras (seeded)
  camera_regions          hand-drawn road regions inside a camera frame
  holiday_records         public holidays of Singapore and Malaysia
  school_holiday_periods  school holidays as date ranges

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

from datetime import date, datetime

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Double,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.vocab import COUNTRY_CODES, CROSSINGS, DIRECTIONS, HOLIDAY_SOURCES, sql_in

# A note that applies to every column in this file: "nullable=" is always
# written out, even though SQLAlchemy could work it out from the annotation
# (Mapped[str] or Mapped[str | None]). The CREATE TABLE statement then never
# depends on how an annotation is read.


class Location(Base):
    """One of the four checkpoints: WOODLANDS, TUAS, JB_CIQ, SECOND_LINK.

    The rows are reference data written by database/seed.sql and are never
    edited by a user. No column changes after insert outside a migration; the
    one exception is the seed's own second statement, which fills
    paired_location_id once all four rows exist.

    has_camera_coverage and paired_location_id are what the prediction service
    reads to decide that a Malaysian-side figure is a paired estimate.
    """

    __tablename__ = "locations"
    __table_args__ = (
        UniqueConstraint("code", name="uq_locations_code"),
        # Makes the pairing one-to-one: two checkpoints cannot both name the
        # same partner. Rows with NULL here do not collide with each other.
        UniqueConstraint("paired_location_id", name="uq_locations_paired_location_id"),
        CheckConstraint(sql_in("country_code", COUNTRY_CODES), name="country_code"),
        CheckConstraint(sql_in("crossing", CROSSINGS), name="crossing"),
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="latitude_range"),
        CheckConstraint("longitude >= -180 AND longitude <= 180", name="longitude_range"),
        # "IS NULL OR" is written out because a comparison with NULL gives
        # NULL, and PostgreSQL accepts a row whose CHECK is NULL (section 1).
        CheckConstraint(
            "paired_location_id IS NULL OR paired_location_id <> id",
            name="not_self_paired",
        ),
    )

    # autoincrement=False: without it SQLAlchemy would create this key as
    # SMALLSERIAL, with a hidden sequence starting at 1, while seed.sql writes
    # the ids 1 to 4 itself (section 1.2).
    id: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False, nullable=False
    )
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    country_code: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    crossing: Mapped[str] = mapped_column(String(12), nullable=False)
    latitude: Mapped[float] = mapped_column(Double, nullable=False)
    longitude: Mapped[float] = mapped_column(Double, nullable=False)
    # No default on purpose: whoever writes a checkpoint must say whether it
    # has cameras.
    has_camera_coverage: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # The checkpoint at the other end of the same crossing. It points at
    # another row of this same table (a self-reference).
    paired_location_id: Mapped[int | None] = mapped_column(
        SmallInteger,
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Camera(Base):
    """One LTA traffic camera whose images are collected.

    The six rows are reference data written by database/seed.sql. location_id
    says which Singapore checkpoint the camera stands at; what its picture is
    evidence for is decided by its camera_regions rows.

    Only is_active may change outside a migration.
    """

    __tablename__ = "cameras"
    __table_args__ = (
        UniqueConstraint("source_camera_id", name="uq_cameras_source_camera_id"),
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="latitude_range"),
        CheckConstraint("longitude >= -180 AND longitude <= 180", name="longitude_range"),
    )

    # autoincrement=False for the same reason as locations.id: seed.sql
    # writes the ids 1 to 6, so there must be no sequence behind this key.
    id: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False, nullable=False
    )
    # The LTA CameraID. Text, not a number: the data.gov.sg mirror sends it
    # as a string.
    source_camera_id: Mapped[str] = mapped_column(String(16), nullable=False)
    location_id: Mapped[int] = mapped_column(
        SmallInteger,
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    latitude: Mapped[float] = mapped_column(Double, nullable=False)
    longitude: Mapped[float] = mapped_column(Double, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CameraRegion(Base):
    """One hand-drawn road region inside a camera's frame.

    A region is a polygon assigned to one checkpoint and one direction. No
    rows are seeded; they are drawn after a person has inspected the images.

    After insert only is_confirmed and is_active change. camera_id, name,
    location_id, direction, polygon and lane_axis never change: a wrong
    polygon or direction is fixed by setting is_active = false on the row and
    inserting a new one, so the traffic records measured in the old region
    stay tied to what was really used.
    """

    __tablename__ = "camera_regions"
    __table_args__ = (
        # A partial unique index: the name must be unique only among a
        # camera's ACTIVE regions, so a replacement row may reuse the name of
        # the row it replaces. An insert that uses ON CONFLICT against it has
        # to repeat the condition: ON CONFLICT (camera_id, name) WHERE is_active.
        Index(
            "uq_camera_regions_active_name",
            "camera_id",
            "name",
            unique=True,
            postgresql_where=text("is_active"),
        ),
        CheckConstraint(sql_in("direction", DIRECTIONS), name="direction"),
        # CASE form, not "typeof = 'array' AND length >= 3": jsonb_array_length
        # raises an error on a non-array, and PostgreSQL does not promise to
        # evaluate AND from left to right (section 1, "JSON checks").
        CheckConstraint(
            "CASE WHEN jsonb_typeof(polygon) = 'array' "
            "THEN jsonb_array_length(polygon) >= 3 ELSE false END",
            name="polygon_shape",
        ),
        CheckConstraint(
            "CASE WHEN jsonb_typeof(lane_axis) = 'array' "
            "THEN jsonb_array_length(lane_axis) = 2 ELSE false END",
            name="lane_axis_shape",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, Identity(always=True), primary_key=True, nullable=False
    )
    camera_id: Mapped[int] = mapped_column(
        SmallInteger,
        ForeignKey("cameras.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    # The checkpoint the region is evidence for. It may differ from the
    # checkpoint the camera stands at, which is why it is stored here as well.
    location_id: Mapped[int] = mapped_column(
        SmallInteger,
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    # [[x, y], ...] with at least 3 points, in normalised image coordinates
    # (0 to 1), so the polygon survives a change of image resolution.
    # none_as_null=True: Python None is sent as SQL NULL, which NOT NULL then
    # refuses, instead of being stored as the JSON value null (section 1.2).
    polygon: Mapped[list[list[float]]] = mapped_column(JSONB(none_as_null=True), nullable=False)
    # [[x0, y0], [x1, y1]]: two points along the traffic flow, upstream first.
    lane_axis: Mapped[list[list[float]]] = mapped_column(JSONB(none_as_null=True), nullable=False)
    # false until a person has confirmed the checkpoint and direction.
    # Unconfirmed regions are measured but not used for predictions.
    is_confirmed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class HolidayRecord(Base):
    """One public holiday on one date in Singapore or Malaysia.

    Singapore rows come from Nager.Date and Malaysian rows from the
    "holidays" library; a row may also be typed in by hand (source "manual").

    The fetched fields of a row never change after insert. Only is_void and
    notes may change: a fetched date found to be wrong is marked
    is_void = true and kept, because the daily sync would insert a deleted
    row again. Every holiday feature query filters NOT is_void.
    """

    __tablename__ = "holiday_records"
    __table_args__ = (
        UniqueConstraint(
            "country_code",
            "holiday_date",
            "name",
            name="uq_holiday_records_country_code_holiday_date_name",
        ),
        CheckConstraint(sql_in("country_code", COUNTRY_CODES), name="country_code"),
        # NOT NULL alone does not stop a JSON string or object; this does.
        CheckConstraint(
            "jsonb_typeof(subdivision_codes) = 'array'",
            name="subdivision_codes_array",
        ),
        CheckConstraint(sql_in("source", HOLIDAY_SOURCES), name="source"),
        # A hand-typed row and a void row must both say where the fact comes
        # from (the official document and the date it was checked).
        CheckConstraint(
            "(source <> 'manual' AND NOT is_void) OR notes IS NOT NULL",
            name="notes_required",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, Identity(always=True), primary_key=True, nullable=False
    )
    country_code: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    # A local calendar date, not a moment in time, so DATE and not TIMESTAMPTZ.
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    local_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_nationwide: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # ISO 3166-2 codes as strings, for example ["MY-01"] (Johor). An empty
    # array for a nationwide holiday.
    subdivision_codes: Mapped[list[str]] = mapped_column(
        JSONB(none_as_null=True), nullable=False, server_default=text("'[]'::jsonb")
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    is_void: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class SchoolHolidayPeriod(Base):
    """One school-holiday period (a range of dates) in Singapore or Malaysia.

    Kept apart from holiday_records because school holidays and public
    holidays must not be treated as the same thing, and because these rows
    are typed from the education-ministry calendars by hand.

    No row is updated in place. The loader replaces the whole table in one
    transaction: one Core DELETE statement, then the rows of the CSV file.
    """

    __tablename__ = "school_holiday_periods"
    __table_args__ = (
        # A short name: the column-list name would be longer than the 63
        # bytes PostgreSQL allows for an identifier.
        UniqueConstraint(
            "country_code",
            "subdivision_code",
            "name",
            "start_date",
            name="uq_school_holiday_periods_period",
        ),
        CheckConstraint(sql_in("country_code", COUNTRY_CODES), name="country_code"),
        # A subdivision code must belong to its country ("MY-01" for "MY").
        # The % is the LIKE wildcard. SQLAlchemy doubles it for the database
        # driver, which turns it back into one, so it is written once here.
        CheckConstraint(
            "subdivision_code = '' OR subdivision_code LIKE (country_code || '-%')",
            name="subdivision_prefix",
        ),
        CheckConstraint("end_date >= start_date", name="date_order"),
    )

    id: Mapped[int] = mapped_column(
        Integer, Identity(always=True), primary_key=True, nullable=False
    )
    country_code: Mapped[str] = mapped_column(CHAR(2), nullable=False)
    # An empty string, not NULL, for a country-wide row: two NULL values
    # count as different, so the unique rule would not stop a duplicate.
    subdivision_code: Mapped[str] = mapped_column(
        String(6), nullable=False, server_default=text("''")
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Both dates are inclusive: the first and the last day of the holiday.
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_url: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
