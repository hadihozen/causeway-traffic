"""Compare the lists of codes the app knows with the enumerations of the API.

Phase 10 field check (contract FC10-5 and FC10-11). The models keep every
enumerated value as text, so a new value never breaks parsing; what can go
wrong is a `switch` or a list of choices in the app that no longer equals
the API's list. This module reads those lists from the Dart text:

  consts   the `static const String x = '...';` values of a class of
           lib/models/api_codes.dart
  all      the `static const List<String> all = [...]` list of such a class
  switch   the string cases of the switch inside a named function
  list     a `const List<String> name = [...]` list
  paths    the URL parts of the enum AnalyticsKind

It also reads, as TEXT and without importing the backend, the error codes
and detail types the report screen switches on (FC10-11).
"""

import re
from pathlib import Path
from typing import Any

from .compare import finding
from .dart_keys import matching, scan
from .openapi_doc import API_PREFIX, describe, enum_of, schemas_of

LABELS = "core/labels.dart"
TEXTS = "core/texts.dart"
CODES = "models/api_codes.dart"
ONBOARDING = "features/onboarding/onboarding_screen.dart"
PLAN_VIEW = "features/planner/plan_answer_view.dart"

# (what it is, kind, Dart file under lib/, name, API schema, API key).
# For kind "switch" the name may be "function:variable" when the function
# holds more than one switch.
CHECKS: list[tuple[str, str, str, str, str, str]] = [
    ("api_codes Directions", "consts", CODES, "Directions", "DirectionTraffic", "direction"),
    (
        "api_codes CongestionLevels",
        "consts",
        CODES,
        "CongestionLevels",
        "DirectionTraffic",
        "congestion_level",
    ),
    (
        "api_codes ConfidenceLevels",
        "consts",
        CODES,
        "ConfidenceLevels",
        "HorizonPrediction",
        "confidence_level",
    ),
    (
        "api_codes DataSources",
        "consts",
        CODES,
        "DataSources",
        "TrafficCurrentResponse",
        "data_source",
    ),
    ("api_codes TrafficStatuses", "consts", CODES, "TrafficStatuses", "DirectionTraffic", "status"),
    (
        "api_codes PredictionStatuses",
        "consts",
        CODES,
        "PredictionStatuses",
        "DirectionPredictions",
        "status",
    ),
    ("api_codes PlanStatuses", "consts", CODES, "PlanStatuses", "PlanResponse", "status"),
    (
        "api_codes EstimateBases",
        "consts",
        CODES,
        "EstimateBases",
        "Recommendation",
        "estimate_basis",
    ),
    ("api_codes LevelRules", "consts", CODES, "LevelRules", "LevelRule", "rule"),
    ("labels levelLabel", "switch", LABELS, "levelLabel", "HorizonPrediction", "congestion_level"),
    (
        "labels confidenceLabel",
        "switch",
        LABELS,
        "confidenceLabel",
        "Recommendation",
        "confidence_level",
    ),
    ("labels directionLabel", "switch", LABELS, "directionLabel", "PlanResponse", "direction"),
    (
        "labels levelUnavailableText",
        "switch",
        LABELS,
        "levelUnavailableText",
        "DirectionTraffic",
        "level_unavailable_reason",
    ),
    (
        "labels levelUnavailableText (history)",
        "switch",
        LABELS,
        "levelUnavailableText",
        "HistoryBucket",
        "level_unavailable_reason",
    ),
    (
        "labels levelUnavailableText (paired)",
        "switch",
        LABELS,
        "levelUnavailableText",
        "PairedEstimate",
        "level_unavailable_reason",
    ),
    (
        "labels trafficStatusText",
        "switch",
        LABELS,
        "trafficStatusText",
        "DirectionTraffic",
        "status",
    ),
    (
        "labels historyStatusText",
        "switch",
        LABELS,
        "historyStatusText",
        "DirectionHistory",
        "status",
    ),
    ("labels planReasonText", "switch", LABELS, "planReasonText", "PlanOption", "reason"),
    ("labels dayTypeLabel", "switch", LABELS, "dayTypeLabel", "PlanOption", "day_type"),
    ("labels trendLabel", "switch", LABELS, "trendLabel", "HorizonPrediction", "trend"),
    ("labels methodLabel", "switch", LABELS, "methodLabel", "HorizonPrediction", "method"),
    ("labels methodLabel (plan)", "switch", LABELS, "methodLabel", "PlanOption", "method"),
    (
        "labels commuterTypeLabel",
        "switch",
        LABELS,
        "commuterTypeLabel",
        "PreferencesResponse",
        "commuter_type",
    ),
    (
        "labels travelPeriodLabel",
        "switch",
        LABELS,
        "travelPeriodLabel",
        "PreferencesResponse",
        "usual_travel_period",
    ),
    (
        "labels analyticsStatusText",
        "switch",
        LABELS,
        "analyticsStatusText",
        "PairAnalytics",
        "status",
    ),
    (
        "labels analyticsFigureLabel (kind)",
        "switch",
        LABELS,
        "analyticsFigureLabel:kind",
        "AnalyticsResponse",
        "kind",
    ),
    (
        "labels peakMeasureLabel",
        "switch",
        LABELS,
        "peakMeasureLabel",
        "PairAnalytics",
        "peak_measure",
    ),
    (
        "texts wait()",
        "switch",
        TEXTS,
        "wait:unavailableReason",
        "HorizonPrediction",
        "wait_unavailable_reason",
    ),
    (
        "texts saving()",
        "switch",
        TEXTS,
        "saving:unavailableReason",
        "PlanResponse",
        "wait_saving_unavailable_reason",
    ),
    (
        "theme levelColor",
        "switch",
        "core/theme.dart",
        "levelColor",
        "DirectionTraffic",
        "congestion_level",
    ),
    ("planner _rankedByText", "switch", PLAN_VIEW, "_rankedByText", "PlanResponse", "ranked_by"),
    (
        "onboarding _commuterTypes",
        "list",
        ONBOARDING,
        "_commuterTypes",
        "PreferencesUpdate",
        "commuter_type",
    ),
    (
        "onboarding _travelPeriods",
        "list",
        ONBOARDING,
        "_travelPeriods",
        "PreferencesUpdate",
        "usual_travel_period",
    ),
    (
        "Directions.all (usual_direction)",
        "all",
        CODES,
        "Directions",
        "PreferencesUpdate",
        "usual_direction",
    ),
    ("Directions.all (plan request)", "all", CODES, "Directions", "PlanRequest", "direction"),
    ("AnalyticsKind paths", "paths", "models/analytics_models.dart", "AnalyticsKind", "-", "-"),
    # Phase 10: the report screen.
    ("TravelModes.all", "all", CODES, "TravelModes", "ObservationCreate", "travel_mode"),
    (
        "labels travelModeLabel",
        "switch",
        LABELS,
        "travelModeLabel",
        "ObservationResponse",
        "travel_mode",
    ),
    (
        "api_codes ReportStatuses",
        "consts",
        CODES,
        "ReportStatuses",
        "ObservationResponse",
        "quality_status",
    ),
    ("api_codes Roles", "consts", CODES, "Roles", "UserResponse", "role"),
]

