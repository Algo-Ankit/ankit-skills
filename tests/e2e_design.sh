#!/usr/bin/env bash
# The design gates on a real installed repo: a clean change passes, new debt fails with its place,
# and a branch cannot loosen a limit, grow the baseline or drop a boundary rule to get green.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
fail() { echo "e2e_design: $1"; exit 1; }
gate() { bash scripts/agent/design-check.sh "$1" > "$work/out.txt" 2>&1; }
expect_fail() {
  if gate "$1"; then fail "$1 passed but should fail: $2"; fi
  grep -qF -- "$3" "$work/out.txt" || { cat "$work/out.txt"; fail "$1 output lacks: $3"; }
}
fresh() {
  rm -rf "$work/app"
  mkdir -p "$work/app"
  cd "$work/app"
  git init -q -b main
  git config user.email design@example.invalid
  git config user.name design
  bash "$here/scripts/install-agent-env.sh" "$work/app" > /dev/null
  mkdir -p src/domain src/infra
  printf 'def total(price, qty):\n    return price * qty\n' > src/domain/cart.py
  printf 'from src.domain.cart import total\n\nprint(total(1, 2))\n' > src/app.py
  printf 'conn = 1\n' > src/infra/db.py
  printf 'from src.infra.db import conn\n\nprint(conn)\n' > src/infra/use.py
  printf 'src/domain/*\tsrc/infra/*\tDomain code takes infra through an interface.\n' >> .agent/boundaries
  git add -A
  git commit -qm base
  git switch -q -c kit-10
  export AGENT_BASE=main
}

fresh
for check in complexity duplication boundaries dead-code; do
  gate "$check" || { cat "$work/out.txt"; fail "$check failed on a clean repo"; }
done

printf 'def unused_helper():\n    return 1\n' > src/domain/extra.py
expect_fail dead-code "an unused function" "src/domain/extra.py:1: unused_helper is defined but never used"

fresh
printf 'from src.infra.db import conn\n\nprint(conn)\n' > src/domain/leak.py
expect_fail boundaries "a domain file importing infra" "src/domain/leak.py:1: imports src/infra/db.py"

fresh
sed -i.bak 's/^max-complexity: 10$/max-complexity: 30/' .agent/design-limits && rm -f .agent/design-limits.bak
expect_fail complexity "a loosened limit" "max-complexity 10 -> 30 is looser than the base branch"

fresh
printf 'complexity\tsrc/domain/cart.py\ttotal\t40\n' >> .agent/design-baseline
expect_fail complexity "a grown baseline" "baseline grew at complexity src/domain/cart.py total"

fresh
printf '# no rules\n' > .agent/boundaries
expect_fail boundaries "a dropped boundary rule" "boundary rule removed (src/domain/* must not import src/infra/*)"

fresh
git switch -q main
sed -i.bak 's/^max-complexity: 10$/max-complexity: 8/' .agent/design-limits && rm -f .agent/design-limits.bak
git commit -qam "stricter limit on main"
git switch -q -C kit-10
git rm -q .agent/design-limits
expect_fail complexity "a deleted limits file" "max-complexity 8 -> 10 is looser than the base branch"

fresh
body="$(for i in $(seq 1 12); do printf '    if a == %s:\n        return %s\n' "$i" "$i"; done)"
printf 'def ladder(a):\n%s\n    return 0\n\n\nprint(ladder(1))\n' "$body" > src/domain/ladder.py
expect_fail complexity "a 13-branch ladder" "src/domain/ladder.py:1: ladder has complexity 13, limit 10."

fresh
AGENT_BASE=no-such-branch
expect_fail complexity "a missing base branch" "no base branch found"

echo "e2e_design: ok"
