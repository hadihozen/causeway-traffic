"""Tests of the log-row repository (app/repositories/collection_logs.py).

The table api_collection_logs holds one row per collection run and source.
What is checked (Phase 4 contract, sections 4.3 and 5, rules LOG-3 to LOG-13):
- open_run writes a 'running' row and leaves the times and counts to the database;
- a back-fill row carries its two dates from the first moment;
- close_run closes a row with one statement, once, on the database clock;
- values that would break a CHECK constraint are made to fit;
- sanitize_error_message removes keys, URLs and odd characters (no database);
- close_leftover_runs closes only the 'running' rows of the named jobs;
- the two reads the back-fill commands use for a restart.

The repository works in the caller's session and never commits, so these
tests call it with db_session directly. Everything is rolled back afterwards.

Inside a test PostgreSQL's now() is frozen (it is the start time of the test's
outer transaction). So "the database clock" can be asserted exactly: a time
set by the database equals SELECT now(). A test about "newer" or "older" sets
its timestamps itself (TST-6).

The expected texts and numbers are typed from the contract, not imported from
the code under test.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ApiCollectionLog
from app.repositories import collection_logs as collection_logs_repo
from tests import factories
from tests.collection_fixtures import (
    FAKE_DATAGOV_KEY,
    FAKE_LTA_KEY,
    closed_log,
    count_rows,
)

# Typed from the contract (LOG-13), not imported.
LEFTOVER_TEXT: str = "run did not finish; closed as failed at start-up"

# Explicit times for rows that must be "older" or "newer" (TST-6).
T0: datetime = datetime(2026, 11, 10, 8, 0, 0, tzinfo=UTC)
DAY_A: date = date(2024, 1, 15)
DAY_B: date = date(2024, 1, 16)
DAY_C: date = date(2024, 1, 17)
DAY_D: date = date(2024, 1, 18)


def database_now(session: Session) -> datetime:
    """Return now() of the database, which is frozen for the whole test."""
    return session.execute(select(func.now())).scalar_one()


def stored_row(session: Session, log_id: int) -> ApiCollectionLog:
    """Return the log row as it is stored now, never a stale copy."""
    statement = (
        select(ApiCollectionLog)
        .where(ApiCollectionLog.id == log_id)
        .execution_options(populate_existing=True)
    )
    return session.execute(statement).scalar_one()


def open_scheduled_run(session: Session) -> int:
    """Open one ordinary run of the image job and return its id."""
    return collection_logs_repo.open_run(session, source="datagovsg", job_name="collect_images")


# ---------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------
def test_the_job_name_and_status_lists_are_those_of_the_contract() -> None:
    """Contract section 4.3: the constants, typed out again on purpose."""
    assert collection_logs_repo.SCHEDULED_JOB_NAMES == (
        "collect_images",
        "sync_weather",
        "sync_holidays",
    )
    assert collection_logs_repo.BACKFILL_JOB_NAMES == ("backfill_images", "backfill_weather")
    assert collection_logs_repo.CLOSED_STATUSES == ("success", "partial", "failed")
    assert collection_logs_repo.ERROR_MESSAGE_MAX_LENGTH == 500
    assert collection_logs_repo.LEFTOVER_MESSAGE == LEFTOVER_TEXT


# ---------------------------------------------------------------------
# T-F-26: open_run
# ---------------------------------------------------------------------
@pytest.mark.db
def test_open_run_writes_a_running_row_with_the_database_defaults(db_session: Session) -> None:
    """T-F-26 (contract LOG-3, LOG-4): running, database start time, counts 0, no period."""
    # Rule (contract LOG-4): only source and job_name are sent for a scheduled job.
    log_id = collection_logs_repo.open_run(db_session, source="open_meteo", job_name="sync_weather")

    row = stored_row(db_session, log_id)
    assert row.source == "open_meteo"
    assert row.job_name == "sync_weather"
    assert row.status == "running"
    # The database clock: inside a test now() is frozen, so the two are equal.
    assert row.started_at == database_now(db_session)
    assert row.finished_at is None
    assert row.records_fetched == 0
    assert row.records_inserted == 0
    assert row.attempt_count == 1
    assert row.http_status is None
    assert row.error_message is None
    assert row.period_start is None
    assert row.period_end is None


@pytest.mark.db
def test_open_run_returns_the_id_of_the_one_new_row(db_session: Session) -> None:
    """T-F-26 (contract section 4.3): one INSERT, and its id comes back."""
    before = count_rows(db_session, ApiCollectionLog)

    first_id = open_scheduled_run(db_session)
    second_id = open_scheduled_run(db_session)

    assert isinstance(first_id, int)
    assert second_id != first_id
    assert count_rows(db_session, ApiCollectionLog) == before + 2
    assert count_rows(db_session, ApiCollectionLog, ApiCollectionLog.id == first_id) == 1


@pytest.mark.db
def test_open_run_does_not_commit(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """Contract CV-7: a repository function never commits; the caller does."""
    with worker_sessions() as session:
        log_id = open_scheduled_run(session)
        # No commit: closing the session throws the row away.

    assert count_rows(db_session, ApiCollectionLog, ApiCollectionLog.id == log_id) == 0


@pytest.mark.db
def test_open_run_leaves_the_vocabulary_to_the_check_constraints(
    db_session: Session, expect_violation: Callable[..., AbstractContextManager[None]]
) -> None:
    """Contract section 4.3: an unknown source is refused by the database, not by the function."""
    with expect_violation("ck_api_collection_logs_source"):
        collection_logs_repo.open_run(db_session, source="not_a_source", job_name="collect_images")
    with expect_violation("ck_api_collection_logs_job_name"):
        collection_logs_repo.open_run(db_session, source="datagovsg", job_name="retain_images")


# ---------------------------------------------------------------------
# T-F-27: back-fill periods
# ---------------------------------------------------------------------
@pytest.mark.db
def test_open_run_for_a_backfill_stores_both_dates(db_session: Session) -> None:
    """T-F-27 (contract LOG-4, LOG-12): both dates are in the row at INSERT time."""
    # Rule (contract LOG-4): a back-fill sends period_start and period_end with the INSERT.
    image_id = collection_logs_repo.open_run(
        db_session,
        source="datagovsg",
        job_name="backfill_images",
        period_start=DAY_A,
        period_end=DAY_A,
    )
    weather_id = collection_logs_repo.open_run(
        db_session,
        source="open_meteo_archive",
        job_name="backfill_weather",
        period_start=date(2024, 1, 1),
        period_end=date(2024, 1, 31),
    )

    image_row = stored_row(db_session, image_id)
    assert (image_row.period_start, image_row.period_end) == (DAY_A, DAY_A)
    assert image_row.status == "running"
    weather_row = stored_row(db_session, weather_id)
    assert (weather_row.period_start, weather_row.period_end) == (
        date(2024, 1, 1),
        date(2024, 1, 31),
    )


@pytest.mark.db
@pytest.mark.parametrize(
    ("job_name", "period_start", "period_end"),
    [
        ("backfill_images", DAY_A, None),  # one date alone
        ("backfill_images", None, DAY_A),  # the other date alone
        ("collect_images", DAY_A, None),  # one date alone, also for a scheduled job
        ("backfill_images", None, None),  # a back-fill name without dates
        ("backfill_weather", None, None),
        ("backfill_weather", DAY_B, DAY_A),  # the end before the start
    ],
)
def test_open_run_refuses_a_broken_period_before_any_insert(
    job_name: str, period_start: date | None, period_end: date | None, db_session: Session
) -> None:
    """T-F-27 (contract section 4.3): ValueError, and no row was written."""
    before = count_rows(db_session, ApiCollectionLog)

    with pytest.raises(ValueError):
        collection_logs_repo.open_run(
            db_session,
            source="datagovsg",
            job_name=job_name,
            period_start=period_start,
            period_end=period_end,
        )

    assert count_rows(db_session, ApiCollectionLog) == before


# ---------------------------------------------------------------------
# T-F-28: close_run
# ---------------------------------------------------------------------
@pytest.mark.db
def test_close_run_sets_every_closing_value_together(db_session: Session) -> None:
    """T-F-28 (contract LOG-5): status, finished_at, counts, attempts, status code, message."""
    log_id = open_scheduled_run(db_session)

    # Rule (contract LOG-5): ONE statement sets all closing values.
    closed = collection_logs_repo.close_run(
        db_session,
        log_id,
        status="partial",
        records_fetched=6,
        records_inserted=4,
        attempt_count=3,
        http_status=503,
        error_message="2 of 6 frames failed",
    )

    assert closed is True
    row = stored_row(db_session, log_id)
    assert row.status == "partial"
    assert row.records_fetched == 6
    assert row.records_inserted == 4
    assert row.attempt_count == 3
    assert row.http_status == 503
    assert row.error_message == "2 of 6 frames failed"
    assert row.finished_at is not None
    assert row.finished_at >= row.started_at


@pytest.mark.db
@pytest.mark.parametrize("status", ["success", "partial", "failed"])
def test_close_run_accepts_each_closed_status(status: str, db_session: Session) -> None:
    """T-F-28 (contract section 4.3): the three ways a run can end."""
    log_id = open_scheduled_run(db_session)

    closed = collection_logs_repo.close_run(
        db_session,
        log_id,
        status=status,
        records_fetched=1,
        records_inserted=1,
        attempt_count=1,
        http_status=200,
        error_message=None,
    )

    assert closed is True
    row = stored_row(db_session, log_id)
    assert row.status == status
    assert row.error_message is None


@pytest.mark.db
def test_close_run_takes_the_finish_time_from_the_database_clock(db_session: Session) -> None:
    """T-F-28 (contract LOG-3): finished_at is now() of the database; started_at is untouched."""
    now = database_now(db_session)
    earlier = now - timedelta(hours=1)
    # A running row that started an hour ago (the start time is set explicitly: TST-6).
    row = factories.make_collection_log(db_session, started_at=earlier)
    log_id = row.id

    collection_logs_repo.close_run(
        db_session,
        log_id,
        status="success",
        records_fetched=6,
        records_inserted=6,
        attempt_count=1,
        http_status=200,
        error_message=None,
    )

    stored = stored_row(db_session, log_id)
    assert stored.finished_at == now
    assert stored.started_at == earlier


@pytest.mark.db
def test_close_run_does_not_commit(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """Contract CV-7: the closing UPDATE is committed by the caller, not by the repository."""
    log_id = open_scheduled_run(db_session)
    db_session.commit()

    with worker_sessions() as session:
        closed = collection_logs_repo.close_run(
            session,
            log_id,
            status="success",
            records_fetched=1,
            records_inserted=1,
            attempt_count=1,
            http_status=200,
            error_message=None,
        )
        # No commit: closing the session undoes the UPDATE.

    assert closed is True
    db_session.expire_all()
    assert stored_row(db_session, log_id).status == "running"


@pytest.mark.db
def test_close_run_stores_a_sanitized_message(db_session: Session) -> None:
    """Contract LOG-11: close_run applies sanitize_error_message to every message."""
    log_id = open_scheduled_run(db_session)
    message = (
        "list call failed with key "
        + FAKE_LTA_KEY
        + "  at https://api.data.gov.sg/v1/transport/traffic-images?date_time=x"
    )

    collection_logs_repo.close_run(
        db_session,
        log_id,
        status="failed",
        records_fetched=0,
        records_inserted=0,
        attempt_count=1,
        http_status=None,
        error_message=message,
        secrets=(FAKE_LTA_KEY,),
    )

    stored_message = stored_row(db_session, log_id).error_message
    assert stored_message == "list call failed with key <redacted> at <url>"
    assert (FAKE_LTA_KEY in stored_message) is False


# ---------------------------------------------------------------------
# T-F-29: a closed row is never changed again
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_second_close_run_changes_nothing_and_returns_false(db_session: Session) -> None:
    """T-F-29 (contract LOG-5): WHERE id = :id AND status = 'running'."""
    log_id = open_scheduled_run(db_session)
    first = collection_logs_repo.close_run(
        db_session,
        log_id,
        status="success",
        records_fetched=6,
        records_inserted=6,
        attempt_count=1,
        http_status=200,
        error_message=None,
    )

    # Rule (contract LOG-5): a second close for the same id changes nothing.
    second = collection_logs_repo.close_run(
        db_session,
        log_id,
        status="failed",
        records_fetched=0,
        records_inserted=0,
        attempt_count=9,
        http_status=500,
        error_message="a late second close",
    )

    assert first is True
    assert second is False
    row = stored_row(db_session, log_id)
    assert row.status == "success"
    assert row.records_fetched == 6
    assert row.records_inserted == 6
    assert row.attempt_count == 1
    assert row.http_status == 200
    assert row.error_message is None


@pytest.mark.db
def test_close_run_for_an_id_that_does_not_exist_returns_false(db_session: Session) -> None:
    """T-F-29 (contract LOG-5): True only when exactly one row changed."""
    log_id = open_scheduled_run(db_session)
    missing_id = log_id + 1_000_000

    closed = collection_logs_repo.close_run(
        db_session,
        missing_id,
        status="success",
        records_fetched=0,
        records_inserted=0,
        attempt_count=1,
        http_status=None,
        error_message=None,
    )

    assert closed is False
    assert stored_row(db_session, log_id).status == "running"


@pytest.mark.db
def test_close_run_closes_only_the_row_with_that_id(db_session: Session) -> None:
    """T-F-29 (contract LOG-5): another running row of the same job stays open."""
    first_id = open_scheduled_run(db_session)
    second_id = open_scheduled_run(db_session)

    collection_logs_repo.close_run(
        db_session,
        first_id,
        status="success",
        records_fetched=6,
        records_inserted=0,
        attempt_count=1,
        http_status=200,
        error_message=None,
    )

    assert stored_row(db_session, first_id).status == "success"
    other = stored_row(db_session, second_id)
    assert other.status == "running"
    assert other.finished_at is None


# ---------------------------------------------------------------------
# T-F-30: values are made to fit the CHECK constraints
# ---------------------------------------------------------------------
@pytest.mark.db
def test_close_run_clamps_values_that_would_break_a_check(db_session: Session) -> None:
    """T-F-30 (contract section 4.3): negative counts, attempt_count 0, http_status 99."""
    log_id = open_scheduled_run(db_session)

    # Rule (contract 4.3): a wrong number must never be the reason a row stays open.
    closed = collection_logs_repo.close_run(
        db_session,
        log_id,
        status="failed",
        records_fetched=-5,
        records_inserted=-1,
        attempt_count=0,
        http_status=99,
        error_message="nothing usable",
    )

    assert closed is True
    row = stored_row(db_session, log_id)
    assert row.status == "failed"
    assert row.records_fetched == 0
    assert row.records_inserted == 0
    assert row.attempt_count == 1
    assert row.http_status is None


@pytest.mark.db
@pytest.mark.parametrize(
    ("given_attempts", "stored_attempts"),
    [(-3, 1), (0, 1), (1, 1), (32767, 32767), (32768, 32767), (1_000_000, 32767)],
)
def test_close_run_keeps_attempt_count_between_1_and_32767(
    given_attempts: int, stored_attempts: int, db_session: Session
) -> None:
    """T-F-30 (contract section 4.3, LOG-8): attempt_count is clamped to 1..32767."""
    log_id = open_scheduled_run(db_session)

    closed = collection_logs_repo.close_run(
        db_session,
        log_id,
        status="failed",
        records_fetched=0,
        records_inserted=0,
        attempt_count=given_attempts,
        http_status=None,
        error_message="x",
    )

    assert closed is True
    assert stored_row(db_session, log_id).attempt_count == stored_attempts


@pytest.mark.db
@pytest.mark.parametrize(
    ("given_status", "stored_status"),
    [(99, None), (600, None), (0, None), (-1, None), (100, 100), (204, 204), (599, 599)],
)
def test_close_run_stores_only_an_http_status_between_100_and_599(
    given_status: int, stored_status: int | None, db_session: Session
) -> None:
    """T-F-30 (contract section 4.3): an http_status outside 100..599 becomes NULL."""
    log_id = open_scheduled_run(db_session)

    closed = collection_logs_repo.close_run(
        db_session,
        log_id,
        status="failed",
        records_fetched=0,
        records_inserted=0,
        attempt_count=1,
        http_status=given_status,
        error_message="x",
    )

    assert closed is True
    assert stored_row(db_session, log_id).http_status == stored_status


@pytest.mark.db
@pytest.mark.parametrize("unknown_status", ["running", "done", "SUCCESS", ""])
def test_close_run_refuses_an_unknown_status(unknown_status: str, db_session: Session) -> None:
    """T-F-30 (contract section 4.3): ValueError; the row stays as it was."""
    log_id = open_scheduled_run(db_session)

    with pytest.raises(ValueError):
        collection_logs_repo.close_run(
            db_session,
            log_id,
            status=unknown_status,
            records_fetched=0,
            records_inserted=0,
            attempt_count=1,
            http_status=None,
            error_message=None,
        )

    row = stored_row(db_session, log_id)
    assert row.status == "running"
    assert row.finished_at is None


# ---------------------------------------------------------------------
# T-F-31: sanitize_error_message (no database)
# ---------------------------------------------------------------------
def test_sanitize_redacts_every_secret() -> None:
    """T-F-31 (contract LOG-11): every non-empty text of 'secrets' becomes <redacted>."""
    message = f"first {FAKE_LTA_KEY} second {FAKE_DATAGOV_KEY} third {FAKE_LTA_KEY}"

    # Rule (contract LOG-11): a key never reaches error_message.
    cleaned = collection_logs_repo.sanitize_error_message(
        message, secrets=(FAKE_LTA_KEY, FAKE_DATAGOV_KEY)
    )

    assert cleaned == "first <redacted> second <redacted> third <redacted>"


def test_sanitize_ignores_an_empty_secret() -> None:
    """T-F-31 (contract LOG-11): only NON-EMPTY texts of 'secrets' are replaced."""
    cleaned = collection_logs_repo.sanitize_error_message("http 503", secrets=("", FAKE_LTA_KEY))

    assert cleaned == "http 503"


def test_sanitize_redacts_a_key_that_contains_another_key() -> None:
    """T-F-31 (contract LOG-11): no piece of a longer key is left behind."""
    short_key = "abc-not-real"
    long_key = short_key + "-longer-not-real"

    cleaned = collection_logs_repo.sanitize_error_message(
        f"key {long_key} end", secrets=(short_key, long_key)
    )

    assert cleaned is not None
    assert "longer" not in cleaned
    assert short_key not in cleaned
    assert cleaned.startswith("key <redacted>")


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "download failed https://images.data.gov.sg/a.jpg?sig=abc now",
            "download failed <url> now",
        ),
        ("see http://example.org and ftp://example.org/x", "see <url> and <url>"),
        ("postgresql+psycopg://user:pw@127.0.0.1:5432/db is down", "<url> is down"),
        ("no url here: http 503", "no url here: http 503"),
    ],
)
def test_sanitize_replaces_everything_that_looks_like_a_url(message: str, expected: str) -> None:
    """T-F-31 (contract LOG-11): scheme://... up to the next space becomes <url>."""
    assert collection_logs_repo.sanitize_error_message(message) == expected


