---
name: correction-to-check
description: Turn a correction of an agent mistake into a deterministic check (type, lint rule, banned pattern, test) instead of a prose rule. Use whenever the user corrects agent output or a reviewer flags a repeat mistake.
---

# Correction to Check

A prose rule costs tokens on every turn and is still ignored sometimes. A check costs nothing until it fires and is never ignored. Every accepted review finding and every user correction goes through this skill: the review gate will not pass a fix without one.

## Pick the strongest mechanism that fits, in this order
1. **Make it impossible:** a type, schema, or API shape that cannot express the mistake.
2. **Lint rule:** an existing rule in the repo's linter, or a small custom rule, or a dependency/import boundary rule.
3. **Banned pattern:** a line in `.agent/banned-patterns.tsv` (regex, globs, message). Use when a regex is enough.
4. **Test:** a unit, property or e2e test that fails on the mistake.
5. **CI or hook step:** a new line in `.agent/checks`.
6. **Prose:** only if none of the above can express it. One line in AGENTS.md, and say why it cannot be checked. On an `agent/` branch, put the proposed line in the PR body instead: agent branches may not edit AGENTS.md, CLAUDE.md or `.claude/`.

## Steps
1. State the mistake in one sentence and the correct behavior in one sentence.
2. Choose the mechanism. Write the error message for an agent: what is wrong and what to do instead, never just "not allowed".
3. Prove it: show the check failing on the bad code and passing on the fixed code. Run only the affected check, not the whole suite.
4. Run `bash scripts/agent/agent-check.sh` once to confirm nothing else broke. If existing code violates the new check, fix it in the same change or scope the check with globs and list the debt.
5. Remove any prose rule this check replaces.
6. Record it: `python3 scripts/agent/review_gate.py resolve <ID> fixed --check <path>::<name> --mechanism <type|lint|banned-pattern|test|check-step|prose>` (a user correction first gets an ID with `review_gate.py correct "<their words>"`). The verdict refuses a fix whose check is not in the repo, and lists it in the PR scorecard.

## Output
The check, the proof (fail then pass, a few lines each), and the removed prose if any.
