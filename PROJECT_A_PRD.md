# PRD: Project A — Indian Income-Tax Engine (Rules vs. LLMs)

**Assignment:** Fire AI — Rules vs. LLMs Take-Home Assignment  
**Language & Runtime:** Python 3.10+  
**LLM Provider:** Google Gemini (Free Tier)  
**Deliverables:** `project_a/`, `RESULTS_A.md`, plus Project A entries in `DECISION_MATRIX.md` and `AI_USAGE.md`

---

## 1. Objective & Problem Statement

Build a service for salaried individuals in India that takes a user's situation in **plain language** (including Hinglish, incomplete, or contradictory statements) and outputs:
1. Exact income tax owed under the **Old Tax Regime** (rupee-exact).
2. Exact income tax owed under the **New Tax Regime** (rupee-exact).
3. A clear **regime recommendation** (which saves more money and by how much).
4. A **clause-level audit trail** showing which exact Income Tax Act provision produced every rupee.

The core goal is **empirical comparison**, not maximizing AI usage: build the exact same calculator **three different ways** (hand-coded rules, LLM at query time, LLM-compiled rules), measure them rigorously, stress-test all three against a real tax law change (FY 2024-25 → FY 2025-26), and defend a production architecture for 100,000 users using hard measurements.

---

## 2. Scope & Domain Specification

### 2.1 In-Scope (Salary Income Only)
Use **official sources only** (Income Tax Department / Finance Act 2024 for baseline; Finance Act 2025 for the law-change phase; ITD official tax calculator for verification).

| Component | Old Regime | New Regime (Sec 115BAC) | Official Reference |
| :--- | :--- | :--- | :--- |
| **Age Brackets** | `<60` (₹2.5L), `60–79` Senior (₹3L), `80+` Super Senior (₹5L) | Age-neutral slabs | Finance Act 2024 / 2025 |
| **Standard Deduction** | ₹50,000 | ₹75,000 (FY 24-25 & FY 25-26) | Sec 16(ia) |
| **HRA Exemption** | Min of: (1) Actual HRA, (2) Rent − 10% of (Basic + DA), (3) 50% Metro / 40% Non-Metro of (Basic + DA) | Not allowed | Sec 10(13A) |
| **Section 80C** | Up to ₹1,50,000 (EPF, PPF, ELSS, LIC, etc.) | Not allowed | Sec 80C |
| **Section 80CCD(1B)** | Additional up to ₹50,000 (NPS) | Not allowed | Sec 80CCD(1B) |
| **Section 80D** | Self/family: ₹25k (₹50k if senior) + Parents: ₹25k (₹50k if senior) | Not allowed | Sec 80D |
| **Home-Loan Interest** | Up to ₹2,00,000 (self-occupied property) | Not allowed | Sec 24(b) |
| **Section 87A Rebate** | Taxable income ≤ ₹5,00,000 → rebate up to ₹12,500 | **FY 24-25:** ≤ ₹7,00,000 (up to ₹25,000) + marginal relief<br>**FY 25-26:** ≤ ₹12,00,000 (up to ₹60,000) + marginal relief | Sec 87A |
| **Surcharge + Marginal Relief** | >₹50L: 10%, >₹1Cr: 15%, >₹2Cr: 25%, >₹5Cr: 37% (with marginal relief) | >₹50L: 10%, >₹1Cr: 15%, >₹2Cr: 25% max cap (with marginal relief) | Finance Act First Schedule |
| **Health & Education Cess** | 4% on (Tax after rebate + Surcharge) | 4% on (Tax after rebate + Surcharge) | Finance Act |
| **Rounding** | Taxable income rounded to nearest ₹10 (Sec 288A); final tax rounded to nearest ₹10 (Sec 288B) — verify against ITD calculator | Same | Sec 288A / 288B |

### 2.2 Tax Slabs Baseline vs. Law Change
- **FY 2024-25 (Baseline — Finance Act 2024):**
  - *New Regime:* 0–3L (0%), 3–7L (5%), 7–10L (10%), 10–12L (15%), 12–15L (20%), >15L (30%).
  - *Old Regime (<60):* 0–2.5L (0%), 2.5–5L (5%), 5–10L (20%), >10L (30%).
- **FY 2025-26 (Law Change — Finance Act 2025, Task 5):**
  - *New Regime:* 0–4L (0%), 4–8L (5%), 8–12L (10%), 12–16L (15%), 16–20L (20%), 20–24L (25%), >24L (30%); Section 87A rebate expanded to taxable income ≤ ₹12,00,000 (up to ₹60,000) with marginal relief.
  - *Old Regime:* Unchanged.

