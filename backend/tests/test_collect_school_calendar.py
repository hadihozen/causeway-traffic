"""Tests of the school-calendar loader (the hand-typed CSV file).

Code under test: read_school_calendar and sync_school_calendar in
app/services/holiday_service.py, and the school part of
app/repositories/holidays.py (Phase 4 contract, section 9.4, rules CSV-1 to
CSV-8; test plan 14.5, cases T-C-35 to T-C-40).

What these tests prove:

- the real file ml/data/reference/school_holidays.csv reads as 37 periods;
- every validation rule refuses the whole file: the loader never returns a
  part of a broken file;
- the same file loaded twice writes nothing the second time (the row ids stay
  the same);
- a changed file replaces the table as a whole, in ONE transaction: when that
  transaction fails, the old rows are all still there;
- a broken, empty or missing file changes nothing in the table.

What these tests do NOT prove: that the dates in the file are right. The
owner ticks the rows against the ministries' documents; no code can do that.

How the tests work: the real file is only READ. Every changed or broken file
is written into pytest's tmp_path, from the real header and real rows, and
the variable that holds it starts with "changed_" or "broken_". Database tests
go through worker_sessions, so the table is as it was when the test ends.
"""

import csv
import io
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.models import SchoolHolidayPeriod
from app.repositories import holidays as holidays_repo
from app.services import holiday_service
from app.services.collection_runs import RunOutcome
from app.services.holiday_service import SchoolCalendarError, SchoolPeriod
from tests.collection_fixtures import count_rows, failing_sessions
from tests.factories import make_school_holiday_period

# The real file, found from this test file and not through the code under test:
# backend/tests/ -> backend/ -> the project root.
REAL_CSV: Path = (
    Path(__file__).resolve().parents[2] / "ml" / "data" / "reference" / "school_holidays.csv"
)

# Typed from the contract (CSV-2).
HEADER = "country_code,subdivision_code,name,start_date,end_date,source_url,notes"

# Two real rows of the file, found by their first fields.
SG_ROW_START = "SG,,March vacation,2026-03-14,2026-03-22,"
MY_ROW_START = "MY,MY-01,Cuti Penggal 1,2026-03-21,2026-03-29,"

# A row tuple as the table and the file are compared (CSV-5).
PeriodTuple = tuple[str, str, str, date, date, str]


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def real_text() -> str:
    """The text of the real file."""
    return REAL_CSV.read_text(encoding="utf-8")


def real_row(start: str) -> str:
    """The one line of the real file that starts with this text."""
    matches = [line for line in real_text().splitlines() if line.startswith(start)]
    assert len(matches) == 1
    return matches[0]


def row_with(row: str, **changes: str) -> str:
    """A changed copy of a real row: the named fields replaced.

    No field of the real file holds a comma, so splitting at commas is safe.
    """
    names = HEADER.split(",")
    fields = dict(zip(names, row.split(","), strict=True))
    fields.update(changes)
    return ",".join(fields[name] for name in names)


def write_csv(folder: Path, lines: Sequence[str], *, name: str = "school.csv") -> Path:
    """Write the lines as a UTF-8 file with LF line ends (as the real file) and return its path."""
    path = folder / name
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return path


