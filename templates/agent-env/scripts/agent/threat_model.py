#!/usr/bin/env python3
"""Checks the ticket's threat model: .agent/threats/<branch>.json, committed before any code.

usage: threat_model.py check [--base REF] [--branch NAME] [--root DIR]
Passes when the branch changes only exempt paths (docs, the kit's own files).
Otherwise the file must exist at the first commit that changes code, name every
role in .agent/security-profile.json and the other tenant as actors, cover every
changed sensitive, route or guard file in its surfaces, and back each threat with
a test that exists in the repo or an accepted risk with a reason. See
.agent/checklists/threat-model.md for the format. Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import security_profile as sp

MAX_BYTES = 64_000
MAX_THREATS = 100
MAX_TEST_BYTES = 2_000_000
KINDS = ("spoofing", "tampering", "repudiation", "info-disclosure", "denial-of-service", "elevation", "abuse")
TICKET = re.compile(r"^[A-Za-z][A-Za-z0-9]*-\d+[A-Za-z]?$")
THREAT_ID = re.compile(r"^T\d{1,3}$")
OTHER_TENANT = "other-tenant"
SENSITIVE_FILE = ".agent/sensitive-paths"
TEXT_FIELDS = ("what", "mitigation")
TEST_CALL = r"\b(?:it|test|describe|context|specify|scenario|t\.Run|s\.Run)(?:\.only)?\s*\(\s*"
TEST_DECL = r"\b(?:def|func|fn|fun|function|void|Task)\s+"
NAMED = re.compile(r"[A-Za-z0-9_.-]{3,}")


def threat_path(branch: str) -> str:
    return f".agent/threats/{sp.safe_branch(branch)}.json"


def text(value: object, field: str, problems: list[str]) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > sp.MAX_TEXT:
        problems.append(f"{field} must be a non-empty string up to {sp.MAX_TEXT} characters")
        return ""
    return value


def strings(value: object, field: str, problems: list[str]) -> list[str]:
    if not isinstance(value, list) or not value or len(value) > sp.MAX_LIST:
        problems.append(f"{field} must be a list of 1 to {sp.MAX_LIST} strings")
        return []
    return [text(v, f"each {field} entry", problems) for v in value]


def strip_comments(source: str) -> str:
    out, i, quote = [], 0, ""
    while i < len(source):
        char, pair = source[i], source[i:i + 2]
        if quote:
            out.append(char)
            if char == "\\":
                out.append(source[i + 1:i + 2])
                i += 1
            elif char == quote:
                quote = ""
        elif char in "'\"`":
            quote = char
            out.append(char)
        elif pair == "/*":
            end = source.find("*/", i + 2)
            i = len(source) if end < 0 else end + 1
        elif pair == "//" or (char == "#" and source[i + 1:i + 2] != "[" and (i == 0 or source[i - 1].isspace())):
            end = source.find("\n", i)
            i = len(source) if end < 0 else end - 1
        else:
            out.append(char)
        i += 1
    return "".join(out)


def declares(source: str, name: str) -> bool:
    quoted = re.compile(TEST_CALL + r"[`'\"]" + re.escape(name) + r"[`'\"]")
    named = re.compile(TEST_DECL + r"`?" + re.escape(name) + r"`?\s*\(")
    return any(quoted.search(line) or named.search(line) for line in strip_comments(source).splitlines())


def test_problems(root: Path, tid: str, ref: str, profile: dict) -> list[str]:
    rel, sep, node = ref.partition("::")
    name = re.sub(r"\[[^\]]*\]$", "", node.rsplit("::", 1)[-1])
    target = sp.inside(root, rel)
    if not sep or not name.strip():
        return [f"{tid}: test must be 'path::test name'"]
    if target is None:
        return [f"{tid}: test path {rel} must stay inside the repo"]
    if not target.is_file():
        return [f"{tid}: test file {rel} does not exist"]
    if sp.matches(rel, profile["exempt"]) or not sp.matches(rel, profile["test_files"]):
        return [f"{tid}: {rel} is not a test file (test_files in {sp.PROFILE_FILE})"]
    if not declares(sp.read_capped(target, MAX_TEST_BYTES), name):
        return [f"{tid}: no test named '{name}' in {rel}"]
    return []


def threat_problems(root: Path, items: object, actors: list[str], profile: dict | None) -> list[str]:
    if not isinstance(items, list) or not items or len(items) > MAX_THREATS:
        return [f"threats must be a list of 1 to {MAX_THREATS} items"]
    problems: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            problems.append("each threat must be an object")
            continue
        tid = item.get("id") if isinstance(item.get("id"), str) and THREAT_ID.match(item.get("id")) else "?"
        if tid == "?":
            problems.append("each threat needs an id like T1")
        elif tid in seen:
            problems.append(f"{tid}: duplicate threat id")
        seen.add(tid)
        if item.get("kind") not in KINDS:
            problems.append(f"{tid}: kind {item.get('kind')!r} is not one of {', '.join(KINDS)}")
        if item.get("who") not in actors:
            problems.append(f"{tid}: who {item.get('who')!r} is not in actors")
        for field in TEXT_FIELDS:
            text(item.get(field), f"{tid} {field}", problems)
        has_test, has_accepted = "test" in item, "accepted" in item
        if has_test == has_accepted:
            problems.append(f"{tid}: give exactly one of test or accepted")
        elif has_test:
            ref = text(item["test"], f"{tid} test", problems)
            problems += test_problems(root, tid, ref, profile) if profile else []
        else:
            text(item["accepted"], f"{tid} accepted reason", problems)
    return problems


def coverage_problems(root: Path, doc: dict, changed: list[str], profile: dict, tenant: str | None) -> list[str]:
    surfaces = [s for s in doc.get("surfaces", []) if isinstance(s, str)]
    problems = [f"surface {s!r} names nothing: list the files or folders it covers" for s in surfaces if not NAMED.search(s)]
    globs = profile["route_files"] + profile["guard_files"] + read_sensitive(root)
    named = [s for s in surfaces if NAMED.search(s)]
    problems += [f"{p} is a sensitive, route or guard file outside the threat model's surfaces"
                 for p in changed if sp.matches(p, globs) and not any(sp.covers(p, s) for s in named)]
    actors = doc.get("actors", []) if isinstance(doc.get("actors"), list) else []
    needed = profile["roles"] + ([OTHER_TENANT] if tenant else [])
    problems += [f"actors must include {role!r}" for role in needed if role not in actors]
    threats = doc.get("threats") if isinstance(doc.get("threats"), list) else []
    if tenant and not any(isinstance(t, dict) and t.get("who") == OTHER_TENANT for t in threats):
        problems.append(f"tenant key {tenant} is set: add at least one threat where who is {OTHER_TENANT}")
    return problems


def read_sensitive(root: Path) -> list[str]:
    path = root / SENSITIVE_FILE
    if not path.is_file():
        return []
    return [s.strip() for s in sp.read_capped(path, MAX_BYTES).splitlines() if s.strip() and not s.startswith("#")]


def shape_problems(doc: dict, needed: list[str]) -> list[str]:
    problems: list[str] = []
    for field in ("ticket", "summary"):
        text(doc.get(field), field, problems)
    strings(doc.get("assets"), "assets", problems)
    actors = strings(doc.get("actors"), "actors", problems)
    problems += [f"actors must include {role!r}" for role in needed if role not in actors]
    return problems + threat_problems(Path("."), doc.get("threats"), actors, None)


def needed_at(root: Path, commit: str) -> list[str]:
    profile = sp.blob_json(root, commit, sp.PROFILE_FILE, MAX_BYTES)
    roles = profile.get("roles", []) if isinstance(profile, dict) else []
    roles = [r for r in roles if isinstance(r, str)] if isinstance(roles, list) else []
    try:
        project = sp.git(root, "show", f"{commit}:{sp.PROJECT_FILE}")[:MAX_BYTES]
    except ValueError:
        project = ""
    found = sp.TENANT_LINE.search(project)
    tenant = found.group(1).strip() if found else ""
    return roles + ([OTHER_TENANT] if tenant and "{{" not in tenant and tenant.lower() != "none" else [])


def order_problems(root: Path, base: str, rel: str, exempt: list[str]) -> list[str]:
    start = sp.merge_base(root, base)
    for commit in sp.git(root, "rev-list", "--reverse", f"{start}..HEAD").split():
        files = sp.git(root, "diff-tree", "-z", "--cc", "--no-commit-id", "--name-only", "-r", "--no-renames", commit).split("\0")
        if not any(f and not sp.matches(f, exempt) for f in files):
            continue
        late = f"{rel} must be committed before any code: commit {commit[:12]} changes code"
        doc = sp.blob_json(root, commit, rel, MAX_BYTES)
        if doc is None:
            return [f"{late} without it"]
        if not isinstance(doc, dict) or shape_problems(doc, needed_at(root, commit)):
            return [f"{late} while the threat model there is still incomplete"]
    return []


def load_doc(path: Path) -> tuple[dict | None, list[str]]:
    try:
        doc = json.loads(sp.read_capped(path, MAX_BYTES))
    except json.JSONDecodeError as error:
        return None, [f"{path.name} is not valid JSON: {error.msg} at line {error.lineno}"]
    except ValueError as error:
        return None, [str(error)]
    return (doc, []) if isinstance(doc, dict) else (None, [f"{path.name} must be a JSON object"])


def check(root: Path, base: str | None, branch: str | None) -> list[str]:
    root = root.resolve()
    try:
        profile = sp.load_profile(root)
        base = sp.resolve_base(root, base)
        code = [p for p in sp.changed_paths(root, base) if not sp.matches(p, profile["exempt"])]
        if not code:
            return []
        tenant, name = sp.tenant_key(root), sp.branch_name(root, branch)
    except ValueError as error:
        return [str(error)]
    rel = threat_path(name)
    if not (root / rel).is_file():
        return [f"no threat model: write {rel} (format in .agent/checklists/threat-model.md) and commit it before any code"]
    doc, problems = load_doc(root / rel)
    if doc is None:
        return problems
    ticket = text(doc.get("ticket"), "ticket", problems)
    if ticket and not TICKET.match(ticket):
        problems.append(f"ticket {ticket!r} must look like INV-12")
    elif ticket and not name.rsplit("/", 1)[-1].lower().startswith(ticket.lower() + "-") and name.rsplit("/", 1)[-1].lower() != ticket.lower():
        problems.append(f"branch {name} does not start with ticket {ticket}")
    text(doc.get("summary"), "summary", problems)
    strings(doc.get("assets"), "assets", problems)
    actors = strings(doc.get("actors"), "actors", problems)
    if "surfaces" in doc:
        strings(doc.get("surfaces"), "surfaces", problems)
    problems += threat_problems(root, doc.get("threats"), actors, profile)
    problems += coverage_problems(root, doc, code, profile, tenant)
    try:
        problems += order_problems(root, base, rel, profile["exempt"])
    except ValueError as error:
        problems.append(str(error))
    return problems


def accepted(doc: dict) -> list[str]:
    return [f"{t['id']}: {t['accepted']}" for t in doc.get("threats", []) if isinstance(t, dict) and "accepted" in t]


def main(argv: list[str]) -> int:
    if not argv or argv[0] != "check":
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    try:
        root = Path(sp.option(argv, "--root") or ".")
        problems = check(root, sp.option(argv, "--base"), sp.option(argv, "--branch"))
    except ValueError as error:
        problems = [str(error)]
    for problem in problems:
        print(f"threat-model: {problem}")
    if not problems:
        print("threat-model: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
