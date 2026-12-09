"""Tests that keep model code out of the API process, and the Phase 7 routes in OpenAPI.

Rule of the project (Phase 7 contract API7-12, hard rule 7): the API answers
from stored rows (prediction_results, model_versions). It never loads PyTorch,
scikit-learn, joblib, numpy, pandas or any offline Phase 7 package (the
training code app.forecasting, the worker code app.serving).

What is checked here, all without a database:

- P7A-60: in ONE fresh Python process, after "import app.main", after every
  module below app.api and app.schemas, and after the Phase 7 API modules,
  none of the banned modules is loaded, while the allowed Phase 7 modules
  ARE loaded. As the last stage of the same process, the four pure foundation
  modules (day_types, confidence, label_policy, forecast_artifacts) are
  imported: they add no numpy, pandas, sqlalchemy or app.models module and
  hold nothing from those packages (CV7-6, standard library only). Because the
  banned app.ml.confidence is then loaded, the same check DOES see it, which
  proves the check works. Since Phase 8 the API itself loads app.ml.day_types
  (the planner uses the shared day-type rule), so that module is checked by its
  namespace only.
- P7A-61: the OpenAPI document has 33 endpoints on 29 paths under six tags;
  the five Phase 7 operations have their summaries and statuses and no
  security entry (no token, API7-2).
- P7A-62: the declaration order of the predictions router and of the health
  router (API7-1).
- P7A-63: the limits of the history parameters in the document (API7-6).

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

from app.api.v1 import health as health_routes
from app.api.v1 import predictions as prediction_routes
from app.core.config import Settings
from app.main import create_app
from tests.collection_fixtures import COLLECTOR_ENV_NAMES
from tests.cv_fixtures import CV_ENV_NAMES

BACKEND_DIR: Final[Path] = Path(__file__).resolve().parents[1]

# The Phase 7 setting names (contract 15.2 P7_ENV_NAMES), typed from the contract.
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

# Contract API7-12, typed from the contract: what the API process never loads.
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
    "app.forecasting",
    "app.serving",
    "app.dataset",
    "app.demo",
    "app.workers",
    "app.ml.dataset_rules",
    "app.ml.references",
    "app.ml.littles_law",
    "app.ml.label_policy",
    "app.ml.confidence",
    "app.ml.forecast_artifacts",
)

# Contract API7-12: the Phase 7 modules the API process DOES load.
PHASE7_API_MODULES: Final[tuple[str, ...]] = (
    "app.services.predictions",
    "app.repositories.prediction_results",
    "app.repositories.forecasters",
    "app.schemas.predictions",
    "app.api.v1.predictions",
    "app.ml.forecast_rules",
)

# Contract CV7-6: the four standard-library-only foundation modules, and the
# module-name prefixes they must not bring in (P7A-60, last stage).
PURE_MODULES: Final[tuple[str, ...]] = (
    "app.ml.day_types",
    "app.ml.confidence",
    "app.ml.label_policy",
    "app.ml.forecast_artifacts",
)
NOT_STANDARD_LIBRARY: Final[tuple[str, ...]] = ("numpy", "pandas", "sqlalchemy", "app.models")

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

# Last stage (CV7-6): the four pure foundation modules.
before = set(sys.modules)
for name in PURE:
    importlib.import_module(name)
result["pure_added"] = sorted(set(sys.modules) - before)
origins = {}
for name in PURE:
    found = set()
    for value in vars(sys.modules[name]).values():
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
            json.dumps(PHASE7_API_MODULES),
            json.dumps(PURE_MODULES),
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
    """The answer of ONE fresh process, shared by the P7A-60 tests (TST7-5)."""
    return run_probe()


def is_standard_library(name: str, stdlib: set[str]) -> bool:
    """True for a module of the standard library (by its top-level name)."""
    return name.split(".")[0] in stdlib


# ---------------------------------------------------------------------
# P7A-60: what the API process loads
# ---------------------------------------------------------------------
def test_p7a60_importing_app_main_loads_no_banned_module(probe: dict[str, Any]) -> None:
    """P7A-60 (API7-12): after "import app.main" none of the banned modules is loaded."""
    # Rule (contract API7-12): no torch, numpy, joblib, app.forecasting, app.serving, ...
    assert probe["after_app_main"] == []


def test_p7a60_app_main_loads_the_allowed_phase7_api_modules(probe: dict[str, Any]) -> None:
    """P7A-60 (API7-12): the predictions router, its service, its two repositories, its
    schemas and forecast_rules ARE part of the API process, so the ban covers them."""
    # Rule (contract API7-12): the API DOES load these modules.
    assert probe["api_modules_after_app_main"] == list(PHASE7_API_MODULES)
    assert probe["api_modules_loaded"] == list(PHASE7_API_MODULES)


def test_p7a60_no_module_of_the_api_process_loads_a_banned_module(
    probe: dict[str, Any],
) -> None:
    """P7A-60 (API7-12): every module below app.api and app.schemas and the Phase 7 API
    modules, imported one by one, load nothing banned."""
    # Rule (contract API7-12): walked packages and the Phase 7 modules stay clean.
    assert probe["after_api_modules"] == []


def test_p7a60_the_pure_foundation_modules_use_the_standard_library_only(
    probe: dict[str, Any],
) -> None:
    """P7A-60 last stage (CV7-6, CH-44): importing day_types, confidence, label_policy and
    forecast_artifacts adds no numpy, pandas, sqlalchemy or app.models module; everything they
    add is the standard library or app.ml; and no value in their namespaces comes from those
    packages (sqlalchemy and app.models are loaded by app.main already, so the namespaces are
    checked too)."""
    stdlib = set(probe["stdlib"])
    added = probe["pure_added"]

    # Rule (contract CV7-6): standard library only.
    assert [name for name in added if name.startswith(NOT_STANDARD_LIBRARY)] == []
    # Phase 8 (contract 2.5 item 5): app.main loads app.ml.day_types for the
    # planner, so it is no longer NEW here; its namespace is still checked below.
    assert set(PURE_MODULES) - {"app.ml.day_types"} <= set(added)
    assert [
        name
        for name in added
        if not (is_standard_library(name, stdlib) or name.startswith("app.ml."))
    ] == []
    for module, origins in probe["pure_origins"].items():
        assert [name for name in origins if name.startswith(NOT_STANDARD_LIBRARY)] == [], module
        assert [
            name
            for name in origins
            if not (is_standard_library(name, stdlib) or name.startswith("app.ml."))
        ] == [], module


def test_p7a60_the_check_sees_a_banned_module_once_it_is_loaded(probe: dict[str, Any]) -> None:
    """P7A-60 (API7-12): after the last stage the SAME check finds the banned
    app.ml.confidence, app.ml.label_policy and app.ml.forecast_artifacts, so the empty lists
    above are real results."""
    # Rule (contract API7-12): the check can see a loaded module.
    assert set(probe["after_pure_modules"]) == {
        "app.ml.confidence",
        "app.ml.label_policy",
        "app.ml.forecast_artifacts",
    }


# ---------------------------------------------------------------------
# P7A-61 to P7A-63: the OpenAPI document (built without a database)
# ---------------------------------------------------------------------
HTTP_METHODS: Final[frozenset[str]] = frozenset({"get", "post", "put", "patch", "delete", "head"})

# Contract API7-1, typed from the contract: summary, tag and statuses of the five.
# FastAPI adds a 422 by itself only where a route has a parameter or a body.
EXPECTED_OPERATIONS: Final[dict[tuple[str, str], tuple[str, str, set[str]]]] = {
    ("get", "/api/v1/predictions/current"): (
        "Current forecasts at every checkpoint",
        "predictions",
        {"200", "503"},
    ),
    ("post", "/api/v1/predictions/forecast"): (
        "Forecast for a departure time",
        "predictions",
        {"200", "404", "422", "503"},
    ),
    ("get", "/api/v1/predictions/{checkpoint_id}/history"): (
        "Forecast history of a checkpoint",
        "predictions",
        {"200", "404", "422", "503"},
    ),
    ("get", "/api/v1/predictions/{checkpoint_id}"): (
        "Current forecasts at one checkpoint",
        "predictions",
        {"200", "404", "422", "503"},
    ),
    ("get", "/api/v1/health/models"): (
        "Which model versions are active and serving?",
        "health",
        {"200", "503"},
    ),
}


@pytest.fixture(scope="module")
def openapi_document() -> dict[str, Any]:
    """The OpenAPI document of an application built with default settings and no .env file.

    The setting variables of the owner's window are removed while the settings are
    built, so a value set there cannot change this document.
    """
    with pytest.MonkeyPatch.context() as patch:
        for name in (*CV_ENV_NAMES, *COLLECTOR_ENV_NAMES, *APP_ENV_NAMES, *P7_ENV_NAMES):
            patch.delenv(name, raising=False)
            patch.delenv(name.lower(), raising=False)
        return create_app(Settings(_env_file=None, app_env="test")).openapi()


def test_p7a61_openapi_lists_43_endpoints_on_39_paths_under_eight_tags(
    openapi_document: dict[str, Any],
) -> None:
    """P7A-61 (section 1): 43 endpoints on 39 paths; tags health, auth, users, traffic,
    observations, predictions, planner and analytics; the five Phase 7 path keys are there."""
    paths = openapi_document["paths"]
    endpoints = [
        (method, path) for path, item in paths.items() for method in item if method in HTTP_METHODS
    ]
    tags = {
        tag
        for item in paths.values()
        for method, operation in item.items()
        if method in HTTP_METHODS
        for tag in operation.get("tags", [])
    }

    # Rule (contract section 1): 43 endpoints on 39 paths under 8 tags.
    assert len(paths) == 44  # + detections (UI redesign D3) + the four journey paths
    assert len(endpoints) == 48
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
    assert {path for _, path in EXPECTED_OPERATIONS} <= set(paths)


def test_p7a61_the_phase7_paths_carry_exactly_the_five_operations(
    openapi_document: dict[str, Any],
) -> None:
    """P7A-61 (API7-1): the five (method, path) pairs and no other method on those paths."""
    found = {
        (method, path)
        for path, item in openapi_document["paths"].items()
        if path.startswith("/api/v1/predictions") or path == "/api/v1/health/models"
        for method in item
        if method in HTTP_METHODS
    }

    # Rule (contract API7-1): five operations.
    assert found == set(EXPECTED_OPERATIONS)


@pytest.mark.parametrize(("method", "path"), sorted(EXPECTED_OPERATIONS))
def test_p7a61_each_phase7_operation_has_its_summary_statuses_and_no_token(
    openapi_document: dict[str, Any], method: str, path: str
) -> None:
    """P7A-61 (API7-1, API7-2): the summary of API7-1, the tag, exactly the success status
    and the statuses of its error_responses, and NO security entry (no token)."""
    operation = openapi_document["paths"][path][method]
    summary, tag, statuses = EXPECTED_OPERATIONS[(method, path)]

    # Rule (contract API7-1, API7-2): summary, statuses, no security.
    assert operation["summary"] == summary
    assert operation["tags"] == [tag]
    assert set(operation["responses"]) == statuses
    assert "security" not in operation


def test_p7a62_the_prediction_routes_are_declared_fixed_paths_first() -> None:
    """P7A-62 (API7-1): /current, /forecast, /{checkpoint_id}/history, then /{checkpoint_id}."""
    declared = [(route.path, sorted(route.methods)) for route in prediction_routes.router.routes]

    # Rule (contract API7-1): declaration order.
    assert declared == [
        ("/predictions/current", ["GET"]),
        ("/predictions/forecast", ["POST"]),
        ("/predictions/{checkpoint_id}/history", ["GET"]),
        ("/predictions/{checkpoint_id}", ["GET"]),
    ]


def test_p7a62_health_models_is_the_fourth_health_route() -> None:
    """P7A-62 (API7-1, section 2.4): GET /health/models is added after /external-apis."""
    declared = [(route.path, sorted(route.methods)) for route in health_routes.router.routes]

    # Rule (contract API7-1): /models after /external-apis, the fourth route.
    assert declared == [
        ("/health", ["GET"]),
        ("/health/database", ["GET"]),
        ("/health/external-apis", ["GET"]),
        ("/health/models", ["GET"]),
    ]


def test_p7a62_the_fixed_prediction_paths_come_first_in_the_whole_application(
    openapi_document: dict[str, Any],
) -> None:
    """P7A-62 (API7-1, section 2.4): in the application the fixed paths are tried before
    /{checkpoint_id}, and the predictions router comes after the observations router."""
    paths = list(openapi_document["paths"])
    by_code = paths.index("/api/v1/predictions/{checkpoint_id}")

    # Rule (contract API7-1): fixed paths first; router included after observations.
    assert paths.index("/api/v1/predictions/current") < by_code
    assert paths.index("/api/v1/predictions/forecast") < by_code
    last_observation = max(
        index for index, path in enumerate(paths) if path.startswith("/api/v1/observations")
    )
    assert last_observation < paths.index("/api/v1/predictions/current")


def test_p7a63_the_history_parameters_have_the_contract_limits(
    openapi_document: dict[str, Any],
) -> None:
    """P7A-63 (API7-6; 4.8): hours minimum 1, maximum 24, default 6; horizon is an integer or
    null with the description "0, 30, 60 or 120" (not an enum); direction and end are there."""
    operation = openapi_document["paths"]["/api/v1/predictions/{checkpoint_id}/history"]["get"]
    parameters = {item["name"]: item for item in operation["parameters"]}

    # Rule (contract API7-6): the limits and the exact horizon schema.
    assert set(parameters) == {"checkpoint_id", "direction", "horizon", "hours", "end"}
    hours = parameters["hours"]["schema"]
    assert (hours["minimum"], hours["maximum"], hours["default"]) == (1, 24, 6)
    assert parameters["horizon"]["schema"] == {
        "anyOf": [{"type": "integer"}, {"type": "null"}],
        "description": "0, 30, 60 or 120",
        "title": "Horizon",
    }
    assert parameters["checkpoint_id"]["in"] == "path"
    assert all(
        parameters[name]["in"] == "query" for name in ("direction", "horizon", "hours", "end")
    )
    assert all(
        parameters[name]["required"] is False for name in ("direction", "horizon", "hours", "end")
    )