def test_sanitize_replaces_characters_outside_printable_ascii() -> None:
    """T-F-31 (contract LOG-11): every character outside 0x20..0x7E becomes '?'."""
    # Built with chr() so that this file stays plain ASCII.
    message = "caf" + chr(0xE9) + " line" + chr(0x0A) + "tab" + chr(0x09) + "del" + chr(0x7F)

    assert collection_logs_repo.sanitize_error_message(message) == "caf? line?tab?del?"


def test_sanitize_collapses_runs_of_spaces_and_strips() -> None:
    """T-F-31 (contract LOG-11): runs of spaces become one space; the result is stripped."""
    assert collection_logs_repo.sanitize_error_message("   a    b  c   ") == "a b c"


def test_sanitize_cuts_a_long_text_to_500_characters_ending_in_three_dots() -> None:
    """T-F-31 (contract LOG-11): 600 characters become 500, the last three being '...'."""
    cleaned = collection_logs_repo.sanitize_error_message("x" * 600)

    assert cleaned == "x" * 497 + "..."
    assert len(cleaned) == 500


def test_sanitize_keeps_a_text_of_exactly_500_characters() -> None:
    """T-F-31 (contract LOG-11): only a text that is too long is cut."""
    text = "y" * 500

    assert collection_logs_repo.sanitize_error_message(text) == text
    assert collection_logs_repo.sanitize_error_message(text + "y") == "y" * 497 + "..."


