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
threat-model: python3 scripts/agent/threat_model.py check
auth-matrix: python3 scripts/agent/auth_matrix.py run --
EOF
printf '{"api": false, "roles": []}\n' > .agent/security-profile.json
sed -i.bak 's/^- Tenant key: .*/- Tenant key: none/' .agent/project.md && rm .agent/project.md.bak
mkdir -p src tests
printf '__pycache__/\n' > .gitignore
printf 'def total(price, qty):\n    return price * qty\n' > src/cart.py
printf 'import sys\nimport unittest\nsys.path.insert(0, "src")\nimport cart\n\n\nclass CartTests(unittest.TestCase):\n    def test_total(self):\n        self.assertEqual(cart.total(5, 2), 10)\n' > tests/test_cart.py
git add -A
git commit -qm "kit and app"
git switch -q -c inv-1-cart-price
mkdir -p .agent/threats
printf '{"ticket": "INV-1", "summary": "cart total", "assets": ["order totals"], "actors": ["shopper"], "surfaces": ["src/cart.py", "tests/test_cart.py"], "threats": [{"id": "T1", "kind": "tampering", "who": "shopper", "what": "sends a negative price", "mitigation": "total refuses it", "test": "tests/test_cart.py::test_total"}]}\n' > .agent/threats/inv-1-cart-price.json
git add -A && git commit -qm "inv-1: threat model"

export AGENT_BASE=main
AGENT_FINDINGS="$(bash scripts/agent/ledger-path.sh)"
export AGENT_FINDINGS
G="python3 scripts/agent/review_gate.py"
code_change() { printf '%s\n' "$1" >> src/cart.py; git add -A; git commit -qm "$2"; }
checks() { bash scripts/agent/agent-check.sh > "$work/checks.log" 2>&1 || { cat "$work/checks.log"; fail "agent-check red: $1"; }; }
form() { printf '{"reviewer": "%s", "round": %s, "findings": [%s], "reopens": [%s]}\n' "$1" "$2" "${3:-}" "${4:-}" > "$work/form.json"; $G add "$work/form.json" --head "$(git rev-parse HEAD)" > /dev/null; }
verdict() {
  local code=0 paths="$work/paths"
  bash scripts/agent/review-paths.sh main HEAD "$AGENT_FINDINGS" "$paths"
  $G verdict --head "$(git rev-parse HEAD)" --code-head "$(bash scripts/agent/gate-head.sh)" --body "$work/pr.md" \
    --changed "$paths/changed" --fix-changed "$paths/fix-changed" > "$work/verdict.txt" || code=$?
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

branch="$(git branch --show-current)"
cigate() {
  local code=0
  bash scripts/agent/ci-gate.sh main "$1" "$branch" "$work/pr.md" "$2" > "$work/verdict.txt" 2>&1 || code=$?
  echo "$code"
}
expect 0 "$(cigate "$(git rev-parse HEAD)" success)" "" "CI gate agrees the reviewed PR is ready"
expect 1 "$(cigate "$(git rev-parse HEAD)" failure)" "the checks job ended failure" "CI gate fails when CI's own checks failed"
cigate "$(git rev-parse HEAD)" success > /dev/null
grep -q "Revert rate, last 90 days" "$work/verdict.txt" || fail "no revert rate line"
echo "ok   CI gate reports the revert rate"
plan="$(git diff --name-only --no-renames main...HEAD | $G plan --head "$(bash scripts/agent/gate-head.sh HEAD "$AGENT_FINDINGS" main)")"
case "$plan" in none:*) echo "ok   the plan ends early when nothing is left to confirm" ;; *) fail "plan: $plan" ;; esac

git switch -q main
printf 'notes\n' > NOTES.md
git add NOTES.md
git commit -qm "main moves on"
git switch -q "$branch"
expect 1 "$(cigate "$(git rev-parse HEAD)" success)" "behind main" "a branch behind main is re-checked before merge"
git merge -q --no-edit main
expect 0 "$(cigate "$(git rev-parse HEAD)" success)" "" "updating the branch from main keeps clean reviews"

reviewed="$(git rev-parse HEAD)"
python3 - "$AGENT_FINDINGS" <<'PY'
import json, sys
path = sys.argv[1]
data = json.load(open(path))
data["findings"] = [f for f in data["findings"] if f["id"] != "Q1-1"]
json.dump(data, open(path, "w"))
PY
git commit -qam "hide the Critical"
expect 1 "$(cigate "$(git rev-parse HEAD)" success)" "Q1-1 was removed from the ledger" "CI gate refuses a ledger that drops a finding"
git reset -q --hard "$reviewed"

printf '{}\n' > .agent/findings/someone-else.json
printf 'X = 1\n' > .agent/findings/notes.py
git add .agent/findings
git commit -qm "touch other ledgers"
expect 1 "$(cigate "$(git rev-parse HEAD)" success)" "may change only its own ledger" "CI gate refuses changes to other ledgers or files beside them"
git reset -q --hard "$reviewed"

mkdir -p .github/workflows
printf 'name: fake\non: push\njobs: {}\n' > .github/workflows/fake.yml
git add .github
git commit -qm "add a workflow"
expect 1 "$(cigate "$(git rev-parse HEAD)" success)" "agent branches may not change CI" "CI gate refuses a PR that edits CI"
git reset -q --hard "$reviewed"


code=0
bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" other-branch "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
expect 1 "$code" "no review ledger" "CI gate refuses a PR with no review ledger"

code=0
AGENT_GATE_PR_BASE=release AGENT_GATE_DEFAULT_BRANCH=main bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" "$branch" "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
expect 1 "$code" "only passes PRs into main" "CI gate refuses a PR into a side branch"
code=0
AGENT_GATE_FORCE_PUSHES=1 bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" "$branch" "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
expect 1 "$code" "force-pushed" "CI gate refuses a force-pushed branch"

git rm -q "$AGENT_FINDINGS"
git commit -qm "drop the ledger"
code=0
AGENT_GATE_SKIP_NO_LEDGER=true bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" "$branch" "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
expect 1 "$code" "no review ledger" "the human-PR skip never covers a branch that deleted its ledger"
git reset -q --hard "$reviewed"

git switch -q main
printf 'def total(price, qty):\n    return price * qty * 2\n' > src/cart.py
git commit -qam "main edits the same line"
git switch -q "$branch"
git merge -q main > /dev/null 2>&1 || true
git checkout -q --theirs src/cart.py
git add -A
git commit -qm "resolve by taking main"
expect 1 "$(cigate "$(git rev-parse HEAD)" success)" "not HEAD" "a conflict resolved by throwing away the reviewed fix makes reviews stale"
git reset -q --hard "$reviewed"
git switch -q main
git reset -q --hard HEAD~1
git switch -q "$branch"

cp "$AGENT_FINDINGS" .agent/findings/copy.txt
ln -sf copy.txt "$AGENT_FINDINGS"
git add -A .agent/findings
git commit -qm "ledger becomes a symlink"
expect 1 "$(cigate "$(git rev-parse HEAD)" success)" "is a symlink" "CI gate refuses a ledger that is a symlink"
git reset -q --hard "$reviewed"

git switch -q main
printf 'more notes\n' >> NOTES.md
git commit -qam "main moves again"
git switch -q "$branch"
git merge -q --no-commit main > /dev/null 2>&1
printf 'HIDDEN = 1\n' >> src/cart.py
git add -A
git commit -qm "merge main, with a hidden edit"
expect 1 "$(cigate "$(git rev-parse HEAD)" success)" "not HEAD" "a code edit hidden in a merge makes reviews stale"
git reset -q --hard "$reviewed"

git switch -q -c side main
printf 'EVIL = 1\n' > src/evil.py
git add src/evil.py
git commit -qm "side branch code"
git switch -q "$branch"
git merge -q --no-edit side > /dev/null 2>&1
expect 1 "$(cigate "$(git rev-parse HEAD)" success)" "not HEAD" "a clean merge of a side branch makes reviews stale"
git reset -q --hard "$reviewed"
git branch -q -D side

