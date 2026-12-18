from __future__ import annotations

import math
from project_a.schemas import (
    TaxpayerInput,
    TaxBreakdown,
    DeductionsBreakdown,
    TaxComparisonResult,
    TraceStep,
    RegimeName,
)


def round_nearest_10(val: float) -> int:
    """Rounds to the nearest multiple of 10 (Sec 288A & 288B)."""
    return int(round(val / 10.0) * 10)


def calculate_slab_tax(taxable_income: int, regime: RegimeName, age: int) -> float:
    """Calculates income tax based on slab rates for FY 2024-25."""
    tax = 0.0
    if regime == "old":
        if age < 60:
            # Below 60 years
            if taxable_income > 1000000:
                tax += (taxable_income - 1000000) * 0.30 + 500000 * 0.20 + 250000 * 0.05
            elif taxable_income > 500000:
                tax += (taxable_income - 500000) * 0.20 + 250000 * 0.05
            elif taxable_income > 250000:
                tax += (taxable_income - 250000) * 0.05
        elif 60 <= age < 80:
            # Senior Citizen (60 to 79 years)
            if taxable_income > 1000000:
                tax += (taxable_income - 1000000) * 0.30 + 500000 * 0.20 + 200000 * 0.05
            elif taxable_income > 500000:
                tax += (taxable_income - 500000) * 0.20 + 200000 * 0.05
            elif taxable_income > 300000:
                tax += (taxable_income - 300000) * 0.05
        else:
            # Super Senior Citizen (80 years and above)
            if taxable_income > 1000000:
                tax += (taxable_income - 1000000) * 0.30 + 500000 * 0.20
            elif taxable_income > 500000:
                tax += (taxable_income - 500000) * 0.20
    else:
        # New Regime - Sec 115BAC(1A)
        if taxable_income > 1500000:
            tax += (taxable_income - 1500000) * 0.30 + 300000 * 0.20 + 200000 * 0.15 + 300000 * 0.10 + 400000 * 0.05
        elif taxable_income > 1200000:
            tax += (taxable_income - 1200000) * 0.20 + 200000 * 0.15 + 300000 * 0.10 + 400000 * 0.05
        elif taxable_income > 1000000:
            tax += (taxable_income - 1000000) * 0.15 + 300000 * 0.10 + 400000 * 0.05
        elif taxable_income > 700000:
            tax += (taxable_income - 700000) * 0.10 + 400000 * 0.05
        elif taxable_income > 300000:
            tax += (taxable_income - 300000) * 0.05
    return tax


def compute_surcharge_and_marginal_relief(
    taxable_income: int, tax_after_rebate: float, regime: RegimeName
) -> tuple[float, float, float]:
    """Computes raw surcharge, surcharge marginal relief, and net surcharge."""
    # Determine surcharge rate
    if taxable_income <= 5000000:
        rate = 0.0
    elif taxable_income <= 10000000:
        rate = 0.10
    elif taxable_income <= 20000000:
        rate = 0.15
    elif taxable_income <= 50000000:
        rate = 0.25
    else:
        rate = 0.37 if regime == "old" else 0.25

    raw_surcharge = tax_after_rebate * rate

    # Marginal Relief on Surcharge thresholds
    threshold = None
    threshold_tax = 0.0
    if 5000000 < taxable_income <= 10000000:
        threshold = 5000000
    elif 10000000 < taxable_income <= 20000000:
        threshold = 10000000
    elif 20000000 < taxable_income <= 50000000:
        threshold = 20000000
    elif taxable_income > 50000000:
        threshold = 50000000

    surcharge_marginal_relief = 0.0
    if threshold is not None:
        threshold_tax = calculate_slab_tax(threshold, regime, 30)  # age agnostic for thresholds here
        # Note: threshold tax should also have rebate applied if applicable, but thresholds are > 50L where rebate doesn't apply.
        max_allowed_total = threshold_tax + (taxable_income - threshold)
        actual_total = tax_after_rebate + raw_surcharge
        if actual_total > max_allowed_total:
            surcharge_marginal_relief = actual_total - max_allowed_total
            raw_surcharge = max(0.0, raw_surcharge - surcharge_marginal_relief)

    return raw_surcharge, surcharge_marginal_relief, raw_surcharge


