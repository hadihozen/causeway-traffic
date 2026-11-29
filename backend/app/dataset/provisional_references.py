"""PROVISIONAL score references and class thresholds for a NEW detector version (section 10).

    python ml\\preprocessing\\provisional_references.py --start-date 2026-09-01
        --end-date 2026-09-28 [--dry-run]
    (the same as: python -m app.dataset.provisional_references ...)

The congestion score of a region needs two references (n_ref, g_ref: the 95th
percentiles of its vehicle count and median spacing over a reference period),
and a congestion level needs three class thresholds per checkpoint and
direction (the 50th, 80th and 95th percentiles of the 5-minute combined
scores). Phase 5 had no period of real rows to compute them, so the active
detector version has no "scoring" block and no level is shown.

This command computes them from a period of REAL rows of the connected
database and writes a NEW detector version file with the SAME weights and
detection settings plus hyperparameters.scoring, and registers it (not
active). Activation stays a separate owner step.

PROVISIONAL values are used only to display a level. They never enter a
training dataset or a reported metric (ml_plan sections 3 and 7): the dataset
builder computes its own final references and never reads this block.

The command refuses (exit 2, nothing written) when the period is not
completely analysed (a pending frame, or a region with rows in less than 80 %
of the period's buckets) or has too little data. Exit codes: 0 done (also
"already registered"), 1 error, 2 refused, 3 the database did not answer.
"""

import argparse
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd
from pydantic import ValidationError
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError

from app.core.config import PROJECT_ROOT, Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.dataset import aggregate, build, reads
from app.dataset.calendar_features import format_utc
from app.ml import dataset_rules, ground_truth, references
from app.ml.detector_config import VERSION_PATTERN, DetectorVersionFile
from app.ml.references import RegionReferenceResult, ThresholdResult
from app.services.http_client import SessionFactory
from app.workers import register_detector
from app.workers.ml_startup import (
    check_ml_output_folder,
    prepare_ml_command,
    snapshot_connection,
)
from app.workers.register_detector import RegisterResult
from app.workers.startup import (
    EXIT_DATABASE_UNREACHABLE,
    EXIT_ERROR,
    EXIT_OK,
    EXIT_REFUSED,
    StartupRefused,
    report_refusal,
)

# The name is written out: under "python -m" this module's __name__ is "__main__".
LOGGER_NAME: Final[str] = "app.dataset.provisional_references"
logger = get_logger(LOGGER_NAME)

COMMAND_NAME: Final[str] = "provisional_references"
DEFAULT_OUTPUT_DIR: Final[Path] = PROJECT_ROOT / "ml" / "computer_vision" / "detector_versions"
REPORT_FORMAT: Final[str] = "provisional_references_v1"
MIN_PERIOD_DAYS: Final[int] = 7
MAX_PERIOD_DAYS: Final[int] = 56
EXPECTED_PERIOD_DAYS: Final[int] = 28  # ml_plan section 3: four weeks
_REF_SUFFIX: Final[re.Pattern[str]] = re.compile(r"-ref[0-9]+")
NEXT_STEPS: Final[str] = (
    "Next steps of the owner:\n"
    "  1. python -m app.workers.register_detector activate --version {version}\n"
    "  2. stop the worker (Ctrl+C) and start it again\n"
    "  3. GET /api/v1/traffic/current then shows a level marked provisional for a "
    "checkpoint and direction once every confirmed region has a row of the new version in "
    "its newest bucket; buckets that mix versions show no level (mixed_detector_versions); "
    "rows analysed before keep a NULL score."
)


@dataclass(frozen=True, slots=True)
class ReferenceRequest:
    """What to compute (the command-line options of PREF-1)."""

    start_date: date
    end_date: date
    source_version: str | None = None  # None: the active detector version
    new_version: str | None = None  # None: PREF-7
    min_region_rows: int = references.MIN_REGION_ROWS
    min_threshold_buckets: int = references.MIN_THRESHOLD_BUCKETS
    dry_run: bool = False


