"""Constraint tests for the identity tables (docs/database_design.md, section 4.1).

The five tables are users, user_preferences, notification_settings,
refresh_tokens and travel_plans. Each test here tries ONE rule of one table on
the real PostgreSQL test database: either a row the specification allows is
accepted, or a row it forbids is refused, and refused for the right reason.

How to read a test:

- The name is test_<table>_<rule>_<case>.
- "with expect_violation('ck_users_role'):" (a fixture of conftest.py) means
  PostgreSQL must refuse the block and must name exactly that constraint. A
  test that only checked "some error was raised" would also pass when the row
  fails for an unrelated reason, for example a typing mistake in the test.
- Every forbidden row breaks one rule only. Where two rules could both be
  broken by the same row, PostgreSQL reports whichever it checks first, so the
  rows are chosen to leave no doubt.
- The lists of allowed values are typed here from section 2 of the
  specification, not imported from app/models/vocab.py. The CHECK constraints
  are built from vocab.py, so a test that imported the same lists could not
  notice a wrong value in them.
- The rows come from tests/factories.py. Everything a test writes is rolled
  back afterwards (fixture "db_session").

Rules of these tables that are NOT tested here, and why:

- Column types, lengths, defaults, constraint names and index names as such:
  tests/test_models_metadata.py and tests/test_db_migration.py compare them
  with the specification.
- The three plain indexes (ix_refresh_tokens_user_id,
  ix_refresh_tokens_family_id, ix_travel_plans_user_created): an index that is
  not unique refuses nothing.
- That a foreign key refuses an unknown parent id: the task of this file is
  the delete rule of each foreign key.
- wait_observations.user_id (SET NULL when the user is deleted): that table
  has its own test file.
- The layout of the elements inside travel_plans.alternatives, and that
  users.email is stored in lower case: rules for the service code of later
  phases, which the database does not enforce.

Status: written without being run. The first "python -m pytest backend\\tests"
is its test.
"""

import itertools
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import JSON, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import (
    Location,
    ModelVersion,
    NotificationSetting,
    RefreshToken,
    TravelPlan,
    User,
    UserPreference,
)
from tests.factories import (
    FAKE_PASSWORD_HASH,
    make_guest,
    make_model_version,
    make_notification_setting,
    make_refresh_token,
    make_travel_plan,
    make_user,
    make_user_preference,
    new_token_hash,
)

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

# The type of the "expect_violation" fixture: a function that returns a
# "with" block.
ExpectViolation = Callable[..., AbstractContextManager[None]]

# PostgreSQL error codes (SQLSTATE) used where no constraint name exists.
NOT_NULL_VIOLATION: str = "23502"
# "cannot insert a non-DEFAULT value into column": an INSERT supplied its own
# value for a GENERATED ALWAYS AS IDENTITY column.
GENERATED_ALWAYS: str = "428C9"
# A delete stopped by ON DELETE RESTRICT. PostgreSQL has two codes for a
# refused foreign key: 23001 (restrict_violation) and 23503
# (foreign_key_violation). Which of the two version 18 reports for RESTRICT
# could not be confirmed from its documentation, so both are accepted. The
# constraint NAME is always checked as well, and that is what proves the right
# foreign key stopped the delete.
RESTRICT_SQLSTATES: tuple[str, ...] = ("23001", "23503")

# Ids for extra checkpoints made by insert_location(). The seed uses 1 to 4.
_location_ids = itertools.count(2001)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def count_rows(session: Session, model: type[Any], *criteria: Any) -> int:
    """Return how many rows of one table match the conditions, asked from PostgreSQL itself."""
    statement = select(func.count()).select_from(model).where(*criteria)
    return session.execute(statement).scalar_one()


def insert_location(session: Session) -> int:
    """Insert a fifth checkpoint that no other row refers to, and return its id.

    The delete-rule tests need a parent row with exactly ONE child. A seeded
    checkpoint will not do: cameras and its paired checkpoint refer to it as
    well, so PostgreSQL could name a different foreign key than the one under
    test. tests/factories.py has no function for this on purpose (the seeded
    rows are fetched, never created), so the row is built here.
    """
    number = next(_location_ids)
    session.add(
        Location(
            id=number,
            code=f"TEST_{number}",
            name=f"Test checkpoint {number}",
            country_code="SG",
            crossing="CAUSEWAY",
            latitude=1.4,
            longitude=103.7,
            has_camera_coverage=False,
        )
    )
    session.flush()
    return number


