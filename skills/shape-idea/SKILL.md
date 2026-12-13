---
name: shape-idea
description: Starting point for a new project or a vague idea. Grills the idea, writes a spec and splits it into agent-ready tickets in .claude/TICKETS.md, using Matt Pocock's skills when installed. Skip it when the task is already clear.
---

# Shape an Idea

Use it for a new project or when there is nothing clear to build. A clear task goes straight to write-intent, then ship-ticket.

The `/` steps are Matt Pocock's skills (github.com/mattpocock/skills, install with `/plugin marketplace add mattpocock/skills`; not copied here). Some run only when the person types them: offer the command at its step. When they are not installed, or no one is there, do the built-in step.

## 0. Set up (new repo only)
If `scripts/agent/agent-check.sh` is missing, run `bash <ankit-skills>/setup.sh .` first. It adds AGENTS.md, the checks, `.agent/project.md` and `.claude/TICKETS.md`.

## 1. Find (only when there is no idea at all)
Ask at most 3 questions, one at a time: what the person wants from it (learn, portfolio, startup, fix their own pain), what they build with, and how many hours a week they have. Then offer 3 ideas grounded in what they already have: their repos, their notes, a chore they repeat. One line each: who it helps, the smallest useful version, why it fits them. They pick one.
For a startup idea, offer the heavier skills from this plugin, and say they spend more tokens: `ideation-senate` to generate and fight over ideas, then `founder-validation-gate`, `market-customer-audit`, `executive-board` or `zero-touch-automation-audit` to test the winner.

## 2. Grill
Offer `/grill-me`, or `/grill-with-docs` to also write the glossary and decisions as it goes (`/domain-modeling`). Otherwise ask, one at a time, until each has an answer or an explicit assumption: who uses it first, the one job it does, what "working" looks like as something you can check, what is out of v1, and the riskiest unknown. Answer from the code or the web yourself when you can instead of asking.
Fill `.agent/project.md` from the answers: tenant key, money unit, sensitive writes.

## 3. Spec
Work bigger than one agent session can hold: offer `/wayfinder` to map the decisions first. Then offer `/to-spec`. Otherwise write the spec in the write-intent format: Goal, Why, Done when (checkable), Out of scope, Assumptions.

## 4. Tickets
Offer `/to-tickets`. Otherwise split the spec into thin vertical slices: each one works end to end and can be shown, the riskiest first, with checkable "Done when" lines, edge cases and "Blocked by".
Either way, every ticket gets a short ID (for example INV-01) and one row in the `.claude/TICKETS.md` table, with its full text below the table or in the file `/to-tickets` wrote.

## Rules
- Show the tickets before filing them unless the person asked you to file.
- Stop when the first ticket is agent-ready, then hand it to ship-ticket.
