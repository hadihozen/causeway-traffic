"""Tests of app/ml/dataset_rules.py (Phase 6 contract section 4.3). No database.

What is checked:
- T-F-20: bucket_start floors to 300 s and refuses a naive time; the bucket
  width equals the one of the traffic history endpoint;
- T-F-21: split_blocks on 2016 buckets (one week) and below (DR-1);
- T-F-22: usable_sequence_end at the edges of its rule (DR-2);
- T-F-23: area_for_country.

The missing-bucket masks below are MADE-UP test inputs.
"""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.ml import dataset_rules
from app.ml.dataset_rules import Block
from app.schemas.traffic import HISTORY_BUCKET_SECONDS

# A made-up block of the timeline: buckets 100 to 299 (made-up test input).
MADEUP_BLOCK: Block = Block(name="train", start_index=100, stop_index=300)
MADEUP_TIMELINE_LENGTH: int = 400


def madeup_mask(*missing: int) -> list[bool]:
    """A made-up missing-bucket mask of the timeline with these indexes missing."""
    mask = [False] * MADEUP_TIMELINE_LENGTH
    for index in missing:
        mask[index] = True
    return mask


# ---------------------------------------------------------------------
# T-F-20: bucket_start
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("at", "expected"),
    [
        (datetime(2026, 11, 19, 6, 0, tzinfo=UTC), datetime(2026, 11, 19, 6, 0, tzinfo=UTC)),
        (
            datetime(2026, 11, 19, 6, 4, 59, 999_999, tzinfo=UTC),
            datetime(2026, 11, 19, 6, 0, tzinfo=UTC),
        ),
        (datetime(2026, 11, 19, 6, 5, tzinfo=UTC), datetime(2026, 11, 19, 6, 5, tzinfo=UTC)),
        (datetime(2026, 11, 19, 6, 7, 30, tzinfo=UTC), datetime(2026, 11, 19, 6, 5, tzinfo=UTC)),
        (
            datetime(2026, 11, 19, 14, 3, tzinfo=timezone(timedelta(hours=8))),
            datetime(2026, 11, 19, 6, 0, tzinfo=UTC),
        ),
    ],
)
def test_bucket_start_floors_to_five_minutes(at: datetime, expected: datetime) -> None:
    """T-F-20 (section 4.3): floor(epoch seconds / 300) * 300, as an aware UTC datetime."""
    # Rule (contract section 4.3): bucket_start.
    result = dataset_rules.bucket_start(at)

    assert result == expected
    assert result.utcoffset() == timedelta(0)


def test_bucket_start_refuses_a_naive_time() -> None:
    """T-F-20 (section 4.3): a naive datetime is a ValueError."""
    # Rule (contract section 4.3): ValueError if naive.
    with pytest.raises(ValueError):
        dataset_rules.bucket_start(datetime(2026, 11, 19, 6, 0))


def test_the_bucket_width_is_the_history_bucket_width() -> None:
    """T-F-20 (section 4.3): BUCKET_SECONDS == app.schemas.traffic.HISTORY_BUCKET_SECONDS."""
    # Rule (contract section 4.3): one bucket width for every part of the project.
    assert dataset_rules.BUCKET_SECONDS == HISTORY_BUCKET_SECONDS == 300


def test_the_timeline_constants_of_section_4_3() -> None:
    """T-F-20 (section 4.3): the fixed constants of the module."""
    # Rule (contract section 4.3): constants.
    assert dataset_rules.BUCKETS_PER_DAY == 288
    assert dataset_rules.LOOKBACK_STEPS == 24
    assert dataset_rules.HORIZON_STEPS == (0, 6, 12, 24)
    assert dataset_rules.LONGEST_HORIZON_STEPS == 24
    assert dataset_rules.GAP_BUCKETS == 48
    assert dataset_rules.SPLIT_NAMES == ("train", "validation", "calibration", "test")
    assert dataset_rules.SPLIT_PERCENTS == (60, 15, 10, 15)
    assert dataset_rules.GAP_SPLIT_NAME == "gap"
    assert dataset_rules.MAX_MISSING_IN_LOOKBACK == 4
    assert dataset_rules.MIN_TIMELINE_DAYS == 7
    assert dataset_rules.WEATHER_MAX_AGE_SECONDS == 3600
    assert dataset_rules.REFERENCE_WINDOW_DAYS == 28
    assert dataset_rules.LOCATION_CODES == ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
    assert dataset_rules.DIRECTIONS == ("SG_TO_MY", "MY_TO_SG")
    assert dataset_rules.EXPECTED_FRAME_SIZE == (1920, 1080)
    assert dataset_rules.WAIT_MODES == ("car", "motorcycle", "bus", "other")


# ---------------------------------------------------------------------
# T-F-21: split_blocks
# ---------------------------------------------------------------------
def test_split_blocks_of_one_week() -> None:
    """T-F-21 (DR-1): 2016 buckets -> 1123, 48, 280, 48, 187, 48, 282, contiguous."""
    # Rule (contract DR-1): integer arithmetic, the test block takes the rest.
    blocks = dataset_rules.split_blocks(2016)

    assert [(block.name, block.stop_index - block.start_index) for block in blocks] == [
        ("train", 1123),
        ("gap", 48),
        ("validation", 280),
        ("gap", 48),
        ("calibration", 187),
        ("gap", 48),
        ("test", 282),
    ]
    assert blocks[0].start_index == 0
    assert blocks[-1].stop_index == 2016
    for earlier, later in zip(blocks, blocks[1:], strict=False):
        assert earlier.stop_index == later.start_index


