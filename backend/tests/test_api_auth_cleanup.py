"""Tests of the start-up clean-up of the table refresh_tokens (rule RT-17).

When the API starts it deletes the refresh tokens that have expired
(docs/roadmap.md, Phase 3; Phase 3 contract, rule RT-17 and section 3.6).
Three things have to be true, and each has its tests here:

1. Only expired rows go. The repository function purge_expired() deletes the
   rows with expires_at < now and nothing else. A used or revoked row that
   has not expired stays, because reuse detection still needs it.
2. Nothing depends on the clean-up. An expired token is refused on every
   refresh whether or not its row was deleted, so a clean-up that never ran
   can make the table bigger but never makes the API wrong.
3. A failure never stops the API. purge_expired_refresh_tokens() reports
   any error as ONE warning, returns None and raises nothing; the start-up
   goes on and the API answers.

Related tests in other files: test_api_auth_storage.py (which rows
purge_expired removes, next to the other "what is stored" tests) and
test_api_startup.py (the clean-up really COMMITS its deletion, the whole
start-up calls it after the database-mode guard, and it is skipped while the
database is down).

About the "db" mark. Most test files of this project mark the whole module.
This file marks each test on its own, on purpose: the tests of point 3 are
about a clean-up that cannot do its work, so two of them need no database
at all and must still run while PostgreSQL is stopped.

No test here commits for real. The tests that write rows use "db_session",
whose transaction is rolled back after the test. In the tests of point 3 the
clean-up is replaced by a function that only raises, so nothing is deleted.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

import app.main as app_main
from app.core.config import TEST_DATABASE_NAME, Settings
from app.main import create_app, purge_expired_refresh_tokens, run_startup_tasks
from app.models import RefreshToken, User
from app.repositories import refresh_tokens as refresh_tokens_repo
from tests.api_fixtures import ApiUser, api_url, assert_error, refresh_via_api, sha256_hex
from tests.factories import make_refresh_token, make_user


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def count_expired(session: Session, now: datetime) -> int:
    """Return how many refresh_tokens rows have expires_at < now, in the whole table."""
    statement = select(func.count()).select_from(RefreshToken).where(RefreshToken.expires_at < now)
    return session.execute(statement).scalar_one()


def token_ids_of(session: Session, user_ids: list[uuid.UUID]) -> set[int]:
    """Return the ids of the refresh_tokens rows these users have NOW."""
    statement = select(RefreshToken.id).where(RefreshToken.user_id.in_(user_ids))
    return set(session.execute(statement).scalars())


def plain_error(marker: str) -> Exception:
    """An ordinary error whose text holds the marker."""
    return RuntimeError(f"boom {marker}")


def database_error(marker: str) -> Exception:
    """A database error as SQLAlchemy raises it, with the marker as a statement parameter.

    This is the dangerous kind: str() of such an error contains the statement
    AND its parameters, so writing its text into a log could write a token
    hash or an e-mail address there (contract section 6.5).
    """
    return OperationalError(
        "DELETE FROM refresh_tokens WHERE expires_at < %(now)s",
        {"now": marker},
        Exception(f"driver message {marker}"),
    )


ERROR_KINDS = [
    pytest.param(plain_error, id="an-ordinary-error"),
    pytest.param(database_error, id="a-database-error"),
]


def make_purge_fail(
    monkeypatch: pytest.MonkeyPatch, error: Exception, calls: list[datetime]
) -> None:
    """Replace the repository's purge_expired by a function that only raises "error".

    Every call is noted in "calls" (with the "now" it was given) before the
    error is raised, so a test can see that the clean-up was really tried.
    The error object is built by the caller at run time and raised through a
    variable: a text typed into a "raise" line would appear in a traceback
    as source code, and a log test would then find it for the wrong reason.
    """

    def failing_purge(session: Session, *, now: datetime) -> int:
        calls.append(now)
        raise error

    monkeypatch.setattr(refresh_tokens_repo, "purge_expired", failing_purge)
    # app/main.py reaches the function through the repository module. If it
    # ever imports the function by name instead (contract 2.5 allows both),
    # that name is replaced as well; raising=False makes this line harmless
    # while no such name exists.
    monkeypatch.setattr(app_main, "purge_expired", failing_purge, raising=False)


def warnings_of_the_app(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the captured records of the application's loggers at WARNING or above."""
    return [
        record
        for record in caplog.records
        if record.name.startswith("app") and record.levelno >= logging.WARNING
    ]


