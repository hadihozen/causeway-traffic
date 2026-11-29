"""Tests of one forecast cycle: app/serving/cycle.py
(Phase 7 contract, sections 12.3 to 12.6; test cases P7S-40 to P7S-55 and P7S-64 to P7S-66).

Two kinds of tests:

- Database-free tests (no mark). The registry, the live reader and the three
  repository calls of the cycle (cycle_exists, insert_prediction_rows,
  list_locations_with_pairs, all called through their modules, CV-8) are
  stand-ins. The stand-in artifacts hold a scripted predictor with MADE-UP
  outputs, the made-up calibration of forecast_fixtures and a made-up live table
  of 48 rows in the REQUIRED_TABLE_COLUMNS shape (features.window_inputs runs
  on it for real). They prove the rules with exact values: 32 rows for four
  modelled pairs, the paired estimates, the masked latest bucket, crossed wait
  bounds, the trend, the synthetic rule and the time checks.
- Database tests ("db"). The made-up run of the session fixtures is registered
  in the rolled-back test transaction and made serving with
  forecasters_repo.activate_forecaster directly (the winner rule of ACT-3 is
  the command's and is tested in test_p7_activate.py); made-up live rows are
  written with insert_madeup_live_window at MADEUP_ANCHOR; the REAL registry
  loads the artifacts with their sha256 and the REAL live reads build the
  inputs. now is MADEUP_NOW unless TST7-8 (c) applies.

Where a test needs a fixed confidence level it replaces the serving row's
metrics.coverage_caps and metrics.label_policy by made-up values in the test
transaction (the cycle reads them from the row, CYC-8, CYC-9). Every row
written here is MADE-UP or SYNTHETIC; nothing is a project result.
"""

import copy
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import psycopg.errors
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dataset import calendar_features
from app.forecasting import artifacts, features
from app.forecasting.predictors import HorizonOutput
from app.ml import forecast_artifacts, forecast_rules
from app.models import Location, ModelVersion, PredictionResult, TrafficRecord
from app.repositories import forecasters as forecasters_repo
from app.repositories import locations as locations_repo
from app.repositories import model_versions as model_versions_repo
from app.repositories import prediction_results as predictions_repo
from app.serving import cycle, live_inputs
from app.serving.cycle import run_forecast_cycle
from app.serving.live_inputs import PairLiveTable
from app.serving.registry import LittlesLawVersion, ModelRegistry, RegistryState, UsableVersion
from tests import factories
from tests.forecast_fixtures import (
    MADEUP_ANCHOR,
    MADEUP_DETECTOR_VERSION,
    MADEUP_NOW,
    MADEUP_PAIRS,
    MADEUP_REGIONS,
    TEST_DATABASE_NAME,
    MadeupFinalRun,
    insert_madeup_live_window,
    madeup_calibration_document,
    madeup_synthetic_run,
    make_demo_forecast_settings,
    make_forecast_settings,
    register_madeup_run,
)
from tests.ground_truth_fixtures import (
    MadeupValues,
    insert_madeup_series,
    madeup_confirmed_region,
    madeup_detector_version,
)

# Typed from the contract (CYC-6 to CYC-9, PAIR-2, LL7-3), not imported.
OBSERVED_PART: str = "observed class of the latest bucket (an observation, not a forecast)"
PATTERN_CAP: str = "capped LOW: historical pattern answer (ml_plan 9)"
COVERAGE_CAP: str = "capped LOW: test coverage further than two standard errors from 80%"
STALE_CAP: str = "capped LOW: latest frame older than 15 minutes"
SATURATED_CAP: str = "capped MEDIUM: saturated input"
DETECTOR_CAP: str = (
    "capped LOW: the active detector's detection settings differ from those of the training data"
)
NO_DETECTOR_CAP: str = "capped LOW: no active detector"
SYNTHETIC_PART: str = "UNAVAILABLE: model trained on synthetic data (demonstration)"
CROSSED_PART: str = "interval bounds crossed: not shown"
NO_ANSWER_PART: str = "no usable forecast: the model has no answer for this target time"
HORIZONS: tuple[int, ...] = (0, 30, 60, 120)
ALL_PAIRS: tuple[tuple[str, str], ...] = (
    ("WOODLANDS", "SG_TO_MY"),
    ("WOODLANDS", "MY_TO_SG"),
    ("TUAS", "SG_TO_MY"),
    ("TUAS", "MY_TO_SG"),
)
PAIRED: Mapping[str, str] = {"WOODLANDS": "JB_CIQ", "TUAS": "SECOND_LINK"}
LOCATION_IDS: Mapping[str, int] = {"WOODLANDS": 1, "TUAS": 2, "JB_CIQ": 3, "SECOND_LINK": 4}
MADEUP_VERSION: str = "madeup-p7-r20261120t010000"
NO_WAIT_POLICY: dict[str, Any] = {
    "stage": "final",
    "synthetic": False,
    "outcomes": [],
    "wait_enabled_pairs": [],
    "bands_passed": {},
}


def no_caps(pairs: Sequence[tuple[str, str]] = ALL_PAIRS) -> dict[str, Any]:
    """MADE-UP coverage caps: every class and wait cap false."""
    return {
        "classes": {str(minutes): False for minutes in HORIZONS},
        "waits": {
            forecast_rules.pair_key(*pair): {str(minutes): False for minutes in HORIZONS}
            for pair in pairs
        },
    }


# =====================================================================
# Database-free stand-ins
# =====================================================================
def madeup_scaler() -> dict[str, Any]:
    """A MADE-UP scaler.json document for every scaled feature."""
    entries = {}
    for name in features.SCALED_FEATURES:
        transform = "log1p" if name.endswith("_count") else "none"
        entries[name] = {"transform": transform, "mean": 1.0, "std": 2.0, "rows": 100}
    return {
        "fitted_on": "train",
        "ddof": 0,
        "features": entries,
        "empty_features": [],
        "constant_features": [],
    }


def madeup_table(
    pair: tuple[str, str],
    anchor: datetime = MADEUP_ANCHOR,
    *,
    missing: Sequence[int] = (),
    observed_class: str = "MODERATE",
) -> pd.DataFrame:
    """A MADE-UP 48-row live table in the REQUIRED_TABLE_COLUMNS shape (LIVE-1, LIVE-2).

    Past rows 0..23 hold made-up camera values and the class observed_class
    except the masked rows in `missing`; future rows 24..47 hold only the
    calendar and one-hot values with the four masks 1.
    """
    rows = live_inputs.LIVE_ROWS
    first = anchor - timedelta(minutes=5 * 23)
    starts = calendar_features.timeline_starts(first, rows)
    calendar = calendar_features.calendar_columns(starts)
    is_missing = np.ones(rows)
    is_missing[:24] = 0.0
    for index in missing:
        is_missing[index] = 1.0
    present = is_missing == 0.0
    columns: dict[str, Any] = {
        "bucket_start": calendar_features.format_utc_series(starts).to_numpy(dtype=object),
        "location_code": np.array([pair[0]] * rows, dtype=object),
        "direction": np.array([pair[1]] * rows, dtype=object),
        "local_date": calendar["local_date"].to_numpy(dtype=object),
        "congestion_class": np.where(present, observed_class, None).astype(object),
        "any_saturated": np.where(present, 0.0, np.nan),
        "wait_car_minutes": np.full(rows, np.nan),
    }
    columns["any_saturated"][24:] = 0.0
    for name in features.SCALED_FEATURES:
        columns[name] = np.where(present, 10.0, np.nan)
    for name in features.UNIT_FEATURES:
        columns[name] = np.where(present, 0.5, np.nan)
    columns["is_missing"] = is_missing
    columns["spacing_missing"] = is_missing.copy()
    columns["confidence_missing"] = is_missing.copy()
    columns["weather_missing"] = np.ones(rows)
    for name in features.CALENDAR_FEATURES:
        if name in calendar.columns:
            columns[name] = calendar[name].to_numpy(dtype=np.float64)
        else:
            columns[name] = np.zeros(rows)  # holiday and school flags 0, their masks 0
    for name, value in calendar_features.one_hot(*pair).items():
        if name in features.REQUIRED_TABLE_COLUMNS:
            columns[name] = np.full(rows, float(value))
    out = {}
    for name in features.REQUIRED_TABLE_COLUMNS:
        if features.REQUIRED_TABLE_DTYPES[name] == "str":
            out[name] = pd.Series(columns[name], dtype="str")
        else:
            out[name] = pd.Series(np.asarray(columns[name], dtype=np.float64), dtype="float64")
    return pd.DataFrame(out)


def madeup_live(
    pair: tuple[str, str],
    *,
    missing: Sequence[int] = (),
    is_usable: bool | None = None,
    reason: str | None = None,
    anchor_has_rows: bool = True,
    anchor_complete: bool | None = None,
    latest_observed_at: datetime | None = MADEUP_ANCHOR + timedelta(seconds=10),
    saturated: bool = False,
) -> PairLiveTable:
    """A MADE-UP PairLiveTable of one pair with its made-up table."""
    lookback = [1.0 if index in missing else 0.0 for index in range(24)]
    ok = features.lookback_is_usable(lookback) if is_usable is None else is_usable
    return PairLiveTable(
        location_code=pair[0],
        direction=pair[1],
        table=madeup_table(pair, missing=missing),
        regions_match=True,
        usable=ok,
        reason=None if ok else (reason or "inputs_fail_gap_rule"),
        latest_record_id=1000 + ALL_PAIRS.index(pair),
        latest_observed_at=latest_observed_at,
        anchor_has_rows=anchor_has_rows,
        anchor_complete=(23 not in missing) if anchor_complete is None else anchor_complete,
        latest_complete_saturated=saturated,
    )


class ScriptedPredictor:
    """A MADE-UP predictor: the same four outputs for every input (or per pair key)."""

    def __init__(
        self,
        model_type: str,
        outputs: Sequence[HorizonOutput],
        per_pair: Mapping[str, Sequence[HorizonOutput]] | None = None,
    ) -> None:
        self.model_type = model_type
        self.outputs = tuple(outputs)
        self.per_pair = dict(per_pair or {})
        self.seen: list[Any] = []

    def predict(self, inputs: Sequence[Any]) -> list[tuple[HorizonOutput, ...]]:
        answers = []
        for window in inputs:
            self.seen.append(window)
            key = forecast_rules.pair_key(*window.pair)
            answers.append(tuple(self.per_pair.get(key, self.outputs)))
        return answers


