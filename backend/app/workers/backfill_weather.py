"""The weather back-fill command: past hourly weather from the Open-Meteo archive.

Started by hand only, never by the scheduler and never at import:

    python -m app.workers.backfill_weather [--from YYYY-MM-DD] [--to YYYY-MM-DD]
                                           [--batch-days N] [--max-batches N]
                                           [--pause-seconds X] [--redo] [--dry-run]

What it does (Phase 4 contract, section 8.5; docs/external_api_plan.md,
section 3):

- It cuts the range of Singapore-local days into batches of at most 14 days,
  oldest first. One batch is ONE call to the archive API and ONE row in
  api_collection_logs (job_name 'backfill_weather', source
  'open_meteo_archive', with the first and the last day of the batch).
- A batch that already has a 'success' row for exactly the same days is
  skipped, unless --redo is given. A batch that ended 'partial' or 'failed' is
  asked again at the next start. That is safe: a row that is already stored
  is never overwritten (the first value stored for an area and time wins).
- A bare call is small: at most 4 batches per start, with a pause between two
  batches. --dry-run prints the plan and makes no call.
- The archive runs days behind. No day later than seven Singapore days before
  today is asked for; a later --to is lowered to that day.
- When the source answers 429 ("too many requests") or 5xx after its normal
  retries, the command stops at once with its own exit code. It never tries
  harder.

Exit codes (app/workers/startup.py): 0 finished; 1 unexpected error or Ctrl+C;
2 refused at start or a refused argument value; 3 the database did not answer;
4 a batch ended 'failed' or a log row stayed open; 5 stopped early because the
source kept answering 429 or 5xx.

Nobody has run this command against the real archive while it was built. It
was exercised with recorded answers only.
"""

import argparse
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

import httpx

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.repositories import collection_logs as collection_logs_repo
from app.services import collection_runs, weather_service
from app.services.collection_runs import RunOutcome, RunResult
from app.services.http_client import SessionFactory, Sleep, UtcNow, build_client, utc_now
from app.services.weather_service import ARCHIVE_LAG_DAYS, ARCHIVE_SOURCE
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
# and a logger of that name would not be a child of "app" (so it would be silent).
logger = get_logger("app.workers.backfill_weather")

WEATHER_BACKFILL_JOB_NAME: Final[str] = "backfill_weather"
# A request longer than two weeks counts as more than one call at Open-Meteo.
DEFAULT_BATCH_DAYS: Final[int] = 14
DEFAULT_MAX_BATCHES: Final[int] = 4

_PROGRAM_NAME: Final[str] = "backfill_weather"
_MAX_BATCH_DAYS: Final[int] = 14
_SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")

# One batch: (first day, last day), both inclusive, Singapore-local.
_Batch = tuple[date, date]


@dataclass(frozen=True, slots=True)
class WeatherBackfillReport:
    """What one start of the command did."""

    batches_done: tuple[tuple[date, date], ...]  # batches that were run, in the order run
    batches_skipped: tuple[tuple[date, date], ...]  # batches that already had a 'success' row
    results: tuple[RunResult, ...]  # one per batch that was run
    stopped_early: bool  # True when the source answered 429 or 5xx


def latest_archive_day(now: datetime) -> date:
    """now in Singapore, minus ARCHIVE_LAG_DAYS days, as a date."""
    return now.astimezone(_SINGAPORE).date() - timedelta(days=ARCHIVE_LAG_DAYS)


def batch_ranges(first_day: date, last_day: date, batch_days: int) -> list[tuple[date, date]]:
    """Consecutive inclusive ranges of at most batch_days days, oldest first, from first_day."""
    if batch_days < 1:
        raise ValueError("batch_days must be at least 1")
    ranges: list[_Batch] = []
    start = first_day
    while start <= last_day:
        days_left = (last_day - start).days
        end = start + timedelta(days=min(batch_days - 1, days_left))
        ranges.append((start, end))
        if end >= last_day:
            break
        start = end + timedelta(days=1)
    return ranges


