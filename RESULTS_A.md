# Project A Results — Indian Income-Tax Engine (Rules vs. LLMs)

**Reproduce every number below with a single command:**
```bash
.venv/Scripts/python.exe -m project_a.run_all
# Pass --live-llm to re-execute live Gemini API calls (gemini-3.5-flash-lite)
```

---

## 1. Implementation Comparison Tables (Task 4)

### 1.1 Baseline: FY 2024-25 (AY 2025-26 — Finance (No. 2) Act, 2024)
Test suite: **220 deterministic cases** (37 cross-checked against the official ITD tax calculator) covering every slab cutoff, Sec 87A cliff & marginal relief, HRA 3-way min, Sec 80C/80CCD(1B)/80D/24(b) caps, age brackets (<60, 60–79, 80+), surcharge marginal relief (₹50L/₹1Cr/₹2Cr/₹5Cr), 4% cess, and Sec 288A/288B rounding.  
*(LLM-at-query-time evaluated on a 30-case stratified subset across all 8 categories using `gemini-3.5-flash-lite`; equivalent API cost computed at $0.10 / 1M input tokens and $0.40 / 1M output tokens.)*

| Implementation | Rupee-Exact Accuracy | 10× Determinism | p50 Latency | p95 Latency | Cost / 1k Req | Clause Auditability |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **A. Hand-Coded Rules** (config-driven) | **220/220 (100.0%)** | **10/10** | **0.10 ms** | **0.13 ms** | **$0.0000** | **100.0%** |
| **B. LLM at Query Time** (`gemini-3.5-flash-lite`) | 12/30 (40.0%) *(3 API 503s)* | 10/10 *(consistently wrong)* | 3,570.3 ms | 4,810.0 ms | $0.4128 | 40.0% |
| **C1. LLM-Compiled Rules (Raw, unedited)** | 180/220 (81.82%) | 10/10 | 0.07 ms | 0.14 ms | $0.0000 *(+$0.0024 once)* | 100.0% |
| **C2. LLM-Compiled Rules (Human-reviewed)** | **220/220 (100.0%)** | **10/10** | **0.06 ms** | **0.10 ms** | **$0.0000** *(+$0.0024 once)* | **100.0%** |

### 1.2 Post-Law-Change: FY 2025-26 (AY 2026-27 — Finance Act, 2025)
Test suite: **60 targeted FY 2025-26 cases** (new 7-tier slabs 0–4L–8L–12L–16L–20L–24L+, ₹12L Sec 87A rebate + marginal relief zone, and Old vs. New regime crossovers).

| Implementation | Rupee-Exact Accuracy | 10× Determinism | p50 Latency | p95 Latency | Cost / 1k Req | Clause Auditability |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **A. Hand-Coded Rules** (`fy_2025_26.json`) | **60/60 (100.0%)** | **10/10** | **0.11 ms** | **0.14 ms** | **$0.0000** | **100.0%** |
| **B. LLM at Query Time** (`gemini-3.5-flash-lite`) | **3/20 (15.0%)** *(1 API 503)* | **4/10** *(4 unique outputs!)* | 2,428.6 ms | 3,724.5 ms | $0.4102 | 15.0% |
| **C1. LLM-Compiled Rules (Raw, unedited)** | 54/60 (90.0%) | 10/10 | 0.11 ms | 0.34 ms | $0.0000 *(+$0.0023 once)* | 100.0% |
| **C2. LLM-Compiled Rules (Human-reviewed)** | **60/60 (100.0%)** | **10/10** | **0.07 ms** | **0.10 ms** | **$0.0000** *(+$0.0023 once)* | **100.0%** |

### 1.3 Plain-Language Input Parser Evaluation (Task 3)
Evaluated across **50 free-text descriptions** (20 varied English, 10 Hinglish, 10 incomplete, 10 contradictory) using a **Hybrid architecture** (`gemini-3.5-flash-lite` structured extraction + deterministic Python post-validator):

| Metric | Measured Result |
| :--- | :--- |
| Overall Status Accuracy (`complete` vs `needs_clarification`) | **48/50 (96.0%)** |
| Complete Cases — All Expected Fields Exact (English + Hinglish) | **29/30 (96.7%)** |
| Incomplete & Contradictory Cases — Clarification Recall | **19/20 (95.0%)** |
| False Clarifications (over-cautious on valid complete input) | **1/30** (`NL_003`: asked if home loan was for self-occupied house) |
| Missed Contradiction | **1/20** (`NL_047`: resolved "zero deductions except 80C/NPS" charitably) |
| Latency (p50 / p95) | **2,138.7 ms / 2,871.4 ms** |
| Cost per 1,000 Requests | **$0.2013** |

---

## 2. Task 5 Change Log — Applying Finance Act, 2025 (FY 2025-26)

