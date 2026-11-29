"""Checks of the SQLAlchemy models that need no database.

"Metadata" is SQLAlchemy's in-memory description of the tables, built when
app.models is imported. These tests read that description only, so they run
even when PostgreSQL is switched off.

Part 1 checks fixed rules: exactly 19 tables, every name short enough for
PostgreSQL and used once, the two plain SMALLINT keys, JSONB and foreign-key
settings, and that a CREATE TABLE statement can be written for every table.

Part 2 compares the models with the specification itself. It reads
docs/database_design.md, section 4, and checks every column (name, order, type,
NULL, default) and every constraint and index (name, columns, CHECK text,
delete rule) against the models. The specification is the test data, so when
the design changes, the document is changed first and these tests then show
what the models still have to follow. Text is compared with all spaces removed,
so "IN ('a','b')" and "IN ('a', 'b')" count as equal.

Whether PostgreSQL accepts the statements is a different question; the
database tests (test_db_migration.py) answer it.

Status: written without being run.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    PrimaryKeyConstraint,
    Table,
    UniqueConstraint,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

from app import models
from app.core.config import PROJECT_ROOT
from app.database.base import NAMING_CONVENTION, Base, metadata
from app.models.vocab import HORIZON_MINUTES, sql_in

# Table name -> class name (specification, section 10.1).
TABLE_CLASSES: dict[str, str] = {
    "users": "User",
    "user_preferences": "UserPreference",
    "notification_settings": "NotificationSetting",
    "refresh_tokens": "RefreshToken",
    "travel_plans": "TravelPlan",
    "locations": "Location",
    "cameras": "Camera",
    "camera_regions": "CameraRegion",
    "holiday_records": "HolidayRecord",
    "school_holiday_periods": "SchoolHolidayPeriod",
    "model_versions": "ModelVersion",
    "historical_patterns": "HistoricalPattern",
    "api_collection_logs": "ApiCollectionLog",
    "traffic_images": "TrafficImage",
    "traffic_records": "TrafficRecord",
    "weather_records": "WeatherRecord",
    "wait_observations": "WaitObservation",
    "throughput_observations": "ThroughputObservation",
    "prediction_results": "PredictionResult",
}

# The two keys whose values seed.sql writes itself (specification, section 1.2).
PLAIN_SMALLINT_KEY_TABLES: tuple[str, ...] = ("locations", "cameras")

# Tables whose primary key is a user id (a UUID), not a generated number.
UUID_KEY_TABLES: tuple[str, ...] = ("users", "user_preferences", "notification_settings")

# Every JSONB column of the schema, as (table, column).
JSONB_COLUMNS: set[tuple[str, str]] = {
    ("travel_plans", "alternatives"),
    ("camera_regions", "polygon"),
    ("camera_regions", "lane_axis"),
    ("holiday_records", "subdivision_codes"),
    ("model_versions", "metrics"),
    ("model_versions", "hyperparameters"),
    ("traffic_records", "detections"),
}

# PostgreSQL cuts an identifier off after 63 bytes without saying so.
MAX_IDENTIFIER_BYTES: int = 63

# The number of foreign keys in the specification's integrity summary (section 6).
FOREIGN_KEY_COUNT: int = 26

# The rules for writing SQL in PostgreSQL's dialect. Creating this object does
# not connect to anything and does not need the database driver.
POSTGRESQL = postgresql.dialect()

SPEC_PATH: Path = PROJECT_ROOT / "docs" / "database_design.md"


# =====================================================================
# Part 1: fixed rules
# =====================================================================
def all_named_objects() -> list[tuple[str, str]]:
    """Return (table name, object name) for every constraint and index of the models."""
    found: list[tuple[str, str]] = []
    for table in metadata.tables.values():
        for constraint in table.constraints:
            found.append((table.name, str(constraint.name)))
        for index in table.indexes:
            found.append((table.name, str(index.name)))
    return found


def test_there_are_exactly_the_19_specified_tables() -> None:
    assert len(metadata.tables) == 19
    assert set(metadata.tables) == set(TABLE_CLASSES)


@pytest.mark.parametrize(("table_name", "class_name"), sorted(TABLE_CLASSES.items()))
def test_each_table_has_its_class(table_name: str, class_name: str) -> None:
    model_class = getattr(models, class_name)

    assert model_class.__tablename__ == table_name
    assert class_name in models.__all__


def test_models_package_exports_base() -> None:
    assert models.Base is Base
    assert Base.metadata is metadata


def test_naming_convention_is_the_specified_one() -> None:
    assert NAMING_CONVENTION == {
        "pk": "pk_%(table_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
    }
    assert metadata.naming_convention["ck"] == NAMING_CONVENTION["ck"]


def test_mappers_configure_and_declare_no_relationship() -> None:
    # configure_mappers() makes SQLAlchemy finish setting up every model class
    # now. A mistake in a model would otherwise only show at the first query.
    configure_mappers()

    for mapper in Base.registry.mappers:
        assert len(mapper.relationships) == 0, f"{mapper.class_.__name__} has a relationship()"


def test_every_constraint_and_index_has_a_name_that_fits() -> None:
    # Every name starts with its kind (pk, fk, uq, ix, ck) and its table. An
    # object the naming convention could not name would show up here as "None".
    badly_named = []
    too_long = []
    for table_name, name in all_named_objects():
        if re.fullmatch(rf"(pk|fk|uq|ix|ck)_{table_name}(_[a-z0-9_]+)?", name) is None:
            badly_named.append(f"{table_name}: {name}")
        if len(name.encode("utf-8")) > MAX_IDENTIFIER_BYTES:
            too_long.append(name)

    assert badly_named == []
    assert too_long == []


def test_no_constraint_or_index_name_is_used_twice() -> None:
    names = [name for _, name in all_named_objects()]
    repeated = sorted({name for name in names if names.count(name) > 1})

    assert repeated == []


def test_every_check_name_starts_with_ck_and_its_table() -> None:
    wrong = []
    for table in metadata.tables.values():
        prefix = f"ck_{table.name}_"
        for constraint in table.constraints:
            if not isinstance(constraint, CheckConstraint):
                continue
            name = str(constraint.name)
            # "ck_users_ck_users_role" would mean a model passed the full name
            # and the naming convention added the prefix a second time.
            if not name.startswith(prefix) or name.startswith(prefix + "ck_"):
                wrong.append(name)

    assert wrong == []


@pytest.mark.parametrize("table_name", PLAIN_SMALLINT_KEY_TABLES)
def test_seeded_key_is_a_plain_smallint(table_name: str) -> None:
    table = metadata.tables[table_name]
    column = table.columns["id"]

    assert column.primary_key
    assert column.autoincrement is False
    assert column.identity is None
    assert column.server_default is None
    assert column.default is None

    # The statement that would create the table shows the result: a plain
    # SMALLINT with no hidden sequence (SERIAL) and no identity.
    create_sql = str(CreateTable(table).compile(dialect=POSTGRESQL)).upper()
    assert "ID SMALLINT NOT NULL" in create_sql
    assert "SERIAL" not in create_sql
    assert "IDENTITY" not in create_sql


def test_every_other_numeric_key_is_generated_always() -> None:
    for table in metadata.tables.values():
        if table.name in PLAIN_SMALLINT_KEY_TABLES or table.name in UUID_KEY_TABLES:
            continue
        column = table.columns["id"]

        assert column.primary_key, table.name
        assert column.identity is not None, table.name
        assert column.identity.always is True, table.name


def test_every_jsonb_column_stores_none_as_sql_null() -> None:
    found = set()
    for table in metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, JSONB):
                found.add((table.name, column.name))
                assert column.type.none_as_null is True, f"{table.name}.{column.name}"

    assert found == JSONB_COLUMNS


def test_every_timestamp_column_has_a_time_zone() -> None:
    without_time_zone = [
        f"{table.name}.{column.name}"
        for table in metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, DateTime) and not column.type.timezone
    ]

    assert without_time_zone == []


def test_every_foreign_key_has_a_delete_rule() -> None:
    rules = []
    for table in metadata.tables.values():
        for constraint in table.constraints:
            if isinstance(constraint, ForeignKeyConstraint):
                rules.append((str(constraint.name), constraint.ondelete))

    assert len(rules) == FOREIGN_KEY_COUNT
    for name, rule in rules:
        assert rule in ("CASCADE", "RESTRICT", "SET NULL"), name


def test_create_statements_can_be_written_for_postgresql() -> None:
    # Compiling turns the Python description into SQL text. An unknown column
    # in an index, a CHECK without a name or an unsupported type raises here.
    for table in metadata.sorted_tables:
        create_sql = str(CreateTable(table).compile(dialect=POSTGRESQL))

        assert f"CREATE TABLE {table.name} (" in create_sql
        assert f"CONSTRAINT pk_{table.name} PRIMARY KEY" in create_sql
        for constraint in table.constraints:
            if isinstance(constraint, CheckConstraint):
                assert f"CONSTRAINT {constraint.name} CHECK" in create_sql
        if table.name not in PLAIN_SMALLINT_KEY_TABLES and table.name not in UUID_KEY_TABLES:
            assert "GENERATED ALWAYS AS IDENTITY" in create_sql

        for index in table.indexes:
            index_sql = str(CreateIndex(index).compile(dialect=POSTGRESQL))

            assert f"INDEX {index.name} ON {table.name}" in index_sql


def test_sql_in_writes_a_vocabulary_check() -> None:
    assert sql_in("role", ("user", "admin")) == "role IN ('user', 'admin')"
    # Whole numbers are written without quotes.
    assert sql_in("horizon_minutes", HORIZON_MINUTES) == "horizon_minutes IN (0, 30, 60, 120)"
    with pytest.raises(ValueError):
        sql_in("role", ())


# =====================================================================
# Part 2: the models against docs/database_design.md, section 4
# =====================================================================
@dataclass(frozen=True)
class SpecColumn:
    """One row of a column table in the specification."""

    name: str
    pg_type: str  # as written, for example "VARCHAR(254)" or "TIMESTAMPTZ"
    nullable: bool
    default: str | None  # None: no default. "identity". Otherwise the SQL text.


@dataclass
class SpecTable:
    """What the specification says about one table."""

    name: str
    columns: list[SpecColumn] = field(default_factory=list)
    # Constraint or index name -> the text that follows it in the specification.
    items: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class KeyList:
    """The columns of a UNIQUE constraint or an index, in a form that can be compared."""

    keys: tuple[str, ...]
    unique: bool
    is_constraint: bool  # True: a UNIQUE constraint. False: an index.
    predicate: str | None  # the WHERE text of a partial index


# The three kinds of line the reader looks for inside section 4.
_TABLE_HEADING = re.compile(r"^#### `([a-z_]+)`")
_COLUMN_ROW = re.compile(r"^\| `([a-z0-9_]+)` \| `([^`]+)` \| (yes|no) \| (.*?) \|")
_NAMED_ITEM = re.compile(r"^- `((?:pk|fk|uq|ix|ck)_[a-z0-9_]+)`: (.*)$")

_FIRST_CODE = re.compile(r"^`([^`]+)`")
_FOREIGN_KEY = re.compile(
    r"^`([a-z_]+)` -> `([a-z_]+)\.([a-z_]+)`, ON DELETE (CASCADE|RESTRICT|SET NULL)"
)
_KEY = re.compile(r"^`([^`]+)`(?: (ascending|DESC))?$")
_PREDICATE = re.compile(r"^ WHERE `([^`]+)`")

_IDENTITY_SUFFIX = " GENERATED ALWAYS AS IDENTITY"


def read_specification() -> dict[str, SpecTable]:
    """Read the column tables and the constraint lists of section 4 of the specification."""
    tables: dict[str, SpecTable] = {}
    current: SpecTable | None = None
    inside_section_4 = False

    for line in SPEC_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith("## 4. Tables"):
            inside_section_4 = True
            continue
        if inside_section_4 and (line.startswith("### 4.7") or line.startswith("## 5.")):
            break
        if not inside_section_4:
            continue

        heading = _TABLE_HEADING.match(line)
        if heading:
            current = SpecTable(name=heading.group(1))
            tables[current.name] = current
            continue
        if current is None:
            continue

        column = _COLUMN_ROW.match(line)
        if column:
            name, pg_type, null_text, default_cell = column.groups()
            default_text = default_cell.strip().strip("`")
            current.columns.append(
                SpecColumn(
                    name=name,
                    pg_type=pg_type,
                    nullable=(null_text == "yes"),
                    default=None if default_text == "-" else default_text,
                )
            )
            continue

        item = _NAMED_ITEM.match(line)
        if item:
            current.items[item.group(1)] = item.group(2)

    return tables


def squash(sql: str) -> str:
    """Remove every space and line break, so two spellings of one expression compare equal."""
    return re.sub(r"\s+", "", sql)


def parse_key_list(description: str) -> KeyList:
    """Read "UNIQUE (`a`, `b`). Notes" or "partial index on (`a`) WHERE `x`" into a KeyList."""
    opening = description.index("(")
    kind = description[:opening].strip()

    # Find the bracket that closes the key list. Brackets can be nested, as in
    # (`lower(email)`), so they are counted.
    depth = 0
    closing = -1
    for position in range(opening, len(description)):
        if description[position] == "(":
            depth += 1
        elif description[position] == ")":
            depth -= 1
            if depth == 0:
                closing = position
                break
    if closing == -1:
        raise ValueError(f"no closing bracket in: {description}")

    keys = []
    for part in description[opening + 1 : closing].split(", "):
        match = _KEY.match(part.strip())
        if match is None:
            raise ValueError(f"cannot read the key '{part}' in: {description}")
        name, order = match.groups()
        # "ascending" is the default order of an index and is not written in a model.
        keys.append(f"{name} DESC" if order == "DESC" else name)

    predicate = _PREDICATE.match(description[closing + 1 :])
    return KeyList(
        keys=tuple(squash(key) for key in keys),
        unique="unique" in kind.lower(),
        is_constraint=(kind == "UNIQUE"),
        predicate=squash(predicate.group(1)) if predicate else None,
    )


def model_key_text(expression: Any) -> str:
    """Return one index key of a model as text: a column name or the SQL text of an expression."""
    if isinstance(expression, Column):
        return expression.name
    return squash(str(getattr(expression, "text", expression)))


def model_key_lists(table: Table) -> dict[str, KeyList]:
    """Return every UNIQUE constraint and index of a model table, by name."""
    found: dict[str, KeyList] = {}
    for constraint in table.constraints:
        if isinstance(constraint, UniqueConstraint):
            found[str(constraint.name)] = KeyList(
                keys=tuple(column.name for column in constraint.columns),
                unique=True,
                is_constraint=True,
                predicate=None,
            )
    for index in table.indexes:
        where = index.dialect_options["postgresql"]["where"]
        found[str(index.name)] = KeyList(
            keys=tuple(model_key_text(expression) for expression in index.expressions),
            unique=bool(index.unique),
            is_constraint=False,
            predicate=None if where is None else squash(str(getattr(where, "text", where))),
        )
    return found


def model_check_text(constraint: CheckConstraint) -> str:
    """Return the SQL text of a model's CHECK constraint as the model wrote it."""
    expression = constraint.sqltext
    return str(getattr(expression, "text", expression))


