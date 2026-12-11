---
name: loop-retro
description: Weekly retro on the agent loop itself. Reads recent agent PRs, reviews and check logs, finds repeat mistakes, slow or flaky checks and wasted tokens, and proposes the next checks and fixes. Use weekly, or when agent runs keep failing.
---

# Loop Retro

Fix the loop before automating more of it. Automating a loop that produces slop produces more slop.

## Gather (cheaply, summaries only)
- Last 10 agent PRs: `gh pr list --search "head:agent/" --state all --limit 10 --json number,title,state,mergedAt`.
- For each: review verdict and "Act on" items (`gh pr view <n> --comments`), check results, and whether the human pushed fixes after the agent.
- Step timings and results from `.agent/evidence/history.tsv` (one line per check run: time, step, ok or fail, seconds).

## Find
1. **Repeat mistakes:** the same "Act on" or human fix twice. Each is a missing check.
2. **Slow steps:** any check over 60 seconds in the inner loop. Propose a faster split (unit vs e2e, changed files only).
3. **Flaky steps:** a check that went red then green with no code change. Propose the root-cause fix.
4. **Token waste:** runs that hit the turn cap, long CLAUDE.md or AGENTS.md, specs without checkable "done".
5. **Evidence gaps:** features touched without a feature-map proof.

## Output, at most 20 lines
```
Merged: x of y agent PRs, z needed human fixes
New checks to add: <each with mechanism, apply with correction-to-check>
Loop fixes: <slow or flaky step and the fix>
Token fixes: <what to cut>
Ready to automate more? yes or no, and why
```
Apply the checks only after the user agrees.
