"""Phase 10 helper: the pass rules of the 14 steps and of the extra checks.

Contract tests T10E-06, T10E-09, T10E-10, T10E-12 (the X10-2 part) and T10E-17
(scripts/p10/steps.py and prepare.py).

Every rule is a pure function, so each test hands it MADE-UP rows, log text or
API answers and looks at the verdict. No database, no network, no process: the
clean start is exercised with a fake runner that only records the commands.
Every id, time, count and answer below is MADE-UP test input; none of it is a
measurement, and a made-up report is never a waiting time of anything.
"""

import copy
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from p10 import guard, prepare, procs, sql, steps  # noqa: E402
from p10 import main as p10_main  # noqa: E402

T0: str = "2026-11-24T16:20:01.000000Z"  # made-up times
CAPTURED: str = "2026-11-24T16:16:17.000000Z"
GENERATED: str = "2026-11-24T16:22:04.493513Z"


# ---------------------------------------------------------------------
# Builders of made-up rows
# ---------------------------------------------------------------------
def log_row(row_id: int, job: str, source: str, status: str = "success", **more: Any) -> dict:
    row = {
        "id": str(row_id),
        "job_name": job,
        "source": source,
        "status": status,
        "http_status": "200",
        "records_fetched": "6",
        "records_inserted": "6",
        "started_utc": T0,
        "finished_utc": T0,
    }
    row.update({key: str(value) for key, value in more.items()})
    return row


def full_log() -> list[dict]:
    return [
        log_row(1, "sync_weather", "open_meteo", records_fetched=2, records_inserted=2),
        log_row(2, "collect_images", "datagovsg"),
        log_row(3, "sync_holidays", "nager_date", records_fetched=44, records_inserted=26),
        log_row(4, "sync_holidays", "holidays_library", records_fetched=43, records_inserted=43),
        log_row(5, "sync_holidays", "school_calendar_csv", records_fetched=37, records_inserted=37),
    ]


def image_rows(count: int = 6, processed: int = 2) -> list[dict]:
    cameras = ["2701", "4703", "2702", "2704", "4712", "4713"]
    return [
        {
            "id": str(index + 1),
            "camera": cameras[index % 6],
            "status": "processed" if index < processed else "pending",
            "captured_utc": CAPTURED,
            "fetched_utc": T0,
            "has_file": "t",
            "file_size_bytes": "150000",
            "collection_log_id": "2",
        }
        for index in range(count)
    ]


