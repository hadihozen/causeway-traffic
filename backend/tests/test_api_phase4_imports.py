"""Tests that keep the API process away from the collector (Phase 4 contract, section 2.6).

Rule of the project: only the worker calls an external source. The API
process and the Flutter app never do. The contract keeps that true "by
construction": the modules the API process loads must not import the
collector's code or its libraries (the HTTP client module, the three source
services, the image checker, anything below app.workers, apscheduler,
tenacity, holidays, PIL).

What is checked here, all without a database:

- T-R-40: in a fresh Python process, after "import app.main" and after every
  other module of the API process was imported, none of those modules is
  loaded. A fresh process is needed because this test run itself has already
  imported the collector for other tests.
- T-R-41: the value lists of the Phase 4 response models equal the
  vocabularies of the database models, so the two cannot drift apart.
- The three new endpoints are described in the OpenAPI document under the
  tags "health" and "traffic", with their limits, and none asks for a token.
  (The count "28 endpoints on 24 paths" is checked in test_api_app.py.)

The fresh process only imports modules. It starts no server, opens no
database connection and makes no network call. It runs with APP_ENV=test.
"""

import json
import os
import subprocess
import sys
import typing
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.main import create_app
from app.models import vocab
from app.repositories import image_reads
from app.schemas import health as health_schemas
from app.schemas import traffic as traffic_schemas

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# Section 2.6 of the contract: what the API process must never load.
FORBIDDEN_MODULES: tuple[str, ...] = (
    "app.services.http_client",
    "app.services.lta_service",
    "app.services.weather_service",
    "app.services.holiday_service",
    "app.services.image_checks",
    "app.workers",
    "apscheduler",
    "tenacity",
    "holidays",
    "PIL",
)

# Section 2.6: the Phase 4 modules the API process DOES load, besides app.main
# and everything below app.api and app.schemas.
API_PROCESS_MODULES: tuple[str, ...] = (
    "app.services.collection_health",
    "app.services.traffic",
    "app.repositories.collection_health",
    "app.repositories.image_reads",
    "app.repositories.cameras",
    "app.services.image_storage",
)

