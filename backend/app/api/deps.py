"""Dependencies of the endpoints: the database session, the request time and the current user.

A "dependency" is a function FastAPI calls before an endpoint and whose result
it hands to the endpoint as an argument. An endpoint asks for one by its
annotated type, for example:

    @router.get("/me")
    def read_me(user: CurrentUser, db: DbSession) -> UserResponse: ...

Rules that this file keeps (Phase 3 contract, section 3.4):

- One database session per request. Every dependency and every endpoint asks
  for DbSession; FastAPI calls get_db once per request and gives the same
  session to all of them.
- One timestamp per request (RequestTime), so every row written by one
  request carries the same time.
- The users row is read from the database in EVERY request. The role, the
  guest flag and the active flag come from that row, never from the token:
  the token has no such claim. Deactivating an account or changing a role
  therefore takes effect at the very next request.
- Routers import these names from here only (never get_db from
  app/database/session.py directly), so a test that replaces the session
  replaces it everywhere.

This module runs no query of its own except loading the one users row by its
primary key, and it imports nothing from app/repositories.

Phase 6 adds refuse_in_demo_mode: a dependency of the observation WRITE
routes that answers 403 demo_mode_read_only when this API serves the
demonstration database (contract ERR6-3).
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import (
    AccountInactiveError,
    DemoModeReadOnlyError,
    GuestNotAllowedError,
    InsufficientRoleError,
    InvalidAccessTokenError,
    NotAuthenticatedError,
)
from app.core.security import decode_access_token

# Re-exported UNCHANGED: this is the same function object as in
# app/database/session.py. Tests replace the session with
# app.dependency_overrides[get_db], and that key must match every use.
from app.database.session import get_db
from app.models import User
from app.models.vocab import ROLES

# This object is here for the documentation pages only: it is what makes
# Swagger show the "Authorize" button and a padlock on protected endpoints.
# auto_error=False stops it from answering by itself; the header is read by
# get_bearer_token below, because this class cannot tell "no header" from
# "a header with an empty token".
bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="AccessToken",
    description=(
        "Paste the access_token returned by POST /auth/login, /auth/register or "
        "/auth/guest. It is sent as the header 'Authorization: Bearer <access_token>'."
    ),
)


def get_app_settings(request: Request) -> Settings:
    """Return the settings stored on the application by create_app().

    Used by GET /health and, from Phase 6, by the observation routes (through
    SettingsDep). Token code and the database engine read get_settings()
    themselves.
    """
    return request.app.state.settings


def get_now() -> datetime:
    """Return datetime.now(UTC): the ONE timestamp of this request.

    FastAPI calls a dependency once per request, so everything in the request
    that asks for RequestTime gets this same value.
    """
    return datetime.now(UTC)


DbSession = Annotated[Session, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
RequestTime = Annotated[datetime, Depends(get_now)]


def get_bearer_token(
    request: Request,
    _credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str | None:
    """Return the access token of the request, or None when no Authorization header was sent.

    Raises InvalidAccessTokenError when the header is present but is not
    "Bearer <non-empty token>". "No header" and "an unusable header" are
    different cases on purpose: POST /auth/register treats the first as "a new
    visitor" and must refuse the second.

    The second parameter is ignored; it exists only for the documentation
    pages (see bearer_scheme above).
    """
    header = request.headers.get("Authorization")
    if header is None:
        return None

    # "Bearer abc" is split at the first space into the scheme and the rest.
    scheme, _, rest = header.partition(" ")
    token = rest.strip()
    if scheme.lower() != "bearer" or not token:
        raise InvalidAccessTokenError()
    return token


BearerToken = Annotated[str | None, Depends(get_bearer_token)]


def resolve_user(db: Session, token: str) -> User:
    """Check the token, load its users row and refuse a missing or inactive user.

    Raises AccessTokenExpiredError, InvalidAccessTokenError or AccountInactiveError.
    """
    user_id = decode_access_token(token)
    # The session is new in every request, so this is one SELECT on "users"
    # each time: the row, not the token, says who the user is now.
    user = db.get(User, user_id)
    if user is None:
        # A deleted account looks like a bad token; the caller learns nothing more.
        raise InvalidAccessTokenError()
    if not user.is_active:
        raise AccountInactiveError()
    return user


def get_current_user(token: BearerToken, db: DbSession) -> User:
    """Return the signed-in user (guest or registered).

    Raises NotAuthenticatedError when no Authorization header was sent, and
    whatever resolve_user raises otherwise.
    """
    if token is None:
        raise NotAuthenticatedError()
    return resolve_user(db, token)


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_optional_current_user(token: BearerToken, db: DbSession) -> User | None:
    """Return the signed-in user, or None ONLY when no Authorization header was sent.

    A header that is present but unusable (empty, malformed, expired, inactive
    user) is still a 401, never None.
    """
    if token is None:
        return None
    return resolve_user(db, token)


OptionalCurrentUser = Annotated[User | None, Depends(get_optional_current_user)]


def require_registered_user(user: CurrentUser) -> User:
    """Return the signed-in user; raise GuestNotAllowedError when it is a guest."""
    if user.is_guest:
        raise GuestNotAllowedError()
    return user


RegisteredUser = Annotated[User, Depends(require_registered_user)]


def require_roles(*roles: str) -> Callable[..., User]:
    """Return a dependency that lets only users with one of these roles through.

    Used as Depends(require_roles("admin")). The returned dependency raises
    InsufficientRoleError for any other role.

    Raises ValueError here, when the route is defined, for an empty list or
    for a value that is not in vocab.ROLES, so a typing mistake in a role
    name is found when the API starts and not by a user who is wrongly let in
    or locked out.
    """
    if not roles:
        raise ValueError("require_roles() needs at least one role")
    unknown = [role for role in roles if role not in ROLES]
    if unknown:
        raise ValueError(
            f"require_roles() got {unknown!r}; the roles of app/models/vocab.py are "
            f"{', '.join(ROLES)}"
        )
    allowed = frozenset(roles)

    def check_role(user: CurrentUser) -> User:
        # user.role was read from the users row in this request.
        if user.role not in allowed:
            raise InsufficientRoleError()
        return user

    return check_role


def refuse_in_demo_mode(settings: SettingsDep) -> None:
    """Raise DemoModeReadOnlyError when this API serves the demonstration database.

    Used as dependencies=[Depends(refuse_in_demo_mode)] on the observation
    write routes. It needs no token, so in demonstration mode even an
    anonymous write is answered 403 before anything is read or written.
    """
    if settings.database_mode == "demo":
        raise DemoModeReadOnlyError()
