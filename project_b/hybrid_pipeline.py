"""Task 5: Tiered Hybrid Data-Quality Pipeline.

Combines the empirical winners across all 12 problem types:
  - Tier 1 (Rules — 100% of rows, $0): schema, types, date format, lat/lon bounds,
    exact duplicates, closed<created, ZIP-borough lookup, and phone/email PII regex.
  - Tier 2 (Statistical/ML — batch-level, $0): per-agency null-spike z-test,
    TF-IDF + time-window near-duplicates, PMI complaint-descriptor check, plus
    high-recall candidate pre-filters for semantic status contradiction & person-name PII.
  - Tier 3 (LLM — flagged candidates ONLY): Gemini 3.5 Flash-Lite verifies only the
    small fraction of rows escalated by Tier 2 for semantic contradiction and person-name PII.
"""

from __future__ import annotations

import re
import time
from typing import Any

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from project_b.detectors import DetectorResult
from project_b.detectors.llm_detectors import run_llm_detector
from project_b.detectors.rule_detectors import CLOSED_CUE_RE, OPEN_CUE_RE, run_rule_detector
from project_b.detectors.stat_detectors import COMMON_NYC_PHRASES, PROPER_NAME_RE, run_stat_detector

TIER_ASSIGNMENT: dict[str, str] = {
    "renamed_or_dropped_column": "tier1_rule",
    "column_type_change": "tier1_rule",
    "date_format_switch": "tier1_rule",
    "lat_lon_swapped": "tier1_rule",
    "exact_duplicates": "tier1_rule",
    "near_duplicates": "tier2_stat",
    "null_spike_agency": "tier2_stat",
    "closed_before_created": "tier1_rule",
    "zip_borough_mismatch": "tier1_rule",
    "complaint_descriptor_mismatch": "tier2_stat",
    "resolution_contradicts_status": "tier3_hybrid_llm",
    "pii_in_free_text": "tier3_hybrid_llm",
}


def _select_status_contradiction_candidates(df: pd.DataFrame) -> list[int]:
    """Tier-2 high-recall cheap pre-filter for status-vs-resolution contradictions."""
    if "status" not in df.columns or "resolution_description" not in df.columns or len(df) == 0:
        return []
    candidates: set[int] = set()
    # 1. Cue words
    for idx, (st, res) in enumerate(zip(df["status"], df["resolution_description"])):
        t = str(res)
        if st == "Closed" and (OPEN_CUE_RE.search(t) or "pending" in t.lower() or "no action" in t.lower()):
            candidates.add(idx)
        elif st != "Closed" and (CLOSED_CUE_RE.search(t) or "closed" in t.lower() or "resolved" in t.lower()):
            candidates.add(idx)
    # 2. Statistical TF-IDF low-similarity outliers among Closed rows (catches novel phrasing without cue words)
    if len(df) >= 10:
        try:
            vec = TfidfVectorizer(max_features=300, stop_words="english")
            mat = vec.fit_transform(df["resolution_description"].astype(str).tolist())
            closed_mask = (df["status"] == "Closed").values
            if closed_mask.sum() >= 5:
                centroid = np.asarray(mat[closed_mask].mean(axis=0))
                sims = cosine_similarity(mat, centroid).ravel()
                for idx in range(len(df)):
                    if df.at[idx, "status"] == "Closed" and sims[idx] < 0.08:
                        candidates.add(idx)
        except ValueError:
            pass
    return sorted(candidates)


def _select_person_name_candidates(df: pd.DataFrame, already_flagged: set[int]) -> list[int]:
    """Tier-2 cheap pre-filter: find rows with capitalized First Last bigrams not in NYC agency list."""
    if "resolution_description" not in df.columns:
        return []
    candidates: list[int] = []
    for idx, text in enumerate(df["resolution_description"].astype(str)):
        if idx in already_flagged:
            continue
        names = [m.group(0) for m in PROPER_NAME_RE.finditer(text) if m.group(0) not in COMMON_NYC_PHRASES]
        if names:
            candidates.append(idx)
    return candidates


