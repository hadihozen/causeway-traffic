"""Register a detector version and make it the active detector (contract section 12).

Two subcommands, started by hand (never by the scheduler):

    python -m app.workers.register_detector register --file FILE
    python -m app.workers.register_detector activate --version VERSION

For the provisional detector, FILE is
ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json and VERSION
is yolov10n-coco-1280-p1 (a relative FILE starts at the project root).

register (MV-5) reads a detector version file (a metadata file in Git), checks
it and its weights file, and inserts ONE row into model_versions with both
flags false. It never changes a row that exists already: a second run of the
same file says "already registered, nothing written", and a changed file
under an existing version string is refused (a changed artifact needs a new
version string, MV-7). "training_data_source" is read from the file only,
never from an argument, and must be "real" for the development and the test
database.

activate (MV-6) makes one registered detector version the active detector
of this database, in one transaction: the old active detector is cleared in
an earlier statement than the new one is set (the database allows at most
one active row per model type). is_serving is never touched. The worker
loads the active version at start, so it must be restarted afterwards.

Neither subcommand loads the detector or imports PyTorch or Ultralytics: the
weights file is only checked (size and sha256). No process lock is taken: the
INSERT uses ON CONFLICT and the database keeps "one active detector" itself.

Exit codes: 0 done (also "already registered"), 1 unexpected error or
interrupted, 2 refused (bad arguments, settings, wrong database, a rule
below), 3 the database did not answer at start.

On the development database only the owner runs this command (MV-8).
"""

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from app.core.config import PROJECT_ROOT
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.ml import detector_config, yolo_safety
from app.ml.detector_config import VERSION_PATTERN, DetectorVersionFile
from app.repositories import model_versions as model_versions_repo
from app.services.http_client import SessionFactory
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    StartupRefused,
    prepare_cv_command,
    report_refusal,
)

# The name is written out: under "python -m" this module's __name__ is "__main__".
LOGGER_NAME: Final[str] = "app.workers.register_detector"
logger = get_logger(LOGGER_NAME)

COMMAND_NAME: Final[str] = "register_detector"
DETECTOR_MODEL_TYPE: Final[str] = "detector"
DETECTOR_FRAMEWORK: Final[str] = "ultralytics"
# The training data source each database mode accepts (MV-5). Demonstration
# mode is refused earlier, by prepare_cv_command.
REQUIRED_TRAINING_DATA_SOURCE: Final[dict[str, str]] = {"real": "real", "test": "real"}


@dataclass(frozen=True, slots=True)
class RegisterResult:
    """What register or activate did. message is safe ASCII text without a path."""

    outcome: Literal["registered", "already_registered", "refused"]
    version_id: int | None
    message: str


def _refused(message: str) -> RegisterResult:
    """A refusal: nothing was written."""
    return RegisterResult(outcome="refused", version_id=None, message=message)


def _check_weights(model_root: Path, detection: detector_config.DetectionConfig) -> str | None:
    """None when the weights file is safe to name and matches its size and sha256;
    otherwise the reason for the refusal."""
    try:
        weights = detector_config.resolve_weights_path(model_root, detection.weights_file)
    except ValueError:
        return "the weights file name is not allowed (it must lie inside MODEL_DIR)"
    try:
        yolo_safety.verify_weights(
            weights,
            expected_sha256=detection.weights_sha256,
            expected_bytes=detection.weights_bytes,
        )
    except yolo_safety.WeightsMismatchError:
        return "the weights file does not match its sha256"
    except yolo_safety.WeightsMissingError:
        return "the weights file is missing, cannot be read or has the wrong size"
    return None


def register_detector(
    session_factory: SessionFactory,
    version_file: DetectorVersionFile,
    *,
    model_root: Path,
    database_mode: str,
) -> RegisterResult:
    """Register one detector version file in ONE transaction (MV-5)."""
    version = version_file.version
    detection = version_file.hyperparameters.detection

    # 1. The refusals. Nothing is written when one applies.
    required = REQUIRED_TRAINING_DATA_SOURCE.get(database_mode)
    if required is None:
        return _refused(f"a detector cannot be registered in database mode {database_mode}")
    if version_file.training_data_source != required:
        return _refused(
            f"training_data_source of the version file must be {required} in database "
            f"mode {database_mode}"
        )
    if version_file.artifact_path != detection.weights_file:
        return _refused("artifact_path must equal hyperparameters.detection.weights_file")
    weights_problem = _check_weights(model_root, detection)
    if weights_problem is not None:
        return _refused(weights_problem)

    hyperparameters = version_file.hyperparameters.to_json()
    metrics = dict(version_file.metrics)

    # 2. ONE transaction: insert unless the version exists.
    with session_factory() as session:
        new_id = model_versions_repo.register_version(
            session,
            model_type=DETECTOR_MODEL_TYPE,
            version=version,
            artifact_path=version_file.artifact_path,
            framework=version_file.framework,
            training_data_source=version_file.training_data_source,
            hyperparameters=hyperparameters,
            metrics=metrics,
            trained_at=None,  # an adopted pretrained detector
        )
        if new_id is not None:
            session.commit()
            return RegisterResult(
                outcome="registered",
                version_id=int(new_id),
                message=(
                    f"registered detector version {version} (not active yet); activate it "
                    f"with: python -m app.workers.register_detector activate --version {version}"
                ),
            )

        # 3. The version exists: it is read ONLY to compare, never changed.
        existing = model_versions_repo.get_version(
            session, model_type=DETECTOR_MODEL_TYPE, version=version
        )
        if existing is None:
            return _refused(f"version {version} could not be registered; try again")
        same = (
            existing.artifact_path == version_file.artifact_path
            and existing.framework == version_file.framework
            and existing.training_data_source == version_file.training_data_source
            and existing.hyperparameters == hyperparameters
            and existing.metrics == metrics
        )
        if not same:
            return _refused(
                f"version {version} is already registered with different content; a changed "
                "artifact needs a new version string"
            )
        return RegisterResult(
            outcome="already_registered",
            version_id=int(existing.id),
            message=f"version {version} is already registered, nothing written",
        )


