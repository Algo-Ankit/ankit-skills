"""Rule-based review gate: the findings form, the ledger and the PR verdict.

add FILE --head SHA                   record one reviewer's findings form (JSON) for the commit it saw
resolve ID fixed --check PATH::NAME --mechanism M
resolve ID rejected --reason TEXT     close a finding; fixed ones must name the check
correct TEXT                          record a human correction as an open High
route [--finding ID]                  builder model: changed paths on stdin vs .agent/sensitive-paths,
                                      or one finding (Critical, security, human, sensitive file, failed fix) -> opus, else sonnet
plan --head SHA [--changed F] [--fix-changed F]
                                      next review: quality+security, combined, fix, none or human
                                      (review-paths.sh writes both files; without --changed, paths come on stdin;
                                      --fix-changed lists paths changed since the last review of each kind)
history OLD NEW                       refuse a ledger change that rewrites or drops what was recorded
verdict --head SHA [--code-head SHA] [--checks F | --checks-conclusion C] [--body F] [--root D]
        [--required F] [--sensitive F] [--changed F] [--fix-changed F] [--acceptance F] [--proof F] [--base-app F] [--write]
                                      ready (0) | changes (1) | blocked (2) | hold, no proof (4); usage error 3

The ledger is $AGENT_FINDINGS; ship-ticket commits it as .agent/findings/<branch>.json for CI.
Plain standard library only: no subprocess, no network.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import proof_gate as pg
import review_ledger as led

START = "<!-- review-gate:start -->"
END = "<!-- review-gate:end -->"
VERDICT_TEXT = {"ready": "ready for you", "changes": "needs changes", "blocked": "blocked", "hold": "hold: no proof yet"}
EXIT = {"ready": 0, "changes": 1, "blocked": 2, "hold": 4}
NO_OP = pg.NO_OP
TEST_PATH = re.compile(r"(^|[/._-])(tests?|spec)([/._-]|$)")
LINT_CONFIG = re.compile(r"(^|/)(eslint\.config\.[cm]?[jt]s|\.eslintrc(\.\w+)?|pyproject\.toml|\.?ruff\.toml|setup\.cfg|\.golangci\.\w+|biome\.jsonc?|\.dependency-cruiser\.c?js)$")
TYPE_CONFIG = re.compile(r"(^|/)(tsconfig[\w.-]*\.json|mypy\.ini|pyproject\.toml|pyrightconfig\.json|setup\.cfg)$")


def checks_steps(checks: str) -> tuple[list[str], list[str], dict[str, str]]:
    ok, failed, meta = [], [], {}
    for line in checks.splitlines():
        if line.startswith("- ok: "):
            ok.append(line[6:].rsplit(" (", 1)[0].strip())
        elif line.startswith("- FAIL: "):
            failed.append(line[8:].strip())
        elif re.match(r"^(head|dirty): ", line):
            key, value = line.split(": ", 1)
            meta[key] = value.strip()
    return ok, failed, meta


def missing_required(names: list[str], required: list[str] | tuple[str, ...]) -> list[str]:
    return [r for r in required if r not in names]


def check_steps(text: str) -> dict[str, str]:
    steps = {}
    for line in text.splitlines():
        if line.strip() and not line.startswith("#") and ":" in line:
            name, command = line.split(":", 1)
            steps[name.strip()] = command
    return steps


def no_op_required(root: Path, required) -> list[str]:
    path = root / ".agent/checks"
    if not path.is_file():
        return []
    steps = check_steps(led.read_capped(path))
    problems = [f"required check {r} is not in .agent/checks, so its result cannot be trusted" for r in required if r not in steps]
    return problems + [f"required check {r} does nothing in .agent/checks: give it a real command" for r in required if r in steps and NO_OP.search(steps[r])]


def check_problems(checks: str, head: str, required) -> list[str]:
    ok, failed, meta = checks_steps(checks)
    problems = []
    if not ok and not failed:
        problems.append("no check results: run bash scripts/agent/agent-check.sh")
    problems += [f"check failed: {name}" for name in failed]
    if meta.get("head") != head:
        problems.append("checks ran on another commit: rerun agent-check on HEAD")
    if meta.get("dirty") != "no":
        problems.append("checks ran with uncommitted changes: commit, then rerun agent-check")
    problems += [f"required check missing from .agent/checks: {r}" for r in missing_required(ok + failed, required)]
    return problems


def check_exists(check: str, mechanism: str, root: Path) -> bool:
    path, _, name = check.partition("::")
    target = (root / path).resolve()
    if not name or root.resolve() not in target.parents or not target.is_file() or target.stat().st_size > led.MAX_FILE_BYTES:
        return False
    body = target.read_text(encoding="utf-8", errors="replace")
    word = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
    if mechanism == "check-step":
        steps = check_steps(body)
        return path == ".agent/checks" and name in steps and not NO_OP.search(steps[name])
    if mechanism == "banned-pattern":
        rules = [line.split("\t", 1)[0] for line in body.splitlines() if line.strip() and not line.startswith("#")]
        return path == ".agent/banned-patterns.tsv" and name in rules
    quoted = re.escape(name)
    declared = re.compile(rf"(def|func|fn)\s+{quoted}\s*\(|\b(it|test|describe)\s*\(\s*['\"`]{quoted}['\"`]")
    in_tests = bool(TEST_PATH.search(path.lower()))
    if mechanism == "test" or (mechanism == "type" and in_tests and not TYPE_CONFIG.search(path)):
        return in_tests and bool(declared.search(body))
    if mechanism == "lint":
        return bool(LINT_CONFIG.search(path) and word.search(body))
    if mechanism == "type":
        return bool(TYPE_CONFIG.search(path) and word.search(body))
    return False


def confirming_kinds(f: dict) -> set[str]:
    kind = f.get("kind") or f["reviewer"]
    if f["reviewer"] == "human":
        return {"quality", "security"}
    if kind == "security":
        return {"security"}
    if f["rating"] == "Critical":
        return {kind}
    return {kind, "combined"}


def is_confirmed(f: dict, reviews: list[dict]) -> bool:
    return any(r["reviewer"] in confirming_kinds(f) and r["seq"] > f.get("closed_seq", 0) for r in reviews)


def sensitive_touched(changed: list[str], sensitive) -> list[str]:
    return [p for p in changed if not p.startswith(".agent/findings/") and led.route_paths([p], sensitive) == led.ESCALATED_MODEL]


GUARDRAILS = (".github/", "scripts/agent/", ".agent/", ".claude/", "AGENTS.md", "CLAUDE.md", "GEMINI.md", ".mcp.json")


TEST_FILE = re.compile(r"(^(tests?|spec)/|(^|/)__tests__/|(^|/)test_[^/]*\.py$|_test\.[^/]+$|\.(test|spec)\.[^/]+$)")
UNKNOWN_RANGE = "(unknown fix range)"


def widening(ledger: dict, fix_changed: list[str], sensitive=led.DEFAULT_SENSITIVE) -> list[str]:
    named = {f["file"] for f in ledger["findings"] if f["file"]}
    found = []
    for path in fix_changed:
        if path.startswith(".agent/findings/"):
            continue
        if path.startswith(GUARDRAILS) or path in GUARDRAILS:
            found.append(f"{path} (guardrail)")
        elif sensitive_touched([path], sensitive):
            found.append(f"{path} (sensitive)")
        elif path not in named and not TEST_FILE.search(path.lower()):
            found.append(f"{path} (outside the findings)")
    return found


def unconfirmed_widening(ledger: dict, fix_records, sensitive=led.DEFAULT_SENSITIVE, changed=()) -> dict[str, list[str]]:
    keep = set(changed)
    wide = {}
    for kind in ("quality", "security"):
        paths = [p for k, p in fix_records if k == kind and (not keep or p in keep or p == UNKNOWN_RANGE)]
        found = widening(ledger, paths, sensitive)
        if found:
            wide[kind] = found
    return wide


def plan(ledger: dict, changed: list[str], head: str, sensitive, root: Path = Path("."), fix_changed=()) -> tuple[str, str]:
    reviews = ledger["reviews"]
    if not reviews:
        return "quality+security", "first pass: two fresh strong reviewers, the whole diff"
    if any(f["status"] == "open" and f["rating"] in led.BLOCKING for f in ledger["findings"]):
        return "fix", "fix the open Critical, High and Medium findings first"
    unreal = [f["id"] for f in ledger["findings"] if f["status"] == "fixed" and f.get("mechanism") != "prose"
              and not check_exists(f.get("check", ""), f.get("mechanism", ""), root)]
    if unreal:
        return "fix", "make the checks real for " + ", ".join(unreal[:5]) + ": no reviewer can clear that"
    problems, stuck = review_problems(ledger, root, head, changed, sensitive, fix_changed)
    wide = unconfirmed_widening(ledger, fix_changed, sensitive, changed)
    if not problems and not wide:
        return "none", "nothing to confirm and the reviews saw HEAD: run the verdict"
    if stuck or max(r["round"] for r in reviews) >= led.MAX_ROUNDS:
        return "human", "all rounds used: the human reviews what changed"
    need: set[str] = set()
    for f in ledger["findings"]:
        if f["status"] != "open" and f["rating"] in led.BLOCKING and not is_confirmed(f, reviews) and "combined" not in confirming_kinds(f):
            need |= confirming_kinds(f)
    reviewers = {r["reviewer"] for r in reviews}
    if not reviewers & {"quality", "combined"} or not reviewers & {"security", "combined"}:
        need |= {"quality", "security"}
    touched = sensitive_touched(changed, sensitive)
    if need or touched or wide:
        widened = sorted({p for paths in wide.values() for p in paths})
        return "quality+security", "two fresh strong reviewers: " + ", ".join(sorted(need) + touched + widened)[:300]
    return "combined", "one fresh strong checker on the fix diff, with both checklists"


def review_problems(ledger: dict, root: Path, head: str, changed=(), sensitive=led.DEFAULT_SENSITIVE,
                    fix_changed=()) -> tuple[list[str], bool]:
    reviews = ledger["reviews"]
    reviewers = {r["reviewer"] for r in reviews}
    problems, stuck = [], False
    last = max((r["round"] for r in reviews), default=0)
    if "combined" not in reviewers:
        problems += [f"no {name} review recorded" for name in ("quality", "security") if name not in reviewers]
    kinds = ["combined"] if "combined" in reviewers and not reviewers & {"quality", "security"} else ["quality", "security"]
    for kind in kinds:
        newest = max((r for r in reviews if r["reviewer"] in {kind, "combined"}), key=lambda r: r["seq"], default=None)
        if newest and newest["head"] != head:
            stuck = stuck or last >= led.MAX_ROUNDS
            problems.append(f"the {kind} review saw {newest['head'][:12]}, not HEAD: a fresh {kind} reviewer gets git diff {newest['head'][:12]}..HEAD")
    touched = sensitive_touched(list(changed), sensitive)
    if touched and reviews:
        newest_security = max((r for r in reviews if r["reviewer"] == "security"), key=lambda r: r["seq"], default=None)
        if newest_security is None or newest_security["head"] != head:
            stuck = stuck or last >= led.MAX_ROUNDS
            problems.append(f"the PR touches sensitive paths ({', '.join(touched[:3])}): a separate security review must have seen HEAD")
    for kind, found in unconfirmed_widening(ledger, fix_changed, sensitive, changed).items():
        stuck = stuck or last >= led.MAX_ROUNDS
        problems.append(f"the fix since the last {kind} review changed scope or a guardrail ({', '.join(found[:3])}): a fresh {kind} reviewer must see it")
    open_blocking = [f for f in ledger["findings"] if f["status"] == "open" and f["rating"] in led.BLOCKING]
    problems += [f"open {f['rating']}: {f['id']}" for f in open_blocking]
    stuck = stuck or (bool(open_blocking) and last >= led.MAX_ROUNDS)
    for f in ledger["findings"]:
        if f["status"] == "fixed" and f.get("mechanism") != "prose" and not check_exists(f.get("check", ""), f.get("mechanism", ""), root):
            problems.append(f"{f['id']} is fixed but its check {f.get('check')!r} is not a real {f.get('mechanism')} in the repo")
        if f["status"] == "open" or f["rating"] not in led.BLOCKING or is_confirmed(f, reviews):
            continue
        who = " or ".join(sorted(confirming_kinds(f)))
        if last >= led.MAX_ROUNDS:
            stuck = True
            problems.append(f"{f['id']} was closed after the last round: the human reviews it")
        else:
            problems.append(f"{f['id']} was closed: a fresh {who} review must confirm it")
    return problems, stuck


def decide(ledger: dict, checks: str, head: str, required, body: str, root: Path, code_head: str | None = None,
           changed=(), sensitive=led.DEFAULT_SENSITIVE, fix_changed=(), acceptance: str = "", proof=None,
           logs: Path | None = None, base_app: str = "") -> tuple[str, list[str]]:
    reasons, stuck = review_problems(ledger, root, code_head or head, changed, sensitive, fix_changed)
    reasons = check_problems(checks, head, required) + no_op_required(root, required) + reasons
    head_app = led.read_capped(root / ".agent/app")
    app = head_app + "\n" + base_app
    unserved = pg.served(base_app) and not pg.served(head_app)
    if unserved:
        reasons.append("the PR stops serving the app (start removed from .agent/app), so no attack pass ran: the human reviews it")
    hold = pg.proof_problems(proof, acceptance, code_head or head, logs, app)
    hold += pg.evidence_problems(body, checks_steps(checks)[0], pg.passed_scenarios(proof, acceptance, code_head or head, logs, app))
    if stuck or unserved:
        return "blocked", reasons + hold + ([f"all {led.MAX_ROUNDS} rounds used: keep the PR draft and ask the human"] if stuck else [])
    if reasons:
        return "changes", reasons + hold
    return ("hold" if hold else "ready"), hold


def clean(value: str, limit: int = 120) -> str:
    value = re.sub(r"[<>|`\r\n]+", " ", value)[:limit].strip()
    return f"`{value}`" if value else ""


def scorecard(verdict: str, reasons: list[str], ledger: dict, checks: str, sensitive=led.DEFAULT_SENSITIVE) -> str:
    ok, failed, _ = checks_steps(checks)
    rounds = max((r["round"] for r in ledger["reviews"]), default=0)
    counts = []
    for rating in led.RATINGS:
        items = [f for f in ledger["findings"] if f["rating"] == rating]
        counts.append(f"{sum(f['status'] == 'open' for f in items)} open / {sum(f['status'] == 'fixed' for f in items)} fixed")
    lines = [START, f"### Review gate: {VERDICT_TEXT[verdict]}", "",
             "| Checks | Critical | High | Medium | Low | Rounds |", "| --- | --- | --- | --- | --- | --- |",
             f"| {len(ok)} ok, {len(failed)} failed | " + " | ".join(counts) + f" | {rounds} of {led.MAX_ROUNDS} |", "",
             f"Reviewers: {led.REVIEWER_MODEL}. Builder: {led.BUILDER_MODEL}, {led.ESCALATED_MODEL} for sensitive files, Critical, security and your corrections, and a fix that failed once.", ""]
    lines += [f"- {clean(r)}" for r in reasons]
    for f in ledger["findings"]:
        where = f"{clean(f['file'] + ':' + str(f['line']), 80)} " if f["file"] else ""
        how = f"check {clean(f.get('check', ''), 80)} ({f['mechanism']})" if f["status"] == "fixed" and f.get("check") else clean(f.get("reason", ""), 80)
        model = f" ({led.route_finding(ledger, f['id'], sensitive)} builder)" if f["status"] == "open" else ""
        lines.append(f"- {f['id']} {f['rating']} {f['status']}{model}: {where}{clean(f['problem'])}" + (f" -> {how}" if how else ""))
    lines.append(END)
    return "\n".join(lines) + "\n"


def write_block(body: str, card: str) -> str:
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END) + r"\n?", re.DOTALL)
    return pattern.sub("", body).rstrip("\n") + "\n\n" + card


def ci_checks(root: Path, head: str, conclusion: str) -> str:
    if conclusion != "success":
        return f"# Checks\n\nhead: {head}\ndirty: no\n\n- FAIL: the checks job ended {conclusion or 'missing'}\n"
    path = root / ".agent/checks"
    steps = check_steps(led.read_capped(path)) if path.is_file() else {}
    return f"# Checks\n\nhead: {head}\ndirty: no\n\n" + "".join(f"- ok: {name} (ci)\n" for name in steps)


def run(argv: list[str], ledger_path: Path) -> int:
    command, args = argv[0], argv[1:]
    if command == "verdict":
        head = led.option(args, "--head") or ""
        root = Path(led.option(args, "--root") or ".")
        checks_path = Path(led.option(args, "--checks") or root / os.environ.get("AGENT_EVIDENCE_DIR", ".agent/evidence") / "checks.md")
        body_path = Path(led.option(args, "--body") or root / ".agent/evidence/pr.md")
        conclusion = led.option(args, "--checks-conclusion")
        checks = ci_checks(root, head, conclusion) if conclusion is not None else led.read_capped(checks_path)
        ledger, body = led.load(ledger_path), led.read_capped(body_path)
        required_file = led.option(args, "--required")
        required = led.globs(Path(required_file).parent, Path(required_file).name, led.DEFAULT_REQUIRED) if required_file else led.globs(root, ".agent/required-checks", led.DEFAULT_REQUIRED)
        changed = led.read_paths(led.option(args, "--changed"))
        sensitive_file = Path(led.option(args, "--sensitive") or root / ".agent/sensitive-paths")
        sensitive = led.globs(sensitive_file.parent, sensitive_file.name, led.DEFAULT_SENSITIVE)
        fix_changed = led.read_fix_records(led.option(args, "--fix-changed"))
        code_head = led.option(args, "--code-head") or head
        acceptance_file = led.option(args, "--acceptance")
        acceptance = led.read_capped(Path(acceptance_file)) if acceptance_file else ""
        proof_file = led.option(args, "--proof")
        base_app_file = led.option(args, "--base-app")
        base_app = led.read_capped(Path(base_app_file)) if base_app_file else ""
        if conclusion is not None:
            steps = check_steps(led.read_capped(root / ".agent/checks"))
            ran = conclusion == "success" and "acceptance" in required and "acceptance" in steps
            proof, logs = pg.ci_proof(acceptance, code_head, ran, led.read_capped(root / ".agent/app")), None
        else:
            proof = led.read_json(Path(proof_file)) if proof_file else None
            logs = Path(proof_file).parent / "proof" if proof_file else None
        verdict, reasons = decide(ledger, checks, head, required, body, root, code_head, changed, sensitive, fix_changed,
                                  acceptance, proof, logs, base_app)
        card = scorecard(verdict, reasons, ledger, checks, sensitive)
        if "--write" in args:
            body_path.write_text(write_block(body, card), encoding="utf-8")
        print(f"Verdict: {VERDICT_TEXT[verdict]}")
        for reason in reasons:
            print(f"- {reason}")
        return EXIT[verdict]
    if command == "plan":
        ledger = led.load(ledger_path)
        sensitive = led.globs(Path("."), ".agent/sensitive-paths", led.DEFAULT_SENSITIVE)
        listed = led.read_paths(led.option(args, "--changed")) if "--changed" in args else re.split(r"[\0\n]", sys.stdin.read())
        changed = [p for p in listed if p and not p.startswith(".agent/findings/")]
        fix_changed = led.read_fix_records(led.option(args, "--fix-changed"))
        choice, why = plan(ledger, changed, led.option(args, "--head") or "", sensitive, Path("."), fix_changed)
        print(f"{choice}: {why}")
        return 0
    if command == "history" and len(args) == 2:
        problems = led.append_only(led.load(Path(args[0])), led.load(Path(args[1])))
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    ledger = led.load(ledger_path)
    if command == "route":
        fid = led.option(args, "--finding")
        paths = re.split(r"[\0\n]", sys.stdin.read()) if fid is None else []
        sensitive = led.globs(Path("."), ".agent/sensitive-paths", led.DEFAULT_SENSITIVE)
        print(led.route_finding(ledger, fid, sensitive) if fid else led.route_paths([p for p in paths if p], sensitive))
        return 0
    if command == "add" and len(args) == 3:
        for note in led.add(ledger, led.read_capped(Path(args[0])), led.option(args, "--head") or ""):
            print(note)
    elif command == "resolve" and len(args) >= 2:
        led.resolve(ledger, args[0], args[1], led.option(args, "--check"), led.option(args, "--mechanism"), led.option(args, "--reason"))
    elif command == "correct" and len(args) == 1:
        led.correct(ledger, args[0])
    else:
        raise ValueError("unknown command")
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(json.dumps(ledger, indent=1) + "\n", encoding="utf-8")
    return 0


def main(argv: list[str], ledger_path: Path | None = None) -> int:
    path = ledger_path or Path(os.environ.get("AGENT_FINDINGS", ".agent/review/findings.json"))
    if not argv:
        print(__doc__.strip(), file=sys.stderr)
        return 3
    try:
        return run(argv, path)
    except (ValueError, OSError) as err:
        print(f"review_gate: {err}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