def tuples_in_file(path: Path) -> set[PeriodTuple]:
    """The six table columns of every data row, read by this test with the csv module."""
    with open(path, encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    return {
        (row[0], row[1], row[2], date.fromisoformat(row[3]), date.fromisoformat(row[4]), row[5])
        for row in rows[1:]
        if row
    }


def stored_periods(session: Session) -> list[SchoolHolidayPeriod]:
    """Every row of school_holiday_periods, oldest id first."""
    session.expire_all()
    statement = select(SchoolHolidayPeriod).order_by(SchoolHolidayPeriod.id)
    return list(session.execute(statement).scalars())


def tuples_in_table(session: Session) -> set[PeriodTuple]:
    """The six compared columns of every stored row."""
    return {
        (
            row.country_code,
            row.subdivision_code,
            row.name,
            row.start_date,
            row.end_date,
            row.source_url,
        )
        for row in stored_periods(session)
    }


def no_database() -> Session:
    """A session factory for a test in which the code must not reach the database."""
    raise AssertionError("this test must not open a database session")


def changed_copy_with_one_other_date(folder: Path) -> Path:
    """A changed copy of the real file: ONE end date is one day later."""
    original = real_text()
    changed_text = original.replace(SG_ROW_START, "SG,,March vacation,2026-03-14,2026-03-23,")
    assert changed_text != original
    assert original.count(SG_ROW_START) == 1
    path = folder / "changed_school.csv"
    path.write_bytes(changed_text.encode("utf-8"))
    return path


# ---------------------------------------------------------------------
# T-C-35: the real file
# ---------------------------------------------------------------------
def test_the_default_path_is_the_file_in_the_reference_folder() -> None:
    """Rule (contract 9.1, CSV-1): the default path is ml/data/reference/school_holidays.csv."""
    assert holiday_service.SCHOOL_CALENDAR_CSV == REAL_CSV
    assert REAL_CSV.is_file()
    assert holiday_service.CSV_HEADER == tuple(HEADER.split(","))
    assert real_text().splitlines()[0] == HEADER


def test_the_real_file_reads_as_37_periods() -> None:
    """Rule (contract CSV-1 to CSV-3, T-C-35): 18 SG rows without, 19 MY rows with MY-01."""
    periods = holiday_service.read_school_calendar(REAL_CSV)

    assert len(periods) == 37
    assert all(isinstance(period, SchoolPeriod) for period in periods)
    singapore = [period for period in periods if period.country_code == "SG"]
    malaysia = [period for period in periods if period.country_code == "MY"]
    assert len(singapore) == 18
    assert len(malaysia) == 19
    assert {period.subdivision_code for period in singapore} == {""}
    assert {period.subdivision_code for period in malaysia} == {"MY-01"}
    assert all(period.end_date >= period.start_date for period in periods)

    # The first data row of the file, with every field.
    assert periods[0] == SchoolPeriod(
        country_code="SG",
        subdivision_code="",
        name="March vacation",
        start_date=date(2026, 3, 14),
        end_date=date(2026, 3, 22),
        source_url=(
            "https://www.moe.gov.sg/news/press-releases/20250730-school-terms-and-holidays-for-2026"
        ),
    )
    # One Malaysian row: the percent signs of its URL are kept as they are.
    penggal = next(
        period
        for period in periods
        if period.name == "Cuti Penggal 1" and period.start_date == date(2026, 3, 21)
    )
    assert penggal.end_date == date(2026, 3, 29)
    assert penggal.source_url.endswith("Takwim%20Persekolahan/Kalendar%20Akademik%202026.pdf")
    # What the loader hands on equals what this test reads from the file itself.
    assert {
        (p.country_code, p.subdivision_code, p.name, p.start_date, p.end_date, p.source_url)
        for p in periods
    } == tuples_in_file(REAL_CSV)


def test_the_notes_column_is_read_and_ignored() -> None:
    """Rule (contract CSV-3): the table has no notes column; a period has six fields."""
    fields = set(SchoolPeriod.__dataclass_fields__)

    assert fields == {
        "country_code",
        "subdivision_code",
        "name",
        "start_date",
        "end_date",
        "source_url",
    }


# ---------------------------------------------------------------------
# T-C-36: every validation rule refuses the whole file
# ---------------------------------------------------------------------
def _wrong_header_name() -> tuple[list[str], str, str]:
    return [HEADER.replace("source_url", "url"), real_row(SG_ROW_START)], "line 1:", "header"


def _header_in_another_order() -> tuple[list[str], str, str]:
    broken_header = "subdivision_code,country_code,name,start_date,end_date,source_url,notes"
    return [broken_header, real_row(SG_ROW_START)], "line 1:", "header"


def _header_without_notes() -> tuple[list[str], str, str]:
    broken_header = "country_code,subdivision_code,name,start_date,end_date,source_url"
    return [broken_header, real_row(SG_ROW_START)], "line 1:", "header"


def _six_fields() -> tuple[list[str], str, str]:
    broken_row = real_row(SG_ROW_START).rsplit(",", 1)[0]
    return [HEADER, broken_row], "line 2:", ""


def _eight_fields() -> tuple[list[str], str, str]:
    return [HEADER, real_row(SG_ROW_START) + ",one field too many"], "line 2:", ""


def _unknown_country() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), country_code="ID")
    return [HEADER, broken_row], "line 2:", "country_code"


