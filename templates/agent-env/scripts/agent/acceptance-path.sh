#!/usr/bin/env bash
# Prints the committed acceptance file for a branch: .agent/acceptance/<branch>.txt
# with slashes and anything unsafe turned into dashes. Default: current branch.
set -euo pipefail
branch="${1:-$(git branch --show-current)}"
[ -n "$branch" ] || { echo "acceptance-path: no branch (detached HEAD); pass the branch name" >&2; exit 1; }
printf '.agent/acceptance/%s.txt\n' "$(printf '%s' "$branch" | tr -c 'A-Za-z0-9._-' '-')"
