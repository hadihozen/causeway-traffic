"""Tests of app/ml/ground_truth.py (Phase 6 contract section 4.2). No database.

What is checked:
- T-F-10: the label whitelist and is_label (GT, SC6-5);
- T-F-11: the source of each role (OBS-3);
- T-F-12: the wait of a field timing in exact Decimal arithmetic (OBS-6);
- T-F-13: the overlap rule of two waits (AUTO-1);
- T-F-14: the "far from the median" rule (AUTO-4);
- T-F-15: the Singapore day of a moment (OBS-11);
- T-F-16: the note texts and append_note (GT-1, GT-2);
- T-F-17: the review moves and the rejection causes (REV-3);
- T-F-18: importing the module loads no database, numpy or pandas module
  (API6-IMPORT, GT-3).

All times are explicit; nothing reads the clock.
"""

import json
import os
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import get_args

import pytest

from app.core.config import PROJECT_ROOT
from app.ml import ground_truth
from app.schemas.observations import RejectionCause

BACKEND_DIR = PROJECT_ROOT / "backend"

# A made-up join time used by the interval tests (made-up test input).
MADEUP_T0: datetime = datetime(2026, 11, 19, 1, 0, tzinfo=UTC)


def minutes(value: float) -> timedelta:
    """A timedelta of this many minutes."""
    return timedelta(minutes=value)


# ---------------------------------------------------------------------
# T-F-10: the label whitelist
# ---------------------------------------------------------------------
def test_the_label_sources_are_an_allow_list_of_two_human_sources() -> None:
    """T-F-10 (GT, SC6-5): LABEL_SOURCES is exactly field_timing and user_report."""
    # Rule (contract GT): the whitelist names what is allowed.
    sources = ground_truth.LABEL_SOURCES

    assert sources == ("field_timing", "user_report")
    assert ground_truth.DEMO_LABEL_SOURCES == ("synthetic",)
    assert ground_truth.API_SOURCES == ("field_timing", "user_report")
    assert ground_truth.LABEL_STATUS == "accepted"


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("real", ("field_timing", "user_report")),
        ("test", ("field_timing", "user_report")),
        ("demo", ("synthetic",)),
    ],
)
def test_label_sources_for_each_database_mode(mode: str, expected: tuple[str, ...]) -> None:
    """T-F-10 (GT): real and test use the human sources, demo only the synthetic one."""
    # Rule (contract GT): label_sources_for.
    result = ground_truth.label_sources_for(mode)

    assert result == expected


@pytest.mark.parametrize("mode", ["production", "development", "", "REAL"])
def test_label_sources_for_another_word_is_a_value_error(mode: str) -> None:
    """T-F-10 (GT): any other word is a ValueError."""
    # Rule (contract GT): else ValueError.
    with pytest.raises(ValueError):
        ground_truth.label_sources_for(mode)


@pytest.mark.parametrize(
    ("status", "source", "mode", "expected"),
    [
        ("accepted", "field_timing", "real", True),
        ("accepted", "user_report", "real", True),
        ("accepted", "synthetic", "real", False),
        ("accepted", "field_timing", "test", True),
        ("accepted", "synthetic", "test", False),
        ("accepted", "synthetic", "demo", True),
        ("accepted", "field_timing", "demo", False),
        ("accepted", "user_report", "demo", False),
        ("pending", "field_timing", "real", False),
        ("pending", "user_report", "real", False),
        ("pending", "synthetic", "demo", False),
        ("flagged", "user_report", "real", False),
        ("rejected", "field_timing", "real", False),
    ],
)
def test_is_label_truth_table(status: str, source: str, mode: str, expected: bool) -> None:
    """T-F-10 (GT, SC6-5): accepted AND an allowed source; synthetic only in demo; pending never."""
    # Rule (contract GT): quality_status == LABEL_STATUS and source in label_sources_for(mode).
    result = ground_truth.is_label(quality_status=status, source=source, database_mode=mode)

    assert result is expected


# ---------------------------------------------------------------------
# T-F-11: the source of each role
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("role", "source"),
    [("field_surveyor", "field_timing"), ("user", "user_report"), ("admin", "user_report")],
)
def test_source_for_role(role: str, source: str) -> None:
    """T-F-11 (OBS-3): the server picks the source from the role."""
    # Rule (contract OBS-3): field_surveyor -> field_timing; user and admin -> user_report.
    result = ground_truth.source_for_role(role)

    assert result == source


