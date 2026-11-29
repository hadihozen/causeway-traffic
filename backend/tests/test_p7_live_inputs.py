"""Tests of the live bucket table of the worker: app/serving/live_inputs.py
(Phase 7 contract, section 12.2; test cases P7S-30 to P7S-37 of section 15.5).

Every test needs PostgreSQL ("db"): the made-up rows are written into the
rolled-back test transaction with insert_madeup_live_window (FX-3) or, for the
"same feature code" proof, with ground_truth_fixtures.insert_madeup_series over
eight days and the Phase 6 builder in test mode into tmp_path. The live reads are
cut at the DATABASE clock (LIVE-3; TST7-8): the test database's now() is the real
time of the run, later than every made-up created_at.

read_live_tables uses only five attributes of the artifact (LIVE-10); most tests
pass the REAL made-up artifact of the session run, P7S-30 a stand-in built from
the built dataset's own files. Every value is MADE-UP; nothing is a result.
"""

import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.dataset import build as build_module
from app.dataset import calendar_features
from app.forecasting import artifacts, features
from app.forecasting import dataset as dataset_module
from app.ml import forecast_rules, safe_json
from app.models import TrafficRecord
from app.repositories import model_versions as model_versions_repo
from app.serving import live_inputs
from app.serving.live_inputs import PairLiveTable
from tests.forecast_fixtures import (
    MADEUP_ANCHOR,
    MADEUP_DETECTOR_VERSION,
    MADEUP_NOW,
    MADEUP_PAIRS,
    MADEUP_REGIONS,
    MadeupFinalRun,
    insert_madeup_live_window,
    make_forecast_settings,
)
from tests.ground_truth_fixtures import (
    MADEUP_TODAY,
    MadeupValues,
    insert_madeup_series,
    insert_madeup_weather,
    madeup_build_request,
    madeup_confirmed_region,
    madeup_detector_version,
)

pytestmark = pytest.mark.db

WOODLANDS: tuple[str, str] = ("WOODLANDS", "SG_TO_MY")
TUAS: tuple[str, str] = ("TUAS", "MY_TO_SG")
MASKS: tuple[str, ...] = ("is_missing", "spacing_missing", "confidence_missing", "weather_missing")
# The columns a future row (24 to 47) fills (LIVE-2); every other column is empty.
FILLED_IN_FUTURE: frozenset[str] = frozenset(
    {
        "bucket_start",
        "location_code",
        "direction",
        "local_date",
        "any_saturated",
        *MASKS,
        *features.CALENDAR_FEATURES,
        *features.ONE_HOT_FEATURES,
    }
)
CAMERA_VALUE_COLUMNS: tuple[str, ...] = (
    *features.SCALED_FEATURES[:8],
    *features.UNIT_FEATURES,
)
BUILD_START: datetime = datetime(2026, 8, 31, 16, 0, tzinfo=UTC)  # 1 Sep 00:00 Singapore
BUILD_BUCKETS: int = 2304  # 8 days x 288


def made_up_artifact(final: MadeupFinalRun) -> Any:
    """The REAL made-up random forest artifact of the session run (sha256-checked)."""
    return artifacts.load_artifact(final.run.model_root / "random_forest" / final.run.version)


def read(session: Session, artifact: Any, *, now: datetime = MADEUP_NOW, **kwargs: Any) -> dict:
    """read_live_tables at MADEUP_ANCHOR for the made-up pairs in test mode."""
    values: dict[str, Any] = {
        "anchor": MADEUP_ANCHOR,
        "now": now,
        "settings": make_forecast_settings(),
        "artifact": artifact,
        "pairs": MADEUP_PAIRS,
    }
    values.update(kwargs)
    return live_inputs.read_live_tables(session, **values)


def window(session: Session, **kwargs: Any) -> dict[tuple[str, str], int]:
    """insert_madeup_live_window at MADEUP_ANCHOR, committed into the test transaction."""
    region_ids = insert_madeup_live_window(session, anchor=MADEUP_ANCHOR, **kwargs)
    session.commit()
    return region_ids


