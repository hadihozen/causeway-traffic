"""Camera images: the storage key, safe paths, atomic writes and the checks on the bytes.

What is checked here (Phase 4 contract, sections 7.2 and 7.3; test cases
T-I-15 to T-I-20). No test of this file needs the database or the network:

- build_storage_key: the relative path ("key") of a frame is made from the
  camera id and the capture time and from nothing else;
- resolve_storage_path: a key can never lead out of the image folder;
- save_image: a file is either absent or complete ("atomic"), and no
  temporary file stays behind;
- delete_image and read_image;
- md5_hex: the checksum of the one real frame file;
- inspect_jpeg: the real frame passes; a cut-off file, a text, a PNG picture
  and a picture with too many pixels do not.

Every file is written below pytest's tmp_path. The real frame is
tests/fixtures/external/sample_frame.jpg (camera 4713). A broken variant of
it is built inside the test and held in a variable that starts with "broken_".
"""

import ast
import io
import os
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from app.services import image_checks, image_storage
from app.services.image_storage import StoragePathError
from tests.collection_fixtures import changed_sample_frame, sample_frame_bytes

# The capture time of the live fixture: 2026-11-15T01:16:08+08:00.
CAPTURED_AT: datetime = datetime(2026, 11, 14, 17, 16, 8, tzinfo=UTC)
# Typed from the contract (STO-7), not built by the code under test.
KEY_2701: str = "2701/2026/11/14/2701_20261114T171608Z.jpg"
# The MD5 of sample_frame.jpg (README of the fixtures folder).
SAMPLE_MD5: str = "bb614aea5bf332379547c73353870167"
# The real frame is 1920 x 1080.
SAMPLE_PIXELS: int = 1920 * 1080
# The default of IMAGE_MAX_PIXELS (contract section 3).
DEFAULT_MAX_PIXELS: int = 8_294_400


def files_below(folder: Path) -> list[Path]:
    """Every regular file below a folder, sorted."""
    return sorted(path for path in folder.rglob("*") if path.is_file())


def path_of(root: Path, key: str) -> Path:
    """Where the file of a key lies, worked out by the test itself."""
    return root.joinpath(*key.split("/"))


# ---------------------------------------------------------------------
# build_storage_key
# ---------------------------------------------------------------------
def test_storage_key_is_camera_folder_date_folders_and_utc_file_name() -> None:
    """T-I-15 (contract STO-7): the example of the contract, character by character."""
    assert image_storage.build_storage_key("2701", CAPTURED_AT) == KEY_2701


def test_storage_key_uses_the_capture_time_in_utc() -> None:
    """T-I-15 (contract STO-7): the same moment given in Singapore time gives the same key."""
    singapore_time = datetime(2026, 11, 15, 1, 16, 8, tzinfo=timezone(timedelta(hours=8)))

    assert image_storage.build_storage_key("2701", singapore_time) == KEY_2701


def test_storage_key_keeps_a_sub_second_part_as_six_digits() -> None:
    """T-I-15 (contract STO-7): '_ffffff' follows the seconds."""
    with_fraction = CAPTURED_AT.replace(microsecond=250_000)

    key = image_storage.build_storage_key("4713", with_fraction)

    assert key == "4713/2026/11/14/4713_20261114T171608_250000Z.jpg"


def test_storage_key_is_a_function_of_camera_and_capture_time_only() -> None:
    """T-I-15 (contract STO-8): same frame, same key; another camera or second, another key."""
    first = image_storage.build_storage_key("2701", CAPTURED_AT)
    again = image_storage.build_storage_key("2701", CAPTURED_AT)
    other_camera = image_storage.build_storage_key("2702", CAPTURED_AT)
    one_second_later = image_storage.build_storage_key("2701", CAPTURED_AT + timedelta(seconds=1))

    assert first == again
    assert len({first, other_camera, one_second_later}) == 3


