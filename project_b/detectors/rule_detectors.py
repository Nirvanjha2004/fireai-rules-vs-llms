"""Detector Family (a): Declarative Rules & Schema Checks across all 12 problem types."""

from __future__ import annotations

import re
import time
from typing import Any

import pandas as pd

from project_b.data_loader import REQUIRED_COLUMNS
from project_b.detectors import DetectorResult

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$")
PHONE_RE = re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
OPEN_CUE_RE = re.compile(r"\b(still open|awaiting assignment|not yet been dispatched|remains open|unresolved)\b", re.I)
CLOSED_CUE_RE = re.compile(r"\b(permanently closed|closed the case|violation corrected|issue resolved)\b", re.I)


def run_rule_detector(
    df: pd.DataFrame, problem_type: str, baseline: dict[str, Any]
) -> DetectorResult:
    t0 = time.perf_counter()
    flagged: set[int] = set()
    batch_alert = False
    explanation = "No issues detected."

    if problem_type == "renamed_or_dropped_column":
        missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
        extra = [c for c in df.columns if c not in REQUIRED_COLUMNS]
        if missing:
            batch_alert = True
            flagged = set(range(len(df)))
            explanation = f"Schema violation: missing required columns {missing} (unexpected: {extra})."

    elif problem_type == "column_type_change":
        if "latitude" in df.columns:
            num = pd.to_numeric(df["latitude"], errors="coerce")
            bad = (df["latitude"].astype(str).str.strip() != "") & num.isna()
            flagged = set(df.index[bad].tolist())
            if flagged:
                batch_alert = True
                sample = df.loc[sorted(flagged)[:3], "latitude"].tolist()
                explanation = f"Type violation in `latitude`: {len(flagged)} non-numeric values (e.g. {sample})."

    elif problem_type == "date_format_switch":
        if "created_date" in df.columns:
            s = df["created_date"].astype(str).str.strip()
            bad = (s != "") & (~s.str.match(ISO_DATE_RE))
            flagged = set(df.index[bad].tolist())
            if flagged:
                batch_alert = True
                sample = df.loc[sorted(flagged)[:2], "created_date"].tolist()
                explanation = f"Date format violation: {len(flagged)} rows deviate from ISO-8601 (e.g. {sample})."

    elif problem_type == "lat_lon_swapped":
        if "latitude" in df.columns and "longitude" in df.columns:
            lat = pd.to_numeric(df["latitude"], errors="coerce")
            lon = pd.to_numeric(df["longitude"], errors="coerce")
            swapped = (lat < 0) & (lon > 0)
            flagged = set(df.index[swapped].tolist())
            if flagged:
                batch_alert = True
                explanation = f"Coordinate bounds violation: {len(flagged)} rows have negative latitude & positive longitude (swapped)."

    elif problem_type == "exact_duplicates":
        dup_mask = df.duplicated(keep="first")
        flagged = set(df.index[dup_mask].tolist())
        if flagged:
            batch_alert = True
            explanation = f"Exact duplicate rows detected: {len(flagged)} identical duplicate records."

    elif problem_type == "near_duplicates":
        # Pure deterministic rule: exact match on (agency, complaint_type, descriptor, incident_zip, borough)
        # cannot distinguish genuine distinct requests from near-duplicates reliably without fuzzy/time logic.
        key_cols = [c for c in ["agency", "complaint_type", "descriptor", "incident_zip", "created_date"] if c in df.columns]
        if len(key_cols) == 5:
            dup_mask = df.duplicated(subset=key_cols, keep="first")
            flagged = set(df.index[dup_mask].tolist())
            if flagged:
                batch_alert = True
                explanation = f"Exact composite-key duplicates: {len(flagged)} rows."

    elif problem_type == "null_spike_agency":
        # Declarative hard threshold rule: flag if any agency has >50% nulls in descriptor/resolution
        if "agency" in df.columns and "descriptor" in df.columns:
            for agency, grp in df.groupby("agency"):
                if len(grp) >= 10:
                    null_rate = float((grp["descriptor"].astype(str).str.strip() == "").mean())
                    if null_rate > 0.50:
                        batch_alert = True
                        flagged.update(grp.index[grp["descriptor"].astype(str).str.strip() == ""].tolist())
                        explanation = (
                            f"Null threshold exceeded for agency `{agency}`: "
                            f"{null_rate * 100:.1f}% empty `descriptor` (>50% rule)."
                        )

    elif problem_type == "closed_before_created":
        if "created_date" in df.columns and "closed_date" in df.columns:
            c_dt = pd.to_datetime(df["created_date"], errors="coerce")
            cl_dt = pd.to_datetime(df["closed_date"], errors="coerce")
            bad = c_dt.notna() & cl_dt.notna() & (cl_dt < c_dt)
            flagged = set(df.index[bad].tolist())
            if flagged:
                batch_alert = True
                explanation = f"Temporal invariant violation: {len(flagged)} rows have `closed_date < created_date`."

    elif problem_type == "zip_borough_mismatch":
        zip_map: dict[str, str] = baseline.get("zip_to_borough", {})
        if "incident_zip" in df.columns and "borough" in df.columns:
            for idx, (z, b) in enumerate(zip(df["incident_zip"], df["borough"])):
                expected = zip_map.get(str(z).strip())
                if expected and str(b).strip() != expected:
                    flagged.add(idx)
            if flagged:
                batch_alert = True
                explanation = f"ZIP-Borough lookup mismatch on {len(flagged)} rows against NYC reference map."

    elif problem_type == "complaint_descriptor_mismatch":
        allowed: dict[str, list[str]] = baseline.get("allowed_descriptors", {})
        allowed_sets = {k: set(v) for k, v in allowed.items()}
        if "complaint_type" in df.columns and "descriptor" in df.columns:
            for idx, (ct, desc) in enumerate(zip(df["complaint_type"], df["descriptor"])):
                valid_set = allowed_sets.get(str(ct))
                if valid_set is not None and str(desc) not in valid_set:
                    flagged.add(idx)
            if flagged:
                batch_alert = True
                explanation = f"Allowlist violation: {len(flagged)} rows have a `descriptor` invalid for their `complaint_type`."

    elif problem_type == "resolution_contradicts_status":
        # Simple keyword regex rule (brittle on varied phrasing, tested honestly against clean & corrupted)
        if "status" in df.columns and "resolution_description" in df.columns:
            for idx, (st, res) in enumerate(zip(df["status"], df["resolution_description"])):
                text = str(res)
                if st == "Closed" and OPEN_CUE_RE.search(text):
                    flagged.add(idx)
                elif st in ("Open", "In Progress", "Pending") and CLOSED_CUE_RE.search(text):
                    flagged.add(idx)
            if flagged:
                batch_alert = True
                explanation = f"Keyword rule flagged {len(flagged)} rows where resolution text cues contradict `status`."

    elif problem_type == "pii_in_free_text":
        # Regex catches phone numbers and emails reliably (excluding NYC's public 311 hotline 212-639-9675),
        # but cannot catch arbitrary person names without NER/LLM.
        if "resolution_description" in df.columns and "descriptor" in df.columns:
            combined = (
                df["descriptor"].astype(str) + " " + df["resolution_description"].astype(str)
            ).str.replace("212-639-9675", "", regex=False)
            mask = combined.str.contains(PHONE_RE) | combined.str.contains(EMAIL_RE)
            flagged = set(df.index[mask].tolist())
            if flagged:
                batch_alert = True
                explanation = f"PII regex matched phone/email patterns in {len(flagged)} rows (person names require NER/LLM)."

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return DetectorResult(
        problem_type=problem_type,
        family="rule",
        batch_alert=batch_alert,
        flagged_indices=flagged,
        latency_ms=round(elapsed_ms, 3),
        cost_usd=0.0,
        explanation=explanation,
    )