def record_rows(count: int = 4) -> list[dict]:
    return [
        {
            "id": str(index + 1),
            "image_id": str(index // 2 + 1),
            "camera_region_id": str(index + 1),
            "region": f"madeup_region_{index + 1}",
            "camera": "2701" if index < 2 else "4703",
            "direction": "SG_TO_MY" if index % 2 == 0 else "MY_TO_SG",
            "observed_utc": CAPTURED,
            "captured_utc": CAPTURED,
            "total": "2",
            "score_is_null": "t",
            "detector_model_version_id": "1",
            "data_source": "real",
            "created_utc": "2026-11-24T16:20:02.500000Z",
        }
        for index in range(count)
    ]


def prediction_rows() -> list[dict]:
    """The 32 rows of one made-up cycle: 16 of the camera checkpoints and 16 paired."""
    rows = []
    row_id = 0
    basis = (
        "class only; calibrated class set spans 1 class(es); capped LOW: historical average "
        "used as fallback (inputs_fail_gap_rule)"
    )
    for checkpoint in ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK"):
        for direction in ("SG_TO_MY", "MY_TO_SG"):
            for horizon in (0, 30, 60, 120):
                row_id += 1
                paired = checkpoint in ("JB_CIQ", "SECOND_LINK")
                target = datetime(2026, 11, 24, 16, 15, tzinfo=UTC) + timedelta(minutes=horizon)
                rows.append(
                    {
                        "id": str(row_id),
                        "checkpoint": checkpoint,
                        "direction": direction,
                        "horizon_minutes": str(horizon),
                        "generated_utc": GENERATED,
                        "target_utc": target.strftime("%Y-%m-%dT%H:%M:%S.000000Z"),
                        "method": "paired_estimate" if paired else "historical_average",
                        "model_version_id": "2",
                        "input_traffic_record_id": "" if paired else "3",
                        "input_is_traffic_row": "f" if paired else "t",
                        "wait_is_null": "t",
                        "congestion_level": "LOW",
                        "confidence_level": "LOW",
                        "confidence_basis": basis,
                        "data_source": "real",
                    }
                )
    return rows


def direction_block(
    status: str = "ok", generated: str | None = "2026-11-24T16:22:04.493513Z"
) -> dict:
    return {
        "status": status,
        "generated_at": generated,
        "horizons": [{"horizon_minutes": value} for value in (0, 30, 60, 120)],
    }


def predictions_body() -> dict:
    return {
        "checkpoints": [
            {
                "checkpoint_code": code,
                "directions": [
                    dict(direction_block(), direction="SG_TO_MY"),
                    dict(direction_block(), direction="MY_TO_SG"),
                ],
            }
            for code in ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
        ]
    }


def traffic_body() -> dict:
    def block(code: str, direction: str) -> dict:
        if code in ("JB_CIQ", "SECOND_LINK"):
            return {"direction": direction, "status": "no_camera", "counts": None}
        return {"direction": direction, "status": "ok", "counts": {"total": 2}}

    return {
        "checkpoints": [
            {
                "checkpoint_code": code,
                "directions": [block(code, "SG_TO_MY"), block(code, "MY_TO_SG")],
            }
            for code in ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
        ]
    }


def step11_answers() -> dict[str, tuple[int, Any]]:
    answers: dict[str, tuple[int, Any]] = {name: (200, {}) for name, _ in steps.STEP11_REQUESTS}
    answers["predictions_current"] = (200, predictions_body())
    answers["traffic_current"] = (200, traffic_body())
    answers["health_models"] = (
        200,
        {
            "status": "mismatch",
            "latest_predictions": {"generated_at": "2026-11-24T16:22:04.493513Z"},
        },
    )
    return answers


# ---------------------------------------------------------------------
# T10E-06: steps 1 to 5
# ---------------------------------------------------------------------
def test_t10e06_step1_is_never_plain_pass() -> None:
    verdict = steps.rule_step1(
        status_text="Up 3 hours (healthy)",
        pg_isready_code=0,
        database="causeway_traffic_test",
        counts_problem=None,
    )
    assert verdict.result == "pass_verified_not_started"
    for bad in (
        {"status_text": "Up 3 hours (unhealthy)"},
        {"status_text": ""},
        {"pg_isready_code": 2},
        {"database": "causeway_traffic"},
        {"counts_problem": "users holds 3 rows after the clean start, not 0"},
    ):
        arguments = {
            "status_text": "Up 3 hours (healthy)",
            "pg_isready_code": 0,
            "database": "causeway_traffic_test",
            "counts_problem": None,
        }
        arguments.update(bad)
        assert steps.rule_step1(**arguments).result == "fail", bad


def seed_counts() -> dict[str, dict[str, int | None]]:
    counts: dict[str, dict[str, int | None]] = {
        name: {"count": 0, "max_id": None} for name in sql.TABLE_NAMES
    }
    counts["locations"] = {"count": 4, "max_id": 4}
    counts["cameras"] = {"count": 6, "max_id": 6}
    return counts


def test_t10e06_clean_start_counts() -> None:
    assert steps.clean_counts_problem(seed_counts()) is None
    leftover = seed_counts()
    leftover["users"] = {"count": 3, "max_id": None}
    assert "users" in (steps.clean_counts_problem(leftover) or "")
    short = seed_counts()
    del short["weather_records"]
    assert steps.clean_counts_problem(short) is not None
    wrong_seed = seed_counts()
    wrong_seed["cameras"] = {"count": 5, "max_id": 5}
    assert "cameras" in (steps.clean_counts_problem(wrong_seed) or "")


def test_t10e06_step3_needs_a_finished_run_of_every_collector() -> None:
    assert steps.step3_state(full_log()) == ("pass", [])
    assert steps.rule_step3(start_line_seen=True, log_rows=full_log()).result == "pass"
    # a failed job fails step 3
    failed = full_log()
    failed[1] = log_row(2, "collect_images", "datagovsg", status="failed")
    assert steps.step3_state(failed)[0] == "fail"
    assert steps.rule_step3(start_line_seen=True, log_rows=failed).result == "fail"
    # a missing source is "waiting" while the helper waits, and a fail at the end
    missing = [row for row in full_log() if row["source"] != "school_calendar_csv"]
    assert steps.step3_state(missing) == ("waiting", ["sync_holidays/school_calendar_csv"])
    assert steps.rule_step3(start_line_seen=True, log_rows=missing).result == "fail"
    # a run that is still running is not finished
    running = full_log()
    running[0] = log_row(1, "sync_weather", "open_meteo", status="running", finished_utc="")
    assert steps.step3_state(running)[0] == "waiting"
    # without the test-mode start line of the worker nothing passes
    assert steps.rule_step3(start_line_seen=False, log_rows=full_log()).result == "fail"
    verdict = steps.rule_step3(start_line_seen=True, log_rows=full_log())
    assert verdict.row_ids["api_collection_logs"]["ids"] == [1, 2, 3, 4, 5]


def test_t10e06_step4_a_partial_poll_passes() -> None:
    logs = full_log()
    logs[1] = log_row(
        2, "collect_images", "datagovsg", status="partial", records_fetched=5, records_inserted=5
    )
    verdict = steps.rule_step4(
        log_rows=logs, image_rows=image_rows(5), files_on_disk=5, bytes_on_disk=800_000
    )
    assert verdict.result == "pass"
    assert "partial" in verdict.note and "F10" in verdict.note
    assert verdict.row_ids["traffic_images"]["count"] == 5
    ok = steps.rule_step4(
        log_rows=full_log(), image_rows=image_rows(6), files_on_disk=6, bytes_on_disk=1_000_000
    )
    assert ok.result == "pass" and ok.note == ""


def test_t10e06_step4_its_proof_time_is_the_download_not_the_camera_time() -> None:
    """Review finding: the camera's timestamp can lie BEFORE the start of the run."""
    rows = image_rows(6)
    for index, row in enumerate(rows):
        row["captured_utc"] = "2026-11-24T16:14:57.000000Z"  # made-up: before the run started
        row["fetched_utc"] = f"2026-11-24T16:19:5{index}.250000Z"
    verdict = steps.rule_step4(
        log_rows=full_log(), image_rows=rows, files_on_disk=6, bytes_on_disk=1_000_000
    )
    assert verdict.result == "pass"
    proof = verdict.row_ids["traffic_images"]
    assert proof["time_first_utc"] == "2026-11-24T16:19:50.250000Z"
    assert proof["time_last_utc"] == "2026-11-24T16:19:55.250000Z"
    assert proof["time_is"] == "fetched_at (the download by this run)"
    assert proof["captured_first_utc"] == proof["captured_last_utc"] == rows[0]["captured_utc"]
    said = " ".join(verdict.evidence)
    assert "downloaded by this run (fetched_at) 2026-11-24T16:19:50.250000Z" in said
    assert "a camera timestamp may be older than the run" in said
    # a frame without a download time cannot prove that this run fetched it
    rows[2]["fetched_utc"] = ""
    missing = steps.rule_step4(
        log_rows=full_log(), image_rows=rows, files_on_disk=6, bytes_on_disk=1_000_000
    )
    assert missing.result == "fail"
    assert missing.note == "frames without a download time (fetched_at): ids ['3']"


def test_t10e06_step4_failures() -> None:
    logs = full_log()
    base = {"image_rows": image_rows(6), "files_on_disk": 6, "bytes_on_disk": 1}
    failed = copy.deepcopy(logs)
    failed[1]["status"] = "failed"
    assert steps.rule_step4(log_rows=failed, **base).result == "fail"
    nothing = copy.deepcopy(logs)
    nothing[1]["records_inserted"] = "0"
    assert steps.rule_step4(log_rows=nothing, **base).result == "fail"
    no_poll = [row for row in logs if row["job_name"] != "collect_images"]
    assert steps.rule_step4(log_rows=no_poll, **base).result == "fail"
    # the number of files on disk must equal the number of rows
    assert (
        steps.rule_step4(
            log_rows=logs, image_rows=image_rows(6), files_on_disk=5, bytes_on_disk=1
        ).result
        == "fail"
    )
    without_file = image_rows(6)
    without_file[3]["has_file"] = "f"
    assert (
        steps.rule_step4(
            log_rows=logs, image_rows=without_file, files_on_disk=6, bytes_on_disk=1
        ).result
        == "fail"
    )


def test_t10e06_step5_reads_rows_not_log_rows() -> None:
    weather = [{"source": "open_meteo", "n": "2", "first_id": "1", "last_id": "2"}]
    holidays = [
        {"country_code": "MY", "source": "holidays_library", "n": "43", "first_id": "27",
         "last_id": "69"},
        {"country_code": "SG", "source": "nager_date", "n": "26", "first_id": "1", "last_id": "26"},
    ]  # fmt: skip
    school = [{"country_code": "SG", "n": "18", "first_id": "1", "last_id": "18"}]
    verdict = steps.rule_step5(weather_rows=weather, holiday_rows=holidays, school_rows=school)
    assert verdict.result == "pass"
    assert verdict.row_ids["holiday_records"] == {"first": 1, "last": 69, "count": 69}
    for empty in ("weather_rows", "holiday_rows", "school_rows"):
        arguments = {"weather_rows": weather, "holiday_rows": holidays, "school_rows": school}
        arguments[empty] = []
        assert steps.rule_step5(**arguments).result == "fail", empty


def test_t10e06_step5_needs_a_row_from_every_source_it_names() -> None:
    """Review finding: rows of the LOCAL library alone must not pass "retrieve ... data"."""
    weather = [{"source": "open_meteo", "n": "2", "first_id": "1", "last_id": "2"}]
    library = {"country_code": "MY", "source": "holidays_library", "n": "43", "first_id": "1",
               "last_id": "43"}  # fmt: skip
    nager = {"country_code": "SG", "source": "nager_date", "n": "26", "first_id": "44",
             "last_id": "69"}  # fmt: skip
    school = [{"country_code": "SG", "n": "18", "first_id": "1", "last_id": "18"}]
    # nothing came from the networked holiday source
    only_local = steps.rule_step5(weather_rows=weather, holiday_rows=[library], school_rows=school)
    assert only_local.result == "fail"
    assert only_local.note == "holiday_records holds no row from the source nager_date"
    # nothing came from the library
    only_net = steps.rule_step5(weather_rows=weather, holiday_rows=[nager], school_rows=school)
    assert only_net.note == "holiday_records holds no row from the source holidays_library"
    # weather rows of another source than Open-Meteo
    other = [{"source": "madeup_source", "n": "2", "first_id": "1", "last_id": "2"}]
    wrong = steps.rule_step5(weather_rows=other, holiday_rows=[library, nager], school_rows=school)
    assert wrong.note == "weather_records holds no row from the source open_meteo"
    good = steps.rule_step5(weather_rows=weather, holiday_rows=[library, nager], school_rows=school)
    assert good.result == "pass"


# ---------------------------------------------------------------------
# T10E-06: steps 6 and 7
# ---------------------------------------------------------------------
WORKER_LOG: str = (
    "2026-11-24 16:19:48 INFO app.workers.startup scheduler starting: app_env=test "
    "database_mode=test database=causeway_traffic_test traffic_image_source=datagovsg\n"
    "2026-11-24 16:20:00 INFO app.services.detection_service detection ready: "
    "detector=yolov10n-coco-1280-p1 threads=4 imgsz=1280 conf=0.25 pool=on\n"
    "2026-11-24 16:20:00 INFO app.services.detection_service detection finished: "
    "frames_analysed=0 rows_written=0\n"
    "2026-11-24 16:20:02 INFO app.services.detection_service detection finished: "
    "frames_analysed=2 rows_written=4\n"
)


def test_t10e06_step6_needs_the_detector_and_an_analysed_frame() -> None:
    verdict = steps.rule_step6(worker_log=WORKER_LOG, image_rows=image_rows(), fixture_regions=True)
    assert verdict.result == "pass"
    assert "pending" in verdict.note and "by design" in verdict.note
    assert any("frames_analysed=2" in line for line in verdict.evidence)
    only_zero = WORKER_LOG.replace("frames_analysed=2", "frames_analysed=0")
    assert (
        steps.rule_step6(worker_log=only_zero, image_rows=image_rows(), fixture_regions=True).result
        == "fail"
    )
    no_ready = WORKER_LOG.replace("detection ready", "detection not loaded")
    assert (
        steps.rule_step6(worker_log=no_ready, image_rows=image_rows(), fixture_regions=True).result
        == "fail"
    )
    none_processed = image_rows(6, processed=0)
    assert (
        steps.rule_step6(
            worker_log=WORKER_LOG, image_rows=none_processed, fixture_regions=True
        ).result
        == "fail"
    )


def test_t10e06_step7_every_feature_row_is_complete() -> None:
    verdict = steps.rule_step7(record_rows=record_rows(), detector_id=1, duplicate_rows=[])
    assert verdict.result == "pass"
    assert verdict.note == steps.NOTE_STEP7
    proof = verdict.row_ids["traffic_records"]
    assert (proof["first"], proof["last"], proof["count"]) == (1, 4, 4)
    assert proof["ids"] == [1, 2, 3, 4] and proof["time_first_utc"]
    assert steps.rule_step7(record_rows=[], detector_id=1, duplicate_rows=[]).result == "fail"
    for key, value in (
        ("image_id", ""),
        ("camera_region_id", ""),
        ("observed_utc", "2026-11-24T16:16:18.000000Z"),  # not the capture time
        ("detector_model_version_id", "9"),
        ("data_source", "synthetic"),
    ):
        rows = record_rows()
        rows[2][key] = value
        assert (
            steps.rule_step7(record_rows=rows, detector_id=1, duplicate_rows=[]).result == "fail"
        ), key
    duplicate = [{"image_id": "1", "camera_region_id": "1", "n": "2"}]
    assert (
        steps.rule_step7(record_rows=record_rows(), detector_id=1, duplicate_rows=duplicate).result
        == "fail"
    )
    assert (
        steps.rule_step7(record_rows=record_rows(), detector_id=None, duplicate_rows=[]).result
        == "fail"
    )


# ---------------------------------------------------------------------
# T10E-06: steps 8 to 11
# ---------------------------------------------------------------------
def history_body(start: str, end: str, status: str = "ok") -> dict:
    return {
        "directions": [
            {
                "direction": "SG_TO_MY",
                "status": status,
                "buckets": [{"bucket_start": start, "bucket_end": end}],
            }
        ]
    }


def test_t10e06_step8_a_bucket_must_cover_a_step7_row() -> None:
    covering = history_body("2026-11-24T16:15:00Z", "2026-11-24T16:20:00Z")
    answers = {"WOODLANDS": (200, covering), "TUAS": (200, {"directions": []})}
    verdict = steps.rule_step8(answers=answers, record_rows=record_rows())
    assert verdict.result == "pass"
    assert verdict.row_ids["traffic_records"]["ids"] == [1, 2, 3, 4]
    other = history_body("2026-11-24T16:00:00Z", "2026-11-24T16:05:00Z")
    assert (
        steps.rule_step8(
            answers={"WOODLANDS": (200, other), "TUAS": (200, other)}, record_rows=record_rows()
        ).result
        == "fail"
    )
    not_ok = history_body("2026-11-24T16:15:00Z", "2026-11-24T16:20:00Z", "no_confirmed_region")
    assert (
        steps.rule_step8(
            answers={"WOODLANDS": (200, not_ok), "TUAS": (200, not_ok)}, record_rows=record_rows()
        ).result
        == "fail"
    )
    assert (
        steps.rule_step8(
            answers={"WOODLANDS": (200, covering), "TUAS": (500, None)}, record_rows=record_rows()
        ).result
        == "fail"
    )


CYCLE_LINE: str = (
    "P10-CYCLE outcome=no_new_frames anchor=2026-11-24T16:10:00.000000Z "
    "generated_at=2026-11-24T16:20:23.000000Z rows_written=0 serving=none\n"
    "P10-CYCLE outcome=written anchor=2026-11-24T16:15:00.000000Z "
    f"generated_at={GENERATED} rows_written=32 serving=random_forest/madeup-p10-r1 "
    "fallback_pairs=WOODLANDS/SG_TO_MY unavailable_pairs=none\n"
)


def test_t10e06_step9_needs_a_written_cycle_of_32_rows() -> None:
    verdict = steps.rule_step9(exit_code=0, output=CYCLE_LINE, timed_out=False)
    assert verdict.result == "pass" and verdict.note == steps.NOTE_STEP9
    cycle = steps.parse_cycle_line(CYCLE_LINE)
    assert cycle and cycle["generated_at"] == GENERATED
    assert sql.check_time(cycle["generated_at"]) == GENERATED
    waiting = CYCLE_LINE.splitlines()[0] + "\n"
    assert steps.rule_step9(exit_code=4, output=waiting, timed_out=False).result == "fail"
    short = CYCLE_LINE.replace("rows_written=32", "rows_written=16")
    assert steps.rule_step9(exit_code=0, output=short, timed_out=False).result == "fail"
    assert steps.rule_step9(exit_code=2, output="refused: demo\n", timed_out=False).result == "fail"
    assert steps.rule_step9(exit_code=None, output=CYCLE_LINE, timed_out=True).result == "fail"


def test_t10e06_step9_says_who_answered() -> None:
    lines, all_fallback = steps.who_answered(prediction_rows(), "random_forest/madeup-p10-r1")
    assert all_fallback is True and len(lines) == 4
    assert all("FALLBACK" in line and "inputs_fail_gap_rule" in line for line in lines)
    served = prediction_rows()
    for row in served:
        if row["checkpoint"] == "WOODLANDS":
            row["confidence_basis"] = "class only; calibrated class set spans 1 class(es)"
            row["method"] = "random_forest"
    lines, all_fallback = steps.who_answered(served, "random_forest/madeup-p10-r1")
    assert all_fallback is False
    assert "serving model (random_forest/madeup-p10-r1)" in lines[0]
    assert "FALLBACK" in lines[2]


def test_t10e06_step10_exactly_32_linked_rows_without_a_waiting_time() -> None:
    verdict = steps.rule_step10(prediction_rows=prediction_rows(), duplicate_rows=[])
    assert verdict.result == "pass" and verdict.note == steps.NOTE_STEP10
    proof = verdict.row_ids["prediction_results"]
    assert (proof["first"], proof["last"], proof["count"]) == (1, 32, 32)
    assert proof["generated_at"] == GENERATED
    assert proof["anchor"] == "2026-11-24T16:15:00.000000Z"
    assert proof["methods"] == ["historical_average", "paired_estimate"]

    # 31 rows fail step 10
    assert (
        steps.rule_step10(prediction_rows=prediction_rows()[:31], duplicate_rows=[]).result
        == "fail"
    )
    assert steps.rule_step10(prediction_rows=[], duplicate_rows=[]).result == "fail"
    # a waiting time that is not null fails step 10 (D10-4)
    with_wait = prediction_rows()
    with_wait[3]["wait_is_null"] = "f"
    verdict = steps.rule_step10(prediction_rows=with_wait, duplicate_rows=[])
    assert verdict.result == "fail" and "waiting time" in verdict.note
    # an input id that is no traffic_records row fails step 10
    orphan = prediction_rows()
    orphan[0]["input_is_traffic_row"] = "f"
    assert steps.rule_step10(prediction_rows=orphan, duplicate_rows=[]).result == "fail"
    no_input = prediction_rows()
    no_input[5]["input_traffic_record_id"] = ""
    assert steps.rule_step10(prediction_rows=no_input, duplicate_rows=[]).result == "fail"
    no_version = prediction_rows()
    no_version[20]["model_version_id"] = ""
    assert steps.rule_step10(prediction_rows=no_version, duplicate_rows=[]).result == "fail"
    wrong_split = prediction_rows()
    wrong_split[0]["method"] = "paired_estimate"
    assert steps.rule_step10(prediction_rows=wrong_split, duplicate_rows=[]).result == "fail"
    duplicate = [{"generated_at": GENERATED, "n": "2"}]
    assert (
        steps.rule_step10(prediction_rows=prediction_rows(), duplicate_rows=duplicate).result
        == "fail"
    )


def test_t10e06_step11_the_api_returns_the_cycle_of_step10() -> None:
    note = "levels are pipeline values"
    verdict = steps.rule_step11(answers=step11_answers(), generated_utc=GENERATED, levels_note=note)
    assert verdict.result == "pass" and verdict.note == note
    assert any("mismatch" in line for line in verdict.evidence)  # recorded, not a failure

    not_found = step11_answers()
    not_found["traffic_checkpoints"] = (404, None)
    assert (
        steps.rule_step11(answers=not_found, generated_utc=GENERATED, levels_note=note).result
        == "fail"
    )
    stale = step11_answers()
    stale["predictions_current"][1]["checkpoints"][1]["directions"][0]["status"] = "stale"
    assert (
        steps.rule_step11(answers=stale, generated_utc=GENERATED, levels_note=note).result == "fail"
    )
    other_cycle = step11_answers()
    assert (
        steps.rule_step11(
            answers=other_cycle, generated_utc="2026-11-24T16:27:04.000000Z", levels_note=note
        ).result
        == "fail"
    )
    three = step11_answers()
    three["predictions_current"][1]["checkpoints"].pop()
    assert (
        steps.rule_step11(answers=three, generated_utc=GENERATED, levels_note=note).result == "fail"
    )
    no_count = step11_answers()
    for checkpoint in no_count["traffic_current"][1]["checkpoints"]:
        for direction in checkpoint["directions"]:
            if direction["status"] == "ok":
                direction["status"] = "no_recent_data"
    assert (
        steps.rule_step11(answers=no_count, generated_utc=GENERATED, levels_note=note).result
        == "fail"
    )
    camera_at_jb = step11_answers()
    camera_at_jb["traffic_current"][1]["checkpoints"][2]["directions"][0]["status"] = "ok"
    assert (
        steps.rule_step11(answers=camera_at_jb, generated_utc=GENERATED, levels_note=note).result
        == "fail"
    )


# ---------------------------------------------------------------------
# T10E-06: steps 13 and 14 (every report here is MADE-UP test input)
# ---------------------------------------------------------------------
def stored(report_id: int = 1, status: str = "accepted") -> dict:
    return {"id": report_id, "quality_status": status, "wait_minutes": 12.0}


def test_t10e06_the_madeup_report_body_has_exactly_the_five_keys() -> None:
    now = datetime(2026, 11, 24, 16, 23, 41, 500000, tzinfo=UTC)
    body = steps.madeup_report_body(now)
    assert body == {
        "checkpoint": "WOODLANDS",
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "observed_at": "2026-11-24T15:53:00Z",
        "wait_minutes": 12,
    }
    assert isinstance(body["wait_minutes"], int)


def test_t10e06_step13_through_the_api() -> None:
    mine = (200, {"items": [{"id": 1}], "next_before_id": None})
    verdict = steps.rule_step13_api(first=(201, stored()), again=(200, stored()), my_reports=mine)
    assert verdict.result == "pass" and verdict.note == steps.NOTE_STEP13_API
    assert "MADE-UP" in verdict.note and "not the app" in verdict.note
    closed = (403, {"error": {"code": "observation_entry_closed"}})
    assert steps.rule_step13_api(first=closed, again=closed, my_reports=mine).result == "fail"
    pending = steps.rule_step13_api(
        first=(201, stored(status="pending")), again=(200, stored()), my_reports=mine
    )
    assert pending.result == "fail"
    second_new = steps.rule_step13_api(
        first=(201, stored()), again=(201, stored(2)), my_reports=mine
    )
    assert second_new.result == "fail"
    other_id = steps.rule_step13_api(first=(201, stored()), again=(200, stored(5)), my_reports=mine)
    assert other_id.result == "fail"
    not_listed = steps.rule_step13_api(
        first=(201, stored()), again=(200, stored()), my_reports=(200, {"items": []})
    )
    assert not_listed.result == "fail"


def test_t10e06_step13_in_the_app_has_no_fall_back_to_the_api_path() -> None:
    marker = {"id": 1, "title": "Report stored.", "wait_minutes": 12}
    good = steps.rule_step13_app(
        flutter_exit=0, all_tests_passed=True, report_marker=marker, report_shots_valid=True
    )
    assert good.result == "pass" and good.note == steps.NOTE_STEP13_APP
    assert "no person measured or sent anything" in good.note
    # a failed flutter test with all markers printed fails step 13
    failed = steps.rule_step13_app(
        flutter_exit=1, all_tests_passed=False, report_marker=marker, report_shots_valid=True
    )
    assert failed.result == "fail"
    assert (
        steps.rule_step13_app(
            flutter_exit=0, all_tests_passed=True, report_marker=None, report_shots_valid=True
        ).result
        == "fail"
    )
    already = dict(marker, title="This report was already stored. Nothing new was saved.")
    assert (
        steps.rule_step13_app(
            flutter_exit=0, all_tests_passed=True, report_marker=already, report_shots_valid=True
        ).result
        == "fail"
    )
    assert (
        steps.rule_step13_app(
            flutter_exit=0, all_tests_passed=True, report_marker=marker, report_shots_valid=False
        ).result
        == "fail"
    )
    # The emulator path of main.py never calls the API path (read as text).
    source = (PROJECT_ROOT / "scripts" / "p10" / "main.py").read_text(encoding="utf-8")
    app_part = source.split("def steps_12_13_app", 1)[1].split("def step13_api", 1)[0]
    assert "step13_api" not in app_part and ".post(" not in app_part


STEP13_START = datetime(2026, 11, 24, 16, 23, 40, tzinfo=UTC)
STEP13_END = datetime(2026, 11, 24, 16, 23, 43, tzinfo=UTC)


def report_row(**changes: str) -> dict:
    row = {
        "id": "1",
        "checkpoint": "WOODLANDS",
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "observed_utc": "2026-11-24T15:53:00.000000Z",
        "wait_minutes": "12.00",
        "source": "user_report",
        "quality_status": "accepted",
        "has_user": "t",
        "is_guest": "f",
        "role": "user",
        "created_utc": "2026-11-24T16:23:41.200000Z",
    }
    row.update(changes)
    return row


def step14(**changes: Any) -> steps.Verdict:
    arguments: dict[str, Any] = {
        "step13_result": "pass",
        "report_id": 1,
        "count_before": 0,
        "count_after": 1,
        "rows": [report_row()],
        "expected_observed_utc": "2026-11-24T15:53:00Z",
        "expected_wait_minutes": 12,
        "step13_started": STEP13_START,
        "step13_finished": STEP13_END,
    }
    arguments.update(changes)
    return steps.rule_step14(**arguments)


def test_t10e06_step14_reads_the_madeup_row_back() -> None:
    verdict = step14()
    assert verdict.result == "pass" and verdict.note == steps.NOTE_STEP14
    proof = verdict.row_ids["wait_observations"]
    assert proof["ids"] == [1] and proof["source"] == "user_report"
    assert proof["quality_status"] == "accepted" and proof["time_first_utc"]
    assert "MADE-UP" in verdict.note and "never a measured waiting time" in verdict.note


def test_t10e06_step14_is_not_run_without_a_report_id() -> None:
    for step13 in ("fail", "not_run"):
        verdict = step14(step13_result=step13, report_id=None, rows=[])
        assert verdict.result == "not_run" and verdict.note == "step 13 gave no report id"
    assert step14(report_id=None).result == "not_run"


@pytest.mark.parametrize(
    "changes",
    [
        {"count_before": 1},  # not 0 before step 13
        {"count_after": 2},  # the second POST stored a row
        {"count_after": 0},
        {"rows": []},
        {"rows": [report_row(quality_status="pending")]},  # a wrong status
        {"rows": [report_row(quality_status="flagged")]},
        {"rows": [report_row(is_guest="t")]},  # a wrong guest flag
        {"rows": [report_row(is_guest="")]},
        {"rows": [report_row(source="field_timing")]},
        {"rows": [report_row(checkpoint="TUAS")]},
        {"rows": [report_row(direction="MY_TO_SG")]},
        {"rows": [report_row(travel_mode="bus")]},
        {"rows": [report_row(wait_minutes="15.00")]},
        {"rows": [report_row(observed_utc="2026-11-24T15:54:00.000000Z")]},
        {"rows": [report_row(created_utc="2026-11-24T16:10:00.000000Z")]},  # outside step 13
    ],
)
def test_t10e06_step14_failures(changes: dict[str, Any]) -> None:
    assert step14(**changes).result == "fail"


# ---------------------------------------------------------------------
# T10E-09: the poll budget and the order of the restart check
# ---------------------------------------------------------------------
def test_t10e09_the_wrapper_deadline_keeps_the_poll_budget() -> None:
    # defaults: 300 s, 3 polls, restart check on -> 2 polls in the main stretch
    assert steps.worker_deadline_seconds(300, 3, False) == 570
    assert steps.main_stretch_polls(3, False) == 2
    # -MaxPolls 2 -> 1 poll in the main stretch
    assert steps.worker_deadline_seconds(300, 2, False) == 270
    # -SkipRestartCheck: all three polls belong to the main stretch
    assert steps.worker_deadline_seconds(300, 3, True) == 870
    assert steps.worker_deadline_seconds(120, 3, False) == 210
    # the worker of the restart check: one poll only, whatever the interval
    assert steps.restart_worker_deadline_seconds(300) == 270
    assert steps.restart_worker_deadline_seconds(120) == 120
    assert steps.restart_worker_deadline_seconds(600) == 570
    for interval in (120, 300, 600):
        assert steps.restart_worker_deadline_seconds(interval) < interval + 1
    assert steps.API_DEADLINE_SECONDS == 4800  # longer than the whole run (75 minutes)


def test_t10e09_external_requests_are_counted_from_the_log_rows() -> None:
    rows = full_log() + [
        log_row(6, "collect_images", "datagovsg", records_inserted=6),
        log_row(7, "sync_weather", "open_meteo", records_inserted=0),
        log_row(8, "collect_images", "datagovsg", records_inserted=0),
    ]
    counts = steps.external_requests(rows)
    assert counts["collect_images_polls"] == 3
    assert counts["data_gov_sg_list_calls"] == 3
    assert counts["image_downloads"] == 12
    assert counts["nager_date_requests"] == 4
    assert counts["open_meteo_requests"] == 2
    assert counts["over_the_expected_numbers"] == [] and "LOUD" not in counts
    too_many = rows + [log_row(9, "collect_images", "datagovsg", records_inserted=6)]
    loud = steps.external_requests(too_many)
    assert loud["collect_images_polls"] == 4
    assert "MORE EXTERNAL REQUESTS THAN EXPECTED" in loud["LOUD"]


def test_t10e09_x10_1_is_tried_only_when_a_refusal_is_certain() -> None:
    assert steps.x10_1_not_run_reason(worker_alive=True, lock_count=1, seconds_left=300) is None
    assert steps.x10_1_not_run_reason(worker_alive=True, lock_count=1, seconds_left=59)
    assert steps.x10_1_not_run_reason(worker_alive=True, lock_count=0, seconds_left=300)
    assert steps.x10_1_not_run_reason(worker_alive=False, lock_count=1, seconds_left=300)
    # a larger margin (the time-out of the second worker) is respected too
    assert steps.x10_1_not_run_reason(worker_alive=True, lock_count=1, seconds_left=100, margin=150)
    reason = steps.x10_1_not_run_reason(worker_alive=True, lock_count=0, seconds_left=300)
    assert reason is not None and "40040001" in reason


REFUSED_OUTPUT: str = (
    "INFO app.workers.startup scheduler starting: app_env=test database_mode=test "
    "database=causeway_traffic_test traffic_image_source=datagovsg\n"
    "ERROR app.workers.startup start refused: another 'scheduler' process is already running "
    "on this database\n"
)


def test_t10e09_a_second_worker_that_was_not_refused_fails_x10_1() -> None:
    refused = steps.rule_x10_1(exit_code=2, output=REFUSED_OUTPUT, logs_before=5, logs_after=5)
    assert refused.result == "pass"
    assert not steps.second_worker_was_not_refused(refused)
    ran = steps.rule_x10_1(
        exit_code=0,
        output="--once: running sync_holidays\nrun finished: source=datagovsg\n",
        logs_before=5,
        logs_after=10,
    )
    assert ran.result == "fail" and steps.second_worker_was_not_refused(ran)
    # exit code 2 but a job ran all the same: not a refusal
    mixed = steps.rule_x10_1(
        exit_code=2, output=REFUSED_OUTPUT + "--once: running x\n", logs_before=5, logs_after=6
    )
    assert mixed.result == "fail" and steps.second_worker_was_not_refused(mixed)
    crashed = steps.rule_x10_1(exit_code=1, output="Traceback\n", logs_before=5, logs_after=5)
    assert crashed.result == "fail" and not steps.second_worker_was_not_refused(crashed)
    # then step 6 of X10-3 is not run: the poll budget is used
    plan = dict(steps.restart_plan(emulator=True, poll_budget_used=True))
    assert plan["restart_worker"] == "poll budget used"


def test_t10e09_the_order_of_x10_3_and_x10_4_is_fixed() -> None:
    assert steps.RESTART_ORDER == (
        "stop_worker_and_api",
        "counts_before",
        "start_api_entry_closed",
        "counts_after",
        "read_again",
        "x10_4a",
        "x10_4b",
        "restart_worker",
    )
    plan = steps.restart_plan(emulator=False, poll_budget_used=False)
    assert [part for part, _ in plan] == list(steps.RESTART_ORDER)
    assert dict(plan)["x10_4b"] == "no emulator was given"
    assert dict(plan)["restart_worker"] == "run"
    assert all(
        state == "run" for _, state in steps.restart_plan(emulator=True, poll_budget_used=False)
    )


def x10_3(**changes: Any) -> steps.Verdict:
    arguments: dict[str, Any] = {
        "connections_after_stop": 0,
        "counts_before": seed_counts(),
        "counts_after": seed_counts(),
        "proof_before": {"traffic_records": {"first": 1, "last": 8}},
        "proof_after": {"traffic_records": {"first": 1, "last": 8}},
        "read_again_ok": True,
        "read_again_evidence": [],
        "my_reports": "pass",
        "worker_part": "pass",
        "worker_evidence": [],
    }
    arguments.update(changes)
    return steps.rule_x10_3(**arguments)


def test_t10e09_x10_3_persistence_rule() -> None:
    assert x10_3().result == "pass" and x10_3().note == steps.NOTE_X10_3
    assert "the container, Docker and Windows were not restarted" in steps.NOTE_X10_3
    # with an emulator the my-reports part is not_applicable and X10-3 can still pass
    verdict = x10_3(my_reports="not_applicable: the token lived only in the app")
    assert verdict.result == "pass"
    assert any("not_applicable" in line for line in verdict.evidence)
    lost = seed_counts()
    lost["cameras"] = {"count": 5, "max_id": 6}
    assert x10_3(counts_after=lost).result == "fail"
    assert x10_3(connections_after_stop=1).result == "fail"
    assert x10_3(proof_after={"traffic_records": {"first": 1, "last": 7}}).result == "fail"
    assert x10_3(read_again_ok=False).result == "fail"
    assert x10_3(my_reports="fail").result == "fail"
    assert x10_3(worker_part="fail").result == "fail"
    assert x10_3(worker_part="poll budget used").result == "not_run"


def test_t10e09_x10_4_entry_closed() -> None:
    closed = {"error": {"code": "observation_entry_closed", "message": "x", "details": []}}
    assert (
        steps.rule_x10_4a(status=403, body=closed, count_before=1, count_after=1).result == "pass"
    )
    assert (
        steps.rule_x10_4a(status=201, body={"id": 2}, count_before=1, count_after=2).result
        == "fail"
    )
    assert (
        steps.rule_x10_4a(status=403, body=closed, count_before=1, count_after=2).result == "fail"
    )
    demo = {"error": {"code": "demo_mode_read_only"}}
    assert steps.rule_x10_4a(status=403, body=demo, count_before=1, count_after=1).result == "fail"
    assert steps.rule_x10_4a(status=None, body=None, count_before=1, count_after=1).result == "fail"

    def x10_4b(**changes: Any) -> steps.Verdict:
        arguments: dict[str, Any] = {
            "x10_4a_result": "pass",
            "emulator": True,
            "flutter_exit": 0,
            "all_tests_passed": True,
            "closed_marker": {"refusal": steps.ENTRY_CLOSED_SENTENCE},
            "shot_valid": True,
            "count_before": 1,
            "count_after": 1,
        }
        arguments.update(changes)
        return steps.rule_x10_4b(**arguments)

    assert x10_4b().result == "pass"
    assert x10_4b(emulator=False).result == "not_run"
    # nothing is typed into the app when entry was not shown closed in this run
    not_shown = x10_4b(x10_4a_result="fail")
    assert not_shown.result == "not_run" and not_shown.note == "entry was not shown closed"
    assert x10_4b(flutter_exit=1, all_tests_passed=False).result == "fail"
    assert (
        x10_4b(closed_marker={"refusal": "Entering observations is not open yet."}).result == "fail"
    )
    assert x10_4b(closed_marker=None).result == "fail"
    assert x10_4b(shot_valid=False).result == "fail"
    assert x10_4b(count_after=2).result == "fail"


def test_t10e09_the_restarted_worker() -> None:
    log = (
        "x " + guard.WORKER_START_LINE + " traffic_image_source=datagovsg\n"
        "INFO app.workers.startup no leftover 'running' log row to close\n"
    )
    before = full_log()
    after = before + [log_row(6, "collect_images", "datagovsg", records_inserted=0)]
    assert (
        steps.rule_restarted_worker(
            worker_log=log, start_line=guard.WORKER_START_LINE, polls_before=1, log_rows=before
        )[0]
        == "waiting"
    )
    assert (
        steps.rule_restarted_worker(
            worker_log=log, start_line=guard.WORKER_START_LINE, polls_before=1, log_rows=after
        )[0]
        == "pass"
    )  # a poll that finds nothing new is a success, not a duplicate
    failed = before + [log_row(6, "collect_images", "datagovsg", status="failed")]
    assert (
        steps.rule_restarted_worker(
            worker_log=log, start_line=guard.WORKER_START_LINE, polls_before=1, log_rows=failed
        )[0]
        == "fail"
    )
    no_leftover_line = log.replace("no leftover", "closed 1 leftover")
    assert steps.rule_restarted_worker(
        worker_log=no_leftover_line, start_line=guard.WORKER_START_LINE, polls_before=1,
        log_rows=after,
    )[0] == "fail"  # fmt: skip


# ---------------------------------------------------------------------
# T10E-12: X10-2, both evaluations
# ---------------------------------------------------------------------
def no_duplicates() -> dict[str, list]:
    return {letter: [] for letter in "abcdef"}


def test_t10e12_any_returned_row_is_a_duplicate() -> None:
    first = steps.rule_x10_2(
        duplicates=no_duplicates(), running_rows=None, after_clean_stop=False, log_rows=full_log()
    )
    assert first.result == "pass"
    assert not any("(g)" in line for line in first.evidence)  # g belongs to the second one
    assert sum("log id" in line for line in first.evidence) == 5  # every log row is listed
    second = steps.rule_x10_2(
        duplicates=no_duplicates(), running_rows=0, after_clean_stop=True, log_rows=full_log()
    )
    assert second.result == "pass" and any("(g)" in line for line in second.evidence)
    for letter in "abcdef":
        found = no_duplicates()
        found[letter] = [{"madeup": "row"}]
        verdict = steps.rule_x10_2(
            duplicates=found, running_rows=0, after_clean_stop=True, log_rows=full_log()
        )
        assert verdict.result == "fail", letter
    left_running = steps.rule_x10_2(
        duplicates=no_duplicates(), running_rows=1, after_clean_stop=True, log_rows=full_log()
    )
    assert left_running.result == "fail"
    assert [letter for letter, _ in sql.DUPLICATE_STATEMENTS] == list("abcdef")


def test_t10e12_the_record_says_what_a_line_with_0_rows_is_worth() -> None:
    """Review finding: (c), (d), (e) cannot fail (a unique index) and (f) cannot in test mode."""
    verdict = steps.rule_x10_2(
        duplicates=no_duplicates(), running_rows=0, after_clean_stop=True, log_rows=full_log()
    )
    lines = {line[1]: line for line in verdict.evidence if line.startswith("(")}
    assert lines["a"] == "(a) two runs of one job and source less than 30 s apart: 0 rows"
    assert lines["b"] == "(b) two runs of one job and source that overlap in time: 0 rows"
    for letter in "cde":
        assert "the table's unique index makes one impossible" in lines[letter], letter
    assert "a second job would show in (a) or (b)" in lines["c"]
    assert "a second job would show in (a) or (b)" in lines["d"]
    assert "one cycle only in a test-mode run" in lines["f"]
    assert "does not run in test mode" in lines["f"]
    # each failing letter names its own reason (a test passes only through its own check)
    reasons = {
        "a": "duplicate found: two runs of one job and source less than 30 s apart",
        "b": "duplicate found: two runs of one job and source that overlap in time",
        "c": "duplicate found: a frame stored twice for one camera and capture time",
        "d": "duplicate found: a feature row stored twice for one frame and region",
        "e": "duplicate found: a forecast row stored twice",
        "f": "duplicate found: more than one forecast cycle for one anchor",
    }
    for letter, reason in reasons.items():
        found = no_duplicates()
        found[letter] = [{"madeup": "row"}]
        failed = steps.rule_x10_2(
            duplicates=found, running_rows=0, after_clean_stop=True, log_rows=full_log()
        )
        assert failed.note == reason, letter
    # steps 7 and 10 say the same about their "0 duplicates"
    seven = steps.rule_step7(record_rows=record_rows(), detector_id=1, duplicate_rows=[])
    assert seven.evidence[-1].endswith(
        "0 duplicates (the table's unique index makes one impossible)"
    )
    ten = steps.rule_step10(prediction_rows=prediction_rows(), duplicate_rows=[])
    assert ten.evidence[-1].endswith("0 duplicates (the table's unique index makes one impossible)")
    planted7 = steps.rule_step7(
        record_rows=record_rows(), detector_id=1, duplicate_rows=[{"madeup": "row"}]
    )
    assert planted7.note == "a feature row is stored twice for one frame and region"
    planted10 = steps.rule_step10(
        prediction_rows=prediction_rows(), duplicate_rows=[{"madeup": "row"}]
    )
    assert planted10.note == "a forecast row is stored twice"


def test_t10e06_the_notes_of_steps_2_and_3_quote_the_waits_really_used() -> None:
    """Review finding: the notes said 60 s and 120 s while the code waited 120 s and 240 s."""
    assert p10_main.WAIT_API_READY == steps.WAIT_API_READY_SECONDS == 120
    assert p10_main.WAIT_COLLECTORS == steps.WAIT_COLLECTORS_SECONDS == 240
    silent = steps.rule_step2(
        health_status=None, health_body=None, database_status=None, database_body=None,
        log_text="", start_line="x", guard_line="y",
    )  # fmt: skip
    assert silent.note == "/health did not answer as a test-mode API within 120 s"
    waiting = steps.rule_step3(start_line_seen=True, log_rows=full_log()[:2])
    assert waiting.result == "fail"
    assert waiting.note.startswith("no finished run within 240 s for: ")


def test_t10e06_step11_fails_when_only_predictions_current_shows_another_cycle() -> None:
    # /health/models names the cycle of step 10, /predictions/current another one: the
    # check of /predictions/current itself must fail (not the later one of /health/models)
    answers = step11_answers()
    for checkpoint in answers["predictions_current"][1]["checkpoints"]:
        for direction in checkpoint["directions"]:
            direction["generated_at"] = "2026-11-24T16:27:04.000000Z"
    verdict = steps.rule_step11(answers=answers, generated_utc=GENERATED, levels_note="x")
    assert verdict.result == "fail"
    assert verdict.note == "/predictions/current: WOODLANDS SG_TO_MY is not the cycle of step 10"
    # and the other way round: only /health/models names another cycle
    answers = step11_answers()
    answers["health_models"][1]["latest_predictions"]["generated_at"] = "2026-11-24T16:27:04Z"
    verdict = steps.rule_step11(answers=answers, generated_utc=GENERATED, levels_note="x")
    assert verdict.note == "/health/models does not name the cycle of step 10"


def test_t10e06_the_evidence_of_step_14_says_made_up() -> None:
    verdict = step14()
    assert verdict.result == "pass"
    assert verdict.evidence[-1].endswith("(MADE-UP row)")


# ---------------------------------------------------------------------
# The owner's real collector during a test run (read-only counts; MADE-UP here)
# ---------------------------------------------------------------------
def owner_numbers(**changes: Any) -> dict[str, Any]:
    numbers: dict[str, Any] = {
        "minutes": 19.0,
        "lock_held": True,
        "polls_finished": 19,
        "polls_failed": 0,
        "cycles": 4,
        "forecast_recent_at_start": True,
        "fallback_rows_at_start": 0,
        "fallback_rows_during": 0,
    }
    numbers.update(changes)
    return numbers


def test_the_owner_activity_rule_is_quiet_for_a_healthy_real_collector() -> None:
    assert steps.owner_activity_problems(**owner_numbers()) == []
    # 19 minutes: at least 2 real cycles are expected (one may fall on either edge)
    assert steps.owner_activity_problems(**owner_numbers(cycles=2)) == []
    # the real forecast job was not on (or its newest cycle was old): no cycle is expected
    off = owner_numbers(cycles=0, forecast_recent_at_start=False, fallback_rows_during=32)
    assert steps.owner_activity_problems(**off) == []
    # fallback rows were there before the run already: not caused by it
    before = owner_numbers(fallback_rows_at_start=16, fallback_rows_during=64)
    assert steps.owner_activity_problems(**before) == []
    # a short run: nothing can be said about polls
    assert (
        steps.owner_activity_problems(**owner_numbers(minutes=4, polls_finished=0, cycles=0)) == []
    )


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"polls_finished": 0}, "held its lock but finished no collect_images run"),
        ({"polls_failed": 3}, "3 real collect_images run(s) FAILED during the run"),
        ({"cycles": 1}, "only 1 real forecast cycle(s) were stored during the run; at least 2"),
        ({"fallback_rows_during": 16}, "16 real forecast row(s) were answered by the FALLBACK"),
    ],
)
def test_the_owner_activity_rule_names_a_slowed_down_real_run(
    changes: dict[str, Any], words: str
) -> None:
    """Review finding: a real run that was only slowed down went unnoticed."""
    problems = steps.owner_activity_problems(**owner_numbers(**changes))
    assert len(problems) == 1 and words in problems[0]


