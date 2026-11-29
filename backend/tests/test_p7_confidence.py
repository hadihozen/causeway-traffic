"""Tests of app.ml.confidence (Phase 7 contract 4.4, CONF-1 to CONF-13). No database.

What is checked:
- P7F-25: the conformal rank with exact integers (CONF-2);
- P7F-26: the conformal quantile (CONF-3);
- P7F-27: class sets from probabilities and qhat (CONF-4);
- P7F-28: span and levels (CONF-5);
- P7F-29: the order of lowest() (CONF-6);
- P7F-30: the coverage cap (CONF-7);
- P7F-31: wait intervals in both forms (CONF-8);
- P7F-32: wait span (CONF-10);
- P7F-33: class and wait trends (CONF-11);
- P7F-34: the confidence basis text (CONF-12);
- P7F-35: wait_decimal (CONF-13).

Every probability, score and wait below is a MADE-UP number of the test.
"""

import math
from decimal import Decimal

import pytest

from app.ml import confidence


def test_the_constants_of_section_4_4() -> None:
    """P7F-25 (CONF-1, 4.4): coverage 4/5, two standard errors, 900 s, half a class."""
    # Rule (contract CONF-1): the target coverage is 4/5 (80 %).
    values = (
        confidence.COVERAGE_NUMERATOR,
        confidence.COVERAGE_DENOMINATOR,
        confidence.COVERAGE_TARGET,
        confidence.MAX_COVERAGE_SE,
        confidence.STALE_FRAME_SECONDS,
        confidence.CLASS_TREND_DEAD_BAND,
        confidence.LEVELS,
        confidence.BASIS_MAX_LENGTH,
    )

    assert values == (4, 5, 0.8, 2.0, 900, 0.5, ("HIGH", "MEDIUM", "LOW", "UNAVAILABLE"), 300)


# ---------------------------------------------------------------------
# P7F-25: conformal_rank
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("n", "rank"), [(30, 25), (4, 4), (5, 5), (9, 8), (3, None), (1, None), (0, None), (-2, None)]
)
def test_conformal_rank_hand_values(n: int, rank: int | None) -> None:
    """P7F-25 (CONF-2): ceil((n + 1) x 0.8); None when n < 1 or the rank is above n."""
    # Rule (contract CONF-2): n = 30 gives 25 (ml_plan 11 example).
    result = confidence.conformal_rank(n)

    assert result == rank


def test_conformal_rank_equals_the_ceiling_for_every_n_up_to_5000() -> None:
    """P7F-25 (CONF-2): the integer form equals math.ceil((n + 1) * 0.8) for n 1..5000."""
    # Rule (contract CONF-2): the exact integer ceil of (n + 1) * 0.8.
    mismatches = []
    for n in range(1, 5001):
        expected = math.ceil((n + 1) * 4 / 5)
        expected_or_none = expected if expected <= n else None
        if confidence.conformal_rank(n) != expected_or_none:
            mismatches.append(n)

    assert mismatches == []
    assert confidence.conformal_rank(5000) == math.ceil(5001 * 0.8)


def test_conformal_rank_refuses_a_bool_or_a_float() -> None:
    """P7F-25 (CONF-2): n is a whole number."""
    # Rule (contract CONF-2): exact whole-number arithmetic.
    for bad in (True, 30.0):
        with pytest.raises(ValueError):
            confidence.conformal_rank(bad)  # type: ignore[arg-type]


# ---------------------------------------------------------------------
# P7F-26: conformal_quantile
# ---------------------------------------------------------------------
def test_conformal_quantile_is_the_rank_th_smallest_score() -> None:
    """P7F-26 (CONF-3): [5, 1, 4, 2, 3] -> 5 (rank 5 of 5)."""
    # Rule (contract CONF-3): the rank-th smallest value of the sorted list (1-based).
    result = confidence.conformal_quantile([5, 1, 4, 2, 3])

    assert result == 5


