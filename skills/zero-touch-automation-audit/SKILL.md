---
name: zero-touch-automation-audit
description: Audit any SaaS idea, product spec, or MVP architecture for hidden manual chores, generic AI slop, platform/API approval traps, and UX bloat. Use before building an AI-powered SaaS or when reviewing a product spec to make it genuinely automated, Figma-clean, and defensible.
---

# Zero-Touch Automation & Anti-AI-Slop Audit

Run a ruthless 5-gate inspection on any product spec or architecture before committing engineering hours.

## Gate 1: The Manual-Chore Killer (Steve Jobs UX Test)
- Flag every step where a human must manually download a CSV, paste a PDF/screenshot, tag posts, write IF/THEN rules, or copy-paste API tokens.
- Replace manual steps with **event-driven triggers** (official webhooks, OAuth/manager-link connects, scheduled durable workflows, edge probes) or explicitly justify why a 1-tap human approval is required.

## Gate 2: The Anti-AI-Slop Test
- Reject thin "chat with your docs / prompt wrapper" architectures that collapse against free ChatGPT/Gemini.
- Require **deterministic code first** (regex, checksums, native API queries, live inventory/URL checks) and constrain LLM calls strictly to **schema-validated structured extraction/classification** (e.g., Zod JSON on batched tasks) with hard cost ceilings (`< 5%` of ARPU).

## Gate 3: Platform, API & Regulatory Landmine Check
Verify every external integration against real-world platform walls:
- **WhatsApp / Meta:** 1 active WABA per phone number; Meta Marketing API Full Access (`500 calls / 15 days`); Meta per-message fees.
- **Google:** Sensitive Scope OAuth verification window (`100-user cap` / unverified warning) vs. Restricted Scope CASA Tier 2 (`$500–$1,800/yr`).
- **Shopify:** Level-2 Protected Customer Data review (avoid by requesting only non-PII scopes like `read_products`, `read_inventory` when possible).
- **Zero-Licence Perimeter:** Confirm zero RBI/SEBI/IRDAI/FSSAI/telemedicine licences, zero fund custody/escrow, and zero defamation/PII-hoarding exposure.

## Gate 4: Figma-First 4-Surface Simplicity Check
- Reject 14-tab sidebars, 80-column tables, and generic admin templates.
- Confirm the entire MVP fits cleanly into **3–4 calm, Figma-designed surfaces** (Connect/X-Ray → Live Pulse Home → Simple Guardrail Switches → Automated Proof Digest).

## Gate 5: Verdict Output
Produce a crisp **Pass / Fix Required** scorecard listing every failing gate, the exact engineering/UX fix, and the revised stack.
