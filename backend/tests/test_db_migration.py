"""Tests of the Alembic migration: does it build the schema the models describe?

The tables are created by the hand-written migration in
backend/alembic/versions, not by the models. The models only describe the
tables to the Python code. These tests check that the two agree, and that the
migration can be undone and repeated.

Two tests need no database (no "db" mark):
- the migration files form one line that starts at revision 0001;
- "alembic upgrade head --sql" can write its SQL script. This runs the whole
  upgrade() of every migration, so a typing mistake in a migration shows even
  while Docker is stopped.

The other tests use the schema that conftest.py built once for this run with
"alembic upgrade head" (the fixture "migrated_engine"):
- the 19 tables and alembic_version exist, and the database is at the newest
  migration;
- Alembic's own comparison (the one behind "alembic revision --autogenerate")
  finds no difference between the models and the database;
- the names of all constraints and indexes in the database are the names of
  the models, which test_models_metadata.py compares with the specification;
- the partial and expression indexes of the specification (section 10.2)
  exist with their WHERE conditions;
- locations.id and cameras.id have no hidden sequence;
- the tables are built a second time from the models, in a scratch schema
  that is rolled back, and PostgreSQL's own description of both builds is
  compared: every CHECK expression, default, column type and index;
- "downgrade base" removes every table and "upgrade head" brings them back.

Alembic's comparison does not look at CHECK constraints, at defaults (unless
asked) or at the WHERE condition of a partial index. That is why the
scratch-schema test exists.

Status: written without being run.
"""

import pprint
import re
from collections.abc import Callable
from dataclasses import dataclass

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import (
    CheckConstraint,
    Connection,
    Engine,
    ForeignKeyConstraint,
    PrimaryKeyConstraint,
    UniqueConstraint,
    inspect,
    text,
)

# Base is imported from app.models (not app.database.base) on purpose: that
# import loads all six model modules, so Base.metadata knows all 19 tables.
from app.models import Base

SCHEMA: str = "public"
VERSION_TABLE: str = "alembic_version"
FIRST_REVISION: str = "0001"

# A second schema inside the test database, used by one test and never
# committed. A schema is a named group of tables; "public" is the default one.
SCRATCH_SCHEMA: str = "models_scratch"

# The two keys whose values seed.sql writes itself (specification, section 1.2).
PLAIN_SMALLINT_KEY_TABLES: tuple[str, ...] = ("locations", "cameras")

# The letters PostgreSQL uses for the kind of a constraint in its catalogue
# table pg_constraint. From PostgreSQL 18 the catalogue also lists NOT NULL
# rules (letter "n"); those have no name in the specification and are left out.
CONSTRAINT_KINDS: dict[str, type] = {
    "c": CheckConstraint,
    "p": PrimaryKeyConstraint,
    "f": ForeignKeyConstraint,
    "u": UniqueConstraint,
}


@dataclass(frozen=True)
class SpecialIndex:
    """One partial or expression index, as the specification writes it (section 4)."""

    name: str
    table: str
    unique: bool
    keys: str
    predicate: str | None  # the WHERE condition; None for an index on all rows


# The eight indexes listed in the specification, section 10.2.
SPECIAL_INDEXES: tuple[SpecialIndex, ...] = (
    SpecialIndex("uq_users_email_lower", "users", True, "lower(email)", None),
    SpecialIndex(
        "uq_camera_regions_active_name", "camera_regions", True, "camera_id, name", "is_active"
    ),
    SpecialIndex(
        "uq_model_versions_active_per_type", "model_versions", True, "model_type", "is_active"
    ),
    SpecialIndex(
        "uq_model_versions_one_serving", "model_versions", True, "is_serving", "is_serving"
    ),
    SpecialIndex(
        "uq_traffic_records_synthetic_region_time",
        "traffic_records",
        True,
        "camera_region_id, observed_at",
        "data_source = 'synthetic'",
    ),
    SpecialIndex(
        "uq_wait_observations_user_slot",
        "wait_observations",
        True,
        "user_id, location_id, direction, observed_at",
        "quality_status <> 'rejected'",
    ),
    SpecialIndex(
        "ix_traffic_images_pending", "traffic_images", False, "captured_at", "status = 'pending'"
    ),
    SpecialIndex(
        "ix_traffic_images_has_file",
        "traffic_images",
        False,
        "fetched_at",
        "storage_path IS NOT NULL",
    ),
)


