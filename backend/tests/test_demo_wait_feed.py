"""Tests of the demonstration wait feed (docs/ui_simplify_proposal.md, section 4; BD-01 to BD-10).

The start rule checked here is the one of the contract's section "Changes after
review (9 December 2026)", review fix R9: every series starts after its own
newest synthetic row, never earlier than 28 days before FEED_START, and a
series without a row starts 28 days before FEED_START. BD-07 and BD-09 pinned
the older rule (every series from FEED_START) and were changed with it.

Three parts are checked:
- app/demo/wait_feed.py, the pure generation (no database, no clock);
- app/repositories/synthetic_wait_feed.py, the read of the newest rows and the
  only insert function of feed rows, with its guards G4 and G5;
- app/workers/demo_worker.py: run_wait_feed_once and read_bundle_end. The
  order of the worker pass (BD-11) is checked in test_p7_demo_forecast.py.

The tests marked "db" run inside the rolled-back transaction of the test
database (TST6-3); the fixture "no_synthetic_left" proves afterwards on a new
connection that no synthetic row is left. The insert function checks the
connected database itself. The worker is never started and no test connects to
causeway_traffic_demo. The clock is a made-up "now" passed in. Seeds, dates
and stored rows are MADE-UP test input; nothing here is a project result.
"""

import ast
import inspect
import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.base import Base
from app.demo import generator, wait_feed
from app.demo.regions import DEMO_REGIONS
from app.demo.wait_feed import WaitSeries
from app.ml import dataset_rules, ground_truth
from app.models import Location, WaitObservation
from app.repositories import provenance as provenance_repo
from app.repositories import synthetic_wait_feed as feed_repo
from app.repositories import wait_observations as wait_repo
from app.repositories.synthetic_wait_feed import FeedWait
from app.repositories.wait_observations import SyntheticWait
from app.schemas import journey_analytics as journey_analytics_schema
from app.services import journey_analytics as journey_analytics_service
from app.workers import demo_worker
from app.workers.startup import StartupRefused

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# made-up test input: a seed, a "now" (14:17:30 Singapore) and a bundle whose
# last day is 17 November, so FEED_START is 18 November 00:00 Singapore time
# and the earliest start of a series is 28 days before it, 21 October 00:00.
MADEUP_SEED: int = 9001
MADEUP_NOW: datetime = datetime(2026, 11, 19, 6, 17, 30, tzinfo=UTC)
MADEUP_BUNDLE_END: date = date(2026, 11, 17)
MADEUP_FEED_START: datetime = datetime(2026, 11, 17, 16, 0, tzinfo=UTC)
MADEUP_EARLIEST: datetime = datetime(2026, 10, 20, 16, 0, tzinfo=UTC)
SLOT: timedelta = timedelta(minutes=30)
# The last slot that ended at or before MADEUP_NOW starts at 05:30 UTC.
LAST_FINISHED_SLOT_START: datetime = datetime(2026, 11, 19, 5, 30, tzinfo=UTC)
# From FEED_START to 06:00 UTC of 19 November: 38 hours.
SLOTS_SINCE_FEED_START: int = 76
# From the earliest start to 06:00 UTC of 19 November: 28 days and 38 hours.
SLOTS_SINCE_EARLIEST: int = 28 * 48 + 76
# One pass writes at most 336 slots of a series, so an empty series needs five.
PASSES_TO_FILL: int = 5

# Typed from the contract (section 4.2), not imported.
EXPECTED_MARKER: str = "generated:demo_feed_v1"
EXPECTED_SERIES_KEYS: tuple[tuple[str, str, str], ...] = (
    ("WOODLANDS", "SG_TO_MY", "car"),
    ("WOODLANDS", "SG_TO_MY", "motorcycle"),
    ("WOODLANDS", "MY_TO_SG", "car"),
    ("WOODLANDS", "MY_TO_SG", "motorcycle"),
    ("TUAS", "SG_TO_MY", "car"),
    ("TUAS", "SG_TO_MY", "motorcycle"),
    ("TUAS", "MY_TO_SG", "car"),
    ("TUAS", "MY_TO_SG", "motorcycle"),
    ("JB_CIQ", "SG_TO_MY", "car"),
    ("JB_CIQ", "SG_TO_MY", "motorcycle"),
    ("JB_CIQ", "MY_TO_SG", "car"),
    ("JB_CIQ", "MY_TO_SG", "motorcycle"),
    ("SECOND_LINK", "SG_TO_MY", "car"),
    ("SECOND_LINK", "SG_TO_MY", "motorcycle"),
    ("SECOND_LINK", "MY_TO_SG", "car"),
    ("SECOND_LINK", "MY_TO_SG", "motorcycle"),
)
REFUSAL_TEXT: str = (
    "synthetic rows may be written only into causeway_traffic_demo or causeway_traffic_test"
)

StoredRow = tuple[datetime, Decimal]


def never_called(name: str) -> Callable[..., Any]:
    """A replacement that fails the test when it is called."""

    def fail(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"{name} must not be called")

    return fail


def series_of(key: tuple[str, str, str]) -> WaitSeries:
    """The feed series with this (checkpoint, direction, vehicle)."""
    return next(series for series in wait_feed.WAIT_SERIES if series.key == key)


def generated(series: WaitSeries, slots: range, seed: int = MADEUP_SEED) -> list[StoredRow]:
    """(observed_at, wait_minutes) of the generator's rows of these slots, sorted."""
    rows: list[StoredRow] = []
    for slot in slots:
        rows.extend(
            (wait.observed_at, wait.wait_minutes)
            for wait in wait_feed.generate_slot(seed, series, slot)
        )
    return sorted(rows)


def synthetic_waits(session: Session) -> list[tuple[str, WaitObservation]]:
    """Every synthetic wait with its checkpoint code, oldest first."""
    statement = (
        select(Location.code, WaitObservation)
        .join(Location, Location.id == WaitObservation.location_id)
        .where(WaitObservation.source == "synthetic")
        .order_by(WaitObservation.observed_at, WaitObservation.id)
    )
    return [(str(code), row) for code, row in session.execute(statement)]


def stored_by_series(
    session: Session, *, notes: str
) -> dict[tuple[str, str, str], list[StoredRow]]:
    """(observed_at, wait_minutes) of the synthetic waits with this note, per series, sorted."""
    found: dict[tuple[str, str, str], list[StoredRow]] = {}
    for code, row in synthetic_waits(session):
        if row.quality_notes != notes:
            continue
        found.setdefault((code, row.direction, row.travel_mode), []).append(
            (row.observed_at, row.wait_minutes)
        )
    return {key: sorted(rows) for key, rows in found.items()}


def table_counts(session: Session) -> dict[str, int]:
    """The number of rows of every table of the schema."""
    return {
        table.name: int(session.execute(select(func.count()).select_from(table)).scalar_one())
        for table in Base.metadata.sorted_tables
    }


# ---------------------------------------------------------------------
# The series and the constants (section 4.2)
# ---------------------------------------------------------------------
def test_bd08_there_are_sixteen_series_in_the_contract_order_and_none_is_a_bus() -> None:
    """BD-08: four checkpoints x two directions x car and motorcycle; index = checkpoint
    index x 4 + direction index x 2 + vehicle index; no bus series."""
    # Rule (section 4.2): the orders WOODLANDS, TUAS, JB_CIQ, SECOND_LINK; SG_TO_MY,
    # MY_TO_SG; car, motorcycle.
    assert tuple(series.key for series in wait_feed.WAIT_SERIES) == EXPECTED_SERIES_KEYS
    assert [series.index for series in wait_feed.WAIT_SERIES] == list(range(16))
    assert {series.travel_mode for series in wait_feed.WAIT_SERIES} == {"car", "motorcycle"}
    for series in wait_feed.WAIT_SERIES:
        checkpoint_index = wait_feed.CHECKPOINTS.index(series.location_code)
        direction_index = wait_feed.DIRECTIONS.index(series.direction)
        vehicle_index = wait_feed.VEHICLES.index(series.travel_mode)
        assert series.index == checkpoint_index * 4 + direction_index * 2 + vehicle_index