def test_conformal_quantile_of_thirty_scores_is_the_25th_smallest() -> None:
    """P7F-26 (CONF-3): n 30 -> rank 25 -> the 25th of 0.01 .. 0.30 is 0.25."""
    scores = [round(0.01 * k, 2) for k in range(30, 0, -1)]

    # Rule (contract CONF-3): rank-th smallest of the sorted scores.
    result = confidence.conformal_quantile(scores)

    assert result == 0.25


def test_conformal_quantile_keeps_negative_scores() -> None:
    """P7F-26 (CONF-3): negative values are allowed (CQR can narrow)."""
    # Rule (contract CONF-3): negative values are allowed.
    result = confidence.conformal_quantile([-3.0, -1.5, -2.0, -0.5, -4.0])

    assert result == -0.5


def test_conformal_quantile_is_none_for_too_few_scores() -> None:
    """P7F-26 (CONF-3): None when the rank is None (fewer than 4 scores)."""
    # Rule (contract CONF-3): None when conformal_rank(len) is None.
    results = [confidence.conformal_quantile(scores) for scores in ([], [0.1], [0.1, 0.2, 0.3])]

    assert results == [None, None, None]


def test_conformal_quantile_refuses_nan() -> None:
    """P7F-26 (CONF-3): a NaN in the input is a ValueError."""
    # Rule (contract CONF-3): a NaN in the input is a ValueError.
    with pytest.raises(ValueError):
        confidence.conformal_quantile([0.1, 0.2, float("nan"), 0.4, 0.5])


# ---------------------------------------------------------------------
# P7F-27: class_set
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("qhat", "expected"),
    [
        (0.5, (0,)),
        (0.85, (0, 1)),
        (0.31, (0,)),
        (0.29, ()),
        (0.95, (0, 1, 2)),
        (0.97, (0, 1, 2, 3)),
    ],
)
def test_class_set_holds_every_class_with_one_minus_p_at_most_qhat(
    qhat: float, expected: tuple[int, ...]
) -> None:
    """P7F-27 (CONF-4): p (0.7, 0.2, 0.06, 0.04); qhat 0.5 -> (0,), 0.85 -> (0, 1)."""
    # Rule (contract CONF-4): every index i (ascending) with (1 - p[i]) <= qhat.
    result = confidence.class_set((0.7, 0.2, 0.06, 0.04), qhat)

    assert result == expected


def test_class_set_without_qhat_is_all_four_classes() -> None:
    """P7F-27 (CONF-4): qhat None -> (0, 1, 2, 3)."""
    # Rule (contract CONF-4): qhat None -> (0, 1, 2, 3).
    result = confidence.class_set((0.7, 0.2, 0.06, 0.04), None)

    assert result == (0, 1, 2, 3)


def test_class_set_does_not_need_probabilities_that_sum_to_one() -> None:
    """P7F-27 (CONF-4): four finite values in 0..1 need not sum to exactly 1."""
    # Rule (contract CONF-4): they need not sum to exactly 1.
    result = confidence.class_set((0.5, 0.5, 0.5, 0.5), 0.5)

    assert result == (0, 1, 2, 3)


@pytest.mark.parametrize(
    "probabilities",
    [
        (0.7, 0.2, 0.1),
        (0.5, 0.2, 0.1, 0.1, 0.1),
        (1.2, 0.0, 0.0, 0.0),
        (-0.1, 0.6, 0.3, 0.2),
        (float("nan"), 0.2, 0.2, 0.2),
        (float("inf"), 0.0, 0.0, 0.0),
    ],
)
def test_class_set_refuses_bad_probabilities(probabilities: tuple[float, ...]) -> None:
    """P7F-27 (CONF-4): p must have four finite values in 0..1."""
    # Rule (contract CONF-4): ValueError otherwise.
    with pytest.raises(ValueError):
        confidence.class_set(probabilities, 0.5)


