#!/usr/bin/env bash
# Copies the agent environment kit into a target repository.
# Local copy only: no downloads, never overwrites an existing file.
# Usage: ./scripts/install-agent-env.sh /path/to/target-repo
set -euo pipefail

if [ "$#" -ne 1 ] || [ ! -d "$1" ]; then
  echo "usage: $0 /path/to/target-repo" >&2
  exit 2
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$REPO_ROOT/templates/agent-env"
TARGET="$(cd "$1" && pwd)"
SKILLS="agent-loop agent-env-setup ship-ticket write-intent overnight-run prove-it evidence-review address-feedback shape-idea correction-to-check night-handoff loop-retro"

copied=0
skipped=0
copy_one() {
  local from="$1" to="$2"
  if [ -e "$to" ]; then
    echo "skip  ${to#"$TARGET"/} (exists, merge by hand)"
    skipped=$((skipped + 1))
  else
    mkdir -p "$(dirname "$to")"
    cp "$from" "$to"
    echo "add   ${to#"$TARGET"/}"
    copied=$((copied + 1))
  fi
}

while IFS= read -r -d '' file; do
  copy_one "$file" "$TARGET/${file#"$SRC"/}"
done < <(find "$SRC" -type f -not -path '*/__pycache__/*' -not -name '*.pyc' -print0)

for skill in $SKILLS; do
  copy_one "$REPO_ROOT/skills/$skill/SKILL.md" "$TARGET/.claude/skills/$skill/SKILL.md"
done

chmod +x "$TARGET/scripts/agent/"*.sh "$TARGET/.claude/hooks/"*.sh 2>/dev/null || true
echo ""
echo "Done: $copied added, $skipped skipped. Next: open Claude Code in the target repo and run the agent-env-setup skill."
