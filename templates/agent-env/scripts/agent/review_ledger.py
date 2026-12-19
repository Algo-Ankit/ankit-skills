"""Findings form and ledger for review_gate.py: what reviewers record and how findings close.
Plain standard library only: no subprocess, no network.
"""
from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

RATINGS = ("Critical", "High", "Medium", "Low")
BLOCKING = {"Critical", "High", "Medium"}
REVIEWERS = {"quality": "Q", "security": "S", "combined": "C"}
MECHANISMS = ("type", "lint", "banned-pattern", "test", "check-step", "prose")
REVIEWER_MODEL = "opus"
BUILDER_MODEL = "sonnet"
ESCALATED_MODEL = "opus"
ESCALATE_AFTER = 1
DEFAULT_SENSITIVE = ("*auth*", "*login*", "*session*", "*token*", "*secret*", "*crypto*", "*password*", "*credential*",
                     "*oauth*", "*jwt*", "*rbac*", "*permission*", "*security*", "*tenant*", "*payment*", "*billing*",
                     "*invoice*", "*money*", "*wallet*", "*ledger*", "*checkout*", "*refund*", "*payout*", "*charge*",
                     "*currency*", "*stock*", "*inventory*", "*vendor*", "*purchase*", "*migration*", "*.sql", "*schema*",
                     "*[/_.-]order*", "order*", "*[/_.-]tax[/_.s-]*", "tax[/_.s-]*", "*[/_.-]cart[/_.s-]*", "cart[/_.s-]*", "*[/_.-]role[/_.s-]*", "role[/_.s-]*",
                     "*[/_.-]pric*", "pric*", ".agent/design-*", ".agent/boundaries")
SHA = re.compile(r"^[0-9a-f]{7,64}$")
DEFAULT_REQUIRED = ("lint", "types", "boundaries", "tests", "secrets", "deps-audit", "dead-code", "complexity", "duplication", "size", "no-new-comments")
MAX_ROUNDS = 3
MAX_FINDINGS = 50
MAX_TEXT = 2000
MAX_PATH = 300
MAX_REVIEW_BYTES = 256 * 1024
MAX_FILE_BYTES = 1024 * 1024
MIN_EVIDENCE = 15
RUBRIC_RULE = re.compile(r"^D[1-8]$")


def empty_ledger() -> dict:
    return {"seq": 0, "reviews": [], "findings": []}


def next_seq(ledger: dict) -> int:
    ledger["seq"] = ledger.get("seq", 0) + 1
    return ledger["seq"]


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


def parse_finding(raw: object, reviewer: str) -> dict | None:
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
        "fix": text(raw.get("fix"), "fix (a suggested change and where; a hint, the failing test is the proof)"),
        "kind": raw.get("kind") if reviewer == "combined" else reviewer,
    }
    if item["kind"] not in ("quality", "security"):
        raise ValueError("a combined reviewer's finding needs kind: quality or security")
    item.update(rubric_fields(raw, item))
    if len(item["evidence"]) < MIN_EVIDENCE and not item["failing_test"]:
        return None
    return item


def rubric_fields(raw: dict, item: dict) -> dict:
    if "rule" not in raw:
        return {}
    rule = raw["rule"]
    if not isinstance(rule, str) or not RUBRIC_RULE.match(rule):
        raise ValueError("rule must be a design rubric id from D1 to D8 (.agent/checklists/design.md)")
    if not re.search(re.escape(item["file"]) + r":\d", item["evidence"]):
        raise ValueError(f"rule {rule}: evidence must cite {item['file']}:<line> for the code it judges")
    return {"rule": rule}


def reopen(ledger: dict, ids: object, seq: int) -> None:
    if not isinstance(ids, list) or len(ids) > MAX_FINDINGS:
        raise ValueError("reopens must be a list of finding ids")
    for fid in ids:
        item = find(ledger, fid if isinstance(fid, str) else "")
        if item["status"] == "open":
            raise ValueError(f"{fid} is still open; only a closed finding can be reopened")
        item.update(status="open", attempts=item.get("attempts", 0) + 1, reopened_seq=seq)
        item.pop("check", None)


def add(ledger: dict, raw_text: str, head: str) -> list[str]:
    if not isinstance(head, str) or not SHA.match(head):
        raise ValueError("--head SHA: the commit this review saw")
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
    if round_ < max((r["round"] for r in ledger["reviews"]), default=1):
        raise ValueError(f"round {round_} is lower than a round already recorded")
    parsed = [parse_finding(item, reviewer) for item in raw]
    seq = next_seq(ledger)
    reopen(ledger, doc.get("reopens", []), seq)
    dropped = [f"dropped {i + 1}: no evidence (give {MIN_EVIDENCE}+ characters or a failing_test)" for i, f in enumerate(parsed) if f is None]
    kept = [f for f in parsed if f is not None]
    prefix = REVIEWERS[reviewer]
    for n, item in enumerate(kept, 1):
        item.update(id=f"{prefix}{round_}-{n}", reviewer=reviewer, round=round_, status="open")
        ledger["findings"].append(item)
    ledger["reviews"].append({"reviewer": reviewer, "round": round_, "head": head, "seq": seq})
    return dropped


def find(ledger: dict, fid: str) -> dict:
    for item in ledger["findings"]:
        if item["id"] == fid:
            return item
    raise ValueError(f"no finding {fid}")


