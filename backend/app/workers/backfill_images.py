"""The image back-fill command: fetch archived camera frames of past days.

    python -m app.workers.backfill_images [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--max-days N]
                                          [--step-seconds N] [--pause-seconds X]
                                          [--retry-partial] [--redo] [--dry-run]

"Back-fill" means: collecting data for a time that has already passed. The
data.gov.sg mirror returns the camera snapshot of any past moment, so the
frames of days on which the worker was not running can still be fetched
(docs/external_api_plan.md, section 2.5; Phase 4 contract, section 7.7).

This command is started BY HAND only. The scheduler never imports it, nothing
runs when the module is imported, and starting a large back-fill is the
owner's decision. A bare call is small on purpose: it fetches at most ONE day.

How it works:

- Days are Singapore-local days, newest first. Inside a day the command asks
  for one snapshot every --step-seconds (300 by default: 288 snapshots a day),
  oldest first, and pauses between two snapshots.
- Each snapshot goes through the same pipeline as live collection
  (lta_service.collect_images). Frames that are already stored are skipped,
  so running a day twice is safe. Only the wanted cameras are downloaded.
- One log row per day (job_name 'backfill_images', period_start = period_end
  = the day).
- A restart skips days that already have a 'success' or a 'partial' row. A day
  that was not finished is closed 'failed' and is run again.
- When the source answers 429 ("too many requests") or 5xx, the command
  doubles its pause and tries that snapshot once more. If the source still
  answers that way, the command stops: it does not try harder.
- The same happens when a snapshot got NO usable answer: the list call
  failed, a download ended without an HTTP answer (the network or the image
  host was away), or the database or the disk did not take the frames. Such
  a snapshot was not really asked and answered, so its day must not be closed
  as a finished ('partial') day: the day is closed 'failed' and runs again at
  the next start.

What a back-filled frame is: real data from a logged run. Nothing is
interpolated; a moment the archive cannot answer stays missing. A 'success'
day means "every snapshot that was ASKED for was complete", not "every
archived frame was fetched": with a step of 300 seconds two captures can fall
inside one step, and the first of them is then never asked for.
"""

import argparse
import math
import re
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Final

import httpx

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.repositories import collection_logs as collection_logs_repo
from app.services import collection_runs, lta_service
from app.services.collection_runs import RunOutcome, RunResult, RunStatus
from app.services.http_client import SessionFactory, Sleep, UtcNow, build_client, utc_now
from app.services.lta_service import SINGAPORE
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_RUN_FAILED,
    EXIT_SOURCE_BACKOFF,
    MIN_BACKFILL_PAUSE_SECONDS,
    StartupRefused,
    close_leftovers,
    prepare_process,
    report_refusal,
)

# The dotted name is written out: under "python -m" __name__ is "__main__",
# and a logger of that name would not be a child of the configured logger "app".
logger = get_logger("app.workers.backfill_images")

BACKFILL_SOURCE: Final[str] = "datagovsg"
BACKFILL_JOB_NAME: Final[str] = "backfill_images"
DEFAULT_MAX_DAYS: Final[int] = 1
# The feature time step; one metadata call per step.
DEFAULT_STEP_SECONDS: Final[int] = 300
MIN_STEP_SECONDS: Final[int] = 60
# The cap of the DOUBLED pause (BF-10). A pause typed by the owner may be
# longer; it is then simply not doubled any further.
MAX_PAUSE_SECONDS: Final[float] = 300.0

# The message of a snapshot is a list of parts joined by "; ". A part that
# starts with one of these fixed words says "this snapshot got no usable
# answer" (BF-10). They are the words lta_service writes (contract PIPE-1,
# PIPE-13, PIPE-17); tests with a real connection error keep the two sides
# together.
_NOT_ANSWERED_PARTS: Final[tuple[str, ...]] = (
    "list call failed",  # no usable list: no answer, 4xx, invalid JSON or shape
    "cameras could not be read",  # the database did not answer
    "no active camera",
    "unexpected error",  # a surprise outside the frames
    "database error:",  # a frame could not be stored
    "not saved:",  # a file could not be written
    "error:",  # a surprise inside one frame
)
# A "download failed:" part counts only when a download ended WITHOUT an HTTP
# answer (the words of http_client, contract HTTP-9). A download that got an
# answer, for example "http 404", was answered.
_DOWNLOAD_FAILED_PART: Final[str] = "download failed:"
_NO_HTTP_ANSWER_TEXTS: Final[tuple[str, ...]] = ("transport error", "deadline reached")