KEYWORDS_BEFORE_A_CALL = {"return", "await", "throw", "else", "case", "yield", "new", "const"}
LITERAL_RE = re.compile(r"'([^']*)'")
CONST_REF_RE = re.compile(r"\b([A-Z]\w*)\.(\w+)\b")


class ListNotFound(Exception):
    """A list of codes could not be read from the Dart text."""


def _read(lib_dir: Path, relative: str) -> tuple[str, str]:
    path = lib_dir / relative
    if not path.is_file():
        raise ListNotFound(f"no file lib/{relative}")
    return scan(path.read_text(encoding="utf-8"))


def class_consts(lib_dir: Path, relative: str, class_name: str) -> dict[str, str]:
    """name -> value of every `static const String name = 'value';` of a class."""
    code, masked = _read(lib_dir, relative)
    found = re.search(r"\bclass %s\b[^{;]*\{" % re.escape(class_name), masked)
    if found is None:
        raise ListNotFound(f"no class {class_name} in lib/{relative}")
    body = code[found.end() - 1 : matching(masked, found.end() - 1) + 1]
    return dict(re.findall(r"static const String (\w+)\s*=\s*'([^']*)';", body))


def class_all(lib_dir: Path, relative: str, class_name: str) -> list[str]:
    """The values of `static const List<String> all = [...]` of a class."""
    consts = class_consts(lib_dir, relative, class_name)
    code, masked = _read(lib_dir, relative)
    found = re.search(r"\bclass %s\b[^{;]*\{" % re.escape(class_name), masked)
    body = code[found.end() - 1 : matching(masked, found.end() - 1) + 1]
    listed = re.search(r"static const List<String> all\s*=\s*\[(.*?)\];", body, re.S)
    if listed is None:
        raise ListNotFound(f"class {class_name} has no list 'all'")
    values = []
    for item in listed.group(1).split(","):
        item = item.strip()
        if not item:
            continue
        literal = LITERAL_RE.fullmatch(item)
        if literal:
            values.append(literal.group(1))
        elif item in consts:
            values.append(consts[item])
        else:
            raise ListNotFound(f"{class_name}.all holds '{item}', which is no constant of it")
    return values