@pytest.mark.parametrize("role", ["guest", "surveyor", "", "ADMIN"])
def test_source_for_an_unknown_role_is_a_value_error(role: str) -> None:
    """T-F-11 (OBS-3): an unknown role is a ValueError."""
    # Rule (contract OBS-3): else ValueError.
    with pytest.raises(ValueError):
        ground_truth.source_for_role(role)


# ---------------------------------------------------------------------
# T-F-12: field_wait_minutes
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("difference", "expected"),
    [
        (timedelta(minutes=12, seconds=30), Decimal("12.50")),
        (timedelta(seconds=1), Decimal("0.02")),
        (timedelta(seconds=29, microseconds=700_000), Decimal("0.50")),
        (timedelta(0), Decimal("0.00")),
        (timedelta(days=1), Decimal("1440.00")),
    ],
)
def test_field_wait_minutes_is_exact_and_rounded_half_up(
    difference: timedelta, expected: Decimal
) -> None:
    """T-F-12 (OBS-6): exact seconds / 60, 2 places, ROUND_HALF_UP (29.7 s -> 0.50, not 0.49)."""
    # Rule (contract OBS-6): Decimal arithmetic from days, seconds and microseconds.
    result = ground_truth.field_wait_minutes(MADEUP_T0, MADEUP_T0 + difference)

    assert result == expected
    assert isinstance(result, Decimal)
    assert result.as_tuple().exponent == -2


def test_field_wait_minutes_refuses_a_clearance_before_the_join() -> None:
    """T-F-12 (OBS-6): cleared_at < observed_at -> ValueError."""
    # Rule (contract OBS-6): ValueError when cleared_at < observed_at.
    with pytest.raises(ValueError):
        ground_truth.field_wait_minutes(MADEUP_T0, MADEUP_T0 - timedelta(seconds=1))


@pytest.mark.parametrize("naive_side", ["observed_at", "cleared_at"])
def test_field_wait_minutes_refuses_a_naive_time(naive_side: str) -> None:
    """T-F-12 (OBS-6, CV6-1): a naive time on either side -> ValueError."""
    naive = datetime(2026, 11, 19, 1, 0)
    aware = MADEUP_T0 + timedelta(minutes=5)
    observed_at, cleared_at = (naive, aware) if naive_side == "observed_at" else (MADEUP_T0, naive)

    # Rule (contract OBS-6): ValueError when either is naive.
    with pytest.raises(ValueError):
        ground_truth.field_wait_minutes(observed_at, cleared_at)


def test_interval_end_adds_the_wait() -> None:
    """Section 4.2: interval_end(observed_at, 12.5) is 12 min 30 s later."""
    # Rule (contract section 4.2): observed_at + timedelta(minutes=float(wait)).
    result = ground_truth.interval_end(MADEUP_T0, Decimal("12.50"))

    assert result == MADEUP_T0 + timedelta(minutes=12, seconds=30)


# ---------------------------------------------------------------------
# T-F-13: intervals_overlap
# ---------------------------------------------------------------------
def test_rows_that_only_touch_end_to_start_do_not_overlap() -> None:
    """T-F-13 (AUTO-1): [0, 10] and [10, 20] do not overlap, in both orders."""
    a = (MADEUP_T0, MADEUP_T0 + minutes(10))
    b = (MADEUP_T0 + minutes(10), MADEUP_T0 + minutes(20))

    # Rule (contract AUTO-1): touching ends do not overlap.
    assert ground_truth.intervals_overlap(*a, *b) is False
    assert ground_truth.intervals_overlap(*b, *a) is False


def test_a_contained_row_overlaps() -> None:
    """T-F-13 (AUTO-1): [0, 30] contains [5, 10]."""
    outer = (MADEUP_T0, MADEUP_T0 + minutes(30))
    inner = (MADEUP_T0 + minutes(5), MADEUP_T0 + minutes(10))

    # Rule (contract AUTO-1): a_start < b_end and b_start < a_end.
    assert ground_truth.intervals_overlap(*outer, *inner) is True
    assert ground_truth.intervals_overlap(*inner, *outer) is True


