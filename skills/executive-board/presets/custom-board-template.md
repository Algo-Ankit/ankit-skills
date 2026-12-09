# Custom Executive Board Preset Template

Copy this file (e.g., `presets/my-board.md`) and override any section. Leave fields as `DEFAULT` to inherit from [`ai-engineer-zero-licence.md`](ai-engineer-zero-licence.md).

## 1. Founder Profile & Market
- **Founder Strengths:** *(e.g., AI Engineer, Full-Stack Dev, Mobile Dev, Hardware)*
- **Primary Market:** *(e.g., India SMB, US DevTools, Global Creators, EU Fintech)*
- **Starting Budget & Build Window:** *(e.g., $0 solo 14-day MVP / $2k/mo 6-week team build)*

## 2. Hard Constraints
- **UX / Automation Bar:** *(e.g., Zero manual uploads / Self-serve CLI / Mobile-first)*
- **Regulatory Tolerance:** *(e.g., Zero licences / SOC2 & HIPAA acceptable)*
- **Design & Engineering Stack:** *(e.g., Figma + Next.js + Cloudflare / SwiftUI + Postgres)*

## 3. Judge Rubric & Quality Gate
- **Passing Bar (`quality_threshold`):** `82` *(default 82/100; lower to 75 for exploratory ideas, raise to 85 for high-stakes bets)*
- **Max Automatic Board Resends (`max_resends`):** `2`
- **Custom Rubric Weights (sum = 100):**
  - Core Product / Automation Fit: `__/20`
  - Design & UX Craft: `__/20`
  - Willingness-to-Pay & Revenue: `__/25`
  - Technical Defensibility / Moat: `__/15`
  - Regulatory & MVP Feasibility: `__/10`
  - Distribution & Scalability: `__/10`