def test_storage_key_is_relative_with_forward_slashes_and_fits_the_column() -> None:
    """T-I-15 (contract STO-7): no backslash, no drive letter, not absolute, at most 300."""
    key = image_storage.build_storage_key("A" * 16, CAPTURED_AT.replace(microsecond=1))

    assert "\\" not in key
    assert ":" not in key
    assert not key.startswith("/")
    assert len(key) <= 300
    assert key.endswith("Z.jpg")


def test_storage_key_refuses_a_naive_capture_time() -> None:
    """T-I-15 (contract section 7.2): a time without a zone has no UTC value."""
    naive = datetime(2026, 11, 14, 17, 16, 8)

    with pytest.raises(ValueError):
        image_storage.build_storage_key("2701", naive)


@pytest.mark.parametrize(
    "bad_camera_id",
    [
        pytest.param("", id="empty"),
        pytest.param("..", id="two-dots"),
        pytest.param("27/01", id="a-slash"),
        pytest.param("27\\01", id="a-backslash"),
        pytest.param("C:", id="a-drive-letter"),
        pytest.param("2701.jpg", id="a-dot"),
        pytest.param("27 01", id="a-space"),
        pytest.param("1" * 17, id="seventeen-characters"),
        pytest.param("../../etc", id="a-way-out"),
    ],
)
def test_storage_key_refuses_a_camera_id_that_is_not_plain(bad_camera_id: str) -> None:
    """T-I-15 (contract STO-8): only [A-Za-z0-9]{1,16} may become part of a path."""
    with pytest.raises(StoragePathError):
        image_storage.build_storage_key(bad_camera_id, CAPTURED_AT)


def test_storage_path_error_is_a_value_error() -> None:
    """Contract section 7.2: 'class StoragePathError(ValueError)'."""
    assert issubclass(StoragePathError, ValueError)


# ---------------------------------------------------------------------
# resolve_storage_path
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "unsafe_key",
    [
        pytest.param("../x", id="parent-folder"),
        pytest.param("a/../../x", id="two-levels-up"),
        pytest.param("/x", id="absolute"),
        pytest.param("C:/x", id="drive-letter"),
        pytest.param("a\\b", id="backslash"),
        pytest.param("", id="empty"),
        pytest.param("a/" * 150 + "b", id="301-characters"),
        pytest.param("a/./b", id="single-dot-part"),
        pytest.param("a b/c.jpg", id="part-with-a-space"),
        pytest.param("a//b", id="empty-part"),
        pytest.param("a/b/", id="trailing-slash"),
        pytest.param("..", id="only-two-dots"),
        pytest.param(".", id="only-one-dot"),
        pytest.param("a/..", id="back-to-the-root"),
        pytest.param("a/b?.jpg", id="question-mark"),
        pytest.param("a/b\x00.jpg", id="nul-character"),
    ],
)
def test_resolve_storage_path_refuses_an_unsafe_key(tmp_path: Path, unsafe_key: str) -> None:
    """T-I-16 (contract STO-10): a key never leads out of the storage folder."""
    with pytest.raises(StoragePathError):
        image_storage.resolve_storage_path(tmp_path, unsafe_key)


@pytest.mark.parametrize("not_a_text", [None, 5, b"a/b.jpg", ["a", "b.jpg"]])
def test_resolve_storage_path_refuses_a_key_that_is_not_a_text(
    tmp_path: Path, not_a_text: Any
) -> None:
    """T-I-16 (contract STO-10): 'key is a str of 1 to 300 characters'."""
    with pytest.raises(StoragePathError):
        image_storage.resolve_storage_path(tmp_path, not_a_text)


def test_resolve_storage_path_accepts_a_plain_relative_key(tmp_path: Path) -> None:
    """T-I-16 (contract STO-10): the key of the test factories is accepted."""
    resolved = image_storage.resolve_storage_path(tmp_path, "tests/frame-1.jpg")

    assert resolved == tmp_path.resolve() / "tests" / "frame-1.jpg"
    assert resolved.is_absolute()


