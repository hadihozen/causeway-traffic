"""Confidence rules of the forecasts: conformal ranks, class sets, levels, caps and intervals.

Where a confidence level comes from (ml_plan 11, contract section 4.4):

1. On the CALIBRATION block, each model's errors ("scores") are measured.
   The conformal offset is the ceil((n + 1) x 0.8)-th smallest score, so that
   about 80 % of new cases fall inside (split conformal prediction). The rank
   is computed with whole numbers, never with numpy.quantile (libs 4.2).
2. A class forecast becomes a SET of classes: every class whose score
   1 - probability is at most the offset. A wait forecast becomes an interval.
3. The level comes from how many classes the set or interval spans:
   one class HIGH, two adjacent MEDIUM, three or more (or none) LOW.
4. Caps (stale frames, saturated input, a coverage that missed 80 %, ...)
   can only lower the level, never raise it.

No level or interval ever comes from a typed-in percentage. Softmax
probabilities are never stored or shown as percentages.

This module uses the Python standard library only. Every number marked (P)
is a starting value of the Phase 7 contract, a convention and not a finding.
Rules: CONF-1 to CONF-13.
"""

import math
import numbers
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

COVERAGE_NUMERATOR: Final[int] = 4
COVERAGE_DENOMINATOR: Final[int] = 5  # target coverage 4/5 = 0.8 (ml_plan 11)
COVERAGE_TARGET: Final[float] = 0.8
MAX_COVERAGE_SE: Final[float] = 2.0  # (P) ml_plan 11: "further than two standard errors"
STALE_FRAME_SECONDS: Final[int] = 900  # (P) ml_plan 11: 15 minutes
CLASS_TREND_DEAD_BAND: Final[float] = 0.5  # (P) ml_plan 9: half a class
LEVELS: Final[tuple[str, ...]] = ("HIGH", "MEDIUM", "LOW", "UNAVAILABLE")
BASIS_MAX_LENGTH: Final[int] = 300  # prediction_results.confidence_basis VARCHAR(300)
CLASS_ONLY_PREFIX: Final[str] = "class only"
MAX_WAIT_MINUTES: Final[float] = 600.0  # ck_prediction_results_wait_range

_CLASS_COUNT: Final[int] = 4
_WAIT_FORMS: Final[tuple[str, ...]] = ("cqr", "absolute_error")
_ONE_DECIMAL: Final[Decimal] = Decimal("0.1")


