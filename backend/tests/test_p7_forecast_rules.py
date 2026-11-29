"""Tests of app.ml.forecast_rules (Phase 7 contract 4.2, FR-1 to FR-9). No database.

What is checked:
- P7F-10: the constants equal app.ml.dataset_rules and app.models.vocab (FR-1);
- P7F-11: target_time and its refusals (FR-2);
- P7F-12: the deciding metric from hand values (FR-3);
- P7F-13: choose_winner and the one tie inequality (FR-4, FR-6);
- P7F-14: method_for, the paired-estimate rule (FR-5);
- P7F-15: make_version and the 47-character limit (FR-7);
- P7F-16: type_and_version, pair_key, split_pair_key (FR-8, CV7-4);
- P7F-17: notice_for and the demo notice of Phase 6 (FR-9);
- P7F-18: CLASS_ONLY_PREFIX and MAX_WAIT_MINUTES equal app.ml.confidence (FR-1).

Every score below is a MADE-UP number typed for the test, never a result.
"""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.dataset.build import DEMO_NOTICE
from app.ml import confidence, dataset_rules, forecast_rules
from app.models import vocab

# ---------------------------------------------------------------------
# P7F-10 and P7F-18: constants
# ---------------------------------------------------------------------


def test_bucket_and_horizon_constants_equal_the_dataset_rules_and_vocab() -> None:
    """P7F-10 (FR-1): the API-safe copies equal the originals."""
    # Rule (contract FR-1): the constants are repeated here and must equal the originals.
    values = (
        forecast_rules.BUCKET_SECONDS,
        forecast_rules.HORIZON_STEPS,
        forecast_rules.HORIZON_MINUTES,
        forecast_rules.CLASS_NAMES,
    )

    assert values == (
        dataset_rules.BUCKET_SECONDS,
        dataset_rules.HORIZON_STEPS,
        vocab.HORIZON_MINUTES,
        vocab.CONGESTION_LEVELS,
    )
    assert forecast_rules.BUCKET_SECONDS == 300
    assert forecast_rules.HORIZON_MINUTES == (0, 30, 60, 120)
    assert forecast_rules.HORIZON_STEPS == (0, 6, 12, 24)


def test_steps_for_minutes_is_minutes_divided_by_five() -> None:
    """P7F-10 (FR-1): STEPS_FOR_MINUTES[m] == m // 5, for exactly the four horizons."""
    # Rule (contract FR-1): STEPS_FOR_MINUTES[m] == m // 5.
    mapping = dict(forecast_rules.STEPS_FOR_MINUTES)

    assert mapping == {0: 0, 30: 6, 60: 12, 120: 24}


def test_the_other_fixed_constants_of_section_4_2() -> None:
    """P7F-10 (4.2): types, frameworks, report order, baseline and the paired sources."""
    # Rule (contract 4.2): the fixed values every owner imports.
    rules = forecast_rules

    assert rules.DECIDING_HORIZON_MINUTES == (30, 60, 120)
    assert rules.FORECASTER_TYPES == ("historical_average", "random_forest", "lstm")
    assert dict(rules.FRAMEWORK_FOR_TYPE) == {
        "historical_average": "none",
        "random_forest": "sklearn",
        "lstm": "pytorch",
    }
    assert rules.BASELINE_NAME == "persistence"
    assert rules.BASELINE_NAME not in vocab.MODEL_TYPES
    assert rules.REPORT_MODELS == ("persistence", "historical_average", "random_forest", "lstm")
    assert rules.TIE_TOLERANCE == 0.005
    assert rules.TIE_EPSILON == 1e-9
    assert rules.CAMERA_CHECKPOINTS == ("WOODLANDS", "TUAS")
    assert dict(rules.PAIRED_SOURCE) == {"JB_CIQ": "WOODLANDS", "SECOND_LINK": "TUAS"}
    assert rules.PAIRED_METHOD == "paired_estimate"
    assert rules.LITTLES_LAW_TYPE == "littles_law"
    assert dict(rules.REQUIRED_TRAINING_DATA_SOURCE) == {
        "real": "real",
        "test": "real",
        "demo": "synthetic",
    }
    assert set(rules.FORECASTER_TYPES) <= set(vocab.MODEL_TYPES)