def test_resolve_storage_path_accepts_the_key_of_a_frame(tmp_path: Path) -> None:
    """Contract STO-7, STO-10: every key that build_storage_key makes is a safe key."""
    resolved = image_storage.resolve_storage_path(tmp_path, KEY_2701)

    assert resolved == tmp_path.resolve().joinpath("2701", "2026", "11", "14", KEY_2701[16:])
    assert resolved.is_relative_to(tmp_path.resolve())


# ---------------------------------------------------------------------
# save_image
# ---------------------------------------------------------------------
def test_save_image_writes_the_complete_file_and_leaves_no_temporary_file(
    tmp_path: Path,
) -> None:
    """T-I-17 (contract STO-9): the file is complete and nothing else stays behind."""
    data = sample_frame_bytes()

    image_storage.save_image(tmp_path, KEY_2701, data)

    target = path_of(tmp_path, KEY_2701)
    assert target.read_bytes() == data
    assert files_below(tmp_path) == [target]


def test_save_image_twice_under_the_same_key_keeps_one_file(tmp_path: Path) -> None:
    """T-I-17 (contract STO-8, STO-9): saving the same key again works."""
    first = b"first bytes"
    second = b"second bytes, written over the first"

    image_storage.save_image(tmp_path, KEY_2701, first)
    image_storage.save_image(tmp_path, KEY_2701, second)

    target = path_of(tmp_path, KEY_2701)
    assert target.read_bytes() == second
    assert files_below(tmp_path) == [target]


