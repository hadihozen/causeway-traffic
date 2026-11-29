"""Put the final-run winner into service, with the historical average of the same run (11.2).

    python scripts\\activate_forecaster.py --serving TYPE/VERSION --historical-average VERSION
           [--model-root DIR] [--dry-run]

TYPE is historical_average, random_forest or lstm (the winner printed by the
final run). --model-root is for test mode only.

Checks before anything changes (ACT-1 to ACT-3): both versions are registered
in this database; their training data source is the one of the database mode;
the serving version is the WINNER of its final run (the deciding metric, not
the operator, picks the serving model, ml_plan 10); both artifacts load with
the sha256 of the evaluated metadata.json and reproduce their stored sample
(a model that cannot be loaded is never put into service); and the historical
average comes from the same training run (same training window).

The change is ONE transaction of the five statements of database_design 4.3
(app.repositories.forecasters.activate_forecaster). If it does not end with
exactly one serving row, everything is rolled back and the previous model
stays in service. The detector rows are never touched. The worker picks up
the change at its next cycle; neither the API nor the app is rebuilt.

Rollback = the same command with the previous versions; the command prints
it before it commits. Old historical_patterns rows stay.

Exit codes: 0 activated or already serving (also --dry-run, which runs every
check and changes nothing), 1 error or a failed activation (rolled back),
2 refused, 3 the database did not answer at start. Rules: ACT-1 to ACT-8.
"""

import argparse
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from sqlalchemy.orm import Session

from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.forecasting import artifacts
from app.forecasting.artifacts import LoadedArtifact
from app.ml import forecast_artifacts, forecast_rules
from app.ml.forecast_artifacts import ArtifactFormatError
from app.ml.forecast_rules import (
    FORECASTER_TYPES,
    REQUIRED_TRAINING_DATA_SOURCE,
    VERSION_PATTERN,
)
from app.models import ModelVersion
from app.repositories import forecasters as forecasters_repo
from app.repositories import model_versions as model_versions_repo
from app.services.http_client import SessionFactory
from app.workers.forecast_startup import (
    check_folder_options,
    default_roots,
    prepare_forecast_command,
)
from app.workers.startup import EXIT_ERROR, EXIT_OK, StartupRefused, report_refusal

# The name is written out (CV7-5): under "python -m" __name__ is "__main__".
LOGGER_NAME: Final[str] = "app.serving.activate"
logger = get_logger(LOGGER_NAME)

COMMAND_NAME: Final[str] = "activate_forecaster"
HISTORICAL_AVERAGE_TYPE: Final[str] = "historical_average"
COMMAND_TEXT: Final[str] = ".\\.venv\\Scripts\\python.exe scripts\\activate_forecaster.py"
NO_ROLLBACK: Final[str] = "none: no model was serving before"
PERSISTENCE_REFUSED: Final[str] = (
    "persistence is a reported baseline and cannot be activated (ml_plan 10)"
)
DETECTOR_REFUSED: Final[str] = (
    "a detector is activated with python -m app.workers.register_detector activate"
)
NOT_WINNER: Final[str] = (
    "only the final-run winner of a training run can be put into service (ml_plan 10)"
)
NO_SHA256: Final[str] = "no artifact_metadata_sha256 in the row"
OTHER_RUN: Final[str] = (
    "the historical average must come from the same training run as the serving model"
)
FAILED_MESSAGE: Final[str] = (
    "activation failed; nothing was changed and the previous model stays in service"
)
_SHA256_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class ActivationResult:
    """What the activation did. message is safe ASCII text (several lines)."""

    outcome: Literal["activated", "already_serving", "refused", "failed"]
    serving: str | None  # "type/version" serving after the command
    historical_average: str | None  # active historical_average version after the command
    rollback_command: str | None  # the command that restores the state before (ACT-7)
    message: str


class ActivationRefused(Exception):
    """The activation must not change anything; .message is safe ASCII text."""

    def __init__(self, message: str) -> None:
        safe_message = message.encode("ascii", "replace").decode("ascii")
        super().__init__(safe_message)
        self.message: str = safe_message


def _active_lines(session: Session) -> list[str]:
    """One line per active row: "<type>: <version>" and " [serving]" for the serving row (ACT-6)."""
    lines = []
    for row in forecasters_repo.list_active_versions(session):
        mark = " [serving]" if row.is_serving else ""
        lines.append(f"  {row.model_type}: {row.version}{mark}")
    return lines or ["  (no active model version)"]


def _metadata_sha256(row: ModelVersion) -> str:
    """The row's hyperparameters.artifact_metadata_sha256, or a refusal (ACT-3)."""
    hyperparameters = row.hyperparameters if isinstance(row.hyperparameters, dict) else {}
    value = hyperparameters.get("artifact_metadata_sha256")
    if not isinstance(value, str) or _SHA256_PATTERN.fullmatch(value) is None:
        raise ActivationRefused(f"{row.model_type}/{row.version}: {NO_SHA256}")
    return value


