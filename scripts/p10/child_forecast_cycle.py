"""TEST MODE ONLY: run ONE forecast cycle with the worker's own functions (D10-7).

Run BY PATH as a child process of the helper, in the test environment:

    python scripts/p10/child_forecast_cycle.py <model root> <max wait seconds> <poll seconds>

Why this program exists. In test mode the collector worker has no model folder
("forecast job off: no model folder in this database mode"), so its scheduled
forecast job cannot run there. This program calls the SAME two functions the
worker calls, prepare_forecast() and forecast_job(), and only adds the model
folder of the test run (a folder outside the project). It tries every
<poll seconds> until a cycle is written, or until <max wait seconds> have
passed: a cycle can only be written once the 5-minute bucket of the newest
frames has settled.

For every try it prints one line that begins with "P10-CYCLE", for example:

    P10-CYCLE outcome=written anchor=... generated_at=... rows_written=32 serving=...

Exit code 0 when a cycle was written (or had been written already), 4 when
none was written in time, 2 when refused. It refuses unless the settings say
database_mode "test" AND the project's own guard and PostgreSQL itself say the
database reached is causeway_traffic_test.

The forecaster of a test run is trained on a MADE-UP dataset: the rows this
program writes say nothing about forecast quality.
"""

import sys
import time
from datetime import UTC
from pathlib import Path

# Run by path: replace this file's folder on the import path by "scripts".
sys.path[0] = str(Path(__file__).resolve().parents[1])

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.workers.forecast_job import forecast_job, prepare_forecast  # noqa: E402
from app.workers.startup import (  # noqa: E402
    StartupRefused,
    build_session_factory,
    get_engine,
    run_database_guard,
)
from p10 import guard  # noqa: E402


def _stamp(moment) -> str:
    """A time as 2026-11-24T16:22:04.493513Z (the form p10.sql accepts)."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def main(argv: list[str]) -> int:
    """See the module text."""
    if len(argv) != 3:
        print("usage: child_forecast_cycle.py <model root> <max wait seconds> <poll seconds>")
        return 2
    model_root = Path(argv[0]).resolve()
    max_wait, poll = float(argv[1]), float(argv[2])
    if guard.is_inside(model_root, guard.ROOT):
        print("refused: the model folder of a test run lies outside the project")
        return 2
    settings = get_settings()
    configure_logging(settings)
    # Part 1, by settings, BEFORE any connection is opened.
    reason = guard.require_test_database(settings)
    if reason is not None:
        print(f"refused: {reason}")
        return 2
    engine = get_engine()
    try:
        database_name = run_database_guard(engine, settings, wait_seconds=20.0)
    except StartupRefused as refusal:
        print(f"refused: {refusal.message}")
        return 2
    # Part 2, by asking: the name the project's guard read from PostgreSQL.
    reason = guard.require_test_database(settings, lambda: database_name)
    if reason is not None:
        print(f"refused: {reason}")
        return 2
    print(
        f"P10-CYCLE-START app_env={settings.app_env} database_mode={settings.database_mode} "
        f"database={database_name}",
        flush=True,
    )
    runtime = prepare_forecast(
        settings,
        build_session_factory(engine),
        database_name=database_name,
        model_root=model_root,
        force=True,
        torch_threads=settings.forecast_threads,
    )
    if runtime is None:
        print("P10-CYCLE outcome=no_runtime rows_written=0", flush=True)
        return 4
    started = time.monotonic()
    while True:
        result = forecast_job(runtime)
        if result is None:
            # forecast_job never raises: None means the cycle failed (see the log).
            print("P10-CYCLE outcome=none rows_written=0", flush=True)
        else:
            print(
                f"P10-CYCLE outcome={result.outcome} anchor={_stamp(result.anchor)} "
                f"generated_at={_stamp(result.generated_at)} rows_written={result.rows_written} "
                f"serving={result.serving or 'none'} "
                f"fallback_pairs={','.join(result.fallback_pairs) or 'none'} "
                f"unavailable_pairs={','.join(result.unavailable_pairs) or 'none'}",
                flush=True,
            )
            if result.outcome in ("written", "already_done"):
                return 0
        if time.monotonic() - started >= max_wait:
            return 4
        time.sleep(poll)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
