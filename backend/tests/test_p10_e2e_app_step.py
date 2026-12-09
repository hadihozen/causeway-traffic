"""Phase 10 helper: the emulator part (scripts/p10/app_step.py) and the app rehearsal.

Contract tests T10E-07, T10E-08 and T10E-19.

- T10E-07 (rule HM10): the lines the Home screen showed are compared with the
  API: the measured level, the count, its time, the detector line, the
  forecast step, its class, its confidence, its For time, the time the
  forecast was made. The app must show the API's values and nothing else; a
  changed level or an invented line with a figure fails; a line marked
  "(old data)" fails; a waiting time on screen in a test-mode run fails.
- T10E-08 (rule MK10): the marker lines among other output; screenshots.
- T10E-19: the rehearsal (contract 5.6) with injected runners: no worker, no
  preparation and no collector command is started.

No emulator, no Gradle build, no database, no network and no real process:
"flutter", "adb", "docker" and the API are stand-ins that record what the
helper asks for. Every text, id, time and answer is MADE-UP test input; the
"report" of these tests is never sent anywhere.
"""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from p10 import app_step, guard, procs, sql, steps  # noqa: E402
from p10 import main as p10_main  # noqa: E402

from tests.test_p10_e2e_procs import FakeClock, FakeOs  # noqa: E402

GENERATED: str = "2026-11-24T16:22:04.493513Z"  # made-up times
OBSERVED: str = "2026-11-24T16:16:17Z"
NULL_WAIT: str = "Waiting time: not enough measured data yet"
CLOSED_SENTENCE: str = (
    "The server is not accepting waiting-time reports at the moment. Nothing was stored."
)


# ---------------------------------------------------------------------
# Made-up API answers and Home texts
# ---------------------------------------------------------------------
DETECTOR_ACCURACY: str = "not measured: no labelled frame exists"


def traffic(
    total: int | None = 2,
    *,
    lower_bound: bool = False,
    observed: str | None = OBSERVED,
    level: str | None = "LOW",
):
    def block(direction: str) -> dict[str, Any]:
        counted = total is not None
        return {
            "direction": direction,
            "status": "ok" if counted else "no_recent_data",
            "counts": {"car": total, "total": total} if counted else None,
            "counts_are_lower_bound": lower_bound,
            "observed_to": observed,
            "congestion_level": level if counted else None,
            "detector_status": "provisional" if counted else None,
            "detector_accuracy": DETECTOR_ACCURACY if counted else None,
            "paired_estimate": None,
        }

    return {
        "checkpoints": [
            {"checkpoint_code": code, "directions": [block("SG_TO_MY"), block("MY_TO_SG")]}
            for code in ("WOODLANDS", "TUAS")
        ]
    }


def horizons(level: str | None = "HIGH", confidence: str = "LOW") -> list[dict[str, Any]]:
    """Four made-up steps of one direction, as /predictions/current gives them."""

    def step(minutes: int, target: str) -> dict[str, Any]:
        return {
            "horizon_minutes": minutes,
            "target_time": target,
            "is_observation": minutes == 0,
            "congestion_level": "LOW" if minutes == 0 else level,
            "confidence_level": confidence,
            "predicted_wait_minutes": None,
            "wait_unavailable_reason": "not_enough_measured_data",
        }

    return [
        step(0, "2026-11-24T16:15:00Z"),
        step(30, "2026-11-24T16:45:00Z"),
        step(60, "2026-11-24T17:15:00Z"),
        step(120, "2026-11-24T18:15:00Z"),
    ]


def predictions(
    status: str = "ok",
    generated: str | None = GENERATED,
    *,
    level: str | None = "HIGH",
    confidence: str = "LOW",
) -> dict[str, Any]:
    return {
        "checkpoints": [
            {
                "checkpoint_code": code,
                "directions": [
                    {
                        "direction": direction,
                        "status": status,
                        "generated_at": generated,
                        "horizons": horizons(level, confidence),
                    }
                    for direction in ("SG_TO_MY", "MY_TO_SG")
                ],
            }
            for code in ("WOODLANDS", "TUAS")
        ]
    }


def home_texts(vehicles: str = "Vehicles: 2") -> list[str]:
    """The 14 texts of one direction of a Home card, as the app prints them."""
    return [
        "Singapore to Malaysia",
        "Measured now",
        "Congestion: Low",
        vehicles,
        "Observed: 25 Nov 2026, 00:16 SGT",
        "Confidence: not rated for camera counts.",
        f"Detector: provisional; accuracy: {DETECTOR_ACCURACY}.",
        "Forecast",
        "30-minute forecast",
        "Congestion: Heavy",
        "Confidence: Low",
        NULL_WAIT,
        "For: 25 Nov 2026, 00:45 SGT",
        "Forecast made: 25 Nov 2026, 00:22 SGT",
    ]


def value_lines(vehicles: str = "Vehicles: 2") -> list[str]:
    """The texts of home_texts() that carry a value of the API, in order."""
    plain = ("Singapore to Malaysia", "Measured now", "Forecast", NULL_WAIT)
    return [text for text in home_texts(vehicles) if text not in plain]


def printed(**changes: list[str]) -> dict[tuple[str, str], list[str]]:
    texts = {pair: home_texts() for pair in steps.CAMERA_PAIRS}
    for key, value in changes.items():
        code, direction = key.split("__")
        texts[(code, direction)] = value
    return texts


# ---------------------------------------------------------------------
# T10E-07: rule HM10
# ---------------------------------------------------------------------
def test_t10e07_times_are_written_as_the_app_writes_them() -> None:
    assert app_step.format_sg("2026-11-24T16:20:00Z") == "25 Nov 2026, 00:20 SGT"
    # SGT across midnight: 15:59 UTC is still the 24th in Singapore, 16:00 is the 25th
    assert app_step.format_sg("2026-11-24T15:59:59Z") == "24 Nov 2026, 23:59 SGT"
    assert app_step.format_sg("2026-11-24T16:00:00Z") == "25 Nov 2026, 00:00 SGT"
    assert app_step.format_sg("2026-12-31T18:05:00.123456Z") == "1 Jan 2027, 02:05 SGT"
    assert app_step.format_sg(GENERATED) == "25 Nov 2026, 00:22 SGT"
    assert app_step.format_sg(None) is None and app_step.format_sg("soon") is None


def test_t10e07_the_expected_lines_come_from_one_snapshot() -> None:
    expected = app_step.expected_home_lines(traffic(), predictions())
    # every line that carries a value of the API, in the order of the Home card
    assert expected[("WOODLANDS", "SG_TO_MY")] == [
        "Congestion: Low",
        "Vehicles: 2",
        "Observed: 25 Nov 2026, 00:16 SGT",
        "Confidence: not rated for camera counts.",
        f"Detector: provisional; accuracy: {DETECTOR_ACCURACY}.",
        "30-minute forecast",
        "Congestion: Heavy",
        "Confidence: Low",
        "For: 25 Nov 2026, 00:45 SGT",
        "Forecast made: 25 Nov 2026, 00:22 SGT",
    ]
    assert expected[("TUAS", "MY_TO_SG")] == value_lines()
    # a lower bound is written "at least"
    lower = app_step.expected_home_lines(traffic(41, lower_bound=True), predictions())
    assert "Vehicles: at least 41" in lower[("TUAS", "MY_TO_SG")]
    # the API's codes are written as the app writes them; an unknown code is shown as it is
    other = app_step.expected_home_lines(
        traffic(level="SEVERE"), predictions(level="MODERATE", confidence="MEDIUM")
    )[("WOODLANDS", "MY_TO_SG")]
    assert other[0] == "Congestion: Severe"
    assert other[6:8] == ["Congestion: Moderate", "Confidence: Medium"]
    new_code = app_step.expected_home_lines(traffic(level="MADEUP_NEW"), predictions())
    assert new_code[("TUAS", "SG_TO_MY")][0] == "Congestion: MADEUP_NEW"
    # no level: no "Congestion: " line for the measured part (the app says "No level: ...")
    no_level = app_step.expected_home_lines(traffic(level=None), predictions(level=None))
    assert not any(line.startswith("Congestion: ") for line in no_level[("TUAS", "SG_TO_MY")])
    # a null count gives no Vehicles line, and a stale forecast no forecast line at all
    none = app_step.expected_home_lines(traffic(None, observed=None), predictions("stale"))
    assert none[("WOODLANDS", "SG_TO_MY")] == []