def _lower_case_country() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), country_code="sg")
    return [HEADER, broken_row], "line 2:", "country_code"


def _subdivision_of_another_country() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), subdivision_code="MY-01")
    return [HEADER, broken_row], "line 2:", "subdivision_code"


def _subdivision_of_the_wrong_shape() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(MY_ROW_START), subdivision_code="Johor")
    return [HEADER, broken_row], "line 2:", "subdivision_code"


def _subdivision_too_long() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(MY_ROW_START), subdivision_code="MY-0123")
    return [HEADER, broken_row], "line 2:", "subdivision_code"


def _empty_name() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), name="   ")
    return [HEADER, broken_row], "line 2:", "name"


def _name_too_long() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), name="x" * 121)
    return [HEADER, broken_row], "line 2:", "name"


def _start_is_no_date() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), start_date="14/03/2026")
    return [HEADER, broken_row], "line 2:", "start_date"


def _end_is_no_date() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), end_date="2026-02-30")
    return [HEADER, broken_row], "line 2:", "end_date"


def _end_before_start() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), end_date="2026-03-13")
    return [HEADER, broken_row], "line 2:", "end_date"


def _url_without_scheme() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), source_url="www.moe.gov.sg/school-terms")
    return [HEADER, broken_row], "line 2:", "source_url"


def _empty_url() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), source_url="")
    return [HEADER, broken_row], "line 2:", "source_url"


def _url_too_long() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), source_url="https://example.com/" + "x" * 500)
    return [HEADER, broken_row], "line 2:", "source_url"


def _control_character_in_name() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(SG_ROW_START), name="March\x07vacation")
    return [HEADER, broken_row], "line 2:", "name"


def _repeated_key() -> tuple[list[str], str, str]:
    # The same country, subdivision, name and start date twice; only the end date differs.
    first = real_row(SG_ROW_START)
    repeated = row_with(first, end_date="2026-03-25")
    return [HEADER, first, repeated], "line 3:", ""


def _broken_row_after_good_rows() -> tuple[list[str], str, str]:
    broken_row = row_with(real_row(MY_ROW_START), end_date="2026-03-01")
    lines = real_text().splitlines()[:4]
    return [*lines, broken_row], "line 5:", "end_date"


@pytest.mark.parametrize(
    "build_broken_file",
    [
        _wrong_header_name,
        _header_in_another_order,
        _header_without_notes,
        _six_fields,
        _eight_fields,
        _unknown_country,
        _lower_case_country,
        _subdivision_of_another_country,
        _subdivision_of_the_wrong_shape,
        _subdivision_too_long,
        _empty_name,
        _name_too_long,
        _start_is_no_date,
        _end_is_no_date,
        _end_before_start,
        _url_without_scheme,
        _empty_url,
        _url_too_long,
        _control_character_in_name,
        _repeated_key,
        _broken_row_after_good_rows,
    ],
)
def test_a_broken_file_is_refused_with_its_line_and_column(
    build_broken_file: Callable[[], tuple[list[str], str, str]], tmp_path: Path
) -> None:
    """Rule (contract CSV-2 to CSV-4, T-C-36): "line <n>: <column>: <what>"; never a part."""
    broken_lines, expected_start, expected_column = build_broken_file()
    broken_path = write_csv(tmp_path, broken_lines)

    # Rule (contract CSV-4): the first row that breaks a rule raises.
    with pytest.raises(SchoolCalendarError) as caught:
        holiday_service.read_school_calendar(broken_path)

    reason = caught.value.reason
    assert reason.startswith(expected_start)
    assert expected_column in reason
    # The reason is short fixed text. It never holds the path of the file.
    assert str(tmp_path) not in reason
    assert len(reason) < 200


def test_a_file_without_a_data_row_is_refused(tmp_path: Path) -> None:
    """Rule (contract CSV-3, CSV-4, T-C-36): the file must hold at least one data row."""
    broken_path = write_csv(tmp_path, [HEADER])

    with pytest.raises(SchoolCalendarError):
        holiday_service.read_school_calendar(broken_path)