@pytest.mark.parametrize("blank", [None, "", "   ", chr(0x20) * 40])
def test_sanitize_turns_a_blank_text_into_none(blank: str | None) -> None:
    """T-F-31 (contract LOG-11): None or a blank text gives None."""
    assert collection_logs_repo.sanitize_error_message(blank) is None


def test_sanitize_leaves_an_ordinary_message_as_it_is() -> None:
    """T-F-31 (contract LOG-10, LOG-11): the fixed words of the contract pass unchanged."""
    message = "2 of 6 frames failed: 4703 download failed (http 503); 4712 no_trusted_capture_time"

    assert collection_logs_repo.sanitize_error_message(message, secrets=(FAKE_LTA_KEY,)) == message


# ---------------------------------------------------------------------
# T-F-32: leftover rows
# ---------------------------------------------------------------------
@pytest.mark.db
def test_close_leftover_runs_closes_the_running_rows_of_the_named_jobs(
    db_session: Session,
) -> None:
    """T-F-32 (contract LOG-13): failed, with the leftover text; other rows are untouched."""
    images_id = factories.make_collection_log(db_session).id
    weather_id = factories.make_collection_log(
        db_session, source="open_meteo", job_name="sync_weather"
    ).id
    holidays_id = factories.make_collection_log(
        db_session, source="nager_date", job_name="sync_holidays"
    ).id
    backfill_id = factories.make_collection_log(
        db_session, job_name="backfill_images", period_start=DAY_A, period_end=DAY_A
    ).id
    success_id = closed_log(
        db_session,
        source="datagovsg",
        job_name="collect_images",
        status="success",
        started_at=T0,
        finished_at=T0 + timedelta(seconds=5),
        records_fetched=6,
        records_inserted=6,
    ).id
    failed_id = closed_log(
        db_session,
        source="open_meteo",
        job_name="sync_weather",
        status="failed",
        started_at=T0,
        finished_at=T0 + timedelta(seconds=9),
        error_message="http 503",
        http_status=503,
    ).id

    # Rule (contract LOG-13): one UPDATE for the 'running' rows of the named jobs.
    closed = collection_logs_repo.close_leftover_runs(
        db_session, job_names=("collect_images", "sync_weather", "sync_holidays")
    )

    assert closed == 3
    now = database_now(db_session)
    for log_id in (images_id, weather_id, holidays_id):
        row = stored_row(db_session, log_id)
        assert row.status == "failed"
        assert row.error_message == LEFTOVER_TEXT
        assert row.finished_at == now
        # No other column is touched.
        assert row.records_fetched == 0
        assert row.records_inserted == 0
        assert row.attempt_count == 1
        assert row.http_status is None
    backfill = stored_row(db_session, backfill_id)
    assert backfill.status == "running"
    assert backfill.finished_at is None
    assert backfill.error_message is None
    success = stored_row(db_session, success_id)
    assert success.status == "success"
    assert success.finished_at == T0 + timedelta(seconds=5)
    assert success.error_message is None
    assert success.records_inserted == 6
    failed = stored_row(db_session, failed_id)
    assert failed.status == "failed"
    assert failed.finished_at == T0 + timedelta(seconds=9)
    assert failed.error_message == "http 503"


