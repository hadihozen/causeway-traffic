"""The OpenAPI document of the backend: built in memory, or read from a file.

Phase 10 field check (contract FC10-2). The document is the list of every
route of the API and of every JSON schema it sends or accepts. FastAPI writes
it from the Pydantic schemas, so it is the API side of the comparison.

Nothing here opens a database or the network. The document is built by
`create_app().openapi()`, which only reads the Python code of the backend.
"""

import json
import os
import re
from pathlib import Path
from typing import Any

# A made-up address on a closed port. It is put into the process before the
# backend is imported, so that even a mistake could not reach a real
# database. It is not a secret: nothing listens there.
PLACEHOLDER_TEST_DATABASE_URL = (
    "postgresql+psycopg://x:closedport-placeholder@127.0.0.1:59999/causeway_traffic_test"
)

# Every route of the API starts with this.
API_PREFIX = "/api/v1"


def set_database_free_environment() -> None:
    """Put this process into test mode with a database address that cannot answer.

    Called ONLY by scripts/p10_field_check.py under `if __name__ == "__main__":`.
    No test calls it: the placeholder would stay in the whole pytest process.
    """
    os.environ["APP_ENV"] = "test"
    os.environ["DEMO_MODE"] = "false"
    os.environ["TEST_DATABASE_URL"] = PLACEHOLDER_TEST_DATABASE_URL


def build_document() -> dict[str, Any]:
    """Build the document from the backend code of this project (no database)."""
    # Imported here and not at the top: the environment must be set first.
    from app.core.config import get_settings
    from app.main import create_app

    settings = get_settings()
    if settings.app_env != "test" or settings.demo_mode:
        raise RuntimeError(
            "the field check builds the document in test mode only "
            f"(found app_env={settings.app_env}, demo_mode={settings.demo_mode})"
        )
    return create_app().openapi()


