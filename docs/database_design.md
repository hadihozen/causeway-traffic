# Database Design

PostgreSQL 18 is the single persistent store for operational data, the
historical dataset used for model training, and the audit trail of every
prediction.

This file is the **column-level specification of all 19 tables**. The
SQLAlchemy models (Phase 2) and the first, hand-written Alembic migration are
typed from it, so every column has a type and a nullability, and every
constraint and index has its final name. If the implementation has to deviate,
this file is changed first.

**Nothing in this file has been run.** No SQL, model or migration has been
executed on any PostgreSQL server. Every definition is written from the
documents and from knowledge of PostgreSQL, and must be exercised by the
Phase 2 database tests.

The file merges the design decisions settled on 12 November 2026 (session
renewal, the planner pattern, the serving forecaster, synthetic rows,
ground-truth entry and the schema gaps). Section 12 records how conflicts
between them were resolved.

Section numbers changed in this rewrite. Old section 3 (tables) is now
section 4, old 3.6 (open points) is section 5, old 4 is section 6, old 5 is
section 7, old 6 is section 8 and old 7 is section 11. References in other
documents to the old numbers need updating.

## 1. Conventions

| Topic | Rule |
|---|---|
| Schema ownership | Alembic migrations are the only thing that creates or alters tables. `database/init.sql` only prepares the server on first start (it creates the separate test database). `database/seed.sql` holds idempotent reference data. "Idempotent" means it can be run twice and the second run changes nothing. |
| Databases | The same migrations and the same `seed.sql` build four databases: `causeway_traffic` (development, real data), `causeway_traffic_test` (tests), `causeway_traffic_demo` (demonstration, synthetic data, local only) and the hosted database. All four have the same 19 tables. |
| Naming | `snake_case`, plural table names, `id` primary keys, `<table_singular>_id` foreign keys. |
| Keys | `users.id` is a `UUID` (not guessable from a token). High-volume tables use `BIGINT GENERATED ALWAYS AS IDENTITY`; medium tables use `INTEGER GENERATED ALWAYS AS IDENTITY`. An identity column is a column whose value PostgreSQL generates from a sequence; `ALWAYS` means an insert may not supply its own value. `locations.id` and `cameras.id` are plain `SMALLINT` with no identity, because `seed.sql` writes their ids explicitly. Left alone, SQLAlchemy would turn such a key into `SMALLSERIAL` (a `SMALLINT` with a hidden sequence), so both are declared with `autoincrement=False` (section 1.2). |
| Time | Every timestamp is `TIMESTAMPTZ` stored in UTC. Singapore and Johor Bahru are both UTC+8, so local hour and day features are derived as `AT TIME ZONE 'Asia/Singapore'` when features are built and are never stored as naive local time. `created_at` and similar columns default to `now()`. `updated_at` is set by the ORM (`onupdate`); there is no trigger. `onupdate` is a rule on the Python side: it is **not** applied by an upsert written with `on_conflict_do_update`, nor by hand-written SQL. Every upsert therefore sets the column itself, `stmt.on_conflict_do_update(index_elements=["user_id"], set_={..., "updated_at": func.now()})`, and every hand-written `UPDATE` of a table that has the column includes `updated_at = now()`. |
| Enumerations | `VARCHAR` columns with a named `CHECK` constraint, mapped in Python as `String` plus an explicit `CheckConstraint`, so the stored text is the value itself. Native PostgreSQL `ENUM` types are avoided because adding a value needs an `ALTER TYPE`, which complicates migrations. Every closed value list is in section 2. One vocabulary has one `VARCHAR` length in every table that uses it. |
| Measurements | `NUMERIC` for waiting minutes that are reported in the thesis; `REAL` for raw sensor-like features; `DOUBLE PRECISION` for coordinates. |
| Deletion | Reference rows use `ON DELETE RESTRICT`. User-owned rows use `ON DELETE CASCADE`, except `wait_observations.user_id`, which uses `SET NULL` so that a deleted account does not delete ground truth. Section 6 lists the rule of every foreign key. |
| Provenance | Synthetic (generated) data must never be mistaken for observations. It is kept apart in two ways. (1) **Separate database:** synthetic rows are written only to `causeway_traffic_demo`; the real database never receives one. (2) **Four row markers**, kept as a second line of defence because rows leave the database in API responses, dataset files and dumps: `traffic_records.data_source`, `prediction_results.data_source`, `wait_observations.source = 'synthetic'` and `model_versions.training_data_source`. Neither `data_source` column has a default, so a writer that forgets the marker fails. No other table has a marker: in both databases `traffic_images`, `throughput_observations`, `weather_records`, `holiday_records`, `school_holiday_periods` and `api_collection_logs` hold collected or reference data only. `historical_patterns` takes its provenance from `model_versions.training_data_source` through its `NOT NULL` foreign key. `refresh_tokens`, `users` and `travel_plans` hold no measurements. |
| NULL in a CHECK | PostgreSQL accepts a row when a `CHECK` evaluates to true **or to NULL**. A comparison with a `NULL` value gives `NULL`, so a careless `CHECK` lets a `NULL` through. Every `CHECK` in this file that reads a nullable column therefore tests it with `IS NULL` or `IS NOT NULL` explicitly. |
| JSON checks | A `CHECK` on a `JSONB` column that calls `jsonb_array_length` is written in `CASE` form, because that function raises an error on a non-array and PostgreSQL does not promise to evaluate `AND` from left to right. |
| NaN and infinity | `NUMERIC` and `REAL` columns accept the special value `NaN` ("not a number", which NumPy and pandas produce for a missing value), and `REAL` also accepts `Infinity`. PostgreSQL sorts `NaN` above every number, so a `CHECK` with only a lower bound lets it through. Every range `CHECK` on such a column in this file therefore has an upper bound as well, or excludes these values by name. In the `CHECK` texts `'NaN'` and `'Infinity'` are written as plain quoted literals; PostgreSQL reads them in the type of the column they are compared with. Writers convert `NaN` to `None`, which is stored as `NULL`, before any insert. |
| Immutable rows | Several tables are append-only or allow only named columns to change. Each table in section 4 says which. These are rules for the code (with tests); the database does not enforce them. |

### 1.1 Constraint naming

The SQLAlchemy `MetaData` object in `backend/app/database/base.py` carries
this `naming_convention`, so the models and the migration agree on names:

```python
NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}
```

| Kind | Final name | How it is produced |
|---|---|---|
| Primary key | `pk_<table>` | By the convention; no name is written in the model. |
| Foreign key | `fk_<table>_<column>_<referred_table>` | By the convention. Every foreign key in this schema has one column. |
| CHECK | `ck_<table>_<short_name>` | The model passes **only the short name** (`CheckConstraint("...", name="guest_role")`); the convention adds `ck_<table>_`. Passing the full name would double the prefix. |
| UNIQUE constraint or unique index | `uq_<table>_<columns>`, or `uq_<table>_<short_name>` | The model passes the **full name** shown in section 4. A full explicit name is used as written, because the `uq` template has no `constraint_name` token. |
| Other index | `ix_<table>_<columns>`, or `ix_<table>_<short_name>` | As for `uq`: the full name is passed explicitly. |

Rules for the `uq` and `ix` names:

1. A name that one of the settled decisions already fixed is kept as written,
   because service code and other documents quote it (for example
   `uq_wait_observations_user_slot`, which the API maps to HTTP 409).
   (Update, 25 November 2026: as built in Phase 6 the API answers 200 with the stored row for a taken slot, not 409 (a new row is 201); seen again in the Phase 10 test-mode runs.)
2. Any other name is the column list joined by underscores.
3. Where the column list would exceed PostgreSQL's limit of 63 bytes for an
   identifier, or the index is partial or on an expression, a short
   descriptive name replaces the column list.

No name in this file is longer than 63 bytes, and no name is used twice.

In the hand-written migration every constraint and index is written with its
full final name wrapped in `op.f("...")`, which tells Alembic the name is
already final and must not be passed through the convention again. That
`op.f` is needed for this is from the Alembic documentation as remembered; it
is confirmed at the first `alembic upgrade head` in Phase 2.

Three terms used below:

- A **partial index** covers only the rows that match its `WHERE` clause. A
  partial *unique* index enforces uniqueness among those rows only.
- An **expression index** indexes a computed value, for example `lower(email)`.
- `ON CONFLICT` is PostgreSQL's "insert unless it already exists" clause. To
  use it against a partial unique index the statement must repeat the index's
  `WHERE` clause.

### 1.2 Type mapping for the models

| PostgreSQL type | SQLAlchemy type | Note |
|---|---|---|
| `UUID` | `Uuid` | Default `server_default=text("gen_random_uuid()")`; the function is built into PostgreSQL 13 and later |
| `SMALLINT`, `INTEGER`, `BIGINT` | `SmallInteger`, `Integer`, `BigInteger` | Identity columns use `Identity(always=True)`. The two plain `SMALLINT` keys use `autoincrement=False` (below) |
| `VARCHAR(n)`, `CHAR(n)`, `TEXT` | `String(n)`, `CHAR(n)`, `Text` | |
| `BOOLEAN` | `Boolean` | Defaults as `server_default=text("false")` or `text("true")` |
| `TIMESTAMPTZ` | `DateTime(timezone=True)` | Default `server_default=text("now()")` |
| `DATE` | `Date` | |
| `NUMERIC(p,s)` | `Numeric(p, s)` | |
| `REAL` | `REAL` | |
| `DOUBLE PRECISION` | `Double` | |
| `JSONB` | `sqlalchemy.dialects.postgresql.JSONB(none_as_null=True)` | Default `server_default=text("'{}'::jsonb")` or `text("'[]'::jsonb")`. Every `JSONB` column is declared with `none_as_null=True` (below) |

A descending index column is written `Index("name", "a", text("b DESC"))`. A
partial index adds `postgresql_where=text("...")`.

Two places where SQLAlchemy's default behaviour differs from this file and has
to be switched off:

1. **Plain integer keys.** On PostgreSQL, SQLAlchemy treats a primary key made
   of one integer column as auto-incrementing and creates it as `SERIAL`
   (here `SMALLSERIAL`): a hidden sequence plus `DEFAULT nextval(...)`. That
   would contradict "no identity" for `locations.id` and `cameras.id`, and the
   sequence would start at 1 while `seed.sql` has already written ids 1 to 6.
   Both keys are therefore written as follows, and the resulting column is
   `id SMALLINT NOT NULL` with no sequence and no default.
   - Model: `id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)`
   - Migration: `sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False)`
     together with `sa.PrimaryKeyConstraint("id", name=op.f("pk_locations"))`
     (and `pk_cameras`).
2. **JSON null.** By default SQLAlchemy stores Python `None` in a JSON column
   as the JSON value `null`, which is not the same as SQL `NULL`: a `NOT NULL`
   column accepts it, and `jsonb_typeof` returns `'null'` for it. With
   `JSONB(none_as_null=True)` Python `None` is sent as SQL `NULL`, so a
   nullable column (`traffic_records.detections`) stores `NULL` and a
   `NOT NULL` column refuses it. Values put into a `JSONB` column must be
   plain JSON types: a `Decimal` read from a `NUMERIC` column is converted to
   `float`, and a `datetime` to ISO 8601 text, before the row is written,
   because Python's JSON encoder raises an error on both.

The type names and the two behaviours above are from the SQLAlchemy 2
documentation as remembered. They are confirmed when the models are first
imported and the first migration is run in Phase 2; the Phase 2 tests in
section 12.3 cover both.

## 2. Shared vocabularies

Every closed value list used by a `CHECK`, with the exact values in the exact
case. "Defined" means an existing project document already fixed the values.
"Proposed" means the documents and the project brief did not define them, the
list was proposed in the decisions of 12 November 2026, and it stands unless
the owner changes it before the first migration. Changing a list later is a
hand-written migration that drops and re-creates one `CHECK`.

| Vocabulary | Values | Type | Used by | Status |
|---|---|---|---|---|
| `direction` | `SG_TO_MY`, `MY_TO_SG` | `VARCHAR(10)` | `user_preferences.usual_direction`, `travel_plans`, `camera_regions`, `historical_patterns`, `traffic_records`, `wait_observations`, `throughput_observations`, `prediction_results` | Defined (`docs/architecture.md`, 5.1) |
| `congestion_level` | `LOW`, `MODERATE`, `HIGH`, `SEVERE` | `VARCHAR(10)` | `travel_plans`, `historical_patterns`, `prediction_results` | Defined (brief, part 6.3) |
| `confidence_level` | `HIGH`, `MEDIUM`, `LOW`, `UNAVAILABLE` | `VARCHAR(12)` | `travel_plans`, `prediction_results` | Defined |
| `data_source` | `real`, `synthetic` | `VARCHAR(10)` | `traffic_records.data_source`, `prediction_results.data_source`, `model_versions.training_data_source` | Defined. The former value `mixed` is removed everywhere |
| `role` | `user`, `field_surveyor`, `admin` | `VARCHAR(20)` | `users.role` | Defined (the values were in the earlier version of this file; what each role may do is in section 4.1) |
| `commuter_type` | `daily_commuter`, `frequent_traveller`, `occasional_traveller`, `tourist` | `VARCHAR(24)` | `user_preferences` | Proposed (the brief names no options) |
| `usual_travel_period` | `night`, `morning`, `afternoon`, `evening`, `varies` | `VARCHAR(12)` | `user_preferences` | Proposed. The first four are the local hour bands 00-06, 06-12, 12-18 and 18-24 of `docs/ml_plan.md` (section 5) |
| `travel_mode` (waits) | `car`, `motorcycle`, `bus`, `other` | `VARCHAR(16)` | `wait_observations.travel_mode` | Defined |
| `travel_mode` (throughput) | `car`, `motorcycle`, `bus`, `mixed` | `VARCHAR(16)` | `throughput_observations.travel_mode` | Proposed. `mixed` means every vehicle past the line, whatever its class |
| wait `source` | `field_timing`, `user_report`, `synthetic` | `VARCHAR(16)` | `wait_observations.source` | Defined |
| throughput `source` | `field_count` | `VARCHAR(16)` | `throughput_observations.source` | Proposed (one value; there is no synthetic throughput) |
| `quality_status` | `pending`, `accepted`, `flagged`, `rejected` | `VARCHAR(16)` | `wait_observations` | Defined; meanings fixed in section 4.5 |
| image `status` | `pending`, `processed`, `duplicate`, `invalid`, `expired` | `VARCHAR(12)` | `traffic_images.status` | `duplicate` defined; the rest proposed |
| API `source` | `lta_datamall`, `datagovsg`, `open_meteo`, `open_meteo_archive`, `nager_date`, `holidays_library`, `school_calendar_csv` | `VARCHAR(24)` | `api_collection_logs.source` | Proposed in `docs/external_api_plan.md` (6.5), now final |
| `job_name` | `collect_images`, `sync_weather`, `sync_holidays`, `backfill_images`, `backfill_weather` | `VARCHAR(24)` | `api_collection_logs.job_name` | First three defined; the two back-fill names proposed |
| log `status` | `running`, `success`, `partial`, `failed` | `VARCHAR(8)` | `api_collection_logs.status` | Last three defined; `running` proposed |
| weather `source` | `open_meteo`, `open_meteo_archive` | `VARCHAR(20)` | `weather_records.source` | Defined (names from `docs/external_api_plan.md`, 6.5) |
| holiday `source` | `nager_date`, `holidays_library`, `manual`, `sunday_in_lieu_rule` | `VARCHAR(20)` | `holiday_records.source` | First two defined; last two proposed |
| `model_type` | `detector`, `historical_average`, `random_forest`, `lstm`, `paired_estimate`, `littles_law` | `VARCHAR(32)` | `model_versions.model_type` | Proposed. `calibration` and `persistence` are deliberately not values |
| `framework` | `ultralytics`, `onnxruntime`, `pytorch`, `sklearn`, `none` | `VARCHAR(20)` | `model_versions.framework` | Proposed |
| prediction `method` | `lstm`, `random_forest`, `historical_average`, `littles_law`, `paired_estimate` | `VARCHAR(20)` | `prediction_results.method`, `travel_plans.method` | Defined |
| `trend` | `increasing`, `stable`, `decreasing` | `VARCHAR(12)` | `prediction_results.trend` | Defined (`docs/ml_plan.md`, section 9) |
| `estimate_basis` | `forecast`, `historical_pattern` | `VARCHAR(20)` | `travel_plans.estimate_basis` | Proposed |
| `day_type` | `WORKING_DAY`, `SATURDAY`, `SUNDAY`, `PUBLIC_HOLIDAY` | `VARCHAR(16)` | `historical_patterns.day_type` | Proposed |
| `crossing` | `CAUSEWAY`, `SECOND_LINK` | `VARCHAR(12)` | `locations.crossing` | Defined |
| `country_code` | `SG`, `MY` | `CHAR(2)` | `locations`, `holiday_records`, `school_holiday_periods` | Defined |
| `area_code` | `SG`, `JB` | `VARCHAR(2)` | `weather_records.area_code` | Defined |
| `horizon_minutes` | `0`, `30`, `60`, `120` | `SMALLINT` | `prediction_results.horizon_minutes` | Defined (brief, part 2.5) |

Two fixed code lists are seed data, not `CHECK` lists: the checkpoint codes
`WOODLANDS`, `TUAS`, `JB_CIQ`, `SECOND_LINK` (`locations.code`) and the six
LTA camera ids (`cameras.source_camera_id`). Section 9 has them.

The two `travel_mode` lists differ on purpose. A waiting time belongs to one
vehicle, whose mode may be something else (`other`). A throughput count either
covers one mode or every vehicle (`mixed`).

## 3. Entity-relationship diagram

