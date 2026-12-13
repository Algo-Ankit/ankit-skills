# Setup

Takes about 15 minutes per repo. Works for anyone; nothing here is tied to one account.

## 1. Install the skills
Claude Code: `/plugin marketplace add Algo-Ankit/ankit-skills` then `/plugin install ankit-skills@algo-ankit`.
Other tools: clone this repo and run `./install.sh`.

## 2. Add the kit to a repo (Night 1)
```bash
git -C ~/ankit-skills pull -q --ff-only 2>/dev/null || git clone -q --depth 1 https://github.com/Algo-Ankit/ankit-skills.git ~/ankit-skills
bash ~/ankit-skills/setup.sh /path/to/your-repo --tenant-key store_id --money-unit paise --sensitive "stock,vendor,po,money"
```
The flags fill `.agent/project.md` (tenant key, money unit, write types agents may never make); leave them out and the agent asks later. `setup.sh` starts git if the folder has none, copies only files that do not exist yet, lists what it skipped, and changes nothing on a re-run. Then open your agent in the repo and say "run the agent-env-setup skill". Checks compare against your default branch on GitHub, so push it first (or set `AGENT_BASE`, for example `HEAD~1`). It fills `.agent/checks` for your stack, wires CI, seeds the feature map and opens a draft PR. Merge it yourself once checks are green.

The installer also copies the agent skills into `.claude/skills/`, so cloud sessions and CI runs (which do not see your personal plugins) can use them.

## 3. Run the loop on your machine (default)
Everything runs with your own Claude Code login: no tokens to create, no GitHub secrets. From a clean checkout:
- `bash scripts/agent/agent-local.sh build 12` builds issue #12 on a new `agent/` branch and opens a draft PR.
- `bash scripts/agent/agent-local.sh review 34` posts a cheap evidence review on PR #34 (Haiku by default).
- `bash scripts/agent/agent-local.sh fix 34` fixes PR #34 from its review and checks, then pushes.

Each run works in a throwaway clone with its own branches, so your checkout, branches and untracked files are never touched. The agent gets no push credentials, no gh login and none of your personal Claude Code settings or MCP servers; the script does every push and post itself. Like any coding agent, it still runs your repo's tests on your machine: the lane check catches mistakes, it is not a sandbox, so only run it on repos you trust. The workspace starts without your ignored files (`node_modules`, `.venv`), so put the commands that install dependencies in `.agent/setup` on your default branch; the script runs it before the agent starts. Use a full clone: a shallow one is refused. Every fetch and push goes through your own repo, with its git settings; for GitHub Enterprise or an ssh alias gh does not know, set `AGENT_GH_HOST`. Only issues and comments from people with write access (and the review bots) reach the agent, and it runs with your base branch's checks frozen. Before anything is pushed, the script refuses changes to `.github/`, `scripts/agent/`, `.claude/`, `.mcp.json`, `.agent/setup`, `.gitattributes`, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `GEMINI.md`, `.agent/project.md`, `.agent/checklists/` (in any letter case) or removed checks, judged by your base branch's rules. The same environment variables as the cloud runs pick models and turns (`AGENT_REVIEW_MODEL`, `AGENT_BUILD_MODEL`, `AGENT_MAX_TURNS`, `AGENT_FIX_TURNS`, `AGENT_EXTRA_TOOLS`). Inside Claude Code you can also just say "review PR 34" or "address the feedback on PR 34". The `checks` job in `agent-pr` runs on every PR either way and needs no secret.

