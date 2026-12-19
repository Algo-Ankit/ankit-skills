# Operating Model: How I Work With Agents

Lauren Tan (Grok Bot, author of pstack) ships thousands of agent PRs a month. She does not write most of the code. She works on the system the agents run in. This file recreates that system with what lives in this repo, and names my part in each step.

## The four jobs of the human

| My job | What it means | Where it lives | Time |
| --- | --- | --- | --- |
| Decide what to build | Pick the work, write the intent and what "done" means as checks | `write-intent` skill, issues labeled `agent-ready`, `night-handoff` | 10 min each evening |
| Turn mistakes into checks | When an agent gets something wrong, add a type, lint rule, banned pattern or test so no agent repeats it | `correction-to-check` skill, `.agent/banned-patterns.tsv`, `.agent/checks` | 2 min per correction |
| Judge the proof | Read the evidence (checks, screenshots, logs, the reviewer's comment), not every diff line; merge or send back | PR template Evidence section, `evidence-review` skill, `agent-pr` workflow | 10 min each morning |
| Fix the loop | Make the inner loop fast and reliable before automating more of it | `loop-retro` skill, check timings in `.agent/evidence/checks.md` | 20 min weekly |

## The layers the agents run inside

| Layer | Idea | File that does it |
| --- | --- | --- |
| 1. Codebase | Agents copy what they find, so keep it clean | `agent-env-setup`, "subtract before you add" in `overnight-run` |
| 2. Static checks | Lint, types and tests with messages that say the fix | `templates/agent-env/scripts/agent/agent-check.sh`, `.agent/checks` |
| 3. Banned patterns | Things agents misuse are blocked outright | `agent_guard.py banned`, `.agent/banned-patterns.tsv` |
| 4. No excuse comments | Workarounds get fixed, not explained | `agent_guard.py comments`, `new-comments.sh` |
| 5. In-turn feedback | Mistakes caught on the edit, not in review | `.claude/hooks/check-edited-file.sh` |
| 6. No stopping while red | An unattended run goes back once to fix red checks | `.claude/hooks/stop-gate.sh` (opt-in) |
| 7. Runtime proof | Run the real app from a user-side feature map | `.agent/feature-map.md`, `prove-it` skill |
| 8. Evidence review | A fresh agent reviews diff, checks and proof only, and only once checks are green | `evidence-review` skill, `agent-pr.yml` |
| 8b. Feedback loop | Red checks, review findings and your requested changes go back to an agent, at most 2 rounds for automatic feedback and 2 more for your requested changes, and repeat mistakes become checks. Agent branches cannot change CI, guards or hooks, or remove checks | `address-feedback` skill, `agent-pr.yml` fix jobs |
| 9. Thin prose | Rules and skills are the last resort and stay short | `templates/agent-env/AGENTS.md` (under 40 lines) |
| 10. Unattended runs | One task to one draft PR on a budget | `overnight-run` skill, `agent-nightly.yml` |
| 7b. Threat model and auth matrix | A threat file per ticket before code; every changed route and shared guard tested against every role and tenant | `threat_model.py`, `auth_matrix.py`, `.agent/security-profile.json` |
| 11. Formal and property checks | For flows where a bug is expensive | add as a line in `.agent/checks` when a flow earns it |

## One day

0. **No idea yet (optional):** `shape-idea` finds one, sharpens it and splits it into ordered tickets.
1. **Evening:** I pick 1 to 3 tasks and run `write-intent`. Each becomes an issue labeled `agent-ready` with checkable "done" lines.
2. **Night:** `agent-local.sh build N` on my machine (or, with cloud runs on, `agent-nightly`) builds one task, proves it and opens a draft PR. The edit hook and stop gate keep it honest, and in the workflow a clean job does the push, so the agent never holds a write token.
3. **Review and fix:** `agent-local.sh review N` and `fix N` with my own login (or, with cloud runs on, `agent-pr`) review green PRs on a cheap model. Locally I start each fix with `fix N`. With cloud runs on, red checks or "needs changes" go to a fix run, up to 2 rounds, without me, and my own "request changes" or `/agent fix ...` comment gets 2 more.
4. **Morning:** I read the evidence of PRs that are green and reviewed. Merge, or send it back: `agent-local.sh fix N` after my comment, or `/agent fix ...` with cloud runs on. Each correction goes through `correction-to-check`.
5. **Weekly:** `loop-retro` (or the `agent-retro` workflow, which files it as an issue) tells me which checks to add, which steps are slow or flaky, and whether the loop is ready for more automation.

## Why it is cheap on tokens

- Rules live in checks, which cost nothing until they fire. AGENTS.md stays under 40 lines and caches well.
- Only `agent-loop` needs to be read first; it names the single skill each step needs. Skill descriptions are one or two lines.
- Checks print only failures; full logs stay on disk.
- Agents find code through the code graph or `rg -l` and read line ranges.
- Review runs only on green PRs and skips human drafts, on a cheap model with a 40 KB diff cap and 10 turns. Fix runs are capped at 2 rounds and 25 turns. Unattended runs have a turn cap and stop after 3 failed tries.
- Handoffs and specs are capped at 40 and 30 lines.

## What it is built on

| Source | Idea taken | Where it lives here |
| --- | --- | --- |
| Lauren Tan's talk | Layers above, review evidence not diffs, fix the loop before automating | Whole kit |
| pstack `poteto-mode` | One router picks the playbook | `agent-loop` |
| pstack `create-verification-skill` | A project-local way to run and check the app | `.agent/feature-map.md`, `prove-it` |
| pstack `no-comments` | Constraint comments become checks | `agent_guard.py comments`, `correction-to-check` |
| pstack `blast-radius` | Check what a change breaks outside the diff | `prove-it` step 3 |
| pstack `interrogate` | Review that sorts findings, never edits | `evidence-review` |
| pstack `reflect`, `automate-me` | Learn from past runs | `loop-retro` |
| pstack principles | Laziness, subtract before add, prove it works, guard the context window | `ENGINEERING_PRINCIPLES.md` |
| Matt Pocock's skills | `tdd`, `diagnosing-bugs`, `codebase-design`, `code-review`, `git-guardrails-claude-code`, `setup-pre-commit`; and `/grill-me`, `/to-spec`, `/to-tickets`, `/retro` | Used from `agent-loop` when installed; the `/` ones run only when you type them, so the kit offers them and has its own fallback steps. Not copied, so their text loads only when used |

Sources: pstack (https://github.com/cursor/plugins/tree/main/pstack), Matt Pocock's skills (https://github.com/mattpocock/skills), Tan's talk write-up (https://www.teamday.ai/ai/lauren-tan-spacexsi-grok-bot-11000-agent-prs-lint-rules).

## Getting started
See [docs/agent-env/SETUP.md](docs/agent-env/SETUP.md). My personal rules: [ENGINEERING_PRINCIPLES.md](ENGINEERING_PRINCIPLES.md).