def test_class_only_prefix_and_max_wait_equal_the_confidence_module() -> None:
    """P7F-18 (FR-1, CV7-8): the API-safe copies equal app.ml.confidence."""
    # Rule (contract FR-1): CLASS_ONLY_PREFIX and MAX_WAIT_MINUTES equal confidence's.
    copies = (forecast_rules.CLASS_ONLY_PREFIX, forecast_rules.MAX_WAIT_MINUTES)

    assert copies == (confidence.CLASS_ONLY_PREFIX, confidence.MAX_WAIT_MINUTES)
    assert copies == ("class only", 600.0)


def test_class_index_and_class_name_are_inverse_and_refuse_other_values() -> None:
    """P7F-10 (4.2, CV7-4): indexes 0 to 3 are LOW, MODERATE, HIGH, SEVERE."""
    # Rule (contract CV7-4): classes are indexes 0 to 3 in code and names in files.
    pairs = [
        (forecast_rules.class_name(i), forecast_rules.class_index(n))
        for i, n in enumerate(("LOW", "MODERATE", "HIGH", "SEVERE"))
    ]

    assert pairs == [("LOW", 0), ("MODERATE", 1), ("HIGH", 2), ("SEVERE", 3)]
    for bad in ("low", "MEDIUM", ""):
        with pytest.raises(ValueError):
            forecast_rules.class_index(bad)
    for bad_index in (-1, 4, True):
        with pytest.raises(ValueError):
            forecast_rules.class_name(bad_index)


# ---------------------------------------------------------------------
# P7F-11: target_time
# ---------------------------------------------------------------------
@pytest.mark.parametrize("minutes", [0, 30, 60, 120])
def test_target_time_is_the_anchor_plus_the_horizon(minutes: int) -> None:
    """P7F-11 (FR-2): target_time(anchor, h) = anchor + h minutes."""
    anchor = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)

    # Rule (contract FR-2): target_time = start of the latest input bucket + horizon.
    result = forecast_rules.target_time(anchor, minutes)

    assert result == anchor + timedelta(minutes=minutes)
    assert result.tzinfo is not None


def test_target_time_accepts_an_aware_anchor_in_another_zone() -> None:
    """P7F-11 (FR-2): 12:00 at +08:00 is the bucket 04:00Z; +30 is 04:30Z."""
    anchor = datetime(2026, 11, 20, 12, 0, tzinfo=timezone(timedelta(hours=8)))

    # Rule (contract FR-2): an aware anchor on a bucket boundary is accepted.
    result = forecast_rules.target_time(anchor, 30)

    assert result.astimezone(UTC) == datetime(2026, 11, 20, 4, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    "anchor",
    [
        datetime(2026, 11, 20, 4, 0),  # naive
        datetime(2026, 11, 20, 4, 1, tzinfo=UTC),  # one minute off a boundary
        datetime(2026, 11, 20, 4, 0, 30, tzinfo=UTC),  # 30 seconds off
        datetime(2026, 11, 20, 4, 0, 0, 1, tzinfo=UTC),  # one microsecond off
    ],
)
def test_target_time_refuses_a_naive_or_off_boundary_anchor(anchor: datetime) -> None:
    """P7F-11 (FR-2): the anchor must be aware and on a bucket boundary."""
    # Rule (contract FR-2): ValueError otherwise.
    with pytest.raises(ValueError):
        forecast_rules.target_time(anchor, 30)


@pytest.mark.parametrize("minutes", [5, 15, 45, 90, 180, -30, True])
def test_target_time_refuses_an_unknown_horizon(minutes: int) -> None:
    """P7F-11 (FR-2): h must be one of 0, 30, 60, 120."""
    anchor = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)

    # Rule (contract FR-2): h must be in HORIZON_MINUTES.
    with pytest.raises(ValueError):
        forecast_rules.target_time(anchor, minutes)


