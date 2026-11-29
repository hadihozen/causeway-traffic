"""Request and response shapes of the /users endpoints.

Three small resources, each read with GET and replaced with PUT:

  profile                 users.display_name (the answer is a UserResponse,
                          defined in app/schemas/common.py)
  preferences             the onboarding answers (table user_preferences)
  notification settings   the alert switches (table notification_settings)

Rules that hold for every request shape here (the "...Update" classes):

- A PUT replaces the whole resource, so every key is required. A key may
  carry null where the column allows NULL, but it may not be left out: a
  forgotten field would otherwise silently reset a stored answer.
- extra="forbid": an unknown key is a 422. A typing mistake in the app is
  found at once, and fields that must never be set this way (email, role,
  is_guest, push_token) are refused by name.
- The limits are the limits of the database (docs/database_design.md,
  section 4.1): the vocabularies and the 1 to 600 minute range repeat the
  CHECK constraints. A bad value is therefore refused here with a 422 and a
  readable reason, and never reaches PostgreSQL as a constraint error.
- Booleans and the number of minutes use pydantic's strict types. FastAPI
  validates a body in "lax" mode, where a plain bool would accept "yes" and 1
  and a plain int would accept "5", 5.0 and true. With StrictBool and
  StrictInt only a JSON true / false is a switch and only a JSON whole number
  is a number of minutes.

The response shapes use plain bool and int: they describe what the database
holds, and nothing is being parsed.
"""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from app.schemas.common import (
    CheckpointCode,
    CommuterType,
    Direction,
    DisplayName,
    UsualTravelPeriod,
)

# ck_notification_settings_wait_threshold_range: 1 to 600 minutes, both included.
WAIT_THRESHOLD_MIN_MINUTES: int = 1
WAIT_THRESHOLD_MAX_MINUTES: int = 600


# ---------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------
class ProfileUpdate(BaseModel):
    """Body of PUT /users/profile. Only the display name can be changed."""

    model_config = ConfigDict(extra="forbid")

    # No default, so the key is required. null clears the name. A text is
    # stripped and must then have 1 to 80 characters and no control character
    # (the DisplayName type; users.display_name is VARCHAR(80)).
    display_name: DisplayName | None = Field(
        description="The name shown in the app: 1 to 80 characters. null clears it.",
    )


# ---------------------------------------------------------------------
# Preferences (the onboarding answers)
# ---------------------------------------------------------------------
class PreferencesUpdate(BaseModel):
    """Body of PUT /users/preferences. All five keys are required; null means "not answered"."""

    model_config = ConfigDict(extra="forbid")

    commuter_type: CommuterType | None = Field(
        description="How often the user crosses. null: not answered.",
    )
    usual_direction: Direction | None = Field(
        description="The direction the user usually travels. null: not answered.",
    )
    # The client names a checkpoint by its code. The service turns the code
    # into locations.id; a code that matches the pattern but names no
    # checkpoint is a 422 there (error type "unknown_checkpoint").
    preferred_checkpoint_code: CheckpointCode | None = Field(
        description=(
            "Code of the preferred checkpoint (WOODLANDS, TUAS, JB_CIQ or SECOND_LINK), "
            "as returned by GET /traffic/checkpoints. null: no preference."
        ),
    )
    usual_travel_period: UsualTravelPeriod | None = Field(
        description="The time of day the user usually travels. null: not answered.",
    )
    onboarding_completed: StrictBool = Field(
        description="true once the user has finished the onboarding screens.",
    )


class PreferencesResponse(BaseModel):
    """The stored onboarding answers, or the defaults when nothing is stored yet."""

    commuter_type: CommuterType | None
    usual_direction: Direction | None
    preferred_checkpoint_code: str | None
    usual_travel_period: UsualTravelPeriod | None
    onboarding_completed: bool
    # None tells the app that no row exists yet: it is looking at defaults.
    updated_at: datetime | None


# ---------------------------------------------------------------------
# Notification settings
# ---------------------------------------------------------------------
class NotificationSettingsUpdate(BaseModel):
    """Body of PUT /users/notification-settings. All five keys are required.

    The API only stores these choices. The alerts themselves are raised by the
    app as local notifications (docs/architecture.md, decision 14); the server
    sends nothing.
    """

    model_config = ConfigDict(extra="forbid")

    high_congestion_enabled: StrictBool = Field(
        description="Switch of the high-congestion alert.",
    )
    wait_threshold_enabled: StrictBool = Field(
        description="Switch of the waiting-time threshold alert.",
    )
    # No default: the key is required and may be null. The range repeats
    # ck_notification_settings_wait_threshold_range; it also keeps the value
    # far inside what a SMALLINT column can hold.
    wait_threshold_minutes: StrictInt | None = Field(
        ge=WAIT_THRESHOLD_MIN_MINUTES,
        le=WAIT_THRESHOLD_MAX_MINUTES,
        description=(
            "The waiting time, in whole minutes (1 to 600), above which the threshold "
            "alert fires. Required (not null) when wait_threshold_enabled is true."
        ),
    )
    weather_enabled: StrictBool = Field(
        description="Switch of the weather-disruption alert.",
    )
    holiday_surge_enabled: StrictBool = Field(
        description="Switch of the public-holiday traffic-surge alert.",
    )

    @model_validator(mode="after")
    def threshold_is_set_when_enabled(self) -> Self:
        """Refuse "threshold alert on" without a threshold.

        The database has the same rule (ck_notification_settings_threshold_set).
        Checking it here gives the app a 422 that says what is wrong; the
        CHECK stays as the last line of defence and is never the first.
        The other way round is allowed: a switched-off alert may keep its
        number, so switching it on again does not lose what the user chose.
        """
        if self.wait_threshold_enabled and self.wait_threshold_minutes is None:
            raise ValueError(
                "wait_threshold_minutes is required when wait_threshold_enabled is true"
            )
        return self


class NotificationSettingsResponse(BaseModel):
    """The stored alert settings, or the defaults (everything off) when nothing is stored yet.

    There is no push_token here: the column is never written and never returned.
    """

    high_congestion_enabled: bool
    wait_threshold_enabled: bool
    wait_threshold_minutes: int | None
    weather_enabled: bool
    holiday_surge_enabled: bool
    # None tells the app that no row exists yet: it is looking at defaults.
    updated_at: datetime | None
