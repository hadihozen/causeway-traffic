"""Service for the /users endpoints: profile, preferences and notification settings.

The layers of the backend go one way only:

    router (app/api/v1/users.py)  ->  this service  ->  repositories  ->  models

The router checks who is asking and what was sent. This service decides what
the request means and owns the transaction. The repositories run the SQL.

Rules followed by every function here:

- The row that is read or written is always the row of the signed-in user
  ("user", loaded from the access token by app/api/deps.py). No value from a
  request body or a path is ever used as a user id, so one user can never
  reach another user's row.
- A function that writes calls session.commit() exactly once, as its last
  database action. A function that only reads does not commit.
- Reading with no stored row returns the defaults of
  docs/database_design.md, section 4.1 (nothing answered, every alert off)
  and writes nothing. The row is created by the first PUT.
- After commit() SQLAlchemy forgets the loaded values of its objects, so the
  answer is built from plain values BEFORE the commit.
- Log lines name the user by id only. A display name is personal data and is
  never logged.
"""

from sqlalchemy.orm import Session

from app.core.errors import ValidationFailedError, validation_detail
from app.core.logging import get_logger
from app.models import NotificationSetting, User, UserPreference

# The repositories are used through their modules ("preferences_repo.xxx"),
# not by importing single functions. A test can then replace one function on
# the module and this service really calls the replacement.
from app.repositories import locations as locations_repo
from app.repositories import preferences as preferences_repo
from app.schemas.users import (
    NotificationSettingsResponse,
    NotificationSettingsUpdate,
    PreferencesResponse,
    PreferencesUpdate,
)

logger = get_logger(__name__)


# ---------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------
def update_profile(session: Session, *, user: User, display_name: str | None) -> User:
    """Set (or, with None, clear) the display name of this user and return the stored row.

    Only display_name can be changed here. E-mail, password, role, is_guest
    and is_active have no endpoint in Phase 3.
    """
    # "user" was loaded by this request's session, so changing the attribute
    # is enough: at commit the ORM sends one UPDATE, and because the UPDATE
    # comes from the ORM the model's onupdate sets users.updated_at as well.
    # If the name is the same as before, nothing changed and no UPDATE is sent.
    user.display_name = display_name
    session.commit()
    # commit() expired the object. refresh() reads the row again now, while
    # the session is open, so the router gets an object with loaded values.
    session.refresh(user)
    logger.info("profile updated user_id=%s", user.id)
    return user


# ---------------------------------------------------------------------
# Preferences (the onboarding answers)
# ---------------------------------------------------------------------
def _preferences_response(session: Session, row: UserPreference) -> PreferencesResponse:
    """Build the answer from a stored row, turning the checkpoint id back into its code."""
    checkpoint_code: str | None = None
    if row.preferred_location_id is not None:
        location = locations_repo.get_location_by_id(session, row.preferred_location_id)
        # The foreign key (ON DELETE RESTRICT) guarantees the checkpoint exists.
        # The "is not None" keeps the type checker and a hand-edited database
        # from turning a missing row into a crash.
        checkpoint_code = location.code if location is not None else None
    return PreferencesResponse(
        commuter_type=row.commuter_type,
        usual_direction=row.usual_direction,
        preferred_checkpoint_code=checkpoint_code,
        usual_travel_period=row.usual_travel_period,
        onboarding_completed=row.onboarding_completed,
        updated_at=row.updated_at,
    )


def get_preferences(session: Session, *, user: User) -> PreferencesResponse:
    """Return this user's onboarding answers, or the defaults when nothing is stored yet.

    The defaults are "not answered" for the four questions and
    onboarding_completed = false (the column default). updated_at is None,
    which is how the app can tell defaults from a stored row. No row is
    created by reading.
    """
    row = preferences_repo.get_preferences(session, user.id)
    if row is None:
        return PreferencesResponse(
            commuter_type=None,
            usual_direction=None,
            preferred_checkpoint_code=None,
            usual_travel_period=None,
            onboarding_completed=False,
            updated_at=None,
        )
    return _preferences_response(session, row)


