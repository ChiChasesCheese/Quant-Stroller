"""Validation harness for TurnOfMonth (research/turn_of_month.md).

Acceptance criteria (per task spec — at least one must hold):
  1. OOS Sharpe >= 1.0, MaxDD <= 30 %, parameter stability on at least
     one traditional-market symbol.
  2. Equity-curve correlation with the existing strategy lineup < 0.4.
  3. Strong regime sub-period performance with a clean economic story.

Primary validation markets: SPY (S&P 500 total-return proxy) and AAPL —
both traditional US equity. EUR/USD added as a third traditional-market
robustness check. BTC included only as a crypto cross-validation
sample, not as part of the acceptance decision.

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
    fetch_aapl,
    fetch_coin,
    fetch_fx_rate,
    fetch_sp500_total_return,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester. Same shape as bb_reversion's
# harness so the two strategies' results are directly comparable.
# Logic: stay flat until first long_entry, hold at 1.0 weight until next
# long_exit, then flat. Fee per side on each transition.
# Causal exec: weights at t are based on signals up to t, executed via
# the close-to-close return from close[t] -> close[t+1]; we line up with
# vectorbt's "buy at close[t] on entry signal at t" convention.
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

    # Convert events -> state. Entry priority on simultaneous fire (rare).
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries.iloc[t]:
            cur = 1.0
        elif long_exits.iloc[t]:
            cur = 0.0
        state[t] = cur

    # The state at close of t is "I hold during (t, t+1]" -> the return
    # from close[t] to close[t+1] accrues to me. So weight[t+1] = state[t].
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
# Walk-forward evaluation.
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
    """Expanding-window walk-forward, no parameter tuning between folds.

    TOM has only two knobs (last_days, first_days) and we hold them at
    the literature defaults (1, 3). Walk-forward is therefore a check on
    time-period robustness, not on overfit risk.
    """
    n = len(bars)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
    cuts = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows: list[dict[str, float | str]] = []
    for i in range(n_folds):
        lo, hi = int(cuts[i]), int(cuts[i + 1])
        fold = bars.iloc[lo:hi].reset_index(drop=True)
        if len(fold) < 20:
            continue
        out = run(fold, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "fold": i + 1,
                "from": str(fold["ts"].iloc[0].date()),
                "to": str(fold["ts"].iloc[-1].date()),
                "sharpe": out.sharpe,
                "cagr": out.cagr,
                "max_dd": out.max_dd,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Parameter grid (always reported, never used to pick params).
# ---------------------------------------------------------------------------


def param_grid(
    bars: pd.DataFrame,
    last_choices: list[int],
    first_choices: list[int],
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    rows = []
    for last in last_choices:
        for first in first_choices:
            out = run(bars, TurnOfMonth(last_days=last, first_days=first), fees_bps, ppy)
            rows.append(
                {
                    "last_days": last,
                    "first_days": first,
                    "sharpe": out.sharpe,
                    "cagr": out.cagr,
                    "max_dd": out.max_dd,
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Regime breakdown (US-equity centric date ranges).
# ---------------------------------------------------------------------------

REGIMES: dict[str, tuple[str, str]] = {
    "2010-2015 post-GFC recovery": ("2010-01-01", "2015-12-31"),
    "2016-2019 mid-cycle bull": ("2016-01-01", "2019-12-31"),
    "2020 COVID shock": ("2020-01-01", "2020-12-31"),
    "2021 vaccine bull": ("2021-01-01", "2021-12-31"),
    "2022 hike-bear": ("2022-01-01", "2022-12-31"),
    "2023-2025 disinflation rally": ("2023-01-01", "2025-12-31"),
}


def regime_breakdown(
    bars: pd.DataFrame,
    make_strat: Callable[[], Strategy],
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    rows = []
    for label, (start, end) in REGIMES.items():
        sub = slice_window(bars, start, end)
        if len(sub) < 20:
            continue
        out = run(sub, make_strat(), fees_bps, ppy)
        rows.append(
            {
                "regime": label,
                "n_bars": len(sub),
                "sharpe": out.sharpe,
                "cagr": out.cagr,
                "max_dd": out.max_dd,
                "total_return": out.total_return,
            }
        )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Correlation matrix vs existing strategies, on daily returns of equity
# curves. We compare TOM against the two representative price-conditional
# templates the repo already ships: SmaCrossover (trend) and BBReversion
# (regime-conditioned mean reversion). Buy-and-hold (the asset itself)
# is included as a baseline.
# ---------------------------------------------------------------------------


def correlation_matrix(
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> pd.DataFrame:
    eq_tom = run(bars, TurnOfMonth(), fees_bps, ppy).equity
    eq_sma = run(bars, SmaCrossover(fast=50, slow=200), fees_bps, ppy).equity
    eq_bb = run(bars, BBReversion(), fees_bps, ppy).equity
    eq_bh = bars["close"].astype(float).reset_index(drop=True)
    eq_bh.index = bars["ts"].reset_index(drop=True)

    df = pd.DataFrame(
        {
            "TurnOfMonth": eq_tom.pct_change(),
            "SmaCrossover": eq_sma.pct_change(),
            "BBReversion": eq_bb.pct_change(),
            "BuyHold": eq_bh.pct_change(),
        }
    ).dropna()
    return df.corr()


# ---------------------------------------------------------------------------
# Per-market driver: stitch the pieces and pretty-print.
# ---------------------------------------------------------------------------


def evaluate_market(
    name: str,
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
) -> None:
    print(f"\n{'=' * 76}")
    print(
        f"{name}: {len(bars)} bars from {bars['ts'].iloc[0].date()} to "
        f"{bars['ts'].iloc[-1].date()} | costs {fees_bps:.0f} bps/side, "
        f"ppy={ppy}"
    )
    print(f"{'=' * 76}\n")

    full = run(bars, TurnOfMonth(), fees_bps, ppy)
    print(
        f"Full-sample (default TOM 1/3):  sharpe={full.sharpe:.3f}  "
        f"cagr={full.cagr:.2%}  max_dd={full.max_dd:.2%}  "
        f"total_return={full.total_return:.2%}  sortino={full.sortino:.3f}"
    )

    print("\n-- Walk-forward (70/30 train/test) --")
    train, test = walk_forward_oos(bars, TurnOfMonth, 0.7, fees_bps, ppy)
    print(f"  TRAIN: sharpe={train.sharpe:.3f} cagr={train.cagr:.2%} max_dd={train.max_dd:.2%}")
    print(f"  TEST : sharpe={test.sharpe:.3f} cagr={test.cagr:.2%} max_dd={test.max_dd:.2%}")

    print("\n-- Expanding 5-fold walk-forward --")
    wf = expanding_walk_forward(bars, TurnOfMonth, fees_bps, ppy, n_folds=5)
    print(wf.to_string(index=False, float_format=lambda x: f"{x:.3f}"))

    print("\n-- Parameter grid (Sharpe; last_days x first_days) --")
    grid = param_grid(
        bars,
        last_choices=[0, 1, 2, 3],
        first_choices=[1, 2, 3, 4, 5],
        fees_bps=fees_bps,
        ppy=ppy,
    )
    pivot = grid.pivot(index="last_days", columns="first_days", values="sharpe")
    print(pivot.to_string(float_format=lambda x: f"{x:.3f}"))
    default = float(pivot.loc[1, 3])
    max_grid = float(pivot.max().max())
    print(
        f"  default (1,3) Sharpe={default:.3f}; grid max={max_grid:.3f}; "
        f"abs-spread from default: {(max_grid - default):.3f}"
    )

    print("\n-- Regime breakdown --")
    rb = regime_breakdown(bars, TurnOfMonth, fees_bps, ppy)
    if not rb.empty:
        print(rb.to_string(index=False, float_format=lambda x: f"{x:.3f}"))

    print("\n-- Daily-return correlation vs existing strategies --")
    cm = correlation_matrix(bars, fees_bps, ppy)
    print(cm.to_string(float_format=lambda x: f"{x:.3f}"))


def main() -> None:
    # ---------------------------------------------------------------- SPY
    spy_full = fetch_sp500_total_return()
    spy = slice_window(spy_full, "2010-01-01", "2025-12-31")
    evaluate_market("SPY (S&P 500 total-return proxy)", spy, fees_bps=5.0, ppy=252)

    # ---------------------------------------------------------------- AAPL
    aapl_full = fetch_aapl()
    aapl = slice_window(aapl_full, "2010-01-01", "2024-11-29")
    evaluate_market("AAPL", aapl, fees_bps=5.0, ppy=252)

    # ---------------------------------------------------------------- EUR/USD
    # Forex: invert the H.10 "FX per USD" series so a rising series is a
    # strengthening foreign currency (the more intuitive "USD per EUR"
    # quote). 2 bps per side per the task spec.
    eur_raw = fetch_fx_rate("Euro")
    eur = slice_window(eur_raw, "2010-01-01", "2026-05-08").copy()
    eur["close"] = 1.0 / eur["close"]
    eur["open"] = eur["close"]
    eur["high"] = eur["close"]
    eur["low"] = eur["close"]
    evaluate_market("EUR/USD (USD per EUR)", eur, fees_bps=2.0, ppy=252)

    # ---------------------------------------------------------------- BTC (cross-check)
    btc_full = fetch_coin("btc")
    btc = slice_window(btc_full, "2018-01-01", "2026-05-08")
    evaluate_market("BTC (crypto cross-check, not for acceptance)", btc, fees_bps=10.0, ppy=365)


if __name__ == "__main__":
    main()
