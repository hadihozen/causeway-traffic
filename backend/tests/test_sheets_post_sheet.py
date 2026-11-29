"""The paper-sheet helper app.sheets.post_sheet (Phase 6 contract, section 7).

A field surveyor's paper sheet is typed into a CSV file and posted to the API
row by row. What is checked here:

- T-O-70 (SHEET-3): the header must hold exactly the columns of the kind; a
  byte-order mark is accepted; a file that is not UTF-8 is refused; a row with
  a missing or an extra cell is "invalid".
- T-O-71 (SHEET-4): local Singapore times become ISO texts with +08:00; the
  two request shapes; an empty lanes_open is null; queue_tail and notes are
  never sent.
- T-O-72 (SHEET-2): the password comes only from the prompt and appears
  nowhere (stdout, stderr, log, result file), nor does the token; --dry-run
  makes no request and asks for no password.
- T-O-73 (SHEET-1, SHEET-5): wrong login and wrong role stop the run with
  exit 2; plain http to another host is refused before the prompt.
- T-O-74 (SHEET-6): retries, a new login after a 401, a 403 stops the run,
  transport errors to the last attempt give exit 3.
- T-O-75 (SHEET-7, SHEET-8): outcomes, the result columns, exit codes.
- T-O-76: the wrapper scripts/post_sheet.py.
- T-O-77 (db, SHEET-9): end to end against the application's TestClient.

No test uses the network: the API is a fake behind httpx.MockTransport (TST6-5),
except T-O-77, which uses the application itself through its TestClient. No
test sleeps: "sleep" is a recorder. Every sheet is a MADE-UP test input written
into tmp_path; the e-mail addresses, passwords and tokens below are made up.
"""

import ast
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ml.ground_truth import SINGAPORE
from app.models import WaitObservation
from app.sheets import post_sheet
from tests.api_fixtures import (
    TEST_PASSWORD,
    api_user_from_tokens,
    register_via_api,
    set_user_columns,
    unique_email,
)
from tests.collection_fixtures import use_api_settings

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]

# Made-up test inputs: an account, its password and the tokens of the fake API.
MADEUP_EMAIL: str = "madeup-surveyor@example.com"
MADEUP_PASSWORD: str = "madeup-Pa55word-not-real-7781"
MADEUP_TOKEN_PREFIX: str = "madeup-token-not-real-"

# The header lines of the two sheet kinds, typed from contract section 7.
WAIT_HEADER: str = (
    "location_code,direction,travel_mode,queue_joined_local,cleared_local,queue_tail,"
    "lanes_open,notes"
)
THROUGHPUT_HEADER: str = (
    "location_code,direction,travel_mode,count_start_local,period_seconds,vehicles_counted,"
    "lanes_open,notes"
)
# Made-up test input: three field-timing rows (Singapore local time).
MADEUP_WAIT_ROWS: tuple[str, ...] = (
    "WOODLANDS,SG_TO_MY,car,2026-11-20 07:15:30,2026-11-20 07:28:00,flyover,4,made-up row",
    "TUAS,MY_TO_SG,motorcycle,2026-11-20T08:00:00,2026-11-20T08:09:15,bridge,,made-up row",
    "WOODLANDS,MY_TO_SG,bus,2026-11-20 09:00:00,2026-11-20 09:30:00,,2,made-up row",
)
RESULT_HEADER: str = (
    "line,location_code,direction,travel_mode,time_local,outcome,http_status,id,"
    "quality_status,error_code,detail"
)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def write_sheet(
    folder: Path,
    lines: list[str] | tuple[str, ...],
    *,
    name: str = "madeup_sheet.csv",
    bom: bool = False,
) -> Path:
    """Write a made-up sheet (UTF-8, CRLF like Excel) into tmp_path and return its path."""
    path = folder / name
    text = "\r\n".join(lines) + "\r\n"
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    return path


def read_result(path: Path) -> tuple[str, list[dict[str, str]]]:
    """The header line and the rows of a result CSV."""
    import csv  # here: only these helpers read a CSV

    text = path.read_text(encoding="utf-8")
    header = text.splitlines()[0]
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return header, rows


