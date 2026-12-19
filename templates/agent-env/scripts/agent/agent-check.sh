#!/usr/bin/env bash
# Runs every deterministic check and stays quiet: one line per passing step,
# only the tail of a failing step. Writes .agent/evidence/checks.md for PRs.
# Steps come from .agent/checks ("name: command" per line); without it the
# script detects Python, Node and Go tooling. Full logs: .agent/evidence/logs/.
set -uo pipefail

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT" || exit 1

EVIDENCE_DIR="${AGENT_EVIDENCE_DIR:-.agent/evidence}"
TAIL_LINES="${AGENT_TAIL:-30}"
FAIL_FAST="${AGENT_FAIL_FAST:-0}"
# Unset AGENT_BASE lets new-comments.sh find the default branch itself.
[ -n "${AGENT_BASE:-}" ] && export AGENT_BASE
# Agent runs pass a frozen copy of the checks, so check lines an agent adds
# mid-run do not execute until a human-reviewed run picks them up.
CHECKS_FILE="${AGENT_CHECKS_FILE:-.agent/checks}"

mkdir -p "$EVIDENCE_DIR/logs"
SUMMARY="$EVIDENCE_DIR/checks.md"
printf '# Checks\n\nhead: %s\ndirty: %s\n\n' \
  "$(git rev-parse HEAD 2>/dev/null || echo none)" \
  "$([ -z "$(git status --porcelain -- . ':(exclude).agent/findings' 2>/dev/null)" ] && echo no || echo yes)" > "$SUMMARY"
failed=0

step() {
  local name="$1" cmd="$2" log start secs
  log="$EVIDENCE_DIR/logs/${name//[^A-Za-z0-9_.-]/_}.log"
  start="$(date +%s)"
  if bash -o pipefail -c "$cmd" >"$log" 2>&1 </dev/null; then
    secs=$(( $(date +%s) - start ))
    echo "ok   $name (${secs}s)"
    echo "- ok: $name (${secs}s)" >> "$SUMMARY"
    printf '%s\t%s\tok\t%s\n' "$(date -u +%FT%TZ)" "$name" "$secs" >> "$EVIDENCE_DIR/history.tsv"
  else
    printf '%s\t%s\tfail\t%s\n' "$(date -u +%FT%TZ)" "$name" "$(( $(date +%s) - start ))" >> "$EVIDENCE_DIR/history.tsv"
    echo "FAIL $name"
    tail -n "$TAIL_LINES" "$log"
    { echo "- FAIL: $name"; echo '```'; tail -n "$TAIL_LINES" "$log"; echo '```'; } >> "$SUMMARY"
    failed=1
  fi
  if [ "$failed" = 1 ] && [ "$FAIL_FAST" = 1 ]; then exit 1; fi
}

has() { command -v "$1" >/dev/null 2>&1; }
npm_script() { [ -f package.json ] && node -e "process.exit((require('./package.json').scripts||{})['$1']?0:1)" 2>/dev/null; }

if [ -f "$CHECKS_FILE" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ''|'#'*) continue ;; esac
    case "$line" in
      *:*) step "${line%%:*}" "${line#*:}" ;;
      *) echo "FAIL .agent/checks: line has no 'name:' prefix: $line"; failed=1 ;;
    esac
  done < "$CHECKS_FILE"
else
  [ -f .agent/banned-patterns.tsv ] && step banned-patterns "git ls-files -z -co --exclude-standard | python3 scripts/agent/agent_guard.py banned --stdin"
  if [ -f pyproject.toml ] || [ -f setup.py ] || [ -f requirements.txt ]; then
    has ruff && step py-lint "ruff check --quiet ."
    has mypy && { [ -f mypy.ini ] || grep -q '\[tool.mypy\]' pyproject.toml 2>/dev/null; } && step py-types "mypy ."
    has pytest && step py-tests "pytest -q -x --no-header -p no:cacheprovider || [ \$? -eq 5 ]"
  fi
  if [ -f package.json ]; then
    npm_script lint && step js-lint "npm run -s lint"
    if npm_script typecheck; then step js-types "npm run -s typecheck"
    elif [ -f tsconfig.json ] && [ -x node_modules/.bin/tsc ]; then step js-types "node_modules/.bin/tsc --noEmit"; fi
    npm_script test && step js-tests "npm test --silent"
  fi
  if [ -f go.mod ]; then
    step go-vet "go vet ./..."
    step go-tests "go test ./..."
  fi
fi

if [ "$failed" = 1 ]; then echo "agent-check: FAILED (summary in $SUMMARY)"; exit 1; fi
echo "agent-check: all green"
