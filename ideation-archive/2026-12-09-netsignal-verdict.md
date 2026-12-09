# FINAL CEO VERDICT: Kill `SpendZero`, Build **`NetSignal`**

> [!WARNING]
> **Phase 1 Audit Result on `SpendZero`: `Market Analyst: FAIL` | `Skeptical Customer: WONT_BUY`**
> Running real web reviews (`r/PPC`, G2, Capterra) and a skeptical D2C/agency customer test exposed 4 fatal flaws in `SpendZero`—triggering an automatic Board reconvene with your **No-Next.js, Solid Scalable Security-First Architecture** rule.

---

## 1. Why `SpendZero` Failed the Real Customer & Market Analyst Test

1. **Google killed the 2023 PMax "black box" wedge:** In March 2025, Google rolled out **10,000 self-serve campaign-level negative keywords per PMax campaign** (`CampaignSharedSetService`) plus expanded PMax Search Terms reporting.
2. **"Hourly autonomous AI blocking" is technically impossible:** Google Ads search term reports carry a **24–48 hour latency window** and hide low-volume queries inside unexposed privacy buckets.
3. **Crushed by free tools & `$4.99/mo` incumbents:** `r/PPC` practitioners already use Google's free built-in Link Checker, **Mike Rhodes' / Nils Rooijmans' free scripts**, Shopify's free Google & YouTube app, and **Simprosys (`$4.99/mo`)** / **AdNabu** for OOS feed sync—charging 16x Simprosys's price fails the ROI sniff test.
4. **Fatal Trust Barrier + Month-1 Churn:** No D2C founder or agency will hand an unproven indie AI **hourly write access** to a live `₹8L–₹10L/mo` ad account (one bad Friday-night negative wipes out weekend revenue), and anyone running the free 90-day X-Ray can copy the waste list once and cancel before Month 2.

