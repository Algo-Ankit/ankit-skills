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
- Each threat has a `test` (`path::name`: a test file, with the name as the string of an it, test, describe or t.Run call, or the name after def, func, fn, fun, function, void or Task; a pytest id like `tests/test_x.py::TestX::test_y` works) or `accepted` with the reason. The security reviewer judges accepted risks; the human sees them in the PR.

## Auth matrix
`.agent/security-profile.json` (human-owned) says which files declare routes and which are shared guards, the roles, and which cells are always deny. Run the auth tests through `python3 scripts/agent/auth_matrix.py run -- <test command>`. For every route in scope, every role and own and other tenant, each test appends one line to the file in `$AUTH_MATRIX_OUT`:

```json
{"commit": "$AGENT_HEAD", "route": "POST /stock/adjust", "role": "agent", "tenant": "other", "expect": "deny", "got": "deny", "test": "agent cannot adjust stock"}
```

`got` is what the real request returned: allow for a 2xx, deny for 401, 403 or 404. Another tenant, the anonymous role off `public_routes` and the `deny` rules must expect deny, whatever the test says.

`route_hint` (default: an HTTP verb or `route` called on a router-like name such as `app`, `router` or `apiRouter`) flags route-file lines that `route_pattern` misses, and any changed file outside `route_files`, `not_route_files` (client code) and tests that declares a route; both fail loudly instead of leaving the matrix. A route declared twice in one file fails, and so does a public or cross-tenant route declared in more than one file. The defaults cover Express-style routers; decorators (Flask, FastAPI), file-based routes (Next.js) and other router names need `route_pattern`, `route_hint` and `route_files` set in the profile. Deleting or renaming a route or guard file puts every route in scope, and a public route may answer another tenant. Route strings are as written in the file: mount prefixes are not added, so keep one route file per mount.
