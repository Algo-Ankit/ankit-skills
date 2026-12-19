#!/usr/bin/env bash
# Judges one open PR and reports the agent-gate check run on its head. Run
# from a checkout of the default branch, as the agent-gate workflow does.
# Needs GH_TOKEN, REPO and DEFAULT_BRANCH in the environment.
# usage: gate-pr.sh PR_NUMBER
set -euo pipefail
pr="$1"
kit="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
gh api "repos/$REPO/pulls/$pr" > "$work/pr.json"
head="$(jq -r .head.sha "$work/pr.json")"
run_id="$(gh api -X POST "repos/$REPO/check-runs" -f name=agent-gate -f head_sha="$head" -f status=in_progress --jq .id)"
finish() {
  gh api -X PATCH "repos/$REPO/check-runs/$run_id" -f status=completed -f conclusion="$1" \
    -f "output[title]=$2" -f "output[summary]=$3" > /dev/null
}
trap 'finish failure "agent-gate could not run" "The gate stopped before a verdict; see the job log."' ERR
branch="$(jq -r .head.ref "$work/pr.json")"
export AGENT_GATE_PR_BASE AGENT_GATE_DEFAULT_BRANCH AGENT_GATE_FORCE_PUSHES
AGENT_GATE_PR_BASE="$(jq -r .base.ref "$work/pr.json")"
AGENT_GATE_DEFAULT_BRANCH="$DEFAULT_BRANCH"
jq -r '.body // ""' "$work/pr.json" > "$work/body.md"
auth="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$GH_TOKEN" | base64 -w0)"
git -c http.extraheader="$auth" fetch -q origin "$DEFAULT_BRANCH" "pull/$pr/head"
AGENT_GATE_FORCE_PUSHES="$(gh api --paginate "repos/$REPO/issues/$pr/timeline?per_page=100" \
  --jq '[.[] | select(.event == "head_ref_force_pushed")] | length' | awk '{n += $1} END {print n + 0}')"
wf_run="$(gh api "repos/$REPO/actions/workflows/agent-pr.yml/runs?head_sha=$head&event=pull_request&per_page=50" \
  | jq -r --argjson pr "$pr" '.workflow_runs | map(select(any(.pull_requests[]?; .number == $pr))) | sort_by(.created_at) | last | .id // empty')"
export AGENT_GATE_OTHER_PRS
AGENT_GATE_OTHER_PRS="$(gh api "repos/$REPO/commits/$head/pulls" \
  | jq -r --argjson pr "$pr" '[.[] | select(.state == "open" and .number != $pr)] | length')"
conclusion=missing
if [ -n "$wf_run" ]; then
  conclusion="$(gh api "repos/$REPO/actions/runs/$wf_run/jobs" \
    --jq '[.jobs[] | select(.name == "checks")] | last | (.conclusion // .status // "missing")')"
fi
status=0
env -u GH_TOKEN bash "$kit/ci-gate.sh" "origin/$DEFAULT_BRANCH" "$head" "$branch" "$work/body.md" \
  "${conclusion:-missing}" > "$work/verdict.txt" 2>&1 || status=$?
trap - ERR
cat "$work/verdict.txt"
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  { echo "## Review gate for PR #$pr"; cat "$work/verdict.txt"; } >> "$GITHUB_STEP_SUMMARY"
fi
state=failure
[ "$status" -eq 0 ] && state=success
finish "$state" "$(head -1 "$work/verdict.txt" | cut -c1-120)" "$(head -c 60000 "$work/verdict.txt")"
exit "$status"
