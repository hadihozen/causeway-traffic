"""One forecast cycle of the worker: read, predict, check, write in ONE transaction (12.3 to 12.6).

A cycle forecasts from ONE anchor: the start of the latest finished 5-minute
bucket. It never forecasts after the fact for a missed period, so frames
stored late by the image back-fill never cause a forecast for the past.

Steps, all in one session (CYC-2):
1. A cycle of this anchor was written already -> "already_done".
2. The registry is refreshed. No serving row -> "no_serving_version", no row
   (no serving version, no forecast row).
3. The live tables of the modelled pairs are read. No pair has a row in the
   anchor bucket -> "no_new_frames". Some pair's anchor bucket is not complete
   yet and the deadline (bucket end + 2 x FORECAST_SETTLE_SECONDS) has not
   passed -> "waiting_for_frames". Nothing is written in these cases.
4. For every camera pair (WOODLANDS, TUAS) exactly ONE row per horizon
   (0, 30, 60, 120 minutes) from ONE source (CYC-5):
   (a) the serving model, when its artifact is loaded and the inputs pass the
       gap rule; (b) otherwise the historical average as a FALLBACK, capped
       LOW; (c) otherwise four UNAVAILABLE rows that say why.
5. JB_CIQ and SECOND_LINK get a "paired estimate": the class of the Singapore
   checkpoint at the other end of the same crossing, never a waiting time,
   never HIGH (ml_plan 12, Stage 0).
6. A Little's Law row only with an active littles_law version and a recent
   field count (none exists today, so none is written).
7. Every row is checked by the repository, then written in one INSERT and
   one commit.

Where a confidence level comes from: the calibrated class set (or the wait
interval when a waiting time is shown) measured on the calibration block,
then the caps of CYC-9, which can only lower it. A row without a waiting time
says "class only". A row of a synthetic model is always UNAVAILABLE. Every row
names the model version that really produced it. Rules: CYC-1 to CYC-13,
PAIR-1 to PAIR-5, LL7-1 to LL7-3.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal

import psycopg.errors
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.dataset import reads
from app.forecasting import features
from app.forecasting.predictors import HorizonOutput, WindowInput
from app.ml import confidence, dataset_rules, forecast_rules, label_policy, littles_law
from app.ml.forecast_rules import CLASS_NAMES, HORIZON_MINUTES, PAIRED_SOURCE
from app.repositories import locations as locations_repo
from app.repositories import prediction_results as predictions_repo
from app.repositories import throughput_observations as throughput_repo
from app.repositories.prediction_results import PredictionRowValues
from app.services.http_client import SessionFactory
from app.serving import live_inputs
from app.serving.live_inputs import ANCHOR_ROW, LIVE_PAST_BUCKETS, PairLiveTable
from app.serving.registry import LittlesLawVersion, ModelRegistry, RegistryState, UsableVersion

CycleOutcome = Literal[
    "written", "already_done", "no_serving_version", "no_new_frames", "waiting_for_frames"
]

# (P) CYC-1: a cycle forecasts only from an anchor at most 60 minutes old, so
# every stored target_time lies within [generated_at - 60 min, + 120 min).
MAX_ANCHOR_AGE: Final[timedelta] = timedelta(minutes=60)
UNIQUE_CYCLE_CONSTRAINT: Final[str] = "uq_prediction_results_cycle_horizon_version"
HISTORICAL_AVERAGE_TYPE: Final[str] = "historical_average"
SYNTHETIC: Final[str] = "synthetic"
WAIT_TRAVEL_MODE: Final[str] = label_policy.WAIT_TRAVEL_MODE  # stored waits refer to cars

OBSERVED_PART: Final[str] = "observed class of the latest bucket (an observation, not a forecast)"
NO_ANSWER_PART: Final[str] = "no usable forecast: the model has no answer for this target time"
CROSSED_PART: Final[str] = "interval bounds crossed: not shown"
UNBOUNDED_PART: Final[str] = "no calibrated wait interval: too few calibration labels"
PATTERN_CAP_PART: Final[str] = "capped LOW: historical pattern answer (ml_plan 9)"
COVERAGE_CAP_PART: Final[str] = (
    "capped LOW: test coverage further than two standard errors from 80%"
)
STALE_CAP_PART: Final[str] = "capped LOW: latest frame older than 15 minutes"
SATURATED_CAP_PART: Final[str] = "capped MEDIUM: saturated input"
DETECTOR_DIFF_PART: Final[str] = (
    "capped LOW: the active detector's detection settings differ from those of the training data"
)
NO_DETECTOR_PART: Final[str] = "capped LOW: no active detector"
SYNTHETIC_PART: Final[str] = "UNAVAILABLE: model trained on synthetic data (demonstration)"
NO_LOADABLE_NOTE: Final[str] = "no loadable forecaster"
DETECTOR_DIFF_NOTE: Final[str] = (
    "the active detector's detection settings differ from the training data; its rows are "
    "not used as model inputs"
)
NO_DETECTOR_NOTE: Final[str] = "no active detector: no new detection rows are made"
REASON_NOT_LOADABLE: Final[str] = "serving_not_loadable"

_BUCKET: Final[timedelta] = timedelta(seconds=forecast_rules.BUCKET_SECONDS)
_ONE_MICROSECOND: Final[timedelta] = timedelta(microseconds=1)
_CAMERA_FOR_PAIRED: Final[Mapping[str, str]] = {
    source: paired for paired, source in PAIRED_SOURCE.items()
}


@dataclass(frozen=True)
class CycleResult:
    """What one cycle did."""

    anchor: datetime
    generated_at: datetime
    outcome: CycleOutcome
    rows_written: int
    serving: str | None  # "type/version" of the serving model used
    fallback_pairs: tuple[str, ...]  # pair keys answered by the historical average fallback
    unavailable_pairs: tuple[str, ...]  # pair keys with UNAVAILABLE rows
    littles_law_rows: int
    notes: tuple[str, ...]


@dataclass(frozen=True)
class _Source:
    """Which version answers one camera pair (CYC-5)."""

    kind: Literal["serving", "fallback", "unavailable"]
    usable: UsableVersion
    reason: str | None


def _require_aware(value: datetime, name: str) -> None:
    """ValueError for a naive datetime."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


