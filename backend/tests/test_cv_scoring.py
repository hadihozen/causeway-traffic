"""Tests of the congestion score, the level and the combination of region rows
(contract section 4.4: SCORE-1 to SCORE-3, LEVEL-1, LEVEL-2, COMB-1 to COMB-3, FEAT-10).

Every scoring block, reference value, threshold and region row in this file is
MADE-UP test input (named madeup_... / MADEUP_...). No reference period exists
in the project yet, so no real value could be used: these only check the
arithmetic of the contract. The score is a proxy for congestion, never a
waiting time. No database is used.
"""

import copy
import dataclasses
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.ml import scoring
from app.ml.scoring import (
    Combined,
    RegionReference,
    RegionRow,
    ScoreWeights,
    ScoringFormatError,
)

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# Made-up test input: a complete, valid scoring block (SCORE-1).
MADEUP_SCORING: dict[str, Any] = {
    "weights": {"density": 0.5, "count": 0.25, "spacing": 0.25},
    "references": {"2701/madeup_region": {"n_ref": 20, "g_ref": 0.1}},
    "provisional_thresholds": {"WOODLANDS": {"SG_TO_MY": [10, 30, 60]}},
    "reference_period": {"start": "2026-10-01T00:00:00+08:00", "end": "2026-10-28T23:59:59+08:00"},
}

# Made-up test input: equal weights (1/3 each).
MADEUP_EQUAL_WEIGHTS: ScoreWeights = ScoreWeights(density=1 / 3, count=1 / 3, spacing=1 / 3)
MADEUP_REFERENCE: RegionReference = RegionReference(n_ref=20.0, g_ref=0.1)
MADEUP_T0: datetime = datetime(2026, 11, 15, 4, 0, tzinfo=UTC)


def madeup_hyperparameters(**scoring_changes: Any) -> dict[str, Any]:
    """Made-up hyperparameters with a scoring block; changes replace top-level scoring keys."""
    block = copy.deepcopy(MADEUP_SCORING)
    for key, value in scoring_changes.items():
        if value is _DROP:
            block.pop(key)
        else:
            block[key] = value
    return {"detection": {}, "scoring": block}


_DROP = object()


def madeup_row(region_id: int, **changes: Any) -> RegionRow:
    """A made-up stored row of one region at MADEUP_T0."""
    values: dict[str, Any] = {
        "region_id": region_id,
        "observed_at": MADEUP_T0,
        "car_count": 1,
        "motorcycle_count": 0,
        "bus_count": 0,
        "heavy_vehicle_count": 0,
        "vehicle_density": 0.1,
        "median_spacing": None,
        "is_saturated": False,
        "congestion_score": None,
        "mean_detection_confidence": None,
        "detector_model_version_id": 1,
    }
    values.update(changes)
    return RegionRow(**values)


# ---------------------------------------------------------------------
# T-F-25: parse_scoring (SCORE-1)
# ---------------------------------------------------------------------
def test_no_scoring_key_gives_none() -> None:
    """T-F-25 (SCORE-1): every Phase 5 version has no "scoring" key -> None."""
    assert scoring.parse_scoring({"detection": {}, "features": {}, "selection": {}}) is None
    assert scoring.parse_scoring({}) is None


def test_a_valid_made_up_block_parses() -> None:
    """T-F-25 (SCORE-1): weights, references by region key, thresholds per checkpoint."""
    config = scoring.parse_scoring(madeup_hyperparameters())

    assert config is not None
    assert config.weights == ScoreWeights(density=0.5, count=0.25, spacing=0.25)
    assert dict(config.references) == {"2701/madeup_region": RegionReference(20.0, 0.1)}
    assert scoring.thresholds_for(config, "WOODLANDS", "SG_TO_MY") == (10.0, 30.0, 60.0)
    assert scoring.thresholds_for(config, "WOODLANDS", "MY_TO_SG") is None
    assert scoring.thresholds_for(config, "TUAS", "SG_TO_MY") is None
    assert scoring.thresholds_for(None, "WOODLANDS", "SG_TO_MY") is None


