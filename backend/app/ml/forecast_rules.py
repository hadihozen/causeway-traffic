"""Fixed rules of the Phase 7 forecasters: horizons, classes, versions and notices.

Every Phase 7 part (training, the final run, registration, the worker and the
API) needs the same small rules, so they live here, in one module that uses
the Python standard library only. The API process may import it (contract
CV7-8), which is why some constants of app.ml.dataset_rules and
app.ml.confidence are repeated here: those two modules are banned in the API
(a test compares the copies, FR-1).

Words used below:
- a "horizon" is how far ahead a forecast looks, in minutes: 0, 30, 60 or 120.
  The +0 horizon is the class of the latest bucket itself, an observation;
- a "pair" is one checkpoint and one direction, written "WOODLANDS/SG_TO_MY";
- the "deciding metric" is the mean macro-F1 at +30, +60 and +120 minutes
  (ml_plan 10). Macro-F1 is the plain mean of the F1 score of each class;
- a "paired estimate" is a Malaysian-side row (JB_CIQ, SECOND_LINK) copied
  from the Singapore checkpoint at the other end of the same crossing,
  because no camera looks at the Malaysian side (ml_plan 12).

Every number marked (P) is a starting value chosen by the Phase 7 contract, a
convention and not a finding.

Rules: FR-1 to FR-9 and FR-14 of the Phase 7 contract.
"""

import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Final

