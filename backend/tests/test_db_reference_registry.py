"""Constraint tests for the reference and registry tables (specification 4.2 and 4.3).

"The specification" is docs/database_design.md. The seven tables are:

  locations, cameras, camera_regions, holiday_records, school_holiday_periods
  (section 4.2) and model_versions, historical_patterns (section 4.3).

Each test tries ONE rule of one table on the real PostgreSQL test database:
either a row the specification allows is accepted, or a row it forbids is
refused, and refused for the right reason.

How to read a test:

- The name is test_<table>_<rule>_<case>.
- "with expect_violation('ck_locations_crossing'):" (a fixture of conftest.py)
  means PostgreSQL must refuse the block and must name exactly that
  constraint. A test that only checked "some error was raised" would also pass
  when the row fails for an unrelated reason.
- Every forbidden row breaks one rule only, so there is no doubt which
  constraint PostgreSQL names. The one exception says so in its comment.
- The lists of allowed values are typed here from section 2 of the
  specification, not imported from app/models/vocab.py. The CHECK constraints
  are built from vocab.py, so a test that imported the same lists could not
  notice a wrong value in them.
- Rows come from tests/factories.py. Checkpoints and cameras are seeded, and
  the factories only fetch them; the few tests that need an extra checkpoint
  or camera build it with insert_location() and insert_camera() below.
  Everything a test writes is rolled back afterwards (fixture "db_session").

Rules of these tables that are NOT tested here, and why:

- Column types, lengths, constraint names and index names as such, and that
  locations.id and cameras.id have no hidden sequence:
  tests/test_models_metadata.py and tests/test_db_migration.py.
- The seeded rows themselves: tests/test_db_seed.py.
- That a foreign key refuses an unknown parent id: the task of this file is
  the delete rule of each foreign key.
- Foreign keys from other tables to these ones (traffic_images, traffic_records,
  wait_observations, throughput_observations, prediction_results): their own
  test files. The two from travel_plans and user_preferences are in
  tests/test_db_identity.py.
- Writer rules the database cannot check: a pattern row belongs to a
  historical_average version and to a checkpoint with cameras; each polygon
  coordinate lies between 0 and 1; on a tie the more congested class is
  stored; "only the flags change after registration" and the other "which
  columns may change" rules; the refusal of the activation script when the
  training windows differ. They are tested with the code that implements them.
- NaN in latitude and longitude: the specification's NaN rule names NUMERIC
  and REAL columns, and these are DOUBLE PRECISION.

Status: written without being run. The first "python -m pytest backend\\tests"
is its test.
"""

import itertools
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import JSON, delete, func, insert, null, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import (
    Camera,
    CameraRegion,
    HistoricalPattern,
    HolidayRecord,
    Location,
    ModelVersion,
    SchoolHolidayPeriod,
)
from tests.factories import (
    get_camera,
    get_location,
    make_camera_region,
    make_historical_pattern,
    make_holiday_record,
    make_model_version,
    make_school_holiday_period,
)

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

# The type of the "expect_violation" fixture: a function that returns a
# "with" block.
ExpectViolation = Callable[..., AbstractContextManager[None]]

# PostgreSQL error codes (SQLSTATE) used where no constraint name exists.
CHECK_VIOLATION: str = "23514"
NOT_NULL_VIOLATION: str = "23502"
# "cannot insert a non-DEFAULT value into column": an INSERT supplied its own
# value for a GENERATED ALWAYS AS IDENTITY column.
GENERATED_ALWAYS: str = "428C9"
# "there is no unique or exclusion constraint matching the ON CONFLICT
# specification": the ON CONFLICT clause does not describe any unique index.
NO_MATCHING_UNIQUE_INDEX: str = "42P10"
# A delete stopped by ON DELETE RESTRICT. PostgreSQL has two codes for a
# refused foreign key: 23001 (restrict_violation) and 23503
# (foreign_key_violation). Which of the two version 18 reports for RESTRICT
# could not be confirmed from its documentation, so both are accepted. The
# constraint NAME is always checked as well, and that is what proves the right
# foreign key stopped the delete.
RESTRICT_SQLSTATES: tuple[str, ...] = ("23001", "23503")

# Ids for extra checkpoints and cameras. The seed uses 1 to 4 and 1 to 6.
_extra_ids = itertools.count(1001)

# JSON values that are neither an array nor an object. JSON.NULL is the JSON
# value null, which is not the same as SQL NULL: a NOT NULL column accepts it,
# so only a CHECK on the JSON type can stop it.
JSON_NULL: Any = JSON.NULL


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def count_rows(session: Session, model: type[Any], *criteria: Any) -> int:
    """Return how many rows of one table match the conditions, asked from PostgreSQL itself."""
    statement = select(func.count()).select_from(model).where(*criteria)
    return session.execute(statement).scalar_one()


def insert_location(session: Session, **overrides: Any) -> Location:
    """Insert a checkpoint beside the four seeded ones and return it.

    The tests of the locations table need rows of their own, and a delete-rule
    test needs a parent with exactly ONE child: several tables refer to a
    seeded checkpoint, so PostgreSQL could name a different foreign key than
    the one under test. tests/factories.py has no function for this on purpose
    (the seeded rows are fetched, never created), so the row is built here.
    """
    number = next(_extra_ids)
    values: dict[str, Any] = {
        "id": number,
        "code": f"TEST_{number}",
        "name": f"Test checkpoint {number}",
        "country_code": "SG",
        "crossing": "CAUSEWAY",
        "latitude": 1.4,
        "longitude": 103.7,
        "has_camera_coverage": False,
    }
    values.update(overrides)
    row = Location(**values)
    session.add(row)
    session.flush()
    return row


def insert_camera(session: Session, **overrides: Any) -> Camera:
    """Insert a camera beside the six seeded ones (at Woodlands unless told otherwise)."""
    number = next(_extra_ids)
    values: dict[str, Any] = {
        "id": number,
        "source_camera_id": f"T{number}",
        "description": f"Test camera {number}",
        "latitude": 1.4,
        "longitude": 103.7,
    }
    values.update(overrides)
    if "location_id" not in values:
        values["location_id"] = get_location(session).id
    row = Camera(**values)
    session.add(row)
    session.flush()
    return row


def counts_with_most(level: str) -> dict[str, int]:
    """Return four class counts in which the given congestion level is the most frequent."""
    counts = {"low_count": 5, "moderate_count": 5, "high_count": 5, "severe_count": 5}
    counts[f"{level.lower()}_count"] = 30
    return counts


def version_flags(session: Session, version_id: int) -> tuple[bool, bool]:
    """Return (is_active, is_serving) of one model version as PostgreSQL has them now.

    The columns are selected, not read from a loaded object: the activation
    statements are plain SQL, which changes the table behind the ORM's back.
    """
    statement = select(ModelVersion.is_active, ModelVersion.is_serving).where(
        ModelVersion.id == version_id
    )
    row = session.execute(statement).one()
    return (row.is_active, row.is_serving)


def run_activation_script(session: Session, *, new: int, new_ha: int) -> int:
    """Run the five activation statements of specification section 4.3, in their order.

    "new" is the id of the forecaster version going into service and "new_ha"
    the id of the historical_average version of the same training run.
    Returns the number of rows the last statement changed; the script must
    roll back unless that is exactly one.
    """
    session.execute(text("UPDATE model_versions SET is_serving = false WHERE is_serving"))

    session.execute(
        text(
            "UPDATE model_versions SET is_active = false"
            " WHERE model_type = 'historical_average' AND is_active AND id <> :new_ha"
        ),
        {"new_ha": new_ha},
    )
    session.execute(
        text("UPDATE model_versions SET is_active = true WHERE id = :new_ha"),
        {"new_ha": new_ha},
    )

    session.execute(
        text(
            "UPDATE model_versions SET is_active = false"
            " WHERE is_active AND id <> :new"
            " AND model_type = (SELECT model_type FROM model_versions WHERE id = :new)"
        ),
        {"new": new},
    )
    result = session.execute(
        text("UPDATE model_versions SET is_active = true, is_serving = true WHERE id = :new"),
        {"new": new},
    )
    return result.rowcount