@pytest.mark.parametrize(
    "key", ["weights", "references", "provisional_thresholds", "reference_period"]
)
def test_a_missing_key_is_refused(key: str) -> None:
    """T-F-25 (SCORE-1): each of the four keys is required."""
    with pytest.raises(ScoringFormatError):
        scoring.parse_scoring(madeup_hyperparameters(**{key: _DROP}))


def test_an_extra_key_is_refused() -> None:
    """T-F-25 (SCORE-1): exactly the four keys."""
    with pytest.raises(ScoringFormatError):
        scoring.parse_scoring(madeup_hyperparameters(levels=[1, 2, 3]))


@pytest.mark.parametrize(
    "madeup_reference",
    [
        {"n_ref": 0, "g_ref": 0.1},
        {"n_ref": -1, "g_ref": 0.1},
        {"n_ref": 20, "g_ref": 0},
        {"n_ref": 20},
        {"n_ref": True, "g_ref": 0.1},
    ],
    ids=["n-ref-0", "n-ref-negative", "g-ref-0", "g-ref-missing", "n-ref-bool"],
)
def test_a_reference_that_is_not_positive_is_refused(madeup_reference: dict[str, Any]) -> None:
    """T-F-25 (SCORE-1): n_ref > 0 and g_ref > 0, both numbers."""
    with pytest.raises(ScoringFormatError):
        scoring.parse_scoring(
            madeup_hyperparameters(references={"2701/madeup_region": madeup_reference})
        )


@pytest.mark.parametrize(
    "madeup_weights",
    [
        {"density": 0.5, "count": 0.5, "spacing": 0.5},
        {"density": 0.3, "count": 0.3, "spacing": 0.3},
        {"density": 1.5, "count": -0.25, "spacing": -0.25},
    ],
    ids=["sum-1.5", "sum-0.9", "negative"],
)
def test_weights_that_do_not_sum_to_one_are_refused(madeup_weights: dict[str, float]) -> None:
    """T-F-25 (SCORE-1, section 4.4): the three weights are >= 0 and sum to 1."""
    with pytest.raises(ScoringFormatError):
        scoring.parse_scoring(madeup_hyperparameters(weights=madeup_weights))


def test_unordered_thresholds_are_not_refused_by_the_parser() -> None:
    """T-F-25 (SCORE-1): the order of the thresholds is checked by LEVEL-1/2, not here."""
    config = scoring.parse_scoring(
        madeup_hyperparameters(provisional_thresholds={"WOODLANDS": {"SG_TO_MY": [60, 30, 10]}})
    )

    assert config is not None
    assert scoring.thresholds_for(config, "WOODLANDS", "SG_TO_MY") == (60.0, 30.0, 10.0)


def test_a_reference_period_without_an_offset_is_refused() -> None:
    """T-F-25 (SCORE-1): "start" and "end" are ISO 8601 with an offset."""
    with pytest.raises(ScoringFormatError):
        scoring.parse_scoring(
            madeup_hyperparameters(
                reference_period={"start": "2026-10-01T00:00:00", "end": "2026-10-28T00:00:00Z"}
            )
        )


def test_scoring_format_error_is_a_value_error() -> None:
    """T-F-25 (section 4.4): ScoringFormatError is a ValueError."""
    assert issubclass(ScoringFormatError, ValueError)


# ---------------------------------------------------------------------
# T-F-26: the score (SCORE-2)
# ---------------------------------------------------------------------
def test_the_score_of_the_hand_computed_example() -> None:
    """T-F-26 (SCORE-2): o = 0.3, q = min(1, 10/20) = 0.5, s = 1 - min(1, 0.05/0.1) = 0.5;
    equal weights -> 100 * (0.3 + 0.5 + 0.5) / 3 = 43.333..."""
    # Rule (contract SCORE-2): ml_plan section 3 exactly, not rounded.
    score = scoring.congestion_score(
        total_vehicle_count=10,
        vehicle_density=0.3,
        median_spacing=0.05,
        reference=MADEUP_REFERENCE,
        weights=MADEUP_EQUAL_WEIGHTS,
    )

    assert score == pytest.approx(100 * (0.3 + 0.5 + 0.5) / 3, abs=1e-9)
    assert type(score) is float


