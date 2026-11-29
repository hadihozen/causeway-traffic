"""The archive audit command: what does the image archive hold? (metadata only)

    python -m app.workers.audit_image_archive --output FILE.csv [--from-month YYYY-MM]
                                              [--to-month YYYY-MM] [--day D] [--step-seconds N]
                                              [--max-requests N] [--pause-seconds X]

Before any image is back-filled, the owner wants to know, for each of the
cameras we collect and for each month: is the camera in the archive, is its
picture 1920 x 1080, and how far apart are its capture times? The list call of
the data.gov.sg mirror already answers that for a past moment, so this command
downloads NO image (docs/external_api_plan.md, section 2.5, "Step 0"; Phase 4
contract, section 7.8).

What it does:

- For each month of the range it asks for the snapshots of ONE day (--day,
  15 by default), one every --step-seconds.
- It writes one CSV row per wanted camera and moment to --output. A call that
  failed writes one row with an empty camera_id and the status.
- It writes nothing to the database and no log row. It only reads the list of
  active cameras once.
- It is polite: one call at a time, a pause between two calls, at most
  --max-requests calls per start. A 429 ("too many requests") or a 5xx answer
  stops it.
- It can be started again with the same file: moments that are complete in the
  file are skipped, everything else is asked again.

What the file can and cannot show: a gap between two captures that is shorter
than --step-seconds cannot be seen (two captures inside one step look like
one). To measure the real cadence, run ONE day with --step-seconds 60.

The file is the owner's evidence. This command prints counts only and draws no
conclusion of its own. It is started by hand only; nothing runs at import.
"""

import argparse
import csv
import io
import math
import os
import re
import sys
import tempfile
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
from app.services import lta_service
from app.services.http_client import Sleep, UtcNow, build_client, utc_now
from app.services.lta_service import SINGAPORE, SOURCE_DATAGOVSG, FrameList
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_SOURCE_BACKOFF,
    MIN_BACKFILL_PAUSE_SECONDS,
    StartupRefused,
    prepare_process,
    report_refusal,
)

# The dotted name is written out: under "python -m" __name__ is "__main__".
logger = get_logger("app.workers.audit_image_archive")

AUDIT_COLUMNS: Final[tuple[str, ...]] = (
    "asked_at_sgt",
    "http_status",
    "camera_id",
    "present",
    "captured_at_utc",
    "width",
    "height",
    "md5",
    "reject_reason",
)
DEFAULT_AUDIT_DAY: Final[int] = 15
DEFAULT_AUDIT_STEP_SECONDS: Final[int] = 300
DEFAULT_AUDIT_MAX_REQUESTS: Final[int] = 300

_PROGRAM_NAME: Final[str] = "audit_image_archive"
# A day that exists in every month, so that every month of the range is sampled.
_LAST_DAY_IN_EVERY_MONTH: Final[int] = 28
_MIN_STEP_SECONDS: Final[int] = 60
_SECONDS_PER_DAY: Final[int] = 86_400
_MONTH_PATTERN: Final[re.Pattern[str]] = re.compile(r"(\d{4})-(\d{2})")
_HEADER_LINE: Final[str] = ",".join(AUDIT_COLUMNS)
# The positions of the columns that decide whether a moment is complete.
_ASKED_AT: Final[int] = 0
_HTTP_STATUS: Final[int] = 1
_CAMERA_ID: Final[int] = 2


@dataclass(frozen=True, slots=True)
class AuditReport:
    """What one start of the audit did."""

    requests_made: int
    moments_skipped: int  # already complete in the output file
    rows_written: int
    # Rows of half-written moments removed from the file at start (AUD-6).
    rows_dropped: int
    stopped_early: bool


@dataclass(frozen=True, slots=True)
class _Options:
    """The argument values after they were checked against the settings and the clock."""

    first_month: tuple[int, int]
    last_month: tuple[int, int]
    day_of_month: int
    step_seconds: int
    max_requests: int
    pause_seconds: float
    output_path: Path


