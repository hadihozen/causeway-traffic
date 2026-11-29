"""Database-free tests of the Phase 8 review fixes (contract section 14.3, R8-1 to R8-8).

- R8-1: the analytics texts say that mean_vehicle_count adds up the pair's
  regions, so it is compared within one pair only.
- R8-2: insert_plan's last checks refuse a Little's Law plan, a paired plan
  with a waiting time, a first element that is not usable or not rank 1, and
  a method that contradicts the recommended checkpoint (database_design 12.3).
- R8-3: the /traffic score descriptions name the rule of level_rule.
- R8-4: an equal wait (a saving of 0.0 minutes) is not called a saving.
- R8-5: at most MAX_CONCURRENT_ANALYTICS analytics requests compute at once;
  one more is a 503 before any query.
- R8-7: the analytics like-training lookup gives the same answer as
  read_levels.row_like_training.
- AN-8 / TR8-1: the serving row is read once per analytics request.

Every value below is a MADE-UP test input: checkpoints, forecast rows,
waits, detector settings and region rows exist only in memory. No test
needs PostgreSQL (no "db" mark); each one passes with the closed-port
TEST_DATABASE_URL.
"""

import copy
import dataclasses
import itertools
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Final

import pytest
from fastapi.testclient import TestClient

from app.api import deps
from app.core.config import Settings
from app.core.errors import DatabaseUnavailableError, NotFoundError
from app.database.session import get_db
from app.main import create_app
from app.ml import planner_rules, read_levels
from app.repositories import analytics_reads as analytics_reads_repo
from app.repositories import forecasters as forecasters_repo
from app.repositories import level_reads as level_reads_repo
from app.repositories import locations as locations_repo
from app.repositories import traffic_reads as traffic_reads_repo
from app.repositories import travel_plans as travel_plans_repo
from app.repositories.analytics_reads import RegionBucketRow
from app.schemas.analytics import AnalyticsQuery, Figure
from app.schemas.traffic import DirectionTraffic, RegionReading
from app.services import analytics as analytics_service
from tests.api_fixtures import api_url, assert_error

# Friday 20 November 2026, 12:07:30 Singapore time (contract 9.2).
P8_NOW: Final[datetime] = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
P8_ANCHOR: Final[datetime] = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)
P8_GENERATED_AT: Final[datetime] = datetime(2026, 11, 20, 4, 3, tzinfo=UTC)
MADEUP_VERSION_ID: Final[int] = 801

# The seeded checkpoints (database/seed.sql): id, code, name, cameras, pair.
WOODLANDS: Final[planner_rules.Checkpoint] = planner_rules.Checkpoint(
    1, "WOODLANDS", "Woodlands Checkpoint", True, 3, "JB_CIQ", "Bangunan Sultan Iskandar", False
)
TUAS: Final[planner_rules.Checkpoint] = planner_rules.Checkpoint(
    2, "TUAS", "Tuas Checkpoint", True, 4, "SECOND_LINK", "Kompleks Sultan Abu Bakar", False
)
JB_CIQ: Final[planner_rules.Checkpoint] = planner_rules.Checkpoint(
    3, "JB_CIQ", "Bangunan Sultan Iskandar", False, 1, "WOODLANDS", "Woodlands Checkpoint", True
)
NAMES: Final[dict[str, str]] = {
    "WOODLANDS": "Woodlands Checkpoint",
    "TUAS": "Tuas Checkpoint",
    "JB_CIQ": "Bangunan Sultan Iskandar",
}
_ids = itertools.count(9000)


# ---------------------------------------------------------------------
# Builders (pure, MADE-UP)
# ---------------------------------------------------------------------
def forecast_rows(
    *, level: str, wait: Decimal | None, method: str = "random_forest", confidence: str = "MEDIUM"
) -> list[planner_rules.ForecastRow]:
    """A MADE-UP one-row cycle at horizon 0 (target P8_ANCHOR)."""
    return [
        planner_rules.ForecastRow(
            id=next(_ids),
            generated_at=P8_GENERATED_AT,
            target_time=P8_ANCHOR,
            horizon_minutes=0,
            congestion_level=level,
            predicted_wait_minutes=wait,
            confidence_level=confidence,
            method=method,
            model_version_id=MADEUP_VERSION_ID,
            data_source="real",
        )
    ]


