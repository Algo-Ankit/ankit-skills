from pathlib import Path

DEFAULT_DOMAINS = [
    {"id": 1, "name": "Housing & Renting", "brief": "Deposit disputes, broker scams, rent/HRA receipts, society NOCs, submeter/maintenance fairness."},
    {"id": 2, "name": "Healthcare & Family Meds (Non-Clinical)", "brief": "Scattered WhatsApp lab reports, diagnostic/medicine price arbitrage, TPA claim rejection paperwork. Zero diagnosis."},
    {"id": 3, "name": "Personal Finance Leaks (Non-RBI/SEBI)", "brief": "Telecom/OTT/utility fee traps, autopay mandates, warranty/AMC leaks, tax/reimbursement chaos. Zero lending/advisory."},
    {"id": 4, "name": "Commute & Vehicles", "brief": "Service-desk overcharging, fuel/FASTag leaks, challan/PUC compliance, used-vehicle fraud checks."},
    {"id": 5, "name": "Indian Household & Family Ops", "brief": "Domestic staff/elder-care coordination, agency scam defense, police verification workflows, family ops."},
    {"id": 6, "name": "Career, CTC & Freelance Reality", "brief": "Freelance scope creep/non-payment, CTC-vs-in-hand traps, recruiter/HR scams."},
    {"id": 7, "name": "Consumer Rights & Bureaucracy", "brief": "Credit card chargebacks, EPFO/DGCA/IRCTC/RBI Ombudsman escalations, refund loops."},
    {"id": 8, "name": "Food, Nutrition & Everyday Consumption", "brief": "Quick-commerce fee/shrinkflation leaks, nutrition/protein truth, pantry/tiffin economics."},
    {"id": 9, "name": "Hyperlocal Trust & Services", "brief": "Unorganized local trades (garages, painters, plumbers, packers & movers), fake review defense, pre-work rate locks."},
    {"id": 10, "name": "Digital Life, WhatsApp Overload & Scam Defense", "brief": "Parent/senior cyber-fraud & Digital-Arrest protection, WhatsApp phishing/APK defense, buried receipts/docs."},
]

DEFAULT_CONSTRAINTS = """HARD CONSTRAINTS (violating any = disqualification):
1. ZERO AI SLOP: Reject thin LLM prompt wrappers or generic chatbots. Prefer deterministic rules, structured data moats, OS/platform chokepoints, or network/distribution lock-in.
2. 7-OUT-OF-10 DAILY/WEEKLY UTILITY: Solve a recurring, high-frequency friction for the target market, not a rare multi-year edge case.
3. REAL WILLINGNESS-TO-PAY (WTP): Reject wishful SaaS subscriptions. Anchor pricing in undeniable triggers (5x+ immediate cash saved, buyer inversion, high-stakes protection, or micro-transactions).
4. ZERO HEAVY REGULATION: No financial (RBI/SEBI/IRDAI), food (FSSAI), or clinical/telemedicine licenses required to launch v1 and monetize.
5. $0 USD SOLO MVP: Buildable by 1 developer in 2-4 weeks on free tiers with a Day 1-2 validation gate before production code.
6. GROUNDED WEB EVIDENCE: Run `search_web` in Round 1 on real user complaints, incumbents, and failure modes."""

DEFAULT_RUBRIC = """SCORING RUBRIC (100 points per Senator):
- 7/10 Frequency & Delta-4 Pain (20 pts)
- Real Willingness-to-Pay (25 pts)
- Anti-AI-Slop Defensibility / Moat (20 pts)
- $0 MVP Solo-Builder Speed (15 pts)
- Zero Regulatory Friction (10 pts)
- Debate Survival & Rework Quality (10 pts)"""

DEFAULT_JUDGE_LENS = (
    "Deepinder Goyal (messy ground-truth friction & distribution), "
    "Kunal Shah (Delta-4 irreversibility), and ruthless solo-founder unit economics."
)

ROUND1_SCHEMA = {
    "type": "object",
    "properties": {
        "product_name": {"type": "string"},
        "one_line_pitch": {"type": "string"},
        "the_gap_and_web_evidence": {"type": "string"},
        "recurring_frequency_proof": {"type": "string"},
        "exact_product_flow": {"type": "string"},
        "wtp_and_pricing": {"type": "string"},
        "mvp_stack": {"type": "string"},
        "regulatory_and_platform_safety": {"type": "string"},
        "first_1000_users_wedge": {"type": "string"},
    },
    "required": [
        "product_name", "one_line_pitch", "the_gap_and_web_evidence",
        "recurring_frequency_proof", "exact_product_flow", "wtp_and_pricing",
        "mvp_stack", "regulatory_and_platform_safety", "first_1000_users_wedge",
    ],
}

