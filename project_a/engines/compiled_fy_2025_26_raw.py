from __future__ import annotations

from project_a.schemas import (
    TaxpayerInput,
    TaxBreakdown,
    DeductionsBreakdown,
    TaxComparisonResult,
    TraceStep,
)


def round_nearest_10(val: float) -> int:
    """Rounds a number to the nearest multiple of 10 according to Section 288A/288B."""
    remainder = val % 10
    if remainder >= 5:
        return int(val + (10 - remainder))
    else:
        return int(val - remainder)


def compute_surcharge_and_relief(
    taxable_income: int, tax_after_rebate: float, is_new_regime: bool
) -> tuple[float, float, float]:
    """Computes surcharge and marginal relief based on Finance Act, 2025."""
    if taxable_income <= 50_000_00:
        return 0.0, 0.0, 0.0

    # Determine surcharge rate
    if taxable_income > 5_00_00_00:
        surcharge_rate = 0.25 if is_new_regime else 0.37
    elif taxable_income > 2_00_00_00:
        surcharge_rate = 0.25
    elif taxable_income > 1_00_00_00:
        surcharge_rate = 0.15
    else:  # > 50L and <= 1Cr
        surcharge_rate = 0.10

    raw_surcharge = tax_after_rebate * surcharge_rate

    # Determine threshold and marginal relief
    threshold = None
    threshold_tax = None
    if taxable_income > 5_00_00_00:
        threshold = 5_00_00_00
        threshold_tax = 1_42_50_000 * 0.25 if is_new_regime else 1_42_50_000 * 0.30
        # Wait, let's keep exact thresholds cleanly defined:
        # Thresholds: 50L, 1Cr, 2Cr, 5Cr
    
    # More robust threshold calculation for marginal relief:
    # Thresholds are 50,00,000 (rate 10%), 1,00,00,000 (rate 15%), 2,00,00,000 (rate 25%), 5,00,00,000 (rate 25%/37%)
    thresholds = [
        (50_00_000, 0.10),
        (1_00_00_000, 0.15),
        (2_00_00_000, 0.25),
        (5_00_00_000, 0.25 if is_new_regime else 0.37),
    ]

    applicable_threshold = 50_00_000
    applicable_threshold_rate = 0.10
    for t_val, t_rate in thresholds:
        if taxable_income > t_val:
            applicable_threshold = t_val
            applicable_threshold_rate = t_rate

    # Compute tax at threshold (without rebate, assuming rebate doesn't apply at >50L anyway)
    from_income = applicable_threshold
    # We need a helper to compute slab tax for any income
    # Let's inline slab tax calculation or call a helper.
    def get_slab_tax_for_income(inc: int, new_reg: bool) -> float:
        if new_reg:
            slabs = [
                (4_00_000, 0.0),
                (8_00_000, 0.05),
                (12_00_000, 0.10),
                (16_00_000, 0.15),
                (20_00_000, 0.20),
                (24_00_000, 0.25),
                (float('inf'), 0.30),
            ]
        else:
            slabs = [
                (2_50_000, 0.0),
                (5_00_000, 0.05),
                (10_00_000, 0.20),
                (float('inf'), 0.30),
            ]
        # simplified slab calculator for threshold check
        t = 0.0
        prev = 0
        for limit, rate in slabs:
            if inc <= prev:
                break
            taxable_in_slab = min(inc, limit) - prev
            t += taxable_in_slab * rate
            if inc <= limit:
                break
            prev = limit
        return t

    threshold_tax_val = get_slab_tax_for_income(applicable_threshold, is_new_regime)
    threshold_surcharge = threshold_tax_val * applicable_threshold_rate
    threshold_total = threshold_tax_val + threshold_surcharge

    max_allowed_total = threshold_total + (taxable_income - applicable_threshold)
    actual_total = tax_after_rebate + raw_surcharge

    marginal_relief = 0.0
    surcharge = raw_surcharge
    if actual_total > max_allowed_total:
        marginal_relief = actual_total - max_allowed_total
        surcharge = max(0.0, raw_surcharge - marginal_relief)

    return raw_surcharge, marginal_relief, surcharge