def option(
    checkpoint: planner_rules.Checkpoint,
    *,
    level: str = "MODERATE",
    wait: Decimal | None = None,
    method: str = "random_forest",
) -> planner_rules.Option:
    """A usable MADE-UP forecast option at the request time."""
    made = planner_rules.forecast_option(
        checkpoint,
        departure_at=P8_NOW,
        is_requested_time=True,
        rows=forecast_rows(level=level, wait=wait, method=method),
        now=P8_NOW,
        max_age_seconds=900,
    )
    assert made.usable
    return made


def plan_values(
    options: list[planner_rules.Option],
) -> tuple[travel_plans_repo.PlanValues, Decimal | None]:
    """The PlanValues the planner service would build from these options (PL-7)."""
    ranking = planner_rules.rank_options(options, preferred_location_id=None)
    saving = planner_rules.wait_saving(ranking, preferred_location_id=None)
    elements = planner_rules.alternatives(ranking, saving)
    recommended = ranking.usable[0]
    text = planner_rules.explanation(
        elements,
        names=NAMES,
        model_label="random_forest/madeup-p8-review",
        saving_minutes=saving.minutes,
        is_demo=False,
    )
    values = travel_plans_repo.PlanValues(
        user_id=uuid.UUID(int=88),
        direction="SG_TO_MY",
        planned_departure_at=P8_NOW,
        preferred_location_id=None,
        recommended_location_id=recommended.checkpoint.location_id,
        recommended_departure_at=recommended.departure_at,
        predicted_wait_minutes=recommended.predicted_wait_minutes,
        congestion_level=recommended.congestion_level,
        confidence_level=recommended.confidence_level,
        estimated_wait_saving_minutes=saving.minutes,
        estimate_basis=recommended.estimate_basis,
        method=str(recommended.method),
        model_version_id=MADEUP_VERSION_ID,
        alternatives=elements,
        explanation=text,
    )
    return values, saving.minutes


def changed(
    values: travel_plans_repo.PlanValues, *, first: dict[str, Any], **scalars: Any
) -> travel_plans_repo.PlanValues:
    """A copy of values with these scalar columns and first-element keys changed."""
    elements = copy.deepcopy(values.alternatives)
    elements[0].update(first)
    return dataclasses.replace(values, alternatives=elements, **scalars)


# ---------------------------------------------------------------------
# R8-2: the last checks before a plan is stored
# ---------------------------------------------------------------------
def test_r8_2_a_valid_forecast_plan_passes_the_checks() -> None:
    """R8-2 (TP-1): the plan the planner builds for two camera options passes every check."""
    values, _ = plan_values([option(WOODLANDS, level="LOW"), option(TUAS, level="HIGH")])

    # Rule (contract TP-1): a correct plan is accepted.
    travel_plans_repo._check_values(values)


def test_r8_2_a_littles_law_plan_is_refused() -> None:
    """R8-2 (PR-5, hard rule 6): a plan whose method is littles_law is refused before the INSERT."""
    values, _ = plan_values([option(WOODLANDS, level="LOW")])
    bad = changed(values, first={"method": "littles_law"}, method="littles_law")

    # Rule (contract 14.3 R8-2): the planner never recommends a Little's Law row.
    with pytest.raises(ValueError, match="Little's Law row is never recommended"):
        travel_plans_repo._check_values(bad)