@dataclass(frozen=True, slots=True)
class ReferenceComputation:
    """The new version, its file and its report, computed but not written."""

    source_version: str
    new_version: str
    version_file: DetectorVersionFile
    report: dict[str, Any]  # the content of <new_version>.references.json
    regions: tuple[RegionReferenceResult, ...]
    thresholds: tuple[ThresholdResult, ...]


class ReferencesRefused(Exception):
    """The command must not run; .message is safe ASCII text."""

    def __init__(self, message: str) -> None:
        safe_message = message.encode("ascii", "replace").decode("ascii")
        super().__init__(safe_message)
        self.message: str = safe_message


# ---------------------------------------------------------------------
# Steps of compute_provisional
# ---------------------------------------------------------------------
def _period(request: ReferenceRequest, today: date) -> tuple[datetime, datetime, int]:
    """[start, end) of the period in UTC and its number of days (PREF-3)."""
    if request.start_date > request.end_date:
        raise ReferencesRefused("the start date is after the end date")
    if request.end_date >= today:
        raise ReferencesRefused("the period must have ended (the end date must be before today)")
    days = (request.end_date - request.start_date).days + 1
    if not MIN_PERIOD_DAYS <= days <= MAX_PERIOD_DAYS:
        raise ReferencesRefused(
            f"the period must have {MIN_PERIOD_DAYS} to {MAX_PERIOD_DAYS} days; it has {days}"
        )
    if request.min_region_rows < 1 or request.min_threshold_buckets < 1:
        raise ReferencesRefused("--min-region-rows and --min-threshold-buckets must be at least 1")
    start = build.local_midnight_utc(request.start_date)
    end = build.local_midnight_utc(request.end_date + timedelta(days=1))
    return start, end, days


def _source(versions: pd.DataFrame, connection: Connection, request: ReferenceRequest) -> Any:
    """The row of the source detector version (PREF-4); ReferencesRefused when there is none."""
    name = request.source_version
    if name is None:
        name = reads.read_active_detector_version(connection)
        if name is None:
            raise ReferencesRefused("there is no active detector version; pass --source-version")
    match = versions.loc[versions["version"] == name]
    if not len(match):
        raise ReferencesRefused("the source version is not a registered detector version")
    return match.iloc[0]


def _new_version_name(
    request: ReferenceRequest, source: str, versions: pd.DataFrame, output_dir: Path
) -> str:
    """--new-version, or <base>-ref<N> with N one above every number in use (PREF-7)."""
    existing = {str(value) for value in versions["version"]}
    if request.new_version is not None:
        if VERSION_PATTERN.fullmatch(request.new_version) is None:
            raise ReferencesRefused(
                "--new-version must be 3 to 64 characters: lower-case letters, digits, '.' and '-'"
            )
        if request.new_version in existing:
            raise ReferencesRefused("--new-version names a detector version that exists already")
        return request.new_version
    base = source
    suffix = _REF_SUFFIX.search(base)
    if suffix is not None and suffix.end() == len(base):
        base = base[: suffix.start()]
    pattern = re.compile(re.escape(base) + r"-ref([0-9]+)")
    numbers = [
        int(found.group(1))
        for found in (pattern.fullmatch(name) for name in existing)
        if found is not None
    ]
    file_pattern = re.compile(re.escape(base) + r"-ref([0-9]+)\.json")
    if output_dir.is_dir():
        for entry in output_dir.iterdir():
            found = file_pattern.fullmatch(entry.name)
            if found is not None:
                numbers.append(int(found.group(1)))
    name = f"{base}-ref{max(numbers, default=0) + 1}"
    if VERSION_PATTERN.fullmatch(name) is None:
        raise ReferencesRefused("the new version name would be too long; pass --new-version")
    return name