def calculate_regime_breakdown(inp: TaxpayerInput, regime: RegimeName) -> TaxBreakdown:
    trace: list[TraceStep] = []

    # 1. Standard Deduction
    if regime == "old":
        std_ded_limit = 50000
        clause_std = "Section 16(ia) - Old Regime"
    else:
        std_ded_limit = 75000
        clause_std = "Section 115BAC(1A) read with Section 16(ia) - New Regime"

    std_deduction = min(inp.gross_salary, std_ded_limit)
    trace.append(
        TraceStep(
            step="Standard Deduction",
            clause_ref=clause_std,
            amount=float(std_deduction),
            formula=f"min(Gross Salary {inp.gross_salary}, {std_ded_limit})",
        )
    )

    # 2. HRA Exemption
    hra_exemption = 0
    if regime == "old":
        if inp.hra_received > 0 and inp.annual_rent_paid > 0 and inp.basic_plus_da > 0:
            actual_hra = inp.hra_received
            rent_minus_10_percent = max(0, inp.annual_rent_paid - int(0.10 * inp.basic_plus_da))
            city_pct = 0.50 if inp.is_metro_city else 0.40
            percent_basic_da = int(city_pct * inp.basic_plus_da)
            hra_exemption = min(actual_hra, rent_minus_10_percent, percent_basic_da)
            trace.append(
                TraceStep(
                    step="HRA Exemption Calculation",
                    clause_ref="Section 10(13A) read with Rule 2A",
                    amount=float(hra_exemption),
                    formula=f"min(Actual HRA: {actual_hra}, Rent - 10% Basic/DA: {rent_minus_10_percent}, {int(city_pct*100)}% Basic/DA: {percent_basic_da})",
                )
            )
        else:
            trace.append(
                TraceStep(
                    step="HRA Exemption Calculation",
                    clause_ref="Section 10(13A) read with Rule 2A",
                    amount=0.0,
                    formula="HRA, rent, or basic+DA is zero; HRA exemption is 0.",
                )
            )
    else:
        trace.append(
            TraceStep(
                step="HRA Exemption Calculation",
                clause_ref="Section 115BAC(1A)",
                amount=0.0,
                formula="HRA exemption is not available under the New Regime.",
            )
        )

    # 3. Home Loan Interest Sec 24(b)
    home_loan_interest = 0
    if regime == "old":
        home_loan_interest = min(200000, inp.home_loan_interest_self_occupied)
        trace.append(
            TraceStep(
                step="Home Loan Interest (Self-Occupied)",
                clause_ref="Section 24(b)",
                amount=float(home_loan_interest),
                formula=f"min(200000, {inp.home_loan_interest_self_occupied})",
            )
        )
    else:
        trace.append(
            TraceStep(
                step="Home Loan Interest (Self-Occupied)",
                clause_ref="Section 115BAC(1A)",
                amount=0.0,
                formula="Home loan interest on self-occupied property is not allowed under the New Regime.",
            )
        )

    # 4. Chapter VI-A Deductions
    sec_80c = 0
    sec_80ccd_1b = 0
    sec_80d_self = 0
    sec_80d_parents = 0

    if regime == "old":
        sec_80c = min(150000, inp.section_80c)
        trace.append(
            TraceStep(
                step="Deduction under Section 80C",
                clause_ref="Section 80C",
                amount=float(sec_80c),
                formula=f"min(150000, {inp.section_80c})",
            )
        )

        sec_80ccd_1b = min(50000, inp.section_80ccd_1b)
        trace.append(
            TraceStep(
                step="Deduction under Section 80CCD(1B)",
                clause_ref="Section 80CCD(1B)",
                amount=float(sec_80ccd_1b),
                formula=f"min(50000, {inp.section_80ccd_1b})",
            )
        )

        limit_80d_self = 50000 if inp.self_is_senior else 25000
        sec_80d_self = min(limit_80d_self, inp.section_80d_self)
        trace.append(
            TraceStep(
                step="Deduction under Section 80D (Self/Family)",
                clause_ref="Section 80D",
                amount=float(sec_80d_self),
                formula=f"min({limit_80d_self}, {inp.section_80d_self})",
            )
        )

        limit_80d_parents = 50000 if inp.parents_are_senior else 25000
        sec_80d_parents = min(limit_80d_parents, inp.section_80d_parents)
        trace.append(
            TraceStep(
                step="Deduction under Section 80D (Parents)",
                clause_ref="Section 80D",
                amount=float(sec_80d_parents),
                formula=f"min({limit_80d_parents}, {inp.section_80d_parents})",
            )
        )
    else:
        trace.append(
            TraceStep(
                step="Chapter VI-A Deductions",
                clause_ref="Section 115BAC(1A)",
                amount=0.0,
                formula="Chapter VI-A deductions are not available under the New Regime.",
            )
        )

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
    trace.append(
        TraceStep(
            step="Raw Taxable Income",
            clause_ref="Section 14 read with Chapter IV-D",
            amount=float(raw_taxable_income),
            formula=f"max(0, Gross Salary {inp.gross_salary} - Total Deductions {total_deductions})",
        )
    )

    taxable_income = round_nearest_10(raw_taxable_income)
    trace.append(
        TraceStep(
            step="Rounded Taxable Income",
            clause_ref="Section 288A",
            amount=float(taxable_income),
            formula=f"Rounded to nearest multiple of 10: {raw_taxable_income}",
        )
    )

    # 5. Slab Tax
    slab_tax = calculate_slab_tax(taxable_income, regime, inp.age)
    trace.append(
        TraceStep(
            step="Income Tax on Slabs",
            clause_ref="First Schedule, Finance (No. 2) Act, 2024" if regime == "old" else "Section 115BAC(1A)",
            amount=slab_tax,
            formula=f"Tax calculated on taxable income {taxable_income} under {regime} regime slabs.",
        )
    )

    # 6. Rebate Section 87A & Marginal Relief
    rebate_87a = 0.0
    rebate_marginal_relief = 0.0
    if regime == "old":
        if taxable_income <= 500000:
            rebate_87a = min(slab_tax, 12500.0)
            trace.append(
                TraceStep(
                    step="Rebate under Section 87A",
                    clause_ref="Section 87A",
                    amount=rebate_87a,
                    formula=f"min(Slab Tax {slab_tax}, 12500)",
                )
            )
    else:
        if taxable_income <= 700000:
            rebate_87a = min(slab_tax, 25000.0)
            trace.append(
                TraceStep(
                    step="Rebate under Section 87A",
                    clause_ref="Section 87A",
                    amount=rebate_87a,
                    formula=f"min(Slab Tax {slab_tax}, 25000)",
                )
            )
        elif taxable_income > 700000 and taxable_income <= 727770:
            # Proviso to Sec 87A marginal relief for New Regime
            excess_income = taxable_income - 700000
            if slab_tax > excess_income:
                rebate_marginal_relief = slab_tax - excess_income
                trace.append(
                    TraceStep(
                        step="Marginal Relief on Rebate under Section 87A",
                        clause_ref="Proviso to Section 87A (New Regime)",
                        amount=rebate_marginal_relief,
                        formula=f"Slab Tax {slab_tax} - (Taxable Income {taxable_income} - 7,00,000)",
                    )
                )

    tax_after_rebate = max(0.0, slab_tax - rebate_87a - rebate_marginal_relief)
    trace.append(
        TraceStep(
            step="Tax After Rebate",
            clause_ref="Section 87A",
            amount=tax_after_rebate,
            formula=f"max(0, Slab Tax {slab_tax} - Rebate {rebate_87a} - Marginal Relief {rebate_marginal_relief})",
        )
    )

    # 7. Surcharge & Marginal Relief
    raw_surcharge, surcharge_marginal_relief, surcharge = compute_surcharge_and_marginal_relief(
        taxable_income, tax_after_rebate, regime
    )
    if surcharge > 0 or raw_surcharge > 0:
        trace.append(
            TraceStep(
                step="Surcharge and Marginal Relief",
                clause_ref="First Schedule, Finance (No. 2) Act, 2024",
                amount=surcharge,
                formula=f"Surcharge computed with marginal relief adjustment.",
            )
        )

    # 8. Health & Education Cess
    cess = (tax_after_rebate + surcharge) * 0.04
    trace.append(
        TraceStep(
            step="Health and Education Cess",
            clause_ref="Finance (No. 2) Act, 2024",
            amount=cess,
            formula=f"4% of (Tax after rebate {tax_after_rebate} + Surcharge {surcharge})",
        )
    )

    raw_total_tax = tax_after_rebate + surcharge + cess
    trace.append(
        TraceStep(
            step="Raw Total Tax Payable",
            clause_ref="Income-tax Act, 1961",
            amount=raw_total_tax,
            formula=f"Tax after rebate {tax_after_rebate} + Surcharge {surcharge} + Cess {cess}",
        )
    )

    total_tax = round_nearest_10(raw_total_tax)
    trace.append(
        TraceStep(
            step="Final Tax Payable (Rounded)",
            clause_ref="Section 288B",
            amount=float(total_tax),
            formula=f"Rounded to nearest multiple of 10: {raw_total_tax}",
        )
    )

    return TaxBreakdown(
        regime=regime,
        gross_salary=inp.gross_salary,
        deductions=deductions,
        total_deductions=total_deductions,
        raw_taxable_income=raw_taxable_income,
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
    old_breakdown = calculate_regime_breakdown(inp, "old")
    new_breakdown = calculate_regime_breakdown(inp, "new")

    old_tax = old_breakdown.total_tax
    new_tax = new_breakdown.total_tax

    if old_tax < new_tax:
        recommended = "old"
        savings = new_tax - old_tax
        explanation = f"Old Regime results in lower tax liability by Rs. {savings} compared to the New Regime."
    elif new_tax < old_tax:
        recommended = "new"
        savings = old_tax - new_tax
        explanation = f"New Regime results in lower tax liability by Rs. {savings} compared to the Old Regime."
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
