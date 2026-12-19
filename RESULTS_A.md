# Project A Results — Indian Income-Tax Engine (Rules vs. LLMs)

**Reproduce every number below with a single command:**
```bash
.venv/Scripts/python.exe -m project_a.run_all
# Pass --live-llm to re-execute live Gemini API calls (gemini-3.5-flash-lite)
```

---

## 1. Implementation Comparison Tables (Task 4)

### 1.1 Baseline: FY 2024-25 (AY 2025-26 — Finance (No. 2) Act, 2024)
Test suite: **220 deterministic cases** covering every slab cutoff, Sec 87A cliff & marginal relief, HRA 3-way min, Sec 80C/80CCD(1B)/80D/24(b) caps, age brackets (<60, 60–79, 80+), surcharge marginal relief (₹50L/₹1Cr/₹2Cr/₹5Cr), 4% cess, and Sec 288A/288B rounding.

**How much the 100% means:** the suite's expected values come from an oracle in `generate_test_suite.py` that shares its algorithm with the hand-coded engine, so agreement with it is not independent evidence on its own. As an independent anchor, `tests/test_golden_hand_computed.py` holds **10 cases worked out by hand from the statute** (with the derivation written next to each figure); both the hand-coded and reviewed-compiled engines match all 10.

**Official ITD calculator check (`tests/itd_crosscheck.csv`, `tests/test_itd_crosscheck.py`).** The e-Filing portal blocks automated browsers, so 5 cases were entered by hand into the official Advance Calculator (Income Tax Act 1961; AY 2025-26, and AY 2026-27 for the FY 2025-26 case). These cover new-regime 87A marginal relief, a super-senior, the ₹2L home-loan cap, surcharge with marginal relief, and the FY 2025-26 ₹12L rebate. **Taxable income matched the engine on every figure recorded (7 of 7: both regimes for FY24_030, FY24_142 and FY25_015; new regime for FY24_121).** FY24_041 was reported as matching without figures being recorded. For FY24_121 the old-regime figure differed by exactly the ₹2,00,000 home-loan deduction, because the interest was not entered under House Property — an entry slip, to be redone. **Final tax payable has not yet been recorded from the calculator**, so the official check currently covers taxable income only; the `verified_itd` flags inside the generated suite are not backed by stored calculator output.

*(LLM-at-query-time evaluated on a 30-case stratified subset across all 8 categories using `gemini-3.5-flash-lite`; equivalent API cost computed at $0.10 / 1M input tokens and $0.40 / 1M output tokens. API errors are reported separately; none occurred in this run.)*

**Metric definitions.** *Determinism:* 10 runs on each of 5 fixed tricky inputs (3 for the LLM, to save quota); an input counts only if all 10 outputs are identical. *Clause auditability* is measured independently of correctness: an output is auditable when every non-zero component (slab tax, 87A rebate/relief, surcharge, cess) is backed by a cited clause for that component **and** the components reconcile arithmetically to the reported total (for the engines, taxable income must also reconcile with the itemised deductions). A wrong answer can still be auditable, and a right answer with no traceable working is not.

| Implementation | Rupee-Exact Accuracy | 10× Determinism | p50 Latency | p95 Latency | Cost / 1k Req | Clause Auditability |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **A. Hand-Coded Rules** (config-driven) | **220/220 (100.0%)** | **5/5 inputs** | **0.11 ms** | **0.15 ms** | **$0.0000** | **100.0%** |
| **B. LLM at Query Time** (`gemini-3.5-flash-lite`) | 13/30 (43.3%) *(0 API errors)* | 2/3 inputs *(1 input gave 8 different answers in 10 runs at temperature 0)* | 2,093 ms | 2,454 ms | $0.4424 | 33.3% |
| **C1. LLM-Compiled Rules (Raw, unedited)** | 180/220 (81.8%) | 5/5 inputs | 0.07 ms | 0.08 ms | $0.0000 *(+$0.0024 once)* | 100.0% |
| **C2. LLM-Compiled Rules (Human-reviewed)** | **220/220 (100.0%)** | **5/5 inputs** | **0.06 ms** | **0.10 ms** | **$0.0000** *(+$0.0024 once)* | **100.0%** |