def test_t10e07_the_card_shows_the_30_minute_step() -> None:
    steps_given = horizons()
    assert app_step.shown_horizon(steps_given)["horizon_minutes"] == 30
    # without a 30-minute step: the first forecast step, never the observation
    assert app_step.shown_horizon([steps_given[0], steps_given[2]])["horizon_minutes"] == 60
    # only an observation: that one; nothing at all: None
    assert app_step.shown_horizon([steps_given[0]])["horizon_minutes"] == 0
    assert app_step.shown_horizon([]) is None and app_step.shown_horizon(None) is None
    assert app_step.horizon_label(30) == "30-minute forecast"
    assert app_step.horizon_label(0) == "Latest observation"


def changed(old: str, new: str, *, which: int = 0) -> list[str]:
    """home_texts() with one occurrence of a text replaced (which = 0: the first)."""
    texts = home_texts()
    places = [index for index, text in enumerate(texts) if text == old]
    texts[places[which]] = new
    return texts


@pytest.mark.parametrize(
    ("texts", "words"),
    [
        # the measured level chip shows another level than the API gave
        (changed("Congestion: Low", "Congestion: Severe"), ["missing", "Congestion: Low"]),
        # the forecast class, its confidence and its For time
        (changed("Congestion: Heavy", "Congestion: Moderate"), ["Congestion: Moderate"]),
        (changed("Confidence: Low", "Confidence: High"), ["Confidence: High", "not in the API"]),
        (changed("For: 25 Nov 2026, 00:45 SGT", "For: 25 Nov 2026, 01:15 SGT"), ["For: 25 Nov"]),
        # another forecast step than the 30-minute one
        (changed("30-minute forecast", "60-minute forecast"), ["30-minute forecast"]),
        # the detector line
        (
            changed(
                f"Detector: provisional; accuracy: {DETECTOR_ACCURACY}.",
                "Detector: validated; accuracy: 0.97.",
            ),
            ["Detector: validated"],
        ),
    ],
)
def test_t10e07_a_changed_level_class_confidence_or_time_fails(
    texts: list[str], words: list[str]
) -> None:
    """Review finding: only three of the fourteen lines were compared before."""
    problem = app_step.home_problem(printed(WOODLANDS__MY_TO_SG=texts), traffic(), predictions())
    assert problem is not None and problem.startswith("WOODLANDS MY_TO_SG: ")
    for word in words:
        assert word in problem, problem
    same, _ = app_step.compare_home(
        printed(WOODLANDS__MY_TO_SG=texts), [(traffic(), predictions())]
    )
    assert same is False


def test_t10e07_the_two_levels_cannot_change_places() -> None:
    # measured Low and forecast Heavy on screen as measured Heavy and forecast Low
    texts = changed("Congestion: Low", "Congestion: Heavy")
    texts = ["Congestion: Low" if index == 9 else text for index, text in enumerate(texts)]
    problem = app_step.home_problem(printed(TUAS__SG_TO_MY=texts), traffic(), predictions())
    assert problem == "TUAS SG_TO_MY: the lines on screen are not in the order of the API's values"


@pytest.mark.parametrize(
    "invented",
    ["Estimated wait: 45 min", "About 12 vehicles per minute", "Score 52.7 of 100", "ETA 0:40"],
)
def test_t10e07_an_invented_line_with_a_figure_fails(invented: str) -> None:
    """Hard rule 6: the app never shows a figure the API did not return."""
    texts = home_texts() + [invented]
    problem = app_step.home_problem(printed(TUAS__MY_TO_SG=texts), traffic(), predictions())
    assert problem is not None and app_step.FIGURE_REASON in problem and invented in problem
    # a sentence without a figure is not a value line and is allowed
    plain = home_texts() + ["Pattern-based estimate: it does not react to today's traffic"]
    assert app_step.home_problem(printed(TUAS__MY_TO_SG=plain), traffic(), predictions()) is None


def test_t10e07_old_data_on_any_line_fails_with_its_own_reason() -> None:
    # "(old data)" on the For line: rule 3 itself must say so, not the comparison of rule 2
    old = [text + " (old data)" if text.startswith("For: ") else text for text in home_texts()]
    problem = app_step.home_problem(printed(WOODLANDS__SG_TO_MY=old), traffic(), predictions())
    assert problem == "WOODLANDS SG_TO_MY: a line on screen is marked (old data)"


def test_t10e07_home_equals_the_api() -> None:
    assert app_step.home_problem(printed(), traffic(), predictions()) is None
    same, reason = app_step.compare_home(printed(), [(traffic(), predictions())])
    assert same and "snapshot 1 of 1" in reason
    # the sentence says what was compared, so the record claims no more than was checked
    for word in ("measured level", "vehicle count", "class", "confidence", "For time"):
        assert word in reason, word


def test_t10e07_the_second_snapshot_can_pass() -> None:
    # A poll came in between: the first snapshot is older than what the app showed.
    older = (traffic(5), predictions(generated="2026-11-24T16:17:04Z"))
    newer = (traffic(), predictions())
    same, reason = app_step.compare_home(printed(), [older, newer])
    assert same and "snapshot 2 of 2" in reason
    assert app_step.compare_home(printed(), [older])[0] is False


def test_t10e07_an_empty_expected_set_fails_with_nothing_to_compare() -> None:
    stale = (traffic(None, observed=None), predictions("stale"))
    same, reason = app_step.compare_home(printed(), [stale])
    assert not same and reason == app_step.STALE_REASON
    assert "nothing to compare" in reason
    assert app_step.compare_home(printed(), [])[0] is False
    # counts but no forecast for one pair is not enough either
    partly = predictions()
    partly["checkpoints"][1]["directions"][0]["status"] = "stale"
    assert app_step.home_problem(printed(), traffic(), partly) == app_step.STALE_REASON
    # forecasts but no count anywhere
    assert app_step.home_problem(printed(), traffic(None), predictions()) == app_step.STALE_REASON


def test_t10e07_missing_extra_and_old_lines_fail() -> None:
    # a missing "Forecast made" line of one pair
    without = [text for text in home_texts() if not text.startswith("Forecast made")]
    problem = app_step.home_problem(printed(TUAS__SG_TO_MY=without), traffic(), predictions())
    assert problem is not None and "TUAS SG_TO_MY" in problem and "missing" in problem
    # an extra "Vehicles: " line (a figure the API did not send)
    extra = home_texts() + ["Vehicles: 99"]
    problem = app_step.home_problem(printed(WOODLANDS__MY_TO_SG=extra), traffic(), predictions())
    assert problem is not None and "not in the API" in problem
    # another number than the API's
    wrong = home_texts("Vehicles: 3")
    assert app_step.home_problem(printed(WOODLANDS__SG_TO_MY=wrong), traffic(), predictions())
    # a text that ends in "(old data)"
    old = [text + " (old data)" if text.startswith("Observed") else text for text in home_texts()]
    problem = app_step.home_problem(printed(WOODLANDS__SG_TO_MY=old), traffic(), predictions())
    assert problem is not None and "(old data)" in problem
    # a pair that printed nothing at all
    assert app_step.home_problem(printed(TUAS__MY_TO_SG=[]), traffic(), predictions())


def test_t10e07_a_waiting_time_on_screen_fails() -> None:
    # the sentence for a null waiting time must be there ...
    without = [text for text in home_texts() if not text.startswith("Waiting time")]
    problem = app_step.home_problem(printed(TUAS__SG_TO_MY=without), traffic(), predictions())
    assert problem is not None and NULL_WAIT in problem
    # ... the app may add a reason in brackets ...
    with_reason = [
        NULL_WAIT + " (no usable forecast)" if text == NULL_WAIT else text for text in home_texts()
    ]
    assert (
        app_step.home_problem(printed(TUAS__SG_TO_MY=with_reason), traffic(), predictions()) is None
    )
    # ... and a figure is never allowed in a test-mode run (D10-4)
    figure = home_texts() + ["Waiting time: 23.5 min"]
    same, reason = app_step.compare_home(
        printed(WOODLANDS__SG_TO_MY=figure), [(traffic(), predictions())]
    )
    assert not same and reason == "a waiting time is on screen in a test-mode run"


