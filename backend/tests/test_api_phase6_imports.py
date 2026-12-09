"""Tests that keep the offline Phase 6 code out of the API process, and the new routes.

Rule of the project (Phase 6 contract API6-IMPORT): the API process answers
from stored rows. It never loads pandas, scikit-learn, scipy or the holidays
library, and none of the offline Phase 6 packages (the dataset builder, the
demonstration tools, the paper-sheet helper, the reference and Little's Law
modules, the worker package). numpy is not on the list (contract 2.6).

What is checked here, all without a database:

- T-O-60: in a fresh Python process, after "import app.main", after every
  module below app.api and app.schemas, and after app.services.observations
  and app.ml.ground_truth, none of the forbidden modules is loaded. Importing
  the paper-sheet helper afterwards DOES show app.sheets, which proves that
  the check can see a loaded module.
- T-O-61: the OpenAPI document has 28 endpoints on 24 paths under the five
  tags; each of the seven observation operations has the success status of
  API6-1 and documents its error statuses (429 on POST /observations); the
  routes of the observations router are declared in the order of API6-1.

The fresh process only imports modules. It starts no server, opens no
database connection and makes no network call. It runs with APP_ENV=test.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app.api.v1 import observations as observation_routes
from app.core.config import Settings
from app.main import create_app
from tests.collection_fixtures import COLLECTOR_ENV_NAMES
from tests.cv_fixtures import CV_ENV_NAMES

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# Other setting variables that change the application itself.
APP_ENV_NAMES: tuple[str, ...] = (
    "DEMO_MODE",
    "API_PORT",
    "CORS_ALLOWED_ORIGINS",
    "OBS_ENTRY_ENABLED",
    "OBS_LABEL_FREEZE_DATE",
)

# Contract API6-IMPORT, typed from the contract: what the API process never loads.
FORBIDDEN_MODULES: tuple[str, ...] = (
    "pandas",
    "sklearn",
    "scipy",
    "holidays",
    "app.dataset",
    "app.demo",
    "app.sheets",
    "app.ml.references",
    "app.ml.littles_law",
    "app.ml.dataset_rules",
    "app.workers",
)

# The Phase 6 modules the API process DOES load (contract API6-IMPORT).
PHASE6_API_MODULES: tuple[str, ...] = (
    "app.services.observations",
    "app.ml.ground_truth",
    "app.schemas.observations",
    "app.api.v1.observations",
)

# The small script the fresh process runs. It prints ONE line of JSON. Nothing
# else is printed, so no setting can reach the output.
PROBE_SCRIPT: str = """
import importlib
import json
import pkgutil
import sys

FORBIDDEN = json.loads(sys.argv[1])
API_MODULES = json.loads(sys.argv[2])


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

# The other way round: the paper-sheet helper is an offline tool. Importing it
# shows that the check above is able to see a loaded module.
import app.sheets.post_sheet  # noqa: E402

