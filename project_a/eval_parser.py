"""Benchmark runner for the plain-language input parser across all 50 NL cases.

API failures (e.g. Gemini 503s) are counted separately. The parser's fallback on an API error is
a generic "please rephrase" clarification; counting that as a correctly caught clarification would
inflate recall, so errored cases are excluded from the "answered" metrics and counted as misses in
the strict metrics.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

from project_a.parser import parse_user_text

TESTS_DIR = Path(__file__).resolve().parent / "tests"
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _pct(num: int, den: int) -> float:
    return round(100.0 * num / den, 1) if den else 0.0


def summarize_parser_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute parser metrics from per-case records (shared by live and offline runs)."""
    answered = [r for r in records if not r.get("error")]
    errors = len(records) - len(answered)

    complete = [r for r in records if r["expected_status"] == "complete"]
    clarify = [r for r in records if r["expected_status"] != "complete"]
    complete_ans = [r for r in complete if not r.get("error")]
    clarify_ans = [r for r in clarify if not r.get("error")]

    def fields_exact(r: dict[str, Any]) -> bool:
        return r["got_status"] == "complete" and not r["field_mismatches"]

    def caught(r: dict[str, Any]) -> bool:
        return r["got_status"] == "needs_clarification" and len(r["clarifying_questions"]) > 0

    lat = sorted(r["latency_ms"] for r in answered) or [0.0]
    costs = [r["cost_usd"] for r in answered]
    return {
        "total_cases": len(records),
        "api_errors": errors,
        "answered_cases": len(answered),
        "status_correct_answered": sum(r["status_ok"] for r in answered),
        "status_accuracy_pct": _pct(sum(r["status_ok"] for r in answered), len(answered)),
        "status_accuracy_strict_pct": _pct(sum(r["status_ok"] and not r.get("error") for r in records), len(records)),
        "complete_cases": len(complete),
        "complete_cases_answered": len(complete_ans),
        "complete_fields_exact": sum(fields_exact(r) for r in complete_ans),
        "complete_fields_exact_pct": _pct(sum(fields_exact(r) for r in complete_ans), len(complete_ans)),
        "false_clarifications": sum(r["got_status"] == "needs_clarification" for r in complete_ans),
        "clarification_cases": len(clarify),
        "clarification_cases_answered": len(clarify_ans),
        "clarification_caught": sum(caught(r) for r in clarify_ans),
        "clarification_recall_pct": _pct(sum(caught(r) for r in clarify_ans), len(clarify_ans)),
        "clarification_recall_strict_pct": _pct(sum(caught(r) for r in clarify_ans), len(clarify)),
        "p50_latency_ms": round(statistics.median(lat), 1),
        "p95_latency_ms": round(lat[max(0, int(0.95 * len(lat)) - 1)], 1),
        "cost_per_1k_usd": round((sum(costs) / len(costs)) * 1000.0, 4) if costs else 0.0,
    }


def run_parser_benchmark() -> dict:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    cases = json.loads((TESTS_DIR / "nl_cases.json").read_text(encoding="utf-8"))

    records = []
    for c in cases:
        res, metrics = parse_user_text(c["text"])
        field_mismatches = {}
        if c["expected_status"] == "complete" and res.taxpayer_input is not None:
            got = res.taxpayer_input.model_dump()
            for k, v in c.get("expected_fields", {}).items():
                if got.get(k) != v:
                    field_mismatches[k] = {"expected": v, "got": got.get(k)}
        records.append(
            {
                "id": c["id"],
                "style": c["style"],
                "expected_status": c["expected_status"],
                "got_status": res.status,
                "status_ok": res.status == c["expected_status"],
                "field_mismatches": field_mismatches,
                "clarifying_questions": res.clarifying_questions,
                "latency_ms": metrics.latency_ms,
                "cost_usd": metrics.cost_usd,
                "error": metrics.error,
            }
        )

    summary = summarize_parser_records(records)
    summary["records"] = records
    (RESULTS_DIR / "parser_eval.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    s = run_parser_benchmark()
    print(json.dumps({k: v for k, v in s.items() if k != "records"}, indent=2))
