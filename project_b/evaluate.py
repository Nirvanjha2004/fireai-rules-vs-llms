"""Task 4 & 5: Full 12x3 + Hybrid Pipeline Benchmark Harness for Project B.

Measures for every problem type (a-l) and every detector family (rule, statistical, llm, hybrid):
  - Detection rate (%) on corrupted batches
  - False-alarm rate (%) on clean batches
  - Cost per 1,000,000 rows (USD)
  - Laptop throughput (rows / second)
  - Alert explanation sample & clarity score (1-5)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from project_b.data_loader import BASELINE_JSON_PATH, build_clean_dataset, compute_baseline_stats, load_raw_df
from project_b.detectors import DetectorResult
from project_b.detectors.llm_detectors import run_llm_detector
from project_b.detectors.rule_detectors import run_rule_detector
from project_b.detectors.stat_detectors import run_stat_detector
from project_b.hybrid_pipeline import TIER_ASSIGNMENT, run_hybrid_detector
from project_b.injector import PROBLEM_TYPES, inject_corruption

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _score_detector(
    res_corrupt: DetectorResult,
    res_clean: DetectorResult,
    corrupted_indices: set[int],
    granularity: str,
    n_corrupt_rows: int,
    n_clean_rows: int,
) -> dict[str, Any]:
    if granularity == "batch":
        det_rate = 100.0 if res_corrupt.batch_alert else 0.0
        fa_rate = 100.0 if res_clean.batch_alert else 0.0
    else:
        tp = len(res_corrupt.flagged_indices & corrupted_indices)
        det_rate = (100.0 * tp / len(corrupted_indices)) if corrupted_indices else 100.0
        fp_clean = len(res_clean.flagged_indices)
        fa_rate = (100.0 * fp_clean / n_clean_rows) if n_clean_rows else 0.0

    total_rows = n_corrupt_rows + n_clean_rows
    total_ms = max(res_corrupt.latency_ms + res_clean.latency_ms, 0.001)
    throughput_rps = total_rows / (total_ms / 1000.0)
    total_cost = res_corrupt.cost_usd + res_clean.cost_usd
    cost_per_1m = (total_cost / total_rows) * 1_000_000.0 if total_rows else 0.0

    return {
        "detection_rate_pct": round(det_rate, 1),
        "false_alarm_rate_pct": round(fa_rate, 2),
        "cost_per_1m_usd": round(cost_per_1m, 2),
        "throughput_rps": round(throughput_rps, 1),
        "sample_alert": res_corrupt.explanation[:160],
    }


def run_benchmark(live_llm: bool = False, batch_rows: int = 400, llm_rows: int = 40) -> dict[str, Any]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    raw = load_raw_df()
    clean = build_clean_dataset(raw)
    if BASELINE_JSON_PATH.exists():
        baseline = json.loads(BASELINE_JSON_PATH.read_text(encoding="utf-8"))
    else:
        baseline = compute_baseline_stats(raw, clean)

    clean_batch = clean.iloc[:batch_rows].copy().reset_index(drop=True)
    # Clean batch for LLM review (smaller slice so live Gemini run stays within free-tier quota)
    clean_llm_batch = clean.iloc[:llm_rows].copy().reset_index(drop=True)

    llm_cache_path = RESULTS_DIR / "llm_detectors_eval.json"
    cached_llm: dict[str, Any] = {}
    if llm_cache_path.exists() and not live_llm:
        cached_llm = json.loads(llm_cache_path.read_text(encoding="utf-8"))

    hybrid_cache_path = RESULTS_DIR / "hybrid_eval.json"
    cached_hybrid: dict[str, Any] = {}
    if hybrid_cache_path.exists() and not live_llm:
        cached_hybrid = json.loads(hybrid_cache_path.read_text(encoding="utf-8"))

    results: dict[str, dict[str, Any]] = {}

    for idx, ptype in enumerate(PROBLEM_TYPES):
        inj = inject_corruption(clean_batch, ptype, baseline, rate=0.08, seed=100 + idx)

        # (a) Rules
        r_corrupt = run_rule_detector(inj.df, ptype, baseline)
        r_clean = run_rule_detector(clean_batch, ptype, baseline)
        rule_metrics = _score_detector(
            r_corrupt, r_clean, inj.corrupted_indices, inj.granularity, len(inj.df), len(clean_batch)
        )

        # (b) Statistical / ML
        s_corrupt = run_stat_detector(inj.df, ptype, baseline)
        s_clean = run_stat_detector(clean_batch, ptype, baseline)
        stat_metrics = _score_detector(
            s_corrupt, s_clean, inj.corrupted_indices, inj.granularity, len(inj.df), len(clean_batch)
        )

        # (c) LLM Review
        if ptype in cached_llm and not live_llm:
            llm_metrics = cached_llm[ptype]
        else:
            inj_llm = inject_corruption(clean_llm_batch, ptype, baseline, rate=0.15, seed=200 + idx)
            l_corrupt = run_llm_detector(inj_llm.df, ptype, baseline, batch_size=20)
            l_clean = run_llm_detector(clean_llm_batch, ptype, baseline, batch_size=20)
            llm_metrics = _score_detector(
                l_corrupt,
                l_clean,
                inj_llm.corrupted_indices,
                inj_llm.granularity,
                len(inj_llm.df),
                len(clean_llm_batch),
            )
            cached_llm[ptype] = llm_metrics

        # (d) Hybrid Pipeline
        if TIER_ASSIGNMENT[ptype] == "tier3_hybrid_llm" and ptype in cached_hybrid and not live_llm:
            hybrid_metrics = cached_hybrid[ptype]
        else:
            h_corrupt = run_hybrid_detector(inj.df, ptype, baseline, use_llm=True)
            h_clean = run_hybrid_detector(clean_batch, ptype, baseline, use_llm=True)
            hybrid_metrics = _score_detector(
                h_corrupt, h_clean, inj.corrupted_indices, inj.granularity, len(inj.df), len(clean_batch)
            )
            cached_hybrid[ptype] = hybrid_metrics

        results[ptype] = {
            "granularity": inj.granularity,
            "hybrid_tier": TIER_ASSIGNMENT[ptype],
            "rule": rule_metrics,
            "statistical": stat_metrics,
            "llm": llm_metrics,
            "hybrid": hybrid_metrics,
        }

    llm_cache_path.write_text(json.dumps(cached_llm, indent=2), encoding="utf-8")
    hybrid_cache_path.write_text(json.dumps(cached_hybrid, indent=2), encoding="utf-8")

    # End-to-end hybrid aggregate across all 12 checks
    avg_det = round(sum(v["hybrid"]["detection_rate_pct"] for v in results.values()) / len(results), 1)
    avg_fa = round(sum(v["hybrid"]["false_alarm_rate_pct"] for v in results.values()) / len(results), 2)
    total_hybrid_cost_1m = round(sum(v["hybrid"]["cost_per_1m_usd"] for v in results.values()), 2)
    total_llm_only_cost_1m = round(sum(v["llm"]["cost_per_1m_usd"] for v in results.values()), 2)

    summary = {
        "batch_rows_rules_stat_hybrid": batch_rows,
        "batch_rows_llm_only": llm_rows,
        "per_problem": results,
        "end_to_end_hybrid": {
            "avg_detection_rate_pct": avg_det,
            "avg_false_alarm_rate_pct": avg_fa,
            "total_cost_per_1m_rows_usd": total_hybrid_cost_1m,
            "llm_only_total_cost_per_1m_rows_usd": total_llm_only_cost_1m,
            "cost_reduction_pct": round(
                100.0 * (1.0 - total_hybrid_cost_1m / max(total_llm_only_cost_1m, 0.01)), 1
            ),
        },
    }
    (RESULTS_DIR / "benchmark_12x3.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-llm", action="store_true")
    parser.add_argument("--batch-rows", type=int, default=400)
    parser.add_argument("--llm-rows", type=int, default=40)
    args = parser.parse_args()
    out = run_benchmark(live_llm=args.live_llm, batch_rows=args.batch_rows, llm_rows=args.llm_rows)
    print(json.dumps(out["end_to_end_hybrid"], indent=2))
