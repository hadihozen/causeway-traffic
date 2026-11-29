"""Phase 11: the stored-forecast scorer, pure parts (no database).

Contract: SCRATCH\\phase11\\contract.md, sections 2.3 to 2.9. Each test names
the check id of the contract (S-1 ... S-24) it belongs to.

Everything here is a MADE-UP input in memory (names start with madeup); no
number is a project result. The database tests are in
test_p11_stored_scoring_db.py.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from app.core.config import PROJECT_ROOT, Settings
from app.evaluation import readonly, stored_scoring
from app.evaluation.stored_scoring import ForecastRow, MatchedRow, Observed
from app.forecasting import metrics
from app.ml import read_levels
from app.ml.read_levels import RegionKey
from app.models import CameraRegion
from app.repositories.analytics_reads import RegionBucketRow
from app.services import analytics
from app.serving.cycle import OBSERVED_PART
from app.workers.startup import StartupRefused
from tests.planner_fixtures import P8_DETECTION, forecaster_hyperparameters

T0 = datetime(2030, 3, 4, 2, 0, tzinfo=UTC)  # a made-up day, 10:00 Singapore
WOODLANDS_ID = 1
TUAS_ID = 2
KEY_A = "2701/madeup_p11_a"
KEY_B = "2702/madeup_p11_b"
DETECTOR_ID = 7
OTHER_DETECTOR_ID = 8
THRESHOLDS = (20.0, 40.0, 60.0)


def real_settings() -> Settings:
    """Made-up settings in database mode real; no .env file is read."""
    return Settings(_env_file=None, app_env="development", demo_mode=False)  # type: ignore[call-arg]


def settings_in_test_mode() -> Settings:
    """Made-up settings in database mode test; no .env file is read."""
    return Settings(_env_file=None, app_env="test", demo_mode=False)  # type: ignore[call-arg]


def demo_settings() -> Settings:
    """Made-up settings in database mode demo; no .env file is read."""
    return Settings(_env_file=None, app_env="development", demo_mode=True)  # type: ignore[call-arg]


def forecast(**values: Any) -> ForecastRow:
    """One MADE-UP stored forecast row (WOODLANDS SG_TO_MY, +30, HIGH by default)."""
    horizon = values.get("horizon_minutes", 30)
    target = values.get("target_time", T0)
    fields: dict[str, Any] = {
        "id": 1,
        "location_id": WOODLANDS_ID,
        "location_code": "WOODLANDS",
        "direction": "SG_TO_MY",
        "generated_at": target - timedelta(minutes=horizon) + timedelta(minutes=8),
        "target_time": target,
        "horizon_minutes": horizon,
        "congestion_level": "HIGH",
        "confidence_level": "MEDIUM",
        "confidence_basis": "madeup basis",
        "method": "random_forest",
        "model_version_id": 3,
        "predicted_wait_minutes": None,
    }
    fields.update(values)
    return ForecastRow(**fields)


def keys(*, inactive_b: bool = False) -> list[RegionKey]:
    """The MADE-UP region keys of WOODLANDS SG_TO_MY: region 11 (A) and 12 (B)."""
    return [
        RegionKey(11, WOODLANDS_ID, "SG_TO_MY", KEY_A, True, True),
        RegionKey(12, WOODLANDS_ID, "SG_TO_MY", KEY_B, True, not inactive_b),
    ]


def context(**block: Any) -> stored_scoring.VersionContext:
    """A MADE-UP version context with two references and the WOODLANDS thresholds."""
    values: dict[str, Any] = {
        "references": {KEY_A: (10.0, 0.5), KEY_B: (10.0, 0.5)},
        "thresholds": {("WOODLANDS", "SG_TO_MY"): THRESHOLDS},
    }
    region_keys = block.pop("region_keys", keys())
    values.update(block)
    return stored_scoring.version_context(
        model_version_id=3,
        model_type="random_forest",
        version="madeup-p11-rf",
        artifact_path="random_forest/madeup-p11-rf",
        training_data_source="real",
        hyperparameters=forecaster_hyperparameters(**values),
        keys=region_keys,
        detectors={DETECTOR_ID: {"detection": dict(P8_DETECTION)}, OTHER_DETECTOR_ID: None},
    )


def brow(
    region_id: int,
    bucket: datetime = T0,
    *,
    total: int = 7,
    density: float = 0.7,
    spacing: float | None = None,
    detector: int | None = DETECTOR_ID,
    width: int | None = 1920,
    height: int | None = 1080,
    data_source: str = "real",
) -> RegionBucketRow:
    """One MADE-UP kept row of one region in one bucket (HIGH by default)."""
    return RegionBucketRow(
        region_id=region_id,
        bucket_start=bucket,
        rows_in_bucket=1,
        record_id=region_id * 1000,
        observed_at=bucket + timedelta(seconds=30),
        car_count=total,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        total_vehicle_count=total,
        vehicle_density=density,
        median_spacing=spacing,
        is_saturated=False,
        detector_model_version_id=detector,
        image_width=width,
        image_height=height,
        data_source=data_source,
    )


KEY_BY_REGION = {11: KEY_A, 12: KEY_B}
EXPECTED_IDS = frozenset(KEY_BY_REGION)


def observe(
    rows: list[RegionBucketRow], ctx: stored_scoring.VersionContext | None = None
) -> Observed:
    """stored_scoring.observed_level for WOODLANDS SG_TO_MY with the usual arguments."""
    ctx = ctx or context()
    return stored_scoring.observed_level(
        rows,
        expected_ids=EXPECTED_IDS,
        key_by_region=KEY_BY_REGION,
        context=ctx,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        expected_keys=read_levels.current_keys(
            ctx.keys, location_id=WOODLANDS_ID, direction="SG_TO_MY"
        ),
        trained_keys=ctx.trained.get((WOODLANDS_ID, "SG_TO_MY"), frozenset()),
    )


def matched(
    observed: str,
    forecast_class: str,
    *,
    table: str = "random_forest",
    horizon: int = 30,
    persistence: str | None = None,
    confidence: str = "MEDIUM",
    location_code: str = "WOODLANDS",
    peak: bool = False,
    row_id: int = 1,
) -> MatchedRow:
    """One MADE-UP matched row."""
    row = forecast(
        id=row_id,
        horizon_minutes=horizon,
        congestion_level=forecast_class,
        confidence_level=confidence,
        location_code=location_code,
        location_id=WOODLANDS_ID if location_code == "WOODLANDS" else TUAS_ID,
        method=table,
    )
    return MatchedRow(
        table=table,
        row=row,
        observed=observed,
        persistence=persistence if persistence is not None else observed,
        persistence_visible=None,
        late_rows=0,
        peak=peak,
    )


# ---------------------------------------------------------------------
# The cutoff
# ---------------------------------------------------------------------
def test_the_cutoff_is_rounded_down_to_a_bucket_and_needs_a_time_zone() -> None:
    """2.2: --cutoff is rounded down to a 5-minute bucket; a time without a zone is refused."""
    assert stored_scoring.parse_cutoff("2030-03-04T02:07:59Z") == datetime(
        2030, 3, 4, 2, 5, tzinfo=UTC
    )
    assert stored_scoring.parse_cutoff("2030-03-04T10:07:00+08:00") == datetime(
        2030, 3, 4, 2, 5, tzinfo=UTC
    )
    assert stored_scoring.cutoff_stamp(datetime(2030, 3, 4, 2, 5, tzinfo=UTC)) == "20300304T0205Z"
    with pytest.raises(ValueError):
        stored_scoring.parse_cutoff("2030-03-04T02:05:00")


# ---------------------------------------------------------------------
# S-5, S-6, S-9, S-15: rows decided before any database read
# ---------------------------------------------------------------------
def test_s5_horizon_zero_observation_rows_are_not_scored() -> None:
    """S-5: a +0 row with the observation basis is counted as h0_observation, never scored."""
    row = forecast(horizon_minutes=0, confidence_basis=f"{OBSERVED_PART}; madeup")
    assert stored_scoring.pre_group(row, cutoff=T0 + timedelta(hours=1)) == (
        "not_scored",
        "h0_observation",
    )


def test_s5_a_horizon_zero_nowcast_is_listed_apart() -> None:
    """S-5: a +0 row with another basis is h0_nowcast (listed with n only)."""
    row = forecast(horizon_minutes=0, confidence_basis="madeup nowcast")
    assert stored_scoring.pre_group(row, cutoff=T0 + timedelta(hours=1)) == (
        "not_scored",
        "h0_nowcast",
    )


def test_s6_paired_estimate_rows_are_not_scored() -> None:
    """S-6: a Malaysian-side paired_estimate row has no camera level and is counted only."""
    row = forecast(method="paired_estimate", location_code="JB_CIQ", location_id=3)
    assert stored_scoring.pre_group(row, cutoff=T0 + timedelta(hours=1)) == (
        "not_scored",
        "paired_estimate",
    )


def test_an_unknown_method_is_counted_and_named() -> None:
    """2.4: a method outside the scored tables (here lstm) is not scored."""
    row = forecast(method="lstm")
    assert stored_scoring.pre_group(row, cutoff=T0 + timedelta(hours=1)) == (
        "not_scored",
        "other_method",
    )


def test_s9_a_target_whose_bucket_has_not_ended_is_not_ended() -> None:
    """S-9: scored only when target_time + 5 min <= cutoff."""
    row = forecast(target_time=T0)
    assert stored_scoring.pre_group(row, cutoff=T0 + timedelta(minutes=4, seconds=59)) == (
        "excluded",
        "not_ended",
    )
    assert stored_scoring.pre_group(row, cutoff=T0 + timedelta(minutes=5)) is None


def test_s15_littles_law_rows_go_to_their_own_table() -> None:
    """S-15: littles_law rows are matched, in a table of their own."""
    row = forecast(method="littles_law")
    assert stored_scoring.pre_group(row, cutoff=T0 + timedelta(hours=1)) is None
    assert stored_scoring.table_of(row.method) == "littles_law"
    assert stored_scoring.table_of("random_forest") == "random_forest"
    assert stored_scoring.table_of("historical_average") == "historical_average"


def test_the_observation_basis_text_is_the_serving_cycle_text() -> None:
    """2.4: the scorer recognises +0 observations by serving.cycle.OBSERVED_PART."""
    assert stored_scoring.OBSERVED_PART == OBSERVED_PART


# ---------------------------------------------------------------------
# S-8, S-8c: the level of one bucket
# ---------------------------------------------------------------------
def test_s8_a_bucket_without_rows_is_no_rows() -> None:
    """S-8: no row at all in the bucket gives no_rows, never a guessed level."""
    assert observe([]) == Observed(level=None, reason="no_rows", score=None)


def test_s8_a_bucket_missing_one_expected_region_is_incomplete() -> None:
    """S-8: the region set must be exactly the expected set (as _pair_analytics)."""
    assert observe([brow(11)]) == Observed(level=None, reason="incomplete", score=None)


def test_a_complete_bucket_gets_the_level_of_its_mean_score() -> None:
    """2.3 step 6: two HIGH regions (score 46.67 with thresholds 20/40/60) give HIGH."""
    answer = observe([brow(11), brow(12)])
    assert answer.level == "HIGH"
    assert answer.reason is None
    assert answer.score == pytest.approx(100 * (0.7 + 0.7 + 0.0) / 3)


def test_s8c_a_frame_that_is_not_1920_by_1080_is_not_like_training() -> None:
    """S-8c: a 1280 x 720 frame is like_training False, so the bucket has no level."""
    ctx = context()
    assert (
        stored_scoring.row_like_training(brow(11, width=1280, height=720), ctx.preferred) is False
    )
    answer = observe([brow(11), brow(12, width=1280, height=720)], ctx)
    assert answer == Observed(level=None, reason="rows_not_like_training", score=None)


def test_s8c_a_detector_not_in_preferred_is_not_like_training() -> None:
    """S-8c: a detector whose detection settings differ (not in preferred) is not like training."""
    ctx = context()
    assert ctx.preferred == frozenset({DETECTOR_ID})
    assert (
        stored_scoring.row_like_training(brow(11, detector=OTHER_DETECTOR_ID), ctx.preferred)
        is False
    )
    assert stored_scoring.row_like_training(brow(11, detector=None), ctx.preferred) is False
    assert stored_scoring.row_like_training(brow(11), ctx.preferred) is True
    answer = observe([brow(11), brow(12, detector=OTHER_DETECTOR_ID)], ctx)
    assert answer.reason == "rows_not_like_training"


def test_s8c_a_synthetic_row_is_always_like_training() -> None:
    """S-8c: the same rule as services.analytics._row_like_training for synthetic rows."""
    assert (
        stored_scoring.row_like_training(
            brow(11, detector=None, width=None, height=None, data_source="synthetic"),
            frozenset(),
        )
        is True
    )


def test_s4_each_version_uses_its_own_thresholds() -> None:
    """S-4 (pure part): the same rows are HIGH with 20/40/60 and LOW with 50/70/90."""
    high = observe([brow(11), brow(12)], context())
    low = observe(
        [brow(11), brow(12)],
        context(thresholds={("WOODLANDS", "SG_TO_MY"): (50.0, 70.0, 90.0)}),
    )
    assert (high.level, low.level) == ("HIGH", "LOW")


# ---------------------------------------------------------------------
# S-23: parity with services.analytics._bucket_level
# ---------------------------------------------------------------------
def analytics_level(
    rows: list[RegionBucketRow], ctx: stored_scoring.VersionContext
) -> read_levels.ReadLevel:
    """The API's own level of the same rows (services.analytics._bucket_level)."""
    level_context = analytics._LevelContext(  # noqa: SLF001 - parity test only
        rule=ctx.rule,
        keys=ctx.keys,
        trained=ctx.trained,
        detectors={DETECTOR_ID: {"detection": dict(P8_DETECTION)}, OTHER_DETECTOR_ID: None},
        preferred=ctx.preferred,
    )
    return analytics._bucket_level(  # noqa: SLF001 - parity test only
        rows,
        key_by_region=KEY_BY_REGION,
        context=level_context,
        source=SimpleNamespace(code="WOODLANDS"),
        direction="SG_TO_MY",
        expected_keys=read_levels.current_keys(
            ctx.keys, location_id=WOODLANDS_ID, direction="SG_TO_MY"
        ),
        trained_keys=ctx.trained.get((WOODLANDS_ID, "SG_TO_MY"), frozenset()),
    )