def _check_times(now: datetime, anchor: datetime) -> None:
    """CYC-1: aware times, an anchor on a bucket boundary that ended and is at most 60 min old."""
    _require_aware(now, "now")
    _require_aware(anchor, "anchor")
    if not forecast_rules.on_bucket_boundary(anchor):
        raise ValueError("anchor must be the start of a 5-minute bucket")
    if anchor + _BUCKET > now:
        raise ValueError("the anchor bucket has not ended yet")
    if now - anchor > MAX_ANCHOR_AGE:
        raise ValueError("the anchor is more than 60 minutes old; no forecast is made for the past")


def _mapping(value: Any) -> Mapping[str, Any]:
    """A JSON value as a mapping ({} when it is not an object)."""
    return value if isinstance(value, Mapping) else {}


def _plain(value: Any) -> Any:
    """A JSON value with every mapping as a dict and every tuple as a list."""
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _argmax(probabilities: Sequence[float]) -> int:
    """The index of the largest probability; a tie goes to the LOWER index (CYC-7)."""
    best = 0
    for index in range(1, len(probabilities)):
        if probabilities[index] > probabilities[best]:
            best = index
    return best


def _cap_flag(value: Any) -> bool:
    """A stored coverage-cap flag; anything but false (no evidence) caps (CONF-7)."""
    return value is not False


def _result(
    *,
    anchor: datetime,
    now: datetime,
    outcome: CycleOutcome,
    notes: Sequence[str],
    rows_written: int = 0,
    serving: str | None = None,
    fallback_pairs: Sequence[str] = (),
    unavailable_pairs: Sequence[str] = (),
    littles_law_rows: int = 0,
) -> CycleResult:
    """A CycleResult with the given values."""
    return CycleResult(
        anchor=anchor,
        generated_at=now,
        outcome=outcome,
        rows_written=rows_written,
        serving=serving,
        fallback_pairs=tuple(fallback_pairs),
        unavailable_pairs=tuple(unavailable_pairs),
        littles_law_rows=littles_law_rows,
        notes=tuple(notes),
    )


