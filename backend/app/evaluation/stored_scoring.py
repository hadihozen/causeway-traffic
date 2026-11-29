"""The stored-forecast scorer of Phase 11 (contract section 2; docs/database_design.md section 7).

    python -m app.evaluation.stored_scoring --cutoff <UTC time> --output-dir <new folder>
        [--dataset ml/data/processed/sept_nov_v1] [--provenance-file <file>]

What it does, in plain words. The forecaster stores every forecast in
prediction_results. This tool looks back: for each stored forecast whose
target time has passed, it works out what was really observed in that
5-minute bucket and compares the two. It never writes to the database.

The matching rule (database_design section 7, "How a stored prediction is
scored later"): a prediction_results row is matched to what was observed by
location_id, direction and target_time (the start of a 5-minute bucket). The
observed level of that bucket is worked out from the stored traffic rows
with the references and thresholds of the row's OWN model_version_id. The
code follows the API's own level code (services.analytics._pair_analytics
and _bucket_level) exactly:

- the regions of a pair are the camera_regions rows that are confirmed AND
  active now; their keys are "<source_camera_id>/<region name>";
- one kept row per region and bucket comes from
  analytics_reads.region_bucket_rows (rule LV-7);
- a bucket whose region set is not exactly the expected set is
  "incomplete"; a bucket without any row is "no_rows"; nothing is filled in;
- otherwise read_levels.serving_level gives the level, with the
  like-training rule of services.analytics._row_like_training.

Persistence (the "nothing changes" baseline) is scored on exactly the same
rows: it forecasts the observed level of the anchor bucket (target_time minus
the horizon), or of the bucket 5 minutes before it when the anchor has no
level (forecasting.predictors.PersistencePredictor).

Which rows are scored: random_forest and historical_average rows (separate
tables, never pooled) and littles_law rows (a table of their own), at +30,
+60 and +120 minutes, whose target bucket has ended at the cutoff. +0 rows
are observations or nowcasts and are only counted; paired_estimate rows
(the Malaysian side) have no camera level and are only counted; synthetic
rows stop the run. Every loaded row ends in exactly one group (check C-2).

Checks written into the report: C-1 (stored +0 levels against the computed
level), C-2 (the counts add up), C-3 (database thresholds and references
against the artifact files), C-4 (traffic rows created after a forecast was
made), C-5 (traffic rows written after the cutoff for buckets before it) and
C-6 (targets forecast more than once; added in the Fix step of Phase 11).

The congestion score is a proxy from 0 to 100, never a waiting time. Every
waiting-time figure states its number of real labels.

Exit codes: 0 done, 1 error, 2 refused (nothing written), 3 the database did
not answer. Nothing is written before every check has passed; the files are
written atomically into a NEW folder.

This module is never imported by the API or the collector (check S-20).
"""

import argparse
import csv
import io
import itertools
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT, Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.dataset.build import write_bytes_atomically
from app.demo import provenance_check
from app.evaluation import readonly
from app.evaluation.readonly import iso
from app.forecasting import metrics
from app.forecasting.final_run import CONCLUSIVE_MINIMUM
from app.forecasting.predictors import PersistencePredictor, WindowInput
from app.ml import forecast_rules, ground_truth, read_levels
from app.ml.forecast_rules import CLASS_NAMES
from app.models import (
    CameraRegion,
    Location,
    ModelVersion,
    PredictionResult,
    TrafficImage,
    TrafficRecord,
    WaitObservation,
)
from app.repositories import analytics_reads, level_reads, traffic_reads
from app.repositories.analytics_reads import RegionBucketRow
from app.serving.cycle import OBSERVED_PART
from app.workers.startup import (
    EXIT_DATABASE_UNREACHABLE,
    EXIT_ERROR,
    EXIT_OK,
    StartupRefused,
    report_refusal,
)

logger = get_logger("app.evaluation.stored_scoring")

BUCKET: Final[timedelta] = timedelta(minutes=5)
SCORED_TABLES: Final[tuple[str, ...]] = ("random_forest", "historical_average", "littles_law")
SCORED_HORIZONS: Final[tuple[int, ...]] = (30, 60, 120)
CONFIDENCE_HORIZONS: Final[tuple[int, ...]] = (30, 60, 120)
CONFIDENCE_LEVELS: Final[tuple[str, ...]] = ("HIGH", "MEDIUM", "LOW", "UNAVAILABLE")
PAIRED_METHOD: Final[str] = "paired_estimate"
REAL: Final[str] = "real"
WAIT_SOURCES: Final[tuple[str, ...]] = ("field_timing", "user_report")
WAIT_MODE: Final[str] = "car"
ACCEPTED: Final[str] = "accepted"
DEFAULT_DATASET: Final[Path] = PROJECT_ROOT / "ml" / "data" / "processed" / "sept_nov_v1"
# The order of the exclusion reasons in the report.
LEVEL_REASONS: Final[tuple[str, ...]] = (
    "no_rows",
    "incomplete",
    "regions_changed",
    "rows_not_like_training",
    "no_thresholds",
    "thresholds_invalid",
)
OUTPUT_FILES: Final[tuple[str, ...]] = (
    "report.txt",
    "scores.csv",
    "per_class.csv",
    "confusion.csv",
    "excluded.csv",
    "excluded_buckets.csv",
    "confidence.csv",
    "labels.csv",
    "thresholds_used.json",
    "run.json",
)
WARNINGS: Final[tuple[str, ...]] = (
    "The live sample is short (section 1 gives its length and the Singapore days it "
    "covers). The figures are noisy.",
    "Forecasts are made every 5 minutes, so their target windows overlap. The rows are "
    "not independent, and n overstates how much evidence there is.",
    "A short live sample may leave classes out of the macro mean, so the live macro-F1 is "
    "not directly comparable with the final-run macro-F1 (test block 10 to 22 November).",
    "camera_regions has no updated_at column: a region change during the live window "
    "cannot be seen in the table. Check C-1 per pair is the only check of it.",
    "The congestion score is a proxy from 0 to 100, never a waiting time.",
)
WEEKDAY_NAMES: Final[tuple[str, ...]] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


# ---------------------------------------------------------------------
# Small data types
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class ForecastRow:
    """One loaded prediction_results row (data_source real)."""

    id: int
    location_id: int
    location_code: str
    direction: str
    generated_at: datetime
    target_time: datetime
    horizon_minutes: int
    congestion_level: str | None
    confidence_level: str
    confidence_basis: str
    method: str
    model_version_id: int
    predicted_wait_minutes: float | None

    @property
    def pair(self) -> str:
        """The pair as "<location code>/<direction>"."""
        return f"{self.location_code}/{self.direction}"

    @property
    def anchor(self) -> datetime:
        """The start of the latest input bucket: target_time minus the horizon."""
        return self.target_time - timedelta(minutes=self.horizon_minutes)


@dataclass(frozen=True)
class VersionContext:
    """The level rule of one model version and the facts it needs (as services.analytics)."""

    model_version_id: int
    model_type: str
    version: str
    artifact_path: str
    rule: read_levels.ServingLevelRule | None
    keys: list[read_levels.RegionKey]
    trained: dict[tuple[int, str], frozenset[str]]
    preferred: frozenset[int]


@dataclass(frozen=True)
class Observed:
    """The observed level of one bucket, or the reason why there is none."""

    level: str | None
    reason: str | None
    score: float | None


NO_ROWS: Final[Observed] = Observed(level=None, reason="no_rows", score=None)


@dataclass(frozen=True)
class MatchedRow:
    """One forecast with the level observed at its target, and the persistence answer."""

    table: str
    row: ForecastRow
    observed: str
    persistence: str
    persistence_visible: str | None  # persistence from rows created before generated_at
    late_rows: int  # check C-4: traffic rows of the buckets used, created after generated_at
    peak: bool


@dataclass(frozen=True)
class ExcludedBucket:
    """One target (or anchor) bucket that gave no level, with how many rows it excluded."""

    location_code: str
    direction: str
    model_version_id: int
    bucket_start: datetime
    reason: str
    rows: int


@dataclass
class LevelCheck:
    """Check C-1: stored +0 observation levels against the levels computed here."""

    per_pair: dict[str, dict[str, int]] = field(default_factory=dict)
    disagreements: list[tuple[int, str, str, str]] = field(default_factory=list)

    def add(self, pair: str, outcome: str) -> None:
        """Count one row: outcome is agree, disagree or no_level."""
        counts = self.per_pair.setdefault(pair, {"n": 0, "agree": 0, "disagree": 0, "no_level": 0})
        counts["n"] += 1
        counts[outcome] += 1

    def total(self) -> dict[str, int]:
        """The counts over every pair."""
        answer = {"n": 0, "agree": 0, "disagree": 0, "no_level": 0}
        for counts in self.per_pair.values():
            for name in answer:
                answer[name] += counts[name]
        return answer


@dataclass(frozen=True)
class WaitScore:
    """The waiting-time score of one table and horizon (0 labels gives no score)."""

    table: str
    horizon: int
    rows_with_wait: int
    rows_with_label: int
    metrics: metrics.WaitMetrics