def test_an_empty_file_is_refused(tmp_path: Path) -> None:
    """Rule (contract CSV-2, CSV-4): a file of 0 bytes has no header."""
    broken_path = tmp_path / "empty.csv"
    broken_path.write_bytes(b"")

    with pytest.raises(SchoolCalendarError):
        holiday_service.read_school_calendar(broken_path)


def test_a_missing_file_is_refused_without_naming_its_path(tmp_path: Path) -> None:
    """Rule (contract CSV-1, T-C-36): SchoolCalendarError("file not found")."""
    missing_path = tmp_path / "does_not_exist.csv"

    with pytest.raises(SchoolCalendarError) as caught:
        holiday_service.read_school_calendar(missing_path)

    assert caught.value.reason == "file not found"


def test_a_folder_instead_of_a_file_cannot_be_read(tmp_path: Path) -> None:
    """Rule (contract CSV-1): "file cannot be read: <ErrorClassName>", never the path."""
    with pytest.raises(SchoolCalendarError) as caught:
        holiday_service.read_school_calendar(tmp_path)

    assert caught.value.reason.startswith("file cannot be read: ")
    assert str(tmp_path) not in caught.value.reason


def test_a_file_that_is_not_utf8_cannot_be_read(tmp_path: Path) -> None:
    """Rule (contract CSV-1): a file in another encoding is refused, not half read."""
    broken_path = tmp_path / "latin1.csv"
    broken_row = row_with(real_row(SG_ROW_START), name="Vacances d'\xe9t\xe9")
    broken_path.write_bytes((HEADER + "\n" + broken_row + "\n").encode("latin-1"))

    with pytest.raises(SchoolCalendarError) as caught:
        holiday_service.read_school_calendar(broken_path)

    assert caught.value.reason.startswith("file cannot be read: ")


def test_a_file_with_a_byte_order_mark_is_accepted(tmp_path: Path) -> None:
    """Rule (contract CSV-1, T-C-36): utf-8-sig, so a file saved by a Windows editor loads."""
    path = tmp_path / "with_bom.csv"
    path.write_bytes(b"\xef\xbb\xbf" + REAL_CSV.read_bytes())

    periods = holiday_service.read_school_calendar(path)

    assert len(periods) == 37
    assert periods[0].country_code == "SG"
    assert periods == holiday_service.read_school_calendar(REAL_CSV)


def test_windows_line_ends_and_empty_lines_are_accepted(tmp_path: Path) -> None:
    """Rule (contract CSV-1, CSV-3): newline="" and "empty lines are skipped"."""
    lines = [HEADER, "", real_row(SG_ROW_START), "", real_row(MY_ROW_START), ""]
    path = tmp_path / "crlf.csv"
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))

    periods = holiday_service.read_school_calendar(path)

    assert [(period.country_code, period.name) for period in periods] == [
        ("SG", "March vacation"),
        ("MY", "Cuti Penggal 1"),
    ]


def test_a_name_is_stripped_and_quoted_fields_are_read(tmp_path: Path) -> None:
    """Rule (contract CSV-1, CSV-3): csv.reader rules; the name is stripped."""
    quoted = io.StringIO()
    csv.writer(quoted, lineterminator="\n").writerow(
        [
            "SG",
            "",
            "  Teachers' Day, school holiday  ",
            "2026-09-04",
            "2026-09-04",
            "https://www.moe.gov.sg/news/press-releases/20250730-school-terms-and-holidays-for-2026",
            "a note, with a comma",
        ]
    )
    path = write_csv(tmp_path, [HEADER, quoted.getvalue().rstrip("\n")])

    periods = holiday_service.read_school_calendar(path)

    assert len(periods) == 1
    assert periods[0].name == "Teachers' Day, school holiday"
    assert periods[0].start_date == date(2026, 9, 4)