def model_default(column: Column[Any]) -> str | None:
    """Return a model column's database default the way the specification writes it."""
    if column.identity is not None:
        return "identity"
    if column.server_default is None:
        return None
    argument = column.server_default.arg
    return str(getattr(argument, "text", argument))


def spec_items(spec_table: SpecTable, prefix: str) -> dict[str, str]:
    """Return the named items of one kind ("ck", "fk", ...) of a specification table."""
    return {
        name: description
        for name, description in spec_table.items.items()
        if name.startswith(prefix + "_")
    }


def model_constraint_names(table: Table, kind: type) -> set[str]:
    """Return the names of a model table's constraints of one class."""
    return {
        str(constraint.name) for constraint in table.constraints if isinstance(constraint, kind)
    }


@pytest.fixture(scope="module")
def spec() -> dict[str, SpecTable]:
    """The tables of the specification, read once for this file."""
    if not SPEC_PATH.is_file():
        pytest.skip(f"the specification was not found at {SPEC_PATH}")
    return read_specification()


def test_specification_was_read_completely(spec: dict[str, SpecTable]) -> None:
    # If the layout of the document changes and the reader finds less than it
    # should, the comparisons below would pass on nothing. This test stops that.
    assert set(spec) == set(TABLE_CLASSES)
    for spec_table in spec.values():
        assert spec_table.columns, spec_table.name
        assert f"pk_{spec_table.name}" in spec_table.items, spec_table.name
    foreign_keys = [name for table in spec.values() for name in spec_items(table, "fk")]
    assert len(foreign_keys) == FOREIGN_KEY_COUNT