def test_save_image_removes_the_temporary_file_when_the_rename_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-I-17 (contract STO-9): a failed write leaves nothing, and the error is raised."""
    seen: list[tuple[str, str]] = []

    def refuse_replace(source: Any, target: Any) -> None:
        seen.append((str(source), str(target)))
        raise PermissionError("the target is open in another program")

    monkeypatch.setattr(os, "replace", refuse_replace)

    with pytest.raises(PermissionError):
        image_storage.save_image(tmp_path, KEY_2701, b"some bytes")

    assert len(seen) == 1
    temporary_name, target_name = seen[0]
    # Rule (contract STO-9): the temporary file is in the SAME folder as the target
    # and its name ends with ".tmp".
    assert Path(temporary_name).parent == Path(target_name).parent
    assert temporary_name.endswith(".tmp")
    assert files_below(tmp_path) == []


def test_save_image_refuses_an_unsafe_key_and_writes_nothing(tmp_path: Path) -> None:
    """Contract STO-10: every function that takes a key goes through the path check."""
    root = tmp_path / "images"
    root.mkdir()

    with pytest.raises(StoragePathError):
        image_storage.save_image(root, "../outside.jpg", b"some bytes")

    assert files_below(tmp_path) == []


# ---------------------------------------------------------------------
# delete_image and read_image
# ---------------------------------------------------------------------
def test_delete_image_removes_the_file_and_says_so(tmp_path: Path) -> None:
    """T-I-18 (contract section 7.2): True when a file was removed."""
    image_storage.save_image(tmp_path, KEY_2701, b"some bytes")

    assert image_storage.delete_image(tmp_path, KEY_2701) is True
    assert files_below(tmp_path) == []


def test_delete_image_of_a_missing_file_returns_false(tmp_path: Path) -> None:
    """T-I-18 (contract section 7.2): False when no file was there."""
    assert image_storage.delete_image(tmp_path, KEY_2701) is False


def test_delete_image_never_removes_a_folder(tmp_path: Path) -> None:
    """T-I-18 (contract I-10): a key whose path is a folder is not a file."""
    folder = tmp_path / "2701" / "2026"
    folder.mkdir(parents=True)

    assert image_storage.delete_image(tmp_path, "2701/2026") is False
    assert folder.is_dir()


def test_delete_image_never_follows_a_key_out_of_the_folder(tmp_path: Path) -> None:
    """T-I-18 (contract STO-10): a file outside the storage folder cannot be deleted."""
    root = tmp_path / "images"
    root.mkdir()
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"not ours")

    with pytest.raises(StoragePathError):
        image_storage.delete_image(root, "../outside.jpg")

    assert outside.read_bytes() == b"not ours"


def test_read_image_returns_the_bytes(tmp_path: Path) -> None:
    """T-I-18 (contract section 7.2): the bytes of the file of this key."""
    data = sample_frame_bytes()
    image_storage.save_image(tmp_path, KEY_2701, data)

    assert image_storage.read_image(tmp_path, KEY_2701, max_bytes=len(data)) == data


def test_read_image_of_a_missing_file_raises_file_not_found_without_the_path(
    tmp_path: Path,
) -> None:
    """T-I-18 (contract section 7.2): FileNotFoundError when the file is missing."""
    with pytest.raises(FileNotFoundError) as caught:
        image_storage.read_image(tmp_path, KEY_2701, max_bytes=1000)

    # The message may be logged or shown, so it must not hold the folder.
    assert tmp_path.name not in str(caught.value)


def test_read_image_of_a_folder_raises_file_not_found(tmp_path: Path) -> None:
    """T-I-18 (contract section 7.2): a folder is not a regular file."""
    (tmp_path / "2701").mkdir()

    with pytest.raises(FileNotFoundError):
        image_storage.read_image(tmp_path, "2701", max_bytes=1000)


def test_read_image_refuses_a_file_over_the_limit(tmp_path: Path) -> None:
    """T-I-18 (contract section 7.2): ValueError when the file is larger than max_bytes."""
    image_storage.save_image(tmp_path, KEY_2701, b"x" * 1001)

    with pytest.raises(ValueError) as caught:
        image_storage.read_image(tmp_path, KEY_2701, max_bytes=1000)

    assert not isinstance(caught.value, StoragePathError)
    assert image_storage.read_image(tmp_path, KEY_2701, max_bytes=1001) == b"x" * 1001


def test_read_image_never_follows_a_key_out_of_the_folder(tmp_path: Path) -> None:
    """T-I-18 (contract STO-10): a file outside the storage folder cannot be read."""
    root = tmp_path / "images"
    root.mkdir()
    (tmp_path / "outside.jpg").write_bytes(b"not ours")

    with pytest.raises(StoragePathError):
        image_storage.read_image(root, "../outside.jpg", max_bytes=1000)


def test_image_storage_imports_neither_httpx_nor_pil() -> None:
    """Contract section 7.2: the API process loads this module, so it stays small."""
    source = Path(image_storage.__file__).read_text(encoding="utf-8")
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module.split(".")[0])

    assert imported.isdisjoint({"httpx", "PIL"})


# ---------------------------------------------------------------------
# md5_hex and inspect_jpeg
# ---------------------------------------------------------------------
def test_md5_of_the_real_frame_is_the_published_one() -> None:
    """T-I-19 (contract STO-3): 32 lower-case hex digits; equal to the source's MD5."""
    assert image_checks.md5_hex(sample_frame_bytes()) == SAMPLE_MD5


def test_md5_of_no_bytes_is_the_well_known_value() -> None:
    """Contract STO-3: md5_hex is plain MD5 (the value for empty input is public knowledge)."""
    assert image_checks.md5_hex(b"") == "d41d8cd98f00b204e9800998ecf8427e"


def test_real_frame_passes_the_image_check() -> None:
    """T-I-20 (contract STO-5): the real frame is a complete 1920 x 1080 JPEG."""
    check = image_checks.inspect_jpeg(sample_frame_bytes(), max_pixels=DEFAULT_MAX_PIXELS)

    assert check.ok is True
    assert (check.width, check.height) == (1920, 1080)
    assert check.reason is None


