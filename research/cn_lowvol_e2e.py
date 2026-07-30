"""A-share long-only low-volatility enhancement — now on the shared `cn_ashare.cn_panel` module.

This script used to carry its own universe / PIT-mask / corporate-action-adjustment code (and the
other cn_* scripts each carried their own, some using the wrong raw `close.pct_change()`). That
logic now lives once in `quant.data.cn_ashare` (prices adjusted via `CNStockSource`'s pre_close
handling, survivorship-free PIT membership, lookahead-free fundamentals) and is unit-tested there,
so this script just asks for the panel and runs the strategy.

Strategy: hold the lowest-60d-vol quintile (the robust, long-side-effective A-share anomaly), equal
weight, monthly rebalance, long-only (retail can't short single A-shares — the trade_mode gate
confirms it). `market="cn.stock"` is the single source of market structure: it annualizes by the
XSHG calendar (~242), gates direction, AND auto-applies the ±10% price-limit / T+1 enforcement —
no second `construct=MarketStructure.from_market(...)` to keep in sync. Benchmarked vs buy-and-hold
equal-weight index.

    scripts/fornax 'python research/cn_lowvol_e2e.py'
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.cross_section import low_vol_long as _low_vol_long
from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.backtest.report import format_report
from quant.core.clock import daily_periods_per_year
from quant.data.cn_ashare import cn_panel
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

LEDGER = LedgerRoot.canonical()
FEE_BPS = 10.0  # A-share per-turnover: ~commission 2.5 + slippage 5 + amortized sell-side stamp
VOL_LB, FRAC = 60, 0.2


def low_vol_long(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The market-agnostic low-vol factor (quant.alpha.cross_section) on this panel's close —
    same code path a US run would take; only the panel builder differs."""
    return _low_vol_long(bundle["close"], lookback=VOL_LB, frac=FRAC)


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
    print(
        f"{'Buy&Hold equal-weight index':<38}{bh.sharpe:>8.2f}"
        f"{100 * bh.summary().get('cagr', 0):>7.1f}%{100 * bh.max_drawdown:>7.1f}%"
    )

    res = run_experiment(
        low_vol_long,
        {"close": close},
        family="cn_lowvol",
        lookback=VOL_LB,
        holding=21,
        n_trials=2,
        fee_bps=FEE_BPS,
        ledger_root=LEDGER,
        market="cn.stock",  # single source: annualize + gate + auto price-limit/T+1 enforcement
        exp_id="cn_lowvol",
    )
    m = res.detail["metrics"]
    print(
        f"{'Low-vol long-only':<38}{res.sharpe:>8.2f}"
        f"{100 * m.get('cagr', 0):>7.1f}%{100 * res.detail['max_dd']:>7.1f}%  verdict={res.verdict}"
    )
    print(
        f"\nannualization (market=cn.stock): {ppy}/yr | trade_mode:",
        next((g.message for g in res.gates if g.name == "trade_mode"), "n/a"),
    )
    print("\n" + format_report(res))


if __name__ == "__main__":
    main()
