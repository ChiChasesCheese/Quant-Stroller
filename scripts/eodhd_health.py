"""EODHD archive health monitor — the cron entry that wraps :func:`run_health_check`.

The archiver (``scripts/eodhd_archive.py``) writes the raw lake and its ``_state`` under
one long-running tmux loop. This is the *separate*, short, periodic job (a cron line, not
an ingest process) that audits that ``_state`` against the declared contracts and applies
cheap, safe, idempotent repairs. All logic lives in ``quant.data.archive_health`` so it is
type-checked and hermetically tested; this file is only the standalone entry so fornax cron
can run it with the ``zc`` python and ``PYTHONPATH=src`` — no ``quant`` console-script install.

Run (fornax cron, hourly, logging under research/logs/):
    cd ~/workspace/zc/quant && PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \\
        scripts/eodhd_health.py --root ~/workspace/zc/data_lake --apply-repairs

Exit status is non-zero on any CRITICAL problem (real data loss / corruption), so cron
mail / a wrapper alert fires only when a human is actually needed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Standalone entry: make ``src/`` importable without an editable install (fornax runs the
# framework with PYTHONPATH=src; belt-and-suspenders for a bare ``python scripts/...`` call).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant.data.archive_health import run_health_check


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--root",
        type=Path,
        required=True,
        help="data-lake root (parent of raw/eodhd/ and _state/)",
    )
    ap.add_argument("--source", default="eodhd", help="contract source to audit")
    ap.add_argument(
        "--apply-repairs",
        action="store_true",
        help="apply cheap safe repairs (delete empty/corrupt parquet + clear checkpoints)",
    )
    ap.add_argument(
        "--deep",
        action="store_true",
        help="also open a sample of parquet per zone to catch non-empty corruption",
    )
    ap.add_argument("--json", action="store_true", help="emit the report as JSON")
    args = ap.parse_args()

    report = run_health_check(
        args.root, source=args.source, apply_repairs=args.apply_repairs, deep=args.deep
    )
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=1))
    else:
        print(report.format())
    sys.exit(1 if report.critical else 0)


if __name__ == "__main__":
    main()