def scorer_level(
    rows: list[RegionBucketRow], ctx: stored_scoring.VersionContext
) -> read_levels.ReadLevel:
    """The scorer's ReadLevel of the same rows."""
    return stored_scoring.bucket_read_level(
        rows,
        key_by_region=KEY_BY_REGION,
        context=ctx,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        expected_keys=read_levels.current_keys(
            ctx.keys, location_id=WOODLANDS_ID, direction="SG_TO_MY"
        ),
        trained_keys=ctx.trained.get((WOODLANDS_ID, "SG_TO_MY"), frozenset()),
    )


@pytest.mark.parametrize(
    "case",
    [
        "complete",
        "complete_low",
        "incomplete",
        "frame_not_like_training",
        "detector_not_like_training",
        "regions_changed",
        "no_thresholds",
    ],
)
def test_s23_the_scorer_level_equals_the_api_level(case: str) -> None:
    """S-23: the scorer's bucket level equals services.analytics._bucket_level on the same rows."""
    ctx = context()
    rows = [brow(11), brow(12)]
    if case == "complete_low":
        rows = [brow(11, total=0, density=0.0), brow(12, total=0, density=0.0)]
    elif case == "incomplete":
        rows = [brow(11)]
    elif case == "frame_not_like_training":
        rows = [brow(11), brow(12, width=1280, height=720)]
    elif case == "detector_not_like_training":
        rows = [brow(11), brow(12, detector=OTHER_DETECTOR_ID)]
    elif case == "regions_changed":
        ctx = context(references={KEY_A: (10.0, 0.5)})
    elif case == "no_thresholds":
        ctx = context(thresholds={("TUAS", "SG_TO_MY"): THRESHOLDS})
    assert scorer_level(rows, ctx) == analytics_level(rows, ctx)


