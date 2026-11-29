"""Tests of the analytics figures of Phase 8 (contract section 7; test plan 9.5, P8N-01 to P8N-08).

What is checked here, each figure against hand-computed values or the
AN-18 SQL run in the test on the same rows:

- the counts of a figure: record_rows (every raw row), buckets, complete
  buckets, distinct Singapore dates, and the mean vehicle count (AN-6, AN-7);
- the Singapore local day and week and month boundaries (AN-2, AN-13);
- the minimum rule: a value needs 30 complete buckets (AN-7, AN-8);
- with no serving forecaster no level and no score is given, and the answer
  says so (AN-9); with one, the level of every complete bucket is worked out
  when the rows are read, with its references and thresholds, and the
  answer names its version (AN-8, AN-10, roadmap exit 7);
- the reasons why a complete bucket has no level (AN-8, LV-6, LV-7);
- the peak hours (AN-17) and the checkpoint comparison (AN-3, AN-13).

Every region, detector version, forecaster version, frame and traffic row
below is a MADE-UP test input (names start with madeup_p8_), written only
inside the test's own rolled-back transaction (contract TST8-4). No row is
synthetic here, and no test reads a real or demonstration file. Nothing is
trained. Every value that matters is a power-of-two fraction (for example
0.0625), so the REAL columns hold it exactly and the scores can be compared
within 1e-9.

Every test needs the PostgreSQL test database ("db").
"""

import hashlib
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from app.models import CameraRegion, ModelVersion, TrafficImage, TrafficRecord
from app.schemas.analytics import (
    AnalyticsQuery,
    AnalyticsResponse,
    Figure,
    LevelCounts,
    LevelShares,
    PairAnalytics,
)
from app.schemas.levels import LevelRule
from app.services import analytics as analytics_service
from tests import factories

pytestmark = pytest.mark.db

# The request time of most tests: Saturday 21 November 2026, 10:00 Singapore time.
MADEUP_NOW: Final[datetime] = datetime(2026, 11, 21, 2, 0, tzinfo=UTC)
SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")

# Made-up test inputs: the detection settings of the made-up detector and forecaster.
MADEUP_DETECTION: Final[Mapping[str, Any]] = {
    "model": "madeup-p8-detector",
    "imgsz": 1280,
    "conf": 0.25,
}
MADEUP_OTHER_DETECTION: Final[Mapping[str, Any]] = {
    "model": "madeup-p8-detector",
    "imgsz": 640,
    "conf": 0.25,
}
# Made-up test inputs: score weights, references and class thresholds.
WEIGHT: Final[float] = 1 / 3
MADEUP_N_REF: Final[float] = 8.0
MADEUP_G_REF: Final[float] = 0.5
MADEUP_THRESHOLDS: Final[tuple[float, float, float]] = (20.0, 40.0, 60.0)

# Typed from the contract (4.6.1, 4.6.3, AN-14).
NOTE_NO_SERVING_TEXT: Final[str] = (
    "No serving forecaster: no congestion level or score is given; the figures are counts only."
)
NOTE_SERVING_TEMPLATE: Final[str] = (
    "Levels are worked out when the rows are read, from a score recomputed with the references "
    "and class thresholds of the serving forecaster {label}; the stored score is not used."
)
SCORE_NOTE_TEXT: Final[str] = (
    "The congestion score is a proxy from 0 to 100 built from camera counts; it is never a "
    "waiting time."
)
WAIT_NOTE_TEXT: Final[str] = (
    "Analytics show congestion from camera counts only; no waiting time is shown (not enough "
    "measured data yet)."
)
DAILY_NOTE_TEXT: Final[str] = "One figure per Singapore calendar date."
COMPARISON_NOTE_TEXT: Final[str] = (
    "One figure per checkpoint with cameras and direction over the asked dates; the Malaysian "
    "checkpoint of each crossing has no cameras. mean_vehicle_count adds up the vehicles of all "
    "the pair's confirmed regions (regions_confirmed), so it is not comparable between pairs "
    "with a different regions_confirmed; compare the level shares instead."
)

AnalyticsFunction = Callable[..., AnalyticsResponse]


# ---------------------------------------------------------------------
# Made-up rows
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class MadeUpRegion:
    """A made-up region and its reference key "<source_camera_id>/<name>"."""

    row: CameraRegion
    key: str


@dataclass(frozen=True)
class RowSpec:
    """One made-up traffic_records row to write (only the total is counted)."""

    region: MadeUpRegion
    observed_at: datetime
    total: int
    detector_id: int
    density: float = 0.25
    spacing: float | None = 0.25
    width: int = 1920
    height: int = 1080
    stored_score: float | None = None