_SECONDS_PER_DAY: Final[int] = 86_400
_DAY_PATTERN: Final[re.Pattern[str]] = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True, slots=True)
class BackfillPlan:
    """Which days a start of the command runs and which it skips."""

    days_to_run: tuple[date, ...]  # newest first, at most max_days
    skipped_success: tuple[date, ...]  # days that already have a 'success' row
    # Days whose best row is 'partial' (empty with retry_partial or redo).
    skipped_partial: tuple[date, ...]


@dataclass(frozen=True, slots=True)
class BackfillReport:
    """What one start of the command did."""

    days_done: tuple[date, ...]  # days for which a log row was written, in the order run
    days_skipped: tuple[date, ...]  # skipped_success + skipped_partial of the plan
    results: tuple[RunResult, ...]
    # True when the command gave up: the source kept answering 429 or 5xx, or
    # a snapshot got no usable answer twice in a row (BF-10).
    stopped_early: bool


@dataclass(frozen=True, slots=True)
class _Options:
    """The argument values after they were checked against the settings and the clock."""

    first_day: date
    last_day: date
    max_days: int
    step_seconds: int
    pause_seconds: float


@dataclass(slots=True)
class _Pacing:
    """The pause between two snapshots. It lives for one start of the command."""

    pause: float  # seconds; doubled when the source pushes back
    started: bool = False  # True once the first snapshot was asked for
    stopped_early: bool = False  # True once the command gave up (BF-10)


def _parse_day(text: str) -> date:
    """Read YYYY-MM-DD from the command line; argparse reports anything else."""
    if _DAY_PATTERN.fullmatch(text) is None:
        raise argparse.ArgumentTypeError("expected a day written as YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a real calendar day, YYYY-MM-DD") from None


def build_parser() -> argparse.ArgumentParser:
    """The command line of the image back-fill. Only the syntax is checked here."""
    parser = argparse.ArgumentParser(
        prog="python -m app.workers.backfill_images",
        description=(
            "Fetch archived camera frames of past Singapore-local days from the data.gov.sg "
            "mirror. Started by hand only. Without --max-days at most ONE day is fetched."
        ),
    )
    parser.add_argument(
        "--from",
        dest="first_day",
        type=_parse_day,
        default=None,
        metavar="YYYY-MM-DD",
        help="first day, inclusive (default: BACKFILL_START_DATE)",
    )
    parser.add_argument(
        "--to",
        dest="last_day",
        type=_parse_day,
        default=None,
        metavar="YYYY-MM-DD",
        help="last day, inclusive (default: yesterday in Singapore)",
    )
    parser.add_argument(
        "--max-days",
        type=int,
        default=DEFAULT_MAX_DAYS,
        metavar="N",
        help=f"run at most N days in this start, newest first (default: {DEFAULT_MAX_DAYS})",
    )
    parser.add_argument(
        "--step-seconds",
        type=int,
        default=DEFAULT_STEP_SECONDS,
        metavar="N",
        help=(
            f"ask for one snapshot every N seconds of the day (default: {DEFAULT_STEP_SECONDS}, "
            f"at least {MIN_STEP_SECONDS})"
        ),
    )
    parser.add_argument(
        "--pause-seconds",
        type=float,
        default=None,
        metavar="X",
        help=(
            "pause between two snapshots (default: BACKFILL_PAUSE_SECONDS, "
            f"at least {MIN_BACKFILL_PAUSE_SECONDS})"
        ),
    )
    parser.add_argument(
        "--retry-partial",
        action="store_true",
        help="run days again whose row is 'partial' (they are skipped by default)",
    )
    parser.add_argument(
        "--redo",
        action="store_true",
        help="run every day of the range again, also days that have a 'success' row",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print which days would run and which are skipped; fetch and write nothing",
    )
    return parser


