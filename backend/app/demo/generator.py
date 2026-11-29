"""The seeded generator of the demonstration data (contract section 11.2).

It invents traffic rows and waiting times for the four placeholder regions of
app.demo.regions. NOTHING it makes is real traffic: every formula below is
invented for the demonstration and is not a finding. The files it writes say
so, and every line of them carries the marker "synthetic".

How the numbers are made (GEN-3, GEN-4):
- one random stream per (seed, region, 5-minute bucket), so the values of a
  bucket depend only on these three things and never on the order of the
  calls (numpy SeedSequence: a way to turn several numbers into one
  independent random stream);
- the number of cars of a bucket follows a Poisson draw (a random whole
  number around a mean) whose mean has a morning and an evening peak;
- one stream per (seed, region, Singapore day) for the waiting times, about
  40 a day per checkpoint and direction, longer when the generated count of
  that moment is higher.

The command:
    python -m app.demo.generator [--seed N] [--start-date D] [--end-date D]
                                 [--output-dir DIR]
writes the bundle (four files) into ml/data/synthetic/generated/ by default.
The last day must have ended in Singapore, so no generated row lies in the
future. The reset script (app.demo.reset) calls write_bundle() directly.

Same seed and same dates give byte-identical files (GEN-6): no clock value is
written anywhere.
"""

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final

import numpy as np

from app.core.config import PROJECT_ROOT
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.demo.regions import DEMO_REGION_NAMES, DEMO_REGIONS, DemoRegion
from app.ml import dataset_rules, ground_truth
from app.workers.ml_startup import check_ml_output_folder, prepare_ml_command
from app.workers.startup import EXIT_ERROR, EXIT_OK, StartupRefused, report_refusal

# A fixed name, not __name__: run with "python -m" the module is "__main__",
# whose lines would not reach the handler of the logger "app".
logger = get_logger("app.demo.generator")

# (P) starting values of the demonstration (contract choice C-21).
DEFAULT_SEED: Final[int] = 20261119
DEFAULT_DAYS: Final[int] = 56
# The mean number of invented waits a day, for one checkpoint and direction.
# Invented for the demonstration, not a finding. 40 gives each pair about 32
# car waits a day, so the count rules of the label policy (app.ml.label_policy)
# are met with room. It was 8 until 25 November 2026; with so few waits a pair
# met or missed the 30 calibration labels by chance.
WAITS_PER_DAY_MEAN: Final[int] = 40
GENERATOR_FORMAT: Final[str] = "demo_bundle_v1"
GENERATED_DIR: Final[Path] = PROJECT_ROOT / "ml" / "data" / "synthetic" / "generated"

SYNTHETIC_MARKER: Final[str] = "synthetic"
NOTICE: Final[str] = (
    "Generated data for the demonstration only. Invented patterns, not real traffic."
)
INVENTED: Final[str] = "(invented for the demonstration, not a finding)"
ASSUMPTIONS: Final[tuple[str, ...]] = (
    "Daily shape: the mean number of cars of a 5-minute bucket is 2 plus Gaussian peaks; "
    "towards Singapore (MY_TO_SG) a morning peak of 14 at 06:30 (width 1.5 h) and an evening "
    "peak of 6 at 17:30 (width 2 h); towards Malaysia (SG_TO_MY) a morning peak of 5 at 08:00 "
    "(width 1.5 h) and an evening peak of 14 at 18:30 (width 2 h); Tuas has 0.6 times the "
    f"Woodlands traffic {INVENTED}",
    "Weekday factors: the morning peak towards Singapore is 0.4 times as high on Saturday and "
    "Sunday; the evening peak towards Malaysia is 1.5 times as high on Friday and 1.3 times on "
    f"Sunday {INVENTED}",
    "Class mix: motorcycles have 0.8 times the car mean at Woodlands and 0.3 times at Tuas; "
    "buses have a mean of 0.3 a bucket; heavy vehicles 0.5 a bucket from 05:00 to 20:00 and "
    f"0.2 otherwise; every count is a Poisson draw {INVENTED}",
    "Density formula: 0.015 per car, 0.006 per motorcycle, 0.04 per bus and 0.04 per heavy "
    f"vehicle, plus normal noise with standard deviation 0.01, kept between 0 and 1 {INVENTED}",
    "Spacing formula: no spacing under 3 vehicles; otherwise a uniform factor between 0.7 and "
    f"1.3 divided by (vehicles + 1), kept between 0.005 and 1 {INVENTED}",
    "Detection confidence: a uniform value between 0.35 and 0.85, none for an empty bucket "
    f"{INVENTED}",
    f"Saturation rule: a bucket with 30 or more vehicles is saturated {INVENTED}",
    "Wait relation: a waiting time is 5 minutes plus 1.5 minutes per generated vehicle of the "
    "bucket in which the vehicle joined the queue, plus normal noise with standard deviation "
    f"4 minutes, kept between 0 and 600 minutes {INVENTED}",
    f"Waits a day: a Poisson number with mean {WAITS_PER_DAY_MEAN} per checkpoint and direction "
    "and Singapore day, joining between 05:00 and 23:00 local time, 80 percent of them cars and "
    "the rest "
    f"motorcycles {INVENTED}",
)

