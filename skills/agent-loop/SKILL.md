---
name: agent-loop
description: Entry point for agent engineering work. Routes any request (build, fix, review, hand off, run overnight, set up a repo, learn from a mistake) to the one skill that handles it.
---

# Agent Loop

Load only the skill the request needs. Do not load the others.

| Request | Skill | Pair with, if installed |
| --- | --- | --- |
| Repo has no `scripts/agent/agent-check.sh` | `agent-env-setup` | `git-guardrails-claude-code`, `setup-pre-commit` (Matt Pocock) |
| An idea must become work an agent can do alone | `write-intent` | `grill-me` to sharpen it, `to-tickets` to split it (Matt Pocock) |
| Build a feature now | small units, then `prove-it` | `tdd`, `codebase-design` (Matt Pocock) |
| Fix a bug | reproduce, fix the root cause, then `prove-it` | `diagnosing-bugs` (Matt Pocock) |
| Build unattended (overnight, cloud, CI) | `overnight-run` | |
| Stop now, continue in another session | `night-handoff` | |
| The user corrected an agent, or a reviewer flagged a repeat mistake | `correction-to-check` | |
| Review a PR | `evidence-review` | `code-review` (Matt Pocock) for a standards pass |
| Weekly, or runs keep failing, or the loop feels slow | `loop-retro` | `retro` (Matt Pocock) for a single session |

Load a paired skill only when the step needs it. If it is not installed, the ankit skill alone covers the step.

## The loop
1. Human writes intent (`write-intent`).
2. Agent builds in small units, the edit hook catches mistakes in the turn.
3. Agent proves it (`prove-it`) and opens a draft PR with evidence.
4. A fresh agent reviews the evidence (`evidence-review`).
5. Human judges the evidence and merges. Every correction becomes a check (`correction-to-check`).
6. Weekly, fix the loop itself (`loop-retro`) before automating more.

## Always
- Find with the code graph (Graphify) or `rg -l` before reading; read line ranges.
- Run checks through `bash scripts/agent/agent-check.sh`; it prints only failures.
- One task, one branch, one draft PR. Nothing merges without the human.