@dataclass
class ScoringResult:
    """Everything the scorer found at one cutoff."""

    cutoff: datetime
    rows: list[ForecastRow]
    assignments: dict[int, tuple[str, str]]
    matched: list[MatchedRow]
    synthetic_rows: int
    excluded_buckets: list[ExcludedBucket]
    c1: LevelCheck
    c4_late_rows: int
    c4_rows_affected: int
    c5_rows: int
    waits: list[WaitScore]
    accepted_labels: int
    labels: list[tuple[str, str, str, int]]
    thresholds: dict[str, Any]
    versions: dict[int, VersionContext]
    peak_hours: dict[str, frozenset[int]]
    # model_version_id -> the horizons its coverage_caps.classes caps at LOW
    capped_horizons: dict[int, list[int]] = field(default_factory=dict)
    # check C-6: targets (location, direction, target time, horizon, method) scored more
    # than once, and the rows in them
    c6_duplicate_groups: int = 0
    c6_duplicate_rows: int = 0

    def group_counts(self) -> Counter[tuple[str, str]]:
        """How many rows ended in each (group, reason)."""
        return Counter(self.assignments.values())


@dataclass(frozen=True)
class ScoreEntry:
    """The class metrics of one table, horizon, scope, key and predictor."""

    table: str
    horizon: int
    scope: str  # all, pair, peak, off_peak, peak_pair, off_peak_pair, visible
    key: str  # "all" or a pair
    predictor: str  # model, persistence, persistence_visible, model_visible_rows
    model_version_ids: tuple[int, ...]
    metrics: metrics.ClassMetrics

    @property
    def classes_in_mean(self) -> tuple[str, ...]:
        """The classes whose F1 is defined, so they entered the macro mean."""
        return tuple(item.class_name for item in self.metrics.per_class if item.f1 is not None)

    @property
    def conclusive(self) -> bool:
        """n >= CONCLUSIVE_MINIMUM (30), as in the final run."""
        return self.metrics.n >= CONCLUSIVE_MINIMUM


@dataclass(frozen=True)
class ConfidenceRow:
    """Hits per confidence level (the confidence-level check, contract 2.7)."""

    table: str
    horizon: int
    pair: str
    confidence_level: str
    n: int
    hits: int

    @property
    def hit_rate(self) -> float | None:
        """hits / n, or None for n 0."""
        return None if self.n == 0 else self.hits / self.n


# ---------------------------------------------------------------------
# Times
# ---------------------------------------------------------------------
def floor_bucket(at: datetime) -> datetime:
    """The start of the 5-minute bucket of an aware time (floor of seconds since 1970 / 300)."""
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("the time must carry a time zone")
    seconds = math.floor(at.timestamp())
    return datetime.fromtimestamp(seconds - seconds % 300, tz=UTC)


def parse_cutoff(value: str) -> datetime:
    """--cutoff: an ISO time with a zone, rounded down to a 5-minute bucket."""
    return floor_bucket(readonly.parse_utc(value, option="--cutoff"))


def cutoff_stamp(cutoff: datetime) -> str:
    """The cutoff as yyyymmddTHHMMZ (the output folder name)."""
    return cutoff.astimezone(UTC).strftime("%Y%m%dT%H%MZ")


def singapore_hour(at: datetime) -> int:
    """The Singapore hour (UTC+8) of an aware time."""
    return at.astimezone(ground_truth.SINGAPORE).hour


def singapore_text(at: datetime) -> str:
    """An aware time as Singapore local text."""
    return at.astimezone(ground_truth.SINGAPORE).strftime("%Y-%m-%d %H:%M SGT")


def is_peak(row: ForecastRow, peak_hours: Mapping[str, frozenset[int]]) -> bool:
    """True when the Singapore hour of target_time is one of its own pair's peak hours."""
    return singapore_hour(row.target_time) in peak_hours.get(row.pair, frozenset())


# ---------------------------------------------------------------------
# Grouping that needs no database
# ---------------------------------------------------------------------
def table_of(method: str) -> str | None:
    """The table a method's rows are scored in, or None when they are not scored."""
    return method if method in SCORED_TABLES else None


def pre_group(row: ForecastRow, *, cutoff: datetime) -> tuple[str, str] | None:
    """The group of a row that is decided without reading traffic rows; None = match it.

    The order: paired_estimate, another method, horizon 0 (observation or
    nowcast), then a target bucket that has not ended at the cutoff.
    """
    if row.method == PAIRED_METHOD:
        return ("not_scored", "paired_estimate")
    if table_of(row.method) is None:
        return ("not_scored", "other_method")
    if row.horizon_minutes == 0:
        if OBSERVED_PART in row.confidence_basis:
            return ("not_scored", "h0_observation")
        return ("not_scored", "h0_nowcast")
    if row.target_time + BUCKET > cutoff:
        return ("excluded", "not_ended")
    return None


# ---------------------------------------------------------------------
# The level of one bucket (the API's own rule)
# ---------------------------------------------------------------------
def version_context(
    *,
    model_version_id: int,
    model_type: str,
    version: str,
    artifact_path: str,
    training_data_source: str,
    hyperparameters: Mapping[str, Any] | None,
    keys: list[read_levels.RegionKey],
    detectors: Mapping[int, Mapping[str, Any] | None],
) -> VersionContext:
    """The level rule of ONE version from its own hyperparameters (contract 2.3 steps 2, 3)."""
    rule = read_levels.serving_rule(
        model_version_id=model_version_id,
        model_type=model_type,
        version=version,
        training_data_source=training_data_source,
        hyperparameters=hyperparameters,
        data_source=REAL,
    )
    if rule is None:
        return VersionContext(
            model_version_id, model_type, version, artifact_path, None, keys, {}, frozenset()
        )
    return VersionContext(
        model_version_id=model_version_id,
        model_type=model_type,
        version=version,
        artifact_path=artifact_path,
        rule=rule,
        keys=keys,
        trained=read_levels.trained_keys_by_pair(rule, keys),
        preferred=read_levels.like_training_detector_ids(rule, detectors),
    )


def select_regions(
    active: Sequence[tuple[CameraRegion, str]], *, location_id: int, direction: str
) -> dict[int, str]:
    """AN-4: region id -> "<camera>/<name>" of the regions confirmed AND active now of a pair.

    active: traffic_reads.list_active_regions_with_cameras (active regions only).
    """
    return {
        int(region.id): f"{camera}/{region.name}"
        for region, camera in active
        if region.is_active
        and region.is_confirmed
        and region.location_id == location_id
        and region.direction == direction
    }


def row_like_training(row: RegionBucketRow, preferred: frozenset[int]) -> bool:
    """As services.analytics._row_like_training: synthetic always; real 1920x1080, preferred id."""
    if row.data_source == "synthetic":
        return True
    return (
        (row.image_width, row.image_height) == read_levels.EXPECTED_FRAME_SIZE
        and row.detector_model_version_id is not None
        and row.detector_model_version_id in preferred
    )


def bucket_read_level(
    bucket_rows: Sequence[RegionBucketRow],
    *,
    key_by_region: Mapping[int, str],
    context: VersionContext,
    location_code: str,
    direction: str,
    expected_keys: frozenset[str],
    trained_keys: frozenset[str],
) -> read_levels.ReadLevel:
    """The level of one bucket exactly as services.analytics._bucket_level (parity test S-23)."""
    if context.rule is None:
        raise ValueError("a version without a level rule has no bucket level")
    rows = [
        read_levels.LevelRow(
            region_key=key_by_region[row.region_id],
            total_vehicle_count=row.total_vehicle_count,
            vehicle_density=row.vehicle_density,
            median_spacing=row.median_spacing,
            like_training=row_like_training(row, context.preferred),
        )
        for row in bucket_rows
    ]
    return read_levels.serving_level(
        rows,
        expected_keys=expected_keys,
        trained_keys=trained_keys,
        rule=context.rule,
        location_code=location_code,
        direction=direction,
    )


def observed_level(
    bucket_rows: Sequence[RegionBucketRow],
    *,
    expected_ids: frozenset[int],
    key_by_region: Mapping[int, str],
    context: VersionContext,
    location_code: str,
    direction: str,
    expected_keys: frozenset[str],
    trained_keys: frozenset[str],
) -> Observed:
    """no_rows, incomplete (the region set of _pair_analytics), or bucket_read_level's answer."""
    if not bucket_rows:
        return NO_ROWS
    if frozenset(row.region_id for row in bucket_rows) != expected_ids:
        return Observed(level=None, reason="incomplete", score=None)
    answer = bucket_read_level(
        bucket_rows,
        key_by_region=key_by_region,
        context=context,
        location_code=location_code,
        direction=direction,
        expected_keys=expected_keys,
        trained_keys=trained_keys,
    )
    if answer.level is None:
        return Observed(level=None, reason=answer.reason, score=None)
    return Observed(level=answer.level, reason=None, score=answer.score)


_PERSISTENCE = PersistencePredictor()
_EMPTY_STEPS = np.zeros((1, 1), dtype=np.float32)