# ---------------------------------------------------------------------
# T10E-10: the two region file makers (a MADE-UP region document)
# ---------------------------------------------------------------------
def madeup_region_document() -> dict[str, Any]:
    def entry(camera: str, name: str, **more: Any) -> dict[str, Any]:
        item = {
            "camera": camera,
            "name": name,
            "checkpoint": "WOODLANDS",
            "direction": "SG_TO_MY",
            "polygon": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9]],
            "lane_axis": [[0.5, 0.1], [0.5, 0.9]],
            "proposed_for_insertion": True,
            "evidence": ["made-up evidence"],
            "doubts": ["made-up doubt"],
            "replaces": None,
            "drafted_by": "made-up",
        }
        item.update(more)
        return item

    return {
        "format": "camera_regions_v1",
        "note": "MADE-UP test document",
        "regions": [
            entry("2701", "2701_causeway_to_woodlands", direction="MY_TO_SG"),
            entry("2701", "2701_causeway_to_johor", checkpoint=None, proposed_for_insertion=False),
            entry("4703", "4703_bridge_from_johor", checkpoint="TUAS", direction="MY_TO_SG"),
            entry("4703", "4703_bridge_to_johor", checkpoint=None, proposed_for_insertion=False),
            entry("2702", "2702_first_draft", proposed_for_insertion=False),
            # replaces a draft that is NOT proposed: a clean database refuses this
            entry("2702", "2702_first_draft_v2", replaces="2702_first_draft"),
            entry("2704", "2704_kept"),
            # replaces an entry that IS proposed in the file: left as it is
            entry("2704", "2704_kept_v2", replaces="2704_kept"),
        ],
    }