def activate_detector(
    session_factory: SessionFactory, *, version: str, model_root: Path
) -> RegisterResult:
    """Make a registered detector version the only active detector, in ONE transaction (MV-6).

    The outcome of a successful activation is "registered" (the version is
    registered and now active); a refusal changes nothing.
    """
    if not isinstance(version, str) or VERSION_PATTERN.fullmatch(version) is None:
        return _refused(
            "the version must be 3 to 64 characters: lower-case letters, digits, '.' and '-'"
        )
    with session_factory() as session:
        row = model_versions_repo.get_version(
            session, model_type=DETECTOR_MODEL_TYPE, version=version
        )
        if row is None:
            return _refused(f"no detector version {version} is registered in this database")
        # The worker must be able to load it: valid settings, the right
        # framework, and a weights file that matches.
        try:
            hyperparameters = detector_config.parse_detector_hyperparameters(row.hyperparameters)
        except ValueError:
            return _refused(f"the stored hyperparameters of version {version} are not valid")
        if row.framework != DETECTOR_FRAMEWORK:
            return _refused(f"version {version} does not use the ultralytics framework")
        if row.artifact_path != hyperparameters.detection.weights_file:
            return _refused(f"the artifact_path of version {version} is not its weights file")
        weights_problem = _check_weights(model_root, hyperparameters.detection)
        if weights_problem is not None:
            return _refused(weights_problem)

        version_id = int(row.id)
        if not model_versions_repo.activate_detector_version(session, version_id=version_id):
            # Statement (1) may already have cleared the old active detector.
            session.rollback()
            return _refused(f"version {version} could not be activated; nothing was changed")
        session.commit()
    return RegisterResult(
        outcome="registered",
        version_id=version_id,
        message=(
            f"detector version {version} is now the active detector of this database; "
            "restart the worker to load it"
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    """Two subcommands: register --file PATH, activate --version V."""
    parser = argparse.ArgumentParser(
        prog="python -m app.workers.register_detector",
        description=(
            "Register a detector version file in model_versions, or make a registered "
            "detector version the active detector. Restart the worker afterwards."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    register = commands.add_parser("register", help="insert a detector version (both flags false)")
    register.add_argument(
        "--file",
        required=True,
        help=(
            "the version file, for example "
            "ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json "
            "(a relative path starts at the project root)"
        ),
    )
    activate = commands.add_parser("activate", help="make a registered version the active one")
    activate.add_argument(
        "--version", required=True, help="the version string, for example yolov10n-coco-1280-p1"
    )
    return parser


def _version_file_path(value: str) -> Path:
    """The --file value; a relative path starts at the project root, not at the current folder."""
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point of the command; returns the exit code (CMD-3)."""
    # 1. The arguments (an unknown or missing one: argparse exits with code 2).
    args = build_parser().parse_args(argv)

    # 2. Settings, logging, the refusal of demonstration mode, the database guard.
    try:
        context = prepare_cv_command(COMMAND_NAME, needs_database=True)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        return EXIT_ERROR
    settings = context.settings
    session_factory = context.session_factory
    if session_factory is None:  # cannot happen with needs_database=True
        return report_refusal(StartupRefused("the database is not available"))

    # 3. The work.
    try:
        if args.command == "register":
            try:
                version_file = detector_config.load_version_file(_version_file_path(args.file))
            except ValueError as error:
                # The message names no path (load_version_file's rule).
                return report_refusal(StartupRefused(str(error)))
            result = register_detector(
                session_factory,
                version_file,
                model_root=settings.model_path,
                database_mode=settings.database_mode,
            )
        else:
            result = activate_detector(
                session_factory, version=args.version, model_root=settings.model_path
            )
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        # Only the class name: a database error's text holds the statement.
        logger.error("%s failed: %s", COMMAND_NAME, describe_exception(exc))
        return EXIT_ERROR

    if result.outcome == "refused":
        return report_refusal(StartupRefused(result.message))
    logger.info("%s", result.message)
    print(result.message)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