# ---------------------------------------------------------------------
# T10E-08: rule MK10
# ---------------------------------------------------------------------
def marker_output(*, closed: bool = True, report: bool = False, shots: tuple[str, ...] = ()) -> str:
    lines = ["00:00 +0: loading integration_test/p10_madeup_test.dart", "Running Gradle task..."]
    for code, direction in steps.CAMERA_PAIRS:
        for number, text in enumerate(home_texts(), start=1):
            lines.append(f"P10-MARK hometext {code} {direction} {number:02d} {json.dumps(text)}")
        lines.append(f"I/flutter ( 4321): P10-MARK home {code} {direction} {len(home_texts())}")
    for name in shots:
        lines.append(f"P10-MARK shot {name}")
    if report:
        marker = {"id": 1, "title": "Report stored.", "status_text": "Status: stored and accepted",
                  "observed_at_utc": "2026-11-24T15:53:00Z", "wait_minutes": 12}  # fmt: skip
        lines.append("P10-MARK report " + json.dumps(marker))
    if closed:
        lines.append("P10-MARK closed " + json.dumps({"refusal": CLOSED_SENTENCE}))
    lines += ["00:41 +1: All tests passed!", ""]
    return "\n".join(lines)


def test_t10e08_the_kinds_of_marker_lines_among_other_output() -> None:
    output = marker_output(report=True, shots=("home", "settings", "report_form"))
    markers = app_step.parse_markers(output)
    assert markers.any_marker and markers.broken == []
    assert markers.home_complete()
    assert markers.home[("WOODLANDS", "SG_TO_MY")] == home_texts()  # collected per pair, in order
    assert set(markers.home) == set(steps.CAMERA_PAIRS)
    assert markers.shots == ["home", "settings", "report_form"]
    assert markers.report is not None and markers.report["id"] == 1
    assert markers.report["title"] == "Report stored."
    assert markers.closed == {"refusal": CLOSED_SENTENCE}
    nothing = app_step.parse_markers("00:00 +0: loading\nSome other output\n")
    assert not nothing.any_marker and not nothing.home_complete()


def test_t10e08_the_number_of_the_home_line_must_match_its_hometext_lines() -> None:
    lines = marker_output().splitlines()
    cut = [line for line in lines if "hometext TUAS MY_TO_SG 03" not in line]
    markers = app_step.parse_markers("\n".join(cut))
    assert ("TUAS", "MY_TO_SG") not in markers.home  # a cut marker is never used
    assert not markers.home_complete()
    assert len(markers.broken) == 1
    assert ("WOODLANDS", "SG_TO_MY") in markers.home


def test_t10e08_broken_and_missing_markers() -> None:
    broken = app_step.parse_markers(
        "P10-MARK report {not json\n"
        'P10-MARK report "a string, not an object"\n'
        "P10-MARK shot madeup_unknown_name\n"
        "P10-MARK madeup_kind 1 2 3\n"
        'P10-MARK hometext WOODLANDS SG_TO_MY 01 {"an": "object"}\n'
        'P10-MARK hometext TUAS SG_TO_MY 01 "a text without its home line"\n'
    )
    assert broken.any_marker and broken.report is None and broken.shots == []
    assert len(broken.broken) == 6 and not broken.home_complete()
    # a missing marker: no report line at all
    assert app_step.parse_markers(marker_output(closed=False)).closed is None
    assert app_step.parse_markers(marker_output()).report is None


def png(path: Path, size: int = 20_000, signature: bytes = app_step.PNG_SIGNATURE) -> Path:
    path.write_bytes(signature + b"\x00" * (size - len(signature)))
    return path


def test_t10e08_a_screenshot_must_be_a_png_file_larger_than_10_kb(tmp_path: Path) -> None:
    assert app_step.png_problem(png(tmp_path / "good.png")) is None
    assert "signature" in (app_step.png_problem(png(tmp_path / "a.png", signature=b"JFIF")) or "")
    assert "bytes" in (app_step.png_problem(png(tmp_path / "small.png", size=9_000)) or "")
    assert "missing" in (app_step.png_problem(tmp_path / "none.png") or "")
    error_text = tmp_path / "adb_error.png"
    error_text.write_text("error: device offline\n" * 1000, encoding="ascii")
    assert app_step.png_problem(error_text) is not None
    assert (
        app_step.shot_file_name("runB", "madeup_report_stored")
        == "test_mode_p10_runB_05_madeup_report_stored.png"
    )
    assert app_step.shot_file_name("runB", "home") == "test_mode_p10_runB_01_home.png"
    assert list(app_step.SHOT_NUMBERS) == [
        "home", "settings", "report_form", "madeup_report_filled", "madeup_report_stored",
        "madeup_report_refused_entry_closed", "checkpoint_detail",
    ]  # fmt: skip
    # the six names of the contract keep their numbers; the detail picture is number 7
    assert (
        app_step.shot_file_name("runB", "checkpoint_detail")
        == "test_mode_p10_runB_07_checkpoint_detail.png"
    )
    assert app_step.STEP12_SHOTS == ("home", "checkpoint_detail", "settings")


# The three pictures of step 12, in the order the integration test takes them.
STEP12: tuple[str, ...] = ("home", "checkpoint_detail", "settings")


def app_run(tmp_path: Path, output: str, shots: tuple[str, ...], code: int = 0) -> Any:
    run = app_step.AppRun(exit_code=code, output=output, attempts=1)
    run.markers = app_step.parse_markers(output)
    for name in shots:
        run.shots[name] = png(tmp_path / app_step.shot_file_name("madeup", name))
    run.snapshots = [(traffic(), predictions())]
    return run


def test_t10e08_step12_rule(tmp_path: Path) -> None:
    output = marker_output(closed=False, report=True, shots=STEP12)
    note = "levels are pipeline values"
    good = app_step.rule_step12(
        emulator=True, app_run=app_run(tmp_path, output, STEP12),
        extra_snapshots=[], levels_note=note,
    )  # fmt: skip
    assert good.result == "pass" and good.note == note
    assert any("test_mode_p10_madeup_01_home.png" in line for line in good.evidence)
    assert any("test_mode_p10_madeup_07_checkpoint_detail.png" in line for line in good.evidence)
    # R26 (review of 9 December 2026): the record names the screen that was really compared.
    # The cards are on the page "All checkpoints" now; the new Home is not compared at all.
    assert app_step.COMPARED_PAGE == "All checkpoints"
    for pair in (("WOODLANDS", "SG_TO_MY"), ("TUAS", "MY_TO_SG")):
        assert any(
            line.startswith(f"All checkpoints {pair[0]} {pair[1]}: ") for line in good.evidence
        )
    assert any(
        line.startswith("The page All checkpoints (opened from Home) equals the API (snapshot 1")
        for line in good.evidence
    )
    assert any(
        "the app showed the page All checkpoints (opened from Home) (RUN/samples_home)" in line
        for line in good.evidence
    )
    # no line says that Home was compared or shown
    assert not any(line.startswith("Home ") for line in good.evidence)
    assert not any("showed Home" in line for line in good.evidence)
    # the picture keeps its file name; the line after it says what it shows
    shot_line = good.evidence.index("screenshot: test_mode_p10_madeup_01_home.png")
    assert good.evidence[shot_line + 1] == app_step.HOME_SHOT_NOTE
    assert app_step.HOME_SHOT_NOTE == (
        "the picture 01_home shows the page All checkpoints, one tap from Home; the new Home "
        "screen (the journey cards, the total and the chart) is not compared in this step"
    )
    # without an emulator the result is not_run, never pass
    none = app_step.rule_step12(emulator=False, app_run=None, extra_snapshots=[], levels_note=note)
    assert none.result == "not_run" and none.note == "no emulator was given"
    # no marker was seen
    silent = app_step.rule_step12(
        emulator=True, app_run=app_run(tmp_path, "no markers\n", ()), extra_snapshots=[],
        levels_note=note,
    )  # fmt: skip
    assert silent.result == "fail" and "no marker line" in silent.note
    # the shot settings marker was not printed (the test never saw "Server mode: test")
    no_settings = marker_output(closed=False, shots=("home", "checkpoint_detail"))
    verdict = app_step.rule_step12(
        emulator=True,
        app_run=app_run(tmp_path, no_settings, ("home", "checkpoint_detail")),
        extra_snapshots=[],
        levels_note=note,
    )
    assert verdict.result == "fail" and "shot settings" in verdict.note
    # the checkpoint detail was not shown (the picture the integration step added)
    no_detail = marker_output(closed=False, shots=("home", "settings"))
    verdict = app_step.rule_step12(
        emulator=True,
        app_run=app_run(tmp_path, no_detail, ("home", "settings")),
        extra_snapshots=[],
        levels_note=note,
    )
    assert verdict.result == "fail" and "shot checkpoint_detail" in verdict.note
    # a screenshot that is not a PNG file
    bad = app_run(tmp_path, output, STEP12)
    bad.shots["settings"].write_bytes(b"not a picture")
    assert (
        app_step.rule_step12(
            emulator=True, app_run=bad, extra_snapshots=[], levels_note=note
        ).result
        == "fail"
    )
    # stale data: nothing to compare
    stale = app_run(tmp_path, output, STEP12)
    stale.snapshots = [(traffic(None, observed=None), predictions("stale"))]
    verdict = app_step.rule_step12(
        emulator=True, app_run=stale, extra_snapshots=[], levels_note=note
    )
    assert verdict.result == "fail" and verdict.note == app_step.STALE_REASON