# ---------------------------------------------------------------------
# Helpers: what the models say
# ---------------------------------------------------------------------
def model_table_names() -> set[str]:
    """Return the names of the 19 tables the models describe."""
    return set(Base.metadata.tables)


def model_constraint_names(constraint_class: type) -> set[str]:
    """Return the names of all constraints of one class in the models."""
    return {
        str(constraint.name)
        for table in Base.metadata.tables.values()
        for constraint in table.constraints
        if isinstance(constraint, constraint_class)
    }


def model_index_names() -> set[str]:
    """Return the names of all indexes the models declare with Index(...)."""
    return {str(index.name) for table in Base.metadata.tables.values() for index in table.indexes}


# ---------------------------------------------------------------------
# Helpers: what PostgreSQL says
# ---------------------------------------------------------------------
def database_table_names(engine: Engine) -> set[str]:
    """Return the names of the tables that exist in the schema "public"."""
    with engine.connect() as connection:
        return set(inspect(connection).get_table_names(schema=SCHEMA))


def constraint_definitions(connection: Connection, schema: str, kind: str) -> dict[str, str]:
    """Return {constraint name: definition} for one kind of constraint in one schema.

    The definition is the text PostgreSQL itself prints for the constraint
    (pg_get_constraintdef), for example "CHECK ((hour_of_day >= 0) AND ...)".
    """
    rows = connection.execute(
        text(
            """
            SELECT con.conname, pg_catalog.pg_get_constraintdef(con.oid)
              FROM pg_catalog.pg_constraint AS con
              JOIN pg_catalog.pg_class AS rel ON rel.oid = con.conrelid
              JOIN pg_catalog.pg_namespace AS nsp ON nsp.oid = rel.relnamespace
             WHERE nsp.nspname = :schema
               AND rel.relname <> :version_table
               AND CAST(con.contype AS text) = :kind
            """
        ),
        {"schema": schema, "version_table": VERSION_TABLE, "kind": kind},
    )
    # A foreign key names its parent table. PostgreSQL writes the schema in
    # front of that name only when the table is not on the search path, so the
    # prefix is removed to make two schemas comparable.
    qualified = f"REFERENCES {schema}."
    return {str(row[0]): str(row[1]).replace(qualified, "REFERENCES ") for row in rows}


def index_definitions(connection: Connection, schema: str) -> dict[str, str]:
    """Return {index name: CREATE INDEX statement} for one schema, without the schema name."""
    rows = connection.execute(
        text(
            """
            SELECT indexname, indexdef
              FROM pg_catalog.pg_indexes
             WHERE schemaname = :schema
               AND tablename <> :version_table
            """
        ),
        {"schema": schema, "version_table": VERSION_TABLE},
    )
    return {str(row[0]): str(row[1]).replace(f" ON {schema}.", " ON ") for row in rows}


def column_descriptions(connection: Connection, schema: str) -> dict[str, str]:
    """Return {"table.column": one line with its type, NULL rule, default and identity}."""
    rows = connection.execute(
        text(
            """
            SELECT table_name, column_name, udt_name, character_maximum_length,
                   numeric_precision, numeric_scale, is_nullable, column_default,
                   is_identity, identity_generation
              FROM information_schema.columns
             WHERE table_schema = :schema
               AND table_name <> :version_table
            """
        ),
        {"schema": schema, "version_table": VERSION_TABLE},
    )
    return {
        f"{row.table_name}.{row.column_name}": (
            f"type {row.udt_name}, length {row.character_maximum_length}, "
            f"precision {row.numeric_precision}, scale {row.numeric_scale}, "
            f"nullable {row.is_nullable}, default {row.column_default}, "
            f"identity {row.is_identity} {row.identity_generation}"
        )
        for row in rows
    }


