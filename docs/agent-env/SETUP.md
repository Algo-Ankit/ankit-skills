# Setup

Takes about 15 minutes per repo. Works for anyone; nothing here is tied to one account.

## 1. Install the skills
Claude Code: `/plugin marketplace add Algo-Ankit/ankit-skills` then `/plugin install ankit-skills@algo-ankit`.
Other tools: clone this repo and run `./install.sh`.

## 2. Add the kit to a repo (Night 1)
```bash
git clone https://github.com/Algo-Ankit/ankit-skills.git
./ankit-skills/scripts/install-agent-env.sh /path/to/your-repo
```
Then open Claude Code in your repo and say "run the agent-env-setup skill". It fills `.agent/checks` for your stack, wires CI, seeds the feature map and opens a draft PR. Merge it yourself once checks are green.

The installer also copies the nine agent skills into `.claude/skills/`, so cloud sessions and CI runs (which do not see your personal plugins) can use them.

## 3. Turn on the reviewer and nightly runs (optional)
1. On your machine run `claude setup-token` and copy the token. It bills to your Claude plan, not an API account.
2. In the repo on GitHub: Settings > Secrets and variables > Actions > New secret named `CLAUDE_CODE_OAUTH_TOKEN`.
3. Install the Claude GitHub App on the repo: https://github.com/apps/claude
4. Optional variables: `AGENT_REVIEW_MODEL` (default `claude-haiku-5-5`), `AGENT_BUILD_MODEL` (default `claude-sonnet-5-5`), `AGENT_MAX_TURNS` (default 40), and `AGENT_EXTRA_TOOLS` for your stack's commands, for example `Bash(npm test:*),Bash(pytest:*)`. The nightly run can use only the tools it is allowed.
5. In the repo's Settings > Actions > General, allow GitHub Actions to create pull requests. Protect `main` so only you can merge.
6. Optional: add a secret `AGENT_GH_TOKEN`, a fine-grained token with contents and pull requests write on this repo. Without it, PRs from the nightly run do not trigger the checks and review workflows.
7. Label an issue you wrote `agent-ready` (the nightly run skips issues written by people without write access) and run the `agent-nightly` workflow by hand. When a few runs look right, uncomment its schedule.

## 4. Pair with other skills (optional)
Install Matt Pocock's skills (`/plugin marketplace add mattpocock/skills`) and the `agent-loop` skill will call `grill-me`, `tdd`, `diagnosing-bugs` and others at the right step. Nothing breaks without them.

## 5. Daily loop
- **Evening:** finish a local session with "write the handoff" (`night-handoff`), or label issues `agent-ready`.
- **Night:** a cloud Claude Code session ("run overnight-run on HANDOFF.md") or the nightly workflow builds one task into a draft PR. `AGENT_STOP_GATE=1` sends it back once to fix red checks; if they are still red it stops and says so in the PR.
- **Review:** `agent-review` posts a short evidence review on the PR.
- **Morning:** read the review and evidence, merge or comment. When you correct something, say "make this a check" (`correction-to-check`).

## 6. Your own pattern
Fill in the "My principles" section of `ENGINEERING_PRINCIPLES.md`. Anything there that a tool can check should become a check.
