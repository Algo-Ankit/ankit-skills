# Design rubric

The quality reviewer applies this after `quality.md`. The design gates already block size, complexity,
duplication, broken import rules, cycles and dead code; do not report those again.
Judge only code this PR adds or makes worse. Each finding sets `"rule": "D<n>"`, and its `evidence` must cite
`<file>:<line>` for the code it judges: `review_gate.py add` refuses a rubric finding without one.

| Rule | Ask | Evidence that counts |
| --- | --- | --- |
| D1 Single responsibility | Does one unit change for two unrelated reasons (parsing and storing, pricing and display)? | The two reasons, each with its file:line. |
| D2 Open for extension | Does a new variant edit a switch or if-ladder on a kind, status or type name, where a map or interface would take a new entry instead? | The ladder's file:line and the case this PR added. |
| D3 Substitutable | Does an implementation or override throw, ignore an input or return less than its interface promises? | The interface line and the override line. |
| D4 Small interfaces | Do callers take a wide object or interface and use one or two members, or pass a flag that changes what a call means? | The parameter or flag and each caller line. |
| D5 Depend on abstractions | Does domain or service code build its own database, HTTP, clock, random or env access instead of receiving it? | The construction or import line. |
| D6 Deep, not shallow | Is there a pass-through layer that adds nothing, or an interface with one implementation and one caller made "for later"? | The wrapper and the one line it forwards to. |
| D7 Illegal states | Can a value hold an impossible state: two flags that cannot both be true, a string where a type fits, optional fields for required data? | The type or constructor line and the bad state. |
| D8 One way | Does new code redo what an existing helper does under another name? | Both file:lines. |

Rating: Medium when it would make the next change to this code unsafe or slow; High only when it already
causes a bug a user hits; otherwise Low. A design finding still needs a fix that a test or a check can hold.
