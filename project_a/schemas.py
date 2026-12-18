"""Shared Pydantic schemas for Project A (Indian Income-Tax Engine).

All three calculator implementations (hand-coded, LLM-at-query-time, LLM-compiled)
and the plain-language parser share these exact data contracts so benchmarks are
strictly apples-to-apples.
"""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


FinancialYear = Literal["2024-25", "2025-26"]
RegimeName = Literal["old", "new"]


class TaxpayerInput(BaseModel):
    """Structured tax profile for a salaried individual in India."""

    financial_year: FinancialYear = Field(
        default="2024-25",
        description="Financial Year (2024-25 = AY 2025-26, 2025-26 = AY 2026-27).",
    )
    age: int = Field(default=30, ge=18, le=120, description="Taxpayer age in years.")
    gross_salary: int = Field(ge=0, description="Annual gross salary in INR.")

    # HRA inputs (Old Regime only)
    basic_plus_da: int = Field(
        default=0, ge=0, description="Annual Basic salary + Dearness Allowance in INR."
    )
    hra_received: int = Field(
        default=0, ge=0, description="Annual House Rent Allowance received in INR."
    )
    annual_rent_paid: int = Field(
        default=0, ge=0, description="Total annual house rent paid in INR."
    )
    is_metro_city: bool = Field(
        default=False,
        description="True if rented house is in Mumbai, Delhi, Kolkata, or Chennai.",
    )

    # Chapter VI-A & Sec 24(b) deductions (Old Regime only)
    section_80c: int = Field(
        default=0, ge=0, description="Investments under Section 80C (EPF/PPF/ELSS/LIC)."
    )
    section_80ccd_1b: int = Field(
        default=0, ge=0, description="Additional NPS contribution under Sec 80CCD(1B)."
    )
    section_80d_self: int = Field(
        default=0, ge=0, description="Health insurance premium for self/spouse/children."
    )
    self_is_senior: bool = Field(
        default=False,
        description="True if taxpayer or spouse covered under 80D is aged 60+.",
    )
    section_80d_parents: int = Field(
        default=0, ge=0, description="Health insurance premium for parents."
    )
    parents_are_senior: bool = Field(
        default=False, description="True if parents covered under 80D are aged 60+."
    )
    home_loan_interest_self_occupied: int = Field(
        default=0,
        ge=0,
        description="Annual home-loan interest on self-occupied house (Sec 24(b)).",
    )


class TraceStep(BaseModel):
    """Single auditable step linking rupees to an exact statutory provision."""

    step: str = Field(description="Human-readable step name.")
    clause_ref: str = Field(description="Exact Income-tax Act / Finance Act clause.")
    amount: float = Field(description="Rupee amount computed in this step.")
    formula: str = Field(description="Short transparent calculation formula.")


class DeductionsBreakdown(BaseModel):
    """Itemized deductions applied under a regime."""

    standard_deduction: int = 0
    hra_exemption: int = 0
    home_loan_interest: int = 0
    section_80c: int = 0
    section_80ccd_1b: int = 0
    section_80d_self: int = 0
    section_80d_parents: int = 0

    @property
    def total(self) -> int:
        return (
            self.standard_deduction
            + self.hra_exemption
            + self.home_loan_interest
            + self.section_80c
            + self.section_80ccd_1b
            + self.section_80d_self
            + self.section_80d_parents
        )


class TaxBreakdown(BaseModel):
    """Complete rupee-exact breakdown for a single tax regime."""

    regime: RegimeName
    gross_salary: int
    deductions: DeductionsBreakdown
    total_deductions: int
    raw_taxable_income: int
    taxable_income: int = Field(description="Rounded to nearest Rs 10 under Sec 288A.")
    slab_tax: float
    rebate_87a: float
    rebate_marginal_relief: float = 0.0
    tax_after_rebate: float
    raw_surcharge: float = 0.0
    surcharge_marginal_relief: float = 0.0
    surcharge: float = 0.0
    cess: float
    raw_total_tax: float
    total_tax: int = Field(description="Final tax payable rounded to nearest Rs 10 under Sec 288B.")
    trace: list[TraceStep] = Field(default_factory=list)


class TaxComparisonResult(BaseModel):
    """Side-by-side comparison of Old vs New tax regimes."""

    financial_year: FinancialYear
    old_regime: TaxBreakdown
    new_regime: TaxBreakdown
    recommended_regime: Literal["old", "new", "tie"]
    savings: int = Field(ge=0, description="Rupees saved by choosing recommended regime.")
    explanation: str = ""


class ParseResult(BaseModel):
    """Output of the plain-language input parser."""

    status: Literal["complete", "needs_clarification"]
    taxpayer_input: Optional[TaxpayerInput] = None
    missing_fields: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    raw_notes: str = ""