@pytest.mark.db
def test_close_leftover_runs_for_a_backfill_name_leaves_the_scheduled_jobs_alone(
    db_session: Session,
) -> None:
    """T-F-32 (contract LOG-13, LOG-14): each program closes only its own job names."""
    images_id = factories.make_collection_log(db_session).id
    image_backfill_id = factories.make_collection_log(
        db_session, job_name="backfill_images", period_start=DAY_A, period_end=DAY_A
    ).id
    weather_backfill_id = factories.make_collection_log(
        db_session,
        source="open_meteo_archive",
        job_name="backfill_weather",
        period_start=DAY_A,
        period_end=DAY_B,
    ).id

    closed = collection_logs_repo.close_leftover_runs(db_session, job_names=("backfill_images",))

    assert closed == 1
    assert stored_row(db_session, image_backfill_id).status == "failed"
    assert stored_row(db_session, image_backfill_id).error_message == LEFTOVER_TEXT
    assert stored_row(db_session, images_id).status == "running"
    assert stored_row(db_session, weather_backfill_id).status == "running"


@pytest.mark.db
def test_close_leftover_runs_returns_zero_when_nothing_is_running(db_session: Session) -> None:
    """T-F-32 (contract section 4.3): the number of rows closed is returned."""
    success_id = closed_log(
        db_session, source="datagovsg", job_name="collect_images", status="success", started_at=T0
    ).id

    closed = collection_logs_repo.close_leftover_runs(
        db_session, job_names=("collect_images", "sync_weather", "sync_holidays")
    )

    assert closed == 0
    assert stored_row(db_session, success_id).status == "success"