def upsert_by_user(
    session: Session, model: type[Any], user_id: Any, changes: dict[str, Any]
) -> None:
    """Insert the user's row, or update it if it exists, exactly as the specification words it.

    This is the statement of section 1 ("Time"): ON CONFLICT (user_id) DO
    UPDATE with updated_at written out in set_. The model's onupdate rule is
    not applied by an upsert, so the statement has to set the column itself.
    """
    statement = pg_insert(model.__table__).values(user_id=user_id, **changes)
    statement = statement.on_conflict_do_update(
        index_elements=["user_id"],
        set_={**changes, "updated_at": func.now()},
    )
    session.execute(statement)


# =====================================================================
# users
# =====================================================================
@pytest.mark.parametrize("role", ["user", "field_surveyor", "admin"])
def test_users_role_listed_value_accepted(db_session: Session, role: str) -> None:
    user = make_user(db_session, role=role)

    assert user.role == role


def test_users_role_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_users_role"):
        make_user(db_session, role="superuser")


def test_users_role_and_is_active_take_their_defaults(db_session: Session) -> None:
    # make_user() names no role and no is_active, so both come from the table.
    user = make_user(db_session)

    assert user.role == "user"
    assert user.is_active is True
    assert user.created_at is not None
    assert user.updated_at is not None
    assert user.last_login_at is None


def test_users_guest_without_credentials_accepted(db_session: Session) -> None:
    guest = make_guest(db_session)

    assert guest.is_guest is True
    assert guest.email is None
    assert guest.password_hash is None
    assert guest.role == "user"


def test_users_registered_account_with_both_credentials_accepted(db_session: Session) -> None:
    user = make_user(db_session)

    assert user.is_guest is False
    assert user.email is not None
    assert user.password_hash is not None


@pytest.mark.parametrize(
    "missing",
    [
        pytest.param({"email": None}, id="no-email"),
        pytest.param({"password_hash": None}, id="no-password-hash"),
        pytest.param({"email": None, "password_hash": None}, id="neither"),
    ],
)
def test_users_guest_or_credentials_registered_account_without_them_refused(
    db_session: Session, expect_violation: ExpectViolation, missing: dict[str, Any]
) -> None:
    # A registered account (is_guest = false) always has an email AND a hash.
    with expect_violation("ck_users_guest_or_credentials"):
        make_user(db_session, **missing)


@pytest.mark.parametrize(
    "credentials",
    [
        pytest.param({"email": "guest.with.email@example.com"}, id="email"),
        pytest.param({"password_hash": FAKE_PASSWORD_HASH}, id="password-hash"),
        pytest.param(
            {"email": "guest.with.both@example.com", "password_hash": FAKE_PASSWORD_HASH},
            id="both",
        ),
    ],
)
def test_users_guest_no_credentials_guest_with_them_refused(
    db_session: Session, expect_violation: ExpectViolation, credentials: dict[str, Any]
) -> None:
    # The other direction of the pair: a guest has neither of the two.
    with expect_violation("ck_users_guest_no_credentials"):
        make_guest(db_session, **credentials)


@pytest.mark.parametrize("role", ["field_surveyor", "admin"])
def test_users_guest_role_privileged_guest_refused(
    db_session: Session, expect_violation: ExpectViolation, role: str
) -> None:
    # A guest has no password, so it may never hold a privileged role.
    with expect_violation("ck_users_guest_role"):
        make_guest(db_session, role=role)


def test_users_guest_upgrade_in_one_update_accepted(db_session: Session) -> None:
    guest_id = make_guest(db_session).id

    # One UPDATE sets all four columns together, so both guest rules hold
    # before the statement and after it. The row and its id stay the same.
    result = db_session.execute(
        update(User)
        .where(User.id == guest_id, User.is_guest)
        .values(
            is_guest=False,
            email="upgraded.guest@example.com",
            password_hash=FAKE_PASSWORD_HASH,
            updated_at=func.now(),
        )
    )

    assert result.rowcount == 1
    row = db_session.execute(
        select(User.is_guest, User.email, User.password_hash).where(User.id == guest_id)
    ).one()
    assert row.is_guest is False
    assert row.email == "upgraded.guest@example.com"
    assert row.password_hash == FAKE_PASSWORD_HASH


def test_users_guest_upgrade_that_only_adds_credentials_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    guest_id = make_guest(db_session).id

    # is_guest was forgotten: the row would be a guest WITH credentials.
    with expect_violation("ck_users_guest_no_credentials"):
        db_session.execute(
            update(User)
            .where(User.id == guest_id)
            .values(email="half.upgraded@example.com", password_hash=FAKE_PASSWORD_HASH)
        )


def test_users_guest_upgrade_that_only_clears_the_flag_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    guest_id = make_guest(db_session).id

    # The credentials were forgotten: a registered account WITHOUT them.
    with expect_violation("ck_users_guest_or_credentials"):
        db_session.execute(update(User).where(User.id == guest_id).values(is_guest=False))


