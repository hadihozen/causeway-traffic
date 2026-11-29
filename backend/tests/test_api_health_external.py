"""Tests of GET /api/v1/health/external-apis (Phase 4 contract, section 12.1).

The endpoint answers one question: "is the collector still fetching data from
the external sources?". It reads the log table "api_collection_logs", where
the worker writes one row per run and per source. It never calls a source.

Words used below:
- "closed row": a log row whose run has ended (success, partial or failed).
- "stale": the last successful run of a source is older than its threshold.

The file has two parts.

Part 1, WITHOUT a database: the rules that turn the facts of one source into
a status (HE-6, HE-8), the list of sources (HE-2) and the summary (HE-10).
They are plain functions, so every case can be written down exactly.

Part 2, WITH the test database (mark "db"): the endpoint over seeded log rows
(T-R-25 to T-R-33). The rows are inserted with explicit timestamps and the
request time is fixed, because now() does not move inside one test (TST-6).
The expected values are typed from the contract, not read from the code.
"""

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, update
from sqlalchemy.orm import Session

from app.api.deps import get_now
from app.core.config import Settings
from app.database.session import get_db
from app.models import ApiCollectionLog, Camera, TrafficImage
from app.repositories import collection_health as collection_health_repo
from app.repositories.collection_health import SourceLogFacts
from app.services import collection_health as collection_health_service
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import closed_log, use_api_settings

HEALTH_URL: str = api_url("/health/external-apis")

# The request time of every test in this file.
NOW: datetime = datetime(2026, 11, 15, 6, 0, 10, tzinfo=UTC)

# The listed sources with the default settings, in the order of HE-2, with
# their thresholds: 15 minutes, 45 minutes, three days.
DEFAULT_SOURCES: list[tuple[str, str, int]] = [
    ("datagovsg", "collect_images", 900),
    ("open_meteo", "sync_weather", 2700),
    ("nager_date", "sync_holidays", 259_200),
    ("holidays_library", "sync_holidays", 259_200),
    ("school_calendar_csv", "sync_holidays", 259_200),
]

RESPONSE_KEYS: set[str] = {"status", "checked_at", "newest_frame_captured_at", "sources"}
SOURCE_KEYS: set[str] = {
    "source",
    "job_name",
    "status",
    "stale_reason",
    "last_attempt_at",
    "last_attempt_status",
    "last_success_at",
    "consecutive_failures",
    "stale_after_seconds",
}


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def ago(seconds: float) -> datetime:
    """The moment that many seconds before the request time."""
    return NOW - timedelta(seconds=seconds)


def facts(
    *,
    last_attempt: float | None,
    last_status: str | None,
    last_success: float | None,
    failures: int = 0,
) -> SourceLogFacts:
    """The facts of one source; the two times are given as "seconds before NOW"."""
    return SourceLogFacts(
        last_attempt_at=None if last_attempt is None else ago(last_attempt),
        last_attempt_status=last_status,
        last_success_at=None if last_success is None else ago(last_success),
        consecutive_failures=failures,
    )


def moment(text: str | None) -> datetime | None:
    """Parse a time of an answer. It must carry its UTC offset (HE-12)."""
    if text is None:
        return None
    parsed = datetime.fromisoformat(text)
    assert parsed.utcoffset() is not None, "a time in the answer has no UTC offset"
    return parsed


def add_run(
    session: Session,
    source: str,
    job_name: str,
    status: str,
    finished_seconds_ago: float,
    *,
    took: float = 5,
    **columns: Any,
) -> ApiCollectionLog:
    """Insert one closed log row that ended that many seconds before NOW."""
    return closed_log(
        session,
        source=source,
        job_name=job_name,
        status=status,
        started_at=ago(finished_seconds_ago + took),
        finished_at=ago(finished_seconds_ago),
        **columns,
    )


def read_health(client: TestClient) -> dict[str, Any]:
    """Call the endpoint, check the status code and return the body."""
    response = client.get(HEALTH_URL)
    assert response.status_code == 200, response.text
    return response.json()


