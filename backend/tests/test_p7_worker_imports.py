"""What the worker processes import at start (Phase 7 contract CV7-6; test case P7S-60).

In ONE fresh Python process (no database, no server, no network):

1. "import app.workers.scheduler" must not load torch, sklearn or joblib: the
   Random Forest and the LSTM code is imported only inside functions, when an
   artifact of that type is really loaded. The forecast path IS imported
   (app.workers.forecast_job and app.serving.registry), so the check would see
   a module-level import of a heavy library there.
2. The worker path loads none of the back-fill and audit commands either
   (CV7-6, existing test T-R-24 of test_worker_scheduler.py).
3. "import app.workers.demo_worker" must not load torch, sklearn or joblib.

The probe prints one line of JSON and nothing else.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# Typed from the contract (CV7-6, P7S-60), not imported.
HEAVY_MODULES: tuple[str, ...] = ("torch", "sklearn", "joblib")
OTHER_COMMANDS: tuple[str, ...] = (
    "app.workers.backfill_images",
    "app.workers.backfill_weather",
    "app.workers.audit_image_archive",
)
FORECAST_PATH: tuple[str, ...] = ("app.workers.forecast_job", "app.serving.registry")

PROBE_SCRIPT: str = """
import json
import sys

WATCHED = json.loads(sys.argv[1])


def loaded(names):
    found = []
    for name in sorted(sys.modules):
        for wanted in names:
            if name == wanted or name.startswith(wanted + "."):
                found.append(name)
    return found


result = {}
import app.workers.scheduler  # noqa: E402

result["after_scheduler"] = loaded(WATCHED)
import app.workers.demo_worker  # noqa: E402

result["after_demo_worker"] = loaded(WATCHED)
print(json.dumps(result))
"""


@pytest.fixture(scope="module")
def probe(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[str]]:
    """The answer of ONE fresh process, shared by the tests of this file."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    environment["YOLO_OFFLINE"] = "1"
    environment["YOLO_CONFIG_DIR"] = str(tmp_path_factory.mktemp("yolo_cfg"))
    watched = [*HEAVY_MODULES, *OTHER_COMMANDS, *FORECAST_PATH]
    completed = subprocess.run(
        [sys.executable, "-c", PROBE_SCRIPT, json.dumps(watched)],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    # stderr is not shown: only the exit code and the one JSON line are used.
    assert completed.returncode == 0, "the fresh Python process could not import the modules"
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _matching(found: list[str], names: tuple[str, ...]) -> list[str]:
    """The loaded module names that are one of names or inside one of them."""
    return [
        name
        for name in found
        if any(name == wanted or name.startswith(wanted + ".") for wanted in names)
    ]


def test_importing_the_scheduler_loads_no_heavy_model_library(
    probe: dict[str, list[str]],
) -> None:
    """P7S-60 (CV7-6): after "import app.workers.scheduler" none of torch, sklearn, joblib."""
    # Rule (contract CV7-6): torch, sklearn and joblib only inside functions.
    assert _matching(probe["after_scheduler"], HEAVY_MODULES) == []


def test_the_check_does_see_the_forecast_path_loaded(probe: dict[str, list[str]]) -> None:
    """P7S-60: the scheduler DID import the forecast job and the registry, so the check above
    really looked at the module-level imports of the forecast path."""
    assert set(FORECAST_PATH) <= set(probe["after_scheduler"])


def test_the_worker_path_loads_no_back_fill_or_audit_command(
    probe: dict[str, list[str]],
) -> None:
    """CV7-6 (T-R-24 stays true): the forecast path pulls in none of the three commands."""
    assert _matching(probe["after_scheduler"], OTHER_COMMANDS) == []


def test_importing_the_demo_worker_loads_no_heavy_model_library(
    probe: dict[str, list[str]],
) -> None:
    """P7S-60 (CV7-6): after "import app.workers.demo_worker" none of torch, sklearn, joblib."""
    assert _matching(probe["after_demo_worker"], HEAVY_MODULES) == []
    assert set(FORECAST_PATH) <= set(probe["after_demo_worker"])