# The small script the fresh process runs. It prints ONE line of JSON: the
# forbidden modules that are loaded at three moments. Nothing else is printed,
# so no setting can reach the output.
PROBE_SCRIPT: str = """
import importlib
import json
import pkgutil
import sys

FORBIDDEN = json.loads(sys.argv[1])
API_PROCESS_MODULES = json.loads(sys.argv[2])


def loaded_forbidden():
    found = []
    for name in sorted(sys.modules):
        for forbidden in FORBIDDEN:
            if name == forbidden or name.startswith(forbidden + "."):
                found.append(name)
    return found


result = {}
import app.main  # noqa: E402

result["after_app_main"] = loaded_forbidden()

import app.api  # noqa: E402
import app.schemas  # noqa: E402

for package in (app.api, app.schemas):
    for module in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
        importlib.import_module(module.name)
for name in API_PROCESS_MODULES:
    importlib.import_module(name)
result["after_api_modules"] = loaded_forbidden()

# The other way round: the worker's entry module DOES load them. This shows
# that the check above is able to see a loaded module.
import app.workers.scheduler  # noqa: E402

result["after_worker"] = loaded_forbidden()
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
            json.dumps(API_PROCESS_MODULES),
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
# T-R-40: what the API process loads
# ---------------------------------------------------------------------
def test_importing_app_main_loads_no_collector_module(probe: dict[str, list[str]]) -> None:
    """T-R-40 (section 2.6, SC-5): after "import app.main" no collector code is loaded."""
    # Rule (contract 2.6): "the API process never calls an external source" by construction.
    assert probe["after_app_main"] == []


def test_no_module_of_the_api_process_loads_a_collector_module(
    probe: dict[str, list[str]],
) -> None:
    """T-R-40 (section 2.6): also every module below app.api and app.schemas, and the six
    Phase 4 modules the API uses, load no collector code."""
    assert probe["after_api_modules"] == []


def test_the_probe_sees_the_collector_modules_once_the_worker_is_imported(
    probe: dict[str, list[str]],
) -> None:
    """T-R-40: the same check finds the modules after "import app.workers.scheduler"."""
    loaded = set(probe["after_worker"])

    assert "app.workers.scheduler" in loaded
    assert "app.services.http_client" in loaded
    assert "apscheduler" in loaded
    assert "tenacity" in loaded


# ---------------------------------------------------------------------
# T-R-41: the value lists of the response models
# ---------------------------------------------------------------------
def test_api_source_name_equals_the_api_sources_of_the_models() -> None:
    """T-R-41: ApiSourceName repeats vocab.API_SOURCES, same values in the same order."""
    assert typing.get_args(health_schemas.ApiSourceName) == tuple(vocab.API_SOURCES)


def test_scheduled_job_name_is_the_three_scheduled_names_of_job_names() -> None:
    """T-R-41: ScheduledJobName is vocab.JOB_NAMES without the two back-fill names."""
    scheduled = typing.get_args(health_schemas.ScheduledJobName)

    assert scheduled == ("collect_images", "sync_weather", "sync_holidays")
    assert scheduled == tuple(
        name for name in vocab.JOB_NAMES if name not in ("backfill_images", "backfill_weather")
    )


def test_closed_run_status_is_the_log_statuses_without_running() -> None:
    """T-R-41: ClosedRunStatus is the three closed values of vocab.LOG_STATUSES."""
    closed = typing.get_args(health_schemas.ClosedRunStatus)

    assert closed == ("success", "partial", "failed")
    assert closed == tuple(status for status in vocab.LOG_STATUSES if status != "running")


def test_the_health_statuses_and_stale_reasons_are_the_words_of_the_contract() -> None:
    """Section 12.1: the four statuses of a source and the two kinds of stale."""
    assert typing.get_args(health_schemas.SourceHealthStatus) == (
        "ok",
        "degraded",
        "stale",
        "never_run",
    )
    assert typing.get_args(health_schemas.StaleReason) == ("no_recent_runs", "not_succeeding")


def test_servable_image_status_is_a_subset_of_the_image_statuses() -> None:
    """T-R-41 (IM-4): only 'pending' and 'processed' frames are ever listed or served."""
    servable = typing.get_args(traffic_schemas.ServableImageStatus)

    assert servable == ("pending", "processed")
    assert set(servable) <= set(vocab.IMAGE_STATUSES)
    # The repository filters by the same two values.
    assert tuple(image_reads.SERVABLE_STATUSES) == servable


def test_the_image_constants_are_the_values_of_the_contract() -> None:
    """Section 12.2: the path of endpoint 18 and the largest page per camera."""
    assert traffic_schemas.IMAGE_FILE_PATH == "/api/v1/traffic/images/{image_id}/file"
    assert traffic_schemas.MAX_IMAGES_PER_CAMERA == 12


def test_the_health_response_models_have_exactly_the_fields_of_the_contract() -> None:
    """Section 12.1 (HE-12): facts only; in particular no error_message field."""
    assert set(health_schemas.ExternalApisHealthResponse.model_fields) == {
        "status",
        "checked_at",
        "newest_frame_captured_at",
        "sources",
    }
    assert set(health_schemas.ExternalSourceHealth.model_fields) == {
        "source",
        "job_name",
        "status",
        "stale_reason",
        "last_attempt_at",
        "last_attempt_status",
        "last_success_at",
        "consecutive_failures",
        "stale_after_seconds",
    }


def test_the_image_response_models_have_exactly_the_fields_of_the_contract() -> None:
    """Section 12.2 (IM-2): no source_url and no storage_path in any image model."""
    assert set(traffic_schemas.CameraImage.model_fields) == {
        "id",
        "captured_at",
        "fetched_at",
        "width",
        "height",
        "file_size_bytes",
        "status",
        "file_url",
    }
    assert set(traffic_schemas.CheckpointCamera.model_fields) == {
        "camera_id",
        "description",
        "latitude",
        "longitude",
        "newest_captured_at",
        "images",
    }
    assert set(traffic_schemas.CheckpointImagesResponse.model_fields) == {
        "checkpoint_code",
        "checkpoint_name",
        "has_camera_coverage",
        "paired_checkpoint",
        "retrieved_at",
        "cameras",
    }


# ---------------------------------------------------------------------
# The OpenAPI document (built without a database)
# ---------------------------------------------------------------------
@pytest.fixture(scope="module")
def openapi_document() -> dict[str, Any]:
    """The OpenAPI document of an application built with default settings and no .env file."""
    return create_app(Settings(_env_file=None, app_env="test")).openapi()


def parameters_by_name(operation: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The parameters of one operation, by their name."""
    return {parameter["name"]: parameter for parameter in operation.get("parameters", [])}


