"""TEST MODE ONLY: the two-part guard of the Phase 10 helper (rules G10-2, G10-3).

Run BY PATH as a child process of the helper, in the test environment:

    python scripts/p10/child_guard.py

Part 1 (by settings): the project's own settings must say app_env "test",
database_mode "test" and demonstration mode off.
Part 2 (by asking the database): the project's own start-up guard
(app.workers.startup.run_database_guard) is run on a live connection, and then
PostgreSQL itself is asked which database was reached and when the server was
started. The name must be exactly causeway_traffic_test.

When both parts hold it prints ONE line and exits 0:

    P10-GUARD ok app_env=test database_mode=test database=causeway_traffic_test server_started=...

Anything else: a line "P10-GUARD refused: <reason>" and exit code 2. The
helper compares server_started with what its read-only SELECT through
"docker exec" saw: different values mean the settings point at another server.

It writes nothing and never prints a URL: the connection is made by the
project's own engine factory, and only names are printed.
"""

import sys
from pathlib import Path

# This file is run by path, so Python put its own folder first on the import
# path. Replace that entry by the folder above ("scripts"): the package "p10"
# becomes importable and the plain file names of this folder shadow nothing.
sys.path[0] = str(Path(__file__).resolve().parents[1])

from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.workers.startup import StartupRefused, get_engine, run_database_guard  # noqa: E402
from p10 import guard  # noqa: E402

SERVER_QUERY = (
    "SELECT current_database(), "
    "to_char(pg_postmaster_start_time() AT TIME ZONE 'UTC', "
    '\'YYYY-MM-DD"T"HH24:MI:SS.US"Z"\')'
)


def main() -> int:
    """See the module text. 0 accepted, 2 refused."""
    settings = get_settings()
    # Part 1, by settings, BEFORE any connection is opened.
    reason = guard.require_test_database(settings)
    if reason is not None:
        print(f"P10-GUARD refused: {reason}")
        return 2
    engine = get_engine()
    try:
        # The project's own guard: it stops unless the connection is the test database.
        run_database_guard(engine, settings, wait_seconds=20.0)
        with engine.connect() as connection:
            name, server_started = connection.execute(text(SERVER_QUERY)).one()
    except StartupRefused as refusal:
        print(f"P10-GUARD refused: {refusal.message}")
        return 2
    finally:
        engine.dispose()
    # Part 2, by asking: the name PostgreSQL itself gave for the connection.
    reason = guard.require_test_database(settings, lambda: name)
    if reason is not None:
        print(f"P10-GUARD refused: {reason}")
        return 2
    print(
        f"{guard.GUARD_OK_PREFIX}app_env={settings.app_env} "
        f"database_mode={settings.database_mode} database={name} "
        f"server_started={server_started}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
