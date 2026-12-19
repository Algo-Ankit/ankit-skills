#!/usr/bin/env bash
# verify-app.sh on a fixture repo with a tiny real server: it starts the app,
# runs each acceptance scenario on the exact commit, redacts secrets in the
# logs, stops the app, leaves no checkout behind, and fails on a failed run.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
fail() { echo "e2e_verify_app: $1"; exit 1; }
port=$((20000 + RANDOM % 20000))
app="$work/app"
mkdir -p "$app"
cd "$app"
git init -q -b main
git config user.email gate@example.invalid
git config user.name gate
bash "$here/scripts/install-agent-env.sh" "$app" > /dev/null
printf '__pycache__/\n' > .gitignore
git add -A
git commit -qm kit
out="$(bash scripts/agent/verify-app.sh)" || fail "a branch with no acceptance file failed: $out"
echo "ok   a branch with no acceptance file passes the check and proves nothing"
git switch -q -c inv-5
mkdir -p .agent/acceptance
git rm -q .agent/app
printf 'library-call: python3 -c "print(1)"\n' > "$(bash scripts/agent/acceptance-path.sh)"
git add -A
git commit -qm "inv-5: a library with no app to start"
bash scripts/agent/verify-app.sh > "$work/run.txt" || { cat "$work/run.txt"; fail "a project with no .agent/app could not prove a scenario"; }
echo "ok   a library with no .agent/app runs its scenarios on their own"
# shellcheck disable=SC2016
printf 'proof-dir-hidden: printf "%%s" "${AGENT_PROOF_DIR:-unset}" | grep -qx unset\n' > "$(bash scripts/agent/acceptance-path.sh)"
git commit -qam "inv-5: a scenario must not see where the proof goes"
AGENT_PROOF_DIR="$work/outer" bash scripts/agent/verify-app.sh > "$work/run.txt" || { cat "$work/run.txt"; fail "a scenario could see the proof folder"; }
[ -f "$work/outer/proof.json" ] || fail "AGENT_PROOF_DIR was not used for the proof"
echo "ok   the proof goes to AGENT_PROOF_DIR, and scenarios cannot see it"
cat > app.py <<PY
import http.server, socketserver
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"total=10")
socketserver.TCPServer.allow_reuse_address = True
socketserver.TCPServer(("127.0.0.1", $port), Handler).serve_forever()
PY
printf 'start: python3 app.py\nready: curl -fsS http://127.0.0.1:%s/\nready-timeout: 20\nurl: http://127.0.0.1:%s\nroutes: printf "GET / public\\n"\n' "$port" "$port" > .agent/app
mkdir -p .agent/acceptance
acc="$(bash scripts/agent/acceptance-path.sh)"
printf 'cart-total: curl -fsS http://127.0.0.1:%s/ | grep total=10 && echo "key ghp_abcdefghijklmnopqrstuvwxyz0123"\n' "$port" > "$acc"
git add -A
git commit -qm "inv-5: cart total"
printf 'uncommitted\n' > dirty.txt
bash scripts/agent/verify-app.sh > "$work/run.txt" || { cat "$work/run.txt"; fail "a passing scenario failed"; }
python3 - "$(git rev-parse HEAD)" <<'PY' || fail "proof.json is wrong"
import json, sys
doc = json.load(open(".agent/evidence/proof.json"))
assert doc["head"] == sys.argv[1], doc["head"]
assert [(s["name"], s["exit"]) for s in doc["scenarios"]] == [("cart-total", 0), ("attack", 0)], doc
PY
grep -q "total=10" .agent/evidence/proof/cart-total.log || fail "the log does not show the real app's answer"
if grep -q ghp_ .agent/evidence/proof/cart-total.log; then fail "a token reached the log"; fi
echo "ok   a scenario runs against the real app on the exact commit and its log is redacted"
if curl -fsS "http://127.0.0.1:$port/" > /dev/null 2>&1; then fail "the app is still running"; fi
[ "$(git worktree list | wc -l)" = 1 ] || fail "a checkout was left behind"
echo "ok   the app is stopped and no checkout is left behind"
git checkout -q --detach
GITHUB_HEAD_REF=inv-5 bash scripts/agent/verify-app.sh > "$work/run.txt" || { cat "$work/run.txt"; fail "a detached CI checkout found no branch"; }
grep -q "ok cart-total" "$work/run.txt" || { cat "$work/run.txt"; fail "a detached CI checkout proved nothing"; }
git switch -q inv-5
echo "ok   a detached CI checkout takes the branch from GITHUB_HEAD_REF"
python3 app.py > /dev/null 2>&1 &
squatter=$!
sleep 1
code=0
bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 || code=$?
kill "$squatter"
wait "$squatter" 2> /dev/null || true
if [ "$code" = 0 ] || ! grep -q "already answers" "$work/run.txt"; then cat "$work/run.txt"; fail "a server already answering the ready check was taken as this commit's app"; fi
echo "ok   a server already answering the ready check fails the run"
printf 'cart-total: curl -fsS http://127.0.0.1:%s/ | grep total=11\n' "$port" > "$acc"
bash scripts/agent/verify-app.sh > "$work/run.txt" || { cat "$work/run.txt"; fail "an uncommitted edit to the scenario was used"; }
echo "ok   only the committed scenario runs, not an uncommitted edit"
git commit -qam "inv-5: scenario expects the wrong total"
code=0
bash scripts/agent/verify-app.sh > "$work/run.txt" || code=$?
[ "$code" != 0 ] || fail "a failed scenario passed"
python3 -c "import json; d = json.load(open('.agent/evidence/proof.json')); assert d['scenarios'][0]['exit'] != 0" || fail "the failure is not in the proof"
echo "ok   a failed scenario fails the check and is recorded as failed"
# shellcheck disable=SC2016
printf 'start: echo "boot GH_TOKEN=$GH_TOKEN"; exit 1\nready: false\n' > .agent/app
git commit -qam "inv-5: app that crashes printing its token"
GH_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123 bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 || true
grep -q "stopped before it was ready" "$work/run.txt" || { cat "$work/run.txt"; fail "a crashing app was not reported"; }
if grep -q ghp_ "$work/run.txt"; then fail "a crashing app printed its token into the check log"; fi
echo "ok   a crashing app's log is redacted"
printf 'start: sleep 30\nready: sleep 60\nready-timeout: 2\n' > .agent/app
git commit -qam "inv-5: ready probe that hangs"
code=0
SECONDS=0
bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 || code=$?
if [ "$code" = 0 ] || [ "$SECONDS" -gt 20 ]; then cat "$work/run.txt"; fail "a hanging ready probe was not cut off (took ${SECONDS}s)"; fi
echo "ok   a hanging ready probe fails within the ready timeout"
printf 'start: sleep 1234\n' > .agent/app
printf 'slow: python3 -c "import time; time.sleep(77)"\n' > "$acc"
git commit -qam "inv-5: slow scenario"
bash scripts/agent/verify-app.sh > /dev/null 2>&1 &
run=$!
sleep 3
kill -TERM "$run"
wait "$run" 2> /dev/null || true
sleep 1
if pgrep -f "sleep 1234" > /dev/null || pgrep -f "time.sleep.77" > /dev/null; then fail "a stopped run left the app or the scenario running"; fi
[ "$(git worktree list | wc -l)" = 1 ] || fail "a stopped run left a checkout behind"
echo "ok   stopping a run stops the app and the running scenario"
printf 'setup: sleep 4321\nsetup-timeout: 2\n' > .agent/app
git commit -qam "inv-5: setup that hangs"
code=0
SECONDS=0
bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 || code=$?
if [ "$code" = 0 ] || [ "$SECONDS" -gt 20 ] || pgrep -f "sleep 4321" > /dev/null; then cat "$work/run.txt"; fail "a hanging setup was not cut off (took ${SECONDS}s)"; fi
printf 'setup: sleep 4322\n' > .agent/app
git commit -qam "inv-5: setup to stop"
bash scripts/agent/verify-app.sh > /dev/null 2>&1 &
run=$!
sleep 3
kill -TERM "$run"
sleep 2
if kill -0 "$run" 2> /dev/null || pgrep -f "sleep 4322" > /dev/null; then fail "stopping a run during setup left it running"; fi
wait "$run" 2> /dev/null || true
echo "ok   a hanging setup fails within its limit, and stopping a run during setup stops it"
printf 'setup: printf ready > built.txt\n' > .agent/app
printf 'uses-setup: grep -q ready built.txt\n' > "$acc"
git commit -qam "inv-5: scenario needs the setup step"
bash scripts/agent/verify-app.sh > "$work/run.txt" || { cat "$work/run.txt"; fail "the setup step did not run in the fresh checkout"; }
echo "ok   setup runs in the fresh checkout before the app and the scenarios"
printf 'start: sleep 30\nready: false\nready-timeout: 2\n' > .agent/app
git commit -qam "inv-5: app that never gets ready"
code=0
bash scripts/agent/verify-app.sh > "$work/run.txt" || code=$?
if [ "$code" = 0 ] || ! grep -q "not ready" "$work/run.txt"; then cat "$work/run.txt"; fail "an app that never got ready passed"; fi
echo "ok   an app that never gets ready fails the check"
echo "e2e_verify_app: all scenarios passed"