@pytest.mark.db
def test_close_leftover_runs_refuses_an_empty_list_of_jobs(db_session: Session) -> None:
    """T-F-32 (contract section 4.3): an empty job_names raises ValueError."""
    running_id = factories.make_collection_log(db_session).id

    with pytest.raises(ValueError):
        collection_logs_repo.close_leftover_runs(db_session, job_names=())

    assert stored_row(db_session, running_id).status == "running"


# ---------------------------------------------------------------------
# T-F-33: the reads of a back-fill restart
# ---------------------------------------------------------------------
def add_backfill_rows(session: Session) -> None:
    """Insert the back-fill rows the two tests below read.

    Day A: one 'partial' and one 'failed' row. Day B: one 'success' row.
    Day C: a 'running' row only. Day D: a 'success' row of ANOTHER source and job.
    """
    closed_log(
        session,
        source="datagovsg",
        job_name="backfill_images",
        status="partial",
        started_at=T0,
        period_start=DAY_A,
        period_end=DAY_A,
        error_message="some frames missing",
    )
    closed_log(
        session,
        source="datagovsg",
        job_name="backfill_images",
        status="failed",
        started_at=T0 + timedelta(minutes=1),
        period_start=DAY_A,
        period_end=DAY_A,
        error_message="stopped early",
    )
    closed_log(
        session,
        source="datagovsg",
        job_name="backfill_images",
        status="success",
        started_at=T0 + timedelta(minutes=2),
        period_start=DAY_B,
        period_end=DAY_B,
    )
    factories.make_collection_log(
        session, job_name="backfill_images", period_start=DAY_C, period_end=DAY_C
    )
    closed_log(
        session,
        source="open_meteo_archive",
        job_name="backfill_weather",
        status="success",
        started_at=T0 + timedelta(minutes=3),
        period_start=DAY_D,
        period_end=DAY_D,
    )


