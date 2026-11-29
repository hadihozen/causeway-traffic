"""Tests of the row lock that makes session renewal safe when two requests collide.

The design (Phase 3 contract, rule RT-5): every path that changes one user's
refresh tokens first takes PostgreSQL's row lock on that USERS row. Two
requests for the same account then run one after the other, and the second
one sees everything the first one committed.

Why that matters. An app that sends the same refresh token twice at the same
moment (a retry after a timeout, two screens starting together) must not be
treated as a thief, and must not get two independent lines of tokens either.
With the lock, the second request waits, then finds the token already used
and takes the "retry" branch. Without it, both requests would read "unused"
and both would rotate the token.

What is proven here, from the inside out:

1. the SQL text: SELECT ... FOR NO KEY UPDATE OF users;
2. the lock really blocks a second transaction (two real connections);
3. the three UPDATE statements that are documented as lock holders really
   hold that same lock;
4. the SERVICE takes the lock before it reads the token (statement order);
5. the service really waits and then decides on fresh data (two threads).

Tests 2, 3 and 5 need two connections that can see each other's work, so
they COMMIT for real instead of using the rolled-back "db_session". Each of
them deletes its user in a "finally" block (the tokens go with it through
ON DELETE CASCADE), and ends every open transaction first, so that a failed
assertion leaves neither rows nor a waiting thread behind. These tests use
none of "db_session", "client" and "session_factory" (contract 9.3, rule 7).
"""

import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, delete, event, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core import security
from app.models import RefreshToken, User
from app.repositories import refresh_tokens as refresh_tokens_repo
from app.repositories import users as users_repo
from app.services import auth as auth_service
from tests.api_fixtures import ApiUser, logout_via_api, refresh_via_api
from tests.factories import FAKE_PASSWORD_HASH, make_guest, make_user

pytestmark = pytest.mark.db

# The text that must end the locking SELECT.
LOCK_CLAUSE: str = "FOR NO KEY UPDATE OF users"

# PostgreSQL's error code for "could not obtain lock" after lock_timeout.
LOCK_NOT_AVAILABLE: str = "55P03"

# How long a second request is given to arrive at the lock before the test
# gives up. It is a ceiling, not a wait: the check returns as soon as
# PostgreSQL reports the request as waiting.
BLOCKED_TIMEOUT_SECONDS: float = 10.0


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def committed_email() -> str:
    """Return an address for a row that is really committed.

    A random part, not the factories' counter: the counter starts at 1 in
    every test run, and a row left behind by an interrupted run must not
    collide with the next run.
    """
    return f"locking-{uuid.uuid4().hex}@example.com"


def remove_user(engine: Engine, user_id: uuid.UUID) -> None:
    """Delete one committed users row (its tokens cascade) and commit."""
    with engine.begin() as connection:
        connection.execute(delete(User).where(User.id == user_id))


def commit_user_with_token(
    engine: Engine, *, guest: bool = False
) -> tuple[uuid.UUID, uuid.UUID, str]:
    """Commit one user and one unused refresh token. Return (user_id, family_id, raw token)."""
    raw_token = security.generate_refresh_token()
    family_id = uuid.uuid4()
    created_at = datetime.now(UTC) - timedelta(minutes=5)
    with Session(engine) as setup:
        if guest:
            user = make_guest(setup)
        else:
            user = make_user(setup, email=committed_email())
        user_id = user.id
        refresh_tokens_repo.insert_token(
            setup,
            user_id=user_id,
            family_id=family_id,
            token_hash=security.hash_refresh_token(raw_token),
            created_at=created_at,
            expires_at=created_at + timedelta(days=60),
        )
        setup.commit()
    return user_id, family_id, raw_token


def family_rows(engine: Engine, family_id: uuid.UUID) -> list[RefreshToken]:
    """Return the committed rows of one family, oldest first, read on a new connection."""
    with Session(engine) as check:
        statement = (
            select(RefreshToken)
            .where(RefreshToken.family_id == family_id)
            .order_by(RefreshToken.id)
        )
        rows = list(check.execute(statement).scalars().all())
        # The objects are used after the session is closed.
        check.expunge_all()
    return rows


def assert_lock_is_not_available(session: Session, token_hash: str) -> None:
    """Check that this session cannot get the users-row lock within 300 ms.

    SET LOCAL lock_timeout makes PostgreSQL give up waiting with the error
    55P03 instead of waiting for ever. "LOCAL" limits the setting to the
    current transaction, which the rollback below ends.
    """
    session.execute(text("SET LOCAL lock_timeout = '300ms'"))
    with pytest.raises(OperationalError) as caught:
        refresh_tokens_repo.lock_user_by_token_hash(session, token_hash)
    assert getattr(caught.value.orig, "sqlstate", None) == LOCK_NOT_AVAILABLE
    session.rollback()


