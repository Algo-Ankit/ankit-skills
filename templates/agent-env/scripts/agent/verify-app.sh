#!/usr/bin/env bash
# Runs every acceptance scenario of the branch against the real app, on one
# exact commit, in a clean checkout of it, and writes the proof the review
# gate checks: proof.json and one redacted log per scenario, in
# AGENT_PROOF_DIR (default .agent/evidence). The checker runs this itself; a
# builder's own log is not proof. .agent/app may name setup (install and
# configure the fresh checkout), start, ready and ready-timeout. Each scenario
# gets AGENT_SCENARIO_TIMEOUT seconds (default 300) and at most 64 MB of output.
# usage: verify-app.sh [REV] [ACCEPTANCE_FILE]
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(git rev-parse --show-toplevel)"
rev="$(git rev-parse --verify "${1:-HEAD}^{commit}")"
acceptance="${2:-$(bash "$here/acceptance-path.sh")}"
code_head="$(bash "$here/gate-head.sh" "$rev")"
out="${AGENT_PROOF_DIR:-$repo/.agent/evidence}"
work="$(mktemp -d)"
app_pid="" scenario_pid=""
stop_group() {
  [ -n "$1" ] || return 0
  kill -TERM -- "-$1" 2> /dev/null || return 0
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    kill -0 -- "-$1" 2> /dev/null || return 0
    sleep 1
  done
  kill -KILL -- "-$1" 2> /dev/null || true
}
cleanup() {
  cd "$repo"
  stop_group "$scenario_pid"
  stop_group "$app_pid"
  git -C "$repo" worktree remove --force "$work/tree" 2> /dev/null || true
  rm -rf -- "${work:?}"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
redacted_tail() { tail -20 "$1" | python3 -I "$here/proof_gate.py" redact; }
git -C "$repo" worktree add -q --detach "$work/tree" "$rev"
cd "$work/tree"
if [ ! -f "$acceptance" ]; then
  echo "verify-app: no $acceptance at ${rev:0:12}, so nothing is proven; the review gate holds any PR without it"
  exit 0
fi
key() { [ ! -f .agent/app ] || sed -n "s/^$1:[[:space:]]*//p" .agent/app | head -1; }
probe() { timeout 5 bash -c "$1" > /dev/null 2>&1; }
setup="$(key setup)"
if [ -n "$setup" ] && ! bash -c "$setup" > "$work/setup.log" 2>&1; then
  redacted_tail "$work/setup.log"
  echo "verify-app: setup failed in the fresh checkout"
  exit 1
fi
start="$(key start)"
ready="$(key ready)"
if [ -n "$start" ]; then
  if [ -n "$ready" ] && probe "$ready"; then
    echo "verify-app: something already answers the ready check before the app starts; stop it so the proof is of this commit"
    exit 1
  fi
  setsid bash -c "$start" > "$work/app.log" 2>&1 &
  app_pid=$!
  limit="$(key ready-timeout)"
  [[ "$limit" =~ ^[0-9]+$ ]] || limit=60
  SECONDS=0
  until [ -z "$ready" ] || probe "$ready"; do
    kill -0 "$app_pid" 2> /dev/null || { redacted_tail "$work/app.log"; echo "verify-app: the app stopped before it was ready"; exit 1; }
    [ "$SECONDS" -lt "$limit" ] || { redacted_tail "$work/app.log"; echo "verify-app: the app was not ready after ${limit}s"; exit 1; }
    sleep 1
  done
  kill -0 "$app_pid" 2> /dev/null || { redacted_tail "$work/app.log"; echo "verify-app: the app this run started is not the one answering"; exit 1; }
fi
mkdir -p "$work/proof"
limit="${AGENT_SCENARIO_TIMEOUT:-300}"
python3 -I "$here/proof_gate.py" names "$acceptance" > "$work/names" || exit 1
while IFS= read -r name; do
  command="$(python3 -I "$here/proof_gate.py" command "$acceptance" "$name")"
  code=0
  (ulimit -f 65536; exec timeout "$limit" bash -c "$command") < /dev/null > "$work/proof/$name.raw" 2>&1 &
  scenario_pid=$!
  wait "$scenario_pid" || code=$?
  scenario_pid=""
  printf '%s\n' "$code" > "$work/proof/$name.exit"
  echo "$( [ "$code" = 0 ] && echo ok || echo FAIL ) $name (exit $code)"
done < "$work/names"
if [ -n "$start" ] && ! kill -0 "$app_pid" 2> /dev/null; then
  redacted_tail "$work/app.log"
  echo "verify-app: the app stopped while the scenarios ran, so they did not test it"
  exit 1
fi
rm -rf -- "${out:?}/proof"
mkdir -p "$out"
python3 -I "$here/proof_gate.py" write "$acceptance" "$code_head" "$work/proof" "$out"
