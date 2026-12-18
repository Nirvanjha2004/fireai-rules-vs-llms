"""Offline rule compiler for Implementation C (LLM-Compiled Rules).

Reads official Income-tax Act rule text for a given Financial Year and prompts
Gemini ONCE to compile it into a self-contained, zero-LLM-at-runtime Python module.
The raw output is saved to `compiled_fy_<fy>_raw.py` for auditability before human review.
"""

from __future__ import annotations

import argparse
import os
import re
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

from project_a.engines.llm_query import DEFAULT_MODEL, INPUT_COST_PER_1M_USD, OUTPUT_COST_PER_1M_USD, load_rule_text
from project_a.schemas import FinancialYear

load_dotenv()

ENGINES_DIR = Path(__file__).resolve().parent
SCHEMAS_PATH = ENGINES_DIR.parent / "schemas.py"


def _strip_code_fences(text: str) -> str:
    text = text.strip()
    m = re.search(r"```(?:python)?\s*\n(.*?)```", text, re.DOTALL)
    if m:
        return m.group(1).strip() + "\n"
    return text + "\n"


def compile_fy_rules(fy: FinancialYear, model: str = DEFAULT_MODEL) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")

    rule_text = load_rule_text(fy)
    schemas_code = SCHEMAS_PATH.read_text(encoding="utf-8")

    prompt = (
        f"Compile the following official Indian Income-tax rules for FY {fy} into a complete, "
        "self-contained, deterministic Python module that runs WITHOUT any LLM calls.\n\n"
        "REQUIREMENTS:\n"
        "1. Import TaxpayerInput, TaxBreakdown, DeductionsBreakdown, TaxComparisonResult, TraceStep from `project_a.schemas`.\n"
        "2. Implement `calculate_tax(inp: TaxpayerInput) -> TaxComparisonResult`.\n"
        "3. Follow EVERY rule strictly: Standard Deduction, HRA (min of 3 components), Sec 24(b), "
        "80C, 80CCD(1B), 80D (self & parents senior vs non-senior), Sec 288A nearest-10 rounding of taxable income, "
        "age-based Old Regime slabs, New Regime slabs, Sec 87A rebate + New Regime marginal relief, "
        "Surcharge + marginal relief (Old capped 37%, New capped 25%), 4% Health & Education Cess, "
        "and Sec 288B nearest-10 rounding of final tax payable.\n"
        "4. Populate `trace` with `TraceStep` items citing the exact statutory clause for every step.\n"
        "5. Output ONLY valid Python code (no explanations outside code comments).\n\n"
        f"=== OFFICIAL RULES (FY {fy}) ===\n{rule_text}\n\n"
        f"=== SCHEMAS (project_a/schemas.py) ===\n{schemas_code}\n"
    )

    client = genai.Client(api_key=api_key)
    t0 = time.perf_counter()
    resp = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.0),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    usage = resp.usage_metadata
    in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
    out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
    cost = (in_tok / 1_000_000) * INPUT_COST_PER_1M_USD + (out_tok / 1_000_000) * OUTPUT_COST_PER_1M_USD

    code = _strip_code_fences(resp.text)
    slug = fy.replace("-", "_")
    raw_path = ENGINES_DIR / f"compiled_fy_{slug}_raw.py"
    raw_path.write_text(code, encoding="utf-8")

    return {
        "fy": fy,
        "raw_path": str(raw_path),
        "compile_latency_ms": round(elapsed_ms, 2),
        "prompt_tokens": in_tok,
        "output_tokens": out_tok,
        "compile_cost_usd": round(cost, 6),
        "model": model,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile official FY tax rules into Python via Gemini.")
    parser.add_argument("--fy", choices=["2024-25", "2025-26"], required=True)
    args = parser.parse_args()
    meta = compile_fy_rules(args.fy)
    print(f"Compiled FY {args.fy} -> {meta['raw_path']}")
    print(f"Latency: {meta['compile_latency_ms']} ms | Tokens: {meta['prompt_tokens']} in / {meta['output_tokens']} out | Cost: ${meta['compile_cost_usd']}")


if __name__ == "__main__":
    main()
