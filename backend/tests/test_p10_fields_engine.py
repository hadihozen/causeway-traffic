"""Phase 10 field check: the engine and its fault injections (T10F-01 to T10F-19, T10F-22).

The field check (scripts/p10_field_check.py, package scripts/p10_fields)
compares the API schemas with the Flutter models. A check that never fails
proves nothing, so most tests here INJECT A FAULT and expect the check to
report it:

- T10F-01, T10F-02: MADE-UP Dart snippets and a MADE-UP small document.
- T10F-03 to T10F-18 and T10F-22: one MADE-UP change to a COPY of the real
  OpenAPI document or of the real Dart files in tmp_path (contract 4.4).
  The project files are only read.
- T10F-19: the written exceptions of pins.json.

Database-free and network-free. Run from the project root (PowerShell):

    $env:TEST_DATABASE_URL = "postgresql+psycopg://x:closedport-placeholder@127.0.0.1:59999/causeway_traffic_test"
    .\\.venv\\Scripts\\python.exe -m pytest backend\\tests\\test_p10_fields_engine.py `
        -m "not db" -p no:cacheprovider

Nothing here is a result about traffic or about a model: every fault is
made up to prove that the check can fail.
"""

import copy
import json
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
APP_DIR: Path = PROJECT_ROOT / "frontend" / "flutter_app"
BACKEND_DIR: Path = PROJECT_ROOT / "backend"
SCRIPTS_DIR: Path = PROJECT_ROOT / "scripts"

# The package lives under scripts\, which is not an installed package.
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import p10_fields  # noqa: E402
from p10_fields import code_lists, compare, dart_keys, openapi_doc, routes  # noqa: E402

Finding = dict[str, str]
SCHEMA_REF = "#/components/schemas/"


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
@pytest.fixture(scope="module")
def real_doc() -> dict[str, Any]:
    """The OpenAPI document of the real backend code, built without a database."""
    return openapi_doc.build_document()


@pytest.fixture()
def pins() -> dict[str, Any]:
    """A fresh copy of the real pins.json."""
    return p10_fields.load_pins()


@pytest.fixture(scope="module")
def baseline(real_doc: dict[str, Any]) -> dict[str, Any]:
    """The check on the real tree, with no fault."""
    return p10_fields.run_check(real_doc, APP_DIR, BACKEND_DIR, p10_fields.load_pins())


def as_key(item: Finding) -> tuple[str, ...]:
    return (item["class"], item["schema"], item["key"], item["app"], item["api"])


def new_findings(result: dict[str, Any], baseline: dict[str, Any]) -> list[Finding]:
    """The findings a fault added to those of the real tree."""
    before = {as_key(item) for item in baseline["findings"]}
    return [item for item in result["findings"] if as_key(item) not in before]


def has(
    findings: list[Finding], kind: str, schema: str | None = None, key: str | None = None
) -> bool:
    """True when a finding of this class (and schema, and key) is in the list."""
    return any(
        item["class"] == kind
        and (schema is None or item["schema"] == schema)
        and (key is None or item["key"] == key)
        for item in findings
    )


def faulty_doc(
    real_doc: dict[str, Any], tmp_path: Path, mutate: Callable[[dict[str, Any]], None]
) -> dict[str, Any]:
    """A MADE-UP faulty COPY of the document, written to tmp_path and read back."""
    changed = copy.deepcopy(real_doc)
    mutate(changed)
    path = tmp_path / "openapi_madeup_fault.json"
    path.write_text(json.dumps(changed), encoding="ascii")
    return openapi_doc.load_document(path)


def schemas(doc: dict[str, Any]) -> dict[str, Any]:
    return doc["components"]["schemas"]


def run_with_doc_fault(
    real_doc: dict[str, Any],
    baseline: dict[str, Any],
    tmp_path: Path,
    pins: dict[str, Any],
    mutate: Callable[[dict[str, Any]], None],
) -> list[Finding]:
    """Run the whole check on the real app with a faulty document copy."""
    doc = faulty_doc(real_doc, tmp_path, mutate)
    result = p10_fields.run_check(doc, APP_DIR, BACKEND_DIR, pins)
    # Rule (contract FC10-1): a finding means exit code 1.
    assert p10_fields.exit_code(result) == 1
    return new_findings(result, baseline)


def app_copy(tmp_path: Path) -> Path:
    """A COPY of the app's lib folder in tmp_path (the samples stay where they are)."""
    target = tmp_path / "app"
    shutil.copytree(APP_DIR / "lib", target / "lib")
    return target


def edit_copy(app: Path, relative: str, old: str, new: str) -> None:
    """One MADE-UP edit of a copied Dart file. Fails when the text to change is not there."""
    path = app / "lib" / relative
    text = path.read_text(encoding="utf-8")
    assert text.count(old) >= 1, f"the text to change is not in lib/{relative}: {old}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def run_with_dart_fault(
    real_doc: dict[str, Any], baseline: dict[str, Any], app: Path, pins: dict[str, Any]
) -> list[Finding]:
    """Run the whole check on a faulty app copy with the real document and real samples."""
    sample_dirs = [APP_DIR / folder for folder in p10_fields.SAMPLE_FOLDERS]
    result = p10_fields.run_check(real_doc, app, BACKEND_DIR, pins, sample_dirs=sample_dirs)
    assert p10_fields.exit_code(result) == 1
    return new_findings(result, baseline)


# ---------------------------------------------------------------------
# The real tree, before any fault
# ---------------------------------------------------------------------
def test_the_real_tree_has_no_finding_before_a_fault_is_injected(baseline: dict[str, Any]) -> None:
    """The fault tests below start from a clean check: each failure is the fault's alone."""
    lines = [p10_fields.finding_line(item) for item in baseline["findings"]]
    assert lines == []
    assert p10_fields.exit_code(baseline) == 0


