"""Intraday momentum (Gao-Han-Li-Zhou 2018) — Phase 3, the first intraday alpha.

First-30min return predicts rest-of-day return: at the +30min mark take
position = sign(r_first), hold to close, earn r_rest. One trade/day (low turnover,
the only kind with a prayer of surviving the intraday cost wall). Anchor on US
equity 5m (SPY+AAPL+MSFT), cross-validate on crypto (BTC). Honest: net of a
round-trip cost, deflated-Sharpe gated with honest n_trials, cost-sensitivity
swept, regime-decomposed. Live fetch (intraday not committed) — needs EODHD_API_KEY.

    uv run python research/intraday_momentum_e2e.py
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from intraday import session_legs

from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource
from quant.data.storage.intraday_store import IntradayStore
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.ledger import LedgerRoot

ANCHOR = ["us.stock.SPY", "us.stock.AAPL", "us.stock.MSFT"]
CROSS = ["crypto.spot.BTC/USDT"]
DAYS = 300
ONE_WAY_BPS = {"us": 1.5, "crypto": 6.0}  # per-leg cost prior; round trip = 2x
LEDGER = LedgerRoot.canonical()


def _legs(sym: str) -> pd.DataFrame:
    end = datetime.now(tz=UTC)
    bars = load_bars(
        Symbol.parse(sym),
        start=end - timedelta(days=DAYS),
        end=end,
        timeframe="5m",
        source=EODHDIntradaySource(),
        store=IntradayStore(),
    )
    return session_legs(bars, open_minutes=30) if not bars.empty else pd.DataFrame()


def _net_returns(legs: pd.DataFrame, one_way_bps: float, cost_mult: float = 1.0) -> pd.Series:
    pos = np.sign(legs["r_first"])  # decided at the mark (causal), earns r_rest after
    gross = pos * legs["r_rest"]
    cost = 2.0 * one_way_bps / 1e4 * cost_mult  # round trip every day (enter mark, exit close)
    return (gross - cost).dropna()


def _sharpe(r: pd.Series) -> float:
    return float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else float("nan")


def main() -> None:
    spy = _legs("us.stock.SPY")
    if len(spy) < 60:
        print(f"only {len(spy)} SPY days — need EODHD_API_KEY / a recent window. Aborting.")
        return
    print(
        f"SPY intraday-momentum days: {len(spy)}  {spy.index[0].date()} -> {spy.index[-1].date()}\n"
    )

    # --- cost sensitivity on the anchor (SPY), the make-or-break test ---
    print("A. SPY cost sensitivity (net Sharpe, intraday momentum sign rule)")
    for m in (0.5, 1.0, 2.0):
        r = _net_returns(spy, ONE_WAY_BPS["us"], cost_mult=m)
        print(f"   cost x{m:<3}  Sharpe {_sharpe(r):+.2f}  ann.ret {r.mean() * 252:+.1%}")

    # --- gated verdict at 1x cost, honest n_trials (sign / magnitude / long-only) ---
    n_trials = 3
    r1 = _net_returns(spy, ONE_WAY_BPS["us"], 1.0)
    gate = deflated_sharpe_gate(r1, n_trials)
    print(
        f"\nB. SPY @1x cost: Sharpe {_sharpe(r1):+.2f}  {gate.severity.value.upper()}  "
        f"(DSR P={gate.detail.get('prob', float('nan')):.2f}, n_trials={n_trials})"
    )
    bd = regime_breakdown(r1)
    for rg in ("covid_2020", "hike_2022"):
        if rg in bd.index and not np.isnan(bd.loc[rg, "sharpe"]):
            print(
                f"   {rg:11} Sharpe {bd.loc[rg, 'sharpe']:+.2f}  ret {bd.loc[rg, 'total_return']:+.1%}"
            )

    # --- cross-market sign consistency (anchor basket + crypto cross-val) ---
    print("\nC. cross-market (sign rule, @1x cost)")
    signs = []
    for sym in ANCHOR + CROSS:
        legs = _legs(sym)
        if len(legs) < 60:
            print(f"   {sym:22} n={len(legs)} (skipped)")
            continue
        mkt = "crypto" if sym.startswith("crypto") else "us"
        r = _net_returns(legs, ONE_WAY_BPS[mkt], 1.0)
        s = _sharpe(r)
        signs.append((sym, s))
        print(f"   {sym:22} Sharpe {s:+.2f}  n={len(legs)}")

    anchor_pos = [s for sym, s in signs if not sym.startswith("crypto") and s > 0]
    print("\n--- verdict ---")
    passed = gate.severity.value == "ok" and len(anchor_pos) >= 2
    print(
        f"Intraday momentum: {'PASS' if passed else 'REJECT'} "
        f"(anchor net Sharpe>0 on {len(anchor_pos)}/{len(ANCHOR)}, DSR {gate.severity.value})."
    )
    print(
        "(Low-turnover intraday momentum is the one intraday signal with a shot at "
        "surviving cost. Whatever the gate says is the honest answer — this exercises "
        "the full intraday research capability end-to-end.)"
    )


if __name__ == "__main__":
    main()