def test_t10e10_the_clean_database_copy_changes_only_what_the_rule_says() -> None:
    document = madeup_region_document()
    original = copy.deepcopy(document)
    cleaned, changed = prepare.clean_region_document(document)
    assert document == original  # the input is only read
    by_name = {item["name"]: item for item in cleaned["regions"]}
    assert by_name["2702_first_draft_v2"]["replaces"] is None
    assert by_name["2704_kept_v2"]["replaces"] == "2704_kept"
    assert changed == ["2702/2702_first_draft_v2 (replaces 2702_first_draft -> null)"]
    for old, new in zip(original["regions"], cleaned["regions"], strict=True):
        assert {k: v for k, v in old.items() if k != "replaces"} == {
            k: v for k, v in new.items() if k != "replaces"
        }


def test_t10e10_the_fixture_file_has_the_four_names_of_the_madeup_model() -> None:
    document = madeup_region_document()
    fixture = prepare.fixture_region_document(document)
    regions = fixture["regions"]
    assert [(item["camera"], item["name"], item["checkpoint"]) for item in regions] == [
        ("2701", "madeup_p7_woodlands_sg_to_my", "WOODLANDS"),
        ("2701", "madeup_p7_woodlands_my_to_sg", "WOODLANDS"),
        ("4703", "madeup_p7_tuas_sg_to_my", "TUAS"),
        ("4703", "madeup_p7_tuas_my_to_sg", "TUAS"),
    ]
    assert [item["direction"] for item in regions] == ["SG_TO_MY", "MY_TO_SG"] * 2
    for item in regions:
        assert item["replaces"] is None and item["proposed_for_insertion"] is True
        # a string was refused by the loader: both must be LISTS
        assert isinstance(item["evidence"], list) and isinstance(item["doubts"], list)
        assert item["evidence"][0].startswith("TEST FIXTURE")
        assert item["doubts"][0].startswith("TEST FIXTURE")
        assert item["polygon"] == document["regions"][0]["polygon"]
    assert "TEST FIXTURE" in fixture["note"] and fixture["format"] == "camera_regions_v1"
    assert len(document["regions"]) == 8  # the input is only read


