"""Detector time seen in service, and the detection-cycle probe (Phase 11 contract 4.1).

    python -m app.evaluation.detector_service --latest
    python -m app.evaluation.detector_service --wait-new-cycle [--timeout 900] [--poll 15]
    python -m app.evaluation.detector_service --overlap <start> <end>
    python -m app.evaluation.detector_service --inference --start <UTC> --end <UTC>
        --output-dir <new folder> [--window "LABEL=START/END"]... [--window-not-found LABEL]...

What each mode does (every one only READS, through the read-only snapshot of
app.evaluation.readonly; start it with PGOPTIONS='-c default_transaction_read_only=on'):

- --latest prints the newest created_at of the real traffic_records rows,
  that is, when the owner's collector last wrote detection results;
- --wait-new-cycle prints that time, then reads it again every --poll
  seconds (a new short read-only snapshot each time) and stops with exit 0
  as soon as a newer time appears (a new detection cycle has written its
  rows), or with exit 4 after --timeout seconds. The detector benchmark is
  started right after it, so it falls in the gap before the next cycle;
- --overlap counts the real rows (and their frames) created in [start, end):
  a count above 0 means the owner's detection ran during the benchmark;
- --inference reads traffic_records.inference_ms of real rows observed in
  [start, end), ONE value per frame (DISTINCT ON image_id). It writes the
  count, median, p95 (numpy.percentile, default linear method), maximum and
  the number over 300 ms, for all frames and for the frames outside the
  agents' own CPU-heavy windows (--window), and per Singapore hour.

inference_ms is "decoded image in, feature rows of all its regions out"
(database_design), so it is detector time PLUS region features, not the YOLO
call alone. The CPU was shared with the owner's collector, and the power
state of those hours was not recorded. The files say so.

Exit codes: 0 done, 1 error, 2 refused (nothing written), 3 the database did
not answer, 4 no new cycle within the timeout.
This module is never imported by the API or the collector (check S-20).
"""

import argparse
import csv
import io
import json
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import describe_exception
from app.dataset.build import write_bytes_atomically
from app.evaluation import readonly
from app.evaluation.readonly import iso
from app.ml import ground_truth
from app.models import TrafficRecord
from app.workers.startup import (
    EXIT_DATABASE_UNREACHABLE,
    EXIT_ERROR,
    EXIT_OK,
    StartupRefused,
    report_refusal,
)

TARGET_MS: Final[float] = 300.0
EXIT_NO_NEW_CYCLE: Final[int] = 4
REAL: Final[str] = "real"
NAME: Final[str] = (
    "detector time per frame seen in service (detector plus region features), CPU shared with "
    "the owner's collector, power state of those hours not recorded"
)
P95_METHOD: Final[str] = "numpy.percentile(x, 95), default linear method"


@dataclass(frozen=True)
class FrameTime:
    """One frame's stored inference time."""

    image_id: int
    observed_at: datetime
    created_at: datetime
    inference_ms: float


@dataclass(frozen=True)
class Window:
    """One CPU-heavy window of the agents' own work; start and end None = time not found."""

    label: str
    start: datetime | None
    end: datetime | None

    def holds(self, at: datetime) -> bool:
        """True when at lies in [start, end)."""
        return self.start is not None and self.end is not None and self.start <= at < self.end


@dataclass(frozen=True)
class Overlap:
    """Real rows (and frames) created in a time range."""

    rows: int
    frames: int


# ---------------------------------------------------------------------
# Reads (SELECT only)
# ---------------------------------------------------------------------
def latest_created_at(session: Session) -> datetime | None:
    """The newest created_at of the real traffic_records rows, or None."""
    value = session.execute(
        select(func.max(TrafficRecord.created_at)).where(TrafficRecord.data_source == REAL)
    ).scalar_one()
    return None if value is None else readonly.parse_utc(value.isoformat(), option="created_at")