def snapshot_moments(day: date, step_seconds: int) -> list[datetime]:
    """Aware datetimes (zone Asia/Singapore) from 00:00:00 of that local day, every
    step_seconds, below 24:00:00, oldest first. 288 moments for 300 s."""
    if step_seconds < 1:
        raise ValueError("step_seconds must be at least 1")
    start = datetime(day.year, day.month, day.day, tzinfo=SINGAPORE)
    return [
        start + timedelta(seconds=offset) for offset in range(0, _SECONDS_PER_DAY, step_seconds)
    ]


def days_to_process(
    session_factory: SessionFactory,
    *,
    first_day: date,
    last_day: date,
    max_days: int,
    retry_partial: bool,
    redo: bool,
) -> BackfillPlan:
    """Which days run and which are skipped (BF-5). Reads in one session of its own."""
    with session_factory() as session:
        success_periods = collection_logs_repo.closed_backfill_periods(
            session, source=BACKFILL_SOURCE, job_name=BACKFILL_JOB_NAME, statuses=("success",)
        )
        partial_periods = collection_logs_repo.closed_backfill_periods(
            session, source=BACKFILL_SOURCE, job_name=BACKFILL_JOB_NAME, statuses=("partial",)
        )
    # An image back-fill row covers exactly one day: both dates hold that day.
    success_days = {start for start, end in success_periods if start == end}
    partial_days = {start for start, end in partial_periods if start == end}

    to_run: list[date] = []
    skipped_success: list[date] = []
    skipped_partial: list[date] = []
    day = last_day
    while day >= first_day:  # newest first
        if day in success_days and not redo:
            skipped_success.append(day)
        elif day in partial_days and not (retry_partial or redo):
            # A partial day is a FINISHED day: every snapshot was asked for.
            # It is run again only on purpose.
            skipped_partial.append(day)
        else:
            # No closed row, only 'failed' rows (the day was not finished),
            # or forced by a flag.
            to_run.append(day)
        if day == date.min:
            break
        day -= timedelta(days=1)

    return BackfillPlan(
        days_to_run=tuple(to_run[: max(0, max_days)]),
        skipped_success=tuple(skipped_success),
        skipped_partial=tuple(skipped_partial),
    )


def _pushed_back(outcome: RunOutcome) -> bool:
    """True when a snapshot ended with 429 or 5xx: the source asks for fewer requests."""
    status = outcome.http_status
    return status is not None and (status == 429 or 500 <= status <= 599)


def _not_answered(outcome: RunOutcome) -> bool:
    """True when a snapshot got no usable answer (BF-10).

    A snapshot with a missing camera, a rejected frame or a bad image WAS
    answered: asking again would give the same. A snapshot whose list call
    failed, or whose frames could not be downloaded or stored because the
    network, the database or the disk was away, was not: its frames may exist
    in the archive and were not fetched.
    """
    if outcome.status == "success":
        return False
    for part in (outcome.error_message or "").split("; "):
        if part.startswith(_NOT_ANSWERED_PARTS):
            return True
        if part.startswith(_DOWNLOAD_FAILED_PART) and any(
            text in part for text in _NO_HTTP_ANSWER_TEXTS
        ):
            return True
    return False


def _needs_second_try(outcome: RunOutcome) -> bool:
    """True when the snapshot is tried once more and, if nothing changed, the day stops."""
    return _pushed_back(outcome) or _not_answered(outcome)


def _longer_pause(pause: float) -> float:
    """The pause after the source pushed back: doubled, at most MAX_PAUSE_SECONDS,
    and never shorter than it was."""
    return max(pause, min(MAX_PAUSE_SECONDS, pause * 2))


