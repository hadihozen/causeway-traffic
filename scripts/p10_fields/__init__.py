"""Phase 10 field check: do the API schemas and the Flutter models agree?

Roadmap exit row: "JSON field names and types match between the API schemas
and the Flutter models". The one command is scripts/p10_field_check.py; this
package holds its parts:

  openapi_doc   the OpenAPI document (the API side), built without a database
  dart_keys     the keys the Dart models read and write (the app side)
  compare       key by key: name, type, null, required, nested model
  routes        every call of lib/services against the operations
  code_lists    the lists of codes of the app against the API enumerations
  samples       every saved API answer against the document
  pins.json     the pinned numbers and the written exceptions

Nothing here opens a database or the network, and nothing is written into
the project. The Dart files are read as text; they are never run.

What this check can NOT see is written in section 4.3 of the Phase 10
contract and in the Phase 10 guide: it reads code and saved answers, never a
running server and never a screen.
"""

import json
from pathlib import Path
from typing import Any

from . import code_lists, compare, dart_keys, routes, samples

PINS_FILE = Path(__file__).resolve().parent / "pins.json"

# The folders with saved answers, relative to the Flutter app folder.
SAMPLE_FOLDERS = ("test/fixtures/api", "test/contract/samples_p10")


def load_pins(path: Path = PINS_FILE) -> dict[str, Any]:
    """Read pins.json."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def run_check(
    doc: dict[str, Any],
    app_dir: Path,
    backend_dir: Path,
    pins: dict[str, Any],
    sample_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    """Run every part of the check and return one result.

    doc          the OpenAPI document (a dict)
    app_dir      the Flutter app folder (it holds lib/ and test/)
    backend_dir  the backend folder (it holds app/core/errors.py)
    pins         the content of pins.json
    sample_dirs  the folders with saved answers (default: SAMPLE_FOLDERS)

    The result has "findings" (empty = the two sides agree), "numbers" (what
    was read, compared with the pins) and the tables behind them.
    """
    lib_dir = app_dir / "lib"
    if sample_dirs is None:
        sample_dirs = [app_dir / folder for folder in SAMPLE_FOLDERS]

    models = dart_keys.read_models(lib_dir / "models")
    compared = compare.compare_models(doc, models, pins)
    routed = routes.check_routes(doc, lib_dir, models, pins)
    listed = code_lists.check_code_lists(doc, lib_dir, pins)
    backend = code_lists.check_backend_names(doc, backend_dir, lib_dir, pins)
    sampled = samples.check_samples(doc, sample_dirs, pins)

    findings: list[dict[str, str]] = []
    findings += compared["findings"]

    # A reader of json_read.dart the comparison does not know.
    json_read = lib_dir / "core" / "json_read.dart"
    reader_names = dart_keys.reader_functions(json_read) if json_read.is_file() else []
    for name in reader_names:
        if name not in compare.READERS:
            findings.append(
                compare.finding(
                    "reader_unknown",
                    "-",
                    name,
                    "a function of lib/core/json_read.dart",
                    "-",
                    "teach READERS in scripts/p10_fields/compare.py what this reader accepts",
                )
            )

    findings += routed["findings"]
    findings += listed["findings"]
    findings += backend["findings"]
    findings += sampled["findings"]

    # The pinned numbers (contract FC10-6).
    numbers = dart_keys.totals(models)
    numbers["code_lists"] = listed["code_lists"]
    numbers["call_sites"] = routed["call_sites"]
    for name, expected in pins.get("PINS", {}).items():
        if numbers.get(name) != expected:
            findings.append(
                compare.finding(
                    "pin",
                    "-",
                    name,
                    f"the check read {numbers.get(name)}",
                    f"pins.json expects {expected}",
                    "look at what changed, then correct the code or the pin",
                )
            )

    return {
        "findings": findings,
        "numbers": numbers,
        "pins": pins.get("PINS", {}),
        "keys_compared": numbers["keys_read"] + numbers["keys_written"],
        "schemas_in_document": len(doc.get("components", {}).get("schemas", {})),
        "schemas_mirrored": compared["mirrored"],
        "notes": compared["notes"],
        "key_table": compared["table"],
        "call_table": routed["rows"],
        "operations_called": routed["operations_called"],
        "client_auth_defaults": routed["auth_defaults"],
        "code_list_table": listed["rows"],
        "partial_list_table": listed["partial_rows"],
        "sample_counts": sampled["counts"],
        "sample_table": sampled["results"],
        "sample_folders": [str(folder) for folder in sample_dirs],
        "keys_never_with_a_value_in_a_sample": samples.keys_never_with_a_value(
            compared["table"], sampled["with_value"]
        ),
        "unparsed": models["problems"],
    }


def exit_code(result: dict[str, Any]) -> int:
    """0 = no finding; 1 = at least one finding (2, "could not run", is the script's)."""
    return 1 if result["findings"] else 0


def finding_line(item: dict[str, str]) -> str:
    """One finding as one printed line: class, schema, key and both sides."""
    line = (
        f"FINDING [{item['class']}] schema {item['schema']} | key {item['key']} | "
        f"app: {item['app']} | API: {item['api']}"
    )
    return line + (f" | {item['note']}" if item["note"] else "")


def report_lines(result: dict[str, Any]) -> list[str]:
    """The printed report (plain ASCII)."""
    numbers = result["numbers"]
    counts = result["sample_counts"]
    lines = [
        "Phase 10 field check: API schemas against the Flutter models",
        "(read from code and saved answers; no database, no network, no running server)",
        "",
        f"Schemas in the document:      {result['schemas_in_document']} "
        f"({len(result['schemas_mirrored'])} with a Dart model)",
        f"Model classes read:           {numbers['model_classes']}",
        f"Keys compared:                {result['keys_compared']} "
        f"({numbers['keys_read']} read, {numbers['keys_written']} written)",
        f"Unparsed uses of json:        {numbers['unparsed_reads']}",
        f"Call sites in lib/services:   {numbers['call_sites']} "
        f"({len(result['operations_called'])} operations)",
        f"Code lists compared:          {numbers['code_lists']} "
        f"(+ {len(result['partial_list_table'])} partial on purpose)",
        f"Saved samples:                {counts['samples']} "
        f"({counts['fit']} fit, {counts['skipped']} skipped, {counts['do_not_fit']} do NOT fit)",
    ]
    for name, schema, verdict in result["sample_table"]:
        if verdict.startswith("skipped"):
            lines.append(f"  sample skipped: {name} ({verdict})")
    never = result["keys_never_with_a_value_in_a_sample"]
    lines.append("")
    lines.append(
        f"Information (not a finding): {len(never)} read keys hold a value in NO saved sample; "
        "they are checked by their schema only:"
    )
    for at in range(0, len(never), 4):
        lines.append("  " + ", ".join(never[at : at + 4]))
    for note in result["notes"]:
        lines.append(f"Note (not a finding): {note}")
    lines.append("")
    if result["findings"]:
        lines.append(f"FINDINGS: {len(result['findings'])}")
        lines.extend(finding_line(item) for item in result["findings"])
        lines.append("")
        lines.append("RESULT: the API schemas and the Flutter models do NOT agree (exit code 1).")
    else:
        lines.append("FINDINGS: 0")
        lines.append("RESULT: field names and types agree (exit code 0).")
    return lines