REGIONS_FILE: Final[str] = "regions.json"
RECORDS_FILE: Final[str] = "traffic_records.csv"
WAITS_FILE: Final[str] = "wait_observations.csv"
MANIFEST_FILE: Final[str] = "generator_manifest.json"
DATA_FILES: Final[tuple[str, ...]] = (REGIONS_FILE, RECORDS_FILE, WAITS_FILE)

RECORD_COLUMNS: Final[tuple[str, ...]] = (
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
)
WAIT_COLUMNS: Final[tuple[str, ...]] = (
    "location_code",
    "direction",
    "travel_mode",
    "observed_at",
    "wait_minutes",
    "source",
)

# The part numbers of the two random streams (GEN-3, GEN-4).
_TRAFFIC_STREAM: Final[int] = 1
_WAIT_STREAM: Final[int] = 2
_MAX_WAIT_MINUTES: Final[float] = 600.0
_FLOAT_FORMAT: Final[str] = "%.10g"
# A count field of traffic_records.csv: ASCII digits only.
_COUNT_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9]{1,9}")


@dataclass(frozen=True, slots=True)
class GeneratedRecord:
    """The invented values of one region and one 5-minute bucket."""

    region_name: str
    observed_at: datetime  # bucket start, UTC
    car_count: int
    motorcycle_count: int
    bus_count: int
    heavy_vehicle_count: int
    vehicle_density: float
    median_spacing: float | None
    is_saturated: bool
    mean_detection_confidence: float | None

    @property
    def total_vehicle_count(self) -> int:
        """The sum of the four counts."""
        return self.car_count + self.motorcycle_count + self.bus_count + self.heavy_vehicle_count


@dataclass(frozen=True, slots=True)
class GeneratedWait:
    """One invented waiting time."""

    location_code: str
    direction: str
    travel_mode: str
    observed_at: datetime  # UTC, whole seconds
    wait_minutes: Decimal


@dataclass(frozen=True, slots=True)
class Bundle:
    """Everything the generator made for one seed and one range of Singapore days."""

    seed: int
    start_date: date
    end_date: date
    regions: tuple[DemoRegion, ...]
    records: tuple[GeneratedRecord, ...]
    waits: tuple[GeneratedWait, ...]


# ---------------------------------------------------------------------
# The invented model
# ---------------------------------------------------------------------
def _peak(hour: float, centre: float, width: float) -> float:
    """A bell-shaped peak: 1 at the centre hour, smaller further away."""
    return math.exp(-0.5 * ((hour - centre) / width) ** 2)


def _mean_cars(region: DemoRegion, hour: float, weekday: int) -> float:
    """The mean number of cars of one bucket (GEN-3). weekday: Monday is 0."""
    if region.direction == "MY_TO_SG":
        weekend = 0.4 if weekday in (5, 6) else 1.0
        lam = 2.0 + 14.0 * weekend * _peak(hour, 6.5, 1.5) + 6.0 * _peak(hour, 17.5, 2.0)
    else:
        if weekday == 4:
            evening = 1.5
        elif weekday == 6:
            evening = 1.3
        else:
            evening = 1.0
        lam = 2.0 + 5.0 * _peak(hour, 8.0, 1.5) + 14.0 * evening * _peak(hour, 18.5, 2.0)
    if region.location_code == "TUAS":
        lam *= 0.6
    return lam


def _require_bucket_start(at: datetime) -> int:
    """The epoch seconds of a bucket start; ValueError for a naive time or another time."""
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("bucket_start must carry a time zone (use UTC)")
    if dataset_rules.bucket_start(at) != at:
        raise ValueError("bucket_start must be the start of a 5-minute bucket")
    elapsed = at - datetime(1970, 1, 1, tzinfo=UTC)
    return elapsed.days * 86_400 + elapsed.seconds


def generate_bucket(seed: int, region: DemoRegion, bucket_start: datetime) -> GeneratedRecord:
    """The invented values of one region and one bucket (GEN-3).

    The values depend only on the seed, the region and the bucket.
    """
    epoch_seconds = _require_bucket_start(bucket_start)
    rng = np.random.default_rng(
        np.random.SeedSequence(
            [seed, _TRAFFIC_STREAM, region.index, epoch_seconds // dataset_rules.BUCKET_SECONDS]
        )
    )
    local = bucket_start.astimezone(ground_truth.SINGAPORE)
    hour = local.hour + local.minute / 60.0
    lam = _mean_cars(region, hour, local.weekday())
    motorcycle_factor = 0.8 if region.location_code == "WOODLANDS" else 0.3

    # The draws, always in this order (GEN-3).
    car = int(rng.poisson(lam))
    motorcycle = int(rng.poisson(lam * motorcycle_factor))
    bus = int(rng.poisson(0.3))
    heavy = int(rng.poisson(0.2 + 0.3 * (1.0 if 5 <= hour < 20 else 0.0)))
    noise = float(rng.normal(0.0, 0.01))
    u_spacing = float(rng.uniform(0.7, 1.3))
    u_conf = float(rng.uniform(0.35, 0.85))

    total = car + motorcycle + bus + heavy
    density_raw = 0.015 * car + 0.006 * motorcycle + 0.04 * bus + 0.04 * heavy + noise
    density = round(min(max(density_raw, 0.0), 1.0), 6) + 0.0
    spacing = None if total < 3 else round(min(max(u_spacing / (total + 1), 0.005), 1.0), 6)
    confidence = None if total == 0 else round(u_conf, 4)
    return GeneratedRecord(
        region_name=region.name,
        observed_at=bucket_start.astimezone(UTC),
        car_count=car,
        motorcycle_count=motorcycle,
        bus_count=bus,
        heavy_vehicle_count=heavy,
        vehicle_density=density,
        median_spacing=spacing,
        is_saturated=total >= 30,
        mean_detection_confidence=confidence,
    )


def _local_midnight(local_day: date) -> datetime:
    """The start of a Singapore day, as an aware UTC datetime."""
    start = datetime(local_day.year, local_day.month, local_day.day, tzinfo=ground_truth.SINGAPORE)
    return start.astimezone(UTC)


def generate_waits_for_day(seed: int, region: DemoRegion, local_day: date) -> list[GeneratedWait]:
    """The invented waiting times of one checkpoint and direction on one Singapore day (GEN-4)."""
    rng = np.random.default_rng(
        np.random.SeedSequence([seed, _WAIT_STREAM, region.index, local_day.toordinal()])
    )
    midnight = _local_midnight(local_day)
    count = int(rng.poisson(WAITS_PER_DAY_MEAN))
    waits: list[GeneratedWait] = []
    for _ in range(count):
        offset_seconds = int(rng.integers(5 * 3600, 23 * 3600))
        joined = midnight + timedelta(seconds=offset_seconds)
        travel_mode = "car" if float(rng.random()) < 0.8 else "motorcycle"
        bucket = generate_bucket(seed, region, dataset_rules.bucket_start(joined))
        raw = 5.0 + 1.5 * bucket.total_vehicle_count + float(rng.normal(0.0, 4.0))
        # "+ 0.0" turns a negative zero into 0.0, so the text is never "-0.00".
        wait = min(max(raw, 0.0), _MAX_WAIT_MINUTES) + 0.0
        waits.append(
            GeneratedWait(
                location_code=region.location_code,
                direction=region.direction,
                travel_mode=travel_mode,
                observed_at=joined,
                wait_minutes=Decimal(f"{wait:.2f}"),
            )
        )
    waits.sort(key=lambda item: item.observed_at)
    return waits


def _days(start_date: date, end_date: date) -> list[date]:
    """Every date from start_date to end_date, both included."""
    return [
        start_date + timedelta(days=offset) for offset in range((end_date - start_date).days + 1)
    ]


def generate(seed: int, start_date: date, end_date: date) -> Bundle:
    """Every invented record and wait of the Singapore days start_date to end_date.

    Records: every 5-minute bucket of those days, for each of the four regions,
    in time order (then region order). Waits: in time order.
    """
    if start_date > end_date:
        raise ValueError("start_date must not be after end_date")
    first_bucket = _local_midnight(start_date)
    stop = _local_midnight(end_date + timedelta(days=1))
    step = timedelta(seconds=dataset_rules.BUCKET_SECONDS)
    bucket_count = int((stop - first_bucket) / step)

    records: list[GeneratedRecord] = []
    for index in range(bucket_count):
        bucket = first_bucket + index * step
        for region in DEMO_REGIONS:
            records.append(generate_bucket(seed, region, bucket))

    waits: list[GeneratedWait] = []
    for local_day in _days(start_date, end_date):
        for region in DEMO_REGIONS:
            waits.extend(generate_waits_for_day(seed, region, local_day))
    waits.sort(key=lambda item: (item.observed_at, item.location_code, item.direction))

    return Bundle(
        seed=seed,
        start_date=start_date,
        end_date=end_date,
        regions=DEMO_REGIONS,
        records=tuple(records),
        waits=tuple(waits),
    )


# ---------------------------------------------------------------------
# Files (GEN-5)
# ---------------------------------------------------------------------
def _json_bytes(value: Any) -> bytes:
    """The project's JSON format (CV6-3) as UTF-8 bytes."""
    text = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n"
    return text.encode("utf-8")


def _write_atomic(path: Path, data: bytes) -> None:
    """Write a file atomically: a temporary file in the same folder, fsync, then replace."""
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def _number(value: float | None) -> str:
    """A float as CSV text (CV6-3): '%.10g', and an empty text for None."""
    return "" if value is None else _FLOAT_FORMAT % value


def _region_entry(region: DemoRegion) -> dict[str, Any]:
    """One region as a JSON object."""
    return {
        "index": region.index,
        "camera": region.camera_source_id,
        "name": region.name,
        "location_code": region.location_code,
        "direction": region.direction,
        "polygon": [[float(x), float(y)] for x, y in region.polygon],
        "lane_axis": [[float(x), float(y)] for x, y in region.lane_axis],
    }


def _regions_document() -> dict[str, Any]:
    """The content of regions.json."""
    return {
        "format": GENERATOR_FORMAT,
        "data_source": SYNTHETIC_MARKER,
        "notice": NOTICE,
        "regions": [_region_entry(region) for region in DEMO_REGIONS],
    }


def _csv_bytes(header: Sequence[str], rows: Sequence[Sequence[str]]) -> bytes:
    """CSV text (CV6-3): UTF-8 without a byte order mark, LF line ends."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _record_line(record: GeneratedRecord) -> list[str]:
    """One line of traffic_records.csv."""
    return [
        record.region_name,
        record.observed_at.astimezone(UTC).isoformat(),
        str(record.car_count),
        str(record.motorcycle_count),
        str(record.bus_count),
        str(record.heavy_vehicle_count),
        _number(record.vehicle_density),
        _number(record.median_spacing),
        "1" if record.is_saturated else "0",
        _number(record.mean_detection_confidence),
        SYNTHETIC_MARKER,
    ]


def _wait_line(wait: GeneratedWait) -> list[str]:
    """One line of wait_observations.csv."""
    return [
        wait.location_code,
        wait.direction,
        wait.travel_mode,
        wait.observed_at.astimezone(UTC).isoformat(),
        str(wait.wait_minutes),
        SYNTHETIC_MARKER,
    ]


def write_bundle(folder: Path, *, seed: int, start_date: date, end_date: date) -> dict[str, Any]:
    """Generate the bundle and write its four files into folder; return the manifest.

    Files (GEN-5): regions.json, traffic_records.csv, wait_observations.csv
    and generator_manifest.json (written last, with the SHA-256 and the row
    count of the other three). The dates are not checked here (GEN-1); the
    command checks them.
    """
    bundle = generate(seed, start_date, end_date)
    contents: dict[str, tuple[bytes, int]] = {
        REGIONS_FILE: (_json_bytes(_regions_document()), len(DEMO_REGIONS)),
        RECORDS_FILE: (
            _csv_bytes(RECORD_COLUMNS, [_record_line(record) for record in bundle.records]),
            len(bundle.records),
        ),
        WAITS_FILE: (
            _csv_bytes(WAIT_COLUMNS, [_wait_line(wait) for wait in bundle.waits]),
            len(bundle.waits),
        ),
    }

    folder.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict[str, Any]] = {}
    for name in DATA_FILES:
        data, rows = contents[name]
        _write_atomic(folder / name, data)
        files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "rows": rows}

    manifest: dict[str, Any] = {
        "format": GENERATOR_FORMAT,
        "seed": int(seed),
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "data_source": SYNTHETIC_MARKER,
        "notice": NOTICE,
        "assumptions": list(ASSUMPTIONS),
        "files": files,
    }
    _write_atomic(folder / MANIFEST_FILE, _json_bytes(manifest))
    return manifest


# ---------------------------------------------------------------------
# Reading a bundle back (GEN-5)
# ---------------------------------------------------------------------
def read_manifest(folder: Path) -> dict[str, Any]:
    """Read and check generator_manifest.json; ValueError when it is not a demo bundle."""
    try:
        manifest = json.loads((folder / MANIFEST_FILE).read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise ValueError("generator_manifest.json is not valid JSON") from None
    if not isinstance(manifest, dict):
        raise ValueError("generator_manifest.json must hold one JSON object")
    if manifest.get("format") != GENERATOR_FORMAT:
        raise ValueError(f"generator_manifest.json: format must be {GENERATOR_FORMAT}")
    if manifest.get("data_source") != SYNTHETIC_MARKER:
        raise ValueError("generator_manifest.json: data_source must be synthetic")
    seed = manifest.get("seed")
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ValueError("generator_manifest.json: seed must be a whole number of 0 or more")
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != set(DATA_FILES):
        raise ValueError("generator_manifest.json: files must list exactly the three data files")
    return manifest


def _checked_file(folder: Path, name: str, entry: Any) -> bytes:
    """The bytes of one data file, after its SHA-256 was compared with the manifest."""
    if not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
        raise ValueError(f"generator_manifest.json: no sha256 for {name}")
    data = (folder / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"{name} was changed after it was generated (SHA-256 differs)")
    return data


def _csv_rows(data: bytes, name: str, header: Sequence[str]) -> list[list[str]]:
    """The data lines of a CSV file whose header must be exactly header."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{name} is not UTF-8 text") from None
    lines = list(csv.reader(io.StringIO(text, newline="")))
    if not lines or lines[0] != list(header):
        raise ValueError(f"{name}: the header line is not the expected one")
    rows = lines[1:]
    for number, row in enumerate(rows, start=2):
        if len(row) != len(header):
            raise ValueError(f"{name}: line {number} has the wrong number of fields")
        if row[-1] != SYNTHETIC_MARKER:
            raise ValueError(f"{name}: line {number} is not marked synthetic")
    return rows


