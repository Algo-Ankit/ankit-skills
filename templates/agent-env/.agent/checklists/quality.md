# Quality review checklist

You see only the ticket, the diff and this list. Report findings in `findings-form.md`, never edit.
The bar: a principal engineer would approve this without comments.

1. Acceptance criteria: each one is met and has a test that fails without the change.
2. Bugs: wrong condition, missing error path, off-by-one, null or empty input.
3. Concurrency: races on shared state, read-then-write without a transaction or version check.
4. Retries: every write that can be retried is idempotent.
5. Tests: they assert behaviour, not implementation; money math has property tests.
6. Single responsibility: each module, class and function does one job and has one reason to change.
7. Seams: new behaviour is added by a new implementation behind an existing interface, not by another branch in a switch ladder; callers depend on the interface, not the concrete class.
8. Interfaces: small and deep (a simple call hides real work); no option flags that change meaning; no interface with one caller and one implementation made "for later".
9. Layers: route, service, repository not skipped; domain code imports no framework or IO.
10. Types: invalid states cannot be built; no `any`, casts or optional fields standing in for a real type.
11. Failure: errors are typed and handled at one place; nothing swallowed, nothing logged and rethrown twice.
12. Scale: no query or call inside a loop, no unbounded list, no full table read where an index or page fits.
13. Waste: duplicated or dead code, needless abstraction, new comments (fix the cause instead).
14. Legacy: a bad pattern copied from old code instead of cleaned up.
15. Test strength: every line added to `.agent/mutation-accepted` is a mutant that cannot change any output. A real survivor hidden there is a High finding.