# ---------------------------------------------------------------------
# T10F-01 the extractor on MADE-UP Dart snippets
# ---------------------------------------------------------------------
MADEUP_MODEL = """\
// A MADE-UP model file for the extractor test. The word json in this
// comment and in the string below is not a read.
import 'package:madeup/core/json_read.dart';

/// MadeUpThing (17 keys).
///
/// More words that do not matter.
class Thing {
  const Thing();

  factory Thing.fromJson(Map<String, dynamic> json) => Thing(
    a: readString(json, 'a'),
    b: readStringOrNull(json, 'b') ?? 'json default',
    c: readInt(json, 'c'),
    d: readIntOrNull(json, 'd'),
    e: readDouble(json, 'e'),
    f: readDoubleOrNull(
      json,
      'f',
    ),
    g: readBool(json, 'g'),
    h: readBoolOrNull(json, 'h'),
    i: readUtc(json, 'i'),
    j: readUtcOrNull(json, 'j'),
    k: Child.fromJson(readMap(json, 'k')),
    l: _mapOrNull(json, 'l', Child.fromJson),
    m: readList(json, 'm', Child.fromJson),
    n: readStringList(json, 'n'),
    o: readIntListOrNull(json, 'o'),
    p: readIntMap(json, 'p'),
    q: _mapOrNull(
      json,
      'q',
      Child.fromJson,
    ),
  );

  Map<String, Object?> toJson() => {
    'a': a,
    'nested': {'inner': 1},
  };

  Map<String, Object?> toUpdateJson() => {'b': b, 'c': c};
}

/// MadeUpChild: a nested object.
class Child {
  factory Child.fromJson(Map<String, dynamic> json) =>
      Child(x: readInt(json, 'x'));
}

/// Not a model: no fromJson and no toJson.
abstract final class Codes {
  static const String one = 'one';
}

T? _mapOrNull<T>(
  Map<String, dynamic> json,
  String key,
  T Function(Map<String, dynamic>) parse,
) {
  final value = readMapOrNull(json, key);
  return value == null ? null : parse(value);
}
"""


def write_models(tmp_path: Path, text: str) -> Path:
    folder = tmp_path / "lib" / "models"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "madeup_models.dart").write_text(text, encoding="utf-8", newline="\n")
    return folder


def test_t10f_01_extractor_reads_every_reader_and_writer_of_the_project_style(
    tmp_path: Path,
) -> None:
    """T10F-01 (FC10-4, FC10-6): readers, defaults, nested models, writers, the /// link."""
    models = dart_keys.read_models(write_models(tmp_path, MADEUP_MODEL))
    thing = models["classes"]["Thing"]
    # Rule (contract FC10-4): the class is linked by the first word of its /// comment.
    assert thing["schema_hint"] == "MadeUpThing"
    assert models["classes"]["Child"]["schema_hint"] == "MadeUpChild"
    # Rule (contract FC10-4): each read...(json, 'key') with its reader, also over several lines.
    assert [(read["key"], read["reader"]) for read in thing["reads"]] == [
        ("a", "readString"),
        ("b", "readStringOrNull"),
        ("c", "readInt"),
        ("d", "readIntOrNull"),
        ("e", "readDouble"),
        ("f", "readDoubleOrNull"),
        ("g", "readBool"),
        ("h", "readBoolOrNull"),
        ("i", "readUtc"),
        ("j", "readUtcOrNull"),
        ("k", "readMap"),
        ("l", "_mapOrNull"),
        ("m", "readList"),
        ("n", "readStringList"),
        ("o", "readIntListOrNull"),
        ("p", "readIntMap"),
        ("q", "_mapOrNull"),
    ]
    children = {read["key"]: read["child"] for read in thing["reads"] if read["child"]}
    assert children == {"k": "Child", "l": "Child", "m": "Child", "q": "Child"}
    defaults = {read["key"]: read["default"] for read in thing["reads"] if read["default"]}
    assert defaults == {"b": "?? 'json default'"}
    # Rule (contract FC10-4): the keys of toJson and toUpdateJson; a nested map's keys are not keys.
    assert thing["writes"] == {"toJson": ["a", "nested"], "toUpdateJson": ["b", "c"]}
    # Rule (contract FC10-6): nothing unparsed; the class without fromJson is no model.
    assert models["problems"] == []
    assert sorted(models["classes"]) == ["Child", "Thing"]
    assert dart_keys.totals(models) == {
        "model_classes": 2,
        "keys_read": 18,
        "keys_written": 4,
        "unparsed_reads": 0,
    }


def test_t10f_01_every_reader_of_the_real_json_read_file_is_known_to_the_comparison() -> None:
    """T10F-01: a reader added to json_read.dart must be taught to the check."""
    names = dart_keys.reader_functions(APP_DIR / "lib" / "core" / "json_read.dart")
    assert len(names) >= 16
    assert [name for name in names if name not in compare.READERS] == []


UNPARSED_SNIPPETS: dict[str, str] = {
    "index read": """\
/// MadeUpThing (1 keys).
class Thing {
  factory Thing.fromJson(Map<String, dynamic> json) => Thing(a: json['a'] as String);
}
""",
    "containsKey": """\
/// MadeUpThing (1 keys).
class Thing {
  factory Thing.fromJson(Map<String, dynamic> json) =>
      Thing(a: json.containsKey('a') ? 'yes' : 'no');
}
""",
    "json passed on": """\
/// MadeUpThing (1 keys).
class Thing {
  factory Thing.fromJson(Map<String, dynamic> json) => Thing(a: helper(json));
}
""",
    "key in a variable": """\
/// MadeUpThing (1 keys).
class Thing {
  factory Thing.fromJson(Map<String, dynamic> json) => Thing(a: readString(json, key));
}
""",
    "read inside a lambda": """\
/// MadeUpThing (1 keys).
class Thing {
  factory Thing.fromJson(Map<String, dynamic> json) =>
      Thing(a: readList(json, 'a', (m) => Child(x: m['x'] as int)));
}
""",
    "other parameter name": """\
/// MadeUpThing (1 keys).
class Thing {
  factory Thing.fromJson(Map<String, dynamic> j) => Thing(a: readString(j, 'a'));
}
""",
    "writer in block form": """\
/// MadeUpThing (1 keys).
class Thing {
  Map<String, Object?> toJson() {
    return {'a': a};
  }
}
""",
    "writer with if": """\
/// MadeUpThing (1 keys).
class Thing {
  Map<String, Object?> toJson() => {'a': a, if (b != null) 'b': b};
}
""",
    "json outside a class": """\
/// MadeUpThing (1 keys).
class Thing {
  factory Thing.fromJson(Map<String, dynamic> json) => Thing(a: readString(json, 'a'));
}

String peek(Map<String, dynamic> json) => json['a'] as String;
""",
}


@pytest.mark.parametrize("name", sorted(UNPARSED_SNIPPETS))
def test_t10f_01_a_read_in_another_style_is_counted_as_unparsed(tmp_path: Path, name: str) -> None:
    """T10F-01 (FC10-6): every use of json outside the one style is an unparsed read."""
    models = dart_keys.read_models(write_models(tmp_path, UNPARSED_SNIPPETS[name]))
    # Rule (contract FC10-6): the count is not 0, so the check fails.
    assert dart_keys.totals(models)["unparsed_reads"] >= 1
    assert all(problem["file"] == "madeup_models.dart" for problem in models["problems"])