def four(probabilities: tuple[float, float, float, float] | None, wait: Any = None) -> list[Any]:
    """Four equal MADE-UP horizon outputs."""
    return [HorizonOutput(probabilities=probabilities, wait=wait) for _ in HORIZONS]


def standin_artifact(
    model_type: str,
    predictor: ScriptedPredictor,
    *,
    pairs: Sequence[tuple[str, str]] = ALL_PAIRS,
    wait_pairs: Sequence[str] = (),
    detection: Mapping[str, Any] | None = None,
) -> Any:
    """A MADE-UP stand-in of a LoadedArtifact with the attributes the cycle reads."""
    document = madeup_calibration_document(model_type, wait_pairs=wait_pairs)
    document["model_type"] = model_type
    return SimpleNamespace(
        metadata=SimpleNamespace(pairs=tuple(pairs), detection=detection),
        predictor=predictor,
        calibration=forecast_artifacts.parse_calibration(document),
        scaler=madeup_scaler(),
    )


def usable(
    version_id: int,
    model_type: str,
    artifact: Any,
    *,
    source: str = "real",
    metrics: Mapping[str, Any] | None = None,
    previous: bool = False,
    load_error: str | None = None,
) -> UsableVersion:
    """A MADE-UP UsableVersion of one role."""
    return UsableVersion(
        version_id=version_id,
        model_type=model_type,
        version=MADEUP_VERSION,
        training_data_source=source,
        metrics=metrics if metrics is not None else {"coverage_caps": no_caps()},
        hyperparameters={},
        artifact=artifact,
        load_error=load_error,
        is_previous_version=previous,
        failed_version="lstm/madeup-p7-r20261121t010000" if previous else None,
    )


class StandInRegistry:
    """Stands for ModelRegistry: refresh() returns a fixed made-up state."""

    def __init__(self, state: RegistryState) -> None:
        self.state = state
        self.refreshes = 0

    def refresh(self, session: Any) -> RegistryState:
        self.refreshes += 1
        return self.state


def state_of(
    serving: UsableVersion | None, historical: UsableVersion | None = None, **changes: Any
) -> RegistryState:
    """A MADE-UP registry state."""
    values: dict[str, Any] = {
        "serving": serving,
        "historical_average": historical,
        "littles_law": None,
        "active_detector_version": None,
        "active_detector_detection": None,
        "notes": (),
    }
    values.update(changes)
    return RegistryState(**values)


class FakeSession:
    """A session stand-in for the stand-in repositories (no database)."""

    def __init__(self, log: list[str]) -> None:
        self.log = log

    def __enter__(self) -> "FakeSession":
        return self

    def __exit__(self, *args: Any) -> None:
        self.log.append("close")

    def commit(self) -> None:
        self.log.append("commit")

    def rollback(self) -> None:
        self.log.append("rollback")

    def connection(self) -> Any:
        raise AssertionError("no connection is needed without a Little's Law version")


class Stored:
    """The stand-in repositories: what was inserted, and the session log."""

    def __init__(self) -> None:
        self.rows: list[Any] = []
        self.inserts = 0
        self.log: list[str] = []
        self.existing = False

    def session_factory(self) -> FakeSession:
        return FakeSession(self.log)

    def of(self, code: str, direction: str) -> list[Any]:
        """The inserted rows of one location and direction, in horizon order."""
        return sorted(
            (
                row
                for row in self.rows
                if row.location_id == LOCATION_IDS[code] and row.direction == direction
            ),
            key=lambda row: row.horizon_minutes,
        )


@pytest.fixture
def stored(monkeypatch: pytest.MonkeyPatch) -> Stored:
    """Replace the three repository calls of the cycle (through their modules)."""
    holder = Stored()

    def insert(session: Any, rows: Sequence[Any]) -> int:
        holder.inserts += 1
        holder.rows.extend(rows)
        return len(rows)

    monkeypatch.setattr(predictions_repo, "cycle_exists", lambda session, anchor: holder.existing)
    monkeypatch.setattr(predictions_repo, "insert_prediction_rows", insert)
    monkeypatch.setattr(
        locations_repo,
        "list_locations_with_pairs",
        lambda session: [
            (SimpleNamespace(id=number, code=code), None) for code, number in LOCATION_IDS.items()
        ],
    )
    return holder


def reader_of(tables: Mapping[tuple[str, str], PairLiveTable]) -> Callable[..., Any]:
    """A stand-in live reader that returns the given made-up tables."""
    calls: list[dict[str, Any]] = []

    def read(session: Any, **kwargs: Any) -> dict[tuple[str, str], PairLiveTable]:
        calls.append(kwargs)
        return {pair: tables[pair] for pair in kwargs["pairs"]}

    read.calls = calls  # type: ignore[attr-defined]
    return read


def run_standin(
    stored: Stored,
    state: RegistryState,
    tables: Mapping[tuple[str, str], PairLiveTable],
    *,
    now: datetime = MADEUP_NOW,
    anchor: datetime = MADEUP_ANCHOR,
    settings: Any = None,
) -> cycle.CycleResult:
    """One cycle with the stand-in registry, reader and repositories."""
    return run_forecast_cycle(
        stored.session_factory,  # type: ignore[arg-type]
        registry=StandInRegistry(state),  # type: ignore[arg-type]
        settings=settings if settings is not None else make_forecast_settings(),
        now=now,
        anchor=anchor,
        live_reader=reader_of(tables),
    )


LSTM_OUTPUTS: list[HorizonOutput] = [
    HorizonOutput(probabilities=(0.7, 0.2, 0.06, 0.04), wait=None),
    HorizonOutput(probabilities=(0.0, 0.0, 1.0, 0.0), wait=None),
    HorizonOutput(probabilities=(0.25, 0.5, 0.25, 0.0), wait=None),
    HorizonOutput(probabilities=(1.0, 0.0, 0.0, 0.0), wait=None),
]


def lstm_state(
    *, source: str = "real", pairs: Sequence[tuple[str, str]] = ALL_PAIRS, **changes: Any
) -> RegistryState:
    """A serving made-up lstm (id 3) with a made-up historical average (id 2)."""
    serving = usable(
        3,
        "lstm",
        standin_artifact("lstm", ScriptedPredictor("lstm", LSTM_OUTPUTS), pairs=pairs),
        source=source,
    )
    historical = usable(
        2,
        "historical_average",
        standin_artifact(
            "historical_average",
            ScriptedPredictor("historical_average", four((0.1, 0.6, 0.2, 0.1))),
            pairs=pairs,
        ),
        source=source,
    )
    return state_of(serving, historical, **changes)


# ---------------------------------------------------------------------
# CYC-1 (P7S-66): the time checks come before any session
# ---------------------------------------------------------------------
def no_session() -> Session:
    """A session factory that fails the test."""
    raise AssertionError("the time checks must come before any session")


@pytest.mark.parametrize(
    ("now", "anchor"),
    [
        (MADEUP_ANCHOR + timedelta(minutes=60, seconds=1), MADEUP_ANCHOR),
        (MADEUP_ANCHOR + timedelta(minutes=4, seconds=59), MADEUP_ANCHOR),
        (MADEUP_NOW, MADEUP_ANCHOR + timedelta(minutes=1)),
        (MADEUP_NOW.replace(tzinfo=None), MADEUP_ANCHOR),
        (MADEUP_NOW, MADEUP_ANCHOR.replace(tzinfo=None)),
    ],
    ids=["older_than_60_minutes", "bucket_not_ended", "off_boundary", "naive_now", "naive_anchor"],
)
def test_p7s_66_bad_times_are_a_value_error_before_any_session(
    now: datetime, anchor: datetime
) -> None:
    """P7S-66 (CYC-1): now - anchor > 60 min, an anchor whose bucket has not ended, an anchor off
    the 5-minute boundary and naive times are ValueErrors; no session is opened."""
    # Rule (contract CYC-1): no forecast is made for the past or for a running bucket.
    with pytest.raises(ValueError):
        run_forecast_cycle(
            no_session,  # type: ignore[arg-type]
            registry=StandInRegistry(state_of(None)),  # type: ignore[arg-type]
            settings=make_forecast_settings(),
            now=now,
            anchor=anchor,
        )


def test_an_anchor_exactly_60_minutes_old_is_accepted(stored: Stored) -> None:
    """CYC-1: now - anchor == 60 min is allowed (the bound is "> 60 min")."""
    result = run_standin(
        stored,
        lstm_state(),
        {pair: madeup_live(pair) for pair in ALL_PAIRS},
        now=MADEUP_ANCHOR + timedelta(minutes=60),
    )
    assert result.outcome == "written"


# ---------------------------------------------------------------------
# CYC-2 outcomes without a write (database-free)
# ---------------------------------------------------------------------
def test_an_existing_cycle_is_already_done_before_the_registry_is_read(stored: Stored) -> None:
    """CYC-2: cycle_exists(anchor) -> "already_done", no refresh, nothing written."""
    stored.existing = True
    registry = StandInRegistry(lstm_state())

    result = run_forecast_cycle(
        stored.session_factory,  # type: ignore[arg-type]
        registry=registry,  # type: ignore[arg-type]
        settings=make_forecast_settings(),
        now=MADEUP_NOW,
        anchor=MADEUP_ANCHOR,
        live_reader=reader_of({}),
    )

    assert result.outcome == "already_done"
    assert registry.refreshes == 0
    assert stored.inserts == 0


def test_no_serving_version_writes_nothing_and_reads_no_live_table(stored: Stored) -> None:
    """CYC-2 (roadmap "no serving version -> no forecast row"): no serving role -> outcome
    "no_serving_version", the live reader is not called, nothing written."""
    reader = reader_of({})

    result = run_forecast_cycle(
        stored.session_factory,  # type: ignore[arg-type]
        registry=StandInRegistry(state_of(None)),  # type: ignore[arg-type]
        settings=make_forecast_settings(),
        now=MADEUP_NOW,
        anchor=MADEUP_ANCHOR,
        live_reader=reader,
    )

    assert result.outcome == "no_serving_version"
    assert result.rows_written == 0
    assert reader.calls == []  # type: ignore[attr-defined]
    assert stored.inserts == 0


def test_an_active_historical_average_alone_is_not_a_serving_version(stored: Stored) -> None:
    """CYC-2 (roadmap "no serving version -> no forecast row"): no serving role but a loaded
    active historical average -> still "no_serving_version"; the fallback is only a fallback
    of a serving model, so no live table is read and nothing is written."""
    historical = lstm_state().historical_average
    reader = reader_of({pair: madeup_live(pair) for pair in ALL_PAIRS})

    # Rule (contract CYC-2): the active historical average never stands in for no serving row.
    result = run_forecast_cycle(
        stored.session_factory,  # type: ignore[arg-type]
        registry=StandInRegistry(state_of(None, historical)),  # type: ignore[arg-type]
        settings=make_forecast_settings(),
        now=MADEUP_NOW,
        anchor=MADEUP_ANCHOR,
        live_reader=reader,
    )

    assert result.outcome == "no_serving_version"
    assert result.rows_written == 0
    assert reader.calls == []  # type: ignore[attr-defined]
    assert stored.inserts == 0