def update_preferences(
    session: Session, *, user: User, payload: PreferencesUpdate
) -> PreferencesResponse:
    """Store this user's onboarding answers (create the row or replace all of it).

    Raises ValidationFailedError (422, error type "unknown_checkpoint") when
    preferred_checkpoint_code names no checkpoint. Nothing is written then.
    """
    # The client names a checkpoint by its code; the table stores locations.id.
    preferred_location_id: int | None = None
    if payload.preferred_checkpoint_code is not None:
        location = locations_repo.get_location_by_code(session, payload.preferred_checkpoint_code)
        if location is None:
            # A schema cannot know which codes exist, so this check lives here.
            # It runs before the upsert: without it the foreign key could not
            # even be filled in, and the app would get no usable reason.
            raise ValidationFailedError(
                details=[
                    validation_detail(
                        ("body", "preferred_checkpoint_code"),
                        "Unknown checkpoint code.",
                        "unknown_checkpoint",
                    )
                ]
            )
        preferred_location_id = location.id

    row = preferences_repo.upsert_preferences(
        session,
        user_id=user.id,
        commuter_type=payload.commuter_type,
        usual_direction=payload.usual_direction,
        preferred_location_id=preferred_location_id,
        usual_travel_period=payload.usual_travel_period,
        onboarding_completed=payload.onboarding_completed,
    )
    # Plain values first, commit second (see the module text).
    response = _preferences_response(session, row)
    user_id = user.id
    session.commit()
    logger.info("preferences stored user_id=%s", user_id)
    return response


# ---------------------------------------------------------------------
# Notification settings
# ---------------------------------------------------------------------
def _notification_settings_response(row: NotificationSetting) -> NotificationSettingsResponse:
    """Build the answer from a stored row. push_token is left out on purpose."""
    return NotificationSettingsResponse(
        high_congestion_enabled=row.high_congestion_enabled,
        wait_threshold_enabled=row.wait_threshold_enabled,
        wait_threshold_minutes=row.wait_threshold_minutes,
        weather_enabled=row.weather_enabled,
        holiday_surge_enabled=row.holiday_surge_enabled,
        updated_at=row.updated_at,
    )


def get_notification_settings(session: Session, *, user: User) -> NotificationSettingsResponse:
    """Return this user's alert settings, or the defaults when nothing is stored yet.

    The defaults are the column defaults of notification_settings: every
    alert off and no threshold (the design carries no invented number of
    minutes). updated_at is None. No row is created by reading.
    """
    row = preferences_repo.get_notification_settings(session, user.id)
    if row is None:
        return NotificationSettingsResponse(
            high_congestion_enabled=False,
            wait_threshold_enabled=False,
            wait_threshold_minutes=None,
            weather_enabled=False,
            holiday_surge_enabled=False,
            updated_at=None,
        )
    return _notification_settings_response(row)


def update_notification_settings(
    session: Session, *, user: User, payload: NotificationSettingsUpdate
) -> NotificationSettingsResponse:
    """Store this user's alert settings (create the row or replace all five values).

    The schema has already refused "threshold alert on" without a number of
    minutes and a number outside 1 to 600, so the two CHECK constraints of
    the table cannot fail here.
    """
    row = preferences_repo.upsert_notification_settings(
        session,
        user_id=user.id,
        high_congestion_enabled=payload.high_congestion_enabled,
        wait_threshold_enabled=payload.wait_threshold_enabled,
        wait_threshold_minutes=payload.wait_threshold_minutes,
        weather_enabled=payload.weather_enabled,
        holiday_surge_enabled=payload.holiday_surge_enabled,
    )
    # Plain values first, commit second (see the module text).
    response = _notification_settings_response(row)
    user_id = user.id
    session.commit()
    logger.info("notification settings stored user_id=%s", user_id)
    return response
