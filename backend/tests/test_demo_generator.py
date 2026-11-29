"""Tests of the demonstration generator and its regions (Phase 6 contract 11.2, T-M-01 to T-M-07).

No database. Every seed and date below is MADE-UP test input; every file is
written under tmp_path. The expected values of the invented model are typed
again from the contract text (GEN-3, GEN-4), so a change of the formulas in
app/demo/generator.py shows up here. Nothing generated here is real traffic.

Added on 25 November 2026 (T-M-08): the mean number of invented waits a day is
40 (it was 8), and the waits of 56 made-up days meet the count rules of the
label policy with room. These tests count labels only. They do NOT show that a
model beats the constant guess; only a real training and final run shows that.
"""

import csv
import hashlib
import io
import json
import math
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.core.config import Settings
from app.demo import generator
from app.demo.regions import DEMO_REGIONS, DemoRegion
from app.ml import dataset_rules, forecast_rules, ground_truth, label_policy
from app.ml import regions as ml_regions
from app.workers import ml_startup

# made-up test input: a seed, two past Singapore days and "today" for the commands.
MADEUP_SEED: int = 4242
MADEUP_OTHER_SEED: int = 4243
MADEUP_START: date = date(2026, 9, 1)
MADEUP_END: date = date(2026, 9, 2)
MADEUP_TODAY: date = date(2026, 11, 19)
# made-up test input: a few bucket starts (UTC) spread over a Singapore day.
MADEUP_BUCKETS: tuple[datetime, ...] = (
    datetime(2026, 9, 1, 0, 0, tzinfo=UTC),  # 08:00 Singapore, Tuesday
    datetime(2026, 9, 1, 10, 25, tzinfo=UTC),  # 18:25 Singapore
    datetime(2026, 9, 4, 10, 30, tzinfo=UTC),  # 18:30 Singapore, Friday
    datetime(2026, 9, 5, 22, 35, tzinfo=UTC),  # 06:35 Singapore, Sunday
    datetime(2026, 9, 6, 15, 55, tzinfo=UTC),  # 23:55 Singapore, Sunday
)
# made-up test input for T-M-08: three seeds and 56 past Singapore days (the first is a Sunday).
MADEUP_POLICY_SEEDS: tuple[int, ...] = (4242, 9001, 31337)
MADEUP_POLICY_START: date = date(2026, 6, 7)
MADEUP_POLICY_DAYS: int = 56

INVENTED_PHRASE: str = "(invented for the demonstration, not a finding)"
NOTICE_TEXT: str = "Generated data for the demonstration only. Invented patterns, not real traffic."
RECORD_HEADER: list[str] = [
    "region_name",
    "observed_at",
    "car_count",
    "motorcycle_count",
    "bus_count",
    "heavy_vehicle_count",
    "vehicle_density",
    "median_spacing",
    "is_saturated",
    "mean_detection_confidence",
    "data_source",
]
WAIT_HEADER: list[str] = [
    "location_code",
    "direction",
    "travel_mode",
    "observed_at",
    "wait_minutes",
    "source",
]
DATA_FILES: tuple[str, ...] = ("regions.json", "traffic_records.csv", "wait_observations.csv")
ALL_FILES: tuple[str, ...] = (*DATA_FILES, "generator_manifest.json")


# ---------------------------------------------------------------------
# The contract's invented model, typed again from GEN-3 and GEN-4
# ---------------------------------------------------------------------
def _peak(hour: float, centre: float, width: float) -> float:
    return math.exp(-0.5 * ((hour - centre) / width) ** 2)


