"""The Phase 10 end-to-end helper: arguments, modes, the order of the steps, the clean-up.

    powershell -NoProfile -ExecutionPolicy Bypass -File .\\scripts\\p10_run.ps1 -Mode e2e -Who "..."

Modes (contract section 2):

e2e      TEST MODE. Runs the 14 integration steps in order from a clean start
         of the TEST database causeway_traffic_test and writes a record. It has
         no parameter for a database, an address or a port: the database is a
         constant and the API is the constant http://127.0.0.1:8011. With
         -AppRehearsal it only tries the app mechanisms (5.6).
observe  The REAL system, read-only: what can be SEEN of steps 1 to 11.
counts   Read-only row counts of one database.
cleanup  Ends what a killed e2e run left behind (reads its processes.json).

Exit codes of the e2e mode: 0 step 1 is pass_verified_not_started, steps 2 to
14 pass and every check passed; 1 at least one fail; 2 refused before anything
was started or changed; 3 no fail, but something was not run (for example no
emulator); 4 stopped by an unexpected error or Ctrl+C (clean-up done, record
written); 5 a guard failed after the run had started (everything stopped).

Honesty: every waiting-time report of an e2e run is MADE-UP test data in the
test database; the forecaster is trained on a MADE-UP dataset; nothing an e2e
run shows is a result about traffic or about model quality.
"""

import argparse
import os
import secrets
import signal
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import httpx

from p10 import app_step, guard, observe, prepare, procs, sql, steps
from p10 import record as rec

MODES: Final[tuple[str, ...]] = ("e2e", "observe", "counts", "cleanup")
# The whole run. The contract's starting value was 45 minutes; on the shared PC
# a run without an emulator already took 25 minutes (the probe: 9), and a run
# with one adds a Gradle build and two app tests, so the limit is 75 minutes.
WHOLE_RUN_SECONDS: Final[float] = 75 * 60

# Waits in seconds (ST10-7). Where a value is larger than the contract's
# starting value (API ready 60, collector rows 120, second worker 60) it was
# raised because the shared PC was several times slower than in the probe.
# The first two live in steps.py: the notes of steps 2 and 3 quote them.
WAIT_API_READY: Final[float] = steps.WAIT_API_READY_SECONDS
WAIT_COLLECTORS: Final[float] = steps.WAIT_COLLECTORS_SECONDS
WAIT_DETECTION: Final[float] = 180
WAIT_FORECAST: Final[int] = 480
FORECAST_POLL: Final[int] = 20
TIMEOUT_DOCKER: Final[float] = 30
TIMEOUT_SECOND_WORKER: Final[float] = 120
SECONDS_AFTER_LAST_POLL: Final[float] = 30


# Said BEFORE a run with -Emulator starts (and written into its record).
EMULATOR_NOTICE: Final[str] = (
    "NOTE: a run with -Emulator removes the app and its sign-in from the emulator. A guest "
    "made there against another API is lost; the next start of your own build makes a new "
    "guest."
)


class UsageError(Exception):
    """The command line is not acceptable (exit code 2, nothing started)."""


class Refused(Exception):
    """A refusal before anything was started or changed (exit code 2)."""


class StopRun(Exception):
    """The run cannot go on; the reason is already in the record (exit code 1)."""