# ---------------------------------------------------------------------
# P7F-12: deciding_metric
# ---------------------------------------------------------------------
def test_deciding_metric_is_the_mean_of_30_60_and_120() -> None:
    """P7F-12 (FR-3): {30: 0.5, 60: 0.6, 120: 0.7} -> 0.6 (made-up F1 values)."""
    # Rule (contract FR-3): the plain mean of the values at 30, 60 and 120 minutes.
    value = forecast_rules.deciding_metric({30: 0.5, 60: 0.6, 120: 0.7})

    assert value == pytest.approx(0.6, abs=1e-12)


def test_deciding_metric_ignores_horizon_zero_and_other_keys() -> None:
    """P7F-12 (FR-3): +0 and extra keys do not change the mean."""
    # Rule (contract FR-3): other keys are ignored.
    value = forecast_rules.deciding_metric({0: 1.0, 30: 0.3, 60: 0.6, 120: 0.9, 240: 0.0})

    assert value == pytest.approx(0.6, abs=1e-12)


@pytest.mark.parametrize(
    "values",
    [
        {30: 0.5, 60: None, 120: 0.7},
        {30: 0.5, 60: 0.6},
        {0: 0.9, 60: 0.6, 120: 0.7},
        {},
    ],
)
def test_deciding_metric_is_none_when_a_horizon_is_missing_or_none(
    values: dict[int, float | None],
) -> None:
    """P7F-12 (FR-3): None when any of the three is missing or None."""
    # Rule (contract FR-3): None when any of the three is missing or None.
    value = forecast_rules.deciding_metric(values)

    assert value is None


# ---------------------------------------------------------------------
# P7F-13: choose_winner and the tie rule
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("scores", "winner"),
    [
        # difference 0.004 (best 0.610 - 0.606): a tie, the simpler model wins.
        ({"historical_average": 0.600, "random_forest": 0.606, "lstm": 0.610}, "random_forest"),
        # difference 0.006: no tie, the best wins.
        ({"historical_average": 0.600, "random_forest": 0.604, "lstm": 0.610}, "lstm"),
        # the exact boundary: 0.610 - 0.605 is 0.0050000000000000044 and still a tie.
        ({"historical_average": 0.600, "random_forest": 0.605, "lstm": 0.610}, "random_forest"),
        ({"historical_average": 0.5, "random_forest": 0.6, "lstm": 0.7}, "lstm"),
        # equal scores: the simplest model wins.
        ({"historical_average": 0.55, "random_forest": 0.55, "lstm": 0.55}, "historical_average"),
        # a None score is left out.
        ({"historical_average": None, "random_forest": 0.40, "lstm": 0.403}, "random_forest"),
        ({"historical_average": None, "random_forest": None, "lstm": 0.2}, "lstm"),
        ({"lstm": 0.7}, "lstm"),
    ],
)
def test_choose_winner_follows_the_one_tie_inequality(
    scores: dict[str, float | None], winner: str
) -> None:
    """P7F-13 (FR-4, FR-6): first type in order with best - score <= 0.005 + 1e-9."""
    # Rule (contract FR-4): this ONE inequality is the tie rule (made-up scores).
    result = forecast_rules.choose_winner(scores)

    assert result == winner


def test_the_exact_boundary_difference_is_above_the_tolerance_in_floating_point() -> None:
    """P7F-13 (FR-6): why TIE_EPSILON exists: 0.610 - 0.605 > 0.005 as floats."""
    difference = 0.610 - 0.605

    # Rule (contract FR-6): TIE_EPSILON is a float allowance, not a tuning value.
    assert difference > forecast_rules.TIE_TOLERANCE
    assert difference <= forecast_rules.TIE_TOLERANCE + forecast_rules.TIE_EPSILON


