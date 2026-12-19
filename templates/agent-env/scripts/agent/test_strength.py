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
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutants  # noqa: E402
import report_runner  # noqa: E402
from mutation_runner import (KILLED, NOT_RUN, SURVIVED, Result, git, run_builtin, run_shell,  # noqa: E402,F401
                             workspace, write_stamped)
from report_runner import line_ranges, parse_report, read_report, report_command  # noqa: E402,F401
from strength_profile import (Config, ProfileError, clean, inside_root, matches, parse_accepted,  # noqa: E402
                              parse_config)

GENERIC_NAMES = {"index", "main", "mod", "__init__", "route", "routes", "handler", "handlers", "controller",
                 "server", "app", "api", "schema", "schemas", "page", "views"}
PLAIN = ("--no-ext-diff", "--no-textconv", "--text", "--no-color", "--no-renames")
NEAR = 5
COMMENT_LINE = re.compile(r"^\s*(#|//|/\*|\*)")
SHOWN = 40
MAX_FILE_BYTES = 2_000_000


HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.M)


def hunks(diff: str) -> list[tuple[int, int, int]]:
    return [(int(m.group(2)), int(m.group(3) or 1), int(m.group(1) or 1)) for m in HUNK.finditer(diff)]


def parse_hunks(diff: str) -> set[int]:
    return {n for start, count, _ in hunks(diff) for n in range(start, start + count)}


def near_lines(diff: str, radius: int = NEAR, shrinking: bool = False) -> set[int]:
    return {n for start, count, removed in hunks(diff) if removed > count or not shrinking
            for n in range(max(1, start - radius), start + max(count, 1) + radius)}


def drop_accepted(pool: list, texts: dict, accepted: set) -> tuple[list, list[str]]:
    problems = []
    for path, before, _after in sorted(accepted):
        rows = [row.strip() for row in texts[path].split("\n")] if path in texts else []
        if rows.count(before) != 1:
            problems.append(f"FAIL .agent/mutation-accepted: {clean(path, 80)} has {rows.count(before)} lines `{clean(before, 60)}`, "
                            "needs exactly 1: remove or update the entry")
    paths = {path for path, _, _ in accepted}
    rows = {path: texts[path].split("\n") for path in paths if path in texts}
    kept = []
    for m in pool:
        row = rows[m.path][m.line - 1] if m.path in rows else ""
        after = (row[: m.column] + m.replacement + row[m.column + len(m.original):]).strip()
        if (m.path, row.strip(), after) not in accepted:
            kept.append(m)
    return kept, problems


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


def judge(results: list, cfg: Config) -> tuple[bool, list[str]]:
    if not results:
        return True, ["nothing to mutate on the changed lines"]
    ok, report = True, []
    unrun = sum(1 for r in results if r.status == NOT_RUN)
    if unrun:
        ok = False
        report.append(f"FAIL {unrun} of {len(results)} mutants did not run within time-budget ({cfg.time_budget}s): "
                      "raise time-budget, lower max-mutants or speed up the tests")
    ran = [r for r in results if r.status != NOT_RUN]
    for label, group, bar in (("invariants", [r for r in ran if r.invariant], cfg.invariant_threshold),
                              ("changed code", [r for r in ran if not r.invariant], cfg.threshold)):
        if not group:
            continue
        killed = sum(1 for r in group if r.status == KILLED)
        score = killed * 100 // len(group)
        passed = score >= bar
        ok = ok and passed
        report.append(f"{'ok  ' if passed else 'FAIL'} {label}: {killed}/{len(group)} killed ({score}%, needs {bar}%)")
    report += [f"survived {clean(r.mutant.describe())}" for r in ran if r.status == SURVIVED]
    return ok, report


def read_source(root: Path, rel: str) -> str:
    parts = PurePosixPath(rel).parts
    if any(root.joinpath(*parts[: i + 1]).is_symlink() for i in range(len(parts))):
        raise ProfileError(f"{clean(rel)} is a symlink: mutation testing refuses it")
    path = inside_root(root, rel)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ProfileError(f"{clean(rel)} is over {MAX_FILE_BYTES} bytes")
    return path.read_bytes().decode("utf-8")


def names_module(text: str, name: str, test_path: str) -> bool:
    if re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", PurePosixPath(test_path).stem):
        return True
    n = re.escape(name)
    reference = re.compile(rf"\b(?:import|from|require|use|include)\b.*\b{n}\b|[\"'/.]{n}(?:\.\w+)?[\"'/]")
    return any(reference.search(row) and not COMMENT_LINE.match(row) for row in text.split("\n"))


def missing_property_tests(changed: list, cfg: Config, tests: dict) -> list[str]:
    markers = [re.compile(m) for m in cfg.property_markers]
    proving = {path: text for path, text in tests.items() if any(m.search(text) for m in markers)}
    missing = []
    for path in changed:
        if not matches(path, cfg.boundary) or matches(path, cfg.test):
            continue
        p = PurePosixPath(path)
        name = p.parent.name if p.stem.lower() in GENERIC_NAMES and p.parent.name else p.stem
        if not any(names_module(text, name, test) for test, text in proving.items()):
            missing.append(path)
    return missing


