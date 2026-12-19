"""Decisions the agent workflows make, kept out of YAML so they are tested.
CI runs this file from the base branch, so a PR cannot change its own rules.

pick:      stdin {"candidates": [issue...], "open": [number...]} -> buildable issues,
           oldest first, one per line (the workflow confirms the author can write)
verdict:   stdin [comment...], argv SINCE [BODY_OUT] -> ready | changes | blocked | none;
           writes the matched comment to BODY_OUT
rounds:    stdin [label...], argv PREFIX -> number of PREFIX-N labels on the PR
protected: stdin `git -c core.quotePath=false diff --text -z --numstat --no-renames`
           -> paths an agent branch may not change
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
ISSUE_REF = re.compile(r"(?<![\w/.-])#(\d+)")
LIST_ITEM = re.compile(r"^\s*[-*+]\s")
VERDICTS = {"ready for you": "ready", "needs changes": "changes", "blocked": "blocked"}
# CI, the kit's scripts, and anything that steers an agent (skills, hooks,
# settings, MCP servers, agent instructions) are the human's to change.
PROTECTED_PREFIXES = (".github/", "scripts/agent/", ".claude/", ".agent/setup", ".mcp.json", ".gitattributes", "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md", ".agent/project.md", ".agent/checklists/",
                      ".agent/test-strength", ".agent/mutation-accepted")
PROTECTED_NAMES = ("/.gitattributes", "/CLAUDE.md", "/CLAUDE.local.md", "/AGENTS.md", "/GEMINI.md", "/.agent/project.md",
                   "/.agent/test-strength", "/.agent/mutation-accepted")
PROTECTED_LOWER = tuple(p.lower() for p in PROTECTED_PREFIXES)
NAMES_LOWER = tuple(n.lower() for n in PROTECTED_NAMES)
NO_DELETIONS = (".agent/checks", ".agent/banned-patterns.tsv", ".agent/required-checks", ".agent/sensitive-paths")


def blockers(body: str | None) -> set[int]:
    found: set[int] = set()
    in_block = False
    for line in (body or "").splitlines():
        match = BLOCKED_LINE.match(line)
        if match:
            found.update(int(n) for n in ISSUE_REF.findall(match.group(1)))
            in_block = True
        elif HEADING.match(line):
            in_block = False
        elif in_block and (LIST_ITEM.match(line) or not line.strip()):
            found.update(int(n) for n in ISSUE_REF.findall(line))
        elif in_block:
            in_block = False
    return found


def eligible(candidates: list[dict], open_numbers: set[int]) -> list[int]:
    found = []
    for issue in sorted(candidates, key=lambda i: i.get("number", 0)):
        if issue.get("pull_request") is not None:
            continue
        if issue.get("author_association") not in TRUSTED:
            continue
        if blockers(issue.get("body")) & open_numbers:
            continue
        found.append(issue["number"])
    return found


def pick(candidates: list[dict], open_numbers: set[int]) -> int | None:
    found = eligible(candidates, open_numbers)
    return found[0] if found else None


def verdict_line(body: str | None) -> str | None:
    for line in (body or "").splitlines():
        text = line.strip().lstrip("*#> ").replace("**", "").strip()
        if not text:
            continue
        if text.lower().startswith("verdict:"):
            return text.split(":", 1)[1].strip().lower()
        return None
    return None


def verdict(comments: list[dict], since: str) -> tuple[str, str]:
    latest, body = None, ""
    for comment in comments:
        if (comment.get("user") or {}).get("login") not in BOTS:
            continue
        if comment.get("created_at", "") < since:
            continue
        found = verdict_line(comment.get("body"))
        if found is not None:
            latest, body = found, comment.get("body") or ""
    if latest is None:
        return "none", ""
    for text, slug in VERDICTS.items():
        if latest.startswith(text):
            return slug, body
    return "blocked", body


def rounds(labels: list, prefix: str) -> int:
    pattern = re.compile(rf"^{re.escape(prefix)}-\d+$")
    names = [label["name"] if isinstance(label, dict) else str(label) for label in labels]
    return sum(1 for name in names if pattern.match(name))


def protected(numstat: str) -> list[str]:
    problems = []
    for record in numstat.split("\0"):
        parts = record.strip("\n").split("\t", 2)
        if len(parts) != 3:
            continue
        _added, removed, path = parts
        # Case-insensitive: on macOS and Windows .Claude/ and claude.md are the same files.
        low = path.lower()
        if low.startswith(PROTECTED_LOWER) or low.endswith(NAMES_LOWER) or "/.claude/" in low or "/.agent/checklists/" in low:
            problems.append(f"{path}: agent branches may not change CI, guards, hooks, skills or agent instructions; ask the human")
        elif low in NO_DELETIONS and removed != "0":
            problems.append(f"{path}: agent branches may add checks but not remove or weaken them")
    return problems


def main(argv: list[str]) -> int:
    commands = {"pick": (1,), "verdict": (2, 3), "rounds": (2,), "protected": (1,)}
    if not argv or len(argv) not in commands.get(argv[0], ()):
        print("usage: agent_flow.py pick | verdict SINCE [BODY_OUT] | rounds PREFIX | protected  (input on stdin)", file=sys.stderr)
        return 2
    if argv[0] == "protected":
        problems = protected(sys.stdin.read())
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    data = json.load(sys.stdin)
    if argv[0] == "pick":
        for number in eligible(data.get("candidates", []), set(data.get("open", []))):
            print(number)
    elif argv[0] == "verdict":
        slug, body = verdict(data, argv[1])
        if len(argv) == 3:
            with open(argv[2], "w", encoding="utf-8") as out:
                out.write(body)
        print(slug)
    else:
        print(rounds(data, argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
