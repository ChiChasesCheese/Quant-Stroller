"""Deribit-vs-Binance funding reconciliation spot check (qs-m2w data QA; live network).

Pulls a few months of BTC/ETH perpetual funding from Deribit's PUBLIC API
(2019->, no auth) and compares them with the local Binance Vision archive on
the daily-sum level (per-event grids differ across venues; the daily accrual a
delta-neutral short-perp books should broadly agree — see
quant.data.funding.deribit for why). Windows deliberately include stress
months. OKX's own funding-history endpoint returns empty for old data
(measured 2026-07-13), which is why Deribit is the cross-check venue.

Run:  uv run python research/crypto_funding_reconcile.py
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import requests

from quant.data.funding import load_funding, parse_funding_history, reconcile_funding
from quant.data.funding.deribit import funding_history_url

ROOT = Path("data/funding")
PAIRS = {"BTCUSDT": "BTC-PERPETUAL", "ETHUSDT": "ETH-PERPETUAL"}
WINDOWS = ["2021-05", "2022-11", "2024-01", "2025-06"]  # incl. cascade + FTX months


def deribit_month(instrument: str, month: str, symbol: str) -> pd.DataFrame:
    start = pd.Timestamp(month + "-01", tz="UTC")
    end = start + pd.offsets.MonthEnd(1) + pd.Timedelta(days=1)
    url = funding_history_url(
        instrument, int(start.timestamp() * 1000), int(end.timestamp() * 1000)
    )
    payload = requests.get(url, timeout=30).json()
    df = parse_funding_history(payload, symbol=symbol)
    # keep the 8h settlement grid points (00/08/16 UTC) to mirror Binance prints
    on_grid = df["funding_time"].dt.hour.isin([0, 8, 16]) & (df["funding_time"].dt.minute == 0)
    return df[on_grid & (df["funding_time"] < end)]


def main() -> None:
    binance = load_funding(ROOT, symbols=list(PAIRS))
    for sym, instrument in PAIRS.items():
        b_sym = binance[binance["symbol"] == sym]
        for month in WINDOWS:
            d = deribit_month(instrument, month, sym)
            b = b_sym[b_sym["funding_time"].dt.strftime("%Y-%m") == month]
            if d.empty or b.empty:
                print(f"{sym} {month}: no overlap (deribit={len(d)}, binance={len(b)})")
                continue
            rep = reconcile_funding(b, d)
            print(
                f"{sym} {month}: days={rep['n_overlap']} corr={rep['corr']:+.2f} "
                f"mean|daily diff|={rep['mean_abs_diff'] * 1e4:.2f}bps"
            )


if __name__ == "__main__":
    main()
