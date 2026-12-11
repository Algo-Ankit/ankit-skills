#!/usr/bin/env bash
# Installs the kit into a throwaway repo and proves its guards work there.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
target="$(mktemp -d)"
trap 'rm -rf -- "${target:?}"' EXIT
git -C "$target" init -q
bash "$here/scripts/install-agent-env.sh" "$target" >/dev/null
cd "$target"
git -c user.name=ci -c user.email=ci@example.com commit -q --allow-empty -m base
git add -A && git -c user.name=ci -c user.email=ci@example.com commit -q -m kit
AGENT_BASE=HEAD~1 bash scripts/agent/agent-check.sh
if AGENT_BASE=nope bash scripts/agent/agent-check.sh >/dev/null; then echo "missing base passed silently"; exit 1; fi
printf 'x = 1\n# workaround\n' > bad.py && git add bad.py
if AGENT_BASE=HEAD~1 bash scripts/agent/agent-check.sh >/dev/null; then echo "guard missed a new comment"; exit 1; fi
test -f .claude/skills/address-feedback/SKILL.md && test -f .claude/skills/shape-idea/SKILL.md || { echo "address-feedback skill not installed"; exit 1; }
test -f .github/workflows/agent-pr.yml && test -x scripts/agent/can-write.sh && test -x scripts/agent/agent-local.sh || { echo "agent-pr workflow or its scripts not installed"; exit 1; }
[ -z "$(find . -name '*.pyc' -o -name __pycache__ -type d | grep -v "^./.git/" | head -1)" ] || { echo "installer copied Python caches"; exit 1; }
echo "smoke: installed kit is green and its guards fire"