def persistence_class(anchor: Observed, previous: Observed) -> str | None:
    """PersistencePredictor's answer: the anchor's level, else the level 5 minutes before."""

    def index(observed: Observed) -> int:
        return -1 if observed.level is None else forecast_rules.class_index(observed.level)

    window = WindowInput(
        pair=("WOODLANDS", "SG_TO_MY"),  # not used by persistence
        anchor=datetime(2000, 1, 1, tzinfo=UTC),  # not used by persistence
        steps=_EMPTY_STEPS,
        target_calendar=_EMPTY_STEPS,
        target_starts=(),
        target_day_types=(),
        target_local_hours=(),
        latest_is_missing=anchor.level is None,
        observed_class=index(anchor),
        previous_class=index(previous),
    )
    output = _PERSISTENCE.predict([window])[0][0]
    if output.probabilities is None:
        return None
    return CLASS_NAMES[int(np.argmax(output.probabilities))]


# ---------------------------------------------------------------------
# Metrics (pure)
# ---------------------------------------------------------------------
def duplicate_targets(matched: Sequence[MatchedRow]) -> tuple[int, int]:
    """Check C-6: (targets forecast more than once, rows in them) among the scored rows.

    A target is the same location, direction, target time, horizon and
    method. The database's unique key holds generated_at, so two cycles of
    one anchor could both be stored; such rows are scored, and counted here.
    """
    counts = Counter(
        (
            item.row.location_id,
            item.row.direction,
            item.row.target_time,
            item.row.horizon_minutes,
            item.row.method,
        )
        for item in matched
    )
    repeated = [count for count in counts.values() if count > 1]
    return len(repeated), sum(repeated)


def period_sentence(targets: Sequence[datetime]) -> str:
    """The length of the scored period and the Singapore days it covers, in one sentence."""
    if not targets:
        return "No target was scored."
    ordered = sorted(targets)
    hours = (ordered[-1] - ordered[0]).total_seconds() / 3600.0
    days = sorted({at.astimezone(ground_truth.SINGAPORE).date() for at in ordered})
    names = ", ".join(f"{WEEKDAY_NAMES[day.weekday()]} {day.isoformat()}" for day in days)
    weekend = [day for day in days if day.weekday() >= 5]
    weekend_text = (
        "no Saturday or Sunday"
        if not weekend
        else "weekend days included: "
        + ", ".join(f"{WEEKDAY_NAMES[day.weekday()]} {day.isoformat()}" for day in weekend)
    )
    return (
        f"The scored targets span {hours:.1f} hours over the Singapore days {names}; "
        f"{weekend_text}. Public holidays are not checked here."
    )


def _metrics_of(pairs: Sequence[tuple[str, str]]) -> metrics.ClassMetrics:
    """class_metrics of (observed, forecast) class names."""
    truth = np.array([forecast_rules.class_index(a) for a, _ in pairs], dtype=np.int64)
    predicted = np.array([forecast_rules.class_index(b) for _, b in pairs], dtype=np.int64)
    return metrics.class_metrics(truth, predicted)


def score_entries(matched: Sequence[MatchedRow]) -> list[ScoreEntry]:
    """The class metrics of every table, horizon, scope and predictor (contract 2.5).

    Model and persistence always use the same rows. persistence_visible
    (check C-4) is given only when a matched row had late rows, on the rows
    with a visible answer, beside the model on exactly those rows.
    """
    groups: dict[tuple[str, int], list[MatchedRow]] = defaultdict(list)
    for item in matched:
        groups[(item.table, item.row.horizon_minutes)].append(item)
    any_late = any(item.late_rows > 0 for item in matched)
    entries: list[ScoreEntry] = []
    for (table, horizon), rows in sorted(groups.items()):
        scopes: list[tuple[str, str, list[MatchedRow]]] = [("all", "all", rows)]
        for pair in sorted({item.row.pair for item in rows}):
            scopes.append(("pair", pair, [i for i in rows if i.row.pair == pair]))
        scopes.append(("peak", "all", [i for i in rows if i.peak]))
        scopes.append(("off_peak", "all", [i for i in rows if not i.peak]))
        for pair in sorted({item.row.pair for item in rows}):
            in_pair = [i for i in rows if i.row.pair == pair]
            scopes.append(("peak_pair", pair, [i for i in in_pair if i.peak]))
            scopes.append(("off_peak_pair", pair, [i for i in in_pair if not i.peak]))
        for scope, key, chosen in scopes:
            versions = tuple(sorted({i.row.model_version_id for i in chosen}))
            for predictor, pick in (
                ("model", lambda i: (i.observed, i.row.congestion_level)),
                ("persistence", lambda i: (i.observed, i.persistence)),
            ):
                entries.append(
                    ScoreEntry(
                        table=table,
                        horizon=horizon,
                        scope=scope,
                        key=key,
                        predictor=predictor,
                        model_version_ids=versions,
                        metrics=_metrics_of([pick(i) for i in chosen]),
                    )
                )
        if any_late:
            visible = [i for i in rows if i.persistence_visible is not None]
            versions = tuple(sorted({i.row.model_version_id for i in visible}))
            entries.append(
                ScoreEntry(
                    table,
                    horizon,
                    "visible",
                    "all",
                    "persistence_visible",
                    versions,
                    _metrics_of([(i.observed, str(i.persistence_visible)) for i in visible]),
                )  # fmt: skip
            )
            entries.append(
                ScoreEntry(
                    table,
                    horizon,
                    "visible",
                    "all",
                    "model_visible_rows",
                    versions,
                    _metrics_of([(i.observed, str(i.row.congestion_level)) for i in visible]),
                )  # fmt: skip
            )
    return entries


def confidence_rows(matched: Sequence[MatchedRow]) -> list[ConfidenceRow]:
    """Hits per table, horizon, pair ("all" and each pair) and confidence level (contract 2.7).

    Only +30, +60 and +120 and only matched rows: a +0 row here is an error.
    """
    counts: dict[tuple[str, int, str, str], list[int]] = defaultdict(lambda: [0, 0])
    for item in matched:
        horizon = item.row.horizon_minutes
        if horizon not in CONFIDENCE_HORIZONS:
            raise ValueError("the confidence check uses +30, +60 and +120 only")
        hit = int(item.row.congestion_level == item.observed)
        for pair in ("all", item.row.pair):
            cell = counts[(item.table, horizon, pair, item.row.confidence_level)]
            cell[0] += 1
            cell[1] += hit
    order = {level: index for index, level in enumerate(CONFIDENCE_LEVELS)}
    return [
        ConfidenceRow(table, horizon, pair, level, n, hits)
        for (table, horizon, pair, level), (n, hits) in sorted(
            counts.items(),
            key=lambda item: (
                item[0][0],
                item[0][1],
                item[0][2] != "all",
                item[0][2],
                order.get(item[0][3], 9),
            ),
        )
    ]


def lead_times(matched: Sequence[MatchedRow]) -> list[dict[str, Any]]:
    """target_time - generated_at per table and horizon: minimum, median, maximum seconds."""
    groups: dict[tuple[str, int], list[float]] = defaultdict(list)
    for item in matched:
        seconds = (item.row.target_time - item.row.generated_at).total_seconds()
        groups[(item.table, item.row.horizon_minutes)].append(seconds)
    return [
        {
            "table": table,
            "horizon": horizon,
            "n": len(values),
            "min_s": min(values),
            "median_s": float(statistics.median(values)),
            "max_s": max(values),
        }
        for (table, horizon), values in sorted(groups.items())
    ]


# ---------------------------------------------------------------------
# Database reads (SELECT only; the session is the read-only snapshot)
# ---------------------------------------------------------------------
def _aware(value: datetime) -> datetime:
    """A database time as aware UTC."""
    return value.astimezone(UTC)


def load_forecasts(session: Session, *, cutoff: datetime) -> list[ForecastRow]:
    """Real prediction_results rows with generated_at < cutoff, every method and horizon."""
    statement = (
        select(PredictionResult, Location.code)
        .join(Location, Location.id == PredictionResult.location_id)
        .where(PredictionResult.data_source == REAL, PredictionResult.generated_at < cutoff)
        .order_by(PredictionResult.id)
    )
    answer: list[ForecastRow] = []
    for row, code in session.execute(statement):
        wait = row.predicted_wait_minutes
        answer.append(
            ForecastRow(
                id=int(row.id),
                location_id=int(row.location_id),
                location_code=str(code),
                direction=row.direction,
                generated_at=_aware(row.generated_at),
                target_time=_aware(row.target_time),
                horizon_minutes=int(row.horizon_minutes),
                congestion_level=row.congestion_level,
                confidence_level=row.confidence_level,
                confidence_basis=row.confidence_basis,
                method=row.method,
                model_version_id=int(row.model_version_id),
                predicted_wait_minutes=None if wait is None else float(wait),
            )
        )
    return answer


def count_synthetic_forecasts(session: Session, *, cutoff: datetime) -> int:
    """Synthetic prediction_results rows with generated_at < cutoff (never loaded)."""
    statement = select(func.count()).where(
        PredictionResult.data_source == "synthetic", PredictionResult.generated_at < cutoff
    )
    return int(session.execute(statement).scalar_one())