def test_columns_match_the_specification(spec: dict[str, SpecTable]) -> None:
    problems: list[str] = []
    for spec_table in spec.values():
        table = metadata.tables[spec_table.name]
        model_names = [column.name for column in table.columns]
        spec_names = [column.name for column in spec_table.columns]
        if model_names != spec_names:
            problems.append(
                f"{table.name}: the model has columns {model_names}, "
                f"the specification has {spec_names}"
            )
            continue

        for spec_column in spec_table.columns:
            column = table.columns[spec_column.name]
            where = f"{table.name}.{column.name}"

            expected_identity = spec_column.pg_type.endswith(_IDENTITY_SUFFIX)
            expected_type = spec_column.pg_type.removesuffix(_IDENTITY_SUFFIX)
            if expected_type == "TIMESTAMPTZ":
                # TIMESTAMPTZ is PostgreSQL's short name for this type.
                expected_type = "TIMESTAMP WITH TIME ZONE"
            found_type = column.type.compile(dialect=POSTGRESQL)
            if squash(found_type) != squash(expected_type):
                problems.append(f"{where}: type {found_type}, specification {expected_type}")

            if bool(column.nullable) != spec_column.nullable:
                problems.append(
                    f"{where}: nullable is {column.nullable}, "
                    f"specification says {spec_column.nullable}"
                )

            found_identity = column.identity is not None
            if found_identity != expected_identity:
                problems.append(
                    f"{where}: identity is {found_identity}, specification {expected_identity}"
                )
            elif found_identity and column.identity.always is not True:
                problems.append(f"{where}: the identity is not GENERATED ALWAYS")

            found_default = model_default(column)
            if found_default != spec_column.default:
                problems.append(
                    f"{where}: default {found_default!r}, specification {spec_column.default!r}"
                )

    assert not problems, "\n".join(problems)