ROUND2_SCHEMA = {
    "type": "object",
    "properties": {
        "primary_attack_1": {"type": "string"},
        "primary_attack_2": {"type": "string"},
        "wildcard_target_senator_number": {"type": "integer"},
        "wildcard_attack": {"type": "string"},
        "newsroom_soundbite": {"type": "string"},
    },
    "required": [
        "primary_attack_1", "primary_attack_2",
        "wildcard_target_senator_number", "wildcard_attack", "newsroom_soundbite",
    ],
}

ROUND3_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["PATCHED", "FULL REWORK"]},
        "rebuttal_to_critics": {"type": "string"},
        "what_changed_and_why": {"type": "string"},
        "updated_pitch_summary": {"type": "string"},
        "counter_attack_target_senator_number": {"type": "integer"},
        "counter_attack": {"type": "string"},
    },
    "required": [
        "status", "rebuttal_to_critics", "what_changed_and_why",
        "updated_pitch_summary", "counter_attack_target_senator_number", "counter_attack",
    ],
}

JUDGE_VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "top_score": {"type": "integer"},
        "winner_senator_id": {"type": "integer"},
        "top3_senator_ids": {"type": "array", "items": {"type": "integer"}},
        "top3_lethal_flaws": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "senator_id": {"type": "integer"},
                    "flaws_to_fix": {"type": "string"},
                },
                "required": ["senator_id", "flaws_to_fix"],
            },
        },
        "full_markdown_verdict": {"type": "string"},
    },
    "required": [
        "top_score", "winner_senator_id", "top3_senator_ids",
        "top3_lethal_flaws", "full_markdown_verdict",
    ],
}


def pack_byte_bounded_batches(packets: dict[int, str], max_bytes: int = 58000) -> list[list[int]]:
    """Group senator IDs into batches whose UTF-8 size stays under max_bytes to prevent prompt truncation."""
    batches: list[list[int]] = []
    current: list[int] = []
    current_bytes = 0
    for sid in sorted(packets.keys()):
        size = len(packets[sid].encode("utf-8"))
        if current and current_bytes + size > max_bytes:
            batches.append(current)
            current = [sid]
            current_bytes = size
        else:
            current.append(sid)
            current_bytes += size
    if current:
        batches.append(current)
    return batches


def ring_targets(senator_num: int, total: int) -> tuple[int, int]:
    t1 = (senator_num % total) + 1
    t2 = ((senator_num + 2) % total) + 1
    if t2 == senator_num or t2 == t1:
        t2 = ((senator_num + 1) % total) + 1
    return t1, t2


def format_r1_digest(domains, r1_results) -> str:
    return "\n\n---\n\n".join(
        f"### Senator {d['id']} ({d['name']}) — {res['product_name']}\n"
        f"**Pitch:** {res['one_line_pitch']}\n"
        f"**Gap & Evidence:** {res['the_gap_and_web_evidence']}\n"
        f"**Frequency:** {res['recurring_frequency_proof']}\n"
        f"**Flow:** {res['exact_product_flow']}\n"
        f"**WTP & Pricing:** {res['wtp_and_pricing']}\n"
        f"**MVP Stack:** {res['mvp_stack']}\n"
        f"**Safety/Reg Proof:** {res['regulatory_and_platform_safety']}\n"
        f"**Distribution Wedge:** {res['first_1000_users_wedge']}"
        for d, res in zip(domains, r1_results)
    )