def test_a_zero_length_row_strictly_inside_another_overlaps() -> None:
    """T-F-13 (AUTO-1): a 0-minute row at minute 5 of [0, 10]."""
    zero = (MADEUP_T0 + minutes(5), MADEUP_T0 + minutes(5))
    row = (MADEUP_T0, MADEUP_T0 + minutes(10))

    # Rule (contract AUTO-1): strictly inside overlaps.
    assert ground_truth.intervals_overlap(*zero, *row) is True
    assert ground_truth.intervals_overlap(*row, *zero) is True


def test_two_identical_zero_length_rows_overlap() -> None:
    """T-F-13 (AUTO-1, H1): the same join time always overlaps, also at length 0."""
    zero = (MADEUP_T0, MADEUP_T0)

    # Rule (contract AUTO-1): ... or a_start == b_start.
    assert ground_truth.intervals_overlap(*zero, *zero) is True


def test_a_zero_length_row_and_a_row_with_the_same_start_overlap_in_both_orders() -> None:
    """T-F-13 (AUTO-1): a 0-minute row and a 15-minute row with the same start."""
    zero = (MADEUP_T0, MADEUP_T0)
    row = (MADEUP_T0, MADEUP_T0 + minutes(15))

    # Rule (contract AUTO-1): the same join time always overlaps.
    assert ground_truth.intervals_overlap(*zero, *row) is True
    assert ground_truth.intervals_overlap(*row, *zero) is True


def test_a_zero_length_row_at_the_end_of_another_does_not_overlap() -> None:
    """T-F-13 (AUTO-1): a 0-minute row at minute 15 of [0, 15] only touches it."""
    zero = (MADEUP_T0 + minutes(15), MADEUP_T0 + minutes(15))
    row = (MADEUP_T0, MADEUP_T0 + minutes(15))

    # Rule (contract AUTO-1): touching end-to-start does not overlap.
    assert ground_truth.intervals_overlap(*zero, *row) is False
    assert ground_truth.intervals_overlap(*row, *zero) is False


# ---------------------------------------------------------------------
# T-F-14: is_far_from_median and median_minutes
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("wait", "median", "expected"),
    [(30.0, 10.0, False), (30.01, 10.0, True), (90.0, 60.0, False), (90.01, 60.0, True)],
)
def test_is_far_from_median_uses_the_larger_limit_strictly(
    wait: float, median: float, expected: bool
) -> None:
    """T-F-14 (AUTO-4): abs 20, rel 0.5: median 10 -> limit 20; median 60 -> limit 30."""
    # Rule (contract AUTO-4): abs(wait - median) > max(abs_minutes, rel_fraction * median).
    result = ground_truth.is_far_from_median(wait, median, abs_minutes=20, rel_fraction=0.5)

    assert result is expected


def test_is_far_from_median_also_looks_below_the_median() -> None:
    """T-F-14 (AUTO-4): a wait far BELOW the median is far too (abs difference)."""
    # Rule (contract AUTO-4): the absolute difference is compared.
    assert ground_truth.is_far_from_median(29.99, 60.0, abs_minutes=20, rel_fraction=0.5) is True
    assert ground_truth.is_far_from_median(30.0, 60.0, abs_minutes=20, rel_fraction=0.5) is False


def test_median_minutes_of_decimals_and_of_nothing() -> None:
    """Section 4.2: statistics.median as a float; an empty sequence is a ValueError."""
    # Rule (contract section 4.2): median_minutes.
    assert ground_truth.median_minutes([Decimal("10.00"), Decimal("14.00"), Decimal("30.00")]) == (
        14.0
    )
    assert ground_truth.median_minutes([10.0, 15.0]) == 12.5
    with pytest.raises(ValueError):
        ground_truth.median_minutes([])


# ---------------------------------------------------------------------
# T-F-15: the Singapore day
# ---------------------------------------------------------------------
def test_singapore_day_bounds_of_the_last_second_of_a_day() -> None:
    """T-F-15 (OBS-11): 15:59:59Z is 23:59:59 on 19 November in Singapore."""
    # Rule (contract OBS-11): UTC start (inclusive) and end (exclusive) of the Singapore day.
    start, end = ground_truth.singapore_day_bounds(datetime(2026, 11, 19, 15, 59, 59, tzinfo=UTC))

    assert start == datetime(2026, 11, 18, 16, 0, tzinfo=UTC)
    assert end == datetime(2026, 11, 19, 16, 0, tzinfo=UTC)
    assert start.utcoffset() == timedelta(0)
    assert end.utcoffset() == timedelta(0)