def run_hybrid_detector(
    df: pd.DataFrame,
    problem_type: str,
    baseline: dict[str, Any],
    use_llm: bool = True,
) -> DetectorResult:
    """Run the winning tiered check for a single problem type."""
    tier = TIER_ASSIGNMENT[problem_type]

    if tier == "tier1_rule":
        res = run_rule_detector(df, problem_type, baseline)
        return DetectorResult(
            problem_type=problem_type,
            family="hybrid",
            batch_alert=res.batch_alert,
            flagged_indices=res.flagged_indices,
            latency_ms=res.latency_ms,
            cost_usd=0.0,
            explanation=f"[Tier 1 Rule] {res.explanation}",
        )

    if tier == "tier2_stat":
        res = run_stat_detector(df, problem_type, baseline)
        return DetectorResult(
            problem_type=problem_type,
            family="hybrid",
            batch_alert=res.batch_alert,
            flagged_indices=res.flagged_indices,
            latency_ms=res.latency_ms,
            cost_usd=0.0,
            explanation=f"[Tier 2 Stat/ML] {res.explanation}",
        )

    # Tier 3 Hybrid (Rule/Stat pre-filter -> LLM verification ONLY on candidates)
    t0 = time.perf_counter()
    if problem_type == "pii_in_free_text":
        # Stage 1: Regex catches phones & emails at $0 with 0% false alarms
        rule_res = run_rule_detector(df, "pii_in_free_text", baseline)
        flagged = set(rule_res.flagged_indices)
        # Stage 2: Capitalized bigram pre-filter finds person-name candidates
        candidates = _select_person_name_candidates(df, flagged)
        cost = 0.0
        calls = errors = 0
        llm_note = ""
        if candidates and use_llm:
            sub_df = df.loc[candidates]
            llm_res = run_llm_detector(sub_df, "pii_in_free_text", baseline)
            flagged.update(llm_res.flagged_indices)
            cost += llm_res.cost_usd
            calls, errors = llm_res.llm_calls, llm_res.llm_errors
            llm_note = f" + LLM verified {len(candidates)} name candidates -> {len(llm_res.flagged_indices)} confirmed."
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return DetectorResult(
            problem_type=problem_type,
            family="hybrid",
            batch_alert=bool(flagged),
            flagged_indices=flagged,
            latency_ms=round(elapsed_ms, 2),
            cost_usd=cost,
            llm_calls=calls,
            llm_errors=errors,
            explanation=(
                f"[Tier 1 Regex + Tier 3 LLM] Regex caught {len(rule_res.flagged_indices)} phone/email rows"
                f"{llm_note} (escalated {len(candidates)}/{len(df)} rows to LLM)."
            ),
        )

    if problem_type == "resolution_contradicts_status":
        candidates = _select_status_contradiction_candidates(df)
        flagged: set[int] = set()
        cost = 0.0
        calls = errors = 0
        llm_expl = "No candidate contradictions triggered Tier-3 LLM."
        if candidates and use_llm:
            sub_df = df.loc[candidates]
            llm_res = run_llm_detector(sub_df, "resolution_contradicts_status", baseline)
            flagged.update(llm_res.flagged_indices)
            cost += llm_res.cost_usd
            calls, errors = llm_res.llm_calls, llm_res.llm_errors
            llm_expl = llm_res.explanation
        elif candidates and not use_llm:
            # Offline fallback uses rule cue check
            rule_res = run_rule_detector(df, "resolution_contradicts_status", baseline)
            flagged.update(rule_res.flagged_indices)
            llm_expl = rule_res.explanation
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return DetectorResult(
            problem_type=problem_type,
            family="hybrid",
            batch_alert=bool(flagged),
            flagged_indices=flagged,
            latency_ms=round(elapsed_ms, 2),
            cost_usd=cost,
            llm_calls=calls,
            llm_errors=errors,
            explanation=(
                f"[Tier 2 Pre-filter -> Tier 3 LLM] Escalated {len(candidates)}/{len(df)} rows; "
                f"confirmed {len(flagged)} contradictions. {llm_expl}"
            ),
        )

    raise ValueError(f"Unexpected problem_type: {problem_type}")
