"""API response time from this PC, no app (Phase 11 contract 4.3, figure E2E-2).

    python -m app.evaluation.api_timing [--port 8000] [--repeats 30] [--pause 2]
        [--output-root ml/evaluation/results/phase11/api_timing]

It makes GET calls only, to 127.0.0.1 only, on an allowed port only, and on
the two read paths of the Home screen only:

    /api/v1/traffic/current      /api/v1/predictions/current

It sends no sign-in, no cookie and no token, so it creates no account and
writes nothing to any database. The two paths are called in turn, --repeats
times each, with --pause seconds between calls. For each call it records
the time to the first byte (the response headers have arrived) and the total
time (the whole body has been read), both with time.perf_counter, and the
status code and the number of bytes. The response body itself is not kept.

The figure is named "server and loopback time of the real API on this PC,
collector running. No phone network, no app, no drawing on screen."

Output: <output-root>/<stamp>/api_timing.json and api_timing.md.
Exit codes: 0 done, 2 refused (nothing written), 1 error.
This module is never imported by the API or the collector (check S-20).
"""

import argparse
import http.client
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Final

import numpy as np

from app.core.config import PROJECT_ROOT
from app.dataset.build import write_bytes_atomically
from app.evaluation import readonly
from app.evaluation.readonly import check_output_root
from app.workers.startup import EXIT_ERROR, EXIT_OK, StartupRefused, report_refusal

ALLOWED_HOST: Final[str] = "127.0.0.1"
ALLOWED_PORTS: Final[tuple[int, ...]] = (8000, 8001, 8011)
ALLOWED_PATHS: Final[tuple[str, ...]] = ("/api/v1/traffic/current", "/api/v1/predictions/current")
ALLOWED_METHOD: Final[str] = "GET"
DEFAULT_ROOT: Final[Path] = (
    PROJECT_ROOT / "ml" / "evaluation" / "results" / "phase11" / "api_timing"
)
NAME: Final[str] = (
    "server and loopback time of the real API on this PC, collector running. No phone network, "
    "no app, no drawing on screen."
)
P95_METHOD: Final[str] = "numpy.percentile(x, 95), default linear method"
TIMEOUT_SECONDS: Final[float] = 30.0


class TimingRefused(ValueError):
    """A request the timing helper never makes."""


@dataclass(frozen=True)
class CallTiming:
    """One timed GET."""

    path: str
    status: int | None
    ttfb_ms: float
    total_ms: float
    bytes: int
    error: str | None


def check_request(
    method: str, host: str, port: int, path: str, *, allowed_ports: Sequence[int] = ALLOWED_PORTS
) -> None:
    """Refuse anything but GET on 127.0.0.1, an allowed port and the two allowed paths."""
    if method != ALLOWED_METHOD:
        raise TimingRefused("only GET is allowed")
    if host != ALLOWED_HOST:
        raise TimingRefused("only 127.0.0.1 is allowed")
    if isinstance(port, bool) or port not in tuple(allowed_ports):
        raise TimingRefused("this port is not allowed")
    if path not in ALLOWED_PATHS:
        raise TimingRefused(
            "only /api/v1/traffic/current and /api/v1/predictions/current are allowed"
        )


def time_get(
    host: str,
    port: int,
    path: str,
    *,
    allowed_ports: Sequence[int] = ALLOWED_PORTS,
    timeout: float = TIMEOUT_SECONDS,
) -> CallTiming:
    """One GET on a new connection: time to first byte and total time in milliseconds."""
    check_request(ALLOWED_METHOD, host, port, path, allowed_ports=allowed_ports)
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    started = time.perf_counter()
    first_byte = started
    try:
        connection.request(
            ALLOWED_METHOD,
            path,
            headers={"Accept": "application/json", "User-Agent": "phase11-api-timing"},
        )
        response = connection.getresponse()
        first_byte = time.perf_counter()
        body = response.read()
        finished = time.perf_counter()
        return CallTiming(
            path=path,
            status=int(response.status),
            ttfb_ms=(first_byte - started) * 1000.0,
            total_ms=(finished - started) * 1000.0,
            bytes=len(body),
            error=None,
        )
    except OSError as error:
        finished = time.perf_counter()
        return CallTiming(
            path=path,
            status=None,
            ttfb_ms=(first_byte - started) * 1000.0,
            total_ms=(finished - started) * 1000.0,
            bytes=0,
            error=type(error).__name__,
        )
    finally:
        connection.close()


