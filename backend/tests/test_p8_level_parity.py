"""The API-safe copies of Phase 8 agree with the dataset builder (contract P8F-30 to P8F-32).

The API may not import app.dataset or app.ml.dataset_rules (pandas, numpy), so
app.ml.read_levels and app.schemas.analytics repeat some of their rules and
values. This test process MAY import both, and checks that the copies agree:

- P8F-30: canonical_detection and EXPECTED_FRAME_SIZE equal the builder's (LV-2, LV-5);
- P8F-31: on a made-up frame of 3 regions x 40 buckets, the bucket score of
  read_levels.serving_level on the LV-7 kept rows equals the builder's
  (aggregate.prepare_rows with check_frame_size, region_scores, combine_buckets)
  within 1e-9, and the complete flags are equal (F8-2);
- P8F-32: the weather copies of the analytics equal dataset_rules (SET8-2).

Every row, region, reference and detection setting here is a MADE-UP test input
in memory (names start with madeup); nothing is a project result. No database.
"""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
import pytest

from app.dataset import aggregate
from app.dataset import reads as dataset_reads
from app.ml import dataset_rules, read_levels
from app.ml.references import RegionReferenceResult
from app.repositories import analytics_reads
from app.schemas import analytics as analytics_schema
from tests.planner_fixtures import P8_DETECTION, P8_THRESHOLDS, forecaster_hyperparameters

START: datetime = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)
N_BUCKETS: int = 40
REGION_IDS: tuple[int, ...] = (11, 12, 13)
KEYS: dict[int, str] = {
    11: "2701/madeup_p8_r11",
    12: "2702/madeup_p8_r12",
    13: "2704/madeup_p8_r13",
}
REFERENCES: dict[int, tuple[float, float]] = {11: (20.0, 0.5), 12: (12.0, 0.3), 13: (8.0, 0.25)}
MISSING_13: frozenset[int] = frozenset({5, 17, 29})  # region 13 has no row in these buckets
TWO_FRAMES_BUCKET: int = 10  # region 12: an earlier 1920 x 1080 row and a later 1280 x 720 row
DETECTOR_ID: int = 1


# ---------------------------------------------------------------------
# P8F-30 and P8F-32: copied values
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "detection",
    [
        dict(P8_DETECTION),
        {"b": {"z": 1, "a": [3, 2]}, "a": None},
        {},
        None,
        ["madeup", 1],
        "madeup text",
    ],
)
def test_p8f30_canonical_detection_equals_the_builders(detection: Any) -> None:
    """P8F-30 (LV-2): read_levels.canonical_detection == app.dataset.reads.canonical_detection."""
    # Rule (contract LV-2): canonical_detection gives exactly the builder's text.
    copy = read_levels.canonical_detection(detection)

    assert copy == dataset_reads.canonical_detection(detection)


def test_p8f30_the_expected_frame_size_equals_the_dataset_rules() -> None:
    """P8F-30 (LV-5): EXPECTED_FRAME_SIZE == app.ml.dataset_rules.EXPECTED_FRAME_SIZE."""
    # Rule (contract LV-5, SET8-2): the copy equals the original.
    assert read_levels.EXPECTED_FRAME_SIZE == dataset_rules.EXPECTED_FRAME_SIZE == (1920, 1080)


def test_p8f32_the_weather_and_bucket_copies_equal_the_dataset_rules() -> None:
    """P8F-32 (SET8-2, AN-15): the analytics copies of the builder's weather values."""
    # Rule (contract SET8-2): a constant copied from a banned module equals the original.
    assert dict(analytics_schema.WEATHER_AREA_FOR_COUNTRY) == dict(dataset_rules.AREA_FOR_COUNTRY)
    assert dict(analytics_schema.WEATHER_AREA_FOR_COUNTRY) == {"SG": "SG", "MY": "JB"}
    assert analytics_schema.WEATHER_MAX_AGE_SECONDS == dataset_rules.WEATHER_MAX_AGE_SECONDS
    assert analytics_schema.WEATHER_MAX_AGE_SECONDS == 3600
    assert analytics_reads.WEATHER_LOOKBACK_SECONDS == dataset_rules.WEATHER_MAX_AGE_SECONDS
    assert analytics_schema.BUCKET_SECONDS == dataset_rules.BUCKET_SECONDS == 300
    assert analytics_reads.BUCKET_SECONDS == dataset_rules.BUCKET_SECONDS


