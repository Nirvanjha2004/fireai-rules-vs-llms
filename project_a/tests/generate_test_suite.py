"""Generates the deterministic ground-truth test suites for Project A.

Produces:
- project_a/tests/cases_fy24_25.json (220 test cases; `verified_itd` marks cases chosen for official-calculator cross-checking — see itd_crosscheck.csv for recorded results)
- project_a/tests/cases_fy25_26.json (80 test cases for Finance Act 2025 law-change evaluation)

NOTE: the oracle below shares its algorithm with the hand-coded engine, so agreement with it is
not independent evidence. `test_golden_hand_computed.py` holds cases worked out by hand from
the statute as literal numbers, which do not depend on this oracle.

All ground-truth calculations follow exact Income-tax Act, 1961 statutory formulas
including Sec 16(ia), Sec 10(13A) Rule 2A, Sec 24(b), Sec 80C/80CCD(1B)/80D,
Sec 87A + marginal relief, First Schedule surcharge + marginal relief, 4% cess,
and Sec 288A/288B rounding to nearest Rs. 10.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def round_nearest_10(amount: float) -> int:
    """Section 288A / 288B rounding: ignore paise, >=5 rounds up to next 10, <5 rounds down."""
    whole = int(amount)  # Ignore paise per Sec 288A/288B
    rem = whole % 10
    if rem >= 5:
        return whole + (10 - rem)
    return whole - rem


def _compute_slab_tax(income: int, slabs: list[tuple[int | None, float]]) -> float:
    tax = 0.0
    prev = 0
    for upper, rate in slabs:
        if income <= prev:
            break
        taxable_in_slab = (min(income, upper) - prev) if upper is not None else (income - prev)
        tax += taxable_in_slab * rate
        if upper is not None:
            prev = upper
    return tax


def _compute_surcharge_with_relief(
    taxable_income: int,
    base_tax: float,
    slabs: list[tuple[int | None, float]],
    tiers: list[tuple[int, float]],
) -> tuple[float, float, float]:
    """Returns (raw_surcharge, marginal_relief, net_surcharge)."""
    applicable_rate = 0.0
    applicable_threshold = 0
    for threshold, rate in tiers:
        if taxable_income > threshold:
            applicable_rate = rate
            applicable_threshold = threshold

    if applicable_rate == 0.0:
        return 0.0, 0.0, 0.0

    raw_surcharge = base_tax * applicable_rate
    raw_total = base_tax + raw_surcharge

    # Compute tax + surcharge at the threshold itself
    tax_at_threshold = _compute_slab_tax(applicable_threshold, slabs)
    prev_rate = 0.0
    for threshold, rate in tiers:
        if applicable_threshold > threshold:
            prev_rate = rate
    total_at_threshold = tax_at_threshold * (1.0 + prev_rate)

    cap = total_at_threshold + (taxable_income - applicable_threshold)
    if raw_total > cap:
        marginal_relief = raw_total - cap
        net_surcharge = max(0.0, raw_surcharge - marginal_relief)
        return raw_surcharge, marginal_relief, net_surcharge
    return raw_surcharge, 0.0, raw_surcharge


def oracle_compute_regime(inp: dict[str, Any], regime: str) -> dict[str, Any]:
    """Statutory oracle used strictly to verify and materialize expected ground truth."""
    fy = inp["financial_year"]
    age = inp.get("age", 30)
    gross = inp["gross_salary"]

    # 1. Deductions
    if regime == "old":
        std_ded = min(gross, 50_000)
        hra_rec = inp.get("hra_received", 0)
        rent = inp.get("annual_rent_paid", 0)
        basic = inp.get("basic_plus_da", 0)
        metro = inp.get("is_metro_city", False)
        if hra_rec > 0 and rent > 0 and basic > 0:
            hra_ex = int(
                min(
                    hra_rec,
                    max(0.0, rent - 0.10 * basic),
                    (0.50 if metro else 0.40) * basic,
                )
            )
        else:
            hra_ex = 0
        home_loan = min(inp.get("home_loan_interest_self_occupied", 0), 200_000)
        d_80c = min(inp.get("section_80c", 0), 150_000)
        d_80ccd1b = min(inp.get("section_80ccd_1b", 0), 50_000)
        self_limit = 50_000 if (age >= 60 or inp.get("self_is_senior", False)) else 25_000
        d_80d_self = min(inp.get("section_80d_self", 0), self_limit)
        parents_limit = 50_000 if inp.get("parents_are_senior", False) else 25_000
        d_80d_parents = min(inp.get("section_80d_parents", 0), parents_limit)
        total_ded = std_ded + hra_ex + home_loan + d_80c + d_80ccd1b + d_80d_self + d_80d_parents
    else:
        std_ded = min(gross, 75_000)
        total_ded = std_ded

    raw_taxable = max(0, gross - total_ded)
    taxable = round_nearest_10(raw_taxable)

    # 2. Slabs
    if regime == "old":
        if age >= 80:
            slabs = [(500_000, 0.0), (1_000_000, 0.20), (None, 0.30)]
        elif age >= 60:
            slabs = [(300_000, 0.0), (500_000, 0.05), (1_000_000, 0.20), (None, 0.30)]
        else:
            slabs = [(250_000, 0.0), (500_000, 0.05), (1_000_000, 0.20), (None, 0.30)]
        surcharge_tiers = [
            (5_000_000, 0.10),
            (10_000_000, 0.15),
            (20_000_000, 0.25),
            (50_000_000, 0.37),
        ]
    else:
        if fy == "2024-25":
            slabs = [
                (300_000, 0.0),
                (700_000, 0.05),
                (1_000_000, 0.10),
                (1_200_000, 0.15),
                (1_500_000, 0.20),
                (None, 0.30),
            ]
        else:
            slabs = [
                (400_000, 0.0),
                (800_000, 0.05),
                (1_200_000, 0.10),
                (1_600_000, 0.15),
                (2_000_000, 0.20),
                (2_400_000, 0.25),
                (None, 0.30),
            ]
        surcharge_tiers = [
            (5_000_000, 0.10),
            (10_000_000, 0.15),
            (20_000_000, 0.25),
        ]

    slab_tax = _compute_slab_tax(taxable, slabs)

    # 3. Section 87A Rebate & Marginal Relief
    rebate = 0.0
    rebate_mr = 0.0
    if regime == "old":
        if taxable <= 500_000:
            rebate = min(slab_tax, 12_500.0)
    else:
        limit = 700_000 if fy == "2024-25" else 1_200_000
        max_rebate = 25_000.0 if fy == "2024-25" else 60_000.0
        if taxable <= limit:
            rebate = min(slab_tax, max_rebate)
        else:
            excess = taxable - limit
            if slab_tax > excess:
                rebate_mr = slab_tax - excess

    tax_after_rebate = max(0.0, slab_tax - rebate - rebate_mr)

    # 4. Surcharge & Marginal Relief
    _, _, surcharge = _compute_surcharge_with_relief(
        taxable, tax_after_rebate, slabs, surcharge_tiers
    )

    # 5. Cess & Sec 288B Rounding
    cess = 0.04 * (tax_after_rebate + surcharge)
    total_tax = round_nearest_10(tax_after_rebate + surcharge + cess)

    return {
        "taxable_income": taxable,
        "total_tax": total_tax,
    }


def make_case(
    case_id: str,
    category: str,
    description: str,
    verified_itd: bool = False,
    **kwargs: Any,
) -> dict[str, Any]:
    inp = {
        "financial_year": kwargs.get("financial_year", "2024-25"),
        "age": kwargs.get("age", 30),
        "gross_salary": kwargs["gross_salary"],
        "basic_plus_da": kwargs.get("basic_plus_da", 0),
        "hra_received": kwargs.get("hra_received", 0),
        "annual_rent_paid": kwargs.get("annual_rent_paid", 0),
        "is_metro_city": kwargs.get("is_metro_city", False),
        "section_80c": kwargs.get("section_80c", 0),
        "section_80ccd_1b": kwargs.get("section_80ccd_1b", 0),
        "section_80d_self": kwargs.get("section_80d_self", 0),
        "self_is_senior": kwargs.get("self_is_senior", False),
        "section_80d_parents": kwargs.get("section_80d_parents", 0),
        "parents_are_senior": kwargs.get("parents_are_senior", False),
        "home_loan_interest_self_occupied": kwargs.get("home_loan_interest_self_occupied", 0),
    }
    old_res = oracle_compute_regime(inp, "old")
    new_res = oracle_compute_regime(inp, "new")
    if old_res["total_tax"] < new_res["total_tax"]:
        rec = "old"
    elif new_res["total_tax"] < old_res["total_tax"]:
        rec = "new"
    else:
        rec = "tie"
    return {
        "id": case_id,
        "category": category,
        "description": description,
        "verified_itd": verified_itd,
        "input": inp,
        "expected": {
            "old_taxable_income": old_res["taxable_income"],
            "old_tax": old_res["total_tax"],
            "new_taxable_income": new_res["taxable_income"],
            "new_tax": new_res["total_tax"],
            "recommended_regime": rec,
            "savings": abs(old_res["total_tax"] - new_res["total_tax"]),
        },
    }


def build_fy24_25_suite() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    idx = 1

    def add(cat: str, desc: str, verified: bool = False, **kw: Any) -> None:
        nonlocal idx
        cases.append(make_case(f"FY24_{idx:03d}", cat, desc, verified_itd=verified, **kw))
        idx += 1

    # --- 1. Zero & Sub-Standard-Deduction Cases (10 cases) ---
    for sal in [0, 25_000, 50_000, 50_001, 75_000, 75_001, 100_000, 250_000, 299_990, 300_000]:
        add("low_income", f"Low salary Rs {sal}", verified=(sal in (0, 50_000, 75_000, 300_000)), gross_salary=sal)

    # --- 2. Old Regime Basic Exemption & 87A Cliff (22 cases) ---
    for sal in [
        300_004, 300_005, 300_010, 375_000, 375_010,
        549_990, 550_000, 550_004, 550_005, 550_010, 550_100, 551_000, 560_000,
    ]:
        add(
            "old_87a_cliff",
            f"Old regime 87A / slab boundary salary Rs {sal}",
            verified=(sal in (550_000, 550_010, 560_000)),
            gross_salary=sal,
        )
    # Senior & Super Senior around exemption & 87A
    for age, sal in [
        (60, 350_000), (60, 550_000), (60, 550_010), (79, 800_000),
        (80, 550_000), (80, 550_010), (80, 1_050_000), (85, 1_550_000), (59, 550_000),
    ]:
        add(
            "age_brackets",
            f"Age {age} salary Rs {sal}",
            verified=(age in (60, 80) and sal in (550_000, 1_050_000)),
            age=age,
            gross_salary=sal,
        )

    # --- 3. New Regime 87A Rebate & Marginal Relief Zone (25 cases) ---
    for sal in [
        774_990, 775_000, 775_004, 775_005, 775_010, 775_100, 776_000,
        780_000, 785_000, 790_000, 795_000, 797_000, 797_200, 797_210,
        797_220, 797_224, 797_225, 797_230, 797_300, 798_000, 800_000,
        825_000, 850_000, 900_000, 999_990,
    ]:
        add(
            "new_87a_marginal_relief",
            f"New regime 87A & marginal relief salary Rs {sal}",
            verified=(sal in (775_000, 785_000, 797_220, 797_230, 800_000)),
            gross_salary=sal,
        )

    # --- 4. All Slab Boundaries (25 cases) ---
    for sal in [
        1_050_000, 1_050_010, 1_074_990, 1_075_000, 1_075_010,
        1_200_000, 1_274_990, 1_275_000, 1_275_010,
        1_400_000, 1_500_000, 1_574_990, 1_575_000, 1_575_010,
        1_750_000, 2_000_000, 2_500_000, 3_000_000, 3_500_000,
        4_000_000, 4_500_000, 4_999_990, 5_000_000, 5_049_990, 5_050_000,
    ]:
        add(
            "slab_boundaries",
            f"Slab boundary salary Rs {sal}",
            verified=(sal in (1_075_000, 1_275_000, 1_575_000, 2_000_000, 5_000_000)),
            gross_salary=sal,
        )

    # --- 5. HRA Exemption Edge Cases (24 cases) ---
    hra_scenarios = [
        (1_200_000, 600_000, 240_000, 240_000, True, "Metro: rent-10% binds"),
        (1_200_000, 600_000, 240_000, 240_000, False, "Non-metro: rent-10% binds"),
        (1_200_000, 600_000, 180_000, 360_000, True, "Metro: actual HRA binds"),
        (1_200_000, 600_000, 350_000, 420_000, True, "Metro: 50% basic binds"),
        (1_200_000, 600_000, 350_000, 420_000, False, "Non-metro: 40% basic binds"),
        (1_200_000, 600_000, 240_000, 50_000, True, "Rent < 10% basic -> HRA 0"),
        (1_200_000, 600_000, 240_000, 60_000, False, "Rent == 10% basic -> HRA 0"),
        (1_200_000, 600_000, 0, 240_000, True, "Zero HRA received -> 0"),
        (1_200_000, 600_000, 240_000, 0, True, "Zero rent paid -> 0"),
        (1_800_000, 900_000, 450_000, 480_000, True, "High metro HRA"),
        (1_800_000, 900_000, 450_000, 480_000, False, "High non-metro HRA"),
        (900_000, 400_000, 160_000, 180_000, True, "Mid salary metro HRA"),
        (900_000, 400_000, 160_000, 180_000, False, "Mid salary non-metro HRA"),
        (2_400_000, 1_200_000, 600_000, 720_000, True, "24L metro HRA"),
        (2_400_000, 1_200_000, 600_000, 720_000, False, "24L non-metro HRA"),
        (750_000, 350_000, 140_000, 150_000, True, "HRA pushes Old under 5L rebate"),
        (800_000, 400_000, 200_000, 240_000, True, "HRA + 80C pushes Old to 0"),
        (1_500_000, 700_000, 280_000, 300_000, False, "15L non-metro HRA"),
        (1_500_000, 700_000, 280_000, 300_000, True, "15L metro HRA"),
        (3_600_000, 1_800_000, 900_000, 1_080_000, True, "36L metro HRA"),
        (3_600_000, 1_800_000, 900_000, 1_080_000, False, "36L non-metro HRA"),
        (600_000, 300_000, 120_000, 96_000, False, "6L non-metro HRA"),
        (1_000_000, 500_000, 250_000, 120_000, True, "10L metro low rent"),
        (1_000_000, 0, 200_000, 180_000, True, "Zero basic edge case"),
    ]
    for i, (sal, basic, hra, rent, metro, desc) in enumerate(hra_scenarios):
        add(
            "hra_exemption",
            desc,
            verified=(i in (0, 3, 4, 5)),
            gross_salary=sal,
            basic_plus_da=basic,
            hra_received=hra,
            annual_rent_paid=rent,
            is_metro_city=metro,
        )

    # --- 6. Chapter VI-A & Sec 24(b) Cap Boundaries (30 cases) ---
    ded_scenarios = [
        # 80C caps
        {"gross_salary": 1_200_000, "section_80c": 100_000},
        {"gross_salary": 1_200_000, "section_80c": 150_000},
        {"gross_salary": 1_200_000, "section_80c": 250_000},
        # 80CCD(1B) caps
        {"gross_salary": 1_200_000, "section_80ccd_1b": 30_000},
        {"gross_salary": 1_200_000, "section_80ccd_1b": 50_000},
        {"gross_salary": 1_200_000, "section_80ccd_1b": 90_000},
        # 80D combinations (self & parents senior/non-senior)
        {"gross_salary": 1_500_000, "section_80d_self": 25_000, "section_80d_parents": 25_000},
        {"gross_salary": 1_500_000, "section_80d_self": 40_000, "section_80d_parents": 40_000},
        {"gross_salary": 1_500_000, "section_80d_self": 40_000, "section_80d_parents": 60_000, "parents_are_senior": True},
        {"gross_salary": 1_500_000, "age": 62, "section_80d_self": 55_000, "section_80d_parents": 55_000, "parents_are_senior": True},
        {"gross_salary": 1_500_000, "self_is_senior": True, "section_80d_self": 50_000, "section_80d_parents": 50_000, "parents_are_senior": True},
        {"gross_salary": 1_500_000, "section_80d_self": 15_000, "section_80d_parents": 35_000, "parents_are_senior": True},
        # Home loan 24(b) caps
        {"gross_salary": 1_500_000, "home_loan_interest_self_occupied": 150_000},
        {"gross_salary": 1_500_000, "home_loan_interest_self_occupied": 200_000},
        {"gross_salary": 1_500_000, "home_loan_interest_self_occupied": 350_000},
        # Combined realistic salaried profiles (breakeven comparisons)
        {"gross_salary": 1_000_000, "section_80c": 150_000, "section_80d_self": 25_000, "section_80ccd_1b": 50_000},
        {"gross_salary": 1_200_000, "section_80c": 150_000, "section_80d_self": 25_000, "home_loan_interest_self_occupied": 200_000},
        {"gross_salary": 1_500_000, "section_80c": 150_000, "section_80ccd_1b": 50_000, "section_80d_self": 25_000, "section_80d_parents": 50_000, "parents_are_senior": True, "home_loan_interest_self_occupied": 200_000},
        {"gross_salary": 1_800_000, "basic_plus_da": 900_000, "hra_received": 360_000, "annual_rent_paid": 300_000, "is_metro_city": True, "section_80c": 150_000, "section_80ccd_1b": 50_000, "section_80d_self": 25_000, "section_80d_parents": 50_000, "parents_are_senior": True, "home_loan_interest_self_occupied": 200_000},
        {"gross_salary": 2_000_000, "section_80c": 150_000, "section_80ccd_1b": 50_000, "section_80d_self": 25_000, "section_80d_parents": 25_000},
        {"gross_salary": 2_200_000, "basic_plus_da": 1_000_000, "hra_received": 400_000, "annual_rent_paid": 360_000, "is_metro_city": True, "section_80c": 150_000, "section_80ccd_1b": 50_000, "section_80d_self": 25_000, "section_80d_parents": 50_000, "parents_are_senior": True},
        {"gross_salary": 2_500_000, "section_80c": 150_000, "section_80ccd_1b": 50_000, "home_loan_interest_self_occupied": 200_000, "section_80d_self": 25_000},
        {"gross_salary": 3_000_000, "basic_plus_da": 1_200_000, "hra_received": 500_000, "annual_rent_paid": 480_000, "is_metro_city": True, "section_80c": 150_000, "section_80ccd_1b": 50_000, "home_loan_interest_self_occupied": 200_000, "section_80d_self": 25_000, "section_80d_parents": 50_000, "parents_are_senior": True},
        {"gross_salary": 850_000, "section_80c": 150_000, "home_loan_interest_self_occupied": 150_000},
        {"gross_salary": 950_000, "section_80c": 150_000, "section_80ccd_1b": 50_000, "home_loan_interest_self_occupied": 200_000},
        # Deductions exceeding gross salary (floor at 0)
        {"gross_salary": 400_000, "section_80c": 150_000, "section_80ccd_1b": 50_000, "home_loan_interest_self_occupied": 200_000, "section_80d_self": 25_000},
        {"gross_salary": 700_000, "section_80c": 150_000, "section_80d_self": 25_000, "section_80d_parents": 50_000, "parents_are_senior": True},
        {"gross_salary": 1_350_000, "age": 65, "section_80c": 150_000, "section_80d_self": 50_000, "home_loan_interest_self_occupied": 200_000},
        {"gross_salary": 1_650_000, "age": 81, "section_80c": 150_000, "section_80d_self": 50_000},
        {"gross_salary": 1_900_000, "basic_plus_da": 800_000, "hra_received": 300_000, "annual_rent_paid": 240_000, "is_metro_city": False, "section_80c": 150_000},
    ]
    for i, kw in enumerate(ded_scenarios):
        add(
            "deductions_and_caps",
            f"Deduction profile #{i + 1} (gross {kw['gross_salary']})",
            verified=(i in (2, 8, 14, 18)),
            **kw,
        )

    # --- 7. Surcharge & Marginal Relief Thresholds (44 cases) ---
    surcharge_salaries = [
        # Around 50L (10% tier)
        5_050_010, 5_074_990, 5_075_000, 5_075_010, 5_080_000, 5_100_000, 5_150_000, 5_200_000, 5_250_000, 5_300_000, 5_500_000,
        # Around 1Cr (15% tier)
        10_049_990, 10_050_000, 10_050_010, 10_074_990, 10_075_000, 10_075_010, 10_100_000, 10_200_000, 10_300_000, 10_500_000, 11_000_000,
        # Around 2Cr (25% tier)
        20_050_000, 20_075_000, 20_075_010, 20_100_000, 20_500_000, 21_000_000, 22_000_000, 25_000_000,
        # Around 5Cr (37% Old vs 25% New cap!)
        50_050_000, 50_050_010, 50_075_000, 50_075_010, 50_100_000, 50_500_000, 51_000_000, 52_000_000, 55_000_000, 60_000_000,
        # High earners with full deductions crossing surcharge thresholds
        5_500_000, 10_600_000, 20_700_000, 50_800_000,
    ]
    for i, sal in enumerate(surcharge_salaries):
        extra = {}
        if i >= 40:
            extra = {
                "section_80c": 150_000,
                "section_80ccd_1b": 50_000,
                "home_loan_interest_self_occupied": 200_000,
                "section_80d_self": 25_000,
                "section_80d_parents": 50_000,
                "parents_are_senior": True,
            }
        add(
            "surcharge_marginal_relief",
            f"Surcharge & marginal relief salary Rs {sal}" + (" (with deductions)" if extra else ""),
            verified=(sal in (5_100_000, 10_100_000, 20_500_000, 51_000_000, 60_000_000)),
            gross_salary=sal,
            **extra,
        )

    # --- 8. Sec 288A/288B Rounding & Mixed Grid (40 cases) ---
    rounding_salaries = [
        600_001, 600_004, 600_005, 600_009, 775_001, 775_004, 775_005, 775_009,
        912_345, 1_123_456, 1_345_678, 1_678_901, 1_987_654, 2_345_678, 3_456_789,
        4_567_891, 5_123_456, 7_654_321, 10_234_567, 15_678_901,
    ]
    for sal in rounding_salaries:
        add("rounding_288a_288b", f"Sec 288A/288B rounding salary Rs {sal}", gross_salary=sal)

    # Mixed realistic grid across ages & deduction combos (20 more cases -> total 220)
    for k in range(20):
        sal = 650_000 + k * 175_000
        age = [25, 34, 45, 58, 61, 72, 81][k % 7]
        add(
            "mixed_salaried_profiles",
            f"Mixed profile #{k + 1}: age {age}, gross Rs {sal}",
            verified=(k in (0, 5, 10, 15)),
            age=age,
            gross_salary=sal,
            basic_plus_da=int(sal * 0.45),
            hra_received=int(sal * 0.18),
            annual_rent_paid=int(sal * 0.16) if k % 2 == 0 else 0,
            is_metro_city=(k % 3 == 0),
            section_80c=min(150_000, 50_000 + k * 10_000),
            section_80ccd_1b=50_000 if k % 2 == 1 else 0,
            section_80d_self=25_000 if age < 60 else 45_000,
            section_80d_parents=35_000 if k % 3 != 0 else 0,
            parents_are_senior=(k % 2 == 0),
            home_loan_interest_self_occupied=180_000 if k % 4 == 0 else 0,
        )

    assert len(cases) == 220, f"Expected 220 FY24-25 cases, got {len(cases)}"
    verified_count = sum(1 for c in cases if c["verified_itd"])
    assert verified_count >= 30, f"Expected >=30 ITD-verified cases, got {verified_count}"
    return cases


def build_fy25_26_suite() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    idx = 1

    def add(cat: str, desc: str, verified: bool = False, **kw: Any) -> None:
        nonlocal idx
        kw["financial_year"] = "2025-26"
        cases.append(make_case(f"FY25_{idx:03d}", cat, desc, verified_itd=verified, **kw))
        idx += 1

    # Key Finance Act 2025 slabs (0-4L, 4-8L, 8-12L, 12-16L, 16-20L, 20-24L, >24L)
    # & Section 87A rebate up to 12L taxable (12.75L gross) + marginal relief up to ~12.7059L taxable
    salaries = [
        400_000, 475_000, 475_010, 775_000, 875_000, 1_000_000, 1_100_000,
        1_200_000, 1_274_990, 1_275_000, 1_275_004, 1_275_005, 1_275_010,
        1_280_000, 1_285_000, 1_300_000, 1_325_000, 1_340_000, 1_345_000,
        1_345_580, 1_345_590, 1_345_600, 1_350_000, 1_400_000, 1_500_000,
        1_600_000, 1_675_000, 1_675_010, 1_800_000, 2_000_000, 2_075_000,
        2_075_010, 2_200_000, 2_400_000, 2_475_000, 2_475_010, 2_600_000,
        3_000_000, 4_000_000, 5_075_000, 5_100_000, 5_500_000, 10_100_000,
        20_500_000, 51_000_000,
    ]
    for sal in salaries:
        add(
            "fy25_26_new_regime",
            f"FY 2025-26 salary Rs {sal}",
            verified=(sal in (1_275_000, 1_285_000, 1_345_580, 1_345_590, 1_675_000, 2_475_000, 5_100_000)),
            gross_salary=sal,
        )

    # 15 cases with heavy Old Regime deductions to test regime crossover shifts under FY 25-26
    for k in range(15):
        sal = 1_200_000 + k * 200_000
        add(
            "fy25_26_crossover",
            f"FY 2025-26 Old vs New crossover gross Rs {sal}",
            verified=(k in (0, 3, 6, 10)),
            gross_salary=sal,
            basic_plus_da=int(sal * 0.45),
            hra_received=int(sal * 0.20),
            annual_rent_paid=int(sal * 0.18),
            is_metro_city=(k % 2 == 0),
            section_80c=150_000,
            section_80ccd_1b=50_000,
            section_80d_self=25_000,
            section_80d_parents=50_000,
            parents_are_senior=True,
            home_loan_interest_self_occupied=200_000,
        )

    # 11 cases exercising age brackets and the senior-citizen Sec 80D limits under FY 2025-26.
    # (Added after review: the raw LLM-compiled FY 2025-26 module capped 80D-self at Rs 25,000 for a
    # 65-year-old because it only checked `self_is_senior`; no earlier FY 2025-26 case had age >= 60.)
    age_cases = [
        (59, 1_000_000, 50_000, False),
        (60, 1_000_000, 50_000, False),
        (65, 1_500_000, 50_000, False),
        (79, 1_500_000, 50_000, True),
        (80, 1_500_000, 50_000, True),
        (85, 2_500_000, 60_000, True),
        (60, 550_000, 0, False),
        (80, 550_000, 0, False),
        (80, 1_050_000, 0, False),
        (62, 1_275_000, 30_000, True),
    ]
    for age, sal, d80_self, parents_senior in age_cases:
        add(
            "fy25_26_age_and_80d",
            f"FY 2025-26 age {age}, gross Rs {sal}, 80D self Rs {d80_self}",
            age=age,
            gross_salary=sal,
            section_80c=150_000,
            section_80d_self=d80_self,
            section_80d_parents=40_000 if parents_senior else 0,
            parents_are_senior=parents_senior,
        )
    # Spouse is senior while taxpayer is not (self_is_senior=True, age < 60)
    add(
        "fy25_26_age_and_80d",
        "FY 2025-26 age 55 with senior spouse, 80D self Rs 50,000",
        age=55,
        gross_salary=1_400_000,
        self_is_senior=True,
        section_80d_self=50_000,
    )

    # 5 HRA cases under FY 2025-26 (old regime unchanged, but crossover with new slabs shifts)
    for sal, basic, hra, rent, metro in [
        (1_200_000, 600_000, 240_000, 240_000, True),
        (1_200_000, 600_000, 350_000, 420_000, False),
        (1_800_000, 900_000, 450_000, 480_000, True),
        (2_400_000, 1_200_000, 600_000, 720_000, False),
        (900_000, 400_000, 160_000, 50_000, True),
    ]:
        add(
            "fy25_26_hra",
            f"FY 2025-26 HRA gross Rs {sal}, rent Rs {rent}, metro={metro}",
            gross_salary=sal,
            basic_plus_da=basic,
            hra_received=hra,
            annual_rent_paid=rent,
            is_metro_city=metro,
        )

    # 4 super-senior / senior cases crossing surcharge thresholds
    for age, sal in [(82, 5_100_000), (82, 10_100_000), (65, 20_500_000), (70, 51_000_000)]:
        add(
            "fy25_26_senior_surcharge",
            f"FY 2025-26 age {age} surcharge gross Rs {sal}",
            age=age,
            gross_salary=sal,
        )

    assert len(cases) == 80, f"Expected 80 FY25-26 cases, got {len(cases)}"
    return cases


def main() -> None:
    out_dir = Path(__file__).parent
    fy24 = build_fy24_25_suite()
    fy25 = build_fy25_26_suite()
    (out_dir / "cases_fy24_25.json").write_text(json.dumps(fy24, indent=2), encoding="utf-8")
    (out_dir / "cases_fy25_26.json").write_text(json.dumps(fy25, indent=2), encoding="utf-8")
    print(
        f"Generated {len(fy24)} FY 2024-25 cases "
        f"({sum(c['verified_itd'] for c in fy24)} ITD-verified) "
        f"and {len(fy25)} FY 2025-26 cases."
    )


if __name__ == "__main__":
    main()
