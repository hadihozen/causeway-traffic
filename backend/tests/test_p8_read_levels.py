"""Tests of app.ml.read_levels (Phase 8 contract 4.3, LV-1 to LV-7). No database.

What is checked:
- P8F-20: serving_rule: None on a data-source mismatch, config None for a missing,
  non-object or invalid thresholds block, detection_text None for a non-object (LV-2);
- P8F-21: serving_level: every reason in order, one case each (LV-6);
- P8F-22: the score is the mean of the region scores (score_of) and the class at the
  three boundaries (LV-6 steps 5 to 7);
- P8F-23: which rows are like training (LV-5), like_training_detector_ids and
  kept_index (LV-7);
- P8F-24: trained_keys_by_pair and current_keys (LV-4);
- P8F-25: a Phase 7 shaped thresholds block is read by scoring.parse_scoring (LV-2).

Every forecaster block, region, row and detection setting here is a MADE-UP test
input in memory (names start with madeup); nothing is a project result.
"""

from typing import Any

import pytest

from app.ml import read_levels, scoring
from app.ml.read_levels import LevelRow, RegionKey, ServingLevelRule
from tests.planner_fixtures import P8_DETECTION, P8_THRESHOLDS, forecaster_hyperparameters, score_of

KEY_A = "2701/madeup_p8_a"
KEY_B = "2702/madeup_p8_b"
REFERENCES = {KEY_A: (20.0, 0.5), KEY_B: (10.0, 0.25)}
THRESHOLDS = {("WOODLANDS", "SG_TO_MY"): P8_THRESHOLDS}
BOTH = frozenset({KEY_A, KEY_B})


def rule_of(
    hyperparameters: Any = None,
    *,
    training_data_source: str = "real",
    data_source: str = "real",
) -> ServingLevelRule | None:
    """read_levels.serving_rule of a MADE-UP random_forest row with id 8."""
    if hyperparameters is None:
        hyperparameters = forecaster_hyperparameters(references=REFERENCES, thresholds=THRESHOLDS)
    return read_levels.serving_rule(
        model_version_id=8,
        model_type="random_forest",
        version="madeup-p8-rf-8",
        training_data_source=training_data_source,
        hyperparameters=hyperparameters,
        data_source=data_source,
    )


def good_rule(**block: Any) -> ServingLevelRule:
    """A usable MADE-UP serving rule (the block's arguments may be changed)."""
    values: dict[str, Any] = {"references": REFERENCES, "thresholds": THRESHOLDS}
    values.update(block)
    rule = rule_of(forecaster_hyperparameters(**values))
    assert rule is not None
    return rule


def row(key: str, *, total: int = 10, density: float = 0.3, spacing: float | None = 0.2,
        like: bool = True) -> LevelRow:  # fmt: skip
    """One MADE-UP kept row of one region."""
    return LevelRow(
        region_key=key,
        total_vehicle_count=total,
        vehicle_density=density,
        median_spacing=spacing,
        like_training=like,
    )


def level(
    rows: list[LevelRow],
    rule: ServingLevelRule,
    *,
    expected: frozenset[str] = BOTH,
    trained: frozenset[str] = BOTH,
    code: str = "WOODLANDS",
    direction: str = "SG_TO_MY",
) -> read_levels.ReadLevel:
    """read_levels.serving_level with the usual made-up arguments."""
    return read_levels.serving_level(
        rows,
        expected_keys=expected,
        trained_keys=trained,
        rule=rule,
        location_code=code,
        direction=direction,
    )


# ---------------------------------------------------------------------
# P8F-20 and P8F-25: the serving rule
# ---------------------------------------------------------------------
def test_p8f20_the_constants_of_section_4_3() -> None:
    """P8F-20 (4.3): the rule names, the reasons in order and the frame size."""
    # Rule (contract 4.3): the fixed values every owner imports.
    values = (
        read_levels.RULE_SERVING,
        read_levels.RULE_PROVISIONAL,
        read_levels.RULE_NONE,
        read_levels.SERVING_REASONS,
        read_levels.EXPECTED_FRAME_SIZE,
    )

    assert values == (
        "serving_forecaster",
        "provisional_detector",
        "no_serving_forecaster",
        (
            "incomplete",
            "thresholds_invalid",
            "regions_changed",
            "rows_not_like_training",
            "no_thresholds",
        ),
        (1920, 1080),
    )