def _camera_table(images: pd.DataFrame) -> tuple[list[str], int]:
    """Per camera: frames, frames with a record, pending frames (PREF-5a); and the pending total."""
    lines = ["Frames of the period per camera (frames, with a record, pending):"]
    pending_total = 0
    for camera, part in images.groupby("source_camera_id", sort=True):
        pending = int((part["status"] == "pending").sum())
        pending_total += pending
        lines.append(
            f"  camera {camera}: {len(part)} frames, {int(part['has_record'].sum())} with a "
            f"record, {pending} pending"
        )
    if not len(images):
        lines.append("  no frame in the period")
    return lines, pending_total


def _coverage(
    rows: pd.DataFrame, region_keys: Mapping[int, str], n_buckets: int
) -> tuple[list[dict[str, Any]], list[str]]:
    """Per region: rows, covered buckets, coverage, first and last row, covered days (PREF-5a)."""
    entries: list[dict[str, Any]] = []
    lines = [
        "Rows of the period per region (rows, covered buckets, coverage, first and last "
        "observed_at, covered local days):"
    ]
    for region_id, key in sorted(region_keys.items(), key=lambda item: item[1]):
        part = rows.loc[rows["camera_region_id"] == region_id]
        covered = int(part["bucket_start"].nunique())
        coverage = covered / n_buckets
        first = part["observed_at"].min().to_pydatetime() if len(part) else None
        last = part["observed_at"].max().to_pydatetime() if len(part) else None
        local_days = (
            int(
                pd.to_datetime(part["observed_at"], utc=True)
                .dt.tz_convert(ground_truth.SINGAPORE)
                .dt.strftime("%Y-%m-%d")
                .nunique()
            )
            if len(part)
            else 0
        )
        entries.append(
            {
                "region_key": key,
                "rows_used": int(len(part)),
                "covered_buckets": covered,
                "coverage": coverage,
                "first_observed_at": first,
                "last_observed_at": last,
                "covered_local_days": local_days,
            }
        )
        lines.append(
            f"  region {key}: {len(part)} rows, {covered} of {n_buckets} buckets "
            f"({100.0 * coverage:.1f} %), "
            f"{format_utc(first) if first else '-'} to {format_utc(last) if last else '-'}, "
            f"{local_days} local days"
        )
    return entries, lines


def _version_file(
    *,
    source: Any,
    new_version: str,
    database_name: str,
    scoring_block: Mapping[str, Any],
    request: ReferenceRequest,
    regions: Sequence[RegionReferenceResult],
    thresholds: Sequence[ThresholdResult],
    lowest_coverage: float,
) -> DetectorVersionFile:
    """The new detector version file (PREF-8), validated by its own model."""
    notes = [
        f"Same weights and detection settings as {source['version']}; only "
        "hyperparameters.scoring is new.",
        f"Provisional score references and class thresholds computed from "
        f"{request.start_date.isoformat()} to {request.end_date.isoformat()} (Singapore "
        f"dates) of database {database_name}: used only to display a level; never in a "
        "training dataset or a reported metric (ml_plan sections 3 and 7). Coverage of the "
        f"period's buckets per region: at least {100.0 * lowest_coverage:.1f} %.",
        "Score weights are equal, 1/3 each (ml_plan section 3).",
    ]
    for result in regions:
        if result.n_ref_floored:
            notes.append(
                f"n_ref of {result.region_key} floored at 1 vehicle (95th percentile "
                f"{result.count_p95:g})."
            )
        if result.g_ref_fallback:
            if result.spacing_rows < references.MIN_SPACING_ROWS:
                notes.append(
                    f"g_ref of {result.region_key} set to 1.0: {result.spacing_rows} spacing "
                    f"values, fewer than {references.MIN_SPACING_ROWS}."
                )
            else:
                notes.append(
                    f"g_ref of {result.region_key} set to 1.0: the 95th percentile of its "
                    f"{result.spacing_rows} spacing values is 0."
                )
    for result in thresholds:
        if result.status != "ok":
            notes.append(
                f"No provisional thresholds for {result.location_code} {result.direction}: "
                f"{result.status}; no level is shown there."
            )
    notes.append(
        "Rows analysed before this version is activated keep a NULL score; a level appears "
        "only for buckets whose rows all come from this version."
    )
    data = {
        "format": "detector_version_v1",
        "model_type": "detector",
        "version": new_version,
        "framework": "ultralytics",
        "artifact_path": str(source["artifact_path"]),
        "training_data_source": "real",
        "training_database": database_name,
        "trained_at": None,
        "metrics": dict(source["metrics"] or {}),
        "hyperparameters": {
            "detection": source["detection"],
            "features": source["features"],
            "selection": source["selection"],
            "scoring": dict(scoring_block),
        },
        "notes": notes,
    }
    try:
        return DetectorVersionFile.model_validate(data)
    except ValidationError as error:
        problems = "; ".join(
            (".".join(str(part) for part in item["loc"]) or "file") + ": " + item["msg"]
            for item in error.errors(include_url=False, include_input=False)[:5]
        )
        raise ReferencesRefused("the new version file would not be valid: " + problems) from None


