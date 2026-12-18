"""Implementation C — LLM-Compiled Rules Runtime Dispatcher.

Runs pure Python modules compiled once from official tax rule text by Gemini
and reviewed by a human engineer. Zero LLM calls at query time.
"""

from __future__ import annotations

import importlib

from project_a.schemas import TaxComparisonResult, TaxpayerInput


def calculate_tax(inp: TaxpayerInput, use_raw: bool = False) -> TaxComparisonResult:
    slug = inp.financial_year.replace("-", "_")
    suffix = "_raw" if use_raw else ""
    module_name = f"project_a.engines.compiled_fy_{slug}{suffix}"
    try:
        mod = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        raise FileNotFoundError(
            f"Compiled rules module `{module_name}` not found. "
            f"Run `python -m project_a.engines.compile_rules --fy {inp.financial_year}` first."
        ) from exc
    return mod.calculate_tax(inp)
