"""Validation harness for TurnOfMonth: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing strategies.

Per-market truth tables and the final acceptance-criteria summary are
written to stdout. The harness re-uses the close-to-close backtester from
``bb_reversion_backtest.py`` (avoiding vectorbt's per-call overhead so
grid sweeps stay snappy).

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
    fetch_observable_aapl,
    fetch_spy,
    fetch_stocknet,
    fetch_vix,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Close-to-close backtest harness (same shape as bb_reversion_backtest.py).
# Stay flat until first long_entry, hold at 1.0 weight until next long_exit.
# Per-side fee on entry/exit. Decision at t executes at t+1 to enforce
# causality.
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


def buy_hold(bars: pd.DataFrame, fees_bps: float, ppy: int) -> BTOut:
    """Always-long benchmark."""
    n = len(bars)
    sig = Signal(
        long_entries=pd.Series([True] + [False] * (n - 1)),
        long_exits=pd.Series([False] * n),
    )
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS (70/30 + 5-fold expanding).
# TOM has no in-sample tuning by construction: the default window
# (-1, +4) is the literature standard (McConnell-Xu 2008). Walk-forward
# here is purely a *time-period robustness check*.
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

    Each fold runs the strategy on ``bars[:fold_end]`` (so the trend-filter
    SMA has the full history to warm up) and then scores the equity curve
    only over the fold's OOS window ``bars[fold_start:fold_end]``. This is
    the standard practice for trend-filtered strategies on short panels —
    without it, a 200-day SMA gating signal would never fire inside a
    fold of width < 200 bars.
    """
    n = len(bars)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need at least {min_train + n_folds * 30} bars")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        if b - a < 30:
            continue
        warmed = bars.iloc[:b].reset_index(drop=True)
        full = run(warmed, make_strat(), fees_bps, ppy)
        eq = full.equity.iloc[a:b]
        eq = eq / eq.iloc[0] * 10_000.0  # re-normalize to the fold start
        m = compute_metrics(eq, periods_per_year=ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": warmed.ts.iloc[a].date(),
                "end": warmed.ts.iloc[b - 1].date(),
                "n": b - a,
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter grid: vary the EOM/BOM window widths around the literature
# centre (-1, +4). Goal is to demonstrate stability of the Sharpe across
# neighbouring windows.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    bars: pd.DataFrame, fees_bps: float, ppy: int, use_trend_filter: bool = True
) -> pd.DataFrame:
    eom_grid = [0, 1, 2, 3]
    bom_grid = [2, 3, 4, 5, 6]
    out = []
    for eom in eom_grid:
        row: dict[str, float] = {"days_before_eom": float(eom)}
        for bom in bom_grid:
            if eom + bom == 0:
                row[f"bom_{bom}"] = float("nan")
                continue
            strat = TurnOfMonth(
                days_before_eom=eom,
                days_after_bom=bom,
                use_trend_filter=use_trend_filter,
            )
            r = run(bars, strat, fees_bps, ppy)
            row[f"bom_{bom}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("days_before_eom")


# ---------------------------------------------------------------------------
# Regime breakdown.
# Sub-periods chosen to span SPY's actual macro regimes since 2000:
# dot-com bust, mid-2000s bull, GFC, 2010s bull, COVID, 2021 bull,
# 2022 bear, 2023-25 recovery.
# ---------------------------------------------------------------------------

REGIMES_SPY = {
    "2000-02 dotcom bust": ("2000-01-01", "2002-12-31"),
    "2003-07 mid-2000s bull": ("2003-01-01", "2007-12-31"),
    "2008-09 GFC": ("2008-01-01", "2009-12-31"),
    "2010-19 bull": ("2010-01-01", "2019-12-31"),
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear": ("2022-01-01", "2022-12-31"),
    "2023-25 recovery": ("2023-01-01", "2025-12-31"),
}

REGIMES_SHORT = {
    "2013 bull": ("2013-01-01", "2013-12-31"),
    "2014 mild": ("2014-01-01", "2014-12-31"),
    "2015 flat / Aug crash": ("2015-01-01", "2015-12-31"),
    "2016 recovery": ("2016-01-01", "2016-12-31"),
    "2017 bull": ("2017-01-01", "2017-12-31"),
    "2018 chop": ("2018-01-01", "2018-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int, regimes: dict[str, tuple[str, str]]) -> pd.DataFrame:
    rows = []
    for name, (s, e) in regimes.items():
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
# Correlation against existing strategies on the same panel.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Donchian breakout adapter — single asset."""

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
    regimes: dict[str, tuple[str, str]] | None = None,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}"
    )

    base = TurnOfMonth(days_before_eom=1, days_after_bom=4, trend_window=200)
    full = run(bars, base, fees_bps, ppy)
    bh = buy_hold(bars, fees_bps, ppy)
    print(
        f"  full-sample TOM(1,+4,t200):  "
        f"Sharpe={full.sharpe:+.2f}  CAGR={full.cagr:+6.2%}  "
        f"MaxDD={full.max_dd:+6.2%}  TotRet={full.total_return:+6.2%}"
    )
    print(
        f"  buy-hold benchmark:        "
        f"Sharpe={bh.sharpe:+.2f}  CAGR={bh.cagr:+6.2%}  "
        f"MaxDD={bh.max_dd:+6.2%}  TotRet={bh.total_return:+6.2%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(1, 4, trend_window=200, use_trend_filter=True),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:+.2f}, OOS Sharpe={test.sharpe:+.2f}")
    print(f"                       OOS CAGR={test.cagr:+6.2%}, OOS MaxDD={test.max_dd:+6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(1, 4, trend_window=200, use_trend_filter=True),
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

    grid_on = param_grid_sharpe(bars, fees_bps, ppy, use_trend_filter=True)
    g_min, g_max = np.nanmin(grid_on.values), np.nanmax(grid_on.values)
    g_mean = np.nanmean(grid_on.values)
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (4x5, trend filter ON):  "
        f"min={g_min:+.2f}  mean={g_mean:+.2f}  max={g_max:+.2f}  "
        f"spread={spread_pct:.0f}% of mean"
    )
    print(grid_on.round(2).to_string())

    grid_off = param_grid_sharpe(bars, fees_bps, ppy, use_trend_filter=False)
    g2_min, g2_max = np.nanmin(grid_off.values), np.nanmax(grid_off.values)
    g2_mean = np.nanmean(grid_off.values)
    spread2_pct = (g2_max - g2_min) / abs(g2_mean) * 100 if g2_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (4x5, trend filter OFF):  "
        f"min={g2_min:+.2f}  mean={g2_mean:+.2f}  max={g2_max:+.2f}  "
        f"spread={spread2_pct:.0f}% of mean"
    )
    print(grid_off.round(2).to_string())

    if regimes is None:
        regimes = REGIMES_SPY
    regs = regime_breakdown(full.equity, ppy, regimes)
    print("  regime breakdown (full sample, TOM(1,+4,t200) ):")
    print(regs.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
    bbr = run(
        bars,
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
        fees_bps,
        ppy,
    )

    corr = returns_corr_matrix(
        {
            "TurnOfMonth": full.equity,
            "BBReversion": bbr.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BuyHold": bh.equity,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"SMA Sharpe={sma.sharpe:+.2f}  Donchian Sharpe={don.sharpe:+.2f}  "
        f"BBReversion Sharpe={bbr.sharpe:+.2f}  BuyHold Sharpe={bh.sharpe:+.2f}"
    )

    return {
        "label": label,
        "full": full,
        "buy_hold": bh,
        "train": train,
        "test": test,
        "grid_on": grid_on,
        "grid_off": grid_off,
        "regimes": regs,
        "corr": corr,
        "folds": folds,
    }


def main() -> None:
    # ----- Primary verification market: SPY (2000 → 2026) -----
    spy = slice_window(fetch_spy(), "2000-01-01", "2026-04-30")
    header("SPY / 2000-01 → 2026-03 / fees=5 bps / 252 ppy  (primary verification)")
    spy_res = evaluate("SPY", spy, fees_bps=5.0, ppy=252, regimes=REGIMES_SPY)

    # ----- Cross-validation #1: AAPL (2013 → 2018) -----
    aapl = slice_window(fetch_observable_aapl(), "2013-05-13", "2018-05-11")
    header("AAPL / 2013-05 → 2018-05 / fees=5 bps / 252 ppy  (cross-validation)")
    aapl_res = evaluate("AAPL", aapl, fees_bps=5.0, ppy=252, regimes=REGIMES_SHORT)

    # ----- Cross-validation #2: JPM (2012 → 2017) -----
    jpm = slice_window(fetch_stocknet("JPM"), "2012-09-04", "2017-09-01")
    header("JPM / 2012-09 → 2017-09 / fees=5 bps / 252 ppy  (cross-validation)")
    jpm_res = evaluate("JPM", jpm, fees_bps=5.0, ppy=252, regimes=REGIMES_SHORT)

    # ----- Cross-validation #3: KO (2012 → 2017) -----
    ko = slice_window(fetch_stocknet("KO"), "2012-09-04", "2017-09-01")
    header("KO / 2012-09 → 2017-09 / fees=5 bps / 252 ppy  (cross-validation)")
    ko_res = evaluate("KO", ko, fees_bps=5.0, ppy=252, regimes=REGIMES_SHORT)

    # ----- Anti-validator: VIX (mean-reverting, no institutional inflows) -----
    vix = slice_window(fetch_vix(), "2000-01-01", "2026-04-30")
    header(
        "VIX / 2000-01 → 2026 / fees=5 bps / 252 ppy  (anti-validator — no fund-flow story applies)"
    )
    vix_res = evaluate("VIX", vix, fees_bps=5.0, ppy=252, regimes=REGIMES_SPY)

    # ----- Crypto robustness: BTC (no salary-deferral, weaker prior) -----
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    header(
        "BTC / 2019-01 → 2026-04 / fees=10 bps / 365 ppy  "
        "(crypto robustness only — does NOT enter the acceptance table)"
    )
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365)

    # ----- Acceptance summary -----
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets only count)")
    print(
        f"{'market':<6} {'OOS_Sharpe':>12} {'OOS_MaxDD':>12} {'full_Sharpe':>12} {'avg|corr|':>12}"
    )
    for r in (spy_res, aapl_res, jpm_res, ko_res):
        corr = r["corr"]  # type: ignore[index]
        avg_corr = corr.loc["TurnOfMonth", ["BBReversion", "SmaCrossover", "Donchian"]].abs().mean()
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        full_sharpe = r["full"].sharpe  # type: ignore[attr-defined]
        print(
            f"{r['label']:<6} {oos_sharpe:>+12.2f} {oos_dd:>+12.2%} "
            f"{full_sharpe:>+12.2f} {avg_corr:>12.2f}"
        )

    print("\n  Anti-validator (VIX) and crypto (BTC), for context only:")
    for r in (vix_res, btc_res):
        corr = r["corr"]  # type: ignore[index]
        avg_corr = corr.loc["TurnOfMonth", ["BBReversion", "SmaCrossover", "Donchian"]].abs().mean()
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        full_sharpe = r["full"].sharpe  # type: ignore[attr-defined]
        print(
            f"{r['label']:<6} {oos_sharpe:>+12.2f} {oos_dd:>+12.2%} "
            f"{full_sharpe:>+12.2f} {avg_corr:>12.2f}"
        )


if __name__ == "__main__":
    main()