def _parse_month(text: str) -> tuple[int, int]:
    """Read YYYY-MM from the command line; argparse reports anything else."""
    match = _MONTH_PATTERN.fullmatch(text)
    if match is None:
        raise argparse.ArgumentTypeError("expected a month written as YYYY-MM")
    year, month = int(match.group(1)), int(match.group(2))
    if year < 1 or not 1 <= month <= 12:
        raise argparse.ArgumentTypeError("expected a real month, YYYY-MM")
    return year, month


def build_parser() -> argparse.ArgumentParser:
    """The command line of the archive audit. Only the syntax is checked here."""
    parser = argparse.ArgumentParser(
        prog="python -m app.workers.audit_image_archive",
        description=(
            "Sample the data.gov.sg image archive with list calls only (no image is "
            "downloaded) and write what each wanted camera had to a CSV file."
        ),
    )
    parser.add_argument(
        "--output", required=True, metavar="FILE.csv", help="the CSV file to write or continue"
    )
    parser.add_argument(
        "--from-month",
        type=_parse_month,
        default=None,
        metavar="YYYY-MM",
        help="first month (default: the month of BACKFILL_START_DATE)",
    )
    parser.add_argument(
        "--to-month",
        type=_parse_month,
        default=None,
        metavar="YYYY-MM",
        help="last month (default: last month in Singapore)",
    )
    parser.add_argument(
        "--day",
        type=int,
        default=DEFAULT_AUDIT_DAY,
        metavar="D",
        help=f"the day of each month that is sampled, 1 to 28 (default: {DEFAULT_AUDIT_DAY})",
    )
    parser.add_argument(
        "--step-seconds",
        type=int,
        default=DEFAULT_AUDIT_STEP_SECONDS,
        metavar="N",
        help=(
            f"ask for one snapshot every N seconds of the day (default: "
            f"{DEFAULT_AUDIT_STEP_SECONDS}, at least {_MIN_STEP_SECONDS})"
        ),
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        default=DEFAULT_AUDIT_MAX_REQUESTS,
        metavar="N",
        help=f"make at most N list calls in this start (default: {DEFAULT_AUDIT_MAX_REQUESTS})",
    )
    parser.add_argument(
        "--pause-seconds",
        type=float,
        default=None,
        metavar="X",
        help=(
            "pause between two calls (default: BACKFILL_PAUSE_SECONDS, "
            f"at least {MIN_BACKFILL_PAUSE_SECONDS})"
        ),
    )
    return parser


def audit_moments(
    *,
    first_month: tuple[int, int],
    last_month: tuple[int, int],
    day_of_month: int,
    step_seconds: int,
) -> list[datetime]:
    """Aware Singapore datetimes: for each month, every step_seconds of that one day."""
    if not 1 <= day_of_month <= _LAST_DAY_IN_EVERY_MONTH:
        raise ValueError("day_of_month must be from 1 to 28 (a day every month has)")
    if step_seconds < 1:
        raise ValueError("step_seconds must be at least 1")
    for year, month in (first_month, last_month):
        if year < 1 or not 1 <= month <= 12:
            raise ValueError("a month must be (year, month) with month from 1 to 12")
    if first_month > last_month:
        raise ValueError("first_month must not be after last_month")

    moments: list[datetime] = []
    year, month = first_month
    while (year, month) <= last_month:
        start = datetime(year, month, day_of_month, tzinfo=SINGAPORE)
        moments.extend(
            start + timedelta(seconds=offset) for offset in range(0, _SECONDS_PER_DAY, step_seconds)
        )
        year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    return moments


# ---------------------------------------------------------------------
# The output file
# ---------------------------------------------------------------------
def _asked_at_text(moment: datetime) -> str:
    """The moment as Singapore local time without an offset: 2024-01-15T08:00:00."""
    return moment.astimezone(SINGAPORE).replace(tzinfo=None).isoformat(timespec="seconds")


def _rows_text(rows: list[list[str]]) -> str:
    """CSV text of some rows, with LF line ends."""
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return buffer.getvalue()


