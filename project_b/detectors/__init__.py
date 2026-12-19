"""Shared detector result contract for Project B."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class DetectorResult:
    problem_type: str
    family: Literal["rule", "statistical", "llm", "hybrid"]
    batch_alert: bool
    flagged_indices: set[int] = field(default_factory=set)
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    explanation: str = ""
    llm_calls: int = 0
    llm_errors: int = 0  # failed LLM calls (their rows were effectively not reviewed)
