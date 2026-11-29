"""The image back-fill command: fetching archived camera frames of past days.

"Back-fill" means collecting data for a time that has already passed. The
command asks the data.gov.sg mirror for the camera snapshot of past moments,
one day at a time, and stores the frames through the same pipeline as live
collection (Phase 4 contract, section 7.7; test cases T-I-53 to T-I-59).

What is checked here:

- snapshot_moments: the moments of one Singapore-local day;
- one day: one log row with the day as its period, each call with exactly its
  date_time, a pause between two snapshots, only the wanted cameras downloaded;
- restart: which days run and which are skipped (success, partial, failed);
- an 'expired' frame gets its file back (back-fill only);
- politeness: when the source answers 429 or 5xx the pause is doubled, the
  snapshot is tried once more, and then the command stops;
- main(): refused argument values, --dry-run, the leftovers, the exit codes
  and the released lock.

NO test of this file fetches anything from the archive: every request is
answered by respx. The archive answer is the real saved 2024 answer WITHOUT
its image_metadata (a changed variant), because only one real frame file
exists and it must stand for every camera. No test sleeps: the wait is the
fake clock. Image files go to pytest's tmp_path.

Only the tests marked "db" need the PostgreSQL test database.
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import ApiCollectionLog, Camera, TrafficImage
from app.services import lta_service
from app.services.collection_runs import RunOutcome, RunResult
from app.workers import backfill_images as backfill
from app.workers.backfill_images import BackfillPlan, BackfillReport
from app.workers.startup import ProcessContext
from tests.collection_fixtures import (
    DATAGOVSG_LIST_URL,
    FakeClock,
    camera_object,
    cameras_of,
    closed_log,
    count_rows,
    load_fixture_bytes,
    load_fixture_json,
    only_cameras,
    sample_frame_bytes,
    without_image_metadata,
)
from tests.factories import get_camera, make_collection_log, make_traffic_image

# For a test that registers a route which must NOT be called.
ROUTES_MAY_STAY_UNCALLED = pytest.mark.respx(assert_all_called=False)

PAST_2024_LIST: str = "datagovsg_traffic_images_past.json"
IMAGE_HOST: str = "images.data.gov.sg"
SINGAPORE: ZoneInfo = ZoneInfo("Asia/Singapore")

# The six checkpoint cameras of database/seed.sql (typed out on purpose).
SIX_CAMERAS: tuple[str, ...] = ("2701", "2702", "2704", "4703", "4712", "4713")

# The day the tests back-fill, and the day before it.
DAY: date = date(2024, 1, 15)
DAY_BEFORE: date = date(2024, 1, 14)
# A step of eight hours gives three snapshots a day: 00:00, 08:00 and 16:00.
STEP_SECONDS: int = 28_800
ASKED_DAY: list[str] = ["2024-01-15T00:00:00", "2024-01-15T08:00:00", "2024-01-15T16:00:00"]
ASKED_DAY_BEFORE: list[str] = [
    "2024-01-14T00:00:00",
    "2024-01-14T08:00:00",
    "2024-01-14T16:00:00",
]

# Every camera of the real 2024 answer was captured at 2024-01-15T07:58:06+08:00.
PAST_CAPTURED_AT: datetime = datetime(2024, 1, 14, 23, 58, 6, tzinfo=UTC)
# The one real frame file (README of the fixtures folder).
SAMPLE_MD5: str = "bb614aea5bf332379547c73353870167"

# Typed from the contract (sections 4.3 and 4.5), not imported from the code.
LEFTOVER_MESSAGE: str = "run did not finish; closed as failed at start-up"
EXIT_OK: int = 0
EXIT_ERROR: int = 1
EXIT_REFUSED: int = 2
EXIT_RUN_FAILED: int = 4
EXIT_SOURCE_BACKOFF: int = 5

# A closed log row needs explicit timestamps: now() stands still inside a test.
LOG_TIME: datetime = datetime(2026, 11, 14, 12, 0, 0, tzinfo=UTC)


def past_key_of(camera_id: str) -> str:
    """The storage key of a camera's frame of the 2024 answer (contract STO-7)."""
    return f"{camera_id}/2024/01/14/{camera_id}_20240114T235806Z.jpg"


def changed_archive_answer() -> Any:
    """A CHANGED variant of the real 2024 answer: every image_metadata removed."""
    return without_image_metadata(load_fixture_json(PAST_2024_LIST))


@dataclass
class ArchiveSource:
    """A stand-in for the list API of the archive."""

    payload: Any
    # date_time text -> the status every call for that moment is answered with.
    failing: dict[str, int] = field(default_factory=dict)
    # Statuses for the NEXT calls, whatever moment they ask for (used up one by one).
    next_statuses: list[int] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    parameter_names: list[list[str]] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        date_time = request.url.params.get("date_time", "")
        self.asked.append(date_time)
        self.parameter_names.append(sorted(request.url.params.keys()))
        if self.next_statuses:
            return httpx.Response(self.next_statuses.pop(0))
        if date_time in self.failing:
            return httpx.Response(self.failing[date_time])
        return httpx.Response(200, json=self.payload)


@dataclass
class Backfill:
    """Everything one back-fill test needs, bundled so the tests stay short."""

    db: Session
    sessions: Callable[[], Session]
    client: httpx.Client
    settings: Settings
    root: Path
    clock: FakeClock
    router: respx.MockRouter
    requested: list[str] = field(default_factory=list)  # image URLs asked for, in order

    def serve_archive(self, payload: Any | None = None) -> ArchiveSource:
        """Answer every list call from an ArchiveSource."""
        source = ArchiveSource(changed_archive_answer() if payload is None else payload)
        self.router.get(DATAGOVSG_LIST_URL).mock(side_effect=source)
        return source

    def serve_frames(self, body: bytes | None = None) -> respx.Route:
        """Answer every request to the image host with the real frame; note the URL.

        Routes for single URLs must be added BEFORE this one (first match wins).
        """
        data = sample_frame_bytes() if body is None else body

        def answer(request: httpx.Request) -> httpx.Response:
            self.requested.append(str(request.url))
            return httpx.Response(200, content=data)

        return self.router.route(method="GET", host=IMAGE_HOST).mock(side_effect=answer)

    def run(self, *, settings: Settings | None = None, **overrides: Any) -> BackfillReport:
        """Run run_backfill for DAY with the fake clock (commits the arrangement first)."""
        options: dict[str, Any] = {
            "first_day": DAY,
            "last_day": DAY,
            "max_days": 1,
            "step_seconds": STEP_SECONDS,
            "pause_seconds": 5.0,
            "retry_partial": False,
            "redo": False,
        }
        options.update(overrides)
        self.db.commit()
        return backfill.run_backfill(
            self.client,
            self.sessions,
            settings or self.settings,
            storage_root=self.root,
            sleep=self.clock.sleep,
            now=self.clock.now,
            **options,
        )

    def logs(self) -> list[ApiCollectionLog]:
        """The log rows of the image back-fill, oldest first."""
        self.db.expire_all()
        statement = (
            select(ApiCollectionLog)
            .where(ApiCollectionLog.job_name == "backfill_images")
            .order_by(ApiCollectionLog.id)
        )
        return list(self.db.execute(statement).scalars())

    def images(self) -> list[tuple[str, TrafficImage]]:
        """(source camera id, row) of every stored frame, by capture time and camera."""
        self.db.expire_all()
        statement = (
            select(Camera.source_camera_id, TrafficImage)
            .join(Camera, Camera.id == TrafficImage.camera_id)
            .order_by(TrafficImage.captured_at, Camera.source_camera_id)
        )
        return [(row[0], row[1]) for row in self.db.execute(statement)]

    def files(self) -> list[str]:
        """The files below the image folder, as relative paths with forward slashes."""
        found = [path for path in self.root.rglob("*") if path.is_file()]
        return sorted(path.relative_to(self.root).as_posix() for path in found)

    def closed_day(self, day: date, status: str) -> None:
        """Insert a closed back-fill log row for one day (not committed)."""
        closed_log(
            self.db,
            source="datagovsg",
            job_name="backfill_images",
            status=status,
            started_at=LOG_TIME,
            period_start=day,
            period_end=day,
        )