def test_t10e08_the_emulator_is_checked_before_a_run(tmp_path: Path) -> None:
    now = 1_795_000_000.0  # made-up clock of the PC
    calls: list[list[str]] = []

    def adb(state: str = "device", clock: str | None = None):
        def run(command: list[str], **kwargs: Any) -> procs.Completed:
            calls.append(list(command))
            assert kwargs["timeout"] and kwargs["env"] is not None
            if "get-state" in command:
                return procs.Completed(0, state + "\n", False, 0.1)
            return procs.Completed(0, (clock or str(int(now))) + "\n", False, 0.1)

        return run

    def refusal(
        serial: str = "emulator-5554",
        memory: int = 8 * 1024**3,
        full_run: bool = False,
        **more: Any,
    ) -> Any:
        return app_step.emulator_refusal(
            serial=serial, run=adb(**more), environment={"LOCALAPPDATA": "C:\\madeup"},
            cwd=tmp_path, now_epoch=now, available_memory=memory, full_run=full_run,
        )  # fmt: skip

    assert refusal() is None
    assert calls[0][0].endswith("platform-tools\\adb.exe") or calls[0][0].endswith("adb.exe")
    assert calls[0][1:3] == ["-s", "emulator-5554"]
    calls.clear()
    assert "not an emulator serial" in refusal(serial="R58M12345")
    assert calls == []  # a phone is refused before adb is even called
    assert "booted device" in refusal(state="offline")
    assert "clock" in refusal(clock=str(int(now) - 3600))  # more than 60 s away
    assert refusal(clock=str(int(now) + 59)) is None
    # the free-memory refusal (0.25 GB since the integration step; it names the value)
    assert "0.25 GB" in refusal(memory=255 * 1024**2)
    assert "(255 MB)" in refusal(memory=255 * 1024**2)
    assert refusal(memory=256 * 1024**2) is None
    assert refusal(memory=400 * 1024**2) is None  # seen on the development PC (rehearsal)
    assert app_step.LOW_MEMORY_WARNING_BYTES == 3 * 1024**3  # below it: a warning
    # a FULL run (worker with the detector, training, app build) keeps room for the
    # owner's real collector: refused below 1 GB, and the message says why
    assert "less than 1 GB" in refusal(memory=400 * 1024**2, full_run=True)
    assert "(1023 MB)" in refusal(memory=1023 * 1024**2, full_run=True)
    assert "real collector" in refusal(memory=1023 * 1024**2, full_run=True)
    assert refusal(memory=1024**3, full_run=True) is None
    assert "0.25 GB" in refusal(memory=200 * 1024**2, full_run=True)
    # the helper never sets a clock and never starts or stops the emulator (read as text)
    source = (PROJECT_ROOT / "scripts" / "p10" / "app_step.py").read_text(encoding="utf-8")
    for forbidden in ('"emu"', "emulator.exe", "date -s", "gradlew", "sdkmanager", '"install"'):
        assert forbidden not in source, forbidden


# ---------------------------------------------------------------------
# T10E-19: the rehearsal with injected runners
# ---------------------------------------------------------------------
SERVER_START: str = "2026-11-24T14:06:25.000000Z"
PLANTED_ENVIRONMENT_VALUE: str = "planted-environment-value-5521"  # must reach no file
REHEARSAL_START: datetime = datetime(2026, 11, 24, 18, 0, 0, tzinfo=UTC)


def csv_text(rows: list[dict[str, Any]]) -> str:
    lines = [",".join(rows[0])]
    lines += [",".join("" if v is None else str(v) for v in row.values()) for row in rows]
    return "\n".join(lines) + "\n"


