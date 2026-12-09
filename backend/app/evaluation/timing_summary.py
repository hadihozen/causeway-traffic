"""The summary of the app timing on the emulator (Phase 11 contract 4.3, figure E2E-1).

    python -m app.evaluation.timing_summary --log <flutter_timing.log>
        [--output-root ml/evaluation/results/phase11/e2e_timing] [--expected 20] [--stamp <name>]

The integration test integration_test/p11_timing_test.dart prints one line
per timed repeat:

    P11TIMING kind=<first|refresh> i=<n> ms=<value> ok=<true|false> tick=<true|false>

This tool reads those lines (every other line of the log is ignored) and
writes timing.json and timing.md: for the refresh repeats that are ok, n,
median, worst and p95 (numpy.percentile, default linear method); the failed
repeats; the repeats flagged near a 60 s Home timer tick, and the figures
both with and without the flagged repeats; and the first display.

The first display after 9 December 2026. Since the UI simplification of that
date the timed cards are on the page "All checkpoints", opened from the new
Home. A "first" sample measured after that date runs from the tap on "Skip
for now" THROUGH the new Home and the test's own tap on "All checkpoints" to
the cards: a longer interval than the "first" figure of the earlier Phase 11
runs. The two are not comparable and must not be mixed; timing.md says so
next to the figure. (The refresh figure is measured on the same cards as
before.)

A failed repeat (ok=false: an error was shown, or the test gave up at its
30 s limit) is counted and listed, never dropped. But its time is NOT a
response time, so it never enters the median, p95 or worst (Fix step of
Phase 11: 20 time-outs had been shown as "median 30017 ms").

The refresh figure is named "pull released to refresh indicator gone"; it
includes the indicator's own animations. Verdict: "pass" only when all the
expected refresh repeats are there, every one is ok, and the worst is at
most 5000 ms; "not measured" when no repeat is ok; otherwise "fail", with
the reasons.

The label of the figure (it goes into timing.md): a debug build on the
Android emulator on the same PC, the DEMONSTRATION API and worker with
SYNTHETIC data, CPU shared with the collector. A timing of the software path
only, not a result about traffic and not a phone in the field.

Exit codes: 0 written (whatever the verdict), 2 refused, 1 error.
This module is never imported by the API or the collector (check S-20).
"""

import argparse
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import numpy as np

from app.core.config import PROJECT_ROOT
from app.dataset.build import write_bytes_atomically
from app.evaluation import readonly
from app.evaluation.readonly import check_output_root
from app.workers.startup import EXIT_OK, StartupRefused, report_refusal

LINE: Final[re.Pattern[str]] = re.compile(
    r"P11TIMING kind=(first|refresh) i=(\d+) ms=(\d+(?:\.\d+)?) ok=(true|false) tick=(true|false)"
)
TARGET_MS: Final[float] = 5000.0
# Written under the first-display figure of timing.md (see the module text).
FIRST_DISPLAY_NOTE: Final[str] = (
    "Note on the first display: in a run after 9 December 2026 this interval passes through "
    'the new Home and the tap on "All checkpoints" (made by the test) before the cards are '
    "shown. It is not comparable with the first-display figures of earlier Phase 11 runs."
)
EXPECTED_REFRESHES: Final[int] = 20
DEFAULT_ROOT: Final[Path] = (
    PROJECT_ROOT / "ml" / "evaluation" / "results" / "phase11" / "e2e_timing"
)
NOT_MEASURED: Final[str] = "not measured"
NAME: Final[str] = "pull released to refresh indicator gone"
LABEL: Final[str] = (
    "debug build on the Android emulator (AVD causeway_api35) on the same PC, loopback network, "
    "demonstration API and worker with SYNTHETIC data, CPU shared with the collector and the "
    "demonstration worker. A timing of the software path only, not a result about traffic and "
    "not a phone in the field. It includes the refresh indicator's own animations."
)
P95_METHOD: Final[str] = "numpy.percentile(x, 95), default linear method"


@dataclass(frozen=True)
class TimingLine:
    """One P11TIMING line."""

    kind: str
    index: int
    ms: float
    ok: bool
    tick: bool


def parse_log(text: str) -> list[TimingLine]:
    """Every P11TIMING line of a log, in order."""
    answer: list[TimingLine] = []
    for line in text.splitlines():
        found = LINE.search(line)
        if found is None:
            continue
        answer.append(
            TimingLine(
                kind=found.group(1),
                index=int(found.group(2)),
                ms=float(found.group(3)),
                ok=found.group(4) == "true",
                tick=found.group(5) == "true",
            )
        )
    return answer


def _stats(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0, "median_ms": None, "worst_ms": None, "p95_ms": None}
    array = np.asarray(values, dtype=np.float64)
    return {
        "n": int(array.size),
        "median_ms": float(np.median(array)),
        "worst_ms": float(array.max()),
        "p95_ms": float(np.percentile(array, 95)),
    }