class FakeApi:
    """A made-up API behind httpx.MockTransport. Records every request.

    post_answers is consumed one entry per POST of a sheet row: an
    httpx.Response, an exception to raise, or a callable that builds the
    answer from the request. When it is empty a row is answered 201 with an
    echo of the body.
    """

    def __init__(
        self,
        *,
        role: str = "field_surveyor",
        login_status: int = 200,
        post_answers: list[Any] | None = None,
    ) -> None:
        self.role = role
        self.login_status = login_status
        self.post_answers: list[Any] = list(post_answers or [])
        self.requests: list[httpx.Request] = []
        self.logins: list[dict[str, Any]] = []
        self.tokens_issued: list[str] = []
        self.next_id = 100

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client_factory(self) -> Callable[..., httpx.Client]:
        """A client_factory for main(): the real httpx.Client on the mock transport."""

        def factory(**kwargs: Any) -> httpx.Client:
            self.factory_kwargs = kwargs
            return httpx.Client(transport=self.transport(), **kwargs)

        return factory

    def row_posts(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.startswith("/api/v1/observations")]

    def echo(self, request: httpx.Request, status: int = 201) -> httpx.Response:
        body = json.loads(request.content)
        self.next_id += 1
        answer = dict(body)
        answer.update(id=self.next_id, quality_status="accepted", source="field_timing")
        return httpx.Response(status, json=answer)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/api/v1/auth/login":
            self.logins.append(json.loads(request.content))
            if self.login_status != 200:
                return httpx.Response(
                    self.login_status,
                    json={"error": {"code": "invalid_credentials", "message": "x", "details": []}},
                )
            token = f"{MADEUP_TOKEN_PREFIX}{len(self.logins)}"
            self.tokens_issued.append(token)
            return httpx.Response(
                200,
                json={"access_token": token, "refresh_token": "madeup-refresh-not-real"},
            )
        if path == "/api/v1/auth/me":
            return httpx.Response(200, json={"id": "made-up", "role": self.role})
        if self.post_answers:
            answer = self.post_answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            if callable(answer):
                return answer(request)
            return answer
        return self.echo(request)


def error_answer(status: int, code: str, *types: str) -> httpx.Response:
    """A made-up error answer in the API's one error shape."""
    details = [{"loc": ["body", "x"], "msg": "made-up", "type": kind} for kind in types]
    return httpx.Response(
        status, json={"error": {"code": code, "message": "made-up", "details": details}}
    )


def no_prompt(prompt: str) -> str:
    """A password prompt that must never be called."""
    raise AssertionError("the password prompt was called")


def run_main(
    arguments: list[str],
    api: FakeApi | None,
    *,
    sleeps: list[float] | None = None,
    prompt: Callable[[str], str] | None = None,
    now: datetime = datetime(2026, 11, 20, 1, 2, 3, tzinfo=UTC),
) -> int:
    """Call post_sheet.main with injected collaborators (no network, no sleep)."""
    recorded = sleeps if sleeps is not None else []

    def no_client(**kwargs: Any) -> httpx.Client:
        raise AssertionError("no HTTP client may be built")

    return post_sheet.main(
        arguments,
        client_factory=api.client_factory() if api is not None else no_client,
        password_prompt=prompt if prompt is not None else (lambda text: MADEUP_PASSWORD),
        now=lambda: now,
        sleep=recorded.append,
    )


# ---------------------------------------------------------------------
# T-O-70: reading the sheet (SHEET-3)
# ---------------------------------------------------------------------
def test_wrong_header_is_refused_with_exit_2_naming_the_columns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-O-70 (SHEET-3): a missing and an extra column -> exit 2 naming both; no prompt."""
    madeup_header = WAIT_HEADER.replace("cleared_local", "cleared")  # made-up test input
    sheet = write_sheet(tmp_path, [madeup_header, MADEUP_WAIT_ROWS[0]])

    # Rule (contract SHEET-3): the header must hold exactly the columns of the kind.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL], None, prompt=no_prompt
    )

    err = capsys.readouterr().err
    assert code == 2
    assert "cleared_local" in err
    assert "cleared" in err.replace("cleared_local", "")
    with pytest.raises(post_sheet.SheetError):
        post_sheet.read_sheet(sheet, "waits")


def test_throughput_columns_in_another_order_are_accepted(tmp_path: Path) -> None:
    """T-O-70 (SHEET-3): any order of exactly the right columns is accepted."""
    madeup_lines = [  # made-up test input: columns reversed
        "notes,lanes_open,vehicles_counted,period_seconds,count_start_local,travel_mode,"
        "direction,location_code",
        "made-up,,42,600,2026-11-20 07:00:00,car,SG_TO_MY,WOODLANDS",
    ]
    sheet = write_sheet(tmp_path, madeup_lines)

    # Rule (contract SHEET-3): any order.
    rows = post_sheet.read_sheet(sheet, "throughput")

    assert len(rows) == 1
    assert rows[0].payload is not None
    assert rows[0].payload["vehicles_counted"] == 42


def test_a_byte_order_mark_is_accepted(tmp_path: Path) -> None:
    """T-O-70 (SHEET-3): Excel's "CSV UTF-8" starts with a BOM; the first column is still
    location_code and the rows are read."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS], bom=True)

    # Rule (contract SHEET-3): encoding utf-8-sig.
    rows = post_sheet.read_sheet(sheet, "waits")

    assert [row.line for row in rows] == [2, 3, 4]
    assert [row.location_code for row in rows] == ["WOODLANDS", "TUAS", "WOODLANDS"]
    assert all(row.payload is not None for row in rows)