def const_list(lib_dir: Path, relative: str, name: str) -> list[str]:
    """The string values of `name = [...]`."""
    code, _ = _read(lib_dir, relative)
    found = re.search(r"\b%s\s*=\s*\[(.*?)\];" % re.escape(name), code, re.S)
    if found is None:
        raise ListNotFound(f"no list {name} in lib/{relative}")
    return LITERAL_RE.findall(found.group(1))


def switch_cases(lib_dir: Path, relative: str, name: str) -> list[str]:
    """The string cases of the switch inside a function ("function" or "function:variable").

    Understood: `case 'x':`, `case Codes.x:` (looked up in api_codes.dart)
    and the arms `'x' => ...` of a switch expression. Cases of a switch
    nested inside are not counted.
    """
    function, _, variable = name.partition(":")
    code, masked = _read(lib_dir, relative)
    start = None
    for declared in re.finditer(r"\b(\w+)[>?\]]*\s+%s\(" % re.escape(function), masked):
        if declared.group(1) not in KEYWORDS_BEFORE_A_CALL:
            start = declared.end() - 1
            break
    if start is None:
        raise ListNotFound(f"no function {function} in lib/{relative}")
    after_parameters = matching(masked, start, "(", ")") + 1
    # The body: `{ ... }` or `=> ... ;`
    rest = masked[after_parameters:]
    arrow = re.match(r"\s*(?:async\s*)?=>", rest)
    if arrow:
        end = after_parameters + arrow.end()
        depth = 0
        while end < len(masked):
            if masked[end] in "{([":
                depth += 1
            elif masked[end] in "})]":
                depth -= 1
            elif masked[end] == ";" and depth == 0:
                break
            end += 1
        body_start = after_parameters
    else:
        body_start = masked.index("{", after_parameters)
        end = matching(masked, body_start)
    wanted = r"switch\s*\(\s*%s\s*\)" % (re.escape(variable) if variable else r"[^)]*")
    switch = re.search(wanted, masked[body_start : end + 1])
    if switch is None:
        raise ListNotFound(f"no switch in {function} (lib/{relative})")
    open_at = masked.index("{", body_start + switch.end())
    close_at = matching(masked, open_at)
    # Keep only the text of this switch itself (drop nested brackets).
    own_code: list[str] = []
    own_masked: list[str] = []
    depth = 0
    for at in range(open_at + 1, close_at):
        if masked[at] == "{":
            depth += 1
        elif masked[at] == "}":
            depth -= 1
        elif depth == 0:
            own_code.append(code[at])
            own_masked.append(masked[at])
    code_text, masked_text = "".join(own_code), "".join(own_masked)
    # The patterns are found in the masked text (a word inside a string is
    # never taken for code) and then read from the real text.
    spans = [m.span(1) for m in re.finditer(r"\bcase\s+([^:]+?)\s*:", masked_text)]
    spans += [m.span(1) for m in re.finditer(r"(?:^|,)\s*([^=,;]+?)\s*=>", masked_text)]
    patterns = [code_text[begin:stop] for begin, stop in spans]
    all_consts: dict[str, dict[str, str]] = {}
    values: list[str] = []
    for pattern in patterns:
        literals = LITERAL_RE.findall(pattern)
        values.extend(literals)
        for class_name, const_name in CONST_REF_RE.findall(LITERAL_RE.sub("", pattern)):
            if class_name not in all_consts:
                all_consts[class_name] = class_consts(lib_dir, CODES, class_name)
            if const_name not in all_consts[class_name]:
                raise ListNotFound(f"{class_name}.{const_name} is no constant of api_codes.dart")
            values.append(all_consts[class_name][const_name])
    return values