def contract_bucket(seed: int, region: DemoRegion, bucket: datetime) -> dict[str, Any]:
    """The values GEN-3 gives one region and one bucket."""
    epoch_seconds = int(bucket.timestamp())
    rng = np.random.default_rng(
        np.random.SeedSequence([seed, 1, region.index, epoch_seconds // 300])
    )
    local = bucket.astimezone(ground_truth.SINGAPORE)
    h = local.hour + local.minute / 60
    d = local.weekday()
    if region.direction == "MY_TO_SG":
        m = 0.4 if d in (5, 6) else 1.0
        lam = 2 + 14 * m * _peak(h, 6.5, 1.5) + 6 * _peak(h, 17.5, 2.0)
    else:
        e = 1.5 if d == 4 else (1.3 if d == 6 else 1.0)
        lam = 2 + 5 * _peak(h, 8.0, 1.5) + 14 * e * _peak(h, 18.5, 2.0)
    if region.location_code == "TUAS":
        lam *= 0.6
    car = int(rng.poisson(lam))
    motorcycle = int(rng.poisson(lam * (0.8 if region.location_code == "WOODLANDS" else 0.3)))
    bus = int(rng.poisson(0.3))
    heavy = int(rng.poisson(0.2 + 0.3 * (5 <= h < 20)))
    noise = float(rng.normal(0, 0.01))
    u_spacing = float(rng.uniform(0.7, 1.3))
    u_conf = float(rng.uniform(0.35, 0.85))
    total = car + motorcycle + bus + heavy
    density = 0.015 * car + 0.006 * motorcycle + 0.04 * bus + 0.04 * heavy + noise
    return {
        "car_count": car,
        "motorcycle_count": motorcycle,
        "bus_count": bus,
        "heavy_vehicle_count": heavy,
        "vehicle_density": round(min(max(density, 0.0), 1.0), 6),
        "median_spacing": (
            None if total < 3 else round(min(max(u_spacing / (total + 1), 0.005), 1.0), 6)
        ),
        "is_saturated": total >= 30,
        "mean_detection_confidence": None if total == 0 else round(u_conf, 4),
    }


def contract_waits(
    seed: int, region: DemoRegion, local_day: date
) -> list[tuple[datetime, str, Decimal]]:
    """(observed_at, travel_mode, wait_minutes) of GEN-4 for one pair and one Singapore day."""
    rng = np.random.default_rng(
        np.random.SeedSequence([seed, 2, region.index, local_day.toordinal()])
    )
    midnight = datetime(
        local_day.year, local_day.month, local_day.day, tzinfo=ground_truth.SINGAPORE
    ).astimezone(UTC)
    waits = []
    for _ in range(int(rng.poisson(40))):
        joined = midnight + timedelta(seconds=int(rng.integers(5 * 3600, 23 * 3600)))
        mode = "car" if float(rng.random()) < 0.8 else "motorcycle"
        bucket = datetime.fromtimestamp(int(joined.timestamp()) // 300 * 300, tz=UTC)
        values = contract_bucket(seed, region, bucket)
        total = (
            values["car_count"]
            + values["motorcycle_count"]
            + values["bus_count"]
            + values["heavy_vehicle_count"]
        )
        wait = min(max(5 + 1.5 * total + float(rng.normal(0, 4)), 0.0), 600.0)
        waits.append((joined, mode, Decimal(f"{wait:.2f}")))
    return sorted(waits, key=lambda item: item[0])


def record_values(record: generator.GeneratedRecord) -> dict[str, Any]:
    """The value fields of a generated record, as contract_bucket names them."""
    return {
        "car_count": record.car_count,
        "motorcycle_count": record.motorcycle_count,
        "bus_count": record.bus_count,
        "heavy_vehicle_count": record.heavy_vehicle_count,
        "vehicle_density": record.vehicle_density,
        "median_spacing": record.median_spacing,
        "is_saturated": record.is_saturated,
        "mean_detection_confidence": record.mean_detection_confidence,
    }


def csv_lines(path: Path) -> list[list[str]]:
    """Every line of a CSV file, the header included."""
    return list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"), newline="")))


@pytest.fixture
def madeup_bundle_dir(tmp_path: Path) -> Path:
    """A bundle of two made-up days written under tmp_path."""
    folder = tmp_path / "bundle"
    generator.write_bundle(folder, seed=MADEUP_SEED, start_date=MADEUP_START, end_date=MADEUP_END)
    return folder


# ---------------------------------------------------------------------
# T-M-01 a bucket depends only on (seed, region, bucket)
# ---------------------------------------------------------------------
def test_a_bucket_has_the_same_values_on_repeat_and_in_any_call_order() -> None:
    """T-M-01 (GEN-3): equal on repeat and in any call order of other buckets and regions."""
    # Rule (contract GEN-3): the stream is SeedSequence([seed, 1, region.index, bucket]).
    first_pass = [
        generator.generate_bucket(MADEUP_SEED, region, bucket)
        for region in DEMO_REGIONS
        for bucket in MADEUP_BUCKETS
    ]
    second_pass = [
        generator.generate_bucket(MADEUP_SEED, region, bucket)
        for region in reversed(DEMO_REGIONS)
        for bucket in reversed(MADEUP_BUCKETS)
    ]
    second_pass.reverse()
    reordered = {(r.region_name, r.observed_at): r for r in second_pass}
    for record in first_pass:
        assert reordered[(record.region_name, record.observed_at)] == record


def test_another_seed_changes_some_value() -> None:
    """T-M-01 (GEN-3): another seed changes at least one value of the made-up buckets."""
    region = DEMO_REGIONS[0]
    # Rule (contract GEN-3): the seed is part of every random stream.
    differences = [
        record_values(generator.generate_bucket(MADEUP_SEED, region, bucket))
        != record_values(generator.generate_bucket(MADEUP_OTHER_SEED, region, bucket))
        for bucket in MADEUP_BUCKETS
    ]
    assert any(differences)


@pytest.mark.parametrize("region", DEMO_REGIONS, ids=lambda region: region.name)
def test_a_bucket_follows_the_invented_model_of_the_contract(region: DemoRegion) -> None:
    """T-M-01 (GEN-3): the values equal the contract's formulas, draws in the contract's order."""
    for bucket in MADEUP_BUCKETS:
        # Rule (contract GEN-3): car, motorcycle, bus, heavy, noise, u_spacing, u_conf.
        record = generator.generate_bucket(MADEUP_SEED, region, bucket)
        assert record.region_name == region.name
        assert record.observed_at == bucket
        assert record.observed_at.utcoffset() == timedelta(0)
        assert record_values(record) == contract_bucket(MADEUP_SEED, region, bucket)


def test_a_time_that_is_not_a_bucket_start_or_is_naive_is_refused() -> None:
    """T-M-01 (GEN-3): the bucket is identified by its start; anything else is a ValueError."""
    region = DEMO_REGIONS[1]
    # Rule (contract GEN-3): values belong to a 5-minute bucket start only.
    with pytest.raises(ValueError):
        generator.generate_bucket(MADEUP_SEED, region, MADEUP_BUCKETS[0] + timedelta(seconds=10))
    with pytest.raises(ValueError):
        generator.generate_bucket(MADEUP_SEED, region, datetime(2026, 9, 1, 0, 0))


@pytest.mark.parametrize("region", DEMO_REGIONS, ids=lambda region: region.name)
def test_the_waits_of_a_day_follow_the_invented_model_of_the_contract(region: DemoRegion) -> None:
    """T-M-01 (GEN-4): the waits of a made-up day equal the contract's formulas and sort order."""
    local_day = date(2026, 9, 4)
    # Rule (contract GEN-4): n = poisson(40), join time, mode, wait from the bucket total.
    waits = generator.generate_waits_for_day(MADEUP_SEED, region, local_day)
    assert [(w.observed_at, w.travel_mode, w.wait_minutes) for w in waits] == contract_waits(
        MADEUP_SEED, region, local_day
    )
    assert all(w.location_code == region.location_code for w in waits)
    assert all(w.direction == region.direction for w in waits)
    assert generator.generate_waits_for_day(MADEUP_SEED, region, local_day) == waits


# ---------------------------------------------------------------------
# T-M-08 enough invented waits for the count rules of the label policy
# ---------------------------------------------------------------------
def test_the_mean_number_of_waits_a_day_is_named_in_code_and_text() -> None:
    """T-M-08 (GEN-4, GEN-7): the mean is 40, and the assumption text names the same number."""
    # Rule (demonstration waits, 25 November 2026): a Poisson number with mean 40 a day.
    assert generator.WAITS_PER_DAY_MEAN == 40
    sentences = [text for text in generator.ASSUMPTIONS if text.startswith("Waits a day:")]
    assert len(sentences) == 1
    assert "mean 40 " in sentences[0]


def policy_samples(seed: int, region: DemoRegion) -> list[label_policy.LabelSample]:
    """The invented car waits of the 56 made-up days, as the label policy sees them.

    split: the block of the bucket in which the car joined, or "gap" when that
    bucket lies in a gap or the wait ends after the end of its block (as
    app.dataset.labels.label_splits does). target_of: the steps at which the
    label is the target of a usable sequence end; the REAL rule
    dataset_rules.usable_sequence_end decides it, with no bucket missing.
    """
    n_buckets = MADEUP_POLICY_DAYS * dataset_rules.BUCKETS_PER_DAY
    blocks = dataset_rules.split_blocks(n_buckets)
    block_at = [block for block in blocks for _ in range(block.start_index, block.stop_index)]
    assert len(block_at) == n_buckets
    nothing_missing = [False] * n_buckets
    start = datetime(
        MADEUP_POLICY_START.year,
        MADEUP_POLICY_START.month,
        MADEUP_POLICY_START.day,
        tzinfo=ground_truth.SINGAPORE,
    ).astimezone(UTC)
    bucket = timedelta(seconds=dataset_rules.BUCKET_SECONDS)

    samples: list[label_policy.LabelSample] = []
    for offset in range(MADEUP_POLICY_DAYS):
        local_day = MADEUP_POLICY_START + timedelta(days=offset)
        for wait in generator.generate_waits_for_day(seed, region, local_day):
            if wait.travel_mode != label_policy.WAIT_TRAVEL_MODE:
                continue
            index = (wait.observed_at - start) // bucket
            # The bucket of the last instant of the wait, kept inside the range.
            end = wait.observed_at + timedelta(microseconds=int(wait.wait_minutes * 60_000_000))
            end_index = (end - timedelta(microseconds=1) - start) // bucket
            end_index = min(max(index, end_index), n_buckets - 1)
            split = block_at[index].name
            if split != dataset_rules.GAP_SPLIT_NAME and block_at[end_index].name != split:
                split = dataset_rules.GAP_SPLIT_NAME
            target_of = tuple(
                minutes
                for minutes, steps in zip(
                    forecast_rules.HORIZON_MINUTES, dataset_rules.HORIZON_STEPS, strict=True
                )
                if index - steps >= 0
                and dataset_rules.usable_sequence_end(
                    nothing_missing, index - steps, block_at[index - steps]
                )
            )
            samples.append(
                label_policy.LabelSample(
                    observed_at=wait.observed_at,
                    source="synthetic",
                    split=split,
                    target_of=target_of,
                )
            )
    return samples


@pytest.mark.parametrize("seed", MADEUP_POLICY_SEEDS)
@pytest.mark.parametrize("region", DEMO_REGIONS, ids=lambda region: region.name)
def test_the_generated_waits_meet_the_label_policy_counts_with_room(
    seed: int, region: DemoRegion
) -> None:
    """T-M-08 (GEN-4, POL-2): 56 invented days give every count rule at least twice its minimum.

    Counts only. Whether a model beats the constant guess is NOT tested here.
    """
    samples = policy_samples(seed, region)
    # Rule (label policy POL-2): the REAL training checks decide, on synthetic labels.
    outcome = label_policy.training_outcome(
        region.location_code,
        region.direction,
        label_policy.WAIT_TRAVEL_MODE,
        samples,
        synthetic=True,
    )
    assert outcome.enabled
    assert outcome.bands_passed == (0, 1, 2, 3)

    # Room: twice each minimum, so a pair does not pass or fail by chance.
    checks = {check.name: check for check in outcome.checks}
    calibration = checks["calibration_labels"].actual
    assert calibration is not None
    assert calibration >= 2 * label_policy.MIN_CALIBRATION_LABELS
    # Test-block labels that are targets, counted at each step as the policy counts them.
    test_targets = min(
        sum(1 for sample in samples if sample.split == "test" and minutes in sample.target_of)
        for minutes in forecast_rules.HORIZON_MINUTES
    )
    assert test_targets >= 2 * label_policy.MIN_TEST_LABELS
    # Every hour band of the counted labels (train, validation and calibration).
    per_band = [0] * len(label_policy.HOUR_BANDS)
    for sample in samples:
        if sample.split in ("train", "validation", "calibration"):
            local_hour = sample.observed_at.astimezone(ground_truth.SINGAPORE).hour
            per_band[label_policy.hour_band(local_hour)] += 1
    assert min(per_band) >= 2 * label_policy.MIN_LABELS_PER_HOUR_BAND


# ---------------------------------------------------------------------
# T-M-02 byte-identical files, right sha256 values, no clock value
# ---------------------------------------------------------------------
def test_two_bundles_of_the_same_seed_and_dates_are_byte_identical(tmp_path: Path) -> None:
    """T-M-02 (GEN-6): two write_bundle calls give the same bytes in every file."""
    first, second = tmp_path / "first", tmp_path / "second"
    # Rule (contract GEN-6): same seed and dates -> byte-identical files.
    manifest_a = generator.write_bundle(
        first, seed=MADEUP_SEED, start_date=MADEUP_START, end_date=MADEUP_END
    )
    manifest_b = generator.write_bundle(
        second, seed=MADEUP_SEED, start_date=MADEUP_START, end_date=MADEUP_END
    )
    assert manifest_a == manifest_b
    assert sorted(path.name for path in first.iterdir()) == sorted(ALL_FILES)
    for name in ALL_FILES:
        assert (first / name).read_bytes() == (second / name).read_bytes(), name


class NoClockDatetime(datetime):
    """datetime for the generator module: reading the clock fails the test."""

    @classmethod
    def now(cls, tz: Any = None) -> "NoClockDatetime":
        raise AssertionError("write_bundle must not read the clock")

    @classmethod
    def utcnow(cls) -> "NoClockDatetime":
        raise AssertionError("write_bundle must not read the clock")

    @classmethod
    def today(cls) -> "NoClockDatetime":
        raise AssertionError("write_bundle must not read the clock")


class NoClockDate(date):
    """date for the generator module: reading the clock fails the test."""

    @classmethod
    def today(cls) -> "NoClockDate":
        raise AssertionError("write_bundle must not read the clock")


def test_the_manifest_lists_the_right_sha256_and_rows_and_no_clock_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-M-02 (GEN-5, GEN-6, CV6-3): sha256 and rows of each file; the keys; no clock read."""
    monkeypatch.setattr(generator, "datetime", NoClockDatetime)
    monkeypatch.setattr(generator, "date", NoClockDate)
    madeup_bundle_dir = tmp_path / "bundle"
    # Rule (contract GEN-5, GEN-6): no clock value is written, so none is read.
    generator.write_bundle(
        madeup_bundle_dir, seed=MADEUP_SEED, start_date=MADEUP_START, end_date=MADEUP_END
    )
    monkeypatch.undo()
    # Rule (contract GEN-5): the manifest names format, seed, dates, marker, notice, files.
    manifest = json.loads((madeup_bundle_dir / "generator_manifest.json").read_text("utf-8"))
    assert set(manifest) == {
        "format",
        "seed",
        "start_date",
        "end_date",
        "data_source",
        "notice",
        "assumptions",
        "files",
    }
    assert manifest["format"] == "demo_bundle_v1"
    assert manifest["seed"] == MADEUP_SEED
    assert manifest["start_date"] == "2026-09-01"
    assert manifest["end_date"] == "2026-09-02"
    assert manifest["data_source"] == "synthetic"
    assert set(manifest["files"]) == set(DATA_FILES)
    for name in DATA_FILES:
        data = (madeup_bundle_dir / name).read_bytes()
        assert manifest["files"][name] == {
            "sha256": hashlib.sha256(data).hexdigest(),
            "rows": {
                "regions.json": 4,
                "traffic_records.csv": 2 * 288 * 4,
                "wait_observations.csv": len(csv_lines(madeup_bundle_dir / name)) - 1,
            }[name],
        }
    # The files have the project's exact format (CV6-3): LF, no BOM, sorted JSON.
    for name in ALL_FILES:
        data = (madeup_bundle_dir / name).read_bytes()
        assert b"\r\n" not in data, name
        assert not data.startswith(b"\xef\xbb\xbf"), name
    for name in ("regions.json", "generator_manifest.json"):
        data = (madeup_bundle_dir / name).read_bytes()
        expected = json.dumps(
            json.loads(data), indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False
        )
        assert data == (expected + "\n").encode("utf-8"), name


# ---------------------------------------------------------------------
# T-M-03 invariants of every generated row
# ---------------------------------------------------------------------
def test_every_generated_record_keeps_the_invariants() -> None:
    """T-M-03 (GEN-3): counts, spacing, density, confidence and saturation rules on two days."""
    bundle = generator.generate(MADEUP_SEED, MADEUP_START, MADEUP_END)
    # Rule (contract GEN-3): every bucket of the two Singapore days, for each region.
    assert len(bundle.records) == 2 * 288 * 4
    first = datetime(2026, 8, 31, 16, 0, tzinfo=UTC)  # 2026-09-01 00:00 Singapore
    last = datetime(2026, 9, 2, 15, 55, tzinfo=UTC)  # 2026-09-02 23:55 Singapore
    assert min(r.observed_at for r in bundle.records) == first
    assert max(r.observed_at for r in bundle.records) == last
    assert len({(r.region_name, r.observed_at) for r in bundle.records}) == len(bundle.records)
    for record in bundle.records:
        counts = (
            record.car_count,
            record.motorcycle_count,
            record.bus_count,
            record.heavy_vehicle_count,
        )
        total = sum(counts)
        assert min(counts) >= 0
        assert (record.median_spacing is None) == (total < 3)
        if record.median_spacing is not None:
            assert 0.005 <= record.median_spacing <= 1.0
        assert 0.0 <= record.vehicle_density <= 1.0
        assert (record.mean_detection_confidence is None) == (total == 0)
        if record.mean_detection_confidence is not None:
            assert 0.35 <= record.mean_detection_confidence <= 0.85
        assert record.is_saturated == (total >= 30)
        assert record.observed_at.timestamp() % 300 == 0


def test_every_generated_wait_is_between_0_and_600_with_two_decimals() -> None:
    """T-M-03 (GEN-4): waits in 0..600, two decimals, car or motorcycle, 05:00 to 23:00 local."""
    bundle = generator.generate(MADEUP_SEED, MADEUP_START, MADEUP_END)
    # Rule (contract GEN-4): wait = clip(..., 0, 600) stored as Decimal(f"{wait:.2f}").
    assert len(bundle.waits) > 0
    pairs = {(region.location_code, region.direction) for region in DEMO_REGIONS}
    for wait in bundle.waits:
        assert Decimal(0) <= wait.wait_minutes <= Decimal(600)
        assert wait.wait_minutes.as_tuple().exponent == -2
        assert wait.travel_mode in ("car", "motorcycle")
        assert (wait.location_code, wait.direction) in pairs
        local = wait.observed_at.astimezone(ground_truth.SINGAPORE)
        assert 5 <= local.hour < 23
        assert local.date() in (MADEUP_START, MADEUP_END)
        assert wait.observed_at.microsecond == 0
    times = [wait.observed_at for wait in bundle.waits]
    assert times == sorted(times)


def test_every_csv_line_carries_the_synthetic_marker(madeup_bundle_dir: Path) -> None:
    """T-M-03 (GEN-5): exact headers and data_source / source = synthetic on every line."""
    # Rule (contract GEN-5): the marker is on every line of both CSV files.
    records = csv_lines(madeup_bundle_dir / "traffic_records.csv")
    waits = csv_lines(madeup_bundle_dir / "wait_observations.csv")
    assert records[0] == RECORD_HEADER
    assert waits[0] == WAIT_HEADER
    assert len(records) == 1 + 2 * 288 * 4
    assert len(waits) > 1
    assert all(line[-1] == "synthetic" for line in records[1:])
    assert all(line[-1] == "synthetic" for line in waits[1:])
    assert all(line[8] in ("0", "1") for line in records[1:])
    regions_document = json.loads((madeup_bundle_dir / "regions.json").read_text("utf-8"))
    assert regions_document["data_source"] == "synthetic"


# ---------------------------------------------------------------------
# T-M-04 assumptions and notice
# ---------------------------------------------------------------------
def test_every_assumption_ends_with_the_invented_phrase_and_the_notice_is_present(
    madeup_bundle_dir: Path,
) -> None:
    """T-M-04 (GEN-7, GEN-5): every assumption says it is invented; the manifest has the notice."""
    # Rule (contract GEN-7): each sentence ends with "(invented for the demonstration, ...)".
    assert len(generator.ASSUMPTIONS) >= 8
    for sentence in generator.ASSUMPTIONS:
        assert sentence.endswith(INVENTED_PHRASE), sentence
        assert sentence.isascii()
    manifest = json.loads((madeup_bundle_dir / "generator_manifest.json").read_text("utf-8"))
    assert manifest["notice"] == NOTICE_TEXT
    assert manifest["assumptions"] == list(generator.ASSUMPTIONS)


# ---------------------------------------------------------------------
# T-M-05 the four placeholder regions
# ---------------------------------------------------------------------
def test_the_four_demo_regions_pass_the_region_checks_and_cover_each_pair_once() -> None:
    """T-M-05 (GEN-2): geometry and name rules of app.ml.regions; cameras 2701 and 4703."""
    # Rule (contract GEN-2): the names, cameras, pairs and halves of DEMO_REGIONS.
    assert [region.name for region in DEMO_REGIONS] == [
        "demo_woodlands_sg_to_my",
        "demo_woodlands_my_to_sg",
        "demo_tuas_sg_to_my",
        "demo_tuas_my_to_sg",
    ]
    assert [region.index for region in DEMO_REGIONS] == [0, 1, 2, 3]
    assert [region.camera_source_id for region in DEMO_REGIONS] == ["2701", "2701", "4703", "4703"]
    assert [(region.location_code, region.direction) for region in DEMO_REGIONS] == [
        ("WOODLANDS", "SG_TO_MY"),
        ("WOODLANDS", "MY_TO_SG"),
        ("TUAS", "SG_TO_MY"),
        ("TUAS", "MY_TO_SG"),
    ]
    left = ((0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0))
    right = ((0.5, 0.0), (1.0, 0.0), (1.0, 1.0), (0.5, 1.0))
    assert [region.polygon for region in DEMO_REGIONS] == [left, right, left, right]
    assert [region.lane_axis for region in DEMO_REGIONS] == [
        ((0.25, 0.0), (0.25, 1.0)),
        ((0.75, 0.0), (0.75, 1.0)),
        ((0.25, 0.0), (0.25, 1.0)),
        ((0.75, 0.0), (0.75, 1.0)),
    ]
    for region in DEMO_REGIONS:
        ml_regions.validate_geometry(region.polygon, region.lane_axis)
        assert ml_regions.REGION_NAME_PATTERN.fullmatch(region.name) is not None
        assert region.name.startswith("demo_")
        assert region.location_code in ml_regions.REGION_CHECKPOINTS


# ---------------------------------------------------------------------
# T-M-06 read_bundle
# ---------------------------------------------------------------------
def test_read_bundle_gives_back_exactly_what_was_generated(madeup_bundle_dir: Path) -> None:
    """T-M-06 (GEN-5): a bundle read back equals the generated one (positive control)."""
    # Rule (contract GEN-5): read_bundle checks and parses the files write_bundle wrote.
    assert generator.read_bundle(madeup_bundle_dir) == generator.generate(
        MADEUP_SEED, MADEUP_START, MADEUP_END
    )


@pytest.mark.parametrize("name", DATA_FILES)
def test_read_bundle_refuses_a_file_changed_after_generation(
    madeup_bundle_dir: Path, name: str
) -> None:
    """T-M-06 (GEN-5): one changed byte -> ValueError (the sha256 differs)."""
    path = madeup_bundle_dir / name
    data = bytearray(path.read_bytes())
    data[-2] = ord("9") if data[-2] != ord("9") else ord("8")
    path.write_bytes(bytes(data))
    # Rule (contract GEN-5): read_bundle checks every sha256.
    with pytest.raises(ValueError):
        generator.read_bundle(madeup_bundle_dir)


@pytest.mark.parametrize("name", ["traffic_records.csv", "wait_observations.csv"])
def test_read_bundle_refuses_a_line_without_the_synthetic_marker(
    madeup_bundle_dir: Path, name: str
) -> None:
    """T-M-06 (GEN-5): a line marked 'real' is refused even when its sha256 was updated."""
    path = madeup_bundle_dir / name
    lines = path.read_text(encoding="utf-8").split("\n")
    assert lines[1].endswith(",synthetic")
    lines[1] = lines[1][: -len("synthetic")] + "real"
    data = "\n".join(lines).encode("utf-8")
    path.write_bytes(data)
    manifest_path = madeup_bundle_dir / "generator_manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))
    manifest["files"][name]["sha256"] = hashlib.sha256(data).hexdigest()
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", "utf-8")
    # Rule (contract GEN-5): a file without the marker on every line is a ValueError.
    with pytest.raises(ValueError, match="synthetic"):
        generator.read_bundle(madeup_bundle_dir)


def test_read_bundle_refuses_another_format(madeup_bundle_dir: Path) -> None:
    """T-M-06 (GEN-5): a manifest of another format is a ValueError."""
    manifest_path = madeup_bundle_dir / "generator_manifest.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))
    manifest["format"] = "madeup_bundle_v0"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", "utf-8")
    # Rule (contract GEN-5): read_bundle checks the format.
    with pytest.raises(ValueError):
        generator.read_bundle(madeup_bundle_dir)


# ---------------------------------------------------------------------
# T-M-07 the command
# ---------------------------------------------------------------------
@pytest.fixture
def command_settings(monkeypatch: pytest.MonkeyPatch) -> dict[str, Settings]:
    """Let prepare_ml_command read made-up settings; logging set-up and "today" are fakes."""
    chosen: dict[str, Settings] = {"settings": Settings(_env_file=None, app_env="test")}
    monkeypatch.setattr(ml_startup, "get_settings", lambda: chosen["settings"])
    monkeypatch.setattr(ml_startup, "configure_logging", lambda settings: None)
    monkeypatch.setattr(ground_truth, "singapore_date", lambda at: MADEUP_TODAY)
    return chosen


def test_the_command_in_test_mode_without_output_dir_is_refused(
    command_settings: dict[str, Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-07 (GEN-1, MLS-3): APP_ENV=test needs --output-dir outside ml -> exit 2."""
    before = generator.GENERATED_DIR.exists()
    # Rule (contract GEN-1): with APP_ENV=test --output-dir is required.
    exit_code = generator.main(["--start-date", "2026-09-01", "--end-date", "2026-09-07"])
    assert exit_code == 2
    assert "--output-dir" in capsys.readouterr().err
    assert generator.GENERATED_DIR.exists() == before


@pytest.mark.parametrize("end_date", ["2026-11-19", "2026-11-20"])
def test_the_command_refuses_an_end_date_that_has_not_ended(
    command_settings: dict[str, Settings],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    end_date: str,
) -> None:
    """T-M-07 (GEN-1): an --end-date of today or later in Singapore -> exit 2, nothing written."""
    output = tmp_path / "out"
    # Rule (contract GEN-1): "the last generated day must have ended".
    exit_code = generator.main(
        ["--output-dir", str(output), "--start-date", "2026-11-10", "--end-date", end_date]
    )
    assert exit_code == 2
    assert "the last generated day must have ended" in capsys.readouterr().err
    assert not output.exists()


def test_the_command_refuses_a_start_after_the_end(
    command_settings: dict[str, Settings], tmp_path: Path
) -> None:
    """T-M-07 (GEN-1): a start date after the end date -> exit 2, nothing written."""
    output = tmp_path / "out"
    # Rule (contract GEN-1): a start after the end is refused.
    exit_code = generator.main(
        ["--output-dir", str(output), "--start-date", "2026-09-05", "--end-date", "2026-09-04"]
    )
    assert exit_code == 2
    assert not output.exists()


def test_the_command_in_real_mode_refuses_a_folder_outside_ml_data_synthetic(
    command_settings: dict[str, Settings], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-07 (GEN-1, MLS-3): in real mode the bundle may only go under ml/data/synthetic."""
    command_settings["settings"] = Settings(_env_file=None, app_env="development", demo_mode=False)
    output = tmp_path / "out"
    # Rule (contract GEN-1): real and demo mode only under ml/data/synthetic.
    exit_code = generator.main(
        ["--output-dir", str(output), "--start-date", "2026-09-01", "--end-date", "2026-09-02"]
    )
    assert exit_code == 2
    assert "ml/data/synthetic" in capsys.readouterr().err
    assert not output.exists()


def test_the_command_writes_the_bundle_for_past_days(
    command_settings: dict[str, Settings], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-07 (GEN-1, GEN-6): a past range in test mode -> exit 0, the files of write_bundle."""
    output = tmp_path / "out"
    reference = tmp_path / "reference"
    generator.write_bundle(
        reference, seed=MADEUP_SEED, start_date=MADEUP_START, end_date=MADEUP_END
    )
    # Rule (contract GEN-1): the command writes the bundle of the given seed and dates.
    exit_code = generator.main(
        [
            "--output-dir",
            str(output),
            "--seed",
            str(MADEUP_SEED),
            "--start-date",
            "2026-09-01",
            "--end-date",
            "2026-09-02",
        ]
    )
    assert exit_code == 0
    for name in ALL_FILES:
        assert (output / name).read_bytes() == (reference / name).read_bytes(), name
    assert NOTICE_TEXT in capsys.readouterr().out
