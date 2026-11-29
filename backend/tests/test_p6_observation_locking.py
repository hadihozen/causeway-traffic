"""The account lock of POST /observations and the review race (OBS-9, REPO6-1, REV-6).

OBS-9: before the slot, the daily limit and the overlap checks, the service
locks the caller's users row (SELECT ... FOR UPDATE). Two posts of one account
then run one after the other, so two concurrent posts cannot both pass the
daily limit or both miss the overlap flag.

What is proven here (added after the Phase 6 review):

1. the SQL text of wait_observations.lock_account (no database);
2. the service calls lock_account first, with the caller's id, in the same
   session, before find_slot and the daily-limit count;
3. with two real connections, a post of an account whose users row is held
   by another transaction waits at the lock (lock_timeout gives 55P03) and
   stores nothing; once the other transaction ends, the post is stored;
4. a review whose conditional UPDATE changes no row (another admin was
   faster) answers review_move_not_allowed and changes nothing.

Test 3 needs two connections that see each other's work, so it COMMITS a
made-up account and deletes it (and its rows) in a finally block, like
test_api_auth_locking.py. Every account, time and value here is made up.
"""

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
from sqlalchemy import Engine, delete, func, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.errors import ReviewMoveNotAllowedError
from app.models import User, WaitObservation
from app.repositories import wait_observations as wait_repo
from app.schemas.observations import ObservationCreate, ReviewRequest
from app.services import observations as observations_service
from tests.factories import make_user, make_wait_observation
from tests.ground_truth_fixtures import FIXED_NOW, make_observation_settings

LOCK_NOT_AVAILABLE: str = "55P03"


class RecordingSession:
    """Stands in for a Session: it keeps the statement and executes nothing."""

    def __init__(self) -> None:
        self.statements: list[Any] = []

    def execute(self, statement: Any) -> None:
        self.statements.append(statement)


def madeup_report() -> ObservationCreate:
    """A made-up user report 30 minutes before FIXED_NOW."""
    return ObservationCreate(
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=FIXED_NOW - timedelta(minutes=30),
        wait_minutes=Decimal("12.50"),
    )


def stored_rows(engine: Engine, user_id: uuid.UUID) -> int:
    """How many committed wait_observations rows the account has (a new connection)."""
    with Session(engine) as check:
        statement = select(func.count()).select_from(WaitObservation)
        return check.execute(statement.where(WaitObservation.user_id == user_id)).scalar_one()


# ---------------------------------------------------------------------
# 1. The SQL text
# ---------------------------------------------------------------------
def test_lock_account_is_a_select_for_update_of_the_callers_users_row() -> None:
    """REPO6-1: SELECT users.id ... WHERE users.id = :id FOR UPDATE (no SKIP LOCKED, NOWAIT)."""
    recorder = RecordingSession()
    madeup_id = uuid.UUID("00000000-0000-4000-8000-000000000001")  # made-up account id

    wait_repo.lock_account(cast(Session, recorder), user_id=madeup_id)

    assert len(recorder.statements) == 1
    sql = str(recorder.statements[0].compile(dialect=postgresql.dialect()))
    assert sql.rstrip().endswith("FOR UPDATE")
    assert "FROM users" in sql
    assert "users.id = " in sql
    assert "SKIP LOCKED" not in sql
    assert "NOWAIT" not in sql