@pytest.mark.parametrize(
    ("training_data_source", "data_source"), [("synthetic", "real"), ("real", "synthetic")]
)
def test_p8f20_a_serving_row_of_another_data_source_gives_no_rule(
    training_data_source: str, data_source: str
) -> None:
    """P8F-20 (LV-2): training_data_source != stamp -> None (no level from that row)."""
    # Rule (contract LV-2): the services.predictions._serving_model precedent.
    rule = rule_of(training_data_source=training_data_source, data_source=data_source)

    assert rule is None


def test_p8f20_a_good_block_gives_the_config_the_detection_text_and_the_label() -> None:
    """P8F-20 (LV-2): config parsed, detection_text the canonical text, label type/version."""
    # Rule (contract LV-2): the rule of a readable serving row.
    rule = rule_of()

    assert rule is not None
    assert rule.model_version_id == 8
    assert rule.training_data_source == "real"
    assert rule.label == "random_forest/madeup-p8-rf-8"
    assert rule.config is not None
    assert set(rule.config.references) == BOTH
    assert rule.detection_text == '{"conf": 0.25, "imgsz": 1280, "model": "madeup-p8-detector"}'


@pytest.mark.parametrize(
    "thresholds",
    [
        "missing",
        "not an object",
        ["a", "list"],
        {"class_threshold_status": []},
        {"scoring": {"weights": {"density": 1.0}}},
        {"scoring": "text"},
    ],
)
def test_p8f20_an_unreadable_thresholds_block_gives_config_none(thresholds: Any) -> None:
    """P8F-20 (LV-2): missing, not an object, no "scoring" key, or invalid -> config None."""
    hyperparameters = forecaster_hyperparameters(references=REFERENCES, thresholds=THRESHOLDS)
    if thresholds == "missing":
        del hyperparameters["thresholds"]
    else:
        hyperparameters["thresholds"] = thresholds

    # Rule (contract LV-2): config None when the block cannot be read; the rule still exists.
    rule = rule_of(hyperparameters)

    assert rule is not None
    assert rule.config is None
    assert rule.detection_text is not None


@pytest.mark.parametrize("hyperparameters", [None, "text", ["list"]])
def test_p8f20_hyperparameters_that_are_not_an_object_give_neither_config_nor_detection(
    hyperparameters: Any,
) -> None:
    """P8F-20 (LV-2): a serving row with hyperparameters that are not an object."""
    # Rule (contract LV-2): config None and detection_text None.
    rule = read_levels.serving_rule(
        model_version_id=8,
        model_type="lstm",
        version="madeup-p8-lstm-8",
        training_data_source="real",
        hyperparameters=hyperparameters,
        data_source="real",
    )

    assert rule is not None
    assert (rule.config, rule.detection_text) == (None, None)
    assert rule.label == "lstm/madeup-p8-lstm-8"


@pytest.mark.parametrize("detection", [None, "text", ["model", "imgsz"], 3])
def test_p8f20_a_detection_value_that_is_not_an_object_gives_detection_text_none(
    detection: Any,
) -> None:
    """P8F-20 (LV-2): detection_text None when hyperparameters["detection"] is not an object."""
    hyperparameters = forecaster_hyperparameters(references=REFERENCES, thresholds=THRESHOLDS)
    hyperparameters["detection"] = detection

    # Rule (contract LV-2): detection_text = canonical text only for an object.
    rule = rule_of(hyperparameters)

    assert rule is not None
    assert rule.detection_text is None
    assert rule.config is not None


def test_p8f25_a_phase7_shaped_thresholds_block_is_read_by_parse_scoring() -> None:
    """P8F-25 (LV-2, LV-3): {"scoring", "class_threshold_status", "saturation"} parses."""
    hyperparameters = forecaster_hyperparameters(references=REFERENCES, thresholds=THRESHOLDS)

    # Rule (contract LV-2): scoring.parse_scoring is reused unchanged on hyperparameters.thresholds.
    config = scoring.parse_scoring(hyperparameters["thresholds"])

    assert config is not None
    assert config.references[KEY_A] == scoring.RegionReference(n_ref=20.0, g_ref=0.5)
    assert config.references[KEY_B] == scoring.RegionReference(n_ref=10.0, g_ref=0.25)
    assert scoring.thresholds_for(config, "WOODLANDS", "SG_TO_MY") == P8_THRESHOLDS
    assert scoring.thresholds_for(config, "WOODLANDS", "MY_TO_SG") is None
    assert scoring.thresholds_for(config, "TUAS", "SG_TO_MY") is None
    assert rule_of(hyperparameters) is not None


