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

Profiled **12,000 real calendar-year 2023 service requests** fetched from NYC Open Data (`erm2-nwe9`), stratified equally across Q1–Q4 2023 (`project_b/data/nyc_311_2023_sample.csv`). After strict cleaning, **11,417 rows** passed all invariants (`583` rows / `4.86%` had at least one raw defect).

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

- **Batch sizes:** 400 clean + 400 corrupted rows (`8%` injection rate) for Rules, Statistical/ML, and Hybrid; 40 clean + 40 corrupted rows (`15%` injection rate, 20 rows/micro-batch) for LLM-only review (`gemini-3.5-flash-lite` at $0.10/1M input, $0.40/1M output).
- **Explanation clarity (1–5):** Rules = **4/5** (exact field/count/clause, terse), Stat = **3.5/5** (z-scores/PMI need analyst context), LLM = **5/5** (CFO-ready plain English), Hybrid = **4.5/5** (precise counts + LLM prose on semantic flags).

| Problem Type | Rule Det / FA | Stat Det / FA | LLM Det / FA | Rule Thru (rows/s) | Stat Thru (rows/s) | LLM Thru (rows/s) | LLM $/1M | Hybrid Tier | Hybrid Det / FA | Hybrid $/1M |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **a. `renamed_or_dropped_column`** | **100% / 0%** | 100% / 0% | 100% / 0% | 8.9M | 20.0M | 12.3 | $1.66 | `tier1_rule` | **100.0% / 0.0%** | **$0.00** |
| **b. `column_type_change`** | **100% / 0%** | 100% / 0% | 100% / 0% | 346k | 221k | 12.8 | $8.13 | `tier1_rule` | **100.0% / 0.0%** | **$0.00** |
| **c. `date_format_switch`** | **100% / 0%** | 100% / 0% | 100% / 0% | 289k | 141k | 10.0 | $6.95 | `tier1_rule` | **100.0% / 0.0%** | **$0.00** |
| **d. `lat_lon_swapped`** | **100% / 0%** | 100% / 0% | 100% / 0% | 505k | 558k | 13.6 | $8.35 | `tier1_rule` | **100.0% / 0.0%** | **$0.00** |
| **e. `exact_duplicates`** | **100% / 0%** | 100% / 0% | 100% / 0% | 269k | 38k | 14.1 | $12.11 | `tier1_rule` | **100.0% / 0.0%** | **$0.00** |
| **f. `near_duplicates`** | 0% / 0.75% | **100% / 2.0%*** | 100% / 0% | 558k | 2.8k | 45.5 | $8.36 | `tier2_stat` | **100.0% / 2.0%*** | **$0.00** |
| **g. `null_spike_agency`** | 100% / 0% | **100% / 0%** | 100% / 0% | 93k | 182k | 19.1 | $1.15 | `tier2_stat` | **100.0% / 0.0%** | **$0.00** |
| **h. `closed_before_created`** | **100% / 0%** | 100% / 0% | 100% / 0% | 224k | 189k | 9.1 | $9.46 | `tier1_rule` | **100.0% / 0.0%** | **$0.00** |
| **i. `zip_borough_mismatch`** | **100% / 0%** | 100% / 0% | 100% / 0% | 1.08M | 1.09M | 7.9 | $6.36 | `tier1_rule` | **100.0% / 0.0%** | **$0.00** |
| **j. `complaint_descriptor_mismatch`** | 100% / 0% | **100% / 0%** | 100% / 0% | 1.06M | 930k | 9.0 | $5.96 | `tier2_stat` | **100.0% / 0.0%** | **$0.00** |
| **k. `resolution_contradicts_status`** | 100% / 5.75% | 65.6% / 7.75% | 100% / 5.0% | 163k | 29k | 9.4 | $7.90 | `tier3_hybrid_llm` | **96.9% / 0.5%** | **$1.36** |
| **l. `pii_in_free_text`** | 68.8% / 0% | 100% / 21.25% | 100% / 0% | 59k | 60k | 9.7 | $8.22 | `tier3_hybrid_llm` | **90.6% / 0.0%** | **$2.04** |

*\*On `near_duplicates`, the 2.0% clean flags are genuine real-world duplicate 311 calls filed within 10 minutes from the same building (<50m) in the raw 2023 data.*

### End-to-End Hybrid Pipeline Summary (Task 5)
- **Average Detection Rate across all 12 checks:** **99.0%**
- **Average Clean False-Alarm Rate:** **0.21%**
- **End-to-End Hybrid Cost:** **$3.40 / 1M rows** vs. **$84.61 / 1M rows** for LLM-only (**96.0% cost reduction**).
- **Where the LLM genuinely earned its cost (only 2 of 12 checks):**
  1. `resolution_contradicts_status`: Rules hit **5.75% false alarms** and TF-IDF stats hit **65.6% det / 7.75% FA**; escalating only Tier-2 candidates (69/400 rows) to Gemini achieved **96.9% det / 0.5% FA** at **$1.36 / 1M rows** (83% cheaper than LLM-only).
  2. `pii_in_free_text`: Regex missed all person names (**68.8% det**), and capitalized-bigram stats drowned analysts in **21.25% false alarms** on agency names; Hybrid (Regex for phones/emails + bigram pre-filter → Gemini only on 88/400 candidates) achieved **90.6% det / 0.0% FA** at **$2.04 / 1M rows** (75% cheaper than LLM-only).