@pytest.mark.db
@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (("partial",), {(DAY_A, DAY_A)}),
        (("success",), {(DAY_B, DAY_B)}),
        (("failed",), {(DAY_A, DAY_A)}),
        (("success", "partial"), {(DAY_A, DAY_A), (DAY_B, DAY_B)}),
        (("success", "partial", "failed"), {(DAY_A, DAY_A), (DAY_B, DAY_B)}),
    ],
)
def test_closed_backfill_periods_returns_the_periods_of_the_asked_statuses(
    statuses: tuple[str, ...], expected: set[tuple[date, date]], db_session: Session
) -> None:
    """T-F-33 (contract section 4.3): asked statuses only; 'running' rows never count."""
    add_backfill_rows(db_session)

    periods = collection_logs_repo.closed_backfill_periods(
        db_session, source="datagovsg", job_name="backfill_images", statuses=statuses
    )

    # Day C (running only) and day D (another source and job) are never in the answer.
    assert periods == expected


@pytest.mark.db
def test_closed_backfill_periods_is_per_source_and_job(db_session: Session) -> None:
    """T-F-33 (contract section 4.3): 'every row of this source and job'."""
    add_backfill_rows(db_session)

    weather = collection_logs_repo.closed_backfill_periods(
        db_session,
        source="open_meteo_archive",
        job_name="backfill_weather",
        statuses=("success", "partial", "failed"),
    )
    wrong_pair = collection_logs_repo.closed_backfill_periods(
        db_session,
        source="open_meteo_archive",
        job_name="backfill_images",
        statuses=("success", "partial", "failed"),
    )

    assert weather == {(DAY_D, DAY_D)}
    assert wrong_pair == set()