def test_users_email_lower_same_address_in_other_letter_case_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    make_user(db_session, email="same.person@example.com")

    # The unique index is on lower(email), so letter case makes no difference.
    with expect_violation("uq_users_email_lower"):
        make_user(db_session, email="Same.Person@Example.COM")


def test_users_email_lower_identical_address_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    make_user(db_session, email="twice@example.com")

    with expect_violation("uq_users_email_lower"):
        make_user(db_session, email="twice@example.com")


def test_users_email_lower_different_addresses_accepted(db_session: Session) -> None:
    first = make_user(db_session, email="first.person@example.com")
    second = make_user(db_session, email="second.person@example.com")

    assert first.id != second.id


def test_users_email_lower_several_guests_accepted(db_session: Session) -> None:
    # Every guest has a NULL email. NULL values are distinct in a unique
    # index, so any number of guests may exist side by side.
    first = make_guest(db_session)
    second = make_guest(db_session)

    assert count_rows(db_session, User, User.id.in_([first.id, second.id])) == 2


# =====================================================================
# user_preferences
# =====================================================================
@pytest.mark.parametrize(
    "commuter_type",
    ["daily_commuter", "frequent_traveller", "occasional_traveller", "tourist"],
)
def test_user_preferences_commuter_type_listed_value_accepted(
    db_session: Session, commuter_type: str
) -> None:
    preference = make_user_preference(db_session, commuter_type=commuter_type)

    assert preference.commuter_type == commuter_type


def test_user_preferences_commuter_type_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_user_preferences_commuter_type"):
        make_user_preference(db_session, commuter_type="weekly_commuter")


@pytest.mark.parametrize("direction", ["SG_TO_MY", "MY_TO_SG"])
def test_user_preferences_usual_direction_listed_value_accepted(
    db_session: Session, direction: str
) -> None:
    preference = make_user_preference(db_session, usual_direction=direction)

    assert preference.usual_direction == direction


def test_user_preferences_usual_direction_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_user_preferences_usual_direction"):
        make_user_preference(db_session, usual_direction="SG_TO_SG")


@pytest.mark.parametrize("period", ["night", "morning", "afternoon", "evening", "varies"])
def test_user_preferences_usual_travel_period_listed_value_accepted(
    db_session: Session, period: str
) -> None:
    preference = make_user_preference(db_session, usual_travel_period=period)

    assert preference.usual_travel_period == period


def test_user_preferences_usual_travel_period_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_user_preferences_usual_travel_period"):
        make_user_preference(db_session, usual_travel_period="midnight")


def test_user_preferences_unanswered_questions_accepted(db_session: Session) -> None:
    # NULL means "not answered" and is allowed in all four answer columns.
    preference = make_user_preference(
        db_session,
        commuter_type=None,
        usual_direction=None,
        preferred_location_id=None,
        usual_travel_period=None,
    )

    assert preference.commuter_type is None
    assert preference.usual_direction is None
    assert preference.preferred_location_id is None
    assert preference.usual_travel_period is None


def test_user_preferences_second_row_for_one_user_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    user_id = make_user_preference(db_session).user_id

    # user_id is the primary key: that is what limits the table to one row
    # per user. A plain INSERT statement is used because the ORM would notice
    # two objects with one key by itself, before PostgreSQL is asked.
    with expect_violation("pk_user_preferences"):
        db_session.execute(insert(UserPreference.__table__).values(user_id=user_id))


