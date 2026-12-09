"""Phase 11: the API timing helper and the app timing summary (contract 4.3). No database.

- app.evaluation.api_timing (E2E-2) makes GET calls only, to 127.0.0.1 only,
  on the allowed ports and the two allowed paths only, with no sign-in, no
  cookie and no token. Here it is pointed at a FAKE server inside this test
  process (127.0.0.1, a free port), never at port 8000.
- app.evaluation.timing_summary (E2E-1) reads the P11TIMING lines of a
  MADE-UP log and gives n, median, worst, p95, failures and the verdict.
- the new Dart test refuses every API_BASE_URL but http://10.0.2.2:8001 (a
  text check of the file).

Every log line, response and number here is MADE-UP, not a project result.
"""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.core.config import PROJECT_ROOT
from app.evaluation import api_timing, timing_summary

DART_TEST = PROJECT_ROOT / "frontend" / "flutter_app" / "integration_test" / "p11_timing_test.dart"


class FakeApi(BaseHTTPRequestHandler):
    """A MADE-UP API: 200 with a small JSON body on the two allowed paths, 404 elsewhere."""

    seen: list[dict[str, Any]] = []

    def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
        FakeApi.seen.append(
            {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}}
        )
        if self.path in api_timing.ALLOWED_PATHS:
            body = json.dumps({"madeup": True}).encode("utf-8")
            self.send_response(200)
        else:
            body = b"{}"
            self.send_response(404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """Silent: nothing is printed."""


@pytest.fixture
def fake_api() -> Iterator[int]:
    """A fake API on 127.0.0.1 and a free port; yields the port."""
    FakeApi.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeApi)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield int(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------------
# api_timing: what it refuses
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "host", "port", "path"),
    [
        ("POST", "127.0.0.1", 8000, "/api/v1/traffic/current"),
        ("PUT", "127.0.0.1", 8000, "/api/v1/traffic/current"),
        ("GET", "localhost", 8000, "/api/v1/traffic/current"),
        ("GET", "10.0.2.2", 8000, "/api/v1/traffic/current"),
        ("GET", "example.com", 8000, "/api/v1/traffic/current"),
        ("GET", "127.0.0.1", 5432, "/api/v1/traffic/current"),
        ("GET", "127.0.0.1", 8000, "/api/v1/auth/guest"),
        ("GET", "127.0.0.1", 8000, "/api/v1/traffic/current?x=1"),
        ("GET", "127.0.0.1", 8000, "/api/v1/users/me"),
    ],
)
def test_the_helper_refuses_anything_but_get_on_the_allowed_host_port_and_paths(
    method: str, host: str, port: int, path: str
) -> None:
    """4.3 E2E-2: GET only, 127.0.0.1 only, allowed ports and the two paths only."""
    with pytest.raises(api_timing.TimingRefused):
        api_timing.check_request(method, host, port, path)


def test_the_two_allowed_paths_on_port_8000_pass_the_check() -> None:
    """4.3 E2E-2: the real API is timed on its two read paths only."""
    for path in api_timing.ALLOWED_PATHS:
        api_timing.check_request("GET", "127.0.0.1", 8000, path)
    assert api_timing.ALLOWED_PATHS == ("/api/v1/traffic/current", "/api/v1/predictions/current")


def test_the_command_line_refuses_another_port(tmp_path: Path) -> None:
    """4.3 E2E-2: --port outside the allowed list is refused before any call (exit 2)."""
    with pytest.raises(SystemExit) as caught:
        api_timing.main(["--port", "5432", "--output-root", str(tmp_path)])
    assert caught.value.code == 2
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------
# api_timing: against the fake server
# ---------------------------------------------------------------------
def test_a_series_alternates_the_paths_and_sends_no_credentials(fake_api: int) -> None:
    """4.3 E2E-2: alternating calls, time to first byte <= total, no cookie or token sent."""
    calls = api_timing.run_series(
        "127.0.0.1",
        fake_api,
        repeats=3,
        pause_s=0.0,
        allowed_ports=(fake_api,),
        sleep=lambda _: None,
    )
    assert [call.path for call in calls] == list(api_timing.ALLOWED_PATHS) * 3
    assert all(call.status == 200 and call.error is None for call in calls)
    assert all(0 <= call.ttfb_ms <= call.total_ms for call in calls)
    assert all(call.bytes == len(json.dumps({"madeup": True})) for call in calls)
    for request in FakeApi.seen:
        assert "authorization" not in request["headers"]
        assert "cookie" not in request["headers"]


def test_the_call_summary_gives_median_worst_p95_and_non_200_counts() -> None:
    """4.3 E2E-2: per path n, median, worst, p95 (numpy default) and the non-200 count."""
    path = api_timing.ALLOWED_PATHS[0]
    calls = [
        api_timing.CallTiming(
            path=path, status=200, ttfb_ms=t, total_ms=t + 1.0, bytes=10, error=None
        )
        for t in (10.0, 20.0, 30.0)
    ] + [
        api_timing.CallTiming(path=path, status=503, ttfb_ms=5.0, total_ms=6.0, bytes=2, error=None)
    ]
    summary = api_timing.summarise_calls(calls)[path]
    totals = [11.0, 21.0, 31.0, 6.0]
    assert summary["n"] == 4
    assert summary["non_200"] == 1
    assert summary["total_ms"]["median"] == pytest.approx(float(np.median(totals)))
    assert summary["total_ms"]["worst"] == pytest.approx(31.0)
    assert summary["total_ms"]["p95"] == pytest.approx(float(np.percentile(totals, 95)))


