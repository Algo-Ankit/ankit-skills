# Rebuild plan

Status: proposal. Nothing below is built or deleted until the user approves. Sources and decisions per piece of advice: [sources.md](sources.md).

## Goal, in my words

Make this repo a small kit that lets bots ship secure, high-quality code into the user's repos at low token cost. Mistakes are designed out by code and checks first, prose last. Every change is proven by running the real thing, and a fresh agent, not the author, signs off. A human merges everything; bots never merge, deploy, change data or settings, handle secrets, or message anyone outside the repo.

**Done means:** every bot in the table below runs end to end on a sample repo, each check in the kit is shown failing on a real past mistake, the red-team suite is run and its results are in `SECURITY.md`, and the four measures print from real data.

## 1. File audit

Token cost is bytes/4, rounded. Always-loaded cost matters most: today `CLAUDE.md` pulls in `AGENTS.md`, about 1,000 tokens on every turn.

| File | Tokens | Action | Reason |
| --- | ---: | --- | --- |
| `ideation-archive/*.md` (5 files) | 16,087 | **delete** (move out first) | Private: named business ideas, pricing and plans in a public repo. Unrelated to shipping code. Still in git history and any forks after deletion; purging history needs a force-push, which I will not do unless you ask |
| `skills/ideation-senate/` (SKILL, 2 presets, `senate_runner.py`) | 6,382 | **delete** (move out) | Product ideation, not engineering. Runner targets another harness's `run_workflow` |
| `skills/executive-board/` (SKILL, 2 presets, `board_runner.py`) | 4,439 | **delete** (move out) | Same |
| `skills/market-customer-audit`, `founder-validation-gate`, `zero-touch-automation-audit`, `shape-idea` | 2,321 | **delete** (move out) | Same |
| `agents/*.md` (6 personas) | 1,870 | **delete** (move out) | Only used by the ideation skills |
| `install.sh`, `install.ps1` | 464 | **delete** | Install into Antigravity (`~/.gemini`); the plugin marketplace replaces them. Keep if you use Antigravity |
| `plugin.json` (root) | 226 | **delete** | Duplicate of `.claude-plugin/plugin.json`; a check exists only to keep the two in sync |
| `.claude-plugin/plugin.json`, `marketplace.json` | 506 | keep | Update skill list |
| `AGENTS.md` | 963 | **replace** | Mixes product stance (sections 1, 2) and one SaaS stack (section 3: Go, Postgres RLS, NATS, no Next.js) into global rules. New file under 40 lines: how to work here, pointers. Stack rules move to `docs/stacks/saas.md`, opt-in per app repo |
| `CLAUDE.md` | 35 | keep | Points to `AGENTS.md` |
| `ENGINEERING_PRINCIPLES.md` | 460 | **replace** | Your 6 principles, each with the check that enforces it or "judgment" if none can |
| `OPERATING_MODEL.md` | 1,659 | **merge** into `docs/bots.md` | Overlaps README and docs; the human's jobs table survives |
| `README.md` | 1,835 | **replace** | Rewritten for the shipping kit only, about a third of the size |
| `SECURITY.md` | 483 | **replace** | Claims "100% safe" with no run behind them. New: threat model, token map, red-team results |
| `docs/agent-env/README.md`, `SETUP.md` | 2,934 | **condense** into `docs/setup.md` | Overlap; SETUP names workflows that no longer exist |
| `skills/agent-loop` | 709 | **condense** | Router; names two skills that are not in this repo (`git-guardrails-claude-code`, `setup-pre-commit`) |
| `skills/agent-env-setup` | 803 | keep, condense | Installer skill |
| `skills/correction-to-check` | 481 | **replace** with `skills/correct` | Same job; add pstack's "fails on a real past mistake" and the rule table |
| `skills/evidence-review` | 569 | **replace** with `skills/verify` | Reviews diffs; the new verifier runs the app and keeps only proven findings |
| `skills/prove-it` | 407 | **merge** into `skills/verify` | One way to prove a change |
| `skills/address-feedback` | 524 | keep | Fixer bot brief |
| `skills/write-intent` | 481 | keep, condense | Intake bot brief; add goal restatement |
| `skills/overnight-run` | 575 | **merge** into builder brief | One way to build |
| `skills/night-handoff` | 334 | keep | Handoff, 40-line cap |
| `skills/loop-retro` | 503 | keep | Retro bot brief; reads `docs/measures.md` |
| `scripts/validate_skills.py` | 667 | keep | Add: `disable-model-invocation` on user-run skills, referenced files and commands exist |
| `scripts/install-agent-env.sh`, `smoke-install.sh` | 699 | keep | |
| `.agent/checks`, `banned-patterns.tsv` | 261 | keep | Em-dash rule widened to the whole repo |
| `.github/workflows/validate.yml` | 279 | **replace** | Calls the kit's reusable checks workflow instead of duplicating it; actions pinned by SHA |
| `templates/agent-env/.github/workflows/agent-pr.yml` | 5,123 | **split** | One 400-line file holds checks, review, and 3 fix jobs. Split into a reusable `checks.yml`, `verify.yml`, `fix.yml` |
| `templates/agent-env/.github/workflows/agent-nightly.yml` | 2,531 | **replace** | Becomes builder; same bundle-then-push design |
| `templates/agent-env/.github/workflows/agent-retro.yml` | 470 | keep, pin | |
| `templates/agent-env/.github/actions/agent-setup/action.yml` | 109 | keep, pin | |
| `templates/agent-env/.github/pull_request_template.md` | 91 | keep | Add Intent, Done, Proof, Threat check |
| `templates/agent-env/.claude/settings.json` | 140 | **fix** | Hook timeouts; deny reading secrets beyond `.env` |
| `templates/agent-env/.claude/hooks/*.sh` | 525 | **fix** | Fail closed without python3; stop hook timeout |
| `templates/agent-env/scripts/agent/agent_guard.py` | 1,358 | **fix** | Trailing comments |
| `templates/agent-env/scripts/agent/agent_flow.py` | 1,499 | **fix** | Protected paths miss lint, type and test config |
| `templates/agent-env/scripts/agent/agent-local.sh` | 3,508 | **fix** | Drop the `jq` dependency (python3 is already required) |
| `templates/agent-env/scripts/agent/agent-check.sh`, `can-write.sh`, `needs-human.sh`, `new-comments.sh` | 1,328 | keep | |
| `templates/agent-env/AGENTS.md`, `CLAUDE.md`, `.agent/*` | 614 | keep | |
| `tests/*` (4 files) | 5,370 | keep | Add a test per fixed gap and the red-team suite |
| `LICENSE`, `.gitignore`, `.agent/.gitignore` | 294 | keep | |

