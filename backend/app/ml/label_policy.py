"""The minimum-label policy: when waiting-time output may be switched on (ml_plan 5).

A waiting time in minutes is only shown when enough MEASURED waits exist for
a checkpoint, direction and travel mode. The minimums of ml_plan section 5:

  at least 150 accepted labels, over at least 15 Singapore dates;
  at least 15 labels in each of at least 3 of the 4 hour bands
    (00-06, 06-12, 12-18, 18-24, Singapore time);
  at least 30 of them field timings (a person with a stopwatch);
  at least 30 calibration labels (30 measured errors at EVERY horizon);
  at least 30 test labels, and a test MAE below that of a constant
    prediction (the training-block median), at EVERY horizon.

The training command decides the first five on the train, validation and
calibration labels only (it never looks at the test block). The final run adds
the last two. Nothing is ever switched on by hand. With 0 labels (the real
state on 20 November 2026) every pair is disabled.

On synthetic labels (the demonstration database) the same code runs to test
the pipeline; the field-timing check is "not applicable" and the outcome says
"evaluated on synthetic labels".

This module uses the Python standard library only. The values here are the
decision; app.dataset.labels holds display copies (a test compares them).
Rules: POL-1 to POL-5 of the Phase 7 contract.
"""

import math
import numbers
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any, Final
from zoneinfo import ZoneInfo

MIN_ACCEPTED_LABELS: Final[int] = 150
MIN_LOCAL_DATES: Final[int] = 15
MIN_LABELS_PER_HOUR_BAND: Final[int] = 15
MIN_HOUR_BANDS: Final[int] = 3
HOUR_BANDS: Final[tuple[tuple[int, int], ...]] = ((0, 6), (6, 12), (12, 18), (18, 24))
MIN_FIELD_TIMINGS: Final[int] = 30
MIN_CALIBRATION_LABELS: Final[int] = 30
MIN_TEST_LABELS: Final[int] = 30
WAIT_TRAVEL_MODE: Final[str] = "car"  # prediction_results waits refer to cars (ml_plan 5)
SYNTHETIC_OUTCOME_NOTE: Final[str] = "evaluated on synthetic labels"
NOT_APPLICABLE: Final[str] = "not applicable (synthetic labels)"
CHECK_NAMES: Final[tuple[str, ...]] = (
    "accepted_labels",
    "local_dates",
    "hour_bands",
    "field_timings",
    "calibration_labels",
    "test_labels",
    "beats_training_median",
)

_TRAINING_CHECKS: Final[tuple[str, ...]] = CHECK_NAMES[:5]
_HORIZONS: Final[tuple[int, ...]] = (0, 30, 60, 120)  # = forecast_rules.HORIZON_MINUTES
_TRAVEL_MODES: Final[tuple[str, ...]] = ("car", "motorcycle", "bus", "other")
_LABEL_SOURCES: Final[tuple[str, ...]] = ("field_timing", "user_report", "synthetic")
_SPLITS: Final[tuple[str, ...]] = ("train", "validation", "calibration", "test", "gap")
_TRAINING_SPLITS: Final[frozenset[str]] = frozenset({"train", "validation", "calibration"})
_LOCATION_CODES: Final[tuple[str, ...]] = ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
_DIRECTIONS: Final[tuple[str, ...]] = ("SG_TO_MY", "MY_TO_SG")
_STAGES: Final[tuple[str, ...]] = ("training", "final")
_SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")
_OUTCOME_KEYS: Final[frozenset[str]] = frozenset(
    {
        "location_code",
        "direction",
        "travel_mode",
        "stage",
        "synthetic",
        "enabled",
        "bands_passed",
        "note",
        "checks",
        "test_by_horizon",
    }
)
_CHECK_KEYS: Final[frozenset[str]] = frozenset({"name", "required", "actual", "passed"})
_HORIZON_ENTRY_KEYS: Final[frozenset[str]] = frozenset({"labels", "test_mae", "constant_mae"})


@dataclass(frozen=True, slots=True)
class LabelSample:
    """One accepted waiting-time label, as the policy sees it."""

    observed_at: datetime  # aware, the queue-join time
    source: str  # field_timing, user_report or synthetic
    split: str  # train, validation, calibration, test or gap
    # Horizon minutes (of 0, 30, 60, 120) at which this label is the target
    # (bucket e + h) of a usable end e of its block.
    target_of: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class PolicyCheck:
    """One minimum of the policy: what is required, what was found, and the verdict."""

    name: str  # one of CHECK_NAMES
    required: float
    actual: float | None
    passed: bool | None  # None = not applicable (the field-timing check on synthetic labels)


@dataclass(frozen=True, slots=True)
class PolicyOutcome:
    """The policy decision for one checkpoint, direction and travel mode."""

    location_code: str
    direction: str
    travel_mode: str
    stage: str  # "training" or "final"
    synthetic: bool
    checks: tuple[PolicyCheck, ...]
    bands_passed: tuple[int, ...]  # indexes into HOUR_BANDS with at least 15 labels
    enabled: bool
    note: str | None  # SYNTHETIC_OUTCOME_NOTE when synthetic, else None
    # Final stage only: horizon minutes -> (labels scored, test_mae, constant_mae).
    test_by_horizon: Mapping[int, tuple[int, float | None, float | None]] | None = None


def hour_band(local_hour: int) -> int:
    """The index 0 to 3 of the hour band of a Singapore hour 0 to 23."""
    if (
        isinstance(local_hour, bool)
        or not isinstance(local_hour, numbers.Integral)
        or not 0 <= local_hour <= 23
    ):
        raise ValueError("local_hour must be a whole number from 0 to 23")
    for index, (low, high) in enumerate(HOUR_BANDS):
        if low <= local_hour < high:
            return index
    raise ValueError("local_hour must be a whole number from 0 to 23")  # unreachable


def _check_pair(location_code: str, direction: str, travel_mode: str) -> None:
    """ValueError for an unknown checkpoint, direction or travel mode."""
    if location_code not in _LOCATION_CODES:
        raise ValueError("location_code must be WOODLANDS, TUAS, JB_CIQ or SECOND_LINK")
    if direction not in _DIRECTIONS:
        raise ValueError("direction must be SG_TO_MY or MY_TO_SG")
    if travel_mode not in _TRAVEL_MODES:
        raise ValueError("travel_mode must be car, motorcycle, bus or other")


def _check_label(label: LabelSample, *, synthetic: bool) -> None:
    """ValueError for a label the policy cannot count."""
    if not isinstance(label, LabelSample):
        raise ValueError("every label must be a LabelSample")
    at = label.observed_at
    if not isinstance(at, datetime) or at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("observed_at of a label must carry a time zone (use UTC)")
    if label.source not in _LABEL_SOURCES:
        raise ValueError("a label source must be field_timing, user_report or synthetic")
    # Honesty rule (ml_plan 14): a synthetic label never counts in a real outcome.
    if label.source == "synthetic" and not synthetic:
        raise ValueError("a synthetic label cannot be counted in a non-synthetic outcome")
    if label.split not in _SPLITS:
        raise ValueError("a label split must be train, validation, calibration, test or gap")
    for minutes in label.target_of:
        if isinstance(minutes, bool) or minutes not in _HORIZONS:
            raise ValueError("target_of may hold only the horizons 0, 30, 60 and 120")


def _count_check(name: str, required: int, actual: int) -> PolicyCheck:
    """A check of the form "actual >= required"."""
    return PolicyCheck(
        name=name, required=float(required), actual=float(actual), passed=actual >= required
    )


def training_outcome(
    location_code: str,
    direction: str,
    travel_mode: str,
    labels: Sequence[LabelSample],
    *,
    synthetic: bool,
) -> PolicyOutcome:
    """The five training-time checks (POL-2), on train, validation and calibration labels only.

    Test and gap labels are ignored: the training command never looks at the
    test block. labels are the labels of THIS checkpoint, direction and
    travel mode (the caller filters them).
    """
    _check_pair(location_code, direction, travel_mode)
    for label in labels:
        _check_label(label, synthetic=bool(synthetic))
    counted = [label for label in labels if label.split in _TRAINING_SPLITS]

    dates = {label.observed_at.astimezone(_SINGAPORE).date() for label in counted}
    per_band = [0] * len(HOUR_BANDS)
    for label in counted:
        per_band[hour_band(label.observed_at.astimezone(_SINGAPORE).hour)] += 1
    bands_passed = tuple(
        index for index, count in enumerate(per_band) if count >= MIN_LABELS_PER_HOUR_BAND
    )
    field_timings = sum(1 for label in counted if label.source == "field_timing")
    calibration = [label for label in counted if label.split == "calibration"]
    calibration_residuals = min(
        sum(1 for label in calibration if minutes in label.target_of) for minutes in _HORIZONS
    )

    if synthetic:
        field_check = PolicyCheck(
            name="field_timings", required=float(MIN_FIELD_TIMINGS), actual=None, passed=None
        )
    else:
        field_check = _count_check("field_timings", MIN_FIELD_TIMINGS, field_timings)
    checks = (
        _count_check("accepted_labels", MIN_ACCEPTED_LABELS, len(counted)),
        _count_check("local_dates", MIN_LOCAL_DATES, len(dates)),
        _count_check("hour_bands", MIN_HOUR_BANDS, len(bands_passed)),
        field_check,
        _count_check("calibration_labels", MIN_CALIBRATION_LABELS, calibration_residuals),
    )
    # None (not applicable) counts as passed.
    enabled = all(check.passed is not False for check in checks)
    return PolicyOutcome(
        location_code=location_code,
        direction=direction,
        travel_mode=travel_mode,
        stage="training",
        synthetic=bool(synthetic),
        checks=checks,
        bands_passed=bands_passed,
        enabled=enabled,
        note=SYNTHETIC_OUTCOME_NOTE if synthetic else None,
        test_by_horizon=None,
    )


def _horizon_mapping(values: Mapping[int, Any], name: str) -> dict[int, Any]:
    """The mapping with exactly the four horizons as keys; ValueError otherwise."""
    if not isinstance(values, Mapping):
        raise ValueError(f"{name} must map the horizons 0, 30, 60 and 120 to values")
    keys = set(values)
    if keys != set(_HORIZONS) or any(isinstance(key, bool) for key in keys):
        raise ValueError(f"{name} must hold exactly the horizons 0, 30, 60 and 120")
    return {minutes: values[minutes] for minutes in _HORIZONS}


def _optional_mae(value: Any, name: str) -> float | None:
    """A MAE value: a finite number >= 0, or None."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must hold numbers or None")
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        raise ValueError(f"{name} must hold finite numbers of at least 0, or None")
    return number


def final_outcome(
    training: PolicyOutcome,
    *,
    test_labels: Mapping[int, int],
    test_mae: Mapping[int, float | None],
    constant_mae: Mapping[int, float | None],
) -> PolicyOutcome:
    """The final outcome (POL-3): the five training checks plus the two test-block checks.

    At EVERY horizon: at least 30 test labels, and a test MAE strictly below
    the MAE of the constant training-median prediction on the same labels.
    """
    if not isinstance(training, PolicyOutcome) or training.stage != "training":
        raise ValueError("final_outcome needs an outcome of the stage training")
    counts_given = _horizon_mapping(test_labels, "test_labels")
    maes_given = _horizon_mapping(test_mae, "test_mae")
    constants_given = _horizon_mapping(constant_mae, "constant_mae")
    counts: dict[int, int] = {}
    for minutes, value in counts_given.items():
        if isinstance(value, bool) or not isinstance(value, numbers.Integral) or value < 0:
            raise ValueError("test_labels must hold whole numbers of at least 0")
        counts[minutes] = int(value)
    maes = {minutes: _optional_mae(value, "test_mae") for minutes, value in maes_given.items()}
    constants = {
        minutes: _optional_mae(value, "constant_mae") for minutes, value in constants_given.items()
    }

    labels_check = _count_check("test_labels", MIN_TEST_LABELS, min(counts.values()))
    margins: list[float] = []
    beats = True
    for minutes in _HORIZONS:
        model_value = maes[minutes]
        constant_value = constants[minutes]
        if model_value is None or constant_value is None:
            beats = False
            continue
        margins.append(constant_value - model_value)
        if not model_value < constant_value:
            beats = False
    margin = min(margins) if len(margins) == len(_HORIZONS) else None
    beats_check = PolicyCheck(
        name="beats_training_median", required=0.0, actual=margin, passed=beats
    )
    test_by_horizon = MappingProxyType(
        {minutes: (counts[minutes], maes[minutes], constants[minutes]) for minutes in _HORIZONS}
    )
    return PolicyOutcome(
        location_code=training.location_code,
        direction=training.direction,
        travel_mode=training.travel_mode,
        stage="final",
        synthetic=training.synthetic,
        checks=tuple(training.checks) + (labels_check, beats_check),
        bands_passed=training.bands_passed,
        enabled=bool(training.enabled and labels_check.passed and beats_check.passed),
        note=training.note,
        test_by_horizon=test_by_horizon,
    )


def outcome_json(outcome: PolicyOutcome) -> dict[str, Any]:
    """The outcome as plain JSON values (POL-4); outcome_from_json is its exact inverse."""
    if outcome.test_by_horizon is None:
        by_horizon: dict[str, Any] | None = None
    else:
        by_horizon = {
            str(minutes): {
                "labels": int(entry[0]),
                "test_mae": entry[1],
                "constant_mae": entry[2],
            }
            for minutes, entry in sorted(outcome.test_by_horizon.items())
        }
    return {
        "location_code": outcome.location_code,
        "direction": outcome.direction,
        "travel_mode": outcome.travel_mode,
        "stage": outcome.stage,
        "synthetic": outcome.synthetic,
        "enabled": outcome.enabled,
        "bands_passed": list(outcome.bands_passed),
        "note": outcome.note,
        "checks": [
            {
                "name": check.name,
                "required": check.required,
                "actual": check.actual,
                "passed": check.passed,
            }
            for check in outcome.checks
        ],
        "test_by_horizon": by_horizon,
    }


def _json_number(value: Any, name: str, *, optional: bool) -> float | None:
    """A JSON number as a float (None allowed when optional); ValueError otherwise."""
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _json_bool(value: Any, name: str, *, optional: bool = False) -> bool | None:
    """A JSON true or false (or null when optional); ValueError otherwise."""
    if value is None and optional:
        return None
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false")
    return value


def _check_from_json(item: Any) -> PolicyCheck:
    """One PolicyCheck from its JSON object."""
    if not isinstance(item, Mapping) or set(item) != _CHECK_KEYS:
        raise ValueError("a policy check must have exactly the keys name, required, actual, passed")
    name = item["name"]
    if name not in CHECK_NAMES:
        raise ValueError("a policy check name must be one of CHECK_NAMES")
    required = _json_number(item["required"], "checks.required", optional=False)
    assert required is not None  # optional=False never gives None
    return PolicyCheck(
        name=name,
        required=required,
        actual=_json_number(item["actual"], "checks.actual", optional=True),
        passed=_json_bool(item["passed"], "checks.passed", optional=True),
    )


def outcome_from_json(document: Mapping[str, Any]) -> PolicyOutcome:
    """Rebuild a PolicyOutcome from outcome_json() output (POL-4).

    An unknown or missing key, or a check name outside CHECK_NAMES, is a
    ValueError. outcome_from_json(outcome_json(o)) == o.
    """
    if not isinstance(document, Mapping):
        raise ValueError("a policy outcome must be a JSON object")
    keys = set(document)
    if keys != _OUTCOME_KEYS:
        missing = sorted(_OUTCOME_KEYS - keys)
        extra = sorted(str(key) for key in keys - _OUTCOME_KEYS)
        raise ValueError(f"policy outcome keys differ: missing {missing}, unknown {extra}")
    location_code = document["location_code"]
    direction = document["direction"]
    travel_mode = document["travel_mode"]
    _check_pair(location_code, direction, travel_mode)
    stage = document["stage"]
    if stage not in _STAGES:
        raise ValueError("stage must be training or final")
    synthetic = _json_bool(document["synthetic"], "synthetic")
    enabled = _json_bool(document["enabled"], "enabled")
    note = document["note"]
    if note is not None and not isinstance(note, str):
        raise ValueError("note must be text or null")

    raw_bands = document["bands_passed"]
    if not isinstance(raw_bands, list):
        raise ValueError("bands_passed must be a list")
    bands: list[int] = []
    for value in raw_bands:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 4:
            raise ValueError("bands_passed must hold band indexes 0 to 3")
        bands.append(value)
    if bands != sorted(set(bands)):
        raise ValueError("bands_passed must be ascending without repeats")

    raw_checks = document["checks"]
    if not isinstance(raw_checks, list):
        raise ValueError("checks must be a list")
    checks = tuple(_check_from_json(item) for item in raw_checks)
    expected_names = _TRAINING_CHECKS if stage == "training" else CHECK_NAMES
    if tuple(check.name for check in checks) != expected_names:
        raise ValueError("checks must list the policy checks of the stage in CHECK_NAMES order")

    raw_by_horizon = document["test_by_horizon"]
    test_by_horizon: Mapping[int, tuple[int, float | None, float | None]] | None
    if stage == "training":
        if raw_by_horizon is not None:
            raise ValueError("test_by_horizon must be null at the stage training")
        test_by_horizon = None
    else:
        if not isinstance(raw_by_horizon, Mapping) or set(raw_by_horizon) != {
            str(minutes) for minutes in _HORIZONS
        }:
            raise ValueError("test_by_horizon must hold exactly the horizons 0, 30, 60, 120")
        entries: dict[int, tuple[int, float | None, float | None]] = {}
        for minutes in _HORIZONS:
            entry = raw_by_horizon[str(minutes)]
            if not isinstance(entry, Mapping) or set(entry) != _HORIZON_ENTRY_KEYS:
                raise ValueError(
                    "a test_by_horizon entry must have exactly labels, test_mae, constant_mae"
                )
            count = entry["labels"]
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError("test_by_horizon labels must be a whole number of at least 0")
            entries[minutes] = (
                count,
                _json_number(entry["test_mae"], "test_mae", optional=True),
                _json_number(entry["constant_mae"], "constant_mae", optional=True),
            )
        test_by_horizon = MappingProxyType(entries)

    assert synthetic is not None and enabled is not None  # optional=False never gives None
    return PolicyOutcome(
        location_code=location_code,
        direction=direction,
        travel_mode=travel_mode,
        stage=stage,
        synthetic=synthetic,
        checks=checks,
        bands_passed=tuple(bands),
        enabled=enabled,
        note=note,
        test_by_horizon=test_by_horizon,
    )
