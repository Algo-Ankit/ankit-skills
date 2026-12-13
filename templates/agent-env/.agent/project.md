# Project config

Read by the ship-ticket skill and both reviewers. setup.sh fills these once; edit them here after that.

- Tenant key: {{TENANT_KEY}}
- Money unit: {{MONEY_UNIT}}
- Sensitive writes: {{SENSITIVE_WRITES}}
- Default branch: {{DEFAULT_BRANCH}}
- Tickets: .claude/TICKETS.md

What each value means:
- Tenant key: the field that scopes every query and every referenced id, for example store_id or org_id. "none" for a single-tenant app.
- Money unit: money is an integer in this unit, for example paise or cents. Never floats, never a client-supplied total.
- Sensitive writes: write types an AI agent may never make, for example stock, vendor, po, money. The service refuses them for agent actors.