## 3b. Cloud runs (optional, for anyone who wants them)
The `agent-pr` review and fix jobs, `agent-nightly` and `agent-retro` skip unless you opt in:
1. On your machine run `claude setup-token` and copy the token. It bills to your Claude plan, not an API account.
2. In the repo on GitHub: Settings > Secrets and variables > Actions > New secret named `CLAUDE_CODE_OAUTH_TOKEN`, and a variable `AGENT_CLOUD` set to `true`.
3. Install the Claude GitHub App on the repo: https://github.com/apps/claude
4. Optional variables: `AGENT_REVIEW_MODEL` (default `claude-haiku-5-5`), `AGENT_BUILD_MODEL` (default `claude-sonnet-5-5`), `AGENT_MAX_TURNS` (default 40), `AGENT_MAX_FIX_ROUNDS` (default 2), `AGENT_FIX_TURNS` (default 25), and `AGENT_EXTRA_TOOLS` for your stack's commands, for example `Bash(npm test:*),Bash(pytest:*)`. The nightly run can use only the tools it is allowed.
5. In the repo's Settings > Actions > General, allow GitHub Actions to create pull requests. Protect `main` so only you can merge.
6. Optional: add a secret `AGENT_GH_TOKEN`, a fine-grained token with contents and pull requests write on this repo. Without it, PRs from the nightly run do not trigger `agent-pr`, and fix runs do not start: the PR gets `agent-needs-human` instead.
7. Upgrading from v1.1: the installer never overwrites, so first delete `.github/workflows/agent-checks.yml`, `agent-review.yml` and `agent-nightly.yml`, `scripts/agent/`, and the kit's skills in `.claude/skills/`, then rerun it. `agent-pr.yml` replaces the first two.
8. Label an issue you wrote `agent-ready` (the nightly run skips issues written by people without write access) and run the `agent-nightly` workflow by hand. When a few runs look right, uncomment its schedule.

## 4. Pair with other skills (optional)
Install Matt Pocock's skills (`/plugin marketplace add mattpocock/skills`). Agents use `tdd`, `diagnosing-bugs`, `codebase-design` and `code-review` at the right step. `/grill-me`, `/wayfinder`, `/to-spec`, `/to-tickets` and `/retro` run only when you type them, so the kit offers them and falls back to its own steps. Nothing breaks without them.

## 5. Daily loop
- **New project or no idea yet:** `shape-idea` grills it, writes the spec and fills `.claude/TICKETS.md`.
- **Each ticket:** "ship ticket ID" (`ship-ticket`) builds it test-first and runs a quality and a security reviewer before one draft PR.
- **Evening:** finish a local session with "write the handoff" (`night-handoff`), or label issues `agent-ready`.
- **Night:** `agent-local.sh build N`, a cloud Claude Code session ("run overnight-run on HANDOFF.md") or the nightly workflow builds one task into a draft PR. `AGENT_STOP_GATE=1` sends it back once to fix red checks; if they are still red it stops and says so in the PR. In the workflow the agent never holds a push token: a separate clean job pushes its branch and opens the PR, and refuses the same out-of-lane changes as fix runs.
- **Review and fix:** locally, `agent-local.sh review N` then `fix N`. With cloud runs on, `agent-pr` runs the checks, then a cheap evidence review on green PRs. On an agent PR, red checks or "needs changes" start a fix run, at most 2 rounds, and your "request changes", or a comment starting `/agent fix` with what to change, starts one too, with its own 2 rounds. GitHub hides "request changes" on PRs that carry your own name, which is what a PR opened with your `AGENT_GH_TOKEN` does, so there the comment is the way. Only people with write access can start a fix, and one fix runs per PR at a time (label `agent-fixing`). The fix agent sees only the feedback the workflow collected, and its push is refused if it touches `.github/`, `scripts/agent/`, `.claude/`, `.mcp.json`, `.agent/setup`, `.gitattributes`, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `GEMINI.md`, `.agent/project.md`, `.agent/checklists/`, or removes a check. The reviewer runs from your base branch, so a PR cannot rewrite its own review. A PR the loop cannot finish gets the `agent-needs-human` label; a nightly issue it could not build gets `agent-failed`.
- **Morning:** read the evidence of PRs that are green and reviewed, merge, or comment what to change and run `agent-local.sh fix N` (or `/agent fix ...` with cloud runs on). When you correct something, say "make this a check" (`correction-to-check`).

## 6. Your own pattern
Fill in the "My principles" section of `ENGINEERING_PRINCIPLES.md`. Anything there that a tool can check should become a check.