# ---------------------------------------------------------------------
# P8F-21 and P8F-22: the level of one bucket
# ---------------------------------------------------------------------
def test_p8f21_incomplete_when_the_rows_are_not_the_expected_regions() -> None:
    """P8F-21 (LV-6 case 1): a missing region, an extra region or no expected key -> incomplete."""
    rule = good_rule()

    # Rule (contract LV-6): case 1, "incomplete" with no score.
    missing = level([row(KEY_A)], rule)
    extra = level([row(KEY_A), row(KEY_B), row("2704/madeup_p8_c")], rule)
    nothing_expected = level([], rule, expected=frozenset(), trained=frozenset())

    for answer in (missing, extra, nothing_expected):
        assert answer == read_levels.ReadLevel(
            level=None, reason="incomplete", score=None, thresholds_version=None
        )


def test_p8f21_thresholds_invalid_when_the_config_is_unreadable() -> None:
    """P8F-21 (LV-6 case 2): config None -> "thresholds_invalid", before regions_changed."""
    hyperparameters = forecaster_hyperparameters(references=REFERENCES, thresholds=THRESHOLDS)
    hyperparameters["thresholds"] = {"scoring": "text"}
    rule = rule_of(hyperparameters)
    assert rule is not None

    # Rule (contract LV-6): case 2 comes before case 3.
    answer = level([row(KEY_A), row(KEY_B)], rule, trained=frozenset({KEY_A}))

    assert answer.reason == "thresholds_invalid"
    assert answer.score is None
    assert answer.level is None


def test_p8f21_regions_changed_when_the_regions_are_not_the_trained_ones() -> None:
    """P8F-21 (LV-6 case 3): expected keys != trained keys -> "regions_changed", before case 4."""
    rule = good_rule()

    # Rule (contract LV-6): case 3, also when a row is not like training (case 4 comes later).
    answer = level(
        [row(KEY_A), row(KEY_B, like=False)], rule, trained=frozenset({KEY_A, "2704/old"})
    )

    assert answer == read_levels.ReadLevel(
        level=None, reason="regions_changed", score=None, thresholds_version=None
    )


def test_p8f21_rows_not_like_training() -> None:
    """P8F-21 (LV-6 case 4): any row not like training -> "rows_not_like_training", no score."""
    rule = good_rule()

    # Rule (contract LV-6): case 4.
    answer = level([row(KEY_A), row(KEY_B, like=False)], rule)

    assert answer == read_levels.ReadLevel(
        level=None, reason="rows_not_like_training", score=None, thresholds_version=None
    )


def test_p8f21_no_thresholds_for_the_pair_keeps_the_score() -> None:
    """P8F-21 (LV-6 case 6): no thresholds for TUAS SG_TO_MY -> "no_thresholds" with the score."""
    rule = good_rule()
    expected_score = (
        score_of(total=10, density=0.3, spacing=0.2, n_ref=20.0, g_ref=0.5)
        + score_of(total=10, density=0.3, spacing=0.2, n_ref=10.0, g_ref=0.25)
    ) / 2

    # Rule (contract LV-6): case 6, the score is given.
    answer = level([row(KEY_A), row(KEY_B)], rule, code="TUAS")

    assert answer.reason == "no_thresholds"
    assert answer.level is None
    assert answer.thresholds_version is None
    assert answer.score == pytest.approx(expected_score, abs=1e-9)


def test_p8f21_unordered_thresholds_are_invalid_and_keep_the_score() -> None:
    """P8F-21 (LV-6 case 6): thresholds (40, 20, 60) -> "thresholds_invalid" with the score."""
    rule = good_rule(thresholds={("WOODLANDS", "SG_TO_MY"): (40.0, 20.0, 60.0)})

    # Rule (contract LV-6): thresholds not strictly increasing.
    answer = level([row(KEY_A), row(KEY_B)], rule)

    assert answer.reason == "thresholds_invalid"
    assert answer.level is None
    assert answer.score is not None


def test_p8f22_the_score_is_the_mean_of_the_recomputed_region_scores() -> None:
    """P8F-22 (LV-6 step 5): the mean of score_of over two regions, the stored score unused."""
    rows = [row(KEY_A, total=12, density=0.4, spacing=None), row(KEY_B, total=4, density=0.1)]
    by_hand = (
        score_of(total=12, density=0.4, spacing=None, n_ref=20.0, g_ref=0.5)
        + score_of(total=4, density=0.1, spacing=0.2, n_ref=10.0, g_ref=0.25)
    ) / 2

    # Rule (contract LV-6): score = fsum(region scores) / count, classified with the thresholds.
    answer = level(rows, good_rule())

    assert answer.score == pytest.approx(by_hand, abs=1e-9)
    assert by_hand == pytest.approx((100 * (0.4 + 0.6 + 0.0) / 3 + 100 * (0.1 + 0.4 + 0.2) / 3) / 2)
    assert answer.level == scoring.classify_score(by_hand, P8_THRESHOLDS)
    assert answer.level == "MODERATE"
    assert answer.reason is None
    assert answer.thresholds_version == "random_forest/madeup-p8-rf-8"