def test_a_cp1252_file_is_refused_with_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-O-70 (SHEET-3): a non-ASCII byte that is not UTF-8 -> exit 2 'save as CSV UTF-8'."""
    sheet = tmp_path / "madeup_cp1252.csv"
    madeup_row = "WOODLANDS,SG_TO_MY,car,2026-11-20 07:15:30,2026-11-20 07:28:00,caf\xe9,,x"
    sheet.write_bytes((WAIT_HEADER + "\r\n" + madeup_row + "\r\n").encode("cp1252"))

    # Rule (contract SHEET-3): a UnicodeDecodeError is a refusal.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL], None, prompt=no_prompt
    )

    assert code == 2
    assert "save the sheet as CSV UTF-8" in capsys.readouterr().err


def test_a_short_or_long_row_is_invalid_and_empty_lines_are_skipped(tmp_path: Path) -> None:
    """T-O-70 (SHEET-3): a missing or an extra cell makes the row invalid (not sent); an empty
    line is skipped and the line numbers still count it."""
    madeup_lines = [
        WAIT_HEADER,
        "WOODLANDS,SG_TO_MY,car,2026-11-20 07:15:30,2026-11-20 07:28:00,flyover,4",  # short
        "",
        "WOODLANDS,SG_TO_MY,car,2026-11-20 07:15:30,2026-11-20 07:28:00,flyover,4,x,extra",
        MADEUP_WAIT_ROWS[0],
    ]
    sheet = write_sheet(tmp_path, madeup_lines)

    # Rule (contract SHEET-3): missing or extra cell -> invalid; empty lines skipped.
    rows = post_sheet.read_sheet(sheet, "waits")

    assert [row.line for row in rows] == [2, 4, 5]
    assert rows[0].payload is None and rows[0].problem
    assert rows[1].payload is None and rows[1].problem
    assert rows[2].payload is not None and rows[2].problem is None


# ---------------------------------------------------------------------
# T-O-71: conversion (SHEET-4)
# ---------------------------------------------------------------------
def test_wait_rows_become_field_timing_bodies_with_singapore_offsets(tmp_path: Path) -> None:
    """T-O-71 (SHEET-4): both time formats; +08:00 ISO texts; queue_tail, lanes_open and
    notes stay in the CSV."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS[:2]])

    # Rule (contract SHEET-4): the wait body.
    rows = post_sheet.read_sheet(sheet, "waits")

    assert rows[0].payload == {
        "checkpoint": "WOODLANDS",
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "observed_at": "2026-11-20T07:15:30+08:00",
        "cleared_at": "2026-11-20T07:28:00+08:00",
    }
    assert rows[1].payload == {
        "checkpoint": "TUAS",
        "direction": "MY_TO_SG",
        "travel_mode": "motorcycle",
        "observed_at": "2026-11-20T08:00:00+08:00",
        "cleared_at": "2026-11-20T08:09:15+08:00",
    }
    assert rows[0].time_local == "2026-11-20 07:15:30"


def test_throughput_rows_become_count_bodies_and_empty_lanes_is_null(tmp_path: Path) -> None:
    """T-O-71 (SHEET-4): whole numbers as int, an empty lanes_open as null, notes not sent."""
    madeup_lines = [
        THROUGHPUT_HEADER,
        "WOODLANDS,SG_TO_MY,car,2026-11-20 07:00:00,600,42,,made-up note",
        "TUAS,MY_TO_SG,mixed,2026-11-20T08:00:00,300,17,3,made-up note",
    ]
    sheet = write_sheet(tmp_path, madeup_lines)

    # Rule (contract SHEET-4): the throughput body.
    rows = post_sheet.read_sheet(sheet, "throughput")

    assert rows[0].payload == {
        "checkpoint": "WOODLANDS",
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "observed_at": "2026-11-20T07:00:00+08:00",
        "period_seconds": 600,
        "vehicles_counted": 42,
        "lanes_open": None,
    }
    assert rows[1].payload is not None
    assert rows[1].payload["lanes_open"] == 3
    assert rows[1].payload["period_seconds"] == 300


@pytest.mark.parametrize(
    ("madeup_row", "column"),
    [
        ("WOODLANDS,SG_TO_MY,car,20/11/2026 07:00,600,42,,x", "count_start_local"),
        ("WOODLANDS,SG_TO_MY,car,2026-11-20 07:00:00,ten,42,,x", "period_seconds"),
        ("WOODLANDS,SG_TO_MY,car,2026-11-20 07:00:00,600,-4,,x", "vehicles_counted"),
        ("WOODLANDS,SG_TO_MY,car,2026-11-20 07:00:00,600,42,two,x", "lanes_open"),
        ("WOODLANDS,SG_TO_MY,car,2026-11-20 07:00:00,,42,,x", "period_seconds"),
    ],
)
def test_a_cell_that_cannot_be_converted_makes_the_row_invalid(
    tmp_path: Path, madeup_row: str, column: str
) -> None:
    """T-O-71 (SHEET-4): the row is invalid with a reason that names the column."""
    sheet = write_sheet(tmp_path, [THROUGHPUT_HEADER, madeup_row])

    # Rule (contract SHEET-4): not converted -> invalid, not sent.
    (row,) = post_sheet.read_sheet(sheet, "throughput")

    assert row.payload is None
    assert row.problem is not None and column in row.problem


