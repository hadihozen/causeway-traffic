"""Fixed rules of the dataset: bucket size, chronological split, gaps, areas and code lists.

The dataset builder, the provisional references command, the demonstration
generator and (in Phase 7) the training script all cut time the same way, so
the rules live here, in one module that uses the Python standard library only.

Words used below:
- a "bucket" is one 5-minute step of time, starting at a multiple of 300
  seconds since 1970-01-01 00:00 UTC;
- the "timeline" is every bucket of the dataset's date range, numbered from 0;
- a "block" is one contiguous part of the timeline: train, validation,
  calibration, test, or a "gap" of 48 buckets between two of them. A gap
  stops a sequence of one block from looking into the next (ml_plan 10).

Every number marked (P) is a starting value chosen by the Phase 6 contract, a
convention and not a finding.

Rules: DR-1 (split_blocks) and DR-2 (usable_sequence_end).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Final

BUCKET_SECONDS: Final[int] = 300  # equals app.schemas.traffic.HISTORY_BUCKET_SECONDS
BUCKETS_PER_DAY: Final[int] = 288
LOOKBACK_STEPS: Final[int] = 24  # ml_plan 9, (P) starting value
HORIZON_STEPS: Final[tuple[int, ...]] = (0, 6, 12, 24)
LONGEST_HORIZON_STEPS: Final[int] = 24
GAP_BUCKETS: Final[int] = LOOKBACK_STEPS + LONGEST_HORIZON_STEPS  # 48 = 4 hours (ml_plan 10)
SPLIT_NAMES: Final[tuple[str, ...]] = ("train", "validation", "calibration", "test")
SPLIT_PERCENTS: Final[tuple[int, ...]] = (60, 15, 10, 15)
GAP_SPLIT_NAME: Final[str] = "gap"
MAX_MISSING_IN_LOOKBACK: Final[int] = 4  # more than 20 % of 24 (5 or more) is dropped
MIN_TIMELINE_DAYS: Final[int] = 7  # (P)
WEATHER_MAX_AGE_SECONDS: Final[int] = 3600  # (P) one archive row may be used for its hour
REFERENCE_WINDOW_DAYS: Final[int] = 28  # "the first four weeks of the training block"
LOCATION_CODES: Final[tuple[str, ...]] = ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
DIRECTIONS: Final[tuple[str, ...]] = ("SG_TO_MY", "MY_TO_SG")
# The weather area of a checkpoint's country (database_design 7 step 2).
AREA_FOR_COUNTRY: Final[Mapping[str, str]] = MappingProxyType({"SG": "SG", "MY": "JB"})
EXPECTED_FRAME_SIZE: Final[tuple[int, int]] = (1920, 1080)
WAIT_MODES: Final[tuple[str, ...]] = ("car", "motorcycle", "bus", "other")

_EPOCH: Final[datetime] = datetime(1970, 1, 1, tzinfo=UTC)


def bucket_start(at: datetime) -> datetime:
    """The start of the 5-minute bucket that contains this moment, as an aware UTC datetime.

    floor(seconds since 1970 / 300) * 300, in whole-number arithmetic.
    ValueError for a naive datetime.
    """
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("at must carry a time zone (use UTC)")
    elapsed = at - _EPOCH
    seconds = elapsed.days * 86_400 + elapsed.seconds  # microseconds are floored away
    return _EPOCH + timedelta(seconds=(seconds // BUCKET_SECONDS) * BUCKET_SECONDS)


def area_for_country(country_code: str) -> str:
    """The weather area code of a country: SG -> SG, MY -> JB; ValueError otherwise."""
    try:
        return AREA_FOR_COUNTRY[country_code]
    except KeyError:
        raise ValueError("country_code must be 'SG' or 'MY'") from None


@dataclass(frozen=True, slots=True)
class Block:
    """One contiguous part of the timeline."""

    name: str  # one of SPLIT_NAMES or GAP_SPLIT_NAME
    start_index: int  # first bucket index of the block (0-based on the timeline)
    stop_index: int  # first index AFTER the block


def split_blocks(n_buckets: int) -> tuple[Block, ...]:
    """Cut a timeline of n_buckets into the seven blocks of DR-1, in time order.

    train, gap, validation, gap, calibration, gap, test. Each gap has exactly
    GAP_BUCKETS buckets; the rest is shared 60/15/10/15 with whole-number
    arithmetic, the test block taking what is left. ValueError for fewer than
    MIN_TIMELINE_DAYS days of buckets.
    """
    if n_buckets < MIN_TIMELINE_DAYS * BUCKETS_PER_DAY:
        raise ValueError(
            f"the timeline needs at least {MIN_TIMELINE_DAYS} days "
            f"({MIN_TIMELINE_DAYS * BUCKETS_PER_DAY} buckets)"
        )
    usable = n_buckets - 3 * GAP_BUCKETS
    n_train = usable * SPLIT_PERCENTS[0] // 100
    n_val = usable * SPLIT_PERCENTS[1] // 100
    n_cal = usable * SPLIT_PERCENTS[2] // 100
    n_test = usable - n_train - n_val - n_cal
    sizes = (
        ("train", n_train),
        (GAP_SPLIT_NAME, GAP_BUCKETS),
        ("validation", n_val),
        (GAP_SPLIT_NAME, GAP_BUCKETS),
        ("calibration", n_cal),
        (GAP_SPLIT_NAME, GAP_BUCKETS),
        ("test", n_test),
    )
    blocks: list[Block] = []
    start = 0
    for name, size in sizes:
        blocks.append(Block(name=name, start_index=start, stop_index=start + size))
        start += size
    return tuple(blocks)


def usable_sequence_end(is_missing: Sequence[bool], index: int, block: Block) -> bool:
    """True when a model sequence may END at this bucket index (DR-2, ml_plan 8).

    The reference definition: the block is not a gap; the whole lookback
    (LOOKBACK_STEPS buckets ending at index) and the longest horizon lie
    inside the block; at most MAX_MISSING_IN_LOOKBACK lookback buckets are
    missing; and the last two buckets are not both missing.
    """
    if block.name == GAP_SPLIT_NAME:
        return False
    first = index - (LOOKBACK_STEPS - 1)
    if first < block.start_index or index + LONGEST_HORIZON_STEPS >= block.stop_index:
        return False
    window = [bool(is_missing[position]) for position in range(first, index + 1)]
    if sum(window) > MAX_MISSING_IN_LOOKBACK:
        return False
    return not (window[-2] and window[-1])
