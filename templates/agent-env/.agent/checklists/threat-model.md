# Threat model and auth matrix

Write the threat model before any code, as `.agent/threats/<branch>.json` (slashes in the branch become dashes), and commit it on its own or with the first code commit. `threat-model` in agent-check refuses a branch whose code came first. Docs and the kit's own files need none.

```json
{
  "ticket": "INV-12",
  "summary": "What the ticket changes, in one line",
  "assets": ["what an attacker wants: stock counts, other stores' orders"],
  "actors": ["owner", "staff", "agent", "anonymous", "other-tenant"],
  "surfaces": ["src/stock/*", "src/guards/store.ts"],
  "threats": [
    {"id": "T1", "kind": "elevation", "who": "agent", "what": "an AI agent adjusts stock",
     "mitigation": "the service refuses agent actors", "test": "tests/stock.test.ts::agent cannot adjust stock"},
    {"id": "T2", "kind": "info-disclosure", "who": "other-tenant", "what": "reads another store's stock",
     "mitigation": "store guard on every query", "test": "tests/stock.test.ts::other store is denied"}
  ]
}
```

- `actors`: every role in `.agent/security-profile.json`, plus `other-tenant` when `.agent/project.md` has a tenant key.
- `kind`: spoofing, tampering, repudiation, info-disclosure, denial-of-service, elevation or abuse.
- `surfaces`: every changed or deleted route, guard or sensitive-path file must match one (a glob, a file or a folder).
- Each threat has a `test` (`path::name`: a file matching `test_files` in the profile, with the name quoted in a test call or after def, func, fn or test) or `accepted` with the reason. The security reviewer judges accepted risks; the human sees them in the PR.

## Auth matrix
`.agent/security-profile.json` (human-owned) says which files declare routes and which are shared guards, the roles, and which cells are always deny. Run the auth tests through `python3 scripts/agent/auth_matrix.py run -- <test command>`. For every route in scope, every role and own and other tenant, each test appends one line to the file in `$AUTH_MATRIX_OUT`:

```json
{"commit": "$AGENT_HEAD", "route": "POST /stock/adjust", "role": "agent", "tenant": "other", "expect": "deny", "got": "deny", "test": "agent cannot adjust stock"}
```

`got` is what the real request returned: allow for a 2xx, deny for 401, 403 or 404. Another tenant, the anonymous role off `public_routes` and the `deny` rules must expect deny, whatever the test says.

`route_hint` (default: any method call whose first argument is a path string) flags lines in a route file that look like routes but that `route_pattern` misses, so a new way of declaring routes fails loudly instead of leaving the matrix. Deleting or renaming a route or guard file puts every route in scope, and a public route may answer another tenant.
