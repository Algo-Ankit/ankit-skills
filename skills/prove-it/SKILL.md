---
name: prove-it
description: Prove a change works by running the checks and the real app path from the feature map, and save evidence (test names, short logs, screenshots) for the PR. Use before calling any work done.
---

# Prove It

Reviewers judge evidence, not diffs. Evidence must come from running the real thing.

## Steps
1. Run `bash scripts/agent/agent-check.sh`. If red, fix the cause and rerun only the failing check, then the full run once. Its `acceptance` step runs `verify-app.sh`: every scenario in the branch's acceptance file, against the real app, on the committed code, with redacted logs in `.agent/evidence/proof/`.
2. For each feature the diff touches, find its row in `.agent/feature-map.md` and run its proof.
   - Test or CLI proof: run it, keep the command and the last lines of output.
   - Web UI proof: drive it with the browser tool the session has (Playwright, Chrome DevTools) and save a screenshot of the end state to `.agent/evidence/`.
   - No row yet: add one with the cheapest proof that would catch a regression, then run it.
3. **Blast radius:** list callers of what changed (code graph or `rg`) outside the diff. For each that a test does not already cover, run one proof or say why it is safe.
4. If a proof is slow or flaky, say so in the PR and suggest the fix for `loop-retro`; do not retry more than twice.
5. Write the Evidence section of the PR body: one line per claim, its result in a few words, ending with what proves it: `[check: NAME]` for a step in `.agent/checks.md`, `[proof: NAME]` for an acceptance scenario. The review gate holds the PR on a line with neither, or one naming something that did not pass on this commit. In CI, `.agent/evidence/` is uploaded as the run's evidence artifact.

## Rules
- Never claim a proof you did not run. "Not run: reason" is a valid line. When you cannot tell, write "unknown", never a guess.
- Keep logs short in the PR: last 10 lines; full logs stay in `.agent/evidence/logs/`.
