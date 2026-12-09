"""Tests of the journey routes, schemas, rules and fixtures that need no database.

Design contract: docs/ui_simplify_proposal.md, sections 3.1 to 3.4 and 6.3.

  GET  /api/v1/journey/estimate   J1
  GET  /api/v1/journey/context    J2
  POST /api/v1/journey/plan       J3

What is checked here:

- BJ-01: the declaration order of the three routes;
- BJ-02: the OpenAPI document (48 operations, 44 paths, 9 tags) and the place
  of the journey paths between the planner and the analytics paths;
- BJ-03: every schema has exactly the fields of the contract, in order, and
  every response field is required;
- BJ-04: MODELLED_TRAVEL_MODE equals label_policy.WAIT_TRAVEL_MODE;
- BJ-05: the new API modules load none of the banned modules (one fresh
  Python process);
- BJ-07 and BJ-08: the wait rule and the total rule, as plain functions;
- BJ-10: the measured block of a checkpoint without cameras, as a plain function;
- BJ-14: the weather-code table;
- BJ-20: the MADEUP_SHAPE__journey_* fixtures of the Flutter tests validate
  against the response models;
- BJ-21: the text of JOURNEY_PLAN_NOTE; planner_rules.JOURNEY_NOTE is unchanged.

Every value typed into a test below is a MADE-UP test input (a minute value,
a level, a time). None of them is a project result.
"""

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest
from pydantic import BaseModel

from app.api.v1 import journey as journey_routes
from app.core.config import Settings
from app.main import create_app
from app.ml import label_policy, planner_rules
from app.schemas import journey as journey_schemas
from app.schemas.journey import (
    JOURNEY_PLAN_NOTE,
    MODELLED_TRAVEL_MODE,
    WEATHER_UNAVAILABLE_AFTER_SECONDS,
    JourneyContextResponse,
    JourneyDeparture,
    JourneyEstimateResponse,
    JourneyHoliday,
    JourneyHorizon,
    JourneyLeg,
    JourneyMeasured,
    JourneyPlanLeg,
    JourneyPlanRequest,
    JourneyPlanResponse,
    JourneyTotal,
    JourneyWeather,
)
from app.schemas.traffic import DirectionTraffic, PairedEstimate
from app.services import journey as journey_service
from tests.test_api_phase8_imports import FORBIDDEN_MODULES

BACKEND_DIR: Final[Path] = Path(__file__).resolve().parents[1]
FIXTURE_DIR: Final[Path] = (
    BACKEND_DIR.parent / "frontend" / "flutter_app" / "test" / "fixtures" / "api"
)
HTTP_METHODS: Final[frozenset[str]] = frozenset({"get", "post", "put", "patch", "delete"})

