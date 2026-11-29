"""Tests of app.ml.label_policy, the gate of waiting-time output (contract 4.5). No database.

What is checked:
- P7F-38: the seven minimums equal the display copies of app.dataset.labels (POL-1);
- P7F-39: zero labels (the real state today) -> every check failed, disabled (POL-2, POL-4);
- P7F-40: a made-up label set meeting every minimum is enabled; one fewer field
  timing, or one calibration label that is no residual at +120, disables it;
  test-split labels are not counted at training (POL-2);
- P7F-41: synthetic labels: field timing "not applicable", the synthetic note,
  enabled with the other minimums (POL-2);
- P7F-42: the final outcome with per-horizon test values (POL-3);
- P7F-43: outcome_json keys, null test_by_horizon at training, the exact
  inverse outcome_from_json and its refusals (POL-4).

Every label below is a MADE-UP test input, never a label of the project.
"""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.dataset import labels as dataset_labels
from app.ml import label_policy
from app.ml.label_policy import LabelSample

SINGAPORE = ZoneInfo("Asia/Singapore")
ALL_HORIZONS: tuple[int, ...] = (0, 30, 60, 120)
TRAINING_CHECKS: tuple[str, ...] = (
    "accepted_labels",
    "local_dates",
    "hour_bands",
    "field_timings",
    "calibration_labels",
)


def madeup_labels(
    *,
    count: int = 150,
    dates: int = 15,
    field_timings: int = 30,
    calibration: int = 30,
    calibration_target_of: tuple[int, ...] = ALL_HORIZONS,
    hours: tuple[int, ...] = (2, 8, 14, 20),
    split: str = "train",
    source: str = "user_report",
    first_date: datetime = datetime(2026, 9, 2, tzinfo=SINGAPORE),
) -> list[LabelSample]:
    """MADE-UP labels: round-robin over `dates` Singapore dates and the given hours.

    The first field_timings labels are field timings (the others `source`);
    the last `calibration` labels have split calibration with
    calibration_target_of (the others `split`, target_of empty).
    """
    result: list[LabelSample] = []
    for k in range(count):
        local = first_date + timedelta(days=k % dates, hours=hours[k % len(hours)], minutes=30)
        is_calibration = k >= count - calibration
        result.append(
            LabelSample(
                observed_at=local.astimezone(UTC),
                source="field_timing" if k < field_timings else source,
                split="calibration" if is_calibration else split,
                target_of=calibration_target_of if is_calibration else (),
            )
        )
    return result


def check_map(outcome: label_policy.PolicyOutcome) -> dict[str, tuple[float | None, bool | None]]:
    """name -> (actual, passed) of each check."""
    return {check.name: (check.actual, check.passed) for check in outcome.checks}


def training(labels: list[LabelSample], *, synthetic: bool = False) -> label_policy.PolicyOutcome:
    """The training outcome of WOODLANDS SG_TO_MY car for these labels."""
    return label_policy.training_outcome(
        "WOODLANDS", "SG_TO_MY", "car", labels, synthetic=synthetic
    )


def horizons(value: object) -> dict[int, object]:
    """The same value at the four horizons."""
    return dict.fromkeys(ALL_HORIZONS, value)


# ---------------------------------------------------------------------
# P7F-38: the constants
# ---------------------------------------------------------------------
def test_the_minimums_equal_the_phase_6_display_copies() -> None:
    """P7F-38 (POL-1): the seven minimums and the hour bands equal app.dataset.labels."""
    # Rule (contract POL-1): the seven minimums equal those of app.dataset.labels.
    ours = (
        label_policy.MIN_ACCEPTED_LABELS,
        label_policy.MIN_LOCAL_DATES,
        label_policy.MIN_LABELS_PER_HOUR_BAND,
        label_policy.MIN_HOUR_BANDS,
        label_policy.MIN_FIELD_TIMINGS,
        label_policy.MIN_CALIBRATION_LABELS,
        label_policy.MIN_TEST_LABELS,
        label_policy.HOUR_BANDS,
    )

    assert ours == (
        dataset_labels.MIN_ACCEPTED_LABELS,
        dataset_labels.MIN_LOCAL_DATES,
        dataset_labels.MIN_LABELS_PER_HOUR_BAND,
        dataset_labels.MIN_HOUR_BANDS,
        dataset_labels.MIN_FIELD_TIMINGS,
        dataset_labels.MIN_CALIBRATION_LABELS,
        dataset_labels.MIN_TEST_LABELS,
        dataset_labels.HOUR_BANDS,
    )
    assert ours == (150, 15, 15, 3, 30, 30, 30, ((0, 6), (6, 12), (12, 18), (18, 24)))