def test_the_same_name_with_another_start_date_is_not_a_repeat(tmp_path: Path) -> None:
    """Rule (contract CSV-3): the key is (country, subdivision, name, start_date)."""
    first = real_row(SG_ROW_START)
    next_year = row_with(first, start_date="2027-03-13", end_date="2027-03-21")
    path = write_csv(tmp_path, [HEADER, first, next_year])

    periods = holiday_service.read_school_calendar(path)

    assert [period.start_date for period in periods] == [date(2026, 3, 14), date(2027, 3, 13)]


def test_a_broken_file_fails_the_run_without_opening_a_session(tmp_path: Path) -> None:
    """Rule (contract CSV-4, CSV-7): "school calendar: <reason>"; the table is not touched."""
    broken_path = write_csv(
        tmp_path, [HEADER, row_with(real_row(SG_ROW_START), end_date="2026-03-13")]
    )

    # The session factory fails the test when it is called: the file is
    # checked as a whole BEFORE anything is read or written.
    outcome = holiday_service.sync_school_calendar(no_database, csv_path=broken_path)

    assert outcome.status == "failed"
    assert outcome.records_inserted == 0
    assert outcome.http_status is None
    assert outcome.attempt_count == 1
    message = outcome.error_message or ""
    assert message.startswith("school calendar: line 2:")
    assert "end_date" in message
    assert str(tmp_path) not in message


def test_a_missing_file_fails_the_run_without_opening_a_session(tmp_path: Path) -> None:
    """Rule (contract CSV-1, CSV-7): "school calendar: file not found"."""
    outcome = holiday_service.sync_school_calendar(
        no_database, csv_path=tmp_path / "does_not_exist.csv"
    )

    assert outcome == RunOutcome(
        status="failed",
        records_fetched=0,
        records_inserted=0,
        attempt_count=1,
        http_status=None,
        error_message="school calendar: file not found",
    )


# ---------------------------------------------------------------------
# T-C-37: the first load
# ---------------------------------------------------------------------
@pytest.mark.db
def test_loading_into_the_empty_table_inserts_every_row(
    worker_sessions: Callable[[], Session], db_session: Session
) -> None:
    """Rule (contract CSV-6, CSV-7, T-C-37): 37 rows read, 37 inserted, success."""
    assert count_rows(db_session, SchoolHolidayPeriod) == 0

    outcome = holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)

    # Rule (contract CSV-7): no HTTP call, so http_status is empty and attempt_count is 1.
    assert outcome == RunOutcome(
        status="success",
        records_fetched=37,
        records_inserted=37,
        attempt_count=1,
        http_status=None,
        error_message=None,
    )
    rows = stored_periods(db_session)
    assert len(rows) == 37
    assert tuples_in_table(db_session) == tuples_in_file(REAL_CSV)
    assert all(row.created_at is not None for row in rows)
    johor = [row for row in rows if row.country_code == "MY"]
    assert len(johor) == 19
    assert {row.subdivision_code for row in johor} == {"MY-01"}


@pytest.mark.db
def test_the_default_path_loads_the_real_file(
    worker_sessions: Callable[[], Session], db_session: Session
) -> None:
    """Rule (contract 9.1, CSV-1): without csv_path the loader reads SCHOOL_CALENDAR_CSV."""
    outcome = holiday_service.sync_school_calendar(worker_sessions)

    assert outcome.status == "success"
    assert outcome.records_fetched == 37
    assert tuples_in_table(db_session) == tuples_in_file(REAL_CSV)


