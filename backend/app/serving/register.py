"""Register the three forecasters of one evaluated training run (contract 11.1).

    python scripts\\register_forecasters.py --final-run DIR [--model-root DIR] [--dry-run]

DIR is the folder of a finished final run, for example
ml\\evaluation\\results\\<dataset>\\final_run (a relative path starts at the
project root). --model-root is for test mode only.

What it does, in this order (nothing is written before the last step):

1. It reads DIR\\final_run.json. Every model type, version and data source
   comes from that file and from the artifact metadata, never from the command
   line (ml_plan 13).
2. It checks that the final run belongs to the connected database and mode,
   that (in real mode) the provenance check passed, and that the file is a
   FINISHED run of the run-once registry of the final run (its sha256 equals
   the one recorded there), so a hand-edited, copied or unfinished final run
   is refused.
3. It checks the three candidates (historical_average, random_forest, lstm;
   persistence is a reported baseline and is never registered): each artifact
   loads with the sha256 of the evaluated metadata.json, its stored sample
   reproduces its output, it was trained from this database in this mode, and
   its waiting-time outcome is consistent with what was trained.
4. In ONE transaction it registers the three rows (both flags false) and,
   for a new historical_average row, its historical_patterns rows. A cell's
   median wait is kept only for a pair and hour band that the FINAL label
   policy enabled; every other cell gets no median (F7-14, WAIT-1).

A second run writes nothing ("already registered"); a changed artifact under
a registered version is refused and nothing is written.

Exit codes: 0 registered or already registered (also --dry-run, which runs
every check and writes nothing), 1 error (rolled back), 2 refused, 3 the
database did not answer at start. Rules: REG-1 to REG-8.
"""

import argparse
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Final, Literal

from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.forecasting import artifacts
from app.forecasting.artifacts import LoadedArtifact
from app.ml import forecast_artifacts, forecast_rules, label_policy, safe_json
from app.ml.forecast_artifacts import ArtifactFormatError
from app.ml.forecast_rules import (
    FORECASTER_TYPES,
    FRAMEWORK_FOR_TYPE,
    HORIZON_MINUTES,
    REQUIRED_TRAINING_DATA_SOURCE,
    VERSION_PATTERN,
)
from app.models import ModelVersion
from app.repositories import historical_patterns as patterns_repo
from app.repositories import locations as locations_repo
from app.repositories import model_versions as model_versions_repo
from app.repositories import provenance as provenance_repo
from app.repositories.historical_patterns import PatternRowValues
from app.services.http_client import SessionFactory
from app.workers.forecast_startup import (
    check_folder_options,
    default_roots,
    prepare_forecast_command,
)
from app.workers.startup import EXIT_ERROR, EXIT_OK, StartupRefused, report_refusal

# The name is written out (CV7-5): under "python -m" __name__ is "__main__".
LOGGER_NAME: Final[str] = "app.serving.register"
logger = get_logger(LOGGER_NAME)

COMMAND_NAME: Final[str] = "register_forecasters"
# The final-run files (app.forecasting.final_run writes them; the names are
# repeated here because serving imports only the artifact loader from there).
FINAL_RUN_FILE: Final[str] = "final_run.json"
FINAL_RUN_FORMAT: Final[str] = "final_run_v1"
REGISTRY_FILE: Final[str] = "final_run_registry.json"
REGISTRY_FORMAT: Final[str] = "final_run_registry_v1"
HISTORICAL_AVERAGE_TYPE: Final[str] = "historical_average"
SYNTHETIC: Final[str] = "synthetic"
# The seven HA-8 keys copied to the top level of a historical average's hyperparameters.
HA_SETTING_KEYS: Final[tuple[str, ...]] = (
    "slot_minutes",
    "timezone",
    "day_type_rule",
    "min_dates_per_cell",
    "min_wait_labels_per_cell",
    "tie_break",
    "unclassifiable_dates_dropped",
)
NOT_IN_REGISTRY: Final[str] = (
    "final_run.json does not match a finished run of the final-run registry"
)
PERSISTENCE_REFUSED: Final[str] = "persistence is a reported baseline; it is never registered"
_SHA256_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")
_ONE_DECIMAL: Final[Decimal] = Decimal("0.1")


