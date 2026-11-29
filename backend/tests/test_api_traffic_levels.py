"""Tests of the read-time congestion level in the /traffic answers (Phase 8 contract section 5).

GET /api/v1/traffic/current, /api/v1/traffic/{checkpoint_id} and
/api/v1/traffic/{checkpoint_id}/history.

traffic_records stores a congestion score, never a class. Since Phase 8 a
class is worked out when the rows are READ (database_design 4.4):

- with NO serving forecaster every field is exactly as in Phase 5 (the
  provisional level of the rows' own detector version), and level_rule says
  "provisional_detector" (TR8-2, TR8-6);
- with a serving forecaster of this data source the stored score is NOT used:
  the score of each region row is recomputed with the forecaster's references,
  the region scores are averaged and the mean is classified with the
  forecaster's thresholds; the level is not provisional and names the
  forecaster (TR8-3 to TR8-6, LV-6, LV-7).

Every region, frame, detector version, forecaster version and traffic row
below is a MADE-UP test input, written inside the rolled-back test
transaction. The references, weights and thresholds are made up as well:
none is a project value. The stored scores are set on purpose to values the
recomputation cannot give, so a test sees which score was used. The request
clock is fixed at P8_NOW through the get_now override; no test sleeps.
Every test here needs the test database (mark "db").
"""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.models import CameraRegion, ModelVersion, TrafficImage, TrafficRecord
from app.repositories import traffic_records as traffic_records_repo
from tests import factories
from tests.api_fixtures import api_url
from tests.collection_fixtures import use_api_settings
from tests.cv_fixtures import CV_ENV_NAMES

pytestmark = pytest.mark.db

P8_NOW: Final[datetime] = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
FRESH: Final[datetime] = P8_NOW - timedelta(minutes=2)  # inside the 900 s "current" window
MAX_AGE_SECONDS: Final[int] = 900

P7_ENV_NAMES: Final[tuple[str, ...]] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
)

# MADE-UP scoring values (the ml_plan 3 formula; none is a project value).
WEIGHTS: Final[dict[str, float]] = {"density": 0.5, "count": 0.25, "spacing": 0.25}
N_REF: Final[float] = 10.0
G_REF: Final[float] = 1.0
THRESHOLDS: Final[list[float]] = [20.0, 40.0, 60.0]
DETECTION: Final[dict[str, Any]] = {"model": "madeup-p8-detector", "imgsz": 1280, "conf": 0.25}
OTHER_DETECTION: Final[dict[str, Any]] = {"model": "madeup-p8-detector", "imgsz": 640, "conf": 0.5}
REFERENCE_PERIOD: Final[dict[str, str]] = {
    "start": "2026-09-01T00:00:00+00:00",
    "end": "2026-10-01T00:00:00+00:00",
}
# A stored score the recomputation never gives: the tests see which score was used.
STORED_SCORE: Final[float] = 5.0

# Section 4.6.1 notes, typed from the contract.
NOTE_SERVING: Final[str] = (
    "Levels are worked out when the rows are read, from a score recomputed with the references "
    "and class thresholds of the serving forecaster {label}; the stored score is not used."
)
NOTE_PROVISIONAL: Final[str] = (
    "No serving forecaster: a level is shown only from the provisional thresholds of the rows' "
    "own detector version, and it is marked provisional."
)
PROVISIONAL_RULE: Final[dict[str, Any]] = {
    "rule": "provisional_detector",
    "serving_model_version": None,
    "training_data_source": None,
    "note": NOTE_PROVISIONAL,
}
# Made-up test input: region geometry (the API never reads it).
MADEUP_POLYGON: Final[list[list[float]]] = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
MADEUP_LANE_AXIS: Final[list[list[float]]] = [[0.5, 0.2], [0.5, 0.8]]


