"""Repository for the table "refresh_tokens": every query and write on it.

What the table holds (docs/database_design.md, section 4.1): one row per
refresh token the API ever issued, with the SHA-256 digest of the token and
never the token itself. After the INSERT only two columns change, each once,
from NULL to a timestamp: used_at (the token was exchanged for a successor)
and revoked_at (the token may never be used again).

The rules for WHEN each function is called are in app/services/auth.py
(Phase 3 contract, section 5). This file only knows how to run each statement.
As in every repository: no commit, no rollback, no HTTP error, no logging.

The lock. No function here locks a refresh_tokens row. The one lock of the
design is on the owning USERS row, taken by lock_user_by_token_hash() before
the token row is read. Every request that changes one account's tokens waits
there, so such requests run one after the other and always in the same order
(users first, then tokens), which is what makes a deadlock impossible.

Every timestamp written here is the "now" the caller passes in: one value per
request, so the rows of one request carry exactly the same instant.
"""

import uuid
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.models import RefreshToken, User


def lock_user_by_token_hash(session: Session, token_hash: str) -> tuple[uuid.UUID, bool] | None:
    """Lock the users row that owns this token. Return (user_id, is_active), or None.

    The statement is
        SELECT users.id, users.is_active FROM users JOIN refresh_tokens ...
        WHERE refresh_tokens.token_hash = :hash FOR NO KEY UPDATE OF users
    and it must be the FIRST statement of a refresh or a logout. A second
    request for the same account waits here until the first one commits, and
    then (isolation level READ COMMITTED) sees everything the first one wrote.

    FOR NO KEY UPDATE, not plain FOR UPDATE: it blocks other writers of the
    row but not the foreign-key check of another INSERT for the same user.

    It selects two COLUMNS, not the User object, on purpose: nothing is put
    into the session's identity map, so no stale object can be read later.
    None means that no token with this hash exists (nothing is locked then).
    """
    statement = (
        select(User.id, User.is_active)
        .join(RefreshToken, RefreshToken.user_id == User.id)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update(key_share=True, of=User)
    )
    row = session.execute(statement).one_or_none()
    if row is None:
        return None
    user_id, is_active = row
    return user_id, is_active


def get_by_token_hash(session: Session, token_hash: str) -> RefreshToken | None:
    """Return the token row with this hash, or None.

    Call it only AFTER lock_user_by_token_hash() in the same transaction, so
    that this is the first time the session loads the row and the values are
    the committed ones. The lookup uses the unique index on token_hash.
    """
    statement = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    return session.execute(statement).scalar_one_or_none()


def insert_token(
    session: Session,
    *,
    user_id: uuid.UUID,
    family_id: uuid.UUID,
    token_hash: str,
    created_at: datetime,
    expires_at: datetime,
) -> RefreshToken:
    """Insert one unused, unrevoked token row and return it.

    "token_hash" is the 64-character hex digest. A raw token is 43 characters
    and would be refused by the CHECK ck_refresh_tokens_token_hash_hex, so it
    cannot be stored by mistake.
    """
    token = RefreshToken(
        user_id=user_id,
        family_id=family_id,
        token_hash=token_hash,
        created_at=created_at,
        expires_at=expires_at,
    )
    session.add(token)
    session.flush()
    return token


def mark_used(session: Session, token: RefreshToken, *, now: datetime) -> None:
    """Record that this token was exchanged for a successor at "now"."""
    token.used_at = now
    session.flush()


def revoke_unused_siblings(
    session: Session, *, family_id: uuid.UUID, except_id: int, now: datetime
) -> int:
    """Revoke the family's other tokens that were never used. Return how many.

    After a lost response a family can hold several unused tokens. When one
    of them is used, the others are retired here, so only one line of
    succession stays alive. Rows that are used or already revoked are left
    alone: their timestamps are written once and never overwritten.
    """
    statement = (
        update(RefreshToken)
        .where(
            RefreshToken.family_id == family_id,
            RefreshToken.id != except_id,
            RefreshToken.used_at.is_(None),
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount


def later_tokens_used_at(
    session: Session, *, family_id: uuid.UUID, after_id: int
) -> list[datetime | None]:
    """Return used_at of every token of the family that was issued after "after_id".

    Inside one family a larger id means a later token (the inserts of a family
    are serialised by the users-row lock). The service reads the answer as:
    empty list = the successors no longer exist; any value set = a later token
    was used, so presenting the old one is reuse; all None = only unused
    successors exist, which is the lost-response retry.
    """
    statement = (
        select(RefreshToken.used_at)
        .where(RefreshToken.family_id == family_id, RefreshToken.id > after_id)
        .order_by(RefreshToken.id)
    )
    return list(session.execute(statement).scalars().all())


def count_live_later_tokens(session: Session, *, family_id: uuid.UUID, after_id: int) -> int:
    """Return how many tokens issued after "after_id" are neither used nor revoked.

    This number goes into the log line of an accepted retry. It is counted
    with a query of its own, and not taken from later_tokens_used_at(),
    because that function cannot see revoked_at: a sibling that was retired
    by revoke_unused_siblings() is unused but revoked, and it must not be
    counted as a live successor.
    """
    statement = (
        select(func.count())
        .select_from(RefreshToken)
        .where(
            RefreshToken.family_id == family_id,
            RefreshToken.id > after_id,
            RefreshToken.used_at.is_(None),
            RefreshToken.revoked_at.is_(None),
        )
    )
    return session.execute(statement).scalar_one()


def revoke_family(session: Session, *, family_id: uuid.UUID, now: datetime) -> int:
    """Revoke every token of one family that is not revoked yet. Return how many."""
    statement = (
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount


def revoke_all_for_user(session: Session, *, user_id: uuid.UUID, now: datetime) -> int:
    """Revoke every token of one user (all families) that is not revoked yet.

    Used when the account's credentials change (a guest gets a password) and
    when the account is deactivated. The caller must already hold the lock on
    the users row. Returns the number of rows revoked.
    """
    statement = (
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount


def purge_expired(session: Session, *, now: datetime) -> int:
    """Delete the tokens whose expires_at is before "now". Return how many.

    Called once when the API starts (app/main.py), in a session of its own.
    Only expired rows go: a used or revoked row that has not expired stays,
    because reuse detection still needs it. Nothing depends on this clean-up
    for correctness; an expired token is refused on every refresh anyway.
    """
    statement = (
        delete(RefreshToken)
        .where(RefreshToken.expires_at < now)
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount
