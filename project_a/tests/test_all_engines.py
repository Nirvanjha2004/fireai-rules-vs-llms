"""Pytest suite verifying Hand-Coded and Reviewed LLM-Compiled engines across FY 2024-25 and FY 2025-26."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from project_a.engines.hand_coded import calculate_tax as calc_hand_coded
from project_a.engines.llm_compiled import calculate_tax as calc_llm_compiled
from project_a.schemas import TaxpayerInput

TESTS_DIR = Path(__file__).parent
FY24_CASES = json.loads((TESTS_DIR / "cases_fy24_25.json").read_text(encoding="utf-8"))
FY25_CASES = json.loads((TESTS_DIR / "cases_fy25_26.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", FY25_CASES, ids=lambda c: c["id"])
def test_hand_coded_fy25_26(case: dict) -> None:
    res = calc_hand_coded(TaxpayerInput(**case["input"]))
    exp = case["expected"]
    assert res.old_regime.total_tax == exp["old_tax"]
    assert res.new_regime.total_tax == exp["new_tax"]
    assert res.recommended_regime == exp["recommended_regime"]


@pytest.mark.parametrize("case", FY24_CASES, ids=lambda c: c["id"])
def test_llm_compiled_reviewed_fy24_25(case: dict) -> None:
    res = calc_llm_compiled(TaxpayerInput(**case["input"]), use_raw=False)
    exp = case["expected"]
    assert res.old_regime.total_tax == exp["old_tax"]
    assert res.new_regime.total_tax == exp["new_tax"]
    assert res.recommended_regime == exp["recommended_regime"]


@pytest.mark.parametrize("case", FY25_CASES, ids=lambda c: c["id"])
def test_llm_compiled_reviewed_fy25_26(case: dict) -> None:
    res = calc_llm_compiled(TaxpayerInput(**case["input"]), use_raw=False)
    exp = case["expected"]
    assert res.old_regime.total_tax == exp["old_tax"]
    assert res.new_regime.total_tax == exp["new_tax"]
    assert res.recommended_regime == exp["recommended_regime"]
