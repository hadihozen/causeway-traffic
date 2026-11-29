"""Tests of app/ml/references.py (Phase 6 contract section 4.5). No database.

Every count, spacing and score array below is a MADE-UP test input (TST6-2),
built from fixed numbers or a seeded numpy generator. Provisional references
and thresholds are only shown as a level; they never enter a training set or
a reported metric (hard rule 5).

What is checked:
- T-F-40: the vectorised score equals scoring.congestion_score (REFS-7);
- T-F-41: the scoring block is accepted by scoring.parse_scoring (REFS-6);
- T-F-42: the count reference, too few rows and the floor (REFS-1, REFS-3);
- T-F-43: the spacing reference and its fallback (REFS-4);
- T-F-44: the class thresholds and their failures (REFS-5).
"""

import math
from datetime import UTC, datetime, timedelta, timezone

import numpy as np
import pytest

from app.ml import references, scoring
from app.ml.references import ReferenceDataError, RegionReferenceResult, ThresholdResult
from app.ml.scoring import RegionReference, ScoreWeights

MADEUP_REGION_KEY: str = "2701/madeup_region"  # made-up test input
MADEUP_PERIOD_START: datetime = datetime(2026, 9, 1, 16, 0, tzinfo=UTC)
MADEUP_PERIOD_END: datetime = datetime(2026, 9, 29, 16, 0, tzinfo=UTC)


def madeup_reference(key: str, n_ref: float, g_ref: float) -> RegionReferenceResult:
    """A made-up region reference result (made-up test input)."""
    return RegionReferenceResult(
        region_key=key,
        rows=3000,
        spacing_rows=900,
        count_p95=n_ref,
        spacing_p95=g_ref,
        n_ref=n_ref,
        g_ref=g_ref,
        n_ref_floored=False,
        g_ref_fallback=False,
    )


# ---------------------------------------------------------------------
# T-F-40: scores_for_rows
# ---------------------------------------------------------------------
def test_scores_for_rows_equals_the_single_row_score_on_200_made_up_rows() -> None:
    """T-F-40 (REFS-7): element-wise equal to scoring.congestion_score within 1e-9."""
    generator = np.random.default_rng(20261119)
    madeup_total = generator.integers(0, 40, size=200).astype(np.float64)
    madeup_density = generator.uniform(0.0, 1.0, size=200)
    madeup_spacing = generator.uniform(0.0, 0.4, size=200)
    madeup_spacing[::7] = np.nan  # some rows have no spacing (fewer than 3 vehicles)
    n_ref, g_ref = 17.5, 0.12

    # Rule (contract REFS-7): the vectorised scoring.congestion_score.
    vector = references.scores_for_rows(
        madeup_total, madeup_density, madeup_spacing, n_ref=n_ref, g_ref=g_ref
    )

    reference = RegionReference(n_ref=n_ref, g_ref=g_ref)
    single = [
        scoring.congestion_score(
            total_vehicle_count=int(total),
            vehicle_density=float(density),
            median_spacing=None if math.isnan(spacing) else float(spacing),
            reference=reference,
            weights=references.EQUAL_WEIGHTS,
        )
        for total, density, spacing in zip(
            madeup_total, madeup_density, madeup_spacing, strict=True
        )
    ]
    assert vector.shape == (200,)
    assert np.isnan(madeup_spacing).sum() == 29
    assert np.max(np.abs(vector - np.array(single))) <= 1e-9


def test_scores_for_rows_with_other_weights() -> None:
    """T-F-40 (REFS-7): the weights argument is used (density only -> 100 * density)."""
    madeup_density = np.array([0.0, 0.25, 1.0])

    # Rule (contract REFS-7): the same formula with the given weights.
    vector = references.scores_for_rows(
        np.array([5.0, 50.0, 0.0]),
        madeup_density,
        np.array([0.1, np.nan, 0.0]),
        n_ref=10.0,
        g_ref=0.2,
        weights=ScoreWeights(density=1.0, count=0.0, spacing=0.0),
    )

    assert vector.tolist() == pytest.approx([0.0, 25.0, 100.0])