# ---------------------------------------------------------------------
# T-O-72: the password and the token (SHEET-2)
# ---------------------------------------------------------------------
def test_the_password_comes_only_from_the_prompt_and_is_never_shown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """T-O-72 (SHEET-2): one prompt "Password: "; the login sends the prompted password;
    neither the password nor any token reaches stdout, stderr, the log or the result file."""
    caplog.set_level(logging.DEBUG)
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS])
    result = tmp_path / "madeup_result.csv"
    prompts: list[str] = []

    def prompt(text: str) -> str:
        prompts.append(text)
        return MADEUP_PASSWORD

    api = FakeApi()

    # Rule (contract SHEET-2): password only from getpass, never printed or written.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)],
        api,
        prompt=prompt,
    )

    out, err = capsys.readouterr()
    assert code == 0
    assert prompts == ["Password: "]
    assert api.logins == [{"email": MADEUP_EMAIL, "password": MADEUP_PASSWORD}]
    assert all(
        post.headers["Authorization"] == f"Bearer {api.tokens_issued[0]}"
        for post in api.row_posts()
    )
    written = result.read_text(encoding="utf-8")
    for place in (out, err, caplog.text, written):
        secret_shown = MADEUP_PASSWORD in place or MADEUP_TOKEN_PREFIX in place
        assert not secret_shown


def test_dry_run_sends_nothing_and_asks_for_no_password(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-O-72 (SHEET-1): --dry-run reads and checks, prints the bodies, no prompt, no client,
    no result file."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS])

    # Rule (contract SHEET-1): dry run -> no network, no password prompt.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--dry-run"],
        None,
        prompt=no_prompt,
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "2026-11-20T07:15:30+08:00" in out
    assert list(tmp_path.glob("*.result-*.csv")) == []


# ---------------------------------------------------------------------
# T-O-73: login, role and address (SHEET-1, SHEET-5)
# ---------------------------------------------------------------------
def test_a_wrong_login_stops_with_exit_2_and_posts_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-O-73 (SHEET-5): login 401 -> exit 2 'the e-mail address or the password is wrong'."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS])
    api = FakeApi(login_status=401)

    # Rule (contract SHEET-5): 401 at login is a refusal.
    code = run_main(["waits", "--file", str(sheet), "--email", MADEUP_EMAIL], api)

    assert code == 2
    assert "the e-mail address or the password is wrong" in capsys.readouterr().err
    assert api.row_posts() == []


def test_an_account_that_is_not_a_field_surveyor_stops_with_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-O-73 (SHEET-5): GET /auth/me says role user -> exit 2 naming the role statement."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS])
    api = FakeApi(role="user")

    # Rule (contract SHEET-5): the role must be field_surveyor.
    code = run_main(["waits", "--file", str(sheet), "--email", MADEUP_EMAIL], api)

    assert code == 2
    assert "this account is not a field_surveyor" in capsys.readouterr().err
    assert api.row_posts() == []


@pytest.mark.parametrize(
    "madeup_url",
    ["http://192.168.1.10:8000", "http://example.org", "ftp://127.0.0.1:8000", "127.0.0.1:8000"],
)
def test_plain_http_to_another_host_is_refused_before_any_prompt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], madeup_url: str
) -> None:
    """T-O-73 (SHEET-1): exit 2 before the prompt and before any client is built (made-up
    addresses)."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS])

    # Rule (contract SHEET-1): plain http only for this PC; http or https only.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--api-url", madeup_url],
        None,
        prompt=no_prompt,
    )

    assert code == 2
    assert "refused" in capsys.readouterr().err
    assert post_sheet.check_api_url(madeup_url) is not None


def test_the_refusal_names_https_for_another_host() -> None:
    """T-O-73 (SHEET-1): the message says to use https."""
    reason = post_sheet.check_api_url("http://192.168.1.10:8000")

    assert reason is not None and "use https for another host" in reason


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:8001", "https://example.org", "http://localhost:8000", "http://[::1]:8000"],
)
def test_local_http_and_https_addresses_are_accepted(tmp_path: Path, url: str) -> None:
    """T-O-73 (SHEET-1): the address reaches the HTTP client and the rows are posted."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, MADEUP_WAIT_ROWS[0]])
    api = FakeApi()

    # Rule (contract SHEET-1): local http and any https are allowed.
    code = run_main(["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--api-url", url], api)

    assert code == 0
    assert post_sheet.check_api_url(url) is None
    assert api.factory_kwargs["base_url"] == url
    assert len(api.row_posts()) == 1


