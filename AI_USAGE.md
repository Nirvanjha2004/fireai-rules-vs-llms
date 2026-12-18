# AI Usage Note

## Tools Used & Purpose
- **Coding Agent (Antigravity / Gemini):** Assisted with scaffolding `project_a/` modules, Pydantic schemas, pytest harnesses, and benchmark runners.
- **Google Gemini API (`gemini-3.5-flash-lite`, Free Tier):** Used inside the system itself for Implementation B (`llm_query.py`), Implementation C (`compile_rules.py`), and the plain-language extractor (`parser.py`).

## Concrete Places Where AI Was Wrong & How We Caught Them

1. **Silent Banker's Rounding Bug in LLM-Compiled FY 2024-25 Rules (`compiled_fy_2024_25_raw.py`):**
   - **What the AI got wrong:** Gemini implemented Section 288A/288B nearest-₹10 rounding using Python's `round(val / 10.0) * 10` (round-half-to-even) instead of statutory half-up rounding (`>=5` rounds up). On `FY24_019` (gross ₹5,50,005 → taxable ₹5,00,005), banker's rounding rounded *down* to ₹5,00,000, triggering the ₹12,500 Section 87A rebate and outputting **₹0 tax instead of ₹13,000**.
   - **How we caught it:** Our test-first 220-case suite included explicit `±₹4 / ±₹5` Sec 288A/288B boundary cases around every rebate cliff.

2. **Dropped-Zero Typo & Broken Surcharge Marginal Relief in LLM-Compiled FY 2025-26 Rules (`compiled_fy_2025_26_raw.py`):**
   - **What the AI got wrong:** When compiling Finance Act 2025, Gemini wrote Indian-grouped integer literals with a missing zero (`5_00_00_00` = ₹50L instead of `5_00_00_000` = ₹5Cr), applying the 37%/25% top surcharge tier to every taxpayer above ₹50L. It also applied the *new* higher surcharge rate at the threshold instead of the *previous* tier's rate, breaking marginal relief on all 6 surcharge test cases (`FY25_040`–`FY25_045`, off by up to ₹12.6 lakh!).
   - **How we caught it:** Running our 60-case FY 2025-26 test suite immediately flagged 6/60 failures before human review promoted the module to `compiled_fy_2025_26.py`.

3. **Parametric Memory Leakage in LLM-at-Query-Time (`llm_query.py` on FY 2025-26):**
   - **What the AI got wrong:** Even with the official Finance Act 2025 text pasted directly in the prompt, `gemini-3.5-flash-lite` silently missed the new ₹12L Section 87A marginal relief (`FY25_015`: returned ₹62,400 instead of ₹10,400) and produced 4 different outputs across 10 identical runs at `temperature=0.0` (`4/10` determinism).
   - **How we caught it:** Automated benchmarking (`evaluate.py`) with 10× repetition and rupee-exact assertions against ITD-verified ground truth.
