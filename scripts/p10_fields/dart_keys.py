"""Read the Dart models as TEXT and list the JSON keys they read and write.

Phase 10 field check (contract FC10-4, FC10-6). Nothing is executed and
nothing is written: the files of lib/models are only read.

The extractor understands ONE style, the style of this project:

    factory Thing.fromJson(Map<String, dynamic> json) => Thing(
      name: readString(json, 'name'),
      child: _mapOrNull(json, 'child', Child.fromJson),
      items: readList(json, 'items', Item.fromJson),
    );

    Map<String, Object?> toJson() => {'name': name};

Honest extraction: every other use of the word `json` inside a model class
(json['x'], json.containsKey(...), json passed to some other function) is
counted as an UNPARSED read. The field check fails when that count is not 0,
so a model written in another style cannot slip past unseen.
"""

import re
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------
# Dart text without comments and without the inside of strings
# ---------------------------------------------------------------------
def scan(text: str) -> tuple[str, str]:
    """Return two texts of the same length as `text`.

    code    the comments are replaced by spaces; strings are kept
    masked  the comments AND the inside of every string are replaced by
            spaces (the quotes stay), so braces and words inside a string
            or a comment are never counted

    Line breaks are kept in both, so a position means the same in all three
    texts.
    """
    code = list(text)
    masked = list(text)
    size = len(text)

    def blank(start: int, end: int, both: bool) -> None:
        for at in range(start, min(end, size)):
            if text[at] != "\n":
                masked[at] = " "
                if both:
                    code[at] = " "

    def string_end(start: int) -> int:
        """`start` is at the opening quote; return the position after the closing quote."""
        raw = start > 0 and text[start - 1] == "r"
        quote = text[start]
        triple = text.startswith(quote * 3, start)
        closing = quote * 3 if triple else quote
        at = start + len(closing)
        while at < size:
            if text.startswith(closing, at):
                return at + len(closing)
            if not raw and text[at] == "\\":
                at += 2
                continue
            if not raw and text.startswith("${", at):
                # Code inside the string: '${a ? 'x' : 'y'}'. Skip to its end.
                depth = 1
                at += 2
                while at < size and depth > 0:
                    if text[at] in "'\"":
                        at = string_end(at)
                        continue
                    if text[at] == "{":
                        depth += 1
                    elif text[at] == "}":
                        depth -= 1
                    at += 1
                continue
            at += 1
        return size

    at = 0
    while at < size:
        if text.startswith("//", at):
            end = text.find("\n", at)
            end = size if end == -1 else end
            blank(at, end, both=True)
            at = end
        elif text.startswith("/*", at):
            end = text.find("*/", at + 2)
            end = size if end == -1 else end + 2
            blank(at, end, both=True)
            at = end
        elif text[at] in "'\"":
            end = string_end(at)
            quote_len = 3 if text.startswith(text[at] * 3, at) else 1
            blank(at + quote_len, end - quote_len, both=False)
            at = end
        else:
            at += 1
    return "".join(code), "".join(masked)


def matching(masked: str, open_at: int, open_char: str = "{", close_char: str = "}") -> int:
    """The position of the bracket that closes the one at `open_at` (in masked text)."""
    depth = 0
    for at in range(open_at, len(masked)):
        if masked[at] == open_char:
            depth += 1
        elif masked[at] == close_char:
            depth -= 1
            if depth == 0:
                return at
    raise ValueError("unbalanced brackets")


def line_of(text: str, position: int) -> int:
    """The 1-based line number of a position."""
    return text.count("\n", 0, position) + 1


# ---------------------------------------------------------------------
# Patterns of the project's one reading and writing style
# ---------------------------------------------------------------------
CLASS_RE = re.compile(
    r"^(?:(?:abstract|final|base|sealed|interface)\s+)*class\s+(\w+)[^{;]*\{", re.M
)

# field: [Child.fromJson(] reader[<T>](json, 'key' [, Child.fromJson]) [)] [?? default]
READ_RE = re.compile(
    r"""
    (?P<field>\w+)\s*:\s*
    (?:(?P<outer>\w+)\.fromJson\(\s*)?
    (?P<reader>read\w+|_mapOrNull)(?:<[\w<>,\s?]+>)?
    \(\s*(?P<json>json)\s*,\s*'(?P<key>\w+)'\s*
    (?:,\s*(?P<inner>\w+)\.fromJson\s*)?
    ,?\s*\)
    (?(outer)\s*\))
    (?P<default>\s*\?\?\s*[^,\n]+)?
    """,
    re.X,
)