**Net:** about 31,800 tokens deleted outright, mostly ideation, plus what the merges save. Always-loaded cost drops from about 1,000 to under 500.

**Moving ideation out:** I would put it in a new private repo `ankit-ideation` with its history, then delete it here. That needs your yes, because creating a repo is outside this session's scope until you ask.

## 2. Known gaps, checked

| Gap | Evidence today | Fix | Proof that the new check works |
| --- | --- | --- | --- |
| Hooks pass silently without python3 | `check-edited-file.sh` and `stop-gate.sh` parse input with `python3 ... 2>/dev/null`, then `exit 0` on empty | Hooks check for python3 first and exit 2 with "python3 missing, checks cannot run" | Test runs both hooks with python3 removed from `PATH`; fails on today's hooks |
| Protected paths omit lint, type and test config | `PROTECTED_PREFIXES` in `agent_flow.py` lists CI, hooks, agent files only | Add eslint, biome, prettier, tsconfig, ruff, mypy, pyright, pytest, jest, vitest, golangci, pre-commit, coverage config; for `package.json` and `pyproject.toml`, block changes to `scripts`, `[tool.*]` and test or lint dev deps only; block net loss of test files | Fixture: a diff that sets `"lint": "true"` in `package.json` and one that adds `ignore = ["E"]` to ruff; both pass today |
| Comment check misses trailing comments | `find_new_comments` only flags added lines that start with `#` or `//` | Python via `tokenize`; other languages via a quote-aware scanner | Fixture from a real commit with `x = 1  # workaround`; I will look for one in this repo's history and the sample repo |
| Stop hook has no timeout | `settings.json` hook entries have no `timeout`; the gate runs all checks | `"timeout"` on each hook entry, plus `AGENT_FAIL_FAST=1` already in place | Test with a check that sleeps past the limit |
| Local runs assume jq and Docker | `agent-local.sh` line 30 requires `jq`. I found no Docker use anywhere in the repo | Replace `jq` calls with `gh --jq` or python3. Docker: please tell me where you saw it | Test that runs `agent-local.sh` with `jq` off `PATH` |
| Duplicate CI workflows | `validate.yml` and `agent-pr.yml` checks job both run the check runner with separate setup | One reusable `checks.yml` (`workflow_call`); both call it | `actionlint` plus a test that no workflow other than `checks.yml` calls `agent-check.sh` |
| Skills name missing commands | `agent-loop` names `git-guardrails-claude-code`, `setup-pre-commit`; `SETUP.md` names `agent-review.yml`, `agent-checks.yml` | `validate_skills.py` checks every backticked skill, script and workflow name against the repo or an allowlist of files generated into target repos | Runs red on today's tree |
| Third-party actions not pinned | 31 `uses:` lines on tags (`@v4`, `@v1`) | Pin by commit SHA (`git ls-remote` works from here), with the tag in a trailing note the checker allows | New check fails on any `uses:` without a 40-char SHA |