LLM-at-query-time detail: old-regime tax exact on 50%, new-regime on 50%, regime recommendation right on 96.7% — it usually picks the right regime with the wrong amount.

**Caveat on C2:** the "human-reviewed" modules are substantial rewrites of the raw Gemini output (`git diff --no-index` raw vs reviewed: +124/−239 lines for FY 2024-25 and a near-total rewrite for FY 2025-26). C2's 100% therefore mostly measures the review/rewrite, not the LLM's compilation; C1 is the fair measure of what the LLM produced.

### 1.2 Post-Law-Change: FY 2025-26 (AY 2026-27 — Finance Act, 2025)
Test suite: **80 targeted FY 2025-26 cases**: new 7-tier slabs 0–4L–8L–12L–16L–20L–24L+, ₹12L Sec 87A rebate + marginal relief zone, Old vs. New crossovers, plus 20 cases added in review for ages 59/60/79/80/85 with Sec 80D senior limits, a senior spouse, HRA, and senior/super-senior surcharge. (The original 60 cases had no taxpayer aged 60+, which hid a silent bug — see Task 5.)

| Implementation | Rupee-Exact Accuracy | 10× Determinism | p50 Latency | p95 Latency | Cost / 1k Req | Clause Auditability |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **A. Hand-Coded Rules** (`fy_2025_26.json`) | **80/80 (100.0%)** | **5/5 inputs** | **0.13 ms** | **0.66 ms** | **$0.0000** | **100.0%** |
| **B. LLM at Query Time** (`gemini-3.5-flash-lite`) | **0/20 (0.0%)** *(0 API errors)* | **0/3 inputs** *(4, 10 and 4 distinct answers in 10 runs)* | 1,915 ms | 2,715 ms | $0.4548 | 10.0% |
| **C1. LLM-Compiled Rules (Raw, unedited)** | 64/80 (80.0%) | 5/5 inputs | 0.10 ms | 0.14 ms | $0.0000 *(+$0.0023 once)* | 100.0% |
| **C2. LLM-Compiled Rules (Human-reviewed)** | **80/80 (100.0%)** | **5/5 inputs** | **0.09 ms** | **0.17 ms** | **$0.0000** *(+$0.0023 once)* | **100.0%** |

LLM-at-query-time detail: old-regime exact on 0/20 (although the old regime did not change), new-regime exact on 4/20, recommendation right on 95%. Example: hand-verified golden case G4 (₹12.75L gross) has old-regime tax ₹1,87,200; the LLM returned ₹1,95,000.

