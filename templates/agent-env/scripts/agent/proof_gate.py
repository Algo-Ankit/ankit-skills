"""Proof rules: a PR is ready only on evidence a script can check.

The branch's acceptance file lists scenarios as "name: command". verify-app.sh runs
each one against the real app on the exact commit and writes proof.json with the
exit code and a hash of every log. Every Evidence bullet in the PR body must name
a check or a proof that passed, as [check: NAME] or [proof: NAME].
Plain standard library only: no subprocess, no network.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

LINE = re.compile(r"^([a-z0-9][a-z0-9-]{0,62}):\s*(\S.*)$")
REF = re.compile(r"\[(check|proof):\s*([A-Za-z0-9_.-]{1,64})\s*\]")
HEADING = re.compile(r"^(#{1,6})[ \t]+(.*)$")
FENCE_OPEN = re.compile(r"^(`{3,}(?=[^`]*$)|~{3,})")
MARKER = re.compile(r"^(?:>\s*)*(?:[-*+]|\d+[.)])?\s*")
NO_OP_PART = re.compile(r"^\s*(?:(?:env|command|exec)\s+)*(?:true|:|false\s*\|\|.*|(?:echo|printf|test|sleep)\b(?!.*(\$\(|`)).*|\[\s(?!.*(\$\(|`)).*|exit(\s+0)?"
                        r"|python3?\s+-c\s+['\"]?pass['\"]?)?\s*$")
NO_OP = re.compile(r"^\s*(?:(?::|(?:echo|printf)\b)[^;&|]*|(?:((/usr)?/bin/)?true|exit(\s+0)?)\s*(#.*)?)$"
                   r"|(\|\||;)\s*(?:(?:echo|printf)\b.*|(?:((/usr)?/bin/)?true|:|exit\s+0)\s*(#.*)?)$")
START, END = "<!-- review-gate:start -->", "<!-- review-gate:end -->"
CARD_LINE = re.compile(r"^(### Review gate: .+|\|.*\||Reviewers: .*|- (`[^`]*`)?|- [A-Z]\d-\d+ (Critical|High|Medium|Low) (open|fixed|rejected)\b.*|)$")
MAX_SCENARIOS = 50
ATTACK = "attack"
ATTACK_COMMAND = "attack_app.py on the routes in scope"
MAX_LOG_BYTES = 1_000_000
SECRET_NAME = re.compile(r"TOKEN|SECRET|PASS|KEY|AUTH|CREDENTIAL|DSN|SESSION|COOKIE|_URL$", re.IGNORECASE)
SECRET_VALUE = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}"
                          r"|xox[abprs]-[A-Za-z0-9-]{10,}|[rs]k_(?:live|test)_[A-Za-z0-9]{8,}|(?<=://)[^/\s:@]+:[^/\s@]+(?=@)|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{8,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def scenarios(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = LINE.match(line)
        if not match:
            raise ValueError(f"acceptance line is not 'name: command' with a lower-case name: {line[:80]}")
        if NO_OP.search(match.group(2)) or all(NO_OP_PART.match(part) for part in re.split(r"&&|\|\||;|\|", match.group(2))):
            raise ValueError(f"acceptance scenario {match.group(1)} does nothing: give it a command that drives the app")
        if match.group(1) == ATTACK:
            raise ValueError(f"{ATTACK} is the attack pass's own name: pick another scenario name")
        if match.group(1) in found:
            raise ValueError(f"acceptance scenario {match.group(1)} is listed twice")
        found[match.group(1)] = match.group(2)
    if len(found) > MAX_SCENARIOS:
        raise ValueError(f"more than {MAX_SCENARIOS} acceptance scenarios")
    return found


def served(app: str) -> bool:
    return any(line.startswith("start:") and line[6:].strip() for line in app.splitlines())


def ci_proof(acceptance: str, head: str, passed: bool, app: str = "") -> dict | None:
    if not passed:
        return None
    entries = [{"name": name, "command_sha256": sha256(command), "exit": 0} for name, command in scenarios(acceptance).items()]
    if served(app):
        entries.append({"name": ATTACK, "command_sha256": sha256(ATTACK_COMMAND), "exit": 0})
    return {"tool": "ci", "head": head, "acceptance_sha256": sha256(acceptance), "scenarios": entries}


def log_ok(entry: dict, logs: Path) -> bool:
    name = entry.get("log")
    if not isinstance(name, str) or "/" in name or "\\" in name or name.startswith("."):
        return False
    path = logs / name
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == entry.get("log_sha256")


def proof_problems(proof, acceptance: str, head: str, logs: Path | None, app: str = "") -> list[str]:
    try:
        wanted = scenarios(acceptance)
    except ValueError as err:
        return [str(err)]
    if not wanted:
        return ["no acceptance scenario: list at least one 'name: command' in the branch's acceptance file"]
    if proof is None:
        return ["no proof: run bash scripts/agent/verify-app.sh on this commit"]
    if not isinstance(proof, dict) or not isinstance(proof.get("scenarios"), list):
        return ["proof is malformed: rerun bash scripts/agent/verify-app.sh"]
    problems = []
    if proof.get("head") != head:
        problems.append("proof ran on another commit: rerun verify-app.sh on HEAD")
    if proof.get("acceptance_sha256") != sha256(acceptance):
        problems.append("the acceptance file changed after the proof ran: rerun verify-app.sh")
    ran = {e.get("name"): e for e in proof["scenarios"] if isinstance(e, dict)}
    if served(app):
        wanted[ATTACK] = ATTACK_COMMAND
    for name, command in wanted.items():
        entry = ran.get(name)
        if entry is None:
            problems.append(f"{name} has no proof" + (": a served app gets the attack pass" if name == ATTACK else ""))
        elif entry.get("command_sha256") != sha256(command):
            problems.append(f"{name} ran another command than the acceptance file lists")
        elif entry.get("exit") != 0:
            problems.append(f"{name} failed (exit {entry.get('exit')})")
        elif logs is not None and not log_ok(entry, logs):
            problems.append(f"{name} log is missing or was changed after the run")
    return problems


def passed_scenarios(proof, acceptance: str, head: str, logs: Path | None, app: str = "") -> list[str]:
    if proof_problems(proof, acceptance, head, logs, app):
        return []
    return list(scenarios(acceptance)) + ([ATTACK] if served(app) else [])


def without_scorecard(body: str) -> str:
    at = body.rfind(START)
    block = body[at:].rstrip()
    if at < 0 or not block.endswith(END):
        return body
    inner = block[len(START):-len(END)].strip("\n").splitlines()
    if inner and inner[0].startswith("### Review gate: ") and all(CARD_LINE.match(line) for line in inner):
        return body[:at]
    return body


def evidence_items(body: str) -> tuple[list[str], list[str]]:
    items, unreadable, level, fence = [], [], 0, ""
    for line in without_scorecard(body).splitlines():
        if fence:
            if line.startswith(fence[0] * len(fence)) and set(line.rstrip()) == {fence[0]}:
                fence = ""
            continue
        opened = FENCE_OPEN.match(line)
        if opened:
            fence = opened.group(1)
            continue
        heading = HEADING.match(line)
        if heading:
            depth = len(heading.group(1))
            if heading.group(2).strip().lower().startswith("evidence"):
                level = depth
            elif level and depth <= level:
                level = 0
            continue
        text = MARKER.sub("", line.strip(), count=1).strip()
        if not level or not text:
            continue
        if line.lstrip().startswith("<") or "<!--" in line or "-->" in line:
            unreadable.append(line.strip())
        elif not text.startswith("[ ]") and not re.match(r"(?i)not run\b", text):
            items.append(text)
    return items, unreadable


def evidence_problems(body: str, passed_checks, passed_scenarios_) -> list[str]:
    items, unreadable = evidence_items(body)
    if not items:
        return ["no proof in the PR body's Evidence section"]
    known = {"check": set(passed_checks), "proof": set(passed_scenarios_)}
    problems = [f"Evidence holds HTML or a comment the gate cannot read: {line[:80]}" for line in unreadable]
    for text in items:
        refs = REF.findall(text)
        if not refs:
            problems.append(f"Evidence claim cannot be checked (add [check: NAME] or [proof: NAME]): {text[:80]}")
        for kind, name in refs:
            if name not in known[kind]:
                problems.append(f"Evidence names {kind} {name}, which did not pass on this commit")
    return problems


HEADER_VALUE = re.compile(r"^[A-Za-z][\w-]*:(?!//)\s*(.+)$")


def value_parts(value: str) -> list[str]:
    match = HEADER_VALUE.match(value)
    if not match:
        return []
    parts = [match.group(1).strip()]
    for piece in re.split(r"[;,]", match.group(1)):
        parts += [piece.partition("=")[2].strip(), piece.strip().rpartition(" ")[2]]
    return parts


def secret_values(env) -> list[str]:
    found = [value for name, value in env.items()
             if SECRET_NAME.search(name) and len(value) >= 8 and (not name.upper().endswith("_URL") or "@" in value)]
    found += [part for value in list(found) for part in value_parts(value) if len(part) >= 8]
    return sorted(set(found), key=len, reverse=True)


def redact(text: str, env=os.environ) -> str:
    for value in secret_values(env):
        text = text.replace(value, "[redacted]")
    return SECRET_VALUE.sub("[redacted]", text)


def tail(path: Path) -> str:
    size = path.stat().st_size
    with path.open("rb") as handle:
        handle.seek(max(0, size - MAX_LOG_BYTES))
        data = handle.read(MAX_LOG_BYTES).decode("utf-8", errors="replace")
    return f"[first {size - MAX_LOG_BYTES} bytes cut]\n" + data if size > MAX_LOG_BYTES else data


def write(acceptance_file: Path, head: str, runs: Path, out: Path) -> int:
    acceptance = acceptance_file.read_text(encoding="utf-8")
    logs = out / "proof"
    logs.mkdir(parents=True, exist_ok=True)
    entries, failed = [], 0
    steps = dict(scenarios(acceptance))
    if (runs / f"{ATTACK}.exit").is_file():
        steps[ATTACK] = ATTACK_COMMAND
    for name, command in steps.items():
        raw = tail(runs / f"{name}.raw")
        exit_text = (runs / f"{name}.exit").read_text().strip()
        code = int(exit_text) if exit_text.isdigit() else -1
        log = redact(raw).encode("utf-8")
        (logs / f"{name}.log").write_bytes(log)
        failed += code != 0
        entries.append({"name": name, "command_sha256": sha256(command), "exit": code,
                        "log": f"{name}.log", "log_sha256": hashlib.sha256(log).hexdigest()})
    doc = {"tool": "verify-app.sh", "head": head, "acceptance_sha256": sha256(acceptance), "scenarios": entries}
    (out / "proof.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    if not entries:
        print("verify-app: no acceptance scenario to run")
        return 1
    print(f"verify-app: {len(entries) - failed} of {len(entries)} scenarios passed on {head[:12]}")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 2 and argv[0] == "names":
            print("\n".join(scenarios(Path(argv[1]).read_text(encoding="utf-8"))))
            return 0
        if len(argv) == 3 and argv[0] == "command":
            print(scenarios(Path(argv[1]).read_text(encoding="utf-8"))[argv[2]])
            return 0
        if len(argv) == 1 and argv[0] == "redact":
            sys.stdout.write(redact(sys.stdin.read(MAX_LOG_BYTES)))
            return 0
        if len(argv) == 5 and argv[0] == "write":
            return write(Path(argv[1]), argv[2], Path(argv[3]), Path(argv[4]))
    except (OSError, ValueError, KeyError) as err:
        print(f"proof_gate: {err}", file=sys.stderr)
        return 3
    print("usage: proof_gate.py names FILE | command FILE NAME | redact | write FILE HEAD RUNS OUT", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