def test_split_blocks_of_a_longer_timeline_covers_it_without_overlap() -> None:
    """T-F-21 (DR-1): 28 days (8064 buckets) -> each gap 48, the shares by integer division."""
    n_buckets = 28 * 288
    usable = n_buckets - 3 * 48

    # Rule (contract DR-1): n_train = usable * 60 // 100 and so on.
    blocks = dataset_rules.split_blocks(n_buckets)

    sizes = {block.name: block.stop_index - block.start_index for block in blocks}
    assert sizes["train"] == usable * 60 // 100
    assert sizes["validation"] == usable * 15 // 100
    assert sizes["calibration"] == usable * 10 // 100
    assert sizes["test"] == usable - sizes["train"] - sizes["validation"] - sizes["calibration"]
    assert [block.stop_index - block.start_index for block in blocks if block.name == "gap"] == [
        48,
        48,
        48,
    ]
    assert blocks[-1].stop_index == n_buckets


def test_split_blocks_refuses_less_than_seven_days() -> None:
    """T-F-21 (DR-1): 2015 buckets -> ValueError."""
    # Rule (contract DR-1): n < MIN_TIMELINE_DAYS * BUCKETS_PER_DAY is refused.
    with pytest.raises(ValueError):
        dataset_rules.split_blocks(2015)


# ---------------------------------------------------------------------
# T-F-22: usable_sequence_end
# ---------------------------------------------------------------------
def test_the_first_possible_end_of_a_block_is_start_plus_23() -> None:
    """T-F-22 (DR-2): start + 23 is usable, start + 22 is not (lookback outside the block)."""
    mask = madeup_mask()

    # Rule (contract DR-2): t - (LOOKBACK_STEPS - 1) >= block.start_index.
    assert dataset_rules.usable_sequence_end(mask, 123, MADEUP_BLOCK) is True
    assert dataset_rules.usable_sequence_end(mask, 122, MADEUP_BLOCK) is False


def test_four_missing_buckets_in_the_lookback_are_allowed_five_are_not() -> None:
    """T-F-22 (DR-2): at most MAX_MISSING_IN_LOOKBACK (4) of is_missing[t-23 .. t]."""
    end = 200
    four = madeup_mask(end - 23, end - 20, end - 15, end - 10)
    five = madeup_mask(end - 23, end - 20, end - 15, end - 10, end - 5)

    # Rule (contract DR-2): more than 4 missing is dropped.
    assert dataset_rules.usable_sequence_end(four, end, MADEUP_BLOCK) is True
    assert dataset_rules.usable_sequence_end(five, end, MADEUP_BLOCK) is False


def test_a_missing_bucket_just_before_the_lookback_does_not_count() -> None:
    """T-F-22 (DR-2): is_missing[t-24] is outside the window of 24 buckets."""
    end = 200
    mask = madeup_mask(end - 24, end - 23, end - 20, end - 15, end - 10)

    # Rule (contract DR-2): only is_missing[t-23 .. t] is counted.
    assert dataset_rules.usable_sequence_end(mask, end, MADEUP_BLOCK) is True


def test_the_last_two_buckets_both_missing_is_not_usable() -> None:
    """T-F-22 (DR-2): not both is_missing[t-1] and is_missing[t]; one of them alone is fine."""
    end = 200

    # Rule (contract DR-2): the last two buckets may not both be missing.
    assert dataset_rules.usable_sequence_end(madeup_mask(end - 1, end), end, MADEUP_BLOCK) is False
    assert dataset_rules.usable_sequence_end(madeup_mask(end), end, MADEUP_BLOCK) is True
    assert dataset_rules.usable_sequence_end(madeup_mask(end - 1), end, MADEUP_BLOCK) is True


def test_the_longest_horizon_must_lie_inside_the_block() -> None:
    """T-F-22 (DR-2): t + 24 == stop_index is not usable; t + 24 == stop_index - 1 is."""
    mask = madeup_mask()

    # Rule (contract DR-2): t + LONGEST_HORIZON_STEPS < block.stop_index.
    assert dataset_rules.usable_sequence_end(mask, 276, MADEUP_BLOCK) is False
    assert dataset_rules.usable_sequence_end(mask, 275, MADEUP_BLOCK) is True


def test_a_gap_block_never_has_a_usable_end() -> None:
    """T-F-22 (DR-2): block.name "gap" -> False everywhere."""
    gap = Block(name="gap", start_index=100, stop_index=300)
    mask = madeup_mask()

    # Rule (contract DR-2): block.name is not "gap".
    assert not any(dataset_rules.usable_sequence_end(mask, t, gap) for t in range(123, 276))


# ---------------------------------------------------------------------
# T-F-23: area_for_country
# ---------------------------------------------------------------------
def test_area_for_country() -> None:
    """T-F-23 (section 4.3): SG -> SG, MY -> JB."""
    # Rule (contract section 4.3): AREA_FOR_COUNTRY.
    assert dataset_rules.area_for_country("SG") == "SG"
    assert dataset_rules.area_for_country("MY") == "JB"


@pytest.mark.parametrize("code", ["JB", "sg", "", "ID"])
def test_area_for_another_country_is_a_value_error(code: str) -> None:
    """T-F-23 (section 4.3): any other code is a ValueError."""
    # Rule (contract section 4.3): ValueError for an unknown code.
    with pytest.raises(ValueError):
        dataset_rules.area_for_country(code)