def _finite(value: float, name: str) -> float:
    """The value as a float; ValueError for NaN, infinity, a bool or a non-number."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _probabilities(probabilities: Sequence[float]) -> tuple[float, ...]:
    """Four finite class probabilities in 0..1 (they need not sum to exactly 1)."""
    if isinstance(probabilities, str) or len(probabilities) != _CLASS_COUNT:
        raise ValueError("probabilities must hold four values (LOW, MODERATE, HIGH, SEVERE)")
    values = tuple(_finite(value, "a probability") for value in probabilities)
    if any(value < 0.0 or value > 1.0 for value in values):
        raise ValueError("every probability must lie between 0 and 1")
    return values


def conformal_rank(n: int) -> int | None:
    """The 1-based rank ceil((n + 1) x 0.8) of the conformal offset (CONF-2).

    Exact whole-number arithmetic. None when n < 1 or the rank is above n
    (n < 4): then no finite offset exists.
    """
    if isinstance(n, bool) or not isinstance(n, numbers.Integral):
        raise ValueError("n must be a whole number")
    n = int(n)
    if n < 1:
        return None
    rank = -(-(n + 1) * COVERAGE_NUMERATOR // COVERAGE_DENOMINATOR)
    return rank if rank <= n else None


def conformal_quantile(scores: Sequence[float]) -> float | None:
    """The conformal offset: the rank-th smallest score (CONF-3); None for too few scores.

    Negative scores are allowed (a quantile interval may be narrowed).
    """
    values = []
    for value in scores:
        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            raise ValueError("a score must be a number")
        number = float(value)
        if math.isnan(number):
            raise ValueError("a score must not be NaN")
        values.append(number)
    rank = conformal_rank(len(values))
    if rank is None:
        return None
    return sorted(values)[rank - 1]


def class_set(probabilities: Sequence[float], qhat: float | None) -> tuple[int, ...]:
    """The calibrated set of class indexes (CONF-4): every i with 1 - p[i] <= qhat.

    qhat None (too few calibration scores) gives all four classes.
    """
    values = _probabilities(probabilities)
    if qhat is None:
        return tuple(range(_CLASS_COUNT))
    limit = _finite(qhat, "qhat")
    return tuple(index for index, value in enumerate(values) if (1.0 - value) <= limit)


def class_span(indexes: Sequence[int]) -> int:
    """Lowest to highest class of a set, counted (CONF-5): {LOW, HIGH} spans 3; empty is 0."""
    items = list(indexes)
    for index in items:
        if (
            isinstance(index, bool)
            or not isinstance(index, numbers.Integral)
            or not 0 <= index < _CLASS_COUNT
        ):
            raise ValueError("a class index must be a whole number from 0 to 3")
    if not items:
        return 0
    return int(max(items)) - int(min(items)) + 1


def level_from_span(span: int) -> str:
    """The confidence level of a span (ml_plan 11): 1 HIGH, 2 MEDIUM, 0, 3 or 4 LOW."""
    if isinstance(span, bool) or not isinstance(span, numbers.Integral):
        raise ValueError("span must be a whole number from 0 to 4")
    if span == 1:
        return "HIGH"
    if span == 2:
        return "MEDIUM"
    if span in (0, 3, 4):
        return "LOW"
    raise ValueError("span must be a whole number from 0 to 4")


def lowest(*levels: str) -> str:
    """The lowest of the given levels, in the order HIGH > MEDIUM > LOW > UNAVAILABLE (CONF-6).

    A cap is applied as lowest(level, cap).
    """
    if not levels:
        raise ValueError("lowest() needs at least one level")
    for level in levels:
        if level not in LEVELS:
            raise ValueError("a level must be HIGH, MEDIUM, LOW or UNAVAILABLE")
    return LEVELS[max(LEVELS.index(level) for level in levels)]


def coverage_standard_error(n: int) -> float | None:
    """The nominal standard error sqrt(0.8 x 0.2 / n) of a coverage share (CONF-7)."""
    if isinstance(n, bool) or not isinstance(n, numbers.Integral):
        raise ValueError("n must be a whole number")
    if n < 1:
        return None
    # 0.8 x 0.2 written as 4 x 1 / 25, so that the float is exactly 0.16.
    variance = (
        COVERAGE_NUMERATOR * (COVERAGE_DENOMINATOR - COVERAGE_NUMERATOR) / COVERAGE_DENOMINATOR**2
    )
    return math.sqrt(variance / int(n))


def coverage_cap_applies(coverage: float | None, n: int) -> bool:
    """True when the measured coverage gives no evidence or missed 80 % by more than 2 SE.

    No evidence (n < 1, or no coverage) also caps: the level cannot be backed
    by a measurement (CONF-7).
    """
    standard_error = coverage_standard_error(n)
    if standard_error is None or coverage is None:
        return True
    share = float(coverage)
    if math.isnan(share):
        return True
    return abs(share - COVERAGE_TARGET) > MAX_COVERAGE_SE * standard_error


@dataclass(frozen=True, slots=True)
class WaitInterval:
    """A calibrated waiting-time interval in minutes, or the reason why there is none."""

    lower: float | None
    upper: float | None
    crossed: bool  # the calibrated bounds crossed: both None
    unbounded: bool  # no finite offset (too few calibration labels): both None


def wait_interval(
    *,
    form: str,
    median: float,
    lower_raw: float | None,
    upper_raw: float | None,
    q: float | None,
) -> WaitInterval:
    """The calibrated interval of one wait forecast (CONF-8).

    form "cqr": [lower_raw - q, upper_raw + q] (conformalised quantile
    regression, Romano et al.); form "absolute_error": [median - q,
    median + q]. The lower bound is clipped at 0; bounds that then cross give
    no interval; both bounds are clipped at 600 minutes from above.
    """
    if form not in _WAIT_FORMS:
        raise ValueError("form must be cqr or absolute_error")
    centre = _finite(median, "median")
    if form == "cqr":
        if lower_raw is None or upper_raw is None:
            raise ValueError("the cqr form needs both raw bounds")
        low_raw = _finite(lower_raw, "lower_raw")
        high_raw = _finite(upper_raw, "upper_raw")
    if q is None:
        return WaitInterval(lower=None, upper=None, crossed=False, unbounded=True)
    offset = _finite(q, "q")
    if form == "cqr":
        lower = low_raw - offset
        upper = high_raw + offset
    else:
        lower = centre - offset
        upper = centre + offset
    lower = max(lower, 0.0)
    if lower > upper:
        return WaitInterval(lower=None, upper=None, crossed=True, unbounded=False)
    return WaitInterval(
        lower=min(lower, MAX_WAIT_MINUTES),
        upper=min(upper, MAX_WAIT_MINUTES),
        crossed=False,
        unbounded=False,
    )


def _wait_class(minutes: float, thresholds: tuple[float, float, float]) -> int:
    """The class index of a wait, with the app.ml.scoring.classify_score rule."""
    first, second, third = thresholds
    if minutes <= first:
        return 0
    if minutes <= second:
        return 1
    if minutes <= third:
        return 2
    return 3


def wait_span(lower: float, upper: float, wait_class_minutes: Sequence[float] | None) -> int:
    """The number of wait classes an interval spans (CONF-10); 4 (LOW) without thresholds.

    wait_class_minutes are three strictly increasing minute values (the 50th,
    80th and 95th percentile of the pair's training-block car labels).
    """
    low = _finite(lower, "lower")
    high = _finite(upper, "upper")
    if low > high:
        raise ValueError("lower must not be above upper")
    if wait_class_minutes is None or isinstance(wait_class_minutes, str):
        return _CLASS_COUNT
    if len(wait_class_minutes) != 3:
        return _CLASS_COUNT
    try:
        thresholds = tuple(_finite(value, "a wait class limit") for value in wait_class_minutes)
    except ValueError:
        return _CLASS_COUNT
    if not thresholds[0] < thresholds[1] < thresholds[2]:
        return _CLASS_COUNT
    triple = (thresholds[0], thresholds[1], thresholds[2])
    return _wait_class(high, triple) - _wait_class(low, triple) + 1


def expected_class_index(probabilities: Sequence[float]) -> float:
    """The expected class index sum(i x p[i]) / sum(p) (CONF-11)."""
    values = _probabilities(probabilities)
    total = sum(values)
    if total <= 0.0:
        raise ValueError("the probabilities must not all be 0")
    return sum(index * value for index, value in enumerate(values)) / total


def class_trend(
    probabilities: Sequence[float],
    current_index: int,
    dead_band: float = CLASS_TREND_DEAD_BAND,
) -> str:
    """ "increasing", "decreasing" or "stable": the expected class against the current one."""
    if (
        isinstance(current_index, bool)
        or not isinstance(current_index, numbers.Integral)
        or not 0 <= current_index < _CLASS_COUNT
    ):
        raise ValueError("current_index must be a whole number from 0 to 3")
    band = _finite(dead_band, "dead_band")
    if band < 0.0:
        raise ValueError("dead_band must not be negative")
    change = expected_class_index(probabilities) - current_index
    if change > band:
        return "increasing"
    if change < -band:
        return "decreasing"
    return "stable"


def wait_trend(median_at_horizon: float, median_at_zero: float, dead_band: float) -> str:
    """The trend of a wait: the median at the horizon against the median at +0 (CONF-11).

    The dead band is in minutes (the validation MAE of the model, CAL-7).
    """
    later = _finite(median_at_horizon, "median_at_horizon")
    now = _finite(median_at_zero, "median_at_zero")
    band = _finite(dead_band, "dead_band")
    if band < 0.0:
        raise ValueError("dead_band must not be negative")
    change = later - now
    if change > band:
        return "increasing"
    if change < -band:
        return "decreasing"
    return "stable"


def basis_text(parts: Sequence[str], *, class_only: bool) -> str:
    """The confidence_basis text (CONF-12): the parts joined with "; ".

    With class_only the text starts with "class only; " (no waiting time is
    given). Every part must be ASCII without control characters. A text
    longer than 300 characters is cut to 297 characters plus "...".
    """
    if isinstance(parts, str):
        raise ValueError("parts must be a list of texts, not one text")
    items: list[str] = []
    for part in parts:
        if not isinstance(part, str):
            raise ValueError("every basis part must be text")
        if not part.isascii() or any(ord(char) < 32 or ord(char) == 127 for char in part):
            raise ValueError("every basis part must be ASCII without control characters")
        items.append(part)
    text = "; ".join(items)
    if class_only:
        text = f"{CLASS_ONLY_PREFIX}; {text}" if text else CLASS_ONLY_PREFIX
    if len(text) > BASIS_MAX_LENGTH:
        text = text[: BASIS_MAX_LENGTH - 3] + "..."
    return text


def wait_decimal(value: float | None) -> Decimal | None:
    """A wait in minutes as the Decimal stored in NUMERIC(5,1) (CONF-13).

    None for None, NaN or infinity; otherwise clipped to 0..600 and rounded
    to one decimal, half up (12.25 -> 12.3).
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError("a wait must be a number or None")
    number = float(value)
    if not math.isfinite(number):
        return None
    number = min(max(number, 0.0), MAX_WAIT_MINUTES)
    # repr() gives the shortest text of the float, so 0.15 rounds to 0.2 as
    # a person expects (Decimal(0.15) would be 0.1499...).
    return Decimal(repr(number)).quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)
