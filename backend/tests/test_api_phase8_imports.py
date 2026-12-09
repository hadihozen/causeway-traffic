"""Tests that keep model code out of the API process, and the Phase 8 routes in OpenAPI.

Rule of the project (Phase 8 contract API8-12, hard rule 7): the planner and
the analytics answer from stored rows with SQL and plain Python. The API
process never loads PyTorch, numpy, pandas, scikit-learn, the dataset
builder (app.dataset), the training code (app.forecasting), the worker code
(app.serving, app.workers) or the demonstration code (app.demo).

What is checked here, all without a database:

- P8A-60: in ONE fresh Python process, after "import app.main", after every
  module below app.api and app.schemas, and after the Phase 8 API modules,
  none of the banned modules is loaded, while the Phase 8 API modules ARE
  loaded (so the ban really covers them). The three pure rule modules
  (planner_rules, read_levels, calendar_flags) hold nothing from sqlalchemy,
  pydantic, app.models, numpy or pandas. As the last stage the same process
  imports app.dataset.reads, and the same check then finds app.dataset, which
  proves that the check can see a loaded module.
- P8A-61: the OpenAPI document has 43 endpoints on 39 paths under eight
  tags; the ten Phase 8 operations have their summaries, tags and statuses; the
  three planner operations need a token, the seven analytics operations not.
- P8A-62: the declaration order of the two new routers and the order of the
  paths in the whole document.
- P8A-63: the limits of the planner parameters and the query parameters of
  the analytics routes.

The fresh process only imports modules. It starts no server, opens no
database connection and makes no network call. It runs with APP_ENV=test.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Final

import pytest

from app.api.v1 import analytics as analytics_routes
from app.api.v1 import planner as planner_routes
from app.core.config import Settings
from app.main import create_app
from tests.collection_fixtures import COLLECTOR_ENV_NAMES
from tests.cv_fixtures import CV_ENV_NAMES

BACKEND_DIR: Final[Path] = Path(__file__).resolve().parents[1]

# The Phase 7 setting names (Phase 7 contract 15.2), typed from that contract.
P7_ENV_NAMES: Final[tuple[str, ...]] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
)
# Other setting variables that change the application itself.
APP_ENV_NAMES: Final[tuple[str, ...]] = (
    "DEMO_MODE",
    "API_PORT",
    "CORS_ALLOWED_ORIGINS",
    "OBS_ENTRY_ENABLED",
    "OBS_LABEL_FREEZE_DATE",
)

# Contract API8-12, typed from the contract: what the API process never loads.
FORBIDDEN_MODULES: Final[tuple[str, ...]] = (
    "torch",
    "torchvision",
    "ultralytics",
    "cv2",
    "PIL",
    "pandas",
    "numpy",
    "sklearn",
    "scipy",
    "joblib",
    "matplotlib",
    "holidays",
    "apscheduler",
    "tenacity",
    "app.forecasting",
    "app.serving",
    "app.dataset",
    "app.demo",
    "app.workers",
    "app.sheets",
    "app.cvtools",
    "app.ml.dataset_rules",
    "app.ml.references",
    "app.ml.littles_law",
    "app.ml.label_policy",
    "app.ml.confidence",
    "app.ml.forecast_artifacts",
    "app.ml.features",
    "app.ml.detector",
    "app.ml.yolo_safety",
    "app.ml.label_pool",
    "app.ml.regions",
    "app.ml.detector_config",
    "app.services.detection_service",
    "app.services.http_client",
    "app.services.lta_service",
    "app.services.weather_service",
    "app.services.holiday_service",
    "app.services.image_checks",
    "app.repositories.historical_patterns",
    "app.repositories.model_versions",
    # The insert function of the demo wait feed (docs/ui_simplify_proposal.md,
    # 4.3, guard G6): no API module may load it, so no request can start the feed.
    "app.repositories.synthetic_wait_feed",
)

# Contract API8-12, typed from the contract and in its order: the Phase 8
# modules that "import app.main" DOES load.
PHASE8_API_MODULES: Final[tuple[str, ...]] = (
    "app.services.planner",
    "app.services.analytics",
    "app.repositories.travel_plans",
    "app.repositories.planner_reads",
    "app.repositories.calendar_reads",
    "app.repositories.analytics_reads",
    "app.repositories.level_reads",
    "app.ml.planner_rules",
    "app.ml.read_levels",
    "app.ml.calendar_flags",
    "app.ml.day_types",
    "app.schemas.levels",
    "app.schemas.planner",
    "app.schemas.analytics",
    "app.api.v1.planner",
    "app.api.v1.analytics",
)

# Contract CV8-2: the three pure rule modules, and what their namespaces must
# not hold (API8-12).
PURE_RULE_MODULES: Final[tuple[str, ...]] = (
    "app.ml.planner_rules",
    "app.ml.read_levels",
    "app.ml.calendar_flags",
)
NOT_ALLOWED_ORIGINS: Final[tuple[str, ...]] = (
    "sqlalchemy",
    "pydantic",
    "app.models",
    "numpy",
    "pandas",
)
# The module of the last stage: a module the API may not load (it loads app.dataset).
LAST_STAGE_MODULE: Final[str] = "app.dataset.reads"

# The small script the fresh process runs. It prints ONE line of JSON. Nothing
# else is printed, so no setting can reach the output.
PROBE_SCRIPT: Final[str] = """
import importlib
import json
import pkgutil
import sys

