"""Validation harness for TurnOfMonth: walk-forward OOS, parameter
stability, regime breakdown, and correlation against existing
strategies on traditional-market US equities (SPY, AAPL, MSFT, JPM,
QQQ, IWM, XLF, XLE) plus optional crypto cross-checks.

Acceptance criteria reminder (per task spec — at least one must hold
on a *traditional-market* instrument):

  1. OOS Sharpe >= 1.0, Max DD <= 30 %, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Crypto numbers are appended as supporting evidence only; per the
task brief, they cannot themselves justify acceptance.

Usage::

    uv run python research/tom_backtest.py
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

from data_loader import fetch_brownbear, fetch_coin, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.tom import TurnOfMonth

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester. Replicated from
# bb_reversion_backtest.py to keep this script self-contained; both files
# share the same causal-execution convention (decision at t executes at t+1)
# and a per-trade fee model.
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
# Walk-forward / OOS.
# TOM has only two integer knobs and they map to a literature default
# (1 / 4). We walk-forward to prove the strategy's exposure schedule
# delivers in *every* sub-period, not to search for parameters.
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
    """Expanding-window walk-forward over disjoint OOS folds."""
    n = len(bars)
    if n < min_train + n_folds * 21:
        raise ValueError(f"need at least {min_train + n_folds * 21} bars; got {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = bars.iloc[a:b].reset_index(drop=True)
        if len(sub) < 21:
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
# A 4x4 grid around the Lakonishok-Smidt centre (1, 4). For TOM the
# expected behaviour is monotone-ish (more days = closer to buy-and-hold,
# fewer days = closer to cash). What we want from this sweep is that the
# Sharpe at the (1, 4) centre is NOT a fragile peak surrounded by garbage.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    before_grid = [0, 1, 2, 3]
    after_grid = [2, 3, 4, 5]
    out = []
    for b in before_grid:
        row: dict[str, float] = {"days_before_eom": float(b)}
        for a in after_grid:
            strat = TurnOfMonth(days_before_eom=b, days_after_bom=a)
            r = run(bars, strat, fees_bps, ppy)
            row[f"after_{a}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("days_before_eom")


# ---------------------------------------------------------------------------
# Regime breakdown. Sub-periods chosen to capture the major macro shifts of
# the brownbear data window (2019-2025).
# ---------------------------------------------------------------------------

REGIMES = {
    "2019 late-cycle calm": ("2019-01-02", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear (rates)": ("2022-01-01", "2022-12-31"),
    "2023-2024 AI rally": ("2023-01-01", "2024-12-31"),
    "2025 tariff vol": ("2025-01-01", "2025-12-31"),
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
# Correlation vs existing strategies.
# TrendFollowing is a PortfolioStrategy; reuse the single-asset Donchian
# adapter from bb_reversion_backtest.py so we are comparing apples to apples
# on the same bar panel.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Single-asset Donchian breakout: long when close > rolling-N high,
    exit on rolling-M low. Same construction as the wrapper in
    bb_reversion_backtest.py."""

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


def buy_and_hold_equity(bars: pd.DataFrame) -> pd.Series:
    """Pure long buy-and-hold reference curve aligned to bars' ts."""
    close = bars["close"].astype(float).reset_index(drop=True)
    eq = 10_000.0 * close / close.iloc[0]
    return pd.Series(eq.to_numpy(), index=bars["ts"].reset_index(drop=True))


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

    base = TurnOfMonth(days_before_eom=1, days_after_bom=4)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample TOM(b1, a4):  Sharpe={full.sharpe:5.2f}  "
        f"CAGR={full.cagr:6.2%}  MaxDD={full.max_dd:6.2%}  "
        f"TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(days_before_eom=1, days_after_bom=4),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(days_before_eom=1, days_after_bom=4),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=252,
    )
    print("\n  expanding-window OOS folds:")
    print(folds.to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy)
    print("\n  parameter-stability grid (Sharpe; rows=days_before_eom, cols=days_after_bom):")
    print(grid.to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("\n  regime breakdown (TOM b1/a4):")
    print(regimes.to_string())

    return {
        "full": full,
        "train": train,
        "test": test,
        "folds": folds,
        "grid": grid,
        "regimes": regimes,
    }


def correlation_block(bars: pd.DataFrame, fees_bps: float, ppy: int, label: str) -> pd.DataFrame:
    print(f"\n  [correlation matrix for {label}]")
    tom = run(bars, TurnOfMonth(1, 4), fees_bps, ppy)
    bbr = run(
        bars,
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
        fees_bps,
        ppy,
    )
    smac = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(20, 10), fees_bps, ppy)
    bh = buy_and_hold_equity(bars)
    curves = {
        "TOM": tom.equity,
        "BBReversion": bbr.equity,
        "SmaCrossover": smac.equity,
        "Donchian": don.equity,
        "BuyHold": bh,
    }
    corr = returns_corr_matrix(curves)
    print(corr.round(3).to_string())
    return corr


def main() -> None:
    header("TurnOfMonth — traditional market validation (US equity ETFs + bellwethers)")

    eq_tickers = ["SPY", "QQQ", "IWM", "AAPL", "MSFT", "JPM", "XLF", "XLE"]
    fees_eq_bps = 5.0  # US single-name + ETF realistic
    ppy_eq = 252

    eq_results: dict[str, dict[str, object]] = {}
    for sym in eq_tickers:
        try:
            bars = fetch_brownbear(sym)
        except Exception as e:  # pragma: no cover - depends on remote data
            print(f"\n[{sym}] FETCH FAILED: {e}")
            continue
        bars = slice_window(bars, "2019-01-02", "2025-05-02")
        eq_results[sym] = evaluate(sym, bars, fees_eq_bps, ppy_eq)

    header("Cross-strategy correlation matrices (traditional market)")
    corr_results: dict[str, pd.DataFrame] = {}
    for sym in ("SPY", "QQQ", "AAPL"):
        if sym in eq_results:
            bars = fetch_brownbear(sym)
            bars = slice_window(bars, "2019-01-02", "2025-05-02")
            corr_results[sym] = correlation_block(bars, fees_eq_bps, ppy_eq, sym)

    header("Summary table — traditional market OOS results")
    summary_rows = []
    for sym, res in eq_results.items():
        test = res["test"]
        assert isinstance(test, BTOut)
        full = res["full"]
        assert isinstance(full, BTOut)
        summary_rows.append(
            {
                "symbol": sym,
                "full_sharpe": full.sharpe,
                "full_cagr": full.cagr,
                "full_maxdd": full.max_dd,
                "oos_sharpe": test.sharpe,
                "oos_cagr": test.cagr,
                "oos_maxdd": test.max_dd,
            }
        )
    summary = pd.DataFrame(summary_rows).set_index("symbol")
    print(summary.round(3).to_string())

    # Crypto cross-check (supporting evidence only — not part of the
    # acceptance decision per task brief).
    header("Crypto cross-check — robustness, supporting evidence only")
    fees_cr_bps = 10.0
    ppy_cr = 365
    for sym in ("btc", "eth"):
        try:
            bars = fetch_coin(sym)
        except Exception as e:  # pragma: no cover - depends on remote data
            print(f"\n[{sym}] FETCH FAILED: {e}")
            continue
        bars = slice_window(bars, "2019-01-01", "2025-12-31")
        if len(bars) < 365:
            print(f"\n[{sym}] insufficient bars ({len(bars)})")
            continue
        evaluate(sym, bars, fees_cr_bps, ppy_cr)


if __name__ == "__main__":
    main()