@pytest.fixture
def env(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    collector_client: httpx.Client,
    collector_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    respx_mock: respx.MockRouter,
) -> Iterator[Backfill]:
    """The bundle of fixtures of one back-fill test (needs the database)."""
    yield Backfill(
        db=db_session,
        sessions=worker_sessions,
        client=collector_client,
        settings=collector_settings,
        root=storage_root,
        clock=fake_clock,
        router=respx_mock,
    )


# ---------------------------------------------------------------------
# T-I-54: the moments of a day (no database)
# ---------------------------------------------------------------------
def test_snapshot_moments_are_288_for_a_step_of_300_seconds() -> None:
    """T-I-54 (contract section 7.7): from 00:00:00 of the local day, below 24:00:00."""
    moments = backfill.snapshot_moments(DAY, 300)

    assert len(moments) == 288
    assert moments[0] == datetime(2024, 1, 15, 0, 0, 0, tzinfo=SINGAPORE)
    assert moments[-1] == datetime(2024, 1, 15, 23, 55, 0, tzinfo=SINGAPORE)
    # Oldest first, one step apart.
    assert moments == sorted(moments)
    steps = {later - earlier for earlier, later in zip(moments, moments[1:], strict=False)}
    assert steps == {timedelta(seconds=300)}


def test_snapshot_moments_are_aware_singapore_times_of_that_local_day() -> None:
    """T-I-54 (contract CV-5, BF-2): a 'day' is a Singapore-local day."""
    moments = backfill.snapshot_moments(DAY, STEP_SECONDS)

    assert [moment.utcoffset() for moment in moments] == [timedelta(hours=8)] * 3
    assert [moment.astimezone(SINGAPORE).date() for moment in moments] == [DAY] * 3
    # In UTC the Singapore day starts at 16:00 of the day before.
    assert [moment.astimezone(UTC) for moment in moments] == [
        datetime(2024, 1, 14, 16, 0, 0, tzinfo=UTC),
        datetime(2024, 1, 15, 0, 0, 0, tzinfo=UTC),
        datetime(2024, 1, 15, 8, 0, 0, tzinfo=UTC),
    ]


def test_parser_defaults_make_a_bare_call_small() -> None:
    """T-I-53 (contract BF-3): without arguments at most ONE day; nothing is forced."""
    arguments = backfill.build_parser().parse_args([])

    assert arguments.max_days == 1
    assert arguments.step_seconds == 300
    assert (arguments.retry_partial, arguments.redo, arguments.dry_run) == (False, False, False)


def _result(status: str, *, row_closed: bool = True) -> RunResult:
    """A RunResult of one back-fill day with this status."""
    return RunResult(
        source="datagovsg",
        job_name="backfill_images",
        log_id=1,
        outcome=RunOutcome(status=status),  # type: ignore[arg-type]
        row_closed=row_closed,
    )


@pytest.mark.parametrize(
    ("report", "exit_code"),
    [
        pytest.param(BackfillReport((), (), (), False), EXIT_OK, id="no-day-to-run"),
        pytest.param(
            BackfillReport((DAY,), (), (_result("success"),), False), EXIT_OK, id="success"
        ),
        pytest.param(
            BackfillReport((DAY,), (), (_result("partial"),), False), EXIT_OK, id="partial"
        ),
        pytest.param(
            BackfillReport((DAY,), (), (_result("failed"),), False), EXIT_RUN_FAILED, id="failed"
        ),
        pytest.param(
            BackfillReport((DAY,), (), (_result("success", row_closed=False),), False),
            EXIT_RUN_FAILED,
            id="row-not-closed",
        ),
        pytest.param(
            BackfillReport((DAY,), (), (_result("failed"),), True),
            EXIT_SOURCE_BACKOFF,
            id="stopped-early-wins",
        ),
    ],
)
def test_exit_code_for_a_report(report: BackfillReport, exit_code: int) -> None:
    """T-I-58 (contract BF-13): 5 when stopped early, 4 for a failed day, else 0."""
    assert backfill.exit_code_for(report) == exit_code


@pytest.mark.parametrize(
    "bad_option",
    [
        pytest.param({"pause_seconds": 1.5}, id="pause-below-2"),
        pytest.param({"step_seconds": 59}, id="step-below-60"),
    ],
)
def test_run_backfill_refuses_impolite_values_before_any_work(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
    bad_option: dict[str, Any],
) -> None:
    """Contract BF-2: the politeness limits hold for every caller of run_backfill."""
    options: dict[str, Any] = {"pause_seconds": 5.0, "step_seconds": STEP_SECONDS}
    options.update(bad_option)

    with pytest.raises(ValueError):
        backfill.run_backfill(
            collector_client,
            no_database,
            collector_settings,
            first_day=DAY,
            last_day=DAY,
            max_days=1,
            retry_partial=False,
            redo=False,
            storage_root=tmp_path,
            sleep=fake_clock.sleep,
            now=fake_clock.now,
            **options,
        )

    assert respx_mock.calls.call_count == 0
    assert fake_clock.waits == []


# ---------------------------------------------------------------------
# T-I-55: one day
# ---------------------------------------------------------------------
@pytest.mark.db
def test_one_day_writes_one_log_row_with_the_day_as_its_period(env: Backfill) -> None:
    """T-I-55 (contract BF-6, BF-7, LOG-12): one day, three snapshots, six frames."""
    payload = changed_archive_answer()
    source = env.serve_archive(payload)
    env.serve_frames()

    report = env.run(pause_seconds=2.0)

    assert report.days_done == (DAY,)
    assert report.days_skipped == ()
    assert report.stopped_early is False
    assert len(report.results) == 1
    assert report.results[0].row_closed is True

    # Rule (contract BF-6, LOG-12): ONE row; both period dates hold that day.
    logs = env.logs()
    assert len(logs) == 1
    log = logs[0]
    assert (log.source, log.job_name) == ("datagovsg", "backfill_images")
    assert (log.period_start, log.period_end) == (DAY, DAY)
    assert log.status == "success"
    assert log.error_message is None
    assert log.finished_at is not None
    # Rule (contract BF-8): the counts are the sums over the three snapshots.
    assert (log.records_fetched, log.records_inserted) == (18, 6)
    assert log.attempt_count == 1
    assert log.http_status == 200
    assert report.results[0].log_id == log.id

    # Rule (contract BF-7, IMG-12): each call carries exactly its date_time.
    assert source.asked == ASKED_DAY
    assert source.parameter_names == [["date_time"]] * 3
    # Rule (contract BF-7): a pause between two snapshots, never below 2 seconds.
    assert env.clock.waits == [2.0, 2.0]

    # Rule (contract IMG-10): from the 2024 answer only the wanted cameras are
    # downloaded (not 1001 and not 2706), and each frame only once.
    assert sorted(env.requested) == sorted(
        camera_object(payload, camera)["image"] for camera in SIX_CAMERAS
    )
    images = env.images()
    assert [camera for camera, _ in images] == list(SIX_CAMERAS)
    for _, row in images:
        assert row.status == "pending"
        assert row.captured_at == PAST_CAPTURED_AT
        assert row.collection_log_id == log.id
    assert env.files() == sorted(past_key_of(camera) for camera in SIX_CAMERAS)


