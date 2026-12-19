# Decision Matrix — Rules vs. Statistics vs. LLMs

Every architectural choice below is tied directly to empirical measurements reproduced by `python run_all.py`.

## Project A — Indian Income-Tax Engine

| Component / Check | Chosen Approach | Key Measured Evidence | Trade-offs Stated Honestly |
| :--- | :---: | :--- | :--- |
| **Plain-Language Extraction (English & Hinglish)** | **LLM** (`gemini-3.5-flash-lite`) | **90.0% field-exact** (27/30) on complete English/Hinglish inputs; **$0.2159 / 1k req**; 1.4s p50 latency; 0/50 API errors after adding 503 retries. | Adds ~1.4s latency and an external API dependency; mitigated by offering a structured form fallback. |
| **Missing-Field & Contradiction Detection** | **Hybrid** (LLM + Rule guard) | **95.0% clarification recall** (19/20, no API errors) with **3/30 false clarifications**; deterministic guards catch arithmetic/age/HRA contradictions even if the LLM misses them. | Over-caution costs a follow-up question on ~10% of complete inputs (`NL_003`, `NL_023`, `NL_030`); one charitable miss (`NL_047`). We accept extra questions over silent guesses. |
| **Tax Slab, Deduction, Rebate, Surcharge & Cess Math** | **Rule** (Config-driven Python) | **100.0% rupee-exact** (300/300 suite cases across FY 24-25 & 25-26, plus 10/10 hand-computed golden cases), **deterministic on 5/5 inputs**, **~0.1 ms p50**, **$0.00 / 1k req**, vs. LLM-at-query-time **43.3% → 0.0% exact** (silent), **non-deterministic on 1/3 → 3/3 inputs**, **~2s p50**, **$0.44–0.45 / 1k req**. | Requires a reviewed config update once per year after the Union Budget (~2 mins for slab/rebate updates). The suite oracle shares the engine's algorithm, so the independent evidence is the 10 golden hand-computed cases plus a hand-entered check on the official ITD calculator (taxable income matched on 7/7 recorded figures; final tax not yet recorded). |
| **Clause-Level Audit Trail** | **Rule** | **100.0%** of outputs have every non-zero component backed by a cited clause and reconciling arithmetically, vs. **33.3% (FY24-25) / 10.0% (FY25-26)** for LLM-at-query-time — measured independently of whether the answer was right. | Slightly verbose trace objects, but mandatory for financial/legal defensibility. |
| **Annual Finance Act Updates (Structural Changes)** | **Hybrid** (LLM-compiled draft + Human Review + Test Gate) | Raw LLM compilation cost **$0.0023 once** and scored **81.8% (FY24)** / **80.0% (FY25)** with every failure silent; one FY25 bug (80D age check) slipped past the original suite until 60+ cases were added. Review brought both to 100%, but the reviewed modules are largely rewrites. | Never safe to auto-deploy raw LLM-generated tax code; the regression gate must cover every age bracket and capped deduction, or it passes bugs. |

---

## Project B — Data-Quality Layer (NYC 311)

Measured on 5 seeds × 400-row held-out batches (baselines from Jan–Aug 2023, batches from Oct–Nov 2023); LLM-only on the seed-0 batch. Detection / false alarm in %. See RESULTS_B.md §2.1 for the protocol.

| Problem Type / Check | Chosen Approach | Key Measured Evidence | Trade-offs Stated Honestly |
| :--- | :---: | :--- | :--- |
| **a. `renamed_or_dropped_column`** | **Rule** | **100 / 0** on 5/5 seeds, **10.3M rows/s**, **$0/1M** (LLM also 100/0 but 508 rows/s, $0.13/1M). | Requires a versioned schema contract per tenant (schema registry). |
| **b. `column_type_change`** | **Rule** | **100 / 0** across lat/lon/ZIP type breaks, **184k rows/s**, **$0/1M** (LLM 39 rows/s, $8.80/1M). | Needs declared types per column; a strict parser beats ML & LLM on speed and cost. |
| **c. `date_format_switch`** | **Rule** | **100 / 0** across 4 injected formats, **352k rows/s**, **$0/1M** (LLM 45 rows/s, $5.80/1M). | Assumes the canonical timestamp format is declared in the schema contract. |
| **d. `lat_lon_swapped`** | **Rule** | **100 / 0**, **692k rows/s**, **$0/1M** (LLM 38 rows/s, $7.40/1M). | Bounding-box rules are region-specific; multi-region tenants fall back to the z-score check. |
| **e. `exact_duplicates`** | **Rule** | **100 / 0**, **252k rows/s**, **$0/1M** (LLM $11.40/1M, whole batch in one prompt). | Exact hashing is O(N) and lossless; LLM context limits break on large batches. |
| **f. `near_duplicates`** | **Statistical / ML** *(weakest check)* | **70.6 [56–81] / 4.6**, 2.8k rows/s, $0/1M vs. Rules **0** detection. LLM-only scored **100 / 0.75** on the seed-0 batch, against Stat 56.2 / 6.25 on that batch. | The measurement does not clearly favour stats here: the LLM detects more but costs $14.30/1M and needs the whole batch in context. Next step: LLM verification of stat/LSH candidates. Some stat "false alarms" are real duplicate calls in the held-out data. |
| **g. `null_spike_agency`** | **Statistical** | **100 / 0** on 5/5 seeds via per-agency two-proportion z-test vs. baseline; the fixed >50% rule caught only **3/5** (30–50% spikes slip under it). | Needs a maintained per-agency baseline; adapts to agencies with different normal null rates. |
| **h. `closed_before_created`** | **Rule** | **100 / 0**, **185k rows/s**, **$0/1M** (LLM 41 rows/s, $8.80/1M). | Pure temporal invariant; no reason to spend tokens. |
| **i. `zip_borough_mismatch`** | **Rule** | **100 / 0** on held-out batches against a ZIP→borough map learned from the reference period, **801k rows/s**, **$0/1M**. | ZIPs that genuinely span two boroughs will flag; the map needs periodic refresh. |
| **j. `complaint_descriptor_mismatch`** | **Statistical** | **100 / 0.65** (genuinely new valid pairs in the held-out period flag until the PMI table warms up), **849k rows/s**, **$0/1M**; LLM-only 81.2 / 0 at $5.00/1M. | Rule allowlist performs identically; PMI chosen because it updates from history without manual list curation. |
| **k. `resolution_contradicts_status`** | **Hybrid** (Stat/Rule pre-filter → **LLM**) | **96.3 [84–100] / 0.40** at **$0.89/1M** vs. keyword rule **20 / 3.45**, TF-IDF stats **96.2 / 7.3**, LLM-only 100 / 0.25 at $6.30/1M. | Pre-filter escalates ~12% of rows (86% cheaper than LLM-only); its recall caps the hybrid (missed 16% on one seed). At 50M rows/day, distill into a local classifier with the LLM only on uncertain rows. |
| **l. `pii_in_free_text`** | **Hybrid** (Regex + bigram pre-filter → **LLM**) | **75.0 [69–84] / 0.05** at **$2.42/1M** vs. regex **58.7 / 0.05** (misses names, bare 10-digit phones), bigram stats **91.2 / 30.2**, LLM-only 81.2 / 0 at $6.70/1M. | Detection is capped by the pre-filter (passes 81–91% of PII rows); lowercase names and bare digit strings slip through. Public city hotlines must be allowlisted. At scale, replace the LLM name check with local NER to keep PII in-VPC. |
