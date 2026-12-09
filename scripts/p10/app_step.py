"""The emulator part of a Phase 10 run: steps 12 and 13 in the app (E10-12, E10-13).

With "-Emulator <serial>" the helper runs the app's integration test on a
BOOTED Android emulator against the test-mode API. This file holds:

- the checks of the emulator before a run (G10-9): the serial, its state, its
  clock, the free memory of the PC;
- the start of "flutter test" with its output in a FILE (never a pipe, ST10-10)
  and the reading of the marker lines the test prints (rule MK10);
- the screenshots: on each "P10-MARK shot <name>" line one picture is taken
  with "adb exec-out screencap -p";
- rule HM10: the lines the page "All checkpoints" showed are compared with
  what the API returned: the measured level, the vehicle count and its time, the detector
  line, the forecast step, its class, its confidence, its "For" time and the
  time the forecast was made. The app must show the API's values and nothing
  else: a line with a figure that the API did not give fails, and in a
  test-mode run a waiting time on screen fails (the forecaster is trained on
  a MADE-UP dataset without labels).

Since the UI simplification of 9 December 2026 the four checkpoint cards are on
the page "All checkpoints", one tap from Home. The integration test prints its
markers and takes its first picture there. The marker names ("home",
"hometext"), the picture name (01_home), the folder RUN/samples_home and the
function names in this file keep the word "home", because the integration
test, the tests of this helper and earlier records use them; the WORDS this
file writes into the record name the page that was really compared. The new Home
(the journey cards, the total and the chart) is not compared in step 12.

The helper never starts or stops the emulator and never taps anything: the
integration test drives the app. Everything it types is MADE-UP test data.
"""

import json
import os
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

from p10 import guard, steps

APP_ID: Final[str] = "fyp.causeway.causeway_traffic"
MARK: Final[str] = "P10-MARK "
E2E_TEST: Final[str] = "integration_test/p10_e2e_test.dart"
CLOSED_TEST: Final[str] = "integration_test/p10_closed_test.dart"
ALL_PASSED: Final[str] = "All tests passed!"

# The screen step 12 compares with the API and shows in its first picture.
COMPARED_PAGE: Final[str] = "All checkpoints"
COMPARED_SCREEN: Final[str] = f"the page {COMPARED_PAGE} (opened from Home)"
# Said in the record next to the first picture, whose file name keeps "home".
HOME_SHOT_NOTE: Final[str] = (
    f"the picture 01_home shows the page {COMPARED_PAGE}, one tap from Home; the new Home "
    "screen (the journey cards, the total and the chart) is not compared in this step"
)

# The fixed shot names and their numbers in the file name (rule MK10).
SHOT_NUMBERS: Final[dict[str, int]] = {
    "home": 1,
    "settings": 2,
    "report_form": 3,
    "madeup_report_filled": 4,
    "madeup_report_stored": 5,
    "madeup_report_refused_entry_closed": 6,
    # Added by the integration step: the checkpoint detail screen of
    # WOODLANDS, taken in step 12 after the picture "home" (the page "All
    # checkpoints"). It has the last
    # number so that the six names above keep theirs.
    "checkpoint_detail": 7,
}
# The pictures step 12 needs (E10-12), in the order the test takes them. The
# "settings" marker is printed only after the test has seen "Server mode: test".
STEP12_SHOTS: Final[tuple[str, ...]] = ("home", "checkpoint_detail", "settings")
REPORT_SHOTS: Final[tuple[str, ...]] = (
    "report_form",
    "madeup_report_filled",
    "madeup_report_stored",
)