def test_a_malaysian_series_takes_the_singapore_region_of_its_crossing_and_direction() -> None:
    """Section 4.2: JB_CIQ uses the Woodlands region and SECOND_LINK the Tuas region, same
    direction. The Malaysian-side rows are invented from Singapore-side synthetic traffic."""
    source_checkpoint = {
        "WOODLANDS": "WOODLANDS",
        "TUAS": "TUAS",
        "JB_CIQ": "WOODLANDS",
        "SECOND_LINK": "TUAS",
    }
    for series in wait_feed.WAIT_SERIES:
        region = series.traffic_region
        assert region in DEMO_REGIONS
        assert region.location_code == source_checkpoint[series.location_code]
        assert region.direction == series.direction


def test_the_invented_constants_have_the_contract_values_and_say_that_they_are_invented() -> None:
    """Section 4.2 and lead decision Q4: rates 2.0 and 1.0, factor 0.6, stream 3, 30-minute
    slots, the cap 336, the marker; each invented constant carries its comment."""
    assert wait_feed.CAR_WAITS_PER_SLOT_MEAN == 2.0
    assert wait_feed.MOTORCYCLE_WAITS_PER_SLOT_MEAN == 1.0
    assert wait_feed.MOTORCYCLE_WAIT_FACTOR == 0.6
    assert wait_feed.WAIT_FEED_STREAM == 3
    assert wait_feed.SLOT_SECONDS == 1800
    assert demo_worker.WAIT_FEED_MAX_SLOTS == 336
    assert feed_repo.FEED_NOTE == EXPECTED_MARKER
    # The marker starts with the note of the loaded bundle rows and still differs from it.
    assert feed_repo.FEED_NOTE.startswith(ground_truth.NOTE_GENERATED + ":")
    assert len(feed_repo.FEED_NOTE) <= ground_truth.MAX_NOTES_LENGTH

    lines = inspect.getsource(wait_feed).splitlines()
    for name in (
        "CAR_WAITS_PER_SLOT_MEAN",
        "MOTORCYCLE_WAITS_PER_SLOT_MEAN",
        "MOTORCYCLE_WAIT_FACTOR",
    ):
        at = next(index for index, line in enumerate(lines) if line.startswith(f"{name}:"))
        comment: list[str] = []
        while lines[at - 1].startswith("#"):
            at -= 1
            comment.insert(0, lines[at])
        assert "invented for the demonstration" in " ".join(comment), name


def test_the_module_says_what_the_malaysian_side_rows_are() -> None:
    """Section 4.2: the docstring says that the Malaysian-side rows are invented from
    Singapore-side synthetic traffic and are not a model of the Malaysian side."""
    text = " ".join((wait_feed.__doc__ or "").split())
    assert "invented from the SINGAPORE-side synthetic traffic" in text
    assert "NOT a model of the Malaysian side" in text
    assert "invented for the demonstration" in text


# ---------------------------------------------------------------------
# BD-01, BD-02: the random stream
# ---------------------------------------------------------------------
def reference_slot(seed: int, series: WaitSeries, slot: int) -> list[StoredRow]:
    """The rows of one slot, worked out again here from the text of section 4.2.

    Stream SeedSequence([seed, 3, series index, slot index]); count Poisson
    (2.0 car, 1.0 motorcycle); per row a whole-second offset inside the slot
    and normal(0, 4) noise; minutes 5.0 + 1.5 x vehicles of the 5-minute
    bucket, x 0.6 for a motorcycle, cut to 0 to 600, 2 decimals.
    """
    rng = np.random.default_rng(np.random.SeedSequence([seed, 3, series.index, slot]))
    start = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=slot * 1800)
    rows: list[StoredRow] = []
    for _ in range(int(rng.poisson(2.0 if series.travel_mode == "car" else 1.0))):
        offset = int(rng.integers(0, 1800))
        noise = float(rng.normal(0.0, 4.0))
        joined = start + timedelta(seconds=offset)
        record = generator.generate_bucket(
            seed, series.traffic_region, dataset_rules.bucket_start(joined)
        )
        minutes = 5.0 + 1.5 * record.total_vehicle_count + noise
        if series.travel_mode == "motorcycle":
            minutes *= 0.6
        minutes = min(max(minutes, 0.0), 600.0) + 0.0
        rows.append((joined, Decimal(f"{minutes:.2f}")))
    # In time order; two rows of the same second keep the order of the draws.
    rows.sort(key=lambda row: row[0])
    return rows


def test_bd01_the_same_seed_series_and_slot_give_the_same_rows() -> None:
    """BD-01: generate_slot twice, in another call order and with the memory of bucket
    counts -> the same rows; they equal the rows worked out from the contract text."""
    first_slot = wait_feed.slot_index(MADEUP_FEED_START)
    slots = range(first_slot, first_slot + 48)
    total = 0
    for series in wait_feed.WAIT_SERIES:
        forward = [wait_feed.generate_slot(MADEUP_SEED, series, slot) for slot in slots]
        memory: dict[tuple[int, datetime], int] = {}
        backward = [
            wait_feed.generate_slot(MADEUP_SEED, series, slot, bucket_totals=memory)
            for slot in reversed(slots)
        ]
        # Rule (section 4.2): the rows of a slot depend only on seed, series and slot.
        assert forward == list(reversed(backward))
        for slot, rows in zip(slots, forward, strict=True):
            assert [(row.observed_at, row.wait_minutes) for row in rows] == reference_slot(
                MADEUP_SEED, series, slot
            )
            assert {(row.location_code, row.direction, row.travel_mode) for row in rows} <= {
                series.key
            }
            total += len(rows)
    # The check above compared real rows, not empty lists.
    assert total > 16 * 48 // 2


def test_bd02_another_series_slot_or_seed_gives_another_stream() -> None:
    """BD-02: two series with the SAME traffic region and vehicle (Woodlands and JB_CIQ),
    two neighbouring slots and two seeds each give other rows."""
    first_slot = wait_feed.slot_index(MADEUP_FEED_START)
    slots = range(first_slot, first_slot + 48)

    def shape(series: WaitSeries, slot: int, seed: int = MADEUP_SEED) -> list[tuple[int, Decimal]]:
        """(seconds into the slot, minutes) of the rows: comparable between slots."""
        start = wait_feed.slot_start(slot)
        return [
            (int((row.observed_at - start).total_seconds()), row.wait_minutes)
            for row in wait_feed.generate_slot(seed, series, slot)
        ]

    woodlands = series_of(("WOODLANDS", "SG_TO_MY", "car"))
    jb_ciq = series_of(("JB_CIQ", "SG_TO_MY", "car"))
    assert woodlands.traffic_region == jb_ciq.traffic_region
    # Rule (section 4.2): the series index is part of the stream.
    assert [shape(woodlands, slot) for slot in slots] != [shape(jb_ciq, slot) for slot in slots]
    # Every pair of series differs, not only this one.
    all_shapes = [
        tuple(tuple(shape(series, slot)) for slot in slots) for series in wait_feed.WAIT_SERIES
    ]
    assert len(set(all_shapes)) == 16
    # Rule (section 4.2): the slot index is part of the stream.
    assert [shape(woodlands, slot) for slot in slots] != [
        shape(woodlands, slot + 1) for slot in slots
    ]
    # The seed is part of the stream.
    assert [shape(woodlands, slot) for slot in slots] != [
        shape(woodlands, slot, MADEUP_SEED + 1) for slot in slots
    ]


