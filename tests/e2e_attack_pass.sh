#!/usr/bin/env bash
# The attack pass on a fixture app with a real server: a served app must name
# its routes, a safe app passes, each planted flaw fails the run, an app that
# dies under attack fails it, and AGENT_ATTACK_AUTH reaches past sign-in.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
fail() { echo "e2e_attack_pass: $1"; exit 1; }
port=$((20000 + RANDOM % 20000))
app="$work/app"
mkdir -p "$app"
cd "$app"
git init -q -b main
git config user.email gate@example.invalid
git config user.name gate
bash "$here/scripts/install-agent-env.sh" "$app" > /dev/null
printf '__pycache__/\nflaw.txt\n' > .gitignore
cat > app.py <<PY
import http.server, json, os, socketserver
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def answer(self, status, text):
        data = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def handle_any(self):
        flaw = open("FLAW").read().strip() if os.path.exists("FLAW") else ""
        while os.path.exists("FROZEN"):
            __import__("time").sleep(1)
        if self.path == "/health":
            return self.answer(200, "ok")
        if self.headers.get("Authorization") != "Bearer t0ken-for-tests" and flaw != "no-auth":
            return self.answer(401, '{"error": "sign in"}')
        size = int(self.headers.get("Content-Length") or 0)
        if size > 1000000 and flaw == "dies":
            os._exit(1)
        if size > 1000000 and flaw == "freeze":
            open("FROZEN", "w").close()
        body = self.rfile.read(size) if size <= 1000000 else b""
        if size > 1000000:
            return self.answer(413, '{"error": "too big"}')
        if body:
            try:
                json.loads(body)
            except ValueError:
                if flaw == "crash":
                    return self.answer(500, "Traceback (most recent call last):")
                return self.answer(400, '{"error": "bad json"}')
        return self.answer(200, '{"ok": true}')
    do_GET = do_POST = handle_any
socketserver.ThreadingTCPServer.allow_reuse_address = True
socketserver.ThreadingTCPServer(("127.0.0.1", $port), Handler).serve_forever()
PY
printf 'start: python3 app.py\nready: curl -fsS --max-time 2 http://127.0.0.1:%s/health\nready-timeout: 20\n' "$port" > .agent/app
git add -A
git commit -qm kit
git switch -q -c inv-9
mkdir -p .agent/acceptance
printf 'health: curl -fsS http://127.0.0.1:%s/health | grep -q ok\n' "$port" > "$(bash scripts/agent/acceptance-path.sh)"
git add -A
git commit -qm "inv-9: health"
code=0
bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 || code=$?
if [ "$code" = 0 ] || ! grep -q "needs url and routes" "$work/run.txt"; then cat "$work/run.txt"; fail "a served app without routes passed"; fi
echo "ok   a served app must name its url and the routes in scope"
printf 'url: http://127.0.0.1:%s\nroutes: printf "GET /health public\\nGET /orders/:id\\nPOST /cart\\n"\n' "$port" >> .agent/app
git commit -qam "inv-9: routes in scope"
bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 || { cat "$work/run.txt"; fail "a safe app failed the attack pass"; }
grep -q "ok attack" "$work/run.txt" || { cat "$work/run.txt"; fail "the attack pass did not run"; }
grep -q "POST /cart no credentials: 401" .agent/evidence/proof/attack.log || fail "the attack log does not show the refused call"
echo "ok   a safe app passes and the attack log shows each probe"
AGENT_ATTACK_AUTH="Authorization: Bearer t0ken-for-tests" bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 \
  || { cat "$work/run.txt"; fail "a safe app failed the signed-in attack pass"; }
grep -q "POST /cart malformed json: 400" .agent/evidence/proof/attack.log || fail "the signed-in probes did not reach the handler"
if grep -q "t0ken-for-tests" .agent/evidence/proof/attack.log; then fail "the credential reached the log"; fi
echo "ok   AGENT_ATTACK_AUTH reaches past sign-in, and the credential stays out of the log"
for flaw in no-auth crash dies; do
  printf '%s\n' "$flaw" > FLAW
  git add -f FLAW
  git commit -qm "inv-9: plant $flaw"
  code=0
  AGENT_ATTACK_AUTH="Authorization: Bearer t0ken-for-tests" bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 || code=$?
  [ "$code" != 0 ] || { cat "$work/run.txt"; fail "the planted flaw $flaw passed"; }
  case "$flaw" in
    no-auth) want="answers without auth" where=.agent/evidence/proof/attack.log ;;
    crash) want="server error 500" where=.agent/evidence/proof/attack.log ;;
    dies) want="stopped answering" where="$work/run.txt" ;;
  esac
  grep -q "$want" "$where" || { cat "$work/run.txt" "$where"; fail "the planted flaw $flaw failed for the wrong reason"; }
  git rm -q FLAW
  git commit -qm "inv-9: remove $flaw"
done
echo "ok   a route that answers without auth, a crash on bad input and an app that dies under attack each fail the run"
sed -i '/^ready/d' .agent/app
printf 'health: sleep 1 && curl -fsS http://127.0.0.1:%s/health | grep -q ok\n' "$port" > "$(bash scripts/agent/acceptance-path.sh)"
printf 'freeze\n' > FLAW
git add -f FLAW
git commit -qam "inv-9: an app with no ready check that freezes under attack"
code=0
AGENT_ATTACK_AUTH="Authorization: Bearer t0ken-for-tests" bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 || code=$?
if [ "$code" = 0 ] || ! grep -q "stopped answering" "$work/run.txt"; then cat "$work/run.txt"; fail "an app that froze but stayed up passed"; fi
git rm -q FLAW
git commit -qm "inv-9: remove freeze"
echo "ok   with no ready check, the app must still answer at its url after the attack"
# shellcheck disable=SC2016
printf 'setup: printf "%%s" "${AGENT_ATTACK_AUTH:-unset}" > %s/seen-setup\n' "$work" >> .agent/app
sed -i "s|^routes: |routes: printf '%s' \"\${AGENT_ATTACK_AUTH:-unset}\" > $work/seen-routes; |" .agent/app
# shellcheck disable=SC2016
printf 'ready: printf "%%s" "${AGENT_ATTACK_AUTH:-unset}" > %s/seen-ready; curl -fsS --max-time 2 http://127.0.0.1:%s/health\n' "$work" "$port" >> .agent/app
# shellcheck disable=SC2016
printf 'sees-auth: sleep 1 && printf "%%s" "${AGENT_ATTACK_AUTH:-unset}" | tee %s/seen-scenario | grep -qx unset\n' "$work" >> "$(bash scripts/agent/acceptance-path.sh)"
git commit -qam "inv-9: steps that print the attack credential"
AGENT_ATTACK_AUTH="Authorization: Bearer t0ken-for-tests" bash scripts/agent/verify-app.sh > "$work/run.txt" 2>&1 || { cat "$work/run.txt"; fail "the credential check run failed"; }
for step in setup routes scenario ready; do
  [ "$(cat "$work/seen-$step")" = unset ] || fail "the $step step saw AGENT_ATTACK_AUTH"
done
grep -q "POST /cart signed in: 200" .agent/evidence/proof/attack.log || fail "the attack pass itself lost the credential"
echo "ok   only the attack pass inherits AGENT_ATTACK_AUTH, not setup, the ready check, the routes command or a scenario"
echo "e2e_attack_pass: all scenarios passed"
