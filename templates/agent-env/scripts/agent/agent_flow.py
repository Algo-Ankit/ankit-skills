"""Decisions the agent workflows make, kept out of YAML so they are tested.
CI runs this file from the base branch, so a PR cannot change its own rules.

pick:      stdin {"candidates": [issue...], "open": [number...]} -> issue to build
verdict:   stdin [comment...], argv SINCE (ISO time) -> ready | changes | blocked | none
rounds:    stdin [label...], argv PREFIX -> number of PREFIX-N labels on the PR
protected: stdin `git diff --numstat --no-renames` -> paths an agent branch may not change
Plain standard library only: no subprocess, no network.
"""
from __future__ import annotations

import json
import os
import re
import sys

TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
BOTS = {b.strip() for b in os.environ.get("AGENT_BOT_LOGINS", "github-actions[bot],claude[bot]").split(",") if b.strip()}
BLOCKED_LINE = re.compile(r"^[\s>*#-]*blocked by\b(.*)$", re.IGNORECASE)
HEADING = re.compile(r"^\s*#{1,6}\s")
ISSUE_REF = re.compile(r"#(\d+)")
VERDICTS = {"ready for you": "ready", "needs changes": "changes", "blocked": "blocked"}
PROTECTED_PREFIXES = (".github/", "scripts/agent/", ".claude/hooks/", ".claude/settings")
NO_DELETIONS = (".agent/checks", ".agent/banned-patterns.tsv")


def blockers(body: str | None) -> set[int]:
    found: set[int] = set()
    in_block = False
    for line in (body or "").splitlines():
        match = BLOCKED_LINE.match(line)
        if match:
            found.update(int(n) for n in ISSUE_REF.findall(match.group(1)))
            in_block = bool(HEADING.match(line))
        elif HEADING.match(line):
            in_block = False
        elif in_block:
            found.update(int(n) for n in ISSUE_REF.findall(line))
    return found


def pick(candidates: list[dict], open_numbers: set[int]) -> int | None:
    for issue in sorted(candidates, key=lambda i: i.get("number", 0)):
        if issue.get("pull_request") is not None:
            continue
        if issue.get("author_association") not in TRUSTED:
            continue
        if blockers(issue.get("body")) & open_numbers:
            continue
        return issue["number"]
    return None


def verdict_line(body: str | None) -> str | None:
    for line in (body or "").splitlines():
        text = line.strip().lstrip("*#> ").replace("**", "").strip()
        if not text:
            continue
        if text.lower().startswith("verdict:"):
            return text.split(":", 1)[1].strip().lower()
        return None
    return None


def verdict(comments: list[dict], since: str) -> str:
    latest = None
    for comment in comments:
        if (comment.get("user") or {}).get("login") not in BOTS:
            continue
        if comment.get("created_at", "") < since:
            continue
        found = verdict_line(comment.get("body"))
        if found is not None:
            latest = found
    if latest is None:
        return "none"
    for text, slug in VERDICTS.items():
        if latest.startswith(text):
            return slug
    return "blocked"


def rounds(labels: list, prefix: str) -> int:
    pattern = re.compile(rf"^{re.escape(prefix)}-\d+$")
    names = [label["name"] if isinstance(label, dict) else str(label) for label in labels]
    return sum(1 for name in names if pattern.match(name))


def protected(numstat: str) -> list[str]:
    problems = []
    for line in numstat.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        _added, removed, path = parts
        if path.startswith(PROTECTED_PREFIXES):
            problems.append(f"{path}: agent branches may not change CI, guards or hooks; ask the human")
        elif path in NO_DELETIONS and removed not in {"0", "-"}:
            problems.append(f"{path}: agent branches may add checks but not remove or weaken them")
    return problems


def main(argv: list[str]) -> int:
    commands = {"pick": 1, "verdict": 2, "rounds": 2, "protected": 1}
    if not argv or commands.get(argv[0]) != len(argv):
        print("usage: agent_flow.py pick | verdict SINCE | rounds PREFIX | protected  (input on stdin)", file=sys.stderr)
        return 2
    if argv[0] == "protected":
        problems = protected(sys.stdin.read())
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    data = json.load(sys.stdin)
    if argv[0] == "pick":
        number = pick(data.get("candidates", []), set(data.get("open", [])))
        print("" if number is None else number)
    elif argv[0] == "verdict":
        print(verdict(data, argv[1]))
    else:
        print(rounds(data, argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