@pytest.mark.db
@pytest.mark.parametrize("bad_statuses", [(), ("running",), ("success", "running"), ("done",)])
def test_closed_backfill_periods_refuses_a_status_that_is_not_closed(
    bad_statuses: tuple[str, ...], db_session: Session
) -> None:
    """T-F-33 (contract section 4.3): ValueError for 'running', an unknown status or none."""
    with pytest.raises(ValueError):
        collection_logs_repo.closed_backfill_periods(
            db_session, source="datagovsg", job_name="backfill_images", statuses=bad_statuses
        )


@pytest.mark.db
def test_closed_backfill_periods_writes_nothing(db_session: Session) -> None:
    """T-F-33 (contract section 4.3): the function is read-only."""
    add_backfill_rows(db_session)
    before = count_rows(db_session, ApiCollectionLog)

    collection_logs_repo.closed_backfill_periods(
        db_session, source="datagovsg", job_name="backfill_images", statuses=("success",)
    )

    assert count_rows(db_session, ApiCollectionLog) == before
    assert count_rows(db_session, ApiCollectionLog, ApiCollectionLog.status == "running") == 1


def add_finished_rows(session: Session) -> tuple[datetime, datetime, datetime]:
    """Insert three closed image back-fill rows and return their finish times, oldest first.

    The 'success' row is the oldest, the 'partial' row is newer and the
    'failed' row is the newest. A still newer row of ANOTHER job and a
    'running' row are added too; neither may count.
    """
    success_at = T0 + timedelta(hours=1)
    partial_at = T0 + timedelta(hours=2)
    failed_at = T0 + timedelta(hours=3)
    for status, finished_at, day in (
        ("success", success_at, DAY_A),
        ("partial", partial_at, DAY_B),
        ("failed", failed_at, DAY_C),
    ):
        closed_log(
            session,
            source="datagovsg",
            job_name="backfill_images",
            status=status,
            started_at=T0,
            finished_at=finished_at,
            period_start=day,
            period_end=day,
            error_message=None if status == "success" else "see the counts",
        )
    closed_log(
        session,
        source="datagovsg",
        job_name="collect_images",
        status="success",
        started_at=T0,
        finished_at=T0 + timedelta(hours=9),
    )
    factories.make_collection_log(
        session, job_name="backfill_images", period_start=DAY_D, period_end=DAY_D
    )
    return success_at, partial_at, failed_at