def test_choose_winner_refuses_persistence_with_the_contract_message() -> None:
    """P7F-13 (FR-4): persistence is a reported baseline and cannot be chosen."""
    # Rule (contract FR-4): "persistence" is a ValueError with this message.
    with pytest.raises(ValueError) as caught:
        forecast_rules.choose_winner({"persistence": 0.9, "lstm": 0.5})

    assert str(caught.value) == "persistence is a reported baseline and cannot be chosen"


@pytest.mark.parametrize(
    "scores",
    [{}, {"lstm": None}, {"historical_average": None, "random_forest": None, "lstm": None}],
)
def test_choose_winner_refuses_when_no_score_is_left(scores: dict[str, float | None]) -> None:
    """P7F-13 (FR-4): with no score left, ValueError."""
    # Rule (contract FR-4): keys with None are left out; with no score left, ValueError.
    with pytest.raises(ValueError):
        forecast_rules.choose_winner(scores)


@pytest.mark.parametrize("name", ["detector", "paired_estimate", "littles_law", "madeup_model"])
def test_choose_winner_refuses_a_key_outside_the_forecaster_types(name: str) -> None:
    """P7F-13 (FR-4): keys must be a subset of FORECASTER_TYPES."""
    # Rule (contract FR-4): another word is a ValueError.
    with pytest.raises(ValueError):
        forecast_rules.choose_winner({name: 0.9, "lstm": 0.1})


# ---------------------------------------------------------------------
# P7F-14: method_for (the paired-estimate rule)
# ---------------------------------------------------------------------
@pytest.mark.parametrize("code", ["WOODLANDS", "TUAS"])
@pytest.mark.parametrize(
    "model_type", ["historical_average", "random_forest", "lstm", "littles_law"]
)
def test_a_camera_checkpoint_row_carries_the_model_type(code: str, model_type: str) -> None:
    """P7F-14 (FR-5): WOODLANDS and TUAS give the model type itself."""
    # Rule (contract FR-5): for WOODLANDS and TUAS the model_type itself.
    method = forecast_rules.method_for(code, model_type)

    assert method == model_type


@pytest.mark.parametrize("code", ["WOODLANDS", "TUAS"])
@pytest.mark.parametrize("model_type", ["paired_estimate", "detector", "madeup_model"])
def test_a_camera_checkpoint_refuses_paired_detector_and_other_words(
    code: str, model_type: str
) -> None:
    """P7F-14 (FR-5): a Singapore-side row is never a paired estimate."""
    # Rule (contract FR-5): ValueError for "paired_estimate", "detector" or another word.
    with pytest.raises(ValueError):
        forecast_rules.method_for(code, model_type)


@pytest.mark.parametrize("code", ["JB_CIQ", "SECOND_LINK"])
@pytest.mark.parametrize(
    "model_type", ["historical_average", "random_forest", "lstm", "paired_estimate"]
)
def test_a_malaysian_checkpoint_row_is_always_a_paired_estimate(code: str, model_type: str) -> None:
    """P7F-14 (FR-5): JB_CIQ and SECOND_LINK always give "paired_estimate"."""
    # Rule (contract FR-5): "paired_estimate" for a forecaster type or a paired version.
    method = forecast_rules.method_for(code, model_type)

    assert method == "paired_estimate"


@pytest.mark.parametrize("code", ["JB_CIQ", "SECOND_LINK"])
@pytest.mark.parametrize("model_type", ["littles_law", "detector", "madeup_model"])
def test_a_malaysian_checkpoint_refuses_littles_law_and_detector(
    code: str, model_type: str
) -> None:
    """P7F-14 (FR-5): no Little's Law or detector row is stored for a Malaysian checkpoint."""
    # Rule (contract FR-5): "littles_law", "detector" or any other word is a ValueError.
    with pytest.raises(ValueError):
        forecast_rules.method_for(code, model_type)


@pytest.mark.parametrize("code", ["WOODLAND", "woodlands", "MADEUP_CP", ""])
def test_method_for_refuses_an_unknown_checkpoint(code: str) -> None:
    """P7F-14 (FR-5): ValueError for an unknown code."""
    # Rule (contract FR-5): ValueError for an unknown code.
    with pytest.raises(ValueError):
        forecast_rules.method_for(code, "lstm")