---

## 3. Scale & Production Design: 50M Rows/Day Across 120 Customers (Task 6)

### 3.1 Workload & Bottleneck Math
- **Volume:** 50,000,000 rows/day ≈ **579 rows/sec average** (~3,000 rows/sec peak during morning ETL windows) across **120 heterogeneous customer schemas**.
- **Naive LLM-only cost (rejected):** `50M × $84.61 / 1M = $4,230.50 / day` (**$1.54M / year**) and requires ~60–300 concurrent LLM workers just to keep up with 10 rows/sec per worker — completely unviable.
- **Laptop Hybrid Pipeline as-is:** `50M × $3.40 / 1M = $170.00 / day` (**$62,050 / year**), with Tier-3 LLM throughput (~35 rows/sec per worker) requiring ~17–85 parallel API workers at peak. **We can cut this by another >95% at 50M/day.**

### 3.2 What Changes at 50M Rows/Day × 120 Schemas — and Why

| Component | Laptop Prototype (NYC 311) | 50M Rows/Day × 120 Customers | Why It Changes |
| :--- | :--- | :--- | :--- |
| **Schema & Rule Execution (Tier 1)** | Python/pandas on single machine | **Vectorized Rust/SQL (Polars / DuckDB / Spark SQL)** pushed down into each customer's ingestion stage, driven by a **per-tenant Schema Registry** (120 JSON/dbt contracts). | At 50M rows/day, pandas single-thread overhead becomes unnecessary; SQL/Polars executes all 7 Tier-1 checks at >1M rows/sec/core (**~$3/day** compute, <2s per 100k-row micro-batch). |
| **Near-Duplicates (`f`)** | Pairwise TF-IDF cosine within `(agency, zip)` | **Streaming MinHash + LSH** (or SimHash) partitioned by `(tenant_id, entity_key, 15-min tumbling window)`. | Pairwise cosine is $O(N^2)$ inside large buckets; MinHash/LSH stays $O(N)$ with constant memory across 50M rows/day. |
| **Null Spikes (`g`) & Co-occurrence (`j`)** | Static JSON baseline | **Rolling 14-day EWMA / Beta-Binomial baselines** per `(tenant_id, segment_col, field)` + **Count-Min Sketch** for rare `(cat_a, cat_b)` PMI pairs. | 120 customers have evolving schemas and seasonal null rates; static baselines rot within weeks and cause alert fatigue. |
| **Person-Name PII (`l`)** | Capitalized-bigram pre-filter → Gemini LLM ($2.04/1M) | **Regex (phone/email/SSN) + Self-Hosted Distilled NER (Presidio / ONNX DeBERTa-v3-small)** on 100% of free-text rows, with **LLM only on 0.5% QA audit sample + novel tenant onboarding**. | At 50M rows/day, sending 22% of rows (11M/day) to an LLM costs **$102/day ($37k/yr)**. A single GPU/CPU ONNX NER worker processes ~1,500 rows/sec for **~$4/day** (~96% cheaper) and keeps sensitive customer PII inside our VPC! |
| **Semantic Contradiction (`k`)** | Tier-2 pre-filter → Gemini LLM ($1.36/1M) | **Distilled Cross-Encoder / Small Classifier** trained on LLM-labelled examples per tenant (distillation loop), with **Gemini LLM reserved for**: (1) low-confidence band (`0.35 < p < 0.65`, ~1–2% of rows), (2) 0.5% continuous drift audit, and (3) generating plain-English CFO incident summaries once per triggered alert. | Cuts daily LLM volume from ~8.5M rows/day to **<500k rows/day** (<$4/day), drops p95 batch gating latency from minutes to **<15 seconds**, and removes external LLM outages from the critical dashboard-blocking path. |
| **120 Heterogeneous Schemas** | Hardcoded NYC 311 column names | **One-time LLM Schema Profiler on tenant onboarding:** When a new customer connects, an LLM inspects 50 sample rows once (~$0.01) to map their columns to semantic roles (`timestamp_start`, `timestamp_end`, `geo_lat`, `geo_lon`, `status_enum`, `free_text`), generating a human-approved YAML rule contract that executes deterministically forever after. | Scales to 120+ customers without writing 120 custom Python scripts, while keeping runtime 100% deterministic and auditable. |

### 3.3 Projected Cost & Latency at 50M Rows/Day (Optimized Production Architecture)
- **Tier 1 (Polars/SQL Rules — 100% of 50M rows):** ~2 CPU-hours/day → **~$3 / day** | Latency: **<2s per micro-batch**
- **Tier 2 (Streaming MinHash + EWMA + Local ONNX NER/Classifier — 50M rows):** ~1–2 small GPU/CPU nodes → **~$12 / day** | Latency: **<10s per micro-batch**
- **Tier 3 (Targeted Gemini LLM — ~0.5% audit + low-confidence + CFO alert prose ≈ 250k–500k rows/day):** **~$3–$6 / day** | Async non-blocking (except hard Tier-1 circuit breakers)
- **Total Projected Cost at 50M rows/day:** **~$18–$21 / day (~$0.40 / 1M rows)** — a **99.5% cost reduction** vs. naive LLM-only ($4,230/day) and **88% cheaper** than the un-distilled laptop hybrid ($170/day), with sub-15-second end-to-end SLA before dashboards refresh.
