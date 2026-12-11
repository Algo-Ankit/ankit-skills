"""Decisions the agent workflows make, kept out of YAML so they are tested.

pick:    stdin {"candidates": [issue...], "open": [number...]} -> first issue to build
verdict: stdin [comment...], argv SINCE (ISO time) -> ready | changes | blocked | none
rounds:  stdin [label...] -> number of agent-fix-N labels already on the PR
Plain standard library only: no subprocess, no network.
"""
from __future__ import annotations

import json
import re
import sys

TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
BOT = "github-actions[bot]"
BLOCKED_LINE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?blocked by\b(.*)$", re.IGNORECASE | re.MULTILINE)
ISSUE_REF = re.compile(r"#(\d+)")
FIX_LABEL = re.compile(r"^agent-fix-\d+$")
VERDICTS = {"ready for you": "ready", "needs changes": "changes", "blocked": "blocked"}


def blockers(body: str | None) -> set[int]:
    found: set[int] = set()
    for rest in BLOCKED_LINE.findall(body or ""):
        found.update(int(n) for n in ISSUE_REF.findall(rest))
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


def verdict(comments: list[dict], since: str) -> str:
    latest = None
    for comment in comments:
        if (comment.get("user") or {}).get("login") != BOT:
            continue
        if comment.get("created_at", "") < since:
            continue
        first = (comment.get("body") or "").strip().splitlines()[:1]
        if first and first[0].lower().startswith("verdict:"):
            latest = first[0].split(":", 1)[1].strip().lower()
    if latest is None:
        return "none"
    for text, slug in VERDICTS.items():
        if latest.startswith(text):
            return slug
    return "blocked"


def rounds(labels: list) -> int:
    names = [label["name"] if isinstance(label, dict) else str(label) for label in labels]
    return sum(1 for name in names if FIX_LABEL.match(name))


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in {"pick", "verdict", "rounds"}:
        print("usage: agent_flow.py pick | verdict SINCE | rounds   (JSON on stdin)", file=sys.stderr)
        return 2
    data = json.load(sys.stdin)
    if argv[0] == "pick":
        number = pick(data.get("candidates", []), set(data.get("open", [])))
        print("" if number is None else number)
    elif argv[0] == "verdict":
        if len(argv) != 2:
            print("verdict needs SINCE", file=sys.stderr)
            return 2
        print(verdict(data, argv[1]))
    else:
        print(rounds(data))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
