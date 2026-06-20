"""Validation harness for TurnOfMonth seasonality.

Decides acceptance per task spec (at least one must hold on traditional
markets):
  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability across grid.
  2. Equity-curve correlation < 0.4 vs existing strategies (diversifies).
  3. Strong regime sub-period performance with clean economic story.

Markets in scope (per the 2026-06-20 task discipline):
  - Primary (counts for acceptance): SPY, AAPL, EUR/USD, USD/JPY.
  - Crypto cross-check only (does NOT count for acceptance): BTC, ETH.

Costs:
  - US equity: 5 bps round-trip.
  - Forex:     2 bps round-trip.
  - Crypto:   10 bps round-trip.

Run::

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

from data_loader import fetch_aapl, fetch_coin, fetch_forex, fetch_spy, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Close-to-close backtest. Stays flat until first long_entry, holds at 1.0
# weight until next long_exit, then flat. Per-trade fee on each side.
# Causal exec: signal at t executes at close of t+1.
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


def buy_and_hold(bars: pd.DataFrame, init_cash: float = 10_000.0) -> pd.Series:
    close = bars["close"].astype(float).reset_index(drop=True)
    rets = close.pct_change().fillna(0.0).to_numpy()
    eq = init_cash * np.cumprod(1.0 + rets)
    return pd.Series(eq, index=bars["ts"].reset_index(drop=True))


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run(bars: pd.DataFrame, strat: Strategy, fees_bps: float, ppy: int) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    return BTOut(eq, m.sharpe, m.cagr, m.max_drawdown, m.total_return, m.sortino)


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation. TurnOfMonth has no asset-fit parameters --
# (days_before, days_after) are calendar choices, not tunable knobs -- so
# walk-forward here is purely a time-period robustness check, not a search.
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
    """Expanding-window walk-forward: fold i tests on bars[cut_i : cut_{i+1}].
    No parameter tuning between folds (TOM is fixed by calendar).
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
# Parameter robustness sweep over (days_before, days_after). The
# literature-default centre is (1, 3). We sweep a 3x4 neighbourhood and
# require Sharpe to be stable inside it.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    before_grid = [1, 2, 3]
    after_grid = [2, 3, 4, 5]
    rows = []
    for db in before_grid:
        row: dict[str, float] = {"days_before": float(db)}
        for da in after_grid:
            r = run(bars, TurnOfMonth(days_before=db, days_after=da), fees_bps, ppy)
            row[f"after_{da}"] = r.sharpe
        rows.append(row)
    return pd.DataFrame(rows).set_index("days_before")


