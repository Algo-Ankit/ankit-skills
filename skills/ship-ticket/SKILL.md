---
name: ship-ticket
description: Ship one ticket from code to a reviewed draft PR. Acceptance criteria and edge cases first, failing tests, then code, then two fresh reviewers (quality and security) for up to 3 rounds. Use when asked to work on, build or ship a ticket by its ID. Has a light mode for small changes.
---

# Ship a Ticket

Inputs: a ticket ID and the repo (default: this one). Read AGENTS.md, `.agent/project.md` and the ticket in `.claude/TICKETS.md` (or its issue). You own the ticket from code to PR, including reviewing your own work.

## Models and usage: scripts decide, review stays strong
Scripts are free; model turns cost. agent-check and `review_gate.py` decide everything a tool can, and each agent gets one sharp task with only the context it needs.

| Role | Model (Claude) | Gets only |
| --- | --- | --- |
| Reviewers | Opus, fresh each round: two on the first pass and on sensitive or security fixes, one checker on small fixes (`$G plan` decides) | ticket, diff, checklist, findings form |
| Owner: build and fix | `review_gate.py route` decides: Sonnet, or Opus when a changed path is in `.agent/sensitive-paths` | ticket, AGENTS.md, files found by graph or `rg -l` |
| Fixing one finding | `review_gate.py route --finding <ID>`: Opus for Critical, security, your corrections, sensitive files, or a fix reopened once | the finding's `fix`, `file:line` and failing test |

- Reviewers prove the failure and suggest a fix. The fix is a hint: the builder fixes the proven failure and shows the regression test that now passes.
- `$G plan` sizes each round; `none` ends the loop early. Before merge the gate needs the branch up to date with main, so CI re-runs the checks on what will merge.
- Run the one failing check while fixing, then agent-check once before the verdict. Never paste whole files, logs or old rounds into an agent.
- Other agent tools: same roles, their large model for reviewers.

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

Below, `G=python3 scripts/agent/review_gate.py` and `export AGENT_FINDINGS="$(bash scripts/agent/ledger-path.sh)"`: the ledger is committed on the branch so CI can recompute the verdict.

## Build
0. Pick the builder model: `rg -l <ticket terms> | $G route` (the files the ticket will touch). Use what it prints; again at fix time with `git diff --name-only origin/<default>...HEAD | $G route`.
1. Branch off the default branch: `<ticket-id-lowercase>-<short-slug>`.
2. Write the acceptance criteria and edge cases first: empty and maximum input, duplicate or retried request, two writers at once, another tenant's id, an unauthorised user, an AI agent attempting a sensitive write. Write each user-visible criterion as a runnable scenario, `name: command`, in `$(bash scripts/agent/acceptance-path.sh)`, run against the real app that `.agent/app` starts, and commit it before the code. Edge cases become tests. For a served app, the routes the ticket touches must be in the list `routes` prints: the attack pass (`[proof: attack]`) runs on them.
3. If behaviour, money or a sensitive write is unclear, ask before building. With no one there, pick the safest choice and ask in the PR.
4. Failing tests first, then the code. No new comments.

## Self-review loop, before the PR
Scripts decide, not you.
1. Commit, then `bash scripts/agent/agent-check.sh` until green on that commit (it records HEAD and whether the tree is clean).
2. Ask the script who reviews next. First `P=.agent/evidence/paths; bash scripts/agent/review-paths.sh origin/<default> HEAD "$AGENT_FINDINGS" $P` (the same paths CI judges), then `$G plan --head "$(bash scripts/agent/gate-head.sh)" --changed $P/changed --fix-changed $P/fix-changed`. It prints one of:
   - `quality+security`: two fresh Opus reviewers, each with the ticket, the acceptance file, the diff (the whole PR in round 1, else since that kind last reviewed), one checklist and the findings form. Round 1 always, and again when a Critical, a security finding, your correction or a sensitive path is in play; the verdict enforces the same rule.
   - `combined`: one fresh Opus checker with both checklists and only the fix diff; each finding names its `kind`.
   - `fix`: apply the open findings first. `none`: go to the verdict. `human`: all 3 rounds used.
   Each reviewer writes `.agent/review/r<N>-<name>.json` and never edits. Each one runs `bash scripts/agent/verify-app.sh` itself on the commit it reviews, not the builder's log, and may read related code beyond the diff (callers, tests, shared guards). A reviewer who cannot tell writes "unknown", never a guess. Light mode starts at `combined`.
3. `$G add .agent/review/r<N>-<name>.json --head "$(bash scripts/agent/gate-head.sh)"` for each: the code commit the reviewer saw, not a later ledger commit. It refuses a malformed form or a finding without a fix, and drops findings without evidence. Commit the ledger after every `add`, `resolve` or `correct`: CI refuses any ledger commit that drops or rewrites what was recorded, and never force-push the branch.
4. For each Critical, High or Medium, on the model `$G route --finding <ID>` names: make the finding's failing test pass (the `fix` is a hint), test-first, then the check that stops it coming back (correction-to-check), then `$G resolve <ID> fixed --check <path>::<name> --mechanism test|type|lint|banned-pattern|check-step`. Not real: `$G resolve <ID> rejected --reason "<why, with file:line>"`; a fresh reviewer must confirm it. A user correction at any time: `$G correct "<their words>"`, handled the same way; only the user can drop it.
5. Commit, rerun agent-check, then rerun `review-paths.sh` as in step 2, run the proof into a fresh folder, `D="$(mktemp -d)"; AGENT_PROOF_DIR="$D" bash scripts/agent/verify-app.sh`, and `$G verdict --head "$(git rev-parse HEAD)" --code-head "$(bash scripts/agent/gate-head.sh)" --changed $P/changed --fix-changed $P/fix-changed --acceptance "$(bash scripts/agent/acceptance-path.sh)" --proof "$D/proof.json" --body .agent/evidence/pr.md --write`, and commit the ledger. It prints `Verdict:` and writes the scorecard into the PR body. "needs changes" lists exactly what is missing: do that, back to step 2. "hold" means no proof from a real run on this commit, or an Evidence line it cannot check: run `verify-app.sh` on HEAD and fix the Evidence section. After round 3, "blocked" keeps the PR draft and asks the human.

## PR
- One draft PR into the default branch, title starting with the ticket ID. The `agent-gate` workflow recomputes the verdict from base-branch code and posts the `agent-gate` status; make that status required. Reviews in the ledger are recorded by the owner, so CI checks they are consistent and append-only, not that they happened: the human merge stays the last check. A local proof file is the checker's own run and anyone with the tree can write one, so CI runs every acceptance scenario again in the `checks` job, and only that run counts for `agent-gate`.
- Body: `.agent/evidence/pr.md` with the Evidence section (prove-it), where every line ends with the check or scenario that proves it, `[check: NAME]` or `[proof: NAME]`, the review-gate scorecard, and open questions about behaviour, money or sensitive writes. Open it only after the verdict says ready for you, or blocked with the question.
- Never merge, force-push or deploy unless the human says so for this PR.
- In an interactive run, set the ticket's row in `.claude/TICKETS.md` to in-review with the PR link. Unattended runs leave that file alone.
