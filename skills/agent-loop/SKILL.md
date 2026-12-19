---
name: agent-loop
description: Entry point for agent engineering work. Routes any request (find an idea, plan, build, fix, review, act on feedback, hand off, run overnight, set up a repo, learn from a mistake) to the one skill that handles it.
---

# Agent Loop

Load only the skill the request needs. Do not load the others. Skills marked `/` are Matt Pocock's and run only when the person types them; offer the command, and use the ankit skill alone when it is not installed or no one is there.

| Request | Skill | Pair with |
| --- | --- | --- |
| New project, or no idea yet, or only a vague one | `bash <ankit-skills>/setup.sh .`, then `shape-idea` | `/grill-me`, `/wayfinder`, `/to-spec`, `/to-tickets` |
| A startup idea to generate or test | `ideation-senate`, then `founder-validation-gate`, `market-customer-audit`, `executive-board`, `zero-touch-automation-audit` | only if the ankit-skills plugin is installed; ask first: they spend many tokens |
| Repo has no `scripts/agent/agent-check.sh` | `agent-env-setup` | `git-guardrails-claude-code`, `setup-pre-commit` |
| A clear idea must become work an agent can do alone | `write-intent` | `/grill-me` to sharpen, `/to-tickets` to split |
| Work on or ship a ticket by its ID | `ship-ticket` | `tdd`, `codebase-design` |
| Build a feature now | small units, then `prove-it` | `tdd`, `codebase-design` |
| Fix a bug | reproduce, fix the root cause, then `prove-it` | `diagnosing-bugs` |
| Red checks or review findings on a PR | `address-feedback` | |
| Build unattended (overnight, cloud, CI) | `overnight-run` | |
| Stop now, continue in another session | `night-handoff` | |
| The user corrected an agent, or a reviewer flagged a repeat mistake | `correction-to-check` | |
| Review a PR | `evidence-review` | `code-review` for a standards pass |
| Is this PR ready? | `python3 scripts/agent/review_gate.py verdict --head "$(git rev-parse HEAD)"` | never judge readiness by feel |
| Weekly, or runs keep failing, or the loop feels slow | `loop-retro` | `/retro` for one session |

## The loop
1. Human decides what to build and writes intent (`write-intent`; `shape-idea` first only if there is no clear idea).
2. Agent builds in small units; the edit hook catches mistakes in the turn.
3. Agent proves it (`prove-it`) and opens a draft PR with evidence.
4. CI runs checks, then a fresh agent reviews the evidence (`evidence-review`): `bash scripts/agent/agent-local.sh review N` locally, or the cloud workflow if the repo opted in.
5. On red checks or "needs changes", a fix run acts on it (`address-feedback`) and turns repeat mistakes into checks: 2 rounds, plus 2 for the human's requested changes.
6. Human judges the finished evidence and merges. Each correction becomes a check (`correction-to-check`).
7. Weekly, fix the loop itself (`loop-retro`) before automating more.

## Always
- Find with the code graph (Graphify) or `rg -l` before reading; read line ranges.
- Run checks through `bash scripts/agent/agent-check.sh`; it prints only failures.
- Reviewers fill `.agent/checklists/findings-form.md`; `review_gate.py` decides ready, changes or blocked.
- One ticket, one branch, one draft PR, title starting with the ticket ID. Nothing merges without the human.