def at(year: int, month: int, day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """A UTC time (stored rows are in UTC)."""
    return datetime(year, month, day, hour, minute, second, tzinfo=UTC)


def singapore_time(day: date, hour: int, minute: int = 0) -> datetime:
    """The UTC moment of a Singapore local time."""
    return datetime.combine(day, time(hour, minute), tzinfo=SINGAPORE).astimezone(UTC)


def add_region(
    session: Session,
    camera: str,
    name: str,
    *,
    direction: str = "SG_TO_MY",
    confirmed: bool = True,
    active: bool = True,
) -> MadeUpRegion:
    """Insert a made-up region on this seeded camera, for the camera's own checkpoint."""
    camera_row = factories.get_camera(session, camera)
    row = factories.make_camera_region(
        session,
        camera_id=camera_row.id,
        location_id=camera_row.location_id,
        direction=direction,
        name=name,
        is_confirmed=confirmed,
        is_active=active,
    )
    return MadeUpRegion(row=row, key=f"{camera}/{name}")


def add_detector(session: Session, detection: Mapping[str, Any] = MADEUP_DETECTION) -> ModelVersion:
    """Insert a made-up detector version (not active) with these detection settings."""
    return factories.make_model_version(
        session,
        model_type="detector",
        version=f"madeup-p8-detector-{factories.next_number()}",
        hyperparameters={"detection": dict(detection)},
    )


def add_forecaster(
    session: Session,
    *,
    references: Mapping[str, tuple[float, float]],
    thresholds: Mapping[tuple[str, str], tuple[float, float, float]],
    is_serving: bool = True,
) -> ModelVersion:
    """Insert a made-up active random_forest version with a scoring block (the Phase 7 shape)."""
    per_location: dict[str, dict[str, list[float]]] = {}
    for (code, direction), values in thresholds.items():
        per_location.setdefault(code, {})[direction] = list(values)
    hyperparameters = {
        "thresholds": {
            "scoring": {
                "weights": {"density": WEIGHT, "count": WEIGHT, "spacing": WEIGHT},
                "references": {
                    key: {"n_ref": n_ref, "g_ref": g_ref}
                    for key, (n_ref, g_ref) in references.items()
                },
                "provisional_thresholds": per_location,
                "reference_period": {
                    "start": "2026-09-01T00:00:00+00:00",
                    "end": "2026-10-01T00:00:00+00:00",
                },
            },
            "class_threshold_status": [
                {"location_code": code, "direction": direction, "status": "ok"}
                for code, direction in thresholds
            ],
            "saturation": {"rule": "any_saturated in the latest complete bucket", "cap": "MEDIUM"},
        },
        "detection": dict(MADEUP_DETECTION),
    }
    return factories.make_model_version(
        session,
        model_type="random_forest",
        version=f"madeup-p8-rf-{factories.next_number()}",
        training_data_source="real",
        is_active=True,
        is_serving=is_serving,
        metrics={},
        hyperparameters=hyperparameters,
    )


def write_rows(session: Session, specs: Sequence[RowSpec]) -> list[TrafficRecord]:
    """Insert made-up REAL rows; one frame per camera and time, reused when it exists."""
    sizes: dict[tuple[int, datetime], tuple[int, int]] = {}
    for spec in specs:
        key = (spec.region.row.camera_id, spec.observed_at)
        if sizes.setdefault(key, (spec.width, spec.height)) != (spec.width, spec.height):
            raise ValueError("one frame has one size")
    frames: dict[tuple[int, datetime], TrafficImage] = {}
    if sizes:
        statement = select(TrafficImage).where(
            TrafficImage.camera_id.in_(sorted({key[0] for key in sizes})),
            TrafficImage.captured_at.in_(sorted({key[1] for key in sizes})),
        )
        for image in session.execute(statement).scalars():
            frames[(image.camera_id, image.captured_at)] = image
    new_frames: list[TrafficImage] = []
    for (camera_id, captured_at), (width, height) in sizes.items():
        found = frames.get((camera_id, captured_at))
        if found is not None:
            assert (found.width, found.height) == (width, height)
            continue
        number = factories.next_number()
        image = TrafficImage(
            camera_id=camera_id,
            captured_at=captured_at,
            source_url=f"https://example.com/madeup-p8/frame-{number}.jpg",
            storage_path=f"tests/madeup-p8-frame-{number}.jpg",
            content_md5=hashlib.md5(
                f"madeup-p8-frame-{number}".encode("ascii"), usedforsecurity=False
            ).hexdigest(),
            width=width,
            height=height,
            file_size_bytes=150_000,
            status="processed",
        )
        new_frames.append(image)
        frames[(camera_id, captured_at)] = image
    session.add_all(new_frames)
    session.flush()
    records = [
        TrafficRecord(
            image_id=frames[(spec.region.row.camera_id, spec.observed_at)].id,
            camera_region_id=spec.region.row.id,
            location_id=spec.region.row.location_id,
            direction=spec.region.row.direction,
            observed_at=spec.observed_at,
            car_count=spec.total,
            motorcycle_count=0,
            bus_count=0,
            heavy_vehicle_count=0,
            total_vehicle_count=spec.total,
            vehicle_density=spec.density,
            median_spacing=spec.spacing,
            congestion_score=spec.stored_score,
            is_saturated=False,
            mean_detection_confidence=0.75,
            detector_model_version_id=spec.detector_id,
            data_source="real",
        )
        for spec in specs
    ]
    session.add_all(records)
    session.flush()
    return records


def score_of(
    *, total: int, density: float, spacing: float | None, n_ref: float, g_ref: float
) -> float:
    """The ml_plan 3 score of one region row, written out again (weights 1/3 each)."""
    count_part = min(1.0, total / n_ref)
    spacing_part = 0.0 if spacing is None else 1.0 - min(1.0, spacing / g_ref)
    score = 100.0 * (WEIGHT * density + WEIGHT * count_part + WEIGHT * spacing_part)
    return min(100.0, max(0.0, score))


def bucket_score(*region_scores: float) -> float:
    """The score of one bucket: the mean of its region scores."""
    return math.fsum(region_scores) / len(region_scores)


def class_of(score: float) -> str:
    """The class of a score with MADEUP_THRESHOLDS (a threshold belongs to the lower class)."""
    first, second, third = MADEUP_THRESHOLDS
    if score <= first:
        return "LOW"
    if score <= second:
        return "MODERATE"
    if score <= third:
        return "HIGH"
    return "SEVERE"


def run(
    function: AnalyticsFunction,
    session: Session,
    *,
    checkpoint: str | None = None,
    direction: str | None = None,
    start: date | None = None,
    end: date | None = None,
    now: datetime = MADEUP_NOW,
) -> AnalyticsResponse:
    """Call one analytics function in test mode (stamp "real")."""
    query = AnalyticsQuery(
        checkpoint_code=checkpoint, direction=direction, start_date=start, end_date=end
    )
    return function(session, query=query, now=now, data_source="real", database_mode="test")


def pair_of(response: AnalyticsResponse, code: str, direction: str) -> PairAnalytics:
    """The one pair of an answer with this checkpoint code and direction."""
    found = [
        pair
        for pair in response.pairs
        if pair.checkpoint_code == code and pair.direction == direction
    ]
    assert len(found) == 1, f"{code} {direction} is not exactly once in the answer"
    return found[0]


def figures_by_key(pair: PairAnalytics) -> dict[str, Figure]:
    """The figures of a pair by their key."""
    return {figure.key: figure for figure in pair.figures}


def counts_of(figure: Figure) -> tuple[int, int, int, int]:
    """(record_rows, buckets, complete_buckets, distinct_dates) of a figure."""
    return (figure.record_rows, figure.buckets, figure.complete_buckets, figure.distinct_dates)


# ---------------------------------------------------------------------
# The SQL of contract AN-18, run in the tests on the same rows
# ---------------------------------------------------------------------
RECORD_ROWS_SQL: Final[str] = """
SELECT (r.observed_at AT TIME ZONE 'Asia/Singapore')::date AS local_date, count(*) AS record_rows
FROM traffic_records r
WHERE r.camera_region_id IN :region_ids AND r.data_source = :stamp
  AND r.observed_at >= :window_start AND r.observed_at < :window_end
GROUP BY 1 ORDER BY 1
"""

BUCKETS_SQL: Final[str] = """
WITH latest AS (
  SELECT DISTINCT ON (r.camera_region_id, b.bucket)
         r.camera_region_id, b.bucket, r.total_vehicle_count
  FROM traffic_records r
  CROSS JOIN LATERAL (
      SELECT to_timestamp(floor(extract(epoch FROM r.observed_at) / 300) * 300) AS bucket
  ) b
  WHERE r.camera_region_id IN :region_ids AND r.data_source = :stamp
    AND r.observed_at >= :window_start AND r.observed_at < :window_end
  ORDER BY r.camera_region_id, b.bucket, r.observed_at DESC, r.id DESC
), per_bucket AS (
  SELECT bucket, count(*) AS regions, sum(total_vehicle_count) AS total
  FROM latest GROUP BY bucket
)
SELECT (bucket AT TIME ZONE 'Asia/Singapore')::date AS local_date,
       count(*) AS buckets,
       count(*) FILTER (WHERE regions = :n) AS complete_buckets,
       avg(total::float8) FILTER (WHERE regions = :n) AS mean_vehicle_count,
       count(DISTINCT (bucket AT TIME ZONE 'Asia/Singapore')::date)
             FILTER (WHERE regions = :n) AS distinct_dates
FROM per_bucket GROUP BY 1 ORDER BY 1
"""

LEVEL_SQL: Final[str] = """
WITH refs(camera_region_id, n_ref, g_ref) AS (
  VALUES (CAST(:id_a AS integer), CAST(:n_a AS float8), CAST(:g_a AS float8)),
         (CAST(:id_b AS integer), CAST(:n_b AS float8), CAST(:g_b AS float8))
),
latest AS (
  SELECT DISTINCT ON (r.camera_region_id, b.bucket)
         r.camera_region_id, b.bucket, r.total_vehicle_count, r.vehicle_density, r.median_spacing
  FROM traffic_records r
  LEFT JOIN traffic_images i ON i.id = r.image_id
  CROSS JOIN LATERAL (
      SELECT to_timestamp(floor(extract(epoch FROM r.observed_at) / 300) * 300) AS bucket
  ) b
  WHERE r.camera_region_id IN :region_ids AND r.data_source = :stamp
    AND r.observed_at >= :window_start AND r.observed_at < :window_end
    AND (r.data_source = 'synthetic'
         OR (i.width = 1920 AND i.height = 1080 AND r.detector_model_version_id IN :detector_ids))
  ORDER BY r.camera_region_id, b.bucket, r.observed_at DESC, r.id DESC
), scored AS (
  SELECT l.bucket,
         greatest(0.0, least(100.0, 100.0 * (
             CAST(:w_d AS float8) * l.vehicle_density::float8
           + CAST(:w_c AS float8) * least(1.0, l.total_vehicle_count::float8 / f.n_ref)
           + CAST(:w_s AS float8) * (CASE WHEN l.median_spacing IS NULL THEN 0.0
                 ELSE 1.0 - least(1.0, l.median_spacing::float8 / f.g_ref) END)))) AS score_r
  FROM latest l JOIN refs f ON f.camera_region_id = l.camera_region_id
), per_bucket AS (
  SELECT bucket, count(*) AS regions, avg(score_r) AS score FROM scored GROUP BY bucket
)
SELECT CASE WHEN score <= CAST(:t1 AS float8) THEN 'LOW'
            WHEN score <= CAST(:t2 AS float8) THEN 'MODERATE'
            WHEN score <= CAST(:t3 AS float8) THEN 'HIGH' ELSE 'SEVERE' END AS level,
       count(*) AS level_buckets, avg(score) AS mean_score
FROM per_bucket WHERE regions = :n GROUP BY 1 ORDER BY 1
"""


def window(start: date, end: date) -> dict[str, datetime]:
    """The UTC window of a range of Singapore dates (AN-2): [start 00:00, end + 1 day 00:00)."""
    return {
        "window_start": singapore_time(start, 0),
        "window_end": singapore_time(end + timedelta(days=1), 0),
    }


def run_counts_sql(
    session: Session, *, region_ids: Sequence[int], start: date, end: date
) -> tuple[dict[date, int], dict[date, tuple[int, int, float | None, int]]]:
    """The two AN-18 count queries: record rows per date, and buckets per date."""
    params: dict[str, Any] = {"region_ids": list(region_ids), "stamp": "real", **window(start, end)}
    first = text(RECORD_ROWS_SQL).bindparams(bindparam("region_ids", expanding=True))
    record_rows = {row.local_date: int(row.record_rows) for row in session.execute(first, params)}
    second = text(BUCKETS_SQL).bindparams(bindparam("region_ids", expanding=True))
    buckets = {
        row.local_date: (
            int(row.buckets),
            int(row.complete_buckets),
            None if row.mean_vehicle_count is None else float(row.mean_vehicle_count),
            int(row.distinct_dates),
        )
        for row in session.execute(second, {**params, "n": len(region_ids)})
    }
    return record_rows, buckets


# ---------------------------------------------------------------------
# P8N-01 daily figures against the AN-18 SQL
# ---------------------------------------------------------------------
def test_p8n01_daily_figures_equal_the_an18_sql_on_both_sides_of_a_singapore_midnight(
    db_session: Session,
) -> None:
    """P8N-01 (AN-2, AN-6, AN-7, AN-13, AN-18): made-up rows over three Singapore dates.

    Rows at 15:55 and 16:00 UTC lie on both sides of a Singapore midnight; one
    bucket misses a region; one region has a second detector row and another
    a second frame in the same bucket (the latest row is kept: no serving
    forecaster). Every count equals the AN-18 SQL and the hand-computed value.
    """
    detector = add_detector(db_session)
    second_detector = add_detector(db_session)  # made-up: the same detection settings
    region_a = add_region(db_session, "2701", "madeup_p8_n01_a")
    region_b = add_region(db_session, "2701", "madeup_p8_n01_b")
    region_c = add_region(db_session, "2701", "madeup_p8_n01_c")
    regions = (region_a, region_b, region_c)

    def complete(observed_at: datetime, *totals: int) -> list[RowSpec]:
        return [
            RowSpec(region=region, observed_at=observed_at, total=total, detector_id=detector.id)
            for region, total in zip(regions, totals, strict=True)
        ]

    block_start = at(2026, 11, 19, 1, 0)  # Singapore 19 Nov 09:00
    specs: list[RowSpec] = []
    specs += complete(at(2026, 11, 17, 15, 59), 50, 50, 50)  # SG 17 Nov 23:59: before the range
    specs.append(RowSpec(region_a, at(2026, 11, 17, 16, 0), 7, detector.id))  # SG 18 Nov 00:00
    specs += complete(at(2026, 11, 18, 15, 55), 4, 5, 6)  # SG 18 Nov 23:55
    specs += complete(at(2026, 11, 18, 16, 0), 2, 3, 4)  # SG 19 Nov 00:00
    for k in range(30):
        specs += complete(block_start + timedelta(minutes=5 * k), k % 5 + 1, k % 3 + 2, 4)
    specs.append(RowSpec(region_a, at(2026, 11, 19, 4, 0), 3, detector.id))  # C missing
    specs.append(RowSpec(region_b, at(2026, 11, 19, 4, 0), 3, detector.id))
    specs += complete(at(2026, 11, 20, 15, 55), 1, 1, 1)  # SG 20 Nov 23:55
    specs += complete(at(2026, 11, 20, 16, 0), 50, 50, 50)  # SG 21 Nov 00:00: after the range
    write_rows(db_session, specs)
    # Written later (larger ids): a second detector row of A on the same frame,
    # and a second, later frame of B, both in the first bucket of the block.
    write_rows(
        db_session,
        [
            RowSpec(region_a, block_start, 9, second_detector.id),
            RowSpec(region_b, block_start + timedelta(seconds=150), 8, detector.id),
        ],
    )

    # Rule (contract AN-6, AN-18): the figures are counted from the stored rows.
    response = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 18),
        end=date(2026, 11, 20),
    )

    assert response.kind == "daily"
    assert (response.start_date, response.end_date) == (date(2026, 11, 18), date(2026, 11, 20))
    assert response.timezone == "Asia/Singapore"
    assert response.bucket_seconds == 300
    assert response.min_buckets_per_figure == 30
    assert response.grouping_note == DAILY_NOTE_TEXT
    assert len(response.pairs) == 1
    pair = pair_of(response, "WOODLANDS", "SG_TO_MY")
    assert pair.status == "ok"
    assert pair.regions_confirmed == 3
    assert [figure.key for figure in pair.figures] == ["2026-11-18", "2026-11-19", "2026-11-20"]
    figures = figures_by_key(pair)
    for key, figure in figures.items():
        assert figure.first_date == figure.last_date == date.fromisoformat(key)

    # Hand-computed: bucket 0 of the block keeps A = 9 (second detector row,
    # larger id) and B = 8 (later frame): 9 + 8 + 4 = 21 instead of 7. The block
    # sums to 90 + 90 + 120 = 300, so the 31 complete buckets of 19 Nov hold
    # 9 (00:00) + 300 - 7 + 21 = 323 vehicles.
    assert counts_of(figures["2026-11-18"]) == (4, 2, 1, 1)
    assert counts_of(figures["2026-11-19"]) == (97, 32, 31, 1)
    assert counts_of(figures["2026-11-20"]) == (3, 1, 1, 1)
    assert figures["2026-11-18"].enough_data is False
    assert figures["2026-11-18"].mean_vehicle_count is None
    assert figures["2026-11-19"].enough_data is True
    assert figures["2026-11-19"].mean_vehicle_count == pytest.approx(323 / 31, abs=1e-9)
    assert figures["2026-11-20"].enough_data is False
    assert figures["2026-11-20"].mean_vehicle_count is None

    record_rows, buckets = run_counts_sql(
        db_session,
        region_ids=[region.row.id for region in regions],
        start=date(2026, 11, 18),
        end=date(2026, 11, 20),
    )
    assert sorted(record_rows) == [date(2026, 11, 18), date(2026, 11, 19), date(2026, 11, 20)]
    for local_date, rows in record_rows.items():
        figure = figures[local_date.isoformat()]
        sql_buckets, sql_complete, sql_mean, sql_dates = buckets[local_date]
        assert figure.record_rows == rows
        assert figure.buckets == sql_buckets
        assert figure.complete_buckets == sql_complete
        assert figure.distinct_dates == sql_dates
        assert sql_mean is not None
        if figure.enough_data:
            assert figure.mean_vehicle_count == pytest.approx(sql_mean, abs=1e-9)
        else:
            assert figure.mean_vehicle_count is None  # withheld below 30 buckets (AN-7)


