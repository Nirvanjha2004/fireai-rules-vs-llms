"""Implementation B — LLM at Query Time.

On every request, feeds the official Income-tax Act rule text for the requested FY
plus the structured TaxpayerInput to Gemini, asking it to compute both Old and New
regime tax breakdowns and recommend the optimal regime.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from project_a.schemas import FinancialYear, TaxpayerInput

load_dotenv()

DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"
DEFAULT_MODEL = "gemini-3.5-flash-lite"

# Equivalent API pricing (USD per 1M tokens) for Gemini Flash-Lite tier
# Used to project production cost per 1,000 requests even when running on free tier.
INPUT_COST_PER_1M_USD = 0.10
OUTPUT_COST_PER_1M_USD = 0.40


class LLMRegimeOutput(BaseModel):
    taxable_income: int = Field(description="Rounded taxable income in INR (Sec 288A).")
    slab_tax: float = Field(description="Tax from slabs before rebate in INR.")
    rebate_87a: float = Field(description="Section 87A rebate in INR.")
    rebate_marginal_relief: float = Field(description="Section 87A marginal relief in INR.")
    surcharge: float = Field(description="Net surcharge after marginal relief in INR.")
    cess: float = Field(description="4% Health & Education Cess in INR.")
    total_tax: int = Field(description="Final tax payable rounded to nearest Rs 10 (Sec 288B).")
    clauses_cited: list[str] = Field(description="Statutory clauses applied.")


class LLMQueryResponse(BaseModel):
    old_regime: LLMRegimeOutput
    new_regime: LLMRegimeOutput
    recommended_regime: Literal["old", "new", "tie"]
    savings: int = Field(description="Rupees saved by choosing recommended regime.")
    reasoning: str = Field(description="Brief step-by-step calculation summary.")


@dataclass
class LLMCallMetrics:
    latency_ms: float
    prompt_tokens: int
    output_tokens: int
    cost_usd: float
    model: str
    error: str | None = None


def is_transient_error(err: str) -> bool:
    """Rate-limit (429) and overload (503) errors are worth retrying; others are not."""
    return any(tok in err for tok in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE"))


def load_rule_text(fy: FinancialYear) -> str:
    filename = f"fy_{fy.replace('-', '_')}_rules.txt"
    path = DOCS_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Official rule text not found at {path}")
    return path.read_text(encoding="utf-8")


def _get_client() -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set in environment or .env")
    return genai.Client(api_key=api_key)


def calculate_tax_llm(
    inp: TaxpayerInput,
    model: str = DEFAULT_MODEL,
    temperature: float = 0.0,
    max_retries: int = 6,
) -> tuple[LLMQueryResponse | None, LLMCallMetrics]:
    """Compute Old & New regime tax by prompting Gemini with official rule text."""
    rule_text = load_rule_text(inp.financial_year)
    prompt = (
        "You are an expert Indian Chartered Accountant. Using ONLY the official rules below, "
        "compute the exact income tax (to the rupee, with Sec 288A and Sec 288B rounding to nearest Rs 10) "
        "under BOTH the Old Regime and New Regime for the taxpayer profile.\n\n"
        f"=== OFFICIAL RULES (FY {inp.financial_year}) ===\n"
        f"{rule_text}\n\n"
        "=== TAXPAYER PROFILE (JSON) ===\n"
        f"{inp.model_dump_json(indent=2)}\n\n"
        "Return exact numbers in the required JSON schema. Double-check all arithmetic, "
        "HRA minimum of 3 components, Section 87A marginal relief, surcharge marginal relief, "
        "4% cess, and nearest-Rs-10 rounding."
    )

    client = _get_client()
    last_err: str | None = None

    for attempt in range(max_retries):
        t0 = time.perf_counter()
        try:
            resp = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=temperature,
                    response_mime_type="application/json",
                    response_schema=LLMQueryResponse,
                ),
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            usage = resp.usage_metadata
            in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            cost = (in_tok / 1_000_000) * INPUT_COST_PER_1M_USD + (
                out_tok / 1_000_000
            ) * OUTPUT_COST_PER_1M_USD

            parsed = LLMQueryResponse.model_validate_json(resp.text)
            return parsed, LLMCallMetrics(
                latency_ms=round(elapsed_ms, 2),
                prompt_tokens=in_tok,
                output_tokens=out_tok,
                cost_usd=cost,
                model=model,
            )
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if is_transient_error(last_err) and attempt < max_retries - 1:
                time.sleep(min(2.0 ** (attempt + 2), 30.0))
                continue
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return None, LLMCallMetrics(
                latency_ms=round(elapsed_ms, 2),
                prompt_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                model=model,
                error=last_err,
            )

    return None, LLMCallMetrics(
        latency_ms=0.0,
        prompt_tokens=0,
        output_tokens=0,
        cost_usd=0.0,
        model=model,
        error=last_err or "Max retries exceeded",
    )