def test_r8_2_a_paired_forecast_plan_with_a_wait_is_refused() -> None:
    """R8-2 (PR-10): a JB_CIQ forecast plan (method paired_estimate) with a MADE-UP 12.0-minute
    wait is refused, although the table's CHECK covers the pattern basis only."""
    values, _ = plan_values([option(JB_CIQ, method="paired_estimate")])
    assert values.estimate_basis == "forecast" and values.predicted_wait_minutes is None
    bad = changed(
        values, first={"predicted_wait_minutes": 12.0}, predicted_wait_minutes=Decimal("12.0")
    )

    # Rule (contract 14.3 R8-2): a paired estimate never has a waiting time, for any basis.
    with pytest.raises(ValueError, match="paired estimate has no waiting time"):
        travel_plans_repo._check_values(bad)


@pytest.mark.parametrize(
    ("first", "case"),
    [
        ({"reason": "forecast_stale"}, "an unusable reason"),
        ({"rank": 2}, "rank 2"),
        ({"rank": None}, "no rank"),
    ],
)
def test_r8_2_the_first_element_must_be_usable_and_rank_one(
    first: dict[str, Any], case: str
) -> None:
    """R8-2 (PR-14): a recommended element with a reason or another rank than 1 is refused."""
    values, _ = plan_values([option(WOODLANDS, level="LOW")])
    bad = changed(values, first=first)

    # Rule (contract 14.3 R8-2): the recommended element is usable and ranked first.
    with pytest.raises(ValueError, match="must be usable"):
        travel_plans_repo._check_values(bad)


def test_r8_2_method_paired_estimate_exactly_when_the_checkpoint_has_no_cameras() -> None:
    """R8-2 (database_design 12.3): JB_CIQ (no cameras) with method random_forest, and
    WOODLANDS (cameras) with method paired_estimate, are both refused."""
    jb_values, _ = plan_values([option(JB_CIQ, method="paired_estimate")])
    jb_bad = changed(jb_values, first={"method": "random_forest"}, method="random_forest")
    wood_values, _ = plan_values([option(WOODLANDS, level="LOW")])
    wood_bad = changed(wood_values, first={"method": "paired_estimate"}, method="paired_estimate")

    # Rule (database_design 12.3): method is paired_estimate exactly when no cameras.
    for bad in (jb_bad, wood_bad):
        with pytest.raises(ValueError, match="database_design 12.3"):
            travel_plans_repo._check_values(bad)


# ---------------------------------------------------------------------
# R8-4: an equal wait is not called a saving
# ---------------------------------------------------------------------
def test_r8_4_an_equal_wait_stores_zero_and_the_text_says_the_wait_is_the_same() -> None:
    """R8-4 (PR-12, PR-13, PR-19 sentence 7d): WOODLANDS and TUAS both MODERATE with a MADE-UP
    12.5-minute wait -> a tie, WOODLANDS first (the smaller id), saving Decimal 0.0 against
    TUAS (usable[1]), and sentence 7 says the waiting time is the same, not "saves 0.0"."""
    options = [
        option(TUAS, level="MODERATE", wait=Decimal("12.5")),
        option(WOODLANDS, level="MODERATE", wait=Decimal("12.5")),
    ]
    ranking = planner_rules.rank_options(options, preferred_location_id=None)
    saving = planner_rules.wait_saving(ranking, preferred_location_id=None)

    # Rule (contract PR-19 sentence 7d, amended in 14.3 R8-4): a zero saving is "the same".
    values, minutes = plan_values(options)

    assert ranking.ranked_by == "waiting_time" and ranking.is_tie is True
    assert ranking.usable[0].checkpoint.code == "WOODLANDS"
    assert saving.reference is ranking.usable[1]
    assert minutes == Decimal("0.0") and values.estimated_wait_saving_minutes == Decimal("0.0")
    assert (
        "Compared with Tuas Checkpoint (TUAS) at 12:07, the expected checkpoint waiting time is "
        "the same."
    ) in values.explanation
    assert "saves about" not in values.explanation
    assert "Another option was equally good;" in values.explanation
    travel_plans_repo._check_values(values)