def compute_regime_tax(inp: TaxpayerInput, regime: str) -> TaxBreakdown:
    is_new = (regime == "new")
    trace: list[TraceStep] = []

    # 1. Standard Deduction - Sec 16(ia)
    std_ded_limit = 75_000 if is_new else 50_000
    std_ded = min(inp.gross_salary, std_ded_limit)
    clause_std = "Section 16(ia) read with Sec 115BAC(1A)" if is_new else "Section 16(ia)"
    trace.append(TraceStep(
        step=f"Standard Deduction ({regime.capitalize()} Regime)",
        clause_ref=clause_std,
        amount=float(std_ded),
        formula=f"min(Gross Salary {inp.gross_salary}, {std_ded_limit})"
    ))

    hra_ex = 0
    if not is_new:
        # HRA Exemption - Sec 10(13A) & Rule 2A
        if inp.hra_received > 0 and inp.annual_rent_paid > 0 and inp.basic_plus_da > 0:
            cond_a = inp.hra_received
            cond_b = max(0, inp.annual_rent_paid - int(0.10 * inp.basic_plus_da))
            metro_pct = 0.50 if inp.is_metro_city else 0.40
            cond_c = int(metro_pct * inp.basic_plus_da)
            hra_ex = min(cond_a, cond_b, cond_c)
        trace.append(TraceStep(
            step="HRA Exemption",
            clause_ref="Section 10(13A) read with Rule 2A",
            amount=float(hra_ex),
            formula="min(Actual HRA, Rent - 10% Basic+DA, 40%/50% Basic+DA)"
        ))

    # Home Loan Interest - Sec 24(b)
    hl_interest = 0
    if not is_new:
        hl_interest = min(inp.home_loan_interest_self_occupied, 2_00_000)
        trace.append(TraceStep(
            step="Home Loan Interest (Self-Occupied)",
            clause_ref="Section 24(b)",
            amount=float(hl_interest),
            formula=f"min({inp.home_loan_interest_self_occupied}, 2,00,000)"
        ))

    # Chapter VI-A Deductions
    sec_80c = 0
    sec_80ccd_1b = 0
    sec_80d_self = 0
    sec_80d_parents = 0

    if not is_new:
        sec_80c = min(inp.section_80c, 1_50_000)
        trace.append(TraceStep(
            step="Deduction under Section 80C",
            clause_ref="Section 80C",
            amount=float(sec_80c),
            formula=f"min({inp.section_80c}, 1,50,000)"
        ))

        sec_80ccd_1b = min(inp.section_80ccd_1b, 50_000)
        trace.append(TraceStep(
            step="Deduction under Section 80CCD(1B)",
            clause_ref="Section 80CCD(1B)",
            amount=float(sec_80ccd_1b),
            formula=f"min({inp.section_80ccd_1b}, 50,000)"
        ))

        limit_self = 50_000 if inp.self_is_senior else 25_000
        sec_80d_self = min(inp.section_80d_self, limit_self)
        trace.append(TraceStep(
            step="Deduction under Section 80D (Self/Family)",
            clause_ref="Section 80D",
            amount=float(sec_80d_self),
            formula=f"min({inp.section_80d_self}, {limit_self})"
        ))

        limit_parents = 50_000 if inp.parents_are_senior else 25_000
        sec_80d_parents = min(inp.section_80d_parents, limit_parents)
        trace.append(TraceStep(
            step="Deduction under Section 80D (Parents)",
            clause_ref="Section 80D",
            amount=float(sec_80d_parents),
            formula=f"min({inp.section_80d_parents}, {limit_parents})"
        ))

    deductions_breakdown = DeductionsBreakdown(
        standard_deduction=std_ded,
        hra_exemption=hra_ex,
        home_loan_interest=hl_interest,
        section_80c=sec_80c,
        section_80ccd_1b=sec_80ccd_1b,
        section_80d_self=sec_80d_self,
        section_80d_parents=sec_80d_parents,
    )

    total_deductions = deductions_breakdown.total
    raw_taxable = max(0, inp.gross_salary - total_deductions)
    taxable_income = round_nearest_10(raw_taxable)

    trace.append(TraceStep(
        step="Total Taxable Income (Rounded under Sec 288A)",
        clause_ref="Section 288A",
        amount=float(taxable_income),
        formula=f"round_10(max(0, Gross Salary {inp.gross_salary} - Total Deductions {total_deductions}))"
    ))

    # Slab Tax Calculation
    slab_tax = 0.0
    if is_new:
        slabs = [
            (4_00_000, 0.0),
            (8_00_000, 0.05),
            (12_00_000, 0.10),
            (16_00_000, 0.15),
            (20_00_000, 0.20),
            (24_00_000, 0.25),
            (float('inf'), 0.30),
        ]
        prev = 0
        for limit, rate in slabs:
            if taxable_income <= prev:
                break
            amt = min(taxable_income, limit) - prev
            slab_tax += amt * rate
            if taxable_income <= limit:
                break
            prev = limit
        trace.append(TraceStep(
            step="Income Tax on Slabs (New Regime)",
            clause_ref="Section 115BAC(1A)",
            amount=slab_tax,
            formula="Applied Finance Act 2025 New Regime slabs"
        ))
    else:
        if inp.age >= 80:
            slabs = [(5_00_000, 0.0), (10_00_000, 0.20), (float('inf'), 0.30)]
            clause_age = "Old Regime - Super Senior Citizen (80+)"
        elif inp.age >= 60:
            slabs = [(3_00_000, 0.0), (5_00_000, 0.05), (10_00_000, 0.20), (float('inf'), 0.30)]
            clause_age = "Old Regime - Senior Citizen (60-79)"
        else:
            slabs = [(2_50_000, 0.0), (5_00_000, 0.05), (10_00_000, 0.20), (float('inf'), 0.30)]
            clause_age = "Old Regime - Below 60 years"

        prev = 0
        for limit, rate in slabs:
            if taxable_income <= prev:
                break
            amt = min(taxable_income, limit) - prev
            slab_tax += amt * rate
            if taxable_income <= limit:
                break
            prev = limit
        trace.append(TraceStep(
            step="Income Tax on Slabs (Old Regime)",
            clause_ref=f"First Schedule, Finance Act, 2025 ({clause_age})",
            amount=slab_tax,
            formula="Applied age-specific old regime slabs"
        ))

    # Rebate under Section 87A
    rebate_87a = 0.0
    rebate_marginal_relief = 0.0
    tax_after_rebate = slab_tax

    if is_new:
        if taxable_income <= 12_00_000:
            rebate_87a = min(slab_tax, 60_000)
            trace.append(TraceStep(
                step="Rebate under Section 87A (New Regime)",
                clause_ref="Section 87A",
                amount=rebate_87a,
                formula=f"min(Slab Tax {slab_tax}, 60,000) for income <= 12,00,000"
            ))
        else:
            # Marginal relief on rebate (Proviso to Sec 87A for New Regime)
            excess_income = taxable_income - 12_00_000
            if slab_tax > excess_income:
                rebate_marginal_relief = slab_tax - excess_income
                trace.append(TraceStep(
                    step="Rebate Marginal Relief (New Regime Sec 87A Proviso)",
                    clause_ref="Proviso to Section 87A",
                    amount=rebate_marginal_relief,
                    formula=f"Slab Tax {slab_tax} - (Taxable Income - 12,00,000)"
                ))
        tax_after_rebate = max(0.0, slab_tax - rebate_87a - rebate_marginal_relief)
    else:
        if taxable_income <= 5_00_000:
            rebate_87a = min(slab_tax, 12_500)
            tax_after_rebate = max(0.0, slab_tax - rebate_87a)
            trace.append(TraceStep(
                step="Rebate under Section 87A (Old Regime)",
                clause_ref="Section 87A",
                amount=rebate_87a,
                formula=f"min(Slab Tax {slab_tax}, 12,500) for income <= 5,00,000"
            ))

    # Surcharge & Surcharge Marginal Relief
    raw_surcharge, surcharge_marginal_relief, surcharge = compute_surcharge_and_relief(
        taxable_income, tax_after_rebate, is_new
    )
    if surcharge > 0:
        trace.append(TraceStep(
            step="Surcharge and Marginal Relief",
            clause_ref="First Schedule, Finance Act, 2025 / Section 115BAC",
            amount=surcharge,
            formula=f"Raw Surcharge {raw_surcharge} minus Marginal Relief {surcharge_marginal_relief}"
        ))

    # Health and Education Cess (4%)
    cess = (tax_after_rebate + surcharge) * 0.04
    trace.append(TraceStep(
        step="Health and Education Cess",
        clause_ref="Finance Act, 2025",
        amount=cess,
        formula=f"4% of (Tax after rebate {tax_after_rebate} + Surcharge {surcharge})"
    ))

    raw_total_tax = tax_after_rebate + surcharge + cess
    total_tax = round_nearest_10(raw_total_tax)
    trace.append(TraceStep(
        step="Final Tax Payable (Rounded under Sec 288B)",
        clause_ref="Section 288B",
        amount=float(total_tax),
        formula=f"round_10(Tax after rebate {tax_after_rebate} + Surcharge {surcharge} + Cess {cess})"
    ))

    return TaxBreakdown(
        regime=regime,
        gross_salary=inp.gross_salary,
        deductions=deductions_breakdown,
        total_deductions=total_deductions,
        raw_taxable_income=raw_taxable,
        taxable_income=taxable_income,
        slab_tax=slab_tax,
        rebate_87a=rebate_87a,
        rebate_marginal_relief=rebate_marginal_relief,
        tax_after_rebate=tax_after_rebate,
        raw_surcharge=raw_surcharge,
        surcharge_marginal_relief=surcharge_marginal_relief,
        surcharge=surcharge,
        cess=cess,
        raw_total_tax=raw_total_tax,
        total_tax=total_tax,
        trace=trace,
    )


def calculate_tax(inp: TaxpayerInput) -> TaxComparisonResult:
    old_breakdown = compute_regime_tax(inp, "old")
    new_breakdown = compute_regime_tax(inp, "new")

    old_tax = old_breakdown.total_tax
    new_tax = new_breakdown.total_tax

    if old_tax < new_tax:
        recommended = "old"
        savings = new_tax - old_tax
        explanation = f"Old Regime results in lower tax liability by ₹{savings} compared to the New Regime."
    elif new_tax < old_tax:
        recommended = "new"
        savings = old_tax - new_tax
        explanation = f"New Regime results in lower tax liability by ₹{savings} compared to the Old Regime."
    else:
        recommended = "tie"
        savings = 0
        explanation = "Both Old and New Regimes result in the exact same tax liability."

    return TaxComparisonResult(
        financial_year=inp.financial_year,
        old_regime=old_breakdown,
        new_regime=new_breakdown,
        recommended_regime=recommended,
        savings=savings,
        explanation=explanation,
    )