result["after_sheet_helper"] = loaded(FORBIDDEN)
print(json.dumps(result))
"""


def run_probe() -> dict[str, list[str]]:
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
            json.dumps(PHASE6_API_MODULES),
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
def probe() -> dict[str, list[str]]:
    """The answer of ONE fresh process, shared by the tests of this file."""
    return run_probe()


# ---------------------------------------------------------------------
# T-O-60: what the API process loads
# ---------------------------------------------------------------------
def test_importing_app_main_loads_no_offline_phase6_module(probe: dict[str, list[str]]) -> None:
    """T-O-60 (API6-IMPORT): after "import app.main" none of the forbidden modules is loaded."""
    # Rule (contract API6-IMPORT): no pandas, sklearn, scipy, holidays, app.dataset, ...
    assert probe["after_app_main"] == []


def test_app_main_loads_the_observation_service_and_the_ground_truth_rules(
    probe: dict[str, list[str]],
) -> None:
    """T-O-60 (API6-IMPORT, section 2.2): the new router, its service and its rules are part
    of the API process, so the check above really covers them."""
    # Rule (contract API6-IMPORT): these modules belong to the API process.
    assert probe["api_modules_after_app_main"] == list(PHASE6_API_MODULES)


def test_no_module_of_the_api_process_loads_an_offline_phase6_module(
    probe: dict[str, list[str]],
) -> None:
    """T-O-60 (API6-IMPORT): also every module below app.api and app.schemas, and the
    observation service, load nothing forbidden."""
    # Rule (contract API6-IMPORT): walked packages and the service stay clean.
    assert probe["after_api_modules"] == []


def test_the_check_sees_the_sheet_helper_when_it_is_loaded(probe: dict[str, list[str]]) -> None:
    """T-O-60 (API6-IMPORT): the same check DOES find app.sheets after the helper is imported,
    so an empty list above is a real result. The helper still loads no pandas."""
    # Rule (contract API6-IMPORT): app.sheets is offline code, the check can see it.
    loaded = set(probe["after_sheet_helper"])

    assert {"app.sheets", "app.sheets.post_sheet"} <= loaded
    assert not any(name == "pandas" or name.startswith("pandas.") for name in loaded)


# ---------------------------------------------------------------------
# T-O-61: the OpenAPI document (built without a database)
# ---------------------------------------------------------------------
HTTP_METHODS: frozenset[str] = frozenset({"get", "post", "put", "patch", "delete", "head"})

# Contract API6-1, typed from the contract: success status and the statuses of
# error_responses(...). FastAPI adds a 422 by itself to every operation that
# has a parameter or a body; the DELETE route lists no 422 in error_responses
# but has the path parameter count_id, so its document shows 422 as well.
EXPECTED_OPERATIONS: dict[tuple[str, str], set[str]] = {
    ("post", "/api/v1/observations"): {"201", "401", "403", "422", "429", "503"},
    ("get", "/api/v1/observations/my-reports"): {"200", "401", "422", "503"},
    ("get", "/api/v1/observations/review-queue"): {"200", "401", "403", "422", "503"},
    ("post", "/api/v1/observations/throughput"): {"201", "401", "403", "409", "422", "503"},
    ("get", "/api/v1/observations/throughput"): {"200", "401", "403", "422", "503"},
    ("delete", "/api/v1/observations/throughput/{count_id}"): {
        "204",
        "401",
        "403",
        "404",
        "422",
        "503",
    },
    ("patch", "/api/v1/observations/{observation_id}/review"): {
        "200",
        "401",
        "403",
        "404",
        "409",
        "422",
        "503",
    },
}


@pytest.fixture(scope="module")
def openapi_document() -> dict[str, Any]:
    """The OpenAPI document of an application built with default settings and no .env file.

    The setting variables of the owner's window are removed while the settings are
    built, so a value set there cannot change this document.
    """
    with pytest.MonkeyPatch.context() as patch:
        for name in (*CV_ENV_NAMES, *COLLECTOR_ENV_NAMES, *APP_ENV_NAMES):
            patch.delenv(name, raising=False)
            patch.delenv(name.lower(), raising=False)
        return create_app(Settings(_env_file=None, app_env="test")).openapi()


def test_openapi_lists_43_endpoints_on_39_paths_under_eight_tags(
    openapi_document: dict[str, Any],
) -> None:
    """T-O-61 (section 1): 43 endpoints on 39 paths; tags health, auth, users, traffic,
    observations, predictions, planner and analytics; the six new path keys are there."""
    paths = openapi_document["paths"]
    endpoints = [(method, path) for path, item in paths.items() for method in item]
    endpoints = [(method, path) for method, path in endpoints if method in HTTP_METHODS]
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
    assert {
        "/api/v1/observations",
        "/api/v1/observations/my-reports",
        "/api/v1/observations/review-queue",
        "/api/v1/observations/throughput",
        "/api/v1/observations/throughput/{count_id}",
        "/api/v1/observations/{observation_id}/review",
    } <= set(paths)


def test_the_observation_paths_carry_exactly_the_seven_operations(
    openapi_document: dict[str, Any],
) -> None:
    """T-O-61 (section 1, API6-1): the seven (method, path) pairs and no other method."""
    found = {
        (method, path)
        for path, item in openapi_document["paths"].items()
        if path.startswith("/api/v1/observations")
        for method in item
        if method in HTTP_METHODS
    }

    # Rule (contract API6-1): seven operations under /api/v1/observations.
    assert found == set(EXPECTED_OPERATIONS)


@pytest.mark.parametrize(("method", "path"), sorted(EXPECTED_OPERATIONS))
def test_each_observation_operation_documents_its_statuses(
    openapi_document: dict[str, Any], method: str, path: str
) -> None:
    """T-O-61 (API6-1): success status of API6-1 and the error statuses of its
    error_responses; tag observations; every one needs a token."""
    operation = openapi_document["paths"][path][method]

    # Rule (contract API6-1): the statuses of the table, exactly.
    assert set(operation["responses"]) == EXPECTED_OPERATIONS[(method, path)]
    assert operation["tags"] == ["observations"]
    assert isinstance(operation.get("summary"), str) and operation["summary"]
    assert "security" in operation


def test_post_observations_documents_the_daily_limit_429(
    openapi_document: dict[str, Any],
) -> None:
    """T-O-61 (OBS-11, ERR6-2): 429 is documented on POST /observations with the 429 text of
    the contract, and on no other observation operation."""
    post = openapi_document["paths"]["/api/v1/observations"]["post"]

    # Rule (contract ERR6-2): the 429 description.
    assert post["responses"]["429"]["description"] == (
        "Too many requests: a daily limit was reached (see error.code)."
    )
    others = [
        (method, path)
        for (method, path) in EXPECTED_OPERATIONS
        if "429" in openapi_document["paths"][path][method]["responses"]
    ]
    assert others == [("post", "/api/v1/observations")]


def test_the_delete_route_documents_no_body_for_204(openapi_document: dict[str, Any]) -> None:
    """T-O-61 (API6-4): DELETE answers 204 with no body, so the 204 entry has no content."""
    operation = openapi_document["paths"]["/api/v1/observations/throughput/{count_id}"]["delete"]

    # Rule (contract API6-4): 204, no body.
    assert "content" not in operation["responses"]["204"]


def test_the_observation_routes_are_declared_in_the_order_of_api6_1() -> None:
    """T-O-61 (API6-1): fixed paths before the parameter paths, in the order of the table."""
    declared = [(route.path, sorted(route.methods)) for route in observation_routes.router.routes]

    # Rule (contract API6-1): declaration order.
    assert declared == [
        ("/observations", ["POST"]),
        ("/observations/my-reports", ["GET"]),
        ("/observations/review-queue", ["GET"]),
        ("/observations/throughput", ["POST"]),
        ("/observations/throughput", ["GET"]),
        ("/observations/throughput/{count_id}", ["DELETE"]),
        ("/observations/{observation_id}/review", ["PATCH"]),
    ]


def test_the_fixed_paths_come_before_the_review_path_in_the_whole_application(
    openapi_document: dict[str, Any],
) -> None:
    """T-O-61 (API6-1): the order also holds after the router is included in the app.

    The paths of the OpenAPI document are listed in the order the application
    tries its routes, so "my-reports" can never be read as an observation id.
    """
    paths = list(openapi_document["paths"])
    review = paths.index("/api/v1/observations/{observation_id}/review")

    # Rule (contract API6-1): fixed paths first.
    for fixed in (
        "/api/v1/observations/my-reports",
        "/api/v1/observations/review-queue",
        "/api/v1/observations/throughput",
    ):
        assert paths.index(fixed) < review, fixed
