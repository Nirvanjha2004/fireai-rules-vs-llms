# Fire AI — Rules vs. LLMs Take-Home Assignment

An empirical comparison of deterministic rules, statistical/ML detectors, LLMs, and hybrid architectures across two production-style systems:

- **Project A (`project_a/`):** Indian Income-Tax Engine (FY 2024-25 baseline + FY 2025-26 Finance Act update) — see [RESULTS_A.md](RESULTS_A.md)
- **Project B (`project_b/`):** NYC 311 Data-Quality Layer (12 corruption types × 3 detector families + Hybrid pipeline) — see [RESULTS_B.md](RESULTS_B.md)
- **Cross-Project Synthesis:** [DECISION_MATRIX.md](DECISION_MATRIX.md) & [AI_USAGE.md](AI_USAGE.md)

## Quick Start

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -e .
cp .env.example .env  # Add GEMINI_API_KEY
```

## Reproduce Every Number in One Command

```bash
.venv/Scripts/python.exe run_all.py
```

*(Runs all 697 pytest tests (637 Project A + 60 Project B; the 6 official-calculator tax checks skip until those figures are recorded) and prints every benchmark table for Project A and Project B from saved live snapshots. Pass `--live-llm` to re-execute all live Gemini API calls.)*
