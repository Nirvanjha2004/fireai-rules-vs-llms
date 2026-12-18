"""Comprehensive benchmark & evaluation harness for Project A.

Measures all three implementations (Hand-Coded Rules, LLM at Query Time, LLM-Compiled Rules)
across:
  - Rupee-exact accuracy (full 220-case suite for deterministic engines; 30-case stratified
    suite across all 8 categories for LLM-at-query-time, or full with --full-llm)
  - Determinism (10x repeated runs on the exact same input)
  - Latency (p50 / p95 ms)
  - Cost per 1,000 requests (USD)
  - Clause-level auditability (% of outputs where every rupee traces to an official clause)
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Any

from project_a.engines.hand_coded import calculate_tax as calc_hand_coded, round_nearest_10
from project_a.engines.llm_compiled import calculate_tax as calc_llm_compiled
from project_a.engines.llm_query import calculate_tax_llm
from project_a.schemas import FinancialYear, TaxpayerInput

TESTS_DIR = Path(__file__).resolve().parent / "tests"
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def load_cases(fy: FinancialYear) -> list[dict[str, Any]]:
    fname = "cases_fy24_25.json" if fy == "2024-25" else "cases_fy25_26.json"
    return json.loads((TESTS_DIR / fname).read_text(encoding="utf-8"))


def select_stratified_cases(cases: list[dict[str, Any]], max_n: int = 30) -> list[dict[str, Any]]:
    """Pick a balanced stratified subset covering every test category and ITD-verified anchors."""
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for c in cases:
        by_cat.setdefault(c["category"], []).append(c)

    selected: list[dict[str, Any]] = []
    # Prioritize ITD-verified cases round-robin across categories
    cats = list(by_cat.keys())
    per_cat_idx = {k: 0 for k in cats}
    for k in cats:
        by_cat[k].sort(key=lambda x: (not x.get("verified_itd", False), x["id"]))

    while len(selected) < max_n:
        progressed = False
        for k in cats:
            if len(selected) >= max_n:
                break
            idx = per_cat_idx[k]
            if idx < len(by_cat[k]):
                selected.append(by_cat[k][idx])
                per_cat_idx[k] += 1
                progressed = True
        if not progressed:
            break
    return selected


def eval_deterministic_engine(
    name: str, fn, cases: list[dict[str, Any]], det_case: dict[str, Any]
) -> dict[str, Any]:
    exact = 0
    old_exact = 0
    new_exact = 0
    rec_exact = 0
    audit_ok = 0
    latencies: list[float] = []
    failures: list[dict[str, Any]] = []

    for c in cases:
        inp = TaxpayerInput(**c["input"])
        t0 = time.perf_counter()
        res = fn(inp)
        latencies.append((time.perf_counter() - t0) * 1000.0)

        exp = c["expected"]
        o_ok = res.old_regime.total_tax == exp["old_tax"]
        n_ok = res.new_regime.total_tax == exp["new_tax"]
        r_ok = res.recommended_regime == exp["recommended_regime"]
        if o_ok:
            old_exact += 1
        if n_ok:
            new_exact += 1
        if r_ok:
            rec_exact += 1
        if o_ok and n_ok and r_ok:
            exact += 1
        else:
            failures.append(
                {
                    "id": c["id"],
                    "category": c["category"],
                    "exp_old": exp["old_tax"],
                    "got_old": res.old_regime.total_tax,
                    "exp_new": exp["new_tax"],
                    "got_new": res.new_regime.total_tax,
                }
            )

        # Clause-level audit check
        all_traced = True
        for b in (res.old_regime, res.new_regime):
            if not b.trace or not all(s.clause_ref.strip() for s in b.trace):
                all_traced = False
            recomputed = round_nearest_10(
                b.slab_tax - b.rebate_87a - b.rebate_marginal_relief + b.surcharge + b.cess
            )
            if recomputed != b.total_tax:
                all_traced = False
        if all_traced:
            audit_ok += 1

    # 10x determinism test
    det_inp = TaxpayerInput(**det_case["input"])
    runs = [fn(det_inp).model_dump() for _ in range(10)]
    det_consistent = sum(1 for r in runs if r == runs[0])

    s_lat = sorted(latencies)
    return {
        "engine": name,
        "cases_evaluated": len(cases),
        "rupee_exact": exact,
        "rupee_exact_pct": round(100.0 * exact / len(cases), 2),
        "old_exact_pct": round(100.0 * old_exact / len(cases), 2),
        "new_exact_pct": round(100.0 * new_exact / len(cases), 2),
        "rec_exact_pct": round(100.0 * rec_exact / len(cases), 2),
        "determinism_10x": f"{det_consistent}/10",
        "p50_latency_ms": round(statistics.median(s_lat), 4),
        "p95_latency_ms": round(s_lat[int(0.95 * len(s_lat)) - 1], 4),
        "cost_per_1k_usd": 0.0,
        "clause_auditability_pct": round(100.0 * audit_ok / len(cases), 2),
        "sample_failures": failures[:10],
    }


def eval_llm_query_engine(
    fy: FinancialYear, cases: list[dict[str, Any]], det_case: dict[str, Any]
) -> dict[str, Any]:
    exact = 0
    old_exact = 0
    new_exact = 0
    rec_exact = 0
    audit_ok = 0
    errors = 0
    latencies: list[float] = []
    costs: list[float] = []
    failures: list[dict[str, Any]] = []

    for c in cases:
        inp = TaxpayerInput(**c["input"])
        res, m = calculate_tax_llm(inp)
        latencies.append(m.latency_ms)
        costs.append(m.cost_usd)

        if res is None:
            errors += 1
            failures.append({"id": c["id"], "category": c["category"], "error": m.error})
            continue

        exp = c["expected"]
        o_ok = res.old_regime.total_tax == exp["old_tax"]
        n_ok = res.new_regime.total_tax == exp["new_tax"]
        r_ok = res.recommended_regime == exp["recommended_regime"]
        if o_ok:
            old_exact += 1
        if n_ok:
            new_exact += 1
        if r_ok:
            rec_exact += 1
        if o_ok and n_ok and r_ok:
            exact += 1
        else:
            failures.append(
                {
                    "id": c["id"],
                    "category": c["category"],
                    "exp_old": exp["old_tax"],
                    "got_old": res.old_regime.total_tax,
                    "exp_new": exp["new_tax"],
                    "got_new": res.new_regime.total_tax,
                }
            )

        # Check if LLM output reconciles & cites clauses
        both_reconcile = True
        for b in (res.old_regime, res.new_regime):
            if not b.clauses_cited:
                both_reconcile = False
            recomputed = round_nearest_10(
                b.slab_tax - b.rebate_87a - b.rebate_marginal_relief + b.surcharge + b.cess
            )
            if recomputed != b.total_tax:
                both_reconcile = False
        if both_reconcile and o_ok and n_ok:
            audit_ok += 1

    # 10x determinism test on fixed tricky input
    det_inp = TaxpayerInput(**det_case["input"])
    det_outputs = []
    for _ in range(10):
        r, _ = calculate_tax_llm(det_inp, temperature=0.0)
        det_outputs.append(
            (r.old_regime.total_tax, r.new_regime.total_tax, r.recommended_regime) if r else None
        )
    most_common = max(set(det_outputs), key=det_outputs.count)
    det_consistent = det_outputs.count(most_common)

    s_lat = sorted(latencies)
    avg_cost = sum(costs) / len(costs) if costs else 0.0
    return {
        "engine": f"llm_query ({fy})",
        "cases_evaluated": len(cases),
        "api_errors": errors,
        "rupee_exact": exact,
        "rupee_exact_pct": round(100.0 * exact / len(cases), 2),
        "old_exact_pct": round(100.0 * old_exact / len(cases), 2),
        "new_exact_pct": round(100.0 * new_exact / len(cases), 2),
        "rec_exact_pct": round(100.0 * rec_exact / len(cases), 2),
        "determinism_10x": f"{det_consistent}/10",
        "determinism_unique_outputs": len(set(det_outputs)),
        "p50_latency_ms": round(statistics.median(s_lat), 1) if s_lat else 0.0,
        "p95_latency_ms": round(s_lat[int(0.95 * len(s_lat)) - 1], 1) if s_lat else 0.0,
        "cost_per_1k_usd": round(avg_cost * 1000.0, 4),
        "clause_auditability_pct": round(100.0 * audit_ok / len(cases), 2),
        "sample_failures": failures[:15],
    }


def run_fy_benchmark(fy: FinancialYear, live_llm: bool = False, llm_sample: int = 30) -> dict[str, Any]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    cases = load_cases(fy)
    # Use a tricky marginal-relief case for 10x determinism test
    det_case = next(
        (c for c in cases if "marginal_relief" in c["category"] or "crossover" in c["category"]),
        cases[len(cases) // 2],
    )

    hand = eval_deterministic_engine("hand_coded", calc_hand_coded, cases, det_case)
    comp_raw = eval_deterministic_engine(
        "llm_compiled_raw", lambda x: calc_llm_compiled(x, use_raw=True), cases, det_case
    )
    comp_rev = eval_deterministic_engine(
        "llm_compiled_reviewed", lambda x: calc_llm_compiled(x, use_raw=False), cases, det_case
    )

    slug = fy.replace("-", "_")
    llm_cache_path = RESULTS_DIR / f"llm_query_fy{slug}.json"
    if live_llm or not llm_cache_path.exists():
        sample = cases if llm_sample >= len(cases) else select_stratified_cases(cases, llm_sample)
        llm_res = eval_llm_query_engine(fy, sample, det_case)
        llm_cache_path.write_text(json.dumps(llm_res, indent=2), encoding="utf-8")
    else:
        llm_res = json.loads(llm_cache_path.read_text(encoding="utf-8"))

    summary = {
        "financial_year": fy,
        "hand_coded": hand,
        "llm_query": llm_res,
        "llm_compiled_raw": comp_raw,
        "llm_compiled_reviewed": comp_rev,
    }
    (RESULTS_DIR / f"benchmark_fy{slug}.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fy", choices=["2024-25", "2025-26"], default="2024-25")
    parser.add_argument("--live-llm", action="store_true")
    parser.add_argument("--llm-sample", type=int, default=30)
    args = parser.parse_args()
    summary = run_fy_benchmark(args.fy, live_llm=args.live_llm, llm_sample=args.llm_sample)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