# Contract 3.2 to 3.4: the fields of every journey schema, in the declared order.
FIELDS: Final[dict[type[BaseModel], list[str]]] = {
    JourneyEstimateResponse: [
        "retrieved_at",
        "forecast_max_age_seconds",
        "measured_max_age_seconds",
        "data_source",
        "crossing",
        "direction",
        "travel_mode",
        "modelled_travel_mode",
        "serving_model",
        "legs",
        "totals",
        "notice",
    ],
    JourneyLeg: [
        "position",
        "checkpoint_code",
        "checkpoint_name",
        "country_code",
        "has_camera_coverage",
        "is_paired_estimate",
        "source_checkpoint",
        "measured",
        "forecast_status",
        "forecast_generated_at",
        "forecast_age_seconds",
        "horizons",
    ],
    JourneyMeasured: [
        "congestion_level",
        "level_is_provisional",
        "level_unavailable_reason",
        "observed_at",
    ],
    JourneyHorizon: [
        "horizon_minutes",
        "target_time",
        "congestion_level",
        "predicted_wait_minutes",
        "wait_lower_minutes",
        "wait_upper_minutes",
        "wait_unavailable_reason",
        "confidence_level",
    ],
    JourneyTotal: ["horizon_minutes", "total_wait_minutes", "total_unavailable_reason"],
    JourneyContextResponse: [
        "retrieved_at",
        "data_source",
        "timezone",
        "local_date",
        "weather_max_age_seconds",
        "weather_unavailable_after_seconds",
        "weather",
        "holidays",
    ],
    JourneyWeather: [
        "area_code",
        "country_code",
        "status",
        "valid_at",
        "age_seconds",
        "temperature_c",
        "weather_code",
        "condition",
        "source",
    ],
    JourneyHoliday: [
        "country_code",
        "is_public_holiday",
        "holiday_names",
        "sources",
        "is_school_holiday",
        "school_holiday_names",
    ],
    JourneyPlanResponse: [
        "retrieved_at",
        "data_source",
        "crossing",
        "direction",
        "travel_mode",
        "modelled_travel_mode",
        "plan_status",
        "plan_id",
        "requested_departure_at",
        "recommended_departure_at",
        "ranked_by",
        "recommendation_unavailable_reason",
        "plan_checkpoint_code",
        "departures",
        "journey_time_note",
        "pattern_note",
        "notice",
    ],
    JourneyDeparture: [
        "departure_at",
        "is_requested_time",
        "estimate_basis",
        "legs",
        "total_wait_minutes",
        "total_unavailable_reason",
        "is_recommended",
    ],
    JourneyPlanLeg: [
        "position",
        "checkpoint_code",
        "checkpoint_name",
        "country_code",
        "is_paired_estimate",
        "source_checkpoint",
        "congestion_level",
        "predicted_wait_minutes",
        "wait_unavailable_reason",
        "confidence_level",
        "unavailable_reason",
        "forecast_generated_at",
        "sample_count",
        "distinct_dates",
        "is_fallback",
        "wait_sample_count",
        "wait_is_fallback",
    ],
}
REQUEST_FIELDS: Final[list[str]] = ["crossing", "direction", "travel_mode", "departure_time"]
# Contract 3.4, typed from the contract.
PLAN_NOTE_TEXT: Final[str] = (
    "Waiting times are car waiting times at each checkpoint. The Malaysian checkpoint has no "
    "cameras: its level is copied from the Singapore side. The drive to and between the "
    "checkpoints and the total journey time are not estimated."
)
# Phase 8 contract PR-21, typed from that contract: the older sentence stays as it is.
OLD_JOURNEY_NOTE: Final[str] = (
    "Any waiting time here is the car waiting time at the named checkpoint only; the other end "
    "of the crossing, the travel time to the checkpoint and the total journey time are not "
    "estimated."
)
# The new API modules of this package (contract 7.1).
JOURNEY_MODULES: Final[tuple[str, ...]] = (
    "app.api.v1.journey",
    "app.schemas.journey",
    "app.services.journey",
    "app.repositories.context_reads",
)
# Contract 6.2: the eight fixture files of J1 to J3 and the model of each.
FIXTURE_PREFIX: Final[str] = "MADEUP_SHAPE__journey_"
FIXTURE_MODELS: Final[dict[str, type[BaseModel]]] = {
    "estimate": JourneyEstimateResponse,
    "context": JourneyContextResponse,
    "plan": JourneyPlanResponse,
}
FIXTURE_REQUESTS: Final[dict[str, tuple[str, str]]] = {
    "estimate": ("GET", "/api/v1/journey/estimate"),
    "context": ("GET", "/api/v1/journey/context"),
    "plan": ("POST", "/api/v1/journey/plan"),
}
EXPECTED_FIXTURES: Final[tuple[str, ...]] = (
    "MADEUP_SHAPE__journey_estimate_real.json",
    "MADEUP_SHAPE__journey_estimate_demo.json",
    "MADEUP_SHAPE__journey_context_real.json",
    "MADEUP_SHAPE__journey_context_demo.json",
    "MADEUP_SHAPE__journey_plan_real.json",
    "MADEUP_SHAPE__journey_plan_demo.json",
    "MADEUP_SHAPE__journey_plan_pattern.json",
    "MADEUP_SHAPE__journey_plan_motorcycle_demo.json",
)


@pytest.fixture(scope="module")
def openapi_document() -> dict[str, Any]:
    """The OpenAPI document of a test-mode application (no database, no .env file)."""
    return create_app(Settings(_env_file=None, app_env="test")).openapi()


def operations_of(document: dict[str, Any]) -> list[tuple[str, str]]:
    """Every (METHOD, path) of the document, in document order."""
    return [
        (method.upper(), path)
        for path, item in document["paths"].items()
        for method in item
        if method in HTTP_METHODS
    ]


# ---------------------------------------------------------------------
# BJ-01 and BJ-02: the routes and the OpenAPI document
# ---------------------------------------------------------------------
def test_bj01_the_journey_router_declares_its_three_routes_in_order() -> None:
    """BJ-01 (contract 3.1): /journey/estimate GET, /journey/context GET, /journey/plan POST,
    in this order, under the tag "journey"."""
    declared = [(route.path, sorted(route.methods)) for route in journey_routes.router.routes]

    # Rule (contract 3.1): the three operations J1, J2 and J3.
    assert declared == [
        ("/journey/estimate", ["GET"]),
        ("/journey/context", ["GET"]),
        ("/journey/plan", ["POST"]),
    ]
    assert journey_routes.router.tags == ["journey"]