def test_s23_an_inactive_region_is_left_out_as_the_api_leaves_it_out() -> None:
    """S-23 and S-8b: the regions the scorer passes are the confirmed AND active ones."""

    def region(number: int, name: str, location: int, direction: str, confirmed: bool) -> Any:
        """A MADE-UP active CameraRegion object in memory (not in a database)."""
        return CameraRegion(
            id=number,
            name=name,
            location_id=location,
            direction=direction,
            is_confirmed=confirmed,
            is_active=True,
        )

    active_regions = [
        (region(11, "madeup_p11_a", WOODLANDS_ID, "SG_TO_MY", True), "2701"),
        (region(13, "madeup_p11_c", WOODLANDS_ID, "SG_TO_MY", False), "2704"),
        (region(14, "madeup_p11_d", TUAS_ID, "SG_TO_MY", True), "4703"),
        (region(15, "madeup_p11_e", WOODLANDS_ID, "MY_TO_SG", True), "2701"),
    ]
    chosen = stored_scoring.select_regions(
        active_regions, location_id=WOODLANDS_ID, direction="SG_TO_MY"
    )
    assert chosen == {11: KEY_A}
    # Region 12 (B) is inactive: the API's expected keys leave it out too.
    ctx = context(region_keys=keys(inactive_b=True), references={KEY_A: (10.0, 0.5)})
    expected = read_levels.current_keys(ctx.keys, location_id=WOODLANDS_ID, direction="SG_TO_MY")
    assert expected == frozenset({KEY_A})
    rows = [brow(11)]
    assert (
        stored_scoring.bucket_read_level(
            rows,
            key_by_region={11: KEY_A},
            context=ctx,
            location_code="WOODLANDS",
            direction="SG_TO_MY",
            expected_keys=expected,
            trained_keys=ctx.trained.get((WOODLANDS_ID, "SG_TO_MY"), frozenset()),
        ).level
        == "HIGH"
    )