@pytest.mark.parametrize(
    ("density", "expected"),
    [(0.2, "LOW"), (0.20000001, "MODERATE"), (0.4, "MODERATE"), (0.6, "HIGH"), (0.601, "SEVERE")],
)
def test_p8f22_a_score_equal_to_a_threshold_belongs_to_the_lower_class(
    density: float, expected: str
) -> None:
    """P8F-22 (LV-6 step 7): 20.0 LOW, 20.000001 MODERATE, 60.0 HIGH, 60.1 SEVERE."""
    # A made-up density-only weighting makes the score exactly 100 * density.
    rule = good_rule(
        references={KEY_A: (20.0, 0.5)}, weights={"density": 1.0, "count": 0.0, "spacing": 0.0}
    )
    one = frozenset({KEY_A})

    # Rule (contract LV-6): scoring.classify_score; a threshold belongs to the lower class.
    answer = level([row(KEY_A, total=0, density=density, spacing=None)], rule, expected=one,
                   trained=one)  # fmt: skip

    assert answer.score == pytest.approx(100 * density, abs=1e-9)
    assert answer.level == expected


@pytest.mark.parametrize(
    ("total", "density", "spacing"),
    [(0, 0.0, None), (12, 0.4, None), (4, 0.1, 0.2), (40, 1.0, 0.0), (7, 0.55, 0.9)],
)
def test_p8f22_the_hand_formula_score_of_equals_scoring_region_score(
    total: int, density: float, spacing: float | None
) -> None:
    """P8F-22 (LV-6 step 5): the test helper score_of is the same ml_plan 3 formula."""
    config = good_rule().config
    assert config is not None

    # Rule (contract LV-6): scoring.region_score with the serving row's references.
    value = scoring.region_score(
        config, KEY_B, total_vehicle_count=total, vehicle_density=density, median_spacing=spacing
    )

    assert value == pytest.approx(
        score_of(total=total, density=density, spacing=spacing, n_ref=10.0, g_ref=0.25),
        abs=1e-9,
    )


# ---------------------------------------------------------------------
# P8F-23: rows like training, the preferred detector versions, the kept row
# ---------------------------------------------------------------------
def test_p8f23_which_rows_are_like_training() -> None:
    """P8F-23 (LV-5): synthetic always; real only 1920 x 1080 with equal detection settings."""
    rule = good_rule()
    same = {"detection": dict(P8_DETECTION), "features": {"madeup": True}}
    other = {"detection": {**P8_DETECTION, "conf": 0.4}}

    def like(source: str, width: Any, height: Any, detector: Any, the_rule=rule) -> bool:
        return read_levels.row_like_training(
            data_source=source,
            image_width=width,
            image_height=height,
            detector_hyperparameters=detector,
            rule=the_rule,
        )

    no_detection_rule = good_rule(detection=None)

    # Rule (contract LV-5): the builder's row rules.
    assert like("synthetic", None, None, None) is True
    assert like("real", 1920, 1080, same) is True
    assert like("real", 1280, 720, same) is False
    assert like("real", None, None, same) is False
    assert like("real", 1920, 1080, other) is False
    assert like("real", 1920, 1080, None) is False
    assert like("real", 1920, 1080, {}) is False
    assert like("real", 1920, 1080, same, no_detection_rule) is False
    assert like("synthetic", None, None, None, no_detection_rule) is True
    with pytest.raises(ValueError):
        like("madeup", 1920, 1080, same)


def test_p8f23_like_training_detector_ids_keeps_the_versions_with_equal_settings() -> None:
    """P8F-23 (LV-7): two versions with equal settings both kept; others and None left out."""
    rule = good_rule()
    detectors: dict[int, Any] = {
        11: {"detection": dict(P8_DETECTION)},
        12: {"detection": {"imgsz": 1280, "conf": 0.25, "model": "madeup-p8-detector"}},
        13: {"detection": {**P8_DETECTION, "imgsz": 640}},
        14: None,
        15: {},
    }

    # Rule (contract LV-7): the ids whose detection settings equal the training settings.
    ids = read_levels.like_training_detector_ids(rule, detectors)
    none_ids = read_levels.like_training_detector_ids(good_rule(detection=None), detectors)

    assert ids == frozenset({11, 12})
    assert none_ids == frozenset()


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ([True, False], 0),
        ([False, True, False], 1),
        ([False, False], 1),
        ([True], 0),
        ([True, True, False], 1),
    ],
)
def test_p8f23_kept_index_is_the_last_like_training_row_else_the_last_row(
    flags: list[bool], expected: int
) -> None:
    """P8F-23 (LV-7): the LAST True, else the last index."""
    # Rule (contract LV-7): kept_index of one region's rows of one bucket.
    assert read_levels.kept_index(flags) == expected


