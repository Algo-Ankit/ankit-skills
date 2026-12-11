---
name: night-handoff
description: Write HANDOFF.md so an unattended or cloud agent run can pick up the work without this session's context. Use at the end of a local session, before starting an overnight or cloud run, or when the user says "hand this off", "set up tonight's run" or "write the handoff".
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
Do not touch: <files, APIs, migrations>
Verify: <exact commands>
Open questions: <only if the run should stop and ask>
```

## Rules
- Facts only. No history of what was tried unless it failed and must not be retried (one line each).
- Point to code by path and symbol, never paste it.
- If "Done when" cannot be written as checks, the task is not ready for an unattended run. Say so instead of writing the file.
- Commit HANDOFF.md on the working branch so a cloud session or the nightly workflow can read it.