# fromJson(Map<String, dynamic> NAME
FROM_JSON_RE = re.compile(r"\bfromJson\s*\(\s*Map<String,\s*dynamic>\s+(\w+)")

# Map<String, Object?> toJson() => {
WRITER_RE = re.compile(r"Map<String,\s*Object\?>\s+(toJson|toUpdateJson)\s*\(\s*\)\s*=>\s*(\{)")
ANY_WRITER_RE = re.compile(r"\b(toJson|toUpdateJson)\s*\(\s*\)\s*(?:=>|\{|async)")
WRITTEN_KEY_RE = re.compile(r"'(\w+)'\s*:")

# The one helper a model file may define outside its classes.
HELPER_RE = re.compile(
    r"T\?\s+_mapOrNull<T>\(\s*Map<String,\s*dynamic>\s+json\s*,\s*String\s+key\s*,\s*"
    r"T\s+Function\(Map<String,\s*dynamic>\)\s+parse\s*,?\s*\)\s*\{\s*"
    r"final\s+value\s*=\s*readMapOrNull\(json,\s*key\);\s*"
    r"return\s+value\s*==\s*null\s*\?\s*null\s*:\s*parse\(value\);\s*\}"
)

JSON_WORD_RE = re.compile(r"\bjson\b")


def class_doc(text: str, class_start: int) -> str:
    """The /// comment right above a class, joined into one line."""
    lines = text[:class_start].rstrip("\n").split("\n")
    doc: list[str] = []
    at = len(lines) - 1
    while at >= 0 and (lines[at].startswith("///") or lines[at].startswith("@")):
        if lines[at].startswith("///"):
            doc.insert(0, lines[at][3:].strip())
        at -= 1
    return " ".join(part for part in doc if part)


def first_word(doc: str) -> str | None:
    """The first word of a /// comment: the name of the API schema the class mirrors."""
    found = re.match(r"(\w+)", doc)
    return found.group(1) if found else None


def _written_keys(code: str, masked: str, open_at: int) -> tuple[list[str], bool]:
    """The keys of a `=> {...}` map, and whether the map is plain.

    Plain means: only 'key': value entries. A map with `if`, `for` or a
    spread (`...`) may leave a key out, which this reader cannot follow.
    """
    close_at = matching(masked, open_at)
    top_code: list[str] = []  # the text of the map itself, without nested brackets
    top_masked: list[str] = []
    depth = 0
    for at in range(open_at, close_at + 1):
        char = masked[at]
        if char in "{[(":
            depth += 1
            continue
        if char in "}])":
            depth -= 1
            continue
        if depth == 1:
            top_code.append(code[at])
            top_masked.append(char)
    keys = WRITTEN_KEY_RE.findall("".join(top_code))
    plain = re.search(r"\b(if|for)\b|\.\.\.", "".join(top_masked)) is None
    return keys, plain


def _problem(
    problems: list[dict[str, Any]],
    path: Path,
    text: str,
    position: int,
    class_name: str | None,
    what: str,
) -> None:
    """Remember one place this reader could not follow, with its source line."""
    line = line_of(text, position)
    source = text.split("\n")[line - 1].strip()
    problems.append(
        {
            "file": path.name,
            "line": line,
            "class": class_name,
            "text": f"{what}: {source[:90]}",
        }
    )


def read_models(models_dir: Path) -> dict[str, Any]:
    """Extract every model class of a folder of Dart files.

    Returns {"classes": {...}, "problems": [...]}:

    classes[Name] = {
        "file": "traffic_models.dart", "line": 12,
        "doc": the /// comment, "schema_hint": its first word,
        "reads": [{"field", "key", "reader", "child", "default"}],
        "writes": {"toJson": ["key", ...]},
    }
    problems = [{"file", "line", "class", "text"}]: every use of `json` and
    every writer this reader could not follow (the UNPARSED reads).
    """
    classes: dict[str, Any] = {}
    problems: list[dict[str, Any]] = []
    for path in sorted(models_dir.glob("*.dart")):
        text = path.read_text(encoding="utf-8")
        code, masked = scan(text)
        spans: list[tuple[int, int]] = []
        for found in CLASS_RE.finditer(masked):
            name = found.group(1)
            open_at = found.end() - 1
            close_at = matching(masked, open_at)
            spans.append((found.start(), close_at))
            body_code = code[open_at : close_at + 1]
            body_masked = masked[open_at : close_at + 1]

            # 1. The reads in the project's style.
            reads = []
            used_json: set[int] = set()
            for read in READ_RE.finditer(body_code):
                # A match that starts inside a string is not code.
                if body_masked[read.start("reader")] == " ":
                    continue
                default = read.group("default")
                reads.append(
                    {
                        "field": read.group("field"),
                        "key": read.group("key"),
                        "reader": read.group("reader"),
                        "child": read.group("outer") or read.group("inner"),
                        "default": default.strip() if default else None,
                    }
                )
                used_json.add(read.start("json"))

            # 2. The fromJson parameter itself.
            has_from_json = False
            for declared in FROM_JSON_RE.finditer(body_masked):
                has_from_json = True
                if declared.group(1) == "json":
                    used_json.add(declared.start(1))
                else:
                    _problem(
                        problems,
                        path,
                        text,
                        open_at + declared.start(),
                        name,
                        "fromJson parameter is not named 'json' (reads cannot be followed)",
                    )

            # 3. Every other use of `json` is an unparsed read.
            for word in JSON_WORD_RE.finditer(body_masked):
                if word.start() not in used_json:
                    _problem(
                        problems, path, text, open_at + word.start(), name, "unparsed use of json"
                    )

            # 4. The writers in the project's style.
            writes: dict[str, list[str]] = {}
            followed: set[int] = set()
            for writer in WRITER_RE.finditer(body_masked):
                followed.add(writer.start(1))
                keys, plain = _written_keys(body_code, body_masked, writer.start(2))
                writes[writer.group(1)] = keys
                if not plain:
                    _problem(
                        problems,
                        path,
                        text,
                        open_at + writer.start(),
                        name,
                        "writer with if/for/spread (keys cannot be followed)",
                    )
            for writer in ANY_WRITER_RE.finditer(body_masked):
                if writer.start(1) not in followed:
                    _problem(
                        problems,
                        path,
                        text,
                        open_at + writer.start(),
                        name,
                        "writer not in the form 'Map<String, Object?> toJson() => {...};'",
                    )
                    writes.setdefault(writer.group(1), [])

            if reads or writes or has_from_json:
                doc = class_doc(text, found.start())
                classes[name] = {
                    "file": path.name,
                    "line": line_of(text, found.start()),
                    "doc": doc,
                    "schema_hint": first_word(doc),
                    "reads": reads,
                    "writes": writes,
                }

        # 5. Outside the classes only the known helper may touch `json`.
        allowed: set[int] = set()
        for helper in HELPER_RE.finditer(code):
            for word in JSON_WORD_RE.finditer(masked, helper.start(), helper.end()):
                allowed.add(word.start())
        for word in JSON_WORD_RE.finditer(masked):
            inside_class = any(start <= word.start() <= end for start, end in spans)
            if not inside_class and word.start() not in allowed:
                _problem(problems, path, text, word.start(), None, "use of json outside a class")
        uses_helper = any(
            read["reader"] == "_mapOrNull"
            for info in classes.values()
            if info["file"] == path.name
            for read in info["reads"]
        )
        if uses_helper and not allowed:
            problems.append(
                {
                    "file": path.name,
                    "line": 0,
                    "class": None,
                    "text": "_mapOrNull is used but its known definition is not in this file",
                }
            )
    return {"classes": classes, "problems": problems}


def totals(models: dict[str, Any]) -> dict[str, int]:
    """The numbers that pins.json pins (contract FC10-6)."""
    classes = models["classes"].values()
    return {
        "model_classes": len(models["classes"]),
        "keys_read": sum(len(info["reads"]) for info in classes),
        "keys_written": sum(len(keys) for info in classes for keys in info["writes"].values()),
        "unparsed_reads": len(models["problems"]),
    }


def reader_functions(json_read_file: Path) -> list[str]:
    """The names of the public read... functions of lib/core/json_read.dart."""
    _, masked = scan(json_read_file.read_text(encoding="utf-8"))
    return re.findall(r"^[\w<>?, ]+\s+(read\w+)(?:<\w+>)?\(", masked, re.M)