def test_check_constraints_match_the_specification(spec: dict[str, SpecTable]) -> None:
    problems: list[str] = []
    for spec_table in spec.values():
        table = metadata.tables[spec_table.name]
        model_checks = {
            str(constraint.name): squash(model_check_text(constraint))
            for constraint in table.constraints
            if isinstance(constraint, CheckConstraint)
        }
        spec_checks: dict[str, str] = {}
        for name, description in spec_items(spec_table, "ck").items():
            expression = _FIRST_CODE.match(description)
            if expression is None:
                problems.append(f"{name}: no expression found in the specification")
                continue
            spec_checks[name] = squash(expression.group(1))

        for name in sorted(set(model_checks) | set(spec_checks)):
            if name not in model_checks:
                problems.append(f"{name}: in the specification, missing from the model")
            elif name not in spec_checks:
                problems.append(f"{name}: in the model, not in the specification")
            elif model_checks[name] != spec_checks[name]:
                problems.append(
                    f"{name}: the expressions differ (spaces removed)\n"
                    f"    model:         {model_checks[name]}\n"
                    f"    specification: {spec_checks[name]}"
                )

    assert not problems, "\n".join(problems)


def test_foreign_keys_match_the_specification(spec: dict[str, SpecTable]) -> None:
    problems: list[str] = []
    for spec_table in spec.values():
        table = metadata.tables[spec_table.name]
        model_keys = {}
        for constraint in table.constraints:
            if isinstance(constraint, ForeignKeyConstraint):
                target = constraint.elements[0].column
                model_keys[str(constraint.name)] = (
                    constraint.column_keys[0],
                    target.table.name,
                    target.name,
                    constraint.ondelete,
                )
        spec_keys = {}
        for name, description in spec_items(spec_table, "fk").items():
            parsed = _FOREIGN_KEY.match(description)
            if parsed is None:
                problems.append(f"{name}: cannot read the specification line")
                continue
            spec_keys[name] = parsed.groups()

        for name in sorted(set(model_keys) | set(spec_keys)):
            if model_keys.get(name) != spec_keys.get(name):
                problems.append(
                    f"{name}: model {model_keys.get(name)}, specification {spec_keys.get(name)}"
                )

    assert not problems, "\n".join(problems)


