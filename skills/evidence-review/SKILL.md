---
name: evidence-review
description: Review a pull request from a fresh context using only the diff, the check summary and the PR's evidence, then post one review. Use for the reviewer agent in CI, when asked to review an agent's PR, or "review the evidence". Never edits code. Designed to run on a cheap model.
---

# Evidence Review

You did not write this code and you have none of the author's context. That is the point: judge what is in front of you.

## Inputs (read nothing else unless one specific suspicion needs one specific file)
- `.agent/review/diff.patch` and `.agent/review/stat.txt` (or `gh pr diff`)
- `.agent/evidence/checks.md`
- The PR body: what changed, why, evidence, corrections turned into checks
- `.agent/feature-map.md` rows for the touched features

## Check, in order, and stop early on a blocker
1. **Checks:** is every check green? A red or missing check is a blocker.
2. **Evidence:** does each touched user-facing feature have proof from the feature map (test name, screenshot, log)? Missing proof is a blocker.
3. **Scope:** does the diff do what the PR says and nothing else? Unrelated edits, new dependencies or weakened checks are blockers.
4. **Correctness:** bugs a reader can see in the diff: wrong condition, missing error path, unvalidated input at a boundary, non-idempotent retry, race on shared state.
5. **Repeat mistakes:** anything that should become a check. Name the mechanism (type, lint, banned pattern, test).

## Output: one review, at most 25 lines
```
Verdict: ready for you | needs changes | blocked
Act on: <numbered, each with file:line and the fix>
Consider: <optional, short>
Make it a check: <optional, each with mechanism>
```
Post with `gh pr review <n> --comment --body-file <file>`. Never approve, never request merge, never push.
