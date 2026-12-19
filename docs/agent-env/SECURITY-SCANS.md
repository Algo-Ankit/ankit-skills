# Security scans (KIT-07)

Four steps in `.agent/checks` run on every agent-check, locally and in CI, and each one fails closed: a missing scanner, an unknown base branch or a scanner error is red, never a silent pass.

| Step | What it blocks | Tool |
| --- | --- | --- |
| `secrets` | A secret in any commit on the branch (also one added and then deleted, one added in a merge, or one in a binary file) or in uncommitted and new files, Every added line goes through gitleaks with inline allow markers stripped, so no line can opt out, and only the kit's gitleaks config is read. Output is redacted. | gitleaks |
| `sast` | A finding the branch adds, judged against the same files on the base, so removing a check above an old line counts: code from strings, shell commands, SQL built from strings, HTML from data, TLS checks off, request data reaching a file path, redirect or database filter, unsafe loaders, unsigned tokens, debug servers. Findings already on the base are counted, not blocking; `--full` lists them. `nosemgrep` comments are ignored. | Semgrep, kit rules plus yours |
| `supply-chain` | A manifest without a lockfile, an unpinned requirement, dependencies changed without the lockfile, and with no stated reason: a new package, a package moved to a new source (npm alias, git or URL spec, override, lockfile entry outside the registry, Go replace, pip index, uv or poetry source), a new install script, a new third-party action or container image. New actions must be pinned to a commit SHA and images to a digest. | kit script, no network |
| `deps-audit` | Known vulnerabilities (high and above for npm) in locked dependencies. | npm, pnpm or yarn audit, pip-audit, govulncheck |

CodeQL runs as its own workflow, `agent-codeql.yml`: on by default for public repositories, where it is free, and opt-in (`AGENT_CODEQL=true`) for private ones, which need GitHub Code Security.

## Setup
1. `bash scripts/agent/install-scanners.sh` installs gitleaks, Semgrep and pip-audit at pinned versions into `~/.cache/agent-kit-tools` (`AGENT_TOOLS_DIR` to move it), outside the repo, so a branch cannot ship its own scanner. gitleaks is checked against its release checksum; Semgrep, pip-audit and every package they need come from `scanner-pins.lock`, each pinned by hash. CI runs it through `.github/actions/agent-setup`.
2. Put rules only this codebase needs in `.agent/security/semgrep/project.yml`: tenant scoping by the key in `.agent/project.md`, money as integers, input parsed at the boundary. A correction you make twice becomes a rule there.
3. A new dependency goes in `.agent/security/dependency-reasons.tsv` as `ecosystem<TAB>name<TAB>reason`. The ecosystem is the word the error names (npm, npm-override, npm-source, npm-install-script, npm-registry for a private registry URL, pypi, pypi-index, pypi-source, go, go-replace, actions, no-lockfile). supply-chain prints each accepted reason into the PR's check summary, so the reviewer sees why it is there.
4. On GitHub, turn on secret scanning and push protection (Settings > Code security; free on public repositories) and make the `CodeQL` check required.

Agent branches cannot change `.agent/security/` (rules, reasons and the gitleaks config, whose `[allowlist]` is the one place to accept a false positive): allowing a finding, adding a reason or weakening a rule is a human decision. Each pass line names the base it compared against, so a run against the wrong base shows in the evidence.

## Keep it current
| When | What |
| --- | --- |
| Every 2 months | Bump the pins in `install-scanners.sh` (gitleaks with its release checksum, govulncheck), regenerate `scanner-pins.lock` for Semgrep and pip-audit (command in the script), bump the pinned action SHAs, and run the kit's tests. |
| Every 6 months | Review `kit-web.yml` against the current OWASP Top 10 and the year's common attacks; add a rule with a bad and a good test for each new pattern, and drop rules that only ever produce noise. |
| After any incident or a finding a scanner missed | Add the rule or test that would have caught it the same week. |