class FakeWorld:
    """A made-up PC for one rehearsal: docker, alembic, adb, flutter, the API, the clock."""

    def __init__(self, tmp_path: Path, flutter_output: str) -> None:
        self.tmp_path = tmp_path
        self.clock = FakeClock()
        self.os = FakeOs()
        self.os.server_log_text = (
            f"2026 INFO app.main {guard.API_START_LINE}\n"
            f"2026 INFO app.main {guard.API_GUARD_LINE}\n"
        )
        self.os.plain_output = flutter_output
        self.os.listeners[8000] = 18540  # the owner's API: looked at, never touched
        self.os.processes[18540] = {"created": 1_695_000_000.0, "cmdline": [], "parent": None}
        self.runs: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self.said: list[str] = []
        self.wait_rows = 0
        # made-up counts of the owner's REAL collector during the run
        self.real_activity: dict[str, int] = {
            "collect_images_finished": 2,
            "collect_images_failed": 0,
            "forecast_cycles": 1,
            "forecast_fallback_rows": 0,
        }

    # --- time ---------------------------------------------------------
    def utcnow(self) -> datetime:
        return REHEARSAL_START + timedelta(seconds=self.clock.now - 1000.0)

    # --- the API on port 8011 (made-up, entry closed) ----------------
    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.host == "127.0.0.1" and request.url.port == 8011
        path = request.url.path
        if path == "/api/v1/health":
            return httpx.Response(
                200,
                json={"status": "ok", "app_env": "test", "demo_mode": False,
                      "database_mode": "test"},
            )  # fmt: skip
        if path == "/api/v1/health/database":
            return httpx.Response(200, json={"status": "ok", "database_mode": "test"})
        if path == "/api/v1/auth/guest" and request.method == "POST":
            return httpx.Response(201, json={"access_token": "madeup-token", "expires_in": 1800})
        if path == "/api/v1/observations" and request.method == "POST":
            error = {"code": "observation_entry_closed", "message": "x", "details": []}
            return httpx.Response(403, json={"error": error})
        return httpx.Response(404, json={})

    # --- commands that run to their end ------------------------------
    def psql(self, command: list[str], statement: str) -> str:
        database = command[command.index("-d") + 1]
        assert "default_transaction_read_only=on" in command[command.index("-e") + 1]
        one = {
            sql.SQL_OTHER_CONNECTIONS: 0,
            sql.SQL_PUBLIC_TABLES_LEFT: 0,
            sql.SQL_WAIT_COUNT: self.wait_rows,
            sql.SQL_ADVISORY_LOCKS: 0,
            sql.SQL_RUNNING_LOGS: 0,
        }
        if statement in one:
            return csv_text([{"n": one[statement]}])
        if statement == sql.SQL_SERVER:
            return csv_text(
                [{"database": database, "now_utc": "2026-11-24T18:00:01.000000Z",
                  "server_started": SERVER_START}]
            )  # fmt: skip
        if statement == sql.SQL_COUNTS:
            rows = []
            for name, has_id in sql.TABLES:
                count = {"locations": 4, "cameras": 6}.get(name, 0)
                rows.append(
                    {"table_name": name, "row_count": count,
                     "max_id": count if has_id and count else None}
                )  # fmt: skip
            return csv_text(rows)
        if statement == sql.SQL_USER_KINDS:
            return csv_text([{"accounts": 1, "guests": 1}])
        if statement == sql.SQL_COLLECTION_LOGS:
            return "id,job_name,source,status\n"
        if statement == sql.SQL_LOCK_HOLDER:
            assert database == "causeway_traffic"
            return csv_text([{"pid": 4446}])
        if statement == sql.SQL_ACTIVITY_SINCE:
            assert database == "causeway_traffic"
            return csv_text([dict(self.real_activity)])
        if statement == sql.SQL_NEWEST_CYCLE_STATE:
            assert database == "causeway_traffic"
            return csv_text([{"n": 32, "fallback_rows": 0, "is_recent": "t"}])
        raise AssertionError(f"unexpected SELECT in a rehearsal: {statement[:60]}")

    def run(self, command: list[str], **kwargs: Any) -> procs.Completed:
        command = [str(part) for part in command]
        self.runs.append({"command": command, **kwargs})
        text = " ".join(command)
        output = ""
        if command[:2] == ["docker", "ps"]:
            output = "Up 4 hours (healthy)\n"
        elif command[:2] == ["docker", "inspect"]:
            output = "2026-11-24T14:06:25.191723157Z 0\n"
        elif "pg_isready" in command:
            output = "/var/run/postgresql:5432 - accepting connections\n"
        elif "psql" in command:
            output = self.psql(command, kwargs["input_text"].strip())
        elif text.endswith("child_guard.py"):
            output = (
                "P10-GUARD ok app_env=test database_mode=test database=causeway_traffic_test "
                f"server_started={SERVER_START}\n"
            )
        elif "alembic" in command[0]:
            output = "INFO  [alembic.env] " + guard.ALEMBIC_GUARD_LINE + "\n"
            if command[-1] == "current":
                output += "0001 (head)\n"
        elif "db_seed.ps1" in text:
            output = guard.SEED_LINE + " as role 'causeway' ...\n"
        elif "get-state" in command:
            output = "device\n"
        elif command[-3:] == ["date", "-u", "+%s"]:
            output = f"{int(self.utcnow().timestamp())}\n"
        elif "screencap" in command:
            png(Path(kwargs["output_file"]))
        elif command[:5] == ["cmd", "/c", "flutter", "build", "apk"] or command[:3] == [
            "flutter", "build", "apk",
        ]:  # fmt: skip
            output = "Built build\\app\\outputs\\flutter-apk\\app-debug.apk\n"
        else:
            raise AssertionError(f"a rehearsal may not run: {text[:120]}")
        return procs.Completed(0, output, False, 0.5)

    def world(self) -> p10_main.World:
        client = httpx.Client(transport=httpx.MockTransport(self.handler), trust_env=False)
        return p10_main.World(
            run=self.run,
            os_layer=self.os,
            sleep=self.clock.sleep,
            monotonic=self.clock.monotonic,
            utcnow=self.utcnow,
            environ={
                "PATH": "C:\\madeup",
                "LOCALAPPDATA": "C:\\madeup\\local",
                "MADEUP_PLANTED_KEY": PLANTED_ENVIRONMENT_VALUE,
            },
            http_client=client,
            say=self.said.append,
            python="python",
        )


def rehearse(tmp_path: Path, flutter_output: str) -> tuple[int, FakeWorld, dict[str, Any]]:
    fake = FakeWorld(tmp_path, flutter_output)
    code = p10_main.main(
        [
            "--mode=e2e",
            "--app-rehearsal",
            "--emulator=emulator-5554",
            "--run-name=madeup_rehearsal",
            f"--work-dir={tmp_path}",
            "--who=madeup tester",
        ],
        world=fake.world(),
    )
    record = json.loads((tmp_path / "madeup_rehearsal" / "record.json").read_text("ascii"))
    return code, fake, record


def test_t10e19_the_rehearsal_passes_and_starts_no_worker(tmp_path: Path) -> None:
    output = marker_output(shots=("madeup_report_refused_entry_closed",))
    code, fake, record = rehearse(tmp_path, output)
    assert code == 0, fake.said
    assert record["mode"] == "e2e_rehearsal" and record["exit_code"] == 0
    assert record["honesty"][0].startswith(
        "REHEARSAL of the app mechanisms (marker lines, typed time picker, screenshots); "
        "not one of the 14-step runs"
    )
    results = [step["result"] for step in record["steps"]]
    assert results[0] == "pass_verified_not_started" and results[1] == "pass"
    assert results[2:] == ["not_run"] * 12  # steps 3 to 14
    assert {step["note"] for step in record["steps"][2:]} == {"rehearsal"}
    checks = {check["id"]: check["result"] for check in record["checks"]}
    assert checks == {"X10-4a": "pass", "X10-4b": "pass", "ST10-4": "pass"}

    started = [" ".join(call["command"]) for call in fake.os.popen_calls]
    ran = [" ".join(call["command"]) for call in fake.runs]
    everything = "\n".join(started + ran)
    # no worker, no preparation and no collector command
    for forbidden in (
        "app.workers.scheduler", "register_detector", "app.cvtools.regions", "train_forecasters",
        "final_run.py", "register_forecasters", "activate_forecaster", "child_madeup_dataset",
        "child_confirm_regions", "child_forecast_cycle",
    ):  # fmt: skip
        assert forbidden not in everything, forbidden
    # exactly two processes were started: the test API (through the wrapper) and flutter test
    assert len(started) == 2
    assert "worker_wrap.py" in started[0] and "--port 8011" in started[0]
    assert "integration_test/p10_closed_test.dart" in started[1]
    assert "-d emulator-5554" in started[1]
    assert "--dart-define=API_BASE_URL=http://10.0.2.2:8011" in started[1]
    assert "p10_e2e_test.dart" not in everything
    # the API was started with entry CLOSED, in the test environment
    api_env = fake.os.popen_calls[0]["env"]
    assert api_env["OBS_ENTRY_ENABLED"] == "false"
    assert api_env["APP_ENV"] == "test" and api_env["DEMO_MODE"] == "false"
    # flutter runs Gradle without its daemon, still in the test environment
    flutter_env = fake.os.popen_calls[1]["env"]
    assert "-Dorg.gradle.daemon=false" in flutter_env["GRADLE_OPTS"]
    assert flutter_env["APP_ENV"] == "test" and flutter_env["DEMO_MODE"] == "false"
    # the free memory at the start is in the record (a number of megabytes)
    assert isinstance(record["options"]["free_memory_mb_at_start"], int)
    # flutter output went to a file of RUN/logs
    assert str(fake.os.popen_calls[1]["stdout"].name).endswith("flutter_closed_1.log")
    # every command carried a time-out and the test environment
    for call in fake.runs:
        assert call["timeout"] > 0, call["command"]
        assert call["env"]["APP_ENV"] == "test" and call["env"]["DEMO_MODE"] == "false"
    # one MADE-UP report was posted by the helper (X10-4a) and it was refused
    posts = [request for request in fake.requests if request.method == "POST"]
    assert [request.url.path for request in posts] == [
        "/api/v1/auth/guest",
        "/api/v1/observations",
    ]
    body = json.loads(posts[1].content)
    assert set(body) == {"checkpoint", "direction", "travel_mode", "observed_at", "wait_minutes"}
    # the screenshot was taken on its marker
    shot = (
        tmp_path / "madeup_rehearsal" / "screenshots"
        / "test_mode_p10_madeup_rehearsal_06_madeup_report_refused_entry_closed.png"
    )  # fmt: skip
    assert app_step.png_problem(shot) is None
    # the owner's API (port 8000) was never ended; the API of the run was stopped cleanly
    assert fake.os.killed == [] and 18540 in fake.os.processes
    assert record["processes"][0]["how_stopped"] == "stopped on request with Ctrl+Break"
    assert record["owner_system"]["at_start"]["port_8000_listener_pid"] == 18540
    assert "LOUD" not in record["owner_system"]
    assert record["owner_system"]["real_collect_images_runs_failed_during_the_run"] == 0
    # the "not changed" sentence states the counts that were read, nothing more
    assert record["owner_system"]["changed"].endswith(
        "; 0 of 2 real collect_images runs of that time failed; 1 real forecast cycles were "
        "stored, 0 of their rows answered by the fallback"
    )
    assert record["owner_system"]["real_forecast_rows_answered_by_the_fallback_during_the_run"] == 0
    assert record["owner_system"]["newest_real_forecast_cycle_at_start"] == {
        "rows": 32, "fallback_rows": 0, "is_recent": True,
    }  # fmt: skip
    # said BEFORE anything is started: what a run with -Emulator does to the app there
    notice = next(
        i for i, line in enumerate(fake.said) if "removes the app and its sign-in" in line
    )
    first_step = next(i for i, line in enumerate(fake.said) if "step 01" in line)
    assert notice < first_step
    assert "guest made there against another API is lost" in fake.said[notice]
    # the "Not run" part is never "nothing": what a rehearsal never does is listed
    assert record["never_done"] == list(steps.NEVER_DONE_REHEARSAL)
    assert record["external_requests"]["collect_images_polls"] == 0
    markdown = (tmp_path / "madeup_rehearsal" / "record.md").read_text("ascii")
    assert "MADE-UP" in markdown and "adb -s emulator-5554 emu kill" in markdown
    # the environment reached the children, but no value of it reached any file of the run
    assert api_env["MADEUP_PLANTED_KEY"] == PLANTED_ENVIRONMENT_VALUE
    files = [path for path in (tmp_path / "madeup_rehearsal").rglob("*") if path.is_file()]
    assert len(files) >= 5
    for path in files:
        assert PLANTED_ENVIRONMENT_VALUE.encode("ascii") not in path.read_bytes(), path.name
        assert b"madeup-token" not in path.read_bytes(), path.name
    assert "MADEUP_PLANTED_KEY" not in record["options"]["environment_keys_overwritten"]
    assert "APP_ENV" in record["options"]["environment_keys_overwritten"]


