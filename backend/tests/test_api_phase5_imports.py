"""Tests that keep the detector out of the API process (contract CV-API, T-A-30 to T-A-33).

Rule of the project: only the worker and the offline ML tools load the
detector. The API process answers from stored rows and must never load
PyTorch, Ultralytics, OpenCV or Pillow, and none of the Phase 5 modules that
use them. It may load app.ml.scoring, which needs the standard library only.

What is checked here, all without a database:

- T-A-30: in a fresh Python process, after "import app.main", after every
  module below app.api and app.schemas and the three Phase 5 API modules,
  none of the forbidden modules is loaded. Importing the worker's entry
  module afterwards still loads neither torch nor ultralytics (they are
  imported only when a detector is really loaded), but it does load the
  detection service, which shows that the check can see a loaded module.
- T-A-31: the three new operations in the OpenAPI document.
- T-A-32: the fields and value lists of the response models (typed from
  contract section 13.2).
- T-A-33: the declaration order of the traffic routes (API-2).

The fresh process only imports modules. It starts no server, opens no
database connection and makes no network call. It runs with APP_ENV=test,
YOLO_OFFLINE=1 and YOLO_CONFIG_DIR in a tmp_path folder (the privacy rule for
any process that might import Ultralytics).
"""

import json
import os
import subprocess
import sys
import typing
from pathlib import Path
from typing import Any

import pytest

from app.api.v1 import traffic as traffic_routes
from app.core.config import Settings
from app.main import create_app
from app.ml import scoring
from app.models import vocab
from app.schemas import traffic as traffic_schemas
from tests.collection_fixtures import COLLECTOR_ENV_NAMES
from tests.cv_fixtures import CV_ENV_NAMES

# Other setting variables that change the application itself (made-up values in a
# window would change the document).
APP_ENV_NAMES: tuple[str, ...] = ("DEMO_MODE", "API_PORT", "CORS_ALLOWED_ORIGINS")

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# Contract section 2.6 (CV-API): what the API process never loads.
FORBIDDEN_MODULES: tuple[str, ...] = (
    "torch",
    "torchvision",
    "ultralytics",
    "cv2",
    "PIL",
    "app.ml.features",
    "app.ml.detector",
    "app.ml.yolo_safety",
    "app.ml.label_pool",
    "app.ml.regions",
    "app.ml.detector_config",
    "app.cvtools",
    "app.services.detection_service",
    "app.workers",
)