def by_source(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The items of "sources", by their source name."""
    return {item["source"]: item for item in body["sources"]}


def use_unreachable_database(api_app: FastAPI, unreachable_engine: Engine) -> None:
    """Make every request of this application get a session whose database is down."""

    def override_get_db() -> Iterator[Session]:
        session = Session(unreachable_engine)
        try:
            yield session
        finally:
            session.close()

    api_app.dependency_overrides[get_db] = override_get_db


@pytest.fixture
def fixed_time(api_app: FastAPI, collector_settings: Settings) -> None:
    """The endpoint reads the test's settings and its request time is NOW (HE-11)."""
    # Without this the thresholds would come from the owner's own settings.
    use_api_settings(api_app, collector_settings)
    api_app.dependency_overrides[get_now] = lambda: NOW


@pytest.fixture
def empty_log(db_session: Session) -> None:
    """Start from an empty log and no stored frame, inside the test's own transaction.

    Both tables are empty after a normal test run anyway. This only makes the
    expectations independent of a row another program may have left. The
    deletes are undone with everything else when the test ends.
    """
    db_session.execute(delete(TrafficImage))
    db_session.execute(delete(ApiCollectionLog))
    db_session.commit()


# =====================================================================
# Part 1: without a database
# =====================================================================
@pytest.mark.parametrize(
    ("source_facts", "expected"),
    [
        # HE-6 never_run: no closed row.
        (facts(last_attempt=None, last_status=None, last_success=None), ("never_run", None)),
        # HE-6 ok: the newest closed row is a success and it is recent enough.
        (facts(last_attempt=10, last_status="success", last_success=10), ("ok", None)),
        # Exactly at the threshold is NOT stale: stale needs "older than".
        (facts(last_attempt=900, last_status="success", last_success=900), ("ok", None)),
        # One second more: stale, and no run was closed recently either.
        (
            facts(last_attempt=901, last_status="success", last_success=901),
            ("stale", "no_recent_runs"),
        ),
        # HE-6 degraded: a recent success exists, the newest row is partial or failed.
        (facts(last_attempt=10, last_status="partial", last_success=100), ("degraded", None)),
        (
            facts(last_attempt=10, last_status="failed", last_success=100, failures=1),
            ("degraded", None),
        ),
        # A success right at the threshold still counts for "degraded".
        (facts(last_attempt=10, last_status="failed", last_success=900), ("degraded", None)),
        # HE-8 not_succeeding: runs are closed, but the last success is too old.
        (
            facts(last_attempt=10, last_status="failed", last_success=2000, failures=3),
            ("stale", "not_succeeding"),
        ),
        (
            facts(last_attempt=10, last_status="partial", last_success=2000),
            ("stale", "not_succeeding"),
        ),
        # The last attempt exactly at the threshold is still "recent".
        (
            facts(last_attempt=900, last_status="failed", last_success=2000),
            ("stale", "not_succeeding"),
        ),
        (
            facts(last_attempt=901, last_status="failed", last_success=2000),
            ("stale", "no_recent_runs"),
        ),
        # No success row at all is stale too.
        (
            facts(last_attempt=10, last_status="failed", last_success=None, failures=2),
            ("stale", "not_succeeding"),
        ),
        (
            facts(last_attempt=5000, last_status="failed", last_success=None, failures=2),
            ("stale", "no_recent_runs"),
        ),
        (
            facts(last_attempt=10, last_status="partial", last_success=None),
            ("stale", "not_succeeding"),
        ),
    ],
)
def test_derive_status_follows_the_rules_of_the_contract(
    source_facts: SourceLogFacts, expected: tuple[str, str | None]
) -> None:
    """HE-6, HE-8: the status of one source and, when stale, which kind of stale."""
    # Rule (contract HE-6, HE-8), with a threshold of 900 seconds.
    result = collection_health_service.derive_status(source_facts, now=NOW, stale_after_seconds=900)

    assert result == expected


def test_derive_status_uses_the_threshold_it_is_given() -> None:
    """HE-7: the same facts are ok under one threshold and stale under a smaller one."""
    success_five_minutes_ago = facts(last_attempt=300, last_status="success", last_success=300)

    relaxed = collection_health_service.derive_status(
        success_five_minutes_ago, now=NOW, stale_after_seconds=300
    )
    strict = collection_health_service.derive_status(
        success_five_minutes_ago, now=NOW, stale_after_seconds=299
    )

    assert relaxed == ("ok", None)
    assert strict == ("stale", "no_recent_runs")


def test_health_pairs_lists_five_sources_in_order_with_the_default_thresholds(
    collector_settings: Settings,
) -> None:
    """T-R-31 (HE-2, HE-7): five sources by default; never open_meteo_archive."""
    pairs = collection_health_service.health_pairs(collector_settings)

    assert pairs == DEFAULT_SOURCES
    assert "open_meteo_archive" not in [source for source, _job, _seconds in pairs]


def test_health_pairs_lists_lta_datamall_first_only_when_it_is_the_image_source(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-R-31 (HE-2): six sources with TRAFFIC_IMAGE_SOURCE=lta_datamall."""
    settings = make_collector_settings(traffic_image_source="lta_datamall")

    pairs = collection_health_service.health_pairs(settings)

    assert pairs == [("lta_datamall", "collect_images", 900), *DEFAULT_SOURCES]


def test_health_pairs_takes_the_thresholds_from_the_settings(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-R-32 (HE-2, HE-7): images, weather and the three holiday sources each use their setting."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall",
        health_images_stale_seconds=11,
        health_weather_stale_seconds=22,
        health_holidays_stale_seconds=33,
    )

    pairs = collection_health_service.health_pairs(settings)

    assert [seconds for _source, _job, seconds in pairs] == [11, 11, 22, 33, 33, 33]


OK = facts(last_attempt=10, last_status="success", last_success=10)
DEGRADED = facts(last_attempt=10, last_status="failed", last_success=100, failures=1)
STALE = facts(last_attempt=10, last_status="failed", last_success=None, failures=4)
NEVER = facts(last_attempt=None, last_status=None, last_success=None)


@pytest.mark.parametrize(
    ("facts_in_order", "expected_summary"),
    [
        ([NEVER, NEVER, NEVER, NEVER, NEVER], "never_run"),  # every source never_run
        ([OK, OK, OK, OK, OK], "ok"),
        ([OK, OK, DEGRADED, OK, OK], "degraded"),
        ([OK, OK, OK, OK, NEVER], "degraded"),  # one source never ran, the others are ok
        ([NEVER, NEVER, NEVER, NEVER, OK], "degraded"),
        ([OK, STALE, OK, OK, OK], "stale"),
        ([NEVER, NEVER, STALE, NEVER, NEVER], "stale"),  # stale wins over never_run
        ([DEGRADED, DEGRADED, DEGRADED, DEGRADED, STALE], "stale"),  # and over degraded
    ],
)
def test_the_summary_status_follows_he_10(
    collector_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    facts_in_order: list[SourceLogFacts],
    expected_summary: str,
) -> None:
    """HE-10: never_run, else stale, else degraded (also for a never_run source), else ok."""
    answers = {
        source: item for (source, _job, _seconds), item in zip(DEFAULT_SOURCES, facts_in_order)
    }
    asked: list[tuple[str, str]] = []
    newest_frame = datetime(2020, 1, 1, tzinfo=UTC)  # very old on purpose (HE-9)

    def read_source_facts(session: object, *, source: str, job_name: str) -> SourceLogFacts:
        asked.append((source, job_name))
        return answers[source]

    # The service reaches the repository through its module (CV-8), so the
    # stand-ins are placed there. No database is used.
    monkeypatch.setattr(collection_health_repo, "read_source_facts", read_source_facts)
    monkeypatch.setattr(
        collection_health_repo, "newest_frame_captured_at", lambda session: newest_frame
    )

    answer = collection_health_service.read_external_api_health(
        object(),  # type: ignore[arg-type]  # the stand-ins never use the session
        settings=collector_settings,
        now=NOW,
    )

    assert answer.status == expected_summary
    assert asked == [(source, job) for source, job, _seconds in DEFAULT_SOURCES]
    assert answer.checked_at == NOW
    # A plain fact: it is handed through and changes no status.
    assert answer.newest_frame_captured_at == newest_frame
    assert [item.consecutive_failures for item in answer.sources] == [
        item.consecutive_failures for item in facts_in_order
    ]
    assert [item.last_attempt_at for item in answer.sources] == [
        item.last_attempt_at for item in facts_in_order
    ]


# =====================================================================
# Part 2: with the test database
# =====================================================================
@pytest.mark.db
def test_an_empty_log_reports_every_source_and_the_summary_as_never_run(
    client: TestClient, fixed_time: None, empty_log: None
) -> None:
    """T-R-25 (HE-5, HE-6, HE-10): no closed row: never_run, all facts empty, no frame."""
    body = read_health(client)

    assert set(body) == RESPONSE_KEYS
    assert body["status"] == "never_run"
    assert moment(body["checked_at"]) == NOW  # HE-11: the request time
    assert body["newest_frame_captured_at"] is None
    assert len(body["sources"]) == 5
    for item, (source, job_name, stale_after) in zip(body["sources"], DEFAULT_SOURCES):
        assert set(item) == SOURCE_KEYS
        assert item == {
            "source": source,
            "job_name": job_name,
            "status": "never_run",
            "stale_reason": None,
            "last_attempt_at": None,
            "last_attempt_status": None,
            "last_success_at": None,
            "consecutive_failures": 0,
            "stale_after_seconds": stale_after,
        }


@pytest.mark.db
def test_a_recent_success_for_every_source_reports_ok(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-26 (HE-5, HE-6, HE-7): every source and the summary are ok; the times are finished_at."""
    for source, job_name, _stale_after in DEFAULT_SOURCES:
        add_run(db_session, source, job_name, "success", 60, took=8)
    db_session.commit()

    # Rule (contract HE-6): the newest closed row is a success and it is recent.
    body = read_health(client)

    assert body["status"] == "ok"
    assert [item["source"] for item in body["sources"]] == [
        source for source, _job, _seconds in DEFAULT_SOURCES
    ]
    for item, (_source, job_name, stale_after) in zip(body["sources"], DEFAULT_SOURCES):
        assert item["job_name"] == job_name
        assert item["status"] == "ok"
        assert item["stale_reason"] is None
        # finished_at of the row (60 s ago), not its started_at (68 s ago).
        assert moment(item["last_attempt_at"]) == ago(60)
        assert moment(item["last_success_at"]) == ago(60)
        assert item["last_attempt_status"] == "success"
        assert item["consecutive_failures"] == 0
        assert item["stale_after_seconds"] == stale_after


@pytest.mark.db
@pytest.mark.parametrize(("newer_status", "expected_failures"), [("partial", 0), ("failed", 1)])
def test_a_recent_success_followed_by_a_partial_or_failed_run_is_degraded(
    client: TestClient,
    db_session: Session,
    fixed_time: None,
    empty_log: None,
    newer_status: str,
    expected_failures: int,
) -> None:
    """T-R-27 (HE-6, HE-10): not stale, and the newest closed row is partial or failed."""
    for source, job_name, _stale_after in DEFAULT_SOURCES:
        add_run(db_session, source, job_name, "success", 300)
    add_run(db_session, "open_meteo", "sync_weather", newer_status, 30)
    db_session.commit()

    body = read_health(client)

    weather = by_source(body)["open_meteo"]
    assert weather["status"] == "degraded"
    assert weather["stale_reason"] is None
    assert weather["last_attempt_status"] == newer_status
    assert moment(weather["last_attempt_at"]) == ago(30)
    assert moment(weather["last_success_at"]) == ago(300)
    assert weather["consecutive_failures"] == expected_failures
    # The other four are untouched, and the summary is the worst of them.
    others = [item["status"] for item in body["sources"] if item["source"] != "open_meteo"]
    assert others == ["ok", "ok", "ok", "ok"]
    assert body["status"] == "degraded"


@pytest.mark.db
def test_a_source_that_never_ran_next_to_ok_sources_makes_the_summary_degraded(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-27 (HE-10): "degraded when any is degraded or never_run"."""
    for source, job_name, _stale_after in DEFAULT_SOURCES[:4]:
        add_run(db_session, source, job_name, "success", 60)
    db_session.commit()

    body = read_health(client)

    assert [item["status"] for item in body["sources"]] == ["ok", "ok", "ok", "ok", "never_run"]
    assert body["status"] == "degraded"


@pytest.mark.db
def test_old_rows_are_stale_because_no_run_was_closed_recently(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-28 (HE-6, HE-8): the last rows are old: stale with no_recent_runs."""
    # Images: threshold 900 s. The last success ended 901 s ago; a failed run after it is old too.
    add_run(db_session, "datagovsg", "collect_images", "success", 1200)
    add_run(db_session, "datagovsg", "collect_images", "failed", 901)
    # Weather: threshold 2700 s. One success, one second too old.
    add_run(db_session, "open_meteo", "sync_weather", "success", 2701)
    db_session.commit()

    # Rule (contract HE-8): no run was closed recently: the worker is not running.
    body = read_health(client)

    sources = by_source(body)
    images = sources["datagovsg"]
    assert (images["status"], images["stale_reason"]) == ("stale", "no_recent_runs")
    assert images["last_attempt_status"] == "failed"
    assert moment(images["last_attempt_at"]) == ago(901)
    assert moment(images["last_success_at"]) == ago(1200)
    assert images["consecutive_failures"] == 1
    weather = sources["open_meteo"]
    assert (weather["status"], weather["stale_reason"]) == ("stale", "no_recent_runs")
    assert weather["last_attempt_status"] == "success"
    assert body["status"] == "stale"


@pytest.mark.db
def test_recent_failed_runs_without_a_recent_success_are_stale_and_not_succeeding(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-28 (HE-6, HE-8): runs are closed, but none succeeds: stale with not_succeeding."""
    # An old success, then recent failures.
    add_run(db_session, "datagovsg", "collect_images", "success", 2000)
    add_run(db_session, "datagovsg", "collect_images", "failed", 120)
    add_run(db_session, "datagovsg", "collect_images", "failed", 60)
    # No success at all, a recent failure.
    add_run(db_session, "open_meteo", "sync_weather", "failed", 30)
    # Every recent run is partial; the last success is too old (threshold three days).
    add_run(db_session, "nager_date", "sync_holidays", "success", 300_000)
    add_run(db_session, "nager_date", "sync_holidays", "partial", 3600)
    # The other two holiday sources are fine.
    add_run(db_session, "holidays_library", "sync_holidays", "success", 3600)
    add_run(db_session, "school_calendar_csv", "sync_holidays", "success", 3600)
    db_session.commit()

    body = read_health(client)

    sources = by_source(body)
    images = sources["datagovsg"]
    assert (images["status"], images["stale_reason"]) == ("stale", "not_succeeding")
    assert images["consecutive_failures"] == 2
    assert moment(images["last_success_at"]) == ago(2000)
    weather = sources["open_meteo"]
    assert (weather["status"], weather["stale_reason"]) == ("stale", "not_succeeding")
    assert weather["last_success_at"] is None
    assert weather["consecutive_failures"] == 1
    nager = sources["nager_date"]
    assert (nager["status"], nager["stale_reason"]) == ("stale", "not_succeeding")
    assert nager["last_attempt_status"] == "partial"
    assert nager["consecutive_failures"] == 0
    assert sources["holidays_library"]["status"] == "ok"
    assert sources["school_calendar_csv"]["status"] == "ok"
    # stale_reason is set ONLY for a stale source.
    assert sources["holidays_library"]["stale_reason"] is None
    assert body["status"] == "stale"


@pytest.mark.db
def test_running_rows_and_back_fill_rows_change_no_field_of_the_answer(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-29 (HE-3, plan 7): only closed rows of exactly that source AND job name count."""
    for source, job_name, _stale_after in DEFAULT_SOURCES:
        add_run(db_session, source, job_name, "success", 60)
    db_session.commit()
    before = read_health(client)
    assert before["status"] == "ok"

    # Newer rows that must not count:
    for source, job_name, _stale_after in DEFAULT_SOURCES:
        # a run that has not ended yet (status 'running', no finished_at);
        factories.make_collection_log(
            db_session, source=source, job_name=job_name, started_at=ago(5)
        )
    day = date(2026, 11, 1)
    # back-fill rows of the same sources, newer and failed;
    add_run(
        db_session, "datagovsg", "backfill_images", "failed", 3, period_start=day, period_end=day
    )
    add_run(
        db_session, "open_meteo", "backfill_weather", "failed", 3, period_start=day, period_end=day
    )
    add_run(
        db_session,
        "open_meteo_archive",
        "backfill_weather",
        "failed",
        3,
        period_start=day,
        period_end=day,
    )
    # a running back-fill row;
    factories.make_collection_log(
        db_session,
        source="datagovsg",
        job_name="backfill_images",
        started_at=ago(2),
        period_start=day,
        period_end=day,
    )
    # and failed rows where the source belongs to another job than the listed one.
    add_run(db_session, "datagovsg", "sync_weather", "failed", 2)
    add_run(db_session, "open_meteo", "collect_images", "failed", 2)
    db_session.commit()

    # Rule (contract HE-3): back-fill rows and running rows never change the answer.
    after = read_health(client)

    assert after == before
    assert [item["consecutive_failures"] for item in after["sources"]] == [0, 0, 0, 0, 0]
    assert "open_meteo_archive" not in by_source(after)


@pytest.mark.db
def test_a_source_with_only_a_running_row_is_still_never_run(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-29 (HE-3): "The API does not guess from the age of a running row"."""
    factories.make_collection_log(
        db_session, source="datagovsg", job_name="collect_images", started_at=ago(100_000)
    )
    db_session.commit()

    body = read_health(client)

    images = by_source(body)["datagovsg"]
    assert images["status"] == "never_run"
    assert images["last_attempt_at"] is None
    assert body["status"] == "never_run"


@pytest.mark.db
def test_consecutive_failures_counts_failed_rows_after_the_last_success(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-30 (HE-5): a partial row is neither counted nor does it reset the count."""
    # Oldest first: failed, SUCCESS, failed, partial, failed.
    add_run(db_session, "datagovsg", "collect_images", "failed", 500)
    add_run(db_session, "datagovsg", "collect_images", "success", 400)
    add_run(db_session, "datagovsg", "collect_images", "failed", 300)
    add_run(db_session, "datagovsg", "collect_images", "partial", 200)
    add_run(db_session, "datagovsg", "collect_images", "failed", 100)
    # No success row at all: every failed row counts.
    for seconds in (300, 200, 100):
        add_run(db_session, "open_meteo", "sync_weather", "failed", seconds)
    # A success AFTER failures sets the count back to 0.
    add_run(db_session, "nager_date", "sync_holidays", "failed", 300)
    add_run(db_session, "nager_date", "sync_holidays", "failed", 200)
    add_run(db_session, "nager_date", "sync_holidays", "success", 100)
    db_session.commit()

    body = read_health(client)

    sources = by_source(body)
    images = sources["datagovsg"]
    assert images["consecutive_failures"] == 2  # the failed row before the success is not counted
    assert images["last_attempt_status"] == "failed"
    assert moment(images["last_success_at"]) == ago(400)
    assert images["status"] == "degraded"  # the success 400 s ago is within 900 s
    assert sources["open_meteo"]["consecutive_failures"] == 3
    assert sources["open_meteo"]["last_success_at"] is None
    assert sources["nager_date"]["consecutive_failures"] == 0
    assert sources["nager_date"]["status"] == "ok"


@pytest.mark.db
def test_rows_with_the_same_started_at_are_ordered_by_id(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-30 (HE-4): "newest" is ORDER BY started_at DESC, id DESC; the id breaks a tie."""
    same_start = ago(100)
    # Source 1: the success was inserted FIRST (smaller id), then the failed row.
    closed_log(
        db_session,
        source="nager_date",
        job_name="sync_holidays",
        status="success",
        started_at=same_start,
        finished_at=ago(90),
    )
    closed_log(
        db_session,
        source="nager_date",
        job_name="sync_holidays",
        status="failed",
        started_at=same_start,
        finished_at=ago(80),
    )
    # Source 2: the other way round. The failed row has the smaller id, but
    # the LATER finished_at: the id decides, not finished_at.
    closed_log(
        db_session,
        source="holidays_library",
        job_name="sync_holidays",
        status="failed",
        started_at=same_start,
        finished_at=ago(80),
    )
    closed_log(
        db_session,
        source="holidays_library",
        job_name="sync_holidays",
        status="success",
        started_at=same_start,
        finished_at=ago(90),
    )
    db_session.commit()

    body = read_health(client)

    sources = by_source(body)
    failed_last = sources["nager_date"]
    assert failed_last["last_attempt_status"] == "failed"
    assert moment(failed_last["last_attempt_at"]) == ago(80)
    assert failed_last["consecutive_failures"] == 1
    assert failed_last["status"] == "degraded"
    success_last = sources["holidays_library"]
    assert success_last["last_attempt_status"] == "success"
    assert moment(success_last["last_attempt_at"]) == ago(90)
    assert success_last["consecutive_failures"] == 0
    assert success_last["status"] == "ok"


@pytest.mark.db
def test_five_sources_are_listed_by_default_and_never_the_weather_archive(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-31 (HE-2): the order of HE-2; lta_datamall and open_meteo_archive are not listed."""
    day = date(2026, 11, 1)
    # Rows of the two sources that must not be listed.
    add_run(db_session, "lta_datamall", "collect_images", "failed", 60)
    add_run(
        db_session,
        "open_meteo_archive",
        "backfill_weather",
        "success",
        60,
        period_start=day,
        period_end=day,
    )
    db_session.commit()

    body = read_health(client)

    assert [(item["source"], item["job_name"]) for item in body["sources"]] == [
        (source, job_name) for source, job_name, _seconds in DEFAULT_SOURCES
    ]
    # The unlisted rows change nothing: every listed source is never_run.
    assert body["status"] == "never_run"


@pytest.mark.db
def test_lta_datamall_is_listed_first_when_it_is_the_chosen_image_source(
    api_app: FastAPI,
    client: TestClient,
    db_session: Session,
    fixed_time: None,
    empty_log: None,
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-R-31 (HE-2): six sources with TRAFFIC_IMAGE_SOURCE=lta_datamall."""
    use_api_settings(api_app, make_collector_settings(traffic_image_source="lta_datamall"))
    # What Phase 4 really produces with that setting: DataMall fails, the mirror stores.
    add_run(db_session, "lta_datamall", "collect_images", "failed", 62)
    add_run(db_session, "datagovsg", "collect_images", "success", 60)
    db_session.commit()

    body = read_health(client)

    assert [(item["source"], item["job_name"]) for item in body["sources"]] == [
        ("lta_datamall", "collect_images"),
        *[(source, job_name) for source, job_name, _seconds in DEFAULT_SOURCES],
    ]
    datamall = body["sources"][0]
    assert (datamall["status"], datamall["stale_reason"]) == ("stale", "not_succeeding")
    assert datamall["consecutive_failures"] == 1
    assert datamall["stale_after_seconds"] == 900  # both image sources use the image threshold
    assert body["sources"][1]["status"] == "ok"
    assert "open_meteo_archive" not in by_source(body)


@pytest.mark.db
def test_the_thresholds_come_from_the_settings_and_the_threshold_itself_is_not_stale(
    api_app: FastAPI,
    client: TestClient,
    db_session: Session,
    fixed_time: None,
    empty_log: None,
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-R-32 (HE-6, HE-7): stale_after_seconds per source; exactly at the threshold is ok."""
    use_api_settings(
        api_app,
        make_collector_settings(
            health_images_stale_seconds=100,
            health_weather_stale_seconds=200,
            health_holidays_stale_seconds=300,
        ),
    )
    # Ended exactly 100 s ago (and STARTED 160 s ago: finished_at is what counts).
    add_run(db_session, "datagovsg", "collect_images", "success", 100, took=60)
    add_run(db_session, "open_meteo", "sync_weather", "success", 201)  # one second too old
    add_run(db_session, "nager_date", "sync_holidays", "success", 300)  # exactly at it
    add_run(db_session, "holidays_library", "sync_holidays", "success", 301)
    add_run(db_session, "school_calendar_csv", "sync_holidays", "success", 299)
    db_session.commit()

    # Rule (contract HE-6): stale means now - last_success_at > stale_after_seconds.
    body = read_health(client)

    assert [item["stale_after_seconds"] for item in body["sources"]] == [100, 200, 300, 300, 300]
    assert [item["status"] for item in body["sources"]] == ["ok", "stale", "ok", "stale", "ok"]
    assert body["status"] == "stale"


@pytest.mark.db
def test_newest_frame_captured_at_is_the_newest_capture_of_an_active_camera(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-33 (HE-9): the greatest captured_at, of any status, over the active cameras."""
    older = datetime(2026, 11, 15, 5, 40, 0, tzinfo=UTC)
    newest_active = datetime(2026, 11, 15, 5, 56, 8, tzinfo=UTC)
    newer_but_inactive = datetime(2026, 11, 15, 5, 59, 0, tzinfo=UTC)
    factories.make_traffic_image(
        db_session, camera_id=factories.get_camera(db_session, "2701").id, captured_at=older
    )
    # A 'duplicate' row (a camera that stands still) counts as well: any status.
    factories.make_traffic_image(
        db_session,
        camera_id=factories.get_camera(db_session, "4713").id,
        captured_at=newest_active,
        status="duplicate",
        storage_path=None,
        file_size_bytes=None,
    )
    # A frame of a camera that is not active is not looked at.
    inactive = factories.get_camera(db_session, "2702")
    factories.make_traffic_image(db_session, camera_id=inactive.id, captured_at=newer_but_inactive)
    db_session.execute(update(Camera).where(Camera.id == inactive.id).values(is_active=False))
    db_session.commit()

    body = read_health(client)

    assert moment(body["newest_frame_captured_at"]) == newest_active
    # A plain fact: it changes no status (HE-9). The log is empty, so nothing ran.
    assert [item["status"] for item in body["sources"]] == ["never_run"] * 5
    assert body["status"] == "never_run"


@pytest.mark.db
def test_an_old_newest_frame_does_not_change_the_status_of_a_succeeding_source(
    client: TestClient, db_session: Session, fixed_time: None, empty_log: None
) -> None:
    """T-R-33 (HE-9, fact F-5): the feed can stand still while every poll succeeds."""
    long_ago = datetime(2024, 1, 15, 0, 0, tzinfo=UTC)
    factories.make_traffic_image(db_session, captured_at=long_ago)
    for source, job_name, _stale_after in DEFAULT_SOURCES:
        add_run(db_session, source, job_name, "success", 30)
    db_session.commit()

    body = read_health(client)

    assert moment(body["newest_frame_captured_at"]) == long_ago
    assert [item["status"] for item in body["sources"]] == ["ok"] * 5
    assert body["status"] == "ok"


@pytest.mark.db
def test_the_answer_holds_no_error_message_and_no_external_call_is_made(
    client: TestClient,
    db_session: Session,
    fixed_time: None,
    empty_log: None,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-33 (HE-1, HE-12): facts only; the endpoint probes nothing."""
    # A text that would be recognised anywhere in the answer.
    stored_message = "list call failed: http 503 marker-7c1e2235"
    add_run(
        db_session,
        "datagovsg",
        "collect_images",
        "failed",
        30,
        error_message=stored_message,
        http_status=503,
        attempt_count=3,
    )
    db_session.commit()

    # No respx route is defined: any HTTP request to a source would fail the request.
    response = client.get(HEALTH_URL)

    assert response.status_code == 200, response.text
    assert respx_mock.calls.call_count == 0
    assert "error_message" not in response.text
    assert "marker-7c1e2235" not in response.text
    assert "http 503" not in response.text
    # The endpoint is public (section 12): a header that is no token changes nothing.
    again = client.get(HEALTH_URL, headers={"Authorization": "Bearer not-a-token"})
    assert again.status_code == 200, again.text
    assert again.json() == response.json()


@pytest.mark.db
def test_health_external_apis_is_503_when_the_database_is_down(
    api_app: FastAPI, client: TestClient, fixed_time: None, unreachable_engine: Engine
) -> None:
    """T-R-33 (section 12): a database that does not answer gives 503 database_unavailable."""
    use_unreachable_database(api_app, unreachable_engine)

    response = client.get(HEALTH_URL)

    assert_error(response, 503, "database_unavailable")
    # Nothing of the failed connection is given away.
    for internal in ("127.0.0.1", "nobody", "psycopg", "causeway_traffic_test"):
        assert internal not in response.text