PNG_SIGNATURE: Final[bytes] = b"\x89PNG\r\n\x1a\n"
PNG_MIN_BYTES: Final[int] = 10_000
# G10-9, changed by the integration step. The starting value was a refusal below
# 3 GB. On the development PC (15.7 GB, shared with the owner's collector,
# detector, API, Docker and a browser) the booted emulator alone takes about
# 3 GB, and Windows then reports only 0.4 to 0.9 GB as "available" although it
# can still take memory back from idle programs. So: below 3 GB the helper
# WARNS loudly and writes the value into the record (a slow run can then be
# explained), and it refuses only below 0.25 GB.
LOW_MEMORY_WARNING_BYTES: Final[int] = 3 * 1024**3  # 3 GB: a warning
MIN_FREE_MEMORY_BYTES: Final[int] = 256 * 1024**2  # 0.25 GB: a refusal (rehearsal)
# A FULL run also starts a worker with the detector, trains the made-up
# forecaster and builds the app, next to the owner's real collector, detector,
# forecast job and API. Below this floor it is refused, so that the owner's
# real run keeps room (a starting value; added by the fix step after review).
MIN_FREE_MEMORY_FULL_RUN_BYTES: Final[int] = 1024**3  # 1 GB: a refusal (full run)
# Gradle is run WITHOUT its daemon by every flutter command of the helper: the
# build process ends with the build instead of keeping 2 to 3 GB of memory
# while the test worker and the emulator need it (and after the run).
GRADLE_NO_DAEMON: Final[str] = "-Dorg.gradle.daemon=false"
CLOCK_LIMIT_SECONDS: Final[int] = 60

TIMEOUT_ADB: Final[float] = 30
TIMEOUT_GRADLE: Final[float] = 900
# 600 s was the starting value. Without a Gradle daemon the Gradle task alone took
# 271 s on the shared development PC (rehearsal of 24 November 2026), so 900 s.
TIMEOUT_FLUTTER_TEST: Final[float] = 900

STALE_REASON: Final[str] = "the data went stale before the app showed it: nothing to compare"
WAIT_ON_SCREEN_REASON: Final[str] = "a waiting time is on screen in a test-mode run"
NULL_WAIT_START: Final[str] = "Waiting time: not enough measured data yet"

_MONTHS: Final[tuple[str, ...]] = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)  # fmt: skip
# The lines of a section of "All checkpoints" (marker name: home) that are
# compared with the API, by their
# beginning. Together they are every line that carries a value of the API.
_COMPARED_STARTS: Final[tuple[str, ...]] = (
    "Congestion: ",
    "Vehicles: ",
    "Observed: ",
    "Detector: ",
    "Confidence: ",
    "For: ",
    "Forecast made: ",
)
# The fixed sentence under a camera count (it carries no value of the API).
COUNTS_CONFIDENCE: Final[str] = "Confidence: not rated for camera counts."
# How the app writes the API's codes (lib/core/labels.dart: levelLabel,
# confidenceLabel, horizonLabel). An unknown code is shown as it is.
_LEVEL_LABELS: Final[dict[str, str]] = {
    "LOW": "Low",
    "MODERATE": "Moderate",
    "HIGH": "Heavy",
    "SEVERE": "Severe",
}
_CONFIDENCE_LABELS: Final[dict[str, str]] = {
    "HIGH": "High",
    "MEDIUM": "Medium",
    "LOW": "Low",
    "UNAVAILABLE": "Unavailable",
}
FIGURE_REASON: Final[str] = "a line with a figure is on screen that the API did not give"


# ---------------------------------------------------------------------
# Rule MK10: the marker lines
# ---------------------------------------------------------------------
@dataclass
class Markers:
    """What the marker lines of one test output said."""

    home: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    shots: list[str] = field(default_factory=list)
    report: dict[str, Any] | None = None
    closed: dict[str, Any] | None = None
    broken: list[str] = field(default_factory=list)
    any_marker: bool = False

    def home_complete(self) -> bool:
        """The four home lines (WOODLANDS and TUAS, two directions each) were printed."""
        return all(pair in self.home for pair in steps.CAMERA_PAIRS)


