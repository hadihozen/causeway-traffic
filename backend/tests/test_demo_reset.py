"""Tests of the demonstration reset (Phase 6 contract 11.1, T-M-20 to T-M-25).

No database and nothing executed: every step that would touch PostgreSQL is
replaced by a recorder on the reset module (RESET-3a), and no test creates or
drops a database. The settings are MADE-UP test input; their demonstration URL
points at a closed port, so even a mistake could reach nothing. The checks
look at the printed text and the log records, which must never hold a URL.
"""

import logging
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.core import config
from app.core.config import PROJECT_ROOT, Settings
from app.demo import calendars, generator, launcher, loader, reset
from app.demo.loader import LoadResult
from app.ml import ground_truth

# made-up test input: secrets and hosts that must never be printed.
MADEUP_SECRET: str = "closedport-placeholder"
MADEUP_DEMO_URL: str = (
    f"postgresql+psycopg://madeup_user:{MADEUP_SECRET}@127.0.0.1:59999/causeway_traffic_demo"
)
MADEUP_REMOTE_URL: str = (
    f"postgresql+psycopg://madeup_user:{MADEUP_SECRET}@db.example.org:5432/causeway_traffic_demo"
)
MADEUP_TODAY: date = date(2026, 11, 19)  # made-up "today" in Singapore
STEP_NAMES: tuple[str, ...] = (
    "recreate_database",
    "run_migrations",
    "load_seed",
    "demo_session_factory",
    "load_calendars",
)
INCOMPLETE_LINE: str = "the demonstration database is incomplete; run the reset again"


