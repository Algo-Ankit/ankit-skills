---
name: loop-retro
description: Weekly retro on the agent loop itself. Reads recent agent PRs, reviews and check logs, finds repeat mistakes, slow or flaky checks and wasted tokens, and proposes the next checks and fixes. Use weekly, or when agent runs keep failing.
---

# Loop Retro

Fix the loop before automating more of it. Automating a loop that produces slop produces more slop.

## Gather (cheaply, summaries only; CI keeps no local history, so use GitHub)
- Agent PRs: `gh pr list --search "head:agent/" --state all --limit 20 --json number,title,state,labels,mergedAt`. Labels tell the story: `agent-fix-N` (fix rounds from checks and review), `agent-hfix-N` (rounds from your requested changes), `agent-needs-human` (the loop gave up).
- For PRs that needed fixes or a human: the "Verdict:" comments and their "Act on" and "Make it a check" items (`gh pr view <n> --comments`).
- Check runs: `gh run list --workflow agent-pr.yml --limit 30 --json conclusion,createdAt,updatedAt,headBranch` for pass rate and duration; failed issue builds carry the `agent-failed` label.
- Local runs only: step timings in `.agent/evidence/history.tsv` (time, step, ok or fail, seconds).

## Find
1. **Repeat mistakes:** the same "Act on" or human fix twice. Each is a missing check.
2. **Slow steps:** any check over 60 seconds in the inner loop. Propose a faster split (unit vs e2e, changed files only).
3. **Flaky steps:** a check that went red then green with no code change. Propose the root-cause fix.
4. **Token waste:** runs that hit the turn cap, long CLAUDE.md or AGENTS.md, specs without checkable "done".
5. **Evidence gaps:** features touched without a feature-map proof.

## Output, at most 20 lines
```
Merged: x of y agent PRs; z fixed themselves; w needed a human
New checks to add: <each with mechanism, apply with correction-to-check>
Loop fixes: <slow or flaky step and the fix>
Token fixes: <what to cut>
Ready to automate more? yes or no, and why
```
Apply the checks only after the user agrees.