def load_document(path: Path) -> dict[str, Any]:
    """Read a saved document (the --openapi option)."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def schemas_of(doc: dict[str, Any]) -> dict[str, Any]:
    """The component schemas of the document: name -> schema."""
    return doc.get("components", {}).get("schemas", {})


def ref_name(schema: dict[str, Any]) -> str | None:
    """'#/components/schemas/PlanResponse' -> 'PlanResponse'; None without a $ref."""
    ref = schema.get("$ref")
    return ref.split("/")[-1] if ref else None


def describe(prop: dict[str, Any]) -> dict[str, Any]:
    """Reduce one schema property to the few facts the comparison needs.

    kind      'string', 'date-time', 'date', 'uuid', 'integer', 'number',
              'boolean', 'array', 'object', 'any', or 'union:a|b'
    nullable  True when the API may send null
    enum      the list of allowed values, or None
    ref       the name of the nested schema, or None
    items     the same description for the items of a list or the values of
              an object with free keys, or None
    """
    out: dict[str, Any] = {
        "kind": None,
        "nullable": False,
        "enum": None,
        "ref": None,
        "items": None,
    }
    variants = prop.get("anyOf") or prop.get("oneOf")
    if variants:
        not_null = [v for v in variants if v.get("type") != "null"]
        nullable = len(not_null) != len(variants)
        if len(not_null) == 1:
            inner = describe(not_null[0])
            inner["nullable"] = nullable
            return inner
        out["nullable"] = nullable
        out["kind"] = "union:" + "|".join(describe(v)["kind"] or "?" for v in not_null)
        return out
    if "$ref" in prop:
        out["kind"] = "object"
        out["ref"] = ref_name(prop)
        return out
    if "allOf" in prop and len(prop["allOf"]) == 1:
        return describe(prop["allOf"][0])
    json_type = prop.get("type")
    if json_type == "null":
        out["kind"] = "null"
        out["nullable"] = True
        return out
    if "const" in prop:
        out["enum"] = [prop["const"]]
    if "enum" in prop:
        out["enum"] = list(prop["enum"])
    if json_type == "string":
        formats = {"date-time": "date-time", "date": "date", "uuid": "uuid"}
        out["kind"] = formats.get(prop.get("format"), "string")
    elif json_type in ("integer", "number", "boolean"):
        out["kind"] = json_type
    elif json_type == "array":
        out["kind"] = "array"
        out["items"] = describe(prop.get("items", {}))
    elif json_type == "object":
        out["kind"] = "object"
        if isinstance(prop.get("additionalProperties"), dict):
            out["items"] = describe(prop["additionalProperties"])
    else:
        out["kind"] = "any"
    return out


def describe_text(described: dict[str, Any]) -> str:
    """A short text of a description, for the printed lines: 'integer or null'."""
    text = str(described["kind"])
    target = described["ref"] or (described["items"] or {}).get("ref")
    if target:
        text += "<" + target + ">"
    elif described["items"]:
        text += "<" + str(described["items"]["kind"]) + ">"
    if described["nullable"]:
        text += " or null"
    return text


def enum_of(doc: dict[str, Any], schema: str, key: str) -> list[Any] | None:
    """The allowed values of schema.key, or None when it is not an enumeration."""
    prop = schemas_of(doc).get(schema, {}).get("properties", {}).get(key)
    if prop is None:
        return None
    return describe(prop)["enum"]


def operations(doc: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    """Every operation of the document as (METHOD, path template, operation)."""
    out = []
    for template, item in doc.get("paths", {}).items():
        for method, operation in item.items():
            if isinstance(operation, dict) and "responses" in operation:
                out.append((method.upper(), template, operation))
    return out


def find_by_template(doc: dict[str, Any], method: str, wanted: str) -> list[str]:
    """The path templates that fit a path of the app such as '/api/v1/traffic/{}/history'.

    A '{}' part of the app's path fits only a '{name}' part of the template,
    so '/traffic/{}' never fits '/traffic/current'.
    """
    wanted_parts = wanted.split("/")
    hits = []
    for template, item in doc.get("paths", {}).items():
        if method.lower() not in item:
            continue
        parts = template.split("/")
        if len(parts) != len(wanted_parts):
            continue
        fits = True
        for theirs, ours in zip(parts, wanted_parts):
            if ours == "{}":
                fits = fits and theirs.startswith("{")
            else:
                fits = fits and theirs == ours
        if fits:
            hits.append(template)
    return hits


def find_by_path(doc: dict[str, Any], method: str, path: str) -> tuple[str, dict[str, Any]] | None:
    """The operation that answers a real request path such as '/api/v1/traffic/TUAS'.

    When two templates fit, the one with fewer '{...}' parts wins (the fixed
    path '/traffic/current' before '/traffic/{checkpoint_id}').
    """
    path = path.split("?")[0]
    best: tuple[int, str, dict[str, Any]] | None = None
    for template, item in doc.get("paths", {}).items():
        if method.lower() not in item:
            continue
        pattern = "^" + re.sub(r"\{[^}]+\}", "[^/]+", template) + "$"
        if re.match(pattern, path):
            score = template.count("{")
            if best is None or score < best[0]:
                best = (score, template, item[method.lower()])
    if best is None:
        return None
    return best[1], best[2]


def json_schema_of(response: dict[str, Any]) -> dict[str, Any] | None:
    """The JSON schema of one response entry; None when it declares no JSON body."""
    content = response.get("content")
    if not content:
        return None
    json_content = content.get("application/json")
    if json_content is None:
        return None
    return json_content.get("schema") or None


def success_schema_names(operation: dict[str, Any]) -> dict[str, str | None]:
    """status -> schema name for every 2xx answer of an operation.

    The name is None for an answer without a JSON body (204, or a file).
    """
    out: dict[str, str | None] = {}
    for status, response in operation.get("responses", {}).items():
        if not str(status).startswith("2"):
            continue
        schema = json_schema_of(response)
        out[str(status)] = ref_name(schema) if schema else None
    return out


def request_schema_name(operation: dict[str, Any]) -> str | None:
    """The name of the request body schema of an operation, or None."""
    body = operation.get("requestBody")
    if not body:
        return None
    schema = json_schema_of(body)
    return ref_name(schema) if schema else None


def query_names(operation: dict[str, Any]) -> set[str]:
    """The names of the query parameters of an operation."""
    return {p["name"] for p in operation.get("parameters", []) if p.get("in") == "query"}