# ---------------------------------------------------------------------
# 2. The order inside the service
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_service_locks_the_account_before_the_slot_and_the_daily_limit(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OBS-9: lock_account first, with the caller's id and the same session."""
    user = make_user(db_session)
    user_id = user.id
    calls: list[tuple[str, Any, Any]] = []
    for name in ("lock_account", "find_slot", "count_user_reports_created"):
        real = getattr(wait_repo, name)

        def recorder(session: Session, *, _name: str = name, _real: Any = real, **kwargs: Any):
            calls.append((_name, session, kwargs.get("user_id")))
            return _real(session, **kwargs)

        monkeypatch.setattr(wait_repo, name, recorder)

    outcome = observations_service.create_observation(
        db_session,
        user=user,
        body=madeup_report(),
        settings=make_observation_settings(),
        now=FIXED_NOW,
    )

    assert outcome.created is True
    assert [name for name, _session, _user in calls] == [
        "lock_account",
        "find_slot",
        "count_user_reports_created",
    ]
    assert all(session is db_session for _name, session, _user in calls)
    assert all(called_user == user_id for _name, _session, called_user in calls)


# ---------------------------------------------------------------------
# 3. Two real connections
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_post_waits_while_another_transaction_holds_the_account(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OBS-9: the second post of one account waits for the first; nothing is stored meanwhile.

    It must wait AT the account lock, before its slot is looked up: the insert
    alone would also wait (its foreign key needs a share lock on the users
    row), but by then the slot and the daily limit were read without the lock.
    """
    user_id: uuid.UUID | None = None
    settings = make_observation_settings()
    slot_lookups: list[uuid.UUID] = []
    real_find_slot = wait_repo.find_slot

    def recording_find_slot(session: Session, **kwargs: Any) -> Any:
        slot_lookups.append(kwargs["user_id"])
        return real_find_slot(session, **kwargs)

    monkeypatch.setattr(wait_repo, "find_slot", recording_find_slot)
    try:
        with Session(migrated_engine) as setup:
            user_id = make_user(setup, email=f"locking-{uuid.uuid4().hex}@example.com").id
            setup.commit()

        with Session(migrated_engine) as holder, Session(migrated_engine) as poster:
            wait_repo.lock_account(holder, user_id=user_id)  # the first post's transaction
            poster_user = poster.get(User, user_id)
            assert poster_user is not None
            poster.execute(text("SET LOCAL lock_timeout = '300ms'"))

            with pytest.raises(OperationalError) as caught:
                observations_service.create_observation(
                    poster, user=poster_user, body=madeup_report(), settings=settings, now=FIXED_NOW
                )

            assert getattr(caught.value.orig, "sqlstate", None) == LOCK_NOT_AVAILABLE
            assert slot_lookups == []  # it waited at the lock, before the slot
            poster.rollback()
            assert stored_rows(migrated_engine, user_id) == 0

            # Once the other transaction has ended, the same post is stored.
            holder.rollback()
            poster_user = poster.get(User, user_id)
            assert poster_user is not None
            outcome = observations_service.create_observation(
                poster, user=poster_user, body=madeup_report(), settings=settings, now=FIXED_NOW
            )
            assert outcome.created is True
        assert stored_rows(migrated_engine, user_id) == 1
    finally:
        if user_id is not None:
            with migrated_engine.begin() as connection:
                rows = delete(WaitObservation).where(WaitObservation.user_id == user_id)
                connection.execute(rows)
                connection.execute(delete(User).where(User.id == user_id))


# ---------------------------------------------------------------------
# 4. The review race
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_review_that_lost_the_race_answers_409_and_changes_nothing(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REV-6: apply_review changed no row (another admin was faster) -> 409, row unchanged."""
    row = make_wait_observation(db_session, source="user_report")
    row_id, status_before, notes_before = row.id, row.quality_status, row.quality_notes
    monkeypatch.setattr(wait_repo, "apply_review", lambda session, **kwargs: False)

    with pytest.raises(ReviewMoveNotAllowedError):
        observations_service.review_observation(
            db_session,
            observation_id=row_id,
            body=ReviewRequest(decision="accepted", note="made-up review note"),
            settings=make_observation_settings(),
            now=FIXED_NOW,
        )

    db_session.expire_all()
    after = db_session.get(WaitObservation, row_id)
    assert after is not None
    assert after.quality_status == status_before
    assert after.quality_notes == notes_before
    assert after.reviewed_at is None
