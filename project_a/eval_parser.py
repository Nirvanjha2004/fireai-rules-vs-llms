"""Benchmark runner for the plain-language input parser across all 50 NL cases."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from project_a.parser import parse_user_text

TESTS_DIR = Path(__file__).resolve().parent / "tests"
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def run_parser_benchmark() -> dict:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    cases = json.loads((TESTS_DIR / "nl_cases.json").read_text(encoding="utf-8"))

    records = []
    status_correct = 0
    fields_exact = 0
    complete_cases = 0
    clarification_cases = 0
    clarification_caught = 0
    false_clarifications = 0
    latencies = []
    costs = []

    for c in cases:
        res, metrics = parse_user_text(c["text"])
        latencies.append(metrics.latency_ms)
        costs.append(metrics.cost_usd)

        expected_status = c["expected_status"]
        s_ok = res.status == expected_status
        if s_ok:
            status_correct += 1

        field_mismatches = {}
        if expected_status == "complete":
            complete_cases += 1
            if res.status == "needs_clarification":
                false_clarifications += 1
            elif res.taxpayer_input is not None:
                got = res.taxpayer_input.model_dump()
                for k, v in c.get("expected_fields", {}).items():
                    if got.get(k) != v:
                        field_mismatches[k] = {"expected": v, "got": got.get(k)}
                if not field_mismatches:
                    fields_exact += 1
        else:
            clarification_cases += 1
            if res.status == "needs_clarification" and len(res.clarifying_questions) > 0:
                clarification_caught += 1

        records.append(
            {
                "id": c["id"],
                "style": c["style"],
                "expected_status": expected_status,
                "got_status": res.status,
                "status_ok": s_ok,
                "field_mismatches": field_mismatches,
                "clarifying_questions": res.clarifying_questions,
                "latency_ms": metrics.latency_ms,
                "cost_usd": metrics.cost_usd,
                "error": metrics.error,
            }
        )

    summary = {
        "total_cases": len(cases),
        "status_accuracy_pct": round(100.0 * status_correct / len(cases), 1),
        "complete_cases": complete_cases,
        "complete_fields_exact": fields_exact,
        "complete_fields_exact_pct": round(100.0 * fields_exact / complete_cases, 1),
        "false_clarifications": false_clarifications,
        "clarification_cases": clarification_cases,
        "clarification_caught": clarification_caught,
        "clarification_recall_pct": round(100.0 * clarification_caught / clarification_cases, 1),
        "p50_latency_ms": round(statistics.median(latencies), 1),
        "p95_latency_ms": round(sorted(latencies)[int(0.95 * len(latencies)) - 1], 1),
        "cost_per_1k_usd": round((sum(costs) / len(costs)) * 1000.0, 4),
        "records": records,
    }
    (RESULTS_DIR / "parser_eval.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    s = run_parser_benchmark()
    print(json.dumps({k: v for k, v in s.items() if k != "records"}, indent=2))