def test_user_preferences_preferred_location_delete_refused_while_preferred(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    location_id = insert_location(db_session)
    make_user_preference(db_session, preferred_location_id=location_id)

    with expect_violation(
        "fk_user_preferences_preferred_location_id_locations", sqlstate=RESTRICT_SQLSTATES
    ):
        db_session.execute(delete(Location).where(Location.id == location_id))


def test_user_preferences_preferred_location_delete_accepted_once_not_preferred(
    db_session: Session,
) -> None:
    location_id = insert_location(db_session)
    user_id = make_user_preference(db_session, preferred_location_id=location_id).user_id

    # Deleting the user removes the preference (CASCADE); nothing refers to
    # the checkpoint any more, so RESTRICT has nothing to stop.
    db_session.execute(delete(User).where(User.id == user_id))
    db_session.execute(delete(Location).where(Location.id == location_id))

    assert count_rows(db_session, Location, Location.id == location_id) == 0


# =====================================================================
# notification_settings
# =====================================================================
def test_notification_settings_every_alert_is_off_by_default(db_session: Session) -> None:
    setting = make_notification_setting(db_session)

    assert setting.high_congestion_enabled is False
    assert setting.wait_threshold_enabled is False
    assert setting.weather_enabled is False
    assert setting.holiday_surge_enabled is False
    # No default for the threshold: the schema carries no invented number.
    assert setting.wait_threshold_minutes is None
    assert setting.push_token is None


@pytest.mark.parametrize("minutes", [1, 30, 600])
def test_notification_settings_wait_threshold_range_value_inside_accepted(
    db_session: Session, minutes: int
) -> None:
    setting = make_notification_setting(db_session, wait_threshold_minutes=minutes)

    assert setting.wait_threshold_minutes == minutes


@pytest.mark.parametrize("minutes", [0, -5, 601])
def test_notification_settings_wait_threshold_range_value_outside_refused(
    db_session: Session, expect_violation: ExpectViolation, minutes: int
) -> None:
    with expect_violation("ck_notification_settings_wait_threshold_range"):
        make_notification_setting(db_session, wait_threshold_minutes=minutes)


def test_notification_settings_threshold_set_alert_on_with_threshold_accepted(
    db_session: Session,
) -> None:
    setting = make_notification_setting(
        db_session, wait_threshold_enabled=True, wait_threshold_minutes=45
    )

    assert setting.wait_threshold_enabled is True
    assert setting.wait_threshold_minutes == 45


def test_notification_settings_threshold_set_alert_off_without_threshold_accepted(
    db_session: Session,
) -> None:
    setting = make_notification_setting(
        db_session, wait_threshold_enabled=False, wait_threshold_minutes=None
    )

    assert setting.wait_threshold_enabled is False
    assert setting.wait_threshold_minutes is None


def test_notification_settings_threshold_set_alert_on_without_threshold_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # The threshold alert cannot be switched on without a threshold.
    with expect_violation("ck_notification_settings_threshold_set"):
        make_notification_setting(
            db_session, wait_threshold_enabled=True, wait_threshold_minutes=None
        )


def test_notification_settings_second_row_for_one_user_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    user_id = make_notification_setting(db_session).user_id

    with expect_violation("pk_notification_settings"):
        db_session.execute(insert(NotificationSetting.__table__).values(user_id=user_id))


# =====================================================================
# user_preferences and notification_settings: the upsert
# =====================================================================
UPSERT_CASES = [
    pytest.param(
        UserPreference, make_user_preference, {"commuter_type": "tourist"}, id="user_preferences"
    ),
    pytest.param(
        NotificationSetting,
        make_notification_setting,
        {"weather_enabled": True},
        id="notification_settings",
    ),
]


@pytest.mark.parametrize(("model", "factory", "changes"), UPSERT_CASES)
def test_upsert_on_existing_row_changes_updated_at(
    db_session: Session,
    model: type[Any],
    factory: Callable[..., Any],
    changes: dict[str, Any],
) -> None:
    # The existing row gets an old timestamp on purpose. PostgreSQL's now()
    # is the start time of the transaction, which is the same for the whole
    # test, so "later than the default" could not be observed.
    long_ago = datetime(2020, 1, 1, tzinfo=UTC)
    existing = factory(db_session, updated_at=long_ago)
    user_id = existing.user_id
    assert existing.updated_at == long_ago

    upsert_by_user(db_session, model, user_id, changes)

    table = model.__table__
    (column_name, new_value), *_ = changes.items()
    row = db_session.execute(
        select(table.c[column_name], table.c.updated_at).where(table.c.user_id == user_id)
    ).one()
    assert row[0] == new_value
    assert row.updated_at > long_ago
    assert count_rows(db_session, model, model.user_id == user_id) == 1


@pytest.mark.parametrize(("model", "factory", "changes"), UPSERT_CASES)
def test_upsert_without_existing_row_creates_it(
    db_session: Session,
    model: type[Any],
    factory: Callable[..., Any],
    changes: dict[str, Any],
) -> None:
    # The row is created by the first PUT, through the same statement.
    user_id = make_user(db_session).id
    assert count_rows(db_session, model, model.user_id == user_id) == 0

    upsert_by_user(db_session, model, user_id, changes)

    assert count_rows(db_session, model, model.user_id == user_id) == 1


# =====================================================================
# refresh_tokens
# =====================================================================
def test_refresh_tokens_token_hash_hex_sha256_hex_digest_accepted(db_session: Session) -> None:
    token_hash = new_token_hash()

    token = make_refresh_token(db_session, token_hash=token_hash)

    assert token.token_hash == token_hash
    assert token.used_at is None
    assert token.revoked_at is None


@pytest.mark.parametrize(
    "token_hash",
    [
        pytest.param("ABCDEF0123456789" * 4, id="upper-case-hex"),
        pytest.param("g" * 64, id="not-hex"),
        pytest.param("a" * 63, id="63-characters"),
        # The shape of a raw token: 43 URL-safe characters. Storing it by
        # mistake instead of its hash is what this CHECK is there to stop.
        pytest.param("Ab3_" * 10 + "x-Z", id="raw-token-shape"),
    ],
)
def test_refresh_tokens_token_hash_hex_other_text_refused(
    db_session: Session, expect_violation: ExpectViolation, token_hash: str
) -> None:
    with expect_violation("ck_refresh_tokens_token_hash_hex"):
        make_refresh_token(db_session, token_hash=token_hash)


def test_refresh_tokens_token_hash_same_hash_twice_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    token_hash = new_token_hash()
    make_refresh_token(db_session, token_hash=token_hash)

    # The second token belongs to another (new) user: the hash is the lookup
    # key, so it is unique in the whole table, not per user.
    with expect_violation("uq_refresh_tokens_token_hash"):
        make_refresh_token(db_session, token_hash=token_hash)


def test_refresh_tokens_token_hash_different_hashes_accepted(db_session: Session) -> None:
    user_id = make_user(db_session).id

    make_refresh_token(db_session, user_id=user_id)
    make_refresh_token(db_session, user_id=user_id)

    assert count_rows(db_session, RefreshToken, RefreshToken.user_id == user_id) == 2


def test_refresh_tokens_expires_after_created_later_expiry_accepted(db_session: Session) -> None:
    created_at = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)

    token = make_refresh_token(
        db_session, created_at=created_at, expires_at=created_at + timedelta(seconds=1)
    )

    assert token.expires_at > token.created_at