def test_s23_the_scorer_like_training_rule_equals_the_api_rule() -> None:
    """S-23: row_like_training gives the same answer as services.analytics._row_like_training."""
    ctx = context()
    level_context = analytics._LevelContext(  # noqa: SLF001 - parity test only
        rule=ctx.rule, keys=ctx.keys, trained=ctx.trained, detectors={}, preferred=ctx.preferred
    )
    cases = [
        brow(11),
        brow(11, width=1280, height=720),
        brow(11, width=None, height=None),
        brow(11, detector=None),
        brow(11, detector=OTHER_DETECTOR_ID),
        brow(11, detector=None, width=None, height=None, data_source="synthetic"),
    ]
    for item in cases:
        assert stored_scoring.row_like_training(
            item, ctx.preferred
        ) == analytics._row_like_training(  # noqa: SLF001
            item, level_context
        )


# ---------------------------------------------------------------------
# S-10: persistence
# ---------------------------------------------------------------------
def test_s10_persistence_takes_the_anchor_bucket_then_the_bucket_before() -> None:
    """S-10: PersistencePredictor's rule: the anchor level, else the level 5 minutes before."""
    high = Observed(level="HIGH", reason=None, score=50.0)
    low = Observed(level="LOW", reason=None, score=1.0)
    none = Observed(level=None, reason="no_rows", score=None)
    assert stored_scoring.persistence_class(high, low) == "HIGH"
    assert stored_scoring.persistence_class(none, low) == "LOW"
    assert stored_scoring.persistence_class(none, none) is None