def resolve_base(explicit: str | None, root: Path) -> str:
    candidates = [explicit] if explicit else [os.environ.get("AGENT_BASE", "")]
    if not candidates[0]:
        ref = os.environ.get("GITHUB_BASE_REF", "")
        candidates = ([f"origin/{ref}"] if ref else []) + ["origin/HEAD", "origin/main", "origin/master"]
    for ref in filter(None, candidates):
        try:
            return git("merge-base", "HEAD", git("rev-parse", "--verify", "-q", f"{ref}^{{commit}}", root=root).strip(), root=root).strip()
        except subprocess.CalledProcessError:
            continue
    raise ProfileError("no base branch found: set AGENT_BASE (for example origin/main) or pass --base")


def changed_lines(base: str, root: Path) -> dict:
    changed = {}
    for path in filter(None, git("diff", *PLAIN, "-z", "--name-only", "--diff-filter=d", base, "--", root=root).split("\0")):
        changed[path] = parse_hunks(git("diff", *PLAIN, "-U0", base, "--", path, root=root))
    for path in filter(None, git("ls-files", "-z", "--others", "--exclude-standard", root=root).split("\0")):
        file = root / path
        if file.is_file() and not file.is_symlink():
            count = file.read_bytes().count(b"\n") + 1
            changed[path] = set(range(1, count + 1))
    return changed


def targets(cfg: Config, changed: dict) -> dict:
    source = cfg.source or ("*",)
    return {p: lines for p, lines in changed.items()
            if matches(p, cfg.invariant) or (lines and matches(p, source) and not matches(p, cfg.test))}


def compiling(path: str, text: str) -> list:
    found = mutants.sites(path, text)
    if mutants.language(path) != "python":
        return found
    try:
        compile(text, path, "exec")
    except (SyntaxError, ValueError):
        return found
    ok = []
    for m in found:
        try:
            compile(m.apply(text), path, "exec")
            ok.append(m)
        except (SyntaxError, ValueError):
            continue
    return ok


def mutate(cfg: Config, root: Path, base: str) -> tuple[bool, list[str]]:
    cfg.require_runner()
    if not cfg.stated("invariant"):
        raise ProfileError("list key invariants in .agent/test-strength (invariant: <glob>), or write invariant: none")
    changed = targets(cfg, changed_lines(base, root))
    if cfg.runner == "report":
        shrunk = {p for p in changed if matches(p, cfg.invariant)
                  and near_lines(git("diff", *PLAIN, "-U0", base, "--", p, root=root), shrinking=True)}
        return report_runner.run(cfg, root, changed, judge, shrunk)
    problems = [f"FAIL invariant file {clean(p, 80)} has no builtin mutator: use runner: report"
                for p in changed if matches(p, cfg.invariant) and not mutants.supported(p)]
    texts = {p: read_source(root, p) for p in changed if mutants.supported(p)}
    pool, notes = [], []
    for path, text in texts.items():
        planted = [m for m in compiling(path, text) if m.line in changed[path]]
        if matches(path, cfg.invariant) and mutants.has_code(path, text):
            diff = git("diff", *PLAIN, "-U0", base, "--", path, root=root)
            near = near_lines(diff) if not planted else near_lines(diff, shrinking=True)
            extra = [m for m in compiling(path, text) if m.line in near and m.line not in changed[path]]
            if extra:
                notes.append(f"{clean(path, 80)}: invariant lost or changed lines, so the lines around them were mutated too")
            planted += extra
            if not planted:
                problems.append(f"FAIL invariant file {clean(path, 80)} changed with nothing the gate can mutate: a human must check it")
        pool += planted
    accepted_file = root / ".agent/mutation-accepted"
    if accepted_file.is_file():
        accepted = parse_accepted(accepted_file.read_text(encoding="utf-8"))
        all_texts = {**{p: read_source(root, p) for p, _, _ in accepted if (root / p).is_file()}, **texts}
        before = len(pool)
        pool, stale = drop_accepted(pool, all_texts, accepted)
        problems += stale
        if before > len(pool):
            notes.append(f"accepted as equivalent: {before - len(pool)} mutants listed in .agent/mutation-accepted")
    chosen, capped = pick(pool, cfg)
    ok, report = judge(run_builtin(cfg, chosen, texts, root), cfg)
    skipped = sorted(p for p in changed if not mutants.supported(p))
    if capped:
        notes.append(f"not mutated: {capped} mutants over max-mutants, spread evenly")
    if skipped:
        notes.append(f"no builtin mutator (use runner: report): {', '.join(clean(p, 80) for p in skipped[:10])}")
    return ok and not problems, problems + report + notes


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
