"""Human-reviewed LLM-compiled rules for FY 2025-26 (AY 2026-27 — Finance Act, 2025).

Derived from `compiled_fy_2025_26_raw.py` (generated once by Gemini 3.5 Flash-Lite).
Raw module scores 64/80 on the FY 2025-26 suite; 3 silent bugs (the original 60-case suite exposed
only the first two, as 6/60 failures):
  1. Dropped-zero typo in Indian underscore literals: Gemini wrote `5_00_00_00` (50L) instead of
     `5_00_00_000` (5Cr), causing every taxpayer > Rs 50L to be hit with the 37%/25% top surcharge!
  2. Surcharge marginal relief applied the *new* tier's surcharge rate at the threshold instead of
     the *previous* tier's rate, silently eliminating marginal relief on all 10 surcharge cases.
  3. The Sec 80D self cap checked only `self_is_senior`, ignoring `age >= 60`, so every 60+ taxpayer
     claiming 80D was over-taxed (6 cases). Not caught until cases with age >= 60 were added.
"""

from __future__ import annotations

from project_a.schemas import (
    DeductionsBreakdown,
    RegimeName,
    TaxBreakdown,
    TaxComparisonResult,
    TaxpayerInput,
    TraceStep,
)


def round_nearest_10(val: float) -> int:
    """Statutory Sec 288A & 288B rounding: ignore paise, >=5 rounds up, <5 rounds down."""
    whole = int(val)
    rem = whole % 10
    return whole + (10 - rem) if rem >= 5 else whole - rem


def calculate_slab_tax(taxable_income: int, regime: RegimeName, age: int) -> float:
    """Calculates slab tax for FY 2025-26 (Finance Act, 2025)."""
    if regime == "old":
        if age >= 80:
            slabs = [(500_000, 0.0), (1_000_000, 0.20), (None, 0.30)]
        elif age >= 60:
            slabs = [(300_000, 0.0), (500_000, 0.05), (1_000_000, 0.20), (None, 0.30)]
        else:
            slabs = [(250_000, 0.0), (500_000, 0.05), (1_000_000, 0.20), (None, 0.30)]
    else:
        # Revised Finance Act, 2025 slabs under Sec 115BAC(1A)
        slabs = [
            (400_000, 0.0),
            (800_000, 0.05),
            (1_200_000, 0.10),
            (1_600_000, 0.15),
            (2_000_000, 0.20),
            (2_400_000, 0.25),
            (None, 0.30),
        ]

    tax = 0.0
    prev = 0
    for upper, rate in slabs:
        if taxable_income <= prev:
            break
        span = (min(taxable_income, upper) - prev) if upper is not None else (taxable_income - prev)
        tax += span * rate
        if upper is not None:
            prev = upper
    return tax


def compute_surcharge_and_relief(
    taxable_income: int, tax_after_rebate: float, regime: RegimeName, age: int
) -> tuple[float, float, float]:
    """Computes raw surcharge, surcharge marginal relief, and net surcharge."""
    tiers = (
        [(5_000_000, 0.10), (10_000_000, 0.15), (20_000_000, 0.25), (50_000_000, 0.37)]
        if regime == "old"
        else [(5_000_000, 0.10), (10_000_000, 0.15), (20_000_000, 0.25)]
    )
    rate = 0.0
    threshold = None
    prev_rate = 0.0
    for thresh, tier_rate in tiers:
        if taxable_income > thresh:
            prev_rate = rate
            rate = tier_rate
            threshold = thresh

    if rate == 0.0 or tax_after_rebate <= 0.0:
        return 0.0, 0.0, 0.0

    raw_surcharge = tax_after_rebate * rate
    marginal_relief = 0.0
    net_surcharge = raw_surcharge

    if threshold is not None:
        threshold_tax = calculate_slab_tax(threshold, regime, age)
        threshold_total = threshold_tax * (1.0 + prev_rate)
        max_allowed = threshold_total + (taxable_income - threshold)
        actual_total = tax_after_rebate + raw_surcharge
        if actual_total > max_allowed:
            marginal_relief = actual_total - max_allowed
            net_surcharge = max(0.0, raw_surcharge - marginal_relief)

    return raw_surcharge, marginal_relief, net_surcharge


