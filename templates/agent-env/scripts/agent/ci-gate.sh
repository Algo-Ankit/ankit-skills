#!/usr/bin/env bash
# The CI review gate. Run it from a checkout of the base branch: its scripts,
# required checks and sensitive paths are the ones that count. The PR is read
# only as data (git archive and git show); none of its code runs here.
# usage: ci-gate.sh BASE_REF HEAD_SHA BRANCH BODY_FILE CHECKS_CONCLUSION
# Optional env: AGENT_GATE_OTHER_PRS (open PRs other than this one with the
# same head commit), AGENT_GATE_PR_BASE and AGENT_GATE_DEFAULT_BRANCH (a PR must
# target the default branch), AGENT_GATE_FORCE_PUSHES (count from the PR
# timeline), AGENT_GATE_ALLOW_BEHIND ("true" skips the up-to-date-with-main
# rule), AGENT_GATE_SKIP_NO_LEDGER ("true" lets human PRs with no ledger
# through, never agent/ branches or a branch that once had a ledger).
# Exit 0 ready, 1 not ready, 2 blocked for the human, 3 usage error.
set -euo pipefail
[ "$#" -eq 5 ] || { echo "usage: ci-gate.sh BASE_REF HEAD_SHA BRANCH BODY_FILE CHECKS_CONCLUSION" >&2; exit 3; }
base="$1" head="$2" branch="$3" body="$4" conclusion="$5"
kit="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(git rev-parse --show-toplevel)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
problems="$work/problems.txt"
: > "$problems"
problem() { printf -- '- %s\n' "$1" >> "$problems"; }

ledger="$(bash "$kit/ledger-path.sh" "$branch")"
merge_base="$(git merge-base "$base" "$head")"
if [ -n "${AGENT_GATE_PR_BASE:-}" ] && [ "${AGENT_GATE_PR_BASE}" != "${AGENT_GATE_DEFAULT_BRANCH:-}" ]; then
  problem "the PR targets ${AGENT_GATE_PR_BASE}; the gate only passes PRs into ${AGENT_GATE_DEFAULT_BRANCH:-the default branch}"
fi
if [ "${AGENT_GATE_FORCE_PUSHES:-0}" != "0" ]; then
  problem "the branch was force-pushed ${AGENT_GATE_FORCE_PUSHES} time(s), so its ledger history cannot be trusted: the human reviews it"
fi
if [ "${AGENT_GATE_OTHER_PRS:-0}" != "0" ]; then
  problem "this commit is also the head of another open PR: the gate judges one PR per commit"
fi
if [ "${AGENT_GATE_ALLOW_BEHIND:-}" != "true" ] && ! git merge-base --is-ancestor "$base" "$head"; then
  problem "the branch is behind main: update it from main so CI re-runs the checks on what will merge"
fi
skip=0
if [ -z "$(git ls-tree --name-only "$head" -- "$ledger")" ]; then
  if [ "${AGENT_GATE_SKIP_NO_LEDGER:-}" = "true" ] && [[ "$branch" != agent/* ]] \
      && [ -z "$(git rev-list -1 "$merge_base..$head" -- "$ledger")" ]; then
    skip=1
  else
    problem "no review ledger at $ledger: ship the PR through ship-ticket, or set AGENT_GATE_SKIP_NO_LEDGER for human PRs"
  fi
fi
[ "$(git ls-tree --format='%(objectmode)' "$head" -- "$ledger")" != "120000" ] || problem "$ledger is a symlink"

if ! git -c core.quotePath=false diff --text -z --numstat --no-renames "$merge_base" "$head" \
    | python3 -I "$kit/agent_flow.py" protected > "$work/lane.txt"; then
  while IFS= read -r line; do problem "$line"; done < "$work/lane.txt"
fi
while IFS= read -r -d '' other; do
  problem "$other: this PR may change only its own ledger"
done < <(git diff -z --name-only "$merge_base" "$head" -- .agent/findings ":(exclude)$ledger")
if [ "$skip" = 1 ]; then
  if [ -s "$problems" ]; then
    echo "Verdict: needs changes"
    cat "$problems"
    exit 1
  fi
  echo "Verdict: not enforced (no review ledger, and AGENT_GATE_SKIP_NO_LEDGER is true)"
  exit 0
fi

previous="$work/previous.json"
printf '{"seq": 0, "reviews": [], "findings": []}\n' > "$previous"
for commit in $(git rev-list --reverse "$merge_base..$head" -- "$ledger"); do
  if git show "$commit:$ledger" > "$work/next.json" 2>/dev/null; then
    if ! python3 -I "$kit/review_gate.py" history "$previous" "$work/next.json" > "$work/history.txt" 2>&1; then
      while IFS= read -r line; do problem "ledger history at ${commit:0:12}: $line"; done < "$work/history.txt"
    fi
    cp "$work/next.json" "$previous"
  else
    problem "ledger was deleted at ${commit:0:12}"
  fi
done

git diff --name-only --no-renames "$merge_base" "$head" > "$work/changed.txt"
tree="$work/tree"
mkdir -p "$tree"
git archive "$head" | tar -x -C "$tree"
find "$tree" -type l -delete
: > "$work/fix-changed.txt"
if [ -f "$tree/$ledger" ]; then
  read -r fix_from fix_to < <(python3 -I -c '
import json, sys
reviews = sorted(json.load(open(sys.argv[1])).get("reviews", []), key=lambda r: r.get("seq", 0))
if len(reviews) > 1 and reviews[-1].get("reviewer") == "combined":
    print(reviews[-2].get("head", "-"), reviews[-1].get("head", "-"))
else:
    print("- -")
' "$tree/$ledger" 2>/dev/null || echo "- -") || true
  if [ "${fix_from:--}" != "-" ] && git cat-file -e "${fix_from}^{commit}" 2>/dev/null && git cat-file -e "${fix_to:--}^{commit}" 2>/dev/null; then
    git diff --name-only --no-renames "$fix_from" "$fix_to" > "$work/fix-changed.txt"
  fi
fi
status=0
AGENT_FINDINGS="$tree/$ledger" python3 -I "$kit/review_gate.py" verdict --head "$head" \
  --code-head "$(bash "$kit/gate-head.sh" "$head" "$ledger" "$base")" --checks-conclusion "$conclusion" \
  --body "$body" --root "$tree" --required "$root/.agent/required-checks" \
  --sensitive "$root/.agent/sensitive-paths" --changed "$work/changed.txt" --fix-changed "$work/fix-changed.txt" > "$work/verdict.txt" 2>&1 || status=$?

{
  echo "This verdict is for PR head ${head:0:12} on base $(git rev-parse --short=12 "$base"); it expires when either moves."
  bash "$kit/revert-rate.sh" "$base" 90
  echo "Reviews in the ledger are self-reported by the owner agent; the gate checks they are consistent, not that they ran."
} >> "$work/verdict.txt"
if [ -s "$problems" ]; then
  echo "Verdict: needs changes"
  cat "$problems"
  sed '1d' "$work/verdict.txt"
  [ "$status" -eq 2 ] && exit 2
  exit 1
fi
cat "$work/verdict.txt"
exit "$status"