BUCKET_SECONDS: Final[int] = 300  # = dataset_rules.BUCKET_SECONDS
HORIZON_MINUTES: Final[tuple[int, ...]] = (0, 30, 60, 120)  # = vocab.HORIZON_MINUTES
HORIZON_STEPS: Final[tuple[int, ...]] = (0, 6, 12, 24)  # = dataset_rules.HORIZON_STEPS
STEPS_FOR_MINUTES: Final[Mapping[int, int]] = MappingProxyType(
    {minutes: minutes // 5 for minutes in HORIZON_MINUTES}
)
DECIDING_HORIZON_MINUTES: Final[tuple[int, ...]] = (30, 60, 120)
CLASS_NAMES: Final[tuple[str, ...]] = ("LOW", "MODERATE", "HIGH", "SEVERE")  # = vocab
# FORECASTER_TYPES is ALSO the "simpler first" order of the tie rule (ml_plan 10).
FORECASTER_TYPES: Final[tuple[str, ...]] = ("historical_average", "random_forest", "lstm")
FRAMEWORK_FOR_TYPE: Final[Mapping[str, str]] = MappingProxyType(
    {"historical_average": "none", "random_forest": "sklearn", "lstm": "pytorch"}
)
BASELINE_NAME: Final[str] = "persistence"  # never a model_type
REPORT_MODELS: Final[tuple[str, ...]] = (
    "persistence",
    "historical_average",
    "random_forest",
    "lstm",
)
TIE_TOLERANCE: Final[float] = 0.005  # (P) half a percentage point of macro-F1
# A float allowance, not a tuning value: 0.610 - 0.605 is 0.0050000000000000044
# in floating point, and a difference of exactly 0.005 must still be a tie.
TIE_EPSILON: Final[float] = 1e-9
CLASS_ONLY_PREFIX: Final[str] = "class only"  # = confidence.CLASS_ONLY_PREFIX (API-safe copy)
MAX_WAIT_MINUTES: Final[float] = 600.0  # = confidence.MAX_WAIT_MINUTES (API-safe copy)
CAMERA_CHECKPOINTS: Final[tuple[str, ...]] = ("WOODLANDS", "TUAS")
PAIRED_SOURCE: Final[Mapping[str, str]] = MappingProxyType(
    {"JB_CIQ": "WOODLANDS", "SECOND_LINK": "TUAS"}
)
PAIRED_METHOD: Final[str] = "paired_estimate"
LITTLES_LAW_TYPE: Final[str] = "littles_law"
# The training_data_source a model version must have in each database mode.
# The test database stamps "real" (settings.data_source_stamp), so a made-up
# artifact is kept out of the other databases by its database NAME (REG-4).
REQUIRED_TRAINING_DATA_SOURCE: Final[Mapping[str, str]] = MappingProxyType(
    {"real": "real", "test": "real", "demo": "synthetic"}
)
PIPELINE_TEST_NOTICES: Final[Mapping[str, str]] = MappingProxyType(
    {
        # Equals app.dataset.build.DEMO_NOTICE (a test compares).
        "demo": "PIPELINE TEST ON SYNTHETIC DATA - not a result",
        "test": "PIPELINE TEST ON MADE-UP DATA - not a result",
    }
)
# 3 to 64 characters: lower-case letters, digits, "." and "-", starting with a
# letter or a digit. The same rule as the detector versions of Phase 5.
VERSION_PATTERN: Final[re.Pattern[str]] = re.compile(r"[a-z0-9][a-z0-9.-]{2,63}")

# The four checkpoint codes and two directions (equal to
# dataset_rules.LOCATION_CODES and DIRECTIONS; repeated here because that
# module is banned in the API).
_LOCATION_CODES: Final[tuple[str, ...]] = ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
_DIRECTIONS: Final[tuple[str, ...]] = ("SG_TO_MY", "MY_TO_SG")
_EPOCH: Final[datetime] = datetime(1970, 1, 1, tzinfo=UTC)
_VERSION_SUFFIX_FORMAT: Final[str] = "%Y%m%dt%H%M%S"


def _require_aware(value: datetime, name: str) -> None:
    """Raise ValueError when the datetime has no time zone."""
    if not isinstance(value, datetime):
        raise ValueError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


def on_bucket_boundary(at: datetime) -> bool:
    """True when this aware moment is the start of a 5-minute bucket.

    A bucket starts at a whole multiple of 300 seconds since 1970-01-01 00:00
    UTC, with no microseconds. ValueError for a naive datetime.
    """
    _require_aware(at, "at")
    elapsed = at - _EPOCH
    seconds = elapsed.days * 86_400 + elapsed.seconds
    return elapsed.microseconds == 0 and seconds % BUCKET_SECONDS == 0


def class_index(name: str) -> int:
    """The index 0 to 3 of a class name (LOW, MODERATE, HIGH, SEVERE)."""
    if name not in CLASS_NAMES:
        raise ValueError("class name must be one of LOW, MODERATE, HIGH, SEVERE")
    return CLASS_NAMES.index(name)


def class_name(index: int) -> str:
    """The class name of an index 0 to 3."""
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index <= 3:
        raise ValueError("class index must be a whole number from 0 to 3")
    return CLASS_NAMES[index]


def pair_key(location_code: str, direction: str) -> str:
    """The text form of a checkpoint and direction, for example "WOODLANDS/SG_TO_MY" (CV7-4)."""
    if location_code not in _LOCATION_CODES:
        raise ValueError("location_code must be WOODLANDS, TUAS, JB_CIQ or SECOND_LINK")
    if direction not in _DIRECTIONS:
        raise ValueError("direction must be SG_TO_MY or MY_TO_SG")
    return f"{location_code}/{direction}"


def split_pair_key(key: str) -> tuple[str, str]:
    """The checkpoint code and direction of a pair key; ValueError for a bad key."""
    if not isinstance(key, str) or key.count("/") != 1:
        raise ValueError("a pair key has the form <location_code>/<direction>")
    location_code, direction = key.split("/")
    # pair_key checks both parts with the same messages.
    pair_key(location_code, direction)
    return location_code, direction


def target_time(anchor: datetime, horizon_minutes: int) -> datetime:
    """The target time of a horizon: anchor + horizon (FR-2).

    The anchor is the start of the latest input bucket (database_design 4.6).
    It must be aware and on a bucket boundary; the horizon must be 0, 30, 60
    or 120 minutes.
    """
    _require_aware(anchor, "anchor")
    if not on_bucket_boundary(anchor):
        raise ValueError("anchor must be the start of a 5-minute bucket")
    if isinstance(horizon_minutes, bool) or horizon_minutes not in HORIZON_MINUTES:
        raise ValueError("horizon_minutes must be 0, 30, 60 or 120")
    return anchor + timedelta(minutes=horizon_minutes)


def deciding_metric(f1_by_horizon: Mapping[int, float | None]) -> float | None:
    """The mean macro-F1 at +30, +60 and +120 minutes (FR-3).

    None when any of the three is missing or None. Other keys (+0 included)
    are ignored: +0 is an observation, not forecasting skill.
    """
    values: list[float] = []
    for minutes in DECIDING_HORIZON_MINUTES:
        value = f1_by_horizon.get(minutes)
        if value is None:
            return None
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("a macro-F1 value must be a finite number or None")
        values.append(number)
    return sum(values) / len(values)


def choose_winner(scores: Mapping[str, float | None]) -> str:
    """The forecaster type that wins on the deciding metric, with the tie rule (FR-4).

    The best score wins, but a SIMPLER type (earlier in FORECASTER_TYPES)
    whose score is within TIE_TOLERANCE of the best wins instead. This one
    inequality, best - score <= TIE_TOLERANCE + TIE_EPSILON on the unrounded
    floats, is the tie rule. A type with the score None cannot win.
    """
    for name in scores:
        if name == BASELINE_NAME:
            raise ValueError("persistence is a reported baseline and cannot be chosen")
        if name not in FORECASTER_TYPES:
            raise ValueError("a candidate must be one of historical_average, random_forest or lstm")
    usable: dict[str, float] = {}
    for name, value in scores.items():
        if value is None:
            continue
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("a deciding metric must be a finite number or None")
        usable[name] = number
    if not usable:
        raise ValueError("no candidate has a deciding metric")
    best = max(usable.values())
    for name in FORECASTER_TYPES:
        if name in usable and best - usable[name] <= TIE_TOLERANCE + TIE_EPSILON:
            return name
    # Unreachable: the best score itself always passes the inequality.
    raise ValueError("no candidate has a deciding metric")


def method_for(location_code: str, model_type: str) -> str:
    """The prediction_results.method of a row (FR-5, the paired-estimate rule of ml_plan 12).

    JB_CIQ and SECOND_LINK have no camera: their rows are always
    "paired_estimate" (from a forecaster version, or a future Stage 1
    paired_estimate version). WOODLANDS and TUAS rows carry the model type
    itself and are never a paired estimate. No Little's Law or detector row is
    ever stored for a Malaysian checkpoint.
    """
    if location_code in PAIRED_SOURCE:
        if model_type in FORECASTER_TYPES or model_type == PAIRED_METHOD:
            return PAIRED_METHOD
        raise ValueError(
            "a JB_CIQ or SECOND_LINK row comes from a forecaster or a paired_estimate version only"
        )
    if location_code in CAMERA_CHECKPOINTS:
        if model_type in FORECASTER_TYPES or model_type == LITTLES_LAW_TYPE:
            return model_type
        raise ValueError(
            "a WOODLANDS or TUAS row comes from a forecaster or a littles_law version only"
        )
    raise ValueError("location_code must be WOODLANDS, TUAS, JB_CIQ or SECOND_LINK")


def notice_for(database_mode: str) -> str | None:
    """The pipeline-test notice of a database mode (FR-9); None in real mode."""
    if database_mode == "real":
        return None
    if database_mode in PIPELINE_TEST_NOTICES:
        return PIPELINE_TEST_NOTICES[database_mode]
    raise ValueError("database_mode must be real, test or demo")


def make_version(dataset_name: str, trained_at: datetime) -> str:
    """The version string of one training run (FR-7).

    The dataset name with "_" written as "-", then "-r" and the UTC training
    time, for example "sept-nov-v1-r20261129t101500". The three forecasters of
    one run share it. The suffix has 17 characters and a version at most 64,
    so a dataset name of more than 47 characters is refused.
    """
    _require_aware(trained_at, "trained_at")
    if not isinstance(dataset_name, str):
        raise ValueError("dataset_name must be text")
    version = (
        dataset_name.replace("_", "-")
        + "-r"
        + trained_at.astimezone(UTC).strftime(_VERSION_SUFFIX_FORMAT)
    )
    if VERSION_PATTERN.fullmatch(version) is None:
        raise ValueError(
            f"a dataset name of {len(dataset_name)} characters does not give a valid version: "
            "the name must have 1 to 47 lower-case letters, digits, '_', '-' or '.', "
            "starting with a letter or a digit"
        )
    return version


def type_and_version(text: str) -> tuple[str, str]:
    """Split "lstm/<version>" into ("lstm", "<version>") (FR-8). The type is not checked here."""
    if not isinstance(text, str) or text.count("/") != 1:
        raise ValueError("expected the form <model_type>/<version> with exactly one '/'")
    model_type, version = text.split("/")
    if not model_type or not version:
        raise ValueError("expected the form <model_type>/<version> with both parts given")
    return model_type, version