# ---------------------------------------------------------------------
# S-12, S-11: the metrics
# ---------------------------------------------------------------------
def test_s12_the_metrics_equal_class_metrics_and_list_the_classes_in_the_mean() -> None:
    """S-12: class_metrics on the same arrays; SEVERE (no support, never forecast) left out."""
    rows = [
        matched("LOW", "LOW", row_id=1),
        matched("LOW", "MODERATE", row_id=2),
        matched("MODERATE", "MODERATE", row_id=3),
        matched("HIGH", "MODERATE", row_id=4),
        matched("HIGH", "HIGH", row_id=5, persistence="LOW"),
    ]
    entries = stored_scoring.score_entries(rows)
    model = next(
        item
        for item in entries
        if (item.table, item.horizon, item.scope, item.key, item.predictor)
        == ("random_forest", 30, "all", "all", "model")
    )
    truth = np.array([0, 0, 1, 2, 2])
    predicted = np.array([0, 1, 1, 1, 2])
    assert model.metrics == metrics.class_metrics(truth, predicted)
    assert model.classes_in_mean == ("LOW", "MODERATE", "HIGH")
    persistence = next(
        item
        for item in entries
        if (item.table, item.horizon, item.scope, item.key, item.predictor)
        == ("random_forest", 30, "all", "all", "persistence")
    )
    assert persistence.metrics == metrics.class_metrics(truth, np.array([0, 0, 1, 2, 0]))
    assert persistence.metrics.n == model.metrics.n


