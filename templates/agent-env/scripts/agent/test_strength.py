"""Tests that prove themselves, on the lines a PR changes.

mutate      [--config F] [--base REF]  Plant mutants in changed lines and fail when the
                                       tests kill fewer than the profile's threshold.
boundaries  [--config F] [--base REF]  Fail when a changed input-boundary file has no
                                       property or fuzz test that names it.

The profile is .agent/test-strength ("key: value" lines). The builtin runner mutates
Python and C-family files in a throwaway copy of the repo; the report runner runs any
tool that writes a mutation-testing-elements JSON report (Stryker and others).
Evidence goes to .agent/evidence/mutation.md. Exit 0 pass, 1 fail, 2 profile error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutants  # noqa: E402
from mutation_runner import (KILLED, NOT_RUN, SURVIVED, Result, git, run_builtin, run_shell,  # noqa: E402,F401
                             workspace, write_stamped)
from strength_profile import (Config, ProfileError, clean, matches, parse_accepted,  # noqa: E402
                              parse_config)

GENERIC_NAMES = {"index", "main", "mod", "__init__", "route", "routes", "handler", "handlers", "controller",
                 "server", "app", "api", "schema", "schemas", "page", "views"}
REPORT_STATUS = {"Killed": KILLED, "Timeout": KILLED, "Survived": SURVIVED, "NoCoverage": SURVIVED}
SHOWN = 40
MAX_FILE_BYTES = 2_000_000
MAX_REPORT_BYTES = 50_000_000


def parse_hunks(diff: str) -> set[int]:
    lines: set[int] = set()
    for match in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", diff, re.M):
        start, count = int(match.group(1)), int(match.group(2) or 1)
        lines.update(range(start, start + count))
    return lines


def line_ranges(lines: set[int]) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for n in sorted(lines):
        if ranges and ranges[-1][1] + 1 == n:
            ranges[-1] = (ranges[-1][0], n)
        else:
            ranges.append((n, n))
    return ranges


def drop_accepted(pool: list, texts: dict, accepted: set) -> list:
    kept = []
    for m in pool:
        before = texts[m.path].splitlines()[m.line - 1].strip()
        after = m.apply(texts[m.path]).splitlines()[m.line - 1].strip()
        if (m.path, before, after) not in accepted:
            kept.append(m)
    return kept


def pick(pool: list, cfg: Config) -> tuple[list, int]:
    first = [m for m in pool if matches(m.path, cfg.invariant)]
    rest = [m for m in pool if not matches(m.path, cfg.invariant)]
    if len(first) > cfg.max_mutants:
        raise ProfileError(f"{len(first)} invariant mutants but max-mutants is {cfg.max_mutants}: split the PR or raise max-mutants")
    slots = cfg.max_mutants - len(first)
    if len(rest) > slots:
        rest = [rest[i * len(rest) // slots] for i in range(slots)] if slots else []
    chosen = first + rest
    return chosen, len(pool) - len(chosen)


def judge(results: list, cfg: Config, planned: int) -> tuple[bool, list[str]]:
    if planned == 0:
        return True, ["nothing to mutate on the changed lines"]
    ok, report = True, []
    ran = [r for r in results if r.status != NOT_RUN]
    unrun_invariants = sum(1 for r in results if r.invariant and r.status == NOT_RUN)
    if unrun_invariants:
        ok = False
        report.append(f"FAIL {unrun_invariants} invariant mutants did not run: raise time-budget or split the PR")
    needed = min(cfg.min_mutants, planned)
    if len(ran) < needed:
        ok = False
        report.append(f"FAIL only {len(ran)} mutants ran, min-mutants needs {needed}: raise time-budget")
    for label, group, bar in (("invariants", [r for r in ran if r.invariant], cfg.invariant_threshold),
                              ("changed code", [r for r in ran if not r.invariant], cfg.threshold)):
        if not group:
            continue
        killed = sum(1 for r in group if r.status == KILLED)
        score = killed * 100 // len(group)
        passed = score >= bar
        ok = ok and passed
        report.append(f"{'ok  ' if passed else 'FAIL'} {label}: {killed}/{len(group)} killed ({score}%, needs {bar}%)")
    if len(ran) < len(results):
        report.append(f"not run: {len(results) - len(ran)} (time-budget)")
    survivors = [r for r in ran if r.status == SURVIVED]
    report += [f"survived {clean(r.mutant.describe())}" for r in survivors]
    return ok, report


def report_command(template: str, changed: dict) -> str:
    if "{mutate}" not in template:
        raise ProfileError("report-command must contain {mutate}, the changed line ranges")
    spans = [f"{path}:{a}-{b}" for path in sorted(changed) for a, b in line_ranges(changed[path])]
    return template.replace("{mutate}", shlex.quote(",".join(spans)))


def parse_report(data, changed: dict, cfg: Config, root: Path | None = None) -> list:
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise ProfileError("mutation report has no files object")
    results = []
    for path, entry in data["files"].items():
        rel = os.path.relpath(path, root) if root and os.path.isabs(path) else path
        if not isinstance(entry, dict) or not isinstance(entry.get("mutants"), list):
            raise ProfileError(f"mutation report entry for {clean(rel)} has no mutants list")
        for item in entry["mutants"]:
            status = REPORT_STATUS.get(item.get("status")) if isinstance(item, dict) else None
            line = report_line(item) if status else None
            if line is None or line not in changed.get(rel, ()):
                continue
            m = mutants.Mutant(rel, line, 0, "", str(item.get("replacement", "")), str(item.get("mutatorName", "mutant")))
            results.append(Result(m, matches(rel, cfg.invariant), status))
    return results


def report_line(item: dict) -> int | None:
    start = (item.get("location") or {}).get("start") if isinstance(item.get("location"), dict) else None
    line = start.get("line") if isinstance(start, dict) else None
    return line if isinstance(line, int) else None


def inside_root(root: Path, rel: str) -> Path:
    path = root / rel
    real = path.resolve()
    if not real.is_relative_to(root.resolve()):
        raise ProfileError(f"{clean(rel)} must be inside the repository")
    return path


def read_report(root: Path, rel: str):
    path = inside_root(root, rel)
    if not path.is_file() or path.stat().st_size > MAX_REPORT_BYTES:
        raise ProfileError(f"mutation report {clean(rel)} is missing or over {MAX_REPORT_BYTES} bytes")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise ProfileError(f"mutation report {clean(rel)} is not valid JSON: {clean(str(error))}") from error


def read_source(root: Path, rel: str) -> str:
    parts = PurePosixPath(rel).parts
    if any(root.joinpath(*parts[: i + 1]).is_symlink() for i in range(len(parts))):
        raise ProfileError(f"{clean(rel)} is a symlink: mutation testing refuses it")
    path = inside_root(root, rel)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ProfileError(f"{clean(rel)} is over {MAX_FILE_BYTES} bytes")
    return path.read_text(encoding="utf-8")


def missing_property_tests(changed: list, cfg: Config, tests: dict) -> list[str]:
    markers = [re.compile(m) for m in cfg.property_markers]
    proving = [text for text in tests.values() if any(m.search(text) for m in markers)]
    missing = []
    for path in changed:
        if not matches(path, cfg.boundary) or matches(path, cfg.test):
            continue
        p = PurePosixPath(path)
        name = p.parent.name if p.stem.lower() in GENERIC_NAMES and p.parent.name else p.stem
        if not any(re.search(rf"\b{re.escape(name)}\b", text) for text in proving):
            missing.append(path)
    return missing


def resolve_base(explicit: str | None, root: Path) -> str:
    candidates = [explicit] if explicit else [os.environ.get("AGENT_BASE", "")]
    if not candidates[0]:
        ref = os.environ.get("GITHUB_BASE_REF", "")
        candidates = ([f"origin/{ref}"] if ref else []) + ["origin/HEAD", "origin/main", "origin/master"]
    for ref in candidates:
        if ref and subprocess.run(["git", "rev-parse", "--verify", "-q", f"{ref}^{{commit}}"], cwd=root,
                                  capture_output=True).returncode == 0:
            return git("merge-base", "HEAD", ref, root=root).strip()
    raise ProfileError("no base branch found: set AGENT_BASE (for example origin/main) or pass --base")


def changed_lines(base: str, root: Path) -> dict:
    changed = {}
    for path in filter(None, git("diff", "-z", "--name-only", "--no-renames", "--diff-filter=d", base, "--", root=root).split("\0")):
        lines = parse_hunks(git("diff", "--no-ext-diff", "--no-color", "-U0", base, "--", path, root=root))
        if lines:
            changed[path] = lines
    for path in filter(None, git("ls-files", "-z", "--others", "--exclude-standard", root=root).split("\0")):
        file = root / path
        if file.is_file() and not file.is_symlink():
            count = file.read_bytes().count(b"\n") + 1
            changed[path] = set(range(1, count + 1))
    return changed


def mutate(cfg: Config, root: Path, base: str) -> tuple[bool, list[str]]:
    cfg.require_runner()
    if not cfg.stated("invariant"):
        raise ProfileError("list key invariants in .agent/test-strength (invariant: <glob>), or write invariant: none")
    source = cfg.source or ("*",)
    changed = {p: lines for p, lines in changed_lines(base, root).items()
               if matches(p, source) and not matches(p, cfg.test)}
    if cfg.runner == "report":
        if not changed:
            return judge([], cfg, 0)
        code, tail = run_shell(report_command(cfg.report_command, changed), root, cfg.time_budget)
        if code is None:
            return False, [f"FAIL report-command ran past time-budget ({cfg.time_budget}s)"]
        results = parse_report(read_report(root, cfg.report_file), changed, cfg, root)
        return judge(results, cfg, len(results))
    texts = {p: read_source(root, p) for p in changed if mutants.supported(p)}
    pool = [m for p, text in texts.items() for m in mutants.sites(p, text) if m.line in changed[p]]
    accepted_file = root / ".agent/mutation-accepted"
    if accepted_file.is_file():
        pool = drop_accepted(pool, texts, parse_accepted(accepted_file.read_text(encoding="utf-8")))
    chosen, capped = pick(pool, cfg)
    ok, report = judge(run_builtin(cfg, chosen, texts, root), cfg, len(chosen))
    skipped = sorted(p for p in changed if not mutants.supported(p))
    if capped:
        report.append(f"not mutated: {capped} mutants over max-mutants, spread evenly")
    if skipped:
        report.append(f"no builtin mutator (use runner: report): {', '.join(clean(p, 80) for p in skipped[:10])}")
    return ok, report


def boundaries(cfg: Config, root: Path, base: str) -> tuple[bool, list[str]]:
    if not cfg.stated("boundary"):
        raise ProfileError("list input boundaries in .agent/test-strength (boundary: <glob>), or write boundary: none")
    changed = sorted(changed_lines(base, root))
    tests = {}
    for rel in filter(None, git("ls-files", "-z", "-co", "--exclude-standard", root=root).split("\0")):
        path = root / rel
        if matches(rel, cfg.test) and path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_FILE_BYTES:
            tests[rel] = path.read_text(encoding="utf-8", errors="replace")
    missing = missing_property_tests(changed, cfg, tests)
    if not missing:
        return True, ["ok   every changed input boundary has a property or fuzz test"]
    return False, [f"FAIL {clean(p)}: add a property or fuzz test that names it (fast-check, Hypothesis, go test -fuzz, proptest)"
                   for p in missing]


def write_evidence(root: Path, command: str, ok: bool, report: list[str]) -> None:
    folder = root / os.environ.get("AGENT_EVIDENCE_DIR", ".agent/evidence")
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f"# Test strength: {command}", "", f"result: {'pass' if ok else 'fail'}", ""] + [f"- {line}" for line in report]
    (folder / f"{'mutation' if command == 'mutate' else 'property-tests'}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="test_strength.py", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("mutate", "boundaries"))
    parser.add_argument("--config", default=".agent/test-strength")
    parser.add_argument("--base")
    args = parser.parse_args(argv)
    try:
        root = Path(git("rev-parse", "--show-toplevel", root=Path.cwd()).strip())
        cfg = parse_config(inside_root(root, args.config).read_text(encoding="utf-8"))
        run = mutate if args.command == "mutate" else boundaries
        ok, report = run(cfg, root, resolve_base(args.base, root))
    except (ProfileError, OSError, UnicodeDecodeError, ValueError, subprocess.CalledProcessError) as error:
        print(f"test-strength: {clean(str(error), 2000)}")
        return 2
    write_evidence(root, args.command, ok, report)
    print("\n".join(report[:SHOWN]))
    if len(report) > SHOWN:
        print(f"... {len(report) - SHOWN} more lines in .agent/evidence/")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
