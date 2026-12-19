---
name: agent-env-setup
description: Install the check-first agent environment into a repo (quiet checks, guards, hooks, CI, feature map, thin AGENTS.md) so agents can ship PRs unattended. Use once per repo, before any agent feature work.
---

# Agent Environment Setup (Night 1)

Goal: every rule an agent could break is caught by a machine before a human looks. No feature work in this run.

## Steps

1. **Read the repo cheaply.** Use the code graph (Graphify) or `rg -l` and the manifest files (package.json, pyproject.toml, go.mod, Makefile, existing CI). Do not read source files whole.
2. **Install the kit.** From the ankit-skills checkout run `bash scripts/install-agent-env.sh <target-repo>`. It copies only files that do not exist yet and lists what it skipped. The thin rules file is AGENTS.md (read by Claude Code through CLAUDE.md's `@AGENTS.md` import, and by Codex and Cursor directly). Where the installer skipped an existing AGENTS.md or CLAUDE.md, merge the template's sections in and cut the result below 40 lines by moving checkable rules into checks.
3. **Fill `.agent/checks`.** One line per name in `.agent/required-checks` (lint, types, boundaries, tests, secrets, deps-audit, dead-code, complexity, size, no-new-comments, acceptance), using the commented examples, cheapest first. Where existing code fails a design gate (size, complexity, dead-code), scope it with an exclude, list the files as debt in the PR, and never raise the limit. Prefer quiet flags (`-q`, `--silent`, `--quiet`). If the repo has no linter or type checker, add the standard one for the stack with the strictest config that passes today, and say so in the PR.
4. **Wire CI.** Put the dependency install commands in `.agent/setup` (local runs run it in their workspace first) and the stack setup plus the same install in `.github/actions/agent-setup/action.yml` (cloud runs). If the default branch is not `main`, change the `push` branch in `agent-pr.yml`. Keep the rest.
5. **Say how the app runs.** In `.agent/app` set `setup` (install and configure a fresh checkout: it has no node_modules, .venv or .env), `start` (the command that serves the app), `ready` (a quick command that succeeds once it answers), `setup-timeout` sized for the install and `ready-timeout` for the start, or leave `start` out for a library or CLI. A served app also sets `url` (local only) and `routes`, a command that prints the routes in scope as `METHOD /path` with `public` after open ones: the attack pass sends each one a call without credentials and hostile values, and fails on a 5xx, a stack trace, a leaked secret or reflected markup. Secrets come from the environment. `verify-app.sh` runs every acceptance scenario against it.
6. **Seed the feature map.** List the 5 to 15 user-facing features in `.agent/feature-map.md` with the cheapest proof for each (an existing e2e test, a curl, a CLI call). Leave a proof blank rather than invent one.
7. **Trim banned patterns.** Keep only example rules that fit this stack. Add rules for any bad pattern already visible in the repo only if the codebase passes them today; otherwise list them in the PR as follow-up work.
8. **Prove it.** Run `bash scripts/agent/agent-check.sh` until green. Break one rule on purpose, confirm the check fails with a helpful message, then revert.
9. **Protect the branch:** require the `checks` job and the `agent-gate` check (source GitHub Actions) on the default branch, and turn on "Require branches to be up to date before merging" so a PR that passed before main moved is checked again. Set the repo variable `AGENT_GATE_SKIP_NO_LEDGER=true` only if humans also open PRs without the loop.
10. **Create the label** you hand work over with: `gh label create agent-ready --force`. The workflows create the rest (`agent-running`, `agent-failed`, `agent-fix-N`, `agent-hfix-N`, `agent-needs-human`).
11. **Open a draft PR** titled "Agent environment: checks, hooks, CI" with the check summary as evidence. Say that the loop runs locally with `scripts/agent/agent-local.sh` and their own Claude Code login, and that cloud review, fix and nightly runs are optional: they stay off until the `AGENT_CLOUD` variable and `CLAUDE_CODE_OAUTH_TOKEN` secret are set. If the repo has v1.1's `agent-checks.yml` and `agent-review.yml`, delete them: `agent-pr.yml` replaces both.

## Rules
- Never weaken an existing check to get green. Fix the code or record the gap.
- Copy the agent skills into `.claude/skills/` (the installer does this) so cloud and CI runs, which do not see personal plugins, can load them.
