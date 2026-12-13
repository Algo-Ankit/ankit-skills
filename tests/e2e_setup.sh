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
mine="$(sha256sum "$target/AGENTS.md")"

bash "$here/setup.sh" "$target" --tenant-key store_id --money-unit paise --sensitive "stock,vendor,po,money" > "$work/first.log"

[ -d "$target/.git" ] || fail "did not init git"
[ "$(sha256sum "$target/AGENTS.md")" = "$mine" ] || fail "overwrote an existing AGENTS.md"
grep -q 'skip  AGENTS.md' "$work/first.log" || fail "did not report the skipped AGENTS.md"
for f in CLAUDE.md GEMINI.md .github/copilot-instructions.md .claude/TICKETS.md .agent/project.md \
         .agent/checklists/quality.md .agent/checklists/security.md .agent/checks \
         .claude/skills/ship-ticket/SKILL.md .claude/skills/shape-idea/SKILL.md scripts/agent/agent-check.sh; do
  [ -f "$target/$f" ] || fail "missing $f"
done
grep -qx -- '- Tenant key: store_id' "$target/.agent/project.md" || fail "tenant key not filled"
grep -qx -- '- Money unit: paise' "$target/.agent/project.md" || fail "money unit not filled"
grep -qx -- '- Sensitive writes: stock,vendor,po,money' "$target/.agent/project.md" || fail "sensitive writes not filled"
grep -q '{{' "$target/.agent/project.md" && fail "placeholders left after a full fill"

config_before="$(sha256sum "$target/.agent/project.md")"
bash "$here/setup.sh" "$target" --tenant-key org_id > "$work/second.log"
grep -q 'Done: 0 added' "$work/second.log" || fail "re-run added files"
grep -q 'keep  TENANT_KEY' "$work/second.log" || fail "re-run did not say it kept the tenant key"
[ "$(sha256sum "$target/.agent/project.md")" = "$config_before" ] || fail "re-run changed project.md"

if bash "$here/setup.sh" "$target" --tenant-key 'x|rm' >/dev/null 2>&1; then fail "accepted an unsafe tenant key"; fi
if bash "$here/setup.sh" "$target" --money-unit >/dev/null 2>&1; then fail "accepted a missing value"; fi
if bash "$here/setup.sh" "$work/nope" >/dev/null 2>&1; then fail "accepted a missing folder"; fi

bare="$work/bare"
mkdir -p "$bare"
bash "$here/setup.sh" "$bare" > "$work/bare.log"
grep -q 'Still to fill in .agent/project.md: TENANT_KEY MONEY_UNIT SENSITIVE_WRITES' "$work/bare.log" || fail "did not list unfilled values"

cd "$target"
rm AGENTS.md && cp "$here/templates/agent-env/AGENTS.md" AGENTS.md
git -c user.name=ci -c user.email=ci@example.com commit -q --allow-empty -m base
git add -A && git -c user.name=ci -c user.email=ci@example.com commit -q -m kit
AGENT_BASE=HEAD~1 bash scripts/agent/agent-check.sh >/dev/null || fail "agent-check red on a fresh setup"
printf 'const k = "AKIA%s";\n' ABCDEFGHIJKLMNOP > leak.ts
if AGENT_BASE=HEAD~1 bash scripts/agent/agent-check.sh >/dev/null; then fail "secret rule missed an AWS key"; fi
echo "e2e_setup: setup installs, fills, never clobbers, re-runs cleanly and guards fire"
