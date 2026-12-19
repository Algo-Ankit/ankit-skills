#!/usr/bin/env bash
# Prints how many merged PRs with a review ledger landed on BASE in the last
# DAYS days, and how many of those were reverted. Revert and reapply commits
# are not counted as merged PRs, and a re-land (a revert of a revert) is not a revert.
# usage: revert-rate.sh BASE [DAYS]
set -euo pipefail
base="$1"
days="${2:-90}"
log() { git log --first-parent --since="$days.days" --format=%s "$base" -- .agent/findings; }
merged="$(log | grep -cvE '^(Revert|Reapply) "' || true)"
reverts="$(log | grep -E '^Revert "' | grep -cvE '^Revert "(Revert|Reapply) ' || true)"
echo "Revert rate, last $days days on the base: $reverts reverts for $merged merged PRs with a ledger."
