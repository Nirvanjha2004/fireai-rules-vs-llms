# PRD: Project B — Data-Quality Layer for NYC 311 (Rules vs. Statistics vs. LLMs)

**Assignment:** Fire AI — Rules vs. LLMs Take-Home Assignment  
**Language & Runtime:** Python 3.10+ (`pandas`, `numpy`, `scikit-learn`, `pydantic`, `google-genai`)  
**Dataset:** NYC 311 Service Requests — Calendar Year 2023 (NYC Open Data Socrata API `erm2-nwe9`)  
**Deliverables:** `project_b/`, `RESULTS_B.md`, updated `DECISION_MATRIX.md` & `AI_USAGE.md`, and single-command reproduction.

---

## 1. Objective & Problem Statement

Build the data-quality gate sitting in front of Fire AI's executive dashboards. It must catch corrupt data **before a CFO sees a wrong number**, without drowning analysts in false alarms or burning budget on unnecessary LLM calls.

Across **12 concrete data-quality problem types**, we will:
1. Profile real 2023 NYC 311 records to uncover real-world quality issues already in the wild.
2. Build a controlled **corruption injector** covering all 12 failure modes so precision/recall can be measured objectively.
3. Implement and benchmark **three detector families** on every single problem type:
   - **(a) Declarative rules / schema checks**
   - **(b) Statistical / ML detectors**
   - **(c) LLM review** (`gemini-3.5-flash-lite` on rows or batch samples)
4. Combine the empirical winners into a **tiered hybrid pipeline**, measure end-to-end detection & cost per million rows, and project the architecture to **50 million rows/day across 120 customers with different schemas**.

---

## 2. The 12 Corruption / Problem Types

| # | Key | Description | Expected Strongest Family (Hypothesis to Test) |
| :-: | :--- | :--- | :--- |
| a | `renamed_or_dropped_column` | Expected column missing or renamed (e.g. `borough` → `boro_name`) | Rule (schema check) |
| b | `column_type_change` | Numeric column arriving as non-numeric strings (e.g. `"forty"`, `"N/A"`) | Rule (type/parse check) |
| c | `date_format_switch` | ISO timestamp switches mid-batch to `MM/DD/YYYY` or `DD-Mon-YY` | Rule (regex/format parser) |
| d | `lat_lon_swapped` | NYC latitude (~40.5–40.9) and longitude (~−74.3 to −73.7) swapped | Rule (bounding box) / Stat |
| e | `exact_duplicates` | Identical duplicate rows injected into a batch | Rule (row hash / key check) |
| f | `near_duplicates` | Same request with ±1–5 min timestamp jitter or minor text typo | Statistical / ML (TF-IDF + time window) |
| g | `null_spike_agency` | Sudden spike in null values for one specific agency's records | Statistical (z-score / proportion test vs. baseline) |
| h | `closed_before_created` | `closed_date < created_date` | Rule (temporal invariant) |
| i | `zip_borough_mismatch` | NYC ZIP code inconsistent with `borough` (e.g. `10001` Manhattan labelled `BROOKLYN`) | Rule (reference lookup table) / Stat (conditional prob) |
| j | `complaint_descriptor_mismatch` | `complaint_type` paired with an incompatible `descriptor` | Rule (empirical allowlist) / Stat (PMI / conditional prob) / LLM |
| k | `resolution_contradicts_status` | Free-text `resolution_description` contradicts `status` (e.g. `Open` while text says *"closed, issue resolved"*) | **LLM** (semantic contradiction in free text) |
| l | `pii_in_free_text` | Phone numbers, emails, or person names embedded in `descriptor` / `resolution_description` | **Hybrid** (Regex rules for phone/email + LLM/NER for person names) |

---

## 3. Core Components & Architecture

