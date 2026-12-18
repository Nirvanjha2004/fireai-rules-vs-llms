# Decision Matrix — Rules vs. Statistics vs. LLMs

Every architectural choice below is tied directly to empirical measurements reproduced by `python -m project_a.run_all`.

## Project A — Indian Income-Tax Engine

| Component / Check | Chosen Approach | Key Measured Evidence | Trade-offs Stated Honestly |
| :--- | :---: | :--- | :--- |
| **Plain-Language Extraction (English & Hinglish)** | **LLM** (`gemini-3.5-flash-lite`) | **96.7% field-exact** on 30 complete English/Hinglish inputs; **$0.2013 / 1k req**; 2.1s p50 latency. | Adds ~2.1s latency and external API dependency; mitigated by offering a structured form fallback. |
| **Missing-Field & Contradiction Detection** | **Hybrid** (LLM + Rule guard) | **95.0% clarification recall** (19/20) and only 1/30 false clarifications; deterministic guards catch arithmetic/age/HRA contradictions even if LLM misses them. | Subtle phrasing edge cases (`NL_003`, `NL_047`) still occur (~4%); deterministic rules guarantee zero silent guessing on critical fields. |
| **Tax Slab, Deduction, Rebate, Surcharge & Cess Math** | **Rule** (Config-driven Python) | **100.0% rupee-exact** (280/280 across FY 24-25 & 25-26), **10/10 deterministic**, **0.10 ms p50**, **$0.00 / 1k req**, vs. LLM-at-query-time **40% → 15% exact**, **4/10 determinism**, **3.5s p50**, **$0.41 / 1k req**. | Requires manual/reviewed config update once per year after Union Budget (~2 mins for slab/rebate updates). |
| **Clause-Level Audit Trail** | **Rule** | **100.0% trace reconciliation** (every rupee maps to an exact Income-tax Act section) vs. 15%–40% for LLM-at-query-time. | Slightly verbose trace objects, but mandatory for financial/legal defensibility. |
| **Annual Finance Act Updates (Structural Changes)** | **Hybrid** (LLM-compiled draft + Human Review + Test Gate) | Raw LLM compilation cost **$0.0023 once** and scored **81.8% (FY24)** / **90.0% (FY25)**, catching 0% of its own silent bugs; human review + test suite brought both to **100.0%** in <10 mins. | Never safe to auto-deploy raw LLM-generated tax code; test-first regression gate is non-negotiable. |

---

## Project B — Data-Quality Pipeline (NYC 311)

*(To be populated upon completing Project B.)*