def test_bj02_openapi_has_48_operations_on_44_paths_under_nine_tags(
    openapi_document: dict[str, Any],
) -> None:
    """BJ-02 (contract 3.1): 48 operations on 44 paths under 9 tags. This count includes
    GET /journey/analytics (J4), which another package declares."""
    tags = {
        tag
        for item in openapi_document["paths"].values()
        for method, operation in item.items()
        if method in HTTP_METHODS
        for tag in operation.get("tags", [])
    }

    # Rule (contract 3.1): the counts after this work.
    assert len(operations_of(openapi_document)) == 48
    assert len(openapi_document["paths"]) == 44
    assert len(tags) == 9
    assert "journey" in tags


def test_bj02_the_journey_paths_lie_between_the_planner_and_the_analytics_paths(
    openapi_document: dict[str, Any],
) -> None:
    """BJ-02 (contract 3.1): every journey path comes after the last planner path and before
    the first analytics path, and J1, J2, J3 keep their declaration order."""
    paths = list(openapi_document["paths"])
    journey = [index for index, path in enumerate(paths) if path.startswith("/api/v1/journey")]
    planner = [index for index, path in enumerate(paths) if path.startswith("/api/v1/planner")]
    analytics = [index for index, path in enumerate(paths) if path.startswith("/api/v1/analytics")]

    # Rule (contract 3.1): planner < journey < analytics.
    assert journey and planner and analytics
    assert max(planner) < min(journey)
    assert max(journey) < min(analytics)
    positions = [paths.index(f"/api/v1/journey/{name}") for name in ("estimate", "context", "plan")]
    assert positions == sorted(positions)


def test_bj02_the_three_operations_have_their_tag_methods_and_token_rule(
    openapi_document: dict[str, Any],
) -> None:
    """BJ-02 (contract 3.1): J1 and J2 are GET without a token, J3 is POST with the access
    token; each has one method and the tag "journey"; the errors use the one error shape."""
    paths = openapi_document["paths"]
    estimate = paths["/api/v1/journey/estimate"]
    context = paths["/api/v1/journey/context"]
    plan = paths["/api/v1/journey/plan"]

    # Rule (contract 3.1): one method per path.
    assert [set(item) & HTTP_METHODS for item in (estimate, context, plan)] == [
        {"get"},
        {"get"},
        {"post"},
    ]
    for operation in (estimate["get"], context["get"], plan["post"]):
        assert operation["tags"] == ["journey"]
    # Rule (contract 3.1): only J3 needs a token.
    assert "security" not in estimate["get"]
    assert "security" not in context["get"]
    assert plan["post"]["security"] == [{"AccessToken": []}]
    # Rule (contract 3.1): the documented error statuses.
    assert set(estimate["get"]["responses"]) == {"200", "422", "503"}
    assert set(context["get"]["responses"]) == {"200", "503"}
    assert set(plan["post"]["responses"]) == {"200", "401", "422", "429", "503"}


def test_bj02_the_estimate_parameters_are_three_required_query_values(
    openapi_document: dict[str, Any],
) -> None:
    """BJ-02 (contract 3.2): crossing, direction and travel_mode are required query
    parameters with their value lists; /journey/context has no parameter."""
    paths = openapi_document["paths"]
    parameters = {
        item["name"]: item for item in paths["/api/v1/journey/estimate"]["get"]["parameters"]
    }

    # Rule (contract 3.2): three required parameters.
    assert list(parameters) == ["crossing", "direction", "travel_mode"]
    for item in parameters.values():
        assert item["in"] == "query" and item["required"] is True
    assert parameters["crossing"]["schema"]["enum"] == ["CAUSEWAY", "SECOND_LINK"]
    assert parameters["direction"]["schema"]["enum"] == ["SG_TO_MY", "MY_TO_SG"]
    assert parameters["travel_mode"]["schema"]["enum"] == ["car", "motorcycle", "bus"]
    assert "parameters" not in paths["/api/v1/journey/context"]["get"]


# ---------------------------------------------------------------------
# BJ-03: the schemas
# ---------------------------------------------------------------------
@pytest.mark.parametrize("model", list(FIELDS), ids=lambda model: model.__name__)
def test_bj03_each_schema_has_exactly_the_contract_fields_and_all_are_required(
    model: type[BaseModel],
) -> None:
    """BJ-03 (contract 3.1 "Required keys", 3.2 to 3.4): the fields in the declared order,
    and no field of a response model has a default value."""
    # Rule (contract 3.2 to 3.4): the field lists.
    assert list(model.model_fields) == FIELDS[model]
    # Rule (contract 3.1): every key is required.
    assert [name for name, field in model.model_fields.items() if not field.is_required()] == []