def test_no_spacing_counts_as_s_equal_zero() -> None:
    """T-F-26 (SCORE-2): spacing None -> s = 0 -> 100 * (0.3 + 0.5 + 0) / 3 = 26.666..."""
    score = scoring.congestion_score(
        total_vehicle_count=10,
        vehicle_density=0.3,
        median_spacing=None,
        reference=MADEUP_REFERENCE,
        weights=MADEUP_EQUAL_WEIGHTS,
    )

    assert score == pytest.approx(100 * 0.8 / 3, abs=1e-9)


def test_count_and_spacing_parts_are_capped_at_one() -> None:
    """T-F-26 (SCORE-2): total 40 > n_ref -> q = 1; spacing 0.3 > g_ref -> s = 0."""
    score = scoring.congestion_score(
        total_vehicle_count=40,
        vehicle_density=0.0,
        median_spacing=0.3,
        reference=MADEUP_REFERENCE,
        weights=MADEUP_EQUAL_WEIGHTS,
    )

    assert score == pytest.approx(100 / 3, abs=1e-9)


def test_the_score_is_clipped_to_0_and_100() -> None:
    """T-F-26 (SCORE-2): made-up weights that sum to 3 give 300 -> 100; a made-up negative
    density with weight 1 gives -50 -> 0."""
    madeup_heavy_weights = ScoreWeights(density=1.0, count=1.0, spacing=1.0)
    madeup_density_only = ScoreWeights(density=1.0, count=0.0, spacing=0.0)

    high = scoring.congestion_score(
        total_vehicle_count=20,
        vehicle_density=1.0,
        median_spacing=0.0,
        reference=MADEUP_REFERENCE,
        weights=madeup_heavy_weights,
    )
    low = scoring.congestion_score(
        total_vehicle_count=0,
        vehicle_density=-0.5,
        median_spacing=None,
        reference=MADEUP_REFERENCE,
        weights=madeup_density_only,
    )

    assert high == 100.0
    assert low == 0.0


# ---------------------------------------------------------------------
# T-F-27: region_score (SCORE-3)
# ---------------------------------------------------------------------
def test_region_score_is_none_without_a_config() -> None:
    """T-F-27 (SCORE-3): no scoring block -> NULL score on every row."""
    # Rule (contract SCORE-3): no references, no score.
    assert (
        scoring.region_score(
            None,
            "2701/madeup_region",
            total_vehicle_count=5,
            vehicle_density=0.2,
            median_spacing=0.1,
        )
        is None
    )


def test_region_score_is_none_for_a_region_without_references() -> None:
    """T-F-27 (SCORE-3): a key that has no references -> None."""
    config = scoring.parse_scoring(madeup_hyperparameters())

    assert (
        scoring.region_score(
            config,
            "2701/other_region",
            total_vehicle_count=5,
            vehicle_density=0.2,
            median_spacing=0.1,
        )
        is None
    )


def test_region_score_uses_the_references_of_its_key() -> None:
    """T-F-27 (SCORE-2, SCORE-3): weights 0.5/0.25/0.25, n_ref 20, g_ref 0.1:
    density 0.2, total 5 (q 0.25), spacing 0.05 (s 0.5) -> 100 * (0.1 + 0.0625 + 0.125)."""
    config = scoring.parse_scoring(madeup_hyperparameters())

    score = scoring.region_score(
        config,
        "2701/madeup_region",
        total_vehicle_count=5,
        vehicle_density=0.2,
        median_spacing=0.05,
    )

    assert score == pytest.approx(28.75, abs=1e-9)


# ---------------------------------------------------------------------
# T-F-28: classify_score (LEVEL-1)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("score", "level"),
    [
        (0.0, "LOW"),
        (10.0, "LOW"),
        (10.0 + 1e-9, "MODERATE"),
        (20.0, "MODERATE"),
        (20.5, "HIGH"),
        (30.0, "HIGH"),
        (30.0001, "SEVERE"),
        (100.0, "SEVERE"),
    ],
)
def test_the_boundaries_are_inclusive(score: float, level: str) -> None:
    """T-F-28 (LEVEL-1): score <= t1 -> LOW, <= t2 -> MODERATE, <= t3 -> HIGH, else SEVERE."""
    # Rule (contract LEVEL-1): "up to the 50th percentile" includes the threshold.
    assert scoring.classify_score(score, (10.0, 20.0, 30.0)) == level