# ---------------------------------------------------------------------------
# Regime breakdown. Slices the equity curve into known macro sub-periods.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear / hikes": ("2022-01-01", "2022-12-31"),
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
# Correlation matrix vs existing strategies. We re-use the SingleAssetTrend
# adapter and run BBReversion, SmaCrossover, and a buy-and-hold baseline
# on the same bars. All curves are re-indexed on ts before correlation.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Donchian breakout, single-asset adapter (mirrors the multi-asset
    TrendFollowing strategy's logic on a 1-asset frame). Imported into the
    correlation panel because the multi-asset version operates on a wide
    DataFrame and we need a 1-asset comparator here."""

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
    *,
    crypto_cross_check: bool = False,
) -> dict[str, object]:
    tag = " [CROSS-CHECK ONLY]" if crypto_cross_check else ""
    print(
        f"\n[{label}]{tag}  rows={len(bars)}  "
        f"range={bars.ts.iloc[0].date()}->{bars.ts.iloc[-1].date()}"
    )

    base = TurnOfMonth(days_before=1, days_after=3)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample TurnOfMonth(1,3):    "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(days_before=1, days_after=3),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(days_before=1, days_after=3),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds -- {pos_folds}/{len(folds)} "
        f"with Sharpe > 0; mean Sharpe = {folds['sharpe'].mean():.2f}, "
        f"median Sharpe = {folds['sharpe'].median():.2f}"
    )
    print(folds.to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy)
    print("\n  param grid (Sharpe, default = days_before=1, days_after=3):")
    print(grid.round(2).to_string())
    center = grid.loc[1.0, "after_3"]
    nearest = [
        grid.loc[1.0, "after_2"],
        grid.loc[1.0, "after_4"],
        grid.loc[2.0, "after_3"],
    ]
    spread = max(abs(center - x) for x in nearest)
    rel = spread / (abs(center) + 1e-9)
    print(
        f"  param stability:  centre={center:.2f}, neighbour spread={spread:.2f} "
        f"({rel * 100:.0f}% of |centre|)"
    )

    regs = regime_breakdown(full.equity, ppy)
    print("\n  regime breakdown:")
    print(regs.round(3).to_string())

    return {
        "label": label,
        "crypto_cross_check": crypto_cross_check,
        "full": full,
        "oos": test,
        "is": train,
        "folds": folds,
        "grid": grid,
        "regimes": regs,
    }


def correlation_panel(label: str, bars: pd.DataFrame, fees_bps: float) -> None:
    """Daily-return correlation matrix vs the relevant existing strategies."""
    print(f"\n  [{label}] daily-return correlation vs existing strategies:")
    curves = {
        "TurnOfMonth": equity_curve_from_signal(
            bars, TurnOfMonth(days_before=1, days_after=3).signals(bars), fees_bps
        ),
        "SmaCrossover": equity_curve_from_signal(
            bars, SmaCrossover(fast=20, slow=50).signals(bars), fees_bps
        ),
        "BBReversion": equity_curve_from_signal(
            bars,
            BBReversion(bb_window=20, trend_window=200, max_hold=10).signals(bars),
            fees_bps,
        ),
        "Donchian": equity_curve_from_signal(
            bars,
            SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10).signals(bars),
            fees_bps,
        ),
        "BuyHold": buy_and_hold(bars),
    }
    corr = returns_corr_matrix(curves)
    print(corr.round(3).to_string())
    others = ["SmaCrossover", "BBReversion", "Donchian"]
    abs_corr = corr.loc["TurnOfMonth", others].abs().mean()
    print(f"  mean |corr(TOM, signal-strategies)| = {abs_corr:.3f}")


def main() -> None:
    header("TurnOfMonth seasonality -- full validation")

    # ------------- Traditional markets (primary acceptance) -------------
    header("Primary markets (US equity + FX)")

    spy = slice_window(fetch_spy(), "2003-01-01", "2026-04-30")
    spy_summary = evaluate("SPY", spy, fees_bps=5.0, ppy=252)
    correlation_panel("SPY", spy, fees_bps=5.0)

    aapl = slice_window(fetch_aapl(), "2003-01-01", "2024-11-30")
    aapl_summary = evaluate("AAPL", aapl, fees_bps=5.0, ppy=252)
    correlation_panel("AAPL", aapl, fees_bps=5.0)

    eur = slice_window(fetch_forex("EURUSD"), "2013-01-01", "2022-03-31")
    eur_summary = evaluate("EUR/USD", eur, fees_bps=2.0, ppy=252)
    correlation_panel("EUR/USD", eur, fees_bps=2.0)

    jpy = slice_window(fetch_forex("USDJPY"), "2013-01-01", "2022-03-31")
    jpy_summary = evaluate("USD/JPY", jpy, fees_bps=2.0, ppy=252)
    correlation_panel("USD/JPY", jpy, fees_bps=2.0)

    # ------------- Crypto cross-check (NOT for acceptance) --------------
    header("Crypto cross-check (NOT counted for acceptance)")

    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    btc_summary = evaluate("BTC", btc, fees_bps=10.0, ppy=365, crypto_cross_check=True)
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    eth_summary = evaluate("ETH", eth, fees_bps=10.0, ppy=365, crypto_cross_check=True)

    # ------------- Acceptance summary -----------------------------------
    header("Acceptance summary (traditional markets only)")
    rows = []
    for s in (spy_summary, aapl_summary, eur_summary, jpy_summary):
        oos = s["oos"]
        full = s["full"]
        rows.append(
            {
                "market": s["label"],
                "OOS Sharpe": round(oos.sharpe, 2),
                "OOS MaxDD": f"{oos.max_dd:.1%}",
                "OOS CAGR": f"{oos.cagr:.1%}",
                "full Sharpe": round(full.sharpe, 2),
                "full MaxDD": f"{full.max_dd:.1%}",
            }
        )
    summary_df = pd.DataFrame(rows).set_index("market")
    print(summary_df.to_string())

    print()
    print("Crypto cross-check (informational only):")
    rows_c = []
    for s in (btc_summary, eth_summary):
        oos = s["oos"]
        rows_c.append(
            {
                "market": s["label"],
                "OOS Sharpe": round(oos.sharpe, 2),
                "OOS MaxDD": f"{oos.max_dd:.1%}",
                "OOS CAGR": f"{oos.cagr:.1%}",
            }
        )
    print(pd.DataFrame(rows_c).set_index("market").to_string())


if __name__ == "__main__":
    main()
