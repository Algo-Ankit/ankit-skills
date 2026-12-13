---
name: ship-ticket
description: Ship one ticket from code to a reviewed draft PR. Acceptance criteria and edge cases first, failing tests, then code, then two fresh reviewers (quality and security) for up to 3 rounds. Use when asked to work on, build or ship a ticket by its ID. Has a light mode for small changes.
---

# Ship a Ticket

Inputs: a ticket ID and the repo (default: this one). Read AGENTS.md, `.agent/project.md` and the ticket in `.claude/TICKETS.md` (or its issue). You own the ticket from code to PR, including reviewing your own work. Use the strongest model you have for the build and for both reviewers (Opus in Claude Code).

If `.agent/project.md` still shows `{{...}}`, ask the human once for the missing values and fill them in.

## Mode
- **Full:** features, and anything that touches money, a sensitive write from project.md, auth, tokens or data access.
- **Light:** a small fix, docs or config. One combined review pass with both checklists, same PR rules.
- When it is not obvious which, ask the human once. Full spends more tokens.

## Quality stack, strongest layer first
Fix each mistake at the highest layer that can stop it coming back:
1. Code design: make the wrong thing impossible. One way to do each thing, clear module boundaries, strict types. No workarounds, delete unused code, never copy a bad pattern. Clean legacy you touch before you automate around it.
2. Static checks and tests: types, lint, banned patterns, tests that fail when behaviour breaks, property tests for money math.
3. Rules and skills: AGENTS.md and skills, only for what code and checks cannot enforce.
4. Review: the loop below, then the human.
5. Verification: run the real flow and attach proof (commands, responses, test names).

## Build
1. Branch off the default branch: `<ticket-id-lowercase>-<short-slug>`.
2. Write the acceptance criteria and edge cases first: empty and maximum input, duplicate or retried request, two writers at once, another tenant's id, an unauthorised user, an AI agent attempting a sensitive write.
3. If behaviour, money or a sensitive write is unclear, ask before building. With no one there, pick the safest choice and ask in the PR.
4. Failing tests first, then the code. No new comments.

## Self-review loop, before the PR
1. `bash scripts/agent/agent-check.sh` is green. Commit.
2. Two reviewers, each a fresh subagent that sees only the ticket, `git diff origin/<default>...HEAD` and one checklist: `.agent/checklists/quality.md` or `.agent/checklists/security.md` (with project.md). They never edit. Without subagents, do two separate passes and say so in the PR.
3. Each finding gets Critical, High, Medium or Low, file:line and how it breaks. For each real Critical, High or Medium: a failing test, a fix at the cause, and the check that would have caught it (correction-to-check).
4. Run the checks again and review only the new commits (`git diff <last-reviewed>..HEAD`). At most 3 rounds, until no Critical, High or Medium is left. If one is still open, keep the PR draft and say so.

## PR
- One draft PR into the default branch, title starting with the ticket ID.
- Body: check summary, proof it works, rounds run, findings fixed, findings rejected with reasons, Low findings left, open questions about behaviour, money or sensitive writes.
- Never merge, force-push or deploy unless the human says so for this PR.
- In an interactive run, set the ticket's row in `.claude/TICKETS.md` to in-review with the PR link. Unattended runs leave that file alone.