# ---------------------------------------------------------------------
# P8N-02 weekly and monthly groups
# ---------------------------------------------------------------------
def test_p8n02_weekly_and_monthly_groups_have_their_keys_and_are_cut_to_the_range(
    db_session: Session,
) -> None:
    """P8N-02 (AN-13): ISO weeks and calendar months in Singapore time, cut to the asked dates.

    Made-up one-region rows on both sides of the Singapore midnights that end
    Sunday 29 November (week 48 -> 49) and Monday 30 November (November ->
    December).
    """
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", "madeup_p8_n02")
    times = [
        at(2026, 11, 27, 15, 55),  # SG Fri 27 Nov 23:55: before the range
        at(2026, 11, 28, 1, 0),  # SG Sat 28 Nov 09:00
        at(2026, 11, 29, 15, 55),  # SG Sun 29 Nov 23:55 (week 48)
        at(2026, 11, 29, 16, 0),  # SG Mon 30 Nov 00:00 (week 49)
        at(2026, 11, 30, 15, 55),  # SG Mon 30 Nov 23:55 (November)
        at(2026, 11, 30, 16, 0),  # SG Tue 1 Dec 00:00 (December)
        at(2026, 12, 2, 15, 55),  # SG Wed 2 Dec 23:55
        at(2026, 12, 2, 16, 0),  # SG Thu 3 Dec 00:00: after the range
    ]
    write_rows(db_session, [RowSpec(region, moment, 2, detector.id) for moment in times])
    now = at(2026, 12, 3, 2, 0)

    # Rule (contract AN-13): weekly and monthly groups, dates clipped to the range.
    weekly = run(
        analytics_service.weekly,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 28),
        end=date(2026, 12, 2),
        now=now,
    )
    monthly = run(
        analytics_service.monthly,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 28),
        end=date(2026, 12, 2),
        now=now,
    )

    weeks = pair_of(weekly, "WOODLANDS", "SG_TO_MY").figures
    assert [figure.key for figure in weeks] == ["2026-W48", "2026-W49"]
    assert [(figure.first_date, figure.last_date) for figure in weeks] == [
        (date(2026, 11, 28), date(2026, 11, 29)),
        (date(2026, 11, 30), date(2026, 12, 2)),
    ]
    assert [counts_of(figure) for figure in weeks] == [(2, 2, 2, 2), (4, 4, 4, 3)]
    assert weekly.grouping_note == (
        "One figure per ISO week, Monday to Sunday in Singapore time, cut to the asked dates."
    )

    months = pair_of(monthly, "WOODLANDS", "SG_TO_MY").figures
    assert [figure.key for figure in months] == ["2026-11", "2026-12"]
    assert [(figure.first_date, figure.last_date) for figure in months] == [
        (date(2026, 11, 28), date(2026, 11, 30)),
        (date(2026, 12, 1), date(2026, 12, 2)),
    ]
    assert [counts_of(figure) for figure in months] == [(4, 4, 4, 3), (2, 2, 2, 2)]
    assert monthly.grouping_note == (
        "One figure per calendar month in Singapore time, cut to the asked dates."
    )


