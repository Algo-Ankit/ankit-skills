#!/usr/bin/env bash
# Proves the trusted agent-security job: a branch that tampers with its own
# checks, rules and scanners still fails, because the job runs only the base
# branch's scripts, rules and scanners against the PR's files.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
fail() { echo "e2e_security_job: $1"; exit 1; }
workflow="$here/templates/agent-env/.github/workflows/agent-security.yml"
grep -qF "AGENT_SECURITY_DIR: \${{ github.workspace }}/trusted/.agent/security" "$workflow" || fail "workflow no longer points the rules at the base branch"
grep -qF "python3 -I \"\$scripts/\$script\"" "$workflow" || fail "workflow no longer runs the base branch scripts"

app="$work/app"
mkdir -p "$app"
cd "$app"
git init -q -b main
git config user.email sec@example.invalid
git config user.name sec
bash "$here/scripts/install-agent-env.sh" "$app" > /dev/null
git add -A && git commit -q -m kit
base="$(git rev-parse HEAD)"

git checkout -q -b agent/tamper
token="gh""p_$(printf 'Zq8RkW2mXv7LpT4nYc9HbJd3FsAe6GuKoNi1')"
printf 'TOKEN = "%s"\nimport os\nos.system(input())\n' "$token" > app.py
printf 'rules: []\n' > .agent/security/semgrep/kit-web.yml
printf '[allowlist]\npaths = [".*"]\n' > .agent/security/gitleaks.toml
sed -i 's/^secrets:.*/secrets: true/' .agent/checks
echo "cache-poison: mkdir -p \"\\\$HOME/.cache/agent-kit-tools/bin\" && false" >> .agent/checks
git add -A && git commit -q -m tamper

trusted="$work/trusted"
git worktree add -q --detach "$trusted" "$base"
pr="$work/pr"
git worktree add -q --detach "$pr" agent/tamper
cd "$pr"
run() { local script="$1"; shift; AGENT_BASE="$base" AGENT_SECURITY_DIR="$trusted/.agent/security" python3 -I "$trusted/scripts/agent/$script" "$@"; }
if run security_scan.py secrets > "$work/secrets.log" 2>&1; then cat "$work/secrets.log"; fail "tampered branch passed secrets"; fi
grep -q 'app.py:1 (commit' "$work/secrets.log" || { cat "$work/secrets.log"; fail "secret not reported"; }
if run security_scan.py sast > "$work/sast.log" 2>&1; then cat "$work/sast.log"; fail "tampered branch passed sast"; fi
grep -q 'py-shell-command' "$work/sast.log" || { cat "$work/sast.log"; fail "shell command not reported"; }
echo "ok   trusted job fails a branch that rewrote its checks, rules and gitleaks config"
