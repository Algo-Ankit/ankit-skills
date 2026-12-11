#!/usr/bin/env bash
# Labels a PR agent-needs-human (once) and always posts the reason.
# Usage: needs-human.sh "reason"   (needs GH_TOKEN, REPO and PR in the env)
set -euo pipefail
if ! gh api "repos/$REPO/issues/$PR/labels?per_page=100" --jq '.[].name' | grep -qx agent-needs-human; then
  gh label create agent-needs-human --force --repo "$REPO" >/dev/null
  gh api -X POST "repos/$REPO/issues/$PR/labels" -f "labels[]=agent-needs-human" >/dev/null
fi
gh api -X POST "repos/$REPO/issues/$PR/comments" -f body="$1" >/dev/null
