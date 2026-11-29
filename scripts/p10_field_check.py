"""Phase 10 field check: one command, no database, no network.

Checks that the JSON field names and types of the API schemas (FastAPI,
Pydantic) and of the Flutter models (lib/models) agree. Run it from the
project root:

    .\\.venv\\Scripts\\python.exe scripts\\p10_field_check.py

Options:
    --openapi FILE   use a saved OpenAPI document instead of building one
    --app FOLDER     the Flutter app folder (default: frontend\\flutter_app)
    --json FILE      also write the full result as JSON

Exit code: 0 = no finding; 1 = at least one finding (each is printed with
its class, schema, key and what both sides say); 2 = the check could not run.

How it stays away from every database (contract FC10-2): before the backend
is imported this process is put into test mode with a database address on a
closed port. Building the document only reads the backend code; no
connection is made. The file .env is not read by this script.

Nothing is started and nothing in the project is changed. The written
exceptions and the pinned numbers are in scripts\\p10_fields\\pins.json.
"""

import argparse
import json
import sys
from pathlib import Path

# The check leaves no file behind, not even Python's compiled copies.
sys.dont_write_bytecode = True

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_APP = PROJECT_ROOT / "frontend" / "flutter_app"
BACKEND_DIR = PROJECT_ROOT / "backend"


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Phase 10 field check: API schemas against the Flutter models."
    )
    parser.add_argument("--openapi", type=Path, help="a saved OpenAPI document (JSON)")
    parser.add_argument("--app", type=Path, default=DEFAULT_APP, help="the Flutter app folder")
    parser.add_argument("--json", type=Path, dest="json_file", help="write the full result here")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Run the check. Returns the exit code."""
    import p10_fields
    from p10_fields import openapi_doc

    try:
        arguments = parse_arguments(argv)
    except SystemExit as stop:
        # argparse prints its own message; a wrong option is "could not run".
        return 0 if stop.code == 0 else 2

    try:
        if not (arguments.app / "lib" / "models").is_dir():
            raise FileNotFoundError(f"no lib\\models folder under {arguments.app}")
        if arguments.openapi is not None:
            doc = openapi_doc.load_document(arguments.openapi)
            source = f"read from the file {arguments.openapi}"
        else:
            try:
                doc = openapi_doc.build_document()
            except Exception as problem:
                # Only the kind of error is printed: the message of a settings
                # error can repeat a value of the environment.
                kind = type(problem).__name__
                print(f"COULD NOT RUN: the backend could not build its document ({kind}).")
                print("Its message is not printed here (it could repeat a setting value).")
                print("Check: run from the project root with .\\.venv\\Scripts\\python.exe.")
                print("RESULT: not checked (exit code 2).")
                return 2
            source = "built in memory from backend\\app (app_env=test, no database connection)"
        if not doc.get("paths") or not openapi_doc.schemas_of(doc):
            raise ValueError("the OpenAPI document has no paths or no schemas")
        pins = p10_fields.load_pins()
        result = p10_fields.run_check(doc, arguments.app, BACKEND_DIR, pins)
    except Exception as problem:  # every failure to RUN is exit code 2, never 0 or 1
        print(f"COULD NOT RUN: {type(problem).__name__}: {problem}")
        print("RESULT: not checked (exit code 2).")
        return 2

    result["openapi_source"] = source
    result["app_folder"] = str(arguments.app)
    print(f"OpenAPI document: {source}")
    print(f"Flutter app:      {arguments.app}")
    for line in p10_fields.report_lines(result):
        print(line)
    code = p10_fields.exit_code(result)
    result["exit_code"] = code
    if arguments.json_file is not None:
        with open(arguments.json_file, "w", encoding="ascii") as handle:
            json.dump(result, handle, indent=1, ensure_ascii=True)
        print(f"Full result written to {arguments.json_file}")
    return code


if __name__ == "__main__":
    # Only here, in this process: test mode and a database address that cannot
    # answer. No test imports this file and calls it (contract FC10-2).
    from p10_fields import openapi_doc as _openapi_doc

    _openapi_doc.set_database_free_environment()
    raise SystemExit(main(sys.argv[1:]))