@dataclass(frozen=True)
class RegisteredVersion:
    """What happened to one candidate."""

    model_type: str
    version: str
    outcome: Literal["registered", "already_registered"]
    version_id: int | None  # None when already registered (the id is never looked up to change)
    pattern_rows: int  # historical_patterns rows written (0 unless a new historical_average row)


@dataclass(frozen=True)
class RegistrationResult:
    """What the registration did. message is safe ASCII text, one line per version."""

    outcome: Literal["registered", "already_registered", "refused"]
    versions: tuple[RegisteredVersion, ...]
    message: str


class RegistrationRefused(Exception):
    """The registration must not write; .message is safe ASCII text without a value or a path."""

    def __init__(self, message: str) -> None:
        safe_message = message.encode("ascii", "replace").decode("ascii")
        super().__init__(safe_message)
        self.message: str = safe_message


@dataclass(frozen=True)
class _Candidate:
    """One checked candidate with the row values it would get (REG-3, REG-7)."""

    model_type: str
    version: str
    artifact_path: str
    artifact: LoadedArtifact
    hyperparameters: dict[str, Any]
    metrics: dict[str, Any]
    wait_enabled_pairs: frozenset[str]
    bands_passed: Mapping[str, frozenset[int]]


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _plain(value: Any) -> Any:
    """A JSON value with every mapping as a dict and every tuple as a list."""
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _object(value: Any, name: str) -> Mapping[str, Any]:
    """A JSON object of final_run.json, or a refusal naming the key."""
    if not isinstance(value, Mapping):
        raise RegistrationRefused(f"final_run.json: {name} must be a JSON object")
    return value


def _text(value: Any, name: str) -> str:
    """Non-empty text of final_run.json, or a refusal naming the key."""
    if not isinstance(value, str) or not value:
        raise RegistrationRefused(f"final_run.json: {name} must be non-empty text")
    return value


def _sha256(data: bytes) -> str:
    """The sha256 of some bytes, as 64 lower-case hex characters."""
    return forecast_artifacts.sha256_hex(data)


def _read_final_run(final_run_dir: Path) -> tuple[bytes, Mapping[str, Any]]:
    """The bytes and the parsed content of final_run.json (REG-1)."""
    path = Path(final_run_dir) / FINAL_RUN_FILE
    if not path.is_file():
        raise RegistrationRefused("final_run.json was not found in the --final-run folder")
    try:
        data = path.read_bytes()
    except OSError:
        raise RegistrationRefused("final_run.json cannot be read") from None
    if len(data) > safe_json.MAX_JSON_BYTES:
        raise RegistrationRefused("final_run.json is too large")
    try:
        document = safe_json.parse_json_text(data.decode("utf-8"))
    except (UnicodeDecodeError, safe_json.JsonFileError):
        raise RegistrationRefused("final_run.json is not valid JSON") from None
    return data, _object(document, "the file")


def _check_registry(
    final_run_dir: Path, evaluation_root: Path, document: Mapping[str, Any], data: bytes
) -> None:
    """final_run.json must be a FINISHED run of the run-once registry (REG-2, FIN-3)."""
    folder = Path(final_run_dir).resolve()
    root = Path(evaluation_root).resolve()
    if folder.parent.parent != root:
        raise RegistrationRefused(
            "the --final-run folder must be <evaluation folder of this mode>/<dataset>/<run folder>"
        )
    output_folder = document.get("output_folder")
    if not isinstance(output_folder, str) or (root / output_folder).resolve() != folder:
        raise RegistrationRefused(NOT_IN_REGISTRY)
    try:
        registry = safe_json.read_json_file(root / REGISTRY_FILE)
    except safe_json.JsonFileError:
        raise RegistrationRefused(NOT_IN_REGISTRY) from None
    if not isinstance(registry, Mapping) or registry.get("format") != REGISTRY_FORMAT:
        raise RegistrationRefused(NOT_IN_REGISTRY)
    runs = registry.get("runs")
    if not isinstance(runs, list):
        raise RegistrationRefused(NOT_IN_REGISTRY)
    digest = _sha256(data)
    for entry in runs:
        if not isinstance(entry, Mapping):
            continue
        if (
            entry.get("dataset") == document.get("dataset")
            and entry.get("manifest_sha256") == document.get("manifest_sha256")
            and entry.get("run") == document.get("run_number")
            and entry.get("output_folder") == output_folder
            and entry.get("finished_at") is not None
            and entry.get("final_run_sha256") == digest
        ):
            return
    raise RegistrationRefused(NOT_IN_REGISTRY)


