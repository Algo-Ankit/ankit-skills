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
printf 'start: python3 app.py\nready: curl -fsS http://127.0.0.1:%s/\nready-timeout: 20\n' "$port" > .agent/app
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
assert [(s["name"], s["exit"]) for s in doc["scenarios"]] == [("cart-total", 0)], doc
PY
grep -q "total=10" .agent/evidence/proof/cart-total.log || fail "the log does not show the real app's answer"
if grep -q ghp_ .agent/evidence/proof/cart-total.log; then fail "a token reached the log"; fi
echo "ok   a scenario runs against the real app on the exact commit and its log is redacted"
if curl -fsS "http://127.0.0.1:$port/" > /dev/null 2>&1; then fail "the app is still running"; fi
[ "$(git worktree list | wc -l)" = 1 ] || fail "a checkout was left behind"
echo "ok   the app is stopped and no checkout is left behind"
printf 'cart-total: curl -fsS http://127.0.0.1:%s/ | grep total=11\n' "$port" > "$acc"
bash scripts/agent/verify-app.sh > "$work/run.txt" || { cat "$work/run.txt"; fail "an uncommitted edit to the scenario was used"; }
echo "ok   only the committed scenario runs, not an uncommitted edit"
git commit -qam "inv-5: scenario expects the wrong total"
code=0
bash scripts/agent/verify-app.sh > "$work/run.txt" || code=$?
[ "$code" != 0 ] || fail "a failed scenario passed"
python3 -c "import json; d = json.load(open('.agent/evidence/proof.json')); assert d['scenarios'][0]['exit'] != 0" || fail "the failure is not in the proof"
echo "ok   a failed scenario fails the check and is recorded as failed"
printf 'start: sleep 30\nready: false\nready-timeout: 2\n' > .agent/app
git commit -qam "inv-5: app that never gets ready"
code=0
bash scripts/agent/verify-app.sh > "$work/run.txt" || code=$?
if [ "$code" = 0 ] || ! grep -q "not ready" "$work/run.txt"; then cat "$work/run.txt"; fail "an app that never got ready passed"; fi
echo "ok   an app that never gets ready fails the check"
echo "e2e_verify_app: all scenarios passed"