@pytest.mark.parametrize("model", list(FIELDS), ids=lambda model: model.__name__)
def test_bj03_every_key_is_in_the_required_list_of_the_openapi_schema(
    openapi_document: dict[str, Any], model: type[BaseModel]
) -> None:
    """BJ-03 (contract 3.1): the OpenAPI schema of each response model lists every key as
    required, in the declared order."""
    schema = openapi_document["components"]["schemas"][model.__name__]

    # Rule (contract 3.1): the required list equals the property list.
    assert list(schema["properties"]) == FIELDS[model]
    assert schema["required"] == FIELDS[model]


def test_bj03_the_journey_horizon_has_no_is_observation_key() -> None:
    """BJ-03 (contract 3.2): the stored flag is_observation is not part of the answer; what
    was measured is stated only by the measured block."""
    # Rule (contract 3.2): "Not in this answer: the stored flag is_observation".
    assert "is_observation" not in JourneyHorizon.model_fields
    assert "is_observation" not in JourneyLeg.model_fields
    assert "is_observation" not in JourneyPlanLeg.model_fields


def test_bj03_the_plan_request_has_four_fields_and_refuses_an_unknown_one() -> None:
    """BJ-03 (contract 3.4): crossing, direction and travel_mode are required, departure_time
    defaults to None, and an unknown key is refused."""
    fields = JourneyPlanRequest.model_fields

    # Rule (contract 3.4): the four body fields.
    assert list(fields) == REQUEST_FIELDS
    assert [name for name in REQUEST_FIELDS if fields[name].is_required()] == REQUEST_FIELDS[:3]
    assert fields["departure_time"].default is None
    assert JourneyPlanRequest.model_config.get("extra") == "forbid"


def test_bj03_the_value_lists_are_those_of_the_contract() -> None:
    """BJ-03 (contract 3.1 "New types"): the values of the four new types, in order."""
    # Rule (contract 3.1): the new types.
    assert journey_schemas.JourneyTravelMode.__args__ == ("car", "motorcycle", "bus")
    assert journey_schemas.JourneyWaitUnavailableReason.__args__ == (
        "not_enough_measured_data",
        "paired_estimate",
        "no_usable_forecast",
        "travel_mode_not_modelled",
    )
    assert journey_schemas.JourneyTotalUnavailableReason.__args__ == (
        "leg_unavailable",
        "travel_mode_not_modelled",
        "malaysian_side_no_estimate",
        "not_enough_measured_data",
    )
    assert journey_schemas.JourneyRecommendationUnavailableReason.__args__ == (
        "no_estimate",
        "ranked_by_car_wait",
    )
    assert journey_schemas.JourneyWeatherStatus.__args__ == ("ok", "stale", "unavailable")
    # (P) contract 3.3: 6 hours.
    assert WEATHER_UNAVAILABLE_AFTER_SECONDS == 21600


# ---------------------------------------------------------------------
# BJ-04 and BJ-05: the copied constant and the import ban
# ---------------------------------------------------------------------
def test_bj04_the_modelled_travel_mode_equals_the_label_policy_value() -> None:
    """BJ-04 (contract 3.1): MODELLED_TRAVEL_MODE is a copy of label_policy.WAIT_TRAVEL_MODE
    (the API may not import that module), so the two must be equal."""
    # Rule (contract 3.1): the copy equals the original.
    assert MODELLED_TRAVEL_MODE == label_policy.WAIT_TRAVEL_MODE == "car"


PROBE_SCRIPT: Final[str] = """
import importlib
import json
import sys

FORBIDDEN = json.loads(sys.argv[1])
MODULES = json.loads(sys.argv[2])
LAST = sys.argv[3]


def loaded(names):
    found = []
    for name in sorted(sys.modules):
        for wanted in names:
            if name == wanted or name.startswith(wanted + "."):
                found.append(name)
    return found


result = {}
for name in MODULES:
    importlib.import_module(name)
result["after_journey_modules"] = loaded(FORBIDDEN)
result["journey_modules_loaded"] = [name for name in MODULES if name in sys.modules]
import app.main  # noqa: E402

result["after_app_main"] = loaded(FORBIDDEN)
# Last stage: a banned module, so the check must now see it.
importlib.import_module(LAST)
result["after_last_stage"] = loaded(FORBIDDEN)
print(json.dumps(result))
"""