- **`project_b/data_loader.py`**: Fetches real 2023 NYC 311 data via NYC Open Data Socrata API (e.g., 15,000 stratified 2023 rows across months/agencies), caches locally as Parquet/CSV (`project_b/data/nyc_311_2023_sample.csv`), and extracts clean reference batches + clean baseline distributions (ZIP→Borough map, Complaint→Descriptor PMI/allowlist, per-agency null rates).
- **`project_b/profiler.py`**: Profiles the raw 2023 NYC 311 dataset and outputs `project_b/results/raw_profile.json` with exact counts and real examples of missing values, closed-before-created anomalies, duplicate keys, invalid coordinates/ZIPs, status-vs-resolution mismatches, and PII patterns already present in 2023 data.
- **`project_b/injector.py`**: Deterministic, seed-controlled `CorruptionInjector` that takes a clean batch (e.g., 500 rows) and injects any of the 12 problem types at a known rate (returning `(corrupted_df, ground_truth_mask_or_flag)`).
- **`project_b/detectors/`**:
  - `rule_detectors.py`: All 12 checks via declarative schemas, bounds, regexes, lookup maps, and invariants.
  - `stat_detectors.py`: All 12 checks via statistical/ML methods (z-score null-rate drift, IsolationForest / Mahalanobis on lat/lon, TF-IDF cosine similarity + time proximity for near-duplicates, PMI / empirical conditional probability for ZIP-borough & complaint-descriptor, TF-IDF + LogisticRegression/cosine cues for resolution contradiction, char entropy / token-shape scoring for PII & type drift).
  - `llm_detectors.py`: All 12 checks via Gemini (`gemini-3.5-flash-lite`) structured JSON review (batch-sample review for schema/batch problems + per-row/micro-batch review for row-level semantic checks), recording real detection rate, false-alarm rate, latency, token cost per 1M rows, and alert explanations.
- **`project_b/hybrid_pipeline.py`**: Tiered production pipeline:
  - **Tier 1 (Rules — 100% of rows, ~µs/row, $0):** Schema, types, date format, lat/lon bounds, exact dupes, closed<created, ZIP-borough lookup, regex phone/email PII.
  - **Tier 2 (Statistical/ML — batch-level, ~ms/batch, $0):** Per-agency null-spike z-score, TF-IDF + time-window near-duplicates, PMI rare-pair flagging for `complaint_type` × `descriptor`, and fast keyword/sentiment pre-filter for status-vs-resolution.
  - **Tier 3 (LLM — targeted rows/samples only):** Triggered only on (i) rows with free-text `resolution_description` that pass pre-filter or stratified sample for status contradiction, (ii) sampled/flagged free-text rows for person-name PII, and (iii) novel/ambiguous `complaint_type` × `descriptor` pairs flagged by Tier 2 PMI.
- **`project_b/evaluate.py` & `project_b/run_all.py`**: Measures all 12 × 3 detectors + end-to-end hybrid pipeline (detection rate, false-alarm rate on clean batches, cost per 1M rows, laptop throughput in rows/sec, and alert explanation clarity), saving reproducible snapshots in `project_b/results/`.

---

## 4. Phased Execution Plan

- **Phase 0 — PRD & Dependencies:** Commit `PROJECT_B_PRD.md`, add `pandas`, `numpy`, `scikit-learn` to `pyproject.toml`.
- **Phase 1 — Data Ingestion & Raw Profiling:** Fetch 15,000 real 2023 NYC 311 rows from NYC Open Data API, profile real data-quality defects with counts & concrete examples, build clean baseline batches.
- **Phase 2 — Corruption Injector (12 Problem Types):** Implement & unit-test `injector.py` for all 12 problem types (`a`–`l`) with ground-truth masks.
- **Phase 3 — Rule & Schema Detectors:** Implement & test all 12 rule-based detectors (`rule_detectors.py`).
- **Phase 4 — Statistical & ML Detectors:** Implement & test all 12 statistical/ML detectors (`stat_detectors.py`).
- **Phase 5 — LLM Review Detectors:** Implement & benchmark all 12 LLM-based detectors (`llm_detectors.py`) using `gemini-3.5-flash-lite` on clean + corrupted batches.
- **Phase 6 — Hybrid Pipeline & Full 12×3 Evaluation:** Build `hybrid_pipeline.py`, run full 12×3 + hybrid benchmarks (`evaluate.py`, `run_all.py`), and verify single-command reproduction.
- **Phase 7 — Reports & Final Docs:** Write `RESULTS_B.md` (raw profile findings, 12×3 table, hybrid results, and max-2-page 50M rows/day × 120 customers scale design), update `DECISION_MATRIX.md`, `AI_USAGE.md`, and root `run_all.py`.
