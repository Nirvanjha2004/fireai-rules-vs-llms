"""Pytest suite for Project B: 12-type corruption injector, rule & stat detectors, and hybrid pipeline."""

from __future__ import annotations

import json

import pytest

from project_b.data_loader import BASELINE_JSON_PATH, build_clean_dataset, load_raw_df
from project_b.detectors.rule_detectors import run_rule_detector
from project_b.detectors.stat_detectors import run_stat_detector
from project_b.hybrid_pipeline import TIER_ASSIGNMENT, run_hybrid_detector
from project_b.injector import PROBLEM_TYPES, inject_corruption

RAW_DF = load_raw_df()
CLEAN_BATCH = build_clean_dataset(RAW_DF).iloc[:200].copy().reset_index(drop=True)
BASELINE = json.loads(BASELINE_JSON_PATH.read_text(encoding="utf-8"))


@pytest.mark.parametrize("ptype", PROBLEM_TYPES)
def test_injector_produces_non_empty_ground_truth(ptype: str) -> None:
    inj = inject_corruption(CLEAN_BATCH, ptype, BASELINE, rate=0.08, seed=42)
    assert inj.problem_type == ptype
    assert len(inj.corrupted_indices) > 0


@pytest.mark.parametrize(
    "ptype",
    [
        "renamed_or_dropped_column",
        "column_type_change",
        "date_format_switch",
        "lat_lon_swapped",
        "exact_duplicates",
        "closed_before_created",
        "zip_borough_mismatch",
        "complaint_descriptor_mismatch",
    ],
)
def test_rule_detectors_high_precision_and_recall(ptype: str) -> None:
    inj = inject_corruption(CLEAN_BATCH, ptype, BASELINE, rate=0.08, seed=42)
    res_bad = run_rule_detector(inj.df, ptype, BASELINE)
    res_clean = run_rule_detector(CLEAN_BATCH, ptype, BASELINE)

    assert res_bad.batch_alert is True
    assert res_clean.batch_alert is False
    if inj.granularity == "row":
        recall = len(res_bad.flagged_indices & inj.corrupted_indices) / len(inj.corrupted_indices)
        assert recall >= 0.95


@pytest.mark.parametrize("ptype", ["near_duplicates", "null_spike_agency", "complaint_descriptor_mismatch"])
def test_stat_detectors_excel_on_statistical_problems(ptype: str) -> None:
    inj = inject_corruption(CLEAN_BATCH, ptype, BASELINE, rate=0.08, seed=42)
    res_bad = run_stat_detector(inj.df, ptype, BASELINE)
    res_clean = run_stat_detector(CLEAN_BATCH, ptype, BASELINE)

    assert res_bad.batch_alert is True
    if inj.granularity == "row":
        recall = len(res_bad.flagged_indices & inj.corrupted_indices) / len(inj.corrupted_indices)
        fa_rate = len(res_clean.flagged_indices) / len(CLEAN_BATCH)
        assert recall >= 0.90
        assert fa_rate <= 0.05
    else:
        assert res_clean.batch_alert is False


@pytest.mark.parametrize("ptype", PROBLEM_TYPES)
def test_hybrid_pipeline_runs_cleanly_offline(ptype: str) -> None:
    inj = inject_corruption(CLEAN_BATCH, ptype, BASELINE, rate=0.08, seed=42)
    res = run_hybrid_detector(inj.df, ptype, BASELINE, use_llm=False)
    assert res.family == "hybrid"
    assert TIER_ASSIGNMENT[ptype] in ("tier1_rule", "tier2_stat", "tier3_hybrid_llm")
    assert res.batch_alert is True