def _check_label_policy(
    label_policy_document: Any, *, model_type: str, metadata_wait_pairs: Sequence[str]
) -> tuple[frozenset[str], dict[str, frozenset[int]]]:
    """The final waiting-time outcome must be consistent with what was trained (REG-2)."""
    policy = _object(label_policy_document, f"{model_type} label_policy")
    enabled_raw = policy.get("wait_enabled_pairs")
    bands_raw = policy.get("bands_passed")
    outcomes = policy.get("outcomes")
    if not isinstance(enabled_raw, list) or not all(isinstance(item, str) for item in enabled_raw):
        raise RegistrationRefused(f"{model_type}: label_policy.wait_enabled_pairs must be a list")
    if not isinstance(bands_raw, Mapping) or not isinstance(outcomes, list):
        raise RegistrationRefused(f"{model_type}: label_policy is incomplete")
    enabled = frozenset(enabled_raw)
    for pair in enabled:
        if pair not in metadata_wait_pairs:
            raise RegistrationRefused(
                f"{model_type}: a wait-enabled pair has no trained wait model (metadata.wait_pairs)"
            )
        try:
            code, direction = forecast_rules.split_pair_key(pair)
        except ValueError:
            raise RegistrationRefused(
                f"{model_type}: a wait-enabled pair is not a pair key"
            ) from None
        car = [
            item
            for item in outcomes
            if isinstance(item, Mapping)
            and item.get("location_code") == code
            and item.get("direction") == direction
            and item.get("travel_mode") == label_policy.WAIT_TRAVEL_MODE
        ]
        if len(car) != 1 or car[0].get("enabled") is not True:
            raise RegistrationRefused(
                f"{model_type}: a wait-enabled pair has no enabled car outcome in the final run"
            )
        synthetic = car[0].get("synthetic") is True
        checks = car[0].get("checks")
        if not isinstance(checks, list):
            raise RegistrationRefused(f"{model_type}: a car outcome has no checks")
        for check in checks:
            if not isinstance(check, Mapping):
                raise RegistrationRefused(f"{model_type}: a car outcome has a bad check")
            passed = check.get("passed")
            not_applicable = passed is None and synthetic and check.get("name") == "field_timings"
            if passed is not True and not not_applicable:
                raise RegistrationRefused(
                    f"{model_type}: a wait-enabled pair has a label-policy check that did not pass"
                )
    bands: dict[str, frozenset[int]] = {}
    for pair, values in bands_raw.items():
        if pair not in enabled:
            raise RegistrationRefused(
                f"{model_type}: label_policy.bands_passed names a pair that is not wait-enabled"
            )
        if not isinstance(values, list) or not all(
            isinstance(item, int)
            and not isinstance(item, bool)
            and 0 <= item < len(label_policy.HOUR_BANDS)
            for item in values
        ):
            raise RegistrationRefused(f"{model_type}: label_policy.bands_passed is not valid")
        bands[str(pair)] = frozenset(int(item) for item in values)
    return enabled, bands