# ---------------------------------------------------------------------
# P7F-15: make_version
# ---------------------------------------------------------------------
def test_make_version_follows_the_contract_example() -> None:
    """P7F-15 (FR-7): "sept_nov_v1" at 2026-11-29 10:15:00Z -> "sept-nov-v1-r20261129t101500"."""
    # Rule (contract FR-7): name with "-" for "_", then "-r" and the UTC time.
    version = forecast_rules.make_version(
        "sept_nov_v1", datetime(2026, 11, 29, 10, 15, 0, tzinfo=UTC)
    )

    assert version == "sept-nov-v1-r20261129t101500"


def test_make_version_writes_the_time_in_utc() -> None:
    """P7F-15 (FR-7): 18:15 in Singapore is 10:15Z in the version."""
    singapore = timezone(timedelta(hours=8))

    # Rule (contract FR-7): trained_at.astimezone(UTC).
    version = forecast_rules.make_version(
        "madeup_p7", datetime(2026, 11, 29, 18, 15, tzinfo=singapore)
    )

    assert version == "madeup-p7-r20261129t101500"


def test_a_47_character_name_gives_a_64_character_version() -> None:
    """P7F-15 (FR-7): the suffix is 17 characters and the pattern allows 64."""
    name = "m" * 47

    # Rule (contract FR-7): a dataset name of at most 47 characters is accepted.
    version = forecast_rules.make_version(name, datetime(2026, 11, 20, 1, 0, tzinfo=UTC))

    assert len(version) == 64
    assert forecast_rules.VERSION_PATTERN.fullmatch(version) is not None


def test_a_48_character_name_is_refused_naming_the_length() -> None:
    """P7F-15 (FR-7): more than 47 characters is a ValueError whose message names the length."""
    # Rule (contract FR-7): ValueError (message names the dataset name length).
    with pytest.raises(ValueError) as caught:
        forecast_rules.make_version("m" * 48, datetime(2026, 11, 20, 1, 0, tzinfo=UTC))

    assert "48" in str(caught.value)


@pytest.mark.parametrize("name", ["Madeup", "madeup p7", "_madeup"])
def test_make_version_refuses_a_name_outside_the_version_pattern(name: str) -> None:
    """P7F-15 (FR-7): the result must fullmatch VERSION_PATTERN."""
    # Rule (contract FR-7): ValueError when the result does not fullmatch VERSION_PATTERN.
    with pytest.raises(ValueError):
        forecast_rules.make_version(name, datetime(2026, 11, 20, 1, 0, tzinfo=UTC))


def test_make_version_refuses_a_naive_time() -> None:
    """P7F-15 (CV7-1): a naive datetime crossing a function boundary is a ValueError."""
    # Rule (contract CV7-1): every datetime is aware.
    with pytest.raises(ValueError):
        forecast_rules.make_version("madeup_p7", datetime(2026, 11, 20, 1, 0))


@pytest.mark.parametrize(
    ("text", "matches"),
    [
        ("abc", True),
        ("ab", False),
        ("0.1-x", True),
        ("-abc", False),
        ("Abc", False),
        ("a" * 64, True),
        ("a" * 65, False),
        ("a_b", False),
    ],
)
def test_the_version_pattern(text: str, matches: bool) -> None:
    """P7F-15 (4.2): 3 to 64 of a-z, 0-9, "." or "-", starting with a letter or a digit."""
    # Rule (contract 4.2): VERSION_PATTERN = [a-z0-9][a-z0-9.-]{2,63}.
    result = forecast_rules.VERSION_PATTERN.fullmatch(text) is not None

    assert result is matches


