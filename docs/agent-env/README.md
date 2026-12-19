# Check-First Agent Environment

A kit for letting agents ship PRs unattended while spending as few tokens as possible. Modeled on the layers Lauren Tan (Grok Bot, author of pstack) described for getting thousands of agent PRs a month, then tuned for a fixed Claude usage limit.

The core idea: tokens spent on prose rules, whole-file reads and full logs are wasted. Tokens spent on verification are not. Move every rule you can into a machine check, and let the agent read only what a check or the code graph points it to.

## The layers

| # | Layer (Tan) | How this kit enforces it | Token effect |
| --- | --- | --- | --- |
| 1 | Codebase is the main prompt: agents copy what they find | `agent-env-setup` cleans the entry points; overnight runs subtract dead paths | Fewer wrong patterns to copy, fewer retries |
| 2 | Static checks over prose: lint, types, tests, error messages that say the fix | `.agent/checks` + quiet `agent-check.sh`, written by `correction-to-check` | Rules cost zero tokens until they fire |
| 3 | Ban risky patterns outright | `.agent/banned-patterns.tsv` via `agent_guard.py banned`, run on every edit by a hook | Mistake caught in the same turn, not in review |
| 4 | Ban comments that justify shortcuts | `agent_guard.py comments` on new diff lines | Stops "explained" workarounds; forces root-cause fixes |
| 5 | Runtime verification from a user-side feature map | `.agent/feature-map.md`, proofs attached by `overnight-run` | One cheap proof per feature instead of exploring |
| 6 | Tests that prove themselves | `test_strength.py mutate` plants bugs in the changed lines and fails the PR unless the tests kill 80% (100% on key invariants); `test_strength.py boundaries` needs a property or fuzz test for every changed input boundary. Profile: `.agent/test-strength` | Changed lines only, a time budget and parallel jobs; mutants that cannot change behaviour are listed in `.agent/mutation-accepted` and reviewed |
| 7 | Review evidence, not diffs | `evidence-review` on a cheap model sees diff + check summary + proof only, after checks are green | No review spent on red or draft work; diff capped at 40 KB, 10 turns |
| 7b | Agents act on feedback | `agent-pr.yml` fix jobs with `address-feedback`: 2 rounds for checks and review, 2 for your requested changes | The human reads finished evidence, not a list of fixes to ask for |
| 8 | Thin prose layer: rules, skills, AGENTS.md | AGENTS.md template under 40 lines (CLAUDE.md imports it); skills load on demand | Small, stable prompt prefix that caches well |
| 9 | Fix the loop before automating it | Nightly workflow ships manual-only; schedule after manual runs look right | No paying for slop at scale |

## Token rules (the part tuned for you)

1. **Checks before prose.** Every correction becomes a check (`correction-to-check`). AGENTS.md shrinks over time instead of growing.
2. **Quiet tools.** `agent-check.sh` prints one line per green step and only the last 30 lines of a red one. Full logs stay in `.agent/evidence/logs/` for when you need them.
3. **Catch it in the turn.** The edit hook checks only the touched file and feeds the error straight back, so no review cycle is spent on it.
4. **Find before you read.** Code graph (Graphify) or `rg -l` first, then line ranges. Settings deny reads of `node_modules`, `dist`, `build`, `.venv`.
5. **Route models by job.** Build on a strong model, review and search on a cheap one (`AGENT_REVIEW_MODEL`, default Haiku). Wide reads go to a subagent that returns a summary.
6. **Stable prefix, volatile handoff.** Do not edit AGENTS.md mid-run; per-task context lives in HANDOFF.md. Stable prefixes stay in the prompt cache.
7. **Hard budgets.** `--max-turns` on every unattended run, stop after 3 failed tries at one check, one task per run, one small PR.
8. **Cold starts are cheap on purpose.** `night-handoff` caps the handoff at 40 lines; the next agent finds the rest with the graph.

## What is in the kit

- `templates/agent-env/`: files that land in your repo (`scripts/agent/`, `.agent/`, `.claude/`, `.github/`, `AGENTS.md`, `CLAUDE.md`).
- `skills/`: `agent-loop` (start here), `agent-env-setup`, `write-intent`, `overnight-run`, `prove-it`, `evidence-review`, `correction-to-check`, `night-handoff`, `loop-retro`.
- `scripts/install-agent-env.sh`: copies the kit into a repo without overwriting anything.
- Setup: [SETUP.md](SETUP.md). Personal pattern: [ENGINEERING_PRINCIPLES.md](../../ENGINEERING_PRINCIPLES.md).

## Sources
- Write-up of Tan's AI Engineer talk: https://www.teamday.ai/ai/lauren-tan-spacexsi-grok-bot-11000-agent-prs-lint-rules
- pstack skills and principles overview: https://flaviocopes.com/pstack/
- pstack source: https://github.com/cursor/plugins/tree/main/pstack
