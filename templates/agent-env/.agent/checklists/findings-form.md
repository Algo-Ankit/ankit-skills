# Findings form

Write exactly this JSON to the file your prompt names, then stop. Nothing else is read.

```json
{"reviewer": "quality", "round": 1, "findings": [
  {"rating": "High", "file": "src/cart.ts", "line": 42,
   "problem": "Total uses the client's price",
   "evidence": "POST /cart with price=1 is charged 1 paise; no server lookup on line 42",
   "failing_test": "tests/cart.test.ts::charges the catalog price"}
]}
```

- `reviewer`: quality, security, or combined (light mode). `round`: 1 to 3.
- `rating`: Critical (data loss, security hole, money wrong), High (a real user hits a bug), Medium (breaks under edge cases or blocks safe change later), Low (style, naming).
- `evidence`: what input breaks it and how you know, at least 15 characters, or a `failing_test` you wrote. A finding without evidence is dropped by `review_gate.py add`.
- No findings: `"findings": []`. Do not pad: a Low you would not block a staff engineer's PR on is not a finding.