def _clock_text(moment: datetime) -> str:
    """HH:MM of a moment in Singapore time, for a message."""
    return moment.astimezone(SINGAPORE).strftime("%H:%M")


def _day_outcome(
    *,
    total_moments: int,
    tries: list[RunOutcome],
    finished: list[tuple[datetime, RunOutcome]],
    stopped_at: tuple[datetime, RunOutcome] | None,
) -> RunOutcome:
    """Turn the snapshots of one day into the closing values of its log row (BF-8)."""
    # A snapshot that was tried twice counts with both tries: both asked the source.
    records_fetched = sum(outcome.records_fetched for outcome in tries)
    records_inserted = sum(outcome.records_inserted for outcome in tries)
    attempt_count = 1 + sum(max(0, outcome.attempt_count - 1) for outcome in tries)
    statuses = [outcome.http_status for outcome in tries if outcome.http_status is not None]
    bad_statuses = [status for status in statuses if not 200 <= status <= 299]
    if bad_statuses:
        http_status: int | None = bad_statuses[-1]
    else:
        http_status = statuses[-1] if statuses else None

    status: RunStatus
    message: str | None
    if stopped_at is not None:
        # A day that was not finished is always 'failed', with its true
        # counts, so that the next start runs it again.
        moment, outcome = stopped_at
        status = "failed"
        message = (
            f"stopped early: after {len(finished)} of {total_moments} snapshots; "
            f"{_clock_text(moment)} {outcome.error_message or 'no message'}"
        )
    else:
        incomplete = [
            (moment, outcome) for moment, outcome in finished if outcome.status != "success"
        ]
        if not incomplete:
            status = "success"
            message = None
        else:
            usable = any(outcome.status in ("success", "partial") for _, outcome in finished)
            status = "partial" if usable else "failed"
            moment, outcome = incomplete[0]
            message = (
                f"{len(incomplete)} of {total_moments} snapshots not complete; first: "
                f"{_clock_text(moment)} {outcome.error_message or 'no message'}"
            )

    return RunOutcome(
        status=status,
        records_fetched=records_fetched,
        records_inserted=records_inserted,
        attempt_count=attempt_count,
        http_status=http_status,
        error_message=message,
    )


def _run_day(
    client: httpx.Client,
    session_factory: SessionFactory,
    settings: Settings,
    *,
    day: date,
    log_id: int,
    step_seconds: int,
    storage_root: Path,
    pacing: _Pacing,
    sleep: Sleep,
    now: UtcNow,
) -> RunOutcome:
    """The work of one day's log row: every snapshot of the day, oldest first (BF-7)."""
    moments = snapshot_moments(day, step_seconds)
    tries: list[RunOutcome] = []  # every call, in the order made
    finished: list[tuple[datetime, RunOutcome]] = []  # the final outcome of each snapshot
    stopped_at: tuple[datetime, RunOutcome] | None = None

    def ask(moment: datetime) -> RunOutcome:
        """One snapshot: pause first (except before the very first call), then collect."""
        if pacing.started:
            sleep(pacing.pause)
        pacing.started = True
        outcome = lta_service.collect_images(
            client,
            session_factory,
            settings,
            source=BACKFILL_SOURCE,
            log_id=log_id,
            storage_root=storage_root,
            at=moment,
            refetch_expired=True,
            stop_after_server_error=True,
            deadline=None,
            sleep=sleep,
            now=now,
        )
        tries.append(outcome)
        return outcome

    for moment in moments:
        outcome = ask(moment)
        if _needs_second_try(outcome):
            # BF-10. The list call or an image download ended with 429 or
            # 5xx, or the snapshot got no usable answer at all. Double the
            # pause, wait, and ask for the SAME snapshot once more (frames it
            # already stored are skipped).
            pacing.pause = _longer_pause(pacing.pause)
            if _pushed_back(outcome):
                logger.warning(
                    "the source answered %s; the pause is now %.1f s and the snapshot is "
                    "tried again",
                    outcome.http_status,
                    pacing.pause,
                )
            else:
                logger.warning(
                    "snapshot %s got no usable answer; the pause is now %.1f s and the "
                    "snapshot is tried again",
                    _clock_text(moment),
                    pacing.pause,
                )
            outcome = ask(moment)
            if _needs_second_try(outcome):
                # Still the same: stop. No further snapshot, no further day.
                # The day is closed 'failed', so the next start runs it again.
                stopped_at = (moment, outcome)
                pacing.stopped_early = True
                break
        finished.append((moment, outcome))

    return _day_outcome(
        total_moments=len(moments), tries=tries, finished=finished, stopped_at=stopped_at
    )