def summarise(
    lines: Sequence[TimingLine],
    *,
    expected_refreshes: int = EXPECTED_REFRESHES,
    target_ms: float = TARGET_MS,
) -> dict[str, Any]:
    """The refresh and first-display figures and the verdict (contract 4.3).

    The time figures use the ok repeats only. A failed repeat is counted and
    listed; the time at which the test gave up is kept apart as
    "failed_stopped_at_ms" and is never a response time.
    """
    refresh = [line for line in lines if line.kind == "refresh"]
    first = [line for line in lines if line.kind == "first"]
    ok_lines = [line for line in refresh if line.ok]
    failures = [line.index for line in refresh if not line.ok]
    flagged = [line.index for line in refresh if line.tick]
    reasons: list[str] = []
    if len(refresh) != expected_refreshes:
        reasons.append(f"{len(refresh)} refresh repeats found, {expected_refreshes} expected")
    if failures:
        reasons.append(f"failed repeats (error or 30 s limit): {failures}")
    worst = max(line.ms for line in ok_lines) if ok_lines else None
    if worst is not None and worst > target_ms:
        reasons.append(f"worst ok repeat {worst:.1f} ms is over {target_ms:.0f} ms")
    if not ok_lines:
        verdict = NOT_MEASURED
        reasons.append("no refresh repeat is ok, so no response time was measured")
    else:
        verdict = "fail" if reasons else "pass"
    return {
        "name": NAME,
        "label": LABEL,
        "target_ms": target_ms,
        "p95_method": P95_METHOD,
        "refresh": {
            "count": len(refresh),
            "ok_count": len(ok_lines),
            "failures": failures,
            "failed_stopped_at_ms": [line.ms for line in refresh if not line.ok],
            "flagged": flagged,
            "ok": _stats([line.ms for line in ok_lines]),
            "ok_without_flagged": _stats([line.ms for line in ok_lines if not line.tick]),
        },
        "first_display": (
            {"ms": first[0].ms, "ok": first[0].ok, "n": len(first)}
            if first
            else {"ms": None, "ok": False, "n": 0}
        ),
        "verdict": verdict,
        "reasons": reasons,
    }


def _cell(value: float | None) -> str:
    return NOT_MEASURED if value is None else f"{value:.1f}"


def _markdown(summary: dict[str, Any], *, log_name: str) -> str:
    refresh = summary["refresh"]
    lines = [
        "# App timing on the emulator (E2E-1)",
        "",
        f"Figure: {NAME}.",
        f"Label: {LABEL}",
        f"Log: {log_name}. p95: {P95_METHOD}.",
        "",
        f"Refresh repeats found: {refresh['count']}; ok: {refresh['ok_count']}; "
        f"failed: {len(refresh['failures'])}. Only ok repeats enter the time figures.",
        "",
        "| Repeats | n | median ms | p95 ms | worst ms |",
        "|---|---|---|---|---|",
    ]
    for key, label in (
        ("ok", "ok refresh repeats"),
        ("ok_without_flagged", "ok, without tick-flagged"),
    ):
        item = refresh[key]
        lines.append(
            f"| {label} | {item['n']} | {_cell(item['median_ms'])} | {_cell(item['p95_ms'])} | "
            f"{_cell(item['worst_ms'])} |"
        )
    lines += [
        "",
        "Failed repeats (an error was shown, or the test gave up at its 30 s limit; their "
        f"times are not response times): {refresh['failures'] or 'none'}. "
        f"Tick-flagged repeats: {refresh['flagged'] or 'none'}.",
        "First display (tap on Skip for now to both cards shown): "
        f"{_cell(summary['first_display']['ms'])} ms, "
        f"ok {summary['first_display']['ok']}.",
        FIRST_DISPLAY_NOTE,
        "",
        f"Verdict against {summary['target_ms']:.0f} ms: {summary['verdict']}"
        + (f" ({'; '.join(summary['reasons'])})" if summary["reasons"] else "")
        + ".",
    ]
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.timing_summary",
        description="Summarise the P11TIMING lines of a flutter test log.",
    )
    parser.add_argument("--log", required=True, help="relative paths start at the project root")
    parser.add_argument("--output-root", default=str(DEFAULT_ROOT.relative_to(PROJECT_ROOT)))
    parser.add_argument("--expected", type=int, default=EXPECTED_REFRESHES)
    parser.add_argument("--stamp", default=None)
    return parser


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    return data.decode("utf-8", errors="replace")


def main(argv: Sequence[str] | None = None) -> int:
    """Read the log, write timing.json and timing.md."""
    args = build_parser().parse_args(argv)
    try:
        log = (PROJECT_ROOT / args.log).resolve()  # a relative path starts at the project root
        if not log.is_file():
            raise StartupRefused("--log: the file does not exist")
        stamp = args.stamp or readonly.utc_now().strftime("%Y%m%dT%H%M%SZ")
        folder = check_output_root(args.output_root, stamp)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    summary = summarise(parse_log(_read_text(log)), expected_refreshes=args.expected)
    summary["log"] = str(log)
    folder.mkdir(parents=True, exist_ok=True)
    write_bytes_atomically(
        folder / "timing.json",
        (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    write_bytes_atomically(
        folder / "timing.md", _markdown(summary, log_name=log.name).encode("utf-8")
    )
    print(f"written: {folder}")
    print(
        f"verdict {summary['verdict']}; refresh ok {summary['refresh']['ok']}; "
        f"failed repeats {len(summary['refresh']['failures'])}"
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
