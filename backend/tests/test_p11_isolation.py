"""Phase 11: the API and the collector never load the new evaluation code (check S-20).

Contract: SCRATCH\\phase11\\contract.md, section 2.1. app.evaluation holds
the Phase 11 tools (the stored-forecast scorer, the detector-in-service
query, the API timing and the timing summary). Nothing in the API
(app.main, app.api, app.services) or the collector (app.workers,
app.serving) may import it.

What is checked, without a database:
- in ONE fresh Python process, importing app.main, app.workers.scheduler and
  every module of app.api, app.services, app.serving and app.workers loads no
  module of app.evaluation; as the last stage the same process imports
  app.evaluation.stored_scoring, and the check then finds it (so the check
  can see a loaded module);
- no source file of backend/app outside backend/app/evaluation names
  app.evaluation (a text scan).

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

from app.core.config import PROJECT_ROOT

BACKEND_DIR: Final[Path] = Path(__file__).resolve().parents[1]
APP_DIR: Final[Path] = PROJECT_ROOT / "backend" / "app"
EVALUATION_DIR: Final[Path] = APP_DIR / "evaluation"
WATCHED: Final[str] = "app.evaluation"

PROBE_SCRIPT: Final[str] = """
import importlib
import json
import pkgutil
import sys

WATCHED = sys.argv[1]


def loaded():
    return sorted(name for name in sys.modules if name == WATCHED or name.startswith(WATCHED + "."))


result = {}
import app.main  # noqa: E402

result["after_app_main"] = loaded()
import app.workers.scheduler  # noqa: E402

result["after_scheduler"] = loaded()
import app.api  # noqa: E402
import app.serving  # noqa: E402
import app.services  # noqa: E402
import app.workers  # noqa: E402

walked = []
for package in (app.api, app.services, app.serving, app.workers):
    for module in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
        importlib.import_module(module.name)
        walked.append(module.name)
result["walked"] = len(walked)
result["after_walk"] = loaded()
importlib.import_module(WATCHED + ".stored_scoring")
result["after_last_stage"] = loaded()
print(json.dumps(result))
"""


@pytest.fixture(scope="module")
def probe() -> dict[str, Any]:
    """The answer of ONE fresh process."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    completed = subprocess.run(
        [sys.executable, "-c", PROBE_SCRIPT, WATCHED],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    # stderr is not shown: only the exit code and the one JSON line are used.
    assert completed.returncode == 0, "the fresh Python process could not import the modules"
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_s20_importing_the_api_loads_no_evaluation_module(probe: dict[str, Any]) -> None:
    """S-20: after "import app.main" no app.evaluation module is loaded."""
    assert probe["after_app_main"] == []


def test_s20_importing_the_collector_loads_no_evaluation_module(probe: dict[str, Any]) -> None:
    """S-20: after "import app.workers.scheduler" no app.evaluation module is loaded."""
    assert probe["after_scheduler"] == []


def test_s20_no_module_of_the_api_or_the_collector_loads_it(probe: dict[str, Any]) -> None:
    """S-20: every module of app.api, app.services, app.serving and app.workers, one by one."""
    assert probe["walked"] > 20
    assert probe["after_walk"] == []


def test_s20_the_check_can_see_a_loaded_evaluation_module(probe: dict[str, Any]) -> None:
    """S-20: the last stage imports the scorer, and the same check then finds it."""
    assert "app.evaluation.stored_scoring" in probe["after_last_stage"]


def test_s20_no_source_file_outside_evaluation_names_it() -> None:
    """S-20 (text scan): only backend/app/evaluation names app.evaluation."""
    offenders = []
    scanned = 0
    for path in sorted(APP_DIR.rglob("*.py")):
        if EVALUATION_DIR in path.parents:
            continue
        scanned += 1
        source = path.read_text(encoding="utf-8")
        if WATCHED in source or "from app import evaluation" in source:
            offenders.append(path.relative_to(PROJECT_ROOT).as_posix())
    assert scanned > 50
    assert offenders == []
