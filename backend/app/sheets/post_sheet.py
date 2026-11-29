r"""Post a typed paper sheet to the API, one row at a time (Phase 6 contract, section 7).

A field surveyor writes waiting times or throughput counts on paper. The
sheet is later typed into a CSV file (saved as "CSV UTF-8") and posted from
the project root with:

    .\.venv\Scripts\python.exe scripts\post_sheet.py waits --file sheet.csv --email EMAIL
    .\.venv\Scripts\python.exe scripts\post_sheet.py throughput --file counts.csv --email EMAIL

What it does, in order:

1. Checks the API address: plain http is allowed only for this PC
   (127.0.0.1, localhost, ::1), because the password and the token would
   otherwise cross the network in clear text (SHEET-1).
2. Reads the sheet. The header must hold exactly the columns of the kind, in
   any order. A row that cannot be converted is marked "invalid" and is not
   sent (SHEET-3, SHEET-4). Local times are Singapore time.
3. Asks for the password with a hidden prompt (never an argument), logs in,
   and checks that the account is a field_surveyor (SHEET-2, SHEET-5).
4. Posts each row through the same endpoints as the app (SHEET-6). Busy or
   unreachable servers are retried; a refusal (4xx) is never retried.
5. Writes a result CSV with one line per sheet row and prints a summary
   (SHEET-7, SHEET-8). Posting the same sheet again is harmless: rows that
   are already stored answer 200 and are reported as "already_stored".

The password and the access token are never printed, logged or written.
Exit codes: 0 every row stored or already stored; 1 some row refused,
invalid, different or failed; 2 refused before or during the run (bad
address, bad sheet, wrong login, wrong role, a 403); 3 the API could not be
reached.
"""

import argparse
import csv
import getpass
import io
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, get_args
from urllib.parse import urlsplit

import httpx

from app.ml.ground_truth import SINGAPORE
from app.services.http_client import Sleep, UtcNow

WAIT_SHEET_COLUMNS: Final[tuple[str, ...]] = (
    "location_code",
    "direction",
    "travel_mode",
    "queue_joined_local",
    "cleared_local",
    "queue_tail",
    "lanes_open",
    "notes",
)
THROUGHPUT_SHEET_COLUMNS: Final[tuple[str, ...]] = (
    "location_code",
    "direction",
    "travel_mode",
    "count_start_local",
    "period_seconds",
    "vehicles_counted",
    "lanes_open",
    "notes",
)
RESULT_COLUMNS: Final[tuple[str, ...]] = (
    "line",
    "location_code",
    "direction",
    "travel_mode",
    "time_local",
    "outcome",
    "http_status",
    "id",
    "quality_status",
    "error_code",
    "detail",
)
LOCAL_TIME_FORMATS: Final[tuple[str, ...]] = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")
DEFAULT_API_URL: Final[str] = "http://127.0.0.1:8000"
RETRY_STATUSES: Final[frozenset[int]] = frozenset({502, 503, 504})
MAX_ATTEMPTS: Final[int] = 4
Outcome = Literal[
    "stored",
    "already_stored",
    "already_stored_different",
    "refused",
    "invalid",
    "error",
    "not_sent",
]

# Seconds to wait before the 2nd, 3rd and 4th attempt (SHEET-6).
RETRY_WAITS_SECONDS: Final[tuple[float, ...]] = (0.5, 1.0, 2.0)
# Seconds one HTTP request may take before it counts as a transport error.
REQUEST_TIMEOUT_SECONDS: Final[float] = 30.0
# Hosts for which plain http is allowed: this PC only.
LOCAL_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "localhost", "::1"})

LOGIN_PATH: Final[str] = "/api/v1/auth/login"
ME_PATH: Final[str] = "/api/v1/auth/me"
POST_PATHS: Final[dict[str, str]] = {
    "waits": "/api/v1/observations",
    "throughput": "/api/v1/observations/throughput",
}
SHEET_COLUMNS: Final[dict[str, tuple[str, ...]]] = {
    "waits": WAIT_SHEET_COLUMNS,
    "throughput": THROUGHPUT_SHEET_COLUMNS,
}
SURVEYOR_ROLE: Final[str] = "field_surveyor"

# Exit codes (the same numbers as every other command of the project).
EXIT_OK: Final[int] = 0
EXIT_ERROR: Final[int] = 1
EXIT_REFUSED: Final[int] = 2
EXIT_UNREACHABLE: Final[int] = 3

