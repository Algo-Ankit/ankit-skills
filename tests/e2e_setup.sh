#!/usr/bin/env bash
# Proves setup.sh on a fresh folder: installs everything, fills the config,
# never clobbers a file, is safe to re-run and leaves agent-check green.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
fail() { echo "e2e_setup: $1"; exit 1; }

target="$work/new-app"
mkdir -p "$target"
printf 'my own rules\n' > "$target/AGENTS.md"
printf "# my own Claude notes\n" > "$target/CLAUDE.md"
digest() { cksum < "$1"; }
mine="$(digest "$target/AGENTS.md")"

bash "$here/setup.sh" "$target" --tenant-key store_id --money-unit paise --sensitive "stock,vendor,po,money" > "$work/first.log"

[ -d "$target/.git" ] || fail "did not init git"
[ "$(digest "$target/AGENTS.md")" = "$mine" ] || fail "overwrote an existing AGENTS.md"
grep -q 'skip  AGENTS.md' "$work/first.log" || fail "did not report the skipped AGENTS.md"
grep -q 'warn  CLAUDE.md does not point to AGENTS.md' "$work/first.log" || fail "no warning for a CLAUDE.md that ignores AGENTS.md"
grep -q 'warn  AGENTS.md has no link to .agent/project.md' "$work/first.log" || fail "no merge hint for an existing AGENTS.md"
grep -qx -- '- Default branch: {{DEFAULT_BRANCH}}' "$target/.agent/project.md" && fail "default branch left empty on a fresh repo"
for f in GEMINI.md .github/copilot-instructions.md .claude/TICKETS.md .agent/project.md \
         .agent/checklists/quality.md .agent/checklists/security.md .agent/checks \
         .claude/skills/ship-ticket/SKILL.md .claude/skills/shape-idea/SKILL.md scripts/agent/agent-check.sh; do
  [ -f "$target/$f" ] || fail "missing $f"
done
grep -qx -- '- Tenant key: store_id' "$target/.agent/project.md" || fail "tenant key not filled"
grep -qx -- '- Money unit: paise' "$target/.agent/project.md" || fail "money unit not filled"
grep -qx -- '- Sensitive writes: stock,vendor,po,money' "$target/.agent/project.md" || fail "sensitive writes not filled"
grep -q '{{' "$target/.agent/project.md" && fail "placeholders left after a full fill"

config_before="$(digest "$target/.agent/project.md")"
bash "$here/setup.sh" "$target" --tenant-key org_id > "$work/second.log"
grep -q 'Done: 0 added' "$work/second.log" || fail "re-run added files"
grep -q 'keep  TENANT_KEY' "$work/second.log" || fail "re-run did not say it kept the tenant key"
[ "$(digest "$target/.agent/project.md")" = "$config_before" ] || fail "re-run changed project.md"

if bash "$here/setup.sh" "$target" --tenant-key 'x|rm' >/dev/null 2>&1; then fail "accepted an unsafe tenant key"; fi
if bash "$here/setup.sh" "$target" --money-unit >/dev/null 2>&1; then fail "accepted a missing value"; fi
pwn="$work/pwned"
mkdir -p "$work/bare-pwn"
if bash "$here/setup.sh" "$work/bare-pwn" --tenant-key "$(printf 'store_id|w %s\nstore_id' "$pwn")" >/dev/null 2>&1; then fail "accepted a value with a newline"; fi
[ -e "$pwn" ] && fail "a flag value ran as a sed command"
if bash "$here/setup.sh" "$target" --sensitive 'a&b' >/dev/null 2>&1; then fail "accepted an ampersand"; fi
if bash "$here/setup.sh" "$target" "$work" >/dev/null 2>&1; then fail "accepted two target folders"; fi
if bash "$here/setup.sh" "$work/nope" >/dev/null 2>&1; then fail "accepted a missing folder"; fi

bare="$work/bare"
mkdir -p "$bare"
bash "$here/setup.sh" "$bare" > "$work/bare.log"
grep -q 'Still to fill in .agent/project.md: TENANT_KEY MONEY_UNIT SENSITIVE_WRITES' "$work/bare.log" || fail "did not list unfilled values"

odd="$work/odd-branch"
mkdir -p "$odd"
git -C "$odd" init -q
git -C "$odd" -c user.name=ci -c user.email=ci@example.com commit -q --allow-empty -m base
git -C "$odd" branch -q -m 'feature/x'
bash "$here/setup.sh" "$odd" > "$work/odd.log"
grep -qx -- '- Default branch: {{DEFAULT_BRANCH}}' "$odd/.agent/project.md" || fail "guessed a feature branch as the default branch"

compat="$work/compat"
mkdir -p "$compat"
BASH_COMPAT=42 bash "$here/setup.sh" "$compat" --tenant-key org_id > /dev/null
grep -qx -- '- Tenant key: org_id' "$compat/.agent/project.md" || fail "older bash wrote quotes into project.md"

old_kit="$work/old-kit"
mkdir -p "$old_kit/.agent"
printf 'banned-patterns: python3 scripts/agent/agent_guard.py banned\n' > "$old_kit/.agent/checks"
bash "$here/setup.sh" "$old_kit" > "$work/old.log"
grep -q 'warn  .agent/checks scans gitignored files' "$work/old.log" || fail "no warning for an old banned-patterns check"

cd "$target"
rm AGENTS.md && cp "$here/templates/agent-env/AGENTS.md" AGENTS.md
git -c user.name=ci -c user.email=ci@example.com commit -q --allow-empty -m base
git add -A && git -c user.name=ci -c user.email=ci@example.com commit -q -m kit
AGENT_BASE=HEAD~1 bash scripts/agent/agent-check.sh >/dev/null || fail "agent-check red on a fresh setup"
printf '.env\n' > .gitignore
printf 'OPENAI_API_KEY=sk-proj-%s\n' "$(printf 'x%.0s' $(seq 1 30))" > .env
AGENT_BASE=HEAD~1 bash scripts/agent/agent-check.sh >/dev/null || fail "a gitignored .env turned agent-check red"
printf 'const k = "AKIA%s";\n' ABCDEFGHIJKLMNOP > leak.ts
if AGENT_BASE=HEAD~1 bash scripts/agent/agent-check.sh > "$work/leak.log"; then fail "secret rule missed an AWS key"; fi
grep -q 'leak.ts:1: An AWS access key is committed' "$work/leak.log" || fail "AWS key message missing"
echo "e2e_setup: setup installs, fills, never clobbers, re-runs cleanly and guards fire"