def test_t10f_01_a_call_through_post_json_with_status_is_seen_as_a_post(tmp_path: Path) -> None:
    """T10F-01 (FC10-3): the extractor knows postJsonWithStatus and a model body."""
    services = tmp_path / "lib" / "services"
    services.mkdir(parents=True)
    (services / "madeup_api.dart").write_text(
        """\
class MadeUpApi {
  Future<SentThing> send(ThingRequest request) async {
    final answer = await _client.postJsonWithStatus(
      '/things',
      body: request.toJson(),
      auth: AuthMode.required,
    );
    final body = answer.body;
    return parseAnswer(body, Thing.fromJson);
  }
}
""",
        encoding="utf-8",
        newline="\n",
    )
    calls = routes.read_calls(tmp_path / "lib")
    assert len(calls) == 1
    call = calls[0]
    assert (call["function"], call["method"], call["path"]) == (
        "postJsonWithStatus",
        "POST",
        "/things",
    )
    assert call["body_model"] == ("ThingRequest", "toJson")
    assert call["parser"] == "Thing"
    assert call["auth"] == "required"
    assert routes.calls_not_followed(tmp_path / "lib") == []


def test_t10f_01_a_call_whose_path_is_not_a_quoted_text_is_reported(tmp_path: Path) -> None:
    """T10F-01 (FC10-3, honest extraction): a path in a variable is not passed over."""
    services = tmp_path / "lib" / "services"
    services.mkdir(parents=True)
    (services / "madeup_api.dart").write_text(
        """\
class MadeUpApi {
  Future<Thing> one(String path) async {
    final body = await _client.getJson(path);
    return parseAnswer(body, Thing.fromJson);
  }

  Future<void> raw() => _dio.post<Object?>(_refreshPath, data: null);

  Future<Thing> relative() async {
    final body = await _client.getJson('things');
    return parseAnswer(body, Thing.fromJson);
  }
}
""",
        encoding="utf-8",
        newline="\n",
    )
    assert routes.read_calls(tmp_path / "lib") == []
    not_followed = routes.calls_not_followed(tmp_path / "lib")
    assert len(not_followed) == 3
    assert not_followed[0].startswith("madeup_api.dart line 3:")


# ---------------------------------------------------------------------
# T10F-02 the comparison on a MADE-UP document and a MADE-UP small app
# ---------------------------------------------------------------------
def json_body(schema: str) -> dict[str, Any]:
    return {"content": {"application/json": {"schema": {"$ref": SCHEMA_REF + schema}}}}


def madeup_doc() -> dict[str, Any]:
    """A MADE-UP document with two operations and three schemas."""
    return {
        "paths": {
            "/api/v1/things": {"get": {"responses": {"200": json_body("ThingResponse")}}},
            "/api/v1/things/{thing_id}": {
                "put": {
                    "security": [{"AccessToken": []}],
                    "requestBody": json_body("ThingUpdate"),
                    "responses": {"200": json_body("ThingResponse")},
                }
            },
        },
        "components": {
            "schemas": {
                "ThingResponse": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "name": {"type": "string"},
                        "note": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                        "made_at": {"type": "string", "format": "date-time"},
                        "child": {"$ref": SCHEMA_REF + "ChildResponse"},
                    },
                    "required": ["id", "name", "note", "made_at", "child"],
                },
                "ChildResponse": {
                    "type": "object",
                    "properties": {"x": {"type": "integer"}},
                    "required": ["x"],
                },
                "ThingUpdate": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "note": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    },
                    "required": ["name"],
                    "additionalProperties": False,
                },
            }
        },
    }


MADEUP_THING_MODEL = """\
/// ThingResponse (5 keys).
class Thing {
  factory Thing.fromJson(Map<String, dynamic> json) => Thing(
    id: readInt(json, 'id'),
    name: readString(json, 'name'),
    note: readStringOrNull(json, 'note'),
    madeAt: readUtc(json, 'made_at'),
    child: Child.fromJson(readMap(json, 'child')),
  );

  Map<String, Object?> toUpdateJson() => {'name': name, 'note': note};
}

/// ChildResponse (1 keys).
class Child {
  factory Child.fromJson(Map<String, dynamic> json) => Child(x: readInt(json, 'x'));
}
"""

MADEUP_CLIENT = """\
class ApiClient {
  Future<Map<String, dynamic>> getJson(
    String path, {
    Map<String, Object?>? query,
    AuthMode auth = AuthMode.none,
  }) {
    return _send(auth);
  }

  Future<Map<String, dynamic>> putJson(
    String path, {
    required Object body,
    AuthMode auth = AuthMode.required,
  }) {
    return _send(auth);
  }
}
"""

MADEUP_SERVICE = """\
class ThingsApi {
  Future<Thing> one() async {
    final body = await _client.getJson('/things');
    return parseAnswer(body, Thing.fromJson);
  }

  Future<Thing> put(int id, Thing value) async {
    final body = await _client.putJson('/things/$id', body: value.toUpdateJson());
    return parseAnswer(body, Thing.fromJson);
  }
}
"""

MADEUP_PINS: dict[str, Any] = {"WRITERS": {"Thing.toUpdateJson": "ThingUpdate"}}


def madeup_findings(
    tmp_path: Path,
    doc: dict[str, Any],
    model: str = MADEUP_THING_MODEL,
    service: str = MADEUP_SERVICE,
) -> list[Finding]:
    """compare_models and check_routes on the MADE-UP small app."""
    lib = tmp_path / "lib"
    (lib / "models").mkdir(parents=True, exist_ok=True)
    (lib / "services").mkdir(parents=True, exist_ok=True)
    (lib / "models" / "thing_models.dart").write_text(model, encoding="utf-8", newline="\n")
    (lib / "services" / "api_client.dart").write_text(MADEUP_CLIENT, encoding="utf-8", newline="\n")
    (lib / "services" / "things_api.dart").write_text(service, encoding="utf-8", newline="\n")
    models = dart_keys.read_models(lib / "models")
    found = compare.compare_models(doc, models, MADEUP_PINS)["findings"]
    found += routes.check_routes(doc, lib, models, MADEUP_PINS)["findings"]
    return found