def _check_artifact(
    row: ModelVersion,
    *,
    model_root: Path,
    database_mode: str,
    database_name: str,
    loader: Callable[..., LoadedArtifact],
    sample_check: Callable[[LoadedArtifact], bool],
) -> None:
    """The artifact of a row loads with its sha256 and reproduces its sample (ACT-3)."""
    name = f"{row.model_type}/{row.version}"
    sha = _metadata_sha256(row)
    try:
        folder = forecast_artifacts.resolve_artifact_folder(model_root, str(row.artifact_path))
    except ArtifactFormatError:
        raise ActivationRefused(
            f"{name}: the artifact folder is not inside the model folder"
        ) from None
    try:
        artifact = loader(folder, expected_metadata_sha256=sha)
    except Exception as exc:
        raise ActivationRefused(
            f"{name}: the artifact cannot be loaded ({describe_exception(exc)}); "
            "it is not put into service"
        ) from None
    try:
        passed = bool(sample_check(artifact))
    except Exception:
        passed = False
    if not passed:
        raise ActivationRefused(
            f"{name}: the stored sample input does not reproduce its output; "
            "it is not put into service"
        )
    meta = artifact.metadata
    if meta.model_type != row.model_type or meta.version != row.version:
        raise ActivationRefused(f"{name}: the artifact names another type or version")
    if meta.database_name != database_name or meta.database_mode != database_mode:
        raise ActivationRefused(f"{name}: the artifact was trained from another database or mode")


def _rollback_command(previous: ModelVersion | None, previous_ha: ModelVersion | None) -> str:
    """The command that restores the serving and historical-average versions found before."""
    if previous is None:
        return NO_ROLLBACK
    ha_version = previous.version if previous.model_type == HISTORICAL_AVERAGE_TYPE else None
    if previous_ha is not None:
        ha_version = previous_ha.version
    if ha_version is None:
        return NO_ROLLBACK
    return (
        f"{COMMAND_TEXT} --serving {previous.model_type}/{previous.version} "
        f"--historical-average {ha_version}"
    )