def swap_active_version(session: Session, *, new: int) -> int:
    """Swap the active version of one model type only, without touching is_serving.

    This is what the specification prescribes for a detector: the old row of
    the same type is cleared first, then the new row is set.
    """
    session.execute(
        text(
            "UPDATE model_versions SET is_active = false"
            " WHERE is_active AND id <> :new"
            " AND model_type = (SELECT model_type FROM model_versions WHERE id = :new)"
        ),
        {"new": new},
    )
    result = session.execute(
        text("UPDATE model_versions SET is_active = true WHERE id = :new"),
        {"new": new},
    )
    return result.rowcount


def register_version(session: Session, model_type: str, version: str) -> int | None:
    """Register a model version the way section 4.3 words it; None means "already there".

    INSERT ... ON CONFLICT (model_type, version) DO NOTHING RETURNING id.
    """
    table = ModelVersion.__table__
    statement = (
        pg_insert(table)
        .values(
            model_type=model_type,
            version=version,
            artifact_path=f"{model_type}/{version}",
            framework="none",
            training_data_source="real",
        )
        .on_conflict_do_nothing(index_elements=["model_type", "version"])
        .returning(table.c.id)
    )
    return session.execute(statement).scalar_one_or_none()


# =====================================================================
# locations
# =====================================================================
@pytest.mark.parametrize("country_code", ["SG", "MY"])
def test_locations_country_code_listed_value_accepted(
    db_session: Session, country_code: str
) -> None:
    location = insert_location(db_session, country_code=country_code)

    assert location.country_code == country_code


def test_locations_country_code_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_locations_country_code"):
        insert_location(db_session, country_code="TH")


@pytest.mark.parametrize("crossing", ["CAUSEWAY", "SECOND_LINK"])
def test_locations_crossing_listed_value_accepted(db_session: Session, crossing: str) -> None:
    location = insert_location(db_session, crossing=crossing)

    assert location.crossing == crossing


def test_locations_crossing_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_locations_crossing"):
        insert_location(db_session, crossing="THIRD_LINK")


@pytest.mark.parametrize("latitude", [-90.0, 1.4, 90.0])
def test_locations_latitude_range_value_inside_accepted(
    db_session: Session, latitude: float
) -> None:
    location = insert_location(db_session, latitude=latitude)

    assert location.latitude == latitude


@pytest.mark.parametrize("latitude", [-90.5, 90.5])
def test_locations_latitude_range_value_outside_refused(
    db_session: Session, expect_violation: ExpectViolation, latitude: float
) -> None:
    with expect_violation("ck_locations_latitude_range"):
        insert_location(db_session, latitude=latitude)


@pytest.mark.parametrize("longitude", [-180.0, 103.7, 180.0])
def test_locations_longitude_range_value_inside_accepted(
    db_session: Session, longitude: float
) -> None:
    location = insert_location(db_session, longitude=longitude)

    assert location.longitude == longitude


@pytest.mark.parametrize("longitude", [-180.5, 180.5])
def test_locations_longitude_range_value_outside_refused(
    db_session: Session, expect_violation: ExpectViolation, longitude: float
) -> None:
    with expect_violation("ck_locations_longitude_range"):
        insert_location(db_session, longitude=longitude)


def test_locations_code_seeded_code_twice_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("uq_locations_code"):
        insert_location(db_session, code="WOODLANDS")


def test_locations_code_new_code_accepted(db_session: Session) -> None:
    location = insert_location(db_session, code="TEST_NEW_CODE")

    assert count_rows(db_session, Location, Location.code == "TEST_NEW_CODE") == 1
    assert location.created_at is not None


def test_locations_not_self_paired_own_id_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    own_id = next(_extra_ids)

    with expect_violation("ck_locations_not_self_paired"):
        insert_location(db_session, id=own_id, paired_location_id=own_id)


def test_locations_not_self_paired_other_checkpoint_or_null_accepted(
    db_session: Session,
) -> None:
    unpaired = insert_location(db_session)
    paired = insert_location(db_session, paired_location_id=unpaired.id)

    assert unpaired.paired_location_id is None
    assert paired.paired_location_id == unpaired.id


def test_locations_paired_location_id_second_checkpoint_with_same_partner_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    partner_id = insert_location(db_session).id
    insert_location(db_session, paired_location_id=partner_id)

    # The pairing is one-to-one: two checkpoints cannot name the same partner.
    with expect_violation("uq_locations_paired_location_id"):
        insert_location(db_session, paired_location_id=partner_id)


