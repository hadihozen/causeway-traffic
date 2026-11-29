"""Repository for user_preferences and notification_settings.

Both tables hold at most one row per user: user_id is the primary key and the
foreign key at once (docs/database_design.md, section 4.1). A row does not
exist until the user's first PUT, so each table has two functions here:

  get_...     read the row, or None when the user has stored nothing yet
  upsert_...  "insert, or update if it exists", in ONE statement

Why an upsert and not "read, then insert or update": two requests of the same
user could both read "no row" and both insert, and the second would fail on
the primary key. INSERT ... ON CONFLICT DO UPDATE lets PostgreSQL decide in
one step, so a repeated or simultaneous PUT is never an error.

Why the upsert sets updated_at itself: the "onupdate" of the model is applied
to an ordinary UPDATE (one the ORM builds from a changed object, and also a
Core update() statement), but NOT to the "DO UPDATE" part of
INSERT ... ON CONFLICT, and there is no database trigger. So without the
explicit "updated_at = now()" the column would keep the time of the first
insert for ever (docs/database_design.md, section 1 "Time" and section 12.3).

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed here and no HTTP error is raised.
"""

import uuid
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import NotificationSetting, UserPreference


# ---------------------------------------------------------------------
# user_preferences
# ---------------------------------------------------------------------
def get_preferences(session: Session, user_id: uuid.UUID) -> UserPreference | None:
    """Return the stored onboarding answers of this user, or None when there is no row."""
    return session.get(UserPreference, user_id)


def upsert_preferences(
    session: Session,
    *,
    user_id: uuid.UUID,
    commuter_type: str | None,
    usual_direction: str | None,
    preferred_location_id: int | None,
    usual_travel_period: str | None,
    onboarding_completed: bool,
) -> UserPreference:
    """Create this user's row or replace every column of it, and return the stored row.

    None is written as NULL ("not answered"), also over an earlier answer: a
    PUT replaces the whole row.
    """
    # Every column except the key and updated_at. The same dictionary is used
    # for the INSERT and for the UPDATE part, so the two can never disagree.
    values: dict[str, Any] = {
        "commuter_type": commuter_type,
        "usual_direction": usual_direction,
        "preferred_location_id": preferred_location_id,
        "usual_travel_period": usual_travel_period,
        "onboarding_completed": onboarding_completed,
    }
    statement = (
        pg_insert(UserPreference)
        .values(user_id=user_id, **values)
        .on_conflict_do_update(
            # The primary key is the conflict target: "a row for this user exists".
            index_elements=[UserPreference.user_id],
            # The upsert sets updated_at ITSELF (see the module text).
            set_={**values, "updated_at": func.now()},
        )
        # RETURNING hands back the row as PostgreSQL stored it, updated_at
        # included, so no second SELECT is needed.
        .returning(UserPreference)
    )
    # populate_existing: if this session already holds the user's row (read
    # earlier in the same request), overwrite that object with the returned
    # values instead of handing back the stale one.
    return session.execute(statement, execution_options={"populate_existing": True}).scalar_one()


# ---------------------------------------------------------------------
# notification_settings
# ---------------------------------------------------------------------
def get_notification_settings(session: Session, user_id: uuid.UUID) -> NotificationSetting | None:
    """Return the stored alert settings of this user, or None when there is no row."""
    return session.get(NotificationSetting, user_id)


def upsert_notification_settings(
    session: Session,
    *,
    user_id: uuid.UUID,
    high_congestion_enabled: bool,
    wait_threshold_enabled: bool,
    wait_threshold_minutes: int | None,
    weather_enabled: bool,
    holiday_surge_enabled: bool,
) -> NotificationSetting:
    """Create this user's row or replace its five settings, and return the stored row.

    push_token is deliberately not among the values: the app raises local
    notifications, so the column is never written (docs/architecture.md,
    decision 14). An upsert leaves whatever it holds untouched.
    """
    values: dict[str, Any] = {
        "high_congestion_enabled": high_congestion_enabled,
        "wait_threshold_enabled": wait_threshold_enabled,
        "wait_threshold_minutes": wait_threshold_minutes,
        "weather_enabled": weather_enabled,
        "holiday_surge_enabled": holiday_surge_enabled,
    }
    statement = (
        pg_insert(NotificationSetting)
        .values(user_id=user_id, **values)
        .on_conflict_do_update(
            index_elements=[NotificationSetting.user_id],
            # The upsert sets updated_at ITSELF (see the module text).
            set_={**values, "updated_at": func.now()},
        )
        .returning(NotificationSetting)
    )
    return session.execute(statement, execution_options={"populate_existing": True}).scalar_one()