```mermaid
erDiagram
    USERS ||--o| USER_PREFERENCES : "has"
    USERS ||--o| NOTIFICATION_SETTINGS : "has"
    USERS ||--o{ REFRESH_TOKENS : "holds"
    USERS ||--o{ TRAVEL_PLANS : "creates"
    USERS |o--o{ WAIT_OBSERVATIONS : "reports"

    LOCATIONS |o--o| LOCATIONS : "paired with"
    LOCATIONS ||--o{ CAMERAS : "is viewed by"
    LOCATIONS ||--o{ CAMERA_REGIONS : "is evidenced by"
    LOCATIONS |o--o{ USER_PREFERENCES : "preferred by"
    LOCATIONS ||--o{ TRAVEL_PLANS : "recommended in"
    LOCATIONS |o--o{ TRAVEL_PLANS : "preferred in"
    LOCATIONS ||--o{ HISTORICAL_PATTERNS : "pattern for"
    LOCATIONS ||--o{ TRAFFIC_RECORDS : "measured at"
    LOCATIONS ||--o{ WAIT_OBSERVATIONS : "observed at"
    LOCATIONS ||--o{ THROUGHPUT_OBSERVATIONS : "counted at"
    LOCATIONS ||--o{ PREDICTION_RESULTS : "forecast for"

    CAMERAS ||--o{ CAMERA_REGIONS : "is divided into"
    CAMERAS ||--o{ TRAFFIC_IMAGES : "captures"
    CAMERA_REGIONS ||--o{ TRAFFIC_RECORDS : "measured in"
    API_COLLECTION_LOGS |o--o{ TRAFFIC_IMAGES : "fetched in"
    TRAFFIC_IMAGES |o--o{ TRAFFIC_RECORDS : "analysed into"

    MODEL_VERSIONS |o--o{ TRAFFIC_RECORDS : "detector used"
    MODEL_VERSIONS ||--o{ HISTORICAL_PATTERNS : "registers"
    MODEL_VERSIONS ||--o{ PREDICTION_RESULTS : "produced by"
    MODEL_VERSIONS ||--o{ TRAVEL_PLANS : "estimate from"
    TRAFFIC_RECORDS |o--o{ PREDICTION_RESULTS : "latest input of"

    USERS {
        uuid id PK
        varchar email UK "null for guests, unique on lower(email)"
        varchar password_hash "Argon2id, null for guests"
        varchar display_name
        boolean is_guest
        varchar role "user, field_surveyor, admin"
        boolean is_active
        timestamptz created_at
        timestamptz updated_at
        timestamptz last_login_at
    }
    USER_PREFERENCES {
        uuid user_id PK, FK
        varchar commuter_type
        varchar usual_direction
        smallint preferred_location_id FK
        varchar usual_travel_period
        boolean onboarding_completed
        timestamptz updated_at
    }
    NOTIFICATION_SETTINGS {
        uuid user_id PK, FK
        boolean high_congestion_enabled
        boolean wait_threshold_enabled
        smallint wait_threshold_minutes
        boolean weather_enabled
        boolean holiday_surge_enabled
        varchar push_token "never written, server push is not planned"
        timestamptz updated_at
    }
    REFRESH_TOKENS {
        bigint id PK
        uuid user_id FK
        uuid family_id "one per login, copied on rotation"
        char token_hash UK "SHA-256 hex of the raw token"
        timestamptz created_at
        timestamptz expires_at
        timestamptz used_at
        timestamptz revoked_at
    }
    TRAVEL_PLANS {
        bigint id PK
        uuid user_id FK
        varchar direction
        timestamptz planned_departure_at
        smallint preferred_location_id FK
        smallint recommended_location_id FK
        timestamptz recommended_departure_at
        numeric predicted_wait_minutes
        varchar congestion_level
        varchar confidence_level
        numeric estimated_wait_saving_minutes
        varchar estimate_basis "forecast or historical_pattern"
        varchar method
        integer model_version_id FK
        jsonb alternatives "every option compared, recommended first"
        text explanation
        timestamptz created_at
    }
    LOCATIONS {
        smallint id PK
        varchar code UK
        varchar name
        char country_code "SG or MY"
        varchar crossing "CAUSEWAY or SECOND_LINK"
        double latitude
        double longitude
        boolean has_camera_coverage
        smallint paired_location_id FK, UK
        timestamptz created_at
    }
    CAMERAS {
        smallint id PK
        varchar source_camera_id UK "LTA CameraID"
        smallint location_id FK
        varchar description
        double latitude
        double longitude
        boolean is_active
        timestamptz created_at
    }
    CAMERA_REGIONS {
        integer id PK
        smallint camera_id FK
        varchar name
        smallint location_id FK
        varchar direction
        jsonb polygon "normalised image coordinates"
        jsonb lane_axis "two points along traffic flow"
        boolean is_confirmed "set after human inspection"
        boolean is_active
        timestamptz created_at
    }
    HOLIDAY_RECORDS {
        integer id PK
        char country_code
        date holiday_date
        varchar name
        varchar local_name
        boolean is_nationwide
        jsonb subdivision_codes
        varchar source
        boolean is_void "true marks a wrong fetched date"
        varchar notes
        timestamptz fetched_at
    }
    SCHOOL_HOLIDAY_PERIODS {
        integer id PK
        char country_code
        varchar subdivision_code "empty string for country-wide"
        varchar name
        date start_date
        date end_date
        varchar source_url
        timestamptz created_at
    }
    MODEL_VERSIONS {
        integer id PK
        varchar model_type
        varchar version
        varchar artifact_path "relative to MODEL_DIR"
        varchar framework
        timestamptz trained_at
        timestamptz training_data_start
        timestamptz training_data_end
        varchar training_data_source "real or synthetic"
        jsonb metrics
        jsonb hyperparameters
        boolean is_active "current version of its type"
        boolean is_serving "the one forecaster in service"
        timestamptz created_at
    }
    HISTORICAL_PATTERNS {
        integer id PK
        integer model_version_id FK
        smallint location_id FK
        varchar direction
        varchar day_type
        smallint hour_of_day "local hour, Asia/Singapore"
        varchar congestion_level "most frequent camera-derived class"
        integer low_count
        integer moderate_count
        integer high_count
        integer severe_count
        integer sample_count
        smallint distinct_dates
        boolean is_fallback
        numeric median_wait_minutes
        integer wait_sample_count
        boolean wait_is_fallback
    }
    API_COLLECTION_LOGS {
        bigint id PK
        varchar source
        varchar job_name
        timestamptz started_at
        timestamptz finished_at
        varchar status "running, success, partial, failed"
        smallint http_status
        integer records_fetched
        integer records_inserted
        smallint attempt_count
        text error_message
        date period_start
        date period_end
    }
    TRAFFIC_IMAGES {
        bigint id PK
        smallint camera_id FK
        timestamptz captured_at
        timestamptz fetched_at
        varchar source_url
        varchar storage_path "null when no file is held"
        char content_md5
        integer width
        integer height
        integer file_size_bytes
        varchar status
        bigint collection_log_id FK
    }
    TRAFFIC_RECORDS {
        bigint id PK
        bigint image_id FK "null for a synthetic row"
        integer camera_region_id FK
        smallint location_id FK
        varchar direction
        timestamptz observed_at
        smallint car_count
        smallint motorcycle_count
        smallint bus_count
        smallint heavy_vehicle_count
        smallint total_vehicle_count
        real vehicle_density
        real median_spacing
        real congestion_score
        boolean is_saturated "queue fills the region"
        real mean_detection_confidence
        jsonb detections
        real inference_ms
        integer detector_model_version_id FK "null for a synthetic row"
        varchar data_source "real or synthetic"
        timestamptz created_at
    }
    WEATHER_RECORDS {
        bigint id PK
        varchar area_code "SG or JB"
        timestamptz valid_at
        integer interval_seconds
        real temperature_c
        real rainfall_mm
        real precipitation_mm
        real relative_humidity_pct
        real wind_speed_kmh
        smallint weather_code
        varchar source
        timestamptz fetched_at
    }
    WAIT_OBSERVATIONS {
        bigint id PK
        smallint location_id FK
        varchar direction
        varchar travel_mode
        timestamptz observed_at "vehicle joined the queue"
        timestamptz cleared_at "field timings only"
        numeric wait_minutes
        varchar source "field_timing, user_report, synthetic"
        uuid user_id FK
        varchar quality_status
        varchar quality_notes
        timestamptz reviewed_at
        timestamptz created_at
    }
    THROUGHPUT_OBSERVATIONS {
        bigint id PK
        smallint location_id FK
        varchar direction
        varchar travel_mode
        timestamptz observed_at "start of the counting period"
        integer vehicles_counted
        integer period_seconds
        smallint lanes_open
        varchar source
        timestamptz created_at
    }
    PREDICTION_RESULTS {
        bigint id PK
        smallint location_id FK
        varchar direction
        timestamptz generated_at
        timestamptz target_time
        smallint horizon_minutes "0, 30, 60, 120"
        numeric predicted_wait_minutes "null when unavailable"
        numeric wait_lower_minutes
        numeric wait_upper_minutes
        varchar congestion_level
        varchar trend
        varchar confidence_level
        varchar confidence_basis
        varchar method
        integer model_version_id FK
        bigint input_traffic_record_id FK
        varchar data_source "real or synthetic"
    }
```

`WEATHER_RECORDS`, `HOLIDAY_RECORDS` and `SCHOOL_HOLIDAY_PERIODS` have no
foreign keys on purpose: they describe a region and a moment, and are joined to
traffic rows **by time and area** during feature engineering (section 7), not
by a stored reference. In the same way a stored prediction is linked to what
was later observed (`WAIT_OBSERVATIONS`, `TRAFFIC_RECORDS`) by checkpoint,
direction and time, not by a foreign key; section 7 gives the join.

## 4. Tables

Thirteen tables were specified in the project brief (part 7). Six more are
added because the brief's own requirements cannot be met without them. They
are marked **(added)**. Four of them (`cameras`, `camera_regions`,
`school_holiday_periods`, `throughput_observations`) were accepted by the
owner as decision 6 of `docs/architecture.md`. The other two
(`historical_patterns`, `refresh_tokens`) come from the decisions of
12 November 2026 and are listed for the owner's confirmation in the same way
(section 5).

Each table below has a column table, then its primary key, foreign keys,
unique constraints and unique indexes, `CHECK` constraints, other indexes, and
which rows may change. In the column tables, "Null" says whether the column
accepts `NULL`, and "-" in "Default" means there is no default and the writer
must supply a value.

### 4.1 Identity and personalisation (`backend/app/models/identity.py`)

#### `users`

One row per registered or guest account.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `UUID` | no | `gen_random_uuid()` | Primary key; the `sub` claim of the access token |
| `email` | `VARCHAR(254)` | yes | - | `NULL` for a guest. Stored lower-cased by the service |
| `password_hash` | `VARCHAR(255)` | yes | - | Argon2id hash from pwdlib; `NULL` for a guest. Never a plain-text password |
| `display_name` | `VARCHAR(80)` | yes | - | |
| `is_guest` | `BOOLEAN` | no | `false` | Guest creation writes `true` explicitly |
| `role` | `VARCHAR(20)` | no | `'user'` | Vocabulary `role`. `user`: every ordinary account, guests included. `field_surveyor`: may record field timings and throughput counts. `admin`: may review waiting-time reports and delete a throughput count. Set only by a documented SQL statement (section 11), never by an endpoint |
| `is_active` | `BOOLEAN` | no | `true` | An inactive user is refused on every request |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |
| `updated_at` | `TIMESTAMPTZ` | no | `now()` | Set by the ORM on update; written explicitly by an upsert or a hand-written `UPDATE` (section 1, Time) |
| `last_login_at` | `TIMESTAMPTZ` | yes | - | Written by `/auth/guest`, `/auth/login` and `/auth/register`, not by `/auth/refresh` |

Primary key:
- `pk_users`: (`id`)

Foreign keys: none.

Unique constraints and unique indexes:
- `uq_users_email_lower`: unique expression index on (`lower(email)`). There is no separate `UNIQUE (email)`. Guests' `NULL` emails do not collide, because `NULL` values are distinct in a unique index.

CHECK constraints:
- `ck_users_role`: `role IN ('user','field_surveyor','admin')`
- `ck_users_guest_or_credentials`: `is_guest OR (email IS NOT NULL AND password_hash IS NOT NULL)` (a registered account always has both)
- `ck_users_guest_no_credentials`: `NOT is_guest OR (email IS NULL AND password_hash IS NULL)` (a guest has neither; added in review so that the two column notes above are enforced in both directions, section 12.1)
- `ck_users_guest_role`: `NOT is_guest OR role = 'user'` (a guest has no password, so it may never hold a privileged role)

Indexes: none besides the unique index.

Rows: mutable. A guest who registers keeps the same row and the same `id`:
one `UPDATE` sets `is_guest = false`, `email`, `password_hash` and
`updated_at` together, so both guest constraints hold before and after it.
Preferences, settings, plans and observations stay attached.

A guest whose refresh tokens have all expired or been revoked can never sign
in again. Its `users` row, preferences and plans stay in the database; nothing
deletes them automatically. No endpoint deletes an account either. Both points
are listed for the owner in section 5.2, and section 11 has the statement that
removes one account by hand.

#### `user_preferences`

One row per user at most (1 : 0..1). Holds the onboarding answers. The row is
created by an upsert (insert, or update if it exists) on the first
`PUT /users/preferences`.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | `UUID` | no | - | Primary key and foreign key |
| `commuter_type` | `VARCHAR(24)` | yes | - | Vocabulary `commuter_type` (proposed). `NULL`: not answered |
| `usual_direction` | `VARCHAR(10)` | yes | - | Vocabulary `direction` |
| `preferred_location_id` | `SMALLINT` | yes | - | Preferred checkpoint |
| `usual_travel_period` | `VARCHAR(12)` | yes | - | Vocabulary `usual_travel_period` (proposed) |
| `onboarding_completed` | `BOOLEAN` | no | `false` | |
| `updated_at` | `TIMESTAMPTZ` | no | `now()` | Set by the ORM on update; written explicitly by an upsert or a hand-written `UPDATE` (section 1, Time) |

Primary key:
- `pk_user_preferences`: (`user_id`)

Foreign keys:
- `fk_user_preferences_user_id_users`: `user_id` -> `users.id`, ON DELETE CASCADE
- `fk_user_preferences_preferred_location_id_locations`: `preferred_location_id` -> `locations.id`, ON DELETE RESTRICT

Unique constraints and unique indexes: none besides the primary key.

CHECK constraints:
- `ck_user_preferences_commuter_type`: `commuter_type IS NULL OR commuter_type IN ('daily_commuter','frequent_traveller','occasional_traveller','tourist')`
- `ck_user_preferences_usual_direction`: `usual_direction IS NULL OR usual_direction IN ('SG_TO_MY','MY_TO_SG')`
- `ck_user_preferences_usual_travel_period`: `usual_travel_period IS NULL OR usual_travel_period IN ('night','morning','afternoon','evening','varies')`

Indexes: none.

Rows: mutable.

#### `notification_settings`

One row per user at most (1 : 0..1). One boolean per alert type plus the
waiting-time threshold. The plan is local notifications raised by the app
itself (`docs/architecture.md`, decision 14), so `push_token` is never written.
The row is created by an upsert on the first
`PUT /users/notification-settings`; a `GET` with no row returns the defaults
below.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `user_id` | `UUID` | no | - | Primary key and foreign key |
| `high_congestion_enabled` | `BOOLEAN` | no | `false` | Alerts are off until the user turns them on |
| `wait_threshold_enabled` | `BOOLEAN` | no | `false` | |
| `wait_threshold_minutes` | `SMALLINT` | yes | - | No default, so the schema carries no invented number |
| `weather_enabled` | `BOOLEAN` | no | `false` | |
| `holiday_surge_enabled` | `BOOLEAN` | no | `false` | |
| `push_token` | `VARCHAR(255)` | yes | - | Never written; kept because decision 14 names it as the place for a token if server push is ever adopted |
| `updated_at` | `TIMESTAMPTZ` | no | `now()` | Set by the ORM on update; written explicitly by an upsert or a hand-written `UPDATE` (section 1, Time) |

Primary key:
- `pk_notification_settings`: (`user_id`)

Foreign keys:
- `fk_notification_settings_user_id_users`: `user_id` -> `users.id`, ON DELETE CASCADE

Unique constraints and unique indexes: none besides the primary key.

CHECK constraints:
- `ck_notification_settings_wait_threshold_range`: `wait_threshold_minutes IS NULL OR (wait_threshold_minutes >= 1 AND wait_threshold_minutes <= 600)`
- `ck_notification_settings_threshold_set`: `NOT wait_threshold_enabled OR wait_threshold_minutes IS NOT NULL`

Indexes: none.

Rows: mutable.

#### `refresh_tokens` (added)

One row per refresh token issued. A refresh token is a long random value the
app sends to obtain a new 30-minute access token; it is "opaque", meaning it
carries no readable content and is not a JWT. The server stores only its
SHA-256 hash, never the token itself. Guests and registered users use the same
mechanism; it is the only way a guest, who has no password, can keep the same
account after the access token expires.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key. Inside one family, a larger `id` means a later token |
| `user_id` | `UUID` | no | - | Owner |
| `family_id` | `UUID` | no | - | Generated by the API (`uuid.uuid4()`) once per guest creation, login or register; every rotation copies it. There is no families table |
| `token_hash` | `CHAR(64)` | no | - | Lower-case hex SHA-256 of the raw token. The lookup key |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | The API writes its own request timestamp (rule below), so the default is not used in practice |
| `expires_at` | `TIMESTAMPTZ` | no | - | Issue time plus `REFRESH_TOKEN_EXPIRE_DAYS` |
| `used_at` | `TIMESTAMPTZ` | yes | - | Set when this token was exchanged for a successor |
| `revoked_at` | `TIMESTAMPTZ` | yes | - | Set by logout, a credential change, deactivation, retirement of an unused sibling, or reuse detection |

Primary key:
- `pk_refresh_tokens`: (`id`)

Foreign keys:
- `fk_refresh_tokens_user_id_users`: `user_id` -> `users.id`, ON DELETE CASCADE

Unique constraints and unique indexes:
- `uq_refresh_tokens_token_hash`: UNIQUE (`token_hash`). It is also the lookup index.

CHECK constraints:
- `ck_refresh_tokens_token_hash_hex`: `token_hash ~ '^[0-9a-f]{64}$'` (a raw 43-character token can never be stored by mistake)
- `ck_refresh_tokens_expires_after_created`: `expires_at > created_at`

Indexes:
- `ix_refresh_tokens_user_id`: (`user_id`), ascending
- `ix_refresh_tokens_family_id`: (`family_id`), ascending

Rows: after insert only `used_at` and `revoked_at` change, each from `NULL` to
a timestamp, once. Expired rows are deleted by the API at start-up.

Stored-value rule: raw token = `secrets.token_urlsafe(32)`; stored value =
`hashlib.sha256(raw.encode("ascii")).hexdigest()`. No salt and no pepper: a
256-bit random value cannot be guessed, and the hash must be the same every
time because it is the lookup key. The request schema refuses a
`refresh_token` longer than 128 characters before anything is hashed.

Timestamp rule: the API takes **one** UTC timestamp per request
(`datetime.now(timezone.utc)`) and uses it for `created_at`, `expires_at`,
`used_at`, `revoked_at` and the expiry comparison. All four columns of a row
then come from the same clock, and `ck_refresh_tokens_expires_after_created`
cannot fail because the API's clock and the database's clock differ.

Refresh tokens are not signed with `JWT_SECRET_KEY`, so changing that key ends
the current access tokens but does **not** end sessions: the app simply
refreshes. Section 11 has the statement that ends every session.

The row lifecycle (issue, refresh, reuse detection, logout, purge) is a
service-layer rule listed in section 12.3.

#### `travel_plans`

Every planner request **that produced a recommendation**, with what the user
was told at the time, so `GET /planner/{plan_id}` and the history screen show
exactly that. A request for which no option has a usable estimate returns
"no estimate available" and stores no row.

The scalar columns describe the recommended option. `alternatives` lists every
option that was compared.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `user_id` | `UUID` | no | - | |
| `direction` | `VARCHAR(10)` | no | - | Vocabulary `direction` |
| `planned_departure_at` | `TIMESTAMPTZ` | no | - | The departure time the user asked about |
| `preferred_location_id` | `SMALLINT` | yes | - | `NULL`: the request named no preferred checkpoint |
| `recommended_location_id` | `SMALLINT` | no | - | |
| `recommended_departure_at` | `TIMESTAMPTZ` | no | - | |
| `predicted_wait_minutes` | `NUMERIC(5,1)` | yes | - | `NULL` when no defensible waiting time exists. Always `NULL` for a paired (Malaysian-side) pattern answer |
| `congestion_level` | `VARCHAR(10)` | yes | - | Vocabulary `congestion_level` |
| `confidence_level` | `VARCHAR(12)` | no | - | Vocabulary `confidence_level` |
| `estimated_wait_saving_minutes` | `NUMERIC(5,1)` | yes | - | Difference in checkpoint waiting time only, not total journey time. `NULL` unless both compared options have a waiting time. The difference of two waits of 0 to 600 minutes, so between -600 and 600 |
| `estimate_basis` | `VARCHAR(20)` | no | - | Vocabulary `estimate_basis`: which table the recommended option was read from. `forecast` = `prediction_results` (departure within 120 minutes of the request); `historical_pattern` = `historical_patterns` |
| `method` | `VARCHAR(20)` | no | - | Vocabulary prediction `method`: how the figure was produced. `forecast`: copied from the `prediction_results` row used. `historical_pattern`: `historical_average` when the recommended checkpoint has cameras, `paired_estimate` when it has none |
| `model_version_id` | `INTEGER` | no | - | `forecast`: the `model_version_id` of the `prediction_results` row used. `historical_pattern`: the active `historical_average` version |
| `alternatives` | `JSONB` | no | - | Array of every option compared, recommended option first. Layout below |
| `explanation` | `TEXT` | no | - | The plain-language reason shown to the user |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |

`estimate_basis` and `method` store different facts. `estimate_basis` says
where the figure was read from; `method` says what kind of estimate it is. A
`forecast` plan can have any forecaster's method or `paired_estimate`; a
`historical_pattern` plan can be `historical_average` or `paired_estimate`.
What reads `method`: the constraint `ck_travel_plans_paired_not_high`, which
keeps "a paired estimate is never HIGH" true in data for plans as well as
forecasts, the constraint `ck_travel_plans_paired_pattern_no_wait`, and
`GET /planner/{plan_id}` and `GET /planner/history`, which label a
Malaysian-side figure "paired estimate" from the stored row.

Layout of `alternatives`: a JSON array with at least one element. The first
element is the recommended option and repeats the scalar columns. Each element
is an object with these keys:

| Key | Present | Content |
|---|---|---|
| `location_code` | always | Checkpoint code, for example `WOODLANDS` |
| `departure_at` | always | ISO 8601 timestamp with offset |
| `is_recommended` | always | `true` for the first element only |
| `estimate_basis`, `method`, `model_version_id`, `confidence_level`, `congestion_level`, `predicted_wait_minutes` | always | Same meaning as the columns; `congestion_level` and `predicted_wait_minutes` may be `null` |
| `day_type`, `hour_of_day`, `low_count`, `moderate_count`, `high_count`, `severe_count`, `sample_count`, `distinct_dates`, `is_fallback`, `wait_sample_count`, `wait_is_fallback` | pattern options | Copied from the `historical_patterns` row used |
| `source_location_id` | pattern options | The paired checkpoint's id when the option is a paired estimate, otherwise `null` |
| `reason` | unusable options | Why the option could not be used; such an element has `confidence_level` = `UNAVAILABLE` |

