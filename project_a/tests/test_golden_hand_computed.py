"""Golden cases worked out BY HAND from the statute, independent of the test-suite oracle.

`generate_test_suite.py` derives expected values with an oracle that shares its algorithm with the
hand-coded engine, so a bug common to both would go unnoticed. The figures below are literals, each
with its derivation, so they check the engines against arithmetic done outside the code.
"""

from __future__ import annotations

import pytest

from project_a.engines.hand_coded import calculate_tax as calc_hand_coded
from project_a.engines.llm_compiled import calculate_tax as calc_llm_compiled
from project_a.schemas import TaxpayerInput

GOLDEN = [
    # G1 FY24-25, 12L gross, no deductions.
    #   Old: 12,00,000-50,000=11,50,000 -> 12,500 + 1,00,000 + 30%*1,50,000=45,000 = 1,57,500; +4% = 1,63,800
    #   New: 12,00,000-75,000=11,25,000 -> 20,000 + 30,000 + 15%*1,25,000=18,750 = 68,750; +4% = 71,500
    ("G1", dict(financial_year="2024-25", gross_salary=1_200_000), 163_800, 71_500),
    # G2 FY24-25, 7.75L gross. New taxable 7,00,000 -> slab 20,000, 87A rebate 20,000 -> 0.
    #   Old taxable 7,25,000 -> 12,500 + 45,000 = 57,500; +4% = 59,800
    ("G2", dict(financial_year="2024-25", gross_salary=775_000), 59_800, 0),
    # G3 FY24-25, 7.85L gross. New taxable 7,10,000 -> slab 21,000; 87A marginal relief caps tax at
    #   income over 7L = 10,000; +4% = 10,400.  Old 7,35,000 -> 12,500 + 47,000 = 59,500; +4% = 61,880
    ("G3", dict(financial_year="2024-25", gross_salary=785_000), 61_880, 10_400),
    # G4 FY25-26, 12.75L gross. New taxable 12,00,000 -> slab 60,000, rebate 60,000 -> 0.
    #   Old 12,25,000 -> 12,500 + 1,00,000 + 67,500 = 1,80,000; +4% = 1,87,200
    ("G4", dict(financial_year="2025-26", gross_salary=1_275_000), 187_200, 0),
    # G5 FY25-26, 12.85L gross. New taxable 12,10,000 -> slab 61,500; marginal relief caps at 10,000;
    #   +4% = 10,400.  Old 12,35,000 -> 1,12,500 + 70,500 = 1,83,000; +4% = 1,90,320
    ("G5", dict(financial_year="2025-26", gross_salary=1_285_000), 190_320, 10_400),
    # G6 FY25-26, age 65, 15L gross, 80D self 50,000 (senior cap 50,000).
    #   Old: 15,00,000-50,000-50,000=14,00,000; senior slabs 10,000 + 1,00,000 + 1,20,000 = 2,30,000; +4% = 2,39,200
    #   New: 14,25,000 -> 20,000 + 40,000 + 15%*2,25,000=33,750 = 93,750; +4% = 97,500
    ("G6", dict(financial_year="2025-26", age=65, gross_salary=1_500_000, section_80d_self=50_000), 239_200, 97_500),
    # G7 FY24-25, 51L gross (surcharge marginal relief at 50L).
    #   New: taxable 50,25,000 -> slab 11,97,500; tax at 50L = 11,90,000; cap 11,90,000+25,000 = 12,15,000
    #        (raw 11,97,500*1.10 = 13,17,250 > cap) -> 12,15,000; +4% = 12,63,600
    #   Old: taxable 50,50,000 -> slab 13,27,500; tax at 50L = 13,12,500; cap 13,62,500
    #        (raw 14,60,250 > cap) -> 13,62,500; +4% = 14,17,000
    ("G7", dict(financial_year="2024-25", gross_salary=5_100_000), 1_417_000, 1_263_600),
    # G8 FY24-25 HRA, metro. Exempt = min(2,40,000; 2,40,000-60,000=1,80,000; 3,00,000) = 1,80,000.
    #   Old: 12,00,000-50,000-1,80,000 = 9,70,000 -> 12,500 + 94,000 = 1,06,500; +4% = 1,10,760
    #   New: same as G1 = 71,500
    (
        "G8",
        dict(
            financial_year="2024-25",
            gross_salary=1_200_000,
            basic_plus_da=600_000,
            hra_received=240_000,
            annual_rent_paid=240_000,
            is_metro_city=True,
        ),
        110_760,
        71_500,
    ),
    # G9 FY24-25, age 80, 10.5L gross. Old taxable 10,00,000, super-senior slabs: 20%*5,00,000 =
    #   1,00,000; +4% = 1,04,000.  New 9,75,000 -> 20,000 + 27,500 = 47,500; +4% = 49,400
    ("G9", dict(financial_year="2024-25", age=80, gross_salary=1_050_000), 104_000, 49_400),
    # G10 FY24-25 Sec 288A rounding, gross 6,00,004.
    #   New: 5,25,004 -> rounds to 5,25,000 -> slab 11,250, fully rebated -> 0
    #   Old: 5,50,004 -> rounds to 5,50,000 -> 12,500 + 10,000 = 22,500; +4% = 23,400
    ("G10", dict(financial_year="2024-25", gross_salary=600_004), 23_400, 0),
]


@pytest.mark.parametrize("engine", ["hand_coded", "llm_compiled_reviewed"])
@pytest.mark.parametrize("case_id,inp,exp_old,exp_new", GOLDEN, ids=[g[0] for g in GOLDEN])
def test_golden_hand_computed(engine: str, case_id: str, inp: dict, exp_old: int, exp_new: int) -> None:
    taxpayer = TaxpayerInput(**inp)
    res = calc_hand_coded(taxpayer) if engine == "hand_coded" else calc_llm_compiled(taxpayer, use_raw=False)
    assert res.old_regime.total_tax == exp_old, f"{case_id} old regime"
    assert res.new_regime.total_tax == exp_new, f"{case_id} new regime"
