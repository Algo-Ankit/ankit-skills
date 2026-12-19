# `ankit-skills` — Adversarial AI Engineering Skills, Agents & Playbook

A **skills-first**, security-audited plugin repository for **Claude Code**, **Google Antigravity**, **Codex**, and **Cursor**—built to kill AI-slop ideation, enforce Steve-Jobs zero-touch UX, stress-test real customer willingness-to-pay, and design solid, scalable, security-first (non-Next.js) SaaS architectures before writing production code.

> **Why Skills-First (With Agents Preserved)?** Skills load progressively on demand without bloating context windows, while `agents/` preserves standalone specialist personas (`cfo`, `cto`, `steve-jobs-design-ux`, `market-analyst`, `skeptical-customer`, `business-judge`) for direct interactive boardroom sessions.

---

## Set up in 1 minute

New or existing repo, any coding agent (Claude Code, Codex, Cursor, Gemini, Copilot). From the repo's folder:

```bash
git -C ~/ankit-skills pull -q --ff-only 2>/dev/null || git clone -q --depth 1 https://github.com/Algo-Ankit/ankit-skills.git ~/ankit-skills; bash ~/ankit-skills/setup.sh . --tenant-key store_id --money-unit paise --sensitive "stock,vendor,po,money"
```

The flags are optional (leave them out and the agent asks). It copies files only, never overwrites one, and is safe to run again. You get AGENTS.md (plus CLAUDE.md, GEMINI.md and Copilot files pointing to it), the skills, quiet checks with secret-leak rules, CI, review checklists, `.agent/project.md` and `.claude/TICKETS.md`. Then tell your agent:

