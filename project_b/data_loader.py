"""NYC 311 (2023) data loader and clean baseline builder.

Fetches real calendar-year 2023 service requests from NYC Open Data Socrata API
(`erm2-nwe9`), caches locally as CSV, and builds:
  - clean reference batches for corruption injection & benchmarking
  - baseline statistics (ZIP->Borough empirical map, Complaint->Descriptor counts/PMI,
    per-agency null rates, coordinate bounds).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pandas as pd
import requests

DATA_DIR = Path(__file__).resolve().parent / "data"
RAW_CSV_PATH = DATA_DIR / "nyc_311_2023_sample.csv"
BASELINE_JSON_PATH = DATA_DIR / "baseline_stats.json"

SOCRATA_ENDPOINT = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"

REQUIRED_COLUMNS = [
    "unique_key",
    "created_date",
    "closed_date",
    "agency",
    "complaint_type",
    "descriptor",
    "incident_zip",
    "borough",
    "status",
    "resolution_description",
    "latitude",
    "longitude",
]

VALID_BOROUGHS = {"MANHATTAN", "BROOKLYN", "QUEENS", "BRONX", "STATEN ISLAND"}


def fetch_nyc_311_2023(total_rows: int = 12000, force: bool = False) -> pd.DataFrame:
    """Download real 2023 NYC 311 rows stratified across 4 quarters of 2023."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if RAW_CSV_PATH.exists() and not force:
        return pd.read_csv(RAW_CSV_PATH, dtype=str, keep_default_na=False)

    per_slice = total_rows // 4
    slices = [
        ("2023-01-15T00:00:00", "2023-02-15T00:00:00"),
        ("2023-04-15T00:00:00", "2023-05-15T00:00:00"),
        ("2023-07-15T00:00:00", "2023-08-15T00:00:00"),
        ("2023-10-15T00:00:00", "2023-11-15T00:00:00"),
    ]

    frames: list[pd.DataFrame] = []
    select_clause = ",".join(REQUIRED_COLUMNS)
    for start, end in slices:
        params = {
            "$select": select_clause,
            "$where": f"created_date >= '{start}' AND created_date < '{end}'",
            "$limit": str(per_slice),
        }
        records = None
        for attempt in range(4):
            resp = requests.get(SOCRATA_ENDPOINT, params=params, timeout=60)
            if resp.status_code == 200:
                records = resp.json()
                break
            time.sleep(2.0 * (attempt + 1))
        if records is None:
            resp.raise_for_status()
        df_slice = pd.DataFrame(records)
        for col in REQUIRED_COLUMNS:
            if col not in df_slice.columns:
                df_slice[col] = ""
        frames.append(df_slice[REQUIRED_COLUMNS])

    df = pd.concat(frames, ignore_index=True).fillna("")
    df.to_csv(RAW_CSV_PATH, index=False)
    return df


def load_raw_df() -> pd.DataFrame:
    if not RAW_CSV_PATH.exists():
        return fetch_nyc_311_2023()
    return pd.read_csv(RAW_CSV_PATH, dtype=str, keep_default_na=False)


REFERENCE_CUTOFF = "2023-10-01"


def build_structural_clean(df: pd.DataFrame) -> pd.DataFrame:
    """Structural invariants only (non-empty core fields, parseable coordinates & dates).

    Deliberately does NOT apply the ZIP-majority or complaint/descriptor-pair filters: those are
    exactly what the ZIP-borough and descriptor detectors check, so pre-filtering the evaluation
    rows with them would make a 0% false-alarm rate true by construction.
    """
    clean = df.copy()
    clean = clean[
        (clean["unique_key"].str.strip() != "")
        & (clean["created_date"].str.strip() != "")
        & (clean["closed_date"].str.strip() != "")
        & (clean["agency"].str.strip() != "")
        & (clean["complaint_type"].str.strip() != "")
        & (clean["descriptor"].str.strip() != "")
        & (clean["incident_zip"].str.match(r"^\d{5}$"))
        & (clean["borough"].isin(VALID_BOROUGHS))
        & (clean["status"].isin(["Closed", "Open", "In Progress", "Assigned", "Pending"]))
        & (clean["resolution_description"].str.strip() != "")
    ].copy()
    lat = pd.to_numeric(clean["latitude"], errors="coerce")
    lon = pd.to_numeric(clean["longitude"], errors="coerce")
    clean = clean[lat.between(40.47, 40.95) & lon.between(-74.28, -73.68)].copy()
    c_dt = pd.to_datetime(clean["created_date"], errors="coerce")
    cl_dt = pd.to_datetime(clean["closed_date"], errors="coerce")
    clean = clean[c_dt.notna() & cl_dt.notna() & (cl_dt >= c_dt)].copy()
    return clean.drop_duplicates(subset=["unique_key"]).reset_index(drop=True)