def test_r8_4_a_positive_saving_keeps_the_saves_sentence() -> None:
    """R8-4: a MADE-UP 20.0 vs 12.5 minute wait still gives "this saves about 7.5 minutes"."""
    values, minutes = plan_values(
        [
            option(WOODLANDS, level="MODERATE", wait=Decimal("20.0")),
            option(TUAS, level="MODERATE", wait=Decimal("12.5")),
        ]
    )

    # Rule (contract PR-19 sentence 7d): a saving above 0 is named in minutes.
    assert minutes == Decimal("7.5")
    assert (
        "Compared with Woodlands Checkpoint (WOODLANDS) at 12:07, this saves about 7.5 minutes "
        "of checkpoint waiting time."
    ) in values.explanation


# ---------------------------------------------------------------------
# R8-1 and R8-3: what the figures mean
# ---------------------------------------------------------------------
def test_r8_1_mean_vehicle_count_says_it_adds_up_the_regions() -> None:
    """R8-1 (hard rule 6): the field description says the figure grows with the regions."""
    description = Figure.model_fields["mean_vehicle_count"].description

    # Rule (contract 14.3 R8-1): compare mean_vehicle_count within one pair only.
    assert description == (
        "Mean over the complete buckets of the vehicles counted in all the pair's confirmed "
        "regions together (regions_confirmed). It grows with the number of regions, so compare "
        "it within one pair only. null below min_buckets_per_figure complete buckets."
    )
    assert description.isascii()


def test_r8_3_the_traffic_score_descriptions_name_the_rule_of_level_rule() -> None:
    """R8-3 (database_design 4.4): both /traffic score descriptions name the rule in
    level_rule, not only the detector's reference values."""
    region = RegionReading.model_fields["congestion_score"].description
    block = DirectionTraffic.model_fields["congestion_score"].description

    # Rule (contract 14.3 R8-3): the score source is the rule named in level_rule.
    assert region == (
        "A proxy from 0 to 100, never a waiting time, worked out with the reference values of "
        "the rule named in level_rule (the serving forecaster, or else the row's detector "
        "version); null when that rule has no reference for the region."
    )
    assert block == (
        "The mean region score, a proxy from 0 to 100, never a waiting time, worked out with the "
        "reference values of the rule named in level_rule (the serving forecaster, or else the "
        "rows' detector version); null when that rule has no reference for a region."
    )


# ---------------------------------------------------------------------
# R8-7: the like-training lookup
# ---------------------------------------------------------------------
MADEUP_DETECTION: Final[dict[str, Any]] = {"model": "madeup-p8-review", "imgsz": 1280}
OTHER_DETECTION: Final[dict[str, Any]] = {"model": "madeup-p8-review", "imgsz": 640}


def bucket_row(
    *, data_source: str, size: tuple[int | None, int | None], detector: int | None
) -> RegionBucketRow:
    """A MADE-UP kept row; only the like-training inputs matter here."""
    return RegionBucketRow(
        region_id=1,
        bucket_start=P8_ANCHOR,
        rows_in_bucket=1,
        record_id=1,
        observed_at=P8_ANCHOR,
        car_count=1,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        total_vehicle_count=1,
        vehicle_density=0.1,
        median_spacing=None,
        is_saturated=False,
        detector_model_version_id=detector,
        image_width=size[0],
        image_height=size[1],
        data_source=data_source,
    )