def version_file_bytes(version_file: DetectorVersionFile) -> bytes:
    """The version file as written: the field order of DetectorVersionFile (PREF-10)."""
    data = version_file.model_dump(mode="json")
    data["hyperparameters"] = version_file.hyperparameters.to_json()
    return build.json_bytes(data, sort_keys=False)


def compute_provisional(
    connection: Connection,
    request: ReferenceRequest,
    *,
    settings: Settings,
    today: date,
    database_name: str,
    output_dir: Path,
) -> ReferenceComputation:
    """Compute the new version and its report from the connection's snapshot (PREF-3 to PREF-9).

    Only SELECTs run on the connection; its transaction is never changed.
    ReferencesRefused for every refusal; nothing is written here.
    """
    if settings.database_mode == "demo":
        raise ReferencesRefused(
            "a detector version is never built from synthetic rows (demonstration mode)"
        )
    start, end, days = _period(request, today)
    if days != EXPECTED_PERIOD_DAYS:
        print(f"WARNING: the period has {days} days; ml_plan section 3 asks for four weeks.")
    snapshot = reads.snapshot_time(connection)

    versions = reads.read_detector_version_details(connection)
    source = _source(versions, connection, request)
    source_name = str(source["version"])
    chosen = versions.loc[versions["detection_text"] == source["detection_text"]]
    chosen_ids = [int(value) for value in chosen["id"]]

    regions = reads.read_confirmed_regions(connection)
    if not len(regions):
        raise ReferencesRefused("no confirmed region: confirm the regions of the cameras first")
    pairs, expected, region_keys = build.pairs_and_regions(regions)
    n_buckets = days * dataset_rules.BUCKETS_PER_DAY

    records = reads.read_records(
        connection,
        region_ids=list(region_keys),
        start=start,
        end=end,
        data_cutoff=snapshot,
        synthetic=False,
    )
    rows, excluded, duplicates = aggregate.prepare_rows(
        records, version_ids=chosen_ids, check_frame_size=True
    )

    # PREF-5a (a): no frame of the period may still be pending.
    camera_ids = sorted({int(value) for value in regions["camera_id"]})
    images = reads.read_images(
        connection, start=start, end=end, data_cutoff=snapshot, camera_ids=camera_ids
    )
    camera_lines, pending_total = _camera_table(images)
    if pending_total > 0:
        pending_cameras = [
            f"{camera} {int((part['status'] == 'pending').sum())} pending frames"
            for camera, part in images.groupby("source_camera_id", sort=True)
            if int((part["status"] == "pending").sum()) > 0
        ]
        raise ReferencesRefused(
            "detection of the period is not finished: "
            + ", ".join(pending_cameras)
            + "\n"
            + "\n".join(camera_lines)
        )
    # PREF-5a (b): every region must cover enough of the period's buckets.
    coverage_entries, coverage_lines = _coverage(rows, region_keys, n_buckets)
    low_regions = [
        entry for entry in coverage_entries if entry["coverage"] < references.MIN_PERIOD_COVERAGE
    ]
    if low_regions:
        reasons = [
            f"region {entry['region_key']} covers {100.0 * entry['coverage']:.1f} % of the "
            f"period's buckets; at least {100.0 * references.MIN_PERIOD_COVERAGE:.0f} % are "
            "needed"
            for entry in low_regions
        ]
        raise ReferencesRefused(
            "\n".join(reasons) + "\n" + "\n".join(camera_lines + coverage_lines)
        )

    # PREF-5 references of every confirmed region over the whole period.
    region_references, reference_table = build.compute_references(
        rows,
        region_keys,
        window_start=start,
        window_end=end,
        min_region_rows=request.min_region_rows,
    )
    if not region_references:
        raise ReferencesRefused(
            "too little data: run again after the back-fill and the detection of those "
            "frames\n" + "\n".join(reference_table)
        )

    # PREF-6 thresholds from the complete buckets of the period (the API's rule).
    scored = rows.assign(score=aggregate.region_scores(rows, region_references))
    combined = aggregate.combine_buckets(scored, expected)
    thresholds: list[ThresholdResult] = []
    for code, direction in pairs:
        part = combined.loc[
            (combined["location_code"] == code)
            & (combined["direction"] == direction)
            & combined["complete"]
        ]
        thresholds.append(
            references.class_thresholds(
                code,
                direction,
                part["congestion_score"].to_numpy(dtype=np.float64),
                min_buckets=request.min_threshold_buckets,
            )
        )

    # PREF-7, PREF-8, PREF-9.
    new_version = _new_version_name(request, source_name, versions, output_dir)
    region_results = tuple(sorted(region_references.values(), key=lambda item: item.region_key))
    block = references.scoring_block(region_results, thresholds, period_start=start, period_end=end)
    lowest = min(entry["coverage"] for entry in coverage_entries)
    version_file = _version_file(
        source=source,
        new_version=new_version,
        database_name=database_name,
        scoring_block=block,
        request=request,
        regions=region_results,
        thresholds=thresholds,
        lowest_coverage=lowest,
    )
    existing_file = output_dir / f"{new_version}.json"
    if existing_file.exists() and existing_file.read_bytes() != version_file_bytes(version_file):
        raise ReferencesRefused(
            "a version file of that name exists with other content; choose another --new-version"
        )

    coverage_by_key = {entry["region_key"]: entry for entry in coverage_entries}
    report = {
        "format": REPORT_FORMAT,
        "version": new_version,
        "source_version": source_name,
        "database_name": database_name,
        "period": {
            "start_date": request.start_date.isoformat(),
            "end_date": request.end_date.isoformat(),
            "start": start,
            "end": end,
            "days": days,
        },
        "detector_versions_used": [
            {"id": int(row.id), "version": str(row.version)}
            for row in chosen.itertuples(index=False)
        ],
        "rows_read": int(len(records)),
        "excluded": excluded,
        "duplicates_dropped": duplicates,
        "rows_used": int(len(rows)),
        "regions": [
            asdict(result)
            | {
                name: coverage_by_key[result.region_key][name]
                for name in (
                    "covered_buckets",
                    "coverage",
                    "first_observed_at",
                    "last_observed_at",
                    "covered_local_days",
                )
            }
            for result in region_results
        ],
        "pairs": [asdict(result) for result in thresholds],
        "constants": {
            "MIN_REGION_ROWS_USED": request.min_region_rows,
            "MIN_SPACING_ROWS": references.MIN_SPACING_ROWS,
            "MIN_THRESHOLD_BUCKETS_USED": request.min_threshold_buckets,
            "MIN_PERIOD_COVERAGE": references.MIN_PERIOD_COVERAGE,
            "N_REF_FLOOR": references.N_REF_FLOOR,
            "G_REF_FALLBACK": references.G_REF_FALLBACK,
            "REFERENCE_PERCENTILE": references.REFERENCE_PERCENTILE,
            "THRESHOLD_PERCENTILES": list(references.THRESHOLD_PERCENTILES),
            "PERCENTILE_METHOD": references.PERCENTILE_METHOD,
            "WEIGHTS": dict(references.EQUAL_WEIGHTS_JSON),
            "BUCKET_SECONDS": dataset_rules.BUCKET_SECONDS,
        },
        "note": (
            "Provisional values: used only to display a level; never in a training dataset "
            "or a reported metric (ml_plan sections 3 and 7)."
        ),
        "command_line": [],
    }

    for line in camera_lines + coverage_lines + _result_lines(region_results, thresholds):
        print(line)
    print(f"New detector version: {new_version} (source {source_name})")
    return ReferenceComputation(
        source_version=source_name,
        new_version=new_version,
        version_file=version_file,
        report=report,
        regions=region_results,
        thresholds=tuple(thresholds),
    )