# ---------------------------------------------------------------------
# The rows of one camera pair (CYC-5 to CYC-11)
# ---------------------------------------------------------------------
def _shared_caps(
    *,
    source: _Source,
    table: PairLiveTable,
    state: RegistryState,
    now: datetime,
) -> list[tuple[str, str]]:
    """The caps that apply to every row of the pair, except the coverage and pattern caps."""
    usable = source.usable
    caps: list[tuple[str, str]] = []
    if source.kind == "fallback":
        caps.append(("LOW", f"capped LOW: historical average used as fallback ({source.reason})"))
    if usable.is_previous_version:
        caps.append(
            (
                "LOW",
                f"capped LOW: version {usable.failed_version} could not be loaded; "
                f"{usable.model_type}/{usable.version} still in use",
            )
        )
    latest = table.latest_observed_at
    if latest is None or (now - latest).total_seconds() > confidence.STALE_FRAME_SECONDS:
        caps.append(("LOW", STALE_CAP_PART))
    if table.latest_complete_saturated:
        caps.append(("MEDIUM", SATURATED_CAP_PART))
    artifact = usable.artifact
    detection = None if artifact is None else artifact.metadata.detection
    if detection is not None:
        active = state.active_detector_detection
        if active is None:
            caps.append(("LOW", NO_DETECTOR_PART))
        elif reads.canonical_detection(_plain(active)) != reads.canonical_detection(
            _plain(detection)
        ):
            caps.append(("LOW", DETECTOR_DIFF_PART))
    return caps


def _unavailable_rows(
    *,
    pair: tuple[str, str],
    location_id: int,
    table: PairLiveTable,
    source: _Source,
    now: datetime,
    anchor: datetime,
) -> list[PredictionRowValues]:
    """Four UNAVAILABLE rows that reference the serving row (CYC-5 c)."""
    usable = source.usable
    parts = [f"no usable forecast: {source.reason}"]
    if usable.training_data_source == SYNTHETIC:
        parts.append(SYNTHETIC_PART)
    basis = confidence.basis_text(parts, class_only=True)
    return [
        PredictionRowValues(
            location_id=location_id,
            direction=pair[1],
            generated_at=now,
            target_time=forecast_rules.target_time(anchor, minutes),
            horizon_minutes=minutes,
            predicted_wait_minutes=None,
            wait_lower_minutes=None,
            wait_upper_minutes=None,
            congestion_level=None,
            trend=None,
            confidence_level="UNAVAILABLE",
            confidence_basis=basis,
            method=forecast_rules.method_for(pair[0], usable.model_type),
            model_version_id=usable.version_id,
            input_traffic_record_id=table.latest_record_id,
            data_source=usable.training_data_source,
        )
        for minutes in HORIZON_MINUTES
    ]


