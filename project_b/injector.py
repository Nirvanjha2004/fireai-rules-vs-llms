"""Task 2: Controlled 12-type corruption injector for NYC 311 batches.

Injects each of the 12 assignment problem types into clean batches at a controlled rate with
deterministic seeding and exact ground-truth labels so all detector families can be measured.

Each corruption is randomised per seed (formats, magnitudes, target agency, free-text wording) so
detectors are not measured against a handful of fixed templates. The detector code must not copy
phrases from the pools below; `tests/test_project_b.py` enforces this for the rule lexicons and
LLM prompts.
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


# Resolution text that says the work is NOT done (injected on rows whose status is Closed).
NOT_DONE_RESOLUTIONS = [
    "An inspector will be sent out to the location; the request is still being worked on.",
    "The agency has not visited the site yet. Follow-up is pending.",
    "This complaint was forwarded to the field team and is awaiting an inspection date.",
    "We are still reviewing your request and will update you once a crew is assigned.",
    "No action has been taken so far; the complaint is in the queue for assignment.",
    "Your request has been received and will be scheduled for inspection in the coming weeks.",
    "A technician could not access the property; another visit will be arranged.",
    "The issue remains under investigation.",
    "Officers have been notified and will respond when a unit becomes available.",
    "The complaint is open and waiting for review by a supervisor.",
]

# Resolution text that says the work IS done (injected on rows whose status is not Closed).
DONE_RESOLUTIONS = [
    "The Department of Sanitation cleaned the location and this request is now complete.",
    "Inspectors visited the address, the condition was fixed, and no further action is needed.",
    "The Police Department responded and the matter was resolved on arrival.",
    "Repairs were finished and the case was closed by the agency.",
    "The agency confirmed the violation was corrected; this service request is done.",
    "Work order completed. The complaint has been closed.",
    "A crew removed the debris yesterday and the job is finished.",
    "The landlord restored heat and the inspector verified it; nothing further is required.",
]

FIRST_NAMES = ["Maria", "James", "Aisha", "Wei", "Carlos", "Fatima", "Daniel", "Olga", "Kwame", "Priya", "Liam", "Rosa"]
LAST_NAMES = ["Hernandez", "O'Brien", "Okafor", "Chen", "Kowalczyk", "Patel", "Goldberg", "Nguyen", "Rossi", "Mensah"]
EMAIL_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "aol.com", "icloud.com"]
AREA_CODES = ["212", "718", "347", "646", "917", "929"]


def _random_phone(rng: np.random.Generator) -> str:
    a = str(rng.choice(AREA_CODES))
    b, c = int(rng.integers(200, 999)), int(rng.integers(0, 9999))
    style = int(rng.integers(0, 5))
    return [
        f"({a}) {b}-{c:04d}",
        f"{a}-{b}-{c:04d}",
        f"{a}.{b}.{c:04d}",
        f"+1 {a} {b} {c:04d}",
        f"{a}{b}{c:04d}",  # bare 10 digits
    ][style]


def _pii_snippet(rng: np.random.Generator) -> tuple[str, str]:
    first, last = str(rng.choice(FIRST_NAMES)), str(rng.choice(LAST_NAMES))
    kind = ["phone", "email", "name"][int(rng.integers(0, 3))]
    if kind == "phone":
        frames = [
            " Caller asked to be reached at {p}.",
            " Callback number {p}.",
            " Resident can be contacted on {p} after 5pm.",
        ]
        return kind, str(rng.choice(frames)).format(p=_random_phone(rng))
    if kind == "email":
        sep = str(rng.choice([".", "_", ""]))
        email = f"{first.lower()}{sep}{last.lower().replace(chr(39), '')}{int(rng.integers(1, 99))}@{rng.choice(EMAIL_DOMAINS)}"
        frames = [" Photos were sent from {e}.", " Complainant email: {e}", " Follow-up sent to {e}."]
        return kind, str(rng.choice(frames)).format(e=email)
    frames = [
        " Spoke with {f} {l} on site.",
        " Tenant {f} {l} reported the condition again.",
        " Per caller {fl} {ll}, the problem started last week.",
        " Mr. {l} confirmed access to apartment {apt}.",
        " Building super {f} {l} let the inspector in.",
    ]
    return kind, str(rng.choice(frames)).format(
        f=first, l=last, fl=first.lower(), ll=last.lower(), apt=f"{int(rng.integers(1, 20))}{rng.choice(list('ABCDEF'))}"
    )


def _small_text_edit(text: str, rng: np.random.Generator) -> str:
    edits = [
        lambda t: t + " (updated)",
        lambda t: t + " Follow-up logged.",
        lambda t: t.rstrip("."),
        lambda t: t.replace(" the ", " the  ", 1),
        lambda t: (t[:10] + t[11] + t[10] + t[12:]) if len(t) > 12 else t + ".",
        lambda t: t.upper() if len(t) < 60 else t[:1].lower() + t[1:],
    ]
    return edits[int(rng.integers(0, len(edits)))](text)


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

    def pick(size: int) -> set[int]:
        return set(int(i) for i in rng.choice(n, size=min(size, n), replace=False))

    if problem_type == "renamed_or_dropped_column":
        targets = ["borough", "incident_zip", "closed_date", "descriptor", "status"]
        col = str(rng.choice(targets))
        if rng.random() < 0.5:
            new_name = str(rng.choice([f"{col}_name", col.upper(), col.replace("_", " ").title(), f"{col}_v2"]))
            df = df.rename(columns={col: new_name})
            meta = {"action": "renamed", "from": col, "to": new_name}
        else:
            df = df.drop(columns=[col])
            meta = {"action": "dropped", "column": col}
        return InjectionResult(problem_type, "batch", df, set(range(n)), meta)

    if problem_type == "column_type_change":
        col = str(rng.choice(["latitude", "longitude", "incident_zip"]))
        idxs = pick(k)
        for i in sorted(idxs):
            v = str(df.at[i, col])
            if col == "incident_zip":
                bad = [f"{v}.0", f"{int(v):,}", f"ZIP {v}", "N/A"][int(rng.integers(0, 4))]
            else:
                bad = [v.replace(".", ","), f"'{v}'", "N/A", "unknown", f"{v}{'N' if col == 'latitude' else 'W'}"][
                    int(rng.integers(0, 5))
                ]
            df.at[i, col] = bad
        return InjectionResult(problem_type, "row", df, idxs, {"column": col})

    if problem_type == "date_format_switch":
        fmt = str(rng.choice(["%m/%d/%Y %I:%M %p", "%d-%m-%Y %H:%M", "%Y/%m/%d %H:%M:%S", "%b %d %Y %H:%M"]))
        frac = float(rng.uniform(0.1, 0.4))
        start_idx = max(1, n - max(k, int(n * frac)))
        idxs = set(range(start_idx, n))
        for i in sorted(idxs):
            dt = pd.to_datetime(df.at[i, "created_date"], errors="coerce")
            if pd.notna(dt):
                df.at[i, "created_date"] = dt.strftime(fmt)
        return InjectionResult(problem_type, "row", df, idxs, {"switch_at_row": start_idx, "format": fmt})

    if problem_type == "lat_lon_swapped":
        idxs = pick(k)
        for i in sorted(idxs):
            lat, lon = df.at[i, "latitude"], df.at[i, "longitude"]
            df.at[i, "latitude"], df.at[i, "longitude"] = lon, lat
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "exact_duplicates":
        src_idxs = sorted(pick(k))
        dupes = df.iloc[src_idxs].copy()
        df = pd.concat([df, dupes], ignore_index=True)
        dup_idxs = set(range(n, len(df)))
        return InjectionResult(problem_type, "row", df, dup_idxs, {"num_dupes": len(dup_idxs)})

    if problem_type == "near_duplicates":
        src_idxs = sorted(pick(k))
        near_rows = df.iloc[src_idxs].copy().reset_index(drop=True)
        for j in range(len(near_rows)):
            near_rows.at[j, "unique_key"] = str(int(rng.integers(70_000_000, 99_999_999)))
            dt = pd.to_datetime(near_rows.at[j, "created_date"], errors="coerce")
            if pd.notna(dt):
                delta = pd.Timedelta(seconds=int(rng.integers(30, 540)))
                near_rows.at[j, "created_date"] = (dt + delta).strftime("%Y-%m-%dT%H:%M:%S.000")
            near_rows.at[j, "resolution_description"] = _small_text_edit(
                str(near_rows.at[j, "resolution_description"]), rng
            )
        df = pd.concat([df, near_rows], ignore_index=True)
        near_idxs = set(range(n, len(df)))
        return InjectionResult(problem_type, "row", df, near_idxs, {"num_near_dupes": len(near_idxs)})

    if problem_type == "null_spike_agency":
        counts = df["agency"].value_counts()
        eligible = [str(a) for a, c in counts.items() if c >= 20]
        target_agency = str(rng.choice(eligible)) if eligible else str(counts.index[0])
        ag_idxs = df.index[df["agency"] == target_agency].tolist()
        spike_rate = float(rng.uniform(0.3, 0.85))
        fields = [["descriptor"], ["resolution_description"], ["descriptor", "resolution_description"]][
            int(rng.integers(0, 3))
        ]
        spike_n = max(1, int(len(ag_idxs) * spike_rate))
        chosen = set(int(i) for i in rng.choice(ag_idxs, size=spike_n, replace=False))
        for i in chosen:
            for f in fields:
                df.at[i, f] = ""
        return InjectionResult(
            problem_type,
            "batch",
            df,
            chosen,
            {"target_agency": target_agency, "fields": fields, "spike_rate": round(spike_rate, 2)},
        )

    if problem_type == "closed_before_created":
        idxs = pick(k)
        for i in sorted(idxs):
            dt = pd.to_datetime(df.at[i, "created_date"], errors="coerce")
            if pd.notna(dt):
                delta = pd.Timedelta(minutes=int(rng.integers(5, 60 * 24 * 10)))
                df.at[i, "closed_date"] = (dt - delta).strftime("%Y-%m-%dT%H:%M:%S.000")
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "zip_borough_mismatch":
        idxs = pick(k)
        borough_list = sorted(VALID_BOROUGHS)
        for i in sorted(idxs):
            cur = df.at[i, "borough"]
            others = [b for b in borough_list if b != cur]
            df.at[i, "borough"] = str(rng.choice(others))
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "complaint_descriptor_mismatch":
        allowed = baseline.get("allowed_descriptors", {})
        all_descs = sorted({d for ds in allowed.values() for d in ds})
        idxs = pick(k)
        for i in sorted(idxs):
            valid_for_ct = set(allowed.get(df.at[i, "complaint_type"], []))
            incompatible = [d for d in all_descs if d not in valid_for_ct]
            if incompatible:
                df.at[i, "descriptor"] = str(rng.choice(incompatible))
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "resolution_contradicts_status":
        idxs = pick(k)
        for i in sorted(idxs):
            if df.at[i, "status"] == "Closed":
                df.at[i, "resolution_description"] = str(rng.choice(NOT_DONE_RESOLUTIONS))
            else:
                df.at[i, "status"] = str(rng.choice(["Open", "In Progress", "Assigned"]))
                df.at[i, "resolution_description"] = str(rng.choice(DONE_RESOLUTIONS))
        return InjectionResult(problem_type, "row", df, idxs, {})

    if problem_type == "pii_in_free_text":
        idxs = pick(k)
        subtypes: dict[int, str] = {}
        for i in sorted(idxs):
            pii_kind, snippet = _pii_snippet(rng)
            df.at[i, "resolution_description"] = str(df.at[i, "resolution_description"]) + snippet
            subtypes[i] = pii_kind
        return InjectionResult(problem_type, "row", df, idxs, {"pii_subtypes": subtypes})

    raise ValueError(f"Unknown problem_type: {problem_type}")