@pytest.mark.parametrize(
    "lifetime",
    [
        pytest.param(timedelta(0), id="expires-at-creation"),
        pytest.param(timedelta(days=-1), id="expires-before-creation"),
    ],
)
def test_refresh_tokens_expires_after_created_no_lifetime_refused(
    db_session: Session, expect_violation: ExpectViolation, lifetime: timedelta
) -> None:
    created_at = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)

    with expect_violation("ck_refresh_tokens_expires_after_created"):
        make_refresh_token(db_session, created_at=created_at, expires_at=created_at + lifetime)


# =====================================================================
# travel_plans: value lists
# =====================================================================
def test_travel_plans_default_factory_row_accepted(db_session: Session) -> None:
    plan = make_travel_plan(db_session)

    assert plan.id is not None
    assert plan.created_at is not None


@pytest.mark.parametrize("direction", ["SG_TO_MY", "MY_TO_SG"])
def test_travel_plans_direction_listed_value_accepted(db_session: Session, direction: str) -> None:
    plan = make_travel_plan(db_session, direction=direction)

    assert plan.direction == direction


def test_travel_plans_direction_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_travel_plans_direction"):
        make_travel_plan(db_session, direction="SG_TO_SG")


@pytest.mark.parametrize("congestion_level", ["LOW", "MODERATE", "HIGH", "SEVERE", None])
def test_travel_plans_congestion_level_listed_value_or_null_accepted(
    db_session: Session, congestion_level: str | None
) -> None:
    plan = make_travel_plan(db_session, congestion_level=congestion_level)

    assert plan.congestion_level == congestion_level


def test_travel_plans_congestion_level_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_travel_plans_congestion_level"):
        make_travel_plan(db_session, congestion_level="EXTREME")


@pytest.mark.parametrize("confidence_level", ["HIGH", "MEDIUM", "LOW", "UNAVAILABLE"])
def test_travel_plans_confidence_level_listed_value_accepted(
    db_session: Session, confidence_level: str
) -> None:
    # A forecast by one of the forecasters may carry any of the four levels.
    plan = make_travel_plan(
        db_session,
        estimate_basis="forecast",
        method="historical_average",
        confidence_level=confidence_level,
    )

    assert plan.confidence_level == confidence_level


def test_travel_plans_confidence_level_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_travel_plans_confidence_level"):
        make_travel_plan(db_session, confidence_level="CERTAIN")


@pytest.mark.parametrize("estimate_basis", ["forecast", "historical_pattern"])
def test_travel_plans_estimate_basis_listed_value_accepted(
    db_session: Session, estimate_basis: str
) -> None:
    plan = make_travel_plan(db_session, estimate_basis=estimate_basis)

    assert plan.estimate_basis == estimate_basis


def test_travel_plans_estimate_basis_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_travel_plans_estimate_basis"):
        make_travel_plan(db_session, estimate_basis="guess")


@pytest.mark.parametrize(
    "method",
    ["lstm", "random_forest", "historical_average", "littles_law", "paired_estimate"],
)
def test_travel_plans_method_listed_value_accepted(db_session: Session, method: str) -> None:
    # With estimate_basis "forecast" all five methods are allowed by the table.
    plan = make_travel_plan(db_session, estimate_basis="forecast", method=method)

    assert plan.method == method