class _Parser(argparse.ArgumentParser):
    """argparse that raises UsageError instead of ending the process."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise UsageError(message)


@dataclass
class Options:
    """The checked command line."""

    mode: str
    who: str
    run_name: str
    work_dir: Path
    emulator: str | None = None
    app_rehearsal: bool = False
    regions: str = "fixture"
    collect_seconds: int = 300
    max_polls: int = 3
    detector_threads: int = 4
    skip_restart_check: bool = False
    container: str = "causeway-db-1"
    db_user: str = "causeway"
    database: str = guard.DEV_DATABASE
    api_base: str = observe.DEFAULT_API_BASE
    compare_with: Path | None = None

    @property
    def run_dir(self) -> Path:
        """RUN = <WorkDir>/<RunName>."""
        return self.work_dir / self.run_name


@dataclass
class World:
    """Everything of the outside world a run uses. A test hands in stand-ins."""

    run: Callable[..., Any] = procs.run_command
    os_layer: Any = procs.REAL_OS
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    utcnow: Callable[[], datetime] = lambda: datetime.now(UTC)
    environ: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))
    http_client: Any = None
    say: Callable[[str], None] = lambda text: print(text, flush=True)
    python: str = sys.executable
    root: Path = guard.ROOT


def default_work_dir(environ: Mapping[str, str]) -> Path:
    """%LOCALAPPDATA%/CausewayP10 (a folder outside the project)."""
    base = environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "CausewayP10"


def parse_arguments(
    argv: list[str], *, environ: Mapping[str, str], now: datetime, root: Path = guard.ROOT
) -> Options:
    """Read and check the command line. Raises UsageError (exit code 2)."""
    parser = _Parser(prog="p10_run", add_help=True)
    parser.add_argument("--mode")
    parser.add_argument("--who")
    parser.add_argument("--run-name")
    parser.add_argument("--work-dir")
    parser.add_argument("--emulator")
    parser.add_argument("--app-rehearsal", action="store_true")
    parser.add_argument("--regions", default="fixture")
    parser.add_argument("--collect-seconds", type=int, default=300)
    parser.add_argument("--max-polls", type=int, default=3)
    parser.add_argument("--detector-threads", type=int, default=4)
    parser.add_argument("--skip-restart-check", action="store_true")
    parser.add_argument("--container", default="causeway-db-1")
    parser.add_argument("--db-user", default="causeway")
    parser.add_argument("--database")
    parser.add_argument("--api-base")
    parser.add_argument("--compare-with")
    args = parser.parse_args(argv)

    if args.mode not in MODES:
        raise UsageError("-Mode must be one of: " + ", ".join(MODES))
    if not args.who or not args.who.strip():
        raise UsageError(
            "-Who is required in every mode: who really runs this command, for example "
            '-Who "owner (by hand)". Nothing was started.'
        )
    if args.mode == "cleanup" and not args.run_name:
        raise UsageError("-Mode cleanup needs -RunName <the run that was killed>")
    run_name = args.run_name or now.astimezone(UTC).strftime("run_%Y%m%d_%H%M%SZ")
    if not guard.valid_run_name(run_name):
        raise UsageError("-RunName may hold letters, digits, '_' and '-' only")
    work_dir = Path(args.work_dir) if args.work_dir else default_work_dir(environ)
    if guard.is_inside(work_dir, root):
        raise UsageError("-WorkDir lies inside the project folder; choose a folder outside it")

    # The e2e mode has NO option that names a database, an address or a port.
    if args.mode != "counts" and args.database is not None:
        raise UsageError("-Database belongs to -Mode counts only")
    if args.mode != "observe" and args.api_base is not None:
        raise UsageError("-ApiBase belongs to -Mode observe only")
    if args.mode != "counts" and args.compare_with is not None:
        raise UsageError("-CompareWith belongs to -Mode counts only")
    if args.mode != "e2e" and (args.emulator or args.app_rehearsal or args.skip_restart_check):
        raise UsageError("-Emulator, -AppRehearsal and -SkipRestartCheck belong to -Mode e2e only")

    if args.regions not in ("fixture", "project"):
        raise UsageError("-Regions must be fixture or project")
    if not 120 <= args.collect_seconds <= 600:
        raise UsageError("-CollectSeconds must be from 120 to 600")
    if args.max_polls not in (2, 3):
        raise UsageError("-MaxPolls must be 2 or 3 (a run makes at most 3 collection cycles)")
    if not 1 <= args.detector_threads <= 16:
        raise UsageError("-DetectorThreads must be from 1 to 16")
    if args.emulator is not None and not guard.valid_emulator_serial(args.emulator):
        raise UsageError("-Emulator must be the adb serial of an emulator: emulator-<number>")
    if args.app_rehearsal and not args.emulator:
        raise UsageError("-AppRehearsal needs -Emulator <serial>")
    database = args.database or guard.DEV_DATABASE
    if database not in guard.ALLOWED_DATABASES:
        raise UsageError("-Database must be one of: " + ", ".join(guard.ALLOWED_DATABASES))
    api_base = args.api_base or observe.DEFAULT_API_BASE
    try:
        api_base = observe.check_api_base(api_base)
    except ValueError as error:
        raise UsageError(f"-ApiBase: {error}") from None
    try:
        sql.psql_command(args.container, args.db_user, guard.TEST_DATABASE)
    except ValueError as error:
        raise UsageError(f"-Container or -DbUser: {error}") from None
    return Options(
        mode=args.mode,
        who=args.who.strip(),
        run_name=run_name,
        work_dir=work_dir,
        emulator=args.emulator,
        app_rehearsal=args.app_rehearsal,
        regions=args.regions,
        collect_seconds=args.collect_seconds,
        max_polls=args.max_polls,
        detector_threads=args.detector_threads,
        skip_restart_check=args.skip_restart_check,
        container=args.container,
        db_user=args.db_user,
        database=database,
        api_base=api_base,
        compare_with=Path(args.compare_with) if args.compare_with else None,
    )


def run_dir_problem(run_dir: Path, root: Path) -> str | None:
    """RUN must lie outside the project and must not exist or must be empty."""
    if guard.is_inside(run_dir, root):
        return "the run folder lies inside the project folder"
    if run_dir.exists() and (not run_dir.is_dir() or any(run_dir.iterdir())):
        return "the run folder already exists and is not empty; choose another -RunName"
    return None


def read_text(path: Path) -> str:
    """A log file as text ("" when it does not exist yet)."""
    try:
        return Path(path).read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return ""


# ---------------------------------------------------------------------
# One e2e run
# ---------------------------------------------------------------------
class E2ERun:
    """The state and the steps of one e2e run (or one rehearsal)."""

    def __init__(self, options: Options, world: World) -> None:
        self.o = options
        self.w = world
        self.started = world.utcnow()
        self.started_monotonic = world.monotonic()
        self.run_dir = options.run_dir
        self.rehearsal = options.app_rehearsal
        self.record = rec.new_record(
            run_name=options.run_name,
            mode="e2e_rehearsal" if self.rehearsal else "e2e",
            who=options.who,
            started=self.started,
            database=guard.TEST_DATABASE,
            regions=options.regions,
        )
        self.levels_note = rec.LEVELS_SENTENCE
        self.forced_exit: int | None = None
        self.tools: Any = None
        self.dev_reader: Any = None
        self.token: str | None = None
        self.report_id: Any = None
        self.report_observed_utc: str | None = None
        self.report_wait: Any = None
        self.generated_utc: str | None = None
        self.serving: str | None = None
        self.step11_snapshot: tuple[Any, Any] | None = None
        self.second_worker_ran = False
        self.wait_count_before: int | None = None
        self.step13_window: tuple[datetime | None, datetime | None] = (None, None)
        self.app_part_passed = False
        self.owner_start: dict[str, Any] = {}
        # The newest REAL forecast cycle at the start (read-only counts).
        self.owner_forecast_start: dict[str, Any] = {}
        self.home_snapshots = 0
        self.worker_deadline: float = 0.0
        self.worker_log: Path | None = None
        self.closed_run: Any = None
        # Free physical memory when the run started (only read with an emulator).
        self.available_mb_at_start: int | None = None
        self._checks: dict[str, rec.CheckRecord] = {}

    # -----------------------------------------------------------------
    # Small helpers
    # -----------------------------------------------------------------
    def environment(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        """The test environment of one child process (G10-1)."""
        return guard.test_environment(
            self.run_dir,
            parent=self.w.environ,
            start_hour_utc=self.started.hour,
            extra=extra,
            root=self.w.root,
        )

    def say(self, text: str) -> None:
        self.w.say(text)

    def check_time(self) -> None:
        """The whole run has a time limit (WHOLE_RUN_SECONDS, 75 minutes)."""
        if self.w.monotonic() - self.started_monotonic > WHOLE_RUN_SECONDS:
            raise TimeoutError("the whole run took longer than 75 minutes")

    def begin(self, number: int) -> None:
        self.check_time()
        self.record.step(number).started_utc = rec.utc_iso(self.w.utcnow())

    def finish(
        self, number: int, verdict: steps.Verdict, *, what: str, commands: list[str]
    ) -> bool:
        """Write a step into the record and print its console line. True when it passed."""
        line = rec.set_step(
            self.record,
            number,
            verdict.result,
            note=verdict.note,
            evidence=verdict.evidence,
            row_ids=verdict.row_ids,
            what=what,
            commands=commands,
        )
        if line.started_utc is None:
            line.started_utc = rec.utc_iso(self.w.utcnow())
        line.finished_utc = rec.utc_iso(self.w.utcnow())
        self.say(rec.console_line(line))
        return verdict.result in (rec.PASS, rec.PASS_VERIFIED)

    def need(self, passed: bool) -> None:
        """The first fail of steps 1 to 11 ends the run."""
        if not passed:
            raise StopRun()

    def check(self, check_id: str, title: str) -> rec.CheckRecord:
        """The record line of an extra check (made on first use, in order)."""
        key = f"{check_id}|{title}"
        if key not in self._checks:
            self._checks[key] = rec.CheckRecord(id=check_id, title=title)
            self.record.checks.append(self._checks[key])
        return self._checks[key]

    def finish_check(self, check: rec.CheckRecord, verdict: steps.Verdict) -> None:
        rec.set_check(
            self.record, check, verdict.result, evidence=verdict.evidence, note=verdict.note
        )
        self.say(rec.check_console_line(check))

    def docker(self, arguments: list[str]) -> Any:
        return self.w.run(
            ["docker", *arguments],
            env=self.environment(),
            cwd=self.run_dir if self.run_dir.exists() else self.w.root,
            timeout=TIMEOUT_DOCKER,
        )

    def container_status(self) -> str:
        done = self.docker(
            ["ps", "--filter", f"name={self.o.container}", "--format", "{{.Status}}"]
        )
        return done.output.strip()

    def save_sample(
        self, name: str, method: str, path: str, auth: str, body: Any, status: Any, answer: Any
    ) -> None:
        if status is None:
            return
        rec.save_sample(
            self.run_dir,
            name,
            method=method,
            path=path,
            auth=auth,
            request_body=body,
            status=int(status),
            body=answer,
        )

    def wait_until(self, seconds: float, probe: Callable[[], bool], pause: float = 2.0) -> bool:
        """Call probe() until it returns True or the time is over."""
        limit = self.w.monotonic() + seconds
        while True:
            if probe():
                return True
            if self.w.monotonic() >= limit:
                return False
            self.check_time()
            self.w.sleep(pause)

    # -----------------------------------------------------------------
    # Before anything is started (G10-9, CS10-1, CS10-2)
    # -----------------------------------------------------------------
    def refuse_or_prepare(self) -> None:
        """Every refusal of G10-9, then the guard program, then the new folders."""
        present = guard.url_names_set(self.w.environ)
        if present:
            # Only the NAME is printed, never the value.
            raise Refused(
                "set in this window (the value is not shown): "
                + ", ".join(present)
                + ". Open a new window without it."
            )
        problem = run_dir_problem(self.run_dir, self.w.root)
        if problem:
            raise Refused(problem)
        hint = f'-Mode cleanup -RunName <name of the run that was killed> -Who "{self.o.who}"'
        listener = self.w.os_layer.listener(guard.API_PORT)
        if listener is not None:
            raise Refused(
                f"port {guard.API_PORT} is in use (process {listener}). If an earlier run was "
                f"killed, run: {hint}"
            )
        if "(healthy)" not in self.container_status():
            raise Refused(f"the container {self.o.container} is not running and healthy")
        reader = self.make_reader(guard.TEST_DATABASE)
        connections = reader.number(sql.SQL_OTHER_CONNECTIONS, database=guard.TEST_DATABASE)
        if connections != 0:
            raise Refused(
                f"{connections} other connection(s) to {guard.TEST_DATABASE} exist (a backend "
                f"test run, or an earlier run that was killed: {hint})"
            )
        if self.o.emulator:
            self.say("[P10] " + EMULATOR_NOTICE)
            available = self.w.os_layer.available_memory()
            self.available_mb_at_start = available // 2**20
            # The options were written into the record before this check.
            self.record.options["free_memory_mb_at_start"] = self.available_mb_at_start
            if available < app_step.LOW_MEMORY_WARNING_BYTES:
                self.say(
                    "[P10] LOW MEMORY: less than 3 GB is free. The run goes on, but it will be "
                    "slow; close other programs (a browser) before the next run."
                )
                self.record.options["free_memory_note"] = (
                    "LOW MEMORY at the start (less than 3 GB free): timings are slower"
                )
            self.say(
                f"[P10] free physical memory at the start, emulator booted: "
                f"{self.available_mb_at_start} MB"
            )
            reason = app_step.emulator_refusal(
                serial=self.o.emulator,
                run=self.w.run,
                environment=self.environment(),
                cwd=self.w.root,
                now_epoch=self.w.utcnow().timestamp(),
                available_memory=available,
                full_run=not self.rehearsal,
            )
            if reason:
                raise Refused(reason)

        # CS10-2: the new folders and processes.json.
        for name in (
            "images", "label_pool", "ultralytics", "ml/datasets", "ml/models", "ml/evaluation",
            "logs", "samples", "screenshots",
        ):  # fmt: skip
            (self.run_dir / name).mkdir(parents=True, exist_ok=True)
        book = procs.ProcessBook(
            self.run_dir,
            os_layer=self.w.os_layer,
            sleep=self.w.sleep,
            monotonic=self.w.monotonic,
            python=self.w.python,
        )
        book.save()
        client = self.w.http_client or httpx.Client(trust_env=False, timeout=30.0)
        self.tools = procs.RunTools(
            run_dir=self.run_dir,
            root=self.w.root,
            python=self.w.python,
            run=self.w.run,
            environment=self.environment,
            reader=reader,
            book=book,
            api=guard.TestApi(client),
            say=self.say,
            sleep=self.w.sleep,
            monotonic=self.w.monotonic,
            utcnow=self.w.utcnow,
        )
        # G10-2, G10-3: the guard program, before the clean start.
        reason = prepare.run_guard(self.tools, "guard_1.log")
        if reason:
            raise Refused(f"the test-mode guard refused: {reason}")
        self.say("[P10] guard ok: app_env=test database_mode=test database=causeway_traffic_test")

    def make_reader(self, database: str) -> sql.Reader:
        return sql.Reader(
            self.w.run,
            container=self.o.container,
            user=self.o.db_user,
            database=database,
            environment=self.environment(),
            working_dir=self.w.root,
        )

    # -----------------------------------------------------------------
    # The owner's system (RC10-3): looked at, never touched
    # -----------------------------------------------------------------
    def owner_snapshot(self) -> dict[str, Any]:
        snapshot: dict[str, Any] = {}
        done = self.docker(
            ["inspect", "--format", "{{.State.StartedAt}} {{.RestartCount}}", self.o.container]
        )
        snapshot["container_started_and_restart_count"] = done.output.strip()
        pid = self.w.os_layer.listener(guard.OWNER_API_PORT)
        snapshot["port_8000_listener_pid"] = pid
        snapshot["port_8000_listener_created"] = self.w.os_layer.create_time(pid) if pid else None
        try:
            if self.dev_reader is None:
                self.dev_reader = self.make_reader(guard.DEV_DATABASE)
            holders = self.dev_reader.select(sql.SQL_LOCK_HOLDER, database=guard.DEV_DATABASE)
            snapshot["collector_lock_backend_pid"] = [int(row["pid"]) for row in holders] or None
        except sql.SqlError as error:
            snapshot["collector_lock_backend_pid"] = f"not read: {error}"
        return snapshot

    def owner_forecast_state(self) -> dict[str, Any]:
        """The newest REAL forecast cycle (counts only): recent? how many fallback rows?"""
        try:
            if self.dev_reader is None:
                self.dev_reader = self.make_reader(guard.DEV_DATABASE)
            row = self.dev_reader.select(sql.SQL_NEWEST_CYCLE_STATE)[0]
            return {
                "rows": int(row["n"]),
                "fallback_rows": int(row["fallback_rows"]),
                "is_recent": sql.as_bool(row.get("is_recent")) is True,
            }
        except (sql.SqlError, IndexError, KeyError, ValueError) as error:
            return {"not_read": f"{type(error).__name__}"}

    def owner_block(self) -> None:
        """Compare the owner's system at the start and at the end of the run."""
        end = self.owner_snapshot()
        block: dict[str, Any] = {"at_start": self.owner_start, "at_end": end}
        numbers: dict[str, int | None] = dict.fromkeys(
            ("finished", "failed", "cycles", "fallback_rows")
        )
        try:
            since = observe.time_text(self.started)
            activity = self.dev_reader.select(sql.SQL_ACTIVITY_SINCE, since=since)[0]
            numbers = {
                "finished": int(activity["collect_images_finished"]),
                "failed": int(activity["collect_images_failed"]),
                "cycles": int(activity["forecast_cycles"]),
                "fallback_rows": int(activity["forecast_fallback_rows"]),
            }
            block["real_collect_images_runs_finished_during_the_run"] = numbers["finished"]
            block["real_collect_images_runs_failed_during_the_run"] = numbers["failed"]
            block["real_forecast_cycles_during_the_run"] = numbers["cycles"]
            block["real_forecast_rows_answered_by_the_fallback_during_the_run"] = numbers[
                "fallback_rows"
            ]
        except (sql.SqlError, IndexError, KeyError, AttributeError, ValueError) as error:
            block["real_activity"] = f"not read: {error}"
        block["newest_real_forecast_cycle_at_start"] = self.owner_forecast_start
        minutes = (self.w.monotonic() - self.started_monotonic) / 60
        changed = [
            f"{key}: {self.owner_start.get(key)} -> {end.get(key)}"
            for key in sorted(end)
            if self.owner_start.get(key) != end.get(key)
        ]
        changed += steps.owner_activity_problems(
            minutes=minutes,
            lock_held=bool(self.owner_start.get("collector_lock_backend_pid")),
            polls_finished=numbers["finished"],
            polls_failed=numbers["failed"],
            cycles=numbers["cycles"],
            forecast_recent_at_start=self.owner_forecast_start.get("is_recent") is True,
            fallback_rows_at_start=self.owner_forecast_start.get("fallback_rows"),
            fallback_rows_during=numbers["fallback_rows"],
        )
        if changed:
            block["LOUD"] = "OWNER SYSTEM CHANGED DURING THE RUN: " + "; ".join(changed)
            self.say("[P10] " + block["LOUD"])
        else:
            block["changed"] = "no: the container, the listener on port 8000 and the lock "
            block["changed"] += "holder were the same at the start and at the end"
            # Only what was really read is added (counts of the real database).
            if numbers["failed"] is not None:
                block["changed"] += (
                    f"; {numbers['failed']} of {numbers['finished']} real collect_images runs "
                    f"of that time failed; {numbers['cycles']} real forecast cycles were stored, "
                    f"{numbers['fallback_rows']} of their rows answered by the fallback"
                )
        self.record.owner_system = block

    # -----------------------------------------------------------------
    # Steps 1 and 2
    # -----------------------------------------------------------------
    def step1(self) -> None:
        self.begin(1)
        status_text = self.container_status()
        ready = self.docker(
            ["exec", self.o.container, "pg_isready", "-U", self.o.db_user, "-d",
             guard.TEST_DATABASE]
        )  # fmt: skip
        server = self.tools.reader.select(sql.SQL_SERVER)
        database = server[0]["database"] if server else ""
        clean = prepare.clean_start(self.tools)
        if clean.exit_code == 2:
            raise Refused(clean.reason)
        verdict = steps.rule_step1(
            status_text=status_text,
            pg_isready_code=ready.returncode,
            database=database,
            counts_problem=None if clean.ok else clean.reason,
        )
        if server:
            verdict.evidence.insert(1, f"server time {server[0]['now_utc']} (UTC)")
        if clean.ok:
            verdict.evidence.append(f"clean start took {clean.seconds} s")
        self.need(
            self.finish(
                1,
                verdict,
                what=(
                    "Verified running (NOT started by this run); test database rebuilt empty "
                    "and seeded"
                ),
                commands=["docker ps", "pg_isready", *clean.commands],
            )
        )

    def start_api(self, role: str, *, entry_open: bool) -> steps.Verdict:
        """Start the test-mode API through the wrapper and judge it as E10-2 says."""
        log_file = self.tools.log_path(f"{role}.log")
        self.tools.book.start_wrapped(
            role,
            [self.w.python, "-m", "uvicorn", "app.main:app", "--host", guard.API_HOST,
             "--port", str(guard.API_PORT)],
            env=self.environment(
                {
                    "OBS_ENTRY_ENABLED": "true" if entry_open else "false",
                    "P10_WRAP_GRACE_SECONDS": str(int(procs.API_GRACE_SECONDS)),
                }
            ),
            cwd=self.w.root / "backend",
            log_file=log_file,
            max_seconds=steps.API_DEADLINE_SECONDS,
        )  # fmt: skip

        def ready() -> bool:
            state = guard.start_line_state(read_text(log_file), guard.API_START_LINE)
            if state == "wrong":
                # G10-5: another mode or database: stop at once.
                self.tools.book.stop(role, grace_seconds=procs.API_GRACE_SECONDS)
                raise guard.GuardFailed("the API log names another mode or database")
            return state == "ok" and self.tools.api.confirm_test_mode()

        self.wait_until(WAIT_API_READY, ready, pause=1.0)
        health = self.tools.api.get("/api/v1/health")
        database = self.tools.api.get("/api/v1/health/database")
        log_text = read_text(log_file)
        return steps.rule_step2(
            health_status=health[0],
            health_body=health[1],
            database_status=database[0],
            database_body=database[1],
            log_text=log_text,
            start_line=guard.API_START_LINE,
            guard_line=guard.API_GUARD_LINE,
        )

    def step2(self) -> None:
        self.begin(2)
        verdict = self.start_api("api_1", entry_open=not self.rehearsal)
        entry = self.tools.book.entry("api_1") or {}
        verdict.evidence.append(
            f"process ids: launcher {entry.get('launcher_pid')}, wrapper "
            f"{entry.get('wrapper_pid')}, server {entry.get('child_pid')}"
        )
        self.need(
            self.finish(
                2,
                verdict,
                what="Test-mode API on 127.0.0.1:8011",
                commands=[
                    "python -m uvicorn app.main:app --host 127.0.0.1 --port 8011 "
                    "(through worker_wrap.py)"
                ],
            )
        )

    # -----------------------------------------------------------------
    # Preparation (2.5)
    # -----------------------------------------------------------------
    def preparation(self) -> None:
        rows = self.record.preparation
        try:
            prepare.prepare_detector(self.tools, rows)
            dataset_dir = prepare.prepare_dataset(self.tools, rows)
            loaded = prepare.prepare_regions(self.tools, rows, self.o.regions)
            prepare.confirm_regions(self.tools, rows)
            winner, version = prepare.prepare_forecaster(self.tools, rows, dataset_dir)
            self.record.options["regions_file_loaded"] = loaded
            self.record.options["madeup_forecaster"] = (
                f"{winner}/{version} serving (trained on the MADE-UP dataset "
                f"{prepare.DATASET_NAME}; a pipeline fixture, not a result)"
            )
            if self.o.emulator and not app_step.warm_gradle(self.tools, rows):
                raise prepare.PreparationFailed("PR10-6: the Gradle warm-up build failed")
        except prepare.PreparationFailed as failure:
            self.say(f"[P10] preparation failed: {failure}")
            self.record.closing.append(f"PREPARATION FAILED: {failure}")
            self.mark_rest_not_run(3, f"the preparation failed: {failure}")
            self.forced_exit = 1
            raise StopRun() from None
        self.say(f"[P10] preparation done ({len(rows)} commands)")

    def mark_rest_not_run(self, first: int, reason: str) -> None:
        for number in range(first, 15):
            line = self.record.step(number)
            if line.result == rec.NOT_RUN and not line.note:
                rec.set_step(self.record, number, rec.NOT_RUN, note=reason)

    # -----------------------------------------------------------------
    # Steps 3 to 7
    # -----------------------------------------------------------------
    def worker_environment(self) -> dict[str, str]:
        return self.environment(
            {
                "DETECTION_ENABLED": "true",
                "COLLECTION_INTERVAL_SECONDS": str(self.o.collect_seconds),
                "DETECTOR_THREADS": str(self.o.detector_threads),
                "P10_WRAP_GRACE_SECONDS": str(int(procs.WORKER_GRACE_SECONDS)),
            }
        )

    def start_worker(self, role: str, max_seconds: float) -> Path:
        log_file = self.tools.log_path(f"{role}.log")
        self.tools.book.start_wrapped(
            role,
            [self.w.python, "-m", "app.workers.scheduler"],
            env=self.worker_environment(),
            cwd=self.w.root / "backend",
            log_file=log_file,
            max_seconds=max_seconds,
        )
        return log_file

    def guard_worker_log(self, role: str, log_file: Path) -> str:
        """G10-5 for the worker: stop at once when its first line names another database."""
        text = read_text(log_file)
        if guard.start_line_state(text, guard.WORKER_START_LINE) == "wrong":
            self.tools.book.stop(role)
            raise guard.GuardFailed("the worker log names another mode or database")
        return text

    def log_rows(self) -> list[dict[str, str]]:
        return self.tools.reader.select(sql.SQL_COLLECTION_LOGS)

    def image_files(self) -> tuple[int, int]:
        """How many image files lie under RUN/images, and their bytes."""
        files = [
            path
            for path in (self.run_dir / "images").rglob("*")
            if path.is_file() and path.suffix.lower() in (".jpg", ".jpeg")
        ]
        return len(files), sum(path.stat().st_size for path in files)

    def steps_3_to_7(self) -> None:
        deadline = steps.worker_deadline_seconds(
            self.o.collect_seconds, self.o.max_polls, self.o.skip_restart_check
        )
        self.worker_deadline = deadline
        self.begin(3)
        log_file = self.start_worker("worker_1", deadline)
        self.worker_log = log_file
        rows: list[dict[str, str]] = []

        def collectors_done() -> bool:
            nonlocal rows
            self.guard_worker_log("worker_1", log_file)
            rows = self.log_rows()
            return steps.step3_state(rows)[0] != "waiting"

        self.wait_until(WAIT_COLLECTORS, collectors_done)
        text = self.guard_worker_log("worker_1", log_file)
        verdict = steps.rule_step3(start_line_seen=guard.WORKER_START_LINE in text, log_rows=rows)
        self.need(
            self.finish(
                3,
                verdict,
                what="Continuous worker, detection on",
                commands=["python -m app.workers.scheduler (through worker_wrap.py)"],
            )
        )

        self.begin(4)
        images = self.tools.reader.select(sql.SQL_IMAGES)
        files, size = self.image_files()
        verdict = steps.rule_step4(
            log_rows=rows, image_rows=images, files_on_disk=files, bytes_on_disk=size
        )
        self.need(
            self.finish(4, verdict, what="Real frames from data.gov.sg", commands=["(the worker)"])
        )

        self.begin(5)
        verdict = steps.rule_step5(
            weather_rows=self.tools.reader.select(sql.SQL_WEATHER),
            holiday_rows=self.tools.reader.select(sql.SQL_HOLIDAYS),
            school_rows=self.tools.reader.select(sql.SQL_SCHOOL_PERIODS),
        )
        self.need(
            self.finish(
                5,
                verdict,
                what=("Open-Meteo, Nager.Date, the holidays library, the school calendar file"),
                commands=["(the worker)"],
            )
        )

        self.begin(6)

        def detected() -> bool:
            nonlocal images
            ready, finished = steps.detection_lines(read_text(log_file))
            if ready is None or finished is None:
                return False
            images = self.tools.reader.select(sql.SQL_IMAGES)
            return any(row["status"] == "processed" for row in images)

        self.wait_until(WAIT_DETECTION, detected)
        verdict = steps.rule_step6(
            worker_log=read_text(log_file),
            image_rows=images,
            fixture_regions=self.o.regions == "fixture",
        )
        self.need(
            self.finish(
                6,
                verdict,
                what=f"Detector {steps.DETECTOR_VERSION} (provisional)",
                commands=["(the worker)"],
            )
        )

        self.begin(7)
        detectors = [
            row
            for row in self.tools.reader.select(sql.SQL_DETECTORS)
            if row["version"] == steps.DETECTOR_VERSION
        ]
        verdict = steps.rule_step7(
            record_rows=self.tools.reader.select(sql.SQL10_7),
            detector_id=int(detectors[0]["id"]) if detectors else None,
            duplicate_rows=self.tools.reader.select(sql.SQL_DUP_D),
        )
        self.need(
            self.finish(
                7, verdict, what="One row per frame and region", commands=["SQL10-7 (read-only)"]
            )
        )

    # -----------------------------------------------------------------
    # Check X10-1: a second worker is refused
    # -----------------------------------------------------------------
    def check_x10_1(self) -> None:
        check = self.check("X10-1", "a second worker is refused by the process lock")
        lock_count = self.tools.reader.number(sql.SQL_SCHEDULER_LOCK, database=guard.TEST_DATABASE)
        left = self.worker_deadline - self.tools.book.seconds_since_start("worker_1")
        reason = steps.x10_1_not_run_reason(
            worker_alive=self.tools.book.is_running("worker_1"),
            lock_count=lock_count,
            seconds_left=left,
            margin=TIMEOUT_SECOND_WORKER + 30,
        )
        if reason is not None:
            self.finish_check(check, steps.Verdict(steps.NOT_RUN, reason))
            return
        before = len(self.log_rows())
        # The worker's stop file is never written while this child is alive:
        # the helper is busy with this one call until it has ended.
        done = self.w.run(
            [self.w.python, "-m", "app.workers.scheduler", "--once"],
            env=self.environment(),
            cwd=self.w.root / "backend",
            timeout=TIMEOUT_SECOND_WORKER,
            output_file=self.tools.log_path("x10_1_second_worker.log"),
        )
        after = len(self.log_rows())
        verdict = steps.rule_x10_1(
            exit_code=done.returncode, output=done.output, logs_before=before, logs_after=after
        )
        self.second_worker_ran = steps.second_worker_was_not_refused(verdict)
        self.finish_check(check, verdict)

    # -----------------------------------------------------------------
    # Steps 8 to 11
    # -----------------------------------------------------------------
    def steps_8_to_11(self) -> None:
        self.begin(8)
        answers: dict[str, tuple[int | None, Any]] = {}
        for code in steps.CAMERA_CHECKPOINTS:
            path = f"/api/v1/traffic/{code}/history?hours=1"
            answers[code] = self.tools.api.get(path)
            self.save_sample(
                f"traffic_{code}_history_1h", "GET", path, "none", None, *answers[code]
            )
        record_rows = self.tools.reader.select(sql.SQL10_7)
        verdict = steps.rule_step8(answers=answers, record_rows=record_rows)
        self.need(
            self.finish(
                8,
                verdict,
                what="The history route; the forecast's own look-back",
                commands=["GET /api/v1/traffic/{code}/history?hours=1"],
            )
        )

        self.begin(9)
        done = self.w.run(
            [
                self.w.python,
                str(guard.PACKAGE_DIR / "child_forecast_cycle.py"),
                str(self.run_dir / "ml" / "models"),
                str(WAIT_FORECAST),
                str(FORECAST_POLL),
            ],
            env=self.environment(),
            cwd=self.w.root,
            timeout=WAIT_FORECAST + 240,
            output_file=self.tools.log_path("forecast_cycle.log"),
        )
        verdict9 = steps.rule_step9(
            exit_code=done.returncode, output=done.output, timed_out=done.timed_out
        )
        cycle = steps.parse_cycle_line(done.output) or {}
        prediction_rows: list[dict[str, str]] = []
        if verdict9.result == steps.PASS:
            self.generated_utc = cycle.get("generated_at")
            self.serving = cycle.get("serving")
            prediction_rows = self.tools.reader.select(
                sql.SQL10_10, generated_at=self.generated_utc
            )
            lines, all_fallback = steps.who_answered(prediction_rows, self.serving)
            verdict9.evidence += lines
            if all_fallback:
                verdict9.note += ". " + steps.NOTE_STEP9_FALLBACK
        what9 = (
            "One forecast cycle STARTED BY THE HELPER with the worker's own functions (the "
            "worker's scheduled forecast job does not run in test mode); who answered"
        )
        self.need(self.finish(9, verdict9, what=what9, commands=["child_forecast_cycle.py"]))

        self.begin(10)
        verdict = steps.rule_step10(
            prediction_rows=prediction_rows,
            duplicate_rows=self.tools.reader.select(sql.SQL_DUP_E),
        )
        self.need(
            self.finish(
                10,
                verdict,
                what="32 rows of one cycle; forecaster trained on MADE-UP data",
                commands=["SQL10-10 (read-only)"],
            )
        )

        self.begin(11)
        got: dict[str, tuple[int | None, Any]] = {}
        for name, path in steps.STEP11_REQUESTS:
            got[name] = self.tools.api.get(path)
            self.save_sample(name, "GET", path, "none", None, *got[name])
        self.step11_snapshot = (got["traffic_current"][1], got["predictions_current"][1])
        verdict = steps.rule_step11(
            answers=got, generated_utc=self.generated_utc, levels_note=self.levels_note
        )
        self.need(
            self.finish(
                11,
                verdict,
                what=(
                    "Current forecasts, current traffic, model health (levels: pipeline values, "
                    "RC10-2)"
                ),
                commands=[f"GET {path}" for _, path in steps.STEP11_REQUESTS],
            )
        )

    # -----------------------------------------------------------------
    # Steps 12 to 14
    # -----------------------------------------------------------------
    def second_guard(self) -> None:
        """G10-4: the guard program again, before the first report is sent."""
        reason = prepare.run_guard(self.tools, "guard_2.log")
        if reason:
            raise guard.GuardFailed(f"the second guard refused: {reason}")
        if not self.tools.api.confirm_test_mode():
            raise guard.GuardFailed("the API on port 8011 did not answer as a test-mode API")

    def steps_12_to_14(self) -> None:
        self.second_guard()
        self.wait_count_before = self.tools.reader.number(sql.SQL_WAIT_COUNT)
        if self.o.emulator:
            self.steps_12_13_app()
        else:
            self.begin(12)
            self.finish(
                12,
                app_step.rule_step12(
                    emulator=False, app_run=None, extra_snapshots=[], levels_note=""
                ),
                what="Not done: no emulator was given",
                commands=[],
            )
            self.step13_api()
        self.step14()

    def steps_12_13_app(self) -> None:
        self.begin(12)
        self.begin(13)
        started = self.w.utcnow()

        def on_home() -> tuple[Any, Any]:
            traffic = self.tools.api.get("/api/v1/traffic/current")[1]
            predictions = self.tools.api.get("/api/v1/predictions/current")[1]
            # Saved, so that the comparison of step 12 can be repeated by hand.
            self.home_snapshots += 1
            rec.save_home_snapshot(self.run_dir, self.home_snapshots, traffic, predictions)
            return traffic, predictions

        app_run = app_step.run_integration_test(
            self.tools,
            serial=self.o.emulator or "",
            test_file=app_step.E2E_TEST,
            run_name=self.o.run_name,
            tag="e2e",
            on_home=on_home,
        )
        finished = self.w.utcnow()
        self.step13_window = (started, finished)
        command = (
            f"flutter test {app_step.E2E_TEST} -d {self.o.emulator} "
            f"--dart-define=API_BASE_URL={guard.API_BASE_FROM_EMULATOR} --reporter expanded"
        )
        verdict12 = app_step.rule_step12(
            emulator=True,
            app_run=app_run,
            extra_snapshots=[self.step11_snapshot] if self.step11_snapshot else [],
            levels_note=self.levels_note,
        )
        self.finish(
            12,
            verdict12,
            what=f"The app on the emulator; {app_step.COMPARED_SCREEN} compared with the API",
            commands=[command],
        )
        verdict13 = steps.rule_step13_app(
            flutter_exit=app_run.exit_code,
            all_tests_passed=app_run.all_passed,
            report_marker=app_run.markers.report,
            report_shots_valid=all(app_run.shot_valid(name) for name in app_step.REPORT_SHOTS),
        )
        if verdict13.result == steps.PASS and app_run.markers.report:
            self.report_id = app_run.markers.report.get("id")
            self.report_observed_utc = app_run.markers.report.get("observed_at_utc")
            self.report_wait = app_run.markers.report.get("wait_minutes")
            verdict13.evidence += [
                f"screenshot: {app_run.shots[name].name}" for name in app_step.REPORT_SHOTS
            ]
        self.finish(
            13,
            verdict13,
            what=(
                "ONE MADE-UP report typed into the app's report screen by the automated "
                "integration test (MADE-UP account; no person measured or sent anything)"
            ),
            commands=["(the app) " + command],
        )

    def step13_api(self) -> None:
        self.begin(13)
        started = self.w.utcnow()
        api = self.tools.api
        # A MADE-UP account. The password lives in this one local variable; it
        # is never printed and never written.
        password = secrets.token_urlsafe(24)
        account = {
            "email": f"madeup_p10_{secrets.token_hex(4)}@example.com",
            "password": password,
        }
        registered = api.post("/api/v1/auth/register", account)
        del password, account
        self.save_sample(
            "auth_register_madeup", "POST", "/api/v1/auth/register", "none", None, *registered
        )
        body = steps.madeup_report_body(self.w.utcnow())
        first: tuple[int | None, Any] = (None, None)
        again: tuple[int | None, Any] = (None, None)
        mine: tuple[int | None, Any] = (None, None)
        if registered[0] == 201 and isinstance(registered[1], dict):
            self.token = registered[1].get("access_token")
            first = api.post("/api/v1/observations", body, token=self.token)
            again = api.post("/api/v1/observations", body, token=self.token)
            mine = api.get("/api/v1/observations/my-reports", token=self.token)
            path = "/api/v1/observations"
            self.save_sample("observations_post_201", "POST", path, "bearer", body, *first)
            self.save_sample("observations_post_again_200", "POST", path, "bearer", body, *again)
            self.save_sample(
                "observations_my_reports", "GET", path + "/my-reports", "bearer", None, *mine
            )
        verdict = steps.rule_step13_api(first=first, again=again, my_reports=mine)
        verdict.evidence.insert(
            0, f"POST /api/v1/auth/register (MADE-UP account) -> {registered[0]}"
        )
        if verdict.result == steps.PASS:
            self.report_id = first[1]["id"]
            self.report_observed_utc = body["observed_at"]
            self.report_wait = body["wait_minutes"]
        self.step13_window = (started, self.w.utcnow())
        self.finish(
            13,
            verdict,
            what="ONE MADE-UP report, sent through the API, not the app",
            commands=[
                "POST /api/v1/auth/register",
                "POST /api/v1/observations (twice)",
                "GET /api/v1/observations/my-reports",
            ],
        )

    def step14(self) -> None:
        self.begin(14)
        step13 = self.record.step(13).result
        rows: list[dict[str, str]] = []
        after = None
        if step13 == steps.PASS and self.report_id is not None:
            rows = self.tools.reader.select(sql.SQL10_14, report_id=self.report_id)
            after = self.tools.reader.number(sql.SQL_WAIT_COUNT)
        verdict = steps.rule_step14(
            step13_result=step13,
            report_id=self.report_id,
            count_before=self.wait_count_before,
            count_after=after,
            rows=rows,
            expected_observed_utc=self.report_observed_utc,
            expected_wait_minutes=self.report_wait,
            step13_started=self.step13_window[0],
            step13_finished=self.step13_window[1],
        )
        self.finish(
            14,
            verdict,
            what="The row read back; exactly one row in the table",
            commands=["SQL10-14 (read-only)", "SELECT count(*) FROM wait_observations"],
        )

    # -----------------------------------------------------------------
    # Checks X10-2, X10-3, X10-4
    # -----------------------------------------------------------------
    def check_x10_2(self, title: str, *, after_clean_stop: bool) -> None:
        check = self.check("X10-2", title)
        running = self.tools.reader.number(sql.SQL_RUNNING_LOGS) if after_clean_stop else None
        verdict = steps.rule_x10_2(
            duplicates=self.tools.reader.duplicates(),
            running_rows=running,
            after_clean_stop=after_clean_stop,
            log_rows=self.log_rows(),
        )
        self.finish_check(check, verdict)

    def stop_worker(self, role: str) -> str:
        how = self.tools.book.stop(role, grace_seconds=procs.WORKER_GRACE_SECONDS)
        entry = self.tools.book.entry(role) or {}
        clean = "stopped cleanly" in read_text(Path(entry.get("log_file", "")))
        return f"{role}: {how}; log ends with 'stopped cleanly': {'yes' if clean else 'NO'}"

    def stop_api(self, role: str) -> str:
        how = self.tools.book.stop(role, grace_seconds=procs.API_GRACE_SECONDS)
        self.tools.api.forget()
        port = self.tools.book.free_port(guard.API_PORT, f"--port {guard.API_PORT}")
        return f"{role}: {how}; port {guard.API_PORT} {port}"

    def connections(self) -> int:
        return self.tools.reader.number(sql.SQL_OTHER_CONNECTIONS, database=guard.TEST_DATABASE)

    def proof_rows(self) -> dict[str, Any]:
        """The proof rows of steps 7, 10 and 14 by id with their times."""
        proof: dict[str, Any] = {}
        features = sql.id_summary(self.tools.reader.select(sql.SQL10_7), "created_utc")
        proof["traffic_records"] = {k: v for k, v in features.items() if k != "ids"}
        if self.generated_utc:
            cycle = self.tools.reader.select(sql.SQL10_10, generated_at=self.generated_utc)
            summary = sql.id_summary(cycle, "generated_utc")
            proof["prediction_results"] = {k: v for k, v in summary.items() if k != "ids"}
        if self.report_id is not None:
            rows = self.tools.reader.select(sql.SQL10_14, report_id=self.report_id)
            proof["wait_observations"] = [
                {"id": row["id"], "created_utc": row["created_utc"]} for row in rows
            ]
        return proof

    def restart_checks(self) -> None:
        """X10-3 with X10-4, in the fixed order of steps.RESTART_ORDER."""
        check3 = self.check(
            "X10-3",
            "persistence across a clean restart of this run's API and worker (processes only)",
        )
        check4a = self.check("X10-4a", "entry closed: the API refuses a MADE-UP report")
        check4b = self.check("X10-4b", "entry closed: the app shows the refusal")
        polls_made = len([r for r in self.log_rows() if r["job_name"] == "collect_images"])
        plan = dict(
            steps.restart_plan(
                emulator=bool(self.o.emulator),
                poll_budget_used=self.second_worker_ran or polls_made >= self.o.max_polls,
            )
        )
        state: dict[str, Any] = {"worker_part": plan["restart_worker"], "worker_evidence": []}
        verdict4a = steps.Verdict(steps.NOT_RUN, "not reached")
        for part in steps.RESTART_ORDER:
            self.check_time()
            if part == "stop_worker_and_api":
                state["stops"] = [self.stop_worker("worker_1"), self.stop_api("api_1")]
                self.wait_until(15, lambda: self.connections() == 0, pause=1.0)
                state["connections"] = self.connections()
            elif part == "counts_before":
                state["c1"] = self.tools.reader.counts()
                state["proof1"] = self.proof_rows()
            elif part == "start_api_entry_closed":
                state["api2"] = self.start_api("api_2", entry_open=False)
            elif part == "counts_after":
                state["c2"] = self.tools.reader.counts()
                state["proof2"] = self.proof_rows()
            elif part == "read_again":
                self.read_again(state)
            elif part == "x10_4a":
                verdict4a = self.check_x10_4a()
                self.finish_check(check4a, verdict4a)
            elif part == "x10_4b":
                self.finish_check(check4b, self.check_x10_4b(verdict4a.result, plan[part]))
            elif part == "restart_worker" and plan[part] == "run":
                self.restart_worker(state, polls_made)
        verdict = steps.rule_x10_3(
            connections_after_stop=state["connections"],
            counts_before=state["c1"],
            counts_after=state["c2"],
            proof_before=state["proof1"],
            proof_after=state["proof2"],
            read_again_ok=state["read_ok"] and state["api2"].result == steps.PASS,
            read_again_evidence=[*state["stops"], *state["read_evidence"]],
            my_reports=state["my_reports"],
            worker_part=state["worker_part"],
            worker_evidence=state["worker_evidence"],
        )
        if verdict.result == steps.PASS:
            verdict.note = steps.NOTE_X10_3
        else:
            verdict.evidence.append("fixed note: " + steps.NOTE_X10_3)
        self.finish_check(check3, verdict)

    def read_again(self, state: dict[str, Any]) -> None:
        """Step 5 of X10-3: the restarted API returns the stored cycle again."""
        api = self.tools.api
        predictions = api.get("/api/v1/predictions/current")
        traffic = api.get("/api/v1/traffic/current")
        cycle = steps.parse_utc(self.generated_utc)
        shown = [
            (direction.get("status"), steps.parse_utc(direction.get("generated_at")))
            for checkpoint in (predictions[1] or {}).get("checkpoints", [])
            for direction in checkpoint.get("directions", [])
        ]
        same_cycle = cycle is not None and any(moment == cycle for _, moment in shown)
        statuses = sorted({str(status) for status, _ in shown})
        state["read_ok"] = predictions[0] == 200 and traffic[0] == 200 and same_cycle
        state["read_evidence"] = [
            f"after the restart: GET /predictions/current -> {predictions[0]} (statuses "
            f"{', '.join(statuses)}; the generated_at of step 10 is returned again: "
            f"{'yes' if same_cycle else 'no'}); GET /traffic/current -> {traffic[0]}"
        ]
        if self.o.emulator:
            state["my_reports"] = "not_applicable: the token lived only in the app"
        elif self.token is None or self.report_id is None:
            state["my_reports"] = "not_applicable: step 13 gave no report"
        else:
            mine = api.get("/api/v1/observations/my-reports", token=self.token)
            listed = [item.get("id") for item in (mine[1] or {}).get("items", [])]
            state["my_reports"] = (
                steps.PASS if mine[0] == 200 and self.report_id in listed else steps.FAIL
            )
            state["read_evidence"].append(
                f"GET /observations/my-reports with the token of step 13 -> {mine[0]}, ids {listed}"
            )

    def check_x10_4a(self) -> steps.Verdict:
        api = self.tools.api
        before = self.tools.reader.number(sql.SQL_WAIT_COUNT)
        status: int | None = None
        body: Any = None
        if api.confirm_test_mode():
            guest = api.post("/api/v1/auth/guest", None)
            token = (guest[1] or {}).get("access_token") if guest[0] == 201 else None
            if token:
                status, body = api.post(
                    "/api/v1/observations", steps.madeup_report_body(self.w.utcnow()), token=token
                )
        after = self.tools.reader.number(sql.SQL_WAIT_COUNT)
        return steps.rule_x10_4a(status=status, body=body, count_before=before, count_after=after)

    def check_x10_4b(self, x10_4a_result: str, plan_state: str) -> steps.Verdict:
        if plan_state != "run" or x10_4a_result != steps.PASS:
            return steps.rule_x10_4b(
                x10_4a_result=x10_4a_result,
                emulator=bool(self.o.emulator),
                flutter_exit=None,
                all_tests_passed=False,
                closed_marker=None,
                shot_valid=False,
                count_before=None,
                count_after=None,
            )
        before = self.tools.reader.number(sql.SQL_WAIT_COUNT)
        app_run = app_step.run_integration_test(
            self.tools,
            serial=self.o.emulator or "",
            test_file=app_step.CLOSED_TEST,
            run_name=self.o.run_name,
            tag="closed",
        )
        after = self.tools.reader.number(sql.SQL_WAIT_COUNT)
        self.closed_run = app_run
        verdict = steps.rule_x10_4b(
            x10_4a_result=x10_4a_result,
            emulator=True,
            flutter_exit=app_run.exit_code,
            all_tests_passed=app_run.all_passed,
            closed_marker=app_run.markers.closed,
            shot_valid=app_run.shot_valid("madeup_report_refused_entry_closed"),
            count_before=before,
            count_after=after,
        )
        verdict.evidence += [f"log: RUN/logs/{name}" for name in app_run.log_files]
        verdict.evidence += app_run.notes
        return verdict

    def restart_worker(self, state: dict[str, Any], polls_before: int) -> None:
        """Step 6 of X10-3: the worker comes back and makes the last poll of the budget."""
        rows = self.log_rows()
        polls = [
            steps.parse_utc(r["started_utc"]) for r in rows if r["job_name"] == "collect_images"
        ]
        last = max((moment for moment in polls if moment is not None), default=None)
        if last is not None:
            wait = SECONDS_AFTER_LAST_POLL - (self.w.utcnow() - last).total_seconds()
            if wait > 0:
                self.w.sleep(min(wait, SECONDS_AFTER_LAST_POLL))
        deadline = steps.restart_worker_deadline_seconds(self.o.collect_seconds)
        log_file = self.start_worker("worker_2", deadline)
        result: tuple[str, list[str]] = ("waiting", [])

        def polled() -> bool:
            nonlocal result
            text = self.guard_worker_log("worker_2", log_file)
            result = steps.rule_restarted_worker(
                worker_log=text,
                start_line=guard.WORKER_START_LINE,
                polls_before=polls_before,
                log_rows=self.log_rows(),
            )
            return result[0] != "waiting"

        self.wait_until(deadline - 15, polled)
        stopped = self.stop_worker("worker_2")
        word = result[0] if result[0] != "waiting" else steps.FAIL
        state["worker_part"] = word
        state["worker_evidence"] = [*result[1], stopped]
        if result[0] == "waiting":
            state["worker_evidence"].append("no new collect_images run finished in time")

    # -----------------------------------------------------------------
    # The rehearsal (5.6)
    # -----------------------------------------------------------------
    def rehearsal_parts(self) -> None:
        self.mark_rest_not_run(3, "rehearsal")
        check4a = self.check("X10-4a", "entry closed: the API refuses a MADE-UP report")
        check4b = self.check(
            "X10-4b", "entry closed: the app shows the refusal (p10_closed_test.dart)"
        )
        verdict4a = self.check_x10_4a()
        self.finish_check(check4a, verdict4a)
        if not app_step.warm_gradle(self.tools, self.record.preparation):
            self.finish_check(
                check4b, steps.Verdict(steps.FAIL, "PR10-6: the Gradle warm-up build failed")
            )
            return
        verdict4b = self.check_x10_4b(verdict4a.result, "run")
        app_run = self.closed_run
        if verdict4b.result == steps.PASS and app_run is not None:
            if not app_run.markers.home_complete():
                verdict4b = steps.Verdict(
                    steps.FAIL, "the four home markers were not read", verdict4b.evidence
                )
            else:
                verdict4b.evidence.append("four home markers were read (their texts not judged)")
        wait_rows = self.tools.reader.number(sql.SQL_WAIT_COUNT)
        verdict4b.evidence.append(f"wait_observations rows at the end: {wait_rows}")
        if verdict4b.result == steps.PASS and wait_rows != 0:
            verdict4b = steps.Verdict(
                steps.FAIL,
                "wait_observations is not empty after the rehearsal",
                verdict4b.evidence,
            )
        self.finish_check(check4b, verdict4b)
        self.app_part_passed = verdict4b.result == steps.PASS

    # -----------------------------------------------------------------
    # The order of a run
    # -----------------------------------------------------------------
    def body(self) -> None:
        self.owner_start = self.owner_snapshot()
        self.owner_forecast_start = self.owner_forecast_state()
        pid = self.owner_start.get("port_8000_listener_pid")
        if isinstance(pid, int) and pid > 0:
            # The owner's API is never ended, whatever happens.
            self.tools.book.protected.add(pid)
        self.step1()
        self.step2()
        if self.rehearsal:
            self.rehearsal_parts()
            return
        self.preparation()
        self.steps_3_to_7()
        self.check_x10_1()
        self.steps_8_to_11()
        self.steps_12_to_14()
        self.check_x10_2("no duplicated job or row (while the API is up)", after_clean_stop=False)
        second_title = "no duplicated job or row (after the clean stop of the worker)"
        if self.o.skip_restart_check:
            for check_id, title in (
                ("X10-3", "persistence across a clean restart of this run's API and worker"),
                ("X10-4a", "entry closed: the API refuses a MADE-UP report"),
                ("X10-4b", "entry closed: the app shows the refusal"),
            ):
                self.finish_check(
                    self.check(check_id, title),
                    steps.Verdict(steps.NOT_RUN, "-SkipRestartCheck was given"),
                )
            self.say("[P10] " + self.stop_worker("worker_1"))
        else:
            self.restart_checks()
        self.check_x10_2(second_title, after_clean_stop=True)

    def not_run_checks(self, reason: str) -> None:
        """Checks that were never reached get a line too (never a silent gap)."""
        if self.rehearsal:
            return
        wanted = (
            ("X10-1", "a second worker is refused by the process lock"),
            ("X10-2", "no duplicated job or row (while the API is up)"),
            ("X10-2", "no duplicated job or row (after the clean stop of the worker)"),
            ("X10-3",
             "persistence across a clean restart of this run's API and worker (processes only)"),
            ("X10-4a", "entry closed: the API refuses a MADE-UP report"),
            ("X10-4b", "entry closed: the app shows the refusal"),
        )  # fmt: skip
        present = {(item.id, item.title) for item in self.record.checks}
        ids_present = [item.id for item in self.record.checks]
        for check_id, title in wanted:
            if (check_id, title) in present:
                continue
            if check_id != "X10-2" and check_id in ids_present:
                continue
            check = self.check(check_id, title)
            rec.set_check(self.record, check, rec.NOT_RUN, evidence=[], note=reason)

    # -----------------------------------------------------------------
    # The clean-up (ST10-1, ST10-4, ST10-5)
    # -----------------------------------------------------------------
    def clean_up(self) -> None:
        if self.tools is None:
            return
        book = self.tools.book
        for line in book.stop_everything():
            self.say("[P10] stopped " + line)
        self.tools.api.forget()
        port = book.free_port(guard.API_PORT, f"--port {guard.API_PORT}")
        check = self.check("ST10-4", "nothing of this run is left behind")
        evidence = [f"port {guard.API_PORT}: {port}"]
        demo = self.w.os_layer.listener(guard.DEMO_API_PORT)
        evidence.append(
            f"port {guard.DEMO_API_PORT} (never used by the helper): "
            + ("free" if demo is None else f"in use by process {demo}, not by this run")
        )
        problem = "" if port == "free" else f"port {guard.API_PORT} is still in use"
        try:
            self.wait_until(15, lambda: self.connections() == 0, pause=1.0)
            connections = self.connections()
            locks = self.tools.reader.number(sql.SQL_ADVISORY_LOCKS, database=guard.TEST_DATABASE)
            evidence.append(f"connections to {guard.TEST_DATABASE}: {connections}")
            evidence.append(f"advisory locks on {guard.TEST_DATABASE}: {locks}")
            if connections or locks:
                problem = problem or "a connection or the lock remains"
            if self.record.step(1).result == rec.PASS_VERIFIED:
                running = self.tools.reader.number(sql.SQL_RUNNING_LOGS)
                evidence.append(f"log rows 'running': {running}")
                if running:
                    problem = problem or "a log row is still 'running'"
                kinds = self.tools.reader.select(sql.SQL_USER_KINDS)[0]
                reports = self.tools.reader.number(sql.SQL_WAIT_COUNT)
                self.record.closing.append(
                    f"causeway_traffic_test now holds MADE-UP rows of this run "
                    f"({kinds['accounts']} accounts, {reports} reports); the next clean start "
                    "or backend test run empties it."
                )
                self.record.external_requests = steps.external_requests(self.log_rows())
                if "LOUD" in self.record.external_requests:
                    self.say("[P10] " + self.record.external_requests["LOUD"])
        except (sql.SqlError, TimeoutError) as error:
            problem = problem or f"the final checks could not be read: {error}"
        evidence += book.notes
        if problem:
            ids = [
                f"{item.get('role')}: launcher {item.get('launcher_pid')}" for item in book.entries
            ]
            evidence.append("recorded process ids: " + "; ".join(ids))
            evidence.append(
                "a process of this run may still be alive; run -Mode cleanup -RunName "
                + self.o.run_name
            )
        rec.set_check(
            self.record,
            check,
            rec.FAIL if problem else rec.PASS,
            evidence=evidence,
            note=problem,
        )
        self.say(rec.check_console_line(check))
        self.record.processes = book.public_entries()
        if self.o.emulator:
            self.record.closing.append(
                "The helper did not start or stop the emulator or a Gradle daemon. To stop "
                "them yourself: .\\gradlew --stop (in frontend\\flutter_app\\android) and "
                f"adb -s {self.o.emulator} emu kill."
            )
            self.record.closing.append(EMULATOR_NOTICE + " 'flutter run' installs the app again.")
        try:
            self.owner_block()
        except Exception as error:  # the owner's block is information only
            self.record.owner_system = {"not_read": f"{type(error).__name__}"}

    def options_for_record(self) -> dict[str, Any]:
        extra = ["COLLECTION_INTERVAL_SECONDS", "DETECTOR_THREADS", "P10_WRAP_GRACE_SECONDS"]
        return {
            "regions": self.o.regions,
            "emulator": self.o.emulator,
            "collect_seconds": self.o.collect_seconds,
            "max_polls": self.o.max_polls,
            "detector_threads": self.o.detector_threads,
            "labels_per_block": 0,
            "restart_check": "off" if self.o.skip_restart_check else "on",
            "free_memory_mb_at_start": self.available_mb_at_start,
            "gradle_daemon": "off (GRADLE_OPTS of the flutter commands)",
            "environment_keys_overwritten": guard.overwritten_key_names(dict.fromkeys(extra, "")),
            "run_folder": str(self.run_dir),
        }

    def never_done(self) -> list[str]:
        """What a run of this mode never does, whatever its results (for the record)."""
        if self.rehearsal:
            return list(steps.NEVER_DONE_REHEARSAL)
        extra = (
            steps.NEVER_DONE_WITH_EMULATOR if self.o.emulator else steps.NEVER_DONE_WITHOUT_EMULATOR
        )
        return [*steps.NEVER_DONE_E2E, extra]

    def execute(self) -> int:
        """Run everything and return the exit code. The record is always written."""
        self.record.options = self.options_for_record()
        self.record.never_done = self.never_done()
        code: int | None = None
        try:
            self.refuse_or_prepare()
        except (Refused, guard.GuardRefused) as refusal:
            return self.refused(str(refusal))
        except KeyboardInterrupt:
            # Nothing was started yet (only read-only checks ran).
            self.say("[P10] stopped by Ctrl+C before anything was started")
            return 4
        except sql.SqlError as error:
            return self.refused(f"the database could not be read: {error}")
        previous = None
        try:
            try:
                self.body()
            except StopRun:
                self.mark_rest_not_run(1, steps.EARLIER_FAILED)
                self.not_run_checks(steps.EARLIER_FAILED)
            except Refused as refusal:
                # Only the clean start can still refuse here: nothing was changed.
                code = 2
                self.record.closing.append(f"REFUSED: {refusal}. Nothing was changed.")
                self.say(f"[P10] refused: {refusal}. Nothing was changed.")
                self.mark_rest_not_run(1, "the run was refused")
                self.not_run_checks("the run was refused")
            except guard.GuardFailed as failure:
                code = 5
                self.record.closing.append(f"GUARD FAILED: {failure}. Everything was stopped.")
                self.say(f"[P10] GUARD FAILED: {failure}. Everything of the run is stopped.")
                self.mark_rest_not_run(1, "a guard failed")
                self.not_run_checks("a guard failed")
            except KeyboardInterrupt:
                code = 4
                self.record.closing.append("STOPPED by Ctrl+C; the clean-up was done.")
                self.say("[P10] stopped by Ctrl+C; cleaning up")
                self.mark_rest_not_run(1, "the run was stopped by Ctrl+C")
                self.not_run_checks("the run was stopped by Ctrl+C")
            except Exception as error:
                code = 4
                text = f"{type(error).__name__}: {str(error)[:300]}"
                self.record.closing.append(f"STOPPED by an unexpected error: {text}")
                self.say(f"[P10] stopped by an unexpected error: {text}")
                self.mark_rest_not_run(1, "the run was stopped by an unexpected error")
                self.not_run_checks("the run was stopped by an unexpected error")
        finally:
            # ST10-1: a second Ctrl+C cannot interrupt the clean-up.
            try:
                previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
            except (ValueError, OSError):
                previous = None
            try:
                self.clean_up()
            finally:
                if code is None:
                    if self.rehearsal:
                        code = rec.exit_code_rehearsal(self.record, self.app_part_passed)
                    else:
                        code = rec.exit_code_e2e(self.record)
                    if self.forced_exit is not None and code != 0:
                        code = self.forced_exit
                    if self.record.check("ST10-4").result == rec.FAIL and code in (0, 3):
                        code = 1
                self.record.exit_code = code
                rec.write_record(self.record, self.run_dir, finished=self.w.utcnow())
                self.say(f"[P10] record: {self.run_dir / 'record.md'}")
                self.say(f"[P10] exit code {code}")
                if previous is not None:
                    signal.signal(signal.SIGINT, previous)
        return int(code)

    def refused(self, reason: str) -> int:
        """Exit code 2: nothing was started or changed."""
        self.say(f"[P10] REFUSED: {reason}")
        self.say("[P10] nothing was started and nothing was changed")
        if self.tools is not None:
            # The guard program refused after the folders were made: write a record.
            self.record.closing.append(f"REFUSED: {reason}. Nothing was started or changed.")
            self.mark_rest_not_run(1, "the run was refused")
            self.record.exit_code = 2
            rec.write_record(self.record, self.run_dir, finished=self.w.utcnow())
        return 2


