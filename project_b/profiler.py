"""Task 1: Profile raw 2023 NYC 311 Service Requests to surface real data-quality issues.

Outputs exact counts and real concrete examples to `project_b/results/raw_profile.json`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

from project_b.data_loader import REQUIRED_COLUMNS, VALID_BOROUGHS, build_clean_dataset, load_raw_df

RESULTS_DIR = Path(__file__).resolve().parent / "results"

PHONE_RE = re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def profile_raw_data(df: pd.DataFrame | None = None) -> dict[str, Any]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    if df is None:
        df = load_raw_df()

    n = len(df)
    issues: list[dict[str, Any]] = []

    # 1. Missing / empty values by column
    null_counts = {
        col: int((df[col].astype(str).str.strip() == "").sum())
        for col in REQUIRED_COLUMNS
    }
    for col in ["closed_date", "incident_zip", "latitude", "resolution_description", "descriptor"]:
        if null_counts[col] > 0:
            ex = df[df[col].astype(str).str.strip() == ""][
                ["unique_key", "agency", "complaint_type", "status", col]
            ].head(3).to_dict(orient="records")
            issues.append(
                {
                    "issue": f"missing_{col}",
                    "count": null_counts[col],
                    "pct": round(100.0 * null_counts[col] / n, 2),
                    "examples": ex,
                }
            )

    # 2. Unspecified / invalid borough
    bad_boro = df[~df["borough"].isin(VALID_BOROUGHS)]
    if len(bad_boro) > 0:
        issues.append(
            {
                "issue": "unspecified_or_invalid_borough",
                "count": int(len(bad_boro)),
                "pct": round(100.0 * len(bad_boro) / n, 2),
                "value_breakdown": bad_boro["borough"].value_counts().head(5).to_dict(),
                "examples": bad_boro[["unique_key", "agency", "complaint_type", "borough", "incident_zip"]]
                .head(3)
                .to_dict(orient="records"),
            }
        )

    # 3. Closed date earlier than created date (real temporal corruption!)
    c_dt = pd.to_datetime(df["created_date"], errors="coerce")
    cl_dt = pd.to_datetime(df["closed_date"], errors="coerce")
    bad_dates = df[c_dt.notna() & cl_dt.notna() & (cl_dt < c_dt)]
    issues.append(
        {
            "issue": "closed_before_created",
            "count": int(len(bad_dates)),
            "pct": round(100.0 * len(bad_dates) / n, 3),
            "examples": bad_dates[["unique_key", "agency", "created_date", "closed_date", "status"]]
            .head(5)
            .to_dict(orient="records"),
        }
    )

    # 4. Closed status without closed_date OR Open/In Progress status WITH closed_date
    closed_no_date = df[(df["status"] == "Closed") & (df["closed_date"].str.strip() == "")]
    open_with_date = df[(df["status"].isin(["Open", "In Progress", "Assigned"])) & (df["closed_date"].str.strip() != "")]
    issues.append(
        {
            "issue": "status_vs_closed_date_contradiction",
            "closed_missing_date_count": int(len(closed_no_date)),
            "open_with_closed_date_count": int(len(open_with_date)),
            "count": int(len(closed_no_date) + len(open_with_date)),
            "pct": round(100.0 * (len(closed_no_date) + len(open_with_date)) / n, 2),
            "examples": pd.concat([closed_no_date.head(2), open_with_date.head(2)])[
                ["unique_key", "agency", "status", "created_date", "closed_date"]
            ].to_dict(orient="records"),
        }
    )

    # 5. Invalid ZIP codes (non-5-digit, e.g. '00000', 'N/A', '10001-1234', blank excluded)
    non_empty_zip = df[df["incident_zip"].str.strip() != ""]
    bad_zip = non_empty_zip[~non_empty_zip["incident_zip"].str.match(r"^(10|11)\d{3}$")]
    issues.append(
        {
            "issue": "malformed_or_non_nyc_zip",
            "count": int(len(bad_zip)),
            "pct": round(100.0 * len(bad_zip) / n, 2),
            "examples": bad_zip[["unique_key", "borough", "incident_zip", "complaint_type"]]
            .head(5)
            .to_dict(orient="records"),
        }
    )

    # 6. ZIP inconsistent with majority borough in raw data
    clean = build_clean_dataset(df)
    zip_mode = clean.groupby("incident_zip")["borough"].agg(lambda s: s.value_counts().index[0]).to_dict()
    valid_zip_boro = df[df["incident_zip"].isin(zip_mode) & df["borough"].isin(VALID_BOROUGHS)]
    zip_mismatch = valid_zip_boro[valid_zip_boro["incident_zip"].map(zip_mode) != valid_zip_boro["borough"]]
    issues.append(
        {
            "issue": "zip_borough_inconsistency_in_raw",
            "count": int(len(zip_mismatch)),
            "pct": round(100.0 * len(zip_mismatch) / n, 3),
            "examples": zip_mismatch[["unique_key", "incident_zip", "borough", "complaint_type"]]
            .head(5)
            .to_dict(orient="records"),
        }
    )

    # 7. Exact duplicates / near-duplicate bursts (same complaint_type, descriptor, zip, within same minute)
    exact_dupes = int(df.duplicated(subset=["unique_key"]).sum())
    burst_dupes = int(
        df.duplicated(subset=["created_date", "agency", "complaint_type", "descriptor", "incident_zip"]).sum()
    )
    issues.append(
        {
            "issue": "duplicate_and_burst_records",
            "exact_unique_key_dupes": exact_dupes,
            "identical_timestamp_location_complaint_dupes": burst_dupes,
            "count": exact_dupes + burst_dupes,
            "pct": round(100.0 * (exact_dupes + burst_dupes) / n, 2),
            "examples": df[
                df.duplicated(subset=["created_date", "agency", "complaint_type", "descriptor", "incident_zip"], keep=False)
            ][["unique_key", "created_date", "agency", "complaint_type", "incident_zip"]]
            .head(4)
            .to_dict(orient="records"),
        }
    )

    # 8. Potential PII (phone numbers / emails) in free text
    text_col = df["descriptor"].astype(str) + " " + df["resolution_description"].astype(str)
    has_phone = text_col.str.contains(PHONE_RE)
    has_email = text_col.str.contains(EMAIL_RE)
    pii_rows = df[has_phone | has_email]
    issues.append(
        {
            "issue": "phone_or_email_in_free_text",
            "phone_matches": int(has_phone.sum()),
            "email_matches": int(has_email.sum()),
            "count": int(len(pii_rows)),
            "pct": round(100.0 * len(pii_rows) / n, 2),
            "examples": pii_rows[["unique_key", "agency", "complaint_type", "resolution_description"]]
            .head(3)
            .to_dict(orient="records"),
        }
    )

    # 9. Resolution text contradicting Open/Pending status
    open_rows = df[df["status"].isin(["Open", "In Progress", "Pending", "Assigned"])]
    closed_text_re = re.compile(r"\b(?:closed|resolved|completed|addressed|no violation found)\b", re.I)
    contradict_open = open_rows[open_rows["resolution_description"].str.contains(closed_text_re, na=False)]
    issues.append(
        {
            "issue": "open_status_with_resolved_text",
            "count": int(len(contradict_open)),
            "pct": round(100.0 * len(contradict_open) / n, 2),
            "examples": contradict_open[["unique_key", "status", "complaint_type", "resolution_description"]]
            .head(3)
            .to_dict(orient="records"),
        }
    )

    summary = {
        "dataset": "NYC 311 Service Requests (2023 stratified sample via Socrata API erm2-nwe9)",
        "total_rows_profiled": n,
        "clean_rows_after_strict_filter": len(clean),
        "agencies_count": int(df["agency"].nunique()),
        "top_agencies": df["agency"].value_counts().head(8).to_dict(),
        "null_counts": null_counts,
        "issues_found": issues,
    }
    (RESULTS_DIR / "raw_profile.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    p = profile_raw_data()
    print(f"Profiled {p['total_rows_profiled']} rows ({p['clean_rows_after_strict_filter']} clean).")
    for iss in p["issues_found"]:
        print(f"  - {iss['issue']}: {iss['count']} ({iss['pct']}%)")
