"""Validation harness for TurnOfMonth: walk-forward OOS, parameter
stability, regime breakdown, and correlation against existing
trend / mean-reversion strategies.

Acceptance criteria reminder (per task spec - at least one must hold,
and traditional markets are the anchor):
  1. OOS Sharpe >= 1.0, MaxDD <= 30 %, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Primary validation markets (traditional, required):
  - SPY  2000-2026  (US equity ETF, full OHLCV)
  - EURUSD 2013-2022 (forex)
  - USDJPY 2013-2022 (forex)

Cross-check markets (crypto, supplementary only):
  - BTC 2019-2026
  - ETH 2019-2026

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

from data_loader import fetch_coin, fetch_fx, fetch_spy, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.base import Signal, Strategy
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.turn_of_month import TurnOfMonth

# ---------------------------------------------------------------------------
# Lightweight close-to-close backtester (mirrors research/bb_reversion_backtest.py
# so the two strategies can be compared apples-to-apples). State machine:
# stay flat until first long_entry, hold at 1.0 weight until next long_exit,
# then flat. Fee charged on every weight change. Decision at t executes at
# close of t+1.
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

    # Causal execution shift: decision at t fills at t+1.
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
# Walk-forward OOS. The strategy has fixed literature parameters
# (pre_days=4, post_days=3) - we do not tune; this harness is purely a
# stability check on time-period robustness.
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
# 4 x 4 grid around the literature centre (pre_days 3-6, post_days 2-5).
# Stability criterion: max - min of Sharpe across the neighbourhood within
# 30 % of the mean.
# ---------------------------------------------------------------------------


def param_grid_sharpe(bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    pre_grid = [3, 4, 5, 6]
    post_grid = [2, 3, 4, 5]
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
    "2008 GFC": ("2008-01-01", "2009-06-30"),
    "2010-2014 QE bull": ("2010-01-01", "2014-12-31"),
    "2015-2016 dollar surge": ("2015-01-01", "2016-12-31"),
    "2017-2019 expansion": ("2017-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 Fed-hike bear": ("2022-01-01", "2022-12-31"),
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
# Correlation against existing strategies. Mirrors the bb_reversion harness
# so the two diversification claims can be compared like-for-like.
# ---------------------------------------------------------------------------


class SingleAssetTrendFollow(Strategy):
    """Donchian breakout adapter for a 1-asset bar frame so it can run
    side-by-side with TurnOfMonth / SmaCrossover under the same harness."""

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
        f"\n[{label}]  rows={len(bars)}  "
        f"range={bars.ts.iloc[0].date()} -> {bars.ts.iloc[-1].date()}"
    )

    base = TurnOfMonth(pre_days=4, post_days=3)
    full = run(bars, base, fees_bps, ppy)
    print(
        f"  full-sample TurnOfMonth(pre=4, post=3):  "
        f"Sharpe={full.sharpe:5.2f}  CAGR={full.cagr:6.2%}  "
        f"MaxDD={full.max_dd:6.2%}  TotRet={full.total_return:7.2%}"
    )

    # ---- Walk-forward OOS: 70/30 ----
    train, test = walk_forward_oos(
        bars,
        lambda: TurnOfMonth(pre_days=4, post_days=3),
        train_frac=0.7,
        fees_bps=fees_bps,
        ppy=ppy,
    )
    print(f"  walk-forward 70/30:  IS Sharpe={train.sharpe:5.2f}, OOS Sharpe={test.sharpe:5.2f}")
    print(f"                       OOS CAGR={test.cagr:6.2%}, OOS MaxDD={test.max_dd:6.2%}")

    # ---- Expanding 5-fold walk-forward ----
    folds = expanding_walk_forward(
        bars,
        lambda: TurnOfMonth(pre_days=4, post_days=3),
        fees_bps=fees_bps,
        ppy=ppy,
        n_folds=5,
        min_train=365,
    )
    pos_folds = int((folds["sharpe"] > 0).sum())
    print(
        f"  expanding walk-forward {len(folds)} folds - "
        f"{pos_folds}/{len(folds)} positive Sharpe, "
        f"mean Sharpe={folds['sharpe'].mean():+.2f}, "
        f"median={folds['sharpe'].median():+.2f}"
    )
    print(folds.round(3).to_string())

    # ---- Parameter grid ----
    grid = param_grid_sharpe(bars, fees_bps, ppy)
    g_min, g_max = grid.values.min(), grid.values.max()
    g_mean = grid.values.mean()
    spread_pct = (g_max - g_min) / abs(g_mean) * 100 if g_mean != 0 else float("inf")
    print(
        f"  param-grid Sharpe (4x4):  "
        f"min={g_min:5.2f}  mean={g_mean:5.2f}  max={g_max:5.2f}  "
        f"spread={spread_pct:5.0f}% of mean"
    )
    print(grid.round(2).to_string())

    # ---- Regime breakdown ----
    regimes = regime_breakdown(full.equity, ppy)
    valid = regimes.dropna(subset=["sharpe"])
    print("  regime breakdown (full sample):")
    print(valid.round(3).to_string())

    # ---- Correlation matrix vs existing strategies ----
    sma = run(bars, SmaCrossover(fast=20, slow=50), fees_bps, ppy)
    don = run(bars, SingleAssetTrendFollow(entry_lookback=20, exit_lookback=10), fees_bps, ppy)
    # Run BBReversion as another comparison - it's the most recently added
    # diversifier in the repo, and we want to show TurnOfMonth adds further
    # orthogonal value on top of it.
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

    bh_sharpe = compute_metrics(bh_eq, periods_per_year=ppy).sharpe
    print(
        f"  baseline strats on this market:  "
        f"SMA Sharpe={sma.sharpe:5.2f}  "
        f"Donchian Sharpe={don.sharpe:5.2f}  "
        f"BBRev Sharpe={bbr.sharpe:5.2f}  "
        f"BuyHold Sharpe={bh_sharpe:5.2f}"
    )

    return {
        "label": label,
        "full": full,
        "train": train,
        "test": test,
        "grid": grid,
        "regimes": regimes,
        "corr": corr,
        "bh_sharpe": bh_sharpe,
    }


def main() -> None:
    # --- Traditional market validations (primary; required) ---
    # SPY: full 2000-2026 history. Choose 2003-2026 for the 70/30 cut so the
    # "test" half is post-2018 -- the cleanest OOS-ish window where TOM
    # institutional flows look very different (passive-ETF inflows have
    # dwarfed actively-managed mutual fund flows since ~2015, which the
    # academic literature warned could erode the effect).
    spy = slice_window(fetch_spy(), "2003-01-01", "2026-06-30")
    header("SPY / 2003-2026 / fees=5 bps / 252 ppy  (PRIMARY)")
    spy_res = evaluate("SPY", spy, fees_bps=5.0, ppy=252)

    eur = slice_window(fetch_fx("EURUSD"), "2013-01-01", "2022-03-04")
    header("EURUSD / 2013-2022 / fees=2 bps / 260 ppy  (PRIMARY)")
    eur_res = evaluate("EURUSD", eur, fees_bps=2.0, ppy=260)

    jpy = slice_window(fetch_fx("USDJPY"), "2013-01-01", "2022-03-04")
    header("USDJPY / 2013-2022 / fees=2 bps / 260 ppy  (PRIMARY)")
    jpy_res = evaluate("USDJPY", jpy, fees_bps=2.0, ppy=260)

    # --- Crypto cross-checks (supplementary; NOT counted toward acceptance) ---
    # Per task spec: cryptos cannot be the anchor for accept/reject. Reported
    # only for robustness colour. TOM's mechanism (institutional rebal /
    # window dressing) does not apply to crypto so we *expect* near-zero
    # alpha; if it accidentally posts a strong Sharpe that would be a red
    # flag (likely overfit to the rocketship trend).
    btc = slice_window(fetch_coin("btc"), "2019-01-01", "2026-04-30")
    header("BTC / 2019-2026 / fees=10 bps / 365 ppy  (cross-check only)")
    btc_res = evaluate("BTC", btc, fees_bps=10.0, ppy=365)

    eth = slice_window(fetch_coin("eth"), "2019-01-01", "2026-04-30")
    header("ETH / 2019-2026 / fees=10 bps / 365 ppy  (cross-check only)")
    eth_res = evaluate("ETH", eth, fees_bps=10.0, ppy=365)

    # --- Headline summary ---
    header("ACCEPTANCE CRITERIA SUMMARY (traditional markets are the anchor)")
    print("Traditional-market validation (primary):")
    for r in (spy_res, eur_res, jpy_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TurnOfMonth", ["BBReversion", "SmaCrossover", "Donchian"]]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        bh_sharpe = r["bh_sharpe"]
        print(
            f"  {r['label']:8s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"|corr w/ existing|_avg={avg_corr:.2f}  "
            f"(buy-hold Sharpe={bh_sharpe:+.2f})"
        )

    print("\nCrypto cross-check (informational only; does not gate acceptance):")
    for r in (btc_res, eth_res):
        avg_corr = (
            r["corr"]  # type: ignore[index]
            .loc["TurnOfMonth", ["BBReversion", "SmaCrossover", "Donchian"]]
            .abs()
            .mean()
        )
        oos_sharpe = r["test"].sharpe  # type: ignore[attr-defined]
        oos_dd = r["test"].max_dd  # type: ignore[attr-defined]
        bh_sharpe = r["bh_sharpe"]
        print(
            f"  {r['label']:8s}: OOS Sharpe={oos_sharpe:+.2f}  "
            f"OOS MaxDD={oos_dd:+.2%}  "
            f"|corr w/ existing|_avg={avg_corr:.2f}  "
            f"(buy-hold Sharpe={bh_sharpe:+.2f})"
        )


if __name__ == "__main__":
    main()