def test_neither_artifact_loaded_is_no_serving_version_with_the_note(stored: Stored) -> None:
    """CYC-2: a serving row whose artifact is None and no loaded historical average ->
    "no_serving_version" with the note "no loadable forecaster"; nothing written."""
    serving = usable(3, "lstm", None, load_error="the sample check failed")
    result = run_standin(stored, state_of(serving, None), {})

    assert result.outcome == "no_serving_version"
    assert "no loadable forecaster" in result.notes
    assert stored.inserts == 0


def test_no_pair_with_rows_in_the_anchor_bucket_is_no_new_frames(stored: Stored) -> None:
    """CYC-2 (P7S-47 rule): no modelled pair has a row in the anchor bucket -> "no_new_frames"."""
    tables = {pair: madeup_live(pair, anchor_has_rows=False) for pair in ALL_PAIRS}

    result = run_standin(stored, lstm_state(), tables)

    assert result.outcome == "no_new_frames"
    assert stored.inserts == 0


@pytest.mark.parametrize(
    ("now", "outcome"),
    [
        (MADEUP_NOW, "waiting_for_frames"),  # 04:07:30 < 04:09:00
        (MADEUP_ANCHOR + timedelta(minutes=8, seconds=59), "waiting_for_frames"),
        (MADEUP_ANCHOR + timedelta(minutes=9), "written"),  # the deadline itself
    ],
)
def test_an_incomplete_anchor_bucket_waits_until_the_deadline(
    stored: Stored, now: datetime, outcome: str
) -> None:
    """CYC-2 (P7S-64 rule): one pair's anchor bucket is incomplete -> "waiting_for_frames" before
    anchor + 5 min + 2 x FORECAST_SETTLE_SECONDS (120 s: 04:09:00), "written" from then on."""
    tables = {pair: madeup_live(pair) for pair in ALL_PAIRS}
    tables[ALL_PAIRS[0]] = madeup_live(ALL_PAIRS[0], missing=(23,))

    result = run_standin(stored, lstm_state(), tables, now=now)

    assert result.outcome == outcome
    assert stored.inserts == (1 if outcome == "written" else 0)


