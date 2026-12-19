---
name: ship-ticket
description: Ship one ticket from code to a reviewed draft PR. Acceptance criteria and edge cases first, failing tests, then code, then two fresh reviewers (quality and security) for up to 3 rounds. Use when asked to work on, build or ship a ticket by its ID. Has a light mode for small changes.
---

# Ship a Ticket

Inputs: a ticket ID and the repo (default: this one). Read AGENTS.md, `.agent/project.md` and the ticket in `.claude/TICKETS.md` (or its issue). You own the ticket from code to PR, including reviewing your own work.

## Usage: scripts first, the smallest model that fits
Scripts are free; model turns cost. Let agent-check and review_gate.py decide everything a tool can, and give each agent one sharp task with only the context it needs.

| Role | Model tier (Claude) | Gets only |
| --- | --- | --- |
| Owner: build and fix | mid (Sonnet) | ticket, AGENTS.md, files found by graph or `rg -l` |
| Quality and security reviewers, round 1 | mid (Sonnet) | ticket, diff, one checklist, findings form |
| Fix re-review, rounds 2 and 3 | small (Haiku) | the fix diff and the findings it closes |
| Light mode combined review | small (Haiku) | diff, both checklists, findings form |
| Hard design call, or a finding still open after round 2 | large (Opus) | that one question and the files it touches |

- Re-review only the reviewer kind whose findings were fixed; the gate asks for nothing else.
- Never paste whole files, logs or earlier rounds into a reviewer. Never rerun the full suite to check one fix: run the failing check, then agent-check once before the verdict.
- Other agent tools: use the same tiers with their own models.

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
Scripts decide, not you. `G=python3 scripts/agent/review_gate.py`.
1. `bash scripts/agent/agent-check.sh` is green. Commit.
2. Round 1: two fresh reviewer subagents, each given only the ticket, `git diff origin/<default>...HEAD`, one checklist (`.agent/checklists/quality.md` or `security.md` with project.md) and `.agent/checklists/findings-form.md`. Rounds 2 and 3: a new fresh reviewer only for each kind the verdict names, given only `git diff <last-reviewed>..HEAD` and the findings it closes. Each writes `.agent/review/r<N>-<name>.json` and never edits. Light mode: one `combined` reviewer with both checklists. Without subagents, do separate passes and say so in the PR.
3. `$G add .agent/review/r<N>-<name>.json` for each. It refuses a malformed form and drops findings without evidence.
4. For each Critical, High or Medium: failing test, fix at the cause, then the check that stops it coming back (correction-to-check), then `$G resolve <ID> fixed --check <path>::<test name> --mechanism test|type|lint|banned-pattern|check-step`. Not real: `$G resolve <ID> rejected --reason "<why, with file:line>"`. A user correction at any time: `$G correct "<their words>"`, then handle it the same way.
5. Rerun agent-check, commit, then `$G verdict --head "$(git rev-parse HEAD)" --body .agent/evidence/pr.md --write`. It prints `Verdict:` and writes the scorecard into the PR body. "needs changes" lists exactly what is missing: do that and go to step 2 for a fix round. At most 3 rounds; "blocked" keeps the PR draft and asks the human.

## PR
- One draft PR into the default branch, title starting with the ticket ID.
- Body: `.agent/evidence/pr.md` with the Evidence section (prove-it), the review-gate scorecard, and open questions about behaviour, money or sensitive writes. Open it only after the verdict says ready for you, or blocked with the question.
- Never merge, force-push or deploy unless the human says so for this PR.
- In an interactive run, set the ticket's row in `.claude/TICKETS.md` to in-review with the PR link. Unattended runs leave that file alone.
