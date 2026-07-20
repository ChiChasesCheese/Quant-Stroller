"""SEC new-issuance archiver — EDGAR quarterly form index → normalized parquet, local only.

Downloads the SEC EDGAR quarterly form indexes
(https://www.sec.gov/Archives/edgar/full-index/<YYYY>/QTR<n>/form.idx, one text
file per quarter, 1994q1→), keeps the new-issuance forms (S-1 / S-1/A / 424B4 by
default) through ``quant.data.issuance`` into one parquet store (contract
``config/data_contracts/us_issuance.yaml``). Signal #4 of the 逃顶 bull-top family.

Resumable and idempotent: ``IssuanceStore.write`` dedups on accession so
re-running is the refresh. Requests carry a User-Agent identifying the caller
and pause between quarters — far below SEC's 10 req/s ceiling. Off-fornax /
cloud this reaches sec.gov directly (public, keyless, UA-gated).

Usage:
    uv run python scripts/issuance_archive.py                    # 1994q1→now, issuance forms
    uv run python scripts/issuance_archive.py --start 2014q1 --end 2025q4
    uv run python scripts/issuance_archive.py --forms S-1 S-1/A 424B4 424B5 S-3
"""

from __future__ import annotations

import argparse
import time
from datetime import UTC, datetime
from pathlib import Path

from quant.config import PROJECT_ROOT
from quant.data.issuance.base import ISSUANCE_FORMS
from quant.data.issuance.source import SecIssuanceSource
from quant.data.issuance.store import IssuanceStore


def quarter_range(start: str, end: str) -> list[str]:
    """Inclusive list of quarter tags: quarter_range("2019q3", "2020q2")."""
    sy, sq = int(start[:4]), int(start[5])
    ey, eq = int(end[:4]), int(end[5])
    out: list[str] = []
    y, q = sy, sq
    while (y, q) <= (ey, eq):
        out.append(f"{y}q{q}")
        q += 1
        if q == 5:
            y, q = y + 1, 1
    return out


def _current_quarter() -> str:
    now = datetime.now(UTC)
    return f"{now.year}q{(now.month - 1) // 3 + 1}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=PROJECT_ROOT / "data" / "issuance")
    ap.add_argument("--start", default="1994q1")
    ap.add_argument("--end", default=_current_quarter())
    ap.add_argument(
        "--forms",
        nargs="*",
        default=sorted(ISSUANCE_FORMS),
        help="form types to keep (default: S-1 S-1/A 424B4)",
    )
    ap.add_argument("--user-agent", default="quant-research chizhang2048@gmail.com")
    args = ap.parse_args()

    forms = frozenset(args.forms)
    src = SecIssuanceSource(user_agent=args.user_agent)
    store = IssuanceStore(root=args.root)

    total = 0
    for quarter in quarter_range(args.start, args.end):
        try:
            records = src.fetch_quarter(quarter, forms=forms)
        except Exception as exc:
            print(f"{quarter}: fetch failed ({exc}), skipping")
            continue
        n = store.write(records)
        total += len(records)
        print(f"{quarter}: {len(records)} rows parsed, {n} merged")
        time.sleep(0.2)  # politeness between quarters
    stored = store.read()
    print(
        f"done: {total} rows parsed this run; store now {len(stored)} rows, "
        f"latest filing {store.latest_filing()}"
    )


if __name__ == "__main__":
    main()
