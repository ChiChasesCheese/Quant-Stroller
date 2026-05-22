"""TSMOM deeper diagnostics: long-history USEQ, multi-asset traditional panel,
and correlation matrix vs the existing strategies on USEQ.

Run:
    uv run python research/tsmom_diagnostics.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.tsmom import TimeSeriesMomentum
from research.data_loader import fetch_eurusd, fetch_useq, slice_window
from research.tsmom_backtest import (
    buy_and_hold,
    expanding_walk_forward,
    run_tsmom,
)

# ---------------------------------------------------------------------------
# 1. USEQ on a long-history window (1990-2025) for many walk-forward folds.
# ---------------------------------------------------------------------------


def long_history_useq() -> None:
    print("\n" + "=" * 78)
    print("USEQ TSMOM — long-history walk-forward (1990-01-01 → 2025-12-19)")
    print("=" * 78)
    useq = fetch_useq()
    bars = slice_window(useq, "1990-01-01", "2025-12-19")
    print(f"  bars: {len(bars)}  {bars['ts'].iloc[0].date()} → {bars['ts'].iloc[-1].date()}")

    res = run_tsmom(
        bars,
        "USEQ",
        fees_bps=5.0,
        periods_per_year=252,
        lookback=252,
        skip=21,
        vol_window=60,
        target_vol=0.15,
        rebalance_days=21,
    )
    bh = buy_and_hold(bars, periods_per_year=252)
    print(
        f"\n  Full sample TSMOM:  sharpe={res.sharpe:.2f}  cagr={res.cagr:.2%}  "
        f"max_dd={res.max_drawdown:.2%}  calmar={res.calmar:.2f}"
    )
    print(
        f"  Full sample B&H:    sharpe={bh.sharpe:.2f}  cagr={bh.cagr:.2%}  "
        f"max_dd={bh.max_drawdown:.2%}  calmar={bh.calmar:.2f}"
    )

    # 70/30 OOS on the long history
    n = len(bars)
    cut = int(n * 0.7)
    train_end = bars["ts"].iloc[cut - 1].date()
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    train_res = run_tsmom(
        train,
        "USEQ",
        5.0,
        252,
        lookback=252,
        skip=21,
        vol_window=60,
        target_vol=0.15,
        rebalance_days=21,
    )
    test_res = run_tsmom(
        test,
        "USEQ",
        5.0,
        252,
        lookback=252,
        skip=21,
        vol_window=60,
        target_vol=0.15,
        rebalance_days=21,
    )
    print(f"\n  70/30 split (train end = {train_end}):")
    print(f"    train sharpe = {train_res.sharpe:.2f}  dd = {train_res.max_drawdown:.2%}")
    print(f"    test  sharpe = {test_res.sharpe:.2f}  dd = {test_res.max_drawdown:.2%}")

    # 10-fold expanding walk-forward (more folds since we have 35y of data)
    wf = expanding_walk_forward(
        bars,
        "USEQ",
        5.0,
        252,
        n_folds=10,
        min_train_frac=0.3,
        lookback=252,
        skip=21,
        vol_window=60,
        target_vol=0.15,
        rebalance_days=21,
    )
    print("\n  10-fold expanding walk-forward:")
    print(wf.to_string(index=False))
    if not wf.empty:
        print(f"  median OOS Sharpe: {wf['oos_sharpe'].median():.2f}")
        print(f"  mean   OOS Sharpe: {wf['oos_sharpe'].mean():.2f}")
        print(f"  fraction folds positive: {(wf['oos_sharpe'] > 0).mean():.0%}")
        print(f"  fraction folds Sharpe>=1.0: {(wf['oos_sharpe'] >= 1.0).mean():.0%}")

    # Regime breakdown including 2008 GFC
    long_regimes = {
        "1990-1999 dotcom bull": ("1990-01-01", "1999-12-31"),
        "2000-2002 dotcom bust": ("2000-01-01", "2002-12-31"),
        "2003-2007 bull": ("2003-01-01", "2007-12-31"),
        "2008-2009 GFC": ("2008-01-01", "2009-12-31"),
        "2010-2017 expansion": ("2010-01-01", "2017-12-31"),
        "2018-2019 chop": ("2018-01-01", "2019-12-31"),
        "2020-2021 COVID bull": ("2020-01-01", "2021-12-31"),
        "2022 bear": ("2022-01-01", "2022-12-31"),
        "2023-2025 recovery": ("2023-01-01", "2025-12-31"),
    }
    rows: list[dict[str, float | str | int]] = []
    for name, (s, e) in long_regimes.items():
        seg = res.equity[
            (res.equity.index >= pd.Timestamp(s, tz="UTC"))
            & (res.equity.index <= pd.Timestamp(e, tz="UTC"))
        ]
        bh_seg = bh.equity[
            (bh.equity.index >= pd.Timestamp(s, tz="UTC"))
            & (bh.equity.index <= pd.Timestamp(e, tz="UTC"))
        ]
        if len(seg) < 30:
            continue
        rets = seg.pct_change().dropna()
        bh_rets = bh_seg.pct_change().dropna()
        ts_sharpe = rets.mean() / rets.std() * np.sqrt(252) if rets.std() > 0 else 0.0
        bh_sharpe = bh_rets.mean() / bh_rets.std() * np.sqrt(252) if bh_rets.std() > 0 else 0.0
        ts_dd = (seg / seg.cummax() - 1.0).min()
        bh_dd = (bh_seg / bh_seg.cummax() - 1.0).min()
        rows.append(
            {
                "regime": name,
                "ts_sharpe": float(ts_sharpe),
                "ts_dd": float(ts_dd),
                "bh_sharpe": float(bh_sharpe),
                "bh_dd": float(bh_dd),
                "n_bars": len(seg),
            }
        )
    print("\n  Long-history regime breakdown (TSMOM vs B&H):")
    print(pd.DataFrame(rows).to_string(index=False))


# ---------------------------------------------------------------------------
# 2. Multi-asset traditional panel (USEQ + EURUSD overlapping window).
# ---------------------------------------------------------------------------


def multi_asset_traditional() -> None:
    print("\n" + "=" * 78)
    print("Multi-asset TRADITIONAL panel — USEQ + EURUSD (2013-2022 overlap)")
    print("=" * 78)
    useq = fetch_useq()
    eur = fetch_eurusd()
    start, end = "2013-01-01", "2022-03-04"  # EURUSD's hard end-date
    useq_w = slice_window(useq, start, end).set_index("ts")["close"]
    eur_w = slice_window(eur, start, end).set_index("ts")["close"]
    panel = pd.concat({"USEQ": useq_w, "EURUSD": eur_w}, axis=1).dropna()
    print(f"  shape: {panel.shape}, range {panel.index[0].date()} → {panel.index[-1].date()}")

    strat = TimeSeriesMomentum(
        lookback=252,
        skip=21,
        vol_window=60,
        target_vol=0.15,
        max_leverage=1.0,
        periods_per_year=252,
        rebalance_days=21,
    )
    w_raw = strat.target_weights(panel)
    w = w_raw.shift(1).fillna(0.0)
    rets = panel.pct_change().fillna(0.0)
    gross = (w * rets).sum(axis=1)
    # Per-asset fees: |delta w_i| * fees_bps_i / 10_000
    delta = w.diff().abs().fillna(w.abs())
    fees_bps = pd.Series({"USEQ": 5.0, "EURUSD": 2.0})
    fees = (delta * fees_bps / 10_000.0).sum(axis=1)
    net = gross - fees
    equity = (1.0 + net).cumprod()
    m = compute_metrics(equity, periods_per_year=252)
    print(
        f"\n  Multi-asset TSMOM:  sharpe={m.sharpe:.2f}  cagr={m.cagr:.2%}  "
        f"max_dd={m.max_drawdown:.2%}  calmar={m.calmar:.2f}"
    )

    # Compare to USEQ-only over the same window
    useq_bars = slice_window(useq, start, end)
    only = run_tsmom(
        useq_bars,
        "USEQ",
        5.0,
        252,
        lookback=252,
        skip=21,
        vol_window=60,
        target_vol=0.15,
        rebalance_days=21,
    )
    print(
        f"  USEQ-only TSMOM (same window): sharpe={only.sharpe:.2f}  "
        f"cagr={only.cagr:.2%}  max_dd={only.max_drawdown:.2%}"
    )

    # Walk-forward on the panel — share the same accounting as above
    n = len(panel)
    folds = []
    min_train = int(n * 0.4)
    fold_len = (n - min_train) // 5
    for k in range(5):
        train_end = min_train + k * fold_len
        test_end = train_end + fold_len if k < 4 else n
        if test_end - train_end < 30:
            continue
        seg = panel.iloc[:test_end]
        w_seg = strat.target_weights(seg).shift(1).fillna(0.0)
        rets_seg = seg.pct_change().fillna(0.0)
        gross_seg = (w_seg * rets_seg).sum(axis=1)
        delta_seg = w_seg.diff().abs().fillna(w_seg.abs())
        fees_seg = (delta_seg * fees_bps / 10_000.0).sum(axis=1)
        net_seg = gross_seg - fees_seg
        eq_seg = (1.0 + net_seg).cumprod()
        oos = eq_seg.iloc[train_end:test_end]
        oos_r = oos.pct_change().dropna()
        sharpe = oos_r.mean() / oos_r.std() * np.sqrt(252) if oos_r.std() > 0 else 0.0
        peak = oos.cummax()
        dd = (oos / peak - 1.0).min()
        folds.append(
            {
                "fold": k,
                "oos_start": str(panel.index[train_end].date()),
                "oos_end": str(panel.index[test_end - 1].date()),
                "oos_sharpe": float(sharpe),
                "oos_max_dd": float(dd),
            }
        )
    wf = pd.DataFrame(folds)
    print("\n  5-fold expanding walk-forward (panel):")
    print(wf.to_string(index=False))
    if not wf.empty:
        print(f"  median OOS Sharpe: {wf['oos_sharpe'].median():.2f}")
        print(f"  mean   OOS Sharpe: {wf['oos_sharpe'].mean():.2f}")


# ---------------------------------------------------------------------------
# 3. Correlation matrix vs existing strategies on USEQ daily returns.
# ---------------------------------------------------------------------------


def _equity_from_signal_strategy(
    bars: pd.DataFrame, strat: object, fees_bps: float, periods_per_year: int
) -> pd.Series:
    """Run an entries/exits Strategy and return its equity curve.

    Uses manual P&L accounting matching ``run_tsmom`` (causal w shift +
    per-bar fees on |delta_w|), so the resulting equity is directly
    comparable to the TSMOM curve.
    """
    close = bars.set_index("ts")["close"].astype(float)
    sig = strat.signals(bars)  # type: ignore[attr-defined]
    entries = sig.long_entries.to_numpy()
    exits = sig.long_exits.to_numpy()
    n = len(close)
    state = np.zeros(n)
    pos = 0
    for t in range(n):
        if exits[t]:
            pos = 0
        if entries[t]:
            pos = 1
        state[t] = pos
    w = pd.Series(state, index=close.index)
    w = w.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)
    gross = w * rets
    turnover = w.diff().abs().fillna(w.abs())
    fees = turnover * fees_bps / 10_000.0
    net = gross - fees
    equity = (1.0 + net).cumprod()
    return equity


def _equity_from_portfolio_strategy(
    bars: pd.DataFrame, strat: object, fees_bps: float, label: str = "X"
) -> pd.Series:
    """Run a PortfolioStrategy on a single-asset panel and return equity."""
    close = bars.set_index("ts")["close"].astype(float)
    panel = close.to_frame(label)
    w_raw = strat.target_weights(panel)[label]  # type: ignore[attr-defined]
    w = w_raw.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)
    gross = w * rets
    turnover = w.diff().abs().fillna(w.abs())
    fees = turnover * fees_bps / 10_000.0
    net = gross - fees
    return (1.0 + net).cumprod()


def correlation_matrix_useq() -> None:
    print("\n" + "=" * 78)
    print("Daily-return correlation matrix vs existing strategies on USEQ (2010-2025)")
    print("=" * 78)
    useq = fetch_useq()
    bars = slice_window(useq, "2010-01-01", "2025-12-19")

    # TSMOM equity
    ts = run_tsmom(
        bars,
        "USEQ",
        5.0,
        252,
        lookback=252,
        skip=21,
        vol_window=60,
        target_vol=0.15,
        rebalance_days=21,
    ).equity
    # Buy-and-hold
    bh = buy_and_hold(bars, 252).equity
    # SMA crossover (Signal strategy)
    sma = _equity_from_signal_strategy(bars, SmaCrossover(fast=50, slow=200), 5.0, 252)
    # Donchian trend-following (PortfolioStrategy on single asset)
    trend = _equity_from_portfolio_strategy(
        bars, TrendFollowing(entry_lookback=20, exit_lookback=10), 5.0, label="USEQ"
    )
    # BB mean-reversion (Signal strategy)
    bbrev = _equity_from_signal_strategy(
        bars,
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
        5.0,
        252,
    )

    df = pd.DataFrame(
        {
            "tsmom": ts,
            "buy_hold": bh,
            "sma_50_200": sma,
            "donchian_20_10": trend,
            "bb_rev_20_2_200_10": bbrev,
        }
    )
    daily = df.pct_change().dropna()
    print("\n  Pearson correlation of daily returns:")
    print(daily.corr().round(3).to_string())
    print("\n  Full-sample Sharpes (for context):")
    for col in df.columns:
        rets = df[col].pct_change().dropna()
        sh = rets.mean() / rets.std() * np.sqrt(252) if rets.std() > 0 else 0.0
        peak = df[col].cummax()
        dd = (df[col] / peak - 1.0).min()
        print(f"    {col:24s}  sharpe={sh:6.2f}  max_dd={dd:7.2%}")


# ---------------------------------------------------------------------------


if __name__ == "__main__":
    long_history_useq()
    multi_asset_traditional()
    correlation_matrix_useq()
