"""Single-command entrypoint reproducing all Project A tests and benchmark tables.

Usage:
    python -m project_a.run_all            # Fast offline reproduction using saved LLM snapshots
    python -m project_a.run_all --live-llm # Re-run all live Gemini API benchmarks
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from tabulate import tabulate

from project_a.eval_parser import run_parser_benchmark
from project_a.evaluate import RESULTS_DIR, run_fy_benchmark


def _format_engine_table(bench: dict) -> str:
    rows = []
    for key, label in [
        ("hand_coded", "A. Hand-Coded Rules"),
        ("llm_query", "B. LLM at Query Time"),
        ("llm_compiled_raw", "C1. LLM-Compiled (Raw)"),
        ("llm_compiled_reviewed", "C2. LLM-Compiled (Reviewed)"),
    ]:
        m = bench[key]
        rows.append(
            [
                label,
                f"{m['rupee_exact']}/{m['cases_evaluated']} ({m['rupee_exact_pct']}%)"
                + (f" [{m['rupee_exact_pct_answered']}% of {m['answered']} answered; {m['api_errors']} API err]" if m.get("api_errors") else ""),
                m["determinism_10x"],
                f"{m['p50_latency_ms']} ms",
                f"{m['p95_latency_ms']} ms",
                f"${m['cost_per_1k_usd']:.4f}",
                f"{m['clause_auditability_pct']}%",
            ]
        )
    return tabulate(
        rows,
        headers=[
            "Implementation",
            "Rupee-Exact",
            "10x Determinism",
            "p50 Latency",
            "p95 Latency",
            "Cost / 1k Req",
            "Clause Audit",
        ],
        tablefmt="github",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproduce all Project A numbers.")
    parser.add_argument("--live-llm", action="store_true", help="Re-run live Gemini API calls.")
    parser.add_argument("--llm-sample", type=int, default=30, help="Stratified LLM sample size.")
    args = parser.parse_args()

    print("=== 1. Running Pytest Suite (Hand-Coded & Compiled Rules) ===")
    rc = subprocess.call([sys.executable, "-m", "pytest", "project_a/tests", "-q"])
    if rc != 0:
        sys.exit(rc)

    print("\n=== 2. FY 2024-25 Benchmark (Baseline — Finance Act 2024) ===")
    fy24 = run_fy_benchmark("2024-25", live_llm=args.live_llm, llm_sample=args.llm_sample)
    print(_format_engine_table(fy24))

    print("\n=== 3. FY 2025-26 Benchmark (Law Change — Finance Act 2025) ===")
    fy25 = run_fy_benchmark("2025-26", live_llm=args.live_llm, llm_sample=min(args.llm_sample, 20))
    print(_format_engine_table(fy25))

    print("\n=== 4. Plain-Language Input Parser (50 Cases: English, Hinglish, Incomplete, Contradictory) ===")
    parser_cache = RESULTS_DIR / "parser_eval.json"
    if args.live_llm or not parser_cache.exists():
        p_res = run_parser_benchmark()
    else:
        p_res = json.loads(parser_cache.read_text(encoding="utf-8"))

    p_rows = [
        ["Total NL Cases", p_res["total_cases"]],
        ["API Errors (excluded below; counted as misses in strict)", p_res.get("api_errors", 0)],
        ["Status Accuracy (answered / strict)", f"{p_res['status_accuracy_pct']}% / {p_res.get('status_accuracy_strict_pct', '-')}%"],
        ["Complete Cases Field-Exact", f"{p_res['complete_fields_exact']}/{p_res.get('complete_cases_answered', p_res['complete_cases'])} ({p_res['complete_fields_exact_pct']}%)"],
        ["Incomplete/Contradictory Clarification Recall (answered / strict)", f"{p_res['clarification_caught']}/{p_res.get('clarification_cases_answered', p_res['clarification_cases'])} ({p_res['clarification_recall_pct']}%) / {p_res.get('clarification_recall_strict_pct', '-')}%"],
        ["False Clarifications", p_res["false_clarifications"]],
        ["p50 / p95 Latency", f"{p_res['p50_latency_ms']} ms / {p_res['p95_latency_ms']} ms"],
        ["Cost / 1k Requests", f"${p_res['cost_per_1k_usd']:.4f}"],
    ]
    print(tabulate(p_rows, headers=["Metric", "Value"], tablefmt="github"))


if __name__ == "__main__":
    main()