def parse_markers(output: str) -> Markers:
    """Read the P10-MARK lines among all other output of "flutter test".

    A hometext line carries ONE text of a section of the page "All
    checkpoints" (the marker names keep "home") as a JSON string; the
    closing home line carries how many were printed. A home line whose number
    differs from the lines received is a broken marker.
    """
    result = Markers()
    pending: dict[tuple[str, str], list[str]] = {}
    for raw in output.splitlines():
        at = raw.find(MARK)
        if at < 0:
            continue
        result.any_marker = True
        line = raw[at + len(MARK) :].strip()
        kind, _, rest = line.partition(" ")
        try:
            if kind == "hometext":
                code, direction, _number, text = rest.split(" ", 3)
                value = json.loads(text)
                if not isinstance(value, str):
                    raise ValueError("not a JSON string")
                pending.setdefault((code, direction), []).append(value)
            elif kind == "home":
                code, direction, count = rest.split(" ")
                texts = pending.pop((code, direction), [])
                if len(texts) != int(count):
                    raise ValueError("the number of hometext lines differs")
                result.home[(code, direction)] = texts
            elif kind == "shot":
                name = rest.strip()
                if name not in SHOT_NUMBERS:
                    raise ValueError("unknown shot name")
                if name not in result.shots:
                    result.shots.append(name)
            elif kind in ("report", "closed"):
                value = json.loads(rest)
                if not isinstance(value, dict):
                    raise ValueError("not a JSON object")
                if kind == "report":
                    result.report = value
                else:
                    result.closed = value
            else:
                raise ValueError("unknown marker kind")
        except (ValueError, TypeError):
            result.broken.append(line[:120])
    for code, direction in pending:
        result.broken.append(f"hometext lines of {code} {direction} without a home line")
    return result


# ---------------------------------------------------------------------
# Rule HM10: the page "All checkpoints" equals the API
# ---------------------------------------------------------------------
def format_sg(utc_text: str | None) -> str | None:
    """A UTC time as the app's formatSg writes it: "25 Nov 2026, 00:20 SGT"."""
    moment = steps.parse_utc(utc_text)
    if moment is None:
        return None
    local = moment + timedelta(hours=8)
    return (
        f"{local.day} {_MONTHS[local.month - 1]} {local.year}, "
        f"{local.hour:02d}:{local.minute:02d} SGT"
    )


def _directions(body: Any) -> dict[tuple[str, str], dict[str, Any]]:
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for checkpoint in (body or {}).get("checkpoints", []) if isinstance(body, dict) else []:
        for direction in checkpoint.get("directions", []):
            found[(checkpoint.get("checkpoint_code"), direction.get("direction"))] = direction
    return found


def horizon_label(minutes: Any) -> str:
    """The app's name of a forecast step (lib/core/labels.dart, horizonLabel)."""
    return "Latest observation" if minutes == 0 else f"{minutes}-minute forecast"


def shown_horizon(horizons: Any) -> dict[str, Any] | None:
    """The ONE step the card shows: 30 minutes, else the first forecast, else the first."""
    steps_given = [item for item in (horizons or []) if isinstance(item, dict)]
    for item in steps_given:
        if item.get("horizon_minutes") == 30:
            return item
    for item in steps_given:
        if not item.get("is_observation"):
            return item
    return steps_given[0] if steps_given else None


def expected_home_lines(traffic: Any, predictions: Any) -> dict[tuple[str, str], list[str]]:
    """The value lines the app must show for the four camera pairs, IN ORDER, from ONE snapshot.

    This mirrors the checkpoint card of the page "All checkpoints"
    (lib/features/home/checkpoint_summary_card.dart; before 9 December 2026 it
    was on Home) for a checkpoint with cameras: "Measured now" (level, vehicles, time, the
    fixed sentence about confidence, the detector line), then "Forecast" (the
    name of the step, its class, its confidence, its "For" time, the time the
    forecast was made). A value the API did not give has no line here.
    """
    traffic_by_pair = _directions(traffic)
    predictions_by_pair = _directions(predictions)
    expected: dict[tuple[str, str], list[str]] = {}
    for pair in steps.CAMERA_PAIRS:
        lines: list[str] = []
        block = traffic_by_pair.get(pair, {})
        level = block.get("congestion_level")
        if level is not None:
            lines.append(f"Congestion: {_LEVEL_LABELS.get(level, level)}")
        counts = block.get("counts")
        has_count = isinstance(counts, dict) and counts.get("total") is not None
        if has_count:
            if block.get("counts_are_lower_bound") is True:
                lines.append(f"Vehicles: at least {counts['total']}")
            else:
                lines.append(f"Vehicles: {counts['total']}")
        observed = format_sg(block.get("observed_to"))
        if observed is not None:
            lines.append(f"Observed: {observed}")
        if has_count or level is not None:
            lines.append(COUNTS_CONFIDENCE)
            status = block.get("detector_status")
            if status is None:
                lines.append("Detector: not named in this answer.")
            else:
                accuracy = block.get("detector_accuracy")
                lines.append(
                    f"Detector: {status}; accuracy: "
                    f"{accuracy if accuracy is not None else 'not given'}."
                )
        forecast = predictions_by_pair.get(pair, {})
        made = format_sg(forecast.get("generated_at"))
        step = shown_horizon(forecast.get("horizons"))
        if forecast.get("status") == "ok" and step is not None:
            lines.append(horizon_label(step.get("horizon_minutes")))
            step_level = step.get("congestion_level")
            if step_level is not None:
                lines.append(f"Congestion: {_LEVEL_LABELS.get(step_level, step_level)}")
            confidence = step.get("confidence_level")
            lines.append(f"Confidence: {_CONFIDENCE_LABELS.get(confidence, confidence)}")
            target = format_sg(step.get("target_time"))
            if target is not None:
                lines.append(f"For: {target}")
            if made is not None:
                lines.append(f"Forecast made: {made}")
        expected[pair] = lines
    return expected


