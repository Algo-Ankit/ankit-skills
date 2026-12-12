---
name: shape-idea
description: Optional starting point for someone with no idea or no project yet, or only a vague one. Finds an idea worth building, sharpens it, and ends with agent-ready tickets. Skip it when the task is already clear.
---

# Shape an Idea

Optional. Use it only when there is nothing clear to build. A clear task goes straight to write-intent.

Matt Pocock's `/grill-me`, `/to-spec` and `/to-tickets` run only when the person types them; an agent cannot start them. If they are installed, offer the command at its step. Otherwise, or in an unattended run, do the built-in step below.

## 1. Find (only when there is no idea at all)
Ask at most 3 questions, one at a time: what the person wants from it (learn, portfolio, startup, fix their own pain), what they build with, and how many hours a week they have. Then offer 3 ideas grounded in what they already have: their repos, their notes, a chore they repeat. One line each: who it helps, the smallest useful version, why it fits them. They pick one.
For a startup idea, offer the heavier skills from the ankit-skills plugin instead, if it is installed, and say they spend more tokens: `ideation-senate` to generate and fight over ideas, then `founder-validation-gate`, `market-customer-audit`, `executive-board` or `zero-touch-automation-audit` to test the winner.

## 2. Grill
Offer `/grill-me`. Otherwise ask, one at a time, until each has an answer or an explicit assumption: who uses it first, the one job it does, what "working" looks like as something you can check, what is out of v1, and the riskiest unknown. Answer from the code or the web yourself when you can instead of asking.

## 3. Spec
Offer `/to-spec`. Otherwise write the spec in the write-intent format: Goal, Why, Done when (checkable), Out of scope, Assumptions.

## 4. Tickets
Offer `/to-tickets`. Otherwise split the spec into thin vertical slices: each one works end to end and can be shown, the riskiest first. Then run write-intent on each slice so every ticket has checkable "Done when" lines and a "Blocked by: #n" line when it depends on another.

## Rules
- Show the tickets before filing them unless the person asked you to file.
- Stop when one slice is agent-ready. The rest can wait in the backlog.
