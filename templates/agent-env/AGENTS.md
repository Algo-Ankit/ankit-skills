# AGENTS.md

Keep this file under 40 lines. Anything a tool can check lives in a check, not here.
Claude Code reads it through CLAUDE.md, Gemini through GEMINI.md, Copilot through .github/copilot-instructions.md. Codex and Cursor read it directly.

## Commands
- All checks, quiet: `bash scripts/agent/agent-check.sh`
- Run the app: <fill in>
- One test: <fill in>

## How to work
- New project or vague idea: the shape-idea skill. Each ticket: the ship-ticket skill.
- Find before you read: code graph (Graphify) or `rg -l`, then read only the lines you need.
- One ticket, one branch, one draft PR, title starts with the ticket ID. Nothing merges without the human.
- Fix each mistake at the strongest layer: design that makes it impossible, then types, lint and tests, then this file.
- When I correct you, run the correction-to-check skill: the fix is a check, not a line here.
- No new comments. Fix the cause or add a check.
- Start with the agent-loop skill; it names the one skill each step needs.
- Delegate wide reads (logs, big files, many search hits) to a subagent that returns a summary.

## Map
- Tenant key, money unit, sensitive writes: .agent/project.md
- Tickets: .claude/TICKETS.md
- Review checklists: .agent/checklists/
- Features and how to prove them: .agent/feature-map.md
- Banned patterns: .agent/banned-patterns.tsv
- Architecture rules: <3 to 5 lines, or a link>
