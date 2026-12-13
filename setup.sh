#!/usr/bin/env bash
# One-step setup for a new or existing repo. Local copy only, no downloads,
# never overwrites a file, safe to run again.
# Usage: bash setup.sh [TARGET_DIR] [--tenant-key KEY] [--money-unit UNIT] [--sensitive "a,b,c"]
set -euo pipefail

usage() {
  echo "usage: bash setup.sh [TARGET_DIR] [--tenant-key store_id|none] [--money-unit paise] [--sensitive \"stock,vendor,po,money\"]" >&2
  exit 2
}

target="."
tenant="" money="" sensitive=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --tenant-key) [ "$#" -ge 2 ] || usage; tenant="$2"; shift 2 ;;
    --money-unit) [ "$#" -ge 2 ] || usage; money="$2"; shift 2 ;;
    --sensitive) [ "$#" -ge 2 ] || usage; sensitive="$2"; shift 2 ;;
    -h|--help) usage ;;
    -*) echo "unknown option: $1" >&2; usage ;;
    *) target="$1"; shift ;;
  esac
done

valid() {
  local value="$1" pattern="$2" label="$3"
  if [ -n "$value" ] && ! printf '%s' "$value" | grep -Eqx "$pattern"; then
    echo "invalid $label: $value" >&2
    exit 2
  fi
}
valid "$tenant" '[A-Za-z_][A-Za-z0-9_.]{0,63}' "--tenant-key (letters, digits, _ or .)"
valid "$money" '[a-z]{1,16}' "--money-unit (lowercase word, for example paise)"
valid "$sensitive" '[a-z0-9_]{1,32}(, ?[a-z0-9_]{1,32}){0,19}' "--sensitive (comma-separated lowercase words)"

[ -d "$target" ] || { echo "not a directory: $target" >&2; exit 2; }
target="$(cd "$target" && pwd)"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! git -C "$target" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git -C "$target" init -q
  echo "init  git repository"
fi

bash "$here/scripts/install-agent-env.sh" "$target"

branch="$(git -C "$target" symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null || true)"
branch="${branch#origin/}"
[ -n "$branch" ] || branch="$(git -C "$target" symbolic-ref --short HEAD 2>/dev/null || echo main)"

config="$target/.agent/project.md"
fill() {
  local key="$1" value="$2"
  [ -n "$value" ] || return 0
  if grep -q "{{$key}}" "$config"; then
    sed "s|{{$key}}|$value|" "$config" > "$config.tmp" && mv "$config.tmp" "$config"
    echo "set   $key = $value"
  else
    echo "keep  $key (already set in .agent/project.md, edit it there)"
  fi
}
fill TENANT_KEY "$tenant"
fill MONEY_UNIT "$money"
fill SENSITIVE_WRITES "$sensitive"
fill DEFAULT_BRANCH "$branch"

echo ""
if grep -q '{{' "$config"; then
  echo "Still to fill in .agent/project.md: $(grep -o '{{[A-Z_]*}}' "$config" | tr -d '{}' | tr '\n' ' ')(the agent asks if you skip it)"
fi
cat <<'NEXT'
Next, in your coding agent:
  1. "run agent-env-setup"   fills .agent/checks for your stack and wires CI (once)
  2. "run shape-idea"        new project or vague idea: grill it, spec it, split it into .claude/TICKETS.md
  3. "ship ticket ABC-1"     builds one ticket to a reviewed draft PR (ship-ticket skill)
Optional, Claude Code: /plugin marketplace add mattpocock/skills  (grill-me, to-spec, to-tickets, wayfinder)
NEXT