def score_of(*, total: int, density: float, spacing: float | None) -> float:
    """The ml_plan 3 score, written out again: 100 * (w_d*o + w_c*q + w_s*s), clipped."""
    count_part = min(1.0, total / N_REF)
    spacing_part = 0.0 if spacing is None else 1.0 - min(1.0, spacing / G_REF)
    raw = 100.0 * (
        WEIGHTS["density"] * density
        + WEIGHTS["count"] * count_part
        + WEIGHTS["spacing"] * spacing_part
    )
    return min(100.0, max(0.0, raw))


# MADE-UP row values of the two regions; the numbers are exact in binary (REAL column).
ROW_A: Final[dict[str, Any]] = {"total": 5, "density": 0.5, "spacing": 0.25}
ROW_B: Final[dict[str, Any]] = {"total": 10, "density": 0.25, "spacing": 0.5}
SCORE_A: Final[float] = score_of(**ROW_A)  # 56.25
SCORE_B: Final[float] = score_of(**ROW_B)  # 50.0
BLOCK_SCORE: Final[float] = (SCORE_A + SCORE_B) / 2  # 53.125 -> HIGH with 20/40/60


# ---------------------------------------------------------------------
# Fixture and helpers
# ---------------------------------------------------------------------
@pytest.fixture
def levels_api(
    api_app: FastAPI,
    db_session: Session,
    make_collector_settings: Callable[..., Settings],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> FastAPI:
    """The /traffic endpoints read test settings (every folder in tmp_path) at P8_NOW.

    traffic_records and camera_regions are emptied inside the test's own
    transaction (both are empty after the rebuild anyway); the delete is undone
    with everything else when the test ends.
    """
    for name in (*CV_ENV_NAMES, *P7_ENV_NAMES, "DEMO_MODE"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    settings = make_collector_settings(
        label_pool_dir=str(tmp_path / "pool"),
        ultralytics_config_dir=str(tmp_path / "ultralytics"),
        traffic_current_max_age_seconds=MAX_AGE_SECONDS,
        predictions_max_age_seconds=900,
    )
    use_api_settings(api_app, settings)
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW
    db_session.execute(delete(TrafficRecord))
    db_session.execute(delete(CameraRegion))
    db_session.commit()
    return api_app


def add_region(session: Session, camera: str, *, direction: str = "SG_TO_MY") -> CameraRegion:
    """A MADE-UP confirmed, active region on this seeded camera."""
    camera_row = factories.get_camera(session, camera)
    return factories.make_camera_region(
        session,
        camera_id=camera_row.id,
        location_id=camera_row.location_id,
        direction=direction,
        is_confirmed=True,
        is_active=True,
        name=f"madeup_p8_region_{factories.next_number()}",
        polygon=MADEUP_POLYGON,
        lane_axis=MADEUP_LANE_AXIS,
    )


def key_of(camera: str, region: CameraRegion) -> str:
    """The reference key of a region: "<source_camera_id>/<region name>"."""
    return f"{camera}/{region.name}"


def scoring_block(keys: list[str], thresholds: Mapping[str, Any]) -> dict[str, Any]:
    """A MADE-UP scoring block in the parse_scoring shape."""
    return {
        "weights": dict(WEIGHTS),
        "references": {key: {"n_ref": N_REF, "g_ref": G_REF} for key in keys},
        "provisional_thresholds": dict(thresholds),
        "reference_period": dict(REFERENCE_PERIOD),
    }


def add_detector(
    session: Session,
    *,
    detection: Mapping[str, Any] = DETECTION,
    scoring: dict[str, Any] | None = None,
) -> ModelVersion:
    """A MADE-UP detector version; with `scoring` it has a provisional scoring block."""
    hyperparameters: dict[str, Any] = {"detection": dict(detection)}
    if scoring is not None:
        hyperparameters["scoring"] = scoring
    return factories.make_model_version(
        session,
        model_type="detector",
        version=f"madeup-p8-detector-{factories.next_number()}",
        hyperparameters=hyperparameters,
    )


def add_forecaster(
    session: Session,
    *,
    thresholds_block: Any,
    source: str = "real",
    detection: Mapping[str, Any] | None = DETECTION,
) -> ModelVersion:
    """A MADE-UP serving random_forest version whose hyperparameters["thresholds"] is
    `thresholds_block` (the Phase 7 shape when it is built with forecaster_thresholds)."""
    hyperparameters: dict[str, Any] = {"thresholds": thresholds_block}
    if detection is not None:
        hyperparameters["detection"] = dict(detection)
    return factories.make_model_version(
        session,
        model_type="random_forest",
        version=f"madeup-p8-rf-{factories.next_number()}",
        training_data_source=source,
        is_active=True,
        is_serving=True,
        hyperparameters=hyperparameters,
    )


def forecaster_thresholds(
    keys: list[str], thresholds: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The Phase 7 "thresholds" block: scoring, class_threshold_status and saturation."""
    pairs = {"WOODLANDS": {"SG_TO_MY": list(THRESHOLDS)}} if thresholds is None else thresholds
    return {
        "scoring": scoring_block(keys, pairs),
        "class_threshold_status": [
            {"location_code": code, "direction": direction, "status": "ok"}
            for code, by_direction in pairs.items()
            for direction in by_direction
        ],
        "saturation": {"rule": "any_saturated in the latest complete bucket", "cap": "MEDIUM"},
    }


def frame(
    session: Session,
    camera_db_id: int,
    captured_at: datetime,
    *,
    width: int = 1920,
    height: int = 1080,
) -> TrafficImage:
    """The MADE-UP frame of this camera at this time; inserted on first use."""
    statement = select(TrafficImage).where(
        TrafficImage.camera_id == camera_db_id, TrafficImage.captured_at == captured_at
    )
    found = session.execute(statement).scalar_one_or_none()
    if found is not None:
        return found
    return factories.make_traffic_image(
        session,
        camera_id=camera_db_id,
        captured_at=captured_at,
        status="processed",
        width=width,
        height=height,
    )


def add_row(
    session: Session,
    region: CameraRegion,
    detector: ModelVersion,
    observed_at: datetime,
    *,
    total: int,
    density: float,
    spacing: float | None,
    score: float | None = STORED_SCORE,
    width: int = 1920,
    height: int = 1080,
) -> TrafficRecord:
    """A MADE-UP REAL row of `total` cars with a STORED score that is not recomputed."""
    return traffic_records_repo.add_traffic_record(
        session,
        region=region,
        data_source="real",
        image=frame(session, region.camera_id, observed_at, width=width, height=height),
        detector_model_version_id=detector.id,
        car_count=total,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        vehicle_density=density,
        median_spacing=spacing,
        is_saturated=False,
        congestion_score=score,
        mean_detection_confidence=0.75,
    )


class Woodlands:
    """The two MADE-UP WOODLANDS SG_TO_MY regions (cameras 2701 and 2702) and their keys."""

    def __init__(self, session: Session) -> None:
        self.region_a = add_region(session, "2701")
        self.region_b = add_region(session, "2702")
        self.key_a = key_of("2701", self.region_a)
        self.key_b = key_of("2702", self.region_b)
        self.keys = [self.key_a, self.key_b]

    def add_current_rows(
        self, session: Session, detector: ModelVersion, *, score: float | None = STORED_SCORE
    ) -> None:
        """One current row per region (ROW_A, ROW_B) at FRESH, both with this STORED score."""
        add_row(session, self.region_a, detector, FRESH, **ROW_A, score=score)
        add_row(
            session, self.region_b, detector, FRESH + timedelta(seconds=5), **ROW_B, score=score
        )


def get_json(client: TestClient, path: str) -> dict[str, Any]:
    """GET a /traffic route without a token; the answer must be 200."""
    response = client.get(api_url(path))
    assert response.status_code == 200, response.text
    return response.json()


def current_block(body: dict[str, Any], code: str, direction: str = "SG_TO_MY") -> dict[str, Any]:
    """The direction block of one checkpoint in a /traffic/current answer."""
    (checkpoint,) = [item for item in body["checkpoints"] if item["checkpoint_code"] == code]
    (block,) = [item for item in checkpoint["directions"] if item["direction"] == direction]
    return block


def checkpoint_block(body: dict[str, Any], direction: str = "SG_TO_MY") -> dict[str, Any]:
    """The direction block of a /traffic/{checkpoint_id} answer."""
    (block,) = [item for item in body["checkpoint"]["directions"] if item["direction"] == direction]
    return block


def region_scores(block: dict[str, Any]) -> dict[str, float | None]:
    """region name -> congestion_score of each reading of a block."""
    return {reading["region_name"]: reading["congestion_score"] for reading in block["regions"]}


def serving_rule_of(version: ModelVersion) -> dict[str, Any]:
    """The level_rule a serving forecaster gives (SCH-1)."""
    label = f"random_forest/{version.version}"
    return {
        "rule": "serving_forecaster",
        "serving_model_version": label,
        "training_data_source": "real",
        "note": NOTE_SERVING.format(label=label),
    }


# ---------------------------------------------------------------------
# P8A-30: no serving forecaster -> Phase 5 unchanged, rule named
# ---------------------------------------------------------------------
def test_p8a30_without_a_serving_forecaster_the_phase5_rule_applies_and_is_named(
    levels_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-30 (TR8-2, TR8-6, LV-1): with no serving row the block keeps the Phase 5 rule: the
    mean STORED score (50.0), the provisional level of the rows' own detector version
    (MADE-UP thresholds 20/40/60 -> HIGH, marked provisional, "detector/<version>"), the
    stored region scores; the three answers say "provisional_detector" with its note."""
    woodlands = Woodlands(db_session)
    detector = add_detector(
        db_session,
        scoring=scoring_block(woodlands.keys, {"WOODLANDS": {"SG_TO_MY": list(THRESHOLDS)}}),
    )
    detector_label = f"detector/{detector.version}"
    woodlands.add_current_rows(db_session, detector, score=50.0)
    region_names = (woodlands.region_a.name, woodlands.region_b.name)
    db_session.commit()

    # Rule (contract TR8-2): no serving row -> every field as in Phase 5.
    current = get_json(client, "/traffic/current")
    one = get_json(client, "/traffic/WOODLANDS")
    history = get_json(client, "/traffic/WOODLANDS/history?hours=1&direction=SG_TO_MY")

    for block in (current_block(current, "WOODLANDS"), checkpoint_block(one)):
        assert block["status"] == "ok"
        assert block["congestion_score"] == 50.0
        assert block["congestion_level"] == "HIGH"
        assert block["level_is_provisional"] is True
        assert block["level_unavailable_reason"] is None
        assert block["thresholds_version"] == detector_label
        assert region_scores(block) == {region_names[0]: 50.0, region_names[1]: 50.0}
    paired = current_block(current, "JB_CIQ")["paired_estimate"]
    assert (paired["congestion_level"], paired["level_is_provisional"]) == ("HIGH", True)
    (bucket,) = history["directions"][0]["buckets"]
    assert (bucket["congestion_level"], bucket["level_is_provisional"]) == ("HIGH", True)
    assert bucket["congestion_score"] == 50.0
    assert bucket["thresholds_version"] == detector_label
    for body in (current, one, history):
        assert body["level_rule"] == PROVISIONAL_RULE
        assert list(body)[-1] == "level_rule"


# ---------------------------------------------------------------------
# P8A-31: a serving forecaster -> the recomputed score and its level
# ---------------------------------------------------------------------
def test_p8a31_the_serving_forecaster_recomputes_the_scores_and_names_its_version(
    levels_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-31 (TR8-3, TR8-6, LV-6, roadmap exit 7): a MADE-UP serving forecaster with
    references for both confirmed WOODLANDS SG_TO_MY regions -> the block score is the mean of
    the RECOMPUTED region scores (53.125, not the stored 5.0), the level is HIGH from the
    forecaster's thresholds, not provisional, thresholds_version "random_forest/<version>",
    and each reading carries its recomputed region score; level_rule names the forecaster."""
    woodlands = Woodlands(db_session)
    detector = add_detector(db_session)
    forecaster = add_forecaster(db_session, thresholds_block=forecaster_thresholds(woodlands.keys))
    woodlands.add_current_rows(db_session, detector)
    expected_rule = serving_rule_of(forecaster)
    label = expected_rule["serving_model_version"]
    names = (woodlands.region_a.name, woodlands.region_b.name)
    db_session.commit()

    # Rule (contract TR8-3): the stored score is not used under the serving rule.
    current = get_json(client, "/traffic/current")
    one = get_json(client, "/traffic/WOODLANDS")

    for block in (current_block(current, "WOODLANDS"), checkpoint_block(one)):
        assert block["status"] == "ok"
        assert block["congestion_score"] == pytest.approx(BLOCK_SCORE, abs=1e-9)
        assert block["congestion_score"] != STORED_SCORE
        assert block["congestion_level"] == "HIGH"
        assert block["level_is_provisional"] is False
        assert block["level_unavailable_reason"] is None
        assert block["thresholds_version"] == label
        scores = region_scores(block)
        assert scores[names[0]] == pytest.approx(SCORE_A, abs=1e-9)
        assert scores[names[1]] == pytest.approx(SCORE_B, abs=1e-9)
        # Counts are unchanged: they come from the same rows.
        assert block["counts"]["total"] == ROW_A["total"] + ROW_B["total"]
    assert current["level_rule"] == expected_rule
    assert one["level_rule"] == expected_rule
    # A pair without regions keeps its Phase 5 reason under the serving rule too.
    tuas = current_block(current, "TUAS")
    assert (tuas["status"], tuas["level_unavailable_reason"]) == (
        "no_confirmed_region",
        "no_confirmed_region",
    )


def test_p8a31_a_score_on_a_threshold_belongs_to_the_lower_class(
    levels_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-31 (LV-6 step 7): with MADE-UP thresholds whose middle value equals the block score
    (53.125), the level is MODERATE, the lower class (scoring.classify_score)."""
    woodlands = Woodlands(db_session)
    detector = add_detector(db_session)
    add_forecaster(
        db_session,
        thresholds_block=forecaster_thresholds(
            woodlands.keys, {"WOODLANDS": {"SG_TO_MY": [20.0, BLOCK_SCORE, 70.0]}}
        ),
    )
    woodlands.add_current_rows(db_session, detector)
    db_session.commit()

    # Rule (contract LV-6): a score equal to a threshold belongs to the lower class.
    block = current_block(get_json(client, "/traffic/current"), "WOODLANDS")

    assert block["congestion_score"] == pytest.approx(BLOCK_SCORE, abs=1e-9)
    assert block["congestion_level"] == "MODERATE"


# ---------------------------------------------------------------------
# P8A-32: regions_changed, rows_not_like_training, no_thresholds
# ---------------------------------------------------------------------
def test_p8a32_a_region_confirmed_after_training_gives_regions_changed(
    levels_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-32 (TR8-3, TR8-9, LV-6 case 3): a third MADE-UP confirmed region (camera 2704)
    that the forecaster has no reference for -> "regions_changed", no level, no block score;
    its reading has no score while the two trained regions keep their recomputed scores."""
    woodlands = Woodlands(db_session)
    detector = add_detector(db_session)
    add_forecaster(db_session, thresholds_block=forecaster_thresholds(woodlands.keys))
    woodlands.add_current_rows(db_session, detector)
    new_region = add_region(db_session, "2704")
    add_row(db_session, new_region, detector, FRESH + timedelta(seconds=10), **ROW_A)
    names = (woodlands.region_a.name, woodlands.region_b.name, new_region.name)
    db_session.commit()

    # Rule (contract LV-6): the confirmed regions are not the trained ones.
    block = current_block(get_json(client, "/traffic/current"), "WOODLANDS")

    assert block["status"] == "ok"
    assert block["congestion_level"] is None
    assert block["level_unavailable_reason"] == "regions_changed"
    assert block["congestion_score"] is None
    assert block["thresholds_version"] is None
    assert block["level_is_provisional"] is False
    scores = region_scores(block)
    assert scores[names[0]] == pytest.approx(SCORE_A, abs=1e-9)
    assert scores[names[1]] == pytest.approx(SCORE_B, abs=1e-9)
    assert scores[names[2]] is None


@pytest.mark.parametrize("unlike", ["frame_1280x720", "other_detection_settings"])
def test_p8a32_a_newest_frame_unlike_training_gives_rows_not_like_training(
    levels_api: FastAPI, client: TestClient, db_session: Session, unlike: str
) -> None:
    """P8A-32 (TR8-3, TR8-9, LV-5, LV-6 case 4): region B's newest row is on a 1280x720 frame,
    or comes from a detector version with other detection settings -> the current block
    answers "rows_not_like_training" with no level and no block score."""
    woodlands = Woodlands(db_session)
    detector = add_detector(db_session)
    add_forecaster(db_session, thresholds_block=forecaster_thresholds(woodlands.keys))
    add_row(db_session, woodlands.region_a, detector, FRESH, **ROW_A)
    if unlike == "frame_1280x720":
        add_row(db_session, woodlands.region_b, detector, FRESH, **ROW_B, width=1280, height=720)
    else:
        other = add_detector(db_session, detection=OTHER_DETECTION)
        add_row(db_session, woodlands.region_b, other, FRESH + timedelta(seconds=5), **ROW_B)
    db_session.commit()

    # Rule (contract LV-6): a row not made like the training rows gives no level.
    block = current_block(get_json(client, "/traffic/current"), "WOODLANDS")

    assert block["status"] == "ok"
    assert block["congestion_level"] is None
    assert block["level_unavailable_reason"] == "rows_not_like_training"
    assert block["congestion_score"] is None
    assert block["level_is_provisional"] is False


def test_p8a32_a_pair_without_thresholds_gives_no_thresholds_with_the_score(
    levels_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-32 (LV-6 case 6, LV-3): the MADE-UP forecaster has thresholds for TUAS only -> the
    WOODLANDS block has the recomputed score but no level, reason "no_thresholds"."""
    woodlands = Woodlands(db_session)
    detector = add_detector(db_session)
    add_forecaster(
        db_session,
        thresholds_block=forecaster_thresholds(
            woodlands.keys, {"TUAS": {"SG_TO_MY": list(THRESHOLDS)}}
        ),
    )
    woodlands.add_current_rows(db_session, detector)
    db_session.commit()

    # Rule (contract LV-6): only pairs with "ok" thresholds get a level.
    block = current_block(get_json(client, "/traffic/current"), "WOODLANDS")

    assert block["congestion_level"] is None
    assert block["level_unavailable_reason"] == "no_thresholds"
    assert block["congestion_score"] == pytest.approx(BLOCK_SCORE, abs=1e-9)
    assert block["thresholds_version"] is None


# ---------------------------------------------------------------------
# P8A-33: JB_CIQ copies the WOODLANDS level
# ---------------------------------------------------------------------
def test_p8a33_jb_ciq_copies_the_serving_level_of_woodlands_as_a_paired_estimate(
    levels_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-33 (TR8-4, API-10): JB_CIQ SG_TO_MY has no cameras; its paired_estimate copies the
    WOODLANDS serving level (HIGH, not provisional, the forecaster's thresholds_version,
    observed_to) with confidence LOW, and the block itself has no count or score."""
    woodlands = Woodlands(db_session)
    detector = add_detector(db_session)
    forecaster = add_forecaster(db_session, thresholds_block=forecaster_thresholds(woodlands.keys))
    woodlands.add_current_rows(db_session, detector)
    label = f"random_forest/{forecaster.version}"
    db_session.commit()

    # Rule (contract TR8-4): the paired block copies the pair's level.
    current = get_json(client, "/traffic/current")
    one = get_json(client, "/traffic/JB_CIQ")

    expected = {
        "basis": "paired_estimate",
        "source_checkpoint": "WOODLANDS",
        "congestion_level": "HIGH",
        "level_is_provisional": False,
        "level_unavailable_reason": None,
        "thresholds_version": label,
        "observed_to": current_block(current, "WOODLANDS")["observed_to"],
        "confidence": "LOW",
    }
    for block in (current_block(current, "JB_CIQ"), checkpoint_block(one)):
        assert block["status"] == "no_camera"
        assert block["paired_estimate"] == expected
        assert block["counts"] is None and block["congestion_score"] is None
    assert one["level_rule"] == serving_rule_of(forecaster)


# ---------------------------------------------------------------------
# P8A-34: history buckets with the serving rule; a synthetic forecaster is not used
# ---------------------------------------------------------------------
B1: Final[datetime] = datetime(2026, 11, 20, 3, 35, tzinfo=UTC)  # a complete bucket
B2: Final[datetime] = datetime(2026, 11, 20, 3, 50, tzinfo=UTC)  # an incomplete bucket
# MADE-UP: a later row of region A in B1 on a 1280x720 frame (not like training).
ROW_A_UNLIKE: Final[dict[str, Any]] = {"total": 1, "density": 0.125, "spacing": 1.0}


def test_p8a34_history_buckets_keep_the_latest_like_training_row_and_use_the_serving_rule(
    levels_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-34 (TR8-5, LV-7): in bucket B1 region A has an earlier 1920x1080 row and a LATER
    1280x720 row; the like-training (earlier) row is kept, so the bucket score is the mean of
    A's and B's recomputed scores (53.125, HIGH) and the counts are those of the kept rows
    (15); bucket B2 has only region B: incomplete, no score, no level; level_rule names the
    forecaster."""
    woodlands = Woodlands(db_session)
    detector = add_detector(db_session)
    forecaster = add_forecaster(db_session, thresholds_block=forecaster_thresholds(woodlands.keys))
    add_row(db_session, woodlands.region_a, detector, B1 + timedelta(seconds=30), **ROW_A)
    add_row(
        db_session,
        woodlands.region_a,
        detector,
        B1 + timedelta(seconds=60),
        **ROW_A_UNLIKE,
        width=1280,
        height=720,
    )
    add_row(db_session, woodlands.region_b, detector, B1 + timedelta(seconds=40), **ROW_B)
    add_row(db_session, woodlands.region_b, detector, B2 + timedelta(seconds=20), **ROW_B)
    label = f"random_forest/{forecaster.version}"
    db_session.commit()

    # Rule (contract TR8-5, LV-7): the latest LIKE-TRAINING row of each region is kept.
    body = get_json(client, "/traffic/WOODLANDS/history?hours=1&direction=SG_TO_MY")

    (direction,) = body["directions"]
    first, second = direction["buckets"]
    assert datetime.fromisoformat(first["bucket_start"]) == B1
    assert first["is_complete"] is True
    assert first["congestion_score"] == pytest.approx(BLOCK_SCORE, abs=1e-9)
    assert first["congestion_level"] == "HIGH"
    assert first["level_is_provisional"] is False
    assert first["level_unavailable_reason"] is None
    assert first["thresholds_version"] == label
    assert first["counts"]["total"] == ROW_A["total"] + ROW_B["total"]
    assert datetime.fromisoformat(second["bucket_start"]) == B2
    assert second["is_complete"] is False
    assert second["congestion_score"] is None
    assert second["congestion_level"] is None
    assert second["level_unavailable_reason"] == "incomplete"
    assert second["level_is_provisional"] is False
    assert body["level_rule"] == serving_rule_of(forecaster)


@pytest.mark.usefixtures("no_synthetic_left")
def test_p8a34_a_synthetic_serving_forecaster_is_not_used_in_test_mode(
    levels_api: FastAPI, client: TestClient, db_session: Session
) -> None:
    """P8A-34 (LV-2, TR8-1, TR8-2, TST8-3): a MADE-UP serving forecaster trained on SYNTHETIC
    rows is not of this process's data source ("real" in test mode): it is ignored, the
    Phase 5 provisional rule applies (stored score 50.0, provisional HIGH from the detector)
    and level_rule says "provisional_detector"."""
    # Rule (contract TST8-3): the synthetic version lives only in this rolled-back transaction.
    woodlands = Woodlands(db_session)
    detector = add_detector(
        db_session,
        scoring=scoring_block(woodlands.keys, {"WOODLANDS": {"SG_TO_MY": list(THRESHOLDS)}}),
    )
    add_forecaster(
        db_session, thresholds_block=forecaster_thresholds(woodlands.keys), source="synthetic"
    )
    add_row(db_session, woodlands.region_a, detector, FRESH, **ROW_A, score=50.0)
    add_row(db_session, woodlands.region_b, detector, FRESH, **ROW_B, score=50.0)
    detector_label = f"detector/{detector.version}"
    db_session.commit()

    # Rule (contract LV-2): a serving row of another data source gives no rule.
    current = get_json(client, "/traffic/current")
    history = get_json(client, "/traffic/WOODLANDS/history?hours=1&direction=SG_TO_MY")

    block = current_block(current, "WOODLANDS")
    assert block["congestion_score"] == 50.0
    assert (block["congestion_level"], block["level_is_provisional"]) == ("HIGH", True)
    assert block["thresholds_version"] == detector_label
    assert set(region_scores(block).values()) == {50.0}
    (bucket,) = history["directions"][0]["buckets"]
    assert (bucket["congestion_level"], bucket["level_is_provisional"]) == ("HIGH", True)
    assert current["level_rule"] == PROVISIONAL_RULE
    assert history["level_rule"] == PROVISIONAL_RULE


# ---------------------------------------------------------------------
# P8A-35: an unreadable thresholds block
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "thresholds_block",
    [
        {"scoring": {"weights": "madeup-not-an-object"}},
        "madeup-not-an-object",
        {"class_threshold_status": []},
    ],
    ids=["invalid_scoring", "not_an_object", "no_scoring_key"],
)
def test_p8a35_an_unreadable_thresholds_block_gives_thresholds_invalid(
    levels_api: FastAPI, client: TestClient, db_session: Session, thresholds_block: Any
) -> None:
    """P8A-35 (LV-2, LV-6 case 2, TR8-3): a MADE-UP serving forecaster whose
    hyperparameters["thresholds"] is not a readable scoring block -> the block answers
    "thresholds_invalid" with no level and no score, no reading has a score (no reference
    can be read), and level_rule still names the serving forecaster."""
    woodlands = Woodlands(db_session)
    detector = add_detector(db_session)
    forecaster = add_forecaster(db_session, thresholds_block=thresholds_block)
    woodlands.add_current_rows(db_session, detector)
    db_session.commit()

    # Rule (contract LV-6): no readable config -> thresholds_invalid.
    current = get_json(client, "/traffic/current")

    block = current_block(current, "WOODLANDS")
    assert block["status"] == "ok"
    assert block["congestion_level"] is None
    assert block["level_unavailable_reason"] == "thresholds_invalid"
    assert block["congestion_score"] is None
    assert block["level_is_provisional"] is False
    assert set(region_scores(block).values()) == {None}
    assert current["level_rule"] == serving_rule_of(forecaster)
