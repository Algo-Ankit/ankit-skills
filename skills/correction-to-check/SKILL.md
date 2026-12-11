---
name: correction-to-check
description: Turn a correction of an agent's mistake into a deterministic check so it never happens again, instead of adding prose to CLAUDE.md. Use whenever the user corrects agent output ("don't do X", "we never use Y", "you broke Z again"), when a reviewer flags a repeat mistake, or when asked to add a rule.
---

# Correction to Check

A prose rule costs tokens on every turn and is still ignored sometimes. A check costs nothing until it fires and is never ignored.

## Pick the strongest mechanism that fits, in this order
1. **Make it impossible:** a type, schema, or API shape that cannot express the mistake.
2. **Lint rule:** an existing rule in the repo's linter, or a small custom rule, or a dependency/import boundary rule.
3. **Banned pattern:** a line in `.agent/banned-patterns.tsv` (regex, globs, message). Use when a regex is enough.
4. **Test:** a unit, property or e2e test that fails on the mistake.
5. **CI or hook step:** a new line in `.agent/checks`.
6. **Prose:** only if none of the above can express it. One line in CLAUDE.md, and say why it cannot be checked.

## Steps
1. State the mistake in one sentence and the correct behavior in one sentence.
2. Choose the mechanism. Write the error message for an agent: what is wrong and what to do instead, never just "not allowed".
3. Prove it: show the check failing on the bad code and passing on the fixed code. Run only the affected check, not the whole suite.
4. Run `bash scripts/agent/agent-check.sh` once to confirm nothing else broke. If existing code violates the new check, fix it in the same change or scope the check with globs and list the debt.
5. Remove any prose rule this check replaces.
6. Add a line under "Corrections turned into checks" in the PR body.

## Output
The check, the proof (fail then pass, a few lines each), and the removed prose if any.
