"""Validation harness for TurnOfMonth.

Acceptance criteria reminder (per task spec — at least one must hold on a
*traditional-market* symbol; crypto is supplementary evidence only):

  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

This script:
  * runs the same close-to-close backtest harness BBReversion used
    (``equity_curve_from_signal``) so results are directly comparable,
  * applies TOM at the literature-default parameters (pre=1, post=3),
  * walk-forwards (70/30 + 5 expanding folds) without re-tuning,
  * sweeps a small parameter grid for stability,
  * breaks out 2020-2025 regimes,
  * reports daily-return correlations against the three existing
    single-asset strategies (BBReversion, SmaCrossover, Donchian) and
    buy-and-hold, on each market.

Crypto (BTC/ETH) is included as a *predicted-negative* cross-check:
the canonical TOM mechanism is institutional fiscal-month flows, which
do not exist in 24/7 crypto markets. A null result there strengthens
the economic story rather than weakening it.

Run with::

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
    fetch_aapl_extended,
    fetch_coin,
    fetch_fx,
    fetch_qc_equity,
    slice_window,
)

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Close-to-close backtester (same logic and shift discipline as
# research/bb_reversion_backtest.py so cross-strategy comparisons are
# apples-to-apples).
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

    # Events → state: 1 = long, 0 = flat. Entry has priority on ties.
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
    exposure: float  # fraction of bars held long


def run(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    periods_per_year: int,
) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=periods_per_year)
    # Estimate exposure by reconstructing state from entries-exits.
    state = (sig.long_entries.astype(int) - sig.long_exits.astype(int)).cumsum()
    exposure = float((state > 0).mean())
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
        exposure=exposure,
    )


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation.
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
    """Expanding-window walk-forward over contiguous OOS folds.

    TOM has no in-sample tunable: the (pre=1, post=3) window comes from
    McConnell-Xu 2008 and is not changed between folds. This is purely
    a time-period robustness check.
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
# Parameter-stability grid. TOM has only two integer knobs (pre / post).
# Sweep around the McConnell-Xu (1, 3) default.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    pre_grid = [0, 1, 2, 3]
    post_grid = [1, 2, 3, 4, 5]
    out = []
    for pre in pre_grid:
        row: dict[str, float] = {"pre_days": float(pre)}
        for post in post_grid:
            if pre == 0 and post == 0:
                row[f"post_{post}"] = float("nan")
                continue
            strat = TurnOfMonth(pre_days=pre, post_days=post)
            r = run(bars, strat, fees_bps, ppy)
            row[f"post_{post}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("pre_days")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2018 pre-COVID": ("2018-01-01", "2019-12-31"),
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
# Correlation against existing strategies.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Adapt the multi-asset Donchian TrendFollowing to a 1-asset frame."""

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

    base = TurnOfMonth(pre_days=1, post_days=3)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample TOM(pre=1,post=3):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}  "
        f"Exposure={full.exposure:5.1%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(pre_days=1, post_days=3),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(
        f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, "
        f"OOS Sharpe={test.sharpe:5.2f}, OOS CAGR={test.cagr:6.2%}, "
        f"OOS MaxDD={test.max_dd:6.2%}"
    )

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(pre_days=1, post_days=3),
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
    g_min, g_max = np.nanmin(grid.values), np.nanmax(grid.values)
    g_mean = np.nanmean(grid.values)
    centre = grid.loc[1.0, ["post_2", "post_3", "post_4"]].mean()
    centre_max = grid.loc[1.0, ["post_2", "post_3", "post_4"]].max()
    centre_min = grid.loc[1.0, ["post_2", "post_3", "post_4"]].min()
    near_spread = (centre_max - centre_min) / abs(centre) if abs(centre) > 1e-9 else float("inf")
    print(
        f"  param-grid Sharpe (4x5, McConnell-Xu centre = pre=1):"
        f"  min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}"
    )
    print(
        f"  centre-neighbour spread "
        f"(pre=1, post in {{2,3,4}}): {near_spread:5.1%} of centre mean ({centre:+.2f})"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    bb = run(bars, BBReversion(bb_window=20, trend_window=200, max_hold=10), fees_bps, ppy)
    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
    bh_close = bars.set_index("ts")["close"]
    bh_eq = bh_close / bh_close.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "TOM": full.equity,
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
        f"BBRev Sharpe={bb.sharpe:5.2f}  SMA Sharpe={sma.sharpe:5.2f}  "
        f"Donchian Sharpe={don.sharpe:5.2f}  "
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
    # ----- Traditional markets (primary acceptance anchor) -------------------
    spy = slice_window(fetch_qc_equity("spy"), "2000-01-01", "2021-03-31")
    qqq = slice_window(fetch_qc_equity("qqq"), "2000-01-01", "2021-03-31")
    iwm = slice_window(fetch_qc_equity("iwm"), "2000-06-01", "2021-03-31")
    aapl_ext = slice_window(fetch_aapl_extended(), "2000-01-01", "2024-11-30")
    eur = slice_window(fetch_fx("Euro"), "2000-01-01", "2026-05-15")
    gbp = slice_window(fetch_fx("United Kingdom"), "2000-01-01", "2026-05-15")

    header("SPY / 2000-2021 (1m+ days) / fees=5 bps / 252 ppy")
    spy_res = evaluate("SPY", spy, fees_bps=5.0, ppy=252)

    header("QQQ / 2000-2021 / fees=5 bps / 252 ppy")
    qqq_res = evaluate("QQQ", qqq, fees_bps=5.0, ppy=252)

    header("IWM / 2000-2021 / fees=5 bps / 252 ppy")
    iwm_res = evaluate("IWM", iwm, fees_bps=5.0, ppy=252)

    header("AAPL_EXT / 2000-2024 / fees=5 bps / 252 ppy  (covers 2022 bear + 2023-2024)")
    aapl_res = evaluate("AAPL", aapl_ext, fees_bps=5.0, ppy=252)

    header("FX_EUR (USD-per-EUR proxy, close-only) / 2000-2026 / fees=2 bps / 252 ppy")
    eur_res = evaluate("FX_EUR", eur, fees_bps=2.0, ppy=252)

    header("FX_GBP / 2000-2026 / fees=2 bps / 252 ppy")
    gbp_res = evaluate("FX_GBP", gbp, fees_bps=2.0, ppy=252)

    # ----- Crypto (predicted negative; supplementary only) -------------------
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    header("BTC / 2019-2026 / fees=10 bps / 365 ppy  (cross-check; predicted null)")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365)
    header("ETH / 2019-2026 / fees=10 bps / 365 ppy  (cross-check; predicted null)")
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365)

    # ----- Acceptance summary -------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets anchor)")
    print(
        f"{'Market':6s}  {'OOS Sharpe':>10s}  {'OOS MaxDD':>10s}  "
        f"{'|corr|_avg':>10s}  {'Exposure':>8s}"
    )
    for r in (spy_res, qqq_res, iwm_res, aapl_res, eur_res, gbp_res, btc_res, eth_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TOM", ["BBReversion", "SmaCrossover", "Donchian"]]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        exposure = r["full"].exposure  # type: ignore[attr-defined]
        print(
            f"{r['label']:6s}  {oos_sharpe:>10.2f}  {oos_dd:>10.2%}  "
            f"{avg_corr:>10.2f}  {exposure:>8.1%}"
        )


if __name__ == "__main__":
    main()