# ---------------------------------------------------------------------
# T-C-38: the same file twice
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_same_file_twice_writes_nothing_the_second_time(
    worker_sessions: Callable[[], Session], db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule (contract CSV-5, CSV-6, CSV-7, T-C-38): equal means no statement that writes."""
    holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)
    ids_before = [row.id for row in stored_periods(db_session)]
    assert len(ids_before) == 37
    replace_calls: list[int] = []
    real_replace = holidays_repo.replace_school_periods

    def counting_replace(session: Session, rows: Sequence[Mapping[str, Any]]) -> int:
        replace_calls.append(len(rows))
        return real_replace(session, rows)

    monkeypatch.setattr(holidays_repo, "replace_school_periods", counting_replace)

    second = holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)

    assert second == RunOutcome(
        status="success",
        records_fetched=37,
        records_inserted=0,
        attempt_count=1,
        http_status=None,
        error_message=None,
    )
    # Nothing was deleted and inserted again: the ids are the same rows.
    assert replace_calls == []
    assert [row.id for row in stored_periods(db_session)] == ids_before


@pytest.mark.db
def test_a_copy_with_other_notes_and_another_row_order_is_the_same_file(
    worker_sessions: Callable[[], Session], db_session: Session, tmp_path: Path
) -> None:
    """Rule (contract CSV-5): two SETS of six columns are compared; notes take no part."""
    holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)
    ids_before = [row.id for row in stored_periods(db_session)]
    # A changed copy: the data rows in reverse order, every note replaced.
    lines = real_text().splitlines()
    changed_rows = [row_with(line, notes="another note") for line in reversed(lines[1:])]
    changed_path = write_csv(tmp_path, [HEADER, *changed_rows], name="changed_notes.csv")

    second = holiday_service.sync_school_calendar(worker_sessions, csv_path=changed_path)

    assert second.status == "success"
    assert second.records_inserted == 0
    assert [row.id for row in stored_periods(db_session)] == ids_before


# ---------------------------------------------------------------------
# T-C-39: a changed file replaces the table
# ---------------------------------------------------------------------
@pytest.mark.db
def test_one_changed_date_replaces_the_table_with_the_new_file(
    worker_sessions: Callable[[], Session], db_session: Session, tmp_path: Path
) -> None:
    """Rule (contract CSV-6, T-C-39): the table equals the new file; the old date is gone."""
    holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)
    ids_before = {row.id for row in stored_periods(db_session)}
    changed_path = changed_copy_with_one_other_date(tmp_path)

    outcome = holiday_service.sync_school_calendar(worker_sessions, csv_path=changed_path)

    # Rule (contract CSV-7): "Replaced: success, records_inserted = rows inserted".
    assert outcome == RunOutcome(
        status="success",
        records_fetched=37,
        records_inserted=37,
        attempt_count=1,
        http_status=None,
        error_message=None,
    )
    rows = stored_periods(db_session)
    assert len(rows) == 37
    assert tuples_in_table(db_session) == tuples_in_file(changed_path)
    march = [
        row for row in rows if row.name == "March vacation" and row.start_date == date(2026, 3, 14)
    ]
    assert [row.end_date for row in march] == [date(2026, 3, 23)]
    assert tuples_in_table(db_session) != tuples_in_file(REAL_CSV)
    # Replaced as a whole, never patched row by row: every row is a new row.
    assert {row.id for row in rows}.isdisjoint(ids_before)


@pytest.mark.db
def test_a_row_the_file_does_not_hold_is_removed_by_the_load(
    worker_sessions: Callable[[], Session], db_session: Session
) -> None:
    """Rule (contract CSV-6): after a load the table holds the rows of the file and no other."""
    stale = make_school_holiday_period(db_session, name="A period typed into the table by hand")
    stale_id = stale.id
    db_session.commit()

    outcome = holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)

    assert outcome.status == "success"
    assert outcome.records_inserted == 37
    rows = stored_periods(db_session)
    assert len(rows) == 37
    assert stale_id not in {row.id for row in rows}
    assert tuples_in_table(db_session) == tuples_in_file(REAL_CSV)


@pytest.mark.db
def test_a_replace_that_fails_keeps_every_old_row(
    worker_sessions: Callable[[], Session],
    db_session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract CSV-6, CSV-7, CV-7): delete and insert are ONE transaction."""
    holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)
    ids_before = [row.id for row in stored_periods(db_session)]
    changed_path = changed_copy_with_one_other_date(tmp_path)
    real_replace = holidays_repo.replace_school_periods
    statement_text = "DELETE statement text that must not reach a message"

    def replace_then_fail(session: Session, rows: Sequence[Mapping[str, Any]]) -> int:
        # The delete and the inserts really reach the database, then the
        # transaction breaks before its commit.
        assert real_replace(session, rows) == 37
        raise OperationalError(statement_text, None, RuntimeError("connection lost in a test"))

    monkeypatch.setattr(holidays_repo, "replace_school_periods", replace_then_fail)

    outcome = holiday_service.sync_school_calendar(worker_sessions, csv_path=changed_path)

    assert outcome.status == "failed"
    assert outcome.records_inserted == 0
    message = outcome.error_message or ""
    assert message.startswith("database error: OperationalError")
    assert statement_text not in message
    # Rolled back as a whole: the same 37 rows, with the old date.
    assert [row.id for row in stored_periods(db_session)] == ids_before
    assert tuples_in_table(db_session) == tuples_in_file(REAL_CSV)