@pytest.mark.db
def test_days_run_newest_first_and_moments_oldest_first(env: Backfill) -> None:
    """T-I-56 (contract BF-4): the newest day first; inside a day the oldest moment first."""
    source = env.serve_archive()
    env.serve_frames()

    report = env.run(first_day=DAY_BEFORE, last_day=DAY, max_days=2, pause_seconds=2.0)

    assert report.days_done == (DAY, DAY_BEFORE)
    assert source.asked == ASKED_DAY + ASKED_DAY_BEFORE
    # The pause is also kept between the last snapshot of a day and the first of the next.
    assert env.clock.waits == [2.0] * 5
    logs = env.logs()
    assert [(log.period_start, log.period_end, log.status) for log in logs] == [
        (DAY, DAY, "success"),
        (DAY_BEFORE, DAY_BEFORE, "success"),
    ]
    # The second day found every frame already stored: nothing was inserted or downloaded.
    assert [log.records_inserted for log in logs] == [6, 0]
    assert len(env.requested) == 6


# ---------------------------------------------------------------------
# T-I-56: restart
# ---------------------------------------------------------------------
def _plan(env: Backfill, **overrides: Any) -> BackfillPlan:
    """days_to_process for 9 to 14 November 2026 (commits the arrangement first)."""
    options: dict[str, Any] = {
        "first_day": date(2026, 11, 9),
        "last_day": date(2026, 11, 14),
        "max_days": 10,
        "retry_partial": False,
        "redo": False,
    }
    options.update(overrides)
    env.db.commit()
    return backfill.days_to_process(env.sessions, **options)


def _arrange_six_days(env: Backfill) -> None:
    """Six days with different histories in the log table."""
    env.closed_day(date(2026, 11, 14), "success")
    env.closed_day(date(2026, 11, 13), "partial")
    env.closed_day(date(2026, 11, 12), "failed")
    # 11 November: no row of the image back-fill at all, but a successful row
    # of ANOTHER job for the same day, which must not count.
    closed_log(
        env.db,
        source="open_meteo_archive",
        job_name="backfill_weather",
        status="success",
        started_at=LOG_TIME,
        period_start=date(2026, 11, 11),
        period_end=date(2026, 11, 11),
    )
    # 10 November: only a row that is still 'running' (never closed).
    make_collection_log(
        env.db,
        job_name="backfill_images",
        period_start=date(2026, 11, 10),
        period_end=date(2026, 11, 10),
    )
    # 9 November: a failed try and, later, a successful one.
    env.closed_day(date(2026, 11, 9), "failed")
    env.closed_day(date(2026, 11, 9), "success")


@pytest.mark.db
def test_restart_skips_success_and_partial_days_and_runs_failed_ones(env: Backfill) -> None:
    """T-I-56 (contract BF-5): which days run, newest first, and which are skipped."""
    _arrange_six_days(env)

    plan = _plan(env)

    assert plan.days_to_run == (date(2026, 11, 12), date(2026, 11, 11), date(2026, 11, 10))
    assert plan.skipped_success == (date(2026, 11, 14), date(2026, 11, 9))
    assert plan.skipped_partial == (date(2026, 11, 13),)


@pytest.mark.db
def test_bare_command_reaches_the_next_older_day_past_a_partial_one(env: Backfill) -> None:
    """T-I-56 (contract BF-3, BF-5): at most max_days; a partial day does not block the way."""
    _arrange_six_days(env)

    plan = _plan(env, max_days=1)

    # Not 13 November (partial) and not 14 November (success): the newest day
    # that was never finished.
    assert plan.days_to_run == (date(2026, 11, 12),)
    assert plan.skipped_partial == (date(2026, 11, 13),)


@pytest.mark.db
def test_retry_partial_runs_the_partial_days_again(env: Backfill) -> None:
    """T-I-56 (contract BF-5): --retry-partial runs partial days again; success stays skipped."""
    _arrange_six_days(env)

    plan = _plan(env, retry_partial=True)

    assert plan.days_to_run == (
        date(2026, 11, 13),
        date(2026, 11, 12),
        date(2026, 11, 11),
        date(2026, 11, 10),
    )
    assert plan.skipped_success == (date(2026, 11, 14), date(2026, 11, 9))
    assert plan.skipped_partial == ()


@pytest.mark.db
def test_redo_runs_every_day_again(env: Backfill) -> None:
    """T-I-56 (contract BF-5): --redo runs everything again, newest first."""
    _arrange_six_days(env)

    plan = _plan(env, redo=True)

    assert plan.days_to_run == tuple(date(2026, 11, day) for day in (14, 13, 12, 11, 10, 9))
    assert plan.skipped_success == ()
    assert plan.skipped_partial == ()


@pytest.mark.db
def test_second_start_skips_the_finished_day_and_runs_the_next_older_one(env: Backfill) -> None:
    """T-I-56 (contract BF-3, BF-5): two bare starts walk backwards, one day each."""
    source = env.serve_archive()
    env.serve_frames()

    first = env.run(first_day=DAY_BEFORE, last_day=DAY, max_days=1)
    assert first.days_done == (DAY,)
    assert source.asked == ASKED_DAY

    second = env.run(first_day=DAY_BEFORE, last_day=DAY, max_days=1)

    assert second.days_done == (DAY_BEFORE,)
    assert second.days_skipped == (DAY,)
    assert source.asked == ASKED_DAY + ASKED_DAY_BEFORE
    assert [(log.period_start, log.status) for log in env.logs()] == [
        (DAY, "success"),
        (DAY_BEFORE, "success"),
    ]


@pytest.mark.db
def test_partial_day_is_skipped_by_default_and_run_again_with_retry_partial(
    env: Backfill,
) -> None:
    """T-I-56 (contract BF-5): a partial day is a FINISHED day; it runs again only on purpose."""
    env.closed_day(DAY, "partial")
    source = env.serve_archive()
    env.serve_frames()

    default_start = env.run(first_day=DAY_BEFORE, last_day=DAY, max_days=1)

    assert default_start.days_done == (DAY_BEFORE,)
    assert default_start.days_skipped == (DAY,)
    assert source.asked == ASKED_DAY_BEFORE
    source.asked.clear()

    forced_start = env.run(first_day=DAY, last_day=DAY, max_days=1, retry_partial=True)

    assert forced_start.days_done == (DAY,)
    assert forced_start.days_skipped == ()
    assert source.asked == ASKED_DAY