@pytest.mark.parametrize(
    "madeup_thresholds",
    [(10, 10, 20), (10, 20), (20, 10, 30), (10, 20, 30, 40), (10, float("nan"), 30)],
    ids=["equal", "two-values", "decreasing", "four-values", "nan"],
)
def test_thresholds_that_are_not_three_increasing_numbers_are_refused(
    madeup_thresholds: tuple[float, ...],
) -> None:
    """T-F-28 (LEVEL-1): exactly three finite numbers with t1 < t2 < t3."""
    with pytest.raises(ValueError):
        scoring.classify_score(5.0, madeup_thresholds)


def test_the_four_levels_are_the_vocabulary() -> None:
    """T-F-28 (section 4.4): the four level names."""
    assert scoring.CONGESTION_LEVELS == ("LOW", "MODERATE", "HIGH", "SEVERE")


# ---------------------------------------------------------------------
# T-F-29: level_for (LEVEL-2)
# ---------------------------------------------------------------------
MADEUP_COMPLETE: Combined = Combined(
    expected=2,
    reporting=2,
    complete=True,
    car_count=3,
    motorcycle_count=0,
    bus_count=0,
    heavy_vehicle_count=1,
    total_vehicle_count=4,
    vehicle_density=0.2,
    median_spacing=0.1,
    saturated_fraction=0.0,
    any_saturated=False,
    mean_detection_confidence=0.7,
    congestion_score=25.0,
    detector_model_version_id=1,
    mixed_detector_versions=False,
    observed_from=MADEUP_T0,
    observed_to=MADEUP_T0,
)


def level(combined: Combined, config: Any = "parsed") -> scoring.LevelResult:
    """level_for at WOODLANDS / SG_TO_MY with the made-up config (or the one given)."""
    if config == "parsed":
        config = scoring.parse_scoring(madeup_hyperparameters())
    return scoring.level_for(combined, config, location_code="WOODLANDS", direction="SG_TO_MY")


def test_incomplete_comes_first() -> None:
    """T-F-29 (LEVEL-2): incomplete, even when mixed and without a score."""
    madeup = dataclasses.replace(
        MADEUP_COMPLETE, complete=False, mixed_detector_versions=True, congestion_score=None
    )

    # Rule (contract LEVEL-2): the FIRST reason that applies.
    assert level(madeup) == scoring.LevelResult(level=None, reason="incomplete")


def test_mixed_detector_versions_comes_second() -> None:
    """T-F-29 (LEVEL-2): complete but mixed (and no score) -> mixed_detector_versions."""
    madeup = dataclasses.replace(
        MADEUP_COMPLETE, mixed_detector_versions=True, congestion_score=None
    )

    assert level(madeup) == scoring.LevelResult(level=None, reason="mixed_detector_versions")


def test_score_not_available_comes_third() -> None:
    """T-F-29 (LEVEL-2): no score -> score_not_available, even without a config."""
    madeup = dataclasses.replace(MADEUP_COMPLETE, congestion_score=None)

    assert level(madeup) == scoring.LevelResult(level=None, reason="score_not_available")
    assert level(madeup, None) == scoring.LevelResult(level=None, reason="score_not_available")


def test_no_thresholds_comes_fourth() -> None:
    """T-F-29 (LEVEL-2): a score but no thresholds (no config, or none for the pair)."""
    assert level(MADEUP_COMPLETE, None) == scoring.LevelResult(level=None, reason="no_thresholds")
    other = scoring.level_for(
        MADEUP_COMPLETE,
        scoring.parse_scoring(madeup_hyperparameters()),
        location_code="TUAS",
        direction="SG_TO_MY",
    )
    assert other == scoring.LevelResult(level=None, reason="no_thresholds")