# ---------------------------------------------------------------------
# P7F-16: type_and_version, pair_key, split_pair_key
# ---------------------------------------------------------------------
def test_type_and_version_splits_at_the_one_slash() -> None:
    """P7F-16 (FR-8): "lstm/x-r1" -> ("lstm", "x-r1"); the type is not checked."""
    # Rule (contract FR-8): exactly one "/"; the type is NOT checked here.
    results = (
        forecast_rules.type_and_version("lstm/x-r1"),
        forecast_rules.type_and_version("madeup_type/v1"),
    )

    assert results == (("lstm", "x-r1"), ("madeup_type", "v1"))


@pytest.mark.parametrize("text", ["lstm", "lstm/x/y", "/x", "lstm/", "", "lstm\\x"])
def test_type_and_version_refuses_anything_but_one_slash_between_two_parts(text: str) -> None:
    """P7F-16 (FR-8): exactly one "/", ValueError otherwise."""
    # Rule (contract FR-8): ValueError otherwise.
    with pytest.raises(ValueError):
        forecast_rules.type_and_version(text)


@pytest.mark.parametrize("code", ["WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK"])
@pytest.mark.parametrize("direction", ["SG_TO_MY", "MY_TO_SG"])
def test_pair_key_and_split_pair_key_round_trip(code: str, direction: str) -> None:
    """P7F-16 (CV7-4): "<location_code>/<direction>" and back."""
    # Rule (contract CV7-4): a pair is written "<location_code>/<direction>".
    key = forecast_rules.pair_key(code, direction)

    assert key == f"{code}/{direction}"
    assert forecast_rules.split_pair_key(key) == (code, direction)


@pytest.mark.parametrize(
    ("code", "direction"),
    [("woodlands", "SG_TO_MY"), ("WOODLANDS", "sg_to_my"), ("MADEUP", "SG_TO_MY"), ("TUAS", "")],
)
def test_pair_key_refuses_an_unknown_code_or_direction(code: str, direction: str) -> None:
    """P7F-16 (CV7-4): only the four codes and two directions make a key."""
    # Rule (contract CV7-4): the pair key names a known checkpoint and direction.
    with pytest.raises(ValueError):
        forecast_rules.pair_key(code, direction)


@pytest.mark.parametrize(
    "key",
    ["WOODLANDS", "WOODLANDS/SG_TO_MY/x", "WOODLANDS-SG_TO_MY", "MADEUP/SG_TO_MY", "TUAS/UP", ""],
)
def test_split_pair_key_refuses_a_bad_key(key: str) -> None:
    """P7F-16 (4.2): ValueError for a bad key."""
    # Rule (contract 4.2): split_pair_key raises ValueError for a bad key.
    with pytest.raises(ValueError):
        forecast_rules.split_pair_key(key)


# ---------------------------------------------------------------------
# P7F-17: notice_for
# ---------------------------------------------------------------------
def test_notice_for_gives_the_two_pipeline_test_notices_and_none_in_real_mode() -> None:
    """P7F-17 (FR-9): demo and test give their notices; real gives None."""
    # Rule (contract FR-9): the two notices, None for real.
    notices = tuple(forecast_rules.notice_for(mode) for mode in ("demo", "test", "real"))

    assert notices == (
        "PIPELINE TEST ON SYNTHETIC DATA - not a result",
        "PIPELINE TEST ON MADE-UP DATA - not a result",
        None,
    )
    assert dict(forecast_rules.PIPELINE_TEST_NOTICES) == {
        "demo": notices[0],
        "test": notices[1],
    }


def test_the_demo_notice_equals_the_phase_6_demo_notice() -> None:
    """P7F-17 (FR-9): the demo notice equals app.dataset.build.DEMO_NOTICE."""
    # Rule (contract FR-9): a test compares the demo notice with DEMO_NOTICE.
    notice = forecast_rules.notice_for("demo")

    assert notice == DEMO_NOTICE


@pytest.mark.parametrize("mode", ["production", "REAL", "", "development"])
def test_notice_for_refuses_another_word(mode: str) -> None:
    """P7F-17 (FR-9): another word is a ValueError."""
    # Rule (contract FR-9): another word ValueError.
    with pytest.raises(ValueError):
        forecast_rules.notice_for(mode)