def is_empty(value: Any) -> bool:
    """True for a missing value (NaN or a missing text)."""
    return value is None or (isinstance(value, float) and math.isnan(value)) or pd.isna(value)


# ---------------------------------------------------------------------
# P7S-30: the same feature code as the dataset builder (LIVE-8)
# ---------------------------------------------------------------------
def madeup_build_values(index: int) -> MadeupValues:
    """Made-up test input of the 8-day series: counts and density that rise and fall."""
    cars = 2 + (index * 7) % 23
    return MadeupValues(
        car=cars,
        motorcycle=index % 3,
        bus=1 if index % 11 == 0 else 0,
        density=round(0.05 + cars / 60.0, 4),
        spacing=round(0.3 - cars / 200.0, 4) if cars >= 3 else None,
        confidence=0.6,
    )


def test_p7s_30_the_live_table_equals_the_builders_buckets_csv(
    db_session: Session, tmp_path: Path
) -> None:
    """P7S-30 (LIVE-8, LIVE-1, LIVE-4, LIVE-5): made-up rows for 8 days, the Phase 6 builder in
    test mode into tmp_path; then read_live_tables for an anchor inside the range with an
    artifact whose copies are that dataset's files: every REQUIRED_TABLE_COLUMNS value of rows
    0 .. 23 equals the buckets.csv row of the same bucket (floats within 1e-9)."""
    version_id = madeup_detector_version(db_session, version=MADEUP_DETECTOR_VERSION, active=True)
    camera, name = MADEUP_REGIONS[WOODLANDS]
    region = madeup_confirmed_region(db_session, camera=camera, name=name, direction=WOODLANDS[1])
    inserted = insert_madeup_series(
        db_session,
        region=region,
        version_id=version_id,
        start=BUILD_START,
        n_buckets=BUILD_BUCKETS,
        values=madeup_build_values,
    )
    assert inserted == BUILD_BUCKETS
    db_session.commit()
    result = build_module.run_build(
        db_session.connection(),
        madeup_build_request(name="madeup_p7_live"),
        settings=make_forecast_settings(),
        output_root=tmp_path,
        today=MADEUP_TODAY,
        command_line=["madeup"],
    )
    folder = result.output_dir
    assert folder == tmp_path / "madeup_p7_live"
    buckets = pd.read_csv(
        folder / "buckets.csv",
        dtype=dict(dataset_module.BUCKET_DTYPES),
        keep_default_na=False,
        na_values=[""],
    )
    thresholds = safe_json.read_json_file(folder / "class_thresholds.json")
    manifest = safe_json.read_json_file(folder / "manifest.json")
    key = forecast_rules.pair_key(*WOODLANDS)
    item = next(
        entry
        for entry in thresholds["pairs"]
        if (entry["location_code"], entry["direction"]) == WOODLANDS
    )
    assert item["status"] == "ok", "precondition: the made-up series gives class thresholds"
    pair_rows = buckets.loc[
        (buckets["location_code"] == WOODLANDS[0]) & (buckets["direction"] == WOODLANDS[1])
    ]
    standin = SimpleNamespace(
        references=safe_json.read_json_file(folder / "references.json"),
        metadata=SimpleNamespace(
            pair_thresholds=MappingProxyType({key: tuple(item["thresholds"])}),
            pair_regions_expected=MappingProxyType(
                {key: int(pair_rows["regions_expected"].iloc[0])}
            ),
            detector_versions=(MADEUP_DETECTOR_VERSION,),
            detection=manifest["detection_configuration"]["detection"],
        ),
    )
    anchor = BUILD_START + timedelta(minutes=5 * 1000)

    tables = live_inputs.read_live_tables(
        db_session,
        anchor=anchor,
        now=anchor + timedelta(minutes=10),
        settings=make_forecast_settings(),
        artifact=standin,
        pairs=[WOODLANDS],
    )

    live = tables[WOODLANDS].table.iloc[:24].reset_index(drop=True)
    expected = pair_rows.loc[pair_rows["bucket_start"].isin(live["bucket_start"])].reset_index(
        drop=True
    )
    assert len(expected) == 24
    assert list(expected["bucket_start"]) == list(live["bucket_start"])
    for column in features.REQUIRED_TABLE_COLUMNS:
        if features.REQUIRED_TABLE_DTYPES[column] == "float64":
            # buckets.csv keeps 10 significant digits (the builder's "%.10g", CV6-3), so
            # the live value written in that same format must give exactly the stored value.
            as_stored = np.array(
                [
                    float(f"{value:.10g}") if math.isfinite(value) else np.nan
                    for value in live[column].to_numpy(dtype=np.float64)
                ]
            )
            assert np.array_equal(
                as_stored,
                expected[column].to_numpy(dtype=np.float64, na_value=np.nan),
                equal_nan=True,
            ), column
        else:
            assert [None if is_empty(v) else v for v in live[column]] == [
                None if is_empty(v) else v for v in expected[column]
            ], column
    assert tables[WOODLANDS].usable is True


