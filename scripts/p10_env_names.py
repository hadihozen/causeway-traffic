"""Compare the NAMES of the settings in two files, never their values (rule EN10).

    python scripts\\p10_env_names.py --env .env --example .env.example

Why. A setting that is listed in .env.example but missing from .env silently
runs on its code default. This script shows such names. It is made so that it
cannot leak a secret:

- both options are REQUIRED. There is no default path: a call without them
  reads nothing and exits 2;
- a file is read ONE CHARACTER AT A TIME. Of each line only the part before
  the first "=" is collected, and only while it can still be a setting name
  (an optional "export ", then a capital letter and capitals, digits or "_").
  Everything after the "=" is read and dropped character by character: a value
  is never held in a variable, never printed, never stored and never compared.
  Of a value only ONE thing is remembered while its line is read: whether it
  began with a quote that is still open at the end of the line;
- a value in quotes may go on over several lines. Every following line up to
  the closing quote is a CONTINUATION of that value: it is only counted, never
  read as "NAME=...", even when it looks like one (a line of capitals and
  digits that ends in "=" is common in a pasted key);
- a line that is not empty, not a comment and not "NAME=..." (a line without
  "=", a continuation line, a pasted key) is only COUNTED. Its line NUMBER is
  reported, never its text;
- a name that is ONLY in the settings file is printed only when it is one of
  the names docker-compose.yml reads (KNOWN_EXTRA_NAMES). Any other such name
  could be a secret pasted on the wrong side of "=": its line NUMBER is
  printed, not the name;
- it opens no network connection and writes no file.

It prints the names that are in the example file but not in the settings file
(a default is then in use), and how many names are only in the settings file.

Exit codes: 0 the same names; 1 different names; 2 a file is missing or an
option is missing.
"""

import argparse
import re
import sys
from pathlib import Path

# A complete name part: optional "export ", NAME, optional spaces (then "=").
_NAME = re.compile(r"(?:export\s+)?([A-Z][A-Z0-9_]{0,63})\s*")
# Every beginning of such a part. As soon as the collected text no longer
# matches, the rest of the line is dropped unread.
_PARTIAL = re.compile(
    r"(?:e|ex|exp|expo|expor|export|export\s+|(?:export\s+)?[A-Z][A-Z0-9_]{0,63}\s*)?"
)
_BYTE_ORDER_MARK = b"\xef\xbb\xbf"
# Names that docker-compose.yml reads from the settings file. They are public
# names of this project, so one of them may be printed even when the example
# file does not list it.
KNOWN_EXTRA_NAMES = frozenset(
    {
        "PGADMIN_DEFAULT_EMAIL",
        "PGADMIN_DEFAULT_PASSWORD",
        "POSTGRES_DB",
        "POSTGRES_PASSWORD",
        "POSTGRES_PORT",
        "POSTGRES_USER",
    }
)


def read_names(path: Path) -> tuple[dict[str, int], list[int]]:
    """The setting names of a file, each with the number of its line, and the
    numbers of the lines that were not understood."""
    names: dict[str, int] = {}
    not_understood: list[int] = []
    with open(path, "rb") as handle:
        if handle.read(3) != _BYTE_ORDER_MARK:
            handle.seek(0)
        number = 1
        prefix = ""  # the text before the first "=", only while it can be a name
        possible = True  # can the line still be "NAME=..."?
        after_equals = False
        first = ""  # the first character of the line that is not white space
        # About a value, only this is remembered (never a character of it
        # beyond the quote sign itself):
        value_started = False  # has a character of the value been seen that is not a space?
        open_quote = ""  # the quote sign the value began with, while it is still open
        escaped = False  # was the last character a backslash (inside double quotes)?
        continuation = False  # is this line the continuation of a quoted value?
        while True:
            byte = handle.read(1)
            at_end = byte == b""
            if at_end or byte == b"\n":
                if continuation:
                    # A later line of a quoted value: counted by its number only.
                    not_understood.append(number)
                elif first == "":
                    pass  # an empty line
                elif first == "#":
                    pass  # a comment
                elif after_equals and possible and _NAME.fullmatch(prefix):
                    names.setdefault(_NAME.fullmatch(prefix).group(1), number)
                else:
                    not_understood.append(number)
                if at_end:
                    break
                number += 1
                # A quote that is still open makes the next line a continuation.
                continuation = open_quote != ""
                prefix, possible, after_equals, first = "", True, False, ""
                value_started, escaped = False, False
                continue
            character = byte.decode("latin-1")
            if continuation or after_equals:
                # The value: read and dropped, never kept. Only the state of
                # its quote is followed.
                if open_quote:
                    if escaped:
                        escaped = False
                    elif character == "\\" and open_quote == '"':
                        escaped = True
                    elif character == open_quote:
                        open_quote = ""
                elif after_equals and not value_started and not character.isspace():
                    value_started = True
                    if character in ('"', "'"):
                        open_quote = character
                continue  # the value: read and dropped, never kept
            if first == "" and not character.isspace():
                first = character
            if character == "=":
                after_equals = True
                continue
            if possible:
                prefix += character
                if not _PARTIAL.fullmatch(prefix):
                    # Not a setting name: forget what was collected.
                    possible = False
                    prefix = ""
    return names, not_understood


def main(argv: list[str] | None = None) -> int:
    """See the module text."""
    parser = argparse.ArgumentParser(
        description="Compare the NAMES of the settings in two files (never a value)."
    )
    parser.add_argument("--env", required=True, help="the settings file, for example .env")
    parser.add_argument("--example", required=True, help="the example file, .env.example")
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        # A missing option: nothing was read.
        return 2
    env_path, example_path = Path(args.env), Path(args.example)
    for path in (env_path, example_path):
        if not path.is_file():
            print(f"file not found: {path.name}")
            return 2
    env_names, env_odd = read_names(env_path)
    example_names, example_odd = read_names(example_path)

    missing = sorted(set(example_names) - set(env_names))
    only_env = sorted(set(env_names) - set(example_names))
    print(f"Setting names in {env_path.name}: {len(env_names)}")
    print(f"Setting names in {example_path.name}: {len(example_names)}")
    print(
        f"In {example_path.name} but not in {env_path.name} "
        f"(the code default is in use): {len(missing)}"
    )
    for name in missing:
        print(f"  {name}")
    print(f"Only in {env_path.name}: {len(only_env)}")
    for name in only_env:
        if name in KNOWN_EXTRA_NAMES:
            print(f"  {name}")
        else:
            # It could be a secret pasted on the wrong side of "=".
            print(f"  <name not shown> on line {env_names[name]}")
    for path, odd in ((env_path, env_odd), (example_path, example_odd)):
        if odd:
            numbers = ", ".join(str(number) for number in odd)
            print(
                f"{path.name}: {len(odd)} line(s) not understood (line numbers: {numbers}); "
                "their text is not shown"
            )
    same = not missing and not only_env
    print("The two files hold the same setting names." if same else "The names differ.")
    print("No value was read into a variable, printed, stored or compared.")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