def _result_lines(
    regions: Sequence[RegionReferenceResult], thresholds: Sequence[ThresholdResult]
) -> list[str]:
    """The printed references and thresholds (PREF-12)."""
    lines = [
        "References per region (rows, spacing rows, count p95, n_ref, spacing p95, g_ref, "
        "n_ref floored, g_ref fallback):"
    ]
    for result in regions:
        spacing = "-" if result.spacing_p95 is None else f"{result.spacing_p95:.6g}"
        lines.append(
            f"  {result.region_key}: {result.rows}, {result.spacing_rows}, "
            f"{result.count_p95:.6g}, {result.n_ref:.6g}, {spacing}, {result.g_ref:.6g}, "
            f"{'yes' if result.n_ref_floored else 'no'}, "
            f"{'yes' if result.g_ref_fallback else 'no'}"
        )
    lines.append("Class thresholds per pair (complete buckets, p50, p80, p95, status):")
    for result in thresholds:
        values = (
            ", ".join(f"{value:.4f}" for value in result.percentiles)
            if result.percentiles is not None
            else "-, -, -"
        )
        lines.append(
            f"  {result.location_code} {result.direction}: {result.buckets}, {values}, "
            f"{result.status}"
        )
    return lines


# ---------------------------------------------------------------------
# Writing and registering (PREF-10)
# ---------------------------------------------------------------------
def write_and_register(
    computation: ReferenceComputation,
    *,
    session_factory: SessionFactory,
    settings: Settings,
    output_dir: Path,
) -> RegisterResult:
    """Write the version file and its report atomically, then register the version (PREF-10).

    An existing identical version file is kept. When the registration is
    refused, the files written in THIS run are removed again. The version is
    never activated (PREF-11).
    """
    version_path = output_dir / f"{computation.new_version}.json"
    report_path = output_dir / f"{computation.new_version}.references.json"
    version_data = version_file_bytes(computation.version_file)
    report_data = build.json_bytes(computation.report)
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    if version_path.exists():
        if version_path.read_bytes() != version_data:
            return RegisterResult(
                outcome="refused",
                version_id=None,
                message="a version file of that name exists with other content",
            )
    else:
        build.write_bytes_atomically(version_path, version_data)
        written.append(version_path)
    if not report_path.exists():
        build.write_bytes_atomically(report_path, report_data)
        written.append(report_path)
    elif report_path.read_bytes() != report_data:
        build.write_bytes_atomically(report_path, report_data)

    try:
        result = register_detector.register_detector(
            session_factory,
            computation.version_file,
            model_root=settings.model_path,
            database_mode=settings.database_mode,
        )
    except BaseException:
        # A database error or Ctrl+C during the registration: the version was
        # not registered, so the files of this run must not stay behind.
        _remove_written(written)
        raise
    if result.outcome == "refused":
        _remove_written(written)
    return result