1. "run agent-env-setup" to fill the checks for your stack (once).
2. "run shape-idea" for a new project: grill the idea, write the spec, split it into tickets. Uses [Matt Pocock's skills](https://github.com/mattpocock/skills) (`/grill-me`, `/wayfinder`, `/to-spec`, `/to-tickets`) when installed.
3. "ship ticket INV-01" for each ticket: tests first, two fresh reviewers (quality and security) for up to 3 rounds, one draft PR. Small changes can use its light mode.

---

## The Complete End-to-End Ideation & Engineering Pipeline

```text
1. ideation-senate              -> 10 orthogonal Senators + batched Judge + Sudden-Death gate (>= 75/100)
        │
        ▼
2. executive-board              -> 7-member Steve-Jobs AI Board + Business Judge auto-resend loop (>= 82/100)
        │
        ▼
3. market-customer-audit        -> Real Reddit/G2/Capterra reviews + Skeptical Customer test (auto-reconvenes Board on FAIL)
        │
        ▼
4. zero-touch-automation-audit  -> 5-gate audit killing manual chores, AI slop, API/licence walls & Next.js bloat
        │
        ▼
5. founder-validation-gate      -> 48-hour Money Gate with real prospects BEFORE writing production backend code
```

---

## Install

### Option A: Claude Code Plugin (Direct from GitHub)
Run inside Claude Code:
```bash
/plugin marketplace add Algo-Ankit/ankit-skills
/plugin install ankit-skills@algo-ankit
```

### Option B: Google Antigravity (1-Command Local Installer)
Clone the repo, inspect the files, and run the safe local-only installer:

**Windows (PowerShell):**
```powershell
git clone https://github.com/Algo-Ankit/ankit-skills.git
cd ankit-skills
.\install.ps1
# Or install into a single project's .agents/skills/ folder:
.\install.ps1 -ProjectPath "C:\path\to\your-project"
```

**macOS / Linux:**
```bash
git clone https://github.com/Algo-Ankit/ankit-skills.git
cd ankit-skills
chmod +x ./install.sh
./install.sh
# Or install into a single project:
./install.sh /path/to/your-project
```

### Option C: Codex / Cursor / Project Principles
Copy [`AGENTS.md`](AGENTS.md) (and [`CLAUDE.md`](CLAUDE.md)) into any repository root.

---

## What's Included

### 5 Installable Skills (`skills/`)
| Skill | Purpose | Customizable? |
| :--- | :--- | :--- |
| [`ideation-senate`](skills/ideation-senate/SKILL.md) | 10-Senator orthogonal domain debate + batched zero-truncation Judge + `>= 75/100` Sudden-Death rework gate | Yes (`presets/india-zero-usd.md` + `custom-template.md`) |
| [`executive-board`](skills/executive-board/SKILL.md) | 7-member Steve-Jobs AI-Automation Board + Business Judge automatic `< 82/100` resend loop | Yes (`presets/ai-engineer-zero-licence.md` + `custom-board-template.md`) |
| [`market-customer-audit`](skills/market-customer-audit/SKILL.md) | Independent Market Analyst (real Reddit/G2/Capterra reviews) + Skeptical Customer audit with automatic Board reconvene | Yes (any SaaS/product spec) |
| [`zero-touch-automation-audit`](skills/zero-touch-automation-audit/SKILL.md) | 5-gate audit killing manual PDF/CSV chores, thin AI slop, hidden API/licence traps, and bloated dashboards | Yes |
| [`founder-validation-gate`](skills/founder-validation-gate/SKILL.md) | Strict 48-hour Money & Demand Gate (Figma prototype + 30-prospect outreach + hard Go/No-Go bar) before coding | Yes |

### 6 Standalone Reusable Agent Personas (`agents/`)
- [`cfo.md`](agents/cfo.md) — Brutal willingness-to-pay, existing buyer budgets & unit economics
- [`cto.md`](agents/cto.md) — True zero-touch automation, API/platform walls & solid non-Next.js architecture
- [`steve-jobs-design-ux.md`](agents/steve-jobs-design-ux.md) — Figma-first visual craft, 3–4 serene surfaces & zero manual chores
- [`market-analyst.md`](agents/market-analyst.md) — Live web reviews (Reddit/G2/Capterra), native platform overlap & Month-1 churn
- [`skeptical-customer.md`](agents/skeptical-customer.md) — Busy, price-sensitive target buyer testing trust & real need
- [`business-judge.md`](agents/business-judge.md) — Independent 100-point rubric Judge with hard reject/resend authority

### Ideation Archive (`ideation-archive/`)
Full transparent trail of how this framework stress-tested and evolved ideas from raw ideation to market-audited architecture:
- [`2026-12-08-india-zero-usd-senate.md`](ideation-archive/2026-12-08-india-zero-usd-senate.md)
- [`2026-12-09-passed-bill-saas.md`](ideation-archive/2026-12-09-passed-bill-saas.md)
- [`2026-12-09-board-resolution-pakkacheck.md`](ideation-archive/2026-12-09-board-resolution-pakkacheck.md)
- [`2026-12-09-spendzero-blueprint.md`](ideation-archive/2026-12-09-spendzero-blueprint.md)
- [`2026-12-09-netsignal-verdict.md`](ideation-archive/2026-12-09-netsignal-verdict.md)

---

## Check-First Agent Environment (new)

Let agents ship PRs overnight on a small token budget, modeled on Lauren Tan's layered setup: machine checks instead of prose rules, banned patterns, evidence-based review on a cheap model, agents that act on review feedback by themselves, and a human merge gate.

| Skill | Purpose |
| :--- | :--- |
| [`agent-loop`](skills/agent-loop/SKILL.md) | Entry point: routes each request to the one skill it needs |
| [`ship-ticket`](skills/ship-ticket/SKILL.md) | One ticket to a reviewed draft PR: criteria and failing tests first, quality and security reviewers, max 3 rounds |
| [`shape-idea`](skills/shape-idea/SKILL.md) | Optional: no idea or project yet? Find one, sharpen it, split it into tickets |
| [`write-intent`](skills/write-intent/SKILL.md) | Turn an idea into an agent-ready issue with checkable "done" lines |
| [`prove-it`](skills/prove-it/SKILL.md) | Run checks and the real app path, save evidence for the PR |
| [`loop-retro`](skills/loop-retro/SKILL.md) | Weekly: repeat mistakes, slow or flaky checks, token waste |
| [`agent-env-setup`](skills/agent-env-setup/SKILL.md) | Night 1: install quiet checks, guards, hooks, CI, feature map and a thin AGENTS.md into a repo |
| [`correction-to-check`](skills/correction-to-check/SKILL.md) | Turn every agent mistake into a type, lint rule, banned pattern or test |
| [`overnight-run`](skills/overnight-run/SKILL.md) | One unattended task to a draft PR with evidence, under hard budgets |
| [`evidence-review`](skills/evidence-review/SKILL.md) | Fresh-context reviewer that sees only diff, check summary and proof |
| [`address-feedback`](skills/address-feedback/SKILL.md) | Fix an agent PR from red checks or review findings, turning repeats into checks |
| [`night-handoff`](skills/night-handoff/SKILL.md) | 40-line HANDOFF.md so a cold cloud run starts cheap |

### The ship loop: scripts decide, agents do the work

```mermaid
flowchart TD
    T[You write a ticket] --> RT{"review_gate.py route<br/>sensitive path?"}
    RT -- no --> B["Owner agent on Sonnet<br/>criteria, edge cases, failing tests, code<br/>L1 design, L3 tests"]
    RT -- money, auth, data --> BO["Owner agent on Opus"]
    BO --> C
    B --> C{"agent-check on HEAD<br/>L2: lint, types, boundaries, complexity, duplication,<br/>size, dead code, no new comments, secrets, deps audit, tests"}
    C -- red --> B
    C -- green --> PL{"review_gate.py plan"}
    PL -- "first pass, Critical, security, sensitive" --> R["Two fresh Opus reviewers: quality + security<br/>fixed form: rating, file:line, evidence, fix, failing test<br/>L5 review"]
    PL -- small fix --> R1["One fresh Opus checker, fix diff only"]
    PL -- nothing left --> V
    R1 --> A
    R --> A["review_gate.py add<br/>refuses no fix, drops no evidence"]
    A --> F["Builder applies each Critical, High, Medium fix test-first<br/>and lands a check: L2/L3, AGENTS.md only for judgment (L4)<br/>Critical, security, sensitive or reopened fixes move to Opus"]
    F --> V{"review_gate.py verdict<br/>green on HEAD, required checks real, no open C/H/M,<br/>closed ones confirmed by a fresh reviewer, checks exist, proof"}
    V -- needs changes, rounds left --> PL
    V -- blocked after 3 rounds --> H[Draft PR asks you]
    V -- ready for you --> P["Draft PR with proof and scorecard<br/>L5 human review"]
    P --> G{"agent-gate workflow, base-branch code only:<br/>CI checks passed, no CI or guard edits, ledger append-only,<br/>verdict recomputed from the PR as data,<br/>branch up to date with main, revert rate shown"}
    G -- not ready --> R
    G -- ready --> M[You merge]
    M -. your correction .-> X["review_gate.py correct<br/>only you can drop it"] -.-> F
```

Layers: L1 code design, L2 static checks, L3 tests and runtime proof, L4 written rules, L5 review. The `agent-gate` workflow recomputes the verdict with base-branch code only, refuses PRs that edit CI or guards or rewrite the ledger, and posts the `agent-gate` status; make it required. Reviews are recorded by the owner agent, so the gate proves they are consistent, not that they ran. `tests/e2e_gate.sh` replays the loop on a sample repo. Every PR body gets a scorecard (checks, findings by rating, rounds, models, verdict) written by `review_gate.py verdict --write`. The design gates (`scripts/agent/design-check.sh`: complexity, duplication, import boundaries and cycles, dead code) need no installs and read their limits from `.agent/design-limits`; a PR may tighten limits and shrink `.agent/design-baseline`, never the reverse. Reviewers judge what a tool cannot against the short SOLID rubric in `.agent/checklists/design.md`, and a rubric finding without `file:line` evidence is refused. Scripts do the deciding for free; Opus is spent on review and on the hard parts of the build.

How it all fits, and the human's part: [`OPERATING_MODEL.md`](OPERATING_MODEL.md). Layers and token rules: [`docs/agent-env/README.md`](docs/agent-env/README.md). Setup: [`docs/agent-env/SETUP.md`](docs/agent-env/SETUP.md). Personal pattern: [`ENGINEERING_PRINCIPLES.md`](ENGINEERING_PRINCIPLES.md).

---

## Security & Trust

See [`SECURITY.md`](SECURITY.md). Every file is plain, human-auditable Markdown, JSON, or standard Python—zero hidden Unicode characters, zero `eval`/`exec`/shell injection, zero remote installer downloads, and strict untrusted-data boundaries on all web search inputs.

## License

[MIT](LICENSE)
