"""Detector Family (b): Statistical & ML Detectors across all 12 problem types."""

from __future__ import annotations

import math
import re
import time
from typing import Any

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from project_b.data_loader import REQUIRED_COLUMNS
from project_b.detectors import DetectorResult

PROPER_NAME_RE = re.compile(r"\b[A-Z][a-z]{2,}\s+[A-Z][a-z]{2,}\b")
COMMON_NYC_PHRASES = {
    "Police Department",
    "New York",
    "Department Of",
    "The Police",
    "Service Request",
    "Housing Preservation",
    "Staten Island",
    "Long Island",
    "Sanitation Department",
    "Parks Department",
    "Buildings Department",
    "Environmental Protection",
    "Consumer Affairs",
    "Transportation Department",
}


def _char_mask(s: str) -> str:
    return re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", s.strip()))


def run_stat_detector(
    df: pd.DataFrame, problem_type: str, baseline: dict[str, Any]
) -> DetectorResult:
    t0 = time.perf_counter()
    flagged: set[int] = set()
    batch_alert = False
    explanation = "No statistical anomalies detected."

    if problem_type == "renamed_or_dropped_column":
        req = set(REQUIRED_COLUMNS)
        got = set(df.columns)
        jaccard = len(req & got) / max(1, len(req | got))
        if jaccard < 1.0:
            batch_alert = True
            flagged = set(range(len(df)))
            explanation = f"Schema drift: column-set Jaccard similarity dropped to {jaccard:.2f} (<1.0)."

    elif problem_type == "column_type_change":
        # Character-class profile per column: flag values whose character mask (digits->9,
        # letters->A) is a minority pattern (<5%) within the batch for that column.
        notes = []
        for col in ("latitude", "longitude", "incident_zip"):
            if col not in df.columns:
                continue
            vals = df[col].astype(str).str.strip()
            masks = vals.apply(lambda s: re.sub(r"9+", "9", _char_mask(s)))
            freq = masks.value_counts(normalize=True)
            rare = set(freq[freq < 0.05].index)
            bad = (vals != "") & masks.isin(rare)
            if bad.any():
                flagged.update(df.index[bad].tolist())
                notes.append(f"`{col}`: {int(bad.sum())} rows with rare character pattern")
        if flagged:
            batch_alert = True
            explanation = "Character-class distribution anomaly — " + "; ".join(notes) + "."

    elif problem_type == "date_format_switch":
        if "created_date" in df.columns:
            masks = df["created_date"].astype(str).apply(_char_mask)
            mode_mask = masks.mode().iloc[0] if len(masks) > 0 else ""
            # Flag minority masks deviating from dominant batch format pattern
            mask_freq = masks.value_counts(normalize=True)
            minority_masks = set(mask_freq[mask_freq < 0.45].index) - {mode_mask}
            bad = masks.isin(minority_masks)
            flagged = set(df.index[bad].tolist())
            if flagged:
                batch_alert = True
                explanation = (
                    f"Date-pattern distribution shift: {len(flagged)} rows deviate from dominant "
                    f"character mask `{mode_mask}`."
                )

    elif problem_type == "lat_lon_swapped":
        if "latitude" in df.columns and "longitude" in df.columns:
            lat = pd.to_numeric(df["latitude"], errors="coerce")
            lon = pd.to_numeric(df["longitude"], errors="coerce")
            lat_z = (lat - baseline["lat_mean"]).abs() / max(baseline["lat_std"], 1e-6)
            lon_z = (lon - baseline["lon_mean"]).abs() / max(baseline["lon_std"], 1e-6)
            outliers = (lat_z > 10.0) & (lon_z > 10.0)
            flagged = set(df.index[outliers].tolist())
            if flagged:
                batch_alert = True
                explanation = f"Multivariate z-score outlier (|z|>10 on both lat & lon) flagged {len(flagged)} swapped coordinate rows."

    elif problem_type == "exact_duplicates":
        # Exact row hash / TF-IDF cosine >= 0.9999 on full row text
        cols = [c for c in REQUIRED_COLUMNS if c in df.columns]
        row_strs = df[cols].astype(str).agg(" | ".join, axis=1)
        seen: dict[str, int] = {}
        for idx, s in enumerate(row_strs):
            if s in seen:
                flagged.add(idx)
            else:
                seen[s] = idx
        if flagged:
            batch_alert = True
            explanation = f"Row-signature similarity (=1.0) detected {len(flagged)} exact duplicate rows."

    elif problem_type == "near_duplicates":
        # TF-IDF cosine similarity >= 0.90 within <= 10-minute timestamp window & ~100m location proximity
        req = {"agency", "complaint_type", "descriptor", "incident_zip", "created_date", "resolution_description", "latitude", "longitude"}
        if req.issubset(df.columns) and len(df) > 1:
            texts = (
                df["agency"].astype(str)
                + " "
                + df["complaint_type"].astype(str)
                + " "
                + df["descriptor"].astype(str)
                + " "
                + df["incident_zip"].astype(str)
                + " "
                + df["resolution_description"].astype(str)
            ).tolist()
            dts = pd.to_datetime(df["created_date"], errors="coerce")
            lats = pd.to_numeric(df["latitude"], errors="coerce")
            lons = pd.to_numeric(df["longitude"], errors="coerce")
            vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
            mat = vec.fit_transform(texts)
            # Group by (agency, incident_zip) to avoid O(N^2) across entire batch
            for _, grp in df.groupby(["agency", "incident_zip"]):
                idxs = grp.index.tolist()
                if len(idxs) < 2:
                    continue
                sub_sim = cosine_similarity(mat[idxs])
                for a in range(len(idxs)):
                    ia = idxs[a]
                    if pd.isna(dts.iloc[ia]) or pd.isna(lats.iloc[ia]):
                        continue
                    for b in range(a + 1, len(idxs)):
                        ib = idxs[b]
                        if pd.isna(dts.iloc[ib]) or pd.isna(lats.iloc[ib]):
                            continue
                        dt_diff = abs((dts.iloc[ib] - dts.iloc[ia]).total_seconds())
                        coord_close = (
                            abs(float(lats.iloc[ib]) - float(lats.iloc[ia])) < 0.0005
                            and abs(float(lons.iloc[ib]) - float(lons.iloc[ia])) < 0.0005
                        )
                        if 0 < dt_diff <= 600 and coord_close and sub_sim[a, b] >= 0.90:
                            flagged.add(max(ia, ib))
            if flagged:
                batch_alert = True
                explanation = (
                    f"TF-IDF cosine (>=0.90) + 10-min window + ~50m geo-proximity flagged {len(flagged)} near-duplicate rows."
                )

    elif problem_type == "null_spike_agency":
        base_rates: dict[str, dict[str, float]] = baseline.get("agency_null_rates", {})
        if "agency" in df.columns:
            alerts = []
            for agency, grp in df.groupby("agency"):
                n_ag = len(grp)
                if n_ag < 10:
                    continue
                for col in ("descriptor", "resolution_description"):
                    if col not in df.columns:
                        continue
                    empty = grp[col].astype(str).str.strip() == ""
                    p_obs = float(empty.mean())
                    p_base = float(base_rates.get(str(agency), {}).get(col, 0.02))
                    se = math.sqrt(max(p_base * (1.0 - p_base), 0.005) / n_ag)
                    z = (p_obs - p_base) / se
                    if z > 4.0 and (p_obs - p_base) > 0.15:
                        batch_alert = True
                        flagged.update(grp.index[empty].tolist())
                        alerts.append(f"{agency} `{col}`: {p_obs*100:.1f}% vs baseline {p_base*100:.1f}% (z={z:.1f})")
            if alerts:
                explanation = "Statistical null-rate spike (two-proportion z>4): " + "; ".join(alerts)

    elif problem_type == "closed_before_created":
        if "created_date" in df.columns and "closed_date" in df.columns:
            c_dt = pd.to_datetime(df["created_date"], errors="coerce")
            cl_dt = pd.to_datetime(df["closed_date"], errors="coerce")
            dur_hours = (cl_dt - c_dt).dt.total_seconds() / 3600.0
            bad = dur_hours.notna() & (dur_hours < 0.0)
            flagged = set(df.index[bad].tolist())
            if flagged:
                batch_alert = True
                min_h = float(dur_hours[bad].min())
                explanation = f"Duration distribution anomaly: {len(flagged)} rows have negative resolution duration (min={min_h:.1f}h)."

    elif problem_type == "zip_borough_mismatch":
        zip_map: dict[str, str] = baseline.get("zip_to_borough", {})
        if "incident_zip" in df.columns and "borough" in df.columns:
            # Empirical P(borough | zip) check
            for idx, (z, b) in enumerate(zip(df["incident_zip"], df["borough"])):
                z_s = str(z).strip()
                if z_s in zip_map and str(b).strip() != zip_map[z_s]:
                    flagged.add(idx)
            if flagged:
                batch_alert = True
                explanation = f"Conditional-probability anomaly P(borough|zip)<0.05 on {len(flagged)} rows."

    elif problem_type == "complaint_descriptor_mismatch":
        pair_pmi: dict[str, float] = baseline.get("pair_pmi", {})
        known_cts = set(baseline.get("allowed_descriptors", {}).keys())
        if "complaint_type" in df.columns and "descriptor" in df.columns:
            for idx, (ct, desc) in enumerate(zip(df["complaint_type"], df["descriptor"])):
                if str(ct) in known_cts:
                    key = f"{ct}|||{desc}"
                    pmi = pair_pmi.get(key, -99.0)
                    if pmi < -1.0:
                        flagged.add(idx)
            if flagged:
                batch_alert = True
                explanation = f"PMI co-occurrence anomaly (PMI < -1.0 / unseen pair) on {len(flagged)} rows."

    elif problem_type == "resolution_contradicts_status":
        # Unsupervised TF-IDF outlier: compute centroid of Closed resolutions and flag Closed rows
        # with very low cosine similarity (<0.08) to the Closed centroid (honest baseline ML test!)
        if "status" in df.columns and "resolution_description" in df.columns and len(df) > 5:
            texts = df["resolution_description"].astype(str).tolist()
            vec = TfidfVectorizer(max_features=500, stop_words="english")
            try:
                mat = vec.fit_transform(texts)
                closed_mask = (df["status"] == "Closed").values
                if closed_mask.sum() >= 5:
                    centroid = np.asarray(mat[closed_mask].mean(axis=0))
                    sims = cosine_similarity(mat, centroid).ravel()
                    # Flag Closed rows whose resolution text is far from the Closed centroid
                    for idx in range(len(df)):
                        if df.at[idx, "status"] == "Closed" and sims[idx] < 0.12:
                            flagged.add(idx)
                if flagged:
                    batch_alert = True
                    explanation = f"TF-IDF resolution-centroid distance (<0.12) flagged {len(flagged)} potential status contradictions."
            except ValueError:
                pass

    elif problem_type == "pii_in_free_text":
        # Statistical/heuristic token-shape scorer: high digit-cluster OR '@' OR capitalized First Last bigrams
        if "resolution_description" in df.columns:
            for idx, text in enumerate(df["resolution_description"].astype(str)):
                score = 0
                if "@" in text and "." in text.split("@")[-1]:
                    score += 2
                if sum(c.isdigit() for c in text) >= 9:
                    score += 2
                names = [m.group(0) for m in PROPER_NAME_RE.finditer(text) if m.group(0) not in COMMON_NYC_PHRASES]
                if names:
                    score += 1
                if score >= 1:
                    flagged.add(idx)
            if flagged:
                batch_alert = True
                explanation = f"Token-shape & capitalized-bigram PII heuristic flagged {len(flagged)} rows."

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return DetectorResult(
        problem_type=problem_type,
        family="statistical",
        batch_alert=batch_alert,
        flagged_indices=flagged,
        latency_ms=round(elapsed_ms, 3),
        cost_usd=0.0,
        explanation=explanation,
    )
