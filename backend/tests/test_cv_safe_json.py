"""Tests of the one JSON reader of Phase 5 (contract section 4.11, JSON-1 to JSON-3).

Every file here is a MADE-UP test file in tmp_path. No database is used.
"""

import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from app.ml import safe_json
from app.ml.safe_json import JsonFileError

# The four fixed messages of JSON-2, typed from the contract.
FIXED_MESSAGES: frozenset[str] = frozenset(
    {
        "the file cannot be read",
        "the file is too large",
        "the file is not valid JSON",
        "the file has a duplicate key",
    }
)


def refused(path: Path, **kwargs: int) -> str:
    """Read the file, expect JsonFileError, check that the message holds no path part."""
    with pytest.raises(JsonFileError) as caught:
        safe_json.read_json_file(path, **kwargs)
    message = str(caught.value)
    assert message in FIXED_MESSAGES
    assert str(path.parent) not in message
    assert path.name not in message
    return message


def test_a_duplicate_key_is_refused(tmp_path: Path) -> None:
    """T-F-60 (JSON-1, JSON-2): the same key twice in one object."""
    madeup = tmp_path / "madeup_duplicate.json"
    madeup.write_text('{"a": {"proposed_for_insertion": false, "proposed_for_insertion": true}}')

    # Rule (contract JSON-1): object_pairs_hook raises on a duplicate key.
    assert refused(madeup) == "the file has a duplicate key"


@pytest.mark.parametrize("madeup_text", ['{"x": NaN}', '{"x": Infinity}', "[-Infinity]", "[1e999]"])
def test_nan_and_infinity_are_refused(tmp_path: Path, madeup_text: str) -> None:
    """T-F-60 (JSON-1): NaN and Infinity (also a number too large for a float) are refused."""
    madeup = tmp_path / "madeup_nan.json"
    madeup.write_text(madeup_text)

    assert refused(madeup) == "the file is not valid JSON"


def test_nesting_200000_deep_is_refused(tmp_path: Path) -> None:
    """T-F-60 (JSON-2): a RecursionError becomes JsonFileError."""
    madeup = tmp_path / "madeup_deep.json"
    madeup.write_text("[" * 200_000 + "]" * 200_000)

    assert refused(madeup) == "the file is not valid JSON"


def test_invalid_utf8_is_refused(tmp_path: Path) -> None:
    """T-F-60 (JSON-2): a UnicodeDecodeError becomes JsonFileError with a fixed message."""
    madeup = tmp_path / "madeup_latin1.json"
    madeup.write_bytes(b'{"name": "caf\xe9"}')

    refused(madeup)


def test_a_file_over_max_bytes_is_refused(tmp_path: Path) -> None:
    """T-F-60 (JSON-1): the size is checked before reading."""
    madeup = tmp_path / "madeup_big.json"
    madeup.write_text('{"a": "' + "x" * 100 + '"}')

    assert refused(madeup, max_bytes=50) == "the file is too large"


def test_the_default_limit_is_five_million_bytes(tmp_path: Path) -> None:
    """T-F-60 (section 4.11): MAX_JSON_BYTES = 5_000_000; one byte more is refused."""
    madeup = tmp_path / "madeup_limit.json"
    madeup.write_bytes(b" " * 5_000_001)

    assert safe_json.MAX_JSON_BYTES == 5_000_000
    assert refused(madeup) == "the file is too large"


def test_a_folder_is_refused(tmp_path: Path) -> None:
    """T-F-60 (JSON-1): not a regular file."""
    madeup = tmp_path / "madeup_folder.json"
    madeup.mkdir()

    assert refused(madeup) == "the file cannot be read"


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    """T-F-60 (JSON-2): an OSError becomes JsonFileError."""
    assert refused(tmp_path / "madeup_missing.json") == "the file cannot be read"