def _successful_periods(session_factory: SessionFactory) -> set[_Batch]:
    """The (first day, last day) of every weather back-fill batch that ended 'success'."""
    # A read only: the session is closed without a commit.
    with session_factory() as session:
        return collection_logs_repo.closed_backfill_periods(
            session,
            source=ARCHIVE_SOURCE,
            job_name=WEATHER_BACKFILL_JOB_NAME,
            statuses=("success",),
        )


def _plan(
    session_factory: SessionFactory,
    *,
    first_day: date,
    last_day: date,
    batch_days: int,
    max_batches: int,
    redo: bool,
) -> tuple[list[_Batch], list[_Batch], int]:
    """Decide which batches run now.

    Returns (batches to run, batches skipped because of a 'success' row, how
    many more batches are left for a later start). Skipped batches do not
    count towards max_batches.
    """
    ranges = batch_ranges(first_day, last_day, batch_days)
    # With --redo nothing is skipped, so the log is not even read.
    successful = set() if redo else _successful_periods(session_factory)
    skipped = [batch for batch in ranges if batch in successful]
    wanted = [batch for batch in ranges if batch not in successful]
    return wanted[:max_batches], skipped, max(0, len(wanted) - max_batches)


def _source_backs_off(http_status: int | None) -> bool:
    """True for 429 ("too many requests") and for every 5xx (a server error)."""
    return http_status is not None and (http_status == 429 or 500 <= http_status <= 599)


def run_weather_backfill(
    client: httpx.Client,
    session_factory: SessionFactory,
    settings: Settings,
    *,
    first_day: date,
    last_day: date,
    batch_days: int,
    max_batches: int,
    pause_seconds: float,
    redo: bool,
    sleep: Sleep = time.sleep,
    now: UtcNow = utc_now,
) -> WeatherBackfillReport:
    """Run the batches of one start, oldest first, one log row per batch (WX-18)."""
    if max_batches < 1:
        raise ValueError("max_batches must be at least 1")
    if not pause_seconds >= MIN_BACKFILL_PAUSE_SECONDS:
        raise ValueError("pause_seconds is below the smallest allowed pause")

    # The archive runs behind: a day it does not hold yet is never asked for.
    newest = latest_archive_day(now())
    if last_day > newest:
        logger.warning(
            "the last day is later than the newest archive day; lowered to %s", newest.isoformat()
        )
        last_day = newest

    to_run, skipped, left = _plan(
        session_factory,
        first_day=first_day,
        last_day=last_day,
        batch_days=batch_days,
        max_batches=max_batches,
        redo=redo,
    )
    logger.info(
        "weather back-fill: %d batch(es) to run, %d skipped (already success), "
        "%d left for a later start",
        len(to_run),
        len(skipped),
        left,
    )

    def work_for(batch: _Batch) -> Callable[[int], RunOutcome]:
        """The work function of one batch, as run_logged wants it."""
        batch_first, batch_last = batch

        def work(log_id: int) -> RunOutcome:
            # deadline=None: a back-fill batch has no run deadline. The one
            # call is still bounded inside fetch().
            return weather_service.backfill_weather_batch(
                client,
                session_factory,
                settings,
                first_day=batch_first,
                last_day=batch_last,
                deadline=None,
                sleep=sleep,
                now=now,
            )

        return work

    done: list[_Batch] = []
    results: list[RunResult] = []
    stopped_early = False
    for number, batch in enumerate(to_run):
        if number > 0:
            # The pause between two archive calls (politeness to the source).
            sleep(pause_seconds)
        result = collection_runs.run_logged(
            session_factory,
            source=ARCHIVE_SOURCE,
            job_name=WEATHER_BACKFILL_JOB_NAME,
            work=work_for(batch),
            period_start=batch[0],
            period_end=batch[1],
            secrets=collection_runs.secret_values(settings),
        )
        done.append(batch)
        results.append(result)
        if _source_backs_off(result.outcome.http_status):
            # The source asks for fewer requests, or it is failing. Stop here;
            # the batch is asked again at the next start.
            logger.warning(
                "the archive answered http %s for the batch %s to %s; stopping",
                result.outcome.http_status,
                batch[0].isoformat(),
                batch[1].isoformat(),
            )
            stopped_early = True
            break

    return WeatherBackfillReport(
        batches_done=tuple(done),
        batches_skipped=tuple(skipped),
        results=tuple(results),
        stopped_early=stopped_early,
    )


