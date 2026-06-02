"""Validation harness for VIXPanicReversion: walk-forward OOS, parameter
stability, regime breakdown, correlation against existing strategies.

Acceptance criteria reminder (per task spec — at least one must hold,
**on traditional-market instruments**):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Universe
--------
Primary (traditional-market lock per task spec):
  - SPY, QQQ, IWM (US equity ETFs), AAPL (US single-stock)
  - VIX is the *signal* asset attached to every panel.

Crypto cross-check intentionally **not** performed: VIX is implied
volatility on US equity options and has no economic linkage to crypto
spot prices. Substituting BVIV (Bitcoin volatility index) would be a
different strategy (different signal, different priors) and is left as
a follow-up.

Usage::

    uv run python research/vix_panic_backtest.py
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
    fetch_lean_equity,
    fetch_vix,
    merge_with_vix,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.vix_panic import VIXPanicReversion

# ---------------------------------------------------------------------------
# Same lightweight close-to-close backtester as bb_reversion_backtest.py:
# vectorbt-free so we can run thousands of (param x symbol x window) cells
# without per-call overhead. Logic identical: hold 1.0 weight long while in
# state, flat else, per-trade fee both sides, causal exec shift +1.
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
# Walk-forward.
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
    min_train: int = 252,
) -> pd.DataFrame:
    """Expanding-window walk-forward, no parameter tuning between folds."""
    n = len(bars)
    if n < min_train + n_folds * 60:
        raise ValueError(f"need at least {min_train + n_folds * 60} bars")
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
# Parameter robustness sweep.
# Grid centered around the literature defaults: z_long in {1.0, 1.5, 2.0},
# max_hold in {5, 10, 15}. Stability check: max-min spread vs centre Sharpe.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    z_grid = [1.0, 1.25, 1.5, 1.75, 2.0]
    hold_grid = [5, 7, 10, 15]
    out = []
    for z in z_grid:
        row: dict[str, float] = {"z_long": float(z)}
        for h in hold_grid:
            strat = VIXPanicReversion(vix_window=60, z_long=z, trend_window=200, max_hold=h)
            r = run(bars, strat, fees_bps, ppy)
            row[f"hold_{h}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("z_long")


# ---------------------------------------------------------------------------
# Regime breakdown — US equity history 1998-2021 covers six distinct macro
# regimes. We slice by year/period and compute per-segment Sharpe / MaxDD.
# ---------------------------------------------------------------------------

REGIMES_US = {
    "1998-1999 late dotcom": ("1998-01-01", "1999-12-31"),
    "2000-2002 dotcom bust": ("2000-01-01", "2002-12-31"),
    "2003-2007 housing bull": ("2003-01-01", "2007-09-30"),
    "2008 GFC": ("2007-10-01", "2009-03-31"),
    "2009-2014 recovery": ("2009-04-01", "2014-12-31"),
    "2015-2018 low-vol bull": ("2015-01-01", "2018-12-31"),
    "2019 calm": ("2019-01-01", "2019-12-31"),
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 to 2021-Q1": ("2021-01-01", "2021-03-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES_US.items():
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
# Single-asset adapter so we can run BBReversion / SmaCrossover / Donchian on
# the same panel under our common harness.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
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


def returns_corr_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in curves.items()})
    return rets.corr()


# ---------------------------------------------------------------------------
# Driver.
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
        f"\n[{label}]  rows={len(bars)}  range={bars.ts.iloc[0].date()}->{bars.ts.iloc[-1].date()}"
    )

    base = VIXPanicReversion(vix_window=60, z_long=1.5, z_exit=0.0, trend_window=200, max_hold=10)
    full = run(bars, base, fees_bps, ppy)
    n_entries = int(base.signals(bars).long_entries.sum())
    print(
        f"  full-sample VIXPanic(w60/zl1.5/ze0/t200/h10):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}  "
        f"entries={n_entries}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: VIXPanicReversion(
            vix_window=60, z_long=1.5, z_exit=0.0, trend_window=200, max_hold=10
        ),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: VIXPanicReversion(
            vix_window=60, z_long=1.5, z_exit=0.0, trend_window=200, max_hold=10
        ),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=252,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (5 z_long x 4 max_hold):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    # Centre-neighbourhood stability check per task spec.
    # Centre: z_long=1.5, max_hold=10. Neighbours: 1.25/1.75 x 7/15.
    centre = grid.loc[1.5, "hold_10"]
    neighbours = [
        grid.loc[1.25, "hold_7"],
        grid.loc[1.25, "hold_10"],
        grid.loc[1.25, "hold_15"],
        grid.loc[1.5, "hold_7"],
        grid.loc[1.5, "hold_15"],
        grid.loc[1.75, "hold_7"],
        grid.loc[1.75, "hold_10"],
        grid.loc[1.75, "hold_15"],
    ]
    nb_min, nb_max = float(np.min(neighbours)), float(np.max(neighbours))
    nb_spread = (nb_max - nb_min) / abs(centre) * 100 if centre != 0 else float("inf")
    print(
        f"  centre cell Sharpe={centre:5.2f}  "
        f"neighbour [min,max]=[{nb_min:5.2f},{nb_max:5.2f}]  "
        f"spread={nb_spread:5.0f}% of centre"
    )

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
    bb = run(bars, BBReversion(bb_window=20, trend_window=200, max_hold=10), fees_bps, ppy)
    bh = bars.set_index("ts")["close"]
    bh_eq = bh / bh.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "VIXPanic": full.equity,
            "BBReversion": bb.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"BB={bb.sharpe:5.2f}  SMA={sma.sharpe:5.2f}  "
        f"Donchian={don.sharpe:5.2f}  "
        f"BuyHold={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "folds": folds,
        "regimes": regimes,
        "corr": corr,
        "centre": centre,
        "nb_spread_pct": nb_spread,
        "n_entries": n_entries,
    }


def main() -> None:
    vix = fetch_vix()

    # Primary US equity universe.
    panels: dict[str, pd.DataFrame] = {}
    for sym in ("spy", "qqq", "iwm", "aapl"):
        eq = fetch_lean_equity(sym)
        eq = slice_window(eq, "1998-01-01", "2021-03-31")
        panels[sym.upper()] = merge_with_vix(eq, vix)

    results = {}
    for label, bars in panels.items():
        header(f"{label} / fees=5 bps / 252 ppy / signal=VIX")
        results[label] = evaluate(label, bars, fees_bps=5.0, ppy=252)

    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets)")
    print(
        f"{'Label':<8} {'OOS Sharpe':>12} {'OOS MaxDD':>11} {'|corr|_max':>11} "
        f"{'param_spread':>14} {'pos folds':>10}"
    )
    for label, r in results.items():
        avg_corr_max = (
            r["corr"]  # type: ignore[index]
            .loc["VIXPanic", ["BBReversion", "SmaCrossover", "Donchian"]]
            .abs()
            .max()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        pos = int((r["folds"]["sharpe"] > 0).sum())  # type: ignore[index]
        nfolds = len(r["folds"])  # type: ignore[arg-type]
        nb_spread = r["nb_spread_pct"]
        print(
            f"{label:<8} {oos_sharpe:>+12.2f} {oos_dd:>+11.2%} {avg_corr_max:>11.2f} "
            f"{nb_spread:>13.0f}% {pos:>4d}/{nfolds:<4d}"
        )

    print(
        "\nDecision rule (any one passes => strategy accepted):\n"
        "  (1) OOS Sharpe >= 1.0 AND OOS MaxDD <= 30% AND neighbour spread <= 30%\n"
        "  (2) max |corr| with existing strategies < 0.4\n"
        "  (3) strong regime-specific performance with clean economic story"
    )


if __name__ == "__main__":
    main()