# ---------------------------------------------------------------------
# 1. Only expired rows go
# ---------------------------------------------------------------------
@pytest.mark.db
def test_purge_expired_removes_every_expired_row_and_nothing_else(db_session: Session) -> None:
    # Rule RT-17: "deletes the rows with expires_at < now and only those
    # (used, revoked and valid rows that have not expired stay)". Roadmap:
    # "the start-up clean-up removes only expired rows".
    now = datetime.now(UTC)
    long_ago = now - timedelta(days=61)
    yesterday = now - timedelta(days=1)
    # Two users: the clean-up works on the whole table, not on one account.
    first_user = make_user(db_session).id
    second_user = make_user(db_session).id

    # Expired rows, in every state a row can be in. All of them must go.
    expired = [
        make_refresh_token(
            db_session, user_id=first_user, created_at=long_ago, expires_at=yesterday
        ),
        make_refresh_token(
            db_session,
            user_id=first_user,
            created_at=long_ago,
            expires_at=yesterday,
            used_at=now - timedelta(days=30),
        ),
        make_refresh_token(
            db_session,
            user_id=second_user,
            created_at=long_ago,
            expires_at=yesterday,
            revoked_at=now - timedelta(days=30),
        ),
        # Expired one second ago: just over the line.
        make_refresh_token(
            db_session,
            user_id=second_user,
            created_at=long_ago,
            expires_at=now - timedelta(seconds=1),
        ),
    ]
    # Rows that have not expired, in every state. All of them must stay.
    kept = [
        make_refresh_token(db_session, user_id=first_user, created_at=yesterday),
        make_refresh_token(
            db_session,
            user_id=first_user,
            created_at=now - timedelta(days=2),
            used_at=yesterday,
        ),
        make_refresh_token(
            db_session,
            user_id=second_user,
            created_at=now - timedelta(days=2),
            revoked_at=yesterday,
        ),
        # Expires exactly "now": the rule is "expires_at < now", so it stays.
        # (A refresh would refuse it all the same: that rule is "<= now".)
        make_refresh_token(db_session, user_id=second_user, created_at=long_ago, expires_at=now),
    ]
    expired_ids = {row.id for row in expired}
    kept_ids = {row.id for row in kept}
    # Counted in the whole table, so that the number below is right even if
    # another test left an expired row behind.
    expired_in_the_table = count_expired(db_session, now)
    assert expired_in_the_table >= len(expired_ids)
    users_before = db_session.execute(select(func.count()).select_from(User)).scalar_one()

    deleted = refresh_tokens_repo.purge_expired(db_session, now=now)

    # The function reports how many rows it deleted.
    assert deleted == expired_in_the_table
    assert token_ids_of(db_session, [first_user, second_user]) == kept_ids
    assert count_expired(db_session, now) == 0
    # Only tokens are deleted. The accounts stay.
    users_after = db_session.execute(select(func.count()).select_from(User)).scalar_one()
    assert users_after == users_before

    # A second run finds nothing left to delete.
    assert refresh_tokens_repo.purge_expired(db_session, now=now) == 0
    assert token_ids_of(db_session, [first_user, second_user]) == kept_ids


@pytest.mark.db
def test_purge_expired_decides_by_the_now_it_is_given(db_session: Session) -> None:
    # Section 3.8: purge_expired(session, *, now). The caller's "now" is the
    # line, not the database clock: with a "now" before a token's expiry the
    # row stays, with a "now" after it the row goes.
    created_at = datetime.now(UTC)
    expires_at = created_at + timedelta(days=60)
    user_id = make_user(db_session).id
    token_id = make_refresh_token(
        db_session, user_id=user_id, created_at=created_at, expires_at=expires_at
    ).id

    refresh_tokens_repo.purge_expired(db_session, now=expires_at - timedelta(seconds=1))
    assert token_ids_of(db_session, [user_id]) == {token_id}

    refresh_tokens_repo.purge_expired(db_session, now=expires_at + timedelta(seconds=1))
    assert token_ids_of(db_session, [user_id]) == set()