def _parse_time(text: str, name: str, number: int) -> datetime:
    """An aware ISO time of a CSV field, in UTC."""
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{name}: line {number} has a time that cannot be read") from None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name}: line {number} has a time without a time zone")
    return value.astimezone(UTC)


def _parse_count(text: str, name: str, number: int) -> int:
    """A whole number of 0 or more."""
    if _COUNT_PATTERN.fullmatch(text) is None:
        raise ValueError(f"{name}: line {number} has a count that is not a whole number")
    return int(text)


def _parse_unit(text: str, name: str, number: int) -> float:
    """A finite number between 0 and 1."""
    try:
        value = float(text)
    except ValueError:
        raise ValueError(f"{name}: line {number} has a number that cannot be read") from None
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{name}: line {number} has a number outside 0 to 1")
    return value


def _parse_optional_unit(text: str, name: str, number: int) -> float | None:
    """A number between 0 and 1, or None for an empty field."""
    return None if text == "" else _parse_unit(text, name, number)


def _parse_record(row: list[str], number: int) -> GeneratedRecord:
    """One line of traffic_records.csv."""
    name = RECORDS_FILE
    if row[0] not in DEMO_REGION_NAMES:
        raise ValueError(f"{name}: line {number} names a region that is not a demo region")
    observed_at = _parse_time(row[1], name, number)
    if dataset_rules.bucket_start(observed_at) != observed_at:
        raise ValueError(f"{name}: line {number} is not at the start of a 5-minute bucket")
    if row[8] not in ("0", "1"):
        raise ValueError(f"{name}: line {number} has is_saturated other than 0 or 1")
    return GeneratedRecord(
        region_name=row[0],
        observed_at=observed_at,
        car_count=_parse_count(row[2], name, number),
        motorcycle_count=_parse_count(row[3], name, number),
        bus_count=_parse_count(row[4], name, number),
        heavy_vehicle_count=_parse_count(row[5], name, number),
        vehicle_density=_parse_unit(row[6], name, number),
        median_spacing=_parse_optional_unit(row[7], name, number),
        is_saturated=row[8] == "1",
        mean_detection_confidence=_parse_optional_unit(row[9], name, number),
    )