def _read_existing(output_path: Path, wanted: frozenset[str]) -> tuple[set[str], int]:
    """Read the output file of an earlier start (AUD-6).

    Returns (the asked_at_sgt texts of the moments that are complete, the
    number of rows that were removed). A moment is complete only when the file
    holds, for it, one row with status 200 for exactly each wanted camera.
    Rows of a half-written moment and a last line without a line ending are
    removed: the file is written again without them. The row of a FAILED call
    (empty camera_id) stays as a record; its moment is asked again.

    A file that was written for ANOTHER set of cameras is refused and not
    changed: its rows are evidence, and cleaning them away as "half-written"
    would empty the file without a word.
    """
    if not output_path.exists():
        return set(), 0
    with output_path.open("r", encoding="utf-8", newline="") as handle:
        content = handle.read()
    if content == "":
        return set(), 0  # an empty file: the header is written by this start

    lines = content.split("\n")
    # After the last line ending comes an empty text. Anything else there is
    # a line that was cut off (the process was killed, or the disk was full).
    cut_line = lines.pop()
    if not lines or lines[0] != _HEADER_LINE:
        raise StartupRefused(
            "the --output file exists and its first line is not the header of an audit file; "
            "it was not changed"
        )
    dropped = 1 if cut_line != "" else 0

    # Read every complete line. A line that is not a row of nine values is
    # treated like a cut line.
    rows: list[list[str] | None] = []
    for line in lines[1:]:
        try:
            parsed = next(csv.reader([line]), None)
        except csv.Error:
            parsed = None
        rows.append(parsed if parsed is not None and len(parsed) == len(AUDIT_COLUMNS) else None)

    # Which cameras does the file hold, with status 200, per moment?
    cameras_by_moment: dict[str, list[str]] = {}
    for row in rows:
        if row is not None and row[_CAMERA_ID] != "" and row[_HTTP_STATUS] == "200":
            cameras_by_moment.setdefault(row[_ASKED_AT], []).append(row[_CAMERA_ID])
    done: set[str] = set()
    moments_in_file = list(cameras_by_moment)  # in the order they were written
    for position, asked_at in enumerate(moments_in_file):
        camera_ids = cameras_by_moment[asked_at]
        if len(camera_ids) == len(wanted) and set(camera_ids) == wanted:
            done.add(asked_at)
            continue
        # All rows of a moment are written with ONE write call, so only the
        # LAST moment of the file can be half-written (the process was killed
        # during that write): fewer rows than wanted cameras, each one a
        # wanted camera, none twice.
        half_written = (
            position == len(moments_in_file) - 1
            and len(set(camera_ids)) == len(camera_ids)
            and set(camera_ids) < wanted
        )
        if not half_written:
            # Complete moments of other cameras: the active cameras changed
            # since the file was written (or the file was edited by hand).
            raise StartupRefused(
                "the --output file holds rows for another set of cameras than the active "
                "ones; it was not changed; use a new --output file"
            )

    kept_lines: list[str] = []
    for line, row in zip(lines[1:], rows, strict=True):
        if row is None:
            dropped += 1  # not a row
        elif row[_CAMERA_ID] == "":
            kept_lines.append(line)  # the record of a failed call
        elif row[_ASKED_AT] in done:
            kept_lines.append(line)
        else:
            dropped += 1  # a camera row of a moment that is not complete

    if dropped:
        # Write the cleaned file next to the old one, then swap them in one
        # step, before any call is made.
        text = "\n".join([_HEADER_LINE, *kept_lines]) + "\n"
        descriptor, temporary_name = tempfile.mkstemp(
            dir=output_path.parent, prefix=output_path.name + ".", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, output_path)
        except BaseException:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass
            raise
    return done, dropped


def _moment_rows(
    asked_at: str, status_text: str, wanted: Sequence[str], frame_list: FrameList
) -> list[list[str]]:
    """One row per wanted camera for a list call that worked (AUD-3)."""
    rows: list[list[str]] = []
    for camera_id in wanted:
        frames = [frame for frame in frame_list.frames if frame.source_camera_id == camera_id]
        reasons = [
            item.reason for item in frame_list.rejected if item.source_camera_id == camera_id
        ]
        if frames:
            # A camera listed twice: its newest frame is the one written.
            frame = max(frames, key=lambda item: item.captured_at)
            rows.append(
                [
                    asked_at,
                    status_text,
                    camera_id,
                    "1",
                    frame.captured_at.isoformat(),
                    "" if frame.width is None else str(frame.width),
                    "" if frame.height is None else str(frame.height),
                    frame.md5 or "",
                    "",
                ]
            )
        elif reasons:
            # The camera is in the answer, but its object could not be used.
            rows.append([asked_at, status_text, camera_id, "1", "", "", "", "", reasons[0]])
        else:
            rows.append([asked_at, status_text, camera_id, "0", "", "", "", "", ""])
    return rows