def _remove_written(written: Sequence[Path]) -> None:
    """Remove the files written in this run; print a warning for a file that stays."""
    for path in written:
        try:
            path.unlink()
        except OSError:
            print(f"WARNING: {path.name} could not be removed; delete it by hand")


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The options of PREF-1."""
    parser = argparse.ArgumentParser(
        prog="python -m app.dataset.provisional_references",
        description=(
            "Compute PROVISIONAL score references and class thresholds from a period of real "
            "rows and register them as a NEW detector version (not active)."
        ),
    )
    parser.add_argument("--start-date", required=True, help="first Singapore day, YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="last Singapore day, YYYY-MM-DD")
    parser.add_argument(
        "--source-version", default=None, help="detector version to copy (default: the active)"
    )
    parser.add_argument(
        "--new-version", default=None, help="name of the new version (default: <base>-ref<N>)"
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help=(
            "folder of the version file (default ml/computer_vision/detector_versions; "
            "required with APP_ENV=test)"
        ),
    )
    parser.add_argument("--min-region-rows", type=int, default=references.MIN_REGION_ROWS)
    parser.add_argument(
        "--min-threshold-buckets", type=int, default=references.MIN_THRESHOLD_BUCKETS
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="compute and print; write and register nothing"
    )
    return parser


def _refuse(message: str) -> int:
    """Print a refusal on stderr and return exit code 2."""
    return report_refusal(StartupRefused(message))


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point of the command; returns the exit code (PREF-2)."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        args = build_parser().parse_args(arguments)
    except SystemExit as stop:  # argparse: --help (0) or a bad option (2)
        return int(stop.code) if isinstance(stop.code, int) else EXIT_REFUSED
    try:
        request = ReferenceRequest(
            start_date=date.fromisoformat(args.start_date),
            end_date=date.fromisoformat(args.end_date),
            source_version=args.source_version,
            new_version=args.new_version,
            min_region_rows=args.min_region_rows,
            min_threshold_buckets=args.min_threshold_buckets,
            dry_run=bool(args.dry_run),
        )
    except ValueError:
        return _refuse("--start-date and --end-date must be dates YYYY-MM-DD")

    try:
        context = prepare_ml_command(COMMAND_NAME, needs_database=True)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        return EXIT_ERROR
    settings = context.settings
    if context.session_factory is None or context.database_name is None:
        return _refuse("the database is not available")
    if args.output_dir is None:
        if settings.database_mode == "test":
            return _refuse(
                "APP_ENV=test needs --output-dir with a folder outside the project folder ml"
            )
        folder = DEFAULT_OUTPUT_DIR
    else:
        folder = Path(args.output_dir)
    try:
        output_dir = check_ml_output_folder(
            settings, folder, option="--output-dir", synthetic_output=False
        )
    except StartupRefused as refusal:
        return report_refusal(refusal)

    today = ground_truth.singapore_date(datetime.now(UTC))
    try:
        with snapshot_connection(settings) as connection:
            computation = compute_provisional(
                connection,
                request,
                settings=settings,
                today=today,
                database_name=context.database_name,
                output_dir=output_dir,
            )
        computation = replace(
            computation,
            report=computation.report | {"command_line": build.safe_arguments(arguments)},
        )
        if request.dry_run:
            print("Dry run: no file was written and nothing was registered.")
            return EXIT_OK
        result = write_and_register(
            computation,
            session_factory=context.session_factory,
            settings=settings,
            output_dir=output_dir,
        )
    except ReferencesRefused as refusal:
        return _refuse(refusal.message)
    except OperationalError:
        print("the database did not answer; is it running?", file=sys.stderr)
        return EXIT_DATABASE_UNREACHABLE
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("%s failed: %s", COMMAND_NAME, describe_exception(exc))
        print(f"the command failed: {describe_exception(exc)}", file=sys.stderr)
        return EXIT_ERROR

    if result.outcome == "refused":
        return _refuse(result.message)
    print(result.message)
    print(NEXT_STEPS.format(version=computation.new_version))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
