"""The report runner: any mutation tool that writes a mutation-testing-elements JSON report.

run() deletes any old report, runs report-command without a shell (the {mutate}
placeholder becomes the changed line ranges, one argument), fails on a non-zero exit,
and reads the fresh report. Mutants on changed lines are judged; Ignored mutants count
as survivors, so in-source disable comments cannot hide one.
"""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path

import mutants
from mutation_runner import KILLED, NOT_RUN, SURVIVED, Result, run_shell
from strength_profile import Config, ProfileError, clean, inside_root, matches

REPORT_STATUS = {"Killed": KILLED, "Timeout": KILLED, "Survived": SURVIVED, "NoCoverage": SURVIVED, "Ignored": SURVIVED,
                 "Pending": NOT_RUN}
INVALID = {"CompileError", "RuntimeError"}
MAX_REPORT_BYTES = 50_000_000


def line_ranges(lines: set[int]) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for n in sorted(lines):
        if ranges and ranges[-1][1] + 1 == n:
            ranges[-1] = (ranges[-1][0], n)
        else:
            ranges.append((n, n))
    return ranges


def report_command(template: str, changed: dict) -> list[str]:
    argv = shlex.split(template)
    if not any("{mutate}" in token for token in argv):
        raise ProfileError("report-command must contain {mutate}, the changed line ranges")
    spans = ",".join(",".join(f"{path}:{a}-{b}" for a, b in line_ranges(changed[path])) or path for path in sorted(changed))
    return [token.replace("{mutate}", spans) for token in argv]


def report_mutants(data, root: Path | None = None) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise ProfileError("mutation report has no files object")
    found: dict = {}
    for path, entry in data["files"].items():
        rel = os.path.relpath(path, root) if root and os.path.isabs(path) else path
        if not isinstance(entry, dict) or not isinstance(entry.get("mutants"), list):
            raise ProfileError(f"mutation report entry for {clean(rel)} has no mutants list")
        rows = found.setdefault(rel, [])
        for item in entry["mutants"]:
            raw = item.get("status") if isinstance(item, dict) else None
            if raw in INVALID:
                continue
            if raw not in REPORT_STATUS:
                raise ProfileError(f"mutation report has a mutant in {clean(rel)} with unknown status {clean(str(raw), 40)}")
            status, line = REPORT_STATUS[raw], report_line(item)
            if line is not None:
                rows.append((line, status, str(item.get("replacement", "")), str(item.get("mutatorName", "mutant"))))
    return found


def parse_report(data, changed: dict, cfg: Config, root: Path | None = None, whole=()) -> list:
    results = []
    for rel, rows in report_mutants(data, root).items():
        for line, status, replacement, operator in rows:
            if line in changed.get(rel, ()) or rel in whole:
                results.append(Result(mutants.Mutant(rel, line, 0, "", replacement, operator), matches(rel, cfg.invariant), status))
    return results


def report_line(item: dict) -> int | None:
    start = (item.get("location") or {}).get("start") if isinstance(item.get("location"), dict) else None
    line = start.get("line") if isinstance(start, dict) else None
    return line if isinstance(line, int) else None


def read_report(root: Path, rel: str):
    path = inside_root(root, rel)
    if not path.is_file() or path.stat().st_size > MAX_REPORT_BYTES:
        raise ProfileError(f"mutation report {clean(rel)} is missing or over {MAX_REPORT_BYTES} bytes")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise ProfileError(f"mutation report {clean(rel)} is not valid JSON: {clean(str(error))}") from error


def run(cfg: Config, root: Path, changed: dict, judge, shrunk=frozenset()) -> tuple[bool, list[str]]:
    if not changed:
        return judge([], cfg)
    asked = {p: (set() if p in shrunk else lines) for p, lines in changed.items()}
    report = inside_root(root, cfg.report_file)
    if report.is_file() or report.is_symlink():
        report.unlink()
    code, tail = run_shell(report_command(cfg.report_command, asked), root, cfg.time_budget)
    if code is None:
        return False, [f"FAIL report-command ran past time-budget ({cfg.time_budget}s)"]
    if code != 0:
        return False, [f"FAIL report-command exited {code}: {clean(tail[-600:], 600)}"]
    data = read_report(root, cfg.report_file)
    known = report_mutants(data, root)
    if not any(p in known for p in changed):
        return False, [f"FAIL the report has no entry for any changed file ({clean(', '.join(sorted(changed)[:3]), 120)}): "
                       "check its paths are relative to the repo root"]
    whole = {p for p in changed if matches(p, cfg.invariant) and p in known
             and (p in shrunk or not any(line in changed[p] for line, *_ in known[p]))}
    results = parse_report(data, changed, cfg, root, whole)
    problems = [f"FAIL invariant file {clean(p, 80)} changed with nothing the gate can mutate: a human must check it"
                for p in sorted(changed) if matches(p, cfg.invariant) and not known.get(p)]
    ok, lines = judge(results, cfg)
    return ok and not problems, problems + lines