def test_the_equal_weights_are_one_third_each() -> None:
    """T-F-41 (REFS-6, ml_plan 3): EQUAL_WEIGHTS and EQUAL_WEIGHTS_JSON are 1/3 each."""
    # Rule (contract REFS-6): the weights are equal.
    assert references.EQUAL_WEIGHTS == ScoreWeights(density=1 / 3, count=1 / 3, spacing=1 / 3)
    assert dict(references.EQUAL_WEIGHTS_JSON) == {
        "density": 1 / 3,
        "count": 1 / 3,
        "spacing": 1 / 3,
    }


# ---------------------------------------------------------------------
# T-F-41: scoring_block
# ---------------------------------------------------------------------
def test_the_scoring_block_is_accepted_by_parse_scoring() -> None:
    """T-F-41 (REFS-6): four keys; ok thresholds only; parse_scoring accepts it."""
    madeup_refs = [
        madeup_reference("2701/madeup_b", 20.0, 0.15),
        madeup_reference("2701/madeup_a", 10.0, 0.1),
    ]
    madeup_thresholds = [
        ThresholdResult(
            "WOODLANDS", "MY_TO_SG", 3000, (20.0, 35.0, 50.0), (20.0, 35.0, 50.0), "ok"
        ),
        ThresholdResult("TUAS", "SG_TO_MY", 3000, None, (0.0, 0.0, 12.0), "duplicate_thresholds"),
        ThresholdResult("TUAS", "MY_TO_SG", 10, None, None, "too_few_buckets"),
    ]

    # Rule (contract REFS-6): the exact block.
    block = references.scoring_block(
        madeup_refs,
        madeup_thresholds,
        period_start=MADEUP_PERIOD_START,
        period_end=MADEUP_PERIOD_END,
    )

    assert set(block) == {"weights", "references", "provisional_thresholds", "reference_period"}
    assert len(block) == 4
    assert block["weights"] == {"density": 1 / 3, "count": 1 / 3, "spacing": 1 / 3}
    assert block["references"] == {
        "2701/madeup_a": {"n_ref": 10.0, "g_ref": 0.1},
        "2701/madeup_b": {"n_ref": 20.0, "g_ref": 0.15},
    }
    assert block["provisional_thresholds"] == {"WOODLANDS": {"MY_TO_SG": [20.0, 35.0, 50.0]}}
    assert block["reference_period"] == {
        "start": "2026-09-01T16:00:00+00:00",
        "end": "2026-09-29T16:00:00+00:00",
    }
    config = scoring.parse_scoring({"scoring": block})
    assert config is not None
    assert config.references["2701/madeup_a"] == RegionReference(n_ref=10.0, g_ref=0.1)
    assert config.provisional_thresholds["WOODLANDS"]["MY_TO_SG"] == (20.0, 35.0, 50.0)


def test_an_empty_threshold_object_is_accepted() -> None:
    """T-F-41 (REFS-6): no ok threshold -> provisional_thresholds {} and still parsed."""
    # Rule (contract REFS-6): an empty object is allowed.
    block = references.scoring_block(
        [madeup_reference(MADEUP_REGION_KEY, 5.0, 0.2)],
        [ThresholdResult("TUAS", "MY_TO_SG", 10, None, None, "too_few_buckets")],
        period_start=MADEUP_PERIOD_START,
        period_end=MADEUP_PERIOD_END,
    )

    assert block["provisional_thresholds"] == {}
    config = scoring.parse_scoring({"scoring": block})
    assert config is not None
    assert dict(config.provisional_thresholds) == {}