def _hyperparameters(artifact: LoadedArtifact, *, metadata_sha256: str) -> dict[str, Any]:
    """The model_versions.hyperparameters of a candidate (REG-7)."""
    meta = artifact.metadata
    document = meta.document
    settings = _plain(document["hyperparameters"])
    detector_versions = list(meta.detector_versions)
    values: dict[str, Any] = {
        "thresholds": _plain(document["thresholds"]),
        "detector_version": detector_versions[-1] if detector_versions else None,
        "detector_versions": detector_versions,
        "detection": _plain(meta.detection),
        "artifact_metadata_sha256": metadata_sha256,
        "dataset": {
            "name": meta.dataset.get("name"),
            "manifest_sha256": meta.dataset.get("manifest_sha256"),
            "database_name": meta.database_name,
            "database_mode": meta.database_mode,
        },
        "features": {
            "lookback_steps": forecast_artifacts.LOOKBACK_STEPS,
            "horizon_minutes": list(HORIZON_MINUTES),
            "step_features": list(meta.step_features),
            "model_input_count": len(meta.model_input_features),
        },
        "settings": settings,
    }
    if meta.model_type == HISTORICAL_AVERAGE_TYPE:
        if not isinstance(settings, Mapping):
            raise RegistrationRefused(
                "historical_average: metadata.hyperparameters is not an object"
            )
        for key in HA_SETTING_KEYS:
            if key not in settings:
                raise RegistrationRefused(
                    f"historical_average: metadata.hyperparameters has no {key}"
                )
            values[key] = settings[key]
    return values


def _check_candidates(
    document: Mapping[str, Any],
    *,
    model_root: Path,
    database_mode: str,
    database_name: str,
    loader: Callable[..., LoadedArtifact],
    sample_check: Callable[[LoadedArtifact], bool],
) -> list[_Candidate]:
    """The three candidates, loaded and checked, in FORECASTER_TYPES order (REG-2 to REG-4)."""
    version = _text(document.get("version"), "version")
    if VERSION_PATTERN.fullmatch(version) is None:
        raise RegistrationRefused("final_run.json: version does not match the version pattern")
    items = document.get("candidates")
    if not isinstance(items, list):
        raise RegistrationRefused("final_run.json: candidates must be a list")
    by_type: dict[str, Mapping[str, Any]] = {}
    for item in items:
        candidate = _object(item, "a candidate")
        model_type = candidate.get("model_type")
        if model_type == forecast_rules.BASELINE_NAME:
            raise RegistrationRefused(PERSISTENCE_REFUSED)
        if model_type not in FORECASTER_TYPES:
            raise RegistrationRefused(
                "a candidate must be historical_average, random_forest or lstm"
            )
        if model_type in by_type:
            raise RegistrationRefused("final_run.json lists a candidate type twice")
        by_type[str(model_type)] = candidate
    if set(by_type) != set(FORECASTER_TYPES):
        raise RegistrationRefused(
            "final_run.json must list exactly the three candidates "
            "historical_average, random_forest and lstm"
        )

    required_source = REQUIRED_TRAINING_DATA_SOURCE[database_mode]
    final_run_link = {
        "dataset": document.get("dataset"),
        "run_number": document.get("run_number"),
        "override_reason": document.get("override_reason"),
    }
    checked: list[_Candidate] = []
    for model_type in FORECASTER_TYPES:
        candidate = by_type[model_type]
        if candidate.get("version") != version:
            raise RegistrationRefused(f"{model_type}: the candidate's version is not the run's")
        artifact_path = forecast_artifacts.artifact_path_for(model_type, version)
        if candidate.get("artifact_path") != artifact_path:
            raise RegistrationRefused(f"{model_type}: artifact_path must be {artifact_path}")
        metadata_sha256 = candidate.get("metadata_sha256")
        if (
            not isinstance(metadata_sha256, str)
            or _SHA256_PATTERN.fullmatch(metadata_sha256) is None
        ):
            raise RegistrationRefused(f"{model_type}: metadata_sha256 must be 64 hex characters")
        metrics_document = _object(candidate.get("metrics"), f"{model_type} metrics")
        if not isinstance(metrics_document.get("is_winner"), bool):
            raise RegistrationRefused(f"{model_type}: metrics.is_winner must be true or false")

        try:
            folder = forecast_artifacts.resolve_artifact_folder(model_root, artifact_path)
        except ArtifactFormatError:
            raise RegistrationRefused(
                f"{model_type}: the artifact folder is not inside the model folder"
            ) from None
        try:
            artifact = loader(folder, expected_metadata_sha256=metadata_sha256)
        except Exception as exc:
            raise RegistrationRefused(
                f"{model_type}/{version}: the artifact cannot be loaded with the sha256 of the "
                f"final run ({describe_exception(exc)})"
            ) from None
        try:
            passed = bool(sample_check(artifact))
        except Exception:
            passed = False
        if not passed:
            raise RegistrationRefused(
                f"{model_type}/{version}: the stored sample input does not reproduce its output"
            )
        meta = artifact.metadata
        if meta.model_type != model_type or meta.version != version:
            raise RegistrationRefused(f"{model_type}: the metadata names another type or version")
        if meta.training_data_source != required_source:
            raise RegistrationRefused(
                f"{model_type}/{version}: training_data_source must be {required_source} in "
                f"database mode {database_mode}"
            )
        if meta.database_name != database_name or meta.database_mode != database_mode:
            raise RegistrationRefused(
                f"{model_type}/{version}: the artifact was trained from another database or mode"
            )
        enabled, bands = _check_label_policy(
            candidate.get("label_policy"),
            model_type=model_type,
            metadata_wait_pairs=meta.wait_pairs,
        )
        metrics = {
            "test": _plain(metrics_document.get("test")),
            "deciding_metric": metrics_document.get("deciding_metric"),
            "is_winner": metrics_document.get("is_winner"),
            "rank": metrics_document.get("rank"),
            "label_policy": _plain(candidate.get("label_policy")),
            "coverage_caps": _plain(candidate.get("coverage_caps")),
            "calibration": _plain(artifact.calibration.document),
            "validation": _plain(meta.document.get("validation")),
            "final_run": dict(final_run_link),
            "notice": document.get("notice"),
        }
        checked.append(
            _Candidate(
                model_type=model_type,
                version=version,
                artifact_path=artifact_path,
                artifact=artifact,
                hyperparameters=_hyperparameters(artifact, metadata_sha256=metadata_sha256),
                metrics=metrics,
                wait_enabled_pairs=enabled,
                bands_passed=bands,
            )
        )
    return checked