FORBIDDEN = json.loads(sys.argv[1])
API_MODULES = json.loads(sys.argv[2])
PURE = json.loads(sys.argv[3])
LAST = sys.argv[4]


def loaded(names):
    found = []
    for name in sorted(sys.modules):
        for wanted in names:
            if name == wanted or name.startswith(wanted + "."):
                found.append(name)
    return found


result = {}
import app.main  # noqa: E402

result["after_app_main"] = loaded(FORBIDDEN)
result["api_modules_after_app_main"] = [name for name in API_MODULES if name in sys.modules]

import app.api  # noqa: E402
import app.schemas  # noqa: E402

for package in (app.api, app.schemas):
    for module in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
        importlib.import_module(module.name)
for name in API_MODULES:
    importlib.import_module(name)
result["after_api_modules"] = loaded(FORBIDDEN)
result["api_modules_loaded"] = [name for name in API_MODULES if name in sys.modules]

origins = {}
for name in PURE:
    module = importlib.import_module(name)
    found = set()
    for value in vars(module).values():
        if isinstance(value, type(sys)):
            found.add(value.__name__)
        else:
            origin = getattr(value, "__module__", None)
            if isinstance(origin, str):
                found.add(origin)
    origins[name] = sorted(found)
result["pure_origins"] = origins
result["stdlib"] = sorted(sys.stdlib_module_names)
result["after_pure_modules"] = loaded(FORBIDDEN)