def _forecast_rows(
    *,
    pair: tuple[str, str],
    location_id: int,
    table: PairLiveTable,
    source: _Source,
    state: RegistryState,
    now: datetime,
    anchor: datetime,
) -> list[PredictionRowValues]:
    """Four rows of one camera pair from the serving model or the fallback (CYC-6 to CYC-11)."""
    usable = source.usable
    artifact = usable.artifact
    if artifact is None:  # the caller never passes this; kept as a clear error
        raise ValueError("a forecast source needs a loaded artifact")
    key = forecast_rules.pair_key(*pair)
    window: WindowInput = features.window_inputs(
        table.table, [ANCHOR_ROW], scaler=artifact.scaler, pair=pair
    )[0]
    outputs: tuple[HorizonOutput, ...] = tuple(artifact.predictor.predict([window])[0])
    if len(outputs) != len(HORIZON_MINUTES):
        raise ValueError("the predictor must give one output per horizon")
    calibration = artifact.calibration
    synthetic = usable.training_data_source == SYNTHETIC
    pattern_answer = source.kind == "serving" and usable.model_type == HISTORICAL_AVERAGE_TYPE

    policy = _mapping(usable.metrics.get("label_policy"))
    wait_pairs = {str(item) for item in (policy.get("wait_enabled_pairs") or [])}
    bands = _mapping(policy.get("bands_passed")).get(key) or []
    pair_bands = {int(item) for item in bands}
    coverage = _mapping(usable.metrics.get("coverage_caps"))
    class_caps = _mapping(coverage.get("classes"))
    wait_caps = _mapping(_mapping(coverage.get("waits")).get(key))
    shared = _shared_caps(source=source, table=table, state=state, now=now)
    method = forecast_rules.method_for(pair[0], usable.model_type)

    rows: list[PredictionRowValues] = []
    zero_median: float | None = None
    zero_probabilities: tuple[float, ...] | None = None
    for index, minutes in enumerate(HORIZON_MINUTES):
        output = outputs[index]
        probabilities = output.probabilities
        parts: list[str] = []
        observed = minutes == 0 and window.observed_class >= 0
        level_name: str | None = None
        base: str | None = None
        if observed:
            # CYC-6: the class of the latest complete bucket is an observation.
            level_name = CLASS_NAMES[window.observed_class]
            base = "HIGH"
            parts.append(OBSERVED_PART)
        elif probabilities is not None:
            entry = calibration.class_entry(key, minutes)
            class_set = confidence.class_set(probabilities, entry.qhat)
            span = confidence.class_span(class_set)
            level_name = CLASS_NAMES[_argmax(probabilities)]
            base = confidence.level_from_span(span)
            pooled = ", pooled" if entry.pooled else ""
            parts.append(
                f"calibrated class set spans {span} class(es) (calibration n={entry.n}{pooled})"
            )
        else:
            parts.append(NO_ANSWER_PART)

        # CYC-8: a waiting time only behind the label-policy gate of the version used.
        caps: list[tuple[str, str]] = []
        median: float | None = None
        lower: float | None = None
        upper: float | None = None
        hour = window.target_local_hours[index]
        offset = calibration.wait_offset(key, minutes)
        if (
            key in wait_pairs
            and label_policy.hour_band(int(hour)) in pair_bands
            and output.wait is not None
            and offset is not None
            and output.wait[1] is not None
            and math.isfinite(float(output.wait[1]))
        ):
            lower_raw, centre, upper_raw = output.wait
            try:
                interval = confidence.wait_interval(
                    form=calibration.wait_form,
                    median=float(centre),
                    lower_raw=lower_raw,
                    upper_raw=upper_raw,
                    q=offset[0],
                )
            except ValueError:
                interval = None
            if interval is not None:
                median = float(centre)
                if interval.crossed:
                    caps.append(("LOW", CROSSED_PART))
                elif interval.unbounded:
                    caps.append(("LOW", UNBOUNDED_PART))
                elif interval.lower is not None and interval.upper is not None:
                    lower, upper = interval.lower, interval.upper
                    span = confidence.wait_span(lower, upper, calibration.wait_class_minutes(key))
                    # The level describes the wait when one is shown (ml_plan 11).
                    base = confidence.level_from_span(span)
                    parts.append(
                        f"calibrated wait interval spans {span} wait class(es) "
                        f"(calibration n={offset[1]})"
                    )
                if base is None:
                    base = "LOW"
        predicted = confidence.wait_decimal(median)
        lower_value = None if predicted is None else confidence.wait_decimal(lower)
        upper_value = None if predicted is None else confidence.wait_decimal(upper)
        if lower_value is None or upper_value is None:
            lower_value = upper_value = None

        # CYC-9: the caps, each with its basis part.
        if level_name is None and predicted is None:
            level = "UNAVAILABLE"
        else:
            if pattern_answer and not observed:
                caps.append(("LOW", PATTERN_CAP_PART))
            # The coverage cap is never applied to an observed +0 row (CYC-9 table).
            if observed:
                pass
            elif predicted is not None:
                if _cap_flag(wait_caps.get(str(minutes))):
                    caps.append(("LOW", COVERAGE_CAP_PART))
            elif _cap_flag(class_caps.get(str(minutes))):
                caps.append(("LOW", COVERAGE_CAP_PART))
            caps.extend(shared)
            level = base if base is not None else "LOW"
            for cap, part in caps:
                level = confidence.lowest(level, cap)
                parts.append(part)
        if synthetic:
            level = "UNAVAILABLE"
            parts.append(SYNTHETIC_PART)

        # CYC-10: the trend.
        trend: str | None = None
        if minutes != 0 and level_name is not None and probabilities is not None:
            dead_band = calibration.validation_mae(key, minutes)
            if median is not None and zero_median is not None and dead_band is not None:
                trend = confidence.wait_trend(median, zero_median, dead_band)
            else:
                if window.observed_class >= 0:
                    current: int | None = window.observed_class
                elif zero_probabilities is not None:
                    current = _argmax(zero_probabilities)
                else:
                    current = None
                if current is not None:
                    trend = confidence.class_trend(probabilities, current)
        if minutes == 0:
            zero_median = median if predicted is not None else None
            zero_probabilities = None if probabilities is None else tuple(probabilities)

        rows.append(
            PredictionRowValues(
                location_id=location_id,
                direction=pair[1],
                generated_at=now,
                target_time=forecast_rules.target_time(anchor, minutes),
                horizon_minutes=minutes,
                predicted_wait_minutes=predicted,
                wait_lower_minutes=lower_value,
                wait_upper_minutes=upper_value,
                congestion_level=level_name,
                trend=trend,
                confidence_level=level,
                confidence_basis=confidence.basis_text(parts, class_only=predicted is None),
                method=method,
                model_version_id=usable.version_id,
                input_traffic_record_id=table.latest_record_id,
                data_source=usable.training_data_source,
            )
        )
    return rows