async def main():
    cfg = args if isinstance(globals().get("args"), dict) else {}
    domains = cfg.get("domains") or DEFAULT_DOMAINS
    constraints = cfg.get("constraints") or DEFAULT_CONSTRAINTS
    rubric = cfg.get("rubric") or DEFAULT_RUBRIC
    judge_lens = cfg.get("judge_lens") or DEFAULT_JUDGE_LENS
    quality_threshold = int(cfg.get("quality_threshold", 75))
    max_sudden_death = int(cfg.get("max_sudden_death", 2))
    out_dir = Path(cfg.get("output_dir") or ".").resolve()
    n = len(domains)

    senators = [
        agent(
            f"You are Senator {d['id']} in an adversarial Startup Senate.\n"
            f"Assigned domain: {d['name']} — {d['brief']}\n\n{constraints}\n\n"
            "Tone: sharp, concrete, data-backed, zero fluff.",
            role=f"Senator {d['id']}: {d['name']}",
            type_name="self",
            model="inherit",
        )
        for d in domains
    ]

    # ── ROUND 1: INDEPENDENT WEB-GROUNDED PITCHES ────────────────────────────
    phase("Round 1: Independent Research & Opening Pitches")
    r1_results = await parallel(
        list(range(n)),
        lambda idx: senators[idx](
            f"ROUND 1 — OPENING CASE (Domain: {domains[idx]['name']}).\n"
            "1. Run 2-4 `search_web` queries on real user complaints, existing incumbents, and why current solutions fail.\n"
            "2. Identify ONE high-frequency product gap satisfying all hard constraints.\n"
            "3. Submit your structured Opening Case via `finish`.",
            schema=ROUND1_SCHEMA,
        ),
    )
    r1_digest = format_r1_digest(domains, r1_results)

    # ── ROUND 2: DIRECTED RING + WILDCARD TEARDOWNS ──────────────────────────
    phase("Round 2: Live Newsroom Teardowns")

    async def run_r2(idx):
        s_num = domains[idx]["id"]
        t1, t2 = ring_targets(s_num, n)
        return await senators[idx](
            f"ROUND 2 — LIVE TEARDOWN.\nAll {n} pitches:\n\n{r1_digest}\n\n"
            f"ASSIGNMENT AS SENATOR {s_num}:\n"
            f"1. Tear down Senator {t1} (`primary_attack_1`) and Senator {t2} (`primary_attack_2`).\n"
            f"2. Pick ONE other pitch (not {s_num}, {t1}, or {t2}) with the worst WTP/AI-slop/incumbent flaw as `wildcard_target_senator_number` + `wildcard_attack`.\n"
            "3. Hit hard on WTP delusion, free incumbents, cold-start/retention cliffs, and OS/regulatory traps.",
            schema=ROUND2_SCHEMA,
        )

    r2_results = await parallel(list(range(n)), run_r2)

    attacks_against = {d["id"]: [] for d in domains}
    for idx, res in enumerate(r2_results):
        attacker = domains[idx]["id"]
        t1, t2 = ring_targets(attacker, n)
        attacks_against[t1].append(f"- **From Senator {attacker} (Primary):** {res['primary_attack_1']}")
        attacks_against[t2].append(f"- **From Senator {attacker} (Primary):** {res['primary_attack_2']}")
        wc = res["wildcard_target_senator_number"]
        if wc in attacks_against and wc != attacker:
            attacks_against[wc].append(f"- **From Senator {attacker} (Wildcard):** {res['wildcard_attack']}")

    # ── ROUND 3: REBUTTALS, PATCHES & FULL REWORKS ───────────────────────────
    phase("Round 3: Live Rebuttals, Patches/Reworks & Counter-Attacks")
    r3_results = await parallel(
        list(range(n)),
        lambda idx: senators[idx](
            "ROUND 3 — REBUTTAL & PATCH / FULL REWORK.\n"
            f"Attacks aimed at you:\n\n{chr(10).join(attacks_against[domains[idx]['id']])}\n\n"
            "Answer every fatal flaw, run 1-2 `search_web` checks if pivoting, choose `PATCHED` or `FULL REWORK`, "
            "deliver your battle-hardened `updated_pitch_summary`, and counter-attack one rival.",
            schema=ROUND3_SCHEMA,
        ),
    )

    packets = {}
    for idx in range(n):
        d = domains[idx]
        s_num = d["id"]
        r1, r3 = r1_results[idx], r3_results[idx]
        packets[s_num] = (
            f"## Senator {s_num}: {d['name']} — {r1['product_name']}\n"
            f"### Round 1\n- Pitch: {r1['one_line_pitch']}\n- Gap: {r1['the_gap_and_web_evidence']}\n"
            f"- Freq: {r1['recurring_frequency_proof']}\n- Flow: {r1['exact_product_flow']}\n"
            f"- WTP: {r1['wtp_and_pricing']}\n- MVP: {r1['mvp_stack']}\n- Reg: {r1['regulatory_and_platform_safety']}\n"
            f"- Wedge: {r1['first_1000_users_wedge']}\n\n"
            f"### Round 2 Attacks\n{chr(10).join(attacks_against[s_num])}\n\n"
            f"### Round 3 ({r3['status']})\n- Rebuttal: {r3['rebuttal_to_critics']}\n"
            f"- Changed: {r3['what_changed_and_why']}\n- Updated Pitch: {r3['updated_pitch_summary']}\n"
            f"- Counter-Attack (on {r3['counter_attack_target_senator_number']}): {r3['counter_attack']}"
        )

    # ── ROUND 4: BATCHED ZERO-TRUNCATION CHIEF JUDGE ─────────────────────────
    phase("Round 4: Batched Chief Judge Evaluation")
    judge = agent(
        f"You are the Chief Senate Judge channeling {judge_lens}\n"
        "You will receive all Senators in byte-bounded batches so nothing truncates. "
        "Record strict provisional subscores on earlier batches, then render the full verdict on the final batch.",
        role="Chief Senate Judge",
        type_name="self",
        model="pro",
    )

    batches = pack_byte_bounded_batches(packets)
    for b_idx, sids in enumerate(batches[:-1], start=1):
        chunk = "\n\n========================================\n\n".join(packets[i] for i in sids)
        log(f"Judge Batch {b_idx}/{len(batches)} (Senators {sids}): {len(chunk.encode('utf-8'))} bytes")
        await judge(
            f"Batch {b_idx}: Digest Senators {sids} and record concise provisional scores against:\n{rubric}\n\n{chunk}",
            schema={"type": "string"},
        )

    final_sids = batches[-1]
    final_chunk = "\n\n========================================\n\n".join(packets[i] for i in final_sids)
    log(f"Judge Final Batch {len(batches)}/{len(batches)} (Senators {final_sids}): {len(final_chunk.encode('utf-8'))} bytes")
    verdict = await judge(
        f"FINAL BATCH (Senators {final_sids}):\n\n{final_chunk}\n\n"
        f"Score ALL {n} Senators on:\n{rubric}\n\n"
        "In `full_markdown_verdict`, output: (1) Official 1-N Leaderboard table, (2) Elimination breakdown, "
        "(3) Crowned Winner complete spec + What NOT to Build in v1 + MVP stack + pricing + distribution + 14-day roadmap, "
        "(4) Runner-Up summary, and (5) Quality Gate Check.",
        schema=JUDGE_VERDICT_SCHEMA,
    )

    # ── ROUND 5: GUARANTEED-QUALITY SUDDEN-DEATH GATE ────────────────────────
    sd_round = 0
    while verdict["top_score"] < quality_threshold and sd_round < max_sudden_death:
        sd_round += 1
        phase(f"Round 5.{sd_round}: Sudden-Death Quality Gate (Top Score {verdict['top_score']} < {quality_threshold})")
        flaw_map = {item["senator_id"]: item["flaws_to_fix"] for item in verdict["top3_lethal_flaws"]}
        top_ids = verdict["top3_senator_ids"][:3]
        log(f"Triggering Sudden-Death Rework for Senators {top_ids}...")

        sd_updates = await parallel(
            top_ids,
            lambda sid: senators[sid - 1](
                f"SUDDEN-DEATH QUALITY GATE — Nobody cleared {quality_threshold}/100 yet.\n"
                f"The Judge cut points from you for these exact flaws:\n{flaw_map.get(sid, 'Fix WTP, moat, and operational feasibility.')}\n\n"
                "Execute a ruthless final patch or pivot to eliminate EVERY deduction, cut v1 bloat, and lock in Day 1-2 validation.",
                schema=ROUND3_SCHEMA,
            ),
        )
        sd_digest = "\n\n---\n\n".join(
            f"### Senator {sid} Sudden-Death Upgrade ({upd['status']})\n"
            f"- Changed: {upd['what_changed_and_why']}\n- Final Spec: {upd['updated_pitch_summary']}"
            for sid, upd in zip(top_ids, sd_updates)
        )
        verdict = await judge(
            f"SUDDEN-DEATH RE-JUDGMENT (Attempt {sd_round}):\n\n{sd_digest}\n\n"
            f"Re-score the Top 3 alongside the full field on the 100-pt rubric. "
            f"If still < {quality_threshold}, state honestly which user constraint over-constrained the search.",
            schema=JUDGE_VERDICT_SCHEMA,
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    verdict_file = out_dir / "senate_verdict.md"
    transcript_file = out_dir / "senate_transcript.md"
    verdict_file.write_text(verdict["full_markdown_verdict"], encoding="utf-8")
    transcript_file.write_text("\n\n========================================\n\n".join(packets.values()), encoding="utf-8")
    log(f"Done! Top Score: {verdict['top_score']}/100 | Winner: Senator {verdict['winner_senator_id']} | Saved to {out_dir}")
    print(verdict["full_markdown_verdict"])


await main()