def resolve(ledger: dict, fid: str, status: str, check: str | None = None, mechanism: str | None = None, reason: str | None = None) -> None:
    item = find(ledger, fid)
    human = item["reviewer"] == "human"
    if status == "rejected":
        if human:
            raise ValueError(f"{fid} is the human's correction: fix it with a check, or ask them to drop it")
        item.update(status="rejected", reason=text(reason, "reason"), closed_seq=next_seq(ledger))
        return
    if status != "fixed":
        raise ValueError("status must be fixed or rejected")
    if mechanism not in MECHANISMS:
        raise ValueError(f"--mechanism must be one of {', '.join(MECHANISMS)}")
    if mechanism == "prose":
        if human or item["rating"] in ("Critical", "High"):
            raise ValueError(f"{fid} needs a real check: prose closes only Medium or Low reviewer findings")
        item.update(status="fixed", mechanism="prose", reason=text(reason, "reason (why no tool can check it)"), closed_seq=next_seq(ledger))
        return
    if not check or "::" not in check:
        raise ValueError("a fixed finding names the check that stops it coming back: --check PATH::NAME")
    safe_path(check.split("::", 1)[0], "check")
    item.update(status="fixed", mechanism=mechanism, check=text(check, "check"), closed_seq=next_seq(ledger))


def correct(ledger: dict, words: str) -> None:
    n = sum(1 for f in ledger["findings"] if f["reviewer"] == "human") + 1
    ledger["findings"].append({
        "id": f"H-{n}", "reviewer": "human", "round": 0, "rating": "High", "file": "", "line": 0,
        "problem": text(words, "correction"), "evidence": "human correction", "failing_test": "", "fix": "",
        "status": "open",
    })


def route_paths(paths: list[str], globs) -> str:
    hit = any(fnmatch.fnmatch(path.lower(), g.lower()) for path in paths for g in globs)
    return ESCALATED_MODEL if hit else BUILDER_MODEL


def route_finding(ledger: dict, fid: str, globs=DEFAULT_SENSITIVE) -> str:
    item = find(ledger, fid)
    hard = item.get("attempts", 0) >= ESCALATE_AFTER or item["rating"] == "Critical" or item["reviewer"] == "human" or item.get("kind", item["reviewer"]) == "security"
    return ESCALATED_MODEL if hard or (item["file"] and route_paths([item["file"]], globs) == ESCALATED_MODEL) else BUILDER_MODEL


def read_capped(path: Path) -> str:
    if not path.is_file():
        return ""
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{path} is over {MAX_FILE_BYTES} bytes")
    return path.read_text(encoding="utf-8", errors="replace")


def load(path: Path) -> dict:
    data = read_capped(path)
    if not data:
        return empty_ledger()
    ledger = json.loads(data)
    if not well_formed(ledger):
        raise ValueError(f"{path} is not a findings ledger; delete it to start over")
    return ledger


def well_formed(ledger: object) -> bool:
    if not isinstance(ledger, dict) or not isinstance(ledger.get("reviews"), list) or not isinstance(ledger.get("findings"), list):
        return False
    review_types = {"reviewer": str, "round": int, "seq": int, "head": str}
    finding_types = {"id": str, "status": str, "rating": str, "reviewer": str, "round": int, "file": str, "problem": str}
    if not all(isinstance(r, dict) and all(isinstance(r.get(k), t) for k, t in review_types.items()) and SHA.match(r["head"])
               for r in ledger["reviews"]):
        return False
    rounds = [r["round"] for r in sorted(ledger["reviews"], key=lambda r: r["seq"])]
    return rounds == sorted(rounds) and all(
        isinstance(f, dict) and all(isinstance(f.get(k), t) for k, t in finding_types.items()) for f in ledger["findings"])


def globs(root: Path, name: str, default) -> list[str]:
    path = root / name
    if not path.is_file():
        return list(default)
    return [s.strip() for s in read_capped(path).splitlines() if s.strip() and not s.startswith("#")]


FROZEN = ("reviewer", "round", "rating", "file", "line", "problem", "evidence", "failing_test", "fix", "kind", "rule")


def append_only(old: dict, new: dict) -> list[str]:
    problems = []
    if new["reviews"][:len(old["reviews"])] != old["reviews"]:
        problems.append("a recorded review was changed or removed")
    current = {f["id"]: f for f in new["findings"]}
    for f in old["findings"]:
        now = current.get(f["id"])
        if now is None:
            problems.append(f"{f['id']} was removed from the ledger")
        elif any(now.get(k) != f.get(k) for k in FROZEN):
            problems.append(f"{f['id']}: what the reviewer wrote was changed")
        elif f["reviewer"] == "human" and now["status"] not in ("open", "fixed"):
            problems.append(f"{f['id']} is the human's correction and can only be fixed")
    return problems


def read_paths(name: str | None) -> list[str]:
    text = read_capped(Path(name)) if name else ""
    return [p for p in (text.split("\0") if "\0" in text else text.splitlines()) if p]


def read_fix_records(name: str | None) -> list[tuple[str, str]]:
    records = []
    for item in read_paths(name):
        kind, sep, path = item.partition("\t")
        if sep and kind in ("quality", "security") and path:
            records.append((kind, path))
    return records


def option(args: list[str], name: str) -> str | None:
    if name in args:
        i = args.index(name)
        if i + 1 < len(args):
            return args[i + 1]
        raise ValueError(f"{name} needs a value")
    return None