# ---------------------------------------------------------------------
# P8F-31: the level rule against the builder
# ---------------------------------------------------------------------
def madeup_records() -> pd.DataFrame:
    """A MADE-UP frame of traffic records: 3 regions x 40 buckets with the planned gaps."""
    records: list[dict[str, Any]] = []
    next_id = 1000
    for index in range(N_BUCKETS):
        bucket = START + timedelta(seconds=300 * index)
        for region_id in REGION_IDS:
            if region_id == 13 and index in MISSING_13:
                continue
            frames = [(30, 1920, 1080)]
            if region_id == 12 and index == TWO_FRAMES_BUCKET:
                frames.append((90, 1280, 720))
            for offset, width, height in frames:
                total = (index * 7 + region_id + offset) % 25
                spacing_choice = (index + region_id) % 5
                records.append(
                    {
                        "id": next_id,
                        "camera_region_id": region_id,
                        "image_id": next_id + 50_000,
                        "observed_at": bucket + timedelta(seconds=offset),
                        "created_at": bucket + timedelta(seconds=offset + 40),
                        "detector_model_version_id": DETECTOR_ID,
                        "car_count": total,
                        "motorcycle_count": 0,
                        "bus_count": 0,
                        "heavy_vehicle_count": 0,
                        "total_vehicle_count": total,
                        "vehicle_density": ((index * 13 + region_id * 5 + offset) % 100) / 100,
                        "median_spacing": (
                            None
                            if spacing_choice == 0
                            else ((index * 3 + region_id) % 50) / 50 + 0.01
                        ),
                        "is_saturated": False,
                        "mean_detection_confidence": 0.7,
                        "width": width,
                        "height": height,
                    }
                )
                next_id += 1
    frame = pd.DataFrame.from_records(records)
    for column in ("observed_at", "created_at"):
        frame[column] = pd.to_datetime(frame[column], utc=True).astype("datetime64[us, UTC]")
    for column in ("vehicle_density", "median_spacing", "mean_detection_confidence"):
        frame[column] = frame[column].astype("float64")
    return frame


def builder_buckets(records: pd.DataFrame) -> dict[datetime, tuple[bool, float | None]]:
    """The builder's answer per bucket: (complete, combined score)."""
    used, _excluded, _duplicates = aggregate.prepare_rows(
        records, version_ids=[DETECTOR_ID], check_frame_size=True
    )
    references = {
        region_id: RegionReferenceResult(
            region_key=KEYS[region_id],
            rows=100,
            spacing_rows=80,
            count_p95=n_ref,
            spacing_p95=g_ref,
            n_ref=n_ref,
            g_ref=g_ref,
            n_ref_floored=False,
            g_ref_fallback=False,
        )
        for region_id, (n_ref, g_ref) in REFERENCES.items()
    }
    used = used.copy()
    used["score"] = aggregate.region_scores(used, references)
    combined = aggregate.combine_buckets(used, {("WOODLANDS", "SG_TO_MY"): list(REGION_IDS)})
    answer: dict[datetime, tuple[bool, float | None]] = {}
    for item in combined.itertuples():
        score = None if pd.isna(item.congestion_score) else float(item.congestion_score)
        answer[item.bucket_start.to_pydatetime()] = (bool(item.complete), score)
    return answer