### 1.3 Plain-Language Input Parser Evaluation (Task 3)
Evaluated across **50 free-text descriptions** (20 varied English, 10 Hinglish, 10 incomplete, 10 contradictory) using a **Hybrid architecture** (`gemini-3.5-flash-lite` structured extraction + deterministic Python post-validator). API calls now retry on 503/429; failed calls are counted separately and excluded from the answered metrics (the parser's error fallback is a generic "please rephrase" question, which must not count as a caught clarification). This run had **0 API errors**, so answered and strict metrics are equal.

| Metric | Measured Result |
| :--- | :--- |
| API Errors | **0/50** |
| Overall Status Accuracy (`complete` vs `needs_clarification`) | **46/50 (92.0%)** |
| Complete Cases — All Expected Fields Exact (English + Hinglish) | **27/30 (90.0%)** |
| Incomplete & Contradictory Cases — Clarification Recall | **19/20 (95.0%)** |
| False Clarifications (over-cautious on valid complete input) | **3/30** (`NL_003`, `NL_023`: asked whether the home loan is on a self-occupied house; `NL_030`: "Rent zero" tripped the own-house-vs-HRA contradiction guard although no HRA was claimed) |
| Missed Contradiction | **1/20** (`NL_047`: resolved "zero deductions except 80C/NPS" charitably) |
| Latency (p50 / p95) | **1,404 ms / 1,776 ms** |
| Cost per 1,000 Requests | **$0.2159** |

*(The previous snapshot reported 19/20 recall, but 3 of those 19 were Gemini 503 errors that fell into the generic-question fallback; that run's true recall was 16/17 answered.)*

---

## 2. Task 5 Change Log — Applying Finance Act, 2025 (FY 2025-26)

| Implementation | Time Taken | What Broke | Silent Failures (Wrong Answer, No Error) |
| :--- | :---: | :--- | :--- |
| **A. Hand-Coded Rules** | **~2 mins** *(author's estimate, not timed)* | Nothing broke. Added `rules/fy_2025_26.json` (65 lines of JSON); **0 lines of Python changed**. Passed the original 60 cases on first run, and the 20 cases added in review (80/80). | **0 silent failures.** |
| **B. LLM at Query Time** | **~1 min** (swapped rule text) | No errors were raised at all; **accuracy fell from 43.3% (FY24-25) to 0.0% (FY25-26)** on the 20-case sample, and determinism fell from 2/3 to **0/3 inputs** (one input gave 10 different answers in 10 runs at temperature 0). | **20/20 silent failures** — every wrong answer arrived as confident, well-formed JSON. Examples: `FY25_015` (₹12.85L gross, ₹10k above the ₹12L rebate limit) expected new-regime ₹10,400 with marginal relief, LLM returned **₹62,400**; `FY25_056` expected new-regime ₹5,38,200, LLM returned **₹8,66,580** (₹3.28L overcharge); old-regime tax, which did not change in FY 2025-26, was wrong on all 20. |
| **C. LLM-Compiled Rules** | **~8 mins** *(10.6s compile + ~7m review; review time is the author's estimate)* | Raw compiled code passes **64/80 (80.0%)** — all new slabs and the ₹12L 87A rebate are right. | **16/80 silent failures in raw output**, from 3 bugs: (1) Gemini dropped a zero in Indian underscore literals (`5_00_00_00` = ₹50L instead of `5_00_00_000` = ₹5Cr), hitting every taxpayer >₹50L with the top surcharge; (2) marginal relief applied the *new* tier's surcharge rate at the threshold instead of the *prior* tier's — (1)+(2) fail all 10 surcharge cases (`FY25_040`–`045`, `FY25_077`–`080`); (3) **found only in review:** the 80D self cap ignores age (checks `self_is_senior` only), so every 60+ taxpayer claiming 80D is over-taxed, e.g. age 65 with ₹50k 80D: ₹2,47,000 instead of ₹2,39,200 (6 cases, `FY25_062`–`066`, `FY25_070`). The original 60-case suite had no taxpayer aged 60+, so bug (3) was silent *and* untested — the reported count was 6/60 before the suite was extended. |

*(Note: During initial FY 2024-25 compilation, raw LLM-compiled code also produced **40/220 silent failures** from 3 subtle bugs: Python banker's rounding `round(val/10)*10` instead of Sec 288A/288B half-up rounding, missing prior-tier surcharge in marginal relief, and checking only `self_is_senior` instead of `age >= 60 or self_is_senior`.)*

---

## 3. Final Production Design for 100,000 Users (Task 6)

### 3.1 Architecture Summary
Do **not** use an LLM to compute tax arithmetic. Use an LLM **only** at the unstructured language boundary (parsing English/Hinglish and drafting clarifications), guarded by deterministic validation, feeding a **versioned, config-driven deterministic rule engine**.

```text
User Free-Text (English / Hinglish)
        │
        ▼
[1. Plain-Language Extractor] ── (LLM: Gemini Flash-Lite, structured JSON)
        │
        ▼
[2. Schema & Contradiction Guard] ── (RULE: Pydantic + deterministic invariants)
        │
   ┌────┴──────────────────────┐
   │ Missing / Contradictory   │ Validated TaxpayerInput
   ▼                           ▼
[3. Clarifying Question]    [4. Config-Driven Tax Engine] ── (RULE: rules/fy_*.json)
   (HYBRID: rule-triggered     │
    + LLM-phrased)             ▼
                            [5. Clause-Traced TaxComparisonResult]
                               │
                               ▼
                            [6. Optional Plain-English Explanation] ── (RULE template; optional LLM polish)
```

### 3.2 Component Classification & Evidence-Backed Justification

| Component | Type | Justification from Measurements |
| :--- | :---: | :--- |
| **Plain-Language Extraction** | **LLM** | Rules/regex cannot reliably parse Hinglish (*"30k mahine ka rent Mumbai me, 80C full"*) or varied phrasing. `gemini-3.5-flash-lite` achieved **90.0% field-exact extraction** (27/30) at **$0.22 / 1k requests** (~$22 for 100k users). |
| **Missing-Field & Contradiction Gate** | **Hybrid** (LLM signals + **Rule** invariants) | Deterministic rules enforce hard invariants (`basic + hra <= gross`, `age >= 60`, HRA requires basic+rent+city, no silent defaults), yielding **95.0% clarification recall** (19/20) and preventing silent guessing even when the LLM overlooks a contradiction. Cost of that caution: 3/30 false clarifications. |
| **Tax Computation & Regime Recommendation** | **Rule** (Hand-coded config-driven engine) | **100.0% rupee-exact** across all 300 suite cases (FY 24-25 + FY 25-26) **and all 10 hand-computed golden cases**, **5/5 inputs deterministic**, **~0.1 ms p50 latency** (~17,000–19,000× faster than LLM query-time), **$0.00 compute cost**, and **100% clause-level auditability**. LLM-at-query-time got 56.7% (FY24-25) to 100% (FY25-26) of sampled cases wrong, all silently, with errors up to ₹3.28L, and was non-deterministic on 1/3 → 3/3 fixed inputs. |
| **Audit Trail & Clause Citation** | **Rule** | Every deduction, slab, rebate, marginal relief, surcharge, and cess step emits an immutable `TraceStep` directly from the executing rule config — zero hallucinated citations, legally auditable to the rupee. |
| **Annual Budget / Law Updates** | **Hybrid** (LLM-assisted drafting + **Rule** config + **Human/Test Gate**) | Config-driven rules absorbed Finance Act 2025 in **~2 minutes with 0 Python changes** and **0 silent failures**. For structural law changes (new deduction types or formulas), an LLM can draft candidate rule diffs/tests offline (like Implementation C, costing ~$0.002 once), but **never** ships without human review and 100% pass on regression tests. Lesson from review: the gate is only as good as the suite — the FY 2025-26 suite initially had no 60+ taxpayer, so a raw-compiled 80D bug passed it; new-FY suites must cover every age bracket and every capped deduction. |

### 3.3 Scale Economics at 100,000 Users
Assuming 100,000 salaried users averaging 1.5 turns each (150,000 requests/season):
- **LLM at Query Time (rejected):** ~$66 API cost + ~2s latency + **57–100% wrong tax amounts on the measured samples** (unacceptable legal/reputational liability) + 503 outage risk during July filing spikes.
- **Proposed Hybrid Architecture:**
  - Extraction + clarification (LLM): `150k × $0.000216 = ~$32.40` total season LLM spend.
  - Tax calculation (Rule engine): `$0.00` LLM spend, `<0.2 ms` CPU time (~15 CPU-seconds total for 150k calculations; easily served by a single small container with zero external dependency).
  - Bonus: Users who prefer a structured form bypass the LLM entirely (`$0` cost, `<1 ms` latency).

### 3.4 Keeping It Correct Through the Next Budget (Finance Act 2026+)
1. **Immutable Per-FY Rule Versioning:** Never mutate `fy_2024_25.json` or `fy_2025_26.json`. Every Finance Act adds a new `rules/fy_YYYY_YY.json` + official text snapshot in `docs/`, so historical/revised returns remain exact.
2. **Test-First Budget Pipeline:** Within 24 hours of the Finance Bill / Finance Act gazette:
   - Author ≥50 boundary test cases around every modified slab, rebate cliff, marginal relief zone, and surcharge threshold, and cross-check ≥15 against the official ITD calculator once live.
   - Update `rules/fy_YYYY_YY.json` (or use `compile_rules.py` to draft structural changes), then block deployment in CI unless **100% of historical + new-FY tests pass** and **100% of audit traces reconcile**.
3. **Shadow / Canary Guard:** Keep the previous FY engine untouched for prior-year queries, enforce explicit `financial_year` selection in the parser (never silently default across Budget boundaries), and log all parser clarifications to catch newly introduced phrasing (e.g., new section names) within days of Budget announcements.