# ---------------------------------------------------------------------
# Rows of a written cycle (database-free): 32 rows, paired estimates, real only when real
# ---------------------------------------------------------------------
def test_four_modelled_pairs_give_32_rows_in_one_insert(stored: Stored) -> None:
    """CYC-3, CYC-4, CYC-12, PAIR-1 ("up to 32 rows"): four modelled camera pairs -> 16
    camera rows (one per pair and horizon) and 16 paired rows, ONE insert, ONE commit, one
    generated_at, target_time = anchor + horizon."""
    result = run_standin(stored, lstm_state(), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    assert result.outcome == "written"
    assert result.rows_written == 32 == len(stored.rows)
    assert result.serving == f"lstm/{MADEUP_VERSION}"
    assert stored.inserts == 1
    assert stored.log.count("commit") == 1
    assert {row.generated_at for row in stored.rows} == {MADEUP_NOW}
    for code, direction in ALL_PAIRS:
        for checkpoint in (code, PAIRED[code]):
            rows = stored.of(checkpoint, direction)
            assert [row.horizon_minutes for row in rows] == list(HORIZONS)
            assert [row.target_time for row in rows] == [
                MADEUP_ANCHOR + timedelta(minutes=minutes) for minutes in HORIZONS
            ]


def test_malaysian_rows_are_always_paired_estimates_and_singapore_rows_never(
    stored: Stored,
) -> None:
    """PAIR-2, PAIR-3, FR-5: every JB_CIQ and SECOND_LINK row is method paired_estimate and
    copies the Singapore row's times, class, trend, version, record id and data source, with
    no waiting time, never HIGH (lowest(level, LOW)), basis "class only; paired estimate: ...";
    no WOODLANDS or TUAS row is paired_estimate."""
    run_standin(stored, lstm_state(), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    for code, direction in ALL_PAIRS:
        camera = stored.of(code, direction)
        paired = stored.of(PAIRED[code], direction)
        assert all(row.method == "lstm" for row in camera)
        for source, copy_row in zip(camera, paired, strict=True):
            assert copy_row.method == "paired_estimate"
            assert copy_row.generated_at == source.generated_at
            assert copy_row.target_time == source.target_time
            assert copy_row.horizon_minutes == source.horizon_minutes
            assert copy_row.congestion_level == source.congestion_level
            assert copy_row.trend == source.trend
            assert copy_row.model_version_id == source.model_version_id == 3
            assert copy_row.input_traffic_record_id == source.input_traffic_record_id
            assert copy_row.data_source == source.data_source == "real"
            assert copy_row.predicted_wait_minutes is None
            assert copy_row.wait_lower_minutes is None and copy_row.wait_upper_minutes is None
            assert copy_row.confidence_level != "HIGH"
            assert copy_row.confidence_basis == (
                f"class only; paired estimate: class copied from {code} in the same direction "
                f"(no camera at {PAIRED[code]}); capped LOW"
            )
        # The observed +0 row is HIGH at the camera, LOW at the paired checkpoint.
        assert camera[0].confidence_level == "HIGH"
        assert paired[0].confidence_level == "LOW"


def test_every_row_of_a_real_version_is_real_and_names_its_version(stored: Stored) -> None:
    """CYC-11: model_version_id, method and data_source come from the version used; a real
    version gives real rows; every row without a wait starts "class only"; trend NULL at +0."""
    run_standin(stored, lstm_state(), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    for row in stored.rows:
        assert row.data_source == "real"
        assert row.model_version_id == 3
        assert row.predicted_wait_minutes is None
        assert row.confidence_basis.startswith("class only; ")
        assert len(row.confidence_basis) <= 300
        if row.horizon_minutes == 0:
            assert row.trend is None


def test_a_synthetic_version_makes_every_row_synthetic_and_unavailable(stored: Stored) -> None:
    """CYC-9, CYC-11 (roadmap "a prediction is real only when its version is real"): a serving
    version trained on synthetic data -> every row synthetic and UNAVAILABLE with the basis
    part; the level may still be stored."""
    run_standin(
        stored,
        lstm_state(source="synthetic"),
        {pair: madeup_live(pair) for pair in ALL_PAIRS},
        settings=make_demo_forecast_settings(),
    )

    assert len(stored.rows) == 32
    for row in stored.rows:
        assert row.data_source == "synthetic"
        assert row.confidence_level == "UNAVAILABLE"
        assert SYNTHETIC_PART in row.confidence_basis
    assert stored.of("WOODLANDS", "SG_TO_MY")[0].congestion_level == "MODERATE"


def test_the_class_rows_follow_the_scripted_probabilities_and_the_calibration(
    stored: Stored,
) -> None:
    """CYC-6, CYC-7, CONF-4, CONF-5: +0 is the observed class (HIGH); +30 (0, 0, 1, 0) -> HIGH
    class, set {HIGH}, span 1, HIGH. +60 (0.25, 0.5, 0.25, 0), class MODERATE (argmax): with
    the pair's qhat 0.25 (n 30, made-up calibration) no class has 1 - p <= 0.25 -> empty set,
    span 0, LOW; another pair uses the pooled qhat 0.5 (n 100) -> set {MODERATE}, span 1,
    HIGH."""
    run_standin(stored, lstm_state(), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    woodlands = stored.of("WOODLANDS", "SG_TO_MY")
    assert woodlands[0].congestion_level == "MODERATE"
    assert woodlands[0].confidence_basis == f"class only; {OBSERVED_PART}"
    assert woodlands[1].congestion_level == "HIGH"
    assert woodlands[1].confidence_level == "HIGH"
    assert woodlands[2].congestion_level == "MODERATE"
    assert woodlands[2].confidence_level == "LOW"
    assert woodlands[2].confidence_basis == (
        "class only; calibrated class set spans 0 class(es) (calibration n=30)"
    )
    assert woodlands[3].congestion_level == "LOW"
    tuas = stored.of("TUAS", "MY_TO_SG")
    assert tuas[2].congestion_level == "MODERATE"
    assert tuas[2].confidence_level == "HIGH"
    assert tuas[2].confidence_basis == (
        "class only; calibrated class set spans 1 class(es) (calibration n=100, pooled)"
    )


def test_p7s_52_class_trends_against_the_observed_class(stored: Stored) -> None:
    """P7S-52 (CYC-10, CONF-11): current = observed MODERATE (1): +30 (0, 0, 1, 0) -> E 2.0
    "increasing"; +60 (0.25, 0.5, 0.25, 0) -> E 1.0 "stable"; +120 (1, 0, 0, 0) -> E 0.0
    "decreasing"; +0 NULL."""
    run_standin(stored, lstm_state(), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    trends = [row.trend for row in stored.of("WOODLANDS", "SG_TO_MY")]
    assert trends == [None, "increasing", "stable", "decreasing"]


def test_a_masked_latest_bucket_uses_the_models_plus_zero_and_its_argmax_for_the_trend(
    stored: Stored,
) -> None:
    """CYC-6, CYC-10 (masked latest bucket): with the anchor bucket masked (and the cycle past
    its deadline) +0 is the model's +0 output (LOW of (0.7, 0.2, 0.06, 0.04)), not an
    observation; the trend uses current = argmax of the +0 probabilities (LOW = 0): +60
    (0.25, 0.5, 0.25, 0) -> E 1.0 -> "increasing"."""
    tables = {pair: madeup_live(pair) for pair in ALL_PAIRS}
    tables[ALL_PAIRS[0]] = madeup_live(ALL_PAIRS[0], missing=(23,))

    run_standin(stored, lstm_state(), tables, now=MADEUP_ANCHOR + timedelta(minutes=10))

    rows = stored.of("WOODLANDS", "SG_TO_MY")
    assert rows[0].congestion_level == "LOW"
    assert OBSERVED_PART not in rows[0].confidence_basis
    assert rows[0].confidence_basis.startswith("class only; calibrated class set spans")
    assert rows[0].trend is None
    assert [row.trend for row in rows[1:]] == ["increasing", "increasing", "stable"]
    # The other pairs keep their observed +0 row.
    assert OBSERVED_PART in stored.of("TUAS", "MY_TO_SG")[0].confidence_basis


def test_a_horizon_without_an_answer_is_an_unavailable_row_without_level(stored: Stored) -> None:
    """CYC-7: probabilities None -> level NULL, UNAVAILABLE, the fixed basis part; the paired
    row of it is UNAVAILABLE too (no class to copy)."""
    outputs = [*LSTM_OUTPUTS[:3], HorizonOutput(probabilities=None, wait=None)]
    serving = usable(3, "lstm", standin_artifact("lstm", ScriptedPredictor("lstm", outputs)))

    run_standin(stored, state_of(serving), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    last = stored.of("WOODLANDS", "SG_TO_MY")[3]
    assert last.congestion_level is None
    assert last.confidence_level == "UNAVAILABLE"
    assert last.confidence_basis == f"class only; {NO_ANSWER_PART}"
    assert last.trend is None
    assert stored.of("JB_CIQ", "SG_TO_MY")[3].confidence_level == "UNAVAILABLE"


def test_inputs_failing_the_gap_rule_without_a_historical_average_give_unavailable_rows(
    stored: Stored,
) -> None:
    """CYC-5 (c): the serving artifact is loaded, the pair is not usable and no historical
    average is loaded -> four UNAVAILABLE rows (level NULL) of the serving version with the
    basis "class only; no usable forecast: inputs_fail_gap_rule"; listed as unavailable."""
    serving = usable(3, "lstm", standin_artifact("lstm", ScriptedPredictor("lstm", LSTM_OUTPUTS)))
    tables = {pair: madeup_live(pair) for pair in ALL_PAIRS}
    tables[ALL_PAIRS[0]] = madeup_live(ALL_PAIRS[0], missing=(5, 9, 13, 17, 21))

    result = run_standin(stored, state_of(serving, None), tables)

    rows = stored.of("WOODLANDS", "SG_TO_MY")
    assert [row.confidence_level for row in rows] == ["UNAVAILABLE"] * 4
    assert all(row.congestion_level is None for row in rows)
    assert all(row.method == "lstm" and row.model_version_id == 3 for row in rows)
    assert rows[0].confidence_basis == "class only; no usable forecast: inputs_fail_gap_rule"
    assert result.unavailable_pairs == ("WOODLANDS/SG_TO_MY",)
    assert result.fallback_pairs == ()


def test_the_historical_average_fallback_is_capped_low_and_named(stored: Stored) -> None:
    """CYC-5 (b), CYC-9: a pair failing the gap rule with a loaded HA -> the HA's rows
    (method historical_average, version 2), LOW at most, with the fallback cap part; the
    other pairs keep the serving model; never both sources for one horizon."""
    tables = {pair: madeup_live(pair) for pair in ALL_PAIRS}
    tables[ALL_PAIRS[0]] = madeup_live(ALL_PAIRS[0], missing=(5, 9, 13, 17, 21))

    result = run_standin(stored, lstm_state(), tables)

    rows = stored.of("WOODLANDS", "SG_TO_MY")
    assert len(rows) == 4
    assert all(row.method == "historical_average" and row.model_version_id == 2 for row in rows)
    assert all(row.confidence_level in ("LOW", "UNAVAILABLE") for row in rows)
    assert all(
        "capped LOW: historical average used as fallback (inputs_fail_gap_rule)"
        in row.confidence_basis
        for row in rows
    )
    assert all(row.method == "lstm" for row in stored.of("TUAS", "MY_TO_SG"))
    assert all(row.model_version_id == 2 for row in stored.of("JB_CIQ", "SG_TO_MY"))
    assert result.fallback_pairs == ("WOODLANDS/SG_TO_MY",)


def test_a_previous_version_in_use_is_capped_low_and_named(stored: Stored) -> None:
    """CYC-9, REGY-5: is_previous_version -> every non-UNAVAILABLE row LOW with
    "capped LOW: version <failed> could not be loaded; <old> still in use"."""
    serving = usable(
        3,
        "lstm",
        standin_artifact("lstm", ScriptedPredictor("lstm", LSTM_OUTPUTS)),
        previous=True,
        load_error="the sample check failed: the stored output was not reproduced",
    )

    run_standin(stored, state_of(serving), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    part = (
        "capped LOW: version lstm/madeup-p7-r20261121t010000 could not be loaded; "
        f"lstm/{MADEUP_VERSION} still in use"
    )
    rows = stored.of("WOODLANDS", "SG_TO_MY")
    assert all(row.confidence_level == "LOW" and part in row.confidence_basis for row in rows)


@pytest.mark.parametrize(
    ("observed_at", "capped"),
    [
        (MADEUP_NOW - timedelta(seconds=900), False),
        (MADEUP_NOW - timedelta(seconds=901), True),
        (None, True),
    ],
    ids=["exactly_900_s", "901_s", "no_frame"],
)
def test_the_stale_frame_cap(stored: Stored, observed_at: datetime | None, capped: bool) -> None:
    """CYC-9, CONF-9: latest frame None or older than 900 s at generated_at -> LOW."""
    tables = {pair: madeup_live(pair, latest_observed_at=observed_at) for pair in ALL_PAIRS}

    run_standin(stored, lstm_state(), tables)

    first = stored.of("WOODLANDS", "SG_TO_MY")[0]
    assert (STALE_CAP in first.confidence_basis) is capped
    assert first.confidence_level == ("LOW" if capped else "HIGH")


def test_a_saturated_latest_bucket_caps_medium(stored: Stored) -> None:
    """CYC-9: latest_complete_saturated -> MEDIUM at most, with its basis part."""
    tables = {pair: madeup_live(pair, saturated=True) for pair in ALL_PAIRS}

    run_standin(stored, lstm_state(), tables)

    rows = stored.of("WOODLANDS", "SG_TO_MY")
    assert rows[0].confidence_level == "MEDIUM"
    assert all(SATURATED_CAP in row.confidence_basis for row in rows)


WAIT_POLICY: dict[str, Any] = {
    "stage": "final",
    "synthetic": False,
    "outcomes": [],
    "wait_enabled_pairs": ["WOODLANDS/SG_TO_MY"],
    "bands_passed": {"WOODLANDS/SG_TO_MY": [2]},
}


def wait_state(outputs: Sequence[HorizonOutput]) -> RegistryState:
    """A serving made-up lstm whose metrics enable waits for WOODLANDS/SG_TO_MY in band 2."""
    artifact = standin_artifact(
        "lstm", ScriptedPredictor("lstm", outputs), wait_pairs=("WOODLANDS/SG_TO_MY",)
    )
    serving = usable(
        3, "lstm", artifact, metrics={"label_policy": WAIT_POLICY, "coverage_caps": no_caps()}
    )
    return state_of(serving)


def test_waits_are_shown_only_behind_the_label_policy_gate(stored: Stored) -> None:
    """CYC-8, WAIT-1: the enabled pair (band 2 = Singapore 12:00 to 18:00, the target hours of
    the made-up anchor) gets the CQR interval median 10, raw (8, 12), q 3 -> (5.0, 15.0);
    with the made-up wait classes (15, 30, 45) both bounds are LOW -> span 1, HIGH; the other
    pairs get NULL waits and "class only"; the paired rows never get a wait."""
    outputs = [
        HorizonOutput(probabilities=probabilities, wait=(8.0, 10.0, 12.0))
        for probabilities in [item.probabilities for item in LSTM_OUTPUTS]
    ]

    run_standin(stored, wait_state(outputs), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    enabled = stored.of("WOODLANDS", "SG_TO_MY")
    for row in enabled:
        assert row.predicted_wait_minutes == Decimal("10.0")
        assert row.wait_lower_minutes == Decimal("5.0")
        assert row.wait_upper_minutes == Decimal("15.0")
        assert not row.confidence_basis.startswith("class only")
    assert enabled[1].confidence_level == "HIGH"
    assert "calibrated wait interval spans 1 wait class(es) (calibration n=40)" in (
        enabled[1].confidence_basis
    )
    for code, direction in ALL_PAIRS[1:]:
        assert all(row.predicted_wait_minutes is None for row in stored.of(code, direction))
        assert all(
            row.confidence_basis.startswith("class only") for row in stored.of(code, direction)
        )
    assert all(row.predicted_wait_minutes is None for row in stored.of("JB_CIQ", "SG_TO_MY"))


def test_passed_bands_without_an_enabled_pair_show_no_wait(stored: Stored) -> None:
    """CYC-8, WAIT-1 (ml_plan 5): a pair that is NOT in wait_enabled_pairs gets no wait even
    when its bands are listed as passed and the model gives a wait; every row is "class
    only" (the label minimums decide, not the bands alone)."""
    outputs = [
        HorizonOutput(probabilities=item.probabilities, wait=(8.0, 10.0, 12.0))
        for item in LSTM_OUTPUTS
    ]
    state = wait_state(outputs)
    policy = dict(WAIT_POLICY, wait_enabled_pairs=[])
    serving = replace(state.serving, metrics={"label_policy": policy, "coverage_caps": no_caps()})

    # Rule (contract CYC-8): waits only for a pair of wait_enabled_pairs.
    run_standin(stored, state_of(serving), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    for code, direction in ALL_PAIRS:
        rows = stored.of(code, direction)
        assert len(rows) == 4
        assert all(row.predicted_wait_minutes is None for row in rows)
        assert all(row.wait_lower_minutes is None for row in rows)
        assert all(row.confidence_basis.startswith("class only") for row in rows)


def test_wait_trends_use_the_validation_mae_as_dead_band(stored: Stored) -> None:
    """CYC-10: waits at +0 (10) and at h with the made-up validation MAE 4.0: +30 median 20 ->
    "increasing", +60 median 12 -> "stable", +120 median 2 -> "decreasing"."""
    medians = (10.0, 20.0, 12.0, 2.0)
    outputs = [
        HorizonOutput(probabilities=item.probabilities, wait=(median - 1.0, median, median + 1.0))
        for item, median in zip(LSTM_OUTPUTS, medians, strict=True)
    ]

    run_standin(stored, wait_state(outputs), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    trends = [row.trend for row in stored.of("WOODLANDS", "SG_TO_MY")]
    assert trends == [None, "increasing", "stable", "decreasing"]


def test_p7s_51_crossed_wait_bounds_are_both_null_and_low(stored: Stored) -> None:
    """P7S-51 (CYC-8, CONF-8): raw (20, 15, 10) with q 3 -> lower 17 > upper 13 -> both bounds
    NULL, cap LOW, "interval bounds crossed: not shown"; the median stays."""
    outputs = [
        HorizonOutput(probabilities=item.probabilities, wait=(20.0, 15.0, 10.0))
        for item in LSTM_OUTPUTS
    ]

    run_standin(stored, wait_state(outputs), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    for row in stored.of("WOODLANDS", "SG_TO_MY"):
        assert row.predicted_wait_minutes == Decimal("15.0")
        assert row.wait_lower_minutes is None and row.wait_upper_minutes is None
        assert row.confidence_level == "LOW"
        assert CROSSED_PART in row.confidence_basis


def test_a_wait_coverage_cap_applies_to_wait_rows_not_the_class_cap(stored: Stored) -> None:
    """CYC-9: on a wait row the WAIT coverage cap applies (here true at +30 only), not the class
    cap (true everywhere)."""
    outputs = [
        HorizonOutput(probabilities=item.probabilities, wait=(8.0, 10.0, 12.0))
        for item in LSTM_OUTPUTS
    ]
    caps = no_caps()
    caps["classes"] = {str(minutes): True for minutes in HORIZONS}
    caps["waits"]["WOODLANDS/SG_TO_MY"]["30"] = True
    state = wait_state(outputs)
    serving = replace(state.serving, metrics={"label_policy": WAIT_POLICY, "coverage_caps": caps})

    run_standin(stored, state_of(serving), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    rows = stored.of("WOODLANDS", "SG_TO_MY")
    assert [COVERAGE_CAP in row.confidence_basis for row in rows] == [False, True, False, False]
    assert rows[1].confidence_level == "LOW"
    other = stored.of("TUAS", "MY_TO_SG")
    assert [COVERAGE_CAP in row.confidence_basis for row in other] == [False, True, True, True]


def test_no_coverage_cap_on_the_observed_plus_zero_row_even_with_a_wait(stored: Stored) -> None:
    """CYC-9 table, coverage row: "... (wait rows); not for an observed +0 row". The +0 row of
    a complete latest bucket is an observed row; with a wait shown on it and the wait cap of
    +0 true it still gets no coverage cap (the +30 row with the same cap does)."""
    outputs = [
        HorizonOutput(probabilities=item.probabilities, wait=(8.0, 10.0, 12.0))
        for item in LSTM_OUTPUTS
    ]
    caps = no_caps()
    caps["waits"]["WOODLANDS/SG_TO_MY"]["0"] = True
    caps["waits"]["WOODLANDS/SG_TO_MY"]["30"] = True
    state = wait_state(outputs)
    serving = replace(state.serving, metrics={"label_policy": WAIT_POLICY, "coverage_caps": caps})

    run_standin(stored, state_of(serving), {pair: madeup_live(pair) for pair in ALL_PAIRS})

    rows = stored.of("WOODLANDS", "SG_TO_MY")
    assert OBSERVED_PART in rows[0].confidence_basis
    # Rule (contract CYC-9): the coverage cap is "not for an observed +0 row".
    assert COVERAGE_CAP not in rows[0].confidence_basis
    assert COVERAGE_CAP in rows[1].confidence_basis


def test_a_pair_the_artifact_does_not_model_gets_no_row(stored: Stored) -> None:
    """CYC-13 (P7S-55 rule): an artifact of two pairs -> rows only for them and their paired
    checkpoints; a note names each unmodelled pair."""
    state = lstm_state(pairs=MADEUP_PAIRS)

    result = run_standin(stored, state, {pair: madeup_live(pair) for pair in ALL_PAIRS})

    assert result.rows_written == 16
    for code, direction in (("WOODLANDS", "MY_TO_SG"), ("TUAS", "SG_TO_MY")):
        assert stored.of(code, direction) == []
        assert stored.of(PAIRED[code], direction) == []
        assert any(note.startswith(f"{code}/{direction} is not modelled") for note in result.notes)


# =====================================================================
# Database tests on the registered made-up run
# =====================================================================
def run_rows(session: Session, final: MadeupFinalRun) -> dict[str, ModelVersion]:
    """The registered rows of the made-up run by type."""
    rows = {}
    for model_type in ("historical_average", "random_forest", "lstm"):
        row = model_versions_repo.get_version(
            session, model_type=model_type, version=final.run.version
        )
        assert row is not None
        rows[model_type] = row
    return rows


def arrange(
    session: Session,
    worker_sessions: Callable[[], Session],
    final: MadeupFinalRun,
    serving_type: str | None = "random_forest",
    *,
    neutral: bool = True,
) -> dict[str, ModelVersion]:
    """Register the made-up run; make serving_type serve with the HA of the same run.

    neutral=True replaces the serving row's coverage caps and label policy by MADE-UP
    values without caps and without waits, so a level is fixed by the rule under test.
    """
    register_madeup_run(worker_sessions, final)
    rows = run_rows(session, final)
    if serving_type is not None:
        assert forecasters_repo.activate_forecaster(
            session,
            new_id=int(rows[serving_type].id),
            new_ha_id=int(rows["historical_average"].id),
        )
        if neutral:
            set_metrics(session, rows[serving_type], coverage_caps=no_caps(MADEUP_PAIRS))
            set_metrics(session, rows[serving_type], label_policy=copy.deepcopy(NO_WAIT_POLICY))
    session.commit()
    return rows


def set_metrics(session: Session, row: ModelVersion, **changes: Any) -> None:
    """Replace keys of a row's metrics in the test transaction (a made-up state)."""
    row.metrics = {**dict(row.metrics), **changes}
    session.flush()


def live(session: Session, **kwargs: Any) -> dict[tuple[str, str], int]:
    """insert_madeup_live_window at MADEUP_ANCHOR, committed into the test transaction."""
    region_ids = insert_madeup_live_window(session, anchor=MADEUP_ANCHOR, **kwargs)
    session.commit()
    return region_ids


def registry_for(final: MadeupFinalRun, **overrides: Any) -> ModelRegistry:
    """A test-mode registry with the REAL loader on the made-up run's model folder."""
    values: dict[str, Any] = {
        "settings": make_forecast_settings(),
        "model_root": final.run.model_root,
        "database_name": TEST_DATABASE_NAME,
    }
    values.update(overrides)
    return ModelRegistry(**values)


def cycle_once(
    worker_sessions: Callable[[], Session],
    final: MadeupFinalRun,
    *,
    registry: ModelRegistry | None = None,
    now: datetime = MADEUP_NOW,
    **kwargs: Any,
) -> cycle.CycleResult:
    """One real cycle at MADEUP_ANCHOR."""
    return run_forecast_cycle(
        worker_sessions,
        registry=registry if registry is not None else registry_for(final),
        settings=kwargs.pop("settings", make_forecast_settings()),
        now=now,
        anchor=MADEUP_ANCHOR,
        **kwargs,
    )


def stored_rows(session: Session) -> list[tuple[str, PredictionResult]]:
    """Every prediction_results row as (location code, row), by code, direction, horizon, id."""
    session.expire_all()
    codes = {row.id: row.code for row in session.execute(select(Location)).scalars()}
    rows = list(session.execute(select(PredictionResult)).scalars())
    return sorted(
        ((codes[row.location_id], row) for row in rows),
        key=lambda item: (item[0], item[1].direction, item[1].horizon_minutes, item[1].id),
    )


def rows_of(session: Session, code: str, direction: str) -> list[PredictionResult]:
    """The stored forecast rows (not littles_law) of one location and direction."""
    return [
        row
        for found, row in stored_rows(session)
        if found == code and row.direction == direction and row.method != "littles_law"
    ]


def count_predictions(session: Session) -> int:
    """Every prediction_results row of the test transaction."""
    return int(session.execute(select(func.count()).select_from(PredictionResult)).scalar_one())


def latest_record_id(session: Session, region_id: int) -> int:
    """The id of the latest made-up traffic record of one region (LIVE-7)."""
    statement = (
        select(TrafficRecord.id)
        .where(TrafficRecord.camera_region_id == region_id)
        .order_by(TrafficRecord.observed_at.desc(), TrafficRecord.id.desc())
        .limit(1)
    )
    return int(session.execute(statement).scalar_one())


def non_observed(rows: Sequence[PredictionResult]) -> list[PredictionResult]:
    """The rows that are not an observed +0 row and have a level."""
    return [
        row
        for row in rows
        if OBSERVED_PART not in row.confidence_basis and row.confidence_level != "UNAVAILABLE"
    ]


@pytest.mark.db
def test_p7s_40_no_serving_version_writes_no_row(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-40 (CYC-2, roadmap test): registered but not activated, live rows present ->
    "no_serving_version", no prediction_results row."""
    arrange(db_session, worker_sessions, madeup_final_run, serving_type=None)
    live(db_session)

    # Rule (contract CYC-2): no serving version -> no forecast row.
    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "no_serving_version"
    assert result.rows_written == 0
    assert count_predictions(db_session) == 0


@pytest.mark.db
def test_p7s_41_a_cycle_writes_four_rows_per_pair_and_four_paired_rows(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-41 (CYC-3, CYC-4, CYC-11, PAIR-1): MADEUP_PAIRS -> 8 camera rows + 8 paired rows, one
    generated_at = now, target_time = anchor + h, the serving version, its method and data
    source, the latest record id of the pair, NULL waits with a "class only" basis."""
    rows = arrange(db_session, worker_sessions, madeup_final_run)
    region_ids = live(db_session)

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "written"
    assert result.rows_written == 16 == count_predictions(db_session)
    assert result.serving == f"random_forest/{madeup_final_run.run.version}"
    stored = stored_rows(db_session)
    assert {row.generated_at for _, row in stored} == {MADEUP_NOW}
    for code, direction in MADEUP_PAIRS:
        camera = rows_of(db_session, code, direction)
        paired = rows_of(db_session, PAIRED[code], direction)
        expected_record = latest_record_id(db_session, region_ids[(code, direction)])
        for group in (camera, paired):
            assert [row.horizon_minutes for row in group] == list(HORIZONS)
            assert [row.target_time for row in group] == [
                MADEUP_ANCHOR + timedelta(minutes=minutes) for minutes in HORIZONS
            ]
        for row in camera:
            assert row.method == "random_forest"
            assert row.model_version_id == rows["random_forest"].id
            assert row.data_source == "real"
            assert row.input_traffic_record_id == expected_record
            assert row.predicted_wait_minutes is None
            assert row.confidence_basis.startswith("class only; ")
        assert camera[0].trend is None


@pytest.mark.db
def test_p7s_42_malaysian_rows_are_paired_estimates_and_singapore_rows_never(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-42 (PAIR-2, PAIR-3, roadmap test): every JB_CIQ and SECOND_LINK row is
    paired_estimate with the Singapore row's version and record id, NULL waits, never HIGH;
    no WOODLANDS or TUAS row is paired_estimate."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)

    cycle_once(worker_sessions, madeup_final_run)

    for code, row in stored_rows(db_session):
        if code in ("JB_CIQ", "SECOND_LINK"):
            assert row.method == "paired_estimate"
            assert row.predicted_wait_minutes is None
            assert row.wait_lower_minutes is None and row.wait_upper_minutes is None
            assert row.confidence_level != "HIGH"
        else:
            assert row.method != "paired_estimate"
    for code, direction in MADEUP_PAIRS:
        for source, copy_row in zip(
            rows_of(db_session, code, direction),
            rows_of(db_session, PAIRED[code], direction),
            strict=True,
        ):
            assert copy_row.model_version_id == source.model_version_id
            assert copy_row.input_traffic_record_id == source.input_traffic_record_id
            assert copy_row.congestion_level == source.congestion_level
            assert copy_row.trend == source.trend


@pytest.mark.db
def test_p7s_43_horizon_zero_is_the_observed_class_with_high_confidence(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-43 (CYC-6): the anchor bucket is complete -> +0 holds the class of the live table's
    row 23, confidence HIGH (no cap applies to the neutral made-up state), trend NULL."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)
    artifact = artifacts.load_artifact(
        madeup_final_run.run.model_root / "random_forest" / madeup_final_run.run.version
    )
    tables = live_inputs.read_live_tables(
        db_session,
        anchor=MADEUP_ANCHOR,
        now=MADEUP_NOW,
        settings=make_forecast_settings(),
        artifact=artifact,
        pairs=MADEUP_PAIRS,
    )

    cycle_once(worker_sessions, madeup_final_run)

    for pair in MADEUP_PAIRS:
        zero = rows_of(db_session, *pair)[0]
        assert tables[pair].anchor_complete is True
        assert zero.congestion_level == tables[pair].table["congestion_class"].iloc[23]
        assert zero.confidence_level == "HIGH"
        assert zero.trend is None
        assert zero.confidence_basis == f"class only; {OBSERVED_PART}"


@pytest.mark.db
def test_p7s_44_a_second_cycle_for_the_same_anchor_is_already_done(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-44 (CYC-2, PRREPO-2): the same anchor again -> "already_done", no new row."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)
    registry = registry_for(madeup_final_run)
    cycle_once(worker_sessions, madeup_final_run, registry=registry)

    again = cycle_once(
        worker_sessions, madeup_final_run, registry=registry, now=MADEUP_NOW + timedelta(minutes=1)
    )

    assert again.outcome == "already_done"
    assert count_predictions(db_session) == 16


@pytest.mark.db
def test_p7s_45_inputs_failing_the_gap_rule_fall_back_to_the_historical_average(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-45 (CYC-5, CYC-9): five skipped buckets in the lookback -> every camera row comes
    from the HA (method historical_average, the HA id), LOW at most with the fallback cap
    part; exactly one row per pair and horizon (never both sources)."""
    rows = arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session, skip=(5, 9, 13, 17, 21))

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "written"
    assert set(result.fallback_pairs) == {forecast_rules.pair_key(*pair) for pair in MADEUP_PAIRS}
    for pair in MADEUP_PAIRS:
        camera = rows_of(db_session, *pair)
        assert [row.horizon_minutes for row in camera] == list(HORIZONS)
        for row in camera:
            assert row.method == "historical_average"
            assert row.model_version_id == rows["historical_average"].id
            assert row.confidence_level in ("LOW", "UNAVAILABLE")
            if row.confidence_level == "LOW":
                assert (
                    "capped LOW: historical average used as fallback (inputs_fail_gap_rule)"
                    in row.confidence_basis
                )
        assert all(
            row.model_version_id == rows["historical_average"].id
            for row in rows_of(db_session, PAIRED[pair[0]], pair[1])
        )
    assert count_predictions(db_session) == 16


@pytest.mark.db
def test_p7s_46_an_unloadable_serving_artifact_falls_back_with_serving_not_loadable(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-46 (CYC-5, REGY-5): the serving row's sha256 does not match its artifact and no
    previous artifact exists -> every camera row is an HA fallback row with the reason
    "serving_not_loadable"; the result names no serving model."""
    rows = arrange(db_session, worker_sessions, madeup_final_run)
    serving = rows["random_forest"]
    serving.hyperparameters = {
        **dict(serving.hyperparameters),
        "artifact_metadata_sha256": "0" * 64,
    }
    db_session.commit()
    live(db_session)

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "written"
    assert result.serving is None
    for pair in MADEUP_PAIRS:
        for row in rows_of(db_session, *pair):
            assert row.method == "historical_average"
            assert row.model_version_id == rows["historical_average"].id
            if row.confidence_level != "UNAVAILABLE":
                assert "(serving_not_loadable)" in row.confidence_basis


@pytest.mark.db
def test_p7s_47_no_row_in_the_anchor_bucket_is_no_new_frames(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-47 (CYC-2): the anchor bucket (index 23) has no row for any pair -> "no_new_frames"."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session, skip=(23,))

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "no_new_frames"
    assert count_predictions(db_session) == 0


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_p7s_48_a_synthetic_serving_version_writes_only_synthetic_unavailable_rows(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    tmp_path: Path,
) -> None:
    """P7S-48 (TST7-3; CYC-9, CYC-11, roadmap "a prediction is real only when its version is
    real"): the synthetic copy of FX-4 registered with demo-mode values and serving, a
    demo-mode registry, a stand-in live_reader (the made-up tables built by the REAL reads in
    test mode with the real made-up artifact) -> every row synthetic and UNAVAILABLE."""
    from app.serving.register import register_training_run

    # Rule (contract TST7-3): synthetic rows only inside the rolled-back transaction.
    synthetic = madeup_synthetic_run(madeup_final_run, tmp_path / "synthetic")
    register_training_run(
        worker_sessions,
        synthetic.final_run_dir,
        model_root=synthetic.model_root,
        evaluation_root=synthetic.evaluation_root,
        database_mode="demo",
        database_name=TEST_DATABASE_NAME,
    )
    rows = run_rows(db_session, madeup_final_run)
    assert forecasters_repo.activate_forecaster(
        db_session, new_id=int(rows["lstm"].id), new_ha_id=int(rows["historical_average"].id)
    )
    db_session.commit()
    live(db_session)
    real_artifact = artifacts.load_artifact(
        madeup_final_run.run.model_root / "lstm" / madeup_final_run.run.version
    )

    def madeup_reader(session: Session, **kwargs: Any) -> dict[tuple[str, str], PairLiveTable]:
        return live_inputs.read_live_tables(
            session,
            anchor=kwargs["anchor"],
            now=kwargs["now"],
            settings=make_forecast_settings(),
            artifact=real_artifact,
            pairs=kwargs["pairs"],
        )

    demo_settings = make_demo_forecast_settings()
    result = cycle_once(
        worker_sessions,
        madeup_final_run,
        registry=registry_for(
            madeup_final_run, settings=demo_settings, model_root=synthetic.model_root
        ),
        settings=demo_settings,
        live_reader=madeup_reader,
    )

    assert result.outcome == "written"
    assert result.rows_written == 16
    assert result.littles_law_rows == 0
    for _, row in stored_rows(db_session):
        assert row.data_source == "synthetic"
        assert row.confidence_level == "UNAVAILABLE"
        assert SYNTHETIC_PART in row.confidence_basis
        assert row.model_version_id in {rows["lstm"].id, rows["historical_average"].id}


@pytest.mark.db
@pytest.mark.parametrize(
    "case",
    ["stale", "saturated", "coverage", "other_detection", "same_detection_new_scoring", "none"],
)
def test_p7s_49_the_caps(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    case: str,
) -> None:
    """P7S-49 (CYC-9, F7-11): a stale latest frame -> LOW; a saturated latest complete bucket ->
    MEDIUM; a class coverage cap from the metrics -> LOW (not on the observed +0 row); an
    active detector with OTHER detection settings -> LOW; a NEW active detector with the SAME
    detection settings and another scoring -> no detector cap; no active detector -> LOW."""
    rows = arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session, saturated=(23,) if case == "saturated" else ())
    if case == "coverage":
        caps = no_caps(MADEUP_PAIRS)
        caps["classes"] = {str(minutes): True for minutes in HORIZONS}
        set_metrics(db_session, rows["random_forest"], coverage_caps=caps)
    if case in ("other_detection", "same_detection_new_scoring", "none"):
        detector = model_versions_repo.get_version(
            db_session, model_type="detector", version=MADEUP_DETECTOR_VERSION
        )
        assert detector is not None
        detector.is_active = False
        db_session.flush()
        if case == "other_detection":
            madeup_detector_version(
                db_session,
                version="madeup-detector-p7-other",
                detection_changes={"conf": 0.5},
                active=True,
            )
        elif case == "same_detection_new_scoring":
            madeup_detector_version(
                db_session,
                version="madeup-detector-p7-ref1",
                scoring={"madeup_scoring": "a made-up final scoring block"},
                active=True,
            )
    db_session.commit()
    now = MADEUP_ANCHOR + timedelta(minutes=20) if case == "stale" else MADEUP_NOW

    result = cycle_once(worker_sessions, madeup_final_run, now=now)

    assert result.outcome == "written"
    for pair in MADEUP_PAIRS:
        camera = rows_of(db_session, *pair)
        zero = camera[0]
        bases = [row.confidence_basis for row in camera if row.confidence_level != "UNAVAILABLE"]
        if case == "stale":
            assert zero.confidence_level == "LOW"
            assert all(STALE_CAP in basis for basis in bases)
        elif case == "saturated":
            assert zero.confidence_level == "MEDIUM"
            assert all(SATURATED_CAP in basis for basis in bases)
        elif case == "coverage":
            assert zero.confidence_level == "HIGH"
            assert COVERAGE_CAP not in zero.confidence_basis
            for row in non_observed(camera):
                assert row.confidence_level == "LOW"
                assert COVERAGE_CAP in row.confidence_basis
        elif case == "other_detection":
            assert zero.confidence_level == "LOW"
            assert all(DETECTOR_CAP in basis for basis in bases)
        elif case == "same_detection_new_scoring":
            assert zero.confidence_level == "HIGH"
            assert all(
                DETECTOR_CAP not in basis and NO_DETECTOR_CAP not in basis for basis in bases
            )
        else:
            assert zero.confidence_level == "LOW"
            assert all(NO_DETECTOR_CAP in basis for basis in bases)


@pytest.mark.db
def test_p7s_49_a_serving_historical_average_is_capped_low_except_the_observed_row(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-49 (CYC-9, O7-17): the historical average serving -> every row except the observed
    +0 row is LOW at most with "capped LOW: historical pattern answer (ml_plan 9)"; the
    observed +0 row keeps HIGH and has no pattern cap."""
    arrange(db_session, worker_sessions, madeup_final_run, serving_type="historical_average")
    live(db_session)

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "written"
    for pair in MADEUP_PAIRS:
        camera = rows_of(db_session, *pair)
        assert camera[0].confidence_level == "HIGH"
        assert PATTERN_CAP not in camera[0].confidence_basis
        rest = non_observed(camera)
        assert rest
        for row in rest:
            assert row.method == "historical_average"
            assert row.confidence_level == "LOW"
            assert PATTERN_CAP in row.confidence_basis


@pytest.mark.db
def test_p7s_50_waits_only_for_the_pair_the_final_policy_enables(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-50 (CYC-8, WAIT-1): a candidate whose final policy enables a pair serves (the
    precondition is asserted first); its policy is narrowed to ONE enabled pair (made-up
    state of the row). That pair gets a predicted wait at the target hours of a passed band
    (Singapore 12:00 to 14:00, band 2), each with an interval or the "crossed"/"no calibrated"
    part; the other pair and every paired row get NULL waits and "class only"."""
    candidates = {item["model_type"]: item for item in madeup_final_run.final_run["candidates"]}
    enabled_types = [
        model_type
        for model_type in ("random_forest", "lstm", "historical_average")
        if candidates[model_type]["label_policy"]["wait_enabled_pairs"]
    ]
    assert enabled_types, "precondition: a candidate of the made-up final run enables a pair"
    serving_type = enabled_types[0]
    policy = copy.deepcopy(candidates[serving_type]["label_policy"])
    pair_key = policy["wait_enabled_pairs"][0]
    assert 2 in policy["bands_passed"][pair_key], "precondition: band 2 passed for the pair"
    rows = arrange(db_session, worker_sessions, madeup_final_run, serving_type=serving_type)
    policy["wait_enabled_pairs"] = [pair_key]
    policy["bands_passed"] = {pair_key: policy["bands_passed"][pair_key]}
    set_metrics(db_session, rows[serving_type], label_policy=policy)
    db_session.commit()
    live(db_session)

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "written"
    enabled_pair = forecast_rules.split_pair_key(pair_key)
    camera = rows_of(db_session, *enabled_pair)
    with_wait = [row for row in camera if row.predicted_wait_minutes is not None]
    assert with_wait, "the enabled pair gets a predicted wait"
    for row in with_wait:
        assert not row.confidence_basis.startswith("class only")
        if row.wait_lower_minutes is None:
            assert row.wait_upper_minutes is None
            assert row.confidence_level in ("LOW", "UNAVAILABLE")
        else:
            assert row.wait_lower_minutes <= row.predicted_wait_minutes <= row.wait_upper_minutes
    for pair in MADEUP_PAIRS:
        if pair == enabled_pair:
            continue
        for row in rows_of(db_session, *pair):
            assert row.predicted_wait_minutes is None
            assert row.confidence_basis.startswith("class only")
    for code, row in stored_rows(db_session):
        if code in ("JB_CIQ", "SECOND_LINK"):
            assert row.predicted_wait_minutes is None


LITTLES_LAW_SETTINGS: dict[str, Any] = {
    "k": None,
    "recency_minutes": 30,
    "min_period_seconds": 300,
    "queue_window_minutes": 15,
    "max_change_fraction": 1000.0,  # made-up: wide, so the made-up queue is never "unstable"
}


@pytest.mark.db
@pytest.mark.parametrize(
    "count_age_minutes", [5, None, 60], ids=["recent_count", "no_count", "old_count"]
)
def test_p7s_53_a_littles_law_row_only_with_a_recent_count(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    count_age_minutes: int | None,
) -> None:
    """P7S-53 (LL7-1 to LL7-3, PAIR-4): an active made-up littles_law version (k null) and a
    made-up car count of 42 vehicles in 600 s ending at anchor + 5 min -> one row per camera
    pair at horizon 0: method littles_law, LOW, no level, no trend, no bounds, the visible
    stretch wait = mean cars of the buckets 03:50, 03:55, 04:00 (11, 12, 13 made-up cars)
    / 4.2 per minute = 2.857 -> 2.9 minutes; none for JB_CIQ or SECOND_LINK. Without a count,
    or with a made-up count that ended 50 minutes before the anchor (older than the made-up
    recency of 30 minutes, LL7-2), no Little's Law row (the forecast rows are still written)."""
    with_count = count_age_minutes is not None
    arrange(db_session, worker_sessions, madeup_final_run)
    littles = factories.make_model_version(
        db_session,
        model_type="littles_law",
        framework="none",
        is_active=True,
        hyperparameters=dict(LITTLES_LAW_SETTINGS),
    )
    live(db_session)
    if with_count:
        for code, direction in MADEUP_PAIRS:
            factories.make_throughput_observation(
                db_session,
                location_id=factories.get_location(db_session, code).id,
                direction=direction,
                travel_mode="car",
                observed_at=MADEUP_ANCHOR - timedelta(minutes=count_age_minutes),
                vehicles_counted=42,
                period_seconds=600,
            )
    db_session.commit()

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "written"
    littles_rows = [
        (code, row) for code, row in stored_rows(db_session) if row.method == "littles_law"
    ]
    if count_age_minutes != 5:
        # Rule (contract LL7-2): no recent count -> no Little's Law row.
        assert littles_rows == []
        assert result.littles_law_rows == 0
        assert result.rows_written == 16
        return
    assert result.littles_law_rows == 2
    assert result.rows_written == 18
    assert sorted((code, row.direction) for code, row in littles_rows) == sorted(MADEUP_PAIRS)
    for _code, row in littles_rows:
        assert row.horizon_minutes == 0
        assert row.target_time == MADEUP_ANCHOR
        assert row.predicted_wait_minutes == Decimal("2.9")
        assert row.wait_lower_minutes is None and row.wait_upper_minutes is None
        assert row.congestion_level is None
        assert row.trend is None
        assert row.confidence_level == "LOW"
        assert row.model_version_id == littles.id
        assert row.data_source == "real"
        assert row.confidence_basis == (
            "Little's Law visible-stretch estimate from a field count ending 04:05 UTC; "
            "not a measured waiting time"
        )


@pytest.mark.db
def test_p7s_54_a_failing_insert_leaves_no_row(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P7S-54 (CYC-12): the insert writes every row, then fails -> the whole cycle is rolled
    back and the error is raised again; no prediction_results row remains."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)
    real_insert = predictions_repo.insert_prediction_rows

    def insert_then_fail(session: Session, rows: Sequence[Any]) -> int:
        real_insert(session, rows)
        raise ValueError("made-up failure after the insert")

    monkeypatch.setattr(predictions_repo, "insert_prediction_rows", insert_then_fail)

    with pytest.raises(ValueError):
        cycle_once(worker_sessions, madeup_final_run)

    assert count_predictions(db_session) == 0


@pytest.mark.db
def test_p7s_55_a_pair_not_modelled_gets_no_row_and_no_paired_row(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-55 (CYC-13): live rows for all four camera pairs, an artifact that models two ->
    no row for WOODLANDS/MY_TO_SG, TUAS/SG_TO_MY or their paired checkpoints; notes say so."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session, pairs=tuple(MADEUP_REGIONS))

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.rows_written == 16
    for code, direction in (("WOODLANDS", "MY_TO_SG"), ("TUAS", "SG_TO_MY")):
        assert rows_of(db_session, code, direction) == []
        assert rows_of(db_session, PAIRED[code], direction) == []
        assert any(note.startswith(f"{code}/{direction} is not modelled") for note in result.notes)


def three_region_loader(final: MadeupFinalRun) -> Callable[..., Any]:
    """The REAL loader, with WOODLANDS/SG_TO_MY changed to expect THREE made-up regions.

    The artifact's references get two more made-up regions (copies of the first);
    nothing on disk changes.
    """
    extra_names = ("madeup_p7_extra_b", "madeup_p7_extra_c")

    def load(folder: Path, **kwargs: Any) -> Any:
        artifact = artifacts.load_artifact(folder, **kwargs)
        expected = dict(artifact.metadata.pair_regions_expected)
        expected["WOODLANDS/SG_TO_MY"] = 3
        regions = [dict(item) for item in artifact.references["regions"]]
        first = next(
            item for item in regions if item["region_key"] == "2701/madeup_p7_woodlands_sg_to_my"
        )
        for name in extra_names:
            regions.append({**first, "region_key": f"2701/{name}"})
        return replace(
            artifact,
            metadata=replace(artifact.metadata, pair_regions_expected=MappingProxyType(expected)),
            references={**dict(artifact.references), "regions": regions},
        )

    return load


class CameraRegionPair:
    """The two extra made-up regions of P7S-64."""

    def __init__(self, second: Any, third: Any) -> None:
        self.second = second
        self.third = third


def add_two_regions(session: Session, *, third_has_anchor: bool) -> CameraRegionPair:
    """Two more made-up confirmed regions on camera 2701 for SG_TO_MY with 24 buckets of rows;
    the third region's anchor bucket (index 23) is left out unless asked."""
    detector = model_versions_repo.get_version(
        session, model_type="detector", version=MADEUP_DETECTOR_VERSION
    )
    assert detector is not None
    made: list[Any] = []
    first = MADEUP_ANCHOR - timedelta(minutes=5 * 23)
    for name, skip in (
        ("madeup_p7_extra_b", ()),
        ("madeup_p7_extra_c", () if third_has_anchor else (23,)),
    ):
        region = madeup_confirmed_region(session, camera="2701", name=name, direction="SG_TO_MY")
        insert_madeup_series(
            session,
            region=region,
            version_id=int(detector.id),
            start=first,
            n_buckets=24,
            values=lambda index: MadeupValues(car=9, density=0.12, spacing=0.15, confidence=0.6),
            skip=skip,
            created_at=MADEUP_ANCHOR + timedelta(minutes=6),
        )
        made.append(region)
    session.commit()
    return CameraRegionPair(second=made[0], third=made[1])


@pytest.mark.db
def test_p7s_64_a_late_third_region_waits_then_writes_with_the_pair_complete(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-64 (CYC-2): WOODLANDS/SG_TO_MY with three confirmed regions (the artifact expects
    three) whose third region's anchor row is missing: at MADEUP_NOW (04:07:30, before the
    04:09:00 deadline) -> "waiting_for_frames", nothing written; the third row inserted and
    the cycle run again -> "written" with the pair complete (+0 is the observed class)."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)
    regions = add_two_regions(db_session, third_has_anchor=False)
    registry = registry_for(madeup_final_run, loader=three_region_loader(madeup_final_run))

    waiting = cycle_once(worker_sessions, madeup_final_run, registry=registry)

    assert waiting.outcome == "waiting_for_frames"
    assert count_predictions(db_session) == 0

    detector = model_versions_repo.get_version(
        db_session, model_type="detector", version=MADEUP_DETECTOR_VERSION
    )
    insert_madeup_series(
        db_session,
        region=regions.third,
        version_id=int(detector.id),
        start=MADEUP_ANCHOR,
        n_buckets=1,
        values=lambda index: MadeupValues(car=9, density=0.12, spacing=0.15, confidence=0.6),
        created_at=MADEUP_ANCHOR + timedelta(minutes=7),
    )
    db_session.commit()

    written = cycle_once(worker_sessions, madeup_final_run, registry=registry)

    assert written.outcome == "written"
    zero = rows_of(db_session, "WOODLANDS", "SG_TO_MY")[0]
    assert OBSERVED_PART in zero.confidence_basis


@pytest.mark.db
def test_p7s_64_after_the_deadline_the_cycle_writes_with_the_anchor_masked(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-64 (CYC-2, CYC-6; TST7-8 c): without the third row, at MADEUP_ANCHOR + 10 min ->
    "written"; the pair's +0 row is the model's answer (the anchor bucket is masked), while
    the complete pair keeps its observed +0 row."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)
    add_two_regions(db_session, third_has_anchor=False)
    registry = registry_for(madeup_final_run, loader=three_region_loader(madeup_final_run))

    result = cycle_once(
        worker_sessions,
        madeup_final_run,
        registry=registry,
        now=MADEUP_ANCHOR + timedelta(minutes=10),
    )

    assert result.outcome == "written"
    masked_zero = rows_of(db_session, "WOODLANDS", "SG_TO_MY")[0]
    assert OBSERVED_PART not in masked_zero.confidence_basis
    assert masked_zero.method == "random_forest"
    assert OBSERVED_PART in rows_of(db_session, "TUAS", "MY_TO_SG")[0].confidence_basis


class MadeupCheckViolation(psycopg.errors.CheckViolation):
    """A made-up CHECK violation whose diagnostics name a CHECK constraint."""

    diag = SimpleNamespace(constraint_name="ck_prediction_results_has_output")  # type: ignore[assignment]


class MadeupOtherUnique(psycopg.errors.UniqueViolation):
    """A made-up unique violation of ANOTHER constraint than the cycle key."""

    diag = SimpleNamespace(constraint_name="uq_madeup_other_constraint")  # type: ignore[assignment]


@pytest.mark.db
@pytest.mark.parametrize("error_class", [MadeupCheckViolation, MadeupOtherUnique])
def test_p7s_65_another_integrity_error_rolls_back_and_is_raised(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    monkeypatch: pytest.MonkeyPatch,
    error_class: type[Exception],
) -> None:
    """P7S-65 (CYC-12): an IntegrityError whose orig is a CHECK violation (or a unique
    violation of another constraint) -> rollback and raised again; never "already_done"."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)

    def failing(session: Session, rows: Sequence[Any]) -> int:
        raise IntegrityError("INSERT INTO prediction_results ...", {}, error_class())

    monkeypatch.setattr(predictions_repo, "insert_prediction_rows", failing)

    with pytest.raises(IntegrityError):
        cycle_once(worker_sessions, madeup_final_run)

    assert count_predictions(db_session) == 0


@pytest.mark.db
def test_p7s_65_the_cycle_unique_violation_is_already_done(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P7S-65 (CYC-12): a REAL UniqueViolation of uq_prediction_results_cycle_horizon_version
    (the same rows inserted twice, as a second writer would) -> rollback, "already_done",
    no row left."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)
    real_insert = predictions_repo.insert_prediction_rows

    def insert_twice(session: Session, rows: Sequence[Any]) -> int:
        real_insert(session, rows)
        return real_insert(session, rows)

    monkeypatch.setattr(predictions_repo, "insert_prediction_rows", insert_twice)

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "already_done"
    assert count_predictions(db_session) == 0


# =====================================================================
# Review fixes (fix step, 20 November 2026). MADE-UP rows; nothing is a result.
# =====================================================================
@pytest.mark.db
def test_rows_of_a_new_detector_with_other_settings_give_capped_fallback_rows(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """CYC-2, CYC-5, CYC-9 (review fix): the owner activates a detector with OTHER detection
    settings and every live row comes from it -> the cycle still runs ("written", not
    "no_new_frames"): the lookback fails the gap rule, the historical-average fallback
    answers, capped LOW with the detector-difference basis part; the note names the cause."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)
    old = model_versions_repo.get_version(
        db_session, model_type="detector", version=MADEUP_DETECTOR_VERSION
    )
    assert old is not None
    old.is_active = False
    db_session.flush()
    new_id = madeup_detector_version(
        db_session,
        version="madeup-detector-p7-other",
        detection_changes={"conf": 0.5},
        active=True,
    )
    db_session.execute(update(TrafficRecord).values(detector_model_version_id=new_id))
    db_session.commit()

    result = cycle_once(worker_sessions, madeup_final_run)

    assert result.outcome == "written"
    assert cycle.DETECTOR_DIFF_NOTE in result.notes
    assert sorted(result.fallback_pairs) == sorted(
        forecast_rules.pair_key(*pair) for pair in MADEUP_PAIRS
    )
    for pair in MADEUP_PAIRS:
        camera = rows_of(db_session, *pair)
        assert len(camera) == 4
        assert all(row.method == "historical_average" for row in camera)
        assert all(row.confidence_level in ("LOW", "UNAVAILABLE") for row in camera)
        for row in camera:
            if row.confidence_level != "UNAVAILABLE":
                # The basis is cut at 300 characters (CONF-12); the detector part starts it.
                assert DETECTOR_CAP in row.confidence_basis or (
                    DETECTOR_CAP[:28] in row.confidence_basis
                    and row.confidence_basis.endswith("...")
                )
            assert row.input_traffic_record_id is None


@pytest.mark.db
def test_a_pair_whose_regions_changed_does_not_hold_the_cycle_until_the_deadline(
    db_session: Session, worker_sessions: Callable[[], Session], madeup_final_run: MadeupFinalRun
) -> None:
    """CYC-2 (review fix): WOODLANDS/SG_TO_MY gets two more confirmed regions the artifact does
    not know (regions_changed) -> at MADEUP_NOW, BEFORE the waiting deadline, the cycle writes
    at once (waiting cannot complete such a pair); the pair is answered by the fallback."""
    arrange(db_session, worker_sessions, madeup_final_run)
    live(db_session)
    add_two_regions(db_session, third_has_anchor=False)

    result = cycle_once(worker_sessions, madeup_final_run)

    assert MADEUP_NOW < MADEUP_ANCHOR + timedelta(minutes=5, seconds=240)
    assert result.outcome == "written"
    assert "WOODLANDS/SG_TO_MY" in result.fallback_pairs
    assert OBSERVED_PART in rows_of(db_session, "TUAS", "MY_TO_SG")[0].confidence_basis


@pytest.mark.parametrize(
    ("active", "note"),
    [(None, "NO_DETECTOR_NOTE"), ({"conf": 0.9}, "DETECTOR_DIFF_NOTE"), ({"conf": 0.25}, None)],
    ids=["no_active_detector", "other_settings", "same_settings"],
)
def test_the_detector_state_is_named_in_the_notes(
    stored: Stored, active: dict[str, Any] | None, note: str | None
) -> None:
    """CYC-9 (review fix): a serving artifact with detection settings -> the cycle notes say
    when no detector is active or its settings differ (also for "no_new_frames")."""
    artifact = standin_artifact(
        "lstm", ScriptedPredictor("lstm", LSTM_OUTPUTS), detection={"conf": 0.25}
    )
    state = state_of(usable(3, "lstm", artifact), active_detector_detection=active)
    tables = {pair: madeup_live(pair, anchor_has_rows=False) for pair in ALL_PAIRS}

    result = run_standin(stored, state, tables)

    assert result.outcome == "no_new_frames"
    named = {cycle.NO_DETECTOR_NOTE, cycle.DETECTOR_DIFF_NOTE} & set(result.notes)
    assert named == (set() if note is None else {getattr(cycle, note)})


def test_demo7_2_no_littles_law_row_in_demonstration_mode(
    stored: Stored, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DEMO7-2: demonstration settings, a synthetic serving model and an ACTIVE made-up
    littles_law version with a recent made-up count -> the estimate is asked with
    demo_mode=True and no Little's Law row is written (every row synthetic, UNAVAILABLE)."""
    version = LittlesLawVersion(
        version_id=9,
        version="madeup-littles-law-p7",
        training_data_source="synthetic",
        k=None,
        recency_minutes=30,
        min_period_seconds=60,
        queue_window_minutes=15,
        max_change_fraction=0.5,
    )
    state = lstm_state(source="synthetic", littles_law=version)
    tables = {pair: madeup_live(pair) for pair in ALL_PAIRS}
    count = SimpleNamespace(
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        observed_at=MADEUP_ANCHOR,
        period_seconds=600,
        vehicles_counted=120,
        travel_mode="car",
    )
    monkeypatch.setattr(
        cycle.throughput_repo, "counts_ended_between", lambda session, **kwargs: [count]
    )
    monkeypatch.setattr(FakeSession, "connection", lambda self: None)
    monkeypatch.setattr(cycle.reads, "snapshot_time", lambda connection: MADEUP_NOW)
    seen: list[bool] = []
    real_estimate = cycle.littles_law.estimate

    def spy(**kwargs: Any) -> Any:
        seen.append(bool(kwargs["demo_mode"]))
        return real_estimate(**kwargs)

    monkeypatch.setattr(cycle.littles_law, "estimate", spy)

    result = run_standin(stored, state, tables, settings=make_demo_forecast_settings())

    assert result.outcome == "written"
    assert seen and all(seen)
    assert result.littles_law_rows == 0
    assert not any(row.method == "littles_law" for row in stored.rows)
    assert all(row.data_source == "synthetic" for row in stored.rows)
    assert all(row.confidence_level == "UNAVAILABLE" for row in stored.rows)
