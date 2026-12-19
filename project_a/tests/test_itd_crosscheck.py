"""Cross-check against the official Income Tax Department calculator.

`itd_crosscheck.csv` holds cases entered by hand into the official calculator
(https://eportal.incometax.gov.in/iec/foservices/#/TaxCalc/calculator). The `itd_old_tax` and
`itd_new_tax` columns are the calculator's results, typed in by a person; the portal blocks
automated browsers. Rows with those columns blank are skipped.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from project_a.engines.hand_coded import calculate_tax
from project_a.schemas import TaxpayerInput

TESTS_DIR = Path(__file__).parent
ROWS = list(csv.DictReader((TESTS_DIR / "itd_crosscheck.csv").open(encoding="utf-8")))
CASES = {
    c["id"]: c
    for f in ("cases_fy24_25.json", "cases_fy25_26.json")
    for c in json.loads((TESTS_DIR / f).read_text(encoding="utf-8"))
}


@pytest.mark.parametrize("row", ROWS, ids=[r["case_id"] for r in ROWS])
def test_csv_matches_test_suite_and_engine(row: dict) -> None:
    """The 'our_*' columns in the CSV must agree with the suite inputs and the engine."""
    case = CASES[row["case_id"]]
    inp = case["input"]
    assert int(row["gross_salary"]) == inp["gross_salary"]
    assert int(row["age"]) == inp["age"]
    assert int(row["home_loan_interest_self_occupied"]) == inp["home_loan_interest_self_occupied"]
    res = calculate_tax(TaxpayerInput(**inp))
    assert int(row["our_old_taxable_income"]) == res.old_regime.taxable_income
    assert int(row["our_old_tax"]) == res.old_regime.total_tax
    assert int(row["our_new_taxable_income"]) == res.new_regime.taxable_income
    assert int(row["our_new_tax"]) == res.new_regime.total_tax


@pytest.mark.parametrize("row", ROWS, ids=[r["case_id"] for r in ROWS])
def test_taxable_income_matches_official_itd_calculator(row: dict) -> None:
    """Compare each taxable-income figure read off the official calculator (blank cells skipped)."""
    res = calculate_tax(TaxpayerInput(**CASES[row["case_id"]]["input"]))
    checked = 0
    for col, ours in (
        ("itd_old_taxable_income", res.old_regime.taxable_income),
        ("itd_new_taxable_income", res.new_regime.taxable_income),
    ):
        val = row[col].replace(",", "").strip()
        if val:
            assert ours == int(val), f"{col}: ours {ours} vs ITD {val}"
            checked += 1
    if not checked:
        pytest.skip("official calculator taxable income not recorded")


@pytest.mark.parametrize("row", ROWS, ids=[r["case_id"] for r in ROWS])
def test_engine_matches_official_itd_calculator(row: dict) -> None:
    if not row["itd_old_tax"].strip() or not row["itd_new_tax"].strip():
        pytest.skip("official calculator result not entered yet")
    res = calculate_tax(TaxpayerInput(**CASES[row["case_id"]]["input"]))
    itd_old = int(row["itd_old_tax"].replace(",", ""))
    itd_new = int(row["itd_new_tax"].replace(",", ""))
    assert res.old_regime.total_tax == itd_old, f"old regime: ours {res.old_regime.total_tax} vs ITD {itd_old}"
    assert res.new_regime.total_tax == itd_new, f"new regime: ours {res.new_regime.total_tax} vs ITD {itd_new}"
