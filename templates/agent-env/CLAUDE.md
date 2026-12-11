# CLAUDE.md

Keep this file under 40 lines. Anything a tool can check lives in a check, not here.

## Commands
- All checks, quiet: `bash scripts/agent/agent-check.sh`
- Run the app: <fill in>
- One test: <fill in>

## How to work
- Find before you read: code graph (Graphify) or `rg -l`, then read only the lines you need.
- One task, one small PR. Done means agent-check is green and the feature-map proof passes.
- When I correct you, run the correction-to-check skill: the fix is a check, not a line here.
- No comments that explain workarounds. Fix the cause or add a check.
- Overnight work starts from HANDOFF.md and follows the overnight-run skill.
- Delegate wide reads (logs, big files, many search hits) to a subagent that returns a summary.

## Map
- Features and how to prove them: .agent/feature-map.md
- Banned patterns: .agent/banned-patterns.tsv
- Architecture rules: <3 to 5 lines, or a link>