# ---------------------------------------------------------------------
# 2. Nothing depends on the clean-up
# ---------------------------------------------------------------------
@pytest.mark.db
def test_an_expired_token_is_refused_before_and_after_the_clean_up(
    client: TestClient, db_session: Session, guest_user: ApiUser
) -> None:
    # Rule RT-17: "correctness never depends on it, because RT-11 is checked
    # on every refresh". The same token gets the same answer whether its
    # expired row is still stored or was already deleted.
    assert guest_user.refresh_token is not None
    raw_token = guest_user.refresh_token
    now = datetime.now(UTC)
    # Both columns are moved into the past: the table requires
    # expires_at > created_at.
    db_session.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == sha256_hex(raw_token))
        .values(created_at=now - timedelta(days=61), expires_at=now - timedelta(days=1))
    )
    db_session.commit()

    before_the_clean_up = refresh_via_api(client, raw_token)

    assert_error(before_the_clean_up, 401, "invalid_refresh_token")

    deleted = refresh_tokens_repo.purge_expired(db_session, now=now)
    db_session.commit()
    assert deleted >= 1
    assert token_ids_of(db_session, [guest_user.id]) == set()

    after_the_clean_up = refresh_via_api(client, raw_token)

    assert_error(after_the_clean_up, 401, "invalid_refresh_token")
    # Nothing tells the two cases apart.
    assert after_the_clean_up.json() == before_the_clean_up.json()
    # The account itself was not deleted. It is the unreachable guest row
    # that the documented limits of guest accounts speak of.
    assert db_session.get(User, guest_user.id) is not None


# ---------------------------------------------------------------------
# 3. A failure never stops the API
# ---------------------------------------------------------------------
@pytest.mark.parametrize("make_error", ERROR_KINDS)
def test_a_failing_clean_up_returns_none_and_warns_once_without_a_database(
    monkeypatch: pytest.MonkeyPatch,
    unreachable_engine: Engine,
    caplog: pytest.LogCaptureFixture,
    make_error: Callable[[str], Exception],
) -> None:
    # Rule RT-17 and section 3.6: "any Exception inside is logged as a
    # WARNING (describe_exception only) and the function returns None".
    # This test has no "db" mark: it runs while PostgreSQL is stopped, which
    # is exactly when the rule matters. The engine points at a port where
    # nothing listens, and the clean-up itself is made to fail as well.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    calls: list[datetime] = []
    make_purge_fail(monkeypatch, make_error(marker), calls)

    result = purge_expired_refresh_tokens(unreachable_engine)

    assert result is None
    warnings_logged = warnings_of_the_app(caplog)
    assert len(warnings_logged) == 1
    assert warnings_logged[0].levelno == logging.WARNING
    # The text of the error is never logged: neither the marker in its
    # message and parameters, nor the driver's words about host and user.
    assert marker not in caplog.text
    assert "127.0.0.1" not in caplog.text
    assert "nobody" not in caplog.text


@pytest.mark.db
@pytest.mark.parametrize("make_error", ERROR_KINDS)
def test_a_failing_clean_up_names_the_error_class_and_nothing_more(
    monkeypatch: pytest.MonkeyPatch,
    db_engine: Engine,
    caplog: pytest.LogCaptureFixture,
    make_error: Callable[[str], Exception],
) -> None:
    # Section 6.5: the only text about a caught exception that may be logged
    # is its class name (and, for a database error, the SQLSTATE). Here the
    # database is up, so the failing step is certainly the clean-up itself.
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    error = make_error(marker)
    calls: list[datetime] = []
    make_purge_fail(monkeypatch, error, calls)

    result = purge_expired_refresh_tokens(db_engine)

    assert result is None
    # The clean-up was tried exactly once: no retry loop at start-up.
    assert len(calls) == 1
    warnings_logged = warnings_of_the_app(caplog)
    assert len(warnings_logged) == 1
    assert warnings_logged[0].levelno == logging.WARNING
    assert type(error).__name__ in warnings_logged[0].getMessage()
    assert marker not in caplog.text


