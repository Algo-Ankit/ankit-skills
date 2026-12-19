"""Design gates: block slop a tool can see, with limits from the project's own profile.

design_gate.py CHECK --stdin [--base-dir DIR]   NUL-separated repo paths on stdin (git ls-files -z -co --exclude-standard)
  complexity    function lines, cyclomatic complexity, parameters and nesting (Python exactly, brace languages by scan)
  duplication   blocks of min-duplicate-lines or more normalized lines that appear twice
  boundaries    imports that break a rule in .agent/boundaries, and import cycles
  dead-code     top-level functions, classes and exports that nothing in the repo names
  baseline      print every current problem as .agent/design-baseline lines, for a human to commit
Limits: .agent/design-limits. Known debt: .agent/design-baseline (may only shrink).
--base-dir holds the base branch's design-limits, design-baseline and boundaries: looser limits,
a grown baseline or a removed boundary rule fail. Limits the base lacks are compared with the defaults; a baseline the
base lacks is being adopted and is not compared, and these paths are in .agent/sensitive-paths, so that PR gets the
full review. design-check.sh fills the folder.

Plain standard library only: no subprocess, no network.
"""
from __future__ import annotations

import fnmatch
import sys
from dataclasses import dataclass
from pathlib import Path

import design_dead
import design_deps
import design_dupes
import design_functions
import design_limits

CHECKS = {
    "complexity": {"function-lines", "complexity", "params", "nesting", "parse"},
    "duplication": {"duplication"},
    "boundaries": {"boundary", "cycle"},
    "dead-code": {"dead-code"},
}
SKIP_DIRS = {".git", "node_modules", "dist", "build", ".venv", "venv", "vendor", ".agent", "__pycache__", ".next", "coverage"}
SOURCE = {".py"} | design_functions.BRACE_LANGS
MAX_BYTES = 1024 * 1024
AGENT = Path(".agent")


def read_optional(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


@dataclass(frozen=True)
class Repo:
    texts: dict[str, str]
    oversize: tuple[str, ...]


def _wanted(rel: str, exclude: tuple[str, ...]) -> bool:
    parts = Path(rel).parts
    if not rel or Path(rel).is_absolute() or ".." in parts or (len(parts) > 1 and parts[0] in SKIP_DIRS):
        return False
    return not any(fnmatch.fnmatch(rel, glob) for glob in exclude)


def _target(path: Path, root: Path) -> Path | None:
    if not path.is_symlink():
        return path if path.is_file() else None
    target = path.resolve()
    return target if target.is_file() and root.resolve() in target.parents else None


def _decode(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8", errors="replace" if path.suffix in SOURCE else "strict")
    except (UnicodeDecodeError, OSError):
        return None


def _classify(rel: str, root: Path) -> str | None:
    path = root / rel
    target = _target(path, root)
    if Path(rel).suffix in SOURCE and (path.is_symlink() or path.exists()):
        if target is None or target.stat().st_size > MAX_BYTES:
            raise OSError(rel)
    if target is None or target.stat().st_size > MAX_BYTES:
        return None
    return _decode(target)


def repo_texts(raw: str, root: Path, exclude: tuple[str, ...]) -> Repo:
    texts, unreadable = {}, []
    for rel in (r for r in sorted(set(raw.split("\0"))) if _wanted(r, exclude)):
        try:
            text = _classify(rel, root)
        except OSError:
            unreadable.append(rel)
            continue
        if text is not None:
            texts[rel] = text
    return Repo(texts, tuple(unreadable))


def _oversize(rel: str) -> design_limits.Problem:
    return design_limits.Problem("parse", rel, 1, "parse", 1, 0,
                                 "is over 1 MiB or a symlink that leaves the repo, so it cannot be measured. "
                                 "Split it or replace the link, or a human adds it to exclude.")


def find(check: str, repo: Repo, limits: design_limits.Limits, rules) -> list[design_limits.Problem]:
    texts = repo.texts
    sources = {rel: text for rel, text in texts.items() if Path(rel).suffix in SOURCE}
    if check == "complexity":
        found = [p for rel in sorted(sources) for p in design_functions.function_problems(rel, sources[rel], limits)]
        return found + [_oversize(rel) for rel in repo.oversize]
    if check == "duplication":
        return design_dupes.duplicate_problems(sources, limits)
    if check == "boundaries":
        return design_deps.boundary_problems(sources, rules, limits.aliases)
    return design_dead.dead_problems(sources, limits, texts)


def ratchet(base_dir: Path, check: str, limits, baseline: dict, rules) -> list[str]:
    problems = design_limits.loosened(limits, design_limits.parse_limits(read_optional(base_dir / "design-limits")))
    if (base_dir / "design-baseline").is_file():
        base = design_limits.parse_baseline(read_optional(base_dir / "design-baseline"))
        mine = {k: v for k, v in baseline.items() if k[0] in CHECKS[check]}
        problems += design_limits.baseline_growth(mine, base)
    if check == "boundaries":
        kept = set(rules)
        problems += [f".agent/boundaries: boundary rule removed ({r.source} must not import {r.target}). "
                     "A human changes boundaries on the default branch."
                     for r in design_deps.parse_rules(read_optional(base_dir / "boundaries")) if r not in kept]
    return problems


def parse_args(argv: list[str]) -> tuple[str, Path | None]:
    if not argv or argv[0] not in set(CHECKS) | {"baseline"} or "--stdin" not in argv[1:]:
        raise ValueError("usage")
    rest = [a for a in argv[1:] if a != "--stdin"]
    if not rest:
        return argv[0], None
    if len(rest) != 2 or rest[0] != "--base-dir":
        raise ValueError("usage")
    return argv[0], Path(rest[1])


def load(check: str, base_dir: Path | None) -> tuple[design_limits.Limits, dict, list, list[str]]:
    limits = design_limits.parse_limits(read_optional(AGENT / "design-limits"))
    baseline = design_limits.parse_baseline(read_optional(AGENT / "design-baseline"))
    rules = design_deps.parse_rules(read_optional(AGENT / "boundaries"))
    stricter = ratchet(base_dir, check, limits, baseline, rules) if base_dir and check != "baseline" else []
    return limits, baseline, rules, stricter


def main(argv: list[str]) -> int:
    try:
        check, base_dir = parse_args(argv)
    except ValueError:
        print(__doc__)
        return 2
    try:
        limits, baseline, rules, lines = load(check, base_dir)
    except ValueError as err:
        print(err)
        return 1
    repo = repo_texts(sys.stdin.read(), Path.cwd(), limits.exclude)
    if check == "baseline":
        sys.stdout.write(design_limits.baseline_text([p for name in CHECKS for p in find(name, repo, limits, rules)]))
        return 0
    left, stale = design_limits.apply_baseline(find(check, repo, limits, rules), baseline, CHECKS[check])
    lines += [design_limits.render(p) for p in left] + stale
    for line in lines:
        print(line)
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