def test_s11_random_forest_and_historical_average_are_never_pooled() -> None:
    """S-11: each table gets its own entries; no entry mixes the two."""
    rows = [
        matched("LOW", "LOW", table="random_forest", row_id=1),
        matched("HIGH", "LOW", table="historical_average", row_id=2),
    ]
    entries = stored_scoring.score_entries(rows)
    tables = {item.table for item in entries}
    assert tables == {"random_forest", "historical_average"}
    rf = next(
        i
        for i in entries
        if i.table == "random_forest" and i.scope == "all" and i.predictor == "model"
    )
    ha = next(
        i
        for i in entries
        if i.table == "historical_average" and i.scope == "all" and i.predictor == "model"
    )
    assert (rf.metrics.n, rf.metrics.accuracy) == (1, 1.0)
    assert (ha.metrics.n, ha.metrics.accuracy) == (1, 0.0)


def test_a_breakdown_with_fewer_than_30_rows_is_inconclusive() -> None:
    """2.5: CONCLUSIVE_MINIMUM = 30, as in the final run."""
    few = stored_scoring.score_entries([matched("LOW", "LOW", row_id=i) for i in range(29)])
    many = stored_scoring.score_entries([matched("LOW", "LOW", row_id=i) for i in range(30)])
    pick = lambda entries: next(i for i in entries if i.scope == "all" and i.predictor == "model")  # noqa: E731
    assert pick(few).conclusive is False
    assert pick(many).conclusive is True
    assert stored_scoring.CONCLUSIVE_MINIMUM == 30


# ---------------------------------------------------------------------
# S-13: peak hours in Singapore time, per pair
# ---------------------------------------------------------------------
def test_s13_peak_hours_are_singapore_hours_of_each_pair() -> None:
    """S-13: 01:00 UTC is 09:00 SGT; each pair has its own peak set."""
    at = datetime(2030, 3, 4, 1, 0, tzinfo=UTC)
    peaks = {"WOODLANDS/SG_TO_MY": frozenset({9}), "TUAS/SG_TO_MY": frozenset({1})}
    woodlands = forecast(target_time=at)
    tuas = forecast(target_time=at, location_code="TUAS", location_id=TUAS_ID)
    assert stored_scoring.singapore_hour(at) == 9
    assert stored_scoring.is_peak(woodlands, peaks) is True
    assert stored_scoring.is_peak(tuas, peaks) is False
    assert stored_scoring.is_peak(forecast(target_time=at, direction="MY_TO_SG"), peaks) is False


def test_s13_peak_and_off_peak_entries_split_the_rows() -> None:
    """S-13: the peak and off_peak scopes hold the rows by their peak flag."""
    rows = [
        matched("LOW", "LOW", peak=True, row_id=1),
        matched("LOW", "HIGH", peak=False, row_id=2),
        matched("HIGH", "HIGH", peak=False, row_id=3),
    ]
    entries = stored_scoring.score_entries(rows)
    peak = next(i for i in entries if (i.scope, i.key, i.predictor) == ("peak", "all", "model"))
    off = next(i for i in entries if (i.scope, i.key, i.predictor) == ("off_peak", "all", "model"))
    assert (peak.metrics.n, off.metrics.n) == (1, 2)


