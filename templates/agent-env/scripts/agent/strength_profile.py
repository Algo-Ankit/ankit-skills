"""The repo's test-strength profile: .agent/test-strength and .agent/mutation-accepted.

Plain standard library only: no subprocess, no network.
"""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass
from pathlib import Path

LISTS = {"source", "test", "invariant", "boundary", "share", "property-marker", "test-for"}
NUMBERS = {"threshold", "invariant-threshold", "max-mutants", "time-budget", "jobs"}
TEXTS = {"runner", "test-command", "report-command", "report-file"}
DEFAULT_TESTS = ("tests/*", "test/*", "**/__tests__/*", "*.test.*", "*.spec.*", "*_test.*", "test_*.py", "*/test_*.py")
PROPERTY_MARKERS = (r"\bfc\.(?:assert|property|asyncProperty)\(", r"@given\(", r"\bfunc Fuzz\w*\(\w+ \*testing\.F\)",
                    r"\bproptest!", r"\bquickcheck!|#\[quickcheck\]", r"\bfuzz_target!", r"@Property\b", r"@FuzzTest\b",
                    r"\bforAll\(", r"\bcheck all\b")


class ProfileError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    runner: str = "builtin"
    test_command: str = ""
    report_command: str = ""
    report_file: str = "reports/mutation/mutation.json"
    threshold: int = 80
    invariant_threshold: int = 100
    max_mutants: int = 60
    time_budget: int = 300
    jobs: int = 0
    test_for: tuple = ()
    source: tuple = ()
    test: tuple = DEFAULT_TESTS
    invariant: tuple = ()
    boundary: tuple = ()
    share: tuple = ()
    property_markers: tuple = PROPERTY_MARKERS
    seen: frozenset = frozenset()

    def stated(self, key: str) -> bool:
        return key in self.seen

    def require_runner(self) -> None:
        needed = ("test-command",) if self.runner == "builtin" else ("report-command", "report-file")
        for key in needed:
            if not getattr(self, key.replace("-", "_")):
                raise ProfileError(f"set {key} in .agent/test-strength for the {self.runner} runner")


def parse_config(text: str) -> Config:
    fields: dict = {}
    lists: dict = {}
    seen = set()
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or not key:
            raise ProfileError(f".agent/test-strength:{number}: expected key: value")
        if key not in LISTS | NUMBERS | TEXTS:
            raise ProfileError(f".agent/test-strength:{number}: unknown key {key}")
        if "<fill in>" in value:
            raise ProfileError(f".agent/test-strength:{number}: fill in {key} for this repo")
        seen.add(key)
        if key in LISTS:
            lists.setdefault(key, [])
            if value != "none":
                lists[key].append(value)
        else:
            fields[key.replace("-", "_")] = parse_number(key, value, number) if key in NUMBERS else value
    if fields.get("runner", "builtin") not in ("builtin", "report"):
        raise ProfileError(".agent/test-strength: runner is builtin or report")
    for key, values in lists.items():
        if key == "property-marker":
            fields["property_markers"] = PROPERTY_MARKERS + tuple(values)
        elif key == "test-for":
            fields["test_for"] = tuple(split_test_for(v) for v in values)
        else:
            fields[key] = tuple(values)
    fields.setdefault("jobs", default_jobs(os.cpu_count()))
    return Config(**fields, seen=frozenset(seen))


def default_jobs(cpus: int | None) -> int:
    return min(4, cpus or 1)


def parse_number(key: str, value: str, number: int) -> int:
    if not re.fullmatch(r"\d{1,6}", value):
        raise ProfileError(f".agent/test-strength:{number}: {key} must be a whole number")
    parsed = int(value)
    if key.endswith("threshold") and parsed > 100:
        raise ProfileError(f".agent/test-strength:{number}: {key} is a percentage, 0 to 100")
    if key == "jobs" and not 1 <= parsed <= 64:
        raise ProfileError(f".agent/test-strength:{number}: jobs is 1 to 64")
    return parsed


def split_test_for(value: str) -> tuple[str, str]:
    glob, sep, command = value.partition(" = ")
    if not sep:
        raise ProfileError(f".agent/test-strength: test-for is \"<glob> = <command>\", got: {clean(value)}")
    return glob.strip(), command.strip()


def matches(path: str, globs) -> bool:
    return any(fnmatch.fnmatch(path, g) for g in globs)


def parse_accepted(text: str) -> set[tuple[str, str, str]]:
    accepted = set()
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) != 4 or not parts[3].strip():
            raise ProfileError(f".agent/mutation-accepted:{number}: expected 4 tab-separated fields (path, line, mutated line, reason)")
        accepted.add((parts[0], parts[1].strip(), parts[2].strip()))
    return accepted


def clean(value: str, limit: int = 160) -> str:
    flat = re.sub(r"[\x00-\x1f\x7f]+", " ", value)
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


def inside_root(root: Path, rel: str) -> Path:
    path = root / rel
    real = path.resolve()
    if not real.is_relative_to(root.resolve()):
        raise ProfileError(f"{clean(rel)} must be inside the repository")
    return path