| Implementation | Time Taken | What Broke | Silent Failures (Wrong Answer, No Error) |
| :--- | :---: | :--- | :--- |
| **A. Hand-Coded Rules** | **~2 mins** | Nothing broke. Added `rules/fy_2025_26.json` (65 lines of JSON); **0 lines of Python changed**. Passed 60/60 on first run. | **0 silent failures.** |
| **B. LLM at Query Time** | **~1 min** (swapped rule text) | 1 transient HTTP 503 error; **accuracy collapsed from 40% → 15%** and **10× determinism collapsed from 10/10 → 4/10**. | **16/20 silent failures!** Examples: on `FY25_015` (₹12.85L gross, ₹10k above ₹12L rebate), expected ₹10,400 with marginal relief, LLM returned **₹62,400** (₹52k overcharge). On `FY25_056`, expected ₹5,38,200, LLM returned **₹8,20,820** (₹2.82L overcharge — parametric memory leaked FY 2024-25 slabs despite FY 2025-26 rules in prompt). |
| **C. LLM-Compiled Rules** | **~8 mins** (10.6s compile + ~7m review/fix) | Raw compiled code passed 54/60 (90%) — nailed all new slabs and ₹12L 87A rebate, but failed all 6 surcharge cases (`FY25_040`–`FY25_045`). | **6/60 silent failures in raw output** (caught by pytest before shipping): (1) Gemini dropped a zero in Indian underscore literals (`5_00_00_00` = ₹50L instead of `5_00_00_000` = ₹5Cr), hitting every taxpayer >₹50L with the 37%/25% top surcharge; (2) marginal relief applied the *new* tier's surcharge rate at the threshold instead of the *prior* tier's rate. |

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
| **Plain-Language Extraction** | **LLM** | Rules/regex cannot reliably parse Hinglish (*"30k mahine ka rent Mumbai me, 80C full"*) or varied phrasing. `gemini-3.5-flash-lite` achieved **96.7% field-exact extraction** at **$0.20 / 1k requests** ($20 for 100k users). |
| **Missing-Field & Contradiction Gate** | **Hybrid** (LLM signals + **Rule** invariants) | Deterministic rules enforce hard invariants (`basic + hra <= gross`, `age >= 60`, HRA requires basic+rent+city, no silent defaults), yielding **95.0% clarification recall** and preventing silent guessing even when the LLM overlooks a contradiction. |
| **Tax Computation & Regime Recommendation** | **Rule** (Hand-coded config-driven engine) | **100.0% rupee-exact** across all 280 test cases (FY 24-25 + FY 25-26), **10/10 deterministic**, **0.10 ms p50 latency** (35,000× faster than LLM query-time), **$0.00 compute cost**, and **100% clause-level auditability**. LLM-at-query-time failed 60%–85% of cases with silent errors up to ₹2.82L and 4/10 determinism. |
| **Audit Trail & Clause Citation** | **Rule** | Every deduction, slab, rebate, marginal relief, surcharge, and cess step emits an immutable `TraceStep` directly from the executing rule config — zero hallucinated citations, legally auditable to the rupee. |
| **Annual Budget / Law Updates** | **Hybrid** (LLM-assisted drafting + **Rule** config + **Human/Test Gate**) | Config-driven rules absorbed Finance Act 2025 in **~2 minutes with 0 Python changes** and **0 silent failures**. For structural law changes (new deduction types or formulas), an LLM can draft candidate rule diffs/tests offline (like Implementation C, costing ~$0.002 once), but **never** ships without human review and 100% pass on ITD-verified regression tests. |

### 3.3 Scale Economics at 100,000 Users
Assuming 100,000 salaried users averaging 1.5 turns each (150,000 requests/season):
- **LLM at Query Time (rejected):** ~$62 API cost + ~3.5s latency + **60–85% wrong tax filings** (unacceptable legal/reputational liability) + 503 outage risk during July filing spikes.
- **Proposed Hybrid Architecture:**
  - Extraction + clarification (LLM): `150k × $0.000201 = ~$30.20` total season LLM spend.
  - Tax calculation (Rule engine): `$0.00` LLM spend, `<0.2 ms` CPU time (~15 CPU-seconds total for 150k calculations; easily served by a single small container with zero external dependency).
  - Bonus: Users who prefer a structured form bypass the LLM entirely (`$0` cost, `<1 ms` latency).

### 3.4 Keeping It Correct Through the Next Budget (Finance Act 2026+)
1. **Immutable Per-FY Rule Versioning:** Never mutate `fy_2024_25.json` or `fy_2025_26.json`. Every Finance Act adds a new `rules/fy_YYYY_YY.json` + official text snapshot in `docs/`, so historical/revised returns remain exact.
2. **Test-First Budget Pipeline:** Within 24 hours of the Finance Bill / Finance Act gazette:
   - Author ≥50 boundary test cases around every modified slab, rebate cliff, marginal relief zone, and surcharge threshold, and cross-check ≥15 against the official ITD calculator once live.
   - Update `rules/fy_YYYY_YY.json` (or use `compile_rules.py` to draft structural changes), then block deployment in CI unless **100% of historical + new-FY tests pass** and **100% of audit traces reconcile**.
3. **Shadow / Canary Guard:** Keep the previous FY engine untouched for prior-year queries, enforce explicit `financial_year` selection in the parser (never silently default across Budget boundaries), and log all parser clarifications to catch newly introduced phrasing (e.g., new section names) within days of Budget announcements.