The key names `location_code`, `departure_at`, `is_recommended` and `reason`
are fixed here; the decision named their content but not their spelling.

**Settled in Phase 8 (owner to confirm):** every element carries one fixed set
of 32 keys, with `null` where a key does not apply: the keys above with their
names and meanings, plus `rank`, `wait_unavailable_reason`,
`is_saving_reference`, `is_paired_estimate`, `source_location_code` and the
forecast row used (`prediction_result_id`, `generated_at`, `target_time`,
`horizon_minutes`, `offset_minutes`). `source_location_id` is set for a paired
option of either basis; `reason` is `null` for a usable option. The list in
its fixed order is `planner_rules.ALTERNATIVE_KEYS`
(`docs/phase8_planner_guide.md`, section 8). No schema change.

Two notes on writing this column:

- Every value is a plain JSON type. Waiting times read from `NUMERIC` columns
  arrive in Python as `Decimal` and are converted to `float`; timestamps are
  written as ISO 8601 text (section 1.2).
- `model_version_id` inside an element is the `model_versions.id` of the same
  database. It is a number inside JSON, so **no foreign key protects it**; only
  the scalar column `model_version_id`, which the first element repeats, has
  one. The rule "refer to a version by (`model_type`, `version`), never by
  `id`" (section 4.3) is about artifact files and the JSON of
  `model_versions`, which move between databases; a `travel_plans` row never
  leaves its database. Before a `model_versions` row is removed by hand
  (section 6), the alternatives are checked as well:
  `SELECT count(*) FROM travel_plans WHERE alternatives @> '[{"model_version_id": 7}]'`
  (with the id in place of 7) must return 0.

Primary key:
- `pk_travel_plans`: (`id`)

Foreign keys:
- `fk_travel_plans_user_id_users`: `user_id` -> `users.id`, ON DELETE CASCADE
- `fk_travel_plans_preferred_location_id_locations`: `preferred_location_id` -> `locations.id`, ON DELETE RESTRICT
- `fk_travel_plans_recommended_location_id_locations`: `recommended_location_id` -> `locations.id`, ON DELETE RESTRICT
- `fk_travel_plans_model_version_id_model_versions`: `model_version_id` -> `model_versions.id`, ON DELETE RESTRICT

Unique constraints and unique indexes: none.

CHECK constraints:
- `ck_travel_plans_direction`: `direction IN ('SG_TO_MY','MY_TO_SG')`
- `ck_travel_plans_congestion_level`: `congestion_level IS NULL OR congestion_level IN ('LOW','MODERATE','HIGH','SEVERE')`
- `ck_travel_plans_confidence_level`: `confidence_level IN ('HIGH','MEDIUM','LOW','UNAVAILABLE')`
- `ck_travel_plans_wait_range`: `predicted_wait_minutes IS NULL OR (predicted_wait_minutes >= 0 AND predicted_wait_minutes <= 600)`
- `ck_travel_plans_saving_needs_wait`: `estimated_wait_saving_minutes IS NULL OR predicted_wait_minutes IS NOT NULL`
- `ck_travel_plans_saving_range`: `estimated_wait_saving_minutes IS NULL OR (estimated_wait_saving_minutes >= -600 AND estimated_wait_saving_minutes <= 600)` (added in review; the two bounds also keep `NaN` out, section 1)
- `ck_travel_plans_estimate_basis`: `estimate_basis IN ('forecast','historical_pattern')`
- `ck_travel_plans_method`: `method IN ('lstm','random_forest','historical_average','littles_law','paired_estimate')`
- `ck_travel_plans_pattern_confidence`: `estimate_basis <> 'historical_pattern' OR confidence_level IN ('LOW','UNAVAILABLE')` (a pattern answer is never above LOW)
- `ck_travel_plans_paired_not_high`: `method <> 'paired_estimate' OR confidence_level <> 'HIGH'`
- `ck_travel_plans_pattern_method`: `estimate_basis <> 'historical_pattern' OR method IN ('historical_average','paired_estimate')` (added in the merge so the two columns cannot contradict each other; section 12.1)
- `ck_travel_plans_paired_pattern_no_wait`: `estimate_basis <> 'historical_pattern' OR method <> 'paired_estimate' OR predicted_wait_minutes IS NULL` (added in the merge; section 12.1)
- `ck_travel_plans_alternatives_array`: `CASE WHEN jsonb_typeof(alternatives) = 'array' THEN jsonb_array_length(alternatives) >= 1 ELSE false END`

Indexes:
- `ix_travel_plans_user_created`: (`user_id` ascending, `created_at` DESC), for `GET /planner/history`

Rows: immutable. A plan is never updated; it is deleted only with its user.

### 4.2 Reference data (`backend/app/models/reference.py`)

#### `locations`

The four checkpoints. Seeded (section 9), never edited by a user. A correction
to a seeded value is a migration, because `seed.sql` does not change a row
that already exists.

`has_camera_coverage` and `paired_location_id` are what the prediction service
and the planner read to decide that a Malaysian-side figure is a *paired
estimate* (an estimate taken from the Singapore checkpoint on the same
crossing) and must be labelled lower confidence. Which checkpoint has cameras
and which one it is paired with is therefore stored once, here, and not
repeated through the code.

What the database enforces of this rule, and what it does not: a stored row
with `method = 'paired_estimate'` can never be `HIGH`
(`ck_prediction_results_paired_not_high`, `ck_travel_plans_paired_not_high`).
That a row for `JB_CIQ` or `SECOND_LINK` *is* stored with
`method = 'paired_estimate'` is a rule for the one writer function, with a
test (section 12.3), because a `CHECK` cannot read another table. Section 5.2
lists the ways of moving this into the database, for the owner to choose.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `SMALLINT` | no | - | Primary key. No identity, no sequence and no default: ids 1 to 4 are written by `seed.sql`. Declared with `autoincrement=False` (section 1.2) |
| `code` | `VARCHAR(20)` | no | - | `WOODLANDS`, `TUAS`, `JB_CIQ`, `SECOND_LINK` |
| `name` | `VARCHAR(120)` | no | - | Display name |
| `country_code` | `CHAR(2)` | no | - | Vocabulary `country_code` |
| `crossing` | `VARCHAR(12)` | no | - | Vocabulary `crossing` |
| `latitude` | `DOUBLE PRECISION` | no | - | WGS84 degrees |
| `longitude` | `DOUBLE PRECISION` | no | - | WGS84 degrees |
| `has_camera_coverage` | `BOOLEAN` | no | - | `true` for the two Singapore checkpoints |
| `paired_location_id` | `SMALLINT` | yes | - | The checkpoint at the other end of the same crossing. Written by the second seed statement |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |

Primary key:
- `pk_locations`: (`id`)

Foreign keys:
- `fk_locations_paired_location_id_locations`: `paired_location_id` -> `locations.id`, ON DELETE RESTRICT (self-reference; created after the table, section 10.2)

Unique constraints and unique indexes:
- `uq_locations_code`: UNIQUE (`code`)
- `uq_locations_paired_location_id`: UNIQUE (`paired_location_id`). It makes the pairing one-to-one. `NULL` values do not collide.

CHECK constraints:
- `ck_locations_country_code`: `country_code IN ('SG','MY')`
- `ck_locations_crossing`: `crossing IN ('CAUSEWAY','SECOND_LINK')`
- `ck_locations_latitude_range`: `latitude >= -90 AND latitude <= 90`
- `ck_locations_longitude_range`: `longitude >= -180 AND longitude <= 180`
- `ck_locations_not_self_paired`: `paired_location_id IS NULL OR paired_location_id <> id`

Indexes: none besides the unique ones.

Rows: reference data; changed only by a migration.

#### `cameras` (added)

One row per LTA camera collected. The brief requires storing camera ids,
coordinates and the checkpoint each image belongs to, and one checkpoint has
several cameras, so this cannot be a column on `locations`. A camera's
`location_id` says which Singapore checkpoint it stands at; what its picture
is evidence *for* is defined by its regions.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `SMALLINT` | no | - | Primary key. No identity, no sequence and no default: ids 1 to 6 are written by `seed.sql`. Declared with `autoincrement=False` (section 1.2) |
| `source_camera_id` | `VARCHAR(16)` | no | - | The LTA `CameraID`, stored as text (the data.gov.sg mirror sends it as a string) |
| `location_id` | `SMALLINT` | no | - | |
| `description` | `VARCHAR(200)` | no | - | LTA's own description |
| `latitude` | `DOUBLE PRECISION` | no | - | Unrounded, as the provider returns it |
| `longitude` | `DOUBLE PRECISION` | no | - | Unrounded |
| `is_active` | `BOOLEAN` | no | `true` | All six are seeded active. A camera missing from one API response is not made inactive |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |

Primary key:
- `pk_cameras`: (`id`)

Foreign keys:
- `fk_cameras_location_id_locations`: `location_id` -> `locations.id`, ON DELETE RESTRICT

Unique constraints and unique indexes:
- `uq_cameras_source_camera_id`: UNIQUE (`source_camera_id`)

CHECK constraints:
- `ck_cameras_latitude_range`: `latitude >= -90 AND latitude <= 90`
- `ck_cameras_longitude_range`: `longitude >= -180 AND longitude <= 180`

Indexes: none (six rows).

Rows: reference data; only `is_active` may change outside a migration.

#### `camera_regions` (added)

Hand-drawn road regions inside a camera's frame. Camera `2701` was seen to
show more than one carriageway, and no official text gives a single traffic
direction for any camera. The other five frames are inspected in Phase 5;
until then every camera is assumed to need regions. Each region is a polygon
assigned to one checkpoint and one direction. No rows are seeded.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `INTEGER GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `camera_id` | `SMALLINT` | no | - | |
| `name` | `VARCHAR(60)` | no | - | Unique among a camera's active regions |
| `location_id` | `SMALLINT` | no | - | The checkpoint the region is evidence for |
| `direction` | `VARCHAR(10)` | no | - | Vocabulary `direction` |
| `polygon` | `JSONB` | no | - | `[[x, y], ...]`, at least 3 points, in normalised image coordinates (0 to 1), so it survives a change of image resolution. Its area is the denominator of the density calculation |
| `lane_axis` | `JSONB` | no | - | `[[x0, y0], [x1, y1]]`: two points along the traffic flow, upstream point first. Used for the spacing approximation |
| `is_confirmed` | `BOOLEAN` | no | `false` | Set to `true` only after a person has inspected clear-weather images and confirmed the checkpoint and direction. Unconfirmed regions are measured and stored but **not** used for direction-specific features or predictions |
| `is_active` | `BOOLEAN` | no | `true` | |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |

Primary key:
- `pk_camera_regions`: (`id`)

Foreign keys:
- `fk_camera_regions_camera_id_cameras`: `camera_id` -> `cameras.id`, ON DELETE RESTRICT
- `fk_camera_regions_location_id_locations`: `location_id` -> `locations.id`, ON DELETE RESTRICT

Unique constraints and unique indexes:
- `uq_camera_regions_active_name`: partial unique index on (`camera_id`, `name`) WHERE `is_active`. It replaces the earlier `UNIQUE (camera_id, name)`, which would block the replacement row described below. An insert that uses `ON CONFLICT` against it must be written `ON CONFLICT (camera_id, name) WHERE is_active DO NOTHING`.

CHECK constraints:
- `ck_camera_regions_direction`: `direction IN ('SG_TO_MY','MY_TO_SG')`
- `ck_camera_regions_polygon_shape`: `CASE WHEN jsonb_typeof(polygon) = 'array' THEN jsonb_array_length(polygon) >= 3 ELSE false END`
- `ck_camera_regions_lane_axis_shape`: `CASE WHEN jsonb_typeof(lane_axis) = 'array' THEN jsonb_array_length(lane_axis) = 2 ELSE false END`

Indexes: none besides the unique index.

Rows: after insert only `is_confirmed` and `is_active` change. `camera_id`,
`name`, `location_id`, `direction`, `polygon` and `lane_axis` never change. A
wrong polygon or a wrong direction is fixed by setting `is_active = false` on
the row and inserting a new one (the partial index allows the same name). This
keeps the `location_id` and `direction` copied into `traffic_records` true:
rows of the old region stay tied to an inactive region and are not used. That
each coordinate lies between 0 and 1 is validated in the Pydantic schema, not
in the database.

Demonstration database only: the generator loader inserts exactly four
placeholder regions named `demo_<location code>_<direction>` (for example
`demo_WOODLANDS_SG_TO_MY`), two on camera `2701` and two on camera `4703`,
one for each pair of (`WOODLANDS`, `TUAS`) and (`SG_TO_MY`, `MY_TO_SG`). Each
row has: `polygon` = the left or the right half of the frame in normalised
coordinates, so the two on one camera do not overlap; `lane_axis` = two points
down the middle of that half, upstream point first; `is_confirmed = true`;
`is_active = true`. On a `demo_` row `is_confirmed` means "generator
placeholder", not human inspection. These rows never exist in the real
database.

#### `holiday_records`

Public holidays for `SG` (from Nager.Date) and `MY` (from the `holidays`
library, because Nager.Date has no Malaysian data). `is_nationwide` and
`subdivision_codes` preserve the fact that some Malaysian holidays apply only
to certain states, so a Johor-specific indicator can be derived.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `INTEGER GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `country_code` | `CHAR(2)` | no | - | Vocabulary `country_code` |
| `holiday_date` | `DATE` | no | - | Local calendar date |
| `name` | `VARCHAR(120)` | no | - | |
| `local_name` | `VARCHAR(120)` | yes | - | |
| `is_nationwide` | `BOOLEAN` | no | - | |
| `subdivision_codes` | `JSONB` | no | `'[]'::jsonb` | Array of ISO 3166-2 codes as strings, for example `["MY-01"]` (Johor). Empty for a nationwide holiday |
| `source` | `VARCHAR(20)` | no | - | Vocabulary holiday `source`. `manual` = typed in from the official list. `sunday_in_lieu_rule` = the Monday the collector adds itself once Nager.Date v3 has ended |
| `is_void` | `BOOLEAN` | no | `false` | `true` marks a fetched date found to be wrong. The row is kept, because the daily sync would re-insert a deleted row; its fetched fields are not changed |
| `notes` | `VARCHAR(300)` | yes | - | Required for a `manual` row and for a void row: the official document and the date it was checked |
| `fetched_at` | `TIMESTAMPTZ` | no | `now()` | Entry time for a `manual` row |

Primary key:
- `pk_holiday_records`: (`id`)

Foreign keys: none.

Unique constraints and unique indexes:
- `uq_holiday_records_country_code_holiday_date_name`: UNIQUE (`country_code`, `holiday_date`, `name`)

CHECK constraints:
- `ck_holiday_records_country_code`: `country_code IN ('SG','MY')`
- `ck_holiday_records_subdivision_codes_array`: `jsonb_typeof(subdivision_codes) = 'array'`
- `ck_holiday_records_source`: `source IN ('nager_date','holidays_library','manual','sunday_in_lieu_rule')`
- `ck_holiday_records_notes_required`: `(source <> 'manual' AND NOT is_void) OR notes IS NOT NULL`

Indexes: none besides the unique constraint (a few hundred rows).

Rows: a fetched row's fetched fields are never changed; only `is_void` and
`notes` are. Every holiday feature query filters `NOT is_void`.

#### `school_holiday_periods` (added)

School holidays as date ranges, maintained by hand from the official
education-ministry calendars in `ml/data/reference/`. Kept in a separate table
because the brief requires that school and public holidays are not treated as
interchangeable, and because they are ranges with a different source and a
different update process.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `INTEGER GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `country_code` | `CHAR(2)` | no | - | Vocabulary `country_code` |
| `subdivision_code` | `VARCHAR(6)` | no | `''` | Empty string for a country-wide row (the Singapore rows); otherwise an ISO 3166-2 code such as `MY-01`. It is `NOT NULL` with an empty string because two `NULL` values count as different and the unique rule would then not stop a duplicate |
| `name` | `VARCHAR(120)` | no | - | |
| `start_date` | `DATE` | no | - | First day, inclusive |
| `end_date` | `DATE` | no | - | Last day, inclusive |
| `source_url` | `VARCHAR(500)` | no | - | The official calendar page |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |

Primary key:
- `pk_school_holiday_periods`: (`id`)

Foreign keys: none.

Unique constraints and unique indexes:
- `uq_school_holiday_periods_period`: UNIQUE (`country_code`, `subdivision_code`, `name`, `start_date`). (The column-list name would be 71 bytes, over the limit.)

CHECK constraints:
- `ck_school_holiday_periods_country_code`: `country_code IN ('SG','MY')`
- `ck_school_holiday_periods_subdivision_prefix`: `subdivision_code = '' OR subdivision_code LIKE (country_code || '-%')`
- `ck_school_holiday_periods_date_order`: `end_date >= start_date`

Indexes: none besides the unique constraint (about 40 rows).

Rows: replaced as a whole. The loader compares the CSV with the table; if they
are equal it writes nothing. If they differ it runs
`session.execute(delete(SchoolHolidayPeriod))`, a Core `DELETE` statement that
is sent at once, and then inserts the CSV rows, all in one transaction. It
does **not** call `session.delete()` on loaded objects: within one flush the
ORM sends its `INSERT`s before its `DELETE`s, so the unchanged periods would
be inserted while the old rows still exist and
`uq_school_holiday_periods_period` would refuse them.

### 4.3 Model registry (`backend/app/models/registry.py`)

#### `model_versions`

One row per trained or adopted model artifact. `seed.sql` inserts no rows
here.

| `model_type` | What one row is |
|---|---|
| `detector` | The YOLO weights plus the inference and feature-extraction settings. Referenced by `traffic_records.detector_model_version_id` |
| `historical_average`, `random_forest`, `lstm` | The three candidate forecasters. One row holds all horizons and tasks of that model, **including its calibration** (`calibration.json` in the artifact folder). Refitting the calibration is a new version of the same type |
| `paired_estimate` | The trained Stage 1 local model of `docs/ml_plan.md` (section 12). Stage 0, which copies the paired checkpoint's class, needs no row |
| `littles_law` | The fitted factors and window settings of the Little's Law estimate. A row exists only if such estimates are stored |

The two flags:

- `is_active`: this is the current version of its model type, the one the
  worker loads if it uses that type. At most one per type.
- `is_serving`: this is the one active forecaster whose output is written as
  the main forecast. At most one in the whole table, and it applies to all
  checkpoints and both directions.

The database enforces "at most one", not "exactly one". Before Phase 7 there
is no serving row; the worker then writes no forecast rows and the API returns
"no forecast yet". The `historical_average` type keeps its own active version
whichever forecaster serves: it is the fallback forecaster and the pattern the
planner reads.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `INTEGER GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key. Not stable across databases; artifact files and the `metrics` and `hyperparameters` JSON of this table refer to another version by (`model_type`, `version`), never by `id` |
| `model_type` | `VARCHAR(32)` | no | - | Vocabulary `model_type` |
| `version` | `VARCHAR(64)` | no | - | Version string |
| `artifact_path` | `VARCHAR(255)` | no | - | Folder or file, relative to `MODEL_DIR` (never an absolute path) |
| `framework` | `VARCHAR(20)` | no | - | Vocabulary `framework`: the library the registry calls to load the artifact. `ultralytics` = a `.pt` or `.onnx` detector opened through the Ultralytics wrapper; `onnxruntime` = a detector run by calling ONNX Runtime directly; `pytorch` = LSTM weights; `sklearn` = a joblib file; `none` = a plain data file |
| `trained_at` | `TIMESTAMPTZ` | yes | - | `NULL` for an adopted pretrained detector |
| `training_data_start` | `TIMESTAMPTZ` | yes | - | Start of the training window |
| `training_data_end` | `TIMESTAMPTZ` | yes | - | End of the training window |
| `training_data_source` | `VARCHAR(10)` | no | - | Vocabulary `data_source`, no default. `synthetic` = any generator output was used in training, calibration or threshold fitting; `real` = none was. The adopted COCO-pretrained detector is `real` |
| `metrics` | `JSONB` | no | `'{}'::jsonb` | Always a JSON object. Keys used by forecaster rows: `test`, `label_policy`, `calibration` (an audit copy; the worker reads `calibration.json`) |
| `hyperparameters` | `JSONB` | no | `'{}'::jsonb` | Always a JSON object. Read by the API for thresholds and score references (section 4.4, "Where an observed congestion level comes from"). Keys below |
| `is_active` | `BOOLEAN` | no | `false` | |
| `is_serving` | `BOOLEAN` | no | `false` | |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |

Keys of `hyperparameters` (conventions for the code; the database checks only
that the value is a JSON object, not its keys):

| Row type | Keys |
|---|---|
| `detector` | `detection` (weights file, input size, detector thresholds) and `scoring`. `scoring` holds what a stored `congestion_score` of this version was computed with (the score weights and the per-region references `N_ref` and `g_ref` of `docs/ml_plan.md`, section 3) and `provisional_thresholds` (the class thresholds per checkpoint and direction from the provisional reference period, used only to show a level before a forecaster exists). A detector version registered before any references exist has no `scoring` key, and its rows have a `NULL` score. Adopting references or thresholds later is a new `detector` version with the same weights |
| forecasters | `thresholds` (class thresholds per checkpoint and direction, score weights, references, saturation settings) and `detector_version` (the version string of the detector whose features it was trained on) |
| `historical_average` | additionally `slot_minutes`, `timezone`, `day_type_rule`, `min_dates_per_cell`, `min_wait_labels_per_cell`, `tie_break`, `unclassifiable_dates_dropped` |
| `paired_estimate` | `base_forecaster`, written as `model_type/version` |
| `littles_law` | the recency window and minimum count period in force |

Primary key:
- `pk_model_versions`: (`id`)

Foreign keys: none.

Unique constraints and unique indexes:
- `uq_model_versions_type_version`: UNIQUE (`model_type`, `version`). Registration is `INSERT ... ON CONFLICT (model_type, version) DO NOTHING RETURNING id` (the re-run rule is under "Rows" below).
- `uq_model_versions_active_per_type`: partial unique index on (`model_type`) WHERE `is_active`. At most one active version per type.
- `uq_model_versions_one_serving`: partial unique index on (`is_serving`) WHERE `is_serving`. Every indexed row holds `true`, so a second serving row is a duplicate.

CHECK constraints:
- `ck_model_versions_model_type`: `model_type IN ('detector','historical_average','random_forest','lstm','paired_estimate','littles_law')`
- `ck_model_versions_framework`: `framework IN ('ultralytics','onnxruntime','pytorch','sklearn','none')`
- `ck_model_versions_training_data_source`: `training_data_source IN ('real','synthetic')`
- `ck_model_versions_training_window`: `training_data_start IS NULL OR training_data_end IS NULL OR training_data_end >= training_data_start`
- `ck_model_versions_serving_is_forecaster`: `NOT is_serving OR model_type IN ('historical_average','random_forest','lstm')`
- `ck_model_versions_serving_is_active`: `NOT is_serving OR is_active`
- `ck_model_versions_metrics_object`: `jsonb_typeof(metrics) = 'object'` (added in review, section 12.1)
- `ck_model_versions_hyperparameters_object`: `jsonb_typeof(hyperparameters) = 'object'` (added in review; `NOT NULL` alone does not stop the JSON value `null`, a list or a string, section 1.2)

Indexes: none besides the unique ones.

Rows: a row is registered with both flags `false`. After registration **only
`is_active` and `is_serving` change**. Any change to weights, thresholds or
calibration is a new version.

Registering the same version again: the insert is
`INSERT ... ON CONFLICT (model_type, version) DO NOTHING RETURNING id`. If it
returns no `id`, the version is already registered. The script then writes
nothing else in that transaction (in particular no `historical_patterns`
rows), reports "already registered, nothing written" and stops. It never looks
up the existing `id` in order to add or replace anything. A changed artifact
needs a new version string.

Activation is done by one script in one transaction. A partial unique index
and a `CHECK` are checked row by row at once and cannot be deferred, so the
order matters: the old row is cleared in an earlier statement than the one
that sets the new row.

```sql
-- :new    = id of the forecaster version going into service
-- :new_ha = id of the historical_average version of the same training run
UPDATE model_versions SET is_serving = false WHERE is_serving;

UPDATE model_versions SET is_active = false
 WHERE model_type = 'historical_average' AND is_active AND id <> :new_ha;
UPDATE model_versions SET is_active = true WHERE id = :new_ha;

UPDATE model_versions SET is_active = false
 WHERE is_active AND id <> :new
   AND model_type = (SELECT model_type FROM model_versions WHERE id = :new);
UPDATE model_versions SET is_active = true, is_serving = true WHERE id = :new;
-- roll back unless the last statement changed exactly one row
```

For a detector only its own type is swapped and `is_serving` is not touched.
Rollback is the same script with the previous ids. The script refuses when the
active `historical_average` version has a different `training_data_start` or
`training_data_end` from the new serving row.

#### `historical_patterns` (added)

The Historical Average baseline of `docs/ml_plan.md` (section 9) stored as
rows, so the API can answer planner requests for departures more than 120
minutes ahead. The API and the worker share only PostgreSQL, and the API
cannot read the worker's artifact files, so the pattern has to be rows.

One row per model version, camera checkpoint, direction, day type and local
hour. At most 384 rows per version (2 checkpoints x 2 directions x 4 day
types x 24 hours). There are **no rows for `JB_CIQ` or `SECOND_LINK`**: for a
checkpoint without cameras the planner reads its paired checkpoint's row.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `INTEGER GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `model_version_id` | `INTEGER` | no | - | A `model_versions` row of type `historical_average` (writer rule) |
| `location_id` | `SMALLINT` | no | - | Only locations with `has_camera_coverage = true` (writer rule) |
| `direction` | `VARCHAR(10)` | no | - | Vocabulary `direction` |
| `day_type` | `VARCHAR(16)` | no | - | Vocabulary `day_type` |
| `hour_of_day` | `SMALLINT` | no | - | Local hour in `Asia/Singapore`, 0 to 23. A slot key, not a timestamp |
| `congestion_level` | `VARCHAR(10)` | no | - | The most frequent camera-derived class in the cell. On a tie, the more congested class |
| `low_count` | `INTEGER` | no | - | Buckets classed LOW |
| `moderate_count` | `INTEGER` | no | - | Buckets classed MODERATE |
| `high_count` | `INTEGER` | no | - | Buckets classed HIGH |
| `severe_count` | `INTEGER` | no | - | Buckets classed SEVERE |
| `sample_count` | `INTEGER` | no | - | Complete 5-minute buckets behind the row; the sum of the four counts |
| `distinct_dates` | `SMALLINT` | no | - | Number of local dates those buckets come from |
| `is_fallback` | `BOOLEAN` | no | `false` | `true`: the cell was sparse, so the class and counts are taken over all day types at this checkpoint, direction and hour |
| `median_wait_minutes` | `NUMERIC(5,1)` | yes | - | Median of accepted, training-block car waits of the build's one data source. Real database: `source IN ('field_timing','user_report')`. Demonstration database: `source = 'synthetic'`; the version is then `training_data_source = 'synthetic'`, so every answer from it is `UNAVAILABLE`. `NULL` unless the minimum-label policy allows a waiting time |
| `wait_sample_count` | `INTEGER` | no | `0` | Labels behind the median |
| `wait_is_fallback` | `BOOLEAN` | no | `false` | `true`: the median was taken over all day types at this hour |

There is no `data_source` column and no `created_at`: provenance and time come
from the `model_versions` row (`training_data_source`, `training_data_start`,
`training_data_end`, `trained_at`).

How a local date gets its `day_type` (a convention, not a finding). The table
below is the definition; `docs/ml_plan.md`, section 9, has to state the same
rule. The first match wins:

| `day_type` | The local date (Asia/Singapore) is |
|---|---|
| `PUBLIC_HOLIDAY` | A public holiday in Singapore, or in Malaysia when the holiday is nationwide or lists Johor (`MY-01`). Only `holiday_records` rows with `is_void = false` count |
| `SATURDAY` | Otherwise, a Saturday |
| `SUNDAY` | Otherwise, a Sunday |
| `WORKING_DAY` | Any other date |

A date is unclassifiable, and gets no day type, when its calendar year has no
Singapore holiday row or no Malaysian holiday row in `holiday_records`. School
holidays are not a day type.

Primary key:
- `pk_historical_patterns`: (`id`)

Foreign keys:
- `fk_historical_patterns_model_version_id_model_versions`: `model_version_id` -> `model_versions.id`, ON DELETE RESTRICT
- `fk_historical_patterns_location_id_locations`: `location_id` -> `locations.id`, ON DELETE RESTRICT

Unique constraints and unique indexes:
- `uq_historical_patterns_cell`: UNIQUE (`model_version_id`, `location_id`, `direction`, `day_type`, `hour_of_day`). All five columns are `NOT NULL`. It is also the index for the planner's read.

CHECK constraints:
- `ck_historical_patterns_direction`: `direction IN ('SG_TO_MY','MY_TO_SG')`
- `ck_historical_patterns_day_type`: `day_type IN ('WORKING_DAY','SATURDAY','SUNDAY','PUBLIC_HOLIDAY')`
- `ck_historical_patterns_hour_of_day`: `hour_of_day >= 0 AND hour_of_day <= 23`
- `ck_historical_patterns_congestion_level`: `congestion_level IN ('LOW','MODERATE','HIGH','SEVERE')`
- `ck_historical_patterns_counts_non_negative`: `low_count >= 0 AND moderate_count >= 0 AND high_count >= 0 AND severe_count >= 0`
- `ck_historical_patterns_sample_sum`: `sample_count > 0 AND sample_count = low_count + moderate_count + high_count + severe_count`
- `ck_historical_patterns_dates`: `distinct_dates >= 1 AND distinct_dates <= sample_count`
- `ck_historical_patterns_mode`: `(CASE congestion_level WHEN 'LOW' THEN low_count WHEN 'MODERATE' THEN moderate_count WHEN 'HIGH' THEN high_count ELSE severe_count END) = GREATEST(low_count, moderate_count, high_count, severe_count)`
- `ck_historical_patterns_wait`: `(median_wait_minutes IS NULL AND wait_sample_count = 0 AND NOT wait_is_fallback) OR (median_wait_minutes IS NOT NULL AND median_wait_minutes >= 0 AND median_wait_minutes <= 600 AND wait_sample_count > 0)`

Indexes: none besides the unique constraint.

Rows: immutable. Only the Phase 7 registration script writes this table, in
the same transaction as its `model_versions` row. If that insert returns no
`id` because the version is already registered (section 4.3,
`model_versions`, "Rows"), no pattern row is written. Rows are never updated
or deleted; a rebuild is a new model version with new rows, and the old rows
stay so that rollback and stored plans keep working. The API reads it with two
statements per request: the active `historical_average` version once, then all
the needed cells in one `SELECT` filtered by that `model_version_id`, so one
plan can never mix two versions.

### 4.4 Collected data (`backend/app/models/collected.py`)

#### `api_collection_logs`

One row per collector run per source, successful or not. This is the evidence
for the external-API health endpoint and for the reliability discussion in the
report. The log row is inserted first with `status = 'running'` and committed;
the data transaction follows; then the row is closed in its own transaction.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `source` | `VARCHAR(24)` | no | - | Vocabulary API `source` |
| `job_name` | `VARCHAR(24)` | no | - | Vocabulary `job_name` |
| `started_at` | `TIMESTAMPTZ` | no | `now()` | Always left to its default. The worker never sends a Python timestamp for it |
| `finished_at` | `TIMESTAMPTZ` | yes | - | `NULL` exactly while the run is `running`. Set in SQL by the closing statement (`finished_at = now()`), never from the worker's own clock |
| `status` | `VARCHAR(8)` | no | `'running'` | Vocabulary log `status` |
| `http_status` | `SMALLINT` | yes | - | Last HTTP status received, if any |
| `records_fetched` | `INTEGER` | no | `0` | |
| `records_inserted` | `INTEGER` | no | `0` | `0` when everything fetched was already stored |
| `attempt_count` | `SMALLINT` | no | `1` | Including retries |
| `error_message` | `TEXT` | yes | - | Never contains a key or token |
| `period_start` | `DATE` | yes | - | First Singapore-local date a back-fill batch covered, inclusive |
| `period_end` | `DATE` | yes | - | Last date, inclusive |

Primary key:
- `pk_api_collection_logs`: (`id`)

Foreign keys: none.

Unique constraints and unique indexes: none.

CHECK constraints:
- `ck_api_collection_logs_source`: `source IN ('lta_datamall','datagovsg','open_meteo','open_meteo_archive','nager_date','holidays_library','school_calendar_csv')`
- `ck_api_collection_logs_job_name`: `job_name IN ('collect_images','sync_weather','sync_holidays','backfill_images','backfill_weather')`
- `ck_api_collection_logs_status`: `status IN ('running','success','partial','failed')`
- `ck_api_collection_logs_http_status_range`: `http_status IS NULL OR (http_status >= 100 AND http_status <= 599)`
- `ck_api_collection_logs_records_non_negative`: `records_fetched >= 0 AND records_inserted >= 0`
- `ck_api_collection_logs_attempt_count`: `attempt_count >= 1`
- `ck_api_collection_logs_running_unfinished`: `(status = 'running') = (finished_at IS NULL)`
- `ck_api_collection_logs_finished_after_started`: `finished_at IS NULL OR finished_at >= started_at`
- `ck_api_collection_logs_period_pair`: `(period_start IS NULL AND period_end IS NULL) OR (period_start IS NOT NULL AND period_end IS NOT NULL AND period_end >= period_start)`
- `ck_api_collection_logs_backfill_period`: `job_name NOT IN ('backfill_images','backfill_weather') OR period_start IS NOT NULL`

Indexes:
- `ix_api_collection_logs_source_job_started`: (`source` ascending, `job_name` ascending, `started_at` DESC), for the health endpoint's "newest row, newest success, failures since"

Rows: a row is updated once, when it is closed (`status`, `finished_at`, the
counts, `http_status`, `error_message`). A closed row is never changed. The
demonstration feed job writes no row here.

Both timestamps come from the database clock. The closing statement is
`UPDATE api_collection_logs SET status = :status, finished_at = now(), ... WHERE id = :id`
(in SQLAlchemy, `finished_at=func.now()`). If the worker wrote `finished_at`
from its own clock and that clock ran slightly behind the database server's,
a run that fails within milliseconds would give `finished_at < started_at`,
`ck_api_collection_logs_finished_after_started` would refuse the update, and
the row would stay `running`.

#### `traffic_images`

Metadata for every camera image fetched; the JPEG itself lives on disk or
object storage at `storage_path`. A row is inserted only after the file is
saved (or skipped as a duplicate); a failed download inserts nothing. A frame
with no trusted capture time is rejected and logged, never stored, and fetch
time is never used as capture time.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `camera_id` | `SMALLINT` | no | - | |
| `captured_at` | `TIMESTAMPTZ` | no | - | Capture time given by the source |
| `fetched_at` | `TIMESTAMPTZ` | no | `now()` | |
| `source_url` | `VARCHAR(500)` | no | - | Stored without its query string (links expire and may carry a signature) |
| `storage_path` | `VARCHAR(300)` | yes | - | Key relative to `IMAGE_STORAGE_DIR`, never an absolute path. `NULL` = no file is held (deleted by retention, lost, or never downloaded) |
| `content_md5` | `CHAR(32)` | no | - | Lower-case hex MD5 of the image |
| `width` | `INTEGER` | yes | - | Pixels. `NULL` only for an `invalid` row |
| `height` | `INTEGER` | yes | - | Pixels. `NULL` only for an `invalid` row |
| `file_size_bytes` | `INTEGER` | yes | - | `NULL` only for a duplicate skipped before download |
| `status` | `VARCHAR(12)` | no | `'pending'` | Vocabulary image `status`, meanings below |
| `collection_log_id` | `BIGINT` | yes | - | The collector run that fetched it (audit only) |

| `status` | Meaning |
|---|---|
| `pending` | The file is stored and has not been analysed yet |
| `processed` | The detector ran and `traffic_records` rows were written |
| `duplicate` | Same MD5 as the camera's previous frame (a stalled camera); not sent to YOLO |
| `invalid` | The file cannot be decoded or has the wrong size |
| `expired` | The file was removed or lost before analysis; the row was never analysed |

Primary key:
- `pk_traffic_images`: (`id`)

Foreign keys:
- `fk_traffic_images_camera_id_cameras`: `camera_id` -> `cameras.id`, ON DELETE RESTRICT
- `fk_traffic_images_collection_log_id_api_collection_logs`: `collection_log_id` -> `api_collection_logs.id`, ON DELETE SET NULL

Unique constraints and unique indexes:
- `uq_traffic_images_camera_id_captured_at`: UNIQUE (`camera_id`, `captured_at`). It prevents storing the same frame twice; inserts use `ON CONFLICT DO NOTHING`. Scanned backwards it also gives a camera's previous and latest frame.

CHECK constraints:
- `ck_traffic_images_content_md5_hex`: `content_md5 ~ '^[0-9a-f]{32}$'`
- `ck_traffic_images_dimensions_positive`: `(width IS NULL OR width > 0) AND (height IS NULL OR height > 0)`
- `ck_traffic_images_file_size_positive`: `file_size_bytes IS NULL OR file_size_bytes > 0`
- `ck_traffic_images_status`: `status IN ('pending','processed','duplicate','invalid','expired')`
- `ck_traffic_images_pending_has_file`: `status <> 'pending' OR storage_path IS NOT NULL`
- `ck_traffic_images_expired_no_file`: `status <> 'expired' OR storage_path IS NULL`
- `ck_traffic_images_size_known`: `status = 'invalid' OR (width IS NOT NULL AND height IS NOT NULL)`

Indexes:
- `ix_traffic_images_pending`: partial index on (`captured_at` ascending) WHERE `status = 'pending'`, for the detector job's queue
- `ix_traffic_images_has_file`: partial index on (`fetched_at` ascending) WHERE `storage_path IS NOT NULL`, for the retention job

Rows: after insert only `status` and `storage_path` change (and
`collection_log_id` through its `SET NULL`). The back-fill may set an
`expired` row back to `pending`, with a new `storage_path`, when it re-fetches
the archived frame and its MD5 equals `content_md5`. In the demonstration
database this table stays empty.

#### `traffic_records`

