"""Compare the keys the Dart models read and write with the API schemas.

Phase 10 field check (contract FC10-4, FC10-7, FC10-8). For every key that a
`fromJson` reads: the name, the JSON type, whether null is allowed, the
"required" list, the nested model and the type of list items. For every
writer (`toJson`, `toUpdateJson`): every written key is accepted by the
request schema and every required key is written.

A difference is a FINDING unless it is one of the written exceptions of
pins.json. An exception that no longer applies is a finding too.
"""

from typing import Any

from .openapi_doc import describe, describe_text, schemas_of

# What each reader of lib/core/json_read.dart accepts:
# name -> (the JSON kinds it accepts, does it accept null or a missing key).
TEXT_KINDS = {"string", "date", "uuid", "date-time"}
READERS: dict[str, tuple[set[str], bool]] = {
    "readString": (TEXT_KINDS, False),
    "readStringOrNull": (TEXT_KINDS, True),
    "readInt": ({"integer"}, False),
    "readIntOrNull": ({"integer"}, True),
    "readDouble": ({"number", "integer"}, False),
    "readDoubleOrNull": ({"number", "integer"}, True),
    "readBool": ({"boolean"}, False),
    "readBoolOrNull": ({"boolean"}, True),
    "readUtc": ({"date-time"}, False),
    "readUtcOrNull": ({"date-time"}, True),
    "readMap": ({"object"}, False),
    "readMapOrNull": ({"object"}, True),
    "_mapOrNull": ({"object"}, True),
    "readList": ({"array"}, False),
    "readStringList": ({"array"}, False),
    "readIntListOrNull": ({"array"}, True),
    "readIntMap": ({"object"}, False),
    # UI redesign (4 December 2026): a list of [x, y] number pairs.
    "readPointList": ({"array"}, False),
}
# Readers that fix the type of the items of a list or of the values of a map.
ITEM_KIND = {"readIntMap": "integer", "readIntListOrNull": "integer", "readStringList": "string"}


def finding(kind: str, schema: str, key: str, app: str, api: str, note: str = "") -> dict[str, str]:
    """One difference: its class, the schema, the key and what each side says."""
    return {"class": kind, "schema": schema, "key": key, "app": app, "api": api, "note": note}


def camel_case(key: str) -> str:
    """'wait_minutes' -> 'waitMinutes': the Dart field name of a JSON key in this project."""
    first, *rest = key.split("_")
    return first + "".join(part[:1].upper() + part[1:] for part in rest)


def exception_set(pins: dict[str, Any], name: str) -> set[tuple[str, str]]:
    """The (schema, key) pairs of one written exception list of pins.json."""
    return {(entry["schema"], entry["key"]) for entry in pins.get(name, [])}


def compare_models(
    doc: dict[str, Any], models: dict[str, Any], pins: dict[str, Any]
) -> dict[str, Any]:
    """Compare every model class with its schema.

    Returns {"findings": [...], "table": [...], "notes": [...],
    "mirrored": [...]}. `table` has one row per key (also written by
    --json); `notes` are harmless facts that are printed but never fail.
    """
    schemas = schemas_of(doc)
    classes = models["classes"]
    findings: list[dict[str, str]] = []
    table: list[dict[str, str]] = []
    notes: list[str] = []
    mirrored: set[str] = set()

    lenient = exception_set(pins, "LENIENT")
    text_on_purpose = exception_set(pins, "TEXT_ON_PURPOSE")
    ignored = exception_set(pins, "IGNORED_KEYS")
    field_names = exception_set(pins, "FIELD_NAME_NOTE")
    used: set[tuple[str, str, str]] = set()  # (list name, schema, key) that applied
    writers: dict[str, str] = pins.get("WRITERS", {})
    writers_seen: set[str] = set()

    for class_name, info in classes.items():
        # ---- the reads of fromJson --------------------------------------
        if info["reads"] or not info["writes"]:
            schema_name = info["schema_hint"] or "(none)"
            if schema_name not in schemas:
                findings.append(
                    finding(
                        "link",
                        schema_name,
                        "-",
                        f"class {class_name} ({info['file']}): first word of its /// comment",
                        "no schema of this name in the document",
                    )
                )
            else:
                mirrored.add(schema_name)
                _compare_reads(
                    class_name,
                    info,
                    schema_name,
                    schemas[schema_name],
                    classes,
                    (lenient, text_on_purpose, ignored, field_names),
                    used,
                    findings,
                    table,
                    notes,
                )
        # ---- the writers ------------------------------------------------
        for function, keys in info["writes"].items():
            writer = f"{class_name}.{function}"
            target = writers.get(writer)
            if target is None or target not in schemas:
                findings.append(
                    finding(
                        "link",
                        str(target),
                        "-",
                        f"writer {writer} ({info['file']})",
                        "no request schema: add the writer to WRITERS in pins.json"
                        if target is None
                        else "no schema of this name in the document",
                    )
                )
                continue
            writers_seen.add(writer)
            mirrored.add(target)
            _compare_writer(writer, keys, target, schemas[target], findings, table, notes)

    # ---- a use of `json` the extractor could not follow -----------------
    for problem in models["problems"]:
        findings.append(
            finding(
                "unparsed_read",
                str(problem["class"] or "-"),
                "-",
                f"{problem['file']} line {problem['line']}: {problem['text']}",
                "-",
                "the check reads only read...(json, 'key') and '=> {...}' writers",
            )
        )

    # ---- schemas without a Dart model (FC10-8) --------------------------
    not_mirrored = {entry["schema"]: entry["reason"] for entry in pins.get("NOT_MIRRORED", [])}
    for schema_name in sorted(schemas):
        if schema_name not in mirrored and schema_name not in not_mirrored:
            findings.append(
                finding(
                    "schema_not_mirrored",
                    schema_name,
                    "-",
                    "no Dart model and not listed in NOT_MIRRORED",
                    "a schema of the document",
                )
            )

    # ---- written exceptions that no longer apply ------------------------
    for list_name in ("LENIENT", "TEXT_ON_PURPOSE", "IGNORED_KEYS", "FIELD_NAME_NOTE"):
        for entry in pins.get(list_name, []):
            if (list_name, entry["schema"], entry["key"]) not in used:
                findings.append(
                    finding(
                        "exception_unused",
                        entry["schema"],
                        entry["key"],
                        f"listed in {list_name}",
                        "the difference it excuses was not found",
                        "remove the entry from pins.json or correct it",
                    )
                )
    for schema_name in not_mirrored:
        if schema_name not in schemas or schema_name in mirrored:
            findings.append(
                finding(
                    "exception_unused",
                    schema_name,
                    "-",
                    "listed in NOT_MIRRORED",
                    "not in the document"
                    if schema_name not in schemas
                    else "the schema has a Dart model now",
                    "remove the entry from pins.json",
                )
            )
    for writer, target in writers.items():
        if writer not in writers_seen and target in schemas:
            findings.append(
                finding(
                    "exception_unused",
                    target,
                    "-",
                    f"WRITERS names {writer}",
                    "no such writer was found in lib/models",
                    "the writer must have the form 'Map<String, Object?> toJson() => {...};'",
                )
            )

    return {
        "findings": findings,
        "table": table,
        "notes": notes,
        "mirrored": sorted(mirrored),
    }


