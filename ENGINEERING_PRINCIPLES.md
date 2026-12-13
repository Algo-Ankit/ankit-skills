# Engineering Principles: Check-First, Token-Lean

How I build with agents. Draft 1, from Lauren Tan's layers, pstack's principles and my own stance in AGENTS.md. My own principles go in the last section.

## 1. The codebase is the prompt
Agents copy what they find. Keep entry points clean, delete dead code and old workarounds, and keep one obvious way to do each thing. Clean legacy before you automate on top of it.

## 2. Checks over prose
A rule that a tool can check is a check. Order of strength: impossible by type, lint rule, banned pattern, test, CI step, and prose only when nothing else fits. Error messages say the fix.

## 3. Every correction becomes a check
When I correct an agent twice for the same thing, that is a missing check, not a missing sentence.

## 4. Deterministic first, LLM last
Native APIs, regex, schemas and classical ML before any model call. A model gets a small, schema-validated job.

## 5. Prove it works
Done means checks are green and the real artifact was exercised: a test, a screenshot, a log. I review evidence, not every line.

## 6. Small verifiable units
One task, one branch, one small PR. Each step ends with a check. Subtract before adding.

## 7. Fix root causes
Reproduce, follow the symptom to the mechanism, fix it there. No new comments: a comment is a permission slip for a hack. Fix each mistake at the strongest layer: design that makes it impossible, then types, lint and tests, then written rules, then review.

## 8. Boundaries are strict
Validate external data at the edge, make invalid states hard to represent, make operations idempotent, give parallel writers their own branches.

## 9. Tokens are a budget
Thin AGENTS.md, skills on demand, graph lookups before file reads, quiet tools, cheap models for review and search, hard turn limits, short handoffs.

## 10. A human gate on what ships
Agents open draft PRs. Nothing merges, deploys or sends without me.

## My principles
<!-- Add yours below. For each one, ask: can a tool check this? If yes, it becomes a check. -->
- 
