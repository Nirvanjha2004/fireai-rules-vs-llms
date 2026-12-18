"""Single-command entrypoint reproducing all Project B profiling, tests, and 12x3 benchmarks.

Usage:
    python -m project_b.run_all            # Fast offline reproduction using saved LLM snapshots
    python -m project_b.run_all --live-llm # Re-run all live Gemini API detector benchmarks
"""

from __future__ import annotations

import argparse
import subprocess
import sys

from tabulate import tabulate

from project_b.evaluate import run_benchmark
from project_b.injector import PROBLEM_TYPES
from project_b.profiler import profile_raw_data


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproduce all Project B numbers.")
    parser.add_argument("--live-llm", action="store_true", help="Re-run live Gemini API calls.")
    args = parser.parse_args()

    print("=== 1. Running Project B Pytest Suite ===")
    rc = subprocess.call([sys.executable, "-m", "pytest", "project_b/tests", "-q"])
    if rc != 0:
        sys.exit(rc)

    print("\n=== 2. Raw 2023 NYC 311 Data Profile ===")
    prof = profile_raw_data()
    p_rows = [[i["issue"], i["count"], f"{i['pct']}%"] for i in prof["issues_found"]]
    print(
        f"Profiled {prof['total_rows_profiled']:,} raw 2023 NYC 311 rows "
        f"({prof['clean_rows_after_strict_filter']:,} clean after strict filtering)."
    )
    print(tabulate(p_rows, headers=["Real Issue in 2023 Data", "Count", "% of Rows"], tablefmt="github"))

    print("\n=== 3. 12 Problem Types x 3 Detector Families + Hybrid Pipeline ===")
    bench = run_benchmark(live_llm=args.live_llm)
    rows = []
    for pt in PROBLEM_TYPES:
        d = bench["per_problem"][pt]
        rows.append(
            [
                pt,
                f"{d['rule']['detection_rate_pct']}% / {d['rule']['false_alarm_rate_pct']}%",
                f"{d['statistical']['detection_rate_pct']}% / {d['statistical']['false_alarm_rate_pct']}%",
                f"{d['llm']['detection_rate_pct']}% / {d['llm']['false_alarm_rate_pct']}%",
                f"${d['llm']['cost_per_1m_usd']:.1f}",
                d["hybrid_tier"],
                f"{d['hybrid']['detection_rate_pct']}% / {d['hybrid']['false_alarm_rate_pct']}%",
                f"${d['hybrid']['cost_per_1m_usd']:.2f}",
            ]
        )
    print(
        tabulate(
            rows,
            headers=[
                "Problem Type",
                "Rule (Det/FA)",
                "Stat (Det/FA)",
                "LLM (Det/FA)",
                "LLM $/1M",
                "Hybrid Tier",
                "Hybrid (Det/FA)",
                "Hybrid $/1M",
            ],
            tablefmt="github",
        )
    )

    e2e = bench["end_to_end_hybrid"]
    print("\n=== 4. End-to-End Hybrid Summary ===")
    print(
        f"Avg Detection: {e2e['avg_detection_rate_pct']}% | "
        f"Avg Clean False Alarms: {e2e['avg_false_alarm_rate_pct']}% | "
        f"Hybrid Cost/1M rows: ${e2e['total_cost_per_1m_rows_usd']:.2f} "
        f"(vs LLM-only ${e2e['llm_only_total_cost_per_1m_rows_usd']:.2f} -> {e2e['cost_reduction_pct']}% cost reduction)"
    )


if __name__ == "__main__":
    main()