def test_locations_paired_location_id_seeded_partner_is_taken(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # JB_CIQ is seeded as the checkpoint paired with WOODLANDS.
    woodlands_id = get_location(db_session, "WOODLANDS").id

    with expect_violation("uq_locations_paired_location_id"):
        insert_location(db_session, paired_location_id=woodlands_id)


def test_locations_paired_location_id_unpaired_checkpoints_do_not_collide(
    db_session: Session,
) -> None:
    # NULL values are distinct in a unique constraint.
    first = insert_location(db_session)
    second = insert_location(db_session)

    assert first.paired_location_id is None
    assert second.paired_location_id is None


def test_locations_paired_location_id_pairing_both_ways_accepted(db_session: Session) -> None:
    first_id = insert_location(db_session).id
    second_id = insert_location(db_session, paired_location_id=first_id).id

    # The second half of the pair is written by a later UPDATE, the way
    # seed.sql does it: the rows first, the pairing afterwards.
    db_session.execute(
        update(Location).where(Location.id == first_id).values(paired_location_id=second_id)
    )

    statement = select(Location.id, Location.paired_location_id).where(
        Location.id.in_([first_id, second_id])
    )
    pairs = {row.id: row.paired_location_id for row in db_session.execute(statement)}
    assert pairs == {first_id: second_id, second_id: first_id}


def test_locations_paired_location_delete_refused_while_a_checkpoint_is_paired_with_it(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    partner_id = insert_location(db_session).id
    insert_location(db_session, paired_location_id=partner_id)

    with expect_violation("fk_locations_paired_location_id_locations", sqlstate=RESTRICT_SQLSTATES):
        db_session.execute(delete(Location).where(Location.id == partner_id))


def test_locations_delete_of_a_checkpoint_nothing_refers_to_accepted(
    db_session: Session,
) -> None:
    location_id = insert_location(db_session).id

    result = db_session.execute(delete(Location).where(Location.id == location_id))

    assert result.rowcount == 1
    assert count_rows(db_session, Location, Location.id == location_id) == 0


# =====================================================================
# cameras
# =====================================================================
@pytest.mark.parametrize("latitude", [-90.0, 1.4, 90.0])
def test_cameras_latitude_range_value_inside_accepted(db_session: Session, latitude: float) -> None:
    camera = insert_camera(db_session, latitude=latitude)

    assert camera.latitude == latitude


@pytest.mark.parametrize("latitude", [-90.5, 90.5])
def test_cameras_latitude_range_value_outside_refused(
    db_session: Session, expect_violation: ExpectViolation, latitude: float
) -> None:
    with expect_violation("ck_cameras_latitude_range"):
        insert_camera(db_session, latitude=latitude)


@pytest.mark.parametrize("longitude", [-180.0, 103.7, 180.0])
def test_cameras_longitude_range_value_inside_accepted(
    db_session: Session, longitude: float
) -> None:
    camera = insert_camera(db_session, longitude=longitude)

    assert camera.longitude == longitude


@pytest.mark.parametrize("longitude", [-180.5, 180.5])
def test_cameras_longitude_range_value_outside_refused(
    db_session: Session, expect_violation: ExpectViolation, longitude: float
) -> None:
    with expect_violation("ck_cameras_longitude_range"):
        insert_camera(db_session, longitude=longitude)


def test_cameras_source_camera_id_seeded_id_twice_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("uq_cameras_source_camera_id"):
        insert_camera(db_session, source_camera_id="2701")


def test_cameras_source_camera_id_new_id_accepted(db_session: Session) -> None:
    camera = insert_camera(db_session, source_camera_id="T9999")

    assert count_rows(db_session, Camera, Camera.source_camera_id == "T9999") == 1
    # is_active was not given: a camera is active unless someone says otherwise.
    assert camera.is_active is True


def test_cameras_location_delete_refused_while_the_checkpoint_has_cameras(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A checkpoint of its own, so the camera is the only row that refers to it.
    location_id = insert_location(db_session).id
    insert_camera(db_session, location_id=location_id)

    with expect_violation("fk_cameras_location_id_locations", sqlstate=RESTRICT_SQLSTATES):
        db_session.execute(delete(Location).where(Location.id == location_id))


def test_cameras_location_delete_accepted_once_the_cameras_are_gone(db_session: Session) -> None:
    location_id = insert_location(db_session).id
    camera_id = insert_camera(db_session, location_id=location_id).id

    db_session.execute(delete(Camera).where(Camera.id == camera_id))
    db_session.execute(delete(Location).where(Location.id == location_id))

    assert count_rows(db_session, Location, Location.id == location_id) == 0


# =====================================================================
# camera_regions
# =====================================================================
def test_camera_regions_default_factory_row_accepted(db_session: Session) -> None:
    region = make_camera_region(db_session)

    assert region.id is not None
    # A new region is in use at once, but it is not confirmed by a person yet.
    assert region.is_active is True
    assert region.is_confirmed is False


@pytest.mark.parametrize("direction", ["SG_TO_MY", "MY_TO_SG"])
def test_camera_regions_direction_listed_value_accepted(
    db_session: Session, direction: str
) -> None:
    region = make_camera_region(db_session, direction=direction)

    assert region.direction == direction


def test_camera_regions_direction_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_camera_regions_direction"):
        make_camera_region(db_session, direction="SG_TO_SG")


@pytest.mark.parametrize(
    "polygon",
    [
        pytest.param([[0.1, 0.1], [0.9, 0.1], [0.5, 0.9]], id="3-points"),
        pytest.param([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]], id="4-points"),
    ],
)
def test_camera_regions_polygon_shape_three_or_more_points_accepted(
    db_session: Session, polygon: list[list[float]]
) -> None:
    region = make_camera_region(db_session, polygon=polygon)

    assert region.polygon == polygon


@pytest.mark.parametrize(
    "polygon",
    [
        pytest.param([], id="empty-array"),
        pytest.param([[0.1, 0.1], [0.9, 0.9]], id="2-points"),
        pytest.param({"points": [[0.1, 0.1], [0.9, 0.1], [0.5, 0.9]]}, id="object"),
        pytest.param("a polygon", id="string"),
        pytest.param(JSON_NULL, id="json-null"),
    ],
)
def test_camera_regions_polygon_shape_other_json_value_refused(
    db_session: Session, expect_violation: ExpectViolation, polygon: Any
) -> None:
    # Fewer than three points enclose no area, and the area is the
    # denominator of the density calculation.
    with expect_violation("ck_camera_regions_polygon_shape"):
        make_camera_region(db_session, polygon=polygon)


def test_camera_regions_lane_axis_shape_two_points_accepted(db_session: Session) -> None:
    lane_axis = [[0.5, 0.2], [0.5, 0.8]]

    region = make_camera_region(db_session, lane_axis=lane_axis)

    assert region.lane_axis == lane_axis


@pytest.mark.parametrize(
    "lane_axis",
    [
        pytest.param([[0.5, 0.2]], id="1-point"),
        pytest.param([[0.5, 0.2], [0.5, 0.5], [0.5, 0.8]], id="3-points"),
        pytest.param({"from": [0.5, 0.2], "to": [0.5, 0.8]}, id="object"),
        pytest.param(JSON_NULL, id="json-null"),
    ],
)
def test_camera_regions_lane_axis_shape_other_json_value_refused(
    db_session: Session, expect_violation: ExpectViolation, lane_axis: Any
) -> None:
    # The axis is exactly two points: upstream first, then downstream.
    with expect_violation("ck_camera_regions_lane_axis_shape"):
        make_camera_region(db_session, lane_axis=lane_axis)


@pytest.mark.parametrize("column", ["polygon", "lane_axis"])
def test_camera_regions_json_column_python_none_refused_as_sql_null(
    db_session: Session, expect_violation: ExpectViolation, column: str
) -> None:
    # Both columns are JSONB(none_as_null=True) with no default, so Python
    # None reaches PostgreSQL as SQL NULL and NOT NULL refuses it.
    with expect_violation(sqlstate=NOT_NULL_VIOLATION):
        make_camera_region(db_session, **{column: None})


def test_camera_regions_active_name_two_active_rows_with_one_name_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    camera_id = get_camera(db_session).id
    make_camera_region(db_session, camera_id=camera_id, name="left_carriageway")

    with expect_violation("uq_camera_regions_active_name"):
        make_camera_region(db_session, camera_id=camera_id, name="left_carriageway")


def test_camera_regions_active_name_two_inactive_rows_with_one_name_accepted(
    db_session: Session,
) -> None:
    camera_id = get_camera(db_session).id

    # The unique index covers only the rows WHERE is_active, so retired
    # regions may share a name.
    make_camera_region(db_session, camera_id=camera_id, name="left_carriageway", is_active=False)
    make_camera_region(db_session, camera_id=camera_id, name="left_carriageway", is_active=False)

    same_name = count_rows(
        db_session,
        CameraRegion,
        CameraRegion.camera_id == camera_id,
        CameraRegion.name == "left_carriageway",
    )
    assert same_name == 2


def test_camera_regions_active_name_same_name_on_another_camera_accepted(
    db_session: Session,
) -> None:
    first = make_camera_region(
        db_session, camera_id=get_camera(db_session, "2701").id, name="left_carriageway"
    )
    second = make_camera_region(
        db_session, camera_id=get_camera(db_session, "4703").id, name="left_carriageway"
    )

    assert first.camera_id != second.camera_id


def test_camera_regions_active_name_replacement_row_reuses_the_name(db_session: Session) -> None:
    camera_id = get_camera(db_session).id
    old_id = make_camera_region(db_session, camera_id=camera_id, name="left_carriageway").id

    # How a wrong polygon is corrected: the old row is switched off and a
    # new row with the same name is inserted. The old row is never edited.
    db_session.execute(
        update(CameraRegion).where(CameraRegion.id == old_id).values(is_active=False)
    )
    new_id = make_camera_region(db_session, camera_id=camera_id, name="left_carriageway").id

    assert new_id != old_id
    active = count_rows(
        db_session,
        CameraRegion,
        CameraRegion.camera_id == camera_id,
        CameraRegion.name == "left_carriageway",
        CameraRegion.is_active,
    )
    assert active == 1


def test_camera_regions_active_name_reactivating_the_replaced_row_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    camera_id = get_camera(db_session).id
    old_id = make_camera_region(
        db_session, camera_id=camera_id, name="left_carriageway", is_active=False
    ).id
    make_camera_region(db_session, camera_id=camera_id, name="left_carriageway")

    with expect_violation("uq_camera_regions_active_name"):
        db_session.execute(
            update(CameraRegion).where(CameraRegion.id == old_id).values(is_active=True)
        )


def test_camera_regions_active_name_on_conflict_with_the_index_condition_skips_a_duplicate(
    db_session: Session,
) -> None:
    camera_id = get_camera(db_session).id
    existing = make_camera_region(db_session, camera_id=camera_id, name="left_carriageway")
    table = CameraRegion.__table__

    # ON CONFLICT (camera_id, name) WHERE is_active DO NOTHING: the form the
    # specification requires for an insert against the partial index.
    statement = (
        pg_insert(table)
        .values(
            camera_id=camera_id,
            name="left_carriageway",
            location_id=existing.location_id,
            direction=existing.direction,
            polygon=existing.polygon,
            lane_axis=existing.lane_axis,
        )
        .on_conflict_do_nothing(index_elements=["camera_id", "name"], index_where=text("is_active"))
        .returning(table.c.id)
    )
    inserted_id = db_session.execute(statement).scalar_one_or_none()

    assert inserted_id is None
    same_name = count_rows(
        db_session,
        CameraRegion,
        CameraRegion.camera_id == camera_id,
        CameraRegion.name == "left_carriageway",
    )
    assert same_name == 1


def test_camera_regions_active_name_on_conflict_without_the_index_condition_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    camera_id = get_camera(db_session).id
    location_id = get_location(db_session).id
    table = CameraRegion.__table__

    # Without "WHERE is_active" PostgreSQL finds no unique index that fits
    # ON CONFLICT (camera_id, name): the only one is partial.
    statement = (
        pg_insert(table)
        .values(
            camera_id=camera_id,
            name="left_carriageway",
            location_id=location_id,
            direction="SG_TO_MY",
            polygon=[[0.1, 0.1], [0.9, 0.1], [0.5, 0.9]],
            lane_axis=[[0.5, 0.2], [0.5, 0.8]],
        )
        .on_conflict_do_nothing(index_elements=["camera_id", "name"])
    )
    with expect_violation(sqlstate=NO_MATCHING_UNIQUE_INDEX):
        db_session.execute(statement)


def test_camera_regions_camera_delete_refused_while_the_camera_has_regions(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A camera of its own, so the region is the only row that refers to it.
    camera_id = insert_camera(db_session).id
    make_camera_region(db_session, camera_id=camera_id)

    with expect_violation("fk_camera_regions_camera_id_cameras", sqlstate=RESTRICT_SQLSTATES):
        db_session.execute(delete(Camera).where(Camera.id == camera_id))


def test_camera_regions_location_delete_refused_while_a_region_names_the_checkpoint(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # The region is drawn on a seeded camera but is evidence for a checkpoint
    # of its own, so the region is the only row that refers to that checkpoint.
    location_id = insert_location(db_session).id
    make_camera_region(db_session, location_id=location_id)

    with expect_violation("fk_camera_regions_location_id_locations", sqlstate=RESTRICT_SQLSTATES):
        db_session.execute(delete(Location).where(Location.id == location_id))


def test_camera_regions_parents_can_be_deleted_once_the_region_is_gone(
    db_session: Session,
) -> None:
    location_id = insert_location(db_session).id
    camera_id = insert_camera(db_session).id
    region_id = make_camera_region(db_session, camera_id=camera_id, location_id=location_id).id

    db_session.execute(delete(CameraRegion).where(CameraRegion.id == region_id))
    db_session.execute(delete(Camera).where(Camera.id == camera_id))
    db_session.execute(delete(Location).where(Location.id == location_id))

    assert count_rows(db_session, Camera, Camera.id == camera_id) == 0
    assert count_rows(db_session, Location, Location.id == location_id) == 0


# =====================================================================
# holiday_records
# =====================================================================
@pytest.mark.parametrize("country_code", ["SG", "MY"])
def test_holiday_records_country_code_listed_value_accepted(
    db_session: Session, country_code: str
) -> None:
    holiday = make_holiday_record(db_session, country_code=country_code)

    assert holiday.country_code == country_code


def test_holiday_records_country_code_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_holiday_records_country_code"):
        make_holiday_record(db_session, country_code="TH")


@pytest.mark.parametrize(
    "source", ["nager_date", "holidays_library", "manual", "sunday_in_lieu_rule"]
)
def test_holiday_records_source_listed_value_accepted(db_session: Session, source: str) -> None:
    # A hand-typed row must say where it comes from; the other sources need no note.
    notes = "Official gazette, checked 12 November 2026." if source == "manual" else None

    holiday = make_holiday_record(db_session, source=source, notes=notes)

    assert holiday.source == source


def test_holiday_records_source_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_holiday_records_source"):
        make_holiday_record(db_session, source="wikipedia")


def test_holiday_records_subdivision_codes_default_is_an_empty_array(db_session: Session) -> None:
    holiday = make_holiday_record(db_session)

    assert holiday.subdivision_codes == []


def test_holiday_records_subdivision_codes_array_of_codes_accepted(db_session: Session) -> None:
    # A Johor-only holiday: not nationwide, and the state is listed.
    holiday = make_holiday_record(
        db_session,
        country_code="MY",
        is_nationwide=False,
        subdivision_codes=["MY-01"],
        source="holidays_library",
    )

    assert holiday.subdivision_codes == ["MY-01"]


@pytest.mark.parametrize(
    "subdivision_codes",
    [
        pytest.param({"MY-01": True}, id="object"),
        pytest.param("MY-01", id="string"),
        pytest.param(JSON_NULL, id="json-null"),
    ],
)
def test_holiday_records_subdivision_codes_array_other_json_value_refused(
    db_session: Session, expect_violation: ExpectViolation, subdivision_codes: Any
) -> None:
    with expect_violation("ck_holiday_records_subdivision_codes_array"):
        make_holiday_record(db_session, subdivision_codes=subdivision_codes)


def test_holiday_records_same_country_date_and_name_twice_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    make_holiday_record(
        db_session, country_code="SG", holiday_date=date(2027, 1, 1), name="New Year's Day"
    )

    with expect_violation("uq_holiday_records_country_code_holiday_date_name"):
        make_holiday_record(
            db_session, country_code="SG", holiday_date=date(2027, 1, 1), name="New Year's Day"
        )


@pytest.mark.parametrize(
    "difference",
    [
        pytest.param({"country_code": "MY"}, id="other-country"),
        pytest.param({"holiday_date": date(2028, 1, 1)}, id="other-date"),
        pytest.param({"name": "Another holiday"}, id="other-name"),
    ],
)
def test_holiday_records_row_that_differs_in_one_key_column_accepted(
    db_session: Session, difference: dict[str, Any]
) -> None:
    key = {"country_code": "SG", "holiday_date": date(2027, 1, 1), "name": "New Year's Day"}
    make_holiday_record(db_session, **key)

    make_holiday_record(db_session, **{**key, **difference})

    # The two dates used above; no other row of this test has them.
    stored = count_rows(
        db_session,
        HolidayRecord,
        HolidayRecord.holiday_date.in_([date(2027, 1, 1), date(2028, 1, 1)]),
    )
    assert stored == 2


def test_holiday_records_void_row_still_blocks_a_second_row_for_the_date(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    key = {"country_code": "SG", "holiday_date": date(2027, 5, 31), "name": "Vesak Day"}
    make_holiday_record(
        db_session, **key, is_void=True, notes="Wrong date; official list checked 12 Nov 2026."
    )

    # This is why a wrong fetched row is kept and marked void, not deleted:
    # it keeps its place, so the daily sync cannot insert the same row again.
    with expect_violation("uq_holiday_records_country_code_holiday_date_name"):
        make_holiday_record(db_session, **key)


def test_holiday_records_notes_required_fetched_row_without_notes_accepted(
    db_session: Session,
) -> None:
    holiday = make_holiday_record(db_session, source="nager_date", notes=None)

    assert holiday.notes is None
    assert holiday.is_void is False


def test_holiday_records_notes_required_manual_row_without_notes_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_holiday_records_notes_required"):
        make_holiday_record(db_session, source="manual", notes=None)


def test_holiday_records_notes_required_manual_row_with_notes_accepted(
    db_session: Session,
) -> None:
    holiday = make_holiday_record(
        db_session, source="manual", notes="Official list of the ministry, checked 12 Nov 2026."
    )

    assert holiday.source == "manual"


def test_holiday_records_notes_required_void_row_without_notes_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_holiday_records_notes_required"):
        make_holiday_record(db_session, source="nager_date", is_void=True, notes=None)


def test_holiday_records_notes_required_marking_void_without_notes_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    holiday_id = make_holiday_record(db_session).id

    with expect_violation("ck_holiday_records_notes_required"):
        db_session.execute(
            update(HolidayRecord).where(HolidayRecord.id == holiday_id).values(is_void=True)
        )


def test_holiday_records_notes_required_marking_void_with_notes_accepted(
    db_session: Session,
) -> None:
    holiday_id = make_holiday_record(db_session).id

    # The correction of a wrong fetched date: only is_void and notes change.
    db_session.execute(
        update(HolidayRecord)
        .where(HolidayRecord.id == holiday_id)
        .values(is_void=True, notes="Not a holiday; official list checked 12 Nov 2026.")
    )

    row = db_session.execute(
        select(HolidayRecord.is_void, HolidayRecord.notes).where(HolidayRecord.id == holiday_id)
    ).one()
    assert row.is_void is True
    assert row.notes is not None


# =====================================================================
# school_holiday_periods
# =====================================================================
@pytest.mark.parametrize("country_code", ["SG", "MY"])
def test_school_holiday_periods_country_code_listed_value_accepted(
    db_session: Session, country_code: str
) -> None:
    period = make_school_holiday_period(db_session, country_code=country_code)

    assert period.country_code == country_code


def test_school_holiday_periods_country_code_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_school_holiday_periods_country_code"):
        make_school_holiday_period(db_session, country_code="TH")


def test_school_holiday_periods_subdivision_code_defaults_to_the_empty_string(
    db_session: Session,
) -> None:
    # A country-wide row stores '' and not NULL (see the duplicate test below).
    period = make_school_holiday_period(db_session)

    assert period.subdivision_code == ""


def test_school_holiday_periods_subdivision_code_null_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # null() forces a real SQL NULL; plain None would leave the column out of
    # the INSERT and the default '' would be used.
    with expect_violation(sqlstate=NOT_NULL_VIOLATION):
        make_school_holiday_period(db_session, subdivision_code=null())


@pytest.mark.parametrize(
    ("country_code", "subdivision_code"),
    [
        pytest.param("SG", "", id="SG-country-wide"),
        pytest.param("MY", "", id="MY-country-wide"),
        pytest.param("MY", "MY-01", id="MY-Johor"),
        pytest.param("SG", "SG-01", id="SG-district"),
    ],
)
def test_school_holiday_periods_subdivision_prefix_matching_code_accepted(
    db_session: Session, country_code: str, subdivision_code: str
) -> None:
    period = make_school_holiday_period(
        db_session, country_code=country_code, subdivision_code=subdivision_code
    )

    assert period.subdivision_code == subdivision_code


@pytest.mark.parametrize(
    ("country_code", "subdivision_code"),
    [
        pytest.param("SG", "MY-01", id="other-country-in-SG"),
        pytest.param("MY", "SG-01", id="other-country-in-MY"),
        pytest.param("MY", "JOHOR", id="no-country-prefix"),
        pytest.param("MY", "MY01", id="no-hyphen"),
        pytest.param("MY", "my-01", id="lower-case"),
    ],
)
def test_school_holiday_periods_subdivision_prefix_other_code_refused(
    db_session: Session,
    expect_violation: ExpectViolation,
    country_code: str,
    subdivision_code: str,
) -> None:
    # A subdivision code must begin with its own country and a hyphen.
    with expect_violation("ck_school_holiday_periods_subdivision_prefix"):
        make_school_holiday_period(
            db_session, country_code=country_code, subdivision_code=subdivision_code
        )


def test_school_holiday_periods_date_order_one_day_period_accepted(db_session: Session) -> None:
    # Both dates are inclusive, so a one-day holiday has the same date twice.
    day = date(2027, 7, 5)

    period = make_school_holiday_period(db_session, start_date=day, end_date=day)

    assert period.end_date == period.start_date


def test_school_holiday_periods_date_order_end_before_start_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_school_holiday_periods_date_order"):
        make_school_holiday_period(
            db_session, start_date=date(2027, 7, 5), end_date=date(2027, 7, 4)
        )


def test_school_holiday_periods_period_same_country_wide_period_twice_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    key = {"country_code": "SG", "name": "June holidays", "start_date": date(2027, 5, 29)}
    make_school_holiday_period(db_session, **key)

    # Both rows have subdivision_code '' (the default). With NULL in its
    # place the two rows would count as different and both would be stored.
    with expect_violation("uq_school_holiday_periods_period"):
        make_school_holiday_period(db_session, **key)


def test_school_holiday_periods_period_same_state_period_twice_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    key = {
        "country_code": "MY",
        "subdivision_code": "MY-01",
        "name": "Cuti penggal 1",
        "start_date": date(2027, 3, 19),
    }
    make_school_holiday_period(db_session, **key)

    with expect_violation("uq_school_holiday_periods_period"):
        make_school_holiday_period(db_session, **key)


@pytest.mark.parametrize(
    "difference",
    [
        pytest.param({"country_code": "SG", "subdivision_code": ""}, id="other-country"),
        pytest.param({"subdivision_code": "MY-01"}, id="other-subdivision"),
        pytest.param({"name": "Cuti penggal 2"}, id="other-name"),
        pytest.param({"start_date": date(2027, 5, 28)}, id="other-start-date"),
    ],
)
def test_school_holiday_periods_period_that_differs_in_one_key_column_accepted(
    db_session: Session, difference: dict[str, Any]
) -> None:
    key = {
        "country_code": "MY",
        "subdivision_code": "",
        "name": "Cuti penggal 1",
        "start_date": date(2027, 3, 19),
    }
    make_school_holiday_period(db_session, **key)

    make_school_holiday_period(db_session, **{**key, **difference})

    # The two start dates used above; no other row of this test has them.
    stored = count_rows(
        db_session,
        SchoolHolidayPeriod,
        SchoolHolidayPeriod.start_date.in_([date(2027, 3, 19), date(2027, 5, 28)]),
    )
    assert stored == 2


# =====================================================================
# model_versions: value lists, window, JSON columns
# =====================================================================
def test_model_versions_registered_row_has_both_flags_off_and_empty_json(
    db_session: Session,
) -> None:
    # make_model_version() names neither flag and neither JSON column, so
    # all four values come from the table's defaults.
    version = make_model_version(db_session)

    assert version.is_active is False
    assert version.is_serving is False
    assert version.metrics == {}
    assert version.hyperparameters == {}


@pytest.mark.parametrize(
    "model_type",
    ["detector", "historical_average", "random_forest", "lstm", "paired_estimate", "littles_law"],
)
def test_model_versions_model_type_listed_value_accepted(
    db_session: Session, model_type: str
) -> None:
    version = make_model_version(db_session, model_type=model_type)

    assert version.model_type == model_type


@pytest.mark.parametrize("model_type", ["calibration", "persistence"])
def test_model_versions_model_type_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation, model_type: str
) -> None:
    # Both are deliberately not model types: calibration is part of a
    # forecaster version, and persistence is only a reported baseline.
    with expect_violation("ck_model_versions_model_type"):
        make_model_version(db_session, model_type=model_type)


@pytest.mark.parametrize("framework", ["ultralytics", "onnxruntime", "pytorch", "sklearn", "none"])
def test_model_versions_framework_listed_value_accepted(
    db_session: Session, framework: str
) -> None:
    version = make_model_version(db_session, framework=framework)

    assert version.framework == framework


def test_model_versions_framework_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_model_versions_framework"):
        make_model_version(db_session, framework="tensorflow")


@pytest.mark.parametrize("training_data_source", ["real", "synthetic"])
def test_model_versions_training_data_source_listed_value_accepted(
    db_session: Session, training_data_source: str
) -> None:
    version = make_model_version(db_session, training_data_source=training_data_source)

    assert version.training_data_source == training_data_source


def test_model_versions_training_data_source_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # "mixed" was a value in earlier drafts and is removed everywhere.
    with expect_violation("ck_model_versions_training_data_source"):
        make_model_version(db_session, training_data_source="mixed")


def test_model_versions_training_data_source_has_no_default(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A writer that forgets the provenance marker must fail, not store "real".
    with expect_violation(sqlstate=NOT_NULL_VIOLATION):
        make_model_version(db_session, training_data_source=None)


WINDOW_START: datetime = datetime(2026, 6, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    "window",
    [
        pytest.param({}, id="no-window"),
        pytest.param({"training_data_start": WINDOW_START}, id="start-only"),
        pytest.param({"training_data_end": WINDOW_START}, id="end-only"),
        pytest.param(
            {"training_data_start": WINDOW_START, "training_data_end": WINDOW_START},
            id="end-equals-start",
        ),
        pytest.param(
            {
                "training_data_start": WINDOW_START,
                "training_data_end": WINDOW_START + timedelta(days=90),
            },
            id="end-after-start",
        ),
    ],
)
def test_model_versions_training_window_in_order_or_open_accepted(
    db_session: Session, window: dict[str, datetime]
) -> None:
    version = make_model_version(db_session, **window)

    assert version.id is not None


def test_model_versions_training_window_end_before_start_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_model_versions_training_window"):
        make_model_version(
            db_session,
            training_data_start=WINDOW_START,
            training_data_end=WINDOW_START - timedelta(seconds=1),
        )


NOT_A_JSON_OBJECT = [
    pytest.param(["a", "list"], id="list"),
    pytest.param("a string", id="string"),
    pytest.param(JSON_NULL, id="json-null"),
]


@pytest.mark.parametrize("column", ["metrics", "hyperparameters"])
def test_model_versions_json_column_any_object_accepted(db_session: Session, column: str) -> None:
    # The database checks only that the value is a JSON object, not its keys.
    value = {"any_key": {"nested": [1, 2, 3]}, "another": "text"}

    version = make_model_version(db_session, **{column: value})

    assert getattr(version, column) == value


@pytest.mark.parametrize("value", NOT_A_JSON_OBJECT)
def test_model_versions_metrics_object_other_json_value_refused(
    db_session: Session, expect_violation: ExpectViolation, value: Any
) -> None:
    with expect_violation("ck_model_versions_metrics_object"):
        make_model_version(db_session, metrics=value)


@pytest.mark.parametrize("value", NOT_A_JSON_OBJECT)
def test_model_versions_hyperparameters_object_other_json_value_refused(
    db_session: Session, expect_violation: ExpectViolation, value: Any
) -> None:
    with expect_violation("ck_model_versions_hyperparameters_object"):
        make_model_version(db_session, hyperparameters=value)


@pytest.mark.parametrize("column", ["metrics", "hyperparameters"])
def test_model_versions_json_column_python_none_refused_as_sql_null(
    db_session: Session, expect_violation: ExpectViolation, column: str
) -> None:
    # A plain INSERT statement that names the column and gives it None. The
    # column is JSONB(none_as_null=True), so None is sent as SQL NULL and
    # NOT NULL refuses it. Without that setting None would arrive as the JSON
    # value null. (The ORM constructor is not used here: it leaves a None
    # value out of the INSERT when the column has a default.)
    values: dict[str, Any] = {
        "model_type": "detector",
        "version": "none-in-a-json-column",
        "artifact_path": "detector/none-in-a-json-column",
        "framework": "ultralytics",
        "training_data_source": "real",
        column: None,
    }

    with expect_violation(sqlstate=NOT_NULL_VIOLATION):
        db_session.execute(insert(ModelVersion.__table__).values(**values))


# =====================================================================
# model_versions: unique (model_type, version) and registration
# =====================================================================
def test_model_versions_type_version_same_pair_twice_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    make_model_version(db_session, model_type="lstm", version="2026.11-a")

    with expect_violation("uq_model_versions_type_version"):
        make_model_version(db_session, model_type="lstm", version="2026.11-a")


def test_model_versions_type_version_same_version_text_for_other_type_accepted(
    db_session: Session,
) -> None:
    make_model_version(db_session, model_type="lstm", version="2026.11-a")
    make_model_version(db_session, model_type="random_forest", version="2026.11-a")
    make_model_version(db_session, model_type="lstm", version="2026.11-b")

    assert count_rows(db_session, ModelVersion, ModelVersion.version == "2026.11-a") == 2
    assert count_rows(db_session, ModelVersion, ModelVersion.model_type == "lstm") == 2


def test_model_versions_type_version_registering_again_returns_no_id(db_session: Session) -> None:
    first_id = register_version(db_session, "historical_average", "2026.11-a")
    second_id = register_version(db_session, "historical_average", "2026.11-a")

    # No id the second time means "already registered": the script then
    # writes nothing else and stops.
    assert first_id is not None
    assert second_id is None
    registered = count_rows(
        db_session,
        ModelVersion,
        ModelVersion.model_type == "historical_average",
        ModelVersion.version == "2026.11-a",
    )
    assert registered == 1


# =====================================================================
# model_versions: the two flags
# =====================================================================
def test_model_versions_active_per_type_second_active_version_of_a_type_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    make_model_version(db_session, model_type="detector", is_active=True)

    with expect_violation("uq_model_versions_active_per_type"):
        make_model_version(db_session, model_type="detector", is_active=True)


def test_model_versions_active_per_type_one_active_version_per_type_accepted(
    db_session: Session,
) -> None:
    make_model_version(db_session, model_type="detector", is_active=True)
    make_model_version(db_session, model_type="lstm", is_active=True)
    make_model_version(db_session, model_type="historical_average", is_active=True)

    assert count_rows(db_session, ModelVersion, ModelVersion.is_active) == 3


def test_model_versions_active_per_type_inactive_versions_do_not_count(
    db_session: Session,
) -> None:
    # The unique index covers only the rows WHERE is_active.
    make_model_version(db_session, model_type="detector", is_active=False)
    make_model_version(db_session, model_type="detector", is_active=False)
    make_model_version(db_session, model_type="detector", is_active=True)

    assert count_rows(db_session, ModelVersion, ModelVersion.model_type == "detector") == 3


@pytest.mark.parametrize("model_type", ["historical_average", "random_forest", "lstm"])
def test_model_versions_serving_is_forecaster_forecaster_type_accepted(
    db_session: Session, model_type: str
) -> None:
    version = make_model_version(db_session, model_type=model_type, is_active=True, is_serving=True)

    assert version.is_serving is True


@pytest.mark.parametrize("model_type", ["detector", "paired_estimate", "littles_law"])
def test_model_versions_serving_is_forecaster_other_type_refused(
    db_session: Session, expect_violation: ExpectViolation, model_type: str
) -> None:
    # The row is active, so only the "forecaster type" rule can refuse it.
    with expect_violation("ck_model_versions_serving_is_forecaster"):
        make_model_version(db_session, model_type=model_type, is_active=True, is_serving=True)


def test_model_versions_serving_is_active_inactive_serving_row_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A forecaster type, so only the "serving implies active" rule can refuse it.
    with expect_violation("ck_model_versions_serving_is_active"):
        make_model_version(db_session, model_type="lstm", is_active=False, is_serving=True)


def test_model_versions_serving_is_active_deactivating_the_serving_row_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    serving_id = make_model_version(
        db_session, model_type="lstm", is_active=True, is_serving=True
    ).id

    with expect_violation("ck_model_versions_serving_is_active"):
        db_session.execute(
            update(ModelVersion).where(ModelVersion.id == serving_id).values(is_active=False)
        )


def test_model_versions_one_serving_second_serving_row_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    make_model_version(db_session, model_type="random_forest", is_active=True, is_serving=True)

    # Another model type, so "one active version per type" is not involved:
    # only "one serving row in the whole table" can refuse the row.
    with expect_violation("uq_model_versions_one_serving"):
        make_model_version(db_session, model_type="lstm", is_active=True, is_serving=True)


def test_model_versions_one_serving_one_serving_row_beside_other_active_rows_accepted(
    db_session: Session,
) -> None:
    make_model_version(db_session, model_type="random_forest", is_active=True, is_serving=True)
    make_model_version(db_session, model_type="historical_average", is_active=True)
    make_model_version(db_session, model_type="detector", is_active=True)

    assert count_rows(db_session, ModelVersion, ModelVersion.is_serving) == 1


def test_model_versions_no_serving_row_at_all_accepted(db_session: Session) -> None:
    # "At most one", not "exactly one": before the first forecaster is put
    # into service the table has active rows and no serving row.
    make_model_version(db_session, model_type="detector", is_active=True)
    make_model_version(db_session, model_type="historical_average")

    assert count_rows(db_session, ModelVersion, ModelVersion.is_serving) == 0


# =====================================================================
# model_versions: the activation script (all inside the test's one transaction)
# =====================================================================
def test_model_versions_activation_script_first_activation(db_session: Session) -> None:
    new_ha_id = make_model_version(db_session, model_type="historical_average").id
    new_id = make_model_version(db_session, model_type="random_forest").id

    changed = run_activation_script(db_session, new=new_id, new_ha=new_ha_id)

    assert changed == 1
    assert version_flags(db_session, new_id) == (True, True)
    assert version_flags(db_session, new_ha_id) == (True, False)


def test_model_versions_activation_script_new_version_of_the_same_type(
    db_session: Session,
) -> None:
    old_ha_id = make_model_version(db_session, model_type="historical_average", is_active=True).id
    old_id = make_model_version(
        db_session, model_type="random_forest", is_active=True, is_serving=True
    ).id
    new_ha_id = make_model_version(db_session, model_type="historical_average").id
    new_id = make_model_version(db_session, model_type="random_forest").id

    changed = run_activation_script(db_session, new=new_id, new_ha=new_ha_id)

    assert changed == 1
    assert version_flags(db_session, new_id) == (True, True)
    assert version_flags(db_session, new_ha_id) == (True, False)
    assert version_flags(db_session, old_id) == (False, False)
    assert version_flags(db_session, old_ha_id) == (False, False)
    assert count_rows(db_session, ModelVersion, ModelVersion.is_serving) == 1


def test_model_versions_activation_script_new_version_of_a_different_type(
    db_session: Session,
) -> None:
    old_ha_id = make_model_version(db_session, model_type="historical_average", is_active=True).id
    old_id = make_model_version(
        db_session, model_type="random_forest", is_active=True, is_serving=True
    ).id
    new_ha_id = make_model_version(db_session, model_type="historical_average").id
    new_id = make_model_version(db_session, model_type="lstm").id

    changed = run_activation_script(db_session, new=new_id, new_ha=new_ha_id)

    assert changed == 1
    assert version_flags(db_session, new_id) == (True, True)
    assert version_flags(db_session, new_ha_id) == (True, False)
    # The script clears is_active only for the type of the new row, so the
    # random forest stays the current version of ITS type; it just no longer
    # serves.
    assert version_flags(db_session, old_id) == (True, False)
    assert version_flags(db_session, old_ha_id) == (False, False)
    assert count_rows(db_session, ModelVersion, ModelVersion.is_serving) == 1


def test_model_versions_activation_script_rollback_is_the_script_with_the_previous_ids(
    db_session: Session,
) -> None:
    old_ha_id = make_model_version(db_session, model_type="historical_average", is_active=True).id
    old_id = make_model_version(
        db_session, model_type="random_forest", is_active=True, is_serving=True
    ).id
    new_ha_id = make_model_version(db_session, model_type="historical_average").id
    new_id = make_model_version(db_session, model_type="random_forest").id
    run_activation_script(db_session, new=new_id, new_ha=new_ha_id)

    changed = run_activation_script(db_session, new=old_id, new_ha=old_ha_id)

    assert changed == 1
    assert version_flags(db_session, old_id) == (True, True)
    assert version_flags(db_session, old_ha_id) == (True, False)
    assert version_flags(db_session, new_id) == (False, False)
    assert version_flags(db_session, new_ha_id) == (False, False)


def test_model_versions_activation_script_unknown_id_changes_no_row(db_session: Session) -> None:
    new_ha_id = make_model_version(db_session, model_type="historical_average").id
    unknown_id = new_ha_id + 1_000_000

    changed = run_activation_script(db_session, new=unknown_id, new_ha=new_ha_id)

    # "Roll back unless the last statement changed exactly one row": this is
    # the number the script has to look at.
    assert changed == 0
    assert count_rows(db_session, ModelVersion, ModelVersion.is_serving) == 0


def test_model_versions_activation_detector_swap_leaves_the_serving_row_alone(
    db_session: Session,
) -> None:
    serving_id = make_model_version(
        db_session, model_type="random_forest", is_active=True, is_serving=True
    ).id
    old_detector_id = make_model_version(db_session, model_type="detector", is_active=True).id
    new_detector_id = make_model_version(db_session, model_type="detector").id

    changed = swap_active_version(db_session, new=new_detector_id)

    assert changed == 1
    assert version_flags(db_session, new_detector_id) == (True, False)
    assert version_flags(db_session, old_detector_id) == (False, False)
    assert version_flags(db_session, serving_id) == (True, True)


def test_model_versions_activation_wrong_order_serving_set_before_cleared_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    make_model_version(db_session, model_type="random_forest", is_active=True, is_serving=True)
    new_id = make_model_version(db_session, model_type="lstm").id

    # The last statement of the script run first. A unique index is checked
    # row by row at once and cannot wait for the end of the transaction, so
    # the old serving row has to be cleared in an EARLIER statement.
    with expect_violation("uq_model_versions_one_serving"):
        db_session.execute(
            text("UPDATE model_versions SET is_active = true, is_serving = true WHERE id = :new"),
            {"new": new_id},
        )


def test_model_versions_activation_wrong_order_active_set_before_cleared_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    make_model_version(db_session, model_type="detector", is_active=True)
    new_id = make_model_version(db_session, model_type="detector").id

    with expect_violation("uq_model_versions_active_per_type"):
        db_session.execute(
            text("UPDATE model_versions SET is_active = true WHERE id = :new"),
            {"new": new_id},
        )


# =====================================================================
# model_versions: ON DELETE RESTRICT from historical_patterns
# =====================================================================
def test_historical_patterns_model_version_delete_refused_while_it_has_pattern_rows(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    version_id = make_model_version(db_session, model_type="historical_average").id
    make_historical_pattern(db_session, model_version_id=version_id)

    with expect_violation(
        "fk_historical_patterns_model_version_id_model_versions", sqlstate=RESTRICT_SQLSTATES
    ):
        db_session.execute(delete(ModelVersion).where(ModelVersion.id == version_id))


def test_historical_patterns_model_version_delete_accepted_after_its_pattern_rows(
    db_session: Session,
) -> None:
    version_id = make_model_version(db_session, model_type="historical_average").id
    make_historical_pattern(db_session, model_version_id=version_id)

    # How a botched, never-referenced version is removed by hand: first its
    # pattern rows, then the model_versions row.
    db_session.execute(
        delete(HistoricalPattern).where(HistoricalPattern.model_version_id == version_id)
    )
    db_session.execute(delete(ModelVersion).where(ModelVersion.id == version_id))

    assert count_rows(db_session, ModelVersion, ModelVersion.id == version_id) == 0


def test_historical_patterns_location_delete_refused_while_it_has_pattern_rows(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A checkpoint of its own, so the pattern row is the only row that refers to it.
    location_id = insert_location(db_session, has_camera_coverage=True).id
    make_historical_pattern(db_session, location_id=location_id)

    with expect_violation(
        "fk_historical_patterns_location_id_locations", sqlstate=RESTRICT_SQLSTATES
    ):
        db_session.execute(delete(Location).where(Location.id == location_id))


# =====================================================================
# historical_patterns: value lists and ranges
# =====================================================================
def test_historical_patterns_default_factory_row_accepted(db_session: Session) -> None:
    pattern = make_historical_pattern(db_session)

    assert pattern.id is not None
    # Not given by the factory, so these three come from the table's defaults.
    assert pattern.is_fallback is False
    assert pattern.wait_sample_count == 0
    assert pattern.wait_is_fallback is False


@pytest.mark.parametrize("direction", ["SG_TO_MY", "MY_TO_SG"])
def test_historical_patterns_direction_listed_value_accepted(
    db_session: Session, direction: str
) -> None:
    pattern = make_historical_pattern(db_session, direction=direction)

    assert pattern.direction == direction


def test_historical_patterns_direction_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_historical_patterns_direction"):
        make_historical_pattern(db_session, direction="SG_TO_SG")


@pytest.mark.parametrize("day_type", ["WORKING_DAY", "SATURDAY", "SUNDAY", "PUBLIC_HOLIDAY"])
def test_historical_patterns_day_type_listed_value_accepted(
    db_session: Session, day_type: str
) -> None:
    pattern = make_historical_pattern(db_session, day_type=day_type)

    assert pattern.day_type == day_type


def test_historical_patterns_day_type_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # School holidays are not a day type.
    with expect_violation("ck_historical_patterns_day_type"):
        make_historical_pattern(db_session, day_type="SCHOOL_HOLIDAY")


@pytest.mark.parametrize("hour_of_day", [0, 12, 23])
def test_historical_patterns_hour_of_day_hour_of_a_day_accepted(
    db_session: Session, hour_of_day: int
) -> None:
    pattern = make_historical_pattern(db_session, hour_of_day=hour_of_day)

    assert pattern.hour_of_day == hour_of_day


@pytest.mark.parametrize("hour_of_day", [-1, 24])
def test_historical_patterns_hour_of_day_other_number_refused(
    db_session: Session, expect_violation: ExpectViolation, hour_of_day: int
) -> None:
    with expect_violation("ck_historical_patterns_hour_of_day"):
        make_historical_pattern(db_session, hour_of_day=hour_of_day)


@pytest.mark.parametrize("congestion_level", ["LOW", "MODERATE", "HIGH", "SEVERE"])
def test_historical_patterns_congestion_level_listed_value_accepted(
    db_session: Session, congestion_level: str
) -> None:
    # The counts are chosen so that the stored class is also the most
    # frequent one, as the "mode" rule further down requires.
    pattern = make_historical_pattern(
        db_session, congestion_level=congestion_level, **counts_with_most(congestion_level)
    )

    assert pattern.congestion_level == congestion_level


def test_historical_patterns_congestion_level_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # SEVERE has the highest count on purpose. The "mode" rule compares an
    # unknown class with the SEVERE count (its ELSE branch), so it is
    # satisfied and only the value list can refuse the row.
    with expect_violation("ck_historical_patterns_congestion_level"):
        make_historical_pattern(
            db_session, congestion_level="EXTREME", **counts_with_most("SEVERE")
        )


# =====================================================================
# historical_patterns: the counts
# =====================================================================
def test_historical_patterns_counts_non_negative_zero_count_accepted(db_session: Session) -> None:
    pattern = make_historical_pattern(db_session, low_count=0, severe_count=0)

    assert pattern.low_count == 0
    assert pattern.severe_count == 0


@pytest.mark.parametrize(
    ("column", "congestion_level"),
    [
        # The class named beside each column keeps the highest count, so the
        # "mode" rule holds and only the negative count is wrong.
        pytest.param("low_count", "MODERATE", id="low_count"),
        pytest.param("moderate_count", "HIGH", id="moderate_count"),
        pytest.param("high_count", "MODERATE", id="high_count"),
        pytest.param("severe_count", "MODERATE", id="severe_count"),
    ],
)
def test_historical_patterns_counts_non_negative_negative_count_refused(
    db_session: Session, expect_violation: ExpectViolation, column: str, congestion_level: str
) -> None:
    with expect_violation("ck_historical_patterns_counts_non_negative"):
        make_historical_pattern(db_session, congestion_level=congestion_level, **{column: -1})


def test_historical_patterns_sample_sum_total_of_the_four_counts_accepted(
    db_session: Session,
) -> None:
    pattern = make_historical_pattern(
        db_session, low_count=10, moderate_count=30, high_count=15, severe_count=5, sample_count=60
    )

    assert pattern.sample_count == 60


@pytest.mark.parametrize("sample_count", [59, 61])
def test_historical_patterns_sample_sum_other_total_refused(
    db_session: Session, expect_violation: ExpectViolation, sample_count: int
) -> None:
    # The four counts of the factory row add up to 60.
    with expect_violation("ck_historical_patterns_sample_sum"):
        make_historical_pattern(db_session, sample_count=sample_count)


def test_historical_patterns_cell_without_any_sample_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # The one test here in which the row breaks TWO rules, because it cannot
    # be avoided: with sample_count = 0, "sample_count > 0" fails and no
    # distinct_dates value can satisfy "1 <= distinct_dates <= sample_count".
    # PostgreSQL names whichever of the two it checks first, so only the
    # kind of error (a CHECK violation) is asserted.
    with expect_violation(sqlstate=CHECK_VIOLATION):
        make_historical_pattern(
            db_session,
            low_count=0,
            moderate_count=0,
            high_count=0,
            severe_count=0,
            sample_count=0,
            distinct_dates=1,
        )


@pytest.mark.parametrize("distinct_dates", [1, 60])
def test_historical_patterns_dates_between_one_and_the_sample_count_accepted(
    db_session: Session, distinct_dates: int
) -> None:
    # The factory row has 60 samples.
    pattern = make_historical_pattern(db_session, distinct_dates=distinct_dates)

    assert pattern.distinct_dates == distinct_dates


@pytest.mark.parametrize("distinct_dates", [0, 61])
def test_historical_patterns_dates_outside_that_range_refused(
    db_session: Session, expect_violation: ExpectViolation, distinct_dates: int
) -> None:
    # More dates than samples is impossible: every date gives at least one.
    with expect_violation("ck_historical_patterns_dates"):
        make_historical_pattern(db_session, distinct_dates=distinct_dates)


@pytest.mark.parametrize("congestion_level", ["LOW", "HIGH", "SEVERE"])
def test_historical_patterns_mode_class_that_is_not_the_most_frequent_refused(
    db_session: Session, expect_violation: ExpectViolation, congestion_level: str
) -> None:
    # In the factory row MODERATE has the highest count (30 of 60).
    with expect_violation("ck_historical_patterns_mode"):
        make_historical_pattern(db_session, congestion_level=congestion_level)


def test_historical_patterns_mode_tie_stored_as_the_more_congested_class_accepted(
    db_session: Session,
) -> None:
    pattern = make_historical_pattern(
        db_session,
        congestion_level="MODERATE",
        low_count=20,
        moderate_count=20,
        high_count=5,
        severe_count=5,
    )

    assert pattern.congestion_level == "MODERATE"


# =====================================================================
# historical_patterns: the waiting time
# =====================================================================
@pytest.mark.parametrize(
    "wait",
    [
        pytest.param({}, id="no-wait"),
        pytest.param(
            {"median_wait_minutes": Decimal("12.5"), "wait_sample_count": 4}, id="wait-with-labels"
        ),
        pytest.param(
            {"median_wait_minutes": Decimal("0.0"), "wait_sample_count": 1}, id="lowest-wait"
        ),
        pytest.param(
            {"median_wait_minutes": Decimal("600.0"), "wait_sample_count": 1}, id="highest-wait"
        ),
        pytest.param(
            {
                "median_wait_minutes": Decimal("12.5"),
                "wait_sample_count": 4,
                "wait_is_fallback": True,
            },
            id="fallback-wait",
        ),
    ],
)
def test_historical_patterns_wait_consistent_combination_accepted(
    db_session: Session, wait: dict[str, Any]
) -> None:
    pattern = make_historical_pattern(db_session, **wait)

    assert pattern.median_wait_minutes == wait.get("median_wait_minutes")


@pytest.mark.parametrize(
    "wait",
    [
        # The "NULL hole": a comparison with a NULL median gives NULL, and a
        # careless CHECK would let these two rows through. This one tests
        # the median with IS NULL, so they are refused.
        pytest.param({"wait_sample_count": 3}, id="labels-without-median"),
        pytest.param({"wait_is_fallback": True}, id="fallback-without-median"),
        pytest.param(
            {"median_wait_minutes": Decimal("12.5"), "wait_sample_count": 0},
            id="median-without-labels",
        ),
        pytest.param(
            {"median_wait_minutes": Decimal("-0.1"), "wait_sample_count": 3}, id="negative-median"
        ),
        pytest.param(
            {"median_wait_minutes": Decimal("600.1"), "wait_sample_count": 3},
            id="median-above-600",
        ),
        # NaN ("not a number") is refused by the upper bound: PostgreSQL
        # sorts it above every number.
        pytest.param(
            {"median_wait_minutes": Decimal("NaN"), "wait_sample_count": 3}, id="nan-median"
        ),
    ],
)
def test_historical_patterns_wait_inconsistent_combination_refused(
    db_session: Session, expect_violation: ExpectViolation, wait: dict[str, Any]
) -> None:
    with expect_violation("ck_historical_patterns_wait"):
        make_historical_pattern(db_session, **wait)


# =====================================================================
# historical_patterns: one row per cell of a version
# =====================================================================
def test_historical_patterns_cell_same_cell_of_one_version_twice_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    version_id = make_historical_pattern(db_session).model_version_id

    with expect_violation("uq_historical_patterns_cell"):
        make_historical_pattern(db_session, model_version_id=version_id)


def test_historical_patterns_cell_neighbouring_cells_of_one_version_accepted(
    db_session: Session,
) -> None:
    version_id = make_historical_pattern(db_session).model_version_id
    tuas_id = get_location(db_session, "TUAS").id

    # Each row differs from the first in exactly one of the cell's columns.
    make_historical_pattern(db_session, model_version_id=version_id, hour_of_day=9)
    make_historical_pattern(db_session, model_version_id=version_id, day_type="SATURDAY")
    make_historical_pattern(db_session, model_version_id=version_id, direction="MY_TO_SG")
    make_historical_pattern(db_session, model_version_id=version_id, location_id=tuas_id)

    of_this_version = count_rows(
        db_session, HistoricalPattern, HistoricalPattern.model_version_id == version_id
    )
    assert of_this_version == 5


def test_historical_patterns_cell_same_cell_of_another_version_accepted(
    db_session: Session,
) -> None:
    # A rebuild is a new model version with new rows; the old rows stay.
    first = make_historical_pattern(db_session)
    second = make_historical_pattern(db_session)

    assert first.model_version_id != second.model_version_id
    assert (first.location_id, first.direction, first.day_type, first.hour_of_day) == (
        second.location_id,
        second.direction,
        second.day_type,
        second.hour_of_day,
    )


# =====================================================================
# Identity keys: PostgreSQL generates the id
# =====================================================================
@pytest.mark.parametrize(
    "factory",
    [
        pytest.param(make_camera_region, id="camera_regions"),
        pytest.param(make_holiday_record, id="holiday_records"),
        pytest.param(make_school_holiday_period, id="school_holiday_periods"),
        pytest.param(make_model_version, id="model_versions"),
        pytest.param(make_historical_pattern, id="historical_patterns"),
    ],
)
def test_identity_key_cannot_be_supplied_by_the_insert(
    db_session: Session, expect_violation: ExpectViolation, factory: Callable[..., Any]
) -> None:
    # GENERATED ALWAYS: an INSERT may not bring its own id.
    with expect_violation(sqlstate=GENERATED_ALWAYS):
        factory(db_session, id=1)