# The Phase 5 modules the API process DOES load (CV-API).
PHASE5_API_MODULES: tuple[str, ...] = (
    "app.services.traffic",
    "app.repositories.traffic_reads",
    "app.ml.scoring",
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

import app.workers.scheduler  # noqa: E402

result["after_worker"] = loaded(FORBIDDEN)
print(json.dumps(result))
"""


def run_probe(yolo_config_dir: Path) -> dict[str, list[str]]:
    """Run PROBE_SCRIPT in a fresh Python process and return what it printed."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    # The privacy rule: set before any possible import of Ultralytics.
    environment["YOLO_OFFLINE"] = "1"
    environment["YOLO_CONFIG_DIR"] = str(yolo_config_dir)
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            PROBE_SCRIPT,
            json.dumps(FORBIDDEN_MODULES),
            json.dumps(PHASE5_API_MODULES),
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
def probe(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[str]]:
    """The answer of ONE fresh process, shared by the tests of this file."""
    return run_probe(tmp_path_factory.mktemp("yolo_cfg"))


# ---------------------------------------------------------------------
# T-A-30: what the API process loads
# ---------------------------------------------------------------------
def test_importing_app_main_loads_no_detector_library_and_no_phase5_worker_module(
    probe: dict[str, list[str]],
) -> None:
    """T-A-30 (CV-API): after "import app.main" none of the forbidden modules is loaded."""
    # Rule (contract CV-API): the API process never loads torch, ultralytics, cv2, PIL ...
    assert probe["after_app_main"] == []


def test_app_main_already_loads_the_three_phase5_api_modules(
    probe: dict[str, list[str]],
) -> None:
    """T-A-30 (CV-API, API-14): the traffic service, its repository and app.ml.scoring."""
    assert probe["api_modules_after_app_main"] == list(PHASE5_API_MODULES)


def test_no_module_of_the_api_process_loads_a_forbidden_module(
    probe: dict[str, list[str]],
) -> None:
    """T-A-30 (CV-API): also every module below app.api and app.schemas and the Phase 5
    API modules load nothing forbidden."""
    assert probe["after_api_modules"] == []


def test_the_worker_entry_module_loads_neither_torch_nor_ultralytics(
    probe: dict[str, list[str]],
) -> None:
    """T-A-30 (CV-API, YOLO-1): torch and ultralytics come only with a loaded detector.

    The same check DOES find the detection service and the worker package,
    so it is able to see a loaded module.
    """
    loaded = set(probe["after_worker"])

    assert "app.services.detection_service" in loaded
    assert "app.workers.scheduler" in loaded
    for library in ("torch", "torchvision", "ultralytics"):
        assert not any(name == library or name.startswith(library + ".") for name in loaded), (
            library
        )


# ---------------------------------------------------------------------
# T-A-31: the OpenAPI document (built without a database)
# ---------------------------------------------------------------------
NEW_OPERATIONS: dict[str, dict[str, Any]] = {
    "/api/v1/traffic/current": {
        "summary": "Current traffic at every checkpoint",
        "responses": {"200", "503"},
        "parameters": set(),
        "model": "TrafficCurrentResponse",
    },
    "/api/v1/traffic/{checkpoint_id}": {
        "summary": "Current traffic at one checkpoint",
        "responses": {"200", "404", "422", "503"},
        "parameters": {"checkpoint_id"},
        "model": "CheckpointTrafficResponse",
    },
    "/api/v1/traffic/{checkpoint_id}/history": {
        "summary": "Traffic history of a checkpoint",
        "responses": {"200", "404", "422", "503"},
        "parameters": {"checkpoint_id", "direction", "hours", "end"},
        "model": "CheckpointHistoryResponse",
    },
}


@pytest.fixture(scope="module")
def openapi_document() -> dict[str, Any]:
    """The OpenAPI document of an application built with default settings and no .env file.

    The setting variables of the owner's window are removed while the settings are
    built (TST-9, R5-26), so a value set there cannot change this document.
    """
    with pytest.MonkeyPatch.context() as patch:
        for name in (*CV_ENV_NAMES, *COLLECTOR_ENV_NAMES, *APP_ENV_NAMES):
            patch.delenv(name, raising=False)
            patch.delenv(name.lower(), raising=False)
        return create_app(Settings(_env_file=None, app_env="test")).openapi()


def parameters_by_name(operation: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The parameters of one operation, by their name."""
    return {parameter["name"]: parameter for parameter in operation.get("parameters", [])}


@pytest.mark.parametrize("path", sorted(NEW_OPERATIONS))
def test_openapi_describes_the_three_new_operations(
    openapi_document: dict[str, Any], path: str
) -> None:
    """T-A-31 (API-1, API-3): GET only, tag "traffic", no security entry, the answers of API-3."""
    expected = NEW_OPERATIONS[path]
    item = openapi_document["paths"][path]

    assert set(item) == {"get"}
    operation = item["get"]
    assert operation["tags"] == ["traffic"]
    assert "security" not in operation
    assert operation["summary"] == expected["summary"]
    assert set(operation["responses"]) == expected["responses"]
    assert set(parameters_by_name(operation)) == expected["parameters"]
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["$ref"] == f"#/components/schemas/{expected['model']}"


def test_openapi_has_a_security_entry_where_a_token_is_needed(
    openapi_document: dict[str, Any],
) -> None:
    """T-A-31: the check above can fail: an endpoint that needs a token has the entry."""
    assert "security" in openapi_document["paths"]["/api/v1/auth/me"]["get"]


def test_openapi_gives_the_limits_of_the_history_parameters(
    openapi_document: dict[str, Any],
) -> None:
    """T-A-31 (API-3, API-13): hours 1 to 48 (default 6); direction; end a date-time."""
    operation = openapi_document["paths"]["/api/v1/traffic/{checkpoint_id}/history"]["get"]
    parameters = parameters_by_name(operation)

    hours = parameters["hours"]
    assert (hours["in"], hours["required"]) == ("query", False)
    assert hours["schema"]["type"] == "integer"
    assert hours["schema"]["minimum"] == 1
    assert hours["schema"]["maximum"] == 48
    assert hours["schema"]["default"] == 6

    direction = parameters["direction"]
    assert (direction["in"], direction["required"]) == ("query", False)
    enums = [option.get("enum") for option in direction["schema"]["anyOf"]]
    assert ["SG_TO_MY", "MY_TO_SG"] in enums

    end = parameters["end"]
    assert (end["in"], end["required"]) == ("query", False)
    assert {"type": "string", "format": "date-time"} in end["schema"]["anyOf"]

    for path in ("/api/v1/traffic/{checkpoint_id}", "/api/v1/traffic/{checkpoint_id}/history"):
        code = parameters_by_name(openapi_document["paths"][path]["get"])["checkpoint_id"]
        assert (code["in"], code["required"]) == ("path", True)
        assert code["schema"]["pattern"] == "^[A-Z][A-Z0-9_]*$"
        assert code["schema"]["maxLength"] == 20


# ---------------------------------------------------------------------
# T-A-32: the response models and their value lists
# ---------------------------------------------------------------------
# Field names and order typed from contract section 13.2 (I-4 changed two
# types, not the names or the order).
EXPECTED_FIELDS: dict[str, list[str]] = {
    "VehicleCounts": ["car", "motorcycle", "bus", "heavy_vehicle", "total"],
    "TypeShares": ["car", "motorcycle", "bus", "heavy_vehicle"],
    "RegionReading": [
        "region_name",
        "camera_id",
        "observed_at",
        "image_id",
        "counts",
        "vehicle_density",
        "median_spacing",
        "is_saturated",
        "congestion_score",
        "mean_detection_confidence",
        "detector_version",
        "detector_status",
        "detector_accuracy",
    ],
    "PairedEstimate": [
        "basis",
        "source_checkpoint",
        "congestion_level",
        "level_is_provisional",
        "level_unavailable_reason",
        "thresholds_version",
        "observed_to",
        "confidence",
    ],
    "DirectionTraffic": [
        "direction",
        "status",
        "regions_confirmed",
        "regions_unconfirmed",
        "regions_reporting",
        "observed_from",
        "observed_to",
        "counts",
        "type_shares",
        "counts_are_lower_bound",
        "vehicle_density",
        "median_spacing",
        "saturated_fraction",
        "mean_detection_confidence",
        "congestion_score",
        "congestion_level",
        "level_is_provisional",
        "level_unavailable_reason",
        "detector_version",
        "detector_status",
        "detector_accuracy",
        "thresholds_version",
        "paired_estimate",
        "regions",
    ],
    "CheckpointTraffic": [
        "checkpoint_code",
        "checkpoint_name",
        "has_camera_coverage",
        "paired_checkpoint",
        "directions",
    ],
    "TrafficCurrentResponse": [
        "retrieved_at",
        "max_age_seconds",
        "data_source",
        "checkpoints",
        "level_rule",
    ],
    "CheckpointTrafficResponse": [
        "retrieved_at",
        "max_age_seconds",
        "data_source",
        "checkpoint",
        "level_rule",
    ],
    "HistoryBucket": [
        "bucket_start",
        "bucket_end",
        "is_complete",
        "regions_reporting",
        "counts",
        "vehicle_density",
        "median_spacing",
        "saturated_fraction",
        "mean_detection_confidence",
        "congestion_score",
        "congestion_level",
        "level_is_provisional",
        "level_unavailable_reason",
        "detector_version",
        "detector_status",
        "detector_accuracy",
        "thresholds_version",
    ],
    "DirectionHistory": [
        "direction",
        "status",
        "regions_confirmed",
        "regions_unconfirmed",
        "buckets",
    ],
    "CheckpointHistoryResponse": [
        "checkpoint_code",
        "checkpoint_name",
        "has_camera_coverage",
        "paired_checkpoint",
        "retrieved_at",
        "window_start",
        "window_end",
        "bucket_seconds",
        "data_source",
        "directions",
        "level_rule",
    ],
}


@pytest.mark.parametrize("model_name", sorted(EXPECTED_FIELDS))
def test_the_response_models_have_exactly_the_fields_of_the_contract(model_name: str) -> None:
    """T-A-32 (13.2): the field names and their order, typed from the contract."""
    model = getattr(traffic_schemas, model_name)

    assert list(model.model_fields) == EXPECTED_FIELDS[model_name]


def test_the_value_lists_equal_the_vocabularies() -> None:
    """T-A-32: CongestionLevel is vocab.CONGESTION_LEVELS, DataSourceName vocab.DATA_SOURCES."""
    assert typing.get_args(traffic_schemas.CongestionLevel) == tuple(vocab.CONGESTION_LEVELS)
    assert typing.get_args(traffic_schemas.DataSourceName) == tuple(vocab.DATA_SOURCES)
    # The scoring module keeps its own copy (it imports no SQLAlchemy): the same values.
    assert tuple(scoring.CONGESTION_LEVELS) == tuple(vocab.CONGESTION_LEVELS)


def test_the_status_and_reason_lists_are_the_words_of_the_contract() -> None:
    """T-A-32 (13.2, API-7, API-10, API-13, API-15): the closed lists, typed from the contract
    (Phase 8 adds two reasons of the serving-forecaster level, contract TR8-9)."""
    assert typing.get_args(traffic_schemas.DirectionStatus) == (
        "ok",
        "incomplete",
        "no_recent_data",
        "no_confirmed_region",
        "no_camera",
    )
    assert typing.get_args(traffic_schemas.DetectorStatus) == ("provisional", "final")
    assert typing.get_args(traffic_schemas.LevelUnavailableReason) == (
        "no_camera",
        "no_confirmed_region",
        "no_recent_data",
        "incomplete",
        "mixed_detector_versions",
        "score_not_available",
        "no_thresholds",
        "thresholds_invalid",
        "regions_changed",
        "rows_not_like_training",
    )
    history_status = traffic_schemas.DirectionHistory.model_fields["status"].annotation
    assert typing.get_args(history_status) == ("ok", "no_data", "no_confirmed_region", "no_camera")
    estimate_fields = traffic_schemas.PairedEstimate.model_fields
    assert typing.get_args(estimate_fields["basis"].annotation) == ("paired_estimate",)
    assert typing.get_args(estimate_fields["confidence"].annotation) == ("LOW",)


def test_the_history_constants_are_the_values_of_the_contract() -> None:
    """T-A-32 (13.2, API-13): 300-second buckets, 6 hours by default, 48 hours at most."""
    assert traffic_schemas.HISTORY_BUCKET_SECONDS == 300
    assert traffic_schemas.HISTORY_DEFAULT_HOURS == 6
    assert traffic_schemas.HISTORY_MAX_HOURS == 48


# ---------------------------------------------------------------------
# T-A-33: the declaration order of the traffic routes
# ---------------------------------------------------------------------
def test_the_traffic_routes_are_declared_in_the_order_of_api_2() -> None:
    """T-A-33 (API-2): /current before /{checkpoint_id}; the fixed paths first."""
    paths = [route.path for route in traffic_routes.router.routes]

    assert paths == [
        "/traffic/checkpoints",
        "/traffic/current",
        "/traffic/images/{image_id}/file",
        # UI redesign (4 December 2026), also before the checkpoint routes.
        "/traffic/images/{image_id}/detections",
        "/traffic/{checkpoint_id}/images",
        "/traffic/{checkpoint_id}/history",
        "/traffic/{checkpoint_id}",
    ]


def test_current_comes_before_the_checkpoint_route_in_the_whole_application(
    openapi_document: dict[str, Any],
) -> None:
    """T-A-33 (API-2): the order also holds after the router is included in the app.

    The paths of the OpenAPI document are listed in the order the
    application tries its routes.
    """
    paths = list(openapi_document["paths"])

    assert paths.index("/api/v1/traffic/current") < paths.index("/api/v1/traffic/{checkpoint_id}")
    assert paths.index("/api/v1/traffic/{checkpoint_id}/history") < paths.index(
        "/api/v1/traffic/{checkpoint_id}"
    )


def test_the_direction_median_spacing_says_what_it_is(openapi_document: dict[str, Any]) -> None:
    """COMB-2, ml_plan 3 (R5-6): the direction and bucket median_spacing carry a description
    that says it is a mean of per-region fractions, not a distance and not comparable."""
    schemas = openapi_document["components"]["schemas"]
    for model in ("DirectionTraffic", "HistoryBucket"):
        description = schemas[model]["properties"]["median_spacing"]["description"]
        assert "Unweighted mean of the per-region median spacings" in description
        assert "Not a distance" in description
        assert "not comparable" in description
