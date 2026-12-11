---
name: night-handoff
description: Write a 40-line HANDOFF.md so a cold cloud or overnight run can continue this session's work. Use when ending a session or handing work to an unattended run.
---

# Night Handoff

The next agent starts cold and pays tokens for every word it reads. Give it exactly what it needs and nothing it can find itself.

## Write HANDOFF.md at the repo root, at most 40 lines

```
# Handoff: <task in a few words>
Goal: <one sentence, user-visible outcome>
Done when: <checkable conditions: agent-check green, feature-map proof X passes, ...>
Constraints: <decisions already made and why, in one line each>
Start here: <2 to 5 files or symbols, found via the code graph>
Out of scope: <files, APIs, migrations not to touch>
Verify: <exact commands>
Open questions: <only if the run should stop and ask>
```

## Rules
- Facts only. No history of what was tried unless it failed and must not be retried (one line each).
- Point to code by path and symbol, never paste it.
- If "Done when" cannot be written as checks, the task is not ready for an unattended run. Say so instead of writing the file.
- Commit and push HANDOFF.md on the working branch, then start a cloud Claude Code session on that branch: "run overnight-run on HANDOFF.md". The nightly workflow reads issues instead; for it, use write-intent.