def _parse_wait(row: list[str], number: int) -> GeneratedWait:
    """One line of wait_observations.csv."""
    name = WAITS_FILE
    pairs = {(region.location_code, region.direction) for region in DEMO_REGIONS}
    if (row[0], row[1]) not in pairs:
        raise ValueError(f"{name}: line {number} is not a demo checkpoint and direction")
    if row[2] not in ("car", "motorcycle"):
        raise ValueError(f"{name}: line {number} has an unexpected travel mode")
    try:
        minutes = Decimal(row[4])
    except InvalidOperation:
        raise ValueError(f"{name}: line {number} has a wait that cannot be read") from None
    exponent = minutes.as_tuple().exponent
    if (
        not minutes.is_finite()
        or not isinstance(exponent, int)
        or exponent < -2
        or not Decimal(0) <= minutes <= Decimal(600)
    ):
        raise ValueError(f"{name}: line {number} has a wait outside 0 to 600 with 2 decimals")
    return GeneratedWait(
        location_code=row[0],
        direction=row[1],
        travel_mode=row[2],
        observed_at=_parse_time(row[3], name, number),
        wait_minutes=minutes,
    )


def _parse_date(value: Any, what: str) -> date:
    """An ISO date of the manifest."""
    if not isinstance(value, str):
        raise ValueError(f"generator_manifest.json: {what} must be a date text")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"generator_manifest.json: {what} is not a date") from None