def test_thresholds_invalid_comes_fifth() -> None:
    """T-F-29 (LEVEL-2): thresholds not strictly increasing -> thresholds_invalid."""
    config = scoring.parse_scoring(
        madeup_hyperparameters(provisional_thresholds={"WOODLANDS": {"SG_TO_MY": [30, 30, 60]}})
    )

    assert level(MADEUP_COMPLETE, config) == scoring.LevelResult(
        level=None, reason="thresholds_invalid"
    )


def test_a_level_is_given_when_every_check_passes() -> None:
    """T-F-29 (LEVEL-1, LEVEL-2): score 25 with thresholds (10, 30, 60) -> MODERATE."""
    assert level(MADEUP_COMPLETE) == scoring.LevelResult(level="MODERATE", reason=None)


# ---------------------------------------------------------------------
# T-F-30: combine_rows (COMB-1 to COMB-3)
# ---------------------------------------------------------------------
def test_the_latest_row_per_region_wins() -> None:
    """T-F-30 (COMB-1): per region the row with the greatest (observed_at, position)."""
    madeup_rows = [
        madeup_row(1, observed_at=MADEUP_T0 + timedelta(minutes=5), car_count=7),
        madeup_row(1, observed_at=MADEUP_T0, car_count=100),
        madeup_row(2, car_count=2),
        madeup_row(2, car_count=3),  # same time, later position: wins
        madeup_row(99, car_count=1000),  # not expected: ignored
    ]

    combined = scoring.combine_rows(madeup_rows, {1, 2})

    assert combined.complete is True
    assert (combined.expected, combined.reporting) == (2, 2)
    assert combined.car_count == 10
    assert combined.total_vehicle_count == 10
    assert combined.observed_from == MADEUP_T0
    assert combined.observed_to == MADEUP_T0 + timedelta(minutes=5)


def test_a_missing_expected_region_makes_it_incomplete() -> None:
    """T-F-30 (COMB-1, COMB-2): every figure None, but observed_from/to set."""
    madeup_rows = [madeup_row(1, congestion_score=50.0, median_spacing=0.2)]

    combined = scoring.combine_rows(madeup_rows, {1, 2})

    assert combined.complete is False
    assert (combined.expected, combined.reporting) == (2, 1)
    for name in (
        "car_count",
        "motorcycle_count",
        "bus_count",
        "heavy_vehicle_count",
        "total_vehicle_count",
        "vehicle_density",
        "median_spacing",
        "saturated_fraction",
        "any_saturated",
        "mean_detection_confidence",
        "congestion_score",
    ):
        assert getattr(combined, name) is None, name
    assert combined.observed_from == MADEUP_T0
    assert combined.observed_to == MADEUP_T0


def test_no_expected_region_is_never_complete() -> None:
    """T-F-30 (COMB-1): "at least one id is expected"; with no row both times are None."""
    combined = scoring.combine_rows([], set())

    assert combined.complete is False
    assert combined.observed_from is None
    assert combined.observed_to is None
    assert combined.mixed_detector_versions is False
    assert combined.detector_model_version_id is None


def test_figures_of_complete_rows() -> None:
    """T-F-30 (COMB-2): sums, means over rows with a value, saturation fraction."""
    madeup_rows = [
        madeup_row(
            1,
            car_count=2,
            motorcycle_count=1,
            bus_count=0,
            heavy_vehicle_count=1,
            vehicle_density=0.2,
            median_spacing=0.1,
            is_saturated=True,
            congestion_score=40.0,
            mean_detection_confidence=0.6,
        ),
        madeup_row(
            2,
            car_count=1,
            motorcycle_count=0,
            bus_count=1,
            heavy_vehicle_count=0,
            vehicle_density=0.4,
            median_spacing=None,
            is_saturated=False,
            congestion_score=20.0,
            mean_detection_confidence=None,
        ),
    ]

    combined = scoring.combine_rows(madeup_rows, [1, 2])

    assert (combined.car_count, combined.motorcycle_count) == (3, 1)
    assert (combined.bus_count, combined.heavy_vehicle_count) == (1, 1)
    assert combined.total_vehicle_count == 6
    assert combined.vehicle_density == pytest.approx(0.3)
    # Mean over the rows whose spacing is not None: only 0.1.
    assert combined.median_spacing == pytest.approx(0.1)
    assert combined.saturated_fraction == pytest.approx(0.5)
    assert combined.any_saturated is True
    assert combined.mean_detection_confidence == pytest.approx(0.6)
    assert combined.congestion_score == pytest.approx(30.0)
    assert combined.detector_model_version_id == 1
    assert combined.mixed_detector_versions is False


