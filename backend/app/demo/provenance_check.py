"""The provenance check: does the connected database hold any synthetic row? (contract 11.6)

    python -m app.demo.provenance_check

Run it in a window WITHOUT DEMO_MODE to check the real database
(causeway_traffic): it must print PASS. It counts the rows of the four
synthetic markers (traffic_records.data_source, prediction_results.data_source,
wait_observations.source, model_versions.training_data_source) and fails
(ABORT) when DEMO_MODE is true or any count is above 0. It only reads.

Exit codes: 0 PASS, 2 ABORT or refused at start, 1 error, 3 the database did
not answer. Phase 7's evaluation calls check() before any reported metric.
"""

import argparse
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.repositories import provenance as provenance_repo
from app.workers.ml_startup import prepare_ml_command
from app.workers.startup import EXIT_ERROR, EXIT_OK, EXIT_REFUSED, StartupRefused, report_refusal

# A fixed name, not __name__: run with "python -m" the module is "__main__",
# whose lines would not reach the handler of the logger "app".
logger = get_logger("app.demo.provenance_check")


@dataclass(frozen=True, slots=True)
class ProvenanceResult:
    """The outcome of one provenance check."""

    passed: bool
    demo_mode: bool
    database_name: str
    counts: Mapping[str, int]  # provenance_repo.MARKERS -> number of synthetic rows
    reasons: tuple[str, ...]


def check(session: Session, settings: Settings, *, database_name: str) -> ProvenanceResult:
    """Count the synthetic markers; fail on DEMO_MODE or any synthetic row (PROV-2)."""
    counts = provenance_repo.count_synthetic_markers(session)
    reasons: list[str] = []
    if settings.demo_mode:
        reasons.append("DEMO_MODE is true")
    for marker in provenance_repo.MARKERS:
        count = int(counts.get(marker, 0))
        if count > 0:
            reasons.append(f"{marker}: {count} synthetic row(s)")
    return ProvenanceResult(
        passed=not reasons,
        demo_mode=bool(settings.demo_mode),
        database_name=database_name,
        counts={marker: int(counts.get(marker, 0)) for marker in provenance_repo.MARKERS},
        reasons=tuple(reasons),
    )


def build_parser() -> argparse.ArgumentParser:
    """The command-line options (none besides --help)."""
    return argparse.ArgumentParser(
        prog="python -m app.demo.provenance_check",
        description="Check that the connected database holds no synthetic row (PASS or ABORT).",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the check and print PASS or ABORT; 0 pass, 2 abort or refused, 1 error."""
    build_parser().parse_args(argv)
    try:
        context = prepare_ml_command("provenance_check", needs_database=True)
        if context.session_factory is None or context.database_name is None:
            raise StartupRefused("the provenance check needs the database")
        with context.session_factory() as session:
            result = check(session, context.settings, database_name=context.database_name)
            # Read only: nothing to keep.
            session.rollback()
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        return EXIT_ERROR
    except Exception as exc:
        logger.error("the provenance check failed: %s", describe_exception(exc))
        print(f"the provenance check failed: {describe_exception(exc)}")
        return EXIT_ERROR

    print("PASS" if result.passed else "ABORT")
    print(f"database: {result.database_name}")
    for marker, count in result.counts.items():
        print(f"  {marker}: {count}")
    for reason in result.reasons:
        print(f"  reason: {reason}")
    if result.passed:
        logger.info("provenance check PASS on '%s'", result.database_name)
        return EXIT_OK
    logger.error("provenance check ABORT on '%s'", result.database_name)
    return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