# ---------------------------------------------------------------------
# P7F-28: class_span and level_from_span
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("indexes", "span", "level"),
    [
        ((), 0, "LOW"),
        ((1,), 1, "HIGH"),
        ((1, 2), 2, "MEDIUM"),
        ((0, 2), 3, "LOW"),
        ((0, 1, 2, 3), 4, "LOW"),
        ((3,), 1, "HIGH"),
    ],
)
def test_span_and_level(indexes: tuple[int, ...], span: int, level: str) -> None:
    """P7F-28 (CONF-5): {LOW, HIGH} spans 3; 1 HIGH, 2 MEDIUM, 0, 3 or 4 LOW."""
    # Rule (contract CONF-5): span = max - min + 1; empty is 0.
    result = confidence.class_span(indexes)

    assert result == span
    assert confidence.level_from_span(result) == level


@pytest.mark.parametrize("span", [5, -1, 10])
def test_level_from_span_refuses_another_number(span: int) -> None:
    """P7F-28 (CONF-5): another number is a ValueError."""
    # Rule (contract CONF-5): another number ValueError.
    with pytest.raises(ValueError):
        confidence.level_from_span(span)


def test_class_span_refuses_an_index_outside_zero_to_three() -> None:
    """P7F-28 (CONF-5): a class index is 0 to 3."""
    # Rule (contract CV7-4): classes are indexes 0 to 3.
    with pytest.raises(ValueError):
        confidence.class_span((0, 4))


# ---------------------------------------------------------------------
# P7F-29: lowest
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("levels", "expected"),
    [
        (("HIGH",), "HIGH"),
        (("HIGH", "MEDIUM"), "MEDIUM"),
        (("MEDIUM", "HIGH"), "MEDIUM"),
        (("HIGH", "LOW"), "LOW"),
        (("LOW", "MEDIUM", "HIGH"), "LOW"),
        (("HIGH", "UNAVAILABLE"), "UNAVAILABLE"),
        (("UNAVAILABLE", "LOW"), "UNAVAILABLE"),
    ],
)
def test_lowest_follows_high_medium_low_unavailable(levels: tuple[str, ...], expected: str) -> None:
    """P7F-29 (CONF-6): the order HIGH > MEDIUM > LOW > UNAVAILABLE; a cap is lowest(level, cap)."""
    # Rule (contract CONF-6): lowest(*levels) returns the lowest.
    result = confidence.lowest(*levels)

    assert result == expected


@pytest.mark.parametrize("word", ["MODERATE", "high", ""])
def test_lowest_refuses_an_unknown_word(word: str) -> None:
    """P7F-29 (CONF-6): an unknown word is a ValueError."""
    # Rule (contract CONF-6): an unknown word is a ValueError.
    with pytest.raises(ValueError):
        confidence.lowest("HIGH", word)


# ---------------------------------------------------------------------
# P7F-30: coverage cap
# ---------------------------------------------------------------------
def test_the_coverage_standard_error_of_30_is_sqrt_of_0_16_over_30() -> None:
    """P7F-30 (CONF-7): SE(30) = sqrt(0.8 x 0.2 / 30) = 0.0730..."""
    # Rule (contract CONF-7): coverage_standard_error(n) = sqrt(0.8 * 0.2 / n).
    value = confidence.coverage_standard_error(30)

    assert value == pytest.approx(math.sqrt(0.16 / 30), rel=1e-12)
    assert value == pytest.approx(0.0730, abs=5e-5)
    assert confidence.coverage_standard_error(0) is None


@pytest.mark.parametrize(
    ("coverage", "n", "capped"),
    [
        (0.8, 30, False),
        (0.6, 30, True),  # |0.2| > 2 x 0.0730
        (0.7, 30, False),  # |0.1| < 0.146
        (0.95, 30, True),  # |0.15| > 0.146
        (0.8, 0, True),  # no evidence
        (None, 30, True),  # no evidence
        (0.79, 10000, True),  # |0.01| > 2 x 0.004
    ],
)
def test_the_coverage_cap(coverage: float | None, n: int, capped: bool) -> None:
    """P7F-30 (CONF-7): capped when n < 1, coverage None, or more than 2 SE from 0.8."""
    # Rule (contract CONF-7): abs(coverage - 0.8) > 2 * coverage_standard_error(n).
    result = confidence.coverage_cap_applies(coverage, n)

    assert result is capped


