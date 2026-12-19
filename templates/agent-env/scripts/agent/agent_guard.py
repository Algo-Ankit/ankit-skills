"""Deterministic guards that replace prose rules.

banned   [paths...]  Fail on any line matching a rule in .agent/banned-patterns.tsv.
banned --stdin       Same, for the NUL-separated paths on stdin (git ls-files -z -co --exclude-standard).
comments [--exclude GLOB ...]  Read a unified diff on stdin and fail on newly added comment lines.
size [--max-lines N] [--exclude GLOB ...]  Fail on source files (NUL-separated paths on stdin) over N lines (default 400).

Plain standard library only: no subprocess, no network.
"""

from __future__ import annotations

import fnmatch
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

RULES_FILE = Path(".agent/banned-patterns.tsv")
SKIP_DIRS = {".git", "node_modules", "dist", "build", ".venv", "venv", "vendor", ".agent", "__pycache__", ".next"}
HASH_COMMENT = {".py", ".rb", ".sh", ".bash"}
SLASH_COMMENT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rs", ".java", ".kt", ".swift", ".c", ".h", ".cc", ".cpp", ".cs", ".scala", ".dart"}
SOURCE_FILES = HASH_COMMENT | SLASH_COMMENT | {".php", ".vue", ".svelte", ".html", ".css", ".scss", ".sql", ".ex", ".exs", ".lua", ".pl"}
ALLOWED_MARKERS = ("noqa", "type: ignore", "pyright:", "eslint-disable", "@ts-expect-error", "nolint", "#!", "SPDX-", "go:generate", "go:build", "pragma", "istanbul ignore", "prettier-ignore")


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern[str]
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    message: str

    def applies_to(self, rel_path: str) -> bool:
        if any(fnmatch.fnmatch(rel_path, g) for g in self.exclude):
            return False
        return any(fnmatch.fnmatch(rel_path, g) for g in self.include)


def parse_rules(text: str) -> list[Rule]:
    rules = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) != 3:
            raise ValueError(f"{RULES_FILE}:{number}: expected 3 tab-separated fields (regex, globs, message)")
        regex, globs, message = parts
        globs_list = [g.strip() for g in globs.split(",") if g.strip()]
        rules.append(
            Rule(
                pattern=re.compile(regex),
                include=tuple(g for g in globs_list if not g.startswith("!")) or ("*",),
                exclude=tuple(g[1:] for g in globs_list if g.startswith("!")),
                message=message.strip(),
            )
        )
    return rules


def iter_files(root: Path, paths: list[str]) -> list[Path]:
    if paths:
        return [Path(p) for p in paths if Path(p).is_file()]
    found = []
    for directory, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        found.extend(Path(directory, f) for f in files)
    return found


def paths_from_stdin(text: str, root: Path) -> list[Path]:
    return [
        root / p for p in text.split("\0")
        if p and not SKIP_DIRS.intersection(Path(p).parts[:-1]) and (root / p).is_file()
    ]


def find_banned(rules: list[Rule], files: list[Path], root: Path) -> list[str]:
    problems = []
    for path in files:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        active = [r for r in rules if r.applies_to(rel)]
        if not active:
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(lines, start=1):
            for rule in active:
                if rule.pattern.search(line):
                    problems.append(f"{rel}:{number}: {rule.message}")
    return problems


def comment_marker(path: str) -> tuple[str, ...]:
    suffix = Path(path).suffix
    if suffix in HASH_COMMENT:
        return ("#",)
    if suffix in SLASH_COMMENT:
        return ("//", "/*")
    return ()


def diff_path(header: str) -> str:
    path = header[4:].rstrip("\t\n")
    if len(path) > 1 and path.startswith('"') and path.endswith('"'):
        path = path[1:-1]
    return path[2:] if path.startswith("b/") else ""


def find_new_comments(diff_text: str, exclude: tuple[str, ...] = ()) -> list[str]:
    problems = []
    current = ""
    line_no = 0
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            current = diff_path(line)
            if any(fnmatch.fnmatch(current, g) for g in exclude):
                current = ""
            continue
        if line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            line_no = int(match.group(1)) if match else 0
            continue
        if line.startswith("+") and current:
            added = line[1:].strip()
            markers = comment_marker(current)
            if markers and added.startswith(markers) and not any(m in added for m in ALLOWED_MARKERS):
                problems.append(
                    f"{current}:{line_no}: new comment. Delete it, or turn the constraint into a type, test or "
                    "lint rule (correction-to-check skill)."
                )
            line_no += 1
        elif line.startswith(" "):
            line_no += 1
    return problems


def find_oversized(files: list[Path], root: Path, max_lines: int, exclude: tuple[str, ...] = ()) -> list[str]:
    problems = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        if path.suffix not in SOURCE_FILES or any(fnmatch.fnmatch(rel, g) for g in exclude):
            continue
        with path.open("rb") as handle:
            count = sum(1 for _ in handle)
        if count > max_lines:
            problems.append(f"{rel}: {count} lines, limit {max_lines}. Split it by responsibility into smaller modules.")
    return problems


def options(args: list[str], allowed: set[str]) -> tuple[dict[str, str], list[str]]:
    found: dict[str, str] = {}
    exclude: list[str] = []
    while args:
        if args[0] not in allowed | {"--exclude"} or len(args) < 2:
            raise ValueError(f"unknown option {args[0]}; allowed: {', '.join(sorted(allowed | {'--exclude'}))} VALUE")
        if args[0] == "--exclude":
            exclude.append(args[1])
        else:
            found[args[0]] = args[1]
        args = args[2:]
    return found, exclude


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in {"banned", "comments", "size"}:
        print(__doc__)
        return 2
    if argv[0] == "banned":
        if not RULES_FILE.exists():
            return 0
        root = Path.cwd()
        files = paths_from_stdin(sys.stdin.read(), root) if argv[1:] == ["--stdin"] else iter_files(root, argv[1:])
        problems = find_banned(parse_rules(RULES_FILE.read_text(encoding="utf-8")), files, root)
    elif argv[0] == "size":
        try:
            found, exclude = options(argv[1:], {"--max-lines"})
            limit = int(found.get("--max-lines", "400"))
        except ValueError as err:
            print(f"size: {err}", file=sys.stderr)
            return 2
        root = Path.cwd()
        problems = find_oversized(paths_from_stdin(sys.stdin.read(), root), root, limit, tuple(exclude))
    else:
        try:
            _found, exclude = options(argv[1:], set())
        except ValueError as err:
            print(f"comments: {err}", file=sys.stderr)
            return 2
        problems = find_new_comments(sys.stdin.read(), tuple(exclude))
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
