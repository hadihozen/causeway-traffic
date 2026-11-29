"""Tests of database/seed.sql: the 4 checkpoints and the 6 cameras.

conftest.py loads the seed file once, straight after the migration. These
tests read what it left behind and compare it with the two tables of
docs/database_design.md, section 9, which are typed out below as the expected
values. If a seeded value has to change (for example the coordinates of camera
4713, which the specification says must be confirmed against a raw API
response), three places change together: the specification, seed.sql and the
table in this file.

What is checked:
- the file follows its own rules (plain ASCII SQL, one transaction), without
  a database;
- 4 locations with the specified codes, names, countries, crossings,
  coordinates and camera coverage, paired as specified;
- 6 cameras with the specified ids, checkpoints, descriptions and coordinates;
- nothing else is seeded: every other table is empty;
- running the file a second time raises nothing and changes no row count and
  no value ("idempotent").

Status: written without being run.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from app.models import Base, Camera, Location
from tests.factories import get_camera, get_location

# This file is backend/tests/test_db_seed.py, so the project root is two
# folders above the folder it sits in.
SEED_SQL: Path = Path(__file__).resolve().parents[2] / "database" / "seed.sql"

SEEDED_TABLES: tuple[str, ...] = ("locations", "cameras")

# Specification, section 9.1. id -> the row.
EXPECTED_LOCATIONS: dict[int, dict[str, Any]] = {
    1: {
        "code": "WOODLANDS",
        "name": "Woodlands Checkpoint",
        "country_code": "SG",
        "crossing": "CAUSEWAY",
        "latitude": 1.4460,
        "longitude": 103.7686,
        "has_camera_coverage": True,
        "paired_location_id": 3,
    },
    2: {
        "code": "TUAS",
        "name": "Tuas Checkpoint",
        "country_code": "SG",
        "crossing": "SECOND_LINK",
        "latitude": 1.3484,
        "longitude": 103.6358,
        "has_camera_coverage": True,
        "paired_location_id": 4,
    },
    3: {
        "code": "JB_CIQ",
        "name": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
        "country_code": "MY",
        "crossing": "CAUSEWAY",
        "latitude": 1.4650,
        "longitude": 103.7667,
        "has_camera_coverage": False,
        "paired_location_id": 1,
    },
    4: {
        "code": "SECOND_LINK",
        "name": "Kompleks Sultan Abu Bakar (Second Link CIQ)",
        "country_code": "MY",
        "crossing": "SECOND_LINK",
        "latitude": 1.3776,
        "longitude": 103.5989,
        "has_camera_coverage": False,
        "paired_location_id": 2,
    },
}

# Specification, section 9.2. id -> the row. All six are seeded active.
EXPECTED_CAMERAS: dict[int, dict[str, Any]] = {
    1: {
        "source_camera_id": "2701",
        "location_id": 1,
        "description": "Woodlands Causeway (Towards Johor)",
        "latitude": 1.447023728,
        "longitude": 103.7716543,
    },
    2: {
        "source_camera_id": "2702",
        "location_id": 1,
        "description": "Woodlands Checkpoint",
        "latitude": 1.445554109,
        "longitude": 103.7683397,
    },
    3: {
        "source_camera_id": "2704",
        "location_id": 1,
        "description": "BKE (Woodlands Checkpoint) - Woodlands F/O",
        "latitude": 1.429588536,
        "longitude": 103.769311,
    },
    4: {
        "source_camera_id": "4703",
        "location_id": 2,
        "description": "Tuas Second Link",
        "latitude": 1.348697862,
        "longitude": 103.6350413,
    },
    5: {
        "source_camera_id": "4712",
        "location_id": 2,
        "description": "AYE(Tuas) - Tuas Ave 8 Exit",
        "latitude": 1.341244001,
        "longitude": 103.6439134,
    },
    6: {
        "source_camera_id": "4713",
        "location_id": 2,
        "description": "Tuas Checkpoint",
        "latitude": 1.347645829,
        "longitude": 103.6366955,
    },
}

# A coordinate is stored as DOUBLE PRECISION and comes back as the same Python
# float that the literal above produces. The tolerance only allows for the
# last binary digit; a wrong ninth decimal is a thousand times larger.
COORDINATE_TOLERANCE: float = 1e-12


def coordinate(value: float) -> Any:
    """Return an "approximately equal to this coordinate" object for an assertion."""
    return pytest.approx(value, abs=COORDINATE_TOLERANCE)


def all_rows(engine: Engine, table_name: str) -> list[tuple[Any, ...]]:
    """Return every row of one seeded table as plain tuples, ordered by id.

    The first value of each tuple is "xmin", a hidden column PostgreSQL keeps
    on every row: the number of the transaction that wrote this version of the
    row. An UPDATE writes a new version, even when it sets the same values,
    so an unchanged xmin shows that the row was not touched at all.

    The table name comes from SEEDED_TABLES above, never from outside, which
    is why it may be put into the SQL text directly.
    """
    with engine.connect() as connection:
        result = connection.execute(
            text(f"SELECT CAST(xmin AS text) AS written_by, * FROM {table_name} ORDER BY id")
        )
        return [tuple(row) for row in result]


def row_counts(engine: Engine) -> dict[str, int]:
    """Return the number of rows in each of the 19 tables."""
    with engine.connect() as connection:
        return {
            table.name: connection.execute(select(func.count()).select_from(table)).scalar_one()
            for table in Base.metadata.sorted_tables
        }


# ---------------------------------------------------------------------
# The file itself (no database needed)
# ---------------------------------------------------------------------
def test_seed_file_follows_its_own_rules() -> None:
    assert SEED_SQL.is_file(), f"the seed file is missing: {SEED_SQL}"
    raw = SEED_SQL.read_bytes()

    # No byte order mark and plain ASCII: the file is sent to PostgreSQL as
    # it is, and a hidden first character would be a syntax error.
    assert not raw.startswith(b"\xef\xbb\xbf"), "seed.sql starts with a byte order mark"
    sql = raw.decode("ascii")

    # A line starting with a backslash is a command of the psql program, not
    # SQL. The tests (and any other program) send the file through the
    # database driver, which does not understand such a line.
    meta_commands = [line for line in sql.splitlines() if line.lstrip().startswith("\\")]
    assert meta_commands == []

    # The file brings its own transaction, which is why conftest.py runs it on
    # an AUTOCOMMIT connection.
    statements = [line.strip() for line in sql.splitlines()]
    assert statements.count("BEGIN;") == 1
    assert statements.count("COMMIT;") == 1


# ---------------------------------------------------------------------
# locations
# ---------------------------------------------------------------------
@pytest.mark.db
def test_exactly_the_four_checkpoints_are_seeded(db_session: Session) -> None:
    locations = db_session.execute(select(Location).order_by(Location.id)).scalars().all()

    assert [location.id for location in locations] == sorted(EXPECTED_LOCATIONS)
    assert [location.code for location in locations] == [
        "WOODLANDS",
        "TUAS",
        "JB_CIQ",
        "SECOND_LINK",
    ]


@pytest.mark.db
@pytest.mark.parametrize("location_id", sorted(EXPECTED_LOCATIONS))
def test_checkpoint_has_the_specified_values(db_session: Session, location_id: int) -> None:
    expected = EXPECTED_LOCATIONS[location_id]

    location = db_session.get(Location, location_id)

    assert location is not None
    assert location.code == expected["code"]
    assert location.name == expected["name"]
    assert location.country_code == expected["country_code"]
    assert location.crossing == expected["crossing"]
    assert location.latitude == coordinate(expected["latitude"])
    assert location.longitude == coordinate(expected["longitude"])
    assert location.has_camera_coverage is expected["has_camera_coverage"]
    assert location.paired_location_id == expected["paired_location_id"]
    assert location.created_at is not None


@pytest.mark.db
def test_checkpoints_are_paired_across_their_crossing(db_session: Session) -> None:
    locations = {
        location.id: location for location in db_session.execute(select(Location)).scalars()
    }

    for location in locations.values():
        assert location.paired_location_id is not None, location.code
        partner = locations[location.paired_location_id]

        # The pairing goes both ways and joins the two ends of one crossing:
        # one end in Singapore with cameras, the other in Malaysia without.
        assert partner.paired_location_id == location.id, location.code
        assert partner.crossing == location.crossing, location.code
        assert {partner.country_code, location.country_code} == {"SG", "MY"}, location.code
        assert partner.has_camera_coverage is not location.has_camera_coverage, location.code

    with_cameras = {
        location.code for location in locations.values() if location.has_camera_coverage
    }
    assert with_cameras == {"WOODLANDS", "TUAS"}


# ---------------------------------------------------------------------
# cameras
# ---------------------------------------------------------------------
@pytest.mark.db
def test_exactly_the_six_cameras_are_seeded(db_session: Session) -> None:
    cameras = db_session.execute(select(Camera).order_by(Camera.id)).scalars().all()

    assert [camera.id for camera in cameras] == sorted(EXPECTED_CAMERAS)
    assert [camera.source_camera_id for camera in cameras] == [
        "2701",
        "2702",
        "2704",
        "4703",
        "4712",
        "4713",
    ]


@pytest.mark.db
@pytest.mark.parametrize("camera_id", sorted(EXPECTED_CAMERAS))
def test_camera_has_the_specified_values(db_session: Session, camera_id: int) -> None:
    expected = EXPECTED_CAMERAS[camera_id]

    camera = db_session.get(Camera, camera_id)

    assert camera is not None
    assert camera.source_camera_id == expected["source_camera_id"]
    assert camera.location_id == expected["location_id"]
    assert camera.description == expected["description"]
    assert camera.latitude == coordinate(expected["latitude"])
    assert camera.longitude == coordinate(expected["longitude"])
    # is_active is not in the seed file; the column default makes it true.
    assert camera.is_active is True
    assert camera.created_at is not None


@pytest.mark.db
def test_every_camera_stands_at_a_singapore_checkpoint(db_session: Session) -> None:
    checkpoints = {
        location.id: location for location in db_session.execute(select(Location)).scalars()
    }

    for camera in db_session.execute(select(Camera)).scalars():
        checkpoint = checkpoints[camera.location_id]
        assert checkpoint.country_code == "SG", camera.source_camera_id
        assert checkpoint.has_camera_coverage is True, camera.source_camera_id
        # Camera ids 27xx stand at Woodlands and 47xx at Tuas.
        expected_code = "WOODLANDS" if camera.source_camera_id.startswith("27") else "TUAS"
        assert checkpoint.code == expected_code, camera.source_camera_id


# ---------------------------------------------------------------------
# The helpers the other tests use to fetch seeded rows
# ---------------------------------------------------------------------
@pytest.mark.db
def test_factories_fetch_the_seeded_rows(db_session: Session) -> None:
    assert get_location(db_session).code == "WOODLANDS"
    assert get_location(db_session, "SECOND_LINK").id == 4
    assert get_camera(db_session).source_camera_id == "2701"
    assert get_camera(db_session, "4713").id == 6


# ---------------------------------------------------------------------
# Nothing else, and nothing twice
# ---------------------------------------------------------------------
@pytest.mark.db
def test_no_other_table_is_seeded(migrated_engine: Engine) -> None:
    counts = row_counts(migrated_engine)

    assert len(counts) == 19
    assert counts["locations"] == 4
    assert counts["cameras"] == 6
    # In particular model_versions and camera_regions: the seed inserts no
    # model version and no region. Every test rolls its own rows back, so
    # outside a test these tables are empty.
    not_empty = {
        name: count for name, count in counts.items() if name not in SEEDED_TABLES and count != 0
    }
    assert not_empty == {}


@pytest.mark.db
def test_running_the_seed_again_changes_nothing(
    migrated_engine: Engine, run_seed: Callable[[], None]
) -> None:
    counts_before = row_counts(migrated_engine)
    rows_before = {name: all_rows(migrated_engine, name) for name in SEEDED_TABLES}

    # Twice more: the fixture "migrated_engine" already ran the file once.
    run_seed()
    run_seed()

    assert row_counts(migrated_engine) == counts_before
    for name in SEEDED_TABLES:
        # Whole rows are compared, created_at and xmin included: a later run
        # must not touch a row at all, not even to write the same values again.
        assert all_rows(migrated_engine, name) == rows_before[name], name
