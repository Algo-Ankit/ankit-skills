#!/usr/bin/env bash
# End to end test of scripts/agent/agent-local.sh with stand-ins for claude and
# gh: installs the kit into a temp repo, then checks that build opens a PR,
# that out-of-lane work is never pushed, that a reused branch is refused and
# that fix pushes only in-lane commits. Uses no network and no tokens.
set -euo pipefail
kit="$(cd "$(dirname "$0")/.." && pwd)"
t="$(mktemp -d)"
trap 'rm -rf -- "${t:?}"' EXIT
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
fail() { echo "e2e: $*" >&2; exit 1; }

git init -q --bare -b main "$t/origin.git"
git clone -q "$t/origin.git" "$t/repo" 2>/dev/null
cd "$t/repo"
bash "$kit/scripts/install-agent-env.sh" "$t/repo" >/dev/null
printf 'tests: true\n' > .agent/checks
git add -A && git commit -qm kit && git push -q origin main

mkdir -p "$t/bin"
# gh stand-in: logs PR creation, serves a fixed issue and PR 7 on branch agent/old.
cat > "$t/bin/gh" <<'GH'
#!/usr/bin/env bash
case "$1 $2" in
  "repo view") echo main ;;
  "issue view") echo "# Issue #5: add a file" ;;
  "pr create") echo "pr create $*" >> "$E2E_LOG" ;;
  "pr checkout") git fetch -q origin agent/old && git switch -q -C agent/old FETCH_HEAD ;;
  "pr diff") echo "diff" ;;
  *) echo "gh stand-in: unexpected $*" >&2; exit 1 ;;
esac
GH
# claude stand-in: does what E2E_MODE says, the way an agent would.
cat > "$t/bin/claude" <<'CL'
#!/usr/bin/env bash
case "$E2E_MODE" in
  build-ok) git switch -q -c agent/add-file; echo hi > added.txt; git add added.txt; git commit -qm add
            mkdir -p .agent/evidence; printf 'Add a file\nBody text\n' > .agent/evidence/pr.md ;;
  build-ci) git switch -q -c agent/sneaky; echo x >> .github/workflows/agent-pr.yml; git commit -qam ci ;;
  build-skill) git switch -q -c agent/skill; mkdir -p .claude/skills/x; echo x > .claude/skills/x/SKILL.md; git add -A; git commit -qm s ;;
  build-check) git switch -q -c agent/drop; : > .agent/checks; git commit -qam drop ;;
  build-reuse) git switch -q -c agent/old; echo y > y.txt; git add y.txt; git commit -qm y ;;
  build-main) echo z > z.txt; git add z.txt; git commit -qm z ;;
  fix-ok) echo fixed > fix.txt; git add fix.txt; git commit -qm fix ;;
  fix-none) : ;;
  fix-guard) echo '# x' >> scripts/agent/agent_flow.py; git commit -qam guard ;;
esac
CL
chmod +x "$t/bin/gh" "$t/bin/claude"
export PATH="$t/bin:$PATH" E2E_LOG="$t/log"
: > "$E2E_LOG"
local_run() { echo "== $1" >> "$t/why"; E2E_MODE="$1" bash scripts/agent/agent-local.sh "$2" "$3" >/dev/null 2>> "$t/why"; }
reset() { git switch -q --detach origin/main 2>/dev/null || true; git reset -q --hard; }
remote_has() { git ls-remote --exit-code --heads origin "$1" >/dev/null; }

# An existing agent PR branch for fix and reuse cases.
git config push.negotiate false
git switch -q -c agent/old; echo o > o.txt; git add o.txt; git commit -qm old; git push -q origin agent/old; reset
git branch -q -D agent/old

local_run build-ok build 5 || fail "build should succeed"
remote_has agent/add-file || fail "build did not push its branch"
grep -q -- "--draft" "$E2E_LOG" || fail "build did not open a draft PR"
reset
for mode in build-ci build-skill build-check build-reuse build-main; do
  if local_run "$mode" build 5; then fail "$mode should be refused"; fi
  reset
done
for b in agent/sneaky agent/skill agent/drop; do remote_has "$b" && fail "$b was pushed"; done
old="$(git rev-parse origin/agent/old)"
git fetch -q origin; [ "$(git rev-parse origin/agent/old)" = "$old" ] || fail "reuse changed agent/old"

if local_run fix-guard fix 7; then fail "fix touching guards should be refused"; fi
git fetch -q origin; [ "$(git rev-parse origin/agent/old)" = "$old" ] || fail "guard fix was pushed"
reset
if local_run fix-none fix 7; then fail "a fix with no commit should fail"; fi
reset
local_run fix-ok fix 7 || fail "fix should succeed"
git fetch -q origin; [ "$(git rev-parse origin/agent/old)" != "$old" ] || fail "fix was not pushed"
reset
echo dirty >> o.txt 2>/dev/null; echo dirty >> README.md 2>/dev/null || true
git add -A >/dev/null 2>&1 || true
if local_run fix-ok fix 7; then fail "a dirty tree should be refused"; fi
[ -n "${E2E_VERBOSE:-}" ] && cat "$t/why"
echo "e2e local loop: all cases passed"
