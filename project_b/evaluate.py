"""Task 4 & 5: Full 12x3 + Hybrid Pipeline Benchmark Harness for Project B.

Evaluation protocol:
  - Baselines (ZIP->borough map, allowed descriptors / PMI, per-agency null rates) are learned from
    the reference period only (Jan-Aug 2023). Clean evaluation batches come from the held-out
    Oct-Nov 2023 rows, filtered by structural invariants only, so they still contain whatever real
    quirks the detectors would meet in production.
  - Each problem type is injected into N_SEEDS different clean batches (400 rows each, 8% rate,
    different random seed per batch). Rule, statistical and hybrid detectors are scored on every
    seed; results are reported as mean / min / max.
  - LLM-only review runs on the seed-0 batch: the identical corrupted and clean batch the other
    families see on seed 0, so that column is directly comparable to the seed-0 numbers.
  - Batch-level checks (dropped column, null spike) score 100/0 per seed, so their mean is the
    fraction of seeds detected (detection) or falsely alerted (false alarm).
  - Failed LLM calls are counted (`llm_errors`); rows in a failed call count as not detected.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

import pandas as pd

from project_b.data_loader import load_eval_setup
from project_b.detectors import DetectorResult
from project_b.detectors.llm_detectors import run_llm_detector
from project_b.detectors.rule_detectors import run_rule_detector
from project_b.detectors.stat_detectors import run_stat_detector
from project_b.hybrid_pipeline import TIER_ASSIGNMENT, run_hybrid_detector
from project_b.injector import PROBLEM_TYPES, inject_corruption

RESULTS_DIR = Path(__file__).resolve().parent / "results"
CACHE_VERSION = "v2-temporal-holdout-5seed-diverse-injection"
N_SEEDS = 5
BATCH_ROWS = 400
RATE = 0.08


def make_clean_batches(pool: pd.DataFrame, n_batches: int, rows: int) -> list[pd.DataFrame]:
    """Disjoint, time-contiguous batches (a batch = one ingestion window)."""
    ordered = pool.assign(_ts=pd.to_datetime(pool["created_date"], errors="coerce")).sort_values("_ts")
    ordered = ordered.drop(columns="_ts").reset_index(drop=True)
    if len(ordered) < n_batches * rows:
        raise ValueError(f"Eval pool has {len(ordered)} rows; need {n_batches * rows}.")
    return [ordered.iloc[i * rows : (i + 1) * rows].copy().reset_index(drop=True) for i in range(n_batches)]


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
        fa_rate = (100.0 * len(res_clean.flagged_indices) / n_clean_rows) if n_clean_rows else 0.0

    total_rows = n_corrupt_rows + n_clean_rows
    total_ms = max(res_corrupt.latency_ms + res_clean.latency_ms, 0.001)
    total_cost = res_corrupt.cost_usd + res_clean.cost_usd
    return {
        "detection_rate_pct": round(det_rate, 1),
        "false_alarm_rate_pct": round(fa_rate, 2),
        "cost_per_1m_usd": round((total_cost / total_rows) * 1_000_000.0, 2) if total_rows else 0.0,
        "throughput_rps": round(total_rows / (total_ms / 1000.0), 1),
        "llm_calls": res_corrupt.llm_calls + res_clean.llm_calls,
        "llm_errors": res_corrupt.llm_errors + res_clean.llm_errors,
        "sample_alert": res_corrupt.explanation[:200],
    }


def _aggregate(per_seed: list[dict[str, Any]]) -> dict[str, Any]:
    det = [m["detection_rate_pct"] for m in per_seed]
    fa = [m["false_alarm_rate_pct"] for m in per_seed]
    return {
        "seeds": len(per_seed),
        "detection_rate_pct": round(statistics.mean(det), 1),
        "detection_min_pct": min(det),
        "detection_max_pct": max(det),
        "false_alarm_rate_pct": round(statistics.mean(fa), 2),
        "false_alarm_min_pct": min(fa),
        "false_alarm_max_pct": max(fa),
        "cost_per_1m_usd": round(statistics.mean(m["cost_per_1m_usd"] for m in per_seed), 2),
        "throughput_rps": round(statistics.mean(m["throughput_rps"] for m in per_seed), 1),
        "llm_calls": sum(m.get("llm_calls", 0) for m in per_seed),
        "llm_errors": sum(m.get("llm_errors", 0) for m in per_seed),
        "seed0": per_seed[0],
        "sample_alert": per_seed[0]["sample_alert"],
    }


def _load_cache(path: Path, live_llm: bool) -> dict[str, Any]:
    if live_llm or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("cache_version") != CACHE_VERSION:
        raise RuntimeError(
            f"{path.name} was produced by a different evaluation protocol; re-run with --live-llm."
        )
    return data["results"]


def run_benchmark(live_llm: bool = False) -> dict[str, Any]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    baseline, pool = load_eval_setup()
    batches = make_clean_batches(pool, N_SEEDS, BATCH_ROWS)

    llm_cache_path = RESULTS_DIR / "llm_detectors_eval.json"
    hybrid_cache_path = RESULTS_DIR / "hybrid_eval.json"
    cached_llm = _load_cache(llm_cache_path, live_llm)
    cached_hybrid = _load_cache(hybrid_cache_path, live_llm)

    results: dict[str, dict[str, Any]] = {}
    for idx, ptype in enumerate(PROBLEM_TYPES):
        rule_runs, stat_runs, hyb_runs = [], [], []
        llm_metrics: dict[str, Any] | None = cached_llm.get(ptype)
        hyb_cache_pt: dict[str, Any] = cached_hybrid.setdefault(ptype, {})

        for s, clean_batch in enumerate(batches):
            inj = inject_corruption(clean_batch, ptype, baseline, rate=RATE, seed=1000 * s + idx)
            args = (inj.corrupted_indices, inj.granularity, len(inj.df), len(clean_batch))

            rule_runs.append(
                _score_detector(
                    run_rule_detector(inj.df, ptype, baseline), run_rule_detector(clean_batch, ptype, baseline), *args
                )
            )
            stat_runs.append(
                _score_detector(
                    run_stat_detector(inj.df, ptype, baseline), run_stat_detector(clean_batch, ptype, baseline), *args
                )
            )

            if TIER_ASSIGNMENT[ptype] == "tier3_hybrid_llm" and str(s) in hyb_cache_pt:
                hyb_runs.append(hyb_cache_pt[str(s)])
            else:
                h = _score_detector(
                    run_hybrid_detector(inj.df, ptype, baseline, use_llm=True),
                    run_hybrid_detector(clean_batch, ptype, baseline, use_llm=True),
                    *args,
                )
                hyb_runs.append(h)
                if TIER_ASSIGNMENT[ptype] == "tier3_hybrid_llm":
                    hyb_cache_pt[str(s)] = h

            if s == 0 and llm_metrics is None:
                llm_metrics = _score_detector(
                    run_llm_detector(inj.df, ptype, baseline),
                    run_llm_detector(clean_batch, ptype, baseline),
                    *args,
                )
                cached_llm[ptype] = llm_metrics
                # Persist incrementally so an interrupted live run keeps its progress.
                llm_cache_path.write_text(
                    json.dumps({"cache_version": CACHE_VERSION, "results": cached_llm}, indent=2), encoding="utf-8"
                )

        hybrid_cache_path.write_text(
            json.dumps({"cache_version": CACHE_VERSION, "results": cached_hybrid}, indent=2), encoding="utf-8"
        )
        results[ptype] = {
            "granularity": inject_corruption(batches[0], ptype, baseline, rate=RATE, seed=idx).granularity,
            "hybrid_tier": TIER_ASSIGNMENT[ptype],
            "rule": _aggregate(rule_runs),
            "statistical": _aggregate(stat_runs),
            "llm": {**llm_metrics, "seeds": 1, "note": "seed-0 batch only (same batch as rule/stat seed0)"},
            "hybrid": _aggregate(hyb_runs),
        }

    avg_det = round(statistics.mean(v["hybrid"]["detection_rate_pct"] for v in results.values()), 1)
    avg_fa = round(statistics.mean(v["hybrid"]["false_alarm_rate_pct"] for v in results.values()), 2)
    total_hybrid_cost_1m = round(sum(v["hybrid"]["cost_per_1m_usd"] for v in results.values()), 2)
    total_llm_only_cost_1m = round(sum(v["llm"]["cost_per_1m_usd"] for v in results.values()), 2)

    summary = {
        "protocol": {
            "cache_version": CACHE_VERSION,
            "seeds": N_SEEDS,
            "batch_rows": BATCH_ROWS,
            "injection_rate": RATE,
            "baseline_period": baseline.get("reference_period"),
            "baseline_rows": baseline.get("clean_rows"),
            "eval_pool_rows": len(pool),
        },
        "per_problem": results,
        "end_to_end_hybrid": {
            "avg_detection_rate_pct": avg_det,
            "avg_false_alarm_rate_pct": avg_fa,
            "total_cost_per_1m_rows_usd": total_hybrid_cost_1m,
            "llm_only_total_cost_per_1m_rows_usd": total_llm_only_cost_1m,
            "cost_reduction_pct": round(100.0 * (1.0 - total_hybrid_cost_1m / max(total_llm_only_cost_1m, 0.01)), 1),
            "hybrid_llm_errors": sum(v["hybrid"]["llm_errors"] for v in results.values()),
            "llm_only_errors": sum(v["llm"].get("llm_errors", 0) for v in results.values()),
        },
    }
    (RESULTS_DIR / "benchmark_12x3.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-llm", action="store_true")
    args = parser.parse_args()
    out = run_benchmark(live_llm=args.live_llm)
    print(json.dumps(out["end_to_end_hybrid"], indent=2))