@pytest.mark.db
def test_newest_finished_at_with_two_statuses_ignores_a_newer_failed_row(
    db_session: Session,
) -> None:
    """T-F-33 (contract section 4.3): only the rows of the asked statuses count."""
    _success_at, partial_at, _failed_at = add_finished_rows(db_session)

    newest = collection_logs_repo.newest_finished_at(
        db_session, job_name="backfill_images", statuses=("success", "partial")
    )

    assert newest == partial_at


@pytest.mark.db
def test_newest_finished_at_by_default_counts_every_closed_row(db_session: Session) -> None:
    """T-F-33 (contract section 4.3): the default statuses are all three closed ones."""
    success_at, _partial_at, failed_at = add_finished_rows(db_session)

    newest = collection_logs_repo.newest_finished_at(db_session, job_name="backfill_images")
    only_success = collection_logs_repo.newest_finished_at(
        db_session, job_name="backfill_images", statuses=("success",)
    )

    assert newest == failed_at
    assert only_success == success_at


@pytest.mark.db
def test_newest_finished_at_counts_every_source_of_the_job(db_session: Session) -> None:
    """T-F-33 (contract section 4.3): 'the rows of this job (any source)'."""
    older = T0 + timedelta(hours=1)
    newer = T0 + timedelta(hours=2)
    closed_log(
        db_session,
        source="nager_date",
        job_name="sync_holidays",
        status="success",
        started_at=T0,
        finished_at=older,
    )
    closed_log(
        db_session,
        source="school_calendar_csv",
        job_name="sync_holidays",
        status="success",
        started_at=T0,
        finished_at=newer,
    )

    assert collection_logs_repo.newest_finished_at(db_session, job_name="sync_holidays") == newer
    # With a source, only the rows of that source count (the start-up rule of SCH-6).
    assert (
        collection_logs_repo.newest_finished_at(
            db_session, job_name="sync_holidays", source="nager_date"
        )
        == older
    )
    assert (
        collection_logs_repo.newest_finished_at(
            db_session, job_name="sync_holidays", source="holidays_library"
        )
        is None
    )


@pytest.mark.db
def test_newest_finished_at_is_none_when_the_job_has_no_closed_row(db_session: Session) -> None:
    """T-F-33 (contract section 4.3): None when no row matches; a running row is not one."""
    factories.make_collection_log(db_session, source="open_meteo", job_name="sync_weather")

    assert collection_logs_repo.newest_finished_at(db_session, job_name="sync_weather") is None
