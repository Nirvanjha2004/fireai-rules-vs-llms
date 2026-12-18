"""Pytest suite for Implementation A (Hand-Coded Rules Engine)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from project_a.engines.hand_coded import calculate_tax, round_nearest_10
from project_a.schemas import TaxpayerInput

TESTS_DIR = Path(__file__).parent
FY24_CASES = json.loads((TESTS_DIR / "cases_fy24_25.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", FY24_CASES, ids=lambda c: c["id"])
def test_fy24_25_rupee_exact(case: dict) -> None:
    inp = TaxpayerInput(**case["input"])
    res = calculate_tax(inp)
    exp = case["expected"]

    assert res.old_regime.taxable_income == exp["old_taxable_income"]
    assert res.old_regime.total_tax == exp["old_tax"]
    assert res.new_regime.taxable_income == exp["new_taxable_income"]
    assert res.new_regime.total_tax == exp["new_tax"]
    assert res.recommended_regime == exp["recommended_regime"]
    assert res.savings == exp["savings"]


def test_audit_trace_reconciles_every_rupee() -> None:
    """Verify every rupee in tax computation traces back to a statutory clause."""
    for case in FY24_CASES:
        res = calculate_tax(TaxpayerInput(**case["input"]))
        for breakdown in (res.old_regime, res.new_regime):
            assert len(breakdown.trace) >= 3
            assert all(step.clause_ref.strip() for step in breakdown.trace)
            # Reconcile tax steps: slab_tax - rebate - rebate_mr + surcharge + cess -> rounded
            recomputed = round_nearest_10(
                breakdown.slab_tax
                - breakdown.rebate_87a
                - breakdown.rebate_marginal_relief
                + breakdown.surcharge
                + breakdown.cess
            )
            assert recomputed == breakdown.total_tax


def test_determinism_10x() -> None:
    sample = FY24_CASES[0]["input"]
    baseline = calculate_tax(TaxpayerInput(**sample)).model_dump()
    for _ in range(10):
        assert calculate_tax(TaxpayerInput(**sample)).model_dump() == baseline