def test_the_default_api_url_is_this_pc() -> None:
    """T-O-73 (SHEET-1): DEFAULT_API_URL is http://127.0.0.1:8000 and it is accepted."""
    assert post_sheet.DEFAULT_API_URL == "http://127.0.0.1:8000"
    assert post_sheet.check_api_url(post_sheet.DEFAULT_API_URL) is None


# ---------------------------------------------------------------------
# T-O-74: retries, new login, stop (SHEET-6)
# ---------------------------------------------------------------------
def test_a_503_is_retried_once_and_the_row_is_stored(tmp_path: Path) -> None:
    """T-O-74 (SHEET-6): 503 then 201 -> stored after one retry with a wait of 0.5 s."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, MADEUP_WAIT_ROWS[0]])
    result = tmp_path / "madeup_result.csv"
    api = FakeApi(post_answers=[error_answer(503, "database_unavailable")])
    sleeps: list[float] = []

    # Rule (contract SHEET-6): 502/503/504 are retried with waits 0.5, 1, 2.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)],
        api,
        sleeps=sleeps,
    )

    _, rows = read_result(result)
    assert code == 0
    assert len(api.row_posts()) == 2
    assert sleeps == [0.5]
    assert rows[0]["outcome"] == "stored"
    assert rows[0]["http_status"] == "201"


def test_a_busy_api_four_times_gives_error_and_exit_1(tmp_path: Path) -> None:
    """T-O-74 (SHEET-6, SHEET-7): four 503 answers -> MAX_ATTEMPTS attempts, waits 0.5, 1, 2,
    the row is "error"."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, MADEUP_WAIT_ROWS[0]])
    result = tmp_path / "madeup_result.csv"
    api = FakeApi(post_answers=[error_answer(503, "database_unavailable") for _ in range(4)])
    sleeps: list[float] = []

    # Rule (contract SHEET-6): at most MAX_ATTEMPTS attempts.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)],
        api,
        sleeps=sleeps,
    )

    _, rows = read_result(result)
    assert post_sheet.MAX_ATTEMPTS == 4
    assert code == 1
    assert len(api.row_posts()) == 4
    assert sleeps == [0.5, 1.0, 2.0]
    assert rows[0]["outcome"] == "error"
    assert rows[0]["http_status"] == "503"


def test_a_422_is_not_retried_and_the_row_is_refused(tmp_path: Path) -> None:
    """T-O-74 (SHEET-6, SHEET-7): a 4xx is never retried; refused with code and types."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS[:2]])
    result = tmp_path / "madeup_result.csv"
    api = FakeApi(post_answers=[error_answer(422, "validation_error", "in_future", "too_old")])
    sleeps: list[float] = []

    # Rule (contract SHEET-6): never a 4xx retry.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)],
        api,
        sleeps=sleeps,
    )

    _, rows = read_result(result)
    assert code == 1
    assert len(api.row_posts()) == 2  # one for each row, none repeated
    assert sleeps == []
    assert rows[0]["outcome"] == "refused"
    assert rows[0]["http_status"] == "422"
    assert rows[0]["error_code"] == "validation_error"
    assert rows[0]["detail"] == "in_future|too_old"
    assert rows[1]["outcome"] == "stored"


def test_a_401_logs_in_once_more_and_retries_the_row_once(tmp_path: Path) -> None:
    """T-O-74 (SHEET-6): 401 -> one new login with the same password, the row sent again with
    the new token."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, MADEUP_WAIT_ROWS[0]])
    result = tmp_path / "madeup_result.csv"
    api = FakeApi(post_answers=[error_answer(401, "token_expired")])
    prompts: list[str] = []

    def prompt(text: str) -> str:
        prompts.append(text)
        return MADEUP_PASSWORD

    # Rule (contract SHEET-6): a 401 logs in again once and retries the row once.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)],
        api,
        prompt=prompt,
    )

    _, rows = read_result(result)
    posts = api.row_posts()
    assert code == 0
    assert prompts == ["Password: "]
    assert len(api.logins) == 2
    assert api.logins[1]["password"] == MADEUP_PASSWORD
    assert len(posts) == 2
    assert posts[0].headers["Authorization"] == f"Bearer {api.tokens_issued[0]}"
    assert posts[1].headers["Authorization"] == f"Bearer {api.tokens_issued[1]}"
    assert rows[0]["outcome"] == "stored"