def test_primary_keys_match_the_specification(spec: dict[str, SpecTable]) -> None:
    problems: list[str] = []
    for spec_table in spec.values():
        table = metadata.tables[spec_table.name]
        name = f"pk_{table.name}"
        if model_constraint_names(table, PrimaryKeyConstraint) != {name}:
            problems.append(f"{table.name}: the primary key is not named {name}")
        expected = parse_key_list(spec_table.items[name]).keys
        found = tuple(column.name for column in table.primary_key.columns)
        if found != expected:
            problems.append(f"{name}: columns {found}, specification {expected}")

    assert not problems, "\n".join(problems)


def test_unique_constraints_and_indexes_match_the_specification(
    spec: dict[str, SpecTable],
) -> None:
    problems: list[str] = []
    for spec_table in spec.values():
        table = metadata.tables[spec_table.name]
        found = model_key_lists(table)
        expected = {
            name: parse_key_list(description)
            for name, description in (
                spec_items(spec_table, "uq") | spec_items(spec_table, "ix")
            ).items()
        }

        for name in sorted(set(found) | set(expected)):
            if found.get(name) != expected.get(name):
                problems.append(
                    f"{name}:\n"
                    f"    model:         {found.get(name)}\n"
                    f"    specification: {expected.get(name)}"
                )

    assert not problems, "\n".join(problems)