def analytics_paths(lib_dir: Path) -> list[str]:
    """The URL parts of the enum AnalyticsKind."""
    code, _ = _read(lib_dir, "models/analytics_models.dart")
    found = re.search(r"enum AnalyticsKind \{(.*?);", code, re.S)
    if found is None:
        raise ListNotFound("no enum AnalyticsKind")
    return re.findall(r"\w+\('([^']+)',", found.group(1))


def dart_values(lib_dir: Path, kind: str, relative: str, name: str) -> list[str]:
    """The values of one list of codes of the app."""
    if kind == "consts":
        values = list(class_consts(lib_dir, relative, name).values())
        if not values:
            raise ListNotFound(f"class {name} has no string constant")
        return values
    if kind == "all":
        return class_all(lib_dir, relative, name)
    if kind == "list":
        return const_list(lib_dir, relative, name)
    if kind == "switch":
        return switch_cases(lib_dir, relative, name)
    if kind == "paths":
        return analytics_paths(lib_dir)
    raise ValueError(kind)


def check_code_lists(doc: dict[str, Any], lib_dir: Path, pins: dict[str, Any]) -> dict[str, Any]:
    """Compare every list of CHECKS, and the PARTIAL_LIST entries of pins.json."""
    findings: list[dict[str, str]] = []
    rows: list[dict[str, Any]] = []

    def compare(what: str, kind: str, relative: str, name: str, schema: str, key: str) -> None:
        if kind == "paths":
            api_values = sorted(
                path.rsplit("/", 1)[1]
                for path in doc.get("paths", {})
                if path.startswith(API_PREFIX + "/analytics/")
            )
            api_name = "the /analytics/... paths"
        else:
            api_values = enum_of(doc, schema, key)
            api_name = f"{schema}.{key}"
        try:
            app_values = dart_values(lib_dir, kind, relative, name)
        except ListNotFound as problem:
            findings.append(
                finding("code_list_missing", schema, key, f"{what}: {problem}", str(api_values))
            )
            rows.append({"what": what, "api": api_name, "verdict": "NOT FOUND IN THE APP"})
            return
        if api_values is None:
            findings.append(
                finding("code_list", schema, key, f"{what}: {app_values}", "not an enumeration")
            )
            rows.append({"what": what, "api": api_name, "verdict": "NO ENUM IN THE API"})
            return
        only_app = [value for value in app_values if value not in api_values]
        only_api = [value for value in api_values if value not in app_values]
        same = not only_app and not only_api
        rows.append(
            {
                "what": what,
                "api": api_name,
                "app_values": len(app_values),
                "api_values": len(api_values),
                "verdict": "same" if same else "DIFFERENT",
            }
        )
        if not same:
            findings.append(
                finding(
                    "code_list",
                    schema,
                    key,
                    f"{what}: only in the app {only_app}",
                    f"only in the API {only_api}",
                )
            )

    for what, kind, relative, name, schema, key in CHECKS:
        compare(what, kind, relative, name, schema, key)

    # A list that names fewer values than the API ON PURPOSE (written exception).
    partial_rows: list[dict[str, Any]] = []
    for entry in pins.get("PARTIAL_LIST", []):
        what = entry["what"]
        schema, key = entry["schema"], entry["key"]
        api_values = enum_of(doc, schema, key) or []
        try:
            app_values = dart_values(lib_dir, entry["kind"], entry["file"], entry["name"])
        except ListNotFound as problem:
            findings.append(
                finding("code_list_missing", schema, key, f"{what}: {problem}", str(api_values))
            )
            continue
        only_app = [value for value in app_values if value not in api_values]
        only_api = [value for value in api_values if value not in app_values]
        expected = list(entry["missing_on_purpose"])
        partial_rows.append({"what": what, "api": f"{schema}.{key}", "left_out": only_api})
        if only_app or sorted(only_api) != sorted(expected):
            kind_of_finding = "exception_unused" if not only_app and not only_api else "code_list"
            findings.append(
                finding(
                    kind_of_finding,
                    schema,
                    key,
                    f"{what}: only in the app {only_app}; PARTIAL_LIST allows leaving out "
                    f"{expected}",
                    f"only in the API {only_api}",
                )
            )

    return {
        "findings": findings,
        "rows": rows,
        "partial_rows": partial_rows,
        "code_lists": len(CHECKS),
    }


