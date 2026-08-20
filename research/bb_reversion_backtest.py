"""Validation harness for BBReversion: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing trend strategies.

Acceptance criteria reminder (per task spec — at least one must hold):
  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Usage::

    uv run python research/bb_reversion_backtest.py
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
sys.path.insert(
    0, str(Path(__file__).resolve().parents[1])
)  # make `research.strategies` importable

from data_loader import fetch_coin, fetch_vix, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.sma_crossover import SmaCrossover
from research.strategies.bb_reversion import BBReversion

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester. We avoid vectorbt here so we can
# run thousands of (param x symbol x window) cells without per-call overhead.
# Logic: stay flat until first long_entry, hold at 1.0 weight until next
# long_exit, then flat. Apply per-trade fee on each side (long_entries -> buy,
# long_exits -> sell). Fully causal: weights at t are based on signals up to
# t, executed at close of t+1.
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

    # Convert events → state: 1 = long, 0 = flat. Entry priority on ties.
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries.iloc[t]:
            cur = 1.0
        elif long_exits.iloc[t]:
            cur = 0.0
        state[t] = cur

    # Causal exec shift: decision at t executes at t+1.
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
# We do *not* tune parameters in-sample. The whole point of BBReversion is
# that its three knobs (BB window, std mult, trend window) are literature
# defaults: 20/2.0/200. Walk-forward is here to prove the strategy is not
# regime-dependent, not to search for the best params.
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
    """Expanding-window walk-forward.

    Fold i:  train = bars[:cut_i],  test = bars[cut_i : cut_{i+1}].
    cut points are evenly spaced from ``min_train`` to ``len(bars)``.

    There is no parameter tuning between folds — BBReversion has a fixed,
    literature-default config — so this is purely a stability check on
    *time-period robustness*, not on overfit. A strategy whose OOS Sharpe
    is positive across every fold is structurally robust; one whose OOS
    Sharpe is positive only because the 70/30 cut happened to land in a
    favorable regime is not.
    """
    n = len(bars)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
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
# Run BBReversion across a 3x3 grid around the literature-default centre
# (bb_window 15/20/25, trend 100/200/300) and check that Sharpe is stable
# (max - min within 30% of the mean of the central neighbourhood).
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    bb_grid = [10, 15, 20, 25, 30]
    trend_grid = [100, 150, 200, 250]
    out = []
    for bw in bb_grid:
        row: dict[str, float] = {"bb_window": float(bw)}
        for tw in trend_grid:
            strat = BBReversion(bb_window=bw, trend_window=tw, max_hold=10)
            r = run(bars, strat, fees_bps, ppy)
            row[f"trend_{tw}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("bb_window")


# ---------------------------------------------------------------------------
# Regime breakdown.
# Slice the equity curve into named sub-periods and compute Sharpe / MaxDD /
# total return per slice. The chosen periods correspond to known macro
# regimes for both equities and crypto.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025 cycle high": ("2025-01-01", "2025-12-31"),
    "2026 YTD": ("2026-01-01", "2026-12-31"),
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
# Correlation against existing strategies. We compare daily-return series of
# BBReversion against SmaCrossover (the simplest momentum baseline) and
# TrendFollowing (Donchian breakout). All three are run on the same bar
# panel; equity curves indexed on ts.
# TrendFollowing is a PortfolioStrategy so we wrap a single-asset adapter
# below.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Adapt the multi-asset Donchian TrendFollowing to a 1-asset bar frame
    so we can run it side-by-side with BBReversion / SmaCrossover under the
    common ``equity_curve_from_signal`` harness."""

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
        f"\n[{label}]  rows={len(bars)}  range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}"
    )

    base = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample BBReversion(20/2.0/200/h10):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: BBReversion(20, 2.0, 200, max_hold=10),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    # Expanding-window: 5 contiguous OOS folds. No parameter tuning between
    # folds. A robust strategy clears 0 in most folds; one whose 70/30
    # number is regime-luck shows it here.
    folds = expanding_walk_forward(
        bars,
        lambda: BBReversion(20, 2.0, 200, max_hold=10),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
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
        f"  param-grid Sharpe (5x4):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
    bh = bars.set_index("ts")["close"]
    bh_eq = bh / bh.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "BBReversion": full.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"SMA Sharpe={sma.sharpe:5.2f}  Donchian Sharpe={don.sharpe:5.2f}  "
        f"BuyHold Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    vix = slice_window(fetch_vix(), "2019-01-01", "2026-04-30")

    # Crypto: 365-day calendar, fees 10 bps each side.
    # VIX (US-listed): 252-day calendar, fees 5 bps each side.
    header("BTC / 2019-2026 / fees=10 bps / 365 ppy")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365)

    header("ETH / 2019-2026 / fees=10 bps / 365 ppy")
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365)

    header("VIX / 2019-2026 / fees=5 bps / 252 ppy  (US-listed mean-reverting index)")
    vix_res = evaluate("VIX", vix, fees_bps=5.0, ppy=252)

    # ------------------------------------------------------------------
    # Aggregate scoring vs the task's acceptance criteria.
    # ------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY")
    for r in (btc_res, eth_res, vix_res):
        avg_corr = r["corr"].loc["BBReversion", ["SmaCrossover", "Donchian"]].abs().mean()  # type: ignore[index]
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        print(
            f"  {r['label']:5s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"|corr w/ trend|_avg={avg_corr:.2f}"
        )


if __name__ == "__main__":
    main()