def overlap_count(session: Session, *, start: datetime, end: datetime) -> Overlap:
    """Real rows with created_at in [start, end), and their distinct frames."""
    statement = select(func.count(), func.count(func.distinct(TrafficRecord.image_id))).where(
        TrafficRecord.data_source == REAL,
        TrafficRecord.created_at >= start,
        TrafficRecord.created_at < end,
    )
    rows, frames = session.execute(statement).one()
    return Overlap(rows=int(rows), frames=int(frames))


def frame_times(session: Session, *, start: datetime, end: datetime) -> list[FrameTime]:
    """One inference_ms per frame (DISTINCT ON image_id) of real rows observed in [start, end)."""
    statement = (
        select(
            TrafficRecord.image_id,
            TrafficRecord.observed_at,
            TrafficRecord.created_at,
            TrafficRecord.inference_ms,
        )
        .ext(distinct_on(TrafficRecord.image_id))
        .where(
            TrafficRecord.data_source == REAL,
            TrafficRecord.image_id.is_not(None),
            TrafficRecord.inference_ms.is_not(None),
            TrafficRecord.observed_at >= start,
            TrafficRecord.observed_at < end,
        )
        .order_by(TrafficRecord.image_id, TrafficRecord.id)
    )
    return [
        FrameTime(
            image_id=int(image_id),
            observed_at=readonly.parse_utc(observed.isoformat(), option="observed_at"),
            created_at=readonly.parse_utc(created.isoformat(), option="created_at"),
            inference_ms=float(value),
        )
        for image_id, observed, created, value in session.execute(statement)
    ]


# ---------------------------------------------------------------------
# Pure parts
# ---------------------------------------------------------------------
def summarise(values: Sequence[float]) -> dict[str, Any]:
    """n, median, p95 (numpy default), maximum and the number over 300 ms."""
    if not values:
        return {"n": 0, "median_ms": None, "p95_ms": None, "max_ms": None, "over_300_ms": 0}
    array = np.asarray(values, dtype=np.float64)
    return {
        "n": int(array.size),
        "median_ms": float(np.percentile(array, 50)),
        "p95_ms": float(np.percentile(array, 95)),
        "max_ms": float(array.max()),
        "over_300_ms": int((array > TARGET_MS).sum()),
    }


def inference_summary(frames: Sequence[FrameTime], *, windows: Sequence[Window]) -> dict[str, Any]:
    """All frames, frames outside the windows (by created_at), and per Singapore hour."""
    outside = [
        item for item in frames if not any(window.holds(item.created_at) for window in windows)
    ]
    by_hour: dict[int, list[float]] = defaultdict(list)
    for item in frames:
        by_hour[item.observed_at.astimezone(ground_truth.SINGAPORE).hour].append(item.inference_ms)
    return {
        "all_hours": summarise([item.inference_ms for item in frames]),
        "outside_agent_windows": summarise([item.inference_ms for item in outside]),
        "windows": [
            {
                "label": window.label,
                "start": iso(window.start),
                "end": iso(window.end),
                "status": "found" if window.start is not None else "time not found",
                "frames_inside": sum(1 for item in frames if window.holds(item.created_at)),
            }
            for window in windows
        ],
        "per_hour": [
            {"singapore_hour": hour, **summarise(values)}
            for hour, values in sorted(by_hour.items())
        ],
    }


def parse_window(value: str) -> Window:
    """--window "LABEL=START/END" (both ISO times with a zone)."""
    label, separator, times = value.partition("=")
    start_text, slash, end_text = times.partition("/")
    if not separator or not slash or not label.strip():
        raise ValueError('a window is written "LABEL=START/END"')
    start = readonly.parse_utc(start_text, option="--window start")
    end = readonly.parse_utc(end_text, option="--window end")
    if end <= start:
        raise ValueError("a window must end after it starts")
    return Window(label=label.strip(), start=start, end=end)