def wait_until_blocked_at_the_lock(
    engine: Engine, thread: threading.Thread, timeout: float = BLOCKED_TIMEOUT_SECONDS
) -> bool:
    """Return True as soon as PostgreSQL itself reports the thread's request waiting at the lock.

    The view pg_stat_activity has one row per connection. A connection that
    waits for a row lock shows wait_event_type = 'Lock' together with the
    statement it is stuck in. The test looks for exactly one such row whose
    statement is the locking SELECT.

    Why not "wait 0.3 seconds and see whether the thread is still alive": on
    a slow PC a thread that has not even opened its connection yet is also
    "still alive", and a service that does NOT lock would pass. Here a
    service that does not lock never shows up as waiting: its thread simply
    ends, and the answer is False. A slow PC only makes this take longer.

    Returns False when the thread ended or the time ran out.
    """
    statement = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND pid <> pg_backend_pid() "
        "AND wait_event_type = 'Lock' AND query LIKE :pattern"
    )
    deadline = time.monotonic() + timeout
    with engine.connect() as connection:
        # AUTOCOMMIT: inside one transaction PostgreSQL keeps showing the
        # same snapshot of this view, so every look must be its own.
        watcher = connection.execution_options(isolation_level="AUTOCOMMIT")
        while thread.is_alive() and time.monotonic() < deadline:
            waiting = watcher.execute(statement, {"pattern": f"%{LOCK_CLAUSE}%"}).scalar_one()
            if waiting == 1:
                return True
            time.sleep(0.02)
    return False


class NoRows:
    """The result of a query that found nothing."""

    def one_or_none(self) -> None:
        return None


class RecordingSession:
    """Stands in for a Session: it keeps the statement and executes nothing."""

    def __init__(self) -> None:
        self.statements: list[Any] = []

    def execute(self, statement: Any) -> NoRows:
        self.statements.append(statement)
        return NoRows()


# ---------------------------------------------------------------------
# 1. The SQL text
# ---------------------------------------------------------------------
def test_lock_statement_ends_with_for_no_key_update_of_users() -> None:
    # Rule RT-5 and section 3.8: the lock is "SELECT users.id,
    # users.is_active ... FOR NO KEY UPDATE OF users".
    recorder = RecordingSession()

    # The real repository function, handed a "session" that only records.
    # cast() tells the type checker to accept the stand-in; it does nothing
    # when the program runs.
    result = refresh_tokens_repo.lock_user_by_token_hash(cast(Session, recorder), "0" * 64)

    assert result is None
    assert len(recorder.statements) == 1
    sql = str(recorder.statements[0].compile(dialect=postgresql.dialect()))
    assert sql.rstrip().endswith(LOCK_CLAUSE)
    # It reads two columns of users and joins the token table by its hash.
    assert "users.id" in sql
    assert "users.is_active" in sql
    assert "refresh_tokens.token_hash" in sql


# ---------------------------------------------------------------------
# 2. The lock really blocks
# ---------------------------------------------------------------------
def test_the_lock_blocks_a_second_transaction_until_the_first_ends(
    migrated_engine: Engine,
) -> None:
    # Rule RT-5: two requests for one account run one after the other. A
    # second transaction cannot take the lock while the first one holds it.
    user_id: uuid.UUID | None = None
    try:
        user_id, _family_id, raw_token = commit_user_with_token(migrated_engine)
        token_hash = security.hash_refresh_token(raw_token)

        # Leaving the "with" block closes both sessions, which ends their
        # transactions, also when an assertion fails.
        with Session(migrated_engine) as holder, Session(migrated_engine) as waiter:
            assert refresh_tokens_repo.lock_user_by_token_hash(holder, token_hash) == (
                user_id,
                True,
            )

            assert_lock_is_not_available(waiter, token_hash)

            # Once the first transaction has ended, the second gets the lock.
            holder.rollback()
            assert refresh_tokens_repo.lock_user_by_token_hash(waiter, token_hash) == (
                user_id,
                True,
            )
    finally:
        if user_id is not None:
            remove_user(migrated_engine, user_id)


def test_lock_of_an_unknown_token_finds_nothing_and_locks_nothing(db_session: Session) -> None:
    # Rule RT-6 (a) and RT-15: "no row" is the answer for an unknown token.
    never_issued = security.hash_refresh_token(security.generate_refresh_token())

    assert refresh_tokens_repo.lock_user_by_token_hash(db_session, never_issued) is None


# ---------------------------------------------------------------------
# 3. The documented lock holders hold the same lock
# ---------------------------------------------------------------------
def run_touch_last_login(session: Session, user_id: uuid.UUID) -> bool:
    return users_repo.touch_last_login(session, user_id=user_id, now=datetime.now(UTC))


