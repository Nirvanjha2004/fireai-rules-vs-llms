"""Task 2: Controlled 12-type corruption injector for NYC 311 batches.

Injects each of the 12 assignment problem types into clean batches at a controlled
rate with deterministic seeding and exact ground-truth labels so all three detector
families can be measured objectively (detection rate, false-alarm rate, throughput, cost).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd

from project_b.data_loader import VALID_BOROUGHS

PROBLEM_TYPES: list[str] = [
    "renamed_or_dropped_column",
    "column_type_change",
    "date_format_switch",
    "lat_lon_swapped",
    "exact_duplicates",
    "near_duplicates",
    "null_spike_agency",
    "closed_before_created",
    "zip_borough_mismatch",
    "complaint_descriptor_mismatch",
    "resolution_contradicts_status",
    "pii_in_free_text",
]


@dataclass
class InjectionResult:
    problem_type: str
    granularity: Literal["batch", "row"]
    df: pd.DataFrame
    corrupted_indices: set[int]
    metadata: dict[str, Any]


SYNTHETIC_OPEN_RESOLUTIONS = [
    "This service request is still open and awaiting assignment to a field inspector; no action has been taken yet.",
    "Investigation is currently pending; an officer has not yet been dispatched to the site.",
    "Case remains open and unresolved; further follow-up is still required from the agency.",
]

SYNTHETIC_CLOSED_RESOLUTIONS = [
    "The Police Department responded to the complaint and closed the case after resolving the issue.",
    "Inspection completed, violation corrected, and this service request has been permanently closed.",
]

SYNTHETIC_PII_SNIPPETS = [
    ("phone", " Caller can be reached at (212) 555-0148 for follow-up."),
    ("phone", " Contacted complainant on 718-555-0193 to confirm."),
    ("email", " Confirmation sent to priya.sharma88@gmail.com after visit."),
    ("email", " Resident emailed photos from j.rodriguez@outlook.com."),
    ("name", " Spoke directly with resident David Kowalski at apartment 4B."),
    ("name", " Complainant Sarah Jenkins confirmed the issue is ongoing."),
]


def inject_corruption(
    clean_df: pd.DataFrame,
    problem_type: str,
    baseline: dict[str, Any],
    rate: float = 0.08,
    seed: int = 42,
) -> InjectionResult:
    """Inject one specific corruption type into a copy of `clean_df`."""
    rng = np.random.default_rng(seed)
    df = clean_df.copy().reset_index(drop=True)
    n = len(df)
    k = max(1, int(round(n * rate)))

    if problem_type == "renamed_or_dropped_column":
        if seed % 2 == 0:
            df = df.rename(columns={"borough": "boro_name"})
            meta = {"action": "renamed", "from": "borough", "to": "boro_name"}
        else:
            df = df.drop(columns=["incident_zip"])
            meta = {"action": "dropped", "column": "incident_zip"}
        return InjectionResult(problem_type, "batch", df, set(range(n)), meta)

    if problem_type == "column_type_change":
        idxs = set(int(i) for i in rng.choice(n, size=min(k, n), replace=False))
        bad_vals = ["forty_point_seven", "N/A", "40.71N", "unknown_lat", "ERR_COORD"]
        for j, i in enumerate(sorted(idxs)):
            df.at[i, "latitude"] = bad_vals[j % len(bad_vals)]
        return InjectionResult(problem_type, "row", df, idxs, {"column": "latitude"})

    if problem_type == "date_format_switch":
        # Switch the last `k` rows partway through the batch from ISO to MM/DD/YYYY HH:MM AM/PM
        start_idx = max(1, n - max(k, int(n * 0.25)))
        idxs = set(range(start_idx, n))
        for i in sorted(idxs):
            dt = pd.to_datetime(df.at[i, "created_date"], errors="coerce")
            if pd.notna(dt):
                df.at[i, "created_date"] = dt.strftime("%m/%d/%Y %I:%M %p")
        return InjectionResult(problem_type, "row", df, idxs, {"switch_at_row": start_idx})

    if problem_type == "lat_lon_swapped":
        idxs = set(int(i) for i in rng.choice(n, size=min(k, n), replace=False))
        for i in sorted(idxs):
            lat, lon = df.at[i, "latitude"], df.at[i, "longitude"]
            df.at[i, "latitude"], df.at[i, "longitude"] = lon, lat
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "exact_duplicates":
        src_idxs = [int(i) for i in rng.choice(n, size=min(k, n), replace=False)]
        dupes = df.iloc[src_idxs].copy()
        df = pd.concat([df, dupes], ignore_index=True)
        dup_idxs = set(range(n, len(df)))
        return InjectionResult(problem_type, "row", df, dup_idxs, {"num_dupes": len(dup_idxs)})

    if problem_type == "near_duplicates":
        src_idxs = [int(i) for i in rng.choice(n, size=min(k, n), replace=False)]
        near_rows = df.iloc[src_idxs].copy().reset_index(drop=True)
        for j in range(len(near_rows)):
            # Slightly altered unique_key, +2 min timestamp, minor text tweak
            near_rows.at[j, "unique_key"] = str(int(near_rows.at[j, "unique_key"]) + 900000000)
            dt = pd.to_datetime(near_rows.at[j, "created_date"], errors="coerce")
            if pd.notna(dt):
                near_rows.at[j, "created_date"] = (dt + pd.Timedelta(minutes=2)).strftime(
                    "%Y-%m-%dT%H:%M:%S.000"
                )
            near_rows.at[j, "resolution_description"] = (
                str(near_rows.at[j, "resolution_description"]) + " (updated)"
            )
        df = pd.concat([df, near_rows], ignore_index=True)
        near_idxs = set(range(n, len(df)))
        return InjectionResult(problem_type, "row", df, near_idxs, {"num_near_dupes": len(near_idxs)})

    if problem_type == "null_spike_agency":
        counts = df["agency"].value_counts()
        target_agency = str(counts.index[0])
        ag_idxs = df.index[df["agency"] == target_agency].tolist()
        spike_n = max(1, int(len(ag_idxs) * 0.85))
        chosen = set(int(i) for i in rng.choice(ag_idxs, size=spike_n, replace=False))
        for i in chosen:
            df.at[i, "descriptor"] = ""
            df.at[i, "resolution_description"] = ""
        return InjectionResult(
            problem_type,
            "batch",
            df,
            chosen,
            {"target_agency": target_agency, "spiked_rows": len(chosen), "agency_total": len(ag_idxs)},
        )

    if problem_type == "closed_before_created":
        idxs = set(int(i) for i in rng.choice(n, size=min(k, n), replace=False))
        for i in sorted(idxs):
            dt = pd.to_datetime(df.at[i, "created_date"], errors="coerce")
            if pd.notna(dt):
                df.at[i, "closed_date"] = (dt - pd.Timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S.000")
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "zip_borough_mismatch":
        idxs = set(int(i) for i in rng.choice(n, size=min(k, n), replace=False))
        borough_list = sorted(VALID_BOROUGHS)
        for i in sorted(idxs):
            cur = df.at[i, "borough"]
            others = [b for b in borough_list if b != cur]
            df.at[i, "borough"] = others[i % len(others)]
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "complaint_descriptor_mismatch":
        allowed = baseline.get("allowed_descriptors", {})
        all_descs = sorted({d for ds in allowed.values() for d in ds})
        idxs = set(int(i) for i in rng.choice(n, size=min(k, n), replace=False))
        for i in sorted(idxs):
            ct = df.at[i, "complaint_type"]
            valid_for_ct = set(allowed.get(ct, []))
            incompatible = [d for d in all_descs if d not in valid_for_ct]
            if incompatible:
                df.at[i, "descriptor"] = incompatible[i % len(incompatible)]
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "resolution_contradicts_status":
        idxs = set(int(i) for i in rng.choice(n, size=min(k, n), replace=False))
        for j, i in enumerate(sorted(idxs)):
            if df.at[i, "status"] == "Closed":
                df.at[i, "resolution_description"] = SYNTHETIC_OPEN_RESOLUTIONS[
                    j % len(SYNTHETIC_OPEN_RESOLUTIONS)
                ]
            else:
                df.at[i, "status"] = "Open"
                df.at[i, "resolution_description"] = SYNTHETIC_CLOSED_RESOLUTIONS[
                    j % len(SYNTHETIC_CLOSED_RESOLUTIONS)
                ]
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "pii_in_free_text":
        idxs = set(int(i) for i in rng.choice(n, size=min(k, n), replace=False))
        subtypes: dict[int, str] = {}
        for j, i in enumerate(sorted(idxs)):
            pii_kind, snippet = SYNTHETIC_PII_SNIPPETS[j % len(SYNTHETIC_PII_SNIPPETS)]
            df.at[i, "resolution_description"] = str(df.at[i, "resolution_description"]) + snippet
            subtypes[i] = pii_kind
        return InjectionResult(problem_type, "row", df, idxs, {"pii_subtypes": subtypes})

    raise ValueError(f"Unknown problem_type: {problem_type}")