def test_text_that_is_not_json_is_refused(tmp_path: Path) -> None:
    """T-F-60 (JSON-2): a JSONDecodeError becomes JsonFileError; no piece of the file leaks."""
    madeup = tmp_path / "madeup_broken.json"
    madeup.write_text('{"secret_looking_text": ')

    message = refused(madeup)

    assert message == "the file is not valid JSON"
    assert "secret_looking_text" not in message


def test_a_valid_file_returns_its_value(tmp_path: Path) -> None:
    """T-F-60 (JSON-1): a valid file gives the parsed value."""
    madeup_value = {"a": [1, 2.5, None, True, "text"], "b": {"c": -3}}
    madeup = tmp_path / "madeup_valid.json"
    madeup.write_text(json.dumps(madeup_value), encoding="utf-8")

    assert safe_json.read_json_file(madeup) == madeup_value


def test_parse_json_text_uses_the_same_rules() -> None:
    """T-F-60 (JSON-1): parse_json_text refuses a duplicate key and NaN; parses valid text."""
    with pytest.raises(JsonFileError):
        safe_json.parse_json_text('{"a": 1, "a": 2}')
    with pytest.raises(JsonFileError):
        safe_json.parse_json_text("[NaN]")

    assert safe_json.parse_json_text('{"a": [1, 2]}') == {"a": [1, 2]}


def test_json_file_error_is_a_value_error() -> None:
    """Section 4.11: callers may catch ValueError."""
    assert issubclass(JsonFileError, ValueError)


# ---------------------------------------------------------------------
# Changes after the review (contract section 21, "Review 5", R5-16)
# ---------------------------------------------------------------------
class ReadSpy:
    """A file handle that records the size asked for by every read()."""

    def __init__(self, handle: Any, sizes: list[int]) -> None:
        self._handle = handle
        self._sizes = sizes

    def __enter__(self) -> "ReadSpy":
        return self

    def __exit__(self, *exc: object) -> None:
        self._handle.close()

    def read(self, size: int = -1) -> bytes:
        self._sizes.append(size)
        return self._handle.read(size)


def spy_on_reads(monkeypatch: pytest.MonkeyPatch, *, reported_size: int | None = None) -> list[int]:
    """Record every read() size of read_json_file; optionally make stat() report another size
    (made-up: the file 'grew' after stat())."""
    sizes: list[int] = []
    real_open = Path.open
    real_stat = Path.stat

    def fake_open(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        return ReadSpy(real_open(self, mode, *args, **kwargs), sizes)

    def fake_stat(self: Path, *args: Any, **kwargs: Any) -> os.stat_result:
        real = real_stat(self, *args, **kwargs)
        if reported_size is None:
            return real
        values = list(real)
        values[stat.ST_SIZE] = reported_size
        return os.stat_result(values)

    monkeypatch.setattr(Path, "open", fake_open)
    monkeypatch.setattr(Path, "stat", fake_stat)
    return sizes


def test_a_small_file_is_read_without_a_buffer_of_max_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JSON-1 (R5-16): a small file is read with its own size plus one byte, never with a
    request of max_bytes + 1 (which made Python allocate 5 MB per file)."""
    madeup = tmp_path / "madeup_small.json"
    madeup.write_text('{"a": 1}', encoding="utf-8")
    sizes = spy_on_reads(monkeypatch)

    assert safe_json.read_json_file(madeup) == {"a": 1}
    assert sizes == [len('{"a": 1}') + 1]


def test_a_file_that_grew_after_stat_is_read_to_its_end_or_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JSON-1 (R5-16): when stat() reported fewer bytes than the file holds, the rest is
    read in blocks; the max_bytes limit still holds."""
    madeup = tmp_path / "madeup_grown.json"
    text = '{"a": "' + "x" * 100 + '"}'
    madeup.write_text(text, encoding="utf-8")
    sizes = spy_on_reads(monkeypatch, reported_size=10)

    assert safe_json.read_json_file(madeup) == {"a": "x" * 100}
    assert sizes[0] == 11
    assert max(sizes) <= 65_536
    assert refused(madeup, max_bytes=50) == "the file is too large"
