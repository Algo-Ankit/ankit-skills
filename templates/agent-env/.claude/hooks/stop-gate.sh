#!/usr/bin/env bash
# Stop hook, opt-in with AGENT_STOP_GATE=1 (set it for overnight runs).
# Blocks the agent from finishing while agent-check is red. Runs at most once
# per stop so a stuck agent cannot loop and burn tokens.
set -uo pipefail
[ "${AGENT_STOP_GATE:-0}" = 1 ] || exit 0

active="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("stop_hook_active", False))' 2>/dev/null)"
[ "$active" = "True" ] && exit 0
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
base="${AGENT_BASE:-}"
if [ -z "$base" ]; then
  for c in origin/HEAD origin/main origin/master; do git rev-parse -q --verify "$c" >/dev/null && { base="$c"; break; }; done
fi
if [ -z "$(git status --porcelain 2>/dev/null)" ] && { [ -z "$base" ] || [ -z "$(git log --oneline "$base..HEAD" 2>/dev/null)" ]; }; then exit 0; fi

if ! out="$(AGENT_FAIL_FAST=1 bash scripts/agent/agent-check.sh 2>&1)"; then
  printf 'Checks are red. Fix the cause, then stop.\n%s\n' "$(printf '%s' "$out" | tail -n 30)" >&2
  exit 2
fi
exit 0
