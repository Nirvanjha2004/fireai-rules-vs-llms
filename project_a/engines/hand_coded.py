"""Implementation A — Hand-Coded Config-Driven Rules Engine.

Pure deterministic Python engine backed by versioned per-FY JSON rule tables.
Every rupee in the output is traced to its exact Income-tax Act / Finance Act clause.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from project_a.schemas import (
    DeductionsBreakdown,
    FinancialYear,
    RegimeName,
    TaxBreakdown,
    TaxComparisonResult,
    TaxpayerInput,
    TraceStep,
)

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"


@lru_cache(maxsize=8)
def load_rules(fy: FinancialYear) -> dict[str, Any]:
    filename = f"fy_{fy.replace('-', '_')}.json"
    path = RULES_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"No hand-coded rule config found for FY {fy} at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def round_nearest_10(amount: float) -> int:
    """Section 288A / 288B rounding to nearest multiple of Rs. 10 (paise ignored)."""
    whole = int(amount)
    rem = whole % 10
    return whole + (10 - rem) if rem >= 5 else whole - rem


def _compute_slab_tax(
    income: int, slabs: list[dict[str, Any]], trace: list[TraceStep] | None, clause_prefix: str
) -> float:
    tax = 0.0
    prev = 0
    for slab in slabs:
        upper = slab["upper"]
        rate = float(slab["rate"])
        if income <= prev:
            break
        span = (min(income, upper) - prev) if upper is not None else (income - prev)
        slab_amt = span * rate
        tax += slab_amt
        if trace is not None and span > 0:
            upper_label = f"Rs {upper:,}" if upper is not None else "above"
            trace.append(
                TraceStep(
                    step=f"Slab Rs {prev:,} to {upper_label} @ {int(rate * 100)}%",
                    clause_ref=clause_prefix,
                    amount=round(slab_amt, 2),
                    formula=f"Rs {span:,} * {rate:.2f} = Rs {slab_amt:,.2f}",
                )
            )
        if upper is not None:
            prev = upper
    return tax


def _compute_surcharge(
    taxable_income: int,
    base_tax: float,
    slabs: list[dict[str, Any]],
    tiers: list[dict[str, Any]],
) -> tuple[float, float, float, float, int]:
    """Returns (raw_surcharge, marginal_relief, net_surcharge, rate_applied, threshold_applied)."""
    applicable_rate = 0.0
    applicable_threshold = 0
    for tier in tiers:
        if taxable_income > tier["threshold"]:
            applicable_rate = float(tier["rate"])
            applicable_threshold = int(tier["threshold"])

    if applicable_rate == 0.0 or base_tax <= 0.0:
        return 0.0, 0.0, 0.0, 0.0, 0

    raw_surcharge = base_tax * applicable_rate
    raw_total = base_tax + raw_surcharge

    # Tax + surcharge at the threshold income
    tax_at_threshold = _compute_slab_tax(applicable_threshold, slabs, None, "")
    prev_rate = 0.0
    for tier in tiers:
        if applicable_threshold > tier["threshold"]:
            prev_rate = float(tier["rate"])
    total_at_threshold = tax_at_threshold * (1.0 + prev_rate)

    cap = total_at_threshold + (taxable_income - applicable_threshold)
    if raw_total > cap:
        marginal_relief = raw_total - cap
        net_surcharge = max(0.0, raw_surcharge - marginal_relief)
        return raw_surcharge, marginal_relief, net_surcharge, applicable_rate, applicable_threshold
    return raw_surcharge, 0.0, raw_surcharge, applicable_rate, applicable_threshold


def compute_regime(inp: TaxpayerInput, regime: RegimeName) -> TaxBreakdown:
    rules = load_rules(inp.financial_year)
    r_cfg = rules["old_regime"] if regime == "old" else rules["new_regime"]
    trace: list[TraceStep] = []

    gross = inp.gross_salary
    trace.append(
        TraceStep(
            step="Gross Salary",
            clause_ref="Section 15 & 17 (Income from Salaries)",
            amount=float(gross),
            formula=f"Rs {gross:,}",
        )
    )

    # 1. Deductions
    std_ded = min(gross, int(r_cfg["standard_deduction"]))
    trace.append(
        TraceStep(
            step="Standard Deduction",
            clause_ref="Section 16(ia)",
            amount=float(-std_ded),
            formula=f"min(Rs {gross:,}, Rs {r_cfg['standard_deduction']:,}) = Rs {std_ded:,}",
        )
    )

    hra_ex = 0
    if r_cfg.get("hra_allowed", False) and inp.hra_received > 0 and inp.annual_rent_paid > 0 and inp.basic_plus_da > 0:
        pct = r_cfg["hra_metro_pct"] if inp.is_metro_city else r_cfg["hra_non_metro_pct"]
        comp_a = float(inp.hra_received)
        comp_b = max(0.0, inp.annual_rent_paid - r_cfg["hra_basic_threshold_pct"] * inp.basic_plus_da)
        comp_c = pct * inp.basic_plus_da
        hra_ex = int(min(comp_a, comp_b, comp_c))
        if hra_ex > 0:
            trace.append(
                TraceStep(
                    step="HRA Exemption",
                    clause_ref="Section 10(13A) read with Rule 2A",
                    amount=float(-hra_ex),
                    formula=f"min(HRA={comp_a:,.0f}, Rent-10%Basic={comp_b:,.0f}, {int(pct*100)}%Basic={comp_c:,.0f}) = Rs {hra_ex:,}",
                )
            )

    home_loan = min(inp.home_loan_interest_self_occupied, int(r_cfg["home_loan_interest_limit"]))
    if home_loan > 0:
        trace.append(
            TraceStep(
                step="Home-Loan Interest (Self-Occupied)",
                clause_ref="Section 24(b)",
                amount=float(-home_loan),
                formula=f"min(Rs {inp.home_loan_interest_self_occupied:,}, Rs {r_cfg['home_loan_interest_limit']:,}) = Rs {home_loan:,}",
            )
        )

    d_80c = min(inp.section_80c, int(r_cfg["section_80c_limit"]))
    if d_80c > 0:
        trace.append(
            TraceStep(
                step="Section 80C Deduction",
                clause_ref="Section 80C",
                amount=float(-d_80c),
                formula=f"min(Rs {inp.section_80c:,}, Rs {r_cfg['section_80c_limit']:,}) = Rs {d_80c:,}",
            )
        )

    d_80ccd1b = min(inp.section_80ccd_1b, int(r_cfg["section_80ccd_1b_limit"]))
    if d_80ccd1b > 0:
        trace.append(
            TraceStep(
                step="Section 80CCD(1B) NPS Deduction",
                clause_ref="Section 80CCD(1B)",
                amount=float(-d_80ccd1b),
                formula=f"min(Rs {inp.section_80ccd_1b:,}, Rs {r_cfg['section_80ccd_1b_limit']:,}) = Rs {d_80ccd1b:,}",
            )
        )

    self_limit = (
        int(r_cfg["section_80d_self_senior_limit"])
        if (inp.age >= 60 or inp.self_is_senior)
        else int(r_cfg["section_80d_self_limit"])
    )
    d_80d_self = min(inp.section_80d_self, self_limit)
    if d_80d_self > 0:
        trace.append(
            TraceStep(
                step="Section 80D Health Insurance (Self/Family)",
                clause_ref="Section 80D(2)(a)",
                amount=float(-d_80d_self),
                formula=f"min(Rs {inp.section_80d_self:,}, Rs {self_limit:,}) = Rs {d_80d_self:,}",
            )
        )

    parents_limit = (
        int(r_cfg["section_80d_parents_senior_limit"])
        if inp.parents_are_senior
        else int(r_cfg["section_80d_parents_limit"])
    )
    d_80d_parents = min(inp.section_80d_parents, parents_limit)
    if d_80d_parents > 0:
        trace.append(
            TraceStep(
                step="Section 80D Health Insurance (Parents)",
                clause_ref="Section 80D(2)(b)",
                amount=float(-d_80d_parents),
                formula=f"min(Rs {inp.section_80d_parents:,}, Rs {parents_limit:,}) = Rs {d_80d_parents:,}",
            )
        )

    deductions = DeductionsBreakdown(
        standard_deduction=std_ded,
        hra_exemption=hra_ex,
        home_loan_interest=home_loan,
        section_80c=d_80c,
        section_80ccd_1b=d_80ccd1b,
        section_80d_self=d_80d_self,
        section_80d_parents=d_80d_parents,
    )
    total_deductions = deductions.total
    raw_taxable = max(0, gross - total_deductions)
    taxable = round_nearest_10(raw_taxable)

    trace.append(
        TraceStep(
            step="Rounded Taxable Income",
            clause_ref="Section 288A",
            amount=float(taxable),
            formula=f"round_10(max(0, Rs {gross:,} - Rs {total_deductions:,})) = Rs {taxable:,}",
        )
    )

    # 2. Slabs
    if regime == "old":
        bracket = "super_senior" if inp.age >= 80 else ("senior" if inp.age >= 60 else "general")
        slabs = r_cfg["slabs_by_age"][bracket]
        slab_clause = f"{rules['statute']} — Old Regime ({bracket})"
    else:
        slabs = r_cfg["slabs"]
        slab_clause = f"Section 115BAC(1A) — {rules['statute']}"

    slab_tax = _compute_slab_tax(taxable, slabs, trace, slab_clause)

    # 3. Section 87A Rebate & Marginal Relief
    rebate_cfg = r_cfg["rebate_87a"]
    rebate = 0.0
    rebate_mr = 0.0
    limit = int(rebate_cfg["income_limit"])
    if taxable <= limit:
        rebate = min(slab_tax, float(rebate_cfg["max_rebate"]))
        if rebate > 0:
            trace.append(
                TraceStep(
                    step="Section 87A Rebate",
                    clause_ref=rebate_cfg["clause"],
                    amount=round(-rebate, 2),
                    formula=f"Taxable Rs {taxable:,} <= Rs {limit:,} -> -Rs {rebate:,.2f}",
                )
            )
    elif rebate_cfg.get("marginal_relief", False):
        excess = taxable - limit
        if slab_tax > excess:
            rebate_mr = slab_tax - excess
            trace.append(
                TraceStep(
                    step="Section 87A Marginal Relief",
                    clause_ref=rebate_cfg["clause"],
                    amount=round(-rebate_mr, 2),
                    formula=f"Slab tax Rs {slab_tax:,.2f} > excess Rs {excess:,} -> relief Rs {rebate_mr:,.2f}",
                )
            )

    tax_after_rebate = max(0.0, slab_tax - rebate - rebate_mr)

    # 4. Surcharge & Marginal Relief
    raw_sur, sur_mr, net_sur, sur_rate, sur_thresh = _compute_surcharge(
        taxable, tax_after_rebate, slabs, r_cfg["surcharge_tiers"]
    )
    if raw_sur > 0:
        trace.append(
            TraceStep(
                step=f"Surcharge @ {int(sur_rate * 100)}% (income > Rs {sur_thresh:,})",
                clause_ref=r_cfg["surcharge_clause"],
                amount=round(raw_sur, 2),
                formula=f"Rs {tax_after_rebate:,.2f} * {sur_rate:.2f} = Rs {raw_sur:,.2f}",
            )
        )
    if sur_mr > 0:
        trace.append(
            TraceStep(
                step="Surcharge Marginal Relief",
                clause_ref=f"{r_cfg['surcharge_clause']} — Marginal Relief Proviso",
                amount=round(-sur_mr, 2),
                formula=f"Excess over threshold+delta capped -> relief Rs {sur_mr:,.2f}",
            )
        )

    # 5. Health & Education Cess (4%)
    cess_rate = float(rules["cess_rate"])
    cess = (tax_after_rebate + net_sur) * cess_rate
    if cess > 0:
        trace.append(
            TraceStep(
                step="Health & Education Cess (4%)",
                clause_ref=rules["cess_clause"],
                amount=round(cess, 2),
                formula=f"(Rs {tax_after_rebate:,.2f} + Rs {net_sur:,.2f}) * 4% = Rs {cess:,.2f}",
            )
        )

    raw_total_tax = tax_after_rebate + net_sur + cess
    total_tax = round_nearest_10(raw_total_tax)
    trace.append(
        TraceStep(
            step="Final Tax Payable (Rounded)",
            clause_ref="Section 288B",
            amount=float(total_tax),
            formula=f"round_10(Rs {raw_total_tax:,.2f}) = Rs {total_tax:,}",
        )
    )

    return TaxBreakdown(
        regime=regime,
        gross_salary=gross,
        deductions=deductions,
        total_deductions=total_deductions,
        raw_taxable_income=raw_taxable,
        taxable_income=taxable,
        slab_tax=round(slab_tax, 2),
        rebate_87a=round(rebate, 2),
        rebate_marginal_relief=round(rebate_mr, 2),
        tax_after_rebate=round(tax_after_rebate, 2),
        raw_surcharge=round(raw_sur, 2),
        surcharge_marginal_relief=round(sur_mr, 2),
        surcharge=round(net_sur, 2),
        cess=round(cess, 2),
        raw_total_tax=round(raw_total_tax, 2),
        total_tax=total_tax,
        trace=trace,
    )


def calculate_tax(inp: TaxpayerInput) -> TaxComparisonResult:
    """Compute Old vs New regime tax and recommend the optimal regime."""
    old_res = compute_regime(inp, "old")
    new_res = compute_regime(inp, "new")
    if old_res.total_tax < new_res.total_tax:
        rec = "old"
        savings = new_res.total_tax - old_res.total_tax
        explanation = (
            f"Choose Old Regime (FY {inp.financial_year}): saves Rs {savings:,} "
            f"(Old Rs {old_res.total_tax:,} vs New Rs {new_res.total_tax:,}) "
            f"due to Rs {old_res.total_deductions:,} in deductions."
        )
    elif new_res.total_tax < old_res.total_tax:
        rec = "new"
        savings = old_res.total_tax - new_res.total_tax
        explanation = (
            f"Choose New Regime (FY {inp.financial_year}): saves Rs {savings:,} "
            f"(New Rs {new_res.total_tax:,} vs Old Rs {old_res.total_tax:,}) "
            f"due to lower slab rates / higher standard deduction / Sec 87A rebate."
        )
    else:
        rec = "tie"
        savings = 0
        explanation = (
            f"Both regimes result in identical tax of Rs {old_res.total_tax:,} "
            f"for FY {inp.financial_year}."
        )

    return TaxComparisonResult(
        financial_year=inp.financial_year,
        old_regime=old_res,
        new_regime=new_res,
        recommended_regime=rec,
        savings=savings,
        explanation=explanation,
    )