# ---------------------------------------------------------------------
# T-I-57: an expired frame gets its file back (back-fill only)
# ---------------------------------------------------------------------
def _expired_row(env: Backfill, *, content_md5: str) -> int:
    """Insert an 'expired' row for camera 4713 at the capture time of the 2024 answer."""
    only_cameras(env.db, "4713")
    row = make_traffic_image(
        env.db,
        camera_id=get_camera(env.db, "4713").id,
        captured_at=PAST_CAPTURED_AT,
        status="expired",
        # An expired row holds no file (ck_traffic_images_expired_no_file).
        storage_path=None,
        content_md5=content_md5,
    )
    image_id = row.id
    env.db.commit()
    return image_id


@pytest.mark.db
def test_expired_row_is_restored_to_pending_when_the_md5_is_equal(env: Backfill) -> None:
    """T-I-57 (contract PIPE-8, BF-9): the SAME row gets status 'pending' and a storage_path."""
    image_id = _expired_row(env, content_md5=SAMPLE_MD5)
    env.serve_archive()
    image_route = env.serve_frames()

    report = env.run()

    assert report.results[0].outcome.status == "success"
    # A restored row is an update, not an insert (contract PIPE-12).
    assert report.results[0].outcome.records_inserted == 0
    images = env.images()
    assert len(images) == 1
    row = images[0][1]
    assert row.id == image_id
    assert row.status == "pending"
    assert row.storage_path == past_key_of("4713")
    assert row.content_md5 == SAMPLE_MD5
    assert env.files() == [past_key_of("4713")]
    assert (env.root / past_key_of("4713")).read_bytes() == sample_frame_bytes()
    # Downloaded once: the later snapshots of the day find the row 'pending'.
    assert image_route.call_count == 1


@pytest.mark.db
def test_expired_row_is_left_alone_when_the_md5_differs(env: Backfill) -> None:
    """T-I-57 (contract PIPE-8): other bytes than the row's MD5 are not kept."""
    image_id = _expired_row(env, content_md5="0" * 32)
    env.serve_archive()
    env.serve_frames()

    report = env.run()

    outcome = report.results[0].outcome
    assert outcome.status == "failed"
    assert outcome.error_message == (
        "3 of 3 snapshots not complete; first: 00:00 md5 mismatch: 4713"
    )
    images = env.images()
    assert len(images) == 1
    row = images[0][1]
    assert row.id == image_id
    assert row.status == "expired"
    assert row.storage_path is None
    assert row.content_md5 == "0" * 32
    assert env.files() == []


@pytest.mark.db
@ROUTES_MAY_STAY_UNCALLED
def test_scheduled_collector_does_not_restore_an_expired_row(env: Backfill) -> None:
    """T-I-57 (contract PIPE-8): 'The scheduled collector never does this.'"""
    image_id = _expired_row(env, content_md5=SAMPLE_MD5)
    log_id = make_collection_log(env.db).id
    env.db.commit()
    env.serve_archive()
    image_route = env.serve_frames()

    # The call of the scheduled job: no 'at', and refetch_expired stays False.
    outcome = lta_service.collect_images(
        env.client,
        env.sessions,
        env.settings,
        source="datagovsg",
        log_id=log_id,
        storage_root=env.root,
        sleep=env.clock.sleep,
        now=env.clock.now,
    )

    assert outcome.status == "success"
    assert outcome.records_inserted == 0
    assert image_route.call_count == 0
    row = env.images()[0][1]
    assert row.id == image_id
    assert row.status == "expired"
    assert row.storage_path is None
    assert env.files() == []


# ---------------------------------------------------------------------
# T-I-58: the source pushes back
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("status_code", [429, 503])
def test_persistent_429_or_5xx_on_a_list_call_doubles_the_pause_then_stops(
    env: Backfill, make_collector_settings: Callable[..., Settings], status_code: int
) -> None:
    """T-I-58 (contract BF-8, BF-10, I-8): one more try, then no further moment or day."""
    # No retries inside one call, so that the pauses are the only waits (contract TST-5).
    settings = make_collector_settings(http_max_retries=0)
    source = env.serve_archive()
    source.failing[ASKED_DAY[1]] = status_code
    env.serve_frames()

    report = env.run(settings=settings, first_day=DAY_BEFORE, last_day=DAY, max_days=2)

    # The pause before the second snapshot, then the doubled pause before its second try.
    assert env.clock.waits == [5.0, 10.0]
    assert source.asked == [ASKED_DAY[0], ASKED_DAY[1], ASKED_DAY[1]]
    assert report.stopped_early is True
    # No further day was started.
    assert report.days_done == (DAY,)
    assert backfill.exit_code_for(report) == EXIT_SOURCE_BACKOFF

    logs = env.logs()
    assert len(logs) == 1
    log = logs[0]
    # Rule (contract BF-8): a day that was not finished is 'failed', with its true counts.
    assert log.status == "failed"
    assert log.error_message is not None
    assert log.error_message.startswith("stopped early: ")
    assert log.error_message == (
        f"stopped early: after 1 of 3 snapshots; 08:00 list call failed: http {status_code}"
    )
    assert log.http_status == status_code
    assert (log.records_fetched, log.records_inserted) == (6, 6)
    assert (log.period_start, log.period_end) == (DAY, DAY)
    # The frames of the first snapshot are stored and stay.
    assert len(env.images()) == 6