def schema_picture(connection: Connection, schema: str) -> dict[str, str]:
    """Describe every constraint, column and index of one schema in PostgreSQL's own words."""
    picture: dict[str, str] = {}
    for kind in CONSTRAINT_KINDS:
        for name, definition in constraint_definitions(connection, schema, kind).items():
            picture[f"constraint {name}"] = definition
    for name, description in column_descriptions(connection, schema).items():
        picture[f"column {name}"] = description
    for name, definition in index_definitions(connection, schema).items():
        picture[f"index {name}"] = definition
    return picture


def picture_differences(from_migration: dict[str, str], from_models: dict[str, str]) -> list[str]:
    """List, one line per object, where two schema pictures differ."""
    problems: list[str] = []
    for key in sorted(set(from_migration) | set(from_models)):
        in_migration = from_migration.get(key)
        in_models = from_models.get(key)
        if in_migration is None:
            problems.append(f"{key}: the models define it, the migration does not create it")
        elif in_models is None:
            problems.append(f"{key}: the migration creates it, the models do not define it")
        elif in_migration != in_models:
            problems.append(f"{key}:\n    migration: {in_migration}\n    models:    {in_models}")
    return problems


def simplified(sql: str) -> str:
    """Reduce an SQL expression to a form that ignores how PostgreSQL prints it.

    PostgreSQL stores "status = 'pending'" and prints it back as
    "((status)::text = 'pending'::text)". Lower case, no text casts, no
    brackets and no spaces: both spellings then compare equal.
    """
    without_casts = re.sub(r"::(?:character varying|text)", "", sql.lower())
    return re.sub(r"[\s()]", "", without_casts)


def name_set_message(found: set[str], expected: set[str]) -> str:
    """Say which names are missing from the database and which are there unexpectedly."""
    return (
        f"missing from the database: {sorted(expected - found)}; "
        f"in the database but not in the models: {sorted(found - expected)}"
    )


# ---------------------------------------------------------------------
# Without a database
# ---------------------------------------------------------------------
def test_migrations_form_one_line_from_the_first_revision(alembic_config: Config) -> None:
    script = ScriptDirectory.from_config(alembic_config)

    # One starting point and one end point: no migration was forgotten in a
    # side branch, which "alembic upgrade head" would refuse to choose from.
    assert script.get_bases() == [FIRST_REVISION]
    assert len(script.get_heads()) == 1

    first = script.get_revision(FIRST_REVISION)
    assert first is not None
    assert first.down_revision is None


def test_upgrade_sql_can_be_written_without_a_database(
    render_upgrade_sql: Callable[[], str],
) -> None:
    sql = render_upgrade_sql()

    # Each of the 19 tables is created exactly once.
    for table_name in sorted(model_table_names()):
        assert sql.count(f"CREATE TABLE {table_name} (") == 1, table_name
    # Alembic's own table is created too, and the script ends by recording
    # which migration was applied.
    assert f"INSERT INTO {VERSION_TABLE}" in sql

    # One CHECK uses LIKE with a percent sign. A script that is read or run
    # by hand must contain it once, not doubled for a database driver.
    assert "'-%'" in sql
    assert "%%" not in sql


# ---------------------------------------------------------------------
# After "alembic upgrade head"
# ---------------------------------------------------------------------
@pytest.mark.db
def test_upgrade_head_creates_the_19_tables_and_alembic_version(migrated_engine: Engine) -> None:
    expected = model_table_names() | {VERSION_TABLE}
    found = database_table_names(migrated_engine)

    assert len(model_table_names()) == 19
    assert found == expected, name_set_message(found, expected)


@pytest.mark.db
def test_database_is_at_the_newest_migration(
    migrated_engine: Engine, alembic_config: Config
) -> None:
    newest = ScriptDirectory.from_config(alembic_config).get_current_head()
    with migrated_engine.connect() as connection:
        current = MigrationContext.configure(connection).get_current_revision()

    assert newest is not None
    assert current == newest