*(During the reconvene, the Board also rejected **`FreightShield`**—no public courier weight-dispute APIs—and **`ProofLock`**—Stripe's `$15` third-party dispute fee penalty + Visa VAMP TC40 reality.)*

---

## 2. The Reworked Winner: **`NetSignal`** (Crystal-Clear Problem Statement)

**In 3 plain sentences:**
1. When a shopper places a Cash-on-Delivery (COD) or high-return order on Shopify, Shopify's default pixel fires a 100%-value **"Purchase"** conversion to Meta and Google immediately—even though **25%–40% of COD orders in India** bounce back as Return-to-Origin (RTO) or get cancelled before delivery.
2. Because Meta and Google never learn which checkouts actually got delivered and paid for, their ad algorithms keep burning your daily budget hunting *more* serial RTO buyers—showing a fake **"4x ROAS"** in Ads Manager while your bank account loses cash on wasted ad spend and two-way shipping.
3. **`NetSignal`** automatically connects your store and courier delivery outcomes back to Google Ads and Meta CAPI in the background, retraining ad algorithms on real delivered profit and showing true campaign-by-campaign **Delivered Net ROAS**—without hijacking your checkout page or touching a single live ad setting.

---

## 3. Exact 3 Automated Features (Zero Manual Pasting, 100% API-Honest)

1. **Event-Driven Google Ads RTO Retraction & Net-Margin Restatement (55-Day Window):**
   - Captures `order_id`, click IDs (`gclid`/`gbraid`/`wbraid`), and edge-hashed match keys on Shopify `orders/create`, then listens to Shopify (`orders/cancelled`, `refunds/create`) and courier webhooks (Shiprocket, Delhivery, NimbusPost, ClickPost).
   - Inside Google's **55-day adjustment window**, workers automatically call `ConversionAdjustmentUploadService`—sending `RETRACTION` for RTOs/cancellations and `RESTATEMENT` for partial returns or net-margin adjustments so PMax and Search tROAS stop bidding on ghost revenue.
2. **Compliant Meta CAPI Signal Hygiene & Automated `RTO_Bounce` Suppression (7-Day Rule):**
   - *Respects Meta's real API rules:* Meta CAPI is append-only (no retractions) and drops events older than **7 days**.
   - Prepaid UPI/Card orders fire instant high-EMQ `Verified_Purchase` signals; COD orders are scored in `< 25 ms` by a merchant-scoped **LightGBM** model on pincode/history RTO velocity to emit expected net-cash value (`Net_Purchase`) or `Delivered_Purchase` for orders delivered within 6 days. Every courier RTO automatically sends a server-side `RTO_Bounce` event to auto-updating Meta Custom Audience exclusion lists.
3. **14-Day Read-Only Shadow Mode & "Reported vs. Delivered Net ROAS" Truth Board:**
   - Connects in 2 minutes via **read-only OAuth** (zero live writes!), joining ad-set spend against courier delivery/RTO status, two-way shipping, and SKU COGS—exposing the exact gap per campaign (e.g., *Campaign A: `4.6x` Reported ROAS vs. `1.4x` Delivered Net ROAS at `44%` RTO*) before a 1-click flip to Live Signal Sync.

---

## 4. Honest Customer & Market Re-Audit: Will People Actually Pay?

- **Exact Buyer:** Indian Shopify D2C brands spending `₹3L–₹30L/month` on Meta/Google Ads (`1,000–15,000` orders/mo, `50%+` COD, `20%–40%` RTO) + D2C performance agencies managing 5–20 brands; expands globally to high-return US/EU apparel/footwear (`20%–35%` returns) and COD-heavy SEA/MENA stores.
- **Why Incumbents Don't Cover This:**
  - **Shopify native CAPI** fires `Purchase` unconditionally at checkout; **Stape + GTM** (`$20+/mo`) is heavily technical with zero courier webhook state machine or Google Ads retraction engine.
  - **GoKwik** (`~₹3,000/mo` + `~3.5%` COD GMV fee) and Shopflo hijack your checkout UI and take `₹50k–₹2L+/mo` in % tax.
  - **Elevar** (`$225–$1,250+/mo`), **TrackBee** (`$79+/mo`), and **CustomerLabs** (`$45+/mo`) are generic tracking pipes without Indian courier RTO reconciliation + Google 55-day retractions + COGS Delivered ROAS.
- **Flat SaaS Pricing (0% GMV Tax, 0% Ad-Spend Tax, Zero Month-1 Churn):**
  - **Shadow Audit (14 Days):** `₹0` (read-only proof).
  - **Growth:** `₹3,999/mo` (`$49/mo` global) — up to `3,000` monthly orders.
  - **Scale:** `₹8,999/mo` (`$119/mo` global) — up to `15,000` monthly orders.
  - **Agency:** `₹19,999/mo` (`$249/mo` global) — up to `10` client stores + white-label Delivered-ROAS reports.
  - *Why zero Month-1 churn:* New COD orders ship and RTO every single day—turn `NetSignal` off and Meta/Google immediately go blind again. And it never touches live keywords/budgets or checkout UI, removing `SpendZero`'s fatal trust barrier.

---

## 5. Solid, Scalable, Security-First Architecture (ZERO Next.js!)

**Explicitly Banned:** Zero Next.js, zero monolithic SSR frameworks, zero AI-slop templates, zero ungrounded LLM wrappers calling external APIs.

| Layer | Technology & Security Design |
| :--- | :--- |
| **Core API & Webhook Plane** | **Go 1.23+ (`chi`)** with strict **OpenAPI 3.1** (`oapi-codegen` typed SDKs) + **Protobuf / ConnectRPC** internal contracts. Sub-50ms stateless webhook ingestion with constant-time HMAC-SHA256 verification, replay protection, and edge SHA-256 PII hashing (`email`, `phone`, `name`). |
| **ML Risk Scoring Service** | **Python 3.12 (`FastAPI`)** inside a private VPC (mTLS only; never public) running deterministic **LightGBM / Bayesian calibration** (`< 25 ms` p95) on per-merchant pincode RTO velocity and hashed repeat-phone rates. |
| **Database & Tenant Isolation** | **PostgreSQL 16** + PgBouncer. Mandatory `FORCE ROW LEVEL SECURITY` scoped via transaction-local `SET LOCAL app.current_tenant_id = '<uuidv7>'` in Go middleware + monthly range partitioning + composite idempotency keys `(tenant_id, order_id, platform, revision)`. |
| **Durable Queue & Workers** | **NATS JetStream** + PostgreSQL Transactional Outbox + **Redis** token-bucket rate limiting and Dead-Letter Queues (DLQs) to safely span 3–14 day delivery windows and batch Google `UploadConversionAdjustments` within Basic Access (`15,000` ops/day). |
| **Security, KMS, RBAC & Audit** | **AWS/GCP KMS Envelope Encryption** (AES-256-GCM per-tenant DEKs with AAD bound to `tenant_id`) for all OAuth tokens/courier keys; OIDC/Passkey + 15-min JWTs + rotating `HttpOnly; Secure; SameSite=Strict` refresh cookies; RBAC (`OWNER`, `ADMIN`, `MEDIA_BUYER`, `READ_ONLY`); append-only immutable `audit_logs` (`REVOKE UPDATE, DELETE`). |
| **Decoupled Figma-First Frontend** | **Vite + React 19 + TypeScript** (`TanStack Router` + `TanStack Query`), generated from OpenAPI types + Figma tokens, served as immutable static assets on **Cloudflare Pages/CDN** with strict CSP (`default-src 'self'`)—zero SSR server attack surface. |

---

## 6. Immediate Next Step: 48-Hour Real-Customer Cash Test (Before Writing Production Code)

1. **Hours 0–12:** Recruit **5 Indian Shopify D2C founders or D2C agency leads** spending `₹3L–₹15L/month` (`50%+` COD). Ask only for **60-day CSV exports** (Shopify orders + Shiprocket/Delhivery status + campaign Meta/Google spend).
2. **Hours 12–28:** Run 1 offline Python script producing their 1-page **"Ghost ROAS vs. Delivered Net ROAS"** truth sheet per campaign & pincode.
3. **Hours 28–48 (Hard Go/No-Go Gate):** Walk them through their leakage on a 15-minute call. **GO** only if **`>= 3/5`** agree to connect read-only Shadow Mode **AND** pay a refundable `₹3,999` founding deposit (or sign a Month-1 activation commitment) *and* their real data confirms healthy delivery velocity within Meta's 6-day / Google's 55-day windows.