def test_t10e10_the_fixture_plan_matches_the_real_region_file() -> None:
    # The project's own file is only READ here: its four source polygons exist.
    import json

    document = json.loads((PROJECT_ROOT / prepare.REGION_FILE).read_text(encoding="utf-8"))
    names = {item["name"] for item in document["regions"]}
    assert {old for old, _, _ in prepare.FIXTURE_PLAN} <= names
    fixture = prepare.fixture_region_document(document)
    assert len(fixture["regions"]) == 4


# ---------------------------------------------------------------------
# T10E-17: the clean start with a fake runner
# ---------------------------------------------------------------------
GOOD_ALEMBIC: str = (
    "INFO  [alembic.env] Database 'causeway_traffic_test' matches the mode 'test'.\n"
    "INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.\n"
)
SEED_OUTPUT: str = "Seeding the database 'causeway_traffic_test' as role 'causeway' ...\n"


class FakeReader:
    """Made-up answers of the read-only SELECTs."""

    def __init__(self, tables_left: int = 0, counts: dict | None = None) -> None:
        self.tables_left = tables_left
        self._counts = counts if counts is not None else seed_counts()

    def number(self, statement: str, **variables: Any) -> int:
        assert statement == sql.SQL_PUBLIC_TABLES_LEFT
        return self.tables_left

    def counts(self) -> dict:
        return self._counts