def _version_contexts(session: Session, version_ids: Iterable[int]) -> dict[int, VersionContext]:
    """The context of every version of the loaded rows, each from its OWN row."""
    wanted = sorted(set(version_ids))
    if not wanted:
        return {}
    keys = level_reads.region_keys(session)
    detectors = level_reads.detector_detection(session)
    statement = select(ModelVersion).where(ModelVersion.id.in_(wanted)).order_by(ModelVersion.id)
    return {
        int(version.id): version_context(
            model_version_id=int(version.id),
            model_type=version.model_type,
            version=version.version,
            artifact_path=version.artifact_path,
            training_data_source=version.training_data_source,
            hyperparameters=version.hyperparameters,
            keys=keys,
            detectors=detectors,
        )
        for version in session.execute(statement).scalars()
    }


@dataclass(frozen=True)
class _RawRow:
    """One raw traffic_records row of a pair window (checks C-4 and persistence_visible)."""

    row: RegionBucketRow
    created_at: datetime


def _raw_rows(
    session: Session,
    *,
    location_id: int,
    direction: str,
    region_ids: Sequence[int],
    start: datetime,
    end: datetime,
) -> list[_RawRow]:
    """Every real row of these regions observed in [start, end), in (observed_at, id) order."""
    if not region_ids:
        return []
    statement = (
        select(TrafficRecord, TrafficImage.width, TrafficImage.height)
        .outerjoin(TrafficImage, TrafficImage.id == TrafficRecord.image_id)
        .where(
            TrafficRecord.location_id == location_id,
            TrafficRecord.direction == direction,
            TrafficRecord.camera_region_id.in_(sorted(region_ids)),
            TrafficRecord.data_source == REAL,
            TrafficRecord.observed_at >= start,
            TrafficRecord.observed_at < end,
        )
        .order_by(TrafficRecord.observed_at, TrafficRecord.id)
    )
    answer: list[_RawRow] = []
    for record, width, height in session.execute(statement):
        observed = _aware(record.observed_at)
        answer.append(
            _RawRow(
                row=RegionBucketRow(
                    region_id=int(record.camera_region_id),
                    bucket_start=floor_bucket(observed),
                    rows_in_bucket=1,
                    record_id=int(record.id),
                    observed_at=observed,
                    car_count=int(record.car_count),
                    motorcycle_count=int(record.motorcycle_count),
                    bus_count=int(record.bus_count),
                    heavy_vehicle_count=int(record.heavy_vehicle_count),
                    total_vehicle_count=int(record.total_vehicle_count),
                    vehicle_density=float(record.vehicle_density),
                    median_spacing=(
                        None if record.median_spacing is None else float(record.median_spacing)
                    ),
                    is_saturated=bool(record.is_saturated),
                    detector_model_version_id=record.detector_model_version_id,
                    image_width=width,
                    image_height=height,
                    data_source=record.data_source,
                ),
                created_at=_aware(record.created_at),
            )
        )
    return answer


def _kept_rows(rows: Sequence[RegionBucketRow], preferred: frozenset[int]) -> list[RegionBucketRow]:
    """LV-7 in Python: per region the last like-training row, else its last row."""
    by_region: dict[int, list[RegionBucketRow]] = defaultdict(list)
    for row in rows:
        by_region[row.region_id].append(row)
    kept = []
    for region_id in sorted(by_region):
        items = by_region[region_id]
        index = read_levels.kept_index([row_like_training(row, preferred) for row in items])
        kept.append(items[index])
    return kept


def count_late_after_cutoff(session: Session, *, cutoff: datetime) -> int:
    """Check C-5: real traffic rows with created_at >= cutoff and observed_at < cutoff."""
    statement = select(func.count()).where(
        TrafficRecord.data_source == REAL,
        TrafficRecord.created_at >= cutoff,
        TrafficRecord.observed_at < cutoff,
    )
    return int(session.execute(statement).scalar_one())


def label_counts(session: Session, *, cutoff: datetime) -> list[tuple[str, str, str, int]]:
    """wait_observations with observed_at < cutoff, by source, quality_status and travel_mode."""
    statement = (
        select(
            WaitObservation.source,
            WaitObservation.quality_status,
            WaitObservation.travel_mode,
            func.count(),
        )
        .where(WaitObservation.observed_at < cutoff)
        .group_by(
            WaitObservation.source, WaitObservation.quality_status, WaitObservation.travel_mode
        )
        .order_by(
            WaitObservation.source, WaitObservation.quality_status, WaitObservation.travel_mode
        )
    )
    return [(str(a), str(b), str(c), int(d)) for a, b, c, d in session.execute(statement)]


def _accepted_labels(
    session: Session, *, cutoff: datetime
) -> list[tuple[int, str, datetime, float]]:
    """Accepted car labels from field timing or user reports, observed before the cutoff."""
    statement = (
        select(
            WaitObservation.location_id,
            WaitObservation.direction,
            WaitObservation.observed_at,
            WaitObservation.wait_minutes,
        )
        .where(
            WaitObservation.quality_status == ACCEPTED,
            WaitObservation.source.in_(WAIT_SOURCES),
            WaitObservation.travel_mode == WAIT_MODE,
            WaitObservation.observed_at < cutoff,
        )
        .order_by(WaitObservation.id)
    )
    return [
        (int(location), str(direction), _aware(observed), float(wait))
        for location, direction, observed, wait in session.execute(statement)
    ]


# ---------------------------------------------------------------------
# Check C-3: thresholds and references against the artifact files
# ---------------------------------------------------------------------
def _read_json(path: Path) -> Any:
    """A JSON file, or None when it does not exist."""
    if not path.is_file():
        return None
    return json.loads(path.read_bytes())


def _compare(first: Any, second: Any) -> str:
    """equal, different, or a note when one side is missing."""
    if first is None and second is None:
        return "missing on both sides"
    if second is None:
        return "not in artifact"
    if first is None:
        return "not in database"
    return "equal" if first == second else "different"


def threshold_check(
    contexts: Mapping[int, VersionContext],
    pairs_by_version: Mapping[int, set[tuple[int, str, str]]],
    *,
    model_dir: Path,
) -> dict[str, Any]:
    """C-3: the database thresholds and references used, compared with the artifact files."""
    versions: dict[str, Any] = {}
    database_blocks: list[Any] = []
    for version_id in sorted(contexts):
        context = contexts[version_id]
        folder = (Path(model_dir) / context.artifact_path).resolve()
        references_file = _read_json(folder / "references.json")
        thresholds_file = _read_json(folder / "class_thresholds.json")
        found = references_file is not None or thresholds_file is not None
        artifact_refs: dict[str, dict[str, float]] = {}
        if isinstance(references_file, Mapping):
            for item in references_file.get("regions", []) or []:
                artifact_refs[str(item["region_key"])] = {
                    "n_ref": float(item["n_ref"]),
                    "g_ref": float(item["g_ref"]),
                }
        artifact_thresholds: dict[str, list[float]] = {}
        if isinstance(thresholds_file, Mapping):
            for item in thresholds_file.get("pairs", []) or []:
                values = item.get("thresholds")
                if values is not None:
                    key = f"{item['location_code']}/{item['direction']}"
                    artifact_thresholds[key] = [float(value) for value in values]
        config = None if context.rule is None else context.rule.config
        pairs: dict[str, Any] = {}
        for location_id, code, direction in sorted(pairs_by_version.get(version_id, set())):
            key = f"{code}/{direction}"
            database = None
            if config is not None:
                found_thresholds = config.provisional_thresholds.get(code, {}).get(direction)
                database = (
                    None if found_thresholds is None else [float(v) for v in found_thresholds]
                )
            region_compare: dict[str, str] = {}
            region_values: dict[str, Any] = {}
            for region_key in sorted(
                read_levels.current_keys(context.keys, location_id=location_id, direction=direction)
            ):
                reference = None if config is None else config.references.get(region_key)
                db_value = (
                    None
                    if reference is None
                    else {"n_ref": float(reference.n_ref), "g_ref": float(reference.g_ref)}
                )
                artifact_value = artifact_refs.get(region_key)
                region_values[region_key] = {"database": db_value, "artifact": artifact_value}
                region_compare[region_key] = (
                    _compare(db_value, artifact_value) if found else "no artifact file to compare"
                )
            pairs[key] = {
                "database_thresholds": database,
                "artifact_thresholds": artifact_thresholds.get(key),
                "thresholds_compare": (
                    _compare(database, artifact_thresholds.get(key))
                    if found
                    else "no artifact file to compare"
                ),
                "regions": region_compare,
                "region_values": region_values,
            }
        versions[str(version_id)] = {
            "model_type": context.model_type,
            "version": context.version,
            "artifact_path": context.artifact_path,
            "artifact": "found" if found else "no artifact file to compare",
            "has_level_rule": context.rule is not None and context.rule.config is not None,
            "pairs": pairs,
        }
        if config is not None:
            database_blocks.append(
                (
                    {
                        c: {d: list(t) for d, t in per.items()}
                        for c, per in sorted(config.provisional_thresholds.items())
                    },  # noqa: E501
                    {k: (r.n_ref, r.g_ref) for k, r in sorted(config.references.items())},
                )
            )
    share: bool | None = None
    if len(database_blocks) >= 2:
        share = all(block == database_blocks[0] for block in database_blocks[1:])
    sentence = None
    if share:
        sentence = (
            "The scored versions use the same thresholds and references in the database, so a "
            "difference between their tables is not a threshold effect."
        )
    return {"versions": versions, "versions_share_thresholds": share, "sentence": sentence}


