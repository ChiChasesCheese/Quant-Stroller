"""Regenerate the staged alpha report from a ledger. Thin CLI over
``quant.experiment.report.staged_alpha_report`` (the tested pure renderer).

    python research/alpha_report.py --ledger-root ~/workspace/zc/a26_ledger \
        --out research/alpha2026_report.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from quant.experiment.ledger import load_ledger
from quant.experiment.report import staged_alpha_report

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument(
        "--candidates", type=Path, default=ROOT / "research" / "alpha2026_candidates.json"
    )
    ap.add_argument("--out", type=Path, default=ROOT / "research" / "alpha2026_report.md")
    ap.add_argument("--title", default="2026 Alpha 全市场扫描 · 分阶段报告")
    args = ap.parse_args()

    ledger = load_ledger(args.ledger_root)
    cands = json.loads(args.candidates.read_text()) if args.candidates.exists() else None
    md = staged_alpha_report(ledger, candidates=cands, title=args.title)
    args.out.write_text(md)
    print(f"report -> {args.out} ({len(ledger)} ledger rows)")


if __name__ == "__main__":
    main()
