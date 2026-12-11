---
name: write-intent
description: Turn an idea, bug or request into an agent-ready spec with checkable "done" conditions, as a GitHub issue labeled agent-ready or a HANDOFF.md. Use when the user describes work for an agent to do later.
---

# Write Intent

The human's job is deciding what to build and saying what "done" looks like. The agent's job here is to make that intent precise and cheap to read, not to design the solution.

No clear idea yet? Use shape-idea first. A clear one can be sharpened with `/grill-me` (Matt Pocock) if installed.

## Steps
1. Ask at most 3 questions, only where the answer changes what gets built. Otherwise pick the reasonable default and write it down as an assumption.
2. Locate the affected code with the code graph (Graphify) or `rg -l`. Name files and symbols; do not paste code.
3. Write the spec, at most 30 lines:
```
Goal: <one sentence, what the user sees>
Why: <one sentence>
Done when:
- [ ] bash scripts/agent/agent-check.sh is green
- [ ] <feature-map proof that must pass, or a new proof to add to .agent/feature-map.md>
- [ ] <each behavior as a checkable statement>
Start here: <files and symbols>
Out of scope: <what not to touch>
Assumptions: <defaults you chose>
Size: S (under 200 changed lines) | M | L (split it)
Blocked by: <#n, or none>
```
4. If size is L, split it into thin vertical slices (each works end to end and can be shown), riskiest first. Give each slice its own spec with a `Blocked by: #n` line for the issues it waits on; the nightly run skips an issue while a blocker is open.
5. If every "Done when" line is checkable, create the issue (`gh issue create --label agent-ready`) or write HANDOFF.md. If not, show the spec to the user and say which line cannot be checked yet.

## Rules
- A spec with no checkable "done" is not ready. Say so; do not label it.
- Show the issue text to the user before creating it unless they asked you to file it.
