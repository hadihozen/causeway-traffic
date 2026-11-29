"""Check every saved API answer (sample) against the OpenAPI document.

Phase 10 field check (contract FC10-9). A sample is a JSON file with the
keys `request` (method, path), `status` and `body`, saved from a running API
in an earlier step. The check is strict in BOTH directions:

  - every key of the body is in the schema (an unknown key means the sample
    or the schema is out of date);
  - every key of the schema is in the body (the API always sends all keys);
  - type, enumerated value, date-time with a zone, nested objects and lists.

It also counts, per schema key, how many samples hold a value that is not
null. A key that never holds a value is checked by its schema only; those
keys are printed as information so nobody takes the samples for more than
they are.
"""

import json
import re
from pathlib import Path
from typing import Any

from .compare import finding
from .openapi_doc import find_by_path, json_schema_of, ref_name, schemas_of

ZONE_AT_END = re.compile(r"(Z|[+-]\d{2}:?\d{2})$")
DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ERROR_SCHEMA = {"$ref": "#/components/schemas/ErrorResponse"}


class Checker:
    """Checks values against schemas and remembers which keys held a value."""

    def __init__(self, doc: dict[str, Any]) -> None:
        self.schemas = schemas_of(doc)
        self.with_value: dict[tuple[str, str], int] = {}  # (schema, key) -> samples

    def resolve(self, schema: dict[str, Any]) -> dict[str, Any]:
        while "$ref" in schema:
            schema = self.schemas.get(ref_name(schema) or "", {})
        return schema

    def check(self, value: Any, schema: dict[str, Any], where: str, problems: list[str]) -> None:
        """Append one text to `problems` for every mismatch of value against schema."""
        variants = schema.get("anyOf")
        if variants:
            if value is None:
                if not any(v.get("type") == "null" for v in variants):
                    problems.append(f"{where}: null but not nullable")
                return
            first_trial: list[str] | None = None
            for variant in variants:
                if variant.get("type") == "null":
                    continue
                trial: list[str] = []
                self.check(value, variant, where, trial)
                if not trial:
                    return
                if first_trial is None:
                    first_trial = trial
            problems.extend(first_trial or [f"{where}: fits no variant"])
            return
        name = ref_name(schema)
        plain = self.resolve(schema)
        json_type = plain.get("type")
        if value is None:
            if json_type != "null":
                problems.append(f"{where}: null but not nullable")
            return
        if "enum" in plain and value not in plain["enum"]:
            problems.append(f"{where}: {value!r} not in the enum {plain['enum']}")
        if "const" in plain and value != plain["const"]:
            problems.append(f"{where}: {value!r} is not {plain['const']!r}")
        if json_type == "string":
            if not isinstance(value, str):
                problems.append(f"{where}: not a string")
            elif plain.get("format") == "date-time" and not ZONE_AT_END.search(value):
                problems.append(f"{where}: date-time without a zone")
            elif plain.get("format") == "date" and not DATE_ONLY.match(value):
                problems.append(f"{where}: not a date")
        elif json_type == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                problems.append(f"{where}: not an integer ({value!r})")
        elif json_type == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                problems.append(f"{where}: not a number")
        elif json_type == "boolean":
            if not isinstance(value, bool):
                problems.append(f"{where}: not a boolean")
        elif json_type == "array":
            if not isinstance(value, list):
                problems.append(f"{where}: not a list")
            else:
                for index, item in enumerate(value):
                    self.check(item, plain.get("items", {}), f"{where}[{index}]", problems)
        elif json_type == "object":
            if not isinstance(value, dict):
                problems.append(f"{where}: not an object")
                return
            props = plain.get("properties")
            if props is None:
                free = plain.get("additionalProperties")
                if isinstance(free, dict):
                    for key, item in value.items():
                        self.check(item, free, f"{where}.{key}", problems)
                return
            title = name or plain.get("title", "?")
            for key in value:
                if key not in props:
                    problems.append(f"{where}.{key}: key not in the schema {title}")
            for key, prop in props.items():
                if key not in value:
                    problems.append(f"{where}.{key}: key of the schema {title} is missing")
                    continue
                if value[key] is not None:
                    self.with_value[(title, key)] = self.with_value.get((title, key), 0) + 1
                self.check(value[key], prop, f"{where}.{key}", problems)


