#!/usr/bin/env bash
# Feeds the diff since the base branch to agent_guard.py comments.
# Fails loudly when the base cannot be found, so a missing remote never
# turns into a silent pass. Set AGENT_BASE when the default is wrong.
set -euo pipefail

base=""
# A base you set is used as given: a wrong one fails instead of falling back.
candidates="origin/HEAD origin/main origin/master"
[ -n "${AGENT_BASE:-}" ] && candidates="$AGENT_BASE"
for candidate in $candidates; do
  if [ -n "$candidate" ] && git rev-parse --verify -q "${candidate}^{commit}" >/dev/null; then
    base="$candidate"
    break
  fi
done
if [ -z "$base" ]; then
  echo "new-comments: no base branch found. Set AGENT_BASE (for example origin/main or HEAD~1)." >&2
  exit 1
fi

merge_base="$(git merge-base HEAD "$base")"
# Fixed prefixes and no external diff tool, whatever the user's git config says.
plain=(--no-ext-diff --no-color --no-textconv --src-prefix=a/ --dst-prefix=b/)
{
  git diff "${plain[@]}" -U0 "$merge_base"
  git ls-files --others --exclude-standard -z | while IFS= read -r -d '' file; do
    git diff "${plain[@]}" --no-index -U0 /dev/null "$file" || true
  done
} | python3 scripts/agent/agent_guard.py comments "$@"