def test_spacing_is_none_when_every_row_has_none() -> None:
    """T-F-30 (COMB-2): median_spacing None when all rows have None."""
    combined = scoring.combine_rows([madeup_row(1), madeup_row(2)], {1, 2})

    assert combined.median_spacing is None
    assert combined.any_saturated is False
    assert combined.saturated_fraction == 0.0


def test_one_row_without_a_score_makes_the_score_none() -> None:
    """T-F-30 (COMB-2): the score is averaged only when EVERY row has one."""
    madeup_rows = [madeup_row(1, congestion_score=40.0), madeup_row(2, congestion_score=None)]

    combined = scoring.combine_rows(madeup_rows, {1, 2})

    assert combined.complete is True
    assert combined.congestion_score is None


def test_two_detector_ids_are_mixed() -> None:
    """T-F-30 (COMB-3): two different detector versions -> mixed, no shared id."""
    madeup_rows = [
        madeup_row(1, detector_model_version_id=1),
        madeup_row(2, detector_model_version_id=2),
    ]

    combined = scoring.combine_rows(madeup_rows, {1, 2})

    assert combined.mixed_detector_versions is True
    assert combined.detector_model_version_id is None
    assert scoring.level_for(
        dataclasses.replace(combined, congestion_score=10.0),
        scoring.parse_scoring(madeup_hyperparameters()),
        location_code="WOODLANDS",
        direction="SG_TO_MY",
    ) == scoring.LevelResult(level=None, reason="mixed_detector_versions")


# ---------------------------------------------------------------------
# T-F-31: type shares (FEAT-10)
# ---------------------------------------------------------------------
def test_type_shares_with_total_zero_are_four_zeros() -> None:
    """T-F-31 (FEAT-10): total 0 -> all four 0.0 (no division by zero)."""
    assert scoring.type_shares(car=0, motorcycle=0, bus=0, heavy_vehicle=0) == {
        "car": 0.0,
        "motorcycle": 0.0,
        "bus": 0.0,
        "heavy_vehicle": 0.0,
    }


def test_type_shares_divide_each_count_by_the_total() -> None:
    """T-F-31 (FEAT-10): 2, 1, 0, 1 of 4 -> 0.5, 0.25, 0.0, 0.25."""
    assert scoring.type_shares(car=2, motorcycle=1, bus=0, heavy_vehicle=1) == {
        "car": 0.5,
        "motorcycle": 0.25,
        "bus": 0.0,
        "heavy_vehicle": 0.25,
    }


# ---------------------------------------------------------------------
# T-F-32: the module is API-safe (CV-API)
# ---------------------------------------------------------------------
_IMPORT_PROBE: str = """
import json
import sys

WATCHED = ("numpy", "cv2", "torch", "PIL")
before = {name for name in WATCHED if name in sys.modules}
import app.ml.scoring  # noqa: E402,F401

after = {name for name in WATCHED if name in sys.modules}
print(json.dumps(sorted(after - before)))
"""


def test_importing_scoring_loads_no_numpy_cv2_torch_or_pil(tmp_path: Path) -> None:
    """T-F-32 (CV-API): a fresh process that imports app.ml.scoring gains none of numpy,
    cv2, torch or PIL."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    environment["YOLO_OFFLINE"] = "1"
    environment["YOLO_CONFIG_DIR"] = str(tmp_path / "yolo_cfg")

    completed = subprocess.run(
        [sys.executable, "-c", _IMPORT_PROBE],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )

    assert completed.returncode == 0, "the fresh process could not import app.ml.scoring"
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == []
