#!/usr/bin/env bash
# Runs every acceptance scenario of the branch against the real app, on one
# exact commit, in a clean checkout of it, and writes the proof the review
# gate checks: .agent/evidence/proof.json and one redacted log per scenario.
# The checker runs this itself; a builder's own log is not proof.
# .agent/app may name start, ready and ready-timeout. Each scenario gets
# AGENT_SCENARIO_TIMEOUT seconds (default 300).
# usage: verify-app.sh [REV] [ACCEPTANCE_FILE]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(git rev-parse --show-toplevel)"
rev="$(git rev-parse --verify "${1:-HEAD}^{commit}")"
acceptance="${2:-$(bash "$here/acceptance-path.sh")}"
code_head="$(bash "$here/gate-head.sh" "$rev")"
out="$repo/.agent/evidence"
work="$(mktemp -d)"
app_pid=""
cleanup() {
  cd "$repo"
  [ -z "$app_pid" ] || kill -- "-$app_pid" 2> /dev/null || true
  git -C "$repo" worktree remove --force "$work/tree" 2> /dev/null || true
  rm -rf -- "${work:?}"
}
trap cleanup EXIT
git -C "$repo" worktree add -q --detach "$work/tree" "$rev"
cd "$work/tree"
if [ ! -f "$acceptance" ]; then
  echo "verify-app: no $acceptance at ${rev:0:12}, so nothing is proven; the review gate holds any PR without it"
  exit 0
fi
key() { [ ! -f .agent/app ] || sed -n "s/^$1:[[:space:]]*//p" .agent/app | head -1; }
start="$(key start)"
if [ -n "$start" ]; then
  setsid bash -c "$start" > "$work/app.log" 2>&1 &
  app_pid=$!
  ready="$(key ready)"
  limit="$(key ready-timeout)"
  limit="${limit:-60}"
  [[ "$limit" =~ ^[0-9]+$ ]] || limit=60
  waited=0
  until [ -z "$ready" ] || bash -c "$ready" > /dev/null 2>&1; do
    kill -0 "$app_pid" 2> /dev/null || { tail -20 "$work/app.log"; echo "verify-app: the app stopped before it was ready"; exit 1; }
    [ "$waited" -lt "$limit" ] || { tail -20 "$work/app.log"; echo "verify-app: the app was not ready after ${limit}s"; exit 1; }
    sleep 1
    waited=$((waited + 1))
  done
fi
mkdir -p "$work/proof"
limit="${AGENT_SCENARIO_TIMEOUT:-300}"
python3 -I "$here/proof_gate.py" names "$acceptance" > "$work/names" || exit 1
while IFS= read -r name; do
  command="$(python3 -I "$here/proof_gate.py" command "$acceptance" "$name")"
  code=0
  timeout "$limit" bash -c "$command" < /dev/null > "$work/proof/$name.raw" 2>&1 || code=$?
  printf '%s\n' "$code" > "$work/proof/$name.exit"
  echo "$( [ "$code" = 0 ] && echo ok || echo FAIL ) $name (exit $code)"
done < "$work/names"
rm -rf -- "${out:?}/proof"
mkdir -p "$out"
python3 -I "$here/proof_gate.py" write "$acceptance" "$code_head" "$work/proof" "$out"
