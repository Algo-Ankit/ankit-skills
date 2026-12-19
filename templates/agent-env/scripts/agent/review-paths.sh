#!/usr/bin/env bash
# Writes the paths the review gate judges, NUL-separated, into OUT:
#   OUT/changed      every path the PR changes since its merge base with BASE
#   OUT/fix-changed  for each combined review after an earlier one: "SEQ<TAB>PATH"
#                    for every path changed between the review before it and it;
#                    SEQ 0 is the fix not yet reviewed: newest review to HEAD.
#                    A range whose ends are not commits on HEAD's history is
#                    written as "(unknown fix range)", which widens the review.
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
for before, review in zip(reviews, reviews[1:]):
    if isinstance(review, dict) and review.get("reviewer") == "combined":
        print(review["seq"], before.get("head", "-"), review.get("head", "-"))
if reviews and isinstance(reviews[-1], dict):
    print(0, reviews[-1].get("head", "-"), sys.argv[2])
' "$ledger" "$head" | while read -r seq from to; do
  hex='^[0-9a-f]{7,64}$'
  if [[ "$from" =~ $hex && "$to" =~ $hex ]] && git cat-file -e "$from^{commit}" 2>/dev/null \
    && git cat-file -e "$to^{commit}" 2>/dev/null && git merge-base --is-ancestor "$from" "$to" \
    && git merge-base --is-ancestor "$to" "$head"; then
    diffz "$from" "$to" | while IFS= read -r -d '' path; do printf '%s\t%s\0' "$seq" "$path"; done
  else
    printf '%s\t(unknown fix range)\0' "$seq"
  fi
done >> "$out/fix-changed"