@pytest.mark.db
def test_autogenerate_finds_no_difference_between_models_and_database(
    migrated_engine: Engine,
) -> None:
    # compare_metadata is what "alembic revision --autogenerate" uses to
    # decide what a new migration would have to change. An empty list means:
    # tables, columns, types, NULL rules, foreign keys, unique constraints and
    # indexes of the database are those of the models.
    with migrated_engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "target_metadata": Base.metadata},
        )
        differences = compare_metadata(context, Base.metadata)

    assert not differences, (
        "The models and the migrated database differ. Each entry below is one change "
        "Alembic would make to turn the database into what the models describe:\n"
        + pprint.pformat(differences)
    )


@pytest.mark.db
@pytest.mark.parametrize(
    "kind",
    sorted(CONSTRAINT_KINDS),
    ids=lambda kind: CONSTRAINT_KINDS[kind].__name__,
)
def test_constraint_names_in_the_database_are_those_of_the_models(
    migrated_engine: Engine, kind: str
) -> None:
    # For kind "c" this is the check the autogenerate comparison cannot do:
    # every CHECK of the models exists in the database under its final name
    # (ck_<table>_<short name>), and no other CHECK exists.
    expected = model_constraint_names(CONSTRAINT_KINDS[kind])
    with migrated_engine.connect() as connection:
        found = set(constraint_definitions(connection, SCHEMA, kind))

    assert expected, "the models declare no constraint of this kind"
    assert found == expected, name_set_message(found, expected)


@pytest.mark.db
def test_index_names_in_the_database_are_those_of_the_models(migrated_engine: Engine) -> None:
    # PostgreSQL also builds an index for every primary key and every UNIQUE
    # constraint and gives it the constraint's name.
    expected = (
        model_index_names()
        | model_constraint_names(PrimaryKeyConstraint)
        | model_constraint_names(UniqueConstraint)
    )
    with migrated_engine.connect() as connection:
        found = set(index_definitions(connection, SCHEMA))

    assert found == expected, name_set_message(found, expected)