@pytest.mark.db
def test_the_clean_up_passes_its_now_on_and_falls_back_to_the_utc_clock(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine
) -> None:
    # Section 3.6: purge_expired(session, now=now or datetime.now(UTC)).
    # The fallback must be an AWARE time in UTC. A naive local time would be
    # compared with the stored instants as if it were UTC and, on a PC set
    # to Singapore time, would delete tokens up to eight hours too early.
    seen: list[datetime] = []

    def recording_purge(session: Session, *, now: datetime) -> int:
        seen.append(now)
        return 0

    monkeypatch.setattr(refresh_tokens_repo, "purge_expired", recording_purge)
    monkeypatch.setattr(app_main, "purge_expired", recording_purge, raising=False)
    given = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)

    assert purge_expired_refresh_tokens(db_engine, now=given) == 0
    earliest = datetime.now(UTC)
    assert purge_expired_refresh_tokens(db_engine) == 0
    latest = datetime.now(UTC)

    assert len(seen) == 2
    assert seen[0] == given
    assert seen[1].tzinfo is not None
    assert seen[1].utcoffset() == timedelta(0)
    assert earliest <= seen[1] <= latest


def test_startup_goes_on_when_the_clean_up_fails(
    monkeypatch: pytest.MonkeyPatch,
    unreachable_engine: Engine,
    app_settings: Settings,
) -> None:
    # Roadmap: "a failure of that clean-up is logged and does not stop the
    # API from starting". run_startup_tasks is what the start-up runs. The
    # guard is replaced by "the database answered" so that the clean-up is
    # reached, and the clean-up then fails in two ways at once: its engine
    # reaches nothing and its DELETE raises. No "db" mark: this must hold
    # while PostgreSQL is stopped.
    monkeypatch.setattr(
        app_main, "check_database_mode", lambda engine, settings: TEST_DATABASE_NAME
    )
    make_purge_fail(monkeypatch, plain_error(uuid.uuid4().hex), [])
    results: list[int | None] = []
    real_clean_up = app_main.purge_expired_refresh_tokens

    def watched_clean_up(engine: Engine, *, now: datetime | None = None) -> int | None:
        result = real_clean_up(engine, now=now)
        results.append(result)
        return result

    monkeypatch.setattr(app_main, "purge_expired_refresh_tokens", watched_clean_up)

    # No exception leaves the start-up tasks ...
    run_startup_tasks(unreachable_engine, app_settings)

    # ... although the clean-up ran, once, and failed (None).
    assert results == [None]


@pytest.mark.db
@pytest.mark.usefixtures("restore_app_logging")
def test_the_api_starts_and_answers_when_the_clean_up_fails(
    monkeypatch: pytest.MonkeyPatch, db_engine: Engine
) -> None:
    # Roadmap and exit checklist: the API still starts when the clean-up
    # fails. This is the whole start-up, as uvicorn runs it: logging, the
    # security check, the database-mode guard on the real test database,
    # then the clean-up, which raises. The fixture restore_app_logging puts
    # the logger "app" back afterwards, because the start-up configures it.
    monkeypatch.setattr(app_main, "get_engine", lambda: db_engine)
    calls: list[datetime] = []
    make_purge_fail(monkeypatch, plain_error(uuid.uuid4().hex), calls)

    # An error raised by the start-up would come out of this "with" line.
    with TestClient(create_app()) as started_client:
        health = started_client.get(api_url("/health"))

    assert health.status_code == 200, health.text
    assert health.json()["status"] == "ok"
    # The clean-up was reached (so the guard had passed) and was tried once.
    assert len(calls) == 1