# ---------------------------------------------------------------------
# P8N-03 the minimum rule
# ---------------------------------------------------------------------
def _minimum_rule_rows(session: Session) -> MadeUpRegion:
    """Made-up rows: 29 complete buckets on 18 Nov and 30 on 19 Nov (Singapore), one region."""
    detector = add_detector(session)
    region = add_region(session, "2701", "madeup_p8_n03")
    specs: list[RowSpec] = []
    for day, count in ((date(2026, 11, 18), 29), (date(2026, 11, 19), 30)):
        first = singapore_time(day, 8)
        specs += [
            RowSpec(region, first + timedelta(minutes=5 * k), k % 4 + 1, detector.id)
            for k in range(count)
        ]
    write_rows(session, specs)
    return region


def test_p8n03_a_value_is_shown_from_thirty_complete_buckets_only(db_session: Session) -> None:
    """P8N-03 (AN-7): 29 complete buckets -> enough_data false and no mean; 30 -> the mean.

    The counts are shown in both cases. Hand-computed: totals k % 4 + 1 for
    k = 0..29 sum to 7 * 10 + 1 + 2 = 73.
    """
    _minimum_rule_rows(db_session)

    # Rule (contract AN-7): a value needs MIN_BUCKETS_PER_FIGURE = 30 complete buckets.
    response = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 18),
        end=date(2026, 11, 19),
    )

    figures = figures_by_key(pair_of(response, "WOODLANDS", "SG_TO_MY"))
    short, enough = figures["2026-11-18"], figures["2026-11-19"]
    assert counts_of(short) == (29, 29, 29, 1)
    assert short.enough_data is False
    assert short.mean_vehicle_count is None
    assert counts_of(enough) == (30, 30, 30, 1)
    assert enough.enough_data is True
    assert enough.mean_vehicle_count == pytest.approx(73 / 30, abs=1e-9)


