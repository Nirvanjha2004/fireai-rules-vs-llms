# Decision Matrix — Rules vs. Statistics vs. LLMs

Every architectural choice below is tied directly to empirical measurements reproduced by `python run_all.py`.

## Project A — Indian Income-Tax Engine

| Component / Check | Chosen Approach | Key Measured Evidence | Trade-offs Stated Honestly |
| :--- | :---: | :--- | :--- |
| **Plain-Language Extraction (English & Hinglish)** | **LLM** (`gemini-3.5-flash-lite`) | **96.7% field-exact** on 30 complete English/Hinglish inputs; **$0.2013 / 1k req**; 2.1s p50 latency. | Adds ~2.1s latency and external API dependency; mitigated by offering a structured form fallback. |
| **Missing-Field & Contradiction Detection** | **Hybrid** (LLM + Rule guard) | **95.0% clarification recall** (19/20) and only 1/30 false clarifications; deterministic guards catch arithmetic/age/HRA contradictions even if LLM misses them. | Subtle phrasing edge cases (`NL_003`, `NL_047`) still occur (~4%); deterministic rules guarantee zero silent guessing on critical fields. |
| **Tax Slab, Deduction, Rebate, Surcharge & Cess Math** | **Rule** (Config-driven Python) | **100.0% rupee-exact** (280/280 across FY 24-25 & 25-26), **10/10 deterministic**, **0.10 ms p50**, **$0.00 / 1k req**, vs. LLM-at-query-time **40% → 15% exact**, **4/10 determinism**, **3.5s p50**, **$0.41 / 1k req**. | Requires manual/reviewed config update once per year after Union Budget (~2 mins for slab/rebate updates). |
| **Clause-Level Audit Trail** | **Rule** | **100.0% trace reconciliation** (every rupee maps to an exact Income-tax Act section) vs. 15%–40% for LLM-at-query-time. | Slightly verbose trace objects, but mandatory for financial/legal defensibility. |
| **Annual Finance Act Updates (Structural Changes)** | **Hybrid** (LLM-compiled draft + Human Review + Test Gate) | Raw LLM compilation cost **$0.0023 once** and scored **81.8% (FY24)** / **90.0% (FY25)**, catching 0% of its own silent bugs; human review + test suite brought both to **100.0%** in <10 mins. | Never safe to auto-deploy raw LLM-generated tax code; test-first regression gate is non-negotiable. |

---

## Project B — Data-Quality Layer (NYC 311)

| Problem Type / Check | Chosen Approach | Key Measured Evidence | Trade-offs Stated Honestly |
| :--- | :---: | :--- | :--- |
| **a. `renamed_or_dropped_column`** | **Rule** | **100% det / 0% FA**, **8.9M rows/s**, **$0/1M** (vs. LLM 12 rows/s, $1.66/1M). | Requires versioned schema contract per tenant (solved via schema registry). |
| **b. `column_type_change`** | **Rule** | **100% det / 0% FA**, **346k rows/s**, **$0/1M** (vs. LLM 13 rows/s, $8.13/1M). | Zero ambiguity; strict parser beats ML & LLM on speed and cost. |
| **c. `date_format_switch`** | **Rule** | **100% det / 0% FA**, **289k rows/s**, **$0/1M** (vs. LLM 10 rows/s, $6.95/1M). | Assumes expected canonical timestamp format is declared in schema contract. |
| **d. `lat_lon_swapped`** | **Rule** | **100% det / 0% FA**, **505k rows/s**, **$0/1M** (vs. LLM 14 rows/s, $8.35/1M). | Bounding-box rules are region-specific; multi-region tenants fall back to Tier-2 z-score. |
| **e. `exact_duplicates`** | **Rule** | **100% det / 0% FA**, **269k rows/s**, **$0/1M** (vs. LLM 14 rows/s, $12.11/1M). | Exact hashing is O(N) and mathematically lossless; LLM context limits break on large batches. |
| **f. `near_duplicates`** | **Statistical / ML** | **100% det / 2.0% FA** (real bursts), **2.8k rows/s**, **$0/1M** vs. Rules **0% det** and LLM $8.36/1M. | Threshold tuning (cosine ≥0.90, 10m, 50m) trades off burst sensitivity; scales via MinHash/LSH at 50M/day. |
| **g. `null_spike_agency`** | **Statistical** | **100% det / 0% FA**, **182k rows/s**, **$0/1M** via two-proportion z-test vs. agency baseline. | Adapts automatically to agencies with different normal null rates unlike hardcoded % rules. |
| **h. `closed_before_created`** | **Rule** | **100% det / 0% FA**, **224k rows/s**, **$0/1M** (vs. LLM 9 rows/s, $9.46/1M). | Pure temporal invariant; zero reason to spend tokens. |
| **i. `zip_borough_mismatch`** | **Rule** | **100% det / 0% FA**, **1.08M rows/s**, **$0/1M** against NYC ZIP lookup table. | Lookup table needs occasional postal updates; works across 120 customers via empirical reference maps. |
| **j. `complaint_descriptor_mismatch`** | **Statistical** | **100% det / 0% FA**, **930k rows/s**, **$0/1M** via PMI co-occurrence (vs. LLM $5.96/1M). | Self-updating from historical data; novel valid categories temporarily flagged until PMI warms up. |
| **k. `resolution_contradicts_status`** | **Hybrid** (Stat/Rule pre-filter → **LLM**) | **96.9% det / 0.5% FA** at **$1.36/1M** (vs. Rule 5.75% FA, Stat 65.6% det / 7.75% FA, LLM-only $7.90/1M). | Pre-filter cuts LLM calls by ~83%; at 50M rows/day, distill into a local cross-encoder with LLM only on uncertain rows. |
| **l. `pii_in_free_text`** | **Hybrid** (Regex + bigram pre-filter → **LLM**) | **90.6% det / 0.0% FA** at **$2.04/1M** (vs. Rule 68.8% det missing names, Stat 21.25% FA, LLM-only $8.22/1M). | Public city hotlines (`212-639-9675`) must be allowlisted; at 50M rows/day, replace LLM name check with local ONNX NER to keep PII in-VPC. |
