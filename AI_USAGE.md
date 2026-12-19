# AI Usage Note

## Tools Used & Purpose
- **Coding Agent (Antigravity / Gemini):** Assisted with scaffolding `project_a/` and `project_b/` modules, Pydantic schemas, corruption injectors, detector families, pytest suites, and benchmark harnesses.
- **Google Gemini API (`gemini-3.5-flash-lite`, Free Tier):** Used inside the systems themselves for Project A Implementation B (`llm_query.py`), Implementation C (`compile_rules.py`), Plain-Language Parser (`parser.py`), and Project B Detector Family C (`llm_detectors.py`) & Tier-3 Hybrid verification (`hybrid_pipeline.py`).

## Concrete Places Where AI Was Wrong & How We Caught Them

1. **Silent Banker's Rounding Bug in LLM-Compiled FY 2024-25 Rules (`project_a/engines/compiled_fy_2024_25_raw.py`):**
   - **What the AI got wrong:** Gemini implemented Section 288A/288B nearest-₹10 rounding using Python's `round(val / 10.0) * 10` (round-half-to-even) instead of statutory half-up rounding (`>=5` rounds up). On `FY24_019` (gross ₹5,50,005 → taxable ₹5,00,005), banker's rounding rounded *down* to ₹5,00,000, triggering the ₹12,500 Section 87A rebate and outputting **₹0 tax instead of ₹13,000**.
   - **How we caught it:** Our test-first 220-case suite included explicit `±₹4 / ±₹5` Sec 288A/288B boundary cases around every rebate cliff.

2. **Dropped-Zero Typo & Broken Surcharge Marginal Relief in LLM-Compiled FY 2025-26 Rules (`project_a/engines/compiled_fy_2025_26_raw.py`):**
   - **What the AI got wrong:** When compiling Finance Act 2025, Gemini wrote Indian-grouped integer literals with a missing zero (`5_00_00_00` = ₹50L instead of `5_00_00_000` = ₹5Cr), applying the 37%/25% top surcharge tier to every taxpayer above ₹50L. It also applied the *new* higher surcharge rate at the threshold instead of the *previous* tier's rate, breaking marginal relief on every surcharge case (off by up to ₹12.6 lakh). It also kept the FY 2024-25 80D bug below: the self cap checks only `self_is_senior`, ignoring age.
   - **How we caught it:** The original 60-case FY 2025-26 suite flagged the two surcharge bugs (6/60 failures). It did **not** catch the 80D age bug, because none of its 60 cases had a taxpayer aged 60+; that gap was found in a later review, and 20 cases (ages 59–85, senior 80D, HRA, senior surcharge) were added. The raw module now fails 16/80, all silently.

3. **Parametric Memory Leakage in LLM-at-Query-Time (`project_a/engines/llm_query.py` on FY 2025-26):**
   - **What the AI got wrong:** Even with the official Finance Act 2025 text pasted directly in the prompt, `gemini-3.5-flash-lite` silently missed the new ₹12L Section 87A marginal relief (`FY25_015`: returned ₹62,400 instead of ₹10,400), got the *unchanged* old regime wrong on all 20 sampled cases (0/20 rupee-exact overall), and was non-deterministic at `temperature=0.0` on all 3 fixed inputs (up to 10 different answers in 10 runs).
   - **How we caught it:** Automated benchmarking (`evaluate.py`) with 10× repetition and rupee-exact assertions against the suite's ground truth, which is anchored by 10 hand-computed golden cases (`tests/test_golden_hand_computed.py`).

4. **Over-Cautious False Alarms in LLM Review & Parser (`NL_003`/`NL_023`/`NL_030` & `project_b` `resolution_contradicts_status`):**
   - **What the AI got wrong:** In Project A, the parser asked unnecessary clarifications on 3/30 complete inputs (e.g. whether a home loan on "my own house" is self-occupied). In Project B, TF-IDF-only contradiction detection raised **7.3% false alarms** on clean held-out NYC 311 rows, where boilerplate closure text reads as tentative.
   - **How we caught it:** Evaluating on clean negative-control batches alongside corrupted ones (Task 4). Sending only pre-filtered candidates to the LLM brought clean false alarms down to **0.40%** at 86% lower cost than LLM-only.

5. **The AI-written evaluation harness overstated results (both projects):**
   - **What the AI got wrong:** The coding agent built benchmarks that graded themselves. In Project A, the test oracle copied the engine's algorithm; the LLM "auditability" metric only counted correct answers (so it always equalled accuracy); and Gemini 503 errors were scored as correctly caught clarifications. In Project B, clean batches were pre-filtered with the very invariants the rules check; baselines were learned from the rows under test; the keyword rule and LLM prompts reused the injector's own template phrases; and every check was measured on one batch and one seed. Together these produced a wall of 100% scores.
   - **How we caught it:** A line-by-line review against the assignment, looking for anything that made a number true by construction. Fixes: 10 hand-computed golden tax cases; a correctness-independent audit metric; API errors counted separately; a temporal hold-out for Project B baselines; randomised injections; a test that fails if detectors copy injector phrases; and 5 seeds with ranges. Detection numbers fell (e.g. the contradiction rule went from 100% to 20%, near-duplicate stats from 100% to 70.6%), and the cases where the LLM truly earns its cost became clearer.
