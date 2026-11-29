"""Tests of the local labelling page (contract section 10, LBL-1 to LBL-12).

No database: the regions come from a made-up regions provider. The one
exception is the last test (mark "db"), which checks the real provider,
database_regions_provider, on the TEST database. The label pool
lives in tmp_path. Its one picture is the real frame
tests/fixtures/external/sample_frame.jpg (camera 4713, read only); its sidecar
is written by the test (made-up values). The manifest folder is a tmp_path
folder.

Client rule (contract section 15.5): Starlette's TestClient sends
"Host: testserver", which LBL-6 refuses. Every test therefore talks to the app
only through labelling_client(), which uses base_url http://127.0.0.1:<port>.
The Host check is never loosened for tests.

Every label in this file is MADE-UP test input. Nothing here is a label of the
selection or evaluation set, and nothing is written outside tmp_path.
"""

import hashlib
import io
import json
import logging
import math
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.cvtools import labelling
from app.cvtools.labelling import LabelRegion
from app.workers.startup import CommandContext

# ---------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------
BACKEND_DIR: Path = Path(__file__).resolve().parents[1]
SAMPLE_FRAME: Path = Path(__file__).parent / "fixtures" / "external" / "sample_frame.jpg"

# Made-up port of the labelling app in these tests (contract section 15.5).
MADEUP_PORT: int = 8799
# Made-up clock of the app: every saved_at is this time.
MADEUP_NOW: datetime = datetime(2026, 11, 15, 3, 0, 0, tzinfo=UTC)
TEST_DATABASE: str = "causeway_traffic_test"

# The pool entry of the real frame (camera 4713). Its name follows POOL-4.
ENTRY: str = "4713_20261115_01"
# A second and a third entry with the same real picture, for list and
# progress tests (made-up sidecars).
ENTRY_B: str = "4713_20261115_02"
ENTRY_C: str = "4713_20261115_03"
# A name that fullmatches the entry pattern but has no pool entry.
NO_ENTRY: str = "4713_20261116_05"

# Made-up confirmed region (made-up test input): the middle square of the frame.
MADEUP_REGION: LabelRegion = LabelRegion(
    key="4713/madeup_square",
    camera_region_id=101,
    name="madeup_square",
    location_code="TUAS",
    direction="SG_TO_MY",
    polygon=((0.25, 0.25), (0.75, 0.25), (0.75, 0.75), (0.25, 0.75)),
    lane_axis=((0.5, 0.25), (0.5, 0.75)),
)

# Made-up boxes (made-up test input), normalised x1, y1, x2, y2. Their
# bottom-centres lie inside MADEUP_REGION at 1920 x 1080.
MADEUP_BOX_CAR: dict[str, Any] = {"c": 2, "b": [0.4, 0.4, 0.5, 0.6]}
MADEUP_BOX_MOTORCYCLE: dict[str, Any] = {"c": 3, "b": [0.30, 0.30, 0.35, 0.40]}
MADEUP_BOX_BUS: dict[str, Any] = {"c": 5, "b": [0.55, 0.30, 0.65, 0.45]}
MADEUP_BOX_TRUCK: dict[str, Any] = {"c": 7, "b": [0.60, 0.50, 0.70, 0.70]}
# Bottom-centre (0.075 * 1920, 0.1 * 1080) lies outside the region.
MADEUP_BOX_OUTSIDE: dict[str, Any] = {"c": 2, "b": [0.05, 0.05, 0.10, 0.10]}

# The YOLO lines of the four boxes, typed from LBL-7: "c cx cy w h", 6 decimals.
EXPECTED_YOLO_LINES: list[str] = [
    "2 0.450000 0.500000 0.100000 0.200000",
    "3 0.325000 0.350000 0.050000 0.100000",
    "5 0.600000 0.375000 0.100000 0.150000",
    "7 0.650000 0.600000 0.100000 0.200000",
]

# Every key of the label JSON (LBL-7).
LABEL_KEYS: set[str] = {
    "format",
    "name",
    "camera",
    "image_sha256",
    "width",
    "height",
    "regions",
    "boxes",
    "congestion_by_eye",
    "weather_by_eye",
    "status",
    "labelled_by",
    "saved_at",
    "label_page_version",
}
CONTENT_SECURITY_POLICY: str = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
)

# A made-up absolute path. Built from parts so that the source line that
# raises it (which a stack trace prints) does not contain the text itself.
MADEUP_SECRET_PATH: str = "C:/Users/" + "madeup" + "/secret/x"
MADEUP_SECRET_FRAGMENT: str = "madeup" + "/secret"
# Settings come from the shared fixture make_cv_settings (cv_fixtures, TST5-6):
# no .env file, test mode, every folder in tmp_path, the session Ultralytics folder.


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def labelling_client(app: FastAPI) -> TestClient:
    """The only way these tests talk to the app: Host 127.0.0.1:<MADEUP_PORT>."""
    return TestClient(app, base_url=f"http://127.0.0.1:{MADEUP_PORT}")


def frame_bytes() -> bytes:
    """The real frame of camera 4713, byte for byte."""
    return SAMPLE_FRAME.read_bytes()