def test_the_period_times_are_written_in_utc() -> None:
    """T-F-41 (REFS-6): a +08:00 time is written as the UTC time ending in +00:00."""
    singapore = timezone(timedelta(hours=8))

    # Rule (contract REFS-6): datetime.isoformat() of UTC-aware values.
    block = references.scoring_block(
        [madeup_reference(MADEUP_REGION_KEY, 5.0, 0.2)],
        [],
        period_start=datetime(2026, 9, 2, 0, 0, tzinfo=singapore),
        period_end=datetime(2026, 9, 30, 0, 0, tzinfo=singapore),
    )

    assert block["reference_period"]["start"] == "2026-09-01T16:00:00+00:00"
    assert block["reference_period"]["end"] == "2026-09-29T16:00:00+00:00"


def test_the_block_values_are_plain_python_numbers() -> None:
    """T-F-41 (CV6-4): references and thresholds hold plain floats, never numpy numbers."""
    madeup_counts = np.arange(100)
    result = references.region_reference(
        MADEUP_REGION_KEY, madeup_counts, [None] * 100, min_rows=100
    )

    # Rule (contract CV6-4): every value that reaches JSON is a plain Python value.
    block = references.scoring_block(
        [result], [], period_start=MADEUP_PERIOD_START, period_end=MADEUP_PERIOD_END
    )

    assert type(block["references"][MADEUP_REGION_KEY]["n_ref"]) is float
    assert type(result.count_p95) is float


# ---------------------------------------------------------------------
# T-F-42: the count reference
# ---------------------------------------------------------------------
def test_the_count_reference_is_the_linear_95th_percentile() -> None:
    """T-F-42 (REFS-1, REFS-3): count_p95 == np.percentile(counts, 95, method="linear")."""
    generator = np.random.default_rng(7)
    madeup_counts = generator.integers(0, 60, size=2016)

    # Rule (contract REFS-1): numpy.percentile with the linear method.
    result = references.region_reference(MADEUP_REGION_KEY, madeup_counts, [None] * 2016)

    expected = float(np.percentile(madeup_counts, 95, method="linear"))
    assert result.rows == 2016
    assert result.count_p95 == expected
    assert result.n_ref == expected
    assert result.n_ref_floored is False
    assert result.region_key == MADEUP_REGION_KEY


def test_the_count_reference_on_known_numbers() -> None:
    """T-F-42 (REFS-1): 0 to 100 -> p95 95.0; 1, 2, 3, 4 -> p95 3.85 (linear)."""
    # Rule (contract REFS-1): linear interpolation between the order statistics.
    hundred = references.region_reference(
        MADEUP_REGION_KEY, list(range(101)), [None] * 101, min_rows=101
    )
    four = references.region_reference(MADEUP_REGION_KEY, [1, 2, 3, 4], [None] * 4, min_rows=4)

    assert hundred.count_p95 == pytest.approx(95.0)
    assert four.count_p95 == pytest.approx(3.85)


def test_fewer_rows_than_the_minimum_is_a_reference_data_error_naming_the_key() -> None:
    """T-F-42 (REFS-1): rows < min_rows -> ReferenceDataError whose message names the key."""
    # Rule (contract REFS-1): ReferenceDataError when rows < min_rows.
    with pytest.raises(ReferenceDataError) as caught:
        references.region_reference(MADEUP_REGION_KEY, [3] * 2015, [None] * 2015)

    assert MADEUP_REGION_KEY in str(caught.value)
    assert "2015" not in str(caught.value)
    assert isinstance(caught.value, ValueError)
    assert references.MIN_REGION_ROWS == 2016


def test_exactly_the_minimum_number_of_rows_is_enough() -> None:
    """T-F-42 (REFS-1): rows == min_rows is accepted."""
    # Rule (contract REFS-1): only rows < min_rows is refused.
    result = references.region_reference(MADEUP_REGION_KEY, [3] * 50, [None] * 50, min_rows=50)

    assert result.rows == 50


