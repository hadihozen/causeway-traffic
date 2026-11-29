"""One careful reader for every JSON file of Phase 5 (contract section 4.11, JSON-1 to JSON-3).

Region files, detector version files, label-pool sidecars, label files,
manifests and reports are all read through read_json_file(). It refuses:

- a path that is not a regular file, or a file larger than max_bytes
  (checked before reading, so a huge file is never loaded);
- text that is not UTF-8 or not valid JSON;
- an object with the same key twice (a reviewer reading a diff could miss a
  second "proposed_for_insertion": true in one object);
- NaN and Infinity, which are not JSON numbers at all;
- nesting so deep that the parser runs out of stack (RecursionError).

Every refusal is a JsonFileError with one of four fixed messages. The message
never contains the path or any part of the file, so it is safe to print and
to log. Standard library only.
"""

import json
import math
import stat
from pathlib import Path
from typing import Any, Final

MAX_JSON_BYTES: Final[int] = 5_000_000
# Block size for the rest of a file that grew after stat() (read_json_file).
_GROWN_BLOCK_BYTES: Final[int] = 65_536

# The four fixed messages (JSON-2).
MESSAGE_CANNOT_READ: Final[str] = "the file cannot be read"
MESSAGE_TOO_LARGE: Final[str] = "the file is too large"
MESSAGE_NOT_JSON: Final[str] = "the file is not valid JSON"
MESSAGE_DUPLICATE_KEY: Final[str] = "the file has a duplicate key"


class JsonFileError(ValueError):
    """A JSON file cannot be read or parsed. The message is fixed and holds no path."""


class _DuplicateKeyError(ValueError):
    """Raised inside the parser when one object holds the same key twice."""


def _refuse_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build a dict from the (key, value) pairs of one object; refuse a repeated key."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError(MESSAGE_DUPLICATE_KEY)
        result[key] = value
    return result


def _refuse_constant(name: str) -> Any:
    """Called by the parser for NaN, Infinity and -Infinity: always refuse."""
    raise ValueError(MESSAGE_NOT_JSON)


def _finite_float(text: str) -> float:
    """Parse a JSON number with a fraction or exponent; refuse one too large for a float.

    "1e999" would otherwise become infinity without any error.
    """
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(MESSAGE_NOT_JSON)
    return value


def parse_json_text(text: str) -> Any:
    """Parse JSON text with the rules of this module; JsonFileError on any problem."""
    try:
        return json.loads(
            text,
            object_pairs_hook=_refuse_duplicate_keys,
            parse_constant=_refuse_constant,
            parse_float=_finite_float,
        )
    except _DuplicateKeyError:
        raise JsonFileError(MESSAGE_DUPLICATE_KEY) from None
    except (ValueError, RecursionError, TypeError):
        # ValueError includes json.JSONDecodeError. "from None" drops the
        # original error, whose text quotes a piece of the file.
        raise JsonFileError(MESSAGE_NOT_JSON) from None


def read_json_file(path: Path, *, max_bytes: int = MAX_JSON_BYTES) -> Any:
    """Read one UTF-8 JSON file and return its value; JsonFileError on any problem."""
    try:
        status = path.stat()
    except OSError:
        raise JsonFileError(MESSAGE_CANNOT_READ) from None
    if not stat.S_ISREG(status.st_mode):
        # A folder, a device or anything else that is not a plain file.
        raise JsonFileError(MESSAGE_CANNOT_READ)
    if status.st_size > max_bytes:
        raise JsonFileError(MESSAGE_TOO_LARGE)
    try:
        with path.open("rb") as handle:
            # Read what stat() reported plus one byte, not max_bytes + 1 at
            # once: Python allocates the whole requested size, which made every
            # small file cost a 5 MB buffer. If the file grew after stat(), the
            # rest is read in blocks up to max_bytes + 1, so the size limit
            # still holds without reading a huge file whole.
            data = handle.read(status.st_size + 1)
            if len(data) > status.st_size:
                parts = [data]
                total = len(data)
                while total <= max_bytes:
                    block = handle.read(min(_GROWN_BLOCK_BYTES, max_bytes + 1 - total))
                    if not block:
                        break
                    parts.append(block)
                    total += len(block)
                data = b"".join(parts)
    except OSError:
        raise JsonFileError(MESSAGE_CANNOT_READ) from None
    if len(data) > max_bytes:
        raise JsonFileError(MESSAGE_TOO_LARGE)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise JsonFileError(MESSAGE_NOT_JSON) from None
    return parse_json_text(text)
