"""Phase 11: the stored-forecast scorer against MADE-UP rows in the TEST database.

Contract: SCRATCH\\phase11\\contract.md, sections 2.2 to 2.9. Every test here
is marked db and uses the fixtures of conftest.py (APP_ENV=test, database
causeway_traffic_test only). The rows each test writes are rolled back.

Every region, version, threshold, traffic row and forecast here is MADE-UP
(names start with madeup); no number is a project result.

Words: a "pair" is one checkpoint and direction; class values below give a
bucket of exactly that class with the made-up thresholds 20 / 40 / 60:
LOW (0 vehicles, density 0.0) = score 0; MODERATE (4, 0.4) = 26.7;
HIGH (7, 0.7) = 46.7; SEVERE (10, 1.0, spacing 0.0) = 100.
"""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.demo import provenance_check
from app.evaluation import readonly, stored_scoring
from app.models import CameraRegion, ModelVersion
from app.serving.cycle import OBSERVED_PART
from app.workers.startup import StartupRefused
from tests import factories
from tests.planner_fixtures import add_level_region, add_level_row, make_detector, make_forecaster

pytestmark = pytest.mark.db

T0 = datetime(2030, 3, 4, 2, 0, tzinfo=UTC)  # a made-up day, 10:00 Singapore
CUTOFF = T0 + timedelta(hours=3)
FIVE = timedelta(minutes=5)
THRESHOLDS = (20.0, 40.0, 60.0)
CLASS_VALUES: dict[str, tuple[int, float, float | None]] = {
    "LOW": (0, 0.0, None),
    "MODERATE": (4, 0.4, None),
    "HIGH": (7, 0.7, None),
    "SEVERE": (10, 1.0, 0.0),
}
PEAKS = {
    "WOODLANDS/SG_TO_MY": frozenset({10}),
    "WOODLANDS/MY_TO_SG": frozenset({10}),
    "TUAS/SG_TO_MY": frozenset({18}),
    "TUAS/MY_TO_SG": frozenset({18}),
}
RUN_INFO = {"cutoff": "madeup", "started_at": "madeup", "finished_at": "madeup"}

# (location code, direction) -> the seeded cameras of its two made-up regions.
PAIR_CAMERAS: dict[tuple[str, str], tuple[str, str]] = {
    ("WOODLANDS", "SG_TO_MY"): ("2701", "2702"),
    ("WOODLANDS", "MY_TO_SG"): ("2701", "2704"),
    ("TUAS", "SG_TO_MY"): ("4703", "4712"),
    ("TUAS", "MY_TO_SG"): ("4703", "4713"),
}
W_SG = ("WOODLANDS", "SG_TO_MY")
W_MY = ("WOODLANDS", "MY_TO_SG")
T_SG = ("TUAS", "SG_TO_MY")


@dataclass
class World:
    """MADE-UP regions, one detector and helpers to add buckets and forecasts."""

    session: Session
    detector_id: int
    regions: dict[tuple[str, str], list[CameraRegion]] = field(default_factory=dict)

    def keys(self, pair: tuple[str, str]) -> list[str]:
        """The reference keys "<camera>/<name>" of the pair's regions."""
        cameras = PAIR_CAMERAS[pair]
        return [
            f"{cameras[index]}/{region.name}" for index, region in enumerate(self.regions[pair])
        ]

    def version(
        self,
        *,
        model_type: str = "random_forest",
        thresholds: tuple[float, float, float] = THRESHOLDS,
    ) -> ModelVersion:
        """A MADE-UP forecaster version whose references cover every made-up region."""
        references = {key: (10.0, 0.5) for pair in self.regions for key in self.keys(pair)}
        return make_forecaster(
            self.session,
            model_type=model_type,
            is_serving=False,
            references=references,
            thresholds={pair: thresholds for pair in self.regions},
        )

    def bucket(
        self,
        pair: tuple[str, str],
        start: datetime,
        level: str,
        *,
        only_first: bool = False,
        width: int = 1920,
        height: int = 1080,
        created_at: datetime | None = None,
    ) -> None:
        """One row per region of the pair in the bucket that starts at start."""
        total, density, spacing = CLASS_VALUES[level]
        regions = self.regions[pair][:1] if only_first else self.regions[pair]
        for region in regions:
            record = add_level_row(
                self.session,
                region=region,
                observed_at=start + timedelta(seconds=30),
                detector_id=self.detector_id,
                total=total,
                density=density,
                spacing=spacing,
                width=width,
                height=height,
            )
            if created_at is not None:
                record.created_at = created_at
        self.session.flush()

    def forecast(
        self,
        pair: tuple[str, str],
        target: datetime,
        level: str | None,
        *,
        version: ModelVersion,
        horizon: int = 30,
        method: str | None = None,
        confidence: str = "MEDIUM",
        basis: str = "madeup basis",
        generated_at: datetime | None = None,
        wait: Decimal | None = None,
    ) -> int:
        """One MADE-UP stored forecast; returns its id."""
        location = factories.get_location(self.session, pair[0])
        row = factories.make_prediction_result(
            self.session,
            location_id=location.id,
            direction=pair[1],
            generated_at=generated_at
            or (target - timedelta(minutes=horizon) + timedelta(minutes=8)),
            target_time=target,
            horizon_minutes=horizon,
            congestion_level=level,
            trend=None if horizon == 0 else "stable",
            confidence_level=confidence,
            confidence_basis=basis,
            method=method or version.model_type,
            model_version_id=version.id,
            predicted_wait_minutes=wait,
            wait_lower_minutes=None,
            wait_upper_minutes=None,
        )
        return int(row.id)