# Words written to the result's error_code column for problems found here
# rather than by the API.
TRANSPORT_ERROR: Final[str] = "transport_error"
LOGIN_FAILED: Final[str] = "login_failed"

_WHOLE_NUMBER: Final[re.Pattern[str]] = re.compile(r"[0-9]{1,9}")
_REFUSED_STATUSES: Final[frozenset[int]] = frozenset({403, 409, 422, 429})


class SheetError(Exception):
    """The sheet cannot be used at all (exit 2). The message is ASCII and holds no secret."""


class LoginFailed(Exception):
    """Logging in or checking the account failed. exit_code is 2 (refused) or 3 (unreachable)."""

    def __init__(self, message: str, exit_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code


@dataclass(frozen=True, slots=True)
class SheetRow:
    """One data row of the sheet, converted to the JSON body of its request."""

    line: int  # the CSV line number (header = 1)
    payload: dict[str, Any] | None  # the JSON body, None when the row is invalid
    problem: str | None  # why the row is invalid (ASCII), None when valid
    location_code: str
    direction: str
    travel_mode: str
    time_local: str  # the queue-join or count-start text as typed


class _RowProblem(Exception):
    """A cell of one row cannot be converted; the row becomes invalid."""


# ---------------------------------------------------------------------
# Reading the sheet (SHEET-3, SHEET-4)
# ---------------------------------------------------------------------
def _ascii(text: str) -> str:
    """The text with every non-ASCII character replaced by '?', for messages."""
    return text.encode("ascii", "replace").decode("ascii")


def _required_text(values: dict[str, str], column: str) -> str:
    """The stripped cell; a _RowProblem when it is empty."""
    value = values.get(column, "").strip()
    if not value:
        raise _RowProblem(f"{column} is empty")
    return value


def _local_time(values: dict[str, str], column: str) -> str:
    """A Singapore local time cell as ISO 8601 with its offset, e.g. 2026-11-20T07:15:30+08:00."""
    text = _required_text(values, column)
    for time_format in LOCAL_TIME_FORMATS:
        try:
            naive = datetime.strptime(text, time_format)
        except ValueError:
            continue
        return naive.replace(tzinfo=SINGAPORE).isoformat()
    raise _RowProblem(f"{column} is not a time like 2026-11-20 07:15:30")


def _whole_number(values: dict[str, str], column: str, *, required: bool) -> int | None:
    """A cell of digits only as an int; None for an empty optional cell."""
    text = values.get(column, "").strip()
    if not text:
        if required:
            raise _RowProblem(f"{column} is empty")
        return None
    if not _WHOLE_NUMBER.fullmatch(text):
        raise _RowProblem(f"{column} is not a whole number")
    return int(text)


def _wait_payload(values: dict[str, str]) -> dict[str, Any]:
    """The body of POST /observations for one field timing (SHEET-4).

    queue_tail, lanes_open and notes stay in the CSV only (ml_plan 5).
    """
    return {
        "checkpoint": _required_text(values, "location_code"),
        "direction": _required_text(values, "direction"),
        "travel_mode": _required_text(values, "travel_mode"),
        "observed_at": _local_time(values, "queue_joined_local"),
        "cleared_at": _local_time(values, "cleared_local"),
    }


def _throughput_payload(values: dict[str, str]) -> dict[str, Any]:
    """The body of POST /observations/throughput for one count (SHEET-4); notes stay in the CSV."""
    return {
        "checkpoint": _required_text(values, "location_code"),
        "direction": _required_text(values, "direction"),
        "travel_mode": _required_text(values, "travel_mode"),
        "observed_at": _local_time(values, "count_start_local"),
        "period_seconds": _whole_number(values, "period_seconds", required=True),
        "vehicles_counted": _whole_number(values, "vehicles_counted", required=True),
        "lanes_open": _whole_number(values, "lanes_open", required=False),
    }


def _check_header(names: list[str], columns: tuple[str, ...]) -> None:
    """SheetError unless the header holds exactly these columns, each once, in any order."""
    missing = [column for column in columns if column not in names]
    extra = sorted({name for name in names if name not in columns})
    repeated = sorted({name for name in names if names.count(name) > 1})
    if not (missing or extra or repeated):
        return
    parts = [f"the header must hold exactly the columns {', '.join(columns)}"]
    if missing:
        parts.append(f"missing: {', '.join(missing)}")
    if extra:
        parts.append(f"not allowed: {', '.join(_ascii(name) or '(empty)' for name in extra)}")
    if repeated:
        parts.append(f"repeated: {', '.join(_ascii(name) for name in repeated)}")
    raise SheetError("; ".join(parts))


def read_sheet(path: Path, kind: Literal["waits", "throughput"]) -> list[SheetRow]:
    """Read and convert every data row of the sheet.

    Raises SheetError (the whole sheet is refused) for a missing file, a file
    that is not UTF-8, or a header that does not hold exactly the columns of
    the kind. A row that cannot be converted is returned with payload None and
    the reason in problem. Empty lines are skipped.
    """
    if kind not in SHEET_COLUMNS:
        raise ValueError("kind must be 'waits' or 'throughput'")
    columns = SHEET_COLUMNS[kind]
    time_column = "queue_joined_local" if kind == "waits" else "count_start_local"
    build_payload = _wait_payload if kind == "waits" else _throughput_payload

    try:
        # utf-8-sig accepts the byte-order mark Excel writes; newline="" is
        # what the csv module needs.
        with path.open(encoding="utf-8-sig", newline="") as handle:
            text = handle.read()
    except UnicodeDecodeError:
        raise SheetError("the sheet is not UTF-8: save the sheet as CSV UTF-8") from None
    except FileNotFoundError:
        raise SheetError("the sheet file does not exist") from None
    except OSError:
        raise SheetError("the sheet file cannot be read") from None

    reader = csv.reader(io.StringIO(text, newline=""), delimiter=",")
    header: list[str] | None = None
    rows: list[SheetRow] = []
    last_line = 0
    try:
        for cells in reader:
            first_line = last_line + 1  # the line on which this record starts
            last_line = reader.line_num
            if not cells or all(not cell.strip() for cell in cells):
                continue  # an empty line
            if header is None:
                header = [cell.strip() for cell in cells]
                _check_header(header, columns)
                continue
            values = dict(zip(header, cells, strict=False))
            location_code = values.get("location_code", "").strip()
            direction = values.get("direction", "").strip()
            travel_mode = values.get("travel_mode", "").strip()
            time_local = values.get(time_column, "")
            payload: dict[str, Any] | None = None
            problem: str | None = None
            if len(cells) != len(header):
                problem = f"the row has {len(cells)} cells, the header has {len(header)}"
            else:
                try:
                    payload = build_payload(values)
                except _RowProblem as exc:
                    problem = str(exc)
            rows.append(
                SheetRow(
                    line=first_line,
                    payload=payload,
                    problem=problem,
                    location_code=location_code,
                    direction=direction,
                    travel_mode=travel_mode,
                    time_local=time_local,
                )
            )
    except csv.Error:
        # For example a cell longer than the csv module's field limit.
        raise SheetError(
            f"line {reader.line_num}: the sheet is not a valid CSV file "
            "(save the sheet as CSV UTF-8)"
        ) from None
    if header is None:
        raise SheetError("the sheet is empty: the first line must be the header")
    return rows


# ---------------------------------------------------------------------
# Talking to the API (SHEET-5, SHEET-6)
# ---------------------------------------------------------------------
def _send(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    sleep: Sleep,
    json_body: dict[str, Any] | None = None,
    token: str | None = None,
) -> httpx.Response:
    """One request, retried after a transport error or a 502/503/504 (SHEET-6).

    At most MAX_ATTEMPTS attempts with the waits of RETRY_WAITS_SECONDS in
    between. A 4xx is never retried. After the last attempt a transport error
    propagates as httpx.TransportError; a busy status is returned.
    """
    headers = {"Authorization": f"Bearer {token}"} if token is not None else None
    for attempt in range(MAX_ATTEMPTS):
        last_attempt = attempt == MAX_ATTEMPTS - 1
        try:
            response = client.request(method, path, json=json_body, headers=headers)
        except httpx.TransportError:
            if last_attempt:
                raise
            sleep(RETRY_WAITS_SECONDS[attempt])
            continue
        if response.status_code in RETRY_STATUSES and not last_attempt:
            sleep(RETRY_WAITS_SECONDS[attempt])
            continue
        return response
    raise AssertionError("unreachable: the loop always returns or raises")


def _json_object(response: httpx.Response) -> dict[str, Any]:
    """The JSON body as a dict, or an empty dict when it is not a JSON object."""
    try:
        value = response.json()
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _error_parts(response: httpx.Response) -> tuple[str, str]:
    """(error code, detail types joined by '|') of an error answer of the API."""
    error = _json_object(response).get("error")
    if not isinstance(error, dict):
        return "", ""
    code = error.get("code")
    details = error.get("details")
    types: list[str] = []
    if isinstance(details, list):
        for item in details:
            if isinstance(item, dict) and isinstance(item.get("type"), str):
                types.append(item["type"])
    return (code if isinstance(code, str) else ""), "|".join(types)


def log_in(client: httpx.Client, *, email: str, password: str, sleep: Sleep) -> str:
    """POST /auth/login and return the access token; LoginFailed when that is not possible."""
    try:
        response = _send(
            client,
            "POST",
            LOGIN_PATH,
            sleep=sleep,
            json_body={"email": email, "password": password},
        )
    except httpx.TransportError:
        raise LoginFailed("the API cannot be reached", EXIT_UNREACHABLE) from None
    if response.status_code == 401:
        raise LoginFailed("the e-mail address or the password is wrong", EXIT_REFUSED)
    token = _json_object(response).get("access_token")
    if response.status_code != 200 or not isinstance(token, str) or not token:
        raise LoginFailed(f"the login was refused (HTTP {response.status_code})", EXIT_REFUSED)
    return token


def check_role(client: httpx.Client, *, token: str, sleep: Sleep) -> None:
    """GET /auth/me; LoginFailed unless the account is a field_surveyor (SHEET-5)."""
    try:
        response = _send(client, "GET", ME_PATH, sleep=sleep, token=token)
    except httpx.TransportError:
        raise LoginFailed("the API cannot be reached", EXIT_UNREACHABLE) from None
    role = _json_object(response).get("role")
    if response.status_code != 200 or role != SURVEYOR_ROLE:
        raise LoginFailed(
            "this account is not a field_surveyor; run the role statement of README.md",
            EXIT_REFUSED,
        )


def _same_instant(first: Any, second: Any) -> bool:
    """True when both are ISO 8601 texts of the same moment."""
    if not isinstance(first, str) or not isinstance(second, str):
        return False
    try:
        return datetime.fromisoformat(first) == datetime.fromisoformat(second)
    except ValueError:
        return False


def _result(row: SheetRow, outcome: Outcome, **values: str) -> dict[str, str]:
    """One line of the result file, every column a string."""
    line = {
        "line": str(row.line),
        "location_code": row.location_code,
        "direction": row.direction,
        "travel_mode": row.travel_mode,
        "time_local": row.time_local,
        "outcome": outcome,
        "http_status": "",
        "id": "",
        "quality_status": "",
        "error_code": "",
        "detail": "",
    }
    line.update(values)
    return {column: line[column] for column in RESULT_COLUMNS}


def _answer_result(row: SheetRow, kind: str, response: httpx.Response) -> dict[str, str]:
    """The result line for an answer of the API (SHEET-7)."""
    status = response.status_code
    if status in (200, 201):
        body = _json_object(response)
        row_id = body.get("id")
        quality_status = body.get("quality_status")
        found: dict[str, str] = {
            "http_status": str(status),
            "id": "" if row_id is None else str(row_id),
            "quality_status": quality_status if isinstance(quality_status, str) else "",
        }
        if status == 201:
            return _result(row, "stored", **found)
        same = True
        if kind == "waits":
            assert row.payload is not None
            same = body.get("travel_mode") == row.payload["travel_mode"] and _same_instant(
                body.get("cleared_at"), row.payload["cleared_at"]
            )
        if same:
            return _result(row, "already_stored", **found)
        return _result(
            row,
            "already_stored_different",
            detail="the slot holds other values: check the paper sheet",
            **found,
        )
    error_code, types = _error_parts(response)
    if status in _REFUSED_STATUSES:
        return _result(row, "refused", http_status=str(status), error_code=error_code, detail=types)
    return _result(
        row, "error", http_status=str(status), error_code=error_code, detail=f"HTTP {status}"
    )


def post_rows(
    client: httpx.Client,
    rows: Sequence[SheetRow],
    *,
    kind: str,
    login: Callable[[], str],
    sleep: Sleep = time.sleep,
) -> list[dict[str, str]]:
    """Post every valid row, one at a time, and return one result line per row (SHEET-6).

    login() is called for the token before the first row is sent and once
    more after a 401, then that row is sent once more. A 403, a second 401, a
    failed new login, or a transport error after the last attempt stops the
    run: the rows after it get "not_sent". Invalid rows are never sent.
    """
    if kind not in POST_PATHS:
        raise ValueError("kind must be 'waits' or 'throughput'")
    path = POST_PATHS[kind]
    results: list[dict[str, str]] = []
    token: str | None = None
    stopped = False

    for row in rows:
        if row.payload is None:
            results.append(_result(row, "invalid", detail=row.problem or "invalid row"))
            continue
        if stopped:
            results.append(_result(row, "not_sent"))
            continue
        try:
            if token is None:
                token = login()
            response = _send(client, "POST", path, sleep=sleep, json_body=row.payload, token=token)
            if response.status_code == 401:
                token = login()
                response = _send(
                    client, "POST", path, sleep=sleep, json_body=row.payload, token=token
                )
        except LoginFailed as exc:
            stopped = True
            code = TRANSPORT_ERROR if exc.exit_code == EXIT_UNREACHABLE else LOGIN_FAILED
            results.append(_result(row, "error", error_code=code, detail=exc.message))
            continue
        except httpx.TransportError as exc:
            stopped = True
            results.append(
                _result(row, "error", error_code=TRANSPORT_ERROR, detail=type(exc).__name__)
            )
            continue

        line = _answer_result(row, kind, response)
        if response.status_code in (401, 403):
            # 403: the demonstration API, entry closed, or the role was taken
            # away. A second 401: the new login did not help. Either way the
            # next rows would be refused too.
            stopped = True
        results.append(line)
    return results


# ---------------------------------------------------------------------
# The command (SHEET-1, SHEET-8)
# ---------------------------------------------------------------------
def exit_code_for(results: Sequence[dict[str, str]]) -> int:
    """The exit code of a finished run (SHEET-6, SHEET-8)."""
    if any(line["error_code"] == TRANSPORT_ERROR for line in results):
        return EXIT_UNREACHABLE
    if any(
        line["http_status"] in ("401", "403") or line["error_code"] == LOGIN_FAILED
        for line in results
    ):
        return EXIT_REFUSED
    if all(line["outcome"] in ("stored", "already_stored") for line in results):
        return EXIT_OK
    return EXIT_ERROR


def check_api_url(api_url: str) -> str | None:
    """None when the address may be used, else the reason it is refused (SHEET-1)."""
    try:
        parts = urlsplit(api_url)
        host = parts.hostname
    except ValueError:
        return "the API address is not valid"
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https") or not host:
        return "the API address must start with http:// or https:// and name a host"
    if scheme == "http" and host.lower() not in LOCAL_HOSTS:
        return "use https for another host (plain http is allowed for this PC only)"
    return None


def default_result_path(sheet: Path, at: datetime) -> Path:
    """<stem>.result-<YYYYmmdd-HHMMSS Singapore time>.csv next to the sheet."""
    stamp = at.astimezone(SINGAPORE).strftime("%Y%m%d-%H%M%S")
    return sheet.with_name(f"{sheet.stem}.result-{stamp}.csv")


def write_results(path: Path, results: Sequence[dict[str, str]]) -> None:
    """Write the result CSV atomically: a temporary file in the same folder, then a rename."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=RESULT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(results)
    folder = path.parent
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(buffer.getvalue())
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _print_summary(results: Sequence[dict[str, str]]) -> None:
    """Print how many rows ended in each outcome."""
    counts = {outcome: 0 for outcome in get_args(Outcome)}
    for line in results:
        counts[line["outcome"]] += 1
    print(f"rows read: {len(results)}")
    print(f"stored: {counts['stored']}")
    print(f"already stored: {counts['already_stored']}")
    print(f"already stored with other values: {counts['already_stored_different']}")
    print(f"refused: {counts['refused']}")
    print(f"invalid: {counts['invalid']}")
    print(f"error: {counts['error']}")
    print(f"not sent: {counts['not_sent']}")


def _parser() -> argparse.ArgumentParser:
    """The command-line options of SHEET-1."""
    parser = argparse.ArgumentParser(
        prog="post_sheet",
        description="Post a typed paper sheet (CSV UTF-8) to the API, one row at a time. "
        "The password is asked for; it is never an argument.",
    )
    parser.add_argument("kind", choices=("waits", "throughput"), help="the kind of sheet")
    parser.add_argument("--file", required=True, type=Path, help="the CSV file of the sheet")
    parser.add_argument("--email", required=True, help="the e-mail of the field_surveyor account")
    parser.add_argument(
        "--api-url", default=DEFAULT_API_URL, help=f"the API address (default {DEFAULT_API_URL})"
    )
    parser.add_argument(
        "--result",
        type=Path,
        default=None,
        help="the result CSV (default: next to the sheet, <name>.result-<time>.csv)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="read and check the sheet and print what would be posted; nothing is sent",
    )
    return parser


def _dry_run(rows: Sequence[SheetRow]) -> int:
    """Print each row's request body or its problem; no network, no password."""
    for row in rows:
        if row.payload is None:
            print(f"line {row.line}: invalid: {row.problem}")
        else:
            print(f"line {row.line}: would post {json.dumps(row.payload, sort_keys=True)}")
    invalid = sum(1 for row in rows if row.payload is None)
    print(f"rows read: {len(rows)}; valid: {len(rows) - invalid}; invalid: {invalid}")
    return EXIT_OK if invalid == 0 else EXIT_ERROR


def _same_file(first: Path, second: Path) -> bool:
    """True when the two paths name the same file (compared after resolving them)."""
    try:
        return first.resolve() == second.resolve()
    except OSError:
        return False


def main(
    argv: Sequence[str] | None = None,
    *,
    client_factory: Callable[..., httpx.Client] = httpx.Client,
    password_prompt: Callable[[str], str] = getpass.getpass,
    now: UtcNow = lambda: datetime.now(UTC),
    sleep: Sleep = time.sleep,
) -> int:
    """Run the command; return the exit code (0, 1, 2 or 3)."""
    try:
        arguments = _parser().parse_args(argv)
    except SystemExit as exc:  # argparse already printed the reason
        return exc.code if isinstance(exc.code, int) else EXIT_REFUSED

    refusal = check_api_url(arguments.api_url)
    if refusal is not None:
        print(f"refused: {refusal}", file=sys.stderr)
        return EXIT_REFUSED

    try:
        rows = read_sheet(arguments.file, arguments.kind)
    except SheetError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED

    if arguments.dry_run:
        return _dry_run(rows)

    result_path: Path = arguments.result or default_result_path(arguments.file, now())
    if _same_file(result_path, arguments.file):
        print("refused: --result must not be the sheet itself", file=sys.stderr)
        return EXIT_REFUSED
    password = password_prompt("Password: ")
    # trust_env=False: no proxy from the environment or the Windows settings may
    # see the password, even for http://127.0.0.1 (SHEET-1).
    client = client_factory(
        base_url=arguments.api_url, timeout=REQUEST_TIMEOUT_SECONDS, trust_env=False
    )
    try:
        try:
            first_token = log_in(client, email=arguments.email, password=password, sleep=sleep)
            check_role(client, token=first_token, sleep=sleep)
        except LoginFailed as exc:
            print(f"refused: {exc.message}", file=sys.stderr)
            return exc.exit_code

        # The token of the role check is used for the first row; every later
        # call of login() logs in again with the same password (after a 401).
        unused_tokens = [first_token]

        def login() -> str:
            if unused_tokens:
                return unused_tokens.pop()
            return log_in(client, email=arguments.email, password=password, sleep=sleep)

        results = post_rows(client, rows, kind=arguments.kind, login=login, sleep=sleep)
    finally:
        # A client from a caller's own factory is left open: the caller may
        # still use it (the tests pass the application's test client).
        if client_factory is httpx.Client:
            client.close()

    for line in results:
        if line["outcome"] not in ("stored", "already_stored"):
            parts = (line["outcome"], line["error_code"], line["detail"])
            print(f"line {line['line']}: " + " ".join(str(part) for part in parts if part))
    _print_summary(results)
    try:
        write_results(result_path, results)
    except OSError:
        print("error: the result file could not be written", file=sys.stderr)
        return max(exit_code_for(results), EXIT_ERROR)
    print(f"result file: {result_path}")
    return exit_code_for(results)


if __name__ == "__main__":
    raise SystemExit(main())