The features extracted from one region of one image, or, in the demonstration
database only, one generated row per placeholder region and 5-minute bucket.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `image_id` | `BIGINT` | yes | - | The analysed image. `NULL` exactly for a synthetic row |
| `camera_region_id` | `INTEGER` | no | - | |
| `location_id` | `SMALLINT` | no | - | Copied from the region (denormalised: it could be looked up through `camera_region_id`, and is copied so that the most common query, a checkpoint's time series, needs no join) |
| `direction` | `VARCHAR(10)` | no | - | Copied from the region. Vocabulary `direction` |
| `observed_at` | `TIMESTAMPTZ` | no | - | Real row: equal to `traffic_images.captured_at` of `image_id`. Synthetic row: start of the 5-minute bucket |
| `car_count` | `SMALLINT` | no | - | |
| `motorcycle_count` | `SMALLINT` | no | - | |
| `bus_count` | `SMALLINT` | no | - | |
| `heavy_vehicle_count` | `SMALLINT` | no | - | Trucks and other heavy vehicles |
| `total_vehicle_count` | `SMALLINT` | no | - | Sum of the four counts |
| `vehicle_density` | `REAL` | no | - | 0 to 1 (`docs/ml_plan.md`, section 3) |
| `median_spacing` | `REAL` | yes | - | Median gap between consecutive vehicles along the lane axis, 0 to 1. `NULL` when fewer than 3 vehicles. Renamed from `mean_spacing` |
| `congestion_score` | `REAL` | yes | - | 0 to 100. `NULL` until reference values exist. Computed with the references in `hyperparameters.scoring` of the row's detector version. A proxy for classifying congestion; never a waiting-time label. The table has no level column; the paragraph after the constraints says how a level is derived |
| `is_saturated` | `BOOLEAN` | no | - | The queue reaches the upstream end of the region and covers most of its length: the count is a lower bound |
| `mean_detection_confidence` | `REAL` | yes | - | 0 to 1. `NULL` when no vehicle was detected |
| `detections` | `JSONB` | yes | - | Only the boxes assigned to this region. SQL `NULL` = boxes not kept; `[]` = none. The writer passes Python `None` for "not kept", which is stored as SQL `NULL` only because the column is `JSONB(none_as_null=True)` (section 1.2). Element: `{"c": COCO class id, "s": score, "b": [x1, y1, x2, y2]}` with normalised coordinates |
| `inference_ms` | `REAL` | yes | - | Time per frame as defined in ml_plan section 1: decoded image in, feature rows of all its regions out. The same value is stored on every region row of one frame (Phase 5 contract F-1) |
| `detector_model_version_id` | `INTEGER` | yes | - | The detector version. `NULL` exactly for a synthetic row |
| `data_source` | `VARCHAR(10)` | no | - | Vocabulary `data_source`. **No default** |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |

Primary key:
- `pk_traffic_records`: (`id`)

Foreign keys:
- `fk_traffic_records_image_id_traffic_images`: `image_id` -> `traffic_images.id`, ON DELETE CASCADE
- `fk_traffic_records_camera_region_id_camera_regions`: `camera_region_id` -> `camera_regions.id`, ON DELETE RESTRICT
- `fk_traffic_records_location_id_locations`: `location_id` -> `locations.id`, ON DELETE RESTRICT
- `fk_traffic_records_detector_model_version_id_model_versions`: `detector_model_version_id` -> `model_versions.id`, ON DELETE RESTRICT

Unique constraints and unique indexes:
- `uq_traffic_records_image_region_detector`: UNIQUE (`image_id`, `camera_region_id`, `detector_model_version_id`). One row per region per image per detector version, so re-running a newer detector over old images adds rows instead of overwriting history. It covers real rows, where all three are non-null; `NULL` values are distinct, so it does not constrain synthetic rows. (The column-list name would be 70 bytes.)
- `uq_traffic_records_synthetic_region_time`: partial unique index on (`camera_region_id`, `observed_at`) WHERE `data_source = 'synthetic'`. It makes the generator loader and the demonstration feed job safe to repeat: `ON CONFLICT (camera_region_id, observed_at) WHERE data_source = 'synthetic' DO NOTHING`.

CHECK constraints:
- `ck_traffic_records_direction`: `direction IN ('SG_TO_MY','MY_TO_SG')`
- `ck_traffic_records_counts_non_negative`: `car_count >= 0 AND motorcycle_count >= 0 AND bus_count >= 0 AND heavy_vehicle_count >= 0 AND total_vehicle_count >= 0`
- `ck_traffic_records_total`: `total_vehicle_count = car_count + motorcycle_count + bus_count + heavy_vehicle_count`
- `ck_traffic_records_density_range`: `vehicle_density >= 0 AND vehicle_density <= 1`
- `ck_traffic_records_spacing_range`: `median_spacing IS NULL OR (median_spacing >= 0 AND median_spacing <= 1)`
- `ck_traffic_records_score_range`: `congestion_score IS NULL OR (congestion_score >= 0 AND congestion_score <= 100)`
- `ck_traffic_records_confidence_range`: `mean_detection_confidence IS NULL OR (mean_detection_confidence >= 0 AND mean_detection_confidence <= 1)`
- `ck_traffic_records_detections_array`: `detections IS NULL OR jsonb_typeof(detections) = 'array'`
- `ck_traffic_records_inference_ms`: `inference_ms IS NULL OR (inference_ms >= 0 AND inference_ms < 'Infinity')` (the upper test refuses `NaN` and `Infinity`, section 1)
- `ck_traffic_records_data_source`: `data_source IN ('real','synthetic')`
- `ck_traffic_records_provenance`: `(data_source = 'real' AND image_id IS NOT NULL AND detector_model_version_id IS NOT NULL) OR (data_source = 'synthetic' AND image_id IS NULL AND detector_model_version_id IS NULL)`

Indexes:
- `ix_traffic_records_loc_dir_time`: (`location_id` ascending, `direction` ascending, `observed_at` DESC)

Rows: immutable. A row is never updated. One repository function writes this
table and copies `location_id` and `direction` from the region.

**Where an observed congestion level comes from.** The brief requires a
congestion status from the traffic and analytics endpoints, but this table
stores only the score. A level (`LOW` to `SEVERE`) is always derived when the
row is read, from a score and a set of class thresholds, and both come from
`model_versions.hyperparameters` in the database, never from an artifact file.
A score may only be classified with thresholds that were computed from scores
using the same references. Every response that carries an observed level also
names the model version whose thresholds were used.

| Situation | How the level is derived |
|---|---|
| No serving forecaster yet (Phases 5 and 6) | The stored `congestion_score` is classified with `scoring.provisional_thresholds` of the row's own detector version. The response marks the level as provisional. A `NULL` score, or a detector version without provisional thresholds, gives no level |
| A serving forecaster exists (from Phase 7) | The stored score is not used, because it may have been computed with provisional references. The API recomputes the score of each 5-minute bucket from the stored counts, `vehicle_density` and `median_spacing` with the references in `thresholds` of the serving forecaster's row, and classifies it with the class thresholds of that same row. It uses the same PyTorch-free `app.ml` function as the dataset builder (section 7) |
| `JB_CIQ` and `SECOND_LINK` | They have no camera coverage, so no level is derived for them directly. The paired checkpoint's level is shown, labelled as a paired estimate |

The first row follows the schema-gaps decision (provisional set in the
detector row, final set in the forecaster row). The second row is a proposed
read rule that no decision spelled out; `docs/ml_plan.md`, sections 3, 7 and
13, has to state the same rule. Neither needs a column.

**Settled in Phase 8 (owner to confirm):** the second row was built for the
three `/traffic` answers and for analytics. The dataset builder's row rules
are pandas code, which the API may not load, so they were rewritten in plain
Python in `app/ml/read_levels.py` and checked against the builder by a test;
`app/ml/scoring.py` gives the region score and the class. Within a bucket each
region keeps its latest row that is like the training rows (1920 x 1080 frame,
the training detection settings), else its latest row; a bucket without a
level names why (`incomplete`, `thresholds_invalid`, `regions_changed`,
`rows_not_like_training`, `no_thresholds`). Every such answer carries
`level_rule`, which names the rule and the serving version. Without a serving
forecaster `/traffic` keeps the first row (labelled provisional), and
analytics give no level at all, only counts.

#### `weather_records`

One row per area (`SG`, `JB`) per valid time from Open-Meteo. These are
grid-cell model values, not measurements, which is why the time column is
`valid_at` (renamed from `observed_at`). All measurement columns are nullable:
a missing value is stored as `NULL`, never as zero.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `area_code` | `VARCHAR(2)` | no | - | Vocabulary `area_code` |
| `valid_at` | `TIMESTAMPTZ` | no | - | The time the value is valid for: Open-Meteo `current.time`, or the archive hour |
| `interval_seconds` | `INTEGER` | no | - | The period a sum such as rainfall covers: the `interval` returned with a live row (900 was seen), 3600 for an hourly archive row |
| `temperature_c` | `REAL` | yes | - | |
| `rainfall_mm` | `REAL` | yes | - | Sum over `interval_seconds`; normalised by it before use |
| `precipitation_mm` | `REAL` | yes | - | Sum over `interval_seconds` |
| `relative_humidity_pct` | `REAL` | yes | - | |
| `wind_speed_kmh` | `REAL` | yes | - | |
| `weather_code` | `SMALLINT` | yes | - | WMO weather code |
| `source` | `VARCHAR(20)` | no | - | Vocabulary weather `source` |
| `fetched_at` | `TIMESTAMPTZ` | no | `now()` | |

Primary key:
- `pk_weather_records`: (`id`)

Foreign keys: none.

Unique constraints and unique indexes:
- `uq_weather_records_area_code_valid_at`: UNIQUE (`area_code`, `valid_at`). Also the index for the as-of join and the latest-value read.

CHECK constraints:
- `ck_weather_records_area_code`: `area_code IN ('SG','JB')`
- `ck_weather_records_interval_positive`: `interval_seconds > 0`
- `ck_weather_records_temperature_finite`: `temperature_c IS NULL OR (temperature_c > '-Infinity' AND temperature_c < 'Infinity')` (added in review; refuses `NaN` and both infinities without inventing a temperature range)
- `ck_weather_records_rainfall_non_negative`: `rainfall_mm IS NULL OR (rainfall_mm >= 0 AND rainfall_mm < 'Infinity')`
- `ck_weather_records_precipitation_non_negative`: `precipitation_mm IS NULL OR (precipitation_mm >= 0 AND precipitation_mm < 'Infinity')`
- `ck_weather_records_humidity_range`: `relative_humidity_pct IS NULL OR (relative_humidity_pct >= 0 AND relative_humidity_pct <= 100)`
- `ck_weather_records_wind_non_negative`: `wind_speed_kmh IS NULL OR (wind_speed_kmh >= 0 AND wind_speed_kmh < 'Infinity')`
- `ck_weather_records_weather_code_range`: `weather_code IS NULL OR (weather_code >= 0 AND weather_code <= 99)`
- `ck_weather_records_source`: `source IN ('open_meteo','open_meteo_archive')`

Indexes: none besides the unique constraint.

Rows: immutable. The first value stored for an area and time wins
(`ON CONFLICT DO NOTHING`); the archive back-fill never overwrites a live row.
A value the source did not supply, or one that reaches the writer as `NaN`
(for example out of pandas or NumPy), is written as `None` and stored as
`NULL`. The `< 'Infinity'` tests above refuse a `NaN` that slips
through, because PostgreSQL sorts `NaN` above `Infinity`.

### 4.5 Ground truth (`backend/app/models/ground_truth.py`)

#### `wait_observations`

Measured waiting times: the only source of waiting-time labels. The congestion
score is never written here.

`source` is decided by the server from the `users` row read on each request,
never by the client: role `field_surveyor` gives `field_timing`; any other
role gives `user_report`. `synthetic` is never accepted through the API;
synthetic rows are written only by the generator loader, in the demonstration
database.

A field timing sends the queue-join time and the clearance time, and the
server computes the wait. A user report sends the queue-join time and a wait.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `location_id` | `SMALLINT` | no | - | |
| `direction` | `VARCHAR(10)` | no | - | Vocabulary `direction` |
| `travel_mode` | `VARCHAR(16)` | no | - | Vocabulary `travel_mode` (waits). Clearance times differ by mode and are never averaged together |
| `observed_at` | `TIMESTAMPTZ` | no | - | The moment the vehicle joined the queue. The bucket key for the dataset builder |
| `cleared_at` | `TIMESTAMPTZ` | yes | - | The moment it left the last control point. Set for field timings and only for them |
| `wait_minutes` | `NUMERIC(6,2)` | no | - | The label. For a field timing: seconds between the two times, divided by 60, rounded to 2 decimals by the server |
| `source` | `VARCHAR(16)` | no | - | Vocabulary wait `source`. No default |
| `user_id` | `UUID` | yes | - | The account that recorded the row. `NULL` after that account is deleted, and always `NULL` for a synthetic row |
| `quality_status` | `VARCHAR(16)` | no | `'pending'` | Vocabulary `quality_status`, meanings below |
| `quality_notes` | `VARCHAR(1000)` | yes | - | Written only by the automatic rule, the review endpoint and, for synthetic rows, the generator loader (codes such as `auto:accepted`, `pending:guest`, `flag:overlap(id=..)`, `review: ...`, `generated`). Never free text from the reporter |
| `reviewed_at` | `TIMESTAMPTZ` | yes | - | Set only by the admin review endpoint |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |

| `quality_status` | Meaning |
|---|---|
| `pending` | Stored and valid, from a guest account, waiting for one human look |
| `flagged` | An automatic check raised a named concern (overlap, resubmission, far from the median of neighbours) |
| `accepted` | Passed the automatic rule (`reviewed_at` is `NULL`) or accepted by the admin (`reviewed_at` set) |
| `rejected` | An admin decision only; `reviewed_at` is always set |

Synthetic rows exist in the demonstration database only. The generator loader
inserts each one with exactly these values: `source = 'synthetic'`, `user_id`
`NULL`, `cleared_at` `NULL`, `reviewed_at` `NULL`,
`quality_status = 'accepted'` (written explicitly; the column default is
`'pending'`, and a row left at the default would never become a label) and
`quality_notes = 'generated'`. On these rows `accepted` means "generator
output", not "passed a check".

Primary key:
- `pk_wait_observations`: (`id`)

Foreign keys:
- `fk_wait_observations_location_id_locations`: `location_id` -> `locations.id`, ON DELETE RESTRICT
- `fk_wait_observations_user_id_users`: `user_id` -> `users.id`, ON DELETE SET NULL

Unique constraints and unique indexes:
- `uq_wait_observations_user_slot`: partial unique index on (`user_id`, `location_id`, `direction`, `observed_at`) WHERE `quality_status <> 'rejected'`. It makes a retried POST and a re-run of the sheet script idempotent (the API answers 409 with the stored row; Update, 25 November 2026: as built in Phase 6 the API answers 200 with the stored row for a taken slot, not 409 (a new row is 201); seen again in the Phase 10 test-mode runs) and lets a rejected row be re-entered. Rows with `user_id` `NULL` are not constrained. The key has no `travel_mode`, unlike `uq_throughput_observations_slot`. This is a known limit: one account can store one waiting time per checkpoint, direction and queue-join second, whatever the mode. It fits the entry design, in which an account records the crossing of the one vehicle its holder is in.

CHECK constraints:
- `ck_wait_observations_direction`: `direction IN ('SG_TO_MY','MY_TO_SG')`
- `ck_wait_observations_travel_mode`: `travel_mode IN ('car','motorcycle','bus','other')`
- `ck_wait_observations_source`: `source IN ('field_timing','user_report','synthetic')`
- `ck_wait_observations_quality_status`: `quality_status IN ('pending','accepted','flagged','rejected')`
- `ck_wait_observations_wait_range`: `wait_minutes >= 0 AND wait_minutes <= 600`
- `ck_wait_observations_cleared_iff_field_timing`: `(cleared_at IS NOT NULL) = (source = 'field_timing')`
- `ck_wait_observations_cleared_consistent`: `cleared_at IS NULL OR (cleared_at >= observed_at AND abs(wait_minutes - EXTRACT(EPOCH FROM (cleared_at - observed_at)) / 60.0) <= 0.01)`
- `ck_wait_observations_synthetic_unattributed`: `source <> 'synthetic' OR (user_id IS NULL AND reviewed_at IS NULL)`
- `ck_wait_observations_review_final`: `reviewed_at IS NULL OR quality_status IN ('accepted','rejected')`
- `ck_wait_observations_rejected_reviewed`: `quality_status <> 'rejected' OR reviewed_at IS NOT NULL`

All of these still hold when `user_id` becomes `NULL` on account deletion. The
0.01-minute tolerance in `ck_wait_observations_cleared_consistent` covers
rounding to 2 decimals. It relies on `EXTRACT(EPOCH FROM interval)` returning
`numeric` (PostgreSQL 14 and later) and needs a Phase 2 test with timestamps
to the second.

Indexes:
- `ix_wait_observations_location_direction_observed`: (`location_id`, `direction`, `observed_at`), all ascending

There is no index on `user_id` alone, `quality_status` or `reviewed_at`: the
table will hold hundreds of rows.

Rows: the measured values (`location_id`, `direction`, `travel_mode`,
`observed_at`, `cleared_at`, `wait_minutes`, `source`) never change. No
endpoint edits them; a wrong row is rejected and entered again. Only
`quality_status`, `quality_notes` and `reviewed_at` change, through the review
endpoint, along these transitions: `pending` to `accepted` or `rejected`;
`flagged` to `accepted` or `rejected`; `accepted` to `rejected`; `rejected` is
final.

Label rule: a row is a training label only when
`quality_status = 'accepted' AND source IN ('field_timing','user_report')`.
The filter is a whitelist, so a new source value could never become a label by
accident.

#### `throughput_observations` (added)

Vehicles counted past a reference line over a known period. Little's Law needs
a throughput value (vehicles per minute), and the brief requires that it come
from observed vehicle passage. Still images taken minutes apart cannot supply
it, so it is measured in the field and stored. When no recent count exists for
a checkpoint, direction and mode, the Little's Law estimate is reported as
unavailable.

There is one write path: `POST /observations/throughput`, for the role
`field_surveyor`. Paper sheets are posted row by row by a helper script
through the same endpoint.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `location_id` | `SMALLINT` | no | - | |
| `direction` | `VARCHAR(10)` | no | - | Vocabulary `direction` |
| `travel_mode` | `VARCHAR(16)` | no | - | Vocabulary `travel_mode` (throughput). The count and the queue it is paired with must refer to the same vehicles: `car` pairs with `car_count`, `mixed` with `total_vehicle_count` |
| `observed_at` | `TIMESTAMPTZ` | no | - | Start of the counting period |
| `vehicles_counted` | `INTEGER` | no | - | May be 0 (a real observation; the estimate is then unavailable) |
| `period_seconds` | `INTEGER` | no | - | 1 to 3600. The upper bound guards against typing errors; it is a convention, not a finding |
| `lanes_open` | `SMALLINT` | yes | - | Recorded only if visible. `NULL` = not visible or not recorded; never 0 |
| `source` | `VARCHAR(16)` | no | `'field_count'` | Vocabulary throughput `source` |
| `created_at` | `TIMESTAMPTZ` | no | `now()` | |

There is no `user_id`, no `quality_status` and no review column: a throughput
count is never a label. A mistyped row is deleted by the admin and entered
again.

Primary key:
- `pk_throughput_observations`: (`id`)

Foreign keys:
- `fk_throughput_observations_location_id_locations`: `location_id` -> `locations.id`, ON DELETE RESTRICT

Unique constraints and unique indexes:
- `uq_throughput_observations_slot`: UNIQUE (`location_id`, `direction`, `travel_mode`, `observed_at`). Also the index for the "latest count" read.

CHECK constraints:
- `ck_throughput_observations_direction`: `direction IN ('SG_TO_MY','MY_TO_SG')`
- `ck_throughput_observations_travel_mode`: `travel_mode IN ('car','motorcycle','bus','mixed')`
- `ck_throughput_observations_vehicles`: `vehicles_counted >= 0`
- `ck_throughput_observations_period`: `period_seconds > 0 AND period_seconds <= 3600`
- `ck_throughput_observations_lanes`: `lanes_open IS NULL OR lanes_open >= 1`
- `ck_throughput_observations_source`: `source IN ('field_count')`

Indexes: none besides the unique constraint.

Rows: immutable; never updated, deleted only by the admin endpoint. In the
demonstration database this table stays empty.

### 4.6 Outputs (`backend/app/models/outputs.py`)

#### `prediction_results`

Every forecast the system has produced. The worker writes the rows after each
collection cycle that stored new frames; an API request only reads them.
Storing predictions also allows later scoring of forecast against what
actually happened; section 7 says how a stored row is matched to what was
observed.

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | no | identity | Primary key |
| `location_id` | `SMALLINT` | no | - | |
| `direction` | `VARCHAR(10)` | no | - | Vocabulary `direction` |
| `generated_at` | `TIMESTAMPTZ` | no | - | One timestamp shared by all rows of one worker cycle. The prediction timestamp the brief asks for |
| `target_time` | `TIMESTAMPTZ` | no | - | Start of the latest input 5-minute bucket plus the horizon (proposed definition) |
| `horizon_minutes` | `SMALLINT` | no | - | `0`, `30`, `60` or `120` |
| `predicted_wait_minutes` | `NUMERIC(5,1)` | yes | - | `NULL` when there is no defensible waiting-time estimate; the row still carries a congestion level. Refers to cars; the table has no travel-mode column |
| `wait_lower_minutes` | `NUMERIC(5,1)` | yes | - | Lower bound of the calibrated prediction interval |
| `wait_upper_minutes` | `NUMERIC(5,1)` | yes | - | Upper bound |
| `congestion_level` | `VARCHAR(10)` | yes | - | Vocabulary `congestion_level` |
| `trend` | `VARCHAR(12)` | yes | - | Vocabulary `trend`. `NULL` at horizon 0 and when there is no usable forecast |
| `confidence_level` | `VARCHAR(12)` | no | - | Vocabulary `confidence_level`. One column for two outputs, explained below |
| `confidence_basis` | `VARCHAR(300)` | no | - | In words, where the confidence came from, for example "split-conformal interval from held-out calibration residuals" or "paired estimate from Woodlands, no local cameras" |
| `method` | `VARCHAR(20)` | no | - | Vocabulary prediction `method` |
| `model_version_id` | `INTEGER` | no | - | Every prediction is traceable to the exact version that produced it, including its calibration |
| `input_traffic_record_id` | `BIGINT` | yes | - | The most recent `traffic_records` row among the regions used; for a paired estimate, the paired Singapore checkpoint's row |
| `data_source` | `VARCHAR(10)` | no | - | Vocabulary `data_source`. **No default** |

`confidence_level` describes the waiting time when `predicted_wait_minutes` is
not null. Otherwise it describes the congestion-class forecast, and
`confidence_basis` begins with "class only". `UNAVAILABLE` is used when there
is no usable forecast at all, and for every row produced from a synthetic
model. This is what lets a paired estimate with no waiting time still be
stored as `LOW`, as honesty rule 1 in `docs/architecture.md` requires.

The interval constraint is only "lower is not above upper": a calibrated
interval may legitimately not contain the median.

Primary key:
- `pk_prediction_results`: (`id`)

Foreign keys:
- `fk_prediction_results_location_id_locations`: `location_id` -> `locations.id`, ON DELETE RESTRICT
- `fk_prediction_results_model_version_id_model_versions`: `model_version_id` -> `model_versions.id`, ON DELETE RESTRICT
- `fk_prediction_results_input_traffic_record_id_traffic_records`: `input_traffic_record_id` -> `traffic_records.id`, ON DELETE SET NULL

Unique constraints and unique indexes:
- `uq_prediction_results_cycle_horizon_version`: UNIQUE (`location_id`, `direction`, `generated_at`, `horizon_minutes`, `model_version_id`). Scanned backwards it serves "latest rows per checkpoint and direction". (The column-list name would be 89 bytes.)

CHECK constraints:
- `ck_prediction_results_direction`: `direction IN ('SG_TO_MY','MY_TO_SG')`
- `ck_prediction_results_horizon`: `horizon_minutes IN (0, 30, 60, 120)`
- `ck_prediction_results_wait_range`: `predicted_wait_minutes IS NULL OR (predicted_wait_minutes >= 0 AND predicted_wait_minutes <= 600)`
- `ck_prediction_results_lower_non_negative`: `wait_lower_minutes IS NULL OR (wait_lower_minutes >= 0 AND wait_lower_minutes <> 'NaN')`
- `ck_prediction_results_upper_not_nan`: `wait_upper_minutes IS NULL OR wait_upper_minutes <> 'NaN'` (added in review. Without these two tests a `NaN` bound passes: `NaN >= 0` and `lower <= NaN` are both true in PostgreSQL, section 1. No upper limit in minutes is set for the bounds, because none is documented)
- `ck_prediction_results_interval_pair`: `(wait_lower_minutes IS NULL) = (wait_upper_minutes IS NULL)`
- `ck_prediction_results_interval_needs_wait`: `wait_lower_minutes IS NULL OR predicted_wait_minutes IS NOT NULL`
- `ck_prediction_results_interval_order`: `wait_lower_minutes IS NULL OR wait_upper_minutes IS NULL OR wait_lower_minutes <= wait_upper_minutes`
- `ck_prediction_results_congestion_level`: `congestion_level IS NULL OR congestion_level IN ('LOW','MODERATE','HIGH','SEVERE')`
- `ck_prediction_results_trend`: `trend IS NULL OR trend IN ('increasing','stable','decreasing')`
- `ck_prediction_results_confidence_level`: `confidence_level IN ('HIGH','MEDIUM','LOW','UNAVAILABLE')`
- `ck_prediction_results_method`: `method IN ('lstm','random_forest','historical_average','littles_law','paired_estimate')`
- `ck_prediction_results_data_source`: `data_source IN ('real','synthetic')`
- `ck_prediction_results_has_output`: `congestion_level IS NOT NULL OR predicted_wait_minutes IS NOT NULL OR confidence_level = 'UNAVAILABLE'`
- `ck_prediction_results_paired_not_high`: `method <> 'paired_estimate' OR confidence_level <> 'HIGH'`
- `ck_prediction_results_synthetic_unavailable`: `data_source = 'real' OR confidence_level = 'UNAVAILABLE'`

Indexes:
- `ix_prediction_results_location_id_direction_target_time`: (`location_id`, `direction`, `target_time`), all ascending

There is no index on `input_traffic_record_id` or `model_version_id`.

Rows: immutable. A row is never updated; only `input_traffic_record_id` can
become `NULL` through its `SET NULL`.

Which model version a row references (a rule for the worker, with tests; a
`CHECK` cannot read another table):

| `method` | `model_version_id` references |
|---|---|
| `lstm`, `random_forest`, `historical_average` | A version of that same `model_type`: the serving row, or the active `historical_average` when it is used as the fallback |
| `paired_estimate` | The active `paired_estimate` version if a Stage 1 model exists; otherwise (Stage 0) the forecaster version whose Singapore-side forecast was copied |
| `littles_law` | The active `littles_law` version |

For a Stage 1 paired row, the forecaster that supplied the copied class is
recovered from the paired Singapore checkpoint's row with the same
`direction`, `generated_at` and `horizon_minutes`.

### 4.7 Columns with no documented reader

These columns are kept although no endpoint, job or feature in the documents
reads them yet. None is dropped, because each is named by the brief, by an
accepted decision, or is collected for the report.

| Column | Why it is kept |
|---|---|
| `notification_settings.push_token` | Never written; decision 14 names it |
| `users.last_login_at` | Written at guest creation, login and registration; shown nowhere yet. It is personal data with no reader, kept because two decisions define it; it would be the natural input if unreachable guest accounts are ever purged (section 5.2) |
| `holiday_records.local_name` | Collected from the source |
| `weather_records.relative_humidity_pct`, `weather_code`, `precipitation_mm` | Collected; not in the feature list |
| `user_preferences.commuter_type`, `usual_travel_period` | Returned by the profile endpoints only |
| `throughput_observations.lanes_open` | Report analysis only |
| `traffic_images.collection_log_id` | Audit only |

## 5. Open schema points

### 5.1 Settled on 12 November 2026

| Former open point | What was decided |
|---|---|
| Historical-average pattern for planner requests beyond 2 hours | New table `historical_patterns`, written by the Phase 7 registration script in the same transaction as its `model_versions` row. `travel_plans` gains `estimate_basis`, `method` and `model_version_id`, and a `CHECK` that caps a pattern answer at LOW |
| Which forecaster is in service | `model_versions.is_serving`, at most one in the table, for all checkpoints and directions. Closed lists for `model_type` and `framework`. Calibration is part of a forecaster version, not a type of its own. A fixed activation order |
| Synthetic demonstration rows | A separate local database `causeway_traffic_demo`. The four row markers are kept. The value `mixed` is removed. `traffic_records.image_id` and `detector_model_version_id` are nullable and tied to `data_source` by a `CHECK`; synthetic rows get their own partial unique index. No `data_source` column is added to any other table |
| The column `mean_spacing` | Renamed `median_spacing`: the stored statistic is the median. A proposed name (section 5.2) |
| Session renewal (decision 15) | New table `refresh_tokens`: rotating opaque tokens stored as SHA-256 hashes, for guests and registered users alike |
| Who reviews waiting-time reports, and how throughput is entered | An automatic rule at insert plus one admin-only review endpoint. `wait_observations` gains `cleared_at` and `reviewed_at`; `throughput_observations` gains `travel_mode`; `users` gains `ck_users_guest_role` |
| Vocabularies, nullability, defaults, `CHECK`s and indexes of the original 17 tables | Fixed in section 4. Also: `weather_records.observed_at` renamed `valid_at` (a proposed name, section 5.2) and `interval_seconds` added; `holiday_records` gains `is_void` and `notes`; `api_collection_logs` gains `period_start`, `period_end` and the status `running`; `traffic_images` gains the status `expired`; `camera_regions` uses a partial unique index |
| Names and coordinates of the four checkpoints | Verified against official pages and OpenStreetMap (section 9) |
| Table count | 19: the brief's 13 plus 6 added |

### 5.2 Still open

None of these blocks the first migration.

| Point | Who answers | Effect on the schema |
|---|---|---|
| Confirm the two newly added tables, `historical_patterns` and `refresh_tokens`, as decision 6 did for the first four | Owner | None if confirmed |
| Confirm the endpoints that are not in the brief's list and that these tables serve: `POST /auth/guest`, `POST /auth/refresh`, `POST /auth/logout`, `GET /observations/review-queue`, `PATCH /observations/{id}/review`, `POST` and `GET /observations/throughput`, `DELETE /observations/throughput/{id}`. `GET` and `PUT /users/notification-settings` are also not in the brief's endpoint list, though the brief lists the table and notification preferences in onboarding | Owner | None if confirmed |
| The proposed vocabularies in section 2 (for example `commuter_type`, `usual_travel_period`) | Owner; they stand unless changed | A changed list is a changed `CHECK` before the migration |
| The two renames: `traffic_records.median_spacing` (was `mean_spacing`) and `weather_records.valid_at` (was `observed_at`). The brief fixes no column names, so both are proposed names | Owner; they stand unless changed before the first migration | A changed name is an edit to this file before the migration |
| Honesty rule 1 in the database. Today the database only forbids `HIGH` on a row that says `paired_estimate`; that a Malaysian-side row says `paired_estimate` at all is a rule for the writer, with a test (section 4.2). Options: (a) keep it so; (b) add `CHECK ((method = 'paired_estimate') = (location_id IN (3, 4)))` to `prediction_results`, and the same on `recommended_location_id` in `travel_plans`, relying on the seeded ids; (c) copy `has_camera_coverage` into both tables as a `NOT NULL` boolean, tie it to `locations` with a two-column foreign key, and add `CHECK ((method = 'paired_estimate') = (NOT <copied column>))` | Owner | (a) none. (b) two `CHECK`s that must change by migration if coverage ever changes. (c) two columns, one extra unique constraint on `locations`, two foreign keys with two columns each |
| The synthetic marker of a prediction. Today `prediction_results.data_source` is stamped by the worker and checked by a test. Options: (a) keep it so; (b) add `UNIQUE (id, training_data_source)` to `model_versions` and make the foreign key (`model_version_id`, `data_source`) -> `model_versions` (`id`, `training_data_source`), so that a row can never be marked `real` when its model version is `synthetic` | Owner | (a) none. (b) one extra unique constraint and one foreign key with two columns; no new column |
| A planner answer for `JB_CIQ` or `SECOND_LINK` more than 120 minutes ahead never carries a waiting time, even when local reports exist (`ck_travel_plans_paired_pattern_no_wait`; no `historical_patterns` rows for these checkpoints). Local observations are used only by the Stage 1 `paired_estimate` model, for forecasts up to 120 minutes. The brief (part 1.3) asks for Malaysian-side estimates from Singapore-side information, historical patterns and user reports, so this narrows it | Owner | None if confirmed. If refused: `historical_patterns` needs nullable class columns or a second table for local medians, and the `CHECK` is dropped |
| "Forgot password" (brief, part 9.1, "if supported"): not supported. There is no reset-token table and no email sender | Owner | None if confirmed. If wanted: one more table of hashed single-use tokens, an email sender, and a call to the revoke-all-tokens function |
| Account deletion: no endpoint deletes a `users` row. One account is removed by the hand-run statement in section 11 | Owner | None if confirmed. If `DELETE /users/profile` is wanted it is one more endpoint for the list above; no schema change |
| Unreachable guest accounts (every refresh token expired or revoked) are kept for ever, with their preferences and plans. The session-renewal decision says the row stays | Owner | None if confirmed. If a purge is wanted: a start-up statement that deletes guests with no `refresh_tokens` row and `coalesce(last_login_at, created_at)` older than the refresh-token lifetime; their `wait_observations` stay with `user_id` `NULL` |
| Whether the home dashboard's "AI recommendation" (brief, part 9.3) calls `POST /planner/recommend`. If it does, every refresh of the dashboard would store a `travel_plans` row | Owner, settled in Phase 8 | None. The endpoint would need a way to answer without storing (for example a request field), or the dashboard reads forecasts instead. **Settled in Phase 8 (21 November 2026, a starting choice for the owner to confirm):** the dashboard reads `GET /predictions/current` and `GET /traffic/current` and does not call the planner; the endpoint has no "do not store" field, so every request that produced a recommendation is stored (`docs/phase8_planner_guide.md`, section 9). No schema change |
| The exception to decision 17: an image not yet analysed is kept past the 72-hour retention window (section 8) | Owner | None. If refused, such frames become `expired` after 72 hours |
| Whether anyone other than the student will record field timings or counts | Owner | None. Each person needs their own `field_surveyor` account |
| Whether field timing, roadside counting and collecting user reports are permitted, and whether ethics approval is needed (decision 9) | Supervisor | None. Until answered, `wait_observations` and `throughput_observations` stay empty |
| Camera `4713` coordinates were not seen in the verifier's API response (section 9) | Checked when Phase 2 runs | A changed value before the seed is first loaded is an edit to `seed.sql` |
| Which PostgreSQL major version the managed database runs | Checked in Phase 12 | Everything used here is believed to exist from PostgreSQL 14; not verified |

## 6. Integrity summary

All 26 foreign keys. Cardinality is written parent : child.

| Child column | Parent | Cardinality | On delete |
|---|---|---|---|
| `user_preferences.user_id` | `users.id` | 1 : 0..1 | CASCADE |
| `user_preferences.preferred_location_id` (nullable) | `locations.id` | 0..1 : N | RESTRICT |
| `notification_settings.user_id` | `users.id` | 1 : 0..1 | CASCADE |
| `refresh_tokens.user_id` | `users.id` | 1 : N | CASCADE |
| `travel_plans.user_id` | `users.id` | 1 : N | CASCADE |
| `travel_plans.preferred_location_id` (nullable) | `locations.id` | 0..1 : N | RESTRICT |
| `travel_plans.recommended_location_id` | `locations.id` | 1 : N | RESTRICT |
| `travel_plans.model_version_id` | `model_versions.id` | 1 : N | RESTRICT |
| `locations.paired_location_id` (nullable, unique) | `locations.id` | 0..1 : 0..1 | RESTRICT |
| `cameras.location_id` | `locations.id` | 1 : N | RESTRICT |
| `camera_regions.camera_id` | `cameras.id` | 1 : N | RESTRICT |
| `camera_regions.location_id` | `locations.id` | 1 : N | RESTRICT |
| `historical_patterns.model_version_id` | `model_versions.id` | 1 : N | RESTRICT |
| `historical_patterns.location_id` | `locations.id` | 1 : N | RESTRICT |
| `traffic_images.camera_id` | `cameras.id` | 1 : N | RESTRICT |
| `traffic_images.collection_log_id` (nullable) | `api_collection_logs.id` | 0..1 : N | SET NULL |
| `traffic_records.image_id` (null for synthetic rows) | `traffic_images.id` | 0..1 : N (one per region per detector version) | CASCADE |
| `traffic_records.camera_region_id` | `camera_regions.id` | 1 : N | RESTRICT |
| `traffic_records.location_id` | `locations.id` | 1 : N | RESTRICT |
| `traffic_records.detector_model_version_id` (null for synthetic rows) | `model_versions.id` | 0..1 : N | RESTRICT |
| `wait_observations.location_id` | `locations.id` | 1 : N | RESTRICT |
| `wait_observations.user_id` (nullable) | `users.id` | 0..1 : N | SET NULL |
| `throughput_observations.location_id` | `locations.id` | 1 : N | RESTRICT |
| `prediction_results.location_id` | `locations.id` | 1 : N | RESTRICT |
| `prediction_results.model_version_id` | `model_versions.id` | 1 : N | RESTRICT |
| `prediction_results.input_traffic_record_id` (nullable) | `traffic_records.id` | 0..1 : N | SET NULL |

Consequences worth knowing:

- Deleting a user removes that user's preferences, notification settings,
  refresh tokens and travel plans, and leaves the user's waiting-time
  observations in place with `user_id` set to `NULL`.
- Deleting a `traffic_images` row removes its `traffic_records`, and each
  `prediction_results` row that pointed at one of them keeps its content and
  gets `input_traffic_record_id = NULL`. The retention job deletes image
  *files*, not rows, so this does not happen in normal operation.
- A `model_versions` row that any traffic record, prediction, plan or pattern
  references cannot be deleted. A botched, never-referenced
  `historical_average` version is removed by hand: first its
  `historical_patterns` rows, then the `model_versions` row. The ids inside
  `travel_plans.alternatives` are not foreign keys, so the query in section
  4.1 is run first to confirm that no stored alternative names the version.
- No endpoint deletes a user. When one is deleted by hand (section 11), the
  rules above do the work in the database; section 10.1 says how the ORM must
  be set up so that it does not interfere.
- `weather_records`, `holiday_records`, `school_holiday_periods` and
  `api_collection_logs` have no parent.

## 7. How the tables become a training dataset

The dataset builder (Phase 6) produces one row per checkpoint, direction and
5-minute bucket. It reads the database the process is connected to. In the
real database it reads real rows only; the steps below describe that case.

1. Start from `traffic_records` with `data_source = 'real'`, for regions with
   `is_confirmed = true`, from detector versions that share **one detection
   configuration**: their `hyperparameters->'detection'` values are equal.
   Several `detector_model_version_id` values are therefore allowed when the
   versions differ only in `scoring`, which happens each time new score
   references are adopted (section 4.3). Restricting the dataset to one id
   would silently drop most of the history. Which configuration is used is
   stated when the builder is run and printed in the dataset summary. If one
   image and region has rows
   from more than one such version, one row is kept (the one with the latest
   `created_at`); their counts are equal by construction. The builder does
   **not** use the stored `congestion_score`: it recomputes the score from the
   counts, `vehicle_density` and `median_spacing` with the final references of
   the model being trained (`docs/ml_plan.md`, section 3). Rows are then
   aggregated per `(location_id, direction, 5-minute bucket)`. The spacing
   feature is `median_spacing`.
2. Attach weather with an as-of join (a join that takes the most recent row at
   or before a given time, never a later one): the latest `weather_records`
   row for the checkpoint's area whose `valid_at` is at or before the bucket
   time, within a maximum age; otherwise the weather features are `NULL` and a
   `weather_missing` flag is set. The area is found from the checkpoint's
   country: `SG` gives area `SG`, `MY` gives area `JB` (one constant in
   `app.ml`). Rainfall is divided by `interval_seconds` before use, because a
   live row covers 15 minutes and an archive row one hour.
3. Attach `is_public_holiday_sg`, `is_public_holiday_my` (and the
   Johor-specific variant, using `is_nationwide` and `subdivision_codes`) from
   `holiday_records` by local date, filtering `NOT is_void`. A missing
   calendar is not "no holiday": a country's flag is `NULL`, and a
   `holiday_missing` mask feature is set, when `holiday_records` has no row
   for that country in the date's calendar year (the same test as the
   unclassifiable date of section 4.3).