def test_p8n03_level_counts_are_shown_from_thirty_level_buckets_only(db_session: Session) -> None:
    """P8N-03 (AN-8): 29 buckets with a level -> no counts, shares or mean score; 30 -> shown.

    Made-up serving forecaster: n_ref 8, g_ref 0.5, thresholds 20/40/60.
    Density and spacing 0.25: total 1..3 -> MODERATE (29.2, 33.3, 37.5), total 4
    -> HIGH (41.7). On 19 Nov total 4 occurs for k = 3, 7, ..., 27: 7 times.
    """
    region = _minimum_rule_rows(db_session)
    forecaster = add_forecaster(
        db_session,
        references={region.key: (MADEUP_N_REF, MADEUP_G_REF)},
        thresholds={("WOODLANDS", "SG_TO_MY"): MADEUP_THRESHOLDS},
    )

    # Rule (contract AN-8): level values need 30 complete buckets with a level.
    response = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 18),
        end=date(2026, 11, 19),
    )

    assert response.level_rule.serving_model_version == f"random_forest/{forecaster.version}"
    figures = figures_by_key(pair_of(response, "WOODLANDS", "SG_TO_MY"))
    short, enough = figures["2026-11-18"], figures["2026-11-19"]
    assert short.level_buckets == 29
    assert short.level_counts is None
    assert short.level_shares is None
    assert short.mean_congestion_score is None
    assert short.level_unavailable == {}
    totals = [k % 4 + 1 for k in range(30)]
    scores = [
        score_of(total=total, density=0.25, spacing=0.25, n_ref=MADEUP_N_REF, g_ref=MADEUP_G_REF)
        for total in totals
    ]
    assert [class_of(score) for score in scores].count("HIGH") == 7
    assert enough.level_buckets == 30
    assert enough.level_counts == LevelCounts(low=0, moderate=23, high=7, severe=0)
    assert enough.level_shares == LevelShares(low=0.0, moderate=23 / 30, high=7 / 30, severe=0.0)
    assert enough.mean_congestion_score == pytest.approx(math.fsum(scores) / 30, abs=1e-9)
    assert enough.level_unavailable == {}


# ---------------------------------------------------------------------
# P8N-04 no serving forecaster
# ---------------------------------------------------------------------
def test_p8n04_without_a_serving_forecaster_no_level_and_no_score_is_given(
    db_session: Session,
) -> None:
    """P8N-04 (AN-9, AN-11, AN-12, LV-8): counts only, and the answer says why.

    Made-up: 30 complete buckets whose rows carry a STORED score of 55.0, and
    an active random_forest version with references and thresholds that is
    NOT serving. Neither gives a level: no stored score, no provisional level.
    """
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", "madeup_p8_n04")
    first = singapore_time(date(2026, 11, 19), 8)
    write_rows(
        db_session,
        [
            RowSpec(region, first + timedelta(minutes=5 * k), 4, detector.id, stored_score=55.0)
            for k in range(30)
        ],
    )
    add_forecaster(
        db_session,
        references={region.key: (MADEUP_N_REF, MADEUP_G_REF)},
        thresholds={("WOODLANDS", "SG_TO_MY"): MADEUP_THRESHOLDS},
        is_serving=False,
    )

    # Rule (contract AN-9): no serving forecaster -> no level and no score at all.
    response = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 19),
        end=date(2026, 11, 19),
    )

    assert response.level_rule == LevelRule(
        rule="no_serving_forecaster",
        serving_model_version=None,
        training_data_source=None,
        note=NOTE_NO_SERVING_TEXT,
    )
    assert response.data_source == "real"
    assert response.notice is None
    assert response.score_note == SCORE_NOTE_TEXT
    assert response.wait_note == WAIT_NOTE_TEXT
    figure = figures_by_key(pair_of(response, "WOODLANDS", "SG_TO_MY"))["2026-11-19"]
    assert counts_of(figure) == (30, 30, 30, 1)
    assert figure.enough_data is True
    assert figure.mean_vehicle_count == 4.0
    assert figure.level_buckets == 0
    assert figure.level_counts is None
    assert figure.level_shares is None
    assert figure.mean_congestion_score is None
    assert figure.level_unavailable == {}


