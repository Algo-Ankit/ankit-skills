#!/usr/bin/env bash
# Prints the committed ledger path for a branch: .agent/findings/<branch>.json
# with slashes and anything unsafe turned into dashes. Default: AGENT_BRANCH, the
# current branch, or on a detached CI checkout GITHUB_HEAD_REF or GITHUB_REF_NAME.
set -euo pipefail
branch="${1:-${AGENT_BRANCH:-$(git branch --show-current)}}"
branch="${branch:-${GITHUB_HEAD_REF:-${GITHUB_REF_NAME:-}}}"
[ -n "$branch" ] || { echo "ledger-path: no branch (detached HEAD); pass the branch name" >&2; exit 1; }
printf '.agent/findings/%s.json\n' "$(printf '%s' "$branch" | tr -c 'A-Za-z0-9._-' '-')"