# ---------------------------------------------------------------------
# The other modes
# ---------------------------------------------------------------------
def run_observe(options: Options, world: World) -> int:
    problem = run_dir_problem(options.run_dir, world.root)
    if problem:
        world.say(f"[P10] REFUSED: {problem}")
        return 2
    _, code = observe.observe(
        run_name=options.run_name,
        who=options.who,
        run_dir=options.run_dir,
        runner=world.run,
        environment=dict(world.environ),
        container=options.container,
        user=options.db_user,
        api_base=options.api_base,
        now=world.utcnow(),
        say=world.say,
    )
    world.say(f"[P10] record: {options.run_dir / 'record.md'}")
    return code


def run_counts(options: Options, world: World) -> int:
    problem = run_dir_problem(options.run_dir, world.root)
    if problem:
        world.say(f"[P10] REFUSED: {problem}")
        return 2
    reader = sql.Reader(
        world.run,
        container=options.container,
        user=options.db_user,
        database=options.database,
        environment=dict(world.environ),
        working_dir=world.root,
    )
    try:
        code = observe.counts_mode(
            reader=reader,
            run_dir=options.run_dir,
            who=options.who,
            compare_with=options.compare_with,
            now=world.utcnow(),
            say=world.say,
        )
    except sql.SqlError as error:
        world.say(f"[P10] counts: {error}")
        return 1
    if code != 2:
        world.say(f"[P10] written: {options.run_dir / 'counts.json'}")
    return code