### 2.3 Out of Scope
- Capital gains (STCG/LTCG), business/freelance income, rental income from let-out property, crypto/VDA, dividend/interest income, professional tax, employer NPS 80CCD(2) (unless explicitly excluded/documented as zero).

---

## 3. Core System Components

### 3.1 Shared Data Contracts (`schemas.py`)
All three calculator implementations must accept the **exact same input schema** and return the **exact same output schema** so benchmarks are apples-to-apples:
- **`TaxpayerInput`**: `financial_year`, `age`, `gross_salary`, `basic_plus_da`, `hra_received`, `annual_rent_paid`, `is_metro_city`, `section_80c`, `section_80ccd_1b`, `section_80d_self`, `self_is_senior`, `section_80d_parents`, `parents_are_senior`, `home_loan_interest_self_occupied`.
- **`TaxBreakdown`**: `regime`, `gross_salary`, `deductions` (itemized), `taxable_income`, `slab_tax`, `rebate_87a`, `rebate_marginal_relief`, `surcharge`, `surcharge_marginal_relief`, `cess`, `total_tax`, `trace` (list of `{step, clause_ref, amount, formula}`).
- **`TaxComparisonResult`**: `old_regime: TaxBreakdown`, `new_regime: TaxBreakdown`, `recommended_regime`, `savings`.

### 3.2 Plain-Language Input Parser (`parser.py`)
- Accepts messy free-text (English, Hinglish, shorthand like `"15 LPA"`, `"25k/mo rent in BLR"`, incomplete or contradictory statements).
- Outputs either:
  - A validated `TaxpayerInput` object, **OR**
  - A `ClarificationNeeded` response with specific, targeted follow-up questions explaining what is missing or contradictory (e.g., *"You mentioned paying ₹20,000 rent but also said you live in your own house — could you clarify?"*).
- **Hard Rule:** Never silently guess critical missing inputs (like salary, rent/basic split when claiming HRA, or age when near senior thresholds).

### 3.3 The Three Calculator Implementations
1. **Implementation A — Hand-Coded Rules (`engines/hand_coded.py`)**
   - Deterministic Python engine driven by structured FY config (`rules/fy_2024_25.json` / `fy_2025_26.json`) + explicit calculation functions.
   - Emits a full clause-by-clause audit trace on every calculation.
2. **Implementation B — LLM at Query Time (`engines/llm_query.py`)**
   - On every request, feeds the official rule text (cleanly extracted from Finance Act / ITD docs) + the user's `TaxpayerInput` to Gemini (structured JSON output) and asks it to compute both regimes and return the breakdown.
   - Tracks token usage, latency, and API cost per request.
3. **Implementation C — LLM-Compiled Rules (`engines/llm_compiled.py`)**
   - **Compile step (offline, run once per FY):** Feed the official rule text + `schemas.py` contract to Gemini and prompt it to generate an executable Python rules module (`compiled_fy_2024_25.py`).
   - **Review step (human-in-the-loop):** Inspect generated code, run the test suite, log any bugs found and fixes made.
   - **Runtime:** Executes purely in Python with **zero LLM calls**.

### 3.4 Benchmark & Evaluation Harness (`evaluate.py`)
A single command (e.g., `python -m project_a.evaluate`) reproduces all reported metrics:
- **Rupee-exact accuracy** across the 200+ test cases (and exact match % on the 30+ ITD-verified cases).
- **Determinism:** 10 repeated runs on a fixed set of inputs — % of identical outputs.
- **Latency:** p50 / p95 milliseconds per request.
- **Cost per 1,000 requests:** Computed from actual token counts × Gemini pricing (even on free tier, calculate equivalent API cost so production scaling is realistic).
- **Auditability:** Automated check that `sum(trace steps) == total_tax` and every rupee links to a valid statutory clause.
- **Parser evaluation:** Accuracy on clean/Hinglish cases + precision/recall on asking clarifying questions for incomplete/contradictory inputs.

---

## 4. Phased Implementation Plan

> **Suggested Time Allocation:** Since the total assignment window is **2 calendar days** for both Project A and Project B, aim to complete Project A in **~1 day (8–10 focused hours)**.

### Phase 0: Environment & Official Source Gathering (45 mins)
- **Actions:**
  - Set up Python 3.10+ virtualenv, `pyproject.toml` / `requirements.txt` (`pydantic`, `pytest`, `google-genai`, `python-dotenv`).
  - Configure Gemini API key (free tier) via `.env`.
  - Collect and save clean text excerpts of official ITD / Finance Act 2024 & 2025 provisions in `project_a/docs/` (so LLM prompts and audit citations reference exact official clauses).