@pytest.mark.db
@pytest.mark.parametrize("expected", SPECIAL_INDEXES, ids=lambda index: index.name)
def test_partial_and_expression_indexes_exist_as_specified(
    migrated_engine: Engine, expected: SpecialIndex
) -> None:
    with migrated_engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT tablename, indexdef
                  FROM pg_catalog.pg_indexes
                 WHERE schemaname = :schema
                   AND indexname = :name
                """
            ),
            {"schema": SCHEMA, "name": expected.name},
        ).one_or_none()

    assert row is not None, f"the index {expected.name} does not exist"
    table_name, definition = str(row[0]), str(row[1])
    assert table_name == expected.table

    # indexdef is a full statement, for example
    #   CREATE UNIQUE INDEX name ON public.t USING btree (a, b) WHERE (c IS NOT NULL)
    statement, _, predicate = definition.partition(" WHERE ")
    assert statement.startswith("CREATE UNIQUE INDEX ") is expected.unique, definition

    keys = re.search(r" USING btree \((.*)\)$", statement)
    assert keys is not None, definition
    assert simplified(keys.group(1)) == simplified(expected.keys), definition

    if expected.predicate is None:
        assert predicate == "", definition
    else:
        assert simplified(predicate) == simplified(expected.predicate), definition


@pytest.mark.db
@pytest.mark.parametrize("table_name", PLAIN_SMALLINT_KEY_TABLES)
def test_seeded_key_has_no_hidden_sequence(migrated_engine: Engine, table_name: str) -> None:
    # seed.sql writes these ids itself. A SERIAL or identity column would own
    # a sequence that starts at 1 and would hand out ids that already exist.
    with migrated_engine.connect() as connection:
        sequence_name = connection.execute(
            text("SELECT pg_get_serial_sequence(:table_name, 'id')"),
            {"table_name": table_name},
        ).scalar_one()
        column = connection.execute(
            text(
                """
                SELECT column_default, is_identity
                  FROM information_schema.columns
                 WHERE table_schema = :schema
                   AND table_name = :table_name
                   AND column_name = 'id'
                """
            ),
            {"schema": SCHEMA, "table_name": table_name},
        ).one()

    assert sequence_name is None
    assert column.column_default is None
    assert column.is_identity == "NO"


@pytest.mark.db
def test_like_pattern_is_stored_with_a_single_percent_sign(migrated_engine: Engine) -> None:
    # The migration writes the LIKE pattern '-%' once. On its way to
    # PostgreSQL the statement passes SQLAlchemy, which doubles the percent
    # sign, and the driver, which is expected to turn it back into one. If
    # that ever stopped being true the stored pattern would be '-%%'.
    name = "ck_school_holiday_periods_subdivision_prefix"
    with migrated_engine.connect() as connection:
        definition = constraint_definitions(connection, SCHEMA, "c")[name]

    assert "'-%'" in definition, definition
    assert "%%" not in definition, definition


@pytest.mark.db
def test_migration_and_models_build_the_same_schema(migrated_engine: Engine) -> None:
    # The same tables are created a second time, now straight from the models
    # (create_all), in a scratch schema. PostgreSQL then describes both
    # builds, and the two descriptions must be equal. Because PostgreSQL
    # prints both in its own normal form, "IN ('a','b')" in the migration and
    # "IN ('a', 'b')" in a model count as the same thing.
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text(f"CREATE SCHEMA {SCRATCH_SCHEMA}"))
            # Until the end of this transaction, a table name without a schema
            # means "in the scratch schema". That is where create_all puts
            # its tables, and "public" is not touched.
            connection.execute(text(f"SET LOCAL search_path TO {SCRATCH_SCHEMA}"))
            Base.metadata.create_all(connection, checkfirst=False)

            from_models = schema_picture(connection, SCRATCH_SCHEMA)
            from_migration = schema_picture(connection, SCHEMA)
        finally:
            # In PostgreSQL, CREATE SCHEMA and CREATE TABLE are part of the
            # transaction, so the rollback removes the scratch schema again.
            transaction.rollback()

    # If the catalogue queries returned nothing, the comparison below would
    # pass on two empty pictures. These two lines stop that.
    check_count = len(model_constraint_names(CheckConstraint))
    assert sum(key.startswith("constraint ck_") for key in from_models) == check_count
    assert sum(key.startswith("constraint ck_") for key in from_migration) == check_count

    problems = picture_differences(from_migration, from_models)
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------------
# Running the migration again, and undoing it
# ---------------------------------------------------------------------
@pytest.mark.db
def test_upgrade_head_on_an_up_to_date_database_changes_nothing(
    migrated_engine: Engine, alembic_config: Config
) -> None:
    before = database_table_names(migrated_engine)

    command.upgrade(alembic_config, "head")

    assert database_table_names(migrated_engine) == before


@pytest.mark.db
def test_downgrade_base_removes_every_table_and_upgrade_head_restores_them(
    migrated_engine: Engine,
    alembic_config: Config,
    rebuild_schema: Callable[[], None],
) -> None:
    try:
        command.downgrade(alembic_config, "base")

        # Alembic keeps its own table and empties it: no migration is applied.
        assert database_table_names(migrated_engine) == {VERSION_TABLE}
        with migrated_engine.connect() as connection:
            applied = connection.execute(text(f"SELECT count(*) FROM {VERSION_TABLE}")).scalar_one()
        assert applied == 0

        command.upgrade(alembic_config, "head")

        expected = model_table_names() | {VERSION_TABLE}
        found = database_table_names(migrated_engine)
        assert found == expected, name_set_message(found, expected)
    finally:
        # The downgrade deleted the seed rows together with their tables, and
        # a failure above may have left the schema half built. The tests that
        # run after this one get the full schema and the seed back.
        rebuild_schema()