# ---------------------------------------------------------------------
# The scorer
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class _PairLevels:
    """The levels of one pair and version, read once, with the arguments of its level rule."""

    observed: dict[datetime, Observed]
    raw: dict[datetime, list[_RawRow]]
    expected_ids: frozenset[int]
    key_by_region: dict[int, str]
    context: VersionContext
    location_code: str
    direction: str
    expected_keys: frozenset[str]
    trained_keys: frozenset[str]

    def at(self, bucket: datetime) -> Observed:
        """The observed level of a bucket (no_rows when it has no row)."""
        return self.observed.get(bucket, NO_ROWS)

    def level_of(self, bucket_rows: Sequence[RegionBucketRow]) -> Observed:
        """observed_level of the kept rows of one bucket of this pair, with this version's rule."""
        return observed_level(
            bucket_rows,
            expected_ids=self.expected_ids,
            key_by_region=self.key_by_region,
            context=self.context,
            location_code=self.location_code,
            direction=self.direction,
            expected_keys=self.expected_keys,
            trained_keys=self.trained_keys,
        )

    def visible_at(self, bucket: datetime, *, made_at: datetime) -> Observed:
        """The level from only the rows created at or before made_at (check C-4)."""
        seen = [item.row for item in self.raw.get(bucket, []) if item.created_at <= made_at]
        return self.level_of(_kept_rows(seen, self.context.preferred))

    def late_rows(self, buckets: Sequence[datetime], *, made_at: datetime) -> int:
        """The raw rows of these buckets created after made_at (check C-4)."""
        return sum(
            1
            for bucket in buckets
            for item in self.raw.get(bucket, [])
            if item.created_at > made_at
        )


def _read_pair_levels(
    session: Session,
    *,
    location_id: int,
    location_code: str,
    direction: str,
    context: VersionContext,
    key_by_region: dict[int, str],
    start: datetime,
    cutoff: datetime,
) -> _PairLevels:
    """The kept rows (region_bucket_rows) and the raw rows of one pair and version."""
    expected_ids = frozenset(key_by_region)
    kept = analytics_reads.region_bucket_rows(
        session,
        location_id=location_id,
        direction=direction,
        region_ids=sorted(expected_ids),
        start=start,
        end=cutoff,
        data_source=REAL,
        preferred_detector_ids=context.preferred,
    )
    raw: dict[datetime, list[_RawRow]] = defaultdict(list)
    for item in _raw_rows(
        session,
        location_id=location_id,
        direction=direction,
        region_ids=sorted(expected_ids),
        start=start,
        end=cutoff,
    ):
        raw[item.row.bucket_start].append(item)
    levels = _PairLevels(
        observed={},
        raw=dict(raw),
        expected_ids=expected_ids,
        key_by_region=key_by_region,
        context=context,
        location_code=location_code,
        direction=direction,
        expected_keys=read_levels.current_keys(
            context.keys, location_id=location_id, direction=direction
        ),
        trained_keys=context.trained.get((location_id, direction), frozenset()),
    )
    # The rows come sorted by (bucket_start, region_id), one per region and bucket.
    for bucket, grouped in itertools.groupby(kept, key=lambda item: item.bucket_start):
        levels.observed[bucket] = levels.level_of(list(grouped))
    return levels


def score(
    session: Session,
    settings: Settings,
    *,
    cutoff: datetime,
    peak_hours: Mapping[str, frozenset[int]],
    model_dir: Path,
) -> ScoringResult:
    """Score every loaded row at this cutoff (contract 2.3 to 2.7). Read-only.

    Raises StartupRefused (exit 2) when a synthetic forecast row exists before
    the cutoff, and RuntimeError when the counts do not add up (check C-2).
    settings is the caller's (the scorer reads data_source "real" only).
    """
    if floor_bucket(cutoff) != cutoff:
        raise ValueError("the cutoff must be the start of a 5-minute bucket")
    synthetic = count_synthetic_forecasts(session, cutoff=cutoff)
    if synthetic:
        raise StartupRefused(
            f"{synthetic} synthetic prediction_results row(s) before the cutoff: a synthetic row "
            "is never scored for a reported result"
        )
    rows = load_forecasts(session, cutoff=cutoff)
    assignments: dict[int, tuple[str, str]] = {}
    to_match: list[ForecastRow] = []
    observations: list[ForecastRow] = []
    for row in rows:
        group = pre_group(row, cutoff=cutoff)
        if group == ("not_scored", "h0_observation") and row.target_time + BUCKET <= cutoff:
            observations.append(row)
        if group is None:
            to_match.append(row)
        else:
            assignments[row.id] = group

    contexts = _version_contexts(session, (row.model_version_id for row in rows))
    active = traffic_reads.list_active_regions_with_cameras(session)

    # One read per (pair, version): every bucket from the earliest anchor - 5 min to the cutoff.
    needed: dict[tuple[int, str, int], list[ForecastRow]] = defaultdict(list)
    for row in [*to_match, *observations]:
        needed[(row.location_id, row.direction, row.model_version_id)].append(row)
    codes = {row.location_id: row.location_code for row in rows}
    levels: dict[tuple[int, str, int], _PairLevels | str] = {}
    for (location_id, direction, version_id), pair_rows in sorted(needed.items()):
        context = contexts.get(version_id)
        if context is None or context.rule is None:
            levels[(location_id, direction, version_id)] = "no_rule"
            continue
        key_by_region = select_regions(active, location_id=location_id, direction=direction)
        if not key_by_region:
            levels[(location_id, direction, version_id)] = "no_confirmed_region"
            continue
        first_anchor = min(row.anchor for row in pair_rows) - BUCKET
        start = min(first_anchor, min(row.target_time for row in pair_rows))
        levels[(location_id, direction, version_id)] = _read_pair_levels(
            session,
            location_id=location_id,
            location_code=codes[location_id],
            direction=direction,
            context=context,
            key_by_region=key_by_region,
            start=start,
            cutoff=cutoff,
        )

    matched: list[MatchedRow] = []
    excluded: Counter[tuple[str, str, int, datetime, str]] = Counter()
    late_total = 0
    late_affected = 0
    for row in to_match:
        found = levels.get((row.location_id, row.direction, row.model_version_id))
        table = str(table_of(row.method))
        if isinstance(found, str) or found is None:
            assignments[row.id] = ("excluded", found or "no_rule")
            continue
        if row.congestion_level is None:
            assignments[row.id] = ("excluded", "no_forecast_class")
            continue
        exclusion_key = (row.location_code, row.direction, row.model_version_id)
        target = found.at(row.target_time)
        if target.level is None:
            reason = str(target.reason)
            assignments[row.id] = ("excluded", reason)
            excluded[(*exclusion_key, row.target_time, reason)] += 1
            continue
        anchor = found.at(row.anchor)
        previous = found.at(row.anchor - BUCKET)
        answer = persistence_class(anchor, previous)
        if answer is None:
            assignments[row.id] = ("excluded", "no_persistence")
            excluded[(*exclusion_key, row.anchor, "no_persistence")] += 1
            continue
        used = [row.anchor] if anchor.level is not None else [row.anchor, row.anchor - BUCKET]
        late = found.late_rows(used, made_at=row.generated_at)
        visible_answer = answer
        if late:
            late_total += late
            late_affected += 1
            visible_answer = persistence_class(
                found.visible_at(row.anchor, made_at=row.generated_at),
                found.visible_at(row.anchor - BUCKET, made_at=row.generated_at),
            )
        assignments[row.id] = ("scored", table)
        matched.append(
            MatchedRow(
                table=table,
                row=row,
                observed=str(target.level),
                persistence=answer,
                persistence_visible=visible_answer,
                late_rows=late,
                peak=is_peak(row, peak_hours),
            )
        )

    # C-1: stored +0 observation levels against the computed level of the same bucket.
    c1 = LevelCheck()
    for row in observations:
        found = levels.get((row.location_id, row.direction, row.model_version_id))
        computed = (
            None if isinstance(found, str) or found is None else found.at(row.target_time).level
        )
        if computed is None:
            c1.add(row.pair, "no_level")
        elif computed == row.congestion_level:
            c1.add(row.pair, "agree")
        else:
            c1.add(row.pair, "disagree")
            c1.disagreements.append((row.id, row.pair, str(row.congestion_level), computed))

    # C-2: every loaded row in exactly one group.
    if sorted(assignments) != sorted(row.id for row in rows) or len(assignments) != len(rows):
        raise RuntimeError("check C-2 failed: the groups do not add up to the rows loaded")

    # Waiting times: the median accepted car label of the target bucket (contract 2.3 step 9).
    labels = _accepted_labels(session, cutoff=cutoff)
    by_bucket: dict[tuple[int, str, datetime], list[float]] = defaultdict(list)
    for location_id, direction, observed_at, wait in labels:
        by_bucket[(location_id, direction, floor_bucket(observed_at))].append(wait)
    wait_pairs: dict[tuple[str, int], list[tuple[float, float]]] = defaultdict(list)
    wait_rows: Counter[tuple[str, int]] = Counter()
    for row in rows:
        table = table_of(row.method)
        if (
            table is None
            or row.horizon_minutes not in SCORED_HORIZONS
            or row.predicted_wait_minutes is None
            or row.target_time + BUCKET > cutoff
        ):
            continue
        wait_rows[(table, row.horizon_minutes)] += 1
        found_labels = by_bucket.get((row.location_id, row.direction, row.target_time))
        if found_labels:
            wait_pairs[(table, row.horizon_minutes)].append(
                (float(statistics.median(found_labels)), row.predicted_wait_minutes)
            )
    waits = []
    for table in SCORED_TABLES:
        for horizon in SCORED_HORIZONS:
            pairs = wait_pairs.get((table, horizon), [])
            waits.append(
                WaitScore(
                    table=table,
                    horizon=horizon,
                    rows_with_wait=wait_rows.get((table, horizon), 0),
                    rows_with_label=len(pairs),
                    metrics=metrics.wait_metrics(
                        np.array([a for a, _ in pairs], dtype=np.float64),
                        np.array([b for _, b in pairs], dtype=np.float64),
                    ),
                )
            )

    pairs_by_version: dict[int, set[tuple[int, str, str]]] = defaultdict(set)
    for row in rows:
        # C-3 lists the pairs of the scored tables (not the Malaysian-side paired estimates).
        if table_of(row.method) is not None:
            pairs_by_version[row.model_version_id].add(
                (row.location_id, row.location_code, row.direction)
            )
    c6_groups, c6_rows = duplicate_targets(matched)
    return ScoringResult(
        cutoff=cutoff,
        rows=rows,
        assignments=assignments,
        matched=matched,
        synthetic_rows=synthetic,
        excluded_buckets=[
            ExcludedBucket(code, direction, version, bucket, reason, count)
            for (code, direction, version, bucket, reason), count in sorted(excluded.items())
        ],
        c1=c1,
        c4_late_rows=late_total,
        c4_rows_affected=late_affected,
        c5_rows=count_late_after_cutoff(session, cutoff=cutoff),
        waits=waits,
        accepted_labels=len(labels),
        labels=label_counts(session, cutoff=cutoff),
        thresholds=threshold_check(contexts, pairs_by_version, model_dir=model_dir),
        versions=contexts,
        peak_hours={key: frozenset(value) for key, value in peak_hours.items()},
        capped_horizons=_capped_horizons(session, contexts),
        c6_duplicate_groups=c6_groups,
        c6_duplicate_rows=c6_rows,
    )