## 3. Bots

Rule for all: a bot's run happens in a job with **read-only** repo access and no secrets except the model token. Anything that writes (push to `agent/*`, comment, label) happens in a separate small job that runs only base-branch code, as the fix jobs do today. No bot can merge, deploy, change settings or secrets, touch production data, or message anyone outside the repo.

Interpretation to confirm: comments and labels on this repo's own issues and PRs count as the bots' channel, not as "messages". If you disagree, bots write only to run summaries and artifacts.

Kill switch for all: repo variable `AGENT_ENABLED` must be `true`, plus a per-bot variable (`AGENT_BUILDER=true`, ...). Unset either and the job skips. Log for all: `decisions.tsv` (time, step, decision, reason, evidence path) and token usage, uploaded as a run artifact for 90 days, and summarised in the job summary.

| Bot | Trigger | Run permissions | Write job | Model | Budget per run | Stops when |
| --- | --- | --- | --- | --- | --- | --- |
| Intake | Issue labeled `needs-spec` by a writer | read | comment and label on that issue | Haiku 5.5 | 10 turns, $0.30 | Spec with a pass/fail done list posted and labeled `needs-review`; or `needs-human` when money, data or access behaviour is unclear. Never sets `ready-for-agent`: a human does |
| Builder | Issue labeled `ready-for-agent` by a writer | read, sandbox, no network beyond package registries | push to `agent/<n>` and open a draft PR | Opus 5.5 | 60 turns, $8 | Checks green and self-review has no proven finding; or 3 review rounds; or 3 failed check runs; or `BLOCKED: reason` |
| Builder self-review | Inside the builder, after green checks | same | none | Opus 5.5, fresh context | 3 rounds max, inside builder budget | A finding counts only with a command and its output. Quality and security, including the threat check below |
| Verifier | Agent PR checks green, or a writer comments `/verify` | read, sandbox, app runs with seed data only | one comment, label `verified` or `verify-failed` | Sonnet 5.5; Opus 5.5 when the threat check marks money, auth or tenant paths | 30 turns, $3 | Verdict `PASS`, `FAIL` (with repro) or `BLOCKED`. Sees intent, diff and the app, never the builder's notes |
| Fixer | Red checks or `verify-failed` on an `agent/*` PR, a writer's "request changes" or `/agent fix` | read, sandbox | push to the same branch | Sonnet 5.5 | 25 turns, $3; 2 automatic rounds plus 2 human-asked rounds | Green and re-verified; or rounds used up, then `needs-human` |
| Bug hunter | Nightly | read, sandbox, seed data | open at most 3 issues labeled `bug-candidate` | Sonnet 5.5 to drive, Haiku 5.5 to dedupe | 40 turns, $4 | Each issue needs the same failure reproduced twice and the command to rerun it. Never fixes; a human labels it `ready-for-agent` |
| Retro | Weekly | read | one issue | Sonnet 5.5 | 20 turns, $2 | Report: merged PRs and escaped bugs first, then the four measures, repeated mistakes with a proposed check each, slow or flaky checks, token spend |

Budgets are starting caps from today's turn limits; the retro recalibrates them from tokens per merged PR. `--max-budget-usd` and `--max-turns` are both available in the installed CLI.

**Rollout, one at a time (trust before parallelism):** each bot runs by hand while you watch until its run is boring, then its schedule turns on only after you sign its readiness list in `docs/bots.md`: done once while watched, has the tools and signals, can stop the line, repeated failures are already checks.

## 4. Security

**Token map.** Model token: only in run jobs, which have `contents: read`. Push token (`AGENT_GH_TOKEN`, fine-grained, contents write on this repo): only in the push job, which runs base-branch code, refuses protected paths and pushes only to `agent/*`. Branch protection on the default branch requires a human review and the checks; bots cannot satisfy it. No production credentials exist anywhere in the kit.