@pytest.mark.parametrize("rule_detection", [MADEUP_DETECTION, None])
def test_r8_7_the_like_training_lookup_equals_row_like_training(
    rule_detection: dict[str, Any] | None,
) -> None:
    """R8-7 (LV-5, LV-7): for every MADE-UP combination of data source, frame size and
    detector (same settings, other settings, no settings, unknown id, no id) the analytics
    lookup gives exactly read_levels.row_like_training, with and without training settings."""
    hyperparameters: dict[str, Any] = {"thresholds": {}}
    if rule_detection is not None:
        hyperparameters["detection"] = rule_detection
    rule = read_levels.serving_rule(
        model_version_id=1,
        model_type="random_forest",
        version="madeup-p8-review",
        training_data_source="real",
        hyperparameters=hyperparameters,
        data_source="real",
    )
    assert rule is not None
    detectors: dict[int, dict[str, Any] | None] = {
        5: {"detection": dict(MADEUP_DETECTION)},
        6: {"detection": dict(OTHER_DETECTION)},
        7: None,
        8: {},
    }
    context = analytics_service._LevelContext(
        rule=rule,
        keys=[],
        trained={},
        detectors=detectors,
        preferred=read_levels.like_training_detector_ids(rule, detectors),
    )
    cases = itertools.product(
        ("real", "synthetic"),
        ((1920, 1080), (1280, 720), (None, None)),
        (5, 6, 7, 8, 99, None),
    )
    for data_source, size, detector in cases:
        row = bucket_row(data_source=data_source, size=size, detector=detector)
        expected = read_levels.row_like_training(
            data_source=data_source,
            image_width=size[0],
            image_height=size[1],
            detector_hyperparameters=None if detector is None else detectors.get(detector),
            rule=rule,
        )

        # Rule (contract LV-5): the same answer as the reference function.
        assert analytics_service._row_like_training(row, context) is expected, (
            data_source,
            size,
            detector,
        )


# ---------------------------------------------------------------------
# R8-5: the limit on parallel analytics requests
# ---------------------------------------------------------------------
class NoDatabase:
    """Stands for a session that must not be used."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("the request used the database")


@pytest.fixture
def full_analytics_slots() -> Iterator[int]:
    """Take every analytics slot for the test, then give them back."""
    taken = 0
    for _ in range(analytics_service.MAX_CONCURRENT_ANALYTICS):
        assert analytics_service._ANALYTICS_SLOTS.acquire(blocking=False)
        taken += 1
    try:
        yield taken
    finally:
        for _ in range(taken):
            analytics_service._ANALYTICS_SLOTS.release()


def test_r8_5_the_limit_is_four(full_analytics_slots: int) -> None:
    """R8-5: the (P) limit is 4 parallel analytics requests per API process."""
    # Rule (contract 14.3 R8-5): MAX_CONCURRENT_ANALYTICS = 4 (P).
    assert analytics_service.MAX_CONCURRENT_ANALYTICS == 4 == full_analytics_slots


def test_r8_5_one_more_analytics_request_is_a_503_before_any_query(
    full_analytics_slots: int,
) -> None:
    """R8-5: with every slot taken, the service raises DatabaseUnavailableError at once and
    never touches the session."""
    # Rule (contract 14.3 R8-5): refused before any query.
    with pytest.raises(DatabaseUnavailableError):
        analytics_service.monthly(
            NoDatabase(),  # type: ignore[arg-type]
            query=AnalyticsQuery(),
            now=P8_NOW,
            data_source="real",
            database_mode="test",
        )


def test_r8_5_the_route_answers_503_database_unavailable_when_full(
    full_analytics_slots: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R8-5: through the HTTP API the refused request is a 503 in the one error shape."""
    monkeypatch.delenv("DEMO_MODE", raising=False)
    application = create_app(Settings(_env_file=None, app_env="test"))  # type: ignore[call-arg]

    def no_database() -> Iterator[NoDatabase]:
        yield NoDatabase()

    application.dependency_overrides[get_db] = no_database
    application.dependency_overrides[deps.get_now] = lambda: P8_NOW
    try:
        # Rule (contract 14.3 R8-5): 503 database_unavailable, nothing read.
        response = TestClient(application).get(api_url("/analytics/daily"))
    finally:
        application.dependency_overrides.clear()

    assert_error(response, 503, "database_unavailable")