def run_upgrade_guest(session: Session, user_id: uuid.UUID) -> bool:
    return users_repo.upgrade_guest(
        session,
        user_id=user_id,
        email=committed_email(),
        # A text that only fills the column; nothing verifies it here.
        password_hash=FAKE_PASSWORD_HASH,
        display_name=None,
        now=datetime.now(UTC),
    )


def run_set_user_inactive(session: Session, user_id: uuid.UUID) -> bool:
    return users_repo.set_user_inactive(session, user_id=user_id)


@pytest.mark.parametrize(
    ("statement", "needs_guest"),
    [
        pytest.param(run_touch_last_login, False, id="touch_last_login"),
        pytest.param(run_upgrade_guest, True, id="upgrade_guest"),
        pytest.param(run_set_user_inactive, False, id="set_user_inactive"),
    ],
)
def test_an_update_of_the_users_row_holds_the_same_lock(
    migrated_engine: Engine,
    statement: Callable[[Session, uuid.UUID], bool],
    needs_guest: bool,
) -> None:
    # Rule RT-5, the table of lock holders: a login (touch_last_login), a
    # guest upgrade (upgrade_guest) and a deactivation (set_user_inactive)
    # hold the same users-row lock that a refresh and a logout wait for.
    user_id: uuid.UUID | None = None
    try:
        user_id, _family_id, raw_token = commit_user_with_token(migrated_engine, guest=needs_guest)
        token_hash = security.hash_refresh_token(raw_token)

        with Session(migrated_engine) as holder, Session(migrated_engine) as waiter:
            # Executed, not committed: the UPDATE holds the row lock.
            assert statement(holder, user_id) is True

            # A refresh or a logout of this account has to wait for it.
            assert_lock_is_not_available(waiter, token_hash)

            # The UPDATE is rolled back, so the committed row is unchanged.
            holder.rollback()
    finally:
        if user_id is not None:
            remove_user(migrated_engine, user_id)


# ---------------------------------------------------------------------
# 4. The service locks first (statement order)
# ---------------------------------------------------------------------
def statements_of_one_request(db_session: Session, request: Callable[[], Any]) -> list[str]:
    """Run one request and return the SQL statements it sent, in order.

    Every session of a test request works on the one connection of
    "db_session", so a listener on that connection sees all of them. The
    list also holds SAVEPOINT lines; the tests below look for the first
    statement that names the token table, not for a position.
    """
    connection = db_session.get_bind()
    assert isinstance(connection, Connection)
    statements: list[str] = []

    def record(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool
    ) -> None:
        statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        request()
    finally:
        event.remove(connection, "before_cursor_execute", record)
    return statements