# ---------------------------------------------------------------------
# P7F-31: wait intervals
# ---------------------------------------------------------------------
def test_absolute_error_interval_is_the_median_plus_minus_q() -> None:
    """P7F-31 (CONF-8): median 10, q 3 -> (7, 13)."""
    # Rule (contract CONF-8): absolute_error: [median - q, median + q].
    result = confidence.wait_interval(
        form="absolute_error", median=10.0, lower_raw=None, upper_raw=None, q=3.0
    )

    assert result == confidence.WaitInterval(lower=7.0, upper=13.0, crossed=False, unbounded=False)


def test_the_lower_bound_is_clipped_at_zero() -> None:
    """P7F-31 (CONF-8): median 1, q 3 -> (0, 4)."""
    # Rule (contract CONF-8): the lower bound is clipped at 0.
    result = confidence.wait_interval(
        form="absolute_error", median=1.0, lower_raw=None, upper_raw=None, q=3.0
    )

    assert (result.lower, result.upper, result.crossed, result.unbounded) == (
        0.0,
        4.0,
        False,
        False,
    )


def test_cqr_interval_widens_the_raw_quantiles_by_q() -> None:
    """P7F-31 (CONF-8): cqr lower 8, upper 12, q 2 -> (6, 14)."""
    # Rule (contract CONF-8): cqr: [lower_raw - q, upper_raw + q].
    result = confidence.wait_interval(form="cqr", median=10.0, lower_raw=8.0, upper_raw=12.0, q=2.0)

    assert (result.lower, result.upper) == (6.0, 14.0)


def test_crossed_cqr_bounds_give_no_interval() -> None:
    """P7F-31 (CONF-8): cqr lower 8, upper 12, q -5 -> 13 > 7 -> both None, crossed."""
    # Rule (contract CONF-8): if lower > upper -> both None, crossed=True.
    result = confidence.wait_interval(
        form="cqr", median=10.0, lower_raw=8.0, upper_raw=12.0, q=-5.0
    )

    assert result == confidence.WaitInterval(lower=None, upper=None, crossed=True, unbounded=False)


@pytest.mark.parametrize(
    ("form", "lower_raw", "upper_raw"), [("absolute_error", None, None), ("cqr", 8.0, 12.0)]
)
def test_no_offset_gives_an_unbounded_answer(
    form: str, lower_raw: float | None, upper_raw: float | None
) -> None:
    """P7F-31 (CONF-8): q None -> both None, unbounded=True."""
    # Rule (contract CONF-8): q None -> both None, unbounded=True.
    result = confidence.wait_interval(
        form=form, median=10.0, lower_raw=lower_raw, upper_raw=upper_raw, q=None
    )

    assert result == confidence.WaitInterval(lower=None, upper=None, crossed=False, unbounded=True)


def test_both_bounds_are_clipped_at_600_minutes() -> None:
    """P7F-31 (CONF-8): median 598, q 5 -> (593, 600); median 610 -> (600, 600)."""
    # Rule (contract CONF-8): both bounds are clipped at MAX_WAIT_MINUTES from above.
    near = confidence.wait_interval(
        form="absolute_error", median=598.0, lower_raw=None, upper_raw=None, q=5.0
    )
    beyond = confidence.wait_interval(
        form="absolute_error", median=610.0, lower_raw=None, upper_raw=None, q=5.0
    )

    assert (near.lower, near.upper) == (593.0, 600.0)
    assert (beyond.lower, beyond.upper) == (600.0, 600.0)