def compute_regime_tax(inp: TaxpayerInput, regime: RegimeName) -> TaxBreakdown:
    is_new = regime == "new"
    trace: list[TraceStep] = []

    std_ded = min(inp.gross_salary, 75_000 if is_new else 50_000)
    trace.append(
        TraceStep(
            step="Standard Deduction",
            clause_ref="Section 16(ia) read with Sec 115BAC(1A)" if is_new else "Section 16(ia)",
            amount=float(std_ded),
            formula=f"Rs {std_ded:,}",
        )
    )

    hra_ex = 0
    if not is_new and inp.hra_received > 0 and inp.annual_rent_paid > 0 and inp.basic_plus_da > 0:
        pct = 0.50 if inp.is_metro_city else 0.40
        hra_ex = int(
            min(
                float(inp.hra_received),
                max(0.0, inp.annual_rent_paid - 0.10 * inp.basic_plus_da),
                pct * inp.basic_plus_da,
            )
        )
        if hra_ex > 0:
            trace.append(
                TraceStep(
                    step="HRA Exemption",
                    clause_ref="Section 10(13A) read with Rule 2A",
                    amount=float(hra_ex),
                    formula=f"Rs {hra_ex:,}",
                )
            )

    home_loan = 0 if is_new else min(200_000, inp.home_loan_interest_self_occupied)
    sec_80c = 0 if is_new else min(150_000, inp.section_80c)
    sec_80ccd_1b = 0 if is_new else min(50_000, inp.section_80ccd_1b)
    self_cap = 50_000 if (inp.age >= 60 or inp.self_is_senior) else 25_000
    sec_80d_self = 0 if is_new else min(self_cap, inp.section_80d_self)
    parents_cap = 50_000 if inp.parents_are_senior else 25_000
    sec_80d_parents = 0 if is_new else min(parents_cap, inp.section_80d_parents)

    for label, clause, val in [
        ("Home Loan Interest", "Section 24(b)", home_loan),
        ("Section 80C", "Section 80C", sec_80c),
        ("Section 80CCD(1B)", "Section 80CCD(1B)", sec_80ccd_1b),
        ("Section 80D (Self)", "Section 80D", sec_80d_self),
        ("Section 80D (Parents)", "Section 80D", sec_80d_parents),
    ]:
        if val > 0:
            trace.append(TraceStep(step=label, clause_ref=clause, amount=float(val), formula=f"Rs {val:,}"))

    deductions = DeductionsBreakdown(
        standard_deduction=std_ded,
        hra_exemption=hra_ex,
        home_loan_interest=home_loan,
        section_80c=sec_80c,
        section_80ccd_1b=sec_80ccd_1b,
        section_80d_self=sec_80d_self,
        section_80d_parents=sec_80d_parents,
    )
    total_ded = deductions.total
    raw_taxable = max(0, inp.gross_salary - total_ded)
    taxable = round_nearest_10(raw_taxable)
    trace.append(
        TraceStep(
            step="Rounded Taxable Income",
            clause_ref="Section 288A",
            amount=float(taxable),
            formula=f"round_10({raw_taxable}) = {taxable}",
        )
    )

    slab_tax = calculate_slab_tax(taxable, regime, inp.age)
    trace.append(
        TraceStep(
            step="Slab Tax",
            clause_ref="Section 115BAC(1A) — Finance Act, 2025" if is_new else "First Schedule, Finance Act, 2025",
            amount=slab_tax,
            formula=f"Slab tax on Rs {taxable:,} = Rs {slab_tax:,.2f}",
        )
    )

    rebate_87a = 0.0
    rebate_mr = 0.0
    if not is_new:
        if taxable <= 500_000:
            rebate_87a = min(slab_tax, 12_500.0)
    else:
        if taxable <= 1_200_000:
            rebate_87a = min(slab_tax, 60_000.0)
        else:
            excess = taxable - 1_200_000
            if slab_tax > excess:
                rebate_mr = slab_tax - excess

    if rebate_87a > 0:
        trace.append(TraceStep(step="Section 87A Rebate", clause_ref="Section 87A (Finance Act, 2025)", amount=-rebate_87a, formula=f"-Rs {rebate_87a:,.2f}"))
    if rebate_mr > 0:
        trace.append(TraceStep(step="Section 87A Marginal Relief", clause_ref="Proviso to Section 87A (Finance Act, 2025)", amount=-rebate_mr, formula=f"-Rs {rebate_mr:,.2f}"))

    tax_after_rebate = max(0.0, slab_tax - rebate_87a - rebate_mr)
    raw_sur, sur_mr, net_sur = compute_surcharge_and_relief(taxable, tax_after_rebate, regime, inp.age)
    if net_sur > 0:
        trace.append(
            TraceStep(
                step="Net Surcharge",
                clause_ref="First Schedule, Finance Act, 2025",
                amount=net_sur,
                formula=f"Raw {raw_sur:,.2f} - MR {sur_mr:,.2f} = {net_sur:,.2f}",
            )
        )

    cess = (tax_after_rebate + net_sur) * 0.04
    raw_total = tax_after_rebate + net_sur + cess
    total_tax = round_nearest_10(raw_total)
    trace.append(TraceStep(step="Health & Education Cess (4%)", clause_ref="Finance Act, 2025", amount=cess, formula=f"4% of {tax_after_rebate + net_sur:,.2f}"))
    trace.append(TraceStep(step="Final Tax Payable", clause_ref="Section 288B", amount=float(total_tax), formula=f"round_10({raw_total:,.2f}) = {total_tax}"))

    return TaxBreakdown(
        regime=regime,
        gross_salary=inp.gross_salary,
        deductions=deductions,
        total_deductions=total_ded,
        raw_taxable_income=raw_taxable,
        taxable_income=taxable,
        slab_tax=round(slab_tax, 2),
        rebate_87a=round(rebate_87a, 2),
        rebate_marginal_relief=round(rebate_mr, 2),
        tax_after_rebate=round(tax_after_rebate, 2),
        raw_surcharge=round(raw_sur, 2),
        surcharge_marginal_relief=round(sur_mr, 2),
        surcharge=round(net_sur, 2),
        cess=round(cess, 2),
        raw_total_tax=round(raw_total, 2),
        total_tax=total_tax,
        trace=trace,
    )


def calculate_tax(inp: TaxpayerInput) -> TaxComparisonResult:
    old_b = compute_regime_tax(inp, "old")
    new_b = compute_regime_tax(inp, "new")
    if old_b.total_tax < new_b.total_tax:
        rec, sav = "old", new_b.total_tax - old_b.total_tax
        exp = f"Old Regime saves Rs {sav:,} over New Regime."
    elif new_b.total_tax < old_b.total_tax:
        rec, sav = "new", old_b.total_tax - new_b.total_tax
        exp = f"New Regime saves Rs {sav:,} over Old Regime."
    else:
        rec, sav = "tie", 0
        exp = f"Both regimes result in identical tax of Rs {old_b.total_tax:,}."
    return TaxComparisonResult(
        financial_year=inp.financial_year,
        old_regime=old_b,
        new_regime=new_b,
        recommended_regime=rec,
        savings=sav,
        explanation=exp,
    )