# ---------------------------------------------------------------------
# timing_summary
# ---------------------------------------------------------------------
def madeup_log(
    refresh_ms: list[float], *, failed: set[int] = frozenset(), ticks: set[int] = frozenset()
) -> str:  # type: ignore[assignment]  # noqa: E501
    """A MADE-UP flutter test log with one first-display line and the refresh lines."""
    lines = [
        "I/flutter ( 1234): 00:05 +0: madeup start",
        "I/flutter ( 1234): P11TIMING kind=first i=0 ms=1500 ok=true tick=false",
    ]  # noqa: E501
    for index, value in enumerate(refresh_ms, start=1):
        ok = "false" if index in failed else "true"
        tick = "true" if index in ticks else "false"
        lines.append(
            f"I/flutter ( 1234): P11TIMING kind=refresh i={index} ms={value} ok={ok} tick={tick}"
        )
    lines.append("00:59 +1: All tests passed!")
    return "\n".join(lines) + "\n"


def test_the_summary_reads_only_the_p11timing_lines() -> None:
    """4.3 E2E-1: other lines of the log are ignored."""
    lines = timing_summary.parse_log(madeup_log([800.0, 900.0]))
    assert [(item.kind, item.index) for item in lines] == [
        ("first", 0),
        ("refresh", 1),
        ("refresh", 2),
    ]


def test_the_summary_gives_median_worst_and_p95_of_the_refreshes() -> None:
    """4.3 E2E-1: n, median, worst, p95 over the 20 refresh repeats; verdict pass."""
    values = [700.0 + 10 * index for index in range(20)]
    summary = timing_summary.summarise(
        timing_summary.parse_log(madeup_log(values)), expected_refreshes=20
    )
    refresh = summary["refresh"]["ok"]
    assert refresh["n"] == 20
    assert refresh["median_ms"] == pytest.approx(float(np.median(values)))
    assert refresh["worst_ms"] == pytest.approx(max(values))
    assert refresh["p95_ms"] == pytest.approx(float(np.percentile(values, 95)))
    assert summary["first_display"]["ms"] == pytest.approx(1500.0)
    assert summary["verdict"] == "pass"


def test_a_failed_repeat_is_counted_not_dropped_and_the_verdict_is_fail() -> None:
    """4.3 E2E-1: one failed repeat makes the verdict fail even when every ok repeat is fast."""
    values = [700.0] * 20
    summary = timing_summary.summarise(
        timing_summary.parse_log(madeup_log(values, failed={7})), expected_refreshes=20
    )
    assert summary["refresh"]["failures"] == [7]
    assert summary["refresh"]["count"] == 20
    assert summary["refresh"]["ok"]["worst_ms"] <= 5000
    assert summary["verdict"] == "fail"


def test_a_repeat_over_5000_ms_fails_the_verdict() -> None:
    """4.3 E2E-1: pass needs the worst repeat at most 5000 ms."""
    values = [700.0] * 19 + [5000.5]
    summary = timing_summary.summarise(
        timing_summary.parse_log(madeup_log(values)), expected_refreshes=20
    )
    assert summary["verdict"] == "fail"


def test_too_few_repeats_fail_the_verdict() -> None:
    """4.3 E2E-1: all 20 repeats must be there."""
    summary = timing_summary.summarise(
        timing_summary.parse_log(madeup_log([700.0] * 19)), expected_refreshes=20
    )
    assert summary["verdict"] == "fail"


def test_tick_flagged_repeats_are_reported_both_ways() -> None:
    """4.3 E2E-1: figures with and without the repeats flagged near a 60 s tick."""
    values = [1000.0] * 18 + [100.0, 100.0]
    summary = timing_summary.summarise(
        timing_summary.parse_log(madeup_log(values, ticks={19, 20})), expected_refreshes=20
    )
    assert summary["refresh"]["flagged"] == [19, 20]
    assert summary["refresh"]["ok"]["n"] == 20
    assert summary["refresh"]["ok_without_flagged"]["n"] == 18
    assert summary["refresh"]["ok_without_flagged"]["median_ms"] == pytest.approx(1000.0)


def test_time_outs_are_never_shown_as_response_times() -> None:
    """Fix step: 20 repeats that all stopped at the 30 s limit give "not measured", no median."""
    values = [30000.0 + index for index in range(20)]
    summary = timing_summary.summarise(
        timing_summary.parse_log(madeup_log(values, failed=set(range(1, 21)))),
        expected_refreshes=20,
    )
    assert summary["verdict"] == "not measured"
    assert summary["refresh"]["ok"]["n"] == 0
    assert summary["refresh"]["ok"]["median_ms"] is None
    assert summary["refresh"]["failures"] == list(range(1, 21))
    markdown = timing_summary._markdown(summary, log_name="madeup.log")
    assert "not measured" in markdown
    assert "30000" not in markdown and "30010" not in markdown