4. Attach `is_school_holiday_sg`, `is_school_holiday_my` from
   `school_holiday_periods` by local date range. A country's flag is `NULL`,
   with a `school_holiday_missing` mask, when the table has no row for that
   country whose `start_date` or `end_date` lies in the date's calendar year
   (`docs/external_api_plan.md`, section 5). Neither flag is ever `false`
   merely because the calendar was not loaded.
5. Derive hour, day of week and weekend flag in `Asia/Singapore` local time.
6. Attach the waiting-time label from `wait_observations` rows with
   `quality_status = 'accepted' AND source IN ('field_timing','user_report')`.
   An observation belongs to the 5-minute bucket that contains its
   `observed_at` (the time the vehicle joined the queue), per travel mode, and
   several in one bucket give their median (`docs/ml_plan.md`, section 8).
   Rows with no label keep a `NULL` label; they can train the
   congestion-classification target but are excluded from waiting-time
   regression. The congestion score is never used as a label.
7. Missing collection intervals stay missing. Gaps are recorded with a mask
   feature; a sequence with too many gaps is dropped, not filled in.

The dataset summary prints, per checkpoint, direction and mode: accepted
labels by source; automatic (`reviewed_at IS NULL`) against reviewed; pending,
flagged and rejected counts; the number of distinct reporting accounts and the
largest share of accepted user reports from one account; and
`max(created_at)` and `max(reviewed_at)`.

In the demonstration database the same steps run on synthetic rows: step 1
filters `data_source = 'synthetic'` and `detector_model_version_id IS NULL`
(there is no detector version to compare), and step 6 uses
`quality_status = 'accepted' AND source = 'synthetic'`. Its files go under
`ml/data/synthetic/`, and nothing from it is reported as a result.

**How a stored prediction is scored later** (Phase 11; a proposed definition).
A `prediction_results` row is matched to what was observed by `location_id`,
`direction` and `target_time`, which is the start of a 5-minute bucket. The
link is by key and time, not by a stored reference, as for weather and
holidays. `ix_prediction_results_location_id_direction_target_time` serves the
prediction side of the join.

- Class: `congestion_level` is compared with the observed level of that
  bucket, derived as in section 4.4 but with the references and thresholds of
  the row's own `model_version_id`, so a forecast is judged by the thresholds
  it was made with. A Malaysian-side row has no camera-derived level to be
  compared with.
- Waiting time: `predicted_wait_minutes` is compared with the median
  `wait_minutes` of the `wait_observations` rows for the same checkpoint and
  direction with `quality_status = 'accepted'`,
  `source IN ('field_timing','user_report')` and `travel_mode = 'car'` whose
  `observed_at` falls in that bucket. A bucket with no such row gives no
  score.
- Rows with `method = 'littles_law'` are scored separately from forecast
  rows. Rows with `data_source = 'synthetic'` are never scored for a reported
  result.

## 8. Storage and retention

