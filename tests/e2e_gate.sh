#!/usr/bin/env bash
# Dry run of the review loop on a sample ticket in a fixture repo, with the
# reviewers' forms written by hand. Proves the gate blocks a planted Critical,
# a fix nobody re-reviewed, a missing proof and a stale review, ignores a
# ledger-only commit, blocks after 3 rounds, and says ready only when it should.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
fail() { echo "e2e_gate: $1"; exit 1; }
app="$work/app"
mkdir -p "$app"
cd "$app"
git init -q -b main
git config user.email gate@example.invalid
git config user.name gate
bash "$here/scripts/install-agent-env.sh" "$app" > /dev/null
cat > .agent/checks <<'EOF'
banned-patterns: git ls-files -z -co --exclude-standard | python3 scripts/agent/agent_guard.py banned --stdin
secrets: git ls-files -z -co --exclude-standard | python3 scripts/agent/agent_guard.py banned --stdin
no-new-comments: bash scripts/agent/new-comments.sh --exclude 'scripts/agent/*' --exclude '.claude/*'
size: git ls-files -z -co --exclude-standard | python3 scripts/agent/agent_guard.py size --max-lines 400
lint: python3 -m py_compile src/cart.py
types: python3 -m py_compile src/cart.py
boundaries: python3 -c "import pathlib, sys; sys.exit('tests' in pathlib.Path('src/cart.py').read_text())"
complexity: python3 -m py_compile src/cart.py
dead-code: python3 -m py_compile src/cart.py
deps-audit: python3 -c "import pathlib, sys; sys.exit(pathlib.Path('requirements.txt').exists())"
tests: python3 -m unittest discover -s tests -q
EOF
mkdir -p src tests
printf '__pycache__/\n' > .gitignore
printf 'def total(price, qty):\n    return price * qty\n' > src/cart.py
printf 'import sys\nimport unittest\nsys.path.insert(0, "src")\nimport cart\n\n\nclass CartTests(unittest.TestCase):\n    def test_total(self):\n        self.assertEqual(cart.total(5, 2), 10)\n' > tests/test_cart.py
git add -A
git commit -qm "kit and app"
git switch -q -c inv-1-cart-price

export AGENT_BASE=main
AGENT_FINDINGS="$(bash scripts/agent/ledger-path.sh)"
export AGENT_FINDINGS
G="python3 scripts/agent/review_gate.py"
code_change() { printf '%s\n' "$1" >> src/cart.py; git add -A; git commit -qm "$2"; }
checks() { bash scripts/agent/agent-check.sh > "$work/checks.log" 2>&1 || { cat "$work/checks.log"; fail "agent-check red: $1"; }; }
form() { printf '{"reviewer": "%s", "round": %s, "findings": [%s], "reopens": [%s]}\n' "$1" "$2" "${3:-}" "${4:-}" > "$work/form.json"; $G add "$work/form.json" --head "$(git rev-parse HEAD)" > /dev/null; }
verdict() {
  local code=0
  $G verdict --head "$(git rev-parse HEAD)" --code-head "$(bash scripts/agent/gate-head.sh)" --body "$work/pr.md" > "$work/verdict.txt" || code=$?
  echo "$code"
}
expect() {
  local want="$1" got="$2" text="$3" what="$4"
  [ "$got" = "$want" ] || { cat "$work/verdict.txt"; fail "$what: exit $got, wanted $want"; }
  [ -z "$text" ] || grep -q -- "$text" "$work/verdict.txt" || { cat "$work/verdict.txt"; fail "$what: no line with '$text'"; }
  echo "ok   $what"
}
critical='{"rating": "Critical", "file": "src/cart.py", "line": 1, "problem": "Total trusts a client price", "evidence": "total(-5, 2) returns -10 and charges a negative amount", "fix": "src/cart.py:1 refuse a price below zero with ValueError", "failing_test": "tests/test_cart.py::test_rejects_negative_price"}'

code_change "" "inv-1: total"
checks "round 1"
printf '## Evidence\n- [ ] agent-check green\n' > "$work/pr.md"
form quality 1 "$critical"
form security 1
expect 1 "$(verdict)" "open Critical: Q1-1" "planted Critical blocks"

printf 'def total(price, qty):\n    if price < 0:\n        raise ValueError("price below zero")\n    return price * qty\n' > src/cart.py
printf '\n    def test_rejects_negative_price(self):\n        with self.assertRaises(ValueError):\n            cart.total(-5, 2)\n' >> tests/test_cart.py
git add -A
git commit -qm "inv-1: refuse negative price"
checks "fix"
$G resolve Q1-1 fixed --check tests/test_cart.py::test_rejects_negative_price --mechanism test
expect 1 "$(verdict)" "Q1-1 was closed: a fresh quality review must confirm it" "a fix nobody re-reviewed blocks"

form quality 2
expect 1 "$(verdict)" "the security review saw" "a reviewer kind that missed the fix commit blocks"
form security 2
expect 1 "$(verdict)" "no proof" "missing proof blocks"

printf '## Evidence\n- python3 -m unittest discover -s tests -q: 2 tests pass, including test_rejects_negative_price\n' > "$work/pr.md"
expect 0 "$(verdict)" "" "green, reviewed and proven is ready"

git add "$AGENT_FINDINGS"
git commit -qm "inv-1: record reviews"
checks "ledger commit"
expect 0 "$(verdict)" "" "a ledger-only commit does not make reviews stale"

code_change "DISCOUNT = 0" "inv-1: unreviewed change"
checks "late change"
expect 1 "$(verdict)" "not HEAD" "code added after the last review blocks"

form quality 3 "$(printf '%s' "$critical" | sed 's/Total trusts a client price/Discount is never applied/')"
form security 3
expect 2 "$(verdict)" "all 3 rounds used" "an open Critical after 3 rounds is blocked for the human"

printf 'lint\ntypes\nmutation-tests\n' > "$work/base-required"
$G verdict --head "$(git rev-parse HEAD)" --code-head "$(bash scripts/agent/gate-head.sh)" --body "$work/pr.md" \
  --required "$work/base-required" > "$work/verdict.txt" || true
grep -q "required check missing from .agent/checks: mutation-tests" "$work/verdict.txt" || { cat "$work/verdict.txt"; fail "base required list ignored"; }
echo "ok   CI's base-branch required list wins over the PR's"
echo "e2e_gate: all scenarios passed"
