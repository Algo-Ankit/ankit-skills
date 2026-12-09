---
name: ideation-senate
description: Adversarial 10-agent startup ideation senate with live web research, cross-fire teardowns, forced reworks, a batched zero-truncation Chief Judge, and an automatic Sudden-Death quality gate (>= 75/100). Use when discovering, stress-testing, or validating startup/SaaS/product ideas under custom or saved market constraints.
---

# Ideation Senate

Run a multi-round adversarial debate across independent agents on orthogonal domains, force live patches or full pivots against ruthless critique, and guarantee a battle-tested winner through a batched Judge and automatic Sudden-Death rework gate.

## Step 1: Load Preset or User Overrides

Check whether the user supplied custom constraints or named a preset.

- **Default:** Read [`presets/india-zero-usd.md`](presets/india-zero-usd.md) (7/10 daily utility in India, non-AI-slop, real UPI/buyer-inversion WTP, zero heavy regulation, `$0` solo MVP, 10 orthogonal Indian domains, 100-point Delta-4 rubric).
- **Custom / Forked:** Read [`presets/custom-template.md`](presets/custom-template.md) and merge any user overrides (geography, target segment, budget, regulatory tolerance, monetization model, Senator count `N`, domain shards, or rubric weights). Never hardcode the default constraints if the user explicitly overrides them.

## Step 2: Execute the Guaranteed-Quality Pipeline

Run [`scripts/senate_runner.py`](scripts/senate_runner.py) via `run_workflow` (passing custom `Args` JSON when overrides are active, or running with defaults). The pipeline enforces 5 structural guarantees:

1. **Round 1 — Orthogonal Web-Grounded Pitches:** Spawn `N` stateful agents (`type_name="self"`), each locked to a distinct domain shard so agents cannot converge on the same generic idea. Every Senator runs `search_web` to verify real user complaints, incumbents, and failure modes before pitching.
2. **Round 2 — Directed Ring + Wildcard Teardowns:** Every pitch takes at least 2 deterministic primary attacks (`(i % N) + 1`, `((i + 3) % N) + 1`) plus optional wildcard attacks targeting WTP delusion, free incumbents (ChatGPT, WhatsApp, Google, built-in OS tools), cold-start emptiness, technical impossibility, or regulatory traps.
3. **Round 3 — Live Rebuttals, Patches & Full Reworks:** Feed each Senator the exact attacks targeting them. Each Senator must choose `PATCHED` or `FULL REWORK`, answer every lethal flaw with evidence, update the full spec, and counter-attack.
4. **Round 4 — Batched Zero-Truncation Chief Judge (`model="pro"`):** Feed the stateful Judge in bounded batches (`<= 60 KB` per turn) so no Senator's dossier or rubric is ever truncated. Score every Senator on the 100-point rubric.
5. **Round 5 — Sudden-Death Quality Gate (`score >= 75/100`):**
   - If Rank #1 scores `>= 75/100`, crown the winner and proceed to Step 3.
   - If Rank #1 scores `< 75/100`, automatically trigger a **Sudden-Death Rework** on the Top 3 Senators (up to `max_sudden_death=2` rounds), passing the Judge's exact lethal deductions as mandatory fixes, then re-judge.
   - If the gate still fails after `max_sudden_death` rounds, report the highest-scoring concept honestly and pinpoint which preset constraint made the search space over-constrained.

## Step 3: Deliver the Output

Save the full debate transcript + Judge verdict, present a concise leaderboard, explain the crowned winner and worthy runners-up in plain terms (including exact Day 1–2 validation gates and "What NOT to Build in v1"), and offer to scaffold the validated MVP.
