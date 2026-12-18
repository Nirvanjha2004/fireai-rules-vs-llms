"""Single-command repository entrypoint reproducing ALL numbers for Project A and Project B.

Usage:
    python run_all.py            # Offline reproduction from saved LLM snapshots (~5 seconds)
    python run_all.py --live-llm # Re-run all live Gemini API calls for both projects
"""

from __future__ import annotations

import subprocess
import sys


def main() -> None:
    extra = sys.argv[1:]
    print("============================================================")
    print("  PROJECT A — Indian Income-Tax Engine (Rules vs. LLMs)")
    print("============================================================")
    rc_a = subprocess.call([sys.executable, "-m", "project_a.run_all", *extra])
    if rc_a != 0:
        sys.exit(rc_a)

    print("\n============================================================")
    print("  PROJECT B — NYC 311 Data-Quality Layer (Rules/Stat/LLM)")
    print("============================================================")
    rc_b = subprocess.call([sys.executable, "-m", "project_b.run_all", *extra])
    if rc_b != 0:
        sys.exit(rc_b)


if __name__ == "__main__":
    main()