def _paired_rows(
    camera_rows: Sequence[PredictionRowValues],
    *,
    paired_code: str,
    source_code: str,
    location_id: int,
    model_type: str,
) -> list[PredictionRowValues]:
    """The Stage 0 paired estimate of a Malaysian checkpoint (PAIR-1, PAIR-2)."""
    method = forecast_rules.method_for(paired_code, model_type)
    rows: list[PredictionRowValues] = []
    for row in camera_rows:
        parts = [
            f"paired estimate: class copied from {source_code} in the same direction "
            f"(no camera at {paired_code})",
            "capped LOW",
        ]
        if row.data_source == SYNTHETIC:
            parts.append(SYNTHETIC_PART)
        level = confidence.lowest(row.confidence_level, "LOW")
        if row.congestion_level is None:
            level = "UNAVAILABLE"  # no class to copy: nothing is shown
        rows.append(
            PredictionRowValues(
                location_id=location_id,
                direction=row.direction,
                generated_at=row.generated_at,
                target_time=row.target_time,
                horizon_minutes=row.horizon_minutes,
                predicted_wait_minutes=None,
                wait_lower_minutes=None,
                wait_upper_minutes=None,
                congestion_level=row.congestion_level,
                trend=row.trend,
                confidence_level=level,
                confidence_basis=confidence.basis_text(parts, class_only=True),
                method=method,
                model_version_id=row.model_version_id,
                input_traffic_record_id=row.input_traffic_record_id,
                data_source=row.data_source,
            )
        )
    return rows


# ---------------------------------------------------------------------
# Little's Law (LL7-1 to LL7-3)
# ---------------------------------------------------------------------
def _queue_samples(table: PairLiveTable) -> list[littles_law.QueueSample]:
    """QueueSample of every COMPLETE past row of the live table."""
    frame = table.table
    samples: list[littles_law.QueueSample] = []
    for position in range(LIVE_PAST_BUCKETS):
        if float(frame["is_missing"].iloc[position]) != 0.0:
            continue
        cars = float(frame["car_count"].iloc[position])
        if not math.isfinite(cars):
            continue
        saturated = float(frame["any_saturated"].iloc[position])
        start = datetime.strptime(str(frame["bucket_start"].iloc[position]), "%Y-%m-%dT%H:%M:%SZ")
        samples.append(
            littles_law.QueueSample(
                bucket_start=start.replace(tzinfo=UTC),
                vehicles=int(cars),
                any_saturated=saturated == 1.0,
            )
        )
    return samples