def test_sixteen_hundred_utc_belongs_to_the_next_singapore_day() -> None:
    """T-F-15 (OBS-11): 16:00:00Z is 00:00 on 20 November in Singapore."""
    at = datetime(2026, 11, 19, 16, 0, tzinfo=UTC)

    # Rule (contract OBS-11): the end bound is exclusive.
    start, end = ground_truth.singapore_day_bounds(at)

    assert start == datetime(2026, 11, 19, 16, 0, tzinfo=UTC)
    assert end == datetime(2026, 11, 20, 16, 0, tzinfo=UTC)
    assert ground_truth.singapore_date(at) == date(2026, 11, 20)


def test_singapore_date_refuses_a_naive_time() -> None:
    """Section 4.2 (CV6-1): a naive datetime is a ValueError."""
    # Rule (contract CV6-1): a naive datetime crossing a function boundary is a ValueError.
    with pytest.raises(ValueError):
        ground_truth.singapore_date(datetime(2026, 11, 19, 16, 0))


# ---------------------------------------------------------------------
# T-F-16: note texts
# ---------------------------------------------------------------------
def test_the_note_texts_are_exactly_those_of_gt_1() -> None:
    """T-F-16 (GT-1): overlap, resubmission, median and review notes."""
    # Rule (contract GT-1): the exact strings.
    assert ground_truth.overlap_note([15, 12]) == "flag:overlap(id=12,15)"
    assert ground_truth.resubmission_note([7]) == "flag:resubmission(id=7)"
    assert ground_truth.median_note(3, 14.0) == "flag:median(n=3,median=14.00)"
    assert ground_truth.review_note("accepted", None, "checked") == "review:accepted: checked"
    assert (
        ground_truth.review_note("rejected", "typing_error_confirmed", "sheet line 4")
        == "review:rejected:typing_error_confirmed: sheet line 4"
    )


def test_six_ids_are_listed_as_the_first_five_and_dots() -> None:
    """T-F-16 (GT-1): more than MAX_LISTED_IDS ids give five and ",..."."""
    # Rule (contract GT-1): ids sorted ascending, at most five.
    assert ground_truth.overlap_note([6, 5, 4, 3, 2, 1]) == "flag:overlap(id=1,2,3,4,5,...)"
    assert ground_truth.resubmission_note([6, 5, 4, 3, 2, 1]) == (
        "flag:resubmission(id=1,2,3,4,5,...)"
    )
    assert ground_truth.overlap_note([5, 4, 3, 2, 1]) == "flag:overlap(id=1,2,3,4,5)"


def test_the_note_constants() -> None:
    """T-F-16 (GT-1, GT-2): the codes, the separator and the limits."""
    # Rule (contract section 4.2): constants.
    assert ground_truth.NOTE_AUTO_ACCEPTED == "auto:accepted"
    assert ground_truth.NOTE_PENDING_GUEST == "pending:guest"
    assert ground_truth.NOTE_GENERATED == "generated"
    assert ground_truth.NOTE_SEPARATOR == "; "
    assert ground_truth.MAX_NOTES_LENGTH == 1000
    assert ground_truth.MAX_LISTED_IDS == 5


def test_append_note_without_and_with_existing_codes() -> None:
    """T-F-16 (GT-2): None + a is a; e + a is e + "; " + a."""
    # Rule (contract GT-2): append_note.
    assert ground_truth.append_note(None, "auto:accepted") == "auto:accepted"
    assert ground_truth.append_note("pending:guest", "review:accepted: ok") == (
        "pending:guest; review:accepted: ok"
    )


def test_append_note_cuts_the_addition_so_the_whole_is_exactly_1000() -> None:
    """T-F-16 (GT-2): a too long addition is cut at its end; the old codes stay."""
    madeup_existing = "flag:overlap(id=1,2); " + "x" * 878  # made-up test input, 900 characters
    madeup_addition = "review:accepted: " + "y" * 200  # made-up test input

    # Rule (contract GT-2): the ADDITION is cut so the whole is MAX_NOTES_LENGTH.
    result = ground_truth.append_note(madeup_existing, madeup_addition)

    assert len(madeup_existing) == 900
    assert len(result) == 1000
    assert result.startswith(madeup_existing + "; review:accepted: ")
    assert result == (madeup_existing + "; " + madeup_addition)[:1000]