Record volume is small: six cameras publishing a new frame about every five
minutes produce about 1,700 image rows per day (about 630,000 per year) and a
few feature rows per image, which PostgreSQL handles comfortably with the
indexes above and without partitioning or a time-series extension.
`historical_patterns` holds at most 384 rows per model version.
`refresh_tokens` grows by one row per login and per renewal; expired rows are
deleted when the API starts.

The images themselves dominate storage: a sample of live 1920x1080 frames
averaged roughly 190 KB, which is about 0.3 GB per day at full resolution (an
estimate, confirmed against sizes measured in Phase 4).

Retention (`docs/architecture.md`, decision 17; `docs/deployment_guide.md`,
section 4.2):

- Features (`traffic_records`) are kept permanently.
- A deleted image file is marked by `storage_path = NULL`. The
  `traffic_images` row and its `status` stay.
- The retention job deletes the files of `processed`, `duplicate` and
  `invalid` rows older than `IMAGE_RETENTION_HOURS` (72 in `.env.example`).
- **Exception, flagged for the owner's confirmation:** a `pending` file, one
  the detector has not analysed yet, is kept until it has been, even past the
  72-hour window. This matters between Phase 4 and Phase 5, when images are
  collected before the detector exists. If the owner does not confirm it, such
  files are deleted after 72 hours, their rows become `expired`, and the
  frames must be fetched again from the archive later.
- If a `pending` file is removed or lost, the row becomes `expired`.
- Frames for labelling are copied to the Git-ignored label pool
  (`ml/data/raw/label_pool/`) before retention, and built sets live in
  `ml/data/processed/detector_eval/`; only manifests (hashes, no images) go to
  `ml/computer_vision/manifests/`. There is no database flag (Phase 5
  contract F-7: frames may show number plates, so they stay out of Git).
- A deleted image cannot be analysed again by a newer detector.

The demonstration database is disposable and is never backed up.

## 9. Seed data

`database/seed.sql` inserts the 4 locations and the 6 cameras, and nothing
else. No rows are seeded into `model_versions`, `camera_regions` or any other
table. The values below were checked by a researcher and an independent
verifier on 12 November 2026.

### 9.1 `locations`

| id | code | name | country_code | crossing | latitude | longitude | has_camera_coverage | paired_location_id |
|---|---|---|---|---|---|---|---|---|
| 1 | `WOODLANDS` | Woodlands Checkpoint | `SG` | `CAUSEWAY` | 1.4460 | 103.7686 | true | 3 |
| 2 | `TUAS` | Tuas Checkpoint | `SG` | `SECOND_LINK` | 1.3484 | 103.6358 | true | 4 |
| 3 | `JB_CIQ` | Bangunan Sultan Iskandar (Johor Bahru CIQ) | `MY` | `CAUSEWAY` | 1.4650 | 103.7667 | false | 1 |
| 4 | `SECOND_LINK` | Kompleks Sultan Abu Bakar (Second Link CIQ) | `MY` | `SECOND_LINK` | 1.3776 | 103.5989 | false | 2 |

In the two Malaysian names the part in brackets is a project label that
matches the brief's wording; it is not part of the official name. The official
Malaysian pages use "ICQS", not "CIQ". No street address is seeded.

Sources:

| Value | Source |
|---|---|
| Names of `WOODLANDS` and `TUAS` | Immigration and Checkpoints Authority, "Our Checkpoints": `https://www.ica.gov.sg/about-us/our-checkpoints` |
| Names of `JB_CIQ` and `SECOND_LINK` | Jabatan Imigresen Malaysia, Johor: `https://johor.imi.gov.my/johor/Kawalan.html`; second source `https://www.imi.gov.my/?p=150194` |
| `WOODLANDS` coordinates | OpenStreetMap way 450538612 through Nominatim (1.4459639, 103.7685701). Cross-check: the Singapore government OneMap geocoder, about 40 m away |
| `TUAS` coordinates | OpenStreetMap way 842171838 through Nominatim (1.3483739, 103.6357654). Cross-check: two OneMap entries about 120 m and 130 m either side |
| `JB_CIQ` coordinates | OpenStreetMap way 536596463 through Nominatim (1.4649976, 103.7667250). Cross-check: English Wikipedia, about 85 m away |
| `SECOND_LINK` coordinates | OpenStreetMap relation 3577321 through Nominatim (1.3775653, 103.5988656). Cross-check: Wikidata Q17056507, about 35 m away |
| `country_code`, `crossing`, `has_camera_coverage`, pairing | Project design (`docs/architecture.md`, sections 2 and 6) |

Each coordinate is the centre point of the checkpoint building's outline,
rounded to 4 decimal places (about 11 m). This is map-pin accuracy, not survey
accuracy. No official page publishing coordinates for either Malaysian complex
was found, so those two rest on volunteer-edited sources. OpenStreetMap data
is (c) OpenStreetMap contributors under the ODbL licence; the attribution goes
into `docs/research_notes.md` and the app's map credits.

### 9.2 `cameras`

| id | source_camera_id | location_id | description | latitude | longitude | is_active |
|---|---|---|---|---|---|---|
| 1 | `2701` | 1 | Woodlands Causeway (Towards Johor) | 1.447023728 | 103.7716543 | true |
| 2 | `2702` | 1 | Woodlands Checkpoint | 1.445554109 | 103.7683397 | true |
| 3 | `2704` | 1 | BKE (Woodlands Checkpoint) - Woodlands F/O | 1.429588536 | 103.769311 | true |
| 4 | `4703` | 2 | Tuas Second Link | 1.348697862 | 103.6350413 | true |
| 5 | `4712` | 2 | AYE(Tuas) - Tuas Ave 8 Exit | 1.341244001 | 103.6439134 | true |
| 6 | `4713` | 2 | Tuas Checkpoint | 1.347645829 | 103.6366955 | true |

Sources:

| Value | Source |
|---|---|
| Descriptions | Annex G (page 82) of the LTA DataMall API User Guide, Version 6.11 (30 October 2026), read directly by the verifier. The trailing space in the PDF text for `4712` is trimmed |
| Coordinates of `2701`, `2702`, `2704`, `4703`, `4712` | One keyless call to `https://api.data.gov.sg/v1/transport/traffic-images` on 12 November 2026 at 01:51 Singapore time, read as raw JSON. Stored unrounded, as the provider returns them |
| Coordinates of `4713` | `docs/research_notes.md` (section 1.3) and the first researcher's call. Camera `4713` was absent from the verifier's response, so its values were **not** seen by the verifier. Paste them from a raw response that contains the camera when Phase 2 runs |
| `location_id` | Camera ids `27xx` stand at Woodlands and `47xx` at Tuas (`docs/architecture.md`, section 2) |

A camera's description is LTA's label, not a statement of traffic direction;
no official text gives a direction for `4703`, `4712` or `4713`. Direction is
defined by `camera_regions` after inspection. All six cameras are seeded
active: a camera missing from one response is a point-in-time fact, and the
collector must tolerate it.

### 9.3 Statements

`paired_location_id` is written by a **second statement**. The column refers
to another row of the same table (a self-reference), so the four rows are
inserted first without it, and the pairs are set once all four exist. The seed
then does not depend on the order of the rows or on when PostgreSQL checks the
foreign key, and it also works where rows are inserted one at a time (for
example in test fixtures).

The statements below are a design. They have not been run.

```sql
INSERT INTO locations
    (id, code, name, country_code, crossing, latitude, longitude, has_camera_coverage)
VALUES
    (1, 'WOODLANDS',   'Woodlands Checkpoint',                        'SG', 'CAUSEWAY',    1.4460, 103.7686, true),
    (2, 'TUAS',        'Tuas Checkpoint',                             'SG', 'SECOND_LINK', 1.3484, 103.6358, true),
    (3, 'JB_CIQ',      'Bangunan Sultan Iskandar (Johor Bahru CIQ)',  'MY', 'CAUSEWAY',    1.4650, 103.7667, false),
    (4, 'SECOND_LINK', 'Kompleks Sultan Abu Bakar (Second Link CIQ)', 'MY', 'SECOND_LINK', 1.3776, 103.5989, false)
ON CONFLICT (id) DO NOTHING;

UPDATE locations AS l
   SET paired_location_id = p.paired_id
  FROM (VALUES (1, 3), (2, 4), (3, 1), (4, 2)) AS p (id, paired_id)
 WHERE l.id = p.id
   AND l.paired_location_id IS NULL;

INSERT INTO cameras
    (id, source_camera_id, location_id, description, latitude, longitude)
VALUES
    (1, '2701', 1, 'Woodlands Causeway (Towards Johor)',         1.447023728, 103.7716543),
    (2, '2702', 1, 'Woodlands Checkpoint',                       1.445554109, 103.7683397),
    (3, '2704', 1, 'BKE (Woodlands Checkpoint) - Woodlands F/O', 1.429588536, 103.769311),
    (4, '4703', 2, 'Tuas Second Link',                           1.348697862, 103.6350413),
    (5, '4712', 2, 'AYE(Tuas) - Tuas Ave 8 Exit',                1.341244001, 103.6439134),
    (6, '4713', 2, 'Tuas Checkpoint',                            1.347645829, 103.6366955)
ON CONFLICT (id) DO NOTHING;
```

Running the file a second time changes nothing: the inserts skip existing
ids, and the update touches only rows whose pairing is still `NULL`. Because
of that, a corrected seed value does not reach a database that is already
seeded; such a correction is a migration.

## 10. Implementation mapping

### 10.1 Tables, classes and modules

All modules are under `backend/app/models/`. A class name is the singular
CamelCase form of the table name.

| Table | SQLAlchemy class | Module |
|---|---|---|
| `users` | `User` | `identity.py` |
| `user_preferences` | `UserPreference` | `identity.py` |
| `notification_settings` | `NotificationSetting` | `identity.py` |
| `refresh_tokens` | `RefreshToken` | `identity.py` |
| `travel_plans` | `TravelPlan` | `identity.py` |
| `locations` | `Location` | `reference.py` |
| `cameras` | `Camera` | `reference.py` |
| `camera_regions` | `CameraRegion` | `reference.py` |
| `holiday_records` | `HolidayRecord` | `reference.py` |
| `school_holiday_periods` | `SchoolHolidayPeriod` | `reference.py` |
| `model_versions` | `ModelVersion` | `registry.py` |
| `historical_patterns` | `HistoricalPattern` | `registry.py` |
| `api_collection_logs` | `ApiCollectionLog` | `collected.py` |
| `traffic_images` | `TrafficImage` | `collected.py` |
| `traffic_records` | `TrafficRecord` | `collected.py` |
| `weather_records` | `WeatherRecord` | `collected.py` |
| `wait_observations` | `WaitObservation` | `ground_truth.py` |
| `throughput_observations` | `ThroughputObservation` | `ground_truth.py` |
| `prediction_results` | `PredictionResult` | `outputs.py` |

Foreign keys cross module boundaries (for example `TravelPlan` in
`identity.py` refers to `locations` and `model_versions`). They are written
with the table name as a string, so no module has to import another, and
every one carries its delete rule from section 6, for example
`ForeignKey("locations.id", ondelete="RESTRICT")` or
`ForeignKey("users.id", ondelete="CASCADE")`. `backend/app/models/__init__.py`
imports all six modules, so that the shared `MetaData` knows every table
before Alembic or a test uses it.

The delete rules are rules of the database, and the ORM must be told to leave
them to it. A `relationship()` is the ORM's object link between two classes.
With its default settings, `session.delete(user)` does not rely on the
database: the ORM first sends `UPDATE ... SET user_id = NULL` for the user's
child rows. That breaks `NOT NULL` on `travel_plans.user_id` and
`refresh_tokens.user_id`, and for `user_preferences` and
`notification_settings`, where `user_id` is the primary key, SQLAlchemy raises
an error. Two rules follow:

- A `relationship()` from a parent to children whose foreign key is
  `CASCADE` or `SET NULL` is declared with `passive_deletes=True` (and, for
  `CASCADE` children, `cascade="all, delete-orphan"`), so the database rule
  does the work. The models need no such relationship for the schema to be
  correct; leaving it out is also allowed.
- A user is deleted with a Core statement,
  `session.execute(delete(User).where(User.id == user_id))`, which sends one
  `DELETE` and lets PostgreSQL cascade.

The two `SMALLINT` keys are declared with `autoincrement=False` and every
`JSONB` column with `none_as_null=True` (section 1.2).

### 10.2 Table creation order for the migration

Parents before children. The first migration creates the tables in this
order, and its downgrade drops them in the reverse order.

| Step | Table | Needs |
|---|---|---|
| 1 | `users` | - |
| 2 | `locations` | - (its self-reference is added in step 2a) |
| 2a | foreign key `fk_locations_paired_location_id_locations` | `locations` |
| 3 | `model_versions` | - |
| 4 | `api_collection_logs` | - |
| 5 | `holiday_records` | - |
| 6 | `school_holiday_periods` | - |
| 7 | `weather_records` | - |
| 8 | `user_preferences` | `users`, `locations` |
| 9 | `notification_settings` | `users` |
| 10 | `refresh_tokens` | `users` |
| 11 | `cameras` | `locations` |
| 12 | `camera_regions` | `cameras`, `locations` |
| 13 | `historical_patterns` | `model_versions`, `locations` |
| 14 | `travel_plans` | `users`, `locations`, `model_versions` |
| 15 | `traffic_images` | `cameras`, `api_collection_logs` |
| 16 | `traffic_records` | `traffic_images`, `camera_regions`, `locations`, `model_versions` |
| 17 | `wait_observations` | `locations`, `users` |
| 18 | `throughput_observations` | `locations` |
| 19 | `prediction_results` | `locations`, `model_versions`, `traffic_records` |

Foreign keys created after their table:

- `fk_locations_paired_location_id_locations` is the only one. It is a
  self-reference (`locations.paired_location_id` -> `locations.id`). The
  migration creates `locations` without it and adds it with
  `op.create_foreign_key` straight afterwards (step 2a); the downgrade drops
  it before dropping the table. PostgreSQL would also accept it inside the
  `CREATE TABLE`; the separate step is specified so that the hand-written
  migration is unambiguous.
- There is **no circular foreign key** between different tables: followed from
  child to parent, the references never lead back to the starting table.

Each partial or expression index (`uq_users_email_lower`,
`uq_camera_regions_active_name`, `uq_model_versions_active_per_type`,
`uq_model_versions_one_serving`, `uq_traffic_records_synthetic_region_time`,
`uq_wait_observations_user_slot`, `ix_traffic_images_pending`,
`ix_traffic_images_has_file`) is created with `op.create_index` straight after
its table. Autogenerate cannot be run on this PC yet, and it does not detect
later changes to `CHECK` constraints in any case, so the first migration and
every later vocabulary change are written and read by hand.

## 11. Operations

Creation, migration, seeding, backup (`pg_dump`) and restore (`pg_restore`)
commands are documented in the README and are first exercised in Phase 2; they
have not been run yet. The database runs in Docker with a named volume
(`causeway_pgdata`) in development and on a managed PostgreSQL service in
production; an in-memory or container-local database is never used.

- `database/init.sql` creates the test database on the server's first start
  and nothing else.
- The demonstration database is created only by the reset script of Phase 6,
  which has the name `causeway_traffic_demo` written into it and takes no
  database-name argument. It is never created on the hosted server and never
  backed up.
- `backend/alembic/env.py` takes the database URL from the settings module and
  calls the connection guard, so the migrations cannot run against a database
  that does not match the mode (section 12.3).
- Roles are granted by a documented SQL statement the student runs,
  `UPDATE users SET role = '...', updated_at = now() WHERE lower(email) = lower('...')`,
  repeated after any database rebuild. No endpoint grants a role. The
  statement sets `updated_at` itself because the ORM's `onupdate` does not
  apply to hand-written SQL.
- To end every session: `UPDATE refresh_tokens SET revoked_at = now() WHERE revoked_at IS NULL`.
  Changing `JWT_SECRET_KEY` does not do this (section 4.1, `refresh_tokens`).
- No endpoint deletes an account (section 5.2). If one account has to be
  removed, the student runs `DELETE FROM users WHERE id = '...'`. The
  database then removes that user's preferences, notification settings,
  refresh tokens and travel plans, and keeps the user's waiting-time
  observations with `user_id` set to `NULL` (section 6).

## 12. Merge notes

This section records how the seven inputs were merged. The order of
precedence was: the table count is 19; the serving-forecaster decision decides
the `model_versions` flags, types and activation, and the synthetic-rows
decision decides `training_data_source`; the ground-truth decision decides
`wait_observations` and `throughput_observations`; the synthetic-rows decision
decides the nullable keys of `traffic_records`; the planner-pattern decision
decides `travel_plans`; the schema-gaps decision decides everything else.
Where two decisions still differed, the stricter rule that can still be
implemented was chosen.

### 12.1 Conflicts and how each was resolved

