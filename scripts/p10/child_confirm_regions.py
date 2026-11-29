"""TEST DATABASE ONLY: mark every active region of the test database confirmed (PR10-4).

Run BY PATH as a child process of the helper, in the test environment:

    python scripts/p10/child_confirm_regions.py

Why. The project's own command "python -m app.cvtools.regions confirm" needs
an interactive console and the owner, by design (a real region is confirmed
only by the owner, after looking at frames). In a test-mode pipeline run nobody
inspects frames, and without a confirmed region the API shows no count. So this
program sets is_confirmed through the project's own repository function, in
the TEST database only.

This is a TEST-ONLY switch. It is NOT an owner confirmation and it writes no
line into the project's region log.

It refuses (exit code 2) unless the settings say database_mode "test" AND the
project's own start-up guard accepts the connection AND PostgreSQL itself
answers that the database reached is causeway_traffic_test. The settings are
checked before a connection is opened; nothing is read or written before all
three hold.
"""

import sys
from pathlib import Path

# Run by path: replace this file's folder on the import path by "scripts".
sys.path[0] = str(Path(__file__).resolve().parents[1])

from sqlalchemy import select, text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.models import CameraRegion  # noqa: E402
from app.repositories import camera_regions as regions_repo  # noqa: E402
from app.workers.startup import (  # noqa: E402
    StartupRefused,
    build_session_factory,
    get_engine,
    run_database_guard,
)
from p10 import guard  # noqa: E402


def main() -> int:
    """0 done, 2 refused."""
    settings = get_settings()
    # Part 1, by settings, BEFORE any connection is opened.
    reason = guard.require_test_database(settings)
    if reason is not None:
        print(f"refused: {reason}")
        return 2
    engine = get_engine()
    try:
        # The project's own guard: it stops unless the connection is the test database.
        run_database_guard(engine, settings, wait_seconds=20.0)
    except StartupRefused as refusal:
        print(f"refused: {refusal.message}")
        return 2
    factory = build_session_factory(engine)
    with factory() as session:
        name = session.execute(text("SELECT current_database()")).scalar_one()
        # Part 2, by asking: the name PostgreSQL gave for THIS session.
        reason = guard.require_test_database(settings, lambda: name)
        if reason is not None:
            print(f"refused: {reason}")
            return 2
        ids = (
            session.execute(
                select(CameraRegion.id)
                .where(CameraRegion.is_active.is_(True))
                .order_by(CameraRegion.id)
            )
            .scalars()
            .all()
        )
        changed = [
            region_id
            for region_id in ids
            if regions_repo.set_confirmed(session, region_id=region_id)
        ]
        session.commit()
    engine.dispose()
    print(
        f"P10-CONFIRM TEST-ONLY switch, not an owner confirmation: database={name} "
        f"active_regions={len(ids)} confirmed_now={len(changed)} ids={changed}"
    )
    return 0 if ids else 1


if __name__ == "__main__":
    sys.exit(main())