def test_bj05_the_journey_modules_load_no_banned_module() -> None:
    """BJ-05 (contract 3.1, 6.1): in ONE fresh Python process the router, the schemas, the
    service and the repository of the journey load none of the modules the API may not load
    (the list of test_api_phase8_imports, with app.ml.label_policy and
    app.repositories.synthetic_wait_feed). As the last stage the same process imports
    app.ml.label_policy, which the check then finds: it can see a loaded module."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            PROBE_SCRIPT,
            json.dumps(FORBIDDEN_MODULES),
            json.dumps(JOURNEY_MODULES),
            "app.ml.label_policy",
        ],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    # stderr is not shown: only the exit code and the one JSON line are used.
    assert completed.returncode == 0, "the fresh Python process could not import the modules"
    probe = json.loads(completed.stdout.strip().splitlines()[-1])

    # Rule (contract 3.1): no banned module after the journey modules, nor after app.main.
    assert probe["journey_modules_loaded"] == list(JOURNEY_MODULES)
    assert probe["after_journey_modules"] == []
    assert probe["after_app_main"] == []
    assert "app.repositories.synthetic_wait_feed" in FORBIDDEN_MODULES
    assert probe["after_last_stage"] == ["app.ml.label_policy"]


# ---------------------------------------------------------------------
# BJ-07: the wait rule (plain function)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("travel_mode", "stored_reason", "hidden"),
    [
        # (1) a paired estimate keeps its own reason, for every vehicle.
        ("car", "paired_estimate", False),
        ("motorcycle", "paired_estimate", False),
        ("bus", "paired_estimate", False),
        # (2) another vehicle: the stored values are replaced.
        ("motorcycle", None, True),
        ("bus", None, True),
        ("motorcycle", "not_enough_measured_data", True),
        ("bus", "no_usable_forecast", True),
        # (3) a car keeps the stored values and reason.
        ("car", None, False),
        ("car", "not_enough_measured_data", False),
        ("car", "no_usable_forecast", False),
    ],
)
def test_bj07_the_wait_rule_hides_car_minutes_for_another_vehicle(
    travel_mode: str, stored_reason: str | None, hidden: bool
) -> None:
    """BJ-07 (contract 3.1): (1) paired_estimate stays; (2) a vehicle other than a car gets
    no minutes; (3) otherwise the stored values stay."""
    # Rule (contract 3.1): the wait rule, in this order.
    assert (
        journey_service.hides_car_minutes(travel_mode=travel_mode, stored_reason=stored_reason)
        is hidden
    )


# ---------------------------------------------------------------------
# BJ-08: the total rule (plain function)
# ---------------------------------------------------------------------
def part(
    *, has_estimate: bool = True, camera: bool, minutes: float | None
) -> journey_service.TotalPart:
    """One leg of the total rule (MADE-UP minutes)."""
    return journey_service.TotalPart(
        has_estimate=has_estimate, has_camera_coverage=camera, minutes=minutes
    )


@pytest.mark.parametrize(
    ("parts", "travel_mode", "expected"),
    [
        # (1) a leg has no row for this time: it wins over every later case.
        (
            [
                part(camera=True, minutes=12.5),
                part(has_estimate=False, camera=False, minutes=None),
            ],
            "motorcycle",
            (None, "leg_unavailable"),
        ),
        (
            [
                part(has_estimate=False, camera=True, minutes=None),
                part(camera=False, minutes=None),
            ],
            "car",
            (None, "leg_unavailable"),
        ),
        # (2) the vehicle is not a car: before the two "no minutes" cases.
        (
            [part(camera=True, minutes=None), part(camera=False, minutes=None)],
            "bus",
            (None, "travel_mode_not_modelled"),
        ),
        # (3) the leg without cameras has no minutes: before the camera leg's case.
        (
            [part(camera=True, minutes=None), part(camera=False, minutes=None)],
            "car",
            (None, "malaysian_side_no_estimate"),
        ),
        (
            [part(camera=False, minutes=None), part(camera=True, minutes=16.6)],
            "car",
            (None, "malaysian_side_no_estimate"),
        ),
        # (4) the camera leg has no minutes.
        (
            [part(camera=True, minutes=None), part(camera=False, minutes=7.5)],
            "car",
            (None, "not_enough_measured_data"),
        ),
        # (5) the sum, one decimal.
        (
            [part(camera=True, minutes=12.5), part(camera=False, minutes=7.5)],
            "car",
            (20.0, None),
        ),
        (
            [part(camera=True, minutes=16.6), part(camera=False, minutes=8.7)],
            "car",
            (25.3, None),
        ),
        (
            [part(camera=True, minutes=0.1), part(camera=False, minutes=0.2)],
            "car",
            (0.3, None),
        ),
        (
            [part(camera=True, minutes=10.04), part(camera=False, minutes=10.01)],
            "car",
            (20.1, None),
        ),
    ],
)
def test_bj08_the_total_rule_gives_the_first_reason_that_applies_or_the_rounded_sum(
    parts: list[journey_service.TotalPart],
    travel_mode: str,
    expected: tuple[float | None, str | None],
) -> None:
    """BJ-08 (contract 3.1): the five cases in order; the sum is rounded to one decimal
    (0.1 + 0.2 is 0.3, 10.04 + 10.01 = 20.05 is 20.1). The minutes are MADE-UP."""
    # Rule (contract 3.1): the total rule.
    assert journey_service.total_of(parts, travel_mode=travel_mode) == expected


def test_bj08_a_total_is_never_zero_for_missing_minutes() -> None:
    """BJ-08 (contract 1.2 rule 1): without minutes the total is None with a reason, never 0;
    and a car value never reaches the total of another vehicle."""
    both = [part(camera=True, minutes=12.5), part(camera=False, minutes=7.5)]

    # Rule (contract 3.1): no number for a motorcycle or a bus, even when both legs hold one.
    for travel_mode in ("motorcycle", "bus"):
        assert journey_service.total_of(both, travel_mode=travel_mode) == (
            None,
            "travel_mode_not_modelled",
        )
    assert journey_service.total_of([], travel_mode="car") == (None, "leg_unavailable")


# ---------------------------------------------------------------------
# BJ-10: the measured block (plain function)
# ---------------------------------------------------------------------
MADEUP_OBSERVED: Final[datetime] = datetime(2026, 11, 20, 4, 5, tzinfo=UTC)


def madeup_direction_block(
    *, level: str | None, reason: str | None, paired: PairedEstimate | None, status: str
) -> DirectionTraffic:
    """A MADE-UP block of /traffic/current with only the values the journey reads."""
    return DirectionTraffic(
        direction="SG_TO_MY",
        status=status,
        regions_confirmed=0,
        regions_unconfirmed=0,
        regions_reporting=0,
        observed_from=None,
        observed_to=MADEUP_OBSERVED if paired is None else None,
        counts=None,
        type_shares=None,
        counts_are_lower_bound=None,
        vehicle_density=None,
        median_spacing=None,
        saturated_fraction=None,
        mean_detection_confidence=None,
        congestion_score=None,
        congestion_level=level,
        level_is_provisional=False,
        level_unavailable_reason=reason,
        detector_version=None,
        detector_status=None,
        detector_accuracy=None,
        thresholds_version=None,
        paired_estimate=paired,
        regions=[],
    )


def madeup_place(*, camera: bool) -> Any:
    """A MADE-UP checkpoint record of the journey service."""
    return journey_service.Place(
        position=1 if camera else 2,
        code="MADEUP_CAMERA" if camera else "MADEUP_NO_CAMERA",
        name="madeup checkpoint",
        country_code="SG" if camera else "MY",
        has_camera_coverage=camera,
        pair_code="MADEUP_NO_CAMERA" if camera else "MADEUP_CAMERA",
    )


def test_bj10_a_camera_checkpoint_shows_its_own_measured_level() -> None:
    """BJ-10 (contract 3.2 JourneyMeasured): a camera checkpoint takes level, provisional
    flag, reason and observed_to from its own block."""
    block = madeup_direction_block(level="HIGH", reason=None, paired=None, status="ok")

    # Rule (contract 3.2): source "camera checkpoint".
    measured = journey_service.measured_of(madeup_place(camera=True), block)

    assert measured.model_dump() == {
        "congestion_level": "HIGH",
        "level_is_provisional": False,
        "level_unavailable_reason": None,
        "observed_at": MADEUP_OBSERVED,
    }


def test_bj10_a_checkpoint_without_cameras_takes_the_paired_estimate() -> None:
    """BJ-10 (contract 3.2 JourneyMeasured): the measured block of a checkpoint without
    cameras comes from the paired estimate, not from its own (empty) block."""
    paired = PairedEstimate(
        basis="paired_estimate",
        source_checkpoint="MADEUP_CAMERA",
        congestion_level="MODERATE",
        level_is_provisional=True,
        level_unavailable_reason=None,
        thresholds_version=None,
        observed_to=MADEUP_OBSERVED,
        confidence="LOW",
    )
    block = madeup_direction_block(
        level=None, reason="no_camera", paired=paired, status="no_camera"
    )

    # Rule (contract 3.2): source "checkpoint without cameras".
    measured = journey_service.measured_of(madeup_place(camera=False), block)

    assert measured.model_dump() == {
        "congestion_level": "MODERATE",
        "level_is_provisional": True,
        "level_unavailable_reason": None,
        "observed_at": MADEUP_OBSERVED,
    }


@pytest.mark.parametrize("has_block", [True, False])
def test_bj10_without_a_paired_block_there_is_no_level_and_the_reason_is_no_camera(
    has_block: bool,
) -> None:
    """BJ-10 (contract 3.2): "no_camera when there is no paired block": no level, no time,
    never a guessed level."""
    block = (
        madeup_direction_block(level=None, reason="no_camera", paired=None, status="no_camera")
        if has_block
        else None
    )

    # Rule (contract 3.2): no paired block -> no_camera.
    measured = journey_service.measured_of(madeup_place(camera=False), block)

    assert measured.model_dump() == {
        "congestion_level": None,
        "level_is_provisional": False,
        "level_unavailable_reason": "no_camera",
        "observed_at": None,
    }


# ---------------------------------------------------------------------
# BJ-14: the weather-code table
# ---------------------------------------------------------------------
# Contract 3.3, typed from the contract's table, with the change after the review of
# 9 December 2026: WMO code 1 ("mainly clear") is "clear" (it was "partly_cloudy").
CONDITION_TABLE: Final[dict[int, str]] = {
    0: "clear",
    1: "clear",
    2: "partly_cloudy",
    3: "cloudy",
    45: "fog",
    48: "fog",
    **dict.fromkeys(range(51, 58), "drizzle"),
    **dict.fromkeys(range(61, 68), "rain"),
    **dict.fromkeys(range(80, 83), "rain"),
    **dict.fromkeys(range(95, 100), "thunderstorm"),
}


@pytest.mark.parametrize("code", range(0, 100))
def test_bj14_every_weather_code_maps_to_the_word_of_the_contract_table(code: int) -> None:
    """BJ-14 (contract 3.3, risk R9): each WMO code 0 to 99 gives the word of the table, and
    every code outside the table gives "other", never a guessed word."""
    # Rule (contract 3.3): the condition mapping.
    assert journey_service.weather_condition(code) == CONDITION_TABLE.get(code, "other")


def test_bj14_mainly_clear_is_clear_and_only_code_two_is_partly_cloudy() -> None:
    """BJ-14 (contract 3.3, changes after review): WMO code 1 is "mainly clear" in the
    provider's list, so its word is "clear"; "partly_cloudy" is code 2 alone."""
    # Rule (lead decision): WMO code 1 maps to the condition "clear".
    assert journey_service.weather_condition(1) == "clear"
    assert [code for code in range(100) if journey_service.weather_condition(code) == "clear"] == [
        0,
        1,
    ]
    assert [
        code for code in range(100) if journey_service.weather_condition(code) == "partly_cloudy"
    ] == [2]


