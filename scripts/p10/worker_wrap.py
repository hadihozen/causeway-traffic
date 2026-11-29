"""Start ONE server program and stop it CLEANLY (contract rule ST10-2).

Usage (every path absolute):

    python worker_wrap.py <stop file> <pid file> <log file> <max seconds> -- <command ...>

Why this wrapper exists. On Windows a process cannot be asked politely to stop
from outside: ending it by its id kills it at once, and the collector worker
then has no chance to finish its running job and close its log row. What a
console program does understand is Ctrl+Break. So this wrapper

1. starts the command as its child in a NEW PROCESS GROUP, with the child's
   output in the log file;
2. writes the pid file at once (its own id, the child's id and both creation
   times, so the helper can recognise the two processes later);
3. waits. When the stop file appears, OR when <max seconds> have passed, it
   sends Ctrl+Break to its own child only. The worker then logs
   "stopped cleanly";
4. if the child is still alive after the grace time (90 s; the environment key
   P10_WRAP_GRACE_SECONDS may shorten it), ends the child's process tree by its
   id and says so in the "done" file ("forced": true).

The deadline of step 3 works even when the helper that started the wrapper is
no longer alive: a server of a test run can never be left running for good.

The wrapper must be started with a console of its own (CREATE_NEW_CONSOLE):
Ctrl+Break needs a console, and a console of its own keeps a Ctrl+C typed in
the owner's window away from the server.

The wrapper starts TEST-MODE servers only. Its child inherits the wrapper's
environment, so the wrapper itself refuses (exit code 2, nothing started, no
file written) unless that environment says APP_ENV=test and DEMO_MODE=false.
The helper always passes such an environment; a call typed by hand in an
ordinary window is refused.

The wrapper's exit code is the child's exit code. It reads no settings file
and opens no network connection.
"""

import json
import os
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import psutil

DEFAULT_GRACE_SECONDS = 90.0
POLL_SECONDS = 0.25


def _creation_time(pid: int) -> float | None:
    """The creation time of a process (seconds since 1970), or None when it is gone."""
    try:
        return psutil.Process(pid).create_time()
    except psutil.Error:
        return None


def _end_tree(pid: int) -> None:
    """Last resort: end the child and everything it started, by its process id.

    The same rule as p10.procs.RealOs.kill_tree (this file is run by path and
    imports nothing of the package): psutil lists the children and leaves out
    a "child" that is older than its parent (Windows keeps the parent id of a
    process after the parent ended and may give that id to a new program), and
    each process is ended only while it is still the same process.
    """
    try:
        parent = psutil.Process(int(pid))
        doomed = [parent, *parent.children(recursive=True)]
    except psutil.Error:
        return
    for process in doomed:
        try:
            if process.is_running():
                process.kill()
        except psutil.Error:
            pass


def environment_problem(environ) -> str | None:
    """None when the environment the child would inherit is the test mode."""
    if environ.get("APP_ENV") != "test" or environ.get("DEMO_MODE") != "false":
        return "refused: the wrapper starts test-mode servers only (APP_ENV=test, DEMO_MODE=false)"
    return None


def _write_json(path: Path, content: dict) -> None:
    """Write a small JSON file in one step (a reader never sees half a file)."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(content, indent=2) + "\n", encoding="ascii")
    os.replace(temporary, path)


def main(argv: list[str]) -> int:
    """See the module text. Returns the child's exit code (2 for a wrong call)."""
    if len(argv) < 6 or argv[4] != "--":
        print("usage: worker_wrap.py <stop file> <pid file> <log file> <max seconds> -- <command>")
        return 2
    problem = environment_problem(os.environ)
    if problem is not None:
        # Before the child is started and before any file is written.
        print(problem)
        return 2
    stop_file, pid_file, log_file = (Path(value) for value in argv[0:3])
    max_seconds = float(argv[3])
    command = argv[5:]
    grace_seconds = float(os.environ.get("P10_WRAP_GRACE_SECONDS", DEFAULT_GRACE_SECONDS))
    done_file = pid_file.with_name(pid_file.name + ".done")

    # A stop file left by an earlier start would stop the new child at once.
    if stop_file.exists():
        stop_file.unlink()

    new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with open(log_file, "ab") as log:
        child = subprocess.Popen(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=new_group,
        )
        _write_json(
            pid_file,
            {
                "wrapper_pid": os.getpid(),
                "wrapper_created": _creation_time(os.getpid()),
                "child_pid": child.pid,
                "child_created": _creation_time(child.pid),
                "started_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "max_seconds": max_seconds,
            },
        )
        started = time.monotonic()
        asked_at: float | None = None
        asked_why: str | None = None
        forced = False
        while child.poll() is None:
            time.sleep(POLL_SECONDS)
            if asked_at is None:
                if stop_file.exists():
                    asked_why = "stop_file"
                elif time.monotonic() - started >= max_seconds:
                    asked_why = "deadline"
                if asked_why is not None:
                    # Ctrl+Break reaches the child's own process group only.
                    if os.name == "nt":
                        os.kill(child.pid, signal.CTRL_BREAK_EVENT)
                    else:
                        child.send_signal(signal.SIGTERM)
                    asked_at = time.monotonic()
            elif not forced and time.monotonic() - asked_at > grace_seconds:
                forced = True
                _end_tree(child.pid)
        exit_code = int(child.returncode)
        # How long the child took from the Ctrl+Break to its end (the
        # wrapper's own stopwatch; None when it ended without being asked).
        asked_to_exit = None if asked_at is None else round(time.monotonic() - asked_at, 2)
    _write_json(
        done_file,
        {
            "exit_code": exit_code,
            "asked_why": asked_why,
            "forced": forced,
            "seconds_from_ask_to_exit": asked_to_exit,
            "finished_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
    )
    return exit_code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