def test_all_zero_counts_are_floored_to_one_vehicle() -> None:
    """T-F-42 (REFS-3): count_p95 0 -> n_ref 1.0 and n_ref_floored True."""
    # Rule (contract REFS-3): n_ref = max(count_p95, N_REF_FLOOR).
    result = references.region_reference(MADEUP_REGION_KEY, [0] * 100, [None] * 100, min_rows=100)

    assert result.count_p95 == 0.0
    assert result.n_ref == 1.0
    assert result.n_ref_floored is True
    assert references.N_REF_FLOOR == 1.0


# ---------------------------------------------------------------------
# T-F-43: the spacing reference
# ---------------------------------------------------------------------
def madeup_spacings(values: int, rows: int) -> list[float | None]:
    """Made-up spacings: `values` numbers 0.01 .. and None for the other rows."""
    return [0.01 * (index + 1) for index in range(values)] + [None] * (rows - values)


def test_49_spacing_values_use_the_fallback() -> None:
    """T-F-43 (REFS-4): 49 values (< MIN_SPACING_ROWS 50) -> g_ref 1.0 with g_ref_fallback."""
    madeup = madeup_spacings(49, 100)

    # Rule (contract REFS-4): fewer spacing values -> G_REF_FALLBACK.
    result = references.region_reference(MADEUP_REGION_KEY, [5] * 100, madeup, min_rows=100)

    assert references.MIN_SPACING_ROWS == 50
    assert result.spacing_rows == 49
    assert result.g_ref == 1.0
    assert result.g_ref_fallback is True
    # spacing_p95 is still reported when at least one value exists.
    expected = float(np.percentile([value for value in madeup if value is not None], 95))
    assert result.spacing_p95 == pytest.approx(expected)


def test_50_spacing_values_use_the_95th_percentile() -> None:
    """T-F-43 (REFS-4): 50 values -> g_ref = spacing_p95, no fallback."""
    madeup = madeup_spacings(50, 100)

    # Rule (contract REFS-4): spacing_rows >= min_spacing_rows -> g_ref = spacing_p95.
    result = references.region_reference(MADEUP_REGION_KEY, [5] * 100, madeup, min_rows=100)

    expected = float(
        np.percentile([value for value in madeup if value is not None], 95, method="linear")
    )
    assert result.spacing_rows == 50
    assert result.spacing_p95 == expected
    assert result.g_ref == expected
    assert result.g_ref_fallback is False


def test_nan_spacings_are_not_values() -> None:
    """T-F-43 (REFS-1): NaN and None are both left out of the spacing values."""
    madeup = np.array([0.1] * 50 + [np.nan] * 50)

    # Rule (contract REFS-1): the non-None, non-NaN values.
    result = references.region_reference(MADEUP_REGION_KEY, [5] * 100, madeup, min_rows=100)

    assert result.spacing_rows == 50
    assert result.g_ref == pytest.approx(0.1)


def test_a_spacing_percentile_of_zero_uses_the_fallback() -> None:
    """T-F-43 (REFS-4): spacing_p95 0 -> g_ref 1.0 and g_ref_fallback True."""
    # Rule (contract REFS-4): if spacing_p95 <= 0, g_ref = G_REF_FALLBACK.
    result = references.region_reference(MADEUP_REGION_KEY, [5] * 60, [0.0] * 60, min_rows=60)

    assert result.spacing_p95 == 0.0
    assert result.g_ref == 1.0
    assert result.g_ref_fallback is True


def test_no_spacing_value_at_all_gives_no_spacing_percentile() -> None:
    """T-F-43 (REFS-4): without any value spacing_p95 is None and the fallback is used."""
    # Rule (contract REFS-4): spacing_p95 None without any spacing value.
    result = references.region_reference(MADEUP_REGION_KEY, [5] * 60, [None] * 60, min_rows=60)

    assert result.spacing_rows == 0
    assert result.spacing_p95 is None
    assert result.g_ref == 1.0
    assert result.g_ref_fallback is True