def test_t10e19_the_rehearsal_fails_without_the_entry_closed_sentence(tmp_path: Path) -> None:
    output = marker_output(closed=False, shots=("madeup_report_refused_entry_closed",))
    code, _, record = rehearse(tmp_path, output)
    assert code == 1
    checks = {check["id"]: check["result"] for check in record["checks"]}
    assert checks["X10-4a"] == "pass" and checks["X10-4b"] == "fail"


def test_t10e19_the_rehearsal_fails_without_the_four_home_markers(tmp_path: Path) -> None:
    lines = marker_output(shots=("madeup_report_refused_entry_closed",)).splitlines()
    output = "\n".join(line for line in lines if "home TUAS MY_TO_SG" not in line) + "\n"
    code, _, record = rehearse(tmp_path, output)
    assert code == 1
    checks = {check["id"]: check for check in record["checks"]}
    assert checks["X10-4b"]["result"] == "fail"
    assert "home markers" in checks["X10-4b"]["note"]


def test_t10e19_the_rehearsal_fails_when_the_test_did_not_pass(tmp_path: Path) -> None:
    output = marker_output(shots=("madeup_report_refused_entry_closed",))
    output = output.replace("All tests passed!", "Some tests failed.")
    code, fake, record = rehearse(tmp_path, output)
    assert code == 1
    assert {c["id"]: c["result"] for c in record["checks"]}["X10-4b"] == "fail"
    # the test body had started (markers were printed), so there was no retry
    flutter_starts = [c for c in fake.os.popen_calls if "flutter" in " ".join(c["command"])]
    assert len(flutter_starts) == 1


def test_t10e19_a_test_body_that_never_started_is_retried_once(tmp_path: Path) -> None:
    code, fake, record = rehearse(tmp_path, "Gradle task assembleDebug failed\n")
    assert code == 1
    flutter_starts = [c for c in fake.os.popen_calls if "flutter" in " ".join(c["command"])]
    assert len(flutter_starts) == 2  # one retry, not more
    assert {c["id"]: c["result"] for c in record["checks"]}["X10-4b"] == "fail"


def test_t10e19_a_phone_serial_is_refused_before_anything_starts(tmp_path: Path) -> None:
    fake = FakeWorld(tmp_path, "")
    code = p10_main.main(
        ["--mode=e2e", "--emulator=R58M12345", f"--work-dir={tmp_path}", "--who=madeup tester"],
        world=fake.world(),
    )
    assert code == 2 and fake.runs == [] and fake.os.popen_calls == []


@pytest.mark.parametrize("state", ["offline", "unauthorized"])
def test_t10e19_an_emulator_that_is_not_booted_is_refused(tmp_path: Path, state: str) -> None:
    fake = FakeWorld(tmp_path, "")
    plain_run = fake.run

    def run(command: list[str], **kwargs: Any) -> procs.Completed:
        if "get-state" in [str(part) for part in command]:
            fake.runs.append({"command": [str(part) for part in command], **kwargs})
            return procs.Completed(0, state + "\n", False, 0.1)
        return plain_run(command, **kwargs)

    world = fake.world()
    world.run = run
    code = p10_main.main(
        ["--mode=e2e", "--app-rehearsal", "--emulator=emulator-5554", "--run-name=madeup_r",
         f"--work-dir={tmp_path}", "--who=madeup tester"],
        world=world,
    )  # fmt: skip
    assert code == 2
    assert fake.os.popen_calls == []  # nothing was started
    assert not any("alembic" in " ".join(call["command"]) for call in fake.runs)
    assert not (tmp_path / "madeup_r").exists()


# ---------------------------------------------------------------------
# T10E-06 (emulator path): steps 12 to 14 through the app, with stand-ins
# ---------------------------------------------------------------------
E2E_SHOTS: tuple[str, ...] = (
    "home",
    "checkpoint_detail",
    "settings",
    "report_form",
    "madeup_report_filled",
    "madeup_report_stored",
)


class AppPathWorld(FakeWorld):
    """FakeWorld plus what steps 12 to 14 read: the two "current" answers and the report row."""

    def __init__(self, tmp_path: Path, flutter_output: str) -> None:
        super().__init__(tmp_path, flutter_output)
        self.stored_at: str | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/traffic/current":
            self.requests.append(request)
            return httpx.Response(200, json=traffic())
        if request.url.path == "/api/v1/predictions/current":
            self.requests.append(request)
            return httpx.Response(200, json=predictions())
        return super().handler(request)

    def psql(self, command: list[str], statement: str) -> str:
        if statement == sql.SQL10_14:
            assert "report_id=1" in command
            row = {
                "id": 1, "checkpoint": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car",
                "observed_utc": "2026-11-24T15:53:00.000000Z", "wait_minutes": "12.00",
                "source": "user_report", "quality_status": "accepted", "has_user": "t",
                "is_guest": "f", "role": "user", "created_utc": self.stored_at,
            }  # fmt: skip
            return csv_text([row])
        return super().psql(command, statement)

    def run(self, command: list[str], **kwargs: Any) -> procs.Completed:
        if "screencap" in command and "madeup_report_stored" in str(kwargs.get("output_file")):
            # made-up: the app's (stand-in) report is in the table from this moment on
            self.wait_rows = 1
            self.stored_at = self.utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return super().run(command, **kwargs)


def app_path_run(tmp_path: Path, flutter_output: str) -> tuple[Any, AppPathWorld]:
    fake = AppPathWorld(tmp_path, flutter_output)
    world = fake.world()
    options = p10_main.parse_arguments(
        ["--mode=e2e", "--emulator=emulator-5554", "--run-name=madeup_app", "--who=madeup tester",
         f"--work-dir={tmp_path}"],
        environ=world.environ,
        now=fake.utcnow(),
    )  # fmt: skip
    run = p10_main.E2ERun(options, world)
    run.refuse_or_prepare()
    run.step11_snapshot = (traffic(), predictions())
    run.steps_12_to_14()
    return run, fake