def test_wait_interval_refuses_another_form_or_missing_cqr_bounds() -> None:
    """P7F-31 (CONF-8): another word or a missing raw bound for "cqr" is a ValueError."""
    # Rule (contract CONF-8): ValueError for another form or a missing cqr bound.
    with pytest.raises(ValueError):
        confidence.wait_interval(form="quantile", median=10.0, lower_raw=8.0, upper_raw=12.0, q=1.0)
    with pytest.raises(ValueError):
        confidence.wait_interval(form="cqr", median=10.0, lower_raw=None, upper_raw=12.0, q=1.0)
    with pytest.raises(ValueError):
        confidence.wait_interval(form="cqr", median=10.0, lower_raw=8.0, upper_raw=None, q=None)


# ---------------------------------------------------------------------
# P7F-32: wait_span
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("lower", "upper", "span"),
    [(10.0, 40.0, 3), (10.0, 15.0, 1), (16.0, 30.0, 1), (10.0, 50.0, 4), (31.0, 44.0, 1)],
)
def test_wait_span_with_three_minute_limits(lower: float, upper: float, span: int) -> None:
    """P7F-32 (CONF-10): (10, 40) with (15, 30, 45) -> LOW..HIGH -> span 3."""
    # Rule (contract CONF-10): span = index(upper) - index(lower) + 1, classify_score rules.
    result = confidence.wait_span(lower, upper, (15.0, 30.0, 45.0))

    assert result == span


@pytest.mark.parametrize("limits", [None, (15.0, 30.0), (30.0, 15.0, 45.0), (15.0, 15.0, 45.0)])
def test_wait_span_without_usable_limits_is_four(limits: tuple[float, ...] | None) -> None:
    """P7F-32 (CONF-10): None or a non-increasing list -> 4 (LOW)."""
    # Rule (contract CONF-10): None or a non-increasing list -> 4.
    result = confidence.wait_span(10.0, 12.0, limits)

    assert result == 4
    assert confidence.level_from_span(result) == "LOW"


# ---------------------------------------------------------------------
# P7F-33: trends
# ---------------------------------------------------------------------
def test_expected_class_index_is_the_weighted_mean() -> None:
    """P7F-33 (CONF-11): sum(i x p[i]) / sum(p)."""
    # Rule (contract CONF-11): expected_class_index(p) = sum(i * p[i]) / sum(p).
    result = confidence.expected_class_index((0.5, 0.5, 0.5, 0.5))

    assert result == pytest.approx(1.5)


@pytest.mark.parametrize(
    ("probabilities", "current", "trend"),
    [
        ((0.0, 0.0, 1.0, 0.0), 1, "increasing"),
        ((0.25, 0.5, 0.25, 0.0), 1, "stable"),
        ((1.0, 0.0, 0.0, 0.0), 2, "decreasing"),
        ((0.0, 0.5, 0.5, 0.0), 1, "stable"),  # E = 1.5, exactly the dead band: stable
    ],
)
def test_class_trend_compares_the_expected_class_with_the_current_one(
    probabilities: tuple[float, ...], current: int, trend: str
) -> None:
    """P7F-33 (CONF-11): > +0.5 increasing, < -0.5 decreasing, else stable."""
    # Rule (contract CONF-11): E - current > dead_band -> "increasing", and so on.
    result = confidence.class_trend(probabilities, current)

    assert result == trend


@pytest.mark.parametrize(
    ("later", "now", "band", "trend"),
    [(20.0, 10.0, 5.0, "increasing"), (10.0, 20.0, 5.0, "decreasing"), (14.0, 10.0, 5.0, "stable")],
)
def test_wait_trend_uses_a_dead_band_in_minutes(
    later: float, now: float, band: float, trend: str
) -> None:
    """P7F-33 (CONF-11): wait_trend 20 vs 10 with dead-band 5 -> increasing."""
    # Rule (contract CONF-11): the same rule with the medians and a dead-band in minutes.
    result = confidence.wait_trend(later, now, band)

    assert result == trend