# ---------------------------------------------------------------------
# BD-03: the range of the minutes and of the times
# ---------------------------------------------------------------------
def test_bd03_minutes_are_within_0_to_600_and_each_time_is_inside_its_slot() -> None:
    """BD-03: over two days of all 16 series: 0 <= minutes <= 600 with 2 decimals, whole
    seconds, slot start <= time < slot end, and no time after "now"."""
    slots = wait_feed.slots_to_write(
        newest=None, earliest=MADEUP_FEED_START, now=MADEUP_NOW, max_slots=336
    )
    assert len(slots) == SLOTS_SINCE_FEED_START
    count = 0
    for series in wait_feed.WAIT_SERIES:
        for slot in slots:
            start = wait_feed.slot_start(slot)
            for row in wait_feed.generate_slot(MADEUP_SEED, series, slot):
                count += 1
                assert Decimal("0") <= row.wait_minutes <= Decimal("600")
                assert row.wait_minutes == row.wait_minutes.quantize(Decimal("0.01"))
                assert row.observed_at.utcoffset() == timedelta(0)
                assert row.observed_at.microsecond == 0
                assert start <= row.observed_at < start + SLOT
                # Rule (section 4.2): no row is ever in the future.
                assert row.observed_at < MADEUP_NOW
    assert count > 0


@pytest.mark.parametrize(
    ("madeup_total", "expected"),
    [(1000, Decimal("600.00")), (-1000, Decimal("0.00"))],
    ids=["cut-at-600", "cut-at-0"],
)
def test_bd03_a_value_outside_the_range_is_cut(
    monkeypatch: pytest.MonkeyPatch, madeup_total: int, expected: Decimal
) -> None:
    """BD-03: with a MADE-UP, impossible vehicle count the formula leaves the range and the
    result is cut to 600 or to 0, for car and motorcycle; never "-0.00"."""

    class MadeupRecord:
        total_vehicle_count = madeup_total

    monkeypatch.setattr(
        wait_feed.generator, "generate_bucket", lambda seed, region, bucket: MadeupRecord()
    )
    first_slot = wait_feed.slot_index(MADEUP_FEED_START)
    for key in (("WOODLANDS", "SG_TO_MY", "car"), ("WOODLANDS", "SG_TO_MY", "motorcycle")):
        rows = [
            row
            for slot in range(first_slot, first_slot + 24)
            for row in wait_feed.generate_slot(MADEUP_SEED, series_of(key), slot)
        ]
        assert rows
        assert {row.wait_minutes for row in rows} == {expected}
        assert {str(row.wait_minutes) for row in rows} == {str(expected)}


def test_the_feed_makes_no_series_for_another_vehicle() -> None:
    """D3 (no bus): a made-up bus series is refused by generate_slot."""
    bus = WaitSeries(
        index=99,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="bus",
        traffic_region=DEMO_REGIONS[0],
    )
    with pytest.raises(ValueError, match="car and motorcycle rows only"):
        wait_feed.generate_slot(MADEUP_SEED, bus, wait_feed.slot_index(MADEUP_FEED_START))


# ---------------------------------------------------------------------
# The slots of one pass (section 4.2, steps 2 to 4)
# ---------------------------------------------------------------------
def test_feed_start_is_midnight_singapore_time_of_the_day_after_the_bundles_last_day() -> None:
    """Section 4.2: end_date 2026-11-24 -> FEED_START 25 November 00:00 Singapore time,
    which is 24 November 16:00 UTC and the start of a slot."""
    start = wait_feed.feed_start(date(2026, 11, 24))
    assert start == datetime(2026, 11, 24, 16, 0, tzinfo=UTC)
    assert start.astimezone(ground_truth.SINGAPORE).replace(tzinfo=None) == datetime(2026, 11, 25)
    assert wait_feed.slot_start(wait_feed.slot_index(start)) == start
    assert wait_feed.feed_start(MADEUP_BUNDLE_END) == MADEUP_FEED_START


def test_the_earliest_start_is_28_days_before_feed_start() -> None:
    """Changes after review (R9): no series starts earlier than FEED_BACKFILL_DAYS = 28 days
    before FEED_START. 28 days is the pattern window of GET /journey/analytics; the value is
    typed in the feed module (it does not import the API's schema) and says it is invented."""
    assert wait_feed.FEED_BACKFILL_DAYS == 28
    assert wait_feed.FEED_BACKFILL_DAYS == journey_analytics_schema.PATTERN_WINDOW_DAYS
    earliest = wait_feed.earliest_start(date(2026, 11, 24))
    # end_date 24 November -> FEED_START 25 November -> 28 October 00:00 Singapore time.
    assert earliest == datetime(2026, 10, 27, 16, 0, tzinfo=UTC)
    assert earliest.astimezone(ground_truth.SINGAPORE).replace(tzinfo=None) == datetime(
        2026, 10, 28
    )
    assert wait_feed.feed_start(date(2026, 11, 24)) - earliest == timedelta(days=28)
    assert wait_feed.slot_start(wait_feed.slot_index(earliest)) == earliest
    assert wait_feed.earliest_start(MADEUP_BUNDLE_END) == MADEUP_EARLIEST
    source = inspect.getsource(wait_feed)
    constant_at = source.index("FEED_BACKFILL_DAYS: Final[int]")
    assert "invented for the demonstration" in source[constant_at - 200 : constant_at]


def test_the_slot_index_is_unix_seconds_divided_by_1800() -> None:
    """Section 4.2: slot index = Unix seconds // 1800; a naive time is a ValueError."""
    at = datetime(2026, 11, 19, 6, 17, 30, 999_999, tzinfo=UTC)
    assert wait_feed.slot_index(at) == int(at.timestamp()) // 1800
    assert wait_feed.slot_start(wait_feed.slot_index(at)) == datetime(
        2026, 11, 19, 6, 0, tzinfo=UTC
    )
    with pytest.raises(ValueError):
        wait_feed.slot_index(datetime(2026, 11, 19, 6, 17, 30))


def slot_starts(slots: range) -> list[datetime]:
    """The start times of these slots."""
    return [wait_feed.slot_start(slot) for slot in slots]