def run_series(
    host: str,
    port: int,
    *,
    repeats: int,
    pause_s: float,
    allowed_ports: Sequence[int] = ALLOWED_PORTS,
    sleep: Callable[[float], None] = time.sleep,
) -> list[CallTiming]:
    """repeats calls to each path, in turn, with pause_s between calls."""
    for path in ALLOWED_PATHS:
        check_request(ALLOWED_METHOD, host, port, path, allowed_ports=allowed_ports)
    calls: list[CallTiming] = []
    for index in range(repeats):
        for path in ALLOWED_PATHS:
            if calls:
                sleep(pause_s)
            calls.append(time_get(host, port, path, allowed_ports=allowed_ports))
        del index
    return calls


def _stats(values: Sequence[float]) -> dict[str, float | None]:
    if not values:
        return {"median": None, "worst": None, "p95": None}
    array = np.asarray(values, dtype=np.float64)
    return {
        "median": float(np.median(array)),
        "worst": float(array.max()),
        "p95": float(np.percentile(array, 95)),
    }


def summarise_calls(calls: Sequence[CallTiming]) -> dict[str, dict[str, Any]]:
    """Per path: n, non-200 count, errors, and median, worst and p95 of both times."""
    answer: dict[str, dict[str, Any]] = {}
    for path in ALLOWED_PATHS:
        mine = [call for call in calls if call.path == path]
        if not mine:
            continue
        answer[path] = {
            "n": len(mine),
            "non_200": sum(1 for call in mine if call.status != 200),
            "errors": sum(1 for call in mine if call.error is not None),
            "ttfb_ms": _stats([call.ttfb_ms for call in mine]),
            "total_ms": _stats([call.total_ms for call in mine]),
            "bytes_median": float(np.median([call.bytes for call in mine])),
        }
    return answer


def _markdown(info: dict[str, Any]) -> str:
    lines = [
        "# API response time (E2E-2)",
        "",
        f"Name: {NAME}",
        f"Host 127.0.0.1, port {info['port']}, GET only, no sign-in. "
        f"{info['repeats']} calls per path, "
        f"in turn, {info['pause_s']} s between calls. Started {info['started_at']}, finished "
        f"{info['finished_at']}.",
        f"p95: {P95_METHOD}.",
        "",
        "| Path | n | non-200 | total median ms | total p95 ms | total worst ms "
        "| first byte median ms |",
        "|---|---|---|---|---|---|---|",
    ]
    for path, item in info["summary"].items():
        total = item["total_ms"]
        lines.append(
            f"| {path} | {item['n']} | {item['non_200']} | {_cell(total['median'])} | "
            f"{_cell(total['p95'])} | {_cell(total['worst'])} | "
            f"{_cell(item['ttfb_ms']['median'])} |"
        )
    return "\n".join(lines) + "\n"


def _cell(value: float | None) -> str:
    return "undefined" if value is None else f"{value:.1f}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.api_timing",
        description="Time GET calls to the two Home read paths on 127.0.0.1 (no sign-in).",
    )
    parser.add_argument("--port", type=int, choices=ALLOWED_PORTS, default=8000)
    parser.add_argument("--repeats", type=int, default=30)
    parser.add_argument("--pause", type=float, default=2.0)
    parser.add_argument("--output-root", default=str(DEFAULT_ROOT.relative_to(PROJECT_ROOT)))
    parser.add_argument(
        "--stamp", default=None, help="the output sub-folder name (default: start time)"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the series and write api_timing.json and api_timing.md."""
    args = build_parser().parse_args(argv)
    try:
        if args.repeats < 1 or args.pause < 0:
            raise StartupRefused("--repeats must be at least 1 and --pause not negative")
        started = readonly.utc_now()
        stamp = args.stamp or started.strftime("%Y%m%dT%H%M%SZ")
        folder = check_output_root(args.output_root, stamp)
        calls = run_series(ALLOWED_HOST, args.port, repeats=args.repeats, pause_s=args.pause)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except TimingRefused as refusal:
        print(f"refused: {refusal}", flush=True)
        return 2
    except KeyboardInterrupt:
        return EXIT_ERROR
    info = {
        "name": NAME,
        "host": ALLOWED_HOST,
        "port": args.port,
        "repeats": args.repeats,
        "pause_s": args.pause,
        "started_at": readonly.iso(started),
        "finished_at": readonly.iso(readonly.utc_now()),
        "p95_method": P95_METHOD,
        "summary": summarise_calls(calls),
        "calls": [asdict(call) for call in calls],
    }
    folder.mkdir(parents=True, exist_ok=True)
    write_bytes_atomically(
        folder / "api_timing.json",
        (json.dumps(info, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    write_bytes_atomically(folder / "api_timing.md", _markdown(info).encode("utf-8"))
    print(f"written: {folder}")
    for path, item in info["summary"].items():
        print(f"{path}: n {item['n']}, non-200 {item['non_200']}, total ms {item['total_ms']}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