def write_entry(
    pool: Path,
    name: str,
    *,
    daylight: str = "night",
    weather: str = "unknown",
    local_hour: int = 1,
) -> Path:
    """Write one complete pool entry: the real picture and a made-up sidecar (POOL-8)."""
    data = frame_bytes()
    camera = name.split("_", 1)[0]
    folder = pool / "images" / camera
    folder.mkdir(parents=True, exist_ok=True)
    image = folder / f"{name}.jpg"
    image.write_bytes(data)
    sidecar = {
        "format": "label_pool_v1",
        "name": name,
        "image_id": 1,
        "camera": camera,
        "captured_at": "2026-11-14T17:16:08+00:00",
        "local_date": "2026-11-15",
        "local_hour": local_hour,
        "daylight": daylight,
        "weather": weather,
        "weather_valid_at": None,
        "rainfall_mm": None,
        "precipitation_mm": None,
        "content_md5": hashlib.md5(data).hexdigest(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "width": 1920,
        "height": 1080,
        "bytes": len(data),
        "database": TEST_DATABASE,
        "storage_key": f"{camera}/2026/11/14/{camera}_madeup.jpg",
        "copied_by": "test writer (made-up sidecar)",
        "copied_at": "2026-11-15T00:00:00+00:00",
    }
    (folder / f"{name}.json").write_text(json.dumps(sidecar, indent=2), encoding="utf-8")
    return image


class MadeupRegionsProvider:
    """A RegionsProvider with made-up confirmed regions per camera; records its calls."""

    def __init__(self, regions: dict[str, list[LabelRegion]]) -> None:
        self.regions = regions
        self.calls: list[str] = []

    def __call__(self, camera: str) -> list[LabelRegion]:
        self.calls.append(camera)
        return list(self.regions.get(camera, []))


def make_app(
    pool: Path,
    manifest_dir: Path,
    *,
    regions: dict[str, list[LabelRegion]] | None = None,
    mode: str = "label",
) -> FastAPI:
    """The labelling app on the made-up port with a made-up regions provider."""
    provider = MadeupRegionsProvider({"4713": [MADEUP_REGION]} if regions is None else regions)
    return labelling.create_labelling_app(
        pool_root=pool,
        regions_provider=provider,
        labeller="madeup-tester",
        port=MADEUP_PORT,
        manifest_dir=manifest_dir,
        mode=mode,  # type: ignore[arg-type]
        now=lambda: MADEUP_NOW,
    )


def label_body(
    boxes: list[dict[str, Any]],
    *,
    status: str = "in_progress",
    queue: dict[str, bool | None] | None = None,
    congestion: str | None = None,
    weather: str | None = None,
) -> dict[str, Any]:
    """A made-up PUT body (LBL-7)."""
    return {
        "boxes": boxes,
        "queue_reaches_upstream_edge": {} if queue is None else queue,
        "congestion_by_eye": congestion,
        "weather_by_eye": weather,
        "status": status,
    }


def done_body(boxes: list[dict[str, Any]]) -> dict[str, Any]:
    """A made-up complete 'done' body for MADEUP_REGION."""
    return label_body(
        boxes,
        status="done",
        queue={MADEUP_REGION.key: True},
        congestion="low",
        weather="dry",
    )


def files_below(folder: Path) -> dict[str, bytes]:
    """Every file below folder with its bytes (relative names, forward slashes)."""
    if not folder.exists():
        return {}
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def all_keys(value: Any) -> Iterator[str]:
    """Every dictionary key anywhere inside a JSON value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from all_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from all_keys(item)


def assert_error(response: Any, status: int, code: str) -> None:
    """The response is the project's one error shape with this status and code."""
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == code


# ---------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------
@pytest.fixture
def pool_dir(tmp_path: Path) -> Path:
    """An empty label pool folder in tmp_path."""
    folder = tmp_path / "pool"
    folder.mkdir()
    return folder


@pytest.fixture
def manifest_dir(tmp_path: Path) -> Path:
    """An empty manifest folder in tmp_path."""
    folder = tmp_path / "manifests"
    folder.mkdir()
    return folder


@pytest.fixture
def entry_pool(pool_dir: Path) -> Path:
    """The pool with the one real-frame entry ENTRY."""
    write_entry(pool_dir, ENTRY)
    return pool_dir


# ---------------------------------------------------------------------
# LBL-6: path safety
# ---------------------------------------------------------------------
HOSTILE_NAMES: list[str] = [
    "../secret",
    "..\\secret",
    "C:x",
    "\\\\server\\share",
    "2701_20261115_11.",
    "2701_20261115_11::$DATA",
    "2701_20261115_11 ",
    "2701_20261115_11\n",
    "CON",
    "2701_20261115_1",
    "a" * 200,
]


@pytest.mark.parametrize("hostile", HOSTILE_NAMES)
def test_entry_files_refuses_every_hostile_name_and_touches_no_file(
    pool_dir: Path, hostile: str
) -> None:
    """LBL-6: entry_files raises NotFoundError for every hostile name, creating nothing."""
    before = files_below(pool_dir.parent)
    # Rule (contract LBL-6): the name must fullmatch ENTRY_NAME_PATTERN before any path is built.
    with pytest.raises(NotFoundError):
        labelling.entry_files(pool_dir, hostile)
    assert files_below(pool_dir.parent) == before
    assert list(pool_dir.iterdir()) == []


def test_entry_files_gives_four_paths_inside_the_pool_for_a_valid_name(pool_dir: Path) -> None:
    """LBL-6: a valid name gives (image, sidecar, label txt, label json) inside the pool."""
    # Rule (contract LBL-6): the four paths are built from the matched groups only.
    image, sidecar, text, label = labelling.entry_files(pool_dir, "2701_20261115_11")
    root = pool_dir.resolve()
    assert image == root / "images" / "2701" / "2701_20261115_11.jpg"
    assert sidecar == root / "images" / "2701" / "2701_20261115_11.json"
    assert text == root / "labels" / "2701_20261115_11.txt"
    assert label == root / "labels" / "2701_20261115_11.json"
    assert not image.exists() and not text.exists()


@pytest.mark.parametrize(
    "hostile",
    ["2701_20261115_11.", "2701_20261115_11::$DATA", "CON", "a" * 200],
)
def test_hostile_names_that_reach_the_route_get_404(
    entry_pool: Path, manifest_dir: Path, hostile: str
) -> None:
    """LBL-6: names that reach the {name} route are answered 404 not_found."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-6): GET /api/frames/{name} for a name that is not an entry.
    response = client.get(f"/api/frames/{hostile}")
    assert_error(response, 404, "not_found")
    image_response = client.get(f"/api/frames/{hostile}/image")
    assert_error(image_response, 404, "not_found")


def test_the_existing_entry_is_served_and_a_bad_camera_filter_is_422(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-6, LBL-5: the pool entry gives 200; camera=../x gives 422 validation_error."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-5): the camera filter must fullmatch CAMERA_ID_PATTERN.
    assert client.get(f"/api/frames/{ENTRY}").status_code == 200
    assert_error(client.get("/api/frames", params={"camera": "../x"}), 422, "validation_error")
    listed = client.get("/api/frames", params={"camera": "4713"}).json()
    assert [row["name"] for row in listed["frames"]] == [ENTRY]
    other = client.get("/api/frames", params={"camera": "2701"}).json()
    assert other["frames"] == []


def test_the_list_holds_only_pool_entries(entry_pool: Path, manifest_dir: Path) -> None:
    """LBL-3, POOL-10: an image without sidecar is not listed and cannot be opened."""
    # An incomplete entry (made-up): an image without its sidecar.
    lone = entry_pool / "images" / "4713" / f"{ENTRY_B}.jpg"
    lone.write_bytes(frame_bytes())
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-3): the frames are list_entries(pool_root), never anything else.
    names = [row["name"] for row in client.get("/api/frames").json()["frames"]]
    assert names == [ENTRY]
    assert_error(client.get(f"/api/frames/{ENTRY_B}"), 404, "not_found")


# ---------------------------------------------------------------------
# LBL-6: Host and Origin
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "host", ["evil.example", "testserver", f"127.0.0.1:{MADEUP_PORT + 1}", "127.0.0.1"]
)
def test_a_foreign_host_header_is_refused(entry_pool: Path, manifest_dir: Path, host: str) -> None:
    """LBL-6: a Host other than 127.0.0.1:<port> or localhost:<port> gets 403 forbidden_host."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-6): protection against DNS rebinding.
    response = client.get("/api/frames", headers={"host": host})
    assert_error(response, 403, "forbidden_host")


def test_localhost_with_the_port_and_a_request_without_origin_are_allowed(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-6: Host localhost:<port> is allowed; no Origin header is allowed."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-6): the two allowed host names.
    response = client.get("/api/frames", headers={"host": f"localhost:{MADEUP_PORT}"})
    assert response.status_code == 200
    plain = client.get("/api/frames")
    assert plain.status_code == 200
    same_origin = client.get("/api/frames", headers={"origin": f"http://127.0.0.1:{MADEUP_PORT}"})
    assert same_origin.status_code == 200


def test_a_put_from_another_origin_is_refused_and_writes_nothing(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-6: a PUT with Origin http://evil.example gets 403 and no label file is written."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-6): a page of another site cannot write labels.
    response = client.put(
        f"/api/labels/{ENTRY}",
        json=label_body([MADEUP_BOX_CAR]),
        headers={"origin": "http://evil.example"},
    )
    assert_error(response, 403, "forbidden_host")
    assert not (entry_pool / "labels").exists()


# ---------------------------------------------------------------------
# LBL-4: the dimmed view
# ---------------------------------------------------------------------
def test_the_image_of_a_camera_without_a_confirmed_region_is_409(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-4: no confirmed region -> 409 no_confirmed_region (nothing to label)."""
    client = labelling_client(make_app(entry_pool, manifest_dir, regions={}))
    # Rule (contract LBL-4): a camera without a confirmed region cannot be labelled yet.
    response = client.get(f"/api/frames/{ENTRY}/image")
    assert_error(response, 409, "no_confirmed_region")
    listed = client.get("/api/frames").json()["frames"]
    assert listed[0]["has_confirmed_region"] is False


def test_the_image_is_a_png_dimmed_outside_the_region_and_exact_inside(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-4: outside pixels are round(0.4 * p + 0.6 * 128); inside pixels are unchanged."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-4): DIM_ALPHA = 0.6, a lossless PNG of the frame's size.
    response = client.get(f"/api/frames/{ENTRY}/image")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    with Image.open(io.BytesIO(response.content)) as served:
        assert served.format == "PNG"
        assert served.size == (1920, 1080)
        view = served.convert("RGB")
    with Image.open(SAMPLE_FRAME) as original_file:
        original = original_file.convert("RGB")
    for x, y in ((10, 10), (1900, 1070), (100, 900)):
        expected = tuple(round((4 * p + 6 * 128) / 10) for p in original.getpixel((x, y)))
        assert view.getpixel((x, y)) == expected
    for x, y in ((960, 540), (500, 300), (1400, 800)):
        assert view.getpixel((x, y)) == original.getpixel((x, y))
    listed = client.get("/api/frames").json()["frames"]
    assert listed[0]["has_confirmed_region"] is True


# ---------------------------------------------------------------------
# LBL-7: saving
# ---------------------------------------------------------------------
def test_a_put_writes_the_yolo_text_and_the_label_json(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-7: classes 2, 3, 5, 7 give COCO indices with six decimals; the JSON has every key."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    boxes = [MADEUP_BOX_CAR, MADEUP_BOX_MOTORCYCLE, MADEUP_BOX_BUS, MADEUP_BOX_TRUCK]
    # Rule (contract LBL-7): one YOLO line per box, the JSON is the source of truth.
    response = client.put(f"/api/labels/{ENTRY}", json=done_body(boxes))
    assert response.status_code == 200, response.text
    text = (entry_pool / "labels" / f"{ENTRY}.txt").read_text(encoding="utf-8")
    assert text == "".join(line + "\n" for line in EXPECTED_YOLO_LINES)
    saved = json.loads((entry_pool / "labels" / f"{ENTRY}.json").read_text(encoding="utf-8"))
    assert set(saved) == LABEL_KEYS
    assert saved == response.json()
    assert saved["format"] == "label_v1"
    assert saved["name"] == ENTRY
    assert saved["camera"] == "4713"
    assert saved["image_sha256"] == hashlib.sha256(frame_bytes()).hexdigest()
    assert (saved["width"], saved["height"]) == (1920, 1080)
    assert saved["boxes"] == boxes
    assert saved["status"] == "done"
    assert saved["congestion_by_eye"] == "low"
    assert saved["weather_by_eye"] == "dry"
    assert saved["labelled_by"] == "madeup-tester"
    assert saved["saved_at"] == "2026-11-15T03:00:00+00:00"
    assert saved["label_page_version"] == 1
    assert saved["regions"] == [
        {
            "key": "4713/madeup_square",
            "camera_region_id": 101,
            "name": "madeup_square",
            "location_code": "TUAS",
            "direction": "SG_TO_MY",
            "polygon": [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]],
            "lane_axis": [[0.5, 0.25], [0.5, 0.75]],
            "queue_reaches_upstream_edge": True,
        }
    ]


def test_an_empty_box_list_saves_an_empty_text_file(entry_pool: Path, manifest_dir: Path) -> None:
    """LBL-7: a frame labelled with no vehicle gets an empty .txt ('labelled, no vehicle')."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-7): an empty file when there is no box.
    response = client.put(f"/api/labels/{ENTRY}", json=done_body([]))
    assert response.status_code == 200, response.text
    text_path = entry_pool / "labels" / f"{ENTRY}.txt"
    assert text_path.is_file()
    assert text_path.read_bytes() == b""
    saved = json.loads((entry_pool / "labels" / f"{ENTRY}.json").read_text(encoding="utf-8"))
    assert saved["boxes"] == []


@pytest.mark.parametrize("bad_class", [0, 4, 1, 9])
def test_a_box_class_other_than_2_3_5_7_is_422(
    entry_pool: Path, manifest_dir: Path, bad_class: int
) -> None:
    """LBL-7: BoxIn.c is one of 2, 3, 5, 7; anything else is 422 and nothing is written."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    madeup_box = {"c": bad_class, "b": [0.4, 0.4, 0.5, 0.6]}
    # Rule (contract LBL-7): COCO indices 2, 3, 5, 7 only.
    response = client.put(f"/api/labels/{ENTRY}", json=label_body([madeup_box]))
    assert_error(response, 422, "validation_error")
    assert not (entry_pool / "labels" / f"{ENTRY}.json").exists()


@pytest.mark.parametrize(
    "madeup_corners",
    [[0.5, 0.4, 0.4, 0.6], [0.4, 0.6, 0.5, 0.4], [0.4, 0.4, 1.2, 0.6], [-0.1, 0.4, 0.5, 0.6]],
)
def test_a_box_with_bad_corners_is_422(
    entry_pool: Path, manifest_dir: Path, madeup_corners: list[float]
) -> None:
    """LBL-7: x2 > x1, y2 > y1 and every coordinate in [0, 1]."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-7): BoxIn corner rules.
    response = client.put(f"/api/labels/{ENTRY}", json=label_body([{"c": 2, "b": madeup_corners}]))
    assert_error(response, 422, "validation_error")
    assert not (entry_pool / "labels").exists()


def test_a_box_whose_bottom_centre_is_outside_every_region_is_422(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-7: the server refuses a box whose bottom-centre lies in no confirmed region."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-7): FEAT-3 at the frame's size decides.
    response = client.put(
        f"/api/labels/{ENTRY}", json=label_body([MADEUP_BOX_CAR, MADEUP_BOX_OUTSIDE])
    )
    assert_error(response, 422, "validation_error")
    assert not (entry_pool / "labels" / f"{ENTRY}.json").exists()


@pytest.mark.parametrize(
    "missing",
    [
        {"queue": {}},
        {"queue": {MADEUP_REGION.key: None}},
        {"congestion": None},
        {"weather": None},
    ],
)
def test_done_without_every_judgement_is_422(
    entry_pool: Path, manifest_dir: Path, missing: dict[str, Any]
) -> None:
    """LBL-7: 'done' needs a queue judgement for every region, congestion and weather."""
    values: dict[str, Any] = {
        "queue": {MADEUP_REGION.key: False},
        "congestion": "medium",
        "weather": "rain",
    }
    values.update(missing)
    body = label_body(
        [MADEUP_BOX_CAR],
        status="done",
        queue=values["queue"],
        congestion=values["congestion"],
        weather=values["weather"],
    )
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-7): done is refused unless the person decided everything.
    response = client.put(f"/api/labels/{ENTRY}", json=body)
    assert_error(response, 422, "validation_error")
    assert not (entry_pool / "labels" / f"{ENTRY}.json").exists()


def test_in_progress_without_judgements_is_saved(entry_pool: Path, manifest_dir: Path) -> None:
    """LBL-7: autosave (in_progress) needs no judgement yet."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-7): only 'done' needs the judgements.
    response = client.put(f"/api/labels/{ENTRY}", json=label_body([MADEUP_BOX_CAR]))
    assert response.status_code == 200, response.text
    saved = json.loads((entry_pool / "labels" / f"{ENTRY}.json").read_text(encoding="utf-8"))
    assert saved["status"] == "in_progress"
    assert saved["regions"][0]["queue_reaches_upstream_edge"] is None


def test_a_put_for_a_name_without_pool_entry_is_404_and_writes_nothing(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-6: a name that fullmatches the pattern but has no pool entry gets 404."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-6): no label file can be created for a name without a pool entry.
    response = client.put(f"/api/labels/{NO_ENTRY}", json=label_body([MADEUP_BOX_CAR]))
    assert_error(response, 404, "not_found")
    assert not (entry_pool / "labels" / f"{NO_ENTRY}.json").exists()
    assert not (entry_pool / "labels" / f"{NO_ENTRY}.txt").exists()


def test_a_label_path_that_is_a_folder_is_refused(entry_pool: Path, manifest_dir: Path) -> None:
    """LBL-6: an existing label path must be a regular file, else 404."""
    # A made-up obstacle: a folder where the label JSON would go.
    (entry_pool / "labels" / f"{ENTRY}.json").mkdir(parents=True)
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-6): each label path that EXISTS must be a regular file.
    response = client.put(f"/api/labels/{ENTRY}", json=label_body([MADEUP_BOX_CAR]))
    assert_error(response, 404, "not_found")
    assert not (entry_pool / "labels" / f"{ENTRY}.txt").exists()


# ---------------------------------------------------------------------
# LBL-12: frozen labels
# ---------------------------------------------------------------------
def write_frozen_manifest(manifest_dir: Path, names: list[str]) -> Path:
    """A made-up frozen manifest that lists these frame names."""
    path = manifest_dir / "madeup_frozen_set.json"
    content = {
        "format": "detector_eval_manifest_v1",
        "set_name": "madeup_frozen_set",
        "kind": "evaluation",
        "frozen": True,
        "frames": [{"name": name, "camera": name.split("_", 1)[0]} for name in names],
    }
    path.write_text(json.dumps(content), encoding="utf-8")
    return path


def test_a_frame_of_a_frozen_manifest_cannot_be_relabelled_in_label_mode(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-12: PUT -> 409 frozen, label files unchanged; the list says frozen true."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    first = client.put(f"/api/labels/{ENTRY}", json=done_body([MADEUP_BOX_CAR]))
    assert first.status_code == 200, first.text
    labels_before = files_below(entry_pool / "labels")
    write_frozen_manifest(manifest_dir, [ENTRY])
    # Rule (contract LBL-12): the frozen set is read again on every PUT.
    response = client.put(f"/api/labels/{ENTRY}", json=done_body([]))
    assert_error(response, 409, "frozen")
    assert files_below(entry_pool / "labels") == labels_before
    listed = client.get("/api/frames").json()["frames"]
    assert listed[0]["frozen"] is True
    assert client.get(f"/api/frames/{ENTRY}").json()["frozen"] is True


def test_a_frozen_frame_may_be_relabelled_in_relabel_mode(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-12, LBL-11: in relabel mode the PUT is allowed and writes only <name>.relabel.json."""
    label_client = labelling_client(make_app(entry_pool, manifest_dir))
    assert (
        label_client.put(f"/api/labels/{ENTRY}", json=done_body([MADEUP_BOX_CAR])).status_code
        == 200
    )
    write_frozen_manifest(manifest_dir, [ENTRY])
    before = files_below(entry_pool / "labels")
    relabel_client = labelling_client(make_app(entry_pool, manifest_dir, mode="relabel"))
    # Rule (contract LBL-12): relabels change no first label, so frozen does not apply.
    response = relabel_client.put(f"/api/labels/{ENTRY}", json=done_body([]))
    assert response.status_code == 200, response.text
    after = files_below(entry_pool / "labels")
    assert set(after) == set(before) | {f"{ENTRY}.relabel.json"}
    for name, content in before.items():
        assert after[name] == content


def test_an_unreadable_manifest_is_skipped(manifest_dir: Path) -> None:
    """LBL-12: frozen_names skips an unreadable manifest and reads the others."""
    (manifest_dir / "broken.json").write_text("{not json", encoding="utf-8")
    write_frozen_manifest(manifest_dir, [ENTRY])
    # A made-up manifest that is not frozen: its frames are not read-only.
    (manifest_dir / "open_set.json").write_text(
        json.dumps({"frozen": False, "frames": [{"name": ENTRY_B}]}), encoding="utf-8"
    )
    # Rule (contract LBL-12): only "frozen": true manifests count.
    assert labelling.frozen_names(manifest_dir) == frozenset({ENTRY})


# ---------------------------------------------------------------------
# LBL-11: relabel mode
# ---------------------------------------------------------------------
def test_relabel_mode_lists_done_frames_in_sha256_order_without_the_first_label(
    pool_dir: Path, manifest_dir: Path
) -> None:
    """LBL-11: only done first labels, ordered by sha256(name); never the first label."""
    for name in (ENTRY, ENTRY_B, ENTRY_C):
        write_entry(pool_dir, name)
    label_client = labelling_client(make_app(pool_dir, manifest_dir))
    for name in (ENTRY, ENTRY_B):
        assert (
            label_client.put(f"/api/labels/{name}", json=done_body([MADEUP_BOX_CAR])).status_code
            == 200
        )
    assert label_client.put(f"/api/labels/{ENTRY_C}", json=label_body([])).status_code == 200
    relabel_client = labelling_client(make_app(pool_dir, manifest_dir, mode="relabel"))
    # Rule (contract LBL-11): the fixed order of sha256(name), so the person does not choose.
    listed = relabel_client.get("/api/frames").json()
    expected = sorted([ENTRY, ENTRY_B], key=lambda n: hashlib.sha256(n.encode("ascii")).hexdigest())
    assert listed["mode"] == "relabel"
    assert [row["name"] for row in listed["frames"]] == expected
    assert all(row["label_status"] == "none" for row in listed["frames"])
    detail = relabel_client.get(f"/api/frames/{ENTRY}").json()
    assert detail["label"] is None
    assert_error(relabel_client.get(f"/api/frames/{ENTRY_C}"), 404, "not_found")


def test_a_relabel_writes_only_the_relabel_file(pool_dir: Path, manifest_dir: Path) -> None:
    """LBL-11: PUT writes labels/<name>.relabel.json with relabel_of_saved_at; first files stay."""
    write_entry(pool_dir, ENTRY)
    label_client = labelling_client(make_app(pool_dir, manifest_dir))
    first = label_client.put(
        f"/api/labels/{ENTRY}", json=done_body([MADEUP_BOX_CAR, MADEUP_BOX_BUS])
    ).json()
    first_json = (pool_dir / "labels" / f"{ENTRY}.json").read_bytes()
    first_text = (pool_dir / "labels" / f"{ENTRY}.txt").read_bytes()
    relabel_client = labelling_client(make_app(pool_dir, manifest_dir, mode="relabel"))
    # Rule (contract LBL-11): no .txt for a relabel; the first label is never changed.
    response = relabel_client.put(f"/api/labels/{ENTRY}", json=done_body([MADEUP_BOX_CAR]))
    assert response.status_code == 200, response.text
    relabel = json.loads(
        (pool_dir / "labels" / f"{ENTRY}.relabel.json").read_text(encoding="utf-8")
    )
    assert relabel["relabel_of_saved_at"] == first["saved_at"]
    assert relabel["boxes"] == [MADEUP_BOX_CAR]
    assert set(relabel) == LABEL_KEYS | {"relabel_of_saved_at"}
    assert (pool_dir / "labels" / f"{ENTRY}.json").read_bytes() == first_json
    assert (pool_dir / "labels" / f"{ENTRY}.txt").read_bytes() == first_text
    assert sorted(path.name for path in (pool_dir / "labels").iterdir()) == [
        f"{ENTRY}.json",
        f"{ENTRY}.relabel.json",
        f"{ENTRY}.txt",
    ]
    detail = relabel_client.get(f"/api/frames/{ENTRY}").json()
    assert detail["label"]["boxes"] == [MADEUP_BOX_CAR]
    assert "relabel_of_saved_at" in detail["label"]


# ---------------------------------------------------------------------
# LBL-1: errors, the body limit and the safety headers
# ---------------------------------------------------------------------
def test_an_unexpected_error_is_a_500_without_the_message(
    entry_pool: Path,
    manifest_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """LBL-1, CV5-4: an OSError holding a path -> 500 internal_error; the path is never shown."""

    def failing_write(path: Path, data: bytes) -> None:
        raise OSError(MADEUP_SECRET_PATH)

    monkeypatch.setattr(labelling, "write_label_file", failing_write)
    monkeypatch.setattr(logging.getLogger("app"), "propagate", True)
    caplog.set_level(logging.INFO, logger="app")
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-1): the catch-all returns internal_error_response.
    response = client.put(f"/api/labels/{ENTRY}", json=label_body([MADEUP_BOX_CAR]))
    assert_error(response, 500, "internal_error")
    assert MADEUP_SECRET_FRAGMENT not in response.text
    assert "unhandled error" in caplog.text
    assert "OSError" in caplog.text
    assert MADEUP_SECRET_FRAGMENT not in caplog.text
    assert response.headers["x-frame-options"] == "DENY"


def test_a_put_above_the_body_limit_is_413(entry_pool: Path, manifest_dir: Path) -> None:
    """LBL-1: a Content-Length above MAX_LABEL_BODY_BYTES (1,000,000) gets 413."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    madeup_body = b" " * (1_000_000 + 1)
    # Rule (contract LBL-1): the middleware refuses before the body is read.
    response = client.put(
        f"/api/labels/{ENTRY}",
        content=madeup_body,
        headers={"content-type": "application/json"},
    )
    assert_error(response, 413, "payload_too_large")
    assert not (entry_pool / "labels").exists()


def test_an_unknown_path_has_the_error_shape(entry_pool: Path, manifest_dir: Path) -> None:
    """LBL-1: a 404 of an unknown path is {"error": ...}, not {"detail": ...}."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-1): register_exception_handlers gives the one error shape.
    response = client.get("/no/such/page")
    assert_error(response, 404, "not_found")
    assert "detail" not in response.json()


def test_the_app_has_no_openapi_pages(entry_pool: Path, manifest_dir: Path) -> None:
    """LBL-1: docs_url, redoc_url and openapi_url are None."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-1): no OpenAPI pages.
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    ("path", "headers", "status"),
    [
        ("/api/frames", {}, 200),
        ("/", {}, 200),
        (f"/api/frames/{NO_ENTRY}", {}, 404),
        ("/api/frames", {"host": "evil.example"}, 403),
    ],
)
def test_every_answer_carries_the_safety_headers(
    entry_pool: Path,
    manifest_dir: Path,
    path: str,
    headers: dict[str, str],
    status: int,
) -> None:
    """LBL-1, LBL-6: X-Frame-Options DENY and the Content-Security-Policy on 200, 404, 403."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-1): the headers are added to every answer, errors included.
    response = client.get(path, headers=headers)
    assert response.status_code == status
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    assert response.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


# ---------------------------------------------------------------------
# LBL-10: never a prediction
# ---------------------------------------------------------------------
def test_no_answer_holds_a_prediction_key(entry_pool: Path, manifest_dir: Path) -> None:
    """LBL-10: no key of any answer contains 'pred', 'score' or 'confidence'."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    answers = [
        client.put(f"/api/labels/{ENTRY}", json=done_body([MADEUP_BOX_CAR])).json(),
        client.get("/api/frames").json(),
        client.get(f"/api/frames/{ENTRY}").json(),
        client.get("/api/progress").json(),
    ]
    # Rule (contract LBL-10): no endpoint, field or code path returns a model prediction.
    keys = {key for answer in answers for key in all_keys(answer)}
    assert "has_confirmed_region" in keys
    for key in keys:
        lowered = key.lower()
        assert "pred" not in lowered and "score" not in lowered and "confidence" not in lowered
    new_frame = client.get(f"/api/frames/{ENTRY}").json()
    assert new_frame["label"]["boxes"] == [MADEUP_BOX_CAR]


PROBE_SCRIPT: str = r"""
import json, sys
from datetime import UTC, datetime
from pathlib import Path
from fastapi.testclient import TestClient
from app.cvtools import labelling

pool, manifests, port, entry = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
region = labelling.LabelRegion(
    key="4713/madeup_square", camera_region_id=101, name="madeup_square",
    location_code="TUAS", direction="SG_TO_MY",
    polygon=((0.25, 0.25), (0.75, 0.25), (0.75, 0.75), (0.25, 0.75)),
    lane_axis=((0.5, 0.25), (0.5, 0.75)),
)
app = labelling.create_labelling_app(
    pool_root=Path(pool), regions_provider=lambda camera: [region], labeller="madeup",
    port=port, manifest_dir=Path(manifests), mode="label",
    now=lambda: datetime(2026, 11, 15, tzinfo=UTC),
)
client = TestClient(app, base_url=f"http://127.0.0.1:{port}")
statuses = [
    client.get("/").status_code,
    client.get("/api/frames").status_code,
    client.get(f"/api/frames/{entry}").status_code,
    client.get(f"/api/frames/{entry}/image").status_code,
    client.put(f"/api/labels/{entry}", json={"boxes": [], "status": "in_progress"}).status_code,
    client.get("/api/progress").status_code,
]
loaded = [name for name in ("ultralytics", "torch", "app.ml.detector", "app.ml.yolo_safety")
          if name in sys.modules]
print(json.dumps({"statuses": statuses, "loaded": loaded}))
"""


def test_the_labelling_app_loads_no_detector_library(
    entry_pool: Path, manifest_dir: Path, tmp_path: Path
) -> None:
    """LBL-10: after every endpoint was called, ultralytics, torch and app.ml.detector are not
    loaded (a fresh process)."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    environment["YOLO_OFFLINE"] = "1"
    environment["YOLO_CONFIG_DIR"] = str(tmp_path / "yolo_cfg")
    # Rule (contract LBL-10): app.cvtools.labelling imports nothing of the detector.
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            PROBE_SCRIPT,
            str(entry_pool),
            str(manifest_dir),
            str(MADEUP_PORT),
            ENTRY,
        ],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result["statuses"] == [200, 200, 200, 200, 200, 200]
    assert result["loaded"] == []


# ---------------------------------------------------------------------
# LBL-9: the page
# ---------------------------------------------------------------------
def test_the_page_loads_nothing_from_another_host() -> None:
    """LBL-9: no src= or href= with http, no <script src, no <link, every fetch is relative."""
    html = labelling.PAGE_FILE.read_text(encoding="utf-8")
    lowered = html.lower()
    # Rule (contract LBL-9): one file, inline CSS and JavaScript, nothing from any host.
    assert re.search(r"(src|href)\s*=\s*[\"']?\s*https?:", lowered) is None
    assert re.search(r"<script[^>]*\ssrc\s*=", lowered) is None
    assert "<link" not in lowered
    assert "@import" not in lowered
    arguments = re.findall(r"fetch\(\s*(\S{1,8})", html)
    assert arguments, "the page has no fetch call at all"
    for argument in arguments:
        assert argument.startswith(('"/', "'/", "`/", '"api/', "'api/")), argument


def test_the_page_is_served_as_html(entry_pool: Path, manifest_dir: Path) -> None:
    """LBL-5: GET / is the page, text/html."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    # Rule (contract LBL-5): GET / answers the one page.
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == labelling.PAGE_FILE.read_text(encoding="utf-8")


# ---------------------------------------------------------------------
# LBL-5: the list and the progress
# ---------------------------------------------------------------------
def test_the_frame_list_reports_label_status_and_filters_by_status(
    pool_dir: Path, manifest_dir: Path
) -> None:
    """LBL-5: frames in name order with label_status; status=todo/in_progress/done filter."""
    write_entry(pool_dir, ENTRY, daylight="day", weather="dry", local_hour=1)
    write_entry(pool_dir, ENTRY_B, daylight="night", weather="rain", local_hour=2)
    write_entry(pool_dir, ENTRY_C)
    client = labelling_client(make_app(pool_dir, manifest_dir))
    assert client.put(f"/api/labels/{ENTRY}", json=done_body([MADEUP_BOX_CAR])).status_code == 200
    assert client.put(f"/api/labels/{ENTRY_B}", json=label_body([])).status_code == 200
    # Rule (contract LBL-5): the list answer and its status filter.
    listed = client.get("/api/frames").json()
    assert listed["mode"] == "label"
    assert [(row["name"], row["label_status"]) for row in listed["frames"]] == [
        (ENTRY, "done"),
        (ENTRY_B, "in_progress"),
        (ENTRY_C, "none"),
    ]
    first = listed["frames"][0]
    assert set(first) == {
        "name",
        "camera",
        "captured_at",
        "local_hour",
        "daylight",
        "weather",
        "has_confirmed_region",
        "frozen",
        "label_status",
    }
    assert (first["camera"], first["daylight"], first["weather"]) == ("4713", "day", "dry")
    assert first["frozen"] is False
    by_status = {
        status: [
            row["name"]
            for row in client.get("/api/frames", params={"status": status}).json()["frames"]
        ]
        for status in ("todo", "in_progress", "done")
    }
    assert by_status == {"todo": [ENTRY_C], "in_progress": [ENTRY_B], "done": [ENTRY]}
    assert_error(client.get("/api/frames", params={"status": "later"}), 422, "validation_error")


def test_progress_counts_done_and_in_progress_labels_per_stratum(
    pool_dir: Path, manifest_dir: Path
) -> None:
    """LBL-5: /api/progress counts per stratum; weather is weather_by_eye, else the pool's."""
    write_entry(pool_dir, ENTRY, daylight="day", weather="rain")
    write_entry(pool_dir, ENTRY_B, daylight="night", weather="rain")
    write_entry(pool_dir, ENTRY_C, daylight="night", weather="unknown")
    client = labelling_client(make_app(pool_dir, manifest_dir))
    # ENTRY: done, the person says dry (the pool said rain); ENTRY_B: in progress, no
    # judgement (the pool's rain is used); ENTRY_C: no label.
    assert client.put(f"/api/labels/{ENTRY}", json=done_body([MADEUP_BOX_CAR])).status_code == 200
    assert client.put(f"/api/labels/{ENTRY_B}", json=label_body([])).status_code == 200
    # Rule (contract LBL-5): the progress answer.
    progress = client.get("/api/progress").json()
    assert progress == {
        "mode": "label",
        "done": 1,
        "in_progress": 1,
        "pool_frames": 3,
        "relabel_done": 0,
        "relabel_target": math.ceil(0.1 * 1),
        "by_stratum": [
            {
                "camera": "4713",
                "daylight": "day",
                "weather": "dry",
                "congestion_by_eye": "low",
                "done": 1,
                "in_progress": 0,
            },
            {
                "camera": "4713",
                "daylight": "night",
                "weather": "rain",
                "congestion_by_eye": None,
                "done": 0,
                "in_progress": 1,
            },
        ],
    }


def test_progress_counts_done_relabels(pool_dir: Path, manifest_dir: Path) -> None:
    """LBL-5, LBL-11: relabel_done counts done relabels; relabel_target is ceil(0.1 * done)."""
    for name in (ENTRY, ENTRY_B):
        write_entry(pool_dir, name)
    label_client = labelling_client(make_app(pool_dir, manifest_dir))
    for name in (ENTRY, ENTRY_B):
        assert label_client.put(f"/api/labels/{name}", json=done_body([])).status_code == 200
    relabel_client = labelling_client(make_app(pool_dir, manifest_dir, mode="relabel"))
    assert relabel_client.put(f"/api/labels/{ENTRY}", json=done_body([])).status_code == 200
    # Rule (contract LBL-11): the header shows relabel_done against relabel_target.
    progress = relabel_client.get("/api/progress").json()
    assert progress["mode"] == "relabel"
    assert progress["done"] == 2
    assert progress["relabel_done"] == 1
    assert progress["relabel_target"] == 1


# ---------------------------------------------------------------------
# LBL-1: the serve command
# ---------------------------------------------------------------------
def test_main_serves_on_127_0_0_1_with_the_port_setting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_cv_settings: Callable[..., Settings],
    restore_app_logging: None,
) -> None:
    """LBL-1: main passes host '127.0.0.1' and LABEL_PAGE_PORT to uvicorn (run is patched)."""
    settings = make_cv_settings(label_page_port=MADEUP_PORT)

    def fake_sessions() -> Any:
        raise AssertionError("the serve command must not open a session before a request")

    def fake_prepare(name: str, **kwargs: Any) -> CommandContext:
        assert name == "labelling"
        assert kwargs.get("needs_database") is True
        return CommandContext(
            settings=settings,
            engine=None,
            session_factory=fake_sessions,
            database_name=TEST_DATABASE,
        )

    seen: list[tuple[str, int, Any]] = []

    def fake_run(server: Any, *args: Any, **kwargs: Any) -> None:
        seen.append((server.config.host, server.config.port, server.config.app))

    monkeypatch.setattr(labelling, "prepare_cv_command", fake_prepare)
    monkeypatch.setattr(labelling.uvicorn.Server, "run", fake_run)
    # Rule (contract LBL-1): the host is the literal "127.0.0.1", the port the setting.
    code = labelling.main(["serve", "--manifest-dir", str(tmp_path / "manifests")])
    assert code == 0
    assert len(seen) == 1
    host, port, app = seen[0]
    assert host == "127.0.0.1"
    assert port == MADEUP_PORT
    assert isinstance(app, FastAPI)


def test_main_refuses_the_default_pool_in_test_mode(
    monkeypatch: pytest.MonkeyPatch,
    make_cv_settings: Callable[..., Settings],
    restore_app_logging: None,
) -> None:
    """CMD-4, LBL-1: serve in test mode with the default LABEL_POOL_DIR exits 2, nothing served."""
    # The default of section 3, typed from the contract.
    settings = make_cv_settings(label_pool_dir="ml/data/raw/label_pool")
    default_pool = settings.label_pool_path
    existed = default_pool.exists()
    monkeypatch.setattr(
        labelling,
        "prepare_cv_command",
        lambda name, **kwargs: CommandContext(
            settings=settings, engine=None, session_factory=None, database_name=TEST_DATABASE
        ),
    )
    calls: list[Callable[..., Any]] = []
    monkeypatch.setattr(labelling.uvicorn.Server, "run", lambda server: calls.append(server))
    # Rule (contract CMD-4): every code path that writes into LABEL_POOL_DIR checks it first.
    code = labelling.main(["serve"])
    assert code == 2
    assert calls == []
    assert default_pool.exists() == existed


# ---------------------------------------------------------------------
# LBL-6: a folder link inside the pool that points outside it
# ---------------------------------------------------------------------
def make_folder_link(link: Path, target: Path) -> None:
    """Make link a directory link to target: a symbolic link, or on Windows a directory
    junction when symbolic links need a privilege; pytest.skip when neither works."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except OSError:
        pass
    if sys.platform == "win32":
        import _winapi

        try:
            _winapi.CreateJunction(str(target), str(link))
            return
        except OSError:
            pass
    pytest.skip("this machine cannot create a directory link")


@pytest.mark.parametrize("linked", ["labels", "images"], ids=["labels-folder", "images-folder"])
def test_entry_files_refuses_paths_that_a_folder_link_leads_out_of_the_pool(
    tmp_path: Path, pool_dir: Path, linked: str
) -> None:
    """LBL-6: the labels folder (or the images folder) of the pool is a link to a folder
    OUTSIDE the pool -> entry_files raises NotFoundError, so no label is written there and
    no picture is served from there."""
    outside = tmp_path / "madeup_outside"
    outside.mkdir()
    make_folder_link(pool_dir / linked, outside)
    before = files_below(outside)

    # Rule (contract LBL-6): every resolved path must lie inside the pool folder.
    with pytest.raises(NotFoundError):
        labelling.entry_files(pool_dir, "2701_20261115_11")
    if linked == "labels":
        with pytest.raises(NotFoundError):
            labelling.relabel_file(pool_dir, "2701_20261115_11")
    assert files_below(outside) == before


# ---------------------------------------------------------------------
# LBL-2: the regions of the page come from the database, CONFIRMED and active only
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_database_regions_provider_gives_only_confirmed_active_regions(
    db_session: Any, worker_sessions: Callable[[], Any]
) -> None:
    """LBL-2: of a confirmed, an unconfirmed and a confirmed but inactive region of camera
    2701 the provider gives only the first; a camera without regions or unknown gives []."""
    from app.models import Location
    from tests import factories

    camera = factories.get_camera(db_session, "2701")
    # Made-up test input: three regions of the factory's default geometry.
    confirmed = factories.make_camera_region(
        db_session, camera_id=camera.id, name="madeup_confirmed", is_confirmed=True
    )
    factories.make_camera_region(db_session, camera_id=camera.id, name="madeup_unconfirmed")
    factories.make_camera_region(
        db_session,
        camera_id=camera.id,
        name="madeup_inactive",
        is_confirmed=True,
        is_active=False,
    )
    location = db_session.get(Location, camera.location_id)
    db_session.commit()
    provide = labelling.database_regions_provider(worker_sessions)

    # Rule (contract LBL-2): only active, confirmed regions reach the page.
    regions = provide("2701")
    others = provide("2702")
    unknown = provide("9999")

    assert [region.name for region in regions] == ["madeup_confirmed"]
    assert regions[0].key == "2701/madeup_confirmed"
    assert regions[0].camera_region_id == confirmed.id
    assert regions[0].location_code == location.code
    assert others == []
    assert unknown == []


# ---------------------------------------------------------------------
# Changes after the review (contract section 21, "Review 5")
# ---------------------------------------------------------------------
def test_a_labels_folder_that_links_to_a_camera_folder_inside_the_pool_is_refused(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-6 (R5-9): labels/ is a link (or junction) to images/4713 INSIDE the pool -> the
    PUT gets 404 and the pool sidecar of the frame is unchanged; the frame stays listed."""
    sidecar = entry_pool / "images" / "4713" / f"{ENTRY}.json"
    sidecar_before = sidecar.read_bytes()
    make_folder_link(entry_pool / "labels", entry_pool / "images" / "4713")
    client = labelling_client(make_app(entry_pool, manifest_dir))

    with pytest.raises(NotFoundError):
        labelling.entry_files(entry_pool, ENTRY)
    response = client.put(f"/api/labels/{ENTRY}", json=label_body([MADEUP_BOX_CAR]))

    assert_error(response, 404, "not_found")
    assert sidecar.read_bytes() == sidecar_before
    assert [entry.name for entry in labelling.label_pool.list_entries(entry_pool)] == [ENTRY]


def test_a_label_file_that_is_a_link_to_another_pool_file_is_refused(
    entry_pool: Path, manifest_dir: Path
) -> None:
    """LBL-6 (R5-9): labels/<name>.json is a FILE link to the pool sidecar -> 404, nothing
    replaced (skipped when this machine cannot make a file link)."""
    sidecar = entry_pool / "images" / "4713" / f"{ENTRY}.json"
    sidecar_before = sidecar.read_bytes()
    (entry_pool / "labels").mkdir()
    link = entry_pool / "labels" / f"{ENTRY}.json"
    try:
        os.symlink(sidecar, link)
    except OSError:
        pytest.skip("this machine cannot create a file link")
    client = labelling_client(make_app(entry_pool, manifest_dir))

    response = client.put(f"/api/labels/{ENTRY}", json=label_body([MADEUP_BOX_CAR]))

    assert_error(response, 404, "not_found")
    assert sidecar.read_bytes() == sidecar_before
    assert link.is_symlink()


def test_the_writable_target_check_refuses_links_and_junctions_without_resolving(
    tmp_path: Path,
) -> None:
    """LBL-6 (R5-9): _check_writable_target looks at the path itself: a folder that is a
    link or junction, or a target that is one, is refused; a regular file is fine."""
    real = tmp_path / "madeup_real"
    real.mkdir()
    (real / "madeup.json").write_text("{}", encoding="utf-8")
    labelling._check_writable_target(real / "madeup.json")
    labelling._check_writable_target(real / "madeup_missing.json")
    linked = tmp_path / "madeup_linked"
    make_folder_link(linked, real)
    with pytest.raises(NotFoundError):
        labelling._check_writable_target(linked / "madeup.json")
    with pytest.raises(NotFoundError):
        labelling._check_writable_target(linked / "madeup_missing.json")


def test_a_failed_json_write_puts_the_old_text_file_back(
    entry_pool: Path, manifest_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LBL-7 (R5-17): the text is written first and the JSON last; when the JSON write fails
    the old text file is put back, so the two never disagree; the answer is a 500."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    assert client.put(f"/api/labels/{ENTRY}", json=label_body([MADEUP_BOX_CAR])).status_code == 200
    labels = entry_pool / "labels"
    before = files_below(labels)
    order: list[str] = []
    real_write = labelling.write_label_file

    def failing_json(path: Path, data: bytes) -> None:
        order.append(path.suffix)
        if path.suffix == ".json":
            raise PermissionError("made-up: another program has the file open")
        real_write(path, data)

    monkeypatch.setattr(labelling, "write_label_file", failing_json)
    response = client.put(f"/api/labels/{ENTRY}", json=label_body([MADEUP_BOX_BUS]))

    assert response.status_code == 500
    assert order[:2] == [".txt", ".json"]
    assert files_below(labels) == before


def test_replace_is_tried_again_while_another_handle_has_the_target_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CV5-3 (R5-17): on Windows os.replace gives PermissionError while another handle has
    the target open; write_file_atomically tries again (made-up failures)."""
    from app.cvtools import dataset

    calls: list[int] = []
    real_replace = os.replace

    def flaky(source: Any, target: Any) -> None:
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("made-up sharing violation")
        real_replace(source, target)

    monkeypatch.setattr(dataset.os, "replace", flaky)
    monkeypatch.setattr(dataset.sys, "platform", "win32")
    monkeypatch.setattr(dataset.time, "sleep", lambda seconds: None)
    target = tmp_path / "madeup.txt"
    dataset.write_file_atomically(target, b"made-up")
    assert target.read_bytes() == b"made-up"
    assert len(calls) == 3

    calls.clear()
    monkeypatch.setattr(dataset.sys, "platform", "linux")
    with pytest.raises(PermissionError):
        dataset.write_file_atomically(tmp_path / "madeup_other.txt", b"made-up")
    assert len(calls) == 1
    assert sorted(path.name for path in tmp_path.iterdir()) == ["madeup.txt"]


def test_a_frame_request_reads_only_its_own_entry(
    entry_pool: Path, manifest_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LBL-6 (R5-16): GET /api/frames/{name}, its image and the PUT read one entry
    (label_pool.read_entry), never the whole pool."""

    def no_scan(root: Path) -> Any:
        raise AssertionError("a frame request must not list the whole pool")

    client = labelling_client(make_app(entry_pool, manifest_dir))
    monkeypatch.setattr(labelling.label_pool, "list_entries", no_scan)
    assert client.get(f"/api/frames/{ENTRY}").status_code == 200
    assert client.get(f"/api/frames/{ENTRY}/image").status_code == 200
    assert client.put(f"/api/labels/{ENTRY}", json=label_body([])).status_code == 200
    assert_error(client.get(f"/api/frames/{NO_ENTRY}"), 404, "not_found")


def test_read_entry_gives_the_same_entry_as_list_entries(pool_dir: Path) -> None:
    """POOL-10 (R5-16): read_entry applies the checks of list_entries to one entry: a
    complete entry is returned as list_entries returns it; a broken one is None."""
    write_entry(pool_dir, ENTRY)
    write_entry(pool_dir, ENTRY_B)
    sidecar_b = pool_dir / "images" / "4713" / f"{ENTRY_B}.json"
    madeup = json.loads(sidecar_b.read_text(encoding="utf-8"))
    madeup["bytes"] = 1  # made-up: the sidecar no longer matches the picture
    sidecar_b.write_text(json.dumps(madeup), encoding="utf-8")
    pool = labelling.label_pool
    listed = {entry.name: entry for entry in pool.list_entries(pool_dir)}
    assert set(listed) == {ENTRY}
    assert pool.read_entry(pool_dir, ENTRY) == listed[ENTRY]
    assert pool.read_entry(pool_dir, ENTRY_B) is None
    assert pool.read_entry(pool_dir, NO_ENTRY) is None


@pytest.mark.parametrize("fetch_site", ["cross-site", "same-site"])
def test_a_request_from_another_site_without_origin_is_refused(
    entry_pool: Path, manifest_dir: Path, fetch_site: str
) -> None:
    """LBL-6a (R5-10): a picture tag of another web site sends no Origin but a Sec-Fetch-Site
    of cross-site or same-site -> 403 forbidden_host, also for the frame image."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    for path in (f"/api/frames/{ENTRY}/image", "/api/frames", "/"):
        response = client.get(path, headers={"sec-fetch-site": fetch_site})
        assert_error(response, 403, "forbidden_host")
        assert response.headers["cross-origin-resource-policy"] == "same-origin"


@pytest.mark.parametrize("fetch_site", ["same-origin", "none", None])
def test_the_page_itself_and_a_typed_address_are_allowed(
    entry_pool: Path, manifest_dir: Path, fetch_site: str | None
) -> None:
    """LBL-6a (R5-10): same-origin (the page's own requests), none (an address typed by the
    person) and no header at all (not a browser) are allowed; every answer carries
    Cross-Origin-Resource-Policy: same-origin."""
    client = labelling_client(make_app(entry_pool, manifest_dir))
    headers = {} if fetch_site is None else {"sec-fetch-site": fetch_site}
    response = client.get(f"/api/frames/{ENTRY}/image", headers=headers)
    assert response.status_code == 200
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