def test_the_slots_of_a_series_without_a_row_run_from_the_earliest_start() -> None:
    """Section 4.2 steps 2 and 3 with the start rule of R9: no synthetic row -> from the
    earliest start (28 days before FEED_START); the last slot is the last one that ENDED at
    or before now. (The pure function takes the earliest start as a value; the made-up one
    below is FEED_START itself, so the whole range fits under the cap.)"""
    whole = wait_feed.slots_to_write(
        newest=None, earliest=MADEUP_EARLIEST, now=MADEUP_NOW, max_slots=10_000
    )
    assert slot_starts(whole)[0] == MADEUP_EARLIEST
    assert slot_starts(whole)[-1] == LAST_FINISHED_SLOT_START
    assert len(whole) == SLOTS_SINCE_EARLIEST
    # With the worker's cap the range needs five passes.
    assert -(-len(whole) // demo_worker.WAIT_FEED_MAX_SLOTS) == PASSES_TO_FILL

    slots = wait_feed.slots_to_write(
        newest=None, earliest=MADEUP_FEED_START, now=MADEUP_NOW, max_slots=336
    )
    starts = slot_starts(slots)
    assert starts[0] == MADEUP_FEED_START
    assert starts[-1] == LAST_FINISHED_SLOT_START
    assert len(starts) == SLOTS_SINCE_FEED_START

    # Exactly on a boundary the slot that has just ended is written; one microsecond
    # earlier it is not.
    boundary = datetime(2026, 11, 19, 6, 30, tzinfo=UTC)
    at_boundary = wait_feed.slots_to_write(
        newest=None, earliest=MADEUP_FEED_START, now=boundary, max_slots=336
    )
    assert slot_starts(at_boundary)[-1] == datetime(2026, 11, 19, 6, 0, tzinfo=UTC)
    just_before = wait_feed.slots_to_write(
        newest=None,
        earliest=MADEUP_FEED_START,
        now=boundary - timedelta(microseconds=1),
        max_slots=336,
    )
    assert slot_starts(just_before)[-1] == LAST_FINISHED_SLOT_START


def test_the_slots_continue_after_the_slot_of_the_newest_row_but_never_before_the_earliest() -> (
    None
):
    """Section 4.2 step 2 with the start rule of R9: the slot after the one that holds the
    newest row, but not before the earliest start; up to date -> nothing; a row "ahead of
    now" -> nothing."""

    def starts_for(newest: datetime | None) -> list[datetime]:
        return slot_starts(
            wait_feed.slots_to_write(
                newest=newest, earliest=MADEUP_FEED_START, now=MADEUP_NOW, max_slots=336
            )
        )

    # A newest row at 03:47:12 UTC sits in the slot 03:30; the feed goes on at 04:00.
    newest = datetime(2026, 11, 19, 3, 47, 12, tzinfo=UTC)
    assert starts_for(newest) == [
        datetime(2026, 11, 19, 4, 0, tzinfo=UTC),
        datetime(2026, 11, 19, 4, 30, tzinfo=UTC),
        datetime(2026, 11, 19, 5, 0, tzinfo=UTC),
        LAST_FINISHED_SLOT_START,
    ]
    # A row exactly on a slot start belongs to that slot.
    assert starts_for(datetime(2026, 11, 19, 5, 0, tzinfo=UTC)) == [LAST_FINISHED_SLOT_START]
    # A newest row before the earliest start (an old loaded row): the earliest start wins.
    assert starts_for(datetime(2026, 11, 10, 9, 0, tzinfo=UTC))[0] == MADEUP_FEED_START
    # A newest row between the real earliest start and FEED_START (a bundle row of 10
    # November): the series goes on right after it, BEFORE FEED_START (R9).
    after_bundle_row = slot_starts(
        wait_feed.slots_to_write(
            newest=datetime(2026, 11, 10, 9, 0, tzinfo=UTC),
            earliest=MADEUP_EARLIEST,
            now=MADEUP_NOW,
            max_slots=336,
        )
    )
    assert after_bundle_row[0] == datetime(2026, 11, 10, 9, 30, tzinfo=UTC) < MADEUP_FEED_START
    # Up to date: the newest row is in the last finished slot.
    assert starts_for(LAST_FINISHED_SLOT_START + timedelta(minutes=29)) == []
    # A row in the unfinished slot or later: nothing, and nothing negative.
    assert starts_for(MADEUP_NOW) == []
    assert starts_for(MADEUP_NOW + timedelta(days=2)) == []
    # An earliest start still ahead of now: nothing.
    ahead = wait_feed.slots_to_write(
        newest=None, earliest=MADEUP_NOW + timedelta(days=1), now=MADEUP_NOW, max_slots=336
    )
    assert len(ahead) == 0


def test_a_pass_stops_at_the_cap_counted_from_the_first_slot() -> None:
    """Section 4.2 step 4: at most max_slots slots per series and pass, from the oldest."""
    far_now = MADEUP_FEED_START + timedelta(days=30, minutes=7)
    slots = wait_feed.slots_to_write(
        newest=None, earliest=MADEUP_FEED_START, now=far_now, max_slots=336
    )
    starts = slot_starts(slots)
    assert len(starts) == 336
    assert starts[0] == MADEUP_FEED_START
    assert starts[-1] == MADEUP_FEED_START + timedelta(days=7) - SLOT
    assert (
        len(
            wait_feed.slots_to_write(
                newest=None, earliest=MADEUP_FEED_START, now=far_now, max_slots=5
            )
        )
        == 5
    )
    with pytest.raises(ValueError):
        wait_feed.slots_to_write(newest=None, earliest=MADEUP_FEED_START, now=far_now, max_slots=0)
    with pytest.raises(ValueError):
        wait_feed.slots_to_write(
            newest=None, earliest=MADEUP_FEED_START, now=datetime(2026, 12, 1, 0, 0), max_slots=5
        )


# ---------------------------------------------------------------------
# BD-05: the guards of the insert function (G4, G5), no database
# ---------------------------------------------------------------------
class _FakeResult:
    """The answer of the fake session: one database name."""

    def __init__(self, value: str) -> None:
        self._value = value

    def scalar_one(self) -> str:
        return self._value


class FakeSession:
    """A made-up session connected to "causeway_traffic"; it records every statement."""

    def __init__(self, database_name: str = "causeway_traffic") -> None:
        self.database_name = database_name
        self.statements: list[str] = []

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> _FakeResult:
        self.statements.append(str(statement))
        return _FakeResult(self.database_name)


def madeup_feed_wait(**overrides: Any) -> FeedWait:
    """One made-up feed row (test input, not a result)."""
    values: dict[str, Any] = {
        "location_code": "WOODLANDS",
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "observed_at": datetime(2026, 11, 19, 5, 40, 11, tzinfo=UTC),
        "wait_minutes": Decimal("10.00"),
    }
    values.update(overrides)
    return FeedWait(**values)


@pytest.mark.parametrize(
    "database_name", ["causeway_traffic", "postgres", "causeway_traffic_demo_copy"]
)
@pytest.mark.parametrize("rows", [[madeup_feed_wait()], []], ids=["one-row", "no-row"])
def test_bd05_the_insert_function_raises_for_another_database_before_any_statement(
    database_name: str, rows: list[FeedWait]
) -> None:
    """BD-05 (G4): current_database() is not the demo or the test database -> ValueError;
    the only statement that ran is the check itself, also for an empty list."""
    fake = FakeSession(database_name)

    # Rule (section 4.3, G4): the guard is the first statement of the insert function.
    with pytest.raises(ValueError) as caught:
        feed_repo.insert_feed_waits(fake, rows)  # type: ignore[arg-type]

    assert str(caught.value) == REFUSAL_TEXT
    assert len(fake.statements) == 1
    assert "current_database()" in fake.statements[0]


def test_bd05_the_first_statement_of_the_insert_function_is_the_provenance_guard() -> None:
    """BD-05 (G4): read from the source: after the docstring, the first statement of
    insert_feed_waits is provenance_repo.assert_synthetic_writes_allowed(session)."""
    tree = ast.parse(inspect.getsource(feed_repo))
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "insert_feed_waits"
    )
    body = list(function.body)
    assert isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)  # docstring
    first = body[1]
    assert isinstance(first, ast.Expr)
    assert ast.unparse(first.value) == "provenance_repo.assert_synthetic_writes_allowed(session)"
    assert feed_repo.provenance_repo is provenance_repo