def test_a_403_stops_the_run_and_the_rest_is_not_sent(tmp_path: Path) -> None:
    """T-O-74 (SHEET-6): 403 on the first row -> the two other rows are not_sent, the result
    file is written, exit 2."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS])
    result = tmp_path / "madeup_result.csv"
    api = FakeApi(post_answers=[error_answer(403, "observation_entry_closed")])

    # Rule (contract SHEET-6): a 403 stops the run.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)], api
    )

    _, rows = read_result(result)
    assert code == 2
    assert len(api.row_posts()) == 1
    assert [row["outcome"] for row in rows] == ["refused", "not_sent", "not_sent"]
    assert rows[0]["error_code"] == "observation_entry_closed"


def test_transport_errors_to_the_last_attempt_stop_the_run_with_exit_3(tmp_path: Path) -> None:
    """T-O-74 (SHEET-6): a connection error on every attempt -> four attempts, waits 0.5, 1, 2,
    the other rows not_sent, exit 3."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS[:2]])
    result = tmp_path / "madeup_result.csv"
    api = FakeApi(post_answers=[httpx.ConnectError("made-up refusal") for _ in range(4)])
    sleeps: list[float] = []

    # Rule (contract SHEET-6): transport errors after the last attempt -> exit 3.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)],
        api,
        sleeps=sleeps,
    )

    _, rows = read_result(result)
    assert code == 3
    assert len(api.row_posts()) == 4
    assert sleeps == [0.5, 1.0, 2.0]
    assert [row["outcome"] for row in rows] == ["error", "not_sent"]


# ---------------------------------------------------------------------
# T-O-75: outcomes, result file and exit codes (SHEET-7, SHEET-8)
# ---------------------------------------------------------------------
def stored_answer(request: httpx.Request, *, cleared_utc: str, status: int = 200) -> httpx.Response:
    """A made-up answer of a held slot: travel_mode car and this clearance (UTC text)."""
    body = json.loads(request.content)
    return httpx.Response(
        status,
        json={
            "id": 7,
            "checkpoint": body["checkpoint"],
            "direction": body["direction"],
            "travel_mode": "car",
            "observed_at": "2026-11-19T23:15:30Z",
            "cleared_at": cleared_utc,
            "wait_minutes": 12.5,
            "source": "field_timing",
            "quality_status": "accepted",
        },
    )


def test_every_row_stored_or_already_stored_gives_exit_0(tmp_path: Path) -> None:
    """T-O-75 (SHEET-7, SHEET-8): 201 -> stored; 200 with the same clearance instant (in UTC)
    and mode -> already_stored; exit 0; the result columns in the order of the contract."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, *MADEUP_WAIT_ROWS[:2]])
    result = tmp_path / "madeup_result.csv"
    # 07:28:00 Singapore time is 23:28:00 UTC the day before.
    api = FakeApi(
        post_answers=[lambda request: stored_answer(request, cleared_utc="2026-11-19T23:28:00Z")]
    )

    # Rule (contract SHEET-7): the same clearance -> already_stored.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)], api
    )

    header, rows = read_result(result)
    assert code == 0
    assert header == RESULT_HEADER
    assert tuple(header.split(",")) == post_sheet.RESULT_COLUMNS
    assert rows[0] == {
        "line": "2",
        "location_code": "WOODLANDS",
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "time_local": "2026-11-20 07:15:30",
        "outcome": "already_stored",
        "http_status": "200",
        "id": "7",
        "quality_status": "accepted",
        "error_code": "",
        "detail": "",
    }
    assert rows[1]["outcome"] == "stored"
    assert rows[1]["http_status"] == "201"
    assert rows[1]["id"] == "101"


def test_a_held_slot_with_another_clearance_is_already_stored_different(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-O-75 (SHEET-7, SHEET-8): 200 with another clearance -> already_stored_different;
    exit 1; the summary counts it."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, MADEUP_WAIT_ROWS[0]])
    result = tmp_path / "madeup_result.csv"
    api = FakeApi(
        post_answers=[lambda request: stored_answer(request, cleared_utc="2026-11-19T23:30:00Z")]
    )

    # Rule (contract SHEET-7): another clearance -> already_stored_different.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)], api
    )

    _, rows = read_result(result)
    out = capsys.readouterr().out
    assert code == 1
    assert rows[0]["outcome"] == "already_stored_different"
    assert "already stored with other values: 1" in out
    assert "rows read: 1" in out


def test_a_held_slot_with_another_mode_is_already_stored_different(tmp_path: Path) -> None:
    """T-O-75 (SHEET-7): the same clearance but the stored mode differs (row 2 is a
    motorcycle) -> already_stored_different."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, MADEUP_WAIT_ROWS[1]])
    result = tmp_path / "madeup_result.csv"
    # 08:09:15 Singapore time is 00:09:15 UTC; the made-up stored row says "car".
    api = FakeApi(
        post_answers=[lambda request: stored_answer(request, cleared_utc="2026-11-20T00:09:15Z")]
    )

    # Rule (contract SHEET-7): same travel_mode AND same clearance for already_stored.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)], api
    )

    _, rows = read_result(result)
    assert code == 1
    assert rows[0]["outcome"] == "already_stored_different"


