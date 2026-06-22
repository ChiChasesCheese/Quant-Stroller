"""Validation harness for TurnOfMonth — walk-forward OOS, parameter
stability, regime breakdown, correlation matrix versus the existing
strategy lineup.

Acceptance criteria reminder (per task spec — at least one must hold on
*traditional* markets, crypto only as supplementary evidence):
  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Daily-return correlation < 0.4 against existing repo strategies.
  3. Strong regime sub-period performance with a clean economic story.

Usage::

    uv run python research/turn_of_month_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_fx, fetch_spy, slice_window
from turn_of_month_strategy import TurnOfMonth

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester. Same harness as
# research/bb_reversion_backtest.py — keep both consistent so equity
# curves are comparable across notes.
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
# TurnOfMonth has no in-sample tuning step (defaults are literature-fixed),
# so walk-forward is a pure time-period robustness check.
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
# Vary (days_pre_eom, days_post_bom) on a small grid around the
# McConnell-Xu centre (1, 3). The trend filter stays at its literature
# default of 200d.
# ---------------------------------------------------------------------------


def param_grid_sharpe(
    bars: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    use_trend_filter: bool = True,
) -> pd.DataFrame:
    pre_grid = [0, 1, 2, 3]
    post_grid = [1, 2, 3, 4, 5]
    out = []
    for pre in pre_grid:
        row: dict[str, float] = {"pre_eom": float(pre)}
        for post in post_grid:
            if pre == 0 and post == 0:
                row[f"post_{post}"] = float("nan")
                continue
            strat = TurnOfMonth(
                days_pre_eom=pre,
                days_post_bom=post,
                use_trend_filter=use_trend_filter,
                trend_window=200,
            )
            r = run(bars, strat, fees_bps, ppy)
            row[f"post_{post}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("pre_eom")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear (rate-hike)": ("2022-01-01", "2022-12-31"),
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
# Correlation against existing single-asset strategies. We use the same
# three repo strategies that the BBReversion note compared against:
# SmaCrossover (procyclical trend), Donchian breakout (procyclical trend),
# BBReversion (counter-trend mean reversion). Adding all three covers the
# full procyclical/counter-trend axis the existing lineup spans.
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
    use_trend_filter: bool = True,
) -> dict[str, object]:
    print(
        f"\n[{label}]  rows={len(bars)}  "
        f"range={bars.ts.iloc[0].date()}→{bars.ts.iloc[-1].date()}  "
        f"trend_filter={use_trend_filter}"
    )

    def make() -> TurnOfMonth:
        return TurnOfMonth(
            days_pre_eom=1,
            days_post_bom=3,
            use_trend_filter=use_trend_filter,
            trend_window=200,
        )

    full = run(bars, make(), fees_bps, ppy)
    print(
        f"  full-sample TurnOfMonth(1/3, trend={use_trend_filter}):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:6.2%}"
    )

    train, test = walk_forward_oos(bars, make, 0.7, fees_bps, ppy)
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    folds = expanding_walk_forward(bars, make, fees_bps, ppy, n_folds=5, min_train=365)
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds — "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    grid = param_grid_sharpe(bars, fees_bps, ppy, use_trend_filter=use_trend_filter)
    valid = grid.values[np.isfinite(grid.values)]
    g_min, g_max, g_mean = valid.min(), valid.max(), valid.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (4 pre x 5 post):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
    # BBReversion needs >= 200 bars to ever fire. Guard against
    # short FX slices.
    bbr = run(
        bars,
        BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
        fees_bps,
        ppy,
    )
    bh = bars.set_index("ts")["close"]
    bh_eq = bh / bh.iloc[0] * 10_000.0

    corr = returns_corr_matrix(
        {
            "TurnOfMonth": full.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BBReversion": bbr.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    bh_sharpe = compute_metrics(bh_eq, periods_per_year=ppy).sharpe
    print(
        f"  baseline strats on this market:  "
        f"SMA Sharpe={sma.sharpe:5.2f}  Donchian Sharpe={don.sharpe:5.2f}  "
        f"BB Sharpe={bbr.sharpe:5.2f}  BuyHold Sharpe={bh_sharpe:5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "folds": folds,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    spy = slice_window(fetch_spy(), "2010-01-01", "2026-12-31")
    eurusd = slice_window(fetch_fx("EURUSD"), "2010-01-01", "2026-12-31")
    usdjpy = slice_window(fetch_fx("USDJPY"), "2010-01-01", "2026-12-31")
    gbpusd = slice_window(fetch_fx("GBPUSD"), "2010-01-01", "2026-12-31")

    # Crypto cross-check only (per task spec: crypto cannot drive acceptance).
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-12-31")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-12-31")

    # Cost / calendar conventions:
    #   - US equity: 5 bps/side, 252 ppy
    #   - FX:        2 bps/side, 252 ppy (the H.10 rate skips US holidays)
    #   - Crypto:   10 bps/side, 365 ppy
    header("SPY / 2010-2026 / fees=5 bps / 252 ppy  (PRIMARY)")
    spy_res = evaluate("SPY", spy, fees_bps=5.0, ppy=252, use_trend_filter=True)

    header("EUR/USD / 2010-2026 / fees=2 bps / 252 ppy  (PRIMARY)")
    eur_res = evaluate("EURUSD", eurusd, fees_bps=2.0, ppy=252, use_trend_filter=False)

    header("USD/JPY / 2010-2026 / fees=2 bps / 252 ppy  (PRIMARY)")
    jpy_res = evaluate("USDJPY", usdjpy, fees_bps=2.0, ppy=252, use_trend_filter=False)

    header("GBP/USD / 2010-2026 / fees=2 bps / 252 ppy  (PRIMARY)")
    gbp_res = evaluate("GBPUSD", gbpusd, fees_bps=2.0, ppy=252, use_trend_filter=False)

    header("BTC / 2019-2026 / fees=10 bps / 365 ppy  (CROSS-CHECK only)")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365, use_trend_filter=True)

    header("ETH / 2019-2026 / fees=10 bps / 365 ppy  (CROSS-CHECK only)")
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365, use_trend_filter=True)

    # ------------------------------------------------------------------
    # Aggregate scoring vs the task's acceptance criteria.
    # ------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets drive accept/reject)")
    for r in (spy_res, eur_res, jpy_res, gbp_res, btc_res, eth_res):
        corr = cast(pd.DataFrame, r["corr"])
        avg_corr = corr.loc["TurnOfMonth", ["SmaCrossover", "Donchian", "BBReversion"]].abs().mean()
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        print(
            f"  {r['label']:7s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"|corr w/ existing|_avg={avg_corr:.2f}"
        )


if __name__ == "__main__":
    main()
