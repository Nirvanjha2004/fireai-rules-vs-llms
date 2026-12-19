"""Comprehensive benchmark & evaluation harness for Project A.

Measures all three implementations (Hand-Coded Rules, LLM at Query Time, LLM-Compiled Rules)
across:
  - Rupee-exact accuracy (full suite for deterministic engines; stratified subset for
    LLM-at-query-time, or full with --llm-sample >= suite size). API errors are reported
    separately from wrong answers.
  - Determinism (10x repeated runs on each of several fixed inputs)
  - Latency (p50 / p95 ms, successful calls only)
  - Cost per 1,000 requests (USD)
  - Clause-level auditability, measured independently of correctness: an output is auditable when
    (1) every non-zero component (slab tax, 87A rebate / marginal relief, surcharge, cess) is backed
    by a cited clause for that component, and (2) the components reconcile arithmetically to the
    reported total. A wrong answer can still be auditable (you can see exactly where it went wrong).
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

# Keywords a cited clause must contain to back each non-zero component.
COMPONENT_CLAUSE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "slab_tax": ("115bac", "first schedule", "slab"),
    "rebate": ("87a",),
    "surcharge": ("surcharge", "first schedule"),
    "cess": ("cess",),
}

DETERMINISM_INPUTS_DETERMINISTIC = 5
DETERMINISM_INPUTS_LLM = 3


def load_cases(fy: FinancialYear) -> list[dict[str, Any]]:
    fname = "cases_fy24_25.json" if fy == "2024-25" else "cases_fy25_26.json"
    return json.loads((TESTS_DIR / fname).read_text(encoding="utf-8"))


def select_stratified_cases(cases: list[dict[str, Any]], max_n: int = 30) -> list[dict[str, Any]]:
    """Pick a balanced stratified subset covering every test category (round-robin)."""
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for c in cases:
        by_cat.setdefault(c["category"], []).append(c)

    selected: list[dict[str, Any]] = []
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


def select_determinism_cases(cases: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    """Fixed tricky inputs: prefer marginal-relief / crossover / surcharge / age categories."""
    priority = ("marginal_relief", "crossover", "surcharge", "age", "hra")
    picked: list[dict[str, Any]] = []
    for key in priority:
        for c in cases:
            if key in c["category"] and c not in picked:
                picked.append(c)
                break
        if len(picked) >= n:
            break
    for c in cases:
        if len(picked) >= n:
            break
        if c not in picked:
            picked.append(c)
    return picked[:n]


def _p95(sorted_vals: list[float]) -> float:
    return sorted_vals[max(0, int(0.95 * len(sorted_vals)) - 1)] if sorted_vals else 0.0


def _clause_backed(clauses: list[str], component: str) -> bool:
    keys = COMPONENT_CLAUSE_KEYWORDS[component]
    return any(any(k in cl.lower() for k in keys) for cl in clauses)


def audit_breakdown(
    clauses: list[str],
    slab_tax: float,
    rebate_total: float,
    surcharge: float,
    cess: float,
    tax_after_rebate: float | None,
    total_tax: int,
) -> bool:
    """Correctness-independent audit: every non-zero component cited + components reconcile."""
    if not clauses or not all(str(c).strip() for c in clauses):
        return False
    for comp, val in (("slab_tax", slab_tax), ("rebate", rebate_total), ("surcharge", surcharge), ("cess", cess)):
        if abs(val) > 0.5 and not _clause_backed(clauses, comp):
            return False
    after_rebate = tax_after_rebate if tax_after_rebate is not None else max(0.0, slab_tax - rebate_total)
    if abs(max(0.0, slab_tax - rebate_total) - after_rebate) > 1.0:
        return False
    return round_nearest_10(after_rebate + surcharge + cess) == total_tax


def _audit_engine_result(b) -> bool:
    # Each trace step names its component (`step`) and cites the statute (`clause_ref`).
    if not all(s.clause_ref.strip() for s in b.trace):
        return False
    clauses = [f"{s.step} :: {s.clause_ref}" for s in b.trace]
    # Taxable income must also reconcile with the itemised deductions.
    if b.raw_taxable_income != max(0, b.gross_salary - b.deductions.total):
        return False
    return audit_breakdown(
        clauses,
        b.slab_tax,
        b.rebate_87a + b.rebate_marginal_relief,
        b.surcharge,
        b.cess,
        b.tax_after_rebate,
        b.total_tax,
    )


def eval_deterministic_engine(
    name: str, fn, cases: list[dict[str, Any]], det_cases: list[dict[str, Any]]
) -> dict[str, Any]:
    exact = old_exact = new_exact = rec_exact = audit_ok = 0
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
        old_exact += o_ok
        new_exact += n_ok
        rec_exact += r_ok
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
        if all(_audit_engine_result(b) for b in (res.old_regime, res.new_regime)):
            audit_ok += 1

    # 10x determinism on each of several fixed inputs
    det_consistent_inputs = 0
    for dc in det_cases:
        det_inp = TaxpayerInput(**dc["input"])
        runs = [fn(det_inp).model_dump() for _ in range(10)]
        if all(r == runs[0] for r in runs):
            det_consistent_inputs += 1

    s_lat = sorted(latencies)
    n = len(cases)
    return {
        "engine": name,
        "cases_evaluated": n,
        "api_errors": 0,
        "answered": n,
        "rupee_exact": exact,
        "rupee_exact_pct": round(100.0 * exact / n, 2),
        "rupee_exact_pct_answered": round(100.0 * exact / n, 2),
        "old_exact_pct": round(100.0 * old_exact / n, 2),
        "new_exact_pct": round(100.0 * new_exact / n, 2),
        "rec_exact_pct": round(100.0 * rec_exact / n, 2),
        "determinism_10x": f"{det_consistent_inputs}/{len(det_cases)} inputs identical across 10 runs",
        "determinism_inputs": len(det_cases),
        "determinism_inputs_consistent": det_consistent_inputs,
        "p50_latency_ms": round(statistics.median(s_lat), 4),
        "p95_latency_ms": round(_p95(s_lat), 4),
        "cost_per_1k_usd": 0.0,
        "clause_auditability_pct": round(100.0 * audit_ok / n, 2),
        "silent_failures": len(failures),
        "sample_failures": failures[:25],
    }


def _llm_record(c: dict[str, Any], res, m) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "id": c["id"],
        "category": c["category"],
        "exp_old": c["expected"]["old_tax"],
        "exp_new": c["expected"]["new_tax"],
        "exp_rec": c["expected"]["recommended_regime"],
        "latency_ms": m.latency_ms,
        "cost_usd": m.cost_usd,
        "error": m.error,
    }
    if res is not None:
        rec["output"] = res.model_dump()
    return rec


def summarize_llm_records(
    fy: str, records: list[dict[str, Any]], det_runs: list[list[Any]]
) -> dict[str, Any]:
    """Compute LLM-at-query-time metrics from per-case records (live or cached)."""
    answered = [r for r in records if r.get("output") is not None]
    errors = len(records) - len(answered)
    exact = old_exact = new_exact = rec_exact = audit_ok = 0
    failures: list[dict[str, Any]] = []
    for r in answered:
        out = r["output"]
        o_ok = out["old_regime"]["total_tax"] == r["exp_old"]
        n_ok = out["new_regime"]["total_tax"] == r["exp_new"]
        r_ok = out["recommended_regime"] == r["exp_rec"]
        old_exact += o_ok
        new_exact += n_ok
        rec_exact += r_ok
        if o_ok and n_ok and r_ok:
            exact += 1
        else:
            failures.append(
                {
                    "id": r["id"],
                    "category": r["category"],
                    "exp_old": r["exp_old"],
                    "got_old": out["old_regime"]["total_tax"],
                    "exp_new": r["exp_new"],
                    "got_new": out["new_regime"]["total_tax"],
                }
            )
        if all(
            audit_breakdown(
                b["clauses_cited"],
                b["slab_tax"],
                b["rebate_87a"] + b["rebate_marginal_relief"],
                b["surcharge"],
                b["cess"],
                None,
                b["total_tax"],
            )
            for b in (out["old_regime"], out["new_regime"])
        ):
            audit_ok += 1

    det_consistent_inputs = 0
    det_detail = []
    for outs in det_runs:
        outs_t = [tuple(o) if o is not None else None for o in outs]
        most_common = max(set(outs_t), key=outs_t.count)
        cnt = outs_t.count(most_common)
        det_detail.append({"modal_count": cnt, "unique_outputs": len(set(outs_t))})
        if cnt == len(outs_t) and most_common is not None:
            det_consistent_inputs += 1

    lat = sorted(r["latency_ms"] for r in answered)
    costs = [r["cost_usd"] for r in answered]
    n = len(records)
    na = len(answered)
    return {
        "engine": f"llm_query ({fy})",
        "cases_evaluated": n,
        "api_errors": errors,
        "answered": na,
        "rupee_exact": exact,
        "rupee_exact_pct": round(100.0 * exact / n, 2) if n else 0.0,
        "rupee_exact_pct_answered": round(100.0 * exact / na, 2) if na else 0.0,
        "old_exact_pct": round(100.0 * old_exact / na, 2) if na else 0.0,
        "new_exact_pct": round(100.0 * new_exact / na, 2) if na else 0.0,
        "rec_exact_pct": round(100.0 * rec_exact / na, 2) if na else 0.0,
        "determinism_10x": f"{det_consistent_inputs}/{len(det_runs)} inputs identical across 10 runs",
        "determinism_inputs": len(det_runs),
        "determinism_inputs_consistent": det_consistent_inputs,
        "determinism_detail": det_detail,
        "p50_latency_ms": round(statistics.median(lat), 1) if lat else 0.0,
        "p95_latency_ms": round(_p95(lat), 1),
        "cost_per_1k_usd": round(sum(costs) / len(costs) * 1000.0, 4) if costs else 0.0,
        "clause_auditability_pct": round(100.0 * audit_ok / na, 2) if na else 0.0,
        "silent_failures": len(failures),
        "sample_failures": failures[:25],
    }


def eval_llm_query_engine(
    fy: FinancialYear, cases: list[dict[str, Any]], det_cases: list[dict[str, Any]]
) -> dict[str, Any]:
    records = []
    for c in cases:
        res, m = calculate_tax_llm(TaxpayerInput(**c["input"]))
        records.append(_llm_record(c, res, m))

    det_runs: list[list[Any]] = []
    for dc in det_cases:
        det_inp = TaxpayerInput(**dc["input"])
        outs = []
        for _ in range(10):
            r, _m = calculate_tax_llm(det_inp, temperature=0.0)
            outs.append([r.old_regime.total_tax, r.new_regime.total_tax, r.recommended_regime] if r else None)
        det_runs.append(outs)

    summary = summarize_llm_records(fy, records, det_runs)
    summary["records"] = records
    summary["determinism_runs"] = det_runs
    return summary


def run_fy_benchmark(fy: FinancialYear, live_llm: bool = False, llm_sample: int = 30) -> dict[str, Any]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    cases = load_cases(fy)
    det_cases = select_determinism_cases(cases, DETERMINISM_INPUTS_DETERMINISTIC)

    hand = eval_deterministic_engine("hand_coded", calc_hand_coded, cases, det_cases)
    comp_raw = eval_deterministic_engine(
        "llm_compiled_raw", lambda x: calc_llm_compiled(x, use_raw=True), cases, det_cases
    )
    comp_rev = eval_deterministic_engine(
        "llm_compiled_reviewed", lambda x: calc_llm_compiled(x, use_raw=False), cases, det_cases
    )

    slug = fy.replace("-", "_")
    llm_cache_path = RESULTS_DIR / f"llm_query_fy{slug}.json"
    if live_llm or not llm_cache_path.exists():
        sample = cases if llm_sample >= len(cases) else select_stratified_cases(cases, llm_sample)
        llm_full = eval_llm_query_engine(fy, sample, det_cases[:DETERMINISM_INPUTS_LLM])
        llm_cache_path.write_text(json.dumps(llm_full, indent=2), encoding="utf-8")
    else:
        llm_full = json.loads(llm_cache_path.read_text(encoding="utf-8"))
        if "records" in llm_full:
            # Recompute metrics from cached raw records so metric definitions stay in sync.
            cached = llm_full
            llm_full = summarize_llm_records(fy, cached["records"], cached["determinism_runs"])
            llm_full["records"] = cached["records"]
            llm_full["determinism_runs"] = cached["determinism_runs"]
    llm_res = {k: v for k, v in llm_full.items() if k not in ("records", "determinism_runs")}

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