def test_p8f23_kept_index_of_no_rows_is_refused() -> None:
    """P8F-23 (LV-7): an empty list is a ValueError."""
    # Rule (contract LV-7): ValueError on an empty list.
    with pytest.raises(ValueError):
        read_levels.kept_index([])


def test_p8f23_canonical_detection_sorts_the_keys() -> None:
    """P8F-23 (LV-2, LV-5): json.dumps(detection, sort_keys=True); key order does not matter."""
    # Rule (contract LV-2): canonical_detection is json.dumps with sorted keys.
    first = read_levels.canonical_detection({"b": 1, "a": [2, 3]})
    second = read_levels.canonical_detection({"a": [2, 3], "b": 1})

    assert first == second == '{"a": [2, 3], "b": 1}'


# ---------------------------------------------------------------------
# P8F-24: trained keys and current keys
# ---------------------------------------------------------------------
REGIONS = [
    RegionKey(1, 1, "SG_TO_MY", KEY_A, is_confirmed=True, is_active=True),
    # Deactivated after training: its key still counts as trained.
    RegionKey(2, 1, "SG_TO_MY", KEY_B, is_confirmed=True, is_active=False),
    # Its replacement (a "_v2" region) was confirmed after training: no reference key.
    RegionKey(3, 1, "SG_TO_MY", "2702/madeup_p8_b_v2", is_confirmed=True, is_active=True),
    # Unconfirmed and active.
    RegionKey(4, 1, "SG_TO_MY", "2704/madeup_p8_unconfirmed", is_confirmed=False, is_active=True),
    # Another pair with a reference key.
    RegionKey(5, 2, "MY_TO_SG", "4703/madeup_p8_t", is_confirmed=True, is_active=True),
]


def test_p8f24_trained_keys_map_every_region_with_a_reference_key_to_its_pair() -> None:
    """P8F-24 (LV-4): an INACTIVE region's key counts; keys without a reference do not."""
    rule = good_rule(references={**REFERENCES, "4703/madeup_p8_t": (15.0, 0.3)})

    # Rule (contract LV-4): any status, active or not, confirmed or not.
    trained = read_levels.trained_keys_by_pair(rule, REGIONS)

    assert trained == {
        (1, "SG_TO_MY"): frozenset({KEY_A, KEY_B}),
        (2, "MY_TO_SG"): frozenset({"4703/madeup_p8_t"}),
    }


def test_p8f24_trained_keys_are_empty_without_a_config() -> None:
    """P8F-24 (LV-4): {} when the rule's config is None."""
    hyperparameters = forecaster_hyperparameters(references=REFERENCES)
    hyperparameters["thresholds"] = "not an object"
    rule = rule_of(hyperparameters)
    assert rule is not None

    # Rule (contract LV-4): {} when config is None.
    assert read_levels.trained_keys_by_pair(rule, REGIONS) == {}


def test_p8f24_current_keys_are_the_confirmed_active_regions_of_the_pair() -> None:
    """P8F-24 (LV-4): only confirmed AND active regions of that location and direction."""
    # Rule (contract LV-4): current_keys of one pair.
    keys = read_levels.current_keys(REGIONS, location_id=1, direction="SG_TO_MY")

    assert keys == frozenset({KEY_A, "2702/madeup_p8_b_v2"})
    assert read_levels.current_keys(REGIONS, location_id=1, direction="MY_TO_SG") == frozenset()
    assert read_levels.current_keys(REGIONS, location_id=2, direction="MY_TO_SG") == frozenset(
        {"4703/madeup_p8_t"}
    )


def test_p8f24_a_replaced_region_makes_the_bucket_regions_changed() -> None:
    """P8F-24 (LV-4, LV-6 case 3): current keys {A, B_v2} against trained {A, B}."""
    rule = good_rule()
    trained = read_levels.trained_keys_by_pair(rule, REGIONS)[(1, "SG_TO_MY")]
    expected = read_levels.current_keys(REGIONS, location_id=1, direction="SG_TO_MY")

    # Rule (contract LV-6): the confirmed regions are not the ones the forecaster was trained with.
    answer = level(
        [row(KEY_A), row("2702/madeup_p8_b_v2")], rule, expected=expected, trained=trained
    )

    assert answer.reason == "regions_changed"
    assert answer.score is None
