"""Pytest suite for Project B: injector, rule & stat detectors, hybrid pipeline, evaluation hygiene."""

from __future__ import annotations

import re

import pandas as pd
import pytest

from project_b.data_loader import REFERENCE_CUTOFF, load_eval_setup
from project_b.detectors.llm_detectors import PROBLEM_PROMPTS
from project_b.detectors.rule_detectors import CLOSED_CUE_RE, OPEN_CUE_RE, run_rule_detector
from project_b.detectors.stat_detectors import run_stat_detector
from project_b.evaluate import make_clean_batches
from project_b.hybrid_pipeline import TIER_ASSIGNMENT, run_hybrid_detector
from project_b.injector import (
    DONE_RESOLUTIONS,
    FIRST_NAMES,
    LAST_NAMES,
    NOT_DONE_RESOLUTIONS,
    PROBLEM_TYPES,
    inject_corruption,
)

BASELINE, EVAL_POOL = load_eval_setup(write_baseline=False)
CLEAN_BATCH = make_clean_batches(EVAL_POOL, 1, 200)[0]
SEEDS = [42, 7, 2024]


def _recall(res, inj) -> float:
    return len(res.flagged_indices & inj.corrupted_indices) / len(inj.corrupted_indices)


def test_baseline_is_learned_only_from_reference_period() -> None:
    created = pd.to_datetime(EVAL_POOL["created_date"], errors="coerce")
    assert (created >= pd.Timestamp(REFERENCE_CUTOFF)).all()
    assert BASELINE["reference_period"] == f"created_date < {REFERENCE_CUTOFF}"


def test_injection_varies_by_seed() -> None:
    a = inject_corruption(CLEAN_BATCH, "resolution_contradicts_status", BASELINE, seed=1)
    b = inject_corruption(CLEAN_BATCH, "resolution_contradicts_status", BASELINE, seed=2)
    assert a.corrupted_indices != b.corrupted_indices
    texts = set(a.df.loc[sorted(a.corrupted_indices), "resolution_description"])
    assert len(texts) > 3, "contradiction text should come from a varied pool, not one template"


def test_detectors_do_not_copy_injector_phrases() -> None:
    """Rule lexicons and LLM prompts must not contain 3-word phrases from the injector's text pools."""
    detector_text = " ".join([OPEN_CUE_RE.pattern, CLOSED_CUE_RE.pattern] + [p for _, p in PROBLEM_PROMPTS.values()]).lower()
    detector_text = re.sub(r"[^a-z ]", " ", detector_text)
    detector_text = " ".join(detector_text.split())
    stop = {"the", "a", "an", "is", "was", "are", "and", "or", "of", "to", "for", "by", "on", "in", "it", "this", "has", "been", "be", "but", "not", "no", "so", "far", "yet", "now", "at", "with", "will"}
    for sentence in NOT_DONE_RESOLUTIONS + DONE_RESOLUTIONS:
        words = re.sub(r"[^a-z ]", " ", sentence.lower()).split()
        for i in range(len(words) - 2):
            tri = words[i : i + 3]
            if sum(w not in stop for w in tri) < 2:
                continue  # function-word trigrams ("the request is") are not template leaks
            trigram = " ".join(tri)
            assert trigram not in detector_text, f"detector text copies injector phrase: {trigram!r}"
    prompts = " ".join(p for _, p in PROBLEM_PROMPTS.values())
    for name in FIRST_NAMES + LAST_NAMES:
        assert name not in prompts, f"LLM prompt leaks injected name {name!r}"


@pytest.mark.parametrize("ptype", PROBLEM_TYPES)
def test_injector_produces_non_empty_ground_truth(ptype: str) -> None:
    inj = inject_corruption(CLEAN_BATCH, ptype, BASELINE, rate=0.08, seed=42)
    assert inj.problem_type == ptype
    assert len(inj.corrupted_indices) > 0


@pytest.mark.parametrize("seed", SEEDS)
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
def test_rule_detectors_on_structural_problems(ptype: str, seed: int) -> None:
    inj = inject_corruption(CLEAN_BATCH, ptype, BASELINE, rate=0.08, seed=seed)
    res_bad = run_rule_detector(inj.df, ptype, BASELINE)
    res_clean = run_rule_detector(CLEAN_BATCH, ptype, BASELINE)
    assert res_bad.batch_alert is True
    if inj.granularity == "row":
        assert _recall(res_bad, inj) >= 0.95
        # Held-out clean rows may hold a few genuine rare cases; false alarms must stay small.
        assert len(res_clean.flagged_indices) / len(CLEAN_BATCH) <= 0.02
    else:
        assert res_clean.batch_alert is False


@pytest.mark.parametrize("seed", SEEDS)
def test_stat_null_spike_detects_spikes_rule_threshold_misses(seed: int) -> None:
    inj = inject_corruption(CLEAN_BATCH, "null_spike_agency", BASELINE, seed=seed)
    assert run_stat_detector(inj.df, "null_spike_agency", BASELINE).batch_alert is True
    assert run_stat_detector(CLEAN_BATCH, "null_spike_agency", BASELINE).batch_alert is False


@pytest.mark.parametrize("seed", SEEDS)
def test_stat_beats_rule_on_near_duplicates(seed: int) -> None:
    inj = inject_corruption(CLEAN_BATCH, "near_duplicates", BASELINE, seed=seed)
    stat_recall = _recall(run_stat_detector(inj.df, "near_duplicates", BASELINE), inj)
    rule_recall = _recall(run_rule_detector(inj.df, "near_duplicates", BASELINE), inj)
    assert stat_recall > rule_recall


@pytest.mark.parametrize("seed", SEEDS)
def test_keyword_rule_is_brittle_on_varied_contradiction_wording(seed: int) -> None:
    """Documents the measured finding: a generic keyword rule misses most paraphrased contradictions."""
    inj = inject_corruption(CLEAN_BATCH, "resolution_contradicts_status", BASELINE, seed=seed)
    assert _recall(run_rule_detector(inj.df, "resolution_contradicts_status", BASELINE), inj) < 0.9


@pytest.mark.parametrize("ptype", PROBLEM_TYPES)
def test_hybrid_pipeline_runs_cleanly_offline(ptype: str) -> None:
    inj = inject_corruption(CLEAN_BATCH, ptype, BASELINE, rate=0.08, seed=42)
    res = run_hybrid_detector(inj.df, ptype, BASELINE, use_llm=False)
    assert res.family == "hybrid"
    assert TIER_ASSIGNMENT[ptype] in ("tier1_rule", "tier2_stat", "tier3_hybrid_llm")
    assert res.batch_alert is True