def test_bj14_a_row_without_a_code_gets_no_word() -> None:
    """BJ-14 (contract 3.3): condition is null when the code is null; the snow codes of the
    provider's table (71 to 77, 85, 86) are "other"."""
    # Rule (contract 3.3): "null when the code is null".
    assert journey_service.weather_condition(None) is None
    assert {journey_service.weather_condition(code) for code in (71, 73, 75, 77, 85, 86)} == {
        "other"
    }
    assert len(CONDITION_TABLE) == 28


# ---------------------------------------------------------------------
# BJ-20: the fixtures of the Flutter tests
# ---------------------------------------------------------------------
def journey_fixture_files() -> list[Path]:
    """Every MADEUP_SHAPE__journey_{estimate,context,plan}_*.json file that exists."""
    if not FIXTURE_DIR.is_dir():
        return []
    return sorted(
        path
        for kind in FIXTURE_MODELS
        for path in FIXTURE_DIR.glob(f"{FIXTURE_PREFIX}{kind}_*.json")
    )


def key_paths(value: Any, prefix: str = "") -> Iterator[str]:
    """Every key of a JSON value with its place, for example "legs[].measured.observed_at"."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield f"{prefix}{key}"
            yield from key_paths(inner, f"{prefix}{key}.")
    elif isinstance(value, list):
        for inner in value:
            yield from key_paths(inner, f"{prefix.rstrip('.')}[].")


def fixture_kind(path: Path) -> str:
    """ "estimate", "context" or "plan": the part of the file name after the prefix."""
    return path.name.removeprefix(FIXTURE_PREFIX).split("_", 1)[0]


def test_bj20_at_least_one_expected_journey_fixture_exists() -> None:
    """BJ-20 (contract 6.2): the fixture folder holds journey fixtures of J1 to J3. The test
    fails when none of the eight expected files exists, so the validation below can never
    pass on an empty list."""
    found = {path.name for path in journey_fixture_files()}

    # Rule (contract 6.2): the eight files written by the Flutter package.
    assert found & set(EXPECTED_FIXTURES), (
        f"none of the expected fixture files exists in {FIXTURE_DIR}"
    )


def test_bj20_the_eight_expected_journey_fixtures_all_exist() -> None:
    """BJ-20 (contract 6.2, plan step 1): each of the eight MADEUP_SHAPE__journey_* files of
    J1 to J3 exists."""
    found = {path.name for path in journey_fixture_files()}

    # Rule (contract 6.2): the eight file names.
    assert sorted(set(EXPECTED_FIXTURES) - found) == []


@pytest.mark.parametrize("path", journey_fixture_files(), ids=lambda path: path.name)
def test_bj20_a_journey_fixture_body_validates_against_its_response_model(path: Path) -> None:
    """BJ-20 (contract 6.2): the body of every MADEUP_SHAPE__journey_{estimate,context,plan}
    fixture validates against the Pydantic model of its operation (strict JSON types), has
    exactly the keys of the model at every level, and the list lengths of the contract."""
    sample = json.loads(path.read_text(encoding="utf-8"))
    kind = fixture_kind(path)
    model = FIXTURE_MODELS[kind]
    method, route = FIXTURE_REQUESTS[kind]
    body = sample["body"]

    # The envelope names the operation of the model.
    assert sample["label"] == "MADEUP_SHAPE"
    assert sample["status"] == 200
    assert sample["request"]["method"] == method
    assert sample["request"]["path"].split("?")[0] == route

    # Rule (contract 6.2): the body validates; strict, so "12" is not accepted as 12.
    parsed = model.model_validate_json(json.dumps(body), strict=True)

    # Exactly the keys of the model: an extra key in the fixture is a mismatch too.
    assert sorted(set(key_paths(body)) ^ set(key_paths(parsed.model_dump(mode="json")))) == []
    if isinstance(parsed, JourneyEstimateResponse):
        assert len(parsed.legs) == 2
        assert [item.horizon_minutes for item in parsed.totals] == [0, 30, 60, 120]
        assert [leg.position for leg in parsed.legs] == [1, 2]
    if isinstance(parsed, JourneyContextResponse):
        assert [item.area_code for item in parsed.weather] == ["SG", "JB"]
        assert [item.country_code for item in parsed.holidays] == ["SG", "MY"]
    if isinstance(parsed, JourneyPlanResponse):
        assert len(parsed.departures) == 4
        assert [len(item.legs) for item in parsed.departures] == [2, 2, 2, 2]
        assert parsed.journey_time_note == JOURNEY_PLAN_NOTE


@pytest.mark.parametrize(
    "path",
    [path for path in journey_fixture_files() if fixture_kind(path) == "plan"],
    ids=lambda path: path.name,
)
def test_bj20_a_plan_fixture_request_body_validates_against_the_request_model(
    path: Path,
) -> None:
    """BJ-20 (contract 3.4, 6.2): the request body of a plan fixture is a valid
    JourneyPlanRequest and names the journey of the answer."""
    sample = json.loads(path.read_text(encoding="utf-8"))

    # Rule (contract 3.4): the four body fields, no unknown key.
    request = JourneyPlanRequest.model_validate(sample["request"]["body"])

    body = sample["body"]
    assert (request.crossing, request.direction, request.travel_mode) == (
        body["crossing"],
        body["direction"],
        body["travel_mode"],
    )


# ---------------------------------------------------------------------
# BJ-21: the notes
# ---------------------------------------------------------------------
def test_bj21_the_journey_plan_note_has_the_text_of_the_contract() -> None:
    """BJ-21 (contract 3.4): JOURNEY_PLAN_NOTE is exactly the sentence of the contract, and
    the older planner_rules.JOURNEY_NOTE is unchanged (the stored-plan pages keep it)."""
    # Rule (contract 3.4): the exact text.
    assert JOURNEY_PLAN_NOTE == PLAN_NOTE_TEXT
    assert planner_rules.JOURNEY_NOTE == OLD_JOURNEY_NOTE
    assert JOURNEY_PLAN_NOTE != planner_rules.JOURNEY_NOTE
    # The new sentence does not say that the other end of the crossing is not estimated.
    assert "named checkpoint only" not in JOURNEY_PLAN_NOTE
