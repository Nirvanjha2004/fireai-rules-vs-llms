"""Plain-language input parser for Project A (Hybrid: LLM Extraction + Deterministic Validator).

Turns free-text English or Hinglish user descriptions into a validated TaxpayerInput,
OR returns targeted clarifying questions whenever required fields are missing,
ambiguous, or contradictory. Never silently guesses.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Literal, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from project_a.engines.llm_query import (
    DEFAULT_MODEL,
    INPUT_COST_PER_1M_USD,
    OUTPUT_COST_PER_1M_USD,
    is_transient_error,
)
from project_a.schemas import ParseResult, TaxpayerInput

load_dotenv()

METRO_CITIES = {"mumbai", "delhi", "new delhi", "kolkata", "chennai"}


class ExtractedProfile(BaseModel):
    """Intermediate nullable extraction schema returned by Gemini."""

    financial_year: Optional[Literal["2024-25", "2025-26"]] = None
    multiple_fy_mentioned: bool = False
    age: Optional[int] = None
    gross_salary: Optional[int] = None
    mentioned_in_hand_salary: bool = False
    mentioned_negative_salary: bool = False

    basic_plus_da: Optional[int] = None
    hra_received: Optional[int] = None
    annual_rent_paid: Optional[int] = None
    is_metro_city: Optional[bool] = None
    city_mentioned: Optional[str] = None
    mentioned_rent_or_hra: bool = False
    mentioned_own_house_zero_rent: bool = False
    mentioned_conflicting_cities: bool = False

    section_80c: Optional[int] = None
    section_80ccd_1b: Optional[int] = None
    section_80d_self: Optional[int] = None
    self_is_senior: Optional[bool] = None
    section_80d_parents: Optional[int] = None
    parents_are_senior: Optional[bool] = None
    parents_age_mentioned: Optional[int] = None
    home_loan_interest_self_occupied: Optional[int] = None
    mentioned_home_loan_emi_only: bool = False
    mentioned_no_home_loan: bool = False
    mentioned_unspecified_deduction_amounts: bool = False
    mentioned_zero_deductions: bool = False
    claimed_below_60: bool = False

    llm_missing_fields: list[str] = Field(default_factory=list)
    llm_contradictions: list[str] = Field(default_factory=list)
    llm_clarifying_questions: list[str] = Field(default_factory=list)


@dataclass
class ParseMetrics:
    latency_ms: float
    prompt_tokens: int
    output_tokens: int
    cost_usd: float
    error: str | None = None


def _validate_and_finalize(ext: ExtractedProfile) -> ParseResult:
    """Deterministic post-validation layer to guarantee zero silent guessing."""
    missing: list[str] = list(ext.llm_missing_fields)
    contradictions: list[str] = list(ext.llm_contradictions)
    questions: list[str] = list(ext.llm_clarifying_questions)

    def add_missing(key: str, q: str) -> None:
        if key not in missing:
            missing.append(key)
        if q not in questions:
            questions.append(q)

    def add_contradiction(key: str, q: str) -> None:
        if key not in contradictions:
            contradictions.append(key)
        if q not in questions:
            questions.append(q)

    # 1. Core required fields
    if ext.mentioned_in_hand_salary and ext.gross_salary is None:
        add_missing(
            "gross_salary",
            "You shared your in-hand salary; please provide your annual gross salary (before tax and PF).",
        )
    elif ext.mentioned_negative_salary or (ext.gross_salary is not None and ext.gross_salary < 0):
        add_contradiction(
            "negative_gross_salary",
            "Gross salary cannot be negative. Could you confirm your annual gross salary in INR?",
        )
    elif ext.gross_salary is None:
        add_missing("gross_salary", "What is your annual gross salary in INR?")

    if ext.multiple_fy_mentioned:
        add_contradiction(
            "ambiguous_financial_year",
            "You mentioned multiple financial years. Should we calculate for FY 2024-25 or FY 2025-26?",
        )
    elif ext.financial_year is None:
        add_missing(
            "financial_year",
            "Which Financial Year should we calculate for: FY 2024-25 or FY 2025-26?",
        )

    if ext.age is None:
        add_missing("age", "What is your exact age (needed for <60, 60-79, and 80+ tax slabs)?")

    # 2. HRA completeness & contradictions
    if ext.mentioned_own_house_zero_rent and (
        (ext.annual_rent_paid or 0) > 0 or (ext.hra_received or 0) > 0 or ext.mentioned_rent_or_hra
    ):
        add_contradiction(
            "own_house_vs_hra_rent",
            "You mentioned living in your own house with zero rent, yet also claiming rent/HRA. Could you clarify whether you actually pay rent?",
        )

    if ext.mentioned_conflicting_cities:
        add_contradiction(
            "conflicting_cities",
            "You mentioned two different cities (metro and non-metro) for the same residence. Which city is the rented house in?",
        )

    wants_hra = ext.mentioned_rent_or_hra or (ext.annual_rent_paid or 0) > 0 or (ext.hra_received or 0) > 0
    if wants_hra and not ext.mentioned_own_house_zero_rent:
        if ext.basic_plus_da is None:
            add_missing("basic_plus_da", "What is your annual Basic Salary + Dearness Allowance (required for HRA)?")
        if ext.hra_received is None:
            add_missing("hra_received", "How much annual HRA do you receive from your employer?")
        if ext.annual_rent_paid is None:
            add_missing("annual_rent_paid", "How much total rent do you pay per year (or per month)?")
        if ext.is_metro_city is None:
            if ext.city_mentioned:
                ext.is_metro_city = ext.city_mentioned.strip().lower() in METRO_CITIES
            else:
                add_missing(
                    "is_metro_city",
                    "Which city is your rented house in (metro: Mumbai/Delhi/Kolkata/Chennai vs non-metro)?",
                )

    # 3. Salary component consistency
    if ext.gross_salary is not None and ext.gross_salary > 0:
        if ext.basic_plus_da is not None and ext.basic_plus_da > ext.gross_salary:
            add_contradiction(
                "basic_exceeds_gross",
                f"Your Basic+DA (Rs {ext.basic_plus_da:,}) exceeds your gross salary (Rs {ext.gross_salary:,}). Could you check these figures?",
            )
        elif (
            ext.basic_plus_da is not None
            and ext.hra_received is not None
            and (ext.basic_plus_da + ext.hra_received) > ext.gross_salary
        ):
            add_contradiction(
                "basic_plus_hra_exceeds_gross",
                f"Your Basic+DA (Rs {ext.basic_plus_da:,}) + HRA (Rs {ext.hra_received:,}) exceeds your gross salary (Rs {ext.gross_salary:,}). Could you confirm?",
            )

    # 4. Age / Senior-citizen contradictions & 80D completeness
    if ext.age is not None:
        if ext.age < 60 and ext.self_is_senior is True:
            add_contradiction(
                "age_below_60_but_self_senior",
                f"You stated your age is {ext.age} (below 60), so the Rs 50,000 senior-citizen 80D self limit does not apply unless your spouse is 60+. Could you clarify?",
            )
        if ext.age >= 60 and ext.claimed_below_60:
            add_contradiction(
                "age_60_plus_but_general_category",
                f"You stated your age is {ext.age} yet requested the below-60 general slab. Could you confirm your age?",
            )

    if (ext.section_80d_parents or 0) > 0:
        if ext.parents_age_mentioned is not None and ext.parents_age_mentioned < 60 and ext.parents_are_senior is True:
            add_contradiction(
                "parents_under_60_but_senior_claimed",
                f"Your parents are aged {ext.parents_age_mentioned} (under 60), so they qualify for the Rs 25,000 non-senior 80D limit rather than Rs 50,000. Please confirm.",
            )
        elif ext.parents_are_senior is None:
            add_missing(
                "parents_are_senior",
                "Are your parents aged 60 or above (senior citizens)? This changes your Section 80D cap from Rs 25,000 to Rs 50,000.",
            )

    # 5. Home loan & deductions contradictions
    if ext.mentioned_home_loan_emi_only and ext.home_loan_interest_self_occupied is None:
        add_missing(
            "home_loan_interest_self_occupied",
            "You gave your total home-loan EMI. How much of it is the annual interest component (Section 24(b)) vs principal (Section 80C)?",
        )
    if ext.mentioned_no_home_loan and (ext.home_loan_interest_self_occupied or 0) > 0:
        add_contradiction(
            "no_home_loan_vs_24b_interest",
            "You mentioned having no home loan yet also stated home-loan interest under Section 24(b). Could you clarify?",
        )

    any_ded = any(
        (v or 0) > 0
        for v in (
            ext.section_80c,
            ext.section_80ccd_1b,
            ext.section_80d_self,
            ext.section_80d_parents,
            ext.home_loan_interest_self_occupied,
        )
    )
    if ext.mentioned_zero_deductions and any_ded:
        add_contradiction(
            "zero_deductions_vs_claimed_deductions",
            "You said you have zero deductions/investments, yet also listed deductions. Could you confirm which investments you actually have?",
        )
    if ext.mentioned_unspecified_deduction_amounts:
        add_missing(
            "unspecified_deductions",
            "You mentioned deductions/investments without exact amounts. Could you share the exact INR amounts?",
        )

    if missing or contradictions:
        return ParseResult(
            status="needs_clarification",
            taxpayer_input=None,
            missing_fields=missing,
            contradictions=contradictions,
            clarifying_questions=questions,
        )

    taxpayer = TaxpayerInput(
        financial_year=ext.financial_year,  # type: ignore[arg-type]
        age=int(ext.age),  # type: ignore[arg-type]
        gross_salary=int(ext.gross_salary),  # type: ignore[arg-type]
        basic_plus_da=int(ext.basic_plus_da or 0),
        hra_received=int(ext.hra_received or 0),
        annual_rent_paid=int(ext.annual_rent_paid or 0),
        is_metro_city=bool(ext.is_metro_city or False),
        section_80c=int(ext.section_80c or 0),
        section_80ccd_1b=int(ext.section_80ccd_1b or 0),
        section_80d_self=int(ext.section_80d_self or 0),
        self_is_senior=bool(ext.self_is_senior if ext.self_is_senior is not None else (int(ext.age) >= 60)),  # type: ignore[arg-type]
        section_80d_parents=int(ext.section_80d_parents or 0),
        parents_are_senior=bool(ext.parents_are_senior or False),
        home_loan_interest_self_occupied=int(ext.home_loan_interest_self_occupied or 0),
    )
    return ParseResult(status="complete", taxpayer_input=taxpayer)


def parse_user_text(
    text: str, model: str = DEFAULT_MODEL, max_retries: int = 6
) -> tuple[ParseResult, ParseMetrics]:
    """Parse free-text English or Hinglish into a structured TaxpayerInput or clarifications."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")

    prompt = (
        "Extract structured Indian income-tax inputs from the user's plain-language description "
        "(which may be in English or Hinglish).\n\n"
        "STRICT RULES:\n"
        "1. Convert Indian units accurately: 1 lakh / L / LPA = 100,000; 1 crore / Cr = 10,000,000; "
        "monthly rent * 12 = annual_rent_paid.\n"
        "2. NEVER guess missing required values — leave them as null! Specifically:\n"
        "   - Leave financial_year null if not explicitly stated.\n"
        "   - Leave age null if not explicitly stated (e.g. 'retired' without exact age -> null).\n"
        "   - Leave gross_salary null if user only gives in-hand salary (set mentioned_in_hand_salary=true).\n"
        "   - If user mentions rent/HRA without basic_plus_da, hra_received, or city, leave missing ones null and set mentioned_rent_or_hra=true.\n"
        "   - If user mentions parents' health insurance without stating whether parents are 60+/senior, leave parents_are_senior null.\n"
        "   - If user gives home loan EMI without interest/principal split, set mentioned_home_loan_emi_only=true.\n"
        "   - If user mentions LIC/PPF/investments without amounts, set mentioned_unspecified_deduction_amounts=true.\n"
        "3. Detect contradictions faithfully (e.g., living in own house with zero rent AND claiming HRA; "
        "no home loan AND claiming 24(b) interest; zero deductions AND claiming 80C/NPS; age 28 claiming senior self 80D; "
        "parents aged 55 claiming senior 80D; negative salary; two conflicting cities; basic+HRA > gross salary; "
        "age 65 claiming below-60 category).\n"
        "4. Metro cities for HRA in India are ONLY Mumbai, Delhi, Kolkata, Chennai (Bengaluru/Pune/Hyderabad are non-metro: is_metro_city=false).\n"
        "5. If the user explicitly says they have no other deductions/rent/loan, set unmentioned optional deductions to 0 (not null).\n\n"
        f"USER DESCRIPTION:\n{text}\n"
    )

    client = genai.Client(api_key=api_key)
    last_err: str | None = None

    for attempt in range(max_retries):
        t0 = time.perf_counter()
        try:
            resp = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json",
                    response_schema=ExtractedProfile,
                ),
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            usage = resp.usage_metadata
            in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            cost = (in_tok / 1_000_000) * INPUT_COST_PER_1M_USD + (
                out_tok / 1_000_000
            ) * OUTPUT_COST_PER_1M_USD

            extracted = ExtractedProfile.model_validate_json(resp.text)
            result = _validate_and_finalize(extracted)
            return result, ParseMetrics(
                latency_ms=round(elapsed_ms, 2),
                prompt_tokens=in_tok,
                output_tokens=out_tok,
                cost_usd=cost,
            )
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if is_transient_error(last_err) and attempt < max_retries - 1:
                time.sleep(min(2.0 ** (attempt + 2), 30.0))
                continue
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return (
                ParseResult(
                    status="needs_clarification",
                    clarifying_questions=["Could you rephrase your salary and deduction details?"],
                    raw_notes=last_err,
                ),
                ParseMetrics(latency_ms=round(elapsed_ms, 2), prompt_tokens=0, output_tokens=0, cost_usd=0.0, error=last_err),
            )

    return (
        ParseResult(status="needs_clarification", raw_notes=last_err or "Max retries"),
        ParseMetrics(latency_ms=0.0, prompt_tokens=0, output_tokens=0, cost_usd=0.0, error=last_err),
    )