def _compare_reads(
    class_name: str,
    info: dict[str, Any],
    schema_name: str,
    schema: dict[str, Any],
    classes: dict[str, Any],
    exceptions: tuple[set, set, set, set],
    used: set[tuple[str, str, str]],
    findings: list[dict[str, str]],
    table: list[dict[str, str]],
    notes: list[str],
) -> None:
    """The keys one fromJson reads against one response schema."""
    lenient, text_on_purpose, ignored, field_names = exceptions
    props = schema.get("properties", {})
    required = set(schema.get("required", []))
    read_keys = {read["key"]: read for read in info["reads"]}

    for key, read in read_keys.items():
        reader = read["reader"]
        row = {
            "dart_class": class_name,
            "schema": schema_name,
            "key": key,
            "reader": reader,
            "api": "-",
            "required": "-",
            "verdict": "ok",
        }
        table.append(row)
        if reader not in READERS:
            findings.append(
                finding(
                    "reader_unknown",
                    schema_name,
                    key,
                    f"{reader} ({class_name})",
                    "-",
                    "teach READERS in scripts/p10_fields/compare.py what this reader accepts",
                )
            )
            row["verdict"] = "reader_unknown"
            continue
        accepted, null_ok = READERS[reader]
        fills_null = null_ok or bool(read["default"])
        if key not in props:
            effect = "the app always sees null" if fills_null else "every answer is refused"
            findings.append(
                finding(
                    "key_not_in_api",
                    schema_name,
                    key,
                    f"{reader} ({class_name})",
                    "the schema has no such key",
                    effect,
                )
            )
            row["verdict"] = "key_not_in_api"
            continue
        described = describe(props[key])
        api_text = describe_text(described)
        row["api"] = api_text
        row["required"] = "yes" if key in required else "no"
        verdicts: list[str] = []

        def add(kind: str, note: str = "") -> None:
            findings.append(
                finding(kind, schema_name, key, f"{reader} ({class_name})", api_text, note)
            )
            verdicts.append(kind)

        # The value must land in the Dart field of the same name: the key
        # 'wait_minutes' in the field waitMinutes. Two keys of the same type
        # read into each other's field would pass every other comparison.
        if read["field"] != camel_case(key):
            if (schema_name, key) in field_names:
                used.add(("FIELD_NAME_NOTE", schema_name, key))
                verdicts.append("field name on purpose")
            else:
                add(
                    "field_name",
                    f"the value is put into the Dart field '{read['field']}', "
                    f"expected '{camel_case(key)}'; not in FIELD_NAME_NOTE",
                )
        kind = described["kind"]
        if kind not in accepted:
            add("type", "the reader does not accept this JSON type")
        elif kind == "integer" and "Double" in reader:
            notes.append(f"{schema_name}.{key}: API integer read as a double (harmless widening)")
        elif kind in ("date", "uuid", "date-time") and "String" in reader:
            if (schema_name, key) in text_on_purpose:
                used.add(("TEXT_ON_PURPOSE", schema_name, key))
                verdicts.append("text on purpose")
            else:
                add("text_for_typed", f"an API {kind} kept as plain text, not in TEXT_ON_PURPOSE")
        if described["nullable"] and not fills_null:
            add("nullable_in_api_required_in_app", "an answer with null is refused by the app")
        if not described["nullable"] and null_ok:
            if (schema_name, key) in lenient:
                used.add(("LENIENT", schema_name, key))
                verdicts.append("lenient on purpose")
            else:
                add("lenient", "never null in the API, null accepted by the app; not in LENIENT")
        if key not in required and not fills_null:
            add(
                "not_required_in_api",
                "the key is not in the schema's 'required' list, the app refuses an answer "
                "without it",
            )
        child = read["child"]
        target = described["ref"] or (described["items"] or {}).get("ref")
        if child:
            child_schema = classes.get(child, {}).get("schema_hint")
            if target != child_schema:
                add(
                    "nested_model",
                    f"the app parses {child} (= {child_schema}), the API sends {target}",
                )
        elif target:
            add("nested_model", f"the API sends {target}, the app reads it without a model")
        wanted_items = ITEM_KIND.get(reader)
        if wanted_items and (described["items"] or {}).get("kind") != wanted_items:
            add("list_items", f"the app wants {wanted_items} items")
        if verdicts:
            row["verdict"] = ", ".join(verdicts)

    for key in props:
        if key in read_keys:
            continue
        api_text = describe_text(describe(props[key]))
        row = {
            "dart_class": class_name,
            "schema": schema_name,
            "key": key,
            "reader": "-",
            "api": api_text,
            "required": "yes" if key in required else "no",
            "verdict": "not read",
        }
        table.append(row)
        if (schema_name, key) in ignored:
            used.add(("IGNORED_KEYS", schema_name, key))
            row["verdict"] = "ignored on purpose"
        else:
            findings.append(
                finding(
                    "key_not_read",
                    schema_name,
                    key,
                    f"{class_name} does not read it",
                    api_text,
                    "read it in the model, or list it in IGNORED_KEYS with the reason",
                )
            )


def _compare_writer(
    writer: str,
    keys: list[str],
    schema_name: str,
    schema: dict[str, Any],
    findings: list[dict[str, str]],
    table: list[dict[str, str]],
    notes: list[str],
) -> None:
    """The keys one toJson / toUpdateJson writes against one request schema.

    Only the key text is seen, so only two things are checked: every written
    key is accepted, and every required key is written (contract FC10-4).
    """
    props = schema.get("properties", {})
    required = set(schema.get("required", []))
    forbids_extra = schema.get("additionalProperties") is False
    for key in keys:
        accepted = key in props
        table.append(
            {
                "dart_class": writer,
                "schema": schema_name,
                "key": key,
                "reader": "write",
                "api": describe_text(describe(props[key])) if accepted else "-",
                "required": "yes" if key in required else "no",
                "verdict": "ok" if accepted else "request_key_not_accepted",
            }
        )
        if not accepted:
            findings.append(
                finding(
                    "request_key_not_accepted",
                    schema_name,
                    key,
                    f"written by {writer}",
                    "the request schema has no such key",
                    "answered 422: extra keys are forbidden"
                    if forbids_extra
                    else "silently ignored by the API",
                )
            )
    for key in props:
        if key in keys:
            continue
        if key in required:
            findings.append(
                finding(
                    "request_required_key_not_sent",
                    schema_name,
                    key,
                    f"never written by {writer}",
                    "required by the request schema",
                    "answered 422",
                )
            )
        else:
            notes.append(f"{schema_name}.{key}: optional request key that {writer} never sends")
