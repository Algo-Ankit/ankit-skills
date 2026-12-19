"""Rule-based review gate: the findings form, the ledger and the PR verdict.

add FILE                              record one reviewer's findings form (JSON)
resolve ID fixed --check PATH[::NAME] --mechanism M
resolve ID rejected --reason TEXT     close a finding; fixed ones must name the check
correct TEXT                          record a human correction as an open High
verdict --head SHA [--checks F] [--body F] [--root D] [--write]
                                      ready (0) | changes (1) | blocked (2); usage error 3

The ledger is .agent/review/findings.json (AGENT_FINDINGS overrides it).
Plain standard library only: no subprocess, no network.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

RATINGS = ("Critical", "High", "Medium", "Low")
BLOCKING = {"Critical", "High", "Medium"}
REVIEWERS = {"quality": "Q", "security": "S", "combined": "C"}
MECHANISMS = ("type", "lint", "banned-pattern", "test", "check-step", "prose")
DEFAULT_REQUIRED = ("lint", "types", "boundaries", "tests", "secrets", "deps-audit", "dead-code", "complexity", "size", "no-new-comments")
MAX_ROUNDS = 3
MAX_FINDINGS = 50
MAX_TEXT = 2000
MAX_PATH = 300
MAX_REVIEW_BYTES = 256 * 1024
MAX_FILE_BYTES = 1024 * 1024
MIN_EVIDENCE = 15
START = "<!-- review-gate:start -->"
END = "<!-- review-gate:end -->"
VERDICT_TEXT = {"ready": "ready for you", "changes": "needs changes", "blocked": "blocked"}
EXIT = {"ready": 0, "changes": 1, "blocked": 2}
HEADING = re.compile(r"^\s*#{1,6}\s+(.*)$")


def empty_ledger() -> dict:
    return {"reviews": [], "findings": []}


def safe_path(value: object, field: str) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_PATH:
        raise ValueError(f"{field}: a relative path of 1 to {MAX_PATH} characters")
    if value.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", value) or ".." in Path(value).parts:
        raise ValueError(f"{field}: {value!r} must be a path inside the repo")
    if any(ch in value for ch in "\0\n\r"):
        raise ValueError(f"{field}: no control characters")
    return value


def text(value: object, field: str, required: bool = True) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str) or len(value) > MAX_TEXT or (required and not value.strip()):
        raise ValueError(f"{field}: text of 1 to {MAX_TEXT} characters")
    return value.strip()


def parse_finding(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        raise ValueError("each finding must be an object")
    rating = raw.get("rating")
    if rating not in RATINGS:
        raise ValueError(f"rating must be one of {', '.join(RATINGS)}")
    line = raw.get("line")
    if not isinstance(line, int) or isinstance(line, bool) or not 1 <= line <= 10**6:
        raise ValueError("line must be a whole number from 1")
    item = {
        "rating": rating,
        "file": safe_path(raw.get("file"), "file"),
        "line": line,
        "problem": text(raw.get("problem"), "problem"),
        "evidence": text(raw.get("evidence"), "evidence", required=False),
        "failing_test": text(raw.get("failing_test"), "failing_test", required=False),
    }
    if len(item["evidence"]) < MIN_EVIDENCE and not item["failing_test"]:
        return None
    return item


def add(ledger: dict, raw_text: str) -> list[str]:
    if len(raw_text.encode("utf-8")) > MAX_REVIEW_BYTES:
        raise ValueError(f"findings form is over {MAX_REVIEW_BYTES} bytes")
    try:
        doc = json.loads(raw_text)
    except json.JSONDecodeError as err:
        raise ValueError(f"findings form is not JSON: {err}") from None
    if not isinstance(doc, dict):
        raise ValueError("findings form must be an object with reviewer, round, findings")
    reviewer, round_, raw = doc.get("reviewer"), doc.get("round"), doc.get("findings")
    if reviewer not in REVIEWERS:
        raise ValueError(f"reviewer must be one of {', '.join(REVIEWERS)}")
    if not isinstance(round_, int) or isinstance(round_, bool) or not 1 <= round_ <= MAX_ROUNDS:
        raise ValueError(f"round must be 1 to {MAX_ROUNDS}")
    if not isinstance(raw, list) or len(raw) > MAX_FINDINGS:
        raise ValueError(f"findings must be a list of at most {MAX_FINDINGS}")
    if any(r["reviewer"] == reviewer and r["round"] == round_ for r in ledger["reviews"]):
        raise ValueError(f"{reviewer} round {round_} is already recorded; a new round needs a fresh reviewer")
    parsed = [parse_finding(item) for item in raw]
    dropped = [f"dropped {i + 1}: no evidence (give {MIN_EVIDENCE}+ characters or a failing_test)" for i, f in enumerate(parsed) if f is None]
    kept = [f for f in parsed if f is not None]
    prefix = REVIEWERS[reviewer]
    for n, item in enumerate(kept, 1):
        item.update(id=f"{prefix}{round_}-{n}", reviewer=reviewer, round=round_, status="open")
        ledger["findings"].append(item)
    ledger["reviews"].append({"reviewer": reviewer, "round": round_})
    return dropped


def find(ledger: dict, fid: str) -> dict:
    for item in ledger["findings"]:
        if item["id"] == fid:
            return item
    raise ValueError(f"no finding {fid}")


def resolve(ledger: dict, fid: str, status: str, check: str | None = None, mechanism: str | None = None, reason: str | None = None) -> None:
    item = find(ledger, fid)
    if status == "rejected":
        item.update(status="rejected", reason=text(reason, "reason"))
        return
    if status != "fixed":
        raise ValueError("status must be fixed or rejected")
    if mechanism not in MECHANISMS:
        raise ValueError(f"--mechanism must be one of {', '.join(MECHANISMS)}")
    if mechanism == "prose":
        item.update(status="fixed", mechanism="prose", reason=text(reason, "reason (why no tool can check it)"))
        return
    if not check:
        raise ValueError("a fixed finding names the check that stops it coming back: --check PATH[::NAME]")
    safe_path(check.split("::", 1)[0], "check")
    item.update(status="fixed", mechanism=mechanism, check=text(check, "check"))


def correct(ledger: dict, words: str) -> None:
    n = sum(1 for f in ledger["findings"] if f["reviewer"] == "human") + 1
    ledger["findings"].append({
        "id": f"H-{n}", "reviewer": "human", "round": 0, "rating": "High", "file": "", "line": 0,
        "problem": text(words, "correction"), "evidence": "human correction", "failing_test": "", "status": "open",
    })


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
    padded = [f"-{n}-" for n in names]
    return [r for r in required if not any(f"-{r}-" in p for p in padded)]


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


def has_proof(body: str) -> bool:
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    in_evidence = False
    for line in body.splitlines():
        heading = HEADING.match(line)
        if heading:
            in_evidence = heading.group(1).strip().lower().startswith("evidence")
            continue
        item = line.strip()
        if not in_evidence or not re.match(r"^[-*+]\s+\S", item):
            continue
        item = item[1:].strip()
        if item.startswith("[ ]") or item.lower().startswith("not run"):
            continue
        return True
    return False


def check_exists(check: str, root: Path) -> bool:
    path, _, name = check.partition("::")
    target = (root / path).resolve()
    if root.resolve() not in target.parents or not target.is_file() or target.stat().st_size > MAX_FILE_BYTES:
        return False
    return not name or name in target.read_text(encoding="utf-8", errors="replace")


def review_problems(ledger: dict, root: Path) -> tuple[list[str], bool]:
    reviewers = {r["reviewer"] for r in ledger["reviews"]}
    problems = []
    if "combined" not in reviewers:
        problems += [f"no {name} review recorded" for name in ("quality", "security") if name not in reviewers]
    last = max((r["round"] for r in ledger["reviews"]), default=0)
    open_blocking = [f for f in ledger["findings"] if f["status"] == "open" and f["rating"] in BLOCKING]
    problems += [f"open {f['rating']}: {f['id']}" for f in open_blocking]
    for f in ledger["findings"]:
        if f["status"] == "fixed" and f.get("mechanism") != "prose" and not check_exists(f.get("check", ""), root):
            problems.append(f"{f['id']} is fixed but its check {f.get('check')!r} is not in the repo")
    for f in ledger["findings"]:
        if f["status"] != "fixed" or f["rating"] not in BLOCKING or f["reviewer"] == "human" or f["round"] >= MAX_ROUNDS:
            continue
        if not any(r["reviewer"] == f["reviewer"] and r["round"] > f["round"] for r in ledger["reviews"]):
            problems.append(f"{f['id']} fix needs a fresh {f['reviewer']} review in round {f['round'] + 1}")
    stuck = bool(open_blocking) and last >= MAX_ROUNDS
    return problems, stuck


def decide(ledger: dict, checks: str, head: str, required, body: str, root: Path) -> tuple[str, list[str]]:
    reasons, stuck = review_problems(ledger, root)
    reasons = check_problems(checks, head, required) + reasons
    if not has_proof(body):
        reasons.append("no proof in the PR body's Evidence section")
    if stuck:
        return "blocked", reasons + [f"still open after {MAX_ROUNDS} rounds: keep the PR draft and ask the human"]
    return ("changes" if reasons else "ready"), reasons


def clean(value: str, limit: int = 120) -> str:
    value = re.sub(r"[<>|`\r\n]+", " ", value)
    return value[:limit].strip()


def scorecard(verdict: str, reasons: list[str], ledger: dict, checks: str) -> str:
    ok, failed, _ = checks_steps(checks)
    rounds = max((r["round"] for r in ledger["reviews"]), default=0)
    counts = []
    for rating in RATINGS:
        items = [f for f in ledger["findings"] if f["rating"] == rating]
        counts.append(f"{sum(f['status'] == 'open' for f in items)} open / {sum(f['status'] == 'fixed' for f in items)} fixed")
    lines = [START, f"### Review gate: {VERDICT_TEXT[verdict]}", "",
             "| Checks | Critical | High | Medium | Low | Rounds |", "| --- | --- | --- | --- | --- | --- |",
             f"| {len(ok)} ok, {len(failed)} failed | " + " | ".join(counts) + f" | {rounds} of {MAX_ROUNDS} |", ""]
    lines += [f"- {clean(r)}" for r in reasons]
    for f in ledger["findings"]:
        where = f"{clean(f['file'], 80)}:{f['line']} " if f["file"] else ""
        how = f"check {clean(f.get('check', ''), 80)} ({f['mechanism']})" if f["status"] == "fixed" and f.get("check") else clean(f.get("reason", ""), 80)
        lines.append(f"- {f['id']} {f['rating']} {f['status']}: {where}{clean(f['problem'])}" + (f" -> {how}" if how else ""))
    lines.append(END)
    return "\n".join(lines) + "\n"


def write_block(body: str, card: str) -> str:
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END) + r"\n?", re.DOTALL)
    if pattern.search(body):
        return pattern.sub(lambda _m: card, body, count=1)
    return body.rstrip("\n") + "\n\n" + card


def read_capped(path: Path) -> str:
    if not path.is_file():
        return ""
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{path} is over {MAX_FILE_BYTES} bytes")
    return path.read_text(encoding="utf-8", errors="replace")


def load(path: Path) -> dict:
    data = read_capped(path)
    return json.loads(data) if data else empty_ledger()


def required_checks(root: Path) -> list[str]:
    path = root / ".agent/required-checks"
    if not path.is_file():
        return list(DEFAULT_REQUIRED)
    return [s.strip() for s in read_capped(path).splitlines() if s.strip() and not s.startswith("#")]


def option(args: list[str], name: str) -> str | None:
    if name in args:
        i = args.index(name)
        if i + 1 < len(args):
            return args[i + 1]
        raise ValueError(f"{name} needs a value")
    return None


def run(argv: list[str], ledger_path: Path) -> int:
    command, args = argv[0], argv[1:]
    if command == "verdict":
        head = option(args, "--head") or ""
        root = Path(option(args, "--root") or ".")
        checks_path = Path(option(args, "--checks") or root / os.environ.get("AGENT_EVIDENCE_DIR", ".agent/evidence") / "checks.md")
        body_path = Path(option(args, "--body") or root / ".agent/evidence/pr.md")
        ledger, checks, body = load(ledger_path), read_capped(checks_path), read_capped(body_path)
        verdict, reasons = decide(ledger, checks, head, required_checks(root), body, root)
        card = scorecard(verdict, reasons, ledger, checks)
        if "--write" in args:
            body_path.write_text(write_block(body, card), encoding="utf-8")
        print(f"Verdict: {VERDICT_TEXT[verdict]}")
        for reason in reasons:
            print(f"- {reason}")
        return EXIT[verdict]
    ledger = load(ledger_path)
    if command == "add" and len(args) == 1:
        for note in add(ledger, read_capped(Path(args[0]))):
            print(note)
    elif command == "resolve" and len(args) >= 2:
        resolve(ledger, args[0], args[1], option(args, "--check"), option(args, "--mechanism"), option(args, "--reason"))
    elif command == "correct" and len(args) == 1:
        correct(ledger, args[0])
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
    except (ValueError, json.JSONDecodeError) as err:
        print(f"review_gate: {err}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