def _all_dart_text(lib_dir: Path) -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(lib_dir.rglob("*.dart")))


def check_backend_names(
    doc: dict[str, Any], backend_dir: Path, lib_dir: Path, pins: dict[str, Any]
) -> dict[str, Any]:
    """FC10-11: what the report screen switches on still exists in the backend.

    Read as TEXT (the backend is not imported here):
      - the error codes are `code = "..."` lines of backend/app/core/errors.py
      - the detail types are keys of _MESSAGES in backend/app/services/observations.py
      - the limits are in the request schema of the document
    Each name must also still be used by the app (a quoted string under lib/).
    """
    findings: list[dict[str, str]] = []
    used = pins.get("ERROR_CODES_USED", {})
    app_text = _all_dart_text(lib_dir)

    def in_app(name: str) -> bool:
        return f"'{name}'" in app_text

    errors_file = backend_dir / "app" / "core" / "errors.py"
    errors_text = errors_file.read_text(encoding="utf-8") if errors_file.is_file() else ""
    backend_codes = set(re.findall(r'^\s*code\s*=\s*"(\w+)"', errors_text, re.M))
    for code in used.get("codes", []):
        if code not in backend_codes:
            findings.append(
                finding(
                    "error_code",
                    "-",
                    code,
                    "the report screen switches on this error code",
                    'no line code = "%s" in backend/app/core/errors.py' % code,
                )
            )
        if not in_app(code):
            findings.append(
                finding(
                    "exception_unused",
                    "-",
                    code,
                    "listed in ERROR_CODES_USED, but no Dart file under lib/ names it",
                    "-",
                    "remove the entry from pins.json",
                )
            )

    service_file = backend_dir / "app" / "services" / "observations.py"
    service_text = service_file.read_text(encoding="utf-8") if service_file.is_file() else ""
    messages = re.search(r"^_MESSAGES\b[^=]*=\s*\{(.*?)^\}", service_text, re.S | re.M)
    detail_types = (
        set(re.findall(r'^\s*"(\w+)"\s*:', messages.group(1), re.M)) if messages else set()
    )
    for detail_type in used.get("detail_types", []):
        if detail_type not in detail_types:
            findings.append(
                finding(
                    "error_code",
                    "-",
                    detail_type,
                    "the report screen switches on this detail type",
                    "no such key in _MESSAGES of backend/app/services/observations.py",
                )
            )
        if not in_app(detail_type):
            findings.append(
                finding(
                    "exception_unused",
                    "-",
                    detail_type,
                    "listed in ERROR_CODES_USED, but no Dart file under lib/ names it",
                    "-",
                    "remove the entry from pins.json",
                )
            )

    for limit in used.get("limits", []):
        schema, key = limit["schema"], limit["key"]
        prop = schemas_of(doc).get(schema, {}).get("properties", {}).get(key, {})
        numbers = [v for v in prop.get("anyOf", [prop]) if v.get("type") in ("number", "integer")]
        found_text = (
            ", ".join(f"minimum {v.get('minimum')} maximum {v.get('maximum')}" for v in numbers)
            or f"no number: {describe(prop)['kind']}"
        )
        fits = any(
            v.get("minimum") == limit["minimum"] and v.get("maximum") == limit["maximum"]
            for v in numbers
        )
        if not fits:
            findings.append(
                finding(
                    "limit",
                    schema,
                    key,
                    f"the app checks {limit['minimum']} to {limit['maximum']} before sending",
                    found_text,
                )
            )
    return {"findings": findings}