def read_bundle(folder: Path) -> Bundle:
    """Read a bundle written by write_bundle and check it; ValueError on any problem.

    Checked: the format, the SHA-256 and the row count of every data file,
    the four demonstration regions, the header of each CSV file and the marker
    "synthetic" on EVERY line.
    """
    manifest = read_manifest(folder)
    start_date = _parse_date(manifest.get("start_date"), "start_date")
    end_date = _parse_date(manifest.get("end_date"), "end_date")
    if start_date > end_date:
        raise ValueError("generator_manifest.json: start_date is after end_date")
    files = manifest["files"]

    regions_data = _checked_file(folder, REGIONS_FILE, files[REGIONS_FILE])
    try:
        regions_document = json.loads(regions_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("regions.json is not valid JSON") from None
    if regions_document != _regions_document():
        raise ValueError("regions.json does not hold the four demonstration regions")

    record_rows = _csv_rows(
        _checked_file(folder, RECORDS_FILE, files[RECORDS_FILE]), RECORDS_FILE, RECORD_COLUMNS
    )
    wait_rows = _csv_rows(
        _checked_file(folder, WAITS_FILE, files[WAITS_FILE]), WAITS_FILE, WAIT_COLUMNS
    )
    for name, count in ((RECORDS_FILE, len(record_rows)), (WAITS_FILE, len(wait_rows))):
        if files[name].get("rows") != count:
            raise ValueError(f"{name}: the number of lines differs from the manifest")

    records = tuple(_parse_record(row, number) for number, row in enumerate(record_rows, 2))
    waits = tuple(_parse_wait(row, number) for number, row in enumerate(wait_rows, 2))
    return Bundle(
        seed=int(manifest["seed"]),
        start_date=start_date,
        end_date=end_date,
        regions=DEMO_REGIONS,
        records=records,
        waits=waits,
    )


# ---------------------------------------------------------------------
# The command (GEN-1)
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The command-line options of the generator."""
    parser = argparse.ArgumentParser(
        prog="python -m app.demo.generator",
        description=(
            "Write the invented demonstration data (synthetic, not real traffic) into "
            "ml/data/synthetic/generated/."
        ),
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="random seed (0 or more)")
    parser.add_argument(
        "--start-date",
        type=date.fromisoformat,
        default=None,
        help="first Singapore day (YYYY-MM-DD); default: the end date minus 55 days",
    )
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=None,
        help="last Singapore day (YYYY-MM-DD); default: yesterday; it must have ended",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=(
            "folder of the bundle; default ml/data/synthetic/generated (required with APP_ENV=test)"
        ),
    )
    return parser


def _shown_path(folder: Path) -> str:
    """A folder for a printed line: relative to the project root when it is inside it."""
    try:
        return folder.relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return str(folder)


def main(argv: Sequence[str] | None = None) -> int:
    """Write the demonstration bundle; returns the exit code (0 done, 1 error, 2 refused)."""
    args = build_parser().parse_args(argv)
    try:
        context = prepare_ml_command("demo_generate", needs_database=False)
        folder = check_ml_output_folder(
            context.settings,
            GENERATED_DIR if args.output_dir is None else args.output_dir,
            option="--output-dir",
            synthetic_output=True,
        )
        if args.seed < 0:
            raise StartupRefused("--seed must be 0 or more")
        today = ground_truth.singapore_date(datetime.now(UTC))
        end_date = today - timedelta(days=1) if args.end_date is None else args.end_date
        if end_date >= today:
            raise StartupRefused("--end-date: the last generated day must have ended")
        start_date = (
            end_date - timedelta(days=DEFAULT_DAYS - 1)
            if args.start_date is None
            else args.start_date
        )
        if start_date > end_date:
            raise StartupRefused("--start-date must not be after --end-date")
    except StartupRefused as refusal:
        return report_refusal(refusal)

    try:
        manifest = write_bundle(folder, seed=args.seed, start_date=start_date, end_date=end_date)
    except Exception as exc:
        logger.error("the generator failed: %s", describe_exception(exc))
        print(f"the generator failed: {describe_exception(exc)}")
        return EXIT_ERROR

    files = manifest["files"]
    print(f"Demonstration bundle written to {_shown_path(folder)}")
    print(f"  {NOTICE}")
    print(f"  seed {args.seed}, Singapore days {start_date.isoformat()} to {end_date.isoformat()}")
    for name in DATA_FILES:
        print(f"  {name}: {files[name]['rows']} rows")
    logger.info(
        "demonstration bundle written: %d records, %d waits",
        files[RECORDS_FILE]["rows"],
        files[WAITS_FILE]["rows"],
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