def test_changed_frame_is_another_valid_picture() -> None:
    """Contract TST-2: the changed variant decodes and has another MD5."""
    # Changed variant: the same picture saved again at another quality.
    changed_frame = changed_sample_frame()

    check = image_checks.inspect_jpeg(changed_frame, max_pixels=DEFAULT_MAX_PIXELS)

    assert check.ok is True
    assert (check.width, check.height) == (1920, 1080)
    assert image_checks.md5_hex(changed_frame) != SAMPLE_MD5


def test_cut_off_frame_cannot_be_decoded_but_its_size_is_known() -> None:
    """T-I-20 (contract STO-5): only the full decode finds a file that was cut off."""
    real_frame = sample_frame_bytes()
    # Broken variant: the first 60 % of the real frame.
    broken_cut_frame = real_frame[: len(real_frame) * 60 // 100]

    check = image_checks.inspect_jpeg(broken_cut_frame, max_pixels=DEFAULT_MAX_PIXELS)

    assert check.ok is False
    assert check.reason == "cannot be decoded: OSError"
    # The header was readable, so the size is known although the check failed.
    assert (check.width, check.height) == (1920, 1080)


def _png_bytes() -> bytes:
    """A small PNG picture made in memory: a real picture, but not a JPEG."""
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), (10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.parametrize(
    "broken_bytes",
    [
        pytest.param(b"<html><body>503 Service Unavailable</body></html>", id="html"),
        pytest.param(b'{"message": "not found"}', id="json"),
        pytest.param(b"", id="empty"),
        pytest.param(_png_bytes(), id="png"),
        pytest.param(b"\xff\xd8\xff", id="only-the-first-three-bytes-of-a-jpeg"),
        pytest.param(bytes(range(256)) * 4, id="arbitrary-bytes"),
    ],
)
def test_bytes_that_are_not_a_jpeg_fail_the_image_check(broken_bytes: bytes) -> None:
    """T-I-20 (contract STO-5, section 7.3): JPEG only; the check never raises."""
    check = image_checks.inspect_jpeg(broken_bytes, max_pixels=DEFAULT_MAX_PIXELS)

    assert check.ok is False
    assert check.reason == "not a jpeg"
    assert (check.width, check.height) == (None, None)


def test_pixel_limit_below_the_frame_size_refuses_it_before_decoding() -> None:
    """T-I-20 (contract STO-5): the pixel count is read from the header and refused."""
    check = image_checks.inspect_jpeg(sample_frame_bytes(), max_pixels=SAMPLE_PIXELS - 1)

    assert check.ok is False
    assert check.reason == "too many pixels"
    assert (check.width, check.height) == (1920, 1080)


def test_pixel_limit_equal_to_the_frame_size_accepts_it() -> None:
    """T-I-20 (contract STO-5): 'refused above IMAGE_MAX_PIXELS', so equal is accepted."""
    check = image_checks.inspect_jpeg(sample_frame_bytes(), max_pixels=SAMPLE_PIXELS)

    assert check.ok is True


def test_image_check_reason_is_one_of_the_fixed_texts() -> None:
    """Contract section 7.3: never a Pillow message (it can hold a memory address)."""
    real_frame = sample_frame_bytes()
    # Broken variants: cut at several places, and one with damaged bytes in the middle.
    broken_variants = [real_frame[:cut] for cut in (2, 100, 700, 5_000, 60_000)]
    broken_variants.append(real_frame[:2_000] + b"\x00" * 500 + real_frame[2_500:])

    for broken_frame in broken_variants:
        check = image_checks.inspect_jpeg(broken_frame, max_pixels=DEFAULT_MAX_PIXELS)
        if check.ok:
            continue
        assert check.reason is not None
        fixed = check.reason in ("not a jpeg", "too many pixels")
        class_name_only = check.reason.startswith("cannot be decoded: ") and (
            check.reason.removeprefix("cannot be decoded: ").isidentifier()
        )
        assert fixed or class_name_only
        assert "0x" not in check.reason


# ---------------------------------------------------------------------
# Added by the stabilise step (fault injection): the LAST check of STO-10.
# The key rules above stop "..", drive letters and backslashes. A folder link
# inside the image folder passes all of them; only the final "does the
# finished path lie inside the folder" check can stop it.
# ---------------------------------------------------------------------
def _make_folder_link(link: Path, target: Path) -> None:
    """Make 'link' a folder link to 'target': a symlink, or a Windows junction."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    try:
        # A junction is the Windows folder link that needs no special right.
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    except (ImportError, AttributeError, OSError):
        pytest.skip("this PC allows neither a symlink nor a junction")


def _remove_folder_link(link: Path) -> None:
    """Remove the link itself; the folder it points at is never touched."""
    if link.is_symlink():
        link.unlink()
    elif os.path.lexists(link):
        os.rmdir(link)


def test_a_folder_link_that_leads_out_of_the_image_folder_is_refused(tmp_path: Path) -> None:
    """Contract STO-10: the finished path must really lie inside the storage folder."""
    root = tmp_path / "images"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    secret_file = outside / "frame.jpg"
    secret_file.write_bytes(b"not an image of ours")
    link = root / "linked"
    _make_folder_link(link, outside)
    try:
        # The key itself looks harmless: plain parts, no "..", no drive letter.
        key = "linked/frame.jpg"
        assert (root / "linked" / "frame.jpg").resolve() == secret_file.resolve()

        # Rule (contract STO-10): every function that takes a key refuses it.
        with pytest.raises(StoragePathError):
            image_storage.resolve_storage_path(root, key)
        with pytest.raises(StoragePathError):
            image_storage.read_image(root, key, max_bytes=1_000_000)
        with pytest.raises(StoragePathError):
            image_storage.delete_image(root, key)
        with pytest.raises(StoragePathError):
            image_storage.save_image(root, "linked/new.jpg", b"bytes of a test")

        # Nothing outside the folder was read, changed, deleted or created.
        assert secret_file.read_bytes() == b"not an image of ours"
        assert sorted(path.name for path in outside.iterdir()) == ["frame.jpg"]
    finally:
        _remove_folder_link(link)


# ---------------------------------------------------------------------
# Added after the review of Phase 4: the fsync step of STO-9, and the name of
# the temporary file, which the retention sweep recognises (RET-11).
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "key",
    [
        KEY_2701,
        # A capture time with a sub-second part (STO-7).
        "2701/2026/11/14/2701_20261114T171608_250000Z.jpg",
    ],
)
def test_save_image_syncs_the_bytes_to_disk_before_the_file_gets_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    """Contract STO-9: flush, fsync, THEN the rename; the temporary name is the collector's own."""
    from app.services import image_retention

    steps: list[str] = []
    temporary_names: list[str] = []
    real_fsync = os.fsync
    real_replace = os.replace

    def watched_fsync(descriptor: int) -> None:
        steps.append("fsync")
        real_fsync(descriptor)

    def watched_replace(source: Any, target: Any) -> None:
        steps.append("replace")
        temporary_names.append(Path(source).name)
        real_replace(source, target)

    monkeypatch.setattr(os, "fsync", watched_fsync)
    monkeypatch.setattr(os, "replace", watched_replace)

    image_storage.save_image(tmp_path, key, b"bytes of a frame")

    # Without fsync a power cut right after the rename could leave a file with
    # the final name and no bytes in it.
    assert steps == ["fsync", "replace"]
    assert path_of(tmp_path, key).read_bytes() == b"bytes of a frame"
    # Rule (contract RET-11): retention sweeps ONLY files with this kind of name,
    # so the name save_image really uses must match its pattern.
    assert len(temporary_names) == 1
    assert image_retention._TEMP_FILE_NAME.fullmatch(temporary_names[0]) is not None