def split_reference_and_eval(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Temporal hold-out: baselines learn from Jan-Aug 2023, evaluation batches come from Oct-Nov 2023."""
    created = pd.to_datetime(df["created_date"], errors="coerce")
    ref = df[created < pd.Timestamp(REFERENCE_CUTOFF)].reset_index(drop=True)
    ev = df[created >= pd.Timestamp(REFERENCE_CUTOFF)].reset_index(drop=True)
    return ref, ev


def load_eval_setup(write_baseline: bool = True) -> tuple[dict[str, Any], pd.DataFrame]:
    """Return (baseline learned on reference period only, structurally-clean held-out eval pool)."""
    raw = load_raw_df()
    ref_raw, eval_raw = split_reference_and_eval(raw)
    ref_clean = build_structural_clean(ref_raw)
    baseline = compute_baseline_stats(ref_raw, ref_clean, write=write_baseline)
    eval_pool = build_structural_clean(eval_raw)
    return baseline, eval_pool


def build_clean_dataset(df: pd.DataFrame) -> pd.DataFrame:
    """Strict filter used only for raw-data profiling (Task 1), not for detector evaluation."""
    clean = df.copy()
    # Keep rows with valid core fields
    clean = clean[
        (clean["unique_key"].str.strip() != "")
        & (clean["created_date"].str.strip() != "")
        & (clean["closed_date"].str.strip() != "")
        & (clean["agency"].str.strip() != "")
        & (clean["complaint_type"].str.strip() != "")
        & (clean["descriptor"].str.strip() != "")
        & (clean["incident_zip"].str.match(r"^\d{5}$"))
        & (clean["borough"].isin(VALID_BOROUGHS))
        & (clean["status"].isin(["Closed", "Open", "In Progress", "Assigned", "Pending"]))
        & (clean["resolution_description"].str.strip() != "")
    ].copy()

    # Valid numeric NYC coordinates
    lat = pd.to_numeric(clean["latitude"], errors="coerce")
    lon = pd.to_numeric(clean["longitude"], errors="coerce")
    clean = clean[lat.between(40.47, 40.95) & lon.between(-74.28, -73.68)].copy()

    # Valid temporal ordering: closed_date >= created_date
    c_dt = pd.to_datetime(clean["created_date"], errors="coerce")
    cl_dt = pd.to_datetime(clean["closed_date"], errors="coerce")
    clean = clean[c_dt.notna() & cl_dt.notna() & (cl_dt >= c_dt)].copy()

    # Drop exact duplicates on unique_key
    clean = clean.drop_duplicates(subset=["unique_key"]).reset_index(drop=True)

    # Keep only rows whose ZIP matches its majority borough in this dataset
    zip_boro_mode = (
        clean.groupby("incident_zip")["borough"]
        .agg(lambda s: s.value_counts().index[0])
        .to_dict()
    )
    clean = clean[clean["incident_zip"].map(zip_boro_mode) == clean["borough"]].reset_index(
        drop=True
    )

    # Keep only rows whose (complaint_type, descriptor) occurs >= 3 times (valid pairs)
    pair_counts = clean.groupby(["complaint_type", "descriptor"]).size()
    valid_pairs = set(pair_counts[pair_counts >= 3].index)
    mask_pair = [
        (ct, d) in valid_pairs
        for ct, d in zip(clean["complaint_type"], clean["descriptor"])
    ]
    clean = clean[mask_pair].reset_index(drop=True)
    return clean


def compute_baseline_stats(
    raw_df: pd.DataFrame, clean_df: pd.DataFrame, write: bool = True
) -> dict[str, Any]:
    """Compute reference maps & statistical baselines from clean/historical (reference) data."""
    # ZIP -> Borough lookup (majority borough per valid 5-digit ZIP)
    zip_to_borough: dict[str, str] = (
        clean_df.groupby("incident_zip")["borough"]
        .agg(lambda s: s.value_counts().index[0])
        .to_dict()
    )

    # Complaint Type -> allowed descriptors & conditional probabilities
    pair_counts = clean_df.groupby(["complaint_type", "descriptor"]).size()
    ct_counts = clean_df["complaint_type"].value_counts().to_dict()
    desc_counts = clean_df["descriptor"].value_counts().to_dict()
    n_clean = len(clean_df)

    allowed_descriptors: dict[str, list[str]] = {}
    pair_pmi: dict[str, float] = {}
    for (ct, desc), cnt in pair_counts.items():
        allowed_descriptors.setdefault(ct, []).append(desc)
        p_xy = cnt / n_clean
        p_x = ct_counts[ct] / n_clean
        p_y = desc_counts[desc] / n_clean
        import math

        pair_pmi[f"{ct}|||{desc}"] = round(math.log2(p_xy / (p_x * p_y)), 4)

    # Per-agency baseline null rates (on clean_df, near 0, plus raw_df reference)
    agency_null_rates: dict[str, dict[str, float]] = {}
    for agency, grp in clean_df.groupby("agency"):
        if len(grp) < 10:
            continue
        agency_null_rates[agency] = {
            col: round(float((grp[col].str.strip() == "").mean()), 4)
            for col in ["descriptor", "incident_zip", "resolution_description", "latitude", "closed_date"]
        }

    lat_vals = pd.to_numeric(clean_df["latitude"], errors="coerce").dropna()
    lon_vals = pd.to_numeric(clean_df["longitude"], errors="coerce").dropna()

    stats = {
        "raw_rows": len(raw_df),
        "clean_rows": len(clean_df),
        "zip_to_borough": zip_to_borough,
        "allowed_descriptors": allowed_descriptors,
        "pair_pmi": pair_pmi,
        "agency_null_rates": agency_null_rates,
        "lat_mean": round(float(lat_vals.mean()), 6),
        "lat_std": round(float(lat_vals.std()), 6),
        "lon_mean": round(float(lon_vals.mean()), 6),
        "lon_std": round(float(lon_vals.std()), 6),
        "reference_period": f"created_date < {REFERENCE_CUTOFF}",
    }
    if write:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        BASELINE_JSON_PATH.write_text(json.dumps(stats, indent=2), encoding="utf-8")
    return stats


if __name__ == "__main__":
    fetch_nyc_311_2023()
    stats, pool = load_eval_setup()
    print(f"Baseline from {stats['clean_rows']} reference rows; {len(pool)} held-out eval rows.")
    print(f"ZIP->Borough entries: {len(stats['zip_to_borough'])} | Complaint types: {len(stats['allowed_descriptors'])}")