def _pattern_rows(session: Session, candidate: _Candidate) -> list[PatternRowValues]:
    """The historical_patterns rows of the artifact's cells after the one masking of REG-6."""
    cells = candidate.artifact.patterns or []
    location_ids: dict[str, int] = {}
    rows: list[PatternRowValues] = []
    for cell in cells:
        code = str(cell["location_code"])
        if code not in location_ids:
            location = locations_repo.get_location_by_code(session, code)
            if location is None or not location.has_camera_coverage:
                raise RegistrationRefused(
                    "historical patterns are stored only for checkpoints with cameras"
                )
            location_ids[code] = int(location.id)
        pair = forecast_rules.pair_key(code, str(cell["direction"]))
        hour = int(cell["hour_of_day"])
        median = cell["median_wait_minutes"]
        enabled = pair in candidate.wait_enabled_pairs and label_policy.hour_band(
            hour
        ) in candidate.bands_passed.get(pair, frozenset())
        if median is None or not enabled:
            # WAIT-1: no median where the FINAL outcome does not enable waits.
            median_value: Decimal | None = None
            wait_count = 0
            wait_fallback = False
        else:
            median_value = Decimal(repr(float(median))).quantize(
                _ONE_DECIMAL, rounding=ROUND_HALF_UP
            )
            wait_count = int(cell["wait_sample_count"])
            wait_fallback = bool(cell["wait_is_fallback"])
        rows.append(
            PatternRowValues(
                location_id=location_ids[code],
                direction=str(cell["direction"]),
                day_type=str(cell["day_type"]),
                hour_of_day=hour,
                congestion_level=str(cell["congestion_level"]),
                low_count=int(cell["low_count"]),
                moderate_count=int(cell["moderate_count"]),
                high_count=int(cell["high_count"]),
                severe_count=int(cell["severe_count"]),
                sample_count=int(cell["sample_count"]),
                distinct_dates=int(cell["distinct_dates"]),
                is_fallback=bool(cell["is_fallback"]),
                median_wait_minutes=median_value,
                wait_sample_count=wait_count,
                wait_is_fallback=wait_fallback,
            )
        )
    return rows