# ---------------------------------------------------------------------
# P8N-05 levels with a serving forecaster
# ---------------------------------------------------------------------
def test_p8n05_levels_are_worked_out_with_the_serving_forecaster_and_name_its_version(
    db_session: Session,
) -> None:
    """P8N-05 (AN-8, AN-10, AN-18, roadmap exit 7): levels equal score_of and the AN-18 SQL.

    Made-up: WOODLANDS SG_TO_MY with two regions, a serving random_forest
    version (n_ref 8, g_ref 0.5, thresholds 20/40/60) and 30 buckets of four
    kinds. Every row stores a score of 1.0, which must NOT be used.
    Hand-computed bucket scores (mean of the two regions):
      LOW      x10: a (1, 0.0625, 0.4375) 10.42, b (1, 0.0625, no spacing) 6.25 -> 8.33
      MODERATE x8 : a and b (3, 0.25, 0.25) 37.5 -> 37.5
      HIGH     x7 : a (4, 0.5, 0.25) 50.0, b (5, 0.375, 0.25) 50.0 -> 50.0
      SEVERE   x5 : a (8, 0.75, 0.0625) 87.5, b (12, 0.5, 0.0) 83.33 -> 85.42
    """
    detector = add_detector(db_session)
    region_a = add_region(db_session, "2701", "madeup_p8_n05_a")
    region_b = add_region(db_session, "2701", "madeup_p8_n05_b")
    forecaster = add_forecaster(
        db_session,
        references={
            region_a.key: (MADEUP_N_REF, MADEUP_G_REF),
            region_b.key: (MADEUP_N_REF, MADEUP_G_REF),
        },
        thresholds={("WOODLANDS", "SG_TO_MY"): MADEUP_THRESHOLDS},
    )
    kinds: list[tuple[str, int, tuple[int, float, float | None], tuple[int, float, float | None]]]
    kinds = [
        ("LOW", 10, (1, 0.0625, 0.4375), (1, 0.0625, None)),
        ("MODERATE", 8, (3, 0.25, 0.25), (3, 0.25, 0.25)),
        ("HIGH", 7, (4, 0.5, 0.25), (5, 0.375, 0.25)),
        ("SEVERE", 5, (8, 0.75, 0.0625), (12, 0.5, 0.0)),
    ]
    first = singapore_time(date(2026, 11, 19), 8)
    specs: list[RowSpec] = []
    expected_scores: list[float] = []
    expected_totals: list[int] = []
    index = 0
    for level, count, values_a, values_b in kinds:
        score_a = score_of(
            total=values_a[0],
            density=values_a[1],
            spacing=values_a[2],
            n_ref=MADEUP_N_REF,
            g_ref=MADEUP_G_REF,
        )
        score_b = score_of(
            total=values_b[0],
            density=values_b[1],
            spacing=values_b[2],
            n_ref=MADEUP_N_REF,
            g_ref=MADEUP_G_REF,
        )
        assert class_of(bucket_score(score_a, score_b)) == level  # the design is as described
        for _ in range(count):
            moment = first + timedelta(minutes=5 * index)
            index += 1
            for region, (total, density, spacing) in ((region_a, values_a), (region_b, values_b)):
                specs.append(
                    RowSpec(
                        region,
                        moment,
                        total,
                        detector.id,
                        density=density,
                        spacing=spacing,
                        stored_score=1.0,
                    )
                )
            expected_scores.append(bucket_score(score_a, score_b))
            expected_totals.append(values_a[0] + values_b[0])
    write_rows(db_session, specs)

    # Rule (contract AN-8, AN-10): the level is derived at read time and names the version.
    response = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 19),
        end=date(2026, 11, 19),
    )

    label = f"random_forest/{forecaster.version}"
    assert response.level_rule == LevelRule(
        rule="serving_forecaster",
        serving_model_version=label,
        training_data_source="real",
        note=NOTE_SERVING_TEMPLATE.format(label=label),
    )
    figure = figures_by_key(pair_of(response, "WOODLANDS", "SG_TO_MY"))["2026-11-19"]
    assert counts_of(figure) == (60, 30, 30, 1)
    assert figure.mean_vehicle_count == pytest.approx(231 / 30, abs=1e-9)
    assert figure.level_buckets == 30
    assert figure.level_counts == LevelCounts(low=10, moderate=8, high=7, severe=5)
    assert figure.level_shares == LevelShares(
        low=10 / 30, moderate=8 / 30, high=7 / 30, severe=5 / 30
    )
    assert figure.mean_congestion_score == pytest.approx(math.fsum(expected_scores) / 30, abs=1e-9)
    assert math.fsum(expected_totals) == 231
    assert figure.level_unavailable == {}

    # The same counts from the AN-18 level query, run on the same rows.
    statement = text(LEVEL_SQL).bindparams(
        bindparam("region_ids", expanding=True), bindparam("detector_ids", expanding=True)
    )
    params: dict[str, Any] = {
        "id_a": region_a.row.id,
        "n_a": MADEUP_N_REF,
        "g_a": MADEUP_G_REF,
        "id_b": region_b.row.id,
        "n_b": MADEUP_N_REF,
        "g_b": MADEUP_G_REF,
        "region_ids": [region_a.row.id, region_b.row.id],
        "detector_ids": [detector.id],
        "stamp": "real",
        "w_d": WEIGHT,
        "w_c": WEIGHT,
        "w_s": WEIGHT,
        "t1": MADEUP_THRESHOLDS[0],
        "t2": MADEUP_THRESHOLDS[1],
        "t3": MADEUP_THRESHOLDS[2],
        "n": 2,
        **window(date(2026, 11, 19), date(2026, 11, 19)),
    }
    by_level = {
        str(row.level): (int(row.level_buckets), float(row.mean_score))
        for row in db_session.execute(statement, params)
    }
    assert {level: count for level, (count, _) in by_level.items()} == {
        "LOW": 10,
        "MODERATE": 8,
        "HIGH": 7,
        "SEVERE": 5,
    }
    sql_mean = math.fsum(count * mean for count, mean in by_level.values()) / 30
    assert figure.mean_congestion_score == pytest.approx(sql_mean, abs=1e-9)