def test_t10f_02_the_madeup_pair_agrees_before_a_difference_is_made(tmp_path: Path) -> None:
    """T10F-02: the made-up document and the made-up app agree (0 findings)."""
    assert madeup_findings(tmp_path, madeup_doc()) == []


def _rename_name(doc: dict[str, Any]) -> None:
    thing = schemas(doc)["ThingResponse"]
    thing["properties"]["title"] = thing["properties"].pop("name")
    thing["required"] = ["id", "title", "note", "made_at", "child"]


def _child_to_other(doc: dict[str, Any]) -> None:
    schemas(doc)["OtherResponse"] = {"type": "object", "properties": {}}
    schemas(doc)["ThingResponse"]["properties"]["child"] = {"$ref": SCHEMA_REF + "OtherResponse"}


def _update_requires_colour(doc: dict[str, Any]) -> None:
    update = schemas(doc)["ThingUpdate"]
    update["properties"]["colour"] = {"type": "string"}
    update["required"] = ["name", "colour"]


def _get_answers_child(doc: dict[str, Any]) -> None:
    doc["paths"]["/api/v1/things"]["get"]["responses"]["200"] = json_body("ChildResponse")


MADEUP_DOC_DIFFERENCES: dict[
    str, tuple[Callable[[dict[str, Any]], None], list[tuple[str, str, str]]]
] = {
    "a key renamed in the API (missing on either side)": (
        _rename_name,
        [("key_not_in_api", "ThingResponse", "name"), ("key_not_read", "ThingResponse", "title")],
    ),
    "type: integer becomes string": (
        lambda doc: schemas(doc)["ThingResponse"]["properties"].update(id={"type": "string"}),
        [("type", "ThingResponse", "id")],
    ),
    "type: date-time loses its format": (
        lambda doc: schemas(doc)["ThingResponse"]["properties"].update(made_at={"type": "string"}),
        [("type", "ThingResponse", "made_at")],
    ),
    "nullability: a required key becomes nullable": (
        lambda doc: schemas(doc)["ThingResponse"]["properties"].update(
            name={"anyOf": [{"type": "string"}, {"type": "null"}]}
        ),
        [("nullable_in_api_required_in_app", "ThingResponse", "name")],
    ),
    "nullability: the app accepts null, the API never sends it": (
        lambda doc: schemas(doc)["ThingResponse"]["properties"].update(note={"type": "string"}),
        [("lenient", "ThingResponse", "note")],
    ),
    "a key leaves the required list": (
        lambda doc: schemas(doc)["ThingResponse"].update(
            required=["id", "note", "made_at", "child"]
        ),
        [("not_required_in_api", "ThingResponse", "name")],
    ),
    "nested model points elsewhere": (
        _child_to_other,
        [("nested_model", "ThingResponse", "child")],
    ),
    "a new required request key": (
        _update_requires_colour,
        [("request_required_key_not_sent", "ThingUpdate", "colour")],
    ),
    "a request key is no longer accepted": (
        lambda doc: schemas(doc)["ThingUpdate"]["properties"].pop("note"),
        [("request_key_not_accepted", "ThingUpdate", "note")],
    ),
    "the 2xx schema of a call site is not the parser's": (
        _get_answers_child,
        [("parser_schema", "ChildResponse", "2xx body")],
    ),
    "auth mode: a public route now asks for a token": (
        lambda doc: doc["paths"]["/api/v1/things"]["get"].update(security=[{"AccessToken": []}]),
        [("auth_mode", "-", "GET /api/v1/things")],
    ),
    "auth mode: a token route becomes public": (
        lambda doc: doc["paths"]["/api/v1/things/{thing_id}"]["put"].pop("security"),
        [("auth_mode", "-", "PUT /api/v1/things/{thing_id}")],
    ),
    "a route is renamed": (
        lambda doc: doc["paths"].update({"/api/v1/objects": doc["paths"].pop("/api/v1/things")}),
        [("route_missing", "-", "GET /api/v1/things")],
    ),
    "a schema without a Dart model": (
        lambda doc: schemas(doc).update(BrandNew={"type": "object", "properties": {}}),
        [("schema_not_mirrored", "BrandNew", "-")],
    ),
}


@pytest.mark.parametrize("name", sorted(MADEUP_DOC_DIFFERENCES))
def test_t10f_02_each_class_of_difference_is_found_on_a_madeup_document(
    tmp_path: Path, name: str
) -> None:
    """T10F-02 (FC10-3, FC10-4, FC10-8): one MADE-UP difference, its finding class."""
    mutate, expected = MADEUP_DOC_DIFFERENCES[name]
    doc = madeup_doc()
    mutate(doc)
    found = madeup_findings(tmp_path, doc)
    for kind, schema, key in expected:
        assert has(found, kind, schema, key), [as_key(item) for item in found]


def test_t10f_02_differences_made_on_the_dart_side_of_the_madeup_app(tmp_path: Path) -> None:
    """T10F-02 (FC10-3, FC10-4): a wrong /// link, a date kept as text, an unknown query key."""
    # Rule (contract FC10-4): a class without a link to a schema is a finding.
    wrong_link = MADEUP_THING_MODEL.replace("/// ThingResponse (5 keys).", "/// The thing.")
    found = madeup_findings(tmp_path / "a", madeup_doc(), model=wrong_link)
    assert has(found, "link", "The")
    # Rule (contract FC10-7): a date-time kept as text is a finding unless written down.
    as_text = MADEUP_THING_MODEL.replace("readUtc(json, 'made_at')", "readString(json, 'made_at')")
    found = madeup_findings(tmp_path / "b", madeup_doc(), model=as_text)
    assert has(found, "text_for_typed", "ThingResponse", "made_at")
    # Rule (contract FC10-3): a query key that is no parameter of the operation.
    with_query = MADEUP_SERVICE.replace(
        "getJson('/things')", "getJson('/things', query: <String, Object?>{'colour': 'red'})"
    )
    found = madeup_findings(tmp_path / "c", madeup_doc(), service=with_query)
    assert has(found, "query_key", "-", "colour")
    # Rule (contract FC10-3): an inline body with a key the request schema does not take.
    inline = MADEUP_SERVICE.replace(
        "body: value.toUpdateJson()", "body: <String, Object?>{'name': 'n', 'size': 1}"
    )
    found = madeup_findings(tmp_path / "d", madeup_doc(), service=inline)
    assert has(found, "body_keys", "ThingUpdate", "size")