# ---------------------------------------------------------------------
# S-21, S-21b: the confidence-level check
# ---------------------------------------------------------------------
def test_s21_the_confidence_table_counts_hits_per_level() -> None:
    """S-21: per table, horizon and confidence level: n and hits (forecast == observed)."""
    rows = [
        matched("HIGH", "HIGH", confidence="HIGH", row_id=1),
        matched("LOW", "HIGH", confidence="HIGH", row_id=2),
        matched("LOW", "LOW", confidence="LOW", row_id=3),
        matched("MODERATE", "MODERATE", confidence="MEDIUM", horizon=60, row_id=4),
    ]
    found = {
        (item.horizon, item.pair, item.confidence_level): (item.n, item.hits)
        for item in stored_scoring.confidence_rows(rows)
    }
    assert found[(30, "all", "HIGH")] == (2, 1)
    assert found[(30, "all", "LOW")] == (1, 1)
    assert found[(60, "all", "MEDIUM")] == (1, 1)
    assert (30, "all", "MEDIUM") not in found


def test_s21b_horizon_zero_never_enters_the_confidence_table() -> None:
    """S-21b: only +30, +60 and +120 (a +0 row that slipped in is refused)."""
    with pytest.raises(ValueError):
        stored_scoring.confidence_rows([matched("HIGH", "HIGH", horizon=0, confidence="HIGH")])
    assert stored_scoring.CONFIDENCE_HORIZONS == (30, 60, 120)


# ---------------------------------------------------------------------
# S-18, S-19: where it may write, and demonstration mode
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "folder",
    [
        PROJECT_ROOT / "ml" / "models" / "madeup_p11",
        PROJECT_ROOT / "ml" / "models",
        PROJECT_ROOT / "ml" / "evaluation" / "results" / "sept_nov_v1",
        PROJECT_ROOT / "ml" / "evaluation" / "results" / "sept_nov_v1" / "madeup_p11",
        PROJECT_ROOT / "backend" / "storage" / "madeup_p11",
        PROJECT_ROOT / "ml" / "data" / "raw" / "madeup_p11",
        PROJECT_ROOT,
    ],
)
def test_s18_protected_folders_are_refused_in_real_mode(folder: Path) -> None:
    """S-18: never ml/models, sept_nov_v1, backend/storage, ml/data/raw or the project root."""
    with pytest.raises(StartupRefused) as caught:
        readonly.check_output_dir(real_settings(), folder)
    assert caught.value.exit_code == 2
    assert not (folder / "madeup_p11_marker").exists()


def test_s18_in_test_mode_anything_under_ml_is_refused() -> None:
    """S-18: APP_ENV=test never writes into the project folder ml."""
    folder = PROJECT_ROOT / "ml" / "evaluation" / "results" / "phase11" / "madeup_p11"
    with pytest.raises(StartupRefused):
        readonly.check_output_dir(settings_in_test_mode(), folder)


def test_s18_a_folder_that_is_not_empty_is_refused(tmp_path: Path) -> None:
    """S-18: an existing folder with a file in it is refused; nothing is changed."""
    (tmp_path / "old.txt").write_text("madeup", encoding="utf-8")
    with pytest.raises(StartupRefused):
        readonly.check_output_dir(settings_in_test_mode(), tmp_path)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["old.txt"]


def test_s18_a_new_or_empty_folder_is_accepted_and_not_created(tmp_path: Path) -> None:
    """S-18: an empty or missing folder is accepted; the check creates nothing."""
    missing = tmp_path / "new"
    assert readonly.check_output_dir(settings_in_test_mode(), missing) == missing.resolve()
    assert not missing.exists()
    assert readonly.check_output_dir(settings_in_test_mode(), tmp_path) == tmp_path.resolve()


def test_s19_demonstration_mode_is_refused() -> None:
    """S-19: a synthetic score is never a result: database mode demo is refused (exit 2)."""
    with pytest.raises(StartupRefused) as caught:
        readonly.refuse_demo(demo_settings())
    assert caught.value.exit_code == 2
    readonly.refuse_demo(real_settings())
    readonly.refuse_demo(settings_in_test_mode())


def test_s19_the_scorer_main_refuses_demonstration_mode(tmp_path: Path) -> None:
    """S-19: main() returns 2 in demo mode and writes nothing."""
    folder = tmp_path / "out"
    code = stored_scoring.main(
        ["--cutoff", "2030-03-04T02:00:00Z", "--output-dir", str(folder)],
        settings=demo_settings(),
    )
    assert code == 2
    assert not folder.exists()