def test_t10e06_steps_12_to_14_through_the_app(tmp_path: Path) -> None:
    output = marker_output(closed=False, report=True, shots=E2E_SHOTS)
    run, fake = app_path_run(tmp_path, output)
    results = [run.record.step(number).result for number in (12, 13, 14)]
    assert results == ["pass", "pass", "pass"], [run.record.step(n).note for n in (12, 13, 14)]
    assert run.record.step(13).note == steps.NOTE_STEP13_APP
    assert run.record.step(14).row_ids["wait_observations"]["ids"] == [1]
    assert run.record.step(12).note.startswith("Every congestion level, score and forecast class")
    # with an emulator there is no fall-back to the API path: the helper posted nothing
    assert [request.method for request in fake.requests if request.method != "GET"] == []
    started = [" ".join(call["command"]) for call in fake.os.popen_calls]
    assert len(started) == 1 and "integration_test/p10_e2e_test.dart" in started[0]
    shots = sorted(path.name for path in (tmp_path / "madeup_app" / "screenshots").iterdir())
    assert shots == [
        "test_mode_p10_madeup_app_01_home.png",
        "test_mode_p10_madeup_app_02_settings.png",
        "test_mode_p10_madeup_app_03_report_form.png",
        "test_mode_p10_madeup_app_04_madeup_report_filled.png",
        "test_mode_p10_madeup_app_05_madeup_report_stored.png",
        "test_mode_p10_madeup_app_07_checkpoint_detail.png",
    ]
    # the second guard ran before the integration test was started (G10-4)
    guards = [call for call in fake.runs if call["command"][-1].endswith("child_guard.py")]
    assert len(guards) == 2
    # the answers the page "All checkpoints" was compared with are saved (read when the app
    # showed that page; the folder and the file names keep the word "home")
    saved = sorted(path.name for path in (tmp_path / "madeup_app" / "samples_home").iterdir())
    assert saved == [
        "P10_TEST_MADEUP__home_snapshot_1__predictions_current.json",
        "P10_TEST_MADEUP__home_snapshot_1__traffic_current.json",
    ]
    # R26: what the record says was done and read names that page, not Home
    assert run.record.step(12).what == (
        "The app on the emulator; the page All checkpoints (opened from Home) compared with the API"
    )
    for name in saved:
        content = json.loads(
            (tmp_path / "madeup_app" / "samples_home" / name).read_text(encoding="ascii")
        )
        assert content["read"] == (
            "by the helper when the app showed the page All checkpoints (step 12)"
        )
    evidence = " ".join(run.record.step(12).evidence)
    assert "RUN/samples_home" in evidence and steps.SHOTS_SENTENCE in evidence
    assert steps.SHOTS_SENTENCE in run.record.step(13).evidence


def test_t10e06_a_failed_app_test_fails_step_13_and_step_14_is_not_run(tmp_path: Path) -> None:
    # every marker was printed, but the test itself failed afterwards
    output = marker_output(closed=False, report=True, shots=E2E_SHOTS).replace(
        "All tests passed!", "Some tests failed."
    )
    run, fake = app_path_run(tmp_path, output)
    assert run.record.step(12).result == "pass"  # step 12 keeps its result
    assert run.record.step(13).result == "fail"
    assert run.record.step(14).result == "not_run"
    assert run.record.step(14).note == "step 13 gave no report id"
    assert [request.method for request in fake.requests if request.method != "GET"] == []


def test_t10e06_a_waiting_time_on_the_home_screen_fails_step_12(tmp_path: Path) -> None:
    output = marker_output(closed=False, report=True, shots=E2E_SHOTS).replace(
        json.dumps(NULL_WAIT), json.dumps("Waiting time: 23.5 min")
    )
    run, _ = app_path_run(tmp_path, output)
    assert run.record.step(12).result == "fail"
    assert run.record.step(12).note == "a waiting time is on screen in a test-mode run"


# ---------------------------------------------------------------------
# T10E-01 (whole helper): the writing mode refuses any other database or mode
# ---------------------------------------------------------------------
class OtherDatabaseWorld(FakeWorld):
    """A made-up PC whose settings do NOT lead to the test database in test mode."""

    def __init__(self, tmp_path: Path, guard_output: str, guard_code: int) -> None:
        super().__init__(tmp_path, "")
        self.guard_output = guard_output
        self.guard_code = guard_code

    def run(self, command: list[str], **kwargs: Any) -> procs.Completed:
        text = " ".join(str(part) for part in command)
        if text.endswith("child_guard.py"):
            self.runs.append({"command": [str(part) for part in command], **kwargs})
            return procs.Completed(self.guard_code, self.guard_output, False, 0.5)
        return super().run(command, **kwargs)


def guard_says(database: str, mode: str = "test", started: str = SERVER_START) -> str:
    return (
        f"P10-GUARD ok app_env={mode} database_mode={mode} database={database} "
        f"server_started={started}\n"
    )


@pytest.mark.parametrize(
    ("guard_output", "guard_code"),
    [
        ("P10-GUARD refused: database_mode is 'real', not 'test'\n", 2),
        ("P10-GUARD refused: demonstration mode is on\n", 2),
        ("P10-GUARD refused: APP_ENV=test, but the connection is to 'causeway_traffic'\n", 2),
        (guard_says("causeway_traffic"), 0),  # the real database
        (guard_says("causeway_traffic_demo"), 0),
        (guard_says("postgres"), 0),
        (guard_says("causeway_traffic_test", mode="real"), 0),
        (guard_says("causeway_traffic_test", mode="demo"), 0),
        # the settings reach another PostgreSQL server than the container the checks read
        (guard_says("causeway_traffic_test", started="2026-11-01T00:00:00.000000Z"), 0),
        ("", 0),
        ("Traceback (most recent call last): made-up crash\n", 1),
    ],
)
def test_t10e01_the_writing_mode_refuses_any_other_database_or_mode(
    tmp_path: Path, guard_output: str, guard_code: int
) -> None:
    fake = OtherDatabaseWorld(tmp_path, guard_output, guard_code)
    code = p10_main.main(
        ["--mode=e2e", "--run-name=madeup_refused", f"--work-dir={tmp_path}", "--who=madeup"],
        world=fake.world(),
    )
    assert code == 2  # refused before anything was started or changed
    ran = "\n".join(" ".join(call["command"]) for call in fake.runs)
    for forbidden in ("alembic", "db_seed", "downgrade", "upgrade", "register", "scheduler"):
        assert forbidden not in ran, forbidden
    assert fake.os.popen_calls == []  # no API, no worker
    assert fake.requests == []  # no request to any API
    assert fake.os.killed == []
    assert any("REFUSED" in line for line in fake.said)
    assert any("nothing was started and nothing was changed" in line for line in fake.said)
    record = json.loads((tmp_path / "madeup_refused" / "record.json").read_text("ascii"))
    assert record["exit_code"] == 2
    assert {step["result"] for step in record["steps"]} == {"not_run"}


def test_t10e01_a_guard_that_fails_before_the_report_stops_everything(tmp_path: Path) -> None:
    """G10-4: the second guard (before the first report) fails -> exit code 5."""
    fake = AppPathWorld(tmp_path, "")
    world = fake.world()
    options = p10_main.parse_arguments(
        ["--mode=e2e", "--run-name=madeup_guard2", "--who=madeup", f"--work-dir={tmp_path}"],
        environ=world.environ,
        now=fake.utcnow(),
    )
    run = p10_main.E2ERun(options, world)
    run.refuse_or_prepare()  # the first guard accepts
    plain_run = fake.run

    def run_with_changed_settings(command: list[str], **kwargs: Any) -> procs.Completed:
        if " ".join(str(part) for part in command).endswith("child_guard.py"):
            return procs.Completed(0, guard_says("causeway_traffic", mode="real"), False, 0.5)
        return plain_run(command, **kwargs)

    run.tools.run = run_with_changed_settings
    with pytest.raises(guard.GuardFailed):
        run.steps_12_to_14()
    assert [request for request in fake.requests if request.method == "POST"] == []
    source = (PROJECT_ROOT / "scripts" / "p10" / "main.py").read_text(encoding="utf-8")
    handler = source.split("except guard.GuardFailed as failure:", 1)[1][:200]
    assert "code = 5" in handler