@pytest.fixture
def world(db_session: Session) -> World:
    """Two confirmed, active regions on each of four pairs, and one detector."""
    detector = make_detector(db_session)
    made = World(session=db_session, detector_id=int(detector.id))
    for pair, cameras in PAIR_CAMERAS.items():
        made.regions[pair] = [
            add_level_region(
                db_session,
                camera_source_id=camera,
                name=f"madeup_p11_{pair[0].lower()}_{pair[1].lower()}_{index}",
                direction=pair[1],
            )
            for index, camera in enumerate(cameras)
        ]
    return made


def run(session: Session, settings: Settings, tmp_path: Path, cutoff: datetime = CUTOFF) -> Any:
    """stored_scoring.score with the made-up peak hours and an empty model folder."""
    return stored_scoring.score(
        session, settings, cutoff=cutoff, peak_hours=PEAKS, model_dir=tmp_path / "models"
    )


def matched_by_id(result: Any) -> dict[int, Any]:
    """The matched rows of a result, by forecast id."""
    return {item.row.id: item for item in result.matched}


# ---------------------------------------------------------------------
# S-1, S-2, S-3: matched by location, direction and target_time
# ---------------------------------------------------------------------
def test_s1_a_woodlands_forecast_is_judged_against_woodlands_not_tuas(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-1: same time, same direction, two checkpoints with different levels."""
    version = world.version()
    for pair, level in ((W_SG, "LOW"), (T_SG, "HIGH")):
        world.bucket(pair, T0 - timedelta(minutes=30), level)
        world.bucket(pair, T0, level)
    woodlands = world.forecast(W_SG, T0, "HIGH", version=version)
    tuas = world.forecast(T_SG, T0, "HIGH", version=version)

    found = matched_by_id(run(world.session, app_settings, tmp_path))

    assert found[woodlands].observed == "LOW"
    assert found[tuas].observed == "HIGH"


def test_s2_my_to_sg_is_not_judged_against_sg_to_my(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-2: same checkpoint and time, two directions with different levels."""
    version = world.version()
    for pair, level in ((W_SG, "SEVERE"), (W_MY, "MODERATE")):
        world.bucket(pair, T0 - timedelta(minutes=30), level)
        world.bucket(pair, T0, level)
    sg = world.forecast(W_SG, T0, "SEVERE", version=version)
    my = world.forecast(W_MY, T0, "SEVERE", version=version)

    found = matched_by_id(run(world.session, app_settings, tmp_path))

    assert found[sg].observed == "SEVERE"
    assert found[my].observed == "MODERATE"


def test_s3_the_observed_bucket_is_the_one_that_starts_at_target_time(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-3: not the generated_at bucket, not the anchor, not target_time +- 5 min."""
    version = world.version()
    anchor = T0 - timedelta(minutes=30)
    world.bucket(W_SG, anchor, "MODERATE")
    world.bucket(W_SG, anchor + FIVE, "LOW")  # the generated_at bucket (anchor + 8 min)
    world.bucket(W_SG, T0 - FIVE, "SEVERE")
    world.bucket(W_SG, T0, "HIGH")
    world.bucket(W_SG, T0 + FIVE, "LOW")
    row = world.forecast(W_SG, T0, "HIGH", version=version)

    found = matched_by_id(run(world.session, app_settings, tmp_path))

    assert found[row].observed == "HIGH"
    assert found[row].persistence == "MODERATE"


# ---------------------------------------------------------------------
# S-4: each row with its own version's thresholds
# ---------------------------------------------------------------------
def test_s4_each_row_is_judged_with_its_own_versions_thresholds(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-4: score 46.7 is HIGH with 20/40/60 and LOW with 50/70/90."""
    first = world.version(thresholds=(20.0, 40.0, 60.0))
    second = world.version(model_type="historical_average", thresholds=(50.0, 70.0, 90.0))
    world.bucket(W_SG, T0 - timedelta(minutes=30), "HIGH")
    world.bucket(W_SG, T0, "HIGH")
    one = world.forecast(W_SG, T0, "HIGH", version=first)
    two = world.forecast(W_SG, T0, "HIGH", version=second)

    found = matched_by_id(run(world.session, app_settings, tmp_path))

    assert found[one].observed == "HIGH"
    assert found[two].observed == "LOW"
    assert found[one].table == "random_forest"
    assert found[two].table == "historical_average"


# ---------------------------------------------------------------------
# S-5, S-6, S-7, S-15, S-16: what is loaded and how it is counted
# ---------------------------------------------------------------------
def test_s5_s6_observations_and_paired_estimates_are_counted_not_scored(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-5, S-6: +0 observation rows and JB_CIQ paired_estimate rows are counted only."""
    version = world.version()
    paired = world.version(model_type="paired_estimate")
    world.bucket(W_SG, T0, "HIGH")
    observation = world.forecast(
        W_SG, T0, "HIGH", version=version, horizon=0, confidence="HIGH", basis=OBSERVED_PART
    )
    estimate = world.forecast(
        ("JB_CIQ", "SG_TO_MY"),
        T0,
        "HIGH",
        version=paired,
        method="paired_estimate",
        confidence="LOW",
    )

    result = run(world.session, app_settings, tmp_path)

    assert result.assignments[observation] == ("not_scored", "h0_observation")
    assert result.assignments[estimate] == ("not_scored", "paired_estimate")
    assert result.matched == []


def test_s7_a_synthetic_row_stops_the_run(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-7: synthetic rows are never loaded; one present stops the run with exit 2."""
    factories.make_prediction_result(
        world.session,
        method="random_forest",
        data_source="synthetic",
        generated_at=T0,
        predicted_wait_minutes=None,
        wait_lower_minutes=None,
        wait_upper_minutes=None,
    )
    with pytest.raises(StartupRefused) as caught:
        run(world.session, app_settings, tmp_path)
    assert caught.value.exit_code == 2


def test_s15_littles_law_rows_are_scored_in_their_own_table(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-15: a littles_law row is matched in the table littles_law, never pooled."""
    model = world.version()
    littles = world.version(model_type="littles_law")
    world.bucket(W_SG, T0 - timedelta(minutes=30), "LOW")
    world.bucket(W_SG, T0, "LOW")
    first = world.forecast(W_SG, T0, "LOW", version=model)
    second = world.forecast(W_SG, T0, "LOW", version=littles, method="littles_law")

    found = matched_by_id(run(world.session, app_settings, tmp_path))

    assert found[first].table == "random_forest"
    assert found[second].table == "littles_law"


def test_s16_every_loaded_row_ends_in_exactly_one_group(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-16 (C-2): the groups add up to the rows loaded, each row exactly once."""
    version = world.version()
    world.bucket(W_SG, T0 - timedelta(minutes=30), "LOW")
    world.bucket(W_SG, T0, "LOW")
    ids = [
        world.forecast(W_SG, T0, "LOW", version=version),  # scored
        world.forecast(W_SG, T0 + timedelta(minutes=30), "LOW", version=version),  # no rows
        world.forecast(W_SG, CUTOFF, "LOW", version=version),  # not ended
        world.forecast(W_SG, T0, "LOW", version=version, horizon=0, basis="madeup nowcast"),
        world.forecast(T_SG, T0, "LOW", version=version),  # no rows at TUAS
    ]

    result = run(world.session, app_settings, tmp_path)

    assert sorted(result.assignments) == sorted(ids)
    assert len(result.rows) == len(ids)
    assert sum(result.group_counts().values()) == len(ids)
    assert result.assignments[ids[0]] == ("scored", "random_forest")
    assert result.assignments[ids[1]] == ("excluded", "no_rows")
    assert result.assignments[ids[2]] == ("excluded", "not_ended")
    assert result.assignments[ids[3]] == ("not_scored", "h0_nowcast")
    assert result.assignments[ids[4]] == ("excluded", "no_rows")


def test_forecast_rows_generated_at_or_after_the_cutoff_are_not_loaded(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """2.2: only generated_at < cutoff is loaded."""
    version = world.version()
    early = world.forecast(W_SG, T0, "LOW", version=version)
    late = world.forecast(
        W_SG, CUTOFF + timedelta(minutes=30), "LOW", version=version, generated_at=CUTOFF
    )

    result = run(world.session, app_settings, tmp_path)

    assert early in result.assignments
    assert late not in result.assignments


# ---------------------------------------------------------------------
# S-8, S-8b, S-8c: no gap is filled
# ---------------------------------------------------------------------
def test_s8_incomplete_and_empty_buckets_are_excluded_by_reason(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-8: one region missing gives incomplete; no row gives no_rows."""
    version = world.version()
    world.bucket(W_SG, T0 - timedelta(minutes=30), "LOW")
    world.bucket(W_SG, T0, "HIGH", only_first=True)
    world.bucket(W_SG, T0 + timedelta(minutes=20), "LOW")
    missing_region = world.forecast(W_SG, T0, "HIGH", version=version)
    no_row = world.forecast(W_SG, T0 + timedelta(minutes=50), "LOW", version=version)

    result = run(world.session, app_settings, tmp_path)

    assert result.assignments[missing_region] == ("excluded", "incomplete")
    assert result.assignments[no_row] == ("excluded", "no_rows")
    reasons = {(item.bucket_start, item.reason) for item in result.excluded_buckets}
    assert (T0, "incomplete") in reasons
    assert (T0 + timedelta(minutes=50), "no_rows") in reasons


def test_s8b_inactive_or_unconfirmed_regions_are_never_passed(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-8b: rows of an inactive and of an unconfirmed region neither change the level
    nor make the bucket incomplete."""
    version = world.version()
    inactive = add_level_region(
        world.session,
        camera_source_id="2704",
        name="madeup_p11_inactive",
        direction="SG_TO_MY",
        active=False,
    )
    unconfirmed = add_level_region(
        world.session,
        camera_source_id="2704",
        name="madeup_p11_unconfirmed",
        direction="SG_TO_MY",
        confirmed=False,
    )
    world.bucket(W_SG, T0 - timedelta(minutes=30), "LOW")
    world.bucket(W_SG, T0, "LOW")
    for region in (inactive, unconfirmed):
        for start in (T0 - timedelta(minutes=30), T0):
            add_level_row(
                world.session,
                region=region,
                observed_at=start + timedelta(seconds=40),
                detector_id=world.detector_id,
                total=10,
                density=1.0,
                spacing=0.0,
            )
    row = world.forecast(W_SG, T0, "LOW", version=version)

    result = run(world.session, app_settings, tmp_path)

    assert result.assignments[row] == ("scored", "random_forest")
    assert matched_by_id(result)[row].observed == "LOW"


def test_s8c_a_frame_of_another_size_is_not_like_training(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-8c: a 1280 x 720 frame gives rows_not_like_training (serving_level's rule)."""
    version = world.version()
    world.bucket(W_SG, T0 - timedelta(minutes=30), "LOW")
    world.bucket(W_SG, T0, "LOW", width=1280, height=720)
    row = world.forecast(W_SG, T0, "LOW", version=version)

    result = run(world.session, app_settings, tmp_path)

    assert result.assignments[row] == ("excluded", "rows_not_like_training")


def test_a_pair_without_a_confirmed_active_region_is_excluded(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """2.4: no_confirmed_region when the pair has no confirmed AND active region now."""
    version = world.version()
    for region in world.regions[W_SG]:
        region.is_active = False
    world.session.flush()
    row = world.forecast(W_SG, T0, "LOW", version=version)

    result = run(world.session, app_settings, tmp_path)

    assert result.assignments[row] == ("excluded", "no_confirmed_region")


# ---------------------------------------------------------------------
# S-9, S-9b: the cutoff and repeatability
# ---------------------------------------------------------------------
def test_s9_a_target_bucket_that_has_not_ended_is_not_scored(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-9: target + 5 min > cutoff gives not_ended, even when rows exist."""
    version = world.version()
    cutoff = T0 + timedelta(minutes=3)
    world.bucket(W_SG, T0 - timedelta(minutes=30), "LOW")
    world.bucket(W_SG, T0, "LOW")
    row = world.forecast(W_SG, T0, "LOW", version=version)

    result = run(world.session, app_settings, tmp_path, cutoff=stored_scoring.floor_bucket(cutoff))

    assert result.assignments[row] == ("excluded", "not_ended")


def folder_bytes(folder: Path) -> dict[str, bytes]:
    """Every file of a folder by name, with its bytes."""
    return {path.name: path.read_bytes() for path in sorted(folder.iterdir())}


def test_s9b_a_second_run_with_the_same_cutoff_gives_the_same_files(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-9b: rows that arrive later (a forecast after the cutoff, a later bucket) change nothing."""
    version = world.version()
    world.bucket(W_SG, T0 - timedelta(minutes=30), "MODERATE")
    world.bucket(W_SG, T0, "HIGH")
    world.forecast(W_SG, T0, "HIGH", version=version)
    world.forecast(
        W_SG, T0, "HIGH", version=version, horizon=0, basis=OBSERVED_PART, confidence="HIGH"
    )

    first = tmp_path / "first"
    stored_scoring.write_outputs(
        run(world.session, app_settings, tmp_path), first, run_info=RUN_INFO
    )
    world.forecast(
        W_SG, CUTOFF + timedelta(minutes=30), "LOW", version=version, generated_at=CUTOFF + FIVE
    )
    world.bucket(W_SG, CUTOFF, "SEVERE")
    second = tmp_path / "second"
    stored_scoring.write_outputs(
        run(world.session, app_settings, tmp_path), second, run_info=RUN_INFO
    )

    assert folder_bytes(first) == folder_bytes(second)
    assert set(stored_scoring.OUTPUT_FILES) == set(folder_bytes(first))


# ---------------------------------------------------------------------
# S-10: persistence on the same rows
# ---------------------------------------------------------------------
def test_s10_persistence_uses_the_anchor_then_the_bucket_before_then_drops_the_row(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-10: anchor level; else anchor - 5 min; with neither, the row leaves model AND
    persistence."""
    version = world.version()
    first_target = T0
    second_target = T0 + timedelta(minutes=60)
    third_target = T0 + timedelta(minutes=120)
    world.bucket(W_SG, first_target - timedelta(minutes=30), "SEVERE")
    world.bucket(T_SG, first_target - timedelta(minutes=30), "LOW")  # another pair: never used
    world.bucket(W_SG, first_target, "LOW")
    world.bucket(W_SG, second_target - timedelta(minutes=35), "MODERATE")
    world.bucket(W_SG, second_target, "LOW")
    world.bucket(W_SG, third_target, "LOW")
    with_anchor = world.forecast(W_SG, first_target, "LOW", version=version)
    with_previous = world.forecast(W_SG, second_target, "LOW", version=version)
    without = world.forecast(W_SG, third_target, "LOW", version=version)

    result = run(world.session, app_settings, tmp_path)
    found = matched_by_id(result)

    assert found[with_anchor].persistence == "SEVERE"
    assert found[with_previous].persistence == "MODERATE"
    assert without not in found
    assert result.assignments[without] == ("excluded", "no_persistence")


# ---------------------------------------------------------------------
# S-14: waiting-time labels
# ---------------------------------------------------------------------
def test_s14_only_accepted_car_labels_of_the_target_bucket_score_a_waiting_time(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-14: one accepted car field timing scores; rejected, motorcycle, next bucket do not."""
    version = world.version()
    location = factories.get_location(world.session, "WOODLANDS")
    world.forecast(W_SG, T0, None, version=version, wait=Decimal("20.0"))
    common = {"location_id": location.id, "direction": "SG_TO_MY"}

    # Each wrong label has another waiting time, so a wrong filter changes the median.
    def at(seconds: int, wait_minutes: int) -> dict[str, Any]:
        observed = T0 + timedelta(seconds=seconds)
        return {"observed_at": observed, "cleared_at": observed + timedelta(minutes=wait_minutes)}

    labels: list[dict[str, Any]] = [
        {**at(60, 12), "quality_status": "accepted"},  # the one that counts: 12.00 min
        {**at(90, 50), "quality_status": "rejected", "reviewed_at": T0 + timedelta(hours=1)},
        {**at(120, 40), "quality_status": "accepted", "travel_mode": "motorcycle"},
        {**at(300 + 10, 30), "quality_status": "accepted"},  # the next bucket
    ]
    for values in labels:
        factories.make_wait_observation(world.session, **common, **values)

    result = run(world.session, app_settings, tmp_path)
    scored = [item for item in result.waits if item.rows_with_wait]

    assert len(scored) == 1
    assert (scored[0].table, scored[0].horizon) == ("random_forest", 30)
    assert scored[0].rows_with_wait == 1
    assert scored[0].rows_with_label == 1
    assert scored[0].metrics.mae == pytest.approx(8.0)  # |12.00 - 20.0|
    assert sum(count for *_, count in result.labels) == 4


def test_with_no_labels_the_waiting_time_answer_is_none(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """2.3 step 9: 0 accepted labels gives no waiting-time score, said plainly."""
    version = world.version()
    world.forecast(W_SG, T0, None, version=version, wait=Decimal("20.0"))

    result = run(world.session, app_settings, tmp_path)

    assert all(item.rows_with_label == 0 for item in result.waits)
    assert result.accepted_labels == 0


# ---------------------------------------------------------------------
# S-21b, S-22: confidence and check C-1
# ---------------------------------------------------------------------
def test_s21b_horizon_zero_rows_never_reach_the_confidence_table(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-21b: only matched +30/+60/+120 rows are counted."""
    version = world.version()
    world.bucket(W_SG, T0 - timedelta(minutes=30), "LOW")
    world.bucket(W_SG, T0, "LOW")
    world.forecast(W_SG, T0, "LOW", version=version, confidence="LOW")
    world.forecast(
        W_SG, T0, "LOW", version=version, horizon=0, basis=OBSERVED_PART, confidence="HIGH"
    )

    result = run(world.session, app_settings, tmp_path)
    rows = stored_scoring.confidence_rows(result.matched)

    assert {(item.horizon, item.pair, item.confidence_level, item.n) for item in rows} == {
        (30, "all", "LOW", 1),
        (30, "WOODLANDS/SG_TO_MY", "LOW", 1),
    }


def test_s22_c1_reports_a_disagreement_of_a_stored_observation(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-22: a stored +0 level that differs from the computed one is a disagreement."""
    version = world.version()
    world.bucket(W_SG, T0, "LOW")
    world.bucket(T_SG, T0, "HIGH")
    world.forecast(
        W_SG, T0, "HIGH", version=version, horizon=0, basis=OBSERVED_PART, confidence="HIGH"
    )
    world.forecast(
        T_SG, T0, "HIGH", version=version, horizon=0, basis=OBSERVED_PART, confidence="HIGH"
    )

    result = run(world.session, app_settings, tmp_path)

    assert result.c1.per_pair["WOODLANDS/SG_TO_MY"] == {
        "n": 1,
        "agree": 0,
        "disagree": 1,
        "no_level": 0,
    }
    assert result.c1.per_pair["TUAS/SG_TO_MY"] == {"n": 1, "agree": 1, "disagree": 0, "no_level": 0}
    assert result.c1.total() == {"n": 2, "agree": 1, "disagree": 1, "no_level": 0}
    assert [item[1:] for item in result.c1.disagreements] == [("WOODLANDS/SG_TO_MY", "HIGH", "LOW")]


# ---------------------------------------------------------------------
# S-24, C-5: rows written late
# ---------------------------------------------------------------------
def test_s24_c4_counts_a_row_created_after_generated_at_and_gives_persistence_both_ways(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """S-24: a late anchor row is counted; persistence is also given without it."""
    version = world.version()
    anchor = T0 - timedelta(minutes=30)
    generated = anchor + timedelta(minutes=8)
    world.bucket(W_SG, anchor - FIVE, "LOW", created_at=anchor)  # seen by the model
    world.bucket(W_SG, anchor, "SEVERE", created_at=generated + timedelta(minutes=1))  # late
    world.bucket(W_SG, T0, "SEVERE")
    row = world.forecast(W_SG, T0, "SEVERE", version=version, generated_at=generated)

    result = run(world.session, app_settings, tmp_path)
    item = matched_by_id(result)[row]

    assert result.c4_late_rows == 2  # both regions of the anchor bucket
    assert result.c4_rows_affected == 1
    assert item.late_rows == 2
    assert item.persistence == "SEVERE"
    assert item.persistence_visible == "LOW"
    entries = stored_scoring.score_entries(result.matched)
    assert any(entry.predictor == "persistence_visible" for entry in entries)


def test_c5_counts_rows_written_after_the_cutoff_for_buckets_before_it(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """C-5: created_at >= cutoff and observed_at < cutoff."""
    world.version()
    world.bucket(W_SG, CUTOFF - FIVE, "LOW", created_at=CUTOFF + timedelta(seconds=5))
    world.bucket(W_SG, CUTOFF - timedelta(minutes=10), "LOW", created_at=CUTOFF - FIVE)

    result = run(world.session, app_settings, tmp_path)

    assert result.c5_rows == 2


def test_c6_a_target_forecast_twice_is_counted_and_reported(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """Fix step, C-6: two stored forecasts of one target are both scored, and counted."""
    version = world.version()
    world.bucket(W_SG, T0 - timedelta(minutes=30), "LOW")
    world.bucket(W_SG, T0, "LOW")
    made = T0 - timedelta(minutes=22)
    world.forecast(W_SG, T0, "LOW", version=version, generated_at=made)
    world.forecast(W_SG, T0, "HIGH", version=version, generated_at=made + timedelta(seconds=40))

    result = run(world.session, app_settings, tmp_path)
    assert (result.c6_duplicate_groups, result.c6_duplicate_rows) == (1, 2)

    folder = tmp_path / "c6"
    stored_scoring.write_outputs(result, folder, run_info=RUN_INFO)
    report = (folder / "report.txt").read_text(encoding="utf-8")
    assert "C-6 targets forecast more than once" in report
    assert ": 1 target(s), 2 row(s)." in report
    summary = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert summary["c6_duplicate_groups"] == 1
    assert summary["c6_duplicate_rows"] == 2


# ---------------------------------------------------------------------
# C-3: thresholds and references against the artifact files
# ---------------------------------------------------------------------
def write_artifact(folder: Path, world: World, thresholds: tuple[float, float, float]) -> None:
    """MADE-UP references.json and class_thresholds.json in an artifact folder."""
    folder.mkdir(parents=True)
    regions = [
        {"region_key": key, "n_ref": 10.0, "g_ref": 0.5}
        for pair in world.regions
        for key in world.keys(pair)
    ]
    (folder / "references.json").write_text(json.dumps({"regions": regions}), encoding="utf-8")
    pairs = [
        {"location_code": code, "direction": direction, "thresholds": list(thresholds)}
        for code, direction in world.regions
    ]
    (folder / "class_thresholds.json").write_text(json.dumps({"pairs": pairs}), encoding="utf-8")


def test_c3_compares_the_database_thresholds_with_the_artifact_files(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """C-3: equal, different, and no artifact file to compare."""
    same = world.version()
    other = world.version(model_type="historical_average")
    missing = world.version(model_type="lstm")
    write_artifact(tmp_path / "models" / same.artifact_path, world, THRESHOLDS)
    write_artifact(tmp_path / "models" / other.artifact_path, world, (21.0, 40.0, 60.0))
    for version in (same, other):
        world.forecast(W_SG, T0, "LOW", version=version)
    world.forecast(W_SG, T0, "LOW", version=missing, method="lstm")

    result = run(world.session, app_settings, tmp_path)
    versions = result.thresholds["versions"]

    assert versions[str(same.id)]["pairs"]["WOODLANDS/SG_TO_MY"]["thresholds_compare"] == "equal"
    assert set(versions[str(same.id)]["pairs"]["WOODLANDS/SG_TO_MY"]["regions"].values()) >= {
        "equal"
    }
    assert (
        versions[str(other.id)]["pairs"]["WOODLANDS/SG_TO_MY"]["thresholds_compare"] == "different"
    )
    assert versions[str(missing.id)]["artifact"] == "no artifact file to compare"
    # The three made-up versions hold the SAME thresholds in the database.
    assert result.thresholds["versions_share_thresholds"] is True


# ---------------------------------------------------------------------
# S-17, S-17b: the read-only snapshot and provenance inside it
# ---------------------------------------------------------------------
def test_s17_the_snapshot_is_read_only_in_every_layer(
    migrated_engine: Engine, app_settings: Settings
) -> None:
    """S-17: both SHOW checks are on, the level is repeatable read, and an INSERT raises."""
    with readonly.read_only_snapshot(app_settings) as snapshot:
        isolation = snapshot.connection.execute(text("SHOW transaction_isolation")).scalar_one()
        with pytest.raises(DBAPIError) as caught:
            snapshot.connection.execute(text("INSERT INTO api_collection_logs DEFAULT VALUES"))

    assert snapshot.read_only_checks == {
        "default_transaction_read_only": "on",
        "transaction_read_only": "on",
    }
    assert snapshot.database_name == "causeway_traffic_test"
    assert isolation == "repeatable read"
    assert "read-only transaction" in str(caught.value.orig)


def test_s17_a_writable_connection_fails_the_show_check(migrated_engine: Engine) -> None:
    """S-17: SHOW not on stops with exit 2 before any read."""
    with migrated_engine.connect() as connection:
        with pytest.raises(StartupRefused) as caught:
            readonly.assert_read_only(connection)
        connection.rollback()
    assert caught.value.exit_code == 2


def test_s17b_a_provenance_result_other_than_pass_stops_the_run(
    migrated_engine: Engine,
    app_settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S-17b: provenance inside the snapshot not PASS: exit 2, nothing written."""

    def failed(session: Session, settings: Settings, *, database_name: str) -> Any:
        return provenance_check.ProvenanceResult(
            passed=False,
            demo_mode=False,
            database_name=database_name,
            counts={"madeup": 1},
            reasons=("madeup: 1 synthetic row(s)",),
        )

    monkeypatch.setattr(provenance_check, "check", failed)
    monkeypatch.setattr(stored_scoring, "load_peak_hours", lambda settings, folder: dict(PEAKS))
    folder = tmp_path / "out"

    code = stored_scoring.main(
        ["--cutoff", "2026-11-01T05:00:00Z", "--output-dir", str(folder)], settings=app_settings
    )

    assert code == 2
    assert not folder.exists()


def test_main_on_the_test_database_writes_every_file(
    migrated_engine: Engine,
    app_settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.8: a full run on the (committed, seeded) test database: exit 0 and the nine files."""
    monkeypatch.setattr(stored_scoring, "load_peak_hours", lambda settings, folder: dict(PEAKS))
    folder = tmp_path / "out"

    code = stored_scoring.main(
        ["--cutoff", "2026-11-01T05:00:00Z", "--output-dir", str(folder)], settings=app_settings
    )

    assert code == 0
    names = {path.name for path in folder.iterdir()}
    assert names == set(stored_scoring.OUTPUT_FILES)
    info = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert info["read_only_checks"] == {
        "default_transaction_read_only": "on",
        "transaction_read_only": "on",
    }
    assert info["provenance_in_snapshot"]["result"] == "PASS"
    assert info["database_name"] == "causeway_traffic_test"
    assert "postgresql" not in (folder / "run.json").read_text(encoding="utf-8")


def test_a_cutoff_later_than_the_database_time_is_refused(
    migrated_engine: Engine,
    app_settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.2: a cutoff in the future of the snapshot is refused (exit 2), nothing written."""
    monkeypatch.setattr(stored_scoring, "load_peak_hours", lambda settings, folder: dict(PEAKS))
    folder = tmp_path / "out"

    code = stored_scoring.main(
        ["--cutoff", "2099-01-01T00:00:00Z", "--output-dir", str(folder)], settings=app_settings
    )

    assert code == 2
    assert not folder.exists()


def test_the_report_says_the_plain_sentences(
    world: World, app_settings: Settings, tmp_path: Path
) -> None:
    """2.8: the report states the cutoff, both tables, the checks, 0 labels and the warnings."""
    model = world.version()
    fallback = world.version(model_type="historical_average", thresholds=(0.0, 30.0, 60.0))
    for minutes in range(-30, 60, 5):
        level = "MODERATE" if minutes < 0 or minutes % 10 == 0 else "HIGH"
        world.bucket(W_SG, T0 + timedelta(minutes=minutes), level)
    for minutes in range(0, 60, 5):
        start = T0 + timedelta(minutes=minutes)
        world.forecast(W_SG, start, "HIGH", version=model, confidence="HIGH")
        world.forecast(W_SG, start, "MODERATE", version=fallback, confidence="LOW")
    world.forecast(W_SG, T0, "MODERATE", version=model, horizon=0, basis=OBSERVED_PART)

    folder = tmp_path / "report"
    stored_scoring.write_outputs(
        run(world.session, app_settings, tmp_path), folder, run_info=RUN_INFO
    )
    report = (folder / "report.txt").read_text(encoding="utf-8")

    for sentence in (
        "Cutoff: 2030-03-04T05:00:00Z (2030-03-04 13:00 SGT).",
        "random_forest: the serving forecaster's real forecasts.",
        "historical_average: historical-average forecasts served before the Random Forest",
        "INCONCLUSIVE (n < 30)",
        "C-1 stored +0 observation levels against the levels computed here: n=1",
        "C-5 is 0: a re-run with the same cutoff is expected to give the same numbers.",
        "No waiting-time score: 0 accepted labels, 0 forecast rows with a waiting time.",
        "LOW needs a score of exactly 0, so LOW is almost impossible there.",
        "The congestion score is a proxy from 0 to 100, never a waiting time.",
    ):
        assert sentence in report
    scores = (folder / "scores.csv").read_text(encoding="utf-8").splitlines()
    assert scores[0] == (
        "table,method,model_version_id,horizon,scope,key,predictor,n,accuracy,f1_macro,"
        "classes_in_mean,conclusive"
    )