def test_the_other_constants_of_section_4_5() -> None:
    """P7F-38 (4.5, POL-5): car is the one travel mode of the output; the check names."""
    # Rule (contract POL-5): only WAIT_TRAVEL_MODE ("car") can switch waiting-time output on.
    values = (
        label_policy.WAIT_TRAVEL_MODE,
        label_policy.SYNTHETIC_OUTCOME_NOTE,
        label_policy.NOT_APPLICABLE,
        label_policy.CHECK_NAMES,
    )

    assert values == (
        "car",
        "evaluated on synthetic labels",
        "not applicable (synthetic labels)",
        TRAINING_CHECKS + ("test_labels", "beats_training_median"),
    )


@pytest.mark.parametrize(
    ("hour", "band"), [(0, 0), (5, 0), (6, 1), (11, 1), (12, 2), (17, 2), (18, 3), (23, 3)]
)
def test_hour_band_of_each_singapore_hour(hour: int, band: int) -> None:
    """P7F-38 (4.5): the four bands 0-6, 6-12, 12-18, 18-24."""
    # Rule (contract 4.5): HOUR_BANDS = ((0, 6), (6, 12), (12, 18), (18, 24)).
    result = label_policy.hour_band(hour)

    assert result == band


@pytest.mark.parametrize("hour", [-1, 24, True])
def test_hour_band_refuses_an_hour_outside_zero_to_23(hour: int) -> None:
    """P7F-38 (4.5): an hour is 0 to 23."""
    # Rule (contract 4.5): hour_band takes a Singapore hour 0 to 23.
    with pytest.raises(ValueError):
        label_policy.hour_band(hour)


# ---------------------------------------------------------------------
# P7F-39: zero labels
# ---------------------------------------------------------------------
def test_zero_labels_fail_every_check_and_disable_the_pair() -> None:
    """P7F-39 (POL-2, POL-4): with 0 labels every pair is disabled (the real state today)."""
    # Rule (contract POL-4): with 0 labels every pair is enabled: false.
    outcome = training([])

    assert outcome.enabled is False
    assert check_map(outcome) == {
        "accepted_labels": (0.0, False),
        "local_dates": (0.0, False),
        "hour_bands": (0.0, False),
        "field_timings": (0.0, False),
        "calibration_labels": (0.0, False),
    }
    assert outcome.bands_passed == ()
    assert outcome.stage == "training"
    assert outcome.note is None
    assert label_policy.outcome_json(outcome)["enabled"] is False


# ---------------------------------------------------------------------
# P7F-40: the training minimums
# ---------------------------------------------------------------------
def test_a_label_set_meeting_every_minimum_is_enabled() -> None:
    """P7F-40 (POL-2): 150 labels, 15 dates, 4 bands, 30 field timings, 30 residual labels."""
    # Rule (contract POL-2): enabled = every check passed.
    outcome = training(madeup_labels())

    assert outcome.enabled is True
    assert check_map(outcome) == {
        "accepted_labels": (150.0, True),
        "local_dates": (15.0, True),
        "hour_bands": (4.0, True),
        "field_timings": (30.0, True),
        "calibration_labels": (30.0, True),
    }
    assert outcome.bands_passed == (0, 1, 2, 3)
    assert [check.required for check in outcome.checks] == [150.0, 15.0, 3.0, 30.0, 30.0]


def test_one_fewer_field_timing_disables_the_pair() -> None:
    """P7F-40 (POL-2): 29 field timings fail the field_timings minimum of 30."""
    # Rule (contract POL-2): field_timings (source field_timing >= 30).
    outcome = training(madeup_labels(field_timings=29))

    assert outcome.enabled is False
    assert check_map(outcome)["field_timings"] == (29.0, False)
    assert check_map(outcome)["accepted_labels"] == (150.0, True)