@pytest.mark.db
def test_persistent_429_on_the_image_host_backs_off_the_whole_snapshot(
    env: Backfill, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-I-58 (contract BF-10, PIPE-16): the image host counts like the API host."""
    settings = make_collector_settings(http_max_retries=0)
    payload = changed_archive_answer()
    source = env.serve_archive(payload)
    limited_route = env.router.get(camera_object(payload, "2702")["image"]).mock(
        side_effect=lambda request: httpx.Response(429)
    )
    env.serve_frames()

    report = env.run(settings=settings)

    # No pause before the very first snapshot; the doubled pause before its second try.
    assert env.clock.waits == [10.0]
    assert source.asked == [ASKED_DAY[0], ASKED_DAY[0]]
    # The remaining downloads of the snapshot were not started, in both tries.
    assert env.requested == [camera_object(payload, "2701")["image"]]
    assert limited_route.call_count == 2
    assert report.stopped_early is True
    assert backfill.exit_code_for(report) == EXIT_SOURCE_BACKOFF

    log = env.logs()[0]
    assert log.status == "failed"
    assert log.error_message == (
        "stopped early: after 0 of 3 snapshots; 00:00 download failed: 2702 (http 429); "
        "abandoned after rate limit: 2704, 4703, 4712, 4713"
    )
    assert log.http_status == 429
    # Both tries asked the source, so both count (contract BF-8); one frame was stored.
    assert (log.records_fetched, log.records_inserted) == (12, 1)
    assert [camera for camera, _ in env.images()] == ["2701"]


@pytest.mark.db
def test_429_that_is_gone_at_the_second_try_goes_on_with_the_doubled_pause(
    env: Backfill, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-I-58 (contract BF-10): the day is finished, with the longer pause."""
    settings = make_collector_settings(http_max_retries=0)
    source = env.serve_archive()
    # Only the very first call is answered with 429.
    source.next_statuses.append(429)
    env.serve_frames()

    report = env.run(settings=settings)

    assert source.asked == [ASKED_DAY[0], ASKED_DAY[0], ASKED_DAY[1], ASKED_DAY[2]]
    assert env.clock.waits == [10.0, 10.0, 10.0]
    assert report.stopped_early is False
    assert report.days_done == (DAY,)
    assert backfill.exit_code_for(report) == EXIT_OK
    log = env.logs()[0]
    assert log.status == "success"
    assert log.error_message is None
    # Rule (contract BF-8): the last status that was not 2xx is kept.
    assert log.http_status == 429
    assert (log.records_fetched, log.records_inserted) == (18, 6)
    assert len(env.images()) == 6


# ---------------------------------------------------------------------
# main()
# ---------------------------------------------------------------------
class FakeLock:
    """A stand-in for ProcessLock with its three methods (contract TST-15 c)."""

    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.released: int = 0

    def is_alive(self) -> bool:
        return True

    def reacquire(self) -> str:
        return "held"

    def release(self) -> None:
        self.released += 1
        self.events.append("lock released")


def no_database() -> Session:
    """A session factory for a test in which the code must not touch the database."""
    raise AssertionError("this test must not open a database session")


@dataclass
class FakeMain:
    """The start-up helpers of the entry module, replaced by recorders (contract TST-15)."""

    settings: Settings
    session_factory: Callable[[], Session]
    events: list[str] = field(default_factory=list)
    prepare_calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    leftover_calls: list[tuple[Any, tuple[str, ...]]] = field(default_factory=list)
    run_calls: list[dict[str, Any]] = field(default_factory=list)
    run_effect: Any = None  # an exception to raise from run_backfill, or None
    lock: FakeLock = field(init=False)

    def __post_init__(self) -> None:
        self.lock = FakeLock(self.events)

    def prepare_process(self, name: str, **options: Any) -> ProcessContext:
        self.events.append("prepare_process")
        self.prepare_calls.append((name, options))
        return ProcessContext(
            settings=self.settings,
            # No main() uses the engine after prepare_process (contract TST-15 c).
            engine=object(),  # type: ignore[arg-type]
            session_factory=self.session_factory,
            lock=self.lock,  # type: ignore[arg-type]
            database_name="causeway_traffic_test",
        )

    def close_leftovers(self, session_factory: Any, job_names: Any) -> int:
        self.events.append("close_leftovers")
        self.leftover_calls.append((session_factory, tuple(job_names)))
        return 0

    def run_backfill(self, client: Any, session_factory: Any, settings: Any, **options: Any) -> Any:
        self.events.append("run_backfill")
        self.run_calls.append(options)
        if self.run_effect is not None:
            raise self.run_effect
        return BackfillReport(days_done=(), days_skipped=(), results=(), stopped_early=False)

    def install(self, monkeypatch: pytest.MonkeyPatch, *, real_work: bool = False) -> None:
        """Replace the helpers ON THE ENTRY MODULE, where main() looks them up."""
        monkeypatch.setattr(backfill, "prepare_process", self.prepare_process)
        if not real_work:
            monkeypatch.setattr(backfill, "close_leftovers", self.close_leftovers)
            monkeypatch.setattr(backfill, "run_backfill", self.run_backfill)


@pytest.mark.parametrize(
    ("arguments", "named_option"),
    [
        pytest.param(["--pause-seconds", "1.5"], "--pause-seconds", id="pause-below-2"),
        pytest.param(["--max-days", "0"], "--max-days", id="max-days-below-1"),
        pytest.param(["--step-seconds", "59"], "--step-seconds", id="step-below-60"),
        pytest.param(["--from", "2026-11-10", "--to", "2026-11-01"], "--from", id="from-after-to"),
        # The fake clock stands at 2026-11-15 01:43 Singapore time: that day is "today".
        pytest.param(["--to", "2026-11-15"], "--to", id="to-is-today"),
    ],
)
def test_main_refuses_argument_values_after_prepare_process_and_before_any_work(
    respx_mock: respx.MockRouter,
    collector_settings: Settings,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    named_option: str,
) -> None:
    """T-I-53 (contract BF-2, WS-8): exit code 2; no leftovers closed; the lock released."""
    fake = FakeMain(settings=collector_settings, session_factory=no_database)
    fake.install(monkeypatch)

    exit_code = backfill.main(arguments, sleep=fake_clock.sleep, now=fake_clock.now)

    assert exit_code == EXIT_REFUSED
    # Rule (contract WS-8): refused AFTER prepare_process and BEFORE close_leftovers.
    assert fake.events == ["prepare_process", "lock released"]
    assert fake.lock.released == 1
    assert respx_mock.calls.call_count == 0
    # One line on stderr that names the argument.
    assert named_option in capsys.readouterr().err


def test_main_prepares_the_process_and_hands_the_defaults_to_run_backfill(
    respx_mock: respx.MockRouter,
    collector_settings: Settings,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-I-59 (contract BF-2, BF-12, WS-8): the order of main() and the default values."""
    fake = FakeMain(settings=collector_settings, session_factory=no_database)
    fake.install(monkeypatch)

    exit_code = backfill.main([], sleep=fake_clock.sleep, now=fake_clock.now)

    assert exit_code == EXIT_OK
    assert fake.events == ["prepare_process", "close_leftovers", "run_backfill", "lock released"]
    # Rule (contract BF-12): prepare_process("backfill_images", needs_storage=True, sleep=sleep).
    name, options = fake.prepare_calls[0]
    assert name == "backfill_images"
    assert options["needs_storage"] is True
    assert options["sleep"] == fake_clock.sleep
    # Rule (contract LOG-13): the command closes only ITS OWN leftovers.
    assert fake.leftover_calls == [(no_database, ("backfill_images",))]
    # Rule (contract BF-2, BF-3): the defaults of a bare call.
    run_options = fake.run_calls[0]
    assert run_options["first_day"] == date(2024, 1, 1)  # BACKFILL_START_DATE
    # Yesterday in Singapore: the fake clock stands at 2026-11-15 01:43 Singapore time.
    assert run_options["last_day"] == date(2026, 11, 14)
    assert run_options["max_days"] == 1
    assert run_options["step_seconds"] == 300
    assert run_options["pause_seconds"] == 5.0  # BACKFILL_PAUSE_SECONDS
    assert (run_options["retry_partial"], run_options["redo"]) == (False, False)
    assert run_options["storage_root"] == collector_settings.image_storage_path
    assert run_options["sleep"] == fake_clock.sleep
    assert run_options["now"] == fake_clock.now
    assert respx_mock.calls.call_count == 0


def test_main_accepts_yesterday_in_singapore_as_the_last_day(
    respx_mock: respx.MockRouter,
    collector_settings: Settings,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-I-53 (contract BF-2): --to may be yesterday in Singapore, not later."""
    fake = FakeMain(settings=collector_settings, session_factory=no_database)
    fake.install(monkeypatch)

    exit_code = backfill.main(
        ["--from", "2026-11-14", "--to", "2026-11-14", "--max-days", "3", "--retry-partial"],
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_OK
    run_options = fake.run_calls[0]
    assert (run_options["first_day"], run_options["last_day"]) == (
        date(2026, 11, 14),
        date(2026, 11, 14),
    )
    assert run_options["max_days"] == 3
    assert (run_options["retry_partial"], run_options["redo"]) == (True, False)


def test_main_returns_1_and_releases_the_lock_on_keyboard_interrupt(
    respx_mock: respx.MockRouter,
    collector_settings: Settings,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-I-59 (contract WS-8): Ctrl+C gives exit code 1, not the Windows Ctrl+C status."""
    fake = FakeMain(
        settings=collector_settings, session_factory=no_database, run_effect=KeyboardInterrupt()
    )
    fake.install(monkeypatch)

    exit_code = backfill.main(["--to", "2026-11-14"], sleep=fake_clock.sleep, now=fake_clock.now)

    assert exit_code == EXIT_ERROR
    assert fake.events == ["prepare_process", "close_leftovers", "run_backfill", "lock released"]
    assert fake.lock.released == 1


def test_main_returns_1_and_logs_only_the_class_name_on_an_unexpected_error(
    respx_mock: respx.MockRouter,
    collector_settings: Settings,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-I-59 (contract WS-8, CV-4): ONE ERROR line with describe_exception; the lock released."""
    marker = uuid.uuid4().hex
    fake = FakeMain(
        settings=collector_settings,
        session_factory=no_database,
        run_effect=RuntimeError(f"a private text {marker}"),
    )
    fake.install(monkeypatch)
    caplog.set_level(logging.DEBUG, logger="app")

    exit_code = backfill.main(["--to", "2026-11-14"], sleep=fake_clock.sleep, now=fake_clock.now)

    assert exit_code == EXIT_ERROR
    assert fake.lock.released == 1
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "RuntimeError" in errors[0].getMessage()
    marker_in_log = marker in caplog.text
    assert marker_in_log is False


@pytest.mark.db
def test_dry_run_prints_the_three_groups_and_changes_nothing(
    env: Backfill,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-I-53 (contract BF-3): no network call, no log row, no leftovers closed."""
    env.closed_day(date(2026, 11, 14), "success")
    env.closed_day(date(2026, 11, 13), "partial")
    # A row that an earlier start left 'running': a dry run must not close it.
    leftover_id = make_collection_log(
        env.db,
        job_name="backfill_images",
        period_start=date(2026, 11, 10),
        period_end=date(2026, 11, 10),
    ).id
    env.db.commit()
    fake = FakeMain(settings=env.settings, session_factory=env.sessions)
    fake.install(monkeypatch)

    exit_code = backfill.main(
        ["--from", "2026-11-11", "--to", "2026-11-14", "--max-days", "5", "--dry-run"],
        sleep=env.clock.sleep,
        now=env.clock.now,
    )

    assert exit_code == EXIT_OK
    # Neither close_leftovers nor run_backfill was reached.
    assert fake.events == ["prepare_process", "lock released"]
    assert env.router.calls.call_count == 0
    assert env.clock.waits == []
    printed = capsys.readouterr().out
    lines_with = {
        day: [line for line in printed.splitlines() if day in line]
        for day in ("2026-11-14", "2026-11-13", "2026-11-12", "2026-11-11")
    }
    # Each day is printed in exactly one of the three groups.
    assert {day: len(lines) for day, lines in lines_with.items()} == {
        "2026-11-14": 1,
        "2026-11-13": 1,
        "2026-11-12": 1,
        "2026-11-11": 1,
    }
    assert "success" in lines_with["2026-11-14"][0]
    assert "partial" in lines_with["2026-11-13"][0]
    # The two days that would run share one line, newest first.
    assert lines_with["2026-11-12"] == lines_with["2026-11-11"]
    assert lines_with["2026-11-12"][0].index("2026-11-12") < lines_with["2026-11-12"][0].index(
        "2026-11-11"
    )
    assert lines_with["2026-11-12"] != lines_with["2026-11-14"]
    assert lines_with["2026-11-12"] != lines_with["2026-11-13"]
    # Nothing was written: three log rows as before, and the leftover is still 'running'.
    assert len(env.logs()) == 3
    leftover = env.db.get(ApiCollectionLog, leftover_id)
    assert leftover is not None
    assert leftover.status == "running"
    assert leftover.finished_at is None
    assert count_rows(env.db, TrafficImage) == 0


@pytest.mark.db
def test_main_closes_only_its_own_leftovers(env: Backfill, monkeypatch: pytest.MonkeyPatch) -> None:
    """T-I-59 (contract BF-12, LOG-13, LOG-14): only 'backfill_images' rows are closed."""
    own_id = make_collection_log(
        env.db, job_name="backfill_images", period_start=DAY, period_end=DAY
    ).id
    weather_id = make_collection_log(
        env.db,
        source="open_meteo_archive",
        job_name="backfill_weather",
        period_start=DAY,
        period_end=DAY,
    ).id
    scheduled_id = make_collection_log(env.db).id
    env.db.commit()
    fake = FakeMain(settings=env.settings, session_factory=env.sessions)
    # The real close_leftovers runs; only the work itself is replaced.
    monkeypatch.setattr(backfill, "prepare_process", fake.prepare_process)
    monkeypatch.setattr(backfill, "run_backfill", fake.run_backfill)

    exit_code = backfill.main(["--to", "2026-11-14"], sleep=env.clock.sleep, now=env.clock.now)

    assert exit_code == EXIT_OK
    assert fake.events == ["prepare_process", "run_backfill", "lock released"]
    env.db.expire_all()
    own = env.db.get(ApiCollectionLog, own_id)
    weather = env.db.get(ApiCollectionLog, weather_id)
    scheduled = env.db.get(ApiCollectionLog, scheduled_id)
    assert own is not None and weather is not None and scheduled is not None
    assert own.status == "failed"
    assert own.error_message == LEFTOVER_MESSAGE
    assert own.finished_at is not None
    # The rows of the other programs are not this command's to close.
    assert (weather.status, weather.finished_at) == ("running", None)
    assert (scheduled.status, scheduled.finished_at) == ("running", None)
    assert env.router.calls.call_count == 0


@pytest.mark.db
def test_main_end_to_end_backfills_one_day_into_the_image_folder(
    env: Backfill, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-I-55, T-I-59 (contract BF-12, BF-13): the whole command with mocked answers."""
    source = env.serve_archive()
    env.serve_frames()
    env.db.commit()
    fake = FakeMain(settings=env.settings, session_factory=env.sessions)
    fake.install(monkeypatch, real_work=True)

    exit_code = backfill.main(
        [
            "--from",
            "2024-01-15",
            "--to",
            "2024-01-15",
            "--step-seconds",
            str(STEP_SECONDS),
            "--pause-seconds",
            "2",
        ],
        sleep=env.clock.sleep,
        now=env.clock.now,
    )

    assert exit_code == EXIT_OK
    assert fake.lock.released == 1
    assert source.asked == ASKED_DAY
    assert env.clock.waits == [2.0, 2.0]
    logs = env.logs()
    assert [(log.period_start, log.period_end, log.status) for log in logs] == [
        (DAY, DAY, "success")
    ]
    assert len(env.images()) == 6
    # The files are in the folder of the settings (pytest's tmp_path), nowhere else.
    assert env.files() == sorted(past_key_of(camera) for camera in SIX_CAMERAS)


@pytest.mark.db
def test_main_returns_exit_code_4_when_a_day_ends_failed(
    env: Backfill, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-I-59 (contract BF-8, BF-13): no snapshot was usable, so the day is 'failed'."""
    # A changed variant of the real 2024 answer: none of the six cameras is in it.
    changed_payload = changed_archive_answer()
    cameras = cameras_of(changed_payload)
    cameras[:] = [camera for camera in cameras if camera.get("camera_id") not in SIX_CAMERAS]
    source = env.serve_archive(changed_payload)
    env.db.commit()
    fake = FakeMain(settings=env.settings, session_factory=env.sessions)
    fake.install(monkeypatch, real_work=True)

    exit_code = backfill.main(
        ["--from", "2024-01-15", "--to", "2024-01-15", "--step-seconds", str(STEP_SECONDS)],
        sleep=env.clock.sleep,
        now=env.clock.now,
    )

    assert exit_code == EXIT_RUN_FAILED
    assert fake.lock.released == 1
    # Every snapshot was ANSWERED (without our cameras): no back-off, each is asked once.
    assert source.asked == ASKED_DAY
    assert env.clock.waits == [5.0, 5.0]
    log = env.logs()[0]
    assert log.status == "failed"
    assert log.error_message == (
        "3 of 3 snapshots not complete; first: 00:00 missing: 2701, 2702, 2704, 4703, 4712, 4713"
    )
    assert log.http_status == 200
    assert (log.records_fetched, log.records_inserted) == (0, 0)
    assert count_rows(env.db, TrafficImage) == 0


@pytest.mark.db
def test_main_returns_exit_code_5_when_the_list_call_keeps_being_refused(
    env: Backfill, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-I-59 (contract BF-10, BF-13): a refused list call is no answer; one more try, then stop."""
    # The real answer of the source for a date_time it does not accept (a 400).
    list_route = env.router.get(DATAGOVSG_LIST_URL).mock(
        side_effect=lambda request: httpx.Response(
            400, content=load_fixture_bytes("datagovsg_invalid_date_time_400.json")
        )
    )
    env.db.commit()
    fake = FakeMain(settings=env.settings, session_factory=env.sessions)
    fake.install(monkeypatch, real_work=True)

    exit_code = backfill.main(
        ["--from", "2024-01-15", "--to", "2024-01-15", "--step-seconds", str(STEP_SECONDS)],
        sleep=env.clock.sleep,
        now=env.clock.now,
    )

    assert exit_code == EXIT_SOURCE_BACKOFF
    assert fake.lock.released == 1
    # The first snapshot, once more after the doubled pause, and then no further snapshot.
    assert list_route.call_count == 2
    assert env.clock.waits == [10.0]
    log = env.logs()[0]
    assert log.status == "failed"
    assert log.error_message == (
        "stopped early: after 0 of 3 snapshots; 00:00 list call failed: http 400"
    )
    assert log.http_status == 400
    assert (log.records_fetched, log.records_inserted) == (0, 0)
    assert count_rows(env.db, TrafficImage) == 0


# ---------------------------------------------------------------------
# Added by the stabilise step (fault injection): a rule that no test above
# could fail on when the code was broken on purpose.
# ---------------------------------------------------------------------
@pytest.mark.db
def test_persistent_503_on_the_image_host_backs_off_the_whole_snapshot(
    env: Backfill, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-I-58 (contract BF-7, BF-10, PIPE-16): a server error of the image host stops the
    snapshot in the back-fill, exactly like a 429.

    The scheduled collector goes on after a 5xx of one image. The back-fill
    passes stop_after_server_error=True, so the remaining downloads of the
    snapshot are not started.
    """
    # No retries inside one call, so that the pauses are the only waits (contract TST-5).
    settings = make_collector_settings(http_max_retries=0)
    payload = changed_archive_answer()
    source = env.serve_archive(payload)
    failing_route = env.router.get(camera_object(payload, "2702")["image"]).mock(
        side_effect=lambda request: httpx.Response(503)
    )
    env.serve_frames()

    report = env.run(settings=settings)

    # No pause before the very first snapshot; the doubled pause before its second try.
    assert env.clock.waits == [10.0]
    assert source.asked == [ASKED_DAY[0], ASKED_DAY[0]]
    # Rule (contract BF-10): inside the moment the remaining downloads were not
    # started, in both tries. Only camera 2701 (before the failing one) was fetched.
    assert env.requested == [camera_object(payload, "2701")["image"]]
    assert failing_route.call_count == 2
    assert report.stopped_early is True
    assert report.days_done == (DAY,)
    assert backfill.exit_code_for(report) == EXIT_SOURCE_BACKOFF

    log = env.logs()[0]
    assert log.status == "failed"
    assert log.error_message == (
        "stopped early: after 0 of 3 snapshots; 00:00 download failed: 2702 (http 503); "
        "abandoned after server error: 2704, 4703, 4712, 4713"
    )
    assert log.http_status == 503
    # Both tries asked the source, so both count (contract BF-8); one frame was stored.
    assert (log.records_fetched, log.records_inserted) == (12, 1)
    assert [camera for camera, _ in env.images()] == ["2701"]


# ---------------------------------------------------------------------
# Added after the review of Phase 4 (contract BF-2, BF-10): a snapshot that got
# NO usable answer is tried once more and then stops the day, so that a day
# with holes from an outage is 'failed' (run again) and never 'partial'
# (skipped); and --pause-seconds has a lower bound only.
# ---------------------------------------------------------------------
def _outcome(status: str, message: str | None, http_status: int | None = 200) -> RunOutcome:
    """The outcome of one snapshot, as lta_service.collect_images words it."""
    return RunOutcome(
        status=status,  # type: ignore[arg-type]
        http_status=http_status,
        error_message=message,
    )


@pytest.mark.parametrize(
    ("outcome", "not_answered"),
    [
        # Answered: asking again would give the same, so the day goes on.
        pytest.param(_outcome("success", None), False, id="success"),
        pytest.param(_outcome("partial", "missing: 4713"), False, id="missing-camera"),
        pytest.param(
            _outcome("failed", "missing: 2701, 2702; rejected: 2704 (no_trusted_capture_time)"),
            False,
            id="every-camera-missing-or-rejected",
        ),
        pytest.param(_outcome("partial", "invalid: 2702 (not a jpeg)"), False, id="bad-image"),
        pytest.param(_outcome("partial", "md5 mismatch: 2702"), False, id="md5-mismatch"),
        pytest.param(
            _outcome("partial", "download failed: 2702 (http 404)", 404), False, id="image-404"
        ),
        # Not answered: the frames may exist and were not fetched.
        pytest.param(
            _outcome("failed", "list call failed: transport error: ConnectError", None),
            True,
            id="list-no-answer",
        ),
        pytest.param(_outcome("failed", "list call failed: http 403", 403), True, id="list-403"),
        pytest.param(
            _outcome("failed", "list call failed: invalid JSON"), True, id="list-invalid-json"
        ),
        pytest.param(
            _outcome("failed", "cameras could not be read: OperationalError", None),
            True,
            id="database-away-before-the-call",
        ),
        pytest.param(_outcome("failed", "no active camera", None), True, id="no-active-camera"),
        pytest.param(
            _outcome("failed", "unexpected error: KeyError", None), True, id="unexpected-error"
        ),
        pytest.param(
            _outcome(
                "partial", "missing: 4713; download failed: 2702 (transport error: ReadTimeout)"
            ),
            True,
            id="one-download-without-answer",
        ),
        pytest.param(
            _outcome("partial", "download failed: 2702 (deadline reached)"),
            True,
            id="one-download-out-of-time",
        ),
        pytest.param(
            _outcome("failed", "database error: 2701 (OperationalError), 2702 (OperationalError)"),
            True,
            id="database-away-while-storing",
        ),
        pytest.param(
            _outcome("partial", "not saved: 2701 (PermissionError)"), True, id="file-not-saved"
        ),
        pytest.param(_outcome("partial", "error: 2701 (ValueError)"), True, id="frame-surprise"),
    ],
)
def test_which_snapshots_count_as_not_answered(outcome: RunOutcome, not_answered: bool) -> None:
    """Contract BF-10: only a snapshot that was really answered may leave a day 'partial'."""
    assert backfill._not_answered(outcome) is not_answered


def test_the_longer_pause_is_doubled_capped_and_never_shorter() -> None:
    """Contract BF-10: doubled, at most 300 s, and a long pause of the owner is kept."""
    assert backfill._longer_pause(5.0) == 10.0
    assert backfill._longer_pause(200.0) == 300.0
    assert backfill._longer_pause(300.0) == 300.0
    # Without "never shorter" a pause of 400 s would DROP to the cap of 300 s.
    assert backfill._longer_pause(400.0) == 400.0


def test_a_pause_above_300_seconds_is_accepted_by_the_command(
    collector_settings: Settings, fake_clock: FakeClock
) -> None:
    """Contract BF-2: --pause-seconds has a lower bound only; a longer pause is more polite."""
    arguments = backfill.build_parser().parse_args(
        ["--from", "2026-11-01", "--to", "2026-11-10", "--pause-seconds", "600"]
    )

    options = backfill._check_arguments(arguments, collector_settings, fake_clock.now())

    assert options.pause_seconds == 600.0


def _connection_lost(request: httpx.Request) -> httpx.Response:
    """A request that gets no answer at all: the network is away."""
    raise httpx.ConnectError("no route to the host", request=request)


@pytest.mark.db
def test_list_calls_without_any_answer_stop_the_day_and_it_is_run_again(
    env: Backfill, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-I-58 (contract BF-5, BF-8, BF-10): an outage never leaves a 'partial' day behind."""
    settings = make_collector_settings(http_max_retries=0)
    source = ArchiveSource(changed_archive_answer())

    def answer(request: httpx.Request) -> httpx.Response:
        # The network goes away after the first snapshot of the day.
        if request.url.params.get("date_time") == ASKED_DAY[0]:
            return source(request)
        source.asked.append(request.url.params.get("date_time", ""))
        return _connection_lost(request)

    env.router.get(DATAGOVSG_LIST_URL).mock(side_effect=answer)
    env.serve_frames()

    report = env.run(settings=settings, first_day=DAY_BEFORE, last_day=DAY, max_days=2)

    # The pause before the second snapshot, the doubled pause before its second
    # try, and then nothing: no further snapshot and no further day.
    assert env.clock.waits == [5.0, 10.0]
    assert source.asked == [ASKED_DAY[0], ASKED_DAY[1], ASKED_DAY[1]]
    assert report.stopped_early is True
    assert report.days_done == (DAY,)
    assert backfill.exit_code_for(report) == EXIT_SOURCE_BACKOFF

    logs = env.logs()
    assert len(logs) == 1
    assert logs[0].status == "failed"
    assert logs[0].error_message == (
        "stopped early: after 1 of 3 snapshots; 08:00 list call failed: "
        "transport error: ConnectError"
    )
    assert (logs[0].records_fetched, logs[0].records_inserted) == (6, 6)
    # The frames of the first snapshot are stored and stay.
    assert len(env.images()) == 6
    # Rule (contract BF-5): a 'failed' day is picked again by the next bare start.
    plan = backfill.days_to_process(
        env.sessions, first_day=DAY, last_day=DAY, max_days=1, retry_partial=False, redo=False
    )
    assert plan.days_to_run == (DAY,)
    assert plan.skipped_partial == ()


@pytest.mark.db
def test_a_list_call_without_an_answer_that_works_at_the_second_try_finishes_the_day(
    env: Backfill, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-I-58 (contract BF-10): one lost call costs one more try and a longer pause."""
    settings = make_collector_settings(http_max_retries=0)
    source = ArchiveSource(changed_archive_answer())
    lost: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        # Only the very first call of the second snapshot gets no answer.
        if request.url.params.get("date_time") == ASKED_DAY[1] and not lost:
            lost.append(ASKED_DAY[1])
            source.asked.append(ASKED_DAY[1])
            return _connection_lost(request)
        return source(request)

    env.router.get(DATAGOVSG_LIST_URL).mock(side_effect=answer)
    env.serve_frames()

    report = env.run(settings=settings)

    assert source.asked == [ASKED_DAY[0], ASKED_DAY[1], ASKED_DAY[1], ASKED_DAY[2]]
    assert env.clock.waits == [5.0, 10.0, 10.0]
    assert report.stopped_early is False
    assert backfill.exit_code_for(report) == EXIT_OK
    log = env.logs()[0]
    assert log.status == "success"
    assert log.error_message is None
    assert len(env.images()) == 6


@pytest.mark.db
def test_an_image_host_that_does_not_answer_stops_the_day(
    env: Backfill, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-I-58 (contract BF-10): downloads without an HTTP answer count like a failed list call."""
    settings = make_collector_settings(http_max_retries=0)
    source = env.serve_archive()
    image_route = env.router.route(method="GET", host=IMAGE_HOST).mock(side_effect=_connection_lost)

    report = env.run(settings=settings)

    # The first snapshot, then the same snapshot once more after the doubled pause.
    assert source.asked == [ASKED_DAY[0], ASKED_DAY[0]]
    assert env.clock.waits == [10.0]
    assert image_route.call_count == 12  # six downloads in each of the two tries
    assert report.stopped_early is True
    assert backfill.exit_code_for(report) == EXIT_SOURCE_BACKOFF
    log = env.logs()[0]
    assert log.status == "failed"
    assert log.error_message is not None
    assert log.error_message.startswith(
        "stopped early: after 0 of 3 snapshots; 00:00 download failed: "
        "2701 (transport error: ConnectError)"
    )
    assert env.images() == []


@pytest.mark.db
def test_a_snapshot_that_was_answered_without_one_camera_does_not_stop_the_day(
    env: Backfill, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-I-58 (contract BF-5, BF-10): a missing camera is an ANSWER; the day ends 'partial'."""
    settings = make_collector_settings(http_max_retries=0)
    payload = changed_archive_answer()
    # A changed variant: camera 4713 is taken out of the real answer.
    cameras = cameras_of(payload)
    cameras[:] = [camera for camera in cameras if camera.get("camera_id") != "4713"]
    source = env.serve_archive(payload)
    env.serve_frames()

    report = env.run(settings=settings)

    # Every snapshot was asked once, with the unchanged pause.
    assert source.asked == ASKED_DAY
    assert env.clock.waits == [5.0, 5.0]
    assert report.stopped_early is False
    assert backfill.exit_code_for(report) == EXIT_OK
    log = env.logs()[0]
    assert log.status == "partial"
    assert log.error_message == "3 of 3 snapshots not complete; first: 00:00 missing: 4713"


@pytest.mark.db
def test_a_pause_above_the_cap_is_never_shortened_by_the_doubling(
    env: Backfill, make_collector_settings: Callable[..., Settings]
) -> None:
    """Contract BF-2, BF-10: after a 429 a pause of 400 s stays 400 s (the cap is 300 s)."""
    settings = make_collector_settings(http_max_retries=0)
    source = env.serve_archive()
    source.next_statuses.append(429)  # only the very first call
    env.serve_frames()

    report = env.run(settings=settings, pause_seconds=400.0)

    assert report.stopped_early is False
    assert env.clock.waits == [400.0, 400.0, 400.0]