def _capped_horizons(
    session: Session, contexts: Mapping[int, VersionContext]
) -> dict[int, list[int]]:
    """Per version, the horizons that metrics.coverage_caps.classes caps at LOW (contract 2.7)."""
    if not contexts:
        return {}
    statement = select(ModelVersion.id, ModelVersion.metrics).where(
        ModelVersion.id.in_(sorted(contexts))
    )
    answer: dict[int, list[int]] = {}
    for version_id, version_metrics in session.execute(statement):
        caps = version_metrics.get("coverage_caps") if isinstance(version_metrics, dict) else None
        classes = caps.get("classes") if isinstance(caps, dict) else None
        found: list[int] = []
        if isinstance(classes, dict):
            for key, value in classes.items():
                if value is True and str(key).isdigit():
                    found.append(int(key))
        answer[int(version_id)] = sorted(found)
    return answer


# ---------------------------------------------------------------------
# The output files (contract 2.8)
# ---------------------------------------------------------------------
def _number(value: float | int | None, digits: int = 4) -> str:
    """A number for a CSV cell or the report; "" (CSV) for None."""
    if value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    return f"{value:.{digits}f}"


def _shown(value: float | int | None, digits: int = 4) -> str:
    """A number for the report; "undefined" for None."""
    return "undefined" if value is None else _number(value, digits)