def test_a_calibration_label_without_120_in_target_of_is_not_a_residual() -> None:
    """P7F-40 (POL-2): 30 calibration labels, one lacking +120 -> actual 29, disabled."""
    labels = madeup_labels()
    last = labels[-1]
    labels[-1] = LabelSample(
        observed_at=last.observed_at, source=last.source, split="calibration", target_of=(0, 30, 60)
    )

    # Rule (contract POL-2): calibration_labels = the MINIMUM over the four horizons.
    outcome = training(labels)

    assert check_map(outcome)["calibration_labels"] == (29.0, False)
    assert outcome.enabled is False


def test_too_few_dates_or_too_few_bands_disable_the_pair() -> None:
    """P7F-40 (POL-2): 14 dates fail local_dates; two hours fail hour_bands."""
    # Rule (contract POL-2): local_dates >= 15 and at least 3 bands with 15 labels.
    by_dates = training(madeup_labels(dates=14))
    by_bands = training(madeup_labels(hours=(2, 8)))

    assert check_map(by_dates)["local_dates"] == (14.0, False)
    assert by_dates.enabled is False
    assert check_map(by_bands)["hour_bands"] == (2.0, False)
    assert by_bands.bands_passed == (0, 1)
    assert by_bands.enabled is False


def test_the_band_and_date_are_counted_in_singapore_time() -> None:
    """P7F-40 (POL-2): 23:30 Singapore is band 3 even though it is 15:30Z (band 2 in UTC)."""
    labels = madeup_labels(hours=(23,), count=15, field_timings=0, calibration=0)

    # Rule (contract POL-2): bands by the Singapore hour of observed_at.
    outcome = training(labels)

    assert outcome.bands_passed == (3,)


def test_test_and_gap_labels_are_not_counted_at_training() -> None:
    """P7F-40 (POL-2, FIN-1): 149 counted labels plus 100 test and 10 gap labels -> 149."""
    counted = madeup_labels(count=149)
    ignored = madeup_labels(count=100, split="test", calibration=0, field_timings=100)
    ignored += madeup_labels(count=10, split="gap", calibration=0, field_timings=10)

    # Rule (contract POL-2): training_outcome counts ONLY train, validation and calibration.
    outcome = training(counted + ignored)

    assert check_map(outcome)["accepted_labels"] == (149.0, False)
    assert check_map(outcome)["field_timings"] == (30.0, True)
    assert outcome.enabled is False


def test_validation_labels_are_counted() -> None:
    """P7F-40 (POL-2): train, validation and calibration all count."""
    # Rule (contract POL-2): labels whose split is train, validation or calibration.
    outcome = training(madeup_labels(split="validation"))

    assert check_map(outcome)["accepted_labels"] == (150.0, True)
    assert outcome.enabled is True


# ---------------------------------------------------------------------
# P7F-41: synthetic labels
# ---------------------------------------------------------------------
def test_synthetic_labels_make_the_field_timing_check_not_applicable() -> None:
    """P7F-41 (POL-2, WAIT-3): passed None, actual None, the note, enabled with the others."""
    labels = madeup_labels(field_timings=0, source="synthetic")

    # Rule (contract POL-2): with synthetic=True field_timings is "not applicable".
    outcome = training(labels, synthetic=True)

    field = next(check for check in outcome.checks if check.name == "field_timings")
    assert (field.actual, field.passed, field.required) == (None, None, 30.0)
    assert outcome.synthetic is True
    assert outcome.note == "evaluated on synthetic labels"
    assert outcome.enabled is True


def test_synthetic_labels_still_need_the_other_minimums() -> None:
    """P7F-41 (POL-2): 149 synthetic labels are still too few."""
    labels = madeup_labels(count=149, field_timings=0, source="synthetic")

    # Rule (contract POL-2): None counts as passed; the other checks still decide.
    outcome = training(labels, synthetic=True)

    assert outcome.enabled is False
    assert check_map(outcome)["accepted_labels"] == (149.0, False)


# ---------------------------------------------------------------------
# P7F-42: the final outcome
# ---------------------------------------------------------------------
def enabled_training() -> label_policy.PolicyOutcome:
    """An enabled training outcome (P7F-40 labels)."""
    outcome = training(madeup_labels())
    assert outcome.enabled is True
    return outcome


