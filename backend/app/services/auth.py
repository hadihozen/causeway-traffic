"""Auth service: guest accounts, registration, login, session renewal and logout.

Where this file sits: a router (app/api/v1/auth.py) calls ONE function here
per request, and the functions here call the repositories
(app/repositories/users.py and refresh_tokens.py) for every SQL statement.
The service decides, the repositories execute.

The two tokens (docs/architecture.md, section 4.1):

- The ACCESS token is a signed JWT that lives 30 minutes. It carries the
  user's id and nothing else. Role and guest status are read from the users
  row on every request.
- The REFRESH token is a random text that lives 60 days. The app sends it to
  POST /auth/refresh to get a new pair when the access token has expired. The
  database stores only its SHA-256 digest, so a copy of the table is useless
  to a thief. Every refresh retires the presented token and issues a
  successor ("rotation"). All tokens that descend from one guest creation,
  login or registration share a family_id.

Rules every function here follows (Phase 3 contract, sections 5 and 7):

- One timestamp. "now" is the request's one timestamp. Every column written
  in a request (created_at, expires_at, used_at, revoked_at, last_login_at)
  and the expiry comparison use it. Nothing here asks the clock itself.
- The service commits, exactly once, as its last database action on the
  success path. A branch that must KEEP a change and still refuse the request
  (a revoked or reused refresh token) commits first and raises afterwards;
  otherwise the revocation would be rolled back when the request's session is
  closed, and reuse detection would silently never happen.
- Lock first. Every path that changes one user's refresh tokens first holds
  PostgreSQL's row lock on that users row, so two requests for one account
  run one after the other. Which statement takes the lock is noted in each
  function.
- No slow work under a lock. A password is hashed or verified BEFORE the
  statement that locks the row.
- Nothing secret is logged. Log lines carry user_id and family_id only:
  never a password, a hash, a token, an e-mail address, or the text of a
  database error.
- The plain values that are returned (IssuedTokens) are taken before the
  commit, because a commit expires every loaded object.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.core.errors import (
    AccountInactiveError,
    AlreadyRegisteredError,
    EmailAlreadyRegisteredError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
)
from app.core.logging import get_logger
from app.models import User

# The repositories are imported as MODULES and called through them
# (users_repo.get_user_by_email(...)). A test can then replace one function
# with monkeypatch.setattr(app.repositories.users, "...", fake) and this
# service really uses the replacement. "from ... import get_user_by_email"
# would keep a private copy of the original function here.
from app.repositories import refresh_tokens as refresh_tokens_repo
from app.repositories import users as users_repo

logger = get_logger(__name__)

# A lost-response retry (see refresh_session) adds one more unused successor
# to the family each time. A few can happen on a bad connection; more than
# this many after a retry is logged as a WARNING, because repeating the same
# used token is also what someone holding a stolen token would do.
RETRY_WARNING_THRESHOLD: Final[int] = 3


@dataclass(frozen=True, slots=True)
class IssuedTokens:
    """One freshly issued pair, as plain values that are safe to use after the commit.

    repr=False keeps the two token texts out of repr() and str(), so the
    object can appear in a debugger or an error report without leaking them.
    """

    access_token: str = field(repr=False)
    # The RAW refresh token. It exists only in memory and in the response body.
    refresh_token: str = field(repr=False)
    expires_in: int
    user_id: uuid.UUID
    family_id: uuid.UUID


def _issue_tokens(
    session: Session, *, user_id: uuid.UUID, family_id: uuid.UUID, now: datetime
) -> IssuedTokens:
    """Insert one refresh-token row and sign one access token. Does not commit.

    The raw refresh token is generated here, hashed, and only the hash goes
    to the repository. The raw value leaves this function inside IssuedTokens
    and nowhere else.
    """
    raw_refresh_token = security.generate_refresh_token()
    refresh_tokens_repo.insert_token(
        session,
        user_id=user_id,
        family_id=family_id,
        token_hash=security.hash_refresh_token(raw_refresh_token),
        created_at=now,
        expires_at=security.refresh_token_expires_at(now),
    )
    return IssuedTokens(
        access_token=security.create_access_token(user_id, now=now),
        refresh_token=raw_refresh_token,
        expires_in=security.access_token_ttl_seconds(),
        user_id=user_id,
        family_id=family_id,
    )


def create_guest(session: Session, *, now: datetime) -> IssuedTokens:
    """Create a guest account and its first token family.

    The INSERT of the users row is its own protection: no other transaction
    can see the row before the commit, so nothing else has to be locked.
    """
    user = users_repo.create_guest_user(session, now=now)
    tokens = _issue_tokens(session, user_id=user.id, family_id=uuid.uuid4(), now=now)
    session.commit()
    logger.info("guest created user_id=%s family_id=%s", tokens.user_id, tokens.family_id)
    return tokens


def register(
    session: Session,
    *,
    email: str,
    password: str,
    display_name: str | None,
    current_user: User | None,
    now: datetime,
) -> IssuedTokens:
    """Register an account, or turn the calling guest into a registered account.

    current_user is None: a new users row is created.
    current_user is a guest: THAT row is upgraded in place, so its id, its
    preferences and its plans stay; every refresh token the guest had is
    revoked and a new family is issued.
    current_user is a registered user: AlreadyRegisteredError.

    "email" was already normalised by the request schema.
    Raises AlreadyRegisteredError, EmailAlreadyRegisteredError, and
    AccountInactiveError when the guest was deactivated while this request ran.
    """
    # The id is copied now: after a rollback the User object is expired, and
    # reading it again would cost a query in a transaction that just failed.
    guest_id: uuid.UUID | None = None
    if current_user is not None:
        if not current_user.is_guest:
            # Checked first, before any hashing: this caller already has an account.
            logger.info("registration refused case=already_registered user_id=%s", current_user.id)
            raise AlreadyRegisteredError()
        guest_id = current_user.id

    if users_repo.get_user_by_email(session, email) is not None:
        logger.info("registration refused case=email_already_registered")
        raise EmailAlreadyRegisteredError()

    # About 0.1 s of Argon2id work. It is done here, before the statement
    # that locks a row, so no lock is held while it runs.
    password_hash = security.hash_password(password)

    # The check above cannot stop two requests that register the same address
    # at the same moment: both see "no such user". The unique index on
    # lower(email) decides the race, and the loser's statement raises
    # IntegrityError. Only the constraint NAME is read from that error. Its
    # text holds the address and the password hash, so it is never logged or
    # formatted, and the AppError is raised after the "except" block has
    # ended, so the IntegrityError is not even attached to it as its context.
    email_was_taken = False
    upgraded = True
    user_id: uuid.UUID | None = None
    try:
        if guest_id is None:
            user = users_repo.create_registered_user(
                session,
                email=email,
                password_hash=password_hash,
                display_name=display_name,
                now=now,
            )
            user_id = user.id
        else:
            # This UPDATE takes the row lock on the guest's users row.
            upgraded = users_repo.upgrade_guest(
                session,
                user_id=guest_id,
                email=email,
                password_hash=password_hash,
                display_name=display_name,
                now=now,
            )
            user_id = guest_id
    except IntegrityError as error:
        if not users_repo.is_email_unique_violation(error):
            raise
        email_was_taken = True

    if email_was_taken:
        # The failed statement left the transaction unusable; rolling back
        # ends it and leaves the guest row and its tokens exactly as they were.
        session.rollback()
        logger.info("registration refused case=email_already_registered")
        raise EmailAlreadyRegisteredError()

    if user_id is None or not upgraded:
        # Zero rows updated. upgrade_guest changes the row only while it is
        # still an ACTIVE GUEST, so one of two things happened since this
        # request read the row: the account was deactivated (or deleted), or
        # another request upgraded this same guest first. The row is read
        # again, after the rollback, to tell the two apart.
        session.rollback()
        current = users_repo.get_user_by_id(session, guest_id) if guest_id is not None else None
        if current is None or not current.is_active:
            # No e-mail, no password and no token was given to an account
            # that was switched off a moment ago (rule RT-16).
            logger.warning("registration refused case=account_inactive user_id=%s", guest_id)
            raise AccountInactiveError()
        logger.info("registration refused case=already_registered user_id=%s", guest_id)
        raise AlreadyRegisteredError()

    if guest_id is not None:
        # The row just got a password, so every refresh token issued to the
        # guest is retired in the same transaction (rule RT-16). The UPDATE
        # of upgrade_guest holds the users-row lock that makes this safe.
        revoked = refresh_tokens_repo.revoke_all_for_user(session, user_id=guest_id, now=now)
    else:
        revoked = 0

    tokens = _issue_tokens(session, user_id=user_id, family_id=uuid.uuid4(), now=now)
    session.commit()

    if guest_id is not None:
        logger.info(
            "guest upgraded user_id=%s family_id=%s revoked_tokens=%d",
            tokens.user_id,
            tokens.family_id,
            revoked,
        )
    else:
        logger.info("registered user_id=%s family_id=%s", tokens.user_id, tokens.family_id)
    return tokens


def login(session: Session, *, email: str, password: str, now: datetime) -> IssuedTokens:
    """Check an e-mail address and a password and issue a new token family.

    An unknown address and a wrong password give the SAME error, after about
    the same amount of work, so the answer does not tell which of the two it
    was. The user's other families are not touched: other devices stay
    signed in.

    Raises InvalidCredentialsError, AccountInactiveError.
    """
    # Every stored address went through normalize_email(), so it is printable
    # ASCII. An address that is not (a control character, a NUL, a broken
    # Unicode escape, a space, a non-ASCII letter) cannot belong to anyone,
    # and it is not sent to the database at all: PostgreSQL refuses a NUL in
    # a text value and the driver cannot encode half of a surrogate pair, and
    # either would turn a simple wrong login into a server error.
    known_shape = email.isascii() and all(0x21 <= ord(character) <= 0x7E for character in email)
    user = users_repo.get_user_by_email(session, email) if known_shape else None

    if user is None or user.password_hash is None:
        # Dummy work: one real Argon2id verification against a throw-away
        # hash, so an unknown address takes as long as a wrong password.
        security.verify_password(password, None)
        logger.warning("login failed case=unknown_email")
        raise InvalidCredentialsError()

    user_id = user.id
    if not security.verify_password(password, user.password_hash):
        logger.warning("login failed case=wrong_password user_id=%s", user_id)
        raise InvalidCredentialsError()

    # Only someone who knows the password learns that the account is inactive.
    if not user.is_active:
        logger.warning("login failed case=account_inactive user_id=%s", user_id)
        raise AccountInactiveError()

    # This UPDATE locks the users row AND re-checks is_active in its WHERE
    # clause. False means the account was deactivated (or deleted) between
    # the SELECT above and now. Without this check such a login would hand
    # out a fresh family right after the deactivation had revoked all others.
    if not users_repo.touch_last_login(session, user_id=user_id, now=now):
        session.rollback()
        logger.warning("login failed case=account_inactive user_id=%s", user_id)
        raise AccountInactiveError()

    tokens = _issue_tokens(session, user_id=user_id, family_id=uuid.uuid4(), now=now)
    session.commit()
    logger.info("login succeeded user_id=%s family_id=%s", tokens.user_id, tokens.family_id)
    return tokens


def refresh_session(session: Session, *, raw_refresh_token: str, now: datetime) -> IssuedTokens:
    """Exchange a refresh token for a new access token and a new refresh token.

    The steps (a) to (g) below are rule RT-6 of the Phase 3 contract, in that
    order. Every failure raises the same InvalidRefreshTokenError: the caller
    never learns which case it was. The log does.

    Why the lock comes first: two refreshes of one token can arrive at the
    same moment. The second one waits at step (a) until the first has
    committed and only THEN reads the token row, so it sees used_at already
    set and takes the retry branch. If it read the row before waiting, it
    would see the old "unused" state and rotate the same token a second time.
    """
    token_hash = security.hash_refresh_token(raw_refresh_token)

    # (a) Lock the owning users row. No row: no such token.
    locked = refresh_tokens_repo.lock_user_by_token_hash(session, token_hash)
    if locked is None:
        logger.warning("refresh refused case=unknown")
        raise InvalidRefreshTokenError()
    user_id, user_is_active = locked

    # (b) First load of the token row in this session, after the lock.
    token = refresh_tokens_repo.get_by_token_hash(session, token_hash)
    if token is None:
        logger.warning("refresh refused case=unknown")
        raise InvalidRefreshTokenError()
    family_id = token.family_id
    token_id = token.id

    # (c) Expiry is checked before everything else and changes nothing,
    # whatever else is true of the token.
    if token.expires_at <= now:
        logger.warning("refresh refused case=expired user_id=%s family_id=%s", user_id, family_id)
        raise InvalidRefreshTokenError()

    # (d) A revoked token was presented: someone is using a token that was
    # retired. The whole family is revoked, and the revocation is committed
    # BEFORE the error is raised so that it survives the failed request.
    if token.revoked_at is not None:
        revoked = refresh_tokens_repo.revoke_family(session, family_id=family_id, now=now)
        session.commit()
        logger.warning(
            "refresh refused case=revoked user_id=%s family_id=%s family revoked rows=%d",
            user_id,
            family_id,
            revoked,
        )
        raise InvalidRefreshTokenError()

    # (e) The account was deactivated: same treatment.
    if not user_is_active:
        revoked = refresh_tokens_repo.revoke_family(session, family_id=family_id, now=now)
        session.commit()
        logger.warning(
            "refresh refused case=inactive user_id=%s family_id=%s family revoked rows=%d",
            user_id,
            family_id,
            revoked,
        )
        raise InvalidRefreshTokenError()

    # (f) Normal rotation: the token was never used.
    if token.used_at is None:
        refresh_tokens_repo.mark_used(session, token, now=now)
        # Unused tokens left over from an earlier retry are retired now, so
        # only one line of succession stays alive.
        refresh_tokens_repo.revoke_unused_siblings(
            session, family_id=family_id, except_id=token_id, now=now
        )
        tokens = _issue_tokens(session, user_id=user_id, family_id=family_id, now=now)
        session.commit()
        logger.debug("token refreshed user_id=%s family_id=%s", user_id, family_id)
        return tokens

    # (g) The token was used before. What happened to the tokens after it?
    later_used_at = refresh_tokens_repo.later_tokens_used_at(
        session, family_id=family_id, after_id=token_id
    )

    if not later_used_at:
        # A used token always got a successor in the same transaction, so an
        # empty list means the successors were deleted (purged). Refuse, and
        # change nothing.
        logger.warning(
            "refresh refused case=successors_gone user_id=%s family_id=%s", user_id, family_id
        )
        raise InvalidRefreshTokenError()

    if any(used_at is not None for used_at in later_used_at):
        # Reuse: a later token of the family was already used, so this old
        # one is being replayed. Two parties hold tokens of one family and
        # the server cannot tell which is the real device: revoke them all.
        revoked = refresh_tokens_repo.revoke_family(session, family_id=family_id, now=now)
        session.commit()
        logger.warning(
            "refresh refused case=reuse user_id=%s family_id=%s family revoked rows=%d",
            user_id,
            family_id,
            revoked,
        )
        raise InvalidRefreshTokenError()

    # The lost-response retry: successors exist and none of them was used.
    # The app most likely never received the answer to its last refresh, so
    # it gets another successor instead of losing the account. This is the
    # only branch that ACCEPTS a used token, so it always leaves a log line.
    tokens = _issue_tokens(session, user_id=user_id, family_id=family_id, now=now)
    # Counted after the insert and before the commit (still under the row
    # lock), so the one just issued is included. It is a count of its own:
    # the rows found above may include a sibling that was retired earlier
    # (unused but revoked), and that one is not a live successor.
    live_successors = refresh_tokens_repo.count_live_later_tokens(
        session, family_id=family_id, after_id=token_id
    )
    session.commit()
    logger.log(
        _retry_log_level(live_successors),
        "refresh retry accepted user_id=%s family_id=%s live_successors=%d",
        user_id,
        family_id,
        live_successors,
    )
    return tokens


def _retry_log_level(live_successors: int) -> int:
    """Return the logging level of a retry: WARNING above the threshold, else INFO."""
    if live_successors > RETRY_WARNING_THRESHOLD:
        return logging.WARNING
    return logging.INFO


def logout(session: Session, *, raw_refresh_token: str, now: datetime) -> None:
    """Revoke the family of this refresh token. Never raises for an unknown token.

    Only this family is revoked: the user's other devices stay signed in. An
    access token that was already issued keeps working until it expires (at
    most 30 minutes); that is a stated limit of the design.
    """
    token_hash = security.hash_refresh_token(raw_refresh_token)

    # The same lock, and for the same reason, as in refresh_session: a logout
    # and a refresh of one account must not run at the same time.
    locked = refresh_tokens_repo.lock_user_by_token_hash(session, token_hash)
    if locked is None:
        logger.info("logout ignored case=unknown")
        return
    user_id, _user_is_active = locked

    token = refresh_tokens_repo.get_by_token_hash(session, token_hash)
    if token is None:
        logger.info("logout ignored case=unknown")
        return
    family_id = token.family_id

    revoked = refresh_tokens_repo.revoke_family(session, family_id=family_id, now=now)
    session.commit()
    logger.info("logout user_id=%s family_id=%s revoked_tokens=%d", user_id, family_id, revoked)


def deactivate_user(session: Session, *, user_id: uuid.UUID, now: datetime) -> bool:
    """Deactivate an account and revoke all its refresh tokens, in one transaction.

    Returns True when the user exists. No endpoint calls this in Phase 3; it
    exists so that the rule "deactivation revokes every session" has one
    implementation and a test. A later admin endpoint must call it.

    The UPDATE of set_user_inactive takes the users-row lock first, so a
    refresh or a login of the same account that runs at the same moment
    waits, and then finds the account inactive.
    """
    if not users_repo.set_user_inactive(session, user_id=user_id):
        return False
    revoked = refresh_tokens_repo.revoke_all_for_user(session, user_id=user_id, now=now)
    session.commit()
    logger.warning("user deactivated user_id=%s revoked_tokens=%d", user_id, revoked)
    return True
