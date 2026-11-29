"""Check every API call of lib/services against the OpenAPI document.

Phase 10 field check (contract FC10-3). The Dart files are read as TEXT.
For each call through the one API client (getCached, getJson, postJson,
postJsonWithStatus, putJson, postNoContent) and each direct Dio call with a
quoted path:

  - the method and the path exist in the document;
  - the query keys are parameters of the operation;
  - an inline body map has only keys of the request schema and all of its
    required keys; a model body (`body: x.toJson()`) belongs to the request
    schema of the operation;
  - (a) the schema of the 2xx answer is the schema of the parser used there;
  - (b) a status the app decides on is listed in the document (STATUS_USED);
  - (c) the call sends the access token exactly when the operation asks for
    one (written exceptions: AUTH_NOTE).
"""

import re
from pathlib import Path
from typing import Any

from .compare import finding
from .dart_keys import line_of, matching, scan
from .openapi_doc import (
    API_PREFIX,
    find_by_template,
    query_names,
    request_schema_name,
    schemas_of,
    success_schema_names,
)

# The methods of lib/services/api_client.dart and the HTTP method each sends.
CLIENT_METHODS = {
    "getCached": "GET",
    "getJson": "GET",
    "postJson": "POST",
    "postJsonWithStatus": "POST",
    "putJson": "PUT",
    "postNoContent": "POST",
}
# A direct Dio call such as _refreshDio.post<Object?>('/auth/refresh', ...).
RAW_METHODS = {
    ".get<Object?>": "GET",
    ".post<Object?>": "POST",
    ".put<Object?>": "PUT",
    ".patch<Object?>": "PATCH",
    ".delete<Object?>": "DELETE",
}

CALL_RE = re.compile(
    r"(?<![\w.])(?:\w+\.)?(getCached|getJson|postJsonWithStatus|postJson|putJson|postNoContent)"
    r"(?:<[\w<>, ?]+>)?\(\s*'([^']+)'"
    r"|(\.(?:get|post|put|patch|delete)<Object\?>)\(\s*'([^']+)'"
)
# The same calls whatever their first argument is (a path in a variable).
ANY_CALL_RE = re.compile(
    r"\w\.(?:getCached|getJson|postJsonWithStatus|postJson|putJson|postNoContent)"
    r"(?:<[\w<>, ?]+>)?\("
    r"|\.(?:get|post|put|patch|delete)<Object\?>\("
)
INLINE_MAP = r"<String, Object\?>\{(.*?)\}"
QUERY_RE = re.compile(r"\bquery(?:Parameters)?:\s*(?:_withoutNulls\()?" + INLINE_MAP, re.S)
ANY_QUERY_RE = re.compile(r"\bquery(?:Parameters)?:")
BODY_MAP_RE = re.compile(r"\b(?:body|data):\s*" + INLINE_MAP, re.S)
BODY_MODEL_RE = re.compile(r"\b(?:body|data):\s*(\w+)\.(toJson|toUpdateJson)\(\)")
ANY_BODY_RE = re.compile(r"\b(?:body|data):")
KEY_RE = re.compile(r"'(\w+)'\s*:")
PARSE_ARG_RE = re.compile(r"\bparse:\s*(\w+)\.fromJson")
PARSE_ANSWER_RE = re.compile(r"\bparseAnswer\(\s*[\w.]+\s*,\s*(\w+)\.fromJson\s*,?\s*\)")
AUTH_ARG_RE = re.compile(r"\bauth:\s*AuthMode\.(\w+)")


def client_auth_defaults(api_client_file: Path) -> dict[str, str | None]:
    """The auth mode each client method uses when the call names none.

    Read from the method's own parameter list (`AuthMode auth = AuthMode.x`).
    A method without an `auth` parameter uses the one AuthMode it names in
    its body, or the default of the client method it calls. None means: the
    mode could not be read (the call must name it).
    """
    text = api_client_file.read_text(encoding="utf-8")
    _, masked = scan(text)
    found: dict[str, tuple[str, str]] = {}  # name -> (parameter list, body)
    for declared in re.finditer(r"\b(\w+)(?:<\w+>)?\(\s*String path\b", masked):
        open_at = masked.index("(", declared.start())
        close_at = matching(masked, open_at, "(", ")")
        body_open = masked.find("{", close_at)
        body = masked[body_open : matching(masked, body_open) + 1] if body_open != -1 else ""
        found[declared.group(1)] = (masked[open_at : close_at + 1], body)

    defaults: dict[str, str | None] = {}
    for name, (parameters, _) in found.items():
        default = re.search(r"AuthMode\s+auth\s*=\s*AuthMode\.(\w+)", parameters)
        if default:
            defaults[name] = default.group(1)
    for name, (parameters, body) in found.items():
        if name in defaults:
            continue
        if re.search(r"AuthMode\s+auth\b", parameters):
            defaults[name] = None  # `required AuthMode auth`: every call names it
            continue
        named = set(re.findall(r"AuthMode\.(\w+)", body))
        if len(named) == 1:
            defaults[name] = named.pop()
            continue
        defaults[name] = None
        for other, mode in list(defaults.items()):
            called = re.search(r"\b%s\(" % re.escape(other), body)
            if other != name and mode and called and not named:
                defaults[name] = mode
                break
    return defaults


