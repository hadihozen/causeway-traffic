"""The forecaster registry of the worker: which model versions serve, loaded and checked (12.1).

At every forecast cycle refresh() reads the marked rows of model_versions
(active or serving) with ONE SELECT, so a cycle never mixes the rows before and
after an activation that happens at the same moment. From that one answer it
takes:

- the serving row (is_serving): the model whose output is the forecast;
- the active historical_average row: the fallback when the serving model
  cannot answer for a checkpoint and direction;
- the active littles_law, paired_estimate and detector rows.

Loading ("hot swap", ml_plan 13): an artifact folder is loaded only when the
row of its role changed since the last load (its id, or its type, version,
data source or metadata sha256, for example after a database was rebuilt and
ids were used again); otherwise the loaded artifact is used again. Before a
new artifact replaces the old one it must pass every check below. When a
load fails, the PREVIOUS artifact of that role stays in use and every row
written names that older version, so the stored rows always say which model
really produced them. A row that failed is tried again only at every
FAILED_LOAD_RETRY_REFRESHES-th refresh, so a broken file does not cost a load
every minute.

Checks of a new artifact (REGY-3, REGY-4): the row's training_data_source is
the one the database mode needs (with DEMO_MODE=false no synthetic model is
used); the folder lies inside the model folder of the mode; the row holds the
sha256 of the evaluated metadata.json, and the loader checks every file
against it before a code-like file is opened; the metadata names the same
type, version, data source, database and mode as the row and the connection;
the feature lists equal the code's; the stored sample input reproduces its
stored output.

The registry never writes. refresh() raises only SQLAlchemy errors (the job
catches them). Rules: REGY-1 to REGY-8 of the Phase 7 contract.
"""

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.forecasting import artifacts, features
from app.forecasting.artifacts import LoadedArtifact
from app.ml import forecast_artifacts
from app.ml.forecast_artifacts import ArtifactFormatError
from app.ml.forecast_rules import (
    FORECASTER_TYPES,
    LITTLES_LAW_TYPE,
    PAIRED_METHOD,
    REQUIRED_TRAINING_DATA_SOURCE,
)
from app.models import ModelVersion
from app.repositories import forecasters as forecasters_repo

logger = get_logger(__name__)

# (P) A row that failed to load is tried again at every 10th refresh only. A refresh
# happens only when a cycle is not done yet, so this is about every 10 minutes while
# nothing is written, and about every 50 minutes while the fallback writes one cycle
# per 5-minute bucket.
FAILED_LOAD_RETRY_REFRESHES: Final[int] = 10

HISTORICAL_AVERAGE_TYPE: Final[str] = "historical_average"
DETECTOR_TYPE: Final[str] = "detector"
NO_SHA256_REASON: Final[str] = "no artifact_metadata_sha256 in the row"
OTHER_RUN_NOTE: Final[str] = "the active historical average is from another training run; not used"
PAIRED_STAGE1_NOTE: Final[str] = (
    "Stage 1 paired_estimate is not built in Phase 7; the Stage 0 copy is used"
)
_SHA256_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")
_ROLES: Final[tuple[str, str]] = ("serving", "historical_average")
_LITTLES_LAW_INT_KEYS: Final[tuple[str, ...]] = (
    "recency_minutes",
    "min_period_seconds",
    "queue_window_minutes",
)


@dataclass(frozen=True)
class UsableVersion:
    """One role's model version as the cycle uses it.

    version_id, model_type, version, training_data_source, metrics and
    hyperparameters are those of the version whose artifact is used (the OLD
    row when is_previous_version is True).
    """

    version_id: int
    model_type: str
    version: str
    training_data_source: str
    metrics: Mapping[str, Any]
    hyperparameters: Mapping[str, Any]
    artifact: LoadedArtifact | None  # None: never loaded successfully
    load_error: str | None  # fixed text of the last failed load, or None
    is_previous_version: bool  # True: the marked row failed to load, an older artifact is used
    # "<type>/<version>" of the marked row that failed to load, or None (for the basis text).
    failed_version: str | None = None


@dataclass(frozen=True)
class LittlesLawVersion:
    """The active littles_law version with its settings (REGY-6)."""

    version_id: int
    version: str
    training_data_source: str
    k: float | None
    recency_minutes: int
    min_period_seconds: int
    queue_window_minutes: int
    max_change_fraction: float


