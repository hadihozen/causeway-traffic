"""Identity and personalisation models: who the user is and what belongs to that user.

Five tables of docs/database_design.md, section 4.1:

  users                  one row per registered or guest account
  user_preferences       the onboarding answers (at most one row per user)
  notification_settings  the alert switches (at most one row per user)
  refresh_tokens         one row per refresh token issued (only its hash is stored)
  travel_plans           every planner request that produced a recommendation

Every column, constraint and index below is typed from that section, in the
same order, with the same names. If one has to change, the specification is
changed first, and a new Alembic migration carries the change to the database.

Three things that are deliberate:

- Foreign keys name their parent as text ("users.id", "locations.id",
  "model_versions.id"), so this module does not import the other model
  modules. The names are resolved through the shared MetaData, which is why
  app/models/__init__.py imports all six modules together.
- No relationship() is declared in Phase 2. The delete rules (CASCADE,
  RESTRICT) are rules of the database, and a relationship() with default
  settings would interfere with them (specification, section 10.1). A user is
  deleted with a Core statement: delete(User).where(User.id == user_id).
- A CHECK that only lists the values of one vocabulary builds its text with
  sql_in() from app/models/vocab.py, so each list is typed once. Every other
  CHECK is the SQL text of the specification, word for word.

Status: written without being run. The Phase 2 tests are its first check.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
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
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.vocab import (
    COMMUTER_TYPES,
    CONFIDENCE_LEVELS,
    CONGESTION_LEVELS,
    DIRECTIONS,
    ESTIMATE_BASES,
    PREDICTION_METHODS,
    ROLES,
    USUAL_TRAVEL_PERIODS,
    sql_in,
)

# How the constraint names below become the names in the database
# (specification, section 1.1; the templates are in app/database/base.py):
#   CheckConstraint(..., name="role")   becomes ck_users_role, because the
#                                       template adds "ck_<table>_" in front.
#   UniqueConstraint and Index          carry their full final name here and it
#                                       is used exactly as written.
#   ForeignKey and the primary key      have no name here; the templates build
#                                       fk_<table>_<column>_<parent> and pk_<table>.
#
# "nullable=" is written on every column even though the Mapped[...] annotation
# already says it. The annotation is for Python and the type checker; the
# explicit argument is what the CREATE TABLE statement is built from, so a
# typing slip can never silently change the database.


class User(Base):
    """One registered or guest account.

    Rows are mutable. A guest who registers keeps the same row and the same
    id: one UPDATE sets is_guest = false, email, password_hash and updated_at
    together, so both guest constraints hold before and after it. The role is
    changed only by the documented SQL statement (specification, section 11),
    never by an endpoint. The id and created_at never change.
    """

    __tablename__ = "users"

    # A random UUID, not a counter: the id travels inside the access token as
    # the "sub" claim, and the next user's id must not be guessable from it.
    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        nullable=False,
        server_default=text("gen_random_uuid()"),
    )
    # NULL for a guest. The service stores the address in lower case.
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    # An Argon2id hash, never a plain-text password. NULL for a guest.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_guest: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    role: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'user'"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    # onupdate works only for an UPDATE sent through the ORM. An upsert
    # (on_conflict_do_update) and hand-written SQL must set updated_at
    # themselves (specification, section 1, "Time"). There is no trigger.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=func.now(),
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(sql_in("role", ROLES), name="role"),
        # The two guest rules are separate constraints on purpose: one says a
        # registered account has both credentials, the other says a guest has
        # neither. Either can be dropped on its own in a later migration.
        CheckConstraint(
            "is_guest OR (email IS NOT NULL AND password_hash IS NOT NULL)",
            name="guest_or_credentials",
        ),
        CheckConstraint(
            "NOT is_guest OR (email IS NULL AND password_hash IS NULL)",
            name="guest_no_credentials",
        ),
        # A guest has no password, so it may never hold a privileged role.
        CheckConstraint("NOT is_guest OR role = 'user'", name="guest_role"),
        # A unique index on an expression, not UNIQUE (email): two addresses
        # that differ only in letter case are the same account. Guests do not
        # collide, because NULL values are distinct in a unique index. The
        # expression is given as text, the form the SQLAlchemy documentation
        # shows for an expression index declared inside the table definition.
        Index("uq_users_email_lower", text("lower(email)"), unique=True),
    )


class UserPreference(Base):
    """The onboarding answers of one user (at most one row per user).

    Rows are mutable: every column except user_id may change. The row is
    created by an upsert on the first PUT /users/preferences, and that upsert
    sets updated_at itself. A NULL answer means "not answered".
    """

    __tablename__ = "user_preferences"

    # The primary key is also the foreign key: that is what limits the table
    # to one row per user without a separate id column.
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    commuter_type: Mapped[str | None] = mapped_column(String(24), nullable=True)
    usual_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # RESTRICT: a checkpoint that a user prefers cannot be deleted by accident.
    preferred_location_id: Mapped[int | None] = mapped_column(
        SmallInteger,
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    usual_travel_period: Mapped[str | None] = mapped_column(String(12), nullable=True)
    onboarding_completed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    # See User.updated_at: onupdate does not cover the upsert that writes this table.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=func.now(),
    )

    # Each CHECK says "IS NULL OR ..." in so many words. PostgreSQL would also
    # accept a NULL without it (a CHECK that evaluates to NULL passes), but the
    # specification wants the NULL case visible in every constraint that reads
    # a nullable column (section 1, "NULL in a CHECK").
    __table_args__ = (
        CheckConstraint(
            "commuter_type IS NULL OR " + sql_in("commuter_type", COMMUTER_TYPES),
            name="commuter_type",
        ),
        CheckConstraint(
            "usual_direction IS NULL OR " + sql_in("usual_direction", DIRECTIONS),
            name="usual_direction",
        ),
        CheckConstraint(
            "usual_travel_period IS NULL OR " + sql_in("usual_travel_period", USUAL_TRAVEL_PERIODS),
            name="usual_travel_period",
        ),
    )


class NotificationSetting(Base):
    """The alert switches and the waiting-time threshold of one user (at most one row).

    Rows are mutable: every column except user_id may change. The row is
    created by an upsert on the first PUT /users/notification-settings, and
    that upsert sets updated_at itself. push_token is never written: the app
    raises local notifications (docs/architecture.md, decision 14).
    """

    __tablename__ = "notification_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    # Every alert is off until the user turns it on.
    high_congestion_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    wait_threshold_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    # No default, so the schema carries no invented number of minutes.
    wait_threshold_minutes: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    weather_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    holiday_surge_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    push_token: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # See User.updated_at: onupdate does not cover the upsert that writes this table.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            "wait_threshold_minutes IS NULL OR "
            "(wait_threshold_minutes >= 1 AND wait_threshold_minutes <= 600)",
            name="wait_threshold_range",
        ),
        # The threshold alert cannot be switched on without a threshold.
        CheckConstraint(
            "NOT wait_threshold_enabled OR wait_threshold_minutes IS NOT NULL",
            name="threshold_set",
        ),
    )


class RefreshToken(Base):
    """One refresh token issued to a user. Only its SHA-256 hash is stored.

    After insert only used_at and revoked_at change, each from NULL to a
    timestamp, once. Every other column is fixed. Expired rows are deleted by
    the API at start-up; the row lifecycle is a service rule (specification,
    section 12.3).
    """

    __tablename__ = "refresh_tokens"

    # ALWAYS: PostgreSQL generates the id and refuses an insert that supplies
    # one. Inside one family a larger id means a later token, and the reuse
    # detection relies on that order.
    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Made by the API (uuid.uuid4()) once per guest creation, login or
    # register; every rotation copies it. There is no families table, so this
    # is a plain UUID column and not a foreign key.
    family_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    # Lower-case hex SHA-256 of the raw token: always exactly 64 characters,
    # which is why the type is CHAR(64) and not VARCHAR.
    token_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    # The API writes its own request timestamp here, so that all timestamps of
    # a row come from one clock. The default is only a fallback.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        # The unique constraint is also the lookup index for a presented token.
        UniqueConstraint("token_hash", name="uq_refresh_tokens_token_hash"),
        # A raw 43-character token can never be stored by mistake: only 64
        # lower-case hex characters pass.
        CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="token_hash_hex"),
        CheckConstraint("expires_at > created_at", name="expires_after_created"),
        Index("ix_refresh_tokens_user_id", "user_id"),
        Index("ix_refresh_tokens_family_id", "family_id"),
    )


class TravelPlan(Base):
    """One planner request that produced a recommendation, as the user was told it.

    Rows are immutable: a plan is never updated after insert, and it is
    deleted only together with its user (ON DELETE CASCADE). The scalar
    columns describe the recommended option; "alternatives" lists every option
    that was compared, recommended option first.
    """

    __tablename__ = "travel_plans"

    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    planned_departure_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    # NULL: the request named no preferred checkpoint.
    preferred_location_id: Mapped[int | None] = mapped_column(
        SmallInteger,
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    recommended_location_id: Mapped[int] = mapped_column(
        SmallInteger,
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    recommended_departure_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    # NUMERIC, not REAL: waiting minutes are reported in the thesis and must
    # not pick up binary rounding. NULL when no defensible waiting time exists.
    predicted_wait_minutes: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True)
    congestion_level: Mapped[str | None] = mapped_column(String(10), nullable=True)
    confidence_level: Mapped[str] = mapped_column(String(12), nullable=False)
    # A difference in checkpoint waiting time only, not in total journey time.
    estimated_wait_saving_minutes: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 1),
        nullable=True,
    )
    # estimate_basis says which table the figure was read from; method says
    # what kind of estimate it is. They are different facts, so both are kept.
    estimate_basis: Mapped[str] = mapped_column(String(20), nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    # RESTRICT: a model version that a stored plan names cannot be deleted.
    model_version_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("model_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # none_as_null=True: Python None is sent as SQL NULL, which NOT NULL then
    # refuses. Without it None would be stored as the JSON value "null" and
    # slip past NOT NULL (specification, section 1.2). Values put in here must
    # be plain JSON types: a Decimal is converted to float and a datetime to
    # ISO 8601 text before the row is written.
    alternatives: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB(none_as_null=True),
        nullable=False,
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )

    __table_args__ = (
        CheckConstraint(sql_in("direction", DIRECTIONS), name="direction"),
        CheckConstraint(
            "congestion_level IS NULL OR " + sql_in("congestion_level", CONGESTION_LEVELS),
            name="congestion_level",
        ),
        CheckConstraint(sql_in("confidence_level", CONFIDENCE_LEVELS), name="confidence_level"),
        CheckConstraint(
            "predicted_wait_minutes IS NULL OR "
            "(predicted_wait_minutes >= 0 AND predicted_wait_minutes <= 600)",
            name="wait_range",
        ),
        # A saving is the difference of two waiting times, so it cannot exist
        # when the recommended option has no waiting time.
        CheckConstraint(
            "estimated_wait_saving_minutes IS NULL OR predicted_wait_minutes IS NOT NULL",
            name="saving_needs_wait",
        ),
        # Two bounds, not one: NaN sorts above every number in PostgreSQL, so
        # only an upper bound keeps it out (specification, section 1).
        CheckConstraint(
            "estimated_wait_saving_minutes IS NULL OR "
            "(estimated_wait_saving_minutes >= -600 AND estimated_wait_saving_minutes <= 600)",
            name="saving_range",
        ),
        CheckConstraint(sql_in("estimate_basis", ESTIMATE_BASES), name="estimate_basis"),
        CheckConstraint(sql_in("method", PREDICTION_METHODS), name="method"),
        # The four rules below keep the honesty rules true in the stored data,
        # whatever the service code does. A pattern answer is never above LOW.
        CheckConstraint(
            "estimate_basis <> 'historical_pattern' OR confidence_level IN ('LOW','UNAVAILABLE')",
            name="pattern_confidence",
        ),
        CheckConstraint(
            "method <> 'paired_estimate' OR confidence_level <> 'HIGH'",
            name="paired_not_high",
        ),
        CheckConstraint(
            "estimate_basis <> 'historical_pattern' OR "
            "method IN ('historical_average','paired_estimate')",
            name="pattern_method",
        ),
        CheckConstraint(
            "estimate_basis <> 'historical_pattern' OR method <> 'paired_estimate' OR "
            "predicted_wait_minutes IS NULL",
            name="paired_pattern_no_wait",
        ),
        # CASE form: jsonb_array_length raises an error on a value that is not
        # an array, and PostgreSQL does not promise to evaluate AND from left
        # to right, so the type test must come first in a CASE.
        CheckConstraint(
            "CASE WHEN jsonb_typeof(alternatives) = 'array' "
            "THEN jsonb_array_length(alternatives) >= 1 ELSE false END",
            name="alternatives_array",
        ),
        # For GET /planner/history: one user's plans, newest first.
        Index("ix_travel_plans_user_created", "user_id", text("created_at DESC")),
    )
