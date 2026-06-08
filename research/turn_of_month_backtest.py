"""Validation harness for TurnOfMonth: walk-forward OOS, parameter stability,
regime breakdown, and correlation against existing strategies.

Acceptance criteria reminder (per task spec — at least one must hold on a
traditional-market symbol; crypto is supporting evidence only):

  1. OOS Sharpe ≥ 1.0, MaxDD ≤ 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4 on the
     traditional-market panel.
  3. Strong regime sub-period performance (especially 2022 bear /
     high-vol periods) with a clean economic story.

Usage::

    uv run python research/turn_of_month_backtest.py

The script prints a structured report covering the per-symbol full-sample
metrics, a 70/30 train/test split, a 5-fold expanding walk-forward, a
parameter grid (pre_days x post_days), a regime breakdown, and a daily-
return correlation matrix vs the three nearest existing strategies
(BBReversion, SmaCrossover, Donchian).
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

from data_loader import fetch_coin, fetch_etf, fetch_fx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester. Same harness as bb_reversion_backtest:
# stay flat until first long_entry, hold at 1.0 weight until next long_exit,
# then flat. Apply per-trade fee on each side. Fully causal: weights at t are
# based on signals up to t, executed at close of t+1.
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
    exposure: float  # fraction of bars with weight > 0


def run(
    bars: pd.DataFrame,
    strat: Strategy,
    fees_bps: float,
    periods_per_year: int,
) -> BTOut:
    sig = strat.signals(bars)
    eq = equity_curve_from_signal(bars, sig, fees_bps)
    m = compute_metrics(eq, periods_per_year=periods_per_year)
    # Exposure: edges → state via cumulative sum.
    state = (sig.long_entries.astype(int).cumsum() - sig.long_exits.astype(int).cumsum()).clip(
        lower=0
    )
    exposure = float(state.mean())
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
# Walk-forward OOS.
# We do not tune the strategy — the only knobs (pre_days, post_days) are
# fixed to 3/3 from the literature. Walk-forward proves the seasonal effect
# is not driven by a single time-window.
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
# Parameter robustness sweep.
# pre_days ∈ {1, 2, 3, 4, 5}, post_days ∈ {1, 2, 3, 4, 5} — the full
# 1-5 range that every published TOM study reports as positive.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    pre_grid = [1, 2, 3, 4, 5]
    post_grid = [1, 2, 3, 4, 5]
    out = []
    for pre in pre_grid:
        row: dict[str, float] = {"pre_days": float(pre)}
        for post in post_grid:
            strat = TurnOfMonth(pre_days=pre, post_days=post)
            r = run(bars, strat, fees_bps, ppy)
            row[f"post_{post}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("pre_days")


# ---------------------------------------------------------------------------
# Regime breakdown.
# ---------------------------------------------------------------------------

REGIMES = {
    "2019 melt-up": ("2019-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear / Fed hikes": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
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
# Correlation against existing strategies. We adapt the multi-asset
# TrendFollowing to single-asset just like bb_reversion_backtest did.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Adapter to run the Donchian breakout side-by-side with TOM under the
    common signal harness."""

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

    base = TurnOfMonth(pre_days=3, post_days=3)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  TurnOfMonth(3, 3) full-sample:  "
        f"Sharpe={full.sharpe:+5.2f}  CAGR={full.cagr:+6.2%}  "
        f"MaxDD={full.max_dd:+6.2%}  TotRet={full.total_return:+6.2%}  "
        f"Exposure={full.exposure:5.1%}"
    )

    base_tf = TurnOfMonth(pre_days=3, post_days=3, use_trend_filter=True, trend_window=200)
    full_tf = run(bars, base_tf, fees_bps, ppy)
    print(
        f"  TurnOfMonth(3, 3) + SMA200 filter:  "
        f"Sharpe={full_tf.sharpe:+5.2f}  CAGR={full_tf.cagr:+6.2%}  "
        f"MaxDD={full_tf.max_dd:+6.2%}  TotRet={full_tf.total_return:+6.2%}  "
        f"Exposure={full_tf.exposure:5.1%}"
    )

    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(pre_days=3, post_days=3),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:+5.2f}, OOS Sharpe={test.sharpe:+5.2f}")
    print(f"                       OOS CAGR={test.cagr:+6.2%}, OOS MaxDD={test.max_dd:+6.2%}")

    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(pre_days=3, post_days=3),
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
    g_min = float(grid.values.min())
    g_max = float(grid.values.max())
    g_mean = float(grid.values.mean())
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (5x5):  "
        f"min={g_min:+5.2f}  mean={g_mean:+5.2f}  max={g_max:+5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    regimes = regime_breakdown(full.equity, ppy)
    print("  regime breakdown (full sample):")
    print(regimes.round(3).to_string())

    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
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
            "BBReversion": bbr.equity,
            "SmaCrossover": sma.equity,
            "Donchian": don.equity,
            "BuyHold": bh_eq,
        }
    )
    print("  daily-return correlation:")
    print(corr.round(3).to_string())

    print(
        f"  baseline strats on this market:  "
        f"SMA Sharpe={sma.sharpe:+5.2f}  "
        f"Donchian Sharpe={don.sharpe:+5.2f}  "
        f"BBReversion Sharpe={bbr.sharpe:+5.2f}  "
        f"BuyHold Sharpe={compute_metrics(bh_eq, periods_per_year=ppy).sharpe:+5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "full_tf": full_tf,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
    }


