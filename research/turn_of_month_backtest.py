"""Validation harness for TurnOfMonth: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing strategies.

Acceptance criteria reminder (per task spec — at least one must hold on a
*traditional market* anchor):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Usage::

    uv run python research/turn_of_month_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import (
    fetch_coin,
    fetch_fx_daily,
    fetch_lean_daily,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester. Same harness shape as
# research/bb_reversion_backtest.py — keeps results comparable.
# ---------------------------------------------------------------------------


def equity_curve_from_signal(
    bars: pd.DataFrame,
    sig: Signal,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    long_entries = sig.long_entries.reset_index(drop=True).astype(bool)
    long_exits = sig.long_exits.reset_index(drop=True).astype(bool)

    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries.iloc[t]:
            cur = 1.0
        elif long_exits.iloc[t]:
            cur = 0.0
        state[t] = cur

    # Causal exec: decision at t executes at t+1.
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]

    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight * rets
    fee = fees_bps / 1e4
    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * np.cumprod(1.0 + net)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    periods_per_year: int,
) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=periods_per_year)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation.
# Parameters are *fixed* at the McConnell-Xu (2008) literature default
# (n_end=4, n_start=3). Walk-forward is here to prove time-period
# robustness, not parameter robustness.
# ---------------------------------------------------------------------------


def walk_forward_oos(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(bars)
    cut = int(n * train_frac)
    train = bars.iloc[:cut].reset_index(drop=True)
    test = bars.iloc[cut:].reset_index(drop=True)
    return (
        run(train, make_strat(), fees_bps, ppy),
        run(test, make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    """Expanding-window walk-forward across ``n_folds`` contiguous OOS slices."""
    n = len(bars)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars, got {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = bars.iloc[a:b].reset_index(drop=True)
        if len(sub) < 30:
            continue
        r = run(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.ts.iloc[0].date(),
                "end": sub.ts.iloc[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter grid: 5x5 sweep around the literature default.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    end_grid = [2, 3, 4, 5, 6]
    start_grid = [1, 2, 3, 4, 5]
    out = []
    for ne in end_grid:
        row: dict[str, float] = {"n_end": float(ne)}
        for ns in start_grid:
            r = run(bars, TurnOfMonth(n_end=ne, n_start=ns), fees_bps, ppy)
            row[f"start_{ns}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("n_end")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "1998-2001 dot-com": ("1998-01-01", "2001-12-31"),
    "2002-2007 expansion": ("2002-01-01", "2007-12-31"),
    "2008-2009 GFC": ("2008-01-01", "2009-12-31"),
    "2010-2014 ZIRP rally": ("2010-01-01", "2014-12-31"),
    "2015-2019 mid-cycle": ("2015-01-01", "2019-12-31"),
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 stim bull": ("2021-01-01", "2021-12-31"),
    "2022 hike bear": ("2022-01-01", "2022-12-31"),
    "2023-2025 recovery": ("2023-01-01", "2025-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= ss) & (eq.index <= ee)]
        if len(sub) < 20:
            rows.append(
                {
                    "regime": name,
                    "sharpe": np.nan,
                    "tot_ret": np.nan,
                    "max_dd": np.nan,
                    "n": len(sub),
                }
            )
            continue
        m = compute_metrics(sub, periods_per_year=ppy)
        rows.append(
            {
                "regime": name,
                "sharpe": m.sharpe,
                "tot_ret": m.total_return,
                "max_dd": m.max_drawdown,
                "n": len(sub),
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Correlation against existing strategies. Same baselines as bb_reversion's
# harness (SmaCrossover, BBReversion, Donchian, BuyHold) so the matrices line up.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Adapt the multi-asset Donchian TrendFollowing to a 1-asset bar frame."""

    def __init__(self, entry_lookback: int = 20, exit_lookback: int = 10) -> None:
        self.entry_lookback = entry_lookback
        self.exit_lookback = exit_lookback
        self.name = f"donchian_{entry_lookback}_{exit_lookback}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        roll_hi = close.rolling(self.entry_lookback).max().shift(1)
        roll_lo = close.rolling(self.exit_lookback).min().shift(1)
        entry = (close > roll_hi).fillna(False)
        exit_ = (close < roll_lo).fillna(False)
        return Signal(
            long_entries=entry.reset_index(drop=True),
            long_exits=exit_.reset_index(drop=True),
        )


class BuyHold(Strategy):
    """Always-long baseline. First bar is a single entry; no exits."""

    name = "buyhold"

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        entries = pd.Series([True] + [False] * (n - 1), index=bars.index, dtype=bool)
        exits = pd.Series([False] * n, index=bars.index, dtype=bool)
        return Signal(long_entries=entries, long_exits=exits)


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def header(text: str) -> None:
    print(f"\n{'=' * 78}\n{text}\n{'=' * 78}")


def evaluate(
    label: str,
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}"
    )

    base = TurnOfMonth(n_end=4, n_start=3)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample TurnOfMonth(4-end, 3-start):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(n_end=4, n_start=3),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(n_end=4, n_start=3),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean={folds['sharpe'].mean():.2f}, median={folds['sharpe'].median():.2f}"
    )
    print(folds.to_string(float_format="%.3f"))

    print("\n  parameter sweep Sharpe (full sample):")
    print(param_grid_sharpe(bars, fees_bps, ppy).to_string(float_format="%.3f"))

    print("\n  regime breakdown (default params, full sample):")
    regimes = regime_breakdown(full.equity, ppy)
    print(regimes.to_string(float_format="%.3f"))

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "folds": folds,
        "regimes": regimes,
    }