def run_audit(
    client: httpx.Client,
    settings: Settings,
    *,
    wanted_camera_ids: Sequence[str],
    moments: Sequence[datetime],
    output_path: Path,
    max_requests: int,
    pause_seconds: float,
    sleep: Sleep = time.sleep,
    now: UtcNow = utc_now,
) -> AuditReport:
    """Ask the archive for each moment and write what each wanted camera had (AUD-1 to AUD-6)."""
    wanted = sorted(set(wanted_camera_ids))
    if not wanted:
        raise ValueError("wanted_camera_ids must name at least one camera")
    # The politeness limit holds for every caller, not only for main().
    if not math.isfinite(pause_seconds) or pause_seconds < MIN_BACKFILL_PAUSE_SECONDS:
        raise ValueError("pause_seconds is below the smallest allowed pause")

    done, rows_dropped = _read_existing(output_path, frozenset(wanted))
    needs_header = not output_path.exists() or output_path.stat().st_size == 0

    requests_made = 0
    moments_skipped = 0
    rows_written = 0
    stopped_early = False

    # "a": new rows go to the end of the file. newline="": a line ends with
    # LF on every operating system.
    with output_path.open("a", encoding="utf-8", newline="") as handle:
        if needs_header:
            handle.write(_HEADER_LINE + "\n")
            handle.flush()

        for moment in moments:
            asked_at = _asked_at_text(moment)
            if asked_at in done:
                moments_skipped += 1
                continue
            if requests_made >= max_requests:
                break  # the cap of this start; the next start continues
            if requests_made > 0:
                sleep(pause_seconds)

            # A list call with date_time. Never a download: no request of
            # this command goes to an image host.
            result, frame_list, failure = lta_service.fetch_frame_list(
                client,
                settings,
                source=SOURCE_DATAGOVSG,
                wanted_camera_ids=wanted,
                at=moment,
                deadline=None,
                sleep=sleep,
                now=now,
            )
            requests_made += 1
            status_text = "" if result.status_code is None else str(result.status_code)

            if frame_list is None:
                # ONE row for a failed call: empty camera_id, the status
                # (empty when no answer came) and the short failure text.
                rows = [[asked_at, status_text, "", "", "", "", "", "", failure or ""]]
            else:
                rows = _moment_rows(asked_at, status_text, wanted, frame_list)
                done.add(asked_at)

            # All rows of one moment in ONE write, then flush: after a kill a
            # moment is in the file completely or cut short, never mixed with
            # another one.
            handle.write(_rows_text(rows))
            handle.flush()
            rows_written += len(rows)

            status_code = result.status_code
            if (
                not result.ok
                and status_code is not None
                and (status_code == 429 or 500 <= status_code <= 599)
            ):
                # The source asks for fewer requests, or is in trouble. The
                # row of this call is written; the command stops.
                stopped_early = True
                break

    return AuditReport(
        requests_made=requests_made,
        moments_skipped=moments_skipped,
        rows_written=rows_written,
        rows_dropped=rows_dropped,
        stopped_early=stopped_early,
    )


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def _check_arguments(args: argparse.Namespace, settings: Settings, now_value: datetime) -> _Options:
    """Check the argument VALUES (AUD-2, AUD-4). A refused value raises StartupRefused."""
    today = now_value.astimezone(SINGAPORE).date()
    last_month_end = today.replace(day=1) - timedelta(days=1)
    start_date = settings.backfill_start_date
    first_month: tuple[int, int] = (
        args.from_month if args.from_month is not None else (start_date.year, start_date.month)
    )
    last_month: tuple[int, int] = (
        args.to_month if args.to_month is not None else (last_month_end.year, last_month_end.month)
    )
    pause_seconds: float = (
        args.pause_seconds if args.pause_seconds is not None else settings.backfill_pause_seconds
    )

    if not 1 <= args.day <= _LAST_DAY_IN_EVERY_MONTH:
        raise StartupRefused("--day must be from 1 to 28 (a day that every month has)")
    if first_month > last_month:
        raise StartupRefused("--from-month must not be after --to-month")
    try:
        last_sampled_day = date(last_month[0], last_month[1], args.day)
    except ValueError:
        raise StartupRefused("--to-month is not a month of the calendar") from None
    if last_sampled_day >= today:
        raise StartupRefused(
            "--to-month and --day name a day that is not over yet in Singapore; "
            "the audit samples past days only"
        )
    if args.step_seconds < _MIN_STEP_SECONDS:
        raise StartupRefused(f"--step-seconds must be at least {_MIN_STEP_SECONDS}")
    if args.max_requests < 1:
        raise StartupRefused("--max-requests must be at least 1")
    # Only a lower bound (AUD-4): a longer pause is more polite, never less.
    if not math.isfinite(pause_seconds) or pause_seconds < MIN_BACKFILL_PAUSE_SECONDS:
        raise StartupRefused(f"--pause-seconds must be at least {MIN_BACKFILL_PAUSE_SECONDS}")

    output_path = Path(args.output)
    # Only fixed words in the messages: never the path itself.
    if output_path.is_dir():
        raise StartupRefused("--output names a folder; it must name a file")
    if not output_path.parent.is_dir():
        raise StartupRefused("the folder of the --output file does not exist")
    return _Options(
        first_month=first_month,
        last_month=last_month,
        day_of_month=args.day,
        step_seconds=args.step_seconds,
        max_requests=args.max_requests,
        pause_seconds=float(pause_seconds),
        output_path=output_path,
    )