def test_travel_plans_method_unlisted_value_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # "persistence" is a reported baseline, deliberately not a stored method.
    with expect_violation("ck_travel_plans_method"):
        make_travel_plan(db_session, method="persistence")


# =====================================================================
# travel_plans: waiting time and saving
# =====================================================================
@pytest.mark.parametrize("wait", [Decimal("0.0"), Decimal("25.5"), Decimal("600.0"), None], ids=str)
def test_travel_plans_wait_range_value_inside_or_null_accepted(
    db_session: Session, wait: Decimal | None
) -> None:
    plan = make_travel_plan(db_session, predicted_wait_minutes=wait)

    assert plan.predicted_wait_minutes == wait


@pytest.mark.parametrize("wait", [Decimal("-0.1"), Decimal("600.1"), Decimal("NaN")], ids=str)
def test_travel_plans_wait_range_value_outside_refused(
    db_session: Session, expect_violation: ExpectViolation, wait: Decimal
) -> None:
    # NaN ("not a number") is refused by the upper bound: PostgreSQL sorts it
    # above every number.
    with expect_violation("ck_travel_plans_wait_range"):
        make_travel_plan(db_session, predicted_wait_minutes=wait)


def test_travel_plans_saving_needs_wait_saving_with_a_wait_accepted(db_session: Session) -> None:
    plan = make_travel_plan(
        db_session,
        predicted_wait_minutes=Decimal("25.0"),
        estimated_wait_saving_minutes=Decimal("10.0"),
    )

    assert plan.estimated_wait_saving_minutes == Decimal("10.0")


def test_travel_plans_saving_needs_wait_neither_value_accepted(db_session: Session) -> None:
    plan = make_travel_plan(
        db_session, predicted_wait_minutes=None, estimated_wait_saving_minutes=None
    )

    assert plan.predicted_wait_minutes is None
    assert plan.estimated_wait_saving_minutes is None


def test_travel_plans_saving_needs_wait_saving_without_a_wait_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A saving is the difference of two waiting times; without the
    # recommended option's own waiting time there is nothing to subtract.
    with expect_violation("ck_travel_plans_saving_needs_wait"):
        make_travel_plan(
            db_session,
            predicted_wait_minutes=None,
            estimated_wait_saving_minutes=Decimal("5.0"),
        )


@pytest.mark.parametrize("saving", [Decimal("-600.0"), Decimal("0.0"), Decimal("600.0")], ids=str)
def test_travel_plans_saving_range_value_inside_accepted(
    db_session: Session, saving: Decimal
) -> None:
    # A saving may be negative: the recommended option is not always the
    # one with the shortest wait.
    plan = make_travel_plan(db_session, estimated_wait_saving_minutes=saving)

    assert plan.estimated_wait_saving_minutes == saving


@pytest.mark.parametrize("saving", [Decimal("-600.1"), Decimal("600.1"), Decimal("NaN")], ids=str)
def test_travel_plans_saving_range_value_outside_refused(
    db_session: Session, expect_violation: ExpectViolation, saving: Decimal
) -> None:
    with expect_violation("ck_travel_plans_saving_range"):
        make_travel_plan(db_session, estimated_wait_saving_minutes=saving)


# =====================================================================
# travel_plans: the honesty rules
# =====================================================================
@pytest.mark.parametrize("confidence_level", ["LOW", "UNAVAILABLE"])
def test_travel_plans_pattern_confidence_low_or_unavailable_accepted(
    db_session: Session, confidence_level: str
) -> None:
    plan = make_travel_plan(
        db_session, estimate_basis="historical_pattern", confidence_level=confidence_level
    )

    assert plan.confidence_level == confidence_level


@pytest.mark.parametrize("confidence_level", ["MEDIUM", "HIGH"])
def test_travel_plans_pattern_confidence_above_low_refused(
    db_session: Session, expect_violation: ExpectViolation, confidence_level: str
) -> None:
    # An answer read from the historical pattern is never above LOW.
    with expect_violation("ck_travel_plans_pattern_confidence"):
        make_travel_plan(
            db_session,
            estimate_basis="historical_pattern",
            method="historical_average",
            confidence_level=confidence_level,
        )


@pytest.mark.parametrize("confidence_level", ["MEDIUM", "LOW", "UNAVAILABLE"])
def test_travel_plans_paired_not_high_lower_level_accepted(
    db_session: Session, confidence_level: str
) -> None:
    plan = make_travel_plan(
        db_session,
        estimate_basis="forecast",
        method="paired_estimate",
        confidence_level=confidence_level,
    )

    assert plan.confidence_level == confidence_level


