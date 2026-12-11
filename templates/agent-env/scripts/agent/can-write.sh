#!/usr/bin/env bash
# Exits 0 when LOGIN has write, maintain or admin access to the repo.
# Usage: can-write.sh LOGIN   (needs GH_TOKEN and REPO in the env)
set -uo pipefail
perm="$(gh api "repos/$REPO/collaborators/$1/permission" --jq .permission 2>/dev/null)" || exit 1
case "$perm" in admin|maintain|write) exit 0 ;; *) exit 1 ;; esac