def main(
    argv: Sequence[str] | None = None, *, sleep: Sleep = time.sleep, now: UtcNow = utc_now
) -> int:
    """Run the command and return its exit code (the skeleton of contract WS-8)."""
    # 1. Syntax only. argparse prints the problem and exits with 2.
    args = build_parser().parse_args(argv)

    # 2. Settings, logging, database guard, process lock. No image folder is
    # needed: this command saves no image.
    try:
        context = prepare_process(_PROGRAM_NAME, needs_storage=False, sleep=sleep)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:  # Ctrl+C while waiting for the database
        return EXIT_ERROR

    try:
        # 3. The argument VALUES. Nothing was written yet.
        options = _check_arguments(args, context.settings, now())

        # The one database read of this command: which cameras do we collect?
        cameras = lta_service.load_wanted_cameras(context.session_factory)
        if not cameras:
            raise StartupRefused("the cameras table has no active camera; nothing to audit")
        moments = audit_moments(
            first_month=options.first_month,
            last_month=options.last_month,
            day_of_month=options.day_of_month,
            step_seconds=options.step_seconds,
        )

        # 6. The work. (Steps 4 and 5 of the skeleton do not exist here: no
        # dry run, and no log row that could be left over.)
        with build_client(context.settings) as client:
            report = run_audit(
                client,
                context.settings,
                wanted_camera_ids=[camera.source_camera_id for camera in cameras],
                moments=moments,
                output_path=options.output_path,
                max_requests=options.max_requests,
                pause_seconds=options.pause_seconds,
                sleep=sleep,
                now=now,
            )

        # 7. Counts only: the file is the evidence, and the owner reads it.
        logger.info(
            "archive audit finished: requests_made=%d moments_skipped=%d rows_written=%d "
            "rows_dropped=%d stopped_early=%s",
            report.requests_made,
            report.moments_skipped,
            report.rows_written,
            report.rows_dropped,
            report.stopped_early,
        )
        return EXIT_SOURCE_BACKOFF if report.stopped_early else EXIT_OK
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("%s failed: %s", _PROGRAM_NAME, describe_exception(exc))
        return EXIT_ERROR
    finally:
        context.lock.release()


if __name__ == "__main__":
    sys.exit(main())
