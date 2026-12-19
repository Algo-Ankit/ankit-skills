#!/usr/bin/env bash
# Prints the newest commit that changed anything other than the findings
# ledgers, so a commit that only records reviews does not make them stale.
set -euo pipefail
git log -1 --format=%H -- . ':(exclude).agent/findings'
