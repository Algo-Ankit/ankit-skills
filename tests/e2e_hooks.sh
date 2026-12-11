#!/usr/bin/env bash
# End to end test of the Claude Code hooks in an installed kit: the edit hook
# blocks a banned pattern and lets clean files through, the stop gate blocks
# red checks once and stays out of the way otherwise; the comment check holds
# under unusual git diff settings.
set -euo pipefail
kit="$(cd "$(dirname "$0")/.." && pwd)"
t="$(mktemp -d)"
trap 'rm -rf -- "${t:?}"' EXIT
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
fail() { echo "e2e hooks: $*" >&2; exit 1; }
git init -q -b main "$t/repo"
cd "$t/repo"
bash "$kit/scripts/install-agent-env.sh" "$t/repo" >/dev/null
git add -A && git commit -qm kit
export CLAUDE_PROJECT_DIR="$t/repo"
edit() { printf '{"tool_input":{"file_path":"%s"}}' "$1" | bash .claude/hooks/check-edited-file.sh >/dev/null 2>&1; }
stop() { printf '{"stop_hook_active":%s}' "$1" | bash .claude/hooks/stop-gate.sh >/dev/null 2>&1; }
code() { "$@" && echo 0 || echo $?; }

mkdir -p "src/a b"
printf 'console.log(1)\n' > "src/a b/x.ts"
[ "$(code edit "$t/repo/src/a b/x.ts")" = 2 ] || fail "edit hook missed a banned pattern in a path with a space"
printf 'export const x = 1\n' > src/ok.ts
[ "$(code edit "$t/repo/src/ok.ts")" = 0 ] || fail "edit hook blocked a clean file"
[ "$(code edit "$t/repo/missing.ts")" = 0 ] || fail "edit hook failed on a missing file"
[ "$(printf 'not json' | bash .claude/hooks/check-edited-file.sh >/dev/null 2>&1 && echo 0 || echo $?)" = 0 ] || fail "edit hook failed on bad input"

printf 'red: false\n' > .agent/checks
[ "$(code stop false)" = 0 ] || fail "stop gate ran without AGENT_STOP_GATE"
export AGENT_STOP_GATE=1 AGENT_BASE=main
[ "$(code stop false)" = 2 ] || fail "stop gate let red checks through"
[ "$(code stop true)" = 0 ] || fail "stop gate looped on a second stop"
printf 'green: true\n' > "$t/frozen"
[ "$(AGENT_CHECKS_FILE="$t/frozen" code stop false)" = 0 ] || fail "stop gate ignored the frozen checks file"
git add -A && git commit -qm wip && git branch -q -f base
printf 'green: true\n' > .agent/checks
[ "$(code stop false)" = 0 ] || fail "stop gate blocked green checks"
git reset -q --hard
[ "$(AGENT_BASE=HEAD code stop false)" = 0 ] || fail "stop gate ran with no changes"
# The comment check sees a new hack comment whatever the user's diff settings.
gc="$t/gitconfig"; printf '[diff]\n\tmnemonicPrefix = true\n\tnoprefix = true\n\texternal = true\n' > "$gc"
printf 'x = 1\n# workaround hack\n' > hack.py
[ "$(GIT_CONFIG_GLOBAL="$gc" AGENT_BASE=HEAD code bash scripts/agent/new-comments.sh)" != 0 ] || fail "comment check missed a hack under unusual diff settings"
git add hack.py
[ "$(GIT_CONFIG_GLOBAL="$gc" AGENT_BASE=HEAD code bash scripts/agent/new-comments.sh)" != 0 ] || fail "comment check missed a staged hack under unusual diff settings"
rm -f hack.py; git reset -q --hard
echo "e2e hooks: all cases passed"