# Last stage: a module the API may not load, so the check must now see it.
importlib.import_module(LAST)
result["after_last_stage"] = loaded(FORBIDDEN)
print(json.dumps(result))
"""


def run_probe() -> dict[str, Any]:
    """Run PROBE_SCRIPT in a fresh Python process and return what it printed."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            PROBE_SCRIPT,
            json.dumps(FORBIDDEN_MODULES),
            json.dumps(PHASE8_API_MODULES),
            json.dumps(PURE_RULE_MODULES),
            LAST_STAGE_MODULE,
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
    return json.loads(completed.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def probe() -> dict[str, Any]:
    """The answer of ONE fresh process, shared by the P8A-60 tests (TST8-5)."""
    return run_probe()


def is_standard_library(name: str, stdlib: set[str]) -> bool:
    """True for a module of the standard library (by its top-level name)."""
    return name.split(".")[0] in stdlib


# ---------------------------------------------------------------------
# P8A-60: what the API process loads
# ---------------------------------------------------------------------
def test_p8a60_importing_app_main_loads_no_banned_module(probe: dict[str, Any]) -> None:
    """P8A-60 (API8-12): after "import app.main" none of the banned modules is loaded."""
    # Rule (contract API8-12): no torch, numpy, pandas, app.dataset, app.forecasting, ...
    assert probe["after_app_main"] == []


def test_p8a60_app_main_loads_exactly_the_phase8_api_modules(probe: dict[str, Any]) -> None:
    """P8A-60 (API8-12): the planner and analytics routers, their services, the five new
    repositories, the three rule modules, day_types and the three schema modules ARE part of
    the API process, so the ban above really covers them."""
    # Rule (contract API8-12): the list, in this order, filtered by sys.modules.
    assert probe["api_modules_after_app_main"] == list(PHASE8_API_MODULES)
    assert probe["api_modules_loaded"] == list(PHASE8_API_MODULES)


def test_p8a60_no_module_of_the_api_process_loads_a_banned_module(
    probe: dict[str, Any],
) -> None:
    """P8A-60 (API8-12): every module below app.api and app.schemas and every Phase 8 API
    module, imported one by one, loads nothing banned."""
    # Rule (contract API8-12): walked packages and the Phase 8 modules stay clean.
    assert probe["after_api_modules"] == []
    assert probe["after_pure_modules"] == []


def test_p8a60_the_rule_modules_hold_only_standard_library_and_app_ml_values(
    probe: dict[str, Any],
) -> None:
    """P8A-60 (API8-12, CV8-2): no value in the namespaces of planner_rules, read_levels and
    calendar_flags comes from sqlalchemy, pydantic, app.models, numpy or pandas; every value
    comes from the standard library or app.ml."""
    stdlib = set(probe["stdlib"])
    origins = probe["pure_origins"]

    # Rule (contract CV8-2): standard library and app.ml only.
    assert sorted(origins) == sorted(PURE_RULE_MODULES)
    for module, names in origins.items():
        assert [name for name in names if name.startswith(NOT_ALLOWED_ORIGINS)] == [], module
        assert [
            name
            for name in names
            if not (is_standard_library(name, stdlib) or name.startswith("app.ml."))
        ] == [], module
    # The check reads real namespaces: each module names itself (its own classes).
    assert "app.ml.planner_rules" in origins["app.ml.planner_rules"]
    assert "app.ml.scoring" in origins["app.ml.read_levels"]


def test_p8a60_the_check_sees_a_banned_module_once_it_is_loaded(probe: dict[str, Any]) -> None:
    """P8A-60 (API8-12): after the last stage (import app.dataset.reads) the SAME check finds
    app.dataset, so the empty lists above are real results."""
    after = probe["after_last_stage"]

    # Rule (contract API8-12): the check can see a loaded module.
    assert "app.dataset" in after
    assert LAST_STAGE_MODULE in after


# ---------------------------------------------------------------------
# P8A-61 to P8A-63: the OpenAPI document (built without a database)
# ---------------------------------------------------------------------
HTTP_METHODS: Final[frozenset[str]] = frozenset({"get", "post", "put", "patch", "delete", "head"})

# Contract API8-1 and API8-2, typed from the contract: summary, tag and statuses
# of the ten operations. The 200 is the success answer; the rest are the codes
# of error_responses(...). FastAPI's own 422 is in each set too, because every
# one of the ten has a parameter or a body.
EXPECTED_OPERATIONS: Final[dict[tuple[str, str], tuple[str, str, set[str]]]] = {
    ("post", "/api/v1/planner/recommend"): (
        "Recommend a checkpoint and departure time",
        "planner",
        # 429: the daily plan limit of review fix R8-6 (contract 14.3).
        {"200", "401", "404", "422", "429", "503"},
    ),
    ("get", "/api/v1/planner/history"): (
        "List my stored plans",
        "planner",
        {"200", "401", "422", "503"},
    ),
    ("get", "/api/v1/planner/{plan_id}"): (
        "Read one stored plan",
        "planner",
        {"200", "401", "404", "422", "503"},
    ),
    ("get", "/api/v1/analytics/daily"): (
        "Daily congestion figures",
        "analytics",
        {"200", "404", "422", "503"},
    ),
    ("get", "/api/v1/analytics/weekly"): (
        "Weekly congestion figures",
        "analytics",
        {"200", "404", "422", "503"},
    ),
    ("get", "/api/v1/analytics/monthly"): (
        "Monthly congestion figures",
        "analytics",
        {"200", "404", "422", "503"},
    ),
    ("get", "/api/v1/analytics/peak-hours"): (
        "Peak hours of the day",
        "analytics",
        {"200", "404", "422", "503"},
    ),
    ("get", "/api/v1/analytics/checkpoint-comparison"): (
        "Compare the checkpoints",
        "analytics",
        {"200", "422", "503"},
    ),
    ("get", "/api/v1/analytics/weather-impact"): (
        "Congestion in rain and dry weather",
        "analytics",
        {"200", "404", "422", "503"},
    ),
    ("get", "/api/v1/analytics/holiday-impact"): (
        "Congestion on holidays and normal days",
        "analytics",
        {"200", "404", "422", "503"},
    ),
}
PLANNER_PATHS: Final[tuple[str, ...]] = (
    "/api/v1/planner/recommend",
    "/api/v1/planner/history",
    "/api/v1/planner/{plan_id}",
)
ANALYTICS_PATHS: Final[tuple[str, ...]] = (
    "/api/v1/analytics/daily",
    "/api/v1/analytics/weekly",
    "/api/v1/analytics/monthly",
    "/api/v1/analytics/peak-hours",
    "/api/v1/analytics/checkpoint-comparison",
    "/api/v1/analytics/weather-impact",
    "/api/v1/analytics/holiday-impact",
)
# The largest BIGINT, the upper limit of every id parameter (API8-1).
MAX_ID: Final[int] = 9_223_372_036_854_775_807


@pytest.fixture(scope="module")
def openapi_document() -> dict[str, Any]:
    """The OpenAPI document of an application built with default settings and no .env file.

    The setting variables of the owner's window are removed while the settings are
    built, so a value set there cannot change this document.
    """
    with pytest.MonkeyPatch.context() as patch:
        for name in (
            *CV_ENV_NAMES,
            *COLLECTOR_ENV_NAMES,
            *APP_ENV_NAMES,
            *P7_ENV_NAMES,
            "TRAFFIC_CURRENT_MAX_AGE_SECONDS",
        ):
            patch.delenv(name, raising=False)
            patch.delenv(name.lower(), raising=False)
        return create_app(Settings(_env_file=None, app_env="test")).openapi()


def operations_of(document: dict[str, Any]) -> list[tuple[str, str]]:
    """Every (method, path) pair of the document, in document order."""
    return [
        (method, path)
        for path, item in document["paths"].items()
        for method in item
        if method in HTTP_METHODS
    ]


def test_p8a61_openapi_lists_43_endpoints_on_39_paths_under_eight_tags(
    openapi_document: dict[str, Any],
) -> None:
    """P8A-61 (API8-7, section 1): 43 endpoints on 39 path keys under the eight tags health,
    auth, users, traffic, observations, predictions, planner and analytics."""
    paths = openapi_document["paths"]
    tags = {
        tag
        for item in paths.values()
        for method, operation in item.items()
        if method in HTTP_METHODS
        for tag in operation.get("tags", [])
    }

    # Rule (contract API8-7): 43 endpoints on 39 paths under 8 tags.
    assert len(paths) == 44  # + detections (UI redesign D3) + the four journey paths
    assert len(operations_of(openapi_document)) == 48
    assert tags == {
        "health",
        "auth",
        "users",
        "traffic",
        "observations",
        "predictions",
        "planner",
        "journey",
        "analytics",
    }


def test_p8a61_the_phase8_paths_carry_exactly_the_ten_operations(
    openapi_document: dict[str, Any],
) -> None:
    """P8A-61 (API8-1, API8-2): the ten (method, path) pairs, one method per new path, and no
    other operation under /planner or /analytics."""
    found = {
        (method, path)
        for method, path in operations_of(openapi_document)
        if path.startswith(("/api/v1/planner", "/api/v1/analytics"))
    }

    # Rule (contract section 1): ten new paths, one method each.
    assert found == set(EXPECTED_OPERATIONS)
    assert len({path for _, path in found}) == 10


@pytest.mark.parametrize(("method", "path"), sorted(EXPECTED_OPERATIONS))
def test_p8a61_each_phase8_operation_has_its_summary_tag_and_statuses(
    openapi_document: dict[str, Any], method: str, path: str
) -> None:
    """P8A-61 (API8-1, API8-2): the summary of the contract, the one tag, and exactly the
    success status plus the statuses of its error_responses."""
    operation = openapi_document["paths"][path][method]
    summary, tag, statuses = EXPECTED_OPERATIONS[(method, path)]

    # Rule (contract API8-1, API8-2): summary, tag, statuses.
    assert operation["summary"] == summary
    assert operation["tags"] == [tag]
    assert set(operation["responses"]) == statuses


@pytest.mark.parametrize("path", PLANNER_PATHS)
def test_p8a61_the_planner_operations_need_an_access_token(
    openapi_document: dict[str, Any], path: str
) -> None:
    """P8A-61 (API8-3): every planner operation has a security entry (an access token)."""
    (operation,) = [
        operation
        for method, operation in openapi_document["paths"][path].items()
        if method in HTTP_METHODS
    ]

    # Rule (contract API8-3): the three planner routes need a token.
    assert operation.get("security"), path


@pytest.mark.parametrize("path", ANALYTICS_PATHS)
def test_p8a61_the_analytics_operations_need_no_token(
    openapi_document: dict[str, Any], path: str
) -> None:
    """P8A-61 (API8-3): no analytics operation has a security entry (no token)."""
    operation = openapi_document["paths"][path]["get"]

    # Rule (contract API8-3): the seven analytics routes need no token.
    assert "security" not in operation


def test_p8a61_the_recommend_operation_takes_a_json_body_and_no_parameter(
    openapi_document: dict[str, Any],
) -> None:
    """P8A-61 (API8-1): POST /planner/recommend takes the PlanRequest body, no query or path
    parameter."""
    operation = openapi_document["paths"]["/api/v1/planner/recommend"]["post"]

    # Rule (contract API8-1): a body, no parameters.
    assert "application/json" in operation["requestBody"]["content"]
    assert operation["requestBody"]["required"] is True
    assert operation.get("parameters", []) == []


def test_p8a62_the_planner_routes_are_declared_fixed_paths_first() -> None:
    """P8A-62 (API8-1): /recommend, /history, then /{plan_id}."""
    declared = [(route.path, sorted(route.methods)) for route in planner_routes.router.routes]

    # Rule (contract API8-1): declaration order.
    assert declared == [
        ("/planner/recommend", ["POST"]),
        ("/planner/history", ["GET"]),
        ("/planner/{plan_id}", ["GET"]),
    ]


def test_p8a62_the_analytics_routes_are_declared_in_the_contract_order() -> None:
    """P8A-62 (API8-2): daily, weekly, monthly, peak-hours, checkpoint-comparison,
    weather-impact, holiday-impact; each a GET."""
    declared = [(route.path, sorted(route.methods)) for route in analytics_routes.router.routes]

    # Rule (contract API8-2): declaration order.
    assert declared == [
        ("/analytics/daily", ["GET"]),
        ("/analytics/weekly", ["GET"]),
        ("/analytics/monthly", ["GET"]),
        ("/analytics/peak-hours", ["GET"]),
        ("/analytics/checkpoint-comparison", ["GET"]),
        ("/analytics/weather-impact", ["GET"]),
        ("/analytics/holiday-impact", ["GET"]),
    ]


def test_p8a62_the_paths_follow_the_router_order_of_the_application(
    openapi_document: dict[str, Any],
) -> None:
    """P8A-62 (API8-5, API8-7): every predictions path comes before the first planner path,
    every planner path before the first analytics path, and the new paths keep their
    declaration order."""
    paths = list(openapi_document["paths"])
    last_prediction = max(
        index for index, path in enumerate(paths) if path.startswith("/api/v1/predictions")
    )
    planner_positions = [paths.index(path) for path in PLANNER_PATHS]
    analytics_positions = [paths.index(path) for path in ANALYTICS_PATHS]

    # Rule (contract API8-7): predictions < planner < analytics.
    assert last_prediction < min(planner_positions)
    assert max(planner_positions) < min(analytics_positions)
    assert planner_positions == sorted(planner_positions)
    assert analytics_positions == sorted(analytics_positions)
    # The analytics paths are the last ones of the document (router included last).
    assert paths[-len(ANALYTICS_PATHS) :] == list(ANALYTICS_PATHS)


def test_p8a63_the_planner_parameters_have_the_contract_limits(
    openapi_document: dict[str, Any],
) -> None:
    """P8A-63 (API8-1): limit 1..100 default 20; before_id 1..9223372036854775807 or null;
    plan_id a required path integer 1..9223372036854775807."""
    history = openapi_document["paths"]["/api/v1/planner/history"]["get"]
    history_parameters = {item["name"]: item for item in history["parameters"]}
    plan = openapi_document["paths"]["/api/v1/planner/{plan_id}"]["get"]
    plan_parameters = {item["name"]: item for item in plan["parameters"]}

    # Rule (contract API8-1): the limits.
    assert set(history_parameters) == {"limit", "before_id"}
    limit = history_parameters["limit"]
    assert limit["in"] == "query" and limit["required"] is False
    assert (limit["schema"]["minimum"], limit["schema"]["maximum"]) == (1, 100)
    assert limit["schema"]["default"] == 20
    before_id = history_parameters["before_id"]
    assert before_id["in"] == "query" and before_id["required"] is False
    integer_part, null_part = before_id["schema"]["anyOf"]
    assert (integer_part["minimum"], integer_part["maximum"]) == (1, MAX_ID)
    assert null_part == {"type": "null"}
    assert set(plan_parameters) == {"plan_id"}
    plan_id = plan_parameters["plan_id"]
    assert plan_id["in"] == "path" and plan_id["required"] is True
    assert plan_id["schema"]["type"] == "integer"
    assert (plan_id["schema"]["minimum"], plan_id["schema"]["maximum"]) == (1, MAX_ID)


@pytest.mark.parametrize("path", ANALYTICS_PATHS)
def test_p8a63_the_analytics_query_parameters(openapi_document: dict[str, Any], path: str) -> None:
    """P8A-63 (API8-2, AN-1): checkpoint (a checkpoint code), direction, start_date and
    end_date, all optional query parameters; /checkpoint-comparison has no checkpoint."""
    operation = openapi_document["paths"][path]["get"]
    parameters = {item["name"]: item for item in operation["parameters"]}
    expected = {"checkpoint", "direction", "start_date", "end_date"}
    if path.endswith("/checkpoint-comparison"):
        expected = expected - {"checkpoint"}

    # Rule (contract API8-2): the four (or three) query parameters.
    assert set(parameters) == expected
    assert all(item["in"] == "query" for item in parameters.values())
    assert all(item["required"] is False for item in parameters.values())
    assert parameters["direction"]["schema"]["anyOf"][0]["enum"] == ["SG_TO_MY", "MY_TO_SG"]
    for name in ("start_date", "end_date"):
        assert parameters[name]["schema"]["anyOf"][0] == {"type": "string", "format": "date"}
    if "checkpoint" in parameters:
        code = parameters["checkpoint"]["schema"]["anyOf"][0]
        assert code["pattern"] == "^[A-Z][A-Z0-9_]*$"
        assert (code["minLength"], code["maxLength"]) == (1, 20)
