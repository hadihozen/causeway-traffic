"""Tests of the dataset loader and its checks (Phase 7 contract section 5, P7T-01 to P7T-07).

Every dataset folder is MADE UP by forecast_fixtures.write_madeup_dataset under
tmp_path (test mode, database causeway_traffic_test); a test that edits a file
re-signs the manifest with resign_madeup_dataset so the check it is about is
reached. Nothing here is a project result and no database is used.
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from app.dataset.build import BUCKET_COLUMNS, json_bytes
from app.forecasting import dataset as dataset_module
from app.forecasting.dataset import DatasetRefused, LoadedDataset
from app.ml import dataset_rules
from tests.forecast_fixtures import (
    MADEUP_DETECTOR_VERSION,
    MADEUP_PAIRS,
    make_demo_forecast_settings,
    make_forecast_settings,
    resign_madeup_dataset,
    write_madeup_dataset,
)

N_BUCKETS = 8 * 288  # MADEUP_DAYS x 288
TEXT_COLUMNS = {
    "bucket_start",
    "location_code",
    "direction",
    "split",
    "congestion_class",
    "local_date",
    "weather_valid_at",
    "weather_available_at",
}


def load(folder: Path, *, include_test_block: bool = False, settings: Any = None) -> LoadedDataset:
    """load_dataset with test-mode settings unless others are given."""
    return dataset_module.load_dataset(
        folder,
        settings=settings if settings is not None else make_forecast_settings(),
        include_test_block=include_test_block,
    )


def edit_json(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    """Change a JSON file of a made-up dataset in place."""
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    path.write_bytes(json_bytes(document))


def refused(folder: Path, **kwargs: Any) -> str:
    """The message of the DatasetRefused raised by the loader."""
    with pytest.raises(DatasetRefused) as caught:
        load(folder, **kwargs)
    return str(caught.value)


def test_p7t_01_a_madeup_dataset_loads(tmp_path: Path) -> None:
    """P7T-01: pairs, modelled pairs, blocks, detector versions, test block (DS-1, DS-9)."""
    folder = write_madeup_dataset(tmp_path)
    # DS-1: files other than manifest.json and the five READ_FILES are never opened.
    for name in ("data_quality.json", "label_report.csv", "littles_law_report.json", "summary.txt"):
        (folder / name).write_bytes(b"\xff not a file the loader may read {")
    manifest_bytes = (folder / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)

    # Rule (contract DS-1, DS-9): exactly manifest.json and the five READ_FILES are read.
    loaded = load(folder)

    assert loaded.name == "madeup_p7"
    assert loaded.pairs == MADEUP_PAIRS
    assert loaded.modelled_pairs == MADEUP_PAIRS
    assert loaded.skipped_pairs == ()
    assert loaded.blocks == dataset_rules.split_blocks(N_BUCKETS)
    assert loaded.detector_versions == (MADEUP_DETECTOR_VERSION,)
    assert loaded.detection is not None
    assert dict(loaded.detection) == manifest["detection_configuration"]["detection"]
    test_item = [item for item in manifest["split"] if item["name"] == "test"][0]
    assert loaded.test_block == (test_item["first_bucket"], test_item["last_bucket"])
    assert loaded.manifest_sha256 == hashlib.sha256(manifest_bytes).hexdigest()
    assert (loaded.data_source, loaded.database_mode) == ("real", "test")
    assert loaded.database_name == "causeway_traffic_test"
    assert set(loaded.file_bytes) == {"references.json", "class_thresholds.json", "scaler.json"}
    assert loaded.file_bytes["scaler.json"] == (folder / "scaler.json").read_bytes()
    assert dataset_module.READ_FILES == (
        "buckets.csv",
        "labels.csv",
        "references.json",
        "class_thresholds.json",
        "scaler.json",
    )


def _manifest_change(key: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def change(document: dict[str, Any]) -> None:
        document[key] = value

    return change


def _constants_change(document: dict[str, Any]) -> None:
    document["constants"]["LOOKBACK_STEPS"] = 12


def _split_change(document: dict[str, Any]) -> None:
    document["split"][0]["buckets"] += 1
    document["split"][2]["buckets"] -= 1


@pytest.mark.parametrize(
    ("case", "change"),
    [
        ("wrong format", _manifest_change("format", "causeway_dataset_v0")),
        ("audit only", _manifest_change("audit_only", True)),
        ("synthetic outside demo", _manifest_change("data_source", "synthetic")),
        ("built in another mode", _manifest_change("database_mode", "real")),
        ("name unlike the folder", _manifest_change("name", "madeup_p7_other")),
        ("changed constants", _constants_change),
        ("split count unlike split_blocks", _split_change),
    ],
)
def test_p7t_02_manifest_refusals(
    tmp_path: Path, case: str, change: Callable[[dict[str, Any]], None]
) -> None:
    """P7T-02: each DS-2 manifest check refuses with a "DS-2: " message (DS-0, DS-2)."""
    folder = write_madeup_dataset(tmp_path)
    edit_json(folder / "manifest.json", change)

    # Rule (contract DS-2): every manifest check is a DatasetRefused, nothing written.
    message = refused(folder)

    assert message.startswith("DS-2: "), case


def test_p7t_02_a_changed_byte_in_buckets_csv_is_refused_by_the_sha256(tmp_path: Path) -> None:
    """P7T-02: one changed byte in buckets.csv fails the sha256 check (DS-2)."""
    folder = write_madeup_dataset(tmp_path)
    data = bytearray((folder / "buckets.csv").read_bytes())
    position = data.rindex(b"0.6")  # a made-up detection confidence near the end
    data[position + 2] = ord("7")
    (folder / "buckets.csv").write_bytes(bytes(data))

    # Rule (contract DS-2): the sha256 of every READ_FILES file equals the manifest's.
    message = refused(folder)

    assert message.startswith("DS-2: ")
    assert "sha256" in message and "buckets.csv" in message
    assert "0.7" not in message  # no value is quoted (DS-0)


def test_p7t_02_mode_unlike_the_settings_is_refused(tmp_path: Path) -> None:
    """P7T-02: a test-mode dataset loaded with real-mode settings is refused (DS-2)."""
    folder = write_madeup_dataset(tmp_path)
    real_settings = make_forecast_settings().model_copy(update={"app_env": "development"})
    assert real_settings.database_mode == "real"

    # Rule (contract DS-2): database_mode == settings.database_mode.
    message = refused(folder, settings=real_settings)

    assert message.startswith("DS-2: ")


@pytest.mark.parametrize(
    ("file_name", "key", "value", "rule"),
    [
        ("scaler.json", "fitted_on", "validation", "DS-3: "),
        ("scaler.json", "ddof", 1, "DS-3: "),
        ("class_thresholds.json", "computed_on", "validation", "DS-4: "),
        ("class_thresholds.json", "method", "nearest", "DS-4: "),
    ],
)
def test_p7t_03_scaler_and_threshold_refusals(
    tmp_path: Path, file_name: str, key: str, value: Any, rule: str
) -> None:
    """P7T-03: scaler.json and class_thresholds.json checks (DS-3, DS-4)."""
    folder = write_madeup_dataset(tmp_path)
    edit_json(folder / file_name, _manifest_change(key, value))
    resign_madeup_dataset(folder)

    # Rule (contract DS-3, DS-4): fitted on and computed on the training block only.
    message = refused(folder)

    assert message.startswith(rule)


def test_p7t_03_a_scaler_feature_with_std_zero_is_refused(tmp_path: Path) -> None:
    """P7T-03: a scaled feature without a finite std > 0 is refused (DS-3)."""
    folder = write_madeup_dataset(tmp_path)

    def change(document: dict[str, Any]) -> None:
        document["features"]["congestion_score"]["std"] = 0.0
        if "congestion_score" in document["empty_features"]:
            document["empty_features"].remove("congestion_score")

    edit_json(folder / "scaler.json", change)
    resign_madeup_dataset(folder)

    # Rule (contract DS-3): each feature has transform, mean, std, rows; std > 0.
    assert refused(folder).startswith("DS-3: ")


def test_p7t_03_a_pair_without_thresholds_is_skipped(tmp_path: Path) -> None:
    """P7T-03: duplicate_thresholds -> skipped and listed; never trained (DS-4)."""
    folder = write_madeup_dataset(
        tmp_path, thresholds_status={("TUAS", "MY_TO_SG"): "duplicate_thresholds"}
    )

    # Rule (contract DS-4): a pair with another status than "ok" is SKIPPED.
    loaded = load(folder)

    assert loaded.pairs == MADEUP_PAIRS
    assert loaded.modelled_pairs == (("WOODLANDS", "SG_TO_MY"),)
    assert loaded.skipped_pairs == (("TUAS", "MY_TO_SG", "duplicate_thresholds"),)


def test_p7t_03_no_ok_pair_is_refused(tmp_path: Path) -> None:
    """P7T-03: no pair with status "ok" -> refused (DS-4)."""
    folder = write_madeup_dataset(
        tmp_path,
        thresholds_status={
            ("WOODLANDS", "SG_TO_MY"): "duplicate_thresholds",
            ("TUAS", "MY_TO_SG"): "too_few_buckets",
        },
    )

    # Rule (contract DS-4): "no checkpoint and direction has class thresholds".
    message = refused(folder)

    assert message == "DS-4: no checkpoint and direction has class thresholds"


def test_p7t_04_a_synthetic_dataset_loads_in_demo_mode(tmp_path: Path) -> None:
    """P7T-04: a synthetic dataset loads with demo-mode settings (DS-5)."""
    folder = write_madeup_dataset(tmp_path, data_source="synthetic", database_mode="demo")
    demo = make_demo_forecast_settings()
    assert demo.database_mode == "demo"

    # Rule (contract DS-5): in demo mode every JSON read carries data_source synthetic.
    loaded = load(folder, settings=demo)

    assert loaded.data_source == "synthetic"
    assert loaded.database_mode == "demo"
    assert loaded.detection is None
    # The same folder is refused in test mode (DS-2: synthetic belongs to demo only).
    assert refused(folder).startswith("DS-2: ")


def test_p7t_04_a_json_without_the_synthetic_mark_is_refused_in_demo_mode(tmp_path: Path) -> None:
    """P7T-04: scaler.json without data_source synthetic in demo mode -> "DS-5: " (DS-5)."""
    folder = write_madeup_dataset(tmp_path, data_source="synthetic", database_mode="demo")

    def change(document: dict[str, Any]) -> None:
        document.pop("data_source")

    edit_json(folder / "scaler.json", change)
    resign_madeup_dataset(folder)

    # Rule (contract DS-5): the marks are required in demo mode.
    message = refused(folder, settings=make_demo_forecast_settings())

    assert message.startswith("DS-5: ")


def test_p7t_04_a_synthetic_mark_outside_demo_mode_is_refused(tmp_path: Path) -> None:
    """P7T-04: a test-mode references.json saying synthetic is refused (DS-5)."""
    folder = write_madeup_dataset(tmp_path)
    edit_json(folder / "references.json", _manifest_change("data_source", "synthetic"))
    resign_madeup_dataset(folder)

    # Rule (contract DS-5): in real and test mode no JSON says synthetic.
    assert refused(folder).startswith("DS-5: ")


def test_p7t_05_every_numeric_column_is_float64_even_when_a_masked_run_empties_it(
    tmp_path: Path,
) -> None:
    """P7T-05: the DS-6 dtype map: text columns str, every other column float64 (DS-6)."""
    folder = write_madeup_dataset(tmp_path, masked=((0, 50, 6), (1, 700, 3)), weather=False)

    # Rule (contract DS-6): read_csv with dtype=BUCKET_DTYPES, keep_default_na=False.
    loaded = load(folder, include_test_block=True)

    assert tuple(loaded.buckets.columns) == BUCKET_COLUMNS
    assert len(BUCKET_COLUMNS) == 61
    for name in BUCKET_COLUMNS:
        dtype = loaded.buckets[name].dtype
        if name in TEXT_COLUMNS:
            assert pd.api.types.is_string_dtype(dtype), name
        else:
            assert dtype == np.float64, name
    assert loaded.buckets["temperature_c"].isna().all()  # weather=False: all empty
    assert dataset_module.BUCKET_DTYPES["car_count"] == "float64"
    assert dataset_module.BUCKET_DTYPES["split"] == "str"


def test_p7t_05_a_wrong_header_is_refused_with_ds6(tmp_path: Path) -> None:
    """P7T-05: a renamed bucket column -> "DS-6: " after re-signing (DS-0, DS-6)."""
    folder = write_madeup_dataset(tmp_path)
    path = folder / "buckets.csv"
    text = path.read_bytes()
    header, rest = text.split(b"\n", 1)
    path.write_bytes(header.replace(b"car_count", b"cars_count", 1) + b"\n" + rest)
    resign_madeup_dataset(folder)

    # Rule (contract DS-6): the header must equal BUCKET_COLUMNS exactly.
    message = refused(folder)

    assert message.startswith("DS-6: ")


def test_p7t_06_the_test_block_is_removed_unless_asked_for(tmp_path: Path) -> None:
    """P7T-06: include_test_block=False leaves no test row or label; True keeps them (DS-8)."""
    folder = write_madeup_dataset(tmp_path, labels_per_block=4)
    test_buckets = dataset_rules.split_blocks(N_BUCKETS)[6]
    per_pair = test_buckets.stop_index - test_buckets.start_index

    # Rule (contract DS-8): the test rows and labels are removed BEFORE returning.
    without = load(folder, include_test_block=False)
    with_test = load(folder, include_test_block=True)

    assert (without.buckets["split"] == "test").sum() == 0
    assert (without.labels["split"] == "test").sum() == 0
    assert len(without.buckets) == 2 * (N_BUCKETS - per_pair)
    assert (with_test.buckets["split"] == "test").sum() == 2 * per_pair
    assert (with_test.labels["split"] == "test").sum() == 2 * 4
    assert without.manifest_sha256 == with_test.manifest_sha256
    assert without.test_block == with_test.test_block  # metadata only, not the rows
    pair_rows = dataset_module.pair_table(without, MADEUP_PAIRS[0])
    assert pair_rows["split"].iloc[-1] == "gap"  # the timeline ends at the last gap bucket


def test_p7t_07_masked_rows_keep_their_empty_cells(tmp_path: Path) -> None:
    """P7T-07: a masked run keeps empty camera cells and class; nothing is filled (DS-7)."""
    folder = write_madeup_dataset(tmp_path, masked=((0, 300, 5),))

    # Rule (contract DS-7): NOTHING is filled, interpolated or carried forward.
    loaded = load(folder)

    table = dataset_module.pair_table(loaded, MADEUP_PAIRS[0])
    masked = table.iloc[300:305]
    assert (masked["is_missing"] == 1.0).all()
    for name in dataset_module.CAMERA_VALUE_COLUMNS:
        assert masked[name].isna().all(), name
    assert masked["congestion_class"].isna().all()
    neighbour = table.iloc[305]
    assert neighbour["is_missing"] == 0.0
    assert np.isfinite(neighbour["congestion_score"])
    assert isinstance(neighbour["congestion_class"], str)
    other_pair = dataset_module.pair_table(loaded, MADEUP_PAIRS[1])
    assert (other_pair["is_missing"] == 0.0).all()
