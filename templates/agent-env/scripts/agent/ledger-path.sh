#!/usr/bin/env bash
# Prints the committed ledger path for a branch: .agent/findings/<branch>.json
# with slashes and anything unsafe turned into dashes. Default: current branch.
set -euo pipefail
branch="${1:-$(git branch --show-current)}"
[ -n "$branch" ] || { echo "ledger-path: no branch (detached HEAD); pass the branch name" >&2; exit 1; }
printf '.agent/findings/%s.json\n' "$(printf '%s' "$branch" | tr -c 'A-Za-z0-9._-' '-')"