def activate(
    session_factory: SessionFactory,
    *,
    serving: str,
    historical_average: str,
    model_root: Path,
    database_mode: str,
    database_name: str,
    loader: Callable[..., LoadedArtifact] = artifacts.load_artifact,
    sample_check: Callable[[LoadedArtifact], bool] = artifacts.run_sample_check,
    dry_run: bool = False,
) -> ActivationResult:
    """Check and activate in ONE transaction; ActivationRefused when a check fails (ACT-1 to ACT-8).

    A failed activation (the repository did not end with one serving row) is
    rolled back and returns the outcome "failed".
    """
    # ACT-1: the arguments.
    try:
        model_type, version = forecast_rules.type_and_version(serving)
    except ValueError:
        raise ActivationRefused("--serving must be <model_type>/<version>") from None
    if model_type == forecast_rules.BASELINE_NAME:
        raise ActivationRefused(PERSISTENCE_REFUSED)
    if model_type == "detector":
        raise ActivationRefused(DETECTOR_REFUSED)
    if model_type not in FORECASTER_TYPES:
        raise ActivationRefused(
            "the serving model must be historical_average, random_forest or lstm"
        )
    for value in (version, historical_average):
        if not isinstance(value, str) or VERSION_PATTERN.fullmatch(value) is None:
            raise ActivationRefused(
                "a version must be 3 to 64 characters: lower-case letters, digits, '.' and '-'"
            )
    if database_mode not in REQUIRED_TRAINING_DATA_SOURCE:
        raise ActivationRefused("database_mode must be real, test or demo")
    required_source = REQUIRED_TRAINING_DATA_SOURCE[database_mode]

    with session_factory() as session:
        try:
            # ACT-2: both rows are registered.
            serving_row = model_versions_repo.get_version(
                session, model_type=model_type, version=version
            )
            ha_row = model_versions_repo.get_version(
                session, model_type=HISTORICAL_AVERAGE_TYPE, version=historical_average
            )
            if serving_row is None or ha_row is None:
                raise ActivationRefused(
                    "a version is not registered in this database; register the training run first"
                )
            # ACT-3: the checks before the transaction.
            for row in (serving_row, ha_row):
                if row.training_data_source != required_source:
                    raise ActivationRefused(
                        f"{row.model_type}/{row.version}: training_data_source must be "
                        f"{required_source} in database mode {database_mode}"
                    )
            metrics = serving_row.metrics if isinstance(serving_row.metrics, dict) else {}
            if metrics.get("is_winner") is not True:
                raise ActivationRefused(NOT_WINNER)
            _metadata_sha256(serving_row)
            _metadata_sha256(ha_row)
            # The same training run: the same window, version and training time (C7-3).
            if (
                ha_row.training_data_start != serving_row.training_data_start
                or ha_row.training_data_end != serving_row.training_data_end
                or ha_row.version != serving_row.version
                or ha_row.trained_at != serving_row.trained_at
            ):
                raise ActivationRefused(OTHER_RUN)
            for row in (serving_row, ha_row) if serving_row.id != ha_row.id else (serving_row,):
                _check_artifact(
                    row,
                    model_root=Path(model_root),
                    database_mode=database_mode,
                    database_name=database_name,
                    loader=loader,
                    sample_check=sample_check,
                )

            previous = forecasters_repo.get_serving_version(session)
            previous_ha = model_versions_repo.get_active_version(
                session, model_type=HISTORICAL_AVERAGE_TYPE
            )
            rollback = _rollback_command(previous, previous_ha)
            before = ["before:", *_active_lines(session)]
            serving_name = f"{model_type}/{version}"

            # ACT-4: nothing to do.
            if serving_row.is_serving and ha_row.is_active:
                session.rollback()
                return ActivationResult(
                    outcome="already_serving",
                    serving=serving_name,
                    historical_average=historical_average,
                    rollback_command=None,
                    message="\n".join(
                        [*before, f"already serving, nothing changed: {serving_name}"]
                    ),
                )
            # ACT-8: every check passed; no transaction.
            if dry_run:
                session.rollback()
                return ActivationResult(
                    outcome="activated",
                    serving=None
                    if previous is None
                    else f"{previous.model_type}/{previous.version}",
                    historical_average=None if previous_ha is None else previous_ha.version,
                    rollback_command=rollback,
                    message="\n".join(
                        [
                            *before,
                            f"dry run: every check passed; {serving_name} with the historical "
                            f"average {historical_average} would be activated; nothing was changed",
                        ]
                    ),
                )

            # ACT-5: ONE transaction of the five statements.
            serving_id = int(serving_row.id)
            ha_id = int(ha_row.id)
            if not forecasters_repo.activate_forecaster(
                session, new_id=serving_id, new_ha_id=ha_id
            ):
                session.rollback()
                return ActivationResult(
                    outcome="failed",
                    serving=None
                    if previous is None
                    else f"{previous.model_type}/{previous.version}",
                    historical_average=None if previous_ha is None else previous_ha.version,
                    rollback_command=None,
                    message="\n".join([*before, FAILED_MESSAGE]),
                )
            # ACT-7: the rollback command is said BEFORE the commit.
            logger.info("rollback command: %s", rollback)
            session.commit()
            after = ["after:", *_active_lines(session)]
            session.rollback()
        except BaseException:
            session.rollback()
            raise
    return ActivationResult(
        outcome="activated",
        serving=serving_name,
        historical_average=historical_average,
        rollback_command=rollback,
        message="\n".join(
            [
                *before,
                *after,
                f"activated {serving_name} with the historical average {historical_average}; "
                "the worker uses it from its next forecast cycle",
                f"rollback: {rollback}",
            ]
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    """--serving TYPE/VERSION, --historical-average VERSION, --model-root DIR, --dry-run."""
    parser = argparse.ArgumentParser(
        prog="python scripts\\activate_forecaster.py",
        description=(
            "Make the final-run winner the serving forecaster, with the historical average "
            "of the same training run as its fallback."
        ),
    )
    parser.add_argument(
        "--serving", required=True, help="the winner, for example lstm/sept-nov-v1-r20261129t101500"
    )
    parser.add_argument(
        "--historical-average",
        required=True,
        help="the version of the historical average of the same training run",
    )
    parser.add_argument(
        "--model-root", type=Path, default=None, help="the model folder (test mode only)"
    )
    parser.add_argument("--dry-run", action="store_true", help="run every check and change nothing")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point of the command; returns the exit code (ACT-8)."""
    args = build_parser().parse_args(argv)
    try:
        context = prepare_forecast_command(COMMAND_NAME)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        return EXIT_ERROR
    settings = context.settings
    if context.session_factory is None or context.database_name is None:
        return report_refusal(StartupRefused("the database is not available"))
    try:
        check_folder_options(settings, model_root=args.model_root)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    if settings.database_mode == "test":
        model_root = Path(args.model_root)
    else:
        models = default_roots(settings).models
        if models is None:
            return report_refusal(StartupRefused("this database mode has no model folder"))
        model_root = models

    try:
        result = activate(
            context.session_factory,
            serving=args.serving,
            historical_average=args.historical_average,
            model_root=model_root,
            database_mode=settings.database_mode,
            database_name=context.database_name,
            dry_run=args.dry_run,
        )
    except ActivationRefused as refusal:
        return report_refusal(StartupRefused(refusal.message))
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        # Only the class name: a database error's text holds the statement.
        logger.error("%s failed: %s", COMMAND_NAME, describe_exception(exc))
        return EXIT_ERROR

    lines: list[str] = []
    notice = forecast_rules.notice_for(settings.database_mode)
    if notice is not None:
        lines.append(notice)  # FR-14: the notice comes first
    lines.extend(result.message.splitlines())
    for line in lines:
        logger.info("%s", line)
        print(line)
    if result.outcome == "failed":
        return EXIT_ERROR
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