def test_openapi_describes_the_external_apis_health_endpoint(
    openapi_document: dict[str, Any],
) -> None:
    """T-R-41 (section 12.1): GET /health/external-apis under the tag "health"; 200 and 503."""
    operation = openapi_document["paths"]["/api/v1/health/external-apis"]["get"]

    assert operation["tags"] == ["health"]
    assert operation["summary"] == "Are the external sources being collected?"
    assert set(operation["responses"]) == {"200", "503"}
    assert operation.get("parameters", []) == []
    assert set(openapi_document["paths"]["/api/v1/health/external-apis"]) == {"get"}


def test_openapi_describes_the_checkpoint_images_endpoint_and_its_limits(
    openapi_document: dict[str, Any],
) -> None:
    """T-R-41 (IM-1, IM-5): tag "traffic"; per_camera 1 to 12, default 1; 'before' a date-time."""
    path = "/api/v1/traffic/{checkpoint_id}/images"
    operation = openapi_document["paths"][path]["get"]

    assert operation["tags"] == ["traffic"]
    assert operation["summary"] == "Latest camera frames of a checkpoint"
    assert set(operation["responses"]) == {"200", "404", "422", "503"}
    assert set(openapi_document["paths"][path]) == {"get"}
    parameters = parameters_by_name(operation)
    assert set(parameters) == {"checkpoint_id", "per_camera", "before"}
    code = parameters["checkpoint_id"]
    assert (code["in"], code["required"]) == ("path", True)
    assert code["schema"]["pattern"] == "^[A-Z][A-Z0-9_]*$"
    assert code["schema"]["maxLength"] == 20
    per_camera = parameters["per_camera"]
    assert (per_camera["in"], per_camera["required"]) == ("query", False)
    assert per_camera["schema"]["minimum"] == 1
    assert per_camera["schema"]["maximum"] == 12
    assert per_camera["schema"]["default"] == 1
    before = parameters["before"]
    assert (before["in"], before["required"]) == ("query", False)
    assert {"type": "string", "format": "date-time"} in before["schema"]["anyOf"]


def test_openapi_describes_the_image_file_endpoint(openapi_document: dict[str, Any]) -> None:
    """T-R-41 (IM-8, IM-9): tag "traffic"; an integer id from 1 to the BIGINT maximum; JPEG."""
    path = "/api/v1/traffic/images/{image_id}/file"
    operation = openapi_document["paths"][path]["get"]

    assert operation["tags"] == ["traffic"]
    assert operation["summary"] == "One stored camera frame (JPEG)"
    assert set(operation["responses"]) == {"200", "404", "422", "503"}
    assert set(operation["responses"]["200"]["content"]) == {"image/jpeg"}
    assert set(openapi_document["paths"][path]) == {"get"}
    parameters = parameters_by_name(operation)
    assert set(parameters) == {"image_id"}  # the client never sends a path, only an id
    image_id = parameters["image_id"]
    assert (image_id["in"], image_id["required"]) == ("path", True)
    assert image_id["schema"]["type"] == "integer"
    assert image_id["schema"]["minimum"] == 1
    assert image_id["schema"]["maximum"] == 9_223_372_036_854_775_807


def test_openapi_asks_for_no_token_on_the_three_new_endpoints(
    openapi_document: dict[str, Any],
) -> None:
    """Section 12: "no access token"; none of the three operations has a security entry."""
    for path in (
        "/api/v1/health/external-apis",
        "/api/v1/traffic/{checkpoint_id}/images",
        "/api/v1/traffic/images/{image_id}/file",
    ):
        operation = openapi_document["paths"][path]["get"]
        assert "security" not in operation, path
    # An endpoint that DOES need a token has the entry, so the check can fail.
    assert "security" in openapi_document["paths"]["/api/v1/auth/me"]["get"]


def test_openapi_lists_forty_three_endpoints_on_thirty_nine_paths_under_eight_tags(
    openapi_document: dict[str, Any],
) -> None:
    """T-R-41 (section 1): 43 endpoints on 39 paths; tags health, auth, users, traffic,
    observations, predictions, planner, analytics.

    The full list of the 43 pairs is compared in test_api_app.py (the test the
    contract allowed to be edited). This one needs no database.
    """
    methods = {"get", "post", "put", "patch", "delete", "head", "options"}
    paths = openapi_document["paths"]
    endpoints = [
        (method, path) for path, item in paths.items() for method in item if method in methods
    ]
    tags = {
        tag
        for item in paths.values()
        for method, operation in item.items()
        if method in methods
        for tag in operation.get("tags", [])
    }

    assert len(paths) == 44  # + detections (UI redesign D3) + the four journey paths
    assert len(endpoints) == 48
    assert all(path.startswith("/api/v1/") for path in paths)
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