def _csv_bytes(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> bytes:
    """A CSV file with "\\n" line ends, UTF-8."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow(row)
    return buffer.getvalue().encode("utf-8")


def _json_bytes(value: Any) -> bytes:
    """Sorted, indented JSON, UTF-8, with a final newline."""
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8")


def _entry_keys(entry: ScoreEntry) -> list[Any]:
    """The key columns shared by scores.csv, per_class.csv and confusion.csv."""
    return [
        entry.table,
        entry.table,
        ";".join(str(item) for item in entry.model_version_ids),
        entry.horizon,
        entry.scope,
        entry.key,
        entry.predictor,
    ]


KEY_HEADER: Final[tuple[str, ...]] = (
    "table",
    "method",
    "model_version_id",
    "horizon",
    "scope",
    "key",
    "predictor",
)


def _scores_csv(entries: Sequence[ScoreEntry]) -> bytes:
    rows = [
        [
            *_entry_keys(entry),
            entry.metrics.n,
            _number(entry.metrics.accuracy),
            _number(entry.metrics.f1_macro),
            ";".join(entry.classes_in_mean),
            int(entry.conclusive),
        ]
        for entry in entries
    ]
    header = (*KEY_HEADER, "n", "accuracy", "f1_macro", "classes_in_mean", "conclusive")
    return _csv_bytes(header, rows)


def _per_class_csv(entries: Sequence[ScoreEntry]) -> bytes:
    rows = [
        [
            *_entry_keys(entry),
            item.class_name,
            item.support,
            item.predicted,
            _number(item.precision),
            _number(item.recall),
            _number(item.f1),
        ]
        for entry in entries
        for item in entry.metrics.per_class
    ]
    header = (*KEY_HEADER, "class", "support", "predicted", "precision", "recall", "f1")
    return _csv_bytes(header, rows)


def _confusion_csv(entries: Sequence[ScoreEntry]) -> bytes:
    rows = [
        [*_entry_keys(entry), CLASS_NAMES[observed], CLASS_NAMES[forecast], count]
        for entry in entries
        for observed, line in enumerate(entry.metrics.confusion)
        for forecast, count in enumerate(line)
    ]
    header = (*KEY_HEADER, "observed_class", "forecast_class", "count")
    return _csv_bytes(header, rows)


def _excluded_rows(result: ScoringResult) -> list[list[Any]]:
    """group, reason, method, horizon, location, direction, count (every loaded row)."""
    by_id = {row.id: row for row in result.rows}
    counts: Counter[tuple[str, str, str, int, str, str]] = Counter()
    for row_id, (group, reason) in result.assignments.items():
        row = by_id[row_id]
        counts[
            (group, reason, row.method, row.horizon_minutes, row.location_code, row.direction)
        ] += 1
    return [[*key, count] for key, count in sorted(counts.items())]


def _confidence_csv(rows: Sequence[ConfidenceRow]) -> bytes:
    header = ("table", "horizon", "pair", "confidence_level", "n", "hits", "hit_rate", "conclusive")
    return _csv_bytes(
        header,
        [
            [
                item.table,
                item.horizon,
                item.pair,
                item.confidence_level,
                item.n,
                item.hits,
                _number(item.hit_rate),
                int(item.n >= CONCLUSIVE_MINIMUM),
            ]
            for item in rows
        ],
    )


def _find(
    entries: Sequence[ScoreEntry], table: str, horizon: int, scope: str, key: str, predictor: str
) -> ScoreEntry | None:
    for entry in entries:
        if (entry.table, entry.horizon, entry.scope, entry.key, entry.predictor) == (
            table,
            horizon,
            scope,
            key,
            predictor,
        ):
            return entry
    return None


def _difference(first: float | None, second: float | None) -> str:
    """first - second with a sign, or undefined."""
    if first is None or second is None:
        return "undefined"
    return f"{first - second:+.4f}"


def _table_title(table: str) -> str:
    if table == "historical_average":
        return (
            "historical_average: historical-average forecasts served before the Random Forest "
            "(fallback after the collection gap). Never pooled with random_forest."
        )
    if table == "random_forest":
        return "random_forest: the serving forecaster's real forecasts."
    return f"{table}: scored separately (contract 2.4)."


def report_text(
    result: ScoringResult, entries: Sequence[ScoreEntry], run_info: Mapping[str, Any]
) -> str:
    """report.txt: plain text, short sentences (contract 2.8)."""
    lines: list[str] = []
    add = lines.append
    cutoff = result.cutoff
    add("Phase 11 - live scoring of stored forecasts (read-only, real data only)")
    add("=" * 72)
    add(f"Cutoff: {iso(cutoff)} ({singapore_text(cutoff)}).")
    add("Forecast rows loaded: data_source real and generated_at before the cutoff.")
    add("A target is scored only when its 5-minute bucket ended at or before the cutoff.")
    add("The run times, the snapshot time and the provenance results are in run.json.")
    add(f"Database: {run_info.get('database_name', 'not recorded')}.")
    add("")

    # Period
    scored_targets = sorted({item.row.target_time for item in result.matched})
    add("1. Period scored")
    if scored_targets:
        dates = sorted({t.astimezone(ground_truth.SINGAPORE).date() for t in scored_targets})
        add(
            f"   First target scored: {iso(scored_targets[0])} "
            f"({singapore_text(scored_targets[0])})."
        )
        add(
            f"   Last target scored:  {iso(scored_targets[-1])} "
            f"({singapore_text(scored_targets[-1])})."
        )
        add(f"   Distinct Singapore dates: {len(dates)} ({', '.join(str(d) for d in dates)}).")
        add(f"   {period_sentence(scored_targets)}")
    else:
        add("   No target was scored.")
    add("")

    # Groups
    add("2. Every loaded row, by group (check C-2: they add up)")
    add(
        f"   Rows loaded: {len(result.rows)}. Synthetic rows before the cutoff: "
        f"{result.synthetic_rows}."
    )
    for (group, reason), count in sorted(result.group_counts().items()):
        add(f"   {group:<11} {reason:<24} {count}")
    add(f"   Total: {sum(result.group_counts().values())}")
    add("   +0 rows are observations or nowcasts: never scored (an observation would score")
    add("   about 100 % by construction). paired_estimate rows (JB_CIQ, SECOND_LINK) have no")
    add("   camera level and are never scored.")
    add("")

    # Tables
    add("3. Class scores: model against persistence on exactly the same rows")
    add("   Persistence = the observed level of the anchor bucket (target - horizon), or of the")
    add("   bucket 5 minutes before it. A breakdown with n < 30 is marked inconclusive.")
    loaded = Counter((table_of(row.method), row.horizon_minutes) for row in result.rows)
    tables = sorted({entry.table for entry in entries})
    for table in tables:
        add("")
        add(f"   {_table_title(table)}")
        for horizon in SCORED_HORIZONS:
            model = _find(entries, table, horizon, "all", "all", "model")
            persistence = _find(entries, table, horizon, "all", "all", "persistence")
            if model is None or persistence is None:
                continue
            flag = "" if model.conclusive else "  INCONCLUSIVE (n < 30)"
            add(
                f"   +{horizon} min: loaded {loaded.get((table, horizon), 0)}, scored "
                f"n={model.metrics.n}{flag}"
            )
            add(
                f"     model:       accuracy {_shown(model.metrics.accuracy)}, macro-F1 "
                f"{_shown(model.metrics.f1_macro)} (classes in the mean: "
                f"{', '.join(model.classes_in_mean) or 'none'})"
            )
            add(
                f"     persistence: accuracy {_shown(persistence.metrics.accuracy)}, macro-F1 "
                f"{_shown(persistence.metrics.f1_macro)} (classes in the mean: "
                f"{', '.join(persistence.classes_in_mean) or 'none'})"
            )
            add(
                f"     model minus persistence: macro-F1 "
                f"{_difference(model.metrics.f1_macro, persistence.metrics.f1_macro)}, accuracy "
                f"{_difference(model.metrics.accuracy, persistence.metrics.accuracy)}"
            )
            add("     per-class F1 (model / persistence): " + "; ".join(
                f"{a.class_name} {_shown(a.f1, 3)} / {_shown(b.f1, 3)} (support {a.support})"
                for a, b in zip(model.metrics.per_class, persistence.metrics.per_class, strict=True)
            ))  # fmt: skip
            add(
                "     confusion matrix of the model (rows observed, columns forecast "
                "LOW MOD HIGH SEV):"
            )
            for name, line in zip(CLASS_NAMES, model.metrics.confusion, strict=True):
                add(f"       {name:<9}" + "".join(f"{value:>7}" for value in line))
            for scope in ("pair", "peak", "off_peak", "peak_pair", "off_peak_pair"):
                for entry in entries:
                    if (entry.table, entry.horizon, entry.scope, entry.predictor) != (
                        table,
                        horizon,
                        scope,
                        "model",
                    ):
                        continue
                    other = _find(entries, table, horizon, scope, entry.key, "persistence")
                    note = "" if entry.conclusive else " inconclusive"
                    add(
                        f"     {scope:<13} {entry.key:<20} n={entry.metrics.n:<5} model F1 "
                        f"{_shown(entry.metrics.f1_macro)} | persistence F1 "
                        f"{_shown(None if other is None else other.metrics.f1_macro)}{note}"
                    )
            visible = _find(entries, table, horizon, "visible", "all", "persistence_visible")
            if visible is not None:
                beside = _find(entries, table, horizon, "visible", "all", "model_visible_rows")
                add(
                    f"     C-4 both ways: persistence from rows created before generated_at only: "
                    f"n={visible.metrics.n}, macro-F1 {_shown(visible.metrics.f1_macro)}; "
                    "the model on the same rows: "
                    f"{_shown(None if beside is None else beside.metrics.f1_macro)}"
                )
    if not tables:
        add("   No row was scored.")
    add("")
    add("   Peak hours used (Singapore hours, from final_run._peak_hours on the training block):")
    for pair in sorted(result.peak_hours):
        add(f"     {pair}: {sorted(result.peak_hours[pair])}")
    add("")

    # Confidence
    add("4. Confidence-level check: do HIGH forecasts hit more often than LOW ones?")
    add("   Only +30, +60 and +120 and only the rows matched above (never +0).")
    for version_id, horizons in sorted(result.capped_horizons.items()):
        context = result.versions.get(version_id)
        label = f"{context.model_type}/{context.version}" if context else str(version_id)
        if horizons:
            add(
                f"   Version {version_id} ({label}) caps every forecast at LOW at horizons "
                f"{horizons} (coverage_caps.classes). There, LOW does not mean that the model was "
                "unsure about the row."
            )
    for item in confidence_rows(result.matched):
        if item.pair != "all":
            continue
        add(
            f"   {item.table:<19} +{item.horizon:<4} {item.confidence_level:<11} n={item.n:<5} "
            f"hits={item.hits:<5} hit rate {_shown(item.hit_rate)}"
        )
    add("   A HIGH that hits less often than LOW is reported as it is.")
    add("")

    # Lead time
    add("5. Real lead time (target_time - generated_at), matched rows")
    for item in lead_times(result.matched):
        add(
            f"   {item['table']:<19} +{item['horizon']:<4} n={item['n']:<5} "
            f"min {item['min_s']:.0f} s, "
            f"median {item['median_s']:.0f} s, max {item['max_s']:.0f} s"
        )
    add("")

    # Checks
    total = result.c1.total()
    add("6. Checks")
    add(
        f"   C-1 stored +0 observation levels against the levels computed here: n={total['n']}, "
        f"agree {total['agree']}, disagree {total['disagree']}, "
        f"no level computed {total['no_level']}."
    )
    for pair, counts in sorted(result.c1.per_pair.items()):
        add(
            f"       {pair:<20} n={counts['n']}, agree {counts['agree']}, disagree "
            f"{counts['disagree']}, no level {counts['no_level']}"
        )
    for row_id, pair, stored, computed in result.c1.disagreements[:50]:
        add(f"       disagreement: row {row_id} {pair} stored {stored}, computed {computed}")
    add(
        f"   C-2 counts add up: {sum(result.group_counts().values())} = "
        f"{len(result.rows)} rows loaded."
    )
    add("   C-3 thresholds and references against the artifact files: see thresholds_used.json.")
    for version_id, info in sorted(
        result.thresholds["versions"].items(), key=lambda item: int(item[0])
    ):
        add(
            f"       version {version_id} ({info['model_type']}/{info['version']}): "
            f"artifact {info['artifact']}"
        )
        for pair, values in sorted(info["pairs"].items()):
            region_states = sorted(set(values["regions"].values())) or ["no region"]
            add(
                f"         {pair:<20} thresholds {values['thresholds_compare']}; references "
                f"{', '.join(region_states)}; database thresholds {values['database_thresholds']}"
            )
            first = values["database_thresholds"]
            if first is not None and first[0] == 0.0:
                add(
                    f"         note: the first threshold of {pair} is 0.0. LOW needs a score of "
                    "exactly 0, so LOW is almost impossible there."
                )
    if result.thresholds.get("sentence"):
        add(f"       {result.thresholds['sentence']}")
    add(
        f"   C-4 traffic rows of the buckets used by persistence that were created after the "
        f"forecast was made: {result.c4_late_rows} (in {result.c4_rows_affected} scored rows)."
    )
    if result.c4_late_rows:
        add(
            "       So persistence is also given from rows created before generated_at (section 3)."
        )
    add(
        "   C-5 traffic rows written at or after the cutoff for buckets before it: "
        f"{result.c5_rows}."
    )
    if result.c5_rows == 0:
        add("       C-5 is 0: a re-run with the same cutoff is expected to give the same numbers.")
    else:
        add("       C-5 is not 0: a re-run with the same cutoff may give other numbers.")
    add(
        "   C-6 targets forecast more than once (same location, direction, target time, horizon "
        f"and method), all scored: {result.c6_duplicate_groups} target(s), "
        f"{result.c6_duplicate_rows} row(s)."
    )
    add("")

    # Waiting time
    add("7. Waiting time")
    label_total = sum(count for *_, count in result.labels)
    add(
        f"   wait_observations rows before the cutoff: {label_total}. "
        "Accepted car labels from field "
        f"timing or user reports: {result.accepted_labels}."
    )
    with_wait = sum(item.rows_with_wait for item in result.waits)
    with_label = sum(item.rows_with_label for item in result.waits)
    if with_label == 0:
        add(
            f"   No waiting-time score: {result.accepted_labels} accepted labels, "
            f"{with_wait} forecast "
            "rows with a waiting time."
        )
    for item in result.waits:
        if item.rows_with_label:
            add(
                f"   {item.table} +{item.horizon}: rows with a waiting time "
                f"{item.rows_with_wait}, with a "
                f"label {item.rows_with_label}; MAE {_shown(item.metrics.mae, 2)} min, RMSE "
                f"{_shown(item.metrics.rmse, 2)} min "
                f"(real labels behind it: {item.rows_with_label})"
            )
    add("")

    # Excluded buckets
    add("8. Target (or anchor) buckets that gave no level (also in excluded_buckets.csv)")
    if not result.excluded_buckets:
        add("   None.")
    for item in result.excluded_buckets:
        add(
            f"   {item.location_code}/{item.direction} version {item.model_version_id} "
            f"{iso(item.bucket_start)} ({singapore_text(item.bucket_start)}): {item.reason}, "
            f"{item.rows} row(s)"
        )
    add("")
    add("9. Warnings")
    for warning in WARNINGS:
        add(f"   - {warning}")
    return "\n".join(lines) + "\n"


def write_outputs(
    result: ScoringResult, folder: Path, *, run_info: Mapping[str, Any]
) -> list[Path]:
    """Write the ten files of contract 2.8 into folder (created here), each atomically."""
    entries = score_entries(result.matched)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    summary = {
        **dict(run_info),
        "cutoff": iso(result.cutoff),
        "rows_loaded": len(result.rows),
        "rows_matched": len(result.matched),
        "synthetic_rows_before_cutoff": result.synthetic_rows,
        "groups": {
            f"{group}:{reason}": count
            for (group, reason), count in sorted(result.group_counts().items())
        },
        "c1": {"total": result.c1.total(), "per_pair": result.c1.per_pair},
        "c4_late_rows": result.c4_late_rows,
        "c4_rows_affected": result.c4_rows_affected,
        "c5_rows_written_after_cutoff": result.c5_rows,
        "c6_duplicate_groups": result.c6_duplicate_groups,
        "c6_duplicate_rows": result.c6_duplicate_rows,
        "accepted_wait_labels": result.accepted_labels,
        "peak_hours": {pair: sorted(hours) for pair, hours in sorted(result.peak_hours.items())},
        "capped_horizons": {
            str(key): value for key, value in sorted(result.capped_horizons.items())
        },
    }
    excluded_header = ("group", "reason", "method", "horizon", "location", "direction", "count")
    buckets_header = (
        "location",
        "direction",
        "model_version_id",
        "bucket_start_utc",
        "bucket_start_sgt",
        "reason",
        "rows",
    )
    files: dict[str, bytes] = {
        "report.txt": report_text(result, entries, run_info).encode("utf-8"),
        "scores.csv": _scores_csv(entries),
        "per_class.csv": _per_class_csv(entries),
        "confusion.csv": _confusion_csv(entries),
        "excluded.csv": _csv_bytes(excluded_header, _excluded_rows(result)),
        "excluded_buckets.csv": _csv_bytes(
            buckets_header,
            [
                [
                    item.location_code,
                    item.direction,
                    item.model_version_id,
                    iso(item.bucket_start),
                    singapore_text(item.bucket_start),
                    item.reason,
                    item.rows,
                ]
                for item in result.excluded_buckets
            ],
        ),
        "confidence.csv": _confidence_csv(confidence_rows(result.matched)),
        "labels.csv": _csv_bytes(
            ("source", "quality_status", "travel_mode", "count"),
            [
                *[list(item) for item in result.labels],
                ["all", "all", "all", sum(c for *_, c in result.labels)],
            ],
        ),
        "thresholds_used.json": _json_bytes(result.thresholds),
        "run.json": _json_bytes(summary),
    }
    written = []
    for name in OUTPUT_FILES:
        path = folder / name
        write_bytes_atomically(path, files[name])
        written.append(path)
    return written


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def load_peak_hours(settings: Settings, folder: Path) -> dict[str, frozenset[int]]:
    """Per pair, the 6 Singapore peak hours of final_run._peak_hours on the TRAINING block.

    The dataset folder is read only; its test rows are removed on loading
    (include_test_block=False), and _peak_hours uses training rows only.
    """
    from app.forecasting import dataset as forecast_dataset
    from app.forecasting.final_run import _peak_hours

    resolved = (PROJECT_ROOT / folder).resolve()
    try:
        data = forecast_dataset.load_dataset(resolved, settings=settings, include_test_block=False)
    except forecast_dataset.DatasetRefused as refusal:
        raise StartupRefused(f"--dataset: {refusal}") from None
    return {key: frozenset(value) for key, value in _peak_hours(data).items()}


def standalone_provenance(path: Path) -> dict[str, Any]:
    """The standalone provenance output file the run relies on; its first line must be PASS."""
    resolved = (PROJECT_ROOT / path).resolve()  # a relative path starts at the project root
    if not resolved.is_file():
        raise StartupRefused("--provenance-file: the file does not exist")
    data = resolved.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        content = data.decode("utf-16")
    else:
        content = data.decode("utf-8", errors="replace").lstrip("﻿")
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    first = lines[0] if lines else ""
    if first != "PASS":
        raise StartupRefused("--provenance-file: the standalone provenance check did not say PASS")
    modified = datetime.fromtimestamp(resolved.stat().st_mtime, tz=UTC)
    return {
        "file": str(resolved),
        "first_line": first,
        "lines": lines[:8],
        "modified_utc": iso(modified),
    }


def build_parser() -> argparse.ArgumentParser:
    """The command-line options."""
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.stored_scoring",
        description=(
            "Score stored forecasts against what was later observed (Phase 11, read-only). "
            "Start it with PGOPTIONS='-c default_transaction_read_only=on'. Relative paths "
            "start at the project root."
        ),
    )
    parser.add_argument(
        "--cutoff", required=True, help="UTC time with a zone, rounded down to 5 min"
    )
    parser.add_argument("--output-dir", required=True, help="a NEW or empty folder")
    parser.add_argument(
        "--dataset",
        default=str(DEFAULT_DATASET.relative_to(PROJECT_ROOT)),
        help="dataset folder for the peak hours (read only)",
    )
    parser.add_argument(
        "--provenance-file",
        default=None,
        help="the output file of the standalone provenance check (first line must be PASS)",
    )
    return parser


def main(argv: Sequence[str] | None = None, *, settings: Settings | None = None) -> int:
    """Run the scorer; 0 done, 1 error, 2 refused (nothing written), 3 database unreachable."""
    args = build_parser().parse_args(argv)
    started = readonly.utc_now()
    try:
        try:
            cutoff = parse_cutoff(args.cutoff)
        except ValueError as error:
            raise StartupRefused(f"--cutoff: {error}") from None
        settings = readonly.load_settings(settings)
        readonly.refuse_demo(settings)
        folder = readonly.check_output_dir(settings, Path(args.output_dir))
        standalone = (
            standalone_provenance(Path(args.provenance_file)) if args.provenance_file else None
        )
        peaks = load_peak_hours(settings, Path(args.dataset))
        with readonly.read_only_snapshot(settings) as snapshot:
            provenance = provenance_check.check(
                snapshot.session, settings, database_name=snapshot.database_name
            )
            if not provenance.passed:
                raise StartupRefused(
                    "the provenance check inside the snapshot says ABORT: "
                    + "; ".join(provenance.reasons)
                )
            if cutoff > snapshot.snapshot_time:
                raise StartupRefused("--cutoff is later than the database time; nothing scored")
            result = score(
                snapshot.session,
                settings,
                cutoff=cutoff,
                peak_hours=peaks,
                model_dir=settings.model_path,
            )
            snapshot_info = {
                "database_name": snapshot.database_name,
                "read_only_checks": snapshot.read_only_checks,
                "snapshot_time": iso(snapshot.snapshot_time),
                "provenance_in_snapshot": {
                    "result": "PASS",
                    "database": provenance.database_name,
                    "counts": dict(provenance.counts),
                },
            }
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except OperationalError:
        logger.error("the database could not be reached")
        print("the database could not be reached", flush=True)
        return EXIT_DATABASE_UNREACHABLE
    except KeyboardInterrupt:
        return EXIT_ERROR
    except Exception as exc:
        logger.error("the scorer failed: %s", describe_exception(exc))
        print(f"the scorer failed: {describe_exception(exc)}: {exc}", flush=True)
        return EXIT_ERROR

    run_info = {
        **snapshot_info,
        "cutoff_sgt": singapore_text(cutoff),
        "started_at": iso(started),
        "finished_at": iso(readonly.utc_now()),
        "provenance_standalone": standalone if standalone is not None else "not given",
        "pgoptions_read_only": "default_transaction_read_only=on"
        in os.environ.get("PGOPTIONS", "").replace(" ", ""),
        "dataset_for_peak_hours": str(Path(args.dataset)),
        "output_dir": str(folder),
        "code_sha256": readonly.code_hashes(),
    }
    try:
        write_outputs(result, folder, run_info=run_info)
    except Exception as exc:
        print(f"writing the files failed: {describe_exception(exc)}", flush=True)
        return EXIT_ERROR
    print(f"written: {folder}")
    print(
        f"cutoff {iso(cutoff)}; rows loaded {len(result.rows)}; rows scored {len(result.matched)}"
    )
    print(
        f"C-1 {result.c1.total()}; C-4 late rows {result.c4_late_rows}; C-5 {result.c5_rows}; "
        f"C-6 {result.c6_duplicate_groups} target(s), {result.c6_duplicate_rows} row(s)"
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