def test_refresh_locks_the_users_row_before_it_reads_the_token(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-5 ("the ORDER is the whole point") and RT-6 (a) before (b):
    # in a refresh the first statement that names refresh_tokens is the lock.
    assert guest_user.refresh_token is not None
    r0 = guest_user.refresh_token
    responses: list[Any] = []

    statements = statements_of_one_request(
        db_session, lambda: responses.append(refresh_via_api(client, r0))
    )

    # Only the status is shown on a failure: the body of a refresh holds tokens.
    assert responses[0].status_code == 200
    naming_the_token_table = [sql for sql in statements if "refresh_tokens" in sql]
    assert naming_the_token_table, "the request sent no statement on refresh_tokens"
    # A service that loaded the token first, and locked afterwards, would
    # decide on a row it read before the other request committed.
    assert LOCK_CLAUSE in naming_the_token_table[0]


def test_logout_locks_the_users_row_before_it_touches_the_tokens(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rules RT-5 and RT-15: a logout starts with the same lock as a refresh.
    assert guest_user.refresh_token is not None
    r0 = guest_user.refresh_token
    responses: list[Any] = []

    statements = statements_of_one_request(
        db_session, lambda: responses.append(logout_via_api(client, r0))
    )

    assert responses[0].status_code == 204, responses[0].text
    naming_the_token_table = [sql for sql in statements if "refresh_tokens" in sql]
    assert naming_the_token_table, "the request sent no statement on refresh_tokens"
    assert LOCK_CLAUSE in naming_the_token_table[0]


# ---------------------------------------------------------------------
# 5. The service waits, then decides on what the first request committed
# ---------------------------------------------------------------------
def start_service_call(
    engine: Engine, call: Callable[[Session], Any], outcome: list[Any]
) -> threading.Thread:
    """Run one service call in a thread, with a session of its own.

    The result is appended to "outcome". If the call raises, only the NAME of
    the exception class is kept: the text of a database error can contain
    statement parameters and has no place in a test report.
    """

    def run() -> None:
        with Session(engine) as session:
            try:
                outcome.append(call(session))
            except Exception as error:
                outcome.append(f"raised {type(error).__name__}")

    # daemon=True: a thread that is still stuck must not keep pytest from ending.
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def test_a_second_refresh_of_the_same_token_waits_and_takes_the_retry_branch(
    migrated_engine: Engine,
) -> None:
    # Rules RT-5 and RT-9 together: the second of two simultaneous refreshes
    # of one token waits at the lock, then sees what the first committed and
    # is answered as a lost-response retry, not as a second rotation.
    user_id: uuid.UUID | None = None
    first: Session | None = None
    thread: threading.Thread | None = None
    outcome: list[Any] = []
    now_first = datetime.now(UTC)
    now_second = now_first + timedelta(seconds=5)
    try:
        user_id, family_id, r0 = commit_user_with_token(migrated_engine)
        hash_r0 = security.hash_refresh_token(r0)

        # The first request has taken the lock and has not committed yet.
        first = Session(migrated_engine)
        assert refresh_tokens_repo.lock_user_by_token_hash(first, hash_r0) is not None

        # The second request presents the same token at the same moment.
        thread = start_service_call(
            migrated_engine,
            lambda session: auth_service.refresh_session(
                session, raw_refresh_token=r0, now=now_second
            ),
            outcome,
        )
        # It is waiting at the lock, as PostgreSQL itself reports. This fails
        # if the service does not lock at all; "reads the token before it
        # locks" is caught by the used_at assertion further down and by the
        # statement-order test above.
        assert wait_until_blocked_at_the_lock(migrated_engine, thread), (
            f"the second refresh did not wait at the lock: {outcome}"
        )

        # The first request now does what a normal rotation does, and commits.
        token = refresh_tokens_repo.get_by_token_hash(first, hash_r0)
        assert token is not None
        refresh_tokens_repo.mark_used(first, token, now=now_first)
        refresh_tokens_repo.insert_token(
            first,
            user_id=user_id,
            family_id=family_id,
            token_hash=security.hash_refresh_token(security.generate_refresh_token()),
            created_at=now_first,
            expires_at=now_first + timedelta(days=60),
        )
        first.commit()
        first.close()
        first = None

        # The lock is free: the second request goes on.
        thread.join(timeout=10)
        assert not thread.is_alive(), "the second refresh never finished"
        assert len(outcome) == 1
        # It saw the first request's commit (R0 used, one unused successor)
        # and took the lost-response retry branch.
        assert isinstance(outcome[0], auth_service.IssuedTokens), outcome[0]

        rows = family_rows(migrated_engine, family_id)
        assert len(rows) == 3
        # R0 was marked by the FIRST request only. A service that had read
        # R0 before waiting would have marked it again, with its own time.
        assert rows[0].used_at == now_first
        # Two successors, both alive: the first request's and the retry's.
        assert all(row.used_at is None for row in rows[1:])
        assert all(row.revoked_at is None for row in rows)
    finally:
        # In this order: end the first transaction (which lets a waiting
        # thread go on), wait for the thread, then delete the rows.
        if first is not None:
            first.rollback()
            first.close()
        if thread is not None:
            thread.join(timeout=10)
        if user_id is not None:
            remove_user(migrated_engine, user_id)


def test_logout_waits_for_the_same_lock(migrated_engine: Engine) -> None:
    # Rules RT-5 and RT-15: a logout of an account waits while another
    # request for that account holds the users-row lock.
    user_id: uuid.UUID | None = None
    first: Session | None = None
    thread: threading.Thread | None = None
    outcome: list[Any] = []
    try:
        user_id, family_id, r0 = commit_user_with_token(migrated_engine)
        hash_r0 = security.hash_refresh_token(r0)

        first = Session(migrated_engine)
        assert refresh_tokens_repo.lock_user_by_token_hash(first, hash_r0) is not None

        thread = start_service_call(
            migrated_engine,
            lambda session: auth_service.logout(
                session, raw_refresh_token=r0, now=datetime.now(UTC)
            ),
            outcome,
        )
        assert wait_until_blocked_at_the_lock(migrated_engine, thread), (
            f"the logout did not wait at the lock: {outcome}"
        )

        # The first request gives up without changing anything.
        first.rollback()
        first.close()
        first = None

        thread.join(timeout=10)
        assert not thread.is_alive(), "the logout never finished"
        # logout() returns None; anything else here is "raised <ErrorName>".
        assert outcome == [None]

        rows = family_rows(migrated_engine, family_id)
        assert len(rows) == 1
        assert all(row.revoked_at is not None for row in rows)
    finally:
        if first is not None:
            first.rollback()
            first.close()
        if thread is not None:
            thread.join(timeout=10)
        if user_id is not None:
            remove_user(migrated_engine, user_id)