def test_travel_plans_paired_not_high_high_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # estimate_basis is "forecast" here, so the pattern rule above is not
    # involved and only the paired rule can refuse the row.
    with expect_violation("ck_travel_plans_paired_not_high"):
        make_travel_plan(
            db_session,
            estimate_basis="forecast",
            method="paired_estimate",
            confidence_level="HIGH",
        )


@pytest.mark.parametrize("method", ["historical_average", "paired_estimate"])
def test_travel_plans_pattern_method_pattern_methods_accepted(
    db_session: Session, method: str
) -> None:
    plan = make_travel_plan(db_session, estimate_basis="historical_pattern", method=method)

    assert plan.method == method


@pytest.mark.parametrize("method", ["lstm", "random_forest", "littles_law"])
def test_travel_plans_pattern_method_other_method_refused(
    db_session: Session, expect_violation: ExpectViolation, method: str
) -> None:
    # "Read from the pattern table" and "produced by the LSTM" contradict
    # each other, so the two columns may not say both.
    with expect_violation("ck_travel_plans_pattern_method"):
        make_travel_plan(db_session, estimate_basis="historical_pattern", method=method)


def test_travel_plans_paired_pattern_no_wait_without_wait_accepted(db_session: Session) -> None:
    plan = make_travel_plan(
        db_session,
        estimate_basis="historical_pattern",
        method="paired_estimate",
        predicted_wait_minutes=None,
    )

    assert plan.predicted_wait_minutes is None


def test_travel_plans_paired_pattern_no_wait_with_wait_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # A Malaysian-side pattern answer never carries a waiting time.
    with expect_violation("ck_travel_plans_paired_pattern_no_wait"):
        make_travel_plan(
            db_session,
            estimate_basis="historical_pattern",
            method="paired_estimate",
            predicted_wait_minutes=Decimal("25.0"),
        )


@pytest.mark.parametrize(
    ("estimate_basis", "method"),
    [
        # Each case changes ONE of the two conditions of the rule, so the
        # waiting time is allowed again.
        pytest.param("forecast", "paired_estimate", id="paired-forecast"),
        pytest.param("historical_pattern", "historical_average", id="unpaired-pattern"),
    ],
)
def test_travel_plans_paired_pattern_no_wait_other_plans_may_have_a_wait(
    db_session: Session, estimate_basis: str, method: str
) -> None:
    plan = make_travel_plan(
        db_session,
        estimate_basis=estimate_basis,
        method=method,
        predicted_wait_minutes=Decimal("25.0"),
    )

    assert plan.predicted_wait_minutes == Decimal("25.0")


# =====================================================================
# travel_plans: alternatives
# =====================================================================
def test_travel_plans_alternatives_array_with_several_options_accepted(
    db_session: Session,
) -> None:
    alternatives = [
        {"location_code": "WOODLANDS", "is_recommended": True},
        {"location_code": "TUAS", "is_recommended": False},
    ]

    plan = make_travel_plan(db_session, alternatives=alternatives)

    assert plan.alternatives == alternatives


@pytest.mark.parametrize(
    "alternatives",
    [
        pytest.param([], id="empty-array"),
        pytest.param({"location_code": "WOODLANDS"}, id="object"),
        pytest.param("WOODLANDS", id="string"),
        # JSON.NULL is the JSON value null, which is not the same as SQL NULL:
        # NOT NULL lets it through, and only the CHECK stops it.
        pytest.param(JSON.NULL, id="json-null"),
    ],
)
def test_travel_plans_alternatives_array_other_json_value_refused(
    db_session: Session, expect_violation: ExpectViolation, alternatives: Any
) -> None:
    # The recommended option is always the first element, so the array can
    # never be empty, and it must be an array to begin with.
    with expect_violation("ck_travel_plans_alternatives_array"):
        make_travel_plan(db_session, alternatives=alternatives)