# ---------------------------------------------------------------------
# T-F-17: review moves and causes
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("current", "decision", "expected"),
    [
        ("pending", "accepted", True),
        ("pending", "rejected", True),
        ("flagged", "accepted", True),
        ("flagged", "rejected", True),
        ("accepted", "accepted", False),
        ("accepted", "rejected", True),
        ("rejected", "accepted", False),
        ("rejected", "rejected", False),
    ],
)
def test_review_move_allowed_for_all_eight_combinations(
    current: str, decision: str, expected: bool
) -> None:
    """T-F-17 (REV-3): the four statuses times the two decisions."""
    # Rule (contract REV-3): decision in REVIEW_MOVES.get(current, frozenset()).
    result = ground_truth.review_move_allowed(current, decision)

    assert result is expected


def test_review_move_from_an_unknown_status_is_never_allowed() -> None:
    """T-F-17 (REV-3): an unknown status has no move."""
    # Rule (contract REV-3): REVIEW_MOVES.get(..., frozenset()).
    assert ground_truth.review_move_allowed("synthetic", "accepted") is False


def test_the_rejection_causes_equal_the_schema_literal() -> None:
    """T-F-17 (REV-3, section 4.7): REJECTION_CAUSES equals RejectionCause, in order."""
    # Rule (contract section 4.7): the Literal equals the tuple.
    assert ground_truth.REJECTION_CAUSES == get_args(RejectionCause)
    assert ground_truth.REJECTION_CAUSES == (
        "duplicate_or_resubmission",
        "impossible_overlap",
        "typing_error_confirmed",
        "test_entry",
        "burst_from_fresh_accounts",
    )


def test_first_observation_at_is_new_year_2026_in_singapore() -> None:
    """GT-4: FIRST_OBSERVATION_AT is 2026-01-01 00:00 Singapore = 2025-12-31 16:00 UTC."""
    # Rule (contract GT-4): the floor of every observed time.
    floor = ground_truth.FIRST_OBSERVATION_AT

    assert floor == datetime(2026, 1, 1, 0, 0, tzinfo=ground_truth.SINGAPORE)
    assert floor == datetime(2025, 12, 31, 16, 0, tzinfo=UTC)
    assert datetime(1, 1, 1, 0, 0, tzinfo=timezone(timedelta(hours=8))) < floor


# ---------------------------------------------------------------------
# T-F-18: the module is API-safe
# ---------------------------------------------------------------------
PROBE = """
import json, sys
import app.ml.ground_truth  # noqa: F401
forbidden = ("app.models", "sqlalchemy", "numpy", "pandas")
loaded = sorted(
    name for name in sys.modules
    if any(name == root or name.startswith(root + ".") for root in forbidden)
)
print(json.dumps(loaded))
"""


def test_a_fresh_process_importing_ground_truth_loads_no_database_numpy_or_pandas() -> None:
    """T-F-18 (API6-IMPORT, GT-3): app.models, sqlalchemy, numpy, pandas are not loaded."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"

    # Rule (contract API6-IMPORT): the module uses the standard library only.
    completed = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, "the fresh Python process could not import the module"
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == []


PURE_MODULE_PROBE = """
import json, sys
import importlib
importlib.import_module(sys.argv[1])
forbidden = ("app.models", "app.database", "sqlalchemy", "numpy", "pandas")
loaded = sorted(
    name for name in sys.modules
    if any(name == root or name.startswith(root + ".") for root in forbidden)
)
print(json.dumps(loaded))
"""


@pytest.mark.parametrize("module", ["app.ml.littles_law", "app.ml.dataset_rules"])
def test_a_fresh_process_importing_a_pure_foundation_module_loads_no_database_or_numpy(
    module: str,
) -> None:
    """LL-6 and 4.3 (changes after review): Little's Law and the dataset rules are pure."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"

    completed = subprocess.run(
        [sys.executable, "-c", PURE_MODULE_PROBE, module],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, "the fresh Python process could not import the module"
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == []
