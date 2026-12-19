"""Mutation sites: small code changes that a test suite worth trusting must catch.

sites(path, text) lists every mutant in a Python or C-family source file.
String literals, regex literals, comments, multi-line strings and block
comments are never touched, so a surviving mutant points at untested
behaviour, not at prose. Lines are numbered by "\\n" only, the way git does.
Other languages have no built-in mutator: use a report runner for them.

Plain standard library only: no subprocess, no network.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

PYTHON = {".py"}
JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
C_FAMILY = JS | {".go", ".rs", ".java", ".kt", ".swift", ".c", ".h", ".cc", ".cpp", ".cs", ".scala", ".dart"}

SPACED = r"(?<=\s)(?:{})(?=\s)"
COMMON = [
    ("equality", r"===|!==|==|!=", {"===": "!==", "!==": "===", "==": "!=", "!=": "=="}),
    ("boundary", SPACED.format(r"<=|>=|<|>"), {"<=": "<", ">=": ">", "<": "<=", ">": ">="}),
    ("arithmetic", SPACED.format(r"[-+*/%]"), {"+": "-", "-": "+", "*": "/", "/": "*", "%": "*"}),
    ("number", r"(?<![\w.])[01](?![\w.])", {"0": "1", "1": "0"}),
]
PY_OPS = [
    ("logic", r"\b(?:and|or)\b", {"and": "or", "or": "and"}),
    ("negation", r"\bnot\s+", None),
    ("boolean", r"\b(?:True|False)\b", {"True": "False", "False": "True"}),
]
C_OPS = [
    ("logic", r"&&|\|\|", {"&&": "||", "||": "&&"}),
    ("negation", r"(?<![\w)\]!])!(?=[\w(!])", None),
    ("boolean", r"\b(?:true|false)\b", {"true": "false", "false": "true"}),
]
RETURN = re.compile(r"^(\s*return\s+)(.+?)(;?)\s*$")
NO_RETURN_VALUE = {"None", "undefined", "null"}
RETURN_STAND_IN = {"python": "None", "js": "undefined"}
CONDITION = {
    "python": (re.compile(r"^\s*(?:el)?if\s+(.+?)\s*:\s*$"), "not ({})"),
    "go": (re.compile(r"^\s*(?:\}\s*else\s+)?if\s+(.+?)\s*\{\s*$"), "!({})"),
}
C_CONDITION = (re.compile(r"^\s*(?:\}\s*else\s+)?if\s*\((.+)\)\s*\{?\s*$"), "!({})")
CALL = {
    "python": (re.compile(r"^\s*([A-Za-z_][\w.]*\(.*\))\s*$"), "pass"),
    "js": (re.compile(r"^\s*((?:await\s+)?[A-Za-z_$][\w.$]*\(.*\);)\s*$"), "void 0;"),
}
PAIRS = {"(": ")", "[": "]", "{": "}"}
REGEX_BEFORE = set("(,=:[!&|?{};+-*%~^")
CONTINUES = re.compile(r"(\\|[-+*/%&|^,=<>]|\b(?:and|or|not|in))$")
SKIP_CONDITION = re.compile(r";|:=|\binstanceof\b|^\s*let\b")


@dataclass(frozen=True)
class Mutant:
    path: str
    line: int
    column: int
    original: str
    replacement: str
    operator: str

    def apply(self, text: str) -> str:
        lines = text.split("\n")
        row = lines[self.line - 1]
        end = self.column + len(self.original)
        if row[self.column:end] != self.original:
            raise ValueError(f"{self.path}:{self.line}: source changed since the mutant was planned")
        lines[self.line - 1] = row[: self.column] + self.replacement + row[end:]
        return "\n".join(lines)

    def describe(self) -> str:
        shown = self.replacement or "(removed)"
        if not self.original:
            return f"{self.path}:{self.line}: {self.operator} -> `{shown}`"
        return f"{self.path}:{self.line}: {self.operator} `{self.original}` -> `{shown}`"


def language(path: str) -> str | None:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in PYTHON:
        return "python"
    if suffix in JS:
        return "js"
    if suffix == ".go":
        return "go"
    return "c" if suffix in C_FAMILY else None


def supported(path: str) -> bool:
    return language(path) is not None


def regex_end(row: str, i: int) -> int | None:
    before = row[:i].rstrip()
    if not before or before.endswith(("++", "--")):
        return None
    if before[-1] not in REGEX_BEFORE and not re.search(r"\b(?:return|typeof|case)$", before):
        return None
    j, in_class = i + 1, False
    while j < len(row):
        if row[j] == "\\":
            j += 2
            continue
        if row[j] == "[":
            in_class = True
        elif row[j] == "]":
            in_class = False
        elif row[j] == "/" and not in_class:
            return j + 1
        j += 1
    return None


def code_spans(text: str, lang: str) -> list[list[tuple[int, int]]]:
    comment = "#" if lang == "python" else "//"
    quotes = ("'", '"') if lang == "python" else ("'", '"', "`")
    spans: list[list[tuple[int, int]]] = []
    closer: str | None = None
    interpolated = False
    for row in text.split("\n"):
        line_spans: list[tuple[int, int]] = []
        start, i = 0, 0
        while i < len(row):
            if closer is not None:
                if row[i] == "\\" and closer != "*/":
                    i += 2
                    continue
                if interpolated and lang == "python" and row.startswith(("{{", "}}"), i):
                    i += 2
                    continue
                inner = interpolation(row, i, lang) if interpolated else None
                if inner is not None:
                    line_spans.append(inner)
                    i = inner[1] + 1
                    continue
                if row.startswith(closer, i):
                    i += len(closer)
                    closer, start = None, i
                    continue
                i += 1
                continue
            if row.startswith(comment, i):
                break
            end = regex_end(row, i) if lang == "js" and row[i] == "/" and not row.startswith("/*", i) else None
            if end is not None:
                line_spans.append((start, i))
                start = i = end
                continue
            opener = block_opener(row, i, lang, quotes)
            if opener:
                line_spans.append((start, i))
                closer = opener[1]
                interpolated = opener[0] == "`" or (lang == "python" and "f" in re.sub(r".*?(\w*)$", r"\1", row[:i]).lower())
                i += len(opener[0])
                continue
            i += 1
        if closer is None:
            line_spans.append((start, i))
        elif closer in ("'", '"'):
            closer = None
        spans.append(line_spans)
    return spans


def interpolation(row: str, i: int, lang: str) -> tuple[int, int] | None:
    if row[i] != "{" or (lang != "python" and row[i - 1:i] != "$"):
        return None
    depth = 0
    for j in range(i, len(row)):
        depth += {"{": 1, "}": -1}.get(row[j], 0)
        if depth == 0:
            return i + 1, j
    return None


def block_opener(row: str, i: int, lang: str, quotes: tuple[str, ...]) -> tuple[str, str] | None:
    if lang == "python":
        for triple in ('"""', "'''"):
            if row.startswith(triple, i):
                return triple, triple
    elif row.startswith("/*", i):
        return "/*", "*/"
    if row[i] in quotes:
        return row[i], row[i]
    return None


def inside(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(a <= start and end <= b for a, b in spans)


def balanced(code: str) -> bool:
    stack = []
    for ch in code:
        if ch in PAIRS:
            stack.append(PAIRS[ch])
        elif ch in PAIRS.values() and (not stack or stack.pop() != ch):
            return False
    return not stack


def has_code(path: str, text: str) -> bool:
    lang = language(path)
    return lang is not None and any(row[a:b].strip() for row, spans in zip(text.split("\n"), code_spans(text, lang), strict=True)
                                    for a, b in spans)


def sites(path: str, text: str) -> list[Mutant]:
    lang = language(path)
    if lang is None:
        return []
    table = COMMON + (PY_OPS if lang == "python" else C_OPS)
    found: list[Mutant] = []
    for number, (row, spans) in enumerate(zip(text.split("\n"), code_spans(text, lang), strict=True), start=1):
        for operator, pattern, mapping in table:
            for match in re.finditer(pattern, row):
                if inside(spans, match.start(), match.end()):
                    new = "" if mapping is None else mapping[match.group(0)]
                    found.append(Mutant(path, number, match.start(), match.group(0), new, operator))
        found.extend(line_mutants(path, number, row, spans, lang))
    return sorted(found, key=lambda m: (m.line, m.column, m.operator))


def line_mutants(path: str, number: int, row: str, spans, lang: str) -> list[Mutant]:
    if not spans:
        return []
    marker = "#" if lang == "python" else "//"
    end = spans[-1][1]
    code = row[:end] if row[end:].lstrip().startswith(marker) else row
    rules = [("condition", *CONDITION.get(lang, C_CONDITION))]
    if lang in CALL:
        rules.append(("call", *CALL[lang]))
    if lang in RETURN_STAND_IN:
        rules.append(("return", RETURN, RETURN_STAND_IN[lang]))
    found = []
    for operator, pattern, template in rules:
        match = pattern.match(code)
        group = 2 if operator == "return" else 1
        if not match or (operator == "return" and match.group(group) in NO_RETURN_VALUE):
            continue
        value = match.group(group)
        if CONTINUES.search(value.rstrip()) or (operator == "condition" and SKIP_CONDITION.search(value)):
            continue
        keyword = len(code) - len(code.lstrip())
        if balanced(value) and inside(spans, keyword, keyword + 1):
            replacement = template.format(value) if "{}" in template else template
            found.append(Mutant(path, number, match.start(group), value, replacement, operator))
    return found