def _markdown(info: dict[str, Any]) -> str:
    """inference.md: the two figures and the per-hour table."""
    lines = [
        "# Detector time per frame seen in service",
        "",
        f"Name: {NAME}.",
        f"Frames observed from {info['start']} to {info['end']} (UTC), real rows only, "
        "one value per frame.",
        f"p95: {P95_METHOD}. Target: at most {TARGET_MS:.0f} ms per frame.",
        "",
        "| Figure | n | median ms | p95 ms | max ms | over 300 ms |",
        "|---|---|---|---|---|---|",
    ]
    for key, label in (
        ("all_hours", "all hours"),
        ("outside_agent_windows", "outside the listed agent windows"),
    ):
        item = info["summary"][key]
        lines.append(
            f"| {label} | {item['n']} | {_cell(item['median_ms'])} | {_cell(item['p95_ms'])} | "
            f"{_cell(item['max_ms'])} | {item['over_300_ms']} |"
        )
    lines += ["", "Agent windows left out of the second figure (by created_at):", ""]
    for window in info["summary"]["windows"]:
        lines.append(
            f"- {window['label']}: {window['status']}"
            + (
                f", {window['start']} to {window['end']}, {window['frames_inside']} frames"
                if window["start"]
                else ""
            )
        )
    if not info["summary"]["windows"]:
        lines.append("- none given")
    lines += [
        "",
        "Agent work that is not listed here may also have loaded the CPU. Only the windows "
        "above, whose times were found in run logs, are left out.",
    ]
    lines += [
        "",
        "| Singapore hour | n | median ms | p95 ms | max ms | over 300 ms |",
        "|---|---|---|---|---|---|",
    ]
    for row in info["summary"]["per_hour"]:
        lines.append(
            f"| {row['singapore_hour']:02d} | {row['n']} | {_cell(row['median_ms'])} | "
            f"{_cell(row['p95_ms'])} | {_cell(row['max_ms'])} | {row['over_300_ms']} |"
        )
    return "\n".join(lines) + "\n"


def _cell(value: float | None) -> str:
    return "undefined" if value is None else f"{value:.1f}"


