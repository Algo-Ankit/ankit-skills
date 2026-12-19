#!/usr/bin/env bash
# Writes the paths the review gate judges, NUL-separated, into OUT:
#   OUT/changed      every path the PR changes since its merge base with BASE
#   OUT/fix-changed  "KIND<TAB>PATH" for KIND quality and security: every path
#                    changed since the newest review of exactly that kind (or the
#                    first review, if none), so a combined checker never stands in
#                    for that kind on code that widens the fix. A range whose start
#                    is not a commit on HEAD's history is "(unknown fix range)".
# Used by ci-gate.sh and by ship-ticket before plan and verdict, so both agree.
# usage: review-paths.sh BASE HEAD LEDGER_FILE OUT
set -euo pipefail
base="$1"
head="$(git rev-parse --verify "$2^{commit}")"
ledger="$3"
out="$4"
mkdir -p "$out"
diffz() { git -c core.quotePath=false diff -z --name-only --no-renames "$1" "$2" --; }
diffz "$(git merge-base "$base" "$head")" "$head" > "$out/changed"
: > "$out/fix-changed"
[ -f "$ledger" ] || exit 0
python3 -I -c '
import json, sys
try:
    reviews = sorted(json.load(open(sys.argv[1]))["reviews"], key=lambda r: r["seq"])
except Exception:
    sys.exit(0)  # the verdict refuses a malformed ledger itself
for kind in ("quality", "security"):
    own = [r for r in reviews if isinstance(r, dict) and r.get("reviewer") == kind]
    start = own[-1] if own else (reviews[0] if reviews else None)
    if isinstance(start, dict):
        print(kind, start.get("head", "-"))
' "$ledger" | while read -r kind from; do
  if [[ "$from" =~ ^[0-9a-f]{7,64}$ ]] && git cat-file -e "$from^{commit}" 2>/dev/null \
    && git merge-base --is-ancestor "$from" "$head"; then
    diffz "$from" "$head" | while IFS= read -r -d '' path; do printf '%s\t%s\0' "$kind" "$path"; done
  else
    printf '%s\t(unknown fix range)\0' "$kind"
  fi
done >> "$out/fix-changed"
