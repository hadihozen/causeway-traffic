"""Router for /api/v1/users: profile, preferences and notification settings.

Six endpoints, three resources, each read with GET and replaced with PUT:

    GET /users/profile                  PUT /users/profile
    GET /users/preferences              PUT /users/preferences
    GET /users/notification-settings    PUT /users/notification-settings

All six need a valid access token of an active user ("CurrentUser"). A guest
may use them too: onboarding happens before registration, and a guest who
registers later keeps the same users row, so the stored answers stay.

What this file does and does not do:

- It declares the path, the request and response shapes and the possible
  errors (which is also what /docs shows).
- It runs no query and never commits. Each function hands the session and
  the signed-in user to app/services/users.py.
- The user is always the one the token belongs to. There is no user id in a
  path or a body, so nobody can read or change another user's data here.
- Endpoints are plain "def" functions: the database access is synchronous,
  and FastAPI runs such functions in a worker thread.
"""

from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.schemas.common import UserResponse, error_responses
from app.schemas.users import (
    NotificationSettingsResponse,
    NotificationSettingsUpdate,
    PreferencesResponse,
    PreferencesUpdate,
    ProfileUpdate,
)
from app.services import users as users_service

router = APIRouter(prefix="/users", tags=["users"])


# ---------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------
@router.get(
    "/profile",
    response_model=UserResponse,
    summary="Read the profile of the signed-in user",
    responses=error_responses(401),
)
def read_profile(current_user: CurrentUser) -> UserResponse:
    """Return the account the access token belongs to.

    For a guest, `email` is null and `is_guest` is true.
    """
    # CurrentUser already loaded the users row in this request, so there is
    # nothing left to ask the database.
    return UserResponse.model_validate(current_user)


@router.put(
    "/profile",
    response_model=UserResponse,
    summary="Change the display name",
    responses=error_responses(401, 422),
)
def update_profile(body: ProfileUpdate, current_user: CurrentUser, db: DbSession) -> UserResponse:
    """Set the display name (1 to 80 characters) or clear it with null.

    Nothing else of the account can be changed through this endpoint.
    Returns the profile after the change.
    """
    user = users_service.update_profile(db, user=current_user, display_name=body.display_name)
    # Built here, while the session is still open: an ORM object is never
    # handed to FastAPI to be read after the request's session was closed.
    return UserResponse.model_validate(user)


# ---------------------------------------------------------------------
# Preferences (the onboarding answers)
# ---------------------------------------------------------------------
@router.get(
    "/preferences",
    response_model=PreferencesResponse,
    summary="Read the onboarding answers",
    responses=error_responses(401),
)
def read_preferences(current_user: CurrentUser, db: DbSession) -> PreferencesResponse:
    """Return the stored onboarding answers.

    When nothing has been stored yet, the defaults are returned (every answer
    null, `onboarding_completed` false, `updated_at` null) and no row is created.
    """
    return users_service.get_preferences(db, user=current_user)


@router.put(
    "/preferences",
    response_model=PreferencesResponse,
    summary="Store the onboarding answers",
    responses=error_responses(401, 422),
)
def update_preferences(
    body: PreferencesUpdate, current_user: CurrentUser, db: DbSession
) -> PreferencesResponse:
    """Replace the onboarding answers. All five keys are required; null means "not answered".

    A checkpoint is named by its code (see `GET /traffic/checkpoints`). A code
    that names no checkpoint is a 422 with the error type `unknown_checkpoint`.
    Returns the stored answers.
    """
    return users_service.update_preferences(db, user=current_user, payload=body)


# ---------------------------------------------------------------------
# Notification settings
# ---------------------------------------------------------------------
@router.get(
    "/notification-settings",
    response_model=NotificationSettingsResponse,
    summary="Read the alert settings",
    responses=error_responses(401),
)
def read_notification_settings(
    current_user: CurrentUser, db: DbSession
) -> NotificationSettingsResponse:
    """Return the stored alert settings.

    When nothing has been stored yet, the defaults are returned (every alert
    off, no threshold, `updated_at` null) and no row is created.
    """
    return users_service.get_notification_settings(db, user=current_user)


@router.put(
    "/notification-settings",
    response_model=NotificationSettingsResponse,
    summary="Store the alert settings",
    responses=error_responses(401, 422),
)
def update_notification_settings(
    body: NotificationSettingsUpdate, current_user: CurrentUser, db: DbSession
) -> NotificationSettingsResponse:
    """Replace the alert settings. All five keys are required.

    `wait_threshold_minutes` (1 to 600) must be given when
    `wait_threshold_enabled` is true. Returns the stored settings.
    """
    return users_service.update_notification_settings(db, user=current_user, payload=body)