# ---------------------------------------------------------------------
# T10F-03 to T10F-13: faults 1 to 11 of contract 4.4, on a COPY of the real document
# ---------------------------------------------------------------------
def test_t10f_03_fault_1_a_response_key_is_renamed(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-03 (4.4 fault 1): DirectionTraffic.congestion_level renamed in the document."""

    def mutate(doc: dict[str, Any]) -> None:
        schema = schemas(doc)["DirectionTraffic"]
        schema["properties"]["congestion_lvl"] = schema["properties"].pop("congestion_level")
        schema["required"] = [
            "congestion_lvl" if key == "congestion_level" else key for key in schema["required"]
        ]

    found = run_with_doc_fault(real_doc, baseline, tmp_path, pins, mutate)
    # Rule (contract FC10-4): read by the app, not in the schema; and the new key is not read.
    assert has(found, "key_not_in_api", "DirectionTraffic", "congestion_level")
    assert has(found, "key_not_read", "DirectionTraffic", "congestion_lvl")


def test_t10f_04_fault_2_a_required_key_is_made_nullable(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-04 (4.4 fault 2): HorizonPrediction.confidence_level made nullable."""

    def mutate(doc: dict[str, Any]) -> None:
        props = schemas(doc)["HorizonPrediction"]["properties"]
        props["confidence_level"] = {"anyOf": [props["confidence_level"], {"type": "null"}]}

    found = run_with_doc_fault(real_doc, baseline, tmp_path, pins, mutate)
    assert has(found, "nullable_in_api_required_in_app", "HorizonPrediction", "confidence_level")


def test_t10f_05_fault_3_an_integer_becomes_a_number(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-05 (4.4 fault 3): VehicleCounts.total integer -> number."""
    found = run_with_doc_fault(
        real_doc,
        baseline,
        tmp_path,
        pins,
        lambda doc: schemas(doc)["VehicleCounts"]["properties"]["total"].update(type="number"),
    )
    assert has(found, "type", "VehicleCounts", "total")


def test_t10f_06_fault_4_a_response_schema_gets_a_new_key(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-06 (4.4 fault 4, FC10-8): PlanResponse gets a key the app does not read."""
    found = run_with_doc_fault(
        real_doc,
        baseline,
        tmp_path,
        pins,
        lambda doc: schemas(doc)["PlanResponse"]["properties"].update(
            brand_new_field={"type": "string"}
        ),
    )
    # Rule (contract FC10-8, D10-12): an API key the app does not read is a finding.
    assert has(found, "key_not_read", "PlanResponse", "brand_new_field")


def test_t10f_07_fault_5_an_object_becomes_a_string(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-07 (4.4 fault 5): CheckpointTraffic.paired_checkpoint object -> string."""
    found = run_with_doc_fault(
        real_doc,
        baseline,
        tmp_path,
        pins,
        lambda doc: schemas(doc)["CheckpointTraffic"]["properties"].update(
            paired_checkpoint={"anyOf": [{"type": "string"}, {"type": "null"}]}
        ),
    )
    assert has(found, "type", "CheckpointTraffic", "paired_checkpoint")
    assert has(found, "nested_model", "CheckpointTraffic", "paired_checkpoint")


def test_t10f_08_fault_6_a_request_key_is_removed_from_the_schema(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-08 (4.4 fault 6): PlanRequest.compare_later_hours removed from the request schema."""
    found = run_with_doc_fault(
        real_doc,
        baseline,
        tmp_path,
        pins,
        lambda doc: schemas(doc)["PlanRequest"]["properties"].pop("compare_later_hours"),
    )
    assert has(found, "request_key_not_accepted", "PlanRequest", "compare_later_hours")


def test_t10f_09_fault_7_a_request_schema_gets_a_new_required_key(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-09 (4.4 fault 7): PreferencesUpdate gets a new required key."""

    def mutate(doc: dict[str, Any]) -> None:
        schema = schemas(doc)["PreferencesUpdate"]
        schema["properties"]["language"] = {"type": "string"}
        schema["required"] = [*schema["required"], "language"]

    found = run_with_doc_fault(real_doc, baseline, tmp_path, pins, mutate)
    assert has(found, "request_required_key_not_sent", "PreferencesUpdate", "language")


def test_t10f_10_fault_8_a_date_time_loses_its_format(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-10 (4.4 fault 8): TrafficCurrentResponse.retrieved_at loses format date-time."""
    found = run_with_doc_fault(
        real_doc,
        baseline,
        tmp_path,
        pins,
        lambda doc: schemas(doc)["TrafficCurrentResponse"]["properties"]["retrieved_at"].pop(
            "format"
        ),
    )
    assert has(found, "type", "TrafficCurrentResponse", "retrieved_at")


def test_t10f_11_fault_9_list_items_point_to_another_schema(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-11 (4.4 fault 9): TrafficCurrentResponse.checkpoints items -> CheckpointPredictions."""
    found = run_with_doc_fault(
        real_doc,
        baseline,
        tmp_path,
        pins,
        lambda doc: schemas(doc)["TrafficCurrentResponse"]["properties"]["checkpoints"][
            "items"
        ].update({"$ref": SCHEMA_REF + "CheckpointPredictions"}),
    )
    assert has(found, "nested_model", "TrafficCurrentResponse", "checkpoints")


def test_t10f_12_fault_10_the_stored_wait_becomes_a_string(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-12 (4.4 fault 10): ObservationResponse.wait_minutes number -> string."""
    found = run_with_doc_fault(
        real_doc,
        baseline,
        tmp_path,
        pins,
        lambda doc: schemas(doc)["ObservationResponse"]["properties"]["wait_minutes"].update(
            type="string"
        ),
    )
    assert has(found, "type", "ObservationResponse", "wait_minutes")


def test_t10f_13_fault_11_the_report_body_gets_a_new_required_key(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-13 (4.4 fault 11): ObservationCreate gets a new required key."""

    def mutate(doc: dict[str, Any]) -> None:
        schema = schemas(doc)["ObservationCreate"]
        schema["properties"]["lane"] = {"type": "integer"}
        schema["required"] = [*schema["required"], "lane"]

    found = run_with_doc_fault(real_doc, baseline, tmp_path, pins, mutate)
    assert has(found, "request_required_key_not_sent", "ObservationCreate", "lane")


# ---------------------------------------------------------------------
# T10F-14 to T10F-17: faults 12 to 15, on a COPY of the real Dart files
# ---------------------------------------------------------------------
def test_t10f_14_fault_12_the_app_reads_a_misspelt_key(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-14 (4.4 fault 12): 'predicted_wait_minutes' read as 'predicted_wait_mins'."""
    app = app_copy(tmp_path)
    edit_copy(
        app,
        "models/prediction_models.dart",
        "readDoubleOrNull(json, 'predicted_wait_minutes')",
        "readDoubleOrNull(json, 'predicted_wait_mins')",
    )
    found = run_with_dart_fault(real_doc, baseline, app, pins)
    # Rule (contract FC10-4): the app would always see null ("not enough measured data").
    assert has(found, "key_not_in_api", "HorizonPrediction", "predicted_wait_mins")
    assert has(found, "key_not_read", "HorizonPrediction", "predicted_wait_minutes")


def test_t10f_15_fault_13_the_app_requires_a_nullable_key(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-15 (4.4 fault 13): readIntOrNull(json, 'age_seconds') changed to readInt."""
    app = app_copy(tmp_path)
    edit_copy(
        app,
        "models/prediction_models.dart",
        "readIntOrNull(json, 'age_seconds')",
        "readInt(json, 'age_seconds')",
    )
    found = run_with_dart_fault(real_doc, baseline, app, pins)
    assert has(found, "nullable_in_api_required_in_app", "DirectionPredictions", "age_seconds")


def test_t10f_16_fault_14_a_model_reads_a_key_in_another_style(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-16 (4.4 fault 14): json['status'] in place of a read... call."""
    app = app_copy(tmp_path)
    edit_copy(
        app,
        "models/health_models.dart",
        "status: readString(json, 'status'),",
        "status: json['status'] as String,",
    )
    found = run_with_dart_fault(real_doc, baseline, app, pins)
    # Rule (contract FC10-6): an unparsed read, and the pinned number of keys differs.
    assert has(found, "unparsed_read", "HealthInfo")
    assert has(found, "pin", "-", "unparsed_reads")
    assert has(found, "pin", "-", "keys_read")
    assert has(found, "key_not_read", "HealthResponse", "status")


def test_t10f_17_fault_15_the_app_offers_a_travel_mode_the_api_refuses(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-17 (4.4 fault 15): TravelModes.all gets the value 'mixed'."""
    app = app_copy(tmp_path)
    edit_copy(
        app,
        "models/api_codes.dart",
        "all = [car, motorcycle, bus, other];",
        "all = [car, motorcycle, bus, other, 'mixed'];",
    )
    found = run_with_dart_fault(real_doc, baseline, app, pins)
    # Rule (contract FC10-5): the list differs from the enum of ObservationCreate.travel_mode.
    assert has(found, "code_list", "ObservationCreate", "travel_mode")
    assert any("mixed" in item["app"] for item in found if item["class"] == "code_list")


# ---------------------------------------------------------------------
# T10F-18: fault 16, on COPIES of saved samples
# ---------------------------------------------------------------------
def test_t10f_18_fault_16_a_sample_with_an_extra_key_and_one_without_a_required_key(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-18 (4.4 fault 16, FC10-9): the samples are checked strictly in both directions."""
    copies = tmp_path / "samples"
    shutil.copytree(APP_DIR / "test" / "fixtures" / "api", copies)

    extra = copies / "SYNTHETIC_DEMO__traffic_current.json"
    sample = json.loads(extra.read_text(encoding="utf-8"))
    sample["body"]["brand_new_key"] = 1  # MADE-UP
    extra.write_text(json.dumps(sample), encoding="utf-8")

    missing = copies / "EMPTY_TEST_DB__health.json"
    sample = json.loads(missing.read_text(encoding="utf-8"))
    del sample["body"]["server_time"]  # MADE-UP
    missing.write_text(json.dumps(sample), encoding="utf-8")

    result = p10_fields.run_check(real_doc, APP_DIR, BACKEND_DIR, pins, sample_dirs=[copies])
    assert p10_fields.exit_code(result) == 1
    found = new_findings(result, baseline)
    assert has(found, "sample", "TrafficCurrentResponse", extra.name)
    assert has(found, "sample", "HealthResponse", missing.name)
    assert result["sample_counts"]["do_not_fit"] == 2


# ---------------------------------------------------------------------
# T10F-19: the written exceptions of pins.json
# ---------------------------------------------------------------------
def test_t10f_19_every_written_exception_of_the_real_pins_still_applies(
    baseline: dict[str, Any], pins: dict[str, Any]
) -> None:
    """T10F-19 (FC10-7): no entry of pins.json is stale, and every entry has a reason."""
    assert not has(baseline["findings"], "exception_unused")
    for name in (
        "LENIENT",
        "TEXT_ON_PURPOSE",
        "QUERY_NOTE",
        "AUTH_NOTE",
        "STATUS_USED",
        "UNLISTED_STATUS",
        "PARTIAL_LIST",
        "SKIPPED_SAMPLES",
        "NOT_MIRRORED",
    ):
        assert pins[name], name
        assert all(len(entry["reason"]) > 20 for entry in pins[name]), name
    # Rule (contract FC10-7): IGNORED_KEYS is empty: every API key of a mirrored schema is read.
    assert pins["IGNORED_KEYS"] == []
    # Every key is read into the Dart field of the same name: no exception is written.
    assert pins["FIELD_NAME_NOTE"] == []


STALE_ENTRIES: dict[str, tuple[str, Any]] = {
    "LENIENT": ("LENIENT", {"schema": "HealthResponse", "key": "status", "reason": "MADE-UP"}),
    "TEXT_ON_PURPOSE": (
        "TEXT_ON_PURPOSE",
        {"schema": "HealthResponse", "key": "status", "reason": "MADE-UP"},
    ),
    "IGNORED_KEYS": (
        "IGNORED_KEYS",
        {"schema": "HealthResponse", "key": "status", "reason": "MADE-UP"},
    ),
    "FIELD_NAME_NOTE": (
        "FIELD_NAME_NOTE",
        {"schema": "HealthResponse", "key": "status", "reason": "MADE-UP"},
    ),
    "NOT_MIRRORED (a mirrored schema)": (
        "NOT_MIRRORED",
        {"schema": "HealthResponse", "reason": "MADE-UP"},
    ),
    "NOT_MIRRORED (no such schema)": (
        "NOT_MIRRORED",
        {"schema": "NoSuchSchemaMadeUp", "reason": "MADE-UP"},
    ),
    "QUERY_NOTE": (
        "QUERY_NOTE",
        {"key": "direction", "path": "/api/v1/analytics/daily", "reason": "MADE-UP"},
    ),
    "AUTH_NOTE": ("AUTH_NOTE", {"method": "GET", "path": "/api/v1/health", "reason": "MADE-UP"}),
    "STATUS_USED": (
        "STATUS_USED",
        {"method": "GET", "path": "/api/v1/health/models", "status": 200, "reason": "MADE-UP"},
    ),
    "UNLISTED_STATUS": (
        "UNLISTED_STATUS",
        {
            "method": "GET",
            "path": "/api/v1/health",
            "status": 200,
            "same_body_as": 200,
            "reason": "MADE-UP",
        },
    ),
    "PARTIAL_LIST": (
        "PARTIAL_LIST",
        {
            "what": "labels travelModeLabel (MADE-UP)",
            "kind": "switch",
            "file": "core/labels.dart",
            "name": "travelModeLabel",
            "schema": "ObservationResponse",
            "key": "travel_mode",
            "missing_on_purpose": ["other"],
            "reason": "MADE-UP",
        },
    ),
    "SKIPPED_SAMPLES": (
        "SKIPPED_SAMPLES",
        {"file": "NO_SUCH_FILE_MADEUP.json", "reason": "MADE-UP"},
    ),
}


@pytest.mark.parametrize("name", sorted(STALE_ENTRIES))
def test_t10f_19_an_exception_that_excuses_nothing_is_a_finding(
    real_doc: dict[str, Any], baseline: dict[str, Any], pins: dict[str, Any], name: str
) -> None:
    """T10F-19 (FC10-7): a MADE-UP entry that matches nothing fails the check."""
    list_name, entry = STALE_ENTRIES[name]
    pins[list_name].append(entry)
    result = p10_fields.run_check(real_doc, APP_DIR, BACKEND_DIR, pins)
    assert p10_fields.exit_code(result) == 1
    assert has(new_findings(result, baseline), "exception_unused")


def test_t10f_19_a_stale_writer_or_error_code_entry_is_a_finding(
    real_doc: dict[str, Any], baseline: dict[str, Any], pins: dict[str, Any]
) -> None:
    """T10F-19 (FC10-7, FC10-11): WRITERS and ERROR_CODES_USED cannot go stale either."""
    pins["WRITERS"]["GhostMadeUp.toJson"] = "PlanRequest"
    pins["ERROR_CODES_USED"]["codes"].append("no_such_code_madeup")
    result = p10_fields.run_check(real_doc, APP_DIR, BACKEND_DIR, pins)
    found = new_findings(result, baseline)
    assert has(found, "exception_unused", "PlanRequest")
    assert has(found, "error_code", "-", "no_such_code_madeup")
    assert has(found, "exception_unused", "-", "no_such_code_madeup")


REMOVED_ENTRIES: dict[str, tuple[str, str]] = {
    # the list whose entries are removed -> the class of finding that must appear
    "LENIENT": ("LENIENT", "lenient"),
    "TEXT_ON_PURPOSE": ("TEXT_ON_PURPOSE", "text_for_typed"),
    "NOT_MIRRORED": ("NOT_MIRRORED", "schema_not_mirrored"),
    "QUERY_NOTE": ("QUERY_NOTE", "query_key"),
    "AUTH_NOTE": ("AUTH_NOTE", "auth_mode"),
    "UNLISTED_STATUS": ("UNLISTED_STATUS", "sample"),
    "SKIPPED_SAMPLES": ("SKIPPED_SAMPLES", "sample"),
}


@pytest.mark.parametrize("name", sorted(REMOVED_ENTRIES))
def test_t10f_19_without_its_written_exception_a_difference_is_a_finding(
    real_doc: dict[str, Any], baseline: dict[str, Any], pins: dict[str, Any], name: str
) -> None:
    """T10F-19 (FC10-7): nothing is excused silently: remove the entries, the findings appear."""
    list_name, expected = REMOVED_ENTRIES[name]
    pins[list_name] = []
    result = p10_fields.run_check(real_doc, APP_DIR, BACKEND_DIR, pins)
    assert p10_fields.exit_code(result) == 1
    assert has(new_findings(result, baseline), expected)


def test_t10f_19_the_partial_list_and_the_writers_are_needed(
    real_doc: dict[str, Any], baseline: dict[str, Any], pins: dict[str, Any]
) -> None:
    """T10F-19 (FC10-4, FC10-5): reportStatus without its allowance; a writer without a link."""
    pins["PARTIAL_LIST"][0]["missing_on_purpose"] = []
    del pins["WRITERS"]["WaitReportRequest.toJson"]
    result = p10_fields.run_check(real_doc, APP_DIR, BACKEND_DIR, pins)
    found = new_findings(result, baseline)
    # Rule (contract FC10-5): 'rejected' is left out by reportStatus only as a written exception.
    assert has(found, "code_list", "ObservationResponse", "quality_status")
    # Rule (contract FC10-4): a class without a link is a finding.
    assert has(found, "link")
    assert has(found, "schema_not_mirrored", "ObservationCreate")


def test_t10f_19_a_changed_pin_number_is_a_finding(
    real_doc: dict[str, Any], baseline: dict[str, Any], pins: dict[str, Any]
) -> None:
    """T10F-19 (FC10-6): every pinned number is compared."""
    for name in pins["PINS"]:
        pins["PINS"][name] += 1
    result = p10_fields.run_check(real_doc, APP_DIR, BACKEND_DIR, pins)
    found = new_findings(result, baseline)
    for name in ("model_classes", "keys_read", "keys_written", "unparsed_reads", "code_lists"):
        assert has(found, "pin", "-", name)
    assert has(found, "pin", "-", "call_sites")


# ---------------------------------------------------------------------
# T10F-22: faults 14b and 17 to 20 of contract 4.4
# ---------------------------------------------------------------------
def test_t10f_22_fault_14b_a_model_adds_a_read_in_another_style(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-22 (4.4 fault 14b): `extra: json['x'] as String?` is added, nothing is removed."""
    app = app_copy(tmp_path)
    edit_copy(
        app,
        "models/health_models.dart",
        "status: readString(json, 'status'),",
        "status: readString(json, 'status'),\n    extra: json['x'] as String?,",
    )
    found = run_with_dart_fault(real_doc, baseline, app, pins)
    # Rule (contract FC10-6): caught as an unparsed read although no key count changes.
    assert has(found, "unparsed_read", "HealthInfo")
    assert not has(found, "pin", "-", "keys_read")
    assert not has(found, "pin", "-", "model_classes")


def test_two_keys_read_into_each_others_field_are_a_finding(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """Beyond 4.4: 'direction' read into the field checkpoint, and the other way round.

    Both keys are text, so name, type and null all still agree; only the
    Dart field the value lands in is wrong.
    """
    app = app_copy(tmp_path)
    edit_copy(
        app,
        "models/observation_models.dart",
        "checkpoint: readString(json, 'checkpoint'),",
        "checkpoint: readString(json, 'direction'),",
    )
    edit_copy(
        app,
        "models/observation_models.dart",
        "direction: readString(json, 'direction'),\n    travelMode",
        "direction: readString(json, 'checkpoint'),\n    travelMode",
    )
    found = run_with_dart_fault(real_doc, baseline, app, pins)
    assert has(found, "field_name", "ObservationResponse", "checkpoint")
    assert has(found, "field_name", "ObservationResponse", "direction")
    assert not has(found, "pin")


def test_t10f_22_fault_17_the_201_answer_points_to_another_schema(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-22 (4.4 fault 17, FC10-3 a): the 201 of POST /observations is another schema."""

    def mutate(doc: dict[str, Any]) -> None:
        responses = doc["paths"]["/api/v1/observations"]["post"]["responses"]
        responses["201"] = json_body("PlanResponse")

    found = run_with_doc_fault(real_doc, baseline, tmp_path, pins, mutate)
    assert has(found, "parser_schema", "PlanResponse", "2xx body")


def test_t10f_22_fault_18_the_status_201_becomes_200(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-22 (4.4 fault 18, FC10-3 b): the document no longer lists 201 for POST /observations."""

    def mutate(doc: dict[str, Any]) -> None:
        responses = doc["paths"]["/api/v1/observations"]["post"]["responses"]
        responses["200"] = responses.pop("201")

    found = run_with_doc_fault(real_doc, baseline, tmp_path, pins, mutate)
    # Rule (contract FC10-3 b): the app decides "new" or "already stored" on 201.
    assert has(found, "status_not_listed", "-", "POST /api/v1/observations 201")


def backend_copy(tmp_path: Path) -> Path:
    """A COPY of the two backend files FC10-11 reads as text."""
    target = tmp_path / "backend"
    for relative in ("app/core/errors.py", "app/services/observations.py"):
        (target / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BACKEND_DIR / relative, target / relative)
    return target


def test_t10f_22_fault_19_an_error_code_of_the_report_screen_is_renamed(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-22 (4.4 fault 19, FC10-11): the code of ObservationEntryClosedError is renamed."""
    backend = backend_copy(tmp_path)
    errors = backend / "app" / "core" / "errors.py"
    text = errors.read_text(encoding="utf-8")
    assert text.count('code = "observation_entry_closed"') == 1
    errors.write_text(
        text.replace('code = "observation_entry_closed"', 'code = "observation_entry_shut"'),
        encoding="utf-8",
        newline="\n",
    )
    service = backend / "app" / "services" / "observations.py"
    text = service.read_text(encoding="utf-8")
    assert text.count('"too_old":') == 1
    service.write_text(text.replace('"too_old":', '"far_too_old":'), encoding="utf-8", newline="\n")

    result = p10_fields.run_check(real_doc, APP_DIR, backend, pins)
    assert p10_fields.exit_code(result) == 1
    found = new_findings(result, baseline)
    assert has(found, "error_code", "-", "observation_entry_closed")
    # The same for a detail type the screen has its own sentence for.
    assert has(found, "error_code", "-", "too_old")
    assert not has(found, "error_code", "-", "in_future")


def test_t10f_22_fault_20_the_maximum_of_wait_minutes_changes(
    real_doc: dict[str, Any], baseline: dict[str, Any], tmp_path: Path, pins: dict[str, Any]
) -> None:
    """T10F-22 (4.4 fault 20, FC10-11): the limit 600 of ObservationCreate.wait_minutes changes."""

    def mutate(doc: dict[str, Any]) -> None:
        prop = schemas(doc)["ObservationCreate"]["properties"]["wait_minutes"]
        numbers = [v for v in prop["anyOf"] if v.get("type") == "number"]
        assert len(numbers) == 1 and numbers[0]["maximum"] == 600
        numbers[0]["maximum"] = 720.0

    found = run_with_doc_fault(real_doc, baseline, tmp_path, pins, mutate)
    assert has(found, "limit", "ObservationCreate", "wait_minutes")


# ---------------------------------------------------------------------
# The code-list reader on MADE-UP Dart (part of T10F-01: it is an extractor too)
# ---------------------------------------------------------------------
def test_t10f_01_the_switch_reader_understands_the_three_ways_to_write_a_case(
    tmp_path: Path,
) -> None:
    """T10F-01 (FC10-5): literal cases, constants of api_codes.dart, a switch expression."""
    lib = tmp_path / "lib"
    (lib / "models").mkdir(parents=True)
    (lib / "core").mkdir(parents=True)
    (lib / "models" / "api_codes.dart").write_text(
        """\
abstract final class Modes {
  static const String car = 'car';
  static const String bus = 'bus';
  static const List<String> all = [car, bus, 'other'];
}
""",
        encoding="utf-8",
        newline="\n",
    )
    (lib / "core" / "labels.dart").write_text(
        """\
String plain(String mode) {
  switch (mode) {
    case 'car':
      return 'A case: with a colon in the text';
    case 'bus':
      switch (other) {
        case 'nested':
          return 'not counted';
      }
      return 'Bus';
    default:
      return mode;
  }
}

String byConstant(String? mode) {
  switch (mode) {
    case null:
    case Modes.car:
      return 'Car';
    case Modes.bus:
      return 'Bus';
    default:
      return mode;
  }
}

String byExpression(String mode) => switch (mode) {
  'car' => 'Car',
  Modes.bus => 'Bus',
  _ => mode,
};
""",
        encoding="utf-8",
        newline="\n",
    )
    assert code_lists.switch_cases(lib, "core/labels.dart", "plain") == ["car", "bus"]
    assert code_lists.switch_cases(lib, "core/labels.dart", "byConstant") == ["car", "bus"]
    assert code_lists.switch_cases(lib, "core/labels.dart", "byExpression") == ["car", "bus"]
    assert code_lists.class_all(lib, "models/api_codes.dart", "Modes") == ["car", "bus", "other"]
    with pytest.raises(code_lists.ListNotFound):
        code_lists.switch_cases(lib, "core/labels.dart", "noSuchFunction")