class FakeTools:
    """Stand-in for procs.RunTools: every command is recorded, none is run."""

    def __init__(self, tmp_path: Path, outputs: dict[str, str], reader: FakeReader) -> None:
        self.run_dir = tmp_path
        self.root = PROJECT_ROOT
        self.python = "python"
        self.reader = reader
        self.outputs = outputs
        self.calls: list[dict[str, Any]] = []
        self._clock = 0.0

    def environment(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        return guard.test_environment(self.run_dir, parent={}, start_hour_utc=1, extra=extra)

    def log_path(self, name: str) -> Path:
        return self.run_dir / "logs" / name

    def monotonic(self) -> float:
        self._clock += 1.0
        return self._clock

    def run(self, command: list[str], **kwargs: Any) -> procs.Completed:
        self.calls.append({"command": [str(part) for part in command], **kwargs})
        text = " ".join(str(part) for part in command)
        for key, output in self.outputs.items():
            if key in text:
                return procs.Completed(0, output, False, 1.0)
        return procs.Completed(0, GOOD_ALEMBIC, False, 1.0)


def clean_start_outputs() -> dict[str, str]:
    return {
        "db_seed.ps1": SEED_OUTPUT,
        "current": GOOD_ALEMBIC + "0001 (head)\n",
    }


def test_t10e17_the_clean_start_runs_four_guarded_commands(tmp_path: Path) -> None:
    tools = FakeTools(tmp_path, clean_start_outputs(), FakeReader())
    result = prepare.clean_start(tools)
    assert result.ok and result.exit_code == 0
    texts = [" ".join(call["command"]) for call in tools.calls]
    assert [text.split("alembic.ini ")[-1] for text in texts[:4]] == [
        "current",
        "downgrade base",
        "upgrade head",
        "current",
    ]
    # the seed command always carries the database name
    assert tools.calls[4]["command"][-2:] == ["-Database", "causeway_traffic_test"]
    assert "db_seed.ps1" in texts[4]
    for call in tools.calls:
        # every command of the clean start receives APP_ENV=test and DEMO_MODE=false
        assert call["env"]["APP_ENV"] == "test" and call["env"]["DEMO_MODE"] == "false"
        assert call["timeout"] > 0
        assert "DROP" not in " ".join(call["command"]).upper()
    assert result.counts["locations"]["count"] == 4


@pytest.mark.parametrize(
    "current_output",
    [
        "INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.\n0001 (head)\n",
        "INFO  [alembic.env] Database 'causeway_traffic' matches the mode 'real'.\n0001 (head)\n",
        "INFO  [alembic.env] Database 'causeway_traffic_demo' matches the mode 'demo'.\n",
        "INFO  [alembic.env] Database 'causeway_traffic_test' matches the mode 'real'.\n",
        "",
    ],
)
def test_t10e17_without_the_guard_line_nothing_is_changed(
    current_output: str, tmp_path: Path
) -> None:
    outputs = clean_start_outputs()
    outputs["current"] = current_output
    tools = FakeTools(tmp_path, outputs, FakeReader())
    result = prepare.clean_start(tools)
    assert not result.ok and result.exit_code == 2
    assert "nothing was changed" in result.reason
    # no further command was run: downgrade was never issued
    assert len(tools.calls) == 1
    assert tools.calls[0]["command"][-1] == "current"


def test_t10e17_a_table_left_after_downgrade_stops_the_run(tmp_path: Path) -> None:
    tools = FakeTools(tmp_path, clean_start_outputs(), FakeReader(tables_left=2))
    result = prepare.clean_start(tools)
    assert not result.ok and result.exit_code == 1
    assert result.reason == prepare.STATE_NOT_REPAIRED
    assert "does not repair" in result.reason
    texts = [" ".join(call["command"]) for call in tools.calls]
    assert len(texts) == 2 and texts[1].endswith("downgrade base")
    assert not any("DROP" in text.upper() for text in texts)  # the helper never drops a schema


def test_t10e17_a_seed_that_names_another_database_stops_the_run(tmp_path: Path) -> None:
    outputs = clean_start_outputs()
    outputs["db_seed.ps1"] = "Seeding the database 'causeway_traffic' as role 'causeway' ...\n"
    tools = FakeTools(tmp_path, outputs, FakeReader())
    result = prepare.clean_start(tools)
    assert not result.ok and result.exit_code == 1 and "SEED PROBLEM" in result.reason
    leftover = seed_counts()
    leftover["users"] = {"count": 2, "max_id": None}
    tools = FakeTools(tmp_path, clean_start_outputs(), FakeReader(counts=leftover))
    result = prepare.clean_start(tools)
    assert not result.ok and result.exit_code == 1 and "users" in result.reason


def test_t10e17_the_clean_start_refuses_an_environment_outside_test_mode(tmp_path: Path) -> None:
    class RealModeTools(FakeTools):
        def environment(self, extra: dict[str, str] | None = None) -> dict[str, str]:
            return {"APP_ENV": "development", "DEMO_MODE": "false"}  # made-up wrong mode

    tools = RealModeTools(tmp_path, clean_start_outputs(), FakeReader())
    with pytest.raises(AssertionError):
        prepare.clean_start(tools)
    assert tools.calls == []  # asserted BEFORE the first spawn


def test_t10e17_the_guard_program_is_compared_with_the_container(tmp_path: Path) -> None:
    started = "2026-11-24T14:00:00.000000Z"
    line = (
        "P10-GUARD ok app_env=test database_mode=test database=causeway_traffic_test "
        f"server_started={started}\n"
    )

    class GuardReader:
        def __init__(self, database: str, server_started: str) -> None:
            self.row = {"database": database, "server_started": server_started, "now_utc": T0}

        def select(self, statement: str, **variables: Any) -> list[dict[str, str]]:
            assert statement == sql.SQL_SERVER
            return [self.row]

    ok = FakeTools(tmp_path, {"child_guard.py": line}, FakeReader())
    ok.reader = GuardReader("causeway_traffic_test", started)
    assert prepare.run_guard(ok, "guard.log") is None
    other_server = FakeTools(tmp_path, {"child_guard.py": line}, FakeReader())
    other_server.reader = GuardReader("causeway_traffic_test", "2026-11-01T00:00:00.000000Z")
    assert "another PostgreSQL server" in (prepare.run_guard(other_server, "guard.log") or "")
    refused = FakeTools(tmp_path, {"child_guard.py": "P10-GUARD refused: demo\n"}, FakeReader())
    refused.reader = GuardReader("causeway_traffic_test", started)
    assert prepare.run_guard(refused, "guard.log") is not None