@dataclass(frozen=True)
class RegistryState:
    """What one refresh found."""

    serving: UsableVersion | None
    historical_average: UsableVersion | None
    littles_law: LittlesLawVersion | None
    active_detector_version: str | None
    active_detector_detection: Mapping[str, Any] | None  # hyperparameters["detection"]
    notes: tuple[str, ...]


@dataclass(frozen=True)
class _Cached:
    """The artifact a role uses now, with the id and the identity of its row."""

    row_id: int
    usable: UsableVersion
    # (model_type, version, training_data_source, artifact_metadata_sha256) of the row the
    # artifact was loaded for: a row with the same id but another identity is loaded anew.
    identity: tuple[str, str, str, str | None] = ("", "", "", None)


@dataclass(frozen=True)
class _Failure:
    """The last failed load of one row id."""

    refresh_number: int
    reason: str


class _LoadFailed(Exception):
    """A load or check failed; .reason is fixed text without a value or a path."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _mapping(value: Any) -> Mapping[str, Any]:
    """A JSON column as a mapping ({} when it is not an object)."""
    return value if isinstance(value, Mapping) else {}


def _row_values(row: ModelVersion) -> dict[str, Any]:
    """The plain values of a row that a UsableVersion keeps."""
    return {
        "version_id": int(row.id),
        "model_type": str(row.model_type),
        "version": str(row.version),
        "training_data_source": str(row.training_data_source),
        "metrics": _mapping(row.metrics),
        "hyperparameters": _mapping(row.hyperparameters),
    }


def _identity(row: ModelVersion) -> tuple[str, str, str, str | None]:
    """What names the artifact of a row: type, version, data source and metadata sha256."""
    sha = _mapping(row.hyperparameters).get("artifact_metadata_sha256")
    return (
        str(row.model_type),
        str(row.version),
        str(row.training_data_source),
        sha if isinstance(sha, str) else None,
    )


def _same_window(first: ModelVersion, second: ModelVersion) -> bool:
    """True when both rows come from the same training run (REGY-4, ACT-3).

    The same training_data_start and training_data_end, and the same version
    and trained_at: two runs on one dataset share the window but not these.
    """
    return (
        first.training_data_start == second.training_data_start
        and first.training_data_end == second.training_data_end
        and str(first.version) == str(second.version)
        and first.trained_at == second.trained_at
    )


class ModelRegistry:
    """Reads the marked model versions every cycle and keeps their artifacts loaded."""

    def __init__(
        self,
        *,
        settings: Settings,
        model_root: Path,
        database_name: str,
        torch_threads: int | None = None,
        loader: Callable[..., LoadedArtifact] = artifacts.load_artifact,
        sample_check: Callable[[LoadedArtifact], bool] = artifacts.run_sample_check,
    ) -> None:
        self._settings = settings
        self._model_root = Path(model_root)
        self._database_name = database_name
        self._torch_threads = torch_threads
        self._loader = loader
        self._sample_check = sample_check
        self._refreshes = 0
        self._loaded: dict[str, _Cached | None] = {role: None for role in _ROLES}
        self._failures: dict[tuple[int, tuple[str, str, str, str | None]], _Failure] = {}
        self._logged_notes: set[tuple[str, int]] = set()

    # -----------------------------------------------------------------
    # The refresh of one cycle
    # -----------------------------------------------------------------
    def refresh(self, session: Session) -> RegistryState:
        """Read the marked rows (ONE SELECT) and return the roles with their artifacts."""
        self._refreshes += 1
        rows = forecasters_repo.list_marked_versions(session)
        serving_row = next((row for row in rows if row.is_serving), None)
        active: dict[str, ModelVersion] = {}
        for row in rows:
            if row.is_active:
                active.setdefault(str(row.model_type), row)
        notes: list[str] = []

        detector_row = active.get(DETECTOR_TYPE)
        detector_version = None if detector_row is None else str(detector_row.version)
        detector_detection: Mapping[str, Any] | None = None
        if detector_row is not None:
            detection = _mapping(detector_row.hyperparameters).get("detection")
            detector_detection = detection if isinstance(detection, Mapping) else None

        littles_law = self._littles_law(active.get(LITTLES_LAW_TYPE), notes)
        paired_row = active.get(PAIRED_METHOD)
        if paired_row is not None:
            notes.append(PAIRED_STAGE1_NOTE)
            self._log_once("paired_estimate", int(paired_row.id), PAIRED_STAGE1_NOTE)

        if serving_row is None or str(serving_row.model_type) not in FORECASTER_TYPES:
            # No forecast without a serving version: nothing is kept loaded.
            self._loaded = {role: None for role in _ROLES}
            return RegistryState(
                serving=None,
                historical_average=None,
                littles_law=littles_law,
                active_detector_version=detector_version,
                active_detector_detection=detector_detection,
                notes=tuple(notes),
            )

        serving = self._role("serving", serving_row)
        ha_row = active.get(HISTORICAL_AVERAGE_TYPE)
        historical_average: UsableVersion | None
        if ha_row is None:
            self._loaded["historical_average"] = None
            historical_average = None
        elif not _same_window(serving_row, ha_row):
            # Possible only after a hand edit (the activation refuses it).
            notes.append(OTHER_RUN_NOTE)
            self._log_once("other_run", int(ha_row.id), OTHER_RUN_NOTE)
            historical_average = UsableVersion(
                **_row_values(ha_row),
                artifact=None,
                load_error=None,
                is_previous_version=False,
            )
        else:
            historical_average = self._role("historical_average", ha_row)

        return RegistryState(
            serving=serving,
            historical_average=historical_average,
            littles_law=littles_law,
            active_detector_version=detector_version,
            active_detector_detection=detector_detection,
            notes=tuple(notes),
        )

    # -----------------------------------------------------------------
    # Roles and loading
    # -----------------------------------------------------------------
    def _role(self, role: str, row: ModelVersion) -> UsableVersion:
        """The usable version of a role: the cached one, a new load, or the previous one."""
        row_id = int(row.id)
        identity = _identity(row)
        cached = self._loaded[role]
        if cached is not None and cached.row_id == row_id and cached.identity == identity:
            return self._current(cached, row)
        other = self._loaded[_ROLES[1] if role == _ROLES[0] else _ROLES[0]]
        if other is not None and other.row_id == row_id and other.identity == identity:
            # The same row in both roles (a serving historical average): one artifact object.
            self._loaded[role] = other
            return self._current(other, row)

        failure = self._failures.get((row_id, identity))
        if failure is not None and self._refreshes - failure.refresh_number < (
            FAILED_LOAD_RETRY_REFRESHES
        ):
            return self._failed_state(role, row, failure.reason)
        try:
            artifact = self._load(row)
        except _LoadFailed as failed:
            self._failures[(row_id, identity)] = _Failure(
                refresh_number=self._refreshes, reason=failed.reason
            )
            logger.error(
                "model version %s/%s could not be loaded: %s",
                row.model_type,
                row.version,
                failed.reason,
            )
            return self._failed_state(role, row, failed.reason)
        self._failures.pop((row_id, identity), None)
        usable = UsableVersion(
            **_row_values(row), artifact=artifact, load_error=None, is_previous_version=False
        )
        self._loaded[role] = _Cached(row_id=row_id, usable=usable, identity=identity)
        logger.info("model version %s/%s loaded for the %s role", row.model_type, row.version, role)
        return usable

    @staticmethod
    def _current(cached: _Cached, row: ModelVersion) -> UsableVersion:
        """The cached artifact with the values of the row read in THIS refresh."""
        usable = cached.usable
        values = _row_values(row)
        if all(getattr(usable, name) == value for name, value in values.items()):
            return usable
        return replace(usable, **values)

    def _failed_state(self, role: str, row: ModelVersion, reason: str) -> UsableVersion:
        """The previous artifact of the role (REGY-5), or the failed row without an artifact."""
        failed_name = f"{row.model_type}/{row.version}"
        cached = self._loaded[role]
        if cached is not None:
            return replace(
                cached.usable,
                load_error=reason,
                is_previous_version=True,
                failed_version=failed_name,
            )
        return UsableVersion(
            **_row_values(row),
            artifact=None,
            load_error=reason,
            is_previous_version=False,
            failed_version=failed_name,
        )

    def _load(self, row: ModelVersion) -> LoadedArtifact:
        """Load and check the artifact of a row; _LoadFailed with a fixed reason otherwise."""
        mode = self._settings.database_mode
        if str(row.training_data_source) != REQUIRED_TRAINING_DATA_SOURCE[mode]:
            raise _LoadFailed(
                "the training data source of the row does not match the database mode"
            )
        try:
            folder = forecast_artifacts.resolve_artifact_folder(
                self._model_root, str(row.artifact_path)
            )
        except ArtifactFormatError:
            raise _LoadFailed(
                "the artifact path is not a folder inside the model folder of this mode"
            ) from None
        sha = _mapping(row.hyperparameters).get("artifact_metadata_sha256")
        if not isinstance(sha, str) or _SHA256_PATTERN.fullmatch(sha) is None:
            raise _LoadFailed(NO_SHA256_REASON)
        try:
            artifact = self._loader(
                folder, expected_metadata_sha256=sha, torch_threads=self._torch_threads
            )
        except Exception as exc:
            # Only the class name: no file content or path reaches the log.
            raise _LoadFailed(
                f"the artifact could not be loaded ({describe_exception(exc)})"
            ) from None

        meta = artifact.metadata
        if meta.model_type != row.model_type or meta.version != row.version:
            raise _LoadFailed("the metadata names another model type or version than the row")
        if meta.training_data_source != row.training_data_source:
            raise _LoadFailed("the metadata names another training data source than the row")
        if meta.database_name != self._database_name or meta.database_mode != mode:
            raise _LoadFailed("the artifact was trained from another database or database mode")
        if tuple(meta.step_features) != tuple(features.STEP_FEATURES) or tuple(
            meta.target_calendar_features
        ) != tuple(features.TARGET_CALENDAR_FEATURES):
            raise _LoadFailed("the feature lists of the artifact are not those of the code")
        try:
            passed = bool(self._sample_check(artifact))
        except Exception:
            passed = False
        if not passed:
            raise _LoadFailed("the sample check failed: the stored output was not reproduced")
        return artifact

    # -----------------------------------------------------------------
    # Little's Law (REGY-6) and notes
    # -----------------------------------------------------------------
    def _littles_law(self, row: ModelVersion | None, notes: list[str]) -> LittlesLawVersion | None:
        """The active littles_law version when its settings are valid, else None with a note."""
        if row is None:
            return None
        row_id = int(row.id)
        if (
            str(row.training_data_source)
            != REQUIRED_TRAINING_DATA_SOURCE[self._settings.database_mode]
        ):
            note = "the active littles_law version has the wrong data source; not used"
            notes.append(note)
            self._log_once("littles_law_source", row_id, note)
            return None
        settings = _mapping(row.hyperparameters)
        k = settings.get("k")
        k_valid = k is None or (
            not isinstance(k, bool)
            and isinstance(k, (int, float))
            and math.isfinite(float(k))
            and float(k) > 0
        )
        ints_valid = all(
            not isinstance(settings.get(key), bool)
            and isinstance(settings.get(key), int)
            and settings.get(key) > 0
            for key in _LITTLES_LAW_INT_KEYS
        )
        fraction = settings.get("max_change_fraction")
        fraction_valid = (
            not isinstance(fraction, bool)
            and isinstance(fraction, (int, float))
            and math.isfinite(float(fraction))
            and float(fraction) > 0
        )
        if not (k_valid and ints_valid and fraction_valid):
            note = "the active littles_law version has invalid settings; not used"
            notes.append(note)
            self._log_once("littles_law_settings", row_id, note)
            return None
        return LittlesLawVersion(
            version_id=row_id,
            version=str(row.version),
            training_data_source=str(row.training_data_source),
            k=None if k is None else float(k),
            recency_minutes=int(settings["recency_minutes"]),
            min_period_seconds=int(settings["min_period_seconds"]),
            queue_window_minutes=int(settings["queue_window_minutes"]),
            max_change_fraction=float(fraction),
        )

    def _log_once(self, kind: str, row_id: int, note: str) -> None:
        """Write a note to the log once per kind and row id."""
        key = (kind, row_id)
        if key in self._logged_notes:
            return
        self._logged_notes.add(key)
        logger.warning("%s", note)