def check_samples(
    doc: dict[str, Any], sample_dirs: list[Path], pins: dict[str, Any]
) -> dict[str, Any]:
    """Check every *.json file of the sample folders.

    Returns {"findings", "results": [(file, schema, verdict)], "with_value",
    "counts"}.
    """
    checker = Checker(doc)
    findings: list[dict[str, str]] = []
    results: list[tuple[str, str, str]] = []
    skip_reasons = {entry["file"]: entry["reason"] for entry in pins.get("SKIPPED_SAMPLES", [])}
    skipped_seen: set[str] = set()
    unlisted = {
        (entry["method"], entry["path"], int(entry["status"])): entry
        for entry in pins.get("UNLISTED_STATUS", [])
    }

    def bad(name: str, schema: str, text: str) -> None:
        results.append((name, schema, text))
        findings.append(finding("sample", schema, name, "saved sample", text))

    files: list[Path] = []
    for folder in sample_dirs:
        if folder.is_dir():
            files.extend(sorted(folder.glob("*.json")))

    for path in files:
        name = path.name
        if name in skip_reasons:
            skipped_seen.add(name)
            results.append((name, "-", "skipped: " + skip_reasons[name]))
            continue
        try:
            sample = json.loads(path.read_text(encoding="utf-8"))
            method = sample["request"]["method"]
            request_path = sample["request"]["path"]
            status = int(sample["status"])
        except (ValueError, KeyError, TypeError) as problem:
            bad(name, "-", f"not a sample file (request.method, request.path, status): {problem!r}")
            continue
        body = sample.get("body")
        is_error_body = isinstance(body, dict) and "error" in body
        found = find_by_path(doc, method, request_path)
        if found is None:
            # An unknown path: the API still answers with its one error shape.
            if status == 404 and is_error_body:
                problems: list[str] = []
                checker.check(body, ERROR_SCHEMA, "body", problems)
                if problems:
                    bad(name, "ErrorResponse", "; ".join(problems[:6]))
                else:
                    results.append((name, "ErrorResponse (unknown path)", "fits"))
            else:
                bad(name, "-", f"no operation {method} {request_path} in the document")
            continue
        template, operation = found
        response = operation.get("responses", {}).get(str(status))
        schema_label = ""
        if response is None and (method, template, status) in unlisted:
            # A written exception: the document does not list this status,
            # the body is the same as for another status.
            same_as = str(unlisted[(method, template, status)]["same_body_as"])
            response = operation.get("responses", {}).get(same_as)
            schema_label = f" (status {status} unlisted: checked as {same_as})"
            if response is None:
                bad(
                    name, "-", f"UNLISTED_STATUS names status {same_as}, which is not listed either"
                )
                continue
        if response is None:
            # A status the document does not list for this route (401 or 413
            # from the middleware): it must still be the one error shape.
            if is_error_body:
                problems = []
                checker.check(body, ERROR_SCHEMA, "body", problems)
                if problems:
                    bad(name, "ErrorResponse", "; ".join(problems[:6]))
                else:
                    label = f"ErrorResponse (status {status} not listed for {method} {template})"
                    results.append((name, label, "fits"))
            else:
                bad(name, "-", f"status {status} is not in the document for {method} {template}")
            continue
        schema = json_schema_of(response)
        if schema is None:
            if response.get("content"):
                results.append((name, "(a file, not JSON)", "skipped: not JSON"))
            elif body in (None, ""):
                results.append((name, "(no body)", "fits"))
            else:
                bad(name, "(no body)", "the sample has a body, the document declares none")
            continue
        problems = []
        checker.check(body, schema, "body", problems)
        schema_name = (ref_name(schema) or "(inline)") + schema_label
        if problems:
            bad(name, schema_name, "; ".join(problems[:6]))
        else:
            results.append((name, schema_name, "fits"))

    # ---- written exceptions that no longer apply ----
    for name in skip_reasons:
        if name not in skipped_seen:
            findings.append(
                finding(
                    "exception_unused",
                    "-",
                    name,
                    "listed in SKIPPED_SAMPLES",
                    "no such file in the sample folders",
                    "remove the entry from pins.json",
                )
            )
    for (method, template, status), entry in unlisted.items():
        operation = doc.get("paths", {}).get(template, {}).get(method.lower())
        responses = operation.get("responses", {}) if operation else {}
        if str(status) in responses or str(entry["same_body_as"]) not in responses:
            findings.append(
                finding(
                    "exception_unused",
                    "-",
                    f"{method} {template} {status}",
                    "listed in UNLISTED_STATUS",
                    f"the document lists {sorted(responses)}",
                    "the exception applies only while the status is unlisted and "
                    f"{entry['same_body_as']} is listed",
                )
            )

    counts = {
        "samples": len(results),
        "fit": sum(1 for row in results if row[2] == "fits"),
        "skipped": sum(1 for row in results if row[2].startswith("skipped")),
        "do_not_fit": sum(
            1 for row in results if row[2] != "fits" and not row[2].startswith("skip")
        ),
    }
    return {
        "findings": findings,
        "results": results,
        "with_value": {f"{schema}.{key}": n for (schema, key), n in checker.with_value.items()},
        "counts": counts,
    }


def keys_never_with_a_value(table: list[dict[str, str]], with_value: dict[str, int]) -> list[str]:
    """The keys the app READS that hold a value in no sample (information only)."""
    out = []
    for row in table:
        if row["reader"] in ("-", "write"):
            continue
        name = f"{row['schema']}.{row['key']}"
        if name not in with_value and name not in out:
            out.append(name)
    return out