# ---------------------------------------------------------------------
# P7S-31: the future rows and the table shape (LIVE-1, LIVE-2)
# ---------------------------------------------------------------------
def test_p7s_31_the_table_shape_and_the_24_future_rows(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-31 (LIVE-1, LIVE-2): 48 rows in time order, row 23 the anchor; columns and dtypes
    exactly REQUIRED_TABLE_COLUMNS / REQUIRED_TABLE_DTYPES; future rows: the four masks 1,
    any_saturated 0.0, the calendar values of their own bucket, the holiday and school values
    of their date, the pair's one-hots, every other column empty."""
    window(db_session)

    tables = read(db_session, made_up_artifact(madeup_final_run))

    for pair in MADEUP_PAIRS:
        table = tables[pair].table
        assert list(table.columns) == list(features.REQUIRED_TABLE_COLUMNS)
        for column in table.columns:
            if features.REQUIRED_TABLE_DTYPES[column] == "str":
                assert pd.api.types.is_string_dtype(table[column]), column
            else:
                assert table[column].dtype == np.float64, column
        starts = calendar_features.timeline_starts(MADEUP_ANCHOR - timedelta(minutes=115), 48)
        assert list(table["bucket_start"]) == list(calendar_features.format_utc_series(starts))
        assert table["bucket_start"].iloc[23] == "2026-11-20T04:00:00Z"
        calendar = calendar_features.calendar_columns(starts)
        future = table.iloc[24:]
        for mask in MASKS:
            assert (future[mask] == 1.0).all(), mask
        assert (future["any_saturated"] == 0.0).all()
        for column in ("hour_sin", "hour_cos", "dow_sin", "dow_cos", "is_weekend"):
            assert np.allclose(future[column], calendar[column].iloc[24:], atol=1e-12), column
        for column in features.CALENDAR_FEATURES:
            if column.startswith(("is_public", "holiday", "is_school", "school")):
                assert (
                    list(future[column].fillna(-1.0))
                    == [float(np.nan_to_num(table[column].iloc[23], nan=-1.0))] * 24
                ), column
        assert (future["holiday_missing_sg"] == 0.0).all()  # 2026 is a loaded holiday year
        assert (future["holiday_missing_my"] == 0.0).all()
        for column, value in calendar_features.one_hot(*pair).items():
            if column in table.columns:
                assert (future[column] == float(value)).all(), column
        for column in features.REQUIRED_TABLE_COLUMNS:
            if column not in FILLED_IN_FUTURE:
                assert all(is_empty(value) for value in future[column]), column


# ---------------------------------------------------------------------
# P7S-32, P7S-33, P7S-36: missing buckets, the gap rule, changed regions (LIVE-5, LIVE-6)
# ---------------------------------------------------------------------
def test_p7s_32_a_skipped_bucket_stays_missing_and_is_never_filled(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-32 (LIVE-5, LIVE-6): bucket 10 without rows -> is_missing 1, spacing and confidence
    masks 1, every camera value and the class empty (not carried forward); one missing bucket
    keeps the pair usable."""
    window(db_session, skip=(10,))

    live = read(db_session, made_up_artifact(madeup_final_run))[WOODLANDS]

    row = live.table.iloc[10]
    assert row["is_missing"] == 1.0
    assert row["spacing_missing"] == 1.0 and row["confidence_missing"] == 1.0
    assert all(is_empty(row[column]) for column in CAMERA_VALUE_COLUMNS)
    assert is_empty(row["congestion_class"])
    assert live.table["is_missing"].iloc[:24].sum() == 1.0
    assert live.usable is True and live.reason is None


def test_p7s_32_five_skipped_buckets_fail_the_gap_rule(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-32 (LIVE-6, FEAT-5): five missing buckets in the lookback -> usable False with the
    reason "inputs_fail_gap_rule"; the regions still match."""
    window(db_session, skip=(5, 9, 13, 17, 21))

    tables = read(db_session, made_up_artifact(madeup_final_run))

    for pair in MADEUP_PAIRS:
        assert tables[pair].usable is False
        assert tables[pair].reason == "inputs_fail_gap_rule"
        assert tables[pair].regions_match is True
        assert tables[pair].table["is_missing"].iloc[:24].sum() == 5.0


def test_p7s_33_a_second_confirmed_region_masks_every_past_row(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-33 (LIVE-6, IN-3): a second confirmed region on WOODLANDS/SG_TO_MY (the artifact
    expects one) -> regions_match False, usable False, "regions_changed"; every past row is a
    masked bucket (is_missing, spacing_missing, confidence_missing 1, every camera value and
    the class empty); weather comes from the weather join as usual (equal to the TUAS pair of
    the same country); the other pair is unchanged."""
    window(db_session)
    madeup_confirmed_region(
        db_session, camera="2701", name="madeup_p7_second_region", direction="SG_TO_MY"
    )
    insert_madeup_weather(db_session, area="SG", start=MADEUP_ANCHOR - timedelta(hours=3), count=16)
    db_session.commit()

    tables = read(db_session, made_up_artifact(madeup_final_run))

    changed = tables[WOODLANDS]
    assert changed.regions_match is False
    assert changed.usable is False
    assert changed.reason == "regions_changed"
    past = changed.table.iloc[:24]
    for mask in ("is_missing", "spacing_missing", "confidence_missing"):
        assert (past[mask] == 1.0).all(), mask
    for column in (*CAMERA_VALUE_COLUMNS, "congestion_class"):
        assert all(is_empty(value) for value in past[column]), column
    other = tables[TUAS].table.iloc[:24]
    for column in ("weather_missing", "temperature_c", "rain_mm_per_h", "wind_speed_kmh"):
        assert np.allclose(
            past[column].to_numpy(dtype=np.float64),
            other[column].to_numpy(dtype=np.float64),
            equal_nan=True,
        ), column
    assert (past["weather_missing"] == 0.0).any(), "the made-up weather was joined"
    assert tables[TUAS].usable is True
    # Review fix (CYC-2): waiting cannot complete a pair whose regions changed.
    assert changed.anchor_complete is True


@pytest.mark.parametrize("case", ["usable", "gap_rule", "regions_changed"])
def test_p7s_36_the_training_window_function_accepts_every_live_table(
    db_session: Session, madeup_final_run: MadeupFinalRun, case: str
) -> None:
    """P7S-36 (FEAT-3, FEAT-7, LIVE-2, LIVE-6): features.window_inputs(table, [23], ...) runs
    without error on a usable table, on a gap-rule failure and on a regions_changed table,
    and gives the (24, 39) and (4, 14) shapes."""
    window(db_session, skip=(5, 9, 13, 17, 21) if case == "gap_rule" else ())
    if case == "regions_changed":
        madeup_confirmed_region(
            db_session, camera="2701", name="madeup_p7_second_region", direction="SG_TO_MY"
        )
        db_session.commit()
    artifact = made_up_artifact(madeup_final_run)
    live = read(db_session, artifact)[WOODLANDS]

    inputs = features.window_inputs(live.table, [23], scaler=artifact.scaler, pair=WOODLANDS)

    assert len(inputs) == 1
    assert inputs[0].steps.shape == (24, 39)
    assert inputs[0].target_calendar.shape == (4, 14)
    assert inputs[0].anchor == MADEUP_ANCHOR
    assert inputs[0].target_day_types == ("WORKING_DAY",) * 4
    if case == "regions_changed":
        assert inputs[0].latest_is_missing is True
        assert inputs[0].observed_class == -1
    else:
        assert inputs[0].observed_class >= 0


# ---------------------------------------------------------------------
# P7S-34: the facts the cycle needs (LIVE-7)
# ---------------------------------------------------------------------
def latest_id(session: Session, region_id: int) -> int:
    """The id of the latest made-up record of a region."""
    statement = (
        select(TrafficRecord.id)
        .where(TrafficRecord.camera_region_id == region_id)
        .order_by(TrafficRecord.observed_at.desc(), TrafficRecord.id.desc())
        .limit(1)
    )
    return int(session.execute(statement).scalar_one())


def test_p7s_34_latest_record_anchor_rows_completeness_and_saturation(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-34 (LIVE-7): every bucket present and the anchor bucket saturated -> the latest
    record id of the region, observed 10 s after the anchor, anchor_has_rows and
    anchor_complete True, latest_complete_saturated True."""
    region_ids = window(db_session, saturated=(23,))

    tables = read(db_session, made_up_artifact(madeup_final_run))

    for pair in MADEUP_PAIRS:
        live: PairLiveTable = tables[pair]
        assert live.latest_record_id == latest_id(db_session, region_ids[pair])
        assert live.latest_observed_at == MADEUP_ANCHOR + timedelta(seconds=10)
        assert live.anchor_has_rows is True
        assert live.anchor_complete is True
        assert live.latest_complete_saturated is True


def test_p7s_34_without_the_anchor_bucket(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-34 (LIVE-7): the anchor bucket left out and bucket 22 saturated -> the latest record
    is the one of bucket 22, no anchor rows, the anchor incomplete, the latest COMPLETE bucket
    (22) saturated."""
    region_ids = window(db_session, skip=(23,), saturated=(22,))

    tables = read(db_session, made_up_artifact(madeup_final_run))

    for pair in MADEUP_PAIRS:
        live = tables[pair]
        assert live.latest_record_id == latest_id(db_session, region_ids[pair])
        assert live.latest_observed_at == MADEUP_ANCHOR - timedelta(minutes=5) + timedelta(
            seconds=10
        )
        assert live.anchor_has_rows is False
        assert live.anchor_complete is False
        assert live.latest_complete_saturated is True


def test_p7s_34_a_saturated_older_bucket_is_not_the_latest_complete_one(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """LIVE-7: saturation in bucket 22 while the anchor bucket 23 is complete and not
    saturated -> latest_complete_saturated False."""
    window(db_session, saturated=(22,))

    tables = read(db_session, made_up_artifact(madeup_final_run))

    assert all(tables[pair].latest_complete_saturated is False for pair in MADEUP_PAIRS)


# ---------------------------------------------------------------------
# P7S-35, P7S-37: what is read (LIVE-3, LIVE-4)
# ---------------------------------------------------------------------
def test_p7s_35_the_stored_congestion_score_is_never_read(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-35 (LIVE-4): a made-up stored congestion_score of 99 on every record changes nothing:
    the score is recomputed with the artifact's references."""
    window(db_session)
    artifact = made_up_artifact(madeup_final_run)
    before = read(db_session, artifact)
    db_session.execute(update(TrafficRecord).values(congestion_score=99.0))
    db_session.commit()

    after = read(db_session, artifact)

    for pair in MADEUP_PAIRS:
        pd.testing.assert_frame_equal(before[pair].table, after[pair].table)
        assert not (after[pair].table["congestion_score"] == 99.0).any()


def test_p7s_37_the_cut_off_is_the_database_clock(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-37 (LIVE-3; TST7-8): rows stored with created_at = MADEUP_NOW + 1 s (later than the
    host now passed in, earlier than the database now()) are still used."""
    window(db_session)
    db_session.execute(update(TrafficRecord).values(created_at=MADEUP_NOW + timedelta(seconds=1)))
    db_session.commit()

    tables = read(db_session, made_up_artifact(madeup_final_run), now=MADEUP_NOW)

    for pair in MADEUP_PAIRS:
        assert tables[pair].anchor_has_rows is True
        assert tables[pair].latest_record_id is not None
        assert tables[pair].table["is_missing"].iloc[:24].sum() == 0.0


def test_p7s_37_rows_of_a_detector_with_other_detection_settings_are_not_used(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-37 (LIVE-4, LIVE-7, F7-11): every record moved to a made-up detector version with
    OTHER detection settings -> no row is used as an input: every past bucket missing, no
    input record. The frames DID arrive: anchor_has_rows True and the latest frame time set
    (review fix), and the pair counts as complete for the waiting rule (nothing to wait for)."""
    window(db_session)
    other_id = madeup_detector_version(
        db_session, version="madeup-detector-p7-other", detection_changes={"conf": 0.5}
    )
    db_session.execute(update(TrafficRecord).values(detector_model_version_id=other_id))
    db_session.commit()

    tables = read(db_session, made_up_artifact(madeup_final_run))

    for pair in MADEUP_PAIRS:
        assert tables[pair].anchor_has_rows is True
        assert tables[pair].anchor_complete is True
        assert tables[pair].latest_observed_at == MADEUP_ANCHOR + timedelta(seconds=10)
        assert tables[pair].latest_record_id is None
        assert tables[pair].usable is False
        assert (tables[pair].table["is_missing"].iloc[:24] == 1.0).all()


def test_p7s_37_a_newer_detector_with_the_same_detection_settings_is_used(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """LIVE-4 (F7-11): records of a NEW made-up detector version with the SAME detection
    settings (another scoring) ARE used, like the builder's versions sharing one detection
    configuration."""
    window(db_session)
    newer_id = madeup_detector_version(
        db_session,
        version="madeup-detector-p7-ref1",
        scoring={"madeup_scoring": "a made-up final scoring block"},
    )
    db_session.execute(update(TrafficRecord).values(detector_model_version_id=newer_id))
    db_session.commit()
    assert model_versions_repo.get_version(
        db_session, model_type="detector", version="madeup-detector-p7-ref1"
    )

    tables = read(db_session, made_up_artifact(madeup_final_run))

    for pair in MADEUP_PAIRS:
        assert tables[pair].anchor_has_rows is True
        assert tables[pair].table["is_missing"].iloc[:24].sum() == 0.0


def test_read_live_tables_refuses_an_anchor_off_the_bucket_boundary(
    db_session: Session, madeup_final_run: MadeupFinalRun
) -> None:
    """LIVE-1 (CV7-1): an anchor off the 5-minute boundary and a naive anchor are refused."""
    artifact = made_up_artifact(madeup_final_run)
    with pytest.raises(ValueError):
        read(db_session, artifact, anchor=MADEUP_ANCHOR + timedelta(minutes=1))
    with pytest.raises(ValueError):
        read(db_session, artifact, anchor=MADEUP_ANCHOR.replace(tzinfo=None))