def enum_paths(lib_dir: Path) -> list[str]:
    """The URL parts of the Dart enum AnalyticsKind ('daily', 'peak-hours', ...)."""
    path = lib_dir / "models" / "analytics_models.dart"
    if not path.is_file():
        return []
    found = re.search(r"enum AnalyticsKind \{(.*?);", path.read_text(encoding="utf-8"), re.S)
    return re.findall(r"\w+\('([^']+)',", found.group(1)) if found else []


def _variable_class(code: str, before: int, variable: str) -> str | None:
    """The declared type of a parameter: '(PlanRequest request)' -> 'PlanRequest'."""
    pattern = re.compile(r"\b([A-Z]\w*)\s+%s\s*[,)]" % re.escape(variable))
    last = None
    for found in pattern.finditer(code, 0, before):
        last = found.group(1)
    return last


def read_calls(lib_dir: Path) -> list[dict[str, Any]]:
    """Every call site of lib/services, as plain facts (nothing is judged here)."""
    calls: list[dict[str, Any]] = []
    for path in sorted((lib_dir / "services").glob("*.dart")):
        text = path.read_text(encoding="utf-8")
        code, masked = scan(text)
        found = [m for m in CALL_RE.finditer(code) if masked[m.start()] != " "]
        for index, match in enumerate(found):
            function = match.group(1) or match.group(3)
            raw_path = match.group(2) or match.group(4)
            if not raw_path.startswith("/"):
                continue
            open_at = code.index("(", match.start())
            close_at = matching(masked, open_at, "(", ")")
            call = code[open_at : close_at + 1]
            next_start = found[index + 1].start() if index + 1 < len(found) else len(code)
            after = code[close_at:next_start]

            query = QUERY_RE.search(call)
            body_map = BODY_MAP_RE.search(call)
            body_model = BODY_MODEL_RE.search(call)
            parser = PARSE_ARG_RE.search(call) or PARSE_ANSWER_RE.search(after)
            auth = AUTH_ARG_RE.search(call)
            calls.append(
                {
                    "file": path.name,
                    "line": line_of(text, match.start()),
                    "function": function,
                    "raw": function in RAW_METHODS,
                    "method": CLIENT_METHODS.get(function) or RAW_METHODS[function],
                    "path": raw_path,
                    "query_keys": KEY_RE.findall(query.group(1)) if query else [],
                    "query_followed": bool(query) or not ANY_QUERY_RE.search(call),
                    "body_keys": KEY_RE.findall(body_map.group(1)) if body_map else None,
                    "body_model": (
                        (
                            _variable_class(code, match.start(), body_model.group(1)),
                            body_model.group(2),
                        )
                        if body_model
                        else None
                    ),
                    "body_followed": bool(body_map or body_model) or not ANY_BODY_RE.search(call),
                    "parser": parser.group(1) if parser else None,
                    "auth": auth.group(1) if auth else None,
                }
            )
    return calls


def calls_not_followed(lib_dir: Path) -> list[str]:
    """Client calls of lib/services whose path is NOT a quoted text starting with '/'.

    Such a call (a path kept in a variable, for example) cannot be looked up
    in the document, so it is reported instead of being passed over. The
    client's own file is left out: its methods pass the path on.
    """
    out = []
    for path in sorted((lib_dir / "services").glob("*.dart")):
        if path.name == "api_client.dart":
            continue
        text = path.read_text(encoding="utf-8")
        code, masked = scan(text)
        followed = set()
        for match in CALL_RE.finditer(code):
            raw_path = match.group(2) or match.group(4)
            if masked[match.start()] != " " and raw_path.startswith("/"):
                followed.add(code.index("(", match.start()))
        for match in ANY_CALL_RE.finditer(masked):
            if match.end() - 1 not in followed:
                line = line_of(text, match.start())
                source = text.split("\n")[line - 1].strip()
                out.append(f"{path.name} line {line}: {source[:90]}")
    return out


