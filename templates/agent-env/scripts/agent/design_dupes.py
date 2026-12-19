from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from design_limits import Limits, Problem

COMMENT_START = ("#", "//", "/*", "*", "<!--")
IMPORT_LINE = re.compile(r"^(?:import\b|from\s+\S+\s+import\b|#include\b|using\b|package\b|use\b|require\b|export\s+\*\s+from\b)")
HAS_WORD = re.compile(r"[A-Za-z0-9]")


def normalized(text: str) -> list[tuple[int, str]]:
    kept = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = " ".join(raw.split())
        if line and HAS_WORD.search(line) and not line.startswith(COMMENT_START) and not IMPORT_LINE.match(line):
            kept.append((number, line))
    return kept


@dataclass
class _Run:
    rel: str
    lines: list[tuple[int, str]]
    start: int
    end: int
    origin: tuple[str, int, int]

    def problem(self, size: int) -> Problem:
        count = self.end - self.start + size
        key = _digest(self.lines[self.start:self.start + size])[:12]
        message = (f"{count} lines duplicate {self.origin[0]}:{self.origin[1]}. "
                   "Extract one shared function or module and call it from both places.")
        return Problem("duplication", self.rel, self.lines[self.start][0], key, count, size - 1, message)


def _digest(window: list[tuple[int, str]]) -> str:
    return hashlib.sha1("\n".join(line for _n, line in window).encode()).hexdigest()


def _file_runs(rel: str, lines: list[tuple[int, str]], first: dict, size: int) -> list[_Run]:
    runs: list[_Run] = []
    for idx in range(len(lines) - size + 1):
        digest = _digest(lines[idx:idx + size])
        seen = first.setdefault(digest, (rel, lines[idx][0], idx))
        if seen[0] == rel and idx - seen[2] < size:
            continue
        if runs and runs[-1].end == idx - 1:
            runs[-1].end = idx
        else:
            runs.append(_Run(rel, lines, idx, idx, seen))
    return runs


def duplicate_problems(files: dict[str, str], limits: Limits) -> list[Problem]:
    first: dict[str, tuple[str, int, int]] = {}
    size = limits.duplicate_lines
    return [run.problem(size) for rel in sorted(files) for run in _file_runs(rel, normalized(files[rel]), first, size)]
