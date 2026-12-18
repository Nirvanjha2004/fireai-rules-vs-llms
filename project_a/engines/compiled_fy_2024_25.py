"""Human-reviewed LLM-compiled rules for FY 2024-25 (AY 2025-26).

Derived from `compiled_fy_2024_25_raw.py` (generated once by Gemini 3.5 Flash-Lite).
Human review against the 220-case test suite caught 3 silent bugs (raw scored 180/220):
  1. Sec 288A/288B rounding: Gemini used Python banker's rounding `round(val/10)*10`
     instead of statutory half-up (`>=5` rounds up, paise ignored).
  2. Surcharge marginal relief: Gemini omitted the prior tier's surcharge at Rs 1Cr/2Cr/5Cr
     thresholds, hardcoded age=30, and treated New Regime Rs 5Cr as a new tier despite the 25% cap.
  3. Section 80D self limit: Gemini checked only `self_is_senior` instead of `age >= 60 or self_is_senior`.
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
    """Calculates income tax based on slab rates for FY 2024-25."""
    tax = 0.0
    if regime == "old":
        if age < 60:
            if taxable_income > 1000000:
                tax += (taxable_income - 1000000) * 0.30 + 500000 * 0.20 + 250000 * 0.05
            elif taxable_income > 500000:
                tax += (taxable_income - 500000) * 0.20 + 250000 * 0.05
            elif taxable_income > 250000:
                tax += (taxable_income - 250000) * 0.05
        elif 60 <= age < 80:
            if taxable_income > 1000000:
                tax += (taxable_income - 1000000) * 0.30 + 500000 * 0.20 + 200000 * 0.05
            elif taxable_income > 500000:
                tax += (taxable_income - 500000) * 0.20 + 200000 * 0.05
            elif taxable_income > 300000:
                tax += (taxable_income - 300000) * 0.05
        else:
            if taxable_income > 1000000:
                tax += (taxable_income - 1000000) * 0.30 + 500000 * 0.20
            elif taxable_income > 500000:
                tax += (taxable_income - 500000) * 0.20
    else:
        if taxable_income > 1500000:
            tax += (
                (taxable_income - 1500000) * 0.30
                + 300000 * 0.20
                + 200000 * 0.15
                + 300000 * 0.10
                + 400000 * 0.05
            )
        elif taxable_income > 1200000:
            tax += (
                (taxable_income - 1200000) * 0.20
                + 200000 * 0.15
                + 300000 * 0.10
                + 400000 * 0.05
            )
        elif taxable_income > 1000000:
            tax += (taxable_income - 1000000) * 0.15 + 300000 * 0.10 + 400000 * 0.05
        elif taxable_income > 700000:
            tax += (taxable_income - 700000) * 0.10 + 400000 * 0.05
        elif taxable_income > 300000:
            tax += (taxable_income - 300000) * 0.05
    return tax


def compute_surcharge_and_marginal_relief(
    taxable_income: int, tax_after_rebate: float, regime: RegimeName, age: int
) -> tuple[float, float, float]:
    """Computes raw surcharge, surcharge marginal relief, and net surcharge."""
    tiers = (
        [(5000000, 0.10), (10000000, 0.15), (20000000, 0.25), (50000000, 0.37)]
        if regime == "old"
        else [(5000000, 0.10), (10000000, 0.15), (20000000, 0.25)]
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
    surcharge_marginal_relief = 0.0
    net_surcharge = raw_surcharge

    if threshold is not None:
        threshold_tax = calculate_slab_tax(threshold, regime, age)
        threshold_total = threshold_tax * (1.0 + prev_rate)
        max_allowed_total = threshold_total + (taxable_income - threshold)
        actual_total = tax_after_rebate + raw_surcharge
        if actual_total > max_allowed_total:
            surcharge_marginal_relief = actual_total - max_allowed_total
            net_surcharge = max(0.0, raw_surcharge - surcharge_marginal_relief)

    return raw_surcharge, surcharge_marginal_relief, net_surcharge


def calculate_regime_breakdown(inp: TaxpayerInput, regime: RegimeName) -> TaxBreakdown:
    trace: list[TraceStep] = []

    std_ded_limit = 50000 if regime == "old" else 75000
    clause_std = (
        "Section 16(ia) - Old Regime"
        if regime == "old"
        else "Section 115BAC(1A) read with Section 16(ia) - New Regime"
    )
    std_deduction = min(inp.gross_salary, std_ded_limit)
    trace.append(
        TraceStep(
            step="Standard Deduction",
            clause_ref=clause_std,
            amount=float(std_deduction),
            formula=f"min(Gross Salary {inp.gross_salary}, {std_ded_limit})",
        )
    )

    hra_exemption = 0
    if regime == "old" and inp.hra_received > 0 and inp.annual_rent_paid > 0 and inp.basic_plus_da > 0:
        rent_minus_10 = max(0.0, inp.annual_rent_paid - 0.10 * inp.basic_plus_da)
        city_pct = 0.50 if inp.is_metro_city else 0.40
        hra_exemption = int(min(float(inp.hra_received), rent_minus_10, city_pct * inp.basic_plus_da))
        trace.append(
            TraceStep(
                step="HRA Exemption Calculation",
                clause_ref="Section 10(13A) read with Rule 2A",
                amount=float(hra_exemption),
                formula=f"min({inp.hra_received}, {rent_minus_10:.0f}, {city_pct * inp.basic_plus_da:.0f})",
            )
        )

    home_loan_interest = min(200000, inp.home_loan_interest_self_occupied) if regime == "old" else 0
    if home_loan_interest > 0:
        trace.append(
            TraceStep(
                step="Home Loan Interest (Self-Occupied)",
                clause_ref="Section 24(b)",
                amount=float(home_loan_interest),
                formula=f"min(200000, {inp.home_loan_interest_self_occupied})",
            )
        )

    sec_80c = min(150000, inp.section_80c) if regime == "old" else 0
    sec_80ccd_1b = min(50000, inp.section_80ccd_1b) if regime == "old" else 0
    limit_80d_self = 50000 if (inp.age >= 60 or inp.self_is_senior) else 25000
    sec_80d_self = min(limit_80d_self, inp.section_80d_self) if regime == "old" else 0
    limit_80d_parents = 50000 if inp.parents_are_senior else 25000
    sec_80d_parents = min(limit_80d_parents, inp.section_80d_parents) if regime == "old" else 0

    for label, clause, val in [
        ("Section 80C", "Section 80C", sec_80c),
        ("Section 80CCD(1B)", "Section 80CCD(1B)", sec_80ccd_1b),
        ("Section 80D (Self)", "Section 80D", sec_80d_self),
        ("Section 80D (Parents)", "Section 80D", sec_80d_parents),
    ]:
        if val > 0:
            trace.append(TraceStep(step=label, clause_ref=clause, amount=float(val), formula=f"Rs {val:,}"))

    deductions = DeductionsBreakdown(
        standard_deduction=std_deduction,
        hra_exemption=hra_exemption,
        home_loan_interest=home_loan_interest,
        section_80c=sec_80c,
        section_80ccd_1b=sec_80ccd_1b,
        section_80d_self=sec_80d_self,
        section_80d_parents=sec_80d_parents,
    )
    total_deductions = deductions.total
    raw_taxable_income = max(0, inp.gross_salary - total_deductions)
    taxable_income = round_nearest_10(raw_taxable_income)
    trace.append(
        TraceStep(
            step="Rounded Taxable Income",
            clause_ref="Section 288A",
            amount=float(taxable_income),
            formula=f"round_10({raw_taxable_income}) = {taxable_income}",
        )
    )

    slab_tax = calculate_slab_tax(taxable_income, regime, inp.age)
    trace.append(
        TraceStep(
            step="Income Tax on Slabs",
            clause_ref="First Schedule, Finance (No. 2) Act, 2024" if regime == "old" else "Section 115BAC(1A)",
            amount=slab_tax,
            formula=f"Slab tax on Rs {taxable_income:,} = Rs {slab_tax:,.2f}",
        )
    )

    rebate_87a = 0.0
    rebate_marginal_relief = 0.0
    if regime == "old":
        if taxable_income <= 500000:
            rebate_87a = min(slab_tax, 12500.0)
    else:
        if taxable_income <= 700000:
            rebate_87a = min(slab_tax, 25000.0)
        else:
            excess_income = taxable_income - 700000
            if slab_tax > excess_income:
                rebate_marginal_relief = slab_tax - excess_income

    if rebate_87a > 0:
        trace.append(TraceStep(step="Section 87A Rebate", clause_ref="Section 87A", amount=-rebate_87a, formula=f"-Rs {rebate_87a:,.2f}"))
    if rebate_marginal_relief > 0:
        trace.append(
            TraceStep(
                step="Section 87A Marginal Relief",
                clause_ref="Proviso to Section 87A (New Regime)",
                amount=-rebate_marginal_relief,
                formula=f"-Rs {rebate_marginal_relief:,.2f}",
            )
        )

    tax_after_rebate = max(0.0, slab_tax - rebate_87a - rebate_marginal_relief)
    raw_surcharge, surcharge_marginal_relief, surcharge = compute_surcharge_and_marginal_relief(
        taxable_income, tax_after_rebate, regime, inp.age
    )
    if surcharge > 0:
        trace.append(
            TraceStep(
                step="Net Surcharge",
                clause_ref="First Schedule, Finance (No. 2) Act, 2024",
                amount=surcharge,
                formula=f"Raw {raw_surcharge:,.2f} - MR {surcharge_marginal_relief:,.2f} = {surcharge:,.2f}",
            )
        )

    cess = (tax_after_rebate + surcharge) * 0.04
    raw_total_tax = tax_after_rebate + surcharge + cess
    total_tax = round_nearest_10(raw_total_tax)
    trace.append(
        TraceStep(
            step="Health & Education Cess (4%)",
            clause_ref="Finance (No. 2) Act, 2024",
            amount=cess,
            formula=f"4% of {tax_after_rebate + surcharge:,.2f}",
        )
    )
    trace.append(
        TraceStep(
            step="Final Tax Payable (Rounded)",
            clause_ref="Section 288B",
            amount=float(total_tax),
            formula=f"round_10({raw_total_tax:,.2f}) = {total_tax}",
        )
    )

    return TaxBreakdown(
        regime=regime,
        gross_salary=inp.gross_salary,
        deductions=deductions,
        total_deductions=total_deductions,
        raw_taxable_income=raw_taxable_income,
        taxable_income=taxable_income,
        slab_tax=round(slab_tax, 2),
        rebate_87a=round(rebate_87a, 2),
        rebate_marginal_relief=round(rebate_marginal_relief, 2),
        tax_after_rebate=round(tax_after_rebate, 2),
        raw_surcharge=round(raw_surcharge, 2),
        surcharge_marginal_relief=round(surcharge_marginal_relief, 2),
        surcharge=round(surcharge, 2),
        cess=round(cess, 2),
        raw_total_tax=round(raw_total_tax, 2),
        total_tax=total_tax,
        trace=trace,
    )


def calculate_tax(inp: TaxpayerInput) -> TaxComparisonResult:
    old_breakdown = calculate_regime_breakdown(inp, "old")
    new_breakdown = calculate_regime_breakdown(inp, "new")
    old_tax, new_tax = old_breakdown.total_tax, new_breakdown.total_tax
    if old_tax < new_tax:
        recommended, savings = "old", new_tax - old_tax
        explanation = f"Old Regime saves Rs {savings:,} over New Regime."
    elif new_tax < old_tax:
        recommended, savings = "new", old_tax - new_tax
        explanation = f"New Regime saves Rs {savings:,} over Old Regime."
    else:
        recommended, savings = "tie", 0
        explanation = f"Both regimes have equal tax liability of Rs {old_tax:,}."

    return TaxComparisonResult(
        financial_year=inp.financial_year,
        old_regime=old_breakdown,
        new_regime=new_breakdown,
        recommended_regime=recommended,
        savings=savings,
        explanation=explanation,
    )