def calls_outside_services(lib_dir: Path) -> list[str]:
    """Client calls with a quoted path in a Dart file that is NOT in lib/services."""
    out = []
    services = lib_dir / "services"
    for path in sorted(lib_dir.rglob("*.dart")):
        if services in path.parents:
            continue
        text = path.read_text(encoding="utf-8")
        code, masked = scan(text)
        for match in CALL_RE.finditer(code):
            raw_path = match.group(2) or match.group(4)
            if masked[match.start()] != " " and raw_path.startswith("/"):
                relative = path.relative_to(lib_dir).as_posix()
                out.append(f"{relative} line {line_of(text, match.start())}: {raw_path}")
    return out


def check_routes(
    doc: dict[str, Any], lib_dir: Path, models: dict[str, Any], pins: dict[str, Any]
) -> dict[str, Any]:
    """Judge every call site. Returns {"findings", "rows", "call_sites", "operations_called"}."""
    schemas = schemas_of(doc)
    classes = models["classes"]
    writers: dict[str, str] = pins.get("WRITERS", {})
    findings: list[dict[str, str]] = []
    rows: list[dict[str, Any]] = []
    operations_called: set[str] = set()

    query_note = {(e["key"], e["path"]): e for e in pins.get("QUERY_NOTE", [])}
    auth_note = {(e["method"], e["path"]): e for e in pins.get("AUTH_NOTE", [])}
    notes_used: set[tuple[str, str, str]] = set()

    defaults = client_auth_defaults(lib_dir / "services" / "api_client.dart")
    for name in defaults:
        if name not in CLIENT_METHODS:
            findings.append(
                finding(
                    "client_method_unknown",
                    "-",
                    name,
                    f"ApiClient.{name}(String path, ...)",
                    "-",
                    "teach CLIENT_METHODS in scripts/p10_fields/routes.py its HTTP method",
                )
            )
    for where in calls_outside_services(lib_dir):
        findings.append(
            finding("call_outside_services", "-", "-", where, "-", "only lib/services is checked")
        )

    for where in calls_not_followed(lib_dir):
        findings.append(
            finding(
                "call_not_followed",
                "-",
                "-",
                where,
                "-",
                "the path is not a quoted text starting with '/': the call cannot be looked up",
            )
        )

    analytics = enum_paths(lib_dir)
    calls = read_calls(lib_dir)
    for call in calls:
        method = call["method"]
        where = f"{call['file']} line {call['line']}: {call['function']}('{call['path']}')"
        readable = API_PREFIX + re.sub(r"\$\{[^}]*\}|\$\w+", "{}", call["path"])
        if call["path"].endswith("${kind.path}"):
            # The seven analytics routes: one fixed path per value of AnalyticsKind.
            wanted = [API_PREFIX + call["path"].replace("${kind.path}", part) for part in analytics]
        else:
            wanted = [readable]
        templates: list[str] = []
        for one in wanted:
            hits = find_by_template(doc, method, one)
            if len(hits) != 1:
                findings.append(
                    finding(
                        "route_missing",
                        "-",
                        f"{method} {one}",
                        where,
                        "no such operation" if not hits else f"{len(hits)} operations fit",
                    )
                )
            else:
                templates.append(hits[0])
        if not wanted:
            findings.append(
                finding(
                    "route_missing", "-", f"{method} {readable}", where, "no path could be read"
                )
            )
        if not call["query_followed"]:
            findings.append(
                finding("query_not_followed", "-", "query", where, "-", "not an inline map")
            )
        if not call["body_followed"]:
            findings.append(
                finding("body_not_followed", "-", "body", where, "-", "not an inline map or model")
            )

        if call["auth"]:
            effective = call["auth"]
        elif call["raw"]:
            effective = "none"  # a direct Dio call: no token is added
        else:
            effective = defaults.get(call["function"])

        for template in templates:
            operation = doc["paths"][template][method.lower()]
            operations_called.add(f"{method} {template}")
            label = f"{method} {template}"

            # ---- query keys ----
            allowed = query_names(operation)
            for key in call["query_keys"]:
                if key in allowed:
                    continue
                if (key, template) in query_note:
                    notes_used.add(("QUERY_NOTE", key, template))
                else:
                    findings.append(
                        finding("query_key", "-", key, where, f"not a parameter of {label}")
                    )

            # ---- request body ----
            body_schema = request_schema_name(operation)
            body_text = "-"
            if call["body_keys"] is not None:
                body_text = f"{body_schema}: inline keys {call['body_keys']}"
                if body_schema is None:
                    findings.append(
                        finding("body_keys", "-", "body", where, f"{label} takes no body")
                    )
                else:
                    props = schemas.get(body_schema, {}).get("properties", {})
                    required = schemas.get(body_schema, {}).get("required", [])
                    for key in call["body_keys"]:
                        if key not in props:
                            findings.append(
                                finding("body_keys", body_schema, key, where, "no such request key")
                            )
                    for key in required:
                        if key not in call["body_keys"]:
                            findings.append(
                                finding(
                                    "body_keys", body_schema, key, where, "required key not sent"
                                )
                            )
            elif call["body_model"] is not None:
                class_name, function = call["body_model"]
                writer = f"{class_name}.{function}"
                body_text = f"{body_schema}: {writer}()"
                if writers.get(writer) != body_schema:
                    findings.append(
                        finding(
                            "body_model",
                            str(body_schema),
                            "body",
                            f"{where} sends {writer}() (= {writers.get(writer)})",
                            f"{label} takes {body_schema}",
                        )
                    )
            elif body_schema and schemas.get(body_schema, {}).get("required"):
                findings.append(
                    finding(
                        "body_keys", body_schema, "body", where, "no body sent, keys are required"
                    )
                )

            # ---- (a) the parser belongs to the 2xx schema ----
            success = success_schema_names(operation)
            json_names = sorted({name for name in success.values() if name})
            parser = call["parser"]
            parser_schema = classes.get(parser, {}).get("schema_hint") if parser else None
            if parser is None:
                if json_names:
                    findings.append(
                        finding(
                            "parser_schema",
                            ", ".join(json_names),
                            "2xx body",
                            f"{where}: no parser found (parse: X.fromJson or parseAnswer)",
                            f"{label} answers {success}",
                        )
                    )
            elif json_names != [parser_schema]:
                findings.append(
                    finding(
                        "parser_schema",
                        ", ".join(json_names) or "(no JSON body)",
                        "2xx body",
                        f"{where} parses with {parser} (= {parser_schema})",
                        f"{label} answers {success}",
                    )
                )

            # ---- (c) the access token ----
            wants_token = bool(operation.get("security"))
            if (effective == "required") != wants_token:
                if (method, template) in auth_note:
                    notes_used.add(("AUTH_NOTE", method, template))
                else:
                    findings.append(
                        finding(
                            "auth_mode",
                            "-",
                            label,
                            f"{where}: auth mode {effective}",
                            "a token is required" if wants_token else "public: no token asked",
                            "not in AUTH_NOTE",
                        )
                    )

            rows.append(
                {
                    "file": call["file"],
                    "line": call["line"],
                    "call": f"{call['function']}('{call['path']}')",
                    "operation": label,
                    "query": call["query_keys"],
                    "body": body_text,
                    "answer": success,
                    "parser": f"{parser} (= {parser_schema})" if parser else "-",
                    "auth": f"app {effective}, API {'token' if wants_token else 'public'}",
                }
            )

    # ---- (b) a status the app decides on is listed in the document ----
    for entry in pins.get("STATUS_USED", []):
        label = f"{entry['method']} {entry['path']}"
        operation = doc.get("paths", {}).get(entry["path"], {}).get(entry["method"].lower())
        listed = operation is not None and str(entry["status"]) in operation.get("responses", {})
        if not listed:
            findings.append(
                finding(
                    "status_not_listed",
                    "-",
                    f"{label} {entry['status']}",
                    f"the app decides on status {entry['status']}: {entry['reason']}",
                    "the document does not list this status"
                    if operation is not None
                    else "no such operation",
                )
            )
        if label not in operations_called:
            findings.append(
                finding(
                    "exception_unused",
                    "-",
                    label,
                    "listed in STATUS_USED",
                    "no call site of lib/services uses this operation",
                    "remove the entry from pins.json",
                )
            )

    # ---- written exceptions that no longer apply ----
    for (key, path), entry in query_note.items():
        if ("QUERY_NOTE", key, path) not in notes_used:
            findings.append(
                finding(
                    "exception_unused",
                    "-",
                    f"{key} on {path}",
                    "listed in QUERY_NOTE",
                    "the difference it excuses was not found",
                    "remove the entry from pins.json",
                )
            )
    for (method, path), entry in auth_note.items():
        if ("AUTH_NOTE", method, path) not in notes_used:
            findings.append(
                finding(
                    "exception_unused",
                    "-",
                    f"{method} {path}",
                    "listed in AUTH_NOTE",
                    "the difference it excuses was not found",
                    "remove the entry from pins.json",
                )
            )

    return {
        "findings": findings,
        "rows": rows,
        "call_sites": len(calls),
        "operations_called": sorted(operations_called),
        "auth_defaults": defaults,
    }