mkdir -p .github/workflows
printf 'name: fake\non: push\njobs: {}\n' > .github/workflows/fake.yml
git rm -q "$AGENT_FINDINGS"
git add -A
git commit -qm "drop ledger and edit CI"
code=0
AGENT_GATE_SKIP_NO_LEDGER=true bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" renamed-branch "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
expect 1 "$code" "agent branches may not change CI" "the human-PR skip still runs every other check"
git reset -q --hard "$reviewed"

code=0
AGENT_GATE_OTHER_PRS=1 bash scripts/agent/ci-gate.sh main "$(git rev-parse HEAD)" "$branch" "$work/pr.md" success > "$work/verdict.txt" 2>&1 || code=$?
expect 1 "$code" "another open PR" "CI gate refuses a head shared with another open PR"

code_change "DISCOUNT = 0" "inv-1: unreviewed change"
checks "late change"
expect 1 "$(verdict)" "not HEAD" "code added after the last review blocks"

printf 'X = 1\n' > src/other.py
git add src/other.py
git commit -qm "fix round grows past its findings"
checks "widened fix"
form combined 3
git add "$AGENT_FINDINGS"
git commit -qm "record the lone checker"
code="$(cigate "$(git rev-parse HEAD)" success)"
[ "$code" != 0 ] || fail "a lone checker on a widened fix passed"
grep -q "changed scope or a guardrail" "$work/verdict.txt" || { cat "$work/verdict.txt"; fail "widened fix not named"; }
echo "ok   a fix that grows past its findings needs two fresh reviewers, not one checker"

form quality 3 "$(printf '%s' "$critical" | sed 's/Total trusts a client price/Discount is never applied/')"
form security 3
expect 2 "$(verdict)" "all 3 rounds used" "an open Critical after 3 rounds is blocked for the human"

printf 'lint\ntypes\nmutation-tests\n' > "$work/base-required"
code=0
$G verdict --head "$(git rev-parse HEAD)" --code-head "$(bash scripts/agent/gate-head.sh)" --body "$work/pr.md" \
  --required "$work/base-required" > "$work/verdict.txt" || code=$?
[ "$code" -ne 0 ] || fail "base required list ignored: exit 0"
grep -q "required check missing from .agent/checks: mutation-tests" "$work/verdict.txt" || { cat "$work/verdict.txt"; fail "base required list ignored"; }
echo "ok   CI's base-branch required list wins over the PR's"
rr="$work/revert-repo"
git init -q -b main "$rr"
(
  cd "$rr"
  git config user.email gate@example.invalid
  git config user.name gate
  mkdir -p .agent/findings
  for n in 1 2; do printf '{}\n' > ".agent/findings/pr-$n.json"; git add -A; git commit -qm "PR $n"; done
  git revert --no-edit HEAD > /dev/null
  git revert --no-edit HEAD > /dev/null
  git commit -q --amend -m 'Reapply "PR 2"'
  printf 'x\n' > human.txt; git add -A; git commit -qm "human PR"
  git revert --no-edit HEAD > /dev/null
)
got="$(cd "$rr" && bash "$app/scripts/agent/revert-rate.sh" main 90)"
[ "$got" = "Revert rate, last 90 days on the base: 1 reverts for 2 merged PRs with a ledger." ] || fail "revert rate: $got"
echo "ok   the revert rate counts only reverts of ledger PRs, and not reverts or reapplies as merges"
(cd "$rr" && git reset -q --hard HEAD~2 && git commit -q --amend -m 'Revert "Revert "PR 2""')
got="$(cd "$rr" && bash "$app/scripts/agent/revert-rate.sh" main 90)"
[ "$got" = "Revert rate, last 90 days on the base: 1 reverts for 2 merged PRs with a ledger." ] || fail "re-land counted: $got"
echo "ok   a re-land titled Revert \"Revert ...\" is not a second revert"
echo "e2e_gate: all scenarios passed"
