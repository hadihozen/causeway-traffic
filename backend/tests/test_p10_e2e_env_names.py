"""Phase 10: the names-only comparison of two settings files (scripts/p10_env_names.py).

Contract test T10E-14 (rule EN10).

The script compares the NAMES of the settings in a settings file and in the
example file. It must never print, store or compare a value. These tests run
it ONLY on MADE-UP files written into tmp_path, always with --env and
--example pointing into tmp_path and with tmp_path as the working folder: the
project's real settings file is never opened here (no agent runs the script on
it; the owner does).

Every name and every "secret" below is MADE-UP and planted on purpose: the
tests check that none of the planted values appears in the output.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
SCRIPT: Path = PROJECT_ROOT / "scripts" / "p10_env_names.py"
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import p10_env_names  # noqa: E402

# made-up planted values: none of them may ever be printed
PLANTED: tuple[str, ...] = (
    "planted-password-0091",
    "planted-jwt-secret-7732",
    "cGxhbnRlZC1iYXNlNjQtbGluZS1vZi1hLWtleQ",
    "planted-second-line-of-a-quoted-value",
    "planted-url-user",
    "planted-pasted-key-without-equals",
    "planted_lower_case_value",
)

MADEUP_ENV: str = (
    "# made-up settings file of a test\n"
    "APP_ENV=development\n"
    "\n"
    "DATABASE_URL=postgresql+psycopg://planted-url-user:planted-password-0091@db:5432/x\n"
    "export JWT_SECRET_KEY=planted-jwt-secret-7732\n"
    "SPACED_KEY   =   planted_lower_case_value\n"
    'MULTI_LINE="first line of a quoted value\n'
    'planted-second-line-of-a-quoted-value"\n'
    "cGxhbnRlZC1iYXNlNjQtbGluZS1vZi1hLWtleQ==\n"
    "planted-pasted-key-without-equals\n"
    "lower_case_name=planted_lower_case_value\n"
    "ONLY_IN_ENV=1\n"
    "   # an indented comment\n"
    "EMPTY_VALUE=\n"
)
MADEUP_EXAMPLE: str = (
    "# made-up example file of a test\n"
    "APP_ENV=development\n"
    "DATABASE_URL=postgresql+psycopg://user:change-me@127.0.0.1:5432/x\n"
    "JWT_SECRET_KEY=change-me\n"
    "SPACED_KEY=1\n"
    "MULTI_LINE=x\n"
    "EMPTY_VALUE=\n"
    "ONLY_IN_EXAMPLE=60\n"
    "ALSO_ONLY_IN_EXAMPLE=true\n"
)


def write_files(tmp_path: Path, env: str = MADEUP_ENV, example: str = MADEUP_EXAMPLE) -> tuple:
    env_file = tmp_path / "madeup.env"
    example_file = tmp_path / "madeup.env.example"
    env_file.write_bytes(env.encode("utf-8"))
    example_file.write_bytes(example.encode("utf-8"))
    return env_file, example_file


def run_script(tmp_path: Path, *arguments: str) -> subprocess.CompletedProcess:
    """Run the script as the owner would, with tmp_path as the working folder."""
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        cwd=tmp_path,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_t10e14_the_two_name_lists(tmp_path: Path) -> None:
    env_file, example_file = write_files(tmp_path)
    done = run_script(tmp_path, "--env", str(env_file), "--example", str(example_file))
    assert done.returncode == 1  # the names differ
    lines = done.stdout.splitlines()
    assert "In madeup.env.example but not in madeup.env (the code default is in use): 2" in lines
    assert "  ALSO_ONLY_IN_EXAMPLE" in lines and "  ONLY_IN_EXAMPLE" in lines
    # a name that is only in the settings file could be a pasted secret: its line
    # NUMBER is printed, not the name
    assert "Only in madeup.env: 1" in lines and "  <name not shown> on line 12" in lines
    assert "ONLY_IN_ENV" not in done.stdout
    assert "Setting names in madeup.env: 7" in lines
    assert "The names differ." in lines
    # three lines were not understood: reported by NUMBER, never by text
    assert (
        "madeup.env: 4 line(s) not understood (line numbers: 8, 9, 10, 11); their text is not shown"
    ) in lines
    # the planted values appear nowhere: not in stdout, not in stderr, not in any file
    for planted in PLANTED:
        assert planted not in done.stdout and planted not in done.stderr, planted
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "madeup.env",
        "madeup.env.example",
    ]  # the script wrote no file


def test_t10e14_how_each_kind_of_line_is_read(tmp_path: Path) -> None:
    env_file, _ = write_files(tmp_path)
    names, not_understood = p10_env_names.read_names(env_file)
    assert names == {
        "APP_ENV": 2,
        "DATABASE_URL": 4,
        "JWT_SECRET_KEY": 5,  # "export KEY=..." is accepted
        "SPACED_KEY": 6,  # spaces around "="
        "MULTI_LINE": 7,  # the first line of a quoted value over several lines
        "ONLY_IN_ENV": 12,
        "EMPTY_VALUE": 14,
    }
    # line 8: the continuation of the quoted value; 9: a mixed-case base64-like
    # line ending in "="; 10: a line without "="; 11: a lower-case name
    assert not_understood == [8, 9, 10, 11]


def test_t10e14_a_byte_order_mark_is_accepted(tmp_path: Path) -> None:
    env_file = tmp_path / "bom.env"
    env_file.write_bytes(b"\xef\xbb\xbfFIRST_KEY=planted-password-0091\r\nSECOND_KEY=2\r\n")
    names, not_understood = p10_env_names.read_names(env_file)
    assert set(names) == {"FIRST_KEY", "SECOND_KEY"} and not_understood == []
    no_newline = tmp_path / "last.env"
    no_newline.write_bytes(b"A_KEY=1\nLAST_KEY=planted-password-0091")
    assert p10_env_names.read_names(no_newline) == ({"A_KEY": 1, "LAST_KEY": 2}, [])


def test_t10e14_a_name_must_begin_with_a_capital_and_stay_short(tmp_path: Path) -> None:
    path = tmp_path / "odd.env"
    long_name = "A" * 65
    path.write_text(
        f"{long_name}=1\n9STARTS_WITH_A_DIGIT=1\n_UNDERSCORE=1\n indented=1\nA=1\nOK_2=x=y=z\n",
        encoding="ascii",
    )
    names, not_understood = p10_env_names.read_names(path)
    assert set(names) == {"A", "OK_2"}
    assert not_understood == [1, 2, 3, 4]


# made-up planted values of the two review cases: none may ever be printed
PLANTED_CONTINUATION: str = "JBSWY3DPEHPK3PXP"
PLANTED_WRONG_SIDE: str = "MADEUPSECRETVALUE123"


def test_t10e14_a_continuation_line_that_looks_like_a_name_is_never_a_name(
    tmp_path: Path,
) -> None:
    """Review finding: a later line of a multi-line quoted value that is capitals and
    digits followed by "=" (base32 text with padding) was printed as a setting name."""
    env = (
        "APP_ENV=development\n"
        'MADEUP_KEY="first line of a quoted value\n'
        f"{PLANTED_CONTINUATION}====\n"
        'last line of the value"\n'
        "AFTER_THE_VALUE=1\n"
        "SINGLE='one quoted line'\n"
        'ESCAPED="a \\" inside, closed on the same line"\n'
        "LAST_KEY=2\n"
    )
    example = "APP_ENV=\nMADEUP_KEY=\nAFTER_THE_VALUE=\nSINGLE=\nESCAPED=\nLAST_KEY=\n"
    env_file, example_file = write_files(tmp_path, env=env, example=example)
    names, not_understood = p10_env_names.read_names(env_file)
    assert names == {
        "APP_ENV": 1, "MADEUP_KEY": 2, "AFTER_THE_VALUE": 5, "SINGLE": 6, "ESCAPED": 7,
        "LAST_KEY": 8,
    }  # fmt: skip
    assert not_understood == [3, 4]  # the two continuation lines, by number only
    done = run_script(tmp_path, "--env", str(env_file), "--example", str(example_file))
    assert done.returncode == 0, done.stdout
    assert PLANTED_CONTINUATION not in done.stdout + done.stderr
    assert "madeup.env: 2 line(s) not understood (line numbers: 3, 4)" in done.stdout


def test_t10e14_a_value_pasted_on_the_wrong_side_is_not_printed_as_a_name(tmp_path: Path) -> None:
    """Review finding: "SECRET=" (a key pasted before the "=") was printed as a name."""
    env = f"APP_ENV=development\n{PLANTED_WRONG_SIDE}=\nPOSTGRES_PORT=5432\n"
    env_file, example_file = write_files(tmp_path, env=env, example="APP_ENV=\n")
    done = run_script(tmp_path, "--env", str(env_file), "--example", str(example_file))
    assert done.returncode == 1
    assert PLANTED_WRONG_SIDE not in done.stdout + done.stderr
    lines = done.stdout.splitlines()
    assert "Only in madeup.env: 2" in lines
    assert "  <name not shown> on line 2" in lines
    # a name docker-compose.yml reads is a public name of the project: it is shown
    assert "  POSTGRES_PORT" in lines
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for name in p10_env_names.KNOWN_EXTRA_NAMES:
        assert "${" + name in compose, name


def test_t10e14_the_same_names_give_exit_code_0(tmp_path: Path) -> None:
    env_file, example_file = write_files(
        tmp_path,
        env="B_KEY=planted-password-0091\nA_KEY=2\n",
        example="# example\nA_KEY=\nB_KEY=change-me\n",
    )
    done = run_script(tmp_path, "--env", str(env_file), "--example", str(example_file))
    assert done.returncode == 0
    assert "The two files hold the same setting names." in done.stdout
    assert "No value was read into a variable, printed, stored or compared." in done.stdout
    assert "planted-password-0091" not in done.stdout + done.stderr
    assert "change-me" not in done.stdout + done.stderr


@pytest.mark.parametrize(
    "arguments",
    [[], ["--env", "madeup.env"], ["--example", "madeup.env.example"]],
)
def test_t10e14_without_the_options_nothing_is_read(tmp_path: Path, arguments: list[str]) -> None:
    # Files with the DEFAULT names lie in the working folder: without the
    # options the script must not find them by itself.
    (tmp_path / ".env").write_text("TRAP_KEY=planted-password-0091\n", encoding="ascii")
    (tmp_path / ".env.example").write_text("TRAP_KEY=\nOTHER=1\n", encoding="ascii")
    write_files(tmp_path)
    done = run_script(tmp_path, *arguments)
    assert done.returncode == 2
    assert "TRAP_KEY" not in done.stdout + done.stderr
    assert "OTHER" not in done.stdout
    for planted in PLANTED:
        assert planted not in done.stdout + done.stderr


def test_t10e14_a_missing_file_gives_exit_code_2(tmp_path: Path) -> None:
    env_file, example_file = write_files(tmp_path)
    missing = tmp_path / "not_there.env"
    done = run_script(tmp_path, "--env", str(missing), "--example", str(example_file))
    assert done.returncode == 2 and "file not found: not_there.env" in done.stdout
    done = run_script(tmp_path, "--env", str(env_file), "--example", str(missing))
    assert done.returncode == 2
    assert p10_env_names.main(["--env", str(missing), "--example", str(example_file)]) == 2


def test_t10e14_the_script_has_no_default_path_and_opens_no_connection() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    code = text.split('"""', 2)[2]  # everything after the module text
    assert code.count("required=True") == 2
    assert "default=" not in code
    for forbidden in ("socket", "http", "urllib", "requests", "write_text", "write_bytes"):
        assert forbidden not in code, forbidden
    assert 'open(path, "rb")' in code and code.count("open(") == 1
    # a value is dropped character by character, never kept
    assert "continue  # the value: read and dropped, never kept" in code
    # of a value only the state of its quote is followed: no variable collects its text
    assert code.count("prefix += character") == 1 and "value +=" not in code
    text.encode("ascii")