def madeup_demo_settings(**overrides: Any) -> Settings:
    """Made-up demonstration settings whose database URL points at a closed port."""
    values: dict[str, Any] = {
        "app_env": "development",
        "demo_mode": True,
        "demo_database_url": MADEUP_DEMO_URL,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class StepRecorder:
    """Replaces the reset's steps; records their names and arguments in call order."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.fail_at: str | None = None
        self.session_factory = object()  # a made-up session factory: never called

    def names(self) -> list[str]:
        return [name for name, _args, _kwargs in self.calls]

    def make(self, name: str, result: Any = None) -> Any:
        def step(*args: Any, **kwargs: Any) -> Any:
            self.calls.append((name, args, kwargs))
            if self.fail_at == name:
                raise RuntimeError("made-up failure of " + name)
            return result

        return step


@pytest.fixture
def steps(monkeypatch: pytest.MonkeyPatch) -> StepRecorder:
    """Every reset step, the bundle writer, the loader and running_children are recorders."""
    recorder = StepRecorder()
    for name in STEP_NAMES:
        result: Any = None
        if name == "demo_session_factory":
            result = recorder.session_factory
        elif name == "load_calendars":
            result = 37
        monkeypatch.setattr(reset, name, recorder.make(name, result))
    monkeypatch.setattr(
        reset.generator,
        "write_bundle",
        recorder.make("write_bundle", {"files": {"regions.json": {"sha256": "x", "rows": 4}}}),
    )
    monkeypatch.setattr(
        reset.loader,
        "run_load",
        recorder.make(
            "run_load",
            LoadResult(
                regions=4,
                records_offered=8064,
                records_inserted=8064,
                waits_deleted=0,
                waits_inserted=220,
            ),
        ),
    )
    monkeypatch.setattr(reset.launcher, "running_children", recorder.make("running_children", []))
    monkeypatch.setattr(reset, "configure_logging", lambda settings: None)
    monkeypatch.setattr(ground_truth, "singapore_date", lambda at: MADEUP_TODAY)
    return recorder


def printed(capsys: pytest.CaptureFixture[str]) -> str:
    """Everything the command printed, stdout and stderr together."""
    captured = capsys.readouterr()
    return captured.out + captured.err


def assert_no_url(text: str) -> None:
    """No piece of a database URL in a printed or logged text (CV6-2)."""
    assert "postgresql" not in text
    assert MADEUP_SECRET not in text
    assert "madeup_user" not in text
    assert "db.example.org" not in text


# ---------------------------------------------------------------------
# T-M-20 refusals (RESET-2, RESET-11)
# ---------------------------------------------------------------------
def test_the_reset_name_is_the_literal_demonstration_database_name() -> None:
    """T-M-20 (RESET-2): RESET_DATABASE_NAME == config.DEMO_DATABASE_NAME == the literal."""
    # Rule (contract RESET-2): the one database the reset may drop and create.
    assert reset.RESET_DATABASE_NAME == "causeway_traffic_demo"
    assert reset.RESET_DATABASE_NAME == config.DEMO_DATABASE_NAME


@pytest.mark.parametrize(
    "settings",
    [
        Settings(_env_file=None, app_env="development", demo_mode=False),
        Settings(_env_file=None, app_env="test", demo_mode=True),
        Settings(_env_file=None, app_env="test"),
    ],
    ids=["real-mode", "test-wins-over-demo", "test-mode"],
)
def test_the_reset_is_refused_without_demonstration_mode(
    steps: StepRecorder, capsys: pytest.CaptureFixture[str], settings: Settings
) -> None:
    """T-M-20 (RESET-2): real or test mode -> exit 2, no step called."""
    # Rule (contract RESET-2): main refuses unless settings.database_mode == "demo".
    exit_code = reset.main(["--end-date", "2026-09-30"], settings=settings)
    assert exit_code == 2
    assert "demo_reset.ps1" in printed(capsys)
    assert steps.names() == []


def test_a_demonstration_url_on_another_host_is_refused_without_printing_it(
    steps: StepRecorder, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """T-M-20 (RESET-2, CV6-2): host db.example.org -> exit 2 naming DEMO_DATABASE_URL, no URL."""
    settings = madeup_demo_settings(demo_database_url=MADEUP_REMOTE_URL)
    caplog.set_level(logging.DEBUG)
    # Rule (contract RESET-2): the host must be 127.0.0.1 or localhost.
    exit_code = reset.main(["--end-date", "2026-09-30"], settings=settings)
    text = printed(capsys)
    assert exit_code == 2
    assert "DEMO_DATABASE_URL" in text
    assert_no_url(text)
    assert_no_url(caplog.text)
    assert steps.names() == []


@pytest.mark.parametrize("database", ["causeway_traffic", "causeway_traffic_test", "postgres"])
def test_a_demonstration_url_naming_another_database_is_refused(
    steps: StepRecorder,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    database: str,
) -> None:
    """T-M-20 (RESET-2): DEMO_DATABASE_URL naming the real or test database -> exit 2.

    Settings refuse such a URL when they are built, so the made-up settings are
    copied without validation, as a broken environment could present them.
    """
    settings = madeup_demo_settings().model_copy(
        update={"demo_database_url": MADEUP_DEMO_URL.replace("causeway_traffic_demo", database)}
    )
    caplog.set_level(logging.DEBUG)
    # Rule (contract RESET-2): the URL's database name must be causeway_traffic_demo.
    exit_code = reset.main(["--end-date", "2026-09-30"], settings=settings)
    text = printed(capsys)
    assert exit_code == 2
    assert "DEMO_DATABASE_URL" in text
    assert_no_url(text)
    assert_no_url(caplog.text)
    assert steps.names() == []


@pytest.mark.parametrize("end_date", ["2026-11-19", "2026-11-20", "2027-01-01"])
def test_an_end_date_that_has_not_ended_is_refused(
    steps: StepRecorder, capsys: pytest.CaptureFixture[str], end_date: str
) -> None:
    """T-M-20 (RESET-2): --end-date today or later in Singapore -> exit 2, nothing dropped."""
    # Rule (contract RESET-2): "the last generated day must have ended".
    exit_code = reset.main(["--end-date", end_date], settings=madeup_demo_settings())
    assert exit_code == 2
    assert "the last generated day must have ended" in printed(capsys)
    assert "recreate_database" not in steps.names()
    assert steps.names() == []


@pytest.mark.parametrize("days", ["6", "121"])
def test_a_number_of_days_outside_7_to_120_is_refused(steps: StepRecorder, days: str) -> None:
    """T-M-20 (RESET-2): --days must be 7 to 120 -> exit 2 otherwise, nothing dropped."""
    # Rule (contract RESET-2): --days 7 to 120.
    exit_code = reset.main(
        ["--end-date", "2026-09-30", "--days", days], settings=madeup_demo_settings()
    )
    assert exit_code == 2
    assert steps.names() == []


def test_a_running_demonstration_is_refused_before_anything_is_dropped(
    steps: StepRecorder, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-20 (RESET-11): running_children returns ["api"] -> exit 2, recreate never called."""
    seen: list[dict[str, Any]] = []

    def running_children(**kwargs: Any) -> list[str]:
        seen.append(kwargs)
        return ["api"]

    monkeypatch.setattr(reset.launcher, "running_children", running_children)
    # Rule (contract RESET-11): refuse while the state file lists a live demonstration process.
    exit_code = reset.main(["--end-date", "2026-09-30"], settings=madeup_demo_settings())
    assert exit_code == 2
    assert "demo_launch.ps1 -Action stop" in printed(capsys)
    assert steps.names() == []
    assert len(seen) == 1
    assert seen[0]["state_file"] == launcher.STATE_FILE


# ---------------------------------------------------------------------
# T-M-21 the two statements (RESET-3)
# ---------------------------------------------------------------------
def test_the_two_statements_are_exactly_the_contract_texts() -> None:
    """T-M-21 (RESET-3): DROP and CREATE rendered without a connection, the name quoted."""
    # Rule (contract RESET-3): composed with sql.Identifier(RESET_DATABASE_NAME) only.
    drop, create = reset.reset_statements()
    assert drop.as_string(None) == 'DROP DATABASE IF EXISTS "causeway_traffic_demo" WITH (FORCE)'
    assert create.as_string(None) == (
        "CREATE DATABASE \"causeway_traffic_demo\" WITH ENCODING 'UTF8' TEMPLATE template0"
    )


# ---------------------------------------------------------------------
# T-M-22 only reset.py creates or drops a database (RESET-10)
# ---------------------------------------------------------------------
TEXT_SUFFIXES: frozenset[str] = frozenset(
    {".py", ".ps1", ".psm1", ".sql", ".sh", ".bat", ".cmd", ".txt", ".md", ".ini", ".toml"}
)
DATABASE_DDL: re.Pattern[str] = re.compile(r"\b(create|drop)\s+database\b", re.IGNORECASE)


def test_only_the_reset_module_contains_create_or_drop_database() -> None:
    """T-M-22 (RESET-10): no text file of backend/app or scripts but reset.py holds them."""
    found: set[str] = set()
    scanned = 0
    for root in (PROJECT_ROOT / "backend" / "app", PROJECT_ROOT / "scripts"):
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
                continue
            scanned += 1
            # Rule (contract RESET-10): reset.py is the only such file.
            if DATABASE_DDL.search(path.read_text(encoding="utf-8", errors="replace")):
                found.add(path.relative_to(PROJECT_ROOT).as_posix())
    assert scanned > 50
    assert found == {"backend/app/demo/reset.py"}


# ---------------------------------------------------------------------
# T-M-23 the order of the steps (RESET-3a, RESET-7, RESET-8, RESET-9)
# ---------------------------------------------------------------------
def test_main_calls_the_seven_steps_in_order_and_prints_no_url(
    steps: StepRecorder, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """T-M-23 (RESET-3a, RESET-7, RESET-8): the order, the arguments, exit 0, no URL."""
    settings = madeup_demo_settings()
    caplog.set_level(logging.DEBUG)
    # Rule (contract RESET-3a): recreate, migrate, seed, factory, calendars, bundle, load.
    exit_code = reset.main(
        ["--seed", "77", "--days", "7", "--end-date", "2026-09-07"], settings=settings
    )
    text = printed(capsys)
    assert exit_code == 0
    assert steps.names() == [
        "running_children",
        "recreate_database",
        "run_migrations",
        "load_seed",
        "demo_session_factory",
        "load_calendars",
        "write_bundle",
        "run_load",
    ]
    calls = {name: (args, kwargs) for name, args, kwargs in steps.calls}
    for name in ("recreate_database", "run_migrations", "load_seed", "demo_session_factory"):
        assert calls[name][0] == (settings,)
    calendar_args, calendar_kwargs = calls["load_calendars"]
    assert calendar_args[0] is steps.session_factory
    assert list(calendar_args[1]) == [2026, 2027]
    bundle_args, bundle_kwargs = calls["write_bundle"]
    assert Path(bundle_args[0]) == generator.GENERATED_DIR.resolve()
    assert bundle_kwargs == {
        "seed": 77,
        "start_date": date(2026, 9, 1),
        "end_date": date(2026, 9, 7),
    }
    load_args, load_kwargs = calls["run_load"]
    assert load_args == (steps.session_factory, settings)
    assert Path(load_kwargs["bundle_dir"]) == generator.GENERATED_DIR.resolve()
    assert load_kwargs["today"] == MADEUP_TODAY
    assert "demo_launch.ps1 -Action start" in text
    assert_no_url(text)
    assert_no_url(caplog.text)


@pytest.mark.parametrize(
    "failing_step",
    ["run_migrations", "load_seed", "load_calendars", "write_bundle", "run_load"],
)
def test_a_step_that_fails_after_the_drop_gives_exit_1_and_the_incomplete_line(
    steps: StepRecorder, capsys: pytest.CaptureFixture[str], failing_step: str
) -> None:
    """T-M-23 (RESET-9): a failure after recreate_database -> exit 1, "incomplete" printed."""
    steps.fail_at = failing_step
    # Rule (contract RESET-9): "the demonstration database is incomplete; run the reset again".
    exit_code = reset.main(["--end-date", "2026-09-30"], settings=madeup_demo_settings())
    text = printed(capsys)
    assert exit_code == 1
    assert INCOMPLETE_LINE in text
    assert steps.names()[1] == "recreate_database"
    assert steps.names()[-1] == failing_step
    assert_no_url(text)


# ---------------------------------------------------------------------
# T-M-24 the PowerShell wrapper (RESET-1)
# ---------------------------------------------------------------------
def test_the_powershell_wrapper_sets_demo_mode_for_the_child_only() -> None:
    """T-M-24 (RESET-1): literal name, DEMO_MODE, a finally, no database parameter, no kill."""
    text = (PROJECT_ROOT / "scripts" / "demo_reset.ps1").read_text(encoding="utf-8")
    # Rule (contract RESET-1): the script's fixed content.
    assert "$DemoDatabaseName = 'causeway_traffic_demo'" in text
    assert "DEMO_MODE" in text
    assert "APP_ENV" in text
    assert re.search(r"\bfinally\b", text) is not None
    assert "-m app.demo.reset" in text
    assert "Set-StrictMode -Version Latest" in text
    assert text.isascii()
    param_block = re.search(r"param\s*\((.*?)\)\s*\n", text, re.IGNORECASE | re.DOTALL)
    assert param_block is not None
    parameters = re.findall(r"\$(\w+)", param_block.group(1))
    assert parameters == ["Seed", "Days"]
    assert re.search(r"stop-process\s+-name", text, re.IGNORECASE) is None
    assert re.search(r"taskkill\s+/im", text, re.IGNORECASE) is None


# ---------------------------------------------------------------------
# T-M-25 the offline calendars (RESET-6)
# ---------------------------------------------------------------------
def test_the_singapore_rows_come_from_the_offline_library() -> None:
    """T-M-25 (RESET-6): SG rows of 2026, source holidays_library, Christmas included."""
    # Rule (contract RESET-6): country_holidays("SG", years=year), nationwide, no subdivision.
    rows = calendars.singapore_library_rows(2026)
    assert len(rows) >= 10
    assert {row.country_code for row in rows} == {"SG"}
    assert {row.source for row in rows} == {"holidays_library"}
    assert all(row.is_nationwide for row in rows)
    assert all(tuple(row.subdivision_codes) == () for row in rows)
    assert all(row.holiday_date.year == 2026 for row in rows)
    assert date(2026, 12, 25) in {row.holiday_date for row in rows}
    assert date(2026, 8, 9) in {row.holiday_date for row in rows}  # National Day


def test_the_calendar_loader_refuses_any_database_but_the_demonstration_one() -> None:
    """T-M-25 (RESET-6): load_calendars writes only into causeway_traffic_demo."""

    class MadeupResult:
        def scalar_one(self) -> str:
            return "causeway_traffic"

    class MadeupSession:
        """A made-up session that says it is connected to the real database."""

        def __init__(self) -> None:
            self.statements: list[str] = []
            self.commits = 0

        def __enter__(self) -> "MadeupSession":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, statement: Any, *args: Any, **kwargs: Any) -> MadeupResult:
            self.statements.append(str(statement))
            return MadeupResult()

        def commit(self) -> None:
            self.commits += 1

    session = MadeupSession()
    # Rule (contract RESET-6): the offline calendars exist only in the demonstration database.
    with pytest.raises(ValueError, match="causeway_traffic_demo"):
        reset.load_calendars(lambda: session, [2026])
    assert session.statements == ["SELECT current_database()"]
    assert session.commits == 0


def test_the_reset_imports_the_demo_modules_as_module_objects() -> None:
    """T-M-23 (RESET-3a): generator, loader and launcher are reached through the module objects."""
    # Rule (contract RESET-3a): a test patches reset.generator.write_bundle and the others.
    assert reset.generator is generator
    assert reset.loader is loader
    assert reset.launcher is launcher


@pytest.mark.parametrize(
    "query",
    ["?host=192.0.2.10", "?hostaddr=192.0.2.10", "?port=6543", "?dbname=causeway_traffic"],
)
def test_a_demonstration_url_whose_query_redirects_the_connection_is_refused(
    steps: StepRecorder, capsys: pytest.CaptureFixture[str], query: str
) -> None:
    """T-M-20 (RESET-2, changes after review): the query part may not choose host or database.

    psycopg lets host, port and dbname in the query override the URL's own
    parts, so the "this PC only" check of the host would not hold.
    """
    settings = madeup_demo_settings().model_copy(
        update={"demo_database_url": MADEUP_DEMO_URL + query}  # made-up test input
    )

    exit_code = reset.main(["--end-date", "2026-09-30"], settings=settings)

    text = printed(capsys)
    assert exit_code == 2
    assert "must not carry host, port or database options" in text
    assert_no_url(text)
    assert steps.names() == []