def test_the_code_hashes_cover_the_evaluation_modules() -> None:
    """2.2: run.json holds the sha256 of each backend/app/evaluation/*.py file."""
    hashes = readonly.code_hashes()
    assert {"readonly.py", "stored_scoring.py", "detector_service.py"} <= set(hashes)
    assert all(len(value) == 64 for value in hashes.values())


# ---------------------------------------------------------------------
# The peak hours come from final_run._peak_hours on the training block
# ---------------------------------------------------------------------
def test_the_peak_hours_are_final_run_peak_hours_of_the_dataset(tmp_path: Path) -> None:
    """2.5: load_peak_hours equals final_run._peak_hours on the training block of the dataset."""
    from app.forecasting import dataset as forecast_dataset
    from app.forecasting.final_run import _peak_hours
    from tests.forecast_fixtures import make_forecast_settings, write_madeup_dataset

    folder = write_madeup_dataset(tmp_path)
    settings = make_forecast_settings()
    expected = _peak_hours(
        forecast_dataset.load_dataset(folder, settings=settings, include_test_block=False)
    )
    found = stored_scoring.load_peak_hours(settings, folder)
    assert found == {key: frozenset(value) for key, value in expected.items()}
    assert all(len(hours) == 6 for hours in found.values())


def test_a_dataset_of_another_database_mode_is_refused(tmp_path: Path) -> None:
    """2.5: the dataset check of load_dataset applies; its refusal is exit 2."""
    from tests.forecast_fixtures import write_madeup_dataset

    folder = write_madeup_dataset(tmp_path)  # built in database mode test
    with pytest.raises(StartupRefused) as caught:
        stored_scoring.load_peak_hours(real_settings(), folder)
    assert caught.value.exit_code == 2


def test_c6_counts_targets_that_were_forecast_more_than_once() -> None:
    """Fix step, C-6: same location, direction, target time, horizon and method twice."""
    first = matched("LOW", "LOW", row_id=1)
    second = matched("LOW", "HIGH", row_id=2)
    other_table = matched("LOW", "LOW", row_id=3, table="historical_average")
    other_horizon = matched("LOW", "LOW", row_id=4, horizon=60)
    assert stored_scoring.duplicate_targets([first, second, other_table, other_horizon]) == (1, 2)
    assert stored_scoring.duplicate_targets([first, other_table, other_horizon]) == (0, 0)


def test_the_period_sentence_names_the_singapore_days_and_weekend() -> None:
    """Fix step: the period is described by its length and Singapore weekdays, not as "night"."""
    targets = [T0, T0 + timedelta(hours=3)]  # Monday 4 March 2030, 10:00 to 13:00 SGT
    sentence = stored_scoring.period_sentence(targets)
    assert "3.0 hours" in sentence
    assert "Monday 2030-03-04" in sentence
    assert "no Saturday or Sunday" in sentence
    weekend = stored_scoring.period_sentence([T0 + timedelta(days=5)])  # Saturday
    assert "Saturday 2030-03-09" in weekend and "no Saturday or Sunday" not in weekend
    assert all("night" not in warning for warning in stored_scoring.WARNINGS)


def test_the_standalone_provenance_file_must_say_pass(tmp_path: Path) -> None:
    """5.2 step 2a: the scorer relies on a standalone provenance file whose first line is PASS."""
    passed = tmp_path / "provenance_pass.txt"
    passed.write_bytes(b"PASS\ndatabase: madeup\n  madeup: 0\n")
    wide = tmp_path / "provenance_utf16.txt"
    wide.write_bytes("PASS\r\ndatabase: madeup\r\n".encode("utf-16"))
    aborted = tmp_path / "provenance_abort.txt"
    aborted.write_bytes(b"ABORT\ndatabase: madeup\n  reason: madeup\n")

    assert stored_scoring.standalone_provenance(passed)["first_line"] == "PASS"
    assert stored_scoring.standalone_provenance(wide)["first_line"] == "PASS"
    for refused in (aborted, tmp_path / "missing.txt"):
        with pytest.raises(StartupRefused) as caught:
            stored_scoring.standalone_provenance(refused)
        assert caught.value.exit_code == 2