def exit_code_for(report: WeatherBackfillReport) -> int:
    """EXIT_SOURCE_BACKOFF when stopped_early; else EXIT_RUN_FAILED when a batch ended
    'failed' or a row was not closed; else EXIT_OK."""
    if report.stopped_early:
        return EXIT_SOURCE_BACKOFF
    if any(result.outcome.status == "failed" or not result.row_closed for result in report.results):
        return EXIT_RUN_FAILED
    return EXIT_OK


# ---------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------
def _day(text: str) -> date:
    """Read one YYYY-MM-DD argument."""
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a date written as YYYY-MM-DD") from None


def build_parser() -> argparse.ArgumentParser:
    """The arguments of the command. Only the syntax is checked here."""
    parser = argparse.ArgumentParser(
        prog="python -m app.workers.backfill_weather",
        description=(
            "Fetch past hourly weather from the Open-Meteo archive in small batches. "
            "Started by hand only. Without arguments it runs at most "
            f"{DEFAULT_MAX_BATCHES} batches of {DEFAULT_BATCH_DAYS} days."
        ),
    )
    parser.add_argument(
        "--from",
        dest="first_day",
        type=_day,
        default=None,
        metavar="YYYY-MM-DD",
        help="first Singapore-local day (default: BACKFILL_START_DATE)",
    )
    parser.add_argument(
        "--to",
        dest="last_day",
        type=_day,
        default=None,
        metavar="YYYY-MM-DD",
        help=(
            f"last Singapore-local day (default and latest: {ARCHIVE_LAG_DAYS} days "
            "before today in Singapore)"
        ),
    )
    parser.add_argument(
        "--batch-days",
        type=int,
        default=DEFAULT_BATCH_DAYS,
        metavar="N",
        help=f"days per archive call, 1 to {_MAX_BATCH_DAYS} (default {DEFAULT_BATCH_DAYS})",
    )
    parser.add_argument(
        "--max-batches",
        type=int,
        default=DEFAULT_MAX_BATCHES,
        metavar="N",
        help=f"how many batches this start may run (default {DEFAULT_MAX_BATCHES})",
    )
    parser.add_argument(
        "--pause-seconds",
        type=float,
        default=None,
        metavar="X",
        help=(
            "pause between two batches, at least "
            f"{MIN_BACKFILL_PAUSE_SECONDS:g} (default: BACKFILL_PAUSE_SECONDS)"
        ),
    )
    parser.add_argument(
        "--redo",
        action="store_true",
        help="also run batches that already have a 'success' row",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the plan and exit; no call to the archive and no log row",
    )
    return parser


def _checked_values(
    args: argparse.Namespace, settings: Settings, now: UtcNow
) -> tuple[date, date, float]:
    """Check the argument VALUES; return (first day, last day, pause).

    A refused value raises StartupRefused (exit code 2). This runs after
    prepare_process, because the defaults come from the settings, and before
    anything is written.
    """
    if not 1 <= args.batch_days <= _MAX_BATCH_DAYS:
        raise StartupRefused(f"--batch-days must be from 1 to {_MAX_BATCH_DAYS}")
    if args.max_batches < 1:
        raise StartupRefused("--max-batches must be at least 1")
    pause = settings.backfill_pause_seconds if args.pause_seconds is None else args.pause_seconds
    if not math.isfinite(pause) or pause < MIN_BACKFILL_PAUSE_SECONDS:
        raise StartupRefused(
            f"--pause-seconds must be a number of at least {MIN_BACKFILL_PAUSE_SECONDS:g}"
        )

    first_day = settings.backfill_start_date if args.first_day is None else args.first_day
    if args.last_day is not None and first_day > args.last_day:
        raise StartupRefused("--from is after --to")

    newest = latest_archive_day(now())
    last_day = newest if args.last_day is None else args.last_day
    if last_day > newest:
        # ONE warning line, then the command goes on with the lowered day.
        logger.warning(
            "--to is later than the newest archive day; lowered to %s", newest.isoformat()
        )
        last_day = newest
    if first_day > last_day:
        raise StartupRefused(
            "--from is after the newest day the archive holds "
            f"({ARCHIVE_LAG_DAYS} days before today in Singapore)"
        )
    return first_day, last_day, pause