| # | Conflict | Resolution |
|---|---|---|
| 1 | Table count: 17, "18", "17 + 1 + whatever decision 18 adds" | 19: the brief's 13, the 4 of decision 6, plus `historical_patterns` and `refresh_tokens` |
| 2 | `training_data_source` allowed `mixed` in the serving-forecaster and schema-gaps texts, and the planner-pattern text speaks of "synthetic or mixed" versions | `real` and `synthetic` only. Wherever a rule said "synthetic or mixed", read "synthetic" |
| 3 | `VARCHAR` lengths for one vocabulary differed between decisions: `direction` 8 or 10; `data_source` 10 or 16; `role` 16 or 20 | One length per vocabulary in every table: `direction` `VARCHAR(10)`, `data_source` and `training_data_source` `VARCHAR(10)`, `role` `VARCHAR(20)`. The ground-truth decision itself asked for its lengths to be aligned with the other tables. The `CHECK` lists, not the lengths, are what restrict the values |
| 4 | `model_versions`: `model_type` 24 or 32; `version` 40 or 64; `artifact_path` nullable 300 or `NOT NULL` 255; `framework` free text and nullable, or a closed list and `NOT NULL`; `metrics` nullable or `NOT NULL DEFAULT '{}'` | The serving-forecaster definitions. A rule with no trained file still has a plain data file and uses `framework = 'none'` |
| 5 | Name of the "one active version per type" index: `uq_model_versions_one_active` or `uq_model_versions_active_per_type` | `uq_model_versions_active_per_type` (serving-forecaster) |
| 6 | Activation order: "two statements, deactivate first" (schema-gaps, planner-pattern) or the serving-forecaster's three statements | One script that contains both, in the order shown in section 4.3: clear `is_serving` first, then swap the `historical_average` version, then swap and mark the serving row |
| 7 | `wait_observations`: schema-gaps had narrower columns, `quality_notes VARCHAR(500)`, no `cleared_at` or `reviewed_at`, and an extra index `ix_wait_observations_user_created` | The ground-truth definitions. The extra index is dropped: that decision states "no index on `user_id` alone" |
| 8 | Synthetic waits: `ck_wait_observations_synthetic_no_user` (`user_id` is null) from synthetic-rows, or `ck_wait_observations_synthetic_unattributed` (`user_id` and `reviewed_at` are null) from ground-truth | One constraint, the ground-truth one. It is the stricter and it implies the other |
| 9 | `throughput_observations`: unique key with or without `travel_mode`; `lanes_open >= 0` or `>= 1`; `period_seconds` with or without an upper bound | The ground-truth definitions: key includes `travel_mode`, `lanes_open >= 1` when not null, `period_seconds <= 3600` |
| 10 | `traffic_records.image_id` and `detector_model_version_id`: `NOT NULL` (schema-gaps) or nullable and tied to `data_source` (synthetic-rows) | Nullable, with `ck_traffic_records_provenance`. Real rows are as strict as before |
| 11 | `travel_plans`: schema-gaps added `method`; planner-pattern added `estimate_basis` | Both are kept, because they store different facts (section 4.1) and because `ck_travel_plans_paired_not_high` needs `method`. `method` uses the same five-value list as `prediction_results.method`; the planner never recommends a `littles_law` row, which is a service rule |
| 12 | With both columns kept, nothing stopped a row saying "read from the pattern table" and "produced by the LSTM" at once | `ck_travel_plans_pattern_method` was added during the merge. It is not in any decision; it is a consequence of keeping both columns |
| 13 | The planner-pattern rule "a paired pattern answer has no waiting time" was a service rule, while the project's principle is that honesty rules are enforced in data | `ck_travel_plans_paired_pattern_no_wait` was added during the merge, which the `method` column makes possible. It is not in any decision. Either merge-added constraint can be removed if the owner prefers the decisions exactly as written |
| 14 | `travel_plans.alternatives`: `DEFAULT '[]'` and "any array" (schema-gaps), or "every option compared, recommended first" (planner-pattern), which is never empty | No default; the `CHECK` requires an array with at least one element. Each element also carries `method`, so the first element repeats the whole recommended option |
| 15 | `camera_regions`: schema-gaps replaced `UNIQUE (camera_id, name)` by a partial unique index, but the synthetic-rows loader was written with `ON CONFLICT (camera_id, name) DO NOTHING` | The partial index stands. The loader must write `ON CONFLICT (camera_id, name) WHERE is_active DO NOTHING` |
| 16 | Seed: schema-gaps proposed one multi-row `INSERT` including `paired_location_id` | Two statements: the rows first, the pairing second (section 9.3), as required for this specification. Both forms are believed to be accepted by PostgreSQL; the two-step form does not depend on when the foreign key is checked |
| 17 | Constraint names: several decisions named constraints, in different styles, and left others unnamed | Names given by a decision are kept; the rest follow section 1.1. `uq_throughput_loc_dir_time` (schema-gaps) is replaced by `uq_throughput_observations_slot` (ground-truth) |
| 18 | `confidence_level = 'UNAVAILABLE'` was "only when there is no usable forecast at all", but synthetic rows carry outputs and must be `UNAVAILABLE` | Both meanings are stated in section 4.6 and `ck_prediction_results_synthetic_unavailable` enforces the second |
| 19 | `travel_plans` indexes: planner-pattern says "no new index"; schema-gaps adds `ix_travel_plans_user_created` for `GET /planner/history` | The index is kept. The planner-pattern decision adds none of its own and does not forbid this one |
| 20 | The planner-pattern day-type rule reads `holiday_records` but was written without knowing that schema-gaps adds `is_void` | The day-type function counts only rows with `is_void = false`, like every other holiday feature (section 4.3) |
| 21 | Registering the same (`model_type`, `version`) again: a silent no-op (`ON CONFLICT ... DO NOTHING`, serving-forecaster) or a failure that rolls back (planner-pattern). Precedence rule 2 does not cover registration | The insert is the serving-forecaster's, with `RETURNING id`. When no `id` comes back the script writes nothing else, in particular no `historical_patterns` rows, says so and stops (section 4.3). Both decisions' aim, that a registered version and its pattern rows are never touched, is kept; `uq_historical_patterns_cell` would stop duplicate pattern rows in any case |
| 22 | `historical_patterns.median_wait_minutes`: planner-pattern says "non-synthetic" waits; synthetic-rows evaluates the label policy on synthetic labels in demonstration mode | Decided by the data source of the build. Real database: `source IN ('field_timing','user_report')`, unchanged. Demonstration database: `source = 'synthetic'`, and the version is `synthetic`, so its answers are `UNAVAILABLE` |
| 23 | "One detector version per dataset": synthetic-rows reads it as "one non-null `detector_model_version_id`"; schema-gaps says it means one `detection` configuration, because new score references are a new detector version | One `detection` configuration (section 7, step 1). The stricter reading would discard most of the collected history each time references change, which nobody intended; the synthetic-rows text was only solving the `NULL` case, and that part is kept for the demonstration database |
| 24 | References to a model version inside JSON: serving-forecaster says "by (`model_type`, `version`), never by `id`"; planner-pattern and schema-gaps put `model_version_id` in each element of `travel_plans.alternatives` | Both stand, each in its own place (precedence rule 5 gives the shape of `alternatives` to planner-pattern). Artifact files and the JSON of `model_versions` use the two strings, because they move between databases. `alternatives` keeps the `id`, because the row never leaves its database. No foreign key protects an `id` inside JSON, so a check query is run before a version is removed by hand (sections 4.1 and 6) |
| 25 | Where a shown congestion level comes from was left open between schema-gaps ("provisional set in the detector row, final set in the forecaster row") and serving-forecaster ("the documents do not state where they are stored") | The detector row's `scoring` key holds the provisional thresholds; the forecaster row's `thresholds` key holds the final ones; `traffic_records` gets no level column. The read rule after Phase 7 (recompute the score with the forecaster's references) is proposed in section 4.4 and is not in any decision |
| 26 | Constraints added in review, not in any decision: `ck_users_guest_no_credentials`; `ck_model_versions_metrics_object` and `ck_model_versions_hyperparameters_object`; `ck_travel_plans_saving_range`; `ck_prediction_results_upper_not_nan` and the `NaN` test in `ck_prediction_results_lower_non_negative`; `ck_weather_records_temperature_finite` and the `< 'Infinity'` tests on three weather columns and on `traffic_records.inference_ms` | Each only enforces something the column notes already said (a guest has no credentials; the two JSON columns hold objects; a missing value is `NULL`, never `NaN`). `ck_users_guest_or_credentials` is kept exactly as the schema-gaps decision wrote it, and the other direction is a separate constraint, so either can be removed on its own if the owner prefers the decisions as written |

### 12.2 Deliberately not in the schema

| Left out | Reason |
|---|---|
| `wait_observations.reviewed_by` | Nothing reads it; there is one admin account. `reviewed_at` is enough for the label report |
| A session id, device position or free text on `wait_observations` | Not needed, and less personal data is stored |
| `user_id`, `quality_status` or review columns on `throughput_observations` | A count is never a label; a wrong row is deleted and re-entered |
| `refresh_tokens`: a `replaced_by` link, `revoked_reason`, device, IP or user-agent columns, an index on `expires_at`, a families table | `id` gives the order inside a family; reasons go to the log; nothing reads the others |
| A `data_source` column on `traffic_images`, `weather_records`, `holiday_records`, `school_holiday_periods`, `throughput_observations`, `api_collection_logs`, `travel_plans`, `users` | Separation is by database; these tables hold collected or reference data only |
| `data_source` and `created_at` on `historical_patterns` | Both come from the `model_versions` row |
| A `CHECK` pairing `model_type` with `framework` | The file formats of the paired model and the historical-average tables are not specified yet; the mapping lives in the registry code |
| `model_type` values `calibration` and `persistence`; a calibration column; a self-referencing foreign key on `model_versions`; checkpoint or direction scope columns | Calibration is part of a forecaster version; persistence is a reported baseline that cannot be activated; another version is named by its `model_type/version` text (for example `hyperparameters.base_forecaster`), which stays valid in every database, where an `id` would not; the winner is global |
| A congestion-level column on `traffic_records` | The level depends on which thresholds are in force, and those change with the model version; it is derived on read (section 4.4) |
| A database constraint that a Malaysian-side row has `method = 'paired_estimate'`, and one that `prediction_results.data_source` equals the model version's `training_data_source` | Both were settled as writer rules with tests ("a cross-table rule cannot be a `CHECK`"). A two-column foreign key could enforce each; that is a change to the settled design and is listed for the owner in section 5.2 |
| `travel_mode` in `uq_wait_observations_user_slot` | The ground-truth decision owns the key. One account records one vehicle's crossing, so two modes in the same second do not occur in the entry design (section 4.5) |
| A password-reset token table | "Forgot password" is not supported (section 5.2) |
| An automatic purge of unreachable guest accounts; an account-deletion endpoint | The session-renewal decision keeps the guest row; neither is in the brief's endpoint list. Both are listed for the owner in section 5.2 |
| A composite foreign key from `traffic_records` (region, location, direction) to `camera_regions` | Judged heavier than needed; one repository function and its test keep the copies true |
| A source column on `traffic_images` | The source is reachable through `collection_log_id` |
| Indexes on `traffic_images.collection_log_id`, `prediction_results.input_traffic_record_id`, `prediction_results.model_version_id` | Not needed at this size; add the first only if old log rows are ever pruned |
| A validity period on `camera_regions` | Needed only if a camera's view is found to have changed in the archive; not checked yet |
| An evaluation-set flag on `traffic_images` | Evaluation frames are copied to a folder before retention |
| A `CHECK` that a field timing may not have `travel_mode = 'other'` | The ground-truth decision lists it as a service rule |
| A `CHECK` that `push_token` is null | It would have to be dropped if server push were ever adopted |
| A `POSTGRES_DEMO_DB` variable | The demonstration database name is a constant in code, so a wrong value can never point the reset script at real data |

### 12.3 Rules enforced in the service layer, not by the database

The database cannot express a rule that needs the current time, another row,
another table or a setting. Each rule below is implemented in the named phase
and needs a test.

**Phase 2 (repository and migration tests)**

- Every `CHECK`, unique constraint and partial index in section 4 is exercised
  on PostgreSQL 18, including: an insert without `data_source` fails; a
  `NULL` median with a positive `wait_sample_count` is refused; a second
  serving row, a serving detector and a serving inactive row are refused; the
  activation script works for a new version of the same type and of a
  different type; a rejected waiting-time row can be re-entered; deleting a
  user (with the Core `DELETE` of section 10.1) removes the four kinds of
  owned rows and leaves every `wait_observations` `CHECK` satisfied.
- `pg_get_serial_sequence('locations', 'id')` and
  `pg_get_serial_sequence('cameras', 'id')` are both `NULL` (no hidden
  sequence was created).
- JSON: `detections=None` is stored as SQL `NULL`; `metrics=None`, a list or
  a string in `metrics` or `hyperparameters` is refused.
- `NaN` is refused in `prediction_results.wait_lower_minutes` and
  `wait_upper_minutes`, `travel_plans.estimated_wait_saving_minutes`,
  `traffic_records.inference_ms` and the four checked `weather_records`
  measurement columns; `Infinity` is refused in the `REAL` ones.
- A guest row with an email or a password hash is refused; the guest upgrade
  `UPDATE` passes.
- An upsert of `user_preferences` and of `notification_settings` on an
  existing row changes `updated_at`.
- One repository function writes `traffic_records` and copies `location_id`
  and `direction` from the region; `observed_at` equals the image's
  `captured_at`.

**Phase 3 (authentication and settings)**

- Email is stored lower-cased. Guest creation writes `is_guest = true`,
  `email` and `password_hash` `NULL`, `role = 'user'`.
- Guest upgrade updates the same `users` row (`WHERE id = :sub AND is_guest`),
  then revokes all the user's refresh tokens and issues a new family, in one
  transaction.
- Refresh-token lifecycle: every path that changes `refresh_tokens` first
  locks the owning `users` row; a refresh marks the presented row used and
  inserts a successor in the same family; presenting a revoked token, or a
  used token after a later token of its family was used, revokes the whole
  family; the most recently used token is accepted again while a successor
  exists and no later token of the family has been used; a used token whose
  successors no longer exist is refused with no change; using one token
  revokes its unused siblings; every branch that revokes and then refuses
  commits before raising 401. `expires_at` is checked on every refresh: a
  token with `expires_at <= now` is refused with no change. A refresh by a
  user with `is_active = false` revokes the family, commits and returns 401.
- One UTC timestamp is taken per request and used for `created_at`,
  `expires_at`, `used_at`, `revoked_at` and the expiry comparison. The request
  schema refuses a `refresh_token` longer than 128 characters before hashing.
- Logout revokes the family. Any write to `users.password_hash`, and setting
  `is_active = false`, revoke all of the user's tokens in the same
  transaction. Expired rows are deleted at API start-up; a failure there is
  logged and does not stop start-up.
- The raw refresh token and the access token are never stored or logged.
- `get_current_user` loads the `users` row on every request; role and
  `is_guest` are read from that row, never from a token claim.
- `user_preferences` and `notification_settings` rows are created by upsert,
  and the upsert's `set_` lists `updated_at` (section 1, Time).
- If a `relationship()` to a user's child rows is declared it carries
  `passive_deletes=True`; a user is deleted with a Core `DELETE`
  (section 10.1).
- Mode and connection guard: the effective database is the test database when
  `APP_ENV=test`, the demonstration database when `DEMO_MODE=true`, otherwise
  the real one. `DEMO_MODE=true` is refused when `APP_ENV=production`. Outside
  tests, the connected database must be `causeway_traffic_demo` exactly when
  `DEMO_MODE` is true. The guard runs at API start, worker start, in
  `alembic/env.py` and at the start of every ML script. Every insert into
  `traffic_records` and `prediction_results` takes `data_source` from the one
  derived mode value.

**Phase 4 (collection)**

- A log row is inserted as `running` and committed, the data transaction
  follows, and the row is then closed. `started_at` is left to its default
  and the closing statement sets `finished_at = now()` in SQL; the worker
  sends no Python timestamp for either. Leftover `running` rows are closed as
  `failed` at worker start-up. The health endpoint reads only the three
  scheduled jobs and ignores `running` rows.
- A frame with no trusted capture time is rejected and logged. A
  `traffic_images` row is inserted only after the file is saved or skipped as
  a duplicate, with `ON CONFLICT DO NOTHING`. `source_url` is stored without
  its query string. A frame whose MD5 equals the camera's previous frame is
  `duplicate` and is not analysed.
- Retention deletes files of `processed`, `duplicate` and `invalid` rows only,
  and sets `storage_path = NULL`. A lost `pending` file makes the row
  `expired`. The back-fill re-fetches `expired` frames and claims pending
  frames with `FOR UPDATE SKIP LOCKED`.
- A back-fill batch writes `period_start` and `period_end`.
- Weather: the first value stored for an area and time wins. `interval_seconds`
  is taken from the response (3600 for archive rows). A missing or `NaN`
  value is written as `None`.
- Holidays: a missing date is added as a `manual` row with a note; a wrong
  fetched date is marked `is_void = true` with a note and its fetched fields
  are left alone; every feature query filters `NOT is_void`.
- The school-calendar loader compares before writing and replaces the table
  only when the CSV differs, with a Core `DELETE` statement followed by the
  inserts, never `session.delete()` on loaded objects (section 4.2).

**Phase 5 (computer vision)**

- `camera_regions`: only `is_confirmed` and `is_active` are updated; any other
  change is deactivate plus insert. Coordinates are validated to lie in 0 to
  1. Unconfirmed regions are never used for direction-specific features.
- `detections` holds only the boxes assigned to the region; "not kept" is
  Python `None`, stored as SQL `NULL`. `congestion_score` is computed with the
  references in its detector version's `hyperparameters.scoring`; new
  references or new provisional thresholds mean a new `detector` version.
- An observed congestion level is derived on read as in section 4.4: from the
  stored score and the detector row's provisional thresholds while no
  forecaster serves, and from a score recomputed with the serving forecaster's
  references afterwards. A response that carries a level names the model
  version whose thresholds were used, and marks a provisional level as such.

**Phase 6 (ground truth and demonstration data)**

- `source` is derived from the role; `synthetic` is never accepted through the
  API. A field surveyor sends `cleared_at` and no wait; other roles send a
  wait and no `cleared_at`. `travel_mode = 'other'` is refused on a field
  timing.
- Hard validation (nothing stored): times in the future beyond the allowed
  clock skew; a user report older than the age limit; the daily limit per
  account; the slot already taken (409 with the stored row, only when the
  violated constraint is `uq_wait_observations_user_slot`).
  (Update, 25 November 2026: as built in Phase 6 the API answers 200 with the stored row for a taken slot, not 409 (a new row is 201); seen again in the Phase 10 test-mode runs.)
- The automatic rule sets `quality_status` at insert (overlap, median
  consistency, guest held as `pending`, otherwise `accepted`). It never writes
  `rejected`, never edits a measured value and never reads the camera
  congestion level.
- Review transitions are as listed in section 4.5. No review decision is made
  after the Phase 11 label freeze. No endpoint edits a measured value.
- Throughput: the counting period must have ended; a period that overlaps a
  stored count for the same checkpoint, direction and mode is refused; a count
  is "recent" by the end of its period; counts shorter than the minimum period
  are stored but not used.
- The label filter is the whitelist of section 4.5.
- Demonstration mode: `POST /observations` and throughput entry are refused
  (403). The generator loader writes only the four placeholder regions
  (half-frame `polygon`, `lane_axis` down the middle of that half,
  `is_confirmed = true`, `is_active = true`; section 4.2), synthetic
  `traffic_records`, and synthetic `wait_observations` (deleting the old
  synthetic waits first, in the same transaction). Each synthetic wait is
  written with `source = 'synthetic'`, `user_id`, `cleared_at` and
  `reviewed_at` `NULL`, `quality_status = 'accepted'` and
  `quality_notes = 'generated'` (section 4.5). It writes no other table.
- The dataset builder uses rows of one `detection` configuration, which may
  span several detector versions, recomputes the score, and sets a holiday
  flag to `NULL` with a mask when that country's calendar year is not loaded
  (section 7, steps 1, 3 and 4).
- Before any reported evaluation, a provenance check aborts if `DEMO_MODE` is
  true or if any of the four markers shows a synthetic row in the connected
  database. Nothing inside PostgreSQL stops a hand-written synthetic insert
  into the real database; the guard, the single stamping value and this check
  are the controls.

**Phase 7 (models and forecasts)**

- Registration inserts with both flags `false` and never changes a registered
  row except the two flags. It reads the data source from the artifact's
  metadata file and refuses unless it equals the mode of the connected
  database. `seed.sql` inserts no `model_versions` row.
- Registering a version that already exists: the insert returns no `id`; the
  script writes nothing else (no `historical_patterns` rows), reports
  "already registered, nothing written" and stops. It never looks up the
  existing `id` to add or replace rows (section 4.3).
- `metrics` and `hyperparameters` are always written as JSON objects, with
  plain JSON values.
- The activation script follows the order in section 4.3, refuses a
  `historical_average` version with a different training window, and
  activates the `historical_average` of the same training run together with
  the winner. The script, not the database, guarantees that a serving row
  exists after Phase 7.
- `historical_patterns` is written only by the registration script, in the
  same transaction as its `model_versions` row, only for a
  `historical_average` version and only for locations with
  `has_camera_coverage = true`; rows are never updated or deleted. One build
  reads one data source and the training block only; the waits behind
  `median_wait_minutes` are the accepted car waits of that data source
  (section 4.3). The day-type rule lives
  in one PyTorch-free function shared by the training script, the worker and
  the API.
- `prediction_results`: `method` matches the `model_type` of the referenced
  version as listed in section 4.6. `data_source` is `real` only when the
  referenced version has `training_data_source = 'real'`; otherwise it is
  `synthetic` and `confidence_level` is `UNAVAILABLE`. With `DEMO_MODE=false`
  the worker uses no version that is not `real`.
- Per checkpoint, direction, cycle and horizon the worker writes exactly one
  forecast row (the serving forecaster's, or the historical-average fallback
  in its place, never both) plus at most one `littles_law` row at horizon 0,
  all rows of a cycle in one transaction. The API's forecast read filters
  `method <> 'littles_law'`.
- `trend` is `NULL` at horizon 0. The lower interval bound is clipped at 0; if
  calibrated bounds cross, both are stored as `NULL` with confidence `LOW`.
  A `NaN` from a model or a quantile is converted to `None` before the row is
  written; a waiting time or bound is never stored as `NaN`.
- A row for a location with `has_camera_coverage = false` is always stored
  with `method = 'paired_estimate'`, and a row for a location with cameras
  never is. No `littles_law` row is written for a location without cameras,
  because it has no camera queue to count. A paired row is never above `LOW`
  in practice. The database forbids
  only `HIGH` on a `paired_estimate` row; the rest is this rule and its test
  (section 5.2 lists the ways of enforcing it in the database).
- With no serving row the worker writes no forecast rows. The registry loads a
  version only if its `training_data_source`, its artifact metadata and its
  folder all match the mode.

**Phase 8 (planner)**

- A departure more than 120 minutes after the request time is answered from
  `historical_patterns`: the active `historical_average` version is read once,
  then all cells in one `SELECT` by that id.
- A pattern answer is `LOW` when the version is `real`. An option is unusable
  when there is no active version, no row for the cell, an unclassifiable
  date, or a synthetic version while `DEMO_MODE=false`. A synthetic version in
  demonstration mode is served with `UNAVAILABLE`.
- For a location without cameras the paired checkpoint's row supplies the
  class and counts only; waiting time and saving are `NULL`.
- `estimated_wait_saving_minutes` is set only when both compared options have
  a waiting time.
- `estimate_basis`, `method` and `model_version_id` are filled as described in
  section 4.1, and `alternatives` follows the layout there, with plain JSON
  values only (`float`, not `Decimal`; ISO 8601 text, not `datetime`).
  `method` is `paired_estimate` exactly when the recommended location has no
  cameras.
- Whether the dashboard's recommendation stores a plan is open (section 5.2);
  until it is settled, a row is stored for every request that produced a
  recommendation. **Settled in Phase 8 (owner to confirm):** the dashboard
  reads `/predictions/current` and `/traffic/current`, not the planner, and a
  row is stored for every request that produced a recommendation.
- A request with no usable option stores no `travel_plans` row.
- The planner never recommends a `littles_law` row.
