"""Detector Family (c): LLM Review Detectors across all 12 problem types.

Uses Gemini (`gemini-3.5-flash-lite`) with structured JSON output on micro-batches
(20 rows/call for row-level checks; compact schema/summary payloads for batch-level checks),
tracking exact latency, token cost per 1M rows, throughput, detection rate, and alert explanations.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import pandas as pd
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from project_b.data_loader import REQUIRED_COLUMNS
from project_b.detectors import DetectorResult

load_dotenv()

DEFAULT_MODEL = "gemini-3.5-flash-lite"
INPUT_COST_PER_1M_USD = 0.10
OUTPUT_COST_PER_1M_USD = 0.40


class LLMBatchReview(BaseModel):
    has_issue: bool = Field(description="True if any row/batch violates the check.")
    flagged_row_ids: list[int] = Field(
        default_factory=list, description="Exact integer row_id values that violate the check."
    )
    explanation: str = Field(description="Clear, concise CFO/analyst-ready alert explanation.")


PROBLEM_PROMPTS: dict[str, tuple[list[str], str]] = {
    "renamed_or_dropped_column": (
        [],
        f"Check if the dataset columns match the required schema: {REQUIRED_COLUMNS}. "
        "Flag has_issue=true if any required column is missing or renamed.",
    ),
    "column_type_change": (
        ["latitude", "longitude", "incident_zip"],
        "Declared types: `latitude` and `longitude` are plain decimal numbers; `incident_zip` is a 5-digit string. "
        "Flag row_ids where any of these values is not of its declared type.",
    ),
    "date_format_switch": (
        ["created_date"],
        "The batch's declared timestamp format is ISO-8601 (YYYY-MM-DDTHH:MM:SS.000). "
        "Flag row_ids where `created_date` uses any other format.",
    ),
    "lat_lon_swapped": (
        ["latitude", "longitude"],
        "In NYC, latitude is ~40.47 to 40.95 (positive) and longitude is ~-74.28 to -73.68 (negative). "
        "Flag row_ids where latitude and longitude appear swapped.",
    ),
    "exact_duplicates": (
        ["unique_key", "created_date", "agency", "complaint_type", "descriptor", "incident_zip"],
        "Flag the LATER (higher row_id) duplicate row_ids that are exact duplicates of an earlier row in this batch.",
    ),
    "near_duplicates": (
        ["unique_key", "created_date", "agency", "complaint_type", "descriptor", "incident_zip", "resolution_description"],
        "Flag the LATER (higher row_id) row_ids that are near-duplicates of an earlier row "
        "(same request filed again: same agency, complaint_type and zip, created within a few minutes, "
        "with only trivial differences in the text).",
    ),
    "null_spike_agency": (
        [],
        "Inspect the per-agency empty-value rates for `descriptor` and `resolution_description`, "
        "compared with the historical baseline rates given. Flag has_issue=true if any agency shows an "
        "abnormal spike in empty values.",
    ),
    "closed_before_created": (
        ["created_date", "closed_date"],
        "Flag row_ids where `closed_date` is strictly earlier than `created_date`.",
    ),
    "zip_borough_mismatch": (
        ["incident_zip", "borough"],
        "Flag row_ids where the NYC `incident_zip` does NOT belong to the stated NYC `borough` "
        "(e.g., 100xx-102xx=MANHATTAN, 103xx=STATEN ISLAND, 104xx=BRONX, 112xx=BROOKLYN, 110xx/111xx/113xx/114xx/116xx=QUEENS).",
    ),
    "complaint_descriptor_mismatch": (
        ["complaint_type", "descriptor"],
        "Flag row_ids where `descriptor` is semantically incompatible with `complaint_type` "
        "(e.g., Noise complaint paired with Pothole/Rodent/Water Leak, or Parking complaint paired with Heat/Hot Water).",
    ),
    "resolution_contradicts_status": (
        ["status", "resolution_description"],
        "Flag row_ids where `resolution_description` clearly contradicts `status`: the status says the "
        "request is Closed but the text says the work has not been done yet, or the status says it is "
        "not closed but the text says the work is finished.",
    ),
    "pii_in_free_text": (
        ["descriptor", "resolution_description"],
        "Flag row_ids containing personal data (PII) about a private individual in `descriptor` or "
        "`resolution_description`: phone numbers, email addresses, or a private person's name. "
        "Do NOT flag agency names or public city hotline numbers.",
    ),
}


def _call_gemini_review(prompt: str, model: str = DEFAULT_MODEL, max_retries: int = 6) -> tuple[LLMBatchReview | None, float, float]:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")
    client = genai.Client(api_key=api_key)

    for attempt in range(max_retries):
        t0 = time.perf_counter()
        try:
            resp = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json",
                    response_schema=LLMBatchReview,
                ),
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            usage = resp.usage_metadata
            in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            cost = (in_tok / 1_000_000) * INPUT_COST_PER_1M_USD + (
                out_tok / 1_000_000
            ) * OUTPUT_COST_PER_1M_USD
            parsed = LLMBatchReview.model_validate_json(resp.text)
            return parsed, elapsed_ms, cost
        except Exception as exc:
            err = str(exc)
            if (
                "429" in err or "503" in err or "RESOURCE_EXHAUSTED" in err or "UNAVAILABLE" in err
            ) and attempt < max_retries - 1:
                time.sleep(min(2.0 ** (attempt + 2), 30.0))
                continue
            return None, (time.perf_counter() - t0) * 1000.0, 0.0
    return None, 0.0, 0.0


def run_llm_detector(
    df: pd.DataFrame,
    problem_type: str,
    baseline: dict[str, Any],
    batch_size: int = 40,
    model: str = DEFAULT_MODEL,
) -> DetectorResult:
    cols, instruction = PROBLEM_PROMPTS[problem_type]
    total_ms = 0.0
    total_cost = 0.0
    errors = 0
    calls = 0
    flagged: set[int] = set()
    batch_alert = False
    explanations: list[str] = []

    if problem_type == "renamed_or_dropped_column":
        payload = {"columns_present": list(df.columns), "sample_row": df.head(1).to_dict(orient="records")}
        prompt = f"{instruction}\n\nPAYLOAD:\n{json.dumps(payload, indent=2)}"
        res, ms, cost = _call_gemini_review(prompt, model=model)
        calls += 1
        errors += res is None
        total_ms += ms
        total_cost += cost
        if res and res.has_issue:
            batch_alert = True
            flagged = set(range(len(df)))
            explanations.append(res.explanation)

    elif problem_type == "null_spike_agency":
        summary = {}
        base_rates = baseline.get("agency_null_rates", {})
        text_cols = [c for c in ("descriptor", "resolution_description") if c in df.columns]
        if "agency" in df.columns:
            for ag, grp in df.groupby("agency"):
                if len(grp) >= 5:
                    entry: dict[str, Any] = {"rows": int(len(grp))}
                    for c in text_cols:
                        entry[f"{c}_empty_pct"] = round(float((grp[c].astype(str).str.strip() == "").mean()) * 100, 1)
                        entry[f"{c}_baseline_empty_pct"] = round(
                            float(base_rates.get(str(ag), {}).get(c, 0.0)) * 100, 1
                        )
                    summary[str(ag)] = entry
        prompt = f"{instruction}\n\nAGENCY NULL SUMMARY (this batch vs historical baseline):\n{json.dumps(summary, indent=2)}"
        res, ms, cost = _call_gemini_review(prompt, model=model)
        calls += 1
        errors += res is None
        total_ms += ms
        total_cost += cost
        if res and res.has_issue:
            batch_alert = True
            for c in text_cols:
                flagged.update(df.index[df[c].astype(str).str.strip() == ""].tolist())
            explanations.append(res.explanation)

    else:
        # Micro-batch row review (for exact/near duplicates keep batch together up to 60 rows so pairs are visible)
        eff_batch = len(df) if problem_type in ("exact_duplicates", "near_duplicates") else batch_size
        use_cols = [c for c in cols if c in df.columns]
        for start in range(0, len(df), eff_batch):
            chunk = df.iloc[start : start + eff_batch]
            rows_payload = []
            for idx, row in chunk.iterrows():
                item: dict[str, Any] = {"row_id": int(idx)}
                for c in use_cols:
                    item[c] = str(row[c])[:240]
                rows_payload.append(item)
            prompt = (
                f"Data-quality check: `{problem_type}`.\n"
                f"INSTRUCTION: {instruction}\n"
                "Return ONLY row_ids that genuinely violate the check. If all rows are clean, return has_issue=false and flagged_row_ids=[].\n\n"
                f"ROWS:\n{json.dumps(rows_payload, indent=1)}"
            )
            res, ms, cost = _call_gemini_review(prompt, model=model)
            calls += 1
            errors += res is None
            total_ms += ms
            total_cost += cost
            if res and res.flagged_row_ids:
                valid_ids = {int(i) for i in res.flagged_row_ids if int(i) in chunk.index}
                if valid_ids:
                    batch_alert = True
                    flagged.update(valid_ids)
                    explanations.append(res.explanation)

    return DetectorResult(
        problem_type=problem_type,
        family="llm",
        batch_alert=batch_alert,
        flagged_indices=flagged,
        latency_ms=round(total_ms, 2),
        cost_usd=total_cost,
        explanation=" | ".join(explanations[:2]) if explanations else "No issues detected by LLM review.",
        llm_calls=calls,
        llm_errors=errors,
    )