def _same_row(existing: ModelVersion, candidate: _Candidate) -> bool:
    """True when the registered row holds exactly what this run would write (REG-6)."""
    meta = candidate.artifact.metadata
    return (
        existing.artifact_path == candidate.artifact_path
        and existing.framework == FRAMEWORK_FOR_TYPE[candidate.model_type]
        and existing.training_data_source == meta.training_data_source
        and existing.training_data_start == meta.training_window_start
        and existing.training_data_end == meta.training_window_end
        and existing.hyperparameters == candidate.hyperparameters
        and existing.metrics == candidate.metrics
    )


# ---------------------------------------------------------------------
# The registration
# ---------------------------------------------------------------------
def register_training_run(
    session_factory: SessionFactory,
    final_run_dir: Path,
    *,
    model_root: Path,
    evaluation_root: Path,
    database_mode: str,
    database_name: str,
    loader: Callable[..., LoadedArtifact] = artifacts.load_artifact,
    sample_check: Callable[[LoadedArtifact], bool] = artifacts.run_sample_check,
    dry_run: bool = False,
) -> RegistrationResult:
    """Check a finished final run and register its three candidates in ONE transaction.

    Every check runs before any write; a refusal raises RegistrationRefused
    and nothing is written. dry_run runs every check and only reads.
    """
    if database_mode not in REQUIRED_TRAINING_DATA_SOURCE:
        raise RegistrationRefused("database_mode must be real, test or demo")
    data, document = _read_final_run(final_run_dir)
    if document.get("format") != FINAL_RUN_FORMAT:
        raise RegistrationRefused("final_run.json: format must be final_run_v1")
    if document.get("database_mode") != database_mode:
        raise RegistrationRefused(
            "final_run.json was written in another database mode than the connected database"
        )
    if document.get("database_name") != database_name:
        raise RegistrationRefused(
            "final_run.json was written for another database than the connected one"
        )
    if database_mode == "real":
        provenance = _object(document.get("provenance"), "provenance")
        if provenance.get("passed") is not True:
            raise RegistrationRefused(
                "the provenance check of the final run did not pass; nothing is registered"
            )
    _check_registry(final_run_dir, evaluation_root, document, data)
    candidates = _check_candidates(
        document,
        model_root=Path(model_root),
        database_mode=database_mode,
        database_name=database_name,
        loader=loader,
        sample_check=sample_check,
    )

    results: list[RegisteredVersion] = []
    lines: list[str] = []
    with session_factory() as session:
        try:
            for candidate in candidates:
                name = f"{candidate.model_type}/{candidate.version}"
                meta = candidate.artifact.metadata
                if meta.training_data_source == SYNTHETIC:
                    try:
                        provenance_repo.assert_synthetic_writes_allowed(session)
                    except ValueError as error:
                        raise RegistrationRefused(str(error)) from None
                if dry_run:
                    existing = model_versions_repo.get_version(
                        session, model_type=candidate.model_type, version=candidate.version
                    )
                    if existing is not None:
                        if not _same_row(existing, candidate):
                            raise RegistrationRefused(
                                f"{name} is already registered with different content; a "
                                "changed artifact needs a new version"
                            )
                        results.append(
                            RegisteredVersion(
                                model_type=candidate.model_type,
                                version=candidate.version,
                                outcome="already_registered",
                                version_id=None,
                                pattern_rows=0,
                            )
                        )
                        lines.append(f"dry run: already registered, nothing written: {name}")
                        continue
                    pattern_count = 0
                    if candidate.model_type == HISTORICAL_AVERAGE_TYPE:
                        pattern_count = len(_pattern_rows(session, candidate))
                    results.append(
                        RegisteredVersion(
                            model_type=candidate.model_type,
                            version=candidate.version,
                            outcome="registered",
                            version_id=None,
                            pattern_rows=0,
                        )
                    )
                    lines.append(
                        f"dry run: would register {name} with {pattern_count} pattern row(s); "
                        "nothing written"
                    )
                    continue

                new_id = model_versions_repo.register_version(
                    session,
                    model_type=candidate.model_type,
                    version=candidate.version,
                    artifact_path=candidate.artifact_path,
                    framework=FRAMEWORK_FOR_TYPE[candidate.model_type],
                    training_data_source=meta.training_data_source,
                    hyperparameters=candidate.hyperparameters,
                    metrics=candidate.metrics,
                    trained_at=meta.trained_at,
                    training_data_start=meta.training_window_start,
                    training_data_end=meta.training_window_end,
                )
                if new_id is not None:
                    pattern_count = 0
                    if candidate.model_type == HISTORICAL_AVERAGE_TYPE:
                        pattern_count = patterns_repo.insert_patterns(
                            session,
                            model_version_id=int(new_id),
                            rows=_pattern_rows(session, candidate),
                        )
                    results.append(
                        RegisteredVersion(
                            model_type=candidate.model_type,
                            version=candidate.version,
                            outcome="registered",
                            version_id=int(new_id),
                            pattern_rows=pattern_count,
                        )
                    )
                    lines.append(
                        f"registered {name} as id {int(new_id)}; {pattern_count} pattern row(s)"
                    )
                    continue

                existing = model_versions_repo.get_version(
                    session, model_type=candidate.model_type, version=candidate.version
                )
                if existing is None or not _same_row(existing, candidate):
                    raise RegistrationRefused(
                        f"{name} is already registered with different content; a changed "
                        "artifact needs a new version"
                    )
                results.append(
                    RegisteredVersion(
                        model_type=candidate.model_type,
                        version=candidate.version,
                        outcome="already_registered",
                        version_id=None,
                        pattern_rows=0,
                    )
                )
                lines.append(f"already registered, nothing written: {name}")
            if dry_run:
                session.rollback()
            else:
                session.commit()
        except BaseException:
            session.rollback()
            raise

    winner = document.get("winner")
    version = candidates[0].version
    if isinstance(winner, str) and winner in FORECASTER_TYPES:
        # REG-8: the last line is the activation command of FIN-11 itself.
        lines.append(
            ".\\.venv\\Scripts\\python.exe scripts\\activate_forecaster.py "
            f"--serving {winner}/{version} --historical-average {version}"
        )
    outcome: Literal["registered", "already_registered"] = (
        "registered"
        if any(item.outcome == "registered" for item in results)
        else "already_registered"
    )
    return RegistrationResult(outcome=outcome, versions=tuple(results), message="\n".join(lines))


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """--final-run DIR, --model-root DIR (test mode only), --dry-run."""
    parser = argparse.ArgumentParser(
        prog="python scripts\\register_forecasters.py",
        description=(
            "Register the three forecasters of one finished final run in model_versions "
            "(both flags false) and the historical patterns. Activate the winner afterwards."
        ),
    )
    parser.add_argument(
        "--final-run",
        required=True,
        help="the final-run folder, for example ml\\evaluation\\results\\<dataset>\\final_run "
        "(a relative path starts at the project root)",
    )
    parser.add_argument(
        "--model-root", type=Path, default=None, help="the model folder (test mode only)"
    )
    parser.add_argument("--dry-run", action="store_true", help="run every check and write nothing")
    return parser


def _project_path(value: str) -> Path:
    """A relative path starts at the project root, not at the current folder."""
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point of the command; returns the exit code (REG-8)."""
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

    final_run_dir = _project_path(args.final_run)
    if settings.database_mode == "test":
        model_root = Path(args.model_root)
        evaluation_root = final_run_dir.resolve().parent.parent
    else:
        roots = default_roots(settings)
        if roots.models is None or roots.evaluation is None:
            return report_refusal(StartupRefused("this database mode has no model folder"))
        model_root = roots.models
        evaluation_root = roots.evaluation

    try:
        result = register_training_run(
            context.session_factory,
            final_run_dir,
            model_root=model_root,
            evaluation_root=evaluation_root,
            database_mode=settings.database_mode,
            database_name=context.database_name,
            dry_run=args.dry_run,
        )
    except RegistrationRefused as refusal:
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
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