def test_a_nan_anywhere_in_a_trend_is_refused() -> None:
    """P7F-33 (CONF-11): a NaN anywhere is a ValueError."""
    nan = float("nan")

    # Rule (contract CONF-11): a NaN anywhere is a ValueError.
    with pytest.raises(ValueError):
        confidence.wait_trend(nan, 10.0, 5.0)
    with pytest.raises(ValueError):
        confidence.wait_trend(10.0, 10.0, nan)
    with pytest.raises(ValueError):
        confidence.class_trend((0.5, nan, 0.25, 0.25), 1)


# ---------------------------------------------------------------------
# P7F-34: basis_text
# ---------------------------------------------------------------------
def test_basis_parts_are_joined_with_semicolons() -> None:
    """P7F-34 (CONF-12): parts joined with "; "."""
    # Rule (contract CONF-12): parts are joined with "; ".
    text = confidence.basis_text(
        ["calibrated on 30 made-up labels", "capped LOW"], class_only=False
    )

    assert text == "calibrated on 30 made-up labels; capped LOW"


def test_a_class_only_basis_starts_with_the_prefix() -> None:
    """P7F-34 (CONF-12): with class_only the text starts with "class only; "."""
    # Rule (contract CONF-12): with class_only the text starts with "class only; ".
    text = confidence.basis_text(["made-up part"], class_only=True)

    assert text == "class only; made-up part"
    assert text.startswith(confidence.CLASS_ONLY_PREFIX)


def test_a_long_basis_is_cut_to_300_characters_ending_with_dots() -> None:
    """P7F-34 (CONF-12): longer than 300 -> 297 characters plus "..."."""
    parts = ["x" * 200, "y" * 200]

    # Rule (contract CONF-12): a text longer than 300 characters is cut to 297 plus "...".
    text = confidence.basis_text(parts, class_only=True)

    assert len(text) == 300
    assert text.endswith("...")
    assert text[:297] == ("class only; " + "x" * 200 + "; " + "y" * 200)[:297]


def test_a_basis_of_exactly_300_characters_is_kept() -> None:
    """P7F-34 (CONF-12): only a text LONGER than 300 is cut."""
    # Rule (contract CONF-12): cut only when longer than 300 characters.
    text = confidence.basis_text(["z" * 300], class_only=False)

    assert text == "z" * 300


@pytest.mark.parametrize("part", ["café", "line\nbreak", "tab\there", "bell\x07"])
def test_a_non_ascii_or_control_character_part_is_refused(part: str) -> None:
    """P7F-34 (CONF-12): every part must be ASCII without control characters."""
    # Rule (contract CONF-12): ValueError for non-ASCII or a control character.
    with pytest.raises(ValueError):
        confidence.basis_text(["fine part", part], class_only=False)


# ---------------------------------------------------------------------
# P7F-35: wait_decimal
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (12.25, Decimal("12.3")),
        (12.24, Decimal("12.2")),
        (0.15, Decimal("0.2")),
        (-1.0, Decimal("0.0")),
        (700.0, Decimal("600.0")),
        (600.0, Decimal("600.0")),
        (35, Decimal("35.0")),
    ],
)
def test_wait_decimal_clips_and_rounds_half_up(value: float, expected: Decimal) -> None:
    """P7F-35 (CONF-13): clipped to 0..600, quantized to 0.1 with ROUND_HALF_UP."""
    # Rule (contract CONF-13): Decimal quantized to Decimal("0.1"), ROUND_HALF_UP.
    result = confidence.wait_decimal(value)

    assert result == expected
    assert isinstance(result, Decimal)
    assert result.as_tuple().exponent == -1


@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), float("-inf")])
def test_wait_decimal_of_none_nan_or_infinity_is_none(value: float | None) -> None:
    """P7F-35 (CONF-13): None for None, NaN or infinity."""
    # Rule (contract CONF-13): None for None, NaN or infinity.
    result = confidence.wait_decimal(value)

    assert result is None
