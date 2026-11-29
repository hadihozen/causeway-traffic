"""Repository for the table "users": every query and write the auth code needs.

A repository function takes the session first and plain values after it, runs
ONE statement (or one small unit of work) and returns plain results. The rules
that hold for every function in this file:

- Nothing here commits or rolls back. The service that called the function
  owns the transaction (app/services/auth.py).
- Nothing here raises an HTTP error. A function says "no row" with None or
  False, and the service decides what that means for the caller.
- Nothing here logs. The values that pass through (an e-mail address, a
  password hash) must never reach a log.

Three of the UPDATE statements below do two jobs at once: they change the row
AND they take PostgreSQL's row lock on it until the transaction ends. The auth
service relies on that lock, so that two requests for the same account run one
after the other (Phase 3 contract, rule RT-5). They are written as Core
statements with a WHERE clause that states the condition ("AND is_guest",
"AND is_active"), because PostgreSQL re-checks that WHERE clause after it has
waited for another transaction. A check done in Python before the UPDATE could
be out of date by the time the UPDATE runs.
"""

import uuid
from datetime import datetime
from typing import Any, Final

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import User

# The unique index on lower(email) (docs/database_design.md, section 4.1). A
# duplicate address is recognised by this NAME, never by reading the text of
# the database's error message.
EMAIL_UNIQUE_INDEX: Final[str] = "uq_users_email_lower"


def get_user_by_id(session: Session, user_id: uuid.UUID) -> User | None:
    """Return the user with this id, or None."""
    return session.get(User, user_id)


def get_user_by_email(session: Session, email: str) -> User | None:
    """Return the user with this e-mail address, or None.

    "email" must already be normalised (stripped and lower-cased). The
    comparison is written as lower(users.email) = :email because that is the
    exact expression of the unique index uq_users_email_lower, so PostgreSQL
    can answer it from the index, and two spellings that differ only in letter
    case always find the same row.
    """
    statement = select(User).where(func.lower(User.email) == email)
    return session.execute(statement).scalar_one_or_none()


def create_guest_user(session: Session, *, now: datetime) -> User:
    """Insert a guest: no e-mail, no password hash, role "user". Return the new row.

    flush() sends the INSERT at once, so the id PostgreSQL generated is known
    to the caller. No other transaction can see the row before the commit,
    which is why a new row needs no extra lock.
    """
    user = User(
        is_guest=True,
        email=None,
        password_hash=None,
        role="user",
        last_login_at=now,
    )
    session.add(user)
    session.flush()
    return user


def create_registered_user(
    session: Session,
    *,
    email: str,
    password_hash: str,
    display_name: str | None,
    now: datetime,
) -> User:
    """Insert a registered user and return the new row.

    "email" is already normalised and "password_hash" is already an Argon2id
    hash; this function never sees a plain password. If another request
    registered the same address a moment earlier, the unique index refuses the
    INSERT and flush() raises IntegrityError. That error is NOT caught here:
    the service catches it and asks is_email_unique_violation().
    """
    user = User(
        is_guest=False,
        email=email,
        password_hash=password_hash,
        display_name=display_name,
        last_login_at=now,
    )
    session.add(user)
    session.flush()
    return user


def upgrade_guest(
    session: Session,
    *,
    user_id: uuid.UUID,
    email: str,
    password_hash: str,
    display_name: str | None,
    now: datetime,
) -> bool:
    """Turn the guest row "user_id" into a registered account, in place.

    One UPDATE sets the e-mail, the hash and is_guest = false together, so the
    two guest CHECK constraints hold before and after it, and the id never
    changes (the user's preferences and plans stay attached). display_name is
    written only when one was supplied; otherwise the guest's name is kept.

    "AND is_guest" is the safety catch for two simultaneous upgrades of one
    guest: the second UPDATE waits for the first, then finds is_guest = false
    and changes nothing. "AND is_active" is the same catch for a deactivation
    that commits while this request is hashing the password: the UPDATE then
    finds is_active = false and changes nothing, so a deactivated account
    never gets an e-mail address, a password or a new token family. Returns
    True when exactly one row changed.

    updated_at is written explicitly to state the intent; SQLAlchemy's
    "onupdate" would add it to this Core UPDATE anyway. synchronize_session=
    False tells SQLAlchemy not to patch User objects that are already loaded;
    the commit that follows expires them.
    """
    values: dict[str, Any] = {
        "email": email,
        "password_hash": password_hash,
        "is_guest": False,
        "updated_at": func.now(),
        "last_login_at": now,
    }
    if display_name is not None:
        values["display_name"] = display_name

    statement = (
        update(User)
        .where(User.id == user_id, User.is_guest, User.is_active)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    result = session.execute(statement)
    return result.rowcount == 1


def touch_last_login(session: Session, *, user_id: uuid.UUID, now: datetime) -> bool:
    """Record a login on an ACTIVE user. Returns True when exactly one row changed.

    This UPDATE is what locks the users row for a login, and it is also the
    final check that the account is still active. If a deactivation commits
    while this statement waits for the row, PostgreSQL re-checks
    "AND is_active" on the new row version and changes nothing, so the login
    sees False and issues no token.
    """
    statement = (
        update(User)
        .where(User.id == user_id, User.is_active)
        .values(last_login_at=now, updated_at=func.now())
        .execution_options(synchronize_session=False)
    )
    result = session.execute(statement)
    return result.rowcount == 1


def set_user_inactive(session: Session, *, user_id: uuid.UUID) -> bool:
    """Set is_active = false on this user. Returns True when the row exists.

    The caller must revoke the user's refresh tokens in the same transaction
    (app.repositories.refresh_tokens.revoke_all_for_user); this UPDATE holds
    the row lock that makes that safe.
    """
    statement = (
        update(User)
        .where(User.id == user_id)
        .values(is_active=False, updated_at=func.now())
        .execution_options(synchronize_session=False)
    )
    result = session.execute(statement)
    return result.rowcount == 1


def is_email_unique_violation(error: IntegrityError) -> bool:
    """Say whether this IntegrityError is "that e-mail address is already taken".

    SQLAlchemy keeps the driver's own exception in error.orig, and psycopg
    puts the name of the violated constraint in .diag.constraint_name. Only
    that name is read. The text of the error is never looked at, formatted or
    logged, because it contains the e-mail address and the password hash of
    the refused INSERT.
    """
    diagnostics = getattr(error.orig, "diag", None)
    return getattr(diagnostics, "constraint_name", None) == EMAIL_UNIQUE_INDEX