def _littles_law_row(
    session: Session,
    *,
    pair: tuple[str, str],
    location_id: int,
    table: PairLiveTable,
    version: LittlesLawVersion,
    settings: Settings,
    now: datetime,
    anchor: datetime,
    cutoff: datetime,
) -> PredictionRowValues | None:
    """The Little's Law row of one camera pair at horizon 0, or None when unavailable."""
    at = anchor + _BUCKET
    stored = throughput_repo.counts_ended_between(
        session,
        ended_from=at - timedelta(minutes=version.recency_minutes),
        ended_to=at + _ONE_MICROSECOND,
        created_before=cutoff,
    )
    counts = [
        littles_law.ThroughputCount(
            observed_at=count.observed_at,
            period_seconds=int(count.period_seconds),
            vehicles_counted=int(count.vehicles_counted),
            travel_mode=str(count.travel_mode),
        )
        for count in stored
        if count.location_code == pair[0] and count.direction == pair[1]
    ]
    estimate = littles_law.estimate(
        at=at,
        travel_mode=WAIT_TRAVEL_MODE,
        counts=counts,
        samples=_queue_samples(table),
        has_camera_coverage=True,
        demo_mode=settings.demo_mode,
        recency_minutes=version.recency_minutes,
        min_period_seconds=version.min_period_seconds,
        queue_window_minutes=version.queue_window_minutes,
        max_change_fraction=version.max_change_fraction,
        k=version.k,
    )
    if not estimate.available or estimate.count_ended_at is None:
        return None
    calibrated = estimate.basis == littles_law.BASIS_CALIBRATED
    minutes = estimate.calibrated_wait_minutes if calibrated else estimate.wait_minutes
    predicted = confidence.wait_decimal(minutes)
    if predicted is None:
        return None
    kind = "calibrated estimate" if calibrated else "visible-stretch estimate"
    ended = estimate.count_ended_at.astimezone(UTC).strftime("%H:%M")
    parts = [
        f"Little's Law {kind} from a field count ending {ended} UTC",
        "not a measured waiting time",
    ]
    synthetic = version.training_data_source == SYNTHETIC
    if synthetic:
        parts.append(SYNTHETIC_PART)
    return PredictionRowValues(
        location_id=location_id,
        direction=pair[1],
        generated_at=now,
        target_time=anchor,
        horizon_minutes=0,
        predicted_wait_minutes=predicted,
        wait_lower_minutes=None,
        wait_upper_minutes=None,
        congestion_level=None,
        trend=None,
        confidence_level="UNAVAILABLE" if synthetic else "LOW",
        confidence_basis=confidence.basis_text(parts, class_only=False),
        method=forecast_rules.method_for(pair[0], forecast_rules.LITTLES_LAW_TYPE),
        model_version_id=version.version_id,
        input_traffic_record_id=table.latest_record_id,
        data_source=version.training_data_source,
    )


def _is_cycle_duplicate(error: IntegrityError) -> bool:
    """True only for the unique key of one cycle, horizon and version (CYC-12)."""
    original = error.orig
    if not isinstance(original, psycopg.errors.UniqueViolation):
        return False
    diagnostics = getattr(original, "diag", None)
    return getattr(diagnostics, "constraint_name", None) == UNIQUE_CYCLE_CONSTRAINT