def correlation_panel(label: str, bars: pd.DataFrame, fees_bps: float, ppy: int) -> None:
    """Compute daily-return correlation between TurnOfMonth and the
    canonical baseline strategies on the same bars panel."""
    curves: dict[str, pd.Series] = {}
    for name, strat in [
        ("TurnOfMonth", TurnOfMonth(n_end=4, n_start=3)),
        ("SmaCrossover", SmaCrossover(fast=20, slow=50)),
        ("BBReversion", BBReversion(bb_window=20, trend_window=200, max_hold=10)),
        ("Donchian", SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10)),
        ("BuyHold", BuyHold()),
    ]:
        r = run(bars, strat, fees_bps, ppy)
        curves[name] = r.equity
    cm = returns_corr_matrix(curves)
    print(f"\n  daily-return correlation matrix on {label}:")
    print(cm.to_string(float_format="%.3f"))
    diag_off = cm.loc["TurnOfMonth", ["SmaCrossover", "BBReversion", "Donchian"]]
    print(
        "  |TurnOfMonth corr| vs (Sma, BB, Donchian): "
        f"{diag_off.abs().mean():.3f}  (criterion 2 hurdle: < 0.4)"
    )


def main() -> None:
    header("TurnOfMonth — primary anchor: US equities (Lean SPY/QQQ/IWM 1998-2021)")

    spy = fetch_lean_daily("SPY")
    qqq = fetch_lean_daily("QQQ")
    iwm = fetch_lean_daily("IWM")

    # We trim the very first weeks of each ETF's history (early IWM has
    # extremely thin volume; QQQ has the 2000 unit-quote step). Anchor at
    # 2000-01-01 for SPY, 2001 for QQQ, 2001 for IWM so the regime tags
    # have enough bars to evaluate.
    spy = slice_window(spy, "2000-01-01")
    qqq = slice_window(qqq, "2001-01-01")
    iwm = slice_window(iwm, "2001-01-01")

    eq_results = []
    for label, bars in [("SPY", spy), ("QQQ", qqq), ("IWM", iwm)]:
        eq_results.append(evaluate(label, bars, fees_bps=5.0, ppy=252))
        correlation_panel(label, bars, fees_bps=5.0, ppy=252)

    header("TurnOfMonth — second anchor: FX (EURUSD, USDJPY, 2013-2022)")
    eur = fetch_fx_daily("EURUSD")
    jpy = fetch_fx_daily("USDJPY")
    eur = slice_window(eur, "2013-01-01")
    jpy = slice_window(jpy, "2013-01-01")
    fx_results = []
    for label, bars in [("EURUSD", eur), ("USDJPY", jpy)]:
        fx_results.append(evaluate(label, bars, fees_bps=2.0, ppy=252))
        correlation_panel(label, bars, fees_bps=2.0, ppy=252)

    header("TurnOfMonth — crypto cross-validation (NOT in the acceptance table)")
    btc = fetch_coin("btc")
    eth = fetch_coin("eth")
    btc = slice_window(btc, "2019-01-01", "2026-04-30")
    eth = slice_window(eth, "2019-01-01", "2026-04-30")
    crypto_results = []
    for label, bars in [("BTC", btc), ("ETH", eth)]:
        crypto_results.append(evaluate(label, bars, fees_bps=10.0, ppy=365))
        correlation_panel(label, bars, fees_bps=10.0, ppy=365)

    header("Summary table (traditional anchors)")
    print(
        f"{'Symbol':<10} {'FullSh':>8} {'OOS Sh':>8} {'OOS DD':>8} "
        f"{'OOS CAGR':>10} {'fold +':>8} {'avg fold':>10}"
    )
    for r in eq_results + fx_results:
        f = r["folds"]
        print(
            f"{r['label']:<10} {r['full'].sharpe:>8.2f} "
            f"{r['test'].sharpe:>8.2f} {r['test'].max_dd:>8.2%} "
            f"{r['test'].cagr:>10.2%} "
            f"{int((f['sharpe'] > 0).sum())}/{len(f):<6} "
            f"{f['sharpe'].mean():>10.2f}"
        )

    header("Summary table (crypto cross-check; informational only)")
    print(
        f"{'Symbol':<10} {'FullSh':>8} {'OOS Sh':>8} {'OOS DD':>8} "
        f"{'OOS CAGR':>10} {'fold +':>8} {'avg fold':>10}"
    )
    for r in crypto_results:
        f = r["folds"]
        print(
            f"{r['label']:<10} {r['full'].sharpe:>8.2f} "
            f"{r['test'].sharpe:>8.2f} {r['test'].max_dd:>8.2%} "
            f"{r['test'].cagr:>10.2%} "
            f"{int((f['sharpe'] > 0).sum())}/{len(f):<6} "
            f"{f['sharpe'].mean():>10.2f}"
        )


if __name__ == "__main__":
    main()