def test_a_throughput_200_is_always_already_stored(tmp_path: Path) -> None:
    """T-O-75 (SHEET-7): THR-5 answers 200 only for an identical count -> already_stored."""
    sheet = write_sheet(
        tmp_path, [THROUGHPUT_HEADER, "WOODLANDS,SG_TO_MY,car,2026-11-20 07:00:00,600,42,,x"]
    )
    result = tmp_path / "madeup_result.csv"
    api = FakeApi()
    api.post_answers = [lambda request: api.echo(request, status=200)]

    # Rule (contract SHEET-7): throughput 200 -> already_stored.
    code = run_main(
        ["throughput", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)],
        api,
    )

    _, rows = read_result(result)
    assert code == 0
    assert rows[0]["outcome"] == "already_stored"
    assert api.row_posts()[0].url.path == "/api/v1/observations/throughput"


def test_invalid_and_refused_rows_give_exit_1_and_invalid_rows_are_not_sent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-O-75 (SHEET-7, SHEET-8): an invalid row is written to the result but not sent; a 409
    is refused; exit 1; the summary counts each outcome."""
    madeup_lines = [
        THROUGHPUT_HEADER,
        "WOODLANDS,SG_TO_MY,car,not a time,600,42,,x",
        "WOODLANDS,SG_TO_MY,car,2026-11-20 07:00:00,600,42,,x",
        "WOODLANDS,SG_TO_MY,car,2026-11-20 07:05:00,600,40,,x",
    ]
    sheet = write_sheet(tmp_path, madeup_lines)
    result = tmp_path / "madeup_result.csv"
    api = FakeApi()
    api.post_answers = [api.echo, error_answer(409, "throughput_period_overlaps")]

    # Rule (contract SHEET-8): exit 1 when a row is refused or invalid.
    code = run_main(
        ["throughput", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(result)],
        api,
    )

    _, rows = read_result(result)
    out = capsys.readouterr().out
    assert code == 1
    assert len(api.row_posts()) == 2
    assert [row["outcome"] for row in rows] == ["invalid", "stored", "refused"]
    assert rows[0]["line"] == "2"
    assert "count_start_local" in rows[0]["detail"]
    assert rows[2]["error_code"] == "throughput_period_overlaps"
    for line in ("stored: 1", "refused: 1", "invalid: 1", "not sent: 0", "error: 0"):
        assert line in out


def test_the_default_result_file_is_next_to_the_sheet_with_the_local_time(tmp_path: Path) -> None:
    """T-O-75 (SHEET-1, SHEET-8): <stem>.result-<YYYYmmdd-HHMMSS Singapore>.csv next to the
    input; 01:02:03 UTC is 09:02:03 in Singapore."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, MADEUP_WAIT_ROWS[0]])

    # Rule (contract SHEET-1): the default result path.
    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL],
        FakeApi(),
        now=datetime(2026, 11, 20, 1, 2, 3, tzinfo=UTC),
    )

    expected = tmp_path / "madeup_sheet.result-20261120-090203.csv"
    assert code == 0
    assert expected.is_file()
    assert [path.name for path in tmp_path.glob("*.tmp")] == []


# ---------------------------------------------------------------------
# T-O-76: the wrapper
# ---------------------------------------------------------------------
def test_the_wrapper_script_is_thin_and_calls_the_helper_main() -> None:
    """T-O-76 (section 2.2, C-1): scripts/post_sheet.py has at most 12 lines and imports
    app.sheets.post_sheet.main under the __main__ guard."""
    text = (PROJECT_ROOT / "scripts" / "post_sheet.py").read_text(encoding="utf-8")
    tree = ast.parse(text)

    # Rule (contract 2.2): at most 12 lines; no logic.
    assert len(text.splitlines()) <= 12
    imports = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert [(node.module, [alias.name for alias in node.names]) for node in imports] == [
        ("app.sheets.post_sheet", ["main"])
    ]
    assert "raise SystemExit(main())" in text
    assert 'if __name__ == "__main__":' in text
    assert ast.get_docstring(tree) is not None
    assert "app.sheets.post_sheet" in (ast.get_docstring(tree) or "")


