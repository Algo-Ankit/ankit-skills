# Security review checklist

You see only the ticket, the diff, .agent/project.md and this list. Report findings in `findings-form.md`, never edit.

1. Tenant scoping: every query is scoped by the tenant key, including ids that come from the request or another record.
2. Authorization: checked in the service, not only in the route. AI agent actors are refused the sensitive writes listed in project.md.
3. Money: integer minor units, computed on the server, never a client-supplied total or price.
4. Input: validated with a schema at the boundary; every list, string and file has a size limit.
5. Tokens and links: random, stored hashed, expiring, single-use where it fits, rate limited.
6. Leaks: no secrets, phone numbers, costs, tokens or other tenants' data in responses, errors or logs.
7. Secrets: none in code, config or tests; read from the environment or a secret store.
8. Dependencies: new packages are needed, maintained and pass the audit (npm audit, pip-audit, govulncheck).
9. Threat model: `.agent/threats/<branch>.json` names the real abuse cases for this diff, each mitigation matches the code, each named test really exercises its threat, and every accepted risk is acceptable. A missing threat is a finding.
10. Auth matrix: `.agent/evidence/auth-matrix.md` lists every changed route; the tests send real requests per role and tenant, not mocks of the guard.
