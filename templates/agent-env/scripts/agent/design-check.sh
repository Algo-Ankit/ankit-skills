#!/usr/bin/env bash
# Runs one design gate on tracked and new files: complexity, duplication, boundaries or dead-code.
# Compares the design files with the merge base, so limits and boundaries only tighten and the
# baseline only shrinks. Fails loudly without a base; set AGENT_BASE when the default is wrong.
set -euo pipefail

check="${1:?usage: design-check.sh complexity|duplication|boundaries|dead-code}"
gate="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/design_gate.py"
base=""
candidates="origin/HEAD origin/main origin/master"
[ -n "${AGENT_BASE:-}" ] && candidates="$AGENT_BASE"
for candidate in $candidates; do
  if git rev-parse --verify -q "${candidate}^{commit}" >/dev/null; then
    base="$candidate"
    break
  fi
done
if [ -z "$base" ]; then
  echo "design-check: no base branch found. Set AGENT_BASE (for example origin/main or HEAD~1)." >&2
  exit 1
fi

merge_base="$(git merge-base HEAD "$base")"
base_dir="$(mktemp -d)"
trap 'rm -rf -- "${base_dir:?}"' EXIT
for name in design-limits design-baseline boundaries; do
  if git cat-file -e "$merge_base:.agent/$name" 2>/dev/null; then
    git show "$merge_base:.agent/$name" > "$base_dir/$name"
  fi
done
git ls-files -z -co --exclude-standard | python3 -B "$gate" "$check" --stdin --base-dir "$base_dir"