# ---------------------------------------------------------------------
# T-O-77: end to end against the application (db)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_sheet_posted_twice_is_stored_once_end_to_end(
    api_app: FastAPI,
    client: TestClient,
    db_session: Session,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-O-77 (SHEET-9, TST6-9): through the real routes WITHOUT the get_now override (the
    login goes through the API, so its token is issued at the wall clock). Three made-up
    rows joined 2, 3 and 4 hours ago, each cleared 12 min 30 s later. The first run stores
    all three; the second reports already_stored for all three and stores nothing new.

    This is the one Phase 6 API test that depends on the wall clock (TST6-6).
    """
    from tests.ground_truth_fixtures import make_observation_settings  # written by foundation

    use_api_settings(api_app, make_observation_settings())
    email = unique_email()
    registered = register_via_api(client, email=email)
    assert registered.status_code == 201, "POST /auth/register did not answer 201"
    user = api_user_from_tokens(client, registered.json(), email=email, password=TEST_PASSWORD)
    set_user_columns(db_session, user.id, role="field_surveyor")

    now_local = datetime.now(UTC).astimezone(SINGAPORE).replace(microsecond=0)
    madeup_lines = [WAIT_HEADER]  # made-up test input relative to the wall clock
    for hours in (2, 3, 4):
        joined = now_local - timedelta(hours=hours)
        cleared = joined + timedelta(minutes=12, seconds=30)
        madeup_lines.append(
            f"WOODLANDS,SG_TO_MY,car,{joined:%Y-%m-%d %H:%M:%S},"
            f"{cleared:%Y-%m-%d %H:%M:%S},made-up tail,,made-up"
        )
    sheet = write_sheet(tmp_path, madeup_lines)
    first_result = tmp_path / "madeup_first.csv"
    second_result = tmp_path / "madeup_second.csv"

    def run(result: Path) -> int:
        return post_sheet.main(
            ["waits", "--file", str(sheet), "--email", email, "--result", str(result)],
            client_factory=lambda **kwargs: client,
            password_prompt=lambda text: TEST_PASSWORD,
            sleep=lambda seconds: None,
        )

    def stored_count() -> int:
        db_session.expire_all()
        statement = (
            select(func.count())
            .select_from(WaitObservation)
            .where(WaitObservation.user_id == user.id)
        )
        return db_session.execute(statement).scalar_one()

    # Rule (contract SHEET-9): re-running a sheet is harmless.
    first_code = run(first_result)
    first_count = stored_count()
    second_code = run(second_result)

    _, first_rows = read_result(first_result)
    _, second_rows = read_result(second_result)
    assert first_code == 0
    assert [row["outcome"] for row in first_rows] == ["stored"] * 3
    assert [row["quality_status"] for row in first_rows] == ["accepted"] * 3
    assert first_count == 3
    assert second_code == 0
    assert [row["outcome"] for row in second_rows] == ["already_stored"] * 3
    assert [row["id"] for row in second_rows] == [row["id"] for row in first_rows]
    assert stored_count() == 3
    db_session.expire_all()
    sources = db_session.execute(
        select(WaitObservation.source, WaitObservation.wait_minutes).where(
            WaitObservation.user_id == user.id
        )
    ).all()
    assert {(source, float(wait)) for source, wait in sources} == {("field_timing", 12.5)}
    out, err = capsys.readouterr()
    password_shown = TEST_PASSWORD in out or TEST_PASSWORD in err
    assert not password_shown


# ---------------------------------------------------------------------
# Changes after review (SHEET-1, SHEET-3, SHEET-8)
# ---------------------------------------------------------------------
def test_a_cell_above_the_csv_field_limit_is_refused_with_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """SHEET-3: a sheet the csv module cannot read is refused cleanly, not with a traceback."""
    oversized_notes = "x" * 200_000  # made-up test input above the 131072 field limit
    madeup_row = f"WOODLANDS,SG_TO_MY,car,2026-11-20 07:15:30,60,12,4,{oversized_notes}"
    sheet = write_sheet(tmp_path, [THROUGHPUT_HEADER, madeup_row])

    code = run_main(
        ["throughput", "--file", str(sheet), "--email", MADEUP_EMAIL, "--dry-run"], None
    )

    assert code == post_sheet.EXIT_REFUSED
    assert "the sheet is not a valid CSV file" in capsys.readouterr().err


def test_a_result_path_equal_to_the_sheet_is_refused_and_the_sheet_is_kept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """SHEET-8: --result may not name the typed sheet, which would be replaced."""
    sheet = write_sheet(tmp_path, [WAIT_HEADER, MADEUP_WAIT_ROWS[0]])
    before = sheet.read_bytes()
    same_file = tmp_path / "." / sheet.name  # another spelling of the same file

    code = run_main(
        ["waits", "--file", str(sheet), "--email", MADEUP_EMAIL, "--result", str(same_file)],
        None,
        prompt=no_prompt,
    )

    assert code == post_sheet.EXIT_REFUSED
    assert "--result must not be the sheet itself" in capsys.readouterr().err
    assert sheet.read_bytes() == before


def test_the_http_client_ignores_proxy_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SHEET-1: no proxy may see the password; the client is built with trust_env False."""
    monkeypatch.setenv("HTTP_PROXY", "http://192.0.2.10:3128")  # made-up proxy (TEST-NET-1)
    monkeypatch.setenv("ALL_PROXY", "http://192.0.2.10:3128")
    sheet = write_sheet(tmp_path, [WAIT_HEADER, MADEUP_WAIT_ROWS[0]])
    api = FakeApi()

    code = run_main(["waits", "--file", str(sheet), "--email", MADEUP_EMAIL], api)

    assert code == 0
    assert api.factory_kwargs["trust_env"] is False
    assert len(api.row_posts()) == 1
