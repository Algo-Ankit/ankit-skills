# Security scans (KIT-07)

Four steps run on every PR and each one fails closed: a missing scanner, an unknown base branch or a scanner error is red, never a silent pass.

The trusted run is the `agent-security` workflow: it takes the scripts, rules, gitleaks config and pinned scanners from the base branch and reads the PR only as files, so no branch code runs and a branch cannot replace a scanner or switch a check off. Make its `security` check required. The same four steps in `.agent/checks` are the fast pre-check for agents and for you, before anything is pushed.

| Step | What it blocks | Tool |
| --- | --- | --- |
| `secrets` | A secret on any line the branch adds, in every commit (also on a merged side branch, in a merge itself, in a binary or non-UTF-8 file, or added and later deleted), uncommitted or new. The lines are scanned at their real paths, so path rules and the config's allowlist apply, and again under neutral names, so no folder or file name gitleaks skips by default can hide a secret; inline allow markers and a branch's own .gitleaksignore are ignored; only the kit's gitleaks config is read. Output is redacted. | gitleaks |
| `sast` | A finding the branch adds, judged against the same files on the base, so removing a check above an old line counts: code from strings, shell commands, SQL built from strings, HTML from data, TLS checks off, request data reaching a file path, redirect or database filter, unsafe loaders, unsigned tokens, debug servers. Findings already on the base, also in a moved file, are counted, not blocking; `--full` lists them. `nosemgrep` comments are ignored. | Semgrep, kit rules plus yours |
| `supply-chain` | A manifest without a lockfile, an unpinned requirement, dependencies changed without the lockfile, and with no stated reason: a new package, a package moved to a new source (npm alias, git or URL spec, override, Go replace, pip index, uv or poetry source, a direct URL), a new host in any lockfile or package-manager config (.npmrc, .yarnrc.yml, bunfig.toml, uv.toml, poetry.toml, pip.conf), a changed integrity hash for the same version, a new install script, a new third-party action or container image. New actions must be pinned to a commit SHA and images to a digest. | kit script, no network |
| `deps-audit` | Known vulnerabilities (high and above for npm) in locked dependencies, asked of the public advisory sources, never a registry, proxy or script the branch configured: JS audits run on a scratch copy of the manifest and lockfile alone. Yarn Berry, bun, uv, poetry, pdm and Pipfile lockfiles need your own audit line in `.agent/checks`. | npm, pnpm or yarn audit, pip-audit, govulncheck |

CodeQL runs as its own workflow, `agent-codeql.yml`: on by default for public repositories, where it is free, and opt-in (`AGENT_CODEQL=true`) for private ones, which need GitHub Code Security.

## Setup
1. `bash scripts/agent/install-scanners.sh` installs gitleaks, Semgrep and pip-audit at pinned versions into `~/.cache/agent-kit-tools` (`AGENT_TOOLS_DIR` to move it), outside the repo, so a branch cannot ship its own scanner. gitleaks is checked against its release checksum; Semgrep, pip-audit and every package they need come from `scanner-pins.lock`, each pinned by hash. CI runs it through `.github/actions/agent-setup`.
2. Put rules only this codebase needs in `.agent/security/semgrep/project.yml`: tenant scoping by the key in `.agent/project.md`, money as integers, input parsed at the boundary. A correction you make twice becomes a rule there.
3. A new dependency goes in `.agent/security/dependency-reasons.tsv` as `ecosystem<TAB>name<TAB>reason`. The ecosystem is the word the error names (npm, npm-override, npm-integrity, npm-install-script, package-host for a private registry or mirror, pypi, pypi-index, pypi-source, go, go-replace, actions, no-lockfile). supply-chain prints each accepted reason into the PR's check summary, so the reviewer sees why it is there.
4. On GitHub, turn on secret scanning and push protection (Settings > Code security; free on public repositories) and make the `security` (agent-security) and `CodeQL` checks required.

Agent branches cannot change `.agent/security/` (rules, reasons and the gitleaks config, whose `[allowlist]` is the one place to accept a false positive): allowing a finding, adding a reason or weakening a rule is a human decision. Each pass line names the base it compared against, so a run against the wrong base shows in the evidence.

## Keep it current
| When | What |
| --- | --- |
| Every 2 months | Bump the pins in `install-scanners.sh` (gitleaks with its release checksum, govulncheck), regenerate `scanner-pins.lock` for Semgrep and pip-audit (command in the script), bump the pinned action SHAs, and run the kit's tests. |
| Every 6 months | Review `kit-web.yml` against the current OWASP Top 10 and the year's common attacks; add a rule with a bad and a good test for each new pattern, and drop rules that only ever produce noise. |
| After any incident or a finding a scanner missed | Add the rule or test that would have caught it the same week. |