def main() -> None:
    # ------------------------------------------------------------------
    # Traditional markets (mandatory anchor per task brief). We use the
    # 2019-01-02 → 2024-12-30 window which spans melt-up, COVID crash,
    # 2021 bull, 2022 Fed-tightening bear, and 2023-2024 recovery.
    # ------------------------------------------------------------------
    spy = slice_window(fetch_etf("SPY"), "2019-01-01", "2024-12-31")
    qqq = slice_window(fetch_etf("QQQ"), "2019-01-01", "2024-12-31")
    iwm = slice_window(fetch_etf("IWM"), "2019-01-01", "2024-12-31")

    # FX cross-checks (still traditional). FX trades 5 days/week, 252 ppy.
    eur = slice_window(fetch_fx("Euro"), "2019-01-01", "2024-12-31")
    gbp = slice_window(fetch_fx("United Kingdom"), "2019-01-01", "2024-12-31")

    # Crypto cross-checks (NOT counted toward acceptance — task brief).
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2024-12-31")
    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2024-12-31")

    # US equity ETFs: 252 ppy, 5 bps round-trip per side per task spec.
    header("SPY / 2019-2024 / fees=5 bps / 252 ppy  (PRIMARY anchor)")
    spy_res = evaluate("SPY", spy, fees_bps=5.0, ppy=252)

    header("QQQ / 2019-2024 / fees=5 bps / 252 ppy  (PRIMARY anchor)")
    qqq_res = evaluate("QQQ", qqq, fees_bps=5.0, ppy=252)

    header("IWM / 2019-2024 / fees=5 bps / 252 ppy  (small-cap robustness)")
    iwm_res = evaluate("IWM", iwm, fees_bps=5.0, ppy=252)

    # FX: 2 bps per side per task spec.
    header("EUR/USD / 2019-2024 / fees=2 bps / 252 ppy  (FX cross-check)")
    eur_res = evaluate("EUR", eur, fees_bps=2.0, ppy=252)

    header("GBP/USD / 2019-2024 / fees=2 bps / 252 ppy  (FX cross-check)")
    gbp_res = evaluate("GBP", gbp, fees_bps=2.0, ppy=252)

    # Crypto: 10 bps per side, 365 ppy. NOT counted toward acceptance.
    header("BTC / 2019-2024 / fees=10 bps / 365 ppy  (crypto cross-check, advisory only)")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365)

    header("ETH / 2019-2024 / fees=10 bps / 365 ppy  (crypto cross-check, advisory only)")
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365)

    # ------------------------------------------------------------------
    # Aggregate scoring vs the task's acceptance criteria, traditional
    # markets only. Crypto is reported but does NOT determine acceptance.
    # ------------------------------------------------------------------
    header("ACCEPTANCE CRITERIA SUMMARY  (TRADITIONAL MARKETS ONLY)")
    print("  Criterion 1: any traditional symbol with OOS Sharpe ≥ 1.0 AND MaxDD ≤ 30%.")
    print("  Criterion 2: |corr| < 0.4 vs existing (avg of BBRev / SMA / Donchian).")
    print("  Criterion 3: strong regime story (especially 2022 bear).")
    print()
    for r in (spy_res, qqq_res, iwm_res, eur_res, gbp_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TurnOfMonth", ["BBReversion", "SmaCrossover", "Donchian"]]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        full_sharpe = r["full"].sharpe  # type: ignore[attr-defined]
        bear_sharpe = float(r["regimes"].loc["2022 bear / Fed hikes", "sharpe"])  # type: ignore[index]
        print(
            f"  {r['label']:5s}: full Sharpe={full_sharpe:+.2f}  "
            f"OOS Sharpe={oos_sharpe:+.2f}  OOS MaxDD={oos_dd:+.2%}  "
            f"|corr|_avg={avg_corr:.2f}  2022 bear Sharpe={bear_sharpe:+.2f}"
        )

    print("\n  Crypto (advisory only):")
    for r in (btc_res, eth_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TurnOfMonth", ["BBReversion", "SmaCrossover", "Donchian"]]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        full_sharpe = r["full"].sharpe  # type: ignore[attr-defined]
        print(
            f"  {r['label']:5s}: full Sharpe={full_sharpe:+.2f}  "
            f"OOS Sharpe={oos_sharpe:+.2f}  |corr|_avg={avg_corr:.2f}"
        )


if __name__ == "__main__":
    main()