def _print_batches(title: str, batches: Sequence[_Batch]) -> None:
    """Print one group of the dry-run plan."""
    print(f"{title} ({len(batches)}):")
    for first, last in batches:
        print(f"  {first.isoformat()} to {last.isoformat()}")


def _print_plan(
    to_run: Sequence[_Batch],
    skipped: Sequence[_Batch],
    left: int,
    *,
    first_day: date,
    last_day: date,
    batch_days: int,
    pause: float,
) -> None:
    """Print what a real start would do. Plain ASCII text on standard output."""
    print("Weather back-fill plan (dry run: no call to the archive, no log row)")
    print(
        f"Range: {first_day.isoformat()} to {last_day.isoformat()}, "
        f"batches of at most {batch_days} day(s), pause {pause:g} s"
    )
    _print_batches("Batches this start would run", to_run)
    _print_batches("Batches skipped because a 'success' row exists", skipped)
    print(f"Batches left for a later start: {left}")


def main(
    argv: Sequence[str] | None = None, *, sleep: Sleep = time.sleep, now: UtcNow = utc_now
) -> int:
    """Run the command and return its exit code. 'sleep' and 'now' are hooks for tests."""
    # 1. Syntax only (argparse itself exits with code 2 on a syntax error).
    args = build_parser().parse_args(argv)

    # 2. Settings, logging, the database guard and the process lock.
    try:
        context = prepare_process(_PROGRAM_NAME, needs_storage=False, sleep=sleep)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:  # Ctrl+C while waiting for the database
        return EXIT_ERROR

    try:
        settings = context.settings
        # 3. The argument values. Nothing was written yet.
        first_day, last_day, pause = _checked_values(args, settings, now)

        # 4. --dry-run: print the plan and stop.
        if args.dry_run:
            to_run, skipped, left = _plan(
                context.session_factory,
                first_day=first_day,
                last_day=last_day,
                batch_days=args.batch_days,
                max_batches=args.max_batches,
                redo=args.redo,
            )
            _print_plan(
                to_run,
                skipped,
                left,
                first_day=first_day,
                last_day=last_day,
                batch_days=args.batch_days,
                pause=pause,
            )
            return EXIT_OK

        # 5. Rows an earlier start of THIS command left 'running'.
        close_leftovers(context.session_factory, (WEATHER_BACKFILL_JOB_NAME,))

        # 6. The batches.
        with build_client(settings) as client:
            report = run_weather_backfill(
                client,
                context.session_factory,
                settings,
                first_day=first_day,
                last_day=last_day,
                batch_days=args.batch_days,
                max_batches=args.max_batches,
                pause_seconds=pause,
                redo=args.redo,
                sleep=sleep,
                now=now,
            )

        # 7. The exit code that belongs to the report.
        exit_code = exit_code_for(report)
        logger.info(
            "weather back-fill finished: %d batch(es) run, %d skipped, stopped_early=%s, "
            "exit code %d",
            len(report.batches_done),
            len(report.batches_skipped),
            report.stopped_early,
            exit_code,
        )
        return exit_code
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        # Only the class name of the error: its text may hold a statement or a path.
        logger.error("%s failed: %s", _PROGRAM_NAME, describe_exception(exc))
        return EXIT_ERROR
    finally:
        context.lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
