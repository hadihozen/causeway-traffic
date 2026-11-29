"""Initial schema: the 19 tables of docs/database_design.md.

Revision ID: 0001
Revises:
Create Date: 2026-11-12

This is the first migration. upgrade() creates every table, constraint and
index of the specification (docs/database_design.md, section 4), in the
parents-before-children order of its section 10.2. downgrade() removes them
again in the reverse order.

How to run it (PowerShell, .venv active, from the project root):
    alembic -c backend\\alembic.ini upgrade head         create the tables
    alembic -c backend\\alembic.ini downgrade base       remove them again
    alembic -c backend\\alembic.ini upgrade head --sql   only print the SQL

How to read it:
  - It is typed by hand from the specification, table by table, with the
    columns in the order of each column table, so the two can be read side by
    side. The models in backend/app/models describe the same tables for the
    Python code; this file is what actually creates them.
  - Every constraint and index name is written in full inside op.f("...").
    op.f() tells Alembic the name is already final. Without it the naming
    convention of app/database/base.py would be applied a second time and a
    CHECK would end up as "ck_users_ck_users_role".
  - The allowed values of each vocabulary are written out as SQL text here and
    are NOT imported from app/models/vocab.py. A migration is a frozen record
    of what was done to the database on a given day: it must keep meaning the
    same thing when the Python code changes later. A changed value list is a
    new migration that drops one CHECK and creates it again.
  - "nullable" is written on every column, so nothing depends on a default.
  - A CHECK that reads a nullable column says "IS NULL OR ..." explicitly,
    because PostgreSQL accepts a row when a CHECK evaluates to NULL.

Status: written without being run. The first "alembic upgrade head" and the
Phase 2 database tests are its first check.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# Revision identifiers, used by Alembic to put the migrations in order.
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the 19 tables with their constraints and indexes."""
    # ------------------------------------------------------------------
    # Step 1: users
    # ------------------------------------------------------------------
    op.create_table(
        "users",
        # A random UUID made by PostgreSQL, not a counter: the id travels in
        # the access token and the next user's id must not be guessable.
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("display_name", sa.String(length=80), nullable=True),
        sa.Column("is_guest", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("role", sa.String(length=20), server_default=sa.text("'user'"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        # There is no trigger: the ORM sets updated_at on an UPDATE, and an
        # upsert or hand-written SQL must set it itself.
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.CheckConstraint(
            "role IN ('user', 'field_surveyor', 'admin')",
            name=op.f("ck_users_role"),
        ),
        sa.CheckConstraint(
            "is_guest OR (email IS NOT NULL AND password_hash IS NOT NULL)",
            name=op.f("ck_users_guest_or_credentials"),
        ),
        sa.CheckConstraint(
            "NOT is_guest OR (email IS NULL AND password_hash IS NULL)",
            name=op.f("ck_users_guest_no_credentials"),
        ),
        sa.CheckConstraint(
            "NOT is_guest OR role = 'user'",
            name=op.f("ck_users_guest_role"),
        ),
    )
    # A unique index on an expression instead of UNIQUE (email): addresses
    # that differ only in letter case are the same account. Guests (NULL
    # email) do not collide, because NULL values are distinct in an index.
    op.create_index(
        op.f("uq_users_email_lower"),
        "users",
        [sa.text("lower(email)")],
        unique=True,
    )

    # ------------------------------------------------------------------
    # Step 2: locations
    # ------------------------------------------------------------------
    op.create_table(
        "locations",
        # autoincrement=False: a plain SMALLINT with no sequence behind it.
        # Without it SQLAlchemy would create SMALLSERIAL, whose hidden
        # sequence starts at 1 although seed.sql writes the ids 1 to 4 itself.
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("country_code", sa.CHAR(length=2), nullable=False),
        sa.Column("crossing", sa.String(length=12), nullable=False),
        sa.Column("latitude", sa.Double(), nullable=False),
        sa.Column("longitude", sa.Double(), nullable=False),
        sa.Column("has_camera_coverage", sa.Boolean(), nullable=False),
        sa.Column("paired_location_id", sa.SmallInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_locations")),
        sa.UniqueConstraint("code", name=op.f("uq_locations_code")),
        # Makes the pairing one-to-one. Rows with NULL here do not collide.
        sa.UniqueConstraint(
            "paired_location_id",
            name=op.f("uq_locations_paired_location_id"),
        ),
        sa.CheckConstraint(
            "country_code IN ('SG', 'MY')",
            name=op.f("ck_locations_country_code"),
        ),
        sa.CheckConstraint(
            "crossing IN ('CAUSEWAY', 'SECOND_LINK')",
            name=op.f("ck_locations_crossing"),
        ),
        sa.CheckConstraint(
            "latitude >= -90 AND latitude <= 90",
            name=op.f("ck_locations_latitude_range"),
        ),
        sa.CheckConstraint(
            "longitude >= -180 AND longitude <= 180",
            name=op.f("ck_locations_longitude_range"),
        ),
        sa.CheckConstraint(
            "paired_location_id IS NULL OR paired_location_id <> id",
            name=op.f("ck_locations_not_self_paired"),
        ),
    )

    # ------------------------------------------------------------------
    # Step 2a: the self-reference of locations
    # ------------------------------------------------------------------
    # paired_location_id points at another row of the same table. The foreign
    # key is added as its own step, straight after the table exists, so the
    # order of events in this hand-written migration is unambiguous.
    op.create_foreign_key(
        op.f("fk_locations_paired_location_id_locations"),
        "locations",
        "locations",
        ["paired_location_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    # ------------------------------------------------------------------
    # Step 3: model_versions
    # ------------------------------------------------------------------
    op.create_table(
        "model_versions",
        # GENERATED ALWAYS AS IDENTITY: PostgreSQL makes the id and refuses an
        # insert that supplies its own.
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("model_type", sa.String(length=32), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("artifact_path", sa.String(length=255), nullable=False),
        sa.Column("framework", sa.String(length=20), nullable=False),
        sa.Column("trained_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("training_data_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("training_data_end", sa.DateTime(timezone=True), nullable=True),
        # No default: a writer that forgets the provenance marker must fail.
        sa.Column("training_data_source", sa.String(length=10), nullable=False),
        sa.Column(
            "metrics",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "hyperparameters",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_serving", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_versions")),
        sa.UniqueConstraint(
            "model_type",
            "version",
            name=op.f("uq_model_versions_type_version"),
        ),
        sa.CheckConstraint(
            "model_type IN ('detector', 'historical_average', 'random_forest', 'lstm', "
            "'paired_estimate', 'littles_law')",
            name=op.f("ck_model_versions_model_type"),
        ),
        sa.CheckConstraint(
            "framework IN ('ultralytics', 'onnxruntime', 'pytorch', 'sklearn', 'none')",
            name=op.f("ck_model_versions_framework"),
        ),
        sa.CheckConstraint(
            "training_data_source IN ('real', 'synthetic')",
            name=op.f("ck_model_versions_training_data_source"),
        ),
        sa.CheckConstraint(
            "training_data_start IS NULL OR training_data_end IS NULL "
            "OR training_data_end >= training_data_start",
            name=op.f("ck_model_versions_training_window"),
        ),
        sa.CheckConstraint(
            "NOT is_serving OR model_type IN ('historical_average','random_forest','lstm')",
            name=op.f("ck_model_versions_serving_is_forecaster"),
        ),
        sa.CheckConstraint(
            "NOT is_serving OR is_active",
            name=op.f("ck_model_versions_serving_is_active"),
        ),
        # NOT NULL alone does not stop the JSON value null, a list or a
        # string; these two CHECKs make each column always a JSON object.
        sa.CheckConstraint(
            "jsonb_typeof(metrics) = 'object'",
            name=op.f("ck_model_versions_metrics_object"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(hyperparameters) = 'object'",
            name=op.f("ck_model_versions_hyperparameters_object"),
        ),
    )
    # Partial unique index: among the rows WHERE is_active, a model type may
    # appear once. So there is at most one active version per type.
    op.create_index(
        op.f("uq_model_versions_active_per_type"),
        "model_versions",
        ["model_type"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    # Every indexed row holds the value true, so a second serving row would be
    # a duplicate. At most one serving forecaster in the whole table.
    op.create_index(
        op.f("uq_model_versions_one_serving"),
        "model_versions",
        ["is_serving"],
        unique=True,
        postgresql_where=sa.text("is_serving"),
    )

    # ------------------------------------------------------------------
    # Step 4: api_collection_logs
    # ------------------------------------------------------------------
    op.create_table(
        "api_collection_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("job_name", sa.String(length=24), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "status",
            sa.String(length=8),
            server_default=sa.text("'running'"),
            nullable=False,
        ),
        sa.Column("http_status", sa.SmallInteger(), nullable=True),
        sa.Column("records_fetched", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("records_inserted", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("attempt_count", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_api_collection_logs")),
        sa.CheckConstraint(
            "source IN ('lta_datamall', 'datagovsg', 'open_meteo', 'open_meteo_archive', "
            "'nager_date', 'holidays_library', 'school_calendar_csv')",
            name=op.f("ck_api_collection_logs_source"),
        ),
        sa.CheckConstraint(
            "job_name IN ('collect_images', 'sync_weather', 'sync_holidays', "
            "'backfill_images', 'backfill_weather')",
            name=op.f("ck_api_collection_logs_job_name"),
        ),
        sa.CheckConstraint(
            "status IN ('running', 'success', 'partial', 'failed')",
            name=op.f("ck_api_collection_logs_status"),
        ),
        sa.CheckConstraint(
            "http_status IS NULL OR (http_status >= 100 AND http_status <= 599)",
            name=op.f("ck_api_collection_logs_http_status_range"),
        ),
        sa.CheckConstraint(
            "records_fetched >= 0 AND records_inserted >= 0",
            name=op.f("ck_api_collection_logs_records_non_negative"),
        ),
        sa.CheckConstraint(
            "attempt_count >= 1",
            name=op.f("ck_api_collection_logs_attempt_count"),
        ),
        # Both sides are true or both are false: a running row has no end
        # time, and a closed row always has one.
        sa.CheckConstraint(
            "(status = 'running') = (finished_at IS NULL)",
            name=op.f("ck_api_collection_logs_running_unfinished"),
        ),
        sa.CheckConstraint(
            "finished_at IS NULL OR finished_at >= started_at",
            name=op.f("ck_api_collection_logs_finished_after_started"),
        ),
        sa.CheckConstraint(
            "(period_start IS NULL AND period_end IS NULL) OR "
            "(period_start IS NOT NULL AND period_end IS NOT NULL AND period_end >= period_start)",
            name=op.f("ck_api_collection_logs_period_pair"),
        ),
        sa.CheckConstraint(
            "job_name NOT IN ('backfill_images','backfill_weather') OR period_start IS NOT NULL",
            name=op.f("ck_api_collection_logs_backfill_period"),
        ),
    )
    # For the health endpoint: newest row per source and job first, hence DESC.
    op.create_index(
        op.f("ix_api_collection_logs_source_job_started"),
        "api_collection_logs",
        ["source", "job_name", sa.text("started_at DESC")],
        unique=False,
    )

    # ------------------------------------------------------------------
    # Step 5: holiday_records
    # ------------------------------------------------------------------
    op.create_table(
        "holiday_records",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("country_code", sa.CHAR(length=2), nullable=False),
        sa.Column("holiday_date", sa.Date(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("local_name", sa.String(length=120), nullable=True),
        sa.Column("is_nationwide", sa.Boolean(), nullable=False),
        sa.Column(
            "subdivision_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("is_void", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("notes", sa.String(length=300), nullable=True),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_holiday_records")),
        sa.UniqueConstraint(
            "country_code",
            "holiday_date",
            "name",
            name=op.f("uq_holiday_records_country_code_holiday_date_name"),
        ),
        sa.CheckConstraint(
            "country_code IN ('SG', 'MY')",
            name=op.f("ck_holiday_records_country_code"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(subdivision_codes) = 'array'",
            name=op.f("ck_holiday_records_subdivision_codes_array"),
        ),
        sa.CheckConstraint(
            "source IN ('nager_date', 'holidays_library', 'manual', 'sunday_in_lieu_rule')",
            name=op.f("ck_holiday_records_source"),
        ),
        # A hand-typed row and a void row must both say where the fact comes from.
        sa.CheckConstraint(
            "(source <> 'manual' AND NOT is_void) OR notes IS NOT NULL",
            name=op.f("ck_holiday_records_notes_required"),
        ),
    )

    # ------------------------------------------------------------------
    # Step 6: school_holiday_periods
    # ------------------------------------------------------------------
    op.create_table(
        "school_holiday_periods",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("country_code", sa.CHAR(length=2), nullable=False),
        # An empty string, not NULL, for a country-wide row: two NULL values
        # count as different, so the unique rule would not stop a duplicate.
        sa.Column(
            "subdivision_code",
            sa.String(length=6),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("source_url", sa.String(length=500), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_school_holiday_periods")),
        sa.UniqueConstraint(
            "country_code",
            "subdivision_code",
            "name",
            "start_date",
            name=op.f("uq_school_holiday_periods_period"),
        ),
        sa.CheckConstraint(
            "country_code IN ('SG', 'MY')",
            name=op.f("ck_school_holiday_periods_country_code"),
        ),
        # The % is the LIKE wildcard and is written once. SQLAlchemy doubles
        # it for the psycopg driver, which turns it back into a single one.
        sa.CheckConstraint(
            "subdivision_code = '' OR subdivision_code LIKE (country_code || '-%')",
            name=op.f("ck_school_holiday_periods_subdivision_prefix"),
        ),
        sa.CheckConstraint(
            "end_date >= start_date",
            name=op.f("ck_school_holiday_periods_date_order"),
        ),
    )

    # ------------------------------------------------------------------
    # Step 7: weather_records
    # ------------------------------------------------------------------
    op.create_table(
        "weather_records",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("area_code", sa.String(length=2), nullable=False),
        sa.Column("valid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=False),
        sa.Column("temperature_c", sa.REAL(), nullable=True),
        sa.Column("rainfall_mm", sa.REAL(), nullable=True),
        sa.Column("precipitation_mm", sa.REAL(), nullable=True),
        sa.Column("relative_humidity_pct", sa.REAL(), nullable=True),
        sa.Column("wind_speed_kmh", sa.REAL(), nullable=True),
        sa.Column("weather_code", sa.SmallInteger(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_weather_records")),
        sa.UniqueConstraint(
            "area_code",
            "valid_at",
            name=op.f("uq_weather_records_area_code_valid_at"),
        ),
        sa.CheckConstraint(
            "area_code IN ('SG', 'JB')",
            name=op.f("ck_weather_records_area_code"),
        ),
        sa.CheckConstraint(
            "interval_seconds > 0",
            name=op.f("ck_weather_records_interval_positive"),
        ),
        # "< 'Infinity'" refuses Infinity and also NaN, which PostgreSQL sorts
        # above every number. A lower bound alone would let NaN through.
        sa.CheckConstraint(
            "temperature_c IS NULL OR (temperature_c > '-Infinity' AND temperature_c < 'Infinity')",
            name=op.f("ck_weather_records_temperature_finite"),
        ),
        sa.CheckConstraint(
            "rainfall_mm IS NULL OR (rainfall_mm >= 0 AND rainfall_mm < 'Infinity')",
            name=op.f("ck_weather_records_rainfall_non_negative"),
        ),
        sa.CheckConstraint(
            "precipitation_mm IS NULL OR (precipitation_mm >= 0 AND precipitation_mm < 'Infinity')",
            name=op.f("ck_weather_records_precipitation_non_negative"),
        ),
        sa.CheckConstraint(
            "relative_humidity_pct IS NULL OR "
            "(relative_humidity_pct >= 0 AND relative_humidity_pct <= 100)",
            name=op.f("ck_weather_records_humidity_range"),
        ),
        sa.CheckConstraint(
            "wind_speed_kmh IS NULL OR (wind_speed_kmh >= 0 AND wind_speed_kmh < 'Infinity')",
            name=op.f("ck_weather_records_wind_non_negative"),
        ),
        sa.CheckConstraint(
            "weather_code IS NULL OR (weather_code >= 0 AND weather_code <= 99)",
            name=op.f("ck_weather_records_weather_code_range"),
        ),
        sa.CheckConstraint(
            "source IN ('open_meteo', 'open_meteo_archive')",
            name=op.f("ck_weather_records_source"),
        ),
    )

    # ------------------------------------------------------------------
    # Step 8: user_preferences (needs users, locations)
    # ------------------------------------------------------------------
    op.create_table(
        "user_preferences",
        # The primary key is also the foreign key: that is what limits the
        # table to one row per user.
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("commuter_type", sa.String(length=24), nullable=True),
        sa.Column("usual_direction", sa.String(length=10), nullable=True),
        sa.Column("preferred_location_id", sa.SmallInteger(), nullable=True),
        sa.Column("usual_travel_period", sa.String(length=12), nullable=True),
        sa.Column(
            "onboarding_completed",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_preferences")),
        # CASCADE: the row belongs to the user and goes when the user goes.
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_preferences_user_id_users"),
            ondelete="CASCADE",
        ),
        # RESTRICT: a checkpoint that a row refers to cannot be deleted.
        sa.ForeignKeyConstraint(
            ["preferred_location_id"],
            ["locations.id"],
            name=op.f("fk_user_preferences_preferred_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "commuter_type IS NULL OR commuter_type IN "
            "('daily_commuter', 'frequent_traveller', 'occasional_traveller', 'tourist')",
            name=op.f("ck_user_preferences_commuter_type"),
        ),
        sa.CheckConstraint(
            "usual_direction IS NULL OR usual_direction IN ('SG_TO_MY', 'MY_TO_SG')",
            name=op.f("ck_user_preferences_usual_direction"),
        ),
        sa.CheckConstraint(
            "usual_travel_period IS NULL OR usual_travel_period IN "
            "('night', 'morning', 'afternoon', 'evening', 'varies')",
            name=op.f("ck_user_preferences_usual_travel_period"),
        ),
    )

    # ------------------------------------------------------------------
    # Step 9: notification_settings (needs users)
    # ------------------------------------------------------------------
    op.create_table(
        "notification_settings",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "high_congestion_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "wait_threshold_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        # No default, so the schema carries no invented number of minutes.
        sa.Column("wait_threshold_minutes", sa.SmallInteger(), nullable=True),
        sa.Column("weather_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "holiday_surge_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("push_token", sa.String(length=255), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_notification_settings")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_notification_settings_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "wait_threshold_minutes IS NULL OR "
            "(wait_threshold_minutes >= 1 AND wait_threshold_minutes <= 600)",
            name=op.f("ck_notification_settings_wait_threshold_range"),
        ),
        # The threshold alert cannot be switched on without a threshold.
        sa.CheckConstraint(
            "NOT wait_threshold_enabled OR wait_threshold_minutes IS NOT NULL",
            name=op.f("ck_notification_settings_threshold_set"),
        ),
    )

    # ------------------------------------------------------------------
    # Step 10: refresh_tokens (needs users)
    # ------------------------------------------------------------------
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        # Copied on every rotation. There is no families table, so this is a
        # plain UUID column and not a foreign key.
        sa.Column("family_id", sa.Uuid(), nullable=False),
        # SHA-256 as lower-case hex is always 64 characters, hence CHAR(64).
        sa.Column("token_hash", sa.CHAR(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refresh_tokens")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_refresh_tokens_user_id_users"),
            ondelete="CASCADE",
        ),
        # Also the lookup index for a presented token.
        sa.UniqueConstraint("token_hash", name=op.f("uq_refresh_tokens_token_hash")),
        # Only 64 lower-case hex characters pass, so a raw token can never be
        # stored by mistake.
        sa.CheckConstraint(
            "token_hash ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_refresh_tokens_token_hash_hex"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name=op.f("ck_refresh_tokens_expires_after_created"),
        ),
    )
    op.create_index(
        op.f("ix_refresh_tokens_user_id"),
        "refresh_tokens",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refresh_tokens_family_id"),
        "refresh_tokens",
        ["family_id"],
        unique=False,
    )

    # ------------------------------------------------------------------
    # Step 11: cameras (needs locations)
    # ------------------------------------------------------------------
    op.create_table(
        "cameras",
        # autoincrement=False for the same reason as locations.id: seed.sql
        # writes the ids 1 to 6, so there must be no sequence behind this key.
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("source_camera_id", sa.String(length=16), nullable=False),
        sa.Column("location_id", sa.SmallInteger(), nullable=False),
        sa.Column("description", sa.String(length=200), nullable=False),
        sa.Column("latitude", sa.Double(), nullable=False),
        sa.Column("longitude", sa.Double(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cameras")),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_cameras_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("source_camera_id", name=op.f("uq_cameras_source_camera_id")),
        sa.CheckConstraint(
            "latitude >= -90 AND latitude <= 90",
            name=op.f("ck_cameras_latitude_range"),
        ),
        sa.CheckConstraint(
            "longitude >= -180 AND longitude <= 180",
            name=op.f("ck_cameras_longitude_range"),
        ),
    )

    # ------------------------------------------------------------------
    # Step 12: camera_regions (needs cameras, locations)
    # ------------------------------------------------------------------
    op.create_table(
        "camera_regions",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("camera_id", sa.SmallInteger(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("location_id", sa.SmallInteger(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("polygon", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("lane_axis", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_confirmed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_camera_regions")),
        sa.ForeignKeyConstraint(
            ["camera_id"],
            ["cameras.id"],
            name=op.f("fk_camera_regions_camera_id_cameras"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_camera_regions_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "direction IN ('SG_TO_MY', 'MY_TO_SG')",
            name=op.f("ck_camera_regions_direction"),
        ),
        # CASE form, not "typeof = 'array' AND length >= 3": jsonb_array_length
        # raises an error on a value that is not an array, and PostgreSQL does
        # not promise to evaluate AND from left to right.
        sa.CheckConstraint(
            "CASE WHEN jsonb_typeof(polygon) = 'array' "
            "THEN jsonb_array_length(polygon) >= 3 ELSE false END",
            name=op.f("ck_camera_regions_polygon_shape"),
        ),
        sa.CheckConstraint(
            "CASE WHEN jsonb_typeof(lane_axis) = 'array' "
            "THEN jsonb_array_length(lane_axis) = 2 ELSE false END",
            name=op.f("ck_camera_regions_lane_axis_shape"),
        ),
    )
    # Partial unique index: a name is unique only among a camera's ACTIVE
    # regions, so a replacement row may reuse the name of the row it replaces.
    op.create_index(
        op.f("uq_camera_regions_active_name"),
        "camera_regions",
        ["camera_id", "name"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )

    # ------------------------------------------------------------------
    # Step 13: historical_patterns (needs model_versions, locations)
    # ------------------------------------------------------------------
    op.create_table(
        "historical_patterns",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("model_version_id", sa.Integer(), nullable=False),
        sa.Column("location_id", sa.SmallInteger(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("day_type", sa.String(length=16), nullable=False),
        sa.Column("hour_of_day", sa.SmallInteger(), nullable=False),
        sa.Column("congestion_level", sa.String(length=10), nullable=False),
        sa.Column("low_count", sa.Integer(), nullable=False),
        sa.Column("moderate_count", sa.Integer(), nullable=False),
        sa.Column("high_count", sa.Integer(), nullable=False),
        sa.Column("severe_count", sa.Integer(), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("distinct_dates", sa.SmallInteger(), nullable=False),
        sa.Column("is_fallback", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        # NUMERIC, not REAL: waiting minutes are reported in the thesis and
        # are stored as exact decimals.
        sa.Column("median_wait_minutes", sa.Numeric(precision=5, scale=1), nullable=True),
        sa.Column("wait_sample_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "wait_is_fallback",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_historical_patterns")),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["model_versions.id"],
            name=op.f("fk_historical_patterns_model_version_id_model_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_historical_patterns_location_id_locations"),
            ondelete="RESTRICT",
        ),
        # One row per cell of a version; also the index the planner reads by.
        sa.UniqueConstraint(
            "model_version_id",
            "location_id",
            "direction",
            "day_type",
            "hour_of_day",
            name=op.f("uq_historical_patterns_cell"),
        ),
        sa.CheckConstraint(
            "direction IN ('SG_TO_MY', 'MY_TO_SG')",
            name=op.f("ck_historical_patterns_direction"),
        ),
        sa.CheckConstraint(
            "day_type IN ('WORKING_DAY', 'SATURDAY', 'SUNDAY', 'PUBLIC_HOLIDAY')",
            name=op.f("ck_historical_patterns_day_type"),
        ),
        sa.CheckConstraint(
            "hour_of_day >= 0 AND hour_of_day <= 23",
            name=op.f("ck_historical_patterns_hour_of_day"),
        ),
        sa.CheckConstraint(
            "congestion_level IN ('LOW', 'MODERATE', 'HIGH', 'SEVERE')",
            name=op.f("ck_historical_patterns_congestion_level"),
        ),
        sa.CheckConstraint(
            "low_count >= 0 AND moderate_count >= 0 AND high_count >= 0 AND severe_count >= 0",
            name=op.f("ck_historical_patterns_counts_non_negative"),
        ),
        sa.CheckConstraint(
            "sample_count > 0 "
            "AND sample_count = low_count + moderate_count + high_count + severe_count",
            name=op.f("ck_historical_patterns_sample_sum"),
        ),
        sa.CheckConstraint(
            "distinct_dates >= 1 AND distinct_dates <= sample_count",
            name=op.f("ck_historical_patterns_dates"),
        ),
        # The stored class must really be the most frequent one: its own count
        # has to equal the largest of the four counts.
        sa.CheckConstraint(
            "(CASE congestion_level "
            "WHEN 'LOW' THEN low_count "
            "WHEN 'MODERATE' THEN moderate_count "
            "WHEN 'HIGH' THEN high_count "
            "ELSE severe_count END) "
            "= GREATEST(low_count, moderate_count, high_count, severe_count)",
            name=op.f("ck_historical_patterns_mode"),
        ),
        # Either there is no waiting time at all, or there is one between 0
        # and 600 minutes with at least one label behind it.
        sa.CheckConstraint(
            "(median_wait_minutes IS NULL AND wait_sample_count = 0 AND NOT wait_is_fallback) "
            "OR (median_wait_minutes IS NOT NULL AND median_wait_minutes >= 0 "
            "AND median_wait_minutes <= 600 AND wait_sample_count > 0)",
            name=op.f("ck_historical_patterns_wait"),
        ),
    )

    # ------------------------------------------------------------------
    # Step 14: travel_plans (needs users, locations, model_versions)
    # ------------------------------------------------------------------
    op.create_table(
        "travel_plans",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("planned_departure_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("preferred_location_id", sa.SmallInteger(), nullable=True),
        sa.Column("recommended_location_id", sa.SmallInteger(), nullable=False),
        sa.Column("recommended_departure_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("predicted_wait_minutes", sa.Numeric(precision=5, scale=1), nullable=True),
        sa.Column("congestion_level", sa.String(length=10), nullable=True),
        sa.Column("confidence_level", sa.String(length=12), nullable=False),
        sa.Column(
            "estimated_wait_saving_minutes",
            sa.Numeric(precision=5, scale=1),
            nullable=True,
        ),
        sa.Column("estimate_basis", sa.String(length=20), nullable=False),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("model_version_id", sa.Integer(), nullable=False),
        # No default: every plan lists the options that were compared.
        sa.Column("alternatives", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_travel_plans")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_travel_plans_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["preferred_location_id"],
            ["locations.id"],
            name=op.f("fk_travel_plans_preferred_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recommended_location_id"],
            ["locations.id"],
            name=op.f("fk_travel_plans_recommended_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["model_versions.id"],
            name=op.f("fk_travel_plans_model_version_id_model_versions"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "direction IN ('SG_TO_MY', 'MY_TO_SG')",
            name=op.f("ck_travel_plans_direction"),
        ),
        sa.CheckConstraint(
            "congestion_level IS NULL OR congestion_level IN ('LOW', 'MODERATE', 'HIGH', 'SEVERE')",
            name=op.f("ck_travel_plans_congestion_level"),
        ),
        sa.CheckConstraint(
            "confidence_level IN ('HIGH', 'MEDIUM', 'LOW', 'UNAVAILABLE')",
            name=op.f("ck_travel_plans_confidence_level"),
        ),
        sa.CheckConstraint(
            "predicted_wait_minutes IS NULL OR "
            "(predicted_wait_minutes >= 0 AND predicted_wait_minutes <= 600)",
            name=op.f("ck_travel_plans_wait_range"),
        ),
        # A saving is the difference of two waiting times, so it cannot exist
        # when the recommended option has no waiting time.
        sa.CheckConstraint(
            "estimated_wait_saving_minutes IS NULL OR predicted_wait_minutes IS NOT NULL",
            name=op.f("ck_travel_plans_saving_needs_wait"),
        ),
        # Two bounds, not one: the upper bound is what keeps NaN out.
        sa.CheckConstraint(
            "estimated_wait_saving_minutes IS NULL OR "
            "(estimated_wait_saving_minutes >= -600 AND estimated_wait_saving_minutes <= 600)",
            name=op.f("ck_travel_plans_saving_range"),
        ),
        sa.CheckConstraint(
            "estimate_basis IN ('forecast', 'historical_pattern')",
            name=op.f("ck_travel_plans_estimate_basis"),
        ),
        sa.CheckConstraint(
            "method IN ('lstm', 'random_forest', 'historical_average', 'littles_law', "
            "'paired_estimate')",
            name=op.f("ck_travel_plans_method"),
        ),
        # The four rules below keep the honesty rules true in the stored data,
        # whatever the service code does. A pattern answer is never above LOW.
        sa.CheckConstraint(
            "estimate_basis <> 'historical_pattern' OR confidence_level IN ('LOW','UNAVAILABLE')",
            name=op.f("ck_travel_plans_pattern_confidence"),
        ),
        sa.CheckConstraint(
            "method <> 'paired_estimate' OR confidence_level <> 'HIGH'",
            name=op.f("ck_travel_plans_paired_not_high"),
        ),
        sa.CheckConstraint(
            "estimate_basis <> 'historical_pattern' OR "
            "method IN ('historical_average','paired_estimate')",
            name=op.f("ck_travel_plans_pattern_method"),
        ),
        sa.CheckConstraint(
            "estimate_basis <> 'historical_pattern' OR method <> 'paired_estimate' OR "
            "predicted_wait_minutes IS NULL",
            name=op.f("ck_travel_plans_paired_pattern_no_wait"),
        ),
        sa.CheckConstraint(
            "CASE WHEN jsonb_typeof(alternatives) = 'array' "
            "THEN jsonb_array_length(alternatives) >= 1 ELSE false END",
            name=op.f("ck_travel_plans_alternatives_array"),
        ),
    )
    # For GET /planner/history: one user's plans, newest first.
    op.create_index(
        op.f("ix_travel_plans_user_created"),
        "travel_plans",
        ["user_id", sa.text("created_at DESC")],
        unique=False,
    )

    # ------------------------------------------------------------------
    # Step 15: traffic_images (needs cameras, api_collection_logs)
    # ------------------------------------------------------------------
    op.create_table(
        "traffic_images",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("camera_id", sa.SmallInteger(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("source_url", sa.String(length=500), nullable=False),
        # NULL means no file is held (deleted by retention, lost, or never
        # downloaded).
        sa.Column("storage_path", sa.String(length=300), nullable=True),
        sa.Column("content_md5", sa.CHAR(length=32), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=12),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("collection_log_id", sa.BigInteger(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_traffic_images")),
        sa.ForeignKeyConstraint(
            ["camera_id"],
            ["cameras.id"],
            name=op.f("fk_traffic_images_camera_id_cameras"),
            ondelete="RESTRICT",
        ),
        # SET NULL: the link to the collector run is for audit only, so
        # deleting an old log row must not delete or block the image row.
        sa.ForeignKeyConstraint(
            ["collection_log_id"],
            ["api_collection_logs.id"],
            name=op.f("fk_traffic_images_collection_log_id_api_collection_logs"),
            ondelete="SET NULL",
        ),
        # Stops the same frame being stored twice.
        sa.UniqueConstraint(
            "camera_id",
            "captured_at",
            name=op.f("uq_traffic_images_camera_id_captured_at"),
        ),
        sa.CheckConstraint(
            "content_md5 ~ '^[0-9a-f]{32}$'",
            name=op.f("ck_traffic_images_content_md5_hex"),
        ),
        sa.CheckConstraint(
            "(width IS NULL OR width > 0) AND (height IS NULL OR height > 0)",
            name=op.f("ck_traffic_images_dimensions_positive"),
        ),
        sa.CheckConstraint(
            "file_size_bytes IS NULL OR file_size_bytes > 0",
            name=op.f("ck_traffic_images_file_size_positive"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processed', 'duplicate', 'invalid', 'expired')",
            name=op.f("ck_traffic_images_status"),
        ),
        sa.CheckConstraint(
            "status <> 'pending' OR storage_path IS NOT NULL",
            name=op.f("ck_traffic_images_pending_has_file"),
        ),
        sa.CheckConstraint(
            "status <> 'expired' OR storage_path IS NULL",
            name=op.f("ck_traffic_images_expired_no_file"),
        ),
        sa.CheckConstraint(
            "status = 'invalid' OR (width IS NOT NULL AND height IS NOT NULL)",
            name=op.f("ck_traffic_images_size_known"),
        ),
    )
    # Partial indexes: each covers only the rows its job looks for (the
    # detector's queue, the retention job), so it stays small as the table grows.
    op.create_index(
        op.f("ix_traffic_images_pending"),
        "traffic_images",
        ["captured_at"],
        unique=False,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        op.f("ix_traffic_images_has_file"),
        "traffic_images",
        ["fetched_at"],
        unique=False,
        postgresql_where=sa.text("storage_path IS NOT NULL"),
    )

    # ------------------------------------------------------------------
    # Step 16: traffic_records
    # (needs traffic_images, camera_regions, locations, model_versions)
    # ------------------------------------------------------------------
    op.create_table(
        "traffic_records",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        # image_id and detector_model_version_id are NULL exactly for a
        # synthetic row (ck_traffic_records_provenance below).
        sa.Column("image_id", sa.BigInteger(), nullable=True),
        sa.Column("camera_region_id", sa.Integer(), nullable=False),
        sa.Column("location_id", sa.SmallInteger(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("car_count", sa.SmallInteger(), nullable=False),
        sa.Column("motorcycle_count", sa.SmallInteger(), nullable=False),
        sa.Column("bus_count", sa.SmallInteger(), nullable=False),
        sa.Column("heavy_vehicle_count", sa.SmallInteger(), nullable=False),
        sa.Column("total_vehicle_count", sa.SmallInteger(), nullable=False),
        sa.Column("vehicle_density", sa.REAL(), nullable=False),
        sa.Column("median_spacing", sa.REAL(), nullable=True),
        sa.Column("congestion_score", sa.REAL(), nullable=True),
        sa.Column("is_saturated", sa.Boolean(), nullable=False),
        sa.Column("mean_detection_confidence", sa.REAL(), nullable=True),
        # SQL NULL means "boxes not kept"; an empty array means "none found".
        sa.Column("detections", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("inference_ms", sa.REAL(), nullable=True),
        sa.Column("detector_model_version_id", sa.Integer(), nullable=True),
        # No default: a writer that forgets the provenance marker must fail.
        sa.Column("data_source", sa.String(length=10), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_traffic_records")),
        # CASCADE: the features of an image go when the image row goes.
        sa.ForeignKeyConstraint(
            ["image_id"],
            ["traffic_images.id"],
            name=op.f("fk_traffic_records_image_id_traffic_images"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["camera_region_id"],
            ["camera_regions.id"],
            name=op.f("fk_traffic_records_camera_region_id_camera_regions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_traffic_records_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["detector_model_version_id"],
            ["model_versions.id"],
            name=op.f("fk_traffic_records_detector_model_version_id_model_versions"),
            ondelete="RESTRICT",
        ),
        # One row per region per image per detector version. It constrains
        # real rows only: NULL values count as different from each other, so
        # synthetic rows are covered by the partial unique index below.
        sa.UniqueConstraint(
            "image_id",
            "camera_region_id",
            "detector_model_version_id",
            name=op.f("uq_traffic_records_image_region_detector"),
        ),
        sa.CheckConstraint(
            "direction IN ('SG_TO_MY', 'MY_TO_SG')",
            name=op.f("ck_traffic_records_direction"),
        ),
        sa.CheckConstraint(
            "car_count >= 0 AND motorcycle_count >= 0 AND bus_count >= 0 "
            "AND heavy_vehicle_count >= 0 AND total_vehicle_count >= 0",
            name=op.f("ck_traffic_records_counts_non_negative"),
        ),
        sa.CheckConstraint(
            "total_vehicle_count = car_count + motorcycle_count + bus_count + heavy_vehicle_count",
            name=op.f("ck_traffic_records_total"),
        ),
        sa.CheckConstraint(
            "vehicle_density >= 0 AND vehicle_density <= 1",
            name=op.f("ck_traffic_records_density_range"),
        ),
        sa.CheckConstraint(
            "median_spacing IS NULL OR (median_spacing >= 0 AND median_spacing <= 1)",
            name=op.f("ck_traffic_records_spacing_range"),
        ),
        sa.CheckConstraint(
            "congestion_score IS NULL OR (congestion_score >= 0 AND congestion_score <= 100)",
            name=op.f("ck_traffic_records_score_range"),
        ),
        sa.CheckConstraint(
            "mean_detection_confidence IS NULL OR "
            "(mean_detection_confidence >= 0 AND mean_detection_confidence <= 1)",
            name=op.f("ck_traffic_records_confidence_range"),
        ),
        sa.CheckConstraint(
            "detections IS NULL OR jsonb_typeof(detections) = 'array'",
            name=op.f("ck_traffic_records_detections_array"),
        ),
        # "< 'Infinity'" refuses both Infinity and NaN.
        sa.CheckConstraint(
            "inference_ms IS NULL OR (inference_ms >= 0 AND inference_ms < 'Infinity')",
            name=op.f("ck_traffic_records_inference_ms"),
        ),
        sa.CheckConstraint(
            "data_source IN ('real', 'synthetic')",
            name=op.f("ck_traffic_records_data_source"),
        ),
        # A real row always names its image and its detector version; a
        # synthetic row never does.
        sa.CheckConstraint(
            "(data_source = 'real' AND image_id IS NOT NULL "
            "AND detector_model_version_id IS NOT NULL) "
            "OR (data_source = 'synthetic' AND image_id IS NULL "
            "AND detector_model_version_id IS NULL)",
            name=op.f("ck_traffic_records_provenance"),
        ),
    )
    # Makes the generator loader safe to repeat. An insert that relies on it
    # must repeat the condition: ON CONFLICT (camera_region_id, observed_at)
    # WHERE data_source = 'synthetic' DO NOTHING.
    op.create_index(
        op.f("uq_traffic_records_synthetic_region_time"),
        "traffic_records",
        ["camera_region_id", "observed_at"],
        unique=True,
        postgresql_where=sa.text("data_source = 'synthetic'"),
    )
    # The most common read: one checkpoint's time series, newest first.
    op.create_index(
        op.f("ix_traffic_records_loc_dir_time"),
        "traffic_records",
        ["location_id", "direction", sa.text("observed_at DESC")],
        unique=False,
    )

    # ------------------------------------------------------------------
    # Step 17: wait_observations (needs locations, users)
    # ------------------------------------------------------------------
    op.create_table(
        "wait_observations",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("location_id", sa.SmallInteger(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("travel_mode", sa.String(length=16), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("wait_minutes", sa.Numeric(precision=6, scale=2), nullable=False),
        # No default: the server decides the source from the user's role.
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "quality_status",
            sa.String(length=16),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("quality_notes", sa.String(length=1000), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wait_observations")),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_wait_observations_location_id_locations"),
            ondelete="RESTRICT",
        ),
        # SET NULL, not CASCADE: deleting an account must not delete ground
        # truth. The row stays and only loses its link to the account.
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_wait_observations_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "direction IN ('SG_TO_MY', 'MY_TO_SG')",
            name=op.f("ck_wait_observations_direction"),
        ),
        sa.CheckConstraint(
            "travel_mode IN ('car', 'motorcycle', 'bus', 'other')",
            name=op.f("ck_wait_observations_travel_mode"),
        ),
        sa.CheckConstraint(
            "source IN ('field_timing', 'user_report', 'synthetic')",
            name=op.f("ck_wait_observations_source"),
        ),
        sa.CheckConstraint(
            "quality_status IN ('pending', 'accepted', 'flagged', 'rejected')",
            name=op.f("ck_wait_observations_quality_status"),
        ),
        sa.CheckConstraint(
            "wait_minutes >= 0 AND wait_minutes <= 600",
            name=op.f("ck_wait_observations_wait_range"),
        ),
        # Both sides are true or both are false: a clearance time is stored
        # for a field timing and only for a field timing.
        sa.CheckConstraint(
            "(cleared_at IS NOT NULL) = (source = 'field_timing')",
            name=op.f("ck_wait_observations_cleared_iff_field_timing"),
        ),
        # The stored wait must equal the time between the two timestamps. The
        # 0.01-minute tolerance covers rounding to 2 decimals.
        sa.CheckConstraint(
            "cleared_at IS NULL OR (cleared_at >= observed_at AND "
            "abs(wait_minutes - EXTRACT(EPOCH FROM (cleared_at - observed_at)) / 60.0) <= 0.01)",
            name=op.f("ck_wait_observations_cleared_consistent"),
        ),
        sa.CheckConstraint(
            "source <> 'synthetic' OR (user_id IS NULL AND reviewed_at IS NULL)",
            name=op.f("ck_wait_observations_synthetic_unattributed"),
        ),
        sa.CheckConstraint(
            "reviewed_at IS NULL OR quality_status IN ('accepted','rejected')",
            name=op.f("ck_wait_observations_review_final"),
        ),
        sa.CheckConstraint(
            "quality_status <> 'rejected' OR reviewed_at IS NOT NULL",
            name=op.f("ck_wait_observations_rejected_reviewed"),
        ),
    )
    # Makes a retried POST idempotent and, being partial, lets a rejected row
    # be entered again. Rows whose user_id is NULL are not constrained.
    op.create_index(
        op.f("uq_wait_observations_user_slot"),
        "wait_observations",
        ["user_id", "location_id", "direction", "observed_at"],
        unique=True,
        postgresql_where=sa.text("quality_status <> 'rejected'"),
    )
    op.create_index(
        op.f("ix_wait_observations_location_direction_observed"),
        "wait_observations",
        ["location_id", "direction", "observed_at"],
        unique=False,
    )

    # ------------------------------------------------------------------
    # Step 18: throughput_observations (needs locations)
    # ------------------------------------------------------------------
    op.create_table(
        "throughput_observations",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("location_id", sa.SmallInteger(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("travel_mode", sa.String(length=16), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("vehicles_counted", sa.Integer(), nullable=False),
        sa.Column("period_seconds", sa.Integer(), nullable=False),
        sa.Column("lanes_open", sa.SmallInteger(), nullable=True),
        sa.Column(
            "source",
            sa.String(length=16),
            server_default=sa.text("'field_count'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_throughput_observations")),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_throughput_observations_location_id_locations"),
            ondelete="RESTRICT",
        ),
        # Also the index for the "latest count" read.
        sa.UniqueConstraint(
            "location_id",
            "direction",
            "travel_mode",
            "observed_at",
            name=op.f("uq_throughput_observations_slot"),
        ),
        sa.CheckConstraint(
            "direction IN ('SG_TO_MY', 'MY_TO_SG')",
            name=op.f("ck_throughput_observations_direction"),
        ),
        sa.CheckConstraint(
            "travel_mode IN ('car', 'motorcycle', 'bus', 'mixed')",
            name=op.f("ck_throughput_observations_travel_mode"),
        ),
        sa.CheckConstraint(
            "vehicles_counted >= 0",
            name=op.f("ck_throughput_observations_vehicles"),
        ),
        # The one-hour upper bound guards against typing errors.
        sa.CheckConstraint(
            "period_seconds > 0 AND period_seconds <= 3600",
            name=op.f("ck_throughput_observations_period"),
        ),
        sa.CheckConstraint(
            "lanes_open IS NULL OR lanes_open >= 1",
            name=op.f("ck_throughput_observations_lanes"),
        ),
        sa.CheckConstraint(
            "source IN ('field_count')",
            name=op.f("ck_throughput_observations_source"),
        ),
    )

    # ------------------------------------------------------------------
    # Step 19: prediction_results (needs locations, model_versions,
    # traffic_records)
    # ------------------------------------------------------------------
    op.create_table(
        "prediction_results",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("location_id", sa.SmallInteger(), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("target_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("horizon_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("predicted_wait_minutes", sa.Numeric(precision=5, scale=1), nullable=True),
        sa.Column("wait_lower_minutes", sa.Numeric(precision=5, scale=1), nullable=True),
        sa.Column("wait_upper_minutes", sa.Numeric(precision=5, scale=1), nullable=True),
        sa.Column("congestion_level", sa.String(length=10), nullable=True),
        sa.Column("trend", sa.String(length=12), nullable=True),
        sa.Column("confidence_level", sa.String(length=12), nullable=False),
        sa.Column("confidence_basis", sa.String(length=300), nullable=False),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("model_version_id", sa.Integer(), nullable=False),
        sa.Column("input_traffic_record_id", sa.BigInteger(), nullable=True),
        # No default: a writer that forgets the provenance marker must fail.
        sa.Column("data_source", sa.String(length=10), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prediction_results")),
        sa.ForeignKeyConstraint(
            ["location_id"],
            ["locations.id"],
            name=op.f("fk_prediction_results_location_id_locations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["model_versions.id"],
            name=op.f("fk_prediction_results_model_version_id_model_versions"),
            ondelete="RESTRICT",
        ),
        # SET NULL: a stored forecast keeps its content if the traffic record
        # it was computed from is ever deleted.
        sa.ForeignKeyConstraint(
            ["input_traffic_record_id"],
            ["traffic_records.id"],
            name=op.f("fk_prediction_results_input_traffic_record_id_traffic_records"),
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "location_id",
            "direction",
            "generated_at",
            "horizon_minutes",
            "model_version_id",
            name=op.f("uq_prediction_results_cycle_horizon_version"),
        ),
        sa.CheckConstraint(
            "direction IN ('SG_TO_MY', 'MY_TO_SG')",
            name=op.f("ck_prediction_results_direction"),
        ),
        sa.CheckConstraint(
            "horizon_minutes IN (0, 30, 60, 120)",
            name=op.f("ck_prediction_results_horizon"),
        ),
        sa.CheckConstraint(
            "predicted_wait_minutes IS NULL OR "
            "(predicted_wait_minutes >= 0 AND predicted_wait_minutes <= 600)",
            name=op.f("ck_prediction_results_wait_range"),
        ),
        # In PostgreSQL "NaN >= 0" is true, so NaN is refused by name in the
        # next two constraints. No upper limit in minutes is documented.
        sa.CheckConstraint(
            "wait_lower_minutes IS NULL OR "
            "(wait_lower_minutes >= 0 AND wait_lower_minutes <> 'NaN')",
            name=op.f("ck_prediction_results_lower_non_negative"),
        ),
        sa.CheckConstraint(
            "wait_upper_minutes IS NULL OR wait_upper_minutes <> 'NaN'",
            name=op.f("ck_prediction_results_upper_not_nan"),
        ),
        # Both bounds are stored or neither is.
        sa.CheckConstraint(
            "(wait_lower_minutes IS NULL) = (wait_upper_minutes IS NULL)",
            name=op.f("ck_prediction_results_interval_pair"),
        ),
        sa.CheckConstraint(
            "wait_lower_minutes IS NULL OR predicted_wait_minutes IS NOT NULL",
            name=op.f("ck_prediction_results_interval_needs_wait"),
        ),
        sa.CheckConstraint(
            "wait_lower_minutes IS NULL OR wait_upper_minutes IS NULL "
            "OR wait_lower_minutes <= wait_upper_minutes",
            name=op.f("ck_prediction_results_interval_order"),
        ),
        sa.CheckConstraint(
            "congestion_level IS NULL OR congestion_level IN ('LOW', 'MODERATE', 'HIGH', 'SEVERE')",
            name=op.f("ck_prediction_results_congestion_level"),
        ),
        sa.CheckConstraint(
            "trend IS NULL OR trend IN ('increasing', 'stable', 'decreasing')",
            name=op.f("ck_prediction_results_trend"),
        ),
        sa.CheckConstraint(
            "confidence_level IN ('HIGH', 'MEDIUM', 'LOW', 'UNAVAILABLE')",
            name=op.f("ck_prediction_results_confidence_level"),
        ),
        sa.CheckConstraint(
            "method IN ('lstm', 'random_forest', 'historical_average', 'littles_law', "
            "'paired_estimate')",
            name=op.f("ck_prediction_results_method"),
        ),
        sa.CheckConstraint(
            "data_source IN ('real', 'synthetic')",
            name=op.f("ck_prediction_results_data_source"),
        ),
        # A row must say something: a level, a waiting time, or that no
        # forecast is available.
        sa.CheckConstraint(
            "congestion_level IS NOT NULL OR predicted_wait_minutes IS NOT NULL "
            "OR confidence_level = 'UNAVAILABLE'",
            name=op.f("ck_prediction_results_has_output"),
        ),
        # Honesty rules kept in the data itself: a paired (Malaysian-side)
        # estimate is never HIGH confidence, and anything produced from
        # synthetic data is always UNAVAILABLE.
        sa.CheckConstraint(
            "method <> 'paired_estimate' OR confidence_level <> 'HIGH'",
            name=op.f("ck_prediction_results_paired_not_high"),
        ),
        sa.CheckConstraint(
            "data_source = 'real' OR confidence_level = 'UNAVAILABLE'",
            name=op.f("ck_prediction_results_synthetic_unavailable"),
        ),
    )
    # Serves the join that later scores a forecast against what was observed.
    op.create_index(
        op.f("ix_prediction_results_location_id_direction_target_time"),
        "prediction_results",
        ["location_id", "direction", "target_time"],
        unique=False,
    )


def downgrade() -> None:
    """Remove the 19 tables again, children before parents."""
    # The exact reverse of upgrade(). Dropping a table also drops its indexes,
    # its constraints and its identity sequence, so no separate drop_index or
    # drop_constraint call is needed for them. The one exception is the
    # self-reference of locations, which was added as its own step (2a) and
    # is therefore removed as its own step, before its table.
    #
    # Every row in these tables is deleted with them. Alembic's own table,
    # alembic_version, stays and is left empty.
    op.drop_table("prediction_results")
    op.drop_table("throughput_observations")
    op.drop_table("wait_observations")
    op.drop_table("traffic_records")
    op.drop_table("traffic_images")
    op.drop_table("travel_plans")
    op.drop_table("historical_patterns")
    op.drop_table("camera_regions")
    op.drop_table("cameras")
    op.drop_table("refresh_tokens")
    op.drop_table("notification_settings")
    op.drop_table("user_preferences")
    op.drop_table("weather_records")
    op.drop_table("school_holiday_periods")
    op.drop_table("holiday_records")
    op.drop_table("api_collection_logs")
    op.drop_table("model_versions")
    op.drop_constraint(
        op.f("fk_locations_paired_location_id_locations"),
        "locations",
        type_="foreignkey",
    )
    op.drop_table("locations")
    op.drop_table("users")