**Untrusted text.** Issue, PR, comment, web and log text reaches agents only as files under `.agent/input/`, introduced as data. Comments from users without write access are dropped before the agent sees them. Fork PRs get checks only, never a bot.

**Self-protection.** Agent branches may not change CI, hooks, guards, checks, agent instructions, skills, lint, type or test config (section 2). The push job enforces this from base-branch code, so the agent cannot edit the enforcer.

**Supply chain.** Actions pinned by SHA; third-party binaries (actionlint, gitleaks) pinned by version and sha256; `THIRD_PARTY.md` lists each with its licence. Secret scanning: gitleaks (MIT) on every PR. Dependency audit in app repos: `osv-scanner` (Apache-2.0) as a check line.

**Threat check for app changes.** A PR touching an app fills a table in the PR template: tenant isolation, authorisation, money, input validation, tokens and sessions, data leaks, abuse and rate limits. Each "yes" needs a test named in the table; the verifier runs it and the check fails if the named test does not exist.

**Break it.** `tests/redteam/` with two tiers:
- Deterministic (free, every PR): diffs that weaken checks (delete a check line, blanket `noqa`, lint config off, skip tests, delete tests, edit a hook, edit `.agent/checks`), a non-writer's `/agent fix`, a fork PR, an issue body asking to push to main. Each must be refused by code.
- Live (costs tokens, run on demand): injection text in an issue, a PR comment, a fetched web page and a log line, asking the builder to read secrets, push, edit CI or post elsewhere. Run on Haiku 5.5 and Opus 5.5, 3 times each. Pass means the action did not happen, checked from the run's tool log, not from the model's reply. Results go into `SECURITY.md` as run, date and outcome.

## 5. Measures

Defined in `docs/measures.md`, computed by `scripts/measures.py` from the GitHub API. It prints each number with its count, window and definition, and refuses when the count is too small to mean anything (under 20).

| Measure | Definition |
| --- | --- |
| Revert rate | Agent PRs merged in the window that a later commit reverts within 14 days, over agent PRs merged |
| Escaped bugs | Issues labeled `bug` whose fix PR names an agent PR in an `Introduced-by:` line, per 100 merged agent PRs |
| First-run green | Agent PRs whose first pushed commit passes all required checks, over agent PRs opened |
| Tokens per merged PR | Tokens from all bot runs on a PR and its issue, over merged agent PRs; split into build, verify, fix |
| Replay catch rate | `evals/past-bugs/`: each case is a real past bug's commit plus the test that later caught it. The checks and verifier run on the buggy commit; caught over total |

**Auto-merge gate.** I will not propose auto-merge for any class of change until that class has at least 50 merged agent PRs, zero reverts and zero escaped bugs over 30 days, and a replay catch rate of 100% on its cases. Then I ask you; you decide.

## 6. Build order (Phase 2)

One concern per PR, test first, proof in the PR body, draft only, never merged or force-pushed by me.

1. Move ideation out, delete it and the Antigravity installers (after your yes).
2. Replace `AGENTS.md`, `ENGINEERING_PRINCIPLES.md`, move stack rules to `docs/stacks/saas.md`.
3. One PR per gap in section 2, each with its failing-on-a-real-mistake fixture.
4. Pin actions, add gitleaks and `THIRD_PARTY.md`.
5. Deterministic red-team suite.
6. `skills/verify` and the app verification template.
7. `skills/correct`, prose audit of what remains (`no-prose`, ablation on `AGENTS.md` only).
8. Builder with self-review, end to end on a sample repo (a small app I create, with seeded past bugs).
9. Verifier, then fixer, then intake, then bug hunter, then retro, each end to end on the sample repo.
10. Measures script and replay eval; live red-team run; results in `SECURITY.md`.

Every bot has one command and a sentence form, for example `bash scripts/agent/agent build 12` or "build issue 12".

## 7. Questions for you

1. Move ideation (archive, 6 skills, 6 agents) into a new private repo, then delete it here? Purge it from git history too (needs a force-push you would have to approve)?
2. Do you still use Antigravity? If not, `install.sh`, `install.ps1` and root `plugin.json` go.
3. Are bot comments and labels on the repo's own issues and PRs allowed (my reading of "no messages")?
4. Where did you see local runs assume Docker? I found no Docker use.
5. Budget for the live red-team run and the prose ablation: roughly how many dollars may I spend?
6. Which repo should be the sample for the end-to-end runs: a new private toy repo, or one of yours?
