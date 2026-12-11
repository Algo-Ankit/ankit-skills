---
name: agent-env-setup
description: Install the check-first agent environment into a repository so agents can ship PRs unattended at low token cost. Use when starting agent work on a repo, when the user says "set up the agent environment", "night 1", or "make this repo agent-ready". Adds a quiet check runner, banned-pattern and comment guards, Claude Code hooks, CI, an evidence PR template, a feature map and a thin CLAUDE.md. Builds no features.
---

# Agent Environment Setup (Night 1)

Goal: every rule an agent could break is caught by a machine before a human looks. No feature work in this run.

## Steps

1. **Read the repo cheaply.** Use the code graph (Graphify) or `rg -l` and the manifest files (package.json, pyproject.toml, go.mod, Makefile, existing CI). Do not read source files whole.
2. **Install the kit.** From the ankit-skills checkout run `bash scripts/install-agent-env.sh <target-repo>`. It copies only files that do not exist yet and lists what it skipped. Where it skipped CLAUDE.md, merge the template's sections into the existing file and cut that file below 40 lines by moving checkable rules into checks.
3. **Fill `.agent/checks`.** One line per real command the repo already supports, cheapest first: guards, lint, types, unit tests. Prefer quiet flags (`-q`, `--silent`, `--quiet`). If the repo has no linter or type checker, add the standard one for the stack with the strictest config that passes today, and say so in the PR.
4. **Wire CI.** In `.github/workflows/agent-checks.yml`, add the stack setup and dependency install where the comment says. Keep the rest.
5. **Seed the feature map.** List the 5 to 15 user-facing features in `.agent/feature-map.md` with the cheapest proof for each (an existing e2e test, a curl, a CLI call). Leave a proof blank rather than invent one.
6. **Trim banned patterns.** Keep only example rules that fit this stack. Add rules for any bad pattern already visible in the repo only if the codebase passes them today; otherwise list them in the PR as follow-up work.
7. **Prove it.** Run `bash scripts/agent/agent-check.sh` until green. Break one rule on purpose, confirm the check fails with a helpful message, then revert.
8. **Open a draft PR** titled "Agent environment: checks, hooks, CI" with the check summary as evidence. Note which secrets the user must add (`CLAUDE_CODE_OAUTH_TOKEN`) and that review and nightly workflows stay idle until then.

## Rules
- Never weaken an existing check to get green. Fix the code or record the gap.
- Copy the five agent skills into `.claude/skills/` (the installer does this) so cloud and CI runs, which do not see personal plugins, can load them.