def run_cleanup(options: Options, world: World) -> int:
    """ST10-9: end what a killed run left behind. Starts nothing, writes to no database."""
    try:
        book, lines = procs.cleanup_from_file(
            options.run_dir, os_layer=world.os_layer, sleep=world.sleep, monotonic=world.monotonic
        )
    except FileNotFoundError as error:
        world.say(f"[P10] cleanup: {error}")
        return 1
    for line in lines:
        world.say(f"[P10] cleanup: {line}")
    port = book.free_port(guard.API_PORT, f"--port {guard.API_PORT}")
    world.say(f"[P10] cleanup: port {guard.API_PORT} {port}")
    reader = sql.Reader(
        world.run,
        container=options.container,
        user=options.db_user,
        database=guard.TEST_DATABASE,
        environment=dict(world.environ),
        working_dir=world.root,
    )
    try:
        connections = reader.number(sql.SQL_OTHER_CONNECTIONS, database=guard.TEST_DATABASE)
        locks = reader.number(sql.SQL_ADVISORY_LOCKS, database=guard.TEST_DATABASE)
        running = reader.number(sql.SQL_RUNNING_LOGS)
    except sql.SqlError as error:
        world.say(f"[P10] cleanup: the database could not be read: {error}")
        return 1
    world.say(
        f"[P10] cleanup: connections to {guard.TEST_DATABASE}: {connections}; advisory locks: "
        f"{locks}; log rows 'running': {running}"
    )
    return 0 if port == "free" and connections == 0 and locks == 0 and running == 0 else 1


def mode_named(argv: list[str]) -> str | None:
    """The value of --mode on a command line (None when it is not there)."""
    for index, part in enumerate(argv):
        if part == "--mode" and index + 1 < len(argv):
            return argv[index + 1]
        if part.startswith("--mode="):
            return part.split("=", 1)[1]
    return None


def main(argv: list[str] | None = None, world: World | None = None) -> int:
    """The entry point of scripts/p10_run.py."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if mode_named(argv) == "e2e" and world is None:
        # G10-1: before anything else, this process itself is in test mode.
        os.environ["APP_ENV"] = "test"
        os.environ["DEMO_MODE"] = "false"
    world = world or World()
    try:
        options = parse_arguments(argv, environ=world.environ, now=world.utcnow(), root=world.root)
    except UsageError as error:
        world.say(f"[P10] REFUSED: {error}")
        world.say("[P10] nothing was started")
        return 2
    if options.mode == "observe":
        return run_observe(options, world)
    if options.mode == "counts":
        return run_counts(options, world)
    if options.mode == "cleanup":
        return run_cleanup(options, world)
    return E2ERun(options, world).execute()
