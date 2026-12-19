# Security scans (KIT-07)

Four steps in `.agent/checks` run on every agent-check, locally and in CI, and each one fails closed: a missing scanner, an unknown base branch or a scanner error is red, never a silent pass.

| Step | What it blocks | Tool |
| --- | --- | --- |
| `secrets` | A secret in any commit on the branch (also one added and then deleted) or in uncommitted and new files. Output is redacted. | gitleaks |
| `sast` | A risky pattern on a line the branch adds: code from strings, shell commands, SQL built from strings, HTML from data, TLS checks off, request data reaching a file path, redirect or database filter, unsafe loaders, unsigned tokens, debug servers. Older findings on untouched lines are counted, not blocking; `--full` lists them. | Semgrep, kit rules plus yours |
| `supply-chain` | A manifest without a lockfile, an unpinned requirement, dependencies changed without the lockfile, a new package or third-party action with no stated reason, a new action not pinned to a commit SHA. | kit script, no network |
| `deps-audit` | Known vulnerabilities (high and above for npm) in locked dependencies. | npm, pnpm or yarn audit, pip-audit, govulncheck |

CodeQL runs as its own workflow, `agent-codeql.yml`: on by default for public repositories, where it is free, and opt-in (`AGENT_CODEQL=true`) for private ones, which need GitHub Code Security.

## Setup
1. `bash scripts/agent/install-scanners.sh` installs gitleaks, Semgrep and pip-audit at pinned versions into `.agent/tools/` (gitignored), checking the gitleaks checksum first. CI runs it through `.github/actions/agent-setup`.
2. Put rules only this codebase needs in `.agent/security/semgrep/project.yml`: tenant scoping by the key in `.agent/project.md`, money as integers, input parsed at the boundary. A correction you make twice becomes a rule there.
3. A new dependency goes in `.agent/security/dependency-reasons.tsv` as `ecosystem<TAB>name<TAB>reason`. supply-chain prints each accepted reason into the PR's check summary, so the reviewer sees why it is there.
4. On GitHub, turn on secret scanning and push protection (Settings > Code security; free on public repositories) and make the `CodeQL` check required.

Agent branches cannot change `.agent/security/` or `.gitleaksignore`: allowing a finding, adding a reason or weakening a rule is a human decision.

## Keep it current
| When | What |
| --- | --- |
| Every 2 months | Bump the pins in `install-scanners.sh` (gitleaks with its release checksum, Semgrep, pip-audit, govulncheck) and the pinned action SHAs; run the kit's tests. |
| Every 6 months | Review `kit-web.yml` against the current OWASP Top 10 and the year's common attacks; add a rule with a bad and a good test for each new pattern, and drop rules that only ever produce noise. |
| After any incident or a finding a scanner missed | Add the rule or test that would have caught it the same week. |