def _is_value_line(text: str, step_labels: set[str]) -> bool:
    """Is this printed text one of the lines that carry a value of the API?"""
    return text.startswith(_COMPARED_STARTS) or text in step_labels


def home_problem(
    printed: Mapping[tuple[str, str], Sequence[str]], traffic: Any, predictions: Any
) -> str | None:
    """Compare the printed texts with ONE snapshot. None when all four rules hold.

    The texts are those of the page "All checkpoints" (the "hometext" markers).
    """
    expected = expected_home_lines(traffic, predictions)
    # 1. Something to compare.
    has_vehicles = any(
        any(line.startswith("Vehicles: ") for line in lines) for lines in expected.values()
    )
    all_forecasts = all(
        any(line.startswith("Forecast made: ") for line in lines) for lines in expected.values()
    )
    if not has_vehicles or not all_forecasts:
        return STALE_REASON
    for pair in steps.CAMERA_PAIRS:
        texts = [str(text) for text in printed.get(pair, [])]
        where = f"{pair[0]} {pair[1]}"
        # 3. Nothing is marked old.
        if any(text.endswith("(old data)") for text in texts):
            return f"{where}: a line on screen is marked (old data)"
        # 4. No waiting time in a test-mode run.
        for text in texts:
            if text.startswith("Waiting time: ") and text[len("Waiting time: ") :][:1].isdigit():
                return WAIT_ON_SCREEN_REASON
        # 2. The same value lines in the same order: nothing missing, nothing
        #    extra, nothing changed (the level, the count, the times, the
        #    detector line, the forecast step, its class and its confidence).
        step_labels = {line for line in expected[pair] if line.endswith(" forecast")}
        step_labels.add("Latest observation")
        shown = [text for text in texts if _is_value_line(text, step_labels)]
        if shown != expected[pair]:
            # Counted, not only looked up: "Congestion: ..." stands twice in a section.
            missing = list((Counter(expected[pair]) - Counter(shown)).elements())
            extra = list((Counter(shown) - Counter(expected[pair])).elements())
            if not missing and not extra:
                return f"{where}: the lines on screen are not in the order of the API's values"
            return f"{where}: missing on screen {missing}; on screen but not in the API {extra}"
        # 5. No other line with a figure: the app never shows a number the
        #    comparison above did not cover.
        for text in texts:
            if text not in shown and any(character.isdigit() for character in text):
                return f"{where}: {FIGURE_REASON}: '{text[:80]}'"
        if not any(text.startswith(NULL_WAIT_START) for text in texts):
            return f"{where}: the sentence '{NULL_WAIT_START}' is not on screen"
    return None