def test_r8_5_a_slot_is_given_back_after_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """R8-5: a request that fails (here a 404 for a MADE-UP unknown code) frees its slot."""
    monkeypatch.setattr(locations_repo, "list_locations_with_pairs", lambda session: [])
    for _ in range(analytics_service.MAX_CONCURRENT_ANALYTICS + 2):
        with pytest.raises(NotFoundError):
            analytics_service.daily(
                NoDatabase(),  # type: ignore[arg-type]
                query=AnalyticsQuery(checkpoint_code="MADEUP_P8"),
                now=P8_NOW,
                data_source="real",
                database_mode="test",
            )

    # Rule (contract 14.3 R8-5): every slot is free again.
    assert all(
        analytics_service._ANALYTICS_SLOTS.acquire(blocking=False)
        for _ in range(analytics_service.MAX_CONCURRENT_ANALYTICS)
    )
    for _ in range(analytics_service.MAX_CONCURRENT_ANALYTICS):
        analytics_service._ANALYTICS_SLOTS.release()


# ---------------------------------------------------------------------
# AN-8 / TR8-1: the serving row is read once per analytics request
# ---------------------------------------------------------------------
def made_up_world(monkeypatch: pytest.MonkeyPatch, *, serving: Any) -> dict[str, int]:
    """Fake every read of the analytics service (CV-8) and count the level reads."""
    calls = {"serving": 0, "region_keys": 0, "detectors": 0, "rows": 0}
    woodlands = SimpleNamespace(
        id=1, code="WOODLANDS", name="Woodlands", has_camera_coverage=True, country_code="SG"
    )
    tuas = SimpleNamespace(
        id=2, code="TUAS", name="Tuas", has_camera_coverage=True, country_code="SG"
    )
    region = SimpleNamespace(
        id=101, location_id=1, direction="SG_TO_MY", is_confirmed=True, name="madeup_p8_a"
    )

    def get_serving(session: object) -> Any:
        calls["serving"] += 1
        return serving

    def region_keys(session: object) -> list[read_levels.RegionKey]:
        calls["region_keys"] += 1
        return [read_levels.RegionKey(101, 1, "SG_TO_MY", "2701/madeup_p8_a", True, True)]

    def detector_detection(session: object) -> dict[int, Any]:
        calls["detectors"] += 1
        return {}

    def rows(session: object, **arguments: Any) -> list[RegionBucketRow]:
        calls["rows"] += 1
        return []

    monkeypatch.setattr(
        locations_repo, "list_locations_with_pairs", lambda s: [(woodlands, None), (tuas, None)]
    )
    monkeypatch.setattr(forecasters_repo, "get_serving_version", get_serving)
    monkeypatch.setattr(level_reads_repo, "region_keys", region_keys)
    monkeypatch.setattr(level_reads_repo, "detector_detection", detector_detection)
    monkeypatch.setattr(
        traffic_reads_repo, "list_active_regions_with_cameras", lambda s: [(region, "2701")]
    )
    monkeypatch.setattr(analytics_reads_repo, "region_bucket_rows", rows)
    return calls


@pytest.mark.parametrize("with_serving", [False, True])
def test_an8_the_serving_row_is_read_once_per_analytics_request(
    monkeypatch: pytest.MonkeyPatch, with_serving: bool
) -> None:
    """AN-8 / TR8-1: a request over two checkpoints and both directions (4 pairs) reads the
    serving row ONCE; the level reads run once with a MADE-UP serving row and never without."""
    serving = None
    if with_serving:
        serving = SimpleNamespace(
            id=50,
            model_type="random_forest",
            version="madeup-p8-review",
            training_data_source="real",
            hyperparameters={"thresholds": {}, "detection": dict(MADEUP_DETECTION)},
        )
    calls = made_up_world(monkeypatch, serving=serving)

    # Rule (contract AN-8): one rule per request, read before the row reads.
    analytics_service.daily(
        NoDatabase(),  # type: ignore[arg-type]
        query=AnalyticsQuery(end_date=(P8_NOW - timedelta(days=1)).date()),
        now=P8_NOW,
        data_source="real",
        database_mode="test",
    )

    assert calls["serving"] == 1
    assert calls["region_keys"] == calls["detectors"] == (1 if with_serving else 0)
    assert calls["rows"] == 1  # only WOODLANDS SG_TO_MY has a confirmed region: one read