def test_g5_the_insert_function_takes_no_source_status_or_note() -> None:
    """Section 4.3, G5: insert_feed_waits(session, rows) and nothing else; a feed row has no
    field for the source, the status, the note, a user or a review time."""
    parameters = list(inspect.signature(feed_repo.insert_feed_waits).parameters)
    assert parameters == ["session", "rows"]
    assert list(FeedWait.__dataclass_fields__) == [
        "location_code",
        "direction",
        "travel_mode",
        "observed_at",
        "wait_minutes",
    ]
    # No other public function of the module writes.
    public = sorted(
        name
        for name, value in vars(feed_repo).items()
        if inspect.isfunction(value)
        and value.__module__ == feed_repo.__name__
        and not name.startswith("_")
    )
    assert public == ["insert_feed_waits", "newest_synthetic_observed_at"]


def test_run_wait_feed_once_refuses_a_naive_now_and_a_cap_below_one() -> None:
    """Section 4.2: a naive "now" or max_slots < 1 is a ValueError before any session."""
    with pytest.raises(ValueError):
        demo_worker.run_wait_feed_once(
            never_called("the session factory"),
            seed=MADEUP_SEED,
            bundle_end_date=MADEUP_BUNDLE_END,
            now=datetime(2026, 11, 19, 6, 17, 30),
        )
    with pytest.raises(ValueError):
        demo_worker.run_wait_feed_once(
            never_called("the session factory"),
            seed=MADEUP_SEED,
            bundle_end_date=MADEUP_BUNDLE_END,
            now=MADEUP_NOW,
            max_slots=0,
        )


# ---------------------------------------------------------------------
# read_bundle_end (section 4.2)
# ---------------------------------------------------------------------
def test_the_worker_reads_the_last_day_from_the_bundle_manifest(tmp_path: Path) -> None:
    """Section 4.2: end_date of generator_manifest.json; no manifest or no usable end_date
    -> StartupRefused; read_seed still reads the same manifest."""
    with pytest.raises(StartupRefused, match="demo_reset.ps1"):
        demo_worker.read_bundle_end(tmp_path / "missing")
    folder = tmp_path / "bundle"
    generator.write_bundle(
        folder, seed=MADEUP_SEED, start_date=date(2026, 9, 1), end_date=date(2026, 9, 2)
    )
    assert demo_worker.read_bundle_end(folder) == date(2026, 9, 2)
    assert demo_worker.read_seed(folder) == MADEUP_SEED

    manifest_path = folder / generator.MANIFEST_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for madeup_value in ("02/09/2026", 20260902, None):
        manifest["end_date"] = madeup_value
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(StartupRefused, match="end_date must be a date"):
            demo_worker.read_bundle_end(folder)
    del manifest["end_date"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(StartupRefused, match="end_date must be a date"):
        demo_worker.read_bundle_end(folder)
    manifest_path.write_text("not json", encoding="utf-8")
    with pytest.raises(StartupRefused, match="cannot be used"):
        demo_worker.read_bundle_end(folder)


# ---------------------------------------------------------------------
# BD-10: the API process never loads the feed (G6)
# ---------------------------------------------------------------------
PROBE_SCRIPT: str = """
import importlib
import json
import pkgutil
import sys

WATCHED = json.loads(sys.argv[1])


def loaded():
    return sorted(
        name
        for name in sys.modules
        if any(name == wanted or name.startswith(wanted + ".") for wanted in WATCHED)
    )


result = {}
import app.main  # noqa: E402
import app.api  # noqa: E402
import app.schemas  # noqa: E402
import app.services  # noqa: E402

result["after_app_main"] = loaded()
for package in (app.api, app.schemas):
    for module in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
        importlib.import_module(module.name)
result["after_api_modules"] = loaded()
# Last stage: the feed repository itself, so the check must now see it.
importlib.import_module("app.repositories.synthetic_wait_feed")
result["after_last_stage"] = loaded()
print(json.dumps(result))
"""
FEED_MODULES: tuple[str, ...] = (
    "app.repositories.synthetic_wait_feed",
    "app.demo",
    "app.workers.demo_worker",
)


def forbidden_modules_of_the_api_import_test() -> tuple[str, ...]:
    """FORBIDDEN_MODULES of tests/test_api_phase8_imports.py, read from its source text."""
    source = (BACKEND_DIR / "tests" / "test_api_phase8_imports.py").read_text(encoding="utf-8")
    for node in ast.parse(source).body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "FORBIDDEN_MODULES"
            and node.value is not None
        ):
            return tuple(ast.literal_eval(node.value))
    raise AssertionError("FORBIDDEN_MODULES was not found in test_api_phase8_imports.py")


def test_bd10_the_feed_repository_is_banned_for_the_api_process() -> None:
    """BD-10 (G6): the name is in FORBIDDEN_MODULES of the API import test, so that test
    fails when an API module imports the insert function. app.demo and app.workers, where
    the generation and the worker step live, are banned there as well."""
    forbidden = forbidden_modules_of_the_api_import_test()
    assert "app.repositories.synthetic_wait_feed" in forbidden
    assert "app.demo" in forbidden
    assert "app.workers" in forbidden