def test_thirty_test_labels_and_a_better_mae_at_every_horizon_enable_waits() -> None:
    """P7F-42 (POL-3): 30 labels, test MAE 4.0 < constant 6.0 at every horizon -> enabled."""
    # Rule (contract POL-3): both new checks passed and training.enabled.
    outcome = label_policy.final_outcome(
        enabled_training(),
        test_labels=horizons(30),
        test_mae=horizons(4.0),
        constant_mae=horizons(6.0),
    )

    assert outcome.enabled is True
    assert outcome.stage == "final"
    assert tuple(check.name for check in outcome.checks) == label_policy.CHECK_NAMES
    assert check_map(outcome)["test_labels"] == (30.0, True)
    assert check_map(outcome)["beats_training_median"] == (2.0, True)
    assert dict(outcome.test_by_horizon or {}) == horizons((30, 4.0, 6.0))
    required = {check.name: check.required for check in outcome.checks}
    assert (required["test_labels"], required["beats_training_median"]) == (30.0, 0.0)


def test_29_labels_at_one_horizon_disable_waits() -> None:
    """P7F-42 (POL-3): actual = the minimum over the horizons of test_labels[h]."""
    counts = {0: 30, 30: 31, 60: 29, 120: 40}

    # Rule (contract POL-3): test_labels passed when the minimum >= 30.
    outcome = label_policy.final_outcome(
        enabled_training(),
        test_labels=counts,
        test_mae=horizons(4.0),
        constant_mae=horizons(6.0),
    )

    assert check_map(outcome)["test_labels"] == (29.0, False)
    assert outcome.enabled is False


def test_better_at_zero_but_worse_at_120_disables_waits() -> None:
    """P7F-42 (POL-3): test 7.0 against constant 6.0 at +120 -> margin -1.0, disabled."""
    test_mae = {0: 4.0, 30: 4.0, 60: 4.0, 120: 7.0}

    # Rule (contract POL-3): test_mae[h] < constant_mae[h] at EVERY horizon.
    outcome = label_policy.final_outcome(
        enabled_training(),
        test_labels=horizons(30),
        test_mae=test_mae,
        constant_mae=horizons(6.0),
    )

    assert check_map(outcome)["beats_training_median"] == (-1.0, False)
    assert outcome.enabled is False


def test_an_equal_mae_is_not_better() -> None:
    """P7F-42 (POL-3): strictly below; equal MAE -> margin 0.0, disabled."""
    # Rule (contract POL-3): test_mae[h] < constant_mae[h] (strict).
    outcome = label_policy.final_outcome(
        enabled_training(),
        test_labels=horizons(30),
        test_mae=horizons(6.0),
        constant_mae=horizons(6.0),
    )

    assert check_map(outcome)["beats_training_median"] == (0.0, False)
    assert outcome.enabled is False


@pytest.mark.parametrize("which", ["test_mae", "constant_mae"])
def test_a_missing_mae_disables_waits(which: str) -> None:
    """P7F-42 (POL-3): a None value -> actual None, passed False."""
    values: dict[str, Mapping[int, float | None]] = {
        "test_mae": horizons(4.0),
        "constant_mae": horizons(6.0),
    }
    values[which] = {0: 4.0, 30: None, 60: 4.0, 120: 4.0}

    # Rule (contract POL-3): actual None when any value is None; passed needs both values.
    outcome = label_policy.final_outcome(
        enabled_training(),
        test_labels=horizons(30),
        test_mae=values["test_mae"],
        constant_mae=values["constant_mae"],
    )

    assert check_map(outcome)["beats_training_median"] == (None, False)
    assert outcome.enabled is False


def test_a_disabled_training_outcome_stays_disabled_at_the_final_stage() -> None:
    """P7F-42 (POL-3): enabled = training.enabled and both new checks passed."""
    # Rule (contract POL-3): the training checks are copied and still decide.
    outcome = label_policy.final_outcome(
        training([]),
        test_labels=horizons(30),
        test_mae=horizons(4.0),
        constant_mae=horizons(6.0),
    )

    assert outcome.enabled is False
    assert check_map(outcome)["test_labels"] == (30.0, True)
    assert check_map(outcome)["beats_training_median"] == (2.0, True)


@pytest.mark.parametrize("which", ["test_labels", "test_mae", "constant_mae"])
def test_a_mapping_without_one_of_the_four_horizons_is_refused(which: str) -> None:
    """P7F-42 (POL-3): each mapping must hold exactly 0, 30, 60, 120."""
    values: dict[str, Mapping[int, object]] = {
        "test_labels": horizons(30),
        "test_mae": horizons(4.0),
        "constant_mae": horizons(6.0),
    }
    values[which] = {0: values[which][0], 30: values[which][30], 60: values[which][60]}

    # Rule (contract POL-3): each mapping must hold exactly these four keys, else ValueError.
    with pytest.raises(ValueError):
        label_policy.final_outcome(enabled_training(), **values)  # type: ignore[arg-type]


def test_an_extra_horizon_key_is_refused() -> None:
    """P7F-42 (POL-3): exactly the four keys; a fifth is a ValueError."""
    # Rule (contract POL-3): each mapping must hold exactly these four keys.
    with pytest.raises(ValueError):
        label_policy.final_outcome(
            enabled_training(),
            test_labels={**horizons(30), 240: 30},
            test_mae=horizons(4.0),
            constant_mae=horizons(6.0),
        )


# ---------------------------------------------------------------------
# P7F-43: outcome_json and outcome_from_json
# ---------------------------------------------------------------------
def test_outcome_json_has_the_keys_of_pol_4_and_null_test_values_at_training() -> None:
    """P7F-43 (POL-4): the exact keys; test_by_horizon null at stage training."""
    # Rule (contract POL-4): outcome_json gives these keys.
    document = label_policy.outcome_json(enabled_training())

    assert set(document) == {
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
    assert document["test_by_horizon"] is None
    assert document["bands_passed"] == [0, 1, 2, 3]
    assert document["checks"][0] == {
        "name": "accepted_labels",
        "required": 150.0,
        "actual": 150.0,
        "passed": True,
    }
    assert [item["name"] for item in document["checks"]] == list(TRAINING_CHECKS)


def test_outcome_json_of_a_final_outcome_holds_the_per_horizon_values() -> None:
    """P7F-43 (POL-4): test_by_horizon {"<h>": {"labels", "test_mae", "constant_mae"}}."""
    outcome = label_policy.final_outcome(
        enabled_training(),
        test_labels=horizons(30),
        test_mae=horizons(4.0),
        constant_mae=horizons(6.0),
    )

    # Rule (contract POL-4): horizon keys are minute text.
    document = label_policy.outcome_json(outcome)

    assert document["test_by_horizon"] == {
        "0": {"labels": 30, "test_mae": 4.0, "constant_mae": 6.0},
        "30": {"labels": 30, "test_mae": 4.0, "constant_mae": 6.0},
        "60": {"labels": 30, "test_mae": 4.0, "constant_mae": 6.0},
        "120": {"labels": 30, "test_mae": 4.0, "constant_mae": 6.0},
    }


def test_outcome_from_json_is_the_exact_inverse() -> None:
    """P7F-43 (POL-4): outcome_from_json(outcome_json(o)) == o, at both stages."""
    trained = enabled_training()
    final = label_policy.final_outcome(
        trained,
        test_labels={0: 30, 30: 31, 60: 32, 120: 33},
        test_mae={0: 4.0, 30: None, 60: 4.5, 120: 5.0},
        constant_mae=horizons(6.0),
    )
    synthetic = training(madeup_labels(field_timings=0, source="synthetic"), synthetic=True)

    # Rule (contract POL-4): outcome_from_json(outcome_json(o)) == o.
    rebuilt = [
        label_policy.outcome_from_json(label_policy.outcome_json(outcome))
        for outcome in (trained, final, synthetic, training([]))
    ]

    assert rebuilt == [trained, final, synthetic, training([])]
    assert dict(rebuilt[1].test_by_horizon or {}) == {
        0: (30, 4.0, 6.0),
        30: (31, None, 6.0),
        60: (32, 4.5, 6.0),
        120: (33, 5.0, 6.0),
    }


@pytest.mark.parametrize("change", ["unknown_key", "missing_key", "bad_check_name"])
def test_outcome_from_json_refuses_an_odd_document(change: str) -> None:
    """P7F-43 (POL-4): an unknown key, a missing key or a check name outside CHECK_NAMES."""
    document = label_policy.outcome_json(enabled_training())
    if change == "unknown_key":
        document["madeup_extra"] = 1
    elif change == "missing_key":
        del document["note"]
    else:
        document["checks"][0]["name"] = "madeup_check"

    # Rule (contract POL-4): each is a ValueError.
    with pytest.raises(ValueError):
        label_policy.outcome_from_json(document)
