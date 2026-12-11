#!/usr/bin/env bash
# PostToolUse hook: checks only the file Claude just edited. On failure it
# prints a short message and exits 2, which Claude Code feeds back to the
# agent so it fixes the problem in the same turn, before review.
set -uo pipefail

file="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))' 2>/dev/null)"
[ -n "$file" ] && [ -f "$file" ] || exit 0
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

msg=""
run() { local out; out="$("$@" 2>&1)" || msg+="${out}"$'\n'; }

[ -f scripts/agent/agent_guard.py ] && run python3 scripts/agent/agent_guard.py banned "$file"
case "$file" in
  *.py) command -v ruff >/dev/null 2>&1 && run ruff check --quiet "$file" ;;
  *.ts|*.tsx|*.js|*.jsx|*.mjs|*.cjs) [ -x node_modules/.bin/eslint ] && run node_modules/.bin/eslint --quiet "$file" ;;
  *.go) command -v gofmt >/dev/null 2>&1 && [ -n "$(gofmt -l "$file")" ] && msg+="gofmt: $file is not formatted"$'\n' ;;
  *.sh) command -v shellcheck >/dev/null 2>&1 && run shellcheck "$file" ;;
esac

[ -z "$msg" ] && exit 0
printf '%s' "$msg" | tail -n 30 >&2
exit 2