def test_flutter_commands_run_gradle_without_a_daemon() -> None:
    """Integration step: no Gradle daemon is left in memory by a flutter command."""

    class Tools:
        def __init__(self, parent: dict[str, str]) -> None:
            self.parent = parent

        def environment(self) -> dict[str, str]:
            return dict(self.parent)

    plain = app_step.flutter_environment(Tools({"APP_ENV": "test"}))
    assert plain == {"APP_ENV": "test", "GRADLE_OPTS": "-Dorg.gradle.daemon=false"}
    # an option the parent already has is kept, and nothing is added twice
    kept = app_step.flutter_environment(Tools({"GRADLE_OPTS": "-Dmadeup.option=1"}))
    assert kept["GRADLE_OPTS"] == "-Dmadeup.option=1 -Dorg.gradle.daemon=false"
    again = app_step.flutter_environment(Tools(kept))
    assert again["GRADLE_OPTS"] == kept["GRADLE_OPTS"]


def full_run_with_memory(tmp_path: Path, free_mb: int) -> tuple[int, FakeWorld]:
    fake = FakeWorld(tmp_path, "")
    fake.os.available_memory = lambda: free_mb * 1024**2  # type: ignore[method-assign]
    code = p10_main.main(
        ["--mode=e2e", "--emulator=emulator-5554", "--run-name=madeup_full",
         f"--work-dir={tmp_path}", "--who=madeup tester"],
        world=fake.world(),
    )  # fmt: skip
    return code, fake


def test_a_full_run_is_refused_below_one_gigabyte(tmp_path: Path) -> None:
    """Review finding: the owner's real collector keeps room while a full run works."""
    code, fake = full_run_with_memory(tmp_path, 900)
    assert code == 2
    assert fake.os.popen_calls == []  # nothing was started
    assert not any("alembic" in " ".join(call["command"]) for call in fake.runs)
    assert any("less than 1 GB" in line and "(900 MB)" in line for line in fake.said)
    assert not (tmp_path / "madeup_full").exists()


# ---------------------------------------------------------------------
# The owner's real system during a run: a real poll that failed, real
# forecast rows answered by the fallback (read-only counts, MADE-UP here)
# ---------------------------------------------------------------------
def test_a_failed_real_poll_or_new_fallback_rows_are_said_loudly(tmp_path: Path) -> None:
    output = marker_output(shots=("madeup_report_refused_entry_closed",))
    fake = FakeWorld(tmp_path, output)
    fake.real_activity = {
        "collect_images_finished": 9,
        "collect_images_failed": 2,
        "forecast_cycles": 1,
        "forecast_fallback_rows": 16,
    }
    code = p10_main.main(
        ["--mode=e2e", "--app-rehearsal", "--emulator=emulator-5554", "--run-name=madeup_loud",
         f"--work-dir={tmp_path}", "--who=madeup tester"],
        world=fake.world(),
    )  # fmt: skip
    assert code == 0  # information for the owner: it does not change the result of the run
    record = json.loads((tmp_path / "madeup_loud" / "record.json").read_text("ascii"))
    loud = record["owner_system"]["LOUD"]
    assert loud.startswith("OWNER SYSTEM CHANGED DURING THE RUN: ")
    assert "2 real collect_images run(s) FAILED during the run" in loud
    assert "16 real forecast row(s) were answered by the FALLBACK during the run" in loud
    assert any("OWNER SYSTEM CHANGED" in line for line in fake.said)
    assert record["owner_system"]["real_collect_images_runs_failed_during_the_run"] == 2


# ---------------------------------------------------------------------
# The exit codes 2, 4 and 5, by RUNNING execute() (not by reading its text)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("error", "code", "closing", "reason"),
    [
        (guard.GuardFailed("made-up: the API log names another mode or database"), 5,
         "GUARD FAILED", "a guard failed"),
        (KeyboardInterrupt(), 4, "STOPPED by Ctrl+C", "the run was stopped by Ctrl+C"),
        (RuntimeError("made-up crash"), 4, "STOPPED by an unexpected error: RuntimeError",
         "the run was stopped by an unexpected error"),
        (p10_main.Refused("made-up refusal of the clean start"), 2, "REFUSED",
         "the run was refused"),
    ],
)  # fmt: skip
def test_execute_stops_everything_and_returns_the_exit_code(
    tmp_path: Path, error: BaseException, code: int, closing: str, reason: str
) -> None:
    """The API of step 2 is up when the run is stopped: execute() must stop it by its
    recorded id, write the record and return the code of the contract."""
    fake = FakeWorld(tmp_path, "")
    world = fake.world()
    options = p10_main.parse_arguments(
        ["--mode=e2e", "--run-name=madeup_stop", "--who=madeup tester", f"--work-dir={tmp_path}"],
        environ=world.environ,
        now=fake.utcnow(),
    )
    run = p10_main.E2ERun(options, world)

    def body() -> None:
        run.owner_start = run.owner_snapshot()
        run.step1()
        run.step2()
        assert run.tools.book.is_running("api_1")
        raise error

    run.body = body  # type: ignore[method-assign]
    assert run.execute() == code
    record = json.loads((tmp_path / "madeup_stop" / "record.json").read_text("ascii"))
    assert record["exit_code"] == code
    markdown = (tmp_path / "madeup_stop" / "record.md").read_text("ascii")
    assert closing in markdown and f"Exit code: {code}" in markdown
    results = [step["result"] for step in record["steps"]]
    assert results[0] == "pass_verified_not_started" and results[1] == "pass"
    assert results[2:] == ["not_run"] * 12
    assert {step["note"] for step in record["steps"][2:]} == {reason}
    # every check has a line and none of them passed
    wanted = {"X10-1", "X10-2", "X10-3", "X10-4a", "X10-4b"}
    assert {check["id"] for check in record["checks"]} == wanted | {"ST10-4"}
    assert all(c["result"] == "not_run" for c in record["checks"] if c["id"] in wanted)
    # the API of step 2 was stopped (cleanly, through its stop file) and nothing was posted
    assert record["processes"][0]["role"] == "api_1"
    assert record["processes"][0]["state"] == "stopped"
    assert not run.tools.book.is_running("api_1")
    assert fake.os.killed == [] and 18540 in fake.os.processes
    assert [request for request in fake.requests if request.method == "POST"] == []
    assert any(f"exit code {code}" in line for line in fake.said)


@pytest.mark.parametrize(("free_mb", "warned"), [(400, True), (2900, True), (8192, False)])
def test_low_memory_is_a_loud_warning_not_a_refusal(
    tmp_path: Path, free_mb: int, warned: bool
) -> None:
    """Integration step: below 3 GB free the helper warns and records, it does not refuse."""
    output = marker_output(shots=("madeup_report_refused_entry_closed",))
    fake = FakeWorld(tmp_path, output)
    fake.os.available_memory = lambda: free_mb * 1024**2  # type: ignore[method-assign]
    code = p10_main.main(
        ["--mode=e2e", "--app-rehearsal", "--emulator=emulator-5554", "--run-name=madeup_m",
         f"--work-dir={tmp_path}", "--who=madeup tester"],
        world=fake.world(),
    )  # fmt: skip
    assert code == 0, fake.said
    assert any("LOW MEMORY" in line for line in fake.said) is warned
    assert any(f"emulator booted: {free_mb} MB" in line for line in fake.said)
    record = json.loads((tmp_path / "madeup_m" / "record.json").read_text(encoding="utf-8"))
    assert record["options"]["free_memory_mb_at_start"] == free_mb
    assert ("free_memory_note" in record["options"]) is warned


def test_too_little_memory_is_still_refused(tmp_path: Path) -> None:
    """Below 0.25 GB nothing is started."""
    fake = FakeWorld(tmp_path, "")
    fake.os.available_memory = lambda: 200 * 1024**2  # type: ignore[method-assign]
    code = p10_main.main(
        ["--mode=e2e", "--app-rehearsal", "--emulator=emulator-5554", "--run-name=madeup_n",
         f"--work-dir={tmp_path}", "--who=madeup tester"],
        world=fake.world(),
    )  # fmt: skip
    assert code == 2
    assert fake.os.popen_calls == []
    assert any("0.25 GB" in line for line in fake.said)