# ---------------------------------------------------------------------
# P8N-06 why a complete bucket has no level
# ---------------------------------------------------------------------
def test_p8n06_level_unavailable_counts_the_reasons_of_complete_buckets(
    db_session: Session,
) -> None:
    """P8N-06 (AN-8, LV-4 to LV-7): regions_changed, rows_not_like_training, no_thresholds.

    Made-up, one serving forecaster for three pairs:
    - WOODLANDS SG_TO_MY was trained with regions a and b; a is now inactive
      and replaced by a_v2 (confirmed after training): 3 complete buckets ->
      "regions_changed"; an incomplete bucket is not counted as a reason;
    - TUAS SG_TO_MY (c, d): 30 buckets where c has an earlier 1920x1080 row
      and a later 1280x720 row (the like-training row is kept -> a level),
      one bucket where d has only a 1280x720 frame and one where d's
      detector used other detection settings -> 2 x "rows_not_like_training";
    - TUAS MY_TO_SG (e, f) has references but no thresholds: 2 x "no_thresholds".
    """
    like = add_detector(db_session)
    other = add_detector(db_session, MADEUP_OTHER_DETECTION)
    region_a = add_region(db_session, "2701", "madeup_p8_n06_a", active=False)
    region_a_v2 = add_region(db_session, "2701", "madeup_p8_n06_a_v2")
    region_b = add_region(db_session, "2701", "madeup_p8_n06_b")
    region_c = add_region(db_session, "4703", "madeup_p8_n06_c")
    region_d = add_region(db_session, "4703", "madeup_p8_n06_d")
    region_e = add_region(db_session, "4712", "madeup_p8_n06_e", direction="MY_TO_SG")
    region_f = add_region(db_session, "4712", "madeup_p8_n06_f", direction="MY_TO_SG")
    forecaster = add_forecaster(
        db_session,
        references={
            region.key: (MADEUP_N_REF, MADEUP_G_REF)
            for region in (region_a, region_b, region_c, region_d, region_e, region_f)
        },
        thresholds={
            ("WOODLANDS", "SG_TO_MY"): MADEUP_THRESHOLDS,
            ("TUAS", "SG_TO_MY"): MADEUP_THRESHOLDS,
        },
    )
    specs: list[RowSpec] = []
    # WOODLANDS: 3 complete buckets (a_v2 and b) and 1 incomplete bucket (b only).
    for k in range(3):
        moment = at(2026, 11, 19, 2, 0) + timedelta(minutes=5 * k)
        specs.append(RowSpec(region_a_v2, moment, 2, like.id))
        specs.append(RowSpec(region_b, moment, 2, like.id))
    specs.append(RowSpec(region_b, at(2026, 11, 19, 3, 0), 2, like.id))
    # TUAS SG_TO_MY: 30 buckets with a level (LOW), then two unlike buckets.
    for k in range(30):
        moment = at(2026, 11, 19, 1, 0) + timedelta(minutes=5 * k)
        specs.append(RowSpec(region_c, moment, 1, like.id, density=0.0625, spacing=0.4375))
        specs.append(RowSpec(region_d, moment, 1, like.id, density=0.0625, spacing=None))
        specs.append(
            RowSpec(
                region_c,
                moment + timedelta(seconds=60),
                8,
                like.id,
                density=0.75,
                spacing=0.0625,
                width=1280,
                height=720,
            )
        )
    unlike_frame = at(2026, 11, 19, 6, 0)
    specs.append(RowSpec(region_c, unlike_frame, 1, like.id))
    specs.append(
        RowSpec(region_d, unlike_frame + timedelta(seconds=30), 3, like.id, width=1280, height=720)
    )
    other_frame = at(2026, 11, 19, 6, 5)
    specs.append(RowSpec(region_c, other_frame, 1, like.id))
    specs.append(RowSpec(region_d, other_frame, 3, other.id))
    # TUAS MY_TO_SG: 2 complete buckets, no thresholds for the pair.
    for k in range(2):
        moment = at(2026, 11, 19, 4, 0) + timedelta(minutes=5 * k)
        specs.append(RowSpec(region_e, moment, 2, like.id))
        specs.append(RowSpec(region_f, moment, 2, like.id))
    write_rows(db_session, specs)

    # Rule (contract AN-8): every complete bucket without a level is counted by its reason.
    response = run(
        analytics_service.daily,
        db_session,
        start=date(2026, 11, 19),
        end=date(2026, 11, 19),
    )

    assert response.level_rule.serving_model_version == f"random_forest/{forecaster.version}"
    assert [(pair.checkpoint_code, pair.direction) for pair in response.pairs] == [
        ("WOODLANDS", "SG_TO_MY"),
        ("WOODLANDS", "MY_TO_SG"),
        ("TUAS", "SG_TO_MY"),
        ("TUAS", "MY_TO_SG"),
    ]
    woodlands_pair = pair_of(response, "WOODLANDS", "SG_TO_MY")
    assert woodlands_pair.regions_confirmed == 2
    woodlands = woodlands_pair.figures[0]
    assert counts_of(woodlands) == (7, 4, 3, 1)
    assert woodlands.level_buckets == 0
    assert woodlands.level_counts is None
    assert woodlands.mean_congestion_score is None
    assert woodlands.level_unavailable == {"regions_changed": 3}

    tuas = pair_of(response, "TUAS", "SG_TO_MY").figures[0]
    assert counts_of(tuas) == (94, 32, 32, 1)
    # The kept row of c is the earlier 1920x1080 row (total 1), so the 30 level
    # buckets hold 2 vehicles and the two unlike buckets 4: 68 / 32.
    assert tuas.mean_vehicle_count == pytest.approx(68 / 32, abs=1e-9)
    assert tuas.level_buckets == 30
    assert tuas.level_counts == LevelCounts(low=30, moderate=0, high=0, severe=0)
    expected_score = bucket_score(
        score_of(total=1, density=0.0625, spacing=0.4375, n_ref=MADEUP_N_REF, g_ref=MADEUP_G_REF),
        score_of(total=1, density=0.0625, spacing=None, n_ref=MADEUP_N_REF, g_ref=MADEUP_G_REF),
    )
    assert tuas.mean_congestion_score == pytest.approx(expected_score, abs=1e-9)
    assert tuas.level_unavailable == {"rows_not_like_training": 2}

    inbound = pair_of(response, "TUAS", "MY_TO_SG").figures[0]
    assert counts_of(inbound) == (4, 2, 2, 1)
    assert inbound.level_buckets == 0
    assert inbound.mean_congestion_score is None
    assert inbound.level_unavailable == {"no_thresholds": 2}

    no_region = pair_of(response, "WOODLANDS", "MY_TO_SG")
    assert no_region.status == "no_confirmed_region"
    assert no_region.figures == []


# ---------------------------------------------------------------------
# P8N-07 peak hours
# ---------------------------------------------------------------------
# Made-up per Singapore hour: (total, density) of every row, spacing none.
# Mean vehicle count order: 17 (9), 18 (8), 16 (7), 19 (6), then 07, 08, 13 tie at 4.
# Score parts (density + total / 16): 12 1.0, 13 0.9375, 07 and 08 0.75, 19 0.625,
# 16 0.59375, 17 0.5625, 18 0.5.
PEAK_HOUR_ROWS: Final[Mapping[int, tuple[int, float]]] = {
    7: (4, 0.5),
    8: (4, 0.5),
    12: (2, 0.875),
    13: (4, 0.6875),
    16: (7, 0.15625),
    17: (9, 0.0),
    18: (8, 0.0),
    19: (6, 0.25),
}
PEAK_N_REF: Final[float] = 16.0


