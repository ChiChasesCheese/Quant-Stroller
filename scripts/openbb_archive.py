#!/usr/bin/env python3
"""Archive OpenBB provider frames into raw/openbb/<provider>/<dataset>/.

Does NOT replace eodhd_archive. Only promoted axes should be cron'd.
Hermetic default: pass --fixture-csv for offline dry runs / tests.

Examples:
  # daily equity hist
  --provider yfinance --dataset equity_hist --key AAPL --fixture-csv …
  # 5m intraday (qs-oie): Yahoo retains ~60d — cron this to grow depth forward
  --provider yfinance --dataset equity_5m --key SPY --fixture-csv …
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from quant.data.openbb.archive import archive_frame


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, help="QUANT_RAW_ROOT / data_lake root")
    p.add_argument("--provider", required=True)
    p.add_argument("--dataset", required=True)
    p.add_argument("--key", required=True, help="symbol / series id for the file stem")
    p.add_argument("--fixture-csv", default=None, help="offline CSV to archive (no network)")
    args = p.parse_args(argv)
    if not args.fixture_csv:
        raise SystemExit("v1 archive CLI requires --fixture-csv (live fetch = later ticket)")
    df = pd.read_csv(args.fixture_csv)
    path = archive_frame(
        df,
        root=Path(args.root),
        provider=args.provider,
        dataset=args.dataset,
        key=args.key,
    )
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
