#!/usr/bin/env bash
# Prints the commit the reviews must have seen: the newest commit on the
# branch's own line that changed anything other than this branch's ledger.
# A merge counts only if its tree differs from what git would make on its
# own, so updating the branch from main does not make clean reviews stale,
# while a hand-resolved conflict does.
# usage: gate-head.sh [REV] [LEDGER]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
rev="${1:-HEAD}"
ledger="${2:-$(bash "$here/ledger-path.sh")}"
code="$(git log -1 --first-parent --no-merges --format=%H "$rev" -- . ":(exclude)$ledger")"
[ -n "$code" ] || code="$(git rev-parse "$rev")"
for merge in $(git rev-list --first-parent --merges "$code..$rev"); do
  auto="$(git merge-tree --write-tree "$merge^1" "$merge^2" 2>/dev/null | head -1)" || auto=""
  if [ "$auto" != "$(git rev-parse "$merge^{tree}")" ]; then
    code="$merge"
    break
  fi
done
echo "$code"