# ---------------------------------------------------------------------
# T-F-44: class thresholds
# ---------------------------------------------------------------------
def test_increasing_percentiles_are_ok() -> None:
    """T-F-44 (REFS-5): scores 0 to 100 -> (50, 80, 95), status ok, not rounded."""
    madeup_scores = np.linspace(0.0, 100.0, 2017)

    # Rule (contract REFS-5): percentiles [50, 80, 95], linear; strictly increasing -> ok.
    result = references.class_thresholds("WOODLANDS", "SG_TO_MY", madeup_scores)

    assert result.status == "ok"
    assert result.buckets == 2017
    assert result.thresholds == pytest.approx((50.0, 80.0, 95.0))
    assert result.percentiles == result.thresholds
    assert (result.location_code, result.direction) == ("WOODLANDS", "SG_TO_MY")


def test_the_thresholds_equal_numpy_linear_percentiles() -> None:
    """T-F-44 (REFS-5): the three values equal np.percentile(..., method="linear")."""
    generator = np.random.default_rng(11)
    madeup_scores = generator.uniform(0.0, 70.0, size=300)

    # Rule (contract REFS-5): no value is rounded.
    result = references.class_thresholds("TUAS", "MY_TO_SG", madeup_scores, min_buckets=300)

    expected = np.percentile(madeup_scores, [50, 80, 95], method="linear")
    assert result.thresholds == (float(expected[0]), float(expected[1]), float(expected[2]))
    assert all(type(value) is float for value in result.thresholds or ())


def test_85_percent_zeros_are_reported_as_duplicate_thresholds() -> None:
    """T-F-44 (REFS-5, ml_plan 7): p50 == p80 == 0 -> duplicate_thresholds, thresholds None."""
    madeup_scores = [0.0] * 85 + [float(value) for value in range(10, 25)]

    # Rule (contract REFS-5): any tie gives duplicate_thresholds (the method fails, reported).
    result = references.class_thresholds("JB_CIQ", "MY_TO_SG", madeup_scores, min_buckets=100)

    assert result.status == "duplicate_thresholds"
    assert result.thresholds is None
    assert result.percentiles is not None
    assert result.percentiles[0] == 0.0
    assert result.percentiles[1] == 0.0
    assert result.percentiles[2] == pytest.approx(
        float(np.percentile(madeup_scores, 95, method="linear"))
    )


def test_too_few_buckets() -> None:
    """T-F-44 (REFS-5): buckets < min_buckets -> too_few_buckets with both tuples None."""
    # Rule (contract REFS-5): too_few_buckets.
    result = references.class_thresholds("TUAS", "SG_TO_MY", list(range(2015)))

    assert references.MIN_THRESHOLD_BUCKETS == 2016
    assert result.status == "too_few_buckets"
    assert result.buckets == 2015
    assert result.thresholds is None
    assert result.percentiles is None


def test_nan_scores_are_dropped_before_counting() -> None:
    """T-F-44 (REFS-5): 100 values and 5 NaN -> 100 buckets (too few for 101, ok for 100)."""
    madeup_scores = [float(value) for value in range(100)] + [math.nan] * 5

    # Rule (contract REFS-5): NaN values are dropped first.
    too_few = references.class_thresholds("TUAS", "SG_TO_MY", madeup_scores, min_buckets=101)
    enough = references.class_thresholds("TUAS", "SG_TO_MY", madeup_scores, min_buckets=100)

    assert too_few.status == "too_few_buckets"
    assert too_few.buckets == 100
    assert enough.status == "ok"
    assert enough.buckets == 100
    assert enough.thresholds == pytest.approx(
        tuple(np.percentile(np.arange(100.0), [50, 80, 95], method="linear"))
    )


def test_the_percentile_constants() -> None:
    """Section 4.5: the method, the percentiles and the minimums."""
    # Rule (contract section 4.5): constants.
    assert references.PERCENTILE_METHOD == "linear"
    assert references.REFERENCE_PERCENTILE == 95.0
    assert references.THRESHOLD_PERCENTILES == (50.0, 80.0, 95.0)
    assert references.MIN_PERIOD_COVERAGE == 0.8
    assert references.G_REF_FALLBACK == 1.0
