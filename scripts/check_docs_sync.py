"""Thin shim — logic moved into `quant.docsgov.narrative` (the unified docs-governance module).

This entry point is kept so the CI contract is unchanged (`python3 scripts/check_docs_sync.py --base ...`,
first stdout line FLAG=true/false) and so existing tests keep their import path.
stdlib-only; no uv sync needed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# path bootstrap must run before this import
from quant.docsgov.narrative import (
    classify_changelog,
    classify_research_log,
    render,
)

__all__ = ["classify_changelog", "classify_research_log"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="origin/main", help="base ref to compare against")
    print(render(ap.parse_args().base))


if __name__ == "__main__":
    main()