def _per_hour_csv(rows: Sequence[dict[str, Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["singapore_hour", "n", "median_ms", "p95_ms", "max_ms", "over_300_ms"])
    for row in rows:
        writer.writerow(
            [
                row["singapore_hour"],
                row["n"],
                row["median_ms"],
                row["p95_ms"],
                row["max_ms"],
                row["over_300_ms"],
            ]
        )
    return buffer.getvalue().encode("utf-8")


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The command-line options."""
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.detector_service",
        description="Detector time seen in service and the detection-cycle probe (read-only).",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--latest", action="store_true", help="print the newest created_at")
    mode.add_argument(
        "--wait-new-cycle", action="store_true", help="wait for a new detection cycle"
    )
    mode.add_argument(
        "--overlap", nargs=2, metavar=("START", "END"), help="rows created in [START, END)"
    )
    mode.add_argument(
        "--inference", action="store_true", help="inference_ms per frame in [--start, --end)"
    )
    parser.add_argument("--start", help="UTC time with a zone (--inference)")
    parser.add_argument("--end", help="UTC time with a zone (--inference)")
    parser.add_argument("--output-dir", help="a NEW or empty folder (--inference)")
    parser.add_argument("--window", action="append", default=[], help='"LABEL=START/END"')
    parser.add_argument("--window-not-found", action="append", default=[], help="LABEL")
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds (--wait-new-cycle)")
    parser.add_argument("--poll", type=float, default=15.0, help="seconds (--wait-new-cycle)")
    return parser


def _read_latest(settings: Settings) -> datetime | None:
    with readonly.read_only_snapshot(settings) as snapshot:
        return latest_created_at(snapshot.session)


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> int:
    """Run one mode; see the module text for the exit codes."""
    args = build_parser().parse_args(argv)
    try:
        settings = readonly.load_settings(settings)
        readonly.refuse_demo(settings)
        if args.latest:
            print(
                f"latest real created_at: {iso(_read_latest(settings))} "
                f"(read at {iso(readonly.utc_now())})"
            )
            return EXIT_OK
        if args.wait_new_cycle:
            first = _read_latest(settings)
            print(
                f"latest real created_at: {iso(first)} (read at {iso(readonly.utc_now())})",
                flush=True,
            )
            deadline = monotonic() + args.timeout
            while monotonic() < deadline:
                sleep(args.poll)
                found = _read_latest(settings)
                if found is not None and (first is None or found > first):
                    print(
                        f"new cycle: created_at {iso(found)} (read at {iso(readonly.utc_now())})",
                        flush=True,
                    )
                    return EXIT_OK
            print("no new detection cycle within the timeout", flush=True)
            return EXIT_NO_NEW_CYCLE
        if args.overlap:
            try:
                start = readonly.parse_utc(args.overlap[0], option="--overlap START")
                end = readonly.parse_utc(args.overlap[1], option="--overlap END")
            except ValueError as error:
                raise StartupRefused(str(error)) from None
            with readonly.read_only_snapshot(settings) as snapshot:
                found_overlap = overlap_count(snapshot.session, start=start, end=end)
            print(
                f"real rows created from {iso(start)} to {iso(end)}: {found_overlap.rows} rows, "
                f"{found_overlap.frames} frames"
            )
            return EXIT_OK
        return _inference(args, settings)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except OperationalError:
        print("the database could not be reached", flush=True)
        return EXIT_DATABASE_UNREACHABLE
    except KeyboardInterrupt:
        return EXIT_ERROR
    except Exception as exc:
        print(f"detector_service failed: {describe_exception(exc)}", flush=True)
        return EXIT_ERROR


def _inference(args: argparse.Namespace, settings: Settings) -> int:
    """--inference: check everything, read in one snapshot, then write three files."""
    if not (args.start and args.end and args.output_dir):
        raise StartupRefused("--inference needs --start, --end and --output-dir")
    try:
        start = readonly.parse_utc(args.start, option="--start")
        end = readonly.parse_utc(args.end, option="--end")
        windows = [parse_window(value) for value in args.window]
    except ValueError as error:
        raise StartupRefused(str(error)) from None
    if end <= start:
        raise StartupRefused("--end must be after --start")
    windows += [Window(label=label, start=None, end=None) for label in args.window_not_found]
    folder = readonly.check_output_dir(settings, Path(args.output_dir))
    started = readonly.utc_now()
    with readonly.read_only_snapshot(settings) as snapshot:
        frames = frame_times(snapshot.session, start=start, end=end)
        info: dict[str, Any] = {
            "name": NAME,
            "database_name": snapshot.database_name,
            "read_only_checks": snapshot.read_only_checks,
            "snapshot_time": iso(snapshot.snapshot_time),
        }
    info.update(
        {
            "start": iso(start),
            "end": iso(end),
            "started_at": iso(started),
            "p95_method": P95_METHOD,
            "target_ms": TARGET_MS,
            "summary": inference_summary(frames, windows=windows),
            "code_sha256": readonly.code_hashes(),
        }
    )
    folder.mkdir(parents=True, exist_ok=True)
    write_bytes_atomically(
        folder / "inference.json",
        (json.dumps(info, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    write_bytes_atomically(folder / "inference.md", _markdown(info).encode("utf-8"))
    write_bytes_atomically(folder / "per_hour.csv", _per_hour_csv(info["summary"]["per_hour"]))
    all_hours = info["summary"]["all_hours"]
    print(f"written: {folder}")
    print(
        f"frames {all_hours['n']}, median {all_hours['median_ms']}, p95 {all_hours['p95_ms']}, "
        f"over 300 ms {all_hours['over_300_ms']}"
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
