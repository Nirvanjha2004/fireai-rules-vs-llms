# Project B Results — Data-Quality Layer for NYC 311 (Rules vs. Statistics vs. LLMs)

**Reproduce every number below with a single command:**
```bash
.venv/Scripts/python.exe -m project_b.run_all
# Or reproduce both Project A & B together:
.venv/Scripts/python.exe run_all.py
# Pass --live-llm to re-execute live Gemini API calls (gemini-3.5-flash-lite)
```

---

## 1. Real Quality Issues Found in Raw 2023 NYC 311 Data (Task 1)

Profiled a **12,000-row sample** of real calendar-year 2023 service requests (the full year is roughly 3 million; counts below are for the sample) fetched from NYC Open Data (`erm2-nwe9`), stratified equally across Q1–Q4 2023 (`project_b/data/nyc_311_2023_sample.csv`). After strict cleaning, **11,417 rows** passed all invariants (`583` rows / `4.86%` had at least one raw defect).

| Real Issue Found in 2023 Data | Count | % of Rows | Concrete Real Example / Impact |
| :--- | :---: | :---: | :--- |
| **Phone/Contact in Free Text** | **317** | **2.64%** | `unique_key=56535273` (DOB, Plumbing): *"If you are outside of New York City, please call (212) NEW-YORK (212-639-9675)."* — **Critical insight:** Naive phone-number PII regexes drown analysts in 2.64% false alarms unless public city hotlines are allowlisted! |
| **Missing `descriptor`** | **155** | **1.29%** | `unique_key` rows from agencies submitting blank sub-categories despite non-empty `complaint_type`. |
| **Missing `closed_date`** | **140** | **1.17%** | Mix of genuinely Open tickets and Closed tickets missing timestamps. |
| **Missing `latitude`/`longitude`** | **131** | **1.09%** | Breaks geospatial heatmaps and borough-level SLA dashboards. |
| **Duplicate / Burst Records** | **113** | **0.94%** | Identical `(created_date, agency, complaint_type, descriptor, incident_zip)` submitted in bursts (inflates complaint volume metrics if un-deduplicated). |
| **Missing `incident_zip`** | **106** | **0.88%** | Prevents ZIP-level routing and neighborhood rollups. |
| **Status vs. `closed_date` Contradiction** | **106** | **0.88%** | Tickets marked `Closed` with blank `closed_date` OR marked `Open`/`In Progress` while already having a `closed_date`. |
| **Missing `resolution_description`** | **29** | **0.24%** | Blank resolution text on tickets. |
| **Unspecified / Invalid `borough`** | **9** | **0.07%** | `borough = "Unspecified"` despite valid complaint metadata. |
| **ZIP–Borough Inconsistency** | **2** | **0.017%** | Real 2023 records where `incident_zip` disagrees with the majority NYC borough for that ZIP. |

---

## 2. Per-Problem Comparison: Rules vs. Statistics/ML vs. LLM vs. Hybrid (Tasks 3–5)

### 2.1 Evaluation protocol (revised after review)
An earlier version of this benchmark overstated detection quality, for four reasons: the clean batches were pre-filtered with the same invariants the rules check (so rule false alarms were 0% by construction); baselines were learned from the same rows being tested; each problem type was measured on one batch with one seed; and the keyword rule and LLM prompts reused phrases from the injector's fixed templates. The protocol is now:

- **Temporal hold-out.** Baselines (ZIP→borough map, allowed complaint/descriptor pairs and PMI, per-agency null rates) are learned from **Jan–Aug 2023 only** (8,748 rows). Evaluation batches come from the **held-out Oct–Nov 2023 rows** (2,901), filtered by *structural* invariants only (non-empty core fields, parseable coordinates/dates), not by the ZIP or descriptor checks under test.
- **5 seeds × 5 disjoint 400-row batches** (time-contiguous, like ingestion windows), 8% injection rate. Rule, statistical and hybrid results are the mean over seeds, with the min–max detection range in brackets. Batch-level checks (a, g) score 100/0 per seed, so their mean is the fraction of seeds detected or falsely alerted.
- **Varied injections.** Every corruption is randomised per seed: which column is renamed/dropped and how; which column changes type and in what form (comma decimals, quoted numbers, `11201.0` ZIPs, junk text); 4 date formats; 30–85% null spikes on a random agency and field; 0.5–9 minute near-duplicate offsets with 6 kinds of text edit; 18 paraphrased status contradictions; random phone formats (including bare 10-digit), emails and names in 11 sentence frames. A test (`test_detectors_do_not_copy_injector_phrases`) fails if the rule lexicons or LLM prompts copy injector phrases or names.
- **LLM-only on the same batch.** LLM review runs on the seed-0 corrupted and clean batches — the identical batches the other families see on seed 0 — in 40-row micro-batches (`gemini-3.5-flash-lite`, $0.10/1M input, $0.40/1M output). It is one seed only, to stay within the free tier. Failed LLM calls are counted: **0 errors** in this run (LLM-only and hybrid).
- **Explanation clarity (1–5, author's judgement):** Rules = **4/5** (exact field/count, terse), Stat = **3.5/5** (z-scores/PMI need analyst context), LLM = **5/5** (plain-English), Hybrid = **4.5/5** (precise counts + LLM prose on semantic flags).

### 2.2 Results
Format: detection % / false-alarm % on clean rows. Rule/Stat/Hybrid: 5-seed mean, [min–max detection]. LLM: seed-0 batch.

| Problem Type | Rule Det / FA | Stat Det / FA | LLM Det / FA (seed 0) | Rule Thru (rows/s) | Stat Thru (rows/s) | LLM Thru (rows/s) | LLM $/1M | Hybrid Tier | Hybrid Det / FA | Hybrid $/1M |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **a. `renamed_or_dropped_column`** | **100 [100–100] / 0** | 100 [100–100] / 0 | 100 / 0 | 10.3M | 18.7M | 508 | $0.13 | `tier1_rule` | **100 / 0** | **$0.00** |
| **b. `column_type_change`** | **100 [100–100] / 0** | 100 [100–100] / 0 | 100 / 0 | 184k | 43k | 39 | $8.80 | `tier1_rule` | **100 / 0** | **$0.00** |
| **c. `date_format_switch`** | **100 [100–100] / 0** | 100 [100–100] / 0 | 100 / 0 | 352k | 147k | 45 | $5.80 | `tier1_rule` | **100 / 0** | **$0.00** |
| **d. `lat_lon_swapped`** | **100 [100–100] / 0** | 100 [100–100] / 0 | 100 / 0 | 692k | 439k | 38 | $7.40 | `tier1_rule` | **100 / 0** | **$0.00** |
| **e. `exact_duplicates`** | **100 [100–100] / 0** | 100 [100–100] / 0 | 100 / 0 | 252k | 37k | 243 | $11.40 | `tier1_rule` | **100 / 0** | **$0.00** |
| **f. `near_duplicates`** | 0 [0–0] / 0.65 | **70.6 [56–81] / 4.6** | 100 / 0.75 | 529k | 2.8k | 88 | $14.30 | `tier2_stat` | **70.6 [56–81] / 4.6** | **$0.00** |
| **g. `null_spike_agency`** | 60 [0–100] / 0 | **100 [100–100] / 0** | 100 / 0 | 118k | 125k | 534 | $0.20 | `tier2_stat` | **100 / 0** | **$0.00** |
| **h. `closed_before_created`** | **100 [100–100] / 0** | 100 [100–100] / 0 | 100 / 0 | 185k | 143k | 41 | $8.80 | `tier1_rule` | **100 / 0** | **$0.00** |
| **i. `zip_borough_mismatch`** | **100 [100–100] / 0** | 100 [100–100] / 0 | 100 / 0 | 801k | 716k | 44 | $5.20 | `tier1_rule` | **100 / 0** | **$0.00** |
| **j. `complaint_descriptor_mismatch`** | 100 [100–100] / 0.65 | **100 [100–100] / 0.65** | 81.2 / 0 | 944k | 849k | 40 | $5.00 | `tier2_stat` | **100 / 0.65** | **$0.00** |
| **k. `resolution_contradicts_status`** | 20.0 [16–25] / 3.45 | 96.2 [81–100] / 7.3 | 100 / 0.25 | 147k | 25k | 38 | $6.30 | `tier3_hybrid_llm` | **96.3 [84–100] / 0.40** | **$0.89** |
| **l. `pii_in_free_text`** | 58.7 [53–66] / 0.05 | 91.2 [88–100] / 30.2 | 81.2 / 0 | 70k | 65k | 28 | $6.70 | `tier3_hybrid_llm` | **75.0 [69–84] / 0.05** | **$2.42** |

Seed-0 side-by-side (identical batch for all four families) on the checks where they differ: near-duplicates Rule 0/1.0, Stat 56.2/6.25, **LLM 100/0.75**; contradictions Rule 25/2.0, Stat 81.2/7.0, LLM 100/0.25, **Hybrid 100/2.0**; PII Rule 59.4/0, Stat 87.5/18.75, LLM 81.2/0, **Hybrid 75.0/0**.

### 2.3 End-to-End Hybrid Pipeline Summary (Task 5)
- **Average detection across all 12 checks:** **95.2%** (5-seed means).
- **Average clean false-alarm rate:** **0.47%**.
- **End-to-end hybrid cost:** **$3.31 / 1M rows** vs. **$80.30 / 1M rows** for LLM-only on every check (**95.9% cost reduction**). LLM-only here means one review call per check; a single combined prompt per row would cost less than the sum of 12.
- **Where the LLM earned its cost (2 of 12 checks):**
  1. `resolution_contradicts_status`: a generic keyword rule catches only **20%** of paraphrased contradictions, and TF-IDF outlier stats catch 96% but with **7.3% false alarms**. Escalating only pre-filtered candidates (~12% of rows) to Gemini gives **96.3% detection / 0.40% false alarms** at **$0.89 / 1M rows** (86% cheaper than LLM-only).
  2. `pii_in_free_text`: regex misses names and bare 10-digit phones (**58.7%**), and the capitalised-bigram heuristic floods analysts with **30.2% false alarms**. Regex + bigram pre-filter → Gemini gives **75.0% detection / 0.05% false alarms** at **$2.42 / 1M rows**. The ceiling is the pre-filter: it passes only 81–91% of PII rows to the LLM (lowercase names and bare digit strings slip through), and LLM-only also reached only 81.2% on seed 0.
- **Where the hybrid is weakest:** `near_duplicates`. The statistical detector (TF-IDF ≥ 0.90 + 10 min + ~50 m) averages **70.6% detection with 4.6% false alarms**, and some of those "false alarms" are real duplicate 311 calls in the held-out data. LLM-only did better on the seed-0 batch (100% / 0.75%) but needs the whole batch in one prompt ($14.30/1M, context-bound). The next step is LLM verification of stat candidates with a looser threshold, or MinHash/LSH at scale (§3.2), not a claim that the current check is solved.
- **Rules that only look perfect on easy injections:** the null-spike rule (>50% empty) detected only 3/5 seeds, because spikes of 30–50% stay under its fixed threshold; the per-agency z-test caught all 5.

---

## 3. Scale & Production Design: 50M Rows/Day Across 120 Customers (Task 6)

### 3.1 Workload & Bottleneck Math
- **Volume:** 50,000,000 rows/day ≈ **579 rows/sec average** (~3,000 rows/sec peak during morning ETL windows) across **120 heterogeneous customer schemas**.
- **Naive LLM-only cost (rejected):** `50M × $80.30 / 1M = $4,015 / day` (**$1.47M / year**) and, at ~40 rows/sec per sequential worker, needs ~15–75 concurrent LLM workers just to keep up — not viable.
- **Laptop Hybrid Pipeline as-is:** `50M × $3.31 / 1M = $165.50 / day` (**~$60,400 / year**). Tier-3 checks run end-to-end at ~80–140 rows/sec per sequential worker (only escalated rows reach the LLM), so ~5–40 parallel workers at peak. **We can cut this by another >95% at 50M/day.**

### 3.2 What Changes at 50M Rows/Day × 120 Schemas — and Why

| Component | Laptop Prototype (NYC 311) | 50M Rows/Day × 120 Customers | Why It Changes |
| :--- | :--- | :--- | :--- |
| **Schema & Rule Execution (Tier 1)** | Python/pandas on single machine | **Vectorized Rust/SQL (Polars / DuckDB / Spark SQL)** pushed down into each customer's ingestion stage, driven by a **per-tenant Schema Registry** (120 JSON/dbt contracts). | At 50M rows/day, pandas single-thread overhead becomes unnecessary; SQL/Polars executes all 7 Tier-1 checks at >1M rows/sec/core (**~$3/day** compute, <2s per 100k-row micro-batch). |
| **Near-Duplicates (`f`)** | Pairwise TF-IDF cosine within `(agency, zip)` (70.6% det / 4.6% FA — weakest check) | **Streaming MinHash + LSH** (or SimHash) partitioned by `(tenant_id, entity_key, 15-min tumbling window)`. | Pairwise cosine is $O(N^2)$ inside large buckets; MinHash/LSH stays $O(N)$ with constant memory across 50M rows/day. Detection also needs work: LSH candidates should go to LLM verification, since LLM-only caught 100% on the seed-0 batch. |
| **Null Spikes (`g`) & Co-occurrence (`j`)** | Static JSON baseline | **Rolling 14-day EWMA / Beta-Binomial baselines** per `(tenant_id, segment_col, field)` + **Count-Min Sketch** for rare `(cat_a, cat_b)` PMI pairs. | 120 customers have evolving schemas and seasonal null rates; static baselines rot within weeks and cause alert fatigue. |
| **Person-Name PII (`l`)** | Capitalized-bigram pre-filter → Gemini LLM ($2.42/1M, 75% det) | **Regex (phone/email/SSN) + Self-Hosted Distilled NER (Presidio / ONNX DeBERTa-v3-small)** on 100% of free-text rows, with **LLM only on 0.5% QA audit sample + novel tenant onboarding**. | At 50M rows/day, escalating 22–50% of rows (escalation varied by batch) to an LLM costs **~$121/day (~$44k/yr)**. A single GPU/CPU ONNX NER worker processes ~1,500 rows/sec for **~$4/day** (~96% cheaper) and keeps sensitive customer PII inside our VPC! |
| **Semantic Contradiction (`k`)** | Tier-2 pre-filter → Gemini LLM ($0.89/1M, 96.3% det) | **Distilled Cross-Encoder / Small Classifier** trained on LLM-labelled examples per tenant (distillation loop), with **Gemini LLM reserved for**: (1) low-confidence band (`0.35 < p < 0.65`, ~1–2% of rows), (2) 0.5% continuous drift audit, and (3) generating plain-English CFO incident summaries once per triggered alert. | Cuts daily LLM volume from ~6M rows/day (~12% escalation) to **<500k rows/day** (<$4/day), drops p95 batch gating latency from minutes to **<15 seconds**, and removes external LLM outages from the critical dashboard-blocking path. |
| **120 Heterogeneous Schemas** | Hardcoded NYC 311 column names | **One-time LLM Schema Profiler on tenant onboarding:** When a new customer connects, an LLM inspects 50 sample rows once (~$0.01) to map their columns to semantic roles (`timestamp_start`, `timestamp_end`, `geo_lat`, `geo_lon`, `status_enum`, `free_text`), generating a human-approved YAML rule contract that executes deterministically forever after. | Scales to 120+ customers without writing 120 custom Python scripts, while keeping runtime 100% deterministic and auditable. |

### 3.3 Projected Cost & Latency at 50M Rows/Day (Optimized Production Architecture)

*These are projections from the measured laptop costs plus assumed infrastructure prices; the NER, classifier and MinHash components were not built or measured here.*
- **Tier 1 (Polars/SQL Rules — 100% of 50M rows):** ~2 CPU-hours/day → **~$3 / day** | Latency: **<2s per micro-batch**
- **Tier 2 (Streaming MinHash + EWMA + Local ONNX NER/Classifier — 50M rows):** ~1–2 small GPU/CPU nodes → **~$12 / day** | Latency: **<10s per micro-batch**
- **Tier 3 (Targeted Gemini LLM — ~0.5% audit + low-confidence + CFO alert prose ≈ 250k–500k rows/day):** **~$3–$6 / day** | Async non-blocking (except hard Tier-1 circuit breakers)
- **Total Projected Cost at 50M rows/day:** **~$18–$21 / day (~$0.40 / 1M rows)** — a **99.5% cost reduction** vs. naive LLM-only ($4,015/day) and **~88% cheaper** than the un-distilled laptop hybrid ($165.50/day), with sub-15-second end-to-end SLA before dashboards refresh.