# ---------------------------------------------------------------------
# The cycle
# ---------------------------------------------------------------------
def run_forecast_cycle(
    session_factory: SessionFactory,
    *,
    registry: ModelRegistry,
    settings: Settings,
    now: datetime,
    anchor: datetime,
    live_reader: Callable[..., dict[tuple[str, str], PairLiveTable]] = (
        live_inputs.read_live_tables
    ),
) -> CycleResult:
    """Run one forecast cycle for this anchor; write every row in ONE transaction (CYC-12).

    ValueError for bad times (CYC-1). A database error or a refused row rolls
    back and is raised again; the job logs it.
    """
    _check_times(now, anchor)
    with session_factory() as session:
        if predictions_repo.cycle_exists(session, anchor=anchor):
            return _result(anchor=anchor, now=now, outcome="already_done", notes=())
        state = registry.refresh(session)
        notes = list(state.notes)
        if state.serving is None:
            return _result(anchor=anchor, now=now, outcome="no_serving_version", notes=notes)

        serving = state.serving
        serving_artifact = serving.artifact
        historical = state.historical_average
        fallback_artifact = None if historical is None else historical.artifact
        if serving.load_error is not None:
            notes.append(f"{serving.failed_version} could not be loaded: {serving.load_error}")
        base = serving_artifact if serving_artifact is not None else fallback_artifact
        if base is None:
            notes.append(NO_LOADABLE_NOTE)
            return _result(anchor=anchor, now=now, outcome="no_serving_version", notes=notes)

        pairs = tuple(base.metadata.pairs)
        modelled = set(pairs)
        for code in forecast_rules.CAMERA_CHECKPOINTS:
            for direction in dataset_rules.DIRECTIONS:
                if (code, direction) not in modelled:
                    notes.append(
                        f"{code}/{direction} is not modelled (no class thresholds in the "
                        "training data); no row for it or for its paired checkpoint"
                    )

        tables = live_reader(
            session, anchor=anchor, now=now, settings=settings, artifact=base, pairs=pairs
        )
        # The detector state is named in the notes, so the job can log it (CYC-9 caps).
        if base.metadata.detection is not None:
            active = state.active_detector_detection
            if active is None:
                notes.append(NO_DETECTOR_NOTE)
            elif reads.canonical_detection(_plain(active)) != reads.canonical_detection(
                _plain(base.metadata.detection)
            ):
                notes.append(DETECTOR_DIFF_NOTE)
        if not any(tables[pair].anchor_has_rows for pair in pairs):
            return _result(anchor=anchor, now=now, outcome="no_new_frames", notes=notes)
        deadline = anchor + _BUCKET + timedelta(seconds=2 * settings.forecast_settle_seconds)
        if not all(tables[pair].anchor_complete for pair in pairs) and now < deadline:
            return _result(anchor=anchor, now=now, outcome="waiting_for_frames", notes=notes)

        location_ids = {
            str(location.code): int(location.id)
            for location, _paired in locations_repo.list_locations_with_pairs(session)
        }
        rows: list[PredictionRowValues] = []
        fallback_pairs: list[str] = []
        unavailable_pairs: list[str] = []
        littles_law_rows = 0
        cutoff: datetime | None = None
        for pair in pairs:
            key = forecast_rules.pair_key(*pair)
            table = tables[pair]
            serving_answers = serving_artifact is not None and (
                table.usable or serving.model_type == HISTORICAL_AVERAGE_TYPE
            )
            fallback_ready = (
                historical is not None
                and fallback_artifact is not None
                and pair in set(fallback_artifact.metadata.pairs)
            )
            if serving_answers:
                source = _Source(kind="serving", usable=serving, reason=None)
            elif fallback_ready and historical is not None:
                reason = REASON_NOT_LOADABLE if serving_artifact is None else table.reason
                source = _Source(kind="fallback", usable=historical, reason=reason)
                fallback_pairs.append(key)
            elif serving_artifact is not None:
                source = _Source(kind="unavailable", usable=serving, reason=table.reason)
            else:
                notes.append(f"{key}: no loadable forecaster for this pair; no row")
                continue

            location_id = location_ids[pair[0]]
            if source.kind == "unavailable":
                camera_rows = _unavailable_rows(
                    pair=pair,
                    location_id=location_id,
                    table=table,
                    source=source,
                    now=now,
                    anchor=anchor,
                )
            else:
                camera_rows = _forecast_rows(
                    pair=pair,
                    location_id=location_id,
                    table=table,
                    source=source,
                    state=state,
                    now=now,
                    anchor=anchor,
                )
            if any(row.confidence_level == "UNAVAILABLE" for row in camera_rows):
                unavailable_pairs.append(key)
            rows.extend(camera_rows)

            paired_code = _CAMERA_FOR_PAIRED.get(pair[0])
            if paired_code is not None and paired_code in location_ids:
                rows.extend(
                    _paired_rows(
                        camera_rows,
                        paired_code=paired_code,
                        source_code=pair[0],
                        location_id=location_ids[paired_code],
                        model_type=source.usable.model_type,
                    )
                )

            if state.littles_law is not None:
                if cutoff is None:
                    cutoff = reads.snapshot_time(session.connection())
                row = _littles_law_row(
                    session,
                    pair=pair,
                    location_id=location_id,
                    table=table,
                    version=state.littles_law,
                    settings=settings,
                    now=now,
                    anchor=anchor,
                    cutoff=cutoff,
                )
                if row is not None:
                    rows.append(row)
                    littles_law_rows += 1

        serving_name = (
            None if serving_artifact is None else f"{serving.model_type}/{serving.version}"
        )
        try:
            written = predictions_repo.insert_prediction_rows(session, rows)
            session.commit()
        except IntegrityError as error:
            session.rollback()
            if _is_cycle_duplicate(error):
                return _result(anchor=anchor, now=now, outcome="already_done", notes=notes)
            raise
        except BaseException:
            session.rollback()
            raise
    return _result(
        anchor=anchor,
        now=now,
        outcome="written",
        notes=notes,
        rows_written=written,
        serving=serving_name,
        fallback_pairs=fallback_pairs,
        unavailable_pairs=unavailable_pairs,
        littles_law_rows=littles_law_rows,
    )