def test_travel_plans_alternatives_python_none_refused_as_sql_null(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # The column is declared JSONB(none_as_null=True) and has no default, so
    # Python None reaches PostgreSQL as SQL NULL and NOT NULL refuses it.
    with expect_violation(sqlstate=NOT_NULL_VIOLATION):
        make_travel_plan(db_session, alternatives=None)


# =====================================================================
# Identity keys: PostgreSQL generates the id
# =====================================================================
@pytest.mark.parametrize(
    "factory",
    [
        pytest.param(make_refresh_token, id="refresh_tokens"),
        pytest.param(make_travel_plan, id="travel_plans"),
    ],
)
def test_identity_key_cannot_be_supplied_by_the_insert(
    db_session: Session, expect_violation: ExpectViolation, factory: Callable[..., Any]
) -> None:
    # GENERATED ALWAYS: an INSERT may not bring its own id. For
    # refresh_tokens this protects "a larger id means a later token".
    with expect_violation(sqlstate=GENERATED_ALWAYS):
        factory(db_session, id=1)


# =====================================================================
# Deleting a user: ON DELETE CASCADE on the four owned tables
# =====================================================================
OWNED_TABLES = [
    pytest.param(UserPreference, make_user_preference, id="user_preferences"),
    pytest.param(NotificationSetting, make_notification_setting, id="notification_settings"),
    pytest.param(RefreshToken, make_refresh_token, id="refresh_tokens"),
    pytest.param(TravelPlan, make_travel_plan, id="travel_plans"),
]


@pytest.mark.parametrize(("model", "factory"), OWNED_TABLES)
def test_users_delete_cascades_to_owned_table(
    db_session: Session, model: type[Any], factory: Callable[..., Any]
) -> None:
    user_id = make_user(db_session).id
    factory(db_session, user_id=user_id)
    assert count_rows(db_session, model, model.user_id == user_id) == 1

    # One DELETE statement on users, as the specification prescribes
    # (section 10.1). PostgreSQL removes the owned row by itself.
    db_session.execute(delete(User).where(User.id == user_id))

    assert count_rows(db_session, model, model.user_id == user_id) == 0


def test_users_delete_removes_all_owned_rows_and_only_that_users(db_session: Session) -> None:
    user_id = make_user(db_session).id
    other_user_id = make_user(db_session).id
    for owner_id in (user_id, other_user_id):
        make_user_preference(db_session, user_id=owner_id)
        make_notification_setting(db_session, user_id=owner_id)
        make_refresh_token(db_session, user_id=owner_id)
        make_refresh_token(db_session, user_id=owner_id)
        make_travel_plan(db_session, user_id=owner_id)
        make_travel_plan(db_session, user_id=owner_id)

    result = db_session.execute(delete(User).where(User.id == user_id))

    assert result.rowcount == 1
    assert count_rows(db_session, User, User.id == user_id) == 0
    owned_models = (UserPreference, NotificationSetting, RefreshToken, TravelPlan)
    for model in owned_models:
        left_over = count_rows(db_session, model, model.user_id == user_id)
        assert left_over == 0, model.__tablename__
    # The other account is untouched: 1 + 1 + 2 + 2 rows.
    assert count_rows(db_session, User, User.id == other_user_id) == 1
    kept = [count_rows(db_session, model, model.user_id == other_user_id) for model in owned_models]
    assert kept == [1, 1, 2, 2]


# =====================================================================
# travel_plans: ON DELETE RESTRICT towards locations and model_versions
# =====================================================================
def test_travel_plans_preferred_location_delete_refused_while_a_plan_names_it(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    location_id = insert_location(db_session)
    make_travel_plan(db_session, preferred_location_id=location_id)

    with expect_violation(
        "fk_travel_plans_preferred_location_id_locations", sqlstate=RESTRICT_SQLSTATES
    ):
        db_session.execute(delete(Location).where(Location.id == location_id))


def test_travel_plans_recommended_location_delete_refused_while_a_plan_names_it(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    location_id = insert_location(db_session)
    make_travel_plan(db_session, recommended_location_id=location_id)

    with expect_violation(
        "fk_travel_plans_recommended_location_id_locations", sqlstate=RESTRICT_SQLSTATES
    ):
        db_session.execute(delete(Location).where(Location.id == location_id))


def test_travel_plans_model_version_delete_refused_while_a_plan_names_it(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    version_id = make_model_version(db_session, model_type="historical_average").id
    make_travel_plan(db_session, model_version_id=version_id)

    with expect_violation(
        "fk_travel_plans_model_version_id_model_versions", sqlstate=RESTRICT_SQLSTATES
    ):
        db_session.execute(delete(ModelVersion).where(ModelVersion.id == version_id))


def test_travel_plans_parents_can_be_deleted_once_the_plan_is_gone(db_session: Session) -> None:
    location_id = insert_location(db_session)
    version_id = make_model_version(db_session, model_type="historical_average").id
    user_id = make_user(db_session).id
    make_travel_plan(
        db_session,
        user_id=user_id,
        preferred_location_id=location_id,
        recommended_location_id=location_id,
        model_version_id=version_id,
    )

    # A plan is deleted only with its user. RESTRICT protects a parent only
    # while a plan still names it; afterwards both deletes go through.
    db_session.execute(delete(User).where(User.id == user_id))
    db_session.execute(delete(Location).where(Location.id == location_id))
    db_session.execute(delete(ModelVersion).where(ModelVersion.id == version_id))

    assert count_rows(db_session, Location, Location.id == location_id) == 0
    assert count_rows(db_session, ModelVersion, ModelVersion.id == version_id) == 0