def compare_home(
    printed: Mapping[tuple[str, str], Sequence[str]], snapshots: Sequence[tuple[Any, Any]]
) -> tuple[bool, str]:
    """HM10 passes when the rules hold for ONE of the snapshots (traffic, predictions)."""
    reasons = []
    for index, (traffic, predictions) in enumerate(snapshots, start=1):
        problem = home_problem(printed, traffic, predictions)
        if problem is None:
            return True, (
                f"The page {COMPARED_PAGE} (opened from Home) equals the API "
                f"(snapshot {index} of {len(snapshots)}): per direction the "
                "measured level, the vehicle count, its time, the detector line, the forecast "
                "step, its class, its confidence, its For time and the time the forecast was "
                "made are the API's values, in the same order; no other line holds a figure; "
                "no waiting time is shown"
            )
        reasons.append(problem)
    if WAIT_ON_SCREEN_REASON in reasons:
        return False, WAIT_ON_SCREEN_REASON
    return False, reasons[-1] if reasons else STALE_REASON


# ---------------------------------------------------------------------
# Screenshots
# ---------------------------------------------------------------------
def png_problem(path: Path) -> str | None:
    """None for a PNG file larger than 10 kB; else what is wrong with it."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(len(PNG_SIGNATURE))
        size = Path(path).stat().st_size
    except OSError:
        return "the file is missing"
    if head != PNG_SIGNATURE:
        return "the file does not begin with the PNG signature"
    if size <= PNG_MIN_BYTES:
        return f"the file has only {size} bytes"
    return None


def shot_file_name(run_name: str, name: str) -> str:
    """test_mode_p10_<RunName>_<NN>_<name>.png"""
    return f"test_mode_p10_{run_name}_{SHOT_NUMBERS[name]:02d}_{name}.png"


def adb_path(environ: Mapping[str, str]) -> str:
    """adb by its full path (it is not on PATH on the development PC)."""
    return str(
        Path(environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe"
    )


def flutter_environment(tools: Any) -> dict[str, str]:
    """The test environment of a flutter command: the same, plus "no Gradle daemon".

    An option the parent already has in GRADLE_OPTS is kept.
    """
    environment = dict(tools.environment())
    present = environment.get("GRADLE_OPTS", "")
    if GRADLE_NO_DAEMON not in present:
        environment["GRADLE_OPTS"] = f"{present} {GRADLE_NO_DAEMON}".strip()
    return environment


def flutter_command(*arguments: str) -> list[str]:
    """flutter is a batch file on Windows, so it is started through cmd."""
    if os.name == "nt":
        return ["cmd", "/c", "flutter", *arguments]
    return ["flutter", *arguments]


# ---------------------------------------------------------------------
# G10-9: the emulator before a run
# ---------------------------------------------------------------------
def emulator_refusal(
    *,
    serial: str,
    run: Callable[..., Any],
    environment: Mapping[str, str],
    cwd: Path,
    now_epoch: float,
    available_memory: int,
    full_run: bool = True,
) -> str | None:
    """None when the emulator may be used, else the reason for the refusal (exit code 2).

    full_run False is the app rehearsal (no worker, no training): its memory
    floor is the small one.
    """
    if not guard.valid_emulator_serial(serial):
        return "the -Emulator value is not an emulator serial (emulator-<number>)"
    adb = adb_path(environment)
    state = run([adb, "-s", serial, "get-state"], env=environment, cwd=cwd, timeout=TIMEOUT_ADB)
    if state.timed_out or state.returncode != 0 or state.output.strip() != "device":
        return f"adb does not report the emulator {serial} as a booted device"
    clock = run(
        [adb, "-s", serial, "shell", "date", "-u", "+%s"],
        env=environment,
        cwd=cwd,
        timeout=TIMEOUT_ADB,
    )
    try:
        emulator_epoch = int(clock.output.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return "the clock of the emulator could not be read"
    if abs(emulator_epoch - now_epoch) > CLOCK_LIMIT_SECONDS:
        return (
            "the clock of the emulator differs from the PC by more than 60 s (start it with a "
            "cold boot; the helper never sets a clock)"
        )
    if available_memory < MIN_FREE_MEMORY_BYTES:
        return (
            f"less than 0.25 GB of physical memory is free ({available_memory // 2**20} MB): "
            "close other programs first"
        )
    if full_run and available_memory < MIN_FREE_MEMORY_FULL_RUN_BYTES:
        return (
            f"less than 1 GB of physical memory is free ({available_memory // 2**20} MB). A "
            "full run starts a worker with the detector, trains the made-up forecaster and "
            "builds the app next to the real collector, detector and forecast job: close other "
            "programs (a browser) first, or wait a few minutes after the emulator has booted"
        )
    return None


# ---------------------------------------------------------------------
# Running an integration test
# ---------------------------------------------------------------------
@dataclass
class AppRun:
    """What one "flutter test integration_test/..." run gave."""

    exit_code: int | None = None
    timed_out: bool = False
    output: str = ""
    markers: Markers = field(default_factory=Markers)
    shots: dict[str, Path] = field(default_factory=dict)
    snapshots: list[tuple[Any, Any]] = field(default_factory=list)
    attempts: int = 0
    log_files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def all_passed(self) -> bool:
        """The process exited 0 and printed "All tests passed!"."""
        return self.exit_code == 0 and ALL_PASSED in self.output

    def shot_valid(self, name: str) -> bool:
        """Was this screenshot taken, and is it a valid PNG file?"""
        return name in self.shots and png_problem(self.shots[name]) is None


def warm_gradle(tools: Any, rows: list[dict[str, Any]]) -> bool:
    """PR10-6: build the debug APK once BEFORE the worker starts (one Gradle build at a time)."""
    command = flutter_command(
        "build",
        "apk",
        "--debug",
        "--target-platform",
        "android-x64",
        f"--dart-define=API_BASE_URL={guard.API_BASE_FROM_EMULATOR}",
    )
    environment = flutter_environment(tools)
    done = tools.run(
        command,
        env=environment,
        cwd=guard.APP_DIR,
        timeout=TIMEOUT_GRADLE,
        output_file=tools.log_path("prep_6_gradle_warm_up.log"),
    )
    rows.append(
        {
            "what": "PR10-6 Gradle build warmed (debug APK for the emulator)",
            "command": " ".join(command[2:] if command[0] == "cmd" else command),
            "exit_code": "time-out" if done.timed_out else done.returncode,
            "seconds": done.seconds,
        }
    )
    return not done.timed_out and done.returncode == 0


def run_integration_test(
    tools: Any,
    *,
    serial: str,
    test_file: str,
    run_name: str,
    tag: str,
    on_home: Callable[[], tuple[Any, Any]] | None = None,
    timeout: float = TIMEOUT_FLUTTER_TEST,
    retries: int = 1,
) -> AppRun:
    """Run one integration test on the emulator and follow its marker lines.

    The output goes to a file in RUN/logs and is read again every second.
    On each "shot" marker a screenshot is taken (the test keeps that screen
    for 6 s). Right after the four "home" markers on_home() is called once: it
    reads the two API answers the texts of "All checkpoints" are compared with (HM10).
    One retry, only when the test body never started (no marker was printed).
    """
    result = AppRun()
    environment = flutter_environment(tools)
    adb = adb_path(environment)
    command = flutter_command(
        "test",
        test_file,
        "-d",
        serial,
        f"--dart-define=API_BASE_URL={guard.API_BASE_FROM_EMULATOR}",
        "--reporter",
        "expanded",
    )
    shots_dir = tools.run_dir / "screenshots"
    shots_dir.mkdir(parents=True, exist_ok=True)
    while result.attempts <= retries:
        result.attempts += 1
        log_file = tools.log_path(f"flutter_{tag}_{result.attempts}.log")
        result.log_files.append(log_file.name)
        entry, handle = tools.book.start_plain(
            f"flutter_{tag}_{result.attempts}",
            command,
            env=environment,
            cwd=guard.APP_DIR,
            log_file=log_file,
        )
        started = tools.monotonic()
        result.timed_out = False
        home_seen = False
        how = "ended by itself"
        try:
            while True:
                finished = handle.poll() is not None
                try:
                    result.output = log_file.read_bytes().decode("utf-8", errors="replace")
                except OSError:
                    result.output = ""
                result.markers = parse_markers(result.output)
                for name in result.markers.shots:
                    if name in result.shots:
                        continue
                    target = shots_dir / shot_file_name(run_name, name)
                    tools.run(
                        [adb, "-s", serial, "exec-out", "screencap", "-p"],
                        env=environment,
                        cwd=tools.run_dir,
                        timeout=TIMEOUT_ADB,
                        output_file=target,
                        binary_output=True,
                    )
                    result.shots[name] = target
                if not home_seen and result.markers.home_complete():
                    home_seen = True
                    if on_home is not None:
                        result.snapshots.append(on_home())
                if finished:
                    result.exit_code = handle.poll()
                    break
                if tools.monotonic() - started > timeout:
                    result.timed_out = True
                    how = "time-out: its process tree was ended by id"
                    break
                tools.sleep(1.0)
        finally:
            # ST10-10: on a time-out or an interruption the tree is ended by its
            # recorded id and the app is removed from the emulator.
            still_running = handle.poll() is None
            tools.book.finish_plain(entry, how)
            if still_running:
                removed = tools.run(
                    [adb, "-s", serial, "uninstall", APP_ID],
                    env=environment,
                    cwd=tools.run_dir,
                    timeout=TIMEOUT_ADB,
                )
                result.notes.append(
                    f"adb uninstall {APP_ID} after the stop: exit code {removed.returncode}"
                )
        body_started = result.markers.any_marker
        if result.all_passed or result.timed_out or body_started:
            break
        result.notes.append(
            f"attempt {result.attempts}: the test body never started (no marker line); "
            + ("one retry" if result.attempts <= retries else "no retry left")
        )
    return result


# ---------------------------------------------------------------------
# The pass rule of step 12
# ---------------------------------------------------------------------
def rule_step12(
    *,
    emulator: bool,
    app_run: AppRun | None,
    extra_snapshots: Sequence[tuple[Any, Any]],
    levels_note: str,
) -> steps.Verdict:
    """E10-12. Without an emulator the result is not_run, never pass."""
    if not emulator or app_run is None:
        return steps.Verdict(steps.NOT_RUN, steps.NO_EMULATOR)
    markers = app_run.markers
    evidence = [f"flutter test: exit code {app_run.exit_code}, attempts {app_run.attempts}"]
    evidence += [f"log: RUN/logs/{name}" for name in app_run.log_files]
    evidence += app_run.notes
    if not markers.any_marker:
        return steps.Verdict(
            steps.FAIL, "no marker line was seen in the output of flutter test", evidence
        )
    if markers.broken:
        evidence.append("broken markers: " + "; ".join(markers.broken[:5]))
    if not markers.home_complete():
        return steps.Verdict(steps.FAIL, "the four home markers were not printed", evidence)
    for pair in steps.CAMERA_PAIRS:
        shown = [
            text
            for text in markers.home[pair]
            if text != COUNTS_CONFIDENCE
            and (text.startswith(_COMPARED_STARTS) or text.endswith(" forecast"))
        ]
        evidence.append(f"{COMPARED_PAGE} {pair[0]} {pair[1]}: " + " / ".join(shown))
    snapshots = [*extra_snapshots, *app_run.snapshots]
    same, reason = compare_home(markers.home, snapshots)
    evidence.append(
        f"compared with {len(snapshots)} snapshot(s) of /traffic/current and "
        "/predictions/current: the answers of step 11 (RUN/samples) and the answers read when "
        f"the app showed {COMPARED_SCREEN} (RUN/samples_home)"
    )
    if not same:
        return steps.Verdict(steps.FAIL, reason, evidence)
    evidence.append(reason)
    for name in STEP12_SHOTS:
        if name not in markers.shots:
            return steps.Verdict(steps.FAIL, f"the marker 'shot {name}' was not printed", evidence)
        problem = png_problem(app_run.shots.get(name, Path("missing")))
        if problem is not None:
            return steps.Verdict(steps.FAIL, f"screenshot {name}: {problem}", evidence)
        evidence.append(f"screenshot: {app_run.shots[name].name}")
        if name == "home":
            # The file name keeps "home"; the record says what the picture shows.
            evidence.append(HOME_SHOT_NOTE)
    evidence.append(steps.SHOTS_SENTENCE)
    return steps.Verdict(steps.PASS, levels_note, evidence)