def test_bd10_the_api_process_does_not_load_the_feed_and_the_check_can_see_it() -> None:
    """BD-10 (G6): in a fresh process "import app.main" and every module below app.api and
    app.schemas load neither the feed repository nor app.demo nor the demo worker; after
    the repository is imported on purpose the same check finds it."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    completed = subprocess.run(
        [sys.executable, "-c", PROBE_SCRIPT, json.dumps(FEED_MODULES)],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    # stderr is not shown: only the exit code and the one JSON line are used.
    assert completed.returncode == 0, "the fresh Python process could not import the modules"
    result = json.loads(completed.stdout.strip().splitlines()[-1])

    assert result["after_app_main"] == []
    assert result["after_api_modules"] == []
    # The repository itself needs neither app.demo nor the worker.
    assert result["after_last_stage"] == ["app.repositories.synthetic_wait_feed"]


# ---------------------------------------------------------------------
# The database tests (db, TST6-3)
# ---------------------------------------------------------------------
def run_feed(
    worker_sessions: Callable[[], Session],
    *,
    now: datetime = MADEUP_NOW,
    bundle_end_date: date = MADEUP_BUNDLE_END,
    **kwargs: Any,
) -> int:
    """One pass of the wait feed with the made-up seed."""
    return demo_worker.run_wait_feed_once(
        worker_sessions, seed=MADEUP_SEED, bundle_end_date=bundle_end_date, now=now, **kwargs
    )


def earliest_day(earliest: datetime) -> date:
    """The Singapore date of the earliest start (the first day a feed row may have)."""
    return ground_truth.singapore_date(earliest)


def run_feed_until_up_to_date(
    worker_sessions: Callable[[], Session],
    *,
    now: datetime = MADEUP_NOW,
    bundle_end_date: date = MADEUP_BUNDLE_END,
) -> list[int]:
    """Passes of the wait feed, as the worker repeats them, until one inserts nothing.

    Returns the rows inserted by each pass that inserted any. A series
    without a row starts 28 days before FEED_START and one pass writes at
    most 336 slots of it, so an empty database needs several passes.
    """
    inserted: list[int] = []
    for _ in range(20):
        rows = run_feed(worker_sessions, now=now, bundle_end_date=bundle_end_date)
        if rows == 0:
            return inserted
        inserted.append(rows)
    raise AssertionError("the wait feed did not come up to date in 20 passes")


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_bd04_every_feed_row_is_synthetic_accepted_marked_and_unattributed(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """BD-04, BD-08: after one pass every row has source synthetic, status accepted, the
    marker, no user, no review time and no cleared time; all 16 series appear, no bus; the
    stored values are exactly the generator's. With no stored row every series starts at
    the earliest start, 28 days before FEED_START (R9), and the pass stops at the cap."""
    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    inserted = run_feed(worker_sessions)

    rows = synthetic_waits(db_session)
    assert inserted == len(rows) > 0
    for _, row in rows:
        # Rule (section 4.2, row columns).
        assert row.source == "synthetic"
        assert row.quality_status == "accepted"
        assert row.quality_notes == EXPECTED_MARKER
        assert row.user_id is None
        assert row.reviewed_at is None
        assert row.cleared_at is None
        assert row.travel_mode in ("car", "motorcycle")
        assert Decimal("0") <= row.wait_minutes <= Decimal("600")
        # Rule (section 4.2, R9): not before the earliest start and never in the future.
        assert MADEUP_EARLIEST <= row.observed_at < MADEUP_NOW

    stored = stored_by_series(db_session, notes=EXPECTED_MARKER)
    # Rule (BD-08): all 16 series, and no other (no bus).
    assert sorted(stored) == sorted(EXPECTED_SERIES_KEYS)
    slots = wait_feed.slots_to_write(
        newest=None, earliest=MADEUP_EARLIEST, now=MADEUP_NOW, max_slots=336
    )
    assert len(slots) == 336
    for series in wait_feed.WAIT_SERIES:
        assert stored[series.key] == generated(series, slots), series.key


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_bd05_the_guard_runs_first_and_a_refusal_writes_nothing(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BD-05 (G4): on the test database the guard is called once and passes; with a guard
    that refuses (as in causeway_traffic) no row is written."""
    calls: list[str] = []
    original = provenance_repo.assert_synthetic_writes_allowed

    def recording_guard(session: Session) -> str:
        name = original(session)
        calls.append(name)
        return name

    monkeypatch.setattr(provenance_repo, "assert_synthetic_writes_allowed", recording_guard)
    # Rule (contract TST6-3): a MADE-UP row, rolled back after the test.
    written = feed_repo.insert_feed_waits(db_session, [madeup_feed_wait()])
    assert written == 1
    assert calls == ["causeway_traffic_test"]
    assert len(synthetic_waits(db_session)) == 1

    def refusing_guard(session: Session) -> str:
        raise ValueError(REFUSAL_TEXT)

    monkeypatch.setattr(provenance_repo, "assert_synthetic_writes_allowed", refusing_guard)
    with pytest.raises(ValueError) as caught:
        feed_repo.insert_feed_waits(
            db_session, [madeup_feed_wait(observed_at=datetime(2026, 11, 19, 5, 50, tzinfo=UTC))]
        )
    assert str(caught.value) == REFUSAL_TEXT
    assert len(synthetic_waits(db_session)) == 1


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_the_insert_function_refuses_a_naive_time_and_an_unknown_checkpoint(
    db_session: Session,
) -> None:
    """A naive observed_at or a checkpoint code that is not seeded is a ValueError and no
    row of the call is written, also not the good row offered with it."""
    for madeup_bad in (
        madeup_feed_wait(observed_at=datetime(2026, 11, 19, 5, 40, 11)),
        madeup_feed_wait(location_code="MADEUP_CHECKPOINT"),
    ):
        with pytest.raises(ValueError):
            feed_repo.insert_feed_waits(db_session, [madeup_feed_wait(), madeup_bad])
    assert synthetic_waits(db_session) == []
    assert feed_repo.newest_synthetic_observed_at(db_session) == {}


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_bd06_the_feed_continues_each_series_after_its_newest_row(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """BD-06: every series has a newest stored row (MADE-UP, in the first slot after
    FEED_START). One pass writes each series from the slot AFTER that row up to the last
    finished slot, and nothing in or before the slot of the row; a second pass at the same
    time writes nothing; 65 minutes later only the two new slots are written, per series,
    and nothing is stored twice. (The fill of a series WITHOUT a row, over five passes, is
    in the R9 test below.)"""
    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    madeup_newest = MADEUP_FEED_START + timedelta(minutes=10)
    feed_repo.insert_feed_waits(
        db_session,
        [
            madeup_feed_wait(
                location_code=series.location_code,
                direction=series.direction,
                travel_mode=series.travel_mode,
                observed_at=madeup_newest,
            )
            for series in wait_feed.WAIT_SERIES
        ],
    )
    db_session.commit()
    seeded = stored_by_series(db_session, notes=EXPECTED_MARKER)
    assert sorted(seeded) == sorted(EXPECTED_SERIES_KEYS)

    first = run_feed(worker_sessions)
    before = stored_by_series(db_session, notes=EXPECTED_MARKER)
    assert first == sum(len(rows) for rows in before.values()) - len(EXPECTED_SERIES_KEYS)
    resume = wait_feed.slot_index(madeup_newest) + 1
    continued = range(resume, wait_feed.slot_index(LAST_FINISHED_SLOT_START) + 1)
    assert len(continued) == SLOTS_SINCE_FEED_START - 1
    for series in wait_feed.WAIT_SERIES:
        # Rule (R9): a series starts at the slot after its own newest synthetic row.
        assert before[series.key] == seeded[series.key] + generated(series, continued), series.key

    # Rule (section 4.2): up to date -> nothing; running twice gives no duplicate.
    assert run_feed(worker_sessions) == 0
    assert stored_by_series(db_session, notes=EXPECTED_MARKER) == before

    # 65 minutes later (07:22:30 UTC): the slots 06:00 and 06:30 have ended.
    later_now = MADEUP_NOW + timedelta(minutes=65)
    new_slots = range(
        wait_feed.slot_index(LAST_FINISHED_SLOT_START) + 1,
        wait_feed.slot_index(LAST_FINISHED_SLOT_START) + 3,
    )
    assert [wait_feed.slot_start(slot) for slot in new_slots] == [
        datetime(2026, 11, 19, 6, 0, tzinfo=UTC),
        datetime(2026, 11, 19, 6, 30, tzinfo=UTC),
    ]
    later = run_feed(worker_sessions, now=later_now)
    after = stored_by_series(db_session, notes=EXPECTED_MARKER)
    expected_new = 0
    for series in wait_feed.WAIT_SERIES:
        new_rows = generated(series, new_slots)
        expected_new += len(new_rows)
        # The old rows are unchanged and the new ones follow them: no row twice.
        assert after[series.key] == before[series.key] + new_rows, series.key
        assert len(set(after[series.key])) == len(after[series.key])
    assert later == expected_new > 0

    # A third pass at that time: nothing again.
    assert run_feed(worker_sessions, now=later_now) == 0
    assert stored_by_series(db_session, notes=EXPECTED_MARKER) == after


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_bd07_the_first_row_is_not_before_the_earliest_start_and_a_pass_stops_at_the_cap(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """BD-07 with the start rule of R9: manifest end_date D, no synthetic row, "now" 20 days
    after FEED_START: no row before 28 days before D + 1 day 00:00 Singapore time (here 21
    October 00:00); one pass writes exactly the first 336 slots (7 days) of each series (the
    module's own cap); the next pass goes on after them. (Before R9 this test pinned the
    first row at FEED_START, 18 November.)"""
    far_now = MADEUP_FEED_START + timedelta(days=20, hours=3, minutes=7)
    cap_end = MADEUP_EARLIEST + timedelta(days=7)
    first_slot = wait_feed.slot_index(MADEUP_EARLIEST)

    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    inserted = run_feed(worker_sessions, now=far_now)

    stored = stored_by_series(db_session, notes=EXPECTED_MARKER)
    assert inserted == sum(len(rows) for rows in stored.values())
    for series in wait_feed.WAIT_SERIES:
        rows = stored[series.key]
        # Rule (R9): never earlier than 28 days before FEED_START, and a series without a
        # row starts there.
        assert min(at for at, _ in rows) >= MADEUP_EARLIEST
        assert rows[0][0].astimezone(ground_truth.SINGAPORE).date() == date(2026, 10, 21)
        # Rule (section 4.2, step 4): WAIT_FEED_MAX_SLOTS = 336 slots per series and pass.
        assert max(at for at, _ in rows) < cap_end
        assert rows == generated(series, range(first_slot, first_slot + 336)), series.key

    # The next pass with a small cap: each series goes on after the slot of its newest row.
    second = run_feed(worker_sessions, now=far_now, max_slots=4)
    assert second > 0
    after = stored_by_series(db_session, notes=EXPECTED_MARKER)
    for series in wait_feed.WAIT_SERIES:
        old = stored[series.key]
        resume = wait_feed.slot_index(old[-1][0]) + 1
        assert after[series.key] == old + generated(series, range(resume, resume + 4)), series.key
        assert len(set(after[series.key])) == len(after[series.key])


def madeup_bundle_rows(session: Session, days: tuple[date, ...]) -> list[SyntheticWait]:
    """The loader's rows of WOODLANDS SG_TO_MY car for these days (made-up test input).

    Made by the bundle generator and stored the loader's way
    (replace_synthetic_waits), so they carry the note "generated".
    """
    location_id = int(
        session.execute(select(Location.id).where(Location.code == "WOODLANDS")).scalar_one()
    )
    rows = [
        SyntheticWait(
            location_id=location_id,
            direction=wait.direction,
            travel_mode=wait.travel_mode,
            observed_at=wait.observed_at,
            wait_minutes=wait.wait_minutes,
        )
        for day in days
        for wait in generator.generate_waits_for_day(MADEUP_SEED, DEMO_REGIONS[0], day)
        if wait.travel_mode == "car"
    ]
    assert rows
    wait_repo.replace_synthetic_waits(session, rows)
    session.commit()
    return rows


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_bd09_the_feed_never_writes_on_top_of_bundle_rows_of_a_series(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """BD-09 with the start rule of R9: bundle rows of WOODLANDS SG_TO_MY car up to
    yesterday, and a manifest that names an OLDER last day (it does not match the
    database): the feed writes no row of that series at or before its newest bundle row,
    while the series without a row (all of JB_CIQ, and Woodlands motorcycle) start 28 days
    before FEED_START and stop at the cap of one pass. (Before R9 they started at
    FEED_START.)"""
    yesterday = date(2026, 11, 18)  # the Singapore day before MADEUP_NOW
    bundle = madeup_bundle_rows(db_session, (date(2026, 11, 17), yesterday))
    newest_bundle = max(row.observed_at for row in bundle)
    assert ground_truth.singapore_date(newest_bundle) == yesterday
    # The made-up manifest says 16 November: FEED_START is 17 November 00:00 Singapore,
    # and the earliest start is 20 October 00:00 Singapore.
    older_end = date(2026, 11, 16)
    start = wait_feed.feed_start(older_end)
    assert start == datetime(2026, 11, 16, 16, 0, tzinfo=UTC) < newest_bundle
    earliest = wait_feed.earliest_start(older_end)
    assert earliest == datetime(2026, 10, 19, 16, 0, tzinfo=UTC)
    bundle_series = ("WOODLANDS", "SG_TO_MY", "car")

    # Rule (section 4.2, step 1): one read, loaded rows count too.
    assert feed_repo.newest_synthetic_observed_at(db_session) == {bundle_series: newest_bundle}
    inserted = run_feed(worker_sessions, bundle_end_date=older_end)

    feed = stored_by_series(db_session, notes=EXPECTED_MARKER)
    assert inserted == sum(len(rows) for rows in feed.values()) > 0
    last_slot = wait_feed.slot_index(LAST_FINISHED_SLOT_START)
    # Rule (BD-09): the series with bundle rows goes on after the slot of its newest row.
    resume = wait_feed.slot_index(newest_bundle) + 1
    assert all(at > newest_bundle for at, _ in feed[bundle_series])
    assert all(at >= wait_feed.slot_start(resume) for at, _ in feed[bundle_series])
    assert feed[bundle_series] == generated(series_of(bundle_series), range(resume, last_slot + 1))
    # Rule (R9): the series without a row start 28 days before FEED_START; one pass writes
    # their first 336 slots.
    first_slot = wait_feed.slot_index(earliest)
    from_earliest = range(first_slot, first_slot + 336)
    for series in wait_feed.WAIT_SERIES:
        if series.key == bundle_series:
            continue
        rows = feed[series.key]
        assert rows == generated(series, from_earliest), series.key
        assert rows[0][0] >= earliest
        # They began before the bundle series' newest row: the start is per series.
        assert rows[0][0] < newest_bundle
    for key in EXPECTED_SERIES_KEYS:
        if key[0] == "JB_CIQ":
            first_day = feed[key][0][0].astimezone(ground_truth.SINGAPORE).date()
            assert first_day == date(2026, 10, 20)

    # The bundle rows are untouched and keep their own note.
    kept = stored_by_series(db_session, notes=ground_truth.NOTE_GENERATED)
    assert kept == {bundle_series: sorted((row.observed_at, row.wait_minutes) for row in bundle)}
    # No slot of the series holds a bundle row and a feed row.
    bundle_slots = {wait_feed.slot_index(row.observed_at) for row in bundle}
    feed_slots = {wait_feed.slot_index(at) for at, _ in feed[bundle_series]}
    assert bundle_slots.isdisjoint(feed_slots)


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_bd09_with_a_matching_manifest_the_bundle_series_goes_on_after_its_newest_row(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """BD-09 with the start rule of R9, the usual case after a demo reset: bundle rows up to
    yesterday and a manifest that names yesterday. The bundle series goes on in the slot
    after its own newest bundle row (late yesterday, before FEED_START: the bundle has no
    row of the series there), and every series without a row starts 28 days before
    FEED_START. (Before R9 every series started at FEED_START, today 00:00.)"""
    yesterday = date(2026, 11, 18)
    bundle = madeup_bundle_rows(db_session, (yesterday,))
    newest_bundle = max(row.observed_at for row in bundle)
    start = wait_feed.feed_start(yesterday)
    assert newest_bundle < start == datetime(2026, 11, 18, 16, 0, tzinfo=UTC)
    earliest = wait_feed.earliest_start(yesterday)
    bundle_series = ("WOODLANDS", "SG_TO_MY", "car")

    run_feed(worker_sessions, bundle_end_date=yesterday)

    feed = stored_by_series(db_session, notes=EXPECTED_MARKER)
    assert sorted(feed) == sorted(EXPECTED_SERIES_KEYS)
    last_slot = wait_feed.slot_index(LAST_FINISHED_SLOT_START)
    resume = wait_feed.slot_index(newest_bundle) + 1
    # Rule (R9): a series starts at the slot after its own newest synthetic row.
    assert wait_feed.slot_start(resume) <= start
    assert feed[bundle_series] == generated(series_of(bundle_series), range(resume, last_slot + 1))
    assert all(at > newest_bundle for at, _ in feed[bundle_series])
    bundle_slots = {wait_feed.slot_index(row.observed_at) for row in bundle}
    assert bundle_slots.isdisjoint({wait_feed.slot_index(at) for at, _ in feed[bundle_series]})
    # Rule (R9): a series with no row starts 28 days before FEED_START.
    first_slot = wait_feed.slot_index(earliest)
    for series in wait_feed.WAIT_SERIES:
        if series.key == bundle_series:
            continue
        assert feed[series.key] == generated(series, range(first_slot, first_slot + 336)), (
            series.key
        )
        assert all(at >= earliest for at, _ in feed[series.key])


def madeup_reset_bundle(session: Session, days: tuple[date, ...]) -> list[SyntheticWait]:
    """What a demonstration reset loads (made-up test input): the generator's waits of the
    four Singapore-side regions for these days, cars and motorcycles, and no Malaysian row.

    Stored the loader's way (replace_synthetic_waits), which first deletes every other
    synthetic wait, so the rows carry the note "generated".
    """
    location_ids = {
        str(code): int(location_id)
        for code, location_id in session.execute(select(Location.code, Location.id))
    }
    rows = [
        SyntheticWait(
            location_id=location_ids[wait.location_code],
            direction=wait.direction,
            travel_mode=wait.travel_mode,
            observed_at=wait.observed_at,
            wait_minutes=wait.wait_minutes,
        )
        for day in days
        for region in DEMO_REGIONS
        for wait in generator.generate_waits_for_day(MADEUP_SEED, region, day)
    ]
    assert {region.location_code for region in DEMO_REGIONS} == {"WOODLANDS", "TUAS"}
    wait_repo.replace_synthetic_waits(session, rows)
    session.commit()
    return rows


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_r9_after_a_reset_the_malaysian_series_are_filled_for_the_whole_window(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """Review fix R9: the state after a demonstration reset. The bundle holds Singapore-side
    waits up to yesterday and NO Malaysian row. After the passes that bring the feed up to
    date, JB_CIQ and SECOND_LINK have rows on every date of the 28-day pattern window (so
    on all 7 daily dates), no row is in the future, no Singapore series has a feed row at
    or before its own newest bundle row, and J4 gives a combined figure for each of the 7
    days. Before the fix the Malaysian series started at FEED_START (today 00:00), so the
    six earlier days were one-sided."""
    today = ground_truth.singapore_date(MADEUP_NOW)
    yesterday = today - timedelta(days=1)
    assert (today, yesterday) == (date(2026, 11, 19), date(2026, 11, 18))
    bundle_days = tuple(yesterday - timedelta(days=offset) for offset in range(6, -1, -1))
    bundle = madeup_reset_bundle(db_session, bundle_days)
    newest_bundle = feed_repo.newest_synthetic_observed_at(db_session)
    # The bundle holds the eight Singapore-side series and nothing of the Malaysian side.
    assert sorted(newest_bundle) == sorted(
        key for key in EXPECTED_SERIES_KEYS if key[0] in ("WOODLANDS", "TUAS")
    )

    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    passes = run_feed_until_up_to_date(worker_sessions, bundle_end_date=yesterday)

    # 28 days and the 28 finished slots of today, at 336 slots a pass: five passes.
    assert len(passes) == PASSES_TO_FILL
    feed = stored_by_series(db_session, notes=EXPECTED_MARKER)
    assert sorted(feed) == sorted(EXPECTED_SERIES_KEYS)
    pattern_days = [today - timedelta(days=offset) for offset in range(27, -1, -1)]
    assert len(pattern_days) == journey_analytics_schema.PATTERN_WINDOW_DAYS
    earliest = wait_feed.earliest_start(yesterday)
    for key in EXPECTED_SERIES_KEYS:
        rows = feed[key]
        # Rule (section 4.2): never a future row; never before the earliest start.
        assert all(earliest <= at < MADEUP_NOW for at, _ in rows), key
        assert len(set(rows)) == len(rows), key
        days_with_rows = {ground_truth.singapore_date(at) for at, _ in rows}
        if key[0] in ("JB_CIQ", "SECOND_LINK"):
            # Rule (R9): a series with no row starts 28 days before FEED_START.
            assert days_with_rows == set(pattern_days) | {earliest_day(earliest)}, key
            assert rows == generated(
                series_of(key),
                range(wait_feed.slot_index(earliest), wait_feed.slot_index(MADEUP_NOW)),
            ), key
        else:
            # Rule (R9): a series starts after its own newest row; no slot holds both kinds.
            assert all(at > newest_bundle[key] for at, _ in rows), key
            resume = wait_feed.slot_index(newest_bundle[key]) + 1
            assert rows == generated(
                series_of(key), range(resume, wait_feed.slot_index(MADEUP_NOW))
            ), key
    # The bundle rows are untouched.
    kept = stored_by_series(db_session, notes=ground_truth.NOTE_GENERATED)
    assert sum(len(rows) for rows in kept.values()) == len(bundle)

    # What the analytics show from these rows in demonstration mode: both checkpoints have
    # waits on each of the 7 daily dates, so every day has a combined figure.
    answer = journey_analytics_service.journey_analytics(
        db_session,
        crossing="CAUSEWAY",
        direction="SG_TO_MY",
        travel_mode="car",
        now=MADEUP_NOW,
        data_source="synthetic",
        database_mode="demo",
    )
    assert answer.display_basis == "observed_waits"
    assert [group.combined_unavailable_reason for group in answer.daily] == [None] * 7
    assert all(leg.observation_count > 0 for group in answer.daily for leg in group.legs)
    assert all(group.combined_mean_wait_minutes is not None for group in answer.daily)


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_a_wait_feed_pass_changes_only_wait_observations_in_one_session(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """Section 4.2 step 5: one session, one transaction; only wait_observations grows (no
    traffic row, no collection log, no forecast row)."""
    opened: list[Session] = []

    def counting_factory() -> Session:
        session = worker_sessions()
        opened.append(session)
        return session

    before = table_counts(db_session)
    # Rule (contract TST6-3): synthetic rows exist only inside this rolled-back transaction.
    inserted = run_feed(counting_factory)
    after = table_counts(db_session)

    changed = {name: after[name] - before[name] for name in before if after[name] != before[name]}
    assert changed == {"wait_observations": inserted}
    assert len(opened) == 1


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_a_pass_that_fails_at_the_insert_leaves_no_row(
    db_session: Session, worker_sessions: Callable[[], Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Section 4.2 step 5 (one transaction): the insert raises after its first statement
    of rows -> the error reaches the caller (the worker pass logs it) and no feed row of
    the pass is stored."""
    real_execute = Session.execute
    inserts: list[int] = []

    def failing_execute(self: Session, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if str(statement).lstrip().upper().startswith("INSERT INTO WAIT_OBSERVATIONS"):
            inserts.append(1)
            if len(inserts) == 2:
                raise RuntimeError("made-up database failure")
        return real_execute(self, statement, *args, **kwargs)

    monkeypatch.setattr(Session, "execute", failing_execute)
    with pytest.raises(RuntimeError, match="made-up database failure"):
        run_feed(worker_sessions)
    monkeypatch.setattr(Session, "execute", real_execute)

    # The first INSERT statement ran (1000 rows) and was rolled back with the session.
    assert len(inserts) == 2
    assert synthetic_waits(db_session) == []
