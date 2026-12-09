"""The ongoing feed of invented waiting times for the demonstration database.

Design: docs/ui_simplify_proposal.md, section 4.2, with the start rule of its
section "Changes after review (9 December 2026)" (earliest_start below). This
module only makes the values (no database, no clock). The demonstration worker
(app/workers/demo_worker.py, run_wait_feed_once) decides which slots to write
and app/repositories/synthetic_wait_feed.py stores the rows.

NOTHING made here is a measurement. Every formula and every constant below is
invented for the demonstration and is not a finding. The rows are stored with
source 'synthetic' and the note 'generated:demo_feed_v1', in
causeway_traffic_demo only.

The Malaysian side. The demonstration has synthetic traffic for the two
Singapore checkpoints only (app.demo.regions). The rows of JB_CIQ and
SECOND_LINK are therefore invented from the SINGAPORE-side synthetic traffic
of the same crossing and the same direction: JB_CIQ uses the Woodlands region
and SECOND_LINK the Tuas region. They are NOT a model of the Malaysian side
and say nothing about a real Malaysian checkpoint.

How the rows are made:
- 16 series: four checkpoints, two directions, two vehicles (car and
  motorcycle; no bus). Series index = checkpoint index x 4 + direction index
  x 2 + vehicle index, in the orders of CHECKPOINTS, DIRECTIONS and VEHICLES.
- Time is cut into 30-minute slots around the clock; slot index = seconds
  since 1970 // 1800.
- One random stream per (seed, series, slot): numpy SeedSequence
  [seed, 3, series index, slot index]. Stream number 3 is this feed's own; 1
  and 2 belong to app.demo.generator. So the rows of a slot depend only on the
  seed, the series and the slot, and never on the order of the calls or on
  the clock. Making a slot twice gives the same rows.
- The number of rows of a slot is a Poisson draw (a random whole number
  around a mean). Each row gets a time inside the slot (whole seconds) and the
  minutes 5.0 + 1.5 x (generated vehicles of the 5-minute bucket that holds
  the time) + normal noise with standard deviation 4, the wait relation of
  app.demo.generator.generate_waits_for_day. A motorcycle value is multiplied
  by MOTORCYCLE_WAIT_FACTOR. The result is kept between 0 and 600 minutes and
  rounded to 2 decimals, as the generator rounds.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Final

import numpy as np

from app.demo import generator
from app.demo.generator import GeneratedWait
from app.demo.regions import DEMO_REGIONS, DemoRegion
from app.ml import dataset_rules, ground_truth

SLOT_SECONDS: Final[int] = 1800  # one slot is 30 minutes
# A series never starts earlier than this many days before FEED_START (see
# earliest_start). 28 days is the length of the pattern window of
# GET /journey/analytics, so a series the bundle does not hold (the Malaysian
# side) is filled for the whole window. (P) invented for the demonstration,
# not a finding.
FEED_BACKFILL_DAYS: Final[int] = 28
# The part number of this feed's random stream; 1 and 2 are the generator's.
WAIT_FEED_STREAM: Final[int] = 3

# The mean number of invented car waits of one series and one 30-minute slot.
# (P) invented for the demonstration, not a finding.
CAR_WAITS_PER_SLOT_MEAN: Final[float] = 2.0
# The same for motorcycles. (P) invented for the demonstration, not a finding.
MOTORCYCLE_WAITS_PER_SLOT_MEAN: Final[float] = 1.0
# A motorcycle wait is this share of the wait the formula gives.
# (P) invented for the demonstration, not a finding.
MOTORCYCLE_WAIT_FACTOR: Final[float] = 0.6

# The wait relation of app.demo.generator.generate_waits_for_day, written out
# again because it is not a named constant there. All four values are
# invented for the demonstration, not a finding.
_BASE_WAIT_MINUTES: Final[float] = 5.0
_MINUTES_PER_VEHICLE: Final[float] = 1.5
_WAIT_NOISE_SD_MINUTES: Final[float] = 4.0
_MAX_WAIT_MINUTES: Final[float] = 600.0

# The orders that make the series index. Do not change them: a new order
# gives every series another random stream.
CHECKPOINTS: Final[tuple[str, ...]] = ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
DIRECTIONS: Final[tuple[str, ...]] = ("SG_TO_MY", "MY_TO_SG")
VEHICLES: Final[tuple[str, ...]] = ("car", "motorcycle")

# The checkpoint with synthetic traffic at the same crossing (the pairs of
# database/seed.sql). For a Malaysian checkpoint this is the Singapore end:
# its waits are invented from Singapore-side synthetic traffic.
_TRAFFIC_CHECKPOINT: Final[dict[str, str]] = {
    "WOODLANDS": "WOODLANDS",
    "TUAS": "TUAS",
    "JB_CIQ": "WOODLANDS",
    "SECOND_LINK": "TUAS",
}
_EPOCH: Final[datetime] = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class WaitSeries:
    """One series of the feed: a checkpoint, a direction and a vehicle."""

    index: int  # 0 to 15; part of the random stream
    location_code: str  # locations.code
    direction: str
    travel_mode: str
    # The demonstration region whose synthetic traffic the waits are made
    # from. For JB_CIQ and SECOND_LINK it is a Singapore-side region.
    traffic_region: DemoRegion

    @property
    def key(self) -> tuple[str, str, str]:
        """(checkpoint code, direction, vehicle): how the stored rows name the series."""
        return (self.location_code, self.direction, self.travel_mode)


def _traffic_region(location_code: str, direction: str) -> DemoRegion:
    """The demonstration region of the camera checkpoint of this crossing and direction."""
    camera_checkpoint = _TRAFFIC_CHECKPOINT[location_code]
    for region in DEMO_REGIONS:
        if region.location_code == camera_checkpoint and region.direction == direction:
            return region
    raise ValueError("no demonstration region for this checkpoint and direction")


def _build_series() -> tuple[WaitSeries, ...]:
    """The 16 series in the order of their index."""
    series: list[WaitSeries] = []
    for checkpoint_index, location_code in enumerate(CHECKPOINTS):
        for direction_index, direction in enumerate(DIRECTIONS):
            for vehicle_index, travel_mode in enumerate(VEHICLES):
                series.append(
                    WaitSeries(
                        index=checkpoint_index * 4 + direction_index * 2 + vehicle_index,
                        location_code=location_code,
                        direction=direction,
                        travel_mode=travel_mode,
                        traffic_region=_traffic_region(location_code, direction),
                    )
                )
    return tuple(series)


WAIT_SERIES: Final[tuple[WaitSeries, ...]] = _build_series()


# ---------------------------------------------------------------------
# Slots
# ---------------------------------------------------------------------
def _epoch_seconds(at: datetime, name: str) -> int:
    """Whole seconds since 1970 (microseconds floored away); ValueError for a naive time."""
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")
    elapsed = at - _EPOCH
    return elapsed.days * 86_400 + elapsed.seconds


def slot_index(at: datetime) -> int:
    """The index of the 30-minute slot that contains this moment."""
    return _epoch_seconds(at, "at") // SLOT_SECONDS


def slot_start(index: int) -> datetime:
    """The start of the slot with this index, as an aware UTC datetime."""
    return _EPOCH + timedelta(seconds=index * SLOT_SECONDS)


def feed_start(bundle_end_date: date) -> datetime:
    """FEED_START: 00:00 Singapore time of the day after the bundle's last day, in UTC.

    The loaded bundle holds waits up to its last day. FEED_START is the
    point the earliest start of a series is counted back from
    (earliest_start).
    """
    first_day = bundle_end_date + timedelta(days=1)
    local = datetime(first_day.year, first_day.month, first_day.day, tzinfo=ground_truth.SINGAPORE)
    return local.astimezone(UTC)


def earliest_start(bundle_end_date: date) -> datetime:
    """The earliest moment a feed row may have: FEED_BACKFILL_DAYS days before FEED_START.

    The start rule (review fix R9). Every series starts at the slot after the
    slot of its OWN newest stored synthetic wait, but never earlier than this
    moment; a series without a stored row starts here.

    Why not FEED_START for every series, as before the review: the bundle
    holds waits of the Singapore checkpoints only, and loading it deletes
    every other synthetic wait. After a demonstration reset the Malaysian
    series then had no row before FEED_START, and the analytics showed
    one-sided days for a week. With this rule a series the bundle does not
    hold (or whose newest row is old) is filled for the 28 days before
    FEED_START, over several passes, oldest first.

    A feed row can never lie on top of a loaded row: a series never writes
    in or before the slot of its own newest row, whichever of the two wrote
    it. A series may therefore get feed rows late on the bundle's last day,
    in the slots after its own newest bundle row.
    """
    return feed_start(bundle_end_date) - timedelta(days=FEED_BACKFILL_DAYS)


def slots_to_write(
    *, newest: datetime | None, earliest: datetime, now: datetime, max_slots: int
) -> range:
    """The slot indexes one pass writes for one series, oldest first (may be empty).

    newest is the observed_at of the newest stored synthetic wait of the
    series (None when it has none); earliest is earliest_start().
    - The first slot is the one after the slot that holds newest, but never
      before the slot of earliest. Without a stored row it is the slot of
      earliest.
    - The last slot is the last one that ended at or before now, so no row is
      ever in the future.
    - At most max_slots slots, counted from the first: a long gap is filled
      over several passes. A pass whose slots give no row at all would make
      the same slots again; with max_slots = 336 and a mean of 1 or 2 rows a
      slot that does not happen in practice.
    """
    if max_slots < 1:
        raise ValueError("max_slots must be at least 1")
    first = slot_index(earliest)
    if _epoch_seconds(earliest, "earliest") % SLOT_SECONDS != 0:
        first += 1  # a start inside a slot: the first whole slot after it
    if newest is not None:
        first = max(first, slot_index(newest) + 1)
    # The slot that contains now has not ended; the one before it has.
    last = slot_index(now) - 1
    stop = min(last + 1, first + max_slots)
    return range(first, max(first, stop))


# ---------------------------------------------------------------------
# The invented rows
# ---------------------------------------------------------------------
def _rows_per_slot_mean(travel_mode: str) -> float:
    """The mean number of rows of one slot for this vehicle."""
    if travel_mode == "car":
        return CAR_WAITS_PER_SLOT_MEAN
    if travel_mode == "motorcycle":
        return MOTORCYCLE_WAITS_PER_SLOT_MEAN
    raise ValueError("the wait feed makes car and motorcycle rows only")


def generate_slot(
    seed: int,
    series: WaitSeries,
    slot: int,
    *,
    bucket_totals: dict[tuple[int, datetime], int] | None = None,
) -> list[GeneratedWait]:
    """The invented waits of one series and one slot, in time order.

    The values depend only on the seed, the series and the slot. bucket_totals
    is an optional memory of generated vehicle counts, keyed by (region index,
    bucket start), for a caller that makes many slots; it changes no value.
    """
    rng = np.random.default_rng(
        np.random.SeedSequence([seed, WAIT_FEED_STREAM, series.index, slot])
    )
    start = slot_start(slot)
    region = series.traffic_region
    factor = MOTORCYCLE_WAIT_FACTOR if series.travel_mode == "motorcycle" else 1.0

    # The draws, always in this order: the count; then per row the offset and
    # the noise.
    count = int(rng.poisson(_rows_per_slot_mean(series.travel_mode)))
    waits: list[GeneratedWait] = []
    for _ in range(count):
        offset_seconds = int(rng.integers(0, SLOT_SECONDS))
        noise = float(rng.normal(0.0, _WAIT_NOISE_SD_MINUTES))
        joined = start + timedelta(seconds=offset_seconds)
        bucket = dataset_rules.bucket_start(joined)
        total = None if bucket_totals is None else bucket_totals.get((region.index, bucket))
        if total is None:
            total = generator.generate_bucket(seed, region, bucket).total_vehicle_count
            if bucket_totals is not None:
                bucket_totals[(region.index, bucket)] = total
        raw = (_BASE_WAIT_MINUTES + _MINUTES_PER_VEHICLE * total + noise) * factor
        # "+ 0.0" turns a negative zero into 0.0, so the text is never "-0.00".
        wait = min(max(raw, 0.0), _MAX_WAIT_MINUTES) + 0.0
        waits.append(
            GeneratedWait(
                location_code=series.location_code,
                direction=series.direction,
                travel_mode=series.travel_mode,
                observed_at=joined,
                wait_minutes=Decimal(f"{wait:.2f}"),
            )
        )
    waits.sort(key=lambda item: item.observed_at)
    return waits