def api_buckets(
    records: pd.DataFrame, rule: read_levels.ServingLevelRule
) -> tuple[dict[datetime, read_levels.ReadLevel], dict[tuple[datetime, int], int]]:
    """The API rule per bucket (LV-7 kept rows, then LV-6), and the kept record ids."""
    detectors = {DETECTOR_ID: {"detection": dict(P8_DETECTION)}}
    grouped: dict[tuple[datetime, int], list[dict[str, Any]]] = defaultdict(list)
    for item in records.sort_values(["observed_at", "id"]).to_dict("records"):
        observed = item["observed_at"].to_pydatetime()
        bucket = datetime.fromtimestamp(int(observed.timestamp()) // 300 * 300, tz=UTC)
        grouped[(bucket, int(item["camera_region_id"]))].append(item)
    keys = frozenset(KEYS.values())
    by_bucket: dict[datetime, list[read_levels.LevelRow]] = defaultdict(list)
    kept_ids: dict[tuple[datetime, int], int] = {}
    for (bucket, region_id), rows in sorted(grouped.items()):
        flags = [
            read_levels.row_like_training(
                data_source="real",
                image_width=int(item["width"]),
                image_height=int(item["height"]),
                detector_hyperparameters=detectors.get(int(item["detector_model_version_id"])),
                rule=rule,
            )
            for item in rows
        ]
        kept = rows[read_levels.kept_index(flags)]
        kept_ids[(bucket, region_id)] = int(kept["id"])
        spacing = kept["median_spacing"]
        by_bucket[bucket].append(
            read_levels.LevelRow(
                region_key=KEYS[region_id],
                total_vehicle_count=int(kept["total_vehicle_count"]),
                vehicle_density=float(kept["vehicle_density"]),
                median_spacing=None if pd.isna(spacing) else float(spacing),
                like_training=flags[read_levels.kept_index(flags)],
            )
        )
    levels = {
        bucket: read_levels.serving_level(
            rows,
            expected_keys=keys,
            trained_keys=keys,
            rule=rule,
            location_code="WOODLANDS",
            direction="SG_TO_MY",
        )
        for bucket, rows in by_bucket.items()
    }
    return levels, kept_ids


def test_p8f31_the_read_time_score_equals_the_builders_on_a_madeup_frame() -> None:
    """P8F-31 (F8-2, LV-6, LV-7): scores within 1e-9 and equal complete flags, bucket by bucket."""
    records = madeup_records()
    hyperparameters = forecaster_hyperparameters(
        references={KEYS[region_id]: value for region_id, value in REFERENCES.items()},
        thresholds={("WOODLANDS", "SG_TO_MY"): P8_THRESHOLDS},
    )
    rule = read_levels.serving_rule(
        model_version_id=8,
        model_type="random_forest",
        version="madeup-p8-rf-8",
        training_data_source="real",
        hyperparameters=hyperparameters,
        data_source="real",
    )
    assert rule is not None

    # Rule (contract F8-2): the builder's row rules, written again in plain Python, agree.
    builder = builder_buckets(records)
    api, kept_ids = api_buckets(records, rule)

    assert sorted(builder) == sorted(api)
    assert len(api) == N_BUCKETS
    complete_count = 0
    for bucket, (complete, score) in builder.items():
        answer = api[bucket]
        assert (answer.reason != "incomplete") is complete, bucket
        if complete:
            complete_count += 1
            assert score is not None
            assert answer.score is not None
            assert answer.score == pytest.approx(score, abs=1e-9), bucket
            assert answer.reason is None
            assert answer.level is not None
        else:
            assert answer.score is None
    assert complete_count == N_BUCKETS - len(MISSING_13)


def test_p8f31_the_two_frame_bucket_is_complete_in_both_and_uses_the_1920_row() -> None:
    """P8F-31 (LV-7): the earlier 1920 x 1080 row is kept, not the later 1280 x 720 row."""
    records = madeup_records()
    rule = read_levels.serving_rule(
        model_version_id=8,
        model_type="random_forest",
        version="madeup-p8-rf-8",
        training_data_source="real",
        hyperparameters=forecaster_hyperparameters(
            references={KEYS[region_id]: value for region_id, value in REFERENCES.items()},
            thresholds={("WOODLANDS", "SG_TO_MY"): P8_THRESHOLDS},
        ),
        data_source="real",
    )
    assert rule is not None
    bucket = START + timedelta(seconds=300 * TWO_FRAMES_BUCKET)
    two = records[
        (records["camera_region_id"] == 12)
        & (records["observed_at"] >= pd.Timestamp(bucket))
        & (records["observed_at"] < pd.Timestamp(bucket + timedelta(seconds=300)))
    ].sort_values("observed_at")
    earlier_id, later_id = (int(value) for value in two["id"])
    used, excluded, _duplicates = aggregate.prepare_rows(
        records, version_ids=[DETECTOR_ID], check_frame_size=True
    )

    # Rule (contract LV-7): the latest LIKE-TRAINING row of the region and bucket is kept.
    api, kept_ids = api_buckets(records, rule)

    assert len(two) == 2
    assert kept_ids[(bucket, 12)] == earlier_id
    assert earlier_id in set(int(value) for value in used["id"])
    assert later_id not in set(int(value) for value in used["id"])
    assert excluded["frame_size"] == 1
    assert builder_buckets(records)[bucket][0] is True
    assert api[bucket].reason is None
