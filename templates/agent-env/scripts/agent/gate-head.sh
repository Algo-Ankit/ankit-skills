#!/usr/bin/env bash
# Prints the commit the reviews must have seen: the newest commit on the
# branch's own line that changed anything other than this branch's ledger.
# A merge is skipped only when it is a plain update from the base branch:
# two parents, the second already in BASE, and the tree git itself would
# make. Any other merge, or a hand-resolved conflict, makes reviews stale.
# usage: gate-head.sh [REV] [LEDGER] [BASE]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
rev="${1:-HEAD}"
ledger="${2:-$(bash "$here/ledger-path.sh")}"
base="${3:-origin/HEAD}"
git rev-parse -q --verify "$base^{commit}" > /dev/null || base="main"
if ! git merge-tree --write-tree HEAD HEAD > /dev/null 2>&1; then
  echo "gate-head: git 2.38 or newer is needed to check merges; every merge counts as unreviewed" >&2
  can_check=0
else
  can_check=1
fi
code="$(git log -1 --first-parent --no-merges --format=%H "$rev" -- . ":(exclude)$ledger")"
[ -n "$code" ] || code="$(git rev-parse "$rev")"
for merge in $(git rev-list --first-parent --merges "$code..$rev"); do
  clean=0
  if [ "$can_check" = 1 ] && [ "$(git rev-list --parents -n 1 "$merge" | wc -w)" = 3 ] \
      && git merge-base --is-ancestor "$merge^2" "$base"; then
    auto="$(git merge-tree --write-tree "$merge^1" "$merge^2" 2>/dev/null | head -1)" || auto=""
    [ "$auto" = "$(git rev-parse "$merge^{tree}")" ] && clean=1
  fi
  if [ "$clean" = 0 ]; then
    code="$merge"
    break
  fi
done
echo "$code"