def test_the_time_figures_use_only_the_ok_repeats() -> None:
    """Fix step: a timed-out repeat is counted as failed, but its 30 s is not a response time."""
    values = [700.0] * 19 + [30001.0]
    summary = timing_summary.summarise(
        timing_summary.parse_log(madeup_log(values, failed={20})), expected_refreshes=20
    )
    assert summary["verdict"] == "fail"
    assert summary["refresh"]["ok"]["n"] == 19
    assert summary["refresh"]["ok"]["worst_ms"] == pytest.approx(700.0)
    assert summary["refresh"]["failures"] == [20]
    markdown = timing_summary._markdown(summary, log_name="madeup.log")
    assert "30001" not in markdown.split("Failed repeats")[0]


@pytest.mark.parametrize(
    "root",
    ["backend/storage/p11_madeup_never", "ml/data/raw/p11_madeup_never", ".", "ml/models/x"],
)
def test_both_timing_tools_refuse_forbidden_output_roots(root: str) -> None:
    """Fix step: the same refusals as readonly.check_output_dir, plus the project root itself."""
    from app.workers.startup import StartupRefused

    for module in (api_timing, timing_summary):
        with pytest.raises(StartupRefused):
            module.check_output_root(root, "madeup_stamp")
    assert not (PROJECT_ROOT / "backend" / "storage" / "p11_madeup_never").exists()
    assert not (PROJECT_ROOT / "ml" / "data" / "raw" / "p11_madeup_never").exists()


def test_api_timing_refuses_a_storage_root_before_any_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fix step: main stops with exit 2 before the first GET when --output-root is forbidden."""

    def no_call(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("no call may be made")

    monkeypatch.setattr(api_timing, "run_series", no_call)
    code = api_timing.main(["--output-root", "backend/storage/p11_madeup_never"])
    assert code == 2
    assert not (PROJECT_ROOT / "backend" / "storage" / "p11_madeup_never").exists()


def test_timing_summary_refuses_a_storage_root_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix step: main stops with exit 2 before reading the log when --output-root is forbidden."""

    def no_summary(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("nothing may be summarised")

    monkeypatch.setattr(timing_summary, "summarise", no_summary)
    log = tmp_path / "flutter_timing.log"
    log.write_text(madeup_log([700.0] * 20), encoding="utf-8")
    code = timing_summary.main(["--log", str(log), "--output-root", "ml/data/raw/p11_madeup_never"])
    assert code == 2
    assert not (PROJECT_ROOT / "ml" / "data" / "raw" / "p11_madeup_never").exists()


def test_the_summary_command_writes_json_and_markdown(tmp_path: Path) -> None:
    """4.3 E2E-1: timing.json and timing.md in <output-root>/<stamp>/."""
    log = tmp_path / "flutter_timing.log"
    log.write_text(madeup_log([700.0] * 20), encoding="utf-8")
    root = tmp_path / "e2e_timing"
    code = timing_summary.main(["--log", str(log), "--output-root", str(root), "--stamp", "madeup"])
    assert code == 0
    assert sorted(path.name for path in (root / "madeup").iterdir()) == ["timing.json", "timing.md"]


# ---------------------------------------------------------------------
# The Dart timing test (text check)
# ---------------------------------------------------------------------
def test_the_dart_timing_test_accepts_only_the_demonstration_api_on_8001() -> None:
    """4.3 E2E-1: p11_timing_test.dart refuses every API_BASE_URL but http://10.0.2.2:8001."""
    source = DART_TEST.read_text(encoding="utf-8")
    code_lines = [line for line in source.splitlines() if not line.strip().startswith("//")]
    code = "\n".join(code_lines)
    assert "const String _requiredBaseUrl = 'http://10.0.2.2:8001';" in code
    assert "kApiBaseUrlDefine != _requiredBaseUrl" in code
    assert "origin.port != 8001" in code
    for forbidden in (":8000", ":8011", "pumpAndSettle("):
        assert forbidden not in code
    assert "P11TIMING kind=" in code


def test_the_markdown_says_that_a_first_display_after_9_december_is_not_comparable() -> None:
    """Changes after review (9 December 2026): since the UI simplification the first-display
    interval passes through the new Home and the tap on "All checkpoints". timing.md says
    next to the figure that it is not comparable with earlier Phase 11 figures."""
    summary = timing_summary.summarise(
        timing_summary.parse_log(madeup_log([700.0] * 20)), expected_refreshes=20
    )
    markdown = timing_summary._markdown(summary, log_name="madeup.log")
    lines = markdown.splitlines()
    figure_at = next(index for index, line in enumerate(lines) if line.startswith("First display"))
    note = lines[figure_at + 1]
    assert note == timing_summary.FIRST_DISPLAY_NOTE
    assert "9 December 2026" in note
    assert 'the new Home and the tap on "All checkpoints"' in note
    assert "not comparable with the first-display figures of earlier Phase 11 runs" in note
