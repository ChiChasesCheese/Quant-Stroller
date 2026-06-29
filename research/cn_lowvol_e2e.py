"""A-share long-only low-volatility enhancement — now on the shared `cn_ashare.cn_panel` module.

This script used to carry its own universe / PIT-mask / corporate-action-adjustment code (and the
other cn_* scripts each carried their own, some using the wrong raw `close.pct_change()`). That
logic now lives once in `quant.data.cn_ashare` (prices adjusted via `CNStockSource`'s pre_close
handling, survivorship-free PIT membership, lookahead-free fundamentals) and is unit-tested there,
so this script just asks for the panel and runs the strategy.

Strategy: hold the lowest-60d-vol quintile (the robust, long-side-effective A-share anomaly), equal
weight, monthly rebalance, long-only (retail can't short single A-shares — the trade_mode gate
confirms it). `market="cn.stock"` annualizes by the XSHG calendar (~242) and gates direction;
`MarketStructure` applies ±10% price-limit / T+1. Benchmarked vs buy-and-hold equal-weight index.

    scripts/fornax 'python research/cn_lowvol_e2e.py'
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.backtest.report import format_report
from quant.core.clock import daily_periods_per_year
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel
from quant.experiment.harness import run_experiment

LEDGER = Path("research/ledger")
FEE_BPS = 10.0  # A-share per-turnover: ~commission 2.5 + slippage 5 + amortized sell-side stamp
VOL_LB, FRAC = 60, 0.2


def low_vol_long(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Long-only: hold the lowest-trailing-vol quintile, equal weight, rebalanced monthly."""
    close = bundle["close"]
    vol = close.pct_change(fill_method=None).rolling(VOL_LB).std()
    idx = close.index
    # Rebalance on the FIRST trading day of each month — detected from the prior bar's month
    # (month change), so it's strictly causal and does not shift when future bars are truncated
    # (a "last day of month" max would, and the truncation-invariance gate flags that).
    per = pd.PeriodIndex(idx, freq="M")
    is_reb = np.empty(len(idx), dtype=bool)
    is_reb[0] = True
    is_reb[1:] = per[1:] != per[:-1]
    w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
    for i in np.flatnonzero(is_reb):
        v = vol.iloc[i].dropna()
        if len(v) < 20:
            continue
        k = max(1, int(len(v) * FRAC))
        row = pd.Series(0.0, index=close.columns)
        row[v.nsmallest(k).index] = 1.0 / k  # equal-weight the calmest names (100% long)
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def _bh(close: pd.DataFrame, ppy: int) -> BacktestResult:
    return compute_metrics(
        (1 + close.pct_change(fill_method=None).mean(axis=1)).cumprod(), periods_per_year=ppy
    )


def main() -> None:
    close = cn_panel("hs300+zz500").close  # adjusted + survivorship-free + PIT-masked, one call
    print(f"PIT universe: {close.shape}  {close.index.min().date()} -> {close.index.max().date()}")
    ppy = daily_periods_per_year("XSHG")

    bh = _bh(close, ppy)
    print(f"\n{'strategy':<38}{'Sharpe':>8}{'CAGR':>8}{'MaxDD':>8}")
    print("-" * 62)
    print(f"{'Buy&Hold equal-weight index':<38}{bh.sharpe:>8.2f}"
          f"{100 * bh.summary().get('cagr', 0):>7.1f}%{100 * bh.max_drawdown:>7.1f}%")

    res = run_experiment(
        low_vol_long, {"close": close}, family="cn_lowvol", lookback=VOL_LB, holding=21,
        n_trials=2, fee_bps=FEE_BPS, ledger_root=LEDGER, market="cn.stock", exp_id="cn_lowvol",
        construct=MarketStructure.from_market("cn.stock").as_construct(),
    )
    m = res.detail["metrics"]
    print(f"{'Low-vol long-only':<38}{res.sharpe:>8.2f}"
          f"{100 * m.get('cagr', 0):>7.1f}%{100 * res.detail['max_dd']:>7.1f}%  verdict={res.verdict}")
    print(f"\nannualization (market=cn.stock): {ppy}/yr | trade_mode:",
          next((g.message for g in res.gates if g.name == "trade_mode"), "n/a"))
    print("\n" + format_report(res))


if __name__ == "__main__":
    main()