- **Exit Criteria:** Smoke test calling Gemini succeeds; official rule texts for FY 2024-25 and FY 2025-26 are saved locally.

### Phase 1: Shared Schemas & Test Suite First (2 hours)
- **Actions:**
  - Define `TaxpayerInput`, `TaxBreakdown`, `TaxComparisonResult`, and `ClarificationNeeded` in `schemas.py`.
  - Build **200+ deterministic test cases** (`tests/cases_fy24_25.json`) covering:
    - Every slab boundary (±₹1, ±₹10, ±₹100).
    - Section 87A rebate cliff and marginal relief zone (₹7,00,000 → ₹7,27,777 in New Regime; ₹5,00,000 in Old Regime).
    - HRA exemption edge cases (metro vs. non-metro, rent < 10% basic, zero HRA).
    - Deductions capped at limits (80C > ₹1.5L, 80CCD(1B) > ₹50k, 80D combinations for senior/non-senior self & parents, home loan > ₹2L).
    - Age brackets (<60, 60, 79, 80+).
    - Surcharge thresholds + marginal relief zones (₹50L, ₹1Cr, ₹2Cr, ₹5Cr) in both regimes.
  - Cross-check **at least 30 representative cases** against the **official Income Tax Department calculator** and tag them (`verified_itd: true`).
  - Author **50 plain-language user descriptions** (`tests/nl_cases.json`):
    - ~20 clean/varied English descriptions
    - ~10 Hinglish descriptions (e.g., *"Meri salary 18L hai, 20k mahine ka rent deta hu Pune me..."*)
    - ~10 incomplete descriptions (missing salary, missing rent/basic for HRA, missing parents' age for 80D)
    - ~10 contradictory descriptions (e.g., claiming HRA while living in own home, 80D senior citizen claim for age 30).
- **Exit Criteria:** `cases_fy24_25.json` (≥200 cases, ≥30 ITD-verified) and `nl_cases.json` (50 cases) exist and are schema-validated.

### Phase 2: Implementation A — Hand-Coded Rules Engine (1.5 hours)
- **Actions:**
  - Implement config-driven FY 2024-25 tax rules + Python engine in `engines/hand_coded.py`.
  - Attach clause-level audit traces to every deduction, slab, rebate, marginal relief, surcharge, and cess step.
  - Run against all 200+ test cases until **100% rupee-exact accuracy** is achieved.
- **Exit Criteria:** `pytest` passes 200/200 cases with 0 rupee discrepancy and 100% trace reconciliation.

### Phase 3: Implementation B — LLM at Query Time (1.5 hours)
- **Actions:**
  - Build `engines/llm_query.py` using Gemini with structured JSON output (`response_schema`), passing official FY 2024-25 rule text + `TaxpayerInput`.
  - Add rate-limit handling (backoff/throttling for Gemini free tier) and response caching (optional for re-runs, disabled during determinism test).
  - Run across the test suite (or stratified subset if free-tier RPM limits require batching—aim for full 200 cases with throttling) + run **10× repetition** on fixed test cases to measure determinism.
- **Exit Criteria:** Metrics logged (accuracy, determinism, p50/p95 latency, token cost per 1,000 requests, failure modes like arithmetic/marginal-relief errors).

### Phase 4: Implementation C — LLM-Compiled Rules (1 hour)
- **Actions:**
  - Write `compile_rules.py`: sends the official FY 2024-25 rule text + `schemas.py` to Gemini once, prompting it to output a self-contained Python module (`compiled_fy_2024_25.py`).
  - Save the raw unedited LLM output (`compiled_fy_2024_25_raw.py`) to record exact initial accuracy and bugs caught during review.
  - Review and fix any edge-case bugs (e.g., marginal relief, rounding) into `compiled_fy_2024_25.py` and log what needed human intervention.
  - Run the compiled module against all 200+ test cases + 10× determinism test.
- **Exit Criteria:** Both raw-compiled and human-reviewed accuracy documented; reviewed module runs offline with 0 LLM calls.

### Phase 5: Plain-Language Input Parser (1.5 hours)
- **Actions:**
  - Build `parser.py` using Gemini structured extraction to map free-text → `TaxpayerInput` + `missing_fields` + `contradictions` + `clarifying_questions`.
  - Add deterministic post-validation rules (e.g., catching `lives_in_own_house == True and rent_paid > 0`, negative numbers, age vs. senior flag mismatch) so contradictions are caught reliably even if the LLM misses them.
  - Evaluate on all 50 plain-language test cases (extraction accuracy on complete cases + clarification accuracy on incomplete/contradictory cases).
- **Exit Criteria:** High extraction accuracy on English/Hinglish; zero silent guessing on incomplete/contradictory cases.

### Phase 6: The Law Changes — FY 2025-26 Upgrade (1.5 hours)
- **Actions:**
  - Create FY 2025-26 test cases (`tests/cases_fy25_26.json`) focusing on new-regime slabs (0–4L, 4–8L, etc.), ₹12L Section 87A rebate, and ₹12L–₹12.75L marginal relief zone (verify against official FY 25-26 calculator/rules).
  - **Time yourself** applying FY 2025-26 changes to all 3 implementations:
    - *Hand-coded:* Add `fy_2025_26.json` config (and any rebate/marginal relief logic tweak).
    - *LLM at query time:* Swap the rule text prompt to Finance Act 2025.
    - *LLM-compiled:* Re-run `compile_rules.py` on Finance Act 2025 text, review, and test.
  - Explicitly log for each: **time taken**, **what broke**, and **silent failures** (e.g., LLM hallucinating old FY 24-25 ₹7L rebate from training weights despite FY 25-26 text in prompt!).
- **Exit Criteria:** Complete Task 5 change log with concrete examples of silent failures.

### Phase 7: Measurement Report & Final Architecture Design (1 hour)
- **Actions:**
  - Build single-command runner `python -m project_a.run_all` that executes tests, benchmarks, and outputs summary tables.
  - Write `RESULTS_A.md` containing:
    1. Full comparison table (Accuracy, Determinism 10×, Latency, Cost/1k, Auditability).
    2. Plain-language parser evaluation results.
    3. Task 5 FY 2025-26 change log (time, breakages, silent failures).
    4. **Final Design (max 2 pages)** for 100,000 users:
       - Component-by-component architecture diagram/table labelled `rule`, `LLM`, or `hybrid` (e.g., *NL Extraction = Hybrid [LLM + deterministic validator]*, *Clarification Dialog = Hybrid*, *Tax Calculation = Deterministic Rule Engine*, *Law Updates = LLM-Assisted Compilation + Human Review + Regression Gate*).
       - Every choice justified with measured numbers.
       - Budget-update workflow to guarantee correctness through the next Finance Act.
  - Add Project A rows to `DECISION_MATRIX.md` and log real AI mistakes caught in `AI_USAGE.md`.
- **Exit Criteria:** One command reproduces every number in `RESULTS_A.md`; you can walk through and live-edit every file in the codebase.

---

## 5. Proposed Repository Structure

```text
fireai/
├── project_a/
│   ├── __init__.py
│   ├── schemas.py                # Shared Pydantic input/output/trace models
│   ├── parser.py                 # Plain-language -> TaxpayerInput / Clarifications
│   ├── docs/                     # Official ITD & Finance Act 2024/2025 rule excerpts
│   ├── rules/
│   │   ├── fy_2024_25.json       # Hand-coded config (baseline)
│   │   └── fy_2025_26.json       # Hand-coded config (law change)
│   ├── engines/
│   │   ├── hand_coded.py         # Implementation A
│   │   ├── llm_query.py          # Implementation B
│   │   ├── compile_rules.py      # Offline compiler for Implementation C
│   │   ├── compiled_fy_2024_25.py
│   │   └── compiled_fy_2025_26.py
│   ├── tests/
│   │   ├── cases_fy24_25.json    # 200+ test cases (30+ ITD verified)
│   │   ├── cases_fy25_26.json    # FY 2025-26 law-change test cases
│   │   └── nl_cases.json         # 50 plain-language / Hinglish / messy inputs
│   ├── evaluate.py               # Benchmark runner (accuracy, determinism, latency, cost)
│   └── run_all.py                # Single-command entrypoint for Project A
├── RESULTS_A.md
├── DECISION_MATRIX.md
└── AI_USAGE.md
```

---

## 6. Key Risks & Interview Prep Notes

- **Silent Failure Trap (Biggest Insight for the Interview):** LLMs trained on prior years often suffer from *parametric memory interference* — even when given FY 2025-26 rules in the prompt, they can silently revert to FY 2024-25 slabs or miscalculate Section 87A/surcharge marginal relief without raising any error. Measuring and highlighting this directly answers what Fire AI is testing.
- **Gemini Free-Tier Rate Limits:** Batch/throttle `llm_query.py` cleanly and save raw run logs so you don't burn quota unnecessarily while iterating.
- **Live-Coding Readiness:** Be ready in the 60-minute interview to add a new deduction (e.g., Section 80CCD(2) or a new slab threshold) or change a surcharge cap live in `hand_coded.py` / `rules/*.json` and explain why your parser + validator catches contradictions.