def run_backfill(
    client: httpx.Client,
    session_factory: SessionFactory,
    settings: Settings,
    *,
    first_day: date,
    last_day: date,
    max_days: int,
    step_seconds: int,
    pause_seconds: float,
    retry_partial: bool,
    redo: bool,
    storage_root: Path,
    sleep: Sleep = time.sleep,
    now: UtcNow = utc_now,
) -> BackfillReport:
    """Run the days of the plan, newest first, one log row per day (BF-4 to BF-10)."""
    # The politeness limits hold for every caller, not only for main().
    if not math.isfinite(pause_seconds) or pause_seconds < MIN_BACKFILL_PAUSE_SECONDS:
        raise ValueError("pause_seconds is below the smallest allowed pause")
    if step_seconds < MIN_STEP_SECONDS:
        raise ValueError("step_seconds is below the smallest allowed step")

    plan = days_to_process(
        session_factory,
        first_day=first_day,
        last_day=last_day,
        max_days=max_days,
        retry_partial=retry_partial,
        redo=redo,
    )
    logger.info(
        "image back-fill: %d day(s) to run, %d skipped (success), %d skipped (partial)",
        len(plan.days_to_run),
        len(plan.skipped_success),
        len(plan.skipped_partial),
    )

    pacing = _Pacing(pause=float(pause_seconds))
    secrets = collection_runs.secret_values(settings)
    days_done: list[date] = []
    results: list[RunResult] = []

    for day in plan.days_to_run:
        logger.info("image back-fill: starting day %s", day.isoformat())

        def work(log_id: int, day: date = day) -> RunOutcome:
            return _run_day(
                client,
                session_factory,
                settings,
                day=day,
                log_id=log_id,
                step_seconds=step_seconds,
                storage_root=storage_root,
                pacing=pacing,
                sleep=sleep,
                now=now,
            )

        result = collection_runs.run_logged(
            session_factory,
            source=BACKFILL_SOURCE,
            job_name=BACKFILL_JOB_NAME,
            work=work,
            period_start=day,
            period_end=day,
            secrets=secrets,
        )
        results.append(result)
        if result.log_id is None:
            # The log row could not be opened: the database does not answer.
            # No day can be stored now, so no further day is started.
            break
        days_done.append(day)
        if pacing.stopped_early:
            break

    logger.info(
        "image back-fill finished: %d day(s) run, stopped_early=%s",
        len(days_done),
        pacing.stopped_early,
    )
    return BackfillReport(
        days_done=tuple(days_done),
        days_skipped=plan.skipped_success + plan.skipped_partial,
        results=tuple(results),
        stopped_early=pacing.stopped_early,
    )


def exit_code_for(report: BackfillReport) -> int:
    """The exit code of BF-13 for a finished report."""
    if report.stopped_early:
        return EXIT_SOURCE_BACKOFF
    if any(result.outcome.status == "failed" or not result.row_closed for result in report.results):
        return EXIT_RUN_FAILED
    return EXIT_OK


def _check_arguments(args: argparse.Namespace, settings: Settings, now_value: datetime) -> _Options:
    """Check the argument VALUES (BF-2). A refused value raises StartupRefused (exit code 2)."""
    yesterday = now_value.astimezone(SINGAPORE).date() - timedelta(days=1)
    first_day: date = args.first_day if args.first_day is not None else settings.backfill_start_date
    last_day: date = args.last_day if args.last_day is not None else yesterday
    pause_seconds: float = (
        args.pause_seconds if args.pause_seconds is not None else settings.backfill_pause_seconds
    )

    if first_day > last_day:
        raise StartupRefused("--from must not be after --to")
    if last_day > yesterday:
        raise StartupRefused(
            "--to must not be later than yesterday in Singapore (today belongs to live collection)"
        )
    if args.max_days < 1:
        raise StartupRefused("--max-days must be at least 1")
    if args.step_seconds < MIN_STEP_SECONDS:
        raise StartupRefused(f"--step-seconds must be at least {MIN_STEP_SECONDS}")
    # Only a lower bound (BF-2): a longer pause is more polite, never less.
    if not math.isfinite(pause_seconds) or pause_seconds < MIN_BACKFILL_PAUSE_SECONDS:
        raise StartupRefused(f"--pause-seconds must be at least {MIN_BACKFILL_PAUSE_SECONDS}")
    return _Options(
        first_day=first_day,
        last_day=last_day,
        max_days=args.max_days,
        step_seconds=args.step_seconds,
        pause_seconds=float(pause_seconds),
    )


def _days_text(days: Sequence[date]) -> str:
    """Days as text for the plan: "2026-11-14, 2026-11-13", or "-" when there is none."""
    return ", ".join(day.isoformat() for day in days) if days else "-"


def _print_plan(plan: BackfillPlan) -> None:
    """Print the three groups of a dry run (BF-3)."""
    print("Image back-fill plan (dry run: nothing was fetched and nothing was written)")
    print(f"days to run ({len(plan.days_to_run)}): {_days_text(plan.days_to_run)}")
    print(
        f"skipped, already 'success' ({len(plan.skipped_success)}): "
        f"{_days_text(plan.skipped_success)}"
    )
    print(
        f"skipped, already 'partial' ({len(plan.skipped_partial)}): "
        f"{_days_text(plan.skipped_partial)}"
    )


def main(
    argv: Sequence[str] | None = None, *, sleep: Sleep = time.sleep, now: UtcNow = utc_now
) -> int:
    """Run the command and return its exit code (the skeleton of contract WS-8)."""
    # 1. Syntax only. argparse prints the problem and exits with 2.
    args = build_parser().parse_args(argv)

    # 2. Settings, logging, storage folder, database guard, process lock.
    try:
        context = prepare_process(BACKFILL_JOB_NAME, needs_storage=True, sleep=sleep)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:  # Ctrl+C while waiting for the database
        return EXIT_ERROR

    try:
        # 3. The argument VALUES. Checked here because the defaults come from
        # the settings. Nothing was written yet.
        options = _check_arguments(args, context.settings, now())

        # 4. --dry-run: print the plan. No network call, no log row, no leftovers closed.
        if args.dry_run:
            _print_plan(
                days_to_process(
                    context.session_factory,
                    first_day=options.first_day,
                    last_day=options.last_day,
                    max_days=options.max_days,
                    retry_partial=args.retry_partial,
                    redo=args.redo,
                )
            )
            return EXIT_OK

        # 5. Rows that an earlier start of THIS command left 'running'.
        close_leftovers(context.session_factory, (BACKFILL_JOB_NAME,))

        # 6. The work.
        with build_client(context.settings) as client:
            report = run_backfill(
                client,
                context.session_factory,
                context.settings,
                first_day=options.first_day,
                last_day=options.last_day,
                max_days=options.max_days,
                step_seconds=options.step_seconds,
                pause_seconds=options.pause_seconds,
                retry_partial=args.retry_partial,
                redo=args.redo,
                storage_root=context.settings.image_storage_path,
                sleep=sleep,
                now=now,
            )

        # 7. The exit code that belongs to the report.
        return exit_code_for(report)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("%s failed: %s", BACKFILL_JOB_NAME, describe_exception(exc))
        return EXIT_ERROR
    finally:
        context.lock.release()


if __name__ == "__main__":
    sys.exit(main())
