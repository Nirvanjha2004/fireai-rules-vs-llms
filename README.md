# Fire AI — Rules vs. LLMs Take-Home Assignment

An empirical comparison of deterministic rules, LLMs, and hybrid architectures across two systems:

- **Project A (`project_a/`):** Indian Income-Tax Engine (FY 2024-25 baseline + FY 2025-26 Finance Act update)
- **Project B (`project_b/`):** Data-Quality Pipeline (NYC 311 Service Requests)

## Quick Start

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -e .
cp .env.example .env  # Add GEMINI_API_KEY
```

### Reproduce All Project A Numbers (Single Command)

```bash
.venv/Scripts/python.exe -m project_a.run_all
```

*(Pass `--live-llm` to re-run live Gemini API calls instead of reading cached run snapshots.)*