@pytest.mark.db
def test_a_session_that_cannot_be_opened_fails_the_run_and_changes_nothing(
    worker_sessions: Callable[[], Session], db_session: Session, tmp_path: Path
) -> None:
    """Rule (contract CSV-7, CV-3): a SQLAlchemyError is a failed outcome, not a raise."""
    holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)
    ids_before = [row.id for row in stored_periods(db_session)]
    changed_path = changed_copy_with_one_other_date(tmp_path)
    # The loader asks for exactly one session; that one fails.
    sessions = failing_sessions(worker_sessions, fail_on_calls={1})

    outcome = holiday_service.sync_school_calendar(sessions, csv_path=changed_path)

    assert outcome.status == "failed"
    assert outcome.records_fetched == 37
    assert outcome.records_inserted == 0
    assert (outcome.error_message or "").startswith("database error: OperationalError")
    assert [row.id for row in stored_periods(db_session)] == ids_before


# ---------------------------------------------------------------------
# T-C-40: a broken file changes nothing
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(
    "build_broken_lines",
    [
        # One bad row after 36 good ones: the good ones are not loaded either.
        lambda: [
            *real_text().splitlines()[:-1],
            row_with(real_text().splitlines()[-1], end_date="2020-01-01"),
        ],
        # The header alone: an empty file must never wipe the table.
        lambda: [HEADER],
        # A wrong header above the real rows.
        lambda: [HEADER.replace("notes", "remarks"), *real_text().splitlines()[1:]],
    ],
    ids=["bad-last-row", "header-only", "wrong-header"],
)
def test_a_broken_file_gives_failed_and_the_table_is_untouched(
    build_broken_lines: Callable[[], list[str]],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    tmp_path: Path,
) -> None:
    """Rule (contract CSV-4, CSV-7, T-C-40): all or nothing; there is no "partial"."""
    holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)
    ids_before = [row.id for row in stored_periods(db_session)]
    broken_path = write_csv(tmp_path, build_broken_lines(), name="broken_school.csv")

    outcome = holiday_service.sync_school_calendar(worker_sessions, csv_path=broken_path)

    assert outcome.status == "failed"
    assert outcome.records_inserted == 0
    assert (outcome.error_message or "").startswith("school calendar: ")
    assert [row.id for row in stored_periods(db_session)] == ids_before
    assert tuples_in_table(db_session) == tuples_in_file(REAL_CSV)


@pytest.mark.db
def test_a_missing_file_gives_failed_and_the_table_is_untouched(
    worker_sessions: Callable[[], Session], db_session: Session, tmp_path: Path
) -> None:
    """Rule (contract CSV-1, CSV-4, T-C-40): a missing file can never wipe the table."""
    holiday_service.sync_school_calendar(worker_sessions, csv_path=REAL_CSV)
    ids_before = [row.id for row in stored_periods(db_session)]

    outcome = holiday_service.sync_school_calendar(
        worker_sessions, csv_path=tmp_path / "does_not_exist.csv"
    )

    assert outcome.status == "failed"
    assert outcome.error_message == "school calendar: file not found"
    assert [row.id for row in stored_periods(db_session)] == ids_before


# ---------------------------------------------------------------------
# The repository: what it refuses before any statement
# ---------------------------------------------------------------------
class _NoStatements:
    """A stand-in session that fails the test when a statement is sent."""

    def execute(self, *args: object, **kwargs: object) -> None:
        raise AssertionError("no statement may be sent in this test")


def test_replacing_with_no_rows_is_refused_before_the_delete() -> None:
    """Rule (contract CSV-4, I-13): an empty list would only wipe the table."""
    with pytest.raises(ValueError):
        holidays_repo.replace_school_periods(_NoStatements(), [])  # type: ignore[arg-type]
