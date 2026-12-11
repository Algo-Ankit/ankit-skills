#!/usr/bin/env bash
# Labels a PR agent-needs-human and explains why, once per PR.
# Usage: needs-human.sh "reason"   (needs GH_TOKEN, REPO and PR in the env)
set -euo pipefail
if gh api "repos/$REPO/issues/$PR/labels" --jq '.[].name' | grep -qx agent-needs-human; then
  exit 0
fi
gh label create agent-needs-human --force --repo "$REPO" >/dev/null
gh api -X POST "repos/$REPO/issues/$PR/labels" -f "labels[]=agent-needs-human" >/dev/null
gh api -X POST "repos/$REPO/issues/$PR/comments" -f body="$1" >/dev/null