def test_p8n07_peak_hours_rank_by_vehicle_count_then_by_score_with_ties_to_the_earlier_hour(
    db_session: Session,
) -> None:
    """P8N-07 (AN-13, AN-17): the six peak hours, highest first, ties to the earlier hour.

    Made-up one-region rows on three Singapore dates, 12 buckets in each of 8
    hours (36 complete buckets each), and hour 20 with the highest values on
    two dates only (24 buckets: not enough data, so never a peak hour).
    Without a serving forecaster the hours rank by mean vehicle count; after a
    made-up serving forecaster is added they rank by mean congestion score.
    """
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", "madeup_p8_n07")
    days = (date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18))
    specs: list[RowSpec] = []
    for day in days:
        hours = dict(PEAK_HOUR_ROWS)
        if day != days[-1]:
            hours[20] = (15, 1.0)
        for hour, (total, density) in hours.items():
            for k in range(12):
                specs.append(
                    RowSpec(
                        region,
                        singapore_time(day, hour, 5 * k),
                        total,
                        detector.id,
                        density=density,
                        spacing=None,
                    )
                )
    write_rows(db_session, specs)

    # Rule (contract AN-17): without a serving forecaster, by mean vehicle count.
    by_count = run(
        analytics_service.peak_hours,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=days[0],
        end=days[-1],
    )

    pair = pair_of(by_count, "WOODLANDS", "SG_TO_MY")
    assert [figure.key for figure in pair.figures] == [f"{hour:02d}" for hour in range(24)]
    figures = figures_by_key(pair)
    for figure in pair.figures:
        assert (figure.first_date, figure.last_date) == (days[0], days[-1])
    assert counts_of(figures["07"]) == (36, 36, 36, 3)
    assert counts_of(figures["20"]) == (24, 24, 24, 2)
    assert figures["20"].enough_data is False
    assert figures["20"].mean_vehicle_count is None
    assert counts_of(figures["03"]) == (0, 0, 0, 0)
    assert figures["13"].mean_vehicle_count == 4.0
    assert pair.peak_measure == "mean_vehicle_count"
    assert pair.peak_hours == [17, 18, 16, 19, 7, 8]  # 13 (also 4.0) loses the tie
    assert pair.weather_area is None

    forecaster = add_forecaster(
        db_session,
        references={region.key: (PEAK_N_REF, MADEUP_G_REF)},
        thresholds={("WOODLANDS", "SG_TO_MY"): MADEUP_THRESHOLDS},
    )

    # Rule (contract AN-17): with a serving forecaster, by mean congestion score.
    by_score = run(
        analytics_service.peak_hours,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=days[0],
        end=days[-1],
    )

    assert by_score.level_rule.serving_model_version == f"random_forest/{forecaster.version}"
    pair = pair_of(by_score, "WOODLANDS", "SG_TO_MY")
    figures = figures_by_key(pair)
    assert pair.peak_measure == "mean_congestion_score"
    assert pair.peak_hours == [12, 13, 7, 8, 19, 16]
    assert figures["12"].mean_congestion_score == pytest.approx(
        score_of(total=2, density=0.875, spacing=None, n_ref=PEAK_N_REF, g_ref=MADEUP_G_REF),
        abs=1e-9,
    )
    assert figures["20"].mean_congestion_score is None
    assert figures["20"].level_buckets == 24


# ---------------------------------------------------------------------
# P8N-08 checkpoint comparison
# ---------------------------------------------------------------------
def test_p8n08_checkpoint_comparison_lists_every_camera_pair_with_its_paired_checkpoint(
    db_session: Session,
) -> None:
    """P8N-08 (AN-3, AN-5, AN-13): one "all" figure per camera checkpoint and direction.

    Made-up: WOODLANDS SG_TO_MY has a region with two rows, TUAS SG_TO_MY a
    region with one row, TUAS MY_TO_SG a region without rows, WOODLANDS
    MY_TO_SG no region.
    """
    detector = add_detector(db_session)
    woodlands = add_region(db_session, "2701", "madeup_p8_n08_w")
    tuas = add_region(db_session, "4703", "madeup_p8_n08_t")
    add_region(db_session, "4712", "madeup_p8_n08_t_in", direction="MY_TO_SG")
    write_rows(
        db_session,
        [
            RowSpec(woodlands, at(2026, 11, 19, 1, 0), 3, detector.id),
            RowSpec(woodlands, at(2026, 11, 20, 1, 0), 5, detector.id),
            RowSpec(tuas, at(2026, 11, 19, 1, 0), 2, detector.id),
        ],
    )

    # Rule (contract AN-3, AN-13): every camera pair, one group "all" over the range.
    response = run(
        analytics_service.checkpoint_comparison,
        db_session,
        start=date(2026, 11, 19),
        end=date(2026, 11, 20),
    )

    assert response.kind == "checkpoint_comparison"
    assert response.grouping_note == COMPARISON_NOTE_TEXT
    assert [
        (
            pair.checkpoint_code,
            pair.checkpoint_name,
            pair.direction,
            pair.paired_checkpoint,
            pair.is_paired_estimate,
            pair.source_checkpoint,
            pair.status,
            pair.regions_confirmed,
        )
        for pair in response.pairs
    ] == [
        ("WOODLANDS", "Woodlands Checkpoint", "SG_TO_MY", "JB_CIQ", False, None, "ok", 1),
        (
            "WOODLANDS",
            "Woodlands Checkpoint",
            "MY_TO_SG",
            "JB_CIQ",
            False,
            None,
            "no_confirmed_region",
            0,
        ),
        ("TUAS", "Tuas Checkpoint", "SG_TO_MY", "SECOND_LINK", False, None, "ok", 1),
        ("TUAS", "Tuas Checkpoint", "MY_TO_SG", "SECOND_LINK", False, None, "no_data", 1),
    ]
    for pair in response.pairs:
        assert pair.peak_hours is None
        assert pair.peak_measure is None
        assert pair.weather_area is None
    outbound = pair_of(response, "WOODLANDS", "SG_TO_MY").figures
    assert [(figure.key, figure.first_date, figure.last_date) for figure in outbound] == [
        ("all", date(2026, 11, 19), date(2026, 11, 20))
    ]
    assert counts_of(outbound[0]) == (2, 2, 2, 2)
    assert counts_of(pair_of(response, "TUAS", "SG_TO_MY").figures[0]) == (1, 1, 1, 1)
    empty = pair_of(response, "TUAS", "MY_TO_SG").figures
    assert [figure.key for figure in empty] == ["all"]
    assert counts_of(empty[0]) == (0, 0, 0, 0)
    assert empty[0].mean_vehicle_count is None
    assert pair_of(response, "WOODLANDS", "MY_TO_SG").figures == []
    with pytest.raises(ValueError):
        run(
            analytics_service.checkpoint_comparison,
            db_session,
            checkpoint="WOODLANDS",
            start=date(2026, 11, 19),
            end=date(2026, 11, 20),
        )
