"""Mutation sites: small code changes that a test suite worth trusting must catch.

sites(path, text) lists every mutant in a Python or C-family source file.
String literals, comments, multi-line strings and block comments are never
touched, so a surviving mutant points at untested behaviour, not at prose.
Other languages have no built-in mutator: use a report runner for them.

Plain standard library only: no subprocess, no network.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

PYTHON = {".py"}
C_FAMILY = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rs", ".java", ".kt", ".swift",
            ".c", ".h", ".cc", ".cpp", ".cs", ".scala", ".dart"}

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
    ("negation", r"(?<![!=])!(?![=])", None),
    ("boolean", r"\b(?:true|false)\b", {"true": "false", "false": "true"}),
]
RETURN = re.compile(r"^(\s*return\s+)(.+?)(;?)\s*$")
NO_RETURN_VALUE = {"None", "undefined", "null"}
RETURN_STAND_IN = {"python": "None", "js": "undefined"}
JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}


@dataclass(frozen=True)
class Mutant:
    path: str
    line: int
    column: int
    original: str
    replacement: str
    operator: str

    def apply(self, text: str) -> str:
        lines = text.splitlines(keepends=True)
        row = lines[self.line - 1]
        end = self.column + len(self.original)
        if row[self.column:end] != self.original:
            raise ValueError(f"{self.path}:{self.line}: source changed since the mutant was planned")
        lines[self.line - 1] = row[: self.column] + self.replacement + row[end:]
        return "".join(lines)

    def describe(self) -> str:
        shown = self.replacement or "(removed)"
        if not self.original:
            return f"{self.path}:{self.line}: {self.operator} -> `{shown}`"
        return f"{self.path}:{self.line}: {self.operator} `{self.original}` -> `{shown}`"


def language(path: str) -> str | None:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in PYTHON:
        return "python"
    if suffix in C_FAMILY:
        return "js" if suffix in JS else "c"
    return None


def supported(path: str) -> bool:
    return language(path) is not None


def code_spans(text: str, lang: str) -> list[list[tuple[int, int]]]:
    comment = "#" if lang == "python" else "//"
    quotes = ("'", '"') if lang == "python" else ("'", '"', "`")
    spans: list[list[tuple[int, int]]] = []
    closer: str | None = None
    for row in text.splitlines():
        line_spans: list[tuple[int, int]] = []
        start, i = 0, 0
        while i < len(row):
            if closer is not None:
                if row[i] == "\\" and closer != "*/":
                    i += 2
                    continue
                if row.startswith(closer, i):
                    i += len(closer)
                    closer, start = None, i
                    continue
                i += 1
                continue
            if row.startswith(comment, i):
                break
            opener = block_opener(row, i, lang, quotes)
            if opener:
                line_spans.append((start, i))
                closer = opener[1]
                i += len(opener[0])
                continue
            i += 1
        if closer is None:
            line_spans.append((start, i))
        elif closer in ("'", '"'):
            closer = None
        spans.append([(a, b) for a, b in line_spans if b > a])
    return spans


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


def sites(path: str, text: str) -> list[Mutant]:
    lang = language(path)
    if lang is None:
        return []
    table = COMMON + (PY_OPS if lang == "python" else C_OPS)
    found: list[Mutant] = []
    for number, (row, spans) in enumerate(zip(text.splitlines(), code_spans(text, lang), strict=True), start=1):
        for operator, pattern, mapping in table:
            for match in re.finditer(pattern, row):
                if inside(spans, match.start(), match.end()):
                    new = "" if mapping is None else mapping[match.group(0)]
                    found.append(Mutant(path, number, match.start(), match.group(0), new, operator))
        found.extend(return_mutant(path, number, row, spans, lang))
    return sorted(found, key=lambda m: (m.line, m.column, m.operator))


def return_mutant(path: str, number: int, row: str, spans, lang: str) -> list[Mutant]:
    stand_in = RETURN_STAND_IN.get(lang)
    match = RETURN.match(row)
    if stand_in is None or match is None:
        return []
    value = match.group(2)
    if value in NO_RETURN_VALUE or not inside(spans, match.start(2), match.end(2)):
        return []
    return [Mutant(path, number, match.start(2), value, stand_in, "return")]
