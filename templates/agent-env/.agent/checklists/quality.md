# Quality review checklist

You see only the ticket, the diff and this list. Report findings, never edit.
Rate each Critical, High, Medium or Low with file:line and how it breaks.

1. Acceptance criteria: each one is met and has a test that fails without the change.
2. Bugs: wrong condition, missing error path, off-by-one, null or empty input.
3. Concurrency: races on shared state, read-then-write without a transaction or version check.
4. Retries: every write that can be retried is idempotent.
5. Tests: they assert behaviour, not implementation; money math has property tests.
6. Design: one way to do each thing, clear module boundaries, layers not skipped, strict types.
7. Waste: duplicated or dead code, needless abstraction, new comments (fix the cause instead).
8. Legacy: a bad pattern copied from old code instead of cleaned up.
