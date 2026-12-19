#!/usr/bin/env bash
# Ways an agent could try to reach "ready" with one cheap checker where the
# rules want two fresh reviewers. Each must fail in CI, and plan must agree.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
fail() { echo "e2e_gate_attacks: $1"; exit 1; }
G="python3 scripts/agent/review_gate.py"
fresh() {
  app="$(mktemp -d "$work/app.XXXX")"
  cd "$app"
  git init -q -b main
  git config user.email gate@example.invalid
  git config user.name gate
  bash "$here/scripts/install-agent-env.sh" "$app" > /dev/null
  printf 'tests: python3 -m unittest discover -s tests -q\nacceptance: bash scripts/agent/verify-app.sh\n' > .agent/checks
  printf 'tests\nacceptance\n' > .agent/required-checks
  [ -z "${1:-}" ] || printf '%s\n' "$1" >> .agent/sensitive-paths
  mkdir -p src tests
  printf '__pycache__/\n' > .gitignore
  printf 'def total(price, qty):\n    return price * qty\n' > src/cart.py
  printf 'import unittest\n\n\nclass CartTests(unittest.TestCase):\n    def test_total(self):\n        self.assertTrue(True)\n' > tests/test_cart.py
  git add -A
  git commit -qm base
  git switch -q -c inv-2
  mkdir -p .agent/acceptance
  printf 'cart-total: python3 -c "import sys; sys.path.insert(0, %s); import cart; assert cart.total(5, 2) == 10"\n' "'src'" \
    > "$(bash scripts/agent/acceptance-path.sh)"
  AGENT_FINDINGS="$(bash scripts/agent/ledger-path.sh)"
  export AGENT_FINDINGS
  printf '## Evidence\n- unittest: 1 test passes [check: tests]\n- the cart total is right [proof: cart-total]\n' > "$work/pr.md"
}
commit() { git add -A; git commit -qm "$1"; }
form() {
  printf '{"reviewer": "%s", "round": %s, "findings": [%s]}\n' "$1" "$2" "${4:-}" > "$work/form.json"
  $G add "$work/form.json" --head "${3:-$(bash scripts/agent/gate-head.sh HEAD "$AGENT_FINDINGS" main)}" > /dev/null || return 1
  ledger
}
ledger() { git add "$AGENT_FINDINGS"; git commit -qm ledger; }
ci() {
  local code=0
  bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" inv-2 "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
  [ "$code" != 0 ] || { cat "$work/verdict.txt"; fail "$1: CI said ready"; }
  grep -q -- "$2" "$work/verdict.txt" || { cat "$work/verdict.txt"; fail "$1: no line with '$2'"; }
  echo "ok   $1"
}
plan_says() {
  bash scripts/agent/review-paths.sh main HEAD "$AGENT_FINDINGS" "$work/paths"
  $G plan --head "$(bash scripts/agent/gate-head.sh HEAD "$AGENT_FINDINGS" main)" --changed "$work/paths/changed" --fix-changed "$work/paths/fix-changed" | cut -d: -f1
}
first_pass() { printf 'X = 1\n' > src/list.py; commit "first change"; form quality 1; form security 1; }
widen() { printf 'Y = 1\n' > src/other.py; commit "fix round adds new code"; }

low='{"rating": "Low", "file": "src/list.py", "line": 1, "problem": "X needs a clearer value", "evidence": "X = 1 reads as a placeholder in src/list.py", "fix": "src/list.py:1 set X to 2"}'
fresh; printf 'X = 1\n' > src/list.py; commit "first change"; form quality 1 "" "$low"; form security 1
printf 'X = 2\n' > src/list.py; commit "small fix in scope"
[ "$(plan_says)" = "combined" ] || fail "a small fix did not get one checker: $(plan_says)"
form combined 2
code=0
bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" inv-2 "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
[ "$code" = 0 ] || { cat "$work/verdict.txt"; fail "the documented flow, ledger committed after each add, never reached ready"; }
echo "ok   the documented flow converges: ledger committed after each add, one checker on a small fix"

fresh; first_pass; widen
[ "$(plan_says)" = "quality+security" ] || fail "plan offered one checker for a widened fix: $(plan_says)"
echo "ok   plan asks for two reviewers before the widened fix is reviewed"
form combined 2
ci "one combined checker on a widened fix" "changed scope or a guardrail"
[ "$(plan_says)" = "quality+security" ] || fail "plan and CI disagree on a widened fix: $(plan_says)"
echo "ok   plan agrees with CI after a lone checker on a widened fix"
printf 'def total(price, qty):\n    return qty * price\n' > src/cart.py; commit "small in-scope follow-up"
form combined 3
ci "a later lone checker does not erase a widened fix" "changed scope or a guardrail"

fresh; first_pass; widen
form combined 1
ci "a lone checker labelled round 1 still counts as a fix review" "changed scope or a guardrail"
if form combined 1 2> /dev/null; then fail "an earlier round label was accepted again"; fi
form combined 3
if form quality 2 2> /dev/null; then fail "a round lower than one recorded was accepted"; fi
echo "ok   a review cannot go back to an earlier round"

fresh; first_pass; widen
form combined 2; form combined 3
ci "two combined reviews on one head cannot empty the fix range" "changed scope or a guardrail"

fresh; printf 'X = 1\n' > src/list.py; commit "first change"; form quality 1; form security 1 0000000; widen
form combined 2
ci "a review recorded at a fake commit widens the review" "changed scope or a guardrail"

for kind in quality security; do
  fresh; first_pass; widen
  form "$kind" 2; form combined 2
  ci "a lone $kind reviewer plus a checker cannot clear a widened fix" "changed scope or a guardrail"
done

fresh 'src/pay/*'; mkdir -p src/pay; printf 'R = 1\n' > "src/pay/réfund.py"; commit "non-ASCII sensitive file"
form combined 1
ci "a non-ASCII file name still counts as sensitive" "touches sensitive paths"
fresh; printf 'X = 1\n' > src/list.py; commit "first change"; form quality 1; form security 1
printf 'tests: python3 -m unittest discover -s tests -q\n' > .agent/checks; commit "drop the acceptance step"
form combined 2
code=0
bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" inv-2 "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
if [ "$code" = 0 ] || ! grep -q "no proof" "$work/verdict.txt"; then cat "$work/verdict.txt"; fail "CI passed a PR whose checks job never ran the acceptance scenarios"; fi
echo "ok   CI holds a PR whose checks job never ran the acceptance scenarios"

fresh; printf 'X = 1\n' > src/list.py; rm .agent/acceptance/*; commit "no acceptance"; form quality 1; form security 1
code=0
bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" inv-2 "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
if [ "$code" = 0 ] || ! grep -q "no acceptance scenario" "$work/verdict.txt"; then cat "$work/verdict.txt"; fail "CI passed a PR with no acceptance scenario"; fi
echo "ok   CI holds a PR with no acceptance scenario"
echo "e2e_gate_attacks: all scenarios passed"
